# Suno in Voxa Forge

Open /music#suno. Sign in to Voxa, connect a personal Suno account and authorize
on Suno. Your Suno balance and download allowance appear separately from Voxa
credits. Generate uses two takes and requires confirmation. Check the status
of a take and import the finished WAV. A second confirmation is required if
Suno says that download needs unlocking. No credits are purchased automatically.

The browser verifies the WAV hash and loads the original into the active web
stage. Save it before leaving the page. The desktop action downloads a
.dawproject for opening locally, containing one unmodified master and a
voxa/dpr.json manifest. No desktop session token is sent for Suno projects.
The transport uses 4/4 and a BPM from the style or 120 by default. Treat this
as a starting grid. The optional 16-bit WAV quick preview is not a benchmark
result. No private tracks are sent to the public leaderboard.

## Configure a single server process

1. Install the app dependencies, including cryptography, soundfile and
   mcp==1.26.0 as in Dockerfile. Use a persistent private SQLite volume.
2. Set SUNO_ORIGIN to the exact HTTPS origin without a path. For development
   use http://localhost:PORT. Register that origin plus /api/suno/callback with
   Suno. If dynamic registration is available, run python register_suno.py
   once with SUNO_ORIGIN set and configure the printed SUNO_CLIENT_ID.
   The preferred client is public with authorization code and PKCE S256.
   If registration is restricted, obtain a client ID from Suno. A confidential
   client using client_secret_post also needs SUNO_CLIENT_SECRET.
3. Provision SUNO_STORAGE_KEY as a persistent Fernet key using a secret manager.
   Generate it privately with cryptography.fernet.Fernet.generate_key().
   Set SUNO_DB to a private writable file (default /data/forge-suno.sqlite).
   A lost key makes stored connections and history unrecoverable. Do not
   log callback queries, authorization headers, token exchanges or signed URLs.
4. Validate sign-in, refresh, one permitted test render, status, WAV unlock
   and disconnect on staging before public rollout. Check provider terms,
   model permissions and the actual signed WAV hostname. The fetcher accepts
   HTTPS Suno subdomains only and rejects redirects. Dev tests mock Suno.
   Official endpoint and setup information are at https://suno.com/mcp.

The service serializes each user's operations in one process. Use shared
transactional locking before scaling out. Disconnect clears credentials and
attempts revocation. Encrypted jobs including prompts and clip IDs remain
associated with the Voxa account for recovery. Do not share Voxa accounts.
If a request is ambiguous, use Refresh and retry with the stored request ID
only after checking the Suno library. A pending request blocks further
submissions to avoid double charging. A permanent refusal requires operator
review. Do not retry paid calls after the provider's idempotency window.

## Optional research account

Initialize the pinned submodule with git submodule update --init. From
research/dpr-100 run python -m expansion.suno > /private/suno-plan.json.
Configure SUNO_RESEARCH_USER with the authorized Voxa user ID and SUNO_PLAN
with the absolute path of that file on the server. It is outside the image.
Use one collector account and one Suno account throughout a panel. The server
validates the frozen plan hash and supplies the next pair. Other users cannot
submit research jobs. Save the ledger, original WAV and matching DPR JSON for
each planned take in a private directory. The fourth sibling is excluded.
Run python -m expansion.suno /private/collection in the research repository.
No files or scores are automatically published. Review any flags and preserve
missing slots. Never treat a request or its planned seed as an observation.

## Reproducible checks

Run from Voxa with Python 3.11+, NumPy, SoundFile, Playwright and Chromium
installed. The browser smoke test uses local fixtures and the pinned submodule.

    python -m unittest discover -s tests -p 'test_suno.py'
    PYTHONPATH=.:tests:research/dpr-100 python tests/suno_browser.py
    node --test tests/music.test.mjs
