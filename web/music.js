import {
  ALL_STEMS,
  analyzePromptLive,
  clampRegion,
  formatTime,
  insertSectionTag,
  lrcToText,
} from '/music-logic.js';

const $ = id => document.getElementById(id);

const state = {
  mode: 'text2music',
  deck: 'repaint',
  soundtrackPreset: 'podcast_bed',
  currentTrack: null,
  region: { start: 0, end: 6 },
  waveformPeaks: [],
  dragging: false,
  dragAnchor: 0,
  ducking: false,
  mediaRecorder: null,
  recordedB64: null,
  config: null,
};

// --- Auth header helper ---------------------------------------------------------------------
function authHeaders() {
  const token = localStorage.getItem('voxa-access-token') || '';
  return token ? { Authorization: 'Bearer ' + token } : {};
}

// --- IndexedDB Shared Voxa Soundtrack Library -----------------------------------------------
function openLibDB() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open('voxa-music-library', 1);
    req.onupgradeneeded = () => {
      if (!req.result.objectStoreNames.contains('tracks')) {
        req.result.createObjectStore('tracks', { keyPath: 'id' });
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function saveTrackToLibrary(track) {
  const db = await openLibDB();
  return new Promise((resolve, reject) => {
    const tx = db.transaction('tracks', 'readwrite');
    tx.objectStore('tracks').put({ ...track, savedAt: Date.now() });
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
}

async function loadLibrary() {
  try {
    const db = await openLibDB();
    return await new Promise((resolve, reject) => {
      const tx = db.transaction('tracks', 'readonly');
      const req = tx.objectStore('tracks').getAll();
      req.onsuccess = () => resolve((req.result || []).sort((a, b) => (b.savedAt || 0) - (a.savedAt || 0)));
      req.onerror = () => reject(req.error);
    });
  } catch {
    return [];
  }
}

// --- Zero-Cost Client-Side Interactive Demo Track Generator ---------------------------------
function makeDemoTrackWav(bpm = 86, isMinor = true, dur = 10) {
  const sr = 22050;
  const n = Math.floor(sr * dur);
  const buf = new ArrayBuffer(44 + n * 4);
  const dv = new DataView(buf);
  const str = (off, s) => { for (let i = 0; i < s.length; i++) dv.setUint8(off + i, s.charCodeAt(i)); };
  str(0, 'RIFF'); dv.setUint32(4, 36 + n * 4, true); str(8, 'WAVE');
  str(12, 'fmt '); dv.setUint32(16, 16, true); dv.setUint16(20, 1, true);
  dv.setUint16(22, 2, true); dv.setUint32(24, sr, true); dv.setUint32(28, sr * 4, true);
  dv.setUint16(32, 4, true); dv.setUint16(34, 16, true);
  str(36, 'data'); dv.setUint32(40, n * 4, true);

  const beat = 60 / bpm;
  const chords = isMinor
    ? [[220, 261.6, 329.6], [196, 233.1, 293.7], [174.6, 220, 261.6], [164.8, 207.7, 246.9]]
    : [[261.6, 329.6, 392.0], [196, 246.9, 293.7], [220, 261.6, 329.6], [174.6, 220, 261.6]];
  const peaks = new Float32Array(96);
  for (let i = 0; i < n; i++) {
    const t = i / sr;
    const ch = chords[Math.floor(t / (beat * 4)) % chords.length];
    const bp = (t % beat) / beat;
    const pad = (Math.sin(2 * Math.PI * ch[0] * t) + Math.sin(2 * Math.PI * ch[1] * t) + Math.sin(2 * Math.PI * ch[2] * t)) * 0.13;
    const kick = Math.sin(2 * Math.PI * (90 * Math.exp(-bp * 10) + 40) * t) * 0.25 * Math.exp(-bp * 13);
    const mel = Math.sin(2 * Math.PI * ch[Math.floor(t / (beat * 0.5)) % 3] * 2 * t) * 0.1 * Math.exp(-((t % (beat * 0.5)) / (beat * 0.5)) * 3);
    const env = Math.min(1, t / 0.15) * (t > dur - 1.2 ? Math.max(0, (dur - t) / 1.2) : 1);
    const l = Math.max(-1, Math.min(1, (pad + kick + mel) * env));
    const r = Math.max(-1, Math.min(1, (pad * 0.92 + kick + mel * 1.08) * env));
    dv.setInt16(44 + i * 4, l * 24000, true);
    dv.setInt16(44 + i * 4 + 2, r * 24000, true);
    const bin = Math.min(95, Math.floor((i / n) * 96));
    peaks[bin] = Math.max(peaks[bin], Math.abs(l));
  }
  return { url: URL.createObjectURL(new Blob([buf], { type: 'audio/wav' })), peaks: Array.from(peaks), duration: dur };
}

function loadDemoTrack(kind = 'lofi') {
  const isLofi = kind === 'lofi';
  const demo = makeDemoTrackWav(isLofi ? 86 : 118, isLofi, 10);
  setActiveTrack({
    id: 'demo-' + kind,
    title: isLofi ? 'Demo · Late-Night Cairo Lo-Fi Bed' : 'Demo · Neon Skyline Synth-Pop',
    audio_url: demo.url,
    duration: demo.duration,
    bpm: isLofi ? 86 : 118,
    keyscale: isLofi ? 'A minor' : 'G major',
    engine: 'Interactive Demo (0 GPU cost)',
    seed: isLofi ? 42086 : 77118,
    peaks: demo.peaks,
    lrc: isLofi
      ? [
          { time: 0, end: 3.3, text: '[Intro] Warm Rhodes & muted kick' },
          { time: 3.3, end: 6.6, text: '[Loop Bed] Open midrange for podcast hosts' },
          { time: 6.6, end: 10.0, text: '[Outro] Clean crossfade ready' },
        ]
      : [
          { time: 0, end: 2.5, text: '[Verse 1] City lights hum softly on the studio glass' },
          { time: 2.5, end: 5.0, text: 'Static turns to rhythm as the evening wakes' },
          { time: 5.0, end: 7.5, text: '[Chorus] TURN THE VOLUME UP AND LET THE MELODY RUN' },
          { time: 7.5, end: 10.0, text: '(oh, let it run) Making magic in the lab tonight' },
        ],
    stems: {},
  });
}

// --- Waveform Canvas & Region Selection -----------------------------------------------------
function drawWaveform() {
  const canvas = $('wave-canvas');
  const ctx = canvas.getContext('2d');
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);

  const tr = state.currentTrack;
  const dur = tr ? Math.max(1, tr.duration) : 10;
  const peaks = state.waveformPeaks.length ? state.waveformPeaks : Array(96).fill(0.35);

  // Selected region highlight
  const rStart = Math.max(0, state.region.start) / dur;
  const rEnd = (state.region.end === -1 ? dur : state.region.end) / dur;
  ctx.fillStyle = 'rgba(139, 92, 246, 0.22)';
  ctx.fillRect(rStart * w, 0, Math.max(4, (rEnd - rStart) * w), h);
  ctx.strokeStyle = 'rgba(167, 139, 250, 0.8)';
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(rStart * w, 0); ctx.lineTo(rStart * w, h);
  ctx.moveTo(rEnd * w, 0); ctx.lineTo(rEnd * w, h);
  ctx.stroke();

  // Bars
  const audio = $('audio-el');
  const progress = dur > 0 ? (audio.currentTime || 0) / dur : 0;
  const barW = w / peaks.length;
  for (let i = 0; i < peaks.length; i++) {
    const bh = Math.max(6, peaks[i] * (h * 0.82));
    const x = i * barW + 1;
    const y = (h - bh) / 2;
    ctx.fillStyle = (i / peaks.length) <= progress ? '#22d3ee' : 'rgba(203, 213, 225, 0.45)';
    ctx.fillRect(x, y, Math.max(2, barW - 2.5), bh);
  }
}

function updateRegion(start, end) {
  const dur = state.currentTrack ? state.currentTrack.duration : 10;
  state.region = clampRegion(start, end, dur);
  $('rp-start').value = state.region.start;
  $('rp-end').value = state.region.end;
  $('region-readout').textContent = state.region.end === -1
    ? `Region: ${formatTime(state.region.start)} → End (Extend)`
    : `Region: ${formatTime(state.region.start)} – ${formatTime(state.region.end)}`;
  drawWaveform();
}

function setActiveTrack(track) {
  state.currentTrack = track;
  state.waveformPeaks = track.peaks || Array.from({ length: 96 }, (_, i) => 0.25 + 0.55 * Math.abs(Math.sin(i * 0.28 + (track.seed || 1))));
  $('track-title').textContent = track.title || 'Untitled Track';
  $('track-meta').textContent = `${track.bpm || '—'} BPM · ${track.keyscale || 'Auto'} · ${track.engine || 'ACE-Step 1.5 XL'} · Seed ${track.seed || '—'}`;
  const audio = $('audio-el');
  audio.src = track.audio_url;
  $('time-readout').textContent = `0:00 / ${formatTime(track.duration)}`;
  updateRegion(0, Math.min(6, track.duration || 6));
  renderLrc(track.lrc || []);
  renderStems(track.stems || {}, track.stems_zip_url);
}

function renderLrc(lrc) {
  const box = $('lrc-box');
  box.innerHTML = '';
  lrc.forEach((row, idx) => {
    const div = document.createElement('div');
    div.className = 'lrc-line';
    div.dataset.idx = idx;
    div.innerHTML = `<span class="ts">${formatTime(row.time)}</span><span>${row.text}</span>`;
    div.addEventListener('click', () => {
      updateRegion(row.time, row.end || row.time + 4);
      $('rp-lyrics').value = row.text;
      const audio = $('audio-el');
      audio.currentTime = row.time;
      document.querySelectorAll('.lrc-line').forEach(el => el.classList.toggle('active', el === div));
    });
    box.appendChild(div);
  });
}

function renderStems(stems, zipUrl) {
  const list = $('stems-list');
  const keys = Object.keys(stems || {});
  if (!keys.length) {
    list.innerHTML = '<p class="dim" style="font-size:13px;margin:0">Extract any of the 12 ACE-Step stems or a full 6-stem pack to solo/mute layers and download a ZIP.</p>';
    return;
  }
  list.innerHTML = '';
  keys.forEach(name => {
    const row = document.createElement('div');
    row.className = 'stem-row';
    row.innerHTML = `<b>${name}</b><audio controls src="${stems[name]}" style="height:30px;flex:1;max-width:260px"></audio><a class="small" href="${stems[name]}" download="${name}.wav">WAV</a>`;
    list.appendChild(row);
  });
  if (zipUrl) {
    const z = document.createElement('a');
    z.className = 'btn-primary';
    z.href = zipUrl;
    z.download = 'voxa-stems-pack.zip';
    z.textContent = '⬇ Download Full Stems Pack (.ZIP)';
    z.style.textAlign = 'center';
    list.appendChild(z);
  }
}

// --- Pre-Flight Compiler Live Banner --------------------------------------------------------
function refreshPreflight() {
  const taskType = state.mode;
  const caption = taskType === 'soundtrack' ? $('st-caption').value
    : taskType === 'cover' ? $('cover-caption').value
    : taskType === 'complete' ? $('complete-caption').value
    : $('caption').value;
  const lyrics = taskType === 'cover' ? $('cover-lyrics').value : $('lyrics').value;
  const duration = taskType === 'soundtrack' ? Number($('st-duration').value) : Number($('duration').value);
  const res = analyzePromptLive({
    taskType,
    caption,
    lyrics,
    instrumental: taskType === 'soundtrack' ? true : $('instrumental').checked,
    bpm: $('bpm').value,
    keyscale: $('keyscale').value,
    timesignature: $('timesig').value,
    duration,
    quality: $('quality').value,
  });
  $('preflight-route').innerHTML = `Engine: <b>${res.checkpoint}</b> · Cost: <b>${res.creditCost} credit${res.creditCost === 1 ? '' : 's'}</b>`;
  const notes = [];
  if (res.extracted.bpm) notes.push(`Auto-extracted BPM: ${res.extracted.bpm}`);
  if (res.extracted.keyscale) notes.push(`Auto-extracted Key: ${res.extracted.keyscale}`);
  if (res.extracted.timesignature) notes.push(`Auto-extracted Time Sig: ${res.extracted.timesignature}`);
  notes.push(...res.warnings);
  $('preflight-notes').textContent = notes.join(' · ') || 'Pre-Flight check clean — structured ACE-Step metadata ready.';
  $('preflight-box').classList.toggle('warn', res.warnings.length > 0);
  $('generate-btn').textContent = `Generate Music (${res.creditCost} credit${res.creditCost === 1 ? '' : 's'})`;
}

// --- API Calls & Polling --------------------------------------------------------------------
let authMode = 'register';
let authPendingAction = null;

function openAuthModal(onSuccess = null) {
  authPendingAction = onSuccess;
  $('auth-err').textContent = '';
  $('auth-modal').showModal();
}

async function refreshCredits() {
  try {
    const r = await fetch('/api/music/credits', { headers: authHeaders(), cache: 'no-store' });
    const d = await r.json();
    const c = d.credits || { total: 0, monthly: 0, pack: 0 };
    if (d.auth_enabled && !d.signed_in) {
      $('credit-pill').textContent = 'Sign in for 4 Free Welcome Credits';
      $('auth-open-btn').hidden = false;
      $('logout-btn').hidden = true;
      $('portal-btn').hidden = true;
    } else {
      const who = d.email ? `${d.email} · ` : '';
      $('credit-pill').textContent = `${who}${c.total} credits (${c.monthly} plan · ${c.pack} pack)`;
      $('auth-open-btn').hidden = true;
      $('logout-btn').hidden = !d.signed_in;
      $('portal-btn').hidden = !d.has_portal;
    }
  } catch {
    $('credit-pill').textContent = 'Credits unavailable';
  }
}

async function fileToBase64(file) {
  if (!file) return null;
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

async function submitMusicJob(payload, statusEl) {
  statusEl.textContent = 'Submitting to Voxa Audio Lab…';
  const r = await fetch('/api/music/submit', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(payload),
  });
  const data = await r.json().catch(() => ({}));
  if (r.status === 401) {
    statusEl.textContent = data.error || 'Sign in to generate music.';
    openAuthModal(() => submitMusicJob(payload, statusEl));
    return null;
  }
  if (!r.ok) {
    statusEl.textContent = data.error || 'Generation failed.';
    return null;
  }
  refreshCredits();
  const jobId = data.job.id;
  statusEl.textContent = data.job.stage || 'Synthesizing…';
  for (let i = 0; i < 180; i++) {
    await new Promise(res => setTimeout(res, 750));
    const jr = await fetch(`/api/music/job/${jobId}`, { cache: 'no-store' });
    const job = await jr.json();
    statusEl.textContent = job.stage || job.status;
    if (job.status === 'done') {
      const tr = {
        id: job.id,
        title: job.title,
        ...job.result,
      };
      setActiveTrack(tr);
      await saveTrackToLibrary(tr);
      renderLibrary();
      statusEl.textContent = `Done on ${job.checkpoint}!`;
      return tr;
    }
    if (job.status === 'error') {
      refreshCredits();
      statusEl.textContent = `Error: ${job.error}${job.refunded ? ' (credits refunded)' : ''}`;
      return null;
    }
  }
  statusEl.textContent = 'Timed out waiting for job.';
  return null;
}

// --- Speech-Ducking Preview (Web Audio API) -------------------------------------------------
async function toggleSpeechDucking() {
  const audio = $('audio-el');
  if (audio.paused) await audio.play().catch(() => {});
  state.ducking = !state.ducking;
  audio.volume = state.ducking ? 0.25 : 1.0;
  $('duck-btn').textContent = state.ducking ? '🎙 Ducking Active (-12 dB)' : '🎙 Test Speech Ducking';
  if (state.ducking && 'speechSynthesis' in window) {
    const u = new SpeechSynthesisUtterance('Welcome back to Voxa Audio Lab. Notice how cleanly your soundtrack bed ducks beneath the host voice.');
    u.onend = () => { state.ducking = false; audio.volume = 1.0; $('duck-btn').textContent = '🎙 Test Speech Ducking'; };
    speechSynthesis.cancel();
    speechSynthesis.speak(u);
  }
}

// --- 0-Credit Client-Side Lyric Video Exporter ----------------------------------------------
async function exportLyricVideo() {
  const tr = state.currentTrack;
  if (!tr) return;
  const st = $('export-status');
  if (typeof MediaRecorder === 'undefined') {
    st.textContent = 'Browser video recording is not supported on this device.';
    return;
  }
  st.textContent = 'Rendering 16:9 lyric visualizer video in your browser (0 credits)…';
  const cv = document.createElement('canvas');
  cv.width = 960; cv.height = 540;
  const ctx = cv.getContext('2d');
  const stream = cv.captureStream(24);
  const rec = new MediaRecorder(stream, { mimeType: MediaRecorder.isTypeSupported('video/webm;codecs=vp9') ? 'video/webm;codecs=vp9' : 'video/webm' });
  const chunks = [];
  rec.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
  rec.onstop = () => {
    const blob = new Blob(chunks, { type: 'video/webm' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `${(tr.title || 'voxa-music').replace(/[^a-z0-9-_]+/gi, '_')}_lyric_video.webm`;
    a.click();
    st.textContent = 'Lyric video downloaded! (0 credits used)';
  };
  rec.start();
  const totalFrames = 96; // 4-second animated teaser card
  for (let f = 0; f < totalFrames; f++) {
    const p = f / totalFrames;
    const g = ctx.createLinearGradient(0, 0, cv.width, cv.height);
    g.addColorStop(0, '#070514'); g.addColorStop(0.5, '#1e1145'); g.addColorStop(1, '#082032');
    ctx.fillStyle = g; ctx.fillRect(0, 0, cv.width, cv.height);
    ctx.fillStyle = '#c4b5fd'; ctx.font = '700 18px system-ui'; ctx.fillText('VOXA AUDIO LAB', 48, 56);
    ctx.fillStyle = '#ffffff'; ctx.font = '800 38px system-ui'; ctx.fillText(tr.title || 'Voxa Track', 48, 118);
    // Animated bars
    for (let b = 0; b < 48; b++) {
      const bh = 24 + 90 * Math.abs(Math.sin(b * 0.35 + p * Math.PI * 6));
      ctx.fillStyle = b % 2 ? '#8b5cf6' : '#22d3ee';
      ctx.fillRect(48 + b * 18, 290 - bh / 2, 10, bh);
    }
    const line = (tr.lrc && tr.lrc[Math.floor(p * tr.lrc.length)]) ? tr.lrc[Math.floor(p * tr.lrc.length)].text : '';
    ctx.fillStyle = '#f8fafc'; ctx.font = '600 24px system-ui'; ctx.fillText(line.slice(0, 68), 48, 460);
    await new Promise(r => setTimeout(r, 40));
  }
  rec.stop();
}

async function renderLibrary() {
  const items = await loadLibrary();
  const ul = $('lib-list');
  ul.innerHTML = '';
  if (!items.length) {
    ul.innerHTML = '<li><span class="dim">Your generated songs &amp; podcast soundtracks appear here.</span><button class="small" type="button" id="load-pop-demo">Load Synth-Pop Demo</button></li>';
    const b = $('load-pop-demo');
    if (b) b.addEventListener('click', () => loadDemoTrack('pop'));
    return;
  }
  items.slice(0, 12).forEach(tr => {
    const li = document.createElement('li');
    li.innerHTML = `<div><b>${tr.title || 'Track'}</b><div class="dim" style="font-size:12px">${tr.bpm || '—'} BPM · ${tr.keyscale || 'Auto'} · ${formatTime(tr.duration)}</div></div>`;
    const btn = document.createElement('button');
    btn.className = 'small';
    btn.type = 'button';
    btn.textContent = 'Load';
    btn.addEventListener('click', () => setActiveTrack(tr));
    li.appendChild(btn);
    ul.appendChild(li);
  });
}

// --- Boot & Event Wiring --------------------------------------------------------------------
async function init() {
  // Populate stems selects
  ALL_STEMS.forEach(s => {
    $('lego-track').add(new Option(s, s));
    $('extract-track').add(new Option(s, s));
  });

  // Load config from server
  const cfg = await fetch('/api/music/config', { cache: 'no-store' }).then(r => r.json()).catch(() => ({}));
  state.config = cfg;
  $('engine-badge').textContent = cfg.gpu_connected
    ? 'Modal L4 · ACE-Step 1.5 XL Live'
    : 'Local Preview Synth · Ready for Modal L4 GPU';

  (cfg.vocal_presets || []).forEach(v => $('vocal-preset').add(new Option(v.name, v.id)));

  // Soundtrack preset cards
  const spWrap = $('soundtrack-presets');
  Object.entries(cfg.soundtrack_presets || {}).forEach(([key, p]) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'preset-card' + (key === state.soundtrackPreset ? ' active' : '');
    btn.innerHTML = `<b>${p.label}</b><small>${p.duration}s · ${p.bpm} BPM · ${p.keyscale}${p.loop ? ' · Seamless Loop' : ''}</small>`;
    btn.addEventListener('click', () => {
      state.soundtrackPreset = key;
      spWrap.querySelectorAll('.preset-card').forEach(c => c.classList.toggle('active', c === btn));
      $('st-caption').value = p.caption;
      $('st-duration').value = p.duration;
      $('st-fade').value = p.fade_out;
      $('st-loop').checked = !!p.loop;
      refreshPreflight();
    });
    spWrap.appendChild(btn);
    if (key === state.soundtrackPreset) {
      $('st-caption').value = p.caption;
      $('st-duration').value = p.duration;
      $('st-fade').value = p.fade_out;
      $('st-loop').checked = !!p.loop;
    }
  });

  // Mode tabs
  document.querySelectorAll('.mode-tabs button').forEach(btn => {
    btn.addEventListener('click', () => {
      state.mode = btn.dataset.mode;
      document.querySelectorAll('.mode-tabs button').forEach(b => b.classList.toggle('active', b === btn));
      document.querySelectorAll('.mode-pane').forEach(p => { p.hidden = p.id !== 'pane-' + state.mode; });
      refreshPreflight();
    });
  });

  // Deck tabs
  document.querySelectorAll('.deck-tabs button').forEach(btn => {
    btn.addEventListener('click', () => {
      state.deck = btn.dataset.deck;
      document.querySelectorAll('.deck-tabs button').forEach(b => b.classList.toggle('active', b === btn));
      document.querySelectorAll('.deck-pane').forEach(p => { p.hidden = p.id !== 'deck-' + state.deck; });
    });
  });

  // Section chips & complete instrument chips
  document.querySelectorAll('#section-chips .chip').forEach(c => {
    c.addEventListener('click', () => {
      $('lyrics').value = insertSectionTag($('lyrics').value, c.dataset.tag);
      refreshPreflight();
    });
  });
  document.querySelectorAll('#complete-tracks .chip').forEach(c => {
    c.addEventListener('click', () => c.classList.toggle('active'));
  });

  // Live pre-flight inputs
  ['caption', 'lyrics', 'instrumental', 'bpm', 'keyscale', 'timesig', 'duration', 'quality',
    'st-caption', 'st-duration', 'cover-caption', 'cover-lyrics', 'complete-caption'].forEach(id => {
    const el = $(id);
    if (el) el.addEventListener('input', refreshPreflight);
    if (el) el.addEventListener('change', refreshPreflight);
  });
  $('cover-strength').addEventListener('input', () => { $('cover-lock-val').textContent = $('cover-strength').value; });

  // 0-credit Draft Lyrics
  $('draft-btn').addEventListener('click', async () => {
    const idea = $('idea-input').value.trim();
    if (!idea) { $('gen-status').textContent = 'Enter a 1-line idea first.'; return; }
    $('gen-status').textContent = 'Drafting song blueprint (0 credits)…';
    const r = await fetch('/api/music/draft', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ idea, instrumental: $('instrumental').checked, vocal_language: $('vocal-lang').value }),
    });
    const bp = await r.json();
    if (r.ok) {
      $('caption').value = bp.caption || '';
      $('lyrics').value = bp.lyrics || '';
      if (bp.bpm) $('bpm').value = bp.bpm;
      if (bp.keyscale) $('keyscale').value = bp.keyscale;
      if (bp.duration) $('duration').value = bp.duration;
      $('gen-status').textContent = 'Blueprint drafted! Edit anything, then click Generate.';
      refreshPreflight();
    }
  });

  // 0-credit Analyze Track
  $('analyze-btn').addEventListener('click', async () => {
    const file = $('cover-file').files[0];
    $('analyze-status').textContent = 'Analyzing track…';
    const b64 = file ? await fileToBase64(file) : null;
    const r = await fetch('/api/music/analyze', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ src_audio_b64: b64, filename: file ? file.name : '' }),
    });
    const info = await r.json();
    if (r.ok) {
      $('cover-caption').value = info.caption || '';
      $('cover-lyrics').value = info.lyrics || '';
      $('analyze-status').textContent = `Detected ${info.bpm} BPM · ${info.keyscale} · ${info.duration}s`;
    }
  });

  // Mic recorder for Voice -> Band
  $('mic-btn').addEventListener('click', async () => {
    if (state.mediaRecorder && state.mediaRecorder.state === 'recording') {
      state.mediaRecorder.stop();
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const rec = new MediaRecorder(stream);
      const chunks = [];
      rec.ondataavailable = e => chunks.push(e.data);
      rec.onstop = async () => {
        stream.getTracks().forEach(t => t.stop());
        state.recordedB64 = await fileToBase64(new Blob(chunks, { type: 'audio/webm' }));
        $('mic-btn').textContent = '🎙 Record Vocal Hook';
        $('mic-status').textContent = 'Vocal hook recorded and ready for Voice → Band!';
      };
      state.mediaRecorder = rec;
      rec.start();
      $('mic-btn').textContent = '⏹ Stop Recording';
      $('mic-status').textContent = 'Recording… sing or hum your hook.';
    } catch {
      $('mic-status').textContent = 'Microphone permission denied — upload a WAV/MP3 clip instead.';
    }
  });

  // Main Generate Button
  $('generate-btn').addEventListener('click', async () => {
    const mode = state.mode;
    const payload = { task_type: mode };
    if (mode === 'text2music') {
      Object.assign(payload, {
        caption: $('caption').value,
        lyrics: $('lyrics').value,
        instrumental: $('instrumental').checked,
        vocal_language: $('vocal-lang').value,
        vocal_preset: $('vocal-preset').value,
        quality: $('quality').value,
        bpm: $('bpm').value || null,
        keyscale: $('keyscale').value || null,
        timesignature: $('timesig').value,
        duration: Number($('duration').value) || 90,
        seed: Number($('seed').value),
        ref_audio_b64: await fileToBase64($('ref-audio').files[0]),
      });
    } else if (mode === 'soundtrack') {
      Object.assign(payload, {
        soundtrack_preset: state.soundtrackPreset,
        caption: $('st-caption').value,
        instrumental: true,
        duration: Number($('st-duration').value) || 60,
        fade_out: Number($('st-fade').value) || 0,
        loop: $('st-loop').checked,
      });
    } else if (mode === 'cover') {
      Object.assign(payload, {
        caption: $('cover-caption').value || 'modern studio remix',
        lyrics: $('cover-lyrics').value,
        audio_cover_strength: Number($('cover-strength').value),
        src_audio_b64: await fileToBase64($('cover-file').files[0]),
        src_job_id: state.currentTrack && !state.currentTrack.id.startsWith('demo-') ? state.currentTrack.id : null,
      });
    } else if (mode === 'complete') {
      const insts = Array.from(document.querySelectorAll('#complete-tracks .chip.active')).map(c => c.dataset.inst);
      Object.assign(payload, {
        caption: $('complete-caption').value || 'warm live studio band accompaniment',
        complete_tracks: insts,
        src_audio_b64: (await fileToBase64($('complete-file').files[0])) || state.recordedB64,
        src_job_id: state.currentTrack && !state.currentTrack.id.startsWith('demo-') ? state.currentTrack.id : null,
      });
    }
    await submitMusicJob(payload, $('gen-status'));
  });

  // Production Deck actions
  $('rp-extend-btn').addEventListener('click', () => updateRegion(Math.max(0, (state.currentTrack?.duration || 10) - 3), -1));
  $('rp-start').addEventListener('change', () => updateRegion($('rp-start').value, $('rp-end').value));
  $('rp-end').addEventListener('change', () => updateRegion($('rp-start').value, $('rp-end').value));

  $('rp-run-btn').addEventListener('click', () => submitMusicJob({
    task_type: 'repaint',
    caption: $('caption').value || state.currentTrack?.title || 'seamless repaint',
    lyrics: $('rp-lyrics').value,
    repainting_start: Number($('rp-start').value),
    repainting_end: Number($('rp-end').value),
    src_job_id: state.currentTrack && !state.currentTrack.id.startsWith('demo-') ? state.currentTrack.id : null,
  }, $('gen-status')));

  $('lego-run-btn').addEventListener('click', () => submitMusicJob({
    task_type: 'lego',
    track_name: $('lego-track').value,
    caption: $('lego-caption').value || `expressive ${$('lego-track').value} overdub`,
    repainting_start: Number($('rp-start').value),
    repainting_end: Number($('rp-end').value),
    src_job_id: state.currentTrack && !state.currentTrack.id.startsWith('demo-') ? state.currentTrack.id : null,
  }, $('gen-status')));

  $('extract-one-btn').addEventListener('click', () => submitMusicJob({
    task_type: 'extract',
    track_name: $('extract-track').value,
    src_job_id: state.currentTrack && !state.currentTrack.id.startsWith('demo-') ? state.currentTrack.id : null,
  }, $('gen-status')));

  $('extract-pack-btn').addEventListener('click', () => submitMusicJob({
    task_type: 'extract_pack',
    src_job_id: state.currentTrack && !state.currentTrack.id.startsWith('demo-') ? state.currentTrack.id : null,
  }, $('gen-status')));

  // Audio playback + waveform drag
  const audio = $('audio-el');
  $('play-btn').addEventListener('click', () => {
    if (audio.paused) { audio.play(); $('play-btn').textContent = '⏸ Pause'; }
    else { audio.pause(); $('play-btn').textContent = '▶ Play'; }
  });
  audio.addEventListener('timeupdate', () => {
    $('time-readout').textContent = `${formatTime(audio.currentTime)} / ${formatTime(state.currentTrack?.duration || audio.duration || 0)}`;
    drawWaveform();
  });
  audio.addEventListener('ended', () => { $('play-btn').textContent = '▶ Play'; });

  const wave = $('wave-canvas');
  const posSec = e => {
    const rect = wave.getBoundingClientRect();
    const frac = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    return frac * (state.currentTrack?.duration || 10);
  };
  wave.addEventListener('pointerdown', e => {
    state.dragging = true;
    state.dragAnchor = posSec(e);
    audio.currentTime = state.dragAnchor;
    drawWaveform();
  });
  wave.addEventListener('pointermove', e => {
    if (!state.dragging) return;
    const cur = posSec(e);
    if (Math.abs(cur - state.dragAnchor) > 0.3) {
      updateRegion(Math.min(state.dragAnchor, cur), Math.max(state.dragAnchor, cur));
    }
  });
  window.addEventListener('pointerup', () => { state.dragging = false; });

  $('duck-btn').addEventListener('click', toggleSpeechDucking);
  $('video-btn').addEventListener('click', exportLyricVideo);
  $('dl-wav-btn').addEventListener('click', () => {
    if (!state.currentTrack) return;
    const a = document.createElement('a');
    a.href = state.currentTrack.audio_url;
    a.download = `${(state.currentTrack.title || 'voxa-music').replace(/[^a-z0-9-_]+/gi, '_')}.wav`;
    a.click();
  });
  $('dl-lrc-btn').addEventListener('click', () => {
    if (!state.currentTrack) return;
    const blob = new Blob([lrcToText(state.currentTrack.lrc)], { type: 'text/plain;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `${(state.currentTrack.title || 'voxa-music').replace(/[^a-z0-9-_]+/gi, '_')}.lrc`;
    a.click();
  });
  $('send-voxa-btn').addEventListener('click', async () => {
    if (!state.currentTrack) return;
    await saveTrackToLibrary({ ...state.currentTrack, voxaSoundtrack: true });
    $('export-status').textContent = 'Saved to Voxa Soundtrack Library! Ready to attach in Podcasts, Audiobooks & Shows.';
    renderLibrary();
  });

  // Auth modal & account controls (only for paid Music Studio & Stripe)
  $('auth-open-btn').addEventListener('click', () => openAuthModal());
  $('auth-close-btn').addEventListener('click', () => $('auth-modal').close());
  $('tab-register').addEventListener('click', () => {
    authMode = 'register';
    $('tab-register').classList.add('active');
    $('tab-login').classList.remove('active');
    $('auth-submit-btn').textContent = 'Create Account & Claim 4 Credits';
  });
  $('tab-login').addEventListener('click', () => {
    authMode = 'login';
    $('tab-login').classList.add('active');
    $('tab-register').classList.remove('active');
    $('auth-submit-btn').textContent = 'Sign In';
  });
  $('auth-form').addEventListener('submit', async e => {
    e.preventDefault();
    $('auth-err').textContent = '';
    const r = await fetch(authMode === 'register' ? '/api/auth/register' : '/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: $('auth-email').value, password: $('auth-pass').value }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { $('auth-err').textContent = d.error || 'Could not sign in.'; return; }
    $('auth-modal').close();
    await refreshCredits();
    if (authPendingAction) { const fn = authPendingAction; authPendingAction = null; fn(); }
  });
  $('logout-btn').addEventListener('click', async () => {
    await fetch('/api/auth/logout', { method: 'POST' });
    refreshCredits();
  });
  $('portal-btn').addEventListener('click', async () => {
    const r = await fetch('/api/billing/portal', { method: 'POST', headers: authHeaders() });
    const d = await r.json().catch(() => ({}));
    if (r.ok && d.url) location.href = d.url;
  });

  // Top-up quick Stripe checkout
  const startTopup = async () => {
    const r = await fetch('/api/billing/checkout', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({ plan: 'pack_micro' }),
    });
    if (r.status === 401) { openAuthModal(startTopup); return; }
    const d = await r.json().catch(() => ({}));
    if (r.ok && d.checkout && d.checkout.url) location.href = d.checkout.url;
    else location.href = '/pricing';
  };
  $('topup-btn').addEventListener('click', startTopup);

  loadDemoTrack('lofi');
  refreshPreflight();
  refreshCredits();
  renderLibrary();
}

init();
