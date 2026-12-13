// Odesa-1 Mini in a worker (Spero Voice Lab / PatientDesk AI, Apache-2.0): English speech to text,
// run on this computer's graphics card with onnxruntime-web's WebGPU backend.
//
// The graphs are Voxa's own conversion of SperoAI/odesa-1-mini (scripts/build_odesa.py): the audio
// encoder and projector (8-bit weights), the Qwen3 language model (4-bit, from ONNX Runtime GenAI's
// model builder with float32 inputs and outputs, so any WebGPU device runs it, cut to return only the
// last position's logits) and the token embeddings as a 4-bit
// table read here. About 1.7 GB, served from static/{{ODESA_DIR}} and kept in Cache Storage.
//
// Messages in:  {type: 'load'}, {type: 'transcribe', id, pcm: Float32Array (16 kHz mono)}, {type: 'cancel', id}
// Messages out: {type: 'progress', total, cached}, {type: 'ready', adapter}, {type: 'segment', id, start, end, text},
//               {type: 'done', id, ms}, {type: 'error', id, message}

const ORT = '/static/onnxruntime-web-{{ORT_WEBGPU_VERSION}}/';
const BASE = '/static/{{ODESA_DIR}}/';
const CACHE = 'voxa-odesa-1-mini';
const RATE = 16000, HOP = 160, NFFT = 400, MELS = 128, D = 2048, V = 151936;
const MIN_PIECE = 8, MAX_PIECE = 20;      // seconds of audio per piece, cut at the quietest moment
const MAX_TOKENS = 320;                   // per piece: far more than 20 s of speech needs

let ort, cfg, vocab, q4, scales, audio, lm, opening = null, queue = Promise.resolve();
const cancelled = new Set();
let received = 0, allCached = true;
const progress = (bytes, cached) => {
  received += bytes; allCached = allCached && cached;
  postMessage({ type: 'progress', total: received, cached: allCached });
};

// ---- files: downloaded once into Cache Storage; a newer build's copy replaces the older one ----
const sameFile = u => u.replace(/\/static\/odesa-[^/]+\//, '/static/odesa-~/');
async function getFile(name) {
  const url = new URL(BASE + name, self.location.origin).href;
  let cache = null;
  try { cache = await caches.open(CACHE); } catch { /* private browsing */ }
  const hit = cache && await cache.match(url).catch(() => null);
  if (hit) {
    const buf = new Uint8Array(await hit.arrayBuffer());
    progress(buf.length, true);
    return buf;
  }
  const r = await fetch(url);
  if (!r.ok || !r.body) throw new Error(`Could not download the speech-to-text model (${r.status}).`);
  const size = Number(r.headers.get('Content-Length')) || 0;
  let buf = size ? new Uint8Array(size) : null, at = 0;
  const parts = [];
  const reader = r.body.getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    if (buf && at + value.length <= buf.length) buf.set(value, at); else { buf = null; parts.push(value); }
    at += value.length;
    progress(value.length, false);
  }
  if (!buf) { buf = new Uint8Array(at); let o = 0; for (const c of parts) { buf.set(c, o); o += c.length; } }
  else if (at !== buf.length) buf = buf.subarray(0, at);
  if (cache) cache.put(url, new Response(buf, { headers: { 'Content-Length': String(buf.length) } })).then(async () => {
    for (const req of await cache.keys()) if (req.url !== url && sameFile(req.url) === sameFile(url)) await cache.delete(req);
  }).catch(() => {});
  return buf;
}

// ---- the model ----
async function adapterInfo() {
  if (!navigator.gpu) throw new Error('This browser has no WebGPU, which the speech-to-text model needs. Try a recent Chrome or Edge on a computer.');
  const a = await navigator.gpu.requestAdapter({ powerPreference: 'high-performance' });
  if (!a) throw new Error('No graphics card is available to WebGPU here, which the speech-to-text model needs.');
  const i = a.info || {};
  return [i.vendor, i.architecture, i.description].filter(Boolean).join(' ') || 'WebGPU';
}

function open() {
  return (opening ||= (async () => {
    const adapter = await adapterInfo();
    ort = await import(ORT + 'ort.webgpu.min.mjs');
    ort.env.wasm.wasmPaths = ORT;
    ort.env.logLevel = 'error';
    ort.env.wasm.numThreads = 1;
    cfg = await (await fetch(BASE + 'odesa.json')).json();
    vocab = await (await fetch(BASE + 'vocab.json')).json();
    const gpu = { executionProviders: ['webgpu'], graphOptimizationLevel: 'all' };
    q4 = await getFile('embed-q4.bin');
    scales = new Uint16Array((await getFile('embed-scale.bin')).buffer);
    audio = await ort.InferenceSession.create(await getFile('audio.onnx'), gpu);
    const graph = await getFile('lm.onnx');
    let weights = await getFile('lm-weights.bin');
    lm = await ort.InferenceSession.create(graph, { ...gpu, externalData: [{ path: cfg.lm_data, data: weights }],
      preferredOutputLocation: Object.fromEntries(cfg.present.map(n => [n, 'gpu-buffer'])) });
    weights = null;
    return adapter;
  })().catch(e => { opening = null; throw e; }));
}

// float16 bits -> float32 (the embedding table's scales)
function fromHalf(h) {
  const s = h & 0x8000 ? -1 : 1, e = (h >>> 10) & 31, m = h & 1023;
  if (e === 0) return s * m * 5.960464477539063e-8;
  if (e === 31) return m ? NaN : s * Infinity;
  return s * (1 + m / 1024) * Math.pow(2, e - 15);
}
const HALF = new Float32Array(65536);
for (let i = 0; i < 65536; i++) HALF[i] = fromHalf(i);

// one token's embedding (4-bit table, 64 blocks of 32 values per row), written at out[at..]
function embedInto(id, out, at) {
  const row = id * (D / 2), srow = id * (D / 32);
  for (let b = 0; b < D / 32; b++) {
    const s = HALF[scales[srow + b]];
    for (let j = 0; j < 16; j++) {
      const p = q4[row + b * 16 + j];
      out[at + b * 32 + 2 * j] = ((p & 15) - 8) * s;
      out[at + b * 32 + 2 * j + 1] = ((p >> 4) - 8) * s;
    }
  }
}

// ---- features: Whisper's 128-band log-mel, as the model's feature extractor computes it ----
let FB = null, WIN = null, COS = null, SIN = null;
function melSetup() {
  const hz2mel = f => f >= 1000 ? 15 + Math.log(f / 1000) * 27 / Math.log(6.4) : 3 * f / 200;
  const mel2hz = m => m >= 15 ? 1000 * Math.exp(Math.log(6.4) / 27 * (m - 15)) : 200 * m / 3;
  const top = hz2mel(8000), pts = [];
  for (let i = 0; i < MELS + 2; i++) pts.push(mel2hz(top * i / (MELS + 1)));
  const bins = NFFT / 2 + 1;
  FB = new Float32Array(MELS * bins);
  for (let m = 0; m < MELS; m++) {
    const norm = 2 / (pts[m + 2] - pts[m]);
    for (let k = 0; k < bins; k++) {
      const f = 8000 * k / (bins - 1);
      const down = (f - pts[m]) / (pts[m + 1] - pts[m]), up = (pts[m + 2] - f) / (pts[m + 2] - pts[m + 1]);
      FB[m * bins + k] = Math.max(0, Math.min(down, up)) * norm;
    }
  }
  WIN = new Float32Array(NFFT);
  for (let i = 0; i < NFFT; i++) WIN[i] = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / NFFT);
  COS = new Float32Array(bins * NFFT); SIN = new Float32Array(bins * NFFT);
  for (let k = 0; k < bins; k++) for (let n = 0; n < NFFT; n++) {
    const a = 2 * Math.PI * ((k * n) % NFFT) / NFFT; COS[k * NFFT + n] = Math.cos(a); SIN[k * NFFT + n] = Math.sin(a);
  }
}

// -> {mel: Float32Array [128, C*100], valid, chunks}
function features(pcm) {
  if (!FB) melSetup();
  let a = pcm;
  if (a.length < 8000) { const p = new Float32Array(8000); p.set(a); a = p; }
  const n = a.length, x = new Float32Array(n + NFFT);
  for (let i = 0; i < n; i++) x[i + 200] = a[i];
  for (let i = 1; i <= 200; i++) { x[200 - i] = a[Math.min(i, n - 1)]; x[n + 199 + i] = a[Math.max(0, n - 1 - i)]; }
  const valid = Math.floor(n / HOP), chunks = Math.ceil(valid / 100), cols = chunks * 100, bins = NFFT / 2 + 1;
  const mel = new Float32Array(MELS * cols), fr = new Float32Array(NFFT), pow = new Float32Array(bins);
  let max = -Infinity;
  for (let t = 0; t < valid; t++) {
    for (let i = 0; i < NFFT; i++) fr[i] = x[t * HOP + i] * WIN[i];
    for (let k = 0; k < bins; k++) {
      let re = 0, im = 0; const o = k * NFFT;
      for (let i = 0; i < NFFT; i++) { re += fr[i] * COS[o + i]; im -= fr[i] * SIN[o + i]; }
      pow[k] = re * re + im * im;
    }
    for (let m = 0; m < MELS; m++) {
      let s = 0; const o = m * bins;
      for (let k = 0; k < bins; k++) s += FB[o + k] * pow[k];
      const v = Math.log10(Math.max(s, 1e-10)); mel[m * cols + t] = v; if (v > max) max = v;
    }
  }
  for (let m = 0; m < MELS; m++) for (let t = 0; t < valid; t++) {
    const i = m * cols + t; mel[i] = (Math.max(mel[i], max - 8) + 4) / 4;
  }
  return { mel, valid, chunks };
}

// ---- pieces: at most MAX_PIECE seconds each, cut at the quietest 100 ms after MIN_PIECE seconds ----
function pieces(pcm) {
  const out = [], step = RATE / 10;
  let start = 0;
  while (pcm.length - start > MAX_PIECE * RATE) {
    let best = start + MAX_PIECE * RATE, bestE = Infinity;
    for (let at = start + MIN_PIECE * RATE; at + step <= start + MAX_PIECE * RATE; at += step / 2) {
      let e = 0; for (let i = at; i < at + step; i++) e += pcm[i] * pcm[i];
      if (e < bestE) { bestE = e; best = at + step / 2; }
    }
    out.push([start, best]); start = best;
  }
  if (pcm.length - start > RATE / 4 || !out.length) out.push([start, pcm.length]);
  return out;
}

// ---- decoding ----
const BYTES = (() => {      // GPT-2 byte-level BPE: token characters back to bytes
  const bs = [];
  for (let i = 33; i <= 126; i++) bs.push(i);
  for (let i = 161; i <= 172; i++) bs.push(i);
  for (let i = 174; i <= 255; i++) bs.push(i);
  const cs = bs.slice(); let n = 0;
  for (let b = 0; b < 256; b++) if (!bs.includes(b)) { bs.push(b); cs.push(256 + n++); }
  const m = new Map(); bs.forEach((b, i) => m.set(String.fromCharCode(cs[i]), b)); return m;
})();
function detokenize(ids) {
  const bytes = [];
  for (const id of ids) {
    const t = vocab[id];
    if (t == null || (t.startsWith('<|') && t.endsWith('|>'))) continue;
    for (const ch of t) { const b = BYTES.get(ch); if (b !== undefined) bytes.push(b); }
  }
  return new TextDecoder().decode(new Uint8Array(bytes)).trim();
}

async function transcribePiece(pcm, id) {
  const { mel, valid, chunks } = features(pcm);
  const ao = await audio.run({ mel: new ort.Tensor('float32', mel, [1, MELS, chunks * 100]),
    valid: new ort.Tensor('int64', BigInt64Array.from([BigInt(valid)]), [1]) });
  const ae = ao.audio.data, n = ao.audio.dims[1];
  ao.audio.dispose?.();
  const pre = cfg.prefix, post = cfg.suffix, T = pre.length + n + post.length;
  const emb = new Float32Array(T * D);
  pre.forEach((t, i) => embedInto(t, emb, i * D));
  emb.set(ae.subarray(0, n * D), pre.length * D);
  post.forEach((t, i) => embedInto(t, emb, (pre.length + n + i) * D));
  let past = {};
  for (const name of cfg.past) past[name] = new ort.Tensor('float32', new Float32Array(0), [1, cfg.kv_heads, 0, cfg.head_dim]);
  let x = new ort.Tensor('float32', emb, [1, T, D]), total = T;
  const out = [];
  for (let step = 0; step < MAX_TOKENS; step++) {
    if (cancelled.has(id)) break;
    const res = await lm.run({ inputs_embeds: x, attention_mask: new ort.Tensor('int64', new BigInt64Array(total).fill(1n), [1, total]), ...past });
    const logits = res.logits.data;           // the last position only
    let best = 0, bv = -Infinity;
    for (let i = 0; i < V; i++) if (logits[i] > bv) { bv = logits[i]; best = i; }
    for (const name of cfg.past) past[name].dispose?.();
    past = {};
    cfg.past.forEach((name, i) => { past[name] = res[cfg.present[i]]; });
    if (cfg.eos.includes(best)) break;
    out.push(best);
    if (out.length > 60 && out.slice(-30).join() === out.slice(-60, -30).join()) break;   // stuck repeating
    const e = new Float32Array(D); embedInto(best, e, 0);
    x = new ort.Tensor('float32', e, [1, 1, D]); total++;
  }
  for (const name of cfg.past) past[name]?.dispose?.();
  return detokenize(out);
}

async function transcribe(id, pcm) {
  const t0 = performance.now();
  for (const [s, e] of pieces(pcm)) {
    if (cancelled.has(id)) break;
    const text = await transcribePiece(pcm.subarray(s, e), id);
    postMessage({ type: 'segment', id, start: s / RATE, end: e / RATE, text });
  }
  postMessage({ type: 'done', id, ms: performance.now() - t0 });
}

self.onmessage = ({ data: m }) => {
  if (m.type === 'cancel') { cancelled.add(m.id); return; }
  queue = queue.then(async () => {
    try {
      if (m.type === 'load') postMessage({ type: 'ready', adapter: await open() });
      else if (m.type === 'transcribe') { await open(); await transcribe(m.id, m.pcm); }
    } catch (e) {
      postMessage({ type: 'error', id: m.id, message: e?.message || String(e) });
    } finally { cancelled.delete(m.id); }
  });
};
