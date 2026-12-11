// Tests for the SentencePiece tokenizer of the MOSS-TTS-Nano engine. The expected ids in
// fixtures/moss-tokenizer-cases.json were made by the Python `sentencepiece` library on the
// fixture model. Run: node --test tests/
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
// The file is a classic script (the worker loads it with importScripts): run it as one.
const scope = { self: {} };
vm.runInNewContext(readFileSync(new URL('../web/moss-tokenizer.js', import.meta.url), 'utf8'), scope);
const { MossTokenizer } = scope.self;
const modelBytes = readFileSync(new URL('./fixtures/moss-tokenizer.model', import.meta.url));
const cases = JSON.parse(readFileSync(new URL('./fixtures/moss-tokenizer-cases.json', import.meta.url), 'utf8'));
const tokenizer = MossTokenizer.fromBytes(new Uint8Array(modelBytes));

test('the model is read: 16384 pieces', () => {
  assert.equal(tokenizer.vocabSize, 16384);
  assert.ok(cases.length >= 400);
});

test('fromBytes also takes an ArrayBuffer', () => {
  const copy = modelBytes.buffer.slice(modelBytes.byteOffset, modelBytes.byteOffset + modelBytes.byteLength);
  assert.deepEqual([...MossTokenizer.fromBytes(copy).encode('Hello, world!')], [...tokenizer.encode('Hello, world!')]);
});

test('every case gives the same ids as the Python sentencepiece library', () => {
  const mismatches = [];
  cases.forEach(({ text, ids }, index) => {
    const got = tokenizer.encode(text);
    if (got.length !== ids.length || got.some((id, i) => id !== ids[i])) {
      mismatches.push({ index, text: text.length > 200 ? text.slice(0, 200) + '...' : text, expected: ids, got });
      console.log(`MISMATCH case ${index}: ${JSON.stringify(text.slice(0, 200))}\n  expected ${JSON.stringify(ids)}\n  got      ${JSON.stringify(got)}`);
    }
  });
  assert.equal(mismatches.length, 0, `${mismatches.length} of ${cases.length} cases differ`);
});

test('ids are plain integers in a plain array', () => {
  const ids = tokenizer.encode('Hello, world!');
  assert.ok(Array.isArray(ids));
  assert.ok(ids.every(id => Number.isInteger(id) && id >= 0 && id < tokenizer.vocabSize));
});

test('empty, blank, lone surrogates, emoji and very long input do not throw', () => {
  assert.deepEqual([...tokenizer.encode('')], []);
  assert.deepEqual([...tokenizer.encode('   \n\t ')], []);
  // A lone surrogate is read as U+FFFD, like any invalid character.
  assert.deepEqual([...tokenizer.encode('a\ud800b')], [...tokenizer.encode('a�b')]);
  assert.deepEqual([...tokenizer.encode('a\udc00')], [...tokenizer.encode('a�')]);
  assert.ok(tokenizer.encode('😀👍🏽🇩🇪').length > 0);
  const long = 'Hello, wörld! 你好 '.repeat(4000);
  assert.ok(long.length >= 50000);
  assert.ok(tokenizer.encode(long).length > 10000);
});

test('a few hundred characters take only a few milliseconds', () => {
  const sentence = 'The quick brown fox jumps over the lazy dog while the afternoon sun slowly sets behind the hills. '.repeat(3).slice(0, 300);
  tokenizer.encode(sentence);
  const t0 = process.hrtime.bigint();
  for (let i = 0; i < 100; i++) tokenizer.encode(sentence);
  const each = Number(process.hrtime.bigint() - t0) / 1e6 / 100;
  assert.ok(each < 20, `${each.toFixed(2)} ms per call`);
});
