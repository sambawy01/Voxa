# Voxa Forge · Product acceptance v1

**Planning record. No implementation has been accepted.** Start here in every build session. Read Voxa-GemJam.md unchanged alongside cases.txt. The original vision takes precedence over shorthand in tickets. The review process below is proposed. No one has approved future design choices or scope changes by accepting the vision.

## What Hany should see before a port

1. A private tour of all five pinned originals with the upstream feature inventory. Compare each control against the proposed destination. Capture any undocumented behavior. A missing inventory is a blocker.
2. A clickable Web and Mac walkthrough of the same project. Show the actual progression picker, pinned backing, separate audition and keep controls, editable notes, protected regions, proposed changes, undo and reopened takes. Include empty, disconnected, loading, failure and recovery states. Label simulated audio and actions. Prototype approval covers design only.
3. A decision log for navigation, default locks, take retention and deletion, sync choices, GPU cost confirmation, hardware performance thresholds and visual export scope. Review tuning support and singing separately. Keep unresolved items visible. Do not silently substitute a sample for a generated performance or a MIDI download for a direct DAW edit.

## The first release demonstration

Start with an existing project in F minor at 122 BPM. Ask for three progressions. Keep the second. Ask for three distinct funky electric bass parts leaving space for the kick. Hear A, B and C over the same backing. Playing another option must preserve the saved selection. Record a keyboard alternative and move a late note. Choose bars 1–4 from B and 5–8 from C. Request an expressive change only to the last two bars. Inspect the note differences and hear the result. Keep the note held across the edit boundary. Commit to a new lane, undo once, restore, quit and reopen. Hear the other takes again. Verify MIDI round-trip and zero GPU render requests.

Capture that sequence uninterrupted in both real builds with audible sound. Supply the project, before and after audio, event differences, operation log and matching build revisions. A screenshot, unit test or agent saying “done” alone cannot demonstrate the experience.

## Operating rules

- Phase 0 precedes Beta 18. Beta 19 adds Coach, 20 adds Band and Ensemble, 21 adds Live, 22 validates rendering, RC verifies the combined release. Run relevant regression checks at every step. Later phases remain in scope. Keep the reference apps and existing features accessible until parity is verified.
- Before coding, name the requirement IDs in the work item. Include baseline, affected hosts, exact user action, expected state and sound, possible damage, test and rollback. Recheck the current branch first. Hand this directory and evidence history to the next session.
- Record a separate result per target in results.csv. Use BLOCKED, FAILED, UNTESTED, PASS or REVIEWED_SCOPE. REVIEWED_SCOPE is only for genuinely non-applicable host combinations limited to the browser adapter on Mac and desktop-only native bridge on Web. Mixed scenarios must pass all applicable checks. Supply the reason and reviewed decision. It cannot excuse a missing capability. Record actual responsible people before review. A successful row requires evidence, build and independent reviewer. Link a separate result per clause for compound cases.
- Use inventory.csv for every discovered upstream detail. Add rows without renumbering the original cases. The seeded items are discovery prompts from the guides, not verified controls. Complete the action and expected result from observed behavior. Split grouped rows and keep the parent. Phase 0 requires discovery, and host proof is due at the corresponding app milestone. Freeze the completed inventory at reference review. Compare side by side, including accessibility, MIDI, errors and shortcuts.
- Keep immutable baseline copies. For proposed changes append the original words, proposed replacement, affected IDs and platforms, reason, audible and visible tradeoffs, rollback and decision to changes.csv. Until Hany approves a scope change, retain the original. Record decisions in reviews.csv. Version a superseding plan separately. Never regenerate a baseline to hide a failed test.
- Run python3 check.py 18 for cumulative Beta 18 readiness or python3 check.py RC for the full register. The checker inspects records only. It cannot verify real audio, truthfulness of evidence, completeness of discovery or human approval. Review all evidence manually. No automatic release. No CI integration installed.
- Require a producer review at each milestone. Show what works, what is missing, deviations, comparison artifacts and the exact build to keep or roll back. Keep preview features independently switchable. A partial preview never closes a milestone.
