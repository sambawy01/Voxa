# Voxa Forge × GemJam

**Adoption plan · Web and Studio Bot for Mac · Proposed, no release changes**

## What a producer should be able to do

Open an existing deep house session. Loop eight bars. Ask for three bass ideas that leave the kick room. Play one on a keyboard, move a late note, keep the first four bars and ask for a different turnaround. Hear the take with the band, sketch choir harmonies, trigger a fill by touch and compare the results. Commit only the parts you like. Reopen tomorrow with the rejected alternatives still available.

**First milestone** — Prove that an idea can travel from Conversation to an editable clip to a new DAW lane and back, with one undo. Start with the existing instruments. Spend GPU time only after the notes and groove are approved.

## 1 · Preserve all five experiences

Keep pinned, unmodified examples as private comparison builds. Inventory every control, shortcut, preset, setting, error and accessibility path before porting. For each item record upstream revision, test ID, Web result, Mac result, evidence and owner. A missing feature stays open even when the rest of its app ships in preview.

### Music Chat → Conversation

- **Keep** starter prompts, playable replies, take history, loops, MIDI recording, draggable and resizable notes, delete, notation with audible note selection and synchronized highlighting, and text or clip context in follow-ups.
- **Extend** with A/B/C takes over the same backing, region locks, visible note changes, a count of affected bars and direct insert as a new clip. Keep precise timing even when the score rounds notes. Page longer arrangements beyond the demo’s 32-bar score view.
- **Prove** that “change only the last two bars” preserves all other events, including notes sustained across the boundary. Undo and reopen both versions.

### Jazz Trio → Session Band

- **Keep** the 3D stage, movable camera, instrument selection, lights, piano, upright bass and drums, individual toggles, keyboard and MIDI input, live note labels, jukebox, filters, presets and custom arrangements.
- **Extend** with linked but independently editable parts, role locks, call and response, swing, density, fills and a drummer lock for bass. Add Rhodes and electronic kits once rights and playback are verified.
- **Prove** that replacing bass preserves the piano and drum events, sends no duplicate notes, and exports aligned isolated parts plus a reference mix. Test the dry stems against a dry mix with effects bypassed.

### Harmony Coach → Practice and take review

- **Keep** guided and surprise prompts, level, taste and practice-time preferences, playable examples, MIDI, typing and screen input, pitch and timing feedback.
- **Extend** with exercises from selected bars, alternative voicings, slow practice, explanations in English or Egyptian Arabic and groove comparisons against a chosen performance. Show the expected and actual notes before offering correction.
- **Prove** with known wrong notes, early and late attacks, rests, swung eighths, sustain and device latency. Separate literal score accuracy from deliberate musical variation. Preserve the original take.

### Puppet Choir → Vocal arrangement

- **Keep** playable recorded voices, draggable 3D singers, voice-section controls, keyboard and MIDI, size, octave doubles, lighting and materials, lessons, jukebox, presets, custom arrangements, key highlighting and piano roll.
- **Extend** with range checks, separate harmony lanes, voice leading, doubling, panning and rehearsal mixes. Let the producer send each line to a human singer as MIDI, notation or a guide.
- **Prove** section independence, correct pitches and alignment after save and export. Lyric singing needs a separately evaluated singing engine. Speech cloning and recorded choir samples do not establish that capability.

### Audio Reactive Playground → Performance

- **Keep** overlapping sounds, animated shapes, key guide, keyboard, pointer and touch, Vibe presets and custom mood generation, mixed, register and phrase modes, holds and drag gestures.
- **Extend** with playable session clips, scene triggers, captured gestures and reproducible automation. Offer a reduced-motion view, then optional visual export. Keep free play as well as beat synchronization.
- **Prove** chords and repeated phrases stop on release, lost focus, device removal and panic. Replay captured events at the correct beat with graphics disabled.

## 2 · Turn eight skills into tested tools

The skills are development instructions. Implement and test each capability explicitly. Give both agents the same validated musical operations, with permissions determined by the host.

| Skill | Shared implementation and check |
|---|---|
| Symbolic MIDI and theory | Stable notes, pitch spelling, scales, chords and beat math. Preserve velocity, expression, bends, sustain and unrecognized MIDI events on round trips. |
| Sheet music engraving | Readable voices, ties, rests, clefs, grouping and pagination. Selecting a note must identify the original event. |
| Piano roll visualization | Shared editor, playhead, scrub, zoom, record preview, snap and free timing. One edit updates every view. |
| Web audio synth and transport | Clock-based scheduling, samples, count-in, metronome and loop boundaries. Follow the host transport during session playback. |
| Interactive piano keyboard | Screen, touch, typing and hardware MIDI with channel routing and stuck-note recovery. Test shortcuts in text fields. |
| MIDI capture and assessment | Timestamped takes, latency calibration, timing offsets, missed and extra notes. Retain raw and corrected versions. |
| LLM symbolic music generation | Structured note proposals and bounded edits. Validate ranges, length, meter and locked parts. Invalid output never writes to a session. |
| Audio harmonic analysis | Estimate key, tempo, meter, downbeats and chord spans from selected audio. Show confidence, allow manual anchors and abstain on uncertain passages. Test a free-time vocal intro before the first beat. |

**Further research** — Preserve pitch bends and tuning metadata from day one. Test maqam, microtonal intervals, Arabic rhythmic cycles and tempo drift separately before advertising support. A Western chord estimator alone cannot validate these.

## 3 · Integrate once, run independently

Source anchors reviewed for planning are Voxa web snapshot 4ec5157 and Studio Bot Beta 17 d70480b. Reconcile with current branches before development.

1. **Shared core.** Publish one versioned host-independent music package. Store project revision, tempo and meter maps, beat positions, exact sample anchors, chords with confidence, stable track and clip IDs, notes, controller events, automation, take lineage and render settings. Keep originals immutable. Write additions to a versioned sidecar until backward compatibility passes.
2. **Web.** Connect web/music.js and web/forge-library.js through a browser adapter. Load views on demand. Keep Gemini keys server-side and enforce user isolation, quotas and cancellation. Preserve existing generation, billing and library behavior.
3. **Mac.** Connect app/src/studioAgent.ts, useLiveCoProducer.ts and local commands through the same tool definitions. Inspect daw/Studio/ForgeControl.swift and Timeline.swift for missing native actions. Implement read, preview, insert, undo and read-back before promising direct edits. Use native MIDI where browser MIDI is unavailable. Bundle local assets without requiring a Node server or Voxa website sign-in.
4. **One conversation.** Preserve Beta 17 consent, private voice, silent mode and local fallback. Supply project facts only with permission. Check tool availability per agent. Cancel late replies, reject stale revisions, deduplicate by operation ID and verify the resulting session before saying “done.” Never replay a paid job or interrupted edit automatically.
5. **One transport.** In a project, follow its clock. For standalone sketches use the browser or native audio clock. Stop preview voices on handoff. Keep analysis, AI and graphics away from the audio callback. No competing microphone, transport or shortcut handlers.
6. **Portability.** Provide MIDI plus aligned WAV and project exports according to each DAW’s actual capabilities. Preserve Ableton bridge and existing export paths. Optional account sync copies selected assets and revisions only. Offline changes fork on conflict. Private recordings and voice profiles stay local by default.

## 4 · Sequence and release decisions

| Stage | Lead and deliverable | Exit condition |
|---|---|---|
| 0 · Baseline | QA and licensing — run all five originals, pin revisions and dependencies, capture reference sessions and audit assets. | Reproducible fixtures, rights register and feature checklist for each platform. |
| 1 · First slice | Engine and host teams — Music Chat, theory, piano roll, keyboard, transport, notation, structured generation. | Eight-bar audition, edit, commit, read-back, undo, reopen and MIDI export pass on Web and Mac. |
| 2 · Listen and respond | Audio and education — harmonic analysis, MIDI assessment and Harmony Coach. | Known fixtures, uncertain audio, manual corrections and groove tests pass. |
| 3 · Ensemble | Instrument and DAW teams — Jazz Trio and Puppet Choir with isolated lanes. | Presets, custom arrangements, individual edits, 3D controls, routing and aligned exports pass. |
| 4 · Perform | Interaction team — Playground and cross-app performance recording. | Touch, keyboard, graphics fallback and session replay pass under load. |
| 5 · Render and validate | Research and QA — evaluate VSD-1 and ACE-Step separately using approved parts. | Prove conditioning support per model, compare blind takes and publish measured limits before enabling production rendering. |

Stages 2–4 can develop concurrently after the clip and transport contracts stabilize. Start each behind an independent switch, then private QA, opt-in beta and wider release. Keep the five reference apps available internally until parity is signed off.

## 5 · Release protection

- **Compatibility** — Run existing suites with everything off and on. Cover old project opening, editing, export, generation, Suno connection and credits, stems, account sync, speech, Live disconnect mid-action, local Talk, private Pokka, TEMPU, Ableton and DPR reports. Require no unexplained regressions, lost edits, duplicate charges or duplicate actions.
- **Hardware** — Test clean install and upgrade on an Apple Silicon Mac including the M5 Pro with 48 GB, actual microphone, MIDI controller, pedals, headphones, audio interface and Ableton. Check Chrome, Safari, iPhone touch, denied permissions, unplugged devices, offline launch and missing API keys. Document unsupported combinations and alternative input paths.
- **Audio** — Compare latency, CPU, RAM, cold start and dropouts with the same pre-change session. Proposed gate on reference hardware is zero new dropouts or stuck notes over 30 minutes, no accumulating loop drift, and identical sample positions for untouched offline events. Check 44.1 and 48 kHz. Record actual results before release.
- **Privacy and rights** — Retain Apache notices and changes, review samples, fonts, textures, presets and dependency licenses individually. Review AGPL implications before choosing Essentia. Replace uncleared assets and retest. No training on user projects, demos or commercial libraries without separate rights and consent.
- **Rollback** — Disable only the affected module. Keep playable frozen audio, standard MIDI and original project files. Test rollback after a save. A failed migration restores the prior revision. Mac release requires signing, notarization and a fresh install check.

## 6 · Prove the musical value

Use the same eight-bar score, backing and tempo map for sampled playback, human takes where licensed, and each compatible model. Test drum-only, bass-only and combined playback. Include straight house, swung funk, tempo changes and sparse sections. Keep level-matched blind comparisons alongside the original audio. Ask the producer to rate pocket, feel, note choice, tone and keepability, with a reject-all option.

Measure onset error, pitch accuracy, leakage, alignment, editing time and cost per accepted take. Log model version, inputs, seed where available, failures and edits. Keep coaching metrics separate from frozen DPR-100 scores. Report any new stem evaluation as an experimental supplement until validated. Use recurring failures to decide what to train next.

[GemJam collection](https://github.com/googlecreativelab/agent-skills/tree/main/gemjam) · [Five example guides](https://github.com/googlecreativelab/agent-skills/tree/main/gemjam/examples) · [Third-party notices](https://github.com/googlecreativelab/agent-skills/blob/main/gemjam/THIRD_PARTY_NOTICES.md)
