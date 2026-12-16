// Pure browser + Node testable logic for Voxa Audio Lab Music Studio (/music).

export const ALL_STEMS = [
  'vocals', 'backing_vocals', 'drums', 'bass', 'guitar', 'keyboard',
  'percussion', 'strings', 'synth', 'fx', 'brass', 'woodwinds',
];

export const BASE_ONLY_TASKS = new Set(['lego', 'extract', 'extract_pack', 'complete']);

export const TASK_COSTS = {
  draft: 0, analyze: 0, compile: 0,
  text2music: 1, soundtrack: 1, cover: 1, repaint: 1,
  lego: 2, extract: 2, extract_pack: 4, complete: 2,
};

const BPM_RE = /\b(?:bpm\s*[:=]?\s*(\d{2,3})|(\d{2,3})\s*bpm|tempo\s*[:=]?\s*(\d{2,3}))\b/i;
const KEY_RE = /\b(?:in\s+)?([A-G][#b]?)\s*(major|minor|maj|min|m)\b/i;
const TS_RE = /\b(2\/4|3\/4|4\/4|6\/8)\b/;

export function computeCreditCost(taskType, { quality = 'fast', duration = 90, batchSize = 1 } = {}) {
  const task = String(taskType || 'text2music').toLowerCase();
  const base = TASK_COSTS[task] ?? 1;
  if (base === 0) return 0;
  let cost = base;
  const q = String(quality || 'fast').toLowerCase();
  if ((task === 'text2music' || task === 'soundtrack' || task === 'cover') && (q === 'pro' || q === 'elevenlabs')) {
    cost = Math.max(cost, 3);
  } else if ((task === 'text2music' || task === 'soundtrack' || task === 'cover') && (q === 'hd' || q === 'ace_xl' || q === 'lyria4' || q === 'lyria_4')) {
    cost = Math.max(cost, 2);
  }
  if ((task === 'text2music' || task === 'soundtrack') && duration > 240) {
    cost += 1;
  }
  if (batchSize >= 4) cost += 1;
  return cost;
}

export function routeCheckpointClient(taskType, quality = 'fast') {
  const task = String(taskType || 'text2music').toLowerCase();
  if (BASE_ONLY_TASKS.has(task)) return 'acestep-v15-xl-base';
  const q = String(quality || 'fast').toLowerCase();
  if (q === 'pro' || q === 'elevenlabs') return 'elevenlabs-music-v2.5';
  if (q === 'lyria4' || q === 'lyria_4') return 'lyria-4';
  if (q === 'hd' || q === 'ace_xl') return 'acestep-v15-xl-sft';
  return 'acestep-v15-xl-turbo';
}

export function analyzePromptLive({
  taskType = 'text2music',
  caption = '',
  lyrics = '',
  instrumental = false,
  bpm = '',
  keyscale = '',
  timesignature = '',
  duration = 90,
  quality = 'fast',
  batchSize = 1,
} = {}) {
  const extracted = {};
  const warnings = [];
  const cap = String(caption || '').trim();
  const lyr = String(lyrics || '').trim();

  if (!bpm) {
    const m = cap.match(BPM_RE);
    if (m) {
      const val = parseInt(m[1] || m[2] || m[3], 10);
      if (val >= 30 && val <= 300) extracted.bpm = val;
    }
  }
  if (!keyscale) {
    const m = cap.match(KEY_RE);
    if (m) {
      const note = m[1].toUpperCase();
      const qual = ['m', 'min', 'minor'].includes(m[2].toLowerCase()) ? 'minor' : 'major';
      extracted.keyscale = `${note} ${qual}`;
    }
  }
  if (!timesignature) {
    const m = cap.match(TS_RE);
    if (m) extracted.timesignature = m[1];
  }

  const capLow = cap.toLowerCase();
  const lyrLow = lyr.toLowerCase();
  if (/(solo acoustic|acoustic guitar only|unplugged|solo piano)/.test(capLow)
      && /(\[heavy synth|\[drop\]|\[edm drop\]|\[metal breakdown\])/.test(lyrLow)) {
    warnings.push('Style conflict: acoustic caption vs electronic/heavy drop tag in lyrics.');
  }
  if (instrumental && lyr && !/^(\s*\[[^\]]+\]\s*)+$/.test(lyr)) {
    warnings.push('Instrumental is on: sung words will be replaced with [Instrumental] automatically.');
  }
  if (/[\u0660-\u0669]/.test(lyr)) {
    warnings.push('Arabic-Indic digits detected: will auto-normalize for cleaner vocal pronunciation.');
  }

  return {
    checkpoint: routeCheckpointClient(taskType, quality),
    creditCost: computeCreditCost(taskType, { quality, duration: Number(duration) || 90, batchSize }),
    extracted,
    warnings,
  };
}

export function formatTime(sec) {
  const s = Math.max(0, Number(sec) || 0);
  const m = Math.floor(s / 60);
  const r = Math.floor(s % 60);
  return `${m}:${String(r).padStart(2, '0')}`;
}

export function clampRegion(start, end, duration) {
  const dur = Math.max(1, Number(duration) || 1);
  const a = Math.max(0, Math.min(dur - 0.5, Number(start) || 0));
  if (Number(end) === -1) return { start: Number(a.toFixed(2)), end: -1 };
  const b = Math.max(a + 0.5, Math.min(dur, Number(end) || dur));
  return { start: Number(a.toFixed(2)), end: Number(b.toFixed(2)) };
}

export function insertSectionTag(lyrics, tag) {
  const clean = String(lyrics || '').trimEnd();
  return clean ? `${clean}\n\n[${tag}]\n` : `[${tag}]\n`;
}

export function lrcToText(lrc = []) {
  return lrc.map(row => {
    const t = Math.max(0, Number(row.time) || 0);
    const mm = String(Math.floor(t / 60)).padStart(2, '0');
    const ss = (t % 60).toFixed(2).padStart(5, '0');
    return `[${mm}:${ss}] ${row.text || ''}`;
  }).join('\n');
}
