"""Live DPR-100 benchmark telemetry store (SQLite).

Captures anonymized DPR-100 audit scorecards from:
  - voxavocals.com/music cloud generations (source="web_music")
  - Voxa Forge desktop Metal runs (source="voxa_forge")
  - Open-source CLI runs (`dpr100.py --submit`, source="cli")

Stored separately from the peer-reviewed official 72-song dataset so live
community telemetry never pollutes controlled scientific results.
"""
from __future__ import annotations

import os
import re
import sqlite3
import threading
import time

ALLOWED_SOURCES = {'web_music', 'web_audit', 'voxa_forge', 'cli', 'api'}
MODEL_ID_RE = re.compile(r'^[a-zA-Z0-9._-]{1,64}$')
GENRE_ID_RE = re.compile(r'^[a-zA-Z0-9._-]{1,64}$')


class DPR100Store:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with self._connect() as conn:
            conn.execute('''
                CREATE TABLE IF NOT EXISTS dpr100_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at REAL NOT NULL,
                    source TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    genre_id TEXT NOT NULL,
                    cond_score REAL NOT NULL,
                    kagn_score REAL NOT NULL,
                    grade TEXT NOT NULL,
                    bpm REAL,
                    target_bpm REAL,
                    allan_bpm REAL,
                    keyscale TEXT,
                    target_key TEXT,
                    true_peak_dbtp REAL,
                    lufs REAL,
                    sub_corr REAL,
                    native_multitrack INTEGER NOT NULL DEFAULT 0,
                    clipped INTEGER NOT NULL DEFAULT 0
                )
            ''')
            conn.execute('CREATE INDEX IF NOT EXISTS idx_dpr100_model ON dpr100_runs(model_id)')
            conn.execute('CREATE INDEX IF NOT EXISTS idx_dpr100_created ON dpr100_runs(created_at DESC)')

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def record(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise ValueError('JSON object required')
        source = str(payload.get('source') or 'cli').strip().lower()
        if source not in ALLOWED_SOURCES:
            source = 'cli'
        model_id = str(payload.get('model_id') or '').strip()
        if not MODEL_ID_RE.match(model_id):
            raise ValueError('model_id must be 1-64 alphanumeric/._- characters')
        genre_id = str(payload.get('genre_id') or 'custom').strip()
        if not GENRE_ID_RE.match(genre_id):
            genre_id = 'custom'

        cond = float(payload['cond_score'])
        if not (0.0 <= cond <= 100.0):
            raise ValueError('cond_score must be between 0 and 100')
        kagn = float(payload.get('kagn_score', cond))
        if not (0.0 <= kagn <= 100.0):
            raise ValueError('kagn_score must be between 0 and 100')

        grade = str(payload.get('grade') or ('A' if cond >= 80 else 'B' if cond >= 70 else 'C' if cond >= 55 else 'D')).strip()[:8]

        def opt_float(key: str, lo: float, hi: float):
            v = payload.get(key)
            if v is None or v == '':
                return None
            fv = float(v)
            return max(lo, min(hi, fv))

        bpm = opt_float('bpm', 20.0, 320.0)
        target_bpm = opt_float('target_bpm', 20.0, 320.0)
        allan_bpm = opt_float('allan_bpm', 0.0, 120.0)
        true_peak = opt_float('true_peak_dbtp', -60.0, 24.0)
        lufs = opt_float('lufs', -70.0, 6.0)
        sub_corr = opt_float('sub_corr', -1.0, 1.0)
        keyscale = str(payload.get('keyscale') or '')[:32] or None
        target_key = str(payload.get('target_key') or '')[:32] or None
        native_mt = 1 if payload.get('native_multitrack') else 0
        clipped = 1 if (payload.get('clipped') or (true_peak is not None and true_peak > 0.1)) else 0
        now = time.time()

        with self._lock, self._connect() as conn:
            cur = conn.execute(
                '''INSERT INTO dpr100_runs
                   (created_at, source, model_id, genre_id, cond_score, kagn_score, grade,
                    bpm, target_bpm, allan_bpm, keyscale, target_key, true_peak_dbtp, lufs,
                    sub_corr, native_multitrack, clipped)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (now, source, model_id, genre_id, round(cond, 2), round(kagn, 2), grade,
                 bpm, target_bpm, allan_bpm, keyscale, target_key, true_peak, lufs,
                 sub_corr, native_mt, clipped),
            )
            run_id = cur.lastrowid
        return {'ok': True, 'id': run_id, 'model_id': model_id, 'cond_score': round(cond, 2), 'grade': grade}

    def summary(self, recent_limit: int = 25) -> dict:
        with self._lock, self._connect() as conn:
            total = conn.execute('SELECT COUNT(*) FROM dpr100_runs').fetchone()[0]
            model_rows = conn.execute('''
                SELECT model_id,
                       COUNT(*) AS n,
                       ROUND(AVG(cond_score), 2) AS cond_mean,
                       ROUND(AVG(kagn_score), 2) AS kagn_mean,
                       ROUND(MAX(cond_score), 2) AS cond_best,
                       SUM(clipped) AS clip_hits,
                       ROUND(AVG(lufs), 1) AS mean_lufs,
                       ROUND(AVG(true_peak_dbtp), 2) AS mean_peak,
                       SUM(native_multitrack) AS native_mt_hits
                  FROM dpr100_runs
                 GROUP BY model_id
                 ORDER BY cond_mean DESC, n DESC
            ''').fetchall()
            recent_rows = conn.execute('''
                SELECT id, created_at, source, model_id, genre_id, cond_score, kagn_score,
                       grade, bpm, target_bpm, keyscale, true_peak_dbtp, lufs, clipped
                  FROM dpr100_runs
                 ORDER BY created_at DESC, id DESC
                 LIMIT ?
            ''', (recent_limit,)).fetchall()
        return {
            'total_runs': total,
            'models': [dict(r) for r in model_rows],
            'recent': [dict(r) for r in recent_rows],
        }
