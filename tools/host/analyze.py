"""Audio in, animation out: one audio file gives every frame's pose for the Voxa host character.

    python tools/host/analyze.py episode.wav timeline.json [--fps 25]

No keyframes and no other input. From the sound alone it works out, per frame:
  mouth   0 closed, 1 small, 2 open, 3 wide   (loudness, with brightness picking the wide mouth)
  state   speaking | listening | thinking     (speaking while there is speech; a pause of 0.6 s turns to listening,
                                               of 1.5 s to thinking)
  bob     head offset 0..1                    (the smoothed loudness, for a subtle bob)
The 'laughing' pose has no audio cue we trust, so it is not chosen automatically.
Needs numpy and ffmpeg.
"""
import argparse
import json
import subprocess

import numpy as np

SR = 16000


def load(path):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-ac', '1', '-ar', str(SR), '-f', 'f32le', '-'],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def median3(a):
    p = np.pad(a, 1, mode='edge')
    return np.median(np.stack([p[:-2], p[1:-1], p[2:]]), axis=0)


def analyze(x, fps=25):
    hop, win = SR // fps, 1024
    n = max(1, (len(x) - win) // hop + 1)
    db = np.empty(n); cen = np.empty(n)
    freqs = np.fft.rfftfreq(win, 1 / SR); w = np.hanning(win)
    for i in range(n):
        seg = x[i * hop:i * hop + win]
        if len(seg) < win: seg = np.pad(seg, (0, win - len(seg)))
        mag = np.abs(np.fft.rfft(seg * w))
        db[i] = 20 * np.log10(np.sqrt(np.mean(seg ** 2)) + 1e-9)
        cen[i] = (freqs * mag).sum() / (mag.sum() + 1e-9)
    floor = np.percentile(db, 10)
    gate = floor + 12
    on = db > gate
    # hold the gate for 150 ms and drop blips shorter than 80 ms
    hold = int(round(.15 * fps)); out = on.copy(); run = 0
    for i in range(n):
        run = hold if on[i] else max(0, run - 1)
        out[i] = on[i] or run > 0
    mini = max(1, int(round(.08 * fps)))
    i = 0
    while i < n:
        j = i
        while j < n and out[j] == out[i]: j += 1
        if out[i] and j - i < mini: out[i:j] = False
        i = j
    # loudness relative to this speaker's own range (synthetic speech is evenly loud, so the gate is no floor for it)
    lo, top = (np.percentile(db[out], 8), np.percentile(db[out], 98)) if out.any() else (gate, gate + 20)
    e = np.clip((db - lo) / max(top - lo, 6), 0, 1.2)
    bright = cen > np.percentile(cen[out], 70) if out.any() else np.zeros(n, bool)
    mouth = np.zeros(n, int)
    mouth[out & (e >= .08)] = 1
    mouth[out & (e >= .35)] = 2
    mouth[out & ((e >= .92) | (bright & (e >= .6)))] = 3
    mouth = np.round(median3(mouth.astype(float))).astype(int)
    # state from the length of the current silence
    state = []; silent = 0
    for i in range(n):
        silent = 0 if out[i] else silent + 1
        s = silent / fps
        state.append('speaking' if s < .6 else 'listening' if s < 1.5 else 'thinking')
    env = np.convolve(np.where(out, e, 0), np.ones(int(.2 * fps) or 1) / (int(.2 * fps) or 1), 'same')
    return {'fps': fps, 'frames': n, 'duration': round(len(x) / SR, 2), 'mouth': mouth.tolist(), 'state': state,
            'bob': [round(float(v), 3) for v in np.clip(env, 0, 1)]}


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('audio'); ap.add_argument('out'); ap.add_argument('--fps', type=int, default=25)
    a = ap.parse_args()
    t = analyze(load(a.audio), a.fps)
    json.dump(t, open(a.out, 'w'))
    from collections import Counter
    print(a.out, t['frames'], 'frames', dict(Counter(t['state'])), 'mouth', dict(Counter(t['mouth'])))
