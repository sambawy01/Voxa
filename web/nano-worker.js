// nano-edge-tts in a worker (drmhse, Apache-2.0): Kokoro-82M distilled to 3.27M parameters, with Kokoro's own
// English voices. Three small ONNX graphs (text encoder, text frames, decoder; 18 MB) and one voices file
// (14.6 MB) load from Hugging Face at a pinned revision, so the whole voice is about 33 MB and runs on any device.
// Pronunciation comes from Kale TTS nano's English front end (already served from static/{{KALE_DIR}}), which writes
// Kokoro's own phoneme symbols with Kokoro's ids, as the Kokoro worker uses it. The model's part-of-speech tags are
// left at zero: with them zeroed our test sentences were transcribed word for word the same, and spaCy's tagger
// would be a large port.
// The graphs draw no random numbers, so breath noise and the creak curve are made here (as onnx_tts.py does).

const ORT = '/static/onnxruntime-web-{{ORT_VERSION}}/';
const KALE = '/static/{{KALE_DIR}}/';
const CACHE = 'voxa-nano-edge-tts';
const MAX_IDS = 510, SR = 24000, HOP = 300;

let ort, prep, sessions = null, loading = null, queue = Promise.resolve(), opening = null;
const voices = new Map();
const cancelled = new Set();
let received = 0;

const sameFile = u => u.replace(/\/resolve\/[^/]+\//, '/resolve/~/');
async function prune(cache, url) {
  for (const req of await cache.keys()) if (req.url !== url && sameFile(req.url) === sameFile(url)) await cache.delete(req);
}

async function getFile(url) {
  let cache = null;
  try { cache = await caches.open(CACHE); } catch { /* private browsing */ }
  const hit = cache && await cache.match(url).catch(() => null);
  if (hit) {
    const buf = await hit.arrayBuffer();
    received += buf.byteLength;
    postMessage({ type: 'progress', total: received, cached: true });
    return buf;
  }
  const r = await fetch(url);
  if (!r.ok || !r.body) throw new Error(`Could not download the nano-edge-tts voice (${r.status}).`);
  const reader = r.body.getReader(), chunks = [];
  let got = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value); got += value.length; received += value.length;
    postMessage({ type: 'progress', total: received, cached: false });
  }
  const buf = new Uint8Array(got);
  let at = 0;
  for (const c of chunks) { buf.set(c, at); at += c.length; }
  if (cache) cache.put(url, new Response(buf, { headers: { 'Content-Length': String(buf.length) } }))
    .then(() => prune(cache, url)).catch(() => {});
  return buf.buffer;
}

async function load() {
  ort = await import(ORT + 'ort.wasm.min.mjs');
  ort.env.wasm.wasmPaths = ORT;
  ort.env.logLevel = 'error';
  ort.env.wasm.numThreads = self.crossOriginIsolated ? Math.max(1, Math.min(4, navigator.hardwareConcurrency || 1)) : 1;
  const { KaleTTS } = await import(KALE + 'js/kale-tts.mjs');
  const origin = self.location.origin;
  prep = await KaleTTS.prepare(origin + KALE + 'model/', { frontend: origin + KALE + 'frontend/' });
  return { sampleRate: SR };
}

// The three graphs come with the first voice (its pinned base URL), on the first speak.
function model(base) {
  return (opening ||= (async () => {
    const out = {};
    for (const name of ['text_encoder', 'text_frames', 'decoder']) {
      const [graph, data] = await Promise.all([getFile(`${base}onnx/${name}.onnx`), getFile(`${base}onnx/${name}.onnx.data`)]);
      out[name] = await ort.InferenceSession.create(new Uint8Array(graph), {
        executionProviders: ['wasm'], graphOptimizationLevel: 'all',
        externalData: [{ path: `${name}.onnx.data`, data: new Uint8Array(data) }],
      });
    }
    return out;
  })().catch(e => { opening = null; throw e; }));
}

// voices.safetensors: an 8-byte header length, a JSON header, then float32 [510, 256] per voice.
async function styleTable(base, name) {
  const key = base + 'voices.safetensors';
  if (!voices.has(key)) {
    const buf = await getFile(key);
    const n = Number(new DataView(buf).getBigUint64(0, true));
    voices.set(key, { header: JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 8, n))), start: 8 + n, buf });
  }
  const { header, start, buf } = voices.get(key), h = header[name];
  if (!h) throw new Error(`The nano-edge-tts voice ${name} is missing.`);
  return { table: new Float32Array(buf.slice(start + h.data_offsets[0], start + h.data_offsets[1])), rows: h.shape[0] };
}

// Standard normal numbers (Box-Muller) from a small seeded generator.
function rng(seed) {
  let a = (seed >>> 0) || 1;
  const next = () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  return () => Math.sqrt(-2 * Math.log(next() || 1e-12)) * Math.cos(2 * Math.PI * next());
}

// White noise low-passed to 25 Hz, as onnx_tts.py's creak_jitter: random sinusoids at the bins below 25 Hz (same
// distribution as the FFT low-pass), worked out every 100 samples (240 Hz) and joined by straight lines.
function creakJitter(L, normal, bw = 25) {
  const K = Math.floor(bw * L / SR), STEP = 100, m = Math.ceil(L / STEP) + 1, grid = new Float32Array(m), amp = Math.sqrt(2 / L);
  for (let k = 1; k <= K; k++) {
    const a = normal(), b = normal(), w = 2 * Math.PI * k * STEP / L;
    for (let i = 0; i < m; i++) grid[i] += amp * (a * Math.cos(w * i) - b * Math.sin(w * i));
  }
  const out = new Float32Array(L);
  for (let n = 0; n < L; n++) { const i = Math.floor(n / STEP), f = n / STEP - i; out[n] = grid[i] * (1 - f) + grid[i + 1] * f; }
  return out;
}

const breathe = () => new Promise(r => setTimeout(r, 0));

async function speak(job, text, v) {
  const accent = v.lang === 'b' ? 'en-gb' : 'en-us';
  sessions = await model(v.base);
  const fe = await prep._frontEnd(accent), { table, rows } = await styleTable(v.base, v.source);
  const gap = new Float32Array(Math.round(SR * 0.18)), parts = [];
  for (const sentence of fe.sentences(text)) {
    let rest = [...fe.ipa(sentence)];
    const chunks = [];
    while (rest.length > MAX_IDS) {
      let cut = rest.lastIndexOf(' ', MAX_IDS);
      if (cut <= 0) cut = MAX_IDS;
      chunks.push(rest.slice(0, cut).join('')); rest = rest.slice(cut + 1);
    }
    chunks.push(rest.join(''));
    for (const c of chunks) {
      if (cancelled.has(job)) throw new DOMException('Cancelled', 'AbortError');
      const ids = await prep._ids(c, accent);
      if (!ids.length) continue;
      const x = BigInt64Array.from([0, ...ids, 0].map(BigInt));
      const row = Math.min(x.length - 3, rows - 1);
      const style = new ort.Tensor('float32', table.slice(row * 256, (row + 1) * 256), [1, 256]);
      const t = new ort.Tensor('int64', x, [1, x.length]);
      const enc = await sessions.text_encoder.run({ ids: t, tags: new ort.Tensor('int64', new BigInt64Array(x.length), [1, x.length]),
        style, speed: new ort.Tensor('float32', Float32Array.from([1]), [1]) });
      const [hidden, feat, dur] = sessions.text_encoder.outputNames.map(n => enc[n]);
      let frames = 0;
      for (const d of dur.data) frames += Number(d);
      const tf = await sessions.text_frames.run({ hidden, feat, dur, style, frames: new ort.Tensor('float32', new Float32Array(frames), [frames]) });
      const [asr, f0, en] = sessions.text_frames.outputNames.map(n => tf[n]);
      const L = f0.dims[1] * HOP, normal = rng(job * 7919 + 1);
      const noise = new Float32Array(L);
      for (let i = 0; i < L; i++) noise[i] = normal();
      const out = await sessions.decoder.run({ asr, f0, energy: en, style, noise: new ort.Tensor('float32', noise, [1, L]),
        jitter: new ort.Tensor('float32', creakJitter(L, rng(1)), [1, L]) });
      if (parts.length) parts.push(gap);
      parts.push(Float32Array.from(out[sessions.decoder.outputNames[0]].data));
      await breathe();
    }
  }
  const audio = new Float32Array(parts.reduce((a, p) => a + p.length, 0));
  let at = 0;
  for (const p of parts) { audio.set(p, at); at += p.length; }
  return audio;
}

onmessage = async ({ data }) => {
  if (data.type === 'cancel') { cancelled.add(data.job); return; }
  if (data.type === 'load') {
    try { loading ||= load(); postMessage({ type: 'ready', ...(await loading) }); }
    catch (e) { loading = null; postMessage({ type: 'error', job: null, message: e.message || String(e) }); }
    return;
  }
  if (data.type === 'speak') {
    queue = queue.then(async () => {
      try {
        await loading;
        const audio = await speak(data.job, data.text, data.voice);
        postMessage({ type: 'audio', job: data.job, audio }, [audio.buffer]);
      } catch (e) {
        postMessage({ type: 'error', job: data.job, message: e.message || String(e), abort: e.name === 'AbortError' });
      } finally { cancelled.delete(data.job); }
    });
  }
};
