#!/usr/bin/env python3
"""Build web/moss-voices.json: MOSS-TTS-Nano's prompt templates and the voices' audio codes.

MOSS-TTS-Nano (OpenMOSS, Apache-2.0) is a voice-cloning model: a voice is a short reference clip
turned into the model's audio codes. The clips here are CC0 recordings from kyutai/tts-voices
(the voice-zero folder and the voice donations), fetched at a pinned revision and checked against
SHA-256, trimmed to 10 s, and encoded with the model's own codec encoder. The model's built-in
sample voices are NOT used. The encoded codes are small (about 6 KB per voice) and are served by
the app; the 716 MB of model weights load from Hugging Face in the browser.

Needs: pip install onnxruntime numpy scipy soundfile. Run from the repository root:
    python scripts/build_moss.py [--work DIR]
The encoder files (about 45 MB) are downloaded into DIR (default: a temporary folder).
"""
import argparse, hashlib, json, math, os, sys, tempfile, urllib.request

import numpy as np

TTS_REPO, TTS_REV = 'OpenMOSS-Team/MOSS-TTS-Nano-100M-ONNX', '1a901c370ea95b087bb36ed0b6e227c51c9801ef'
CODEC_REPO, CODEC_REV = 'OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano-ONNX', 'ceff0d0749bfb3fa2d61149794ec6feef0d1e1ae'
VOICES_REPO, VOICES_REV = 'kyutai/tts-voices', '323332d33f997de8394f24a193e1a76df720e01a'
ENCODER = {  # file: sha256
    'moss_audio_tokenizer_encode.onnx': 'eadea4a645abdcf98714c7aead122ee2ce7da6e080f9f80b977cd1ca8e19473a',
    'moss_audio_tokenizer_encode.data': 'aa751265b2bab2887eac224484546b194875aa7494b607115439b3dc6b228a2c',
}
# source id: (path in kyutai/tts-voices, sha256 of the file)
VOICES = {
    'voice-zero/caro_davy': '40c692c005a0268a7a5b6ebae348077d3dca6a86eb6b12bd36e343bbcd71b5f6',
    'voice-zero/bill_boerst': 'be4815e4fb760ba1b78117545a260cce4a4c124c7657bc5c6127a0fef8ba661f',
    'voice-zero/peter_yearsley': 'fbb3920fda7ae26a5a8b317ffcae1d55c0bd5d89d075205f5a52b1e924b83f51',
    'voice-zero/stuart_bell': '00c7baeb2fb7a8c1c6198e045b5e853a7ccc04002a51a09b4be3dd7c96994f73',
    'voice-donations/3973': '13e481b8382fea920fb3757f3b972b95205f3c9664e3425f4cbac9a0c03396ad',
    'voice-donations/4b70': 'd3d3d29e90eadae84ab3641a46aff7323617a4990d3a7abfe398e8b0fc802119',
    'voice-donations/9a66': 'f9d4ff518d30739504705cd7fba610972811a427e8ad5bf9068318647d887205',
    'voice-donations/Blake': 'e36629db536078cd75cfd619d095515de6659961738b2e34e8b70234b13a2dfb',
    'voice-donations/Eshan': 'affce0157b40ae6d7ded56948b00299bb0aac6fab6924338644c20ee3518165e',
    'voice-donations/29da': '189b3f7f7e1118825713a38c1cb17730a186d9b71dd41144c29d517355f24bbf',
    'voice-donations/6148': 'f47289bdfb281a086ee895e1fd8a92517c020b40fceb62933d027f55467676c8',
    'voice-donations/8935': '02ca178e3b18dac56f3b325583994a203e6f50c145a21539ca38a960b2cb1a4d',
}
MAX_SECONDS = 10
RATE = 48000


def fetch(url, path, sha=None):
    if not os.path.exists(path):
        with urllib.request.urlopen(url, timeout=120) as r, open(path, 'wb') as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
    if sha:
        h = hashlib.sha256()
        with open(path, 'rb') as f:
            while chunk := f.read(1 << 20):
                h.update(chunk)
        if h.hexdigest() != sha:
            raise SystemExit(f'{path}: SHA-256 mismatch ({h.hexdigest()})')
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', default=None)
    ap.add_argument('--out', default=os.path.join(os.path.dirname(__file__), '..', 'web', 'moss-voices.json'))
    args = ap.parse_args()
    import onnxruntime as ort, soundfile as sf
    from scipy.signal import resample_poly
    work = args.work or tempfile.mkdtemp(prefix='moss-build-')
    os.makedirs(work, exist_ok=True)
    root = f'https://huggingface.co/{CODEC_REPO}/resolve/{CODEC_REV}/'
    for name, sha in ENCODER.items():
        fetch(root + name, os.path.join(work, name), sha)
    manifest = json.load(open(fetch(f'https://huggingface.co/{TTS_REPO}/resolve/{TTS_REV}/browser_poc_manifest.json',
                                   os.path.join(work, 'manifest.json'))))
    pt, tc = manifest['prompt_templates'], manifest['tts_config']
    assert tc['n_vq'] == 16 and tc['audio_pad_token_id'] == 1024
    config = {'prefix': pt['user_prompt_prefix_token_ids'], 'afterReference': pt['user_prompt_after_reference_token_ids'],
              'assistantPrefix': pt['assistant_prompt_prefix_token_ids']}
    enc = ort.InferenceSession(os.path.join(work, 'moss_audio_tokenizer_encode.onnx'), providers=['CPUExecutionProvider'])
    voices = {}
    for src, sha in VOICES.items():
        path = fetch(f'https://huggingface.co/{VOICES_REPO}/resolve/{VOICES_REV}/{src}.wav',
                     os.path.join(work, src.replace('/', '_') + '.wav'), sha)
        x, sr = sf.read(path, dtype='float32', always_2d=True)
        x = x.mean(1)[:int(MAX_SECONDS * sr)]
        g = math.gcd(RATE, sr)
        x = resample_poly(x, RATE // g, sr // g).astype('float32')
        wav = np.stack([x, x])[None]
        codes, lens = enc.run(None, {'waveform': wav, 'input_lengths': np.array([wav.shape[-1]], dtype=np.int32)})
        n = int(lens.reshape(-1)[0])
        voices[src.split('/')[-1]] = codes[0, :n].astype(int).tolist()
        print(src, n, 'frames')
    out = os.path.abspath(args.out)
    with open(out, 'w', encoding='utf-8') as f:
        json.dump({'config': config, 'voices': voices}, f, separators=(',', ':'))
    print('wrote', out, os.path.getsize(out), 'bytes')


if __name__ == '__main__':
    sys.exit(main())
