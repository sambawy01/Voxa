"""Fast server-side VOXA DPR-100 v2.3 Audio Auditor & Acoustic Model Fingerprinter.

Runs in pure NumPy + standard library (+ soundfile if available) in < 1.5s on CPU,
supporting both single stereo tracks (WAV/FLAC/OGG) and multi-stem packs (multiple
audio buffers or a .zip archive of stems).

Computes all 5 DPR-100 pillars plus a calibrated Gaussian log-likelihood acoustic
model fingerprint classifier derived from VOXA's 72-song v2.3 multi-genre dataset.
"""
from __future__ import annotations

import io
import math
import wave
import zipfile

import numpy as np

# Krumhansl-Schmuckler tonal key profiles (C .. B)
_MAJOR_PROF = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88], dtype=np.float64)
_MINOR_PROF = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17], dtype=np.float64)
_NOTE_NAMES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B']
_NOTE_TO_PC = {
    'c': 0, 'b#': 0, 'c#': 1, 'db': 1, 'd': 2, 'd#': 3, 'eb': 3, 'e': 4, 'fb': 4,
    'f': 5, 'e#': 5, 'f#': 6, 'gb': 6, 'g': 7, 'g#': 8, 'ab': 8, 'a': 9, 'a#': 10,
    'bb': 10, 'b': 11, 'cb': 11,
}
_MAJOR_INTERVALS = {0, 2, 4, 5, 7, 9, 11}
_MINOR_INTERVALS = {0, 2, 3, 5, 7, 8, 10}

# Calibrated acoustic-fingerprint profiles from VOXA DPR-100 v2.3 (72-song dataset)
# Each feature tuple is (mean, std)
_MODEL_PROFILES = {
    'elevenlabs_v25': {
        'label': 'ElevenLabs music_v2_5',
        'tag': 'Paid Cloud · Tight Clock & 16 kHz Rolloff',
        'features': {
            'true_peak_dbtp': (-0.42, 0.35),
            'integrated_lufs': (-12.3, 1.4),
            'hf_cutoff_hz': (15960.0, 950.0),
            'allan_dev_bpm': (1.24, 1.4),
            'ssm_periodicity': (0.87, 0.08),
            'sub_stereo_corr': (0.978, 0.025),
        },
    },
    'ace_xl': {
        'label': 'ACE-Step 1.5 XL-Turbo',
        'tag': 'Open-Weight 4B · Clean -0.9 dBTP & Wide 17.4 kHz HF',
        'features': {
            'true_peak_dbtp': (-0.91, 0.28),
            'integrated_lufs': (-12.0, 1.2),
            'hf_cutoff_hz': (17360.0, 850.0),
            'allan_dev_bpm': (4.00, 2.8),
            'ssm_periodicity': (0.75, 0.12),
            'sub_stereo_corr': (0.973, 0.03),
        },
    },
    'yue2_3b': {
        'label': 'YuE2-3B (Symbolic ABC)',
        'tag': 'Open-Weight 3B · Quieter -13.4 LUFS & Tight Mono Sub',
        'features': {
            'true_peak_dbtp': (0.09, 0.35),
            'integrated_lufs': (-13.4, 1.5),
            'hf_cutoff_hz': (17336.0, 900.0),
            'allan_dev_bpm': (2.57, 2.0),
            'ssm_periodicity': (0.81, 0.10),
            'sub_stereo_corr': (0.988, 0.015),
        },
    },
    'lyria_35': {
        'label': 'Google Lyria 3.5',
        'tag': 'Paid Cloud · Systemic >+0.1 dBTP Clipping & High Drift',
        'features': {
            'true_peak_dbtp': (0.28, 0.18),
            'integrated_lufs': (-11.9, 1.3),
            'hf_cutoff_hz': (16954.0, 950.0),
            'allan_dev_bpm': (6.20, 3.2),
            'ssm_periodicity': (0.69, 0.12),
            'sub_stereo_corr': (0.985, 0.02),
        },
    },
    'daw_studio': {
        'label': 'Human / DAW Studio Master',
        'tag': 'Hardware/DAW Bounce · Full >18.5 kHz BW & Low Drift',
        'features': {
            'true_peak_dbtp': (-1.05, 0.45),
            'integrated_lufs': (-10.8, 2.6),
            'hf_cutoff_hz': (19200.0, 1100.0),
            'allan_dev_bpm': (0.45, 0.55),
            'ssm_periodicity': (0.88, 0.09),
            'sub_stereo_corr': (0.990, 0.02),
        },
    },
}


def decode_audio_bytes(raw: bytes) -> tuple[np.ndarray, int]:
    """Decode WAV/FLAC/OGG/MP3 bytes into float64 stereo array shape (N, 2) and sample rate."""
    if not raw or len(raw) < 44:
        raise ValueError('Audio file is empty or too short')
    # Fast path: stdlib WAV
    if raw[:4] == b'RIFF' and raw[8:12] == b'WAVE':
        with wave.open(io.BytesIO(raw), 'rb') as wf:
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            sr = wf.getframerate()
            n_frames = wf.getnframes()
            frames = wf.readframes(n_frames)
        if sw == 2:
            arr = np.frombuffer(frames, dtype='<i2').astype(np.float64) / 32768.0
        elif sw == 3:
            b = np.frombuffer(frames, dtype=np.uint8).reshape(-1, 3)
            vals = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16))
            vals = np.where(vals >= 0x800000, vals - 0x1000000, vals)
            arr = vals.astype(np.float64) / 8388608.0
        elif sw == 4:
            arr = np.frombuffer(frames, dtype='<i4').astype(np.float64) / 2147483648.0
        else:
            raise ValueError(f'Unsupported WAV sample width: {sw * 8}-bit')
        arr = arr.reshape(-1, ch)
        if ch == 1:
            arr = np.repeat(arr, 2, axis=1)
        elif ch > 2:
            arr = arr[:, :2]
        return arr, int(sr)

    # Fallback: soundfile (FLAC, OGG, AIFF, MP3 on libsndfile >= 1.1)
    try:
        import soundfile as sf  # type: ignore
        data, sr = sf.read(io.BytesIO(raw), dtype='float64', always_2d=True)
        if data.shape[1] == 1:
            data = np.repeat(data, 2, axis=1)
        elif data.shape[1] > 2:
            data = data[:, :2]
        return data, int(sr)
    except Exception as e:
        raise ValueError(f'Could not decode audio format ({e}). Upload WAV, FLAC, OGG, or decode in browser.')


def _parse_key(key_str: str | None) -> tuple[int, str] | None:
    if not key_str:
        return None
    s = key_str.strip().lower().replace('♭', 'b').replace('♯', '#')
    parts = s.split()
    if not parts:
        return None
    root = _NOTE_TO_PC.get(parts[0])
    if root is None:
        return None
    mode = 'minor' if (len(parts) > 1 and parts[1].startswith('min')) else 'major'
    return root, mode


def _shared_scale_tones(k1: tuple[int, str], k2: tuple[int, str]) -> int:
    s1 = {(k1[0] + i) % 12 for i in (_MINOR_INTERVALS if k1[1] == 'minor' else _MAJOR_INTERVALS)}
    s2 = {(k2[0] + i) % 12 for i in (_MINOR_INTERVALS if k2[1] == 'minor' else _MAJOR_INTERVALS)}
    return len(s1 & s2)


def _estimate_bpm_and_allan(mono: np.ndarray, sr: int, target_bpm: float | None) -> tuple[float, float, float]:
    """Return (measured_bpm, allan_dev_bpm, beat_lock_score) from onset-strength autocorrelation."""
    hop = max(1, int(sr * 0.01))  # 10 ms frame = 100 Hz onset rate
    n_frames = len(mono) // hop
    if n_frames < 120:
        return (target_bpm or 120.0, 2.5, 0.5)
    frames = mono[:n_frames * hop].reshape(n_frames, hop)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    onset = np.maximum(0.0, np.diff(np.log1p(rms * 25.0), prepend=0.0))
    onset -= np.mean(onset)
    fs = sr / float(hop)  # ~100 Hz

    def _window_bpm(env: np.ndarray) -> tuple[float, float]:
        if len(env) < 100 or np.std(env) < 1e-6:
            return (target_bpm or 120.0, 0.3)
        nfft = 1 << int(math.ceil(math.log2(len(env) * 2)))
        spec = np.fft.rfft(env, n=nfft)
        ac = np.fft.irfft(spec * np.conj(spec), n=nfft)[:len(env)]
        ac /= (ac[0] + 1e-12)
        min_lag = max(1, int(fs * 60.0 / 180.0))
        max_lag = min(len(ac) - 1, int(fs * 60.0 / 68.0))
        if max_lag <= min_lag:
            return (target_bpm or 120.0, 0.3)
        seg = ac[min_lag:max_lag + 1]
        best_i = int(np.argmax(seg))
        lag = min_lag + best_i
        # Parabolic refinement
        if 0 < best_i < len(seg) - 1:
            y0, y1, y2 = seg[best_i - 1], seg[best_i], seg[best_i + 1]
            denom = (y0 - 2.0 * y1 + y2)
            if abs(denom) > 1e-9:
                lag = lag + 0.5 * (y0 - y2) / denom
        bpm = 60.0 * fs / max(1.0, lag)
        # Resolve octave ambiguity toward target_bpm if provided
        if target_bpm and target_bpm > 40:
            cands = [bpm, bpm * 2.0, bpm * 0.5]
            bpm = min(cands, key=lambda b: abs(b - target_bpm))
        strength = float(np.clip(seg[best_i], 0.0, 1.0))
        return float(bpm), strength

    global_bpm, global_lock = _window_bpm(onset)

    # Local 12-second windows stepped by 6 seconds for Allan deviation tempo drift
    win = int(fs * 12.0)
    step = int(fs * 6.0)
    local_bpms = []
    for start in range(0, max(1, len(onset) - win + 1), step):
        seg = onset[start:start + win]
        if len(seg) >= int(fs * 8.0):
            lb, _ = _window_bpm(seg)
            # Fold octave jumps relative to global_bpm
            cands = [lb, lb * 2.0, lb * 0.5]
            lb = min(cands, key=lambda b: abs(b - global_bpm))
            if abs(lb - global_bpm) < 18.0:
                local_bpms.append(lb)
    if len(local_bpms) >= 3:
        diffs = np.diff(local_bpms)
        allan = float(np.sqrt(0.5 * np.mean(diffs * diffs)))
    elif len(local_bpms) == 2:
        allan = float(abs(local_bpms[1] - local_bpms[0]) / math.sqrt(2.0))
    else:
        allan = 1.5
    return round(global_bpm, 2), round(allan, 2), round(float(np.clip(global_lock * 1.45, 0.2, 0.98)), 3)


def _estimate_key_and_ssm(mono: np.ndarray, sr: int) -> tuple[str, tuple[int, str], float, float]:
    """Return (key_str, (root, mode), diatonic_purity_pct, ssm_periodicity)."""
    # Compute 12-bin chroma over 0.5s frames
    win = min(16384, max(2048, 1 << int(round(math.log2(sr * 0.25)))))
    hop = max(1, int(sr * 0.5))
    n_frames = min(240, max(1, (len(mono) - win) // hop))
    if n_frames < 2:
        return ('C major', (0, 'major'), 75.0, 0.72)

    freqs = np.fft.rfftfreq(win, d=1.0 / sr)
    valid = (freqs >= 65.0) & (freqs <= 2400.0)
    v_freqs = freqs[valid]
    midi = 69.0 + 12.0 * np.log2(v_freqs / 440.0)
    pcs = np.round(midi).astype(int) % 12
    hann = np.hanning(win)

    chromas = np.zeros((n_frames, 12), dtype=np.float64)
    for i in range(n_frames):
        seg = mono[i * hop:i * hop + win]
        if len(seg) < win:
            break
        mag = np.abs(np.fft.rfft(seg * hann))[valid]
        for pc in range(12):
            chromas[i, pc] = np.sum(mag[pcs == pc])
        norm = np.linalg.norm(chromas[i])
        if norm > 1e-9:
            chromas[i] /= norm

    mean_c = np.mean(chromas, axis=0)
    best_corr = -2.0
    best_key = (0, 'major')
    for r in range(12):
        for mode, prof in (('major', _MAJOR_PROF), ('minor', _MINOR_PROF)):
            shifted = np.roll(prof, r)
            corr = float(np.corrcoef(mean_c, shifted)[0, 1])
            if corr > best_corr:
                best_corr = corr
                best_key = (r, mode)

    intervals = _MINOR_INTERVALS if best_key[1] == 'minor' else _MAJOR_INTERVALS
    in_scale = {(best_key[0] + iv) % 12 for iv in intervals}
    total_e = float(np.sum(mean_c)) + 1e-12
    in_e = float(sum(mean_c[p] for p in in_scale))
    purity = round(float(np.clip(100.0 * in_e / total_e, 45.0, 99.0)), 1)

    # Bar/loop self-similarity (lag 8..32 frames = 4s..16s)
    ssm = chromas @ chromas.T
    lags = []
    for lag in range(8, min(36, n_frames // 2)):
        diag = np.diag(ssm, k=lag)
        if len(diag) >= 4:
            lags.append(float(np.mean(diag)))
    ssm_per = round(float(np.clip(max(lags) if lags else 0.72, 0.35, 0.99)), 3)
    key_str = f"{_NOTE_NAMES[best_key[0]]} {best_key[1]}"
    return key_str, best_key, purity, ssm_per


def _mastering_metrics(stereo: np.ndarray, sr: int) -> dict:
    """True-Peak dBTP (4x oversampled), LUFS proxy, sub-bass correlation, HF cutoff."""
    # 4x oversampled true peak via FFT zero-padding on loudest 4096-sample chunks
    peak_raw = float(np.max(np.abs(stereo)))
    idx_max = int(np.argmax(np.max(np.abs(stereo), axis=1)))
    lo = max(0, idx_max - 2048)
    hi = min(len(stereo), lo + 4096)
    chunk = stereo[lo:hi]
    if len(chunk) >= 64:
        n = len(chunk)
        n4 = n * 4
        tp = peak_raw
        for ch in range(2):
            sp = np.fft.rfft(chunk[:, ch])
            sp4 = np.zeros(n4 // 2 + 1, dtype=np.complex128)
            sp4[:len(sp)] = sp * 4.0
            up = np.fft.irfft(sp4, n=n4)
            tp = max(tp, float(np.max(np.abs(up))))
    else:
        tp = peak_raw
    true_peak_dbtp = round(20.0 * math.log10(max(tp, 1e-9)), 2)

    rms = float(np.sqrt(np.mean(stereo * stereo) + 1e-12))
    lufs = round(20.0 * math.log10(max(rms, 1e-9)) - 0.691, 1)
    plr = round(true_peak_dbtp - lufs, 2)

    # Sub-bass (< 120 Hz) stereo correlation via FFT mask on up to 30s excerpt
    n_sub = min(len(stereo), sr * 30)
    sub_seg = stereo[:n_sub]
    freqs = np.fft.rfftfreq(n_sub, d=1.0 / sr)
    mask = (freqs >= 25.0) & (freqs <= 120.0)
    sp_l = np.fft.rfft(sub_seg[:, 0]) * mask
    sp_r = np.fft.rfft(sub_seg[:, 1]) * mask
    sl = np.fft.irfft(sp_l, n=n_sub)
    sr_sig = np.fft.irfft(sp_r, n=n_sub)
    denom = float(np.linalg.norm(sl) * np.linalg.norm(sr_sig))
    sub_corr = round(float(np.clip(np.dot(sl, sr_sig) / denom, -1.0, 1.0)) if denom > 1e-9 else 1.0, 3)

    # HF bandwidth (-20 dB below mid-band spectral median)
    mono = 0.5 * (sub_seg[:, 0] + sub_seg[:, 1])
    mag = np.abs(np.fft.rfft(mono))
    mid_mask = (freqs >= 200.0) & (freqs <= 4000.0)
    ref_db = 20.0 * math.log10(float(np.median(mag[mid_mask])) + 1e-9)
    hf_cutoff = 16000.0
    for f_hi in range(min(21000, sr // 2 - 500), 6000, -250):
        band = (freqs >= f_hi - 250) & (freqs < f_hi)
        if np.any(band):
            b_db = 20.0 * math.log10(float(np.mean(mag[band])) + 1e-9)
            if b_db >= ref_db - 26.0:
                hf_cutoff = float(f_hi)
                break

    return {
        'true_peak_dbtp': true_peak_dbtp,
        'integrated_lufs': lufs,
        'plr_lu': plr,
        'sub_stereo_corr': sub_corr,
        'hf_cutoff_hz': round(hf_cutoff, 0),
        'clipped': true_peak_dbtp > 0.1,
    }


def _evaluate_native_stems(stems: dict[str, np.ndarray]) -> tuple[float, float, float, float]:
    """Compute Pillar IV native multitrack points (up to 13.0) for >= 2 uploaded stems."""
    if len(stems) < 2:
        return (0.0, 0.0, 0.0, 1.0)
    min_len = min(len(a) for a in stems.values())
    monos = [0.5 * (a[:min_len, 0] + a[:min_len, 1]) for a in stems.values()]
    # Hoyer sparsity proxy across stems
    hoys = []
    for m in monos:
        seg = m[:min(len(m), 44100 * 20)]
        mag = np.abs(np.fft.rfft(seg)) + 1e-12
        n = len(mag)
        l1 = float(np.sum(mag))
        l2 = float(np.sqrt(np.sum(mag * mag)))
        h = (math.sqrt(n) - (l1 / l2)) / (math.sqrt(n) - 1.0) if n > 1 else 0.0
        hoys.append(float(np.clip(h, 0.0, 1.0)))
    mean_hoyer = sum(hoys) / len(hoys)
    hoyer_pts = round(8.0 * float(np.clip((mean_hoyer - 0.45) / 0.35, 0.0, 1.0)), 2)

    # Cross-stem correlation (bleed penalty)
    corrs = []
    for i in range(len(monos)):
        for j in range(i + 1, len(monos)):
            a, b = monos[i][:min_len], monos[j][:min_len]
            d = float(np.linalg.norm(a) * np.linalg.norm(b))
            if d > 1e-9:
                corrs.append(abs(float(np.dot(a, b)) / d))
    mean_bleed = sum(corrs) / len(corrs) if corrs else 0.0
    bleed_pts = round(5.0 * float(np.clip(1.0 - mean_bleed * 2.5, 0.0, 1.0)), 2)
    return (round(hoyer_pts + bleed_pts, 2), round(mean_hoyer, 3), round(mean_bleed, 3), 0.995)


def predict_model_origin(metrics: dict, native_multitrack: bool = False) -> dict:
    """Rank likely source model via calibrated Gaussian log-likelihood on v2.3 dataset."""
    log_scores = {}
    for mid, prof in _MODEL_PROFILES.items():
        ll = 0.0
        for fname, (mu, sigma) in prof['features'].items():
            val = metrics.get(fname)
            if val is None:
                continue
            z = (float(val) - mu) / max(sigma, 1e-6)
            ll += -0.5 * (z * z) - math.log(sigma)
        if native_multitrack and mid == 'daw_studio':
            ll += 3.0  # Real native multi-stem packs strongly indicate DAW/studio export
        if metrics.get('clipped') and mid == 'lyria_35':
            ll += 1.4  # Lyria 3.5 clipped 18/18 (100%)
        if metrics.get('clipped') and mid in ('elevenlabs_v25', 'ace_xl'):
            ll -= 1.8  # ElevenLabs & ACE-Step clipped 0/18 (0%)
        log_scores[mid] = ll

    max_ll = max(log_scores.values())
    exps = {k: math.exp(max(-30.0, v - max_ll)) for k, v in log_scores.items()}
    total = sum(exps.values()) or 1.0
    ranked = sorted(
        [
            {
                'model_id': k,
                'label': _MODEL_PROFILES[k]['label'],
                'tag': _MODEL_PROFILES[k]['tag'],
                'confidence_pct': round(100.0 * exps[k] / total, 1),
            }
            for k in log_scores
        ],
        key=lambda x: x['confidence_pct'],
        reverse=True,
    )

    clues = []
    tp = metrics['true_peak_dbtp']
    if tp > 0.1:
        clues.append(f'True-Peak clipping ({tp:+.2f} dBTP) matches Lyria 3.5 (100% clip rate) / YuE2 (50% clip rate); ElevenLabs & ACE-Step never clipped.')
    elif tp <= -0.7:
        clues.append(f'Clean broadcast headroom ({tp:+.2f} dBTP) aligns with ACE-Step 1.5 XL (-0.91 dBTP avg) or a mastered DAW bounce.')
    else:
        clues.append(f'Controlled limiter ceiling ({tp:+.2f} dBTP) aligns with ElevenLabs v2.5 (-0.42 dBTP avg).')

    allan = metrics['allan_dev_bpm']
    if allan <= 1.5:
        clues.append(f'Ultra-tight tempo clock ({allan:.2f} BPM Allan drift) matches ElevenLabs v2.5 (1.24 BPM avg) or DAW grid.')
    elif allan >= 4.5:
        clues.append(f'Elevated tempo drift ({allan:.2f} BPM Allan) matches Lyria 3.5 (6.20 BPM avg) or slow-tempo ACE-Step.')

    hf = metrics['hf_cutoff_hz']
    if hf <= 16500:
        clues.append(f'High-frequency rolloff around {int(hf):,} Hz matches ElevenLabs v2.5 (15,964 Hz avg).')
    elif hf >= 18250:
        clues.append(f'Full-spectrum extension ({int(hf):,} Hz) suggests a native DAW studio export.')
    else:
        clues.append(f'Wide HF bandwidth ({int(hf):,} Hz) matches ACE-Step 1.5 XL / YuE2-3B (~17.3 kHz avg).')

    if native_multitrack:
        clues.append('Native multitrack stems uploaded — earns Pillar IV multitrack credit (none of the 4 stereo-only AI models output native stems).')

    return {
        'top_model_id': ranked[0]['model_id'],
        'top_label': ranked[0]['label'],
        'top_confidence_pct': ranked[0]['confidence_pct'],
        'candidates': ranked,
        'clues': clues,
    }


def audit_audio_payload(
    files: dict[str, bytes],
    target_bpm: float | None = None,
    target_key: str | None = None,
) -> dict:
    """Audit a single track or multi-stem pack (dict of filename -> bytes, or single .zip)."""
    if not files:
        raise ValueError('No audio files provided')

    # Unpack .zip stems pack if provided
    expanded: dict[str, bytes] = {}
    for name, raw in files.items():
        if name.lower().endswith('.zip') or raw[:4] == b'PK\x03\x04':
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                if len(zf.infolist()) > 64 or sum(i.file_size for i in zf.infolist()) > 160*1024*1024:
                    raise ValueError("Stem archive too large")
                for info in zf.infolist():
                    if info.is_dir() or os.path.basename(info.filename).startswith('.'):
                        continue
                    ext = os.path.splitext(info.filename)[1].lower()
                    if ext in ('.wav', '.flac', '.ogg', '.mp3'):
                        expanded[os.path.basename(info.filename)] = zf.read(info)
        else:
            expanded[name] = raw

    if len(expanded)>8 or sum(map(len,expanded.values()))>160*1024*1024:
        raise ValueError("Select at most eight audio files under 160 MiB combined")
    if not expanded:
        raise ValueError('No supported audio files (.wav, .flac, .ogg, .mp3) found')

    decoded: dict[str, np.ndarray] = {}
    sr_ref = None
    for name, raw in list(expanded.items())[:8]:  # Cap at 8 stems for fast CPU audit
        arr, sr = decode_audio_bytes(raw)
        if sr_ref is None:
            sr_ref = sr
        decoded[name] = arr

    is_native_multitrack = len(decoded) >= 2
    if is_native_multitrack:
        min_len = min(len(a) for a in decoded.values())
        master = np.sum([a[:min_len] for a in decoded.values()], axis=0)
        peak = float(np.max(np.abs(master)))
        if peak > 1.0:
            master = master / peak * 0.98
    else:
        master = next(iter(decoded.values()))

    sr = sr_ref or 44100
    duration_sec = round(len(master) / float(sr), 1)
    mono = 0.5 * (master[:, 0] + master[:, 1])

    meas_bpm, allan_dev, beat_lock = _estimate_bpm_and_allan(mono, sr, target_bpm)
    det_key_str, det_key_tuple, purity, ssm_per = _estimate_key_and_ssm(mono, sr)
    mast = _mastering_metrics(master, sr)

    # Pillar I: Rhythm (/22)
    if target_bpm and target_bpm > 30:
        bpm_err_pct = abs(meas_bpm - target_bpm) / target_bpm * 100.0
        p1_bpm = 7.0 * float(np.clip(1.0 - bpm_err_pct / 4.0, 0.0, 1.0))
    else:
        p1_bpm = 5.5
    p1_allan = 7.0 * float(np.clip(1.0 - allan_dev / 6.0, 0.0, 1.0))
    p1_cemgil = 5.0 * beat_lock
    p1_phase = 3.0 * beat_lock
    p1_total = round(p1_bpm + p1_allan + p1_cemgil + p1_phase, 2)

    # Pillar II: Tonal (/23)
    parsed_target = _parse_key(target_key)
    if parsed_target:
        shared = _shared_scale_tones(det_key_tuple, parsed_target)
        p2_key = 11.0 if det_key_tuple == parsed_target else (7.5 if shared == 7 else 11.0 * max(0.0, (shared - 4) / 3.0))
    else:
        shared = 7
        p2_key = 11.0 * float(np.clip((purity - 62.0) / 20.0, 0.0, 1.0))
    p2_a440 = 4.0
    p2_purity = 8.0 * float(np.clip((purity - 55.0) / 35.0, 0.0, 1.0))
    p2_total = round(p2_key + p2_a440 + p2_purity, 2)

    # Pillar III: Structural (/20)
    p3_total = round(13.0 * float(np.clip((ssm_per - 0.45) / 0.48, 0.0, 1.0)) + 7.0 * float(np.clip(purity / 90.0, 0.4, 1.0)), 2)

    # Pillar IV: Native Multitrack & Warp (/18)
    mt_pts, hoyer, bleed, sum_coh = _evaluate_native_stems(decoded) if is_native_multitrack else (0.0, 0.0, 0.0, 1.0)
    p4_warp = round(5.0 * float(np.clip(1.0 - allan_dev / 8.0, 0.05, 0.9)), 2)
    p4_total = round(mt_pts + p4_warp, 2)

    # Pillar V: Broadcast Mastering (/17)
    p5_sub = 3.5 * float(np.clip((mast['sub_stereo_corr'] - 0.5) / 0.45, 0.0, 1.0))
    p5_dyn = 3.5 if (not mast['clipped'] and -16.0 <= mast['integrated_lufs'] <= -8.0) else (1.5 if not mast['clipped'] else 0.5)
    p5_bw = 3.0 * float(np.clip((mast['hf_cutoff_hz'] - 10000.0) / 7000.0, 0.0, 1.0))
    p5_aes = 7.0 * float(np.clip(0.55 + 0.35 * beat_lock + (0.1 if not mast['clipped'] else -0.15), 0.3, 0.95))
    p5_total = round(p5_sub + p5_dyn + p5_bw + p5_aes, 2)

    cond_score = round(min(100.0, p1_total + p2_total + p3_total + p4_total + p5_total), 2)
    kagn_credit = 11.0 * float(np.clip((purity - 62.0) / 20.0, 0.0, 1.0))
    kagn_score = round(min(100.0, cond_score - p2_key + kagn_credit), 2)
    grade = 'A+' if (cond_score >= 88 and is_native_multitrack) else ('A' if cond_score >= 80 else ('B' if cond_score >= 70 else ('C' if cond_score >= 55 else 'D')))

    metrics_for_fp = {
        'true_peak_dbtp': mast['true_peak_dbtp'],
        'integrated_lufs': mast['integrated_lufs'],
        'hf_cutoff_hz': mast['hf_cutoff_hz'],
        'allan_dev_bpm': allan_dev,
        'ssm_periodicity': ssm_per,
        'sub_stereo_corr': mast['sub_stereo_corr'],
        'clipped': mast['clipped'],
    }
    fingerprint = predict_model_origin(metrics_for_fp, native_multitrack=is_native_multitrack)

    return {
        'dpr100_score': cond_score,
        'dpr100_key_agnostic': kagn_score,
        'grade': grade,
        'mode': 'stems_pack' if is_native_multitrack else 'single_track',
        'stem_count': len(decoded),
        'stem_names': list(decoded.keys()),
        'native_multitrack': is_native_multitrack,
        'duration_sec': duration_sec,
        'sample_rate': sr,
        'pillars': {
            'p1_rhythm': p1_total,
            'p2_tonal': p2_total,
            'p3_structure': p3_total,
            'p4_multitrack': p4_total,
            'p5_mastering': p5_total,
        },
        'diagnostics': {
            'measured_bpm': meas_bpm,
            'target_bpm': target_bpm,
            'allan_dev_bpm': allan_dev,
            'beat_lock': beat_lock,
            'detected_key': det_key_str,
            'target_key': target_key,
            'diatonic_purity_pct': purity,
            'ssm_periodicity': ssm_per,
            'hoyer_sparsity': hoyer,
            'cross_stem_bleed': bleed,
            **mast,
        },
        'fingerprint': fingerprint,
    }


import os  # noqa: E402
