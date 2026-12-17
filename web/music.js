import {mountTransfers} from './forge-library.js';
import {mountSuno} from './suno.js';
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
  unlimited: false,
  mode: 'text2music',
  deck: 'export',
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
    tx.objectStore('tracks').put({ ...track, savedAt: track.savedAt || Date.now() });
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
}

async function deleteTrackFromLibrary(id) {
  const db = await openLibDB();
  return new Promise((resolve, reject) => {
    const tx = db.transaction('tracks', 'readwrite');
    tx.objectStore('tracks').delete(id);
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

// --- Starter Inspiration Prompts (1-tap fill, zero fake audio) ------------------------------
const STARTER_PROMPTS = {
  cairo: {
    caption: 'late-night Cairo indie synthwave, lush analog Juno pads, warm sub-bass, crisp gated drums, 114 BPM in A minor',
    lang: 'en',
    instrumental: false,
  },
  arabic_pop: {
    caption: 'modern Egyptian pop ballad, acoustic oud and warm guitar groove, tight modern percussion, emotive Arabic vocal, 102 BPM in D minor',
    lang: 'ar',
    instrumental: false,
  },
  indie: {
    caption: 'dreamy indie alternative rock, shimmering reverb guitars, warm live bass, driving acoustic drums, intimate vocal, 120 BPM in G major',
    lang: 'en',
    instrumental: false,
  },
  lofi: {
    caption: 'warm lo-fi chillhop beat, dusty Rhodes electric piano, vinyl crackle, soft muted kick and snare, relaxing study vibe, 84 BPM in A minor',
    lang: 'en',
    instrumental: true,
  },
};

// --- Waveform Canvas & Region Selection -----------------------------------------------------
function peaksFromPcmBuffer(samples, numBars = 220) {
  if (!samples || !samples.length) return [];
  const step = Math.max(1, Math.floor(samples.length / numBars));
  const raw = new Float32Array(numBars);
  let maxVal = 1e-6;
  for (let i = 0; i < numBars; i++) {
    const start = i * step;
    const end = Math.min(samples.length, start + step);
    let peak = 0;
    let sumSq = 0;
    const stride = Math.max(1, Math.floor((end - start) / 256));
    let count = 0;
    for (let j = start; j < end; j += stride) {
      const a = Math.abs(samples[j]);
      if (a > peak) peak = a;
      sumSq += a * a;
      count++;
    }
    const rms = count > 0 ? Math.sqrt(sumSq / count) : 0;
    const val = 0.65 * peak + 0.35 * rms;
    raw[i] = val;
    if (val > maxVal) maxVal = val;
  }
  const out = [];
  for (let i = 0; i < numBars; i++) {
    out.push(Math.max(0.05, Math.min(1, raw[i] / maxVal)));
  }
  return out;
}

function parseWavPcmFast(ab) {
  if (!ab || ab.byteLength < 44) return null;
  const view = new DataView(ab);
  if (view.getUint32(0, false) !== 0x52494646 || view.getUint32(8, false) !== 0x57415645) return null;
  let off = 12;
  let channels = 2;
  let bits = 16;
  while (off + 8 <= ab.byteLength) {
    const id = view.getUint32(off, false);
    const sz = view.getUint32(off + 4, true);
    if (id === 0x666d7420) {
      channels = view.getUint16(off + 10, true) || 2;
      bits = view.getUint16(off + 22, true) || 16;
    } else if (id === 0x64617461) {
      const dataStart = off + 8;
      const dataEnd = Math.min(ab.byteLength, dataStart + sz);
      if (bits !== 16) return null;
      const totalSamples = Math.floor((dataEnd - dataStart) / 2);
      const frames = Math.floor(totalSamples / channels);
      const stride = Math.max(1, Math.floor(frames / 88000));
      const out = new Float32Array(Math.ceil(frames / stride));
      let k = 0;
      for (let f = 0; f < frames; f += stride) {
        const bytePos = dataStart + f * channels * 2;
        if (bytePos + 2 > dataEnd) break;
        out[k++] = view.getInt16(bytePos, true) / 32768;
      }
      return out.subarray(0, k);
    }
    off += 8 + sz + (sz & 1);
  }
  return null;
}

async function computeRealWaveformPeaks(track, numBars = 220) {
  try {
    let ab = null;
    if (track.blob instanceof Blob) {
      ab = await track.blob.arrayBuffer();
    } else if (track.audio_url) {
      const res = await fetch(track.audio_url);
      if (!res.ok) return null;
      ab = await res.arrayBuffer();
    }
    if (!ab) return null;
    const fastPcm = parseWavPcmFast(ab);
    if (fastPcm && fastPcm.length > 64) {
      return peaksFromPcmBuffer(fastPcm, numBars);
    }
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    const ctx = new Ctx();
    try {
      const decoded = await ctx.decodeAudioData(ab.slice(0));
      const ch0 = decoded.getChannelData(0);
      return peaksFromPcmBuffer(ch0, numBars);
    } finally {
      ctx.close().catch(() => {});
    }
  } catch (_) {
    return null;
  }
}

function drawWaveform() {
  const canvas = $('wave-canvas');
  const ctx = canvas.getContext('2d');
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);

  const tr = state.currentTrack;
  const dur = tr ? Math.max(1, tr.duration) : 10;
  const peaks = state.waveformPeaks.length ? state.waveformPeaks : Array(220).fill(0.08);

  // Subtle center zero-crossing line
  ctx.fillStyle = 'rgba(255, 255, 255, 0.06)';
  ctx.fillRect(0, Math.floor(h / 2), w, 1);

  // Selected region highlight (Obsidian monochrome)
  const rStart = Math.max(0, state.region.start) / dur;
  const rEnd = (state.region.end === -1 ? dur : state.region.end) / dur;
  if (rEnd > rStart) {
    ctx.fillStyle = 'rgba(255, 255, 255, 0.07)';
    ctx.fillRect(rStart * w, 0, Math.max(3, (rEnd - rStart) * w), h);
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.45)';
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(rStart * w, 0); ctx.lineTo(rStart * w, h);
    ctx.moveTo(rEnd * w, 0); ctx.lineTo(rEnd * w, h);
    ctx.stroke();
  }

  // Real mirrored Rekordbox-style bars
  const audio = $('audio-el');
  const progress = dur > 0 ? Math.max(0, Math.min(1, (audio.currentTime || 0) / dur)) : 0;
  const barW = w / peaks.length;
  const drawW = Math.max(1.5, barW - 1.2);
  for (let i = 0; i < peaks.length; i++) {
    const bh = Math.max(3, peaks[i] * (h * 0.86));
    const x = i * barW;
    const y = (h - bh) / 2;
    const frac = i / peaks.length;
    ctx.fillStyle = frac <= progress ? '#fafafa' : 'rgba(255, 255, 255, 0.28)';
    ctx.fillRect(x, y, drawW, bh);
  }

  // Crisp Emerald playhead cursor
  if (progress > 0 && progress < 1) {
    const px = Math.round(progress * w);
    ctx.fillStyle = '#10b981';
    ctx.fillRect(px, 0, 2, h);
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

function selectDeck(name) {
  state.deck = name;
  document.querySelectorAll('.deck-tabs button').forEach(b => b.classList.toggle('active', b.dataset.deck === name));
  document.querySelectorAll('.deck-pane').forEach(p => { p.hidden = p.id !== 'deck-' + name; });
}

const ALBUM_COVERS = [
  '/img/cover-cat.jpg',
  '/img/cover-statue.jpg',
  '/img/cover-grandma.jpg',
  '/img/cover-knight.jpg',
  '/img/cover-diver.jpg',
  '/img/cover-desert.jpg',
];

function trackCoverUrl(track) {
  if (track && track.cover_url) return track.cover_url;
  const key = String((track && (track.id || track.title)) || '0');
  let h = 0;
  for (let i = 0; i < key.length; i++) h = ((h * 31) + key.charCodeAt(i)) >>> 0;
  return ALBUM_COVERS[h % ALBUM_COVERS.length];
}

function setActiveTrack(track, opts = {}) {
  if (state.currentTrack?.suno && state.currentTrack !== track) {
    URL.revokeObjectURL(state.currentTrack.audio_url);
    URL.revokeObjectURL(state.currentTrack.dawproject_url);
  }
  $('open-forge-btn').textContent = track.suno ? 'Download Forge project' : 'Open in Voxa Forge → Ableton';
  state.currentTrack = track;
  $('stage-card').hidden = false;
  state.waveformPeaks = Array.isArray(track.peaks) && track.peaks.length >= 64 ? track.peaks : [];
  if (!state.waveformPeaks.length) {
    const trackId = track.id;
    computeRealWaveformPeaks(track, 220).then(realPeaks => {
      if (!realPeaks || !realPeaks.length) return;
      track.peaks = realPeaks;
      if (state.currentTrack && state.currentTrack.id === trackId) {
        state.waveformPeaks = realPeaks;
        drawWaveform();
      }
    });
  }
  if ($('track-cover')) $('track-cover').src = trackCoverUrl(track);
  $('track-title').textContent = track.title || 'Untitled Track';
  const dprPill = $('dpr100-pill');
  if (dprPill) {
    if (track.dpr100 && typeof track.dpr100.score === 'number') {
      const d = track.dpr100;
      dprPill.hidden = false;
      dprPill.textContent = (track.suno ? 'Preview · ' : '') + `DPR-100 ${d.score.toFixed(1)} (${d.grade}) · ${d.true_peak_dbtp >= 0 ? '+' : ''}${d.true_peak_dbtp} dBTP · ${d.lufs} LUFS${d.clipped ? ' ⚠ CLIP' : ''}`;
      dprPill.style.borderColor = d.clipped ? 'rgba(248,113,113,.55)' : 'rgba(52,211,153,.45)';
      dprPill.style.color = d.clipped ? '#fca5a5' : '#6ee7b7';
    } else {
      dprPill.hidden = true;
    }
  }
  $('track-meta').textContent = `${track.bpm || '—'} BPM · ${track.keyscale || 'Auto'} · ${formatTime(track.duration)} · ${track.engine || 'ACE-Step 1.5 XL'}`;
  const audio = $('audio-el');
  audio.pause();
  audio.src = track.audio_url;
  $('play-btn').textContent = '▶ Play';
  $('time-readout').textContent = `0:00 / ${formatTime(track.duration)}`;
  updateRegion(0, Math.min(6, track.duration || 6));
  renderLrc(track.lrc || []);
  renderStems(track.stems || {}, track.stems_zip_url);
  if (opts.deck) selectDeck(opts.deck);
  if (opts.autoplay) {
    audio.play().then(() => { $('play-btn').textContent = '⏸ Pause'; }).catch(() => {});
  }
  renderLibrary();
  $('stage-card').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

function renderLrc(lrc) {
  const box = $('lrc-box');
  box.innerHTML = '';
  const rows = (lrc || []).filter(r => r && r.text && r.text.trim());
  box.hidden = rows.length === 0;
  rows.forEach((row, idx) => {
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
  if (state.unlimited) res.creditCost = 0;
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
    state.unlimited = Boolean(d.signed_in && c.unlimited);
    refreshPreflight();
    if (d.auth_enabled && !d.signed_in) {
      $('credit-pill').textContent = 'Sign in for 4 Free Welcome Credits';
      $('auth-open-btn').hidden = false;
      $('logout-btn').hidden = true;
      $('portal-btn').hidden = true;
    } else {
      const who = d.email ? `${d.email} · ` : '';
      $('credit-pill').textContent = state.unlimited
        ? `${who}Unlimited tester`
        : `${who}${c.total} credits (${c.monthly} plan · ${c.pack} pack)`;
      $('auth-open-btn').hidden = true;
      $('logout-btn').hidden = !d.signed_in;
      $('portal-btn').hidden = !d.has_portal;
    }
  } catch {
    state.unlimited = false;
    refreshPreflight();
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
  const genBtn = $('generate-btn');
  const progBox = $('gen-progress');
  const stageEl = $('gen-stage');
  const timerEl = $('gen-timer');
  const barEl = $('gen-bar');
  const origLabel = genBtn.textContent;
  const t0 = Date.now();
  let timer = null;

  const setBusy = (busy, label = '') => {
    genBtn.disabled = busy;
    genBtn.style.opacity = busy ? '0.72' : '1';
    if (progBox) progBox.hidden = !busy;
    if (busy) {
      statusEl.textContent = '';
      if (stageEl && label) stageEl.textContent = label;
      if (barEl) barEl.style.width = '14%';
      if (timerEl) timerEl.textContent = '0:00';
      genBtn.textContent = '⏳ Generating… 0:00';
      timer = setInterval(() => {
        const sec = Math.floor((Date.now() - t0) / 1000);
        const ts = formatTime(sec);
        if (timerEl) timerEl.textContent = ts;
        genBtn.textContent = `⏳ Generating… ${ts}`;
        if (barEl) {
          const pct = Math.min(92, 14 + sec * 2.2);
          barEl.style.width = `${pct}%`;
        }
      }, 500);
    } else {
      if (timer) clearInterval(timer);
      genBtn.textContent = origLabel;
      refreshPreflight();
    }
  };

  setBusy(true, 'Submitting to Voxa Audio Lab…');
  try {
    const r = await fetch('/api/music/submit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify(payload),
    });
    const data = await r.json().catch(() => ({}));
    if (r.status === 401) {
      setBusy(false);
      statusEl.textContent = data.error || 'Sign in to generate music.';
      openAuthModal(() => submitMusicJob(payload, statusEl));
      return null;
    }
    if (!r.ok) {
      setBusy(false);
      statusEl.textContent = data.error || 'Generation failed.';
      return null;
    }
    refreshCredits();
    const jobId = data.job.id;
    if (stageEl) stageEl.textContent = data.job.stage || 'Synthesizing on ACE-Step 1.5 XL…';
    for (let i = 0; i < 360; i++) {
      await new Promise(res => setTimeout(res, 750));
      const jr = await fetch(`/api/music/job/${jobId}`, { cache: 'no-store' });
      const job = await jr.json();
      if (stageEl) stageEl.textContent = job.stage || job.status;
      if (job.status === 'done') {
        if (barEl) barEl.style.width = '100%';
        // Download WAV Blob once and store locally in IndexedDB so library never expires
        let blob = null;
        let localUrl = job.result.audio_url;
        try {
          const ar = await fetch(job.result.audio_url);
          if (ar.ok) {
            blob = await ar.blob();
            localUrl = URL.createObjectURL(blob);
          }
        } catch {}
        const tr = { id: job.id, title: job.title, ...job.result, audio_url: localUrl, blob, savedAt: Date.now() };
        setBusy(false);
        await saveTrackToLibrary(tr);
        setActiveTrack(tr, { deck: 'export' });
        statusEl.textContent = `✓ Done on ${job.checkpoint}! Added to Your Music Library.`;
        return tr;
      }
      if (job.status === 'error') {
        setBusy(false);
        refreshCredits();
        statusEl.textContent = `Error: ${job.error}${job.refunded ? ' (credits automatically refunded)' : ''}`;
        return null;
      }
    }
    setBusy(false);
    statusEl.textContent = 'Timed out waiting for GPU. Please try again.';
    return null;
  } catch (e) {
    setBusy(false);
    statusEl.textContent = `Network error: ${e.message || e}`;
    return null;
  }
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

function safeSlug(title) {
  return (title || 'voxa-track').replace(/[^a-z0-9-_]+/gi, '_').replace(/^_+|_+$/g, '') || 'voxa-track';
}

function triggerBlobDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

async function downloadTrackFormat(track, fmt, btnEl) {
  if (!track) return;
  const st = $('export-status');
  const slug = safeSlug(track.title);
  const extMap = { wav: 'wav', wav24: 'wav', mp3: 'mp3', mp3_192: 'mp3', flac: 'flac', ogg: 'ogg', aiff: 'aiff', m4a: 'm4a' };
  const ext = extMap[fmt] || 'wav';
  const suffix = fmt === 'wav24' ? '_24bit' : fmt === 'mp3_192' ? '_192k' : '';
  const filename = `${slug}${suffix}.${ext}`;

  // Instant local download for 16-bit WAV when Blob is already cached
  if (fmt === 'wav' && track.blob) {
    triggerBlobDownload(track.blob, filename);
    if (st) st.textContent = `✓ Downloaded ${filename} (48 kHz Stereo WAV)`;
    return;
  }

  if (btnEl) btnEl.disabled = true;
  if (st) st.textContent = `Preparing ${fmt.toUpperCase()} download…`;
  try {
    let blob = null;
    // 1) Fast server-side transcode if the job audio is still in server cache
    if (track.id && !String(track.id).startsWith('demo-')) {
      const r = await fetch(`/api/music/audio/${encodeURIComponent(track.id)}?format=${encodeURIComponent(fmt)}&name=${encodeURIComponent(slug)}&download=1`);
      if (r.ok) blob = await r.blob();
    }
    // 2) Fallback: transcode directly from the permanent local IndexedDB Blob
    if (!blob) {
      let srcBlob = track.blob;
      if (!srcBlob && track.audio_url) {
        const ar = await fetch(track.audio_url);
        if (ar.ok) srcBlob = await ar.blob();
      }
      if (!srcBlob) throw new Error('Audio data is unavailable for this track.');
      if (fmt === 'wav') {
        blob = srcBlob;
      } else {
        const cr = await fetch(`/api/music/convert?format=${encodeURIComponent(fmt)}&name=${encodeURIComponent(slug)}`, {
          method: 'POST',
          headers: { 'Content-Type': 'audio/wav' },
          body: srcBlob,
        });
        if (!cr.ok) {
          const err = await cr.json().catch(() => ({}));
          throw new Error(err.error || `Conversion to ${fmt.toUpperCase()} failed (${cr.status})`);
        }
        blob = await cr.blob();
      }
    }
    triggerBlobDownload(blob, filename);
    if (st) st.textContent = `✓ Downloaded ${filename} (${(blob.size / 1024 / 1024).toFixed(2)} MB)`;
  } catch (e) {
    if (st) st.textContent = `Download error: ${e.message || e}`;
  } finally {
    if (btnEl) btnEl.disabled = false;
  }
}

async function activeTrackSource() {
  const tr = state.currentTrack;
  if (!tr) return {};
  const src = {};
  if (tr.id && !String(tr.id).startsWith('demo-')) src.src_job_id = tr.id;
  if (tr.blob) src.src_audio_b64 = await fileToBase64(tr.blob);
  return src;
}

function openLibraryTrack(tr, opts = {}) {
  const audio_url = tr.blob ? URL.createObjectURL(tr.blob) : tr.audio_url;
  setActiveTrack({ ...tr, audio_url }, opts);
}

async function renderLibrary() {
  const items = await loadLibrary();
  const ul = $('lib-list');
  const emptyEl = $('lib-empty');
  const countEl = $('lib-count');
  const q = ($('lib-search')?.value || '').trim().toLowerCase();
  const filtered = q
    ? items.filter(tr =>
        `${tr.title || ''} ${tr.keyscale || ''} ${tr.bpm || ''} ${tr.caption || ''}`.toLowerCase().includes(q)
      )
    : items;
  if (countEl) countEl.textContent = `${items.length} ${items.length === 1 ? 'track' : 'tracks'}`;
  ul.innerHTML = '';
  if (!filtered.length) {
    if (emptyEl) emptyEl.hidden = false;
    return;
  }
  if (emptyEl) emptyEl.hidden = true;
  filtered.slice(0, 60).forEach((tr, idx) => {
    const isOpen = state.currentTrack && state.currentTrack.id === tr.id;
    const li = document.createElement('li');
    if (isOpen) li.className = 'active';
    const when = tr.savedAt ? new Date(tr.savedAt).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) : '';
    const playBtn = document.createElement('button');
    playBtn.className = 'lib-play-idx';
    playBtn.type = 'button';
    playBtn.title = 'Play track';
    playBtn.textContent = isOpen ? '▶' : String(idx + 1).padStart(2, '0');
    playBtn.addEventListener('click', e => {
      e.stopPropagation();
      openLibraryTrack(tr, { autoplay: true });
    });

    const main = document.createElement('div');
    main.className = 'lib-main';
    main.style.display = 'flex';
    main.style.alignItems = 'center';
    main.style.gap = '10px';
    main.innerHTML = `<img class="lib-art" style="width:40px;height:40px;border-radius:8px" src="${trackCoverUrl(tr)}" alt="" loading="lazy"><div style="min-width:0;flex:1"><div class="lib-title"><span>${tr.title || 'Untitled Track'}</span>${isOpen ? '<span class="lib-badge">ACTIVE</span>' : ''}${tr.voxaSoundtrack ? '<span class="lib-badge">PINNED</span>' : ''}</div><div class="lib-sub">${(tr.caption || '').slice(0, 72) || (when || '48 kHz Stereo')}</div></div>`;

    const bpmCell = document.createElement('span');
    bpmCell.className = 'lib-mono';
    bpmCell.textContent = tr.bpm ? `${tr.bpm}` : '—';

    const keyCell = document.createElement('span');
    keyCell.className = 'col-key';
    keyCell.innerHTML = `<span class="lib-key-pill">${tr.keyscale || 'Auto'}</span>`;

    const durCell = document.createElement('span');
    durCell.className = 'lib-mono col-dur';
    durCell.textContent = formatTime(tr.duration);

    const actions = document.createElement('div');
    actions.className = 'lib-actions';

    const dlBtn = document.createElement('button');
    dlBtn.className = 'small';
    dlBtn.type = 'button';
    dlBtn.title = 'Export & DAW formats';
    dlBtn.textContent = 'Export';
    dlBtn.addEventListener('click', e => {
      e.stopPropagation();
      openLibraryTrack(tr, { deck: 'export' });
    });

    const delBtn = document.createElement('button');
    delBtn.className = 'small';
    delBtn.type = 'button';
    delBtn.title = 'Remove from collection';
    delBtn.textContent = '✕';
    delBtn.addEventListener('click', async e => {
      e.stopPropagation();
      await deleteTrackFromLibrary(tr.id);
      if (state.currentTrack && state.currentTrack.id === tr.id) {
        state.currentTrack = null;
        $('audio-el').pause();
        $('stage-card').hidden = true;
      }
      renderLibrary();
    });

    actions.append(dlBtn, delBtn);
    li.append(playBtn, main, bpmCell, keyCell, durCell, actions);
    li.addEventListener('click', () => openLibraryTrack(tr));
    ul.appendChild(li);
  });
}

// --- Boot & Event Wiring --------------------------------------------------------------------
async function init() {
  const libSearch = $('lib-search');
  if (libSearch) libSearch.addEventListener('input', renderLibrary);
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

  // 1-tap starter prompt chips
  document.querySelectorAll('[data-starter]').forEach(btn => {
    btn.addEventListener('click', () => {
      const s = STARTER_PROMPTS[btn.dataset.starter];
      if (!s) return;
      $('caption').value = s.caption;
      $('vocal-lang').value = s.lang;
      $('instrumental').checked = !!s.instrumental;
      $('lyrics-wrap').hidden = !!s.instrumental;
      $('caption').focus();
      refreshPreflight();
    });
  });

  const syncInstrumentalUI = () => {
    const inst = $('instrumental').checked;
    $('lyrics-wrap').hidden = inst;
    if ($('vocal-preset-wrap')) $('vocal-preset-wrap').style.opacity = inst ? '0.45' : '1';
    if ($('vocal-lang-wrap')) $('vocal-lang-wrap').style.opacity = inst ? '0.45' : '1';
  };
  $('instrumental').addEventListener('change', () => {
    syncInstrumentalUI();
    refreshPreflight();
  });

  // 1-tap Duration pills (30s / 60s / 90s / 2m / 3m)
  const syncDurPills = () => {
    const cur = String(Number($('duration').value) || 90);
    document.querySelectorAll('#dur-pills .dur-pill').forEach(p => {
      p.classList.toggle('active', p.dataset.dur === cur);
    });
  };
  document.querySelectorAll('#dur-pills .dur-pill').forEach(btn => {
    btn.addEventListener('click', () => {
      $('duration').value = btn.dataset.dur;
      syncDurPills();
      refreshPreflight();
    });
  });
  $('duration').addEventListener('input', syncDurPills);

  // 0-credit Draft Lyrics (reads directly from the main prompt box, preserves user's prompt)
  $('draft-btn').addEventListener('click', async () => {
    const idea = $('caption').value.trim();
    if (!idea) {
      $('gen-status').textContent = 'Describe your song vibe in box 1 first (or tap a starter chip above).';
      $('caption').focus();
      return;
    }
    const btn = $('draft-btn');
    const origText = btn.textContent;
    btn.disabled = true;
    btn.textContent = '✨ Writing lyrics…';
    $('gen-status').textContent = 'AI Songwriter is drafting lyrics from your prompt (0 credits)…';
    try {
      const r = await fetch('/api/music/draft', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ idea, instrumental: false, vocal_language: $('vocal-lang').value }),
      });
      const bp = await r.json().catch(() => ({}));
      if (!r.ok) {
        $('gen-status').textContent = bp.error || 'Could not draft lyrics right now. Please try again.';
        return;
      }
      if (bp.lyrics) {
        $('instrumental').checked = false;
        syncInstrumentalUI();
        $('lyrics').value = bp.lyrics;
        $('lyrics').focus();
      }
      if (bp.title && $('song-title') && !$('song-title').value.trim()) {
        $('song-title').value = bp.title;
      }
      if (bp.bpm && !$('bpm').value) $('bpm').value = bp.bpm;
      if (bp.keyscale && !$('keyscale').value) $('keyscale').value = bp.keyscale;
      if (bp.duration && !$('duration').value) { $('duration').value = bp.duration; syncDurPills(); }
      $('gen-status').textContent = bp.lyrics
        ? `✓ Lyrics drafted${bp.title ? ' — "' + bp.title + '"' : ''}! Edit anything, then click Generate.`
        : 'Could not generate lyrics — try adding a bit more detail to your prompt.';
      refreshPreflight();
    } catch (e) {
      $('gen-status').textContent = `Lyrics draft error: ${e.message || e}`;
    } finally {
      btn.disabled = false;
      btn.textContent = origText;
    }
  });

  // 0-credit Analyze Track (works with uploaded file OR currently opened library track)
  $('analyze-btn').addEventListener('click', async () => {
    const file = $('cover-file').files[0];
    const fallbackBlob = !file && state.currentTrack?.blob ? state.currentTrack.blob : null;
    if (!file && !fallbackBlob) {
      $('analyze-status').textContent = 'Upload an audio file above (or open a song from your library) first.';
      return;
    }
    const btn = $('analyze-btn');
    const origText = btn.textContent;
    btn.disabled = true;
    btn.textContent = '🔍 Analyzing…';
    $('analyze-status').textContent = 'Analyzing BPM, key, style & lyrics…';
    try {
      const b64 = await fileToBase64(file || fallbackBlob);
      const r = await fetch('/api/music/analyze', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ src_audio_b64: b64, filename: file ? file.name : (state.currentTrack?.title || 'track.wav') }),
      });
      const info = await r.json().catch(() => ({}));
      if (!r.ok) {
        $('analyze-status').textContent = info.error || 'Analysis failed. Please try again.';
        return;
      }
      if (info.caption) $('cover-caption').value = info.caption;
      if (info.lyrics) $('cover-lyrics').value = info.lyrics;
      $('analyze-status').textContent = `✓ Detected ${info.bpm || '—'} BPM · ${info.keyscale || 'Auto'} · ${info.duration || '—'}s`;
      refreshPreflight();
    } catch (e) {
      $('analyze-status').textContent = `Analyze error: ${e.message || e}`;
    } finally {
      btn.disabled = false;
      btn.textContent = origText;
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
        title: $('song-title') ? $('song-title').value.trim() : '',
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
        base_title: state.currentTrack?.title || '',
        src_audio_b64: await fileToBase64($('cover-file').files[0]),
        src_job_id: state.currentTrack && !state.currentTrack.id.startsWith('demo-') ? state.currentTrack.id : null,
      });
    } else if (mode === 'complete') {
      const insts = Array.from(document.querySelectorAll('#complete-tracks .chip.active')).map(c => c.dataset.inst);
      Object.assign(payload, {
        caption: $('complete-caption').value || 'warm live studio band accompaniment',
        complete_tracks: insts,
        base_title: state.currentTrack?.title || '',
        src_audio_b64: (await fileToBase64($('complete-file').files[0])) || state.recordedB64,
        src_job_id: state.currentTrack && !state.currentTrack.id.startsWith('demo-') ? state.currentTrack.id : null,
      });
    }
    await submitMusicJob(payload, $('gen-status'));
  });

  // Rename currently opened track in Library
  $('rename-track-btn').addEventListener('click', async () => {
    if (!state.currentTrack) return;
    const next = prompt('Rename track:', state.currentTrack.title || '');
    if (!next || !next.trim()) return;
    state.currentTrack.title = next.trim().slice(0, 80);
    $('track-title').textContent = state.currentTrack.title;
    await saveTrackToLibrary(state.currentTrack);
    renderLibrary();
  });

  // Production Deck actions (all operate on the currently opened/selected track, even from IndexedDB)
  const deckStatus = () => $('deck-status') || $('gen-status');

  $('tr-remix-strength').addEventListener('input', () => {
    $('tr-remix-lock-val').textContent = $('tr-remix-strength').value;
  });

  $('tr-remix-run-btn').addEventListener('click', async () => {
    if (!state.currentTrack) return;
    const src = await activeTrackSource();
    await submitMusicJob({
      task_type: 'cover',
      base_title: state.currentTrack.title || '',
      caption: $('tr-remix-caption').value.trim() || `modern studio remix of ${state.currentTrack.title || 'track'}`,
      lyrics: $('tr-remix-lyrics').value,
      audio_cover_strength: Number($('tr-remix-strength').value),
      ...src,
    }, deckStatus());
  });

  $('rp-extend-btn').addEventListener('click', () => updateRegion(Math.max(0, (state.currentTrack?.duration || 10) - 3), -1));
  $('rp-start').addEventListener('change', () => updateRegion($('rp-start').value, $('rp-end').value));
  $('rp-end').addEventListener('change', () => updateRegion($('rp-start').value, $('rp-end').value));

  $('rp-run-btn').addEventListener('click', async () => {
    if (!state.currentTrack) return;
    const src = await activeTrackSource();
    await submitMusicJob({
      task_type: 'repaint',
      base_title: state.currentTrack.title || '',
      caption: $('caption').value || state.currentTrack?.title || 'seamless repaint',
      lyrics: $('rp-lyrics').value,
      repainting_start: Number($('rp-start').value),
      repainting_end: Number($('rp-end').value),
      ...src,
    }, deckStatus());
  });

  $('lego-run-btn').addEventListener('click', async () => {
    if (!state.currentTrack) return;
    const src = await activeTrackSource();
    await submitMusicJob({
      task_type: 'lego',
      base_title: state.currentTrack.title || '',
      track_name: $('lego-track').value,
      caption: $('lego-caption').value || `expressive ${$('lego-track').value} overdub`,
      repainting_start: Number($('rp-start').value),
      repainting_end: Number($('rp-end').value),
      ...src,
    }, deckStatus());
  });

  $('extract-one-btn').addEventListener('click', async () => {
    if (!state.currentTrack) return;
    const src = await activeTrackSource();
    await submitMusicJob({
      task_type: 'extract',
      base_title: state.currentTrack.title || '',
      track_name: $('extract-track').value,
      ...src,
    }, deckStatus());
  });

  $('extract-pack-btn').addEventListener('click', async () => {
    if (!state.currentTrack) return;
    const src = await activeTrackSource();
    await submitMusicJob({
      task_type: 'extract_pack',
      base_title: state.currentTrack.title || '',
      ...src,
    }, deckStatus());
  });

  // Audio playback + waveform drag
  const audio = $('audio-el');
  $('play-btn').addEventListener('click', () => {
    if (audio.paused) {
      audio.play().then(() => { $('play-btn').textContent = '⏸ Pause'; }).catch(() => {});
    } else {
      audio.pause();
      $('play-btn').textContent = '▶ Play';
    }
  });
  $('quick-dl-btn').addEventListener('click', () => {
    selectDeck('export');
    $('dl-format-grid').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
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

  // All-format Download buttons (WAV 16/24-bit, MP3 320k/192k, FLAC, OGG, AIFF)
  document.querySelectorAll('[data-dl-fmt]').forEach(btn => {
    btn.addEventListener('click', () => downloadTrackFormat(state.currentTrack, btn.dataset.dlFmt, btn));
  });

  $('dl-lrc-btn').addEventListener('click', () => {
    if (!state.currentTrack) return;
    const blob = new Blob([lrcToText(state.currentTrack.lrc)], { type: 'text/plain;charset=utf-8' });
    triggerBlobDownload(blob, `${safeSlug(state.currentTrack.title)}.lrc`);
    $('export-status').textContent = `✓ Downloaded ${safeSlug(state.currentTrack.title)}.lrc`;
  });
  $('dl-dawproject-btn')?.addEventListener('click', () => {
    const tr = state.currentTrack;
    if (!tr || !tr.dawproject_url) {
      $('export-status').textContent = 'Generate a fresh track to export a universal .dawproject session.';
      return;
    }
    const a = document.createElement('a');
    a.href = tr.dawproject_url;
    a.download = `${safeSlug(tr.title)}.dawproject`;
    a.click();
    $('export-status').textContent = `✓ Downloaded ${safeSlug(tr.title)}.dawproject (Bitwig / Studio One / Voxa Forge)`;
  });
  $('open-forge-btn')?.addEventListener('click', () => {
    const tr = state.currentTrack;
    if (!tr) return;
    if (tr.suno) {
      $('dl-dawproject-btn').click();
      $('export-status').textContent = 'Open the downloaded project in Forge Desktop.';
      return;
    }
    const params = new URLSearchParams({
      track: tr.id || '',
      title: tr.title || 'Voxa Track',
      bpm: String(tr.bpm || 124),
      key: tr.keyscale || 'F minor',
      base: window.location.origin,
    });
    const tok = state.token || '';
    if (tok) params.set('token', tok);
    window.location.href = `voxa-forge://open?${params.toString()}`;
    $('export-status').textContent = '⚡ Sent to Voxa Forge Desktop (voxa-forge://). Need the app? Visit /forge.';
  });
  $('send-voxa-btn').addEventListener('click', async () => {
    if (!state.currentTrack) return;
    await saveTrackToLibrary({ ...state.currentTrack, voxaSoundtrack: true });
    $('export-status').textContent = '★ Pinned to Voxa Soundtrack Library! Ready to attach in Podcasts, Audiobooks & Shows.';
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
    if ($('suno').open || !$('su-studio').hidden || state.currentTrack?.suno) { location.replace('/music'); return; }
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

  refreshPreflight();
  refreshCredits();
  renderLibrary();
}

init();
mountSuno({authHeaders, openAuthModal, activate:setActiveTrack, download:triggerBlobDownload});

mountTransfers({current:()=>state.currentTrack,headers:authHeaders,save:saveTrackToLibrary,refresh:renderLibrary,confirmPush:message=>window.confirm(message)});
