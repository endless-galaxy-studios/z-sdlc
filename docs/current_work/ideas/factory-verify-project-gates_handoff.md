---
type: handoff
slug: factory-verify-project-gates
created: 2026-12-16
status: pending
trigger: deferred-work
recommended_next_skill: sdlc-lite-plan
source_session_summary: "An adopting project's factory enablement (node-firebase profile) found that verify never runs the project's own CI checks; the project built a fix on v3.x, and v4.0.0 doesn't carry it"
active_deliverable: null
related_files:
  - bundles/factory/tree/profiles/node-firebase/verify
  - bundles/factory/tree/agent_job.sh
  - process/factory.md
---

# Handoff: let a project add its own CI checks to the factory's `verify`

## Why this is a handoff
A node-firebase project's `execute` run opened a code PR that its own `/opt/factory/verify` passed and CI failed. The CI step was a bundle-size check its build chains in. No `verify` area runs such a check, and `process/factory.md` § Stack Profiles says so ("a check a project's build script chains in (a bundle-size gate, a generated file) is left to CI on the PR"). The agent couldn't see the failure, and only a person's review could start the revision that fixed it.

The project built a fix on z-sdlc v3.x and is holding its PR. Checked on 2026-12-16: v4.0.0 doesn't carry it. v4's `node-firebase/verify` areas are still `lint|typecheck|test|changed|vite|probe`, and the sentence above is unchanged.

## What needs to happen
Decide upstream how a project gives `verify` its own CI checks, and build it for every profile. The project's version is one design to start from:
- **The list.** `factory.json`'s `stack.gates` holds plain command lines, each a direct call of a file (never a package script, per `verify`'s own rule). `agent_job.sh workspace` validates each one (a charset with no shell syntax, at most 200 characters and 30 entries, a single line) and writes it to `verify.conf` as a `gate=` line before the agent starts.
- **The area.** A `gates` area in `verify` runs each gate from the node root after the build-first packages. It keeps going after a failure and exits 1 if any gate failed. It joins the default set only when gates are listed, so with none listed `verify` is byte-identical to before.
- **The tests.** The project added tests for the validation, the `gate=` lines, `--print`, keep-going and exit status, and zero gates matching the upstream copy. It also added a tripwire in its seeded test file that goes red if a migration stops writing or running the gates.

**What v4 changes in that design:**
- `node_configs.py` and the config pins are gone, so the area has to be rebuilt on v4's `verify`.
- `tests/test_codeowners.py` is replaced, so the tripwire needs a new home.
- The publish guard no longer reads CODEOWNERS. So "the agent can't publish a weakened gate" no longer holds; what does hold is that CI runs the same check and the code-owner review sees any change to it.

## Evidence
- **The failing step:** CI's step "First-paint gate", running the project's bundle-size script (`node scripts/<measure script> --check --web`), printed "B grew 110 bytes gzip over the … baseline (budget 51)". Every other check passed.
- **The fix working:** the project's `verify gates`, run on that PR's first head, failed the same gate ("verify: failed: gate … --check --web") and ran the other 15. On the project's main it passed in about 35 s locally.
- **Inside the sandbox:** the revise run's agent ran that check there before and after its fix (exit 1, then exit 0), so at least that check works in the sandbox.
- **The project's PRs:** its #223 (open, held for this import) and its #222 (merged, a separate gap, in `factory-change-check-evidence_handoff.md`).

## Recommended next step
Run **`/sdlc-lite-plan`** with this file as the seed.

Reasoning: the approach is clear for node-firebase, but it should cover every profile, and the gates' place in the default run is a design choice (time and context per run).

## Open questions
- Should every profile get it, and should the list sit in `stack` or beside each package?
- Default-on, which costs about 30–60 s per default run for 16 gates, or a named area the stage prompts ask for once before finishing?
- Where does the migration tripwire belong now that `tests/test_codeowners.py` is reseeded?

## Out of scope (do NOT pursue)
- Running a project's `pnpm verify` or Makefile target. `verify`'s rule against package scripts stands.
