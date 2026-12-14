"""Build the browser files for tiny-voca-english, the 4.5M eight-voice English model (Apache-2.0), into a folder.

    python scripts/build_tiny_voca_english.py [static-dir]      # default: ./static

oddadmix's tiny-voca-english uses tiny-voca's architecture and phonemizer, trained from scratch on
eight new voices, with reading fixes for dates, ranges, acronyms and the like added to the phonemizer's
code. Everything is pinned by commit and SHA-256, and a file that does not match is refused. Voxa serves
the files itself, so a listener's browser never contacts a third party.

Result, in static/TINYVOCA_EN_DIR (the same name as server.TINYVOCA_EN_DIR):
    model.onnx, config.json     the voices
    phonemizer.zip              the lexicon and G2P data (the model's phonemizer/ folder)
    dizione.zip                 the phonemizer's code, as released with this model (its code/dizione/)
The Python runtime (Pyodide) is shared with tiny-voca: scripts/build_tiny_voca.py puts it in
static/TINYVOCA_DIR, and this voice's worker loads it from there.
"""
import hashlib
import io
import os
import sys
import urllib.request
import zipfile

REVISION = 'fdc1245c29917d7fc71192ebf7103370ca2a3195'
OUT_DIR = 'tiny-voca-english-fdc1245'
HF = f'https://huggingface.co/oddadmix/tiny-voca-english/resolve/{REVISION}/'
MODEL_FILES = {
    'onnx/model.onnx': '2c84805b5982956c35f26095d3649449bbff40f4c6a018bc1e02354c716a7adf',
    'config.json': '837d29be7ff835d0cbf58d403b78d3b72416f773c493fef8fe782db2be5f0108',
}
PHONEMIZER_FILES = {
    'LICENSE.cmudict': 'bd4ce8e44170a5f9f481310ca85c51de3c4f851a65e679b40e603b143bd3542a',
    'LICENSE.homograph-data': 'cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30',
    'align.json': '864763dbd558a864950266b2c30627f1cad203e75062ee842ee63c653e823b75',
    'g2p.json': 'c518fd839ea0109c0b2b4f778c17506bf0d7653557b8b8c97a4c8dd9883d4432',
    'g2p.npz': 'eb3fd519ff00e72d850928d2fccb968adc36134bca2f3bda09de7e794c2ed01b',
    'homographs.json': '9c3a96fcdf79fa27d1b3686dc6a507c37e4f754966928608ee9ddb617ba39192',
    'lexicon.json': '4d67c1f94b86405a5b8766fb13b8cd92a1371204767dd709582a337e8e0ab334',
    'lexicon.tsv': '3fc930345c6b3cabc533981c4b212fa309eec83913fcdbd42919338270d64b06',
    'sources.json': 'f4c54924d30a5bc0bc1e3d7b058adb924484b3fab8541bc8d8bcecfb028fdbad',
}
DIZIONE_FILES = {   # code/dizione/<name>, which ships inside the zip as dizione/<name>
    'LICENSE': 'cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30',
    '__init__.py': '24217fbe139a40de36a7cbb73dafb771559c87194c9ce9098e8e65b9d7f4a4f3',
    'align.py': '9c14ba39de859f8008df6138dbd8cbed50f254043ddadfd4ebfef1dd3ca9b794',
    'convert.py': 'a88320f514615ec5e790983ddd800f9de6849af096fa36d0b4c962122d986405',
    'engine.py': '2d85a4a9d6295c085caf3676a791e470b613abcf4ddaf284d6afce84288a1c1a',
    'g2p.py': '7eae21ddbb9722f45e68f514eeaf6720cec9b7b230b9215b2dd05b84a80ea79a',
    'homographs.py': '3d194cedfaab6351e7f70690b22fe46ca30d29edac56ce0c07b0b19cf6eee2b9',
    'morphology.py': '4f529bc6f6e42f5ada13ff4abb9219559d0d405e999ed0814df117e08e679ced',
    'normalize.py': '1bc131f6de7afcdc713d162f9a5f186caf3f2a36b3d89a1887913530b8a09bf9',
    'sentence.py': 'e2f973a67d7d681d6fc88a28d3337687b095da297dbfa2fcd7f0f1c2e131876b',
    'symbols.py': 'e66f42fc7f14f7971151abd28b1c1c4c080e2697552a934ee445afd91e8ee879',
    'tables.py': '3ea77dd4ce7eb1c11af4ea59befff912c64ab0810c44048acd2f7ac4638ec567',
    'data/abbreviations.txt': '89064821a56c06aa38756642b9774b561edc53399b433f2b2dbc07156c6df2f7',
    'data/chat.txt': '6b8e80ffca0c15917aff103d5805a0a62b43d7e3fbce5a7c9a4ca0b707eec1ce',
    'data/endings.txt': 'ce4ab4798e96b6adec09d3bd5d1d0413976460cb8d02092377d67bd18f34d9c3',
    'data/exceptions.txt': '978f6687c0c919b59ef391f29d64d2f82ef43d37150ef4b5a88a6c9394c1fcbd',
    'data/function_words.txt': 'd74956771ca5dcd8247b2eb9c2ceadcf525ad3e6df621361071a3e1ee6f9e148',
    'data/homograph_fixes.txt': 'fcaa38ab846ed3f9122c90a027b770e59f37d46581295acb2a797f33e7e5e504',
    'data/homograph_rules.txt': '7971282ac2f3ed80934881f4c9f9a2348b2f1e7634df6947cb5f1847a87782ec',
    'data/letters.txt': '1cb533378c70c437b952b3938df48f5e94e18187bf612f4881b339ccf5b06882',
    'data/phrases.txt': '9cd5e6b2ed62cfe838738aae88287a163055ae09493a56568ccdd9daab9183bd',
    'data/units.txt': 'b1ebe3d00c9da9579e9d6dcef6cd6a843505c82f1553fa7ec111a740b7a06e5a',
}
HERE = os.path.dirname(os.path.abspath(__file__))


def download(url):
    with urllib.request.urlopen(url, timeout=300) as r:
        return r.read()


def checked(data, sha256, what):
    if hashlib.sha256(data).hexdigest() != sha256:
        sys.exit(f'{what}: checksum mismatch, refusing to install')
    return data


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data)


def pack(files):
    """A zip (deflated, so it travels smaller) of {name: bytes}; fixed timestamps keep it reproducible."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name in sorted(files):
            z.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), files[name], zipfile.ZIP_DEFLATED, 9)
    return buf.getvalue()


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, '..', 'static')
    dest = os.path.join(os.path.abspath(root), OUT_DIR)
    for name, sha in MODEL_FILES.items():
        write(os.path.join(dest, os.path.basename(name)), checked(download(HF + name), sha, name))
    data = {name: checked(download(HF + 'phonemizer/' + name), sha, name) for name, sha in PHONEMIZER_FILES.items()}
    write(os.path.join(dest, 'phonemizer.zip'), pack(data))
    code = {f'dizione/{name}': checked(download(HF + 'code/dizione/' + name), sha, name) for name, sha in DIZIONE_FILES.items()}
    write(os.path.join(dest, 'dizione.zip'), pack(code))
    total = sum(os.path.getsize(os.path.join(f, n)) for f, _, ns in os.walk(dest) for n in ns)
    print(f'tiny-voca-english: {total / 1e6:.0f} MB in {dest}')


if __name__ == '__main__':
    main()
