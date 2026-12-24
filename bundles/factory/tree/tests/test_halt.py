"""halt.py: CD's factory:stop or factory:pause on an issue or one of its PRs. The listener cancels the item's runs that
haven't published and records them as held work; every start reads the halt and holds; CD's own start lifts it and
drops what it held; CD taking the label off re-runs the held work, once, and carries on what a pause left unfinished.
pause_watch.sh, in implement's agent job, mirrors factory:pause into the file the agent looks for."""

import json
import os
import signal
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import halt  # noqa: E402
import reply_state as halt_reply_state  # noqa: E402
import markers  # noqa: E402
from test_revise_gate import FAKE_GH  # noqa: E402

APP = json.loads((FACTORY / "factory.json").read_text())["app"]["user_id"]
R = "repos/o/r"


def app_comment(cid, body, user_id=APP, kind="Bot"):
    return {"id": cid, "body": body, "user": {"id": user_id, "type": kind}}


HALT_AT = "2026-12-13T10:00:00Z"
BEFORE, AFTER = "2026-12-13T09:00:00Z", "2026-12-13T10:00:01Z"


def run(rid, title, workflow, status="queued", event="workflow_dispatch", created=BEFORE):
    return {"id": rid, "display_title": title, "path": f".github/workflows/{workflow}", "event": event,
            "status": status, "html_url": f"https://github.com/o/r/actions/runs/{rid}", "created_at": created}


def the_halts_own_runs(issue=7, rid=200):
    """What adding the label starts: a run of each workflow a label starts, whose jobs skip. Of the stages, only
    factory-release still starts on a label."""
    return [run(rid, f"factory-release #{issue}", "factory-release.yml", "queued", "issues", AFTER),
            run(rid + 1, f"factory-start: #{issue} factory:stop", "factory-start.yml", "queued", "issues", AFTER)]


def runs_by_status(runs):
    out = {f"{R}/actions/runs?status={s}&per_page=100": {"workflow_runs": []} for s in (*halt.ACTIVE, *halt.WAITING)}
    # The newest runs whatever their status: finished ones too.
    out[f"{R}/actions/runs?per_page=100"] = {"workflow_runs": [
        *runs, run(90, "factory-implement #7", "factory-implement.yml", "completed")]}
    for r in runs:
        out[f"{R}/actions/runs?status={r['status']}&per_page=100"]["workflow_runs"].append(r)
        # No job yet, as GitHub answers for a run that hasn't started; a case that needs jobs sets them after.
        out[f"{R}/actions/runs/{r['id']}/jobs?per_page=100"] = {"jobs": []}
    return out


class Halting(unittest.TestCase):
    """halt.py run as the workflows run it, against the fake gh; no tests of its own."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        (root / "bin").mkdir()
        (root / "bin" / "gh").write_text(FAKE_GH)
        (root / "bin" / "gh").chmod(0o755)
        self.fixture, self.log = root / "fixture.json", root / "gh.log"
        self.log.write_text("")
        self.env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "FAKE_GH_FIXTURE": str(self.fixture),
                    "FAKE_GH_LOG": str(self.log), "GH_REPO": "o/r", "GH_TOKEN": "app", "ACTIONS_TOKEN": "job",
                    "RUN_URL": "https://run", "HALT_AT": HALT_AT, "HALT_FINISH_WAIT": "0"}
        # Issue #7 under factory:stop, with its execution PR #45 (which carries the label too) and another issue's PR.
        self.data = {f"{R}/issues/7": {"labels": [{"name": "factory:stop"}, {"name": "factory:ready-for-dispatch"}]},
                     f"{R}/issues/45": {"labels": [{"name": "factory:stop"}]},
                     f"{R}/issues/46": {"labels": []},
                     f"{R}/pulls?state=open&per_page=100": [
                         {"number": 45, "head": {"ref": "factory/7-impl", "repo": {"full_name": "o/r"}}},
                         {"number": 46, "head": {"ref": "factory/8-impl", "repo": {"full_name": "o/r"}}},
                         {"number": 47, "head": {"ref": "factory/7-impl", "repo": {"full_name": "fork/r"}}}],
                     f"{R}/issues/7/comments?per_page=100": []}

    def tearDown(self):
        self.tmp.cleanup()

    def halt(self, *args):
        self.fixture.write_text(json.dumps(self.data))
        self.log.write_text("")
        return subprocess.run([sys.executable, "-I", str(FACTORY / "halt.py"), *args], env=self.env,
                              capture_output=True, text=True)

    def writes(self):
        """The logged writes: API calls (method, path, fields) and gh commands (call), each with its token."""
        return [{"path": "", "method": "", **json.loads(line)} for line in self.log.read_text().splitlines()]

    def comments(self):
        return [w["fields"]["body"] for w in self.writes() if w.get("method") == "POST" and w["path"].endswith("/comments")]

    @staticmethod
    def markers(body):
        return [(k, json.loads(p)) for k, p in halt.MARKER.findall(halt.LEADING.match(body).group(0))]



@unittest.skipUnless(shutil.which("jq"), "needs jq")
class Command(Halting):
    def test_halted(self):
        r = self.halt("halted", "7")
        self.assertEqual((r.returncode, r.stdout), (0, "factory:stop\n"))
        self.data[f"{R}/issues/7"]["labels"] = [{"name": "factory:go"}]
        self.assertEqual(self.halt("halted", "7").returncode, 1)
        self.data = "not json"  # a failed read is never "not halted"
        self.fixture.write_text(self.data)
        r = subprocess.run([sys.executable, "-I", str(FACTORY / "halt.py"), "halted", "7"], env=self.env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)

    def test_usage(self):
        for args in (["halted"], ["halted", "x"], ["hold", "7", "factory-plan.yml", "7"], ["who", "7"],
                     ["hold", "7", "evil.yml", "7", "9"]):
            with self.subTest(args=args):
                self.assertEqual(self.halt(*args).returncode, 2)

    def test_hold(self):
        held = ("held", {"workflow": "factory-implement.yml", "item": 7, "run": 991})
        # Under an open halt (the listener's marker): the hold alone.
        self.data[f"{R}/issues/7/comments?per_page=100"] = [
            app_comment(1, '<!-- factory-halt: {"v":1,"label":"factory:stop"} -->\nStopped.')]
        r = self.halt("hold", "7", "factory-implement.yml", "7", "991")
        self.assertEqual(r.returncode, 0, r.stderr)
        body, = self.comments()
        self.assertEqual(self.markers(body), [held])
        self.assertIn("didn't start, since this issue is under `factory:stop`", body)
        self.assertEqual(self.writes()[0]["token"], "app")

    def test_a_prs_hold_is_said_on_the_pr_too(self):
        # A revision CD's reply asked for, held under a halt set since: CD's reply and the factory's "Revising" are on
        # the PR, so the hold is said there too (nothing waits in silence, CD, 2026-12-15). The marker stays on the
        # issue, where the lift reads it.
        self.data[f"{R}/issues/7/comments?per_page=100"] = [
            app_comment(1, '<!-- factory-halt: {"v":1,"label":"factory:stop"} -->\nStopped.')]
        r = self.halt("hold", "7", "factory-revise.yml", "45", "992")
        self.assertEqual(r.returncode, 0, r.stderr)
        posts = [w for w in self.writes() if w.get("method") == "POST"]
        self.assertEqual([w["path"] for w in posts], [f"{R}/issues/7/comments", f"{R}/issues/45/comments"])
        self.assertEqual(self.markers(posts[0]["fields"]["body"]),
                         [("held", {"workflow": "factory-revise.yml", "item": 45, "run": 992})])
        on_pr = posts[1]["fields"]["body"]
        # Its own marker keeps it out of the reply ledger's history cutoff (reply_state.only_a_wait).
        first, text = on_pr.split("\n", 1)
        self.assertEqual(first, '<!-- factory-queued: {"v":1,"kind":"halt","workflow":"factory-revise.yml","item":45,'
                                '"run":992} -->')
        self.assertTrue(halt_reply_state.only_a_wait({"body": on_pr}))
        self.assertTrue(text.startswith("Held: `factory-revise.yml` for this PR didn't start, since #7 is under "
                                        "`factory:stop`. Taking the label off re-runs it. [The run]("
                                        "https://github.com/o/r/actions/runs/992)."), on_pr)
        self.assertIn("[run](https://run)", on_pr)
        self.assertEqual(posts[1]["token"], "app")

    def test_a_pr_notice_that_fails_never_fails_the_hold(self):
        # The hold is on the issue already, where the lift reads it: the PR's line is a courtesy.
        h = halt.Halt("o/r", 7, int(APP), "https://run")
        h.halted = lambda: "factory:stop"
        h.opened = lambda: ("factory:stop", [])
        said = []
        h.say = lambda markers, text: said.append(markers)
        real = halt.gh

        def gh(*args, actions=False):
            raise halt.Failed("HTTP 502")
        halt.gh = gh
        try:
            h.hold("factory-revise.yml", "45", "992")
        finally:
            halt.gh = real
        self.assertEqual(said, [[("held", {"workflow": "factory-revise.yml", "item": 45, "run": 992})]])

    def test_a_hold_before_the_listener_opens_the_halt(self):
        # A start can see the label before the listener's marker: the hold opens the halt itself, so the lift reads
        # it, and the listener's set (under the same label) keeps it.
        self.data[f"{R}/issues/7/comments?per_page=100"] = []
        r = self.halt("hold", "7", "factory-release.yml", "7", "991")
        self.assertEqual(r.returncode, 0, r.stderr)
        body, = self.comments()
        held = ("held", {"workflow": "factory-release.yml", "item": 7, "run": 991})
        self.assertEqual(self.markers(body), [("halt", {"label": "factory:stop"}), held])
        h = halt.Halt.__new__(halt.Halt)
        h.markers = lambda: [("halt", {"label": "factory:stop"}, 1), (*held, 1)]
        self.assertEqual(h.held(h.opened()[1]), [held[1]])

    def test_no_hold_once_the_halt_is_lifted(self):
        # Lifted between the caller's check and the hold: holding now would leave the run where no lift comes. The
        # caller's step fails instead, and nothing is written.
        self.data[f"{R}/issues/7"] = {"labels": [{"name": "factory:ready-for-dispatch"}]}
        self.data[f"{R}/issues/45"] = {"labels": []}
        r = self.halt("hold", "7", "factory-release.yml", "7", "991")
        self.assertEqual(r.returncode, 2)
        self.assertIn("isn't halted any more", r.stderr)
        self.assertEqual(self.comments(), [])

    def test_drop_takes_it_off_everywhere(self):
        r = self.halt("drop", "7", "you added `factory:go`")
        self.assertEqual((r.returncode, r.stdout), (0, "dropped\n"), r.stderr)
        deletes = [w["path"] for w in self.writes() if w["method"] == "DELETE"]
        self.assertEqual(deletes, [f"{R}/issues/7/labels/factory:stop", f"{R}/issues/45/labels/factory:stop"])
        body, = self.comments()
        self.assertEqual(self.markers(body), [("lift", {})])
        self.assertIn("you added `factory:go`. What it held won't run", body)

    def test_drop_without_a_halt_does_nothing(self):
        self.data[f"{R}/issues/7"]["labels"] = []
        self.data[f"{R}/issues/45"]["labels"] = []
        r = self.halt("drop", "7", "you merged #45")
        self.assertEqual((r.returncode, r.stdout, self.writes()), (0, "no halt\n", []))

    def stage_runs(self):
        self.data.update(runs_by_status([
            run(101, "factory-implement #7", "factory-implement.yml", "in_progress"),   # the agent at work: cancelled
            run(102, "factory-triage #7", "factory-triage.yml", "queued"),              # queued: cancelled
            run(104, "factory-revise: PR #45 claim-none", "factory-revise.yml", "queued"),         # the issue's PR: cancelled
            run(105, "factory-gate #45", "factory-gate.yml", "waiting"),  # CD's to approve
            run(106, "factory-implement #8", "factory-implement.yml", "in_progress"),   # another issue's
            run(107, "factory-plan #7", "factory-plan.yml", "in_progress"),             # publishing: finishes
            run(108, "factory-revise: PR #46 claim-901", "factory-revise.yml", "queued"),         # another issue's PR
            run(109, "factory-triage #7", "factory-resume.yml", "queued"),              # not the workflow its title names
            run(111, "factory-plan #7", "factory-plan.yml", "queued"),                  # CD's label's dispatch, queued
            run(112, "factory-plan #7", "factory-plan.yml", "in_progress"),             # under way: its start job checking
            run(113, "factory-release #7", "factory-release.yml", "in_progress", "issues"),  # CD's release: finishes
            # Between two jobs, past its agent (GitHub says queued there): finishes, never held to run its agent again.
            run(114, "factory-triage #7", "factory-triage.yml", "queued"),
            *the_halts_own_runs()]))
        self.data[f"{R}/actions/runs/101/jobs?per_page=100"] = {"jobs": [
            {"name": "start", "status": "completed", "conclusion": "success"},
            {"name": "implement", "status": "in_progress", "conclusion": None},
            # Skipped is completed too: the agent job that didn't run is no sign the run is publishing.
            {"name": "reproduce", "status": "completed", "conclusion": "skipped"}]}
        self.data[f"{R}/actions/runs/112/jobs?per_page=100"] = {"jobs": [
            {"name": "start", "status": "in_progress", "conclusion": None}]}
        self.data[f"{R}/actions/runs/113/jobs?per_page=100"] = {"jobs": [
            {"name": "release", "status": "in_progress", "conclusion": None}]}
        self.data[f"{R}/actions/runs/107/jobs?per_page=100"] = {"jobs": [
            {"name": "plan", "status": "completed", "conclusion": "success"},
            {"name": "writer", "status": "in_progress", "conclusion": None}]}
        self.data[f"{R}/actions/runs/114/jobs?per_page=100"] = {"jobs": [
            {"name": "start", "status": "completed", "conclusion": "success"},
            {"name": "triage", "status": "completed", "conclusion": "success"},
            {"name": "apply", "status": "completed", "conclusion": "success"},
            {"name": "clear-working", "status": "queued", "conclusion": None}]}

    def test_set_cancels_what_hasnt_published_and_holds_it(self):
        self.stage_runs()
        r = self.halt("set", "7")
        self.assertEqual(r.returncode, 0, r.stderr)
        cancels = [w for w in self.writes() if w["path"].endswith("/cancel")]
        self.assertEqual([w["path"] for w in cancels], [f"{R}/actions/runs/{n}/cancel" for n in (102, 104, 111, 101, 112)])
        self.assertEqual({w["token"] for w in cancels}, {"job"}, "the job's token: the App has no actions permission")
        body, on_pr = self.comments()
        # The PR's revision it cancelled is said on the PR too, where CD asked for it.
        self.assertIn("Cancelled: `factory-revise.yml` for this PR stopped before it published, since #7 is under "
                      "`factory:stop`.", on_pr)
        self.assertEqual([w["path"] for w in self.writes() if w.get("method") == "POST" and w["path"].endswith(
            "/comments")], [f"{R}/issues/7/comments", f"{R}/issues/45/comments"])
        self.assertEqual(self.markers(body), [
            ("halt", {"label": "factory:stop"}),
            ("held", {"workflow": "factory-triage.yml", "item": 7, "run": 102}),
            ("held", {"workflow": "factory-revise.yml", "item": 45, "run": 104}),
            ("held", {"workflow": "factory-plan.yml", "item": 7, "run": 111}),
            ("held", {"workflow": "factory-implement.yml", "item": 7, "run": 101}),
            ("held", {"workflow": "factory-plan.yml", "item": 7, "run": 112})])
        # The triage run between two jobs, past its agent, finishes too (GitHub says queued there).
        self.assertIn("Left to finish, since stopping it would leave things half done: [`factory-triage.yml` for #7]"
                      "(https://github.com/o/r/actions/runs/114), [`factory-plan.yml` for #7]", body)
        self.assertIn("Waiting for your approval, untouched: [`factory-gate.yml` for #45]", body)
        self.assertNotIn("#8", body)

    def test_a_pr_hears_of_the_cancelled_run_the_lift_re_runs(self):
        # Two revisions of one PR cancelled (one running, one waiting its turn): the lift re-runs the newest, so the PR
        # hears of that one, once.
        self.data.update(runs_by_status([
            run(104, "factory-revise: PR #45 claim-none", "factory-revise.yml", "in_progress"),
            run(114, "factory-revise: PR #45 claim-none", "factory-revise.yml", "pending")]))
        self.data[f"{R}/actions/runs/104/jobs?per_page=100"] = {"jobs": [
            {"name": "gate", "status": "completed", "conclusion": "success"},
            {"name": "revise", "status": "in_progress", "conclusion": None}]}
        r = self.halt("set", "7")
        self.assertEqual(r.returncode, 0, r.stderr)
        on_pr = [w["fields"]["body"] for w in self.writes()
                 if w.get("method") == "POST" and w["path"] == f"{R}/issues/45/comments"]
        self.assertEqual(len(on_pr), 1)
        self.assertIn('"run":114', on_pr[0])
        self.assertIn("[The run](https://github.com/o/r/actions/runs/114)", on_pr[0])

    def test_a_second_set_adds_to_the_open_halt(self):
        # The label on the issue and on its PR: two listener runs. The second keeps the first's held list.
        self.data[f"{R}/issues/7/comments?per_page=100"] = [app_comment(1, '<!-- factory-halt: {"v":1,"label":"factory:stop"} -->\n'
                                                                          '<!-- factory-held: {"v":1,"workflow":"factory-triage.yml","item":7,"run":102} -->\nStopped.')]
        self.data.update(runs_by_status([]))
        r = self.halt("set", "7")
        self.assertEqual((r.returncode, self.writes()), (0, []), r.stderr)
        self.data.update(runs_by_status([run(110, "factory-plan #7", "factory-plan.yml", "queued")]))
        self.halt("set", "7")
        body, = self.comments()
        self.assertEqual(self.markers(body), [("held", {"workflow": "factory-plan.yml", "item": 7, "run": 110})])

    def test_set_with_nothing_running_says_so(self):
        # The label's own runs are all there is: none is a stage, and none is held.
        self.data.update(runs_by_status(the_halts_own_runs()))
        self.halt("set", "7")
        self.assertEqual([w for w in self.writes() if w["path"].endswith("/cancel")], [])
        body, = self.comments()
        self.assertEqual(self.markers(body), [("halt", {"label": "factory:stop"})])
        self.assertIn("Nothing was running.", body)

    def lifted(self):
        for n in (7, 45):
            self.data[f"{R}/issues/{n}"]["labels"] = [l for l in self.data[f"{R}/issues/{n}"]["labels"]
                                                     if l["name"] != "factory:stop"]
        self.data[f"{R}/issues/45"]["labels"] = [{"name": "factory:stop"}]  # still on the PR: lifting takes it off

    def test_lift_reruns_the_newest_held_run_for_each_workflow_and_item_once(self):
        self.lifted()
        self.data[f"{R}/issues/7/comments?per_page=100"] = [
            # An earlier halt, lifted: what it held never counts again.
            app_comment(1, '<!-- factory-halt: {"v":1,"label":"factory:stop"} -->\n'
                           '<!-- factory-held: {"v":1,"workflow":"factory-plan.yml","item":7,"run":50} -->\nStopped.'),
            app_comment(2, '<!-- factory-lift: {"v":1,"by":"cd"} -->\nLifted.'),
            app_comment(3, '<!-- factory-halt: {"v":1,"label":"factory:stop"} -->\n'
                           '<!-- factory-held: {"v":1,"workflow":"factory-implement.yml","item":7,"run":101} -->\nStopped.'),
            # Someone else's marker is text, not a record.
            app_comment(4, '<!-- factory-held: {"v":1,"workflow":"factory-plan.yml","item":7,"run":666} -->', 99, "User"),
            # A dispatch the start check held later: the newest implement run is the one to re-run.
            app_comment(5, '<!-- factory-held: {"v":1,"workflow":"factory-implement.yml","item":7,"run":120} -->\nHeld.'),
            app_comment(6, '<!-- factory-held: {"v":1,"workflow":"factory-revise.yml","item":45,"run":104} -->\nHeld.')]
        # A lift waits for a run still cancelling (GitHub refuses its re-run until then), at most HALT_FINISH_WAIT.
        self.data[f"{R}/actions/runs/120"] = {"status": "completed"}
        self.data[f"{R}/actions/runs/104"] = {"status": "in_progress"}
        r = self.halt("lift", "7")
        self.assertEqual(r.returncode, 0, r.stderr)
        reruns = [w for w in self.writes() if w["path"].endswith("/rerun")]
        self.assertEqual([w["path"] for w in reruns], [f"{R}/actions/runs/120/rerun", f"{R}/actions/runs/104/rerun"])
        self.assertEqual({w["token"] for w in reruns}, {"job"})
        self.assertIn({"method": "DELETE", "path": f"{R}/issues/45/labels/factory:stop", "fields": {}, "token": "app"},
                      self.writes())
        body, = self.comments()
        self.assertEqual(self.markers(body), [("lift", {})])
        self.assertIn("Re-ran `factory-implement.yml` for #7, `factory-revise.yml` for #45.", body)

    def test_lift_starts_the_conflict_sweep_only_for_an_issue_with_an_open_pr(self):
        self.lifted()
        self.data[f"{R}/issues/45"]["labels"] = []
        self.data[f"{R}/issues/7/comments?per_page=100"] = [
            app_comment(1, '<!-- factory-halt: {"v":1,"label":"factory:stop"} -->\nStopped.')]
        r = self.halt("lift", "7")
        self.assertEqual(r.returncode, 0, r.stderr)
        sweeps = [w for w in self.writes() if "call" in w]
        self.assertEqual([(w["call"], w["token"]) for w in sweeps], [(["workflow", "run", "factory-conflicts.yml", "--ref", "main"], "job")])
        body, = self.comments()
        self.assertNotIn("conflict sweep", body)
        # A sweep GitHub refuses to start is said, not lost on stderr.
        self.env["FAKE_GH_REFUSE"] = "factory-conflicts.yml"
        r = self.halt("lift", "7")
        self.assertEqual(r.returncode, 0, r.stderr)
        body, = self.comments()
        self.assertIn("Couldn't start the conflict sweep", body)
        del self.env["FAKE_GH_REFUSE"]
        # No open PR of the issue's: nothing to resolve.
        self.data[f"{R}/pulls?state=open&per_page=100"] = [
            {"number": 46, "head": {"ref": "factory/8-impl", "repo": {"full_name": "o/r"}}}]
        r = self.halt("lift", "7")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([w for w in self.writes() if "call" in w], [])

    def test_lift_without_an_open_halt_does_nothing(self):
        self.lifted()
        self.data[f"{R}/issues/45"]["labels"] = []
        self.data[f"{R}/issues/7/comments?per_page=100"] = [
            app_comment(1, '<!-- factory-halt: {"v":1,"label":"factory:stop"} -->\nStopped.'),
            # CD's start dropped it (advance's merge, say): a drop closes the halt as a lift does.
            app_comment(2, '<!-- factory-lift: {} -->\nLifted.')]
        r = self.halt("lift", "7")
        self.assertEqual((r.returncode, r.stdout, self.writes()), (0, "null\n", []), r.stderr)

    def test_undo_takes_the_halt_off_then_lifts(self):
        # CD's reply said to go on under the halt: the listener ignores the App's own label change, so this lifts too.
        self.data[f"{R}/issues/7/comments?per_page=100"] = [
            app_comment(1, '<!-- factory-halt: {"v":1,"label":"factory:stop"} -->\n'
                           '<!-- factory-held: {"v":1,"workflow":"factory-plan.yml","item":7,"run":120} -->\nStopped.')]
        self.data[f"{R}/actions/runs/120"] = {"status": "completed"}
        self.data[f"{R}/issues/45"]["labels"] = [{"name": "factory:stop"}]

        # The fake gh serves the fixture as written, so the label reads as still on after its DELETE: what this shows is
        # that undo takes it off the issue and its PR (the lift itself is lift's tests').
        self.data[f"{R}/issues/7"]["labels"] = [{"name": "factory:stop"}]
        r = self.halt("undo", "7")
        deletes = [w["path"] for w in self.writes() if w["method"] == "DELETE"]
        self.assertIn(f"{R}/issues/7/labels/factory:stop", deletes)
        self.assertIn(f"{R}/issues/45/labels/factory:stop", deletes)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_lift_while_still_halted_waits(self):
        r = self.halt("lift", "7")
        self.assertEqual((r.returncode, r.stdout, self.writes()), (0, "still halted\n", []))


def jobs_of(*jobs):
    return {"jobs": [{"name": n, "status": s, "conclusion": c} for n, s, c in jobs]}


def record(pr, head, **more):
    return markers.marker("unfinished", {"v": 1, "pr": pr, "head": head, "run": 9, "left": "Unfinished: the export", **more})


PLAN = "docs/current_work/planning/d12_export_plan.md"


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class Pause(Halting):
    """factory:pause: implement's working agent stops at its next step and any other finishes, while a run whose agent
    hasn't started is cancelled and held. factory:stop replaces it. The lift carries on what it left unfinished."""

    def paused(self):
        self.data[f"{R}/issues/7"]["labels"] = [{"name": "factory:pause"}, {"name": "factory:ready-for-dispatch"}]
        self.data[f"{R}/issues/45"]["labels"] = [{"name": "factory:pause"}]

    def test_stop_wins_when_both_are_on(self):
        self.data[f"{R}/issues/7"]["labels"] = [{"name": "factory:pause"}, {"name": "factory:stop"}]
        self.assertEqual(self.halt("halted", "7").stdout, "factory:stop\n")
        self.paused()
        self.assertEqual(self.halt("halted", "7").stdout, "factory:pause\n")

    def test_a_working_agent_stops_itself_or_finishes_and_one_not_started_is_held(self):
        self.paused()
        self.data.update(runs_by_status([
            run(301, "factory-implement #7", "factory-implement.yml", "in_progress"),  # its agent at work: stops itself
            run(302, "factory-triage #7", "factory-triage.yml", "in_progress"),        # another agent at work: finishes
            run(303, "factory-plan #7", "factory-plan.yml", "in_progress"),            # its agent waiting for a runner
            run(304, "factory-implement #7", "factory-implement.yml", "queued")]))
        self.data[f"{R}/actions/runs/301/jobs?per_page=100"] = jobs_of(
            ("start", "completed", "success"), ("implement", "in_progress", None), ("reproduce", "completed", "skipped"))
        self.data[f"{R}/actions/runs/302/jobs?per_page=100"] = jobs_of(
            ("start", "completed", "success"), ("triage", "in_progress", None))
        self.data[f"{R}/actions/runs/303/jobs?per_page=100"] = jobs_of(
            ("start", "completed", "success"), ("claim", "completed", "success"), ("plan", "queued", None))
        r = self.halt("set", "7")
        self.assertEqual(r.returncode, 0, r.stderr)
        cancels = [w["path"] for w in self.writes() if w["path"].endswith("/cancel")]
        self.assertEqual(cancels, [f"{R}/actions/runs/{n}/cancel" for n in (304, 303)])
        body, = self.comments()
        self.assertEqual(self.markers(body), [
            ("halt", {"label": "factory:pause"}),
            ("held", {"workflow": "factory-implement.yml", "item": 7, "run": 304}),
            ("held", {"workflow": "factory-plan.yml", "item": 7, "run": 303}),
            # Recorded apart: one that stops before its first commit leaves no record, and the lift starts it again.
            ("stopping", {"workflow": "factory-implement.yml", "item": 7, "run": 301})])
        self.assertIn("**`factory:pause`:** the factory has paused on this issue.", body)
        self.assertIn("Stopping at its next step, keeping its work, to carry on when it's lifted: "
                      "[`factory-implement.yml` for #7](https://github.com/o/r/actions/runs/301).", body)
        self.assertIn("Left to finish, since stopping it would leave things half done: "
                      "[`factory-triage.yml` for #7](https://github.com/o/r/actions/runs/302).", body)

    def test_stop_replaces_pause_and_cancels_what_was_stopping(self):
        self.data[f"{R}/issues/7"]["labels"] = [{"name": "factory:pause"}, {"name": "factory:stop"}]
        self.data[f"{R}/issues/45"]["labels"] = [{"name": "factory:pause"}]
        self.data[f"{R}/issues/7/comments?per_page=100"] = [app_comment(
            1, '<!-- factory-halt: {"v":1,"label":"factory:pause"} -->\n'
               '<!-- factory-held: {"v":1,"workflow":"factory-plan.yml","item":7,"run":303} -->\nPaused.')]
        self.data.update(runs_by_status([run(301, "factory-implement #7", "factory-implement.yml", "in_progress")]))
        self.data[f"{R}/actions/runs/301/jobs?per_page=100"] = jobs_of(("implement", "in_progress", None))
        r = self.halt("set", "7")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([w["path"] for w in self.writes() if w["method"] == "DELETE"],
                         [f"{R}/issues/7/labels/factory:pause", f"{R}/issues/45/labels/factory:pause"])
        self.assertEqual([w["path"] for w in self.writes() if w["path"].endswith("/cancel")],
                         [f"{R}/actions/runs/301/cancel"])
        body, = self.comments()
        # A halt marker under the new label, which keeps what the pause recorded (halt.py opened).
        self.assertEqual(self.markers(body), [
            ("halt", {"label": "factory:stop"}),
            ("held", {"workflow": "factory-implement.yml", "item": 7, "run": 301})])
        self.assertIn("It replaces `factory:pause`.", body)
        # Lifted later: what the pause held, what the stop cancelled, and a record posted under the pause all count.
        self.data[f"{R}/issues/7"]["labels"] = []
        self.data[f"{R}/issues/7/comments?per_page=100"] += [
            app_comment(2, record(45, "b" * 40) + "\nUnfinished, under the pause."),
            app_comment(3, body)]
        self.data[f"{R}/actions/runs/303"] = self.data[f"{R}/actions/runs/301"] = {"status": "completed"}
        r = self.halt("lift", "7")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([w["path"] for w in self.writes() if w["path"].endswith("/rerun")],
                         [f"{R}/actions/runs/303/rerun", f"{R}/actions/runs/301/rerun"])
        self.assertEqual([w["call"][-1] for w in self.writes() if "call" in w and "factory-conflicts.yml" not in w["call"]],
                         ["continue_pr=45"])
        self.assertIn("Lifted `factory:stop`.", self.comments()[0])

    def test_lift_carries_on_what_the_pause_left_unfinished(self):
        self.data[f"{R}/issues/7"]["labels"] = [{"name": "factory:ready-for-dispatch"}]
        self.data[f"{R}/issues/45"]["labels"] = [{"name": "factory:pause"}]
        self.data[f"{R}/issues/7/comments?per_page=100"] = [
            app_comment(1, record(45, "a" * 40) + "\nFrom before the halt: never carried on by its lift."),
            app_comment(2, '<!-- factory-halt: {"v":1,"label":"factory:pause"} -->\n'
                           '<!-- factory-held: {"v":1,"workflow":"factory-plan.yml","item":7,"run":303} -->\nPaused.'),
            app_comment(3, record(45, "b" * 40, plan=PLAN) + "\nUnfinished."),
            app_comment(4, record(46, "c" * 40, advisor="opus") + "\nUnfinished: a comparison run's."),
            app_comment(5, record(47, "d" * 40) + "\nSomeone else's.", 99, "User"),
            app_comment(6, record(48, "not a sha") + "\nMalformed.")]
        self.data[f"{R}/actions/runs/303"] = {"status": "completed"}
        r = self.halt("lift", "7")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([w["path"] for w in self.writes() if w["path"].endswith("/rerun")], [f"{R}/actions/runs/303/rerun"])
        dispatches = [w for w in self.writes() if "call" in w]
        # And the conflict sweep, for a resolve the halt held on the issue's PR (it tries nothing it tried already).
        self.assertEqual([w["call"] for w in dispatches], [
            ["workflow", "run", "factory-implement.yml", "--ref", "main", "-f", "issue_number=7", "-f", "continue_pr=45",
             "-f", f"plan={PLAN}"], ["workflow", "run", "factory-conflicts.yml", "--ref", "main"]])
        self.assertEqual({w["token"] for w in dispatches}, {"job"})
        self.assertIn(f"{R}/issues/45/labels/factory:pause", [w["path"] for w in self.writes() if w["method"] == "DELETE"])
        body, = self.comments()
        self.assertEqual(self.markers(body), [("lift", {})])
        self.assertIn("Lifted `factory:pause`. Re-ran `factory-plan.yml` for #7. Carrying on #45 from where it stopped. "
                      "Not carrying on #46: an advisor comparison's PR, which the factory no longer runs.", body)

    def test_lift_leaves_a_question_stop_for_cds_answer(self):
        # A run that asked CD something after committing work published it with an asked record: the lift doesn't
        # continue it, since only CD's answer to the question does (CD, 2026-12-22).
        self.data[f"{R}/issues/7"]["labels"] = [{"name": "factory:needs-input"}]
        self.data[f"{R}/issues/45"]["labels"] = [{"name": "factory:pause"}]
        self.data[f"{R}/issues/7/comments?per_page=100"] = [
            app_comment(1, '<!-- factory-halt: {"v":1,"label":"factory:pause"} -->\nPaused.'),
            app_comment(2, record(45, "b" * 40, plan=PLAN, asked=True) + "\nImplement stopped for your input.")]
        r = self.halt("lift", "7")
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = [w["call"] for w in self.writes() if "call" in w]
        self.assertFalse(any("factory-implement.yml" in c for c in calls), calls)
        self.assertIn(f"{R}/issues/45/labels/factory:pause", [w["path"] for w in self.writes() if w["method"] == "DELETE"])

    def test_lift_starts_again_a_run_the_pause_stopped_before_its_first_commit(self):
        self.data[f"{R}/issues/7"]["labels"] = []
        self.data[f"{R}/issues/45"]["labels"] = []
        stopping = lambda rid: f'<!-- factory-stopping: {{"v":1,"workflow":"factory-implement.yml","item":{rid - 300},"run":{rid}}} -->'  # noqa: E731
        self.data[f"{R}/issues/7/comments?per_page=100"] = [
            app_comment(1, '<!-- factory-halt: {"v":1,"label":"factory:pause"} -->\n'
                           + "\n".join(stopping(r) for r in (307, 308, 309, 310)) + "\nPaused."),
            # 308 stopped with work to keep: its record is carried on, and the run isn't started again.
            app_comment(2, markers.marker("unfinished", {"v": 1, "pr": 45, "head": "b" * 40, "run": 308, "left": "x"})
                           + "\nUnfinished.")]
        self.data[f"{R}/actions/runs/307"] = {"status": "completed", "conclusion": "failure"}   # nothing to keep
        self.data[f"{R}/actions/runs/308"] = {"status": "completed", "conclusion": "success"}
        self.data[f"{R}/actions/runs/309"] = {"status": "completed", "conclusion": "success"}   # finished anyway
        self.data[f"{R}/actions/runs/310"] = {"status": "in_progress", "conclusion": None}      # still stopping
        r = self.halt("lift", "7")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([w["path"] for w in self.writes() if w["path"].endswith("/rerun")], [f"{R}/actions/runs/307/rerun"])
        self.assertEqual([w["call"][-1] for w in self.writes() if "call" in w and "factory-conflicts.yml" not in w["call"]],
                         ["continue_pr=45"])


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class RunsReadTwice(unittest.TestCase):
    """GitHub lists runs one status at a time, so a run that moves between two statuses during a read is missing from
    it. The halt reads the list twice: a run missing from one read is found in the other, with the newer status. Then it
    reads the newest runs whatever their status, for one that moved during both."""

    def reads(self, *passes, newest=()):
        """Halt.runs() against gh answers per read: each pass maps a status to its runs; newest is the last read's."""
        answers = [p.get(s, []) for p in passes for s in (*halt.ACTIVE, *halt.WAITING)] + [list(newest)]
        calls = []

        def fake(*args, actions=False):
            calls.append(args)
            return answers[len(calls) - 1]
        original = halt.gh_json_lines
        halt.gh_json_lines = fake
        try:
            return halt.Halt("o/r", 7, APP).runs(), calls
        finally:
            halt.gh_json_lines = original

    def test_a_run_moving_from_its_start_job_to_its_agents_is_still_found(self):
        # First read: it was in progress when queued was read, and queued (its agent job waiting for a runner) by the
        # time in progress was read, so it's in neither list. The second read finds it.
        moving = run(101, "factory-implement #7", "factory-implement.yml", "queued")
        other = run(102, "factory-triage #7", "factory-triage.yml", "in_progress")
        found, calls = self.reads({"in_progress": [other]}, {"queued": [moving], "in_progress": [other]})
        self.assertEqual([r["id"] for r in found], [102, 101])
        self.assertEqual(len(calls), 2 * len((*halt.ACTIVE, *halt.WAITING)) + 1)

    def test_a_run_in_both_reads_is_listed_once_with_the_newer_status(self):
        found, _ = self.reads({"in_progress": [run(101, "factory-implement #7", "factory-implement.yml", "in_progress")]},
                              {"queued": [run(101, "factory-implement #7", "factory-implement.yml", "queued")]})
        self.assertEqual([(r["id"], r["status"]) for r in found], [(101, "queued")])

    def test_a_run_that_moves_during_both_reads_is_found_among_the_newest(self):
        # As a stop met it (2026-12): "Nothing was running", while a triage was publishing.
        moving = run(101, "factory-triage #7", "factory-triage.yml", "in_progress")
        found, calls = self.reads({}, {}, newest=[moving, run(100, "factory-triage #7", "factory-triage.yml", "completed")])
        self.assertEqual([(r["id"], r["status"]) for r in found], [(101, "in_progress")])
        # One page: every page would be the repository's whole history. The reads by status take them all.
        self.assertEqual([("--paginate" in c, "status=" in " ".join(c)) for c in calls], [(True, True)] * 10 + [(False, False)])

    def test_the_newest_read_brings_a_run_up_to_date(self):
        found, _ = self.reads({"queued": [run(101, "factory-implement #7", "factory-implement.yml", "queued")]}, {},
                              newest=[run(101, "factory-implement #7", "factory-implement.yml", "in_progress")])
        self.assertEqual([(r["id"], r["status"]) for r in found], [(101, "in_progress")])

    def test_a_run_that_finished_meanwhile_is_left_out(self):
        # A gate CD rejected while the halt was reading: nothing waits for CD's approval any more.
        gate = lambda status: run(105, "factory-gate #45", "factory-gate.yml", status)  # noqa: E731
        found, _ = self.reads({"waiting": [gate("waiting")]}, {"waiting": [gate("waiting")]}, newest=[gate("completed")])
        self.assertEqual(found, [])

    def test_a_set_holds_the_run_the_first_read_missed(self):
        # The case itself: implement's agent would run under the stop if the halt didn't see it.
        moving = run(101, "factory-implement #7", "factory-implement.yml", "queued")
        halt_ = halt.Halt("o/r", 7, APP)
        reads = iter([[], [moving]])
        halt_.runs = lambda: next(reads) + next(reads)
        halt_.prs = lambda: []
        self.assertEqual([r[0]["id"] for r in halt_.ours(halt.stages.load())], [101])


class Watcher(unittest.TestCase):
    """pause_watch.sh: the pause file is there while factory:pause is on the issue, and a failed read changes nothing."""

    def test_the_file_mirrors_the_label(self):
        import time
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "bin").mkdir()
            (root / "bin" / "gh").write_text(FAKE_GH)
            (root / "bin" / "gh").chmod(0o755)
            fixture, pause, seen = root / "fixture.json", root / "ws" / ".factory" / "pause", root / "seen"
            (root / "gh.log").write_text("")
            labels = lambda *names: fixture.write_text(json.dumps(  # noqa: E731
                {"repos/o/r/issues/7": {"labels": [{"name": n} for n in names]}}))

            def until(check):
                deadline = time.monotonic() + 10
                while not check():
                    self.assertLess(time.monotonic(), deadline, "the watcher didn't catch up")
                    time.sleep(0.05)

            labels("factory:ready-for-dispatch")
            env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "FAKE_GH_FIXTURE": str(fixture),
                   "FAKE_GH_LOG": str(root / "gh.log"), "GH_TOKEN": "job"}
            # Its own process group, so the cleanup below stops its gh, jq and sleep too: one left writing into tmp
            # fails the directory's removal.
            watcher = subprocess.Popen(["bash", str(FACTORY / "pause_watch.sh"), "o/r", "7", str(pause), str(seen), "0.1"],
                                       env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       start_new_session=True)
            try:
                time.sleep(0.5)
                self.assertFalse(pause.exists() or seen.exists())
                labels("factory:pause")
                until(pause.exists)
                self.assertTrue(seen.exists())
                labels()
                until(lambda: not pause.exists())
                self.assertTrue(seen.exists(), "seen stays: the pause was seen")
                labels("factory:pause")
                until(pause.exists)
                fixture.write_text("not json")  # a failed read leaves the file as it was
                time.sleep(0.5)
                self.assertTrue(pause.exists())
            finally:
                os.killpg(watcher.pid, signal.SIGKILL)
                watcher.wait()


class Registry(unittest.TestCase):
    def test_each_pause_job_watches_while_its_agent_works(self):
        import yaml
        registry = json.loads((FACTORY / "stages.json").read_text())["workflows"]
        for workflow, entry in registry.items():
            for job in entry.get("pause_jobs", []):
                with self.subTest(workflow=workflow, job=job):
                    self.assertIn(job, entry["agent_jobs"])
                    jobs = yaml.safe_load((FACTORY.parent / "workflows" / workflow).read_text())["jobs"]
                    names = [s.get("name") or s.get("uses", "") for s in jobs[job]["steps"]]
                    agent = next(i for i, s in enumerate(jobs[job]["steps"]) if "claude-code-action" in s.get("uses", ""))
                    self.assertLess(names.index("Watch for factory:pause"), agent)
                    self.assertEqual(names.index("Stop watching for factory:pause"), agent + 1)
                    self.assertEqual(jobs[job]["steps"][agent + 1]["if"], "always()")
                    self.assertIn("paused", jobs[job]["outputs"])
                    # The prompt tells the agent to look; the reports say a pause stopped it.
                    self.assertIn(".factory/pause", (FACTORY.parent / "workflows" / workflow).read_text())
                    for reporter in ("writer", "report-failure"):
                        self.assertIn("needs.implement.outputs.paused", json.dumps(jobs[reporter]))

    def test_agent_jobs_are_jobs(self):
        import yaml
        for workflow, entry in halt.stages.load()["workflows"].items():
            for job in entry.get("agent_jobs", []):
                with self.subTest(workflow=workflow, job=job):
                    self.assertIn(job, yaml.safe_load((FACTORY.parent / "workflows" / workflow).read_text())["jobs"])

    def test_the_halt_is_a_property(self):
        props = subprocess.run(["bash", str(FACTORY / "report.sh"), "properties"], capture_output=True, text=True,
                               check=True).stdout.split()
        for label in halt.HALTS:
            self.assertIn(label, props, "a state change would sweep it")
            self.assertIn(label, [name for name, _, _ in __import__("bootstrap").LABELS])


if __name__ == "__main__":
    unittest.main()
