const GENRE_LABELS = {
  g1_deep_house: 'G1 · Deep House',
  g2_hiphop_rnb: 'G2 · Boom-Bap',
  g3_afro_arabic: 'G3 · Afro-Arabic',
  g4_acoustic_pop: 'G4 · Acoustic Pop',
  g5_indie_rock: 'G5 · Indie Rock',
  g6_funk_neosoul: 'G6 · Funk / Soul',
};
const MODEL_LABELS = {
  elevenlabs_v25: 'ElevenLabs music_v2_5',
  ace_xl: 'ACE-Step 1.5 XL-Turbo',
  lyria_4: 'Google Lyria 4',
  suno_61: 'Suno 6.1',
  yue2_3b: 'YuE2-3B (ABC)',
  diffrhythm_2: 'DiffRhythm 2',
  minimax_music3: 'MiniMax-Music 3',
  lyria_35: 'Google Lyria 3.5',
  heartmula_3b: 'HeartMuLa-oss-3B',
};
const GENRE_KEYS = [
  'g1_deep_house',
  'g2_hiphop_rnb',
  'g3_afro_arabic',
  'g4_acoustic_pop',
  'g5_indie_rock',
  'g6_funk_neosoul',
];

let DATA = null;
let MODE = 'cond';

function pillClass(score) {
  if (score >= 70) return 'hi';
  if (score >= 60) return 'mid';
  if (score >= 50) return 'lo';
  return 'bad';
}

function renderLeaderboard() {
  const models = [...DATA.stats.models];
  const key = MODE === 'cond' ? 'cond_mean' : 'kagn_mean';
  const ciKey = MODE === 'cond' ? 'cond_ci95' : 'kagn_ci95';
  const bestKey = MODE === 'cond' ? 'cond_best' : 'kagn_best';
  models.sort((a, b) => b[key] - a[key]);

  document.getElementById('col-score-hdr').textContent =
    MODE === 'cond' ? 'Conditioned (Mean ± 95% CI)' : 'Key-Agnostic (Mean ± 95% CI)';

  const body = document.getElementById('leaderboard-body');
  body.innerHTML = models
    .map((m, i) => {
      const mean = m[key];
      const ci = m[ciKey];
      const best = m[bestKey];
      const clipBad = m.clip_hits > 0 ? 'color:#fca5a5;font-weight:700' : 'color:#6ee7b7;font-weight:700';
      return `<tr>
        <td><strong>#${i + 1}</strong></td>
        <td><strong>${m.model}</strong></td>
        <td class="num"><span class="score-pill ${pillClass(mean)}">${mean.toFixed(2)} ± ${ci.toFixed(2)}</span><span class="bar-bg"><span class="bar-fill" style="width:${Math.min(100, mean)}%"></span></span></td>
        <td class="num">${best.toFixed(2)}</td>
        <td class="num">${m.p1.toFixed(2)}</td>
        <td class="num">${m.p2.toFixed(2)}</td>
        <td class="num">${m.p3.toFixed(2)}</td>
        <td class="num">${m.p4.toFixed(2)}</td>
        <td class="num">${m.p5.toFixed(2)}</td>
        <td class="num">${m.bpm_hits}/${m.n} (${Math.round((100 * m.bpm_hits) / m.n)}%)</td>
        <td class="num">${m.exact_key_hits}/${m.n} (${m.rel_key_hits}/${m.n})</td>
        <td class="num" style="${clipBad}">${m.clip_hits}/${m.n} (${Math.round((100 * m.clip_hits) / m.n)}%)</td>
      </tr>`;
    })
    .join('');
}

function renderGenreMatrix() {
  const models = DATA.stats.models;
  const field = MODE === 'cond' ? 'genre_cond' : 'genre_kagn';
  const bestByGenre = {};
  for (const gk of GENRE_KEYS) {
    bestByGenre[gk] = Math.max(...models.map((m) => m[field][gk] ?? 0));
  }
  const body = document.getElementById('genre-body');
  body.innerHTML = models
    .map((m) => {
      const cells = GENRE_KEYS.map((gk) => {
        const val = m[field][gk] ?? 0;
        const win = Math.abs(val - bestByGenre[gk]) < 0.01 ? ' win-cell' : '';
        return `<td class="num${win}">${val.toFixed(2)}</td>`;
      }).join('');
      return `<tr><td><strong>${m.model}</strong></td>${cells}</tr>`;
    })
    .join('');
}

function renderSamples() {
  const grid = document.getElementById('samples-grid');
  const head = `<div class="sample-head"><span>#</span><span>Model &amp; Prompt</span><span>BPM</span><span>Key</span><span>True-Peak</span><span>DPR-100</span><span>Preview (30s)</span></div>`;
  const rows = DATA.samples
    .map((s, idx) => {
      const clipped = s.true_peak > 0.1;
      const peakStyle = clipped ? 'color:#fda4af;font-weight:600' : 'color:#34d399';
      return `<div class="sample-row">
        <span class="sample-idx">${String(idx + 1).padStart(2, '0')}</span>
        <div class="sample-title"><b>${s.model}</b><span>${s.track} · Take #${s.take}</span></div>
        <span class="sample-mono">${s.meas_bpm} <span style="color:var(--dim)">/ ${s.target_bpm}</span></span>
        <span class="sample-mono">${s.meas_key || '—'}</span>
        <span class="sample-mono" style="${peakStyle}">${s.true_peak > 0 ? '+' : ''}${s.true_peak} dBTP</span>
        <span><span class="score-pill ${pillClass(s.cond)}">${s.cond.toFixed(1)} · ${s.grade}</span></span>
        <audio controls preload="none" src="${s.url}"></audio>
      </div>`;
    })
    .join('');
  grid.innerHTML = head + rows;
}

function renderRows() {
  const mf = document.getElementById('filter-model').value;
  const gf = document.getElementById('filter-genre').value;
  const filtered = DATA.rows
    .filter((r) => (mf === 'all' || r.model_id === mf) && (gf === 'all' || r.genre_id === gf))
    .sort((a, b) => b.cond - a.cond);

  const body = document.getElementById('rows-body');
  body.innerHTML = filtered
    .map((r) => {
      const clipStyle = r.true_peak > 0.1 ? 'color:#fca5a5;font-weight:700' : '';
      return `<tr>
        <td>${GENRE_LABELS[r.genre_id] || r.genre_id}</td>
        <td>${MODEL_LABELS[r.model_id] || r.model_id}</td>
        <td>#${r.take}</td>
        <td class="num"><span class="score-pill ${pillClass(r.cond)}">${r.cond.toFixed(2)}</span></td>
        <td class="num">${r.kagn.toFixed(2)}</td>
        <td><strong>${r.grade}</strong></td>
        <td class="num">${r.meas_bpm} <span style="color:var(--dim)">(${r.target_bpm})</span></td>
        <td class="num">${r.allan.toFixed(2)}</td>
        <td>${r.meas_key || '?'} <span style="color:var(--dim)">(${r.target_key})</span></td>
        <td class="num" style="${clipStyle}">${r.true_peak > 0 ? '+' : ''}${r.true_peak.toFixed(2)} dBTP</td>
        <td class="num">${r.lufs.toFixed(1)}</td>
      </tr>`;
    })
    .join('');
}

const REMOTE_LEADERBOARD_URL = 'https://raw.githubusercontent.com/sambawy01/dpr-100/main/leaderboard.json';
let SELECTED_FILES = [];

function encodeWav16Stereo(audioBuffer, maxSeconds = 90) {
  const sr = audioBuffer.sampleRate;
  const maxFrames = Math.min(audioBuffer.length, Math.floor(sr * maxSeconds));
  const ch0 = audioBuffer.getChannelData(0);
  const ch1 = audioBuffer.numberOfChannels > 1 ? audioBuffer.getChannelData(1) : ch0;
  const dataBytes = maxFrames * 2 * 2;
  const buf = new ArrayBuffer(44 + dataBytes);
  const view = new DataView(buf);
  const writeStr = (off, s) => {
    for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i));
  };
  writeStr(0, 'RIFF');
  view.setUint32(4, 36 + dataBytes, true);
  writeStr(8, 'WAVE');
  writeStr(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 2, true);
  view.setUint32(24, sr, true);
  view.setUint32(28, sr * 4, true);
  view.setUint16(32, 4, true);
  view.setUint16(34, 16, true);
  writeStr(36, 'data');
  view.setUint32(40, dataBytes, true);
  let off = 44;
  for (let i = 0; i < maxFrames; i++) {
    const l = Math.max(-1, Math.min(1, ch0[i]));
    const r = Math.max(-1, Math.min(1, ch1[i]));
    view.setInt16(off, l < 0 ? l * 0x8000 : l * 0x7fff, true);
    view.setInt16(off + 2, r < 0 ? r * 0x8000 : r * 0x7fff, true);
    off += 4;
  }
  return new Uint8Array(buf);
}

function bytesToBase64(bytes) {
  let bin = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    bin += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(bin);
}

async function prepareUploadFile(file) {
  const lower = file.name.toLowerCase();
  if (lower.endsWith('.zip') || (lower.endsWith('.wav') && file.size < 16 * 1024 * 1024)) {
    const ab = await file.arrayBuffer();
    return { name: file.name, data_b64: bytesToBase64(new Uint8Array(ab)) };
  }
  const Ctx = window.AudioContext || window.webkitAudioContext;
  const ctx = new Ctx();
  try {
    const ab = await file.arrayBuffer();
    const decoded = await ctx.decodeAudioData(ab.slice(0));
    const wavBytes = encodeWav16Stereo(decoded, 90);
    const base = file.name.replace(/\.[^.]+$/, '') + '.wav';
    return { name: base, data_b64: bytesToBase64(wavBytes) };
  } finally {
    ctx.close().catch(() => {});
  }
}

function renderAuditResult(rep) {
  const host = document.getElementById('audit-res');
  const p = rep.pillars;
  const d = rep.diagnostics;
  const fp = rep.fingerprint;
  const clipStyle = d.clipped ? 'color:#fca5a5' : 'color:#6ee7b7';
  const modeBadge = rep.native_multitrack
    ? `<span class="tag win">Native Multi-Stem Pack (${rep.stem_count} stems)</span>`
    : `<span class="tag info">Single Stereo Track (${rep.duration_sec}s)</span>`;

  const pillarRow = (label, val, max) => `
    <div class="fp-bar-row">
      <span>${label}</span>
      <div class="fp-track"><div class="fp-fill" style="width:${Math.min(100, (100 * val) / max)}%"></div></div>
      <strong style="text-align:right">${val.toFixed(1)}/${max}</strong>
    </div>`;

  const fpRows = fp.candidates
    .map(
      (c, i) => `
      <div class="fp-bar-row">
        <span style="${i === 0 ? 'color:#fff;font-weight:700' : 'color:var(--dim)'}">${c.label}</span>
        <div class="fp-track"><div class="fp-fill" style="width:${c.confidence_pct}%;${i === 0 ? 'background:linear-gradient(90deg,#34d399,#22d3ee)' : 'opacity:.55'}"></div></div>
        <strong style="text-align:right">${c.confidence_pct.toFixed(0)}%</strong>
      </div>`,
    )
    .join('');

  host.innerHTML = `
    <div>
      <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:10px">
        <span class="score-pill ${pillClass(rep.dpr100_score)}" style="font-size:20px;padding:6px 14px">${rep.dpr100_score.toFixed(1)} / 100 · Grade ${rep.grade}</span>
        ${modeBadge}
      </div>
      <div style="font-size:12.5px;color:var(--dim);margin-bottom:10px">
        Key-Agnostic DAW Score: <strong style="color:#fff">${rep.dpr100_key_agnostic.toFixed(1)}</strong>
        ${rep.submitted_live ? ' · <span style="color:#6ee7b7">✓ Captured in Live Telemetry</span>' : ''}
      </div>
      ${pillarRow('P₁ Rhythmic Stability', p.p1_rhythm, 22)}
      ${pillarRow('P₂ Tonal Engineering', p.p2_tonal, 23)}
      ${pillarRow('P₃ Structural Loop', p.p3_structure, 20)}
      ${pillarRow('P₄ Stems & Warp', p.p4_multitrack, 18)}
      ${pillarRow('P₅ Broadcast Master', p.p5_mastering, 17)}
      <div class="diag-grid">
        <div class="diag-item"><small>Measured BPM</small><b>${d.measured_bpm} BPM</b></div>
        <div class="diag-item"><small>Allan Tempo Drift</small><b>${d.allan_dev_bpm} BPM</b></div>
        <div class="diag-item"><small>Detected Key</small><b>${d.detected_key}</b></div>
        <div class="diag-item"><small>Diatonic Purity</small><b>${d.diatonic_purity_pct}%</b></div>
        <div class="diag-item"><small>True-Peak</small><b style="${clipStyle}">${d.true_peak_dbtp > 0 ? '+' : ''}${d.true_peak_dbtp} dBTP</b></div>
        <div class="diag-item"><small>Loudness</small><b>${d.integrated_lufs} LUFS</b></div>
        <div class="diag-item"><small>HF Bandwidth</small><b>${Math.round(d.hf_cutoff_hz).toLocaleString()} Hz</b></div>
        <div class="diag-item"><small>Sub-Bass Mono</small><b>${d.sub_stereo_corr}</b></div>
      </div>
    </div>
    <div style="padding:16px;border-radius:14px;background:rgba(255,255,255,.03);border:1px solid var(--line)">
      <span class="tag win" style="margin-bottom:6px">Acoustic Model Fingerprint</span>
      <h3 style="margin:0 0 4px;font-size:17px">Most Likely Source: <span class="grad-text">${fp.top_label}</span> (${fp.top_confidence_pct.toFixed(0)}%)</h3>
      <p style="margin:0 0 10px;font-size:12px;color:var(--dim)">Calibrated Gaussian log-likelihood match against VOXA's 72-song v2.3 metrology dataset.</p>
      ${fpRows}
      <ul class="clue-list">${fp.clues.map((cl) => `<li>${cl}</li>`).join('')}</ul>
    </div>
  `;
  host.hidden = false;
}

function setupAuditor() {
  const dz = document.getElementById('audit-dropzone');
  const input = document.getElementById('audit-files');
  const title = document.getElementById('audit-drop-title');
  const sub = document.getElementById('audit-drop-sub');
  const btn = document.getElementById('audit-run-btn');
  const status = document.getElementById('audit-status');
  if (!dz || !input || !btn) return;

  const setFiles = (list) => {
    SELECTED_FILES = Array.from(list || []).slice(0, 8);
    if (!SELECTED_FILES.length) {
      btn.disabled = true;
      return;
    }
    const isZip = SELECTED_FILES.some((f) => f.name.toLowerCase().endsWith('.zip'));
    if (isZip) {
      title.textContent = `📦 ${SELECTED_FILES[0].name} (Stems Pack ZIP)`;
    } else if (SELECTED_FILES.length > 1) {
      title.textContent = `🎛 ${SELECTED_FILES.length} Stems Selected (${SELECTED_FILES.map((f) => f.name).slice(0, 3).join(', ')}${SELECTED_FILES.length > 3 ? '…' : ''})`;
    } else {
      title.textContent = `🎵 ${SELECTED_FILES[0].name} (${(SELECTED_FILES[0].size / 1048576).toFixed(1)} MB)`;
    }
    sub.textContent = 'Ready to audit — click "Run DPR-100 Audit" below';
    btn.disabled = false;
  };

  dz.addEventListener('click', () => input.click());
  dz.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      input.click();
    }
  });
  input.addEventListener('change', () => setFiles(input.files));
  dz.addEventListener('dragover', (e) => {
    e.preventDefault();
    dz.classList.add('drag');
  });
  dz.addEventListener('dragleave', () => dz.classList.remove('drag'));
  dz.addEventListener('drop', (e) => {
    e.preventDefault();
    dz.classList.remove('drag');
    setFiles(e.dataTransfer.files);
  });

  btn.addEventListener('click', async () => {
    if (!SELECTED_FILES.length) return;
    btn.disabled = true;
    status.textContent = 'Decoding audio & running 5-pillar DPR-100 metrology…';
    try {
      const prepared = [];
      for (const f of SELECTED_FILES) {
        prepared.push(await prepareUploadFile(f));
      }
      const res = await fetch('/api/benchmark/audit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          files: prepared,
          target_bpm: document.getElementById('audit-bpm').value || null,
          target_key: document.getElementById('audit-key').value || null,
          model_id: document.getElementById('audit-model').value || 'auto',
          submit_live: document.getElementById('audit-submit-live').checked,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      renderAuditResult(data);
      status.textContent = `Done · DPR-100 ${data.dpr100_score.toFixed(1)} (${data.grade}) · Likely ${data.fingerprint.top_label}`;
      if (data.submitted_live) loadLiveTelemetry();
    } catch (err) {
      status.textContent = `Audit failed: ${err.message}`;
    } finally {
      btn.disabled = false;
    }
  });
}

async function loadLiveTelemetry() {
  const pill = document.getElementById('live-count-pill');
  const body = document.getElementById('live-models-body');
  if (!pill || !body) return;
  try {
    const res = await fetch('/api/benchmark/live', { cache: 'no-store' });
    const live = await res.json();
    pill.textContent = `${live.total_runs || 0} live captured run${live.total_runs === 1 ? '' : 's'}`;
    if (!live.models || live.models.length === 0) {
      body.innerHTML = '<tr><td colspan="7" style="color:var(--dim)">No live runs captured yet — generate a track in <a href="/music">/music</a> or run <code>dpr100.py --submit</code> to appear here in real time.</td></tr>';
      return;
    }
    body.innerHTML = live.models
      .map((m) => {
        const clipPct = Math.round((100 * (m.clip_hits || 0)) / Math.max(1, m.n));
        const clipStyle = m.clip_hits > 0 ? 'color:#fca5a5;font-weight:700' : 'color:#6ee7b7;font-weight:700';
        const peak = m.mean_peak != null ? `${m.mean_peak > 0 ? '+' : ''}${Number(m.mean_peak).toFixed(2)} dBTP` : '—';
        const lufs = m.mean_lufs != null ? `${Number(m.mean_lufs).toFixed(1)} LUFS` : '—';
        return `<tr>
          <td><strong>${MODEL_LABELS[m.model_id] || m.model_id}</strong></td>
          <td class="num">${m.n}</td>
          <td class="num"><span class="score-pill ${pillClass(m.cond_mean)}">${Number(m.cond_mean).toFixed(2)}</span></td>
          <td class="num">${Number(m.cond_best).toFixed(2)}</td>
          <td class="num">${peak}</td>
          <td class="num">${lufs}</td>
          <td class="num" style="${clipStyle}">${m.clip_hits}/${m.n} (${clipPct}%)</td>
        </tr>`;
      })
      .join('');
  } catch (err) {
    pill.textContent = 'Live telemetry unavailable';
  }
}

async function init() {
  const localRes = await fetch('/dpr100/dataset.json');
  DATA = await localRes.json();
  // Pull latest official leaderboard from sambawy01/dpr-100 if newer (keeps local MP3 samples)
  try {
    const remoteRes = await fetch(REMOTE_LEADERBOARD_URL, { cache: 'no-store' });
    if (remoteRes.ok) {
      const remote = await remoteRes.json();
      if (remote && remote.stats && Array.isArray(remote.rows) && remote.rows.length >= DATA.rows.length) {
        DATA.stats = remote.stats;
        DATA.rows = remote.rows;
        DATA.total_songs = remote.total_songs;
      }
    }
  } catch (_) {}
  renderLeaderboard();
  renderGenreMatrix();
  renderSamples();
  renderRows();
  loadLiveTelemetry();
  setupAuditor();
  const refBtn = document.getElementById('live-refresh');
  if (refBtn) refBtn.addEventListener('click', loadLiveTelemetry);

  document.getElementById('mode-cond').addEventListener('click', (e) => {
    MODE = 'cond';
    e.target.classList.add('active');
    document.getElementById('mode-kagn').classList.remove('active');
    renderLeaderboard();
    renderGenreMatrix();
  });
  document.getElementById('mode-kagn').addEventListener('click', (e) => {
    MODE = 'kagn';
    e.target.classList.add('active');
    document.getElementById('mode-cond').classList.remove('active');
    renderLeaderboard();
    renderGenreMatrix();
  });
  document.getElementById('filter-model').addEventListener('change', renderRows);
  document.getElementById('filter-genre').addEventListener('change', renderRows);
}

init().catch((err) => {
  document.getElementById('leaderboard-body').innerHTML =
    `<tr><td colspan="12" style="color:#fca5a5">Failed to load benchmark dataset: ${err}</td></tr>`;
});
