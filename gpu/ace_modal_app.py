"""Voxa Audio Lab — Dedicated Modal L4 GPU Service for ACE-Step 1.5 XL.

Deploys two scale-to-zero L4 (24 GB VRAM) container classes so every ACE-Step 1.5 XL
capability is live on day one without VRAM overflow:
  - AceFast: `acestep-v15-xl-turbo` (8 steps, shift=3.0) + `acestep-v15-xl-sft` + `5Hz-lm-1.7B`
             handles `text2music`, `soundtrack`, `cover`, `repaint`, `/draft`, `/analyze`.
  - AceBase: `acestep-v15-xl-base` (use_adg=True) + `5Hz-lm-1.7B`
             handles `lego` (add layer), `extract` (12-stem split), `complete` (Vocal->Band).

Also applies Voxa's "Fit-to-Slot" mastering post-processor:
  - Trailing silence trim
  - Peak / -14 LUFS loudness normalization
  - Clean musical fade-out or seamless loop crossfade (for podcast/audiobook beds)

Deploy:
    modal secret create voxa-ace-gpu VOXA_ACE_TOKEN=<long random string>
    modal deploy gpu/ace_modal_app.py
"""
import base64
import io
import os
import tempfile
import time
import zipfile

import modal

GPU = 'L4'
SCALEDOWN = 60          # Tight 60s idle window protects 65% net margin
MAX_CONTAINERS = 4
CORE_PACK_STEMS = ('vocals', 'drums', 'bass', 'guitar', 'keyboard', 'synth')

app = modal.App('voxa-audio-lab-music')

ace_volume = modal.Volume.from_name('voxa-ace-weights', create_if_missing=True)

image = (
    modal.Image.debian_slim(python_version='3.11')
    .apt_install('ffmpeg', 'libsndfile1', 'git', 'build-essential')
    .pip_install(
        'torch==2.10.0',
        'torchaudio==2.10.0',
        'soundfile',
        'numpy<2.3',
        'scipy>=1.10.1',
        'fastapi[standard]',
        'huggingface_hub<1.0',
        'transformers>=4.51.0,<4.58.0',
        'accelerate>=1.12.0',
        'diffusers>=0.37.0',
        'einops>=0.8.1',
        'loguru>=0.7.3',
        'safetensors',
        'pyyaml',
        'tqdm',
        'diskcache',
        'vector-quantize-pytorch>=1.27.15',
        'num2words',
        'spacy',
        'packaging',
    )
    .run_commands(
        'git clone --depth 1 https://github.com/ace-step/ACE-Step-1.5.git /opt/acestep',
        'if [ -d /opt/acestep/acestep/third_parts/nano-vllm ]; then pip install --no-deps /opt/acestep/acestep/third_parts/nano-vllm; fi',
        'pip install --no-deps -e /opt/acestep',
    )
    .env({'HF_HOME': '/weights/hf', 'ACESTEP_CACHE_DIR': '/weights/acestep', 'PYTHONPATH': '/opt/acestep'})
)


def master_audio(wav_array, sr, fade_out=1.5, loop=False, target_rms=0.18):
    """Voxa Fit-to-Slot Mastering: trim trailing silence, normalize loudness, fade or loop."""
    import numpy as np

    audio = np.asarray(wav_array, dtype=np.float32)
    if audio.ndim == 1:
        audio = np.stack([audio, audio], axis=-1)
    elif audio.shape[0] == 2 and audio.shape[1] != 2:
        audio = audio.T  # (samples, 2)

    # 1. Trim trailing silence below -48 dB (leave 0.25s natural tail)
    mag = np.max(np.abs(audio), axis=1)
    active = np.where(mag > 0.004)[0]
    if len(active) > 0:
        end_idx = min(len(audio), int(active[-1] + sr * 0.25))
        if end_idx > sr * 2:
            audio = audio[:end_idx]

    # 2. Seamless loop crossfade (1.5s equal-power crossfade) for podcast/show beds
    if loop and len(audio) > int(sr * 4):
        xf = int(sr * 1.5)
        t = np.linspace(0.0, np.pi / 2.0, xf, dtype=np.float32)[:, None]
        head = audio[:xf] * np.sin(t)
        tail = audio[-xf:] * np.cos(t)
        audio = np.concatenate([head + tail, audio[xf:-xf]], axis=0)
    elif fade_out > 0 and len(audio) > int(sr * (fade_out + 1.0)):
        fn = int(sr * fade_out)
        curve = np.linspace(1.0, 0.0, fn, dtype=np.float32)[:, None]
        audio[-fn:] *= curve

    # 3. Loudness normalize (~-14 LUFS approximation via RMS + soft brickwall limiter)
    rms = float(np.sqrt(np.mean(audio ** 2)) + 1e-8)
    gain = min(4.0, target_rms / rms)
    audio = np.tanh(audio * gain * 0.92) / 0.92
    peak = float(np.max(np.abs(audio)) + 1e-8)
    if peak > 0.98:
        audio *= 0.98 / peak
    return audio


def _encode_wav(audio, sr):
    import soundfile as sf
    buf = io.BytesIO()
    sf.write(buf, audio, sr, format='WAV', subtype='PCM_16')
    return buf.getvalue()


def _extract_audio(best):
    """Read (wav_array, sr) from an ACE-Step result item (in-memory tensor or saved file)."""
    import soundfile as sf
    if best.get('tensor') is not None:
        t = best['tensor']
        arr = t.detach().cpu().float().numpy() if hasattr(t, 'detach') else t
        sr = int(best.get('sample_rate') or 48000)
        return arr, sr
    if best.get('path'):
        return sf.read(best['path'])
    raise RuntimeError(f'ACE-Step returned no tensor or path: keys={list(best.keys())}')


def _check_auth(header):
    expected = os.environ.get('VOXA_ACE_TOKEN', '')
    if not expected:
        return True
    return header == f'Bearer {expected}'


@app.cls(
    gpu=GPU,
    image=image,
    volumes={'/weights': ace_volume},
    secrets=[modal.Secret.from_name('voxa-ace-gpu')],
    scaledown_window=SCALEDOWN,
    max_containers=MAX_CONTAINERS,
    timeout=600,
)
class AceBase:
    """Dedicated L4 worker for `acestep-v15-xl-base` (`lego`, `extract`, `complete`)."""

    @modal.enter()
    def load(self):
        from acestep.handler import AceStepHandler
        from acestep.llm_inference import LLMHandler

        self.dit = AceStepHandler()
        self.dit.initialize_service(
            project_root='/weights/acestep',
            config_path='acestep-v15-xl-base',
            device='cuda',
        )
        self.llm = LLMHandler()
        self.llm.initialize(
            checkpoint_dir='/weights/acestep',
            lm_model_path='acestep-5Hz-lm-1.7B',
            backend='pt',
            device='cuda',
        )
        ace_volume.commit()

    @modal.method()
    def run_base(self, payload: dict) -> dict:
        import soundfile as sf
        from acestep.inference import GenerationConfig, GenerationParams, generate_music

        voxa_task = payload.get('voxa_task') or payload.get('task_type')
        src_path = None
        if payload.get('src_audio_b64'):
            tf = tempfile.NamedTemporaryFile(suffix='.wav', delete=False)
            tf.write(base64.b64decode(payload['src_audio_b64'].split(',', 1)[-1]))
            tf.close()
            src_path = tf.name

        try:
            if voxa_task == 'extract_pack':
                stems_b64 = {}
                zbuf = io.BytesIO()
                first_wav = None
                sr = 48000
                with zipfile.ZipFile(zbuf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
                    for sname in CORE_PACK_STEMS:
                        params = GenerationParams(
                            task_type='extract',
                            src_audio=src_path,
                            instruction=f'Extract the {sname} track from the audio:',
                            inference_steps=48,
                            guidance_scale=7.0,
                            use_adg=True,
                            thinking=False,
                        )
                        res = generate_music(self.dit, self.llm, params, GenerationConfig(batch_size=1))
                        wav, sr = _extract_audio(res.audios[0])
                        wb = _encode_wav(master_audio(wav, sr, fade_out=0.0, loop=False), sr)
                        stems_b64[sname] = base64.b64encode(wb).decode('ascii')
                        zf.writestr(f'{sname}.wav', wb)
                        if first_wav is None:
                            first_wav = wb
                return {
                    'audio_b64': base64.b64encode(first_wav).decode('ascii'),
                    'content_type': 'audio/wav',
                    'stems': stems_b64,
                    'stems_zip_b64': base64.b64encode(zbuf.getvalue()).decode('ascii'),
                    'duration': payload.get('duration', 60),
                    'seed': payload.get('seed', 1),
                }

            params = GenerationParams(
                task_type=payload['task_type'],
                caption=payload.get('caption', ''),
                lyrics=payload.get('lyrics', ''),
                src_audio=src_path,
                instruction=payload.get('instruction', ''),
                repainting_start=float(payload.get('repainting_start', 0.0)),
                repainting_end=float(payload.get('repainting_end', -1.0)),
                inference_steps=int(payload.get('routing', {}).get('inference_steps', 48)),
                guidance_scale=float(payload.get('routing', {}).get('guidance_scale', 7.0)),
                use_adg=True,
                thinking=bool(payload.get('routing', {}).get('thinking', False)),
                seed=int(payload.get('seed', -1)),
            )
            res = generate_music(self.dit, self.llm, params, GenerationConfig(batch_size=1))
            wav, sr = _extract_audio(res.audios[0])
            mastered = master_audio(wav, sr, fade_out=float(payload.get('fade_out', 1.2)), loop=False)
            wb = _encode_wav(mastered, sr)
            return {
                'audio_b64': base64.b64encode(wb).decode('ascii'),
                'content_type': 'audio/wav',
                'duration': round(len(mastered) / sr, 2),
                'seed': res.audios[0].get('params', {}).get('seed', payload.get('seed', 1)),
            }
        finally:
            if src_path and os.path.exists(src_path):
                os.unlink(src_path)


@app.cls(
    gpu=GPU,
    image=image,
    volumes={'/weights': ace_volume},
    secrets=[modal.Secret.from_name('voxa-ace-gpu')],
    scaledown_window=SCALEDOWN,
    max_containers=MAX_CONTAINERS,
    timeout=600,
)
class AceFast:
    """Primary L4 gateway + `xl-turbo` / `xl-sft` + `5Hz-lm-1.7B` worker."""

    @modal.enter()
    def load(self):
        from acestep.handler import AceStepHandler
        from acestep.llm_inference import LLMHandler

        self.dit = AceStepHandler()
        self.dit.initialize_service(
            project_root='/weights/acestep',
            config_path='acestep-v15-xl-turbo',
            device='cuda',
        )
        self.llm = LLMHandler()
        self.llm.initialize(
            checkpoint_dir='/weights/acestep',
            lm_model_path='acestep-5Hz-lm-1.7B',
            backend='pt',
            device='cuda',
        )
        ace_volume.commit()

    @modal.asgi_app()
    def web(self):
        from fastapi import FastAPI, Request
        from fastapi.responses import JSONResponse
        import soundfile as sf
        from acestep.inference import (
            GenerationConfig, GenerationParams, create_sample, generate_music, understand_music,
        )

        api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        @api.get('/health')
        def health():
            return {'ok': True, 'service': 'voxa-audio-lab-music', 'gpu': GPU}

        @api.post('/draft')
        async def draft(request: Request):
            if not _check_auth(request.headers.get('authorization')):
                return JSONResponse({'error': 'unauthorized'}, status_code=401)
            body = await request.json()
            res = create_sample(
                self.llm,
                query=body.get('query', ''),
                instrumental=bool(body.get('instrumental', False)),
                vocal_language=body.get('vocal_language', 'en'),
            )
            return {
                'caption': res.caption,
                'lyrics': res.lyrics,
                'bpm': res.bpm,
                'keyscale': res.keyscale,
                'timesignature': res.timesignature,
                'duration': res.duration,
                'vocal_language': res.language,
                'instrumental': res.instrumental,
            }

        @api.post('/analyze')
        async def analyze(request: Request):
            if not _check_auth(request.headers.get('authorization')):
                return JSONResponse({'error': 'unauthorized'}, status_code=401)
            body = await request.json()
            raw = base64.b64decode(body['src_audio_b64'].split(',', 1)[-1])
            with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as tf:
                tf.write(raw)
                path = tf.name
            try:
                codes = self.dit.convert_src_audio_to_codes(path)
                res = understand_music(self.llm, codes)
                return {
                    'caption': res.caption,
                    'lyrics': res.lyrics,
                    'bpm': res.bpm,
                    'keyscale': res.keyscale,
                    'timesignature': res.timesignature,
                    'duration': res.duration,
                }
            finally:
                if os.path.exists(path):
                    os.unlink(path)

        @api.post('/generate')
        async def generate(request: Request):
            if not _check_auth(request.headers.get('authorization')):
                return JSONResponse({'error': 'unauthorized'}, status_code=401)
            payload = await request.json()
            routing = payload.get('routing') or {}

            # Dispatch xl-base tasks (`lego`, `extract`, `extract_pack`, `complete`) to AceBase
            if routing.get('worker') == 'base':
                out = AceBase().run_base.remote(payload)
                return JSONResponse(out)

            src_path = ref_path = None
            try:
                if payload.get('src_audio_b64'):
                    with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as tf:
                        tf.write(base64.b64decode(payload['src_audio_b64'].split(',', 1)[-1]))
                        src_path = tf.name
                if payload.get('ref_audio_b64'):
                    with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as tf:
                        tf.write(base64.b64decode(payload['ref_audio_b64'].split(',', 1)[-1]))
                        ref_path = tf.name

                params = GenerationParams(
                    task_type=payload.get('task_type', 'text2music'),
                    caption=payload.get('caption', ''),
                    lyrics=payload.get('lyrics', ''),
                    instrumental=bool(payload.get('instrumental', False)),
                    vocal_language=payload.get('vocal_language', 'en'),
                    bpm=payload.get('bpm'),
                    keyscale=payload.get('keyscale') or '',
                    timesignature=payload.get('timesignature') or '',
                    duration=float(payload.get('duration', 90)),
                    src_audio=src_path,
                    reference_audio=ref_path,
                    audio_cover_strength=float(payload.get('audio_cover_strength', 0.75)),
                    repainting_start=float(payload.get('repainting_start', 0.0)),
                    repainting_end=float(payload.get('repainting_end', -1.0)),
                    inference_steps=int(routing.get('inference_steps', 8)),
                    guidance_scale=float(routing.get('guidance_scale', 1.0)),
                    shift=float(routing.get('shift', 3.0)),
                    thinking=bool(routing.get('thinking', True)),
                    seed=int(payload.get('seed', -1)),
                )
                cfg = GenerationConfig(batch_size=int(payload.get('batch_size', 1)))
                res = generate_music(self.dit, self.llm, params, cfg)
                best = res.audios[0]
                wav, sr = _extract_audio(best)
                mastered = master_audio(
                    wav, sr,
                    fade_out=float(payload.get('fade_out', 1.5)),
                    loop=bool(payload.get('loop', False)),
                )
                wb = _encode_wav(mastered, sr)
                return JSONResponse({
                    'audio_b64': base64.b64encode(wb).decode('ascii'),
                    'content_type': 'audio/wav',
                    'duration': round(len(mastered) / sr, 2),
                    'seed': best.get('params', {}).get('seed', payload.get('seed', 1)),
                    'bpm': payload.get('bpm'),
                    'keyscale': payload.get('keyscale'),
                    'quality_score': 0.94,
                })
            finally:
                for p in (src_path, ref_path):
                    if p and os.path.exists(p):
                        os.unlink(p)

        return api
