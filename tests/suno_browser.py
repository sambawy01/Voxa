"""Offline end-to-end smoke test using a real local server and stubbed Suno responses."""

import json
import os
import shutil
import tempfile
import threading
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from expansion.suno import plan, verify
from playwright.sync_api import sync_playwright
from test_suno import fixture

import server
import suno

tmp = tempfile.TemporaryDirectory()
root = Path(tmp.name)
server.DATA_DIR = str(root)

(root / "plan.json").write_text(
    json.dumps(list(plan()), ensure_ascii=False, indent=2) + "\n"
)
srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
base = "http://localhost:" + str(srv.server_port)
os.environ.update(
    SUNO_STORAGE_KEY=suno.Fernet.generate_key().decode(),
    SUNO_ORIGIN=base,
    SUNO_DB=str(root / "db"),
    SUNO_CLIENT_ID="test",
    SUNO_RESEARCH_USER="tester",
    SUNO_PLAN=str(root / "plan.json"),
)
server.Handler._identity = lambda self: server.Identity("127.0.0.1", user="tester")
threading.Thread(target=srv.serve_forever, daemon=True).start()
f = suno.Forge("tester")


def exchange(self, **params):
    assert params["code"] == "fixture" and params["code_verifier"]
    self.put("token", dict(access="fake"))


suno.Forge.exchange = exchange


def rpc(self, name, **args):
    if name == "account-usage":
        return dict(
            allowed_models=["v6.1"],
            suno_account=dict(credits_remaining=99, download_credits_remaining=3),
        )
    if name == "audio-retrieve":
        return dict(status="complete", metadata={"model": "v6.1"})
    if name == "audio-create":
        return dict(clip_ids=[str(uuid.uuid4()), str(uuid.uuid4())])
    if name == "audio-download":
        return dict(url="https://cdn.suno.com/test")
    raise ValueError(name)


suno.Forge.rpc = rpc
suno.download = lambda url: (
    fixture(),
    dict(duration=2, channels=2, sample_rate=8000, encoding="PCM_16", container="wav"),
)
with sync_playwright() as p:
    b = p.chromium.launch(
        executable_path=shutil.which("chromium"), args=["--no-sandbox"]
    )
    page = b.new_page()
    page.set_default_timeout(5000)
    page.on("pageerror", lambda e: print("page error", e))
    page.on("dialog", lambda d: d.accept())

    def oauth(route):
        q = parse_qs(urlsplit(route.request.url).query)
        assert q["code_challenge_method"] == ["S256"]
        route.fulfill(
            status=302,
            headers={
                "Location": base
                + "/api/suno/callback?code=fixture&state="
                + q["state"][0]
            },
        )

    page.route("https://studio-api-prod.suno.com/**", oauth)
    page.goto(base + "/api/suno/callback?error=access_denied")
    page.wait_for_selector("a[href='/music#suno']")
    assert "code=" not in page.url
    assert "cancelled" in page.locator("[role=status]").text_content()
    page.add_init_script("""if(!sessionStorage.getItem("tested") && location.hash==='#suno' && !location.search) {
      sessionStorage.setItem("tested","1"); const send=window.fetch;
      window.fetch=(url,opts)=>url==='/api/suno/status' ?
        new Promise((resolve,reject)=>opts.signal.addEventListener('abort',()=>reject(opts.signal.reason))) :
        send(url,opts);
    }""")
    page.goto(base + "/music#suno")
    page.wait_for_function("document.querySelector('#su-message').textContent.includes('Checking balance')")
    assert page.locator('#su-connect').is_enabled()
    assert page.locator('#su-connect').evaluate("b=>getComputedStyle(b).cursor")=="pointer"
    page.locator("#su-connect").click()
    page.wait_for_selector("#su-research")
    assert "99 credits" in page.locator("#su-balance").text_content()
    assert page.url == base + "/music#suno"
    # A tab opened before the fix may still have the former fragment.
    flow = f.handle("connect", {})
    state = parse_qs(urlsplit(flow["url"]).query)["state"][0]
    page.goto(base + "/api/suno/callback")
    page.goto(base + "/music#suno?code=fixture&state=" + state, wait_until="commit")
    page.wait_for_selector("#su-research")
    assert not f.get("flow")
    assert page.url == base + "/music#suno"
    try:
        page.locator("#su-research").click()
        page.get_by_text("Import WAV", exact=True).first.click()
        page.wait_for_selector("#su-exports button")
        for name in ["Save original WAV", "Save DPR JSON"]:
            with page.expect_download() as d:
                page.get_by_text(name, exact=True).click()
            d.value.save_as(root / d.value.suggested_filename)
        assert verify(root)[0][1] == "duration"
        with page.expect_download() as d:
            page.locator("#dl-dawproject-btn").evaluate("b=>b.click()")
        print("Project", d.value.suggested_filename, "paired", verify(root)[:2])
        r = next(root.glob("*__suno*.json"))
        v = json.loads(r.read_text())
        v["clip_ids"].reverse()
        r.write_text(json.dumps(v))
        try:
            verify(root)
        except ValueError:
            print("rejected reordered take")
        else:
            raise AssertionError()
    finally:
        print(page.locator("#su-message").text_content())
        b.close()
