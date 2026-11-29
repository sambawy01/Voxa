// Tests for the ZONOS3 helpers (web/zonos-studio-logic.js). Run: node --test tests/
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { toNpy, fromNpy, FloatStream, concat } from '../web/zonos-studio-logic.js';

test('npy files match NumPy byte for byte and round trip', () => {
  const values = Float32Array.from({ length: 300 }, (_, i) => Math.sin(i) * 3.5);
  const mine = toNpy(values);
  assert.equal((mine.length - values.length * 4) % 64, 0); // the header is padded to 64 bytes
  assert.deepEqual([...fromNpy(mine)], [...values]);
  let numpy;
  try {
    numpy = execFileSync('python3', ['-I', '-c',
      'import numpy,sys; a=numpy.array([numpy.sin(i)*3.5 for i in range(300)],dtype="<f4"); numpy.save(sys.stdout.buffer,a)'], { maxBuffer: 1 << 20 });
  } catch { return; } // NumPy not installed here
  assert.equal(Buffer.from(mine).equals(numpy), true);
  assert.deepEqual([...fromNpy(numpy)], [...values]);
});

test('npy files that are not a speaker vector are refused', () => {
  assert.throws(() => fromNpy(new Uint8Array([1, 2, 3])), /not a \.npy/);
  const bad = toNpy(new Float32Array(4));
  assert.throws(() => fromNpy(bad), /single speaker vector/);
  const cut = toNpy(new Float32Array(64)).slice(0, 200);
  assert.throws(() => fromNpy(cut), /cut short/);
  const nan = toNpy(Float32Array.from({ length: 16 }, () => NaN));
  assert.throws(() => fromNpy(nan), /invalid numbers/);
});

test('streamed bytes become whole samples whatever the chunk sizes', () => {
  const samples = Float32Array.from({ length: 1000 }, (_, i) => i / 7);
  const bytes = new Uint8Array(samples.buffer);
  const s = new FloatStream(), parts = [];
  for (let at = 0; at < bytes.length;) { const n = 1 + (at * 31 % 13); parts.push(s.push(bytes.subarray(at, at + n))); at += n; }
  assert.deepEqual([...concat(parts)], [...samples]);
  assert.equal(s.rest.length, 0);
});
