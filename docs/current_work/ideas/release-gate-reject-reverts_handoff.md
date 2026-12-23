---
type: handoff
slug: release-gate-reject-reverts
created: 2026-12-23
status: "pending: CD chose the behavior; nothing built, and three design decisions are open"
trigger: idea
recommended_next_skill: sdlc-lite-plan
source_session_summary: "Took a project's first release gate through production. CD asked what rejecting its gate run would have done, and the answer was: nothing to production"
active_deliverable: null
related_files:
  - process/factory.md
  - process/production-gates.md
  - bundles/factory/tree/gates.py
  - bundles/factory/tree/bootstrap.py
  - bundles/factory/tree/templates/factory-gate.yml
  - bundles/factory/tree/templates/factory-advance.yml
  - bundles/factory-broker/tree/production/factory_op.py
---

# Handoff: rejecting a release gate takes the release out of production

Line numbers are at `e6605c0`.

## Why this is a handoff

A release gate has two approvals. CD merges the release PR, which deploys. CD then approves the gate run, which checks production and lets execution continue. A project ran its first one on 2026-12-23. It passed, so the rejection path below was read in the code, not seen live.

Rejecting the gate run today changes nothing in production. The factory posts "rejected" with the generic advice (retry, request changes, close the PR) and doesn't say the release is still live. It does say so, with rollback steps, when the gate's own check fails. So CD's "no" gets less of a response than a failed health check.

CD (2026-12-23):
- "if i reject g1, that means the release is not good and we should roll back"
- "the revert pr should be auto merged since we rejected the release"
- "we'll also need to autocreate an issue with details about the failed/reverted deployment"

The source session was shipping that project's release, not changing the factory.

## What needs to happen

When CD rejects a release gate's run, the factory:

1. **Opens a revert PR** into the release branch and checks that its tree is exactly the release branch's tree from just before the release merged.
2. **Merges it without asking again.** The rejection is the approval. Hosts deploy the release branch by themselves, so this merge puts the old code back. No host rollback API or host credential is needed.
3. **Checks production** serves the reverted head and is healthy.
4. **Files an issue** about the release (below).
5. **Posts the result** on the execution PR, linking the revert PR and the issue, and holds later gates until step 3 passes.

"Not ready to decide" needs no new control: CD leaves the run waiting.

### It stops and asks CD instead when

- **The release carries a migration.** The old code may not work with the new schema (D4 rules 11 and 13: fix forward, and a revert never touches a migration file).
- **Another release merged after it.** The revert would no longer restore a state that ran in production.
- **The revert conflicts, or its tree doesn't match** the pre-release tree.

In each case it still files the issue, and says plainly that the release is live.

### The issue

One issue per rejected or failed release gate, found again on a re-run rather than filed twice. It holds:

- the outcome: reverted, revert failed, or still live, and why
- the gate, its attempt, the execution PR, the release PR and the revert PR
- the release's merge commit and pinned commit, and the commit production is back on
- the commits that were taken out, marking those that aren't the execution PR's own
- each host's deployment before, during and after, where the check can read them
- the failed step and its outputs, or CD's rejection comment
- when it deployed, was rejected and was back, in UTC
- what shipping it again takes (below)

`gh api repos/<repo>/actions/runs/<run>/approvals` returns the review's `comment`, so CD's reason can be quoted. The result comment already carries the check's receipt.

## Decisions to make first

### 1. Who merges the revert

The factory App can't, by design. Rule 13 restricts updates of the release branch to organization or repository admins: "no App, team or deploy key". `check_release_branch` (`bootstrap.py:687`) reports any App bypass as a problem. The reason given is that an App that can merge there can deploy.

A GitHub ruleset bypass can't be limited to reverts. An App allowed to merge a revert can merge a release PR too, so only the workflow's own code would keep it to reverts.

| Option | What it costs |
|---|---|
| The factory App gets a pull-request-mode bypass | Reverses that part of rule 13. Every job holding the App's contents-write token could merge into the release branch |
| A second App, used only by the revert job, gets the bypass | The factory App stays as it is. One more App, key and Enablement step per project |
| CD merges the revert PR | No permission change, but it's the second ask CD said to remove |

The second option fits both what CD asked and why the rule exists. CD hasn't chosen.

### 2. How the broker accepts the revert

Its provenance check blocks every later gate after a revert, until CD records a `baseline`. That is an interactive root command on the host: it asks CD to type "yes" (`factory_op.py:3302-3380`). So an automatic revert would still leave CD a manual step.

The likely answer is for the broker to recognize the revert by what GitHub shows, as it does pinned commits: a merged PR from the expected App, whose tree equals the first parent of the release merge it reverts. It needs its own tests, since it widens what the broker accepts.

### 3. How production is checked after a rejection

The health check runs in the gate run's `execute` job, behind the approval of `factory-production`. A rejected run never gets there, and the broker requires an approved deployment. The check needs another route: a new kind of request, a read-only check outside the broker, or the hosts' commit statuses on the revert's merge commit.

## The trap: shipping again after a revert

Git counts the reverted commits as already merged. A later release from the default branch **leaves them out without any conflict or warning**, unless the revert is reverted first. Rule 13 says this for retrying the gate. It holds for every release after the revert too, including ones that have nothing to do with this plan, because a release PR also carries the default branch's other commits. The revert takes those out as well.

So the design has to:
- revert the revert as part of `factory:gate-retry`, and in the next release PR of any kind
- have the release PR say so, listing the commits that come back
- refuse to open a release PR that would silently leave reverted commits out

## Evidence

- **Rejected means display only:** `gates.py:68` (`UNSIGNED_STATUSES`), `gates.py:1082-1087` ("you rejected the run").
- **The "release is live" advice skips a rejection:** `gates.py:864`, `status not in ("refused", "rejected", "error")`. A rejection falls through to the generic text at `gates.py:883`.
- **Where a rejection is read:** the `report` job, `templates/factory-gate.yml:558`, from the run's `approvals`. Its App token holds issues and pull-requests write, not contents.
- **Today's manual path:** `process/factory.md` D4 rule 13, "A release gate can't roll back by itself".
- **Timing seen:** the project's web and API were both live about 3.5 minutes after the release PR merged. A revert should take about the same.
- **Host rollback APIs exist, and this design doesn't need them.** They restore an old build faster, so they stay CD's tool in an outage:
  - Vercel: `POST /v1/projects/{projectId}/rollback/{deploymentId}` or `vercel rollback`. Afterwards Vercel stops assigning production domains to new pushes until something is promoted, so a merged revert or fix won't go live by itself.
  - Railway: the GraphQL mutation `deploymentRollback(id)`, for deployments marked `canRollback`.

## Can ship first, by itself

Two parts need none of the three decisions:
- **The message:** a rejected release gate says the release is still live and how to take it out (`gates.py:864`).
- **The issue:** filed for a rejected or failed release gate, with the outcome "still live".

## Recommended next step

Open a new session in this repository and run **`/sdlc-lite-plan`** with this file as the seed. The behavior is settled, but the three decisions cross the factory, the broker and every project's rulesets, so a reviewed plan is worth it.

The plan also needs `process/factory.md` rule 13 and § Enablement, `process/production-gates.md`, the `bootstrap.py` checks and the broker changed together. Each path must run live before the tag (CLAUDE.md § When Editing This Repo): rejected and reverted, each stop case, a revert that fails partway, and a retry that ships the release again.

## Open questions

- Should a **failed** gate check revert by itself too? CD asked for the issue on "failed/reverted" deployments, but for the automatic revert only on a rejection. A failed check can be a false alarm.
- Does the execution PR stay open after a revert? Today CD fixes it or closes it by hand.
- What about production changes from earlier gates, or from hosts that don't follow the release branch? A code revert leaves both in place. The issue should at least list the earlier gates that were done.
- A project on the fallback (no release branch) has no release PR to revert. Is it out of scope?

## Out of scope (do NOT pursue)

- Giving the broker credentials that can change a host, or having it call the hosts' rollback APIs.
- Reverting migrations or restoring backups.
- Rejections of gates that aren't release gates. They have no release to revert, and undoing a step CD already did by hand is that gate's own Rollback.
