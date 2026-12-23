"""Local Pokka engine. Only install() can access the network."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

MANIFEST = json.loads(Path(__file__).with_name("models.json").read_text())
ROOT = Path.home() / ".voxa" / "pokka" / MANIFEST["revision"]
MODELS = {"pokka": "pokka-q8", "mini": "pokka-mini-q8"}
LANG = {"en-US": "en", "ar-EG": "ar", "ar-MSA": "ar"}
FRAMES = 5 * 24000


class VoiceError(ValueError):
    pass


def entries(model):
    prefix = MODELS[model] + "/"
    return [(key, *meta) for key, meta in MANIFEST["files"].items() if key.startswith(prefix)]


def ready(model):
    try:
        return all((ROOT / name).stat().st_size == size for name, size, _ in entries(model))
    except OSError:
        return False


def verified(path, size, checksum):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as f:
        if len(checksum) == 64:
            return hashlib.file_digest(f, "sha256").hexdigest() == checksum
        return hashlib.sha1(f"blob {size}\0".encode() + f.read()).hexdigest() == checksum


def install(model):
    from urllib.request import urlopen
    import ssl
    import certifi
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=certifi.where())
    def fetch(entry):
        name, size, checksum = entry
        path = ROOT / name
        if verified(path, size, checksum):
            return
        path.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
        url = f"https://huggingface.co/bgub/pokka/resolve/{MANIFEST['revision']}/{name}"
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            part = Path(tmp) / "part"
            with urlopen(url, timeout=90, context=context) as response, part.open("wb") as stream:
                while data := response.read(1024 * 1024):
                    stream.write(data)
                    if stream.tell() > size:
                        raise VoiceError("Unexpected model size.")
            if not verified(part, size, checksum):
                raise VoiceError("Download failed verification. Retry installation.")
            part.replace(path)
    try:
        with ThreadPoolExecutor(5) as pool:
            list(pool.map(fetch, entries(model)))
    except OSError:
        raise VoiceError("Model download failed. Check storage and network, then retry.") from None


@lru_cache(maxsize=1)
def load(model):
    os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    from pokka import PokkaTTS
    return PokkaTTS.from_pretrained(str(ROOT), variant=model, backend="cpu")


def request(body):
    if not isinstance(body, dict):
        raise VoiceError("Invalid request.")
    model = body.get("model")
    action = body.get("action")
    if model not in MODELS:
        raise VoiceError("Choose Pokka or Pokka Mini.")
    if action in ("status", "install"):
        if set(body) != {"action", "model"}:
            raise VoiceError("Setup cannot receive speech data.")
        if action == "install":
            install(model)
        return {"ready": ready(model)}
    text, variety = body.get("text"), body.get("variety")
    if action != "render" or variety not in LANG or not isinstance(text, str) or not 1 <= len(text.strip()) <= 500:
        raise VoiceError("Choose a language and enter 1–500 characters.")
    ref = body.get("pcm")
    voice = None
    if ref is not None:
        if body.get("consent") is not True or not isinstance(ref, str) or len(ref) != FRAMES * 2 * 4 // 3:
            raise VoiceError("Cloning requires permission and five seconds of audio.")
        import numpy as np
        try:
            samples = np.frombuffer(base64.b64decode(ref, validate=True), dtype="<i2").astype("float32") / 32768
        except ValueError:
            raise VoiceError("Invalid audio.") from None
        if samples.size != FRAMES or samples.std() < 0.001:
            raise VoiceError("Choose a clear, audible recording.")
    if not ready(model):
        raise VoiceError("Install this model first.")
    import numpy as np
    import soundfile as sf
    engine = load(model)
    if ref is not None:
        voice = engine.encode_voice(samples, max_seconds=5.0)
    wav, info = engine.generate(text.strip(), lang=LANG[variety], variety=variety, voice=voice)
    if any(c.get("hit_cap") for c in info["chunks"]):
        raise VoiceError("Speech was cut short. Try a shorter sentence.")
    if not len(wav) or not np.isfinite(wav).all() or np.max(abs(wav)) < 0.0001:
        raise VoiceError("No usable speech returned.")
    out = io.BytesIO()
    sf.write(out, wav / max(1, float(np.max(abs(wav)))), 24000, format="WAV", subtype="PCM_16")
    return {"wav": base64.b64encode(out.getvalue()).decode()}
