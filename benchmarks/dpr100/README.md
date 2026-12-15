# VOXA DPR-100 — DAW Production Readiness Benchmark (`v2.3`)

**DPR-100** is VOXA Audio Lab's open-source audio metrology benchmark for evaluating whether AI-generated music is genuinely **DAW-production ready** — not just pleasant in a 30-second browser preview, but beat-locked, harmonically consistent, structurally coherent, free of True-Peak clipping, and multitrack-ready over full `150 s` multi-section arrangements.

- **Live interactive results & playable samples:** https://voxavocals.com/benchmark
- **Dataset (`v2.3`, Dec 2026):** `72` full-length multi-section vocal songs (`6` studio genres × `3` independent seeds × `4` flagship models = `18` songs/model, `3.15` hours of audited audio)

## Latest 72-Song Multi-Genre Leaderboard (`N = 18` / Model)

| Rank | Model | Conditioned DPR-100 (`Mean ± 95% CI`) | Key-Agnostic DAW (`Mean ± 95% CI`) | BPM Hit (`±1.5%`) | Mean Allan Drift | Key Hit (`Exact / Rel`) | True-Peak Clips (`> +0.1 dBTP`) |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **#1** | **ElevenLabs `music_v2_5`** (Paid Cloud) | **64.00 ± 4.63** | **66.17 ± 4.17** | **15/18 (83%)** | **1.24 BPM** | 6/18 (9/18) | **0/18 (0%)** |
| **#2** | **ACE-Step 1.5 XL-Turbo** (Open 4B · L4) | **57.90 ± 4.56** | **58.81 ± 5.17** | 11/18 (61%) | 4.00 BPM | **9/18 (12/18)** | **0/18 (0%)** |
| **#3** | **YuE2-3B** (Open 3B ABC · L40S) | **54.36 ± 5.20** | **57.78 ± 4.98** | 7/18 (39%) | 2.57 BPM | 2/18 (4/18) | 9/18 (50%) |
| **#4** | **Google Lyria 3.5** (Paid Cloud) | **46.27 ± 3.78** | **52.53 ± 3.69** | 4/18 (22%) | 6.20 BPM | 0/18 (1/18) | **18/18 (100%)** |

> **Industry Bottleneck:** `0 / 72` songs reached Grade A (`≥ 80`) because all four models output baked stereo mixes, forfeiting all `13.0` Pillar IV native multitrack points (hard ceiling `87.0`).

## 5-Pillar Scoring Formula (`0–100`)

1. **Pillar I — Rhythmic & Beat-Grid Stability (`/22`):** Exact BPM accuracy, Allan deviation tempo drift ($\sigma_{\text{Allan}}$), Cemgil beat-lock score, and Beat-1 downbeat phase offset.
2. **Pillar II — Tonal & Harmonic Engineering (`/23`):** Target key obedience (or scale-internal diatonic purity in Key-Agnostic mode), A440 concert pitch accuracy (cents), and diatonic scale purity.
3. **Pillar III — Structural & Cross-Stem Consistency (`/20`):** Self-Similarity Matrix (SSM) hypermetric bar/loop periodicity and harmonic consonance across sections.
4. **Pillar IV — Native Multitrack & Warp Utility (`/18`):** Strict native-stem gate (`13.0` pts for Hoyer TF-sparsity + zero HF drum bleed, coherence-gated; `0/13` for baked stereo) + post-warp p90 timing error (`5.0` pts).
5. **Pillar V — Broadcast Mastering & Aesthetics (`/17`):** Sub-bass mono correlation, ITU-R BS.1770-4 True-Peak & LUFS dynamics headroom, HF bandwidth (`-20 dB`), and Meta Audiobox Aesthetics (`PQ`).

## Files in This Directory

- `dpr100.py` — Full v2.3 Python metrology engine
- `suite_prompts.py` — Canonical 6-genre `150 s` studio prompt suite (`G1`–`G6`)
- `v23_multigenre_stats.json` — Aggregate statistics, per-genre means, and pairwise Welch's t-tests
- `scorecards/` — All 72 individual JSON scorecards (`g1..g6 × 4 models × 3 seeds`)
- `TEST_REPORT.md` — Full forensic engineering report
- `SUNO_6GENRE_PROMPTS.md` — Copy-paste prompt pack to append Suno (`+18` songs)

## Quick Start

```bash
pip install numpy scipy librosa pyloudnorm soundfile
python dpr100.py path/to/song.wav --bpm 124 --key "F minor" --out scorecard.json
```

## License

MIT License — part of [Voxa Audio Lab](https://voxavocals.com).
