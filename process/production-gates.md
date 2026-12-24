# Production Gates

How a plan handles work that touches production: deploys, migrations on a shared database, restarts, backups, and checks against a live system. That work happens only in **gates**, stops between phases that CD approves. Phases never touch production. In a software factory project, production follows a release branch by default, and a deploy is a release PR CD merges (§ With a Release Branch).

The rule exists so that production work is always visible, approved and reversible. In one project, a plan mixed a deploy into a phase ("Phase 3: code + Deploy step 1"), and nothing that runs plans unattended could tell which steps needed production.

## What a Gate Is

A gate sits between two phases. It holds the production steps the plan needs at that point, and nothing else: no code changes, no reviews. CD approves each gate; who does its steps is § Who Does a Gate's Steps.

**Gates aren't phases.** They don't count toward a plan's phase limit (7 for `sdlc-plan`, 4 for `sdlc-lite-plan`).

**The last item in a plan is always a phase.** It reads the last gate's results, writes the records and sets the catalog to Complete. A plan that ends in a live check still has a closing phase.

**No phase after a gate starts before the gate is done,** whether or not its Depends On names the gate.

**Status:** approving a deploy gate is CD's authorization to deploy before the deliverable is Validated (`[sdlc-root]/process/deliverable_lifecycle.md` § Deployed). The deliverable stays In Progress until the closing phase.

**Gates aren't prerequisites.** A wait on another deliverable is a `Depends on` entry (`[sdlc-root]/process/deliverable_lifecycle.md` § Dependencies), not a gate.

## Who Does a Gate's Steps

CD decides and approves. Each step goes to the first of these that can do it:

1. **The project's production runner,** for every step its operations catalog covers (§ Operations Catalog).
2. **A Claude session CD is working with, for steps that only read.** It checks the system itself, posts what the gate asks for, and says a session made the check.
3. **The project's production operator, for steps that change production:** the person or team the project names for it, who knows what a change can affect. In a software factory project that's `factory.json`'s `production.operator`, and the factory sends them the gate's section itself, whole; elsewhere, the project's `CLAUDE.md` names them, and a session sends it, with what to report back. So the section has to stand on its own: every step marked `Session:` or `Operator:`, every code block closed before the next gate or phase, and every appendix it names in the plan. With nobody named, it's CD, and a session runs such a step only when CD tells it to.

**Told to approve a gate, a session sees to its steps first.** It approves once every result is posted and as the gate expects; otherwise it says what's missing or wrong, and doesn't approve. An unattended run never does a gate's steps (§ At a Gate).

**The operator's steps are only the change.** Every check around it is a step that only reads, so it's a session's: what must be true first, what the change is measured against, and whether it worked. The operator's part is the change itself, in as few commands as do it, with what shows it worked, its undo, and what must not be touched. The operator plans and reviews for themselves what they run, so each line a plan adds is one more to get wrong and reject. If their part runs past about 20 lines, a check has slipped into it.

**A plan gives CD only what needs CD:** a decision, or a step nobody else has the access for. A read-only check the catalog has an operation for is the runner's.

**A live check goes in a deploy's own gate only when its failure should undo the deploy.** A step that fails ends the gate and runs its rollback, so a check of something that wouldn't justify one goes in a read-only gate right after.

## The Gate Section

A gate is its own section in the plan, between the phases it separates, and its own row in the Phase Dependencies table (`G1 | Phase 3 | CD | —`). A phase that needs the gate's results depends on it (`Phase 4 | G1`).

````markdown
### Gate G1: [what happens in production, in plain words]

**After:** Phase 3. **Changes production:** yes | no (read-only).
**What you're approving:** [for CD, who hasn't opened the plan: what this does to production, what people notice and for how long, in about 60 plain words]
**Why here:** [why this happens between these phases and not later]
**Preconditions:** [what must be true first: a backup within 24 hours, no deploy in flight]
**Runbook:**
- [ ] [each step, with the exact command or operation, in order. In a gate done by hand, each starts with whose it is: `Session:` (only reads) or `Operator:` (the change)]
**Report back:** `field`: [what it is and which phase uses it]; ...
**Rollback:** [how to undo it, or "none: read-only"]

```gate-ops
{"steps": [{"op": "backup-now"}, {"id": "deploy", "op": "deploy", "with": {"sha": "${head}"}}],
 "rollback": [{"op": "deploy", "with": {"sha": "${steps.deploy.previous_sha}"}}]}
```
````

- **CD reads the gate, not the plan.** The request CD approves is built from this section and the plan's Approval Brief (`[sdlc-root]/process/writing-for-cd.md` § Approval Requests), often days after CD approved the plan. So the title, What you're approving, Why here, Preconditions, Report back and Rollback are written for someone who hasn't opened the plan: say what a thing is before using its name, and never lean on another phase's or appendix's label alone ("Appendix A is done" says nothing; "the new mount is in place (Appendix A)" does).
- **What you're approving:** the decision in plain words. A gate the runner doesn't do says what CD is confirming. No commit, path or operation name: the request adds those itself.
- **Runbook:** what someone would do by hand. Exact commands, never "deploy as usual".
- **The work by hand is the runbook, all of it.** Everything that must be done by hand for production, whoever does it (§ Who Does a Gate's Steps), merging an infrastructure PR and rolling it out included, is written as steps of the gate it belongs to. "All of it" is about where the work is written, not who does it: each step still goes to whoever that section names. Never put it in an appendix, in a precondition, or in a gate that only checks that it was done elsewhere: CD then sees a small check to approve, not the work behind it, and approves it undone. A precondition is something already true, or someone else's to make true. The plan's first item is a phase, so what CD must do before any phase can start goes in the Approval Brief's What you need to do (`[sdlc-root]/process/writing-for-cd.md` § Approval Briefs), where CD reads it before approving the plan.
- **A command that would be refused is a plan defect.** For each script a gate runs by hand, a plan reviewer reads the script's own refusal rules (the branch, the commit, a clean checkout, a flag or an account it insists on) and confirms that the plan's state at that step passes them. A script the reviewer can't read is named in the review, never assumed to run.
- **Report back:** the values later phases need from the gate: snapshot identities, hashes, timestamps, versions. A later phase cites them as `G1.field`. A gate whose results nothing reads still reports its outcome.
- **Rollback:** required when the gate changes production. Schema changes are expand-only, so a rollback can redeploy the previous code and keep the schema. A broker that can't roll back (a release-branch project's: `[sdlc-root]/process/factory.md` D4 rule 13) can still run a gate that changes data, when the gate takes a backup (`backup-now`) before that step: the rollback line then says CD restores that backup, which is CD's runbook, never an operation.
- **`gate-ops` block:** only when the project has an operations catalog (§ Operations Catalog). Otherwise leave it out: the runbook is the gate.

## Before a Gate: Review, Then Commit

**A gate never ships unreviewed work.** When execution reaches a gate, it runs the review loop (`[sdlc-root]/process/review-fix-loop.md`) over the work since the previous gate, or since the start, with the same exit bar and round cap as the completion review. Then it commits that work. A loop that ends with a critical or major finding open escalates instead of reaching the gate. The completion review at the end covers only the work after the last gate.

## At a Gate

**Interactive run:** present the gate as an approval request (`[sdlc-root]/process/writing-for-cd.md` § Approval Requests: the runbook, report-back fields and rollback included) in a completed message, then ask with `AskUserQuestion` whether CD approves it. The steps then go to whoever § Who Does a Gate's Steps names: the runner, this session for what only reads, the operator for a change. Collect the report-back values or the runner's result; ask CD only for what CD did. If a step uses `${head}`, push the branch first so the runner can reach that commit. Record them in the result doc's Gates section, then continue with the next phase. If the gate fails, CD decides: roll back, retry, or stop. A failed gate is never worked around inside a phase.

**Headless run:** stop before the gate with status `awaiting-approval` (the caller publishes the commits before it asks for the gate). The gate is the action plan awaiting approval: name it in `stage` (`sdlc-execute — after gate G1`), and in a `gate` field if the caller's schema has one. List its steps under `outbound`. The run never does a gate's steps itself: they are live-system changes (`[sdlc-root]/process/headless-mode.md` § Outward Actions Go to the Caller).

**Headless restart after a gate:** the caller passes the gate's result. If the gate succeeded and every report-back field is present, record the result in the result doc's Gates section and continue with the next phase. Otherwise stop with `needs-input`, saying what's missing or what failed.

**An approval is not a result.** Approving a gate the runner doesn't do says only that CD approved it. When its report-back values are missing, get them first (§ Who Does a Gate's Steps); a headless run asks for them. Never write down a check as passed that no value or runner's result shows.

## Operations Catalog

A project with a production runner (in the software factory, a runner that runs gates after CD approves them) keeps an **operations catalog**: the only operations the runner can do, each a reviewed script with typed parameters. The project's `CLAUDE.md` names the catalog's path. A plan's gates then carry a `gate-ops` block naming only catalog operations.

- **Parameters** are typed: the catalog gives each one a pattern its value must match. A value is a literal, or a placeholder resolved when CD is asked to approve:
  - `${head}`: the commit the execution branch is at;
  - `${G<n>.<field>}`: an earlier gate's report-back value;
  - in `rollback` only, `${steps.<id>.<field>}`: a value from a step of the same run, resolved when the runner runs it.
- **Two approvals.** Approving the plan approves what each gate may do. Approving the gate, when execution reaches it, approves doing it now with the values filled in. The runner runs exactly what CD approved, once.
- **Rollback steps** in the block run automatically when a step fails, and only those.
- **No agent runs operations.** Agents write the plan and the code; the runner does the gate.
- The factory's catalog format, runner and approval rules are in its design rules (D4).

Without a catalog, the runbook is the whole gate, done by whoever § Who Does a Gate's Steps names.

## With a Release Branch

In the software factory, production follows a release branch by default (`factory.json`'s `release.branch`, `release/production`; `[sdlc-root]/process/factory.md` D4 rule 13). It deploys only when CD merges a PR into that branch: every host serving production deploys it by itself. (A host that can't follow a branch uses the fallback, execution-PR gates.) A plan on a release branch deploys in either of two ways, or both.

**Partway through, in a release gate.** A gate with a `**Release:**` line deploys the work up to it. When execution reaches it, the factory pins that commit and opens a release PR from it into the release branch, and CD's merge is the deploy. The gate then checks production as any gate does, and the next phase starts once it's done:

````markdown
### Gate G1: [what reaches production, in plain words]

**After:** Phase 2. **Changes production:** yes.
**What you're approving:** [for CD, who hasn't opened the plan: what this does to production, what people notice and for how long, in about 60 plain words]
**Release:** [what production needs from the work so far, in one line]
**Why here:** [why production needs it before the next phase]
**Preconditions:** [what must be true first]
**Runbook:**
- [ ] Merge the release PR the factory opens; merging deploys.
- [ ] Approve the gate run that follows; it checks production runs the release.
**Report back:** `field`: [what it is and which phase uses it]; ...
**Rollback:** through the host, then a revert PR into the release branch and a `baseline`; after a migration, fix forward instead (expand-only, never reverted).

```gate-ops
{"steps": [{"op": "health"}]}
```
````

- **The project's broker must take release gates:** its catalog says `"release_gates": true`. Until it does, the plan guard refuses a release gate, with or without a `gate-ops` block, so a plan whose later phases need production waits for the broker, or deploys at the end through a Release section.
- **A gate must fit its run.** The plan guard adds up the broker's own time (the catalog's `gate_overhead_s`), a release gate's wait, and every step and rollback step at its timeout, and refuses a gate whose total is over the gate run's job limit. Split a long gate in two, or use fewer or shorter steps.
- **Its `gate-ops` block is optional** and holds only read operations, run after the deploy. It has no `rollback`: the broker can't deploy, so a failed release gate is CD's: rolled back through the host and a revert, or, after a migration, fixed forward.
- **Merging deploys everything behind the gate's commit:** the default branch's commits the release branch doesn't have yet go too. The release PR lists them.

**When the work is done, in a Release section,** after its phases:

````markdown
### Release

**Why:** [what production needs from this deliverable, in one line]
````

The plan's PR shows the release. When CD merges the plan's execution PR, the factory opens a release PR from the default branch into the release branch, or comments on the one already open, and merging that PR is the deploy. It carries only what the plan's release gates haven't.

The plan's other gates hold only what isn't a deploy (a backup, a live check). A release gate or a Release section in a project without a release branch (the fallback, `release.branch` empty, for a production host that can't follow a branch yet) is refused: there, a deploy is a gate's operation. A project without a production tier can have no gates at all, release gates included, since every gate's check runs through its broker. A Release section still releases there: CD's merge of its release PR is the deploy, and nothing in the factory checks production afterward.

## Red Flags

| Thought | Reality |
|---|---|
| "The deploy is one command; I'll fold it into the phase" | Production work goes in a gate, so it is approved and can be rolled back. |
| "The phase can run the migration on production; it's tested" | Phases never touch production. Put the migration in a gate. |
| "The gate's code passed the phase checks, so it's ready to ship" | A gate needs the review loop over the work since the last gate first. |
| "Headless, but the gate is read-only, so I'll run it" | A headless run never does a gate's steps. Stop with `awaiting-approval`. |
| "The gate failed; the next phase can work around it" | A failed gate stops the run. CD decides. |
| "The rollout is CD's, so it goes in an appendix and the gate checks it" | CD reads the gate, not the appendix. The rollout is the gate's runbook. |
| "The operator runs the whole runbook, checks included, so nothing is missed" | A session makes the checks. The operator does the change alone, in steps short enough to review in one read. |
| "CD approved the gate, so its check passed" | An approval is not a result. Ask for the values the gate reports back. |
| "The plan ends with the post-deploy check" | The last item is a phase that writes the records. |
| "This needs 6 phases plus 2 gates, 8 in all, over the limit of 7; time to split" | Gates don't count toward the phase limit. Count the phases. |

## Integration

- **Templates:** `[sdlc-root]/templates/planning_template.md`, `[sdlc-root]/templates/sdlc_lite_plan_template.md` (the gate section), and the result templates (the Gates section)
- **Planning:** `sdlc-plan`, `sdlc-lite-plan` put production work in gates
- **Execution:** `sdlc-execute`, `sdlc-lite-execute` review and commit before a gate, then stop at it
- **Headless rules:** `[sdlc-root]/process/headless-mode.md` (approval gates; outward actions)
- **Dependencies:** `[sdlc-root]/process/deliverable_lifecycle.md` § Dependencies
