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
  yue2_3b: 'YuE2-3B (ABC)',
  lyria_35: 'Google Lyria 3.5',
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
  grid.innerHTML = DATA.samples
    .map((s) => {
      const clipped = s.true_peak > 0.1;
      return `<div class="sample-card">
        <div class="sample-top">
          <div>
            <h3>${s.model}</h3>
            <div class="sub">${s.track} · Take #${s.take}</div>
          </div>
          <span class="score-pill ${pillClass(s.cond)}">${s.cond.toFixed(1)} · ${s.grade}</span>
        </div>
        <div class="sample-metrics">
          <span>BPM: ${s.meas_bpm} / ${s.target_bpm}</span>
          <span>Allan: ${s.allan} BPM</span>
          <span>Key: ${s.meas_key || '?'}</span>
          <span class="${clipped ? 'clip' : ''}">Peak: ${s.true_peak > 0 ? '+' : ''}${s.true_peak} dBTP</span>
          <span>${s.lufs} LUFS</span>
        </div>
        <audio controls preload="none" src="${s.url}"></audio>
      </div>`;
    })
    .join('');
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
