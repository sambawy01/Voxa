// MOSS-TTS-Nano in a worker (OpenMOSS, Apache-2.0): a 100M-parameter voice-cloning model in 20
// languages, run on this device with onnxruntime-web. Its voices are short CC0 reference clips,
// already turned into the model's audio codes (web/moss-voices.json, built by scripts/build_moss.py);
// the model is language-agnostic, so a voice speaks whichever language the text is in.
//
// This is an original port of the generation loop of the authors' Apache-2.0 Python runtime
// (OpenMOSS/MOSS-TTS-Nano, onnx_tts_runtime.py and ort_cpu_runtime.py): prefill the prompt, then per
// frame sample 16 audio codes (the "fixed sampled frame" graph), feed the frame back through the
// decode step, and turn the frames into audio with the codec's streaming decoder. None of the
// unlicensed OpenMOSS browser reader's code is used.
//
// About 716 MB of weights load from Hugging Face (pinned revisions) into Cache Storage, so the voices
// are marked desktop only. A classic worker: it loads the SentencePiece tokenizer with importScripts.
importScripts('/moss-tokenizer.js');

const ORT = '/static/onnxruntime-web-{{ORT_VERSION}}/';
const TTS = 'https://huggingface.co/OpenMOSS-Team/MOSS-TTS-Nano-100M-ONNX/resolve/1a901c370ea95b087bb36ed0b6e227c51c9801ef/';
const CODEC = 'https://huggingface.co/OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano-ONNX/resolve/ceff0d0749bfb3fa2d61149794ec6feef0d1e1ae/';
const CACHE = 'voxa-moss-tts-nano';
const SIZES = {
  'moss_tts_global_shared.data': 440813568, 'moss_tts_local_shared.data': 229678080,
  'moss_audio_tokenizer_decode_shared.data': 44198912,
};
const N_VQ = 16, PAD = 1024, SLOT_ASSISTANT = 9, SLOT_USER = 8, AUDIO_START = 6, AUDIO_END = 7;
const LAYERS = 12, CODEC_LAYERS = 12;
// the codec decoder's attention window per layer (from its streaming_decode metadata)
const CONTEXT = [500, 500, 500, 500, 800, 800, 1200, 1200, 1600, 1600, 1600, 1600];
const MAX_FRAMES = 375;               // 30 s of audio per piece of text
const MAX_TOKENS = 75;                // text tokens per piece, as the authors' runtime
const SENTENCE_END = new Set('.!?。！？；;');
const CLAUSE = new Set(',，、；;：:');
const CLOSING = new Set('"\'”’)]}）】》」』');

let ort, cfg, voices, tok, prefill, decode, local, codec, loading = null, queue = Promise.resolve();
const cancelled = new Set();
let received = 0, allCached = true;

const progress = (bytes, cached) => {
  received += bytes; allCached = allCached && cached;
  postMessage({ type: 'progress', total: received, cached: allCached });
};

// Files are kept in Cache Storage so the download happens once. A newer pinned revision's copy of
// a file replaces the older one.
const sameFile = u => u.replace(/\/resolve\/[^/]+\//, '/resolve/~/');
async function getFile(url) {
  let cache = null;
  try { cache = await caches.open(CACHE); } catch { /* private browsing */ }
  const hit = cache && await cache.match(url).catch(() => null);
  if (hit) {
    const buf = new Uint8Array(await hit.arrayBuffer());
    progress(buf.length, true);
    return buf;
  }
  const r = await fetch(url);
  if (!r.ok || !r.body) throw new Error(`Could not download the desktop voice (${r.status}).`);
  const size = Number(r.headers.get('Content-Length')) || SIZES[url.split('/').pop()] || 0;
  let buf = size ? new Uint8Array(size) : null, at = 0;
  const chunks = [];
  const reader = r.body.getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    if (buf && at + value.length <= buf.length) buf.set(value, at); else { buf = null; chunks.push(value); }
    at += value.length;
    progress(value.length, false);
  }
  if (!buf) {   // size unknown or wrong: assemble the pieces (only the small files)
    buf = new Uint8Array(at); let o = 0;
    for (const c of chunks) { buf.set(c, o); o += c.length; }
  } else if (at !== buf.length) buf = buf.subarray(0, at);
  if (cache) cache.put(url, new Response(buf, { headers: { 'Content-Length': String(buf.length) } })).then(async () => {
    for (const req of await cache.keys()) if (req.url !== url && sameFile(req.url) === sameFile(url)) await cache.delete(req);
  }).catch(() => {});
  return buf;
}

async function load() {
  ort = await import(ORT + 'ort.wasm.min.mjs');
  ort.env.wasm.wasmPaths = ORT;
  ort.env.logLevel = 'error';
  ort.env.wasm.numThreads = self.crossOriginIsolated ? Math.max(1, Math.min(4, navigator.hardwareConcurrency || 1)) : 1;
  const j = await (await fetch('/moss-voices.json')).json();
  cfg = j.config; voices = j.voices;
  tok = self.MossTokenizer.fromBytes(await getFile(TTS + 'tokenizer.model'));
  return { sampleRate: 24000 };
}

// The model files load on the first speak: three sessions over the two big weight files.
let opening = null;
function open() {
  return (opening ||= (async () => {
    const opts = (data) => ({ executionProviders: ['wasm'], graphOptimizationLevel: 'all', externalData: data });
    const small = async (base, f) => getFile(base + f);
    const gName = 'moss_tts_global_shared.data', lName = 'moss_tts_local_shared.data', cName = 'moss_audio_tokenizer_decode_shared.data';
    const [pf, dc, lc, cd] = await Promise.all([small(TTS, 'moss_tts_prefill.onnx'), small(TTS, 'moss_tts_decode_step.onnx'),
      small(TTS, 'moss_tts_local_fixed_sampled_frame.onnx'), small(CODEC, 'moss_audio_tokenizer_decode_step.onnx')]);
    const g = await getFile(TTS + gName);
    prefill = await ort.InferenceSession.create(pf, opts([{ path: gName, data: g }]));
    decode = await ort.InferenceSession.create(dc, opts([{ path: gName, data: g }]));
    const l = await getFile(TTS + lName);
    local = await ort.InferenceSession.create(lc, opts([{ path: lName, data: l }]));
    const c = await getFile(CODEC + cName);
    codec = await ort.InferenceSession.create(cd, opts([{ path: cName, data: c }]));
  })().catch(e => { opening = null; throw e; }));
}

// ---- text, as the authors' runtime prepares and splits it -------------------------------------

const hasCjk = s => /[一-鿿㐀-䶿぀-ヿ가-힯]/.test(s);

function prepare(text) {
  let t = String(text || '').trim();
  if (!t) throw new Error('Text prompt cannot be empty.');
  t = t.replace(/[\r\n]/g, ' ').replace(/ {2,}/g, ' ');
  if (hasCjk(t)) return SENTENCE_END.has(t[t.length - 1]) ? t : t + '。';
  if (/^\p{Ll}/u.test(t)) t = t[0].toUpperCase() + t.slice(1);
  if (/[\p{L}\p{N}]$/u.test(t[t.length - 1])) t += '.';
  if (t.split(/\s+/).filter(Boolean).length < 5) t = '        ' + t;
  return t;
}

function splitBy(text, marks) {
  const out = []; let cur = '', i = 0;
  while (i < text.length) {
    const ch = text[i]; cur += ch;
    if (marks.has(ch)) {
      let j = i + 1;
      while (j < text.length && CLOSING.has(text[j])) { cur += text[j]; j++; }
      if (cur.trim()) out.push(cur.trim());
      cur = '';
      while (j < text.length && /\s/.test(text[j])) j++;
      i = j; continue;
    }
    i++;
  }
  if (cur.trim()) out.push(cur.trim());
  return out;
}

const count = s => tok.encode(s).length;
const join = (a, b) => !a ? b : !b ? a : (hasCjk(a) || hasCjk(b)) ? a + b : a + ' ' + b;

function byBudget(text, max) {
  let rest = text.trim(); const out = [];
  const preferred = new Set([...CLAUSE, ...SENTENCE_END, ' ']);
  while (rest) {
    if (count(rest) <= max) { out.push(rest); break; }
    let lo = 1, hi = rest.length, best = 1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1, cand = rest.slice(0, mid).trim();
      if (!cand) { lo = mid + 1; continue; }
      if (count(cand) <= max) { best = mid; lo = mid + 1; } else hi = mid - 1;
    }
    let cut = best; const prefix = rest.slice(0, best);
    for (let k = prefix.length - 1; k > Math.max(-1, prefix.length - 26); k--) {
      if (preferred.has(prefix[k])) { if (k + 1 > 0) cut = k + 1; break; }
    }
    let piece = rest.slice(0, cut).trim();
    if (!piece) { piece = rest.slice(0, best).trim(); cut = best; }
    out.push(piece); rest = rest.slice(cut).trim();
  }
  return out;
}

function chunks(text) {
  const clean = String(text || '').trim();
  if (!clean) return [];
  const prepared = prepare(clean);
  const sentences = splitBy(prepared, SENTENCE_END);
  const slices = [];
  for (const s of (sentences.length ? sentences : [prepared.trim()])) {
    const n = count(s);
    if (n <= MAX_TOKENS) { slices.push([n, s]); continue; }
    let clauses = splitBy(s, CLAUSE);
    if (clauses.length <= 1) clauses = [s];
    for (const c of clauses) {
      const m = count(c);
      if (m <= MAX_TOKENS) { slices.push([m, c]); continue; }
      for (const p of byBudget(c, MAX_TOKENS)) if (p.trim()) slices.push([count(p), p.trim()]);
    }
  }
  const out = []; let cur = '', curN = 0;
  for (const [n, s] of slices) {
    if (!cur) { cur = s; curN = n; continue; }
    if (curN + n > MAX_TOKENS) { out.push(cur.trim()); cur = s; curN = n; }
    else { cur = join(cur, s); curN = count(cur); }
  }
  if (cur) out.push(cur.trim());
  return out.length > 1 ? out : [clean];
}

// ---- generation -------------------------------------------------------------------------------

function mulberry(seed) {
  let a = seed >>> 0;
  return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}

function requestRows(codes, ids) {
  const rows = [], row = (t) => { const r = new Int32Array(N_VQ + 1).fill(PAD); r[0] = t; return r; };
  for (const t of [...cfg.prefix, AUDIO_START]) rows.push(row(t));
  for (const c of codes) { const r = new Int32Array(N_VQ + 1).fill(PAD); r[0] = SLOT_USER; r.set(c, 1); rows.push(r); }
  for (const t of [AUDIO_END, ...cfg.afterReference, ...ids, ...cfg.assistantPrefix, AUDIO_START]) rows.push(row(t));
  return rows;
}

const lastHidden = t => {
  const d = t.data, h = t.dims[t.dims.length - 1];
  return new ort.Tensor('float32', Float32Array.from(d.subarray(d.length - h)), [1, h]);
};

async function frames(job, codes, text, rand) {
  const rows = requestRows(codes, tok.encode(text));
  const flat = new Int32Array(rows.length * (N_VQ + 1));
  rows.forEach((r, i) => flat.set(r, i * (N_VQ + 1)));
  let out = await prefill.run({
    input_ids: new ort.Tensor('int32', flat, [1, rows.length, N_VQ + 1]),
    attention_mask: new ort.Tensor('int32', new Int32Array(rows.length).fill(1), [1, rows.length]),
  });
  let hidden = lastHidden(out.global_hidden);
  let past = {};
  for (let i = 0; i < LAYERS; i++) { past[`past_key_${i}`] = out[`present_key_${i}`]; past[`past_value_${i}`] = out[`present_value_${i}`]; }
  let valid = rows.length;
  const seen = new Int32Array(N_VQ * 1024), result = [];
  const clamp = x => Math.min(0.99999994, Math.max(0, x));
  for (let step = 0; step < MAX_FRAMES; step++) {
    if (cancelled.has(job)) throw new DOMException('Cancelled', 'AbortError');
    const lo = await local.run({
      global_hidden: hidden,
      repetition_seen_mask: new ort.Tensor('int32', seen, [1, N_VQ, 1024]),
      assistant_random_u: new ort.Tensor('float32', Float32Array.of(clamp(rand())), [1]),
      audio_random_u: new ort.Tensor('float32', Float32Array.from({ length: N_VQ }, () => clamp(rand())), [1, N_VQ]),
    });
    if (!Number(lo.should_continue.data[0])) break;
    const frame = Array.from(lo.frame_token_ids.data, Number);
    result.push(frame);
    frame.forEach((t, ch) => { seen[ch * 1024 + t] = 1; });
    const next = new Int32Array(N_VQ + 1).fill(PAD); next[0] = SLOT_ASSISTANT; next.set(frame, 1);
    out = await decode.run({
      input_ids: new ort.Tensor('int32', next, [1, 1, N_VQ + 1]),
      past_valid_lengths: new ort.Tensor('int32', Int32Array.of(valid), [1]),
      ...past,
    });
    hidden = lastHidden(out.global_hidden);
    for (let i = 0; i < LAYERS; i++) { past[`past_key_${i}`] = out[`present_key_${i}`]; past[`past_value_${i}`] = out[`present_value_${i}`]; }
    valid++;
    if (step % 4 === 3) await new Promise(r => setTimeout(r));
  }
  return result;
}

// The codec's streaming decoder keeps its own state; a fresh one per piece of text.
function freshState() {
  const s = {};
  for (let i = 0; i < 4; i++) s[`transformer_offset_${i}`] = new ort.Tensor('int32', new Int32Array(1), [1]);
  for (let i = 0; i < CODEC_LAYERS; i++) {
    s[`attn_offset_${i}`] = new ort.Tensor('int32', new Int32Array(1), [1]);
    const c = CONTEXT[i];
    s[`attn_cached_keys_${i}`] = new ort.Tensor('float32', new Float32Array(4 * c * 64), [1, 4, c, 64]);
    s[`attn_cached_values_${i}`] = new ort.Tensor('float32', new Float32Array(4 * c * 64), [1, 4, c, 64]);
    s[`attn_cached_positions_${i}`] = new ort.Tensor('int32', new Int32Array(c).fill(-1), [1, c]);
  }
  return s;
}

async function toAudio(fr) {
  let state = freshState();
  const parts = [];
  for (let i = 0; i < fr.length; i += 8) {
    const batch = fr.slice(i, i + 8), codes = new Int32Array(batch.length * N_VQ);
    batch.forEach((f, k) => codes.set(f, k * N_VQ));
    const o = await codec.run({
      audio_codes: new ort.Tensor('int32', codes, [1, batch.length, N_VQ]),
      audio_code_lengths: new ort.Tensor('int32', Int32Array.of(batch.length), [1]),
      ...state,
    });
    const n = Number(o.audio_lengths.data[0]), total = o.audio.dims[2], a = o.audio.data;
    const mono = new Float32Array(n);
    for (let k = 0; k < n; k++) mono[k] = (a[k] + a[total + k]) / 2;   // stereo → mono
    parts.push(mono);
    const s = {};
    for (let k = 0; k < 4; k++) s[`transformer_offset_${k}`] = o[`transformer_offset_out_${k}`];
    for (let k = 0; k < CODEC_LAYERS; k++) for (const n of ['offset', 'cached_keys', 'cached_values', 'cached_positions'])
      s[`attn_${n}_${k}`] = o[`attn_${n}_out_${k}`];
    state = s;
  }
  const all = new Float32Array(parts.reduce((a, p) => a + p.length, 0));
  let at = 0; for (const p of parts) { all.set(p, at); at += p.length; }
  return all;
}

// 48 kHz → 24 kHz: a 31-tap windowed-sinc low-pass, then every second sample.
const TAPS = (() => {
  const n = 31, c = (n - 1) / 2, h = new Float32Array(n); let sum = 0;
  for (let i = 0; i < n; i++) {
    const x = i - c, s = x === 0 ? 0.5 : Math.sin(Math.PI * 0.5 * x) / (Math.PI * x);
    h[i] = s * (0.5 - 0.5 * Math.cos(2 * Math.PI * (i + 1) / (n + 1))); sum += h[i];
  }
  return h.map(v => v / sum);
})();
function down2(x) {
  const out = new Float32Array(x.length >> 1), n = TAPS.length, c = (n - 1) >> 1;
  for (let o = 0; o < out.length; o++) {
    let acc = 0; const mid = o * 2;
    for (let k = 0; k < n; k++) { const j = mid + k - c; if (j >= 0 && j < x.length) acc += x[j] * TAPS[k]; }
    out[o] = acc;
  }
  return out;
}

async function speak(job, text, v, opts) {
  await open();
  const codes = voices[v.source];
  if (!codes) throw new Error('This MOSS voice is not available.');
  const rand = mulberry(Number.isFinite(opts?.seed) ? opts.seed : 1234);
  const parts = [];
  const pieces = chunks(text);
  for (let i = 0; i < pieces.length; i++) {
    if (cancelled.has(job)) throw new DOMException('Cancelled', 'AbortError');
    const fr = await frames(job, codes, pieces[i], rand);
    if (fr.length) parts.push(down2(await toAudio(fr)));
    if (i < pieces.length - 1) {
      const words = pieces[i].split(/\s+/).filter(Boolean).length;
      parts.push(new Float32Array(Math.round(24000 * (words <= 4 ? 0.40 : 0.24))));
    }
  }
  const audio = new Float32Array(parts.reduce((a, p) => a + p.length, 0));
  let at = 0; for (const p of parts) { audio.set(p, at); at += p.length; }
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
        const t0 = performance.now();
        const audio = await speak(data.job, data.text, data.voice, data.opts);
        postMessage({ type: 'audio', job: data.job, audio, timings: { ms: performance.now() - t0 } }, [audio.buffer]);
      } catch (e) {
        postMessage({ type: 'error', job: data.job, message: e.message || String(e), abort: e.name === 'AbortError' });
      } finally { cancelled.delete(data.job); }
    });
  }
};
