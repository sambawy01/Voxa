# Voxa host: audio in, animated video out

One input: an audio file. Everything else (mouth shapes, speaking/listening/thinking, head bob, pauses) is worked out from the sound.

    node tools/host/render.cjs episode.wav out.mp4 [tools/host/config.json]

Needs Python with numpy, ffmpeg, and Playwright with Chromium. CPU only. 1280x720, 25 fps.

- `analyze.py`: audio to `timeline.json` (per-frame mouth 0 closed, 1 small, 2 open, 3 wide; state; bob). Mouth shape follows loudness relative to the speaker's own range, with brightness choosing the wide mouth. A pause under 0.6 s keeps the speaking pose, 0.6 to 1.5 s turns listening, longer turns thinking. The laughing pose is not chosen automatically.
- `index.html` / `render.cjs`: draws each frame and pipes it to ffmpeg with the audio. With no config it draws a plain placeholder.
- With art, copy `config.example.json` to `config.json` beside the images:
  - `expressions.png`: 2x2 on flat white: top-left speaking, top-right listening, bottom-left laughing, bottom-right thinking.
  - `visemes.png`: 2x2 on flat white: closed, small / open, wide.
  - `studio-hero.jpg`: the 16:9 background.
  - `character` places the figure; `mouth` gives, per state, where the mouth sits as a fraction of that cell (x, y) and its width (w). These need tuning once against the real art.
