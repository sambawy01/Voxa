import io
import json
import sys
import threading
import unittest
import zipfile
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'web' / 'pokka'))
import local
import private_voice as voice


class PrivateVoiceTests(unittest.TestCase):
    def test_fail_closed(self):
        for body in (dict(model='other', action='status'),
                     dict(model='mini', action='install', text='private'),
                     dict(model='mini', action='render', variety='ar-EG', text='hello', pcm='A'*320000),
                     dict(model='pokka', action='render', variety='ar-EG', text='hello', pcm='A'*320000, consent=True),
                     dict(model='pokka', action='render', variety='ar-EG', text='a'*501)):
            with self.assertRaises(voice.VoiceError):
                voice.request(body)

    def test_isolation(self):
        with local.ThreadingHTTPServer(('127.0.0.1', 0), local.Handler) as http:
            worker = threading.Thread(target=http.serve_forever, daemon=True)
            worker.start()
            def send(**overrides):
                conn = HTTPConnection(*http.server_address, timeout=5)
                headers = {'Origin':local.ORIGIN,'Host':local.HOST,'Content-Type':'application/json',
                           'X-Voxa-Session':local.TOKEN}
                headers.update(overrides)
                conn.request('POST', '/api/pokka', json.dumps(dict(model='mini', action='status')), headers)
                response = conn.getresponse()
                self.assertIsNone(response.getheader('Access-Control-Allow-Origin'))
                response.read()
                conn.close()
                return response.status
            try:
                self.assertEqual(send(Origin='https://example.org'), 403)
                self.assertEqual(send(Host='example.org'), 403)
                self.assertEqual(send(**{'X-Voxa-Session':'wrong'}), 403)
                self.assertEqual(send(), 200)
            finally:
                http.shutdown()
                worker.join()

    def test_download(self):
        import server
        endpoint = object.__new__(server.Handler)
        endpoint.path = '/voxa-pokka.zip'
        endpoint.headers = {}
        with patch.object(endpoint, '_send') as respond:
            endpoint._get()
        code, payload, mime, _ = respond.call_args.args
        self.assertEqual((code, mime), (200, 'application/zip'))
        with zipfile.ZipFile(io.BytesIO(payload)) as package:
            self.assertIsNone(package.testzip())
            self.assertEqual(len(package.infolist()),8)
            self.assertTrue(package.getinfo('Voxa Speak/Voxa Speak.command').external_attr >> 16 & 0o100)
            self.assertFalse(any(name.endswith(('.wav','.m4a','.key','.pyc')) for name in package.namelist()))


if __name__ == '__main__':
    unittest.main()
