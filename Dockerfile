# Voxa — server-side Kokoro TTS.

# Hojo TTS Light, repacked for the browser (scripts/build_hojo.py), in a stage of its own so
# the conversion tools stay out of the final image.
FROM python:3.11-slim AS hojo
RUN pip install --no-cache-dir numpy==2.3.5 onnx==1.23.2 onnxruntime==1.21.1
COPY scripts/build_hojo.py /tmp/build_hojo.py
RUN python /tmp/build_hojo.py /out

# Supertonic 3 (31 languages): weights stored as int8 (scripts/build_supertonic.py), ~111 MB.
FROM python:3.11-slim AS supertonic
RUN pip install --no-cache-dir numpy==2.3.5 onnx==1.23.2
COPY scripts/build_supertonic.py /tmp/build_supertonic.py
RUN python /tmp/build_supertonic.py /out

# Kale TTS nano (ten English voices), as released, pinned and checked, ~25 MB.
FROM python:3.11-slim AS kale
COPY scripts/build_kale.py /tmp/build_kale.py
RUN python /tmp/build_kale.py /out

# SmollerTTS (one English voice) with its own browser runtime, as released, ~30 MB.
FROM python:3.11-slim AS smoller
COPY scripts/build_smoller.py /tmp/build_smoller.py
RUN python /tmp/build_smoller.py /out

# tiny-voca (and the Python phonemizer it runs on under Pyodide), pinned and checked.
FROM python:3.11-slim AS tinyvoca
COPY scripts/build_tiny_voca.py /tmp/build_tiny_voca.py
COPY vendor/dizione /app/vendor/dizione
RUN mkdir -p /app/scripts && cp /tmp/build_tiny_voca.py /app/scripts/ && python /app/scripts/build_tiny_voca.py /out

# tiny-voca-english (eight voices, its own phonemizer code), pinned and checked; it runs on tiny-voca's Pyodide.
FROM python:3.11-slim AS tinyvocaen
COPY scripts/build_tiny_voca_english.py /tmp/build_tiny_voca_english.py
RUN python /tmp/build_tiny_voca_english.py /out

# Transcribe: Odesa-1 Mini converted for the browser (~1.66 GB, built by scripts/build_odesa.py on
# GitHub Actions), downloaded from its release and checked by SHA-256.
FROM python:3.11-slim AS odesa
COPY scripts/fetch_odesa.py /tmp/fetch_odesa.py
RUN python /tmp/fetch_odesa.py /out

# The model, all 54 voices and every language's G2P data are baked into the image, so
# the running server never fetches from Hugging Face (which rate-limits anonymous pulls).
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/model \
    PORT=8080

# espeak-ng is required by Kokoro's G2P (text -> phonemes) for every language.
# libsndfile1 is needed by soundfile to write WAV.
RUN apt-get update && apt-get install -y --no-install-recommends \
        espeak-ng libsndfile1 curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# CPU-only torch: far smaller than the CUDA build, and this runs on a CPU machine.
# Chinese needs misaki[zh]. Japanese needs pyopenjtalk (source-only, so a compiler is
# installed and removed in the same layer) plus fugashi with the small unidic-lite
# dictionary. misaki[ja] is avoided on purpose: it pulls `unidic`, whose 770 MB dictionary
# is a separate download, and fugashi prefers it over unidic-lite and then fails to start.
RUN apt-get update && apt-get install -y --no-install-recommends build-essential cmake \
    && pip install --index-url https://download.pytorch.org/whl/cpu torch \
    && pip install "kokoro>=0.9.4" soundfile numpy "misaki[zh]>=0.9.4" cryptography onnxruntime==1.21.1 lameenc==1.9.0 \
        fugashi jaconv mojimoji pyopenjtalk unidic-lite \
    && apt-get purge -y build-essential cmake && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/*

# Pre-download the weights and every voice, then build each language's pipeline once so
# anything a G2P fetches on first use (e.g. spaCy's English model) lands in the image.
RUN python -c "\
from huggingface_hub import snapshot_download; \
snapshot_download('hexgrad/Kokoro-82M', allow_patterns=['config.json', 'kokoro-v1_0.pth', 'voices/*']); \
from kokoro import KModel, KPipeline; \
m = KModel(repo_id='hexgrad/Kokoro-82M').eval(); \
[list(KPipeline(lang_code=l, repo_id='hexgrad/Kokoro-82M', model=m)('ok', voice=v)) \
 for l, v in [('a','af_heart'),('b','bf_emma'),('e','ef_dora'),('f','ff_siwis'),('h','hf_alpha'), \
              ('i','if_sara'),('j','jf_alpha'),('p','pf_dora'),('z','zf_xiaobei')]]"

# Browser packages (Phonon and onnxruntime-web for Voxa Lite, pdf.js for audiobooks), version- and hash-pinned,
# served by the app itself.
COPY scripts/fetch_vendor.py /tmp/fetch_vendor.py
RUN python /tmp/fetch_vendor.py /app/static && rm /tmp/fetch_vendor.py
# The on-device Hojo voices' model files (~126 MB), served from static/ like the packages.
COPY --from=hojo /out /app/static
# tiny-voca's files (~50 MB), likewise.
COPY --from=tinyvoca /out /app/static
# tiny-voca-english's files (~24 MB), likewise.
COPY --from=tinyvocaen /out /app/static
# Transcribe's speech-to-text model (~1.66 GB), likewise.
COPY --from=odesa /out /app/static
# Supertonic 3 and Kale TTS nano, likewise; Pocket TTS's WebAssembly runtime from vendor/
# (its weights and voices load from Hugging Face in the browser).
COPY --from=supertonic /out /app/static
COPY --from=kale /out /app/static
COPY --from=smoller /out /app/static
COPY vendor/pocket-tts-wasm /app/static/pocket-tts-wasm-4ac4680
COPY vendor/zonos3-web /app/static/zonos3-web-a50e141
COPY vendor/zonos-studio /app/static/zonos-studio-a50e141

# Everything is local now; fail fast rather than reach the network at runtime.
ENV HF_HUB_OFFLINE=1

COPY server.py billing.py podcast.py agentapi.py analytics.py episodes.py voices.json /app/
COPY web /app/web

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=10s --start-period=180s \
    CMD curl -fsS http://127.0.0.1:8080/health || exit 1

CMD ["python", "server.py"]
