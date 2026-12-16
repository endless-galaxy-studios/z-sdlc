"""wait_notice.py and the waits it says (CD, 2026-12-15: "Nothing waits in silence"): a stage run waiting its turn in its
concurrency group, said by what dispatched it or by the hourly sweep; a stage's agent waiting for its runner, said by
the sweep; the reply handler's acknowledgement, linked; each once, as the App, never moving a reply into history. Also
the dispatchers that say it (factory-start, factory-release, factory-resume, factory-revise-trigger through
factory-waiting.yml), and the words that say what ends a wait CD has to end (an escalated stop, factory:wait)."""

import datetime as dt
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml

FACTORY = pathlib.Path(__file__).resolve().parents[1]
WORKFLOWS = FACTORY.parent / "workflows"
sys.path.insert(0, str(FACTORY))
sys.path.insert(0, str(FACTORY / "tests"))

import markers  # noqa: E402
import reply_state  # noqa: E402
import wait_notice as wn  # noqa: E402
from test_starts import GH, Steps, step  # noqa: E402

APP_ID = int(json.loads((FACTORY / "factory.json").read_text())["app"]["user_id"])
NOW = dt.datetime(2026, 12, 15, 12, 0, tzinfo=dt.timezone.utc)
URL = "https://github.com/o/r/actions/runs/"


def ago(minutes):
    return (NOW - dt.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(rid, workflow, title, status, minutes):
    return {"id": rid, "display_title": title, "path": f".github/workflows/{workflow}", "status": status,
            "created_at": ago(minutes)}


RESOLVE = run(100, "factory-revise.yml", "factory-revise: PR #40 claim-resolve", "in_progress", 20)
REVISION = run(101, "factory-revise.yml", "factory-revise: PR #40 claim-none", "pending", 3)
TRIAGE = run(200, "factory-triage.yml", "factory-triage #7", "in_progress", 30)
PLAN = run(201, "factory-plan.yml", "factory-plan #7", "pending", 20)


def app(cid, at, body):
    return {"id": cid, "created_at": at, "body": body, "user": {"id": APP_ID, "type": "Bot", "login": "the-factory"}}


class Fake:
    """wait_notice.GitHub's calls, from lists: runs, jobs by run (a Failed for one that can't be read) and the App's
    comments by number. Posts and edits are recorded."""

    def __init__(self, runs=(), jobs=None, comments=None):
        self.repo, self.app_id = "o/r", APP_ID
        self._runs, self._jobs = list(runs), jobs or {}
        self.comments = comments or {}
        self.posted, self.edited, self.reads = [], [], 0

    def runs(self):
        self.reads += 1
        return self._runs

    def jobs(self, rid):
        got = self._jobs.get(rid, [])
        if isinstance(got, Exception):
            raise got
        return got

    def app_comments(self, number):
        return [c for c in self.comments.get(number, []) if reply_state.is_app(c["user"], APP_ID)]

    def comment(self, number, body):
        cid = 9000 + len(self.posted)
        self.posted.append((number, body))
        # Posted comments are the App's: a second pass reads them.
        self.comments.setdefault(number, []).append(app(cid, NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), body))
        return cid

    def edit(self, cid, body):
        self.edited.append((cid, body))
        for comments in self.comments.values():
            for c in comments:
                if c["id"] == cid:
                    c["body"] = body
        return cid


class Turns(unittest.TestCase):
    """A run that hasn't started waits behind the run of its concurrency group, for the same item, that holds it."""

    def test_a_revision_waits_behind_the_resolve(self):
        (wait,) = wn.turns([RESOLVE, REVISION], wn.stages.load(), NOW)
        self.assertEqual((wait["run"]["id"], wait["behind"]["id"]), (101, 100))
        text = wn.turn_text("o/r", wait)
        self.assertIn(f"**Waiting:** this PR's [revision]({URL}101) starts once the [resolve]({URL}100) already "
                      f"running on it ends: the factory changes a PR in one run at a time.", text)

    def test_one_stage_of_an_issue_at_a_time(self):
        (wait,) = wn.turns([TRIAGE, PLAN], wn.stages.load(), NOW)
        self.assertEqual((wait["run"]["id"], wait["behind"]["id"]), (201, 200))
        self.assertIn(f"this issue's [planning run]({URL}201) starts once the [triage run]({URL}200)",
                      wn.turn_text("o/r", wait))
        self.assertIn("the factory runs one stage of an issue at a time", wn.turn_text("o/r", wait))

    def test_no_turn_without_a_run_ahead(self):
        registry = wn.stages.load()
        # Alone; another item's; a later run; a pending one ahead (it holds nothing).
        self.assertEqual(wn.turns([REVISION], registry, NOW), [])
        other = {**RESOLVE, "display_title": "factory-revise: PR #41 claim-resolve"}
        self.assertEqual(wn.turns([other, REVISION], registry, NOW), [])
        # One running holds the group whenever it was created (a re-run keeps its first created_at).
        later = {**RESOLVE, "created_at": ago(1)}
        self.assertEqual(len(wn.turns([later, REVISION], registry, NOW)), 1)
        self.assertEqual(wn.turns([{**RESOLVE, "status": "pending"}, REVISION], registry, NOW), [],
                         "the older pending one waits behind nothing; the newer, behind nothing that holds it")
        # A gate run isn't in a turn's group, nor is a run of another workflow family.
        gate = run(300, "factory-gate.yml", "factory-gate #40", "waiting", 30)
        self.assertEqual(wn.turns([gate, REVISION], registry, NOW), [])

    def test_a_re_run_waits_behind_the_run_that_holds_the_group(self):
        # A lift re-runs a held run: its ID and created_at are the first attempt's, older than today's holder. The
        # holder is the one running, whatever its age, and the wait's age is the attempt's.
        rerun = {**PLAN, "created_at": ago(26 * 60), "run_started_at": ago(2)}
        (wait,) = wn.turns([TRIAGE, rerun], wn.stages.load(), NOW)
        self.assertEqual(wait["behind"]["id"], 200)
        self.assertEqual(wn.turns([TRIAGE, rerun], wn.stages.load(), NOW, wn.SWEEP_MINUTES), [], "2 minutes old")

    def test_a_pending_run_waits_behind_one_queued_for_its_runner(self):
        holder = {**RESOLVE, "status": "queued"}
        (wait,) = wn.turns([holder, REVISION], wn.stages.load(), NOW)
        self.assertEqual(wait["behind"]["id"], 100)
        self.assertIn("already queued on it", wn.turn_text("o/r", wait))
        # A queued run with no run running ahead is only waiting for a runner: no turn.
        self.assertEqual(wn.turns([holder, {**REVISION, "status": "queued"}], wn.stages.load(), NOW), [])

    def test_the_sweep_waits_for_a_turn_to_last(self):
        registry = wn.stages.load()
        self.assertEqual(wn.turns([RESOLVE, REVISION], registry, NOW, wn.SWEEP_MINUTES), [], "3 minutes is a moment")
        self.assertEqual(len(wn.turns([TRIAGE, PLAN], registry, NOW, wn.SWEEP_MINUTES)), 1)

    def test_turns_are_the_templates_concurrency_groups(self):
        # Every stage whose workflow-level group is keyed by its item's number, and only those, takes turns.
        found = {}
        for workflow in wn.stages.load()["workflows"]:
            group = (yaml.safe_load((WORKFLOWS / workflow).read_text()).get("concurrency") or {}).get("group", "")
            m = re.fullmatch(r"(factory-[a-z]+)-\$\{\{ inputs\.(issue_number|pr) \}\}", str(group))
            if m:
                found[workflow] = m.group(1)
        self.assertEqual(found, wn.TURNS)


class Runners(unittest.TestCase):
    def jobs(self, minutes, name="implement", status="queued"):
        return {500: [{"name": "start", "status": "completed", "created_at": ago(minutes + 1), "labels": ["ubuntu"]},
                      {"name": name, "status": status, "created_at": ago(minutes), "labels": ["self-hosted", "factory"]}]}

    IMPLEMENT = run(500, "factory-implement.yml", "factory-implement #7", "in_progress", 40)

    def test_an_agent_job_queued_past_the_limit(self):
        (wait,) = wn.runner_waits([self.IMPLEMENT], self.jobs(20).get, wn.stages.load(), NOW)
        self.assertEqual(wait["job"]["name"], "implement")
        self.assertEqual(wn.runner_text("o/r", wait, NOW),
                         f"**Waiting for a runner:** this issue's [implementation run]({URL}500) has waited 20 minutes "
                         f"for a `factory` runner to take it. One may be busy with other work or offline, or its "
                         f"runner group may not allow this workflow. It starts as soon as one takes it; GitHub cancels "
                         f"a job that waits a day.")

    def test_a_rerun_job_that_waits_again_is_a_new_wait(self):
        # A lift's re-run keeps the run's ID and its job's name: the job's ID tells the new wait from the old one.
        first = {"name": "implement", "id": 1, "status": "queued", "created_at": ago(20), "labels": ["self-hosted", "x"]}
        gh = Fake([self.IMPLEMENT], jobs={500: [first]}, comments={7: []})
        self.assertEqual([e.get("kind") for e in wn.sweep(gh, NOW)], ["runner"])
        self.assertEqual(wn.sweep(gh, NOW), [{"run": 500, "kind": "runner", "notice": None}], "once")
        gh._jobs = {500: [{**first, "id": 2}]}
        self.assertEqual(len(gh.posted), 1)
        wn.sweep(gh, NOW)
        self.assertEqual(len(gh.posted), 2)

    def test_an_approved_gate_waiting_for_the_production_runner(self):
        # Approved, its execute job waits for the production runner: the PR says the runner, not another approval, is
        # what it needs. Waiting for the approval itself is the request's to say.
        gate = run(700, "factory-gate.yml", "factory-gate #40", "in_progress", 60)
        queued = {"name": "execute", "id": 7, "status": "queued", "created_at": ago(20),
                  "labels": ["self-hosted", "factory-prod"]}
        (wait,) = wn.runner_waits([gate], {700: [queued]}.get, wn.stages.load(), NOW)
        self.assertIn(f"this PR's [gate run]({URL}700) has waited 20 minutes for a `factory-prod` runner",
                      wn.runner_text("o/r", wait, NOW))
        self.assertEqual(wn.runner_waits([gate], {700: [{**queued, "status": "waiting"}]}.get, wn.stages.load(), NOW),
                         [])

    def test_not_yet_not_an_agent_not_queued(self):
        registry = wn.stages.load()
        self.assertEqual(wn.runner_waits([self.IMPLEMENT], self.jobs(5).get, registry, NOW), [])
        self.assertEqual(wn.runner_waits([self.IMPLEMENT], self.jobs(20, name="fixtures").get, registry, NOW), [])
        self.assertEqual(wn.runner_waits([self.IMPLEMENT], self.jobs(20, status="in_progress").get, registry, NOW), [])
        # The reply handler's classifier has its own notice (reply_sweep.py).
        reply = run(600, "factory-reply.yml", "factory-reply: 7", "in_progress", 40)
        self.assertEqual(wn.runner_waits([reply], {600: self.jobs(20, name="classify")[500]}.get, registry, NOW), [])


class RunnerReads(unittest.TestCase):
    def test_a_run_whose_jobs_cant_be_read_silences_no_other(self):
        one = run(500, "factory-implement.yml", "factory-implement #7", "in_progress", 40)
        two = run(501, "factory-implement.yml", "factory-implement #8", "in_progress", 40)
        jobs = {500: wn.Failed("HTTP 502"),
                501: [{"name": "implement", "status": "queued", "created_at": ago(30), "labels": ["self-hosted", "x"]}]}
        gh = Fake([one, two, TRIAGE, PLAN], jobs=jobs, comments={7: [], 8: []})
        log = wn.sweep(gh, NOW)
        self.assertIn({"run": 500, "skipped": "HTTP 502"}, log)
        self.assertEqual(sorted((e["run"], e.get("kind")) for e in log if "notice" in e), [(201, "turn"), (501, "runner")])


class Posting(unittest.TestCase):
    def test_said_once_with_its_marker_and_a_link(self):
        gh = Fake([RESOLVE, REVISION], comments={40: []})
        os.environ["RUN_URL"] = "https://run"
        try:
            self.assertEqual(wn.check(gh, ("pr", 40), now=NOW), [9000])
            # Again (the sweep, a second review): nothing.
            self.assertEqual(wn.check(gh, ("pr", 40), now=NOW), [])
        finally:
            del os.environ["RUN_URL"]
        (number, body), = gh.posted
        self.assertEqual(number, 40)
        self.assertEqual(markers.find(body, "queued"), {"v": 1, "kind": "turn", "workflow": "factory-revise.yml",
                                                        "item": 40, "run": 101, "behind": 100})
        self.assertTrue(body.rstrip().endswith("<sub>factory · [run](https://run)</sub>"))

    def test_a_newer_pending_run_of_the_same_wait_edits_the_notice(self):
        # GitHub cancels a pending run when another joins its group: from CD's side it's the same wait, and the one
        # notice links the run that now waits.
        gh = Fake([RESOLVE, REVISION], comments={40: []})
        wn.check(gh, ("pr", 40), now=NOW)
        gh._runs = [RESOLVE, {**REVISION, "id": 102, "created_at": ago(1)}]
        self.assertEqual(wn.check(gh, ("pr", 40), now=NOW), [9000])
        self.assertEqual(len(gh.posted), 1)
        (cid, body), = gh.edited
        self.assertEqual(markers.find(body, "queued")["run"], 102)
        self.assertIn(f"[revision]({URL}102)", body)
        # Unchanged: nothing.
        self.assertEqual(wn.check(gh, ("pr", 40), now=NOW), [])
        # Behind another run, it's another wait.
        gh._runs = [{**RESOLVE, "id": 103}, {**REVISION, "id": 104, "created_at": ago(1)}]
        self.assertEqual(len(wn.check(gh, ("pr", 40), now=NOW)), 1)
        self.assertEqual(len(gh.posted), 2)

    def test_a_persons_copy_of_the_marker_doesnt_count(self):
        line = markers.marker("queued", {"v": 1, "kind": "turn", "workflow": "factory-revise.yml", "item": 40,
                                         "run": 101, "behind": 100})
        person = {"id": 5, "created_at": ago(1), "body": line, "user": {"id": 1, "type": "User", "login": "pm"}}
        gh = Fake([RESOLVE, REVISION], comments={40: [person]})
        self.assertEqual(len(wn.check(gh, ("pr", 40), now=NOW)), 1)

    def test_the_cutoff_passes_over_every_notice_that_only_says_something_waits(self):
        resolve = markers.marker("resolve", {"v": 1, "head": "a" * 40, "merged": "b" * 40, "status": "held",
                                             "why": "turn"})
        tried = markers.marker("resolve", {"v": 1, "head": "a" * 40, "merged": "b" * 40, "status": "escalated"})
        halt_pr = '<!-- factory-queued: {"v":1,"kind":"halt","workflow":"factory-revise.yml","item":45,"run":9} -->'
        comments = [app(1, ago(30), "Report."), app(2, ago(20), resolve + "\nHeld."), app(3, ago(10), halt_pr + "\nH.")]
        book = reply_state.ledger(comments)
        self.assertEqual(reply_state.history_cutoff(book, comments), ago(30))
        # A resolve that ran is the factory's work, as any report is.
        comments.append(app(4, ago(5), tried + "\nNot resolved."))
        self.assertEqual(reply_state.history_cutoff(book, comments), ago(5))

    def test_the_notice_moves_no_reply_into_history(self):
        # An item with no reply ledger yet: the cutoff is the App's newest comment, capped at the reply a pass reads
        # for. CD replied (40 minutes ago), a stage then reported (30), and a wait notice came before the handler read
        # the reply: the notice is no ledger marker, and the cutoff passes over it, capped or not.
        report = app(1, ago(30), "Planning stopped.")
        gh = Fake([TRIAGE, PLAN], comments={7: [report]})
        wn.check(gh, ("issue", 7), now=NOW)
        after = gh.app_comments(7)
        self.assertEqual(len(after), 2)
        self.assertIsNone(markers.find(after[1]["body"], "replies"), "a notice writes no ledger")
        book = reply_state.ledger(after)
        self.assertIsNone(book["cutoff"])
        self.assertEqual(reply_state.history_cutoff(book, after), ago(30), "the report, never the notice")
        self.assertEqual(reply_state.history_cutoff(book, after, cap=ago(41)), ago(41), "the cap still holds")
        # With only a notice, nothing is history.
        self.assertEqual(reply_state.history_cutoff(book, after[1:]), reply_state.EPOCH)

    def test_only_as_the_app(self):
        env = {k: v for k, v in os.environ.items() if k != "APP_TOKEN"}
        saved = dict(os.environ)
        os.environ.clear()
        os.environ.update(env)
        try:
            gh = wn.GitHub.__new__(wn.GitHub)
            gh.repo = "o/r"
            with self.assertRaises(wn.Failed):
                gh.comment(40, "x")
            with self.assertRaises(wn.Failed):
                gh.edit(9000, "x")
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def test_check_waits_for_the_dispatched_run_to_be_listed(self):
        # The resolve ahead is a run of the same workflow, from before the dispatch: it isn't the one dispatched.
        gh = Fake([RESOLVE], comments={40: []})
        sleeps = []

        def sleep(s):
            sleeps.append(s)
            gh._runs = [RESOLVE, REVISION]

        since = ago(4)
        self.assertEqual(len(wn.check(gh, ("pr", 40), "factory-revise.yml", since, now=NOW, sleep=sleep)), 1)
        self.assertEqual((sleeps, gh.reads), ([5], 2))
        # Listed at once: no second read.
        gh = Fake([RESOLVE, REVISION], comments={40: []})
        wn.check(gh, ("pr", 40), "factory-revise.yml", since, now=NOW, sleep=sleeps.append)
        self.assertEqual(gh.reads, 1)

    def test_the_sweep_says_turns_and_runners(self):
        implement = run(500, "factory-implement.yml", "factory-implement #8", "in_progress", 40)
        jobs = {500: [{"name": "implement", "status": "queued", "created_at": ago(30),
                       "labels": ["self-hosted", "factory"]}]}
        gh = Fake([TRIAGE, PLAN, RESOLVE, REVISION, implement], jobs=jobs, comments={7: [], 8: [], 40: []})
        log = wn.sweep(gh, NOW)
        self.assertEqual([(entry["run"], entry["kind"]) for entry in log], [(201, "turn"), (500, "runner")],
                         "the revision has waited 3 minutes: the trigger's to say")
        self.assertEqual([n for n, _ in gh.posted], [7, 8])
        self.assertEqual(markers.find(gh.posted[1][1], "queued"),
                         {"v": 1, "kind": "runner", "workflow": "factory-implement.yml", "item": 8, "run": 500,
                          "job": "implement"})
        self.assertEqual(wn.sweep(gh, NOW), [{"run": 201, "kind": "turn", "notice": None},
                                             {"run": 500, "kind": "runner", "notice": None}], "once")


class ReplacedBy(unittest.TestCase):
    """A gate run's report asks whether a newer run's replacement notice names its attempt (factory-gate.yml)."""

    def test_the_notice_for_this_run_and_attempt(self):
        line = lambda **p: markers.marker("queued", {"v": 1, "kind": "replaced", **p})
        person = {"id": 9, "created_at": ago(1), "body": line(run=901, attempt=1, by=666),
                  "user": {"id": 1, "type": "User", "login": "pm"}}
        comments = {40: [
            person,
            app(1, ago(9), "<!-- factory-queued: {not json} -->\nBroken."),
            app(2, ago(8), markers.marker("queued", {"kind": "replaced", "run": 901, "attempt": 1, "by": 555})),
            app(3, ago(7), line(run=901, attempt=1, by=1000)),
            app(4, ago(6), line(run=902, attempt=1, by=1001))]}
        gh = Fake(comments=comments)
        self.assertEqual(wn.replaced_by(gh, 40, 901, 1), 1000, "a malformed or unversioned marker, or a person's, is none")
        self.assertIsNone(wn.replaced_by(gh, 40, 901, 2), "a re-run's attempt isn't the one cancelled")
        self.assertIsNone(wn.replaced_by(gh, 40, 903, 1))


class Acknowledgement(unittest.TestCase):
    """The reply handler's acknowledgement while the item's runs work (reply_act.py): linked, with what ends it."""

    def test_one_run(self):
        self.assertEqual(wn.deferred("o/r", [{"workflow": "factory-implement.yml", "run": 5, "status": "in_progress"}]),
                         f"I'll act on your reply when the factory's [implementation run]({URL}5) on this ends.")

    def test_a_gate_run_waiting_for_cds_approval(self):
        # Approving starts the gate's work: the reply waits for the run to end, as the handler does.
        self.assertEqual(wn.deferred("o/r", [{"workflow": "factory-gate.yml", "run": 6, "status": "waiting"}]),
                         f"The factory's [gate run]({URL}6) on this waits for your approval. Approve or reject it there, "
                         f"and I'll act on your reply once the run ends.")

    def test_a_resolve_is_said_as_one(self):
        self.assertEqual(wn.deferred("o/r", [{"workflow": "factory-revise.yml", "run": 5, "status": "in_progress",
                                              "title": "factory-revise: PR #40 claim-resolve"}]),
                         f"I'll act on your reply when the factory's [resolve]({URL}5) on this ends.")

    def test_a_run_for_a_reply_is_said_as_one(self):
        # A continue on a conflicted PR resolves under the reply's claim, so the title can't say which it is.
        self.assertEqual(wn.words("factory-revise.yml", "factory-revise: PR #40 claim-901"), "run for your reply")
        self.assertEqual(wn.words("factory-revise-doc.yml", "factory-revise-doc: PR #41 claim-none"), "revision")

    def test_two_runs(self):
        self.assertEqual(wn.deferred("o/r", [{"workflow": "factory-revise.yml", "run": 5, "status": "in_progress"},
                                             {"workflow": "factory-gate.yml", "run": 6, "status": "waiting"}]),
                         f"I'll act on your reply when the factory's [revision]({URL}5) and [gate run]({URL}6) on this "
                         f"end. The [gate run]({URL}6) waits for your approval: approve or reject it there.")


def jobs(workflow):
    return yaml.safe_load((WORKFLOWS / workflow).read_text())["jobs"]


class Dispatchers(Steps):
    """What dispatches a stage says when the new run waits its turn."""

    def run_trigger(self, head_ref="factory/7-impl"):
        return self.run_steps({}, {"PR": "40", "SENDER": "cd", "DEFAULT_BRANCH": "main", "HEAD_REF": head_ref},
                              (step("factory-revise-trigger.yml", "Dispatch the revise stage"), {}))

    def test_the_revise_trigger_asks_factory_waiting_to_say_it(self):
        # Every time: two reviews at once each see the other's run only once both have dispatched.
        for head_ref, workflow in (("factory/7-impl", "factory-revise.yml"), ("factory/7-plan", "factory-revise-doc.yml")):
            with self.subTest(head_ref=head_ref):
                results, _, writes = self.run_trigger(head_ref)
                self.assertEqual([r.returncode for r in results], [0], [r.stderr for r in results])
                revise, waiting = [w["call"] for w in writes]
                self.assertEqual(revise, ["workflow", "run", workflow, "--ref", "main", "-f", "pr=40", "-f",
                                          "requester=cd"])
                self.assertEqual(waiting[:9], ["workflow", "run", "factory-waiting.yml", "--ref", "main", "-f",
                                               "item=pr-40", "-f", f"expect={workflow}"])
                self.assertRegex(waiting[10], r"^since=[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")

    def test_factory_waiting_says_it_as_the_app(self):
        flow = yaml.safe_load((WORKFLOWS / "factory-waiting.yml").read_text())
        self.assertEqual(list(flow[True]), ["workflow_dispatch"])
        self.assertEqual(set(flow[True]["workflow_dispatch"]["inputs"]["expect"]["options"]), set(wn.TURNS))
        say = flow["jobs"]["say"]
        writer = wn.factory_settings.load()["environments"]["writer"]
        self.assertEqual((say["runs-on"], say["environment"]), ("ubuntu-latest", writer))
        self.assertEqual(say["permissions"], {"actions": "read", "contents": "read", "issues": "read",
                                              "pull-requests": "read"})
        run_ = say["steps"][-1]
        self.assertIn('wait_notice.py check "$ITEM" --expect "$EXPECT" --since "$SINCE"', run_["run"])
        self.assertTrue(flow[True]["workflow_dispatch"]["inputs"]["since"]["required"])
        self.assertEqual(run_["env"]["APP_TOKEN"], "${{ steps.app.outputs.token }}")

    def test_the_label_start_release_and_resume_check_after_their_dispatch(self):
        start = jobs("factory-start.yml")["start"]
        names = [s.get("name") for s in start["steps"]]
        check = start["steps"][names.index("Say if it waits its turn")]
        self.assertGreater(names.index("Say if it waits its turn"), names.index("Start the stage"))
        self.assertTrue(check["continue-on-error"], "the stage has started either way")
        self.assertIn('wait_notice.py check "$ISSUE_NUMBER" --expect "$WORKFLOW" --since "$SINCE"', check["run"])
        self.assertEqual(check["env"]["APP_TOKEN"], "${{ steps.app.outputs.token }}")
        for workflow, name, call in (
                ("factory-release.yml", "Start the triaged stage",
                 'wait_notice.py check "$ISSUE" --expect "$workflow" --since "$since"'),
                ("factory-resume.yml", "Restart the waiting stage",
                 'APP_TOKEN="$GH_TOKEN" GH_TOKEN="$DISPATCH_TOKEN" python3 -I .github/factory/wait_notice.py check')):
            with self.subTest(workflow=workflow):
                text = step(workflow, name)["run"]
                self.assertIn(call, text)
                # The clock before the dispatch, the check after it.
                self.assertLess(text.index("since=$(date -u"), text.index("gh workflow run \"$workflow\""))
                self.assertLess(text.index("gh workflow run \"$workflow\""), text.index("wait_notice.py check"))
                self.assertIn("|| echo \"::warning::", text[text.index("wait_notice.py check"):])

    def test_resume_reads_with_the_jobs_token_and_posts_with_the_apps(self):
        # The step's GH_TOKEN is the App's; wait_notice.py reads runs with the job's and posts with the App's. A stub
        # in its place records which it got.
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            shutil.copytree(FACTORY, root / ".github" / "factory", ignore=shutil.ignore_patterns("tests", "__pycache__"))
            (root / ".github" / "factory" / "wait_notice.py").write_text(
                "import json, os, sys\n"
                "json.dump({'argv': sys.argv[1:], 'GH_TOKEN': os.environ.get('GH_TOKEN'),"
                " 'APP_TOKEN': os.environ.get('APP_TOKEN')}, open(os.environ['STUB_OUT'], 'w'))\n")
            # The claim's recheck (reply_act.py recheck), as it answers when nothing has moved: go.
            (root / ".github" / "factory" / "reply_act.py").write_text("print('go')\n")
            (root / "bin").mkdir()
            (root / "bin" / "gh").write_text(GH)
            (root / "bin" / "gh").chmod(0o755)
            app_comment = {"id": 55, "user": {"type": "Bot", "id": APP_ID},
                           "body": "<!-- factory-stage: implement pr=45 -->\nA question."}
            (root / "fixture.json").write_text(json.dumps({
                "issue": {"state": "OPEN", "labels": [{"name": "factory:needs-input"}]},
                "repos/o/r/issues/7/comments": [app_comment]}))
            (root / "gh.log").write_text("")
            env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "GH_REPO": "o/r", "GH_TOKEN": "app",
                   "DISPATCH_TOKEN": "job", "ISSUE_NUMBER": "7", "DEFAULT_BRANCH": "main", "RUN_URL": "https://run",
                   "CLAIM": "901", "RUN_ID": "77",
                   "FAKE_GH_FIXTURE": str(root / "fixture.json"), "FAKE_GH_LOG": str(root / "gh.log"),
                   "GITHUB_OUTPUT": str(root / "out"), "GITHUB_STEP_SUMMARY": str(root / "summary"),
                   "RUNNER_TEMP": tmp, "STUB_OUT": str(root / "stub.json")}
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c",
                                step("factory-resume.yml", "Restart the waiting stage")["run"]],
                               env=env, cwd=root, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            got = json.loads((root / "stub.json").read_text())
        self.assertEqual(got["argv"][:5], ["check", "7", "--expect", "factory-implement.yml", "--since"])
        self.assertEqual((got["GH_TOKEN"], got["APP_TOKEN"]), ("job", "app"))

    def test_the_hourly_sweep_says_what_waits(self):
        sweep = jobs("factory-reply.yml")["sweep"]
        names = [s.get("name") for s in sweep["steps"]]
        self.assertGreater(names.index("Say what waits"), names.index("Sweep"))
        waits = sweep["steps"][names.index("Say what waits")]
        self.assertEqual(waits["if"], "${{ !cancelled() }}")
        self.assertIn("wait_notice.py sweep", waits["run"])


class WhatEndsTheWait(unittest.TestCase):
    """A stop that waits on CD says what ends the wait."""

    def test_an_escalated_stop(self):
        implement = (WORKFLOWS / "factory-implement.yml").read_text()
        said = implement.index("**What ends the wait:** your reply, here or on the PR. Say what to change and a "
                               "revision makes it, or say to carry on and the factory marks the PR ready for review")
        # After both escalated stops' lines, in their case.
        self.assertLess(implement.index("**Draft PR opened with open findings:**"), said)
        self.assertLess(implement.index("**Stopped with open findings on**"), said)
        self.assertNotIn("\n                unfinished)", implement[implement.index("**Draft PR opened with open"):said])
        plan = (WORKFLOWS / "factory-plan.yml").read_text()
        line = next(x for x in plan.splitlines() if x.strip().startswith("escalated) printf"))
        self.assertIn("**What ends the wait:** merge the PR to approve it as it is, or reply here or on the PR with "
                      "what to change and a revision makes it.", line)

    def test_factory_wait(self):
        triage = (WORKFLOWS / "factory-triage.yml").read_text()
        self.assertIn('if [ "$state" = wait ]; then\n                printf \'\\n**What ends the wait:** reply that the '
                      'factory should go on, and it triages this again; or add `factory:triage`.\\n\'', triage)


if __name__ == "__main__":
    unittest.main()
