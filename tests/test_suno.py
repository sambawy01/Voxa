import hashlib
import io
import json
import os
import tempfile
import unittest
import uuid
import wave
import zipfile
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import suno


def fixture():
    b = io.BytesIO()
    with wave.open(b, "wb") as f:
        f.setparams((2, 2, 8000, 0, "NONE", ""))
        f.writeframes(b"\x01\x02\x03\x04" * 16000)
    return b.getvalue()


class TestSuno(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = tmp.name + "/db"
        env = patch.dict(
            os.environ,
            SUNO_STORAGE_KEY=suno.Fernet.generate_key().decode(),
            SUNO_ORIGIN="https://studio.example",
            SUNO_DB=self.db,
            SUNO_CLIENT_ID="app",
        )
        env.start()
        self.addCleanup(env.stop)
        self.f = suno.Forge("tester")
        self.body = dict(
            approve=True, key=str(uuid.uuid4()), style="House 128 BPM", model="v6.1"
        )
        self.calls = []

    def rpc(self, name, **args):
        self.calls.append((name, args))
        return {
            "account-usage": dict(
                allowed_models=["v6.1"], suno_account=dict(credits_remaining=24)
            ),
            "audio-retrieve": dict(status="complete"),
            "audio-create": dict(clip_ids=["a", "b"]),
            "audio-download": dict(requires_credit=True),
        }[name]

    def test_pkce_and_replay(self):
        params = parse_qs(urlsplit(self.f.handle("connect", {})["url"]).query)
        self.assertEqual(params["code_challenge_method"], ["S256"])
        flow = dict(state=params["state"][0], code="mock")
        with self.assertRaises(suno.Error):
            suno.Forge("other").handle("callback", flow)
        with patch.object(self.f, "exchange") as exchange:
            self.f.handle("callback", flow)
            verifier = exchange.call_args.kwargs["code_verifier"]
            self.assertEqual(
                params["code_challenge"][0],
                suno.base64.urlsafe_b64encode(
                    hashlib.sha256(verifier.encode()).digest()
                )
                .decode()
                .rstrip("="),
            )
        with self.assertRaises(suno.Error):
            self.f.handle("callback", flow)
        self.f.put("token", "sensitive-token")
        self.assertNotIn(b"sensitive-token", Path(self.db).read_bytes())
        self.assertIsNone(suno.Forge("other").get("token"))

    def test_consent_and_isolation(self):
        self.f.rpc = self.rpc
        for change in [
            dict(approve=False),
            dict(pair="made-up"),
            dict(model="unsupported"),
        ]:
            with self.assertRaises(suno.Error):
                self.f.handle("create", {**self.body, **change})
        a = self.f.handle("create", self.body)
        self.assertEqual(self.f.handle("create", self.body), a)
        calls = [args for name, args in self.calls if name == "audio-create"]
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0]["instrumental"])
        with self.assertRaises(suno.Error):
            suno.Forge("other").handle("import", dict(clip="a"))
        with self.assertRaises(suno.Error):
            self.f.handle("import", dict(clip="a", confirm=True))
        self.assertTrue(self.f.handle("import", dict(clip="a"))["requires_credit"])
        with self.assertRaises(suno.Error):
            self.f.handle("import", dict(clip="b", confirm=True))
        self.f.handle("import", dict(clip="a", confirm=True))
        self.assertTrue(self.calls[-1][1]["confirm"])

    def test_timeout_reuses_provider_key(self):
        def fail(name, **args):
            value = self.rpc(name, **args)
            if name == "audio-create":
                raise TimeoutError
            return value

        self.f.rpc = fail
        with self.assertRaises(TimeoutError):
            self.f.handle("create", self.body)
        self.f.rpc = self.rpc
        with self.assertRaises(suno.Error):
            self.f.handle("create", dict(self.body, key=str(uuid.uuid4())))
        self.f.handle("create", self.body)
        ids = [a["idempotency_key"] for n, a in self.calls if n == "audio-create"]
        self.assertEqual(ids, [ids[0]] * 2)

    def test_archive(self):
        data = fixture()
        with patch.object(suno.httpx, "stream") as stream:
            stream.return_value.__enter__.return_value = suno.httpx.Response(
                200, content=data
            )
            wav, info = suno.download("https://cdn1.suno.com/song.wav")
        self.assertEqual(info["sample_rate"], 8000)
        blob = suno.package(wav, dict(request=self.body, native_multitrack=False))
        end = 4 + int.from_bytes(blob[:4], "big")
        meta = json.loads(blob[4:end])
        self.assertEqual(meta["tempo"], 128)
        with zipfile.ZipFile(io.BytesIO(blob[end:])) as z:
            self.assertEqual(z.read("audio/01_Master.wav"), data)
            self.assertFalse(
                json.loads(z.read("voxa/dpr.json"))["session"]["provenance"][
                    "native_multitrack"
                ]
            )
        for url in (
            "http://cdn.suno.com/file",
            "https://localhost/",
            "https://suno.com.example.org/",
        ):
            with self.assertRaises(suno.Error):
                suno.download(url)
