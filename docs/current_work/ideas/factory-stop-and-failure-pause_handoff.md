---
type: handoff
slug: factory-stop-and-failure-pause
created: 2026-12-20
status: "pending: scoped, nothing built; CD hasn't decided whether to build either"
trigger: idea
recommended_next_skill: none
source_session_summary: "Compared the factory with the organization's sysadmin agents. CD wanted factory:working built now, and these two scoped: a stop for the whole factory, and a pause after repeated failures"
active_deliverable: null
related_files:
  - process/factory.md
  - bundles/factory/tree/halt.py
  - bundles/factory/tree/templates/factory-pause-stop.yml
  - bundles/factory/tree/templates/factory-start.yml
  - bundles/factory/tree/reply_sweep.py
---

# Handoff: a stop for the whole factory, and a pause after repeated failures (scope only)

## Why this is a handoff

The organization's sysadmin agents have two controls the factory lacks:
- **A stop for everything:** a stop label on any open issue pauses every session and every change until CD lifts it. A separate freeze issue stops every change.
- **A fuse:** after each failed session they wait longer before the next one, and five failures in a row open the stop themselves.

The factory's halts (`factory:stop`, `factory:pause`) work one issue at a time. Nothing notices when every run is failing for the same reason: an expired token, a runner offline, a broken import.

CD (2026-12-20): "i'd like to scope out a stop for the factory, not sure if i want it right now. same with pause after failures." This file is that scope. Nothing is built, and CD hasn't decided to build either. Factory code starts in the incubator, as for any factory change (CLAUDE.md § When Editing This Repo).

## A. A stop for the whole factory

### What works today, with nothing built

| Way | What it stops | What it leaves |
|---|---|---|
| Disable the stage workflows (`gh workflow disable`) | New runs of those workflows | Running runs go on. A writer job's dispatch of the next stage fails, and each failure is reported. Nothing is held for later, and no item says why it waits |
| Stop the runners on the runner host | Agent jobs: they queue, and GitHub cancels them after 24 hours | Hosted jobs still run (starts, writers, the reply handler's intake). The hourly sweep reports agent jobs waiting for their runner |
| `factory:stop` on each issue | Everything on that issue, with held work re-run when it's lifted | Only one issue at a time |

### What a built stop adds

- **One switch.** It can be thrown from the GitHub phone app.
- **Held work re-runs once each on lift**, as `halt.py lift` already does for one issue.
- **Each item says why it waits**, per D1 rule 7: nothing waits in silence.

### Decisions it needs

| Question | Options | Notes |
|---|---|---|
| Reach | One repository, or every project running the factory | An organization-wide stop needs one place every repository reads. An organization Actions variable reaches every repository's workflows, but isn't easy to set from a phone. An issue in one repository is easy to set, but other repositories need the App installed there to read it |
| The switch | A `factory:freeze` label on any open issue (as the sysadmin agents do), one dedicated issue, or an Actions variable | A label fires the label listeners, which ignore bot senders. It needs a row in § Labels and in `bootstrap.py` |
| Running runs | Cancel them, as `factory:stop` does, or let them finish and hold new starts | Either way, publishing runs, gate runs and releases always finish (halt.py's rules) |
| Which workflows obey it | The stages' starts (triage, plan, implement, revise, revise-doc, the gate request, release), and the non-stage workflows that start an agent or write | The non-stage ones are the reply handler's classifier, improve, the CI watch's fix, the conflict sweep's resolve, the follow-up filer, split and smoke |
| Who lifts it | Anyone may set it; only CD lifts it (as the sysadmin agents do), or only CD does both | Lifting the freeze never lifts an issue's own `factory:stop` |

**Rough size:** medium.
- `halt.py` gains a check for the factory-wide switch next to `halted`. Each start's halt step reads it.
- Lifting re-runs held work across many items.
- Each non-stage workflow gets its own check.
- **Live trials:**
  - a freeze holds a start, and each held item says why;
  - a running agent is cancelled or left to finish, whichever was chosen;
  - a publishing run, a gate run and a release still finish;
  - a lift re-runs each held run once;
  - an issue's own stop outlives the lift.

## B. A pause after repeated failures

### Today

Each failure is reported on its own item (`report-failure` jobs). The runner audit and its suggested outside heartbeat watch the runners. Nothing counts failures across items.

### Decisions it needs

| Question | Options | Notes |
|---|---|---|
| What counts | Failures of the factory itself: an App token not made, a runner lost, a checkout, an agent process that exited without a result (expired OAuth, an API error), a failed MCP check | Never an agent's own result (`failed`, `escalated`, `needs-input`), a red CI, a held start or a refused gate. Today the run's jobs' conclusions tell these apart only roughly: telling them apart reliably may need each `report-failure` to record its cause in a marker or the run summary |
| How many | N in a row across the repository (the sysadmin agents use 5), or N within a time window | "In a row" ignores how long ago a failure was, so one failure from last week and four today count as five |
| Where the count lives | Read from GitHub when checked: the last N completed stage runs and their jobs | No database. This is what replaces the sysadmin agents' dispatcher store |
| Who checks | Each `report-failure` job, right after it reports, or the hourly sweep | `report-failure` acts at once. GitHub can start the sweep hours late (D1 rule 7) |
| What tripping does | Open an issue that tells CD (alert only), or also throw A's switch | Alert only is useful on its own, and it needs nothing from A. Throwing the switch needs A built first |
| Waiting longer after each failure | The sysadmin agents wait longer after each failure | It fits the factory badly: its runs are started by events, with no dispatch loop to slow. Leave it out |
| Reset | When CD closes the alert or lifts the freeze, the count starts again from runs after that | |

**Rough size:**
- Alert only: small. A counter called from `report-failure`, an issue with a marker so it's opened once, and tests.
- With the switch: small on top of A.
- **Live trials:**
  - a planted streak trips it once;
  - an agent's own `failed` doesn't count;
  - a reset starts the count again.

## Suggested order, if CD goes ahead

1. **B, alert only.** Cheapest, and useful alone.
2. **A**, the factory-wide stop.
3. **B wired to A**, so a streak stops the factory.

## Open for CD

- Build either, and when.
- A's reach: one repository or the organization.
- A's effect on a running agent: cancel or let it finish.
- B's threshold, and whether it should stop the factory or only alert.
