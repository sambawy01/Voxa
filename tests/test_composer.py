"""Unit and HTTP tests for Voxa 3D Composer Studio (/composer and /api/composer/intent)."""
import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import composer_intent  # noqa: E402
import server  # noqa: E402


class ComposerIntentParserTest(unittest.TestCase):
    def test_genre_preset_switch(self):
        res = composer_intent.parse_rule_intent('Switch to disco groove')
        self.assertEqual(res['event'], 'voice.prompt')
        self.assertEqual(res['engine'], 'rules')
        self.assertIn({'action': 'set_genre', 'genre': 'disco'}, res['actions'])

    def test_bpm_explicit_and_relative(self):
        res = composer_intent.parse_rule_intent('Make it 128 bpm')
        self.assertIn({'action': 'set_bpm', 'bpm': 128}, res['actions'])

        faster = composer_intent.parse_rule_intent('Speed up a bit', {'bpm': 122})
        self.assertIn({'action': 'set_bpm', 'bpm': 126}, faster['actions'])

        slower = composer_intent.parse_rule_intent('Slow down', {'bpm': 122})
        self.assertIn({'action': 'set_bpm', 'bpm': 118}, slower['actions'])

    def test_key_switch(self):
        res = composer_intent.parse_rule_intent('Change key to F minor')
        self.assertIn({'action': 'set_key', 'key': 'Fm'}, res['actions'])

    def test_breakdown_and_drop(self):
        bd = composer_intent.parse_rule_intent('Give me an 8 bar breakdown')
        self.assertIn({'action': 'breakdown', 'bars': 8}, bd['actions'])

        drop = composer_intent.parse_rule_intent('Hit the drop on beat 1')
        self.assertIn({'action': 'drop'}, drop['actions'])

    def test_lane_add_pattern_mute_and_solo(self):
        add = composer_intent.parse_rule_intent('Bring in a funky octave bassline')
        self.assertIn({'action': 'set_lane', 'lane': 'bass', 'active': True, 'pattern': 1}, add['actions'])

        mute = composer_intent.parse_rule_intent('Mute the drums and hats')
        self.assertIn({'action': 'set_lane', 'lane': 'drums', 'active': False}, mute['actions'])
        self.assertIn({'action': 'set_lane', 'lane': 'perc', 'active': False}, mute['actions'])

        solo = composer_intent.parse_rule_intent('Solo the chords and bass')
        self.assertEqual(solo['actions'][0]['action'], 'solo_lanes')
        self.assertEqual(set(solo['actions'][0]['lanes']), {'chords', 'bass'})

    def test_flamenco_guitar_and_oud_timbre(self):
        flamenco = composer_intent.parse_rule_intent('add the flamenco guitar')
        self.assertEqual(flamenco['engine'], 'rules')
        self.assertNotIn('set_genre', [a['action'] for a in flamenco['actions']])
        self.assertIn(
            {'action': 'set_lane', 'lane': 'arp', 'active': True, 'pattern': 4, 'timbre': 'flamenco'},
            flamenco['actions'],
        )

        oud = composer_intent.parse_rule_intent('Add cairo oud')
        self.assertIn(
            {'action': 'set_lane', 'lane': 'arp', 'active': True, 'pattern': 5, 'timbre': 'oud'},
            oud['actions'],
        )

        piano = composer_intent.parse_rule_intent('Add grand piano')
        self.assertIn(
            {'action': 'set_lane', 'lane': 'chords', 'active': True, 'pattern': 4, 'timbre': 'piano'},
            piano['actions'],
        )

        # Voice-to-text homophone: "baseline" must match ONLY bass and never touch chords/other lanes
        baseline = composer_intent.parse_rule_intent('add a baseline')
        self.assertEqual(baseline['engine'], 'rules')
        self.assertEqual(baseline['actions'], [{'action': 'set_lane', 'lane': 'bass', 'active': True}])

    def test_filter_reverb_world_and_transport(self):
        filt = composer_intent.parse_rule_intent('Close the filter underwater and add more reverb')
        self.assertEqual(filt['quantize'], 'immediate')
        self.assertIn({'action': 'set_filter', 'cutoff': 680}, filt['actions'])
        self.assertIn({'action': 'set_reverb', 'wet': 0.65}, filt['actions'])

        world = composer_intent.parse_rule_intent('Switch to disco mirror visual world')
        self.assertIn({'action': 'set_world', 'world': 'disco'}, world['actions'])

        stop = composer_intent.parse_rule_intent('Stop')
        self.assertIn({'action': 'transport', 'playing': False}, stop['actions'])


class ComposerHttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def _url(self, path: str) -> str:
        return f'http://127.0.0.1:{self.port}{path}'

    def test_composer_page_and_script_served(self):
        with urllib.request.urlopen(self._url('/composer'), timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIsNone(resp.headers.get('Cross-Origin-Embedder-Policy'))
            html = resp.read().decode('utf-8')
            self.assertIn('3D Composer Studio', html)
            self.assertIn('/composer.js', html)

        with urllib.request.urlopen(self._url('/composer.js'), timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            js = resp.read().decode('utf-8')
            self.assertIn('exportMultitrackMidi', js)
            self.assertIn('trigSalamanderNote', js)

        with urllib.request.urlopen(self._url('/samples/salamander/C4.mp3'), timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get('Content-Type'), 'audio/mpeg')
            self.assertGreater(len(resp.read()), 10000)

    def test_composer_intent_endpoint_ok_and_bad_request(self):
        payload = json.dumps({
            'transcript': 'Bring in warm rhodes chords and open the filter',
            'state': {'bpm': 123, 'key': 'Am'},
        }).encode('utf-8')
        req = urllib.request.Request(
            self._url('/api/composer/intent'),
            data=payload,
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode('utf-8'))
            self.assertEqual(data['event'], 'voice.prompt')
            self.assertTrue(len(data['actions']) >= 2)

        bad_req = urllib.request.Request(
            self._url('/api/composer/intent'),
            data=json.dumps({'transcript': '   '}).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(bad_req, timeout=5)
        self.assertEqual(cm.exception.code, 400)


if __name__ == '__main__':
    unittest.main()
