import base64
import hashlib
import os
from unittest.mock import patch

import test_music


class LibraryHTTP(test_music.MusicHTTPAndMCPTest):
    @patch.dict(os.environ, VOXA_SESSION_SECRET="test-key")
    def test_transfer(self):
        server = test_music.server
        self.addCleanup(setattr, server, "DATA_DIR", server.DATA_DIR)
        server.DATA_DIR = self.td.name

        def call(headers, **body):
            return self._req("POST", "/api/library", body, headers)

        self.assertEqual(call({}, action="list")[0], 401)
        uid = server._credits.register_user("qa@example.com", "test-only")["id"]
        headers = {"Authorization": "Bearer " + test_music.credits_store.sign_session(uid, "test-key"),
                   "Origin": self.base}
        self.assertEqual(call(dict(headers, Origin="https://example.com"), action="list")[0], 403)
        raw = b"RIFF0000WAVE" + bytes(1000)
        key = hashlib.sha256(raw).hexdigest()
        audio = base64.b64encode(raw).decode()
        self.assertEqual(call(headers, action="put", audio=audio, index=0, last=True, id=key),
                         (200, {"saved": True}))
        self.assertEqual(call(headers, action="get", index=0, id=key)[1]["audio"], audio)
