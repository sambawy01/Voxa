"""Voxa — server-side text to speech on Kokoro-82M.

Why a server: the browser build of Kokoro is English-only (its bundled phonemizer
ships just ["en"]) and stalls on phones. The Python runtime handles every language
the model was trained for.

Memory is the design constraint. Measured on this project:
    import torch                ~230-404 MB
    one KPipeline               ~1,257 MB   (the 82M model + voice cache + G2P)
    a SECOND KPipeline          +651 MB     <-- this OOM-killed a 2 GB machine
    a second pipeline sharing
      the first one's KModel    +0 MB       <-- so we do exactly that
    speed=0.01, two words       peak 4.6 GB <-- OOM-killed the 4 GB machine

So: load the weights ONCE, hand the same KModel to a per-language KPipeline, keep
speed inside a sane range, and run exactly ONE generation at a time.

Generation runs as a background job. A long script on a shared CPU can take minutes,
which is longer than a phone browser or the edge proxy will hold a silent connection
open — the request dropped and Safari reported "Load failed". The page now submits a
job, polls its progress, then fetches the finished audio.
"""
import base64
import binascii
import collections
import datetime
import hashlib
import hmac
import html
import http.cookies
import io
import itertools
import json
import logging
import math
import os
import queue
import re
import shutil
import sqlite3
import threading
import sys
import time
import urllib.request
import uuid

import agentapi
import analytics
import billing
import credits_store
import dpr100_audit
import dpr100_store
import episodes
import music
import podcast
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger('voxa')

PORT = int(os.environ.get('PORT', '8080'))
# Where Kokoro runs: 'cpu' here; the GPU service (gpu/service.py) sets 'cuda'.
DEVICE = os.environ.get('VOXA_DEVICE', 'cpu')
# Paid users' jobs go to the GPU service when it is configured (see docs/GPU.md). Calls are
# remote, so several run at once on their own workers and never wait behind CPU jobs.
GPU_URL = os.environ.get('VOXA_GPU_URL', '').rstrip('/')
GPU_TOKEN = os.environ.get('VOXA_GPU_TOKEN', '')
GPU_WORKERS = int(os.environ.get('VOXA_GPU_WORKERS', '4'))
GPU_TIMEOUT = 600
MAX_TEXT = 4000
MAX_BODY = 64 * 1024
# Audio length scales with 1/speed, and so does the model's working memory for a chunk.
SPEED_MIN, SPEED_MAX = 0.5, 2.0
# Bound the cache by bytes, not entries: one 4,000-character script is ~15 MB of WAV.
MAX_CACHE_BYTES = int(os.environ.get('VOXA_CACHE_MB', '256')) * 1024 * 1024
# Jobs waiting or running before new ones are refused with 503.
MAX_PENDING = 16
JOB_TTL = 30 * 60
# How long the synchronous /api/tts endpoint waits for its job.
SYNC_TIMEOUT = 300
# Two plans, both with an account: Voxa Lite (free) and Voxa Studio (paid). On-device voices
# are unlimited on both; these are the daily Studio-voice characters (0 would mean no limit).
# Cached replays are free; only new generation counts. Once sign-in is configured, visitors
# who are not signed in can only hear voice previews; until then they get Lite's allowance.
TIERS = {'free': 'Voxa Lite', 'paid': 'Voxa Studio'}
FREE_DAILY_CHARS = int(os.environ.get('VOXA_FREE_DAILY_CHARS', '1500'))
# Owner switch (2026-11-21): the site offers only the on-device voices, which run in the
# visitor's browser. Studio (server) voices, the Reader and the paid plan are hidden, and the
# server refuses to generate with them or write podcast scripts. Audiobooks and podcasts stay,
# with on-device voices; a podcast's script is pasted in (written by any AI chat).
# Set ON_DEVICE_ONLY=0 (fly.toml) to bring everything back.
ON_DEVICE_ONLY = os.environ.get('ON_DEVICE_ONLY', '0') == '1'
# Pages that need Studio voices or the paid plan; with ON_DEVICE_ONLY they redirect home.
SERVER_VOICE_PAGES = {'/listen', '/pricing', '/checkout'}
PAID_DAILY_CHARS = int(os.environ.get('VOXA_PAID_DAILY_CHARS', '10000'))
# Podcast scripts per tier per day (each is a paid DeepSeek call, so here 0 means none), and
# the longest episode each tier may ask for.
PODCAST_DAILY = {'guest': int(os.environ.get('VOXA_PODCAST_DAILY_GUEST', '0')),
                 'free': int(os.environ.get('VOXA_PODCAST_DAILY_FREE', '1')),
                 'paid': int(os.environ.get('VOXA_PODCAST_DAILY_PAID', '20'))}
PODCAST_MAX_MINUTES = {'free': int(os.environ.get('VOXA_PODCAST_MINUTES_FREE', '5')),
                       'paid': int(os.environ.get('VOXA_PODCAST_MINUTES_PAID', '20'))}
# Document text for a podcast script is far bigger than a speech request.
MAX_PODCAST_BODY = 1024 * 1024
# Sign-in (Supabase). SUPABASE_URL and the public anon key turn accounts on; the page uses
# them to sign people in. Tokens signed with the project's asymmetric keys are checked
# against its published JWKS; SUPABASE_JWT_SECRET covers projects on the older shared secret.
SUPABASE_URL = os.environ.get('SUPABASE_URL', '').rstrip('/')
SUPABASE_ANON_KEY = os.environ.get('SUPABASE_ANON_KEY', '')
SUPABASE_JWT_SECRET = os.environ.get('SUPABASE_JWT_SECRET', '')
# Backstop per IP address, so clearing cookies cannot buy unlimited use. Generous because
# phones on one mobile carrier often share a single address.
IP_DAILY_FACTOR = 5
# Where usage counts are stored. Mount a Fly volume at /data to keep them across restarts.
DATA_DIR = os.environ.get('VOXA_DATA_DIR') or ('/data' if os.path.isdir('/data') else '.')
COOKIE = 'voxa_id'
# Who runs Voxa and how to reach them, shown on the terms, privacy and refund pages.
OPERATOR = os.environ.get('VOXA_OPERATOR', '[operator name]')
CONTACT_EMAIL = os.environ.get('VOXA_CONTACT_EMAIL', '[contact email]')
# The site's public address, for links Paddle sends people back to. Falls back to the request.
PUBLIC_URL = os.environ.get('VOXA_PUBLIC_URL', '').rstrip('/')
# Voxa Lite: the phonon-tts browser package, fetched by scripts/fetch_phonon.py into static/
# and served from here, since its worker must be same-origin. Pages that run it are served
# cross-origin isolated, which is what gives WebAssembly its threads.
HERE = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(HERE, 'static')
WEB_DIR = os.path.join(HERE, 'web')
PHONON_VERSION = '0.4.1'
# Hojo TTS Light, the other on-device engine: repacked for the browser by scripts/build_hojo.py
# into static/HOJO_DIR, and run with onnxruntime-web (fetched by scripts/fetch_vendor.py).
HOJO_DIR = 'hojo-40m-c3cf21c'
# tiny-voca, the third: 4.5M parameters, English, built by scripts/build_tiny_voca.py into
# static/TINYVOCA_DIR (with the Python phonemizer it needs, run under Pyodide).
TINYVOCA_DIR = 'tiny-voca-d94d2a0'
TINYVOCA_VOICES = ('F2', 'M2')
# tiny-voca-english (oddadmix, Apache-2.0): the same architecture trained from scratch on eight voices,
# built by scripts/build_tiny_voca_english.py into static/TINYVOCA_EN_DIR; it runs in tiny-voca's worker
# and shares its Pyodide.
TINYVOCA_EN_DIR = 'tiny-voca-english-fdc1245'
TINYVOCA_EN_VOICES = ('a000', 'am6', 'nf2', 'nm2', 'sf1', 'sm3', 'pf4', 'pm2')
ORT_VERSION = '1.23.2'
# Supertonic 3 (31 languages, raw text in) is the fourth: Supertone's float32 release with its
# weights stored as int8, built by scripts/build_supertonic.py into static/SUPERTONIC_DIR.
SUPERTONIC_DIR = 'supertonic-3-3cadd1e'
KALE_DIR = 'kale-nano-b6ce188'  # scripts/build_kale.py
POCKET_WASM_DIR = 'pocket-tts-wasm-4ac4680'  # vendor/pocket-tts-wasm, copied in by the Dockerfile
SMOLLER_DIR = 'smollertts-a4b7e51'  # scripts/build_smoller.py: SmollerTTS's own browser runtime
# ZONOS3 Mini's WebGPU engine (vendor/zonos3-web); its ~1 GB of weights load from Hugging Face.
ZONOS_WEB_DIR = 'zonos3-web-a50e141'
# Zyphra's Zonos Voice Studio (MIT), built with this base path (vendor/zonos-studio/SOURCE.txt); served at /studio inside a Voxa page.
ZONOS_STUDIO_DIR = 'zonos-studio-a50e141'
# Pocket TTS (Kyutai, CC-BY-4.0) in six languages runs on a Candle WebAssembly build of
# idle-intelligence/tts-web (vendor/pocket-tts-wasm); its weights and voices load from Hugging
# Face. Kale TTS nano (Apache-2.0) adds ten English voices, also from Hugging Face.
PDFJS_VERSION = '4.4.168'
LAMEJS_VERSION = '1.2.1'
STATIC_TYPES = {'.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8',
                '.wasm': 'application/wasm', '.bcmap': 'application/octet-stream',
                '.json': 'application/json', '.css': 'text/css; charset=utf-8',
                '.onnx': 'application/octet-stream', '.bin': 'application/octet-stream',
                '.zip': 'application/zip', '.whl': 'application/zip', '.lex': 'application/octet-stream',
                '.tsv': 'text/tab-separated-values; charset=utf-8', '.txt': 'text/plain; charset=utf-8',
                '.html': 'text/html; charset=utf-8', '.woff2': 'font/woff2', '.woff': 'font/woff', '.png': 'image/png',
                '.svg': 'image/svg+xml', '.webmanifest': 'application/manifest+json', '.patch': 'text/plain; charset=utf-8'}
ISOLATION = {'Cross-Origin-Opener-Policy': 'same-origin',
             'Cross-Origin-Embedder-Policy': 'require-corp'}
# Pages and scripts served from web/, all cross-origin isolated. {{NAME}} placeholders in them
# are filled from web_values().
# Served without cross-origin isolation: Paddle's checkout runs in a frame from Paddle's own
# site, which an isolated page would refuse to embed.
PLAIN_PAGES = {'/checkout', '/music', '/forge', '/benchmark', '/dpr100'}
WEB_PAGES = {'/forge-library.js': 'forge-library.js', '/suno.js': 'suno.js', '/': 'forge.html', '/speak': 'index.html', '/voxa.css': 'voxa.css', '/checkout': 'checkout.html', '/pricing': 'pricing.html', '/terms': 'terms.html',
             '/privacy': 'privacy.html', '/refunds': 'refunds.html', '/lite/benchmark': 'lite-benchmark.html', '/book': 'book.html', '/book.js': 'book.js',
             '/mp3-worker.js': 'mp3-worker.js', '/credits': 'credits.html',
             '/music': 'music.html', '/music.js': 'music.js', '/music-logic.js': 'music-logic.js', '/forge': 'forge.html',
             '/benchmark': 'benchmark.html', '/dpr100': 'benchmark.html', '/benchmark.js': 'benchmark.js',
             '/podcast': 'podcast.html', '/player': 'player.html', '/integrations': 'integrations.html', '/storage': 'storage.html', '/shows': 'shows.html', '/stats': 'stats.html', '/claude': 'integrations.html', '/podcast.js': 'podcast.js', '/preview.js': 'preview.js',
             '/listen': 'listen.html', '/listen.js': 'listen.js', '/manifest.webmanifest': 'manifest.webmanifest',
             '/lite.js': 'lite.js', '/arabic-numbers.js': 'arabic-numbers.js', '/zonos-controls.js': 'zonos-controls.js', '/zonos-studio-logic.js': 'zonos-studio-logic.js', '/zonos-live.js': 'zonos-live.js', '/zonos-voices.js': 'zonos-voices.js', '/zonos-studio-gate.js': 'zonos-studio-gate.js', '/studio': 'studio.html', '/zonos-panel.js': 'zonos-panel.js', '/hojo-text.js': 'hojo-text.js', '/hojo-worker.js': 'hojo-worker.js',
             '/tiny-voca-text.js': 'tiny-voca-text.js', '/tiny-voca-worker.js': 'tiny-voca-worker.js',
             '/supertonic-worker.js': 'supertonic-worker.js', '/pocket-worker.js': 'pocket-worker.js',
             '/kale-worker.js': 'kale-worker.js', '/kokoro-worker.js': 'kokoro-worker.js', '/nano-worker.js': 'nano-worker.js',
             '/moss-worker.js': 'moss-worker.js', '/moss-tokenizer.js': 'moss-tokenizer.js', '/moss-voices.json': 'moss-voices.json'}
# Binary files from web/: the app icons for home screens.
WEB_FILES = {'/apple-touch-icon.png': 'icons/apple-touch-icon.png', '/icons/icon-192.png': 'icons/icon-192.png',
             '/icons/icon-512.png': 'icons/icon-512.png'}


def web_values():
    """{{NAME}} placeholders for web/ pages. The shared head, top bar and footer come first, so
    placeholders inside them are filled too."""
    def version(name):
        p = os.path.join(WEB_DIR, name)
        if not os.path.exists(p):
            return '0'
        with open(p, 'rb') as f:
            return hashlib.sha256(f.read()).hexdigest()[:12]

    def partial(name):
        with open(os.path.join(WEB_DIR, 'partials', name), encoding='utf-8') as f:
            return f.read()
    nav = partial('nav.html')
    if ON_DEVICE_ONLY and not billing.stripe_enabled():
        nav = '\n'.join(line for line in nav.split('\n') if 'data-tab="pricing"' not in line)
    footer = partial('footer.html')
    if ON_DEVICE_ONLY:  # the Reader page redirects home; Pricing stays open if Stripe is enabled
        footer = footer.replace('<a href="/listen">Reader</a>', '')
        if not billing.stripe_enabled():
            footer = footer.replace('<a href="/pricing">Pricing</a>', '')
    return {'HEAD': partial('head.html'), 'NAV': nav, 'FOOTER': footer,
            'MODE': 'on-device' if ON_DEVICE_ONLY else 'full',
            'CSS_VERSION': version('voxa.css'), 'PHONON_VERSION': PHONON_VERSION, 'PDFJS_VERSION': PDFJS_VERSION,
            'LAMEJS_VERSION': LAMEJS_VERSION, 'BOOK_VERSION': version('book.js'),
            'PODCAST_VERSION': version('podcast.js'), 'PREVIEW_VERSION': version('preview.js'),
            'MUSIC_VERSION': version('music.js'), 'MUSIC_LOGIC_VERSION': version('music-logic.js'),
            'LISTEN_VERSION': version('listen.js'), 'LITE_VERSION': version('lite.js'),
            'HOJO_DIR': HOJO_DIR, 'TINYVOCA_DIR': TINYVOCA_DIR, 'TINYVOCA_EN_DIR': TINYVOCA_EN_DIR, 'ORT_VERSION': ORT_VERSION,
            'SUPERTONIC_DIR': SUPERTONIC_DIR, 'KALE_DIR': KALE_DIR, 'POCKET_WASM_DIR': POCKET_WASM_DIR, 'ZONOS_WEB_DIR': ZONOS_WEB_DIR, 'ZONOS_STUDIO_DIR': ZONOS_STUDIO_DIR,
            'FREE_DAILY': f'{FREE_DAILY_CHARS:,}', 'PAID_DAILY': f'{PAID_DAILY_CHARS:,}',
            'PODCAST_MINUTES_FREE': str(PODCAST_MAX_MINUTES['free']),
            'PODCAST_MINUTES_PAID': str(PODCAST_MAX_MINUTES['paid']),
            'OPERATOR': html.escape(OPERATOR), 'CONTACT_EMAIL': html.escape(CONTACT_EMAIL),
            'PRICE_LABEL': html.escape(billing.PRICE_LABEL or 'see the price at checkout')}

STUDIO_OFF = 'Studio voices are switched off for now. Choose an on-device voice.'


def shown_languages():
    """Languages the site offers: the Studio languages (unless ON_DEVICE_ONLY) and every
    language with on-device voices. English first, then the rest by name."""
    have = {lang for lang, vs in (LITE or {}).get('voices', {}).items() if vs}
    offered = [(k, v) for k, v in ALL_LANG_LABELS.items() if k in have or (k in LANG_LABELS and not ON_DEVICE_ONLY)]
    return dict(sorted(offered, key=lambda kv: (kv[0] not in ('a', 'b'), kv[1])))


LANG_LABELS = {
    'a': 'English (US)',
    'b': 'English (UK)',
    'e': 'Spanish',
    'f': 'French',
    'h': 'Hindi',
    'i': 'Italian',
    'j': 'Japanese',
    'p': 'Portuguese (BR)',
    'z': 'Chinese (Mandarin)',
}
# Languages only the on-device voices speak (Supertonic 3, Pocket TTS), by ISO 639-1 code.
LITE_LANG_LABELS = {
    'ar': 'Arabic', 'bg': 'Bulgarian', 'cs': 'Czech', 'da': 'Danish', 'de': 'German', 'el': 'Greek',
    'et': 'Estonian', 'fi': 'Finnish', 'hr': 'Croatian', 'hu': 'Hungarian', 'id': 'Indonesian',
    'ko': 'Korean', 'lt': 'Lithuanian', 'lv': 'Latvian', 'nl': 'Dutch', 'pl': 'Polish', 'ro': 'Romanian',
    'ru': 'Russian', 'sk': 'Slovak', 'sl': 'Slovenian', 'sv': 'Swedish', 'tr': 'Turkish', 'uk': 'Ukrainian',
    'vi': 'Vietnamese',
    # ZONOS3 Mini (desktop only) adds these
    'bn': 'Bengali', 'gu': 'Gujarati', 'he': 'Hebrew', 'ka': 'Georgian', 'kn': 'Kannada', 'ml': 'Malayalam',
    'mr': 'Marathi', 'ms': 'Malay', 'no': 'Norwegian', 'or': 'Odia', 'pa': 'Punjabi', 'ta': 'Tamil', 'te': 'Telugu',
    'th': 'Thai', 'tl': 'Filipino', 'ur': 'Urdu',
}
ALL_LANG_LABELS = {**LANG_LABELS, **LITE_LANG_LABELS}

# The voice catalogue: Voxa's own names for all 54 Kokoro v1.0 voices plus signature blends.
# Kept in voices.json so names can change without touching code. It is the source of truth
# because KPipeline.voices only reports the voices already WARM in this process — reporting
# from it gave users a single choice ("1 voices for English"), which was wrong.
CATALOGUE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'voices.json')
GRADE_LABELS = {'A': 'Best quality', 'B': 'Very good quality', 'C': 'Good quality',
                'D': 'Fair quality', 'F': 'Basic quality'}


def load_catalogue(path=CATALOGUE_PATH):
    """Read voices.json and check it. Returns the voice list, each language's default first."""
    with open(path, encoding='utf-8') as f:
        voices = json.load(f)['voices']
    seen = set()
    for v in voices:
        if v['id'] in seen:
            raise ValueError(f'duplicate voice id {v["id"]!r}')
        seen.add(v['id'])
        if v['lang'] not in LANG_LABELS:
            raise ValueError(f'voice {v["id"]!r} has unknown language {v["lang"]!r}')
        src = v['source']
        parts = [src] if isinstance(src, str) else list(src)
        if any(p[0] != v['lang'] for p in parts):
            raise ValueError(f'voice {v["id"]!r} mixes in another language')
        if not isinstance(src, str) and abs(sum(src.values()) - 1) > 1e-6:
            raise ValueError(f'blend weights of {v["id"]!r} must add up to 1')
        grade = (v.get('grade') or '')[:1]
        bits = [v['gender'].capitalize(), v['accent']]
        bits.append('Voxa signature blend' if v.get('signature') else GRADE_LABELS.get(grade))
        v['description'] = ' · '.join(b for b in bits if b)
    voices.sort(key=lambda v: not v.get('default'))
    return voices


HOJO_SOURCE = re.compile(r'hojo_(en|zh)_[fmu]_\d\d')


def load_lite(path=CATALOGUE_PATH, studio_ids=()):
    """The Voxa Lite section of voices.json: voices the browser runs itself. Named voices for
    Phonon (English), Hojo (English, Chinese) and tiny-voca (English), then the voice sets of
    the multilingual engines (`engines`): Supertonic 3, Pocket TTS and Kale TTS nano, each
    voice offered in every language its engine speaks."""
    with open(path, encoding='utf-8') as f:
        doc = json.load(f)
    lite = doc.get('lite')
    if not lite:
        return None
    base = f'https://huggingface.co/{lite["voices_repo"]}/resolve/{lite["revision"]}/'
    out = {lang: [] for lang in ALL_LANG_LABELS}

    def add(v, engine, desktop=None, **extra):
        """desktop: why the engine needs a computer (a large download, WebGPU); its voices stay
        on offer everywhere, marked so, rather than being hidden on phones."""
        if v['lang'] not in ALL_LANG_LABELS:
            raise ValueError(f'Lite voice {v["id"]!r} has unknown language {v["lang"]!r}')
        out[v['lang']].append({
            'id': v['id'], 'name': v['name'], 'gender': v['gender'], 'lang': v['lang'], 'engine': engine,
            'description': ' · '.join([v['gender'].capitalize(), *([v['accent']] if v.get('accent') else []),
                                       *([v['age']] if v.get('age') else []),
                                       f'Desktop only: {desktop}' if desktop else 'On this device']),
            **({'desktop': True} if desktop else {}), **extra})

    for v in lite['voices']:
        engine = v.get('engine', 'phonon')
        if engine == 'phonon':
            if v['lang'] not in ('a', 'b'):
                raise ValueError(f'Lite voice {v["id"]!r}: Phonon 31m speaks English only')
            if not re.fullmatch(r'voices/[A-Za-z0-9_-]+\.safetensors', v['file']):
                raise ValueError(f'Lite voice {v["id"]!r} has an unexpected file path')
            add(v, engine, url=base + v['file'])
        elif engine == 'hojo':
            m = HOJO_SOURCE.fullmatch(v.get('source', ''))
            if not m or (m.group(1) == 'zh') != (v['lang'] == 'z') or v['lang'] not in ('a', 'b', 'z'):
                raise ValueError(f'Lite voice {v["id"]!r}: Hojo speaks English (a, b) and Chinese (z) only')
            add(v, engine, source=v['source'])
        elif engine == 'tinyvoca':
            if v.get('source') not in TINYVOCA_VOICES or v['lang'] != 'a':
                raise ValueError(f'Lite voice {v["id"]!r}: tiny-voca has the English voices F2 and M2 only')
            add(v, engine, source=v['source'])
        elif engine == 'tinyvocaen':
            if v.get('source') not in TINYVOCA_EN_VOICES or v['lang'] != 'a':
                raise ValueError(f'Lite voice {v["id"]!r}: tiny-voca-english has its eight English voices only')
            add(v, engine, source=v['source'])
        else:
            raise ValueError(f'Lite voice {v["id"]!r}: unknown engine {engine!r}')

    engines = lite.get('engines', {})
    st = engines.get('supertonic')
    if st:
        for lang, code in st['languages'].items():
            for v in st['voices']:
                if not re.fullmatch(r'[FM][1-5]', v['source']):
                    raise ValueError(f'Supertonic voice {v["id"]!r}: unknown style {v["source"]!r}')
                add({**v, 'id': f'{v["id"]}-{lang}', 'lang': lang}, 'supertonic', source=v['source'], code=code)
    pk = engines.get('pocket')
    if pk:
        model = f'https://huggingface.co/{pk["model_repo"]}/resolve/{pk["model_revision"]}/languages/'
        voices = f'https://huggingface.co/{pk["voices_repo"]}/resolve/{pk["voices_revision"]}/languages/'
        for lang, code in pk['languages'].items():
            if not re.fullmatch(r'[a-z]+', code):
                raise ValueError(f'Pocket TTS language {code!r} is not a plain name')
            for v in pk['voices']:
                if not re.fullmatch(r'[a-z_]+', v['source']):
                    raise ValueError(f'Pocket TTS voice {v["id"]!r}: unexpected source {v["source"]!r}')
                add({**v, 'id': f'{v["id"]}-{lang}', 'lang': lang}, 'pocket', source=v['source'], code=code,
                    model=f'{model}{code}/pocket-tts-q8_0.gguf', tokenizer=f'{model}{code}/tokenizer.model',
                    url=f'{voices}{code}/embeddings/{v["source"]}.safetensors')
    kale = engines.get('kale')
    if kale:
        for v in kale['voices']:
            if v['lang'] not in ('a', 'b') or not re.fullmatch(r'[a-z0-9]+', v['source']):
                raise ValueError(f'Kale voice {v["id"]!r}: English (a, b) only, plain source names')
            add(v, 'kale', source=v['source'])

    zo = engines.get('zonos')
    if zo:
        base = f'https://huggingface.co/{zo["repo"]}/resolve/{zo["revision"]}/web/'
        native = {lang for v in zo['voices'] for lang in v['langs'] if lang != '*'}
        for lang, code in zo['languages'].items():
            for v in zo['voices']:
                # a voice speaks its own languages; the '*' voices also every language without
                # native voices of both genders
                genders = {x['gender'] for x in zo['voices'] if lang in x['langs']}
                if lang in v['langs'] or ('*' in v['langs'] and (lang not in native or len(genders) < 2)
                                          and v['gender'] not in genders):
                    if not re.fullmatch(r'default_[0-9a-f]{16}', v['source']):
                        raise ValueError(f'ZONOS3 voice {v["id"]!r}: unexpected source {v["source"]!r}')
                    add({**v, 'id': f'{v["id"]}-zo-{lang}', 'lang': lang}, 'zonos', desktop=zo.get('desktop'),
                        source=v['source'], code=code, base=base, engine_url=f'/static/{ZONOS_WEB_DIR}/engine.js')

    ko = engines.get('kokoro')
    if ko:
        root = f'https://huggingface.co/{ko["repo"]}/resolve/{ko["revision"]}/'
        for v in doc.get('voices', []):
            src = v['source']
            if not (isinstance(src, str) and src[:3] in ko['studio_prefixes'] and re.fullmatch(r'[a-z]{2}_[a-z]+', src)):
                continue   # English Kokoro voices only (blends and other languages need eSpeak)
            add({'id': f'{v["id"]}-kokoro', 'name': v['name'], 'gender': v['gender'], 'lang': v['lang'],
                 'accent': v.get('accent')}, 'kokoro', desktop=ko.get('desktop'), source=src,
                url=f'{root}voices/{src}.bin', model=root + ko['model'])

    nn = engines.get('nano')
    if nn:
        root = f'https://huggingface.co/{nn["repo"]}/resolve/{nn["revision"]}/'
        for v in doc.get('voices', []):
            src = v['source']
            if not (isinstance(src, str) and src[:3] in nn['studio_prefixes'] and re.fullmatch(r'[a-z]{2}_[a-z]+', src)):
                continue   # Kokoro's English voices only
            add({'id': f'{v["id"]}-nano', 'name': v['name'], 'gender': v['gender'], 'lang': v['lang'],
                 'accent': v.get('accent')}, 'nano', source=src, base=root)

    mo = engines.get('moss')
    if mo:
        with open(os.path.join(WEB_DIR, 'moss-voices.json'), encoding='utf-8') as f:
            encoded = json.load(f)['voices']
        for lang in mo['languages']:
            for v in mo['voices']:
                if v['ref'] not in encoded:
                    raise ValueError(f'MOSS-TTS-Nano voice {v["id"]!r}: {v["ref"]!r} is not in web/moss-voices.json')
                add({**v, 'id': f'{v["id"]}-moss-{lang}', 'lang': lang}, 'moss', desktop=mo.get('desktop'), ref=v['ref'])

    sm = engines.get('smoller')
    if sm:
        for v in sm['voices']:
            if v['lang'] not in ('a', 'b'):
                raise ValueError(f'SmollerTTS voice {v["id"]!r}: English (a, b) only')
            add(v, 'smoller', worker=f'/static/{SMOLLER_DIR}/worker.mjs')

    ids = [v['id'] for vs in out.values() for v in vs]
    if len(set(ids)) != len(ids) or set(ids) & set(studio_ids):
        raise ValueError('Lite voice ids must be unique and differ from Studio voice ids')
    if not any(e.get('default') for e in lite['expressiveness']):
        raise ValueError('one expressiveness preset must be the default')
    return {
        'model': lite['model'],
        'expressiveness': lite['expressiveness'],
        'kale': {'repo': kale['repo'], 'revision': kale['revision']} if kale else None,
        'voices': {lang: vs for lang, vs in out.items() if vs},
    }


CATALOGUE = load_catalogue()
VOICE_BY_ID = {v['id']: v for v in CATALOGUE}
# Kokoro's own ids (e.g. af_heart) are still accepted from API callers written before the
# catalogue; they map to the Voxa voice built from that one Kokoro voice.
KOKORO_ALIASES = {v['source']: v['id'] for v in CATALOGUE if isinstance(v['source'], str)}
# Voxa voice ids per language; the first is the language's default.
VOICES = {lang: [v['id'] for v in CATALOGUE if v['lang'] == lang] for lang in LANG_LABELS}

# Voice previews: one fixed line per language, so each Studio voice is generated at most once
# and kept on disk. Free for everyone, since nobody can choose the text. Names are left out
# where the script is not Latin, so the pronunciation stays clean.
PREVIEW_LINES = {
    'a': "Hi, I'm {name}. This is how your words will sound in my voice.",
    'b': "Hello, I'm {name}. This is how your words will sound in my voice.",
    'e': 'Hola, soy {name}. Así sonarán tus palabras con mi voz.',
    'f': 'Bonjour, je suis {name}. Voici comment vos mots sonneront avec ma voix.',
    'h': 'नमस्ते! आपके शब्द मेरी आवाज़ में कुछ ऐसे सुनाई देंगे।',
    'i': 'Ciao, sono {name}. Ecco come suoneranno le tue parole con la mia voce.',
    'j': 'こんにちは。あなたの言葉は、私の声でこんなふうに聞こえます。',
    'p': 'Olá, eu sou {name}. É assim que as suas palavras vão soar na minha voz.',
    'z': '你好！你的文字用我的声音读出来，就是这样的。',
}
PREVIEW_WAIT = 90


def preview_text(voice_id):
    v = VOICE_BY_ID[voice_id]
    return PREVIEW_LINES[v['lang']].format(name=v['name'])
LITE = load_lite(studio_ids=VOICE_BY_ID)

_shared_model = None
_pipelines = {}
_blends = {}
_model_lock = threading.Lock()
_pipe_lock = threading.Lock()


class BadRequest(ValueError):
    """A client error whose message is safe to show to the user."""


def get_shared_model():
    """Load Kokoro's weights exactly once for the whole process."""
    global _shared_model
    with _model_lock:
        if _shared_model is None:
            from kokoro import KModel

            log.info('loading Kokoro KModel (shared across languages)')
            _shared_model = KModel(repo_id='hexgrad/Kokoro-82M').to(DEVICE).eval()
            log.info('KModel ready')
        return _shared_model


def get_pipeline(lang_code):
    """A per-language pipeline sharing the one model. Costs only its phonemizer."""
    if lang_code not in LANG_LABELS:
        raise BadRequest(f'unsupported language code: {lang_code}')

    with _pipe_lock:
        if lang_code not in _pipelines:
            from kokoro import KPipeline

            model = get_shared_model()
            log.info('creating pipeline for %s (shared model)', lang_code)
            _pipelines[lang_code] = KPipeline(
                lang_code=lang_code, repo_id='hexgrad/Kokoro-82M', model=model
            )
            log.info('pipeline %s ready', lang_code)
        return _pipelines[lang_code]


def kokoro_voice(pipe, voice_id):
    """What Kokoro takes for a Voxa voice: its voice id, or a weighted blend tensor.

    Kokoro's own "a,b" syntax only averages voices equally, so blends are summed here,
    once per process."""
    src = VOICE_BY_ID[voice_id]['source']
    if isinstance(src, str):
        return src
    with _pipe_lock:
        if voice_id not in _blends:
            _blends[voice_id] = sum(w * pipe.load_single_voice(k) for k, w in src.items())
        return _blends[voice_id]


def synth(text, voice, speed, lang_code, on_progress=None):
    """Yield one WAV (bytes) per sentence chunk, reporting the share of text consumed."""
    import numpy as np
    import soundfile as sf

    pipe = get_pipeline(lang_code)
    consumed = 0
    for graphemes, _, audio in pipe(text, voice=kokoro_voice(pipe, voice), speed=speed):
        if audio is None:
            continue
        arr = audio.detach().cpu().numpy() if hasattr(audio, 'detach') else np.asarray(audio)
        buf = io.BytesIO()
        sf.write(buf, arr, 24000, format='WAV', subtype='PCM_16')
        consumed += len(graphemes or '')
        if on_progress:
            on_progress(min(consumed / max(len(text), 1), 0.99))
        yield buf.getvalue()


def join_wavs(wavs):
    """Concatenate PCM-16 WAVs into one, so multi-sentence text is not truncated."""
    if not wavs:
        return b''
    if len(wavs) == 1:
        return wavs[0]
    import wave

    frames, params = [], None
    for blob in wavs:
        with wave.open(io.BytesIO(blob), 'rb') as w:
            p = w.getparams()
            if params is None:
                params = p
            elif (p.nchannels, p.sampwidth, p.framerate) != (
                params.nchannels, params.sampwidth, params.framerate
            ):
                raise ValueError('chunk format mismatch; cannot join')
            frames.append(w.readframes(w.getnframes()))

    out = io.BytesIO()
    with wave.open(out, 'wb') as w:
        w.setnchannels(params.nchannels)
        w.setsampwidth(params.sampwidth)
        w.setframerate(params.framerate)
        for f in frames:
            w.writeframes(f)
    return out.getvalue()


def cache_key(text, voice, speed, lang_code):
    h = hashlib.sha256()
    h.update(text.encode('utf-8'))
    h.update(b'|')
    h.update(f'{voice}|{speed}|{lang_code}'.encode())
    return h.hexdigest()


def parse_request(body):
    """Validate a TTS request body. Returns (text, lang, voice, speed) or raises BadRequest."""
    if not isinstance(body, dict):
        raise BadRequest('request body must be a JSON object')

    text = body.get('text')
    if not isinstance(text, str):
        raise BadRequest('text must be a string')
    text = text.strip()
    if not text:
        raise BadRequest('text is empty')
    if len(text) > MAX_TEXT:
        raise BadRequest(f'text longer than {MAX_TEXT} characters')

    lang = body.get('lang') or 'a'
    if lang not in LANG_LABELS:
        raise BadRequest(f'unsupported language code: {lang!r}; see /api/languages')

    voice = body.get('voice') or VOICES[lang][0]
    if not isinstance(voice, str):
        raise BadRequest('voice must be a string')
    voice = KOKORO_ALIASES.get(voice, voice)
    if voice not in VOICES[lang]:
        raise BadRequest(f'voice {voice!r} is not available for {LANG_LABELS[lang]}; '
                         f'choose one of: {", ".join(VOICES[lang])}')

    speed = body.get('speed', 1.0)
    if speed is None:
        speed = 1.0
    if isinstance(speed, bool) or not isinstance(speed, (int, float, str)):
        raise BadRequest('speed must be a number')
    try:
        speed = float(speed)
    except ValueError:
        raise BadRequest('speed must be a number')
    if not math.isfinite(speed) or not SPEED_MIN <= speed <= SPEED_MAX:
        raise BadRequest(f'speed must be between {SPEED_MIN} and {SPEED_MAX}')

    return text, lang, voice, speed


class AudioCache:
    """LRU of finished WAVs, bounded by total bytes."""

    def __init__(self, max_bytes):
        self.max_bytes = max_bytes
        self._items = collections.OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            audio = self._items.get(key)
            if audio is not None:
                self._items.move_to_end(key)
            return audio

    def put(self, key, audio):
        if len(audio) > self.max_bytes:
            return
        with self._lock:
            old = self._items.pop(key, None)
            if old is not None:
                self._bytes -= len(old)
            self._items[key] = audio
            self._bytes += len(audio)
            while self._bytes > self.max_bytes:
                _, evicted = self._items.popitem(last=False)
                self._bytes -= len(evicted)

    def __len__(self):
        with self._lock:
            return len(self._items)

    @property
    def nbytes(self):
        with self._lock:
            return self._bytes


_cache = AudioCache(MAX_CACHE_BYTES)


class AuthError(Exception):
    """A sign-in token we cannot accept."""


class SignInRequired(Exception):
    """Sign-in is configured and this request came from a visitor who is not signed in."""

    def __init__(self, what='use Voxa'):
        super().__init__(f'Sign in to {what}. A Voxa Lite account is free.')


def _b64url(text):
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def _verify_asymmetric(jwk, alg, signed, signature):
    """Check an ES256 or RS256 signature against one key from the project's JWKS."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils

    def num(field):
        return int.from_bytes(_b64url(jwk[field]), 'big')

    try:
        if alg == 'ES256' and jwk.get('kty') == 'EC' and jwk.get('crv') == 'P-256':
            if len(signature) != 64:
                return False
            key = ec.EllipticCurvePublicNumbers(num('x'), num('y'), ec.SECP256R1()).public_key()
            der = utils.encode_dss_signature(int.from_bytes(signature[:32], 'big'),
                                             int.from_bytes(signature[32:], 'big'))
            key.verify(der, signed, ec.ECDSA(hashes.SHA256()))
            return True
        if alg == 'RS256' and jwk.get('kty') == 'RSA':
            key = rsa.RSAPublicNumbers(num('e'), num('n')).public_key()
            key.verify(signature, signed, padding.PKCS1v15(), hashes.SHA256())
            return True
    except (InvalidSignature, KeyError, ValueError):
        pass
    return False


class TokenVerifier:
    """Checks Supabase access tokens: signature, expiry, issuer, audience and role."""

    LEEWAY = 30  # seconds of clock skew tolerated on expiry

    def __init__(self, url, hs256_secret='', fetch_jwks=None, clock=time.time):
        self.issuer = f'{url}/auth/v1'
        self.jwks_url = f'{url}/auth/v1/.well-known/jwks.json'
        self.secret = hs256_secret.encode() if hs256_secret else None
        self._fetch = fetch_jwks or self._fetch_jwks
        self._clock = clock
        self._keys = {}
        self._fetched_at = None
        self._lock = threading.Lock()

    def _fetch_jwks(self):
        with urllib.request.urlopen(self.jwks_url, timeout=5) as r:
            return json.load(r)

    def _key(self, kid):
        """The signing key with this id. An unknown id means the project rotated its keys,
        so the JWKS is fetched again, at most once a minute."""
        with self._lock:
            now = self._clock()
            stale = self._fetched_at is None or now - self._fetched_at > 60
            if kid not in self._keys and stale:
                self._fetched_at = now
                try:
                    jwks = self._fetch()
                    self._keys = {k['kid']: k for k in jwks.get('keys', []) if k.get('kid')}
                except Exception as e:
                    log.warning('cannot fetch signing keys from %s: %s', self.jwks_url, e)
            return self._keys.get(kid)

    def verify(self, token):
        """Return the token's claims, or raise AuthError."""
        try:
            head, body, sig = token.split('.')
            header = json.loads(_b64url(head))
            claims = json.loads(_b64url(body))
            signature = _b64url(sig)
        except (ValueError, binascii.Error, UnicodeDecodeError):
            raise AuthError('malformed token')
        if not isinstance(header, dict) or not isinstance(claims, dict):
            raise AuthError('malformed token')
        signed = f'{head}.{body}'.encode()
        alg = header.get('alg')
        if alg == 'HS256' and self.secret:
            valid = hmac.compare_digest(
                hmac.new(self.secret, signed, hashlib.sha256).digest(), signature)
        elif alg in ('ES256', 'RS256'):
            jwk = self._key(header.get('kid'))
            valid = jwk is not None and _verify_asymmetric(jwk, alg, signed, signature)
        else:
            valid = False
        if not valid:
            raise AuthError('bad signature')
        exp = claims.get('exp')
        if not isinstance(exp, (int, float)) or exp < self._clock() - self.LEEWAY:
            raise AuthError('expired')
        if claims.get('iss') != self.issuer:
            raise AuthError('wrong issuer')
        aud = claims.get('aud')
        if 'authenticated' not in (aud if isinstance(aud, list) else [aud]):
            raise AuthError('wrong audience')
        # The project's anon key is itself a valid token with role "anon"; it is not a user.
        if claims.get('role') != 'authenticated' or not claims.get('sub'):
            raise AuthError('not a signed-in user')
        return claims


def identity_from_claims(claims, ip):
    # The tier comes from app_metadata, which only the server side (service role, Stripe/Paddle
    # webhook) can write. user_metadata is editable by the user, so it is never trusted.
    app = claims.get('app_metadata') if isinstance(claims.get('app_metadata'), dict) else {}
    raw_tier = app.get('tier')
    plan_tier = raw_tier if raw_tier in ('paid', 'studio', 'producer') else 'free'
    tier = 'paid' if plan_tier in ('paid', 'studio', 'producer') else 'free'
    return Identity(ip, user=claims['sub'], tier=tier, email=claims.get('email'),
                    customer=app.get('stripe_customer') or app.get('paddle_customer'),
                    subscription=app.get('stripe_subscription') or app.get('paddle_subscription'),
                    stripe_customer=app.get('stripe_customer'),
                    plan_tier=plan_tier)


_auth = None  # a TokenVerifier once sign-in is configured
_agent_api = None  # agentapi.Api, started in main()
_episodes = None  # episodes.Episodes: the shows under /shows, stored on the data volume, started in main()
_analytics = None  # analytics.Analytics: Voxa's own cookie-free visitor counter, started in main()
_credits = None  # credits_store.CreditLedger: SQLite credit wallet
_music = None  # music.MusicQueue: ACE-Step 1.5 XL job queue
MAX_AGENT_BODY = 2_000_000  # a whole book's text fits
MAX_MUSIC_BODY = 36 * 1024 * 1024  # allows full 48kHz WAV uploads for cover/repaint/complete/convert


def get_credits():
    global _credits
    if _credits is None:
        _credits = credits_store.CreditLedger(os.path.join(DATA_DIR, 'credits.db'))
    return _credits


_dpr100 = None


def get_dpr100():
    global _dpr100
    if _dpr100 is None:
        _dpr100 = dpr100_store.DPR100Store(os.path.join(DATA_DIR, 'dpr100_live.db'))
    return _dpr100


def get_music():
    global _music
    if _music is None:
        _music = music.MusicQueue(get_credits(), on_dpr100=lambda row: get_dpr100().record(row))
    return _music


class QuotaExceeded(Exception):
    def __init__(self, status, requested):
        self.status = status
        self.requested = requested
        left = status['remaining']
        hours = max(1, round((status['resets_at'] - time.time()) / 3600))
        super().__init__(
            f'Daily limit reached: {left:,} of {status["limit"]:,} characters left today '
            f'and this script is {requested:,}. It resets at midnight UTC '
            f'(in about {hours} hour{"" if hours == 1 else "s"}).'
        )


class Identity:
    """Who a request is for. Signed-in users are counted by account; guests by their
    cookie id, or by IP when there is no cookie (scripts)."""

    def __init__(self, ip, visitor=None, user=None, tier='guest', email=None, customer=None,
                 subscription=None, stripe_customer=None, plan_tier=None):
        self.ip, self.visitor, self.user, self.tier, self.email = ip, visitor, user, tier, email
        # Stripe / Paddle ids, once the account has subscribed: for "Manage plan".
        self.customer, self.subscription = customer, subscription
        self.stripe_customer = stripe_customer
        self.plan_tier = plan_tier or tier


class Quota:
    """Characters generated per identity per UTC day, in SQLite.

    `limits` maps a tier ('guest', 'free', 'paid') to its daily characters; 0 means no
    limit. Guests also count against their IP at IP_DAILY_FACTOR times the guest limit, so
    clearing cookies cannot buy unlimited use. Accounts have no IP backstop: many people
    can share one office or carrier address.
    """

    def __init__(self, path, limits, table='usage'):
        if not table.isidentifier():
            raise ValueError(table)
        self.limits = dict(limits)
        self.table = table
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(f'CREATE TABLE IF NOT EXISTS {table} ('
                         'day TEXT, subject TEXT, chars INTEGER NOT NULL, '
                         'PRIMARY KEY (day, subject))')
        self._db.commit()

    @property
    def enabled(self):
        return any(self.limits.values())

    @staticmethod
    def _today():
        now = datetime.datetime.now(datetime.timezone.utc)
        midnight = (now + datetime.timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0)
        return now.date().isoformat(), midnight.timestamp()

    def _subjects(self, who):
        """(subject, daily limit) pairs this identity is counted against."""
        limit = self.limits.get(who.tier, 0)
        if who.user:
            return [(f'u:{who.user}', limit)]
        return [(f'v:{who.visitor}' if who.visitor else f'a:{who.ip}', limit),
                (f'ip:{who.ip}', limit * IP_DAILY_FACTOR)]

    def _used(self, day, subject):
        row = self._db.execute(f'SELECT chars FROM {self.table} WHERE day = ? AND subject = ?',
                               (day, subject)).fetchone()
        return row[0] if row else 0

    def _status(self, day, resets_at, who, subjects):
        limit = subjects[0][1]
        remaining = max(0, min(lim - self._used(day, subj) for subj, lim in subjects))
        return {'tier': who.tier, 'limit': limit, 'used': limit - remaining,
                'remaining': remaining, 'resets_at': int(resets_at)}

    def status(self, who):
        """Today's allowance, {'tier', 'unlimited': True} for a tier with no limit."""
        if not self.limits.get(who.tier):
            return {'tier': who.tier, 'unlimited': True}
        day, resets_at = self._today()
        with self._lock:
            return self._status(day, resets_at, who, self._subjects(who))

    def charge(self, who, n):
        """Take n characters or raise QuotaExceeded. Returns a refund callable."""
        if not self.limits.get(who.tier):
            return lambda: None
        day, resets_at = self._today()
        subjects = self._subjects(who)
        keys = [subj for subj, _ in subjects]
        with self._lock:
            status = self._status(day, resets_at, who, subjects)
            if n > status['remaining']:
                raise QuotaExceeded(status, n)
            self._add(day, keys, n)
            self._db.execute(f'DELETE FROM {self.table} WHERE day < ?', (day,))
            self._db.commit()

        def refund():
            with self._lock:
                for subject in keys:
                    self._db.execute(f'UPDATE {self.table} SET chars = MAX(0, chars - ?) '
                                     'WHERE day = ? AND subject = ?', (n, day, subject))
                self._db.commit()
        return refund

    def _add(self, day, keys, n):
        for subject in keys:
            self._db.execute(
                f'INSERT INTO {self.table} (day, subject, chars) VALUES (?, ?, ?) '
                'ON CONFLICT (day, subject) DO UPDATE SET chars = chars + excluded.chars',
                (day, subject, n))


def tier_limits():
    """Daily Studio characters per tier. Guests only generate while sign-in is not configured
    (nobody can have an account yet), and then they get Voxa Lite's allowance."""
    return {'guest': FREE_DAILY_CHARS, 'free': FREE_DAILY_CHARS, 'paid': PAID_DAILY_CHARS}


def podcast_limits():
    """Podcast scripts per tier per day; as with characters, guests get the free allowance
    until sign-in is configured."""
    return {**PODCAST_DAILY, 'guest': PODCAST_DAILY['guest'] if _auth else PODCAST_DAILY['free']}


def open_quota(limits=None, table='usage'):
    limits = tier_limits() if limits is None else limits
    path = os.path.join(DATA_DIR, 'voxa.sqlite3')
    try:
        return Quota(path, limits, table)
    except sqlite3.Error as e:
        log.warning('cannot open %s (%s); daily limits will reset on restart', path, e)
        return Quota(':memory:', limits, table)


_quota = None  # opened in main(), so importing this module touches no files
_podcast_quota = None  # scripts per day, in the same file
_scripts = podcast.ScriptJobs()


class Job:
    def __init__(self, seq, key, text, lang, voice, speed):
        self.id = uuid.uuid4().hex
        self.seq = seq
        self.key = key
        self.text, self.lang, self.voice, self.speed = text, lang, voice, speed
        self.status = 'queued'
        self.progress = 0.0
        self.error = None
        self.from_cache = False
        self.created = time.time()
        self.finished = None
        self.done = threading.Event()
        self.refund = None
        self.queue = None


class JobQueue:
    """One worker thread runs every generation, so model memory never stacks up."""

    def __init__(self, generate, workers=1, name='cpu'):
        self._generate = generate
        self.workers, self.name = workers, name
        self._jobs = {}
        self._by_key = {}
        self._queue = queue.Queue()
        self._seq = itertools.count()
        self._lock = threading.Lock()

    def start(self):
        for i in range(self.workers):
            threading.Thread(target=self._run, name=f'voxa-{self.name}-{i}', daemon=True).start()

    def submit(self, text, lang, voice, speed, charge=None, who=None):
        """Queue a generation. `charge(n)` is called only when new audio must be generated
        (not for a cache hit or a duplicate of a job in flight) and returns a refund callable,
        used if the job fails. It may raise QuotaExceeded."""
        key = cache_key(text, voice, speed, lang)
        with self._lock:
            self._purge()
            existing = self._by_key.get(key)
            if existing is not None and existing.status in ('queued', 'running'):
                return existing  # a double-tap joins the job already in flight
            cached = _cache.get(key) is not None
            if not cached and self._pending() >= MAX_PENDING:
                raise Busy()
            refund = charge(len(text)) if charge and not cached else None
            job = Job(next(self._seq), key, text, lang, voice, speed)
            job.refund, job.queue = refund, self
            self._jobs[job.id] = job
            if cached:
                job.status, job.progress, job.from_cache = 'done', 1.0, True
                job.finished = time.time()
                job.done.set()
                return job
            self._by_key[key] = job
        self._queue.put(job)
        return job

    def get(self, job_id):
        with self._lock:
            return self._jobs.get(job_id)

    def ahead_of(self, job):
        with self._lock:
            return sum(1 for j in self._jobs.values()
                       if j.status in ('queued', 'running') and j.seq < job.seq)

    def _pending(self):
        return sum(1 for j in self._jobs.values() if j.status in ('queued', 'running'))

    def _purge(self):
        cutoff = time.time() - JOB_TTL
        for jid in [jid for jid, j in self._jobs.items() if j.finished and j.finished < cutoff]:
            job = self._jobs.pop(jid)
            if self._by_key.get(job.key) is job:
                del self._by_key[job.key]

    def _run(self):
        while True:
            job = self._queue.get()
            job.status = 'running'
            try:
                audio = _cache.get(job.key)
                if audio is None:
                    audio = self._generate(job)
                    if not audio:
                        raise RuntimeError('no audio produced')
                    _cache.put(job.key, audio)
                job.progress = 1.0
                job.status = 'done'
            except BadRequest as e:
                job.status, job.error = 'error', str(e)
            except Exception:
                log.exception('tts job %s failed (lang=%s voice=%s chars=%d)',
                              job.id, job.lang, job.voice, len(job.text))
                job.status = 'error'
                job.error = 'Speech generation failed on the server. Please try again.'
            finally:
                if job.status == 'error' and job.refund:
                    try:
                        job.refund()  # a failed generation does not use up free characters
                    except Exception:
                        log.exception('refund for job %s failed', job.id)
                job.finished = time.time()
                job.done.set()


class Busy(Exception):
    pass


def generate(job):
    def on_progress(p):
        job.progress = p

    return join_wavs(list(synth(job.text, job.voice, job.speed, job.lang, on_progress)))


def generate_remote(job):
    """Generate on the GPU service: the same request body, a WAV back."""
    body = json.dumps({'text': job.text, 'lang': job.lang, 'voice': job.voice,
                       'speed': job.speed}).encode()
    req = urllib.request.Request(f'{GPU_URL}/synthesize', data=body, headers={
        'Content-Type': 'application/json', 'Authorization': f'Bearer {GPU_TOKEN}'})
    with urllib.request.urlopen(req, timeout=GPU_TIMEOUT) as r:
        audio = r.read()
    if not audio.startswith(b'RIFF'):
        raise RuntimeError('GPU service returned something other than a WAV')
    return audio


class JobRouter:
    """Paid users' jobs to the GPU queue, everyone else's to the CPU queue."""

    def __init__(self, cpu, gpu):
        self.cpu, self.gpu = cpu, gpu

    def start(self):
        self.cpu.start()
        self.gpu.start()

    def submit(self, text, lang, voice, speed, charge=None, who=None):
        queue = self.gpu if who is not None and who.tier == 'paid' else self.cpu
        return queue.submit(text, lang, voice, speed, charge=charge, who=who)

    def get(self, job_id):
        return self.cpu.get(job_id) or self.gpu.get(job_id)

    def ahead_of(self, job):
        return (job.queue or self.cpu).ahead_of(job)


_jobs = JobQueue(generate)


def job_json(job):
    out = {
        'id': job.id,
        'status': job.status,
        'progress': round(job.progress, 3),
        'cache': 'hit' if job.from_cache else 'miss',
    }
    if job.status == 'queued':
        out['ahead'] = (job.queue or _jobs).ahead_of(job)
    if job.status == 'done':
        out['audio_url'] = f'/api/audio/{job.key}'
    if job.error:
        out['error'] = job.error
    return out


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype='application/json', extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Expose-Headers', 'X-Voxa-Cache, X-Voxa-File')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_audio(self, job):
        audio = _cache.get(job.key)
        if audio is None:
            return self._send(404, {'error': 'audio not found or expired from cache'})
        # Content-Disposition gives the browser a real filename. iOS Safari ignores the
        # HTML `download` attribute for blob URLs, so this header is what actually makes
        # "Save to Files" behave on a phone.
        return self._send(200, audio, 'audio/wav', {
            'X-Voxa-Cache': 'hit' if job.from_cache else 'miss',
            'X-Voxa-File': f'/api/audio/{job.key}',
            'Content-Disposition': f'attachment; filename="voxa-{job.key[:8]}.wav"',
        })

    def _send_preview(self, voice_id):
        """A Studio voice saying its preview line: from disk, or generated once (uncharged)."""
        if voice_id not in VOICE_BY_ID:
            return self._send(404, {'error': 'unknown voice'})
        text = preview_text(voice_id)
        lang = VOICE_BY_ID[voice_id]['lang']
        digest = hashlib.sha256(text.encode()).hexdigest()[:10]
        folder = os.path.join(DATA_DIR, 'previews')
        path = os.path.join(folder, f'{voice_id}-{digest}.wav')
        headers = {'Cache-Control': 'public, max-age=86400', 'Cross-Origin-Resource-Policy': 'same-origin'}
        if os.path.isfile(path):
            with open(path, 'rb') as f:
                return self._send(200, f.read(), 'audio/wav', headers)
        # The text is fixed, so a preview is never charged; it goes to the CPU queue.
        job = _jobs.submit(text, lang, voice_id, 1.0)
        if not job.done.wait(PREVIEW_WAIT) or job.status != 'done':
            return self._send(503, {'error': 'The preview is not ready. Please try again in a moment.'},
                              extra={'Retry-After': '10'})
        audio = _cache.get(job.key)
        if audio is None:
            return self._send(503, {'error': 'The preview is not ready. Please try again.'})
        try:
            os.makedirs(folder, exist_ok=True)
            tmp = f'{path}.{uuid.uuid4().hex}.tmp'
            with open(tmp, 'wb') as f:
                f.write(audio)
            os.replace(tmp, path)
        except OSError as e:
            log.warning('cannot keep preview %s: %s', path, e)
        return self._send(200, audio, 'audio/wav', headers)

    def _send_static(self, rel):
        """A file under static/, by extension allow-list, never outside the directory."""
        root = os.path.realpath(STATIC_DIR)
        full = os.path.realpath(os.path.join(root, rel))
        ctype = STATIC_TYPES.get(os.path.splitext(full)[1])
        if not full.startswith(root + os.sep) or not ctype or not os.path.isfile(full):
            return self._send(404, {'error': 'not found'})
        # Paths carry the package version, so a file never changes under its URL. Workers
        # take their isolation from their own script's headers, so these carry it too.
        # Streamed, since the on-device model files are tens of megabytes each.
        with open(full, 'rb') as f:
            self.send_response(200)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(os.fstat(f.fileno()).st_size))
            for k, v in {'Access-Control-Allow-Origin': '*', 'Cache-Control': 'public, max-age=31536000, immutable',
                         'Cross-Origin-Resource-Policy': 'same-origin', **ISOLATION}.items():
                self.send_header(k, v)
            self.end_headers()
            shutil.copyfileobj(f, self.wfile, 1 << 20)

    def _send_auth_error(self, e):
        log.info('rejected sign-in token: %s', e)
        self.close_connection = True  # a rejected POST body is never read
        self._send(401, {'error': 'Your sign-in has expired. Please sign in again.'},
                   extra={'WWW-Authenticate': 'Bearer error="invalid_token"'})

    def _base(self):
        host = self.headers.get('X-Forwarded-Host') or self.headers.get('Host') or f'localhost:{PORT}'
        proto = self.headers.get('X-Forwarded-Proto') or ('http' if host.startswith(('localhost', '127.')) else 'https')
        return f'{proto}://{host}'

    def _share_tags(self, ep, title, description, url):
        """Link-preview tags for one episode (or the shows page): Open Graph (Facebook, LinkedIn, WhatsApp,
        Telegram, Discord...), Twitter/X cards, a canonical link, and schema.org data for search engines."""
        base, esc = self._base(), lambda v: html.escape(str(v or ''), quote=True)
        image = ep.get('share') or ep.get('cover')
        wide = bool(ep.get('share'))
        alt = f'{ep.get("series") or "Voxa Shows"}: {ep["title"]}. A podcast voiced by AI, made with Voxa.'
        t = [f'<link rel="canonical" href="{url}">',
             '<meta property="og:site_name" content="Voxa">', '<meta property="og:locale" content="en_US">',
             f'<meta property="og:title" content="{esc(title)}">', f'<meta property="og:description" content="{esc(description)}">',
             f'<meta property="og:url" content="{url}">', '<meta property="og:type" content="video.episode">',
             '<meta name="twitter:site" content="@voxavocals">', '<meta name="twitter:creator" content="@voxavocals">',
             f'<meta name="twitter:card" content="{"summary_large_image" if image else "summary"}">',
             f'<meta name="twitter:title" content="{esc(title)}">', f'<meta name="twitter:description" content="{esc(description)}">']
        if image:
            t += [f'<meta property="og:image" content="{base}{image}">', f'<meta property="og:image:secure_url" content="{base}{image}">',
                  '<meta property="og:image:type" content="image/jpeg">',
                  f'<meta property="og:image:width" content="{1200 if wide else 1080}">', f'<meta property="og:image:height" content="{630 if wide else 1080}">',
                  f'<meta property="og:image:alt" content="{esc(alt)}">',
                  f'<meta name="twitter:image" content="{base}{image}">', f'<meta name="twitter:image:alt" content="{esc(alt)}">']
        if ep.get('video'):     # plays inline where a site supports it (Facebook, Telegram, Discord...)
            t += [f'<meta property="og:video" content="{base}{ep["video"]}">', f'<meta property="og:video:secure_url" content="{base}{ep["video"]}">',
                  '<meta property="og:video:type" content="video/mp4">', '<meta property="og:video:width" content="1080">',
                  '<meta property="og:video:height" content="1080">']
        if ep.get('audio'):
            t += [f'<meta property="og:audio" content="{base}{ep["audio"]}">', '<meta property="og:audio:type" content="audio/mpeg">']
        secs = int(ep.get('duration') or 0)
        data = {'@context': 'https://schema.org', '@type': 'PodcastEpisode', 'name': ep['title'], 'url': url,
                'description': ep.get('description', ''), 'datePublished': ep.get('published'),
                'episodeNumber': ep.get('number'), 'timeRequired': f'PT{secs // 60}M{secs % 60}S',
                'image': base + image if image else None,
                'associatedMedia': {'@type': 'MediaObject', 'contentUrl': base + ep['audio']} if ep.get('audio') else None,
                'partOfSeries': {'@type': 'PodcastSeries', 'name': ep.get('series') or 'Voxa Shows', 'url': f'{base}/shows'},
                'publisher': {'@type': 'Organization', 'name': 'Voxa', 'url': base}}
        data = {k: v for k, v in data.items() if v is not None}
        t.append('<script type="application/ld+json">' + json.dumps(data, ensure_ascii=False).replace('</', '<\\/') + '</script>')
        return '\n'.join(t)

    def _show_page(self, slug=None):
        """/shows (latest episode's preview) and /shows/<slug>: the shows page with link-preview tags."""
        eps = _episodes.list() if _episodes else []
        ep = _episodes.get(slug, drafts=False) if (_episodes and slug) else (eps[0] if eps else None)
        if slug and not ep:
            return self._send(404, {'error': 'not found'})
        with open(os.path.join(WEB_DIR, 'shows.html'), encoding='utf-8') as f:
            page = f.read()
        for key, value in web_values().items():
            page = page.replace('{{' + key + '}}', value)
        base, esc = self._base(), lambda v: html.escape(str(v or ''), quote=True)
        if slug:
            title = f'{ep["title"]} · {ep.get("series") or "Voxa Shows"}'
            page = page.replace('<!--og-->', self._share_tags(ep, title, ep.get('description'), f'{base}{ep["url"]}'))
            page = page.replace('data-slug=""', f'data-slug="{esc(slug)}"')
            page = re.sub(r'<title>.*?</title>', f'<title>{esc(title)}</title>', page, count=1)
        elif ep:
            page = page.replace('<!--og-->', self._share_tags(ep, 'Voxa Shows · AI Explained in 3 minutes',
                                'Short, beginner-friendly podcasts about AI, voiced entirely by AI voices made with Voxa, right in a web browser.',
                                f'{base}/shows'))
        self._count_view('/shows/' + slug if slug else '/shows')
        return self._send(200, page, 'text/html; charset=utf-8', {**ISOLATION, 'Cache-Control': 'no-cache'})

    def _send_ranged(self, path, ctype):
        """A file with HTTP byte ranges (phones play and seek audio and video only with these)."""
        size = os.path.getsize(path)
        start, end, status = 0, size - 1, 200
        m = re.fullmatch(r'bytes=(\d*)-(\d*)', (self.headers.get('Range') or '').strip())
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1)); end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            if start > end or start >= size:
                return self._send(416, b'', 'text/plain', {'Content-Range': f'bytes */{size}'})
            status = 206
        with open(path, 'rb') as f:
            f.seek(start)
            self.send_response(status)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(end - start + 1))
            self.send_header('Accept-Ranges', 'bytes')
            if status == 206:
                self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
            for k, v in {'Cache-Control': 'public, max-age=3600', 'Cross-Origin-Resource-Policy': 'cross-origin',
                         'Access-Control-Allow-Origin': '*'}.items():
                self.send_header(k, v)
            self.end_headers()
            left = end - start + 1
            while left:
                block = f.read(min(left, 1 << 20))
                if not block:
                    break
                self.wfile.write(block)
                left -= len(block)

    def _episode_write(self, method):
        """PUT /api/episodes/<slug>[/<file>], DELETE /api/episodes/<slug>: the owner's API key only."""
        auth = self.headers.get('Authorization', '')
        key = auth[7:].strip() if auth.startswith('Bearer ') else ''
        if _agent_api is None or _episodes is None or not _agent_api.keys.check(key):
            self.close_connection = True
            return self._send(401, {'error': 'The owner key is needed.'}, extra={'WWW-Authenticate': 'Bearer'})
        m = re.fullmatch(r'/api/episodes/([a-z0-9-]+)(?:/([a-z0-9.]+))?', urlparse(self.path).path)
        if not m:
            return self._send(404, {'error': 'not found'})
        slug, name = m.groups()
        try:
            n = int(self.headers.get('Content-Length') or 0)
            if method == 'DELETE':
                return self._send(200 if _episodes.delete(slug) else 404, {'slug': slug})
            if name:
                return self._send(200, _episodes.put_file(slug, name, self.rfile, n))
            if not 0 < n <= 2_000_000:
                raise ValueError('episode.json is up to 2 MB.')
            return self._send(200, _episodes.put_meta(slug, json.loads(self.rfile.read(n))))
        except ValueError as e:
            self.close_connection = True
            return self._send(400, {'error': str(e)})

    def do_PUT(self):
        if urlparse(self.path).path.startswith('/api/episodes/'):
            return self._episode_write('PUT')
        self._send(405, {'error': 'method not allowed'})

    def _count_view(self, path):
        """Count a page view (never the stats page itself, nor prefetches). Never fails a page."""
        if _analytics is None or path == '/stats' or self.headers.get('Sec-Purpose', '').startswith('prefetch') \
                or self.headers.get('Purpose') == 'prefetch':
            return
        try:
            _analytics.page(path, self._client_ip(), self.headers.get('User-Agent'), self.headers.get('Referer'),
                            urlparse(self.path).query, self.headers.get('Fly-Region'))
        except Exception:
            log.exception('counting a page view failed')

    def _small_json(self, limit=2048):
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            n = -1
        if n < 0 or n > limit:
            raise BadRequest('bad body')
        try:
            body = json.loads(self.rfile.read(n) or b'{}')
        except ValueError:
            raise BadRequest('The body must be JSON.')
        return body if isinstance(body, dict) else {}

    def _stats(self):
        """GET /api/stats: the visitor counts, for the owner's API key only."""
        auth = self.headers.get('Authorization', '')
        key = auth[7:].strip() if auth.startswith('Bearer ') else ''
        if _agent_api is None or _analytics is None or not _agent_api.keys.check(key):
            return self._send(401, {'error': 'The owner key is needed.'}, extra={'WWW-Authenticate': 'Bearer'})
        days = max(1, min(366, int((parse_qs(urlparse(self.path).query).get('days') or ['30'])[0] or 30)))
        return self._send(200, _analytics.summary(days), extra={'Cache-Control': 'no-store'})

    def _client_ip(self):
        # Fly's proxy sets Fly-Client-IP to the real client address on every request.
        return (self.headers.get('Fly-Client-IP') or self.client_address[0]).strip()

    def _visitor(self):
        """The anonymous id from our cookie, or None (scripts, cookies blocked)."""
        try:
            jar = http.cookies.SimpleCookie(self.headers.get('Cookie') or '')
        except http.cookies.CookieError:
            return None
        morsel = jar.get(COOKIE)
        value = morsel.value if morsel else ''
        return value if len(value) == 32 and all(c in '0123456789abcdef' for c in value) else None

    def _new_visitor_cookie(self):
        secure = '; Secure' if self.headers.get('X-Forwarded-Proto') == 'https' else ''
        return (f'{COOKIE}={uuid.uuid4().hex}; Max-Age=31536000; Path=/; '
                f'HttpOnly; SameSite=Lax{secure}')

    def _session_cookie_header(self, token=None):
        secure = '; Secure' if self.headers.get('X-Forwarded-Proto') == 'https' else ''
        if not token:
            return f'voxa_session=; Max-Age=0; Path=/; HttpOnly; SameSite=Lax{secure}'
        return f'voxa_session={token}; Max-Age={credits_store.SESSION_TTL}; Path=/; HttpOnly; SameSite=Lax{secure}'

    def _local_session_token(self):
        header = self.headers.get('Authorization') or ''
        if header.startswith('Bearer ') and header[7:].strip().startswith('usr_'):
            return header[7:].strip()
        try:
            jar = http.cookies.SimpleCookie(self.headers.get('Cookie') or '')
        except http.cookies.CookieError:
            return None
        morsel = jar.get('voxa_session')
        return morsel.value if morsel else None

    @staticmethod
    def _session_secret():
        sec = os.environ.get('VOXA_SESSION_SECRET') or billing.STRIPE_WEBHOOK_SECRET
        if sec:
            return sec
        path = os.path.join(DATA_DIR, 'session.key')
        try:
            if os.path.exists(path):
                with open(path, 'r', encoding='utf-8') as f:
                    val = f.read().strip()
                    if val:
                        return val
            val = uuid.uuid4().hex + uuid.uuid4().hex
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                f.write(val)
            return val
        except OSError:
            return 'voxa-local-dev-session-secret'

    def _identity(self):
        """The signed-in user from local SQLite session or Supabase JWT, else a guest."""
        ip = self._client_ip()
        # 1. Local SQLite account session (for paid Music Studio & Stripe; no Supabase needed)
        local_tok = self._local_session_token()
        if local_tok:
            uid = credits_store.verify_session(local_tok, self._session_secret())
            if uid:
                u = get_credits().get_user(uid)
                if u:
                    plan_tier = u['tier'] if u['tier'] in ('paid', 'studio', 'producer') else 'free'
                    tier = 'paid' if plan_tier in ('paid', 'studio', 'producer') else 'free'
                    return Identity(ip, user=u['id'], tier=tier, email=u['email'],
                                    customer=u.get('stripe_customer'),
                                    subscription=u.get('stripe_subscription'),
                                    stripe_customer=u.get('stripe_customer'),
                                    plan_tier=plan_tier)
        # 2. Supabase JWT (if configured)
        header = self.headers.get('Authorization') or ''
        if _auth and header.startswith('Bearer '):
            return identity_from_claims(_auth.verify(header[7:].strip()), ip)
        return Identity(ip, visitor=self._visitor())

    def _submit(self):
        who = self._identity()
        if _auth and not who.user:
            raise SignInRequired('generate speech')
        charge = (lambda n: _quota.charge(who, n)) if _quota else None
        job = _jobs.submit(*self._read_request(), charge=charge, who=who)
        return job, who

    def _read_request(self):
        """Parse and validate the JSON body. Returns (text, lang, voice, speed)."""
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            raise BadRequest('bad Content-Length')
        if n > MAX_BODY:
            # Drain is pointless for a body this size; close the connection instead.
            self.close_connection = True
            raise BadRequest(f'request body larger than {MAX_BODY} bytes')
        try:
            body = json.loads(self.rfile.read(n) or b'{}')
        except (ValueError, UnicodeDecodeError) as e:
            raise BadRequest(f'bad json: {e}')
        return parse_request(body)

    def do_GET(self):
        try:
            self._get()
        except Busy:
            self._send(503, {'error': 'The server is busy. Please try again in a minute.'},
                       extra={'Retry-After': '30'})
        except AuthError as e:
            self._send_auth_error(e)
        except Exception:
            log.exception('GET %s failed', self.path)
            self._send(500, {'error': 'internal server error'})

    def do_POST(self):
        try:
            self._post()
        except BadRequest as e:
            self._send(400, {'error': str(e)})
        except Busy:
            self._send(503, {'error': 'The server is busy. Please try again in a minute.'},
                       extra={'Retry-After': '30'})
        except AuthError as e:
            self._send_auth_error(e)
        except SignInRequired as e:
            # The page opens its sign-in box on `signin`; the message stands on its own too.
            self._send(403, {'error': str(e), 'signin': True})
        except QuotaExceeded as e:
            self._send(429, {'error': str(e), 'quota': e.status},
                       extra={'Retry-After': str(max(1, int(e.status['resets_at'] - time.time())))})
        except Exception:
            log.exception('POST %s failed', self.path)
            self._send(500, {'error': 'internal server error'})

    def _get(self):
        p = urlparse(self.path).path
        if p == '/api/suno/callback':
            if urlparse(self.path).query:
                import suno
                return suno.finish_login(self)
            with open(os.path.join(WEB_DIR, 'suno-return.html'), 'rb') as page:
                return self._send(200, page.read(), 'text/html; charset=utf-8', {
                    'Cache-Control': 'private, no-store', 'Referrer-Policy': 'no-referrer',
                    'Content-Security-Policy': "default-src 'none'; script-src 'unsafe-inline'; "
                                               "style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; "
                                               "frame-ancestors 'none'; form-action 'none'"})
        if p.startswith('/v1/') or p == '/mcp':
            return self._agent('GET')
        if p == '/openapi.json':
            self.path = '/v1/openapi.json'
            return self._agent('GET')
        if p == '/voxa-mcp.py':
            # The local MCP server for Claude Desktop/Code is agentapi.py itself:
            # `uv run https://<this site>/voxa-mcp.py` (see docs/API.md).
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'agentapi.py'), 'rb') as f:
                return self._send(200, f.read(), 'text/x-python; charset=utf-8', {'Cache-Control': 'no-cache'})
        if p == '/index.html':
            p = '/'
        if p.startswith('/static/'):
            return self._send_static(p[len('/static/'):])
        if p in WEB_FILES:
            with open(os.path.join(WEB_DIR, WEB_FILES[p]), 'rb') as f:
                return self._send(200, f.read(), 'image/png', {'Cache-Control': 'public, max-age=86400'})
        m = re.fullmatch(r'/dpr100/([a-zA-Z0-9._-]+)', p)
        if m:
            fpath = os.path.join(WEB_DIR, 'dpr100', m.group(1))
            if not os.path.isfile(fpath):
                return self._send(404, {'error': 'not found'})
            ext = os.path.splitext(fpath)[1].lower()
            if ext == '.mp3':
                return self._send_ranged(fpath, 'audio/mpeg')
            ctype = {'.json': 'application/json; charset=utf-8', '.png': 'image/png'}.get(ext, 'application/octet-stream')
            with open(fpath, 'rb') as f:
                return self._send(200, f.read(), ctype, {'Cache-Control': 'public, max-age=3600'})
        if p in ('/lab/shootout-7f9a3c2e8b14', '/lab/shootout-7f9a3c2e8b14/'):
            page_path = os.path.join(WEB_DIR, 'private_shootout', 'index.html')
            if not os.path.isfile(page_path):
                return self._send(404, {'error': 'not found'})
            with open(page_path, 'rb') as f:
                return self._send(200, f.read(), 'text/html; charset=utf-8', {
                    'Cache-Control': 'private, no-store',
                    'X-Robots-Tag': 'noindex, nofollow, noarchive',
                })
        m_shoot = re.fullmatch(r'/lab/shootout-7f9a3c2e8b14/audio/([a-z0-9_]+\.mp3)', p)
        if m_shoot:
            audio_path = os.path.join(WEB_DIR, 'private_shootout', 'audio', m_shoot.group(1))
            if not os.path.isfile(audio_path):
                return self._send(404, {'error': 'not found'})
            return self._send_ranged(audio_path, 'audio/mpeg')
        m_img = re.fullmatch(r'/img/([a-z0-9_-]+\.(jpg|jpeg|png|webp|svg))', p)
        if m_img:
            img_path = os.path.join(WEB_DIR, 'img', m_img.group(1))
            if not os.path.isfile(img_path):
                return self._send(404, {'error': 'image not found'})
            ext = m_img.group(2)
            ctype = {'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'png': 'image/png',
                     'webp': 'image/webp', 'svg': 'image/svg+xml'}[ext]
            with open(img_path, 'rb') as f:
                return self._send(200, f.read(), ctype, {
                    'Cache-Control': 'public, max-age=604800',
                    'Cross-Origin-Resource-Policy': 'same-origin',
                })
        if ON_DEVICE_ONLY and p in SERVER_VOICE_PAGES and not (billing.stripe_enabled() and p in ('/pricing', '/checkout')):
            return self._send(302, {'redirect': '/'}, extra={'Location': '/', 'Cache-Control': 'no-cache'})
        if p == '/api/episodes':
            return self._send(200, {'episodes': _episodes.list() if _episodes else []}, extra={'Cache-Control': 'no-cache'})
        if p == '/shows/feed.xml':
            return self._send(200, _episodes.rss(self._base()) if _episodes else '', 'application/rss+xml; charset=utf-8',
                              {'Cache-Control': 'public, max-age=600'})
        m = re.fullmatch(r'/episodes/([a-z0-9-]+)/([a-z0-9.]+)', p)
        if m:
            found = _episodes.file(m.group(1), m.group(2)) if _episodes else None
            return self._send_ranged(*found) if found else self._send(404, {'error': 'not found'})
        m = re.fullmatch(r'/shows/([a-z0-9-]+)', p)
        if m:
            return self._show_page(m.group(1))
        if p == '/shows':
            return self._show_page()
        if p == '/voxa-pokka.zip':
            import zipfile
            package = io.BytesIO()
            with zipfile.ZipFile(package, 'w', zipfile.ZIP_DEFLATED) as archive:
                for asset in ('Voxa Speak.command', 'private_voice.py', 'models.json',
                              'local.py', 'local.js', 'index.html', 'panel.js', 'README.md'):
                    archive.write(os.path.join(WEB_DIR, 'pokka', asset), 'Voxa Speak/' + asset)
            return self._send(200, package.getvalue(), 'application/zip',
                              {'Content-Disposition': 'attachment; filename="Voxa-Speak.zip"'})
        if p in WEB_PAGES:
            name = WEB_PAGES[p]
            with open(os.path.join(WEB_DIR, name), encoding='utf-8') as f:
                page = f.read()
            for key, value in web_values().items():
                page = page.replace('{{' + key + '}}', value)
            if p == '/music' and os.getenv('VOXA_INLINE_STUDIO') == '1':
                # Keep the private preview usable when subresource requests time out.
                def asset(filename):
                    with open(os.path.join(WEB_DIR, filename), encoding='utf-8') as source:
                        return source.read()
                page = re.sub(r'<link [^>]*https://fonts[^>]*>', '', page)
                page = re.sub(r'<link rel="stylesheet" href="/voxa.css[^"]*">',
                              lambda _: '<style>' + asset('voxa.css') + '</style>', page)
                script = asset('music.js')
                for module in ('suno.js', 'music-logic.js', 'forge-library.js'):
                    ref = re.escape(module)
                    script = re.sub(r"import [^;]+ from '[./]*" + ref + r"';",
                                    lambda _: asset(module), script)
                page = re.sub(r'<script type="module" src="/music.js[^"]*"></script>',
                              lambda _: '<script type="module">' + script + '</script>', page)
            ctype = {'.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
                     '.webmanifest': 'application/manifest+json'}.get(
                os.path.splitext(name)[1], 'text/html; charset=utf-8')
            # Isolated so on-device voices get WebAssembly threads (all but PLAIN_PAGES).
            extra = {**({} if p in PLAIN_PAGES else ISOLATION), 'Cache-Control': 'no-cache'}
            if p == '/' and not self._visitor():
                extra['Set-Cookie'] = self._new_visitor_cookie()
            if ctype.startswith('text/html'):
                self._count_view(p)
            return self._send(200, page, ctype, extra)
        if p == '/api/stats':
            return self._stats()
        if p == '/api/auth/me':
            who = self._identity()
            bal = get_credits().balance(who.user) if who.user else {'total': 0, 'monthly': 0, 'pack': 0}
            return self._send(200, {
                'signed_in': bool(who.user),
                'user': who.user,
                'email': who.email,
                'tier': who.plan_tier,
                'has_portal': bool(who.stripe_customer or who.customer),
                'credits': bal,
            }, extra={'Cache-Control': 'no-store'})
        if p == '/api/quota':
            who = self._identity()
            status = _quota.status(who) if _quota else None
            account = {'email': who.email, 'tier': who.tier} if who.user else None
            return self._send(200, {'quota': status, 'account': account},
                              extra={'Cache-Control': 'no-store'})
        if p == '/api/config':
            auth = {'url': SUPABASE_URL, 'anon_key': SUPABASE_ANON_KEY} if _auth else None
            prov = 'stripe' if billing.stripe_enabled() else (billing.provider(SUPABASE_URL) if _auth else None)
            if prov == 'stripe':
                paying = {'provider': 'stripe', 'price_label': billing.PRICE_LABEL,
                          'plans': [k for k, v in billing.stripe_price_map().items() if v],
                          'sandbox': billing.sandbox()}
            elif prov == 'paddle':
                paying = {'price_label': billing.PRICE_LABEL, 'paddle': {
                    'token': billing.PADDLE_CLIENT_TOKEN, 'environment': 'sandbox' if billing.sandbox() else 'production'}}
            else:
                paying = None
            pods = {'daily': podcast_limits(), 'minutes': sorted(podcast.LENGTHS),
                    'max_minutes': {**PODCAST_MAX_MINUTES, 'guest': PODCAST_MAX_MINUTES['free']},
                    'tones': list(podcast.TONES), 'max_text': podcast.MAX_SOURCE} if podcast.enabled() else None
            music_cfg = {'enabled': True, 'gpu_connected': bool(music.ACE_URL),
                         'auth_required': bool(billing.stripe_enabled() or _auth),
                         'stems': list(music.ALL_STEMS), 'vocal_presets': music.VOCAL_PRESETS,
                         'soundtrack_presets': music.SOUNDTRACK_PRESETS,
                         'credit_costs': credits_store.TASK_CREDIT_COSTS}
            if ON_DEVICE_ONLY:
                return self._send(200, {'auth': None, 'limits': {}, 'tiers': TIERS, 'billing': paying,
                                        'podcast': None, 'music': music_cfg, 'on_device_only': True})
            return self._send(200, {'auth': auth, 'limits': tier_limits(), 'tiers': TIERS,
                                    'billing': paying, 'podcast': pods, 'music': music_cfg, 'on_device_only': False})
        if p == '/api/benchmark/live':
            return self._send(200, get_dpr100().summary(), extra={'Cache-Control': 'no-cache'})
        if p == '/api/music/config':
            return self._send(200, {
                'enabled': True,
                'gpu_connected': bool(music.ACE_URL),
                'auth_required': bool(billing.stripe_enabled() or _auth),
                'stems': list(music.ALL_STEMS),
                'vocal_presets': music.VOCAL_PRESETS,
                'soundtrack_presets': music.SOUNDTRACK_PRESETS,
                'credit_costs': credits_store.TASK_CREDIT_COSTS,
                'welcome_credits': credits_store.WELCOME_CREDITS,
            }, extra={'Cache-Control': 'no-store'})
        if p == '/api/music/credits':
            who = self._identity()
            require_auth = bool(billing.stripe_enabled() or _auth)
            uid = who.user or (None if require_auth else f'guest:{who.visitor or who.ip}')
            ledger = get_credits()
            if uid:
                ledger.ensure_welcome(uid)
            bal = ledger.balance(uid, include_history=True) if uid else {'total': 0, 'monthly': 0, 'pack': 0, 'welcome_claimed': False}
            return self._send(200, {
                'credits': bal,
                'tier': who.plan_tier,
                'email': who.email,
                'has_portal': bool(who.stripe_customer or who.customer),
                'signed_in': bool(who.user),
                'auth_enabled': require_auth,
            }, extra={'Cache-Control': 'no-store'})
        if p.startswith('/api/music/job/'):
            jid = p.rsplit('/', 1)[-1]
            job = get_music().public_job(jid)
            if job is None:
                return self._send(404, {'error': 'music job not found'})
            return self._send(200, job, extra={'Cache-Control': 'no-store'})
        if p.startswith('/api/music/audio/'):
            key = p[len('/api/music/audio/'):]
            data, ctype = get_music().get_audio(key)
            if data is None:
                return self._send(404, {'error': 'music audio not found or expired'})
            qs = parse_qs(urlparse(self.path).query)
            fmt = (qs.get('format') or [''])[0].strip().lower()
            dl_flag = (qs.get('download') or [''])[0] in ('1', 'true', 'yes') or bool(fmt)
            raw_name = (qs.get('name') or [f'voxa-music-{key[:12]}'])[0]
            clean_name = re.sub(r'[^a-zA-Z0-9._-]+', '_', raw_name).strip('._') or f'voxa-music-{key[:12]}'
            ext = 'zip' if ctype == 'application/zip' else 'wav'
            if fmt and ctype == 'audio/wav':
                try:
                    data, ctype, ext = music.transcode_audio(data, fmt)
                except music.MusicError as e:
                    return self._send(e.status, {'error': e.message})
            disp = 'attachment' if dl_flag else 'inline'
            return self._send(200, data, ctype, {
                'Content-Disposition': f'{disp}; filename="{clean_name}.{ext}"',
                'Cache-Control': 'private, max-age=3600',
            })
        if p.startswith('/api/podcast/script/'):
            if not podcast.enabled():
                return self._send(404, {'error': 'podcasts are not set up'})
            job = _scripts.get(p.rsplit('/', 1)[-1], self._owner(self._identity()))
            if job is None:
                return self._send(404, {'error': 'script not found; the server may have restarted'})
            return self._send(200, job.to_json(), extra={'Cache-Control': 'no-store'})
        if p.startswith('/api/jobs/'):
            job = _jobs.get(p.rsplit('/', 1)[-1])
            if job is None:
                return self._send(404, {'error': 'job not found; the server may have restarted'})
            return self._send(200, job_json(job), extra={'Cache-Control': 'no-store'})
        # Download endpoint: lets iOS Safari fetch the file directly, which is the only way
        # its share sheet offers "Save to Files" for generated audio.
        if p.startswith('/api/audio/'):
            key = p.rsplit('/', 1)[-1]
            audio = _cache.get(key)
            if audio is None:
                return self._send(404, {'error': 'audio not found or expired from cache'})
            return self._send(200, audio, 'audio/wav', {
                'Content-Disposition': f'attachment; filename="voxa-{key[:8]}.wav"',
                'Cache-Control': 'private, max-age=3600',
            })
        if p.startswith('/api/preview/'):
            if ON_DEVICE_ONLY:
                return self._send(403, {'error': STUDIO_OFF})
            return self._send_preview(p.rsplit('/', 1)[-1])
        if p == '/health':
            return self._send(200, {
                'ok': True,
                'model_loaded': _shared_model is not None,
                'pipelines': list(_pipelines),
                'cached': len(_cache),
                'cache_mb': round(_cache.nbytes / 1048576, 1),
            })
        if p == '/api/languages':
            return self._send(200, {'languages': shown_languages()})
        if p == '/api/voices':
            catalogue = {lang: [{**{k: VOICE_BY_ID[vid][k] for k in ('id', 'name', 'description', 'gender', 'signature')},
                                 # Kokoro's own voice id (af_heart), shown beside the voice; blends have none
                                 **({'source': VOICE_BY_ID[vid]['source']} if isinstance(VOICE_BY_ID[vid]['source'], str) else {})}
                                for vid in ids]
                         for lang, ids in VOICES.items()}
            voices = VOICES
            if ON_DEVICE_ONLY:
                voices, catalogue = {}, {}
            return self._send(200, {'voices': voices, 'catalogue': catalogue, 'lite': LITE,
                                    'phonon_version': PHONON_VERSION,
                                    'languages': shown_languages()})
        return self._send(404, {'error': 'not found'})

    # --- The API for AI agents (agentapi.py): REST under /v1/, MCP at /mcp -----------------
    def _agent(self, method):
        """Serve /v1/* and /mcp. They need an API key, not the site's sign-in, and work when
        the site is on-device only."""
        u = urlparse(self.path)
        if _agent_api is None:
            return self._send(503, {'error': 'The Voxa API is not set up on this server.'})
        qs = parse_qs(u.query)
        auth = self.headers.get('Authorization', '')
        key = auth[7:].strip() if auth.startswith('Bearer ') else (qs.get('key') or [''])[0]
        host = self.headers.get('X-Forwarded-Host') or self.headers.get('Host') or f'localhost:{PORT}'
        proto = self.headers.get('X-Forwarded-Proto') or ('http' if host.startswith(('localhost', '127.')) else 'https')
        base = f'{proto}://{host}'
        body = None
        if method in ('POST', 'PATCH'):
            n = int(self.headers.get('Content-Length') or 0)
            if n > MAX_AGENT_BODY:
                return self._send(413, {'error': 'The request is too large.'})
            raw = self.rfile.read(n) if n else b''
            try:
                body = json.loads(raw or b'{}')
            except (ValueError, UnicodeDecodeError):
                if u.path == '/mcp':
                    return self._send(400, {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}})
                return self._send(400, {'error': 'The body must be JSON.'})
        if u.path == '/mcp':
            if method != 'POST':
                return self._send(405, {'error': 'POST JSON-RPC messages to /mcp.'}, extra={'Allow': 'POST'})
            if isinstance(body, list):
                out = [r for r in (_agent_api.mcp(m, key, base) for m in body) if r is not None]
                return self._send(200, out) if out else self._send(202, b'')
            out = _agent_api.mcp(body, key, base)
            return self._send(200, out) if out is not None else self._send(202, b'')
        try:
            if not isinstance(body, (dict, type(None))):
                raise agentapi.ApiError(400, 'The body must be a JSON object.')
            status, out, ctype, extra = _agent_api.rest(method, u.path, qs, body or {}, key, base)
        except agentapi.ApiError as e:
            extra = {'WWW-Authenticate': 'Bearer'} if e.status == 401 else None
            return self._send(e.status, {'error': e.message}, extra=extra)
        return self._send(status, out, ctype or 'application/json', extra)

    def do_DELETE(self):
        if urlparse(self.path).path.startswith('/api/episodes/'):
            return self._episode_write('DELETE')
        if self.path.startswith('/v1/'):
            try:
                return self._agent('DELETE')
            except Exception:
                log.exception('DELETE %s failed', self.path)
                return self._send(500, {'error': 'internal server error'})
        self._send(405, {'error': 'method not allowed'})

    def do_PATCH(self):
        if self.path.startswith('/v1/'):
            try:
                return self._agent('PATCH')
            except Exception:
                log.exception('PATCH %s failed', self.path)
                return self._send(500, {'error': 'internal server error'})
        self._send(405, {'error': 'method not allowed'})

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type, Authorization, Mcp-Session-Id, Mcp-Protocol-Version')
        self.send_header('Access-Control-Allow-Methods', 'GET,POST,PUT,PATCH,DELETE,OPTIONS')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def _billing(self, p):
        """Upgrade, buy credit packs, manage plan, and Stripe/Paddle webhooks."""
        if not (billing.stripe_enabled() or (_auth and billing.enabled(SUPABASE_URL))):
            return self._send(404, {'error': 'payments are not set up'})
        if p == '/api/billing/webhook':
            n = int(self.headers.get('Content-Length') or 0)
            if n > 256 * 1024:
                self.close_connection = True
                return self._send(413, {'error': 'too large'})
            payload = self.rfile.read(n)
            stripe_sig = self.headers.get('Stripe-Signature')
            if stripe_sig is not None or billing.stripe_enabled():
                try:
                    event = billing.verify_stripe(payload, stripe_sig)
                except (billing.BadSignature, ValueError) as e:
                    log.warning('rejected Stripe webhook: %s', e)
                    return self._send(400, {'error': 'bad signature'})
                try:
                    result = billing.handle_stripe_event(event, SUPABASE_URL, credit_ledger=get_credits())
                except Exception:
                    log.exception('Stripe event %s failed', event.get('id'))
                    return self._send(500, {'error': 'could not apply the event'})
                log.info('Stripe %s %s: %s', event.get('type'), event.get('id'), result)
                return self._send(200, {'received': True, 'result': result})
            try:
                event = billing.verify(payload, self.headers.get('Paddle-Signature'))
            except (billing.BadSignature, ValueError) as e:
                log.warning('rejected Paddle webhook: %s', e)
                return self._send(400, {'error': 'bad signature'})
            try:
                result = billing.handle_event(event, SUPABASE_URL)
            except Exception:
                # A non-2xx makes Paddle retry the event later, which is what we want here.
                log.exception('Paddle event %s failed', event.get('event_id'))
                return self._send(500, {'error': 'could not apply the event'})
            log.info('Paddle %s %s: %s', event.get('event_type'), event.get('event_id'), result)
            return self._send(200, {'received': True})
        who = self._identity()
        if not who.user:
            return self._send(401, {'error': 'Sign in first.'})
        origin = PUBLIC_URL or f"{self.headers.get('X-Forwarded-Proto', 'http')}://{self.headers.get('Host', 'localhost')}"
        try:
            if p == '/api/billing/checkout':
                body = self._small_json()
                plan_key = str(body.get('plan') or 'studio_monthly')
                if plan_key != 'pack_micro' and who.tier == 'paid' and (
                    plan_key != 'producer_monthly' or who.plan_tier == 'producer'
                ):
                    return self._send(409, {'error': 'This account already has this paid plan.'})
                ret = origin + ('/music' if billing.stripe_enabled() else '/')
                return self._send(200, {'checkout': billing.checkout(who, ret, plan_key=plan_key)})
            if p == '/api/billing/portal':
                if not (who.stripe_customer or who.customer):
                    return self._send(409, {'error': 'There is no subscription on this account yet.'})
                return self._send(200, {'url': billing.portal_url(who, origin + '/pricing')})
        except billing.BillingError as e:
            return self._send(502, {'error': str(e)})
        return self._send(404, {'error': 'not found'})

    def _local_auth(self, p):
        """Built-in SQLite email+password sign-in (used only for paid Music Studio & Stripe)."""
        if p == '/api/auth/logout':
            return self._send(200, {'ok': True}, extra={'Set-Cookie': self._session_cookie_header(None)})
        body = self._small_json()
        email, password = body.get('email'), body.get('password')
        ledger = get_credits()
        try:
            if p == '/api/auth/register':
                user = ledger.register_user(email, password)
            elif p == '/api/auth/login':
                user = ledger.authenticate_user(email, password)
            else:
                return self._send(404, {'error': 'not found'})
        except ValueError as e:
            return self._send(400 if p == '/api/auth/register' else 401, {'error': str(e)})
        tok = credits_store.sign_session(user['id'], self._session_secret())
        bal = ledger.balance(user['id'])
        return self._send(200, {
            'signed_in': True,
            'user': user['id'],
            'email': user['email'],
            'tier': user['tier'],
            'credits': bal,
        }, extra={'Set-Cookie': self._session_cookie_header(tok), 'Cache-Control': 'no-store'})

    def _music_post(self, p):
        """Handle /api/music/* POST endpoints (compile, draft, analyze, submit, convert)."""
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            return self._send(400, {'error': 'bad Content-Length'})
        if n > MAX_MUSIC_BODY:
            self.close_connection = True
            return self._send(413, {'error': 'audio upload too large (max 36 MB)'})
        if p == '/api/music/convert':
            qs = parse_qs(urlparse(self.path).query)
            fmt = (qs.get('format') or ['mp3'])[0].strip().lower()
            raw_name = (qs.get('name') or ['voxa-track'])[0]
            clean_name = re.sub(r'[^a-zA-Z0-9._-]+', '_', raw_name).strip('._') or 'voxa-track'
            wav_bytes = self.rfile.read(n) if n > 0 else b''
            if not wav_bytes:
                return self._send(400, {'error': 'empty audio payload'})
            try:
                out, ctype, ext = music.transcode_audio(wav_bytes, fmt)
            except music.MusicError as e:
                return self._send(e.status, {'error': e.message})
            return self._send(200, out, ctype, {
                'Content-Disposition': f'attachment; filename="{clean_name}.{ext}"',
                'Cache-Control': 'no-store',
            })
        try:
            body = json.loads(self.rfile.read(n) or b'{}')
        except (ValueError, UnicodeDecodeError) as e:
            return self._send(400, {'error': f'bad json: {e}'})

        try:
            if p == '/api/music/compile':
                compiled = music.compile_song_request(body)
                if credits_store.unlimited_tester(self._identity().user):
                    compiled['credit_cost'] = 0
                return self._send(200, compiled)
            if p == '/api/music/draft':
                bp = music.draft_song_blueprint(
                    body.get('idea') or body.get('query'),
                    instrumental=bool(body.get('instrumental', False)),
                    vocal_language=body.get('vocal_language', 'en'),
                    style_hint=body.get('style_hint', ''),
                )
                return self._send(200, bp)
            if p == '/api/music/analyze':
                info = music.analyze_audio_track(
                    audio_b64=body.get('src_audio_b64'),
                    filename=body.get('filename', ''),
                )
                return self._send(200, info)
            if p == '/api/music/submit':
                who = self._identity()
                if (billing.stripe_enabled() or _auth) and not who.user:
                    return self._send(401, {'error': 'Sign in to generate music (includes 4 free Welcome Credits).'})
                uid = who.user or f'guest:{who.visitor or who.ip}'
                ledger = get_credits()
                ledger.ensure_welcome(uid)
                compiled = music.compile_song_request(body)
                # Only the authenticated account can qualify, never a request field.
                charge = not credits_store.unlimited_tester(who.user)
                job, bal = get_music().submit(uid, compiled, charge_credits=charge)
                return self._send(202, {'job': job, 'credits': bal, 'compiled': {
                    'checkpoint': compiled['routing']['checkpoint'],
                    'extracted': compiled['extracted'],
                    'warnings': compiled['warnings'],
                    'credit_cost': job['credit_cost'],
                }})
        except credits_store.InsufficientCredits as e:
            return self._send(402, {'error': str(e), 'needed': e.needed, 'available': e.available})
        except music.MusicError as e:
            return self._send(e.status, {'error': e.message})
        return self._send(404, {'error': 'not found'})

    @staticmethod
    def _owner(who):
        return f'u:{who.user}' if who.user else f'v:{who.visitor}' if who.visitor else f'a:{who.ip}'

    def _podcast_script(self):
        """Start writing a podcast script from a document's text; the page polls for it."""
        if not podcast.enabled():
            return self._send(404, {'error': 'podcasts are not set up'})
        who = self._identity()
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            raise BadRequest('bad Content-Length')
        if n > MAX_PODCAST_BODY:
            self.close_connection = True
            raise BadRequest('The document is too long. Try fewer pages.')
        try:
            req = podcast.parse_request(json.loads(self.rfile.read(n) or b'{}'))
        except (ValueError, UnicodeDecodeError) as e:  # podcast.BadRequest is a ValueError
            raise BadRequest(str(e) if isinstance(e, podcast.BadRequest) else f'bad json: {e}')
        if _auth and not who.user:
            raise SignInRequired('make podcasts')
        limits = podcast_limits()
        if not limits.get(who.tier):
            return self._send(403, {'error': f'Podcasts are part of {TIERS["paid"]}.'})
        longest = PODCAST_MAX_MINUTES.get(who.tier, PODCAST_MAX_MINUTES['free'])
        if req['minutes'] > longest:
            return self._send(403, {'error': f'{TIERS.get(who.tier, TIERS["free"])} episodes are up to '
                                             f'{longest} minutes. {TIERS["paid"]} goes up to '
                                             f'{PODCAST_MAX_MINUTES["paid"]}.'})
        try:
            refund = _podcast_quota.charge(who, 1) if _podcast_quota else (lambda: None)
        except QuotaExceeded as e:
            hours = max(1, round((e.status['resets_at'] - time.time()) / 3600))
            word = 'script' if e.status['limit'] == 1 else 'scripts'
            return self._send(429, {'error': f'You have made your {e.status["limit"]} podcast {word} '
                                             f'for today. More in about {hours} h (midnight UTC).'},
                              extra={'Retry-After': str(hours * 3600)})
        try:
            job = _scripts.submit(req, self._owner(who), refund)
        except podcast.Busy:
            refund()
            raise Busy()
        log.info('podcast script %s: %s chars, %s min, %s', job.id, len(req['text']),
                 req['minutes'], req['lang'])
        return self._send(202, job.to_json())

    def _post(self):
        p = urlparse(self.path).path
        if p == '/api/library':
            import forge_library
            return forge_library.serve(self, DATA_DIR)
        if p.startswith('/api/suno/'):
            import suno
            return suno.serve(self, p.removeprefix('/api/suno/'))
        if p.startswith('/v1/') or p == '/mcp':
            return self._agent('POST')
        if p == '/api/hit':   # "audio made" on a page: the event's name only, never any text
            body = self._small_json()
            if _analytics is not None:
                _analytics.event(str(body.get('e', ''))[:20], self._client_ip(), self.headers.get('User-Agent'))
            return self._send(204, b'')
        if p.startswith('/api/auth/'):
            return self._local_auth(p)
        if p == '/api/benchmark/audit':
            raw_len = int(self.headers.get('Content-Length') or 0)
            if raw_len <= 0 or raw_len > MAX_MUSIC_BODY:
                raise BadRequest('Upload must be between 1 byte and 36 MB')
            raw_body = self.rfile.read(raw_len)
            try:
                body = json.loads(raw_body.decode('utf-8'))
            except Exception:
                raise BadRequest('Expected JSON payload with base64 audio files')
            items = body.get('files') or []
            if not isinstance(items, list) or not items:
                raise BadRequest('Provide at least one audio file or .zip stems pack')
            files_map = {}
            for idx, item in enumerate(items[:8]):
                fname = str(item.get('name') or f'track_{idx + 1}.wav')
                b64 = item.get('data_b64') or ''
                if ',' in b64:
                    b64 = b64.split(',', 1)[1]
                try:
                    files_map[fname] = base64.b64decode(b64)
                except Exception:
                    raise BadRequest(f'Invalid base64 audio for {fname}')
            tbpm = body.get('target_bpm')
            tbpm_f = float(tbpm) if tbpm not in (None, '') else None
            tkey = str(body.get('target_key') or '').strip() or None
            try:
                report = dpr100_audit.audit_audio_payload(files_map, target_bpm=tbpm_f, target_key=tkey)
            except ValueError as e:
                raise BadRequest(str(e))
            submitted_live = False
            if body.get('submit_live', True):
                known = str(body.get('model_id') or '').strip()
                mid = known if (known and known != 'auto') else f"detected:{report['fingerprint']['top_model_id']}"
                try:
                    d = report['diagnostics']
                    get_dpr100().record({
                        'source': 'web_audit',
                        'model_id': mid.replace(':', '_'),
                        'genre_id': str(body.get('genre_id') or report['mode']),
                        'cond_score': report['dpr100_score'],
                        'kagn_score': report['dpr100_key_agnostic'],
                        'grade': report['grade'],
                        'bpm': d.get('measured_bpm'),
                        'target_bpm': tbpm_f,
                        'allan_bpm': d.get('allan_dev_bpm'),
                        'keyscale': d.get('detected_key'),
                        'target_key': tkey,
                        'true_peak_dbtp': d.get('true_peak_dbtp'),
                        'lufs': d.get('integrated_lufs'),
                        'sub_corr': d.get('sub_stereo_corr'),
                        'native_multitrack': report['native_multitrack'],
                        'clipped': d.get('clipped', False),
                    })
                    submitted_live = True
                except Exception:
                    log.debug('Failed to record web_audit telemetry', exc_info=True)
            report['submitted_live'] = submitted_live
            return self._send(200, report)
        if p == '/api/benchmark/submit':
            body = self._small_json()
            try:
                saved = get_dpr100().record(body)
            except (ValueError, KeyError, TypeError) as e:
                raise BadRequest(str(e))
            return self._send(201, saved)
        if p.startswith('/api/music/'):
            return self._music_post(p)
        if ON_DEVICE_ONLY and (p in ('/api/jobs', '/api/tts') or p.startswith('/api/podcast/')):
            return self._send(403, {'error': STUDIO_OFF})
        if p.startswith('/api/billing/'):
            return self._billing(p)
        if p == '/api/podcast/script':
            return self._podcast_script()
        if p == '/api/jobs':
            job, who = self._submit()
            out = job_json(job)
            if _quota:
                out['quota'] = _quota.status(who)
            return self._send(200 if job.status == 'done' else 202, out)
        if p == '/api/tts':
            # Synchronous form for scripts and API callers: same queue, waits for the result.
            job, _ = self._submit()
            if not job.done.wait(SYNC_TIMEOUT):
                return self._send(504, {
                    'error': 'still generating; poll the job instead',
                    'job': job_json(job),
                })
            if job.status == 'error':
                return self._send(500, {'error': job.error})
            return self._send_audio(job)
        return self._send(404, {'error': 'not found'})


def main():
    global _auth, _quota, _podcast_quota, _jobs, _agent_api, _analytics, _episodes
    if SUPABASE_URL and SUPABASE_ANON_KEY:
        _auth = TokenVerifier(SUPABASE_URL, SUPABASE_JWT_SECRET)
        log.info('sign-in enabled via %s', SUPABASE_URL)
    _quota = open_quota()
    log.info('daily characters per tier (0 = no limit): %s', _quota.limits)
    if podcast.enabled():
        _podcast_quota = open_quota(podcast_limits(), 'podcast_usage')
        log.info('podcasts on (%s); scripts per day per tier: %s', podcast.MODEL, _podcast_quota.limits)
    if GPU_URL and GPU_TOKEN:
        _jobs = JobRouter(_jobs, JobQueue(generate_remote, workers=GPU_WORKERS, name='gpu'))
        log.info('paid jobs go to the GPU service at %s', GPU_URL)
    _jobs.start()
    _agent_api = agentapi.Api(sys.modules[__name__])
    _analytics = analytics.Analytics(DATA_DIR)
    _episodes = episodes.Episodes(DATA_DIR)
    log.info('visitor counter: %s', os.path.join(DATA_DIR, 'analytics'))
    log.info('agent API (/v1, /mcp): %s', f'{len(_agent_api.keys.by_hash)} key(s)' if _agent_api.enabled else 'no keys set (VOXA_API_KEYS)')
    try:
        get_pipeline('a')  # warm English
    except Exception as e:
        log.warning('warmup failed: %s', e)
    srv = ThreadingHTTPServer(('0.0.0.0', PORT), Handler)
    srv.daemon_threads = True
    log.info('Voxa listening on :%s', PORT)
    srv.serve_forever()


if __name__ == '__main__':
    main()
