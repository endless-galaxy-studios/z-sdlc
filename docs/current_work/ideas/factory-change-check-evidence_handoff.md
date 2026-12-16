---
type: handoff
slug: factory-change-check-evidence
created: 2026-12-16
status: pending
trigger: deferred-work
recommended_next_skill: direct-dispatch
source_session_summary: "An adopting project found that an execute run's browser checks of a new feature never reach the PR; it fixed this in project-marked blocks, which v4.0.0 doesn't carry"
active_deliverable: null
related_files:
  - process/factory.md
  - skills/sdlc-execute/SKILL.md
  - skills/sdlc-lite-execute/SKILL.md
  - process/review-fix-loop.md
---

# Handoff: a factory browser check of a change ships its screenshots

## Why this is a handoff
A node-firebase project's `execute` run drove `/opt/factory/with-browser` 11 times to check a new feature's screens. Its helpers built their own dev server with a mocked search and saved the screenshots to the runner's `/tmp`. The evidence step reported "evidence: 0 kept, 0 dropped", and the PR had no pictures.

Two things led there:
- **The rule's framing.** The rule that evidence goes under `.factory/evidence/` with a manifest (`process/factory.md` § Reproducing in a browser, rule 5) is framed as a bug's reproduction, and is mirrored only into `sdlc-implement`, `sdlc-revise` and `sdlc-reproduce`.
- **The pointer.** The execute skills' UI smoke check only points to that section, and nothing on its path names the project's harness.

The project fixed this in project-marked blocks (its PR #222, merged). Checked on 2026-12-16: v4.0.0's execute skills never mention `.factory/evidence/`.

## What needs to happen
Take the rule upstream. The project's version, for z-sdlc to reword as it sees fit:
- **`factory.md`**, a paragraph before the mirrored rules:
  - A browser check of a change (execute's UI smoke check, a review round's Step 0.5) drives the page with one spec on the project's harness. It runs as rule 1 runs a spec: alone, at one worker, through `with-test-services` and `with-browser`.
  - Its failed requests are listed (rule 4), and its files go under `.factory/evidence/` with the manifest (rule 5).
  - `bug` is false on each file, the video and trace are plain, and there is no filmed pass.
  - The stage's last browser run covers the changed screens. When the stage has a reproduction spec, that spec's verifying run and filmed pass ship instead, and stay last: after any later browser run, both run again.
- **`sdlc-execute` and `sdlc-lite-execute`:**
  - In the UI smoke check: keep one smoke spec for the stage, each phase adding its changed screens and committing the spec with its work.
  - In § 4: run the smoke spec once more, after the last fix from any source and before any reproduction spec's runs. Then delete it and commit the deletion, unless the plan keeps it.
- **The project's own guide** (where its specs live) names the smoke spec. The project uses `repro-<issue>-smoke-<slug>.spec.ts`, because its factory Playwright config runs only `repro-*` there.

## Evidence
- **The evidence step's output:** the execute run's "Pack the browser evidence" step printed "evidence: 0 kept, 0 dropped" after 11 `with-browser` calls.
- **Review:** the project's fix went through three review rounds (architecture, code, test, conventions). Two orderings drew majors:
  - A smoke run after a reproduction's filmed pass empties the folder, and `--ship-proof` would then ship the smoke run's files as the proof. That is why both runs repeat, not the filmed pass alone.
  - The final smoke run has to sit in § 4, after the review loop and the External Review Gate.

## Recommended next step
**Direct dispatch.** The approach is settled and the change is text.

## Open questions
- Mirror the paragraph into the execute skills, or keep it in `factory.md` with a pointer?
- A `smoke-*` pattern beside `repro-*` in a project's factory Playwright config, for a smoke spec a plan keeps.
- `sdlc-implement`'s and `sdlc-revise`'s Step 0.5 reach the paragraph only through the verify skill. Should they point to it directly?

## Out of scope (do NOT pursue)
- Filming a change check: the filmed pass stays a reproduction's.
