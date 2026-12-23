"""Personal, loopback-only Voxa Speak companion. Never serve this via a proxy."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import os
import secrets
import webbrowser
from threading import Lock

import private_voice

BASE = Path(__file__).parent
HOST = "127.0.0.1:49375"
ORIGIN = "http://" + HOST
BUSY = Lock()
TOKEN = secrets.token_hex(32)


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, *args):
        pass

    def reply(self, code, data, mime="application/json"):
        if isinstance(data, dict):
            data = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; media-src blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        if self.headers.get("Host") != HOST:
            return self.reply(403, {})
        if self.path == "/":
            return self.reply(200, (BASE / "index.html").read_bytes().replace(b"SESSION_TOKEN", TOKEN.encode()), "text/html; charset=utf-8")
        if self.path in ("/panel.js", "/local.js"):
            return self.reply(200, (BASE / self.path[1:]).read_bytes(), "text/javascript")
        return self.reply(404, {})

    def do_POST(self):
        if (self.path != "/api/pokka" or self.headers.get("Host") != HOST
                or self.headers.get("Origin") != ORIGIN
                or self.headers.get("Content-Type") != "application/json"
                or self.headers.get("X-Voxa-Session") != TOKEN):
            return self.reply(403, {})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 350000:
                return self.reply(413, {"error": "Invalid request size."})
            body = json.loads(self.rfile.read(size))
            with BUSY:
                result = private_voice.request(body)
        except private_voice.VoiceError as error:
            return self.reply(400, {"error": str(error)})
        except Exception:
            return self.reply(400, {"error": "Local voice request failed. Check the model and recording."})
        return self.reply(200, result)


if __name__ == "__main__":
    os.umask(0o077)
    with ThreadingHTTPServer(("127.0.0.1", 49375), Handler) as server:
        print(f"Voxa Speak · {ORIGIN} · Ctrl+C to stop", flush=True)
        webbrowser.open(ORIGIN)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
