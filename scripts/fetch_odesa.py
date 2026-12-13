"""Download Transcribe's speech-to-text model files and unpack them into static/.

    python scripts/fetch_odesa.py [static-dir]      # default: ./static

The files are Voxa's conversion of Odesa-1 Mini (SperoAI/odesa-1-mini, Apache-2.0), made by
scripts/build_odesa.py on GitHub Actions (.github/workflows/odesa.yml) and published as one tar file
on the release named after the folder. The tar file is pinned by SHA-256; a file that does not match
is refused.
"""
import hashlib
import os
import sys
import tarfile
import urllib.request

NAME = 'odesa-1-mini-ccc89bf'
URL = f'https://github.com/sambawy01/Voxa/releases/download/{NAME}/{NAME}.tar'
SHA256 = '6a3a477f63fb1a2ac072649de21575fc3dece324a653b859b78a9848602805af'
FILES = {'audio.onnx', 'lm.onnx', 'lm-weights.bin', 'embed-q4.bin', 'embed-scale.bin', 'odesa.json', 'vocab.json'}


def main():
    root = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), '..', 'static'))
    os.makedirs(root, exist_ok=True)
    tmp = os.path.join(root, NAME + '.tar.part')
    h = hashlib.sha256()
    with urllib.request.urlopen(URL, timeout=600) as r, open(tmp, 'wb') as f:
        for block in iter(lambda: r.read(1 << 24), b''):
            h.update(block)
            f.write(block)
    if h.hexdigest() != SHA256:
        os.remove(tmp)
        sys.exit(f'{NAME}.tar: checksum mismatch, refusing to install')
    with tarfile.open(tmp) as tar:
        names = {m.name for m in tar.getmembers() if m.isfile()}
        if names != {f'{NAME}/{n}' for n in FILES}:
            sys.exit(f'{NAME}.tar: unexpected contents {sorted(names)}')
        tar.extractall(root, filter='data')
    os.remove(tmp)
    print(f'{NAME}: {sum(os.path.getsize(os.path.join(root, NAME, n)) for n in FILES) / 1e9:.2f} GB in {root}')


if __name__ == '__main__':
    main()
