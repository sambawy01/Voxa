"""Tests for Voxa Audio Lab Music Studio (ACE-Step 1.5 XL compiler, router, HTTP API & MCP)."""
import hashlib
import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
import zipfile
import io

import agentapi
import credits_store
import music
import server
from test_server import ServerTestCase, URL


class MusicCompilerAndRouterTest(unittest.TestCase):
    def test_preflight_extracts_bpm_key_timesig_and_flags_conflicts(self):
        c = music.compile_song_request({
            'task_type': 'text2music',
            'caption': 'solo acoustic guitar ballad, 118 bpm in D minor, 6/8 feel',
            'lyrics': '[Verse 1]\nHello\n[Heavy Synth Drop]\nBoom',
            'vocal_language': 'en',
        })
        self.assertEqual(c['bpm'], 118)
        self.assertEqual(c['keyscale'], 'D minor')
        self.assertEqual(c['timesignature'], '6/8')
        self.assertEqual(c['routing']['checkpoint'], 'acestep-v15-xl-turbo')
        self.assertEqual(c['routing']['shift'], 3.0)
        self.assertEqual(c['routing']['inference_steps'], 8)
        self.assertTrue(any('Style conflict' in w for w in c['warnings']))

    def test_instrumental_prevents_vocal_bleed_and_arabic_digits_normalize(self):
        c_inst = music.compile_song_request({
            'task_type': 'text2music',
            'caption': 'warm lofi beats',
            'lyrics': 'accidental words here',
            'instrumental': True,
        })
        self.assertEqual(c_inst['lyrics'], '[Instrumental]')
        self.assertTrue(any('Instrumental' in w for w in c_inst['warnings']))

        c_ar = music.compile_song_request({
            'task_type': 'text2music',
            'caption': 'Cairo pop ballad',
            'lyrics': 'الساعة ١٢ بالليل في ٢٠٢٦',
            'vocal_language': 'ar',
        })
        self.assertIn('12', c_ar['lyrics'])
        self.assertIn('2026', c_ar['lyrics'])

    def test_dual_checkpoint_router_enforces_xl_base_for_stems_and_layers(self):
        for task in ('lego', 'extract', 'complete'):
            body = {'task_type': task, 'caption': 'studio mix', 'track_name': 'strings'}
            c = music.compile_song_request(body)
            self.assertEqual(c['routing']['checkpoint'], 'acestep-v15-xl-base')
            self.assertEqual(c['routing']['worker'], 'base')
            self.assertTrue(c['routing']['use_adg'])
            self.assertEqual(c['credit_cost'], 2)

        c_hd = music.compile_song_request({'task_type': 'text2music', 'caption': 'cinematic', 'quality': 'hd'})
        self.assertEqual(c_hd['routing']['checkpoint'], 'acestep-v15-xl-sft')
        self.assertEqual(c_hd['credit_cost'], 2)

        c_lyria = music.compile_song_request({'task_type': 'text2music', 'caption': 'deep house', 'quality': 'lyria4'})
        self.assertEqual(c_lyria['routing']['checkpoint'], 'lyria-4')
        self.assertEqual(c_lyria['routing']['worker'], 'lyria4')
        self.assertEqual(c_lyria['credit_cost'], 2)

        c_pro = music.compile_song_request({'task_type': 'text2music', 'caption': 'deep house', 'quality': 'pro'})
        self.assertEqual(c_pro['routing']['checkpoint'], 'elevenlabs-music-v2.5')
        self.assertEqual(c_pro['routing']['worker'], 'elevenlabs')
        self.assertEqual(c_pro['credit_cost'], 3)


class MusicHTTPAndMCPTest(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.td = tempfile.TemporaryDirectory()
        self.saved = (server._credits, server._music, server._agent_api, music.ACE_URL)
        server._credits = credits_store.CreditLedger(os.path.join(self.td.name, 'credits.db'))
        server._music = music.MusicQueue(server._credits, workers=1)
        music.ACE_URL = ''  # local stereo WAV preview mode
        self.api_key = 'vx_test_music_key'
        digest = hashlib.sha256(self.api_key.encode()).hexdigest()
        os.environ['VOXA_API_KEYS'] = f'tester:{digest}'
        server._agent_api = agentapi.Api(server)

    def tearDown(self):
        server._credits, server._music, server._agent_api, music.ACE_URL = self.saved
        os.environ.pop('VOXA_API_KEYS', None)
        self.td.cleanup()
        super().tearDown()

    def _req(self, method, path, body=None, headers=None, raw_out=False):
        raw = json.dumps(body).encode() if body is not None else None
        hdrs = {'Content-Type': 'application/json', **(headers or {})}
        req = urllib.request.Request(f'{self.base}{path}', data=raw, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req) as r:
                data = r.read()
                return r.status, (data if raw_out else json.loads(data.decode()))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode())

    def test_24bit_downloads(self):
        try:
            import soundfile as sf
            import numpy as np
        except ImportError:
            self.skipTest('Install soundfile and NumPy to test exports')
        samples = np.stack([np.arange(44100), -np.arange(44100)], axis=1) / 8388608
        source = io.BytesIO()
        sf.write(source, samples, 44100, format='WAV', subtype='PCM_24')
        for fmt in ('flac', 'aiff', 'wav24'):
            with self.subTest(fmt=fmt):
                req = urllib.request.Request(
                    self.base + '/api/music/convert?format=' + fmt,
                    data=source.getvalue(), headers={'Content-Type': 'audio/wav'})
                with urllib.request.urlopen(req, timeout=10) as response:
                    restored = response.read()
                self.assertEqual(sf.info(io.BytesIO(restored)).subtype, 'PCM_24')
                decoded, rate = sf.read(io.BytesIO(restored))
                self.assertEqual(rate, 44100)
                np.testing.assert_array_equal(samples, decoded)

        # Never report a successful archive if the source upload ended early.
        for fmt in ('wav', 'flac', 'mp3'):
            req = urllib.request.Request(
                self.base + '/api/music/convert?format=' + fmt,
                data=source.getvalue()[:-32], headers={'Content-Type': 'audio/wav'})
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                urllib.request.urlopen(req, timeout=10)
            self.assertEqual(rejected.exception.code, 400)

    def _poll_music(self, job_id):
        for _ in range(80):
            code, j = self._req('GET', f'/api/music/job/{job_id}')
            self.assertEqual(code, 200)
            if j['status'] in ('done', 'error'):
                return j
            time.sleep(0.05)
        self.fail('music job timed out')

    def test_tester_waiver_is_account_bound_and_revocable(self):
        ledger = server._credits
        uid = ledger.register_user('tester@example.com', 'test-only')['id']
        other = ledger.register_user('other@example.com', 'test-only')['id']
        ledger.deduct(uid, 4, 'empty')
        ledger.deduct(other, 4, 'empty-other')
        body = {'task_type': 'soundtrack', 'soundtrack_preset': 'podcast_bed', 'duration': 10}
        headers = {'Authorization': 'Bearer ' + credits_store.sign_session(uid, 'test-key')}
        other_headers = {'Authorization': 'Bearer ' + credits_store.sign_session(other, 'test-key')}
        with patch.dict(os.environ, VOXA_SESSION_SECRET='test-key', VOXA_TESTER_ID_SHA256=''):
            self.assertEqual(self._req('POST', '/api/music/submit', body, headers)[0], 402)
            os.environ['VOXA_TESTER_ID_SHA256'] = hashlib.sha256(uid.encode()).hexdigest()
            self.assertFalse(credits_store.unlimited_tester(None))
            self.assertFalse(credits_store.unlimited_tester('guest:localhost'))
            self.assertEqual(self._req('POST', '/api/music/submit',
                                       dict(body, unlimited=True, user_id=uid), other_headers)[0], 402)
            self.assertEqual(self._req('POST', '/api/music/compile', body, headers)[1]['credit_cost'], 0)
            code, sub = self._req('POST', '/api/music/submit', body, headers)
            self.assertEqual(code, 202)
            self.assertEqual(sub['job']['credit_cost'], 0)
            self.assertEqual(sub['compiled']['credit_cost'], 0)
            self.assertTrue(sub['credits']['unlimited'])
            self.assertEqual(self._poll_music(sub['job']['id'])['status'], 'done')
            code, pack = self._req('POST', '/api/music/submit',
                                   {'task_type': 'extract_pack', 'src_job_id': sub['job']['id']}, headers)
            self.assertEqual(code, 202)
            self.assertEqual(pack['job']['credit_cost'], 0)
            self.assertEqual(self._poll_music(pack['job']['id'])['status'], 'done')
            self.assertEqual(ledger.balance(uid)['total'], 0)
            self.assertEqual(ledger.get_user(uid)['tier'], 'free')
            os.environ['VOXA_TESTER_ID_SHA256'] = ''
            self.assertEqual(self._req('POST', '/api/music/submit', body, headers)[0], 402)

    def test_music_page_draft_generate_and_six_stem_pack(self):
        # /music page renders with Voxa Audio Lab branding
        code, html_bytes = self._req('GET', '/music', raw_out=True)
        self.assertEqual(code, 200)
        self.assertIn(b'Voxa Audio Lab', html_bytes)
        self.assertIn(b'ACE-Step 1.5 XL', html_bytes)

        # 0-credit songwriter draft
        code, bp = self._req('POST', '/api/music/draft', {'idea': 'midnight Cairo synthwave', 'vocal_language': 'ar'})
        self.assertEqual(code, 200)
        self.assertIn('lyrics', bp)
        self.assertIn('bpm', bp)

        # Credits endpoint grants 4 welcome credits
        code, cr = self._req('GET', '/api/music/credits')
        self.assertEqual(code, 200)
        self.assertEqual(cr['credits']['total'], 4)

        # Submit soundtrack bed (1 credit)
        code, sub = self._req('POST', '/api/music/submit', {
            'task_type': 'soundtrack', 'soundtrack_preset': 'podcast_bed', 'duration': 10,
        })
        self.assertEqual(code, 202)
        self.assertEqual(sub['credits']['total'], 3)
        job = self._poll_music(sub['job']['id'])
        self.assertEqual(job['status'], 'done')
        self.assertTrue(job['result']['audio_url'].startswith('/api/music/audio/'))

        # Fetch WAV bytes
        code, wav = self._req('GET', job['result']['audio_url'], raw_out=True)
        self.assertEqual(code, 200)
        self.assertEqual(wav[:4], b'RIFF')

        # Grant pack credits so we can run 6-stem studio pack (4 credits)
        server._credits.grant_pack('guest:127.0.0.1', 10, 'test_pack')
        code, psub = self._req('POST', '/api/music/submit', {
            'task_type': 'extract_pack', 'src_job_id': job['id'],
        })
        self.assertEqual(code, 202)
        pjob = self._poll_music(psub['job']['id'])
        self.assertEqual(pjob['status'], 'done')
        self.assertEqual(pjob['checkpoint'], 'acestep-v15-xl-base')
        self.assertIn('vocals', pjob['result']['stems'])
        code, zbytes = self._req('GET', pjob['result']['stems_zip_url'], raw_out=True)
        self.assertEqual(code, 200)
        with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
            self.assertIn('drums.wav', zf.namelist())
            self.assertIn('vocals.wav', zf.namelist())

    def test_mcp_and_rest_v1_music_tools(self):
        auth = {'Authorization': f'Bearer {self.api_key}'}
        # REST POST /v1/music
        code, j = self._req('POST', '/v1/music', {
            'task_type': 'text2music', 'caption': 'upbeat synth pop 120 bpm in G major', 'duration': 10,
        }, headers=auth)
        self.assertEqual(code, 202)
        self.assertEqual(j['checkpoint'], 'acestep-v15-xl-turbo')

        # MCP tools/call make_music + get_music_job
        code, mcp_res = self._req('POST', '/mcp', {
            'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
            'params': {'name': 'make_music', 'arguments': {'caption': 'lo-fi podcast bed', 'instrumental': True, 'duration': 10}},
        }, headers=auth)
        self.assertEqual(code, 200)
        payload = json.loads(mcp_res['result']['content'][0]['text'])
        self.assertIn('id', payload)
        done = self._poll_music(payload['id'])
        self.assertEqual(done['status'], 'done')


if __name__ == '__main__':
    unittest.main()
