# Voxa Forge • Builder handoff v1

**Start here, Gemini, Claude or human engineer.** The first assignment is Phase 0, discovery and a producer walkthrough. The product vision is recorded. No implementation, design approval or passing build is implied. Preserve the complete scope through release.

[Web workspace](https://github.com/sambawy01/Voxa/tree/handoff/gemjam-v1/docs/gemjam-acceptance-v1) · [Mac workspace](https://github.com/sambawy01/studio-bot/tree/handoff/gemjam-v1/docs/gemjam-acceptance-v1) · [Original vision](Voxa-GemJam.md) · [Review rules](README.md) · [45 acceptance cases](requirements.csv) · [Control inventory](inventory.csv)

## One engine, two independently runnable hosts

Hany wants the same engine behind Forge Web and Studio Bot. Preserve the single Conversation experience. Adopt one versioned, host-independent implementation for musical state, note and clip edits, theory, rhythm, arrangement, transport rules, take history, validation, assessment and agent tool contracts. Both hosts consume the same release. An independent installation must be able to run without a central Voxa engine service. Keep a single authoritative source for each shared component. Do not maintain two copies of its business logic.

- **Web adapter** handles browser audio scheduling, permissions, browser MIDI, UI, server-protected providers and account storage. Inspect web/music.js and web/forge-library.js.
- **Mac adapter** owns local audio hardware, MIDI, file access, native TEMPU operations, Ableton bridge and private local voice. Inspect app/src/studioAgent.ts, app/src/useLiveCoProducer.ts, app/src/localCommands.ts, daw/Studio/ForgeControl.swift and Timeline.swift. Preserve the standalone Mac installation without a website login or Node service for local work.
- Each session has one transport authority and one microphone owner. Keep Gemini Live opt-in, local Hermes fallback and local private voice behavior. Use explicit host capabilities. Block unsupported operations without claiming success. Optional account sync moves selected data only. Cloud calls need connectivity and authorization.
- **Decision due in Phase 0** — diagram existing implementations, duplication and native constraints. Recommend one source location, distribution format, version compatibility and rollback path. Show measured tradeoffs before choosing the language, porting native DSP or creating a new repository. Leave real-time hardware callbacks with the host.

### Cross-host proof required for F18-01, F18-03, F18-05 and F18-14

Use one eight-bar fixture and the same captured proposal, seed, engine version and operation sequence. Compare normalized events, timing, controllers, protected regions, validation errors and undo history after each operation on Web and Mac. Replay edits in both directions. Open a compatible project with networking disabled on Mac. Record the engine version, diff and project artifacts. Test a stale revision, mismatched engine version and a disconnected provider. No silent data loss, second charge or duplicate commit. Evaluate audio timing separately at matching sample rates. Different sample sets, hardware or fresh model requests can sound different. Publish any discrepancy for review. These checks clarify the shared-core requirement and supplement the original frozen cases.

## First assignment

1. Create working branches from the handoff snapshots. Record differences against the current default branches before selecting implementation bases. Web started at [4ec5157](https://github.com/sambawy01/Voxa/commit/4ec51575a471312ce2eba82e8c789b7f4c8bbaa3). Mac started at [Beta 17](https://github.com/sambawy01/studio-bot/commit/d70480bf84c33d47cc74171d72cd7d740f48366e). Keep the handoff branches as reference snapshots. Coordinate changes to a single working evidence register in Voxa with Mac evidence linked by commit.
2. Read the vision and review rules in full. Verify the package from docs/gemjam-acceptance-v1 with `python3 check.py RC --structure`. Run `python3 check.py 0` separately. HOLD is expected. This is a manual record checker, not an automated product test or a CI enforcement mechanism. The HTML dashboard is a static snapshot.
3. **F0-01** — Run the [five pinned originals](https://github.com/googlecreativelab/agent-skills/tree/837d0592e5c22efb611826f5cc3ddb150f5eae91/gemjam/examples) privately. Use a separate checkout. From gemjam/examples with Node 20.9+ run `npm ci`, `npm test` and the scripts below individually. Check actual audio after user interaction. Gemini features require an authorized server-side key and quota. Record blocked tests honestly. No spending or public deployment is authorized by this handoff.

| Reference | Script | Forge destination |
|---|---|---|
| Music Chat | npm run dev:music-chat | Composer inside Conversation |
| Harmony Coach | npm run dev:harmony | Coach |
| Jazz Trio | npm run dev:jazz-trio | Session Band |
| Puppet Choir | npm run dev:choir | Ensemble |
| Audio Reactive Playground | npm run dev:playground | Live |

Expand the 100 seed items from direct observation. Record every shortcut, preset, error and accessible interaction individually. Map all eight [skills](https://github.com/googlecreativelab/agent-skills/tree/837d0592e5c22efb611826f5cc3ddb150f5eae91/gemjam/skills) to actual tools and fixtures. Skill documents alone cannot perform music operations.

4. **F0-02 and F0-03** — Capture current host behavior and legacy regression baselines. Audit third-party rights and dependencies. Keep keys, recordings, licensed assets, customer data and private evidence outside public Git. Publish only sanitized summaries and restricted evidence references.
5. **F0-04** — Present Hany with clickable Web and Mac walkthroughs. In F minor at 122 BPM choose progression two, audition three bass takes, splice B and C, change only the turnaround, inspect differences, insert, undo and reopen with all alternatives intact. Include the exact [producer demonstration](README.md), degraded states and how the other four experiences connect. Label mock behavior clearly.
6. Return a short report with case IDs, commit links, actual demonstrations, gaps, proposed changes and unresolved decisions. Stop for producer review before Beta 18 production work. Record approval only when given. Missing evidence stays open. Never silently reduce scope or rewrite the baseline.

## Subsequent work

Proceed by approved milestone in the original plan. Link every change to its case IDs, actual host results, audible examples where relevant, independent review and rollback. Keep the chain from source promise to real behavior visible. Do not merge, publish installers, train models or spend provider credits based solely on this planning document.
