---
type: handoff
slug: factory-project-run-follow-ups
created: 2026-12-16
status: pending
trigger: deferred-work
recommended_next_skill: direct-dispatch
source_session_summary: "Three smaller factory gaps an adopting project's real runs showed (2026-12-07 to 12-08), not addressed in v4.0.0's notes"
active_deliverable: null
related_files:
  - bundles/factory/tree/implement_guard.py
  - bundles/factory/tree/implement-tools.args
  - skills/sdlc-reproduce/SKILL.md
  - process/factory.md
---

# Handoff: three follow-ups from an adopting project's factory runs

## Why this is a handoff
An adopting node-firebase project recorded these in its enablement record as "for z-sdlc". v4.0.0's release notes don't mention them. A fourth item, a revision that can only ask a question being refused, is covered by v4's "A revision that answers a question without a change posts the answer", so it's left out here. Each item below is independent.

## What needs to happen
1. **Implement skipped the browser route on a bug a user sees.**
   - **What happened:** an `implement` run had the browser route. Its orchestrator still dispatched the fixer with "Browser route not needed (jsdom component test covers it)", though the mirrored rule says such a bug is reproduced in a real browser when the stage has the route. Nothing caught it: the PR body said the browser wasn't driven, and publish passed.
   - **To do:** have the publish guard flag a fix of a user-visible web bug, from a stage with the route, that has no evidence manifest. Or have the rule say "a component test covers it" is no exception.
2. **A blocked reproduce says "Planning goes on" when it doesn't.**
   - **What happened:** a `reproduce` run stopped because triage's state was `needs-input`. Its comment opened "Not confirmed: the reproduce step was blocked. Planning goes on, with the cause unconfirmed.", while the issue stayed at `needs-input`.
   - **To do:** give the precondition case its own wording.
3. **Saved tool outputs can't be read.**
   - **What happened:** Claude Code saves a tool result over its size limit to `~/.claude/projects/<project>/<session>/tool-results/<id>.txt` and shows the model a 2 KB preview. On the runner that path is under `/github/home`, which `implement-tools.args` denies (`Read(//github/**)`). One `execute` run had 6 outputs saved this way and was refused both Reads it tried. Another run's single denial was the same kind.
   - **To do:** narrow the deny so the session's own `tool-results/` can be read. A deny rule beats an allow rule, so an allow alone won't do. Or raise the output limit.
4. **`verify` sizes test workers from the host's CPU count.**
   - **What happened:** in a factory job, `verify test` on an unchanged tree failed while CI on the same commit passed: hook timeouts at 60 s in emulator suites that share a lock, and 5 s test timeouts in slow jsdom tests. vitest ran with `--maxWorkers=36`. The profiles' `workers()` reads the container's `cpu.max` and `memory.max`. Job containers get no `--cpus` or `--memory`, and a tier's CPU quota on the host's slice isn't visible inside the container, so it falls back to `nproc`, the host's count. Several jobs on one host then each run that many workers. The project's CI runs the same packages with one or two workers.
   - **To do:** size the workers from a limit the container can see: pass `--cpus` and `--memory` in the job containers' `options:`, or cap `workers()` (a ceiling, or a per-project setting in `factory.json`, which today has none; verify's header says a config can't lower the number).
5. **The `tsx` command can't run in the sandbox.**
   - **What happened:** the `tsx` CLI always listens on an IPC pipe (`<tmpdir>/tsx-<uid>/<pid>.pipe`) and exits if it can't. The sandbox refuses binding a unix socket, so every gate or test that starts `tsx` failed with `listen EPERM`. tsx's loader (`node --import tsx <script>`) only connects to a parent's pipe and carries on when there's none; with it, the same scripts pass.
   - **To do:** say so where the bundle tells projects how verify's commands and gates run (factory.md, Stack Profiles), so a project writes `node --import tsx` from the start.

## Evidence
- The project's enablement record, Deferred "For z-sdlc, from 2026-12-08", gives the runs: `implement` 47946823136, `execute` 47940178112, and a blocked `reproduce` on the project's issue 13.
- Item 3's deny rule is in the bundle's `implement-tools.args` as shipped.
- Items 4 and 5: the project's two `revise` runs on 2026-12-16 (`verify test` and `verify gates` in the sandbox); `workers()` is the same in v4.0.0's `node-firebase/verify`. Item 4's lock queue was reproduced locally (16 workers under load: a 60 s hook timeout; 2 workers: all passed), and item 5 with the pipe's folder made read-only (the CLI exits on `EACCES`, the loader form passes).

## Recommended next step
**Direct dispatch,** one item at a time. Each is a small, settled change.

## Open questions
- Item 1: should the publish guard flag it (mechanical), or should the rule be reworded (cheaper, softer)?

## Out of scope (do NOT pursue)
- Item 1 doesn't mean requiring a browser for every web change: only a bug a user sees, from a stage that has the route.
