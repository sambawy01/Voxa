// Pure helpers for ZONOS3 on the Speak page: speaker files (.npy) and streamed audio.
// No browser APIs here, so they are tested in Node (tests/zonos-studio.test.mjs).

// -- speaker files (.npy) ----------------------------------------------------------------------

/** A float32 vector as a NumPy .npy file (version 1.0), which the engine's speaker upload reads. */
export function toNpy(values) {
  const f = values instanceof Float32Array ? values : Float32Array.from(values);
  const head = `{'descr': '<f4', 'fortran_order': False, 'shape': (${f.length},), }`;
  const total = Math.ceil((10 + head.length + 1) / 64) * 64;
  const header = head.padEnd(total - 10 - 1, ' ') + '\n';
  const out = new Uint8Array(10 + header.length + f.length * 4);
  out.set([0x93, 0x4e, 0x55, 0x4d, 0x50, 0x59, 1, 0, header.length & 255, header.length >> 8]);
  for (let i = 0; i < header.length; i++) out[10 + i] = header.charCodeAt(i);
  new Uint8Array(out.buffer, 10 + header.length).set(new Uint8Array(f.buffer, f.byteOffset, f.byteLength));
  return out;
}

/** The float32 values of a .npy file: one-dimensional (or 1 x N), little-endian float32 or float64. */
export function fromNpy(bytes) {
  const b = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  if (b.length < 12 || b[0] !== 0x93 || String.fromCharCode(...b.subarray(1, 6)) !== 'NUMPY') throw new Error('That is not a .npy speaker file.');
  const v = b[6];
  const hlen = v === 1 ? b[8] | (b[9] << 8) : (b[8] | (b[9] << 8) | (b[10] << 16) | (b[11] << 24));
  const start = (v === 1 ? 10 : 12);
  const header = String.fromCharCode(...b.subarray(start, start + hlen));
  const descr = /'descr':\s*'([^']+)'/.exec(header)?.[1];
  const shape = /'shape':\s*\(([^)]*)\)/.exec(header)?.[1].split(',').map(s => s.trim()).filter(Boolean).map(Number) || [];
  if (/'fortran_order':\s*True/.test(header)) throw new Error('That speaker file is stored column by column, which is not supported.');
  if (!['<f4', '<f8'].includes(descr)) throw new Error('A speaker file must hold float numbers (float32 or float64).');
  const n = shape.reduce((a, x) => a * x, 1);
  if (!(shape.length === 1 || (shape.length === 2 && shape[0] === 1)) || !Number.isInteger(n) || n < 8 || n > 65536) throw new Error('That speaker file does not hold a single speaker vector.');
  const data = b.slice(start + hlen);
  const size = descr === '<f4' ? 4 : 8;
  if (data.length < n * size) throw new Error('That speaker file is cut short.');
  const dv = new DataView(data.buffer);
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) out[i] = descr === '<f4' ? dv.getFloat32(i * 4, true) : dv.getFloat64(i * 8, true);
  if (out.some(x => !Number.isFinite(x))) throw new Error('That speaker file contains invalid numbers.');
  return out;
}

// -- streaming ---------------------------------------------------------------------------------

/** Turns arbitrary byte chunks of little-endian float32 PCM into whole samples. */
export class FloatStream {
  constructor() { this.rest = new Uint8Array(0); }
  push(chunk) {
    const b = new Uint8Array(this.rest.length + chunk.length);
    b.set(this.rest); b.set(chunk, this.rest.length);
    const whole = b.length - (b.length % 4);
    this.rest = b.slice(whole);
    const out = new Float32Array(whole / 4);
    const dv = new DataView(b.buffer, 0, whole);
    for (let i = 0; i < out.length; i++) out[i] = dv.getFloat32(i * 4, true);
    return out;
  }
}

/** Join Float32Arrays. */
export function concat(parts) {
  const out = new Float32Array(parts.reduce((a, p) => a + p.length, 0));
  let at = 0;
  for (const p of parts) { out.set(p, at); at += p.length; }
  return out;
}
