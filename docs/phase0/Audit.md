# Forge Beta 18 · Phase 0 evidence
**Decision — keep Phase 0 open.** All five original apps ran locally. No production changes or release approval. The clickable Walkthrough.html is a silent interface simulation. It exercises one shared draft with Web and Mac labels in Chromium, without a running DAW or an inference service.

## F0-01 · Five reference applications

Pinned [source and guides](https://github.com/googlecreativelab/agent-skills/tree/837d0592e5c22efb611826f5cc3ddb150f5eae91/gemjam/examples). Node 24.22.3, Linux, npm ci --ignore-scripts --no-audit --no-fund. Lock SHA-256 e3615555551caf64f19f0a288bda834d629dd544c9953da004bd57b853d08b9e. All 22 offline tests passed. Workspace type check exited 0. Five Next development servers ran on loopback with a clean environment. Browser automation blocked external requests and muted sound. Each root returned HTTP 200. These are UI checks only.

| Port | Reference | Actual action and observation |
|---|---|---|
|3016|Music Chat|Add to prompt revealed Record MIDI with Z–M keys or a controller.|
|3017|Harmony Coach|Edit opened the experience and preference flow.|
|3018|Playground|Reduce motion switched from Off to On. Also exposes Original clips alongside Mixed, Registers and Phrases.|
|3020|Puppet Choir|Settings hit an 18-second automation timeout. Retry with a smaller viewport and longer timeout exposed quartet, octet, 16 singers and octave doubling. Cause unknown. Check readiness on real Macs.|
|3022|Jazz Trio|Settings showed note labels and Connect MIDI. No hardware attached.|

The six provider routes returned 503 MISSING_GEMINI_API_KEY to an empty JSON POST with no key. This verifies the error path only. No paid calls. Missing proof includes actual audio, real provider responses, keyboard and pedal capture, score editing, replay, presets, keyboard accessibility, device removal and recovery. No live MIDI or listening claims. 

Screenshots are named by port. browser.json retains the timeout. retry.json records both 3D retests. initial.json is a partial snapshot taken during launch. Inspect observed-controls.csv for labels collected from the DOM, including hidden or duplicate controls across screens. These are leads for the 100 seed checks, not passes. logs/f18-controls contains source locations. To repeat, use the pinned checkout with each app's next dev server on the port above. Run inspect_apps.py and retry.py from a separate evidence directory with Python Playwright and Chromium. Review logs/f18-tests and logs/f18-types.

## F0-02 · Two host baselines

[Web](https://github.com/sambawy01/Voxa/tree/4ec51575a471312ce2eba82e8c789b7f4c8bbaa3) · [Desktop](https://github.com/sambawy01/studio-bot/tree/d70480bf84c33d47cc74171d72cd7d740f48366e). Source under test is the parent of each documentation-only handoff. GitHub comparisons of handoff/gemjam-v1 against defaults showed Voxa 15 ahead / 0 behind and Studio Bot 69 ahead / 1 behind. The desktop default-only commit 8aa7961 changes release workflow triggers. Reconcile CI explicitly before publishing anything. These QA snapshots do not establish deployed behavior.

**Web.** 3 JavaScript assertions passed via node --test tests/music.test.mjs. 21 Python tests passed across test_music, test_forge_library, test_suno, test_private_voice, test_forge_audit and test_dpr100_live. Reproduce from work/forge5 with PYTHONPATH=.:tests:../suno-deps python3 -m unittest -v followed by those modules. The first environment lacked SoundFile, causing one archive error and one skip. Adding the existing dependency path resolved both. Install from a declared locked environment before shipping. Coverage includes format and routing, archive structure, account isolation, PKCE, retry guard, private voice and DPR fixtures. No real Suno session or paid provider exercised.

**Desktop.** 8 tests passed via node --test scripts/test_studio_agent.cjs. node_modules/.bin/tsc --noEmit passed from app using its local binary. Run test_cloud_bridge.py, test_suno_concurrency.py and test_startup_checks.py directly under scripts. Each printed PASS. scripts/test_setup.py reported 10 pass groups against the available app/dist using simulated IPC in Chromium. The loopback test server logged a broken pipe while serving a request. Reproduce and investigate separately. The existing dist was not rebuilt or proven identical to an installed binary. No native Mac or live microphone inference was run.

### Where the approved workflow breaks

1. **Commit and undo.** In Studio Bot, daw/Web/forge-control.js lines 3–90 exposes summaries, transport, new sessions, a fixed 128-bar eight-track sketch, tempo and mixer edits. The sketch requires a stopped empty project. There is no public note-range edit and detailed note read-back in this handler. daw/Studio/ForgeControl.swift handles the mailbox. Add revisioned clip read, preview, atomic range insert, undo and read-back there before promising B/C editing. Preserve app/src/studioAgent.ts stale-session guards and app/src/useLiveCoProducer.ts tool dispatch.
2. **Web persistence.** web/music.js lines 39–60 handles track storage in IndexedDB. web/forge-library.js handles transfers. music.py lines 206 and 320 build project archives and compile requests. This path does not prove a round trip of stable note identifiers, protected ranges or rejected takes. Add immutable clip history and sidecars before syncing. Keep the existing credit and routing tests.
3. **Shared implementation.** Recommend one versioned, headless TypeScript package maintained in Voxa and consumed from a pinned artifact by both JS hosts. Reuse native hardware scheduling, local storage and voice on Mac. Avoid running five Next servers inside Forge. Map symbolic MIDI and theory to project state, engraving and roll to two views of the same events, synth transport and keyboard to host adapters, capture and assessment to timestamped takes, symbolic proposals to bounded commands, harmonic analysis to a worker with confidence and manual anchors. All eight remain to be proven. Compare both hosts with the same eight-bar event fixture and command log. Require no drift in untouched notes, stale-edit rejection and one undo. Keep the prior engine and sidecars readable on rollback. No architecture performance comparison yet.

## F0-03 · Rights review

rights.csv inventories 120 public assets and font files with hashes. See logs/f18-rights for authors, changes and sources. Preserve Apache notices, Salamander CC BY 3.0 and VocalSet CC BY 4.0 attribution, source and adaptations. Bass and drums are listed as CC0. Clay texture status does not establish rights to every 3D model. Verify six Playground clips and seven GLBs individually. Retain font OFL. Music Chat and Coach reference hosted piano samples, a dependency for offline use. No training rights inferred. dependencies.csv contains 488 lock entries, including 14 LGPL-related declarations and seven workspace links needing manifest review. Separate build-only and actually shipped components. Do not clear distribution based on package metadata alone.

## F0-04 · Review request

Open Walkthrough.html. Pick progression 2, preview B and keep it, then preview C. B must stay kept. Splice, change bars 7–8 and inspect the affected count. Try Stale revision, then Ready, insert, save, undo and reopen. test_review.py verified this simulated flow at 390 and 1200 pixels. The real keyboard take, audible differences, actual persistence, platform-specific screens, per-note comparison, recovery after failed writes and full producer demonstration are outstanding. Decide defaults for locks, sync, retention and spend before the first port. Review the 3D startup delay on physical hardware.

**Next gate** — complete remaining inventory through observation, sign off rights and legacy audio comparisons, demonstrate native and browser prototypes with verified state and audio, then obtain producer approval. No accepted cases in the register. Keep the current two handoff branches unchanged.
