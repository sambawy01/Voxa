import base64
import io
import json
import math
import os
import struct
import sys
import tempfile
import unittest
import wave
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dpr100_store
import server
from test_server import ServerTestCase


def _make_wav(freq=220.0, seconds=3.0, amp=0.5, sr=22050):
    buf = io.BytesIO()
    n = int(sr * seconds)
    with wave.open(buf, 'wb') as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            beat_env = 1.0 if (i % int(sr * 0.5)) < int(sr * 0.1) else 0.35
            v = int(32767 * amp * beat_env * math.sin(2 * math.pi * freq * i / sr))
            frames += struct.pack('<hh', v, v)
        wf.writeframes(bytes(frames))
    return buf.getvalue()


class DPR100LiveTest(ServerTestCase):
    def setUp(self):
        super().setUp()
        self._old_dpr = server._dpr100
        self._dpr_tmp = tempfile.TemporaryDirectory()
        server._dpr100 = dpr100_store.DPR100Store(os.path.join(self._dpr_tmp.name, 'dpr100_live.db'))

    def tearDown(self):
        server._dpr100 = self._old_dpr
        self._dpr_tmp.cleanup()
        super().tearDown()

    def test_submit_and_live_summary(self):
        code, _, body = self.req('/api/benchmark/live')
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)['total_runs'], 0)

        code, _, body = self.req('/api/benchmark/submit', {
            'source': 'cli',
            'model_id': 'suno_v45',
            'genre_id': 'g1_deep_house',
            'cond_score': 71.5,
            'kagn_score': 74.0,
            'grade': 'B',
            'bpm': 124.0,
            'target_bpm': 124.0,
            'true_peak_dbtp': -0.8,
            'lufs': -11.5,
        })
        self.assertEqual(code, 201)
        self.assertTrue(json.loads(body)['ok'])

        code, _, body = self.req('/api/benchmark/live')
        self.assertEqual(code, 200)
        live = json.loads(body)
        self.assertEqual(live['total_runs'], 1)
        self.assertEqual(live['models'][0]['model_id'], 'suno_v45')
        self.assertEqual(live['models'][0]['cond_mean'], 71.5)
        self.assertEqual(live['models'][0]['clip_hits'], 0)

        code, _, _ = self.req('/api/benchmark/submit', {
            'model_id': 'suno_v45',
            'cond_score': 150.0,
        })
        self.assertEqual(code, 400)

    def test_audit_single_track_and_model_fingerprint(self):
        wav = _make_wav(freq=174.61, seconds=3.0, amp=0.55)
        code, _, body = self.req('/api/benchmark/audit', {
            'files': [{'name': 'test_song.wav', 'data_b64': base64.b64encode(wav).decode('ascii')}],
            'target_bpm': 120,
            'target_key': 'F minor',
            'model_id': 'auto',
            'submit_live': True,
        })
        self.assertEqual(code, 200)
        rep = json.loads(body)
        self.assertEqual(rep['mode'], 'single_track')
        self.assertFalse(rep['native_multitrack'])
        self.assertTrue(0.0 <= rep['dpr100_score'] <= 100.0)
        self.assertIn('top_label', rep['fingerprint'])
        self.assertEqual(len(rep['fingerprint']['candidates']), 5)
        self.assertTrue(rep['submitted_live'])

        _, _, live_body = self.req('/api/benchmark/live')
        self.assertEqual(json.loads(live_body)['total_runs'], 1)

    def test_audit_stems_zip_unlocks_native_multitrack(self):
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, 'w') as zf:
            zf.writestr('drums.wav', _make_wav(freq=110.0, seconds=2.0, amp=0.45))
            zf.writestr('synth.wav', _make_wav(freq=440.0, seconds=2.0, amp=0.35))
        code, _, body = self.req('/api/benchmark/audit', {
            'files': [{'name': 'stems_pack.zip', 'data_b64': base64.b64encode(zbuf.getvalue()).decode('ascii')}],
            'submit_live': False,
        })
        self.assertEqual(code, 200)
        rep = json.loads(body)
        self.assertEqual(rep['mode'], 'stems_pack')
        self.assertTrue(rep['native_multitrack'])
        self.assertEqual(rep['stem_count'], 2)
        self.assertGreater(rep['pillars']['p4_multitrack'], 5.0)
        self.assertFalse(rep['submitted_live'])


if __name__ == '__main__':
    unittest.main()
