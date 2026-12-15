import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dpr100_store
import server
from test_server import ServerTestCase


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

        # Invalid score rejected with 400
        code, _, _ = self.req('/api/benchmark/submit', {
            'model_id': 'suno_v45',
            'cond_score': 150.0,
        })
        self.assertEqual(code, 400)


if __name__ == '__main__':
    unittest.main()
