// node render.js audio.wav out.mp4 [config.json]  -- the only input is the audio; the timeline comes from analyze.py.
const { chromium } = require('playwright'); const fs = require('fs'); const path = require('path');
const { spawn, spawnSync } = require('child_process');
(async () => {
  const [audio, out, cfgPath] = process.argv.slice(2);
  const dir = __dirname, tl = path.join(require('os').tmpdir(), `host-${process.pid}.json`);
  const py = spawnSync(process.env.PYTHON || 'python3', [path.join(dir, 'analyze.py'), audio, tl], { stdio: 'inherit' });
  if (py.status) process.exit(py.status);
  const T = JSON.parse(fs.readFileSync(tl));
  let cfg = {};
  if (cfgPath) { cfg = JSON.parse(fs.readFileSync(cfgPath)); const base = path.dirname(path.resolve(cfgPath));
    for (const k of ['background', 'expressions', 'visemes']) if (cfg[k]) cfg[k] = 'file://' + path.resolve(base, cfg[k]); }
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1280, height: 720 } });
  await p.goto('file://' + path.join(dir, 'index.html')); await p.evaluate(([t, c]) => window.load(t, c), [T, cfg]);
  const ff = spawn('ffmpeg', ['-loglevel', 'error', '-y', '-f', 'image2pipe', '-framerate', String(T.fps), '-vcodec', 'mjpeg', '-i', '-', '-i', audio,
    '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-pix_fmt', 'yuv420p', '-r', String(T.fps), '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart', '-shortest', out],
    { stdio: ['pipe', 'inherit', 'inherit'] });
  const done = new Promise(r => ff.on('close', r));
  const frames = Math.ceil(T.duration * T.fps);
  for (let f = 0; f < frames; f++) {
    const jpg = Buffer.from(await p.evaluate(i => window.frame(i, 0.92), f), 'base64');
    if (!ff.stdin.write(jpg)) await new Promise(r => ff.stdin.once('drain', r));
  }
  ff.stdin.end(); await done; await b.close(); console.log('done', out);
})();
