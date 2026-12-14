# ACE-Step 1.5 XL Music GPU Service (Modal L4)

Voxa Audio Lab runs **ACE-Step 1.5 XL** on Modal L4 GPUs (24 GB VRAM) via [gpu/ace_modal_app.py](file:///home/antigravity/sambawy01/Voxa/gpu/ace_modal_app.py), separate from Kokoro TTS so music weights never slow down speech cold starts.

## Architecture

- **`AceFast` (L4, `scaledown_window=60s`):** Loads `acestep-v15-xl-turbo` (8 steps, `shift=3.0`) + `acestep-5Hz-lm-1.7B`. Serves `text2music`, `soundtrack`, `cover`, `repaint`, `/draft` (0-credit songwriter), and `/analyze` (0-credit track analyzer).
- **`AceBase` (L4, `scaledown_window=60s`):** Loads `acestep-v15-xl-base` (`use_adg=True`) + `acestep-5Hz-lm-1.7B`. Serves `lego` (add instrument layer), `extract` / `extract_pack` (12-stem separation), and `complete` (Vocal→Band).
- **Fit-to-Slot Mastering:** Automatically trims trailing silence, applies `-14 LUFS` loudness normalization, and renders clean musical fade-outs or 1.5s equal-power seamless loop crossfades for podcast/audiobook beds.

## Deploy

```bash
modal secret create voxa-ace-gpu VOXA_ACE_TOKEN=$(python3 -c "import secrets;print(secrets.token_urlsafe(32))")
modal deploy gpu/ace_modal_app.py
```

Then point Fly.io at the printed Modal URL:

```bash
fly secrets set -a voxa-zpukmw \
  VOXA_ACE_URL=https://<workspace>--voxa-audio-lab-music-acefast-web.modal.run \
  VOXA_ACE_TOKEN=<the same token>
```

When `VOXA_ACE_URL` is unset (local dev or CI), [music.py](file:///home/antigravity/sambawy01/Voxa/music.py) automatically runs a pure-Python stereo WAV preview synthesizer so the `/music` studio, waveform editor, stem mixer, and test suite work without a GPU.
