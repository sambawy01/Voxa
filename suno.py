"""Private, single-volume Suno MCP adapter for the Forge server."""

import asyncio
import base64
import hashlib
import io
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet

RESOURCE = "https://api.suno.com/mcp"
OAUTH = "https://studio-api-prod.suno.com/api/v2/external/oauth/"
SCOPES = "api:v0 profile:read library:read credits:spend download offline_access"
PLAN_HASH = "9876cfd0f44319091cf58def4f33ccd2e9034e4ff9f22cb407c439676a119731"
LOCKS = [threading.Lock() for _ in range(64)]


class Error(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def require(condition, message="Invalid request", status=400):
    if not condition:
        raise Error(message, status)


async def call(token, name, args):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with httpx.AsyncClient(
        headers={"Authorization": "Bearer " + token}, follow_redirects=False, timeout=60
    ) as client:
        async with streamable_http_client(RESOURCE, http_client=client) as (
            reader,
            writer,
            _,
        ):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                tools = {
                    t.name.replace("_", "-"): t.name
                    for t in (await session.list_tools()).tools
                }
                result = await session.call_tool(tools[name], args)
                data = result.structuredContent
                if not data:
                    raw = next(p.text for p in result.content if p.type == "text")
                    try:
                        data = json.loads(raw)
                    except ValueError:
                        data = {"error": raw}
                if (
                    name == "audio-download"
                    and "requires_credit" in json.dumps(data)
                    and data.get("requires_credit") is not False
                ):
                    return {"requires_credit": True}
                if name == "audio-download" and data.get("status") == "processing":
                    return {"processing": True}
                if result.isError or data.get("error"):
                    return {"failed": True}
                return data


def download(url):
    import numpy as np
    import soundfile as sf

    target = urlsplit(url)
    require(
        target.scheme == "https"
        and target.hostname
        and target.hostname.endswith((".suno.com", ".suno.ai"))
        and target.port in (None, 443)
        and not target.username,
        "Unrecognized Suno download host",
        502,
    )
    buf = io.BytesIO()
    with httpx.stream("GET", url, timeout=60, follow_redirects=False) as resp:
        require(resp.status_code == 200, "WAV unavailable", 502)
        for chunk in resp.iter_bytes():
            require(
                buf.tell() + len(chunk) <= 160_000_000, "WAV exceeds import limit", 413
            )
            buf.write(chunk)
    buf.seek(0)
    with sf.SoundFile(buf) as f:
        require(
            f.format in ("WAV", "WAVEX")
            and f.channels in (1, 2)
            and 8000 <= f.samplerate <= 192000
            and 0 < f.frames <= 1200 * f.samplerate,
            "Invalid WAV",
            422,
        )
        for block in f.blocks(blocksize=65536, dtype="float32"):
            require(np.isfinite(block).all(), "Non-finite samples", 422)
        info = dict(
            duration=f.frames / f.samplerate,
            channels=f.channels,
            sample_rate=f.samplerate,
            encoding=f.subtype,
            container="wav",
        )
    return buf.getvalue(), info


class Forge:
    def __init__(self, user):
        self.user = str(user)
        self.origin = os.environ["SUNO_ORIGIN"].rstrip("/")
        require(
            re.fullmatch(
                r"https://[a-zA-Z0-9.-]+(:\d+)?|http://localhost:\d+", self.origin
            ),
            "Invalid origin",
        )
        self.redirect = self.origin + "/api/suno/callback"
        self.cipher = Fernet(os.environ["SUNO_STORAGE_KEY"].encode())
        self.db = os.getenv("SUNO_DB", "/data/forge-suno.sqlite")
        with closing(sqlite3.connect(self.db)) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS vault (owner TEXT, k TEXT, v BLOB, PRIMARY KEY(owner,k))"
            )
        self.plan = []
        if self.user == os.getenv("SUNO_RESEARCH_USER"):
            raw = Path(os.environ["SUNO_PLAN"]).read_bytes()
            require(
                hashlib.sha256(raw).hexdigest() == PLAN_HASH,
                "Research plan has changed",
                409,
            )
            self.plan = json.loads(raw)

    def get(self, k, default=None):
        with closing(sqlite3.connect(self.db)) as db:
            row = db.execute(
                "SELECT v FROM vault WHERE owner=? AND k=?", (self.user, k)
            ).fetchone()
        if not row:
            return default
        owner, key, value = json.loads(self.cipher.decrypt(row[0]))
        require((owner, key) == (self.user, k), "Invalid record")
        return value

    def put(self, k, v):
        blob = self.cipher.encrypt(json.dumps([self.user, k, v]).encode())
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO vault VALUES (?,?,?)", (self.user, k, blob)
            )

    def exchange(self, **params):
        payload = dict(
            client_id=os.environ["SUNO_CLIENT_ID"], resource=RESOURCE, **params
        )
        if os.getenv("SUNO_CLIENT_SECRET"):
            payload["client_secret"] = os.environ["SUNO_CLIENT_SECRET"]
        response = httpx.post(OAUTH + "token/", data=payload, timeout=20)
        if not response.is_success:
            try:
                error = response.json().get("error")
            except (ValueError, AttributeError):
                error = None
            reason = {
                "invalid_grant": "The Suno code expired or was already used. Start a fresh sign-in.",
                "invalid_client": "Suno rejected the Forge client registration.",
                "invalid_target": "Suno rejected the requested resource.",
                "invalid_scope": "Suno rejected the requested permissions.",
            }.get(error, f"Suno token exchange failed (HTTP {response.status_code}).")
            raise Error(reason, 401)
        data = response.json()
        self.put(
            "token",
            dict(
                access=data["access_token"],
                refresh=data.get("refresh_token") or params.get("refresh_token"),
                expiry=time.time() + int(data.get("expires_in", 3600)),
            ),
        )

    def rpc(self, name, **args):
        token = self.get("token")
        require(token, "Connect Suno first", 401)
        if token["expiry"] < time.time() + 60:
            require(token["refresh"], "Reconnect Suno", 401)
            self.exchange(grant_type="refresh_token", refresh_token=token["refresh"])
            token = self.get("token")
        data = asyncio.run(
            asyncio.wait_for(call(token["access"], name, args), timeout=90)
        )
        require(
            not data.get("failed"),
            "Suno could not complete this request. Check your plan and connection.",
            502,
        )
        return data

    def handle(self, action, body):
        if action == "connect":
            # Local state only. A slow provider balance lookup must not block consent.
            return self._handle(action, body)
        with LOCKS[hash(self.user) % len(LOCKS)]:
            return self._handle(action, body)

    def _handle(self, action, body):
        if action == "connect":
            state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
            self.put("flow", [state, verifier, time.time()])
            challenge = (
                base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                .decode()
                .rstrip("=")
            )
            return dict(
                url=OAUTH
                + "authorize/?"
                + urlencode(
                    dict(
                        client_id=os.environ["SUNO_CLIENT_ID"],
                        redirect_uri=self.redirect,
                        response_type="code",
                        resource=RESOURCE,
                        scope=SCOPES,
                        state=state,
                        code_challenge=challenge,
                        code_challenge_method="S256",
                    )
                )
            )
        if action == "callback":
            flow = self.get("flow")
            require(
                flow
                and time.time() - flow[2] < 600
                and secrets.compare_digest(flow[0], body.get("state", ""))
                and body.get("code"),
                "Expired or invalid sign-in",
            )
            self.put("flow", None)
            self.exchange(
                grant_type="authorization_code",
                code=body["code"],
                code_verifier=flow[1],
                redirect_uri=self.redirect,
            )
            return {"connected": True}
        if action == "disconnect":
            token = self.get("token")
            self.put("token", None)
            self.put("flow", None)
            revoked = True
            if token:
                for value in filter(None, [token["refresh"], token["access"]]):
                    try:
                        res = httpx.post(
                            OAUTH + "revoke_token/",
                            data=dict(
                                token=value, client_id=os.environ["SUNO_CLIENT_ID"]
                            ),
                            timeout=8,
                        )
                        revoked &= res.is_success
                    except httpx.HTTPError:
                        revoked = False
            return dict(connected=False, revoked=revoked)
        history = self.get("jobs", [])
        if action == "status":
            if not self.get("token"):
                return dict(connected=False)
            usage = self.rpc("account-usage")
            a = usage["suno_account"]
            return dict(
                connected=True,
                credits=a["credits_remaining"],
                downloads=a.get("download_credits_remaining"),
                models=usage["allowed_models"],
                jobs=history,
                next=self.next_pair(history),
            )
        if action == "create":
            return self.create(history, body)
        clip = body.get("clip")
        job = next((j for j in history if clip in j.get("clip_ids", [])), None)
        require(job, "Unknown clip", 404)
        if action == "poll":
            data = self.rpc("audio-retrieve", id=clip)
            return dict(status=data["status"])
        require(action == "import", "Unknown action", 404)
        details = self.rpc("audio-retrieve", id=clip)
        require(
            details.get("status") == "complete",
            "Wait for the finished WAV and try again.",
            409,
        )
        metadata = details.get("metadata") or {}
        reported = metadata.get("model") or details.get("model")
        args = dict(id=clip, format="wav")
        if body.get("confirm") is True:
            prior = self.get("unlock")
            require(
                prior and prior[0] == clip and time.time() - prior[1] < 300,
                "Check download cost first",
            )
            self.put("unlock", None)
            args["confirm"] = True
        data = self.rpc("audio-download", **args)
        if data.get("requires_credit"):
            self.put("unlock", [clip, time.time()])
            return dict(requires_credit=True)
        require(
            not data.get("processing"),
            "Suno is preparing the WAV. Retry import shortly.",
            409,
        )
        wav, info = download(data.get("url") or data["download_url"])
        idx = job["clip_ids"].index(clip)
        slot = job["slots"][idx]
        audit = dict(
            provider="suno",
            clip_id=clip,
            clip_ids=job["clip_ids"],
            request=job["args"],
            job=slot,
            pair=job["pair"],
            created_at=job["time"],
            native_multitrack=False,
            reported_model=reported,
            provider_seed=metadata.get("seed"),
            settings={
                k: metadata[k]
                for k in ("controls", "negative_style", "max_mode")
                if k in metadata
            },
            seed_sent=False,
            sha256=hashlib.sha256(wav).hexdigest(),
            **info,
        )
        return wav, audit

    def next_pair(self, history):
        done = {j["pair"] for j in history if j.get("clip_ids")}
        return next((p for p in self.plan if p["id"] not in done), None)

    def create(self, history, body):
        require(body.get("approve") is True, "Generation requires approval")
        try:
            key = str(uuid.UUID(str(body.get("key"))))
        except ValueError:
            raise Error("Invalid request identifier") from None
        existing = next((j for j in history if j["key"] == key), None)
        if existing and existing.get("clip_ids"):
            return existing
        if existing:
            job = existing
        else:
            pending = [j for j in history if not j.get("clip_ids")]
            require(not pending, "Resolve the pending request first", 409)
            pair = body.get("pair")
            if pair:
                p = self.next_pair(history)
                require(p and pair == p["id"], "Unexpected research pair", 409)
                args, slots = p["args"], p["jobs"]
            else:
                args = {
                    k: body.get(k, "") for k in ("title", "style", "lyrics", "model")
                }
                require(
                    all(
                        isinstance(v, str) and len(v) <= n
                        for v, n in zip(args.values(), (100, 1000, 5000, 60))
                    )
                )
                require(args["style"].strip(), "Add a style")
                if not args["lyrics"].strip():
                    del args["lyrics"]
                    args["instrumental"] = True
                slots = []
            usage = self.rpc("account-usage")
            require(
                args["model"] in usage["allowed_models"]
                and usage["suno_account"]["credits_remaining"] > 0,
                "Model or credits unavailable",
            )
            job = dict(
                key=key,
                pair=pair,
                args=args,
                slots=(slots + [None, None])[:2],
                time=int(time.time()),
                request_id=str(uuid.uuid4()),
            )
            history.insert(0, job)
            self.put("jobs", history)
        result = self.rpc(
            "audio-create", idempotency_key=job["request_id"], **job["args"]
        )
        ids = result["clip_ids"]
        require(
            isinstance(ids, list)
            and len(ids) == 2
            and len(set(ids)) == 2
            and all(isinstance(i, str) and i for i in ids),
            "Unexpected response. Review Suno before retrying.",
            502,
        )
        job["clip_ids"] = ids
        self.put("jobs", history)
        return job


def package(wav, audit):
    """Length-prefixed metadata followed by one stored DAWproject with the original WAV."""
    import zipfile

    import music

    title = re.sub(r"[\x00-\x1f]", "", audit["request"].get("title") or "Suno")
    match = re.search(r"\b([1-2]?\d\d)\s*bpm\b", audit["request"]["style"], re.I)
    tempo = int(match[1]) if match and int(match[1]) > 0 else 120
    session = dict(
        meter=4, tempo_source="prompt" if match else "default", provenance=audit
    )
    project = music.build_dawproject_bytes(title, tempo, {"Master": wav}, audit=session)
    with zipfile.ZipFile(io.BytesIO(project)) as z:
        entry = z.infolist()[0]
        offset = (
            entry.header_offset + 30 + len(entry.filename.encode()) + len(entry.extra)
        )
        require(
            entry.compress_type == zipfile.ZIP_STORED
            and memoryview(project)[offset : offset + len(wav)] == wav,
            "Archive mismatch",
            500,
        )
    preview = music.compute_dpr100_quick(wav, native_multitrack=False)
    meta = json.dumps(
        dict(
            audit=audit,
            offset=offset,
            size=len(wav),
            title=title,
            tempo=tempo,
            preview=preview,
        ),
        allow_nan=False,
    ).encode()
    return len(meta).to_bytes(4, "big") + meta + project


def serve(h, action):
    headers = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"}
    try:
        user = h._identity().user
        require(user, "Sign in to Voxa first", 403)
        origin = os.getenv("SUNO_ORIGIN", "").rstrip("/")
        require(
            origin and os.getenv("SUNO_STORAGE_KEY") and os.getenv("SUNO_CLIENT_ID"),
            "Suno is not configured on this Forge server.",
            503,
        )
        require(
            h.headers.get("Origin") == origin
            and h.headers.get_content_type() == "application/json",
            "Same-origin JSON required",
            403,
        )
        body = h._small_json(32768)
        result = Forge(user).handle(action, body)
        if isinstance(result, tuple):
            return h._send(200, package(*result), "application/octet-stream", headers)
        return h._send(200, result, extra=headers)
    except Error as e:
        return h._send(e.status, {"error": str(e)}, extra=headers)
    except Exception:
        # Never log raw OAuth, provider or audio responses.
        return h._send(
            502,
            {"error": "Suno request failed. Refresh before retrying."},
            extra=headers,
        )

def finish_login(h):
    """Complete the cookie-authenticated redirect without loading the studio or a second POST."""
    import html
    headers = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
               "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"}
    try:
        query = parse_qs(urlsplit(h.path).query)
        require("error" not in query, "Suno authorization was cancelled.")
        user = h._identity().user
        require(user, "Your Forge session expired. Sign back in to Forge before connecting Suno.")
        require(all(len(query.get(k, [])) == 1 for k in ("code", "state")), "Missing Suno sign-in details.")
        Forge(user).handle("callback", {k:query[k][0] for k in ("code", "state")})
        return h._send(303, b"", extra={**headers, "Location": "/music?connected=suno#suno"})
    except Error as exc:
        reason = str(exc)
    except httpx.TimeoutException:
        reason = "The Suno token server timed out. Please start a fresh sign-in."
    except httpx.HTTPError:
        reason = "Forge could not reach the Suno token server."
    except Exception:
        reason = "Forge could not store the Suno authorization."
    return h._send(200, '<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1">'
                   '<title>Forge · Suno</title><body style="background:#101114;color:white;font:18px system-ui;padding:8%">'
                   '<h1>Sign-in unfinished</h1><p role="status">' + html.escape(reason) +
                   '</p><a style="color:#e4b574" href="/music#suno">Return to Forge</a></body>',
                   'text/html; charset=utf-8', headers)
