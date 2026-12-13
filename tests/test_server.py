"""Server tests that run without torch or the model: generation is stubbed out.

    python -m unittest discover -s tests
"""
import base64
import hashlib
import hmac
import io
import json
import re
import os
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
import wave
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import server  # noqa: E402


def make_wav(seconds=0.1, rate=24000):
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b'\x01\x00' * int(seconds * rate))
    return buf.getvalue()


class FakeGenerator:
    def __init__(self):
        self.calls = []
        self.gate = threading.Event()
        self.gate.set()
        self.fail = False

    def __call__(self, job):
        self.calls.append(job)
        job.progress = 0.5
        self.gate.wait(10)
        if self.fail:
            raise RuntimeError('boom: /secret/internal/path')
        return make_wav()


class ParseRequestTest(unittest.TestCase):
    def ok(self, **body):
        return server.parse_request(body)

    def bad(self, body, fragment):
        with self.assertRaises(server.BadRequest) as cm:
            server.parse_request(body)
        self.assertIn(fragment, str(cm.exception))

    def test_defaults_voice_and_speed(self):
        self.assertEqual(self.ok(text=' hi '), ('hi', 'a', 'harper', 1.0))
        self.assertEqual(self.ok(text='hola', lang='e', voice=None, speed=None),
                         ('hola', 'e', 'lucia', 1.0))

    def test_every_language_has_a_default_voice(self):
        for lang in server.LANG_LABELS:
            self.assertEqual(self.ok(text='x', lang=lang)[2], server.VOICES[lang][0])

    def test_rejects_bad_text(self):
        self.bad({'text': '   '}, 'empty')
        self.bad({'text': 123}, 'string')
        self.bad({}, 'string')
        self.bad({'text': 'a' * (server.MAX_TEXT + 1)}, 'longer')
        self.bad(['not', 'an', 'object'], 'JSON object')

    def test_accepts_kokoro_ids_from_older_callers(self):
        self.assertEqual(self.ok(text='x', voice='af_bella')[2], 'sienna')
        self.assertEqual(self.ok(text='x', lang='b', voice='bf_emma')[2], 'eleanor')

    def test_rejects_unknown_language_and_voice(self):
        self.bad({'text': 'x', 'lang': 'xx'}, 'unsupported language')
        self.bad({'text': 'x', 'voice': 'nope'}, 'not available')
        self.bad({'text': 'x', 'lang': 'f', 'voice': 'am_adam'}, 'not available for French')

    def test_speed_is_bounded(self):
        # 0.01 used to OOM-kill the machine; 50 crashed the request.
        for s in (0.01, 0.49, 2.01, 50, -5, 0, float('inf'), float('nan'), 'fast', True, [1]):
            with self.subTest(speed=s):
                self.bad({'text': 'x', 'speed': s}, 'speed')
        self.assertEqual(self.ok(text='x', speed='0.9')[3], 0.9)
        self.assertEqual(self.ok(text='x', speed=2)[3], 2.0)


class CatalogueTest(unittest.TestCase):
    def test_covers_every_kokoro_voice_once(self):
        singles = [v['source'] for v in server.CATALOGUE if isinstance(v['source'], str)]
        self.assertEqual(len(singles), 54)
        self.assertEqual(len(set(singles)), 54)

    def test_every_language_has_voices_and_a_default(self):
        for lang in server.LANG_LABELS:
            self.assertTrue(server.VOICES[lang], lang)
        self.assertEqual(server.VOICES['a'][0], 'harper')
        self.assertEqual(server.VOICES['b'][0], 'eleanor')

    def test_signature_blends(self):
        aurora = server.VOICE_BY_ID['aurora']
        self.assertEqual(aurora['source'], {'af_heart': 0.6, 'af_bella': 0.4})
        self.assertIn('signature', aurora['description'])

    def test_bad_catalogues_are_rejected(self):
        import tempfile
        good = {'id': 'x', 'name': 'X', 'lang': 'a', 'gender': 'female', 'accent': 'American',
                'grade': 'A', 'source': 'af_heart'}
        cases = {
            'duplicate': [good, dict(good)],
            'another language': [dict(good, source={'af_heart': 0.5, 'bf_emma': 0.5})],
            'add up to 1': [dict(good, source={'af_heart': 0.5, 'af_bella': 0.4})],
            'unknown language': [dict(good, lang='xx')],
        }
        for message, voices in cases.items():
            with self.subTest(message), tempfile.NamedTemporaryFile('w', suffix='.json') as f:
                json.dump({'voices': voices}, f)
                f.flush()
                with self.assertRaisesRegex(ValueError, message):
                    server.load_catalogue(f.name)


class AudioCacheTest(unittest.TestCase):
    def test_bounded_by_bytes_lru(self):
        c = server.AudioCache(100)
        c.put('a', b'x' * 40)
        c.put('b', b'x' * 40)
        c.get('a')  # a is now most recent
        c.put('c', b'x' * 40)
        self.assertIsNone(c.get('b'))
        self.assertIsNotNone(c.get('a'))
        self.assertIsNotNone(c.get('c'))
        self.assertLessEqual(c.nbytes, 100)

    def test_oversized_item_is_not_cached(self):
        c = server.AudioCache(10)
        c.put('big', b'x' * 11)
        self.assertEqual(len(c), 0)

    def test_replacing_a_key_keeps_byte_count_right(self):
        c = server.AudioCache(100)
        c.put('a', b'x' * 30)
        c.put('a', b'x' * 50)
        self.assertEqual(c.nbytes, 50)


class QuotaTest(unittest.TestCase):
    def setUp(self):
        self.q = server.Quota(':memory:', {'guest': 100, 'free': 400, 'paid': 0})

    @staticmethod
    def guest(visitor='v1', ip='ip1'):
        return server.Identity(ip, visitor=visitor)

    def test_charge_until_exhausted(self):
        self.q.charge(self.guest(), 60)
        self.assertEqual(self.q.status(self.guest())['remaining'], 40)
        with self.assertRaises(server.QuotaExceeded) as cm:
            self.q.charge(self.guest(), 41)
        self.assertIn('40 of 100', str(cm.exception))
        self.q.charge(self.guest(), 40)
        self.assertEqual(self.q.status(self.guest())['remaining'], 0)

    def test_refund(self):
        refund = self.q.charge(self.guest(), 70)
        refund()
        self.assertEqual(self.q.status(self.guest())['remaining'], 100)
        refund()  # never goes below zero used
        self.assertEqual(self.q.status(self.guest())['used'], 0)

    def test_guests_are_separate_but_share_an_ip_backstop(self):
        for i in range(server.IP_DAILY_FACTOR):
            self.q.charge(self.guest(f'v{i}', 'shared'), 100)
        with self.assertRaises(server.QuotaExceeded):
            self.q.charge(self.guest('another', 'shared'), 1)
        self.q.charge(self.guest('another', 'elsewhere'), 100)

    def test_no_cookie_counts_by_ip(self):
        self.q.charge(server.Identity('ip1'), 100)
        with self.assertRaises(server.QuotaExceeded):
            self.q.charge(server.Identity('ip1'), 1)
        self.q.charge(self.guest('has-cookie', 'ip1'), 1)  # a browser on that IP has its own

    def test_accounts_get_their_tier_and_no_ip_backstop(self):
        for i in range(10):  # ten free accounts behind one office address
            user = server.Identity('office', user=f'u{i}', tier='free')
            self.q.charge(user, 400)
            self.assertEqual(self.q.status(user)['remaining'], 0)
        paid = server.Identity('office', user='rich', tier='paid')
        self.q.charge(paid, 10 ** 6)()
        self.assertEqual(self.q.status(paid), {'tier': 'paid', 'unlimited': True})

    def test_resets_each_day(self):
        days = iter([('2026-10-22', 0), ('2026-10-22', 0), ('2026-10-23', 0)])
        self.q._today = lambda: next(days)
        self.q.charge(self.guest(), 100)
        with self.assertRaises(server.QuotaExceeded):
            self.q.charge(self.guest(), 1)
        self.q.charge(self.guest(), 100)

    def test_zero_limits_disable(self):
        q = server.Quota(':memory:', {'guest': 0, 'free': 0, 'paid': 0})
        self.assertFalse(q.enabled)
        q.charge(self.guest(), 10 ** 9)()

    def test_guests_get_the_free_allowance_until_sign_in_exists(self):
        self.assertIsNone(server._auth)
        self.assertEqual(server.tier_limits()['guest'], server.FREE_DAILY_CHARS)


class JoinWavsTest(unittest.TestCase):
    def test_joins_frames(self):
        joined = server.join_wavs([make_wav(0.1), make_wav(0.2)])
        with wave.open(io.BytesIO(joined)) as w:
            self.assertEqual(w.getnframes(), int(0.1 * 24000) + int(0.2 * 24000))

    def test_empty(self):
        self.assertEqual(server.join_wavs([]), b'')

    def test_mismatch(self):
        with self.assertRaises(ValueError):
            server.join_wavs([make_wav(rate=24000), make_wav(rate=16000)])


class ServerTestCase(unittest.TestCase):
    """A real HTTP server on a free port, with generation stubbed by FakeGenerator."""

    @classmethod
    def setUpClass(cls):
        cls.gen = FakeGenerator()
        server._jobs = server.JobQueue(cls.gen)
        server._jobs.start()
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        cls.httpd.daemon_threads = True
        cls.base = f'http://127.0.0.1:{cls.httpd.server_address[1]}'
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def setUp(self):
        self.gen.gate.set()
        self.gen.fail = False
        server._cache = server.AudioCache(server.MAX_CACHE_BYTES)

    def req(self, path, body=None, raw=None, cookie=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        headers = {'Content-Type': 'application/json'}
        if cookie:
            headers['Cookie'] = cookie
        r = urllib.request.Request(self.base + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def poll(self, job_id):
        for _ in range(100):
            code, _, body = self.req(f'/api/jobs/{job_id}')
            job = json.loads(body)
            if job['status'] in ('done', 'error'):
                return job
            time.sleep(0.05)
        self.fail('job never finished')


class HTTPTest(ServerTestCase):
    def test_page_and_metadata(self):
        code, headers, body = self.req('/')
        self.assertEqual(code, 200)
        self.assertIn(b'/api/jobs', body)
        code, _, body = self.req('/api/voices')
        voices = json.loads(body)
        self.assertEqual(sum(len(v) for v in voices['voices'].values()), 57)
        first = voices['catalogue']['a'][0]
        self.assertEqual((first['id'], first['name']), ('harper', 'Harper'))
        self.assertEqual(first['description'], 'Female · American · Best quality')
        code, _, body = self.req('/health')
        self.assertTrue(json.loads(body)['ok'])

    def test_job_flow_then_cache_hit(self):
        code, _, body = self.req('/api/jobs', {'text': 'job flow', 'speed': 0.9})
        self.assertIn(code, (200, 202))  # 200 if the stub finishes before the reply
        self.assertEqual(json.loads(body)['cache'], 'miss')
        job = self.poll(json.loads(body)['id'])
        self.assertEqual(job['status'], 'done')
        code, headers, audio = self.req(job['audio_url'])
        self.assertEqual(code, 200)
        self.assertTrue(audio.startswith(b'RIFF'))

        calls = len(self.gen.calls)
        code, _, body = self.req('/api/jobs', {'text': 'job flow', 'speed': 0.9})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)['cache'], 'hit')
        self.assertEqual(len(self.gen.calls), calls)

    def test_duplicate_submission_joins_running_job(self):
        self.gen.gate.clear()
        _, _, a = self.req('/api/jobs', {'text': 'double tap'})
        _, _, b = self.req('/api/jobs', {'text': 'double tap'})
        self.assertEqual(json.loads(a)['id'], json.loads(b)['id'])
        self.gen.gate.set()
        self.assertEqual(self.poll(json.loads(a)['id'])['status'], 'done')

    def test_sync_tts(self):
        code, headers, audio = self.req('/api/tts', {'text': 'sync', 'lang': 'z'})
        self.assertEqual(code, 200)
        self.assertEqual(headers['X-Voxa-Cache'], 'miss')
        self.assertTrue(audio.startswith(b'RIFF'))
        code, headers, _ = self.req('/api/tts', {'text': 'sync', 'lang': 'z'})
        self.assertEqual(headers['X-Voxa-Cache'], 'hit')

    def test_generation_failure_is_a_clean_500_without_internals(self):
        self.gen.fail = True
        code, _, body = self.req('/api/tts', {'text': 'will fail'})
        self.assertEqual(code, 500)
        self.assertNotIn(b'secret', body)
        # The worker survives a failed job.
        self.gen.fail = False
        code, _, _ = self.req('/api/tts', {'text': 'after failure'})
        self.assertEqual(code, 200)

    def test_bad_input_is_400_not_a_dropped_connection(self):
        cases = [
            {'text': 'x', 'speed': 'fast'},
            {'text': 'x', 'speed': 0.01},
            {'text': 123},
            {'text': 'x', 'lang': 'xx'},
            {'text': 'x', 'voice': 'nope'},
        ]
        for body in cases:
            for path in ('/api/tts', '/api/jobs'):
                with self.subTest(path=path, body=body):
                    code, _, resp = self.req(path, body)
                    self.assertEqual(code, 400)
                    self.assertIn('error', json.loads(resp))
        code, _, _ = self.req('/api/tts', raw=b'not json')
        self.assertEqual(code, 400)
        code, _, _ = self.req('/api/tts', raw=b'\xff\xfe')
        self.assertEqual(code, 400)

    def test_oversized_body_rejected(self):
        code, _, _ = self.req('/api/tts', raw=b'{"text":"' + b'a' * server.MAX_BODY + b'"}')
        self.assertEqual(code, 400)

    def test_queue_limit_returns_503(self):
        self.gen.gate.clear()
        ids = []
        try:
            for i in range(server.MAX_PENDING):
                code, _, body = self.req('/api/jobs', {'text': f'fill {i}'})
                self.assertEqual(code, 202)
                ids.append(json.loads(body)['id'])
            code, headers, _ = self.req('/api/jobs', {'text': 'one too many'})
            self.assertEqual(code, 503)
            self.assertIn('Retry-After', headers)
            _, _, body = self.req(f'/api/jobs/{ids[-1]}')
            self.assertEqual(json.loads(body)['ahead'], server.MAX_PENDING - 1)
        finally:
            self.gen.gate.set()
        for i in ids:
            self.poll(i)

    def test_unknown_job_and_audio(self):
        self.assertEqual(self.req('/api/jobs/nope')[0], 404)
        self.assertEqual(self.req('/api/audio/nope')[0], 404)
        self.assertEqual(self.req('/nope')[0], 404)


if __name__ == '__main__':
    unittest.main()


class QuotaHTTPTest(ServerTestCase):
    """The free-tier limit, end to end, with a 50-character limit."""

    def setUp(self):
        super().setUp()
        server._quota = server.Quota(':memory:', {'guest': 50, 'free': 50, 'paid': 0})

    def tearDown(self):
        server._quota = None

    def test_quota_page_sets_a_visitor_cookie_once(self):
        _, headers, _ = self.req('/')
        cookie = headers['Set-Cookie'].split(';')[0]
        self.assertRegex(cookie, r'^voxa_id=[0-9a-f]{32}$')
        _, headers, _ = self.req('/', cookie=cookie)
        self.assertNotIn('Set-Cookie', headers)

    def test_quota_charged_reported_and_enforced(self):
        cookie = 'voxa_id=' + 'a' * 32
        code, _, body = self.req('/api/jobs', {'text': 'x' * 30}, cookie=cookie)
        # 200 when the stub finishes before the reply is written; either is correct.
        self.assertIn(code, (200, 202))
        self.assertEqual(json.loads(body)['cache'], 'miss')
        self.assertEqual(json.loads(body)['quota']['remaining'], 20)
        self.poll(json.loads(body)['id'])

        code, headers, body = self.req('/api/jobs', {'text': 'y' * 21}, cookie=cookie)
        self.assertEqual(code, 429)
        self.assertIn('Retry-After', headers)
        self.assertIn('20 of 50', json.loads(body)['error'])

        # Replaying audio that is already cached is free, even with too little left.
        self.req('/api/jobs', {'text': 'z' * 20}, cookie=cookie)
        code, _, body = self.req('/api/jobs', {'text': 'x' * 30}, cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)['cache'], 'hit')

        _, _, body = self.req('/api/quota', cookie=cookie)
        self.assertEqual(json.loads(body)['quota']['remaining'], 0)
        # A different visitor still has a full allowance.
        _, _, body = self.req('/api/quota', cookie='voxa_id=' + 'b' * 32)
        self.assertEqual(json.loads(body)['quota']['remaining'], 50)

    def test_quota_refunded_when_generation_fails(self):
        self.gen.fail = True
        code, _, _ = self.req('/api/tts', {'text': 'q' * 40})
        self.assertEqual(code, 500)
        _, _, body = self.req('/api/quota')
        self.assertEqual(json.loads(body)['quota']['remaining'], 50)

    def test_quota_double_tap_is_charged_once(self):
        self.gen.gate.clear()
        cookie = 'voxa_id=' + 'c' * 32
        _, _, a = self.req('/api/jobs', {'text': 'd' * 30}, cookie=cookie)
        code, _, b = self.req('/api/jobs', {'text': 'd' * 30}, cookie=cookie)
        self.assertEqual(code, 202)
        self.assertEqual(json.loads(a)['id'], json.loads(b)['id'])
        self.gen.gate.set()
        self.poll(json.loads(a)['id'])
        _, _, body = self.req('/api/quota', cookie=cookie)
        self.assertEqual(json.loads(body)['quota']['remaining'], 20)

    def test_quota_cookie_ignored_unless_well_formed(self):
        self.req('/api/tts', {'text': 'e' * 50}, cookie='voxa_id=not-a-real-id')
        # Counted against the IP instead, so a cookie-less request is now out of allowance.
        code, _, _ = self.req('/api/tts', {'text': 'f'})
        self.assertEqual(code, 429)


# --- Sign-in tokens -------------------------------------------------------------------

URL = 'https://example.supabase.co'


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


class Keys:
    """Signing keys made fresh for the tests, in the shapes Supabase uses."""

    def __init__(self):
        from cryptography.hazmat.primitives.asymmetric import ec, rsa
        self.ec = ec.generate_private_key(ec.SECP256R1())
        self.rsa = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        en, rn = self.ec.public_key().public_numbers(), self.rsa.public_key().public_numbers()
        self.jwks = {'keys': [
            {'kid': 'ec1', 'kty': 'EC', 'crv': 'P-256', 'alg': 'ES256',
             'x': b64(en.x.to_bytes(32, 'big')), 'y': b64(en.y.to_bytes(32, 'big'))},
            {'kid': 'rsa1', 'kty': 'RSA', 'alg': 'RS256',
             'n': b64(rn.n.to_bytes(256, 'big')), 'e': b64(rn.e.to_bytes(3, 'big'))},
        ]}

    def token(self, alg='ES256', kid=None, secret=b'shh', **overrides):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec, padding, utils
        claims = {'sub': 'user-1', 'email': 'a@example.com', 'role': 'authenticated',
                  'aud': 'authenticated', 'iss': f'{URL}/auth/v1', 'exp': time.time() + 3600}
        claims.update(overrides)
        claims = {k: v for k, v in claims.items() if v is not None}
        header = {'alg': alg, 'typ': 'JWT'}
        if alg != 'HS256':
            header['kid'] = kid or {'ES256': 'ec1', 'RS256': 'rsa1'}[alg]
        signed = f"{b64(json.dumps(header).encode())}.{b64(json.dumps(claims).encode())}"
        if alg == 'HS256':
            sig = hmac.new(secret, signed.encode(), hashlib.sha256).digest()
        elif alg == 'ES256':
            r, s = utils.decode_dss_signature(
                self.ec.sign(signed.encode(), ec.ECDSA(hashes.SHA256())))
            sig = r.to_bytes(32, 'big') + s.to_bytes(32, 'big')
        else:
            sig = self.rsa.sign(signed.encode(), padding.PKCS1v15(), hashes.SHA256())
        return f'{signed}.{b64(sig)}'


class TokenVerifierTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = Keys()

    def setUp(self):
        self.fetches = 0

        def fetch():
            self.fetches += 1
            return self.keys.jwks
        self.v = server.TokenVerifier(URL, 'shh', fetch_jwks=fetch)

    def test_accepts_es256_rs256_and_hs256(self):
        for alg in ('ES256', 'RS256', 'HS256'):
            with self.subTest(alg):
                self.assertEqual(self.v.verify(self.keys.token(alg))['sub'], 'user-1')

    def test_rejects_bad_tokens(self):
        good = self.keys.token()
        head, body, sig = good.split('.')
        forged = json.loads(base64.urlsafe_b64decode(body + '=='))
        forged['app_metadata'] = {'tier': 'paid'}
        cases = {
            'tampered claims': f"{head}.{b64(json.dumps(forged).encode())}.{sig}",
            'expired': self.keys.token(exp=time.time() - 120),
            'no expiry': self.keys.token(exp=None),
            'other project': self.keys.token(iss='https://evil.supabase.co/auth/v1'),
            'wrong audience': self.keys.token(aud='someone-else'),
            'anon key, not a user': self.keys.token(role='anon'),
            'no subject': self.keys.token(sub=None),
            'wrong HS256 secret': self.keys.token('HS256', secret=b'guess'),
            'unknown key id': self.keys.token(kid='nope'),
            'alg none': b64(b'{"alg":"none"}') + f'.{body}.',
            'garbage': 'not-a-token',
        }
        for name, token in cases.items():
            with self.subTest(name), self.assertRaises(server.AuthError):
                self.v.verify(token)

    def test_hs256_is_refused_without_a_secret(self):
        v = server.TokenVerifier(URL, '', fetch_jwks=lambda: self.keys.jwks)
        with self.assertRaises(server.AuthError):
            v.verify(self.keys.token('HS256'))

    def test_keys_are_cached_and_refetched_at_most_once_a_minute(self):
        clock = [1000.0]
        v = server.TokenVerifier(URL, fetch_jwks=self.count_fetch, clock=lambda: clock[0])
        v.verify(self.keys.token(exp=2000))
        v.verify(self.keys.token(exp=2000))
        self.assertEqual(self.fetches, 1)
        for _ in range(3):  # an unknown key id does not trigger a fetch storm
            with self.assertRaises(server.AuthError):
                v.verify(self.keys.token(kid='rotated', exp=2000))
        self.assertEqual(self.fetches, 1)
        clock[0] += 61
        with self.assertRaises(server.AuthError):
            v.verify(self.keys.token(kid='rotated', exp=2000))
        self.assertEqual(self.fetches, 2)

    def count_fetch(self):
        self.fetches += 1
        return self.keys.jwks

    def test_tier_comes_only_from_app_metadata(self):
        free = self.v.verify(self.keys.token(user_metadata={'tier': 'paid'}))
        self.assertEqual(server.identity_from_claims(free, 'ip').tier, 'free')
        paid = self.v.verify(self.keys.token(app_metadata={'tier': 'paid'}))
        who = server.identity_from_claims(paid, 'ip')
        self.assertEqual((who.tier, who.user, who.email), ('paid', 'user-1', 'a@example.com'))


class AccountsHTTPTest(ServerTestCase):
    """Sign-in turned on: visitors must sign in; Lite accounts get 100 a day, Studio 1000."""

    def setUp(self):
        super().setUp()
        self.keys = getattr(AccountsHTTPTest, '_keys', None) or Keys()
        AccountsHTTPTest._keys = self.keys
        server._auth = server.TokenVerifier(URL, fetch_jwks=lambda: self.keys.jwks)
        server._quota = server.Quota(':memory:', {'guest': 100, 'free': 100, 'paid': 1000})

    def tearDown(self):
        server._auth = None
        server._quota = None

    def bearer(self, path, body=None, token=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, headers={
            'Content-Type': 'application/json', 'Authorization': f'Bearer {token}'})
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def test_free_account_gets_its_allowance_and_account_info(self):
        token = self.keys.token(sub='alice', email='alice@example.com')
        code, _, body = self.bearer('/api/jobs', {'text': 'a' * 80}, token)
        self.assertIn(code, (200, 202))
        self.assertEqual(json.loads(body)['quota']['remaining'], 20)
        _, _, body = self.bearer('/api/quota', token=token)
        body = json.loads(body)
        self.assertEqual(body['account'], {'email': 'alice@example.com', 'tier': 'free'})
        self.assertEqual(body['quota']['limit'], 100)

    def test_visitors_must_sign_in_once_accounts_exist(self):
        _, _, body = self.req('/api/quota')
        self.assertIsNone(json.loads(body)['account'])
        calls = len(self.gen.calls)
        for path in ('/api/tts', '/api/jobs'):
            code, _, body = self.req(path, {'text': 'hello'})
            body = json.loads(body)
            self.assertEqual(code, 403, path)
            self.assertTrue(body['signin'])
            self.assertIn('Voxa Lite account is free', body['error'])
        self.assertEqual(len(self.gen.calls), calls)
        # Previews stay open to everyone: they are how visitors judge the voices.
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            saved, server.DATA_DIR = server.DATA_DIR, tmp
            try:
                self.assertEqual(self.req('/api/preview/harper')[0], 200)
            finally:
                server.DATA_DIR = saved

    def test_paid_account_gets_the_larger_daily_allowance(self):
        token = self.keys.token(sub='bob', app_metadata={'tier': 'paid'})
        code, _, body = self.bearer('/api/tts', {'text': 'p' * 400}, token)
        self.assertEqual(code, 200)
        _, _, body = self.bearer('/api/quota', token=token)
        quota = json.loads(body)['quota']
        self.assertEqual((quota['tier'], quota['limit'], quota['remaining']), ('paid', 1000, 600))

    def test_bad_or_expired_token_is_401_not_guest(self):
        for token in (self.keys.token(exp=time.time() - 600), 'junk'):
            for path, body in (('/api/jobs', {'text': 'x'}), ('/api/quota', None)):
                with self.subTest(path=path, token=token[:10]):
                    code, headers, resp = self.bearer(path, body, token)
                    self.assertEqual(code, 401)
                    self.assertIn('sign in again', json.loads(resp)['error'])
                    self.assertIn('WWW-Authenticate', headers)

    def test_config_tells_the_page_how_to_sign_in(self):
        server.SUPABASE_URL, server.SUPABASE_ANON_KEY = URL, 'public-anon-key'
        try:
            _, _, body = self.req('/api/config')
        finally:
            server.SUPABASE_URL, server.SUPABASE_ANON_KEY = '', ''
        body = json.loads(body)
        self.assertEqual(body['auth'], {'url': URL, 'anon_key': 'public-anon-key'})
        self.assertEqual(body['limits'], {'guest': server.FREE_DAILY_CHARS, 'free': server.FREE_DAILY_CHARS,
                                          'paid': server.PAID_DAILY_CHARS})
        self.assertEqual(body['tiers'], {'free': 'Voxa Lite', 'paid': 'Voxa Studio'})


class LiteFilesTest(ServerTestCase):
    """Voxa Lite's browser package and pages: served same-origin and cross-origin isolated."""

    def setUp(self):
        super().setUp()
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.old = server.STATIC_DIR
        server.STATIC_DIR = self.tmp.name
        pkg = os.path.join(self.tmp.name, 'phonon-0.4.1', 'wasm')
        os.makedirs(pkg)
        for name, data in (('index.js', b'export {}'), ('wasm/x.wasm', b'\0asm'),
                           ('README.md', b'not served')):
            with open(os.path.join(self.tmp.name, 'phonon-0.4.1', name), 'wb') as f:
                f.write(data)
        with open(os.path.join(self.tmp.name, '..', 'secret.js'), 'wb') as f:
            f.write(b'outside')

    def tearDown(self):
        server.STATIC_DIR = self.old
        os.remove(os.path.join(self.tmp.name, '..', 'secret.js'))
        self.tmp.cleanup()

    def test_package_files_are_served_with_types_and_isolation(self):
        for path, ctype in (('/static/phonon-0.4.1/index.js', 'text/javascript'),
                            ('/static/phonon-0.4.1/wasm/x.wasm', 'application/wasm')):
            with self.subTest(path):
                code, headers, _ = self.req(path)
                self.assertEqual(code, 200)
                self.assertTrue(headers['Content-Type'].startswith(ctype))
                self.assertEqual(headers['Cross-Origin-Embedder-Policy'], 'require-corp')
                self.assertIn('immutable', headers['Cache-Control'])

    def test_nothing_outside_the_allow_list(self):
        for path in ('/static/phonon-0.4.1/README.md', '/static/../secret.js',
                     '/static/%2e%2e/secret.js', '/static/phonon-0.4.1/missing.js'):
            with self.subTest(path):
                self.assertEqual(self.req(path)[0], 404)

    def test_zyphra_studio_is_served_under_its_own_base_path(self):
        """The vendored Zonos Voice Studio (MIT) works from /static, never from a site root, with no service worker."""
        import shutil
        root = os.path.join(os.path.dirname(__file__), '..', 'vendor', 'zonos-studio')
        shutil.copytree(root, os.path.join(self.tmp.name, server.ZONOS_STUDIO_DIR))
        base = f'/static/{server.ZONOS_STUDIO_DIR}/'
        code, headers, body = self.req(base + 'studio.html')
        self.assertEqual(code, 200)
        self.assertTrue(headers['Content-Type'].startswith('text/html'))
        self.assertEqual(headers['Cross-Origin-Embedder-Policy'], 'require-corp')
        page = body.decode()
        refs = re.findall(r'(?:src|href)="(/[^"]+)"', page)
        self.assertTrue(refs)
        for ref in refs:
            with self.subTest(ref):
                self.assertTrue(ref.startswith(base), 'a root-level path would collide with a Voxa page')
                self.assertEqual(self.req(ref)[0], 200)
        # the code and the styles: nothing at a root, and no service worker for the whole site
        for ref in re.findall(r'/static/[^"\']+/assets/[^"\']+\.(?:js|css)', page):
            _, _, asset = self.req(ref)
            text = asset.decode('utf-8', 'replace')
            self.assertNotIn('serviceWorker.register', text, ref)
            for bad in ('"/assets/', '"/web-engine/', '"/sw.js"'):
                self.assertNotIn(bad, text, ref)
        for name, needle in (('LICENSE.txt', 'MIT License'), ('THIRD-PARTY.txt', 'OFL-1.1'), ('SOURCE.txt', 'a50e1411')):
            with self.subTest(name):
                code, _, body = self.req(base + name)
                self.assertEqual(code, 200)
                self.assertIn(needle, body.decode())

    def test_studio_page_frames_the_vendored_studio_after_a_notice(self):
        code, headers, body = self.req('/studio')
        self.assertEqual(code, 200)
        self.assertEqual(headers['Cross-Origin-Embedder-Policy'], 'require-corp')
        page = body.decode()
        self.assertNotIn('{{', page)
        self.assertIn(f'data-studio="{server.ZONOS_STUDIO_DIR}"', page)
        self.assertIn(f'data-engine="{server.ZONOS_WEB_DIR}"', page)
        self.assertIn('<iframe', page)
        self.assertNotIn('src="/static', page, 'the frame must stay empty until the notice is accepted')
        self.assertIn('Zyphra', page)

    def test_benchmark_page_is_isolated_and_pinned(self):
        code, headers, body = self.req('/lite/benchmark')
        self.assertEqual(code, 200)
        self.assertEqual(headers['Cross-Origin-Opener-Policy'], 'same-origin')
        self.assertEqual(headers['Cross-Origin-Embedder-Policy'], 'require-corp')
        self.assertIn(f'/static/phonon-{server.PHONON_VERSION}/index.js'.encode(), body)
        self.assertNotIn(b'{{PHONON_VERSION}}', body)


class LiteCatalogueTest(ServerTestCase):
    def test_lite_voices_are_offered_pinned_and_never_synthesised_by_the_server(self):
        _, headers, body = self.req('/api/voices')
        lite = json.loads(body)['lite']
        voices = [v for k in ('a', 'b', 'z') for v in lite['voices'][k]]
        phonon = [v for v in voices if v['engine'] == 'phonon']
        hojo = [v for v in voices if v['engine'] == 'hojo']
        tiny = [v for v in voices if v['engine'] == 'tinyvoca']
        self.assertEqual(len(phonon), 8)
        self.assertEqual(sorted((v['source'], v['gender'], v['lang']) for v in tiny),
                         [('F2', 'female', 'a'), ('M2', 'male', 'a')])
        english = [v for v in voices if v['engine'] == 'tinyvocaen']
        self.assertEqual(sorted((v['source'], v['gender'], v['lang']) for v in english),
                         [('a000', 'female', 'a'), ('am6', 'male', 'a'), ('nf2', 'female', 'a'), ('nm2', 'male', 'a'),
                          ('pf4', 'female', 'a'), ('pm2', 'male', 'a'), ('sf1', 'female', 'a'), ('sm3', 'male', 'a')])
        self.assertFalse(any(v.get('desktop') for v in english))
        self.assertEqual(sorted(v['source'] for v in hojo),
                         [f'hojo_en_f_0{i}' for i in range(1, 8)] + [f'hojo_en_m_0{i}' for i in range(1, 6)]
                         + ['hojo_en_u_01', 'hojo_zh_f_01', 'hojo_zh_f_02'])
        self.assertEqual([v['source'] for v in lite['voices']['z'] if v['engine'] == 'hojo'], ['hojo_zh_f_01', 'hojo_zh_f_02'])
        for v in phonon:
            self.assertRegex(v['url'], r'^https://huggingface\.co/gradium/phonon-voices/resolve/[0-9a-f]{40}/voices/')
        for v in voices:
            self.assertTrue('Desktop only: ' in v['description'] if v.get('desktop') else v['description'].endswith('On this device'))
            with self.subTest(v['id']):  # the server refuses Lite voices for Studio jobs
                code, _, _ = self.req('/api/tts', {'text': 'x', 'lang': v['lang'], 'voice': v['id']})
                self.assertEqual(code, 400)
        self.assertIn('@', lite['model'])  # model pinned to a commit
        self.assertEqual([e['temperature'] for e in lite['expressiveness']], [0.15, 0.3, 0.5])
        self.assertTrue(all(0 < e['hojo_temperature'] <= 1 for e in lite['expressiveness']))

    def test_multilingual_engines_offer_every_voice_in_every_language(self):
        _, _, body = self.req('/api/voices')
        lite = json.loads(body)['lite']['voices']
        every = [v for vs in lite.values() for v in vs]
        by = lambda e: [v for v in every if v['engine'] == e]
        st, pk, kale = by('supertonic'), by('pocket'), by('kale')
        # Supertonic 3: ten voices in each of its 31 languages, Voxa code -> model code
        self.assertEqual(len(st), 310)
        self.assertEqual({v['code'] for v in st if v['lang'] == 'a'}, {'en'})
        self.assertEqual({v['source'] for v in st if v['lang'] == 'ar'}, {f'{g}{i}' for g in 'FM' for i in range(1, 6)})
        # Pocket TTS: six languages, pinned files, and no voice from a non-commercial or undocumented source
        self.assertEqual({v['lang'] for v in pk}, {'a', 'f', 'de', 'e', 'p', 'i'})
        self.assertEqual(len(pk), 6 * 22)
        self.assertFalse({v['source'] for v in pk} & {'cosette', 'jean', 'juergen', 'rafael', 'daan'})
        for v in pk:
            self.assertRegex(v['model'], r'^https://huggingface\.co/idle-intelligence/pocket-tts-gguf/resolve/[0-9a-f]{40}/languages/[a-z]+/pocket-tts-q8_0\.gguf$')
            self.assertRegex(v['url'], r'^https://huggingface\.co/kyutai/pocket-tts-without-voice-cloning/resolve/[0-9a-f]{40}/languages/[a-z]+/embeddings/[a-z_]+\.safetensors$')
        # Kale TTS nano: ten English voices, two of them British
        self.assertEqual(len(kale), 10)
        self.assertEqual(sorted(v['name'] for v in kale if v['lang'] == 'b'), ['Amy', 'Jack'])
        # SmollerTTS: one English voice, run by its own released worker
        sm = by('smoller')
        self.assertEqual([(v['name'], v['lang']) for v in sm], [('Lyra', 'a')])
        self.assertEqual(sm[0]['worker'], f'/static/{server.SMOLLER_DIR}/worker.mjs')
        # ZONOS3 Mini: 44 languages, desktop only (marked, not hidden), pinned weights
        zo = by('zonos')
        self.assertEqual(len({v['lang'] for v in zo}), 44)
        self.assertTrue(all(v.get('desktop') and v['description'].endswith('needs a computer with WebGPU') for v in zo))
        self.assertEqual({v['engine'] for v in every if v.get('desktop')}, {'zonos', 'kokoro', 'moss'})
        # Kokoro: the Studio catalogue's 28 English voices, on the device, desktop only, pinned
        ko = by('kokoro')
        self.assertEqual(len(ko), 28)
        self.assertEqual({v['lang'] for v in ko}, {'a', 'b'})
        self.assertTrue(all(v['description'].endswith('a 325 MB download, for computers') for v in ko))
        self.assertTrue(all(re.fullmatch(r'https://huggingface\.co/onnx-community/Kokoro-82M-v1\.0-ONNX/resolve/[0-9a-f]{40}/onnx/model\.onnx', v['model']) for v in ko))
        self.assertIn('Harper', {v['name'] for v in ko})
        self.assertTrue(all(re.fullmatch(r'https://huggingface\.co/Zyphra/ZONOS3-Mini/resolve/[0-9a-f]{40}/web/', v['base']) for v in zo))
        self.assertEqual(sorted(v['name'] for v in zo if v['lang'] == 'ar'), ['Savannah', 'Wyatt'])
        self.assertEqual(sorted(v['name'] for v in zo if v['lang'] == 'te'), ['Chaitanya', 'Sravya'])
        # nano-edge-tts: Kokoro's 28 English voices from the distilled model, any device, pinned, with the voices file
        nn = by('nano')
        self.assertEqual(len(nn), 28)
        self.assertFalse(any(v.get('desktop') for v in nn))
        self.assertTrue(all(re.fullmatch(r'https://huggingface\.co/drmhse/nano-edge-tts-standalone/resolve/[0-9a-f]{40}/', v['base']) for v in nn))
        self.assertEqual({v['source'] for v in nn}, {v['source'] for v in ko})
        # MOSS-TTS-Nano: twelve CC0 cloned voices in 16 languages, desktop only, each voice's codes in moss-voices.json
        mo = by('moss')
        self.assertEqual(len(mo), 12 * 16)
        self.assertEqual(len({v['lang'] for v in mo}), 16)
        self.assertFalse({'hu', 'p'} & {v['lang'] for v in mo})
        self.assertTrue(all(v.get('desktop') and v['description'].endswith('a 716 MB download, for computers') for v in mo))
        self.assertFalse(any('source' in v for v in mo))   # shown by name, not by the reference clip's id
        _, _, codes = self.req('/moss-voices.json')
        codes = json.loads(codes)
        self.assertEqual({v['ref'] for v in mo}, set(codes['voices']))
        for frames in codes['voices'].values():
            self.assertTrue(0 < len(frames) <= 125 and all(len(f) == 16 and all(0 <= c < 1024 for c in f) for f in frames))
        code, headers, js = self.req('/moss-worker.js')
        self.assertEqual((code, headers['Cross-Origin-Embedder-Policy']), (200, 'require-corp'))
        self.assertNotIn(b'{{', js)
        self.assertIn(f'/static/onnxruntime-web-{server.ORT_VERSION}/'.encode(), js)
        self.assertRegex(js.decode(), r'MOSS-TTS-Nano-100M-ONNX/resolve/[0-9a-f]{40}/')
        self.assertEqual(self.req('/moss-tokenizer.js')[0], 200)
        # a voice's name appears once per language and model (nano-edge-tts and Kokoro share Kokoro's voices)
        for lang, vs in lite.items():
            self.assertEqual(len({(v['engine'], v['name']) for v in vs}), len(vs), lang)
        # each new worker is served isolated, with its pinned folder filled in
        for path, folder in (('/supertonic-worker.js', server.SUPERTONIC_DIR), ('/kale-worker.js', server.KALE_DIR),
                             ('/pocket-worker.js', server.POCKET_WASM_DIR), ('/kokoro-worker.js', server.KALE_DIR),
                             ('/nano-worker.js', server.KALE_DIR)):
            code, headers, js = self.req(path)
            self.assertEqual(code, 200)
            self.assertEqual(headers['Cross-Origin-Embedder-Policy'], 'require-corp')
            self.assertNotIn(b'{{', js)
            self.assertIn(f'/static/{folder}/'.encode(), js)

    def test_hojo_scripts_and_model_files_are_served_isolated(self):
        code, headers, js = self.req('/hojo-worker.js')
        self.assertEqual(code, 200)
        self.assertEqual(headers['Cross-Origin-Embedder-Policy'], 'require-corp')
        self.assertNotIn(b'{{', js)
        self.assertIn(f'/static/{server.HOJO_DIR}/'.encode(), js)
        self.assertIn(f'/static/onnxruntime-web-{server.ORT_VERSION}/'.encode(), js)
        for path in ('/lite.js', '/hojo-text.js', '/tiny-voca-text.js'):
            code, headers, _ = self.req(path)
            self.assertEqual(code, 200)
            self.assertTrue(headers['Content-Type'].startswith('text/javascript'))
        # tiny-voca's worker takes its pinned folder and the runtime that runs it
        code, headers, js = self.req('/tiny-voca-worker.js')
        self.assertEqual(code, 200)
        self.assertEqual(headers['Cross-Origin-Embedder-Policy'], 'require-corp')
        self.assertNotIn(b'{{', js)
        self.assertIn(f'/static/{server.TINYVOCA_DIR}/pyodide/pyodide.js'.encode(), js)
        # tiny-voca-english runs in the same worker (?english), from its own folder, on tiny-voca's Pyodide
        self.assertIn(f'/static/{server.TINYVOCA_EN_DIR}/'.encode(), js)
        code, _, _ = self.req('/tiny-voca-worker.js?english')
        self.assertEqual(code, 200)
        self.assertIn(f'/static/onnxruntime-web-{server.ORT_VERSION}/'.encode(), js)
        # Model files are streamed from static/ with the same long-lived, isolated headers.
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'm'))
            with open(os.path.join(tmp, 'm', 'llm.onnx'), 'wb') as f:
                f.write(b'x' * 3_000_000)
            old, server.STATIC_DIR = server.STATIC_DIR, tmp
            try:
                code, headers, body = self.req('/static/m/llm.onnx')
            finally:
                server.STATIC_DIR = old
        self.assertEqual((code, len(body), headers['Content-Length']), (200, 3_000_000, '3000000'))
        self.assertIn('immutable', headers['Cache-Control'])
        self.assertEqual(headers['Cross-Origin-Resource-Policy'], 'same-origin')

    def test_tiny_voca_runtime_files_are_served_with_their_types(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            for name, data in (('a.zip', b'PK'), ('b.whl', b'PK'), ('c.wasm', b'\0asm')):
                with open(os.path.join(tmp, name), 'wb') as f:
                    f.write(data)
            old, server.STATIC_DIR = server.STATIC_DIR, tmp
            try:
                types = {n: self.req(f'/static/{n}')[1]['Content-Type'] for n in ('a.zip', 'b.whl', 'c.wasm')}
            finally:
                server.STATIC_DIR = old
        self.assertEqual(types, {'a.zip': 'application/zip', 'b.whl': 'application/zip', 'c.wasm': 'application/wasm'})

    def test_main_page_is_isolated_for_threads(self):
        _, headers, _ = self.req('/')
        self.assertEqual(headers['Cross-Origin-Embedder-Policy'], 'require-corp')
        self.assertEqual(headers['Cross-Origin-Opener-Policy'], 'same-origin')

    def test_bad_lite_sections_are_rejected(self):
        import tempfile
        base = {'model': 'hf://x@y', 'voices_repo': 'r', 'revision': 'z',
                'expressiveness': [{'id': 'n', 'name': 'N', 'temperature': 0.3, 'default': True}]}
        voice = {'id': 'wren', 'name': 'Wren', 'lang': 'a', 'gender': 'female',
                 'accent': 'American', 'age': 'Adult', 'file': 'voices/abc.safetensors'}
        cases = {
            'differ from Studio': ([dict(voice, id='harper')], base),
            'English only': ([dict(voice, lang='f')], base),
            'Chinese \\(z\\) only': ([dict(voice, engine='hojo', source='hojo_en_f_01', lang='z')], base),
            'Hojo speaks': ([dict(voice, engine='hojo', source='hojo_ja_f_01')], base),
            'unknown engine': ([dict(voice, engine='other')], base),
            'F2 and M2 only': ([dict(voice, engine='tinyvoca', source='F3')], base),
            'English voices F2': ([dict(voice, engine='tinyvoca', source='F2', lang='b')], base),
            'eight English voices only': ([dict(voice, engine='tinyvocaen', source='F2')], base),
            'tiny-voca-english has its eight': ([dict(voice, engine='tinyvocaen', source='a000', lang='b')], base),
            'unexpected file path': ([dict(voice, file='../../etc/passwd')], base),
            'default': ([voice], dict(base, expressiveness=[{'id': 'n', 'name': 'N', 'temperature': 0.3}])),
        }
        for message, (voices, section) in cases.items():
            with self.subTest(message), tempfile.NamedTemporaryFile('w', suffix='.json') as f:
                json.dump({'voices': [], 'lite': dict(section, voices=voices)}, f)
                f.flush()
                with self.assertRaisesRegex(ValueError, message):
                    server.load_lite(f.name, studio_ids={'harper'})


class BookPagesTest(ServerTestCase):
    def test_book_page_and_module_are_isolated_and_versioned(self):
        code, headers, page = self.req('/book')
        self.assertEqual(code, 200)
        self.assertEqual(headers['Cross-Origin-Embedder-Policy'], 'require-corp')
        self.assertIn(f'/static/pdfjs-{server.PDFJS_VERSION}/build/pdf.min.mjs'.encode(), page)
        self.assertNotIn(b'{{', page)
        version = server.web_values()['BOOK_VERSION']
        self.assertIn(f'/book.js?v={version}'.encode(), page)
        code, headers, js = self.req('/book.js')
        self.assertEqual(code, 200)
        self.assertTrue(headers['Content-Type'].startswith('text/javascript'))
        self.assertIn(b'export function splitChunks', js)


class CreditsTest(ServerTestCase):
    def test_credits_name_every_model_and_attribution(self):
        code, _, body = self.req('/credits')
        self.assertEqual(code, 200)
        for needle in (b'Kokoro-82M', b'Phonon 31m', b'Hojo TTS Light 40M', b'onnxruntime-web', b'koniwa', b'SIWIS', b'lamejs', b'LGPL-3.0', b'pdf.js',
                       b'/static/lamejs-1.2.1/lame.min.js'):
            self.assertIn(needle, body)
        _, _, page = self.req('/')
        self.assertIn(b'href="/credits"', page)
        # Every Voxa voice whose source voice needs attribution is named on the page.
        for kokoro in ('jf_gongitsune', 'jf_tebukuro', 'jf_nezumi', 'jm_kumo', 'ff_siwis'):
            name = server.VOICE_BY_ID[server.KOKORO_ALIASES[kokoro]]['name']
            self.assertIn(name.encode(), body, kokoro)


class TranscribeTest(ServerTestCase):
    """Transcribe: Odesa-1 Mini on WebGPU, its page, worker and pinned model files."""

    def test_page_and_worker(self):
        code, headers, page = self.req('/transcribe')
        self.assertEqual((code, headers['Cross-Origin-Embedder-Policy']), (200, 'require-corp'))
        self.assertIn(b'<body data-page="transcribe"', page)
        self.assertIn(b'href="/transcribe" data-tab="transcribe"', page)
        self.assertNotIn(b'{{', page)
        self.assertRegex(page.decode(), r'const MODEL_BYTES = \d{9,};')
        code, headers, js = self.req('/odesa-worker.js')
        self.assertEqual((code, headers['Cross-Origin-Embedder-Policy']), (200, 'require-corp'))
        self.assertNotIn(b'{{', js)
        self.assertIn(f"/static/onnxruntime-web-{server.ORT_WEBGPU_VERSION}/".encode(), js)
        self.assertIn(f"/static/{server.ODESA_DIR}/".encode(), js)
        self.assertIn(b"executionProviders: ['webgpu']", js)

    def test_files_are_pinned(self):
        sys.path.insert(0, os.path.join(os.path.dirname(server.__file__), 'scripts'))
        import build_odesa, fetch_odesa, fetch_vendor
        # one folder name everywhere: the converter's, the downloader's and the server's
        self.assertEqual(build_odesa.NAME, server.ODESA_DIR)
        self.assertEqual(fetch_odesa.NAME, server.ODESA_DIR)
        self.assertRegex(build_odesa.REVISION, r'^[0-9a-f]{40}$')
        self.assertTrue(server.ODESA_DIR.endswith(build_odesa.REVISION[:7]))
        self.assertRegex(fetch_odesa.SHA256, r'^[0-9a-f]{64}$')
        self.assertIn(server.ORT_WEBGPU_VERSION, {p['version'] for p in fetch_vendor.PACKAGES if p['name'] == 'onnxruntime-web'})
        with open(os.path.join(os.path.dirname(server.__file__), 'Dockerfile')) as f:
            docker = f.read()
        self.assertIn('fetch_odesa.py', docker)
        self.assertIn('COPY --from=odesa /out /app/static', docker)


class DesignTest(ServerTestCase):
    """Every page shares one stylesheet, top bar and footer, with every placeholder filled."""

    def test_pages_share_the_design_system(self):
        version = server.web_values()['CSS_VERSION'].encode()
        code, headers, css = self.req('/voxa.css')
        self.assertEqual(code, 200)
        self.assertTrue(headers['Content-Type'].startswith('text/css'))
        self.assertIn(b'.topbar', css)
        for path, name in server.WEB_PAGES.items():
            if not name.endswith('.html'):
                continue
            with self.subTest(path=path):
                code, _, page = self.req(path)
                self.assertEqual(code, 200)
                self.assertNotIn(b'{{', page)
                self.assertIn(b'/voxa.css?v=' + version, page)
                self.assertIn(b'class="topbar"', page)
                self.assertIn(b'class="tabs"', page)
                self.assertIn(b'class="footer"', page)
        # The current page's tab is the highlighted one.
        _, _, book = self.req('/book')
        self.assertIn(b'<body data-page="book" data-mode="full">', book)


class ReaderTest(ServerTestCase):
    """Voxa Reader: the page, its install manifest (with the Android share target) and icons."""

    def test_page_manifest_and_icons(self):
        code, headers, page = self.req('/listen')
        self.assertEqual(code, 200)
        self.assertEqual(headers['Cross-Origin-Embedder-Policy'], 'require-corp')  # on-device voices
        for needle in (b'rel="manifest"', b'apple-touch-icon', b'id="paste"', b'Read with Voxa',
                       f'/listen.js?v={server.web_values()["LISTEN_VERSION"]}'.encode()):
            self.assertIn(needle, page)
        code, headers, body = self.req('/manifest.webmanifest')
        self.assertEqual((code, headers['Content-Type']), (200, 'application/manifest+json'))
        manifest = json.loads(body)
        self.assertEqual(manifest['share_target']['action'], '/listen')
        self.assertEqual(manifest['share_target']['params']['text'], 'text')
        for icon in [i['src'] for i in manifest['icons']] + ['/apple-touch-icon.png']:
            code, headers, png = self.req(icon)
            self.assertEqual((code, headers['Content-Type']), (200, 'image/png'), icon)
            self.assertTrue(png.startswith(b'\x89PNG'), icon)
        _, _, home = self.req('/')
        self.assertIn(b'href="/listen"', home)


class OnDeviceOnlyTest(ServerTestCase):
    """ON_DEVICE_ONLY: the site offers only the on-device voices; Studio voices, the pages
    built on them and the paid plan are hidden, and the server won't generate with them."""

    def setUp(self):
        super().setUp()
        server.ON_DEVICE_ONLY = True
        self.addCleanup(setattr, server, 'ON_DEVICE_ONLY', False)

    def get_no_redirect(self, path):
        import http.client
        host, port = self.base.split('//')[1].split(':')
        c = http.client.HTTPConnection(host, int(port), timeout=10)
        c.request('GET', path)
        r = c.getresponse()
        r.read()
        c.close()
        return r.status, r.getheader('Location')

    def test_only_on_device_voices_and_their_languages(self):
        _, _, body = self.req('/api/voices')
        v = json.loads(body)
        self.assertEqual((v['voices'], v['catalogue']), ({}, {}))
        langs = set(v['lite']['voices'])
        self.assertTrue({'a', 'b', 'z', 'ar', 'de', 'f', 'j', 'ko'} <= langs)
        self.assertEqual(len(langs), 49)
        self.assertEqual(sum(len(x) for x in v['lite']['voices'].values()), 636 + 12 * 16)  # + MOSS-TTS-Nano
        _, _, body = self.req('/api/languages')
        self.assertEqual(set(json.loads(body)['languages']), langs)
        _, _, body = self.req('/api/config')
        c = json.loads(body)
        self.assertTrue(c['on_device_only'])
        self.assertIsNone(c['auth'])
        self.assertIsNone(c['billing'])

    def test_studio_generation_and_previews_are_refused(self):
        calls = len(self.gen.calls)
        for path in ('/api/jobs', '/api/tts'):
            code, _, body = self.req(path, {'text': 'hello', 'voice': 'harper'})
            self.assertEqual(code, 403, path)
            self.assertIn('on-device voice', json.loads(body)['error'])
        code, _, _ = self.req('/api/preview/harper')
        self.assertEqual(code, 403)
        self.assertEqual(len(self.gen.calls), calls, 'nothing was generated')
        # Podcast scripts are pasted in; the server does not write them.
        code, _, _ = self.req('/api/podcast/script', {'text': 'word ' * 100, 'minutes': 5})
        self.assertEqual(code, 403)

    def test_server_voice_pages_redirect_home_and_the_page_switches(self):
        for path in ('/listen', '/pricing', '/checkout'):
            self.assertEqual(self.get_no_redirect(path), (302, '/'), path)
        code, _, page = self.req('/')
        self.assertEqual(code, 200)
        self.assertIn(b'data-mode="on-device"', page)
        self.assertNotIn(b'data-tab="pricing"', page)
        for kept in (b'data-tab="studio"', b'data-tab="book"', b'data-tab="podcast"'):
            self.assertIn(kept, page)
        # Audiobooks and podcasts stay, on-device: their pages load in on-device mode.
        for path in ('/book', '/podcast'):
            code, _, page = self.req(path)
            self.assertEqual(code, 200, path)
            self.assertIn(b'data-mode="on-device"', page)
            self.assertNotIn(b'href="/pricing"', page)
            self.assertNotIn(b'href="/listen"', page)
        self.assertEqual(self.get_no_redirect('/credits')[0], 200)

    def test_switched_off_everything_is_back(self):
        server.ON_DEVICE_ONLY = False
        _, _, body = self.req('/api/voices')
        self.assertEqual(sum(len(x) for x in json.loads(body)['voices'].values()), 57)
        self.assertEqual(self.get_no_redirect('/podcast')[0], 200)
        _, _, page = self.req('/')
        self.assertIn(b'data-mode="full"', page)
        self.assertIn(b'data-tab="podcast"', page)
