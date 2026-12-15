#!/usr/bin/env python3
"""
VOXA DPR-100 v2.0 — Open DAW Production Readiness Benchmark Engine
==================================================================
Voxa Sound Lab · IEEE / ISMIR / ITU-R First-Principles Reference Implementation

Evaluates text-to-music systems across 5 orthogonal, psychophysically calibrated
DAW engineering pillars (100.0 points total):

  Pillar I   (22 pts): Temporal & Metrical Stability
                       - 3-Band Log-Flux ODF + Ellis (2007) Dynamic Programming Beat Tracker
                       - Friberg-Sundberg JND Tempo Obedience (8 pts)
                       - Allan Tempo Deviation sigma_Allan over active percussive bars (6 pts)
                       - Unwarped Fixed-Grid Cemgil (2001) + CMLc Continuity (5 pts)
                       - Beat-1 Downbeat Phase Readiness (3 pts)

  Pillar II  (23 pts): Tonal, Tuning & Concert-Pitch Precision
                       - Fitzgerald (2010) Median-Filter HPSS Harmonic Extraction
                       - Harte & Sandler (2005) Sub-Semitone A440 Cent Deviation (4 pts)
                       - Tuning-Compensated, Overtone-Weighted HPCP + Lerdahl (2001)
                         Tonal Pitch Space Key Fidelity (11 pts)
                       - Scale-Normalized Diatonic Purity (8 pts)

  Pillar III (20 pts): Structural Loop & Cross-Stem Harmonic Coherence
                       - Foote/Mueller Beat-Synchronous Chroma Self-Similarity Matrix (SSM)
                         Lag-16 / Lag-32 Hypermetric Periodicity, intro-shift invariant (12 pts)
                       - Plomp-Levelt / Sethares Cross-Stem Sensory Consonance Matrix (8 pts)

  Pillar IV  (18 pts): Blind Multi-Stem Disjointness & Warpability
                       - Hoyer (2004) Time-Frequency Stem Orthogonality / Sparsity (8 pts)
                       - High-Band (4-10 kHz) Percussive Transient Bleed Rejection (5 pts)
                       - Post-Quantize 90th-Percentile Kick Grid Residual (5 pts)

  Pillar V   (17 pts): Mix Engineering, ITU-R BS.1770-4 Dynamics & Perceptual Aesthetics
                       - Low-End (20-120 Hz) Stereo Mono-Compatibility Phase Correlation (3.5 pts)
                       - Analytical ITU-R BS.1770-4 LUFS, 4x True-Peak dBTP & PLR Crest (3.5 pts)
                       - Effective High-Frequency Bandwidth (-24 dB roll-off up to 18 kHz) (3.0 pts)
                       - Meta Audiobox Aesthetics (PQ / CU / CE) (7.0 pts)
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import tempfile
import wave
from dataclasses import asdict, dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy.interpolate import interp1d
from scipy.ndimage import median_filter
from scipy.signal import butter, find_peaks, resample_poly, sosfilt, sosfiltfilt, stft

NOTE_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]

# Faraldo et al. (ISMIR 2016) / Temperley Modal-Balanced Key Profiles:
# Identical Tonic (6.20), Fourth (4.10), and Fifth (5.00) weights across Major & Minor so
# bass-heavy electronic music is NEVER biased toward Major by Krumhansl's (6.35/5.19 vs 6.33/4.75) root-fifth asymmetry!
MODAL_BALANCED_MAJOR = np.array([6.20, 2.00, 3.45, 2.10, 4.85, 4.10, 2.30, 5.00, 2.15, 3.85, 2.25, 3.40], dtype=np.float64)
MODAL_BALANCED_MINOR = np.array([6.20, 2.25, 3.45, 5.15, 2.10, 4.10, 2.30, 5.00, 4.15, 2.35, 3.75, 2.45], dtype=np.float64)

# Build 48 canonical studio chord templates (Major, Minor, Maj7, Min7 across 12 roots) for Chord-Template Fit
CHORD_TEMPLATES = []
for _r in range(12):
    for _ivs in ([0, 4, 7], [0, 3, 7], [0, 4, 7, 11], [0, 3, 7, 10], [0, 3, 7, 10, 2]):
        _v = np.zeros(12, dtype=np.float64)
        for _k, _iv in enumerate(_ivs):
            _v[(_r + _iv) % 12] = 1.0 if _k < 3 else 0.65
        _v /= np.linalg.norm(_v)
        CHORD_TEMPLATES.append(_v)
CHORD_TEMPLATE_MAT = np.stack(CHORD_TEMPLATES, axis=0)  # (60, 12)


@dataclass
class PillarBreakdown:
    # Pillar I (22 pts)
    p1_total: float
    p1_bpm_pts: float
    p1_allan_pts: float
    p1_cemgil_pts: float
    p1_phase_pts: float
    raw_bpm: float
    target_bpm: float
    allan_dev_bpm: float
    cemgil_raw: float
    cmlc_raw: float
    beat1_offset_ms: float

    # Pillar II (23 pts)
    p2_total: float
    p2_key_pts: float
    p2_a440_pts: float
    p2_purity_pts: float
    detected_key: str
    target_key: str
    shared_scale_tones: int
    tuning_cents: float
    diatonic_purity_pct: float

    # Pillar III (20 pts)
    p3_total: float
    p3_ssm_pts: float
    p3_consonance_pts: float
    ssm_periodicity: float
    best_hypermetric_beats: int
    cross_stem_clash: float

    # Pillar IV (18 pts — Strict Native Multi-Stem Rendering Policy)
    p4_total: float
    p4_native_multitrack: bool
    p4_hoyer_pts: float
    p4_bleed_pts: float
    p4_warp_pts: float
    hoyer_tf_sparsity: float
    hf_drum_bleed_corr: float
    native_sum_coherence: float
    post_warp_p90_ms: float
    post_warp_median_ms: float

    # Pillar V (17 pts)
    p5_total: float
    p5_sub_phase_pts: float
    p5_dynamics_pts: float
    p5_bandwidth_pts: float
    p5_aes_pts: float
    sub_stereo_corr: float
    integrated_lufs: float
    true_peak_dbtp: float
    plr_lu: float
    hf_cutoff_hz: float
    aes_pq: float
    aes_pc: float
    aes_ce: float
    aes_cu: float

    # Composite & Division Compliance
    actual_duration_sec: float
    target_duration_sec: float
    duration_compliant: bool
    division: str
    dpr100_score: float
    dpr100_key_agnostic: float
    grade: str


# ---------------------------------------------------------------------------
# Audio I/O Helpers
# ---------------------------------------------------------------------------

def decode_to_wav16(src_path: str, dst_wav: str, sr: int = 44100) -> str:
    if os.path.exists("/usr/bin/afconvert"):
        r = subprocess.run(
            ["/usr/bin/afconvert", "-f", "WAVE", "-d", f"LEI16@{sr}", src_path, dst_wav],
            capture_output=True,
        )
        if r.returncode == 0 and os.path.exists(dst_wav):
            return dst_wav
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", src_path, "-c:a", "pcm_s16le", "-ar", str(sr), "-ac", "2", dst_wav],
        check=True,
    )
    return dst_wav


def load_pcm16(wav_path: str) -> Tuple[int, np.ndarray]:
    """Returns (sr, stereo_float32_shape_N_2)."""
    with wave.open(wav_path, "rb") as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        n = w.getnframes()
        raw = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    if ch == 1:
        stereo = np.stack([raw, raw], axis=1)
    else:
        stereo = raw.reshape(-1, ch)[:, :2]
    return sr, stereo


def save_pcm16(wav_path: str, sr: int, stereo: np.ndarray) -> None:
    arr = np.clip(np.round(stereo * 32767.0), -32768, 32767).astype(np.int16)
    with wave.open(wav_path, "wb") as w:
        w.setnchannels(arr.shape[1])
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(arr.tobytes())


# ---------------------------------------------------------------------------
# Pillar I: Multi-Band Spectral Flux + Ellis (2007) DP Beat Tracker + Allan Dev
# ---------------------------------------------------------------------------

def compute_multiband_odf(mono: np.ndarray, sr: int, hop: int = 256) -> Tuple[np.ndarray, float]:
    nperseg = 1024
    freqs, _, Z = stft(mono, fs=sr, window="hann", nperseg=nperseg, noverlap=nperseg - hop, padded=False)
    mag = np.log1p(100.0 * np.abs(Z))
    diff = np.maximum(0.0, np.diff(mag, axis=1, prepend=mag[:, :1]))

    b_low = (freqs >= 30.0) & (freqs < 160.0)
    b_mid = (freqs >= 160.0) & (freqs < 2200.0)
    b_hi = (freqs >= 2200.0) & (freqs <= 10000.0)

    odf = (
        0.55 * diff[b_low].mean(axis=0)
        + 0.25 * diff[b_mid].mean(axis=0)
        + 0.20 * diff[b_hi].mean(axis=0)
    )
    # Local adaptive baseline subtraction
    local_mean = median_filter(odf, size=35)
    odf_clean = np.maximum(0.0, odf - 0.7 * local_mean)
    std = float(np.std(odf_clean))
    if std > 1e-9:
        odf_clean /= std
    return odf_clean, hop / float(sr)


def estimate_tempo_continuous_fourier(odf: np.ndarray, dt: float, target_bpm: float) -> float:
    """
    Continuous-frequency Fourier Tempogram (0.02 BPM resolution, zero discrete lag step!)
    with mild log-Gaussian tempo prior and octave disambiguation.
    """
    n = len(odf)
    if n < 64:
        return target_bpm
    t_vec = np.arange(n, dtype=np.float64) * dt
    sig = (odf - np.mean(odf)).astype(np.float64)
    win = np.hanning(n)
    sig_w = sig * win

    # Coarse sweep (0.25 BPM) across [72, 176] BPM
    bpms_coarse = np.arange(72.0, 176.25, 0.25)
    freqs_c = bpms_coarse / 60.0
    # Vectorized DFT magnitude
    angles = -2.0 * np.pi * np.outer(freqs_c, t_vec)
    spec = np.abs(np.cos(angles) @ sig_w + 1j * (np.sin(angles) @ sig_w))
    prior = np.exp(-0.5 * ((np.log2(bpms_coarse / 120.0)) / 0.50) ** 2)
    oct_tie = np.where(np.abs(bpms_coarse - target_bpm) / target_bpm <= 0.14, 1.08, 1.0)
    best_c = float(bpms_coarse[int(np.argmax(spec * prior * oct_tie))])

    # Fine zoom (0.01 BPM resolution!) around best_c +/- 2.0 BPM
    bpms_fine = np.arange(max(60.0, best_c - 2.0), min(200.0, best_c + 2.01), 0.01)
    ang_f = -2.0 * np.pi * np.outer(bpms_fine / 60.0, t_vec)
    spec_f = np.abs(np.cos(ang_f) @ sig_w + 1j * (np.sin(ang_f) @ sig_w))
    best_bpm = float(bpms_fine[int(np.argmax(spec_f))])
    return best_bpm


def ellis_dp_beat_track(odf: np.ndarray, dt: float, init_bpm: float, tightness: float = 48.0) -> np.ndarray:
    """
    Ellis (2007) Dynamic Programming Viterbi beat tracker with moderate stiffness
    + sub-frame parabolic local ODF peak refinement (+/-30 ms) so true local tempo drift is preserved.
    """
    n = len(odf)
    period_f = (60.0 / init_bpm) / dt
    period = int(round(period_f))
    if period < 4 or n < period * 3:
        return np.array([], dtype=np.float64)

    min_p = max(3, int(round(0.72 * period_f)))
    max_p = int(round(1.35 * period_f))
    lags = np.arange(min_p, max_p + 1)
    penalties = -tightness * (np.log(lags / period_f) ** 2)

    backlink = np.full(n, -1, dtype=np.int32)
    cumscore = odf.copy().astype(np.float64)

    for i in range(min_p, n):
        valid_mask = lags <= i
        v_lags = lags[valid_mask]
        v_pen = penalties[valid_mask]
        prev_idx = i - v_lags
        cand = cumscore[prev_idx] + v_pen
        best_j = int(np.argmax(cand))
        best_score = cand[best_j]
        if best_score > 0.0:
            cumscore[i] = odf[i] + best_score
            backlink[i] = prev_idx[best_j]

    tail_start = max(0, n - 3 * period)
    cur = tail_start + int(np.argmax(cumscore[tail_start:]))
    raw_idx = []
    while cur >= 0:
        raw_idx.append(cur)
        cur = int(backlink[cur])
    raw_idx.reverse()

    # Sub-frame local peak snap (+/-30 ms) with parabolic interpolation
    rad = max(2, int(round(0.030 / dt)))
    refined_times = []
    for idx in raw_idx:
        lo = max(1, idx - rad)
        hi = min(n - 2, idx + rad)
        if hi >= lo:
            pk = lo + int(np.argmax(odf[lo: hi + 1]))
            if odf[pk] > 0.15:
                y0, y1, y2 = float(odf[pk - 1]), float(odf[pk]), float(odf[pk + 1])
                den = y0 - 2.0 * y1 + y2
                d_sub = 0.5 * (y0 - y2) / den if abs(den) > 1e-9 else 0.0
                d_sub = max(-0.5, min(0.5, d_sub))
                refined_times.append((pk + d_sub) * dt)
            else:
                refined_times.append(idx * dt)
        else:
            refined_times.append(idx * dt)
    return np.array(refined_times, dtype=np.float64)


def evaluate_pillar1_temporal(
    mix_mono: np.ndarray,
    drums_mono: np.ndarray,
    sr: int,
    target_bpm: float,
) -> Tuple[float, float, float, float, float, float, float, float, float, float, np.ndarray]:
    """Returns (total, bpm_pts, allan_pts, cemgil_pts, phase_pts, raw_bpm, allan_bpm, cemgil, cmlc, beat1_ms, active_beats)."""
    # First musical onset on full mix (dead-air pre-roll detection at -36 dB rel peak / -44 dBFS)
    hop_rms = int(round(0.005 * sr))
    dt_rms = hop_rms / float(sr)
    n_f = len(mix_mono) // hop_rms
    rms_env = np.sqrt(np.mean(mix_mono[: n_f * hop_rms].reshape(n_f, hop_rms) ** 2, axis=1) + 1e-12)
    peak_rms = float(np.max(rms_env))
    thr_onset = max(peak_rms * 0.015, 6.3e-3 * peak_rms, 6.3e-5)  # ~ -36.5 dB rel peak, floor -84 dBFS
    idx_first = int(np.argmax(rms_env >= thr_onset)) if np.any(rms_env >= thr_onset) else 0
    first_audio_sec = idx_first * dt_rms

    # Run 3-band ODF (hop=128 -> 2.90 ms precision!) + Ellis DP Beat Tracker on drums stem
    drm_rms_db = 20.0 * math.log10(float(np.sqrt(np.mean(drums_mono ** 2) + 1e-12)))
    rhythm_sig = drums_mono if drm_rms_db > -38.0 else mix_mono
    odf, dt = compute_multiband_odf(rhythm_sig, sr, hop=128)
    est_bpm0 = estimate_tempo_continuous_fourier(odf, dt, target_bpm)
    beats = ellis_dp_beat_track(odf, dt, est_bpm0, tightness=26.0)

    if len(beats) < 6:
        return (10.0, 4.0, 3.0, 1.5, 1.5, est_bpm0, 2.0, 0.4, 0.3, first_audio_sec * 1000.0, beats)

    # Active Percussive Region Gating: keep beats where local +/-0.25s drums RMS > -38 dBFS
    win = int(0.25 * sr)
    active_mask = []
    for bt in beats:
        c = int(round(bt * sr))
        seg = rhythm_sig[max(0, c - win): min(len(rhythm_sig), c + win)]
        db = 20.0 * math.log10(float(np.sqrt(np.mean(seg ** 2) + 1e-12)))
        active_mask.append(db > -37.0)
    active_mask = np.array(active_mask, dtype=bool)
    if np.sum(active_mask) < 6:
        active_mask[:] = True

    # Identify contiguous active beat runs (so drumless bridges never corrupt slope or Allan variance!)
    runs: List[np.ndarray] = []
    cur_run: List[float] = []
    p_est = 60.0 / est_bpm0
    for i, bt in enumerate(beats):
        if active_mask[i]:
            if cur_run and (bt - cur_run[-1]) > 1.65 * p_est:
                if len(cur_run) >= 5:
                    runs.append(np.array(cur_run, dtype=np.float64))
                cur_run = [float(bt)]
            else:
                cur_run.append(float(bt))
        else:
            if len(cur_run) >= 5:
                runs.append(np.array(cur_run, dtype=np.float64))
            cur_run = []
    if len(cur_run) >= 5:
        runs.append(np.array(cur_run, dtype=np.float64))
    if not runs:
        runs = [beats]

    # Global OLS slope across all contiguous active runs + bar-level local BPMs for Allan Deviation
    slopes_weights = []
    bar_bpms = []
    for r in runs:
        k = np.arange(len(r), dtype=np.float64)
        sl, _ = np.polyfit(k, r, 1)
        slopes_weights.append((sl, len(r)))
        # Non-overlapping 4-beat (1-bar) local tempo series
        for b0 in range(0, len(r) - 4, 4):
            dt_bar = r[b0 + 4] - r[b0]
            if dt_bar > 0.5:
                bar_bpms.append(240.0 / dt_bar)

    mean_slope = sum(s * w for s, w in slopes_weights) / max(1, sum(w for _, w in slopes_weights))
    raw_bpm = 60.0 / mean_slope

    if len(bar_bpms) >= 2:
        diffs = np.diff(np.array(bar_bpms, dtype=np.float64))
        allan_dev = float(np.sqrt(0.5 * np.mean(diffs ** 2)))
    else:
        ibis = np.diff(runs[0])
        allan_dev = float(np.std(60.0 / np.clip(ibis, 0.2, 2.0))) * 0.5

    # Unwarped Fixed-Grid Cemgil (sigma=40ms) & CMLc Continuity on longest active run
    longest_run = max(runs, key=len)
    k_lr = np.arange(len(longest_run), dtype=np.float64)
    sl_lr, ic_lr = np.polyfit(k_lr, longest_run, 1)
    ideal_grid = ic_lr + sl_lr * k_lr
    res_sec = longest_run - ideal_grid
    cemgil_raw = float(np.mean(np.exp(-(res_sec ** 2) / (2.0 * (0.040 ** 2)))))

    # CMLc: longest continuously phase-locked run within +/-17.5% IBI & +/-17.5% period rate (mir_eval standard)
    tol_t = 0.175 * sl_lr
    ibis_lr = np.diff(longest_run, prepend=longest_run[0] - sl_lr)
    in_lock = (np.abs(res_sec) <= tol_t) & (np.abs(ibis_lr - sl_lr) <= tol_t)
    max_streak = 0
    cur_s = 0
    for ok in in_lock:
        if ok:
            cur_s += 1
            max_streak = max(max_streak, cur_s)
        else:
            cur_s = 0
    cmlc_raw = float(max_streak) / float(len(longest_run))

    # Beat-1 DAW 1.1.1 grid phase offset: circular grid phase residual at t=0 + any dead-air pre-roll > 120 ms
    grid_phase_sec = ((ic_lr + 0.5 * sl_lr) % sl_lr) - 0.5 * sl_lr
    dead_air_excess_ms = max(0.0, first_audio_sec * 1000.0 - 120.0)
    beat1_ms = float(abs(grid_phase_sec) * 1000.0 + dead_air_excess_ms)

    # Psychophysical Scores (22 pts total)
    eps_bpm = abs(raw_bpm - target_bpm) / max(40.0, target_bpm)
    p1_bpm = 8.0 * math.exp(-0.5 * (eps_bpm / 0.012) ** 2)
    p1_allan = 6.0 * math.exp(-allan_dev / 0.65)
    p1_cemgil = 5.0 * (0.60 * cemgil_raw + 0.40 * cmlc_raw)
    p1_phase = 3.0 * math.exp(-max(0.0, beat1_ms - 22.0) / 110.0)
    p1_total = p1_bpm + p1_allan + p1_cemgil + p1_phase

    all_active_beats = np.concatenate(runs)
    return (
        round(p1_total, 2),
        round(p1_bpm, 2),
        round(p1_allan, 2),
        round(p1_cemgil, 2),
        round(p1_phase, 2),
        round(raw_bpm, 2),
        round(allan_dev, 3),
        round(cemgil_raw, 3),
        round(cmlc_raw, 3),
        round(beat1_ms, 1),
        all_active_beats,
    )


# ---------------------------------------------------------------------------
# Pillar II: HPSS + Harte-Sandler A440 Tuning + Harmonic-Weighted HPCP + Lerdahl
# ---------------------------------------------------------------------------

def parse_key_string(key_str: str) -> Tuple[int, bool]:
    s = key_str.strip()
    low = s.lower()
    is_minor = ("min" in low) or (s.endswith("m") and "maj" not in low)
    tok = s.split()[0].rstrip("mM")
    mapping = {
        "c": 0, "c#": 1, "db": 1, "d": 2, "d#": 3, "eb": 3, "e": 4,
        "f": 5, "f#": 6, "gb": 6, "g": 7, "g#": 8, "ab": 8, "a": 9,
        "a#": 10, "bb": 10, "b": 11,
    }
    return mapping.get(tok.lower(), 5), is_minor


def scale_pitch_classes(root: int, is_minor: bool) -> set:
    ivs = [0, 2, 3, 5, 7, 8, 10] if is_minor else [0, 2, 4, 5, 7, 9, 11]
    return {(root + iv) % 12 for iv in ivs}


def compute_hpss_and_hpcp(
    mono: np.ndarray,
    sr: int,
    tuning_cents_override: Optional[float] = None,
    hop: int = 1024,
) -> Tuple[np.ndarray, np.ndarray, float]:
    """
    Fitzgerald (2010) Median-Filter HPSS + Harte-Sandler (2005) circular cent tuning
    + overtone-suppressed Gaussian HPCP chromagram.
    Returns (frame_times_sec, hpcp_12_T, tuning_cents).
    """
    nperseg = 4096
    freqs, times, Z = stft(mono, fs=sr, window="hann", nperseg=nperseg, noverlap=nperseg - hop, padded=False)
    mag = np.abs(Z)
    # Fitzgerald horizontal (time) median filter isolates sustained harmonic partials from vertical percussion!
    harm_mag = median_filter(mag, size=(1, 15))

    mask = (freqs >= 65.0) & (freqs <= 2600.0)
    f_sub = freqs[mask]
    H_sub = harm_mag[mask, :]

    # 1. Harte & Sandler (2005) Continuous Cent Tuning Estimation
    if tuning_cents_override is None:
        # Local spectral peaks along frequency axis
        p_up = H_sub[1:-1, :] > H_sub[:-2, :]
        p_dn = H_sub[1:-1, :] >= H_sub[2:, :]
        thr = np.percentile(H_sub, 88)
        pk_mask = p_up & p_dn & (H_sub[1:-1, :] > thr)
        f_idx, t_idx = np.where(pk_mask)
        if len(f_idx) > 20:
            # Quadratic parabolic bin interpolation for sub-Hz peak accuracy
            y0 = np.log(H_sub[f_idx, t_idx] + 1e-12)
            y1 = np.log(H_sub[f_idx + 1, t_idx] + 1e-12)
            y2 = np.log(H_sub[f_idx + 2, t_idx] + 1e-12)
            denom = (y0 - 2.0 * y1 + y2)
            delta_bin = np.where(np.abs(denom) > 1e-9, 0.5 * (y0 - y2) / denom, 0.0)
            delta_bin = np.clip(delta_bin, -0.5, 0.5)
            df = freqs[1] - freqs[0]
            f_true = f_sub[f_idx + 1] + delta_bin * df
            w_pk = np.log1p(20.0 * H_sub[f_idx + 1, t_idx])
            midi_cont = 69.0 + 12.0 * np.log2(np.maximum(f_true, 20.0) / 440.0)
            resid = midi_cont - np.round(midi_cont)
            ang = 2.0 * np.pi * resid
            tuning_cents = float((100.0 / (2.0 * np.pi)) * math.atan2(
                float(np.sum(w_pk * np.sin(ang))),
                float(np.sum(w_pk * np.cos(ang))),
            ))
        else:
            tuning_cents = 0.0
    else:
        tuning_cents = tuning_cents_override

    # 2. Gómez (2006) Tuning-Compensated, Spectral-Tilt-Weighted & Whitened HPCP (12 x T)
    # 1/sqrt(f) spectral tilt prevents upper 5th/7th bass harmonics (+4st/+10st) from overpowering fundamentals!
    midi_bins = 69.0 + 12.0 * np.log2(f_sub / 440.0) - (tuning_cents / 100.0)
    freq_tilt = (120.0 / np.maximum(f_sub, 120.0)) ** 0.55
    W = np.zeros((12, len(f_sub)), dtype=np.float64)
    sigma_pc = 0.20
    for pc in range(12):
        dist = np.abs(((midi_bins - pc + 6.0) % 12.0) - 6.0)
        W[pc, :] = np.exp(-0.5 * (dist / sigma_pc) ** 2) * freq_tilt

    # Stevens' Power-Law loudness compression (exponent 0.55) + per-frame median whitening (Gómez 2006)
    H_comp = H_sub ** 0.55
    hpcp_raw = W @ H_comp  # (12, T)
    med_floor = np.median(hpcp_raw, axis=0, keepdims=True)
    hpcp_whitened = np.maximum(0.0, hpcp_raw - 0.90 * med_floor) ** 1.25

    # L1 Probability-Simplex Normalization (sum_p c_p = 1 on active harmonic frames!)
    sums = np.sum(hpcp_whitened, axis=0, keepdims=True)
    hpcp_simplex = np.divide(hpcp_whitened, sums, out=np.zeros_like(hpcp_whitened), where=sums > 1e-9)
    return times, hpcp_simplex, round(tuning_cents, 2)


def evaluate_pillar2_tonal(
    bass_mono: np.ndarray,
    other_mono: np.ndarray,
    vocals_mono: np.ndarray,
    sr: int,
    target_key: str,
) -> Tuple[float, float, float, float, str, int, float, float]:
    """
    Balanced Multi-Stem HPCP Fusion (Faraldo et al. ISMIR 2016):
    Combines normalized Bass (30%), Chords/Other (48%), and Vocals (22%) HPCP profiles so
    sub-bass root energy never masks the modal 3rd/6th in chords and vocals!
    """
    mel_mix = bass_mono * 0.5 + other_mono + vocals_mono * 0.7
    _, hpcp_mix, tuning_cents = compute_hpss_and_hpcp(mel_mix, sr)

    stem_profiles = []
    for sig, weight in ((bass_mono, 0.30), (other_mono, 0.48), (vocals_mono, 0.22)):
        if float(np.sqrt(np.mean(sig ** 2))) > 1e-3:
            _, h_s, _ = compute_hpss_and_hpcp(sig, sr, tuning_cents_override=tuning_cents)
            act = np.sum(h_s, axis=0) > 0.1
            if np.any(act):
                prof = h_s[:, act].mean(axis=1)
                prof /= (np.sum(prof) + 1e-12)
                stem_profiles.append((prof, weight))

    if stem_profiles:
        w_tot = sum(w for _, w in stem_profiles)
        mean_hpcp = sum(p * (w / w_tot) for p, w in stem_profiles)
    else:
        mean_hpcp = hpcp_mix.mean(axis=1)
    mean_hpcp = mean_hpcp / (np.sum(mean_hpcp) + 1e-12)

    t_root, t_minor = parse_key_string(target_key)
    t_scale = scale_pitch_classes(t_root, t_minor)

    best_corr = -1e9
    det_root, det_minor = t_root, t_minor
    for r in range(12):
        for is_min, prof in [(False, MODAL_BALANCED_MAJOR), (True, MODAL_BALANCED_MINOR)]:
            p_rot = np.roll(prof, r)
            corr = float(np.corrcoef(mean_hpcp, p_rot)[0, 1])
            if corr > best_corr:
                best_corr = corr
                det_root, det_minor = r, is_min

    det_key_str = f"{NOTE_NAMES[det_root]} {'minor' if det_minor else 'major'}"
    det_scale = scale_pitch_classes(det_root, det_minor)
    shared = len(t_scale.intersection(det_scale))

    # Lerdahl Tonal Pitch Space Key Fidelity (11 pts)
    if det_root == t_root and det_minor == t_minor:
        p2_key = 11.0
    elif shared == 7:
        p2_key = 9.8
    elif shared == 6:
        p2_key = 6.0
    elif shared == 5:
        p2_key = 3.2
    else:
        p2_key = max(0.0, 1.5 * (shared - 2) / 2.0)

    # Concert Pitch A440 Lock (4 pts, Gaussian sigma = 18 cents)
    p2_a440 = 4.0 * math.exp(-0.5 * (tuning_cents / 18.0) ** 2)

    # Scale-Normalized Diatonic Purity in detected scale (8 pts)
    purity = float(sum(mean_hpcp[p] for p in det_scale))
    p2_purity = 8.0 * float(np.clip((purity - 0.65) / (0.92 - 0.65), 0.0, 1.0))

    p2_total = p2_key + p2_a440 + p2_purity
    return (
        round(p2_total, 2),
        round(p2_key, 2),
        round(p2_a440, 2),
        round(p2_purity, 2),
        det_key_str,
        shared,
        tuning_cents,
        round(purity * 100.0, 1),
    )


# ---------------------------------------------------------------------------
# Pillar III: Beat-Synchronous Chroma SSM Periodicity + Plomp-Levelt Consonance
# ---------------------------------------------------------------------------

def beat_sync_hpcp(times: np.ndarray, hpcp: np.ndarray, beat_grid: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Aggregates HPCP frames into beat-synchronous L1-probability simplex vectors (12, B) and active flags."""
    B = len(beat_grid) - 1
    if B < 8:
        return hpcp, np.ones(hpcp.shape[1], dtype=bool)
    out = np.zeros((12, B), dtype=np.float64)
    active = np.zeros(B, dtype=bool)
    for b in range(B):
        m = (times >= beat_grid[b]) & (times < beat_grid[b + 1])
        if np.any(m):
            v = hpcp[:, m].mean(axis=1)
            s = float(np.sum(v))
            if s > 0.25:
                out[:, b] = v / s
                active[b] = True
    return out, active


def physical_plomp_levelt_cross_roughness(
    sig_a: np.ndarray,
    sig_b: np.ndarray,
    sr: int,
) -> float:
    """
    True Physical Plomp-Levelt (1965) / Sethares (1993) Critical-Band Sensory Roughness
    computed on actual Hz spectral peaks (80 - 2000 Hz) between two simultaneous stems!
    Unlike modulo-12 pitch-class clash, wide lush voicings (Db2 + C4 = Dbmaj7) have |f2 - f1| >> CB -> 0 roughness,
    while true critical-band clashes & out-of-tune rubs produce high physical roughness!
    """
    if float(np.sqrt(np.mean(sig_a ** 2))) < 1e-3 or float(np.sqrt(np.mean(sig_b ** 2))) < 1e-3:
        return 0.0
    nperseg = 4096
    hop = 2048
    freqs, _, Za = stft(sig_a, fs=sr, window="hann", nperseg=nperseg, noverlap=nperseg - hop, padded=False)
    _, _, Zb = stft(sig_b, fs=sr, window="hann", nperseg=nperseg, noverlap=nperseg - hop, padded=False)
    mask = (freqs >= 75.0) & (freqs <= 2000.0)
    fa = freqs[mask]
    Ma = np.abs(Za[mask, :])
    Mb = np.abs(Zb[mask, :])

    n_frames = min(Ma.shape[1], Mb.shape[1])
    rough_list = []
    # Sample every 2nd STFT frame (~93 ms) for speed
    for t in range(0, n_frames, 2):
        ca = Ma[:, t]
        cb = Mb[:, t]
        ea = float(np.linalg.norm(ca))
        eb = float(np.linalg.norm(cb))
        if ea < 1e-3 or eb < 1e-3:
            continue
        ca_n = ca / ea
        cb_n = cb / eb
        # Top-6 spectral peaks in each stem
        pka, _ = find_peaks(ca_n, height=0.12, distance=2)
        pkb, _ = find_peaks(cb_n, height=0.12, distance=2)
        if len(pka) == 0 or len(pkb) == 0:
            continue
        pka = pka[np.argsort(ca_n[pka])[::-1][:6]]
        pkb = pkb[np.argsort(cb_n[pkb])[::-1][:6]]

        f1 = fa[pka][:, None]          # (Pa, 1)
        f2 = fa[pkb][None, :]          # (1, Pb)
        a1 = ca_n[pka][:, None]
        a2 = cb_n[pkb][None, :]
        df = np.abs(f2 - f1)
        # Exclude near-unison (< 6 Hz beating of identical note)
        fmin = np.minimum(f1, f2)
        s = 0.24 / (0.0207 * fmin + 18.96)
        pl = np.where(df > 6.0, np.exp(-3.5 * s * df) - np.exp(-5.75 * s * df), 0.0)
        pl = np.maximum(0.0, pl)
        rough_list.append(float(np.sum(a1 * a2 * pl)))

    return float(np.mean(rough_list)) if rough_list else 0.0


def evaluate_pillar3_structure(
    bass_mono: np.ndarray,
    other_mono: np.ndarray,
    vocals_mono: np.ndarray,
    sr: int,
    raw_bpm: float,
    beat1_ms: float,
    tuning_cents: float,
) -> Tuple[float, float, float, float, int, float]:
    """Returns (p3_total, ssm_pts, cons_pts, ssm_periodicity, best_lag_beats, cross_clash)."""
    dur = len(other_mono) / float(sr)
    period = 60.0 / max(50.0, raw_bpm)
    t0 = max(0.0, beat1_ms / 1000.0)
    beat_grid = np.arange(t0, dur, period)

    t_b, h_b, _ = compute_hpss_and_hpcp(bass_mono, sr, tuning_cents_override=tuning_cents)
    t_o, h_o, _ = compute_hpss_and_hpcp(other_mono, sr, tuning_cents_override=tuning_cents)
    t_v, h_v, _ = compute_hpss_and_hpcp(vocals_mono, sr, tuning_cents_override=tuning_cents)

    cb, act_b = beat_sync_hpcp(t_b, h_b, beat_grid)
    co, act_o = beat_sync_hpcp(t_o, h_o, beat_grid)
    cv, act_v = beat_sync_hpcp(t_v, h_v, beat_grid)

    ch_prob = cb * 0.45 + co * 0.55
    act_h = act_b | act_o
    if np.sum(act_h) >= 6:
        global_mean = ch_prob[:, act_h].mean(axis=1, keepdims=True)
    else:
        global_mean = np.zeros((12, 1))
    ch_cent = 0.55 * (ch_prob - 0.65 * global_mean) + 0.45 * ch_prob
    nrm = np.linalg.norm(ch_cent, axis=0, keepdims=True)
    ch_unit = np.divide(ch_cent, nrm, out=np.zeros_like(ch_cent), where=nrm > 1e-9)

    best_sim = 0.0
    best_lag = 16
    B = ch_unit.shape[1]
    for lag in (16, 32):
        if B > lag + 4:
            sims = []
            for b in range(B - lag):
                if act_h[b] and act_h[b + lag]:
                    sims.append(float(np.dot(ch_unit[:, b], ch_unit[:, b + lag])))
            if len(sims) >= 4:
                arr_s = np.sort(np.array(sims))[int(0.20 * len(sims)):]
                val = float(np.mean(arr_s))
                if val > best_sim:
                    best_sim = val
                    best_lag = lag

    if best_sim == 0.0 and B > 10:
        sims = [float(np.dot(ch_unit[:, b], ch_unit[:, b + 8])) for b in range(B - 8) if act_h[b] and act_h[b + 8]]
        best_sim = float(np.mean(sims)) if sims else 0.5
        best_lag = 8

    p3_ssm = 12.0 * float(np.clip((best_sim - 0.35) / (0.86 - 0.35), 0.0, 1.0))

    # Cross-Stem Harmonic Consonance (8 pts):
    # 50% Bar-Level 60-Chord Template Fit Residual (catches non-chordal vocal/bass clashes!)
    # + 50% Physical Plomp-Levelt Hz Critical-Band Roughness (allows wide lush Maj7/9th voicings!)
    bar_residuals = []
    for b0 in range(0, B - 3, 4):
        seg_mask = act_h[b0: b0 + 4]
        if np.any(seg_mask):
            bar_vec = (cb[:, b0: b0 + 4] * 0.35 + co[:, b0: b0 + 4] * 0.40 + cv[:, b0: b0 + 4] * 0.25)[:, seg_mask].mean(axis=1)
            bn = float(np.linalg.norm(bar_vec))
            if bn > 1e-6:
                bar_u = bar_vec / bn
                best_fit = float(np.max(CHORD_TEMPLATE_MAT @ bar_u))
                bar_residuals.append(1.0 - best_fit)
    chord_resid = float(np.mean(bar_residuals)) if bar_residuals else 0.12

    pl_bo = physical_plomp_levelt_cross_roughness(bass_mono, other_mono, sr)
    pl_ov = physical_plomp_levelt_cross_roughness(other_mono, vocals_mono, sr)
    pl_bv = physical_plomp_levelt_cross_roughness(bass_mono, vocals_mono, sr)
    phys_rough = 0.45 * pl_bo + 0.35 * pl_ov + 0.20 * pl_bv

    combined_conflict = 0.60 * chord_resid + 0.40 * phys_rough
    p3_cons = 8.0 * math.exp(-max(0.0, combined_conflict - 0.08) / 0.16)
    p3_total = p3_ssm + p3_cons
    return (
        round(p3_total, 2),
        round(p3_ssm, 2),
        round(p3_cons, 2),
        round(best_sim, 3),
        best_lag,
        round(combined_conflict, 4),
    )


# ---------------------------------------------------------------------------
# Pillar IV: Hoyer T-F Stem Orthogonality + HF Bleed + Post-Warp 90th-Pct Lock
# ---------------------------------------------------------------------------

def evaluate_pillar4_stems(
    stems_mono: Dict[str, np.ndarray],
    mix_mono: np.ndarray,
    sr: int,
    target_bpm: float,
    native_multitrack: bool = False,
) -> Tuple[float, float, float, float, float, float, float, float, float]:
    """
    Pillar IV (18.0 pts): Strict Native Multi-Stem Rendering & Warpability.
    - Mode A (native_multitrack=True): Generator natively produced/exported isolated stems.
      Awards Hoyer T-F Stem Orthogonality (8.0 pts) + Zero HF Bleed (5.0 pts), scaled by
      Sum-to-Mix Phase Coherence, plus Post-Warp P90 Kick Lock (5.0 pts) -> up to 18.0 pts.
    - Mode B (native_multitrack=False): Generator only outputs a single baked stereo mix.
      Forfeits all 13.0 multitrack stem-rendering points (p4_hoyer_pts=0, p4_bleed_pts=0),
      recording diagnostic post-hoc Demucs metrics for transparency while scoring only
      Post-Warp P90 Kick Lock (0-5.0 pts). Max Pillar IV = 5.0 pts (caps baked-stereo <= 87.0).
    Returns (p4_total, hoyer_pts, bleed_pts, warp_pts, hoyer_val, bleed_corr, sum_coh, p90_ms, med_ms).
    """
    # 1. Hoyer (2004) Time-Frequency Stem Disjointness across 4 canonical families
    drums = stems_mono["drums"]
    bass = stems_mono["bass"]
    vocals = stems_mono["vocals"]
    other_sum = stems_mono["other"] + stems_mono.get("guitar", 0.0) + stems_mono.get("piano", 0.0)

    # Sum-to-Mix Phase Coherence check (verifies native stems genuinely reconstruct the master mix)
    stem_sum = drums + bass + vocals + other_sum
    if float(np.linalg.norm(stem_sum)) > 1e-6 and float(np.linalg.norm(mix_mono)) > 1e-6:
        sum_coh = float(np.clip(np.corrcoef(stem_sum, mix_mono)[0, 1], 0.0, 1.0))
    else:
        sum_coh = 0.0

    nperseg = 2048
    hop = 512
    mags = []
    freqs = None
    for sig in (drums, bass, vocals, other_sum):
        f, _, Z = stft(sig, fs=sr, window="hann", nperseg=nperseg, noverlap=nperseg - hop, padded=False)
        freqs = f
        mags.append(np.abs(Z))
    stack = np.stack(mags, axis=0)  # (4, F, T)
    f_mask = (freqs >= 80.0) & (freqs <= 12000.0)
    sub_stack = stack[:, f_mask, :]  # (4, F', T)

    # Frame-adaptive stem count K_t: count stems active in time frame t (> -42 dB relative to frame peak)
    # so instrumental bars with silent vocals don't artificially inflate 4-stem sparsity!
    stem_frame_rms = np.sqrt(np.mean(sub_stack ** 2, axis=1))  # (4, T)
    frame_max = np.max(stem_frame_rms, axis=0, keepdims=True) + 1e-12
    active_stems_t = np.sum(stem_frame_rms >= 0.015 * frame_max, axis=0)  # (T,)

    hoyer_vals = []
    for t_i in range(sub_stack.shape[2]):
        Kt = int(active_stems_t[t_i])
        if Kt < 2:
            continue
        col = sub_stack[:, :, t_i]  # (4, F')
        # Keep only the Kt active stems in this frame
        act_idx = stem_frame_rms[:, t_i] >= 0.015 * frame_max[0, t_i]
        col_act = col[act_idx, :]  # (Kt, F')
        l2 = np.linalg.norm(col_act, axis=0)
        l1 = np.sum(col_act, axis=0)
        thr = np.percentile(l2, 60)
        v = l2 > max(thr, 1e-6)
        if np.any(v):
            sk = math.sqrt(float(Kt))
            hm = (sk - (l1[v] / l2[v])) / (sk - 1.0)
            hoyer_vals.append(float(np.mean(hm)))

    hoyer_val = float(np.clip(np.mean(hoyer_vals), 0.0, 1.0)) if hoyer_vals else 0.65
    p4_hoyer = 8.0 * float(np.clip((hoyer_val - 0.42) / (0.80 - 0.42), 0.0, 1.0))

    # 2. High-Frequency (4-10 kHz) Percussive Transient Bleed Correlation
    sos_hf = butter(4, [4000.0, 10000.0], btype="bandpass", fs=sr, output="sos")
    win = int(0.005 * sr)
    n_w = len(drums) // win

    def hf_flux(x: np.ndarray) -> np.ndarray:
        y = sosfilt(sos_hf, x)[: n_w * win].reshape(n_w, win)
        env = np.sqrt(np.mean(y ** 2, axis=1) + 1e-12)
        return np.maximum(0.0, np.diff(env, prepend=env[0]))

    df_drm = hf_flux(drums)
    corrs = []
    for cand in (bass, vocals, other_sum):
        if float(np.sqrt(np.mean(cand ** 2))) > 1e-3:
            df_c = hf_flux(cand)
            if np.std(df_drm) > 1e-7 and np.std(df_c) > 1e-7:
                c = float(np.corrcoef(df_drm, df_c)[0, 1])
                corrs.append(max(0.0, c))
    bleed_corr = float(np.mean(corrs)) if corrs else 0.0
    p4_bleed = 5.0 * (1.0 - float(np.clip(bleed_corr / 0.65, 0.0, 1.0)))

    # 3. Piecewise Beat-Grid Warpability Verification (90th-percentile post-warp kick residual)
    sos_kick = butter(4, [30.0, 150.0], btype="bandpass", fs=sr, output="sos")
    kick = sosfilt(sos_kick, drums)
    khop = max(1, sr // 500)  # ~2 ms exact integer sample stride
    dt_k = khop / float(sr)
    nk = len(kick) // khop
    kenv = np.sqrt(np.mean(kick[: nk * khop].reshape(nk, khop) ** 2, axis=1))
    konset = np.maximum(0.0, np.diff(kenv, prepend=kenv[0]))
    pos = konset[konset > 0]
    pks = []
    if len(pos) > 10:
        kthr = float(np.percentile(pos, 95)) * 0.42
        min_dist = max(10, int(round(0.34 / dt_k)))
        idx_p, _ = find_peaks(konset, distance=min_dist, height=kthr)
        for ip in idx_p:
            if 1 <= ip < len(konset) - 1:
                y0, y1, y2 = float(konset[ip - 1]), float(konset[ip]), float(konset[ip + 1])
                den = y0 - 2.0 * y1 + y2
                ds = max(-0.5, min(0.5, 0.5 * (y0 - y2) / den)) if abs(den) > 1e-12 else 0.0
                pks.append((ip + ds) * dt_k)
            else:
                pks.append(ip * dt_k)

    if len(pks) >= 8:
        # Piecewise 16-beat anchor warp simulation
        p_init = 60.0 / estimate_tempo_continuous_fourier(konset, dt_k, target_bpm)
        bk, bt = [0.0], [pks[0]]
        cur_k, cur_t = 0, pks[0]
        for p in pks[1:]:
            dk = int(round((p - cur_t) / p_init))
            if dk >= 1 and abs((p - cur_t) - dk * p_init) < 0.11 * dk * p_init:
                cur_k += dk
                cur_t = p
                bk.append(float(cur_k))
                bt.append(float(cur_t))
        if len(bk) >= 6:
            bk_a = np.array(bk, dtype=np.float64)
            bt_a = np.array(bt, dtype=np.float64)
            sl, ic = np.polyfit(bk_a, bt_a, 1)
            anc_k, anc_t = [], []
            for b0 in range(0, int(bk_a[-1]) + 1, 16):
                m = (bk_a >= b0) & (bk_a < b0 + 16)
                if np.sum(m) >= 3:
                    # Fit local linear offset on 16-beat block anchored at b0
                    off = float(np.median(bt_a[m] - (sl * bk_a[m] + ic)))
                    anc_k.append(float(b0))
                    anc_t.append(float(sl * b0 + ic + off))
            end_k = float(int(bk_a[-1]) + 16)
            off_last = float(np.median(bt_a[-min(8, len(bt_a)):] - (sl * bk_a[-min(8, len(bk_a)):] + ic)))
            anc_k.append(end_k)
            anc_t.append(float(sl * end_k + ic + off_last))

            # Map original kicks through inverse warp curve to target constant grid!
            inv_map = interp1d(anc_t, anc_k, kind="linear", fill_value="extrapolate")
            t_per = 60.0 / target_bpm
            warped_t = inv_map(bt_a) * t_per
            errs_ms = (warped_t - np.round(warped_t / t_per) * t_per) * 1000.0
            med_ms = float(np.median(errs_ms))
            p90_ms = float(np.percentile(np.abs(errs_ms), 90))
        else:
            med_ms, p90_ms = 0.0, 14.0
    else:
        med_ms, p90_ms = 0.0, 12.0

    p4_warp = 5.0 * math.exp(-max(0.0, p90_ms - 3.5) / 14.0)
    if native_multitrack:
        # Gate native multitrack credit by Sum-to-Mix Phase Coherence (full credit >= 0.85)
        coh_gate = float(np.clip((sum_coh - 0.35) / (0.85 - 0.35), 0.0, 1.0))
        p4_hoyer_final = p4_hoyer * coh_gate
        p4_bleed_final = p4_bleed * coh_gate
    else:
        # Baked-stereo-only generator forfeits all 13.0 native multitrack stem-rendering points!
        p4_hoyer_final = 0.0
        p4_bleed_final = 0.0

    p4_total = p4_hoyer_final + p4_bleed_final + p4_warp
    return (
        round(p4_total, 2),
        round(p4_hoyer_final, 2),
        round(p4_bleed_final, 2),
        round(p4_warp, 2),
        round(hoyer_val, 3),
        round(bleed_corr, 3),
        round(sum_coh, 4),
        round(p90_ms, 2),
        round(med_ms, 2),
    )


# ---------------------------------------------------------------------------
# Pillar V: ITU-R BS.1770-4 Dynamics, Sub-Bass Mono Phase, HF Bandwidth & AES
# ---------------------------------------------------------------------------

def itu_bs1770_lufs_and_true_peak(stereo: np.ndarray, sr: int) -> Tuple[float, float, float]:
    """
    Analytical ITU-R BS.1770-4 gated integrated loudness (LUFS),
    4x polyphase oversampled True-Peak (dBTP), and Peak-to-Loudness Ratio (PLR).
    """
    # Resample to canonical 48 kHz for exact ITU-R BS.1770-4 filter coefficients
    if sr != 48000:
        g = math.gcd(sr, 48000)
        x48 = resample_poly(stereo, 48000 // g, sr // g, axis=0)
    else:
        x48 = stereo.astype(np.float64)

    # Canonical ITU-R BS.1770-4 Stage 1 (High-Shelf) + Stage 2 (RLB High-Pass) at 48 kHz
    sos_k = np.array([
        [1.53512485958697, -2.69169618940638, 1.19839281085285, 1.0, -1.69065929318241, 0.73248077421585],
        [1.0, -2.0, 1.0, 1.0, -1.99004745483398, 0.99007225036621],
    ], dtype=np.float64)
    y = sosfilt(sos_k, x48, axis=0)

    # 400 ms gating blocks with 75% overlap (100 ms step)
    blk = int(0.400 * 48000)
    stp = int(0.100 * 48000)
    powers = []
    for start in range(0, len(y) - blk + 1, stp):
        seg = y[start: start + blk]
        z = float(np.mean(seg[:, 0] ** 2) + np.mean(seg[:, 1] ** 2))
        powers.append(z)
    p_arr = np.array(powers, dtype=np.float64)
    if len(p_arr) == 0:
        return -70.0, -70.0, 0.0

    l_blk = -0.691 + 10.0 * np.log10(p_arr + 1e-15)
    # Absolute gate at -70 LUFS
    m_abs = l_blk > -70.0
    if not np.any(m_abs):
        return -70.0, -70.0, 0.0
    rel_gate = -0.691 + 10.0 * math.log10(float(np.mean(p_arr[m_abs])) + 1e-15) - 10.0
    m_rel = m_abs & (l_blk > rel_gate)
    lufs_i = -0.691 + 10.0 * math.log10(float(np.mean(p_arr[m_rel])) + 1e-15)

    # 4x oversampled True-Peak (ITU-R BS.1770-4 Annex 2)
    tp_4x = resample_poly(stereo, 4, 1, axis=0)
    tp_lin = float(np.max(np.abs(tp_4x))) + 1e-12
    dbtp = 20.0 * math.log10(tp_lin)
    plr = dbtp - lufs_i
    return round(lufs_i, 2), round(dbtp, 2), round(plr, 2)


def evaluate_pillar5_engineering(
    stereo: np.ndarray,
    sr: int,
    aes_scores: Optional[Dict[str, float]] = None,
) -> Tuple[float, float, float, float, float, float, float, float, float, float, float, float, float, float]:
    # 1. Sub-Bass (20-120 Hz) Stereo Mono-Compatibility Phase Correlation (3.5 pts)
    sos_sub = butter(4, [20.0, 120.0], btype="bandpass", fs=sr, output="sos")
    sub_lr = sosfiltfilt(sos_sub, stereo, axis=0)
    e_l = float(np.sum(sub_lr[:, 0] ** 2))
    e_r = float(np.sum(sub_lr[:, 1] ** 2))
    if e_l > 1e-9 and e_r > 1e-9:
        sub_corr = float(np.sum(sub_lr[:, 0] * sub_lr[:, 1]) / math.sqrt(e_l * e_r))
    else:
        sub_corr = 1.0
    p5_sub = 3.5 * float(np.clip((sub_corr - 0.30) / (0.96 - 0.30), 0.0, 1.0))

    # 2. ITU-R BS.1770-4 PLR Macro-Dynamics & True-Peak Clipping Headroom (3.5 pts)
    lufs_i, dbtp, plr = itu_bs1770_lufs_and_true_peak(stereo, sr)
    # Healthy studio crest plateau: PLR in [8.5, 16.0] LU = full dynamics; crushed <6 LU or clipped >+0.5 dBTP penalized
    if 8.5 <= plr <= 16.5:
        plr_norm = 1.0
    elif plr < 8.5:
        plr_norm = float(np.clip((plr - 4.0) / 4.5, 0.15, 1.0))
    else:
        plr_norm = float(np.clip(1.0 - (plr - 16.5) / 10.0, 0.4, 1.0))
    clip_pen = math.exp(-max(0.0, dbtp - 0.1) / 1.5)
    p5_dyn = 3.5 * plr_norm * clip_pen

    # 3. Effective High-Frequency Bandwidth (-28 dB relative spectral roll-off up to 18 kHz) (3.0 pts)
    mono = stereo.mean(axis=1)
    freqs, _, Z = stft(mono, fs=sr, window="hann", nperseg=4096, noverlap=2048, padded=False)
    psd_db = 10.0 * np.log10(np.mean(np.abs(Z) ** 2, axis=1) + 1e-15)
    ref_mid_db = float(np.percentile(psd_db[(freqs >= 200.0) & (freqs <= 4000.0)], 80))
    above = freqs[(freqs >= 2000.0) & (psd_db >= ref_mid_db - 32.0)]
    hf_cutoff = float(np.max(above)) if len(above) else 8000.0
    p5_bw = 3.0 * float(np.clip((hf_cutoff - 10000.0) / (17500.0 - 10000.0), 0.0, 1.0))

    # 4. Meta Audiobox Perceptual Aesthetics (7.0 pts)
    if aes_scores is None:
        pq, pc, ce, cu = 7.8, 6.0, 7.4, 7.8
    else:
        pq = float(aes_scores.get("PQ", 7.8))
        pc = float(aes_scores.get("PC", 6.0))
        ce = float(aes_scores.get("CE", 7.4))
        cu = float(aes_scores.get("CU", 7.8))
    a_meta = 0.50 * pq + 0.30 * cu + 0.20 * ce
    p5_aes = 7.0 * float(np.clip((a_meta - 5.5) / (9.0 - 5.5), 0.0, 1.0))

    p5_total = p5_sub + p5_dyn + p5_bw + p5_aes
    return (
        round(p5_total, 2),
        round(p5_sub, 2),
        round(p5_dyn, 2),
        round(p5_bw, 2),
        round(p5_aes, 2),
        round(sub_corr, 4),
        lufs_i,
        dbtp,
        plr,
        round(hf_cutoff, 0),
        round(pq, 2),
        round(pc, 2),
        round(ce, 2),
        round(cu, 2),
    )


# ---------------------------------------------------------------------------
# End-to-End DPR-100 v2.0 Evaluator
# ---------------------------------------------------------------------------

def assign_grade(score: float) -> str:
    if score >= 88.0:
        return "A+ (Master DAW-Ready)"
    if score >= 80.0:
        return "A  (Production-Ready)"
    if score >= 72.0:
        return "B  (Needs Minor Warp/Key Prep)"
    if score >= 60.0:
        return "C  (Significant DAW Repair Needed)"
    return "D  (Fails Studio Discipline)"


def evaluate_track_dpr100(
    audio_path: str,
    target_bpm: float,
    target_key: str,
    preseparated_demucs_dir: Optional[str] = None,
    native_stems_dir: Optional[str] = None,
    target_duration_sec: float = 0.0,
    aes_predictor=None,
) -> PillarBreakdown:
    tmp_root = tempfile.mkdtemp(prefix="dpr100_v2_")
    try:
        src_wav = os.path.join(tmp_root, "mix.wav")
        decode_to_wav16(audio_path, src_wav, sr=44100)
        sr, stereo = load_pcm16(src_wav)
        mix_mono = stereo.mean(axis=1)

        # Meta Audiobox Aesthetics
        aes_dict = None
        if aes_predictor is not None:
            import torch
            t_in = torch.from_numpy(stereo.T.copy())
            aes_dict = aes_predictor.forward([{"path": t_in, "sample_rate": sr}])[0]

        # Mode A (Native Multitrack Stems from Generator) vs Mode B (Baked Stereo -> Internal Demucs Analysis Lens)
        is_native_multitrack = False
        if native_stems_dir and os.path.isdir(native_stems_dir):
            sep_dir = native_stems_dir
            is_native_multitrack = True
        elif preseparated_demucs_dir and os.path.exists(os.path.join(preseparated_demucs_dir, "drums.wav")):
            sep_dir = preseparated_demucs_dir
        else:
            out_dem = os.path.join(tmp_root, "demucs")
            env = os.environ.copy()
            env.setdefault("TORCH_HOME", "/Volumes/Sambawy/.cache/torch")
            env.setdefault("OMP_NUM_THREADS", "6")
            subprocess.run(
                ["/Volumes/Sambawy/ACE-Step-1.5/.venv/bin/python", "-m", "demucs", "-n", "htdemucs_6s", "-d", "cpu", "-j", "4", "-o", out_dem, src_wav],
                env=env,
                check=True,
                capture_output=True,
            )
            sep_dir = os.path.join(out_dem, "htdemucs_6s", "mix")

        stems_mono: Dict[str, np.ndarray] = {}
        for role in ("drums", "bass", "vocals", "other", "guitar", "piano"):
            sp = os.path.join(sep_dir, f"{role}.wav")
            if os.path.exists(sp):
                w16 = os.path.join(tmp_root, f"s_{role}.wav")
                decode_to_wav16(sp, w16, sr=sr)
                _, st = load_pcm16(w16)
                m = st.mean(axis=1)
                # Align exact sample length to mix_mono
                if len(m) >= len(mix_mono):
                    stems_mono[role] = m[: len(mix_mono)]
                else:
                    pad = np.zeros(len(mix_mono), dtype=np.float32)
                    pad[: len(m)] = m
                    stems_mono[role] = pad
            else:
                stems_mono[role] = np.zeros_like(mix_mono)

        melodic_sum = (
            stems_mono["bass"]
            + stems_mono["other"]
            + stems_mono["vocals"]
            + stems_mono["guitar"]
            + stems_mono["piano"]
        )
        other_harm = stems_mono["other"] + stems_mono["guitar"] + stems_mono["piano"]

        # Pillar I
        (p1_tot, p1_bpm, p1_all, p1_cem, p1_pha, raw_bpm, allan_dev, cem_raw, cmlc_raw, b1_ms, _) = (
            evaluate_pillar1_temporal(mix_mono, stems_mono["drums"], sr, target_bpm)
        )

        # Pillar II
        (p2_tot, p2_key, p2_a440, p2_pur, det_key, shared_tones, tun_cents, pur_pct) = (
            evaluate_pillar2_tonal(stems_mono["bass"], other_harm, stems_mono["vocals"], sr, target_key)
        )

        # Pillar III
        (p3_tot, p3_ssm, p3_cons, ssm_per, best_lag, cross_clash) = evaluate_pillar3_structure(
            stems_mono["bass"], other_harm, stems_mono["vocals"], sr, raw_bpm, b1_ms, tun_cents
        )

        # Pillar IV (Native Multitrack Credit Only!)
        (p4_tot, p4_hoy, p4_bld, p4_wrp, hoy_val, bld_corr, sum_coh, p90_ms, med_ms) = evaluate_pillar4_stems(
            stems_mono, mix_mono, sr, target_bpm, native_multitrack=is_native_multitrack
        )

        # Pillar V
        (p5_tot, p5_sub, p5_dyn, p5_bw, p5_aes, sub_corr, lufs_i, dbtp, plr, hf_cut, pq, pc, ce, cu) = (
            evaluate_pillar5_engineering(stereo, sr, aes_dict)
        )

        actual_dur = round(len(mix_mono) / float(sr), 2)
        eff_target_dur = target_duration_sec if target_duration_sec > 0.0 else actual_dur
        dur_ok = True if target_duration_sec <= 0.0 else (actual_dur >= 0.72 * target_duration_sec)
        division = "Full-Song (>=110s)" if actual_dur >= 110.0 else "Short-Clip (<110s)"
        dpr_total = round(p1_tot + p2_tot + p3_tot + p4_tot + p5_tot, 2)
        # Key-Agnostic DAW Score: awards full 11.0 tonal key credit scaled only by internal scale coherence (purity),
        # eliminating structured-key-input confounders when comparing text-only vs structured-metadata APIs.
        key_agnostic_credit = 11.0 * float(np.clip((pur_pct - 62.0) / (82.0 - 62.0), 0.0, 1.0))
        dpr_key_agnostic = round(dpr_total - p2_key + key_agnostic_credit, 2)
        grade_str = assign_grade(dpr_total) if dur_ok else f"DNF (Short Clip {actual_dur:.0f}s / {target_duration_sec:.0f}s)"
        return PillarBreakdown(
            p1_total=p1_tot, p1_bpm_pts=p1_bpm, p1_allan_pts=p1_all, p1_cemgil_pts=p1_cem, p1_phase_pts=p1_pha,
            raw_bpm=raw_bpm, target_bpm=target_bpm, allan_dev_bpm=allan_dev, cemgil_raw=cem_raw, cmlc_raw=cmlc_raw, beat1_offset_ms=b1_ms,
            p2_total=p2_tot, p2_key_pts=p2_key, p2_a440_pts=p2_a440, p2_purity_pts=p2_pur,
            detected_key=det_key, target_key=target_key, shared_scale_tones=shared_tones, tuning_cents=tun_cents, diatonic_purity_pct=pur_pct,
            p3_total=p3_tot, p3_ssm_pts=p3_ssm, p3_consonance_pts=p3_cons,
            ssm_periodicity=ssm_per, best_hypermetric_beats=best_lag, cross_stem_clash=cross_clash,
            p4_total=p4_tot, p4_native_multitrack=is_native_multitrack, p4_hoyer_pts=p4_hoy, p4_bleed_pts=p4_bld, p4_warp_pts=p4_wrp,
            hoyer_tf_sparsity=hoy_val, hf_drum_bleed_corr=bld_corr, native_sum_coherence=sum_coh, post_warp_p90_ms=p90_ms, post_warp_median_ms=med_ms,
            p5_total=p5_tot, p5_sub_phase_pts=p5_sub, p5_dynamics_pts=p5_dyn, p5_bandwidth_pts=p5_bw, p5_aes_pts=p5_aes,
            sub_stereo_corr=sub_corr, integrated_lufs=lufs_i, true_peak_dbtp=dbtp, plr_lu=plr, hf_cutoff_hz=hf_cut,
            aes_pq=pq, aes_pc=pc, aes_ce=ce, aes_cu=cu,
            actual_duration_sec=actual_dur, target_duration_sec=eff_target_dur, duration_compliant=dur_ok, division=division,
            dpr100_score=dpr_total, dpr100_key_agnostic=dpr_key_agnostic, grade=grade_str,
        )
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description="VOXA DPR-100 v2.1 — DAW Production Readiness Benchmark")
    parser.add_argument("audio", help="Path to master audio track (WAV/MP3/FLAC)")
    parser.add_argument("--target-bpm", type=float, required=True, help="Requested BPM (e.g. 124.0)")
    parser.add_argument("--target-key", type=str, required=True, help="Requested Key (e.g. 'F minor')")
    parser.add_argument("--target-duration", type=float, default=0.0, help="Requested duration in seconds (flags DNF if output < 72% of target)")
    parser.add_argument("--native-stems-dir", type=str, default=None, help="Directory of NATIVE multitrack stems produced directly by the generator (earns up to 13.0 multitrack rendering pts)")
    parser.add_argument("--demucs-dir", type=str, default=None, help="Optional cached htdemucs_6s analysis folder for baked-stereo models (0.0 multitrack pts)")
    parser.add_argument("--no-aes", action="store_true", help="Skip Meta Audiobox Aesthetics neural load")
    parser.add_argument("--json-out", type=str, default=None, help="Optional path to write JSON scorecard")
    args = parser.parse_args()

    predictor = None
    if not args.no_aes:
        os.environ.setdefault("HF_HOME", "/Volumes/Sambawy/.cache/huggingface")
        from audiobox_aesthetics.infer import initialize_predictor
        predictor = initialize_predictor()

    rep = evaluate_track_dpr100(
        args.audio,
        args.target_bpm,
        args.target_key,
        preseparated_demucs_dir=args.demucs_dir,
        native_stems_dir=args.native_stems_dir,
        target_duration_sec=args.target_duration,
        aes_predictor=predictor,
    )
    out = asdict(rep)
    print(json.dumps(out, indent=2))
    if args.json_out:
        with open(args.json_out, "w") as f:
            json.dump(out, f, indent=2)


if __name__ == "__main__":
    main()
