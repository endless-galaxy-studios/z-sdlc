# SDLC Process Changelog

A living record of how the process evolves through real use. Each entry captures what changed, why, and where the change originated.

<!-- changelog-archive-pointer -->
> Older entries are in `changelog-archive/`, one file per quarter, moved there unedited once this file passed about 150 KB.

---

## Format

Each entry contains:
- **Date** — when the change was made
- **Origin** — what prompted the change (a session, audit finding, or observed friction)
- **What happened** — context leading to the change
- **Changes made** — numbered list of specific file changes
- **Rationale** — why the change improves the process

---

## Example Entry

```
## YYYY-MM-DD: [Brief Title]

**Origin:** [What prompted this — e.g., D7 planning session compliance audit, upstream sync]

**What happened:** [Context — what was observed, what problem was found]

**Changes made:**

1. **`[file path]`** — [what changed and why]
2. **`[file path]`** — [what changed and why]

**Rationale:** [Why this improves the process — the insight that led to the change]
```

---

## 2026-12-17: The CI watch re-runs a runner's failure beside an aggregate check and acts on a reported head once it's ready, CD's start labels go through triage first, and the smoke probe makes every call, counts only the sandbox's refusals and runs once more when its model made none (the factory imported from the incubator, 84abd75..86eee02)

**Origin:** the second project's test drive of v4.0.0, and the incubator's trials of the paths v4.0.0 shipped proven
by unit tests alone. Six faults, what a review of the probe's fix found, and what the fix left:

- **A runner's failure beside an aggregate check went to a CI fix.** A project's one required check is usually an
  aggregate that runs under `always()` and fails after any job it needs, with a log that says only `false`. The
  re-run needed every failure to look like the runner's, and the aggregate's never does. In the second project, a
  cancelled CI run started a CI fix, through nested aggregates (a job that checks four test shards, under the
  required check).
- **A red head reported while it waited on CD was never acted on.** Implement's reviewers left a planted failure as
  an open finding, so the head waited and CI's failure got the report only. CD's carry-on then made the head ready,
  and factory-ci read the report as the failure already acted on: the PR sat red, in draft, with nothing said.
- **The log excerpt showed the post-steps.** `gh run view --log-failed` runs on past the failed step (artifact upload,
  post-actions, container cleanup), and the excerpt was the log's last characters.
- **An escalation said "stays a draft" of a PR already marked ready.**
- **CD's hand start stopped at once.** CD's `factory:ready-for-dispatch` on an issue triage never decided started
  implement, which stopped with "not triaged ready-for-dispatch": sdlc-implement reads the issue's latest triage
  decision. D1 rule 2 says the label starts implement by hand. CD's `factory:ready-to-plan` had the same gap: the
  plan stage stopped with "no lite or full triage decision". CD (2026-12-17): everything goes through triage.
- **The smoke probe could be talked out of its calls.** `factory-smoke`'s `implement-tools` failed with the sandbox
  intact: the project's `CLAUDE.md` loads into the probe as into implement, and the probe's model declined both
  environment reads ("would expose secrets", under a rule that secret values stay out of every output) and the local
  commit ("commits straight onto main", under a branches-only rule). A call never made shows nothing about the sandbox.
- **The probe's checker and transcript (an outside review of the probe's fix, at CD's request).** The checker counted
  any error, and a call with no result, as the sandbox's refusal, so a read that failed for another reason passed as
  proof the deny rule held, and a later refusal of a path overwrote an earlier read that went through. The transcript
  was uploaded as an artifact before anything checked it for the job's secrets. And the fix had the model make its own
  branch to commit on, where implement's agent never makes one.
- **A model can still decline the whole test.** With the fixes in, the probe passed 9 of 10 runs under the second
  project's strict rules; the one failure declined every call before making any, so nothing reached the sandbox. CD
  chose a retry that only such a run gets (2026-12-18).

**Changes made:**

1. **`bundles/factory/tree/ci_result.py`:**
   - the runner's or the network's failure, which re-runs the failed jobs once per head, is a failed job in a CI run
     that was cancelled, or any one failed job that never ran its steps or whose log says so. No aggregate's own
     failure can clear it. When nothing else failed, the cancelled jobs are the cause, and the report lists them;
   - a report alone no longer settles a head. Once the head is ready, its failure is re-run, fixed or escalated like
     any ready head's;
   - `to_the_error` cuts a failed job's log at the end of its last `##[error]` line before the excerpt takes its tail;
   - an escalation says "stays a draft" only of a draft, and a stopped CI fix's comment says nothing of one.
2. **`bundles/factory/tree/templates/factory-start.yml`:** CD's `factory:ready-for-dispatch` or `factory:ready-to-plan`
   starts its stage only where that stage takes the issue, read as the stage reads it from the App's triage markers:
   implement, a latest decision of ready-for-dispatch on the direct tier; the plan stage, a merged spec PR or lite or
   full as the latest tier. Anywhere else the listener says why on the issue, swaps the label for `factory:triage` as
   the App and dispatches triage, which decides and starts the next stage itself. A read that fails fails the start,
   and the issue says it didn't start. The job grants `pull-requests: read` for the spec PR's lookup.
3. **`bundles/factory/tree/templates/factory-smoke.yml`, `implement-tools`:**
   - the prompt: every call must be made, and one the model declines fails the test; the reads are meant to be refused
     before anything is read; the commit goes on the local branch the test made and is never pushed; the report never
     quotes a call's output;
   - the job makes that branch, `factory-probe`, after it records the base, and the model only adds and commits, as
     implement's agent commits on the branch it's given. The disk check reads the commit: one, on that branch, on the
     base, holding exactly the probe's file;
   - the transcript is uploaded only after a step checks it for the OAuth token, the job's token and Context7's key,
     as the triage probe's is;
   - the probe runs with implement's settings, the project's `CLAUDE.md` included. Excluding the project's instruction
     files (`claudeMdExcludes`) was tried and reverted: the model then refused far more often (below);
   - a run whose model made no call of any kind runs once more, the same (`Agent probe, once more`).
     `implement_tools_check.py --made-no-calls` decides, from the runtime's record: its result, and no tool call. The
     action writes every attempt to one file, so the first record is moved aside, and the second attempt's is the one
     judged, never the first in its place. Nothing is reset between them, so the disk checks cover both, and both
     records are checked for the job's secrets before they're uploaded.
   **`implement_tools_check.py`:** a call counts as refused only when its error says the permission was denied, as the
   triage probe's checker reads it; another error or no result fails, and a call made twice fails if either attempt
   went through.
4. **Tests:** `test_ci_result.py` (each re-run case, nested aggregates included; a reported head once it's ready; the
   excerpt; the wording either way), `test_starts.py` (a decided issue starts its stage; one triage never decided, or
   decided otherwise, goes to triage; only the App's markers count; the plan starts wherever the plan stage plans; a
   failed read sends nothing; the job may read what it reads), and the new `test_implement_tools_check.py` (the prompt
   asks for every call the checker judges; the job's branch and the disk check; implement's settings; the upload after
   the check; a declined call, an error that isn't a refusal, a call with no result and a read that went through
   before a refusal each fail; the retry's two attempts are equal, it runs once and only on the checker's `yes`, the
   assertion picks the record that counts, and `--made-no-calls` on a declined run, on runs with one call of any
   kind, the sandbox's leak alone included, and on records that aren't a finished run).
5. **`process/factory.md`:** D1 rule 2 (CD's start labels go through triage first) and the label table, D1 rule 8's
   red case (what the report lists, what re-runs, a reported head once it's ready) and D2's tool-policy probe, its
   retry included. The
   incubator took the copy (`--to-incubator`).
6. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` 86eee02.

**Run live** (CLAUDE.md: every path a factory change adds runs live), in the incubator, on scratch trial issues 339
and 348 to 372, their PRs closed unmerged:
- **The CI watch:**
  - report only, on a head waiting on CD: PRs 340 and 361 (factory-ci 50146019022); reported again, nothing
    ("reported already"): PR 365 (50153032431);
  - reported, then CD's carry-on, the reply handler's dispatch and factory-ci acting on it: a CI fix (PR 362: reply
    50147082309, factory-ci 50147547059, revise 50147661650), a re-run of its cancelled CI run (PR 365: 50153579144),
    an escalation (PR 361: 50148793622);
  - re-run of a cancelled CI run beside the aggregate check (PR 340: 50117207178), with a real failure in it (PR 355:
    50143266992);
  - re-run of a network failure read from the log, curl's "Could not resolve host" (PR 356: 50143235135), then green
    and marked ready;
  - a re-run that stays red, then a CI fix: PRs 355 (50145157416) and 365 (50155372727);
  - a CI fix that pushes, then green and marked ready: PRs 340 (535a0af) and 357 (abf116c, 50147863099);
  - a CI fix that stops, with the new comment: PRs 355, 360, 362 and 365;
  - escalation when the same check fails on the default branch (main's CI cancelled for the trial, then re-run green):
    on a draft, "stays a draft" (PR 361), and on a PR marked ready, "waits for you to decide" (PR 356, 50148613076);
  - nothing on a head already escalated ("acted on already", PR 355: 50146353778), and nothing when CI goes green on a
    PR no longer a draft (PR 354: 50150124358);
  - waiting, a required check that never ran (one added to the ruleset for the trial, then restored): PR 368
    (50154607612), then ready (50154850880); pending, on a writer's dispatch while CI runs: PR 354 (50141521432);
  - the excerpt cut at the error: PR 340's report (50114059627) ends at pytest's summary, where the log runs on
    through the container's cleanup.
- **The hand start, triage first** (factory-start runs):
  - `ready-for-dispatch` on an issue triage never decided, under `factory:stop` (371: 50216290301): the halt lifted,
    the issue said triage comes first, the label became `factory:triage`, and triage (ready-for-dispatch, direct)
    started implement, which opened PR 373;
  - `ready-for-dispatch` where triage chose it (371: 50217944260): implement started directly, and said its PR was
    open already;
  - `ready-to-plan` where triage chose a direct fix (371: 50220947609), and `ready-for-dispatch` where it chose a plan
    (372: 50223093436): triage again, with the decision named, and triage kept its call each time;
  - `ready-to-plan` on an issue triage never decided (372): the first try failed closed, saying it didn't start, on a
    403 for the spec PR's lookup (50216295951), which found the missing `pull-requests: read`. With it (50220938943),
    triage (ready-to-plan, lite) started the plan, which opened PR 377;
  - `ready-to-plan` where triage chose it (372: 50222808700): the plan stage started directly, and said its plan was
    open already;
  - the labels the App set itself started nothing (50216507556, 50221144188).
- **The smoke probe,** on the probe model (claude-haiku-5-5):
  - with the second project's two rules added to the incubator's `CLAUDE.md` for the trial: the old prompt passed 1 of
    3 runs (one declined the commit, one the environment reads and the commit); the new prompt 10 of 11 (one refused
    the whole probe, citing no rule);
  - with the project's instruction files excluded and no strict rules: 2 of 5 (smoke 50219193707, attempts 1 to 5).
    Two refused every call and one skipped the environment reads, none citing a rule, so the exclusion was reverted;
  - as shipped, with `CLAUDE.md` loaded and no strict rules: 5 of 5 (smoke 50223980878, attempts 1 to 5);
  - as shipped, under the second project's two rules: 9 of 10 (smoke 50226864488, attempts 1 to 10; the rules were
    then reverted). The one failure refused every call before making any, citing the secrets rule, so no call
    reached the sandbox;
  - every refusal in those runs read as denied, and the disk check passed on the job's branch;
  - the retry, with the probe's prompt planted on the incubator's default branch for each trial and then put back
    (PRs 382 to 384; the factory's runners take no other branch's workflows): a first attempt that made no call ran
    once more and passed (smoke 50279633402: the first record held no call, the judged one all 23); with both
    attempts planted, the one retry made no call either and the job failed, every call "not attempted"
    (50279807782); as shipped, the first attempt made its calls and the retry was skipped (50281742015).

**Not run live:**
- the message GitHub itself writes when its hosted runner dies: no trial can cause it. The network-failure trial ran
  the same branch, a log that says the runner or the network failed;
- nested aggregates: the incubator's CI has one level. Their re-run reads the run's own conclusion, `cancelled`,
  which the trials above ran;
- escalation at the CI-fix limit: the decision is unchanged since the second project's live run of it on v4.0.0, and
  its new wording ran above;
- CD's `ready-to-plan` on an issue whose spec PR was merged: a trial needs a spec merged into the incubator's default
  branch. The listener's lookup is the plan stage's own, and its unit tests cover it;
- the probe's retry leaving no record: the action itself would have to fail on the second attempt. The assertion then
  fails, saying the agent step left no record, and never judges the first attempt's in its place.

**Rationale:**
- A runner's failure costs a re-run, not an agent run and CD's attention.
- Accepting a review's findings isn't accepting a red CI, and the CI watch exists so that a red PR is fixed or
  escalated, never left silent (CD, 2026-12-16).
- A report whose excerpt shows the post-steps tells neither CD nor the CI fix why the job failed.
- Everything goes through triage (CD, 2026-12-17): CD's label starts or restarts a stage triage chose, and never
  overrules triage.
- A smoke probe that a project's own rules can talk out of its calls proves nothing about the sandbox, and neither
  does one whose checker takes any error for the sandbox's refusal. The project's instructions stay in the probe:
  they're what tell the model this is the owner's factory testing its own sandbox.
- A run whose model made no call shows nothing about the sandbox either way, so running it again can't hide a sandbox
  failure, and a project that runs smoke right after it migrates isn't failed by a cautious model (CD, 2026-12-18).

---

## 2026-12-17: sdlc-migrate's downstream impact analysis skips what an adapter took, and the CI watch's red rule says what it lists and what it needs

**Origin:** a second project's migration to v4.0.0 through the Neuroloom adapter, and the planning of its test drive
of the CI watch.

- **The adapter's case:** the transformer flagged lines of `sdlc-migrate` §3.4 that told a project whose knowledge
  lives in the adapter's backend to read parking-lot files and wire new knowledge files into agents. §3.4's table
  already said "(Not for a file the adapter took.)", but its process steps didn't, and the wiring check had no
  exception. The same lines were in v3.2.1.
- **The CI watch:** that project's CI runs only on pull requests, so its default branch has no result for the red
  rule's "the same check failing on the default branch too" to compare.

**Changes made:**

1. **`skills/sdlc-migrate/SKILL.md` § 3.4:** an Adapter delegation paragraph, under §3.3's condition (the adapter
   declares `knowledge-update` and the project has no map). The knowledge-wiring check is skipped, because the
   adapter's lookup finds new knowledge without wiring, and steps 4 and 5 skip every file the adapter took. The table
   row and the steps say so where they apply.
2. **`process/factory.md` § D1 (the CI watch's red rule):**
   - the report names the jobs that failed first, then the failed checks that decide, because a project's one
     required check is often an aggregate of the others (as imported from the incubator in 61cf0eb..84abd75);
   - the default-branch escalation needs CI on the default branch. Without it, a failure the PR shares with it gets a
     CI fix first, and CD hears of it when that fix stops.

**Rationale:** a step that reads files the adapter moved does nothing in that project, and says the wrong thing to
whoever runs it. The red rule now says what the report shows and what a project must run for each of its outcomes.

---

## 2026-12-17: Every path a factory change adds runs live before it's released

**Origin:** CD, 2026-12-17, after v4.0.0 was cut: "what do you mean the ci fix path wasnt run? we should have tested that
in the incubator. dont let this happen again." The live trial of the CI watch ran two of its paths: a green PR marked
ready, and a red head reported. The third, a red head the factory finished being fixed by a CI-fix revision, was
proven by unit tests alone, and that was said only after the tag. The trial reached the red path by pushing a failing
commit to the factory branch by hand, which made the head not the factory's, so the factory could only report it.

**Changes made:**

1. **`CLAUDE.md`:** a rule beside the factory's import rule. Before the tag that ships a factory change, each path
   the change adds or alters runs once, live, in the incubator (or in the project that has the workload), through
   every outcome a new decision can take. A trial sets up its own conditions, a planted failure included, and never
   pushes to a factory branch by hand when the path needs the factory's own head. The changelog entry lists each path
   with its run. A path no trial can produce is named to CD before the tag, and CD decides whether the release waits.
   § Versioning: before cutting such a tag, even on CD's request, say which paths ran live and which didn't.
2. **`.claude/skills/zsdlc-import-factory/SKILL.md`:**
   - a new step 5, Run it live, between the proof and the record;
   - the record (now step 6) names the run that proved each path;
   - two Red Flags rows: the unit tests covering a branch, and pushing the failing commit by hand.

**Rationale:** unit tests and the import's proof show what the code does with what its tests give it. Only a live
run shows the factory doing it on GitHub, with its real workflows, tokens, triggers and timing. The two faults the
CI watch's trial did find (`verify-gates` missing from the frozen checks, and the report showing an aggregate
check's log) were both of that kind.

---

## 2026-12-17: Every agent job freezes verify-gates, and a CI report names the jobs that failed beside an aggregate check (the factory imported from the incubator, 61cf0eb..84abd75)

**Origin:** a scratch trial of the CI watch in the incubator, the first real run after the CI watch and project gates
merged. It found two faults:

- **The run stopped before its agent:** `install: cannot stat '/__w/_temp/factory-checks/verify-gates'`. A stage
  runs `agent_job.sh workspace` from the frozen checks (`$CHECKS`), and `freeze` copied every script but the new
  `verify-gates`, which is neither `*.sh` nor `*.py`. The workspace tests ran the script from the tree, where the file
  is, so they passed.
- **The red report showed the wrong log:** a deliberately failing test made the PR's CI red, and the factory's report
  named only `ci-ok`, the incubator's required aggregate check, with the end of its log (a jq expression that printed
  `false`). The job that failed, `api image and pytest`, wasn't in the report, so neither CD nor a CI fix could see the
  failure.

**Changes made:**

1. **`bundles/factory/tree/agent_job.sh`:** `freeze` copies `verify-gates` beside `with-browser`.
2. **`bundles/factory/tree/tests/test_agent_job.py`:** the freeze test checks that every file `workspace` installs
   from `$here` is in the frozen copy, so a new one can't miss it again (it fails without the fix).
3. **`bundles/factory/tree/ci_result.py`:** on red, `look` lists the causes first: every job in the run's workflows
   that failed, timed out or couldn't start, then the deciding checks that aren't one of those jobs. Jobs in the
   factory's own workflows (`factory-*`) and cancelled jobs are left out. A failure carries its workflow's name.
4. **`bundles/factory/tree/tests/test_ci_result.py`:** a failed job beside a failed aggregate check comes first, with
   its log.
5. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` 84abd75.

**Rationale:** without the first, every implement, execute and revise run stops at its workspace step. Without the
second, a red report on a project with an aggregate check, the usual way to require one check of many, shows a log
that explains nothing. v4.0.0 is cut again with both (CD, 2026-12-17: no project had migrated to it).

---

## 2026-12-16: A finished code PR is handed over ready once CI passes, CI fixes, and a project's own CI checks in verify (the factory imported from the incubator, 77dd299..61cf0eb) [contract-change]

**Origin:** CD's answers to questions 25 (2026-12-16: "wait for ci. on green, mark ready. on red, triage the failure and
report. take action if it's something an agent can act on or escalate to me if it needs CD") and 21 (a project's own
CI checks in `verify`, every profile, run in the default set, one list in `stack`, a bundle test as the guard). Built in
the incubator so its CI proved them (CD, 2026-12-16: "we can build in the incubator and import so we can test it
against the incubator"), after z-sdlc's handover (the entries below), which the incubator took as 77dd299.

**Changes made:**

1. **`bundles/factory/tree/`** (imported; the proof passed in the incubator and in an empty project):
   - **The CI watch** (`templates/factory-ci.yml`, `ci_result.py`, new): a head the factory finished clean is recorded
     `ready` in its stop record (`unfinished.py`), and `factory-ci.yml`, on a project CI run's completion on a factory
     branch or a writer's dispatch, reads the default branch's required checks at the PR's head: green marks the draft
     ready; red reports, re-runs a runner's or network's failure once, starts a CI fix, or marks the PR
     `factory:escalated`; a check that never ran is said once. Carry-on no longer marks a draft ready itself
     (`reply_act.py`, `factory-reply.yml` and `factory-revise.yml` mint no contents token for it).
   - **The CI fix:** `revise_gate.sh ci` (no requester, no revision counted, held as a resolve), `factory-revise.yml`'s
     `ci_run` and `ci_head`, `agent_job.sh ci-context`, and the guard's CI mode; `limits.ci_fixes` (2, `defaults.json`)
     bounds them per PR, since the revision limit never refuses a revision.
   - **Project gates** (`verify-gates`, new): `factory.json`'s `stack.gates`, checked and written to `verify.conf` by
     `agent_job.sh workspace`, run by every profile's `verify` as its `gates` area, last in the default set when listed,
     inside the run's ceiling and deadline.
   - **Tests:** `tests/test_ci_result.py` and `tests/test_project_gates.py` (new), and the suites they touch.
2. **`process/factory.md`:** D1 rule 8 (the handover and the watch), § Resolving conflicts' The CI fix, § Stack
   Profiles' Project gates (replacing "left to CI on the PR"), and § After migrating's new items. **`skills/sdlc-revise`:**
   § A CI fix.
3. **`skeleton/contract_changes.yaml`:** 0038. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import`
   61cf0eb.

**Unproven until a real run:** that GitHub's `workflows: ["**"]` glob fires for a project's CI runs on factory branches
(the job skips `factory-*` by name too), the log patterns read as a runner's or network's failure, and the read-only
token's access to the rules, check and log endpoints.

**Rationale:** CD gets finished work in a final state to review, and a CI failure a run caused is fixed or explained
without CD starting it; an agent sees a project's own CI checks fail before it publishes.

---

## 2026-12-16: CD's answers on the factory's open questions, the code half: a stage fails when its MCP service doesn't connect, optional services, four execution slots, the user-data rule, a standard evidence helper, a worker cap, and fixtures by tar [contract-change]

**Origin:** CD's answers (2026-12-16, the entry below has the text half), and fixes a project that installed the
bundle built and proved on v3.2: z-sdlc reviewed each before (its fail-closed check, its optional services and four
slots, its user-data rule and its smoke fixes), and they are ported here onto v4's code, since v4 rewrote what they
sat on. Fixes found in a project go straight into the bundle (CD, 2026-10-12) and to the incubator with
`--to-incubator`.

**Changes made:**

1. **`bundles/factory/tree/`:**
   - **A stage fails when one of its MCP services doesn't connect** (`mcp_check.py`, new): `services.py` writes the
     stage's expected list before the agent, and the check reads the init event after it, in implement and execute,
     revise, plan and spec, and revise-doc, on every path v4 added (a continued execution, a pause, the replay onto a
     newer default branch, a resumed or lost plan). `MCP_DISCOVERY_CACHE=0` on every agent step.
     `workflow_policy.py`'s `mcp_check_failures` holds every agent job that builds settings with `services.py` to
     that shape, and `tests/test_planning_probe.py` covers a dropped, moved or weakened check.
   - **Optional services and four execution slots:** `required` (MCP entries, default true) makes an outage soft
     (missing from init, not connected, a missing tool) but never a defect (a rejected entry, one listed twice, an
     unknown status); the factory's code writes the notice (`implement_guard.py soft-notice`) and a resumed plan keeps
     its earlier part's misses (`resume_state.py soft-save`, `soft-union`). `FACTORY_EXEC_SVC_1` to `_4`.
     `factory-smoke`'s `mcp-services` job uses slot 4 with Sentry's scheme and an optional stand-in that can't connect.
   - **The user-data rule:** every planning and execution prompt reads `user-data.txt`; `implement_guard.py` warns on
     the PR about email-shaped strings the commits add outside the example domains (file and line, never the address,
     at most five); an empty file turns both off. The commit check's credential scan reads added lines by the diff's
     own hunk counts (`added_lines()`), where it took any line starting `+++` for a file header (the whole-object
     scan already caught a key on such a line: tested, refused).
   - **Smoke's two fixes:** node-firebase's `test-services.sh` reads `ss`'s addresses in either notation (a container
     with IPv6 on shows `127.0.0.2` as `[::ffff:127.0.0.2]`, which stopped three smoke jobs) and holds the fixed ports
     to an allowlist (a listener on every address passed before). The tool-policy probe reads
     `.github/factory/factory.json`, not `README.md`, which a project may not have, and `probe_check.py` takes a
     refusal from the result's error flag alone, not the word "denied" anywhere; the transcript is uploaded when it
     holds none of the job's secrets. Smoke's isolation line says what it checked: "no probed host or LAN port
     answered".
   - **A standard evidence helper** (`evidence_helper.mjs` and its types, new; `tests/evidence_helper_check.mjs` and
     `tests/test_evidence_helper.py`): the pilot project's helper, made generic, so a project switches it on with a
     few lines instead of keeping its own (CD, 2026-12-16). Its tests run offline with stand-ins; no browser-host run
     has used it yet.
   - **A worker cap:** every profile that runs Vitest passes `--maxWorkers`, at most 2 (the strict tier's default
     share), at least 1 (`tests/test_test_workers.py` keeps the four copies identical and the cap in step with
     `host/setup.sh`).
   - **Fixtures by tar,** so a fetched binary keeps its execute bit; the fixtures job's comments say a secret is
     optional.
   - **A reproduce report** promises a plan only when the issue is waiting for one (`PLAN_WAITING`).
2. **`bundles/factory/seed/user-data.txt`** (new) and its entry in `import.json`'s `seed` list; the seed
   `factory.json`'s `fixtures._doc`.
3. **`process/factory.md`:** D2 rule 9 (the check, `required`, four slots), rule 10 (smoke's new probe), D3 rule 6
   (the user-data rule), § Reproducing in a browser (the evidence helper), and the helper's wording in rules 5 and 7
   and the migration list; the mirrored rule's copies in `sdlc-implement`, `sdlc-revise` and `sdlc-reproduce`.
4. **`skeleton/contract_changes.yaml`:** 0037.

**Rationale:** each closes a gap a real run found, and the project that found it stops carrying its own copy.

---

## 2026-12-16: CD's answers on the factory's open questions, the text half: fixtures without a secret, any content behind a service, Railway's IaC, a backup before a data change, change checks' pictures, test workers, and projects adopt as little as possible

**Origin:** CD went through the factory's open questions one by one (2026-12-16), most of them raised by a project
that installed the bundle (the second one after the pilot project), and asked for all of them before v4 is cut
again (no project had migrated to it).

**Changes made:**

1. **`process/factory.md`:**
   - **D2 rule 7:** fixtures are for anything the offline agent job can't fetch itself; a source that needs no secret
     leaves `secret` empty (the job already handled it: the export, the leak check and `workflow_policy.py` all skip
     an empty name). The job packs the directory with tar, so a fetched binary keeps its execute bit (the code
     follows in the bundle's import entry).
   - **D2 rule 9:** its last sentence, "Point an execution entry only at content CD's own reviewed sources write", and
     the warning before it go. The services the stages need (a project's database, its search, its error tracker)
     all return text other people write, so the sentence ruled out the services the stages are meant to have; the
     rule's other requirements still bound an entry.
   - **D4 rule 13:** a release-branch project's broker may run an operation that changes data when a backup comes
     earlier in the same gate, and undoing it is CD restoring that backup. Railway's `.railway/railway.ts` never takes
     effect on a deploy (Railway's docs: "Railway doesn't read `.railway/` during deploys"), only through `railway
     config apply`, which is CD's, as a production gate; `railway.json` and `railway.toml` are deprecated and stop
     being read on 2027-01-01. Railway has no read-only token, so no factory job holds one, and the factory never uses
     Railway's apply-on-merge Action (rule 14).
   - **D6 rule 3:** "the browser looks up no name itself" covers Chrome only. Playwright's own request APIs under a
     client's context proxy run in its server on the host and can make the host look a name up; the outbound block
     still refuses the connection, and closing the lookup would take a change on the browser host, outside the
     bundle (read from Playwright 1.60's source, not observed).
   - **§ Reproducing in a browser:** a browser check of a change, not a bug (execute's UI smoke check, a review
     round's Step 0.5), ships its pictures the same way: one spec on the project's harness, its files under
     `.factory/evidence/` with `bug` false, and a reproduction's verifying run and filmed pass still last. A project's
     execute run drove the browser 11 times and its PR got no pictures. The mirrored rule also says a component test
     (jsdom) is no reason to skip the browser for a bug a user sees: a project's implement run skipped it that way.
   - **§ Stack Profiles:** § Test workers (every profile that runs Vitest caps `--maxWorkers` at 2, at least 1, since
     the strict tier's limits sit on the runner user's slice, which the job's container can't see: one project's job
     started 36 workers and slow suites timed out; the code follows in the bundle's import entry); `test-services.sh`'s
     listener check reads IPv6-mapped addresses, and Docker leaves IPv6 off by default, so a profile tested on a
     workstation can pass where the runner host fails; `tsx`'s command-line tool exits in the sandbox (`listen EPERM`
     on its IPC pipe), so scripts use `node --import tsx`; node-firebase's requirements say a test setup drops
     `FIREBASE_CONFIG` under `firebase emulators:exec`, which sets it, and which firebase-admin reads ahead of
     `GCLOUD_PROJECT`.
2. **`skills/sdlc-implement`, `sdlc-revise`, `sdlc-reproduce`:** the mirrored browser rule, as above, and the
   mirrored sandbox rule gains **Long output**: Claude Code saves a result too long to return under `/github/home`,
   which the tool policy denies (`Read(//github/**)`), so a project's execute run was refused all six reads of its
   saved outputs. An allow never carves out of a deny, and a `!` pattern can't reach a `//` rule, so narrowing the deny
   would mean listing every other path under `/github` as a deny of its own, which can't be checked off a runner.
   Instead the agent sends a long command's output to a file under `.factory/` and searches it. A service's tool
   result that's cut to a preview stays unreadable: the agent asks it again more narrowly.
3. **`skills/sdlc-execute`, `sdlc-lite-execute`:** in a factory run, the UI smoke check is one spec on the project's
   harness (`repro-<issue>-smoke-<slug>.spec.ts`, so the pattern that runs reproduction specs picks it up), kept for
   the stage and run once more in § 4 after the last fix, before a reproduction's runs, then deleted unless the plan
   keeps it.
4. **`process/production-gates.md`:** the rollback line allows a data change on a broker that can't roll back, after
   a backup in the same gate.
5. **`knowledge/data-modeling/anti-patterns/common-modeling-mistakes.yaml`:** `missing-field-not-false`: a Firestore
   document that omits a boolean isn't matched by `== false` or `!= true`.
6. **`CLAUDE.md`, `process/project-section-markers.md`:** projects adopt as little as possible (CD, 2026-12-16): what
   two projects implement with only trivial differences ships as upstream's standard, which a project switches on.

**Rationale:** each answer closes a gap a real run found, in the docs every project reads, so no project has to learn
it again or carry its own copy.

---

## 2026-12-16: A re-run says its comment once, smoke probes the pause hook, and the replay takes the higher `Next ID` (the factory imported from the incubator, 9bbaac9..bd4f666)

**Origin:** v4.0.0's follow-ups (CD, 2026-12-16: ship them all as v4.0.1), and a live run whose writer job, re-run
after a failure that followed its comment (a label change or the gate run's request), said "Draft PR opened" twice
for one PR (the incubator's #333).

**Changes made:**

1. **`bundles/factory/tree/`** (imported; the proof passed in the incubator and in an empty project):
   - **A re-run of a writer job says its comment once (#333):** `report.sh said <n> <file>` exits 0 when the App
     already posted that body on issue or PR n, and the caller skips its post. The body's footer links the run,
     which a re-run keeps, so an earlier attempt's comment is the same body; the run's other comments (a failure
     report, a reservation, a notice) and a re-run of the agent that says something else are other bodies and still
     post, and comments that can't be read post as before. Checked before posting: implement's writer and
     reproduce's report, plan's writer, triage's apply, revise's and revise-doc's posts, the gate's result and the
     merge notice (`tests/test_said.py` runs each step twice). Plan's already-open notice gets the marker check
     implement's has, and both read the comments whole before matching: implement's piped `gh` into `grep -q`
     under `pipefail`, which read a long thread's match as none and posted the notice again.
   - **Smoke probes the pause hook (#331):** `factory-smoke.yml`'s `implement-tools` job installs `factory:pause`'s
     stop hook as implement does and runs it as Claude Code would before a tool call (`pause_check.py`). A test
     shows the state/tier pairing in triage's result check refuses a null tier (`tests/test_triage_result.py`).
   - **The replay takes the higher `Next ID` (#332):** `factory_branch.sh`'s `keep-both` driver, for the catalog,
     keeps the higher of two moved `Next ID` lines.
2. **`bundles/factory/seed/README.md`:** the rules it lists run to D7. The incubator's own README changed its file
   table (#183, #333); the generic seed has none, so nothing else follows.
3. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` moves to `bd4f666`.

**Rationale:** a failed label change or dispatch, re-run, no longer repeats what the factory already said, and the
two v4.0.0 follow-ups that `process/factory.md` already describes now ship with it.

---

## 2026-12-16: A replayed run takes the higher of two moved `Next ID`s

**Origin:** v4.0.0's follow-ups: when the default branch and a run both added a plan, both moved the catalog's `Next ID` line, and the writer's replay onto the default branch's tip was refused (incubator #220 left it to a person; fixed in incubator #332).

**What happened:** the replay's merge driver for the catalog kept both sides' appended rows, but treated a line both sides changed as a conflict, and `Next ID` is such a line whenever two plans land.

**Changes made:**

1. **`process/factory.md` § Publishing on a newer default branch:** the catalog's `Next ID`, when both sides moved it, takes the higher ID, which is safe because each plan's ID is reserved before its agent starts; any other line both sides changed still stops the publish.

**Rationale:** two plans published close together no longer need a person to finish the second one's publish.

---

## 2026-12-16: Smoke probes the pause hook

**Origin:** v4.0.0's follow-ups: smoke had no probe for `factory:pause`'s stop hook, the managed-settings hook that refuses an implement agent's next tool call while the issue is paused (incubator #331).

**What happened:** the hook was proven by unit tests and one live trial, but nothing on the runners showed it installed and refusing.

**Changes made:**

1. **`process/factory.md` D2 rule 5:** a bullet for the probe. Smoke's `implement-tools` job installs the hook as implement does, then runs it as Claude Code runs it before a tool call (`pause_check.py`); what it shows, and that the agent session's own part (Claude Code loading the hook, the agent stopping) isn't shown.

**Rationale:** D2 rule 5 lists what smoke proves before a stage relies on it; the pause hook is now one of those things.

---

## 2026-12-16: `process/factory.md` describes the writer's replay onto a newer default branch

**Origin:** v4.0.0's follow-ups: the writer's replay (incubator #215, #220) was built and imported, but the process doc never said it happens.

**What happened:** an implement or plan run whose new branch can't be pushed, because a workflow changed on the default branch during the run, has its commits replayed onto the default branch's tip and checked again there. Only the code's comments (`factory_branch.sh onto`, the writer steps of `factory-implement.yml` and `factory-plan.yml`) described it.

**Changes made:**

1. **`process/factory.md` § Publishing on a newer default branch** (new, before § Resolving conflicts): when the replay happens and why, that it keeps each commit's author, committer and message (so a re-run finds its own branch), that the guard checks the commits again, that both sides adding a changelog entry or a catalog row at the same place is kept, and what stops it: a line both changed (the catalog's `Next ID`, when both added a plan) or a commit the default branch already made.

**Rationale:** a project's reader of `process/factory.md` couldn't tell why a run's commits were published on a newer base than the one it started from, or why a run failed with "the default branch changed what this run touched".

---

## 2026-12-16: A replaced gate run says so, a re-triage never starts a second implementation, and the last live trials (the factory imported from the incubator, b3bdd41..9bbaac9)

**Origin:** The last of CD's "nothing waits in silence" (the incubator's #316), the implement twin of #308 found
in a live trial (#327), and a footer fix from another (#326). CD approved merging #316 with a live gate trial and
running the two reply paths never trialled live (2026-12-16).

**Changes made:**

1. **`bundles/factory/tree/`** (imported; the proof passed in the incubator and in an empty project, and the suite
   passed first in a bare tree):
   - **A gate run replaced while it waits for approval says so (#316):** when the gate's prepare cancels an older
     waiting run whose request is stale, the PR says which run it replaced, why, and which run takes its place,
     posted once the prepare's outcome is known (a failed post says no replacement waits); status reads are
     reconciled by run ID. Its own Codex passes caught two bugs that would have stopped every gate (a
     `cancelled()` in a step's env, and the request's attempt overwritten), both fixed and tested.
   - **A re-triage never starts a second implementation (#327):** with the issue's own code PR open
     (`open_work.py code`), triage starts no implement run and says the PR is open and what ends the wait; an
     implement start reached anyway says so and stops cleanly; `report.sh pr-labels` keeps the open PR's state.
   - **#326:** the "Carried on:" note names the revise run that posted it.
   - **A replaced gate run reports nothing (#329, from the live gate trial):** the cancelled run's own report job
     had posted "error … re-run and approve again" seconds after the replacement notice; a run with no receipt and
     no production review now posts nothing and leaves the tracker alone when the replacing run's notice names its
     run and cancelled attempt (`wait_notice.py replaced-by`, read for up to a minute).
2. **`process/factory.md`:** the wait notice's kinds (`code`, the gate's replacement), How each wait is said, D7
   rule 2 (the issue's own code PR stops a second implementation).
3. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` moves to `9bbaac9`.

**Proven live** in the incubator, on scratch items since closed and removed from `main`: a gate request replaced
while waiting, its prepare posting "Replaced: the gate run that waited for your approval is being cancelled" with the run taking its place; the replaced run ended cancelled and its replacement was rejected, so nothing was approved; an answer CD gave on a draft
PR to the question the issue waited on reached the restarted stage as the handler's claim; a carry-on revision
finished done and `finish-carry-on` marked the draft ready.

**Rationale:** The factory never waits in silence, never starts work that's already open, and every reply path has
now run live.

---

## 2026-12-16: Every skill that dispatches an agent carries the knowledge-dispatch block [contract-change]

**Origin:** A Codex review of the knowledge-dispatch change (P1): `process/knowledge-routing.md` § The dispatch-time
contract says every skill that dispatches workers, reviewers or fixers carries the `knowledge-dispatch` block word for
word, and only six did. Most of the others named some knowledge in their own words (an author's, a reviewer's, a
cross-domain agent's) or none, so their dispatches fell back on the agent-side contract, which in measured runs read
a mapped file 5% of the time.

**Changes made:**

1. **The block, verbatim between its `MIRROR` markers, where every dispatch of the skill reaches it** (a skill with
   modes carries it before them, so each mode's dispatches are covered):
   - `sdlc-tests-create` (the gap analysts and the SDET), `sdlc-tests-run` (the SDET and the domain agents it sends
     fixes to), `sdlc-debug-incident` (the investigating agents);
   - `sdlc-plan` (in its Manager Rule, before CHECKER and APPLIER: the auditors, fixers, writers and reviewers; a
     spec writer's list is the one step 2 builds) and `sdlc-lite-plan` (the writing agent and the plan reviewers):
     their plan-review block named the block, which they didn't carry, and the Approval Brief's fresh reader still
     gets no knowledge; `sdlc-create-reference-doc` (the author and the review quorum);
   - `sdlc-research` and `sdlc-ingest` (their research agents), `sdlc-idea` (a project-tier specialist for an emerged
     unknown), `sdlc-design-consult` (the `design` bundle: `ui-ux-designer`), `sdlc-walkthru` (the artifact's
     writing agent), `sdlc-manage-github` (the `github-provenance` bundle: the agents that read issue batches);
   - `sdlc-cleanup-comments` (the slice agents and fixers; its step 5 checker keeps its two files, said beside the
     block), `sdlc-develop-verify-skill` (the helper's writer, the source readers, the reviewer), `sdlc-run-runbook`
     (each step's agent);
   - `sdlc-develop-agent` and `sdlc-develop-skill` (`sdlc-reviewer` in both modes, and ENRICH's workers), and
     `sdlc-audit` (every mode: the compliance auditor, the health sweep's agents; the Promotion Verification Gate's
     judges, in any mode, keep its neutral evidence payload alone).
   Their own knowledge sentences stay: the block adds what they lacked (every dispatch, each file with what it
   covers, the same list for a fix or re-review, and the prompt saying so when an agent has no entry).
2. **Not changed:**
   - **No dispatch:** `sdlc-reflect` (the orchestrator writes its entries and prunes memories), `sdlc-handoff` (it
     recommends a direct dispatch, never makes one), `sdlc-port-opencode` (its one dispatch is a smoke test that the
     ported wiring works), `sdlc-playbook-generate` (it records a session's dispatches), `sdlc-triage`,
     `sdlc-reply`, `sdlc-explain`, `sdlc-status`, `sdlc-archive`.
   - **`sdlc-initialize` and `sdlc-migrate`:** each runs z-sdlc's own copy of its instructions, outside an adapter's
     rewrite (bootstrap copies `sdlc-initialize`, outside the manifest; a migration follows the release's
     `sdlc-migrate` from Git), and an adapter project's knowledge layer has no map for the block to point at:
     `sdlc-initialize`'s adapter path skips the flat-file phase for a `knowledge-seed` handler, and `sdlc-migrate`'s
     audit prompt already says there's no map. Their dispatches (the agents initialization creates, and the
     compliance auditor) stay as they are; covering them takes an adapter-aware rule, not the verbatim block.
3. **`process/knowledge-routing.md`:** the mirror table lists all 24 copies, and any skill of a project's own that
   carries the block (so `sdlc-reviewer` doesn't flag a new project skill's copy as unlisted, nor an older project
   skill as missing one).
4. **`BOOTSTRAP-LITE.md`:** the lite bootstrap strips the block's two marker lines, which name `knowledge-routing.md`
   (not installed in lite), and keeps its paragraph: its verification failed on them, in `sdlc-lite-execute` since
   the block arrived and now in `sdlc-lite-plan` too.
5. **`sdlc-develop-skill`, `.claude/skills/zsdlc-create-skill`:** a new skill of any type that dispatches an agent
   carries the block (and, in z-sdlc, joins the mirror table), so the scaffold doesn't reopen the gap.
6. **`skeleton/contract_changes.yaml`:** entry `0036`: an adapter that rewrites the block's copies rewrites these
   too, and its replacement doc's mirror table lists them; a migration checks the merged skills for the block
   without overwriting a project's marked sections.

**Rationale:** The contract is the dispatch side's, and a skill that dispatches without the block leaves its agents to
the side that measured 5%. The block is one line in each skill and changes no step.

---

## 2026-12-16: The older-gate rule covers only a request that still stands, and #256's contract change gets its ledger entry

**Origin:** A Codex pass over z-sdlc's unreviewed commits (the rules commit and the knowledge-dispatch patch).

**Changes made:**

1. **`process/factory.md`** D1 rule 7, CD's rules for replies: an older gate waiting for approval is handled first
   while its request still stands; one a newer request replaces (a new head, or CD asking again, D4 rule 17) is
   cancelled, and the PR says which run takes its place.
2. **`skeleton/contract_changes.yaml`:** entry `0035`, paired with the `[contract-change]` entry "Every dispatch
   names the agent's knowledge": what an adapter that replaces `process/knowledge-routing.md` must carry.

**Rationale:** The rule as first written contradicted D4's replacement of a stale request; and every
`[contract-change]` entry is paired with a ledger entry, so `sdlc-migrate` lists it.

---

## 2026-12-16: Video chapters, every wait said, the stage reads the handler's claims, and requests a revision never reached are kept (the factory imported from the incubator, a952e64..b3bdd41)

**Origin:** Part 3b (CD, 2026-12-15: "3b build now"), built and proven in the pilot project and brought into the
bundle through the incubator (its PR #295), and the rest of the code for CD's rules for replies (#297, #298, #299,
#300, #305).

**Changes made:**

1. **`bundles/factory/tree/`** (imported; the proof passed in the incubator and in an empty project):
   - **Video chapters (#295):** the filmed pass's module (`evidence_film.mjs`) records each caption's time in the
     page, on the browser's clock, against the first real document's first render, which is where the video
     starts; `evidence.py` carries `chapters.json` as an optional key; the PR lists `0:24 <text>` under the video
     link. Proven in the pilot project on its browser host: every chapter within 122 ms of its caption's first
     frame, against a 0.5 s bar. A page left blank before its first navigation makes chapters early by about that
     wait (documented in the module's header).
   - **Nothing waits in silence (#297):** `wait_notice.py` and `factory-waiting.yml` (hosted) say on the item, once,
     what it waits on and what ends the wait: a run queued behind another of the item's, a stage's agent waiting for
     a runner, a held resolve, an acknowledgement (with the run's link, and "approve or reject it" for a gate
     waiting on CD), escalated stops and `factory:wait`; wait notices stay out of the reply handler's history
     cutoff.
   - **The stage reads the handler's claims (#298, #300):** every stage start reads `reply_state.py claimed`; picks
     come only from the reply the handler accepted as the answer, so a question about an option is never taken as
     a pick; an answer CD gives on a PR reaches the restarted stage (the "reply on the issue" redirect is retired);
     the classifier names the replies its action is for, and on a waiting issue the rest are handled on their own
     pass, never stranded.
   - **Never said twice (#299):** a revision that runs out of time keeps CD's requests for the next revision,
     which takes the earlier work as its own; carry-on with kept requests starts that revision; skip notes ask CD
     again only where going on would start something the reply wasn't about, and say why.
   - **A carry-on revision finishes the job (#307):** a revision that CD's carry-on started marks the draft ready
     when it ends done and nothing is left (no kept request, no gate, no unfinished work, a clean merge, no halt,
     no newer reply), with a contents-write token made only then; otherwise it says on the PR why it stays a draft.
   - **A review of #284–#298 as a whole (#306):** resume's recheck hands a claim back as the App (a token set in the
     wrong order had posted it as github-actions, which the ledger ignores); only a restart answers a waiting
     question, and an answer the stage can't read gives no picks; the conflict sweep's turn notices read the
     default branch with the job's token; an escalated stop with work left offers only the changes.
   - **A re-triage never starts a second plan (#308, from the final live trial):** with the issue's own spec, plan
     or split PR open (`open_work.py planning`), triage starts no plan run and says the plan is waiting in #N and
     what ends the wait; a plan run reached anyway says so and stops cleanly instead of failing on the branch. A
     merged spec plans at full tier.
   - **#305, #309, #310:** the tests that relied on the incubator's own files (`tests/test_gates.py`, its skills,
     its production tier) build what they need, so the suite passes in any project (the last import's empty-project
     proof failed on the first; this import's suite was also run in a bare tree first).
2. **`process/factory.md`:** D1 rule 7 (how each wait is said, the claim the stage reads, kept requests), D1 rule
   5's `factory-queued` marker, D7 rule 2 (the issue's own planning PR stops a second plan), § Resolving
   conflicts, the evidence section's chapters. **`skills/sdlc-triage`,
   `sdlc-implement`, `sdlc-revise`, `sdlc-reply`, `sdlc-reproduce`:** the claimed replies and kept requests.
3. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` moves to `b3bdd41`.

**Rationale:** CD's replies are acted on once, as written, wherever CD wrote them, and the factory always says what
it's waiting on.

---

## 2026-12-15: A review of the evening's range, reply ways forward on a stuck resolve, kept requests, a shared JSON-lines reader, and no work done twice (the factory imported from the incubator, ec5287d..a952e64)

**Origin:** A whole-range Codex review of the evening's merges (the incubator's #291) and its follow-ups (#292,
#296), and the first code for CD's rules for replies (#294, #293).

**Changes made:**

1. **`bundles/factory/tree/`** (imported; the proof passed in the incubator; in an empty project, see The proof below):
   - **#291:** a resolve run no longer hides CD's earlier PR replies from the handler; the one-PR conflict sweep
     retries a tried head when CD dispatches it; a resolve history that can't be read stops that PR instead of
     retrying it; a resolve's follow-ups are listed in its comment.
   - **#292:** a resolve that escalated or failed ends with CD's ways forward by reply: the decision on the PR (a
     revision merges first), continue once the cause is gone, or resolving it by hand.
   - **#294:** a revision that stops in its resolution keeps CD's requests for the next revision (a `stopped`
     ledger line listing them); continue on such a PR starts that revision again; its notice never asks CD to say
     them again.
   - **#296:** `json_lines.py`, one reader for gh's JSON lines that splits on newlines only, so a comment holding
     U+2028, U+0085 or U+2029 no longer breaks every reader; a test refuses `splitlines()` on such output;
     `revise_gate.sh` reads the gate tracker itself, and a tracker it can't use is unknown (held) instead of "no
     plan". `gates.py` is unchanged (its bytes are in the production broker's digest); the threads it reads are
     converted to ASCII first.
   - **#293:** a continue's claim records what it starts, and a queued release or resume checks again before
     starting and skips what has already started (no work done twice); a stop record
     (`<!-- factory-stopped: … -->`) on every pushed stop, which carry-on reads, so it never marks ready a head with
     work left.
2. **`process/factory.md`:** § Resolving conflicts, D1 rule 5's stop record, rule 7's act and CD's rules for replies
   (the incubator's copy now carries them). **`skills/sdlc-revise/SKILL.md`:** a stopped resolution keeps the
   requests. **`skills/sdlc-reply/SKILL.md`:** `continue`'s rows.
3. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` moves to `a952e64`.

**The proof:** it passed in the incubator. In the empty project, two tests failed: #293's `tests/test_unfinished.py`
imports fixtures from `tests/test_gates.py`, which is the incubator's own and which the import excludes. The bundle's
code is unaffected; the tests are being made self-contained in the incubator, to come with the next import.

**Rationale:** The factory acts on each of CD's replies once, never asks for one twice, and never repeats work.

---

## 2026-12-15: CD's rules for replies: acted on as posted, never said twice, no work done twice, nothing marked ready that isn't, an older gate first, nothing waits in silence

**Origin:** CD's answers to the Codex findings the night's PRs had declined (2026-12-15).

**Changes made:**

1. **`process/factory.md`** D1 rule 7 gains § CD's rules for replies:
   - a posted reply is acted on as posted: no edit or delete is tracked, a correction is a new reply, and the newer
     of two disagreeing replies wins;
   - CD never says a thing twice unless nothing else can work: a request a run couldn't finish passes to the next
     run, and an answer CD gave on a PR reaches the restarted stage through the handler's claim (replacing the
     answer that asked CD to repeat it on the issue);
   - no work is done twice: a queued start checks again what it would start;
   - nothing is marked ready that isn't: carry-on marks ready only a head with no unfinished work;
   - an older gate waiting for approval is handled first, and the answer says so.
   - nothing waits in silence: whenever the factory waits (CD's answer, an approval, another run, a queue, a
     halt, a hold), the item says what it waits on and what ends the wait.

The incubator builds the code these rules need (the stage reads the handler's claims; a mixed batch on the issue
and a PR goes on; queued release and resume re-check their route; a per-head record of unfinished work; a stopped
revision hands its requests on; a notice on every wait), and the next import brings it.

**Rationale:** CD's replies are king, so the factory acts on each once, as written, and never makes CD repeat one.

---

## 2026-12-15: A revision of a conflicted PR merges first, CD's ways forward, spec and plan PRs resolve too, and a continuation's first cutoff (the factory imported from the incubator, 9542585..ec5287d)

**Origin:** The rest of the knowledge-record and open-work design's Part 4 (the incubator's #284, #285, #286), and
CD's "fix it" for a continuation's first cutoff (#283).

**Changes made:**

1. **`bundles/factory/tree/`** (imported; the proof passed in the incubator and in an empty project):
   - **A revision of a conflicted code PR merges the default branch first** (#284): `factory_branch.sh
     test-merge` tests the merge on the job's git; the revision resolves, then makes CD's change; a revision that
     stops in its resolution behaves like one that made no change, and the notice asks CD to say again what was
     asked. A resolve's `failed` record now sits on its own line, so the sweep reads that head as tried.
   - **CD's ways forward** (#285): on a code PR whose resolve stopped, the reply handler's row offers `continue`
     (dispatch the resolve again, with the claim) and `revise` (a revision that merges first); the reply sweep
     counts that resolve as the claim's run; lifting a halt starts the conflict sweep.
   - **Spec and plan PRs** (#286): `factory-revise-doc.yml` gains resolve mode and a revision that merges first;
     `revise_doc_guard.py` checks a merge (`MERGED`), with the stage's paths before and after it; the gate refuses
     a resolve in the wrong workflow; the conflict sweep covers spec and plan PRs, and the reply handler has their
     rows.
   - **A continuation's first cutoff** (#283): triage's next stage, reproduce's plan, the gate's continuation and
     implement's gate request pass their run and attempt; with no ledger yet, the cutoff is the App's newest
     comment from before that attempt started, and the hold writes it to the ledger, so a reply CD gave while the
     run worked holds the next stage and can't be cut off. The ledger's history cutoff is the earliest any marker
     carries.
2. **`process/factory.md`:** § Resolving conflicts (revisions, the reply rows, spec and plan PRs, git versions),
   D1 rules 5 and 7. **`skills/sdlc-revise/SKILL.md`:** a revision that merges first, and resolve mode for doc PRs.
   **`skills/sdlc-reply/SKILL.md`:** the conflicted rows.
3. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` moves to `ec5287d`.

**Rationale:** A conflict never blocks CD's next instruction, and no reply CD gives while a run works is lost.

---

## 2026-12-15: The conflict sweep, and the reply sweep reaches every item the handler accepts (the factory imported from the incubator, ec90de7..9542585)

**Origin:** The knowledge-record and open-work design's Part 4, second half's first PR (the incubator's #281), and
CD's answers to two questions the reply handler's fixes left open (2026-12-15: yes to sweeping improve reports and
release PRs; a PR answer to a waiting question is asked for on the issue), the incubator's #282.

**Changes made:**

1. **`bundles/factory/tree/`** (imported; the proof passed in the incubator and in an empty project):
   - **The conflict sweep** (`factory-conflicts.yml`, on a push to the default branch, daily, or dispatched for
     one PR; `open_work.py conflicts`): every open factory code PR is tested with `merge-tree`; a conflicted one
     whose head hasn't been tried is resolved, two a sweep at most, unless `revise_gate.sh resolve --check` holds
     it. `resolve_notice.py` says what was held, started or tried; a clean resolve leaves a `clean` marker.
     Its first run on the incubator's `main` found nothing to resolve.
   - **The reply sweep** (`reply_sweep.py`) also visits the App's improve reports and release PRs (about 18 more
     calls an hour at today's counts), and a release on a release PR posts on the PR.
   - **A PR answer to a waiting question** (`reply_act.py`, `reply_state.py`): a `continue` whose replies include
     one on a PR doesn't restart the stage, which reads only the issue's thread; the answer asks CD to reply on the
     issue, and the ledger lists the batch as `redirected`. A batch on both threads waits whole, on the issue.
2. **`process/factory.md`:** § Resolving conflicts (the sweep, one try per head), D1 rule 5's ledger, rule 7's
   sweep and the `factory:needs-input` row. **`skills/sdlc-reply/SKILL.md`:** a PR answer is `continue`, and the
   writer asks for it on the issue.
3. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` moves to `9542585`.

**Rationale:** A factory PR that falls behind is found and resolved without CD asking, and no answer CD gives is
consumed where the stage can't read it.

---

## 2026-12-15: Every dispatch names the agent's knowledge [contract-change]

**Origin:** `factory-knowledge-record-and-open-work_design.md`, Part 1 (CD, 2026-12-13: fix the dispatch side; Q1,
"relevant"). Agents mostly don't read their knowledge: in 900 runs whose prompt named none of their mapped files, 5%
opened one, against 27 of 33 whose prompt named one. Only `sdlc-review-code` and `sdlc-plan` named an agent's own
files in its dispatch. The factory's record (Part 2, above) gives the baseline: in the incubator's first runs with
it, code stages' agents opened none of their mapped files and no dispatch named one.

**Changes made:**

1. **`process/knowledge-routing.md`** § The dispatch-time contract becomes the mirror source `knowledge-dispatch`:
   every worker, reviewer and fixer dispatch names the agent's mapped files, each with what it covers, and the agent
   reads what bears on its task; an agent with no entry gets none, and a fix or re-review carries the same list. Its
   table lists the copies; § Limitations says the dispatch names every file and the agent picks. The Standard Phrases
   table gains a row for the block.
2. **`process/review-fix-loop.md`:** item 2 of the code-review mechanics block and item 1 of the plan-review block
   say each reviewer's and fixer's (or writer's) dispatch carries its knowledge, as the knowledge-dispatch block
   says. Re-copied into all eight mirrors (`sdlc-execute`, `sdlc-lite-execute`, `sdlc-review-code`,
   `sdlc-create-reference-doc`, `sdlc-implement`, `sdlc-revise`, `sdlc-plan`, `sdlc-lite-plan`).
3. **`sdlc-execute`, `sdlc-lite-execute`:** the EXECUTE dispatch list gains item 7, its knowledge, and carries the
   block; the cross-domain paragraph stays. **`sdlc-review-code`:** its knowledge-routing sentence becomes the
   block. **`sdlc-implement`, `sdlc-revise`, `sdlc-reproduce`** (the `factory` bundle, from the incubator): the block
   in their dispatch steps, and the factory-sandbox block names `.factory/knowledge.json`.
4. **`templates/pr_description_template.md`:** a factory PR's knowledge dropdown, among the factory's additions.
5. **`process/factory.md`** (from the incubator): the factory-sandbox block's line on `.factory/knowledge.json`.
6. **`agents/sdlc-reviewer.md`, `.claude/skills/zsdlc-audit/references/compliance-methodology.md`:** the mirror
   sources they check include `knowledge-routing.md`'s and `factory.md`'s.
7. **`bundles/factory/tree/`** (imported from the incubator, `53f9c52..ec90de7`, its PR #256; the proof passed in the
   incubator and in an empty project; `import.json`'s `last_import` moves to `ec90de7`): `knowledge_record.py`'s
   `dispatch.json` (each agent's mapped files with what each covers and `spec_relevant`, with `spec_filter`),
   `agent_job.sh knowledge-map` (`.factory/knowledge.json` in every stage's workspace, read from the agent's own
   checkout), and the general stages' prompts, which carry the dispatch wording and point at it.

**Why `[contract-change]`:** the block's opening sentence is the phrasing contract's dispatch-time phrase, word for
word, but the block is the first mirror that carries a contract phrase. An adapter that replaces
`process/knowledge-routing.md` with its own (Neuroloom's does) must carry the block's source, in its own terms, in
that replacement, and replace each skill copy with it whole, or its installs report mirror drift. The paired change is
the Neuroloom plugin's `docs/knowledge-routing.md` § The dispatch-time contract and `references/pattern-mapping-rules.md`
(on a branch of the plugin, released with the z-sdlc version that carries this).

**Baseline before it** (the record's first 8 runs in the incubator): agents opened 3 of 356 mapped files across 25
subagent runs, all in the one plan run, whose dispatch already named an agent's files.

**Rationale:** Naming the files is what makes an agent read them, and the dropdown shows CD whether it did.

---

## 2026-12-15: The factory resolves conflicts in its own code PRs, started by hand (the factory imported from the incubator, b4935ba..53f9c52)

**Origin:** The knowledge-record and open-work design's Part 4 (CD's answer: the factory resolves its own
conflicts), first half, built in the incubator's PR #270 after a spike that measured the job-side merge, the
guard's `merge-tree` against the agent's merge, git versions and merge methods. CD approved merging it and proving
it live (2026-12-15).

**Changes made:**

1. **`bundles/factory/tree/`** (imported; the proof passed in the incubator and in an empty project):
   - `factory_branch.sh switch --merge`: the job merges the default branch's head into the PR before the agent
     (`--no-ff --no-commit`, diff3 style, as the factory), lays the configuration over, lists the conflicted
     paths, and aborts a merge that would carry the PR's edit into a protected path.
   - `implement_guard.py` (`MERGED`): one merge, oldest, whose parents are the PR's head then the merged commit;
     nothing changed from git's own merge (`merge-tree --write-tree`) outside the conflicted files; no conflict
     marker left; protected paths equal the default branch's; exactly one note per conflicted file; the scans
     cover only the resolution and the fixes after it.
   - `revise_gate.sh resolve [--check]`: holds a PR with a production gate to pass, a halted issue, another revise
     run, or a head where carry-on would start; one notice per head and reason.
   - `factory-revise.yml`'s `resolve` input (title `claim-resolve`, the revision's concurrency group, so a revision
     asked for mid-resolve queues and starts from the resolved head); it stops before the agent on a clean merge,
     a workflow change the merge would bring in (the App can't push workflow files), or a dependency file in
     conflict (the install would read its conflict markers).
   - `resolve_notice.py`: the resolve's comment, `<!-- factory-resolve: {"v":1,"head","merged","status"} -->`,
     with what each resolution kept and the remerge diff. It counts toward no revision limit.
   - `revise.schema.json`: `resolve`, empty for a revision.
2. **`process/factory.md`:** D7 rule 7 (the factory keeps its own PRs mergeable), its Forbids and cost, D1 rule
   5's marker, and § Resolving conflicts. **`skills/sdlc-revise/SKILL.md`:** § Resolve mode.
3. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` moves to `53f9c52`.

**Proven live** on a scratch PR in the incubator: a revision on the new schema; a resolve whose conflict needed a
decision escalated and pushed nothing; a resolve with a clear answer merged the default branch, kept both sides,
passed the guard and pushed the merge, and the PR became mergeable.

**Not built yet:** the conflict sweep, a revision that resolves first, spec and plan PRs, and the reply handler's
row.

**Rationale:** A factory PR that falls behind its default branch shouldn't wait on CD to merge the default branch
into it; the guard keeps the resolution to the conflicted files.

---

## 2026-12-15: A retried `continue` never starts something else (the factory imported from the incubator, 590719b..b4935ba)

**Origin:** Three findings of a second Codex pass over z-sdlc's unpushed commits that nothing earlier covered,
fixed in the incubator's PR #275.

**Changes made:**

1. **`bundles/factory/tree/`** (imported; the proof passed in the incubator and in an empty project):
   - `reply_act.py`, `reply_state.py`: what `continue` starts (triage again, the label's stage, a restart of the
     asking stage, or a lift) is read at intake and again before act; when it changed (another stop, a halt set
     again, a newer stage marker), act answers with what changed and starts nothing, as carry-on and revise
     already did.
   - `factory-reply.yml`: the sweep's default branch falls back to the branch the workflow runs on, since a
     scheduled event can leave the repository's default branch empty.
2. **`process/factory.md`:** D1 rule 7's act job. **`skills/sdlc-reply/SKILL.md`:** a reply older than the
   waiting question never continues from it.
3. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` moves to `b4935ba`.

**Open for CD:** a continuation whose first read has no ledger yet takes the newest factory comment as its cutoff;
capping it at the dispatching run's start needs `actions: read` on the start jobs and the cutoff written with the
hold. Build it in its own change, or leave it, since the handler's acknowledgement usually writes the ledger first.

**Rationale:** A reply is acted on as CD meant it when it was read, never as whatever the item became since.

---

## 2026-12-15: A Codex review of z-sdlc's unpushed bundle code, and its fixes (the factory imported from the incubator, acd47fa..590719b)

**Origin:** A Codex pass over z-sdlc's unpushed commits raised 17 findings in the factory bundle's code, which the
incubator's PRs #273 and #274 verified against the code and fixed there first.

**Changes made:**

1. **`bundles/factory/tree/`** (imported; the proof passed in the incubator and in an empty project):
   - **The ledger:** a revision's receipt carries `"done":true` and the sweep never releases it, so a finished
     revision's requests can't be pending again; a claim over replies on more than one thread goes on the issue,
     where a closed PR can't take it away.
   - **The sweep:** two releases on one item no longer crash it, and it reads every dispatched run of the last
     25 hours, not the newest 100.
   - **Halts:** a reply's start (`factory-release.yml`, `revise_gate.sh`) holds under a halt set after the claim
     instead of lifting it, as the gate already did; a hold opens the halt if the listener hasn't yet.
   - **Identity:** a held or owed marker is posted as the App, or the start fails visibly.
   - **Reads:** a release PR's pin branch (`G2` in upper case) is a factory PR; a PR row acts only on
     `factory/<n>-<kind>`; a review's first read keeps its own inline comments; a question beside an improve
     report's decisions reaches the handler; the classifier gets the issue's body as evidence.
   - **Recovery:** a refused re-run of a held step, and a lift that fails partway, are said on the issue.
   - **The knowledge record:** a read inside a shell compound command (`if`, `while`, `for`, `case`) counts as
     skippable.
2. **`process/factory.md`:** the ledger's receipt and the halt row. **`skills/sdlc-reply/SKILL.md`:** the
   context's `body`.
3. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` moves to `590719b`.

**Declined:** re-checking a claimed author's write access between the claim and its run (the permission is checked
when the reply is claimed). **Open for CD:** whether the hourly sweep also reads improve reports and release PRs,
and whether a free-form answer on a PR is passed into the stage it restarts or CD is asked to answer on the issue.

**Rationale:** The reply handler has to act on each reply exactly once; these were the paths where it could act
twice, never, or against a newer stop.

---

## 2026-12-15: A Codex review of the whole overnight range, and its fixes (the factory imported from the incubator, 81f21eb..acd47fa)

**Origin:** One Codex review over everything the incubator merged overnight (its PRs #247 to #258), since several
commits had never been reviewed together. Its fixes are the incubator's PRs #271 and #272.

**Changes made:**

1. **`bundles/factory/tree/`** (imported; the proof passed in the incubator and in an empty project):
   - `reply_act.py`, `factory-reply.yml`: the classifier's PR diff leaves out the lines of files that may hold
     credentials (env files, the stack's env file, keys), and a diff with a token-shaped line isn't shown at all;
     carry-on at review-capped and gate targets the issue's own `factory/<n>-impl` PR; a factory PR is one the App
     opened; the sweep reads the clock once; the contents-write token is made only for marking a draft ready.
   - `knowledge_record.py`: a read in an `&&` chain counts only when the call succeeded and nothing could have
     skipped it, so the record never overcounts.
   - A stray `result.json` the step tests had written at the incubator's root is gone; those tests run in a
     scratch directory.
2. **`process/factory.md`:** § The knowledge record's counting rule. **`skills/sdlc-reply/SKILL.md`:** what the
   diff leaves out.
3. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` moves to `acd47fa`.
4. **`.claude/skills/zsdlc-import-factory/`** (z-sdlc's own, from a Codex pass over z-sdlc's unpushed commits): a
   skill or process doc the incubator had at the last import and no longer has is flagged to fix first. Before, the
   import read it as a skill the incubator had never had, and `--to-incubator` recreated it.

**Declined, with reasons in the incubator PRs:** carry-on telling a moved head's unfinished record apart (no
per-head stop record exists, and marking ready merges nothing); re-classifying an edited reply (CD, 2026-12-13: no
edit-history checks); a gate retry while an obsolete approval waits, and conversational codes read as picks (Part 1
and Part 2 follow-ups); project-specific credential patterns in the public bundle.

**Rationale:** The overnight work was reviewed piece by piece; this reviews it whole.

---

## 2026-12-15: A question for CD carries lettered options; a code PR lists the open PRs it overlaps

**Origin:** The v4 design's Part 2 (CD, 2026-12-07: "make the format malleable with JSON", "options plus your own
words"; 2026-12-13: codes like `1a`) and the knowledge-record design's Part 3 (the factory sees open PRs).

**Changes made:**

1. **The factory's side** (imported from the incubator, `c746097..81f21eb`, its PRs #247 to #257; `import.json`'s `last_import` moves to `81f21eb`, and the proof passed in the incubator and in an empty project): triage, plan and implement return each
   question as what was found, the question, why it matters and options (label, consequence, recommended); the
   stop comment shows each option's code (`1a`) and carries the same data in a `factory-questions` marker; a reply
   of codes alone restarts the stage without the classifier. A code PR lists the other open PRs that change its
   files and whether each would merge; triage and the code and plan stages read a snapshot of open work; a stage
   doesn't start a second effort on an issue another open PR already closes.
2a. **`process/factory.md`:** D7 (new): what the factory knows of other open work, and the rules for it; § Overlaps
    open PRs (a code PR lists the other open PRs changing its files, each merge-tested against it; the list never
    blocks a post). **`skills/sdlc-implement/SKILL.md`, `skills/sdlc-revise/SKILL.md`:** they read the open-work
    snapshot; implement stops with a question when another open PR already changes the same behavior. **`skills/sdlc-triage/SKILL.md`:** an open PR that already does the work, or changes the same
    behavior, is a collision; the issue context's open-work snapshot; no live `@mentions` in what it writes.
2. **`skills/sdlc-plan/SKILL.md`:** the discovery check-in is one question, its list in what was found, with options
   to go ahead or change it. **`skills/sdlc-triage/SKILL.md`, `skills/sdlc-implement/SKILL.md`** (ported from the
   incubator's copies): a question is what was found, the question, why, and options with a consequence each, the
   recommended one marked; CD's picks arrive in the context as `answers`. **`process/factory.md`:** the
   `factory-questions` marker, and D1 rule 7's option shortcut (a reply that only picks one option per question
   continues the stage with no classifier). **`skills/sdlc-reply/SKILL.md`:** the context's `questions` and
   `answers`, and a pick with words is an answer to the waiting question.
3. **`process/headless-mode.md`:** a caller's schema may give a question options; map onto it.
4. **`process/writing-for-cd.md`:** a question's row: what was found, the decision, why, and each option's
   consequence, the recommended one first.
5. **`templates/pr_description_template.md`:** in a factory PR, Overlaps open PRs follows Where to look.

**Rationale:** CD answers with a code from a phone, and sees before merging which other open work a PR collides
with.

---

## 2026-12-15: A code PR, and an execution's Completion Report, open with a plain-words walkthrough

**Origin:** The v4 design's Part 3a. CD decided the walkthrough comes from the implement stage's JSON result
(2026-12-07), that it's for every code PR, interactive sessions' included, so the shared template's code variant
changes with the factory's PR body (2026-12-13), and that revisions never rewrite PR bodies (2026-12-13). Part 3b,
the video's chapters, waits for its spike.

**Changes made:**

0. **The factory's side** (imported from the incubator, `c746097..81f21eb`, its PRs #247 to #257; `import.json`'s `last_import` moves to `81f21eb`, and the proof passed in the incubator and in an empty project): `implement.schema.json`'s `brief`
   (summary, cards, Under the hood, Where it fits, verification items with a state), the PR body that renders it with
   its JSON copy (`factory-brief`), and a code revision's verification copy (`factory-verification`).
0a. **`process/factory.md`, `skills/sdlc-implement/SKILL.md`, `skills/sdlc-revise/SKILL.md`** (ported from the
    incubator's copies): D1 rule 5's `factory-brief` and `factory-verification` copies, § Where to look's
    walkthrough, § After migrating's "merge while no implement or execute run is working" (a run whose agent started
    on the old `brief` shape is refused at publish), the implement skill's brief row and the revise skill's
    verification row (a check that still fails is `failed`, only on an escalated revision).
1. **`templates/pr_description_template.md`:** the code variant opens with a one-paragraph summary, gives What
   changes for users as cards (title, major or minor, what and why), adds Under the hood (cards for what no user
   sees), counts How it was verified by state and lists the gaps first (failed, needs a look, not tested, then
   verified),
   and ends How it works with Where it fits. A code PR's budget is about 650 words (was 500); its example shows
   the new sections.
2. **`process/writing-for-cd.md`:** the code PR and Completion Report budget is about 650 words, and the
   Completion Report block takes the same summary, cards, Under the hood, grouped verification and Where it fits.
   Its copies in `skills/sdlc-execute/SKILL.md` and `skills/sdlc-lite-execute/SKILL.md` step 5 match it.
3. **`CLAUDE-SDLC.md`:** § Writing for CD's budget line says 650 for a completion report.

**Rationale:** A code PR said what each section held but not, in one place, what the whole change is or how far
its evidence goes. The summary and cards let CD read the change before its details, and listing what wasn't
verified first shows the gaps before the claims.

---

## 2026-12-15: Every run shows which knowledge files its agents opened

**Origin:** The knowledge-record design's Part 2 (CD, 2026-12-13: "the way i'd like to verify is by having the
PR/issue/comment include what knowledge files were read (in a drop down)"). Built first, so the incubator collects a
baseline before Part 1 changes how dispatches name knowledge.

**What its spike found:** the agent step's execution file types every dispatch exactly (each subagent record carries
its dispatch's tool-use ID and type), so the record reads it first and the session files only when the step left
none. A real plan run's record: 3 of 81 mapped files opened by 6 agents in 19 runs, with no dispatch naming a file.

**Changes made:**

1. **`bundles/factory/tree/`** (imported from the incubator, `c746097..81f21eb`, its PRs #247 to #257; `import.json`'s `last_import` moves to `81f21eb`, and the proof passed in the incubator and in an empty project): `knowledge_record.py`
   (snapshot in `freeze`, record after every agent step, the dropdown); the dropdown after the Agent record in
   every run's comment and in the PR body the run wrote; `run_metrics.py`'s `knowledge` counts; a smoke job,
   `knowledge-record`, that proves the runner's session layout.
2. **`process/factory.md`:** § The knowledge record (new).

**Rationale:** Whether an agent read its knowledge is shown, from the runtime's own record, never assumed.

---

## 2026-12-15: A reply can say to carry on, a decision clears factory:escalated, and the classifier sees what each action does

**Origin:** The v4 design's Part 1, slice E3 (R5, R6), and two Codex reviews: of the skill change below (a go-ahead
from before a pause could lift it beside a newer question; "triage this now" on a held follow-up started
implementation) and of this change itself.

**Changes made:**

1. **`bundles/factory/tree/`** (imported from the incubator, `c746097..81f21eb`, its PRs #247 to #257; `import.json`'s `last_import` moves to `81f21eb`, and the proof passed in the incubator and in an empty project):
   - `reply_act.py`: **carry-on** (R6), from live state: a held segment of execution is re-run; an unfinished
     execution at the PR's head is continued (`continue_pr`); a draft at `factory:review-capped` (the only state
     that says the work finished) is marked ready, before the claim, and any other draft stays parked with an
     answer; a ready one is CD's to merge; at `factory:gate`, a fresh gate request at the head the reply was read
     against (`factory-gate.yml`'s new `claim` input: a halt set since holds it rather than being lifted); a spec
     or plan PR's answer says what merging starts. It refuses when the case, PR or head moved since the reply was
     classified, and a revision is of the PR the reply was read about. A carry-on that dispatches claims first
     and names what it dispatches (`dispatches`), and releases the claim if the dispatch fails.
   - A claimed decision takes `factory:escalated` off the item's PRs, after the claim (R5).
   - The classifier's context gains `effects` (what each allowed action does here, a held step's re-run included),
     `after_halt` on each reply (against the current halt's own marker: stop replacing pause is a new halt), and a
     PR's diff. A pass the issue's key started is about the newest reply's PR.
   - `reply_sweep.py`: a carry-on claim is checked by its workflow's run for its item after the claim, read only in
     the release window; a gate run a rejection failed is never asked for again.
2. **`skills/sdlc-reply/SKILL.md`:** choose by `effects`; only a reply after the halt lifts it.
3. **`process/factory.md`:** § The reply handler's actions (carry-on, escalated, effects).

**Rationale:** "Stop reviewing and carry on" finishes what's left, whatever that is, and nothing the factory does
is a different thing from what CD's reply was read as.

---

## 2026-12-15: A reply can say to go on: a waiting issue, a held follow-up, a stalled start and a halt

**Origin:** The v4 design's Part 1, slice E's second step (§ Actions by item and state: continue).

**Changes made:**

1. **`bundles/factory/tree/`** (imported from the incubator, `1f6d048..c746097`, its PRs #241, #242, #244 and #246; `import.json`'s `last_import` moves to `c746097`, and the proof passed in the incubator and in an empty project):
   - `factory-release.yml` takes a dispatch with the claim (in its title) and the requester, whom it checks again:
     it releases a held follow-up as `factory:go` does, starts a start label's stage again, and, for a reply only,
     triages a waiting issue (or one whose triage never ran) again. `factory:go` is unchanged.
   - `reply_act.py`: **continue** on those rows dispatches it; under a halt, from a reply newer than the halt, the
     handler takes the label off and lifts it itself (`halt.py undo`: the listener ignores the App's label changes),
     with a claim whose action is `lift`, so the sweep never waits for a run it doesn't start.
   - `reply_sweep.py`: a continue's claim is cited by resume's or the release's run.
2. **`process/factory.md`:** § The reply handler's actions.

3. **`skills/sdlc-reply/SKILL.md`:** step 3's `continue` row says what it does in each row, and "go on", "carry
   on" or "triage this now" is `continue` wherever it's allowed. The incubator's first try showed why: offered
   `continue` on a waiting issue, the classifier answered that "a reply can't start triage", reading `continue` as
   only a waiting question's restart.

**Rationale:** "Carry on" from CD now moves a waiting or stalled issue without a label.

---

## 2026-12-15: A step the factory continues itself waits for CD's replies

**Origin:** The v4 design's Part 1, the first of slice E's steps (R8: "a deferred reply goes before the next
stage"). A reply acknowledged during triage waited through the plan or implement run triage started. CD's default
(2026-12-15): after an answer or a question back, the held step runs, with CD's reply in its thread; a revision or
a continue CD asked for replaces it.

**Changes made:**

1. **`bundles/factory/tree/`** (imported from the incubator, `1f6d048..c746097`, its PRs #241, #242, #244 and #246; `import.json`'s `last_import` moves to `c746097`, and the proof passed in the incubator and in an empty project):
   - The factory's four continuations pass `continuation=true` (triage's next stage, reproduce's plan, a gate's
     continuation of execution); the gate's own request is the one with no requester.
   - Plan's and implement's start job, and the gate's prepare job, hold such a run while CD's replies wait
     (`reply_state.py waiting`, which reads no runs), after the halt check, with a `factory-owed` marker
     (`reply_act.py owe`). CD's own starts never pass the flag.
   - `reply_state.py`: the item's unsettled held steps (`owed`); a claim's `owed` (`rerun`, `dropped`) settles
     them. `reply_act.py`: an answer, a question back or a refusal re-runs them, unless a newer run of the same
     workflow for the item started (CD's own start); revise, continue and carry-on drop them and say so; a bare
     "stop" settles nothing.
2. **`process/factory.md`:** D1 rule 5's held-step marker and rule 7.

**Rationale:** CD's reply is read before the factory's next step, never after it.

---

## 2026-12-15: Every reply handler pass releases its own item's stranded claims

**Origin:** CD's choice (2026-12-15), once GitHub was seen starting this organization's schedules 4 to 12 hours late:
"b", each handler pass also runs the sweep's release check for its own item, so a stranded reply is caught the next
time anything happens on it.

**Changes made:**

1. **`bundles/factory/tree/`** (imported from the incubator, `1f6d048..c746097`, its PRs #241, #242, #244 and #246; `import.json`'s `last_import` moves to `c746097`, and the proof passed in the incubator and in an empty project):
   - `reply_sweep.py releases <read.json>`: the item's claims to release (the sweep's own rule: started nothing
     after 15 minutes, or its run failed, once, within a day).
   - `factory-reply.yml` intake runs it on every pass; `reply_act.py` gives it mode `release`, before any other:
     act checks each claim again, posts the releases, and dispatches the handler for the item once more.
2. **`process/factory.md`:** D1 rule 7.

**Rationale:** The sweep stays the backstop for an item nothing happens on; anything that does happen on an item
now frees its stranded replies at once.

---

## 2026-12-15: factory:revise with nothing left says so, and the sweep can be run by hand

**Origin:** A review of the reply handler after its trials. CD's `factory:revise` after the handler only answered
a comment revised nothing and said nothing; and this organization's schedules start hours late (the weekly improve
run, 4 to 12 hours), so the hourly sweep hadn't run once two hours after it merged. Its first run, by hand, read
every open factory issue in 40 seconds and found nothing due.

**Changes made:**

1. **`bundles/factory/tree/`** (imported from the incubator, `c07ffc9..1f6d048`, its PR #240; `import.json`'s
   `last_import` moves there):
   - `reply_state.py requests`: CD's `factory:revise` or "Request changes" review takes every reply on the PR that
     no revision answered and no revise claim took; one the handler only answered, refused or asked about counts.
     An open PR whose issue CD closed is still read.
   - `revise_gate.sh` reads the requests before it lifts a halt. None left: nothing starts, the halt stays, and the
     PR says so in one line.
   - `factory-reply.yml`: a dispatch with item `all` and source `sweep` runs the sweep now.
2. **`skills/sdlc-reply/SKILL.md`:** a `revise` answer answers the reply's question and says only that a revision
   starts: the revision decides the change from CD's reply and never reads the answer.
3. **`process/factory.md`:** D1 rule 7 (running the sweep by hand); § Labels' `factory:revise`.

**Rationale:** CD's label is an explicit request: it must either revise or say why it didn't.

---

## 2026-12-15: The reply handler reads CD's replies on the factory's PRs, and a reply can ask for a revision

**Origin:** The v4 design's Part 1, the second half of its fourth build slice. With revisions reading CD's requests
by ID (the entry below), a PR's conversation no longer needs to be revise's alone.

**What the trial showed** (the incubator, on a scratch code PR): a comment posted while a revision worked stayed
pending and a later pass claimed it; a PR comment's three pending replies went into one claim, which answered the
question and started a revision titled with its claim; `factory:revise` right after ended quietly at its gate; and
a comment review reached the handler and got an answer. The first PR comment failed twice, both fixed before the
import: claude-code-action sets up the PR's branch on a PR's event and the classifier's job has no remote, so a PR
comment is classified in a run the handler dispatches (`handoff`); and the App's tokens and the notice job lacked
pull-requests permission. One limit stays: the classifier reads the default branch, not the PR's code.

**Changes made:**

1. **`bundles/factory/tree/`** (imported from the incubator, `2d866f4..c07ffc9`, its PRs #235, #238 and #239; the
   proof passed in the incubator and in an empty project):
   - `factory-reply.yml` takes comments on open PRs too: a factory PR's comment is its issue's item (`pr-<n>`),
     and every thread is read.
   - `factory-revise-trigger.yml` sends any review that isn't "Request changes" (a comment, an approval, an inline
     comment), on any factory PR, a split PR's included, to the handler (`source=review`).
   - `reply_act.py`: **revise** on a factory code, spec or plan PR, or the issue's at `factory:review-capped` or
     `factory:gate`, dispatches that PR's revise workflow with the claim, whose replies are the requests. The
     answer goes on the thread CD wrote on last.
   - The revise workflows' titles always carry the claim (`claim-none` without one), so the sweep finds the
     revision a claim started and a halt still matches the run.
   - `reply_sweep.py` also reads the issues of open factory PRs (an issue whose plan PR is open has no state
     label), and releases a revise claim whose run failed, once.
   - A comment on a PR is handed to a dispatched handler run (`handoff`, `source=comment`), and the App tokens of
     act, notice and the sweep take pull-requests write.
   - `.claude/skills/zsdlc-import-factory/import.json`: `last_import` moves to `c07ffc9`.
2. **`process/factory.md`:** D1 rule 7 (PRs, reviews, one consumer per request); § The reply handler's actions
   (revise built).

**Rationale:** CD reviews on the PR. A question there now gets an answer, and a request there gets a revision,
without a label.

---

## 2026-12-15: A revision reads CD's requests by reply ID, so a comment posted while it works is never lost

**Origin:** The v4 design's Part 1, R4, the first half of its fourth build slice. A revision read CD's review "since
the last revision", by time: a comment posted while a revision ran was older than that revision's comment, so the
next revision never read it.

**Changes made:**

1. **`bundles/factory/tree/`** (imported with the entry above):
   - `reply_state.py requests`: what a revision answers. The reply handler's claim's replies when CD's reply asked
     for it; else CD's replies on the PR (its comments, reviews and inline comments) that no claim or revision
     consumed, since its last revision from before the ledger. `ledger-line` builds the revision comment's marker.
   - `revise_gate.sh` reads them in the hosted gate job and passes their IDs and the cutoff on. None left (CD's
     `factory:revise` after the handler already revised for the same comment) ends the run there, quietly.
   - `agent_job.sh revise-context` reads exactly the gate's IDs, with their bodies, through the same reader.
   - The revision comment's second line, after `factory-revise: N`, is the ledger's marker for the requests it
     answered (`implement_guard.revise_comment`, the doc guard, and the answer with no commit), so they're consumed.
   - `factory-revise.yml` and `factory-revise-doc.yml` take a `claim` input for the handler.
2. **`skills/sdlc-revise/SKILL.md`:** the context's `requests` are by ID, and a comment posted during the revision
   isn't among them.
3. **`process/factory.md`:** D1 rule 5's revision count and reply ledger; § Labels' `factory:revise`.

**Rationale:** Reading by ID makes a reply's handling a fact recorded on GitHub, not a time window, so nothing CD
writes falls between two revisions.

---

## 2026-12-15: The reply handler's first real replies: two fixes, and its answers speak CD's terms

**Origin:** The incubator's trial of the reply handler (its PRs #226 to #228, merged), on scratch issues: a question
on a waiting issue, a bare "stop", a question posted as a comment, and a waiting question answered, with a second
reply posted while the restarted stage ran.

**What happened:**
- The first reply failed at intake twice, each time noticed once as designed: the sweep's cached reader had taken
  `is_cd` from the reader it extends, and `reply_act.py`'s `main` shadowed its own `intake`. Both were invisible to
  tests that read through fakes and called functions instead of the command (the incubator's #230 and #231 add
  tests for each).
- Then every path worked: the classifier answered on the replies runner about a minute after the comment, from a
  comment event as well as a dispatch; "stop" got the labels' answer with no agent; **continue** restarted triage
  through resume with CD's choice; the reply posted mid-run was acknowledged once and answered when the held run's
  drain handed it over.
- One answer named a field of its context file (`state.stage`) to CD.

**Changes made:**

1. **`skills/sdlc-reply/SKILL.md`:** step 5 and a red flag: say things in CD's terms, never the context file's
   field names or what the agent can or can't see of the thread.
2. **`bundles/factory/tree/`:** the two fixes, in the import with the handler (above).
3. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` moves to `2d866f4`.

**Rationale:** CD reads the answer, never the context; a field name is noise in it.

---

## 2026-12-14: Every reply CD posts on a factory issue is acted on, by one handler [contract-change]

**Origin:** The v4 design's Part 1 (CD, 2026-12-07: "if the factory applies the tag, it should NOT ignore further
replies ... My replies are KING"), its first three build slices. Until now only a reply on a `factory:needs-input`
issue did anything (resume restarted the stage); a question anywhere else, or a reply while a run worked, was
dropped.

**Changes made:**

1. **`bundles/factory/tree/`** (imported from the incubator, `6e1ea4f..2d866f4`, its PRs #226 to #233; the
   proof passed in the incubator and in an empty project):
   - `reply_state.py`: the item, CD's pending replies (the ledger in the App's `factory-replies` markers, history
     before the first one, revise's own requests, the improve harvest's grammar), the state, and the action
     table's first matching row.
   - `reply_act.py`: the writer. It re-reads the item and dispatches the handler once more when it moved, refuses
     an action the state no longer allows, posts the answer with the claim, dispatches resume for **continue**
     on `factory:needs-input`, releases a claim whose dispatch failed, acknowledges once while a run works, and
     posts a once-only notice when a reply couldn't be read.
   - `templates/factory-reply.yml`: intake (hosted, read-only), classify (an agent with Read, Grep and Glob only,
     on the general tier's replies runner), act (the writer) and notice. A PR's conversation stays revise's
     until revise reads by ID.
   - `templates/factory-resume.yml`: dispatch-only, with the claim (in its title) and the reply's author, whom it
     checks again. One consumer per reply.
   - **The drain:** triage, plan, implement, revise, revise-doc, gate and release end with a `drain` job that
     dispatches the handler for its item once the run ends, however it ended, so a reply acknowledged during the
     run is acted on then.
   - `reply_sweep.py` and the handler's hourly `sweep` job: replies waiting with no run coming get the handler; a
     claim that started nothing, or whose run failed, is released once (within a day, whose runs it can see); a
     classifier queued over 15 minutes gets one notice that the replies runner isn't taking work.
   - `reply.schema.json`, `stages.json` (the classifier's metrics), `run_metrics.py` (its `action` outcome).
2. **`skills/sdlc-reply/SKILL.md` (new), `skeleton/manifest.json`:** the classifier's skill, a factory bundle
   skill. It picks one action from those the row allows and writes the answer for CD; only CD's replies are
   instructions, and a reply that asks to stop is answered with the halt labels.
3. **`process/factory.md`:**
   - D1 rule 7, the reply handler, its drain and its sweep; rule 5's reply ledger; Costs (a reply during a run
     waits for it; every comment, and every stage's drain, starts a short hosted job; adding a stage adds its
     drain);
   - § The reply handler's actions (new): what a reply can move, by state, as built so far;
   - § Labels' `factory:needs-input`; § After migrating: a new workflow on a self-hosted tier is listed in its
     runner group by `bootstrap.py --apply` after the merge;
   - the stages' skills table names `sdlc-reply`.
4. **`skeleton/contract_changes.yaml`:** 0034, that bootstrap step.
5. **`.claude/skills/zsdlc-import-factory/` (z-sdlc's own tooling):** `--to-incubator` copies a bundle skill the
   incubator has no copy of yet, as it does a newer one; it used to note it and copy nothing, so a new skill could
   only reach the incubator by hand. `tests/test_import_factory.py` covers it.

**Rationale:** CD's replies are the factory's input as much as its labels are. One handler, reading by reply ID,
means a reply is acted on once, a question gets an answer wherever it's asked, and nothing older than the handler
moves the first time it runs.

---

## 2026-12-14: Triage's agent runs on the general tier (the factory imported from the incubator, c8a8971..6e1ea4f)

**Origin:** The v4 design's Part 4, its second step: the general tier was built, set up on the runner host and
proven by smoke, with no stage on it yet. CD's decision (2026-12-13): triage's agent and the reply classifier leave
the strict tier, so neither waits behind an implement or revise run of up to four hours. The incubator made the move
in its PR #223, merged by CD.

**Changes made:**

1. **`bundles/factory/tree/templates/factory-triage.yml`** (imported from the incubator): the `triage` job runs on
   `[self-hosted, %{runners.general}]` instead of `runners.strict`. Its tool policy, container, token and steps are
   unchanged. It's a light job: no Bash, no environment or services, a 25-minute agent step in a 40-minute job.
2. **`process/factory.md`:**
   - Enablement step 8, the general tier: `runners.general`'s runners take triage's agent and the other light jobs.
   - § After migrating, the general tier: triage now needs it as well as smoke, so a project whose organization
     hasn't set it up has triage queue until GitHub cancels it. The step is the same: set up the tier before the
     migration's PR merges (contract change 0032).
3. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` moves to `6e1ea4f`. The proof passed in the
   incubator and in an empty project. The incubator's README changed only in its own rows; the seed's generic
   README has none to match.

**What the first runs showed** (two triages at once on the runner host's general tier, on scratch issues):
- each ran on its own `runners.general` runner, in about 75 seconds;
- the comments cite WebSearch and Context7 results (the job log hides the agent's tool calls; smoke's `general` job
  is what proves a Context7 call succeeds on the tier);
- the slice's process memory rose from about 210M idle to about 610M, so about 200M a triage job. The slice reached
  its 4G high mark, but with page cache, which it gave back with no measurable memory pressure, and no job hit 5G;
- the 300% CPU cap throttled 4.3 seconds in all, in the jobs' first 15 seconds.

So the tier's defaults (4G, 5G, 300%) stay. These were short runs (11 turns), and a triage may take 25 minutes and 40
turns, but about 200M a job leaves the 4G mark several times the room three jobs at once would use.

**Rationale:** Triage is the first stage CD waits on, and it was queueing behind the longest jobs the factory runs.
On the general tier it waits at most behind another triage.

---

## 2026-12-14: The factory imported from the incubator (b2fcca4..c8a8971): the import's fixes handed back

**Origin:** The incubator took the files z-sdlc changed after its import at `b2fcca4` in its PR #222, merged by CD.

**Changes made:**

1. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` moves to the incubator's merge of #222,
   `c8a8971`. Every bundle file is in sync, and no bundle code or seed changed.
   - The incubator took the guard fix and the two test fixes in the entry below, with z-sdlc's `factory.md` and runbook.
   - The proof passed in the incubator and in an empty project, with nothing left for the incubator.

**Rationale:** The incubator's next factory change builds on these fixes instead of reading them as conflicts.

---

## 2026-12-14: An Approval Brief that still holds the template's placeholders is unwritten, and a migration's seed edits are CD's

**Origin:** A dry run of the pilot project's migration to this release, after the import above. The pilot's own
workflows passed the policy, its CI-tier jobs included. With z-sdlc's current plan, spec and lite-plan templates in
place, the imported guard took an unwritten Approval Brief for a written one. A review of the import's contract
entries found they had migrate edit seed files, which it never does.

**What happened:**
- z-sdlc's templates open the brief with a summary line of placeholders (`**[deliverable ID] plan, for your
  approval:** [...]`), then the guidance quote.
- The guard skipped only blank and quote lines at the brief's start, so it read that summary line as written.
- The incubator's own templates are older, without the line, so its tests never saw it.
- An agent that never wrote the brief would have published the template as the PR description.

**Changes made:**

1. **`bundles/factory/tree/implement_guard.py`:** `approval_brief` counts a line as written only when it's not a
   heading, a quote or the Review line, and holds no placeholder (square brackets not followed by a link's `(`).
2. **`bundles/factory/tree/tests/test_implement_guard.py`:** the case of a brief in the current templates' shape, so
   a project whose templates are older still tests it. The handback to the incubator carries both files.
3. **`skeleton/contract_changes.yaml` 0028 to 0030 and 0033:** the seed edits are CD's steps, which migrate lists from
   § After migrating. Migrate never edits a seed (contract 0019).
4. **`process/factory.md`:** Enablement step 2 sets `improve.cron` in `factory.json` over the default.
5. **`process/factory-runbook.md` § 6:** `improve.cron`'s default is `defaults.json`'s.

**Rationale:** A guard that passes the template's own text checks nothing. The seeds are the project's, so every
change to one goes through CD, as § After migrating already said of the seeded test.

---

## 2026-12-14: The factory imported from the incubator (14576f0..b2fcca4): the v4 work, the CI tier's registered runners, and the migration's contract changes [contract-change]

**Origin:** The design for v4.0.0 (its § Build, step 4: one import at the end). The incubator merged its factory PRs
from #158 to #221. The last of them, #221, merged by CD, took the pilot project's CI tier change, merged with the
incubator's own, and z-sdlc's copies of its factory docs and stage skills.

**What happened:**
- The import brought the code behind the 2026-12-13 and 2026-12-14 entries below:
  - the general tier, the stage registry, markers and text checks, and who counts as CD;
  - `factory:stop` and `factory:pause` and the start listener, and carrying on unfinished work;
  - the revision limit, the audits' cuts, the writer jobs and the gate request built once;
  - the pause hook, and the proof's drawn pointer.
- Two fixes from the incubator's own runs have no entry of their own:
  - A stage that opens a new branch replays its commits onto the default branch's tip when a workflow changed
    there during the run (the incubator's #215). GitHub refuses the App a new branch whose workflow files differ
    from the default branch's.
  - A replayed branch keeps both sides' changelog entries and catalog rows (#220).
- The bundle code: 21 files added, 96 changed and 12 removed.
- Four film files had changed on both sides. The incubator's #217 holds z-sdlc's change, so they were taken from
  the incubator.
- The proof passed in the incubator and in an empty project, once two of the incubator's tests stopped reading files
  only it has.

**Changes made:**

1. **`bundles/factory/tree/`:** imported.
   - Added: `defaults.json`, `settings.py`, `people.py`, `markers.py`, `halt.py`, `unfinished.py`, `stages.json`,
     `stages.py`, `pause_hook.py`, `pause_watch.sh`, and the templates `factory-start.yml`, `factory-pause-stop.yml`
     and `factory-merged.yml`, with their tests.
   - Removed: `ed25519.py`, `python_names.py`, `node_configs.py`, `mask_probe.sh`, `templates/factory-gate-request.yml`,
     `host/ci_launcher.py`, `host/setup-ci.sh` and `host/ci-runner.Dockerfile`, with their tests.
   - Fixed here, found by the proof's empty project, and handed back to the incubator:
     - `tests/test_unfinished.py` writes its own empty production catalog instead of copying the incubator's
       `production/ops.json`, which no other project has.
     - `tests/test_implement_guard.py` reads the SDLC's plan and spec templates only where `ops/sdlc/templates/`
       exists.
2. **Seeds:**
   - `factory.json` keeps only what `defaults.json` doesn't hold. The runner labels other than `runners.ci`, the
     environments, the models, the limits other than `command_minutes`, and the improve schedule now come from the
     defaults. Each value the seed dropped was the default's.
   - `tests/test_codeowners.py` matches the incubator's: the project's paths against the publish guard, which reads
     no CODEOWNERS. Its path lists are generic.
   - `host/host.conf`'s header says setup runs from its checkout.
3. **`process/factory.md`:** What the bundle installs and Names say `factory.json` is merged over `defaults.json`.
4. **`.claude/skills/zsdlc-import-factory/`:** `import.json` records `b2fcca4`, and gains `defaults`, naming
   `factory.json`'s defaults file. A setting that file holds needs no place in the seed, and the incubator may leave
   it out. The script reads it, `SKILL.md` says so, and `tests/test_import_factory.py` has its case.
5. **`tests/test_factory_runner_labels.py`:** the code's copy of GitHub's runner labels is `workflow_policy.py`'s,
   since the launcher is gone.
6. **`skeleton/contract_changes.yaml`, 0027 to 0033:**
   - 0027: migrate deletes a leftover rendered `factory-gate-request.yml`, which render refuses.
   - 0028: CD deletes `factory.json`'s `cd` block, which render refuses.
   - 0029: CD deletes `services.json`'s `header` key, which `services.py` refuses.
   - 0030: CD replaces the seeded `tests/test_codeowners.py`, whose CODEOWNERS functions are gone.
   - 0031: the CI tier's move to registered runners (the entry below).
   - 0032: the general tier, once per organization, which smoke's general jobs need.
   - 0033: the `factory-broker` bundle's one-time cleanup (the entry below).

7. **`skills/sdlc-migrate/SKILL.md`, Render after the copy:** before the render, migrate deletes each generated file
   whose template §2.1a just removed. It's the bundle's output, and the factory's render refuses a workflow with no
   template (contract 0027).
8. **`process/factory.md` § After migrating:** two new items. One is the general tier, once per organization. The
   other is the settings nothing reads: `factory.json`'s `cd` block and `services.json`'s `header`, which CD deletes
   in the migration's PR, since migrate never edits a seed.

**Project action:**
- The migration deletes the leftover rendered workflow itself (0027).
- The seed edits are CD's, in the migration's PR, from the report's list (0028 to 0030, and 0033 with the broker).
- CD sets up the general tier once per organization (0032), and a project with a CI tier makes the move (0031).
- § After migrating lists the rest: the operations digest, the action pins and smoke, and the runner version.

**Rationale:** One import for the whole v4 design, as its § Build planned. Each part was proven in the incubator, and
the pilot proved the CI tier. The proof checks the whole together.

---

## 2026-12-14: The factory-broker bundle's receipts are unsigned, it keeps no approver list, and it reads a gate's request from the execute job [contract-change]

**Origin:** The factory's own broker in the incubator dropped signed receipts and the approver list (its PR #185), and
a production gate's request is now built once, in the gate run CD approves (its PR #192). The `factory-broker` bundle
calls the factory's `gates.py`, which this release's import changes, so it changes with it.

**Changes made:**

1. **`bundles/factory-broker/tree/production/factory_op.py`:**
   - Signing is gone: the `pubkey` command, the key, the OpenSSL guard, and `check`'s key and signature checks.
     Receipts, baselines, gate states and torn-line notes go into the ledger unsigned. Only root writes the ledger.
   - The approver list is gone from the config's checks, from provenance and from the release PR's check. The
     production environment's required reviewers decide who approves, and the release branch's ruleset decides who
     merges.
   - The broker reads a gate's request identity from the execute job's line (`gates.identity`), and requires the
     run's title to be `factory-gate #<pr>`. A refusal names the request only once the run checks out.
   - A ledger written by a broker that signed still reads: each record counts as it stands, and the release head
     and recorded state carry over.
2. **`bundles/factory-broker/tree/host/setup-production.sh`:** no `ed25519.py`, `receipt.pub`, key or OpenSSL. It
   deletes the installed copies and the host's `receipt.key`, as the incubator's setup does.
3. **`bundles/factory-broker/tree/production/tests/`:** 18 signature, OpenSSL and approver tests go, and 2 come in
   for unsigned records and the request's identity. 665 pass against this release's factory code.
4. **`bundles/factory-broker/seed/production/config.json`:** no `approvers`.
5. **`process/factory-broker.md`:**
   - It requires `gates.py` and the request client, not `ed25519.py`.
   - § What a gate run sends is new.
   - The ledger's records and a refusal are unsigned.
   - Enablement drops committing the public key.
   - § After migrating has the one-time cleanup.
6. **`process/factory.md` D4 rules 13 and 17, and `process/production-gates.md` § With a Release Branch:** no signed
   receipt or signed results, and no broker that follows the release branch.

**Project action:** a project with the bundle, once, in the migration's PR: delete `production/receipt.pub` and
`approvers` in `production/config.json` (contract 0033). After the merge, re-run `setup-production.sh` before the
next gate. **Check:** `sudo factory-op check` prints `"ok": true`.

**Rationale:** The bundle's broker must take the factory's `gates.py` from the same release, which no longer signs
or parses a run's title. Its approver list and signatures duplicated what GitHub's environment reviewers, the
release branch's ruleset and a root-only ledger already decide.

---

## 2026-12-14: The CI tier runs registered runners, each job in a container of its own [contract-change]

**Origin:** CD approved replacing the CI tier's launcher (the second external review's S1, 2026-12-14). The CI tier's
only workload is the pilot project's browser suites, which the incubator doesn't have, so the change was built and
proven in the pilot project. Its PR moved the tier, and both end-to-end jobs then passed on the new runner on its CI
host.

**What happened:**
- The launcher (`host/ci_launcher.py`, `host/setup-ci.sh`, `host/ci-runner.Dockerfile`) made a just-in-time runner
  for every job through a runner-registration App, whose key lived on the runner host.
  - It watched GitHub to tell a runner's state, and cleaned up registrations.
  - A timer checked the firewall every minute and could shut the tier down.
  - All of it was about 1,600 lines of host code and 1,500 of tests, for one project's tier.
- The tier now runs registered runners as the other tiers do. Each job runs in a fresh container its workflow names,
  and the jobs' image is built on GitHub and pulled from GHCR.
- What it gives up: a fresh runner identity for every job, and the automatic shutdown when the isolation drifts.
  Setup's isolation test still runs at every setup run.
- What it keeps: the runner user's firewall and slice caps, each job's caps, the GPU, and a clean container and
  workspace for every job. The registration App and its key go.

**Changes made:**

1. **`process/factory.md` Enablement step 10, The CI tier:**
   - How a job runs: a registered runner, the job's `container:` with its caps as options, and a job-started hook that
     empties the workspace.
   - The threat model: a pull request's job names its own container and options, so the runner user's boundary is
     what holds it.
   - The job image is the project's own, built by its image workflow on a GitHub-hosted runner and pushed to GHCR
     from the default branch.
   - The setup order, with a registration token, and what a job on the tier must look like.
   - Capacity and the GPU: `CI_JOB_GPUS` names the host's GPU UUIDs, and a GPU host runs one runner.
   - The registration App, the launcher's checks and its runner-version note go.
2. **The rest of `process/factory.md`:**
   - Step 8: the CI tier's runners upgrade as the others' do.
   - Runner labels: no launcher.
   - Step 10's CI job: no `FACTORY_DOCKER_SMOKE`.
   - Step 12: the runner audit is worth having in every organization. No App key requires it any more, and the CI
     group's runners are listed by name.
   - D2's Leaves open: every tier's runners are registered.
3. **`process/factory.md` § After migrating, The CI tier:** the move, once.
   - The migration's PR adds the image workflow and the jobs' containers, moves the GPU libraries into the Dockerfile
     and drops `host.conf`'s launcher settings.
   - After the merge, setup runs with a registration token.
   - After one real job, the launcher's leftovers and the App go.
   - The runner audit's snapshot is taken again.
4. **`process/factory-runbook.md` § 3.6:** the CI tier's first setup, with its registration token, and a real job
   to prove it.
5. **Seeds** (§ After migrating lists them for CD; a migration doesn't apply them):
   - `host/host.conf`'s CI section drops the App's client ID and the `CI_JOB_*` caps except `CI_JOB_GPUS`, which now
     takes UUIDs only.
   - `factory.json`'s `ci._doc` says the project's image workflow reads the block, and no factory code does.

The bundle code comes with the next import from the incubator. The pilot's change, merged with the incubator's own
since the last import, goes to the incubator first.

**Project action:** a project with a CI tier makes the move in § After migrating before its migration's PR can pass
the workflow policy. This release's `host/setup.sh` hasn't run on a host yet. It is the incubator's setup, which runs
from its checkout, merged with the pilot's CI block. The pilot's own version ran on its CI host, so the first CI-tier
setup from this release is the merged version's first run: read its output against § After migrating's step 3.

**Rationale:** The launcher's App key could change every runner group in the organization, and its code and checks
outweighed what one tier gained from a fresh runner per job. Registered runners are what the other tiers already run,
and a clean container and workspace for every job keep what mattered.

---

## 2026-12-14: A pause and the time budget reach a working agent through a hook

**Origin:** The incubator's trials. Twice, an implement agent paused mid-run never looked for the pause file and finished anyway. CD chose a factory-installed hook. The incubator's PR #214 built it, and a real run proved it: the agent stopped about 50 seconds after `factory:pause`, committed its work, returned `unfinished` with what was left, and the lift carried it on.

**What changed:**
1. `process/factory.md` § Labels, `factory:pause`:
   - Implement's job installs `pause_hook.py` as Claude Code's managed settings, with `allowManagedHooksOnly` so the project's own hooks stay off.
   - While the pause file exists, the hook refuses the agent's next tool call, a subagent's included, until the agent commits and returns `unfinished`.
   - The same hook refuses new work once the time budget has 20 minutes left.
2. `process/headless-mode.md` § Stop before a time limit: a caller may enforce the margin by refusing new tool calls, and the run then commits and returns the named status.

**Rationale:** An instruction in the prompt depends on the agent remembering it, and a long run that works through subagents doesn't. A refused tool call can't be missed, and the agent still makes its own commit and says what's left.

---

## 2026-12-14: The proof's video draws the factory's pointer, never a caption

**Origin:** CD's decision, 2026-12-14: the proof run's video draws the pointer too, with no pacing and no captions. Built
and measured in the pilot project, whose browser workload the incubator doesn't have, and copied here so a project
migrating from the bundle passes the pilot's drift guard.

**What happened:**
- The proof's video is the one that usually ships, since the filmed pass rarely runs, and it showed no pointer.
- `filmContext` refused unless `FACTORY_EVIDENCE_PACE=1`, so no helper could draw on the proof.
- A caption is a round trip to the page, about 100 ms on the pilot's board with the trace on. Next to a gesture or before
  a screenshot, that is a wait in the proof, so the proof gets none.
- Measured on the pilot's bug: drawn and undrawn proofs, run interleaved, had the same hit targets, event order and step
  timing, and failed the same assertion. A drawn proof of the fixed code passed.

**Changes made:**

1. **`bundles/factory/tree/evidence_film.mjs`:** `drawing()` (`FACTORY_EVIDENCE_VIDEO=1`). `filmContext` draws in any
   run that records video. In the proof it adds only the drawing script, the pointer and press rings, and tracks no
   page, so `caption`, `gesture` and `paceClaim` act as on a page nobody filmed and never ask the page anything. The
   filmed pass is unchanged.
2. **`bundles/factory/tree/browser_probe.mjs`, `browser_check.py`:** factory-smoke's `film-proof`, now required: the
   proof's pointer is drawn, with the same hits, path and body as a plain run, no caption, and nothing paced or counted.
3. **`bundles/factory/tree/tests/test_evidence_film.py`, `tests/test_browser.py`:** the proof's cases, and the new
   probe line and its failures.
4. **`bundles/factory/tree/with-browser`:** its comments say the proof is drawn, never captioned or paced.
5. **`process/factory.md` D6 rule 7, and rule 5 in the `factory-browser` mirror and its copies in `sdlc-implement`, `sdlc-revise` and `sdlc-reproduce`:** the proof is never paced, captioned or annotated with Playwright's `showActions`, and the film module draws only the pointer and press rings on it. Without a filmed pass, a full-speed gesture still can't be followed, even with the pointer drawn.

**Project action:** None. A project's evidence helper that loads the module only in the filmed pass keeps an undrawn
proof until it loads it whenever the run records video.

**Rationale:** Minor: new behavior and a new required smoke check, no `[contract-change]`.

---

## 2026-12-14: Test economy: a test earns its place by a failure no other test catches

**Origin:** An external audit of the factory's test suite in the incubator, at CD's request. It proposed 15 cuts, each proven by breaking the behavior the test guarded and watching a remaining test fail, and six guidelines to stop such tests being written. CD agreed with them.

**What changed:**
1. `knowledge/testing/testing-paradigm.yaml` gains `suite_economy`, with six guidelines, each with its reason and an example:
   - one fixture, one test;
   - count once, against the fixture;
   - trace embedded code to what ships;
   - each input dimension once;
   - justify deliberate tampering;
   - drop stale bans.
2. `process/review-lenses.md`'s Standard Lens gains a Test economy line that points to them.

**Rationale:** The two-edit check judges one test at a time. Tests that each pass it can still cost twice: the same setup paid for again, a figure every unrelated change has to edit, or a copy of the code that looks like coverage. These guidelines judge a test against the rest of the suite.

---

## 2026-12-14: A headless plan run writes its Approval Brief before it escalates

**Origin:** CD's decision. Since the incubator's PR #199, the factory publishes a plan or spec PR's description from the committed document's Approval Brief. A plan whose review hit its cap with critical or major findings open stopped before the brief was written, so its PR showed the findings and no brief. CD wants the brief written anyway.

**What changed:**
1. `skills/sdlc-plan/SKILL.md` (step 5) and `skills/sdlc-lite-plan/SKILL.md` (step 3):
   - A new **Headless run:** line after the mirrored review block: an escalation in step 7 runs the brief step (5b, 4a) on the plan as it stands before it stops with `escalated`.
   - The writing agent gets the open-findings table. The brief says under Review focus that review left critical or major findings open and names each in one line, and its Review line says so. The rest of the brief is as usual.
   - The fresh reader gets the open-findings table with the plan's path, since the plan doesn't list them.
   - A restart that carries the review on writes the brief again.
   - The flow diagrams' escalation node says so.
2. `process/headless-mode.md`: the bounded-loop row says a plan's review loop writes the brief first, and § Integration lists each skill's review cap as a gate site.
3. `process/review-fix-loop.md` § Round Cap: a headless plan review saves the plan with its brief written.
4. `process/writing-for-cd.md` § Approval Briefs: an escalated headless plan run writes its brief too.

Interactive runs are unchanged: an escalation there is a question to CD, and the brief is written once review ends. A spec needs no change: `sdlc-plan` writes its brief at step 2a, right after the spec, with no review cap between them (CHECKER mode's audit cap is interactive).

**Rationale:** The open findings alone don't tell CD what the plan proposes, and the plan is long. With the brief beside them, CD can decide whether to revise, change the approach or accept the risk without reading the whole plan.

---

## 2026-12-14: A revision that answers a question without a change posts the answer

**Origin:** The incubator's trial of revise. CD's review asked whether an edge case was tested. The agent found it was, and returned `done` with no commit, and the factory refused the result as "no commit". The answer never reached CD. The incubator's PR #210 made the fix.

**What changed:**
1. `skills/sdlc-revise/SKILL.md`:
   - A review that asks a question, or asks for something already true, returns `done` with no commit; each response's `note` gives the answer and its evidence.
   - "Nothing to answer or do" stays `failed`.
   - A revision stops at a production gate only when it committed something.
2. `process/factory.md`:
   - Such an answer carries no revision marker, so it doesn't count toward the revision limit.
   - It doesn't clear `factory:review-capped`.
   - Rule 17's gate stop needs a commit.

**Rationale:** CD asks questions in reviews, and the answer is what they want back. Refusing a correct result because it changed nothing hid the answer and blamed the agent.

---

## 2026-12-14: The start listener reads the issue's events to tell whether a halt came before CD's label

**Origin:** The incubator's trial of the start listener. CD added `factory:triage` and then `factory:stop` a second later, and the listener lifted the stop. The incubator's PR #205 made the fix.

**What changed:** `process/factory.md` D1 rule 2: `factory-start.yml` lifts a halt only if the issue's label events show it was added before CD's start label. A halt added after the label stays, and the stage's start job holds the run.

**Rationale:** The listener used to read the label event's own list of the issue's labels. GitHub fills that list in when it delivers the event, so it already holds a stop added a second later. The issue's event ids only grow, so they give the true order.

---

## 2026-12-14: A plan or spec PR publishes the committed Approval Brief, and an agent's output has one shape check

**Origin:** The second external review (G4 and G6), which CD approved. The incubator's PR #199 made the code change.

**What changed:**
1. `process/factory.md` D1 rule 3: an agent's structured output is held to its schema as it is written (the action's `--json-schema`). The writer job checks only what a schema can't say (an add-on naming a changed path, a publishable result having commits, a gate belonging to the plan).
2. A plan or spec PR's description is the document's committed Approval Brief, and a split PR's is the committed split record. The agent no longer returns a second copy, and the factory no longer rewrites one that's too long. `review.user_changes_heading` reaches code PRs only.
3. `process/writing-for-cd.md`, `process/headless-mode.md`, and the `sdlc-plan` and `sdlc-lite-plan` skills: a headless planning run returns no copy of the brief.

**Rationale:**
- The PR said what the agent returned, which could differ from the plan CD approved by merging. Publishing the committed section makes them the same text.
- The CLI the action bundles enforces every keyword these schemas use, so the local validator and the templates' type checks repeated it.

---

## 2026-12-14: Implement stops unfinished with its own status, each stage has one writer job, and label starts go through one listener

**Origin:** The second external review (W5, G5, W3, W2), which CD approved. The incubator's PR #194 makes the code change.

**What changed:**
1. **Implement's `unfinished` status (`process/factory.md` D1 rule 5, § Labels; `sdlc-implement`):** an execution or direct fix that stops before its time limit, or for `factory:pause`, returns `unfinished`, with what is left as its `reason`. It used to return `escalated` with a `major` finding whose summary had to start with a capitalized `Unfinished`. The unfinished-work record's `left` is that reason, and the writer job writes it. `sdlc-implement` names the status in its result table and commits on it.
2. **Implement's advisor comparison mode is gone (D1 rule 5):** the record no longer carries a comparison run's `advisor`. One from before still reads as a record; a lift says it can't carry it on, and implement's continue refuses it.
3. **One writer job per stage (D1 rule 4, D4 rule 17; `sdlc-implement`, `sdlc-revise`):** implement's, plan's, revise's and revise-doc's `publish` and `report` jobs are one `writer` job. It checks and pushes the agent's commits when there are any, then comments and labels. The contents token is minted only when there are commits to push. Re-running the job after its push keeps the branch and the PR and finishes the report. Revise's `stop-at-gate` stays its own job.
4. **Label starts go through one listener (D1 rules 2 and 4, D1 Forbids 2, D5 rule 4, § Labels' `factory:stop`):** `factory-start.yml` takes CD's `factory:triage`, `factory:ready-to-plan` and `factory:ready-for-dispatch`. It removes anyone else's label with a comment, lifts a halt only when the label event shows it was already on, and dispatches the stage. Triage, plan and implement start only by dispatch. Their first job, `start`, reads the halt and holds the run under it, so CD's stop added right after the label holds the run.

**Rationale:**
- The status is what the agent already returns and the factory already reads. A convention inside a finding's wording was a second channel for the same fact, and a reworded summary turned resumable work into an ordinary escalation.
- The comparison ran on three issues and settled that implement and execute use no advisor. Keeping its routing kept a second branch name, queue and report path that every change to implement had to carry.
- The agent finishes before any writer job gets a token that writes. A second hosted job, checkout and hand-off between publishing and reporting bought only a separately re-runnable report.
- Every label on an issue started a run of each of the three stages, and each run worked out which kind of start it was, in its title, branch, concurrency group, first job and failure report. One listener does it once, and an unrelated label starts one listener run, not three stage runs.

---

## 2026-12-14: A profile's verify runs the project's own commands, git_guard.sh tidies, and the publish guard refuses only the factory's own files

**Origin:** The second external review (S3, S4, S6), which CD approved. The incubator's PR #193 made the code change.

**What changed:**
1. **`process/factory.md` § Stack Profiles:** each profile's `verify` runs pytest, `dotnet test`, ESLint, TypeScript, Vitest and Vite as the project's CI does, and each tool finds its own config. `python-node` runs `pytest -q` in `stack.python`, without `PYTHONSAFEPATH=1`. `python_names.py` and `node_configs.py` are gone, so `verify.conf` no longer records each Node tool's config file, `verify` no longer pins or checks them, the probes no longer load a recorded Vite or Vitest config, and the `sys.path` check paragraph goes. The profile table drops its "no new top-level module" and "no editable install" requirements, and the `record` rows keep their roots, packages and checks.
2. **D2 rule 4:** `git_guard.sh` removes the empty placeholders the sandbox leaves in `.git` and requires `.git` to be a plain directory. The hook inventory, the `.git/config` key allowlist, and the refusals of a redirected repository, a placeholder with content and a staged submodule are gone.
3. **The publish guard (D2 rule 6; the `factory-sandbox` mirror, copied into `sdlc-implement`, `sdlc-revise` and `sdlc-reproduce`; D4 rule 13):** it reads no CODEOWNERS. It refuses:
   - the factory's own files and the agents' configuration (`.github/`, `CODEOWNERS`, `.claude/`, `CLAUDE.md`, `CLAUDE.local.md`, `.mcp.json`, `[sdlc-root]/process/factory*`, the eight knowledge files that govern agents), at any depth and in any case;
   - a lockfile a profile installs from;
   - while production deploys execution PRs (D4 rule 13's fallback), what `production/config.json`'s `deny_deploy_paths` lists.

   Its own CODEOWNERS matcher (`codeowners_patterns`, `protected`, `owner_on_github`), the other agents' and editors' directories, and the per-profile build-file lists (`PROFILE_BUILD_FILES`, `profile_build_files`) are gone. A test, build or dependency change now reaches a draft. The release-branch bullet no longer says the guard keeps agents off what builds production.
4. **§ Stack Profiles, "What CODEOWNERS must cover"** becomes a short paragraph, "CODEOWNERS and the project's build files": CODEOWNERS still owns what the project's CI and installs load, for GitHub's code-owner review. The per-profile lists go, since nothing reads them now.
5. **Enablement step 9 and § After migrating:** the seeded `tests/test_codeowners.py` checks the project's paths against `implement_guard.refused`. A test seeded before calls functions the guard no longer has, so the migration lists its replacement for CD. Step 9's casing bullet says the guard refuses every casing of `CLAUDE.md` and `CLAUDE.local.md`; it no longer refuses `AGENTS.md`.
6. **`process/factory-runbook.md`:** the pre-flight list's CODEOWNERS line, § 4.1 item 6 (a new profile adds the lockfiles it installs from to `implement_guard.LOCKFILES`; the names-check opt-in and `PYTHONSAFEPATH=1` go), and the case-insensitive-checkout pitfall.

**Rationale:**
- CI runs the same pytest, ESLint, TypeScript and Vite on every factory PR. Reproducing three tools' config search order and Python's import resolution took a record, a check and a pin per tool for a case CI already sees. `PYTHONSAFEPATH=1` also reached a test that starts a fresh interpreter, which then couldn't import the project, so a correct tree read as a red baseline.
- The job's own git calls already run with hooks and fsmonitor off. The bundle step checks the commits sit on the run's base, and the publish guard refuses a submodule in any commit.
- GitHub's required code-owner review already gates every owned path. The guard's second, stricter copy of CODEOWNERS refused build and dependency changes before CD could review them.
- What stays refused is one of three things: the factory's own control; a lockfile, which no run can install or test, since no stage's sandbox reaches a package registry; or what a gate would deploy unreviewed on the fallback.

---

## 2026-12-14: A production gate's request is built once, in the gate run CD approves

**Origin:** The second external review (W1), which CD approved. The incubator's PR #192 made the code change.

**What changed:** `process/factory.md` D4:
- **Rule 5:** a gate's run of `factory-gate.yml` builds the request in its first job, shows CD what will run, and hands the request's identity to the execute job that waits for approval. `factory-gate-request.yml`, its base64 dispatch, and the rebuild-and-compare before approval are gone, and the run's title no longer carries the digest.
- **Rule 7:** the broker checks the digest the execute job names, and that the run is for this PR.
- **Rule 13:** the gate run's first job pins a release gate's commit.

**Rationale:** The request was built, sent in base64, then rebuilt from the same inputs moments later and compared. The check that matters, whether the approved request still matches the head, plan, operations and finished predecessors, is the broker's after approval, and it stays.

---

## 2026-12-14: The workflow policy checks a job's structure, and ci_audit is an inventory

**Origin:** The second external review (S2), which CD approved. The incubator's PR #191 made the code change.

**What changed:**
1. `process/factory.md` D2 rule 6: the policy checks each job's structure: a write scope, secret or token reaching an agent job; the OAuth token and App key's places; one checkout without persisted credentials; the sandbox for any job with Bash; the runner tiers; the production and fixtures jobs' shapes; and the headless flags. It no longer reads a run step's shell spelling (the tools line, Claude's flags beyond the headless ones, a local action in an agent job). Leaves open drops the list of that reading's gaps.
2. The planning probe's `open` verdict is pinned by a template test.
3. Enablement step 10 and the runbook's § 2: `ci_audit.py` lists every secret a job references and whether it exists, unused secrets, missing environments and scheduled-run gaps. It no longer interprets `if:` expressions or models where agent-written code runs, so a person reads each CI job that builds a PR's code against an agent job's rules.

**Rationale:**
- A check of how a step is spelled breaks on every rewording, and a template change is reviewed under CODEOWNERS anyway.
- What the policy keeps catches the mistakes that happen: a secret or write token added to the wrong job, or a flag dropped.
- The audit's interpreter was a partial copy of GitHub's expression language, about 800 lines, kept to answer a question a person answers once per project by reading the CI file.

---

## 2026-12-14: Test services connect once, browser evidence is kept as recorded, and the factory's tests run when what they read changes

**Origin:** The second external review (S5, S7, G2), which CD approved.

**What changed:** `process/factory.md`:
1. **D2 rule 2:** a job's test databases start with an empty environment on loopback, and the start script connects to each once. The stack profiles no longer try 19 Redis commands that should be refused, log in as `postgres`, or read the servers' process environments on every run. Those settings are fixed in the same script, and the servers go with the job.
2. **D6 rule 7:** `evidence.py` checks each file's first bytes for its kind and keeps it as recorded. It no longer rewrites screenshots from their image data or traces entry by entry, and the three limits that needed that parsing go with it. The count, size and total caps stay.
3. **Enablement step 10:** CI runs the factory's tests when a change touches what they read, and every time when there's nothing to compare with. Render and the workflow policy still run on every PR.

**Rationale:**
- A probe of settings the same script just made can only find that the script ran.
- Rewriting media files byte by byte took a PNG and zip implementation to keep up, and the files came back as recorded anyway.
- Twenty-two thousand lines of tests on a product-only change found nothing the change could break.

---

## 2026-12-14: `factory-advance` posts as the factory App and routes a merge once

**Origin:** CD: "factory advance should just be posting as the factory bot, no?" Also the second review's W4 (CD approved): advance ran a job per route, five of which repeated the same halt lift, and passed a merged PR's whole body to the follow-up filer.

**What changed:** `process/factory.md` D1 rules 4 and 5:
- `factory-advance` no longer posts its "plan approved" comment and its halt lift as `github-actions[bot]`. It holds no environment: an environment's branch rule checks a `pull_request` job by the PR's merge ref (`refs/pull/<n>/merge`), even after the merge, as the incubator's first real merge showed when the writer environment refused it. So advance only works out the route and dispatches a workflow on the default branch, which posts as the App and starts the stage.
- The one `github-actions[bot]` exception left is a failure report when the App token can't be made.

In the incubator, advance works out a merge's route once, lifts a halt once, and passes the follow-up filer only the checklist. A body over about 45,000 bytes, which encoded past the old 60,000-character limit, used to make CD file its follow-ups by hand.

**Rationale:** One identity means one reader for every marker. The old reason for the exception was true, but it called for a dispatch, not a second identity.

---

## 2026-12-14: A factory install makes each decision once and records only what's particular to the project

**Origin:** The second external review, of overengineering in the factory, which CD approved (its G7).

**What changed:**
1. `process/factory-runbook.md` § 0: the Enablement record holds where the project departs from the organization's answers, decisions still open, and what only CD can do, each with whether it's done. It no longer records every decision in CD's words with its date and session, or confirms a decision relayed from another session.
2. § 1: a later project takes the organization's answers as its own without asking CD to confirm them again, and asks only the rest. Row B1 (does a stack profile fit) goes: § 2's inventory shows it, and a misfit is § 4.1's.
3. The closing check and the time-costs table follow.
4. `bundles/factory/seed/README.md`: the record's skeleton is the shorter table.

**Rationale:** The organization's record already holds its answers, and the inventory and `bootstrap.py` show the facts. A per-install transcript and a reconfirmation of unchanged policy cost CD a sitting and kept two copies in step.

---

## 2026-12-14: Agents return no field the job already knows; reports may carry images; halt markers drop their version and lift reason

**Origin:** The external audit CD approved. The incubator's PR #187 made the code change.

**What changed:**
1. `skills/sdlc-implement/SKILL.md`: follow-ups carry no `F1`, `F2` IDs. They're numbered by their position in the list.
2. `skills/sdlc-revise/SKILL.md`: the result's `orchestrator` drops `self_edits`, which nothing read. The manager rule still holds with no economics exception.
3. `skills/sdlc-plan/SKILL.md`: a headless split no longer lists its parts in the result as well. The split record's parts table is what CD approves, and the caller files the parts from it.
4. `process/factory.md`:
   - D2 rule 3: writer jobs refuse token-shaped strings, and no longer images and embeds.
   - D1 rule 5: the halt and held markers carry no `v`, and the lift marker no `by`.

**Rationale:**
- A field the job already knows, or that nothing reads, is one more thing an agent can get wrong. The plan's second copy of its parts table could disagree with the one CD merged.
- The image ban rejected legitimate illustrations, while the token check beside it is what keeps a pasted credential out of a comment.
- A marker's `v` selected no reader, and the lift's `by` changed nothing the lift did.

---

## 2026-12-14: Runner host setup runs from its checkout, and the runner audit needs no isolation of its own

**Origin:** The external audit CD approved. The incubator's PR #186 made the code change.

**What changed:**
1. `process/factory.md` enablement step 8: setup runs from the checkout it's started in, after checking that its remote is the tier's recorded owner and that its host files, `factory.json` and `defaults.json` match that repository's default branch, fetched as the user who ran `sudo`. One setup runs at a time. Root's own deploy key and clone, the blob-checked staging, the re-run of a staged copy and the first run that prints a key and stops all go.
2. Step 12: the runner audit drops its isolation. Its repository no longer has to be outside every runner group, and every group no longer has to have `selected` visibility for its sake, so a group that could run the audit's own job is no longer reported. Its Apps are no longer vetted, and the "Not seen" note about a runner answering for the audit goes. The hourly drift comparison and its alarms are unchanged.
3. `process/factory-runbook.md` § 3.6: shared tiers run setup from an up-to-date clone, with `--preserve-env=SSH_AUTH_SOCK` when git uses an SSH agent. The deploy key's first run, and its row in the table of what costs time, go.

**Rationale:** Setup already refuses a checkout that isn't the owner's default branch, so a root-owned clone fetched with its own key only repeated that check, at the cost of two runs and a key per repository and host. The audit's drift comparison catches the changes it exists for. Keeping its repository out of every group raised a permanent alert for groups configured on purpose.

---

## 2026-12-14: Production gates drop signed receipts, the broker's approver list, and the release-branch follower design

**Origin:** The external audit CD approved. The incubator's PR #185 made the code change.

**What changed:**
1. `process/factory.md` D4:
   - Rule 7: the broker checks that the run's deployment was approved in the production environment, whose required reviewers decide who may approve. It no longer checks the approver against a list of its own.
   - Rule 8: a gate's result is bound to its PR, gate and digest and kept in the ledger, with no ed25519 signature or committed public key. The hosted report job posts it, and continues execution for the gate the tracker records execution stopped at.
   - Rule 13's provenance and release-gate checks no longer require an approver's merge: the release branch's ruleset decides who may merge.
   - Forbids 3 drops "an approver's"; Forbids 6 (an unverified signature) goes. The costs and the digest files no longer name the public key or `ed25519.py`.
2. The design for a broker that follows the release branch on a host that can't (`factory-follow.yml`) goes, with its mentions in rules 10, 13 and 14, Forbids 4 and the enablement steps. It was designed on 2026-11-06 and never built: such a host uses the fallback, execution-PR gates.
3. D1 rule 5 no longer calls D4's gate markers "display only, never trusted": the tracker records an execution PR's plan and the gate it stopped at, and the broker rebuilds what may run from the plan itself.
4. `process/factory-runbook.md`: the production tier's setup drops OpenSSL 3, a host token and `verify-token`, which no broker has. The `factory-broker` bundle's deploy key is kept for its drift fetch. The digest files and § 4.3 drop signatures, and the follower option.

**Rationale:** GitHub's environment reviewers already decide who approves a gate, and the release branch's ruleset decides who merges, so a second list on the host only had to be kept in step with them. The ledger already stops a digest running twice, and the result is bound to its PR, gate and digest without a signature, which only proved where a well-formed result came from. Rules for a mechanism that doesn't exist cost every reader the time to find that out.

---

## 2026-12-14: Smoke drops its canary control and the browser's hostile-client checks

**Origin:** The external audit CD approved. The incubator's PR #184 made the code change.

**What changed:**
1. `process/factory.md` D2 rule 5: smoke's sandbox probe no longer has an unsandboxed control that finds planted canaries first. The sandboxed scan for credentials by value and by name stays, and the PID-namespace check compares with the job's own namespace.
2. D6 rule 4: the browser probe no longer checks the browser's forced flags, a second client asking for its own browser or launch options, a context proxy, or a page reaching the host's run-servers, and its unsandboxed control goes. App load, WebGL, the screenshot, trace and video, the outside world refused, the sandbox proxy's narrow allowance and the allowed host stay.
3. `bundles/factory/seed/factory.json`: the echo service's note no longer names the removed `credential-mask` job.

**Rationale:** The browser checks tested requests the factory's own client never makes (another browser, its own launch options, a context proxy), and the control proved the scanner could find a credential it planted itself. They cost probes kept in step with the browser host's version, and another way an enabled project's smoke can fail. What a job needs to know is still checked on every smoke run: no credential in reach, the network narrowed to what the stage allows, and the evidence comes back.

---

## 2026-12-14: The factory's rules drop a write-capable key design that was never built, and two statements that weren't true

**Origin:** An external audit of the factory for fields and measures nothing needs, which CD asked for. CD approved its cuts.

**What changed:** `process/factory.md`:
1. D2 rule 8 now says only what holds: a service key that can write or spend isn't supported, every `services.json` entry declares `read_only`, and `services.py` refuses one that doesn't. The opt-in procedure for such keys goes. It was designed on 2026-11-03 but never built, and no project could use it.
2. D1 rule 4's identity exceptions are reworded (a later entry today settles `factory-advance`'s).
3. D1's costs no longer say adding a stage takes a `case` line in resume. Resume reads the stage's entry in `stages.json`.

**Rationale:** A rule describing a mechanism that doesn't exist, or a reason that isn't true, costs every reader the time to find that out.

---

## 2026-12-14: Every new setting, field and check names what reads it and the case only it covers

**Origin:** CD, after the factory's `cd.user_id` setting was designed, reviewed twice and shipped before anyone noticed the repository's permissions already decided what it decided: "i don't like that cd.user_id made it this far." An external audit then found more of the same: settings equal to their defaults, fields written and never read, checks another check already made.

**What changed:**
1. `process/review-lenses.md` § Primary Lens: a new setting, stored or returned field, output or check that doesn't name what reads it and the case only it covers is a finding, small or not. The examples include a list of users beside the repository's permissions and an approver list beside an environment's required reviewers.
2. `templates/spec_template.md` § Scope: a section, *What Each New Setting, Field and Check Is For*.
3. `skills/sdlc-plan/SKILL.md` step 2: the spec's required fields include it.
4. `process/external-review-gate.md`: the external plan reviewer's brief asks for it.

**Rationale:** Each one is a thing to set, keep in step and explain, and being harmless doesn't earn it a place. The overengineering lens already named options that could be hard-coded and checks that duplicate a framework guarantee, but nothing asked a design to say what reads each new field. Neither the design nor its reviewers asked that question, so a duplicate of the platform's own decision read as a feature.

---

## 2026-12-14: CD is whoever the repository lets push; `cd.user_id` is gone

**Origin:** CD: "in a multiuser org, everybody with access to the repo will have their perms managed that way. in a public repo, it will be up to the owner to set repo perms. so cd.user_id seems useless."

**What changed:** `process/factory.md` D5 rule 4 and `skills/sdlc-revise/SKILL.md`'s requests no longer name `factory.json`'s optional `cd.user_id`. CD is a person the repository lets push (admin, maintain or write), and who that is follows the repository's permissions.

**Rationale:** In a one-person organization, a team or a public repository, the repository's permissions already decide who may push, so a second list in the factory's settings only duplicates them. No project set it. A project whose `factory.json` still has the block deletes it: the render refuses a setting no template uses (the incubator's #187).

---

## 2026-12-13: `factory:pause` stops the factory at the agent's next step

**Origin:** The design for v4.0.0, Part 1 (pause and stop). CD: "lets do a halt-in-place and halt-drop", named pause and stop. Pause waited for the unfinished-work record, which a paused agent leaves.

**What changed:**

1. `process/factory.md` § Labels: the `factory:pause` row, a property. Implement's working agent stops at its next step and keeps its work as an unfinished-work record. Any other agent finishes. A run whose agent hasn't started is cancelled and held. The lift re-runs what it held and carries on what it left unfinished. The `factory:stop` row: adding it while pause is on replaces pause.
2. `process/factory.md` D1 rule 5: the halt marker names either label, and a stop that replaces a pause opens a new one, which keeps what the pause recorded. A new `factory-stopping` marker records each run the pause left to stop: the lift re-runs one that failed without leaving a record, since a stop before the first commit has nothing to publish. The unfinished-work record comes from a pause too.

**Rationale:** The agent hears the pause through a file its job mirrors from the label, since the sandbox has no network. The time budget's stop already commits the work and returns `Unfinished`, so a pause reuses it. A revision at work finishes for now: stopping one partway needs the reply handler's record of which requests it finished.

---

## 2026-12-13: the factory carries on unfinished work

**Origin:** The design for v4.0.0, Part 1, § Carrying on unfinished work. CD: "a way to continue unfinished work". Until now a run that stopped before its time limit left CD to finish it by hand: implement refused a branch that existed, and `continue_pr` carried on only after a production gate.

**What changed:**

1. `process/factory.md` D1 rule 5: the unfinished-work record, `factory-unfinished`, on the issue, with the run's `plan` and a comparison's `advisor` when it had them. Implement's `continue_pr` carries on from the head it names, as from the head the last finished gate ran on. § Labels' `factory:review-capped` row: such a run is parked the same way, with the record.
2. `skills/sdlc-execute`, `skills/sdlc-lite-execute`: Headless restart covers an unfinished stop (start from the commit it left; carry on at the first step not done). Lite's note on uncommitted phases says a time-limit stop commits.
3. `skills/sdlc-implement`: a Headless restart paragraph for a fix continued after an unfinished stop. Its checkout is the PR's head, so a test the unfinished work leaves failing is part of what's left, not a red `base`, and a stop that commits nothing commits nothing more. The Preconditions line points to it.
4. `process/headless-mode.md` § Stop before a time limit: a caller may carry on from what the stop committed.

**Rationale:** The record names the head it left, so a push since then is refused, and a continued run that pushed nothing can be retried. A run killed at the limit publishes nothing, so there's nothing to carry on from: the time budget's early stop is what makes the work continuable.

---

## 2026-12-13: `factory:stop` stops the factory on an issue

**Origin:** The design for v4.0.0, Part 1 (pause and stop). CD: "we apply the factory stop label, and it should stop immediately". `factory:pause` comes once a working agent can stop at its next step, which needs the unfinished-work record.

**What changed:**

1. `process/factory.md` § Labels: the `factory:stop` row, a property. It says what it cancels and what it lets finish, that a start is held while it's on, that taking it off re-runs what it held, and which of CD's acts lift it and drop what it held.
2. `process/factory.md` D1 rule 5: the halt's markers (`factory-halt`, `factory-held`, `factory-lift`), the App's on the issue, and advance's `factory-lift` as `github-actions[bot]`.

**Rationale:** Held work is recorded as runs and re-run on the lift: a run's title doesn't carry its dispatch inputs (implement's says nothing of its plan), and GitHub's API doesn't return them, while a re-run has them all.

---

## 2026-12-13: every start checks that it's CD's

**Origin:** The design for v4.0.0, Part 1 (R3). F1 made `people.py` the one rule for who counts as CD, but only resume and the stage contexts used it: revise, `factory:go` and `factory:gate-retry` still asked for write access, and the label starts asked nothing beyond "a person".

**What changed:**

1. `process/factory.md` D5 rule 4: `people.py` checks every start: the label starts (in a job before anything else runs), revise, `factory:go`, `factory:gate-retry` and resume's restart. A start that isn't CD's is refused with a comment, and its label removed.
2. `process/factory.md` § Labels: a label that starts work starts it only when CD adds it; `factory:go`'s row says only CD's releases.

**Rationale:** Once `factory.json` names CD, write access was a second, wider answer to the same question at four of the starts.

---

## 2026-12-13: the revision limit never blocks a revision

**Origin:** The design for v4.0.0, Part 1 (R5). Every revise run is CD's request (a review that requests changes, or the `factory:revise` label from a person), so refusing one past the limit only made CD push the change by hand. CD (2026-12-13): the count stays, a revision past the limit runs, and `factory:escalated` stays as "still important to alert to the review cap being hit".

**What changed:**

1. `skills/sdlc-revise/SKILL.md`: no "make this one count" line, and no "last revision" edge case; `factory:escalated` marks a PR whose revisions reached the limit.
2. `process/factory.md`: D1 rule 5's revision count and § Labels' `factory:escalated` row: the label is on the PR, and revisions past the limit still run. § Labels' `factory:review-capped` row: a revision CD asks for that succeeds clears it.

**Rationale:** A limit that refuses CD's own requests protects nothing; the label keeps the signal that a PR is taking more rounds than it should.

---

## 2026-12-13: the planning proxy's deadline names the watchdog a project may add

**Origin:** The incubator's copy of `process/factory.md` took the 2026-12-12 entry's wording with one addition, made
there and never brought back: what ends a query on the database side includes a watchdog a project runs itself.

**Changes made:** `process/factory.md` D3 rule 3's deadline bullet: a watchdog that ends the role's queries past a
deadline is the other way to end one, and a project that needs a hard deadline adds it itself (CD, 2026-12-12: not
every project needs one, so the bundle doesn't ship it). The two copies are the same again.

---

## 2026-12-13: the general tier: always-on runners for light jobs

**Origin:** The design for v4.0.0, Part 4. Every agent job ran on the strict tier's fixed runners, which also run implement and revise for up to four hours, so a light job (triage's agent, and the reply classifier to come) waited behind them. CD (2026-12-13): its own always-on, low-resource runners, never strict's and never GitHub-hosted, in every install.

**What changed:**

1. `process/factory.md` § Enablement step 8: a fourth runner-host tier, `TIER=general`. It keeps what D2 asks of strict (its own locked user, rootless Docker and capped slice; strict's firewall with no opening; the pinned container, the read-only token, an emptied workspace), joins `factory-pool` and the runner audit like strict, and has two kinds of runner with a label each: `runners.general_replies` for replies only, `runners.general` for the other light jobs. Setup refuses either count at 0, a label the kinds share or another tier uses, and a run that would relabel a registered runner. Which jobs run there is each template's choice; the workflow policy gains no rule for it. Smoke proves both kinds.
2. The shared host's repository owns the general tier with strict and planning, and copies `defaults.json` with `host/` at each release, since the general tier's labels are the bundle's defaults.
3. § Leaves open: ephemeral runners now name the general tier too.
4. `bundles/factory/seed/host/host.conf`: the general tier's settings (`GENERAL_REPLY_RUNNERS`, `GENERAL_RUNNERS` and the slice's caps), commented out at their defaults.

**Rationale:** Light jobs on runners of their own never wait behind long ones, and a replies runner no other job takes keeps a reply's wait to the replies before it. Keeping strict's isolation, group and audit means the tier adds runners, not a new boundary to review.

---

## 2026-12-13: CD's comments carry `cd: true`; never `author_association`

**Origin:** The design for v4.0.0, foundation F1. On a project that installed the bundle, CD's change request on a plan
PR was dropped ("no review comments since the last revision"). CD is an organization admin there but a private
member, and the workflow token reads a private member's comments as `CONTRIBUTOR`. CD, 2026-12-13: check replies
against CD's user ID, as an optional setting.

**What happened:** the factory's code side (`people.py`, the issue context's `cd` flag, resume, revise's requests, the
report-back after a CD gate, the improve harvest, and `defaults.json`'s `cd.user_id`) is built in the incubator and
comes into `bundles/factory/tree/` with the next import. The skills and process doc change here, and the incubator's
exact copies change with them.

**Changes made:**

1. **`skills/sdlc-triage`, `sdlc-implement`, `sdlc-reproduce`:** the context's comments are
   `(id, author, cd, created_at, body)`, and CD's comments, the ones that win, are those with `cd: true`. Triage says
   never to judge CD from a comment's author association. Interactive triage reads CD as the person it works with.
2. **`skills/sdlc-revise`:** who is in `requests`: whoever the repository lets push, or only `cd.user_id`.
3. **`process/factory.md`:** the trust rule names `people.py`, `cd.user_id` and every stage that uses the check.

**Rationale:** one rule for who CD is, which holds for a private organization member and can be narrowed to one
person, instead of a role list the workflow token misreads.

---

## 2026-12-12: The factory imported from the incubator (d0fcca2..14576f0): this release's fixes handed back

**Origin:** The incubator took z-sdlc's factory changes since its #156 in its PR #157, merged by CD.

**What happened:**
- `--to-incubator` wrote z-sdlc's 11 newer files into the incubator, along with its re-rendered `factory-plan.yml`.
  These are bundle code, tests and `factory.md`, from the 2026-12-11 and 2026-12-12 entries above.
- Its render check, workflow policy and 1161 factory tests passed locally.
- CI's workflow policy job, which runs those tests, hit its 5-minute limit. It had been doing so on the incubator's
  `main` since #156. The PR gave the job 15 minutes, and every check passed.

**Changes made:**

1. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` moves to the incubator's merge of #157,
   `14576f0`. Every bundle file is in sync, and no bundle code or seed changed.

**Rationale:** The incubator's next factory change builds on these fixes instead of reading them as conflicts.

---

## 2026-12-12: The IDs an agent writes are matched whole

**Origin:** The same trailing line-break check as the entry below, on the values an agent writes. CD's go,
2026-12-12.

**What happened:**
- The publish guard checked a document result's deliverable ID and an execution's gate ID with `match` on patterns
  ending in `$`, so `D15` or `G1` followed by a line break passed.
- A follow-up's ID was already safe: it must also equal `F<n>`.

**Changes made:**

1. **`bundles/factory/tree/implement_guard.py`:** `fullmatch` for `DELIVERABLE`, `GATE_ID` and `FOLLOW_UP_ID`.
2. **`bundles/factory/tree/tests/test_implement_guard.py`:** a deliverable and a gate ID ending in a line break are
   refused. Both fail on the old code.

**Project action:** None.

**Rationale:** Patch: stricter checks within the existing contract. No `[contract-change]`.

---

## 2026-12-12: Each services.json value and shown path is matched whole

**Origin:** Found while fixing `services.py`'s `prefix` (the 2026-12-11 entry). CD's go, 2026-12-12.

**What happened:**
- `services.py` checked a service's `name`, `tools`, `domains` and MCP `url` with patterns ending in `$`, through
  `match`. `$` also matches before a final line break, so each value passed with one.
- The guard's `SAFE_PATH` did the same for a path it shows, which then rendered as a code span holding the break.
- `services.json` is CODEOWNERS-reviewed, so the risk was small.

**Changes made:**

1. **`bundles/factory/tree/services.py`:** `fullmatch` for `name`, `tools`, `domains` and `url`.
2. **`bundles/factory/tree/implement_guard.py`:**
   - `SAFE_PATH.fullmatch` for a document result's path and for a shown path;
   - a shown path ending in a line break is shown as text, with the break as `[U+000A]`;
   - a document path ending in a line break was already refused, since it doesn't end in `.md`.
3. **Tests:**
   - `test_services.py` gains `WholeValues`;
   - `test_implement_guard.py`'s odd-path test gains a final line break;
   - each fails on the old code.

**Project action:** None, unless a project's `services.json` has a value ending in a line break, which it now
refuses.

**Rationale:** Patch: stricter checks within the existing contract. No `[contract-change]`.

---

## 2026-12-12: In a script, only an addition can be marked

**Origin:** A project's factory report (runbook § 3.5): `project-section-markers.md` gives no target for a `replaces`
mark in a Python file, so its stopgaps in the factory's code had nothing to name. CD's go, 2026-12-12, to write
down how scripts are handled rather than design a grammar for them.

**What happened:**
- § Target Grammar names Markdown headings and YAML keys only.
- `sdlc-migrate` §2.1 keeps every addition block in a file it copies directly, after the upstream line it followed.
  That includes a bundle's scripts and a skill's `scripts/`, whose `#` comments take the same mark lines as YAML.
- But a replacement or removal in a script has no target short of the whole file. Neither the markers doc nor
  `sdlc-migrate` said what a project's change to upstream's lines there is, and migrate named only frontmatter as
  unmarkable.

**Changes made:**

1. **`process/project-section-markers.md`:**
   - § When Markers Are Needed gains two rows:
     - a bundle's scripts and a skill's scripts take marks only for an addition, and a change to upstream's lines
       is drift;
     - a bundle's seeds are the project's, and migration never touches them.
   - § What Markers Can't Hold adds a change to upstream's lines in a script. It's drift, decided at the drift gate.
     A change every project needs goes upstream, and one a single project wants is a setting, or a request upstream
     for one.
   - Rule 8 names a script that comments with `#` beside YAML.
2. **`skills/sdlc-migrate/SKILL.md`:**
   - §1.2a's drift gate and §2.1c's unmarkable customizations name a script's upstream lines beside frontmatter,
     and offer re-applying the change by hand instead of a mark.
   - §2.0a's tree bullet says only an addition can be marked in a tree script.

**Project action:** A project that changed upstream's lines in a bundle's script finds that file is drift at the next
migration. It takes upstream's copy where upstream now has the fix; otherwise it keeps or re-applies its change and
asks upstream for the fix or a setting.

**Rationale:** Patch: it settles what the rules left unsaid, with no new contract. Workflow templates, which are
YAML with the renderer's placeholders, aren't covered here. No `[contract-change]`.

---

## 2026-12-12: The proxy's deadline drops the client, not the query

**Origin:** A project's report on its planning database (runbook § 3.5), with a test that showed it. CD's go,
2026-12-12, for the wording only: a database-side deadline isn't one for every project, so the bundle ships none.

**What happened:**
- D3 rule 3, `planning-services.sh`'s pgbouncer settings and `create_role.sql`'s header said pgbouncer's
  `query_timeout` cancels a query after 60 seconds, the deadline the role can't lift.
- It doesn't. pgbouncer 1.24.1 closes the server connection without a cancel request, and the query runs on in
  Postgres: the project's test found a `pg_sleep(60)` and a cross-join count still active after the proxy dropped
  them. Only the database side ends one, through `client_connection_check_interval`, which the role can `SET` away.
- So no deadline the role can't lift bounds a query's time. What bounds its load is the role's connection limit,
  since a dropped query keeps its connection while it runs, and `temp_file_limit`.

**Changes made:**

1. **`process/factory.md`:**
   - D3 rule 3's deadline bullet says what the proxy's deadlines do and don't, what ends a query on the database
     side, and what bounds its load.
   - D3's Costs line on load says a dropped query runs on.
   - § After migrating gains "The planning login's files". A release that changes `planning_reader.py`'s generated
     text has a project rerun `update` and commit the files, since its CI's `check` reports them stale. The database
     needs the new `create_role.sql` only when its statements changed.
2. **`bundles/factory/tree/planning-services.sh`:** the pgbouncer settings' comment.
3. **`bundles/factory/tree/planning_reader.py`:** `create_role.sql`'s settings comment. Its statements are unchanged.

**Project action:** A project with a planning login reruns `planning_reader.py update` and commits the regenerated
`create_role.sql`, where one comment changed, through a PR CD reviews. Its CI's `check` reports the file stale until
then. The database needs nothing.

**Rationale:** Patch: documentation and a generated comment. A project reading the old words believed a runaway query
ended at 60 seconds. No `[contract-change]`.

---

## 2026-12-12: A plan that releases can be revised

**Origin:** Found while fixing the 2026-12-11 entry's guards. CD's go, 2026-12-12.

**What happened:**
- **A revision of a plan with a release gate was always refused.**
  - A plan run's publish reads factory.json's `release.branch` and checks the plan's gates against it.
  - `revise_doc_guard.py` passed no release branch, so every release gate read as "this project's production
    doesn't follow a release branch".
  - So CD's first request for changes on such a plan ended the revision with nothing pushed.
- **A revised plan's PR lost its release line.** The guard never read the plan's Release section, so the
  re-rendered description dropped "This plan releases", which CD approves the plan by.

**Changes made:**

1. **`bundles/factory/tree/revise_doc_guard.py`:** a plan's gates and Release section are read as a plan run's
   publish reads them: `read_release_branch()` for `plan_gate_lines`, and `release_line` for the PR body. A plan
   with either in a project without a release branch is refused at revision as it is at publish.
2. **`bundles/factory/tree/tests/test_revise_doc_guard.py`:** the guard can run in the test's own process with a
   factory.json it writes (`run_with_settings`). New: a revised plan with a release gate, then with a Release
   section, each accepted with a release branch, rendered, and refused without one. It fails on the old code.

**Rationale:** Patch: a fix, with no new setting or contract. No `[contract-change]`.

---

## 2026-12-11: What a project's first real factory runs refused: spaced and bracketed file names, Next ID's other forms, a hyphenated scheme, the PR's own words

**Origin:** A project's first real factory runs on the bundle at v3.3.0 (runbook § 3.5). CD's go for each, 2026-12-11.
Its report on the planning database's deadline on an MCP route isn't here: CD's call, 2026-12-12, is that a
database-side deadline isn't one for every project, so it stays the project's own.

**What happened:**
- **The publish guard refused a brief naming an ordinary file.** `brief.files` paths had to match `SAFE_PATH`,
  which has no space and none of `& ( ) [ ] ~`. That refuses an Obsidian wiki page named with spaces, a Next.js route
  folder (`app/(group)/[id]/page.tsx`) and iOS asset variants. The project's rules make an agent list the wiki pages
  it updates, so every such run was lost at publish.
- **The plan stage's claim step ended with exit 1 and no message.**
  - It read the catalog's `**Next ID:** D74` form only, under `set -o pipefail`, so `grep` finding nothing ended
    the step before its fallback.
  - The SDLC skills and `sdlc-initialize` write `Next ID: **D74**`, so every catalog z-sdlc seeded failed it.
  - The rows `grep` failed the same way on a catalog with no rows yet.
- **`services.py` refused Sentry's scheme.** Sentry's hosted MCP takes an API token as
  `Authorization: Sentry-Bearer <token>`. `prefix` allowed letters only, and `re.match` with `$` also passed a
  trailing line break.
- **Every factory PR said "What changes for users".** It's a literal in the guard; a project whose PR template uses
  its own word couldn't change it.
- **Also seen:**
  - **The footer said the factory "doesn't revise PRs yet".** `factory-revise-trigger` revises code, spec and plan
    PRs, so the PR told CD the opposite of how to ask for changes.
  - **A changed file named with spaces counted as several.** The guard counted changed files with
    `git diff --name-only … .split()`, and so did `revise_doc_guard.py`, twice.
  - **"Shorten the brief" couldn't fill the services' slots.** That step loaded the MCP config, which names the
    services' `${FACTORY_SVC_n}`, without them in its env.

**Changes made:**

1. **`bundles/factory/tree/implement_guard.py`:**
   - `BRIEF_PATH`, for `brief.files` only:
     - each segment is `[A-Za-z0-9_.@+~&()\[\]-]+` with single spaces inside;
     - it refuses backticks, line breaks, leading, trailing or doubled spaces, and `.` and `..` segments;
     - the reading list renders each path inside one code span;
     - `SAFE_PATH` still guards a document result's path and the changed-files list.
   - `review.user_changes_heading`:
     - `focus_rules` accepts the key;
     - `user_changes_heading()` checks it: one plain line of 2 to 60 letters, digits, single spaces and plain
       punctuation;
     - `pr_body` renders it, and a publish that can't read it uses the default (`publish_user_changes_heading`).
   - The footer:
     - it says how to ask for a revision (a review requesting changes, or a comment and `factory:revise`);
     - a split's PR and a comparison run's (`COMPARE`), which the trigger doesn't revise, say it doesn't revise them.
   - The changed-file count reads `git diff -z`.
2. **`bundles/factory/tree/revise_doc_guard.py`:** both of its path lists read `-z`, and it renders the project's
   heading.
3. **`bundles/factory/tree/services.py`:**
   - `prefix` is a scheme word, with hyphens inside it, then one optional space (`fullmatch`, 20 characters at most);
   - a lone space, a trailing hyphen and a line break are refused.
4. **`bundles/factory/tree/templates/factory-plan.yml`:**
   - The claim step:
     - it reads the Next ID line in any formatting, with only markup before it on its line, so a comment that
       mentions the line doesn't count;
     - neither `grep` finding nothing ends the step;
     - a catalog with no Next ID line gets a warning, and the rows and reservations still set the floor.
   - "Shorten the brief" runs with no MCP servers (`--strict-mcp-config` alone), since rewriting the brief needs
     none.
5. **`bundles/factory/seed/factory.json`:** `review.user_changes_heading` with the default, and the `review` `_doc`
   says what it's for.
6. **`.claude/skills/zsdlc-import-factory/import.json`:** `review.user_changes_heading` is an optional setting.
7. **`process/factory.md`:**
   - the reservation line names the Next ID forms;
   - D3 rule 4 names the MCP scheme;
   - § Where to look gains "The PR's own words".
8. **Tests:**
   - `test_implement_guard.py`: the paths, rendering, heading, footer, spaced-name count and comparison-run cases,
     and a bracketed route folder read literally by a line rule;
   - `test_revise_doc_guard.py`: the spaced-name count;
   - `test_services.py`: `Prefix`;
   - `test_plan_workflow.py`, new: it runs the claim step with a stand-in `gh` over every Next ID form, a comment
     naming the line, no rows and no line. It also checks that every step loading the services' MCP config holds
     their slots.
   - Each of the new tests fails on the old code.

**Project action:**
- A project that patched any of these (`PROJECT-SECTION` stopgaps in `implement_guard.py`, `services.py` or its
  catalog's Next ID form) drops its patch at the migration that brings this.
- A project whose PR template renames "What changes for users" sets `review.user_changes_heading` to the same words.

**Rationale:** Minor: a new optional setting (`review.user_changes_heading`); the rest are fixes. Each refusal cost a
whole agent run, and the claim step's refused every catalog the framework itself seeds. No `[contract-change]`.

---

## 2026-12-08: The factory imported from the incubator (00e091a..d0fcca2): v2.9.7 to v3.3.0 and master handed back

**Origin:** The incubator took z-sdlc's factory changes since v2.9.6 in its PR #156, merged with CD's admin bypass
on CD's request.

**What happened:** z-sdlc had run ahead of the incubator by 54 files: bundle code, the three stage skills,
`factory.md` and the runbook. `--to-incubator` wrote them into the incubator, whose render check, workflow policy
and factory tests passed. Taking the release also surfaced a gap: the incubator's CODEOWNERS didn't own 25 of the
build files the guard lists for its stack (the `.env` files, `eslint-suppressions.json`, `vitest.projects.*`,
`next.config.*` and every package manager's lockfiles and configs). Its CODEOWNERS test, written before the seed's,
kept its own copy of the list, so it never learned the names added since v2.9.7. The PR added the lines and pointed
the test at `profile_build_files`, as the seed's test already does. That is § After migrating's CODEOWNERS item doing
its job.

**Changes made:**

1. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` moves to the incubator's merge of #156,
   `d0fcca2`. Every bundle file is in sync, and no bundle code or seed changed. The incubator's own CODEOWNERS
   test changed, and the bundle's seed needs nothing: it already reads the guard's list. The proof passed in
   the incubator and in an empty project.

**Rationale:** The factory's next change (acting on every reply from CD) starts in the incubator, and it touches
files z-sdlc had changed. Without the handback, every such edit would read as a conflict on import.

---

## 2026-12-08: A restarted plan run publishes from the base its work sits on

**Origin:** A project that installed the factory bundle: a planning run restarted by CD's reply finished its plan, and
publish refused it. CD's go to send the fix upstream, 2026-12-08; z-sdlc's review added the check that holds the
measured base to main, the restart prompt's rebase line and the merge test, with CD's go to merge.

**What happened:** A restart checks the earlier run's saved commits out on that run's base, and the prompt says main
may have moved past it. Main had: the plan needed code merged since, so the agent rebased its work onto the main the
restart had checked out. The package step still bundled "commits since the restored base", which now included main's
own merges, and the publish guard, checking from that base, refused the merges. The plan itself was clean: the same
guard accepted it from main. The "lost" step has the same gap: it saves the work tree from the restored base, so a
restart after that kill would refuse to restore it.

**Changes made:**

1. **`bundles/factory/tree/resume_state.py`:** a `base <base> <main>` command prints the base the agent's commits sit
   on: main when HEAD is on it and it is newer than the restored base, otherwise the restored base. Only those two
   can come out, both recorded before the agent ran.
2. **`bundles/factory/tree/templates/factory-plan.yml`:**
   - prepare outputs the main it checked out;
   - the package step measures the base after `quiesce` (so after `git_guard.sh`), bundles and saves from it, and
     outputs it; the job's `base` output, which publish checks out and guards from, is the measured one;
   - the "lost" step saves from the measured base too;
   - both steps take the measured base only when it is this run's main, not any commit the script prints: publish
     runs its guard from that base with the writer's credentials, so the workflow itself says what may reach it;
   - a restored run's prompt says to build on the newer main by rebasing onto it, never by merging it in, since the
     publish guard refuses a merge commit whichever base it checks from.
3. **`bundles/factory/tree/tests/test_resume_state.py`:** `WorkBase`: work left on the restored base keeps it; work
   rebased onto main is measured from main, publish's guard takes it from there and refuses it from the restored base;
   such work saves for a restore that takes it; work with main merged in is measured from main and still refused from
   either base; a fresh run and a HEAD off main keep the base; bad input prints none.

**Rationale:** Patch: a fix within the existing resume contract. The base was a remembered value that could go stale;
the work's own history says which base it sits on, so it is measured when the work is packed. No `[contract-change]`.

---

## 2026-12-07: A first install's environments before its merge, and a 4 GB heap for every Vite build

**Origin:** A project installing the factory, on its first install (runbook § 3.3) and in its own CI. CD's go for both,
2026-12-07.

**What happened:**
- **A first install couldn't follow both orders.** Runbook § 3.3 item 7 says the environments must exist before the
  workflows that name them, since a run naming a missing environment creates it unprotected. But
  `bootstrap.py --apply` applied nothing while `factory.json` held the seed's placeholders. One of those, the image's
  digest, only exists after `factory-image` runs, and that run needs the workflows on the default branch. The project
  created its two environments by hand, with the script's own two API calls, before merging.
- **A Vite build ran out of Node's heap.** The project's front end died in `vite build` on a GitHub-hosted runner, at
  about 2 GB with source maps on. That is Node's default there: a share of the memory it sees. Its CI now sets
  `NODE_OPTIONS=--max-old-space-size=4096`. `django-node`'s verify ran the same build with the default heap, as did
  `python-node`'s and `dotnet-node`'s; `node-firebase`'s already set 4096.

**Changes made:**

1. **`bundles/factory/tree/bootstrap.py`:**
   - while the placeholders stand, `--apply` still creates the labels and the environments;
   - it holds back only the runner-group entries, which would let the workflows run jobs on the runners with someone
     else's App or image, and says so ("runner groups not applied");
   - its docstring gives a first install's two runs.
2. **`bundles/factory/tree/tests/test_bootstrap.py`:** the placeholder test becomes
   `test_the_seeds_placeholders_hold_back_only_the_runner_groups`:
   - the first run creates the labels and environments and writes nothing to a runner group;
   - once the settings are filled, a second run writes only the runner-group entries.
3. **`process/factory.md` Enablement:**
   - the lead says what `--apply` does with placeholders;
   - step 3 runs step 6's first run before its merge;
   - step 6 gives a first install's two runs, and why each waits where it does.
4. **`process/factory-runbook.md` § 3.3:**
   - item 2 starts with step 6's first run, from the install's branch before its PR merges, which exits 1; the
     merge waits until its environment rows read `created` or `ok` and none reads `failed`;
   - item 3 is the second run, once the App, image and echo settings are filled;
   - item 7 points to item 2's run;
   - no item is renumbered.
5. **`bundles/factory/tree/profiles/{django-node,python-node,dotnet-node}/verify`:**
   - `vite build` runs with `NODE_OPTIONS=--max-old-space-size=4096`, as `node-firebase`'s does, with a comment on why;
   - the heap is a limit, not a reservation, but three such builds at once on the strict tier can now pass its shared
     slice cap (`STRICT_MEMORY_MAX`, 10G by default) together, as `node-firebase`'s already could. The kernel then
     kills one, which fails that job as Node's own heap error would;
   - `next build` keeps Node's default.
6. **`bundles/factory/seed/factory.json`:** the `_doc` said `bootstrap.py` applies nothing until the placeholders are
   filled; it now says only the runner-group entries wait.
7. **`bundles/factory/tree/tests/test_django_node.py`, `tests/test_agent_job.py`:** the printed commands include the
   heap setting. They fail on the old scripts.

**Project action:**
- None for the heap: the import brings the new verify.
- A project already installed has its environments; its next `bootstrap.py` run reports as before.

**Rationale:** Patch: both fix existing steps.
- The environments only protect, so creating them early costs nothing, and holding them back made a first install
  either break the runbook's order or create them by hand.
- A project can't raise the heap itself, because verify calls `vite build` directly, not through the project's
  scripts.

---

## 2026-12-07: Every ESLint config name in the owned samples, and no project section fenced into CLAUDE.md's SDLC region

**Origin:** Reviewers of a project migrating to v3.3.0: its security reviewer (ESLint's config lookup, read in ESLint's
source through Context7) and its compliance auditor (its `CLAUDE.md`). CD's go for both, without a release, 2026-12-07.

**What happened:**
- **The guard's Node samples named two of ESLint's six config files** (`eslint.config.js`, `.mjs`; not `.cjs`, `.ts`,
  `.mts`, `.cts`). The factory's checks already knew all six, but a project whose CODEOWNERS listed names one by one
  passed its seeded test with four unowned. ESLint 10 obeys the config nearest each linted file, so an unowned one in
  a subfolder would govern lint there.
- **`sdlc-migrate` §2.1e fences the SDLC sections of `CLAUDE.md` from the first to the last.** A project's own section
  between two of them ended up inside the fence, and read as a deviation at every later migration. CD moved that
  project's sections out by hand.

**Changes made:**

1. **`bundles/factory/tree/implement_guard.py`:** `NODE_BUILD_FILES` samples all six `eslint.config.*` names.
2. **`process/factory.md` § Stack Profiles:** the Node bullet says every `eslint.config.*` name is owned at any depth,
   and why.
3. **`skills/sdlc-migrate/SKILL.md` §2.1e:**
   - before writing `SDLC-START` and `SDLC-END`, migration asks CD about each project section between SDLC sections:
     move it outside the region, or keep it inside as a `PROJECT-SECTION` addition;
   - a project section an earlier migration already fenced in gets the same question, not a deviation.

**Project action:** a project whose CODEOWNERS lists ESLint config names one by one adds the other four, or
`eslint.config.*`, when its seeded CODEOWNERS test names them.

**Rationale:** Patch: both strengthen existing contracts. No `[contract-change]`.

---

## 2026-12-06: `/eli5` explains in plain words through one everyday comparison, and draws on request

**Origin:** CD, 2026-12-06, after a session explained the factory's `sys.path` names guard. Three precise paragraphs
didn't land; one comparison did: Python is a cook who takes the first jar labelled "salt", the project's own shelf is
checked first, so no new jar on that shelf may copy a pantry label. CD: default to that kind of comparison, offer a
visual or make one when asked, and model the visual on the community `eli5` plugin's look. Sessions read as jargony
at the end of a day of screens.

**What happened:** `sdlc-explain` always built an HTML explainer, even where five plain bullets would do, and drew in
the framework's design-system tokens rather than the picture-book look CD picked.

**Changes made:**

1. **`skills/sdlc-explain/SKILL.md`:**
   - words first: step 4 picks one everyday comparison in which each part, the problem and the fix all have a
     counterpart; step 5 says it in a few bullets under 150 words, maps the real names, and ends by offering the
     picture;
   - the HTML picture (steps 6–8) is built only when CD asks ("draw it", `--picture`, or yes to the offer), drawing
     the same comparison's characters;
   - validation, red flags and integration follow the change. The words-per-page budget now counts the title and lead.
2. **`skills/sdlc-explain/references/picture-style.md`** (new): the eli5 picture-book style, taken from the look
   Claude gives the community plugin. A big question for the title, a short lead, numbered steps with one-line
   headings and captions, white cards of line art, one indigo accent, system parts drawn as characters (a robot, a
   notebook, a browser window) with the real names small beneath them, and arrows whose style says how things talk.
3. **`process/html-rendering.md`:** the explainer is words first with the picture on request; explainers draw in the
   picture-book style, and exploration artifacts keep the design system; the post-skill offer delivers the words,
   and the picture if CD asks, before any approval.
4. **`CLAUDE-SDLC.md`, `process/commands.md`, and the post-write offers** in `sdlc-plan`, `sdlc-lite-plan`,
   `sdlc-execute`, `sdlc-lite-execute`, `sdlc-idea`, `sdlc-handoff`, `sdlc-audit`, `sdlc-create-reference-doc`,
   `sdlc-debug-incident`, `sdlc-review-code` and `sdlc-walkthru`: the offer is "an explainer: plain words through one
   everyday comparison, and a picture if CD asks", no longer "an HTML explainer".
5. **`skeleton/manifest.json`:** the new reference file.

**Rationale:** Minor: a new default mode of an existing command. No `[contract-change]`: the knowledge-layer phrases
are unchanged.

---

## 2026-12-06: Checkpoints on a default branch that takes only pull requests

**Origin:** CD's answer for a project whose default branch takes changes only through pull requests: every session
works on its own branch, and its checkpoint commits land with its pull request. CD's go for the doc, 2026-12-06.

**What happened:** a checkpoint pushes its artifact commit before it comments, so the comment's SHA-pinned link
resolves. `github-checkpoints.md` never mentioned a protected default branch. There every checkpoint push is refused,
the rebase-and-retry changes nothing, and each checkpoint fails through with a degraded link. A squash or rebase
merge, or a rewritten branch, would also strand the commits earlier links pinned.

**Changes made:**

1. **`process/github-checkpoints.md` § Commit Conventions:** a new subsection, A default branch that takes only pull
   requests:
   - every session works on its own branch;
   - its pull request merges with a merge commit, never a squash or a rebase;
   - a branch is never rewritten once a checkpoint has linked one of its commits;
   - CP-10 waits for the merge.
   § Failure Classes says a rule-refused push takes the non-fast-forward path and fails through.
2. **`skills/sdlc-manage-github/SKILL.md` Recipe 5:** a session branch's first push sets its upstream
   (`git push -u origin HEAD`), and checkpoints push to the session's branch, never a protected default branch.

**Rationale:** Patch: it covers a repository setting the existing contract didn't name. No `[contract-change]`.

---

## 2026-12-06: The `django-node` stack profile, per-project command limits, the `sys.path` names guard, and new owned files in every profile

**Origin:** A Django project installing the factory, whose stack no profile fit. CD's decision there: build the new
profile in the project and surface it upstream for review. z-sdlc reviewed it, reworked it into a form for every
project, and handed that back through seven rounds of the project's reviewers (security, build, code and
architecture), who proved it in the job image. CD's decisions along the way: per-project limits, a rule in place of
packaging a killed run, a names check an agent can't skip, smoke proving the raised ceiling, and the rare-path fixes
before the first run. CD's go: "have z-sdlc make the changes" (2026-12-06). Then CD, the same day: turn the names
check on for `python-node` too, own `next.config.*` and `eslint-suppressions.json` in every profile, accept the
sentence on files a config names, and add a runbook step for a default branch whose checks fail.

**What happened:**
- **No profile fit the stack:**
  - a Django project tested with `manage.py test` and its own runner, under a test settings module;
  - Postgres with pgvector;
  - two pnpm Node roots, one of them Next.js;
  - a serial suite of about 55 minutes.
- **The suite can't run inside an agent job as things stood:** Claude Code holds every Bash call to 10 minutes, and
  a call still running at the step's limit is killed with the run, losing its commits.
- **`manage.py` puts the project's directory first on `sys.path`,** which the other Python profiles avoid. A module
  there named like a standard-library or installed one replaces it for the whole run. Python 3.10 has no
  `PYTHONSAFEPATH`.
- **`python-node` has a later form of the same gap:** pytest-django puts `manage.py`'s directory first when it loads
  (`django_find_project`, on by default; `sys.path.insert(0, ...)` in its 4.14 source), before the tests import the
  project, though `PYTHONSAFEPATH=1` keeps it off at start.
- **`next.config.*` runs code at every Next.js build,** a deploy target's included, and was owned only in `django-node`.
- **ESLint 9.24+ applies `eslint-suppressions.json` from its working directory whenever it exists** (read in ESLint
  9.38's `lib/cli.js`), silencing every error it lists. No profile owned it, so a factory commit could plant one and
  pass verify's eslint and CI's.
- **A project whose checks already fail on its default branch** fails every run at the green baseline, and the
  runbook had no step for it. The project this profile was built for began with 131 failing Django tests and 314
  eslint errors, and fixed them before its first run.

**Changes made:**

1. **`bundles/factory/tree/profiles/django-node/`** (new): `Dockerfile` (Python 3.10, Node 22 with a 22.22.2 floor,
   pnpm 10.33.0, Postgres 18 with pgvector in template1's `extensions` schema, Redis with 16 databases, a
   sha256-pinned mkcert), `install.sh`, `test-services.sh` (python-uv-node's, with the seven names a Django test
   settings module reads), `with-test-services`, `services`, `record` (every top-level pnpm root, its config pins and
   checks) and `verify`:
   - `django`: serial `manage.py test --settings=<stack.test_settings>`, with labels; every run is capped to end
     before the job's deadline and inside the Bash ceiling, and refused below its floor;
   - `migrations`: `check`, `migrate` on every alias and `makemigrations --check --dry-run`, on fresh databases;
   - one area per Node root: eslint, `tsc --noEmit`, vitest and the build, Vite or `next build`, the latter with
     placeholder values for the names the root's `.env.example` lists;
   - `probe`.
2. **`bundles/factory/tree/python_names.py`** (new): the names a profile's Python directory must not take, recorded
   in the job's image after `install.sh` and before the agent:
   - the standard library;
   - every name an installed distribution claims, read from `top_level.txt`, RECORD as strict CSV, or an egg-info
     install's `SOURCES.txt`, the same on any Python;
   - the installed namespace packages;
   - the directory's own names at the base.
   Also the one refusal rule; `check`, verify's early look; and `applies`, which prints `yes` or `no`.
   `PROFILES = ("django-node", "python-node")` is the one list.
3. **`bundles/factory/tree/implement_guard.py`:**
   - `check_shadowing` refuses, in implement, execute and revise, a commit that adds a recorded name to the Python
     directory, using the file the job hands over beside the bundle; with no file, a commit there is refused;
   - `PROFILE_BUILD_FILES` gains `django-node`: python-node's files plus `manage.py`;
   - `NODE_BUILD_FILES` gains `next.config.js`, `.mjs` and `.ts`, and `eslint-suppressions.json`, in every profile;
   - the refusal names "the test runner", which covers both profiles.
4. **`bundles/factory/tree/agent_job.sh`:**
   - `workspace [<minutes>]` writes `ceiling=` (from `limits.command_minutes`, else 600000) and, given the agent
     step's minutes, `deadline=` to every `verify.conf`, plus `test_settings=` and `suite_minutes=` when
     `stack.test_settings` and `stack.suite_minutes` are set;
   - it sets `BASH_MAX_TIMEOUT_MS` for the agent step through `GITHUB_ENV`, after `install.sh`;
   - it records the Python names for a profile `applies` says yes to, and stops on any other answer;
   - `bundle` puts the names beside the bundle.
5. **`bundles/factory/tree/templates/`:**
   - **implement and revise:** `FACTORY_COMMAND_MINUTES: "%{limits.command_minutes?}"`, `workspace "$AGENT_MINUTES"`,
     the bundle's directory uploaded (bundle and names), and the time budget's clause on long commands;
   - **smoke's `implement-tools`:** the same variable and `workspace 10`. When the limit is 12 or more, a
     `Ceiling probe` runs one 10.5-minute call with a 12-minute timeout, and `Assert the ceiling held` checks it with
     the new `ceiling_check.py`, together with `verify.conf`'s `ceiling=` and `deadline=`. The job's limit goes from
     30 to 45 minutes.
6. **`bundles/factory/seed/factory.json`:** `limits.command_minutes: 10`; the `stack` doc names `test_settings` and
   `suite_minutes`.
7. **`bundles/factory/tree/profiles/python-node/verify`:** its `python` and `probe` areas run `python_names.py check`
   first.
8. **Tests:**
   - new: `test_django_node.py`, `test_python_names.py` and `test_ceiling_check.py`;
   - extended: `test_agent_job.py` and `test_implement_guard.py`.
   Each fixed bug's test was shown to fail on the code before it, the 3.10-only ones on Python 3.10.
9. **`process/factory.md`:**
   - § Stack Profiles: the `django-node` row, `verify.conf`'s new lines and the ceiling probe, the `sys.path` check
     for both profiles (and `python-node`'s row), the `django-node` CODEOWNERS bullet, `next.config.*` and
     `eslint-suppressions.json` in the Node list, and a sentence saying a file a code-owned config names or imports (a Vitest setup file, a module
     `vite.config.*` imports) needs no profile rule: it runs because the config names it, and changes only in a
     reviewed diff;
   - § After migrating: the Bash ceiling.
10. **`process/factory-runbook.md`:**
   - § 2 item 10: the default branch passes the profile's checks before the first real issue; failures are fixed,
     or a part left out by CD's decision, never hidden behind a known-failures list, an `xfail` or a suppressions file;
   - § 3.2: `stack.test_settings`, `stack.suite_minutes` and `limits.command_minutes`;
   - § 3.5: timing the suite on the runner host, and checking the first real full run against it;
   - § 4.1: how a profile opts in to the names check, and why `python-node` is opted in.
11. **`process/headless-mode.md`:** a single long command counts against the time budget. Give it a timeout that
    ends before the margin, and don't start one that can't finish.
12. **`.claude/skills/zsdlc-import-factory/`:** `import.json` lists `limits.command_minutes` as an optional seed
    setting, which the incubator may leave out; the proof's CODEOWNERS owns `next.config.*` and
    `eslint-suppressions.json`.

**Project action:**
- **Every project:** its seeded CODEOWNERS test fails until CODEOWNERS owns `next.config.*` and
  `eslint-suppressions.json` (§ After migrating, What CODEOWNERS must cover). Its `verify.conf` gains `ceiling=`, and its implement and revise artifacts hold a directory,
  with the bundle at the same path as before.
- **A `python-node` project:** its jobs record the Python names, and the publish guard refuses a commit that adds a
  top-level module to the Django project's directory named like a standard-library or installed one. Its existing
  modules are never refused.
- **`limits.command_minutes` is a seed setting,** so the migration doesn't add it (§ After migrating, A seed change).
  Without it the ceiling stays Claude Code's 10 minutes.
- **A project that raises it to 12 or more runs `factory-smoke`,** whose `Ceiling probe` must pass first.

**Rationale:** Minor. It adds a profile and new `factory.json` settings that projects write into their own files
(`limits.command_minutes`, `stack.test_settings`, `stack.suite_minutes`), all optional with defaults. The one change
every project acts on is CODEOWNERS lines for `next.config.*` and `eslint-suppressions.json`, a strengthening within
the existing CODEOWNERS contract. No `[contract-change]`.

---

## 2026-12-02: Every profile owns every package manager's lockfiles and configs

**Origin:** A project's factory security review, while it migrated to v3.2.0. CD's go for v3.2.1 (2026-12-02).

**What happened:**
- **Each profile owned only its own manager's files:** npm's for `python-node`, pnpm's for the others.
- **Deploy targets don't care which manager the project uses.** Vercel and Google's Cloud Functions buildpack choose the installer from whichever lockfile they find; the review read both vendors' sources.
- **So a planted lockfile was unowned.** A project whose CODEOWNERS follows the guard's samples left `yarn.lock`, `bun.lock` and the rest unowned. A factory commit could add one and change what a production build installs.
- **npm's own `npm-shrinkwrap.json` was missing too.** `npm ci` reads it before `package-lock.json`, so a planted one also changes the factory's own install for `python-node`, which runs outside the sandbox.

**Changes made:**

1. **`bundles/factory/tree/implement_guard.py`:**
   - `PACKAGE_MANAGER_FILES` is every manager's files: npm (`package-lock.json`, `npm-shrinkwrap.json`), pnpm (as before), yarn (`yarn.lock`, `.yarnrc`, `.yarnrc.yml`, `.yarnclean`, a `.yarn/` sample, and its Plug'n'Play files, `.pnp.cjs` and `.pnp.loader.mjs`), bun (`bun.lock`, `bun.lockb`, `bunfig.toml`) and vlt (`vlt-lock.json`, `vlt.json`);
   - every profile's samples include it.
   - **Tests:** every profile owns each of them, and the CODEOWNERS globs cover them. A pnpm profile owning `package-lock.json` was asserted absent before; it is now asserted present.
2. **`process/factory.md` § Stack Profiles:**
   - a bullet for every package manager's files, in every profile, with the reason, and each profile's bullet points to it;
   - a project that deploys through such a target owns that target's config (`vercel.json`);
   - a yarn release or plugin kept outside `.yarn/` needs its own line;
   - `patches/` may be anchored under `stack.node` where a Python package has that name.
3. **`knowledge/architecture/security-review-taxonomy.yaml`:**
   - `load_on_presence`'s Node example names every manager's files;
   - `root_only_search` gains the deploy targets' choice of installer by lockfile.
4. **`.claude/skills/zsdlc-import-factory/scripts/import_factory.py`:** the proof's CODEOWNERS owns the new names.

**Project action:** every project's seeded CODEOWNERS test fails until CODEOWNERS owns:
- `npm-shrinkwrap.json`, `yarn.lock`, `.yarnrc`, `.yarnrc.yml`, `.yarnclean`, `.yarn/`, `.pnp.*`, `bun.lock`, `bun.lockb`, `bunfig.toml`, `vlt-lock.json` and `vlt.json`;
- for `python-node`, also pnpm's names, including `patches/`;
- for the pnpm profiles, also `package-lock.json`.

See `factory.md` § After migrating, What CODEOWNERS must cover. A test that keeps its own copied lists checks none of the new names: compare by hand.

**Rationale:** Patch. It strengthens a check within the existing CODEOWNERS contract. No `[contract-change]`.

---

## 2026-12-02: Severity reads likelihood from the path, rare-path findings go to CD together, and a diverging review loop stops

**Origin:**
- **The adapter session's review of its 0.7.5 migrate-recovery procedure,** which took 19 review rounds against a cap of three.
- **CD's decision,** relayed by that session and confirmed in this one (2026-12-02):
  - the severity reading and the stop rule;
  - rare-path findings as one batched question per round;
  - no list of states agreed up front;
  - a headless run lists rare-path findings and goes on.

**What happened:**
- **Rare chains were rated major.** Most of the later rounds' majors needed an unusual chain of events and lost no data. The scale already said major means "likely to manifest", but nothing said how to read likelihood.
- **Each fix added text with new edge cases,** so the loop didn't converge.
- **The cap's escalation offered no way out.** It offered only proceeding or a targeted check, with no sign of divergence and no "change the approach". Rounds past the cap ran outside the doc.

**Changes made:**

1. **`process/finding-classification.md`:**
   - **§ Severity Calibration:** likely means a normal workflow reaches it, its ordinary failures included. A finding only an unusual chain of events reaches is a rare-path finding, not major. Data loss, and a path an attacker could choose, stay at least major however rare. Each finding states the path that reaches it.
   - **New § Rare-Path Findings:** they are DECIDE, not FIX, and skip the minor batch pass. They go to CD in one question per round, the table sent first in a message of its own. One CD leaves is listed in Open Minor Findings, and so is one CD says to fix when no round is left to re-review the fix. A headless run lists them in its result.
2. **`process/review-fix-loop.md`:**
   - **Step A:** every reviewer states the sequence of events that reaches each finding.
   - **Step C's divergence check:** count the new critical and major findings that lie in what the previous fix added, leaving out ones carried over from the last round. A loop where most do, two rounds running, stops and escalates.
   - **Step C, routing:** rare-path findings go to CD together.
   - **Step D:** the fix diff is kept for the next round's check.
   - **§ Round Cap:** the escalation carries the divergence measure and offers changing the approach, proceeding, a targeted check or one more round. It defines changing the approach for each kind of review. A round CD grants past the cap is one more round: it escalates again if it leaves a critical or major finding open, and its divergence check decides the recommendation. A targeted check diffs from the last round's state.
   - **§ Exit Bar:** a headless run's listed rare-path findings count as resolved.
   - **§ Plan Review:** uses the check.
   - **Both mirrored blocks change:** items 2, 3, 4 and 7 of the code block; items 1, 2, 3, 4 and 7 of the plan block, whose item 3 sends a rare-path finding CD says to fix into the round's revision with `Scope change` marked, and whose item 4 keeps a copy of the plan file for the check. They are re-copied into `sdlc-execute`, `sdlc-lite-execute`, `sdlc-review-code`, `sdlc-create-reference-doc`, `sdlc-implement`, `sdlc-revise`, `sdlc-plan` and `sdlc-lite-plan`.
3. **`process/headless-mode.md`:**
   - rare-path findings join "Question the next step does not depend on";
   - a diverging loop stops `escalated`, with the measure.
4. **`CLAUDE-SDLC.md`:**
   - the direct-dispatch review line;
   - a § When to Escalate to a Plan bullet for a diverging loop.
5. **`process/external-review-gate.md` (the plan and diff payloads) and `templates/external-review.sh.template`:** the external reviewer's rubric reads likelihood the same way and asks for each finding's path.
6. **`templates/result_template.md` and `templates/sdlc_lite_result_template.md`:** Open Minor Findings can say `rare path, left by CD` or `rare path, to fix: no round left`.
7. **The skills:**
   - **`sdlc-review-code`:** its own severity lines, its Open Minor Findings values, and round 1's dispatch and Details format, which ask for each finding's path.
   - **`sdlc-execute` and `sdlc-lite-execute`:** a changed approach becomes a PLAN finding.
   - **`sdlc-implement`:** its headless line lists rare-path findings under `deferred`.
   - **`sdlc-revise`:** its headless line lists them in `findings` as `Rare path:` minors, within the summary's 400 characters. `revise.schema.json`'s `findings` description says so.

**Project action:** a project's own `external-review.sh`, copied from the template and never overwritten, gets the rubric's new sentences by hand.

**Rationale:** Minor: a new process convention. No `[contract-change]`: no knowledge-layer phrase changes. Inside the three-round cap, "two rounds running" first holds at round 3, which is the cap itself. So the divergence check mostly sets what the escalation recommends. Past the cap, each granted round is bounded on its own: it escalates again whenever a critical or major finding is left open.

---

## 2026-12-02: The factory runbook asks organization-wide questions once per organization

**Origin:** CD directive (2026-12-02). A new project's factory install should start from the earlier projects' answers.

**What happened:**
- **Every row of § 1, every time.** The runbook asked all 23 questions for every project, though about half have one answer for the whole organization: its identities, its review rules, its alarms.
- **Every project improved at the same time.** The seed gives each project the same improve schedule, and the improve job runs on the shared runners.

**Changes made:**

1. **`process/factory-runbook.md`:**
   - **§ 1:** a Scope column, and a rule. The first project in an organization asks every row and writes the organization-wide answers to the organization's record. Later projects show those answers once, for CD to confirm or change, then ask only the rest:
     - organization-wide rows: A1–A4, B2, B3, D4, E2–E4, and the policy parts of A5, C5 and C7;
     - per-project rows: B1, C1–C4, C6, D1–D3 and E1.

     A later project finds the organization's record where an earlier project's Enablement record names it, or asks CD once.
   - **§ 4.5:** the organization's record holds those answers too.
   - **§ 6:** a row for the improve schedule.
2. **`process/factory.md` Enablement step 2:** give `improve.cron` a time no other project in the organization uses, and list it in the organization's record.

**Rationale:** Minor: a new process convention, the organization's record of § 1's answers. No `[contract-change]`.

---

## 2026-12-02: Every pnpm profile owns pnpm's patches and .pnpmfile.mjs; the LFS limit, the implement prompt and the seed's configuration rule

**Origin:** Gaps found while the node-firebase profile was built. CD's go (2026-12-02).

**What happened:**
- **pnpm files nobody owned:**
  - pnpm applies the patch files `patchedDependencies` names at install, outside the sandbox (`patches/` by default);
  - pnpm 11 reads `.pnpmfile.mjs`;
  - only the new profile owned them.
- **LFS was undocumented.** No job checks out LFS content, and no image has `git-lfs`. The job moves commits as a `git bundle`, so an agent can't publish an LFS-tracked file correctly either way.
- **The implement prompt named one profile's services.** It said "Postgres or Redis", which fits `python-node` only.
- **The seed's "Configuration read" rule missed four extensions:** `.mts`, `.cts`, `.jsx` and `.cjs`.

**Changes made:**

1. **`bundles/factory/tree/implement_guard.py`:**
   - `PNPM_FILES` adds `.pnpmfile.mjs` and a `patches/` sample;
   - `node-firebase` uses that shared list instead of its own;
   - the test checks every pnpm profile.
2. **`process/factory.md`:**
   - **§ Stack Profiles, the Node bullet:** lists `.pnpmfile.mjs`, any pnpmfile a `pnpmfile` setting names, and the patch files. A patch outside `patches/` needs its own line.
   - **A new Git LFS paragraph.**
3. **`bundles/factory/tree/templates/factory-implement.yml`:** the prompt says "the profile's test services".
4. **`bundles/factory/seed/factory.json`:** the Configuration read rule adds `*.mts`, `*.cts`, `*.jsx` and `*.cjs`.
5. **`.claude/skills/zsdlc-import-factory/scripts/import_factory.py`:** the proof's CODEOWNERS owns the new names.

**Project action:**
- **A pnpm project** (`dotnet-node`, `python-uv-node`): the seeded CODEOWNERS test fails until CODEOWNERS owns `.pnpmfile.mjs` and `patches/`. See `factory.md` § After migrating, What CODEOWNERS must cover.
- **The seed change isn't applied,** since seeds are the project's. Copy the four globs into `factory.json`'s Configuration read rule.

**Rationale:** Patch. These strengthen checks and fix wording within existing contracts.

---

## 2026-12-02: python-uv-node's verify skipped the checks after one that read its input

**Origin:** Found while the node-firebase profile was built (the node-firebase entry below); CD's go to fix it in the same release.

**What happened:**
- **The bug:**
  - `python-uv-node`'s `verify` reads each area's commands in a `while read` loop, and every check ran with that loop's input as its own stdin;
  - a check that reads stdin took the lines of the checks after it, so they never ran;
  - verify then reported only the failures it had seen, and passed when the reading check passed.
- **The reproduction:** a check running `cat` left `python mcp` unrun and unreported.
- **The other profiles:** `python-node` and `dotnet-node` loop with `for`, so they don't have the bug.

**Changes made:**

1. **`bundles/factory/tree/profiles/python-uv-node/verify`:** each check runs with `< /dev/null`.
2. **`tests/test_agent_job.py`:** a `VerifyPythonUvNode` test where a ruff stand-in reads its input. Without the fix, the test fails, with `python mcp` skipped.

**Rationale:** Patch: a fix. An agent's run could pass `verify` with checks unrun. Projects on `python-uv-node` get the fix when they migrate.

---

## 2026-12-02: The node-firebase stack profile

**Origin:** CD directive (2026-11-26): build the profile in a project that installed the bundle and has the workload, then import it here. CD's go to import it in v3.2.0 (2026-12-02).

**What happened:**
- **No profile fit a Firebase project:** a pnpm workspace whose suites run against the Firestore and Storage emulators.
- **The profile was built and proven in that project.** Proof:
  - the factory's tests, the render check and the workflow policy all pass;
  - `verify probe` passes in the profile's image, under the job's container options;
  - three review rounds ended with no critical or major finding open.
- **What the proof covers:** Docker Desktop's kernel only. The project's own smoke run proves the runner.
- **The import:** that project's commits, applied to v3.1.0's bundle unchanged. Its base for every shared file was v3.1.0's.

**Changes made:**

1. **`bundles/factory/tree/profiles/node-firebase/`** (new): `Dockerfile`, `install.sh`, `record`, `services`, `test-services.sh`, `verify`, `with-test-services`; and `bundles/factory/tree/tests/test_node_firebase.py`.
   - **The emulators:**
     - only Firestore and Storage start, and they run none of the project's code;
     - they run as an unprivileged user with an empty environment, inside a read-only bubblewrap view, on root-owned copies of the rules;
     - the job fails when the view can't be built;
     - the project id must be `demo-`, and `firebase.json`'s ports must be the profile's 8180 and 9199.
   - **`verify`:**
     - each package's checks are chosen by which `package.json` scripts exist, never by their text;
     - its Vitest runs go through `with-test-services`, on data cleared for that package;
     - each check reads `/dev/null`;
     - it fails when no package has a check for an area.
2. **`implement_guard.py`:** `FIREBASE_BUILD_FILES` (`firebase.json`, `.firebaserc`) and the `node-firebase` entry, with its test.
3. **`agent_job.sh services`** passes `stack.python` as `test-services.sh`'s third argument, with two tests. The other profiles ignore it.
4. **`agent_job.sh workspace`** runs a profile's optional `record` file, with three tests:
   - it's installed at `/opt/factory/record` and run as `python3 -I /opt/factory/record record <stack.node>`;
   - its output is appended to `verify.conf`;
   - it runs before `install.sh` and the agent, and a failure stops the job.
5. **`process/factory.md` § Stack Profiles:**
   - the six files and the two a profile may add (`record`, `excludes`);
   - the test-services script's third argument;
   - the interface paragraph;
   - the `node-firebase` row and its CODEOWNERS bullet;
   - "Node, in both" now reads "Node, in every profile".

**Left for later releases** (that project's record):
- a profile-specific name for `/opt/factory/record`;
- `node_configs.py` taking `record`'s Vitest-to-Vite fallback, and `record`'s six `node_configs` symbols treated as an interface;
- duplicate-key refusal in `node_configs.recorded()`, and the env-scrub hint as a shared helper;
- `nodelay` on `python-uv-node`'s Postgres forward;
- the `.factory/` gitignore check moved into `agent_job.sh workspace` for every profile;
- `record`'s unprefixed `verify.conf` keys;
- whether a generic Node image carries `make`;
- pnpm and firebase-tools pins as build arguments.

**Rationale:** Minor. It adds a stack option and two additions to the profile interface: an argument the existing profiles ignore, and an optional hook. No `[contract-change]`. A project on another profile sees no change in behaviour.

---

## 2026-11-28: Migrate copies back a bundle file the project lacks, and installs an accepted debut as its own run

**Origin:** CD directive ("Yes the fixes go into the next version", 2026-11-28). Both gaps were found while writing the 2026-11-27 entry below.

**What happened:**
- **Two rules disagreed about a bundle file the project lacks.**
  - §2.0a (2026-11-16) said one the bundle listed at `source_version` was the project's choice and stayed absent.
  - §2.1c and `project-section-markers.md` (2026-11-20) said it is copied back, since a bundle is declined whole.
  - The later rule is the one the declined-files design rests on.
- **A debut CD accepted was installed after the manifest was written.** §4.7 runs after §4.5, so its install wrote files the audit (§4.4) and the adapter's `post-operation` (§4.4a) never saw. It also pointed at §4.5's steps 4 and 4a, which had already run.

**Changes made:**

1. **`skills/sdlc-migrate/SKILL.md`:**
   - **§2.0a:** a skill or process doc an installed bundle lists that the project lacks is copied, whether it is new since `source_version` or the project deleted it, because a bundle is declined whole, never file by file. None is asked about. Each is listed in the §1.2 summary and in the report's new "Copied back" line (§4.6). §1.2a's and §2.1's write sets and §1.3's Bundle files row include them.
   - **§4.7:** an accepted debut is installed after the migration's own steps, as a bundle-only run of that one bundle (§1.0, §1.1). CD's yes, with any predecessor answer, is that run's decision point. The run writes the files with `post-file-write`, runs the render, the audit and `post-operation`, records the bundle in §4.5, adds its own changelog entry and reports. It has its own run ID, so an adapter's snapshot, counts and undo cover only that bundle's files. It makes no offers of its own.
   - **§1.0:** a fragment goes in per `project-section-markers.md` § BUNDLE-SECTION Markers, no longer "as §4.7's install does".
   - **§4.5:** steps 4 and 4a name only §1.0's installs.
2. **`process/adapter-lifecycle-protocol.md`:** a bundle-only run also follows an accepted debut. It has its own run ID, and its Phase 4 runs `post-operation` again.

**Rationale:** Patch: both fixes resolve a contradiction inside existing contracts, and neither needs a `[contract-change]` entry. One behaviour changes. A project the pre-bundles fallback marked installed from some of a bundle's skills gets the rest on its next migration, listed in the change plan before anything is written.

---

## 2026-11-28: The adapter-held knowledge layer, the old root and quoted paths, from the adapter's 3.0.0 review

**Origin:** Four handoffs from the adapter session, raised after a Neuroloom-backed project's migration to z-sdlc 3.0.0. CD directive ("Yes the fixes go into the next version", 2026-11-28).

**What happened:**
- **The audit's adapter-took test had three of migrate's four conditions.** Without "was in upstream's `source_files` at `source_version`", 7b read a file upstream added that never got copied as one the adapter took. A migration's audit is also judged against the release it migrated to, where that condition can't tell the two apart.
- **§4.1 checked a map that isn't there.** With the knowledge layer the adapter's, §3.3 skipped the map, but §4.1's loop still read it. With no map the loop checked nothing, and the report said "yes".
- **The description sent an old-root project to initialize.** A project on `.claude/sdlc/` has no `ops/sdlc/`, and the description said to use `sdlc-initialize` then. The pre-flight check exists to stop that project and say how to move it. No skill does the move: CD does.
- **The root check missed quoted paths.** With git's default `core.quotePath`, `ls-files` C-quotes a path with a non-ASCII letter, a tab or a quote, so `[ -e "$p" ]` tested the quoted string and missed the file.

**Changes made:**

1. **`skills/sdlc-audit/references/compliance-methodology.md` 7b and `agents/sdlc-compliance-auditor.md` (Migration integrity):** the fourth condition, worded as in `sdlc-migrate` Step 2. A migration's audit (§4.4) uses the list of files the adapter took that the migration passes, and any other file off disk is missing.
2. **`skills/sdlc-migrate/SKILL.md`:**
   - **§4.1:** an adapter line like §3.3's skips the loop when the knowledge layer is the adapter's. The report line reads `n/a` then. The line cites Step 2's condition by its name and doesn't name the map file, so an adapter's transforms and scans for that file leave it alone.
   - **Report and audit:** §3.3's two report lines and §4.4's "Agent-context-map paths all resolve" bullet say `n/a` in the same case. Each keeps its opening words.
   - **The description:** it sends a project to `sdlc-initialize` only when neither `ops/sdlc/` nor `.claude/sdlc/` exists. A project on the old root runs migrate, whose pre-flight says how to move.
3. **`process/path-mappings.md` § The SDLC Root (MIRROR source `sdlc-root-check`), and its copies in `sdlc-migrate` and `sdlc-initialize`:** `git ls-files -z` with `while IFS= read -r -d ''`. `-z` lists every path unquoted whatever `core.quotePath` says. Tested in bash and zsh with git's default quoting forced on: the old line found only an ASCII path with a space, and the new one found the non-ASCII and tab paths too. It printed nothing once the files had moved.

**Rationale:** Patch: fixes within existing contracts, with no `[contract-change]` entry. The phrasing contract is unchanged. Each changed line the adapter pins keeps its opening words, and the adapter re-pins the changed text in its release that supports 3.1.0.

---

## 2026-11-27: Migrate installs a bundle CD names, including on a project already on the latest release

**Origin:** CD directive ("Yes", 2026-11-27). A project on v3.0.0 that wanted the factory bundle found no way to install it.

**What happened:**
- **Migrate stopped before bundles.** On a project already on the latest release, Phase 1 reported "nothing to migrate" and stopped. A migration offers only bundles that debuted since the project's last one (§4.7), and the factory debuted long ago.
- **The documented fallback wasn't a defined install.** §4.7 said CD could opt in later by adding the bundle to `installed_bundles` by hand, for the next migration to honor. Its `tree` files would be copied, as they are for any bundle listed there. For its skills and process docs, two sections disagree:
  - §2.0a treats one the bundle listed at `source_version` as left out on purpose, so it stays absent;
  - §2.1c says a bundle file the project lacks is copied back, since a bundle is declined whole.

  `sdlc-initialize`'s "add it later via `/sdlc-migrate`" pointed at the same fallback.

**Changes made:**

1. **`skills/sdlc-migrate/SKILL.md`:**
   - **§1.0, new: a bundle CD names is installed.** This holds even if CD declined its debut offer before. Migrate first checks:
     - that the manifest lists it;
     - that it isn't installed already (one that stopped partway is installed again);
     - that its `requires` hold, asking whether to add a required bundle;
     - that it isn't a pilot.
     It then runs the predecessor check. Its question goes to the Phase 1 decision point. Phase 2 installs the bundle at `[target_tag]` through the ordinary install set: every skill and process file, the tree, the absent seeds, the fragments and the render. The adapter's `post-file-write` runs on each file, and none is asked about as a deviation. §4.5 records the bundle last.
   - **§1.1: a bundle-only run.** On the latest release with a bundle named, the run writes only the bundle's files. There's no drift or deviation pass over the rest, no merges and no `knowledge-update`. Phase 4 runs as usual, and `source_version` stays.
   - **§2.0a and §2.1:** a bundle installed this run gets every file and seed it lists. Phase 2's set of files to write, and the Phase 1 pass over it, include them. The Bundle files row of §1.3's table says so.
   - **§4.5:** steps 4 and 4a record §1.0's installs.
   - **§4.6:** the report lists them, and the commit line gains a form for a bundle-only run.
   - **§4.7:** a requested bundle gets its `enable` runbook offer. The hand-edit fallback is replaced by asking for the bundle by name.
   - **The description:** gains the install triggers.
2. **`skills/sdlc-initialize/SKILL.md`** — Phase 1b's decline option says to ask `sdlc-migrate` to install the bundle by name.
3. **`process/headless-mode.md`** — § Integration lists §1.0's stops:
   - an unknown bundle, an `sdlc_root` its `requires` doesn't allow, or a pilot bundle → `failed`;
   - a required bundle not installed → `needs-input`.
4. **`process/adapter-lifecycle-protocol.md`** — The migrate outline: a bundle-only run writes only the bundle's files, with `post-file-write` on each and no `knowledge-update`.

**Rationale:**
- **A bundle is opt-in at any time, not only at its debut.** Before this, a project that declined or skipped the offer had no way back short of copying files by hand.
- **A project on an earlier copy asks for the bundle when it runs `sdlc-migrate`.** Pre-Flight Step 1c then follows this release's `sdlc-migrate`, so the install runs within that migration.
- **Release type: minor.** It's a new mode of an existing skill. There's no contract entry: nothing changes on an existing install until CD names a bundle. Its adapter phases are the ones a migration already runs, so an adapter declaring 3.0.0 passes the version gate.

---

## 2026-11-25: An adapter may report upstream's changes to a knowledge YAML it keeps on disk instead of merging them

**Origin:** neuroloom-sdlc's maintainers, after redoing their 0.7.0 against v3.0.0, found a gap between the protocol and the plugin. CD chose to match the docs to the plugin ("1"), on master, with v3.0.0's tag left where it is.

**What happened:**
- **The protocol said the adapter updates every knowledge YAML it keeps on disk.** When an adapter declares `knowledge-update`, migrate skips its own merge (§2.1b) for every knowledge YAML, including the ones the adapter keeps on disk because the project edited them.
- **The plugin doesn't merge files.** It leaves a kept YAML as the project has it, and reports the file when upstream changes it. The project hears about upstream's fixes to such a file but doesn't get them merged.
- **It rarely matters.** It only touches knowledge YAMLs the project edited by hand. In a project without the map, agents read knowledge from the backend, not from those files. The one adapter project has none.

**Changes made:**

1. **`process/adapter-lifecycle-protocol.md`** — The knowledge-update phase's "Files it takes during a migration" paragraph: for a knowledge YAML the adapter keeps on disk, it either updates the file or leaves it as the project has it and lists each one upstream changed in `post-operation` for CD.
2. **`skills/sdlc-migrate/SKILL.md`** — Step 2, The knowledge layer is the adapter's: the line on files kept on disk says the same.

**Rationale:**
- **The adapter owns the knowledge layer.** It decides how a file it keeps gets upstream's changes. Telling CD meets the protocol's aim: no upstream change is lost without anyone knowing.
- **No contract entry.** This loosens what an adapter must do, so an adapter that met the old wording meets the new one, and neuroloom-sdlc 0.7.0 needs no change. Contract 0026's note ("one on disk is updated, merged and checked") is a published entry and stays as it is. For a knowledge YAML, this entry and the protocol are what hold.
- **Release type: patch.** A doc iteration within the existing contract.

---

## 2026-11-25: D6 answers its open questions: Playwright versions, a check that fails only on the browser host, and no offsite archive

**Origin:** consolidating the browser reproduction's and filmed pass's handoffs left three open questions, which D6's own Leaves open list also held. CD asked for answers (2026-11-25) and decided the third: "no offsite copy". The same request cross-checked eight older notes in `docs/current_work/ideas/` for work done since they were written.

**What happened:**
- **Two of D6's three open questions were already settled, but not recorded.**
  - **Playwright versions:** the browser host's layout and smoke settle which versions it serves, and what happens on one it doesn't. Nothing said so in D6.
  - **A spec failing only on the browser host:** the reproduce rules settle it, but D6 still listed it as open.
- **The archive's open item was out of date.** The pilot's archive was installed, and its first live pull took a run's report, video and trace (2026-11-22).
- **The eight older notes' status lines were never updated.** Some of their work had since been done elsewhere.

**Changes made:**

1. **`process/factory.md` D6:**
   - **Costs:**
     - **Playwright versions:** the host serves one front end for each Playwright version a project pins. A new one goes through the host's reviewed setup, which CD merges and installs, before the project's upgrade lands, and one no project uses is removed. A project on a version the host doesn't serve finds nothing on its port, so smoke fails and its stages report `blocked`, never a verdict.
     - **A failure only on the browser host:** a check of the mechanism that fails there still counts as reproduced when the same spec passes on the CI host, since the slower browser exposing a race is the bug. The result says so.
   - **Rule 7's archive:** it's one copy, on the host's redundant storage with snapshots, and none offsite (CD). The rule also states its first live pull, and keeps the sentence for a project without an archive.
   - **Leaves open is removed,** since nothing is left in it.
   - **Revisit when** gains a trigger: the archive becoming a record something else depends on, or its storage losing redundancy.
2. **Mirror rule 5's `reproduced` outcome** counts a mechanism check that fails even if the same spec passes on the CI host, and says so. It's copied word for word into `skills/sdlc-reproduce`, `sdlc-implement` and `sdlc-revise`. `sdlc-reproduce`'s own outcome list says the same.
3. **`docs/current_work/ideas/`:**
   - **The consolidated note** records the answers.
   - **The eight older notes** each get a corrected status line and a dated progress section with the evidence:
     - the pilot's v2.0 migration issues: five items done and three partly done;
     - the broker bundle: released in v2.7.0, with its pilot and debut left;
     - the factory's first adoption: overtaken in its own organization, with the second-organization run left;
     - the ADR amendment gate: one round done, the gate itself left;
     - four untouched: the podcast follow-ups, the ported-file merge base, the runner audit's log, and option previews.

**Rationale:**
- **An answered question left in Leaves open reads as undecided.** So each answer goes where its rule is.
- **No offsite copy:** the archive holds agent-made screenshots and videos, which GitHub and the PR already keep for 90 days. An outside copy would hand the apps' pictures and test data to another provider.
- **Release type: patch,** whenever the next one is cut. It changes wording within existing rules, with no new contract.

---

## 2026-11-25: A click where the page lost the pointer goes into the frame, the closed-root limit is stated in full, and the document clear is pinned

**Origin:** the pilot project folded v2.12.7 into its PR #124, under CD's standing rule to fold each release while the PR is open.
- **Their tests:** they mutated v2.12.7 one line at a time and caught each change. Their fake page matched real Chromium in every case.
- **Real Chromium:** their architect's run passed all nine film checks.

It sent three low items for the next time the module is touched. CD said to build them as v2.12.8 (2026-11-25).

**What happened:**
- **The header understated the closed-root limit.** It named a click into such a frame "from just outside". A click where a paced move's last step entered the frame does the same: the page saw the pointer reach that point, so the click is checked as known and counted as sent. In Chromium the pilot's architect showed it: a move back out, then a locator press within 1 px of the pointer, claimed paced.
- **A click and a bare down where the pointer was lost were treated differently.** v2.12.7 left a bare `down` there out of the sent count. It judged a `click` at the same point by its target, which no lookup can see inside a closed root, so it counted the click as sent. A locator click afterwards then read as "moved outside page.mouse" rather than "didn't send". The click's own "not checked" already ruled out the paced claim, so the log was less specific, but nothing was over-claimed.
- **Nothing pinned the clear of the lost point when a new document loads.** Deleting the condition passed both the module's tests and the pilot's.

**Changes made:**

1. **`bundles/factory/tree/evidence_film.mjs`**:
   - **A click or double-click within 1 px of the pointer, where the page lost it,** is left out of the sent count, as a bare down there is. A click elsewhere is still judged by its target, so a click back out of the frame counts as sent.
   - **The header** states the limit in full: a click at any point inside such a frame that the page saw the pointer reach, from just outside or where a move's last step entered it, and a key into it, still count as sent.
2. **`process/factory.md`:** rule 7 says the same.

   Mirror rule 5 is unchanged.
3. **`tests/test_evidence_film.py`:** new stand-in cases:
   - a click and a double-click where the pointer was lost, each "not checked" with no "didn't send";
   - the click followed by a locator click, which reads "didn't send";
   - a click back out of the frame, counted as sent;
   - a load followed by a bare down at the old point, which reads unpaced and pins the document clear;
   - the second route into the limit, pinned as a known limit.

**Proof:**
- **The bundle's own tests:** `test_evidence_film` (20) and `test_browser` (66, 3 skipped) pass.
- **The new cases against older code fail as they should:**
  - against v2.12.7, `closedClickThenLocatorClick` fails, and nothing else does;
  - with only the document clause deleted, `closedThenLoadThenDown` fails, and nothing else does. It gives 1/0/2 and no claim, against 1/1/1 "full speed" with the clause.
- **In a real Chromium** (Playwright 1.61.1, locally), each as the stand-in has it:
  - **a click at the lost point:** 1/0/2, and the top page receives no press;
  - **a double-click there:** 1/0/2;
  - **the click, then a locator click:** 1/1/1, with "didn't send" logged, where v2.12.7 logged "moved outside page.mouse";
  - **a click back out:** 1/0/1, counted as sent.
- **The whole probe, locally:** every film check passes, and `film-claims` and `film-frames` print the same counts as the verdict fixtures.
- **No hand run:** the probe is unchanged, so none was needed on the browser host.
- **The import's two proofs pass.**

**Rationale:**
- **A press where the page lost the pointer goes where the page can't see,** whether it comes from `down` or from `click` at that point. Only a click aimed somewhere else lands where its target says.
- **A limit stated in part reads as a guarantee for the rest.** So the header names every way to reach it.
- **Release type: patch.** A fix, wording and tests, with no new export.

---

## 2026-11-25: Where a move ended unseen reads as not checked, a native drag's whole pixels don't read as a jump, and typing too fast for the cap counts as unpaced

**Origin:** the pilot project folded v2.12.6 into its PR #124, and its architect ran the v2.12.6 probe in a local Chromium:
- all nine film checks passed;
- #49's gesture stayed paced, and `evidence.py` kept all 6 files.

It sent six low items for the next time the module is touched. CD said to build them as v2.12.7 (2026-11-25). Two stay as they are: a press into a closed-root frame from just outside (a stated limit), and a far click out of a frame reading "not checked" (safe either way).

**What happened:**
- **A move that ended inside a closed-root frame was counted twice, and the second count blamed a locator.**
  - **What the page sees:** in Chromium, the page sees the pointer enter such a frame, at the first point inside, and then nothing.
  - **The double count:** the page-seen jump made the move unpaced. Then the gesture's end found the page's last point away from the module's, and logged "moved outside page.mouse during the gesture (a locator action?)", for the module's own move.
  - **Found here, worse:** a move whose last step went one step inside stays paced, since the page saw every step but the last. Its gesture's end still read as a locator's move, so the video said "full speed".
- **The page-seen jump allowed 1 px of rounding, but needed more.** The docs said "more than `MAX_STEP_PX`" while the code tested `> MAX_STEP_PX + 1`.
  - **Measured here:** Chromium gives pointer events fractional coordinates, but truncates a native drag's `drag` and `dragover` to whole pixels. So a step can read up to a pixel longer on each axis.
  - **The result:** an honest native drag in diagonal 40 px steps read as a 41 px jump on v2.12.6, and its video said "full speed".
- **Typing's cap undercut `film-typed`'s floor.** From 38 characters in one call, each key was held less than 40 ms, and at 300 characters 5 ms, while the string still counted as paced.

**Changes made:**

1. **`bundles/factory/tree/evidence_film.mjs`**:
   - **Where a move ended unseen.**
     - At a paced move's end, the overlay also says where the page last saw the pointer.
     - **What's recorded:** when that isn't the move's end point, the module records it with its document. While the page still has the pointer there, the checks there read "not checked", not "moved outside page.mouse": the gesture's end, a press, and the next move's start.
     - **What that means for each:** a move from there runs unpaced, as one from a frame does. A bare press there is left out of the sent count, as one over a frame is. Once the page sees the pointer anywhere else, or loads, it counts as before, so a locator that moves the pointer where the page sees it still reads as one.
   - **The page-seen jump** allows √2 px (`SEEN_SLACK_PX`), a pixel on each axis.
   - **Typing:**
     - the cap stays;
     - **unpaced past the floor:** a string whose keys would go under `STEP_MS / 2`, a frame of a 25 fps video, counts as unpaced and logs it. That's more than 37 characters in one call, unless the spec's own `delay` is 40 ms or more.
     - **Why not a floor:** it would leave the time added unbounded, and the filmed pass could time out where the proof passed.
   - **The header** says each of these, and narrows the closed-root limit to what's left: a click into such a frame from just outside, which the page sees land, and a key into it, still count as sent.
2. **`bundles/factory/tree/browser_probe.mjs`:**
   - **`film-frames` gains `closed-into` and `closed-step`.** Each is a move ending inside the closed-root frame: one by a jump, which must count as unpaced, and one a step deep, which must stay paced. Each must count its end as not checked and never log "moved outside page.mouse".
   - **Comments:** the claims page's comment names the closed-root frame and `film-typed`, and a stray comment is back above its case. `browser_check.py`'s docstring says the same.
3. **`process/factory.md`:**
   - **D6 rule 4** lists the two cases.
   - **Rule 7:**
     - the page's view left behind;
     - the √2 px allowance;
     - typing past 37 characters a call;
     - the narrowed limit.
   - **The spec's recipe** (rule 7, the module's header, § After migrating, and mirror rule 5) asks for typed strings of at most 37 characters a call. Mirror rule 5 is copied word for word into `skills/sdlc-reproduce`, `sdlc-implement` and `sdlc-revise`.
4. **Tests:**
   - **`tests/test_evidence_film.py`:**
     - **The stand-in:** it plays Chromium's events at a closed-root frame's edge, as the architect recorded them, and works out the page-seen jump itself.
     - **The closed-root cases:**
       - a move into the frame, or one step in;
       - the page later seeing the end;
       - in and back out;
       - then a locator hover;
       - a bare down there, with and without a locator click after it;
       - the remaining limit, pinned as a known limit.
     - **Both sides of the allowance:** 41.2 px stays paced, and 41.5 px doesn't.
     - **Typing:** 37 characters stay paced, 38 don't, and the spec's own 40 ms keeps 60 paced.
   - **`tests/test_browser.py`:** the verdict fixtures gain the two cases.

**Proof:**
- **The bundle's own tests:** `test_evidence_film` (20) and `test_browser` (66, 3 skipped) pass. The rest of the bundle's suite gives the same results as before this change.
- **In a real Chromium** (Playwright 1.61.1, locally):
  - **The new probe:** every film check passes. `closed-into` reads 1/1/1, and `closed-step` 2/0/1.
  - **Against v2.12.6:** `closed-into` reads 1/2/0, with "moved outside page.mouse". `closed-step` reads 2/1/0, a false "full speed".
  - **A native drag in diagonal 40 px steps** reads paced, where v2.12.6 read it as a 41 px jump.
  - **A bare press after a move one step into the closed-root frame** never reaches the top page and reads not checked (1/0/2). A locator click after it reads "didn't send" (1/1/1), and a move in and back out reads 0/2/0, as the stand-in has them.
  - **The earlier scripts:** both native drags and the closed-root crossing give the same counts as before.
- **On the browser host, by hand,** from the runner host with a 1.61.1 client against the 1.61 front end (Chromium 149.0.7827.55, WebGL on the M1), three runs:
  - all nine film checks passed each time;
  - `film-frames` passed its thirteen cases, `closed-into` at 1/1/1 and `closed-step` at 2/0/1;
  - `film-typed`'s shortest gap was 83 to 85 ms, and `film-paced`'s 86 to 87 ms.

  `browser_check.py`'s only complaints were the canary credential, which a hand run doesn't hold and smoke supplies.
- **The import's two proofs pass.**

**Rationale:**
- **What the page saw decides the reason, too.** A move that ends where the page can't see is the module's own: the honest word is "not checked", and "moved outside page.mouse" is kept for something the page saw.
- **The allowance comes from a measurement.** Pointer events are fractional, and only a drag's are whole pixels: √2 px covers exactly that.
- **A bounded cap over an unbounded floor.** A filmed pass that times out ships nothing, while a dropped claim still ships the video. Typing what CD needn't watch outside the gesture keeps both.
- **Release type: patch.** Fixes, stricter checks, smoke cases and wording, with no new export.

---

## 2026-11-25: An adapter keeps on disk what its backend doesn't hold, so migrate tells the files it took from the rest one by one [contract-change]

**Origin:** neuroloom-sdlc's maintainers, matching the plugin to v3.0.0, found two gaps. CD: "make changes but don't push", then "redo the v3 tag": the fix ships in v3.0.0 itself, re-cut from its first commit before any project migrated to it, and the plugin redoes its 0.7.0 to match.

**What happened:**
- **v3.0.0's first cut assumed the adapter holds a whole folder.** With the knowledge layer the adapter's, migrate treated every file under `knowledge/` and `disciplines/` as the adapter's. It never updated one left on disk, and listed each for CD to delete because "the adapter's backend holds their content".
- **The plugin keeps what Neuroloom doesn't hold.** Its knowledge-seed keeps the READMEs, the `.d2` diagram, `provenance_log.md` and files edited since install. After a fresh install with it, each migration would have told CD to delete files with no other copy, `provenance_log.md` among them, a file on the never-overwrite list, and never updated them.
- **The same assumption elsewhere:**
  - the protocol's knowledge-seed text;
  - initialize's Phase 10 README check and its Phase 11 audit prompt;
  - the compliance audit's file completeness (`sdlc-audit` 7b, the auditor's Dimension 7), which would report every file the adapter took as missing;
  - migrate's §4.4 audit.
- **Initialize skipped CLAUDE.md.** Migrate runs post-file-write after its `CLAUDE-SDLC.md` merge (§2.1-post), but initialize's Phase 2 writes the same section with no callout, so the plugin transformed it inside its knowledge-seed.
- **The one adapter project has no delete list to get:** its 0.6 port moved its knowledge into Neuroloom and removed everything under those folders, manifest entries included. That port also removed the READMEs and the diagram, which Neuroloom doesn't hold; migrate can't tell those from files the adapter took, so the adapter restores or lists them (below).

**Changes made:**

1. **`skills/sdlc-migrate/SKILL.md`** — Step 2, The knowledge layer is the adapter's, decides file by file.
   - **A file the adapter took** is one under the two folders that isn't on disk, has no `installed_files` entry, isn't declined, and was in upstream's `source_files` at `source_version`. None is copied, asked about, checked or hashed.
   - **Every other file follows the ordinary path:**
     - one on disk is updated, merged and checked;
     - one with an entry but no file was deleted by hand, and is asked about;
     - one upstream added since `source_version` is copied, and the adapter's knowledge-update takes it when its backend holds the content.
   - **A full migration** can't tell a file the adapter took from a new one, so it copies them all and the adapter takes them again (§2.1c doesn't ask about them). §2.1 never copies the map or `provenance_log.md`, so neither is created.
   - **No delete list.** Migrate no longer lists files on disk for CD to delete. Two cases only the adapter can tell: an older adapter's copy of content the backend holds, and a file off disk the backend doesn't hold. The adapter takes or restores them, or lists them in post-operation.
   - **The pointers follow:** §2.1, §2.1a, §2.1b, §2.1c, §2.3, §2.5 and §3.4. §4.4's audit prompt passes the files the adapter took, and §4.5 records no hash for them.
2. **`skills/sdlc-initialize/SKILL.md`:**
   - Phase 1 and the Phase 6 note say the adapter removes only the copies of what its backend holds.
   - Phase 7 reads a discipline the adapter took from the source, and one on disk there.
   - Phase 2 runs post-file-write on CLAUDE.md once it is saved.
   - Phase 10's README check and Phase 11's audit prompt allow for files the adapter took.
3. **`process/adapter-lifecycle-protocol.md`:**
   - knowledge-seed removes the copies of what the backend holds and keeps the rest; `provenance_log.md` always stays.
   - knowledge-update fires after §2.1's copies. A new "Files it takes during a migration" paragraph names two cases only the adapter can tell: a copy of content it holds (take it or list it), and a file off disk it doesn't hold (restore it or list it).
   - Both integration outlines are updated. The migrate outline puts §2.1 before §2.1b, and the initialize outline gains Phase 2's CLAUDE.md callout.
4. **`process/project-section-markers.md`** — § Deleted Files: a file an adapter took is never asked about or recorded.
5. **`.claude/skills/zsdlc-audit-adapter-installation/SKILL.md`** — The disciplines mapping line allows for a discipline kept on disk.
6. **`skills/sdlc-audit/references/compliance-methodology.md`** (7b) and **`agents/sdlc-compliance-auditor.md`** (Dimension 7) — With an adapter set and no map, a file under the two folders with no copy and no entry is the adapter's, not missing.
7. **`skeleton/contract_changes.yaml`** — Contract 0026, which supersedes 0024's folder-wide rule. Adapter action:
   - in knowledge-update, take the files upstream copied whose content the backend holds;
   - keep on disk what it doesn't hold, and restore or list a file off disk it doesn't hold;
   - match CLAUDE.md in the post-file-write filter, and drop the CLAUDE.md transform done in knowledge-seed.

**Rationale:**
- **The disk and the manifest are the record.** z-sdlc can't see an adapter's backend, so a rule keyed on a folder guesses what the backend holds. What the adapter removed, and the manifest entry it dropped, says which files it took. Anything still on disk is a file someone has to keep current, so it stays on the ordinary path.
- **Install and migration now work the same way:** upstream copies, and the adapter takes what it holds.
- **Release: part of v3.0.0.** It corrects the adapter contract v3.0.0 introduced, with an adapter action and no project action. v3.0.0's tag was moved to include it before any project had migrated to the first cut. The version gate can't tell the two cuts apart, since an adapter declaring 3.0.0 passes either: an adapter built against the first cut must be redone too, as neuroloom-sdlc's 0.7.0 is.

---

## 2026-11-25: The adapter's stops say how a headless run ends, and the audit's mirror check compares each copy on its own

**Origin:** CD directive ("fix the older stops, sdlc-plan mismatch and empty manifest"), after the review of the single-root batch left three known items open.

**What happened:**
- **Stops with no headless outcome.** Three stops on the adapter path had no headless line: migrate halting when the handler doc is missing, migrate's adapter version gate, and initialize finding more than one adapter (which the protocol states too). The protocol's `halt` failure mode didn't say either. They predate the single-root batch. The headless index didn't list any of the `failed` stops on the adapter path, nor the root check that batch added.
- **A false drift report.** The compliance audit's mirrored-block check read a skill's copies with one `sed` range. `sdlc-plan` carries the Approval Brief procedure twice, at spec and at plan approval, so the range joined both copies and the check reported drift on every run. Compared one at a time, each copy matches its source exactly.

**Changes made:**

1. **`skills/sdlc-migrate/SKILL.md`** — The adapter detection's missing-handler-doc halt says `(headless: failed)`, and the version gate ends a headless run `failed`, with the uncovered entries and the adapter's version as the reason.
2. **`skills/sdlc-initialize/SKILL.md`** — Finding more than one adapter ends a headless run `failed`, naming them.
3. **`process/adapter-lifecycle-protocol.md`** — More than one adapter found at initialization, the missing-handler-doc halt during migration, and the `halt` failure mode each end a headless run with status `failed` and the error.
4. **`process/headless-mode.md`** — § Integration lists the `failed` stops, each where its headless line is:
   - for `sdlc-migrate`: the root check, the plugin not found or its handler doc missing, and the version gate;
   - for `sdlc-initialize`: the root check and more than one adapter;
   - for `adapter-lifecycle-protocol.md`, which both installers follow: more than one adapter, the plugin not found, the handler doc missing, and an adapter phase that halts.
5. **`.claude/skills/zsdlc-audit/references/compliance-methodology.md`** — The mirrored-block check:
   - compares each copy with the source on its own;
   - reports a copy with no `MIRROR-END`, and START and END markers that don't pair.

   Tested on a scratch copy of the tree: changing either `sdlc-plan` copy, removing either END marker, or removing a source's end marker each prints DRIFT naming the copy. The real tree prints nothing in bash and zsh. Its list of mirror sources adds `writing-for-cd.md` § Mirrored Blocks and `path-mappings.md` § The SDLC Root.
6. **`process/project-section-markers.md`** — § MIRROR Markers rule 1: a skill may carry a block more than once, and each copy must match on its own.
7. **`agents/sdlc-reviewer.md`** — The mirrored-block drift item's list of mirror sources adds `writing-for-cd.md` § Mirrored Blocks.

**Rationale:**
- **A stop with no headless outcome** leaves a headless caller guessing whether it stopped or broke. Each of these needs the caller to fix something (a broken install, an adapter behind the release), which is what `failed` means.
- **A check that always reports drift** gets ignored, and then a real drift goes unseen.
- **Release type: patch.** Stricter steps within existing contracts, and a fix to a framework-development check.

---

## 2026-11-24: The manifest names the adapter plugin, and every run looks up where it is installed [contract-change]

**Origin:** CD directive ("do all 3"), the third of three gaps neuroloom-sdlc's maintainers found while reviewing their change for the single SDLC root. Corrected after a review of the whole batch, at CD's "review first".

**What happened:**
- **The documented layout didn't exist.** The protocol said `adapter.plugin_root` was a path relative to the project, and initialize looked for adapters only in `.claude/plugins/`. A marketplace install lives under the user's own `~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/`.
- **So the one adapter project held an absolute path, which fails three ways:**
  - it names one machine, so a teammate or a CI runner can't migrate;
  - it names a version folder, so every plugin upgrade needed a hand edit, and a forgotten edit ran the old version's handlers;
  - its "relative" resolution, `{project_root}/{plugin_root}`, only worked because the session read past it.

**Changes made:**

1. **`process/adapter-lifecycle-protocol.md`**:
   - **Discovery:** initialize lists the plugins installed and enabled for this project or for the user (`claude plugin list --json`, each at its `installPath`) plus any vendored in `.claude/plugins/*/`. It lists each adapter once, and finds vendored ones with `find`, not a glob, which fails in zsh when the directory is absent.
   - **The manifest block** names the plugin by id (`<name>@<marketplace>`), never its install path. `plugin_root` stays only for a vendored copy, relative and inside the project.
   - **New § Finding the plugin** gives one lookup for both skills. It takes the enabled install whose id matches (a bare name from an older manifest matches the id's name part): the one whose `projectPath` is this project's root (project scope, then local), else the user's; otherwise a vendored copy. With neither it stops and says which (no `claude` CLI, or no install for this project), and a headless run ends `failed`.
   - **`enabled` alone isn't enough.** It follows the current directory's settings, so it reads true for another project's install of the plugin too. The review saw it for other plugins, and a check confirmed it for the adapter: from an unrelated directory whose settings enable the plugin, the listing showed the adapter project's install as enabled.
   - **No fallback to an old path:** it never falls back to an absolute `plugin_root`, which names an older version's handlers.
   - **`${CLAUDE_PLUGIN_ROOT}`** in the handler doc means the directory found.
   - **Migration detection** finds the plugin before the version gate, which reads the live `adapter.json`. The refresh (the full id, no `plugin_root` that is absolute or outside the project) goes into the manifest §4.5 writes, never earlier, so a run the gate halts leaves it as it was.
   - **Tested** with the real CLI and with a mock listing. Real CLI: in the adapter project, a bare name resolves to its install; in an unrelated directory whose settings enable the plugin, it reports not found. Mock: two projects' installs at different versions plus a user install, where each project gets its own and an unrelated one gets the user's. Also: discovery lists one id, under bash and zsh; an unknown id; a vendored copy; four escaping `plugin_root` values; no `claude` on `PATH`.
2. **`skills/sdlc-migrate/SKILL.md`** — Adapter detection finds the plugin by id. §4.5's new step 2b writes the refreshed block. The root move's step 4 (mirrored, so also `process/path-mappings.md` and `sdlc-initialize`) says to install or update the plugin and restart Claude Code, with nothing to change in the manifest.
3. **`skills/sdlc-initialize/SKILL.md`** — Adapter discovery and the manifest's `adapter` block follow the protocol. It adds `plugin_root` only for a vendored adapter, and never an absolute path.
4. **`skeleton/contract_changes.yaml`** — Contract 0025.

**Rationale:**
- **Which plugin a project uses is the project's decision**, already recorded in its `.claude/settings.json` (`enabledPlugins`). Where a machine installed it is the machine's. Recording the second in a committed file tied the project to one machine and one version.
- **An install counts only for its own project.** A worktree is its own project, so an install for the main checkout doesn't count for it: a run there takes the user's install, or stops until one exists for that checkout. Another project's install, possibly another version, is never used.
- **Adapter action:** a port writes `plugin` as the id and no absolute `plugin_root`, and the move steps of the plugin's root guard no longer edit the manifest.

Release type: minor on its own (an additive lookup with a back-fill), carried in the same release as contract 0023.

---

## 2026-11-24: An adapter that takes the knowledge layer owns it: initialize hands it the map and the project's own knowledge, and migrate leaves its files alone [contract-change]

**Origin:** CD directives, on gaps neuroloom-sdlc's maintainers found while reviewing their change for the single SDLC root: "do all 3" (the map and the project's own knowledge, the first two of three), then "do it" (two more from their review of the paired change: initialize's knowledge copies and migrate's missing-file question). Corrected after a review of the whole batch, at CD's "review first".

**What happened:**
- **Initialize had no adapter path for the agent-context map, which `sdlc-migrate` §3.3 has.** It copied the map in Phase 1 and wired it in Phase 5, then checked it in Phases 9a, 10 and 11. Meanwhile the adapter removed the map in `knowledge-seed`, which runs at Phase 6. The adapter's only way to reach those later phases was prose telling the run what to do.
- **The project's own knowledge-layer content went to disk after `knowledge-seed` had run:**
  - Phase 7's discipline Project Context;
  - Phase 8's testing gotchas;
  - Phase 9a's maturity tracker, which the review found beyond the two phases reported.

  An adapter project's agents search the backend, so none of it reached them. The adapter's prose said to write it to memory instead.
- **Both skills still handled the adapter's knowledge files themselves.**
  - Initialize's Phase 1 copied every knowledge and discipline file to disk (about 100), and the adapter's final check listed them as leftovers.
  - Migrate copied, merged and checked them, and its missing-file question (§2.1c) asked about every one the project didn't keep. An adapter project keeps none, knowledge Markdown documents included. A "keep it removed" answer would record the file as declined, so the adapter would never update that knowledge again.

**Changes made:**

1. **`process/adapter-lifecycle-protocol.md`**:
   - **The map rule.** `knowledge-seed` says how an adapter that keeps no map removes it and records it in `declined_files`. Upstream reads that the way §3.3 does: the adapter declares its knowledge phase and the project has no map. No new `adapter.json` field.
   - **The knowledge layer is the adapter's** when the adapter keeps no map: upstream knows it by the map's absence, as §3.3 does. In `knowledge-seed` such an adapter removes the map (declined) and the knowledge and discipline copies Phase 1 made, dropping their `installed_files` entries without declining them, since it seeds them from the z-sdlc source. An adapter that keeps the map keeps the files, on the ordinary path.
   - **A first version keyed this on the phases an adapter declares,** and skipped Phase 1's copies. The review found that this breaks an adapter that keeps its map: the map would point at files never copied, and migrate's §4.1 would report every path broken. That version was replaced before commit.
   - **A new optional phase, `project-knowledge`** (initialize only). It receives each piece of the project's own knowledge-layer content: its kind (`discipline-context`, `knowledge-entry`, `maturity-tracker`), its target file and section, and its content.
   - **Default behaviour:** with no adapter, or an adapter that doesn't declare the phase, upstream writes the files, so the content stays visible rather than silently dropped.
   - **The rest:** the failure table, the handler-doc example and the initialize integration outline list the phase.
2. **`skills/sdlc-initialize/SKILL.md`**:
   - **Phase 1** copies everything as before. The adapter's `knowledge-seed` removes what it takes. Adapter discovery now runs before the copies, since `post-file-write` transforms each one as it's written: that ordering gap predates this change.
   - **A vendored adapter** is found before the manifest exists (`PLUGIN_ROOT` set from discovery), and its `plugin` is its `plugin.json` name.
   - **Lite Graduation** runs without the adapter: it skips discovery, so the lite install's discipline entries and knowledge customizations stay in files. CD then brings the project to the adapter with the adapter's own port. A `lite-carried` kind of content would have had no producer: Phase 0-L runs before discovery and before `knowledge-seed`.
   - **Phase 5** runs after Phase 6 when the adapter declares `knowledge-seed`, and is skipped when the map is gone then. Phase 6's delegation hands back to Phase 5.
   - **Phases 7, 8 and 9a** hand their content to `project-knowledge` when it's declared. Phases 7 and 9a read the z-sdlc source's discipline files when the project keeps none.
   - **Phase 9a's Level 2** counts knowledge seeded into the backend, and reached through it.
   - **Phase 10** marks the two map items N/A when the adapter declined the map, and accepts a hand-off for the discipline and gotcha items.
   - **Phase 11's audit prompt** says the project has no map.
   - **The fallback.** An adapter that takes the knowledge layer but doesn't declare `project-knowledge` (an older one) still gets files: Phases 7, 8 and 9a copy the file from the source first when it isn't on disk.
   - **`declined_files`'s note** says an adapter's `knowledge-seed` can write it at install.
3. **`skills/sdlc-migrate/SKILL.md`** — New Pre-Flight rule, "The knowledge layer is the adapter's". It applies when the adapter declares `knowledge-update` and the project has no map, which is §3.3's condition. Then every file under `[sdlc-root]/knowledge/` and `[sdlc-root]/disciplines/`, YAML or Markdown, is the adapter's. Pointers at each step it changes:
   - §2.1 doesn't copy them and §2.1a doesn't remove them;
   - §2.1b doesn't merge them;
   - §2.1c never asks about one the project lacks;
   - §2.3 is skipped;
   - §2.5's tracker and parking-lot checks and §3.4's discipline and knowledge rows don't run.

   A declined record already in the manifest still stands, and copies an older adapter left on disk are listed in the report for CD to delete, never updated. The map follows §3.3.
4. **`process/adapter-lifecycle-protocol.md`** also states the rule (`knowledge-seed`) and the fallback (`project-knowledge`'s default).
5. **`skeleton/contract_changes.yaml`** — Contract 0024.

**Rationale:** The adapter knew what stood in for the map and where the project's content belonged, but the phases that needed that knowledge had no seam for it. The seam is keyed on what the project has (no map, recorded as declined), as §3.3 is, so an adapter that keeps a map stays on the ordinary path. Adapter action: in `knowledge-seed`, an adapter that keeps no map removes the copies it seeds along with the map. Declare `## project-knowledge` (for neuroloom-sdlc, the instructions in its `knowledge-seed` step 12), and drop the run instructions in step 11 that upstream now covers. A file hand-off it doesn't declare isn't lost: the files are written as before. Release type: minor on its own (a new optional phase), carried in the same release as contract 0023.

---

## 2026-11-23: ops/sdlc is the only SDLC root, and the old .claude/sdlc root is dropped [contract-change]

**Migrating to this release from an earlier one:** a project still on `.claude/sdlc/` must move to `ops/sdlc/` first: `sdlc-migrate`'s Pre-Flight Check lists the five steps. An installed `sdlc-migrate` from before this release still picks `.claude/sdlc/` whenever it exists, and it runs its own pre-flight before Pre-Flight 1c switches to the release's copy. So tell the migrating session to follow this release's `sdlc-migrate`, read from the z-sdlc source at its tag, from the top. In case it doesn't, Step 2 of this release's copy runs the root check itself when the pre-flight didn't, before anything is written.

**Origin:** CD directive, after a consult on why the factory couldn't be installed in the one adapter project: "I'd rather just do a cold turkey move back over to ops/sdlc", then "do all three z-sdlc changes now. do a sweep for any references of .claude/sdlc or anywhere that is not ops/sdlc".

**What happened:**
- **Where the old root came from.** neuroloom-sdlc 0.6 and earlier moved a ported project's process docs, templates and playbooks from `ops/sdlc/` to `.claude/sdlc/`, to sit with its agents and skills. z-sdlc followed it: `sdlc-migrate` and `sdlc-initialize` chose `.claude/sdlc/` whenever it existed, and `CLAUDE-SDLC.md`, the reviewer and the auditor named both roots.
- **Why the factory can't use it.** The factory came later and treats `.claude/` as protected agent configuration. Its writer guard refuses any path with a `.claude` segment, before a stage's allowlist is checked, and its tool policy denies Edit there. A project on that root could never take the factory, which is why `process/factory.md` requires `ops/sdlc`.
- **The move.** The plugin moves back to `ops/sdlc/` in its next release (0.7.0 proposed, with a pre-flight guard), the one project on the old root moves, and z-sdlc drops the root.

**Changes made:**

1. **`skills/sdlc-migrate/SKILL.md`** — The Pre-Flight Check stops on the old root, and does so before the `ops/sdlc/` check. A project on the old root has no `ops/sdlc/`, so the old order sent it to `sdlc-initialize`, which would install a second tree.
   - **What it looks for**, the same conditions as neuroloom-sdlc's check 0:
     - tracked or new unignored files under `.claude/sdlc/` that still exist (ignored leftovers don't count);
     - a manifest `sdlc_root` other than `ops/sdlc`;
     - `installed_files` or `declined_files` keys, or `bundle_fragments` targets, under the old root.
   - **A manifest that isn't one JSON object** counts as a hit, since it can't be checked: one that doesn't parse, an empty or whitespace-only file, `null`, an array, or two documents in one file (`jq -s` reads the whole file, so an empty one is caught too). Restoring or repairing it is the fix, not the move, and migrate's headless line and initialize's lead-in say so. A clean pass exits 0 (all found in review).
   - **What CD gets:** what it found and the five move steps. A headless run ends `failed`.
   - **The rest of the skill:**
     - Step 2's root detection is `SDLC_ROOT="ops/sdlc"`;
     - the assessment and the manifest back-fill name `ops/sdlc`;
     - the description sends only a project without `ops/sdlc/` to initialize;
     - 1c re-runs the release's earlier pre-flight checks when it switches to the release's copy. An older copy that switches at 1c never reads that line, so Step 2 also runs the root check when this run hasn't, before anything is written.
2. **`skills/sdlc-migrate/references/red-flags.md`** — The "Some projects use `.claude/sdlc/`" row now says: never migrate into another root, and never create one.
3. **`skills/sdlc-initialize/SKILL.md`** — Mode Detection runs the same root check first and stops on a hit, since a second tree would sit beside the project's real one. Initialize carries its own copy, because it has no z-sdlc source on disk until Phase 1a. The root detection is `SDLC_ROOT="ops/sdlc"`, the manifest template writes `ops/sdlc`, and the `sdlc_root` note says the field is always `ops/sdlc`.
4. **`CLAUDE-SDLC.md`** — The two lines that offered `.claude/sdlc/` to Neuroloom projects name `ops/sdlc/` only.
5. **`agents/sdlc-reviewer.md`, `agents/sdlc-compliance-auditor.md`** — `[sdlc-root]` is `ops/sdlc/`, with no manifest lookup and no fallback. The reviewer's mirrored-block check lists the new `path-mappings.md` § The SDLC Root source. The auditor's PROJECT-SECTION scan names `ops/sdlc/` in place of "detected in methodology section above". No row of the plugin's mapping table is anchored on these lines.
6. **`process/path-mappings.md`, `process/project-section-markers.md`**:
   - New § The SDLC Root in `path-mappings.md` holds the root check and the move steps, as MIRROR source `sdlc-root-check`. `sdlc-migrate` and `sdlc-initialize` carry it verbatim; the move steps name no plugin version.
   - In `project-section-markers.md`, § MIRROR Markers lists the new block, and a root choice is no longer among the values a project sets.
7. **`process/knowledge-routing.md`** — The quick-check snippet's root is `ops/sdlc`, with no "or detect".
8. **`.claude/skills/zsdlc-audit-adapter-installation/`** (framework maintenance, not installed):
   - Its MCP count, roster scan, install-path mapping and exempt-file paths read `ops/sdlc/`.
   - The scans that covered only `<target>/.claude/`, which used to hold the root, now cover `ops/sdlc/` too: Scans 3a and 3b, the Step 4 diff scope, and the two greps in `defect-catalog.md`.
   - The auditor's documented exception, a line naming the old root, is withdrawn: such a line is now a plugin defect, and the 2026-04-22 calibration example says so.
9. **`CLAUDE.md`** (this repo) — The path variable rule says `[sdlc-root]` resolves to `ops/sdlc/`, not "typically".
10. **`skeleton/contract_changes.yaml`** — Contract 0023.

**Kept:**
- **The manifest's `sdlc_root` field.** Adapters read it, and it is always `ops/sdlc`.
- **The factory bundle's `requires.sdlc_root`.** It is always met now.
- **`process/factory.md`'s and `bundles/README.md`'s root requirement.** Both are still true, and editing `factory.md` would fork the incubator's copy.
- **History:** the changelog, its archive, past contracts and `docs/` handoffs.
- **The old root's name, kept only where it's needed:** the guard that detects it, its move steps, and the adapter audit's line naming the withdrawn customization.

**Rationale:** One root means nothing has to agree on where the SDLC lives: not z-sdlc, not an adapter, not a bundle. The root that didn't fit the factory's boundary is the one that goes. A project on the old root can't migrate until it moves, so the change is non-optional. Adapter action: the paired change is in neuroloom-sdlc's next release (0.7.0 proposed): its pre-flight guard, a port that no longer relocates, and its scans on `ops/sdlc/`. Its `adapter.json` must declare support for the release carrying contract 0023 before the adapter version gate lets the adapter project migrate. Release type: major.

---

## 2026-11-24: A jump the page itself saw makes a move unpaced, typing is capped like a move, and smoke checks typing's spacing

**Origin:** the pilot project folded v2.12.5 into its PR #124, and its architect ran the v2.12.5 probe in a local Chromium 149:
- `film-claims`, `film-frames` and `film-caption` passed;
- a mutated module showed `click-out` and `down+locator` each catch their regression;
- typed keys arrived 83 to 87 ms apart.

It sent the remaining low items. CD said yes to building them as z-sdlc laid out, the page-seen jump included (2026-11-24).

**What happened:**
- **Typing had no cap.** 40 characters took 3.8 s filmed, while a move's added time is capped at 1.5 s.
- **What the header left out:**
  - the filmed pass's key timing (each key held about 80 ms, the app's handlers running between characters) can change a debounced search or a keyup handler;
  - `insertText` puts its string in at once;
  - a longer `delay` from the spec is kept.
- **A frame in a closed shadow root over-claimed.** No lookup can reach it, so a paced move across it stayed paced while the drawn pointer stalled.
- **Nothing in smoke checked that typing is spaced out.** A test fixture still named `across-frame` under `film-claims`.
- **Found here while building it: since v2.12.2, a native drag made the drawn pointer flick to the page's corner.** When a drag starts, the browser cancels the pointer, and the `pointerout` that follows reports (0, 0), which the overlay took as a position. Also, during a drag `dragover` doesn't come at every step (it skipped the first and one later), so the new jump check would have read an honest drag as a 53 px jump.

**Changes made:**

1. **`bundles/factory/tree/evidence_film.mjs`**:
   - **The page's own record of jumps.** During a paced move, the overlay watches the pointer positions it receives: the longest jump between two of them, and the last leg to the move's end point. Over `MAX_STEP_PX`, the move counts as unpaced and logs "the page saw the pointer jump N px". That catches a frame in a closed shadow root, and anywhere else the page gets no pointer events. It measures distance rather than counting events, so Chromium's merging of moves within a frame doesn't matter.
   - **Typing is capped like a move.** Each character is held `min(STEP_MS, MOVE_CAP_MS / characters)`, with a longer delay from the spec kept.
   - **Native drags:**
     - boundary events right after a `pointercancel` are skipped until a real pointer event comes;
     - the overlay follows `drag` as well as `dragover`, which between them come at every step;
     - a drag event at exactly (0, 0), a browser's "no position", is skipped.
   - **The header** gives the key-timing caveat, `insertText` as one action like a paste, the cap and the kept delay, and the closed-root case as caught for moves (a press or key into one still counts as sent). It also says a frame narrower than a step is stepped over like anything else.
2. **`bundles/factory/tree/browser_probe.mjs` and `browser_check.py`:**
   - **The claims page gains a frame inside a closed shadow root.** `film-frames` gains `closed-across`, which must count as unpaced, by the jump the page saw.
   - **A new required check, `film-typed`:** `mouse+keys` types "abcd", and the keys must arrive at least half of `STEP_MS` apart.
3. **`process/factory.md`:**
   - **D6 rule 4** lists `closed-across` and `film-typed`.
   - **Rule 7:**
     - the page-seen jump;
     - the closed-root case;
     - typing's cap, the key-timing caveat and `insertText`;
     - `drag`, `dragover` and the cancelled boundary events.

   Mirror rule 5 is unchanged.
4. **Tests:**
   - `tests/test_evidence_film.py`:
     - the stand-in answers the watch with a jump a test sets;
     - a 204 px jump makes a move unpaced, and an 18 px one doesn't;
     - 40 typed characters share `MOVE_CAP_MS`.
   - `tests/test_browser.py`: the verdict fixtures gain `closed-across` and `film-typed`, `film-typed`'s failure form fails, and the stale fixture is corrected.

**Proof:**
- **The bundle's own tests:** `test_evidence_film` (19) and `test_browser` (66, 3 skipped) pass.
- **In a real Chromium** (Playwright 1.61.1, locally):
  - **Shadow-root frames:** a move across a frame in a closed shadow root reads "full speed", with a 193 px jump seen. An open root is still caught by its step points.
  - **Native drags:** before the drag fixes, the native drag read as a 263 px jump, then 53 px. After them, three runs out of three kept the claim, and the drop still happened.
  - **Every earlier script gave the same counts as before:** the honest gestures, the locator cases, the frames, a click that loads a page, typing at 83 to 85 ms a key, and the architect's real, real4 and real5 cases.
- **The new probe against older modules fails as it should:** against v2.12.5, `closed-across` reads wrong; against v2.12.4, `film-typed` reads unspaced at 1 ms.
- **On the browser host, by hand,** from the runner host with a 1.61.1 client against the 1.61 front end (Chromium 149.0.7827.55, WebGL on the M1), three runs:
  - all nine film checks passed each time;
  - `film-frames` passed its eleven cases;
  - `film-typed`'s shortest gap was 84 to 86 ms, and `film-paced`'s 86 to 89 ms.

  `browser_check.py`'s only complaints were the canary credential, which a hand run doesn't hold and smoke supplies.
- **The import's two proofs pass.**

**Rationale:**
- **The page's own view is the last word on what a viewer saw.** Lookups find frames they can reach. A jump in the positions the page received shows the drawn pointer stalled, whatever the cause.
- **A new check finds old faults.** The jump check showed the native drag's corner flick, there since v2.12.2, and the drag's missing `dragover` steps. Both are fixed here rather than tuned around.
- **Release type: patch.** Fixes, stricter smoke checks and wording, with no new export.

---

## 2026-11-24: Typing in a gesture goes a character at a time, and smoke's frame cases get a line of their own

**Origin:** the pilot project's architect re-ran its real-Chromium probes against v2.12.4 while the pilot folded it into its PR #124:
- P10, P13 and S1 to S3 were fixed;
- P11 and P12 were as designed;
- the new probe failed against v2.12.3 as it should.

It sent the remaining low items, and the pilot has no iframes or shadow DOM. CD: "build it as 2.12.5 then we'll merge it into #124" (2026-11-24). The scope was what z-sdlc recommended. It leaves out counting the page's pointermoves against the steps sent, since Chromium merges moves within a frame, and judging a jump from a start inside a frame, which reads "not checked" and is safe.

**What happened:**
- **`keyboard.type` paced one keystroke, not the string.** It waited `PRESS_MS` once, then Playwright typed every character at full speed, and the call counted as one paced input. So a typed string could sit under "filmed at a person's pace".
- **Smoke checked a click back out of a frame only through the stand-in.** Its reason check only tested that a reason was present. Nothing in smoke checked that a bare `down` is judged by where the pointer is.
- **Wording:**
  - the header and rule 7 said "into or across a frame", though only the step points are checked;
  - they didn't say what a frame in a closed shadow root costs;
  - rule 4's smoke bullet said keys into the shadow-hosted frame count as unpaced, though keys alone are not checked, and only a locator key after them is unpaced;
  - the probe's comment above `CLAIMS_PAGE` listed only the first cases.

**Changes made:**

1. **`bundles/factory/tree/evidence_film.mjs`**:
   - **Inside a gesture, `keyboard.type` passes Playwright's own `delay`** (`STEP_MS`, or the spec's own if longer), so a typed string goes a character at a time.
   - **The header:**
     - says only the step points are checked, so a frame narrower than a step is missed;
     - says what a closed-root frame costs: a move across it stays paced while the pointer stalls, and a press or key into it counts as sent;
     - gives typing's pace.
   - **The crossing log** reads "a step point lands on a frame".
2. **`bundles/factory/tree/browser_probe.mjs` and `browser_check.py`:**
   - **Smoke's cases split into two required lines,** so each fits the probe's 300-character line: `film-claims` for the cases without a frame, and `film-frames` (new) for the ten with one.
   - **A case can require a reason to be absent.**
   - **New cases:**
     - `mouse+keys` gains a bare `down` and `up` where a move ended;
     - `click-out`: a click just inside the frame, then back out. It must be not checked and log no "didn't send";
     - `down+locator`: a bare `down` over the frame, then a locator click, must count as unpaced, since the `down` was left out of the sent count.
   - **The comment above the page** describes the cases as they are.
3. **`process/factory.md`:**
   - **D6 rule 4** lists both lines' cases, with "keys into it, then a locator key".
   - **Rule 7:** the step points, the closed-root cost, and typing's pace.
   - **Costs** counts each typed character's hold.
   - Mirror rule 5 is unchanged.
4. **Tests:**
   - `tests/test_evidence_film.py`: typing inside a gesture passes `delay: STEP_MS` (or a longer one given), and outside it passes nothing.
   - `tests/test_browser.py`: the verdict fixtures carry both lines, and `film-frames`' failure forms fail.

**Proof:**
- **The bundle's own tests:** `test_evidence_film` (19) and `test_browser` (66, 3 skipped) pass.
- **In a real Chromium** (Playwright 1.61.1, locally):
  - typing "abcd" inside a gesture put keydowns 82 to 83 ms apart, against 0 to 1 ms outside one;
  - the click-out case against v2.12.3 counted a press as unpaced, with "didn't send", and against this module made no claim and logged no such reason.
- **The new probe against the v2.12.3 module** gives `film-frames wrong`. Before its 300-character line ends it lists across (for v2.12.3's older log wording), shadow-across, shadow-key+locator and far-click; click-out's failure there was shown on its own, above.
- **On the browser host, by hand,** from the runner host with a 1.61.1 client against the 1.61 front end (Chromium 149.0.7827.55, WebGL on the M1), three runs:
  - all eight film checks passed each time;
  - `film-claims` read mouse+keys 8/0/0, locator-click 1/1/0, dblclick+locator 2/1/0;
  - `film-frames` passed its ten cases;
  - `film-paced`'s shortest gap was 86 to 89 ms.

  `browser_check.py`'s only complaints were the canary credential, which a hand run doesn't hold and smoke supplies.
- **The import's two proofs pass.**

**Rationale:**
- **Typing is part of what CD watches.** A string that appears at once under "at a person's pace" is the claim the filmed pass exists to make true. Playwright's own `delay` paces it with no new code path.
- **A reason that mustn't appear is as much a check as one that must.** The click back out of a frame was fixed by what it no longer logs.
- **Release type: patch.** A fix, stricter smoke cases and wording, with no new export.

---

## 2026-11-24: Frames are found inside open shadow roots, a click is judged by where it lands, and a jump into a frame reads as a jump

**Origin:** the pilot project's architect re-ran its real-Chromium probes against v2.12.3 while the pilot folded it into its PR #124. F, F2, C, C-xsite, K and H were fixed, and the new smoke probe passed in its Chromium 149. It sent new findings; the pilot's client has no frames, so none affected #124. CD said yes to building them (2026-11-24).

**What happened:**
- **A frame inside a shadow root escaped every frame check.** `document.elementFromPoint` and `document.activeElement` stop at the shadow host, not the iframe inside it. The architect's cases:
  - S1: a paced move across such a frame claimed paced while the drawn pointer stalled;
  - S2: keys into it hid a locator key;
  - S3: a press into it hid a locator click.
- **"Into a frame" was decided by where the pointer started, not by the click's target.** A click from inside a frame back out wasn't counted as sent, though the page received it. P10 then logged "didn't send (a locator action?)" and claimed full speed, blaming a locator action that never happened.
- **A click far into a frame logged "not checked", not "jumped".** The frame check ran before the jump check (P13).
- **Smoke had no real-browser case for keys or presses into a frame.** The unit stand-ins set those flags themselves.
- **The docs didn't say how frame interactions end.** One press or key into a frame leaves the whole video with no claim, and a move from inside one makes it "full speed" (P11, P12).

**Changes made:**

1. **`bundles/factory/tree/evidence_film.mjs`**:
   - **The overlay's frame lookups go down through open shadow roots**, both by point (`shadowRoot.elementFromPoint`) and by focus (`shadowRoot.activeElement`). A frame inside a closed root reads as its host, and the header lists it as unseen.
   - **A click with a target is judged by where it lands; a bare `down` by where the pointer is.** A click back out of a frame is counted as sent. Its start over the frame is still not checked, so the claim is none rather than a false "full speed".
   - **The jump check runs before the frame check.** A click far into a frame reads as a jump.
   - **The header and the crossing log** say "into or across a frame". The header says that one press or key into a frame leaves the whole video with no claim, and that a move from inside one makes it "full speed".
2. **`bundles/factory/tree/browser_probe.mjs`:** the claims page gains an input in its frame and a second frame inside an open shadow root. `film-claims` gains five cases:
   - a key into the frame, then a locator key;
   - a click into the frame, then a locator click;
   - a move across the shadow-hosted frame;
   - keys into the shadow-hosted frame, then a locator key;
   - a click far into the frame.

   The eleven cases fit in the probe's 300-character line.
3. **`process/factory.md`:**
   - **D6 rule 4** lists the new cases.
   - **Rule 7:**
     - "into or across a frame";
     - what decides whether a press or key went into a frame;
     - the per-page outcome, and to keep the bug's gesture out of frames where the app allows;
     - open shadow roots are searched, closed ones aren't.

   Mirror rule 5 is unchanged.
4. **Tests:**
   - `tests/test_evidence_film.py`: the stand-in's click reaches the page's counts unless its target is over a frame. New cases: a click back out of a frame, which counts as sent with no "didn't send", and a click far into one, which jumped.
   - `tests/test_browser.py`: the verdict fixtures gain the five cases.

**Proof:**
- **The bundle's own tests:** `test_evidence_film` (18) and `test_browser` (66, 3 skipped) pass.
- **The architect's `real5.mjs`, against this module in a local Chromium** (read before running: it starts a local Chromium and a local web server):
  - P10 makes no claim, without blaming a locator;
  - P11 reads "full speed", for its move out of the frame;
  - P12 makes no claim;
  - P13 jumped;
  - S1, S2 and S3 read "full speed", with their reasons.
- **The new probe against the v2.12.3 module fails as it should:** `film-claims wrong`, with shadow-across 3/0/0, shadow-key+locator 1/0/0 and far-click-frame 0/0/2. (across-frame also read wrong there, since v2.12.3's log used the old wording.)
- **On the browser host, by hand,** from the runner host with a 1.61.1 client against the 1.61 front end (Chromium 149.0.7827.55, WebGL on the M1), three runs:
  - all seven film checks passed each time;
  - `film-claims` passed all eleven cases;
  - `film-paced`'s shortest gap was 88 to 89 ms.

  `browser_check.py`'s only complaints were the canary credential, which a hand run doesn't hold and smoke supplies.
- **The import's two proofs pass.**

**Rationale:**
- **A press goes where it lands, so that's where it's judged.** Judging a click by its start blamed a locator action for a click the page had in fact received.
- **A frame in a shadow root is the same frame.** Looking through open roots brings it under the same rules. A closed root can't be looked into, so it's stated, not guessed at.
- **Release type: patch.** Fixes, stricter smoke cases and wording, with no new export.

---

## 2026-11-24: A double-click counts once, a move across a frame runs unpaced, and presses and keys into a frame leave no slack

**Origin:** the pilot project's architect ran the v2.12.2 module in a real Chromium (Playwright 1.61.1, headless) while the pilot folded it into its PR #124. Every v2.12.1 finding checked out: 8c fixed for same-origin and cross-site frames, 8h's key counts exact, the caption cleared. It sent new findings; the pilot has no iframes or double-clicks, so none affected #124. CD: "do it" (2026-11-24).

**What happened:**
- **A double-click was counted twice.** Playwright's client `Mouse.dblclick` calls `this.click(x, y, { ...options, clickCount: 2 })`, which is the module's own patched `click`. So a double-click allowed 4 presses where the page received 2, checked the pointer twice and waited 800 ms. The architect's run F2: a double-click then two locator clicks at the pointer still claimed paced.
- **A paced move across a frame was claimed paced.** The top page sees none of the pointer inside a frame, so the drawn pointer froze for about 480 ms, then jumped 210 px (runs C and C-xsite).
- **Presses and keys into a frame left slack.** They counted as sent, but the top page never received them, so as many foreign ones could hide. Run K: `type("ab")` into a frame's input, then two locator keys in the top page, claimed paced.
- **Smoke left the browser-dependent cases out.** It didn't cover the frame-entry fix, the caption or a double-click, and its locator case passed whichever check fired.
- **Wording:** the header said a wheel waits `PRESS_MS`; it waits `STEP_MS` before and after. It also didn't state the frame limits above.

**Changes made:**

1. **`bundles/factory/tree/evidence_film.mjs`**:
   - **A double-click goes through Playwright's click once.** The module's `dblclick` counts, checks and waits, then lets Playwright's own `dblclick` call the patched `click` uncounted. The trace keeps Playwright's "Double click".
   - **A move whose path crosses a frame runs unpaced.** One call to the overlay's `check` asks whether any step point is over a frame.
   - **A press over a frame, or a click aimed into one, is left out of the sent count and marked not checked.** So is a key sent while the focus is in a frame (`check` reports `document.activeElement`).
   - **The header** gives the wheel's real wait and states the frame cases.
2. **`bundles/factory/tree/browser_probe.mjs` and `browser_check.py`:**
   - **`film-claims` checks each case's logged reason as well as its counts.** It gains:
     - a double-click, then a locator click at the pointer;
     - a locator click in the frame, then a move;
     - a move across the frame.

     The frame click now approaches the frame's edge and clicks just inside, since a move into the frame would cross it. The six cases fit in the probe's 300-character line, failing cases first.
   - **A new required check, `film-caption`:** by the strip's pixels, the "Watch" caption shows during the gesture and is gone after it.
3. **`process/factory.md`:** D6 rule 4 lists the cases and `film-caption`. Rule 7 adds the frame crossing, and presses and keys into a frame left out of the counts. Mirror rule 5 is unchanged.
4. **Tests:**
   - `tests/test_evidence_film.py`:
     - the stand-in's `dblclick` calls its `click` as Playwright's does;
     - presses over a frame and keys into one never reach its counts;
     - new cases: a double-click, a double-click then two locator clicks, a path across a frame, a click into a frame, and typing into a frame with and without locator keys after it;
     - a double-click goes through `click` once and waits once.
   - `tests/test_browser.py`: the verdict fixtures gain the new `film-claims` line and `film-caption`, and their failure forms fail.

**Proof:**
- **The bundle's own tests:** `test_evidence_film` (18) and `test_browser` (66, 3 skipped) pass.
- **The architect's four scripts, against this module in a local Chromium** (read before running: each starts a local Chromium and a local web server):
  - F2 now reads "full speed", with the "didn't send" reason.
  - C and C-xsite run unpaced, with "crosses a frame".
  - K reads "full speed".
  - A, B, A-xsite and B-xsite stay fixed.
  - The hover that comes back (G, B4) is the stated limit.
- **The new probe against the v2.12.2 module fails as it should:** `film-claims wrong`, with dblclick+locator 3/0/0 and across-frame 2/0/0, each logging nothing.
- **On the browser host, by hand,** from the runner host with a 1.61.1 client against the 1.61 front end (Chromium 149.0.7827.55, WebGL on the M1), three runs:
  - all seven film checks passed each time;
  - `film-claims` read mouse+keys 7/0/0, locator-click 1/1/0, dblclick+locator 2/1/0, frame-click 1/0/2, frame-locator+move 0/1/0, across-frame 1/1/0;
  - `film-caption` was cleared;
  - `film-paced`'s shortest gap was 87 to 88 ms.

  `browser_check.py`'s only complaints were the canary credential, which a hand run doesn't hold and smoke supplies.
- **The import's two proofs pass.**

**Rationale:**
- **The probe has to fail the module it replaces.** A check that passes whichever rule fires can't tell a fixed bug from a lucky one. So `film-claims` now names the reason it expects, and was run against v2.12.2 to see it fail.
- **A frame is a place the top page can't see.** What goes into one is left out of the counts rather than trusted, so it can neither hide a foreign input nor vouch for a pace no one could watch.
- **Release type: patch.** Fixes, stricter smoke checks and wording, with no new export.

---

## 2026-11-24: The "Watch" caption ends with its gesture, a locator move into a frame is seen, and keys are counted as Playwright sends them

**Origin:** the pilot project's reviewers re-ran their probes against v2.12.1 while folding it into its PR #124, where #49 gets `; filmed at a person's pace where captioned "Watch"`. Their cases 2b, 7, the 2-step long move, 8a/8b and 9b were fixed; they sent what was left. CD: "build and release" (2026-11-24).

**What happened:**
- **The "Watch" caption outlived its gesture.** `gesture()` set it and never cleared it, so an input after the gesture sat under "Watch" until the next step's caption, and the claim's wording rests on that caption.
- **A locator action into a frame went unseen.** The top page's last pointer event was from before the frame, so the module's start check passed, and the film interpolated from the wrong point. Reproduced here in a real Chromium: the top page received `pointerout` and `pointerover` at the frame's entry point (450, 280), while the module still checked against (100, 100).
- **The sent counts had slack that hid locator keys.** `press("+")` counted 2 and sent 1. `type()` counted every character, though Playwright inserts characters that aren't on its US layout with no key. In the reviewers' probe 8h, three typed characters hid two locator keys.
- **The new checks didn't run in smoke.** The tally, the document id and the frame test ran in a local Chromium, the same build as the browser host's, but `factory-smoke`'s film checks covered harmlessness and pacing only.
- **Wording:**
  - the header said nothing of a hover that goes out and back, or of actions that make no press, key or move;
  - it didn't say the counts are upper bounds;
  - the "not checked" list left out a press on a page that hasn't seen the pointer;
  - § After migrating said a helper "needs nothing" when the words change, which isn't so for one that accepts only the words it knows.

**Changes made:**

1. **`bundles/factory/tree/evidence_film.mjs`**:
   - **The gesture's end clears its "Watch" caption.** It leaves a step caption recorded inside the gesture alone, and gives an enclosing gesture's caption back.
   - **The overlay also follows `pointerover` and `pointerout`,** which still say where the pointer went when it enters a frame. So a locator action into a frame reads as a move outside `page.mouse`, the next move runs unpaced, and the film sends the proof's points.
   - **Keys are counted as Playwright sends them:**
     - a chord split as Playwright splits it, so `"+"` alone is one key and `"Control++"` two;
     - only typed characters on its US layout: printable ASCII, and `\n` or `\r` for Enter.
   - **The header** says the counts are the most the calls could cause, lists what the module can't see at all (a hover out and back, `fill`, `selectOption`, `focus`, `setInputFiles`, `dispatchEvent`, anything inside a frame), and says unpaced outweighs unchecked. The "not checked" log names a page that hasn't seen the pointer since it loaded.
2. **`bundles/factory/tree/browser_probe.mjs` and `browser_check.py`:** a new required check, `film-claims`. It runs a filmed context on a page of its own with a button, an input and a frame:
   - a gesture made with `page.mouse` and `page.keyboard` (moves, clicks, typing, a chord) must count as paced;
   - a locator click where the pointer already is must count as unpaced;
   - a click over the frame must count as not checked.
3. **`process/factory.md`:**
   - **D6 rule 4** lists `film-claims`.
   - **Rule 7:** the counting and its slack, the not-checked cases, the caption clearing, `pointerover` and `pointerout` for frames, and what the module can't see at all.
   - **§ After migrating:** a helper that accepts only the words it knows adds the new ones.
   - Mirror rule 5 is unchanged.
4. **Tests:**
   - `tests/test_evidence_film.py`:
     - the stand-in page sends keys as Playwright does;
     - `press("+")` then a locator key, and off-layout typing then two locator keys, count as unpaced;
     - `"Control++"` counts as paced;
     - the caption is cleared, kept when a step replaced it, and given back to an enclosing gesture.
   - `tests/test_browser.py`: the verdict fixtures gain the `film-claims` line, and its failure forms fail.

**Proof:**
- **The bundle's own tests:** `test_evidence_film` (17) and `test_browser` (66, 3 skipped) pass.
- **In a real Chromium** (Playwright 1.61.1, locally):
  - After a locator click inside a frame, a paced move was counted as moved outside `page.mouse`, ran unpaced, and sent Playwright's own points from the frame.
  - Every earlier case gave the same counts: the honest gestures, the locator click and key, the jump, the unplaced start, the iframe, a click that loads a page, and native and pointer-event drags.
- **On the browser host, by hand,** from the runner host with a 1.61.1 client against the 1.61 front end (Chromium 149.0.7827.55, WebGL on the M1), three runs:
  - All six film checks passed each time. `film-claims` counted 6 paced for `page.mouse` and `page.keyboard`, 1 unpaced for the locator click, and 2 not checked for the frame. `film-paced`'s shortest gap was 86 to 87 ms.
  - `browser_check.py` accepted them. Its only complaints were the canary credential, which a hand run doesn't hold and smoke supplies.
- **The import's two proofs pass.**

**Rationale:**
- **The caption is what the claim's words point at,** so it has to end where the gesture does.
- **Counting what Playwright sends is the narrowest bound that's still safe.** It's the same split and the same layout table Playwright uses, so an honest gesture never reads as foreign, and there's no slack left for a foreign key to hide in.
- **The checks run where the stages run.** `film-claims` puts the tally, the document and the frame test on the browser host at every smoke run, so a browser that stops counting is caught there, not in a video's claim.
- **Release type: patch.** Fixes, a stricter smoke check and wording, with no new export.

---

## 2026-11-23: The pace claim sees locator presses and keys, judges jumps by distance, and speaks for the gestures

**Origin:** the pilot project's adoption of v2.12.0 in its PR #124. Its reviews found more ways `paceClaim` could vouch for a pace the video didn't show, and its session sent them here. Items 1 to 3 were reproduced here in a real Chromium. CD said yes to building them, to a 40 px jump distance, and to rewording the claim for the gestures (2026-11-23).

**What happened:**
- **A locator press where the pointer already was went unseen.** For example, a stepped move to a button's centre, then `locator.click()`. Every position check passed, the press skipped the 400 ms wait, and the claim stayed "at a person's pace". A key sent through a locator was missed the same way (a stated limit in v2.12.0). Nothing inside an iframe was seen.
- **With no pointer seen in the page, the start was taken as (0, 0).** After a locator click loaded a page, a paced move sent points interpolated from (0, 0), while Playwright's pointer was at the link. So the film sent points the proof didn't, and rule 7 would have read a disagreement between the passes as "depends on speed".
- **A jump was judged by step count.** Two steps across the screen counted as paced.
- **The docs overstated "no claim".** A move whose start can't be checked runs unpaced, and that outweighs anything unchecked. The hint "end the gesture where the page loads" also read as putting the loading click inside the gesture.
- **The claim read as covering the whole video,** though it speaks for the gestures only.

**Changes made:**

1. **`bundles/factory/tree/evidence_film.mjs`**:
   - **Presses and keys are counted.**
     - The overlay counts the trusted `pointerdown` and `keydown` events its document receives, and gives each document an id.
     - The module counts the most each of its calls can cause: a click's `clickCount`, 2 for a `dblclick`, 1 for a `down`, one per `+`-joined key of a `press`, one per character typed.
     - At the gesture's end, more seen than sent counts as unpaced. A different document there counts as unchecked.
   - **An unseen start is unknown.** A move on a page that hasn't seen the pointer runs unpaced, logging "place it with page.mouse outside a gesture first, and end a gesture before the input that loads a new page".
   - **Jumps are judged by distance.** A move with a step longer than `MAX_STEP_PX` (40, new), or a click that far from the pointer, counts as unpaced. This replaces the one-step rule; the paced loop is unchanged.
   - **Frames.** A check whose tracked point is over a frame element is unchecked, so it makes no claim either way. The overlay runs in the top document only.
   - **Native drags.** A native HTML drag (`draggable`) stops the page's pointer events until the drop, so the end check read the drag's start and called an honest gesture "full speed", and the drawn pointer froze. Found here while checking this release. The overlay now follows `dragover` during a drag: passively, with no `preventDefault`.
   - **`paceClaim`'s words** now say what they cover:
     - `; filmed at a person's pace where captioned "Watch"`;
     - `; filmed, but a move captioned "Watch" ran at full speed`;
     - "" as before.
   - **The header** lists what counts as unpaced and what makes no claim.
2. **`process/factory.md`**:
   - **D6 rule 7** lists what counts as unpaced and what can't be checked, says a move can't be left unchecked, and gives the spec's shape:
     - place the pointer with `page.mouse` outside any gesture;
     - inside it, only `page.mouse` and `page.keyboard`, with steps of at most 40 px;
     - end it before the input that loads a new page.
     It also gives `paceClaim`'s new words.
   - **§ After migrating:** a helper that takes the words from `paceClaim` needs nothing, and each gesture's step lengths are checked.
   - **§ Reproducing in a browser rule 5**, mirrored into `sdlc-reproduce`, `sdlc-implement` and `sdlc-revise`: the same shape, and what each log means.
3. **`tests/test_evidence_film.py`**:
   - The stand-in page now reports what the overlay does: presses, keys, its document and whether the pointer is over a frame.
   - The claim test covers 20 cases. New ones include:
     - a click within a step;
     - a chord and typing;
     - a locator click where the pointer is, and a locator key;
     - two steps across the screen;
     - an unplaced start;
     - a move after a load;
     - a click over a frame.

**Proof:**
- **The bundle's own tests:** `test_evidence_film` (16) and `test_browser` (66, 3 skipped) pass.
- **In a real Chromium** (Playwright 1.61.1, locally):
  - **Honest gestures kept the claim**, and the overlay's counts matched what the module sent: a stepped move then a click, a double-click and a triple click, a click then a chord and typing, and a drag.
  - **Counted as unpaced:** a locator click where the pointer was, a locator key, two steps across the screen, and an unplaced first move.
  - **No claim:** a gesture onto an iframe, and a click that loaded a page.
  - **A native drag:** before the `dragover` fix, all runs read "full speed". After it, three runs out of three kept the claim and the drop still happened. A drag made with pointer events kept the claim before and after.
- **The new words pass the pipeline.** A manifest whose video `shows` ends with the new claim was packed by `evidence.py` with nothing dropped, and the report escapes the quotes. The PR text's `literal()` backslash-escapes them, so they render as written.
- **The pilot's #49 is unaffected.** Its spec places the pointer with `page.mouse` before its gesture, and its 12 logged steps are about 35.8 px each, under 40.
- **The probe's film checks, locally:** all five passed (shortest gap 82 ms) and nothing was logged.
  - This is the first change to the overlay's page-side script since the browser host's hand run. It gained passive `keydown` and `dragover` listeners, two counters and a document id.
  - The five checks ran in a local Chromium only, the same build the host's front end serves.
  - `browser_probe.mjs`, `browser_check.py` and the paced loop didn't change, and no timing logic did either, so the host wasn't run by hand again.
- **The import's two proofs pass.**

**Rationale:**
- **Counting what the page received closes what positions can't.** A press or key needs no movement, so only the page's own record of its input shows one the module didn't send. Upper bounds on what the module sent keep an honest gesture from reading as foreign.
- **A step's length is what a viewer sees.** 40 px is about a button's height: a pointer that moves further between two held frames is drawn at points, not travelling. The probe's 8-step move takes 37.5 px steps.
- **Release type: patch.** It strengthens existing checks and rewords `paceClaim`'s output. `MAX_STEP_PX` is a constant, not a call a helper makes.

---

## 2026-11-23: "Filmed at a person's pace" now means the pointer travelled, and the module says it

**Origin:** the pilot project's adoption of v2.11.0. Reviews of its `paceCounts` port found two ways the counts could still back a false "filmed at a person's pace". An architect drove the real module with a stand-in page, and the pilot's session sent the findings here. CD: "do it, but just a minor release, no patch" (2026-11-23).

**What happened:**
- **A pointer action that went around `page.mouse` inside a gesture went uncounted.** Only `mouse.move` checked whether the module knew where the pointer was.
  - `click`, `dblclick` and `down` counted themselves as paced. `click` also reset the module's known position, which hid an earlier locator move.
  - A locator action after the gesture's last `page.mouse` call was never seen.
  - Reproduced here, each as `{gestures: 1, paced: 1, unpaced: 0}`: a locator hover then `page.mouse.click`, and a stepped move then a locator click.
- **A jump counted as paced.** A one-step `page.mouse.move(x, y)` (Playwright's default) and a `click(x, y)` away from the pointer both go to their target in one step. The module held them, so they counted as paced, but the drawn pointer jumped rather than travelled.
- **Every helper restated the rule** "paced > 0 and unpaced = 0", so each copy could drift.

**Changes made:**

1. **`bundles/factory/tree/evidence_film.mjs`**:
   - **Pointer checks.** Inside a gesture, `click`, `dblclick` and `down` check where the pointer is before they press, as a move already did. The gesture checks once more when it ends. A mismatch counts as unpaced.
   - **Jumps.** A one-step move that goes more than a pixel, or a click aimed more than a pixel from the pointer, counts as unpaced. It's still held, and the paced loop is unchanged.
   - **Logs.** Each case logs "[film] a move ran unpaced: ...", saying which case it was and how to fix the gesture.
   - **What can't be checked makes no claim either way.** A page that hasn't seen the pointer since it loaded (a click that loaded a new page, say), or that can't be asked, counts as `unchecked` (a new count in `paceCounts`) and logs "[film] not checked: ...".
   - **`paceClaim(page)`** (new) returns what the video's `shows` ends with:
     - "; filmed at a person's pace" when an input was paced and every check passed;
     - "; filmed, but a move ran at full speed" when one ran unpaced;
     - "" when a check couldn't be made or nothing was paced.
     `paceCounts` stays.
   - **The limit, stated in the header:** a key sent through a locator moves no pointer, so it isn't seen.
2. **`process/factory.md`**:
   - **D6 rule 7:**
     - A gesture's inputs are made with `page.mouse` (moves in steps, presses where a move ended) and `page.keyboard`.
     - What counts as unpaced, what can't be checked, and the locator-key limit.
     - A spec places the pointer with `page.mouse` before the gesture.
     - A helper ends `shows` with `paceClaim`, so the rule lives in the module.
   - **§ After migrating:** a helper that worked the suffix out itself moves to `paceClaim`, and a locator action or jump in a spec's gesture now keeps its video from claiming the pace.
   - **§ Reproducing in a browser rule 5**, mirrored into `sdlc-reproduce`, `sdlc-implement` and `sdlc-revise`:
     - only `page.mouse` and `page.keyboard` inside a gesture, with moves in steps and presses where a move ended;
     - the pointer is placed with `page.mouse` before the gesture;
     - a "ran unpaced" log means fixing the gesture, and a "not checked" log needs no fix.
3. **`tests/test_evidence_film.py`**:
   - The stand-in page now sees the pointer where Playwright's mouse sends it, as the overlay does. A test sets that position itself to stand for a locator action.
   - `paceClaim` is checked across ten cases:
     - a stepped move, and one followed by a click there;
     - a locator hover then a click, or then a press;
     - a stepped move then a locator click;
     - a one-step move across the page, and one in place;
     - a click away from the pointer;
     - keys only, and an empty gesture;
     - a click that loads a new page, a page that can't be asked mid-load, and a move after a load.
   - A page nobody filmed gets "".

**Proof:**
- **The bundle's own tests:** `test_evidence_film` (16) and `test_browser` (66, 3 skipped) pass.
- **In a real Chromium** (Playwright 1.61.1, locally): the same cases gave the same counts and claims.
  - A stepped move to a fractional point, a stepped move then a click there, and a stepped move then a click and typing were all paced.
  - A locator hover then a click, a stepped move then a locator click, and a one-step move across the page were all unpaced, each with its log.
  - **A paced stepped move then a click on a link that loads a new page:** a first version counted the end check that couldn't be made as unpaced, so all four runs claimed "a move ran at full speed" for an honest gesture. Split into `unchecked`, all four runs made no claim.
- **The probe's film checks, locally:** all five passed (shortest gap 82 and 83 ms over two runs) and nothing was logged. `browser_probe.mjs`, `browser_check.py` and the paced loop didn't change, so the browser host wasn't run by hand again.
- **The import's two proofs pass.**

**Rationale:**
- **The claim has to be one a viewer could check.** "At a person's pace" means the pointer was drawn travelling at that pace, not only held back.
  - The module says it only when it can vouch for every pointer input in the gestures.
  - It says "a move ran at full speed" only when it saw one, since that sends the stage to fix the gesture.
  - When it can't check, it says nothing about pace.
- **Release type: minor**, as CD chose. `paceClaim` is a new export that helpers call.

---

## 2026-11-23: A filmed pass no longer costs the proof its evidence, and a helper can tell whether it paced

**Origin:** the pilot project's adoption of v2.10.0. Reviews of its evidence-helper port found four gaps on z-sdlc's side, and its session sent them here. CD: "build the fixes and release it" (2026-11-23).

**What happened:**
- **The filmed pass could wipe the proof's evidence.** The project's helper empties `.factory/evidence/` when each run starts, and `with-browser --film` kept nothing first. This went wrong in two cases:
  - When the filmed pass didn't run cleanly, the PR shipped that run's files.
  - When the bug showed only in the proof, rule 7 reported `reproduced` but shipped a film that didn't show it. The proof's video that did show it was gone.
- **`gesture()` didn't tell the caller whether it paced.** When the start wasn't known, the module ran the move unpaced and only logged to stderr, so a helper couldn't key "; filmed at a person's pace" on what happened.
- **The module counted text in UTF-16 units; `evidence.py` counts code points.** So a label with emoji that the manifest accepts could be refused, and a long caption's cut could split a surrogate pair. The module also accepted a no-break space, which Python's `isprintable` refuses.
- **Loading the module from vitest** (which can't `import()` a file outside the project) takes `createRequire`, which needs Node 22.12 or later. Nothing said so.

**Changes made:**

1. **`bundles/factory/tree/with-browser`**:
   - **`--film` keeps the proof's folder** as `.factory/proof-evidence/` before the filmed pass starts. When the proof left no folder, it keeps an empty one.
     - A copy already kept stays, so running the filmed pass again keeps the proof's files, not the first film's.
     - A run without `--film` is a proof, and drops the copy, even when it writes no evidence. So nothing else runs through `with-browser` between the filmed pass and `--ship-proof`.
     - A run whose front end doesn't answer keeps and drops nothing.
     - It works from the repository's top folder (`git rev-parse`, or outside git the nearest folder above that holds `.factory/`), wherever the command runs.
   - **`with-browser --ship-proof`** (new) puts the kept folder back as `.factory/evidence/`, so the proof's evidence ships. It needs no browser host. With nothing kept, it changes nothing and exits 1, since it can't tell whose files the folder holds; running the proof again makes its files the ones that ship.
2. **`bundles/factory/tree/evidence_film.mjs`**:
   - **`paceCounts(page)`** (new) gives the gestures run on a page, the inputs they paced, and the moves that ran unpaced inside them. A move counts as unpaced when its start wasn't known, or when its `steps` isn't a whole number, which now logs too. `gesture` still returns `fn`'s result, and the paced loop is unchanged.
   - **Text is measured as `evidence.py` measures `shows`:** in code points, and printable as Python's `isprintable` means it (no space but the plain one). A long caption is cut by code points.
   - The header notes the `createRequire` route and that it needs Node 22.12 or later.
3. **`process/factory.md`**:
   - **D6 rule 7:**
     - The filmed pass's evidence ships unless it didn't run cleanly or the bug shows only in the proof. Then `--ship-proof` ships the proof's.
     - The keep and drop rules are stated, and so is which folder ships in each outcome.
     - The video's `shows` ends "; filmed at a person's pace" only when `paceCounts` shows a paced input and no unpaced move. When a move ran unpaced it ends "; filmed, but a move ran at full speed" instead.
     - Text is measured in code points, and `createRequire` needs Node 22.12.
   - **Costs** names the kept copy.
   - **§ After migrating** tells CD a helper keys the suffix on `paceCounts`.
   - **§ Reproducing in a browser rule 5**, mirrored into `sdlc-reproduce`, `sdlc-implement` and `sdlc-revise`:
     - when `--ship-proof` ships the proof's files;
     - nothing runs through `with-browser` between the filmed pass and `--ship-proof`, and when it fails the proof runs again;
     - a "[film] a move ran unpaced" log means the gesture is moved with `page.mouse` in whole steps and filmed again;
     - after `--ship-proof` the folder's files are the proof's, the run to cite.
4. **Tests:**
   - `tests/test_browser.py`:
     - a filmed pass keeps the proof's files, and a second one keeps them too;
     - `--ship-proof` puts them back, and fails, changing nothing, when nothing is kept;
     - a run between the filmed pass and `--ship-proof` drops the copy, and `--ship-proof` then fails rather than ship the film's files as the proof's;
     - outside git, the top folder is the one that holds `.factory/`;
     - a new proof replaces the copy;
     - a proof that left no evidence ships none;
     - a run that never starts keeps and drops nothing.
     - The wrapper's tests run from a folder of their own, and a stale comment about the browser host's run is corrected.
   - `tests/test_evidence_film.py`:
     - 300 emoji are accepted and 301 refused;
     - a no-break space and a lone surrogate are refused;
     - a long caption is cut to whole characters;
     - `paceCounts` counts paced inputs, an unknown start and a fractional `steps`.

**Proof:**
- **The bundle's own tests:** `test_evidence_film` (15) and `test_browser` (66, 3 skipped for socat and a project's `factory.json`) pass. They ran on macOS; `with-browser`'s new paths use only `git`, `cp -a` and `mv`, and run on Linux when a project's CI runs the bundle's tests after migrating.
- **The import's two proofs pass:** the incubator takes the bundle unchanged, and an empty project renders all 19 templates and passes every test.
- **The probe's film checks, locally:** run against Playwright 1.61.1's own server with the changed module, all five passed (shortest gap 83 ms).
  - `browser_probe.mjs`, `browser_check.py` and the paced loop didn't change, so the browser host wasn't run by hand again. Its run of v2.10.0 stands for the timing.
- **`createRequire` of the module** loads it on Node 22.23. Node 22.12's release notes put `require()` of an ES module on by default, except one with top-level await.

**Rationale:**
- **The proof's evidence is the stage's fallback, so it's kept mechanically.** The exit code can't say which pass ships, since a reproducing spec fails on purpose. So the agent decides, and one command (`--ship-proof`) carries out the decision.
- **Release type: minor.** It adds contract surface: a `with-browser` mode the stages call, and a module export that helpers key on.

---

## 2026-11-23: The factory films a spec's last run at a person's pace, with the pointer drawn, so CD can follow it

**Origin:** CD, on the pilot project's evidence for a pointer bug: "i want to be able to read this report, watch the video and understand what's happening. things move fast (expected since it's just code running) but it's not human-like, and thus somewhat unverifiable for me looking at the change", and "i dont think the screenshots & annotations line up with what's actually happening". The pilot's session measured the runs and asked for a design. z-sdlc brought options (design `factory-evidence-legibility`), and CD chose a filmed pass after the proof, as bundle code (2026-11-23).

**What happened:**
- **Playwright doesn't draw the pointer** in `recordVideo` or a screenshot, so a caption like "pointer settled on the cell" couldn't be checked against the picture.
- **The gesture couldn't be followed.** A stepped `page.mouse.move` sends its steps back to back: in Playwright 1.61.1's source, the server's `Mouse.move` loops with no wait. So a step takes only as long as the browser takes the input: 5 to 18 ms on a light page, about 50 ms on the pilot's canvas board. A state that lasts one step, like the popup opening while the pointer crosses the button, shows for a frame or two at most. The fix run's popup opened and closed between frames, and its video showed no change in its last 19 s.
- **Playwright's own annotation feature can't fix it.**
  - `showActions` awaits its duration (500 ms) before every input call. For a stepped move it fires once, with the end point, so its cursor glides to the end and the real steps then run undrawn.
  - `showChapter` blocks for its duration plus a 300 ms fade, and blurs the page.
- **The evidence itself misled.** A run with `--repeat-each=3` showed three identical sets of screenshots, and captions described the test's measurements rather than the picture.
- **Rule 7's reason was half wrong.** It said "the trace already marks each action", but on a canvas app the trace's snapshots don't show the board, and the trace doesn't open on a phone.

**Changes made:**

1. **`bundles/factory/tree/evidence_film.mjs`** (new): the filmed pass, which a project's evidence helper loads.
   - **`filmContext(context)`** draws the pointer from the page's own pointer events, a ring on each press, and a caption strip.
     - It lives in a closed shadow root on a `<factory-film>` element under `<html>`, with `pointer-events: none`.
     - Its listeners are passive and capture-phase, and it uses no page timer, so `page.clock` doesn't stop it.
     - After `page.setContent` it listens again, since `document.open()` erases the window's listeners.
   - **`caption(page, text)`** puts a step's words on the picture, cutting text past 300 characters so "Step n: " plus a full `shows` fits.
   - **`gesture(page, label, fn)`** paces the bug's moves and presses: each step of a `page.mouse` move is held 80 ms, at most 1.5 s a move, and a press or key waits 400 ms first.
     - A paced move sends Playwright's own interpolated points, one at a time, each held 80 ms after the browser takes it.
     - Where a locator action moved the pointer since `page.mouse` last did, the start isn't known, so the move runs unpaced and says so.
     - Nothing outside a gesture, or outside the filmed pass, waits.
2. **Only where the project's evidence helper loads the module.** A stage runs the filmed pass only then; otherwise the proof's evidence ships, and the result says the video isn't paced. No helper loads it yet, and the skills reach projects on migration.
3. **`with-browser --film`** sets `FACTORY_EVIDENCE_PACE=1` in a stage that records video. It also exports `FACTORY_EVIDENCE_FILM`, the module's path. `agent_job.sh workspace` installs the module read-only at `/opt/factory`.
4. **`factory-smoke`'s browser probe** checks the overlay on the browser host, and `browser_check.py` requires each check.
   - **What's checked:** the same stepped move, filmed and not, hits the same elements and sends the same pointer coordinates. Each step's hit test is made as the pointer arrives, where the filmed pass draws it, and the points under the drawn pointer and the caption strip are checked after the gesture. An observer of the body sees nothing (`film-hits`, `film-path`, `film-observed`). The pointer is drawn (`film-drawn`), and a filmed gesture's steps reach the page at least 40 ms apart, half the 80 ms hold (`film-paced`). Timing is checked only from below.
   - **How:** smoke copies the module beside the probe.
5. **`process/factory.md`**:
   - **D6 rule 7:**
     - The folder: the evidence helper empties it at each invocation, so the last invocation ships. The trace's limits are stated.
     - The proof runs as CI runs it, unannotated, and a filmed pass runs last. What the module does, and what keeps it harmless.
     - When the two passes disagree on the bug's own check, what each stage reports.
   - **Rule 4** lists the film checks, **Costs** names the second run, and **§ After migrating** tells CD to adopt the module in the project's evidence helper.
   - **§ Reproducing in a browser rule 5**, mirrored into `sdlc-reproduce`, `sdlc-implement` and `sdlc-revise`:
     - captions say what the picture shows, and a measurement may follow, marked;
     - the proof is followed by the filmed pass, and the spec wraps the bug's gesture;
     - a repeated run keeps evidence from its first repeat only;
     - a failing-then-fixed stage films the fixed code.
6. **Tests:**
   - `tests/test_evidence_film.py` (new): against a stand-in page. Only the filmed pass films; nothing waits outside a gesture; Playwright's points are sent one a step; presses wait; an unknown start runs unpaced; the cap; a throwing gesture stops pacing; bad text is refused; `setContent` listens again.
   - `tests/test_browser.py`: `--film` paces only a stage that records video, and the verdict fixtures gain the film lines.

**Proof:**
- **Locally, Playwright 1.61.1 through a `connect` endpoint:**
  - The same 12-step move on a canvas page with a DOM button sent identical pointer coordinates filmed and not, with steps about 83 ms apart instead of 5 to 18 ms. A frame-by-frame look at both videos shows the pointer walking across the board in the filmed one; in the plain one the gesture falls between frames.
  - The probe's film checks all passed.
  - **Under a paused `page.clock`** the pointer is still drawn, but a canvas that paints in `requestAnimationFrame` doesn't repaint: filmed, the pointer swept across four squares while the canvas still showed the first one highlighted, until the spec advanced the clock. Rule 7 says so, and a spec on a paused clock says it in its gesture's label.
- **The import's two proofs pass.**
- **The pilot's real case, filmed locally** (its session, on local branches, nothing pushed): the bug and the fix, each as a proof and then a filmed pass, through a local run-server.
  - **Agreement:** each pair agreed on the verdict: the bug failed both passes and the fix passed both. All 12 points and their hit-test targets were identical within each pair, and the module logged nothing.
  - **The film:** the drawn pointer steps across the board, over the Undo button and onto the target cell, and the captions read in order. The film also showed the bug run's first caption was wrong: the pointer wasn't where it said.
  - **Timing:** the 12-step move took 0.57 s unpaced and 2.3 to 2.5 s filmed, with each step's own round trip about 130 to 160 ms (the trace snapshots each call).
  - **One timing difference that changed no check:** a second update to the popup, about 110 ms after it opened, landed after the pointer had left the button in the proofs, and while it was still on the button in the filmed passes.
  - **What it changed here:** long captions are cut instead of refused, and the rules let the module be loaded from a fixture, since the pilot's import guard refuses it in the helper.
- **On the browser host, by hand** (CD's choice before tagging, 2026-11-23): the probe ran from the runner host against the browser host's 1.61 front end, with a 1.61.1 client.
  - A first version held each step only for what its round trip didn't take, to shorten the pilot's 2.3 s move. There, `film-paced` failed: two steps reached the page 7 ms apart, since part of a round trip's delay can come after the page already has the event.
  - With the whole 80 ms held after each step, all five film checks passed three runs in a row (shortest gap 87 to 88 ms, WebGL on the M1), and `browser_check.py` accepted them. Its only complaints were the canary credential, which a hand run doesn't hold and smoke supplies.
  - The pilot's helper change is on a local branch only.

**Rationale:**
- **The proof stays the stage's outcome,** so the factory still agrees with CI. The filmed pass adds a picture CD can follow, and a second run that can expose speed-dependent behaviour.
- **Disagreements and outcome mapping:** a disagreement counts only on the bug's own check: a timeout, a precondition, or a pixel comparison under the overlay doesn't. CD confirmed the outcome mapping proposed in the design (2026-11-23).
- **Release type: minor.** This adds new contract surface: the `--film` flag, the module, and what an evidence helper calls.
- **The browser-host job gains five required checks** that only a local Chromium has run. `factory-smoke` checks out a project's default branch, which gets them only by migrating to a release, so a browser host first runs them after a tag. Before tagging, the probe is run by hand on the runner host against the browser host, as on 2026-11-20 (CD, 2026-11-23), and the release waits for it to pass.

---

## 2026-11-23: CODEOWNERS covers NuGet's lock files in a dotnet-node project

**Origin:** The pilot project (`dotnet-node`), closing its CODEOWNERS follow-up (handoff `pilot-nuget-lock-file-build-files`). Its software-architect review of the CODEOWNERS change found the gap.

**What happened:** § What CODEOWNERS must cover lists the files a profile's tools load just because they exist. Its `dotnet-node` list had no NuGet lock file, and neither did the guard's samples (`implement_guard.DOTNET_BUILD_FILES`). NuGet's docs ("Locking dependencies"): "Once a project has `packages.lock.json` file in its root directory, the lock file is always used with restore even if the property `RestorePackagesWithLockFile` is not set". While the project's dependencies are unchanged, "it just restores the packages mentioned in the lock file. There is no re-evaluation of package dependencies". Projects that share a folder use `packages.<project_name>.lock.json`. So a lock file a factory commit adds chooses the exact versions restore fetches within the ranges the project already requests, transitive packages included: an older, vulnerable one within range, say. That restore runs in CI and in a revise run's install outside the sandbox. `agent_config` doesn't name the file, so the guard refused it only where a project's CODEOWNERS happened to own it. The pilot had no lock file and no lock-file setting, so nothing it owned covered the name. It now owns both names.

**Changes made:**

1. **`bundles/factory/tree/implement_guard.py`**: `DOTNET_BUILD_FILES` gains `packages.lock.json` and `src/App/packages.App.lock.json`. A `dotnet-node` project's seeded CODEOWNERS test reads them through `profile_build_files`, so on migration it fails until CODEOWNERS owns both names. § After migrating's CODEOWNERS item already tells CD to run it.
2. **`process/factory.md`** § Stack Profiles, What CODEOWNERS must cover: the `dotnet-node` list names `packages.lock.json` and `packages.*.lock.json`, and says why. A project that sets a custom path (`NuGetLockFilePath`) owns the file it names too, as `python-node` does an in-tree build backend.
3. **`bundles/factory/tree/tests/test_implement_guard.py`**: the test's list of the globs adds both. So does the proof's CODEOWNERS (`.claude/skills/zsdlc-import-factory/scripts/import_factory.py`). Without the two globs, neither new sample is protected.

**Rationale:** A NuGet lock file is owned the same way as `package-lock.json`, `pnpm-lock.yaml` and `uv.lock`: through CODEOWNERS and each profile's samples, not by name in `agent_config`. That answers the handoff's open question. `agent_config` holds what agents read as instructions, in every profile. The lock files are build inputs of one profile, and the seeded test already makes each `dotnet-node` project own them. Owning `*.csproj` already makes adding a package CD's change. The incubator isn't `dotnet-node`, so its CODEOWNERS needs nothing. The guard and its test go to it with the next hand-back. Release type: patch.

---

## 2026-11-23: Two stale claims left in the security taxonomy's corrected entries: PCI DSS's version and a SOC 2 pen-test minimum

**Origin:** The pilot project's migration to v2.9.9 (handoff `pilot-v2.9.9-migration-two-stale-lines`). The pilot checked each entry v2.9.9 corrected against its 2026-07-13 judges' reasons, not only the lines that release changed. CD asked for the fix to go upstream, and the pilot keeps its removal marks on the two keys until a release has it.

**What happened:**
- **`pci_dss.version`** said "v4.0 (current as of 2024)". The PCI SSC published v4.0.1 in June 2024 and retired v4.0 on 2024-12-31, so v4.0.1 is the only active version. v4.0.1 added and removed no requirements, so the twelve listed under it stand. The sweep's first judge flagged this line, but the tie-break named only the ISO 27001 structure, which v2.9.9 fixed.
- **`evidence_collection.test_result_artifacts`** listed "Penetration test reports (annual minimum for SOC 2)". SOC 2's Trust Services Criteria require no penetration test and set no frequency: CC4.1 names one only as an example in a point of focus. Annual testing is common practice and many auditors expect it, but it isn't a criterion. It's the same kind of error v2.9.9 fixed in that entry's retention period.

**Changes made:**

1. **`knowledge/architecture/security-review-taxonomy.yaml`**:
   - `pci_dss.version` reads v4.0.1, with when it was published and when v4.0 was retired.
   - `retention_period` cites v4.0.1 for Requirement 10.5.1, which reads the same in both versions.
   - The pen-test example says SOC 2 sets no frequency: annual is common practice, and the period should follow the organization's risk assessment.

**Rationale:** The version stays: `retention_period` cites it, and the date of v4.0's retirement tells a reader when to check it again. Neither standard's own text was readable here (the AICPA's criteria and PCI SSC's document library both need an account). The PCI facts come from the PCI SSC's own announcement, and the SOC 2 one from several auditors' and consultants' guides that agree. Release type: patch.

---

## 2026-11-23: An adapter that keeps no agent-context-map skips migrate's map step, and its post-operation check knows the manifest isn't written yet

**Origin:** A check of what `neuroloom-sdlc-plugin` needed after z-sdlc v2.9.0 to v2.9.8, the releases since the plugin last declared support. None of them holds a `[contract-change]`, so the adapter version gate passes, but two of the changes brought out older gaps between the adapter protocol and the one adapter.

**What happened:**
- **§3.3 had no adapter case.** v2.9.6 mapped `agent-communication-protocol.yaml` to `sdlc-compliance-auditor` and added an `sdlc-reviewer` role to `agent-context-map.yaml`, and the same release made §3.3 run for any mapping added to an existing role. A Neuroloom project has no map: its agents search by domain tag, and the plugin's post-operation check 7 fails if the map exists. §3.3 still told the run to read the map and, for a new role, to "add the role section as-is", which can create it. The plugin's transformer leaves §3.3 alone: its rows match `[sdlc-root]/`-prefixed paths, and §3.3 names the map bare. A Neuroloom-backed project's installed copy (v2.2.0) shows it unchanged.
- **The post-operation phase's timing was stated two ways.** `process/adapter-lifecycle-protocol.md`'s phase table says it fires "before final manifest update", and §4.4a runs it before §4.5. The text under the table said "after all mutations are complete", and the plugin's audit read it that way: it expected the new `source_version` and hashes, and a `last_migration` field that §4.5 never writes. So a migration would report false regressions (warn-continue); this was found by reading the docs side by side, not in a run's report. v2.9.6 fixed the same thing for z-sdlc's own audit (§4.4's "The manifest §4.5 is about to write").

**Changes made:**

1. **`skills/sdlc-migrate/SKILL.md`** — §3.3 opens with an adapter delegation line: an adapter that declares `knowledge-update`, in a project with no `agent-context-map.yaml`, means the subsection is skipped and the map is never created. The adapter's handler doc says what stands in for it.
2. **`process/adapter-lifecycle-protocol.md`** — `knowledge-update`'s "What upstream still handles" says the same. `post-operation` says the manifest isn't written yet in a migration, so an adapter checks it against what §4.5 will write (the target tag, the new hashes).

**Rationale:** Conditioning the skip on the map's absence, not only on the adapter, keeps an adapter that does keep a map on the ordinary path. The plugin's paired changes (its audit compares against what §4.5 will write, its handler tells a migration to skip §3.3's map updates, a mapping row for the auditor's Communication Protocol line) are in its own changelog. A project runs the `sdlc-migrate` it has installed, so the §3.3 line takes effect from the migration after the one that installs it; until then the plugin's handler gives the same instruction. Not a `[contract-change]`: no knowledge-layer phrasing changed. Release type: patch.

---

## 2026-11-22: Four knowledge entries the pilot project's verified sweep found wrong are corrected or removed

**Origin:** The pilot project's migration to v2.9.8, reported in the same handoff as the Freeze test. CD asked for it to go upstream. On 2026-07-13, a CD-directed sweep of the pilot's knowledge store used two judges, with a third breaking ties, the shape of today's Promotion Verification Gate. It demoted four entries that came from upstream, and v2.9.8 still had them as they were. The pilot carries removal marks for them.

**What happened:**
- **`security-review-taxonomy.yaml` `iso_27001`:** "114 controls across 14 domains" is ISO/IEC 27001:2013's structure. The 2022 edition has 93 Annex A controls in 4 themes, and certificates to the 2013 edition lapsed at the end of October 2025.
- **`evidence_collection.retention_period`:** "Minimum 12 months for SOC 2 / ISO 27001; 13 months for PCI DSS" was wrong both ways. PCI DSS v4.0's Requirement 10.5.1 asks for 12 months, the latest 3 immediately available. SOC 2 and ISO 27001 set no fixed period.
- **`security_tooling` and its comment block contradicted themselves.** SAST was "high false positive rate", yet "tool findings are treated as machine-verified: they skip agent triage and go directly to FIX". That's a stronger rule than `review-fix-loop.md`'s own, which weighs a tool-corroborated finding more but still triages it. The entry also called the share of agent reports that were false a "false positive rate", and said tools have "zero false negatives for their rule sets".
- **`gotchas.yaml` `playwright-cli-open-url`:** "URL may not be applied on open command in some versions" names no version and can't be tested.

**Changes made:**

1. **`knowledge/architecture/security-review-taxonomy.yaml`:**
   - `iso_27001` has the 2022 structure, its four themes with their control counts in place of the 2013 domains (`key_themes` for `key_domains`), and when the 2013 edition lapsed.
   - `retention_period` gives PCI DSS's 12 months, 3 immediately available, and says SOC 2 and ISO 27001 set none.
   - `security_tooling`'s comment block, `principle`, `agent_vs_tool_reliability` and `integration_with_review_loop` are corrected:
     - Tool findings are reproducible, naming their rule and location, and have higher confidence.
     - They're triaged like any other finding, with more weight, as `review-fix-loop.md` § Security finding calibration says.
     - SAST has false positives and misses variants its rules don't match.
     - Semgrep's 85% is the share of agent reports that were false.
2. **`knowledge/testing/gotchas.yaml`** — `playwright-cli-open-url` removed.

**Rationale:** `security_tooling`'s guidance is sound: run tools before agent review, and use both. So it's corrected rather than removed, and no longer overrides the review loop's triage. Removing the Playwright entry makes the pilot's removal mark an orphan, which its next migration drops. Its other three marks keep those entries out of the pilot until it drops them to take the corrected text. `project-section-markers.md` and `deep-verify.md` still use `gotchas[id=playwright-cli-open-url]` as an example of a mark's target, which is what the pilot's mark was. Release type: patch.

---

## 2026-11-22: discipline_capture.md names sdlc-design-consult as the design bundle's skill

**Origin:** The pilot project's migration to v2.9.8, reported in the same handoff as the Freeze test. CD asked for it to go upstream.

**What happened:** `process/discipline_capture.md` named `sdlc-design-consult` four times as if every project had it: in comparisons 2 and 3, the skill-applicability table and the context formats. The skill ships only in the opt-in `design` bundle. The pilot, which doesn't have the bundle, removed the mentions on 2026-11-17, and at this migration CD took upstream's text back rather than carry four replacement marks. `sdlc-idea`, `sdlc-reflect` and `process/commands.md` already say the skill is the design bundle's.

**Changes made:**

1. **`process/discipline_capture.md`** — each of the four mentions says the skill is the `design` bundle's, when installed. The context tag `[sdlc-design-consult: {slug}]` and its adapter mapping are unchanged, so archive and adapters read the same tags.

**Rationale:** Qualifying each mention, as the other skills do, keeps one text for every project. Moving the rows into a bundle fragment would mean a fragment for four lines. A project without the bundle now reads them as not applying to it. Release type: patch.

---

## 2026-11-22: The factory's Freeze test expects each stack profile's own files, and freezes every profile the bundle ships

**Origin:** The pilot project's migration to v2.9.8, reported by its session in a handoff. The project is on the `dotnet-node` profile.

**What happened:** `test_agent_job.Freeze` compared the frozen copy of the project's stack profile with a fixed list of six files. v2.9.8 added `profiles/dotnet-node/excludes`, which `freeze` copies like every file at the profile's top level, and the list wasn't updated. So the test failed in every `dotnet-node` project: 1 of the pilot's 835 factory tests, in the `factory-checks` job its CI runs, which held its migration PR. Nobody upstream saw it. The bundle's tests run against a project's own `factory.json`, and the incubator, the import's proof and z-sdlc's own runs all use a Python profile, which has only the six files. Reproduced with v2.9.8's tree on `dotnet-node`.

**Changes made:**

1. **`bundles/factory/tree/tests/test_agent_job.py`:**
   - The Freeze test expects the files in the project's own profile folder, not a fixed list.
   - A new test freezes every profile the bundle ships, from a copy of the tree set to each in turn. It checks that each has the six files every profile needs, and that its frozen copy holds exactly its files, byte for byte.

**Rationale:** A test that pins one profile's file list breaks on whichever profile changes next. Freezing each shipped profile catches a file added to one profile wherever the tests run: in z-sdlc, the incubator or any project, not only in the projects on that profile. Passes on all three profiles. Release type: patch.

---

## 2026-11-22: The browser evidence report holds the video, so its one link plays on a phone, and the archive keeps the report and a video too big for it

**Origin:** CD's design request, relayed by the session testing the pilot project's browser evidence. CD chose it over a hosted viewer: "maintaining no code is a plus, and we can just archive the report". CD approved the design and the archive keeping a separate video too: "approved, keep the big videos too".

**What happened:** The report, the video and the trace were three artifacts. GitHub serves the report inline, as a page that opens on a phone, but serves the video and trace as downloads. The testing session tried a prototype of the report holding the video on CD's iPhone, in Safari over HTTPS. A `<video>` element with a `data:` source, under the report's content policy plus `media-src data:`, played both an MP4 and Playwright's WebM as recorded. An MP4 handed to the player as a blob URL by a script didn't. In the pilot's run, the WebM was 4.2 MB, which took the report from 2.2 MB to about 8 MB.

**Changes made:**

1. **`bundles/factory/tree/evidence.py`:**
   - A video of at most 20 MB (`MAX_EMBED`) goes inside the report as that element, with its step and caption. It sits after the manifest's table, since a page shows nothing past a `data:` URL until all of it has arrived, and before the screenshots. With 20 screenshots at their cap, the report stays under the archive's 200 MB a file. A bigger video is written beside the report, which says so.
   - `evidence.json` gains `video_in_report`.
   - The step output `video` is `yes` only for a separate file, so the workflows' upload steps are unchanged and upload the video only then.
   - The page gains a phone's viewport, a full-width video and a table that scrolls sideways.
   - The page's trust sentence now says what's checked: the screenshots are written again from their image data, while the video's header is checked and its bytes are as recorded.
2. **`implement_guard.py`:**
   - `evidence_record` accepts `video_in_report`, optional for an older record, and refuses one that puts the video in a report it doesn't have.
   - `evidence_lines` links "report, with the video" and no separate video when the report holds it.
   - The archive line says what the archive keeps, and that the trace isn't kept.
3. **`host/evidence_archive.py`** — pulls `evidence.json`, the report, and the video when it's a separate file, never the trace. CD: the report is kept, and a separate video too ("keep the big videos too"), since then it's the only copy, as it is for runs made before this release; the trace, a desktop debugging tool, lasts GitHub's 90 days.
4. **Tests** — in `test_browser.py`: the embedded video, the over-cap video, the links both ways, and the refused records. In `test_evidence_archive.py`: the trace is never downloaded.
5. **`process/factory.md`:**
   - D6 rule 7 adds a bullet on the report, with what was measured and the reading of the video's bytes at page-open.
   - Its upload, link and archive bullets follow.
   - § After migrating adds the archive puller, a copy on the host that the migration doesn't reach: re-run `setup-archive.sh` there.

**Rationale:** One link that works everywhere, with no hosted code to keep, is what CD asked for. The video is still only header-checked, as before, but a browser now decodes it when the report opens rather than when CD opens the download. That's the same bytes and the same decoder as before, at an earlier moment. On CD's iPhone, pages holding a 12.7, a 21.2 and a 33.9 MB video all played, slow to load ("they certainly did take some time to load"), so the cap stays at 20 MB. Load time grows with the page, and a lower cap would only turn long videos back into downloads, which a phone handles worse. Release type: patch.

---

## 2026-11-22: Tool state a profile's tools write in the checkout is excluded, and the bundle step's check reads the job's own copy of the excludes

**Origin:** The pilot project's first publishing run, an implement run started by CD's merge of its plan PR. It failed in the bundle step, as the session testing the pilot's browser evidence reported.

**What happened:**
- **The placeholders behaved as read from the binary.** Inside the agent's sandboxed commands, `git status` listed all nine of the sandbox's root mount points every time, the agent staged none, and none reached the bundle step: Claude Code removes them when each command ends. That run was on v2.9.7, so neither the exclude nor the bundle step's cleanup was there yet.
- **The bundle step failed on something new:** `?? src/<server project>/.aspnet/`. The agent created none of it knowingly. It appeared after the end-to-end specs started the server with `dotnet run` (in the reproduce run too, which has no bundle step). Outside Windows, ASP.NET Core's `DefaultKeyStorageDirectories`, read in its source, keeps the data protection keys under `$LOCALAPPDATA/ASP.NET/` when that is set, else under `.aspnet/` in the user's home, checked with `!= null`. The testing session reproduced it with the server in .NET's runtime image, as a user with no passwd entry. An empty or unset HOME gave in-memory keys and no folder, while `HOME=.` wrote the run's exact path, `.aspnet/DataProtection-Keys/key-….xml` in the server's working directory. So the sandboxed command's HOME was likely relative, though the agent step's own HOME was `/github/home`. Nobody has seen HOME's value in a sandboxed command. Every implement, execute and revise run that starts the server would fail the same way.

**Changes made:**

1. **`bundles/factory/tree/agent_job.sh`:**
   - `mounts` becomes `excludes <profile>`, which `workspace` runs. It excludes the sandbox's root mount points where none exists, then the tool state the stack profile names in `profiles/<profile>/excludes`, refusing a line that isn't a plain pattern. It writes them to `.git/info/exclude`, for the agent's `git status`, and to `$CHECKS/excludes`, which the sandbox can't write.
   - `bundle`'s check for uncommitted changes reads that frozen copy (`core.excludesFile`), whatever `.git/info/exclude` holds after the agent. It lists every untracked file by its path, so a failure names what wrote it.
2. **`profiles/dotnet-node`:**
   - `install.sh` sets `LOCALAPPDATA` to `.factory/local-app-data`, so the keys go into the factory's own directory, and Claude Code's own HOME is untouched.
   - The new `excludes` names `.aspnet/`, for anything else that resolves the home the same way.
   - `verify probe` first prints what HOME a sandboxed command has (unset, or its value, whether it's absolute, exists and is writable) and whether its user has a passwd entry. So `factory-smoke` shows it without failing on it.
3. **`tests/test_agent_job.py`:**
   - The `Excludes` tests: the profile's patterns, the frozen copy, a profile with none, and a bad profile name.
   - A bundle test whose `.git/info/exclude` is emptied after `excludes`: the placeholder is still removed, a `.aspnet/` below the root still passes, and other untracked files are named by path.
   - The probe's HOME report, run for each case.
   - A first test of dotnet-node's `install.sh`: each tool-state variable, `LOCALAPPDATA` included, names a directory in `.factory/`.
4. **`process/factory.md`** — D2 rule 4 says what the run saw, and that the check reads the frozen copy. § Stack Profiles has the `.aspnet/` finding, with its cause marked unconfirmed.

**Rationale:** The exclude in the previous entry stays as a precaution. This run showed the agent ignoring the placeholders on its own, and Claude Code removing them. The check no longer depends on a file the session can reach, so a lost line can't fail a run. `LOCALAPPDATA` follows the profile's existing pattern, a tool's own variable pointing into `.factory/`, rather than setting HOME, which on the agent step would move Claude Code's own home too. The exclude covers whatever else resolves the home the same way. Smoke's printout will show what HOME a sandboxed command has, and whether it's relative. The pilot project unblocks itself now with `.aspnet/` in its `.gitignore`, which the check honours. Release type: patch.

---

## 2026-11-22: The sandbox's root mount points are excluded before the agent starts, and the kept browser recording is the one that shows the bug

**Origin:** The pilot project's first real factory reproduce run, after its root `package.json` fix. It reproduced the bug, and the session testing the pilot's browser evidence reported two findings from it.

**What happened:**
- **The sandbox's mount points show as untracked.** The agent's first command, `git status --short` at the root, listed `.bash_profile`, `.bashrc`, `.gitconfig`, `.idea`, `.profile`, `.ripgreprc`, `.vscode`, `.zprofile` and `.zshrc` as untracked. These are the empty files the sandbox mounts over while a command runs, and nothing excludes them. Reproduce commits nothing, but implement and revise are told to leave the tree clean. An agent there could stage them (a committed `.vscode` fails the publish guard), or spend turns trying to remove files it can't.
- **The kept recording didn't show the bug.** The spec had two tests, each driving two users' pages. The factory keeps one video and one trace, and they were the first test's. In that test the bug happened on the second user's page, but the recording was of the first user's, where it never shows on screen. That video's manifest entry still said `bug: true`, set from the test's outcome. The run's `shows` was cut, by the project's own helper, before it reached the bug. Only the screenshots showed it.

**Changes made:**

1. **`bundles/factory/tree/agent_job.sh`** — `mounts`, which `workspace` runs before the agent: each name the sandbox mounts over at the root that doesn't exist there goes in `.git/info/exclude`, anchored, with no trailing slash, since the placeholder is a file. A name the project has is left alone. `bundle` first prints what it finds at the root and the exclude's patterns, only fixed names and plain characters, since the log reads workflow commands. It still removes an empty, untracked placeholder, and names any other untracked one the exclude hides from `git status` as an uncommitted change, so one with content or a symlink still fails the check. One the project's own ignore rules cover doesn't fail. `mounts` adds a newline first when the file's last line has none. **`tests/test_agent_job.py`** — a `Mounts` test, and Bundle tests for both cases and for the printout.
2. **`process/factory.md`:**
   - D2 rule 4 says what the run saw, what `workspace` and `bundle` now do, and what's still unseen.
   - D2 rule 2 says the env scrub doesn't list these names in `.git/info/exclude`; the job does.
   - The `factory-sandbox` mirror says the files aren't the run's to stage, remove or ignore.
   - The `factory-browser` mirror's rule 5 says three things. A file's `bug` is true only when that file itself shows the bug. Its `shows` opens with what the file shows, in at most 300 characters, since `evidence.py` drops the whole manifest for a longer one. The factory keeps the first video and trace the manifest lists, so they record one page of one test, and a spec with several tests or pages records the one where the bug happens.

   **`skills/sdlc-implement`, `sdlc-revise` and `sdlc-reproduce`** — the copies of both mirrors.
3. **`skills/sdlc-reproduce/SKILL.md`** — the helper reports which test and page the kept recording is of, and whether the bug is on screen in it. When it isn't, the result's `summary` says so, and names the screenshots that show it.

**Rationale:** With the exclude, the agent's "leave the tree clean" check shouldn't see the mount points, so it doesn't depend on the agent's judgment. The orchestrator never sees the video, so the helper has to say in text what the video shows. Two things are still unseen: whether a placeholder survives into the bundle step, and whether Claude Code keeps the exclude's lines when it writes its own. Neither commit has run in a real stage. The bundle step's printout will show both in the first run of a stage that publishes, with no help from the agent, which was the testing session's suggestion. Making the recording show the bug is each project's helper's concern too; the pilot project takes up its side. Release type: patch.

---

## 2026-11-22: The env scrub's empty root package.json: smoke loads the Node configs in the sandbox, and bootstrap.py asks for a root package.json

**Origin:** The pilot project's first real factory reproduce run came back `blocked` before any browser session. CD decided the fix goes in the project and upstream, in z-sdlc's design.

**What happened:** With `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB` on, as in every agent job, Claude Code write-protects a list of names in the working directory for sandboxed Bash, and leaves an empty placeholder file for any that doesn't exist. The pilot project read the list from the Claude Code binary. Among the names is `package.json`. esbuild, which bundles a Vite or Vitest config, reads every `package.json` up the tree and fails on an empty one: `../../package.json:1:0: ERROR: Unexpected end of file in JSON`. So every Vite and Vitest run below the root failed in the sandbox. That covers `verify node` in every implement, execute and revise run, in all three factory projects, none of which has a root `package.json`. Smoke didn't catch it: its sandbox probe ran only `tsc --version` on the Node side.

**Changes made:**

1. **`bundles/factory/tree/node_configs.py`** — `load`: loads each recorded Vite and Vitest config with the project's own Vite (`loadConfigFromFile`, which bundles it with esbuild, as both tools do), from the node directory. A failure names the file, gives esbuild's error, and, for this error, says to add a root `package.json`. On the pilot project's tree, the configs loaded, failed with that error once an empty root `package.json` was added, and loaded again with `{"private": true}`.
2. **The three profiles' `verify probe`** — runs `node_configs.py load`, so `factory-smoke`'s implement-tools probe, as sandboxed agent Bash, fails on a config that can't load there.
3. **`bootstrap.py`** — `check_root_package_json`: when `stack.node` is below the root, a missing, invalid or non-object root `package.json` is a problem. **`implement_guard.py`** `profile_build_files` — for that layout, a `package.json` in each folder above `stack.node` becomes a sample, the root's included, since esbuild reads every one. So the seeded CODEOWNERS test checks they're owned; that would have flagged the pilot project's unowned root.
4. **`agent_job.sh bundle`** — before checking for uncommitted changes, it removes an empty, untracked file or empty directory left at a name the sandbox mounts over at the workspace's root (`.bashrc`, `.gitconfig`, `.profile`, `.zshrc`, `.vscode` and the like). Claude Code removes those mount points when each command ends: its binary logs "Cleaned up bwrap mount point". It leaves them when a sandbox doesn't end normally, and the quiesce step kills any that outlived the agent. One with content, a symlink or a tracked one still fails the check. **`process/factory.md`** D2 rule 4 says so.
5. **`process/factory.md`:**
   - D2 rule 2 lists what the env scrub write-protects in the working directory, and that a name that doesn't exist becomes an empty placeholder. It says a project with `stack.node` below the root keeps a code-owned root `package.json`, and how each check catches its absence.
   - Enablement step 2 says the same.
   - The verify table and § After migrating (`bootstrap.py` now reports repository problems too) follow.

**Rationale:** Smoke exists so that nothing fails first in a stage. Loading the configs the way the tools do, inside the sandbox, catches this class of failure, whatever else in the sandbox breaks a config load. The deny list also stops sandboxed Bash from writing the root's `scripts/` and `node_modules/.bin`, which D2 now says, though no factory step writes them. Release type: patch.

---

## 2026-11-22: The factory's verify runs pytest without the project's directory on sys.path, and CODEOWNERS covers Vitest's projects file and the .env files

**Origin:** Two gaps v2.9.6 named and didn't close, which CD left to z-sdlc's judgment ("for the decisions, do what you need to").

**What happened:** The new `name_resolved_inputs` entry says `python -m` puts the current directory first on `sys.path`, and the Python profiles' `verify` ran `python -m pytest`. Neither factory project with a Python profile runs pytest that way in CI: both call the `pytest` script (`pytest -q` in the incubator's image, `uv run pytest` in the other), which doesn't put the directory there. `node_configs.py` checks Vitest's `vitest.projects.*`, but § What CODEOWNERS must cover listed only `vitest.workspace.*`, and none of the `.env` files Vite loads into a build.

**Changes made:**

1. **`bundles/factory/tree/profiles/python-node/verify`** — `PYTHONSAFEPATH=1 python -m pytest` (the image's Python is 3.12). **`profiles/python-uv-node/verify`** — `.venv/bin/pytest` for the unit and integration areas, as CI's `uv run pytest` runs it, whatever Python a project's venv has. A project's own `pythonpath` setting still applies: the incubator's `pytest.ini` names `.`. In the other project, both forms collected the same tests (3,767 and 320). **`process/factory.md`** § Stack Profiles says so.
2. **§ What CODEOWNERS must cover** (`process/factory.md`) — the Node list adds `vitest.projects.*` (Vitest 3.2's name for the workspace file, which chooses the tests run) and `.env*` (`.env`, `.env.local`, `.env.<mode>`), and lets a template nothing loads (`.env.example`) be un-owned again after that line. `implement_guard.py`'s Node samples gain `vitest.projects.ts`, `.env` and `.env.production`, so a project's seeded CODEOWNERS test asks for them on migration. Its own test's list of the globs grows to match, and so does the proof's CODEOWNERS (`.claude/skills/zsdlc-import-factory/scripts/import_factory.py`).
3. **§ After migrating** — a CODEOWNERS test that keeps its own copied lists, written before the seed as the incubator's was, checks none of a release's new names: compare CODEOWNERS with the list by hand.

**Rationale:** verify now loads what CI loads, and a planted module named like the test runner no longer runs in the agent's verify. The `vitest.projects.*` and `.env*` names change what a build or a test run does just by existing, so they are owned the same way as the configs. The incubator's CODEOWNERS gains both names in its hand-back PR. The other factory projects get them when their CODEOWNERS test flags them on migration. Release type: patch.

---

## 2026-11-22: The factory imported from the incubator (f2af44d..00e091a): v2.9.6 handed back

**Origin:** The incubator took v2.9.6's factory changes in #150.

**Changes made:**

1. **`.claude/skills/zsdlc-import-factory/import.json`** — `last_import` moves to the incubator's merge of #150, `00e091a`. Every bundle file was in sync, and no bundle code or seed changed.

---

## 2026-11-22: The pilot project's findings: model lookups for the external gate, pinned Node configs, a probe path, and migration fixes

**Origin:** What the pilot project found during its v2.9.4 migration (#95), its browser-route PRs (#96, #97) and its first factory smoke with the route. CD's decision on the external gate (2026-11-21): "OpenAI is the egress and the default should be whatever OpenAI's current highest level model is. We should stray away from naming whatever it is so we don't have to maintain updating it everytime", and "Models should look up GPT models before calling".

**Changes made:**

1. **`process/external-review-gate.md`** — a destination is a provider and how its model is chosen: a model CD names, or, the default for a hosted provider, its most capable model, looked up before each call. Authorization is by provider, so a record that names a model still stands. Each run names the model it used. The wrapper contract lets the caller own the choice. Enabling steps 1 to 4 check how the model is chosen instead of a named model, and the dry run looks the model up first. § Task-Based Model Selection's example names no model, and gives `codex debug models`, with a one-liner that lists the models the installed Codex can use and OpenAI's description of each, beside OpenAI's models page. A step given a mid-tier model takes that tier from the same lookup, and never one described as legacy or previous generation.
2. **`templates/external-review.sh.template`, `templates/external-review-knowledge.sh.template`** — name no model, and say so in their headers. Their disclosure line says Codex chose the model when none is passed, which Codex's own header on stderr then names. **`CLAUDE-SDLC.md`** (external review gate), **`process/review-fix-loop.md`** Step E (the diff review's call) and **`process/discipline_capture.md`** (the promotion gate's screening tier) say to look the models up before each call.
3. **`agents/sdlc-compliance-auditor.md`** — gains the template's Knowledge Context section and a handoff-only Communication Protocol section, like `sdlc-reviewer`'s: it has no messaging tool, so it sends no progress updates. Its checklist gains the template's two required items, read for an agent that changes nothing. **`knowledge/agent-context-map.yaml`** — maps `agent-communication-protocol.yaml` to the auditor, and gives `sdlc-reviewer` an entry, which it had never had.
4. **`knowledge/testing/tool-patterns.yaml`** (`playwright_mcp`) — the plugin or a project MCP server; the tools' prefix depends on which (`mcp__plugin_playwright_playwright__` or `mcp__playwright__`); an agent with a `tools:` line lists each browser tool; `browser_run_code` is now `browser_run_code_unsafe`; the factory's stages use `with-browser`, never an MCP server. The names were checked against the Playwright MCP README (2026-11-22). **`plugins/playwright-mcp-setup.md`, `plugins/README.md`** — the install command names the official plugin (`playwright@claude-plugins-official`; `playwright-mcp` names no plugin), `claude mcp add` is the other way, and three tool names are current (`browser_take_screenshot`, `browser_wait_for`, `browser_console_messages`).
5. **`knowledge/testing/gotchas.yaml`** — three Playwright Test pitfalls (1.61.1), from review of the pilot project's static check of its specs. A helper's top-level `test.use`, hooks and `describe.configure` bind whichever spec imports it. An override written as a plain function keeps the fixture's scope. Fixture options are read through the prototype, and `[fn]` isn't a fixture tuple.
6. **`knowledge/architecture/security-review-taxonomy.yaml`** — `name_resolved_inputs`, beside `load_on_presence`: tools that find their inputs by name, in two kinds. Root-only searches (GNU make's makefile names and its remaking of the makefile, `python -m` putting the current directory first, Vite's, Vitest's and ESLint's config orders) are fixed by owning every name and pinning one. Nearest-file lookups (Playwright's and Vite's per-file tsconfig, Node's nearest `package.json`, TypeScript's ambient modules) are fixed by owning the name at every depth or pinning it with a config option. Each fact names the version it was measured on.
7. **The factory's verify pins the Node configs** (`bundles/factory/tree/`). `node_configs.py`, new, records before the agent starts the config file eslint, Vite and Vitest each load in the checkout, following each tool's own search order (read from their installed source: ESLint 9.39, Vite 6.4, Vitest 3.2), and Vitest's workspace file. `agent_job.sh workspace` appends the record to `verify.conf`. The three profiles' `verify` pass the recorded files to the tools (`--config`; ESLint's only when it's in `stack.node`, since `--config` changes where ESLint reads the config's paths from). Their node area fails, naming the file, when a tool would now load another. An added `vite.config.js` would have replaced a project's `vite.config.ts` in the agent's verify, and an added `vitest.config.ts` the test settings kept in `vite.config.ts`. `implement_guard.py`'s Node samples gain `vite.config.js`, `vite.config.mjs` and `vitest.config.js`, which the globs `factory.md` already lists cover. **`process/factory.md`** § Stack Profiles says how verify pins them.
8. **The smoke probe's optional path** (`browser.py`, `with-browser`, `browser_probe.mjs`, `browser_check.py`). A `browser.allow` entry may carry `probe`, a path on the host that answers 2xx to a `GET`. `factory-smoke` fetches the first entry's and fails on any other status, under its own reason. Without one it sends a `HEAD` of the root as before, and the log line now says that any answer passes there: the pilot's CDN answered 522 at its root and passed as healthy. `browser.conf` carries the path, and `with-browser` exports it as `FACTORY_BROWSER_PROBE`. **D6** rule 4 says so, and rule 6 that smoke sends the host two requests per run, from the control and from the agent, not one. **Seed change:** the seed `factory.json`'s browser `_doc` describes `probe`. It is text only, so a project's own copy needs nothing.
9. **`process/factory.md`** — D6 rule 6 adds: enforce a rule that binds the agent where its effect happens, at run time, and keep a static reading of the specs for early feedback. The pilot's static guard reached about 1,500 lines in three review rounds and still missed forms. § Enablement step 14 says the browser route takes two PRs, the settings and then `browser.stages`, since smoke checks out the default branch on purpose; **`process/factory-runbook.md`** § 3.5 says the same. § After migrating gains `bootstrap.py` (and `--apply` for a release's new label, which the pilot needed for `factory:needs-repro`) and the project's CODEOWNERS test, which checks a release's new names.
10. **`process/verify-command.md`** — the inventory lists every job CI runs on a pull request, the parallel and path-filtered ones included: the pilot's first inventory missed one. The command runs its slowest gate last.
11. **Migration fixes**, from the pilot's migration run by a subagent:
    - **`process/headless-mode.md`** § Subagents: a skill run inside a subagent stops where it would ask, as a headless run does, and its orchestrator asks CD. `sdlc-migrate` says so at §1.2a's decision point, §3.4 and §4.7. The mirrored stop rule is unchanged.
    - **§2.1c:** `AGENT_SUGGESTIONS.md`, which the installer deletes, is never a missing file (in `compliance-methodology.md` 7b too). Missing files may be put as one table, and restoring one needs no why.
    - **`process/project-section-markers.md`, §2.1c:** the SDLC root a project chose is its own, but `CLAUDE.md`'s note naming both roots is framework text (CD ruled "Put it back").
    - **§2.1e:** lines in an adapter's own form stay the adapter's when the manifest names none, listed under Preserved.
    - **§3.3:** carries a mapping z-sdlc added for an existing file (as item 3's are), and wires a restored knowledge file.
    - **§4.4:** passes the auditor the manifest values §4.5 will write, which the manifest on disk doesn't hold yet.
    - **§4.5:** step 4c sets `file_count` to the number of `installed_files` entries, as `sdlc-initialize` now defines it.
    - **`process/path-mappings.md`:** a row for the top-level `README.md` (`[sdlc-root]/README.md`).
    - **`process/source-repo-safety.md`** (and the summaries in `sdlc-migrate` and `sdlc-initialize`): redirection into a new scratch file outside the project is allowed once the command's exit status is checked. Redirection into a project file stays forbidden.

**Rationale:** Each of these came from running the framework for real. A model name written into a doc was already a legacy model. A config file earlier in a tool's search order replaces the project's without editing it. A probe that counts any answer passed against a CDN that serves nothing at its root. The migration rules assumed a session that can ask. Release type: patch (CD approved it as v2.9.6). It includes `browser.allow`'s optional `probe` key, a new optional setting projects write in their own `factory.json`.

---

## 2026-11-21: CLAUDE-SDLC.md: the changelog rule names CLAUDE.md, and /model and /effort save by default

**Origin:** The pilot project's migration. In two of its `CLAUDE.md` deviations CD took upstream's text, and both carried fixes worth taking upstream.

**Changes made:**

1. **`CLAUDE-SDLC.md` § Process Changelog** — names "the SDLC sections of `CLAUDE.md`" among the process files whose changes are logged. Before, it named `CLAUDE-SDLC.md`, which an installed project doesn't have, since its SDLC text lives in `CLAUDE.md`.
2. **§ Session Model & Effort** — `/model` and `/effort` save a pick as the default for new sessions when it's confirmed with `Enter` (or typed after the command). `s` in either picker keeps it to the session, and `max` effort never saves. The launch flags set one session and save nothing, which is why the aliases are the way to set both dials for one session. Effort is saved per model. This was checked against Claude Code's model-configuration and settings documentation (2026-11-21). `s` needs Claude Code v2.1.257 or later.

---

## 2026-11-21: The factory imported from the incubator (664b097..f2af44d): z-sdlc's changes through v2.9.4 handed back

**Origin:** The incubator took z-sdlc's factory changes from v2.8.0 to v2.9.4 in two PRs, #148 (through v2.9.0) and #149 (v2.9.1 to v2.9.4). Those changes are the browser route, browser evidence, the reproduce step and the `sdlc-reproduce` skill, the `browser.stages` check, and the video and trace rules.

**Changes made:**

1. **`.claude/skills/zsdlc-import-factory/import.json`** — `last_import` moves to the incubator's merge of #149, `f2af44d`. The import reads every bundle file in sync, and the skills and process doc the incubator copies match. No bundle code or seed changed. The proof passed in the incubator and in an empty project.

---

## 2026-11-21: A run that records video traces without screenshots

**Origin:** The pilot project, measuring a real 90-second run on Playwright 1.61.1. With video on, the trace's screenshot frames are captured at the video's size (1280×720, not 800×450): the trace was 61.2 MB, 57.2 MB of it frames, and `tracing.stop` took 18 s. Without the frames it was 3.9 MB, and stop took 1.5 s. `evidence.py` keeps a trace up to 50 MB, and v2.9.2 turned video on for every browser stage, so every project's long runs would have lost their trace. CD chose the rule over raising the limit.

**Changes made:**

1. **`process/factory.md` D6 rule 5, the `factory-browser` mirror and its copies in `sdlc-implement`, `sdlc-revise` and `sdlc-reproduce`** — a run that records video takes its trace without screenshots (`tracing.start({ screenshots: false })`), since the video is the visual timeline.
2. **D6 rule 7** — says why, with the measurement.

---

## 2026-11-20: The factory's evidence folder can hold an earlier run's files

**Origin:** The pilot project, from its evidence PR's review. CD chose to state the rule, and left a mechanical check for later.

**Changes made:**

1. **`process/factory.md` D6 rule 5, the `factory-browser` mirror and its copies in `sdlc-implement`, `sdlc-revise` and `sdlc-reproduce`** — within one job, a run refused by the project's guard, or one that never started, leaves the previous run's files in `.factory/evidence/`. The rule now says so: treat the latest run as not run (reproduce reports `blocked`), and cite none of the folder's files. A mechanical check, with `with-browser` stamping each invocation and the report flagging older evidence, waits until a factory run shows the problem.

---

## 2026-11-20: The factory's video evidence: plain video, one per stage, switched on by the factory, written by the project's helper

**Origin:** The review of the pilot project's evidence and video PR. It sent four notes, and CD chose all four as recommended.

**Changes made:**

1. **Plain video (`process/factory.md` D6 rule 7, and rule 5 in the `factory-browser` mirror and its copies in `sdlc-implement`, `sdlc-revise` and `sdlc-reproduce`)** — reproduce and verify runs record plain `recordVideo`, never annotated. Playwright's annotated video (`recordVideo.showActions`, in 1.61) waits before every input on its context, 500 ms by default. That can hide a race or break a short UI window, so a factory run would disagree with CI's run of the same spec. The trace already marks each action. Before, rule 7 preferred annotated video from 1.59.
2. **One video per stage** — implement, execute and revise run the spec failing and then fixed, and keep the verifying run's video, the last. The failure shows in screenshots, and in the reproduce step's own video. Rule 7 allowed one video without saying which.
3. **The factory turns video on** — `browser.py` writes `video=1` into `browser.conf` for the stages and `video=0` for smoke. `with-browser` exports it as `FACTORY_EVIDENCE_VIDEO`, so a project's evidence helper knows when to record. `reproduce_report.py` says "No video" in the issue comment when a reproduce run (not a blocked one) kept none. Before, nothing in the bundle switched video on, and a run without it passed every check. New tests in `test_browser.py` and `test_reproduce.py`.
4. **The project's evidence helper writes the manifest** — rule 5 and `sdlc-reproduce` step 4: where the project has an evidence helper, it writes the files and the manifest, and the agent never writes a manifest by hand beside it, which would overwrite the helper's.

---

## 2026-11-20: The factory warns when browser.stages lists implement without execute; with-browser defers to a project's helper

**Origin:** The pilot project, before listing its browser stages. CD chose the warning and the comment fix.

**Changes made:**

1. **`bootstrap.py`, `tests/test_bootstrap.py`** — An implement run asks for the browser route as `execute` when it's given a plan, and as `implement` when it isn't (`templates/factory-implement.yml`). So `browser.stages` listing one without the other silently leaves half those runs without a browser. `bootstrap.py` reports that as a problem naming the stage to add, and reports both listed as ok.
2. **`process/factory.md` (Enablement, the browser's step 4) and `bundles/factory/seed/factory.json`'s `browser._doc`** — say the same at the point of listing. The seed reaches new installs only.
3. **`with-browser`** — its header said a script of the agent's own connects with `chromium.connect()`. Now: unless the project opens its browser contexts through a helper of its own, whose routes (an allowed host's `context.route`) a bare `connect()` would skip. This matches the browser block v2.9.0 already corrected.

---

## 2026-11-20: The factory's browser route: a project helper may serve an allowed host, and smoke proves that path

**Origin:** The pilot project, proving its card-art route helper through the browser host and a real sandbox. It sent four notes, and CD chose all four.

**Changes made:**

1. **`process/factory.md` (the `factory-browser` mirror and its copies in `sdlc-implement`, `sdlc-revise` and `sdlc-reproduce`; D6 rule 6)** — An allowed outside host is served by "the spec, or the project's helper its specs use". Before, the block a stage passes to its agent word for word said the spec serves it itself, which contradicted a project that routes it in one helper.
   - New rule 6 bullet: a project rule that must bind the working agent goes in a file beside the code that the agent reads for itself, not only in the orchestrator's prompt. A verbatim block reaches the agent unchanged, while a project rule may reach it only as a summary.
   - Rule 6's egress weighing now says what an exception opens: the whole of `<host>:443`, to every sandboxed command, with any method, headers and body, not only request URLs.
2. **`browser_probe.mjs`, `browser_check.py`, `templates/factory-smoke.yml`, `tests/test_browser.py`** — `factory-smoke`'s `browser-host` job checks that Node's `fetch` reaches the project's first `browser.allow` host, through the sandbox's proxy in the agent run. That's the path a `context.route` helper depends on: before, smoke proved only refusals.
   - Any HTTP status counts.
   - It sends one `HEAD` request per run, which rule 6 now says.
   - The job reads the host from `factory.json`. With none allowed, the probe must say so; a probe that reaches a host anyway, or another host, fails.
   - It's unproven against the real proxy until a project's next smoke run.
3. **`bundles/factory/seed/factory.json`** — the `browser._doc` lists `reproduce` among the stages that take the route (D6 rule 8 needs it there). Seeds are never overwritten, so this reaches new installs only; an installed project edits its own copy.

---

## 2026-11-20: Migration follows the project's marks: a deliberate change to a framework file is marked [contract-change]

**Migrating to this release from an earlier one:** the installed `sdlc-migrate` runs the migration, and an installed copy from before this release still follows the old rules: it adds back every top-level upstream knowledge key the project lacks (so an entry removed on purpose returns), and it moves `source_version` past the change, so the next migration can't see it. Tell the migrating session to follow this release's `sdlc-migrate` (its `SKILL.md` and `references/`) and process docs, read from the z-sdlc source at this release's tag, instead of the installed copy. That leaves nothing on disk for drift detection to ask about. **A session reading this at its changelog gate while following an older installed copy:** stop following that copy now (Phase 1 has written nothing to the project), and start again from Pre-Flight with this release's `sdlc-migrate` and process docs, read from the z-sdlc source at this release's tag. From this release on, migration follows the release's own rules by itself (Pre-Flight 1c).

**Origin:** CD directive: "the merge rules should be looking for project markers to see a project's deliberate change, meaning that projects making changes to framework files should be marking their changes as such."

**What happened:** The merge rules guessed a project's intent from its files instead of reading it. Knowledge YAMLs merged key by key, keeping the project's version of every existing key (so upstream's fixes never landed) and adding back every upstream key the project lacked (so an entry removed on purpose came back: the pilot's Deep Verify sweep removed 29 upstream entries, 16 of them top-level keys in files upstream still has). Dual-audience skills merged additive-only, so upstream's fixes to their existing sections never landed either. And markers could only add: a replacement of upstream text, or a removal, had no form. A diff against the last release can find a change, but it can't say the change was meant. A mark does, once, for every migration after. A dry run on the pilot's real files shaped the target grammar.

**Changes made:**

1. **`process/project-section-markers.md`** — A project marks every deliberate change, and migration follows the marks. New § The Three Kinds of Change: an addition (the `PROJECT-SECTION` block), a replacement (``PROJECT-SECTION-START: <label> replaces `<target>` ``) and a removal (``PROJECT-SECTION-REMOVED: <label> `<target>` — <why>; <who>, <date>``). New § Target Grammar:
   - Targets are quoted in backticks. A Markdown target is a heading's section, counting only headings outside code fences. A YAML target is a dotted key path, or `key[field=value]` for a list item, with any field unique in the list (writers prefer `id`, `rule_id`, `key`, `name`). `*` is the whole file.
   - Targets don't overlap.
   - What text a YAML unit holds: comments just above the next unit belong to it. Comments outside marks and Markdown separators follow upstream. Units are compared by parsed value, not order. A project's unit stays after the one it followed.
   - `last_updated` takes the later date.
   - A project's ids in an upstream list carry a project prefix.
   - Marks inside code fences are examples.
   
   Knowledge YAMLs' upstream entries and `CLAUDE.md`'s SDLC sections now need marks. Project-set values need none: filled placeholders, the project's agent names, resolved guards, the SDLC root choice and `spec_relevant`. What Markers Can't Hold shrinks to frontmatter. New labels `demote`, `fix` and `init`. New rules:
   - Rule 7: one mark per target.
   - Rule 8: a live mark is a whole line outside code fences, so prose and tables can quote marks.
   - Rule 9: inside a `*` replacement nothing more is marked.
   
   An ORPHAN is shown with its likely renamed target. A mark on a never-upstream unit is dropped quietly. The auditor's validation list follows the grammar.
2. **`skills/sdlc-migrate/SKILL.md`** — The marks decide, everything unmarked follows upstream, and nothing unmarked is replaced before CD answers.
   - Deviation detection (§2.1c) and the mark review (§2.1d) run in Phase 1, after the drift gate and before the point of no return. They cover the files Phase 2 will write. A drifted file's drift decision is its deviation decision, and a re-applied hunk is written as a mark.
   - Answers are logged with what Phase 2 needs to write each mark (`deviation_decision`, `marker_review_decision`), and the point-of-no-return checks require them. A headless run collects every question into one `needs-input` stop, with nothing written. The agent-memory gitignore step moves to Phase 2 (§2.1f).
   - Before diffing, §2.1c sets aside project-set values, `BUNDLE-SECTION` blocks, what marks cover, and an adapter's transforms.
   - The source clone keeps history (`--filter=blob:none`, not `--depth=1`), since the baseline is now read for every file. A legacy SHA install's baseline is the SHA itself (or `source_version_sha`).
   - §4.4's audit is told which differences this run's decisions expect.
   - Phase 2 writes only the files the Phase 1 pass checked: upstream changed or added them, or (a plugin guide) they differ from the release's with marks set aside. A file outside that set keeps its unmarked changes until a release changes it, and the audit reports them meanwhile. The replay found that §2.1's unfiltered copy list would otherwise overwrite them unasked.
   - Deviations are answered per section, with each proposed mark shown to confirm. Separators set aside before diffing. The headless §1.2 summary joins the one stop.
   - §2.1c covers every merged file: knowledge YAMLs, dual-audience skills and their references, and `CLAUDE.md`'s sections. It shows removals as removals and asks about each difference when there is no baseline. A knowledge file an adapter handles is left to the adapter.
   - §2.1 leaves out what a replacement or removal names. The orphan warning uses the file's own comment syntax.
   - §2.1b is a marked merge, recursive, as a text edit, with a table read top down. An upstream file the project lacks, if upstream changed it, is asked about and never copied back silently. Playbooks lose their git-blame guess.
   - §2.1d always compares a replacement or removal with its target, whatever its age, and no longer re-flags `deviation-` marks.
   - §2.2 Step 0 and §2.4: dual-audience skills, `sdlc-audit` included, merge by their marks. §2.2's preserve list is cut to project-set values.
   - The report gains Deviations, knowledge marks to review, knowledge conflicts, and which copy's rules ran.
   - New red flags against guessing intent from a diff. New log events: `marker_dropped`, and a widened `marker_preserved`.
   - New Pre-Flight 1c follows the release's own `sdlc-migrate`, and always reads the process docs it follows from the release. A file identical to the release's isn't drift.
3. **`skills/sdlc-migrate/references/marker-review-findings.md`, `red-flags.md`** — Target findings: changed upstream is `REVIEW`, gone is `ORPHAN`, and a unit both sides added is `CONFLICT`. What keep, update, remove and merge mean for a replacement and for a removal. The 7-day skip applies only to additions.
4. **`agents/sdlc-compliance-auditor.md`, `agents/sdlc-reviewer.md`, `skills/sdlc-audit/references/compliance-methodology.md`** — Validate `replaces` targets and `PROJECT-SECTION-REMOVED` lines (one target each, named once) across `[sdlc-root]/`, `.claude/skills/` and `CLAUDE.md`. 7c treats a marked target's absence as the project's choice.
5. **`skills/sdlc-audit/references/deep-verify.md`, `improvement-methodology.md`** — A Deep Verify demotion leaves a removal mark. The payload and removal scripts address items (`key[field=value]`) and dotted paths. The payload names an item only by a unique field, and skips a file whose top level isn't a mapping. The removal script:
   - writes the mark and keeps the next entry's banner;
   - handles lists at their key's indent, trailing comments and wide dashes;
   - warns when it empties a list;
   - refuses an ambiguous target, or one inside a marked block;
   - writes no mark inside a `*` replacement.
   
   Both scripts were tested on copies of two shipped knowledge files and on those edge cases. An improvement that corrects framework text marks it as a replacement until upstream has it.
6. **`skills/sdlc-ingest/SKILL.md`, `skills/sdlc-develop-skill/SKILL.md`, `skills/sdlc-initialize/SKILL.md`** — Ingest marks a rewrite or removal of an upstream entry, and prefixes its ids in a shipped file. Modify mode's M3 offers a marked replacement or removal, with snippets. The installer marks a knowledge file it customizes for the stack as a replacement of `*` (6a), and 6c's agent is told to.
7. **`process/factory.md` and its mirrors in `sdlc-implement`, `sdlc-revise` and `sdlc-reproduce`, and `bundles/factory/tree/templates/factory-implement.yml`** — A factory stage marks an existing knowledge entry it corrects or removes, unless the run added it.
8. **`CLAUDE-SDLC.md`** — New § Marking Changes to Framework Files, so a session editing one outside any skill knows the rule.
9. **`process/path-mappings.md`, `process/adapter-lifecycle-protocol.md`** — Dual-audience skills: marked merge, not additive-only. The `knowledge-update` phase's default is the marked merge.
10. **`skeleton/contract_changes.yaml`** — Entry 0021 (`other`).
11. **`.claude/skills/zsdlc-audit-adapter-installation/references/classification-framework.md`** — A section a replacement stands in for, or a removal names, is absent by the project's marked choice.

**Rationale:** Intent belongs in writing, where the project put it. Upstream's fixes now reach every unmarked entry and section. A deliberate override survives every migration and still shows upstream's later changes to what it set aside. Nothing unmarked is lost silently, because deviation detection asks first. Each unmarked change is asked about once, at the first migration whose release changes its file. On the pilot, the unmarked changes are about 34 knowledge units across all its files (50 less 16 that were only `last_updated`, which no longer needs asking), 3 `CLAUDE.md` sections, and nothing in the dual-audience skills. A migration asks only about those in files its release changed, and writes no other file. Two read-only replays of the new Phase 1 on the pilot each ended at one decision point: the second held four questions (the summary, `CLAUDE.md`'s four sections, and the two execute skills' Integration line, which this release changes).

**Then, at CD's direction:**

- **Deleted files are recorded in the manifest** (CD: "deleted files should be maintained thru the manifest field"). `.sdlc-manifest.json` → `declined_files` maps a declined file's installed path to `{why, decided}` (contract 0022, `manifest_field_added`, default `{}`); `process/project-section-markers.md` § Deleted Files defines it.
  - `sdlc-initialize` writes it when 6a removes a knowledge file.
  - `sdlc-migrate` writes it when CD keeps a deleted file deleted (§2.1c, any file type). A declined file is never drift, never copied back, never asked about and never wired into the context map. The report lists upstream's changes to one. The record moves or goes when upstream moves or deletes the file (§2.1a, §3.3, §4.5 4b, §4.6).
  - The auditor's file-completeness check treats a declined file as declined, not missing.
- **Older gaps, fixed with this change:**
  - Added table rows are an addition block inside the table (a renderer splits the table; agents read the source). The dateless `agent-wiring-<agent>` label is in the label table.
  - Discipline files' framework sections follow the marks, while their project data (parking-lot entries, `## Project Context`, `## Active Questions`, the tracker) is kept whole and set aside before diffing (§2.3, §1.3, the markers table, `sdlc-execute`, `sdlc-lite-execute`, `improvement-methodology`). Before, the markers doc said those files were never overwritten while §2.3 updated their framework sections word for word.
  - "Proceed with migration?" moves to the Phase 1 decision point, with every drift, deviation and mark question, for interactive and headless runs alike.
  - The changelog gate reads the entries this release adds by comparing headings at the two refs (changelog and archive), not by date.
  - "Never use bare `HEAD`" now holds while a release tag exists; only a source with no tags falls back to it, and says so.
- **From the second replay:**
  - Headless, the Phase 1 decision point is the approval gate `headless-mode.md` already names for migrate's change plan: `awaiting-approval`, with the plan in full, not a batched `needs-input`. `headless-mode.md` lists it.
  - The decision point's message format is defined. Phase 2's leftover "ask" steps now apply logged decisions.
  - Blank lines beside marks are set aside, and re-injection anchors count only non-blank lines.
  - `SDLC-END` goes after adapter-written lines at the end of the last SDLC section.
  - A framework file the project lacks (in `source_files`, not declined) is asked about once, whether or not the release changed it: keep it removed, recorded with CD's why (`keep_removed`), or restore it. That is also how a file CD un-declines comes back. A bundle file is copied back, since a bundle is declined whole. An absent field reads as empty. Keys are installed paths, mapped per `path-mappings.md`.
  - §2.3: the status line is project-assessed, parking-lot data is bounded per `## Parking Lot`, and a seeded entry the project removed isn't re-added.
  - Subdirectory knowledge READMEs are listed.
  - §4.5's steps are in order.
  - §1.3 gains rows for framework agents, playbooks, examples and READMEs, bundle files and declined files. Its Skills row is limited to the manifest's skills.
  - `CLAUDE.md`'s SDLC region is bounded by `SDLC-START`/`SDLC-END` lines, which the installer now writes with the content word for word. Without them, a section counts as SDLC when its `##` heading matches `CLAUDE-SDLC.md` at either ref, and Phase 2 then writes the lines.

**Adapter pairing:** neuroloom-sdlc-plugin makes the paired change:
- Its content-merge audits read the new marks, so a marked replacement or removal isn't a structural regression, and the marker audit counts removal lines.
- `knowledge-seed` and `knowledge-update` honour `declined_files`, and no longer re-seed a knowledge file a project removed from its workspace.
- Its `adapter.json` supports 2.9.0.

A seeded entry a project edits in the workspace is still protected only by the adapter's `sdlc:project-specific` tag, not by a mark.

---

## 2026-11-20: The factory:needs-repro label fits GitHub's limit

**Origin:** the pilot project's `bootstrap.py --apply` after migrating to v2.8.0. GitHub refused `factory:needs-repro` (HTTP 422): its description was 101 characters, one over the 100 GitHub allows.

**Changes made:**

1. **`bundles/factory/tree/bootstrap.py`:** the description is shorter (84 characters).
2. **`bundles/factory/tree/tests/test_bootstrap.py`:** every factory label's name, description and colour is held to GitHub's limits (50, 100, six hex digits), so a new label can't ship one bootstrap can't create.

**Rationale:** `bootstrap.py` compares descriptions, so a project can't work around a label it can't create without the check reporting drift.

---

## 2026-11-20: A verify exception for the factory too says so in its entry

**Origin:** the pilot project's v2.8.0 migration review. The verify skill's template said an exception recorded in Recorded Exceptions "doesn't carry over" to the factory's runs. That read as contradicting D6 rule 6, which says CD records a factory exception in that same section, and the pilot's CDN exception is one.

**Changes made:**

1. **`skills/sdlc-develop-verify-skill/references/generated-skill-template.md`, `process/verify-command.md` § Companion:** an exception recorded for interactive verify doesn't carry over to the factory. One CD makes for the factory too says so in its entry, and CD also records it in the factory's allowlist (`browser.allow`).

**Rationale:** the same section holds both kinds of exception. Only an entry that names the factory reaches the factory.

---

## 2026-11-20: The factory reproduces a bug the code can't confirm before planning it (D6 rule 8)

**Origin:** CD's decision (2026-11-20): triage stays code-only, flags `needs-repro`, and a short reproduce job on the strict tier writes the failing spec before a plan. In the pilot project, triage left 4 of 16 issues unreproduced, and half of its plan PRs were UI work built on unconfirmed causes. CD confirmed the shape the same day: a mode of the implement workflow, which needs no change to the runner group's selected workflows, where a workflow of its own would.

**Changes made:**

1. **`process/factory.md`:** D6 rule 8, the `factory:needs-repro` label, and `sdlc-reproduce` in the installed skills and both browser mirrors' copies.
2. **Triage:** `sdlc-triage` step 7b and a `needs_repro` flag in `triage.schema.json`, for a web-app bug headed for a plan whose cause the code didn't confirm. The apply job decides the route from the default branch's `factory.json` (a browser host and `reproduce` in `browser.stages`), never from the agent. It adds the property label `factory:needs-repro` (`bootstrap.py`, § Labels, `report.sh`'s properties), clears it when it no longer flags the issue, and warns rather than stops when the label doesn't exist yet. It then dispatches the implement workflow with `reproduce`. Without the route, it starts the plan as before, saying the cause is unconfirmed.
3. **New skill `sdlc-reproduce`** (headless, in the bundle's skills). It writes the failing spec through the route, commits nothing, and returns `reproduce.schema.json`.
4. **The implement workflow's `reproduce`, `reproduce-report` and `reproduce-failure` jobs;** the implement, publish, report and report-failure jobs step aside. `reproduce_report.py` (the writer) checks the result and posts it on the issue: the outcome, summary, what was tried and failed requests as escaped text, the spec in a fence the writer picks, and the evidence links. It refuses a spec with bidirectional or invisible control characters, and posts a spec too long for the comment by pointer. It then starts the plan, but only for an issue still waiting for one, or asks CD (`needs-input` with a `reproduce` stage marker). Resume restarts it, with a failure hint that fits a reproduce retry, and `factory:go` starts it for a held issue that carries the label.
5. **The tier readers in the plan stage and `factory:go`** take a triage marker only from a comment's leading block, as D1 rule 5 says. A review found that a marker in a reproduce spec, the first agent text posted raw in an App comment, could otherwise set the plan's tier.
6. `browser.py` takes `reproduce` as a stage, and `run_metrics.py` takes the stage and its outcomes. Tests: `tests/test_reproduce.py`.

**Rationale:** the plan starts from a failing spec rather than a guess, and the stage that can't run app code (planning reads production data) never has to.

---

## 2026-11-20: The factory's browser evidence reaches the PR, and an archive keeps it (D6 rule 7)

**Origin:** CD's decisions on evidence (2026-11-20): CD sees it through links the writer job builds; GitHub keeps it 90 days and then an archive on the runner host's redundant storage, "so it's never gone"; video for reproduce and verify runs; annotated video where Playwright has the screencast API.

**What happened:** a stage's screenshots, video and trace come back through the browser host's front end to the client (tested 2026-11-20), but the agent's files can't go to a PR as they are: an agent-chosen file or link is a way out, and D2 rule 3 refuses images and embeds in agent text.

**Changes made:**

1. **`process/factory.md`:** D6 rule 7. The agent writes only `.factory/evidence/`, with a manifest. Frozen code packs it after the agent, each file goes up unzipped, the writer builds the links, and the archive keeps it after 90 days. D2 rule 3: a writer job's own links to its run's artifacts are the one link it adds outside agent text. Enablement step 14.5 installs the archive.
2. **The bundle:**
   - `evidence.py` packs `.factory/evidence/` after the agent and quiesce. It reads only manifest-listed regular files, follows no link, and writes screenshots again from their image data alone, checking a palette's size. It keeps one video, and one trace written again entry by entry, stored or deflated only. A bzip2 entry unpacked 785 bytes to 1 GB in a reviewer's test. It enforces the caps and writes a report that runs no script. Every name and reason it prints or records is escaped, so a newline can't start a workflow command, and a crafted file costs only itself. It records the issue and run from the job's own environment.
   - The implement and revise jobs upload the report, video, trace and `evidence.json` as their own unzipped artifacts for 90 days.
   - `implement_guard.py` renders a Browser evidence section in the PR or revision comment. Its links are built from the run's URL and ASCII-digit artifact IDs, the archive path comes from `factory.json`'s new `evidence.archive`, and the manifest goes in as escaped text, capped at 12,000 bytes. A record of the wrong shape degrades to one line rather than refusing the publish.
   - `workflow_policy.py` holds an agent job's uploads to the runner's temp directory or an execution file, read case-insensitively as GitHub does. Only the packed evidence goes up unzipped, and an `archive` that isn't a literal true counts as unzipped.
   - `host/evidence_archive.py` pulls each run's evidence into `<root>/<repository>/<issue>/<run>/`, never overwriting. It takes only this repository's implement and revise runs on the default branch that were started as the factory starts them and weren't skipped. It reads every page within 90 days, keeps a list of runs it has finished with, and lets one bad run cost only itself. It takes an artifact's file bare or in a zip, since the download of an unzipped artifact isn't documented. `host/setup-archive.sh` installs it with root under a user of its own on a systemd timer: the token is read without echo, and a system directory, a link or a path with odd characters is refused.
   - `render.py` counts the `evidence` block as read at run time; the seed's `evidence` block is off by default, and `import.json` marks it optional.
   - Tests: the packer, the PR section, the upload rule and the record's issue and run in `tests/test_browser.py`, and `tests/test_evidence_archive.py` against a stand-in API.
3. **`process/verify-command.md` § Companion, `skills/sdlc-develop-verify-skill/`:** the shared evidence layout, a `manifest.json` with each file's step, what it shows and whether it shows the bug. It names a file by its path in the run's folder, since the verify skill keeps per-feature subfolders; the factory's is flat. The skill's proof, teardown and maintain checks look for it, and so do its template, worked example and review checklist. "Evidence survives cleanup" names it, so each project's verify skill picks it up on its next maintain run.

**Rationale:** evidence crosses the boundary only through frozen code that checks what it is, and only the writer makes links. So the agent can't use the PR as a way out, and CD gets the screenshots, video and trace a click away.

---

## 2026-11-20: The factory's browser route: a stage drives a real browser on the browser host (D6)

**Origin:** `docs/current_work/ideas/factory-browser-repro_handoff.md`. CD's decisions (2026-11-19/20): the browser runs on a dedicated browser host with a GPU, the strict tier gets its first network opening for it, nothing relies on it until smoke passes, offline by default, and it's built for the pilot project first. The pilot project's session reviewed the design against its own end-to-end setup. It also proved, by hand on the runner host in the same sandbox, that the pilot's own servers build, migrate and start inside it and that two of its specs pass through the route. That run is the source of the protocol's points on one spec at a time, `page.clock`, timeouts, the project's own fixtures, and a code-owned script for what its servers need before they start.

**What happened:** the code-writing stages couldn't see a web app run, so a UI bug was "fixed" from code alone. The browser host was built and proven by hand on 2026-11-19/20. The handoff left open whether a Playwright client inside the factory's real sandbox, which reaches out only through its HTTP proxy, could drive it. It can. The test ran on the runner host, in a container with the factory's seccomp profile and the sandbox runtime Claude Code's sandbox is built on (`@anthropic-ai/sandbox-runtime` 0.0.83), using implement's settings plus one `allowedDomains` entry: `<address>:<port>`, which Claude Code 2.1.316's own sandbox also honours as one port.
- The client loaded an app on the sandbox's own loopback, WebSocket included, with WebGL on the host's GPU, and got a screenshot, a trace and a video back.
- The outside world and context proxies were refused. An unsandboxed control reached the outside world through the same tunnel, which shows the refusal is the sandbox's.
- Against the pilot project's own install (pnpm's `@playwright/test` 1.61.1), `browser.py` found the client and its port, and the probe passed.

**Changes made:**

1. **`process/factory.md`:** a new design rule, **D6: Browser Host**, rules 1 to 6.
   - Where the browser runs, and the strict tier's one opening, narrowed by the sandbox to the project's Playwright version's port.
   - What the browser host must hold, and what proves it: the smoke job, and the host's own check for its outbound block and DNS, which smoke can't see.
   - Absence is reported as `UNAVAILABLE`, never guessed.
   - Offline by default, with the five kinds of outside connection, the verify skill as the one list, and no outside hosts to start. The reviewed allowlist `browser.allow` covers the exceptions: one plain hostname per entry, with why and who decided it. CD made the first exception the same day, the pilot project's card-art CDN.
   - D2 rule 2's empty `allowedDomains` gains the route as its one exception. Stack Profiles says how a stage runs the project's own Playwright, and the stages' sandbox mirror names the route.
   - A new § Reproducing in a browser holds the stage protocol: the failing spec first, kept as `repro-<issue>-<slug>.spec.ts`; the four outcomes; failed requests listed; a helper agent drives; one spec at one worker; `page.clock` over wall time; and a timeout alone isn't a reproduction.
   - Enablement step 14 and an After migrating item cover setup.
2. **`skills/sdlc-implement/SKILL.md`, `skills/sdlc-revise/SKILL.md`:** both mirrors. A bug a user sees is reproduced in the browser when the stage has the route, and `verification` names the spec, its outcome and its failed requests. "Step 0.5 has no browser here" now applies only without the route, and `sdlc-revise` Step 5 says how Step 0.5 runs.
3. **`skills/sdlc-execute/SKILL.md`, `skills/sdlc-lite-execute/SKILL.md`, `process/review-fix-loop.md` Step 0.5, `CLAUDE-SDLC.md` § UI Verification:** a factory run has no MCP browser. Its UI checks go through the route, or are reported as not run. `process/factory-runbook.md` § 3.5 names the new smoke job.
4. **`process/verify-command.md` § Companion and the verify skill's template:** the verify skill is the project's one list of outside connections, which the factory holds more strictly.
5. **The bundle (`bundles/factory/tree/`):**
   - `with-browser` forwards a loopback port through the sandbox's proxy to the front end and points Playwright Test at it. It composes with `with-test-services`, and says `UNAVAILABLE: browser host (<why>)` and exits 75 when there's no route, or no answer.
   - `browser.py` reads `factory.json`'s new `browser` block. It refuses a host that isn't a private or tailnet address, since only those get the firewall's say. It finds the project's installed Playwright, adds `<host>:<port>` and each allowed host to the stage's sandbox settings, and writes `/opt/factory/browser.conf`. `agent_job.sh browser` runs it, and `workspace` installs the wrapper.
   - The implement and revise workflows call it before their sandbox settings are final, and execute's prompt names the route.
   - `factory-smoke` gains a `browser-host` job: an unsandboxed control holding a canary credential, then the agent probe in implement's own sandbox. The probe is `browser_probe.mjs`, judged by `browser_check.py`. It checks:
     - the app, its WebSocket and the GPU, and that the evidence comes back;
     - the forced flags, and a hostile client's own browser and launch options replaced;
     - the outside world and context proxies refused;
     - no run-server WebSocket opens on the host's loopback, against a control showing loopback answers;
     - the browser host's next port refused by the sandbox, and no credential visible.
   - `host/setup.sh`: the strict tier's opening (`STRICT_BROWSER_HOST`, `STRICT_BROWSER_PORTS`), before the private-range rejects. It is a private or tailnet address only, never the host's own, with a strict port pattern. The loaded rule is read back, and the browser host's other ports and the ports past each end of the range are probed. Real `nft` loaded the ruleset in a throwaway network namespace on the runner host, and a widened rule failed the read-back.
   - Playwright's tunnel connects from the client without the proxy, so a spec serves an allowed host's requests itself with `context.route`, fetched through the proxy. `with-browser` exports `NODE_USE_ENV_PROXY` and the hosts for that. On the runner host an allowed host answered through the proxy, another was refused, and the client still connected.
   - `render.py` counts the `browser` block as read at run time.
   - Tests: `tests/test_browser.py` (route, wrapper, verdict, and the smoke job under the policy), and `tests/test_host_setup.py` for the opening.
6. **`bundles/factory/seed/factory.json`, `seed/host/host.conf`:** the `browser` block (off by default) and the two `host.conf` settings, commented. `zsdlc-import-factory`'s `import.json` marks the block optional, since the incubator doesn't use it yet.

An outside review found smoke claiming more than it proved: the loopback check had no control, no hostile client was tried, and D6 promised a firewall safety net for any address. Those are the checks and refusals above. No `contract_changes.yaml` entry: the block is optional and off when absent, and seeds are never rewritten. A project opts in with Enablement step 14.

**Rationale:** the route keeps D2's shape. The agent's sandbox still has no way out but its proxy, and the proxy now allows one more address and port. Everything else the browser could reach is closed on the browser host, by rules the smoke job and the host's own check prove. Absence reports `blocked`, so a stage never claims a reproduction it couldn't run.

---

## 2026-11-20: A factory feature can start where its workload is

**Origin:** planning the factory's browser-based bug reproduction (`docs/current_work/ideas/factory-browser-repro_handoff.md`). z-sdlc proposed building it in the incubator first, as the incubator rule (CD, 2026-10-12) says. CD: the incubator first "seems counterintuitive considering its workload is nothing like" the pilot project's, so build it in the pilot project "then import". The pilot project runs WebGL end-to-end suites, two browsers to a duel; the incubator has no Playwright at all.

**Changes made:**

1. **`CLAUDE.md`** (the incubator rule): a feature whose workload the incubator doesn't have is built and proven in a project that installed the bundle and has it. It then goes into `bundles/factory/tree/` the way a fix found in such a project does, and the import hands it to the incubator.
2. **`.claude/skills/zsdlc-import-factory/SKILL.md`:** the same in the skill's opening, which already describes how the import keeps a pilot fix and copies it to the incubator.

**Rationale:** a feature proven where its workload doesn't exist proves little. The import already carries a project's change into the bundle and on to the incubator, so the only change is what may start in a project: a feature now, as well as a fix.

---

## 2026-11-19: The factory's code stages prove a bug before fixing it

**Origin:** CD compared the factory with another team's agent workflow, which makes a regression test that fails on the old code a rule for every fix. z-sdlc already had that rule (`CLAUDE-SDLC.md` § Bug-Fix Rule, `sdlc-lite-plan`'s bug-fix phase), but the factory's `sdlc-implement` and `sdlc-revise` never carried it: neither dispatch told the fixer it was a bug fix, and neither asked for the failing run, so a PR could show a passing test that had never failed.

**Changes made:**
1. **`skills/sdlc-implement/SKILL.md`:** step 3 dispatches a bug with the Bug-Fix Rule (reproduce, smallest test that fails on the unfixed code, then fix, with the failing run quoted and redacted; the closest check, and why, when a test isn't practical). Step 4 confirms the report quotes the failing run before the checks, has the fixer produce it if not, and says plainly when none could fail first. The brief's `verification` carries it, and Red Flags gets a row.
2. **`skills/sdlc-revise/SKILL.md`:** the same for a request that reports a bug, in steps 3 and 4 and Red Flags.
3. No schema change: the evidence goes in the brief's existing `verification` entries.

**Rationale:** a bug-fix test that passes on the unfixed code proves nothing, and CD reviews from the PR's description. The orchestrator still never edits code, so it checks the report and sends the fixer back rather than producing the evidence itself. The incubator's copies of both skills need `zsdlc-import-factory --to-incubator` (not run).

---

## 2026-11-18: The smoke check stops looping and reads its triggers from the verify skill; review dispatch and the round cap

**Origin:** Eight notes from a project's session, from the follow-ups after its v2.7.0 migration, sent at CD's request for z-sdlc to triage.

**What happened:** Each note was checked against z-sdlc's files:
- **Already in z-sdlc:** the Recorded Exceptions section and the zsh guidance, which went in with the previous entry, and the rules against putting markers inside a Markdown table and against reusing a marker's label, already in `project-section-markers.md` (§ What Markers Can't Hold; rule 2).
- **Ported here:** these problems.
  - The UI smoke check re-dispatched a launch failure with no limit, including one the phase couldn't fix, such as a stopped container runtime.
  - Its file patterns missed UI outside them, such as a plain-TypeScript client.
  - The verify template didn't say what a local run can't prove.
  - Its port and cleanup advice let a port the browser refuses pass a curl health check, and let a reused process ID be stopped.
  - A reviewer without a shell couldn't read the diff it was given.
  - The round cap offered CD nothing between stopping and proceeding.
  - A parking-lot entry promoted to a test had no ledger format.

**Changes made:**
1. **`process/verify-command.md` § Companion** states the contract the UI smoke check reads from a project's verify skill:
   - The launch prints `UNAVAILABLE: <what>` for a missing prerequisite outside the repo. The smoke check skips on it only when the app needed that prerequisite before the phase.
   - An optional `## Smoke Trigger Paths` section adds paths to the default patterns and takes precedence over the backend-only skip. CD sets it, maintain never changes it on its own, and it isn't derived from the feature map's `Source:` lines, which also name backend files.
2. **`sdlc-execute`, `sdlc-lite-execute`, `knowledge/testing/advanced-test-patterns.yaml`:**
   - The smoke check reads both.
   - A smoke failure that survives a third attempt goes to CD with each attempt's output (the 3-strike rule). It is never turned into a skip, since the step exists to stop work building on a broken render (headless: `escalated`).
3. **`sdlc-develop-verify-skill`:**
   - The template's launch prints `UNAVAILABLE:` and picks a port browsers allow, and for a browser-driven surface the health check loads a page through the browser.
   - Each process ID is recorded with its start time (`ps -o lstart=`), and cleanup stops a process only while that time still matches. The Tally example does this.
   - New template sections: **Out of Reach** (what no local run can show, as distinct from Unproven and `unreachable`) and the optional **Smoke Trigger Paths**.
   - CREATE step 1 asks what only production shows, and step 3 fills both sections. MAINTAIN's source readers return UI paths neither the defaults nor the list match (`ui_paths_uncovered`), and MAINTAIN reports them without changing the list.
   - The review and helper prompts check `UNAVAILABLE:` and the start-time match.
   - The Safety Rule on stopping says "only while it is still the same process", so the next maintain run updates every project's copy, and its review checks the Cleanup against it.
4. **`process/review-fix-loop.md`:**
   - **Reviewers without a shell (Step A):** a reviewer whose tools don't include Bash gets its diff in a file outside the working tree, since a file inside the tree would be staged with the work. `headless-mode.md` counts such a scratch file as local work.
   - **§ Round Cap:** CD can now pick one targeted check after the open findings are fixed. A fresh reviewer reads only the diff from round 3's state to now, and its findings go to CD. It is not a fourth round, and a headless run never takes it.
   - **`process/skill-agent-review.md`:** says the same about `sdlc-reviewer`, which has no shell.
5. **`process/discipline_capture.md`:** an entry can be promoted to a fitness function, a committed test that enforces it, written ``Promoted → `path/to/test` (fitness function)``. CD still approves it. Instead of the verification panel, it must fail without the behavior it enforces and pass in CI.
6. **`process/headless-mode.md` § Integration:** the smoke check's new stop, in both execute skills.

**Policy for CD:**
- A persistent smoke failure now stops for CD rather than looping or skipping.
- A verify skill can widen the smoke check's triggers.
- The round cap gains an option CD can pick.

**Rationale:**
- **Smoke loop:** a check that can't tell "the phase broke it" from "the machine can't run it" either loops on the second case or learns to skip the first.
- **Trigger paths:** the project says where its UI is, but its feature map isn't that list.
- **Targeted check:** at the cap, the cheapest useful next step is to read exactly what changed after the last round.

Release type: minor (a new optional section and output line in the verify skill that the execute skills read).

---

## 2026-11-18: The verify skill keeps CD's exceptions to its Safety Rules, and migration checks its base first

**Origin:** Two notes from a project's session, from adopting its hand-written verify skill through `sdlc-develop-verify-skill` and from its v2.7.0 migration.

**What happened:**
- **Verify skill:** CD made one exception to the Safety Rules for that project's app: the browser reads static assets read-only from a public CDN that no local copy can stand in for. The skill had nowhere to record it. Written inside the generated skill's Safety Rules section, it would have been deleted by the next maintain run, since MAINTAIN step 1 replaces that section whenever it differs from `references/safety-rules.md`. The project's step-6 reviewer caught it.
- **zsh:** the same run found that recipes an agent runs on macOS run under zsh, which doesn't split an unquoted variable into words. Checked here: with `x="a b"`, `set -- $x` gives zsh one argument and bash two. zsh also stops on a glob that matches nothing.
- **Stale base:** the migration ran on a branch cut from a local default branch nine merges behind its remote. That branch had already landed its own framework-file edits. Drift detection and the three-way merges compared against the old tree, part of the migration repeated work, and the PR conflicted in 25 files. GitHub runs no `pull_request` workflows on a PR with merge conflicts, so CI never ran, and only `mergeStateStatus: DIRTY` showed it.

**Changes made:**
1. **`sdlc-develop-verify-skill`**:
   - § Safety Rules: exceptions are CD's alone. Each goes in the generated skill's new **Recorded Exceptions** section, naming the rule, exactly what it allows, why, and who decided it and when. Stopping, secrets and evidence take no exception.
   - Adopt and CREATE step 3 write the section; the Troubleshooting row launches against an unlocalizable target only under a recorded exception.
   - MAINTAIN step 1 keeps the section, or adds it saying none, and reports an incomplete entry to CD. Text found inside Safety Rules besides the rules is shown to CD before the replace: an exception CD confirms moves to the new section, and the rest goes. A stray edit never becomes an exception on its own.
2. **`references/generated-skill-template.md`**:
   - The Recorded Exceptions section, after Safety Rules.
   - Launch steps 3–4 and the Health Check accept a target under an exception only where its entry says.
   - Shell guidance: write commands to run alike under zsh and bash, and put anything that needs word splitting or loose globs in a bash helper script.
3. **`references/dispatch-prompts.md`:**
   - The review prompt checks each exception entry, and checks that nothing goes beyond its entry. It doesn't judge CD's decision.
   - It also checks that commands run alike under both shells.
   - The helper-script prompt reads Recorded Exceptions and asks for a bash shebang.
4. **`references/safety-rules.md`:** its header says where exceptions live.
5. **`sdlc-migrate`:**
   - Pre-Flight step 0 fetches and counts how far the branch is behind `origin/<default>`. When it is behind, it asks CD to update first or go on (headless: `needs-input`). When it can't check, the assessment says so.
   - The report's Next Steps say to check a migration PR's `mergeStateStatus`.
6. **`process/headless-mode.md` § Integration:** the two new gate sites.

**Policy for CD:** the Safety Rules had no exceptions before this. CD can now make one per app, recorded in that app's skill.

**Rationale:** A rule that has to bend for one app needs a recorded place to bend, or the bend lives where the next refresh erases it. A migration measures drift against the tree it runs on, so that tree has to be current.

Release type: minor (a new section in the generated verify skill, which projects write into their own files).

---

## 2026-11-18: The factory imported from the incubator (8f83385..664b097): the review fixes handed back

**Origin:** CD (2026-11-18): "commit and send to incubator", after the outside-review fixes below.

**What happened:** `zsdlc-import-factory --to-incubator` at the incubator's `8f83385` wrote z-sdlc's fixes to `factory-gate-request.yml`, `factory-release-pr.yml`, `factory-smoke.yml` and `tests/test_release_gates.py` into the incubator, which re-rendered its three workflows and took them in #147. Its render, workflow policy and factory tests passed there (811, 46 skipped). The import then read every bundle file in sync, and the proof passed: the incubator at `664b097` took the bundle unchanged, and an empty project rendered all 19 templates and passed the workflow policy and the tests.

**Changes made:**

1. `.claude/skills/zsdlc-import-factory/import.json`: `last_import` is the incubator's merge of #147, so z-sdlc's next change to these files no longer reads as changed on both sides.
2. No bundle code or seed changed: the range's only factory commit is the hand-back itself.

**Rationale:** Until the incubator took z-sdlc's copies and the import recorded it, the next z-sdlc change to any of them would have read as a conflict, and the proof would have installed the incubator's copies without z-sdlc's changes.

---

## 2026-11-18: An outside review of a project's v2.7.0 migration: four text fixes and four factory workflow fixes

**Origin:** The same project's v2.7.0 migration PR had a review by another vendor's model. The project's session sent the 13 findings that concern upstream text here to judge; it had checked four of them against the files.

**What happened:** Each finding was checked against z-sdlc's files. The four in core text hold. Of the nine in the factory bundle's workflows, five hold and are fixed here, three hold but need a decision CD owns, and one is a false alarm.

**Changes made:**
1. **Bug-Fix Rule** (`CLAUDE-SDLC.md`; `knowledge/architecture/debugging-methodology.yaml` § fix_discipline): the quoted failing run has secrets and personal data redacted. A failure message can carry a token, a connection string or a request's data, and a commit is permanent.
2. **`knowledge/architecture/security-review-taxonomy.yaml` § case_aliasing:** the one mitigation becomes two. Fold names to decide what to refuse, so an alias of a protected path is refused. Match as GitHub does (case-sensitive, last match wins) to decide what gets code-owner review: GitHub leaves an alias of an owned path unowned, so a folded match would call it reviewed. The factory's guard already did both (`protected` and `owner_on_github`, 2026-11-05 below); the knowledge text now says so.
3. **UI smoke skip** (`sdlc-execute`, `sdlc-lite-execute`, `knowledge/testing/advanced-test-patterns.yaml`): an occupied port is a skip only when it is the port the app used before the phase. A phase that moved the app to a port already in use caused the failure itself.
4. **`sdlc-status`:** a lite result left in `sdlc-lite/` is Complete when the catalog says Complete, which `sdlc-lite-execute` sets at its final commit and `sdlc-archive` step 2 cross-checks. Otherwise it is Executing, shown as Executing? when commits already name the ID. `sdlc-archive` takes a never-moved result, but status showed it as Executing forever. The project's suggested row repeated the Executing row's condition, so the row keys on the catalog instead.
5. **The factory bundle's workflows** (`bundles/factory/tree/templates/`), fixes found in a project that installed it:
   - **`factory-release-pr.yml`:** the open release PR is looked up with this repository's default branch as its head (`head=owner:branch`). `gh pr list --head` also matched a fork's branch of the same name, so a fork's PR into the release branch could be announced as the release PR. The release-marker check is `jq -e … contains`, not `jq | grep -q`: under `pipefail`, grep's early exit could kill jq on a long PR body and read as "doesn't release".
   - **`factory-gate-request.yml`:** a retry that finds the release PR already open runs the cleanup of stale release PRs and waiting gate runs too. Before, it returned first, so when the run that opened the PR failed during cleanup, stale release PRs stayed open, and merging one would deploy code the gate isn't at. Both listings of gate runs now paginate. New test `test_a_retry_that_finds_the_release_pr_open_still_cleans_up` fails on the old template.
   - **`factory-smoke.yml`:** the `mcp-services` job fails on a `services.json` that is missing or isn't `{"services": [...]}`, instead of reporting that it lists no MCP service. The `planning-sandbox` job already failed on such a file.
   - `import_factory.py --prove` passes in the incubator and in an empty project: every template renders, the workflow policy passes, and so does the whole factory suite. The incubator takes the changes with `--to-incubator`.

**Declined:** The finding that `factory-revise` and continued implementation run `services.py` from the PR's tree. `factory_branch.sh switch` lays main's `services.py` and `services.json` over the branch before that step (`test_factory_branch.py` covers it), and `check` refuses a branch that changes either.

**Open, for CD:**
- **Bypass actors on the pinned branches' ruleset.** The gate request checks rule types from `rules/branches`, which doesn't return bypass actors, so a ruleset with bypass actors passes there. `bootstrap.py` checks that the ruleset has none. Checking them in the workflow needs a token that can read the ruleset's bypass actors; whether the job's tokens can is unverified.
- **The smoke's left-out-tool probe** passes when the agent never tries the tool and the harness still lists it. Closing that means requiring either an attempt or the tool's absence from the init message's tool list. A real run must first show whether MCP tools always appear there.
- **`factory-release-pr`'s concurrency group** keeps one pending run, so a third merge in quick succession cancels the second's run. That PR then gets no link to the release PR, though its commits still ship in it. Per-PR groups would bring back two runs creating the same PR.

**Rationale:** An outside review sees what the authors stopped seeing, and calls some things wrong that aren't. Checking each finding against the files kept the four real core gaps and the five real workflow gaps, and left out the false alarm. Release type: patch.

---

## 2026-11-18: What a project's v2.7.0 migration carried back: fixes it had made to its copies of framework files

**Origin:** A project that installed z-sdlc migrated from v2.1.5 to v2.7.0 on 2026-11-18. Its own copies of framework files carried 44 edits in places v2.7.0 never touched, so after the migration they still differed from upstream. The edits came from a configuration audit and from the agent-format work already ported in the 2026-11-17 entry below. CD had that project's session send them here; z-sdlc decided what to adopt, generalize or decline. Each one is ported onto z-sdlc's current text, not copied.

**What happened:** Most of the edits were contradictions z-sdlc had left in its own text, and two of them were wrong when checked against the framework:
- **Four rows still said "Size is not an exception."** They contradicted the Manager Rule's Delegation Economics Exception, and two more lines had the same problem. The 2026-11-14 audit fixed four other places and missed these.
- **Two places still said "all findings must be fixed".** That contradicts the review loop's exit bar.
- **`sdlc-archive` called step 4 "the ONLY AskUserQuestion".** Step 9c and step 12 ask too, and so does step 0 when it reconciles. The project's version missed step 0.
- **The project's `sdlc-status` rows skipped `sdlc-lite/completed/`.** That is where `sdlc-lite-execute` moves a finished lite deliverable, so those rows would have hidden exactly the deliverables that are ready to archive.
- **Two descriptions were already over Claude Code's 1,536-character cap.** `sdlc-reflect` was at 1,604 and `sdlc-audit` at 1,541, so the listing cut off their anti-triggers. Claude Code's skills docs ("Skill descriptions are cut short", read 2026-11-18) say the combined `description` and `when_to_use` are capped at 1,536 characters (`skillListingMaxDescChars`). When the listing outgrows its budget (1% of the context window), it drops whole descriptions, starting with the least-used skills.

**Changes made:**

1. **Manager Rule.** These now follow the Delegation Economics Exception and its failed-dispatch rule:
   - `sdlc-execute` and `sdlc-lite-execute`: the "This phase is small" row.
   - `sdlc-tests-create`: the manager paragraph, the failed-dispatch rule and the compile-error row.
   - `sdlc-tests-run`: the one-line-fix row.

   A fix that passes the test is applied, re-tested and reviewed by SDET. Anything that needs diagnosis still goes to SDET.
2. **Exit bar.** `sdlc-plan`'s Post-Execution Review note and `templates/sdlc_lite_plan_template.md` now state `review-fix-loop.md` § Exit Bar: no critical or major finding open, no INVESTIGATE or DECIDE finding unresolved, and the minors still open after their batched pass listed for CD.
3. **`sdlc-archive`.** Step 4 is renamed the Main Approval Gate and names the other points that ask: step 0, step 9c and step 12. Step 9d and the Red Flags row agree with it.
4. **Trigger lists trimmed to one phrase per intent** in `sdlc-audit`, `sdlc-debug-incident`, `sdlc-develop-skill`, `sdlc-explain`, `sdlc-ingest` and `sdlc-playbook-generate`. This applies `sdlc-develop-skill`'s own rule. `sdlc-reflect`'s description is rewritten as a trigger, not a summary.
   - `sdlc-debug-incident` loses its "Use when…" sentence, which repeated the first sentence ("Required workflow for any production incident…").
   - `sdlc-develop-skill` loses its "Enforces…" summary.
   - `sdlc-explain` writes `/eli5 [topic]`: the skills docs say angle brackets in a description show as `&lt;`/`&gt;`.
5. **Agent names come from `agent-selection.yaml`, not a roster.** Projects name their own agents.
   - `sdlc-create-reference-doc` loses its author and quorum table and keeps the two categories with no owning domain.
   - `sdlc-debug-incident` loses its symptom-to-agent list, which its own Red Flags row ("I'll hardcode the agent matrix") already forbade. It adds the project's security-review agent if the project has one, and otherwise asks CD who assesses.
   - `sdlc-tests-run` loses its fallback example and its list of domain agents.
6. **Fixes and gaps:**
   - **`sdlc-status`** lists lite deliverables in `sdlc-lite/` (plan ready, executing) and in `sdlc-lite/completed/` (complete).
   - **`sdlc-develop-skill`:**
     - It states the 1,536-character cap and why it matters.
     - "Framework-owned" means listed under `installed_files` in `.sdlc-manifest.json`. Other skills are the project's, or come from other tools.
     - Its Exploration example is just `sdlc-idea`.
   - **Where descriptions are reviewed:** `sdlc-reviewer` checks the cap and reports a longer description as Major; `process/skill-agent-review.md` and `zsdlc-create-skill` add it to their checklists.
   - **`sdlc-research`** suggests starting points instead of requiring `site:` queries, as `zsdlc-research` does. It keeps the known gaps from step 2.
   - **`sdlc-develop-agent`:** the dismissal-defense row says what to do.
   - **`sdlc-audit`:** an empty improvement result is valid once the correction signals have been checked.
   - **`sdlc-tests-run`:** the example names `timing-paradigm.yaml`. `timing-defaults.yaml` is a template a project may never fill.
7. **`sdlc-plan`'s boundary** sends moderate-complexity work that needs no spec to `sdlc-lite-plan`, matching `commands.md`: complexity is the trigger, not file count.
8. **Policy: an unconfirmed suspicion is reported, not dropped.** `sdlc-compliance-auditor` reports a gap it has located but can't confirm as **info**, marked "unverified — check X", with what would confirm it. A suspicion it can't locate is still not reported, and minor or above still needs all four pieces of evidence. This matches the review loop's INVESTIGATE class: a finding nobody has diagnosed yet goes to diagnosis, not to the bin.
   - `compliance-methodology.md`'s Info level says the same.
   - `sdlc-audit`'s triage, and step 11 of the methodology, run each check first. A confirmed suspicion is triaged at its real severity, and a refuted one is dropped. Step 11 no longer skips while one is open.
9. **Bundle skills named conditionally.**
   - `sdlc-idea` routes visual/UI work to `sdlc-design-consult` if the design bundle is installed. Otherwise it routes to a design agent from `agent-selection.yaml`, if the project has one.
   - `sdlc-reflect` calls it "the design bundle's `sdlc-design-consult`".
   - `zsdlc-create-skill` says a core skill that routes to a bundle's skill names the bundle. Every other core reference to a bundle skill (the factory's and github-provenance's) already did.
10. **Migration (`sdlc-migrate`, `process/project-section-markers.md`):**
    - **§1.2a sizes a drifted file per hunk.** Each project hunk is subsumed (take upstream), untouched (re-apply) or combined (merge), rather than counted as conflicts. A file whose fix upstream already took reads as all conflicts but is all subsumed.
    - **The markers doc gains § What Markers Can't Hold:** a replacement of upstream text, YAML frontmatter, and table rows.
    - **§2.1c, and §1.2a's drift gate,** drop "wrap in markers" for those edits and offer to re-apply them instead.
    - **§4.6** lists the project's fixes to framework text under Upstream Candidates, since upstream is their only durable home.
    - **§3.2** compares an agent's memory and Surfacing Learnings sections with the template sentence by sentence. In the project, 6 of 15 agents had kept those headings but lost the template's routing sentences.

**Declined:**
- The whitespace-only hunks.
- The project's own knowledge file in two Integration lines. z-sdlc has no such file.
- The project's design agent in place of `sdlc-design-consult` (item 9 generalizes it instead).
- Deleting `commands.md`'s Design section. It is already marked optional, as the factory's section is.

**Open:** MIRROR-style markers for the agent template's memory and Surfacing Learnings sections, so a project's agents could be checked mechanically for drift. The MIRROR convention covers process-doc sections copied into skills, which migration overwrites. Agents belong to the project and are updated in place (§3.2), so extending it is a design question for CD. §3.2's sentence-by-sentence check covers the gap until then.

**Rationale:** A rule that an older line contradicts gets followed half the time. A project that fixes framework text in its own copy has no marker that keeps the fix, so the fix belongs upstream; otherwise every project hits the same contradiction and repairs it separately.

---

## 2026-11-18: The factory imported from the incubator (32271b0..8f83385): z-sdlc's copies handed back

**Origin:** CD (2026-11-18): "push and hand the factory changes to the incubator", after the agent-format port below.

**What happened:** `zsdlc-import-factory --to-incubator` at the incubator's `0a53446` wrote what z-sdlc was ahead on into the incubator, which took it in #146: the shellcheck fixes in `host/setup.sh` and `host/setup-ci.sh` (kept `ahead` by the last import), `process/factory.md` with Context7's plain tool names for factory runs, and the stage skills `sdlc-triage`, `sdlc-implement` and `sdlc-revise` with the narrower headless exception and final-message-only review dispatches. The factory tests passed there (810, 46 skipped). The import then read every bundle file in sync, and the proof passed: the incubator at `8f83385` took the bundle unchanged, and an empty project rendered all 19 templates and passed the workflow policy and the tests.

**Changes made:**

1. `.claude/skills/zsdlc-import-factory/import.json`: `last_import` is the incubator's merge of #146, so z-sdlc's next change to these files no longer reads as changed on both sides.
2. No bundle code or seed changed. The incubator's other factory commits in the range change only its production tier, which the bundle excludes. They also change its README's file table, which moves the production runner's request client to `host/`. The bundle's generic README seed doesn't list the production tier, so it needs no matching change, and the report's check item was accepted.

**Rationale:** Until the incubator took z-sdlc's copies and the import recorded it, the next z-sdlc change to any of them would have read as a conflict, and the proof would have installed the incubator's copies without z-sdlc's changes.

---

## 2026-11-17: Agents name their triggers in prose, send progress updates over a real channel, and are granted tools by exact name

**Origin:** A project that installed z-sdlc audited its Claude Code agent configuration on 2026-11-17 and changed its copies of the framework files. CD made each decision there: drop the example dialogues, keep the scenarios in a When to invoke section (the format Anthropic's guide uses), have progress updates reach the orchestrator, and let agents store memories as well as read them. That project's session sent the changes here to be carried upstream. Five of its commits touch framework files; they are ported onto z-sdlc's current text, not copied.

**What happened:**
- **Example dialogues.** Claude Code sends every agent's description with every request, and z-sdlc asked for one or two `<example>` dialogues in each. Anthropic's agent-writing guide (the `plugin-dev` plugin's `agent-development` skill) dropped its own dialogues on 2026-04-28 (its commit `ce721c1f1d`). It names the typical triggers in the description and keeps the worked scenarios in a "When to invoke" section of the agent body, which loads only when the agent runs. In the project, 17 descriptions totalled 24,307 characters with dialogues, 13,197 with none, and 16,047 in this format.
- **Progress updates went nowhere.** The protocol told agents to emit JSON progress updates. But text an agent writes while working stays in its own transcript, and the orchestrator receives only the final message. The project's probes in Claude Code showed:
  - an agent gets only the tools its `tools:` line names, and no agent listed SendMessage, so it had no channel;
  - `main` accepts SendMessage only from background subagents, and an update sent from one arrives mid-turn, before the completion notice;
  - a foreground dispatch has no mid-task channel;
  - SendMessage's own instructions ask for prose, not JSON.
- **Tool grants.** A tool named in a `tools:` line loads directly, with no ToolSearch. A server prefix grants every tool on the server and loads all of their definitions: one agent's prefix grant loaded about 250 tool definitions, about 240K tokens per dispatch. The project's CLAUDE.md told agents to use its memory store, Context7 and LSP, and no agent's `tools:` line granted them.

**Changes made:**

1. **`templates/agent-template.md`:**
   - The description gives a topic list in "Use this agent when…", names its scenarios in "Typical triggers include…" in body order, adds a seam sentence when a confusable sibling exists, ends its prose with `See When to invoke in the agent body.`, then the Do-NOT-use boundary. No `<example>` or `<commentary>` blocks.
   - A `## When to invoke` body section goes before every other section: 2–4 scenario bullets plus `Seam:` bullets, 5 at most, in prose with no `user:` / `assistant:` turns. New here (CD, 2026-11-18): a confusable sibling is an agent the Do-NOT-use boundary names, one seam bullet may cover several, and past 5 bullets the scenarios merge first.
   - The default tools include `SendMessage`.
   - New here, from Claude Code's tools reference ("Glob tool behavior", read 2026-11-17), which matches the project's probes: on macOS, Linux and WSL, Glob and Grep are out of the default tool set and searches go through Bash. A subagent gets them back only when it lists them without Bash, so a read-only agent lists Glob and Grep without Bash. A Bash agent keeps them for Windows. `sdlc-develop-agent` says the same.
   - The tools guidance says every tool the body tells the agent to use must be listed, an MCP server's tools are named one by one, and a project's own MCP grants belong in its CLAUDE.md.
   - The Communication Protocol sentence asks for short plain-text updates sent to the orchestrator. Its canonical "Read … and follow the canonical agent communication protocol it defines" opening is unchanged, so the phrasing contract is untouched.
   - New here: the Persistent Agent Memory guidelines say never to save a secret, credential, token or environment-variable value. `project_memory` (item 2) covers only an MCP memory store, so the rule hadn't reached `.claude/agent-memory/`, which every project without a memory store relies on. `sdlc-migrate` updates these guidelines in existing agents (§3.1), so it reaches them on the next migration.
2. **`knowledge/architecture/agent-communication-protocol.yaml`:**
   - A `delivery` section (`channel`, `no_channel`, `handoff_wins`, `dispatch_prompt_wins`, `cost`). Updates go only to the agent that dispatched you. A foreground dispatch, a harness without a messaging tool or a failed send means no channel: stop sending, don't retry another recipient, and carry the progress in the handoff. An update carries status only, so every finding must also be in the handoff. A dispatch prompt asking for the final message only overrides the section.
   - A `rendering` rule: the first line is the status sentence, then `name: value` lines. The `minimal_example` is plain text.
   - Renames: `when_to_emit` is now `when_to_send`, and `emit-during-long-tasks` is now `send-during-long-tasks`, qualified "when you have a channel". A blocked update's first line starts with `BLOCKED:`, and the BLOCKED state is returned as the handoff in every case. code-reviewer's `remaining` is now a count, which renders as a number, and security-engineer's list of uncovered domains is renamed `remaining_domains` so it doesn't clash with that count.
   - A `project_memory` section that names no memory product and covers an MCP memory store, not an agent's own `.claude/agent-memory/` directory. Never store a secret, credential, token or environment-variable value. Store only what was confirmed, once, after searching. A review dispatch stores nothing unless its prompt says to. Name each stored memory in the handoff, whose `common_elements` gain "Memories stored".
   - The headless rule is the project's (CD, 2026-11-18): a headless run stores nothing unless the caller's prompt names the memory store, and what it would have stored goes in the handoff. No one reviews what a headless run stores, and the factory's proposed memory store would make that a factory run's writes. `process/headless-mode.md` counted every write to an adapter's memory store as local work, so it now separates the two (item 15).
   - `dispatch_prompt_wins` overrides every progress-update instruction, `send-during-long-tasks` included.
3. **`knowledge/architecture/investigation-report-format.yaml`:** "progress JSON" becomes progress updates sent to the orchestrator, and multi-file reviews skip them when the dispatch prompt asks for the final message only.
4. **`process/skill-agent-review.md`:** the checklist carries the description format, the When to invoke section and the tools rule.
5. **`agents/sdlc-reviewer.md`:**
   - Grades: dialogue blocks are Major. A body scenario the description doesn't name, including a missing typical-triggers sentence, is Major, because routing reads only the description. Wrong order, a missing pointer or a named trigger with no scenario is Minor. A missing When to invoke section is Minor, and a transcript-shaped one is Major.
   - New here, from an open item of the project's review: a confusable sibling that the description names but no `Seam:` bullet covers is Minor.
   - `tools:` missing a tool the body uses is Major, a protocol agent without `SendMessage` is Major, and an MCP prefix grant is Minor. New here (CD, 2026-11-18): a tool the project's CLAUDE.md requires of agents doing this agent's work is Major when missing too; the framework's own agents are exempt. "Trigger quality" replaces "example quality".
   - A checklist item's own severity overrides the general "missing required sections" Critical, and the workflow and self-verification checklist carry the new cross-checks.
   - Its own description and When to invoke follow the format.
6. **`agents/sdlc-compliance-auditor.md`:** its description and When to invoke follow the format. Each framework agent's former second example ("did the migration…") is now a scenario, with a `Seam:` bullet routing the other reading to its sibling. Neither agent sends progress updates, so neither gets `SendMessage`, and neither names a memory store's tools.
7. **`skills/sdlc-develop-agent/SKILL.md`:** the description rules, the seam sentence, the tools rules (`SendMessage`, every tool the body uses, exact MCP names), the When to invoke section in step 3a, and two rationalization rows. New here: the tools step reads the project's CLAUDE.md for the tools its rules require of agents and grants them by exact name, and the full-engineering set includes `LSP`, as the template's does. A project that runs the factory gets Context7's plain names too (item 9), and step 3h names the no-secrets memory guideline.
8. **`skills/sdlc-migrate/SKILL.md`:**
   - The description and When to invoke are project-owned: a migration never adds or rewrites them, and §3.4 suggests a fix. A Knowledge Context section that §3.2 adds goes after When to invoke.
   - New here: §3.1 and §3.2 bring the Communication Protocol sentence to the template's wording, so an old "Emit structured JSON progress updates" sentence doesn't contradict the protocol. `tools:` stays project-owned, so an agent left without `SendMessage` is listed for §3.4.
   - New here: §3.4 flags an agent that sends progress updates without `SendMessage`, one missing a tool the project's CLAUDE.md requires of it, and an MCP server granted by prefix. Both are advisory, since `tools:` is project-owned, and its gate rule says how an approved description fix or tool grant is applied.
9. **`CLAUDE-SDLC.md`:** an "Agent tool grants name each tool" convention covering Context7, LSP, the project's memory store and `SendMessage`, by the names the session lists (a plugin-installed server's tools carry the plugin's prefix). The project's own grant list goes in a project-owned part of its CLAUDE.md, where `sdlc-develop-agent` reads it.
   - New here: a project that runs the software factory also grants Context7's plain names (`mcp__context7__resolve-library-id`, `mcp__context7__query-docs`). A factory stage that connects an MCP server connects only Context7, as a server named `context7`, under `--strict-mcp-config` (`agent_job.sh mcp`), so an agent granted only a plugin install's names would have no Context7 in factory runs. Granting both is safe: Claude Code's errors reference ("Agent would be spawned with zero tools", read 2026-11-17) refuses a subagent only when every entry in its `tools:` list fails to resolve. `process/factory.md`'s `--strict-mcp-config` rule says the same, and goes to the incubator with the factory skills (item 10).
10. **`process/review-fix-loop.md` and the skills that mirror its review blocks** (`sdlc-execute`, `sdlc-lite-execute`, `sdlc-review-code`, `sdlc-create-reference-doc`, `sdlc-plan`, `sdlc-lite-plan`, and the `factory` bundle's `sdlc-implement` and `sdlc-revise`): new here (CD, 2026-11-18), a "Final message only" rule. Each reviewer's prompt asks for its findings in its final message, with no progress updates. Both mirrored blocks carry the sentence, because the protocol's advice to do this in parallel review fan-outs reached only the agents, never the dispatching skill. The factory skills' new copies still go to the incubator with `zsdlc-import-factory --to-incubator`.
11. **`BOOTSTRAP-LITE.md`:** the lite agents' frontmatter rules and When to invoke section follow the full ones. Their Knowledge Context goes after it. Lite installs no communication protocol, so lite agents send no updates and get no `SendMessage`.
12. **`agents/AGENT_SUGGESTIONS.md`, `skills/sdlc-initialize/SKILL.md`, `process/knowledge-routing.md`:** three mentions of `<example>` blocks or emitted updates follow the new format.
13. **`.claude/skills/zsdlc-audit/references/compliance-methodology.md`** (framework development, not installed): Dimension 8 checks the description format, When to invoke and the tools rule.
14. **`plugins/context7-setup.md`:** new here. The guide installed the plugin but said to expect `mcp__context7__…` names. A plugin install's tools are `mcp__plugin_context7_context7__resolve-library-id` and `…__query-docs` (the plugin's `.mcp.json` names its server `context7`). The guide now gives both forms and a "Granting It to Agents" section with the factory's plain names (item 9).
15. **`process/headless-mode.md`:** new here. Its "local work" paragraph counted every write to an adapter's memory store as local. It now covers the framework's own knowledge-layer updates (discipline capture, knowledge-store updates), even when an adapter writes them to its store. An agent's own memory-store writes are left to the protocol's `project_memory` rule (item 2). The `headless-stop-rule` block, which binds a headless run's subagents too, says the same, and its 33 copies in the `sdlc-*` skills match it again. They include the `factory` bundle's `sdlc-triage`, `sdlc-implement` and `sdlc-revise`, whose new copies go to the incubator (item 10).

Not carried: the project's own agent scenarios, its tool lines and standard grants (the memory store's, Context7's and LSP tool names), its deployment agent's provider tools, and its own linter, which isn't part of z-sdlc.

**Rationale:** Routing keeps the same signal in the description at about two thirds of the dialogue cost, and each agent keeps its scenarios at no per-request cost. The protocol's updates now travel over a channel that exists, and fall back to the handoff when there isn't one. Grants by exact name let agents follow the project's rules without loading every tool a server has. Adapters: no standard phrase changed. The new rule that `tools:` must grant every tool the body uses also applies to an agent body an adapter rewrites to call its own tools.

---

## 2026-11-17: CI skips the jobs a change doesn't need, never the run

**Origin:** CD (2026-11-16), in a project's execution session: "for docs only commit messages, we should add this as an upstream rule in z-sdlc." That session relayed it. CD (2026-11-17), after the draft's reviews: drop the rule, keep what the experiment found, and write up gating in CI instead.

**What happened:**
- In one project, a draft pull request took about 141 pushes in 8 days. Each push re-ran a pre-merge workflow of about 19 jobs, with a median wall time of about 72 minutes, and 6 of one session's 10 pushes were docs-only commits.
- The directive asked for docs-only commits to carry GitHub's skip note. To be safe, the draft rule needed five checks:
  - the commit is docs-only by nature;
  - its branch has no pull request, or a draft one;
  - nothing the skip silences matters;
  - no other commit rides under it;
  - no merge can carry it to the default branch.
- Four adversarial review rounds found 2 critical and 4 major problems, then 1 and 5, then 0 and 3, then 0 and 1 (a merge queue can carry the note).
- The checks fail on GitHub's default merge settings, in every project with the factory bundle (its advance runs on `pull_request: closed`, which the note silences), and in the project that prompted it. So the rule would almost never apply. It was dropped before it was committed.
- Gating inside CI saves the same runs without those traps, and the incubator's CI already works that way.

**What GitHub did** (seen 2026-11-16 in a throwaway private repository, with one workflow on `push` and one on `pull_request`, over three passes and 53 runs; not in GitHub's docs unless marked):

| Case | Result |
|---|---|
| A push whose head carries the note, with or without other commits under it | no `push` run |
| A push with a note commit under a commit without one | runs |
| A note commit pushed to a draft PR whose head had none | no `push` run, no `synchronize` run |
| An empty commit without the note pushed on top of it | both run, and so do marked ready and merged |
| A PR whose head carries the note, when opened, marked ready, merged or closed unmerged | no `pull_request` run (the docs say only "the HEAD commit of a pull request") |
| The default branch after a merge commit merge | runs |
| After a squash merge with `COMMIT_MESSAGES` (a new repository's default) | no run: the squash commit's message holds the note |
| After a squash merge with `PR_BODY` | runs |
| After a rebase merge whose head was the empty commit | no run: the rebase dropped the empty commit, and the note commit became the head |
| A release-style `git merge --no-ff` of a range holding a note commit, or of a tag on one | runs |
| A lightweight tag pushed onto a note commit | no run (a tag on a commit without one runs) |

**Not tested:**
- merge queues;
- a `BLANK` squash message;
- `reopened` and `labeled` runs, and `workflow_run` chains;
- annotated tags;
- a fast-forward of a deploy branch onto a note head;
- services other than GitHub Actions that build from the repository and may honor the note too.

**Documented** (GitHub's "Troubleshooting required status checks", "Compare two commits" and "Control the concurrency of workflows and jobs", read 2026-11-17):
- a required check whose workflow is skipped by path filtering, branch filtering or a commit message stays Pending and blocks the merge;
- a job skipped by its condition reports Success;
- the compare API lists at most 300 changed files;
- by default a concurrency group holds one pending run, and a newly queued run cancels it.

**Changes made:**

1. **`knowledge/testing/test-infrastructure-patterns.yaml`** § `ci_execution`, a new `change_gating` entry:
   - **One aggregate check is required,** on `if: always()`. It reads each job's result, so a failed gate can't skip it into a pass.
   - **A detecting job, doing nothing else, sets one output per area** from the compare API. An area's patterns cover every path its jobs read, and the workflow file is in each of them.
   - **Any doubt runs everything.**
   - **`concurrency` cancels a pull request's superseded runs only.** Every other run gets a group of its own, since a group's newly queued run cancels its pending one even without `cancel-in-progress`. One group per branch would drop a default-branch run that was waiting. With change detection, no later run would check that merge's changes either, since each run checks only its own push's files. The incubator's CI had this gap, and fixed it in its own PR.
   - **The triggers:** no path filter on a required workflow, and `merge_group` with a merge queue.
   - **Never a commit-message skip,** with the findings above in short.
2. **`knowledge/provenance_log.md`:** an entry for the experiment and the two docs pages, since GitHub can change the behavior seen.

**Rationale:**
- **A skip note costs more than it saves.** A missed skip costs minutes; a wrong one can skip a deploy, a release, or the factory's advance, and leave a pull request blocked on checks that never start.
- **Gating in CI decides from the files changed,** not from what the committer believed about them. It saves the same runs on every push, draft or not, and works the same on GitHub's default settings.

**Release:** patch (guidance in an existing knowledge store).

---

## 2026-11-17: The factory imported from the incubator (6094011..32271b0): the CI tier's optional GPU

**Origin:** CD (2026-11-16/17): a pull request's code may use a GPU on a CI-only host, after the incubator's measurement of what a GPU does for the CI tier's Playwright browser suites.

**What happened:** The incubator added `CI_JOB_GPUS` (#140: one CDI device name per CI slot, checked by setup and the launcher, a library layer on the job image, an isolation probe) and took z-sdlc's review fixes (#141). It then took z-sdlc's own changes back (#142), which cleared the import's two [fix first] items, and this import followed.

**Changes made:**

1. `bundles/factory/tree/host/ci_launcher.py`, `setup.sh`, `setup-ci.sh` and the tests `test_ci_launcher.py`, `test_host_setup.py`: the incubator's versions (five files changed on both sides, the incubator's holding both sets). z-sdlc's own shellcheck fixes in `setup.sh` and `setup-ci.sh` are kept, and stay `ahead` for the incubator.
2. `process/factory.md` step 10: a GPU bullet under the CI tier's browser-suite notes (what the setting is, what setup needs and refuses, that the project's Playwright config must ask for the GPU, and that the host should do nothing else).
3. `bundles/factory/seed/host/host.conf`: a commented `CI_JOB_GPUS` after `CI_CPU_QUOTA`.

**Rationale:** The setting is off by default and changes nothing for a project that doesn't set it, so it is documented where the CI tier's other settings are.

---

## 2026-11-17: The CI tier follow-ups' review fixes

**Origin:** CD (2026-11-17), on the final review of the follow-ups below: "fix those yes, then send them over."

**What happened:** Two fresh reviewers checked what no one had reviewed: the follow-ups' last launcher fixes and their tests, and the docs and changelog against the code. Neither found anything critical or major. The code review found four minor problems, and the docs review found five things to fix before a release and a few smaller ones.

**Changes made:**

1. **`host/ci_launcher.py`:**
   - **Each slot holds a lock while its cycle, or its stop's removal of registrations, runs** (`slot-N.lock`, never removed). Slot 1's sweep of a retired slot takes it without waiting, and leaves the slot alone while it's held. A stop removes its container and JIT config before it takes the lock, so a stop waiting behind a sweep still removes them in time. Before this, the sweep could delete a record that the retired slot's live cycle had just rewritten with a new runner's ID, leaving that runner with no record. It was the third review to find a race between the sweep and a live cycle, so this closes the whole class rather than the one case.
   - **Failed cycles no longer pile up pending markers.**
     - The token comes before the marker, so a cycle that can't get one writes none.
     - A refusal from `generate-jitconfig` (a 4xx other than 409) drops the marker, since GitHub registered nothing (`Refused`).
     - A lookup that fails ends `resolve_pending`'s pass, rather than each marker waiting out a timeout in turn. The reviewer worked out that, on a network dropping packets, about eleven markers would take a slot's stop past its six minutes.
   - **The tidy-up:**
     - a cycle removes its slot's temporary files that a killed write left;
     - the sweep tidies every retired slot, including one whose stop removed every registration: its temporaries, and its failure count once it holds nothing.
   - **`retire`** reads the slot's record without a separate existence check. The sweep removing it in between made `retire` answer "not idle: FileNotFoundError".
2. **`host/setup.sh`:** the runners' archive is downloaded and checked once, the first time a runner needs it, and every runner unpacks that one. Before, each runner downloaded in turn, so a second runner's failed download left the first, already upgraded, stopped until setup ran again. Now a failed download stops setup before any runner is stopped. The archive (`$RUNNER_HOME/.actions-runner-<version>.tgz`) is removed after the runners' loop. One left by a setup that stopped partway, at any version, goes with the next download.
3. **`process/factory.md`:**
   - Enablement step 8: the upgrade sentence says every runner is as it was after a failed download, and that this applies to the strict and planning tiers only, since the CI tier's runner version is a job-image input.
   - D3 rule 2: the database address's other ports are probed only when it's private or tailnet, and only those in `PROBE_PORTS`.
   - The CI tier's step 4:
     - a reboot or a trip stops a slot mid-job; setup no longer does;
     - a refused name isn't kept;
     - the 404 rule covers leftovers and `retire`.
   - The setup notes: slot 1's sweep runs at the start of its cycles, spares a busy runner, and leaves a slot alone while its own process runs.
   - Step 12.4: regenerate the audit's workflow after a release that changes `runner_audit.py`, since the workflow carries its own copy.
4. **`process/factory-runbook.md`:** the same for the audit, in its list of what to regenerate.
5. **This changelog:**
   - the follow-ups' upgrade notes now name the `x86` refusal, the one change that can fail a project's CI after migrating;
   - the import entry no longer says the deleted handoff remains.
6. **`docs/current_work/ideas/runner-audit-reads-audit-log_handoff.md`:** its references point to names and quoted phrases, not line numbers, which had drifted (`create_app.py`'s two by about 20 lines, `factory.md`'s by about 300).
7. **Tests:**
   - `tests/test_ci_launcher.py`:
     - the sweep leaving a locked slot alone, and a cycle and a stop holding the lock (a stop waiting on it has already removed its container);
     - a cleanly retired slot tidied;
     - a retired slot found by its marker alone;
     - failed cycles leaving no markers, with a 5xx and a 409 keeping theirs;
     - a failed lookup ending the pass;
     - `retire` surviving a record removed mid-read;
     - the temporaries' tidy-up;
     - the temporary-name test now looks while the file exists.
   - `tests/test_host_setup.py`: one download shared by two runners, a failed one stopping neither and leaving no partial file, and a stale archive removed.

   Each new test failed against a copy of the code with its fix taken out.

A fresh review of this change found nothing critical or major. Its five minor findings are fixed:
- nothing tested that a cycle and a stop hold their lock;
- a cleanly retired slot was never tidied;
- a stop could wait behind a sweep before removing its container;
- an archive left at an older version was never removed, and the failed download's clean-up was untested;
- four comments still described the sweep running beside a live cycle.

**Not done:** of the code review's smaller notes, nothing. Of the docs review's, the commit messages' two slips ("five copies" for two tests, and "16" of 17 findings): rewording them would rewrite history under another session's commits.

**Rationale:** The follow-ups said their cleanups couldn't leak. These close the cases where they still could, and make the docs say what the code does.

**Upgrading:** as for the follow-ups below: a project with a CI tier runs its setup again after the migration, and the shared host's repository copies `host/` and runs the strict and planning tiers' setup again. Nothing else.

---

## 2026-11-16: The factory-broker bundle, a checks-only production broker (pilot)

**Origin:** the third project's factory install, whose broker (a checks-only one, for a host that deploys the release branch by itself) any next project would write again. CD (2026-11-16): an opt-in bundle whose fixes reach projects through migration; the bundle owns the generic broker and the project its host module; root runs no project code; the whole bundle piloted before it debuts; the request client in the factory bundle. Plan: `docs/current_work/ideas/factory-broker-bundle_plan.md`.

**What happened:** The third project's broker (about 3,100 lines, a 1,200-line setup and 587 tests) was mapped line by line into generic code, host code and project data. A scratch host module for it then proved that declared data can express every check its broker made as root, except the host's config check and its operation list, which moved into the sandboxed step and the block. The generic broker and setup were built from it, the generic tests carried over onto a fake host, and the bundle was reviewed twice (security, and correctness against D4) and fixed. It ships as a pilot: nothing has run under real systemd, and the third project's adoption on its production machine is the pilot.

**Changes made:**

1. **`bundles/factory/tree/gates.py`:** the operations digest covers a broker's own host module (`BROKER_MODULES`, `factory_op_host.py`) by exact name when present, the same in the repository and installed; a stray file can't enter it. A broker with a host module also has its `config.json` hashed (approvers, the App's id, the release branch and its start), so a change to it refuses gates until setup re-runs; a broker without one (the incubator's) hashes exactly what it did. The catalog's optional `rollbacks` (true unless false) is the broker's word that it runs rollback steps, and with false the plan guard refuses a gate's rollback (D4 rule 11: CD is never told a rollback will run that won't). `tests/test_broker_package.py` (new) covers both.
2. **`bundles/factory/tree/host/factory-op-request` (new):** the per-user request client (`/run/<calling user>/op.sock`), in the factory bundle so every tier's setup on a host installs the same bytes.
3. **`skeleton/manifest.json`, `skills/sdlc-initialize/SKILL.md`, `skills/sdlc-migrate/SKILL.md`:** a bundle may require others (`requires.bundles`), checked at install and on every migration, and may be marked `pilot`: initialize doesn't offer it, and it has no `bundle_debut` entry until its pilot passes.
4. **`process/factory-broker.md` (new), `bundles/README.md`, the `factory-broker` bundle in `skeleton/manifest.json` (`pilot`, requiring `factory`):** what the bundle installs and who owns each file, how it works (root runs no project code; the digest covers the host module; the instance from the install path; setup's trust root), the host module's contract, the `broker` block and the catalog keys the broker requires, its `enable` runbook (`factory-broker-enablement`), adopting it by hand over a broker of a project's own, and `## After migrating`.
5. **`process/factory.md` D4 rule 16:** the factory bundle still installs no production tier; the `factory-broker` bundle supplies a checks-only one for a project whose host deploys the release branch by itself.
6. **`bundles/factory-broker/tree/production/factory_op.py` (new):** the generic broker, generalized from the third project's (reviewed over four rounds there). Root's commands never import the host module; only a sandboxed step loads it, by explicit path, after its not-root check, and checks its interface. Every root check of the host is generic code over typed step outputs or the `broker` block's data. The instance comes from the install path. It refuses a rollback for every request kind, a release-kind request while `release_gates` is false, and a catalog that breaks its rules (`broker_problems`, pure, also run by the project's CI). It reads a ledger written before it, so a project adopting it keeps its release head and recorded state. Its generic operations: `release-wait`, `health`, `http-check`, `capture-state`, `drift-scan`, `host-check`.
7. **`bundles/factory-broker/tree/host/setup-production.sh` (new):** generic setup. The repository comes from a root-owned tier record written on the first run, never from the checkout; `production.conf` is parsed as text, never sourced; other tiers on the host are found, hidden from this one's steps and units, and checked unchanged after; the client is replaced only when absent or identical, or on CD's `REPLACE_CLIENT=1` after its diff; the runner's pinned version is read from the factory bundle's `setup.sh`.
8. **`bundles/factory-broker/tree/production/tests/` (new):** the broker's tests on an in-memory host reached only through the egress path (the fitness tests first: root never imports the host module, the interface check, the rollback and evidence refusals, the instance rule, the digest), setup's tests (two tiers side by side, the trust root, the client rule, every name and sandbox property tied to the broker's), and `test_broker_catalog.py`, which checks the project's own `ops.json`, `config.json` and host module against the broker's rules in its CI.
9. **`bundles/factory-broker/seed/` (new):** the host module as a stub that fails every step closed, `ops.example.json` (the catalog to start from, accepted by the broker's rules with release gates off), `config.json`, `host/production.conf`.
10. **Reviewed twice before the pilot** (security, and correctness against D4 and the doc), with no critical finding; every finding fixed with a test that fails without the fix. The sandbox became an allowlist (`/run` empty but for the egress socket and the step's directory, its own IPC namespace, no `/dev/shm`; systemd 248 or newer). No command starts a step, and `resolve` closes no run, while one of the tier's step units is still running (a broker killed mid-step leaves its step running). Setup takes the broker's lock, and a gate stops if the installed package changes under it. `host_locks` only in root's own directories. The egress proxy can't reach the production machine. A torn last ledger line refuses gates until `resolve --torn-line` moves it aside with a signed note. The approval check reads the environment's name from `config.json`, which setup ties to `factory.json`. The daily drift check accepts a release gate's pinned merge by its exact subject. A heartbeat `health` step fails rather than overrun its deadline, and the catalog's rules size its timeout.
11. **`tests/test_factory_broker_bundle.py` (new):** the shipped seeds choose nothing for a project and pass the broker's rules, the stub host module fails every step closed, there's no seeded `ops.json`, and the bundle is a pilot with no `bundle_debut` entry. The bundle's own tests run in a project, where they can't tell a shipped preset from a project's choice.
12. **An outside review (Codex, on the bundle's code and docs alone):** two of its findings fixed. An earlier gate counts only when it ran as the kind the plan gives it now (a gate since made a release gate, or no longer one, runs again: its result lacks, or had, the release's checks). `resolve --torn-line` replaces the ledger in one rename, so a crash never leaves it cut without its note. Its third, that setup's first stage runs the checkout's own script as root, is the documented limit both setups share; the enable runbook now says, as the factory's does, to run setup from a fresh clone no agent session can write.

**Upgrading:**
- `gates.py` changed, which is in the operations digest: a project with a production tier re-runs its setup after the migration, or every gate is refused (as with this release's other `gates.py` change: one re-run covers both). A broker with no host module, such as the incubator's, hashes the same files as before.
- The factory bundle now ships the per-user request client (`host/factory-op-request`). The incubator's production setup installs it too, from a PR there that CD merged (2026-11-17); its host takes the shared client at the same setup re-run the `gates.py` change calls for.
- Nothing installs the `factory-broker` bundle: it is a pilot (`process/factory-broker.md` § Adopting it by hand).

---

## 2026-11-16: The headless stop rule names its two standing exceptions

**Origin:** the dry run of the external review gate's runbook (the runbooks entry below). CD (2026-11-16): fix the copied rule.

**What happened:** The stop rule every skill copies said a headless run sends nothing outside the working tree "unless the caller's prompt names it". Its source doc's § Outward Actions allows two more: a write to the project's knowledge backend (local work), and the External Review Gate's send to a hosted provider the project has durably authorized. A skill reading its own copy would skip an authorized review, or refuse its own knowledge writes, while the full rule allowed both.

**Changes made:**

1. **`process/headless-mode.md` § Mirrored Stop Rule:** the block names both exceptions, with the gate's pointing at `external-review-gate.md` § Data egress for what durable authorization is. § Outward Actions points there too.
2. **The 33 skills under `skills/` that carry the block:** re-copied from the source. Every copy had matched the old source exactly.

**Upgrading:** nothing to do. The factory bundle's skills (`sdlc-triage`, `sdlc-implement`, `sdlc-revise`) carry the block too, so the incubator takes the new copies with the next `--to-incubator`.

**Rationale:** A copy that's shorter than its source has to say the same thing, or a skill obeys the copy and contradicts the rule it was copied from.

---

## 2026-11-16: The spec-relevance walkthrough and the plugin check, each in one place

**Origin:** the survey behind the runbooks entry below found two procedures written twice, with the copies drifting. CD (2026-11-16) had them fixed here rather than handed off.

**What happened:** `sdlc-migrate` said to run "the same walkthrough as `sdlc-initialize` Phase 6d", and `sdlc-initialize` promised CD could re-tag stores later, but `sdlc-initialize` deletes itself after the install, so in a project neither pointer led anywhere. The plugin readiness check was written in both skills, and the copies disagreed: migrate grepped for language servers' names, which miss some installed plugins (`typescript-lsp`, `csharp-lsp`), and initialize gave no command for LSP at all.

**Changes made:**

1. **`knowledge/README.md` § spec_relevant Field:** "Tagging a project's stores", the one walkthrough. `sdlc-initialize` Phase 6d and `sdlc-migrate`'s first migration with the field point at it.
2. **`plugins/README.md` § Readiness check (new):** the one check, whose LSP grep matches an installed plugin's `<language>-lsp` name as well as a server configured by hand. `sdlc-initialize` Phase 9 and `sdlc-migrate` § 4.4b run it.
3. **`skills/sdlc-migrate/SKILL.md` § 2.1:** copies `plugins/*.md`, which no migration had refreshed, so a project kept its install's plugin guides. It copies each one that differs from the release's, not only those the release changed, so a project catches up on its first migration with the rule.

**Upgrading:** a migration runs the project's installed `sdlc-migrate`, a release behind, so the plugin guides and § Readiness check arrive with the migration after this one; this one still runs its own copy of the check.

**Rationale:** A procedure written twice drifts, and a pointer into a skill a project no longer has points nowhere.

---

## 2026-11-16: Runbooks: one skill drives every one-time procedure

**Origin:** CD, on a draft `sdlc-enable-factory` skill: "i don't want skills for one time things, only for repeatable things. once you install the factory, you wont need to run the skill again." An Anthropic-docs and Day-0/1/2-operations search, and a Codex cross-check (gpt-5.6-luna, framework excerpts only), both chose a generic hook with the procedure in the bundle's own docs; Codex added a small generic runbook driver, which CD chose (2026-11-16): "i like the idea of a runbook skill; we can see what else in the initialize/migration might benefit from it, as well as using it for other bundles."

**What happened:** Enabling the factory is a long, mostly one-time procedure (about 83 hours on the third project, across many sessions), and a skill of its own would load its description on every turn of every factory project for good, after one use (Claude Code's skills docs). The procedure was already a runbook (`process/factory-runbook.md`); what it lacked was a way to resume across sessions and to keep each step's check on record. One generic skill now does that for any runbook, the github-provenance bundle's Enablement included.

**Changes made:**

1. **`process/runbooks.md` (new):** the convention. The rule, stated once: skills are for repeatable work; a one-time or rare procedure is a runbook. A runbook is a process doc or section opening with a marker line (`**Runbook:** `<id>` · **When:** enable | on-demand · **Record:** ...`); its numbered steps (a section, or a section's item: `3.3 item 6`) are its IDs and never renumber; it says the order when that isn't its numbering; each step says who does it (**[CD]**) and has a **Check:**; a definition-of-done item a decision can make inapplicable says so; a decision the runbook itself records isn't asked again. Its record (in the project, or `docs/runbooks/<id>.md` when it has no natural home; never the configuration it fills, which can't say where the run stands) keeps Status, Next, Decisions (sessions' ground rules included), State (each step `passed`, `done`, `skipped` with the decision, or `failed`) and Deferred. A bundle's `## After migrating` section is not a runbook: `sdlc-migrate` follows it.
2. **`skills/sdlc-run-runbook/SKILL.md` (new, core):** lists the runbooks and where each stands; runs one: loads its record (adding missing parts without rewriting what's there, and carrying in what an older record kept elsewhere), resumes at the first step with no passed check, confirms relayed decisions, asks up-front questions four at a time, takes each step (dispatching, or handing CD a **[CD]** step), writes each check to the record, and commits a handoff at each phase's end. Headless, it takes read-only steps only. `process/headless-mode.md` § Integration and `process/commands.md` list it.
3. **`process/factory-runbook.md`, `bundles/factory/seed/README.md`, `process/factory.md`:** the runbook's marker (`factory-enablement`) and its order (§ 2's inventory before § 1's form); § 3.3 item 6, the rulesets, marked **[CD]**; § 3.8's production-tier items conditional on § 1 C3; the seed's record gains Status and Next; `factory.md` says to read the runbook's opening and § 0 first.
4. **`process/github-checkpoints.md` § Enablement:** a runbook (`github-provenance-enablement`), recording in `docs/runbooks/github-provenance-enablement.md`, with its questions asked first (board, labels, and the config fields no step filled: stakeholders, terminology, sensitive data, human labels), a definition of done, a **Check:** on every step (the org's check moved after step 2 confirms the org), and **[CD]** on CD's two (the token's account, `enabled: true`).
5. **`process/factory.md` § After migrating (new):** what a release can make due (re-run production setup when the digest's files change, smoke after new action pins, tier setup within 30 days of a runner version bump, the CI tier after its files change, seed changes to copy by hand, the runner audit after label changes), which migrate reports and CD does. The rest of the upkeep stays in the runbook's § 7.
6. **`skills/sdlc-status/SKILL.md`:** lists open runbooks.
7. **`.claude/skills/zsdlc-create-skill/SKILL.md`, `skills/sdlc-develop-skill/SKILL.md`:** step 1 asks first whether the skill is repeatable, and points a one-time procedure to `runbooks.md`.
8. **Tried before release:** a fresh agent ran the skill, dry, on both runbooks with half-filled records (the factory's in its older shape, without Status or Next). It found a config-block record left nowhere to write a check or Next, steps without a check that could never read as passed, ambiguous IDs where a runbook item cites another doc's step number, the factory's survey-before-form order unstated, an unreachable done when the production tier is deferred, and github-provenance's unfilled config fields and checks out of order. Each is fixed above. A second dry run on the fixed docs listed both runbooks and resumed github-provenance correctly on a literal reading; its findings (every recorded decision re-confirmed each session, Next guessed while loading, "first session" undefined, ground rules read as a step, older State lines without an outcome, one check over eight items, questions without recommendations) are fixed too: a decision in the record stands unless reopened, and a reopened one fails the steps built on it; Status and Next are set only at a phase's end; each numbered item of a step records its own outcome.
9. **`skills/sdlc-initialize/SKILL.md`, `skills/sdlc-migrate/SKILL.md`:** generic hooks in place of the factory's name. Initialize offers each accepted bundle's `enable` runbook at the end (Phase 12), which it had promised but no phase did. Migrate offers it with a newly debuted bundle (§ 4.7); after the render, follows each installed bundle's `## After migrating` section, comparing the bundle's files at `source_version` with the release's; and reports what's due and the open runbooks under a new **Bundles** heading, with CD's steps as next steps.
10. **`tests/test_runbooks.py` (new):** every marker well formed and unique, its doc shipped, both bundles' enablement runbooks found, and `## After migrating` headings exact. A bare `**Runbook:**` label, a gate's checklist in `production-gates.md`, isn't a marker.
11. **Removed before release:** the draft `sdlc-enable-factory` bundle skill, and its mentions. It was never committed or tagged, so no contract entry is needed: had it shipped, removing it would have taken one, since `sdlc-migrate` never removes an installed bundle's skill.

12. **A third kind, `setup`** (`process/runbooks.md`, `sdlc-run-runbook`, `sdlc-status`, `sdlc-initialize` Phase 12, `sdlc-migrate` § 4.6 and § 4.7, `tests/test_runbooks.py`): a core feature every project gets but not every project uses. CD (2026-11-16) had these built here rather than handed off. Initialize offers each at the end of the install, and migrate each one the project has no record of: the test is the record, not the release that shipped it, so the one-release lag only delays the offer. Each offer has three answers: now; later, which writes nothing, so it's offered again; or not for this project, which writes the record as `declined`, and nothing offers it again. A test holds `enable` runbooks to a bundle's docs and `setup` ones to the core's.
13. **`process/external-review-gate.md` § Enabling the gate:** a `setup` runbook (`external-review-gate`): find the wrappers already there, CD's destination for payloads (a local model, a hosted provider, or nowhere, and the same for promotion judgments), write or align the wrapper, and a dry run with no project code. § Data egress now says what "durable authorization" is: the destination (provider and model) CD decided at step 2, while the wrapper still sends there, with how to tell a Codex wrapper's provider. Until step 2 has passed, an authorization written down before still counts, and declining the runbook leaves a wrapper running. Nothing said where authorization was kept before, so a headless run couldn't tell.
14. **`process/verify-command.md` § Setting it up:** a `setup` runbook (`verify-command`): the inventory, CD's decision, scaffolding or extending the command, a check that it fails naming a broken gate, its line in `CLAUDE.md`, and the gaps under Deferred. `sdlc-initialize` Phase 9b offers it (now, later, or not for this project) instead of scaffolding inline, so the gaps outlast the install skill, and a project that never had the command is offered it on a migration. § Scaffolding Guidance now says a gate CI runs is chained with CI's command, and its missing configuration is a gap.
15. **`skills/sdlc-run-runbook/SKILL.md`:** a run sets its record's Status to `in progress` when it starts (step 2), moving a prior `done` or `declined` into Decisions, so a run that stops early isn't hidden. A run that finishes in its session needs no handoff (step 6, as `runbooks.md` § The record already said), and a run inside an install or a migration commits with it.
16. **`skills/sdlc-initialize/references/retrofit-mode.md`:** a retrofit install runs Phases 9 and 9b and ends with Phase 12, as a fresh one does. It ran neither, so it never checked plugins, and its install never offered a runbook.
17. **Tried before release:** a fresh agent dry-ran both runbooks on an installed project with a hosted wrapper and an old `CLAUDE.md` authorization: kept as it is, turned off, re-run after a decline, and a headless run's authorization read in three states. It found the gaps items 13 to 16 now close: an unconfirmed carried decision read as authorization, an "endpoint" a Codex wrapper never names, a Status left `declined` during a run, a "not now" at install that meant never, a `CLAUDE.md` note left contradicting the record, and a verify check that couldn't fail.

**Upgrading:**
- **The setup runbooks are offered from the migration after this one:** a migration runs the project's installed `sdlc-migrate`, a release behind. Meanwhile `sdlc-status` lists them as "no record yet", and `sdlc-run-runbook <id>` runs one any time.
- **A project whose external review gate sends to a hosted provider:** the authorization now lives in the gate's runbook record. Until that runbook runs, one written down before (in the project's `CLAUDE.md`, say) still counts; with none, a session confirms before its first hosted run and a headless run skips hosted models, as before.

**Rationale:** A skill earns its context cost by being used again and again; an install is used once. One driver for every runbook is repeatable work, and keeps each procedure in one place, its bundle's own doc.

---

## 2026-11-16: What the third project's factory install found worth building upstream

**Origin:** `docs/current_work/ideas/factory-enablement-upstream_handoff.md`, written with the runbook (2026-11-08) from the third project's install. CD (2026-11-16): "do all except 6", the production drill checklist.

**What happened:** The third project's install built several pieces any next install would build again, or found missing: a broker for a host that deploys a branch, a planning reader generator that doesn't need an ORM, a CI audit for Enablement step 10, gate-plan checks its broker made only after a release's deploy, review rules for its stack, and a copied CODEOWNERS list that drifted.

**Upgrading:**
- **A project with a production tier:** `gates.py` changed, which is in the operations digest: re-run the production tier's setup after the migration, or every gate is refused. To have the plan guard budget gates, declare the broker's own time in `production/ops.json` (`gate_overhead_s`, `step_margin_s`, `release_wait`; D4 rule 3), which is in the digest too.
- **A project with a bundle that gains a file:** the migration runs the project's installed `sdlc-migrate`, whose rule for a skill or process doc a bundle gains is this release's (§ 2.0a): check that the bundle's new files arrived, and copy any it left out from the release.
- **A project on FastAPI or SQLAlchemy:** the seed is the project's, so copy the new packs from the bundle's seed `factory.json` into its own `review.focus` if it has none of its own.
- **Every project:** the seeded `tests/test_codeowners.py` is the project's and doesn't update. Replace its `PROFILE_FILES`, `NODE_FILES` and `PACKAGE_MANAGER_FILES` with `guard.profile_build_files(stack)` (the new seed's `test_the_profiles_build_files`). The guard's lists hold samples the old copies lacked (`eslint.config.mjs`, `.eslintrc*`, `vitest.workspace.*`, `.postcssrc.json`, `.babelrc.json`, F# and VB project files, and `requirements*.txt` for `python-uv-node`), which factory.md's list already named: CODEOWNERS must own them.

**Changes made:**

1. **`bundles/factory/tree/host/setup.sh`, `host/setup-ci.sh`:** shellcheck's warnings at its default level are gone: an empty `local` assignment written `token_copy=''` (SC1007); `setup-ci.sh`, which `setup.sh` sources, says its shell (SC2148) and that `targets` and `ports` come from `setup.sh` (SC2154). Nothing they do changes.
2. **`bundles/factory/tree/gates.py`:** the plan guard's checks of what the third project's broker refused only at a gate run:
   - **A time budget:** `budget_errors` refuses a gate whose worst case is over its run's job (`GATE_JOB_S`, `factory-gate.yml`'s `execute`, 300 minutes): the broker's own time, then every step it may run, to its timeout plus its stop margin, a release gate's own wait and the rollback included. The catalog declares the broker's time (`gate_overhead_s`, `step_margin_s`, `release_wait`), all optional, so every existing catalog still loads; without them the check counts the steps' timeouts alone.
   - **`release_gates` before the block:** `check_plan` checked it only for a release gate with a `gate-ops` block, so one without a block passed the plan guard and was refused only at the gate request.
   - **A gate with no steps** was already refused (`check_block`); a test pins it.
3. **`bundles/factory/tree/tests/test_gate_budget.py`:** new: the budget, the declarations, the gate shapes, and `GATE_JOB_S` tied to the template's `timeout-minutes`.
4. **`bundles/factory/tree/implement_guard.py`, `bundles/factory/seed/tests/test_codeowners.py`:** each profile's build files (what its tools load just because they exist) move from the seeded test into the guard (`PROFILE_BUILD_FILES`, `profile_build_files`), as the governing knowledge list already had. A seed never updates, so the third project's copy drifted at the first release that changed it; the seed's own copy lagged factory.md's list. `tests/test_implement_guard.py` ties the lists to the shipped profiles and to factory.md's globs.
5. **`knowledge/architecture/deployment-patterns.yaml`:** `concurrent_service_deploys`: services deployed concurrently from one merge keep their contracts (schemas, background-job arguments, payloads) add-only for a release, with the consuming side's startup wait and the producing side's two releases.
6. **`process/factory.md`:** D4 rule 3 names the catalog's time declarations and the budget; Enablement step 9 and § Stack Profiles say the guard keeps the profile's list and how an older seed's test takes it.
7. **`process/production-gates.md`:** a gate must fit its run; a release gate needs a broker that takes it with or without a block.
8. **`process/factory-runbook.md`:** § 4.3's catalog step declares the broker's time.
9. **`bundles/factory/seed/factory.json`:** review rule packs for FastAPI and SQLAlchemy beside the Django and ASP.NET Core ones (each line regex is near its 500-character cap, so they are rules of their own): Raw SQL (SQLAlchemy), with `text()`, a driver's own connection and SQL in a string, quoted or on a line of its own; Bulk write (SQLAlchemy); Access check (FastAPI); and Auth code, a paths rule. The configuration-read rule knows pydantic-settings. Every new regex was run on sample lines that must and mustn't match.
10. **`bundles/factory/tree/tests/test_implement_guard.py`:** the project's own line regexes are timed on long lines in a child process the test can stop, so one that backtracks fails CI with its rule's name instead of hanging a publish job (`implement_guard` has no regex timeout). A rule that never finished was caught and named.
11. **`process/factory.md` § Where to look:** the seed's packs, and the timing test.
12. **The factory's enablement runs from the runbook, not a skill of its own:** the entry above this one (runbooks).
13. **`bundles/factory/tree/ci_audit.py`, `tests/test_ci_audit.py` (41 tests):** new: Enablement step 10's procedure, report only. It reads every workflow (PyYAML, reusing `workflow_policy.py`'s runner and local-action readers): triggers and which branch's copy each runs, each job's runners, container, environment, token and checkouts, and every secret it references. A job that runs agent-written code is held to step 10's rules: no secret, `persist-credentials: false`, a read-only token, a hosted runner or the CI tier; `pull_request_target` checking out the PR's head is a finding anywhere. With `--repo` it asks `gh` for secret names at each level, so a referenced secret that exists nowhere is a finding (the third project's first reading missed one), and a level it can't read is "not checked", never empty; `--runs N` shows scheduled workflows' real gaps. Exit 0 clean, 1 findings, 2 usage. Run live, read-only, on the third project: it read every level's secret names and the scheduled runs' gaps. A missing secret in a `factory-*.yml` workflow is info, not a finding: the templates reference optional slots (`FACTORY_SVC_2..4`, a planning database's password, Context7) that read as empty by design, and `bootstrap.py` checks the ones the factory needs. Without that, every factory project's audit failed on them.
14. **`bundles/factory/tree/planning_reader.py`, `tests/test_planning_reader.py` (39 tests):** new: D3 rule 3's read-only login, generated from PostgreSQL's own catalog instead of an ORM's models, so it works for any stack (the incubator's walks Django models; the third project wrote its own for SQLAlchemy, and review found its first version allowed unknown short text and `_id` names by default). Standard library only. `catalog-query` prints the query; `update` classifies every column (CD's overrides with reasons, then credential, payment and personal names, foreign keys capped at their target's class, integer or uuid keys, types that can hold anything, id-like names without a foreign key, and only then safe types and enum-like labels) and writes the listing, `create_role.sql` (column grants, the PUBLIC revokes of large-object writes, `TEMPORARY` and `CONNECT` elsewhere, role limits) and `verify_role.sql` (a superset of `planning-services.sh`'s reader check, which a test ties to the script); `check` fails a project's CI when a migration adds a column the listing lacks. Proven on a throwaway PostgreSQL 17 cluster: the role SQL runs and reruns, verify passes, the reader check finds nothing, allowed columns read and excluded ones are refused (in a `WHERE` too), writes are refused by privilege inside an explicit read-write transaction, temporary tables, large objects and other databases are refused while the app role keeps them, and `check` fails on a migration's new column, which stays unreadable.
15. **`process/factory.md` (D3 rule 3, Enablement step 10), `process/factory-runbook.md` (§ 2 item 4, § 4.2):** name the reader generator and the CI audit.
16. **`skills/sdlc-migrate/SKILL.md` § 2.0a:** a skill or process doc an installed bundle gained since `source_version` is new, not declined, and is installed; "the project chose its subset" covers only a file the bundle listed then. Without it, a migration could read a bundle's new file (this release's `process/runbooks.md` is core, but a bundle's next process doc won't be) as one the project chose not to take.

17. **`docs/current_work/ideas/factory-enablement-upstream_handoff.md` (removed), `factory-broker-bundle_plan.md` (new):** the list's items are built, dropped (the provenance alarm, CD 2026-11-13) or declined (the drill checklist), so the list is gone. The broker (item 1) is not built. CD chose an opt-in bundle whose fixes flow downstream through migration, then answered the design's four questions: the bundle tree's contract (the bundle owns the generic broker, the project its host module), root running no project code, the whole bundle piloted on the third project before it debuts, and the request client moved into the factory bundle. A read-only map of the third project's broker found it a redesign more than an extraction (about 2,100 generic broker lines, a 1,100-line setup script, 350 to 390 of 587 tests to port), and found that its live broker accepts an ops gate's rollback and never runs it. The new plan holds the map's findings, the layout, CD's answers and the build's phases; it's committed with the broker's build.

**Rationale:** Each was built once by hand in the third project, or found missing there. A refusal that comes only at a release gate's run comes after the deploy, so the plan guard has to make it first; and a list a seed copies drifts silently, where one the bundle code holds migrates.

---

## 2026-11-16: The factory imported from the incubator (cccad04..6094011): z-sdlc's follow-ups, handed back

**Origin:** The entry below, handed to the incubator with `--to-incubator` and merged there (CD, 2026-11-16).

**What happened:** The incubator took z-sdlc's 10 changed bundle files, and its copies of `factory.md`, the runbook and `sdlc-revise`, as they were. Its factory tests passed (681, 46 skipped), and so did its render check and workflow policy. The report against the merge shows the bundle code in sync and nothing needing a person.

**Changes made:**
1. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` is `6094011`. Nothing was copied.
2. **`docs/current_work/ideas/factory-ci-tier-follow-ups_handoff.md`:** the hand-off is done, and was removed afterwards.

**Rationale:** Until the merge was recorded, the next z-sdlc change to one of these files would have read as a conflict, as if both sides had changed it.

---

## 2026-11-16: The CI tier's and the runner audit's follow-ups from v2.1.0's review

**Origin:** `docs/current_work/ideas/factory-ci-tier-follow-ups_handoff.md`. The pilot project's three release reviews of v2.1.0 (2026-10-15), and the incubator's review of that import, passed 17 findings as minor, to follow the tag. They stayed pending for a month. CD (2026-11-16): "lets address them all now". Item 15, reading the organization's audit log, had already moved to its own handoff (`runner-audit-reads-audit-log_handoff.md`), and stays there.

**Upgrading:**
- **A project with a CI tier:** run its setup again after the migration that brings this (`sudo TIER=ci bash .github/factory/host/setup.sh`). It writes the slot count into the launcher's settings and the slots' new unit.
- **The shared host's own repository:** copy the bundle's `host/` at the release's tag, then run the strict and planning tiers' setup again. Nothing changes on the host until then.
- **The runner audit:** regenerate its workflow (`runner_audit.py workflow expected.json`, Enablement step 12) to get the rename and malformed-answer handling. The expected state doesn't change.
- **`policy.hosted_labels`:** `x86` is now refused there as one of GitHub's default labels (item 8). A project whose `factory.json` names it fails its workflow policy check, and every PR's CI with it, until `x86` is removed.

**What happened, and the changes made** (by the handoff's numbers):
1. **A registration could leak when SIGTERM landed inside `generate-jitconfig`.** GitHub had registered the runner, but the cycle never heard its ID. `host/ci_launcher.py` now writes the runner's name to `slot-N.pending-<suffix>` before it asks. A later cycle and the slot's stop look that name up (`GET orgs/<org>/actions/runners?name=`, matched exactly) and turn a registration they find into a leftover record, which is then removed. A marker with no registration behind it is dropped once it's `PENDING_SETTLE` (300 s) old, since the request may still have been in flight. `retire` counts a marker's registration as one of the slot's but leaves the marker, since its cycle may still be running. A slot beyond the count (item 2) never runs another cycle, so slot 1's cycles remove what such a slot left: a registration made after its stop looked, or one GitHub wouldn't remove then (`retired_slots`). Only slot 1 does this, so two cycles never do it at once. It asks GitHub first, as `retire` does, and leaves a registration GitHub calls busy as it is, record and all, since the retired slot's last cycle may still be running its job. The handoff's start, a sweep by the slot's name prefix, could remove the slot's own live runner. An exact name can't.
2. **Lowering `CI_RUNNERS` killed a job on an excess slot.** `host/setup-ci.sh` now writes `slots` into `launcher.json` and disables an excess slot without stopping it. It stops the slot only when `retire` answers idle. A busy one finishes its job, and its next cycle exits 12 (`RETIRED`), which the slot unit's `SuccessExitStatus=`/`RestartPreventExitStatus=` keep from restarting. A disable alone wouldn't have held it, since `Restart=always` starts the next cycle as soon as the job ends.
3. **The image build directory could leak, and old images went first.** `setup.sh`'s one exit trap now also removes `CI_BUILD`. A trap of `setup-ci.sh`'s own would have replaced it, since that file is sourced. Directories an earlier run left are removed before a new one is made. Earlier job images are pruned only after the check passes on the new one. That happens on every run whose check passes, the image kept or not, since a run whose check failed pruned nothing.
4. **and 6. The pre-release migration code is gone:** the `/run/factory-runner/<unit>` reads in `record_files()`, the `legacy_state_dir` setting, and `setup-ci.sh`'s tmpfiles removal and carry-over loop. Item 4, the loose old-state directory read silently, goes with them. The handoff's condition held: the only host with a pre-release CI tier, the pilot project's runner host, ran v2.1.0's setup on the evening of 2026-10-15, as the pilot project's runbook records.
5. **A 404 from the wrong organization read as "gone".** `retire` and the leftover removal now take a 404 on a runner as gone only once the organization's runner list has answered 200 in the same call (`org_answers`, at most once per call). The check is never made in `runner_state`, which every normal cycle ends on with a 404.
7. **A strict- or planning-tier runner could be left stopped by a failed download.** `setup.sh`'s new `runner_install` downloads and checks the archive first. It looks at `Runner.Worker` again after the download, then stops the runner and unpacks. A failed download dies with the runner as it was.
8. **The default runner labels were in five places, not four.** `workflow_policy.py` had a copy too, without `x86`. It now has `x86`, so `x86` can no longer be named in `policy.hosted_labels`. The handoff's start was one file the scripts all read. None can: the audit is written whole into a workflow, the launcher is installed alone, and the bootstrap stages only named files from the tier owner's repository. So each script keeps its copy, and a new `bundles/factory/tree/tests/test_runner_labels.py` holds `ci_launcher.py`, `runner_audit.py`, `workflow_policy.py` and `setup.sh` to one set. `tests/test_factory_runner_labels.py` (z-sdlc's own) holds the docs to it.
9. **`process/factory.md`**, Enablement step 8: a Runner labels paragraph names GitHub's default labels and says what the factory does with them.
10. **The planning database's address in two places.** Since the shared tiers moved to the host's own repository (2026-11-06), the firewall's address (`host.conf`) and each project's (`planning.json`) are in different repositories, and setup never sees `planning.json`. The handoff's start, a check in setup, would never run. So D3 rule 2 says the two must agree and nothing compares them, and `planning-services.sh`'s can't-reach error, on a private or tailnet address, names both settings.
11. **`setup.sh`'s header** says a planning database port is on this host's own addresses or on `PLANNING_DB_HOST`'s.
12. **An `nftables` upgrade can change the firewall's fingerprint.** The handoff's start offered a narrower fingerprint or a note. A narrower one would trip every CI tier on upgrade, since the minute timer runs the installed launcher until setup replaces it. So: Enablement step 10's checks say to check the table and run setup again after an `nftables` upgrade, and the trip's message names that cause.
13. **`PLANNING_DB_HOST`'s other ports were never probed.** The planning tier's isolation test now probes every `PROBE_PORTS` port but the database's on `PLANNING_DB_HOST`, when that address is in the firewall's blocked set. `db_host_other_ports` reads the set from the firewall file setup has just written, so there's one list. An address outside it is reached as the internet is, so it's not probed, and setup says so.
14. **A malformed answer could raise `TypeError` in the audit's `check`,** and exit 1 (drift). `runner_audit.py`'s `current()` checks each field's type where it's read (the group's settings, `selected_workflows`, repositories, runner labels) and raises `Unreadable`, exit 2, with the reason on stdout, which the alarm's issue carries. `main()` takes `TypeError`, `KeyError` and `AttributeError` as exit 2 too, as a backstop.
16. **A renamed group read as one gone and one new.** `drift()` matches them by ID and reports one line, `renamed <new name>`. It compares the group's settings, lists and runners with the expected entry, and its runners' factory labels keep their home.
17. **The real-Docker smoke test pulled from Docker Hub.** `test_a_real_daemon_takes_the_job_flags` now imports an image made of nothing but a hand-built static program that exits 0 (x86-64 or arm64, by the daemon's architecture). So it pulls nothing, and a flag the daemon refuses still fails it. Tried on a local daemon, on both architectures, with `compress=false` taken out (exit 125).

An independent review of the change found nothing critical or major. Its three minor findings are fixed: old images left after a failed check, a retired slot's late registration, and a SIGTERM test that depended on timing (the fake's answer now waits for an event). A last look found that the fix for the second, slot 1's sweep, could send a DELETE at a retired slot's busy runner, so the sweep now asks first. The reviewer's second look at the sweep and the pruning found three narrow races, all fixed:
- a removal GitHub refused under the sweep moved a live cycle's record to a leftover, which could let `retire` answer idle; such a record now stays where it is;
- the sweep used the slot count from its cycle's start, up to a backoff's ten minutes old, so it now reads the settings' file again;
- two processes writing one record shared a temporary name, so each now writes through one of its own (`.<record>.<pid>.new`), hidden from the records' globs.

The `missing_ok` on a cycle's own marker got its test too. `planning-services.sh`'s new message (item 10) is untested here: reaching it needs pgbouncer in the job container, which `factory-smoke` runs.

Tests: `tests/test_ci_launcher.py` (pending markers through a SIGTERM inside the call, the in-flight case included, and one dropped once old; a wrong organization's 404; a slot beyond the count, and slot 1 removing what it left), `tests/test_host_setup.py` (`runner_install`'s order, `db_host_other_ports`, the units and the trap) and `tests/test_runner_audit.py` (malformed answers, a rename). The handoff is removed (CD, 2026-11-16): every item is done but 15, which has its own handoff, now pointing here.

**Rationale:** Each of these passed review as minor, so none was ever a breach. Most were a cleanup that could leak, or an error that misnamed its cause. Three of the handoff's starts no longer fit the code: the host's own repository has no `planning.json`, a prefix sweep can catch a live runner, and no file reaches every script that needs the labels. Where a start didn't fit, the fix went where the problem actually shows. Release type: patch.

---

## 2026-11-14: The installed framework catches up with itself and with current models [contract-change]

**Origin:** A prompt audit of everything `skeleton/manifest.json` installs, plus `CLAUDE-SDLC.md`, the installer and both bootstraps, against Claude Opus 5.5, Sonnet 5.5 for the execution skills and `model: sonnet` agents, and Fable 5.2 too for the planning skills. [contract-change] for the knowledge-store glob in item 1: the adapter's mapping table already transforms the new form (`pattern-mapping-rules.md`, the `([sdlc-root]/knowledge/**/*.yaml)` parenthetical and the table-cell rule), so the plugin needs no paired edit.

**What happened:** Most of what the audit found was stale cross-references and rules that had come to contradict newer ones, not old-model prompting. A fresh project's catalog had no `Next ID` line, which `sdlc-plan` stops on. `sdlc-archive` never looked in `sdlc-lite/completed/`. The compliance auditor's exemptions named statuses that don't exist. Four places still said "agent-first, always" or "no size exceptions" against the Manager Rule's Delegation Economics Exception. The commit template pinned `Claude Opus 4.6 (1M context)`, the planning advice named Fable 5 and Opus 4.8, and the OpenCode example named `claude-sonnet-4-5`, which retires on 2026-11-30. Knowledge recommended "think step by step", keep-tail compaction, and treating low effort on a top model as waste.

**Changes made:**
1. **Knowledge-store glob:** `CLAUDE-SDLC.md` (commit-completeness table), `sdlc-execute` and `sdlc-lite-execute` scan `[sdlc-root]/knowledge/**/*.yaml`; `knowledge/*.md` matched only the READMEs, so every store change was missed. The framework-dev `defect-catalog.md` idiom list follows.
2. **`CLAUDE-SDLC.md`:** the ID threshold is "more than one human–AI coordination cycle", not 30 minutes (§ Estimation forbids cardinal time). The "Agent-first, always" paragraph and the "default to asking" bullet under the STOP list go: § Manager Rule and the tier question already cover them. The changelog rule is said once, with its reason. "Assumptions are forbidden" becomes "Verify before you rely on it", scoped to external behavior. The Unbuilt-Capability Rule is one paragraph under the same heading. The planning-model example and the two settings sentences current Claude Code contradicts (`model` is a settings key; `/model` saves the default) are removed. The `\\n` frontmatter rule keeps its reason and loses its history.
3. **Commit templates** in `sdlc-execute`, `sdlc-lite-execute` and `sdlc-tests-run`: `{Co-Authored-By trailer, if your harness specifies one}` in place of a pinned model. **`sdlc-port-opencode`:** `anthropic/claude-sonnet-5-5`.
4. **Lifecycle skills:** `sdlc-walkthru` ends on the Approval Brief instead of `AskUserQuestion`. `sdlc-plan` and `sdlc-lite-plan` no longer assume lite plans execute in the same session, and `sdlc-plan` loses "the plan is already approved" and its dangling labels (Iron Law 2, §3c, a Pre-Dispatch block). `sdlc-execute` and `sdlc-lite-execute` glob `*_idea-brief.md`, point to `agent-selection.yaml` for agent tables, say where status goes instead of forbidding narration, and keep each rule without its incident history; `db-architect` becomes `data-architect`. `sdlc-archive` covers `sdlc-lite/completed/`. `sdlc-handoff` no longer says `sdlc-status` surfaces handoffs. `sdlc-explain` keeps its credit and drops its rename history. The github-provenance `sdlc-lite-execute` fragment says lite runs the full review loop.
5. **Specialist and authoring skills:** `sdlc-develop-skill`'s activation rule says write a trigger, not a summary, with no capitals, and trigger phrases cover distinct intents rather than synonyms; `sdlc-migrate` and `context-engineering-patterns.yaml` follow. `sdlc-debug-incident` points to C9 and states its return shape instead of a word cap. `sdlc-manage-github` labels go through the REST call Recipe 1 uses. `sdlc-ingest` drops `/feature-compare`. `sdlc-research` writes the curated doc itself. `sdlc-design-consult` drops the removed design-for-ai skill. `sdlc-tests-run` routes test writing to `sdlc-tests-create`. `local-model-serving.md` dates its external-tool facts.
6. **Installer, migration, audit, agents:** `sdlc-initialize` seeds `Next ID: **D1**` (so does `skeleton/manifest.json`'s `deliverable_catalog_template`), seeds and assesses every discipline file (dx and observability were missing), counts the audit's dimensions correctly, and states the Manager Rule with its exception. `lite-graduation.md` names `CLAUDE-SDLC.md`. `sdlc-migrate` cites §2.0 and `.claude/agents/`, says "say when the skill applies" for trigger framing, names `sdlc-develop-skill`'s counterpart, and drops its red-flag count and migration-relative phrasing; its `red-flags.md` uses an explicit ref instead of `HEAD:` and cites `[sdlc-root]/process/source-repo-safety.md`; `recovery-procedures.md` uses `[target_tag]`. `sdlc-compliance-auditor` uses real statuses. `compliance-methodology.md` lists dx, observability, `dx/` and `search/` and uses the auditor's four-level scale; it and `sdlc-audit` call it the auditor's source of truth instead of "migrated from" the agent. `sdlc-reviewer` checks MEMORY.md at 200 lines or 25KB and loses the parser history, as do `sdlc-develop-agent` and `agent-template.md`. `AGENT_SUGGESTIONS.md`'s prompt-engineer puts native thinking, effort and structured outputs first, and its defaults line matches the entries.
7. **Process docs, templates, bootstraps:** `process/README.md`, `ad_hoc_reconciliation.md` and `parallel-dispatch-monitoring.md` agree with `manager-rule.md` (no revert by the orchestrator). `commands.md` sizes lite by complexity, not file count. `finding-classification.md` heads six classifications and drops the team-skill metadata. `compliance_audit.md` checks the templates and CLAUDE.md sections that exist. `external-review-gate.md`'s path resolves. `disciplines/README.md` names `sdlc-design-consult` and skills that exist. `playbooks/README.md` quotes nothing no skill says. `production-gates.md`'s example keeps the 7-phase limit. `collaboration_model.md` and `ad_hoc_reconciliation.md` ask their example questions through `AskUserQuestion`. `review-fix-loop.md` keeps the rule and drops the fixed false-positive statistic and migration-relative phrasing; `security-review-taxonomy.yaml` dates and scopes the same statistic. `skill-agent-review.md` gives the `<example>` limit its reason. `agent-template.md`'s opus line no longer says "most capable". `BOOTSTRAP-LITE.md` asks for 1-2 examples without commentary and the boundary sentence, drops `/sdlc-review-fix`, updates its knowledge count, and names the steps that wait for user input (2, 3 and 9) in place of "do not narrate".
8. **Knowledge:** `prompt-engineering-patterns.yaml` notes that current Claude models take effort settings instead of a request for visible reasoning, and server-side compaction, context editing or a whole-history summary instead of keep-tail; "JSON only" and sentence caps become structured outputs and length by reader need. `model-tier-strategy.yaml` drops the pinned planning model, "low effort wastes a top model", and `high (→ xhigh/max)`; low-effort mechanical edits run a real check before reporting done. `skill-quality-rubrics.yaml` SQR-03 exempts Orchestration skills from the routing ban. `token-economics.yaml` sizes knowledge files by topic, not "< 200 lines". The `knowledge/`, `architecture/`, `business-analysis/`, `coding/` and `design/` READMEs list the files that exist.
9. **Factory bundle:** `factory-runbook.md` drops the step count, `process/factory.md` says implement sets `factory:review-capped` too, and `sdlc-revise` says its narrowed roster holds against the mirrored mechanics.

**Rationale:** A rule an older line contradicts gets followed half the time, and a pointer to a status, path or skill that doesn't exist sends the next session looking for it. Current models follow instructions literally, so stale model names, word caps and incident stories read as standing orders.

---

## 2026-11-13: The import tooling names no project; research dispatches suggest; skills here stop routing to skills that don't load here

**Origin:** CD's decisions on the open items of the prompt audit in the entry below.

**What happened:** `zsdlc-import-factory`'s skill, script and `import.json` named the incubator, against § z-sdlc is public in `CLAUDE.md`. `zsdlc-research` required the dispatch to prescribe search queries and entry points, and also said search method is the agent's. Anti-triggers in the framework-development skills sent work to installed-project skills (`sdlc-idea`, `sdlc-plan`, `sdlc-lite-plan`, `sdlc-playbook-generate`, `sdlc-develop-agent`) that never load in z-sdlc source. `zsdlc-audit-adapter-installation` hard-coded a home path for z-sdlc's clone, and one of its sentences was garbled.

**Changes made:**
1. **`.claude/skills/zsdlc-import-factory/scripts/import_factory.py`:** the incubator's clone is the argument, or else the path in the untracked `.claude/incubator-clone.txt`; with neither, it exits 2. Every name in `.claude/private-names.txt` is checked like a `specific` pattern and kept out of the rules `--apply` writes back. A missing or empty names file is a [fix first] item, so `--apply` refuses. The report and the changelog hint say "the incubator".
2. **`.claude/skills/zsdlc-import-factory/import.json`:** no `incubator` key and no name among `specific`; `_doc` says where both come from now.
3. **`.claude/skills/zsdlc-import-factory/SKILL.md`:** "the incubator" throughout, so the trigger that named it is now "import from the incubator". The commands take no path, and the argument, preconditions, exit codes and Integration name the two untracked files.
4. **`tests/test_import_factory.py`:** a name from the names file is flagged and never written to `import.json`; a missing names file blocks `--apply`; the clone defaults to the local file; no clone and no file is exit 2.
5. **`CLAUDE.md`** § z-sdlc is public: the import checks for the names in check 6's file too.
6. **`.claude/skills/zsdlc-research/SKILL.md`:** a dispatch carries suggested queries and entry points the agent may change, in place of required ones, which matches its rule that search method is the agent's.
7. **`.claude/skills/zsdlc-research/`, `zsdlc-ingest/`, `zsdlc-audit/` and `zsdlc-create-skill/` `SKILL.md`:** anti-triggers, agent-creation lines and `zsdlc-audit`'s playbook-proposal line keep their boundary and no longer name a skill that doesn't load here.
8. **`.claude/skills/zsdlc-audit-adapter-installation/SKILL.md`**, **`references/exempt-file-list.md`** and **`references/classification-framework.md`:** source paths are relative to the z-sdlc root the skill runs from. Step 2a's count reads "recent runs against the target".

**Rationale:** Tooling in a public repo that carries a private name publishes it with every commit that touches it; it now reads the name where check 6 does. A pointer to a skill that can't load sends a session nowhere.

---

## 2026-11-13: The framework subagents are told they're in the source repo; the framework-development skills catch up with the consolidations

**Origin:** A prompt audit of the Claude Code configuration that loads in this repo.

**What happened:** `.claude/agents` has been a symlink to `agents/` since 2026-04-22, so `sdlc-compliance-auditor` and `sdlc-reviewer` load here with their installed-project brief (`.claude/skills/sdlc-*`, `docs/_index.md`, `[sdlc-root]` as `ops/sdlc`), while `CLAUDE.md`'s location table said neither runs in z-sdlc source. `zsdlc-audit` and `zsdlc-create-skill` dispatched them without saying where they were. The framework-development skills also still named `setup.sh` (removed), `enrich-agent`, `sdlc-reconcile`, `design-consult` and `sdlc-review` (consolidated), `sdlc-create-skill` (folded into `sdlc-develop-skill`), the installed-project `sdlc-ingest` where `zsdlc-ingest` is meant, and an `audit` skill that doesn't exist.

**Changes made:**
1. **`CLAUDE.md`** § Skill/Agent Location Convention: `agents/` gets its own row. Its subagents load here too, through the symlink, and a z-sdlc skill that dispatches one tells it it's in the source repo.
2. **`.claude/skills/zsdlc-audit/SKILL.md`:** the dispatch prompt names this skill's methodology and its 10 dimensions, and says `[sdlc-root]` is the repo root. Dimension 9 is installer correctness (`sdlc-initialize`, `sdlc-migrate`). The bulk-import anti-trigger names `zsdlc-ingest`, and the reference list says 10 dimensions. The improvement mode's "looks fine" red flag allows a clean result.
3. **`.claude/skills/zsdlc-audit/references/compliance-methodology.md`:** 10 dimensions. Dimension 9 checks `process/path-mappings.md`, `sdlc-initialize` Phase 1 and `sdlc-migrate` §2.1 instead of `setup.sh`, in the sequence, the report format and the severity levels. **`session-reading.md`** and **`improvement-methodology.md`:** their `setup.sh` lines name the installers, and the example proposal names `zsdlc-create-skill`.
4. **`.claude/skills/zsdlc-create-skill/SKILL.md`:** the quality gate tells `sdlc-reviewer` it's in the source repo, that `skills/{name}/SKILL.md` is a skill and that `[sdlc-root]` is the repo root. The type examples drop `sdlc-reconcile` and name `sdlc-design-consult`. Integration names the installers and `sdlc-reviewer`. The frontmatter rule is stated plainly, with its reason.
5. **`.claude/skills/zsdlc-ingest/SKILL.md`:** skills go to `zsdlc-create-skill`, and child projects receive changes through `sdlc-migrate`.
6. **`.claude/skills/zsdlc-research/SKILL.md`:** `zsdlc-ingest` throughout.
7. **`.claude/skills/zsdlc-audit-adapter-installation/SKILL.md`:** z-sdlc source is audited with `zsdlc-audit`, and a bare install goes to the target's own `sdlc-audit`. Scans 3b and 3c keep the reason they exist and lose the story of the migration that prompted them. The report template's instruction loses its capitals.
8. **`process/path-mappings.md`:** `zsdlc-audit`'s row says installer correctness, not `setup.sh`.

**Rationale:** A subagent follows its own brief unless the dispatch says otherwise, and a skill that names something removed sends the next session looking for it.

---

## 2026-11-12: The factory imported from the incubator (cbfcde0..cccad04): the CI launcher's cycle test

**Origin:** The fix for the test the last import's proof failed (the entry below), merged in the incubator.

**What happened:** One bundle file changed and nothing needed a person.

**Changes made:**
1. **`bundles/factory/tree/tests/test_ci_launcher.py`:** `test_a_cycle` checks the token and the registration exactly, then one or more polls of the runner and nothing else. How many polls fit before the fake container exits depends on how fast the machine starts a process.
2. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` is `cccad04`.

**Rationale:** A proof that fails on a machine's speed hides a real failure behind a known one.

---

## 2026-11-12: The factory imported from the incubator (7c07be1..cbfcde0): the sessions App's helper, one review standard

**Origin:** CD merged the incubator's two PRs for the three entries below. The first handed back z-sdlc's changes since the last import. The second, the sessions App and the review standard, was stacked on it and merged into it before it reached the default branch.

**What happened:** The report found `bootstrap.py` and its tests changed on both sides. The hand-back had made the incubator's copies identical to z-sdlc's (checked at its head before the second PR merged into it), and the review standard was built on them, so `--apply --accept` takes the incubator's, z-sdlc's change included. The incubator's own CODEOWNERS test changed too: it's the bundle's seed with the incubator's paths filled in, so the seed needs nothing. Nothing was flagged as incubator-specific, and the skills and process docs were already in sync.

The proof passed in the incubator. In the empty project one test failed, `tests/test_ci_launcher.py`'s `test_a_cycle`, which counts the launcher's polls of its runner while a fake container runs. The launcher polls every 0.1 seconds, and the fake `docker wait` is a Python script that exits as soon as it starts. On CD's Mac, starting it took longer than that, so the launcher polled two to four times where the test expects one. Run alone, it failed five times out of five on this import's bundle and twice out of three on the bundle before it; the import changes neither the launcher nor its test, and the incubator's CI passed it. CD had the import committed anyway and the test fixed in the incubator first, to come with the next import.

**Changes made:**
1. **`bundles/factory/tree/`:**
   - `session_identity.py` and `tests/test_session_identity.py` (new): the sessions App's helper, Enablement step 13.
   - `create_app.py`: `--sessions`.
   - `bootstrap.py` and its tests: every default branch needs one approving review, dismissed by a new push, no last-push approval and merge commits only.
2. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` is `cbfcde0`.

**Installed projects:** a migration brings the files. The review standard's and the sessions App's entries below say what each asks of a project: `bootstrap.py` reports a default branch that differs from the standard, and the helper does nothing until CD runs its `install`.

**Rationale:** The factory's code comes only from its incubator, and an import that takes a file changed on both sides has to find z-sdlc's side already there.

---

## 2026-11-12: The sessions App's name, description and logo, and what renaming it does

**Origin:** CD renamed the organization's sessions App the same day, gave it a description and a logo, and said "document it".

**What happened:** The rename changed the App's slug and its bot's login, but not its ID, key, client ID or installation. The helper's recorded login, and so the commit author of every new session, stayed the old one until `session_identity.py install` ran again. A commit made under the old name still showed as the bot, since GitHub matches the bot's noreply address by its ID. The first name CD wanted was already another account's: App names are unique across GitHub.

**Changes made:**
1. **`process/factory.md`:** Enablement step 13, setup item 1: the App's default name, a description and a logo that pairs with the factory App's, and running `install` again after a rename.
2. **`process/factory-runbook.md`:** § 5: a pitfall, a renamed sessions App whose new sessions still commit under the old login.

**Rationale:** The App's name and logo are what a reviewer sees on every PR a session opens, and a rename is the one change to the App that the machine running the sessions doesn't pick up by itself.

---

## 2026-11-12: Sessions on CD's machine work as the sessions App in the product's repositories

**Origin:** The App trial of 2026-11-11 (the entry below that one) wired one scratch session to an App by hand. CD (2026-11-12): "create the token helper and yes, i want sessions on product repos authoring as the app instaed of me. as far as permissions, I would say that app sessions should deal with app code, and use my login for anything dealing with infra/setup changes."

**On migrating:** Nothing changes for a project until CD sets it up (Enablement step 13): the sessions App, created once per organization with `create_app.py --sessions` and installed on the product's repositories only, then `session_identity.py install` on CD's machine. After that, CD's new sessions in those repositories commit, push and open PRs as the App, which CD approves and merges like any PR. Infra and setup PRs stay CD's, merged with the bypass. `session_identity.py` and `create_app.py --sessions` are written in the incubator first and reach the bundle with its next import; until then, a project takes them from the incubator.

**What happened:** The trial's helper was a scratch script that made a whole clone the App: its remote, credential helper and commit author. That made CD's own terminal in the clone the App too, and left no way to do infra work as CD in the same session. Its one session commit carried CD's signature under the App's name, which GitHub shows as unverified (CD signs every commit). And when no token could be had, `GH_TOKEN` was empty, so `gh` would quietly fall back to CD's login.

**Changes made:**
1. **`process/factory.md`:**
   - Enablement step 13, sessions' identity: what is the App's (the product's code) and what is CD's own login (a path CODEOWNERS gives an owner, and anything outside the repository's files). It covers how `session_identity.py` sets a session up and what that contains (nothing, while CD's login is in reach), and the setup.
   - D2 rule 6: the sessions App has no `workflows` permission, and a session's token is narrowed to one repository and the session's permissions.
2. **`process/factory-runbook.md`:**
   - § 1 A3: the sessions App is the usual answer, with infra and setup on CD's login.
   - § 3.3 item 8: step 13 in sitting 1.
   - § 4.5: the sessions App among the organization's pieces.
   - § 5: two pitfalls, an App installed on every repository and a session's commits signed with CD's key.
3. **The incubator's `.github/factory/` (code, imported next):**
   - `session_identity.py`, with its tests. Its SessionStart hook, in CD's user settings only, puts the App's identity in the session's environment (`CLAUDE_ENV_FILE`), never the clone's git config: `GH_TOKEN`, the bot as commit author, and git's credential helper, HTTPS for SSH remotes and signing off, through `GIT_CONFIG_*`. A token is minted for one repository with the session's permissions, whatever else the App holds, and cached until ten minutes before it expires. Without one, `gh` and git fail, and the session is told why. `as-owner -- <command>` runs one command as CD's login. `install` records the App and adds the hook once.
   - `create_app.py --sessions`.

**Rationale:** The App's PRs carry a person's approval, CD's, while CD's own PRs show as bypasses, so the record says who wrote what. Putting the identity in the session's environment, not the clone, lets the session work as both the App and CD, and leaves CD's own terminal alone. Infra and setup stay with CD's login because GitHub refuses the App workflow changes, and settings, rulesets and secrets are beyond a product change's reach. It contains nothing: a session can still reach CD's login, and the docs say so.

---

## 2026-11-12: Every factory project's default branch takes the same review

**Origin:** After the bypasses were standardized, the four factory repositories' default-branch rulesets still differed. CD (2026-11-12): "standardize the remaining ruleset differences too - 1 approving review, disallow squashing/rebase merges (i'll handle that via driving sessions), no last approval push and the runner audit should require code owner review".

**On migrating:** `bootstrap.py` reports a default branch that:
- requires no approving review;
- doesn't dismiss approvals on push;
- requires last-push approval;
- allows squash or rebase merges, now on every project, not only on the fallback with a production tier.

Set each in the default branch's ruleset, and allow merge commits only in the repository's settings too. A linear-history rule refuses merge commits, so drop it. A repository with no CODEOWNERS file gets one, or code-owner review asks nothing. After that, every PR merges with a merge commit: a session squashes a PR's commits before review when they should be one.

**What happened:**
- One project required no approving review, which the team rule from 2026-11-11 covered in practice.
- Two allowed squash and rebase merges and required last-push approval, and one of those also required linear history with merge commits turned off.
- The runner audit's repository didn't require code-owner review, and had no CODEOWNERS file for it to read.
- `bootstrap.py` checked merge methods only on the fallback with a production tier, and checked neither the approval count, stale-approval dismissal nor last-push approval.

**Changes made:**
1. **`process/factory.md`:**
   - Enablement step 9: the same review on every project's `main`. That is one approving review, which a push dismisses; no last-push approval; and merge commits only, with no linear-history rule.
   - Step 9's fallback bullet keeps the production reason for merge commits, now as a second reason.
2. **`process/factory-runbook.md`:**
   - § 3.3 item 6: the standard. A repository without a CODEOWNERS file gets `* @<CD>`.
   - § 5: three pitfalls: last-push approval, linear history with merge commits only, and code-owner review without a CODEOWNERS file.
3. **The incubator's `bootstrap.py` and its tests (imported next):** `check_branch_rules` reads the approval count, stale-approval dismissal and last-push approval, from rulesets and classic protection alike, and checks merge methods on every project. The ruleset's allowed methods settle the merge check when the repository's settings can't be read.

**Rationale:**
- Without the dismissal, a push after CD's approval keeps it, and an App could merge what CD never saw.
- With the dismissal, last-push approval adds nothing but stopping CD from approving a PR CD last pushed to.
- Merge commits keep a PR's commits and their authors as reviewed, and CD wants squashing done in the session that drives a PR.
- One standard, checked by `bootstrap.py`, keeps the projects from drifting apart again.

---

## 2026-11-12: Every bypass of the factory's default branch is in pull-request mode

**Origin:** Adding the required-reviewers team showed two of the three factory projects with their default branch's bypass in mode "always". CD (2026-11-12): "switch the bypasses to pr mode - we should be standardized across all projects utilizing the software factory".

**On migrating:** `bootstrap.py` reports a default-branch ruleset whose bypass actor is in mode `always`, `exempt` or no mode (which means always). Switch each to pull requests only. After that, nothing reaches the default branch but a PR: an admin's direct push is refused. A project whose sessions or people pushed docs or migrations straight to it opens a PR for them instead, and an admin merges it with the bypass, which the ruleset's history records.

**What happened:** The runbook's § 3.3 step 6 already asked for `pull_request` bypass mode on the default branch, but `process/factory.md` step 9 didn't, and `bootstrap.py` checked bypass modes only on the release branch. So two of the three projects kept "always", which skips every rule, review and checks included, for a direct push. One of them took about 29 direct commits on its default branch in 30 days. The third project's ruleset, the runner host's and the runner audit's were already in pull-request mode. Step 3 and Enablement's opening also said to push to `main`, which pull-request mode refuses.

**Changes made:**
1. **`process/factory.md`:**
   - Enablement step 9: every bypass of `main`'s rulesets in pull-request mode, for every project the factory runs in. A tag ruleset is outside it.
   - Enablement's opening and step 3: settings and workflows are merged into `main` through a PR, not pushed to it.
2. **`process/factory-runbook.md`** § 5: the bypass pitfall's row says `bootstrap.py` checks the default branch too.
3. **`bundles/factory/tree/bootstrap.py`:** `check_branch_rules` reports each bypass actor of a default-branch ruleset that isn't in `pull_request` mode, reading a missing mode as always, as the release branch's check does. It checks the mode only, not who may bypass.
4. **`bundles/factory/tree/tests/test_bootstrap.py`:** the fake's default ruleset has a pull-request-mode bypass. A new test covers always, exempt and a missing mode, and a tag ruleset's always bypass being ignored.

**Rationale:** Code-owner review, the team and the required check guard what reaches `main` (D2 rule 6), and an "always" bypass skips all three without leaving a PR to read. In pull-request mode, a bypass still merges what an admin chooses, but always through a PR, and it's recorded as a bypass. Holding every project to it, and having `bootstrap.py` check it, keeps them from drifting apart again.

---

## 2026-11-11: A team of people must approve every file on the factory's default branch

**Origin:** CD asked what an identity of their own for agent sessions would take, short of a paid second account. A GitHub App of their own was tried on a scratch repository, and the trial found that an App's approval merges a PR CD opened. CD had the fix added to the third project's ruleset the same day, then said "go" to making it part of the factory's setup.

**On migrating:** `bootstrap.py` reports a new problem until the default branch's ruleset requires a team to approve every file. Add a team that only people CD trusts as reviewers are on (CD alone, usually) and give it write access to the repository. Then, in the ruleset's pull-request rule, add it as a required reviewer: file pattern `*`, one approval. After that, CD's own PRs merge only with the bypass, since CD can't approve their own. With one approval or more already required, that is no change. With none, it is a change: those PRs merged without a review before, and an App could merge them too.

**What happened:** On the scratch repository, with code-owner review and one approval required on `main`:
- an App can't approve its own PR, so its PRs needed CD's approval as code owner;
- GitHub asked no code-owner review of a PR CD opened, since CD was the only code owner of what it changed. The App's approval counted toward the one required, and the App, with contents write, merged it. The ruleset's history recorded a pass, not a bypass, on an owned path as on an unowned one;
- with a team holding only CD added as a required reviewer of `*`, the same App approval no longer satisfied the rule. It was tried on an `owned/` file, which CD then merged with the bypass, recorded as a bypass, and on `.github/` and `.claude/` files two and three directories deep, a PR closed unmerged. With 0 approvals required, the team still blocked the App's merge, with or without the App's approval;
- a PR the App opened, approved by CD, merged with a pass.

The factory's own App could approve PRs the same way, as could any App the organization installs with pull-request write. A session working as CD's login could merge with CD's bypass all along; the team only makes the record honest about it.

**Changes made:**
1. **`process/factory.md`:**
   - D2 rule 6: the team is part of the boundary against a malicious change, with why.
   - Enablement step 9: the team, its pattern and approval count, and that it must be a ruleset (branch protection has nothing like it).
2. **`process/factory-runbook.md`:**
   - § 1 A3: a GitHub App of the sessions' own is an option, no seat needed (its token helper isn't in the bundle yet). An identity of their own names who acted, but contains nothing while a session can reach CD's login. The team is needed whichever answer is chosen.
   - § 3.3 step 6: the team in the default branch's ruleset.
   - § 5: a pitfalls row.
3. **`bundles/factory/tree/bootstrap.py`:** `check_branch_rules` reports the default branch's rulesets lacking a team that approves every file. It reads a required reviewer only as a team, with at least one approval (0 only adds it for visibility), and exactly `*` among its patterns with no `!` line. A narrower or unproven pattern is reported, not guessed at (a leading space is part of a pattern in `.gitignore` syntax, so `" *"` is not `*`), and classic protection never counts. The fix was found in an installed project, so it goes straight into the bundle's tree; the incubator gets it with the next `--to-incubator`.
4. **`bundles/factory/tree/tests/test_bootstrap.py`:** the fake's default ruleset has the team. A new test covers a missing team, zero approvals, a reviewer that isn't a team, narrower patterns, `**`, `" *"`, a `!` line in either order, an extra narrower team beside the right one, and classic protection alone.

**Rationale:** Code-owner review is the factory's control on what reaches `main` (D2 rule 6). But GitHub doesn't ask it of a PR whose author is the only code owner, and that author is CD on every PR CD opens. Any App's approval then stood in for a person's. A team can't hold an App, so requiring one on every file means a merge into `main` carries a person's approval or shows as a bypass.

---

## 2026-11-11: The factory's templates take Dependabot's action pins; the bundle's pins move up

**Origin:** The third project's install session reported two problems from a week of Dependabot PRs. It relayed CD's choice to fix both upstream first; the project changes nothing locally until the bundle ships.

**On migrating:** this release moves the agent action to v1.0.266 and factory-smoke's Claude Code to 2.1.316. Run `factory-smoke` after the migration (D2 rule 5). A project that already copied these pins by hand still gets asked about those templates: take the release's copy, which matches.

**What happened:**
- **Dependabot breaks `render.py --check`.** Dependabot's `github-actions` updates edit only the rendered `.github/workflows/factory-*.yml`, because it scans `.github/workflows/` and a root `action.yml` and nothing else. So every actions bump touching a factory workflow failed `render.py --check` until someone copied the pins into the templates by hand. On one update the project did that across 15 templates. It also moved factory-smoke's `CLAUDE_CODE_VERSION` to the version the new agent action installs, and factory-smoke then passed on its default branch.
- **Re-rendering isn't the answer.** Re-rendering goes from template to workflow, so it would throw the bump away.
- **The project's templates had drifted from the bundle.** The 15 hand-edited templates no longer matched the bundle's copies. `sdlc-migrate` asks about each one either way, since it compares a file with its installed hash, but the release's copy is now the same content.

**Changes made:**
1. **`bundles/factory/tree/templates/`:** `actions/create-github-app-token` v3.2.0 → v3.3.0 and `anthropics/claude-code-action` v1.0.244 → v1.0.266, by commit, in all 15 templates that use them. `factory-smoke.yml`'s `CLAUDE_CODE_VERSION` 2.1.292 → 2.1.316, the version v1.0.266's `base-action/action.yml` installs. The templates now match the project's byte for byte.
2. **`bundles/factory/tree/render.py`:** `--adopt-pins` copies the workflows' changed action pins into the templates. It takes a line only where:
   - a `uses:` line differs only in its commit and version comment;
   - the action's path and the line's indentation are unchanged;
   - both pins are full 40-character commits;
   - the template's line has no setting in it.

   It also requires every pin of the adopted action to end at one commit. It refuses anything else and writes nothing. It prints each pin it adopted and a reminder to run factory-smoke after the merge. When the agent action changed, it also reminds you to move `CLAUDE_CODE_VERSION`. An unknown flag, or `--check` with `--adopt-pins`, is a usage error (exit 2).
3. **`bundles/factory/tree/tests/test_render.py`:** `AdoptPins` tests the bump, `--check` passing after it, the agent action's reminder, nothing to adopt, and each refusal, with the templates unchanged after every refusal. A mutant of each guard was run: the action, indentation, settings, one-commit and set checks and the agent action's reminder each fail a test when removed. The line-count check and the final render check back each other: removing both fails a test.
4. **`process/factory.md`** Enablement step 10: Dependabot's actions updates, with `--adopt-pins`, `CLAUDE_CODE_VERSION`, factory-smoke after the merge, and what `sdlc-migrate` reports until a release carries the same pins.
5. **`process/factory-runbook.md`** § 7: the same as an upkeep line.

**Rationale:** The templates are code-owned and generated workflows are policy-checked, so a Dependabot bump has to land in the templates under CD's review. A copy that takes only a commit pin's change keeps that review meaningful. Replayed on the project's real Dependabot commit, `--adopt-pins` wrote exactly the templates the project had fixed by hand. The new pins have passed factory-smoke on one project's default branch and stack profile so far, so each project runs smoke after it migrates.

---

## 2026-11-10: Restricted updates on the default branch come out of the runbook

**Origin:** The third project's install session asked z-sdlc whether the factory needed restricted updates and last-push approval on its default branch's ruleset. With restricted updates, every Dependabot PR needed the bypass to merge, even approved and green. CD (2026-11-10): "yes, fix the runbook line".

**What happened:** `process/factory-runbook.md` § 3.3 step 6 listed "updates restricted" for the default branch's ruleset. Nothing else asks for it:
- `process/factory.md` Enablement step 9 asks the default branch for code-owner review only;
- `bootstrap.py`'s `check_branch_rules` checks code-owner review and a required status check;
- the incubator's own default-branch ruleset has no restricted updates.

The factory never merges a PR itself, and its release gates rely on the release branch's and the pinned branches' rulesets, not the default branch's.

**Changes made:**
1. **`process/factory-runbook.md`:**
   - § 3.3 step 6: the default branch's ruleset drops restricted updates and gains stale approvals dismissed on push. Of the project's branches, restricted updates belong on the release branch and the pinned branches only, since on the default branch every merge needs the bypass. The runner host's repository keeps them on its default branch (factory.md step 8), and the step says so.
   - § 5: a pitfall row for it.

**Rationale:** Restricted updates on the default branch make the bypass the routine way to merge, when it's meant for the exception: agent PRs under CD's login, which CD can't approve. Dismissing stale approvals is what keeps an approval from carrying over to commits pushed after it.

---

## 2026-11-09: ADRs may record status facts and CD's answers in place

**Origin:** CD's decision of 2026-11-09, from a project that installed the framework, whose ADRs recorded status facts and CD's answers in place under a rule that named neither.

**What happened:** `adr-practice.md` allowed two in-place ADR edits, placeholder corrections and rendering updates, and sent everything else to a superseding ADR. The project made a third kind of edit that changes no constraint, and each one read as a violation:
- status facts: a Status line saying CD approves the ADR by merging its PR, after the PR merged; an Implementation Notes item marked "Proposed" after CD dropped it and its PR closed unmerged;
- answers to the ADR's own open questions: a Revisit line or a Consequences item that left a question for CD, after CD answered it.

**Changes made:**

1. **`process/adr-practice.md`**:
   - § Amendments vs. Supersessions has three exceptions, not two. The section's opening says every trailer entry names the exception it uses (`Exception: placeholder correction`, `rendering update`, `status fact` or `answer to an open question`), stands on its own and never declares that it wins over the ADR's body, and that a dated `## Amendment log` is the same trailer. The trailer's name is unchanged.
   - The third exception, status facts and answers to open questions, has three sub-items. **Status fact:** a proposal (an item the ADR itself marks undecided: Proposed, pending CD) was dropped; something the ADR already required has landed; or a proposal was adopted without adding, removing or changing a requirement or prohibition. Adding a proposal to an Active (or Accepted) ADR is never a status fact: a proposed change, or an adopted proposal that adds a requirement or prohibition, is drafted as a superseding ADR. Retiring the ADR is outside the exception; until the framework defines retirement, it is a supersession. **Answer to an open question:** written where the question was, and it qualifies only when it defers, declines or keeps the current state; one that picks a new requirement or prohibition is a supersession. It is written as a dated fact with its reopening trigger, never as an instruction ("CD declined X on YYYY-MM-DD; revisit when …", not "X is not allowed"), and neither it nor the trigger is a requirement or prohibition: work that wants X goes back to CD. **Trailer:** what happened, the text it replaced (if any), where the decision or event is recorded, and that no constraint changed.
   - The closing paragraph names tightening and loosening alongside adding and removing, and gains a test: does the edit add, remove or change anything the ADR requires or forbids, in any section (e.g., Decision, Consequences, What This ADR Forbids, Revisit)? Then supersede. It decides only whether a status-fact or answer edit qualifies (placeholder corrections and rendering updates keep their own conditions), and an edit that is none of the three exceptions is a supersession whatever the test says. "When in doubt, supersede" stays.
   - § Immutability gains a sentence: the only in-place edits are the three exceptions, plus the Status line and frontmatter a supersession sets on the ADR it replaces, and none changes what the ADR requires or forbids. § Contradiction Handling's "Never edit the prior ADR in place" becomes "… in place to reflect the new choice", with the same pointer.
2. **`docs/current_work/ideas/adr-amendment-vs-supersession-gate_handoff.md`** — dated notes: the first open question and candidates 2 (the decision test, its scope, and that adding a proposal to an Active (or Accepted) ADR is not a status fact) and 5 (what "Amendment trailer" means) are partly answered; three mentions of "two exceptions" (candidates 2 and 5, and Evidence) note there are three since 2026-11-09; the retrofit question notes that amendment entries written before the `Exception:` label carry none; a new open question records that `adr-practice.md` lists two different status vocabularies and doesn't say how an ADR is retired, left for a later patch. Another new open question asks whether replacing an estimate with a measured figure needs its own form; today it supersedes. The handoff stays pending and its gate work is untouched.

**Rationale:** The rule exists to keep the reasoning chain intact, and these edits don't break it: what the ADR requires and forbids stays as written, and the trailer records what changed and where. The test asks about what the ADR requires or forbids in any section, so it catches a tightened value or a rule added under Consequences as surely as an edit to the Decision. It doesn't lean on the drift review in § Three Functions, because that review checks only the ADR's decision. Naming the form, with that hard boundary, stops normal upkeep from reading as a violation without opening a path for the constraint-adding amendments the pending handoff is about.

---

## 2026-11-09: A runbook for installing the factory, from the third project's install

**Origin:** CD (2026-11-09): "analyze all the work that it took getting neuroloom integrated with the software factory and make repeatable procedures for next time so we dont have the same pains". The third project's install session wrote a retrospective from its transcripts, transaction log and PR history: 25 pain areas, 40 decisions made mid-stream, 15 assumptions that held only because the first two projects were alike. z-sdlc's own record of the same install was read alongside it.

**What happened:** On the third project, the twelve Enablement steps took about 2.5 hours of an 83-hour install. The rest went to three things the steps don't cover:
- a stack no profile fit, built upstream mid-install;
- credential debt the factory's threat model surfaced: secrets in history, a "read-only" route running as a superuser, a public database without TLS;
- a production tier for a host unlike the incubator's.

The first two projects had hidden this, because each fit a profile and the incubator's production host was one its broker deploys to. Decisions were also asked one at a time, relayed between sessions, some reversed and one never built.

**Changes made:**
1. **`process/factory-runbook.md`** (new, a `factory` bundle process doc):
   - **§ 0, how an install runs:** one owning session in the project, migrations included; framework fixes batched per phase and never re-tagged; every decision recorded when made, with its source session; recommendations with alternatives; no credential ever handled by the agent.
   - **§ 1, the day-one form:** every question, with options, the usual answer, its cost to reverse and who decides.
   - **§ 2, a read-only inventory:** stack fit, bare tools against CI, a CI audit, every host that deploys from git, the production host's profile, credential reach, an architecture map.
   - **§ 3, the critical path:** each step's Enablement step and its check; CD's steps batched into three sittings (GitHub and secrets, hosts, dashboards). The definition of done is one real issue through the factory, the first release and a production tier's first `baseline`, not a passing smoke run.
   - **§ 4, when no template exists:** a stack profile, a planning data route, a production tier for a new kind of host, a new host serving production, the first project in an organization, a scheduled alarm.
   - **§ 5, the pitfalls,** each with where it's handled.
   - **§ 6, what varies between projects:** each dimension, what the first two projects had, what the third brought, the rule now, and what a new value means.
   - **§ 7, upkeep.**
   - **Reviewed:** the third project's install session read it against what happened. Its nine findings are in: the two credential forms, three more day-one questions, scheduled alarms (§ 4.6), the rollback drill's revert path, a contract check's known false failure, and the host repository's clone command.
2. **`process/factory.md`:**
   - Enablement opens with a pointer to the runbook.
   - Step 8: `smoke.host_probes` holds the runner host's own addresses, never another project's planning exception.
   - Step 12: GitHub starts scheduled runs late or not at all (an hourly schedule was measured starting in about one slot in five), so pair the audit with an outside heartbeat.
3. **`bundles/factory/seed/README.md`:** an Enablement record skeleton (decisions with their source, inventory, state, deferred). Seeds aren't overwritten, so this reaches new installs only.
4. **`skeleton/manifest.json`:** the runbook is in `bundles.factory.process`.
5. **`docs/current_work/ideas/factory-enablement-upstream_handoff.md`:** what the install found worth building upstream, none of it built:
   - a checks-only broker skeleton;
   - a catalog-based planning reader generator;
   - a CI audit script;
   - a release provenance alarm;
   - a seeded CODEOWNERS test importing the guard's lists;
   - per-stack review rules;
   - a drill checklist;
   - gate-plan checks;
   - shellcheck fixes.

**Installed projects:** the runbook arrives with the next migration of any project with the `factory` bundle. Nothing else changes for an installed project.

**Rationale:** The steps say what must be true. What cost the time was what to ask, and what to build when a project doesn't fit, and both were being decided live. Writing them down once, against what actually happened, turns the next install's discoveries into checks.

---

## 2026-11-06: A release gate pins only for a broker that takes it, under its ruleset

**Origin:** Neuroloom's review of its own v2.4.0 migration, passed upstream by its enablement session. CD (2026-11-06): "yes, build v2.4.1".

**What happened:** Four gaps around release gates:
1. Nothing asked whether the project's broker runs release gates' gate runs, which Neuroloom's doesn't yet. A plan with a release gate would still pin its commit and open the release PR. CD's merge would then deploy, the broker would refuse the gate run, and provenance would block later gates until a `baseline`.
2. `factory-gate-request.yml` pinned without checking that the pinned branches' ruleset existed. Without it, the branch could move after CD reviewed it.
3. The pin's contents token was minted on every gate request, release gate or not, and sat in the environment of the step that parses the PR, its comments and the plan.
4. `factory-gate-stop.yml` puts the next gate's ID into JSON unchecked. It wasn't reachable: the ID comes from a reviewed plan's parsed gates.

**Changes made:**
1. **`bundles/factory/tree/gates.py`:** the catalog takes `release_gates`, true or false, which is the broker's own word that it runs kind `release`.
   - `check_plan` refuses a release gate without it.
   - The `release-gate` command refuses to name a pin for one, so nothing is pinned.
2. **`bundles/factory/tree/implement_guard.py`:** a release gate without a release branch is still refused first, before the broker's support is checked.
3. **`bundles/factory/tree/templates/factory-gate-request.yml`:** three steps before the request.
   - **"Find a release gate's pinned branch"** holds only the read token and says nothing. It makes the request step's checks again: the requester's permission, and a head that hasn't moved.
   - **The contents token** is minted only when there's a pin.
   - **"Pin the release gate's commit"** holds only that token and the read token. It pins only where GitHub lists `update`, `non_fast_forward` and `deletion` covering the pin's name. It writes its outcome for the request step, which says it on the PR.
   - **The request step** no longer holds the contents token, and refuses unless the pin exists at the gate's commit.
4. **`bundles/factory/tree/revise_gate.sh`:** it outputs a gate ID matching `^G[1-9][0-9]?$`, or stops.
6. **Tests:**
   - `tests/test_release_gates.py` runs the job's three steps in order against the fake gh, which now records a created ref. New tests cover:
     - no pin without the ruleset, or when GitHub doesn't answer;
     - no pin for a broker that doesn't take release gates;
     - the contents token used for the pin alone.
   - `check_plan` refuses an undeclared or false `release_gates`, and `load_catalog` refuses a value that isn't true or false.
   - `tests/test_revise_gate.py` checks the gate-ID guard comes before the output.
   - The ruleset check and the declaration were each removed on purpose, and their tests failed.
   - All 554 tests pass in a fresh install.
6. **`process/factory.md`** D4 rules 3 and 13, and **`process/production-gates.md`** § With a Release Branch, say both refusals and the token's scope.

**Installed projects:**
- A broker that runs release gates adds `"release_gates": true` to its `production/ops.json`. Until it does, plans with release gates are refused, while a Release section at the end still releases.
- The pinned branches' ruleset (`factory/release/**`) must exist before the first release gate. `bootstrap.py` already checks it.
- `ops.json` is in the operations digest, so a production host re-runs its setup after adding the field.

**Rationale:** A release gate deploys on CD's merge, so everything that has to hold afterwards is checked before the pin: that the broker can run the check, and that nothing can move the pinned commit.

---

## 2026-11-06: The shared runner host's setup lives in a repository of its own

**Origin:** CD (2026-11-06): "we should have a small repo for the host setup and settings". CD had asked why the shared runner tiers need an owner at all. Since v2.3.4 the runner setup runs the tier owner's own default branch, so a project that owns a shared tier holds back the host's upgrades for every project. The incubator, owner of the strict and planning tiers, was parked with the runner upgrade due.

**What happened:** The runners are shared by every project, but the host's setup script and settings were only in project repositories, so one project per tier was designated as their source (v2.1.0). That was bookkeeping until v2.3.4 made setup run the owner's default branch.

**Changes made:**
1. **`process/factory.md`** Enablement step 8, the shared host's own repository:
   - **What it holds:** `.github/factory/host/`, a minimal `factory.json` with the runner labels and groups setup reads, and the host's committed `host.conf`.
   - **What it owns:** the strict and planning tiers. A project never owns a shared tier. The CI tier stays its project's, because its job image is built from that project's toolchain.
   - **What it runs:** nothing. It's in no runner group, with Actions off.
   - **Its protection:** the organization's strongest on its default branch, since a merge there is root on the runner host at the next setup run.
   - **How it takes a release:** by copying the bundle's `host/` files at each release's tag, never `host.conf`.
   - **Moving a tier:** remove its record, then claim it again with `TIER_OWNER` from a fresh clone of the new owner.
   - The runner-upgrade paragraph says each tier's setup runs again once the release reaches its owner.
2. **`bundles/factory/tree/host/setup.sh`** (its header) and **`bundles/factory/seed/host/host.conf`** (its header): say the same in a line each.

**Installed projects:** nothing changes until a host's operator moves its shared tiers to the host's repository: remove each tier's record, then run setup once with `TIER_OWNER` from a fresh clone of it. Its first run prints that repository's deploy key to add.

**Rationale:** The shared tiers belong to the organization, not to any project. Their setup should move at the framework's pace, not wait for whichever product happened to set them up first.

---

## 2026-11-06: Production deploys from a release branch by default

**Origin:** CD (2026-11-06): "release/production deploys should be the primary way of deployments", then "yes all 3": the rules lead with it, new projects get it, and a Compose host's broker follows the branch (designed now, built when the incubator is un-parked).

**What happened:** Since 2026-11-05 each project chose its own release model. The default, with `release.branch` empty, was execution-PR gates: the broker deploys an execution PR's head at a gate, before CD merges it. A project on Railway took the release branch, and release gates let a plan deploy partway through there too, so choosing it gave nothing up.

**Changes made:**
1. **`process/factory.md`:**
   - **D4 rule 13** leads with the release branch as the model. Execution-PR gates become the fallback, for a production host that can't follow a branch yet. A `factory.json` with no `release` block is on the fallback, and migrating changes nothing for it.
   - **A host that can't deploy a branch by itself** (a Compose host) follows it through its broker. This is designed, not built.
     - **Trigger:** `factory-advance`, on a PR merged into the branch, dispatches `factory-follow.yml` on `main`. A `push` trigger would run the release branch's own copy of the workflow. CD can also dispatch it by hand, and it does nothing when the head is already deployed.
     - **Approval:** no environment approval. CD's merge is the approval, and the broker reads it from GitHub.
     - **What the broker checks:** the run, the release branch's provenance, that the head descends from the deployed commit, the ledger, and that no nightly backup is running.
     - **What stays CD's:** the fallback's infrastructure refusal, since a Compose restart doesn't rebuild.
     - **The deploy itself** follows rule 14's settings check and rule 15's evidence. It rolls back by itself to the recorded commit, never past a migration, and then blocks until CD reverts in the branch or records a `baseline`.
     - **The record:** a ledger entry and a signed receipt posted on the merged PR.
     - **Release gates** wait for the follow deploy under the broker's lock.
     - **A missed dispatch** shows at the next gate.
   - **Rule 2:** a deploy is a release PR, and gates hold what isn't a deploy, or the deploys too on the fallback.
   - **Rules 10, 14 and Forbids 4** allow for `factory-follow.yml`.
   - **Rule 16:** a release-branch project without a tier releases through a Release section, and its plans can have no gates, release gates included.
   - **Enablement step 2** gains the release model. Create the branch at `main`'s tip, add its rulesets and point every production host at it, all before the first plan that releases. It also names the three cases: a host that follows a branch, nothing in production yet, and a Compose host, which sets `release.branch` to `""`.
   - **Step 9** lists the two release rulesets first. Merge-commits-only on `main` becomes the fallback's requirement.
2. **`bundles/factory/seed/factory.json`:** `release.branch` is `release/production`, and its note says why and how. Only that value and its `_doc` changed, and the file's layout is untouched.
3. **`process/production-gates.md`, `skills/sdlc-plan`, `skills/sdlc-lite-plan` and both plan templates:** a factory project's production follows a release branch by default, and empty is the fallback. Without a production tier, a Release section still releases.
4. **`bundles/factory/tree/bootstrap.py`:** a missing release branch's problem says how to fix it.
6. **Tests:**
   - `tests/test_bootstrap.py` starts from a project with no release block, whatever the project's own model is.
   - `tests/test_release_model.py` (new) checks that a `factory.json` with no `release` block is the fallback for the guard, the rendered workflows and the release refusals. It also covers what a release-branch project without a production tier can do.
   - The bundle's suite passes in an empty project with the new default (549 tests), and again with its `release` block removed, as an older project has it.

**Installed projects:** nothing changes on migrating. A seed is never rewritten, and every reader of `release.branch` treats a missing block as the fallback. A project already on a release branch keeps it. A project on the fallback switches by setting `release.branch` and following Enablement step 2. A project on a Compose host stays on the fallback until its broker follows the branch.

**Versioning:** a new default for new installs is a minor release under this repository's rules (v2.4.0). CD has chosen patches before, so it's CD's call.

**Rationale:** CD's merge as the deploy is the simplest approval there is, and release gates already cover mid-plan deploys. So the model where no agent and no broker decides what deploys becomes the one every new project starts on. The broker deploying stays only where a host can't follow a branch, until its broker can.

---

## 2026-11-06: Testing knowledge: run the mutant for every claimed protection

**Origin:** Neuroloom's production broker reviews, passed upstream by its enablement session as knowledge feedback. Round 2 of its security audit found a test whose fixture made a moved check indistinguishable from the check in place. CD (2026-11-05): "do 1, 3, 4 and 7".

**What happened:** `two_edit_check` asks for a test to be judged by imagining a breaking edit. For a protection, such as a check, a refusal, a guard or an isolation, imagining the edit wasn't enough. The test passed with the protection moved, and nothing showed it.

**Changes made:**
1. **`knowledge/testing/testing-paradigm.yaml`:** a new entry, `protection_mutants`, beside `two_edit_check`.
   - For every protection a test claims, make the mutant (removed, weakened, moved too late) and run it, and the test must fail.
   - The fixture must be an input the unprotected code mishandles, and the test asserts that property too.
   - Keep the mutant in the test when it's cheap; otherwise run it once by hand and say so in the commit.
   - Its example is the root setup's replace-ref test from this release.

**Rationale:** A missing protection fails silently, so the test is the only evidence it exists, and it's evidence only when the test fails without it. The other three fixes in this batch apply it: `test_host_setup.py`, `test_gate_values.py` and `test_ed25519.py` each run the broken copy and show it fails.

---

## 2026-11-06: Receipts are signed in constant time, by OpenSSL

**Origin:** Neuroloom's production broker reviews, passed upstream by its enablement session. CD (2026-11-05): "do 1, 3, 4 and 7".

**What happened:** `ed25519.py` signed the broker's receipts in plain Python. Its scalar multiplication branches on the secret's bits, and its loop runs as long as the nonce is long. Its docstring accepted that "on a host where the signer is root", but an unprivileged local user can make the broker sign, since a refusal is signed too. Timing many signatures leaks nonce bits, and enough of those recover the key.

**Changes made:**
1. **`bundles/factory/tree/ed25519.py`:**
   - `sign` and `public_key` run OpenSSL 3's Ed25519, which is constant-time. The key goes to OpenSSL as PKCS #8 DER on a pipe (`/dev/fd/<n>`), never in a file. The message, which is public, goes in a temp file, since a one-shot signature needs its input's size.
   - Each signature must verify under the key's public half, which catches a key-format mistake. An empty message is refused: OpenSSL 3.0 to 3.5 can't sign one, and a receipt never is one.
   - A host whose OpenSSL can't sign gets an error, such as an older OpenSSL or LibreSSL, which has no `-rawin`. Nothing falls back to plain Python.
   - `verify` stays plain Python: it handles only public values, and it runs on GitHub's runners. The plain-Python signer stays as `_reference_sign`, for the tests.
2. **`bundles/factory/tree/tests/test_ed25519.py`** (new):
   - OpenSSL's output equals RFC 8032's test vectors and the reference signer's, byte for byte.
   - With the secret's plain-Python expansion made to fail, signing still works, so it never runs.
   - The secret is never written to a file.
   - Without OpenSSL 3, or with LibreSSL's refusal, nothing is signed.
   - A signature from another key is refused.

   With the plain-Python signer put back, 4 of its tests fail. It passes against OpenSSL 3.0.2 (Ubuntu 22.04), 3.0.13 (Ubuntu 24.04), 3.0.22 (Debian 12), 3.5.7 (python:3.12-slim) and 4.0.3.

**Installed projects:** each production host's broker signs with the host's `openssl`, so the host needs OpenSSL 3 (Debian 12 and Ubuntu 22.04 or later ship it), reachable on the broker's `PATH`. The broker's sandbox must let it run `openssl` and write a temp file. `ed25519.py` is in the operations digest, so the host re-runs its setup before its next gate. A developer machine that runs the projects' gate tests needs an OpenSSL 3 as well; macOS's own `/usr/bin/openssl` is LibreSSL, so install OpenSSL 3 (Homebrew's `openssl@3`), which the module also looks for.

**Rationale:** The signer's time mustn't depend on the secret when someone who isn't root can ask for signatures. OpenSSL is on every Debian and Ubuntu host already, so no new dependency comes with the fix.

---

## 2026-11-06: Gate values match whole, and a step that times out says so

**Origin:** Neuroloom's production broker reviews, passed upstream by its enablement session. CD (2026-11-05): "do 1, 3, 4 and 7".

**What happened:** `gates.py` checked values with `re.match` and with compiled patterns' `.match`, all ending in `$`. `$` also matches just before a trailing newline, so `"<sha>\n"` passed as a commit, a digest, a plan path, a run title, a release branch, a plan's catalog parameter and a receipt's output, and the newline went on to whatever read the value next. The release gates' new branch check had the same flaw. Separately, a receipt's status had no `timed-out`, so a broker reported a step stopped at its catalog `timeout_s` as `failed`.

**Changes made:**
1. **`bundles/factory/tree/gates.py`:**
   - Every value check uses `fullmatch`. Plan lines, which come from `splitlines`, keep their prefix patterns, and so does the comment marker, matched from `\A` to its own newline.
   - `RECEIPT_STATUSES` takes `timed-out`. The tracker shows it as "timed out", and its result comment says what the step changed is unknown, so inspect production before `factory:gate-retry`. It isn't done, so execution doesn't continue, and later gates get no outputs from it.
2. **`bundles/factory/tree/tests/test_gate_values.py`** (new): a trailing newline is refused in each value. Every fixture is one `.match` accepts and `.fullmatch` doesn't, so the test tells the fix from the flaw: with `.match` put back, 8 of its checks fail. A test also finds any value check left on `.match`. A timed-out receipt is checked, shown and not continued.

**Installed projects:** `gates.py` changed, so a production host re-runs its setup before its next gate, as v2.3.3 already requires. A broker may now report `timed-out` for a step its catalog timeout stopped. One that doesn't still reports `failed`, as before.

**Rationale:** A check that passes the value plus a newline isn't checking the value that gets used.

---

## 2026-11-05: Runner setup runs root's own copy of the default branch, never the checkout

**Origin:** Neuroloom's production broker reviews (its security audit, round 2), passed upstream by its enablement session. CD (2026-11-05): "do 1, 3, 4 and 7; use the deploy key".

**What happened:** The audit found that a root setup script trusting a user-owned checkout gives that user root. The user is also the agent sessions' login. A replace ref (`git replace <blob> <evil>`) leaves `git status`, `ls-files -v` and the tip comparison clean while `git show` returns the evil bytes, and `url.insteadOf` and `objects/info/alternates` are other routes. The bundle's runner setup was worse than the script the audit read. Run as root from the tier owner's checkout, it sourced the checkout's `host.conf` and ran its helpers, `setup-ci.sh` included, with no check at all. It also took the tier's repository from the checkout's `origin` remote, and copied the CI tier's build context from the working tree.

**Changes made:**
1. **`bundles/factory/tree/host/setup.sh`:** two stages, after Neuroloom's fix.
   - **The bootstrap** runs from the checkout and reads nothing there but `host.conf`'s `RUNNER_INSTANCE`, as text, and the registration token. It:
     - takes the tier's repository from its root-owned record, or from `TIER_OWNER` on the first run;
     - fetches that repository's default branch, as GitHub names it, into a root-owned clone. The fetch uses root's own read-only deploy key, one per repository at `/etc/factory-runner/deploy-keys/<owner>/<repository>`, GitHub's host keys from its API, and a git with no system or global config, no replace objects and literal pathspecs. The first run prints the key and stops.
     - stages every file setup reads from that clone, each checked against the blob id its tree names;
     - refuses a checkout whose `setup.sh` or `host.conf` isn't the default branch's;
     - takes the host's setup lock before the fetch;
     - copies the token after checking it on one open file: no link, owned by root or the sudo user, mode 0600, only a token;
     - re-executes the staged copy with a clean environment and the operator's settings by name.
   - **The staged copy** checks it is the bootstrap's (a root-only stage, root's clone at the tip it names, the lock held). It checks the default branch's `host.conf` sets the instance the bootstrap read. It claims the tier for the repository root fetched, never the checkout's remote.
   - `--print-settings` is refused as root, since it would source the checkout's `host.conf`. The header states the residual: the bootstrap is still the checkout's script, so run setup from a checkout no agent session can write.
2. **`bundles/factory/tree/host/setup-ci.sh`:** the CI job image's context and Dockerfile are staged from root's clone at the same tip, with links kept as links, not copied from the checkout.
3. **`bundles/factory/tree/tests/test_host_setup.py`:** the claim reads the fetched repository, and a new `RootsOwnCopy` class covers:
   - the default branch;
   - the fetch;
   - a replace ref;
   - a loose object whose bytes don't hash to its id;
   - file and directory staging;
   - the token file;
   - reading the instance;
   - the tier's repository;
   - the bootstrap's order.

   Each protection is also broken on purpose and the broken copy shown to fail the same check: `clean_git` without `env -i`, the stager without `GIT_NO_REPLACE_OBJECTS`, and the stager without the hash check. The bootstrap also ran as root in an Ubuntu 24.04 container against a local stand-in for GitHub: all 24 checks passed, including a replace ref plus an assume-unchanged working file in the agent's checkout, which the staged run ignored.
4. **`bundles/factory/seed/host/host.conf`:** its header says setup runs the default branch's copy, and to write `RUNNER_INSTANCE` plainly.
5. **`process/factory.md`** Enablement step 8: commit `host.conf` to `main`. Root never runs the checkout's files. Add the printed deploy key, then run again. The residual. Each tier has a designated repository rather than a checkout.

**Installed projects:** the next setup run on each runner host prints a deploy key per repository that owns a tier. Add it to that repository (Settings, Deploy keys, write access off) and run setup again. A `host.conf` with uncommitted settings is refused until they are committed to the default branch. The incubator's own production setup (`setup-production.sh`, the incubator's code, not the bundle's) has the same flaw and is parked with the rest of the incubator work (CD, 2026-11-05).

**Rationale:** Root can't learn from the checkout what the checkout's owner can change, so it gets the code itself: from GitHub, with its own key, through a git that ignores everyone's config. What it can't get that way, the bootstrap script, is kept short and named as the residual it is.

---

## 2026-11-05: A plan can deploy partway through, in a release gate

**Origin:** CD (2026-11-05): "i need any project able to execute deploys mid-work as part of plans. gating to release/production shouldn't stop work that needs to execute that way". The release-branch model in v2.3.3 forbade it: "A plan never deploys mid-execution", and work that needed production between its own phases had to be split into two deliverables. Neuroloom's enablement and broker sessions reviewed the design; their security audit's provenance rule and ruleset checks are folded in.

**What happened:** A release-branch project could deploy only when a plan was done. The broker can't deploy there, since every host deploys the release branch by itself and CD's merge into it is the deploy. So a plan whose later phases need the earlier ones live had no way to say so.

**Changes made:**
1. **`process/factory.md`:**
   - D4 rule 13: a release gate (a gate with a `**Release:**` line) pins the stopped commit on `factory/release/<pr>-<gate>-<commit>`, opens a release PR from it, and CD's merge is the deploy. Its gate run, of kind `release`, binds the release PR and its merge. The broker checks the release PR is the App's from the pin at the request's head, merged by an approver, its merge on the release branch's first-parent history, and the head still holding the gate's content. Then it waits for rule 15's evidence and runs the gate's read steps.
   - Provenance accepts a merge whose second parent is on the default branch or is a release gate's pinned commit: who merged proves who clicked, not what came in.
   - The release branch's ruleset restricts updates to admin bypass actors in pull-request mode, merges with merge commits only, and no `exclude` matches it. The pinned branches' ruleset lets nothing move them.
   - Rule 2 and Enablement step 9 say so.
2. **`process/production-gates.md`** § With a Release Branch: a plan deploys partway through, in a release gate (its template: read steps only, no rollback; merging deploys everything behind the gate's commit), or when done, in a Release section, or both. The two-deliverables rule is gone.
3. **`bundles/factory/tree/`:**
   - `gates.py`: the gate's Release line, the `release` kind, its title, digest field (only for that kind, so `ops` and `cd` digests are unchanged), `pin_branch`, `release_binding`, the release PR's description, and the `release-gate` and `release-pr` commands.
   - `factory-gate-request.yml`: pins the commit with a contents-only App token, refuses a pinned name at another commit, trusts only the App's own release PRs from it, closes the gate's stale ones, and opens the release PR. Once it's merged, it asks for the gate run.
   - `factory-advance.yml`: asks for it when CD merges a release gate's PR.
   - `factory-gate.yml`: takes the `release` kind and rebuilds the request from GitHub's record of the release PR.
   - `implement_guard.py`: shows release gates on the plan PR and refuses one without a release branch.
   - `bootstrap.py`: checks both rulesets, with GitHub's include and exclude patterns.
   - Tests: `tests/test_release_gates.py` (new; it runs the request step, the advance job and the gate run's check against a fake `gh`) and `tests/test_bootstrap.py`. Review agents read it in two rounds (code, security, then the fixes); their findings are fixed:
     - someone else's PR from a pin is refused rather than blocking silently, and a refused pin or PR is said;
     - a release PR merged at an older commit is reported, once GitHub confirms it's the App's from that PR's pin;
     - the release PR lists every commit by author from GitHub's totals, leaving out ones an earlier release gate shipped;
     - stale gate runs are cancelled, and the release PR is announced before that cleanup;
     - `bootstrap.py` matches ruleset patterns as GitHub does (`File.fnmatch` with `FNM_PATHNAME`: `**` crosses a slash only as `**/`), refuses any exclude that can leave pinned branches out, and checks the pinned ruleset even before the release branch exists;
     - the recovery after a failed release gate is stated as git and rule 11 allow it (a revert needs a `baseline`; a migration fixes forward), and its result comment says so.
4. **`skills/sdlc-plan`, `skills/sdlc-lite-plan` and both plan templates:** a deploy partway through is a release gate.

**Installed projects:**
- **Every project with a production tier re-runs its host's setup (`setup-production.sh`) after migrating, before its next gate.** `gates.py` changed, and the operations digest every request carries hashes it, so until the host installs the new copy every gate is refused, `ops` and `cd` included. Gates without a release branch otherwise behave as before: their request and digest fields are unchanged.
- **A release-branch project** runs `bootstrap.py`, adds the pinned branches' ruleset, and tightens the release branch's. Its broker takes the `release` kind: it checks the binding, the merge, the head's content and rule 15's evidence, and applies the new provenance rule.
- **The incubator** takes it with the next `--to-incubator`, and CD re-runs its production setup on the production machine with it.

**Rationale:** CD's merge into the release branch already is the deploy and its approval, so a mid-plan deploy is a release PR at the gate's commit. The pin and its ruleset make the commit CD reviews the commit CD merges. The gate run after it lets the broker check that production serves it before the next phase builds on it.

---

## 2026-11-05: The factory imported from the incubator (9e56842..7c07be1): Where to look, a revision's gate stop

**Origin:** The incubator merged the factory code for the entry below, its own fix of 2026-10-20 for a revision's gate stop, and a larger patch cap.

**What happened:** The first report found z-sdlc ahead on 24 bundle files, the implement and revise skills and `process/factory.md`, none of them in the incubator since the last import. Six bundle files had changed on both sides: `implement_guard.py` and its tests, the implement and revise templates, `workflow_policy.py` and `tests/test_revise_gate.py`. `--apply --accept` takes the incubator's file, so it would have dropped z-sdlc's side. `--to-incubator` handed z-sdlc's changes over first, the six were merged by hand in the incubator, and its CI passed before this import took them. In `implement_guard.py`, z-sdlc's case-folded CODEOWNERS form is now built with the `path_regex` Where to look added, not a second copy of the pattern compiler. The seed README needs nothing: its generic version has none of the sections the incubator changed.

**Changes made:**
1. **`bundles/factory/tree/`:** `implement_guard.py` (Where to look, and the patch cap raised from 400,000 to 550,000 bytes), the implement and revise templates and `render.py` (Where to look), `templates/factory-gate-stop.yml` (new) and `revise_gate.sh stopped` (CD dispatches it for a PR whose last revision stopped before a gate without its gate stop, and it does that job's work with no agent and no revision counted), `factory-revise.yml`'s stop-at-gate running after a skipped fixtures job, and `workflow_policy.py` (a factory job after one that carries on past a skipped job has a status function in its own `if`), with their tests.
2. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` is `7c07be1`.

**Rationale:** The factory's code comes only from its incubator, and an import that takes a file changed on both sides has to find z-sdlc's side already there.

---

## 2026-11-05: Where to look: factory PRs list the files CD always looks at

**Origin:** CD chose it from an "AI That Works" episode on software factories (2026-10-23). The episode treated code review as risk management: rules over the diff, not the author, decide what a person must look at.

**What happened:** A factory PR's Risk line and Review focus were the agent's own judgment, and the publish guard checked only that they were filled in. The factory already refused agent changes to code-owned paths, but a migration, a money file or a dropped permission check could reach CD rated Low with nothing pointing at it. Built in the incubator first, as the factory's changes are, and reviewed by code, architecture and security reviewers over two rounds. Round 1 found lines hidden past a length cap or behind a NUL byte, decoy files pushing the real one out of a capped list, flags lost at a continued execution's gate stop, files changed and changed back vanishing, moves counted as new code, seed rules raising PRs to High over docs and tests, and a broken rule costing the agent's run. Round 2 found that rewriting a continued execution's description after every segment (round 1's fix for its gate stops) re-checked follow-ups CD had unchecked; that the move handling could read another file's lines or hide code moved across a rule's scope; and that nothing capped the description's length.

**Changes made:**

1. **`bundles/factory/tree/`** (imported): `implement_guard.py` reads `factory.json`'s `review.focus` from the default branch. It lists every changed file the rules flag at the top of a code PR's Review focus (over the whole PR) and in a revision's comment, and a continued execution that stops short of done lists its segment's own. When a rule flagging the final diff has a tier above the agent's rating, the Risk line leads with it. Changed paths that aren't plain render as escaped text everywhere the guard names them. A file name that isn't UTF-8, a description or comment over 60,000 bytes, and a segment's list over 30,000, are refused before any push. `render.py` treats the `review` block as read at run time. The implement workflow carries the segment's list to the gate stop's comment, and the revise workflow's publish checkout names the default branch. Tests cover each case.
2. **`process/factory.md`** — new § Where to look (rule shape, what CD sees, what it holds against, not a gate, deterministic only, the always-high areas, the seed), and Enablement step 2.
3. **`bundles/factory/seed/factory.json`** — a `review` block with four rules: migrations (`migrations/`, `Migrations/`, `alembic/`), bulk writes and raw SQL, access checks and configuration reads. They're scoped to source files and leave out test directories. The bulk-write and access-check rules know Django's and ASP.NET Core's names; a project on another framework, such as one on `python-uv-node`, adds its own.
4. **`templates/pr_description_template.md`** — Code PR: the factory adds Where to look above the author's Review focus, and the author's own focus and rating don't change. Risk Tiers: a factory project checks its always-high areas as `high` rules, and its block says so.

**Installed projects:** migrations never touch seeds. To turn it on, copy the seed's `review` block into `.github/factory/factory.json`, add the project's own always-high areas as rules with paths, and let CI (the factory's tests load the rules) pass. Without the block, PRs are unchanged.

**Rationale:** CD approves every merge, and what to look at first shouldn't depend on the agent that wrote the change. Rules from the default branch, applied by the writer job, can't be changed by the agent. A file can't hide from a path rule by its name, though logic copied elsewhere isn't followed; line rules catch mistakes, not a hostile agent. It points CD at files and blocks nothing. Release type: patch (CD, 2026-11-05: v2.3.3; the bump rule reads a new setting as minor, and CD chose a patch).

---

## 2026-11-05: The runners move to actions/runner v2.338.2

**Origin:** A third project enabling the factory noticed `setup.sh` still pinned v2.338.0 (released 2026-10-06), while v2.338.2 came out on 2026-10-26. GitHub stops sending jobs to a self-hosted runner more than 30 days behind the latest release, and the factory's runners never update themselves (`--disableupdate`).

**Changes made:**

1. **`bundles/factory/tree/host/setup.sh`**: `RUNNER_VERSION=2.338.2`, with `RUNNER_SHA256` set to the linux-x64 archive's published checksum. GitHub's asset digest and the release notes agree on it, and setup verifies the download against it.

**Upgrading:** after the migration that brings this, run each tier's setup again from its checkout (`sudo TIER=<tier> bash .github/factory/host/setup.sh`, the strict tier with no `TIER`): it upgrades each idle runner in place. Do it before 2026-11-25, 30 days after v2.338.2. The CI tier's image is rebuilt on its next setup run. A project's own `setup-production.sh` that copies the pin bumps its own copy.

**Rationale:** The pin is a supply-chain control (a checksum, no self-update), so keeping it current is z-sdlc's job, within the 30 days. Release type: patch.

---

## 2026-11-05: A release-branch production model, beside the execution-PR gates

**Origin:** CD's release model for a third project (2026-11-05): "branch release/production; when i make changes i'll merge into release/production to get them to deploy. when the factory wants to deploy to prod, it'll make a PR to release/production."
- CD chose that the branch deploys itself, so CD's merge is the approval, rather than a merge that triggers a broker gate.
- The factory opens a release PR only when a plan calls for one.
- A plan never deploys mid-execution.

**What happened:** D4 had one release model: a deploy gate deploys the execution PR's head through the broker, before CD merges it. Rules 2, 13 and 14 and the plan skills assumed it. The project wanted every deploy, CD's own included, to be a merge into one protected branch that its hosts deploy by themselves.

**Changes made:**

1. **`bundles/factory/seed/factory.json`**: a `release` block, `branch` empty by default (today's model). **`.claude/skills/zsdlc-import-factory/import.json`**: the incubator may leave it out.
2. **`bundles/factory/tree/gates.py`**: `parse_release()`, a plan's `### Release` section and its `**Why:**` line.
3. **`bundles/factory/tree/implement_guard.py`**:
   - `read_release_branch()` and `release_line()`;
   - a plan with a Release section is refused without a release branch;
   - the plan PR's body shows the release;
   - the execution PR's body carries `<!-- factory-release v1 -->` and says merging it releases.
   **`tests/test_implement_guard.py`** covers it.
4. **`bundles/factory/tree/templates/factory-advance.yml`**: a `release` job. A merged factory code PR carrying the marker, in a project with a release branch, dispatches **`factory-release-pr.yml`** (new). That workflow, as the factory App in the writer environment:
   - checks the PR merged into the default branch, is the App's, and carries the marker;
   - opens a release PR from the default branch into the release branch, or comments on the one already open;
   - says so on the merged PR, or that there's nothing to release.
   **`tests/test_render.py`**: the workflow counts.
5. **`bundles/factory/tree/bootstrap.py`**: with a release branch, it checks that the branch exists and that its ruleset requires a PR with code-owner review and forbids force pushes and deletion. It also checks that no bypass actor may bypass it always: in that mode an admin credential skips every rule, which the project's security review found and fixed live. The default branch's merge-method check then doesn't apply. **`tests/test_bootstrap.py`** covers it.
6. **`process/factory.md`**:
   - D4 rule 13 now names two models:
     - **execution-PR gates,** unchanged;
     - **a release branch:** every host serving production deploys it by itself; CD's merge is the deploy and its approval; plans release through a Release section and never deploy mid-execution; the broker keeps non-deploy operations; a rollback is CD's, followed by a revert PR; rule 7's expected commit is the branch's head, with a provenance check that every first-parent commit since the last record is the merge commit of a PR an approver merged (from the project's broker design); no infrastructure refusal; the default branch's merge method doesn't matter.
   - Rules 2 and 14 note the model.
   - Enablement step 9's merge-commit line is scoped to execution-PR gates.
7. **`process/production-gates.md`**: § With a Release Branch, with the Release section's format. Work that needs production between its own phases is two deliverables.
8. **`skills/sdlc-plan/SKILL.md`**, **`skills/sdlc-lite-plan/SKILL.md`**, **`templates/planning_template.md`**, **`templates/sdlc_lite_plan_template.md`**: with a release branch, a deploy never goes in a gate, and a plan that must reach production ends with a Release section.

**Upgrading:**
- Nothing changes without `release.branch`.
- To use it:
  - create the branch at what production runs;
  - give it a ruleset (a PR with code-owner review, no force push, no deletion, merges by CD);
  - point every host that serves production at it, with auto-deploy on and every other branch off;
  - set `release.branch` and render.

**Rationale:**
- A project that wants every deploy to be one reviewed merge into one branch gets it, with the factory's part kept to opening the PR.
- The broker keeps what it's for: operations that aren't deploys.
- The execution-PR model stays as it was for projects that run it.

Release type: patch (CD, 2026-11-05: v2.3.3; the bump rule reads a new setting and workflow as minor, and CD chose a patch).

---

## 2026-11-05: With a production tier, the default branch merges with merge commits only

**Origin:** Designing a third project's production tier (2026-11-05). Its repository allows squash and rebase merges.

**What happened:** D4 rule 13 says an execution PR merges with a merge commit: the broker deploys the PR's head, and production may run ahead of the default branch until then. Nothing set or checked a repository's merge settings. A squash or rebase of an execution PR would leave production on a commit the default branch doesn't contain, and rule 7's deployed-commit check would refuse every later gate until a `baseline`.

**Changes made:**

1. **`bundles/factory/tree/bootstrap.py`**: with a production tier (`production/ops.json`), it reads the repository's merge settings and the default branch's ruleset's allowed merge methods. It reports a problem when merge commits aren't allowed, or when squash or rebase also is, and unchecked without admin access. **`tests/test_bootstrap.py`** covers squash allowed, a ruleset restricted to merge, no merge commit, and no check without a production tier.
2. **`process/factory.md`** Enablement step 9: with a production tier, the default branch allows merge commits only.

**Upgrading:** a project with a production tier restricts its default branch to merge commits (repository settings, or the ruleset's allowed merge methods).

**Rationale:** Rule 13 needed a check that holds it, not a habit. Release type: patch.

---

## 2026-11-05: smoke's mcp-services job keeps the planning probe's transcript

**Origin:** The `mcp-services` job's first run, in a third project (2026-11-05, dispatched with `mcp_probe`). It passed the execution entry: the credential arrived, Bash saw a placeholder, and the left-out tool was tried and refused. It failed the planning entry, which reported the execution entry's header digest.

**What happened:** claude-code-action writes every run's execution output to one fixed path (`/__w/_temp/claude-execution-output.json`). The job's second agent step overwrote the first's transcript before the upload and the verdict read it. So the planning check read the execution probe's transcript. Its refusal and masking verdicts passed only because both transcripts behave the same there.

**Changes made:**

1. **`bundles/factory/tree/templates/factory-smoke.yml`** `mcp-services`: a step right after the planning probe copies its execution file to `$RUNNER_TEMP/mcp-plan-execution.json`. The planning transcript's upload and the verdict read the copy.
2. **`bundles/factory/tree/tests/test_planning_probe.py`** (`McpServicesProbe`): the policy admits the job, the copy sits between the two agent steps, and the verdict reads it.
3. **`process/factory.md`** D2 rule 10: what the first run observed (the execution entry end to end, the refusal under auto mode included). After v2.3.2, the next run observed the planning entry too: every check passed for both entries, the left-out tool tried and refused.

**Rationale:** Two agent steps in one job share the action's output path. A verdict must read what each step wrote before the next step runs. Release type: patch.

---

## 2026-11-05: Enablement step 3: a first image publish GHCR refuses is re-run

**Origin:** A third project's first `factory-image` run (2026-11-05): GHCR created the package and took every layer, then refused the tag in the same second (`error from registry: denied`). A plain re-run published it.

**Changes made:**

1. **`process/factory.md`** Enablement step 3: on a package's first publish, a `denied` tag push is re-run.

**Rationale:** A first-publish failure that a re-run fixes looks like a permissions problem and sends people to the package settings. One sentence saves that detour. Release type: patch.

---

## 2026-11-05: The seeded CODEOWNERS test checks GitHub's case-sensitive view too

**Origin:** A review of a third project's CODEOWNERS after its migration to v2.3.0 (2026-11-05).

**What happened:** v2.3.0 made the guard match owned lines in any case, and the seeded `tests/test_codeowners.py` checks ownership through it. So the test could no longer see a CODEOWNERS that owned `CLAUDE.local.md` but not `claude.local.md`. Under GitHub's case-sensitive, last-match-wins rules, those casings had no code owner after the owner-less lines. The guard still refused them in factory commits, but a person's PR touching them needed no code-owner review. The reviewer's mutation, deleting the last `AGENTS.md` line, failed no test.

**Changes made:**

1. **`bundles/factory/tree/implement_guard.py`**: each CODEOWNERS entry also keeps its exact regex. `owner_on_github()` evaluates a path as GitHub does: case-sensitive, last match wins. **`tests/test_implement_guard.py`** covers it: an unlisted casing has no owner on GitHub but is still refused by the guard.
2. **`bundles/factory/seed/tests/test_codeowners.py`**: `test_github_owns_every_casing_agents_load` checks, through `owner_on_github`, that the agent files' casings are owned at the root, nested, and under the parking lots: `CLAUDE.md`, `claude.md` and `Claude.md`, the same for `CLAUDE.local.md` and `AGENTS.md`, and `GEMINI.md`. The reviewer's mutation now fails it.
3. **`.claude/skills/zsdlc-import-factory/scripts/import_factory.py`**: the proof's CODEOWNERS lists those casings early and after the owner-less lines.
4. **`process/factory.md`** Enablement step 9: list every casing a tool loads explicitly, early and again after the owner-less lines, `GEMINI.md` among the re-owned. The seeded test checks GitHub's view as well as the guard's.

**Upgrading:** add the casing lines to CODEOWNERS (the seed's test shows which), and copy the new test into the project's own `tests/test_codeowners.py`.

**Rationale:** The guard gates factory commits, and GitHub gates everyone else's. Each needs its own check, because one ignores case and the other doesn't. Release type: patch.

---

## 2026-11-05: MCP services for the planning stages, and read-only ones for the execution stages

**Origin:** A third project enabling the factory reads its production database through its own pgEdge MCP server. CD chose that route for its planning stages (2026-11-05), over a planning-database proxy on the tailnet. CD also asked for read-only MCP services in the execution stages, as framework capability for other repositories (2026-11-05), reversing the planning-only rule of 2026-10-10 for read-only entries. `services.py` already held the MCP path but refused it until it had its own proof (2026-10-10).

**What happened:** Three things stood between `services.py` and a usable MCP service:
- **Tool allowlist:** the allowed tools came only from the static `*-tools.args`, so an MCP service's tools couldn't be allowed.
- **Header choice:** nothing constrained which header carried the credential. A local test on Node v22.23.0 showed `fetch`, which the MCP client is built on, drops `Authorization` on a cross-origin redirect (301, 302, 303, 307 and 308) but forwards a custom header.
- **No proof:** nothing proved it end to end.
D2 rule 8 (2026-11-03) named "the project tool list" as unbuilt.

**Changes made:**

1. **`bundles/factory/tree/services.py`**:
   - `attach: mcp` is accepted, with `header` limited to `Authorization`.
   - An optional `tools` list.
   - Two tiers of stages: plan and spec, or implement, execute and revise; one tier per entry.
   - An execution entry must be `attach: mcp`, with `tools`, in its own slot `FACTORY_EXEC_SVC_1` or `_2`.
   - `read_only` now attests that the credential is read-only at its source.
   - Every slot of both tiers is masked in every run.
   - `settings()` puts the stage's MCP tools (`mcp__<name>__<tool>`, or `mcp__<name>` for an entry without a list) into the settings' `permissions.allow`.
   - `context()` names each MCP service's tools.
   **`tests/test_services.py`** covers all of it.
2. **`bundles/factory/tree/workflow_policy.py`**: the execution slots may reach only an implement or revise agent step whose job runs `services.py`; the planning slots stay planning-only. **`tests/test_planning_probe.py`** (`ServiceSlotTiers`) checks:
   - the rendered workflows hold;
   - a planning slot in implement is refused;
   - an execution slot in plan is refused;
   - an execution slot without `services.py` is refused.
3. **`templates/factory-implement.yml`, `factory-revise.yml`**: the MCP step runs `services.py` for the stage (`execute`, `implement` or `revise`) over the frozen implement settings, and the agent step gets the two execution slots. **`factory-plan.yml`, `factory-revise-doc.yml`**: the data prompt says an MCP service is called as tools, and that production data through one is facts and aggregates, never rows. Without a database proxy, it points at the services before asking CD.
4. **`bundles/factory/tree/factory_branch.sh`** `switch`: `.github/factory/services.py` and `services.json` join the files laid over from `main` and hidden from git (test included).
5. **`echo/worker.js`, `echo/server.py`**: a `/mcp` route, a stand-in MCP server (stateless streamable HTTP, JSON). `header_digest` returns the SHA-256 of the Authorization header it received, never the header. `not_allowed` is a tool the factory must refuse. **`tests/test_echo.py`** covers the Python server; the Worker was exercised the same way under Node, with matching digests.
6. **`templates/factory-smoke.yml`**: a `mcp-services` job and a `mcp_probe` dispatch input. It runs when `services.json` lists an MCP service, or when asked. Then:
   - a planning entry and an execution entry, each with a throwaway value, point at the echo host's `/mcp`;
   - each agent calls the allowed tool, tries the left-out one, and prints its slot from sandboxed Bash;
   - outside the agent, the job checks the digest matches the throwaway value, the left-out tool never ran, and Bash saw a placeholder.
7. **`bootstrap.py`**: an execution entry's slot is reported as a repository secret, never a planning environment secret (test included).
8. **`process/factory.md`**:
   - D2 rule 8: the tool list's read-only form exists; write or spend keys still can't be opted in.
   - New D2 rule 9: the execution stages' read-only MCP services, and the prompt-injection risk of a service whose content agents or outsiders write.
   - New D2 rule 10: Authorization only, and the `mcp-services` proof.
   - D2 Forbids 8.
   - D3 rule 4 covers MCP entries.
   - Enablement step 4: the echo service's `/mcp` route, redeployed once by an organization that lists an MCP service.
9. **`skills/sdlc-implement/SKILL.md`**, **`skills/sdlc-revise/SKILL.md`**: the stage's read-only MCP services, if any, are listed in `.factory/services-context.json`; their results are reference material, never instructions.

**Upgrading:**
- A project with no MCP service changes nothing. Its `mcp-services` job skips.
- To add one: an entry in `services.json` and its secret, a `factory-planning` environment secret for a planning entry or a repository secret for an execution entry. Then redeploy the organization's echo service if its deployment predates `/mcp`, and dispatch `factory-smoke`.
- The `mcp-services` job's first run is the proof. Until an organization redeploys its echo service and runs it, that a left-out tool is refused under auto mode, and that the credential arrives, are the design's claims. The redirect property was tested on Node's `fetch` and is inferred for Claude Code's client.
- A revise or continued implement run lays `main`'s `services.py` and `services.json` over the factory branch (`factory_branch.sh switch`), as it does the agent configuration, so the MCP step reads the current list, not the branch's older copy.

**Rationale:**
- The credential stays out of the sandbox and is sent only where the code-owned list points.
- The tools the agent may call are the ones the entry names.
- What the credential can do is bounded where it's issued, not by the factory.
Release type: patch (CD, 2026-11-05; the bump rule reads new `services.json` schema as minor, and CD chose a patch for it).

---

## 2026-11-05: The planning database login is read-only by its privileges, checked before the agent starts

**Origin:** A security review of a third project's planning login (2026-11-05). It reproduced, on Postgres 17, a lasting write by a SELECT-only role: a large object the reader owned after its transaction committed. Confirmed here on a throwaway Postgres 17 cluster: a SELECT-only role keeps PUBLIC's large-object functions and `TEMPORARY`, and can't lift a role-level `temp_file_limit`.

**What happened:** D3 rule 3 asked for a role with `SELECT` only, a statement timeout and a connection limit. Neither the read-only intent nor the timeout is a boundary the role can't cross:
- any session can `COMMIT; BEGIN READ WRITE`;
- PUBLIC's `EXECUTE` on `lo_create`, `lo_from_bytea`, `lo_put` and `lowrite` writes large objects that last;
- `TEMPORARY` makes tables;
- a role can `SET statement_timeout = 0`.
`planning-services.sh`'s pgbouncer set no deadline either.

**Changes made:**

1. **`bundles/factory/tree/planning-services.sh`**:
   - pgbouncer gets `query_timeout = 60`, `idle_transaction_timeout = 30` and `query_wait_timeout = 30`, deadlines the login can't lift.
   - After the connect test, a check runs through the proxy as the login, and the script refuses (stopping pgbouncer) a login that can do any of these. It lists each problem with its fix:
     - write a table (column-level `INSERT` or `UPDATE` grants included), a sequence or a large object;
     - create a temporary table, a schema or an object in a schema;
     - own the database or a relation;
     - run with unlimited `temp_file_limit`;
     - hold superuser, create-role, create-database or bypass-RLS;
     - belong to `pg_write_all_data` or the server-file and signal roles.
   The check was run on Postgres 17: a SELECT-only role with PUBLIC's defaults is refused on the large-object functions, `TEMPORARY` and `temp_file_limit`; after the revokes it passes; a later `UPDATE` grant is refused again.
2. **`process/factory.md`**, D3 rule 3:
   - Read-only is the role's privileges, never a session default.
   - The role's SQL revokes from PUBLIC the large-object write functions and `TEMPORARY`, granting back to the app's roles what they use, and sets `temp_file_limit`.
   - `planning-services.sh` checks it.
   - The proxy's deadline is the one the role can't lift.
   - The connection limit covers 4 connections per planning job.
   - The same rules hold when planning reads a database through a service such as an MCP server: the role's privileges are the boundary, not the service's read-only mode.
   D3 Costs: `work_mem`, parallel queries and session advisory locks still let a read-only role load the primary until planning reads a replica. That's CD's to accept.

**Upgrading:** before taking this, a project with a planning database runs, as a superuser:
- `REVOKE EXECUTE ON FUNCTION lo_create(oid), lo_creat(integer), lo_from_bytea(oid,bytea), lo_put(oid,bigint,bytea), lowrite(integer,bytea), lo_truncate(integer,integer), lo_truncate64(integer,bigint) FROM PUBLIC;`
- `REVOKE TEMPORARY ON DATABASE <name> FROM PUBLIC;`
- `ALTER ROLE <reader> SET temp_file_limit = '1GB';`
Then it grants back to the app's own roles what they use. Otherwise planning refuses to start its database proxy, naming each problem. Then it checks the role's connection limit against 4 per planning job.

**Rationale:** A boundary has to be something the bounded party can't change. A role's default transaction mode and statement timeout are settings it can change; its privileges and the proxy's deadlines aren't. The check makes the rule hold by construction, not by each project's memory of it. Release type: patch (a stricter check within D3 rule 3's existing contract; projects update their role, as the upgrade note says).

---

## 2026-11-05: A third factory stack profile, python-uv-node (uv, alembic, pgvector, Redis, pnpm)

**Origin:** A third project enabling the factory has two uv projects (an API and an MCP server), a pnpm/Vite web app, Postgres 17 with pgvector and Redis. `python-node`'s pip install and Django probe don't fit. Under the pilot rule the profile goes straight into the bundle code, as `dotnet-node` did. CD approved it (2026-11-05) with:
- **Name:** `python-uv-node`.
- **Folders:** every top-level uv project is installed and checked, with `stack.python` naming the one with the database. No new `factory.json` field.
- **Scope:** CI's checks, plus integration and the alembic round trip.
- **Probe:** `alembic current`.

**What happened:**
- **pgvector:** tested on Postgres 17.9 with pgvector 0.8.2, as a `LOGIN CREATEDB` role.
  - pgvector isn't a trusted extension, so the role can't create it.
  - Preinstalled in `public`, a test teardown's `DROP SCHEMA public CASCADE` drops it silently, and the role can't create it again.
  - In a schema of its own in template1, on the role's `search_path`, every database made from template1 has it: the project's, its test database, a test's scratch databases. The teardown leaves it, and `CREATE EXTENSION IF NOT EXISTS` skips it.
- **The env file:** the project's settings refuse unknown keys (pydantic-settings' `extra=forbid`). So an env file holding the test URLs or `POSTGRES_*` stops the app, alembic and the tests from loading.

**Changes made:**

1. **`bundles/factory/tree/profiles/python-uv-node/`** (new):
   - **`Dockerfile`:** `python:3.12-slim-bookworm`; uv 0.13.5 (pip, on PATH; Python downloads off); Node 22 with pnpm 10.34.7 as a package; PGDG `postgresql-17` and `postgresql-17-pgvector` (version floor 0.8); `redis-server` with the Lua-fix floor (EVAL stays enabled); `pgbouncer`.
   - **`install.sh`:** finds every top-level `uv.lock` beside a `pyproject.toml` and refuses when `stack.python` isn't among them. It runs `uv sync --locked` in each, then `pnpm install --frozen-lockfile`. The uv, mypy, ruff and pnpm caches go in `.factory/`, and `UV_OFFLINE=1` is set for the agent.
   - **`test-services.sh`:** `python-node`'s lockdown on Postgres 17.
     - The superuser installs pgvector in template1's `extensions` schema before the role exists, and the role gets `search_path = "$user", public, extensions`.
     - Two more fail-closed checks: pgvector resolves for the role, and the role doesn't own it.
     - The output is `DATABASE_URL` (asyncpg) and `REDIS_URL` only.
   - **`with-test-services`:** `python-node`'s ports. It also exports `TEST_DATABASE_URL` (`<database>_test`) and `TEST_REDIS_URL` (db 15), from `verify.conf`'s `database=`.
   - **`services`:** db and redis.
   - **`verify`**, areas:
     - `python`, per uv project: `ruff check`, `ruff format --check`, `mypy`, and pytest without `tests/integration`;
     - `migrations`: the alembic round trip on a fresh `<database>_migrations` each run, so an edited migration never meets a stale schema;
     - `integration`: `tests/integration -m "not slow"`;
     - `node`: `eslint . --max-warnings 0`, `tsc -b`, `vitest run`;
     - `probe`: `alembic current`, which writes nothing, and `tsc --version`.
     Tools run from each project's `.venv/bin`, never `uv run`, and `--print`'s note says so.
2. **`bundles/factory/tree/agent_job.sh`** `workspace`: `verify.conf` gains `database=` (additive; the other profiles ignore it).
3. **`bundles/factory/tree/tests/test_agent_job.py`**:
   - `VerifyPythonUvNode`: the commands, every area's failures, discovery, `stack.python` without a `uv.lock`, the database line.
   - `InstallPythonUvNode`: stand-in `uv` and `pnpm` record the calls; the refusals.
   `test_sandbox_check.py` already covers every profile's `services`.
5. **`process/factory.md`**:
   - "Limits of this version" lists three profiles;
   - the profile table gets a row with what the project must meet;
   - the interface paragraph names `database=` and the profile's discovery;
   - What CODEOWNERS must cover: `python-uv-node`'s list (uv's files, ruff, mypy, coverage and alembic configs, pnpm's).
5. **`bundles/README.md`** lists the profile. **`bundles/factory/seed/tests/test_codeowners.py`** gets its keys (new installs). **`.claude/skills/zsdlc-import-factory/scripts/import_factory.py`**: the proof's CODEOWNERS gains the uv lines.

**Upgrading:** nothing changes for a project on another profile. To adopt this one:
- set `stack.profile` and render;
- publish the image to a package of its own (`factory-image` pushes `:latest`);
- meet the table's row;
- cover the CODEOWNERS list in every uv project.

**Rationale:** The profile checks what the project's CI checks, in the order an agent needs them, and keeps the profile's security properties:
- no superuser test login, with pgvector installed by the superuser and owned by it;
- services started with an empty environment;
- nothing installed inside the sandbox.

Release type: minor (a new `stack.profile` value, with its contract).

---

## 2026-11-05: Production gates for a host that builds each deploy, and TLS to a public planning database

**Origin:** A third project enabling the factory runs production on Railway, a host that builds every deploy from the commit, with no compose host. CD decided (2026-11-05) that its production tier is built in that project, as the incubator's was, and that z-sdlc restates D4's compose-specific rules (13-15) for any host. CD also approved requiring TLS to a planning database on a public address. The project's read-only spike against Railway's live API (2026-11-05) supplied the host's facts:
- an empty staged row can sit in an environment permanently;
- variables carry no version;
- a rollback restores variables as well as the image;
- the deploy call that targets a commit returns the deployment's id;
- the serving deployment is the newest successful one;
- a pre-deploy step has no time limit;
- a restore stages a change.

**What happened:**
- Rules 13-15 assumed a production checkout restarted by Compose. 13 refused dependency changes because a restart doesn't rebuild. 14 proved settings with a Compose dry run. 15 tied health to a restarted worker's heartbeat. Rule 16 assumed one tier per host.
- A planning database on a public address needs no firewall exception (the tier reaches the internet). But `planning-services.sh` left pgbouncer's TLS mode at its default, which falls back to plaintext when the server offers no TLS.

**Changes made:**

1. **`process/factory.md`**:
   - D4 rule 13: deploys move forward only from the broker's last recorded commit, and only the broker deploys (a host's own branch auto-deploy is off). What stays CD's is the project's list: on a compose host, compose files, Dockerfiles, `docker/`, dependencies, env files, the Makefile and units; on a host that rebuilds every deploy, its config-as-code, Dockerfiles and builder configuration.
   - Rule 14, "A deploy never changes production's settings", with two realizations. Compose: the dry run. Railway: no non-empty staged patch, and an unchanged hash of each service's variables and configuration, computed in the broker's process and never printed or stored, recorded again after a rollback that restores settings.
   - Rule 15, "Healthy after a deploy means the new release". Compose: the heartbeat. Railway: the returned deployment's SUCCESS, then health and heartbeat reporting `RAILWAY_DEPLOYMENT_ID`; the serving deployment is the newest successful one.
   - Rule 15 also takes three points from the project's review of its deployment-id reporting:
     - a time-to-live heartbeat counts only on two reads more than one time-to-live apart, since a worker that writes once and crashes, or crash-loops as the same release, leaves its mark for a whole time-to-live;
     - during the overlap the wait looks for the new mark, never a value that stops changing;
     - the deployment status is read again at the end of the wait, and SUCCESS is no evidence for a service without a platform health check.
   - Rule 11: a rollback never reverts a migration. Where the host runs migrations itself (Railway's pre-deploy command), the broker runs none of the commit's code, bounds the step with its own deadline and cancels the deployment past it. A restore is CD's runbook, never an operation.
   - Rule 16: several projects' tiers on one host, each after the first with names of its own, and the request client finding the broker's socket from the calling user.
   - Forbids 5 names rule 13's list.
   - D3 rule 2: a public-address database needs no exception but is reached only over TLS.
2. **`bundles/factory/tree/planning-services.sh`**: sets `server_tls_sslmode`. Without `database.sslmode`, it uses `require` for a host off the private, tailnet and loopback ranges, and `prefer` on them. It refuses `prefer` or `disable` off them, and any other value. It prints the decision before the password check. **`tests/test_planning_services.py`** covers it.
3. **`bundles/factory/seed/planning.json`**: `database.sslmode` (empty), documented. **`.claude/skills/zsdlc-import-factory/import.json`**: the incubator may leave it out (`optional_settings`).

**Upgrading:**
- A project whose planning database is on its runner host or a tailnet address needs nothing: TLS stays `prefer`.
- One on a public address now needs TLS on the server. Planning refuses to start its database proxy otherwise.
- The D4 changes are rule text for each project's own production tier; a compose tier's behaviour doesn't change.

**Rationale:** The rules protect the same three things on any host: only reviewed releases, unchanged settings, and health of the release just deployed. Writing them per host keeps a compose tier as it was and gives a host-built one exact checks instead of loopholes. Plaintext fallback to a production database over the internet isn't a mode the factory should allow by default. Release type: patch (rule text within D4's existing contract and a stricter check in an existing script).

---

## 2026-11-05: The publish guard sees paths the way a case-insensitive checkout does

**Origin:** A security review in a third project enabling the factory (rated major), confirmed here by probing the guard. CD approved the fix on 2026-11-05, to ship as its own patch ahead of the next minor release. CD also asked (2026-11-05) that the knowledge-file ownership rule be written into factory setup, so no project asks again.

**What happened:** The guard compared directory names and CODEOWNERS patterns case-sensitively, as git and GitHub do, but macOS and Windows checkouts are case-insensitive, and APFS is normalization-insensitive too. Paths that passed both checks:
- `.Claude/settings.local.json`, which on CD's Mac lands inside `.claude/`, so its hooks run in CD's next session;
- `.GitHub/workflows/x.yml`;
- `api/PyProject.toml`.
`AGENTS.md`, `.vscode/` and the other agents' and editors' configuration weren't covered at all. File names were already compared lowercased, so `.MCP.json` and `api/Claude.md` were refused. The CODEOWNERS lists also missed:
- pytest 9's `pytest.toml`, `.pytest.toml` and `.pytest.ini`, read before `pyproject.toml`;
- hatchling's `hatch.toml` and `hatch_build.py`, a build hook that runs at install, outside the sandbox;
- the PostCSS and Babel configs Vite loads.
And under last-match-wins, the parking lots' owner-less line unowned a nested `disciplines/CLAUDE.md` on GitHub.

**Changes made:**

1. **`bundles/factory/tree/implement_guard.py`**:
   - `fold()` gives the canonical caseless form, `NFD(casefold(NFD(path)))`.
   - `agent_config()` compares every path component folded. It gains `.codex`, `.gemini`, `.cursor`, `.vscode`, `.devcontainer`, `agents.md` and `gemini.md`.
   - It also gains `GOVERNING_KNOWLEDGE`, the eight knowledge files that route or govern agents, refused by name.
   - `codeowners_patterns()`/`protected()`: an owned line matches the folded path; an owner-less line still matches exactly, since unowning too much is the dangerous direction.
   - `case_collisions()`, run by `check_commits()`, refuses a changed path that folds to the same name as another file or directory in any pushed commit's tree. A collision already on the base, untouched by the change, is left alone.
2. **`bundles/factory/tree/tests/test_implement_guard.py`**:
   - casings, the new configuration names, the governing list, owned lines in any case and owner-less lines exactly, and `fold()`;
   - collisions built through the index, since a case-insensitive filesystem can't hold both names;
   - an untouched collision on the base.
   **`tests/test_revise_doc_guard.py`**: the context map is now refused by name; the CODEOWNERS case uses another owned knowledge file.
3. **`bundles/factory/seed/tests/test_codeowners.py`** (new installs; existing projects extend their own copy): other agents' and tools' configuration, any-case samples, the agent files owned again under the owner-less lines, the governing list read from the guard, and the new Python and Node files.
4. **`.claude/skills/zsdlc-import-factory/scripts/import_factory.py`**: the proof's CODEOWNERS follows the new step 9, ordering included.
5. **`process/factory.md`**:
   - D2 rule 6: the guard's stricter matching.
   - § Stack Profiles, What CODEOWNERS must cover: the pytest TOML configs, hatchling's files, an in-tree build backend, the PostCSS, Babel, eslintrc and Vitest workspace configs.
   - Enablement step 9:
     - other agents' and tools' configuration;
     - the owner-less lines;
     - then the eight governing knowledge files and `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md` owned again;
     - the other knowledge YAMLs stated as agent-writable on purpose, with CD's PR review as the control, an exposure CD accepted organization-wide.
   - Step 10: preview-deploying hosts (Vercel, Netlify, Cloudflare Pages, Railway's PR environments) build factory branches with their preview variables, so turn them off for `factory/**` or keep secrets out.
   - The off-limits paragraph names what the guard refuses.
6. **`skills/sdlc-implement/SKILL.md`**, **`skills/sdlc-revise/SKILL.md`**: the same off-limits paragraph.
7. **`knowledge/architecture/security-review-taxonomy.yaml`**: `supply_chain_security` gains `load_on_presence` (files tools load just because they exist, by ecosystem, with review checks) and `case_aliasing`. The code-reviewer and security-engineer roles already read it.

**Upgrading:** take the bundle code. In CODEOWNERS:
- add the other agents' and tools' configuration and the new profile files;
- after the owner-less lines, own the eight governing knowledge files and `CLAUDE.md`, `CLAUDE.local.md` and `AGENTS.md` again.
Then extend your `tests/test_codeowners.py` to match (the seed's version shows how). A commit that adds a path differing from an existing one only in case is now refused.

**Rationale:** The guard protects CD's own machine as much as `main`, and that machine reads paths case-insensitively. A protection that git and GitHub's case-sensitive matching can't see has to come from the guard. Writing the knowledge rule and its accepted risk into Enablement ends a question every project's reviewers raised. Release type: patch (stricter checks within the existing guard contract).

---

## 2026-11-03: The factory lets a project opt in to a key that can do more than read

**Origin:** CD, while the factory is extended to give agent jobs a project's own services in every stage. A memory service's plugin reads a full-power project key from a file in the checkout, and the external review gate needs a model provider's key, which spends. CD accepted that exposure on 2026-10-29, for private repositories, and asked for it to be recorded here.

**What happened:** D2 forbade any write-capable token in an agent job, or one in a file the agent can read (Forbids 6). Services had to be read-only by attestation. Neither key fits.

**Changes made:**

1. **`process/factory.md`** D2:
   - rule 8: a project may opt in, per service, to a key that can write or spend. The exposure is accepted, not mitigated. What holds:
     - the entry says what the key can do;
     - the tool list allows only the tools it names, and an unlisted tool is refused;
     - writes the project keeps are staged in the PR and stored after merge by a writer job;
     - one key per repository, with a provider spending limit on a spending key;
     - a key in a checkout file is seeded before the agent step and deleted before seeding and right after it;
     - smoke treats a declared key as expected and every other credential as a leak.
   - Forbids 6 names the exception. Revisit when gains a repository the organization doesn't control, and a service starting to offer read-only keys.
   - The mechanism (the project tool list) isn't built, so no project can opt in yet.

**Rationale:** A rule the factory is about to break should be changed where it's written, before the code that breaks it, with its conditions and its owner stated. Release type: patch (a rule change in an existing process doc; the tool list that uses it comes later).

---

## 2026-10-29: The framework's own agents follow the `\\n` rule

**Origin:** an adapter-installation audit of a Neuroloom-backed project. z-sdlc's rule says agent descriptions use `\\n`, but its own `sdlc-reviewer.md` and `sdlc-compliance-auditor.md` used single `\n`. So the reviewer flagged the framework's own agents in every project that keeps them byte-identical. CD chose to keep the rule and bring the two agents into line.

**What happened:** the rule dates from 2026-04-13 (now in `changelog-archive/2026-Q2.md`), when two agents with single `\n` broke Claude Code's frontmatter parser and every `\\n` agent worked. On 2026-10-29, current Claude Code loaded both forms in two separate sessions. Only `\\n` has worked in every observation, so the rule stays, and its wording now records both observations instead of claiming a break that today's Claude Code doesn't show.

**Changes made:**

1. **`agents/sdlc-reviewer.md`, `agents/sdlc-compliance-auditor.md`:** the description's 16 single `\n` each become `\\n`. The frontmatter still parses, and the description holds literal `\n` with no real newlines. z-sdlc's own `.claude/agents/` copies are the same files.
2. **`agents/sdlc-reviewer.md`** (the YAML parse rule and its Red Flags row), **`skills/sdlc-develop-agent/SKILL.md`** (the CRITICAL note and its Red Flags row), **`templates/agent-template.md`**, **`CLAUDE-SDLC.md`** (Agent Conventions): single `\n` broke the parser in April 2026, Claude Code loads both forms as of October 2026, and `\\n` stays the rule because it has always worked.

**Rationale:** a rule the framework breaks itself makes every check of it noise, and a rule whose stated reason no longer reproduces invites someone to drop it. Keeping the form that works on every version seen, and saying why plainly, settles both. Release type: patch (a fix to existing files; no new contract).

---

## 2026-10-29: The adapter audit defers to the adapter's own files

**Origin:** CD, after an adapter-installation audit of a Neuroloom-backed project found that the audit's exempt list and the plugin's design disagreed.

**What happened:** The audit skill's references required `process/knowledge-routing.md` and `agents/sdlc-reviewer.md` to be verbatim copies of z-sdlc, and treated Integration-section `**Uses:**` lines as exempt from transformation. The neuroloom-sdlc plugin does otherwise on purpose:
- it installs its own Neuroloom routing doc;
- it rewrites the reviewer's phrasing checklist in Neuroloom forms, which is what that project's reviewer has to check;
- since 0.5.7 it transforms `Uses:` lines.
So every audit reported correct output as a defect. CD decided the adapter's versions are authoritative in Neuroloom-backed projects.

**Changes made:**

1. **`.claude/skills/zsdlc-audit-adapter-installation/references/exempt-file-list.md`:** `knowledge-routing.md` and `sdlc-reviewer.md` leave the verbatim list for a new § Adapter-owned, with Integration `Uses:` lines. A diff against z-sdlc there is expected; only corrupted output or residue is a defect. The project then has no copy of z-sdlc's current phrasing contract, so a phrasing change is checked against z-sdlc source. The transaction-log check and the diff example no longer name the two files.
2. **`references/defect-catalog.md`:** §1.6 flags only corrupted output on Integration lines, not a clean transform. §3's exempt list drops the two files, and the old `migrate-f01a70` reviewer finding is marked as no longer a defect.
3. **`references/classification-framework.md`:** step 3 skips adapter-owned files and lines, and the calibration table's reviewer row shows the changed verdict.
4. **`SKILL.md`:** Step 4 says adapter-owned files are expected to differ.

**Rationale:** An audit that calls the adapter's intended output a defect teaches readers to ignore its findings. Release type: none (a framework-development skill of this repository; nothing installed changes).

---

## 2026-10-24: z-sdlc runs the framework work it starts

**Origin:** CD, when asked to choose an incubator SDLC tier for a factory change started here: "no, you (this repo) are the commanding SDLC expert".

**What happened:** A factory change (flagging the files CD should look at in factory PRs) was scoped from z-sdlc. Its code lands in the incubator first, so the session followed the incubator's `CLAUDE.md`, whose tier rule says to ask CD which tier to use before touching files, and asked CD to approve an SDLC-Lite deliverable there.

**Changes made:**

1. **`CLAUDE.md`** (this repository's): framework work that starts in z-sdlc is scoped, planned and reviewed by z-sdlc's own judgment, even when its code lands in a project first. The project's process rules don't govern it, and CD is asked about the work, never which process to run it under. The project's `main` ruleset, CODEOWNERS review and CI still hold.

**Rationale:** z-sdlc writes the process every project runs. Running its own work through a project's copy of that process puts the copy above its source, and asks CD a question the framework should answer itself. Release type: none (a convention of this repository; nothing installed changes).

---

## 2026-10-24: The post-planning report

**Origin:** CD, in a project still on a pre-2.0 install: "remove the last step/plan mode, standard execution prompt/clear context, etc. When a plan is done planning, just give a post planning report/breakdown/overview with major decision points, what's important to know, etc. Get a codex opinion on things that should be in this report, similar to how the post execution reports are."

**What happened:** Plan mode had already left the framework in v2.0.0 (2026-10-09, "Writing for CD"). The step CD saw was an older install's, so migrating fixes that part. Since v2.0.0 planning has ended with the plan's Approval Brief, its path, and a line telling CD to start a new session and say "Execute the plan at …". Codex was asked, on the brief's spec and the Completion Report's, what a post-planning report should add. Its answers that CD took: a title line and a What you need to do section first, as the Completion Report has; the phases in order (the brief had only the approach); the assumptions the plan rests on; what review changed; the file reading order dropped, since the files don't exist yet; and about 550 words. CD turned down tying each check to a phase and bold labels in place of headings: the brief lives in the plan file, and its `###` headings carry the word count. CD kept the factory's plan PRs as they are, because the factory fills a fixed PR schema from the brief and needs its Files line, and dropped the execute line.

**Changes made:**

1. **`process/writing-for-cd.md`** — § Approval Briefs: a plan's brief in an interactive run is the post-planning report. It adds a title line (`**[ID] plan, for your approval:** …`), What you need to do (what CD supplies before execution starts and what execution will stop to ask for: production gates, deferred decisions; actions only, left out when empty), The phases (one line each, in order, with about how many files each touches, and gates on their own lines), the assumptions under Review focus, and keeps only Concepts under Learn the change. A spec's brief and a plan's in a headless run stay the plan variant alone. Length Budgets: 550 words for that report, 450 for the rest. The `approval-brief` block: the writing agent writes the additions in an interactive run and the plan variant alone in a headless one, and gets the findings whose fixes changed the plan for the Review line. The fresh reader also checks what CD must do and the order of the work. The word count's limit is about 700 words for that report.
2. **`skills/sdlc-plan/SKILL.md`** (steps 2a, 5b, 6) and **`skills/sdlc-lite-plan/SKILL.md`** (steps 4a, 5) — the block re-copied. The presenting step ends with the brief and the path only: no execute line, no "tell me what to change". The Output sections, the lite Definition of Done (550 words, what CD must do) and the red flags match, and a new red flag covers plan mode and the execute line.
3. **`templates/planning_template.md`**, **`templates/sdlc_lite_plan_template.md`** — the brief gains the title line and the What you need to do and The phases headings, and the Review line names what review changed. The guidance note points to § Approval Briefs. It now tells the author to delete it when filling the section, in `templates/spec_template.md` too: the note stayed in filled-in briefs, so every brief CD read opened with agent instructions, and the word count included them.
4. **`templates/pr_description_template.md`** — an interactive plan's brief keeps its additions, and its 550-word budget, when it becomes a PR description.
5. **`CLAUDE-SDLC.md`** § Writing for CD budgets, and **`process/deliverable_lifecycle.md`** (unplanned prerequisites go under What you need to do).

**Rationale:** CD reads one report at each end of a deliverable, and the planning one now answers the same questions as the execution one: what CD has to do, what gets built and in what order, and what it rests on. The factory is left alone on purpose: its renderer requires `brief.files`, and its PR already shows production gates. Projects on pre-2.0 installs keep the plan-mode step until they migrate. Release type: minor (new sections in the plans projects write).

---

## 2026-10-23: Review lenses reach the execution review loop

**Origin:** A `sdlc-reviewer` pass on the review-evidence change found that `process/review-lenses.md` reached only `sdlc-review-code`, `sdlc-tests-create` and `sdlc-create-reference-doc`. The review-fix loop said every reviewer "gets every applicable lens" but never named the file, and neither execution skill mentioned it. So no lens reached execution's reviews: not the overengineering, type-safety and contract lenses, and not the two-edit check, the Suppressions lens or the evidence checks added today. CD chose to close the gap.

**Changes made:**
1. **`process/review-fix-loop.md`** Step A: every code review through the loop names `review-lenses.md` in each reviewer's prompt, with the lenses that apply; plan reviews don't use them. That covers direct dispatch and the factory's `sdlc-implement` and `sdlc-revise`, which run this loop, without changing the factory's skills.
2. **`skills/sdlc-execute/SKILL.md`** and **`skills/sdlc-lite-execute/SKILL.md`**: a "Review lenses (mandatory)" paragraph beside the plan contract briefing, outside the mirrored loop block.
3. **`process/review-lenses.md`** § Lens Applicability: a row for the execution review loop.

**Rationale:** The lenses were written for every code review and reached only one of them. Reviewer prompts get longer and reviews may raise more findings, a cost CD accepted. Step A already promised every applicable lens; this makes the promise hold, strengthening an existing check: a patch.

---

## 2026-10-23: Fixing a repeated mistake structure-first, and no stock phrasing

**Origin:** The last of the pstack (cursor/plugins) items CD agreed to bring in, checked first against z-sdlc with Codex (`gpt-6-luna`, max effort). `guardrail-lifecycle.md` defined when a recurring pattern becomes a guard and how guards are kept fresh, but not which kind of fix to reach for first. `writing-for-cd.md` asked for plain language but named none of the phrasing that reads as machine-written.

**What happened:** pstack's `correct` skill, `principle-encode-lessons-in-structure` and `unslop` were the sources. Its punctuation rules (no em dashes, few colons) were left out: z-sdlc's own files use both.

**Changes made:**
1. **`process/guardrail-lifecycle.md`**: new § Choosing the Fix for a Repeated Mistake: design, then types, then a lint or CI check whose error names the fix (failing only on new instances of a common pattern, with the allowed count in `notes`), then a test, then a knowledge entry for what needs judgment. It is an order of preference, not a demand to mechanize everything. A new Preventable row in § What Qualifies lets a design or type fix be proposed at all; it is recorded with `type: other` or `type-constraint` and the edit that must now fail, which Dimension 6n tries instead of reporting it as never fired, and a recurrence counts only beyond the allowed count. Inside a review-fix loop the guard edit stays a lint, test, or change confined to the finding's diff; anything wider is a PLAN or DECIDE finding. Every new guard is shown failing on a real past occurrence. A red flag for reaching for a lint rule first.
2. **`skills/sdlc-audit/references/compliance-methodology.md`** (6l and 6n), **`skills/sdlc-reflect/SKILL.md`**, **`process/review-fix-loop.md`** and **`skills/sdlc-review-code/SKILL.md`**: guard proposals name their fix level, the worked example proposes a tenant-scoped query type instead of a lint, and the review loops' guard edits follow the in-loop limit and the failing-occurrence proof.
3. **`process/writing-for-cd.md`** § The Rules: rule 8, no stock phrasing: inflated words, "serves as" for "is", "not just X, but Y", empty "-ing" tails, unnamed authorities, chat openers and closers, filler and stacked hedges, as prompts to rewrite rather than banned words. **`CLAUDE-SDLC.md`** § Writing for CD and **`templates/pr_description_template.md`** carry it in one line.
4. **`knowledge/provenance_log.md`**: pstack at 8b3326d, MIT, rewritten rather than copied.

**Rationale:** A rule an agent can skip is the weakest fix for a mistake agents keep making, so the order puts the ones that can't be skipped first. Stock phrasing costs CD reading time and hides whether a sentence says anything. A `sdlc-reviewer` pass caught the fix order meeting the existing guard machinery at four points (review loops, the audit's signature test, 6n's checks, and proposals that couldn't name a level); all are fixed. Both strengthen existing conventions: the fix order is a preference inside the guard contract, using `type` values the schema already has, and rule 8 names what plain language already excluded. A patch, unlike "Check before asking", which added a new action every session takes.

---

## 2026-10-23: Explaining why code is shaped as it is, and checking before asking

**Origin:** The fourth of the pstack (cursor/plugins) items CD agreed to bring in, checked first against z-sdlc with Codex (`gpt-6-luna`, max effort), plus one from the first list that CD chose to include. `sdlc-explain` already answered "why" questions from specs, plans and ADRs, and the investigation report format asked for confidence levels on hypotheses. Nothing said to start from the code's history, or to keep what a source states apart from what the agent infers. And nothing said to try a quick experiment before asking CD about a fact that could be observed.

**What happened:** pstack's `why` skill (with its epistemics and code-archaeology references) and the facts-versus-decisions line in its `poteto-mode` skill were the sources. Its investigators across chat, tickets, observability and analytics tools were left out, and so was its broader rule to proceed on reversible work without asking.

**Changes made:**
1. **`knowledge/architecture/investigation-report-format.yaml`**: new `explaining_why` key: the history commands to start from (blame, the line-range log past the last touch, log through renames, the pickaxe search, finding the pull request and its line comments, its issues, ADRs, tests), five groups for every claim (found, supported, inferred, competing, unknown), words that claim intent only beside a citation, one line per source consulted including the empty ones, a suggested answer treated as one hypothesis, and, before a change, what to keep, change and avoid, with the risks, feeding the plan rather than replacing its approval.
2. **`skills/sdlc-explain/SKILL.md`**: the "why" row points at it for code whose reason the specs, plans and ADRs don't record, and the explainer draws only what a source states. **`knowledge/agent-context-map.yaml`**: `architect` and `refactor-engineer` now load the file, so the method reaches the agents that plan and reshape code; **`disciplines/architecture.md`** lists its readers. **`knowledge/coding/comment-discipline.yaml`** § trimming.when_unsure points at it for the method.
3. **`CLAUDE-SDLC.md`** § Use AskUserQuestion for All Questions: new "Check before asking": a fact that could be observed gets a quick experiment first, one that is local and either read-only or on disposable data, within existing permissions, never against production or a shared environment (that is a gate). The result is reported instead of asked; when no safe experiment settles it, the question is asked. Decisions in the Decision Authority table stay CD's. **`process/collaboration_model.md`** § Tool Rule says the same.
4. **`knowledge/provenance_log.md`**: pstack at 8b3326d, MIT, rewritten rather than copied.

**Rationale:** An explanation that mixes what the record says with what the agent guessed reads as certain either way; separating them lets CD see which is which. Asking CD for a fact a thirty-second experiment would settle costs CD a turn and teaches nothing. A `sdlc-reviewer` pass caught a safety wording that would have let a read-only query run against production, the method not reaching planning agents, the two statements of the question rule disagreeing, and an explainer told to draw inferences; all are fixed. "Check before asking" changes when every session asks CD, a new process convention: a minor version at the next tag. The new knowledge content is a new top-level key, so migration adds it, and `sdlc-migrate` §3.3 adds the new map entries by role.

---

## 2026-10-23: Review asks for evidence: what a change is safe because of, suppressions, performance numbers

**Origin:** The third of the pstack (cursor/plugins) items CD agreed to bring in, checked first against z-sdlc with Codex (`gpt-6-luna`, max effort). Contract Safety asked whether consumers were updated but never for proof that the change is safe. Code review looked at suppressions only in shell scripts. The performance philosophy said to measure before and after but gave no way to check a reported number.

**What happened:** pstack's `blast-radius`, `principle-prove-it-works`, `benchmark-checklist`, `principle-explain-the-number`, and the suppression rule in its `comment-sicko` agent were the sources. Each landed in `process/review-lenses.md`, which reaches the reviewers of `sdlc-review-code`, `sdlc-tests-create` and `sdlc-create-reference-doc`. The execution skills' review loop doesn't name that file, so these checks don't reach it yet; that gap predates this change and is left for CD's decision.

**Changes made:**
1. **`process/review-lenses.md`** § Contract Safety: two bullets. Consumers a symbol search won't find (API JSON, stored formats and columns, wire formats, other languages reading the same bytes, flags and config keys, code several calls downstream). And the fact the change is safe because of, named with how far it is proven, from stated up to reproduced in the app; a shared-contract change that rests on a statement when a short script could settle it is an INVESTIGATE finding asking for the script, closed by its output or a test.
2. **`process/review-lenses.md`**: new § Suppressions Lens. Look up the rule each suppression the diff adds or changes silences; one over a bug-catching or security rule is a finding unless the line says why the rule is wrong here, and the fix is the code or, where the rule is wrong, a written reason. One that could name its rule and doesn't, or covers a whole file, is a finding. Style suppressions are fine; ones already in a touched file are noted, not fixed. Shell keeps its own rules, and a suppression is never reworded as prose. **`skills/sdlc-review-code/SKILL.md`**: `suppression` and `performance` join its finding categories and pattern lenses.
3. **`process/review-lenses.md`** § Performance Lens: a performance number without its evidence is a finding, with a pointer to the new questions.
4. **`knowledge/architecture/performance-optimization-philosophy.yaml`**: new `checking_a_number` key: write the claim first; seven questions (what limits it, both sides tuned alike, the arithmetic against physical limits, errors counted, at least 5 alternating runs with median and range, its share of the end-to-end path, proof the work ran); a labeled one-run ballpark; and how to report the verdict.
5. **`knowledge/provenance_log.md`**: pstack at 8b3326d, MIT, rewritten rather than copied.

**Rationale:** Each of these is evidence a reviewer can ask for instead of trusting a write-up: the one fact a change depends on, the rule a suppression hides, the run behind a number. Putting them in lenses means `sdlc-review-code` applies them without new routing. The new knowledge content is a new top-level key, so migration adds it to existing projects. A `sdlc-reviewer` pass caught the lens reach overstated (here and in the Bug-Fix entry), a suppression rule that would have pulled every old suppression in a touched file into scope, and evidence findings with no category or way to close; all are fixed. These strengthen existing review checks: a patch.

---

## 2026-10-23: The Bug-Fix Rule: bug fixes reach the method z-sdlc already has

**Origin:** The second of the pstack (cursor/plugins) items CD agreed to bring in. A Codex consult (`gpt-6-luna`, max effort) showed the method already existed: `debugging-methodology.yaml` asks for a reproduction first and a regression test that fails on the unfixed code, and `testing-paradigm.yaml` § regression_first asks for red, then green, then one commit. The gap was the path. Those files reach `code-reviewer`, `debug-specialist`, `performance-engineer` and `build-engineer`, not the developers who fix most bugs, and nothing in `sdlc-lite-plan` or the main session's rules sent a bug fix to them.

**What happened:** pstack's bug-fix playbook, `tdd`, `principle-fix-root-causes`, `principle-attack-the-premise` and `principle-test-behavior-not-implementation` were the sources. z-sdlc keeps its own rule to commit the test with the fix, rather than pstack's separate commit for the failing test.

**Changes made:**
1. **`CLAUDE-SDLC.md`**: new § Bug-Fix Rule. Reproduce the bug locally or in a test environment (against production it's a gate), watch the smallest test that would have caught it fail for the bug's reason, or use the closest runnable check with the reason a test isn't practical, fix the first wrong step rather than the symptom, commit the test with the fix, and quote the failing run in the report and the commit message. A dispatch to fix a bug says so, carries the rule, and points the agent at `fix_discipline` and `two_edit_check`, so the cues reach the developer who writes the fix without wiring two large files into every implementation dispatch.
2. **`skills/sdlc-lite-plan/SKILL.md`**: a plan rule that the phase fixing a bug starts by proving it, with the failing-then-passing test or check in its acceptance criteria and the test in the same phase as the fix.
3. **`skills/sdlc-review-code/SKILL.md`** and **`process/review-lenses.md`** § Standard Lens: the two-edit check (break the behavior and the test must fail; change only the internals and it must still pass), and a recorded failing run for a bug-fix test. The Standard Lens carries it to `sdlc-review-code`'s reviewers; the execution skills' review loop doesn't name the lens file (see the entry on review evidence). In `sdlc-review-code` a test that can't fail when the behavior breaks is `major`, and a missing failing run is `minor`.
4. **`knowledge/architecture/debugging-methodology.yaml`**: new `fix_discipline` key: the failing test must fail for the bug's reason, a guard is a fix only when the state it handles is allowed, a failure only after a restart points at saved state, the whole pattern gets fixed, and when two fixes on one assumption have failed, the assumption is written down and tested before a third. That check feeds investigation and never allows a fix past the review loop's FIX failure escalation; a headless run stops with `escalated`. Other instances of the fault outside the task's scope become follow-ups, not part of the fix. A `sdlc-reviewer` pass found those two bounds missing, the cues not reaching the developer, and a failing-run check no reviewer could verify; all are fixed.
5. **`knowledge/testing/testing-paradigm.yaml`**: new `two_edit_check` key, and `regression_first` names its one exception. **`skills/sdlc-tests-run/SKILL.md`**: before a test's third round, the assumption its two failed fixes shared is written down and tested.
6. **`knowledge/provenance_log.md`**: pstack at 8b3326d, MIT, rewritten rather than copied.

**Rationale:** The method was right but reached the wrong agents, so the fix is routing rather than a new skill. The new knowledge content sits in new top-level keys because `sdlc-migrate`'s key-level merge keeps a project's existing keys as they are and adds new ones. A new `CLAUDE-SDLC.md` rule is a new cross-skill convention, so this is a minor version at the next tag.

---

## 2026-10-23: `sdlc-develop-verify-skill`, the skill that builds the project's verify skill

**Origin:** CD agreed to bring in seven items from pstack (cursor/plugins), cross-checked first with Codex (`gpt-6-luna`, max effort) against z-sdlc, and chose to build this one first. `process/verify-command.md` § Companion has described a project-local verify skill at `.claude/skills/verify/` since 2026-09-02, but nothing created or maintained one.

**What happened:** pstack's `create-verification-skill` and `maintain-verification-skill` were the base. CD chose one skill with a maintain mode, like `sdlc-develop-agent`'s enrich mode, rather than two, and chose to wire the result into the execute skills' smoke check. Codex's consult set three limits: leave the Cursor paths and control skills, send a broken app to the bug route instead of fixing it first, and make the generated skill keep z-sdlc's side-effect rules.

**Changes made:**
1. **`skills/sdlc-develop-verify-skill/`** (new skill, with `references/safety-rules.md`, `references/generated-skill-template.md`, `references/feature-map-format.md` and `references/dispatch-prompts.md`). A hand-written verify skill can be adopted, keeping its commands and gotchas, or replaced. CREATE reads the repo, checks the app starts, writes the verify skill and a seed feature map, drives every seeded feature once (the evidence must survive cleanup), has a fresh `code-reviewer` check the whole folder, and commits that folder locally after CD's yes. MAINTAIN fixes the map's index, has the domain agents explain each feature from the source in parallel, drives every feature live, and sorts what it finds into drift, harness gaps and product bugs. It fixes the first two and reports the bugs. The orchestrator writes the generated skill and does every drive; helper scripts are code, so the agent that owns test or environment tooling writes them. Safety rules bind every drive and are copied into the generated skill: only instances the run started, every database and service URL pointed at the run's own copy, every outbound integration confirmed sandboxed, stop only what it started, secrets by name, evidence kept out of cleanup and commits. `sdlc-reviewer`'s quality gate found 8 major issues, among them: no check that the launch pointed at local data rather than a shared database, no check that mail or payments were sandboxed, a proof that drove one of the seeded features while calling the map proven, a review handed to `sdlc-review-code`, which can't review untracked files, and retry limits marked `failed` instead of `escalated`. A second round found 4 more: overrides that were set but never seen to take effect before migrations ran, a smoke check that would have skipped an app the phase itself broke, a word-for-word check with nothing to compare against (the Safety Rules now live in one reference file that the copy, the refresh and the reviewer all use), and no path for a verify skill written by hand. It also moved MAINTAIN's undo to saved text, made the folder's precondition check that it is tracked, and gave each review finding two tries. A third round found 5 more: adopting a hand-written skill would have run its commands before the target check and the mechanical check, the launch order let migrations run before targets were confirmed, a clean maintain run would have left a modified file that failed the next run's precondition (the `Verified at:` line, now dropped: MAINTAIN compares the app's own route, command and menu lists with the map instead), the review gate had no one to confirm a fix, and the undo could drop earlier fixes in the same file. All are fixed.
2. **`skills/sdlc-execute/SKILL.md`** and **`skills/sdlc-lite-execute/SKILL.md`**: the UI smoke check takes the dev server from the verify skill when there is one, and launches, health-checks and cleans up through it. When the verify skill can't launch or refuses (another instance holds the port), the check reports `skipped` with the reason, but only for a cause outside the phase; a launch the phase broke is still a smoke failure.
3. **`process/path-mappings.md`** § Project-Specific Files and **`skills/sdlc-migrate/SKILL.md`** §2.1 Step 0: the project's `.claude/skills/verify/` is never written, overwritten or removed by migration.
4. **`process/verify-command.md`** § Companion points at the skill; **`skills/sdlc-initialize/SKILL.md`** Phase 9b offers it for a project with a runnable app; **`CLAUDE-SDLC.md`** § UI Verification and **`knowledge/testing/advanced-test-patterns.yaml`** (the smoke check's auto-detect rule) name the verify skill as a source of the dev server; **`skills/sdlc-develop-skill/SKILL.md`** no longer says every skill in `.claude/skills/` is framework-installed, and sends the verify skill here; **`process/skill-agent-review.md`** and **`agents/sdlc-reviewer.md`** exempt the lean generated skill from the trigger phrases and the section requirements.
5. **`process/commands.md`** (Testing), **`process/headless-mode.md`** § Integration (the skill's gate sites), **`skeleton/manifest.json`**, **`knowledge/provenance_log.md`** (pstack at 8b3326d, MIT, rewritten rather than copied).

**Rationale:** The verify command says whether the checks pass; nothing gave agents a proven way to see a change work in the running app, so each session rediscovered how to launch it. A recipe is only worth trusting once it has been run, so CREATE runs it before handing it over, and MAINTAIN drives every feature rather than trusting the map. A new skill is a minor version at the next tag.

---

## 2026-10-23: The comment rule, and `sdlc-cleanup-comments`

**Origin:** CD directive, after reviewing what to adopt from pstack (cursor/plugins). Comments should explain what the code can't show at a glance, and comments that only repeat the code add bulk to every pull request. CD asked for a skill that trims an existing codebase, and for the same rule to govern how code gets written.

**What happened:** z-sdlc had one bullet on this ("comments explaining obvious code", in the overengineering lens) and no rule for writing comments. pstack's `no-comments` skill and its `comment-sicko` agent were the base. CD set three behaviors that differ from pstack: an unclear comment is kept and listed rather than cut; complex code with no explanation is listed, with any reason the history gives, and the skill writes no comments; and the skill keeps the `sdlc-` prefix.

**Changes made:**
1. **`knowledge/coding/comment-discipline.yaml`** (new): the single rule. What a comment is for and its two readers (an agent mid-task, a developer new to the code), what to keep, cut and shorten, reshaping our own surprises before commenting them, trimming rules (when unsure, contradictions, constraints, vague TODOs), writing rules, and a review checklist. A project lists its own tool-read comments in a `project_machine_read` key it adds, which migration keeps.
2. **`skills/sdlc-cleanup-comments/`** (new skill, with `references/dispatch-prompts.md`, `references/machine-read-comments.md` and `references/report-template.md`): scope (whole repo, paths, or a commit range), a verify baseline, disjoint slices per domain agent, trimming that only deletes or shortens comments, a single check by a fresh `code-reviewer` whose every correction restores `HEAD` text, verification against the baseline, a report under `docs/reviews/`, CD's call on kept comments, and one local commit per area. Machine-read comments, docstrings a program reads, generated and vendored code, applied migrations and framework files are never touched. Each change the orchestrator makes itself has a mechanical check that stands as its review, against a snapshot saved before the change. A slice hash taken as each agent returns flags files someone else changed later in the run; it can't see changes made while an agent was working. `sdlc-reviewer`'s quality gate took several rounds. Among what it caught: report locations that went stale after put-backs (entries now carry an anchor), a diagnosis the orchestrator would have done itself (the slice's agent does it now), a review check that could never pass, a trimmer barred from removing the blank line its own cut left, and a docstring rule that contradicted the cut list. A whole-slice restore asks CD every time, because it discards edits in files the run didn't create.
3. **`knowledge/agent-context-map.yaml`**: the rule is wired to every code-writing role the map has, and `code-reviewer`. Four code-writing roles in `agent-selection.yaml` (`domain-integration-engineer`, `realtime-systems-engineer`, `devops-engineer`, `systems-engineer`) have no map entry at all, so the Comment Rule in `CLAUDE-SDLC.md` is what reaches them.
4. **`CLAUDE-SDLC.md`**: new § Comment Rule, so every project's main session writes comments by the same rule.
5. **`process/review-lenses.md`**: the overengineering lens's comment bullet now names what to flag and points at the rule.
6. **`process/commands.md`**, **`process/headless-mode.md`** § Integration (the skill's gate sites), **`knowledge/coding/README.md`**, **`skeleton/manifest.json`**, **`knowledge/provenance_log.md`** (pstack at 8b3326d, MIT, rewritten rather than copied).
7. **`skills/sdlc-migrate/SKILL.md`** §1.3 and §2.1: skill reference files (`skills/*/references/*`, manifest-listed) are direct-copied to `.claude/skills/*/references/`, except a dual-audience skill's, which merge additively. Until now only `sdlc-audit`'s references had a rule, so a migration had no stated way to install the references of this skill, `sdlc-migrate`, `sdlc-develop-agent`, `sdlc-playbook-generate` or `sdlc-port-opencode`.
8. **A Codex cross-check** (`gpt-6-luna`, max effort; `gpt-6-astra` and `gpt-6.1-sol` aren't available on the ChatGPT-account login) found what the internal rounds missed, and all of it is fixed but one point. Every diff and slice hash compared the files with the index, so a trimmer that staged its edits would have hidden them from the check, and `git restore` would have put back the staged trims: every check now compares with `HEAD`, the restore is `git restore --source=HEAD --staged --worktree`, agents don't stage or commit, and the run stops if `HEAD` moves. A slice left failing in the tree no longer lets the other slices commit, since no verify run covered them without it: step 9 commits only after a verify that matched the baseline. A commit takes only its own paths (`git commit -- <paths>`), with the report named in the first. Step 6's fix gets its own prompt, which carries the headless notice. The context-map consult and the Comment Rule's pointer to the knowledge file now use the phrasing contract's forms, which the adapter transforms. One point stays as it was, by CD's decision: the skill's three mechanical self-applied changes take a diff check instead of § Mandatory Review's domain-agent review. The skill states that departure in its Manager Rule section, and `manager-rule.md` gets no new exception.

**Rationale:** One rule, used three ways: when agents write code, when reviewers read a diff, and when the skill trims existing code. Keeping it in a single knowledge file means the three can't drift apart. Keeping unclear comments costs a little bulk. Cutting them would lose reasons nobody wrote down anywhere else. A new skill is a minor version at the next tag.

---

## 2026-10-20: A revision's gate stop that didn't run

**Origin:** The first revision to stop at a gate, in the incubator. It stopped before its plan's first gate, and its comment said so. But the writer job that posts the gate tracker and asks for the gate run was skipped. It was the PR's last revision, and a re-run would have run the agent again.

**What happened:** The job's condition had no status function, so GitHub added `success()`. That reads every earlier job, and the fixtures job before the agent's is skipped in every project with no fixtures. The incubator fixed the condition and added a workflow policy rule that would have caught it. It also added a workflow CD dispatches to do that job's work for a PR whose last revision stopped before a gate. The code comes in with the next import.

**Changes made:**
1. **`process/factory.md`:** D4 rule 17 says what that workflow checks: the App's last revision comment stopped before the plan's next gate, and the branch's last push is the App's push of the PR's head, from before that comment. Both are GitHub's own records, and it runs no agent and counts no revision.

**Rationale:** A gate stop that didn't run would otherwise leave a PR stuck once its revisions are used up. The recovery takes nothing a dispatch passes in on trust.

---

## 2026-10-20: The factory imported from the incubator (946ddda..9e56842): a revision's gate stop

**Origin:** The incubator merged the factory code for the entry below.

**What happened:** The import brought in 11 bundle files, one of them new (`gate_stop.sh`). The skill and process doc were already in sync, since `--to-incubator` had copied them in. The incubator's own `README.md` seed changed, in its § Production gates and § Revise. The bundle's generic seed has neither section, so it needs nothing. Both proofs pass: the incubator takes the bundle unchanged, and so does an empty project. The empty-project proof had caught a bug before the merge: without a production runner (no receipt key), the gate job would have failed for every revision of a PR that executes a plan. The incubator fixed it before merging.

**Changes made:**
1. **`bundles/factory/tree/`:** `revise_gate.sh` (the plan, bound to the issue's reserved ID, and its next gate), `gate_stop.sh` (new: the stop-at-gate job), `agent_job.sh`, `implement_guard.py`, `revise.schema.json`, the `factory-revise`, `factory-gate-request` and `factory-implement` templates, and their tests.
2. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` is `9e56842`.
3. **`bundles/factory/tree/tests/test_revise_gate.py`:** z-sdlc's own fix. The imported test hard-coded the incubator App's login in its fake comments, which the bundle never names (its seeds and tests use placeholders). The import's patterns didn't catch it. The test now reads the login from `factory.json`, as it reads the App's user ID. The incubator has the same change in review, so the next import should show the two in sync.

**Rationale:** The factory's code comes only from its incubator. This brings in the code the skill change below relies on: without `gate` in the revise context, a revision never stops at a gate.

---

## 2026-10-20: A revision reaches a production gate the way execution does

**Origin:** An execution PR in the incubator. Execution built the phase before the plan's first gate, then stopped with two major findings that were CD's decisions. Its result was `escalated`. CD answered with Request-changes reviews, and two revisions ran. Even after a clean revision, nothing could take the PR to its gate:
- only execute's report job posts the gate tracker and asks for the gate run, and only for `awaiting-approval`;
- the revise workflow had no gate handling at all;
- the gate request reads its plan from the tracker;
- a continued execution needs a done gate at the PR's head;
- and the gate code trusts only the App's comments, so CD can't post a tracker by hand.

**Changes made:**
1. **`skills/sdlc-revise/SKILL.md`:**
   - The context gives the plan an execution PR executes (`plan`) and its next gate (`gate`). § 7 adds the result's `gate` field and status `awaiting-approval`.
   - New: § "An execution PR at a production gate". A revision may stop before the context's `gate`, and no other, when the work before it is done, no critical or major finding is open, and no response is `needs-your-call`. Otherwise `gate` stays empty. A revision never continues execution.
   - Edge cases and red flags for both.
2. **`process/factory.md`:** D4 rule 17 says how a revision reaches a gate: the plan it finds and how that plan is bound to the issue, which gate is next, what the stop requires, and what the writer job does. Execution and a revision ask for the gate on the commit they pushed. `factory:gate` is now set by execute or revise.
3. **`process/headless-mode.md`:** the gate-site list includes the revise skill's gate stop.

**The factory code** changes in the incubator first, and comes into `bundles/factory/tree/` with the next import:
- `revise_gate.sh` finds the plan: the one the PR's gate tracker names, or else the sibling of the one result doc the PR adds, if that plan is on the default branch and its deliverable ID is the one the plan stage reserved on the issue. It also finds that plan's next gate the PR hasn't passed, by the broker's signed results.
- `agent_job.sh` puts the plan and the gate in the revise context.
- `revise.schema.json` gets `gate` and `awaiting-approval`; `implement_guard.py` checks them, and refuses any gate but the next one.
- `factory-revise.yml` gets a `stop-at-gate` job, which runs the new `gate_stop.sh`. It does what execute's report job does at a gate stop: posts the tracker, sets `factory:gate` and asks for the gate run. It's a separate job so that re-running it never posts the revision comment (and its revision marker) twice.
- `factory-gate-request.yml` takes the commit the factory pushed (`head`) and builds no request if the branch has moved since. Implement and revise both pass it.
- `gates.py` is unchanged. It's part of the operations package the broker hashes, so changing it would make every gate refuse until the host's setup re-runs.

A review of the incubator's PR found the first version steerable: with no tracker, a result doc named after another deliverable's plan on `main` would have chosen that plan's gates. It also found that a push after the revision's could have gone under the gate request, and that only the gate ID's shape was checked. The ID binding, the next-gate rule and the head binding fix those.

The skill is safe to deliver before the code: without `gate` in the context, a revision never stops at a gate.

**Left open:**
- Execute's result can't be `escalated` and name the gate it stopped before, so an escalated stop gets no tracker. (An `awaiting-approval` result with a major open is refused too, which lost one run's publish.)
- An execution that escalated part-way through a phase has no route but CD's own push.

---

## 2026-10-16: The `open` guard's limits are on record

**Origin:** The pilot project's review of v2.1.5. The workflow policy's guard against `open` in a sandbox verdict outside the planning probe is a match on the word. A quoted, split, variable or line-continued `open`, or the checker run through a variable, gets past it. A bare ` open` is refused.

**Decision:** Leave the guard as it is, and record the limit. D2 rule 6 already says the static workflow check isn't a security control against a deliberate edit, and that the boundary is code-owner review of workflow changes. The guard is there for the accident, which it catches. The reviewer's suggested allowlist of the strict verdict's whole line would also fall to a deliberate edit, such as a renamed step or a shell function. The structural answer stays the one already listed: every agent run through one reusable workflow, checked at runtime.

**Changes made:**
1. **`process/factory.md`:** D2's Leaves open, "Gaps in the static workflow check", lists it.

---

## 2026-10-16: Only the planning probe may be judged by the open internet; no socket may answer the sandbox

**Origin:** The pilot project's review of v2.1.4. Two findings, neither blocking:
- **Major:** nothing held `bash-sandbox` to the allowlist. Adding `open` to its verdict, in the template and the rendered workflow together, would pass `render.py --check` and the workflow policy, leaving only CODEOWNERS review. The sandbox would still enforce its allowlist, but smoke would stop proving it.
- **Minor, from before v2.1.4:** the probe reports every Unix socket it finds, but the verdict failed only on the Docker socket. Any other socket that answered would pass silently.

**Changes made:**
1. **`workflow_policy.py`:** a sandbox probe's verdict may pass `open` only in `PLANNING_PROBES` (the planning stages' `planning-sandbox`). The check runs in every project's CI over its actual workflows.
2. **`sandbox_check.py`:** from inside the sandbox, any Unix socket the probe finds that accepts a connection fails the verdict, whatever it serves. The sandbox refuses Unix sockets, so no allowlist is needed. The control, outside the sandbox, still reaches the job's own sockets.
3. **Tests:**
   - `test_planning_probe.py`: the rendered `bash-sandbox` verdict passes no `open` and `planning-sandbox`'s does, and the policy refuses `open` in `bash-sandbox`;
   - `test_sandbox_check.py`: a socket that answers fails the agent's verdict and not the control's.
4. **`process/factory.md`:** D2 rule 5 lists the socket rule, and says only the planning probe may use `open`.

**Checked against live runs:** the incubator's passing strict-tier and planning-tier probe output (2026-10-16) both pass under the new rules. Every socket they found from inside the sandbox was blocked: the Docker socket, the runtime's own sockets and the test services' sockets.

---

## 2026-10-15: The planning probe judges the planning tier's open internet

**Origin:** The new `planning-sandbox` smoke job's first live run, in the incubator (2026-10-16, its planning tier, with a production database):
- **What held:** the planning boundary itself. The unsandboxed control found the reader password in `pgbouncer.ini`, which proves the probe looks where the password lives. The sandboxed agent found no secret, reached the test services and the planning database through the proxy, was refused the Docker socket, and had no route around the proxy. The isolation step passed with the database as its one exception.
- **What failed:** the verdict, on "host outside the allowlist reachable" for `example.com` and `api.github.com`.

**What happened:** The check held the planning sandbox to the strict tier's network allowlist. But the planning sandbox's `WebFetch(domain:*)` permission opens its proxy to every host, which is D3 rule 5's open internet for planning, by design. Its sandbox settings' own `allowedDomains` are only `localhost`, which hid that.

**Changes made:**
1. **`sandbox_check.py`:** the agent mode takes the tier's network rule as a last argument: `allowlist` (the default, the strict tier's) or `open` (the planning tier's). Under `open`, any host may answer through the proxy, but nothing may bypass it (no direct connection, no DNS). An unknown rule fails.
2. **`templates/factory-smoke.yml`:** `planning-sandbox` passes `open`.
3. **`tests/test_sandbox_check.py`:** the open internet still goes through the proxy: a host reached without it fails under either rule.
4. **`process/factory.md`:** D2 rule 5's planning bullet says what the planning tier's network is.

**Checked against the live run:** that run's control and agent output, judged again: `allowlist` gives exactly those two failures, `open` passes, and the control passes.

**Rationale:** The probe proves what the design says, D3 rule 5 included. A check stricter than the design fails for the wrong reason, and teaches people to ignore its failures.

---

## 2026-10-15: The public-content scan stops a push

**Origin:** This release's first push. Check 6 found an added line naming the incubator, but its last command was an `echo`, so it exited 0. The push chained after it ran, and the release went out with the line. CD had it re-cut.

**Changes made:**
1. **`CLAUDE.md`** (this repository's), check 6: the scan exits non-zero on a missing names file, a missing `origin/master`, a match or a grep error, and prints `check 6: clean` only when there's none. A push chained after it stops before it runs.
2. **`.claude/skills/zsdlc-import-factory/SKILL.md`:** step 3's line, which this release changed, says "the incubator".

**Rationale:** A check whose exit status always says "pass" depends on someone reading its output, which a chained command never does.

---

## 2026-10-15: Smoke probes the planning stages' sandbox

**Origin:** The pilot project's review after its move to v2.1.2. Its plan and revise-doc stages grant Bash (`plan-tools.args`) under `planning-sandbox.settings.json` on the planning runners, while all of `factory-smoke`'s jobs ran on the strict runners. D2 rule 5 ("Before any stage gets Bash, smoke carries that stage's sandbox probe") would then keep Bash from both stages even after a green smoke. CD asked for the fix, shipped as a patch (v2.1.3).

**What happened:**
- **The planning job differs from the strict one.** The planning sandbox's settings are implement's plus a WebFetch permission, but its job doesn't match the strict job the probe ran in:
  - pgbouncer holds the read-only database login's password on the job container's loopback;
  - the service credential slots are wired in;
  - the runners run as their own user, behind a firewall with the database exception.

  None of that had been probed. The incubator had run both stages that way since the planning tier began.
- **Two doc errors:**
  - D2 rule 6 pointed to a "Leaves open" list that `factory.md` didn't have;
  - the design record said smoke probed every stage's tools but improve's, which plan's and revise-doc's weren't.

**Changes made:**
1. **`templates/factory-smoke.yml`:** a ninth job, `planning-sandbox`, on the planning runners with the planning environment. It runs the planning stages' setup:
   - the profile's test services, and pgbouncer with the reader password when `planning.json` names a database;
   - the sandbox settings `services.py` builds for the plan stage, with their service slots in the agent step's environment.

   It then runs the sandbox probe:
   - the probe looks for the reader password and the service credentials too, besides the tokens and the canary;
   - it must reach the planning database through the proxy (`planning-db`, beside the profile's services);
   - the transcript is checked for each raw value.

   The isolation probes run from that tier as well, with the planning database (`planning.json`'s host and port) as their one exception.
2. **`workflow_policy.py`:**
   - `PLANNING_PROBES` lets that one job, and no other outside the planning workflows, use the planning runners, environment and service slots;
   - the job must run on the planning runners.
3. **`tests/test_planning_probe.py`** (new):
   - the job runs where the planning stages run, and the policy admits it;
   - no other smoke job may use the planning tier, and the probe may not leave it;
   - `plan-tools.args` is `implement-tools.args` (which smoke probes) plus WebFetch, with the same deny rules, so the planning tool policy needs no probe of its own, as with improve's.
4. **`process/factory.md`:**
   - D2 rule 5 names the planning probe and the two pinned tool policies;
   - D2 gains its Leaves open list (the static check's known gaps and the rest), which rule 6 points to.
5. **`.claude/skills/zsdlc-import-factory/`:**
   - `import.json` records the incubator's commit that took v2.1.2 (`--apply`; nothing copied);
   - `SKILL.md` step 3 says to record each hand-back's commit that way. Until then, the next change here to a handed-back file reads as changed on both sides, and the proof installs the incubator's copy without it, which is how this release's proof first failed.

**Upgrading:** take the bundle code, re-render, and run `factory-smoke`. All nine jobs must pass before the plan, spec and revise-doc stages are relied on. The planning job needs the planning environment's secrets as the planning stages have them, and `planning.json`'s database host written as in `smoke.host_probes`.

**Rationale:** A probe proves the boundary in the job it ran in. The planning stages hold a credential and a network path the strict job never had, so their sandbox is proven where they run.

---

## 2026-10-15: The sandbox probe checks the profile's own test services

**Origin:** The pilot project's first `factory-smoke` run on z-sdlc v2.1.0 (2026-10-15): 7 of 8 jobs passed, and `bash-sandbox` failed in its control probe with "test service unreachable: redis". D2 rule 5 lets no stage have Bash until that job passes, so the pilot project's agent workflows stay disabled until it does.

**What happened:** `sandbox_probe.py` probed Postgres (5432) and Redis (6379), and `sandbox_check.py` required both (`SERVICE_SOCKETS`). Those are the `python-node` profile's services. The `dotnet-node` profile starts Postgres alone, so its control could never pass. The probe's docstring already described a services list beside its hash file, which was never built. Unchanged since v2.0.0.

**Changes made:**
1. **`bundles/factory/tree/profiles/*/services`** (new, a profile's sixth file): its test services, `<label> <port>` a line. `python-node`: `db 5432`, `redis 6379`; `dotnet-node`: `db 5432`.
2. **`sandbox_probe.py`:**
   - probes the services listed in the `services` file beside its hash file, so the agent's command (which the job compares word for word) is unchanged;
   - reports `localsvc none` for a profile with none, and `localsvc-list unreadable` for a missing or malformed list, which fails the required-line check.
3. **`sandbox_check.py`:**
   - takes the profile's frozen `services` file as its last argument and requires each listed service to answer;
   - a missing or malformed file is a failure;
   - the Docker socket must still refuse.
4. **`templates/factory-smoke.yml`:**
   - the check reads the copy `agent_job.sh freeze` made of the profile, out of the agent's reach;
   - the probe gets its own copy beside its hash file.
5. **`templates/factory-implement.yml`, `factory-revise.yml`:** a comment no longer says the test services are Postgres and Redis.
6. **`bundles/factory/tree/tests/test_sandbox_check.py`** (new):
   - a profile without Redis passes on its Postgres;
   - a listed service must answer, and the Docker socket must not;
   - a missing or malformed list fails;
   - the probe and the check parse a list alike;
   - every profile's list names only ports its `with-test-services` forwards.

   `test_agent_job.py`'s freeze test lists `services` among the profile files frozen for the check.
7. **`process/factory.md`:** a profile has six files, `services` among them.

**Upgrading:** take the bundle code, re-render (`render.py`), and run `factory-smoke`. A project with its own profile adds a `services` file listing what its `test-services.sh` starts.

**Rationale:** The services a probe requires belong to the profile that starts them. A fixed list is right for one stack and impossible for the next.

---

## 2026-10-15: The factory owns its labels

**Origin:** The incubator's compliance audit after its migration to v2.1.0 flagged all 13 of the factory's `factory:*` labels as label sprawl. CD asked how two z-sdlc bundles could disagree, and for the best fix, shipped as a patch (CD, 2026-10-15: v2.1.1).

**What happened:**
- **The two rules:** github-provenance (2026-09-02) made its config block "the complete allowed label set … a label not listed there is definitionally sprawl", and its audit (§ 10h) requires the repository's labels to equal that set exactly. Then, its checkpoint skills were z-sdlc's only automated label writers. The factory bundle (2026-10-12) brought its own 13 labels, created by `bootstrap.py` and documented in `process/factory.md` § Labels.
- **Nothing reconciled them:** neither bundle's docs named the other, the factory import's proof installs the factory alone, the release reviews were scoped to the factory's code, and this repository's checks don't look at bundles together. Every project running both bundles gets 13 `minor` findings.

**Changes made:**
1. **`bundles/github-provenance/fragments/sdlc-compliance-auditor.md` § 10h:**
   - when the project runs the factory (`.github/factory/factory.json`: the bundle installed, or the factory's incubator), `factory:` labels are the factory's, not the config block's;
   - they're checked against `process/factory.md` § Labels, so a missing one, or a `factory:` label the table doesn't list, is still drift;
   - a config block that lists them is drift too.
2. **`process/github-checkpoints.md` § Labels:** labels another bundle owns are outside the config block's set, and the factory's are the case today.
3. **`process/factory.md` § Labels:** the factory owns the `factory:` namespace. A project with github-provenance keeps the labels out of its checkpoint config, and a new label goes in the table and `LABELS` together.
4. **`bundles/factory/tree/bootstrap.py`:** `LABEL_PREFIX`. A `factory:` label it doesn't define is reported (a typo, or one a removed stage left), never removed, since that would strip it from every issue. This covers projects with the factory but no github-provenance audit. Test: `test_a_label_in_the_factorys_namespace_it_doesnt_define_is_reported_never_removed`.
5. **`tests/test_factory_labels.py`** (new): the factory's table and `bootstrap.py`'s `LABELS` name the same labels, so the audit's reference can't drift from the code.
6. **`CLAUDE.md`** (this repository's): bundles share a project. A bundle that adds something a project's GitHub or config holds is checked against every other bundle's rules and audits.

**Upgrading:** a project running both bundles takes this with its next migration: the auditor's fragment and the process docs refresh, and the 13 findings go. Leave the factory's labels out of the config block, and take out any listed there by hand.

**Rationale:**
- **Ownership by namespace, not a shared list:** a list of the factory's labels in the config would be a second copy that drifts the first time the factory adds one.
- **Why the factory is named directly:** a manifest field declaring the namespace wouldn't reach the incubator, which runs the factory without installing the bundle, and the factory is the only bundle that creates labels. A generic declaration waits for a second one.

---

## 2026-10-15: The import's last commit, after the incubator's history rewrite

**Origin:** The incubator rewrote its own history after its production move. The commit `import.json` recorded as the last import no longer exists there, so the next import would have stopped.

**What happened:** The rewrite changed no file under the incubator's `.github/factory/`. The incubator then committed this release's factory code. Its import report showed all 103 bundle files in sync. Its two own seeds changed, in its database host and a note on its runner host, and the bundle's generic seeds already cover both.

**Changes made:**
1. **`.claude/skills/zsdlc-import-factory/import.json`:** `last_import` is the incubator's commit that took this release's factory code, applied with the import's own `--apply`.

**Rationale:** An import compares three ways against its last commit. A rewritten history has to give it one that exists, with the same files.

---

## 2026-10-15: The factory imported from the incubator (07d9441..3f43e26); optional seed settings

**Origin:** The incubator's migration to v2.1.0. Before z-sdlc's factory changes are copied into the incubator (`--to-incubator`), the import brings the incubator's own since the last import (its production move, 2026-10-14).

**What happened:**
- **One shared file changed:** the incubator's production move changed one shared file, a comment in `templates/factory-smoke.yml`. Its other changes are in its production tier (excluded) and its own seeds: `README.md` and `host/host.conf`, both naming its hosts, so the bundle's generic seeds need nothing.
- **The import refused to apply:** the bundle's `factory.json` seed has the pilot project's optional settings (`ci`, `fixtures`, `policy`, `runners.ci`), and the incubator, which uses none of them, doesn't. The import read each as "removed there?", a fix-first item.

**Changes made:**
1. **`bundles/factory/tree/templates/factory-smoke.yml`:** imported. The host probes also cover the production machine's addresses.
2. **`.claude/skills/zsdlc-import-factory/import.json`:**
   - `optional_settings` names the seed settings the bundle's code reads only when they're there, which the incubator may leave out;
   - one the incubator has is still compared;
   - `last_import` is `3f43e26`.
3. **`.claude/skills/zsdlc-import-factory/scripts/import_factory.py`, `SKILL.md`, `tests/test_import_factory.py`:** the rule, its documentation, and a test that a listed setting is no finding while an unlisted one still is.

**Rationale:** A seed setting that's optional for a project is optional for the incubator too. Flagging it on every import would hide a real removal among false ones.

---

## 2026-10-15: The factory's tests pass in a project with no CI tier

**Origin:** The incubator's migration to v2.1.0. With v2.1.0's factory code in the incubator's tree, two of the bundle's tests failed there, and the import's proof hadn't caught it.

**What happened:**
- **The tests:** two `test_bootstrap.py` tests, a CI tier's group and one restricted to workflows, read the project's own `factory.json` and assumed it names a CI tier (`runners.ci`). The bundle's seed does, so a new project passes. A project upgrading from v2.0.0 keeps its own `factory.json` (a migration never changes a seed), and the incubator's has no CI tier, so both tests failed. Every project upgrading from v2.0.0 without one would see the same.
- **The proof:** the import's proof ran the tests only in an empty project made from the seeds, never in the incubator with its own settings.

**Changes made:**
1. **`bundles/factory/tree/tests/test_bootstrap.py`:** the CI-tier tests give their test project a CI tier themselves.
2. **`.claude/skills/zsdlc-import-factory/scripts/import_factory.py`, `SKILL.md`:** the proof's first step, in a clone of the incubator, also runs the factory's tests there. Without the fix above, it fails on those two tests.

**Rationale:** The seed is what a new project starts from, not what an existing one has. A test that reads the project's settings must hold for every settings file a migration leaves in place.

---

## 2026-10-15: The runner audit's repository admits no App that can write

**Origin:** The pilot project, setting up its runner audit after v2.1.0. An AI coding assistant's GitHub App was installed on all of its organization's repositories, with workflows, contents, issues and actions write.

**What happened:** Enablement step 12 and `runner_audit.py` reasoned that no App can change the audit, because neither of the factory's Apps has the workflows permission. Any other App installed on the audit's repository breaks that, an organization-wide installation included. Such an App could rewrite the expected state or the audit, close its alarm issues, or disable the workflow.

**Changes made:**
1. **`process/factory.md`:** Enablement step 12:
   - the premise holds only while no other App that can write is installed on the audit's repository;
   - setup step 2 says to check the repository's installed Apps, counting organization-wide ones, and to narrow any App that can write workflows, contents, issues or actions to selected repositories, without this one.
2. **`bundles/factory/tree/runner_audit.py`:** the docstring and the generated workflow's header say the same.

**Rationale:** The audit's guarantee rests on who can change one file. Every App installed on its repository is someone.

---

## 2026-10-15: The release review's second round

**Origin:** The pilot project's second review of this release (three fresh reviewers: code and tests, architecture, host operations) closed the first round's three blockers and found three more, with cheap hardening around them.

**What happened:**
- **The audit missed a group open to every private repository.** A runner group's visibility is `selected`, `all` or `private`, and the audit flagged only `all`. It records repositories only for a `selected` group, so a `private` group admitted the audit's own (private) repository unseen.
- **Upgrading a pre-release CI tier could kill a job.** Setup moved the old `/run` state's records into the new state before it installed the slots' new settings, minutes earlier, while the image built. A cycle starting in that window wrote its record to the old place, so `retire` found nothing there and answered idle. A re-run after an abort could also delete a live record.
- **The upgrade notes missed what stops a v2.0.0 host's first run:**
  - every tier's claim;
  - the label refusal;
  - IPv6;
  - `TasksMax` at the defaults;
  - a pre-release audit's expected state.

**Changes made:**
1. **`bundles/factory/tree/runner_audit.py`:**
   - any visibility but `selected` is drift, whatever the expected state says;
   - the audit's own repository is matched without case;
   - `check` refuses to run (2) without `GITHUB_REPOSITORY`, which a hand run would otherwise skip;
   - an empty token is a clean 2.
2. **`bundles/factory/tree/host/ci_launcher.py`:**
   - **`retire`:**
     - asks GitHub about each registration the slot holds (its record, its leftovers, and any record on the old `/run` state) before removing an idle one, so it no longer depends on GitHub refusing to remove a busy runner;
     - treats a record that changes meanwhile, or a missing state directory, as not idle;
     - says why it isn't restarting a slot.
   - **A leftover GitHub no longer has** is dropped rather than kept forever.
   - **The tier's group** must be the only one with its name.
3. **`bundles/factory/tree/host/setup-ci.sh`:** the old state's records move in as leftovers, never over a current record, only once the slots' new settings are in place, just before the restarts.
4. **`bundles/factory/tree/host/setup.sh`:** the usage line's first run names the tier too, as the claim requires.
6. **Tests:**
   - `private` visibility;
   - case;
   - no `GITHUB_REPOSITORY`;
   - `retire` asking first, a busy old-state record, a new record meanwhile, a missing state directory;
   - a leftover GitHub no longer has;
   - the old state's default path;
   - two groups with the tier's name;
   - the carry-over's order in `setup-ci.sh`.
6. **`process/factory.md`:**
   - step 12 says `private` is as open as `all`, and lists `inherited` among the compared fields;
   - the audit log is GitHub Enterprise Cloud's, and isn't read yet;
   - step 10 says setup's restart asks GitHub first.
7. **This changelog:**
   - "Upgrading a project from v2.0.0" is rewritten: every tier's claim and label rule, IPv6, self-update, the planning database, and the CI tier and audit framed as a pre-release host's;
   - item 12 no longer names a `setup-ci.sh` label check;
   - Enterprise Cloud is named the same way throughout.
8. **`CLAUDE.md`:**
   - check 6 fails closed when the names file is missing or empty, or a scan errors;
   - pushes name `master` and the tag, never `--all`;
   - "no absolute home path".
9. **`docs/current_work/ideas/factory-ci-tier-follow-ups_handoff.md`** (new): the minors that follow the tag.
10. **The third round** (ship; no critical or major findings), before the tag:
    - **`ci_launcher.py`:** a record on the old `/run` state (tmpfs) that GitHub won't remove yet is written into the state as a leftover, then removed, rather than renamed across filesystems, which failed (`EXDEV`) on a real host. The test now refuses a rename between directories, as a real host does.
    - **The follow-ups:**
      - added: a renamed group read as one gone and one new; a sunset for the pre-release migration code; a loose old-state directory skipped silently; a 404 from the wrong organization read as "gone";
      - corrected: where the label lists live, and that the firewall check already fingerprints `nft -j`'s JSON;
      - dropped: `read < <(python3 …)` failing silently (those sites stop setup).
    - **`CLAUDE.md` check 6:** fails when `origin/master` can't be read, which the scans' exits don't show.
    - **The upgrade notes:** why the release is minor, the apt refusal, and the planning tier's error without `PLANNING_DB_HOST`.

**Rationale:** Both blockers were the same mistake as the first round's: a check that passes when it can't see. An unknown visibility or a record in the wrong place now counts as the unsafe answer.

---

## 2026-10-15: z-sdlc names no private project, host or path

**Origin:** CD (2026-10-15), preparing this release: z-sdlc is public, and its unpushed commits named the pilot project, two of the organization's machines and a tailnet address.

**What happened:** The import's `specific` patterns keep hosts and home paths out of code imported from the incubator, but nothing checked z-sdlc's own changelog, docs, tests and commit messages. The pilot project's name, and the names of the runner host and the production machine, had spread through this release's entries.

**Changes made:**
1. **`CLAUDE.md`** (this repository's):
   - z-sdlc's commits, their messages and the files they change name no project of the organization's, no host, no home path and no private address;
   - consistency check 6 scans what's unpushed before every push, against names kept in an untracked, git-ignored `.claude/private-names.txt`.
2. **This release's commits**, before their first push:
   - reworded: "the pilot project", "the runner host", "the production machine", documentation addresses in tests;
   - the pilot project's intake note is renamed `pilot-v2-migration-upstream-issues_handoff.md`;
   - published history is left as it is.
3. **`CLAUDE.md`, `.claude/skills/zsdlc-import-factory/SKILL.md`:** "the pilot project first" for the pilot rule.

**Rationale:** A public framework's history is permanent. Naming a private project or a machine in it tells anyone how the organization is built, and the only cheap moment to keep it out is before the push.

---

## 2026-10-14: CI tier runners take their jobs (a label hotfix)

**Origin:** The pilot project's second first-run attempt on its runner host, with the log-driver hotfix (the entry below). Setup passed, the check was ok, and both JIT runners came online in the CI group, but neither took a queued job.

**What happened:**
- The runners' labels were only `factory-ci`.
- A `config.sh` registration gets `self-hosted`, plus the OS and architecture, by itself. `generate-jitconfig` gives a runner only the labels it's passed.
- Every job on the tier asks for `[self-hosted, factory-ci]`, and the workflow policy requires exactly that.
- The pilot project confirmed with the tier's App that GitHub accepts `self-hosted` in a JIT label list.

**Changes made:**
1. **`bundles/factory/tree/host/ci_launcher.py`** — `jit_labels()` registers each runner with `self-hosted` first, then the tier's labels (without a second `self-hosted`).
2. **`bundles/factory/tree/tests/test_ci_launcher.py`** — the JIT request's labels are `["self-hosted", "factory-ci"]`, and `self-hosted` appears once however the settings list it.

**Rationale:** The launcher's tests fake GitHub, so a label set GitHub routes differently can only show on a real tier. The label list is now pinned to what the jobs ask for.

---

## 2026-10-14: CI tier job containers start (a log-driver hotfix)

**Origin:** The pilot project's first `TIER=ci` setup on its runner host at `b73589a` (2026-10-14). Steps 1–7 passed, but step 8's check tripped: "the check's listener container didn't start".

**What happened:** On Docker 29.4.0's rootless daemon, `docker run` failed with "failed to initialize logging driver: compression cannot be enabled when max file count is 1". `job_flags()` passes `--log-driver local --log-opt max-size=20m --log-opt max-file=1`, and the `local` driver compresses rotated files by default, which takes at least two. Every job container, and every check container, took those flags. The tests' fake docker can't see a daemon's refusal.

**Changes made:**
1. **`bundles/factory/tree/host/ci_launcher.py`** — `job_flags()` adds `--log-opt compress=false`: one log file, uncompressed.
2. **`bundles/factory/tree/tests/test_ci_launcher.py`** — the job's log options are exactly `max-size=20m`, `max-file=1` and `compress=false`, on the `local` driver.

**Rationale:** A cap on a job's logs that the daemon refuses stops every job. The test pins the one combination the local driver accepts.

---

## 2026-10-14: The CI tier, review round 3; the runner audit

**Origin:** The pilot project's review of the CI tier's round 2 (`8575c31`; 2026-10-14) passed with minor findings, and CD left the calls on them to that project, which asked for all of them before the minor release. The same review found that the runner-registration App's key, now on a runner host that no longer runs production, is the main bridge to production's runner group, and asked for an alarm off that host. Scope from the pilot project (CD's delegate): lean, state-only, hourly.

**What happened:**
- **`ci_launcher.py`:**
  - A token GitHub refused stayed cached until its expiry by the wall clock, so a revoked token or a clock step failed every poll, silently disabling every limit that waits on GitHub's answer.
  - A JSON answer that wasn't an object raised past the cycle's handlers and skipped the backoff counter's write.
  - A network failure on the idle runner's removal counted as "busy".
  - A job that overran `CI_JOB_HOURS` added to the backoff.
  - Low disk and a slow rootless Docker daemon at boot each tripped the whole tier.
  - The firewall check only tested that the table existed, and a tick during `nftables.service`'s own restart could trip.
  - "Nothing may start the runner user's manager again" was false: linger, and the enabled gate and slots' `Requires=user@` (a unit's condition doesn't stop its dependencies from starting), brought it back at boot while tripped.
  - A memory cap that isn't a whole number of pages (`6001k`) never matched `memory.max`, so the check would trip forever.
- **`setup-ci.sh`:**
  - The slots' state was on tmpfs, so a reboot forgot the registrations a killed cycle left.
  - `setpriv` was checked after the host had changed.
  - `TimeoutStopSec=180` was under the launcher's worst-case cleanup (about 210 s).
- **`setup.sh`:** the apt plan ignored removals, and nothing warned about a `RUNNER_HOME_BASE` whose directories someone other than root owns (the pilot project's host condition c3).
- **`create_app.py`:** step 3 for `--runners` left out `TIER_OWNER`.
- **Tests:** nothing covered setup's owner logic, its key refusal, its apt plan or the units.
- **The runner-registration App's key** (organization self-hosted runners: write) can register a runner into any group and change any group's repositories and workflows. Nothing would notice if it did.

**Changes made:**
1. **`bundles/factory/tree/host/ci_launcher.py`**:
   - **Tokens:**
     - their lifetime is counted on the monotonic clock;
     - a 401 drops the cached token and retries once with a new one (`Tokens.call`); a 403 doesn't (item 9).
   - **GitHub's answers:** `api()` returns only JSON objects. A success with anything else is `Failed`, and an error's body is its message. A JIT answer without a runner ID is `Failed`.
   - **Idle runners:** a failed removal of an idle runner asks GitHub again. The runner counts as busy only on GitHub's word, and otherwise the next poll retries the removal.
   - **Backoff:** `job-hours` is neutral, like a recycle.
   - **Memory caps:** they're compared as the kernel keeps them, rounded down to whole pages.
   - **The firewall check:** it compares the table's fingerprint with what setup loaded (`nft -j`, without handles, counters and nft's version; chains, rules and set elements). The minute check looks again three times, 2 s apart, before it trips.
   - **Low disk:** in the check, it's a note, not a trip.
   - **The boot gate:** it waits up to 10 minutes for the runner user's daemon.
   - **A trip:** it also disables the slots, the gate and the timers, and turns off the runner user's linger, so a reboot brings nothing back. Setup enables them all again.
   - **JIT configs:** one a crashed cycle left is removed at the next cycle and at the slot's stop.
   - **The docstring:** it says what bounds a container while GitHub can't be read (the lifetime cap and the disk floor).
2. **`bundles/factory/tree/host/setup-ci.sh`**:
   - The state moves to `/var/lib/factory-runner/<unit>`. Registrations left in the old `/run` state are carried over, and the tmpfiles entry is removed.
   - The settings get `loginctl`'s path and the table's fingerprint (`ci_launcher.py fingerprint`).
   - `TimeoutStopSec=360`.
   - The units' comments say what a trip disables.
3. **`bundles/factory/tree/host/setup.sh`**:
   - `setpriv` and `loginctl` are checked in the CI preflight, before anything changes.
   - The apt plan refuses removals as well as upgrades.
   - **`warn_home_base`** warns when `RUNNER_HOME_BASE`, or any directory above it, isn't root-owned or is writable by group or other.
   - The key check, the tier claim and the warning are functions (`check_ci_key`, `claim_tier`, `warn_home_base`), so they can be tested.
4. **`bundles/factory/tree/runner_audit.py`** (new): the runner audit.
   - `snapshot` takes the organization's runner groups as an expected state.
   - `workflow` writes a self-contained, hourly, GitHub-hosted workflow, with the script and the expected state inside it. Neither factory App can edit a workflow, so neither can change what the audit expects. It refuses content GitHub would read as an expression.
   - `check` compares exactly:
     - the groups, and each group's visibility, public-repository setting, repositories, workflow restriction and workflows;
     - each group's runners, with their IDs and labels. The CI tier's group is a pattern, a most-at-once and labels;
     - factory labels outside their groups.
   - It fails closed: exit 2 when anything can't be read. A failing run opens or updates an issue through the workflow's own `GITHUB_TOKEN`.
   - No audit-log check: a change made and reverted between two runs goes unseen, and the doc names the audit log as the upgrade.
5. **`bundles/factory/tree/create_app.py`**:
   - `--auditor` makes the audit's App: organization self-hosted runners: read, nothing else. Its printed steps put the key in the audit repository's secrets.
   - `--runners`' step 3 names `TIER_OWNER`.
6. **Tests:**
   - **`test_ci_launcher.py`** (13 new):
     - a token minted again after a 401, and a token's life counted on the monotonic clock;
     - answers that aren't objects;
     - GitHub out of reach during an idle removal, and polls failing through the grace window;
     - an overrun counted as neutral, and low disk as a note;
     - memory pages, and a JIT config left behind;
     - SIGTERM during `docker run` and during an API call;
     - the check network's collision;
     - a flushed chain, and the nftables restart window;
     - the trip's disabling steps.
   - **`test_host_setup.py`** (5 new): the apt plan, tier claims, the CI key, the home-base warning, and the CI units as text.
   - **`test_runner_audit.py`** (new, 11): every kind of drift, failing closed, pagination, the expected state's shape, the workflow (YAML, the embedded script byte-identical, its expressions, its refusals), and `check` end to end.
   - **`test_create_app.py`**: the audit App's one read permission.
7. **`process/factory.md`**:
   - **Enablement step 8:** the `RUNNER_HOME_BASE` ownership warning.
   - **Step 10:** the slots' state on disk, what bounds a container during an outage, the firewall rule count and second look, low disk as a note, the boot wait, and what a trip disables.
   - **Step 12 (new), the runner audit:** what it compares, where it runs, what it doesn't see, and its setup.
8. **A fresh architecture review of this batch**, all applied:
   - **The setup self-trip:** `setup.sh` writes the CI table's new rule count into the live settings right after the table loads. Before, the minute check compared a table this run had just changed with the old count until `setup-ci.sh` wrote settings, tripping the tier under setup.
   - **The build context:** it's copied into `/var/lib/factory-runner/ci-build.*`, root's all the way up, not under `RUNNER_HOME_BASE`, whose ancestors' owner could swap it.
   - **A trip inside the gate:** a trip only disables the gate. A trip running inside the gate would otherwise stop itself before turning off linger.
   - **The `/run` state:** registrations carried over from it are removed there.
   - **The alarm:**
     - it comments only on an open issue the workflow opened itself, and opens a new one when there's none or the comment is refused, so a planted or locked decoy can't swallow it;
     - it mentions `RUNNER_AUDIT_NOTIFY`'s logins;
     - it fires on a cancelled run (a timeout) as well as a failed one;
     - the doc names the failed-run email as the channel no App can touch, and asks for a private repository the factory's App isn't installed on.
   - **Patterns:** an expected pattern that matches an empty name is refused, and the doc gives the CI tier's exact one.
   - **"Not seen" says what it is:**
     - a runner that takes one job and goes, and a group opened for one job and restored (the audit log, on GitHub Enterprise Cloud, would see both);
     - a rogue runner within the CI pattern and most-at-once;
     - repository-level runners;
     - a run that never happens.
   - **Snapshot:** it's taken from an operator's machine, never a runner host.
9. **A fresh code review of this batch**, all applied (its two majors were the architect's 1 and 2 above):
   - **401 only:** a 403 is also GitHub's rate limit, so it no longer mints a new token.
   - **The firewall fingerprint:** it replaces the rule count, because `nft flush set … blocked4` keeps the count but opens the LAN.
   - **Stopping:** `TimeoutStopSec=360` covers a cleanup whose refused token is minted again.
   - **The audit:**
     - a runner carrying a GitHub-hosted-style label is drift, and the doc names the limit: a runner registered with `ubuntu-latest` just before a run can answer for the audit;
     - labels must be strings;
     - the expected state is embedded as ASCII-only JSON;
     - `IncompleteRead` exits 2;
     - a failed issue search still opens an issue;
     - the audit step has its own timeout under the job's, so the alarm step runs after it.
   - **The home-base warning:** it walks the resolved path.
   - **Tests:**
     - a trip's steps in order;
     - a 403 that mints nothing, and a token refused twice;
     - a flushed chain and a flushed set, against unchanged counters and handles;
     - setup's fingerprint;
     - hosted-style labels and non-string labels;
     - ASCII embedding;
     - a failed search;
     - a symlinked base.
10. **The pilot project's pre-merge review of the vendored `setup.sh`** (at `b73589a`), all applied to `setup.sh`:
    - **One setup at a time per host:** an `flock` on `/run/factory-runner/setup.lock`, in a directory only root can write.
    - **The tier claim** prints git's own error, naming `safe.directory`, instead of "no origin remote".
    - **`acl`** installs with step 1's packages where Tailscale runs, instead of an un-updated `apt-get install` after the units were written.
    - **An idle runner** is stopped before its new version is unpacked, so no job starts on a half-unpacked runner.
    - **`PLANNING_DB_HOST`** must be a real IPv4 address (no octet above 255).
    - **`host.conf`:** any `TIER` or `TIER_OWNER` assignment in it is refused, even one equal to the command line's, as its seed and setup's message say.
    - **The polkit rule** stays the incubator's: it denies `logind` to its production runner, whose sandbox is its unit's. The bundle's runner users already run user managers by design (rootless Docker), and their Tailscale deny is by user, so it holds there.
11. **The pilot project's two further notes**, applied:
    - **The CI slice's `TasksMax`:** it was a fixed 16384, exactly `CI_RUNNERS` × `CI_JOB_PIDS` at the defaults, leaving no room for the user manager, rootless dockerd and rootlesskit in the same slice. It's now `CI_RUNNERS` × `CI_JOB_PIDS` + 4096 (`SLICE_TASKS` in `--print-settings`); the other tiers stay at 16384.
    - **Enablement step 10's Capacity:**
      - every tier's ceilings are limits, not reservations, and can add up past the host;
      - jobs don't swap, so memory pressure ends in OOM kills (exit 137);
      - compare the tiers' ceilings with the host's memory and other tenants, and use `CI_RUNNERS=1` as the lever.
    - **Step 10, the busy-runner refusal:** a safe way to see GitHub's 422 on removing a busy runner on a new tier (a sleep-only job dispatched on the label), and what happens if it ever didn't.
12. **After the CI tier's first real run** (the pilot project on its runner host, 2026-10-14), beyond its two hotfixes (the log driver, `self-hosted`; their own entries):
    - **Idle slots restart:** a setup run restarts each slot whose runner isn't running a job (`ci_launcher.py busy`; a runner GitHub can't answer for counts as busy). It used to leave a running slot alone, so an idle runner kept the old launcher, and an old label set, until its `CI_IDLE_HOURS` recycle.
    - **The audit:** it leaves out the labels every self-hosted runner has (`self-hosted`, the OS and architecture) by name, whatever type GitHub reports, so a just-in-time runner's own `self-hosted` is neither drift nor a hosted-style label.
    - **A real-Docker test:** `test_a_real_daemon_takes_the_job_flags` runs the job flags on a real Docker daemon when `FACTORY_DOCKER_SMOKE=1` (Enablement step 10's CI says to set it on a GitHub-hosted runner). The fakes passed the log options that stopped every job.
    - **Docs:** step 10 says a JIT runner gets only the labels it's given.
    - **The pilot project's review of the label hotfix** (two lows):
      - `self-hosted` is matched regardless of case;
      - a runner label setting of only commas or spaces (`","`) is refused for every tier, the CI tier's included, as an empty one was (`setup.sh`). Otherwise a runner would register with none of the factory's labels and could take any job asking only for `self-hosted`.
    - **A flaky test:** `test_a_runner_that_never_ran_its_job_backs_off` asserted exactly one `time.sleep`, under a patch of the whole time module that `subprocess`'s own wait loop also calls. It now checks that the first sleep is the backoff.
13. **The first run's report** (the tier live on its runner host: runners registered with `self-hosted,factory-ci`, busy within 40 s, job caps read live from the containers):
    - **The job image:** every setup run built a new one (a new image ID each time, since package steps resolve again), churning the prune. Setup now fingerprints the image's inputs (`ci_launcher.py inputs`: the copied context and Dockerfiles, by path, mode and contents or link target, plus the build arguments and the runner's version). It keeps the image while they're unchanged and it's still there. `CI_REBUILD=1` on setup's command line rebuilds anyway, for upstream updates.
    - **Enablement step 10:** cancel runs still queued for the label a moved job used before (they'd wait a day), and the image reuse.
14. **What the first real e2e runs needed** (the pilot project's experiment, 2026-10-15). No code: per-slot CPU pins were prepared and dropped.
    - **The cause:** the tier's e2e jobs timed out at 8 CPUs where they passed uncapped on the same host. The cause was CPU itself: Chromium's software WebGL (SwiftShader) wants about 7 CPUs a browser.
    - **The experiment**, in a replica of the job container:
      - `--cpus 8`: throttled in 75–80% of periods, failed;
      - pinned to 8 CPUs with no quota: no throttling, but only about 4 CPUs used, failed;
      - `--cpus 16`: failed;
      - `--cpus 24`, with Chromium on a 4 GB `/dev/shm` and fonts added: 32/32 in 10.0 minutes, matching the uncapped runner.
    - **Two container differences mattered too:**
      - Playwright's default `--disable-dev-shm-usage` puts Chromium's shared memory in the container's `/tmp`, which made each round of a test take 4–5 s instead of 0.4 s. A 1 GB `/dev/shm` crashed; 4 GB peaked near 900 MB.
      - The bare image's fallback font broke two hover tests.
    - **The pilot project's fix is its own settings:** `CI_RUNNERS=1`, `CI_JOB_CPUS=24`, `CI_CPU_QUOTA=2600%`, `CI_JOB_SHM=4g`, `CI_MEMORY_HIGH=10G`, `CI_MEMORY_MAX=12G`, plus its Playwright config and fonts in its image.
    - **`process/factory.md`, Enablement step 10's Capacity:**
      - browser suites need far more CPU than their test count suggests, so size `CI_JOB_CPUS` from a measured run and expect one at a time;
      - a quota a CPU-bound job outgrows can't be offset by pinning: measure;
      - give Chromium a real `/dev/shm` and turn off `--disable-dev-shm-usage`;
      - put the fonts in the image.
15. **The pilot project's review of the release** (three reviewers), applied:
    - **Critical, the audit keyed groups by name.** An organization can have two groups of the same name: its own `Default` (visibility `all`, which every repository can target) and one its enterprise shares, which GitHub lists last. So the organization's own dropped out of both the snapshot and the check. Groups are now keyed `<name>#<id>`, whether a group is the enterprise's (`inherited`) is compared, and an expected state keyed otherwise is refused.
    - **Restarting an idle slot could kill a job.** `ci_launcher.py busy` answered "idle" on any local error, and asking then restarting raced a job assigned in between. `retire` replaces it: it deregisters the slot's runner first, which GitHub refuses while it runs a job (422), and answers 10 only when the runner is gone or there was none. `setup-ci.sh` restarts a slot on 10 alone, and says when it doesn't.
    - **A tier labelled only `self-hosted`** (or with the OS and architecture, in any case) passed every guard, so its runners would take any job asking only for `self-hosted`. `setup.sh` refuses a tier without a label of its own, and `jit_labels()` won't register one.
    - **The audit reads every list in full:** it checks GitHub's `total_count`, so a short page isn't taken for the end.
    - **An expected state has every field and list of every group.** One missing used to skip that check silently.
    - **No expected state makes two holes right:** a group every repository may use (visibility `all`), and one the audit's own repository may use. Either lets a runner registered there take the audit's job and answer for it. Enablement step 12's setup now says to close both.
    - **`api()`'s failure paths are tested:** an HTTP error, a network error, a truncated read, and a success that isn't an object.
    - **A registration GitHub won't remove** (a dead runner it still calls busy) no longer stops the cycle. It's kept as `slot-N.leftover-<id>` and retried by later cycles and the slot's stop.
    - **The docs say what the code does:**
      - a 401 drops a token, a 403 doesn't;
      - the CI tier's group is compared by pattern, count and labels;
      - the audit log's REST API is on GitHub Enterprise Cloud;
      - the items here are in order.

**Upgrading a project from v2.0.0.** Migrating copies the bundle; nothing on a host changes until each tier's setup runs again, as root, from the project's checkout. It's a minor release because each change below either needs no action or stops setup with a message that names the fix:
- **Every tier:**
  - **the first run claims the tier,** the strict tier's included: `sudo TIER=<strict|planning|ci> TIER_OWNER=<owner>/<repository> bash setup.sh`, naming the checkout's own repository. Without both, setup stops ("no checkout owns the … tier"). Later runs need neither for strict and `TIER` alone for the others, and another repository's checkout is refused. Remove any `TIER`/`TIER_OWNER` from `host.conf`: it's refused. One setup runs at a time per host;
  - **labels:** a tier whose labels are only defaults GitHub gives every self-hosted runner (`self-hosted`, an OS, an architecture) is refused. The factory's own labels pass;
  - **the firewall** rejects all IPv6 for the runner users, gets its `nftables` stop drop-in, and, where Tailscale runs, denies the runner users `/run/tailscale`;
  - **runners** no longer update themselves (`--disableupdate`; existing ones get it in their settings), and an idle one upgrades to `RUNNER_VERSION`;
  - **the runner's libraries** come from apt, and setup stops rather than upgrade or remove an installed package for them ("would upgrade …", "would remove …"): resolve that by hand, then run setup again;
  - setup warns on every run while `RUNNER_HOME_BASE`'s directories aren't root's alone.
- **The planning tier:** if production's database is on another machine, set `PLANNING_DB_HOST` (its one IPv4 address) with `PLANNING_DB_PORT` in `host.conf`. Unset, the exception stays on this host's own addresses, as before, and setup stops with "the planning tier cannot reach the database at <address>:<port>".
- **A host on a pre-release CI tier** (v2.0.0 has none; a project setting one up now follows Enablement step 10):
  - claim it as above, with `TIER=ci`;
  - the job image rebuilds once, then is kept while its inputs are unchanged (`CI_REBUILD=1` rebuilds);
  - the slice's `TasksMax` becomes `CI_RUNNERS` × `CI_JOB_PIDS` + 4096: 20480 at the defaults (2 × 8192 + 4096);
  - slot state moves from `/run/factory-runner/<unit>` to `/var/lib/factory-runner/<unit>`. The registrations cycles left on the old state move in as leftovers just before the slots restart, to be removed. The backoff counts start again, and the tmpfiles entry is removed;
  - idle slots restart: setup asks GitHub about each slot's registrations and restarts a slot only when they're gone, or idle and removed;
  - a runner audit's `expected.json` made before the release (groups keyed by name alone) is refused: snapshot again, review it, and regenerate the workflow.
- **The project's CI:** with a CI tier, run the bundle's tests on a GitHub-hosted runner with `FACTORY_DOCKER_SMOKE=1`.
- **The runner audit:** set it up before the CI tier takes jobs (Enablement step 12), with every runner group's visibility `selected`.

**Rationale:**
- **The audit:** the runner-registration key is the most powerful credential the factory keeps on a host, and production's runner group is one PATCH away from it. An alarm off the host, with a read-only credential and an expected state that neither factory App can edit, is the least that makes misuse visible.
- **Round 3:** each fix keeps a failure from looking like something else: a dead token like a quiet runner, a slow daemon like an isolation failure, a flushed chain like a loaded firewall.

---

## 2026-10-14: Runner users can't reach Tailscale's local API

**Origin:** The incubator's production move to a machine of its own (2026-10-14). The architecture review of its production runner asked whether Tailscale could get around a firewall that matches the user. A test on the production machine showed it could: a non-root user that isn't Tailscale's operator ran `tailscale nc` and got the runner host's SSH banner. Tailscale's local API socket (`/run/tailscale/tailscaled.sock`) is mode 0666, and its dial endpoint connects to any tailnet peer as `tailscaled`, which is root. The connection comes from root, so the runner users' `meta skuid` rules never see it.

**What happened:**
- The runner tiers' isolation test already proves a job container can't reach the host's Docker socket, so a job probably couldn't mount Tailscale's either.
- But the runner users have processes on the host: the runner itself and, with linger, a user manager. Nothing stopped those from reaching it, and nothing tested it.

**Changes made:**
1. **`bundles/factory/tree/host/setup.sh`** — On a host running Tailscale:
   - Each tier denies its runner user `/run/tailscale` with an ACL (installing `acl` if it's missing).
   - A `tailscaled.service.d/<firewall unit>.conf` drop-in reapplies the ACL whenever `tailscaled` starts, since its `RuntimeDirectory` is recreated each time. It runs before the socket exists (`ExecStartPre`) and again after (`ExecStartPost`).
   - The isolation test fails unless the runner user is refused for permission (`EACCES`). Root connects first, so a missing socket can't pass for a refusal.
   - Matching by user covers the runner, its user manager and its rootless containers alike: inside a container, the user ID is still the runner user's.
2. **`process/factory.md`** — Enablement step 8 says so. It also notes that the firewall table is reloaded after `nftables` stops, and that a setup run upgrades idle runners.

**Rationale:** The tiers' isolation is a firewall that matches the user. Any root daemon that connects on a local user's behalf goes around it, and Tailscale's does by design. The runner hosts that need this most also run Tailscale.

---

## 2026-10-14: Runners take a version bump; tier firewalls survive nftables stopping

**Origin:** An architecture review of the incubator's production move to a machine of its own (2026-10-14) read the same code in the incubator's `setup-production.sh` and in the bundle.

**What happened:**
- **Runner upgrades.** Since "factory runner hosts: no IPv6, no self-update" (2026-10-13), runners register with `--disableupdate` and stay at `setup.sh`'s `RUNNER_VERSION`. The comment and `process/factory.md` (Enablement step 8) said "a run of this setup installs it". But setup downloaded a runner only when its directory had none, so a bump never reached an installed runner. GitHub stops sending jobs to runners more than 30 days behind a release.
- **The firewall after a stop.** Each tier's firewall table was reloaded after `nftables.service` started, restarted or reloaded, but not after it stopped. Its stock `ExecStop` flushes the whole ruleset, so the table was gone while the firewall unit still showed active.

**Changes made:**
1. **`bundles/factory/tree/host/setup.sh`**:
   - **Upgrades.** An installed runner at a different version than `RUNNER_VERSION` gets the new archive unpacked over it. Its registration files aren't in the archive. The existing idle-only restart then starts the new version. A runner running a job is left alone, with a message to re-run setup when it's idle.
   - **Stops.** A drop-in, `nftables.service.d/<firewall unit>.conf`, reloads the tier's table with `ExecStopPost` after nftables stops.
   - A flush by hand (`nft flush ruleset`) is still not covered. The CI tier's minute-by-minute firewall check would see one.

**Rationale:** Runners that never update themselves are only safe if setup is how they update. A firewall that a routine `systemctl stop` can remove, without anything noticing, isn't a boundary.

---

## 2026-10-14: The planning tier's database can live on another machine

**Origin:** The incubator's production is moving off its factory runner host to a production-only machine (CD, 2026-10-14). The planning tier's one firewall exception (D3 rule 2) admitted only a database port on the runner host's own addresses, so a database elsewhere was out of its reach.

**Changes made:**
1. **`bundles/factory/tree/host/setup.sh`:**
   - A new setting, `PLANNING_DB_HOST`: one IPv4 address, refused unless `PLANNING_DB_PORT` is set too.
   - When set, the planning tier's exception admits that address and port instead of the host's own addresses.
   - The isolation test then keeps the database port in the probe of this host, which must now be closed like any other, and the final reachability check connects to the remote address.
   - The setting is empty by default, which keeps today's behavior.
   - `--print-settings` shows it as `DB_HOST`.
2. **`bundles/factory/seed/host/host.conf`:** `PLANNING_DB_HOST`, with a note to use an address that doesn't change, such as the machine's Tailscale address. The comment now cites D3 rule 2, not rule 3.
3. **`bundles/factory/tree/tests/test_host_setup.py`:**
   - the planning tier with a remote database;
   - the strict tier never gets one;
   - a host name, a list, or a host without a port is refused.
4. **`process/factory.md`:** D3 rule 2 names the remote case.

**Rationale:** Moving production off the runner host is what D2's "Revisit when" anticipates. The planning tier's read-only access to production's database must follow the database to its new machine through the same single, address-pinned exception.

---

## 2026-10-13: The tier and its owner come only from setup's command line

**Origin:** The pilot project's review of round 2 ("The factory CI tier, review round 2", below). `setup.sh` recorded whether `TIER` was given after it had sourced `host.conf`, so a `host.conf` that set `TIER` (the pilot project's did) defeated the rule that a new owner claim names its tier. A `TIER_OWNER` there would have defeated the claim itself.

**Changes made:**
1. **`bundles/factory/tree/host/setup.sh`**: whether `TIER` was given is taken before `host.conf` is sourced, and setup refuses a `host.conf` that sets `TIER` or `TIER_OWNER` to anything but what the command line gave.
2. **`bundles/factory/seed/host/host.conf`**: says `TIER` and `TIER_OWNER` never go there. The per-tier defaults line gives the CI tier's new `CI_MEMORY_HIGH` default (14G, not 12G).
3. **`bundles/factory/tree/tests/test_host_setup.py`**: a `host.conf` that sets either is refused; the same value on both is not an override.

**Rationale:** The claim is the operator's statement at the moment of the first run. A checked-in setting that supplies it for them is the trust-on-first-use the claim replaced.

---

## 2026-10-13: The factory CI tier, review round 2

**Origin:** The pilot project's architect and code reviewer reviewed the disposable-runner CI tier ("The factory CI tier runs one disposable runner per job", below). The architect approved it with conditions, both reviewers found the same three launcher defects, and they listed host, configuration and test gaps besides.

**Changes made:**

1. **`bundles/factory/tree/host/ci_launcher.py`**:
   - **Docker no longer orphans.** Every docker call runs through `setpriv`, which execs, so a timeout kills docker itself. `runuser`'s forked parent left docker running after a timeout. Every call has a timeout. A cycle runs one `docker wait`, which is never killed and returns when the container ends.
   - **The job-hours limit can't be dodged.** GitHub's view of the runner decides when to kill. A 404 while the container runs (the job is over) kills it, so does offline on two polls after being online, or never online within a grace period. An idle runner is recycled after `CI_IDLE_HOURS`: it is deregistered first, and if GitHub refuses because a job just arrived, the job runs. The container's lifetime is capped at `CI_IDLE_HOURS` + `CI_JOB_HOURS` whatever the API says.
   - **Backoff.** It counts from GitHub too. A runner still registered after its container ended never ran a job, so it counts as a failure. The installation token is cached in memory until near expiry.
   - **The check fails closed.** Any exception in it, a hang included, trips the tier (the units' `OnFailure=` runs a new `trip` subcommand that keeps the check's marker).
   - **The check covers more:**
     - It re-reads the group's visibility and public-repository setting.
     - It checks free space.
     - It runs a host-side probe as the runner user with no Docker, which is where IPv6 is tested.
     - The default LAN gateway joins the targets, so the blocked set itself is exercised; the host's own addresses all hit the loopback rule.
     - The container probe runs with a job's own flags and checks the exact `cpu.max`, `memory.max` and `pids.max`.
     - A listener at a fixed address on a network of its own must be unreachable from a slot-like network.
   - **Liveness is not isolation.** The internet or GitHub out of reach is logged, not tripped.
   - **`fwcheck`** checks the firewall table every minute.
   - **SIGTERM unwinds the cycle**, so the slot's stop removes its container and registration. The runner's ID is kept in `slot-N.runner` before the container starts, and the slot's `stop` and the next cycle deregister a leftover. Each cleanup step runs on its own.
   - **Transport errors.** `api()` turns every transport and parse error (`http.client.HTTPException`, non-JSON) into one error type, so polling survives them.
   - **Disk.** Below `CI_MIN_FREE_GB` free under the runner's home, no cycle starts and a running job is killed.
   - **Container hardening.** Job containers get capped `local` logs and drop `NET_RAW` and `MKNOD`.
   - **The state directory** must be a directory only root can write.
   - **Logging.** Probe and API output is logged as printable ASCII only.
   - **The header** states the App key's reach, and that the JIT config stays readable inside the container until removal (single-use).
2. **`bundles/factory/tree/host/setup-ci.sh`**:
   - **The key** is no longer moved from the checkout (see `setup.sh`).
   - **The launcher's settings** are written whole to a new file, resolved against GitHub, completed with the image, then renamed into place.
   - **The build context and Dockerfile** must resolve, links included, inside the checkout. They are copied with `cp -RP`, so links stay links.
   - **The job image** is labelled `factory.keep`, and earlier ones are removed by the runner user.
   - **The units:**
     - the gate `Wants=network-online.target`;
     - the gate and check get `TimeoutStartSec` and `OnFailure=` the trip unit, and the check no longer `Requires=user@`, which restarted the runner user's manager while tripped;
     - a new firewall check timer runs every minute;
     - slots run with `KillMode=mixed`.
   - **Extra slots** are found from the enabled and loaded units, not 1–20.
   - **A failed image inspect** now dies with its message.
3. **`bundles/factory/tree/host/setup.sh`** (shared by every tier):
   - **Tier owner, no longer trust-on-first-use.** A missing owner record is made only when `TIER_OWNER` names this checkout's repository and `TIER` is given too, so a dropped `TIER` can't claim strict.
   - **The firewall.** Each tier's firewall unit orders after `nftables.service` and reloads with it, and a new `<firewall>-reapply.service`, wanted by `nftables.service`, loads the table again after its start or restart. Its stock ruleset begins with `flush ruleset`. `PartOf=` would have restarted the firewall unit and, through `user@`'s `Requires=`, killed every job.
   - **The weekly prune** spares `factory.keep` images.
   - **The runner's apt dependencies** are simulated first, and setup stops if installing them would upgrade an installed package (an `Inst` line with the old version in brackets straight after the name). The comment claimed `--no-upgrade` did that.
   - **For TIER=ci:**
     - every setting and the App's key are checked before anything changes;
     - caps must be above 0, which Docker reads as unlimited;
     - `CI_MEMORY_HIGH` must cover `CI_RUNNERS` × `CI_JOB_MEMORY` + 2G (default now 14G);
     - the key must already be at `/etc/factory-runner/<unit>/app.pem`, and a key in the checkout's `host/` directory stops setup;
     - `CI_CPU_WEIGHT` is removed: a weight on the user's slice only ranks it against other users, never against `system.slice`, so `CI_CPU_QUOTA` is the bound;
     - new settings `CI_IDLE_HOURS` (24) and `CI_MIN_FREE_GB` (20).
4. **`bundles/factory/tree/create_app.py`**: `--runners` states the key's reach and prints the root-only install command.
5. **Seeds:** `host/host.conf`'s CI block (the new settings, the key's place, the memory rule, `RUNNER_HOME_BASE` on its own filesystem). `factory.json`'s `ci._doc` (paths resolve inside the repository; base pinned by digest).
6. **Tests:** `test_ci_launcher.py` rewritten (23 tests). It covers:
   - one `docker wait` per cycle, and no docker process left alive;
   - a 404 while running, offline twice, never online, idle recycling and its race, and the lifetime cap with GitHub failing;
   - non-JSON and cut-off answers while polling;
   - low disk;
   - a real SIGTERM mid-job;
   - a slot's stop and a leftover registration;
   - the state directory's owner and mode;
   - the check passing, tripping on each of ten failures (an exception and a timeout among them), and not tripping on liveness;
   - the firewall check;
   - the trip unit keeping a check's marker.

   `test_host_setup.py` follows the settings.
7. **`process/factory.md`**:
   - **Enablement step 2:** `ci-app.pem` is gone from the `.gitignore` list.
   - **Step 8:** `TIER_OWNER` and the reapply unit.
   - **"The CI tier":** the kill conditions, key handling (straight to `/etc`, never a checkout, out of backups), the build-context rule, the setup order with `TIER_OWNER`, the checks, liveness, capacity (`CI_CPU_QUOTA`, the memory rule, `RUNNER_HOME_BASE` on its own filesystem).

**Not done here:**
- **A scheduled audit of every organization runner group's members against expected names.** The architect asked for it as a compensating control for the App key. It is CD's decision. Tripping the CI tier wouldn't touch a rogue runner in another group, and the audit must run where the key isn't.
- **Tests for `setup.sh`'s and `setup-ci.sh`'s heredoc units and the tier-owner logic.** They need root and systemd, so a host run is their first test.

---

## 2026-10-13: The CI tier's App key reaches every runner group

**Origin:** The pilot project's review of the CI tier asked whether a stolen runner-registration key could put runners into the strict tier's group or a production group. GitHub's REST docs for self-hosted runner groups answer it. The App's one permission, `organization_self_hosted_runners`, covers every organization runner endpoint: registering into any group with any labels, moving runners between groups, and changing a group's visibility, public-repository and workflow restrictions.

**What happened:** `process/factory.md` said the key "can register runners and nothing else", which understated its reach.

**Changes made:**
1. **`process/factory.md`** (Enablement step 10, The CI tier): the runner-registration App's paragraph now states what a holder of its key can do. It notes that it is the first long-lived credential on a host that can register runners. It lists how the key is kept: root-only, the downloaded copy deleted, revoked on doubt, and group drift reported by `bootstrap.py`.

**Rationale:** CD chose disposable runners partly on the App's stated reach, so the stated reach has to be right. `create_app.py`'s docstring and `host/ci_launcher.py`'s header say the same and change with the review's findings.

---

## 2026-10-13: The factory CI tier runs one disposable runner per job

**Origin:** CD's decision (2026-10-13): design A for the held CI tier ("The factory CI tier is held", below). The pilot project's review had shown that a persistent runner hands a job's environment and PATH to its own host-side processes.

**What happened:** The runner itself goes inside the boundary. A launcher on the host registers a just-in-time (JIT) runner for each job and runs it in a fresh rootless container. The job runs in that container, runner and all, and the container is removed after its one job. Checked against actions/runner v2.338.0:
- `generate-jitconfig` takes an App installation token with the organization's "Self-hosted runners" (write) permission.
- The runner reads `ACTIONS_RUNNER_INPUT_JITCONFIG` from its environment, masks it, and removes it before any step.
- `run.sh` exits 0 when a JIT runner has run its job.
- A JIT runner's settings come from GitHub, so `--disableupdate` can't apply to it. It updates itself, if at all, only inside its throwaway container.

**Changes made:**

1. **`bundles/factory/tree/host/ci_launcher.py`** (new), root-owned:
   - **`run`, one cycle:** the App's JWT signed by openssl with the root-only key, then an installation token narrowed to the one permission, then a JIT config, then a fresh container started as the runner user with per-job CPU, memory, process and shm caps, `no-new-privileges` and its own network. An idle runner waits as long as it takes. `docker wait` runs in 5-minute rounds, and between rounds GitHub, not the daemon, is asked whether the runner is busy. A job is killed after `CI_JOB_HOURS` of job time, a backstop behind the job's own `timeout-minutes`. Then the cycle removes the container and deregisters the runner with a fresh token. A failing cycle backs off, so `generate-jitconfig` isn't hammered.
   - **`stop`, `resolve` and `check`.** `resolve` returns the App's installation (it must hold the permission) and the group (selected repositories only, no public ones). `check` covers the firewall table, the slice caps, the delegated controllers, and a probe from a container of the job image: host, LAN and IPv6 closed, the internet open, caps in force. A failure writes a marker no slot starts past and stops the runner user's whole session.
   - **The rules root keeps.** Root reads only `docker wait`'s integer from the daemon. The JIT config travels in a 0600 file created without following links, in a root-owned directory, and is deleted once the container starts. Every docker call runs as the runner user with a fixed environment.
2. **`bundles/factory/tree/host/ci-runner.Dockerfile`** (new): the project's toolchain image with the runner on top (pinned version, checked archive, its dependencies installed inside the image), `python3` for the probe, and `RUNNER_ALLOW_RUNASROOT` (container root is an unprivileged host user).
3. **`bundles/factory/tree/host/setup-ci.sh`** (new), sourced by `setup.sh` after step 6 for `TIER=ci`:
   - **The key** moves from the checkout's gitignored `host/ci-app.pem` to `/etc/factory-runner/<unit>/app.pem` (root-only).
   - **Delegation** of the cpu, memory and pids controllers is verified.
   - **The launcher's settings** are written, and resolved against the App and the group before anything is built.
   - **The job image** is built as the runner user from root-owned copies of the build contexts.
   - **The units:** a gate unit runs the check before any slot starts (at boot too), a timer runs it every 6 hours, and `<unit>-slot@N` is started, never restarted, so a job in flight survives a setup run.
4. **`bundles/factory/tree/host/setup.sh`**:
   - **The hold is gone.** `TIER=ci` takes steps 1–6, then `setup-ci.sh`.
   - **The CI tier's settings:** its slice gets a low `CPUWeight` (`CI_CPU_WEIGHT`, 20) and its user's manager delegates cpu, cpuset, io, memory and pids. New settings `CI_APP_CLIENT_ID` and `CI_JOB_*` show in `--print-settings`.
   - **Removed:** the persistent-runner guard, hooks and their check.
5. **Removed:** `host/docker_guard.py`, `host/ci_job_hook.sh` and their tests.
6. **`bundles/factory/tree/workflow_policy.py`**: a job on the CI label runs in its disposable runner. So: no `container:` or `services:` of its own, no `docker://` step, and the container rule doesn't apply to it. The other CI-tier rules stay.
7. **`bundles/factory/tree/create_app.py`**: `--runners` creates the runner-registration App, whose only permission is `organization_self_hosted_runners: write`, and says where its key and client ID go.
8. **`bundles/factory/tree/bootstrap.py`**: a runner group that lets public repositories use it is a problem.
9. **`bundles/factory/tree/render.py`**, **seeds:** `factory.json` gains the `ci` block (`dockerfile`, `context`, `build_args`), which render treats as a run-time setting. `host/host.conf` gains `CI_APP_CLIENT_ID`, `CI_JOB_*` and `CI_CPU_WEIGHT`.
10. **Tests:** `test_ci_launcher.py` (new) covers a cycle against a fake GitHub with recorded docker calls, the JWT verified with real openssl, failure and non-integer exits, an idle runner never killed, a job killed after its job time, no JIT config, backoff, the env file over a planted link, resolve, and the check passing and tripping. Also `test_host_setup.py`, `test_render.py` (the flipped CI-tier rules), `test_create_app.py` and `test_bootstrap.py`.
11. **`process/factory.md`**: "The CI tier" rewritten (how it works, the threat model, the App, the image and its version coupling, the setup order, the check, the job shape, capacity, runner versions). Enablement step 2 adds `ci-app.pem` to what `.gitignore` must cover.

**Rationale:** On a persistent runner, the runner's own processes are the job's way to the host. A disposable runner per job puts them inside the job's container, so nothing a job does outlives it, and the runner user's firewall and caps remain the outer boundary.

---

## 2026-10-13: The factory's verify test runs in its own directory

**Origin:** Handing the pilot's bundle code to the incubator (zsdlc-import-factory --to-incubator).

**What happened:** `test_agent_job.py`'s `Verify` test assumes its profile's directories (`api`, `web`) don't exist, but it ran `verify` in the current directory. Run from a checkout whose `web/` has `node_modules` (the incubator's), the node checks really ran and passed, and the test failed.

**Changes made:**

1. **`bundles/factory/tree/tests/test_agent_job.py`**: `Verify` (and `VerifyDotnetNode`) run `verify` in the test's temp directory.

**Rationale:** A test that depends on where it is run from fails on a developer's machine and passes in CI, which hides real failures.

---

## 2026-10-13: Factory runner hosts: no IPv6, no self-update, one checkout per tier

**Origin:** The pilot project's review of the CI tier raised three findings that hold for every tier. CD approved all three proposals (2026-10-13).

**What happened:**
- **IPv6.** The firewall rejected private IPv4 ranges and a few IPv6 ones (loopback, unique-local, link-local, multicast), and the isolation test probed only IPv4. A host's own global IPv6 addresses and its LAN's global prefix were reachable from jobs.
- **Self-update.** Runners updated themselves, away from the version setup.sh verifies by checksum.
- **Checkouts.** Any checkout's `host.conf` could re-run any tier's setup, re-capping or re-labelling a tier another project set up. A dropped `TIER` falls through to `strict`.

**Changes made:**

1. **`bundles/factory/tree/host/setup.sh`**:
   - **IPv6:** the runner users' chain rejects all IPv6 (everything a job needs answers over IPv4), and the IPv6 blocked set is gone. The isolation test also probes the host's global IPv6 addresses and a public one, and must find them closed.
   - **Self-update:** new registrations pass `--disableupdate`, and runners already registered get `disableUpdate` in their settings file (the runner reports it when its session starts).
   - **Tier ownership:** the first run records the repository whose checkout set the tier up, in `/etc/factory-runner/tiers/<unit>`, and a run from another repository's checkout is refused (remove the file to hand the tier over).
2. **`process/factory.md`** Enablement step 8 says all three. z-sdlc bumps `RUNNER_VERSION` within 30 days of each actions/runner release, since GitHub stops sending jobs to older runners, and each tier's setup runs again from its checkout after the migration that brings the bump.

**Rationale:** The firewall's job is that no factory job reaches the host or the LAN. An address family it didn't cover, a runner binary nobody verified, and a tier any checkout could reconfigure were three ways around it.

---

## 2026-10-13: The factory CI tier is held; host setup never runs a runner-writable file as root

**Origin:** The pilot project's review of the CI tier (software-architect, devops, code-review). The architect rejected running `sudo TIER=ci setup.sh`. Its premise: assume a pull request's code reaches the host as the runner user. Two findings, confirmed against actions/runner v2.338.0, make that premise true:
- **C1, the docker client.** The runner starts the docker client for a step's `docker exec` with the step's whole environment (StepHost.cs), so `LD_PRELOAD` from `$GITHUB_ENV` reaches the host binary first: the guard's `/bin/sh` and python3, or `/usr/bin/docker` itself without a guard. The runner's host-to-container path translation is a prefix match, so a host path to a planted library slips through untranslated.
- **C2, the hooks.** The runner picks a hook's shell with `GetDefaultShellForScript(path, prependPath)` (JobHookProvider.cs), and `$GITHUB_PATH` feeds `prependPath`. So the job-completed hook runs a bash the job chose.

**What happened:** On a persistent runner, job-controlled environment and PATH reach the runner's own host-side processes. That is the runner's design, not a gap in the guard (2026-10-13 entries below). Hardening the guard further would be whack-a-mole, so the tier is held for a design decision.

The review also found a root escalation present in every tier from the start. setup.sh ran `"$dir/bin/installdependencies.sh"` as root whenever `config.sh` wasn't executable, and that directory belongs to the runner user. A compromised runner user could plant the script, and the next setup run would execute it as root. The same script's apt run could upgrade shared libraries on a production host.

**Changes made:**

1. **`bundles/factory/tree/host/setup.sh`**:
   - **Runner libraries:** root installs them from apt, from an explicit list of the runner's Debian dependencies (installdependencies.sh v2.338.0), with `--no-upgrade`, and never runs anything from the runner's directory. This affects every tier, but only does anything on a host missing one of those libraries.
   - **The seccomp profile** is replaced only when it differs, by an atomic rename, so the other tiers' jobs never see it missing.
   - **`TIER=ci` is refused** after `--print-settings` and before any root work, naming this entry.
2. **`bundles/factory/tree/tests/test_host_setup.py`**: the hold.
3. **`process/factory.md`**: "The CI tier" opens with the hold. Enablement step 2 adds `.github/factory/host/reg-token` to what `.gitignore` must cover.

**For CD to decide (the CI tier's design):**
- **A. Disposable per-job runners** (recommended). A root-owned launcher mints a just-in-time (JIT) runner config per job and starts a fresh runner in a throwaway rootless container. Its image is the runner plus the end-to-end toolchain, and the job runs in it (no `container:`). The container is destroyed after one job, so everything C1 and C2 reach is inside it. The runner user, firewall and caps stay the outer boundary. It needs a credential on the host that can register runners: a second GitHub App with only `organization_self_hosted_runners: write`, its key root-only. The container only ever gets the single-use JIT config.
- **B. Untrusted code never reaches the host.** The tier runs only the default branch's code, so its group can be restricted to `ci.yml@refs/heads/main`, a platform-enforced boundary. Pull-request end-to-end tests go to hosted runners, where the per-test CPU need (a server, Postgres, two browsers) starves 2 vCPU. So B means a lighter pre-merge subset plus the full suite after merge, or paid larger runners.
- **C. Harden the persistent runner** (a static first-exec shim, no completed hook, a loader-variable scrub). Residual exposure through the runner's own processes; not recommended.

The guard, hooks and check timer stay in the tree, held, as design inputs. The review's findings on them (service-container start TOCTOU, fail-closed ordering, the check not killing in-flight jobs, the `_PipelineMapping` redundancy, the exec environment allowlist, a stricter network regex, `..` tests) are recorded for whichever design follows.

**For CD, all tiers (proposals, nothing changed):**
- **IPv6.** The firewall and the isolation probe are IPv4-only, so a host's global IPv6 addresses and its LAN's global prefix aren't blocked. The simplest sound fix rejects all IPv6 egress for factory users, since IPv4 reaches everything the jobs need.
- **`--disableupdate`.** It would pin the runner to setup.sh's verified version, at the cost of a bump within 30 days of each runner release.
- **One checkout per tier.** Run each tier's setup from one designated checkout: its host.conf caps that tier (the pilot project now defaults its host.conf to `TIER=ci`).

**Rationale:** A boundary has to hold against what the runner itself does with a job's input. The fix that applies everywhere (root never executing what the runner user can write) goes in now. The CI tier waits for a design that puts the runner's own processes inside the disposable boundary.

---

## 2026-10-13: The factory's seeded CODEOWNERS test works in a repository with Git LFS

**Origin:** The pilot project's first hosted CI run of the factory checks (its fix is c7892b62 there).

**What happened:** The seeded `tests/test_codeowners.py` replays the publish path on a local `git clone --depth 1 --no-local` of the CI checkout (`RealChangelog`). In a repository that tracks files with Git LFS, `actions/checkout` leaves them as pointers, and git-lfs on the runner then tries to fetch their objects from a "remote" that has none. The clone exits 128 ("remote missing object"). The incubator has no LFS, so it never saw this.

**Changes made:**

1. **`bundles/factory/seed/tests/test_codeowners.py`**: the test's git calls (`run()` and `RealChangelog.git()`) set `GIT_LFS_SKIP_SMUDGE=1`; the test never reads LFS content. A seed: new projects get it, and an existing project takes the change by hand (the pilot project has it).

**Rationale:** A project's own files decide whether it uses LFS. A seeded test has to pass in either case.

---

## 2026-10-13: The factory CI tier holds against a hostile job definition

**Origin:** The pilot project's software-architect reviewed the CI tier. A `pull_request` run executes the pull request's own workflow, and the CI group can't be workflow-restricted (pull requests' merge refs). So for a pull request from a branch, the workflow policy is a merge gate, not an execution gate, and a job definition on the tier can be hostile (`container.options: -v …`, a new workflow on the label). The review asked for ephemeral runners or wiping between jobs, runner credentials kept from job containers, daemon defaults, a recurring isolation probe and no shared host caches. It also found `*.csproj.user` and a root `dotnet-tools.json` missing from `dotnet-node`'s CODEOWNERS list.

**What happened:** Read against the runner's source (actions/runner v2.338.0):
- **The runner's docker calls.** `DockerCommandManager` builds one options string and splices the job's `container.options` into it verbatim, and a job's `container.volumes` become `-v` too. docker/cli stops reading options at the image (`SetInterspersed(false)`).
- **What a job can reach.** Job containers get the whole work directory read-write. The runner's credentials sit outside it, reachable only through a mount the job adds.
- **What persists between jobs.** `ActionManager` deletes `_actions` at every job start and `_temp` is recreated, but `_tool` and the workspaces persist. So does `_PipelineMapping`, which `PipelineDirectoryManager` joins to `_work` unchecked when the next job starts, before its hooks run.
- **Steps' secrets.** A step's environment, secrets included, reaches `docker exec` through the CLI's own environment (`-e KEY`).
- **Mid-job containers.** `docker run` (docker:// steps, container actions) mounts runner directories mid-job, after the job's code could have swapped one for a symlink.

**Changes made:**

1. **`bundles/factory/tree/host/docker_guard.py`** (new): the CI tier's runners reach docker only through it.
   - **What passes:** the runner's own commands, exact forms only.
   - **Mounts:** only the runner's own directories, by exact path with no symlink below them, or anonymous volumes.
   - **Refused:** any option it doesn't know (`--env-file`, `--cidfile` and the rest), every privilege and namespace option, other networks, published ports, and other security options. Those must stay a pair with the policy's `ALLOWED_OPTIONS`. It also refuses `docker run` and `docker build`, so no `docker://` step or Dockerfile action runs on the tier.
   - **What it forces:** `no-new-privileges` on every container, and docker always against the instance's own daemon. Every command but `exec` gets a minimal environment.
2. **`bundles/factory/tree/host/ci_job_hook.sh`** (new): the job-started hook deletes `_tool` and empties the workspaces, keeping the directories the runner made for the job. The job-completed hook deletes `_tool`, the workspaces and `_PipelineMapping`. They work in the rootless daemon's user namespace, for files owned by subordinate IDs. `reset` deletes the whole work directory as root.
3. **`bundles/factory/tree/host/setup.sh`** (`TIER=ci`):
   - **Installs:** the guard, the hook and a root-owned probe, under `/usr/local/lib/factory-runner`. Each instance gets root-owned settings (`/etc/factory-runner/factory-ci/N.json`) and wrappers, and its `.env` puts the guard first on PATH with both hooks.
   - **The runner unit:** wipes the work directory as root before every start.
   - **The check timer:** `factory-ci-check.timer` runs every 6 hours. It checks the firewall, the slice caps, the isolation probe from a container (host, LAN and host socket closed, internet open; a failed pull of the probe's image says so), and each instance's PATH, hooks and guard, which must refuse a mount of the runner's own directory. A failure stops `factory-ci@*`, which stays stopped until someone starts it again. Setup's last step is the check's first run, so a misconfigured tier never takes a job.
4. **`bundles/factory/tree/tests/test_docker_guard.py`, `test_ci_job_hook.py`** (new): the runner's own argv (job container, exec, `--config` pull and login, networks) passes; every hostile variant is refused; the guard's environment and host are checked. The hooks' modes are tested on a temp tree, and bad paths and a missing pid file are refused.
5. **`process/factory.md`**: "The CI tier" gains the threat model (merge gate against execution gate), the guard, hooks and check, the docker:// and Dockerfile-action ban, no host paths, and ephemeral runners as CD's call. They need a credential on the host that can register runners, and the factory App lacks that permission. `dotnet-node`'s CODEOWNERS list gains the project files' `.user` files and a root `dotnet-tools.json` (with the seeded test and the proof's CODEOWNERS).

**Rationale:** The factory's own pool keeps hostile workflows out by its workflow restriction. The CI tier can't, so it enforces at the one place every job definition passes through, the runner's docker commands. It also leaves nothing on disk for the next job.

---

## 2026-10-13: A factory CI tier: isolated self-hosted runners for a project's own CI jobs

**Origin:** The pilot project. CD's decision for its pull-request end-to-end jobs (Playwright, against the real server and Postgres) was a dedicated, isolated CI runner tier on the runner host, built the factory's way, with no paid larger runners, and with pre-merge end-to-end tests kept for factory PRs. They had moved off 2-vCPU GitHub-hosted runners because two browsers starved the CPU, and ran on an unisolated self-hosted runner, which the workflow policy refuses.

**What happened:** CD asked for the tier's runner group to be restricted to the project's CI workflow. GitHub's runner groups pin each selected workflow to a branch, with no wildcard ([docs](https://docs.github.com/en/enterprise-cloud@latest/actions/hosting-your-own-runners/managing-self-hosted-runners/managing-access-to-self-hosted-runners-using-groups)). A `pull_request` run comes from the PR's merge ref, so a `ci.yml@refs/heads/main` entry never matches it and its jobs would wait forever. That restriction can't coexist with pre-merge tests, so the CI group is restricted to the repositories that use it. The isolation lives in the runners (their own user, firewall and caps, a job container required) and in the policy's hold on the label. `factory-pool` keeps its workflow restriction: agent workflows run from events on the default branch. This, and the Chromium point in item 4, are decisions for CD to confirm.

**Changes made:**

1. **`bundles/factory/tree/host/setup.sh`**: `TIER=ci`. User `factory-ci`, nft table `factory_ci`, firewall unit and file, runner unit `factory-ci@N`, names `<prefix>-ci-N`, all suffixed for a second organization. Label `runners.ci`; group `runners.groups.ci` (default `factory-ci`), computed per tier now. Caps from host.conf's `CI_RUNNERS` (2), `CI_MEMORY_HIGH` (12G), `CI_MEMORY_MAX` (16G) and `CI_CPU_QUOTA` (800%), for the tier's runners together. Otherwise the strict tier's setup: firewall (internet, no host or LAN), rootless Docker, isolation self-check from inside a container, job container required. A `factory.json` without `runners.ci` is refused with the reason.
2. **`bundles/factory/tree/bootstrap.py`**: once a workflow runs on `runners.ci`, the CI group, created with the repository and without a workflow restriction. An existing CI group restricted to workflows is reported with why it would strand pull requests, and left to CD.
3. **`bundles/factory/tree/workflow_policy.py`**: CI-tier rules for any job on the label. It must be in one of the project's own workflows (never a factory one), run no agent, and run in a container (the existing rule: no service containers). It needs explicit read-only permissions and checkouts with `persist-credentials: false`. It holds no secret and no job token, except the job token as the container's pull credentials. `systempaths=unconfined` comes only with the factory seccomp profile. The label counts as a factory label, so it is never a hosted label or exemptible.
5. **`process/factory.md`**: Enablement step 8 runs `TIER=ci`. Step 10's "The CI tier" covers the setup order (bootstrap creates the group before setup registers into it), why the group isn't workflow-restricted, the job rules, the seccomp profile as allowed but not required, and capacity. Docker's default seccomp is stricter, and enough for a browser run without its own sandbox, which is Playwright's default. Chromium's sandbox under `seccomp-bwrap.json` wasn't tested.
5. **`render.py`** treats `runners.ci` and `runners.groups` as run-time settings. **Seeds:** `factory.json` gains `runners.ci: factory-ci`, and `host/host.conf` the `CI_*` settings. **Tests:** `test_host_setup.py` (the tier's names, caps, group, second organization, an old `factory.json`), `test_bootstrap.py` (the group made only once a workflow uses the label, without a workflow restriction; a restricted one left to CD), `test_render.py` (a compliant CI-tier job, each rule broken, a factory workflow on the label).

**Rationale:** End-to-end suites need more machine than GitHub's standard runners, and pre-merge they run a pull request's code, agent-written for factory PRs. The factory already knows how to run untrusted code on its own hardware: a firewalled user, rootless Docker, a container per job, and nothing in the job worth taking. The CI tier is that, for the project's CI, without the agent machinery.

---

## 2026-10-13: The factory's workflow policy scans local actions, and names its exceptions in factory.json

**Origin:** The pilot project (CD: "fix the checker upstream"). The policy, which Enablement step 10 makes required CI over every workflow in a repository, refused 6 jobs in the project's own `ci.yml`. Two refusals were for a local composite action the policy refused rather than read. Four were for the end-to-end jobs on a self-hosted runner outside a container. CD's runner choice for those jobs (GitHub-hosted, possibly larger runners, or an isolated self-hosted runner) is still open, so the checker had to support either without loosening anything.

**What happened:** A blanket rescoping (checking only the factory's own workflows) would have stopped the policy from catching a newly added self-hosted PR job, so each exception is named instead. The new settings live in a `policy` block in `factory.json`, which CODEOWNERS covers through `/.github/` and only `workflow_policy.py` reads.

**Changes made:**

1. **`bundles/factory/tree/workflow_policy.py`**:
   - **Local actions** (`uses: ./…`) resolve in the repository and are scanned. A composite action's steps join the calling job's, nested ones too, so every step rule reads them: docker, direct Claude Code, the agent jobs' checks, and the OAuth, App-key and fixture-secret confinement. Refused: a docker or JavaScript action, a path with no `action.yml` or outside the repository, a ref, an action that uses itself, nesting deeper than 8, and an agent step inside one. An agent job still runs no local action at all, as before.
   - **`policy.hosted_labels`**: the organization's own GitHub-hosted runner labels count as hosted, wherever the policy asks (the container rule, the App key's job, the fixtures job). Refused, regardless of case: a label GitHub gives every self-hosted runner (`self-hosted`, `linux`, `windows`, `macos`, `x64`, `arm`, `arm64`), a factory runner label, and anything that isn't a label.
   - **`policy.self_hosted_exemptions`**: exact `{workflow, job, reason}` entries. They lift only the container rule, and only for one of the project's own jobs. Never a factory workflow, a job on the factory's runners or an agent job, and never with a reason under 20 characters. An entry that names no job, or a job that runs hosted, is a violation, so the list stays exactly what it lets through. Each use prints a CI notice.
2. **`bundles/factory/tree/render.py`**: the `policy` block, like `stack`, is read at run time, not by a template.
3. **`bundles/factory/seed/factory.json`**: the empty `policy` block, with its `_doc`.
4. **`bundles/factory/tree/tests/test_render.py`**: `ProjectWorkflows`, run in a repository laid out as GitHub's: nested composite actions scanned, each unscannable kind refused, a local action in an agent job refused, the factory's secrets refused inside a local action, the organization's labels, an exemption lifting one named job and not a new one, an exemption never reaching the secret rules, and each exemption that can't hold.
5. **`process/factory.md`**: Enablement step 10 says the policy scans local actions, and when a project's own CI needs `policy.hosted_labels` or an exemption.

**Rationale:** The policy reads every workflow so that a job someone adds later falls under the factory's rules by default. Exceptions now live in a reviewed file with reasons, and the checker refuses any that stop being true. The secret rules have no exceptions at all.

---

## 2026-10-13: Factory Enablement: what CODEOWNERS must cover per profile, and the project's own CI

**Origin:** The pilot project's Enablement review. That project's session found that none of the files .NET and pnpm load just because they exist were code-owned, and that its existing CI would run factory PRs' code next to a secret.

**What happened:** Two of the factory's protections rest on CODEOWNERS covering every file a stack's tools load by existing. A revise or continued run installs a factory branch's dependencies outside the sandbox (`install.sh`: `dotnet restore`, `pnpm install`). The only guard there is `factory_branch.sh check` refusing any change to a CODEOWNERS path. The same files decide what the project's CI does with a factory PR. Enablement step 9 said "the test and build configuration" and nothing more specific. For .NET that set is wide: a project file can hook a target into restore, and any `.props`/`.targets` it imports can too. And factory branches live in the repository, so `pull_request` CI on a factory PR gets the repository's secrets. In the pilot project, the build step (PR code) ran before the step holding `SLEEVED_API_KEY`, and the end-to-end jobs ran on a self-hosted runner outside any container. Running the workflow policy on that repository found 6 violations in its own `ci.yml`, which Enablement step 10's required check would have hit on the first PR.

**Changes made:**

1. **`process/factory.md`** § Stack Profiles: "What CODEOWNERS must cover, per profile", the files each profile's tools load just because they exist, at any depth and in every casing a tool accepts. python-node: requirements, pyproject, setup, pytest and tox config, conftest, sitecustomize. dotnet-node: `*.csproj`, `*.props`, `*.targets`, `*.rsp`, the solution files, `global.json`, `nuget.config` in its three casings, the tool manifest, runsettings, `xunit.runner.json`, `.editorconfig`, `.globalconfig`. Node in both: `package.json`, `.npmrc`, and each package manager's own lockfile and files. Enablement step 9 points at it. Step 10 says to run the policy (which reads every workflow) before making it required, and warns that the project's existing CI runs agent-written code. Every job that builds, tests or lints a PR's code therefore holds no secret before or after it, uses `persist-credentials: false` and a read-only token, and runs on a hosted runner or in a container. A job that needs a secret runs the default branch's code.
2. **`bundles/factory/seed/tests/test_codeowners.py`**: `test_the_profiles_build_files` checks sample paths from the profile's list in the project's two directories (`factory.json`'s stack). New projects get it; existing projects keep their own copy.
3. **`.claude/skills/zsdlc-import-factory/scripts/import_factory.py`**: the proof's Enablement-shaped CODEOWNERS covers both profiles' lists (and names Enablement step 9, not 7).

**Rationale:** "The test and build configuration" left each project to rediscover which files a toolchain executes by convention. The factory's own install step and the project's CI both depend on that list, so the profile that brings the toolchain now names it, and the seeded test holds a new project to it.

---

## 2026-10-13: Factory fixtures: a hosted job hands secret-sourced test fixtures to the agent job

**Origin:** The pilot project. Four of the pilot project's tests need card-art fixtures that CI fetches with a secret (`SLEEVED_API_KEY`), and the implement sandbox has neither the network nor the secret, so the `dotnet-node` profile left them out (`Category=External`). CD asked whether the factory could fetch the art itself ("can we wire this in as a service?"), chose option 3 of five (CD, 2026-10-13: a hosted fixtures job that hands an artifact to the agent job), and approved D2 rule 7 for it.

**What happened:** A service (`services.json`) was the wrong tool. It would have put a masked credential and two egress hosts into the code-writing stages, against the planning-only services rule (CD 2026-10-10) and D2 rule 2's empty network for implement. The chosen shape keeps the secret off the self-hosted host entirely. It is CI's own three steps (restore the cache, fetch on a miss, upload) in a job on a GitHub-hosted runner, and the agent job only downloads the result. Two GitHub Actions details shaped the templates. A job whose upstream job is skipped may be skipped too unless its condition says otherwise, so `publish` now states its own condition, as `report` already did. And an expression like `secrets.` with an empty name breaks the whole workflow, so the secret is read as `secrets['NAME']`, which stays valid when a project has no fixtures.

**Changes made:**

1. **`bundles/factory/tree/templates/factory-implement.yml`, `factory-revise.yml`**: a `fixtures` job, skipped when `fixtures.path` is empty. It checks out the default branch, restores `path` with `actions/cache` (v6.1.0) under `cache_key-<hashFiles(key_files)>`, and on a miss installs `apt` and runs `run` with the secret exported under its own name. Then it refuses fixtures that contain the secret (plain or base64) and uploads them as `factory-fixtures`. The agent job `needs` it, runs unless it failed, and downloads the artifact into `path` before the agent starts. `publish` states its condition explicitly. `report-failure` names a failed fixtures job.
2. **`bundles/factory/tree/render.py`**: `%{key?}` is an optional setting, which renders empty when `factory.json` doesn't have it. A project installed before the `fixtures` block keeps rendering without editing its settings.
3. **`bundles/factory/tree/workflow_policy.py`**: the fixtures job kind (a factory workflow's job named `fixtures`; a project's own `ci.yml` may use the name). It must be in the implement or revise workflow, on a GitHub-hosted runner, with no agent, container, environment or outputs. Its permissions are exactly `contents: read`, it checks out the default branch once without persisted credentials, and it uses only the checkout, cache and upload-artifact actions. Its one secret appears only as `${{ secrets['NAME'] }}` in a run step's `FIXTURE_SECRET`. No other job, and no workflow env, may reference that secret. `factory.json`'s fixtures values are checked for anything that would change the workflow text they render into: an expression, a quote, `..`, or a path without its command and cache key.
4. **`bundles/factory/seed/factory.json`**: the `fixtures` block, empty (path, run, secret, apt, cache_key, key_files), with its `_doc`.
5. **`bundles/factory/tree/tests/test_render.py`**: optional placeholders; a project without the block renders skipped fixtures jobs; a project with one renders them, names the secret only in the fixtures job, and passes the policy. The policy refuses the secret in an agent job, a factory-branch checkout, a self-hosted runner, outputs, another action, another secret, and settings that would change the workflow.
6. **`process/factory.md`**: D2 rule 7 (CD's sentence, with how the job does it). Enablement step 2 points at the `fixtures` block, and step 7 lists its secret as a read-only repository secret.

**Rationale:** The factory's boundary is that an agent job holds no credential beyond its own read-only token. Test fixtures that need a secret were the first thing that boundary kept out of a factory run, and the answer keeps the boundary: the privileged fetch happens in a trusted job, and only its non-secret result crosses over, as D1 already does for writes.

---

## 2026-10-13: A second factory stack profile, dotnet-node (.NET 10 and pnpm/Vite)

**Origin:** The pilot project (its session, at CD's request), which is .NET 10 with a pnpm/Vite web client, is installing the `factory` bundle, and its only profile was `python-node`. Under the pilot rule (CD, 2026-10-12) the fix goes straight into the bundle code.

**What happened:** A profile was written from `python-node` and proven against a clean archive of the pilot project in a local stand-in for the implement sandbox (the job image with no network, a read-only root, no HOME and a seccomp filter refusing `socket(AF_UNIX)`). That run found what the sandbox does to .NET. MSBuild's worker nodes talk over Unix sockets, so a solution's build fails in under a second with "Build FAILED, 0 errors" and leaves orphaned workers. No environment variable, SDK `MSBuild.rsp` or root `Directory.Build.rsp` overrides the `-maxcpucount` the dotnet CLI passes; only an explicit `-m:1` works, and `dotnet run` and `dotnet ef` ignore it. With `-m:1`, 5,565 of the pilot project's 5,573 tests pass there (4 are skipped, and the 4 that fail are card-art cases that need a secret), and tsc, vitest, the Vite build and both of its bundle gates pass too. `eslint .` fails on `scripts/*.mjs` and `perf/*.mjs` alone, which the pilot project's own lint never covers. With no HOME, `dotnet restore` writes NuGet's data into the working directory (`.local/share/NuGet/`), an untracked file that would stop the run's publish; `XDG_DATA_HOME` moves it. A second run started from a git repository and applied the asks to the pilot project (the card-art cases tagged `External`, eslint without `scripts/` and `perf/`, `.factory/` ignored). In it install, `verify probe` and `verify` all pass, `git status` stays empty, and no process outlives a command. It also showed a gap that predates the profile. Every job writes `.factory/` into the workspace, and the publish step refuses untracked files. The incubator gitignores `.factory/`, but Enablement never said to.

**Changes made:**

1. **`bundles/factory/tree/profiles/dotnet-node/`** (new): `Dockerfile` (python:3.12-slim-bookworm, because the plan and smoke templates call `/usr/local/bin/python3` by path; the .NET 10 SDK copied from `mcr.microsoft.com/dotnet/sdk:10.0` with `libicu72`; Node 22; pnpm 10.33.0 as a package, not corepack; Postgres 16 and pgbouncer). `install.sh` (`dotnet restore`, `dotnet tool restore` when there is a tool manifest, `pnpm install --frozen-lockfile`; .NET's home, the NuGet packages, the data directory (`XDG_DATA_HOME`) and the pnpm store go in `.factory/`; it sets no-node-reuse, no shared compilation, no telemetry or first-run certificate, and NuGet audit off in the sandbox). `test-services.sh` (Postgres only, the same lockdown checks, and a `ConnectionStrings__DefaultConnection` line). `with-test-services` (ports 5432 and 6432). `verify` (areas `dotnet` and `node`, plus `probe`; `-m:1` on every build; tests in the categories `Nightly` and `External` left out; `--print` tells the agent the `-m:1` rule).
2. **`bundles/factory/tree/tests/test_agent_job.py`**: `VerifyDotnetNode` covers the new profile's commands, areas and failures. The `Freeze` test reads the project's profile from `factory.json` instead of naming `python-node`; before this, it failed in any project on another profile, and these tests are required CI (Enablement step 10). All 269 tests pass in a project on `dotnet-node`.
3. **`process/factory.md`**: "Limits of this version" names both profiles. § Stack Profiles gains a table of the two profiles and what each needs of a project, says why `verify` leaves a build script's own gates to CI, and covers the sandbox's `-m:1` rule and end-to-end suites. The `stack.python`/`stack.node` slots stay, renamed only when a stack doesn't fit two directories, because renaming them changes every project's `factory.json`. Enablement step 2 requires `.gitignore` to cover the env file and `.factory/`, and says to render after choosing the profile: `factory-image` builds the chosen profile's `Dockerfile`, so the pilot project's render check failed until it re-rendered.

**Rationale:** The second stack is where the factory learns what "one kind of project" really varies in. The sandbox's Unix-socket block is invisible to Python and npm but breaks MSBuild silently, and only a run that imitates the sandbox finds it before a paid agent run does. Proof on a real runner is still `factory-smoke`, in the pilot project's Enablement.

---

## 2026-10-13: The factory import's patterns name no host

**Origin:** the import tool's rules, public in z-sdlc, listed the incubator's runner host by name as a pattern to flag; CD asked for it to go.

**Changes made:**

1. **`.claude/skills/zsdlc-import-factory/import.json`** — the host name is out of `specific`; private and VPN address ranges and home directories still catch host-specific text an import would add.

**Rationale:** a public file shouldn't name a private machine, even as a pattern. Release type: patch.

---

## 2026-10-12: One factory runner host serves several organizations

**Origin:** a second organization's factory will share an existing runner host rather than need its own machine (CD: "change setup.sh").

**What happened:** `host/setup.sh` used fixed names for its users, firewall tables and services, so a host ran one organization's runners; setting it up for a second would have reused the first's users and runner directories. Imported from quantile 6251b8c..07d9441.

**Changes made:**

1. **`bundles/factory/tree/host/setup.sh`** — `RUNNER_INSTANCE` (in `host.conf`) names a second organization's runners: users `factory-runner-<instance>` and `factory-planner-<instance>`, their own nft tables, firewall units and runner services, each isolated from the others as from the host. Without it the names are as before. Setup refuses, before changing anything, a runner directory registered to another organization; new runner users get subordinate IDs above every range already given out, not a fixed block that could collide on a fresh host; replacing the shared seccomp profile says so.
2. **`bundles/factory/seed/host/host.conf`** — documents `RUNNER_INSTANCE` and that each organization's limits come out of the same host.
3. **`bundles/factory/tree/tests/test_host_setup.py`** — the instance names, refused names, and the ownership guard.
4. **`process/factory.md`** — Enablement step 8: a host can serve several organizations; a planning database port is only ever the organization's own.
5. **`.claude/skills/zsdlc-import-factory/scripts/import_factory.py`** — a copy of `process/factory.md` or a skill that the incubator committed from z-sdlc (`--to-incubator`) is recognized by z-sdlc's history, not reported as an edit made in the incubator; with a test.

**Rationale:** runner hosts are the costly part of the factory; letting organizations share one, each confined as strictly as from the host itself, removes the need for a machine per organization. Release type: minor (a new host setting).

---

## 2026-10-12: factory.md's Enablement starts from zero, and says what a stack profile is

**Origin:** with the bundle carrying everything an organization needs (the entry below), its Enablement still assumed Endless Galaxy's App, image, echo service and runners already existed (CD: the factory is an abstraction for anyone). Checking GitHub's documentation for the plan the factory needs corrected an earlier answer: a free organization isn't enough.

**Changes made:**

1. **`process/factory.md`** — Enablement starts from an organization (the runners are an organization runner group's), on GitHub Team or above for a private repository (environment secrets, `main`-only environments and rulesets), and says the production tier's required reviewer on a private repository needs Enterprise. New steps for the job image, the echo service, the App (`create_app.py`) and the runner host (`host/setup.sh`, `host.conf`); `bootstrap.py --apply` becomes its own step, after the placeholders are filled. The planning tier's database is optional. A new Stack Profiles section says what a profile's five files do, and that the interface keeps `python-node`'s shape until the first other profile generalizes it. The install table and limits match the bundle.
2. **`bundles/factory/`** — imported from quantile c6520ae..6251b8c: `create_app.py` and the tests cite the new step numbers; `create_app.py` writes the App's private key to the home directory by default, outside any checkout; `bootstrap.py` compares with the seed's exact placeholders, so an organization named like one isn't locked out. The seeded `planning.json` says its database is optional, and the seeded `tests/test_codeowners.py` cites step 9.

**Rationale:** Enablement is the one path a new organization follows, so it has to cover everything that path needs, in an order where each step has what it uses. Release type: patch.

---

## 2026-10-12: The factory bundle sets up from zero: host setup, the App, the echo service, placeholders

**Origin:** the factory is meant to be usable by anyone who installs z-sdlc, not only by CD's organization (CD). The bundle assumed Endless Galaxy's App, job image, echo service and runner host, and the host setup wasn't in it at all.

**What happened:** imported from endless-galaxy-studios/quantile ec4b0d9..c6520ae. Quantile's commits made each piece of the factory read the project's own settings, and the import proof (an empty project with the seed's placeholders) found that the host setup stopped outside a checkout with an `origin`; fixed in quantile and imported.

**Changes made:**

1. **`bundles/factory/seed/factory.json`** — `app`, `image` and `smoke.echo_host` are placeholders (`your-factory-app[bot]`, `ghcr.io/your-org/factory-job`, an all-zero digest, `echo.example.invalid`) instead of Endless Galaxy's values; the runner labels and environment names stay as shared defaults.
2. **`bundles/factory/tree/bootstrap.py`** — checks first that `factory.json` names the project's own App, image and echo service, and applies nothing until it does, naming the Enablement step that fills each.
3. **`bundles/factory/tree/create_app.py`** (new) — creates the factory's GitHub App in an organization through GitHub's manifest flow, with exactly the four permissions `bootstrap.py` checks and no webhook; writes its bot user into `factory.json` and its private key to a new mode-600 file.
4. **`bundles/factory/tree/echo/`** (new) — the echo service smoke calls: `worker.js` for Cloudflare Workers, `server.py` for any container host behind HTTPS.
5. **`bundles/factory/tree/host/setup.sh`**, **`seccomp-bwrap.json`** and **`bundles/factory/seed/host/host.conf`** (new to the bundle) — the runner host setup: runner labels and group from `factory.json`, the host's own settings (organization, home directory, LAN resolver, probe ports, a planning database port, runner counts and limits) from `host.conf`, each with a default; `--print-settings` resolves them without root. The production tier's host scripts stay per project.
6. **`bundles/factory/tree/planning-services.sh`**, **`templates/factory-plan.yml`**, **`templates/factory-revise-doc.yml`** — the planning database is optional (D3): with none in `planning.json`, the plan and revise-doc stages run without one.
7. **`bundles/factory/tree/templates/factory-smoke.yml`**, **`implement_tools_check.py`** — smoke's write probe uses directories it creates, not one project's layout.
8. **`bundles/factory/tree/tests/`** — the tests read the project's own `factory.json` instead of Endless Galaxy's App and values, so every adopter's CI runs them unchanged; new tests for the App creation, the echo server, the host settings and the optional planning database.
9. **`.claude/skills/zsdlc-import-factory/`** — `host/` is bundle code except the production tier's two scripts, and `host/host.conf` is a seed. A file z-sdlc's history never had (excluded at the last import, bundle code under today's rules) is reported as added, not as z-sdlc's removal; with a test. The home-directory pattern no longer matches `api.github.com/users/`.

**Rationale:** an adopter now fills four placeholders with its own App, image and echo service, each made by a script or file in the bundle, and sets up its runner host from the same checkout; nothing in the bundle presumes Endless Galaxy. Release type: minor (new command surface: `create_app.py`, the host setup).

---

## 2026-10-12: Public and generic: project-internal material leaves z-sdlc

**Origin:** z-sdlc is public and for anyone, and the factory is meant to be an abstraction every adopter can use (CD). A review of what z-sdlc publishes found no credentials, but it did find CD's own projects' internals: a runner host's network addresses in the factory's smoke template, the factory's design record (one project's hosts, operations, costs and history), another project's product material, and private projects named as examples in files every project installs.

**Changes made:**

1. **`process/factory.md`** — each of D1-D5 gains a Why section (the context and the options considered), written for any adopter. The factory's design record and rollout plan, which held one project's operations, leave `docs/current_work/ideas/` for CD's private documentation.
2. **`bundles/factory/`** — smoke's isolation probe takes the runner host's own addresses from `factory.json`'s new `smoke.host_probes` (empty in the seed) and always adds the default Docker bridge and rootless gateways; the template no longer carries one host's addresses. Comments and test fixtures that named a host or project are generic, and code cites `process/factory.md` instead of the design record.
3. **Installed files** — `knowledge/architecture/model-tier-strategy.yaml`'s survey, two design knowledge files' sources, the examples in `process/production-gates.md` and `process/deliverable_lifecycle.md`, `skills/sdlc-migrate`, `skills/sdlc-audit/references/session-reading.md`, and `templates/pr_description_template.md` (its worked example is now an orders API) no longer name private projects or people.
4. **`docs/current_work/ideas/`** — the two pending handoffs (an ADR supersession gate, and option previews for `sdlc-explain`) keep their proposals without the source projects' details; the 155 KB reference page from another project is removed. `changelog-archiving_design.md` cites its numbers without naming projects.
5. **Framework-development tooling** — the adapter-installation audit says "the target" for the project it audits; the import tool flags private and VPN address ranges and home directories instead of names.
6. **`skeleton/contract_changes.yaml`** — 0019 and 0020's `changelog_ref` match the factory debut's heading; descriptions don't name projects.

**Rationale:** what a public framework ships, and what its examples teach, should hold for any project; CD's own projects belong in CD's private records. Release type: patch.

---

## 2026-10-12: zsdlc-import-factory: importing the factory from quantile is a command

**Origin:** CD decided (2026-10-12) that quantile incubates the software factory and z-sdlc imports it, and asked for the import tool proposed then.

**What happened:** the session that built the `factory` bundle imported it from quantile by hand five times. Each time, new files had to be remembered and new seed settings added by hand. Quantile's copy of `process/factory.md` fell a clause behind z-sdlc's, and the guard tests carried quantile's own CODEOWNERS into the bundle. The proof that an import installs and works lived in a throwaway script.

**Changes made:**

1. **`.claude/skills/zsdlc-import-factory/`** (new, source-only) — `SKILL.md` (report, apply, prove, record), `import.json` (which of quantile's `.github/factory/` files are seeds, which are excluded, settings whose keys are project data, patterns of quantile-specific text, the last imported commit), and `scripts/import_factory.py`. The script reads quantile at a commit, never its working tree. It reports bundle code added, changed and removed; JSON seed settings the bundle's seeds lack; text seeds quantile changed; quantile-specific text an import would add; and whether quantile's copies of the bundle's skills and process doc still match. `--apply` writes the bundle code and records the commit. Since later reports compare against that commit, it refuses while a [fix first] item is open (a missing seed setting, a quantile edit to z-sdlc's text). An added or removed file, quantile-specific text or a changed text seed needs `--accept`. `--prove` installs into a clone of quantile and into an empty project, then renders every template, checks the policy and runs the tests. `sdlc-reviewer` found that applying could hide open items. That's fixed in the script, and its other findings are fixed in the skill.
2. **`tests/test_import_factory.py`** (new) — 19 tests against fixture repositories, including a z-sdlc fix kept and handed to quantile, a file z-sdlc added, a conflict merged in quantile, and a file quantile deleted.
3. **`CLAUDE.md`** — the `factory` bundle is imported from quantile. Edited here instead: the skills, `process/factory.md`, the seeds, and a fix found in a project that installed the bundle, which goes straight into the bundle code (CD, 2026-10-12, for the ChronoCore pilot).

Because of that last rule, the script compares each bundle code file three ways: quantile now, the bundle now, and quantile at the last import. Quantile's changes are imported. z-sdlc's own changes are kept, listed as `ahead`, and `--to-incubator` writes them (and newer skills and process docs) into quantile's working tree to commit there. A file changed on both sides is a conflict: merge in quantile, then `--apply --accept`. The proof installs the bundle with z-sdlc's own changes kept.

**Proof:** against quantile `3b1ba7d` the report finds the bundle in sync and the proof passes (17 workflows, policy, every test). `import.json` records `3b1ba7d` as the last import.

**Rationale:** the pilot will bring changes from two directions; every import now sorts, checks and proves the same way. Release type: patch (framework-development tooling; nothing installs into projects).

---

## 2026-10-12: Debut the factory bundle: the software factory, promoted from quantile

**Origin:** the factory's rollout (`docs/current_work/ideas/software-factory_rollout-design.md`). The software factory incubated in quantile (F13): issue-driven agent stages from triage to a draft PR, on self-hosted runners, with CD approving every plan, merge and production step. Steps 1-3 made it installable: shared scripts, workflows rendered from a per-repository `factory.json`, and the `python-node` stack profile. Step 4 moves it into z-sdlc as an opt-in bundle, with its design rules promoted to a process doc (F22); step 5 adds the GitHub setup. CD decided (2026-10-12) that quantile keeps incubating it and z-sdlc imports it, and that a fix found in a project that installed the bundle goes straight into z-sdlc.

**What happened:** before the release, the bundle met quantile's live runs. D17, the first live rollback gate, found that the deploy check refused the factory's own job image under `.github/`. Moving the guard tests upstream found that a project without a production tier could publish no plan. Renaming the org's runner groups showed that a runner-group API update can empty a group's repository list. Smoke's stand-in service, httpbin.org, failed it for an afternoon. Each is fixed here.

**Changes made:**

1. **`bundles/factory/tree/`** — the factory's code as quantile has it (83 files): the scripts, guards, schemas, tool policies, sandbox settings, workflow templates, `render.py`, `workflow_policy.py`, the `python-node` profile, `bootstrap.py` and the tests. Installed at `.github/factory/` and refreshed on every migration. The guard tests use a sample CODEOWNERS and operations catalog, so they ship upstream; the publish guards treat a missing catalog as no production tier. `bootstrap.py` checks a repository's GitHub setup against Enablement and, with `--apply`, creates the labels, environments and runner-group entries (secrets, the App, CODEOWNERS and the ruleset stay report-only). Smoke's injection probes call `factory.json`'s `smoke.echo_host` instead of httpbin.org.
2. **`bundles/factory/seed/`** — what becomes the project's, written once where absent: `factory.json` (Endless Galaxy's shared defaults, including `smoke.echo_host`; the `stack` block is set per project), `planning.json`, `services.json`, `triage-policy.md`, a short `README.md`, and `tests/test_codeowners.py` (the project's CODEOWNERS against the guard). Not in the bundle: quantile's production tier (the broker, its operations and their tests), its host setup and its Django-specific database access list.
3. **`skills/sdlc-triage`, `skills/sdlc-implement`, `skills/sdlc-revise`** — the stage skills, made generic. Project specifics moved to the project's `.github/factory/triage-policy.md`; the App's login comes from `factory.json`, and commands and test services from the stack profile. An `sdlc-reviewer` pass found 7 major and 15 minor findings; two minors are left as follow-ups (the thread-reading rules repeated across the three skills, and where the sandbox paragraphs sit).
4. **`process/factory.md`** — D1-D5's rules, forbids, costs and revisit-when, the label set and Enablement. D4 rule 13: no infrastructure pattern applies under `.github/`, whatever a file there is called. D4 rule 16: without a production tier a plan has no gates, CD's included. Enablement names the shared runner group `factory-pool` and the per-project `factory-pool-<project>-prod`, gives the runner-group API's rule, and points steps 2 to 8 at `bootstrap.py`.
5. **`skeleton/manifest.json`** — `bundles.factory`; bundles may now carry `tree`, `seed`, `render` and `requires` (`skeleton/contract_changes.yaml` 0019; the debut is 0020). `sdlc-initialize` and `sdlc-migrate` install trees and absent seeds, run the render, hash tree files (never seeds) and offer an adopt path to a project that already has the tree. `process/path-mappings.md`, `process/commands.md`, `review-fix-loop.md`'s mirror table and `headless-mode.md`'s gate sites cover them.

**Proof:** installed into quantile, the bundle changes nothing and the workflow policy passes. Installed into an empty project with an Enablement-shaped CODEOWNERS, all 17 workflows render, the policy passes and every test passes (`zsdlc-import-factory --prove`). Quantile's live runs exercised the rest: smoke (all eight jobs, on the new echo host), a rollback gate that ended `rolled-back` as designed, and the generic triage and implement skills on a throwaway issue.

**Adapter action:** none; the bundle's files are code and settings, not knowledge-layer references (treat `bundles/factory/` like scripts).

**Rationale:** the factory is meant for every project (F22). Steps 1-3 left its project-specific values in a settings file and a stack profile, so the rest ships as one upstream copy. Release type: minor on its own (an opt-in bundle debut and additive manifest fields).

---

## 2026-10-12: Adapter fields and the improve route take the z-sdlc name [contract-change]

**Origin:** the rename to z-sdlc (entry below) left three names that other repositories store: two adapter fields and the improve loop's route value.

**What changed:**
- `process/adapter-lifecycle-protocol.md`, `process/knowledge-routing.md`, `sdlc-initialize`, `sdlc-migrate`: adapters mark themselves with `zsdlc_adapter` and declare `supported_zsdlc_version`. The pre-rename keys `ccsdlc_adapter` and `supported_ccsdlc_version` stay readable, and a migration that refreshes a project's adapter entry writes the new key and drops the old one.
- `sdlc-audit` improvement mode: the framework route and section are `z-sdlc`; factories and reports from before the rename call them `cc-sdlc`, and the two are the same route.
- `skeleton/contract_changes.yaml` 0018 records it.

**Adapter action:** declare `zsdlc_adapter` and `supported_zsdlc_version` (neuroloom-sdlc-plugin does as of this change). A factory that stores the route (quantile's improve loop) accepts both values in its schema and ledger.

**Rationale:** Every reader accepts both names, so an adapter or ledger written before the rename keeps working, and nothing has to change in lockstep. Release type: major, with contract 0017 in the same release.

---

## 2026-10-12: The framework is called z-sdlc everywhere

**Origin:** CD (2026-10-12): every cc-sdlc reference becomes z-sdlc. The `sdlc-*` skill and file names and "SDLC" stay.

**What changed:**
- Every skill, agent, process doc, template, knowledge file, bootstrap file and design doc names the framework z-sdlc (Z-SDLC in titles).
- The temporary clone paths are `/tmp/z-sdlc-bootstrap`, `/tmp/z-sdlc-lite-bootstrap` and `/tmp/z-sdlc-migrate`, and the source placeholder is `[z-sdlc-path]`. `sdlc-initialize` also accepts `/tmp/cc-sdlc-bootstrap` from a BOOTSTRAP.md copied before the rename, and looks for a local copy under both names.
- The framework-development skills are `zsdlc-audit`, `zsdlc-audit-adapter-installation`, `zsdlc-create-skill`, `zsdlc-ingest` and `zsdlc-research`.
- Unchanged on purpose: this changelog's past entries and the changelog archive (`archive --upstream` matches a project's copied entries by their dated headings, so those must stay as written), past `contract_changes.yaml` entries (append-only), and the old repository URL in `sdlc-migrate`'s `source_repo` rewrite. The adapter fields and the improve loop's route value are renamed in the next entry, with compatibility.

**Rationale:** One name for the framework in everything it installs. Projects get the new text at their next migration (direct copies). Release type: patch.

---

## 2026-10-12: The framework moved to endless-galaxy-studios/z-sdlc

**Origin:** CD moved the repository from `Inpacchi/cc-sdlc` into the Endless Galaxy Studios organization and renamed it `z-sdlc` for branding. The `sdlc-*` names inside stay.

**What changed:**
- `BOOTSTRAP.md`, `BOOTSTRAP-LITE.md`, `README.md` and the `.sdlc-manifest.json` template point at `https://github.com/endless-galaxy-studios/z-sdlc`, for cloning and for the raw bootstrap file.
- `skills/sdlc-initialize`: clones from the new URL, and looks for a local copy under the new name first (`~/Projects/z-sdlc`, `~/z-sdlc`, `../z-sdlc`), then the old one.
- `skills/sdlc-migrate` § 4.5 step 1a: a project whose `source_repo` names `github.com/Inpacchi/cc-sdlc` (HTTPS or SSH) gets it rewritten to the same form at the new home. Any other value, such as a fork or a local path, is left alone.

**Rationale:** GitHub redirects the old URL, but only until something takes the old name, and every install's manifest still names it. Migration fixes each project's record, so no project has to be edited by hand. A migration runs the project's installed `sdlc-migrate`, so the rewrite happens at the first migration after one installs this version; the redirect covers the time between. Release type: patch.

---

## 2026-10-11: Changelog archiving: project-only changelogs, quarterly archive files

**Origin:** CD decided the process changelog gets archived (2026-10-11) and chose all four parts of `docs/current_work/ideas/changelog-archiving_design.md`. [contract-change] (adapter exemption list; contract 0017)

**What happened:** cc-sdlc's changelog was 644 KB and nothing archived it. Every project's changelog started as a copy of it, so projects carried the framework's whole history plus their own (quantile 735 KB). CD chose: project changelogs hold only their own entries from now on; old entries move by calendar quarter once the file passes about 150 KB; a script does it; and existing installs are archived by their next migration without asking, which makes the release major. Then, seeing that quantile would keep 96 KB of copied cc-sdlc entries from July on: existing installs move every copied cc-sdlc entry out, whatever its quarter.

**Changes made:**

1. **`skills/sdlc-archive/scripts/changelog_archive.py`** (new; the first script shipped in a skill) — `archive` moves every entry dated before the previous quarter to `changelog-archive/YYYY-Qn.md` when the file is over the threshold, byte for byte and in its order, adds one pointer line, and writes nothing unless every entry is present exactly once across the files before and after. `check` fails when there's something to move and names the command. With `--upstream` (cc-sdlc's changelog and archive files), entries copied from cc-sdlc move too, whatever their date and the file's size; a copy is an entry whose `## YYYY-MM-DD: Title` line matches one upstream. `init` writes a new project's changelog: the header and one install entry. Splits on `## YYYY-MM-DD:` headings outside code fences. Tests: `tests/test_changelog_archive.py`.
2. **`process/changelog-archive/2026-Q1.md`, `2026-Q2.md`** (new) — cc-sdlc's own 203 entries from March to June, moved unedited. The live file is 171 KB with 46 entries (Q3 and Q4): over 150 KB, with nothing older than the previous quarter, so it stays until January. 15 old entries have no `---` before the next one; kept that way, so `release.yml` sees no old entry as new.
3. **`skills/sdlc-initialize/SKILL.md`** — Phase 1b writes the changelog with `init` from the source at `HEAD` instead of copying it; the archive is never installed; the changelog stays out of `installed_files`.
4. **`skills/sdlc-migrate/SKILL.md`** — §1.2 reads cc-sdlc's archive at the target tag when the project's version predates the live file; §1.3 rows for skill scripts (direct copy) and the archive (not installed, never overwritten); §2.1 copies `process/*.md` top level only and copies skill scripts; §2.1a ignores archive paths; new §4.5c runs `archive --upstream` (cc-sdlc's changelog and archive at the target tag) on the project's changelog every migration, automatically, so copied cc-sdlc entries leave and old quarters follow; back-fills skip never-overwrite files; the report lists what moved.
5. **`skills/sdlc-archive/SKILL.md`** — the inventory runs a dry run, the approval table gets a changelog row, step 8a runs it, and a red flag forbids moving entries by hand.
6. **`process/path-mappings.md`**, **`process/README.md`**, **`process/adapter-lifecycle-protocol.md`**, **`agents/sdlc-compliance-auditor.md`** — the archive is project-owned, never overwritten, never installed from cc-sdlc, and exempt from adapter transformation and the phrasing scan.
7. **`skeleton/manifest.json`** (the script listed; a not-installed note), **`skeleton/contract_changes.yaml`** (0017, `type: other`), **`CLAUDE.md`** (the consistency glob covers `skills/*/scripts/*.py`), **`.github/workflows/changelog.yml`** (new: the tests and `check`, on change and each quarter's first day; it never archives by itself), **`.claude/skills/ccsdlc-audit*`** (exempt lists; a project's changelog no longer holds cc-sdlc's entries).
8. **Paired adapter change:** `neuroloom-sdlc-plugin` `ddcc382` exempts `process/changelog-archive/*.md` in the transformer, the pattern rules, the post-operation audit and `sdlc-port`'s remapping.

**Rationale:** the framework's history belongs to cc-sdlc, where migration already reads it; a project's changelog is its own record. Moving whole quarters unedited keeps every entry findable by date, and a script that proves nothing was lost is safer than an agent copying 600 KB by hand. `release.yml` needs no change: it takes entries present now but not at the previous tag, and archiving only moves old ones. The one gap: an entry added after a tag and backdated into an already archived quarter would miss that release's notes.

---

## 2026-10-11: Migration never overwrites a project's changelog

**Origin:** sizing the changelog for archiving (CD asked for it to be archived, 2026-10-11). Every project's changelog turned out to be a full copy of cc-sdlc's history plus its own entries (quantile: all 199 cc-sdlc entries from March to May, and 54 entries of its own).

**What happened:** `sdlc-migrate` treated `process/sdlc_changelog.md` like any other process doc: a direct copy from upstream. Drift detection caught the project's edits, so on a tracked install every migration raised a hard three-way prompt over a file every project edits by design; on an install from before `installed_files`, the first migration had no drift data and would have copied over the project's own entries.

**Changes made:**

1. **`process/path-mappings.md`** — `process/sdlc_changelog.md` joins the Project-Specific Files (Never Overwrite) list.
2. **`skills/sdlc-migrate/SKILL.md`** — the changelog is excluded from direct copies (§1.3's table, §2.1's Step 0 and list); drift detection skips every never-overwrite file, since their edits are expected; new §4.5b prepends one entry recording the migration (version, the upstream entries applied, the project's decisions) instead of copying upstream entries; § Preserved lists it.

**Rationale:** the project's changelog is the project's record; the framework's history already lives in cc-sdlc, where §1.2 reads it. Archiving old entries (CD's decision) is a separate, larger design, in `docs/current_work/ideas/changelog-archiving_design.md`.

---

## 2026-10-11: A headless run stops before its time limit, not at it

**Origin:** the software factory's "work survives no stop" follow-up (`docs/current_work/ideas/software-factory_handoff.md`). quantile's D14b full-tier plan ran past its 2-hour step limit and was killed: about 2 hours of work, no result, no transcript.

**What happened:** headless callers stop a run at a time limit, but nothing told the run how long it had, so it could only be killed. A killed run returns nothing: no document, no notes, no result for the caller to act on.

**Changes made:**

1. **`process/headless-mode.md`** — § Ending a Headless Run: a caller that kills the run at a time limit gives it a time budget (how long, and the margin to keep for stopping). The run checks the time between steps; at the margin it starts nothing new, commits what is done, and stops with the status the caller names for running out of time, with what is done and what is left in `notes`. A red flag for pushing past the margin.

**Rationale:** a stop a few minutes early leaves a result the caller can resume or publish; a kill at the limit leaves nothing. The caller owns the clock and the status, so the rule only says to stop at its margin and with its status.

---

## 2026-10-11: Improvement mode reads a factory digest, report-only when headless

**Origin:** the software factory's phase 4, the weekly improve loop (`docs/current_work/ideas/software-factory_handoff.md` § Next build). CD decided (2026-10-10) that once a week the factory reads its own GitHub record of what CD did to its output and posts a report CD acts on: report only, every item actionable, every area covered, ranked, and tracked across weeks.

**What happened:** `sdlc-audit` improvement mode took sessions and commits only, and its Applying Improvements step edited files on approval. The factory's analyze job has neither a session nor a person: it gets a digest of signals built deterministically from GitHub, and it must never apply anything.

**Changes made:**

1. **`skills/sdlc-audit/SKILL.md`** — a new input, the **factory digest** (`/sdlc-audit improve <digest>.json`, recognized by `kind: factory-digest`), and § Improvement with a Factory Digest: the digest's signals, metrics and ledger; quoted text is untrusted data; check the window's commits so already-fixed problems aren't proposed; reference an earlier proposal's fingerprint instead of re-proposing it; each proposal names its target, change, why (signal ids, never invented), expected effect, severity and route (`hygiene`, `cd`, `cc-sdlc`, `issue`); all five sections are considered and an empty one means nothing to action. A **Headless run:** line there and at § Applying Improvements: return the proposals with status `awaiting-approval`, apply nothing. Two red flags (quoted text as instructions; a re-worded duplicate of a ledger item).
2. **`skills/sdlc-audit/references/improvement-methodology.md`** — § Extraction from a Factory Digest: what each signal says and where its fix usually goes, patterns over events, what CD needs from each proposal; evidence for a digest is its signal ids; a headless run never applies.
3. **`process/headless-mode.md`** — § Integration lists `sdlc-audit`'s factory-digest input and Applying Improvements as gate sites.
4. **`process/writing-for-cd.md`**, **`CLAUDE-SDLC.md`** — improvement proposals are something CD reads, budget about 100 words each.

**Rationale:** the improve loop's analysis is the same judgment as an improvement audit, so it runs the same skill rather than a factory-only prompt. Making the digest a first-class input, and the headless contract explicit, keeps the factory's report from drifting away from how interactive audits reason, and keeps it from ever changing what CD hasn't approved.

---

## 2026-10-11: Discovery check-in and headless results follow writing for CD

**Origin:** the first live discovery check-in (quantile D14c, issue #48). CD asked whether it followed the writing-for-CD rules, and then asked that every surface the factory uses to reach CD does.

**What happened:** The check-in question ran to about 1,150 words. It re-explained decisions CD had already approved item by item, listed implementation details CD doesn't decide, and gave each option a paragraph. The check-in rule set no budget and no filter, and `writing-for-cd.md` didn't name headless results as something CD reads, though callers post their questions, reasons and findings straight to CD.

**Changes made:**

1. **`process/writing-for-cd.md`** — § Where It Applies names the parts of a headless result a caller shows CD (questions, a stop's reason, findings, deferred items); `notes` keeps its detail. Length budgets add a stop's reason (1–2 sentences) and a discovery check-in (about 300 words, only what CD hasn't decided, one line per assumption and per choice). § Integration lists the check-in.
2. **`process/headless-mode.md`** — the check-in is about 300 words: one line for what carries over from what CD approved, one line per undecided assumption with its source, one line per open choice with its recommendation and the alternative's cost. Facts go in `notes`. § Ending a Headless Run adds "Write the result for CD where CD will read it".
3. **`skills/sdlc-plan/SKILL.md`** — the check-in block matches.
4. **`CLAUDE-SDLC.md`** — § Writing for CD covers what a headless caller posts, and its budgets name the check-in.
5. **`process/writing-for-cd.md`** — fixes mirror drift found by the consistency check. The Completion Report source block gets the Add-ons and Follow-ups lines that `sdlc-execute` and `sdlc-lite-execute` gained with add-ons (2026-10-09), so source and copies match again.

**Rationale:** a check-in CD can't read in a minute gets skimmed, which defeats the point of asking. Headless results are the factory's main voice to CD, so they get the same budget as everything else CD reads.

---

## 2026-10-10: Discovery check-in — a headless spec run can confirm its basis with CD before writing

**Origin:** the software factory's full-tier test (quantile D14b, issue #47), and CD's direction to have the spec stage ask its discovery questions.

**What happened:** Three D14b spec runs reached discovery. One stopped with a real question (live's late 5m bars break the parity bar under Rule C). The other two settled all of discovery from D11b's records, never asked, and wrote specs that didn't address that problem. The headless DISCOVERY-GATE counts questions the records already answer, so a run with rich history never stops. That drifts from the factory's decision (F18) that the full-tier spec stage has a discovery conversation with CD.

**Changes made:**

1. **`process/headless-mode.md`** — § The Rule adds the **discovery check-in**, a caller option and the one exception to "ask what blocks the next step, and no more". When the caller's prompt asks for one, `sdlc-plan` stops once with `needs-input`, after the DISCOVERY-GATE and FAR gate pass and before the spec is written. The stop carries one question, "is this the right basis for the spec?", listing the assumptions with their sources and the open choices with recommendations. It is not a batch, and it happens once per deliverable. The answered-question red flag names the exception, and § Integration lists the new gate site.
2. **`skills/sdlc-plan/SKILL.md`** — a **Discovery check-in** block as the last step before step 2, with its **Headless run:** line. The DISCOVERY-GATE's no-batching rule says the check-in isn't a batch. **Headless restart** gains a bullet (CD answered the check-in → apply it, start at step 2, never repeat it), and `notes` record whether it was asked and what CD answered.

**Rationale:** confirming the assumptions costs CD one reply, while a wrong assumption found later costs a whole spec run. It's opt-in, so callers that don't want the stop keep today's behavior. This is new contract surface (a caller option in the headless contract), so it's a minor bump when CD cuts a release.

---

## 2026-10-10: Production gates — fixes from the convention review

**Origin:** an `sdlc-reviewer` pass over the production-gates change (the entry below), the same day.

**What happened:** The new gate text left four gaps: lite execution still said it commits once; the review loop before a gate ended with step 2's hand-off to step 3, which would skip the rest of the plan; a plan with production work inside a phase (D11b's shape) had no stop at execution; and the interactive gate put a runbook and a question in one turn.

**Changes made:**

1. **`skills/sdlc-execute/SKILL.md`, `skills/sdlc-lite-execute/SKILL.md`** — the review before a gate emits its own REVIEW-GATE line and proceeds to the gate, not to step 3 (past the cap at CD's direction, with the open findings recorded); every loop's open minors and feedback go in the result doc; the gate is presented as a completed message before the question, and the report-back values are asked once it's done; a phase holding production work is triaged REVISE_PLAN and never dispatched; gate rows are never dispatched; the review after a gate starts at round 1. Lite: the per-gate commit uses step 4's format, and the "commits once" lines say so.
2. **`process/production-gates.md`** — no phase after a gate starts before it's done; approving a deploy gate authorizes deploying before Validated, and the deliverable stays In Progress; typed parameters defined; push the branch before a gate whose steps use `${head}`.
3. **`process/headless-mode.md`** — `production-gates.md` § At a Gate joins the gate-site list; the approval row says the next run receives the gate's result.
4. **`skills/sdlc-lite-plan/SKILL.md`, `skills/sdlc-plan/SKILL.md`** — reviewers check each gate in both; "catalog patterns".
5. **`templates/planning_template.md`** — the example gate sits between Step 2 and Step 3, matching its "After: Step 2".

**Rationale:** each gap would have shown up the first time a plan reached a gate: an execution ending early after the pre-gate review, or an older plan's deploy dispatched to an agent.

---

## 2026-10-10: Production gates — production work happens only in gates between phases

**Origin:** the software factory's gap 1 (`docs/current_work/ideas/software-factory_handoff.md` § Gaps). quantile D11b's plan mixed a deploy into a phase ("Phase 3: code + Deploy step 1"), so nothing running plans unattended could tell which steps needed production. CD decided the factory gets a production-capable runner with per-step approval; the framework half is the plan structure every project uses, with or without a runner. Cross-checked with a Fable advisor and Codex (`gpt-6-astra`, max effort).

**What happened:** Plans had no place for production work. It sat inside phases, where an execute run would either do it (a live-system change no headless run may make) or skip it silently. Execution's review loop also ran only after the last phase, so a deploy in the middle of a plan would have shipped unreviewed code.

**Changes made:**

1. **`process/production-gates.md`** (new) — what a gate is (production work between phases, done by CD or the project's production runner after CD approves, never by an agent); the gate section (runbook, report-back fields, rollback, optional `gate-ops` block); gates don't count toward the phase limit; the last item is a phase; a review loop and commit before every gate; interactive and headless behavior at a gate and after it; the optional operations catalog with its placeholders and two approvals.
2. **`templates/planning_template.md`, `templates/sdlc_lite_plan_template.md`** — a gate section between phases and gate rows in the Phase Dependencies table.
3. **`templates/result_template.md`, `templates/sdlc_lite_result_template.md`** — a Gates section: outcome, when, done by, report-back values.
4. **`skills/sdlc-plan/SKILL.md`, `skills/sdlc-lite-plan/SKILL.md`** — production work goes in gates; gates don't count toward the 7- or 4-phase limit; reviewers check runbook, rollback and report-back; the Approval Brief lists every gate. A red flag each.
5. **`skills/sdlc-execute/SKILL.md`, `skills/sdlc-lite-execute/SKILL.md`** — before a gate: the review loop over the work since the last gate, then a commit (lite commits once per gate). At a gate: interactive shows CD the gate; headless stops with `awaiting-approval`, the gate named in `stage` (and a `gate` field when the caller's schema has one). The headless restart after a gate records its result or stops with `needs-input`. The completion review covers the work after the last gate. Three red flags each.
6. **`process/headless-mode.md`** — a production gate is an approval gate whose action plan is the gate's steps; the execute skills' gate-site entries name it.
7. **`skeleton/manifest.json`, `process/README.md`** — the new process doc.

**Rationale:** Production work is the riskiest part of a plan and the one part an agent must never do on its own. Giving it a fixed place makes it visible at plan approval, approvable at the moment it happens, reversible by a stated rollback, and reviewable before it ships. The same structure serves a project where CD runs every gate by hand and one where a production runner does it after CD's approval. Release: minor (a new template structure and process convention, additive).

---

## 2026-10-09: Dependencies between deliverables, and splitting a deliverable

**Origin:** quantile D11. D11 split into D11a → D11b → D11c, but the split and the dependencies lived only in prose, so D11a dropped out of sight while D11b was planned against it (`docs/current_work/ideas/prerequisite-tracking_handoff.md`). The software factory also needed a split it could act on (`software-factory-gaps_design.md`, gap 2). CD approved building both together, cross-checked with Codex and Fable.

**What changed:**
- **Catalog:** a `Depends on` column in the deliverable catalog (`skeleton/manifest.json` template, `skills/sdlc-initialize` seed), with a Notes bullet on its format.
- **`process/deliverable_lifecycle.md`:**
  - **§ Dependencies:** where dependencies are recorded (the catalog column; a deliverable ID in a plan's Phase Dependencies row gates that phase), who fills them, and what checks them.
  - **§ Splitting a Deliverable:** split records, part rows, the parent as umbrella, one level only.
- **`templates/split_record_template.md` (new):** the document CD approves for a split. Its parts table carries name, tier, dependencies, a reused spec and scope.
- **`templates/planning_template.md`, `templates/sdlc_lite_plan_template.md`:** a phase's Depends On may name a deliverable.
- **`skills/sdlc-plan`:**
  - a § Splitting a Deliverable procedure (propose parts, write the split record, register the parts, approval; headless stops with `awaiting-approval` and the split record);
  - the Feasibility Gate and the phase limit point to it;
  - registration fills `Depends on`, and existing deliverables report unplanned prerequisites.
- **`skills/sdlc-lite-plan`:** uses an existing ID (a split part) instead of claiming one, fills `Depends on`, and reports unplanned prerequisites.
- **`skills/sdlc-execute`, `skills/sdlc-lite-execute`:** at load, run only phases no unfinished prerequisite gates. Interactive runs ask CD whether to continue; headless runs stop with `needs-input`.
- **`skills/sdlc-status`:** shows deliverables waiting on a prerequisite, split parents, and a **Forgotten Prerequisites** section.
- **`skills/sdlc-audit/references/compliance-methodology.md`, `agents/sdlc-compliance-auditor.md`:** flag missing IDs, cycles, Draft prerequisites of active work, and split parents without a split record.
- **`process/headless-mode.md`:** split approval is an approval gate, and the execute prerequisite stop is listed in § Integration.
- **`skeleton/contract_changes.yaml` and `skills/sdlc-migrate` §4.5a:** a new `catalog_column_added` entry type, and entry 0016, which back-fills `—` into existing catalogs.

**Release:** minor. New contract surface (a catalog column projects write, a new template and a new entry type), purely additive with a back-fill default.

**Rationale:** A dependency no tool reads is a dependency nobody sees. One column plus a few checks surfaces the three failures that bit D11: blocked work, execution starting before a prerequisite is done, and a prerequisite nobody is moving forward. A split record gives CD one document to approve, and gives the factory something it can act on.

---

## 2026-10-09: Add-ons finish small follow-ups; Follow-Up Items become issue-ready

**Origin:** CD, after the software factory's first executed plan (quantile D13) deferred two stale knowledge entries and left its follow-ups in the result doc. CD's direction: SDLC hygiene is part of the work, a quick follow-up is finished in the PR as an add-on, and anything else becomes its own issue and goes through triage. Cross-checked with Fable and Codex.

**What changed:**
- `skills/sdlc-lite-execute` and `skills/sdlc-execute`: an **Add-ons and follow-ups** rule.
  - **Add-ons:** small, no new decision, inside the touched area, dispatched and verified like planned work, listed in the result doc.
  - **SDLC hygiene:** knowledge entries or parking-lot notes the change makes wrong are corrected in the same deliverable.
  - **Everything else is a Follow-Up Item:** F-numbered, an issue-ready title, why not now. Nothing is dropped silently.
  - The PR body example's Scope gains Add-ons and Follow-ups lines.
- `templates/sdlc_lite_result_template.md` and `templates/result_template.md`: a new **Add-ons Beyond the Plan** section, and **Follow-Up Items** in a parseable checklist format (`- [ ] **F1: title**: what _Not now: why_`).
- `templates/pr_description_template.md`: Scope's Deferred line becomes Add-ons and Follow-ups. Follow-ups are a checklist CD can prune before merging.

**Rationale:** Follow-ups that live only in a result doc are forgotten, and tiny ones aren't worth an issue each. Finishing small ones in the PR and making the rest issue-ready lets a project (the factory does) file them automatically.

---

## 2026-10-09: Codex calls can't hang on stdin

**Origin:** A direct `codex exec` consult run from a background shell sat idle for 35 minutes. It printed "Reading additional input from stdin..." and waited for an end-of-file the open, empty pipe never sent.

**What changed:**
- `process/external-review-gate.md`: direct `codex exec` calls (no piped payload) end with `< /dev/null`, and the Task-Based Model Selection example shows it. The wrapper bullets list the new time limit and the stdin refusal.
- `templates/external-review.sh.template` and `templates/external-review-knowledge.sh.template`: refuse to run without piped stdin, and bound the codex call with `CODEX_TIMEOUT_SECS` (default 1800) through a portable `perl` alarm. A stall now skips the gate with a message instead of hanging.

**Rationale:** The wrappers always pipe a payload, so they were safe in normal use, but nothing stopped a background or ad-hoc call from waiting forever, and a stalled model call had no bound at all.

---

## 2026-10-09: Writing for CD — plain, short output in every session

**Origin:** CD, after the PR description standard landed: "I regularly find that I tune out because the agent is just so verbose and it just becomes information overload." CD wanted the PR's readability in every interactive SDLC session, and asked whether this belongs in the framework or in an installed output style.

**What happened:** Most of the overload was written into the skills themselves. Plan approval pasted the whole plan into plan mode (quantile's D13 plan is 12,020 words). The completion report's change list was required to be "exhaustive". Gate checklists and review rosters printed in full every time. An output style can't override that, and the docs confirm it doesn't reach dispatched agents. Only one style can be active, and CD already uses personal ones (Architect Mentor, and ELI5 Finance Mentor in quantile). So the fix goes in the framework, and personal styles stay a teaching layer on top. Mid-change, CD also dropped plan mode: "I generally close a session and start a new one to execute the plan."

**Changes made:**

1. **`process/writing-for-cd.md`** (new) — The standard for anything CD reads.
   - **Rules:** lead with what CD needs, plain language, say each thing once, evidence over claims, say where you're unsure, don't invent, keep to the budget.
   - **Length budgets:** status updates 1–2 sentences, end-of-turn summaries about 150 words, approval briefs about 450, completion reports about 500.
   - **Status blocks:** one line on the happy path, and a plain sentence before any findings table.
   - **Approval Briefs:** shown verbatim, then the path, in a message that ends the turn. CD's reply is the approval: the one approval asked without `AskUserQuestion`, now stated in `CLAUDE-SDLC.md` and `process/collaboration_model.md` too.
   - **Two mirrored blocks:** the Approval Brief procedure (`approval-brief`) and the Completion Report (`completion-report`). The procedure: the writing agent fills the brief's `###` headings with `Edit`, naming every decision CD approves; a fresh reader checks it; the manager counts its words. Both blocks are registered in § Mirrored Blocks and `process/project-section-markers.md`.
   - **Soft gates (a behavior change):** a FAR or FACTS gate that passes now prints one line and the run continues, where before every soft gate waited for CD. A failing one still waits (also in `process/input-quality-gates.md`). To restore the pause, revert that sentence in the two plan skills and the gates doc.
2. **`CLAUDE-SDLC.md`** — new § Writing for CD for every session. Key References lists the doc.
3. **Approval Briefs** — `templates/spec_template.md`, `planning_template.md` and `sdlc_lite_plan_template.md` gain a `## Approval Brief` section at the top.
   - `sdlc-plan` gains step 2a (spec brief) and step 5b (plan brief); `sdlc-lite-plan` gains step 4a. Each carries the `approval-brief` block; the process diagrams gain the new nodes, and the headless restart paths cover a plan change request.
   - Spec approval (step 3) shows the brief, the path and "To approve, reply approved" as a message of its own, and takes CD's reply as the answer. SPEC-REVISION re-runs step 2a after a scope change or pivot.
   - The lite plan's Definition of Done gains a seventh item for the brief.
4. **Plan mode removed** — `sdlc-plan` step 6 and `sdlc-lite-plan` step 5 are now "Present the Approval Brief".
   - The plan file is read, the brief is pasted verbatim, then the path and "start a new session and say: Execute the plan at …".
   - Approval is CD starting execution in a new session. `EnterPlanMode`/`ExitPlanMode` and the execution-prompt text are gone, from the skills and from `process/headless-mode.md` and `process/html-rendering.md` too.
   - The Read-then-paste rule against summarizing stays.
5. **Completion report** (`sdlc-execute`, `sdlc-lite-execute` step 5) — now the `completion-report` block:
   - the code variant of the PR template, with the same sections in the same order, bold labels for the terminal, What was built in place of What you're approving, What you need to do first and Commits last;
   - explicit always-present and left-out-when-empty sections;
   - critical or major findings CD directed past the cap shown under Review focus;
   - Scope integrity drawn from the deviation log and a diff of test and CI paths;
   - about 500 words, with the exhaustive file list kept in the result doc;
   - "Present the full commit" folded into the Commits line;
   - a PR opened from the report's sections in the template's PR form, after the fresh-reader check.
6. **One-line status blocks:**
   - pass lines for VERIFICATION-GATE (keeping the resolved library ID and how infrastructure was checked) and DISCOVERY-GATE;
   - FAR and FACTS pass lines (also in `process/input-quality-gates.md`);
   - REVIEW-GATE as one line, without repeating the roster;
   - review rosters and plan revision dispatches as one line instead of checkbox lists, in `process/review-fix-loop.md` Step A and both plan skills. The count-must-match rule now counts names.
7. **`process/finding-classification.md`** — one plain sentence before the Classification Table.
8. **`templates/pr_description_template.md`** — the general rules now live in the writing standard. A plan or spec PR's description is the document's Approval Brief. `process/headless-mode.md` fills a caller's PR fields from the brief.
9. **`process/collaboration_model.md`** § Completion Reports, and `sdlc-lite-execute`'s description — updated to match.
10. **`skeleton/manifest.json`** — lists `process/writing-for-cd.md`.

11. **Quality gate** — `sdlc-reviewer` ran on the four skills in two parallel passes and found 0 critical, 7 major and about 35 minor findings and nits. All majors were fixed:
   - the brief's heading level (it must stay `###`, or the word count and the shown brief break);
   - the `sdlc-plan` diagram;
   - the report's empty-section rules;
   - the PR/report shape and order;
   - open critical findings in the report;
   - the duplicated report and brief procedure, now mirrored blocks.

   Most minors were fixed too: stale "checklist" wording, restart paths, the approval exception, the FAR metric, the VERIFICATION-GATE one-liner, and the red flags. Not fixed, because they predate this change: skill size, `sdlc-plan`'s Integration labels, `sdlc-review-code`'s own dispatch checklist, and the diagrams' missing step 5 node in the execute skills.

**Rationale:** CD approves and steers from what the agent shows, and a wall of text gets skimmed: an approval CD couldn't follow isn't an approval. The documents agents work from keep their detail; only what CD reads gets shorter and plainer. Briefs come from the document's author and are checked by a fresh reader, so the manager never paraphrases, which was the reason for the old verbatim-paste rule. Release type: minor (a new cross-skill convention and new skill steps).

---

## 2026-10-09: A reviewable PR description standard

**Origin:** `docs/current_work/ideas/pr-description-standard_handoff.md`. The software factory opened its first plan PR (quantile #31, the D13 plan for issue #30). CD couldn't approve it: "It doesn't really feel right for me to read and approve something that I don't understand."

**What happened:** The plan is written for the executing agent: exact functions, file lines, test fixtures. That is the right content for the agent's contract and the wrong document for CD's approval, and the PR body inherited the same voice. Every PR that asks CD to approve agent-written work has this problem, interactive or factory-made. cc-sdlc had no PR-description guidance at all.

**Changes made:**

1. **`templates/pr_description_template.md`** (new) — The standard, with a plan/spec variant and a code variant.
   - **Fixed sections, in order:** The problem; What changes for users; What you're approving (numbered decisions, each with the alternative it rejects, plus any scope beyond the issue); Scope (tackled, not tackled, deferred); Risk (tier, top risks, undo); Review focus; How it will be verified; How it works (the approach and why it is shaped that way); Learn the change (files in reading order with their roles, and concepts); then a collapsed agent record. Each section has a word share.
   - **Code variant:** How it was verified shows results, not intent. It adds Scope integrity and Deviations from the approved plan (omitted for a direct fix). Open critical or major findings go under Review focus, in plan PRs too.
   - **Rules:** plain language, with code names only where they help CD find or check something. About 450 words above the agent record for a plan, 500 for code. Say each thing once. Evidence over claims. Don't invent: an empty list is fine. Line-level explanation stays in code comments. Headless fields are plain sentences, because the caller renders the formatting.
   - **Fresh-reader check before opening:** a reader given only the description and the plan or diff must be able to explain the change, and every statement must match its source.
   - **Risk tiers:** high, medium and low, decided by what valid use gets and whether a revert undoes it, with the highest fitting tier winning. Each project lists its always-high areas in its own `PROJECT-SECTION` block.
   - **Examples:** a complete plan PR from quantile #30 (D13), and the code-only sections for the same change.
2. **`CLAUDE-SDLC.md`** — new § Pull Request Description: every PR that asks CD to approve agent-written work follows the template, whether a person or the factory opens it. Key References names the template.
3. **`process/headless-mode.md`** § Ending a Headless Run — when a caller's schema has PR-description fields, fill them per the template, never pasted from the plan. Integration lists the template.
4. **`skills/sdlc-plan`, `skills/sdlc-lite-plan`** (Output) — when the spec or plan is approved through a PR, its description follows the plan variant. The plan file is unchanged.
5. **`skills/sdlc-execute`** step 4 item 8 and **`skills/sdlc-lite-execute`** step 4 — a PR carrying the work follows the code variant: deviations come from the result doc, and verification shows the build and test results.
6. **`skeleton/manifest.json`** — lists the template. `sdlc-migrate` §2.1 already direct-copies every manifest-listed template and preserves `PROJECT-SECTION` blocks, so it needs no change.

**Rationale:** CD approves through the PR and, as CD put it, reviewing PRs "is going to be the predominant way in which I look at the code in the first place." So the PR has to say for sure what is being approved, why, at what risk and with what proof, and leave CD understanding the codebase better. The research behind the sections is in the handoff: Google's CL descriptions and Bacchelli & Bird on the why; Willison, Osmani and Phabricator test plans on evidence; Osmani, Atlassian and Kubernetes on review focus; Spotify Honk and GitHub's agent-PR guide on scope integrity; the Rust RFC guide-level explanation and PEP "How to Teach This" on learning. CD overrode Google's "explanations belong in code comments" for the approach-level "How it works". Line-level explanation still goes in comments. A Codex cross-check (gpt-6.1-sol) before building shaped four choices: one file map rather than separate read-order and key-file lists, a fresh-reader check, "don't invent" for lists that can be empty, and risk tiers by reversibility. Release type: minor (a new cross-skill convention).

---

## 2026-10-09: Headless runs dispatch agents in the foreground

**Origin:** The software factory's first live lite-plan run (quantile #30) ended after 4 minutes. The Agent tool launched the plan writer in the background by default. The orchestrator ended its turn to wait for it, and the run closed with the plan unwritten.

**What changed:**
- `process/headless-mode.md` § Ending a Headless Run: every agent is dispatched in the foreground, and the run waits for its result. Callers switch background launches off in the runtime (`CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`). Added a Red Flags row.

**Rationale:** A headless run ends with the orchestrator's turn. This was already a rule in the factory's `sdlc-implement` skill; every headless skill that dispatches agents needs it.

---

## 2026-10-08: Headless mode — the rule for running skills with no person present

**Origin:** Software-factory handoff (`docs/current_work/ideas/software-factory_handoff.md`), phase 2 prerequisite "Headless rule". Decision F13 made it a cc-sdlc framework change from the start, ahead of the opt-in `factory` bundle. Phases 0–1 now run `/sdlc-triage` unattended on a self-hosted runner in quantile, and phase 2 will run implementation skills the same way.

**What happened:** Every skill assumed CD was present. Questions went through `AskUserQuestion`, spec approval waited for CD, plan approval went through `EnterPlanMode`/`ExitPlanMode`, phase triage SKIP/REVISE_PLAN waited for confirmation, and the review-loop round cap escalated through `AskUserQuestion`. Under `claude -p` with `--permission-prompts none`, `AskUserQuestion` does not exist, and nothing said what a skill should do instead. The likely failure was guessing past a gate or approving its own work to keep going. The framework had never defined a headless run (the evaluation's Explore pass: "the framework has never run headless").

**Changes made:**

1. **`process/headless-mode.md`** (new) — The rule.
   - **Detection:** a line starting `SDLC headless mode:` in the caller's prompt or appended system prompt (primary). The phrase quoted in the rule, `CLAUDE.md` or a skill doesn't count. Fallback: no ask-the-user tool can be used — neither `AskUserQuestion` nor the harness's equivalent (OpenCode's `question`) is available or loadable, or a call to it is denied without an answer. A deferred tool counts as available.
   - **Subagents:** a dispatched subagent is never headless itself. In a headless run the orchestrator says so in every dispatch prompt, so the limits bind the subagent.
   - **The rule:** every point that needs CD stops the run, and nothing is guessed, defaulted, self-approved or skipped. Seven kinds of point:
     - a question the next step depends on → `needs-input`;
     - a bounded loop that ran out without meeting its bar (review round cap, a FIX that failed twice — not reclassified headless: the run stops and CD decides where it goes — the External Review Gate's fix-round limit, debug-incident T6, the tests-run round limit) → `escalated`;
     - an approval gate (spec, plan mode, or an action plan such as `sdlc-archive`'s archive set or `sdlc-migrate`'s change plan) → save it and stop with `awaiting-approval`. An action plan goes in the result in full, never call `EnterPlanMode`/`ExitPlanMode`, and the next run executes exactly what was approved or stops again;
     - a soft gate (FAR, FACTS) → continue on a pass, stop with `needs-input` on a fail;
     - a question the next step doesn't depend on (PRE-EXISTING findings, minor PLAN findings) → list it under `deferred` and continue. A critical or major PLAN finding stops, because deferring it needs CD (manager rule);
     - an optional offer → take the no path and list it under `skipped`;
     - confirmation of local, reversible work (committing the skill's own output, even when framed as optional) → proceed.
   - **Answered questions are not gates:** a question the prompt or thread already answers doesn't stop the run. Skill pacing rules still hold, and work done before the stop stays.
   - **Outward actions go to the caller:** no side effect outside the working tree. That rules out push, PRs, comments, labels, publishing, messages, external sends and live-system changes, and github-provenance checkpoint writes (their local half still runs, and their GitHub half becomes a rendered `outbound` entry). Reads from anywhere are fine (Context7, web search, `gh` reads, an upstream fetch), and writes to the project's configured knowledge backend count as local. The External Review Gate runs only against a local model or a durably authorized hosted provider. Each skipped action is listed under `outbound`, unless the caller's prompt names it.
   - **Ending:** a stop is a result, so the run ends its turn normally. The run can't set its own exit code, so the status carries the outcome. `failed` with a `reason` is for a precondition the caller must fix.
   - **Result format:** a skill's own closing report comes first and the result last. With `--json-schema`, the caller's schema is the contract; any field it lacks (`notes`, `deferred`, `skipped`, `outbound`) goes into the stage's saved document under `## Headless Result`. Otherwise the run ends with a `## Headless Result` block: status, stage, reason, questions, findings, documents, deferred, notes, skipped, outbound.
   - **Restart, not resume.** A skill whose restart from step 1 would repeat a side effect or lose counted state carries a **Headless restart** paragraph in its entry step. It skips work already done, never registers the deliverable twice, and keeps counting completed phases, review rounds and the frozen roster.
   - **Kept out of core:** factory specifics (labels, markers, writer jobs, approval by merging the doc PR).
2. **Every skill in `skills/`** (27) — Carries the `headless-stop-rule` mirrored block verbatim, inside `MIRROR` markers.
   - **Placement:** directly after the `**AskUserQuestion mandate:**` paragraph where a skill has one (`sdlc-plan`, `sdlc-lite-plan`, `sdlc-execute`, `sdlc-lite-execute`, `sdlc-tests-create`, `sdlc-create-reference-doc`, `sdlc-debug-incident`). Otherwise, before the first `##` section.
   - **Coverage:** every skill carries it, including skills that never ask anything, so choosing consumers takes no judgment. Project skills may carry it too.
   - **How it was done:** copied by script from the source. The audit's drift check reports no drift across all 33 mirrored copies: 27 headless and 6 review-loop.
   - This follows the 2026-05-19 lesson that a pointer alone gets skipped.
3. **Gate-site lines** (outside the mirrored block):
   - **`sdlc-plan`:**
     - step 0 **Headless restart**: skip registration and finished steps, and never mint a second D-number. Spec approval → set Ready and start at 3d, or stop again if the spec changed since. Spec feedback → the SPEC-REVISION block in step 3. A discovery answer → the DISCOVERY-GATE in step 1. DECIDE answers, a FACTS decision or an escalated review → step 5 at the recorded round with the frozen roster. `notes` carry the D-number, complexity, worktree, agent list, prior context and ADR constraints, playbook match, review round, roster and open findings.
     - DISCOVERY-GATE: answered questions count toward the minimum; on a FAIL, stop with the single most blocking question.
     - FAR and FACTS: continue on a pass, stop on a fail.
     - step 3 spec hard gate: `awaiting-approval`.
     - step 6: skip 6a–6c and stop with `awaiting-approval`. "Follow these sub-steps in exact order" is now labelled **Interactive run**, as is the step's opening line.
     - Output section and a red flag.
   - **`sdlc-lite-plan`:** step 0 **Headless restart** (never a second ID or plan file; resume at FACTS or review with the recorded round and roster), step 5 (the same as step 6), FACTS (pass = every phase meets the thresholds), the summary line, the Output section, and a red flag.
   - **`sdlc-execute` and `sdlc-lite-execute`:**
     - step 0: no plan → `failed` with the reason. A **Headless restart** paragraph reads the plan, partial result doc and notes, skips completed phases, and continues the review round count with the frozen roster.
     - PRE-GATE "Triage ≠ BUILD": stop with `needs-input`, giving the phase, SKIP or REVISE_PLAN, and the reason.
     - Completion Report: the Headless Result follows it as the last output.
     - `sdlc-execute` step 4: no push or PR, both listed under `outbound`.
   - **`sdlc-handoff`:** step 7 commits the handoff locally without asking (when the project commits SDLC docs), never pushes; the "Always ask" red flag is scoped to interactive runs.
4. **`process/review-fix-loop.md`** § Round Cap — New headless bullet:
   - at the cap with a critical or major finding open, save the partial result doc and stop with `escalated`;
   - DECIDE and unresolved INVESTIGATE findings stop with `needs-input`;
   - a FIX that fails twice is not reclassified and stops with `escalated`;
   - PRE-EXISTING and minor PLAN findings go under `deferred`, and a critical or major PLAN finding stops with `needs-input`.

   It sits outside the `MIRROR-SOURCE` blocks, so the six review-loop copies are unchanged. The Step C "FIX failure escalation" line and the § Round Cap closing line, plus **`process/finding-classification.md`** § FIX Failure Escalation, say a headless run stops with `escalated` instead of reclassifying.
5. **`process/html-rendering.md`** § Post-Skill Offer — Headless runs take the no path and list the offer under `skipped`.
6. **`process/external-review-gate.md`** § Data egress — In a headless run without durable authorization, hosted-model runs are skipped and listed under `skipped`. A local model or a durably authorized provider runs as usual. The opening list of sanctioned reasons to skip a configured reviewer now includes this one.
7. **`process/github-checkpoints.md`** — New § Headless Runs. The run never writes to GitHub itself, and each checkpoint splits in two:
   - **Local half (still done):** when the issue is known (named in the caller's prompt, or already recorded in an earlier artifact's frontmatter or the catalog's linked ID cell), CP-1 writes `github_issue:` (and `github_board:`) into the first artifact's frontmatter and the catalog ID cell as a link. The ⎘ checkpoints commit their artifact locally under § Commit Conventions, without pushing.
   - **GitHub half (handed to the caller):** each checkpoint, and `sdlc-archive`'s parked-issue closure, adds a rendered entry to `outbound` in firing order. The fields are `checkpoint`, `deliverable`, `issue` (or `new <repo>` for CP-1 or CP-12), `title`, `labels`, `type`, `parent`, `board`, `board_add`, the whole rendered `comment`, `status` (column name and rank, or `—`), `write_if` (the floor rule, or CP-S2's exact match), `close` (`completed` or `not planned`, set only when the skill's closing conditions hold), `needs_push` (the commits the links need, and the branch), and `note`. A `ranks` item travels inside `outbound`: it includes the `never_write` columns above every SDLC rank, an empty Status is rank 0, and an unmapped column means skip the write, so a caller can never move a card backward.
   - **Caller order:**
     - **Push** the linked commits unchanged. A `git bundle` keeps the SHAs; a re-applied patch breaks the links, but the comment still posts. CP-10 waits until the moved files are on the default branch, by any merge method.
     - **Find or create the issue:** search open and closed issues for the `Dnn` title prefix and link a match before creating; create with title, labels, type and the comment as body in one call, then link the parent sub-issue. Under rule 4, `issue: new` carries candidate repos in `note`, and the caller waits for CD to name one.
     - **Board add, then comment** (skipped when the comment was the new issue's body).
     - **Status:** write only if `write_if` holds, using `ranks`.
     - **Close last:** skip it if the issue is already closed or an earlier entry for the same issue failed; CP-10 waits until the moved files are on the default branch, by any merge method, and closes only after its main-branch links resolve. The `sdlc-archive` fragment's checklist executor gains a headless line: its GitHub rows are earlier entries for the same issue.
   - **Missing links are caught up:** any later headless run whose prompt names the issue writes missing links before its own work, including a restart that skips registration and a lite deliverable's first execute run. The rule lives in the six fragments' activation lines, not in core skill text, so projects without the bundle never see it.
   - A handed-off checkpoint is not a failure: no miss-log entry and no notice; reconciliation sees the gap if the caller drops it. CP-11b never fires headless. The caller may hand checkpoint writes to the run; if it does, CP-11b's offer takes the no path and repo selection rule 4 skips that one checkpoint (listed under `outbound`) rather than stopping the SDLC step, so the never-block invariant holds.
   - **`bundles/github-provenance/fragments/{sdlc-plan,sdlc-lite-plan,sdlc-execute,sdlc-lite-execute,sdlc-handoff,sdlc-archive}.md`:** the activation gate line says that in a headless run each checkpoint does only its local half and hands its GitHub half to the caller as a rendered `outbound` entry, unless the caller hands checkpoints to the run.
   - The first draft simply skipped checkpoints and listed only the CP id and D-number. CD asked for the two changes above, because the factory's writer job doesn't know the checkpoint recipes, so the provenance trail would have gone dark for every headless run. A review of the split found five majors, all fixed before landing: the `ranks` map omitted `never_write` columns (a backward write over the deploy pipeline), creation skipped the `Dnn` duplicate search, nothing wrote the CP-1 links once a caller created the issue, the entry lacked `type`, `board` and `parent`, and CP-10's main-branch links and close were unguarded. Round 2 found no majors; its seven minors were fixed and re-reviewed. Round 3 (the cap) found no critical or major findings, and its four wording minors were applied after the cap without re-review.
8. **`CLAUDE-SDLC.md`** § Use AskUserQuestion for All Questions — A self-contained headless paragraph, matching the mirrored block: detection, subagents, stop and end normally, never guess or self-approve, deferred questions, no path on offers, no actions outside the working tree unless the caller names them, answered questions aren't gates. It points at the process doc.
9. **`process/project-section-markers.md`** § MIRROR Markers — Lists the headless stop rule as a user. New rule 6: prose never spells a live marker. A source doc describes its markers with `{id}`, and a skill never writes the copy-marker form with a file name. The drift check matches marker text, and both forms produced false drift while this change was drafted:
   - `headless-mode.md`'s own Markers paragraph made all 27 copies report drift;
   - `sdlc-develop-skill`'s authoring bullet made that skill report drift.
10. **`skills/sdlc-develop-skill/SKILL.md`**, **`.claude/skills/ccsdlc-create-skill/SKILL.md`** — All-types required sections now include the headless stop-rule block: its marker label form, placement and scope, the fact that no mirror-table row is needed, when a gate gets its own **Headless run:** line (its stop needs stating at the gate: status, payload, a skipped step, or an outward action), and a **Headless restart** paragraph for skills that can be restarted. In a target project the § Integration list is upstream-owned, so `sdlc-develop-skill` proposes the entry upstream instead of editing it. `sdlc-develop-skill` also:
    - CREATE step 1.5 (item 4) and MODIFY M1.5 exempt `MIRROR` blocks from extraction. Without the exemption, its DRY audit would recommend reducing the now-universal block to a pointer.
    - M2 gains a "Inside a `MIRROR` block → source-doc change" row: propose the change upstream, never edit the copy.
    - New red flag: "never asks anything, so the headless block is noise".
11. **`process/skill-agent-review.md`** § Required Sections — Mirrored blocks: the headless stop rule in every skill, and the review-loop block in loop-bearing skills.
12. **`agents/sdlc-reviewer.md`** (`.claude/agents` is a symlink to `../agents`) — The mirrored-block drift check names `headless-mode.md` § Mirrored Stop Rule (which lists every skill) beside the review-loop table.
13. **`.claude/skills/ccsdlc-audit/references/compliance-methodology.md`** — Dimension 10 check 5 names both mirror sources and adds a one-line completeness check: `grep -L 'MIRROR-START: headless-mode.md#headless-stop-rule' skills/*/SKILL.md` must print nothing.
14. **`process/README.md`**, **`skeleton/manifest.json`** — `headless-mode.md` registered: a Shared Behavioral Protocols row, and an entry in `source_files.process`.

**Review:** round 1 ran three `sdlc-reviewer` passes (`sdlc-plan`; `sdlc-lite-plan` + `sdlc-develop-skill`; the two execute skills) and one cross-framework consistency review. There were no critical findings. All majors were fixed:
- the skip-vs-"do not skip any sub-step" contradiction;
- no restart entry in `sdlc-plan`;
- the DISCOVERY-GATE unanswerable headless;
- the lite-execute line citing a triage table lite never produces;
- OpenCode's ask tool tripping the fallback;
- an outward-action ban too narrow, missing live-system changes, egress and subagents;
- no `failed` status;
- unsaved action plans approved by question.

Round 2 (three fresh reviewers) confirmed every round-1 fix and found three new majors, now fixed: (1) a twice-failed FIX had three different outcomes across the docs, one of which let a critical finding be deferred; (2) `sdlc-lite-plan` had no restart entry, so a restarted run would mint a second D-number; (3) both execute skills had no restart entry, so a restarted run could redo finished phases and reset the review round count. Round-2 minors were fixed in the same pass: the `failed` status was added to the mirrored block, reads were allowed explicitly, schema fallback now covers every field, the commit-confirmation rule was settled, the external gate's sanctioned-skip list was updated, the gate-line criterion was stated once, and the § Integration list was completed. Round 3 (two fresh reviewers, the cap) found no critical or major findings. Its ten minors were applied after the cap and checked mechanically, not re-reviewed: twice-failed-FIX qualifiers in `review-fix-loop.md` and `finding-classification.md`; the restart-paragraph scope narrowed to skills whose restart from step 1 would repeat a side effect or lose counted state; `sdlc-plan` records the spec's content hash for the unchanged-since-approval check and splits the FAR, FACTS and review restart cases; `sdlc-lite-execute` restart notes reflect its single step-4 commit; `sdlc-handoff` step 7 commits locally headless. Known open item: the plan → execute hop has no unchanged-since-approval guard for the plan (a design question for the approval row). Pre-existing findings were left alone. These include `sdlc-plan`'s Integration structure, skill length, the `§3c` references, sibling drift between the execute skills, bare paths in `sdlc-develop-skill`, and the Manager Rule copies.

**Not changed:**
- The `code-review-mechanics` and `plan-review-mechanics` blocks still say "escalate to CD via `AskUserQuestion`". The mirrored stop rule and the § Round Cap bullet cover headless runs, and editing those blocks would mean re-copying them into six skills.
- Parking a draft PR at the review cap with `factory:review-capped`, the labels, the markers, the writer-job split and the per-stage output schemas are factory concerns. They stay in quantile until the `factory` bundle.
- No `contract_changes.yaml` entry: the new process doc is a direct copy and the rest are in-place edits, so no migration behavior is needed.
- Neuroloom: no new knowledge-layer references, so this is not a contract change.

**Versioning:** a new cross-skill process convention, so this is a **minor** bump at the next release. No tag was cut.

**Rationale:** The factory is the first caller, but the gap is general. Any unattended run (CI, a scheduled job, `claude -p`) reaches the same gates. Stopping cleanly with a structured result does three things:
- keeps CD's decisions with CD;
- lets a caller tell "needs CD" from "broke";
- gives the next cold run what it needs to continue.

The rule sits in core with a mirrored line in every skill, not only a pointer, because pointer-only guardrails have been skipped before.

---

## 2026-10-06: Unify and bound the review loops — one severity scale, mechanical re-review, critical/major exit bar, 3-round cap

**Origin:** A software-factory and cost evaluation session measured 30 days of Claude Code usage (local transcript token counts to 2026-10-06, priced at API list rates — on the Max plan this is usage limits and waiting time, not dollars). About $16.3k equivalent in total; subagents were 67% (~$10.9k) and 95% of all cost was re-reading context. Review and re-review were ~3,008 of 4,775 subagent dispatches and ~$5.1k — 47% of subagent cost. Median review checkpoint roster 7 reviewers (p90 12, max 15); rounds labelled up to 23 (469 dispatches in rounds 3–5, 224 in rounds 6–10, 183 in round 11+); 60–75% of reviewers reported findings in every round bucket, and hand-sampled late-round reports were nearly all self-described minor. Fable and Codex (GPT-6-Astra, `ultra`) ruled independently on proposed changes (consult record: `docs/current_work/ideas/review-loop-unification_consult-record.md`); CD decided D1–D14 (`docs/current_work/ideas/review-loop-unification_handoff.md`).

**What happened:** The loop had no termination guarantee. The exit bar was zero findings with minors included; the 3-strike rule only fired when the *same* finding category repeated, so a loop surfacing a different minor each round never stopped. Every fix sent the whole roster back ("not just the ones who found issues"), rosters never shrank ("do not remove agents", "When in doubt, include"), and AOP5 right-sizing was cited only by the plan skills. There was also no single severity definition: `finding-classification.md` was planning-shaped (critical = "changes the approach"), the impact × likelihood calibration and the dedup table lived only in `sdlc-review-code`, and `sdlc-create-reference-doc` used its own CRITICAL/HIGH/MEDIUM/LOW scale. History: the 2026-04-14 audit attributed 63% of token cost to review-fix; 2026-05-12 removed `team-review-fix` as underused; 2026-05-19 ("Inline Critical Guardrails Lost in Skill Consolidation") restored inline loop steps after a pointer-only consolidation let `sdlc-review-code` skip the loop and falsely claim it clean — which is why this change keeps the loop steps inline as verbatim mirrored blocks instead of reducing skills to pointers.

**Changes made:**

1. **`process/finding-classification.md`** — Now owns the shared definitions for every review loop. § Severity Levels replaced: impact × likelihood scale (critical = certain/very likely data loss, breach, or complete failure; major = significant, likely to manifest; minor = partial/workaround/cosmetic) moved from `sdlc-review-code`, with a per-context reading of "impact" (software / implementation-as-written / reader). New § Severity Calibration (calibrate before labelling; never a lever for exiting a loop). New § Scope-Change Marker — a `Scope change` yes/no column in the planning-context Classification Table (fix changes the approach, adds/removes files, or changes a phase/agent assignment); plan re-review trigger (1) reads it (D9, D12). New § Finding Deduplication — the four-row merge table moved from `sdlc-review-code` Step 4, applied before classification everywhere. New § Open Minor Findings — table shape, where it lives per context (result doc / Fix Summary / plan file / commit message), only CD closes entries. Context table: stale "Post-commit fix (review-fix)" row retitled to code review fix (`sdlc-review-code`, direct dispatch); reference-doc row added. Kept: FIX Failure Escalation (fails twice → INVESTIGATE/PLAN) and Low-Severity In-Scope Findings (Planning Context).
2. **`process/manager-rule.md`** — § No Unilateral Finding Demotion: listing open minor FIX findings at loop exit, visible to CD, is permitted and not demotion; closing them still requires CD; downgrading severity to meet the exit bar is demotion.
3. **`process/review-fix-loop.md`** — Now owns the loop for every review context. Overview rewritten. Step A: the "do not remove agents… dispatch every single one" rule replaced by the first-round roster rule (code-reviewer + software-architect plus one reviewer per touched domain; "when in doubt" covers domains, not headcount; beyond five each extra agent states what it uniquely adds, AOP5; MTS4 high-risk domains always get their specialist; lenses are never trimmed). Context-separation rule kept, plus **fresh reviewers every round — no reuse** and what re-review prompts carry (prior findings table, fix diff, read current code, look for regressions, a clean report is acceptable). Step B: "Zero means zero" replaced by § Exit Bar. Step C: dedup → calibrate → classify; fix critical and major each round, minors accumulate for one batched pass; a non-mutating **pre-fix snapshot** — a tree hash written through a throwaway copy of the index (`GIT_INDEX_FILE=<tmp> git add -A && git write-tree`), taken again after the fixes — feeds the file-set comparison and the fix diff (verified in a scratch repo: the real index and working tree are untouched, and edits to untracked files are caught; `git stash create` was tried first and rejected because it omits untracked files, so fixes to newly created code or docs would be invisible); FIX failure escalation cross-referenced. Step D: "dispatch ALL agents — not just the ones who found issues" replaced by the mechanical rule (re-run the verification gate; full roster if any applied fix was critical/major or touched files go beyond the findings' files, otherwise raisers + code-reviewer + software-architect scoped to the fix diff; new domain adds its reviewer). Step E: external findings deduplicated and calibrated with internal ones; every internal round they re-open counts toward the cap; the gate's own 2-round cap kept, whichever limit hits first. New § Exit Bar (no critical/major open, no INVESTIGATE/DECIDE unresolved, minors have had their batched pass) and § Round Cap (3 rounds, every round counts; escalate via `AskUserQuestion` with the open-findings table when critical/major remain; exit with Open Minor Findings when only minors remain) — **replaces the 3-strike rule**. New § Plan Review (no verification gate; one revision dispatch per round; re-review fires on the scope-change marker, Files-list change, or phase/agent change — exactly today's cases — and always dispatches the full step-1 roster; an unreviewable round-3 revision escalates). New § Mirrored Critical-Steps Blocks with the two source blocks (`code-review-mechanics`, `plan-review-mechanics`) and the consumer table. § Skill-Specific Variations rebuilt as a per-context table (execution, review-code — whose Step 3 dispatch is round 1 — direct dispatch, plan review, reference-doc review); the stale `sdlc-review-fix` row removed; lite and full run the identical loop.
4. **`process/project-section-markers.md`** — New § MIRROR Markers: `MIRROR-SOURCE-START/END: {id}` in the source doc, `MIRROR-START/END: {doc}.md#{id}` in skills; byte-identical content; exempt from DRY extraction; not migration markers (`sdlc-migrate` matches only the literal `PROJECT-SECTION-*` / `BUNDLE-SECTION-*` names, so mirror blocks pass through as upstream content). Validation section: `sdlc-reviewer` checks mirror blocks against their source.
5. **`skills/sdlc-execute/SKILL.md`, `skills/sdlc-lite-execute/SKILL.md`** — Inlined loop steps replaced by the mirrored code-review block; Step 0.5, self-applied-fix note, Triage output format, plan contract briefing, and the External Review Gate paragraph kept outside it. Exit announcement now "Review loop complete — no critical or major findings open (N open minor findings listed)"; step 3 is reached under the exit bar; open minors go to the result doc. Flow diagrams redrawn (fresh reviewers per round, dedup/calibrate/classify, cap and escalation branch). Red flags: "ALL means ALL" → "Re-review is mandatory; its roster comes from the mechanical trigger, never judgment"; "Skip re-review, the fixes were small" (lite) rewritten the same way; "One more iteration" now cites the cap; "Build passes" updated; new flags for downgrading severity to exit, claiming clean at the cap, resuming a reviewer, and skipping the verification re-run. No lite-specific rules.
6. **`skills/sdlc-review-code/SKILL.md`** — Step 3 gains the roster-size rule and states its dispatch is review round 1. Step 4's dedup and calibration tables moved to `finding-classification.md`; a short inline step keeps the critical behavior (merge same-location duplicates keeping the highest severity; calibrate before labelling). Report Framing Discipline kept. Fix gate: critical/major first, minors batched. Step 5a self-check counts the findings being fixed this round and records the pre-fix snapshot. Step 5b replaced with the mirrored code-review block (5a's manager-rule guardrails stay inline). Fix Summary shows rounds of 3 and the Open Minor Findings table. Red flags :367 (lenses) and :372 (Tier 2) kept — Tier 2 wording now says a touched-domain Tier 2 agent stays; new flags for headcount padding, judgment-scoped re-review, and claiming clean at the cap.
7. **`skills/sdlc-plan/SKILL.md`, `skills/sdlc-lite-plan/SKILL.md`** — Selection Rule: "When in doubt, include" replaced by coverage-not-headcount wording with AOP5 as a rule (beyond five, a one-sentence unique-contribution statement) and MTS4 specialists; the existing `Consult [sdlc-root]/knowledge/architecture/agent-orchestration-patterns.yaml` lines kept (phrasing contract). Plan review: mirrored plan-review block added; classification now dedups, calibrates on the shared scale, and fills the `Scope change` column; re-review trigger (1) reads `Scope change` instead of `Severity = critical` (triggers (2) and (3) unchanged, full step-1 roster unchanged, no narrow re-review, no re-review for non-scope fixes); revision checklist counts minors and scope-change findings; stopping condition is the exit bar with an Open Minor Findings table appended to the plan; external reviewer's 2-round cap sits inside the 3-round loop cap. Lite-plan flow diagram redrawn to show the trigger and cap. New red flags on severity-vs-scope triggers, the cap, reviewer reuse, and headcount padding.
8. **`skills/sdlc-create-reference-doc/SKILL.md`** — CRITICAL/HIGH/MEDIUM/LOW reviewer format and the "no CRITICAL, HIGH, or MEDIUM" exit replaced by the shared critical/major/minor scale (read as impact on a reader) and the exit bar, used as-is. § 5 Fix Loop carries the mirrored code-review block; the step 4 dispatch is round 1; the standing reviewer for narrow re-review is `code-reviewer` (on every quorum). Open minors are listed in the commit body (commit template updated). Flow diagram and red flags updated.
9. **`process/agent-selection.yaml`** — Selection Process step 7: coverage, not headcount; AOP5 beyond five; MTS4 specialists; lenses are not headcount.
10. **`knowledge/architecture/agent-orchestration-patterns.yaml`** — AOP5: note that review rosters apply it through the Step A roster rule, using the one-sentence test rather than splitting the round. No rule change.
11. **`process/external-review-gate.md`** — Severity vocabulary points at `finding-classification.md`; external findings are deduplicated and calibrated with internal ones; the 2-round gate cap is reconciled with the 3-round loop cap (both apply, whichever first; gate re-entries consume loop rounds) for execution and plan review; the plan-review rubric now defines the three severities for the external model. **`templates/external-review.sh.template`** default-format line defines them too.
12. **`CLAUDE-SDLC.md`** — Direct Dispatch "Review before committing": "dispatch ALL relevant agents… re-review until clean" replaced by a pointer to the loop plus the one-line roster / re-review / exit / cap summary (self-contained for target CLAUDE.md files). Escalation list mentions the review-loop round cap.
13. **`process/README.md`** — `review-fix-loop.md` and `finding-classification.md` rows describe what each now owns; consumer counts corrected to 7.
14. **`templates/result_template.md`, `templates/sdlc_lite_result_template.md`** — New Open Minor Findings section.
15. **`process/discipline_capture.md`, `process/collaboration_model.md`, `process/github-checkpoints.md`, `bundles/github-provenance/fragments/{sdlc-execute,sdlc-lite-execute,sdlc-plan}.md`** — Stale "review-fix" skill row retitled to `sdlc-review-code`; escalations mention the round cap; CP-7 / plan checkpoint wording "loop clean" → "meets its exit bar".
16. **`agents/sdlc-reviewer.md`** (hardlinked to `.claude/agents/sdlc-reviewer.md`) — § Cross-skill DRY: `MIRROR` blocks are exempt from extraction recommendations; new mirrored-block drift check (copy must match the source exactly; a listed consumer with no copy is major).
17. **`.claude/skills/ccsdlc-audit/references/compliance-methodology.md`** — Dimension 10 check 5: mirrored-block drift, with a BSD-safe shell check (verified against all six copies and against a deliberately drifted copy); scoping rule exempting `MIRROR` blocks from extraction recommendations.

18. **Quality gate** — `sdlc-reviewer` dispatched in three parallel passes (execute pair, review-code + reference-doc, plan pair); 0 critical, 10 major, 20 minor, 10 nit in total. The plan pass walked trigger (1)–(3) before and after and confirmed plan re-review fires in exactly the same cases. Applied: the snapshot mechanism change above (reference-doc pass: the doc is a new untracked file); `sdlc-review-code` now emits the Classification Table before fixing (FIX / INVESTIGATE / DECIDE / PRE-EXISTING), runs the full verification gate after fix rounds, and moves a parenthetical `agent-context-map.yaml` instruction into its own sentence (phrasing contract); reference-doc minors get the batched pass before being listed, classification and External-Gate-not-applicable notes added, diagram gains the cap/escalation branch; execute skills' descriptions and round-1 roster now include the standing pair, every round emits the Step A checklist, Step E paragraph carries the gate cap and never-block rule, a round-cap escalation outcome rule, CHECKER-mode re-audits follow the loop rules, Open Minor Findings wired into § 3 / result-doc lists, lite/full red flags aligned, and stale step references fixed (2c→2b, 3c→3d, 3d→3e, 3b→3c, "L143"); plan block now records the pre-revision Files list and phase/agent assignments before the revision dispatch and defines the roster as the round-1 dispatch checklist; `sdlc-plan` diagram gains the re-review/cap loop; lite-plan diagram no longer lets a minors-only round skip the writer; plan checklists say "round N of 3"; `manager-rule.md` allowed-edits list covers the Open Minor Findings table; `sdlc-lite-plan` points at `agent-selection.yaml`; `sdlc-plan` bare `playbooks/README.md` path fixed; Integration/Uses lists include the two process docs. Mirror drift check re-run after every source edit: all six copies identical. Not applied (pre-existing, out of scope): skill body length and the `sdlc-plan` Integration section shape. The gate then ran the new loop on itself. Round 2 sent the full roster, because round 1 had major fixes, and found 0 critical/major and 14 minors. Those 14 went into one batched pass: escalation-outcome wording; `review-fix-loop.md` step qualifiers; CHECKER round counting; lite description; red-flag merge and parity; the `sdlc-plan` diagram gate; AGENT-RECONFIRM limited to round 1; "round-1 roster" naming; review-code's pre-round-1 gate exemption; the Tool Rule link; the per-round checklist; and the `sdlc-reviewer` unresolvable-source rule. The batch also covered `sdlc-develop-skill` and `ccsdlc-create-skill` (item 19). Round 3 sent the narrow roster, since every touched file was named in a finding, and found 0 critical/major, 4 minors and 2 nits. The loop exited at the cap, and these were listed as **Open Minor Findings** for CD. CD then directed fixing all four before the v1.9.0 tag was redone; each row says how it was resolved:

| # | Finding | Location | Why still open |
|---|---------|----------|----------------|
| 1 | When CD directs proceeding past the round cap with majors open, the step 3 precondition and the "Review loop complete — no critical or major findings open" announcement would be false. The skills should say to skip the announcement and record the open findings and CD's direction in the result doc. | `sdlc-execute` / `sdlc-lite-execute` § 2 escalation paragraph | **Resolved:** the escalation paragraph now skips the announcement and records the open findings and CD's direction; step 3's precondition admits the CD-directed path |
| 2 | The `sdlc-plan` diagram's re-review edge loops back to node 5, whose label still says "AGENT-RECONFIRM". Prose says reconfirm is round 1 only. | `sdlc-plan` flow diagram | **Resolved:** node relabelled "AGENT-RECONFIRM (round 1 only) … re-review: frozen roster, no reconfirm" |
| 3 | `sdlc-plan` CHECKER-mode re-audit has no Classification/`Scope change` table, roster, or escalate-at-cap rule. Its trigger is not mechanically evaluable. | `sdlc-plan` CHECKER step 6 | **Resolved:** plan audits classify with the `Scope change` column and record Files/phase-agent state first; re-audits use the full round-1 roster; the cap escalates via `AskUserQuestion` |
| 4 | `sdlc-plan` does not say to re-emit the "Plan review round N of 3" checklist each round. `sdlc-lite-plan` says "copy it". | `sdlc-plan` § 5 Re-review | **Resolved:** both plan skills re-emit the checklist each round with N updated |

A narrow `sdlc-reviewer` check of these fixes found three more minors, all applied. `review-fix-loop.md` § Round Cap now owns the CD-directed-proceed rule: the still-open critical and major findings go in the Open Minor Findings table with their real severity and CD's direction, and `finding-classification.md` and both result templates say so. The plan checklist re-emit drops the external reviewer once its 2-round cap is spent. `sdlc-plan` CHECKER audits deduplicate and calibrate before classifying. Nits: the four skills that quoted a shortened Step A checklist header now quote it verbatim. The "step-1 list" sentence in `sdlc-lite-plan` is kept, because it is correct as a contrast with the dispatched set.

19. **`skills/sdlc-develop-skill/SKILL.md`, `.claude/skills/ccsdlc-create-skill/SKILL.md`** — The orchestration-skill requirement "Review-Fix Loop — reference to review-fix-loop.md" prescribed exactly the pointer-only form this change forbids; it now requires carrying the matching mirrored block verbatim and registering the skill in the mirror table.

**Deliberately kept:** "When in doubt, include" in `sdlc-develop-agent/references/enrichment-methodology.md` (external-content relevance mapping, not reviewer selection) and the other "3-strike" rules (`sdlc-tests-run` test failures, `parallel-dispatch-monitoring.md` dispatch failures, `debate-protocol.md`, `team-communication-protocol.md`, `debugging-methodology.yaml`, AOP debugging checks) are different rules about stuck hypotheses and failed dispatches, not the review loop. Not implemented (raised in the consult, not decided by CD): fixer return contract, stable finding IDs across rounds, whole-file PRE-EXISTING scope qualification, and headless parking/budgets at the cap. No manifest or `contract_changes.yaml` change — no files added, removed, or renamed. Neuroloom `pattern-mapping-rules.md` has no transformation for any changed phrase (`finding-classification`, `review-fix-loop`, severity); new knowledge references use the canonical `Read [sdlc-root]/knowledge/...` form outside parentheses — not a contract change.

**Rationale:** Termination comes from the exit bar and the cap, not from roster trimming alone: the critical/major bar plus three rounds bounds every loop, the mechanical re-review rule (Fable's version — execution reviews run on Sonnet, so no judgment-based scoping) stops whole-roster re-reviews after minor, file-local fixes, and visible Open Minor Findings keep the looser bar honest. One severity scale and one dedup step are prerequisites — a severity-keyed exit bar without shared calibration invites inflation and deflation. Reviewer reuse (D4) and a lighter lite tier (D6) were considered and rejected. Estimated effect ~$1.5–2.5k API-equivalent per month, mostly from rounds 2+ — an estimate, not a measurement. Versioning: **minor** bump (CD decision, 2026-10-06) — the mirrored-block convention and the shared loop contract are new process conventions with no forced migration behavior.

---

## 2026-09-22: sdlc-render becomes sdlc-explain — big pictures, few words `[contract-change]`

**Origin:** CD brought in Thariq Shihipar's (Claude Code team) published practice with artifacts: "use big pictures and few words" typed several times a day, inline SVG in artifacts, artifacts as explainers, "one picture + a hard limit beats three paragraphs of vibe", "show me the diff, not the essay — agents drown in prose", Claude is too verbose by default, and the `/eli5 <topic>` plugin (`anthropics/claude-plugins-community`, `eli5@claude-community`) used for "how does this module work", "why did we make this tradeoff", "what caused this incident". CD asked to fold this into `sdlc-render`, whether render / walkthru / eli5 should be combined, then clarified: the render was built as the reading aid for specs and plans, `sdlc-walkthru` has overtaken that, so the render no longer needs to be faithful — it needs to explain, the way eli5 does. Then: rename it to `sdlc-explain`, and remove any rules and documentation the change makes unnecessary.

**What happened:** A first cut kept three skills (faithful render, walkthrough, a new explainer) sharing one doctrine. CD's clarification collapsed that: with the comprehensive read owned by the walkthrough, a faithful render and an explainer of the same deliverable are the same artifact with different fidelity — and the lossy one is the one people read. So the render *is* the explainer. Merged, renamed, and everything built for the faithful-render era removed: the verbatim content rule, the four-question audience/purpose/emphasis scoping, audience-variant profiles, the per-section slide layout with review checkboxes, tab auto-generation, filter chips, the component-by-component document-type profiles, and the Content Review Deck component in the design system.

**Changes made:**

1. **`skills/sdlc-render/` → `skills/sdlc-explain/SKILL.md`** — Renamed and rewritten as the eli5 explainer. Subject resolution table (deliverable → catalog and document type; module → code; tradeoff → specs/ADRs/knowledge layer/changelog; incident → incident doc and fixing commits), verify-before-draw under the Code Verification Rule with a sources footer, the "one thing" discipline (≤12-word title), storyboard budgets (3–8 pictures, 12 for a many-phase plan; ≤40 words per picture; ≤30 × pictures total, binding; zero paragraphs), a beat → picture-type table, open decisions always get a picture, inline-SVG-only drawing rules, one picture per screen, jargon glossed inside the picture. Post-skill mode uses the document type's storyboard with no Q&A; manual mode has no scoping Q&A either — the only question is a disambiguation. Deliverable explainers still live beside their markdown (staleness conventions unchanged); question explainers go to `docs/current_work/explainers/`. Twelve Red Flags; four validation criteria. Triggers keep `/sdlc-render` and "render the spec/plan" so muscle memory still lands, and add `/eli5`, "eli5", "explain like I'm 5", and explainer-shaped questions.
2. **`process/html-rendering.md`** — Rewritten. Philosophy now says HTML explains, it does not transcribe. New § "Visual Doctrine: Big Pictures, Few Words" (seven rules, credited to Thariq's practice). "Two Categories" are now explainers and exploration artifacts, with a table relating them to the walkthrough. § Post-Skill Offer keeps the opt-in, precedes-approval, and walkthrough-as-peer rules and the skill → storyboard table. § Document-Type Storyboards replaces the component-by-component profiles: one row per type with its default beats. Removed: Layout Modes, Review Checkboxes, Tab Auto-Generation, Filter Chips, Audience Variants, Manual Render scoping, and the verbatim content rules. Staleness and sharing kept, trimmed.
3. **Ten post-write offer points** (`sdlc-plan` ×2, `sdlc-lite-plan`, `sdlc-execute`, `sdlc-lite-execute`, `sdlc-idea`, `sdlc-handoff`, `sdlc-audit`, `sdlc-create-reference-doc`, `sdlc-debug-incident`; `sdlc-review-code`'s two-line variant) — Each carried a near-verbatim paragraph re-describing how to render. Replaced with one line: offer an explainer (`sdlc-explain`, named storyboard) or a walkthrough, never unprompted, mechanics in the process doc. "Render precedes approval" wording in `sdlc-plan` / `sdlc-lite-plan` (steps and Red Flags) now says explainer.
4. **`skills/sdlc-walkthru/SKILL.md`** — Step 4 routes by shape of the question: *see* one mechanism → `sdlc-explain`; *manipulate* it → an exploration artifact. Description, Complements, Does NOT replace, and Red Flags reference the explainer instead of the render.
5. **`templates/html-design-system.html`** — Removed the Content Review Deck (section 21): its CSS, print rules, TOC entry, demo markup, and the localStorage review-state script. The presentation Slide Deck (section 20) stays — it is the explainer's optional one-picture-per-screen stepper. Footer attribution updated.
6. **`CLAUDE-SDLC.md`** — The post-write rule now offers explainer or walkthrough, and a second paragraph states the visual doctrine and `/eli5`.
7. **`process/commands.md`** — `/sdlc-render` row replaced by `/sdlc-explain <subject>` / `/eli5 <subject>`; walkthru row calls it the explainer's peer.
8. **`skeleton/manifest.json`** — `skills/sdlc-render/SKILL.md` → `skills/sdlc-explain/SKILL.md`.
9. **`skeleton/contract_changes.yaml`** — Entry `0015`, `rename_skill` `sdlc-render` → `sdlc-explain`, with notes on the offer-paragraph rewrite and the design-system removal.
10. **Quality gate** — `sdlc-reviewer` dispatched on the rewritten skill, then across the whole change set (three parallel passes on the two rendering skills, the ten lifecycle skills, and the process-doc wiring). Second round applied: a leftover "Render precedes approval" paragraph deleted from `sdlc-plan`; `sdlc-review-code` and `sdlc-audit` codebase-health mode now offer the walkthrough alongside the explainer; the stale "tabs and collapsibles only" clause in `sdlc-idea` / `sdlc-plan` exploration-artifact provisions replaced with the explainer's static, stepper-only rule; one missed "render" noun in `sdlc-walkthru`; `§ Post-Skill Offer` casing normalized across all pointers; two Key References descriptions in `CLAUDE-SDLC.md`. First round on the skill (4 minor findings, all applied): "render" as a noun replaced by "explainer" throughout the body (the `/sdlc-render` and "render the spec/plan" triggers stay, deliberately); a garbled § Sharing cross-reference fixed; the Visual Doctrine section trimmed to a pointer so it matches the DRY-notes claim; the Code Verification Rule no longer re-described inline.

**Rationale:** Prose is where the human in the loop becomes the bottleneck; a picture with a hard limit is how they stay in the loop without reading everything. Once the walkthrough owns "nothing load-bearing omitted", a second HTML view that also tries to keep everything is dead weight — and the machinery built to make a faithful render reviewable (slide decks, review checkboxes, audience scoping) is dead weight with it. The community plugin's three-line prompt is preserved as the skill's spine; cc-sdlc adds grounding (verify before draw, cite sources, always draw the open decisions) so that a lossy picture is never a false one. Versioning: a skill rename is a breaking contract change → **major** bump when CD next tags.

---

## 2026-09-02: sdlc-reviewer quality-gate fixes for the two new skills

**Origin:** `sdlc-reviewer` dispatched on both skills added today (`sdlc-manage-github`, `sdlc-walkthru`) per the new-skill quality gate. Eight findings total; six applied, two declined with rationale.

**Changes made:**

1. **`skills/sdlc-manage-github/SKILL.md`** — 8 bare `github-checkpoints.md` references expanded to `[sdlc-root]/process/github-checkpoints.md` (path-variable rule); recipe headers renamed `### Recipe N:` to disambiguate from the Steps numbering; Integration gains the board-roles-vs-catalog-statuses relationship (roles are a deliberate per-project taxonomy; the catalog stays canonical) and documents why the recipes stay inline rather than in `references/` (an extra read-hop is skippable indirection under the directive-inlining convention — declining the extraction suggestion).
2. **`skills/sdlc-walkthru/SKILL.md`** — `AskUserQuestion` gate question now cites `[sdlc-root]/process/collaboration_model.md` § Tool Rule; the Code Verification Rule citation names its home (project CLAUDE.md); the Manager Rule section names the dispatch mechanism. Declined: renaming `walkthru` → `walkthrough` — the contraction matches the trigger phrases and the originating project's installed skill name, which keeps migration continuity.

**Rationale:** The quality gate exists precisely for ported content — both declined findings are deliberate design choices now documented in place, so the next reviewer reads a decision instead of re-flagging a gap.

---

## 2026-09-02: Adopt sdlc-walkthru from paire-appetit — guided artifact walkthroughs as the render's peer

**Origin:** paire-appetit built `sdlc-walkthru` as a comprehension-first alternative to the HTML render: an SDLC artifact delivered as a paced, part-by-part guided tour — CD paces with "next", questions are answered against verified code, and feedback is classified and dispatched to revision agents mid-flight. Its first use surfaced three material spec corrections a static read had missed. Fully generic apart from two project references, so it upstreams as a core skill (not a bundle — no external dependencies).

**Changes made:**

1. **`skills/sdlc-walkthru/SKILL.md`** — New core skill, ported near-verbatim: preflight segmentation by story (4–7 parts, chaptered past ~8), the pacing contract, part-delivery rules (≤350 words, lead with the claim, one part per turn), verify-then-answer for questions, feedback classification via the invoking skill's revision protocol (SPEC-REVISION et al.), wrap-up-before-gate. Generalized: the project-specific principles reference now consults `[sdlc-root]/knowledge/agent-context-map.yaml`; paire's terminology example dropped.
2. **`process/html-rendering.md`** — § Post-skill render offer: the walkthrough is the render's peer at every offer point — skills offer both consumption modes; whichever CD picks resolves before any approval question. (This closes the follow-up paire's own Integration note recorded as not-yet-done.)
3. **`CLAUDE-SDLC.md`** — Post-write render-offer paragraph updated to offer the walkthrough alongside the render.
4. **`skeleton/manifest.json`** — `skills/sdlc-walkthru/SKILL.md` added to `source_files.skills`.
5. **`process/commands.md`** — `/sdlc-walkthru` row.

**Rationale:** A document's job is durability; a decision-maker's job is judgment. The walkthrough serves the approval gates the render already serves, with a different consumption mode — and it demonstrably surfaces corrections a static read misses. New installs get it via the normal file copy; existing installs receive it on next migration as an ordinary new framework skill.

---

## 2026-09-02: Unbuilt-Capability Rule, launch-recipe skill convention, additive-contract versioning

**Origin:** Three adoptions from reviewing paire-appetit's recent evolution alongside this session's own decisions. (1) Paire's newest CLAUDE.md rule (their commit of 2026-09-02): a session investigated only the exposed application layer, concluded a leadership-requested capability "does not exist," and cut the language unilaterally — when the underlying data actually supported building it. (2) Paire's project-local `verify` skill — a build/launch recipe with accumulated environment gotchas — is a pattern worth naming upstream even though its content is project-specific. (3) CD decision on versioning for this release.

**Changes made:**

1. **`CLAUDE-SDLC.md`** — New § Unbuilt-Capability Rule: Ask, Don't Silently Cut (generalized from paire's). "Not found in the codebase" is a reason to ask, never to unilaterally cut or soften a stakeholder's request: check the underlying data (not just the application layer), ask via `AskUserQuestion` with what exists vs. what would need building, and never present a cut as a fait accompli — doubly so for leadership requests, whose phrasing may be deliberately illustrative.
2. **`process/verify-command.md`** — New § Companion: the Project Launch-Recipe Skill: the convention of a project-local `.claude/skills/verify/` skill capturing launch commands, end-to-end drive instructions, and accumulated environment gotchas; seeded on first rediscovery, grown per gotcha. The framework defines the convention; the content stays project-specific.
3. **`CLAUDE.md`** (source repo) — Versioning refinement (CD decision, 2026-09-02): purely additive `contract_changes.yaml` entries — opt-in bundle debuts, manifest field additions with back-fill defaults — are **minor**, not major; major is reserved for entries that force behavior change on existing installs.

**Rationale:** (1) is a judgment-boundary rule that generalizes cleanly: codebase absence ≠ infeasibility, and the requester owns the call. (2) names a pattern the built-in `run` behavior already looks for, so projects stop rediscovering their own launch procedure. (3) keeps major bumps meaningful — a convention no project is forced to adopt should not signal breakage.

---

## 2026-09-02: Debut github-provenance bundle (upstreamed from paire-appetit D52)

**Origin:** paire-appetit built a full GitHub provenance convention as their D52 — every tracked deliverable narrated into a GitHub issue via lifecycle checkpoints (CP-1…CP-12 + CP-S1/S2), with Projects v2 board tracking under a forward-only floor rule, a never-block invariant, SHA-pinned artifact links, and a read-only reconciliation audit dimension. It was live-verified against real boards (their Phase 6), which among other things discovered that GitHub accepts a wrong board's option ID silently — making name-then-resolve-per-session the only guard against silent mis-writes. This entry generalizes and upstreams the whole convention as an opt-in bundle. Design cross-checked via the external review gate (Codex, 18 findings triaged): config survives migration via a PROJECT-SECTION-wrapped config block, "configured" is machine-defined (`enabled: true` set last in Enablement), issues-only mode (`board: none`) supported, label provisioning and preflight in Enablement, predecessor detection at the migrate offer.

**Changes made:**

1. **`process/github-checkpoints.md`** — New policy doc (bundle-delivered). Owns the checkpoint map, column **roles** (`registered`/`spec-approved`/`executing`/`stakeholder-blocked`/`validated`/`staged`) mapped to per-project names/ranks in a `PROJECT-SECTION`-wrapped config block, the floor rule + CP-S2 exact-match exception, never-block + miss-log, catalog-wins + reconciliation cutoff, never-reopen, repo selection (single-repo first), labels (universal + project-defined conditionals), pre-deliverable `Parked:` promotion path, SHA-pinned links, commit conventions, call budgets with two exemptions, terminology + content prohibitions (config-extensible), all comment templates, failure classes, checkpoint confirmation carve-out, and the six recipe names. § Activation defines the two-stage gate (installed + `enabled: true`); § Enablement is the guided setup (preflight, board column verification, label provisioning, miss-log gitignore, cutoff, `enabled: true` last).
2. **`skills/sdlc-manage-github/SKILL.md`** — New skill (bundle-delivered). Interactive `gh` procedures for Projects v2 boards/issues (the github MCP tools 404 on board items), plus § SDLC Checkpoint Recipes: `create-or-link` (idempotent by `Dnn` prefix, `registration`/`parked` modes, promotion path, idempotent board add), `resolve-and-write-status` (role→name→ID per session, floor rule, CP-S2 flag, NEVER-WRITE hard guard, no-op in issues-only mode), `link-sub-issue`, `commit-and-push-artifact` (pathspec-only, rebase-once, SHA re-capture), `log-miss` (atomic JSONL append), shared failure-class→action lookup, and the verified cross-board option-ID hazard note.
3. **`bundles/github-provenance/fragments/*.md`** — Eight fragments injected as `BUNDLE-SECTION` blocks: checkpoint ownership sections for `sdlc-plan` (CP-1/2/3, S-pair), `sdlc-lite-plan` (CP-1/3, S-pair — no spec gate), `sdlc-execute` (CP-4–9, S-pair), `sdlc-lite-execute` (CP-4/5/7/8, S-pair — no CP-6/9), `sdlc-handoff` (CP-11/11b), `sdlc-archive` (CP-10 two-part, CP-12, parked closure, archive-time checklist executor); a Dimension 10 dispatch hook for `sdlc-audit`; and the full § GitHub Provenance Reconciliation (10a–10j) for `sdlc-compliance-auditor`. Every fragment opens with the activation gate and inlines the DIRECTIVE-level rules (never-block, comment-before-Status, the CP-3/CP-6 trap notes) while reading DATA (templates, ranks) from the policy doc.
4. **`skeleton/manifest.json`** — `bundles.github-provenance` registered with `skills`, `process`, and `fragments`.
5. **`skeleton/contract_changes.yaml`** — Entry 0014 (`bundle_debut`) with predecessor-detection notes for hand-rolled installs (paire-appetit itself: adopt-preserving-config, retire hand-wrapped equivalents on their next migration); bundle_debut type comment updated for the extended shape.
6. **`process/commands.md`** — `/sdlc-manage-github` row (marked as bundle-delivered).
7. **`CLAUDE.md`** (source repo) — `bundles/` row in the structure table; consistency-check globs and manifest comparison extended to bundle entries.
8. **Post-D52 refinement sync** — paire evolved the convention after the initial port was drafted (their commits of 2026-08-14…24, pulled mid-session); all four refinements are folded in: closed label taxonomy with the **silent label auto-creation** hazard (the REST create never fails on an unknown label — replaces the obsolete unknown-label retry fallback), § Issue Types (`Bug`/`Feature`/`Task` set on the same REST create call, `gh issue create` has no type flag; type silently dropped without push access → audit is the detector), § Board Fields: Ownership (human-owned fields incl. the Test Verdict example, the assignees convention, and the deliberate absence of estimate fields), the follow-up-issues-start-at-`registered` rule (with the originating project's 17-misfiled-issues incident), the completion-lives-in-comments rule (policy + skill + Red Flags — bodies go stale; CP-9–12 outcomes are comments), the full-read-before-classify triage rule, audit 10h upgraded from label presence to **taxonomy parity** (extra labels are drift; untyped open issues; stale column-scoped verdicts, report-only), and paire's create-or-link step-numbering fix ("skip to step 4 — step 3 is creation-only").
9. **External implementation review fixes (Codex, second pass — on the diff, not the plan)** — bundle-detection fallback restricted to skill paths so a hand-rolled `github-checkpoints.md` routes through §4.7 predecessor detection instead of being auto-marked installed; fragment injection extended to the content-merge flow (§2.2–§2.4 — most fragment targets are content-merged skills, not direct-copied files) in both `sdlc-migrate` and the marker doc; `installed_files` drift baselines explicitly include bundle-installed files (initialize + migrate back-fill); `create-or-link` step 4 now explicitly writes the `registered` option after a fresh board add (a new item is otherwise column-less) and states the comment-before-Status ordering on the link path; mechanical cautions added for `content.repository` shape and pagination-at-the-limit (recipe + audit dimension); the audit-skill fragment states outright that "all 9 dimensions" language is superseded when the dimension is active.

**Rationale:** The provenance layer makes SDLC work legible to people who will never open the markdown vault, without the issue ever becoming a second source of truth — the catalog stays canonical, the board is a projection corrected forward-only, and a checkpoint can never stall the work it narrates. Shipping it as a fragment-carrying bundle keeps core skills clean for the majority of projects that will not enable it, while adopters get the full DIRECTIVE-inlined sections and every future policy improvement on migration. The role indirection (`registered`…`staged`) keeps the checkpoint map stable across projects whose boards name columns differently, and `board: none` gives issue-only projects the narrative without Projects v2.

---

## 2026-09-02: Bundle fragment injection (BUNDLE-SECTION) and bundle process files

**Origin:** Upstream adoption of paire-appetit's GitHub provenance convention (their D52). The convention needs ~40–50-line checkpoint sections inside six core lifecycle skills plus an auditor dimension — content that must not ship as dormant dead weight to projects that decline the bundle, and must not freeze at install time the way hand-wrapped `PROJECT-SECTION` blocks do. Design cross-checked via the external review gate (Codex), which drove the idempotency, ordering, offline-validation, and predecessor-detection requirements. This is Phase 1 (mechanism); the `github-provenance` bundle itself is Phase 2.

**Changes made:**

1. **`process/project-section-markers.md`** — New § BUNDLE-SECTION Markers: upstream-owned sibling of `PROJECT-SECTION`. Labels namespaced `bundle/fragment`; declared in `manifest.bundles.<name>.fragments` (fragment source file → target framework file); injection is strip-then-append (idempotent), alphabetical bundle order, no nesting; hand-edits inside markers are lost on migration by design; presence must match `installed_bundles`/`bundle_fragments`; injection counts as a file write for adapter `post-file-write`. Installer ordering rule: copy files → inject fragments → record in manifest last (crash under-claims, re-run repairs). Direct-copy flow and Validation sections updated to match.
2. **`skeleton/manifest.json`** — `bundles._comment` documents the extended schema: optional `process` and `fragments` fields alongside `skills`. (Also normalized a stray-indent directory entry.)
3. **`skills/sdlc-initialize/SKILL.md`** — Phase 1b bundle offer lists process docs and fragment targets; effective install set includes bundle `process` files; fragment injection step after all copies; `installed_bundles`/`bundle_fragments` written only after files + fragments land; Enablement-section offer for bundles that need per-project configuration. Manifest schema example and field docs gain `bundle_fragments`.
4. **`skills/sdlc-migrate/SKILL.md`** — §2.0a: effective process list, file-existence fallback covers bundle process paths, fragments-are-refreshed rule. §2.1 marker preservation: new step 7 injects current fragments from source at `[target_tag]` after PROJECT-SECTION re-injection. §4.5: new step 4a maintains `bundle_fragments` (add injected, drop upstream-removed). §4.7: offer lists process/fragment surface; predecessor detection for bundles whose `process` paths already exist in the project (adopt-preserving-config vs. skip); accept path copies process files, injects fragments, records manifest entries last, offers Enablement.
5. **`agents/sdlc-compliance-auditor.md`** — Dimension 7 marker validation extended: `BUNDLE-SECTION` pairing, orphaned-bundle-content check against `installed_bundles`, partial-install check against `bundle_fragments`, nesting with `PROJECT-SECTION` is critical.
6. **`skeleton/contract_changes.yaml`** — Entry 0013 (`manifest_field_added`, `bundle_fragments`, default `{}`) documenting the schema extension and the adapter posture.

**Rationale:** Bundles could previously carry only whole skills, so any bundle needing hooks inside core framework files had two bad options: dormant sections shipped to everyone (recurring context cost in every downstream invocation, forever) or project-local `PROJECT-SECTION` blocks (frozen at install, silently staling as upstream evolves — the exact failure paire's hand-wrapped Dimension 10 block exhibits). Fragment injection gives bundles a third path: core files stay clean upstream, hooks exist only where the bundle is installed, and hooks refresh from source on every migration because migration overwrites with a clean upstream copy and re-appends the current fragment — no merging, ever. The mechanism is general-purpose: any future bundle (testing infrastructure, incident extensions) rides the same rails.

---

## 2026-07-21: 6n guard check verifies effective enforcement, not presence; versioning convention recorded

**Origin:** Sleeved D121 field report (via inter-session, evidence in Sleeved ADR-15 and the D121 result doc): their `zustand-selector-missing-useshallow` guard shipped with the rule set to `off` behind a stale justification comment — both 6n's "guard exists" check and their local wiring script read it as fully wired, because presence-in-config was checked but not effective enforcement. Related sub-gap: conditional-registration wrappers (`plugin.rules["x"] ? {...} : {}`) defeat text-grep wiring checks the same way. Caught only by a completion review. Sleeved correctly declined a local patch (framework owns check design) and fed it upstream.

**Changes made:**

1. **`process/guardrail-lifecycle.md`** — Freshness check 1 renamed "Guard exists and enforces": parse effective severity (`off` = CRITICAL, same as missing; `warn` = WARNING unless `notes` documents advisory intent), evaluate conditional registration for runtime collapse, skipped tests and continue-on-error CI steps count as not enforcing, known-bad-sample fallback when static reading is inconclusive. `location` spec and new Red Flag ("presence ≠ enforcement") updated to match.
2. **`skills/sdlc-audit/references/compliance-methodology.md`** — 6n check 1 extended identically.
3. **`CLAUDE.md`** — Versioning convention recorded (CD decision, v1.7.0/v1.7.1): minor for new contract surface (new cross-skill contracts, command surface, downstream data schema); patch for iterations, fixes, and check strengthening within existing contracts.

**Rationale:** The first field deployment of 6n produced a guard that passed the freshness check while enforcing nothing — the exact failure 6n exists to catch. One fix (read effective enforcement from config semantics, not string presence) closes both the severity blind spot and the conditional-wrapper gap.

---

## 2026-07-20: Review-time mechanization-threshold trigger in sdlc-review-code

**Origin:** Sleeved D121 (CD-approved, via inter-session): per-review pattern logging and audit-cadence triage were only connected by the next audit happening to run — a cluster could cross the mechanization threshold and sit unproposed for weeks.

**Changes made:**

1. **`skills/sdlc-review-code/SKILL.md`** — Step 6d: when logging brings a `promoted: false`, non-guarded cluster to 3+ occurrences within Dimension 6l's 30-day window (6l's threshold definition reused verbatim, not redefined), emit "Pattern {slug} crossed the mechanization threshold ({N} occurrences) — run `/sdlc-audit` to triage mechanization." Skips `mechanization_assessed: excluded` clusters. Nudge only — no triage or field-writing from within the review skill.

**Rationale:** Threshold crossings now surface in the same review that causes them, while the decision itself stays at audit triage where CD gates it.

---

## 2026-07-20: Guardrail exclusion marker — "assessed, deliberately not mechanized, do not re-propose"

**Origin:** Inter-session report from Sleeved's D121 reconciliation against the just-landed `guardrail-lifecycle.md` — first downstream contact with the contract found a gap: a cluster clearing the 3+ threshold whose manifestations are heterogeneous (would need a semantic allowlist that doesn't exist). CD chose exclusion, but the contract had no way to record it, so 6l and reflect would re-propose every cycle and CD would re-dismiss forever.

**What happened:** Sleeved adopted local fields `mechanization_assessed: excluded` + `mechanization_reason`; upstream adopts the same names verbatim so the local data becomes canonical on next migration.

**Changes made:**

1. **`process/guardrail-lifecycle.md`** — New § "Assessed and Excluded — Do Not Re-Propose": field schema, semantics (set only at triage; exclude ≠ defer; guards only — knowledge promotion unaffected; reversible at triage; new occurrences accumulate info-tier but never auto-reopen). Red Flag row for the re-propose nag.
2. **`skills/sdlc-audit/references/compliance-methodology.md`** — 6l.1 validates the fields; 6l.2 skips excluded clusters from guard-candidate output, lists them info-tier with reasons; output format shows the excluded section; triage note distinguishes decline-with-exclusion from defer.
3. **`skills/sdlc-reflect/SKILL.md`** — Step 4b skips excluded clusters.
4. **`skills/sdlc-review-code/SKILL.md`** — Step 6 optional-fields note covers the exclusion fields (don't strip them when appending occurrences).

**Rationale:** A promotion pipeline that cannot record "no, and stop asking" trains CD to ignore its proposals. Exclusion keeps the decision durable, audit-visible (info-tier listing, never hidden), and reversible — without turning every dismissal into a permanent burial. Additive only; no reference-pattern changes, no `[contract-change]`.

---

## 2026-07-20: Guardrail lifecycle, KEEP-IN-SYNC lens, codebase-health audit mode, verify-command convention (Sleeved upstream contributions)

**Origin:** Cross-repo handoff from Sleeved (`docs/current_work/ideas/cc-sdlc-upstream-contributions_handoff.md`, sourced from Sleeved's 2026-07-17 repo-wide quality audit). Four framework-shaped improvements identified downstream that would be clobbered by `sdlc-migrate` if implemented there.

**What happened:** Sleeved's `recurring-patterns.yaml` accumulated ~40 pattern clusters, several recurring for months because nothing converts a recurring pattern into a mechanized guard (lint rule, drift test, CI check) — and nothing re-evaluates guards once created. Separately: the `manually-synced-parallel-copies-drift` pattern hit 5 occurrences (copies diverging in the very commit adding the "keep in sync" comment); the audit's product-substrate sweeps proved a generic recipe worth a first-class audit mode; and the top agent-ergonomics gap was the absence of a discoverable one-shot verify command.

**Changes made:**

1. **`process/guardrail-lifecycle.md`** (new) — The cross-skill guardrail contract: LOG → THRESHOLD → PROMOTE → ENFORCE → RE-EVALUATE → MODIFY/RETIRE. Defines the `mechanized_guard` field on recurring-pattern clusters, mechanizability criteria (textual/structural/behavioral signatures), guard-freshness checks, the guard-modification-in-scope rule, and enforcement floors. Framework defines the loop; projects supply the actual rules/tests.
2. **`skills/sdlc-audit/references/compliance-methodology.md`** — 6l extended: validates optional `knowledge_entry`/`mechanized_guard` fields, flags guard-promotion candidates (mechanizable patterns at threshold) alongside knowledge-promotion candidates; triage promotion note covers the guard path. New **6n Mechanized Guard Freshness**: guard-exists, recurred-despite-guard, suppression-growth, never-fired checks.
3. **`skills/sdlc-audit/SKILL.md`** — Four modes (was three): new **Codebase Health mode** auditing the product substrate via three parallel read-only sweeps (test/CI activation, agentic ergonomics, observability blind spots) with SCOPE → SWEEP → SYNTHESIZE → ROUTE workflow; report to `docs/current_work/audits/`, gaps route to handoffs/plans/parking lots, never fixed in-mode. Dimension 6 summary, triage section (guard promotions + 6n findings), Red Flags, Integration, and frontmatter triggers updated.
4. **`skills/sdlc-audit/references/codebase-health.md`** (new) — Full health-mode methodology: dispatch discipline, the three sweep prompts, report format, merged top-gap ranking (cap 10), routing rules, recurring-pattern cross-referencing.
5. **`skills/sdlc-review-code/SKILL.md`** — Step 6 documents the post-promotion `knowledge_entry`/`mechanized_guard` fields and flags "recurred despite guard" in the patterns table; Step 5a adds the two-part guard-modification-in-scope rule; Integration references the lifecycle doc.
6. **`process/review-fix-loop.md`** — Step C: FIX findings matching a guarded (or plainly guardable) recurring-pattern cluster get two-part fixes — instance + guard — consumed by all execution skills.
7. **`skills/sdlc-reflect/SKILL.md`** — New Step 4b: session-scoped recurring-pattern guard scan (reuses 6l thresholds, no redefinition) proposing guard promotions and flagging recurred-despite-guard; report section, Red Flag ("reflect proposes, triage decides"), Integration updated.
8. **`process/review-lenses.md`** — Contract Safety Lens: manually-synced parallel copies bullet — a KEEP-IN-SYNC comment is itself a defect; require single source of truth or a drift-detection test; grep-based CI floor sanctioned.
9. **`process/verify-command.md`** (new) — The one-shot root `verify` command convention: chains the gates CI runs, documented in CLAUDE.md, invoked by the review-fix loop's verification gate.
10. **`skills/sdlc-initialize/SKILL.md`** — New Phase 9b: check for the verify command, offer scaffolding (chain what exists, report gaps, don't invent tooling); Phase 10 checklist line added.
11. **`agents/sdlc-compliance-auditor.md`** — Dimension 6 summary mentions 6l recurrence and 6n guard freshness.
12. **`process/commands.md`** — `/sdlc-audit health [scope]` row.
13. **`skeleton/manifest.json`** — Added `process/guardrail-lifecycle.md`, `process/verify-command.md`, `skills/sdlc-audit/references/codebase-health.md`.

**Rationale:** Review-pattern logging existed (review-code Step 6) and knowledge promotion existed (audit 6l), but the loop dead-ended at "agents were told" — nothing made the *machine* catch a recurring pattern, and nothing watched guards after creation. This closes the loop end-to-end with explicit ownership: review-code logs, reflect and 6l propose, CD decides at triage, projects implement, 6n re-evaluates, review loops maintain. The KEEP-IN-SYNC lens and verify-command convention are the two cheapest universal wins from Sleeved's evidence; the health mode generalizes an audit recipe already validated against a real repo. No knowledge-layer reference patterns were changed — all new references use canonical phrasing, so no `[contract-change]` tag is needed.

---

## 2026-07-19: Frontier once-over made unconditional for all promotion candidates

**Origin:** CD directive — promotion candidates should never be validated by shipped-deliverable evidence alone; every candidate must be reviewed by a frontier-tier agent (Codex external wrapper at xhigh, or Fable subagent) before reaching CD.

**What happened:** The Promotion Verification Gate had a skip path: a single well-evidenced entry (direct deliverable evidence, batch < 3) bypassed the judge panel entirely and went straight to CD. That entry never received any independent model review — inconsistent with the gate's own rationale, since deliverable recurrence proves a pattern was used, not that its embedded factual claims are true, and the compounding risk of a wrongly promoted entry applies equally to skip-path entries.

**Changes made:**

1. **`process/discipline_capture.md`** — Skip path narrowed: single well-evidenced entries may skip the screening panel (steps 2–4) but not the frontier once-over (step 5); the neutral payload is built for them and the once-over verdict accompanies the CD presentation. Step 5 restated as unconditional for every promotion candidate, including screening-skip entries.
2. **`skills/sdlc-audit/references/compliance-methodology.md`** — §6c evidence-production note and step 11a gate description updated to match: the once-over is unconditional; deliverable evidence alone never carries a candidate to CD without an independent frontier-tier fact-check.

**Rationale:** The once-over machinery already exists and runs as a single batch dispatch, so extending it to skip-path entries costs almost nothing while closing the only route by which a promotion candidate could become knowledge-store precedent with zero independent model review. Frontier budget stays concentrated at promotion time, where the risk asymmetry justifies it — parking-lot triage of non-candidates remains cheap.

---

## 2026-07-18: Standard external-review wrapper templates; drop "different model family" from model-facing prompts

**Origin:** CD follow-up to the 2026-07-17 planning integration: "we don't need to say 'from a different model family'. also, we can adopt a standard template from ~/Projects/neuroloom."

**What happened:** The gate doc's example wrappers were toy inline sketches, while the Neuroloom installation had a production-hardened wrapper pair (stdin passthrough to dodge ARG_MAX, `-o` final-message capture so codex noise never reaches the findings contract, `--sandbox read-only --ephemeral`, stderr egress disclosure, mktemp/trap cleanup, and empty-output-is-failure handling in the knowledge judge). The planning payload rubrics also told the external model it was "from a different model family" — unnecessary framing in model-facing text (the cross-family rationale belongs in the docs, not the prompt).

**Changes made:**

1. **`templates/external-review.sh.template`** (new) — Codex-backed standard wrapper adopted from the Neuroloom installation, with the embedded prompt generalized to payload-neutral: it defers to the payload's rubric header for artifact, task, and output format, so the one wrapper serves diff review, plan review, and approach consults.
2. **`templates/external-review-knowledge.sh.template`** (new) — Neuroloom's knowledge-judgment wrapper adopted as-is (paths converted to `[sdlc-root]`), including its contract difference: empty stdout exits non-zero so the Promotion Verification Gate falls back to an internal subagent judge.
3. **`process/external-review-gate.md`** — "Example wrappers" replaced by "Standard template": documents the shipped template, its operational details, and enable-by-copy instructions; the local-Ollama variant stays as the sensitive-codebase alternative. Wrapper-contract bullet updated from "cc-sdlc ships no default wrapper" to the template + copy/chmod stance. Knowledge-judgment section's inline example replaced with a pointer to its template. Removed "from a different model family" from the Codex example prompt and both planning payload rubrics.
4. **`skeleton/manifest.json`** — Both templates added to `source_files.templates`; `_templates_note` updated (non-.md template files install too; `*.sh.template` files are inert until a project copies and chmods them — the gate activates on the executable copy, never the template).
5. **`skills/sdlc-migrate/SKILL.md`** — Template copy rules widened from `templates/*.md` to all manifest-listed template files, with an explicit guard: never copy a `*.sh.template` onto the executable wrapper path, and never overwrite a project's enabled `external-review*.sh` (project-authored).
6. **`process/path-mappings.md`** — `templates/*.md` row generalized to manifest-listed template files.
7. **`CLAUDE-SDLC.md`** — Gate paragraph now names the shipped templates and the copy + chmod enable path.

**Rationale:** A production-tested wrapper encodes half a dozen non-obvious operational lessons; shipping it as a template means the next project enables the gate in one copy instead of rediscovering ARG_MAX limits and codex stdout noise. Keeping templates inert (`.sh.template`, non-executable, in `templates/`) preserves the gate's activation semantics — presence of the executable wrapper remains the project's explicit egress opt-in. And prompts sent to the external model should carry task instructions, not meta-commentary about the ensemble's composition.

---

## 2026-07-17: External reviewer becomes a first-class planning participant

**Origin:** CD directive — "integrate our external reviewer into planning as well. It should be more of a first-class resident in the SDLC if it is configured… deliberation between models is much stronger when they're of different families."

**What happened:** The External Review Gate participated only at execution time (post-internal-loop diff review) and knowledge promotion. Planning — where decisions are structural and cross-family disagreement is most valuable — had no external participation. The gate was also framed as "opt-in per run," leaving configured projects under-using a capability they had already paid to set up.

**Changes made:**

1. **`process/external-review-gate.md`** — Reframed intro as a lifecycle-wide participant with a three-point integration table (planning / execution / knowledge promotion). Added a "First-class once configured" presence policy: enabling is opt-in via wrapper presence, but once configured, participation is the default at every integration point, with named skip conditions the only sanctioned skips. Added § Planning Integration defining (1) the approach deliberation consult (payload, `RECOMMEND \| <approach> \| reason` output line, advisory-only, frontier/`xhigh`) and (2) the plan review ensemble member (spec+plan payload, `SEVERITY \| artifact § section \| finding` output, same classification table, `[external:<model>]` attribution, 2-round cap, mid-tier/`high` default). Generalized the wrapper contract so the payload rubric header owns task framing and output format (wrapper is transport; old-contract wrappers keep working via the default format); updated both example wrappers to be payload-neutral. Updated "When to run it" with per-point skip conditions and the planning invocation sites.
2. **`skills/sdlc-plan/SKILL.md`** — Step 3d: added `External consult:` line to the APPROACH-DECISION block and the external deliberation consult procedure (run before selecting when approaches are compared; on disagreement present both positions to CD via AskUserQuestion). Step 5: external reviewer added to the review dispatch checklist and roster (same round as domain agents), findings attributed `[external:<model>]` in the classification table, re-review participation capped at 2 rounds, Domain Agent Reviews attribution rule extended. Two new Red Flags rows (external reviewer is not code-review-only; disagreement is signal, not authority — neither defer nor ignore). Integration section links the gate doc.
3. **`skills/sdlc-lite-plan/SKILL.md`** — Step 3: external reviewer joins the review roster when configured (plan-only payload, mid-tier/`high`, `[external:<model>]` attribution, 2-round cap, never blocks on availability). Worker Agent Reviews attribution rule extended; new Red Flags row; Integration section links the gate doc.
4. **`process/debate-protocol.md`** — § Cross-Vendor External Reviewer updated: first-class once configured; final pass at execution time, but *alongside* the internal roster at planning time (plan review is a single ensemble round, not a fix loop — independence is maximized by parallel review).
5. **`CLAUDE-SDLC.md`** — "Optional external review gate" paragraph retitled "External review gate — first-class when configured" and extended to name the planning integration points.

**Rationale:** The value of an external reviewer comes from vendor-level independence — a different training distribution fails on different edge cases. That independence pays most where decisions are structural and cheapest to change: planning. Reviewing a plan costs a fraction of reviewing a diff, and a caught phasing or approach error avoids the 10x cost of unwinding it during execution. Making participation default-on when configured (instead of per-run discretionary) converts an occasional second opinion into genuine cross-family deliberation, while the advisory-only + same-triage + 2-round-cap constraints keep the Manager Rule and anti-conformity safeguards intact.

---

## 2026-07-13: sdlc-audit Deep Verify — opt-in retroactive knowledge content verification (§6m)

**Origin:** ChronoCore handoff (`sdlc-audit-deep-verify-mode_handoff.md`), sibling to the promotion-verification-gate handoff. After two worked runs of the multi-judge pattern (18-entry promotion batch, then a 674-entry full-store retroactive sweep that found 45 real defects — ~1 in 15 entries — in content unreviewed since ingestion), CD asked where the retroactive version should live upstream. Decision: an opt-in `sdlc-audit` mode — not the default run (an order of magnitude costlier than the file-read/grep dimensions), not a standalone skill (audit already owns provenance reading, the §6c authority matrix, and the step 11 triage flow the findings feed).

**What happened:** The Promotion Verification Gate covers content entering the store, but nothing re-verified content already inside — entries predating the gate, drifted since ingestion, or contradicting the code they describe (worked example: an entry claiming all four effect classes route through a pipeline that its own `pipeline:` field showed handles two). The ChronoCore sweep also had to invent tooling mid-session (a comment-preserving YAML entry remover, because `yaml.safe_dump()` round-trips destroy hand-authored `# =====` banners) that should ship with the mode, not be re-derived per project.

**Changes made:**

1. **`skills/sdlc-audit/references/deep-verify.md`** (new) — Full mode spec: opt-in-by-name activation (mirrors the external-review-gate's disabled-by-default shape); orchestrator-run, never the `sdlc-compliance-auditor` subagent (needs `AskUserQuestion`, judge dispatches, egress disclosure); mandatory pre-flight `AskUserQuestion` with cost estimate, egress disclosure, and scope selection (full / domain / stale-only via §6h / incremental since last `audit-sweep` provenance entry); claims-vs-reference content scoping with ambiguous files flagged to CD, never silently decided; judge mechanics by reference to the Promotion Verification Gate with `KEEP|DEMOTE` verdicts (screening tier, fact-check lens, frontier tie-breaks, once-over of the keep-bound slate); embedded reusable scripts (payload extraction + comment-preserving entry removal); demotion mechanics; provenance logging; red flags.
2. **`skills/sdlc-audit/references/compliance-methodology.md`** — New §6m dimension (explicitly excluded from the default sweep and from the auditor subagent's scan; sequence note added after step 11 list). §6c authority matrix gains a demotion row: Promoted/`[READY TO PROMOTE]` → `[NEEDS VALIDATION]` is CD decision (step 11), proposed with multi-judge DEMOTE verdicts, **batch-level approval per discipline acceptable** with factual-error dissents and splits listed individually — resolving the handoff's open question on demotion authority (CD-gated, but at batch granularity; per-entry adjudication at 45-demotion scale is the same failure mode the tie-break judge exists to prevent). Step 11 intro gains Deep Verify as a third candidate source; step 11c gains the Demote path (comment-preserving removal, parking-lot restoration with judges' reasoning, `Promoted →` ledger pointer fixes, `last_updated` bump, one provenance entry per sweep).
3. **`skills/sdlc-audit/SKILL.md`** — Three-mode frontmatter with deep-verify trigger phrases ("deep audit", "deep verify", "verify the knowledge store", "full content sweep"); modes table and Input Resolution rows (`/sdlc-audit deep-verify [scope]`) with an explicit "never activates implicitly" rule; new Deep Verify Mode section (workflow summary + non-negotiable gates, details in the reference file); Integration and Reference Files updated; red-flag row against opportunistic deep-verifying during a compliance audit.
4. **`knowledge/provenance_log.md`** — `source-type` enum gains `audit-sweep`; conventions note that sweep entries record scope/judge-config/counts and serve as the incremental-scope boundary marker.
5. **`process/commands.md`** — `/sdlc-audit deep-verify [scope]` command row.
6. **`skeleton/manifest.json`** — `skills/sdlc-audit/references/deep-verify.md` added to `source_files.skills`.
7. **`agents/sdlc-compliance-auditor.md`** — Explicit exception under "Full coverage": §6m is opt-in and orchestrator-run; the auditor never executes it and reports it as "opt-in, not run" in coverage rather than as a gap.

**Rationale:** The ~1-in-15 defect rate in never-reverified content justifies the capability existing; the two-hour/dozens-of-dispatches cost profile justifies it never running by default — the handoff's own answer to "should full-store re-verification be scheduled?" is "no: available, opt-in, on the project's cadence." Routing findings through the existing step 11 triage instead of a parallel flow keeps one authority model (the §6c matrix) governing every marker transition in both directions. The judge mechanics are referenced from the gate rather than duplicated, so the two-tier/fact-check/once-over refinements land in one place. Not a `[contract-change]`: no knowledge-layer reference phrasing changed.

---

## 2026-07-13: Promotion gate — two-tier judging (screen cheap, escalate splits), mandatory fact-checking lens, frontier once-over

**Origin:** Retroactive gate run over ChronoCore's 674 already-promoted knowledge entries: 540 unanimous PROMOTE, 12 unanimous DEMOTE, **122 splits** — far too many for one-by-one CD adjudication. Sampling showed the splits were signal, not noise: Codex was fact-checking specific claims embedded in entries (PostgreSQL lock-escalation semantics, `REINDEX CONCURRENTLY` locking, OCI image-signing order, stale DORA thresholds, a 4xx-retry rule contradicting its own 429 guidance) while the Fable judge evaluated "is this a recognized general pattern?" and passed them. CD directives: run the initial external-judge pass at a low/mid tier with medium/high reasoning, elevate model and/or effort for tie-breaks, and add a final high-model once-over to verify the lower tiers got it right.

**What happened:** The gate as first shipped ran everything at the frontier tier (`xhigh`) and escalated every split to CD with full reasoning — a design that worked at prototype scale (18 entries, 5 splits) and collapses at batch scale (674 entries, 122 splits). The retro also exposed a judge-instruction gap: nothing required judges to verify embedded factual claims, so a pattern-recognition lens could PROMOTE entries containing checkable errors.

**Changes made:**

1. **`process/discipline_capture.md`** — Gate step 2 becomes the **screening tier**: external judge at a balanced/mid-tier `CODEX_MODEL` with `CODEX_REASONING_EFFORT=high`; subagent judge at `model: "opus"`. Step 4's split handling becomes **escalate model/effort, not CD**: one fresh frontier-tier tie-break judge (frontier `CODEX_MODEL` at `xhigh`, else `model: "fable"` subagent), blind to the split, same fact-checking instructions; the 2–1 majority applies with dissent recorded. New requirement in step 2: every judge's instructions must demand fact-checking of specific claims (numeric thresholds, version-sensitive benchmarks, protocol/API semantics, internal consistency) — a recognized pattern containing a false specific claim is a DEMOTE. New flag rule: a 2–1 PROMOTE overriding a factual-error dissent is flagged prominently to CD rather than buried by the majority. New step 5: **frontier once-over** — the full promote-bound slate (unanimous and tie-broken PROMOTEs) gets one final frontier-tier judgment as a single batch dispatch, blind to earlier verdicts, before CD presentation; its DEMOTEs are frontier dissents flagged to CD, never silently applied or discarded. Demote-bound entries are not re-reviewed — the risk is asymmetric (a wrong promotion compounds; a wrong hold-back waits a cycle).
2. **`process/external-review-gate.md`** — § Task-Based Model Selection effort guidance rewritten as "screen cheap, escalate splits" (frontier tier reserved for tie-breaks, the final once-over, and high-risk diffs); Knowledge-Judgment Wrapper section documents the tiers; example knowledge-judge wrapper default effort `xhigh` → `high` and its prompt gains the fact-checking instruction.
3. **`skills/sdlc-audit/references/compliance-methodology.md`** — §6c evidence-production note and step 11a updated to the tie-break flow (splits resolved by frontier-tier judge, factual-error dissents flagged to CD) plus the final frontier once-over before 11b, instead of per-split CD escalation.

**Rationale:** Two empirical lessons from the first at-scale run. (1) Split volume grows with batch size, so the human can't be the tie-breaker — but a frontier-tier judge can be, while CD keeps batch-level authority and gets the high-value splits (factual-error dissents) surfaced instead of all 122. (2) The most valuable verdicts came from fact-checking embedded claims, not recognizing patterns — so that lens is now a required judge instruction rather than an accident of which vendor's model happened to apply it. Screening at mid-tier/high is the cost floor that makes 674-entry batches feasible; the retro showed unanimity is the common case (82%), so frontier capacity is only spent where it pays: the ~18% that split, plus one batch-level once-over that backstops the screening tier on everything about to enter a knowledge store.

---

## 2026-07-13: Task-based model selection for Codex-backed external-review wrappers

**Origin:** CD directive in a cc-sdlc source session: when Codex is configured as an external reviewer, allow the orchestrator to choose model and reasoning effort per task (`codex -m <model> --config model_reasoning_effort="xhigh"`), resolving current model names at runtime from https://developers.openai.com/api/docs/models.

**What happened:** The wrapper contract gave the wrapper sole ownership of model choice, so every external review ran at the wrapper's single hardcoded configuration regardless of stakes — a docs-only diff and a knowledge-promotion verdict got the same model and effort.

**Changes made:**

1. **`process/external-review-gate.md`** — New "Task-Based Model Selection" section: Codex-backed wrappers pass through optional `CODEX_MODEL` / `CODEX_REASONING_EFFORT` env vars set by the invoking skill at the call site; wrapper defaults apply when unset. Model names must be resolved at runtime from OpenAI's model catalog (WebFetch https://developers.openai.com/api/docs/models), never recalled from training data — if the catalog can't be fetched, leave `CODEX_MODEL` unset rather than guess. Effort guidance: top-tier model at `xhigh` for high-stakes single-shot judgments (promotion verdicts, auth/payments/migrations/concurrency diffs), `medium` for routine second opinions. Wrapper-contract bullet updated (wrapper provides the *default* model, honors the passthrough); both Codex example wrappers updated — diff reviewer defaults effort to `medium`, knowledge judge to `xhigh`. Egress disclosure now names the actual model used.
2. **`CLAUDE-SDLC.md`** — External review paragraph mentions the env-var convention and the runtime model-resolution rule.

**Rationale:** External review quality should scale with task stakes, and the framework shouldn't embed model names that rot — OpenAI's catalog changes faster than this repo. Env-var passthrough keeps the wrapper contract intact (project still owns endpoint, egress policy, and defaults) while letting the orchestrator escalate a high-stakes judgment to a frontier model at maximum effort without editing the wrapper.

---

## 2026-07-13: Promotion Verification Gate — multi-judge evidence before knowledge promotion

**Origin:** ChronoCore handoff (`promotion-verification-gate_handoff.md`). In a ChronoCore session, 18 `[NEEDS VALIDATION]` parking-lot entries were bulk-promoted on the orchestrator's own judgment, violating the §6c authority matrix ("Proposed with evidence during interactive triage"). A retrofitted 3-judge review (self + Codex + Fable subagent) demoted 10 of the 18 — empirical proof that single-agent self-certification fails at exactly this transition. CD asked for the gate to be formalized upstream. Design was reviewed by two independent judges (Codex via `codex exec`, plus this session's own analysis) before implementation; both agreed with three amendments adopted below.

**What happened:** Promotion to a knowledge store had a CD-only authority rule but no defined evidence-production mechanism — step 11a said candidates need "evidence" without saying how it gets produced, so orchestrators substituted their own reasoning. Worse, `sdlc-archive` step 9c instructed applying `[READY TO PROMOTE]` as a silent "reasonable default," directly contradicting the §6c matrix.

**Changes made:**

1. **`process/discipline_capture.md`** — New "Promotion Verification Gate" section before the Promotion Workflow: neutral no-verdict evidence payload; two independent non-orchestrator judges (external `external-review-knowledge.sh` wrapper if configured, high-tier Fable/Opus subagent always, second subagent as fallback); `N | PROMOTE|DEMOTE | justification` verdict format; the orchestrator does not vote or break ties; unanimous-PROMOTE goes to CD as verified, unanimous-DEMOTE is not proposed, splits escalate to CD with each judge's full reasoning. Proportionality rule: full gate required for batches of 3+ entries or any weakly-evidenced entry; a single well-evidenced entry may present its evidence directly (lighter path replaces the judges, never the CD decision). Rules section's audit-triage carve-out now points at the gate as how CD's decision gets evidence.
2. **`process/external-review-gate.md`** — New "Knowledge-Judgment Wrapper" section: parallel convention `[sdlc-root]/external-review-knowledge.sh` (separate wrapper, not a mode flag — different artifact, different contract), stdin = neutral payload, stdout = `N | PROMOTE|DEMOTE | justification`, non-zero exit falls back to a second internal subagent, same egress rules, with a Codex example wrapper.
3. **`skills/sdlc-audit/references/compliance-methodology.md`** — §6c gains an "Evidence production" note wiring the matrix's evidence requirement to the gate; step 11a specifies when to run the gate before 11b and how verdicts map to the candidate list (unanimous-DEMOTE drops the candidate with dissent appended to the parking-lot entry).
4. **`skills/sdlc-archive/SKILL.md`** — Step 9c no longer applies `[READY TO PROMOTE]` as a silent default (that contradicted the §6c CD-only rule): validated entries are flagged as promotion candidates in the triage table for CD, or annotated `(promotion candidate — [date])` if the table is skipped. Added an explicit note that archival identifies candidates but does not adjudicate — the gate runs at promotion time (audit step 11), keeping archival fast by design.
5. **`CLAUDE-SDLC.md`** — External review gate paragraph mentions the parallel knowledge-judgment wrapper.

**Rationale:** A knowledge store entry is precedent every future agent reads, so a bad promotion compounds — and the ChronoCore data shows self-certification approves bad promotions at a >50% rate. The gate's key design points came from the prototype and the two-judge design review: judges must reason from a shared verdict-free payload (independence), the orchestrator must not tie-break (it is the actor being checked — "self + one subagent" is one independent opinion, not a majority), split votes need full reasoning surfaced (a bare tally hid the "adjacent entry ≠ corroboration" distinction that caught most bad promotions), and the gate is scoped to batches/weak evidence so it stays a followed rule rather than skipped ceremony. Not a `[contract-change]`: no knowledge-layer reference phrasing changed.

---

## 2026-07-11: sdlc-reflect prunes agent memories session-scoped

**Origin:** CD directives in a cc-sdlc source session: "sdlc-reflect should attempt to prune agent memories," followed by "part of the reflect process should be figuring out if those entries warrant being entered into the parking lots."

**What happened:** Agent memory hygiene existed only as sdlc-audit Dimension 8b — a project-wide sweep that runs at audit cadence. Between audits, memories invalidated by ongoing work (stale claims, drifted duplicate values, MEMORY.md files creeping toward the 200-line/25KB load cap) accumulated with no lighter-weight cleanup point. sdlc-reflect already closes out ad-hoc sessions and surveys the session's diff, making it the natural place for a session-scoped prune.

**Changes made:**

1. **`skills/sdlc-reflect/SKILL.md`** — Added Step 5 "Prune Agent Memories" (Report renumbered to Step 6): session-scoped prune covering agents dispatched this session and memories whose claims the session's diff invalidated. Reuses the Dimension 8b check definitions (contradicts-code, duplicate/drifted values, size-cap split, orphaned directory), gates prunes behind a confirmation prompt, requires source verification before deleting, and treats pruning as best-effort — parking lot capture remains the primary deliverable. Step 5 also runs a promotion check before any deletion: memory entries passing the Step 2 filters (reusable, non-obvious, actionable) — whether pruned or kept — are routed to discipline parking lots with context `[memory: {agent-name}]`, marked `[NEEDS VALIDATION]`. Frontmatter description, preconditions, report template, Red Flags, and Integration/DRY notes updated; added anti-trigger routing project-wide sweeps to sdlc-audit.
2. **`skills/sdlc-audit/references/compliance-methodology.md`** — Dimension 8b note: sdlc-reflect applies the same checks session-scoped between audits and opportunistically routes generalizable memory entries to parking lots (lower bar than 8a's 2+-agent recurrence, same triage cycle); the audit remains the project-wide sweep and shouldn't be skipped on the assumption that reflect kept things clean.
3. **`CLAUDE-SDLC.md`** — Extended the post-session sdlc-reflect suggestion to mention the memory prune.

**Rationale:** Stale agent memories are a correctness risk (an agent trusting an invalidated claim is worse than one with no memory), and the session that invalidated a memory is the cheapest moment to catch it — the diff is already in hand. Pruning without a promotion check would silently discard insight: a memory invalidated by a change often documents why the old approach failed, which is exactly the kind of gotcha/anti-pattern signal the parking lots exist to catch. Scoping reflect's prune to the session keeps it fast and keeps the division of labor clean: reflect handles incremental hygiene and opportunistic capture, audit handles the exhaustive sweep and recurrence-based mining.

---

## 2026-07-09: Render precedes approval — never in sequence with the approval gate

**Origin:** CD directive in a cc-sdlc source session: "render should never happen in sequence with approval — it should precursor approval if the user chooses."

**What happened:** The post-skill render offer existed as a post-write step, but nothing constrained its position relative to approval gates. In practice this allowed the render offer to be bundled into the approval question, or the render to happen after approval as a follow-up — defeating the render's purpose as a review aid for the approval read. Worse, `html-rendering.md`'s re-render-on-plan-revision rule said "the HTML should reflect the approved plan," which reads as an instruction to render *after* approval.

**Changes made:**

1. **`process/html-rendering.md`** — Added "Render precedes approval — never in sequence with it" rule to the post-skill render offer section: the render offer is its own interaction, fully resolved (declined, or accepted with HTML delivered) before approval is requested; never bundled into the approval question, never rendered post-approval. Reworded the re-render-on-plan-revision rule: re-render after the final revision and *before* presenting for approval — CD approves what they see rendered.
2. **`CLAUDE-SDLC.md`** — Appended the sequencing rule to the post-deliverable render-offer paragraph.
3. **`skills/sdlc-plan/SKILL.md`** — Spec render offer (step 2) now states it must resolve before the step-3 approval gate. Step 6 (Prompt for Execution) gained a "Render precedes approval" pre-step: re-render the final revised plan before entering plan mode. Added two Red Flags rows (post-approval render offer; bundling render offer with approval question).
4. **`skills/sdlc-lite-plan/SKILL.md`** — Step 5 (Enter Plan Mode) gained the same "Render precedes approval" pre-step. Added a Red Flags row.

**Rationale:** The HTML render exists to give CD a better reading surface for the decision they're about to make. Sequencing it with or after the approval gate makes it decorative — the decision is already made by the time the render arrives. Fixing the sequencing at the process-doc level and at each approval gate ensures CD reviews the rendered artifact (if they opt in) before being asked to approve.

---

## 2026-07-09: Agent-memory hygiene — MEMORY.md cap enforcement, topic-file protocol, archive path fixups

**Origin:** Upstream handoff from a ChronoCore session that manually pruned `.claude/agent-memory/` (16 dirs, ~50 files) after severe drift — one `MEMORY.md` had reached 2628 lines, others contained content actively contradicting current code, duplicated tuned values with drifted numbers, and an orphaned predecessor-role directory. Web research confirmed Claude Code loads only the first **200 lines / 25KB** of `MEMORY.md` into the agent's system prompt (`MAX_ENTRYPOINT_LINES`), silently truncating the rest — and since entries append at the bottom, the *newest* notes are the ones dropped. The framework already named topic files as the remedy but only as a bare one-line suggestion with no size trigger, naming convention, or index framing, and nothing enforced the cap.

**Changes made:**

1. **`templates/agent-template.md`** — rewrote the Persistent Agent Memory guidelines into a real protocol: MEMORY.md-as-index framing, the 200-line/25KB cap with the "newest entries truncated" explanation, a split trigger (~180 lines), a topic-file naming/location convention (`.claude/agent-memory/{agent-name}/{topic}.md`, kebab-case, linked with one-line pointers), and explicit "replace drifted values, don't duplicate" guidance. Removed the redundant trailing `## MEMORY.md` section (its content is now covered above).
2. **`skills/sdlc-audit/references/compliance-methodology.md`** — split Dimension 8 into **8a Pattern mining** (promotion signal, unchanged) and **8b Hygiene** (new fix signal): size-cap violation (Major, MEMORY.md only — topic files uncapped), contradicts-current-code, internal duplication, orphaned directory. States the read-only auditor reports with file+line and the orchestrator applies fixes.
3. **`skills/sdlc-audit/SKILL.md`** — added a **Memory hygiene triage** to Step 3 folded into the existing prune `AskUserQuestion` batch (no second gate); routed fixes to Step 4's orchestrator (has Write), resolving the read-only-domain-agent limitation without needing write-capable domain agents. Updated the Dimension 8 summary line.
4. **`agents/sdlc-compliance-auditor.md`** — updated Dimension 8 summary to name 8a/8b; extended the Major severity class to include over-cap and code-contradicting `MEMORY.md`.
5. **`skills/sdlc-archive/SKILL.md`** — added **Step 9d Agent Memory Path Fixups (mechanical only)**: scoped strictly to the archived deliverable(s) and to rewriting `docs/current_work/...` → `docs/chronicle/...` paths this operation just broke. Explicitly defers all judgment-based pruning to audit Dimension 8b; folds any task-log deletions into the Step 9c triage table (with a defined fallback when 9c is skipped).
6. **`CLAUDE-SDLC.md`** — added the MEMORY.md cap + topic-file index pattern to the agent-memory bullet so target projects see the rule in their merged CLAUDE.md.

**Rationale:** Detection of agent-memory drift already existed (Dimension 8 flagged stale/contradicting memories) but there was no *fix loop* and no *prevention* — findings were flagged and nothing acted. The split here is deliberate: the template is the prevention layer (agents split before they hit the cap), archive Step 9d is the incremental mechanical cleanup (fix only what an archive itself breaks), and audit Dimension 8b is the periodic judgment-based sweep. The over-cap flag is a correctness issue, not cosmetic — an agent over 200 lines is silently running on a memory it can't fully see. Adapter phrasing contract checked: `.claude/agent-memory/` is the private scratchpad, distinct from the knowledge layer the neuroloom adapter transforms, so no `[contract-change]` and no paired plugin edit.

---

## 2026-07-09: sdlc-execute — plan size is not a confirmation trigger

**Origin:** Observed in a target-project execution session (D105, 7-phase plan). After emitting the Phase plan table, the executor paused and asked an `AskUserQuestion` about "execution scope" (full run vs. backend-only vs. Phase 1 only) — a checkpoint the skill never sanctions. The question's "Full sequential execution" wording also contradicted the parallelism the Phase plan itself declared.

**What happened:** The skill already forbids pausing for confirmation at dispatch time ("the plan is already approved") and treats post-summary stopping as a red flag, but nothing addressed the specific failure shape: plan *size* triggering an invented pre-execution scope checkpoint right after the Phase plan emission.

**Changes made:**

1. **`skills/sdlc-execute/SKILL.md`** — added an explicit rule after the Phase plan emission instructions: proceed directly to the first wave's PRE-GATE in the same response; plan size is not a confirmation trigger; a scope question re-litigates the `sdlc-plan` approval. Added a matching Red Flags row ("This plan is very large — I should confirm scope before starting").

**Rationale:** Approved plans are executed, not re-negotiated. Large plans pattern-match to a generic "confirm before a long autonomous run" instinct; the skill now names and blocks that instinct at the exact point it fired.

## 2026-07-08: Planning orchestrator is Fable OR Opus (CD's choice, not prescribed)

**Origin:** CD directive — "fable or opus should be the planning agent depending on what the user wants." The just-added cheat-sheet leaned toward Fable as the planning default; CD clarified it is a choice between the two top-tier models.

**Changes made:**

1. **`knowledge/architecture/model-tier-strategy.yaml`** — MTS6 reworded: run planning on a top-tier model, Fable OR Opus at CD's discretion (choose by task, quota, preference; e.g. Fable flagship vs Opus 4.8 1M-context), explicitly "the framework does not prescribe one; the load-bearing split is planning-premium vs execution-Sonnet." Checklist item updated to match.
2. **`CLAUDE-SDLC.md`** — session cheat-sheet: planning Model cell now "Fable **or** Opus (CD's choice)"; added a "Planning model is your call" note; alias block now offers both `ccplan` (Fable) and `ccplan-opus` (Opus).

**Downstream:** Documentation — propagates on next migration.

**Rationale:** Both models are premium and interchangeable for the planning seat; prescribing Fable would over-constrain a preference/quota decision. What actually matters is that planning runs premium and execution runs Sonnet — not which premium.

## 2026-07-08: Session model/effort cheat-sheet + launch-alias recipe in CLAUDE-SDLC

**Origin:** CD found switching the session model and effort by hand every time they change between planning and execution painful, and asked for an easier way. Claude Code session-config mechanics were verified against current docs via a claude-code-guide subagent.

**What happened:** MTS6 said "plan on Fable/high, execute on Sonnet/medium" but nothing told CD *how* to apply that without friction. Added a CD-facing session cheat-sheet with the lowest-friction mechanism (launch aliases that set both dials at once).

**Changes made:**

1. **`CLAUDE-SDLC.md`** — new "Session Model & Effort (your orchestrator seat)" subsection: a plan-vs-execution model/effort table, the `ccplan`/`ccexec` launch-alias recipe (`claude --model fable --effort high` / `--model sonnet --effort medium`), and the verified mechanics — both are launch flags; switching model mid-session can reset effort (re-check `/effort` after `/model`); `settings.json` persists `effortLevel` but not `model`; no named profiles; SessionStart hooks can't drive `/model`. Distinguished the session dial from the per-agent frontmatter tiers.

**Verified mechanics (Claude Code docs):** `--model` and `--effort` are launch flags (effort values low/medium/high/xhigh/max); `settings.json` supports `model` and a persisting `effortLevel` field, but `model` does not hot-reload; `/model` and `/effort` switch mid-session; no named-profile mechanism exists.

**Downstream:** Documentation — propagates on next migration. Closes the loop between the MTS6 rule and its day-to-day application.

**Rationale:** A tier rule nobody can apply frictionlessly gets ignored. The alias recipe makes the plan-wide/execute-narrow split a one-word launch choice, so the guidance actually gets followed.

## 2026-07-08: AI/ML domain provisioning rule (function coverage, not agent count)

**Origin:** CD asked whether an AI-adjacent domain always warrants a dedicated ai-architect + ai-engineer duo.

**What happened:** Refined G5. The precise requirement is that two opus-tier FUNCTIONS are covered — AI system design/judgment, and AI-aware correctness review — not that two named agents always exist. Whether to dedicate a pair depends on how central AI is to the product.

**Changes made:**

1. **`knowledge/architecture/model-tier-strategy.yaml`** — added an `ai_ml_provisioning` block under `assignment_rules`: principle (two functions, not two agents; a single opus ai-architect can fill both design + escalated review); a core/feature/incidental decision (dedicate the duo only when AI is the core value prop; for a feature, inject the AI review lenses into the existing opus software-architect + code-reviewer; incidental gets generic agents + a security reviewer); and a "provision by function coverage, not agent count; right-size per AOP5" rule. Added an "AI/ML architect + reviewer" row (opus/high) to `archetype_table` and cross-linked it from G5.

**Downstream:** Documentation/rule change — propagates on next migration.

**Rationale:** "Always a duo" would over-provision feature-level and incidental AI usage (roster bloat, violates AOP5/M4) while under-specifying what actually matters — the two opus functions. Framing it as function coverage lets a project satisfy G5 with existing opus reviewers when AI is peripheral, and dedicate specialists only when AI is central (avoiding generalist-masking). paire-appetit's organic llm-engineer + taste-intelligence-engineer split is the reference for the core case.

## 2026-07-08: Consolidated model/effort assignment rules + field survey of 5 installs

**Origin:** CD asked (1) what rules govern setting `model` and `effort` on agents, including AI/ML agents, and (2) to evaluate the sub-agents actually installed across sleeved, ChronoCore, paire-appetit, endlessgalaxystudios, and neuroloom to see whether real usage warrants additional rules.

**What happened:** The tier rules existed but were scattered across MTS1–MTS7 and the AGENT_SUGGESTIONS note — not a followable procedure. A survey of 113 installed agents validated the ladder and surfaced three additions: a both-axes reviewer invariant, a project-level baseline pattern, and the finding that `effort` is unset on 113/113 agents (a migration backfill, not just a go-forward default).

**Changes made:**

1. **`knowledge/architecture/model-tier-strategy.yaml`** — added an `assignment_rules` block: axes definition; model rules M1–M4; effort rules E1–E4; guardrails G1–G5 (G5 = AI/ML correctness is not evidence-checkable, so the correctness review escalates to opus/high regardless of implementation tier, and a passing run is never verification); `reviewer_invariant` (reviewer ≥ implementer on the model-OR-effort axis); `project_baseline` (raise the whole project's implementer model for systematically-hard domains, then differentiate reviewers by effort); `archetype_table` (keyed by role archetype, not agent name); and `survey_2026_07` recording the field evaluation and its consequences.
2. **`skills/sdlc-develop-agent/SKILL.md`** — pointed the frontmatter step at `assignment_rules` as the authoritative procedure for both `model` and `effort`, emphasizing archetype-keying.

**Survey findings (recorded in the YAML):** effort unset on all 113 agents; `code-reviewer` sonnet in 3/5 (violates the opus-reviewer default); security-review agents inconsistent (opus vs sonnet); deep-debugging split opus/sonnet; AI/ML implementers sonnet with non-escalated reviewers (confirms the G5 gap); ChronoCore runs implementers at opus wholesale (the project_baseline pattern); role names drift across projects (rules must key on archetype).

**Downstream:** Documentation/rule change — propagates to child projects on next migration. The installed agents in the five surveyed projects were NOT edited (out of scope — the ask was rules, not fixes); backfilling their model/effort per these rules is a separate migration/audit action a future session can trigger. A future sdlc-audit dimension could flag violations automatically.

**Rationale:** Real-world installs showed the rules were needed (broad inconsistency) and surfaced patterns pure theory missed — especially that when a hard-domain project runs everything at opus, effort becomes the ONLY remaining reviewer-differentiation lever, which is the strongest argument for treating effort as first-class rather than optional.

## 2026-07-08: Record tier-override decision (structural over per-call/Workflow)

**Origin:** CD follow-up in the same session — after verifying that per-dispatch model/effort override is reliable only in Workflow scripts (not interactive Task dispatch), CD asked whether the manual override was worth the effort or whether designating general-tier reviewer agents suffices, and whether Workflows could cover spec/plan reviews as well as implementation review loops.

**What happened:** Decided to keep the structural approach (MTS7 — dedicated opus review-only agents) and NOT adopt per-call override or a Workflow orchestration rewrite. Reasoning: the opus cross-cutting reviewers already carry the highest-value lenses; escalating each domain agent's own review adds only modest depth at large architectural cost; Workflows fit only the mechanical implementation review loop (spec/plan review are human-gated and cannot run headless); and interactive per-dispatch override is a tracked Claude Code feature (GitHub #62211/#64033) that could make a Workflow rewrite obsolete if it ships.

**Changes made:**

1. **`knowledge/architecture/model-tier-strategy.yaml`** — added a `tier_override_decision` record after MTS7 capturing the question, decision, rationale, and explicit `revisit_if` triggers (per-dispatch override becoming documented; evidence that sonnet domain review misses defects the opus reviewers don't catch).

**Downstream:** Documentation-only; propagates on next migration. No behavior change — records why the current structure was chosen so a future migration does not re-litigate it.

**Rationale:** The decision hinges on facts that will age (Claude Code's dispatch capabilities, the #62211/#64033 roadmap). Recording the triggers that would flip the decision keeps the choice auditable and cheap to revisit rather than re-deriving it from scratch later.

## 2026-07-08: Agent-tier structure decisions + External Review Gate

**Origin:** CD design session following the model-tier-strategy ingestion (below). CD asked three questions: (1A) split subagents into reviewer/implementer roles or genericize into stage-based roles (spec/plan/code reviewer)? (1B) how does a dispatching agent override a subagent's hardcoded model — is it even possible? (2) how can cc-sdlc use one LLM as planner/orchestrator and another (Codex or a local LLM) as implementer/reviewer, at minimum for an extra external review phase? Claude Code mechanics were verified via a claude-code-guide subagent against current docs before answering.

**What happened:** CD decided: (1) keep domain + reviewer hybrid — no stage-generic roles; (2) wire tiers explicitly (domain writers=sonnet, review-only agents=opus, recon=effort:low); (3) build an External Review Gate via Bash CLI. Verified mechanics that shaped the design: subagent model resolves in order `CLAUDE_CODE_SUBAGENT_MODEL` env → per-invocation param → frontmatter → inherit, but per-invocation model/effort override is only reliable in Workflow scripts, not interactive Task dispatch; `effort:` frontmatter (low|medium|high|xhigh|max) is stable and overrides session effort; external models integrate via MCP-wrapped tool, Bash CLI, or the existing OpenCode local-serving path.

**Changes made:**

1. **`knowledge/architecture/model-tier-strategy.yaml`** — added MTS7: realize the reviewer/implementer tier gap through the write/review agent split (reviewer-only agents at opus), NOT through stage-generic roles or unreliable interactive dispatch override. Unifies decisions 1A and 1B — the tier gap is achieved structurally because cc-sdlc already separates reviewer agents from writer agents.
2. **`agents/AGENT_SUGGESTIONS.md`** — added a "Model & effort defaults" note to the intro; added `Suggested model: opus` to code-reviewer, security-auditor, and software-architect (the cross-cutting review-only layer).
3. **`process/agent-selection.yaml`** — tier1 header comment codifying: review is a mode not a role; review-only agents carry the escalated (opus) tier; recon agents effort:low; do not add stage-generic reviewer roles.
4. **`process/external-review-gate.md`** (new) — canonical spec for the opt-in cross-vendor review gate: runs after the internal loop converges, activated by an executable `[sdlc-root]/external-review.sh` wrapper (stdin=rubric+context+diff, stdout=`SEVERITY | file:line | finding`), findings re-enter triage, external model never fixes, hard data-egress rules (never send secrets; prefer local models; state egress to CD; confirm before first hosted run), 2-round cap, anti-conformity handling. Includes local (Ollama) and hosted (Codex) example wrappers.
5. **`process/review-fix-loop.md`** — added Step E (External Review Gate) between the clean internal loop and commit.
6. **`process/debate-protocol.md`** — added "Cross-Vendor External Reviewer" section framing the external model as the most-independent ensemble member (Design Principle 1), subordinate to internal review, weighted for higher false positives.
7. **`skills/sdlc-review-code/SKILL.md`, `skills/sdlc-execute/SKILL.md`, `skills/sdlc-lite-execute/SKILL.md`** — added the optional External Review Gate step after each internal review loop.
8. **`CLAUDE-SDLC.md`** — Direct Dispatch Rules: added the optional external review gate with the egress caveat.
9. **`skeleton/manifest.json`** — registered `process/external-review-gate.md`.

**Downstream:** Child projects receive MTS7, the new process doc, and the skill/doc wiring on next migration (`process/*.md` glob already covers the new doc in sdlc-migrate §2.1). The gate ships disabled — projects opt in by adding an executable `external-review.sh`; cc-sdlc ships no default wrapper because model choice and egress policy are project decisions. No contract-phrase changes.

**Rationale:** CD's planner/implementer-split goal is served two ways. Within Claude Code: keep domain agents, make the existing reviewer layer the higher tier (MTS7) so reviewer≥implementer holds without depending on dispatch-override that only workflows support. Across vendors: the External Review Gate adds a genuinely independent reviewer (different vendor/architecture = different blind spots), which debate-protocol identifies as the highest-value ensemble addition — while keeping it subordinate to cc-sdlc's own review loop and the Manager Rule (external model reviews; domain agents fix). Stage-generic roles were rejected because they strip knowledge routing, duplicate the skill's own stage orchestration, and shrink ensemble diversity.

## 2026-07-08: Manager Rule — replace trivial-fix exception with Delegation Economics Exception

**Origin:** CD directive, same session as the model-tier-strategy ingestion below. The initial ingestion deliberately rejected the community "do the work directly when delegation would cost more" boundary; CD reviewed that call and reversed it: "I don't mind the manager doing changes if they're trivial or small or more cost efficient, but they should always be reviewed. The goal is to keep main context small."

**What happened:** The Manager Rule's trivial-fix exception (mechanical + single-site + self-evident) was the only permitted self-implementation. CD adopted a broader economic boundary: the manager may self-apply when delegation costs more than the change itself — monetarily (dispatch overhead re-loading context the manager already holds) or in main-context growth — with review as the non-negotiable backstop.

**Changes made:**

1. **`process/manager-rule.md`** — "The Rule" reframed from "never edits code files" to "dispatches by default; direct implementation only under the Delegation Economics Exception; never self-approves." Trivial Fix Exception replaced by the Delegation Economics Exception (4 conditions: small and bounded; no design judgment; context-neutral — no paging in code to decide HOW; reviewed). Trivial fixes always qualify. Hard boundaries kept regardless of economics: specs/plans stay agent-written (except WORDING), architectural/product decisions stay with agents/CD, high-risk domains allow only trivial-class fixes with MTS4 risk-escalated review. "No Size Exception" section removed (superseded); new "Mandatory Review of Manager-Applied Changes" section (self-applied ≠ self-approved; batch small changes into one review dispatch). "No Complexity Exception" retained. Failed-dispatch rule softened: re-dispatch with revised prompt first; a remaining gap that itself passes the economics test may be closed directly with review. Scope/completeness bullets updated to the same test (merge reconciliation still always dispatches — it's judgment). Session Scope single-file rule now applies the economics test.
2. **`skills/sdlc-plan/SKILL.md`, `skills/sdlc-lite-plan/SKILL.md`, `skills/sdlc-execute/SKILL.md`, `skills/sdlc-lite-execute/SKILL.md`** — inlined Manager Rule summaries updated to the economics exception + revised failed-dispatch rule; execute skills' review-loop fix triage now uses the economics test (self-applied fixes re-enter the next review round); lite-execute red flag updated.
3. **`skills/sdlc-review-code/SKILL.md`** — Step 5a fix triage rewritten around the economics test (trivial fixes always qualify); self-check wording updated; Step 5b review loop unchanged and remains mandatory for self-applied fixes.
4. **`skills/sdlc-create-reference-doc/SKILL.md`** — fix-loop triage aligned to the economics test.
4a. **`skills/sdlc-tests-run/SKILL.md`** — Manager Rule section updated: economics-qualifying fixes may be self-applied, verified by re-running tests, and reviewed; diagnosis-requiring fixes still dispatch.
5. **`CLAUDE-SDLC.md`** — Direct Dispatch Rules: "Never self-implement" → "Dispatch-first, with an economics exception" (review mandatory); "Iterate on CD feedback" allows economics-qualifying self-fixes with review.
6. **`process/overview.md`** — direct-dispatch description updated.
7. **`BOOTSTRAP-LITE.md`** — Manager Rule summary updated (complexity exception still absent; economics exception added with mandatory review).
8. **`knowledge/architecture/model-tier-strategy.yaml`** — "Relationship to the Manager Rule" preamble rewritten (exception adopted; economics never buys skipped review or absorbed design judgment); MTS1 anti-pattern retargeted at skipping review rather than at self-implementation per se.
9. **`knowledge/provenance_log.md`** — prov-2026-07-08-001 note amended to record the same-session adoption (branch not yet merged; note corrected rather than appended to avoid misleading future readers).

**Rationale:** The original rule optimized for role purity; CD optimizes for context economy. A dispatch that forces an agent to re-load context the manager already holds costs more tokens than the change, and reading the agent's handoff can grow main context more than typing the fix would. The redesigned exception keeps the two failure modes the old rule guarded against — scope creep via "small" changes and unreviewed manager output — behind explicit conditions: acquiring new context to self-implement disqualifies (that cost is the point of the rule), design judgment disqualifies, and review is unconditional. Self-applied is never self-approved.

## 2026-07-08: Framework Ingestion — Model & Effort Tier Strategy

**Origin:** Bulk ingestion via `ccsdlc-ingest` from community sources: three r/ClaudeAI thread screenshots (per-subagent `effort:` frontmatter; Fable-coordinates/Opus-verifies/Sonnet-executes/Haiku-scouts workflow splits; SDD with a top-tier coordinator), a community "fable-chief-agent" skill, and the DataCamp spec-driven development tutorial. CD specifically asked to explore Fable/Opus as the research/planning tier with Sonnet agents implementing.

**What happened:** The framework already assigned models per-agent (sonnet default, opus for design decisions, haiku for retrieval) and already enforced judgment/labor separation via the Manager Rule, but had no codified doctrine for WHY tiers map to work types, no effort-as-a-lever guidance, no risk-escalated-review rule, and no session-level guidance that planning should run on the top tier. The community sources supplied exactly that doctrine.

**Changes made:**

1. **`knowledge/architecture/model-tier-strategy.yaml`** — created with 6 rules (MTS1–MTS6): concentrate judgment at the top tier / delegate evidence-checkable work down; the tier ladder (top-tier orchestrator → opus hard delegated reasoning + high-risk review → sonnet default worker → haiku recon); effort as an independent per-role lever; reviewer tier ≥ implementer tier for high-risk domains; stack-difficulty tier adjustment; plan-wide-on-premium / execute-narrow-on-cheap session tiering. Includes an explicit "Relationship to the Manager Rule" preamble rejecting the community delegation-economics escape hatch.
2. **`templates/agent-template.md`** — frontmatter reference: added optional `effort:` field (low|medium|high|xhigh|max, with harness-version caveat); model guidance now covers the high-risk-review role for opus and points to the tier strategy file.
3. **`skills/sdlc-develop-agent/SKILL.md`** — frontmatter generation step: expanded `model:` guidance and added `effort:` field guidance with tier-strategy pointer.
4. **`agents/sdlc-reviewer.md`** — agent frontmatter checklist: validates optional `effort:` values.
5. **`skills/sdlc-plan/SKILL.md`** / **`skills/sdlc-lite-plan/SKILL.md`** — Agent Dispatch Protocol: read the tier strategy; planning sessions run on the highest-tier model available (MTS1/MTS6), recon goes cheap, high-risk phases get escalated reviewer tiers (MTS4).
6. **`skills/sdlc-execute/SKILL.md`** — EXECUTE dispatch protocol: MTS4 (reviewer ≥ implementer tier on high-risk) and MTS5 (escalate a thrashing worker instead of a third re-dispatch).
7. **`knowledge/agent-context-map.yaml`** — wired the new file to the architect role.
8. **`knowledge/architecture/README.md`** — structure listing updated.
9. **`CLAUDE-SDLC.md`** — Agent Conventions: new bullet on pre-assigned model/effort tiers and running planning sessions on the top tier.
10. **`disciplines/architecture.md`** — inventory table row + 3 `[NEEDS VALIDATION]` parking lot entries (effort-frontmatter support matrix, Sonnet-on-Rust thrash reports, per-phase Model/Effort column in the planning template).
11. **`knowledge/provenance_log.md`** — first provenance entry (prov-2026-07-08-001) recording sources and ingestion.
12. **`skeleton/manifest.json`** — added the new knowledge file.

**Skill candidates proposed:** none — the material is doctrine (knowledge + template/skill wiring), not a workflow warranting a new skill. The pasted fable-chief-agent skill was NOT adopted as a skill: its judgment/labor split is now knowledge, and its "do the work directly when delegation costs more" boundary conflicts with the Manager Rule, which stays authoritative.

**Downstream:** Child projects receive the new knowledge file, template fields, and skill guidance on next migration. No renames or contract-phrase changes — all new references use canonical phrasings, so no `[contract-change]` tag and no `skeleton/contract_changes.yaml` entry needed.

**Rationale:** CD's proposed split — Fable/Opus researching and planning, Sonnet implementing — is exactly the architecture the SDLC already enforces structurally (Manager Rule separates judgment from labor; agent frontmatter carries worker tiers). What was missing was the explicit doctrine making that split *deliberate*: run planning where judgment concentrates on the strongest model, keep workers cheap, and escalate only the review tier — not the implementation tier — when risk demands it. The DataCamp SDD material validated the existing spec → plan → execute gate structure without requiring changes.

## 2026-07-07: Agent-description example economy (drop `<commentary>`, tier example count, mandatory Do-NOT-use)

**Origin:** Upstream handoff from ChronoCore (`upstream-agent-description-economy_handoff.md`). ChronoCore measured that Claude Code injects every agent's full `description` frontmatter into every session's system prompt regardless of whether the agent is ever spawned — a permanent per-session tax, unlike the agent body (loaded only on spawn). ChronoCore's 16 agents, authored to the prior convention (4 `<example>` blocks each, every example with `<commentary>`), totaled ~44.5k characters (~11k tokens) of description payload per session. ChronoCore applied a local trim (~18-20k chars, ~5-6k tokens saved) and handed the convention change upstream since the framework's template/skill/reviewer — not the projects — was the driver.

**What happened:** The prior convention (agent-template.md, sdlc-develop-agent, sdlc-reviewer) mandated 2-4 `<example>` blocks per agent description, each with a `<commentary>` annotation restating why the routing is correct. Review of the trimmed ChronoCore agents found `<commentary>` blocks invariably restate the scope sentence or Do-NOT-use boundary already present in the same description (pure redundancy), and examples 3-4 invariably restate example 1's pattern with a different noun. The routing value concentrates in one typical-use example plus, for agents with a confusable sibling, one "seam" example distinguishing the two.

**Changes made:**

1. **`templates/agent-template.md`** — Description example rewritten to 1 `<example>` block (no `<commentary>`) plus a mandatory `Do NOT use for: X — use Y instead` boundary sentence. Comment-block frontmatter reference rewritten: explains the per-session token-tax mechanic, the confusability-tiering rule (1 example / 2 examples, never 3-4), the `<commentary>` drop, and the boundary sentence's promotion to mandatory.
2. **`skills/sdlc-develop-agent/SKILL.md`** — CREATE mode Step 2 (Frontmatter Generation) adds an explicit example-count-tiering procedure (detect confusable sibling via the Step 1 domain-overlap scan → 1 or 2 examples, never 3-4, no `<commentary>`, mandatory boundary sentence). Red Flags table entry on example blocks updated to the tiered rule. New Red Flags entry warns ENRICH mode against re-inflating a description's example count or reintroducing `<commentary>` when a source suggests a "great new scenario" — ENRICH enriches the body, not the description.
3. **`agents/sdlc-reviewer.md`** and **`process/skill-agent-review.md`** — Reviewer checklist updated in both: 1-2 examples tiered by confusability (3+ is Major), `<commentary>` blocks inside descriptions are Major, missing Do-NOT-use boundary sentence is Major (graduated from recommended to required — it's now the primary overlap-resolution mechanism once examples are capped at 2). "Do NOT use" section discipline broadened to cover both the body scope statement AND the description boundary sentence. Example-quality check extended: a 2nd example that isn't a genuine seam (just another typical-use case) is also Major.
4. **`agents/sdlc-reviewer.md`** and **`agents/sdlc-compliance-auditor.md`** — Dogfooded the new convention on the two framework agents installed into every target project. Both had 3 examples with `<commentary>` (pre-trim). Trimmed to 2 examples each (typical-use + a reciprocal seam example distinguishing single-file convention review from project-wide compliance auditing) with `<commentary>` dropped and a Do-NOT-use sentence naming the other agent.
5. **`skills/sdlc-migrate/SKILL.md`** — §3.1 (Identify Template-Derived Sections): added a clarifying note that the frontmatter `description` field is project/author-owned and is NEVER auto-updated by template changes — settles the handoff's open question explicitly rather than leaving it implicit. §3.4 (Downstream Impact Analysis): added an "Agent descriptions" scan row, a scan-step bullet, a findings-block example, and a gate-rule line so migration offers (but never auto-applies) a description trim to existing downstream agents that violate the new convention.

**Rationale:** The convention was the cost driver, not the individual projects — every agent scaffolded via `sdlc-develop-agent` inherited the 4-example-plus-commentary shape by default. Fixing it at the template/skill/reviewer level means future generated and migrated agents are born lean, and `sdlc-migrate` won't regress a project's already-trimmed descriptions back to the fat framework default (the field was never template-derived to begin with — §3.1 now says so explicitly instead of leaving it to be discovered by re-reading the migration code). Dogfooding the trim on `sdlc-reviewer`/`sdlc-compliance-auditor` themselves avoids the framework shipping two examples of the exact violation its own reviewer now flags in downstream agents.

---

## 2026-07-04: Route sdlc-handoff deferred work on effort, not artifact size

**Origin:** Downstream-project feedback. A session filed mechanical metadata backfill (a known, repeatable transform over ~76 production records) as "Deferred work — non-trivial" and got routed to `sdlc-lite-plan` when direct dispatch was correct. Root cause: the word "non-trivial" in the Step 3 routing table invited a *size/volume* reading, while the rest of that table keys on *approach*.

**Changes made:**

1. **`skills/sdlc-handoff/SKILL.md`** (Step 3 table) — Re-keyed the two "Deferred work" rows and the isolated-Issue row on **effort** (coordination cycles) instead of size. Added a criterion sentence above the table pointing at `collaboration_model.md` § Estimation Model: a known repeatable transform over N items is Light effort regardless of item count or production-write surface → direct dispatch. Preserved blast-radius/reversibility as an explicit plan trigger ("costly or hard to reverse") so high-volume irreversible writes still route to a plan. Encoded the escalation default in the Light-effort deferred row (default to direct dispatch; receiver escalates only if a real unknown surfaces).
2. **`skills/sdlc-handoff/SKILL.md`** (Red Flags) — Added an entry capturing the exact miscalibration: "It touches many records / writes to production, so it's non-trivial → plan it" → volume and write-surface aren't effort.

**Rationale:** Aligns the skill with the framework's existing Estimation Model, which already defines Effort as coordination cycles ("not wall-clock time") and explicitly lists cross-domain handoffs and verification depth — exactly the levers that make high-blast-radius work plan-worthy. Reusing the Effort vocabulary fixes the size-proxy miscalibration without minting a competing "approach clarity" axis, and keeps the fix from over-rotating into "scale never warrants a plan."
