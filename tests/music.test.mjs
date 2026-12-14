import test from 'node:test';
import assert from 'node:assert/strict';
import {
  analyzePromptLive,
  clampRegion,
  computeCreditCost,
  formatTime,
  insertSectionTag,
  lrcToText,
  routeCheckpointClient,
} from '../web/music-logic.js';

test('Pre-Flight Compiler extracts BPM, key, time sig and flags style conflicts', () => {
  const res = analyzePromptLive({
    taskType: 'text2music',
    caption: 'solo acoustic guitar song, 124 bpm in A minor, 3/4 waltz',
    lyrics: '[Verse 1]\nNight sky\n[Heavy Synth Drop]\nBoom',
  });
  assert.equal(res.checkpoint, 'acestep-v15-xl-turbo');
  assert.equal(res.creditCost, 1);
  assert.equal(res.extracted.bpm, 124);
  assert.equal(res.extracted.keyscale, 'A minor');
  assert.equal(res.extracted.timesignature, '3/4');
  assert.ok(res.warnings.some(w => w.includes('Style conflict')));
});

test('Checkpoint router and credit cost match xl-base / xl-sft rules', () => {
  assert.equal(routeCheckpointClient('lego'), 'acestep-v15-xl-base');
  assert.equal(routeCheckpointClient('extract'), 'acestep-v15-xl-base');
  assert.equal(routeCheckpointClient('complete'), 'acestep-v15-xl-base');
  assert.equal(routeCheckpointClient('text2music', 'hd'), 'acestep-v15-xl-sft');
  assert.equal(computeCreditCost('extract_pack'), 4);
  assert.equal(computeCreditCost('text2music', { quality: 'fast', duration: 300 }), 2);
});

test('Waveform region, LRC formatter and section tag helpers work cleanly', () => {
  assert.equal(formatTime(65), '1:05');
  assert.deepEqual(clampRegion(5, -1, 60), { start: 5, end: -1 });
  assert.deepEqual(clampRegion(-4, 999, 30), { start: 0, end: 30 });
  assert.equal(insertSectionTag('[Intro]', 'Chorus'), '[Intro]\n\n[Chorus]\n');
  assert.equal(lrcToText([{ time: 12.5, text: 'Hello lab' }]), '[00:12.50] Hello lab');
});
