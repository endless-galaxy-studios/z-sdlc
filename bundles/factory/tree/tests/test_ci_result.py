"""A finished code PR handed over ready once CI passes (process/factory.md D1; CD, 2026-12-16): the ready stop record
(unfinished.py), what ci_result.py decides from CI at the PR's head and how it routes a failure, the CI fix's comment and
result rules (implement_guard.py), and the workflows that carry it (factory-ci.yml, factory-revise.yml's CI fix,
implement's and revise's asks)."""

import base64
import json
import os
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import ci_result as ci  # noqa: E402
import implement_guard as guard  # noqa: E402
import markers  # noqa: E402
import unfinished  # noqa: E402

APP = 4242
HEAD, OLD = "a" * 40, "b" * 40
TEMPLATES = FACTORY / "templates"


def by_app(body, i=1, at="2026-12-16T10:00:00Z"):
    return {"id": i, "created_at": at, "body": body, "user": {"id": APP, "type": "Bot"}}


def stopped(pr, head, work="done", ready=False, i=1):
    return by_app(markers.marker("stopped", unfinished.stopped(pr, head, 9, work, ready)) + "\nStopped.", i,
                  f"2026-12-16T10:00:{i:02d}Z")


def ci_mark(head, action, i=1):
    return by_app(markers.marker("ci", {"v": 1, "head": head, "action": action, "run": 7}) + "\nCI.", i,
                  f"2026-12-16T11:00:{i:02d}Z")


class ReadyRecord(unittest.TestCase):
    def test_a_clean_finish_is_ready(self):
        clean = {"status": "done", "findings": [{"severity": "minor"}], "responses": [{"action": "done"}], "gate": ""}
        self.assertTrue(unfinished.result_ready(clean))
        for broken in ({**clean, "status": "escalated"}, {**clean, "findings": [{"severity": "major"}]},
                       {**clean, "responses": [{"action": "needs-your-call"}]}, {**clean, "gate": "G1"}, None):
            self.assertFalse(unfinished.result_ready(broken), broken)

    def test_ready_only_with_no_work_left(self):
        self.assertEqual(unfinished.stopped(3, HEAD, 9, "done", True)["ready"], True)
        self.assertNotIn("ready", unfinished.stopped(3, HEAD, 9, "execution", True))
        self.assertNotIn("ready", unfinished.stopped(3, HEAD, 9, "done", False))

    def test_the_newest_record_for_the_head_decides(self):
        self.assertTrue(unfinished.head_ready([stopped(3, HEAD, ready=True)], APP, 3, HEAD))
        # Another head's, another PR's, someone else's: not this head's.
        self.assertFalse(unfinished.head_ready([stopped(3, OLD, ready=True)], APP, 3, HEAD))
        self.assertFalse(unfinished.head_ready([stopped(4, HEAD, ready=True)], APP, 3, HEAD))
        person = {**stopped(3, HEAD, ready=True), "user": {"id": 1, "type": "User"}}
        self.assertFalse(unfinished.head_ready([person], APP, 3, HEAD))
        # A later record at the head that isn't ready wins.
        self.assertFalse(unfinished.head_ready([stopped(3, HEAD, ready=True, i=1), stopped(3, HEAD, i=2)], APP, 3, HEAD))
        # An unfinished-work record at the head after it: work is left.
        record = by_app(markers.marker("unfinished", {"v": 1, "pr": 3, "head": HEAD, "run": 9, "left": "x"}), 3,
                        "2026-12-16T10:00:09Z")
        self.assertFalse(unfinished.head_ready([stopped(3, HEAD, ready=True), record], APP, 3, HEAD))

    def test_the_cli_says_ready_for_a_clean_done(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "r.json"
            path.write_text(json.dumps({"status": "done", "findings": [], "gate": None}))
            out = subprocess.run([sys.executable, "-I", str(FACTORY / "unfinished.py"), "stopped", str(path), "3", HEAD,
                                  "9"], capture_output=True, text=True, check=True).stdout
            self.assertIn('"work":"done","ready":true', out)
            path.write_text(json.dumps({"status": "escalated", "findings": [{"severity": "major", "summary": "x"}]}))
            out = subprocess.run([sys.executable, "-I", str(FACTORY / "unfinished.py"), "stopped", str(path), "3", HEAD,
                                  "9"], capture_output=True, text=True, check=True).stdout
            self.assertNotIn("ready", out)


class Verdict(unittest.TestCase):
    def run_(self, name, status="completed", conclusion="success", started="2026-12-16T10:00:00Z", i=1):
        return {"id": i, "name": name, "status": status, "conclusion": conclusion, "started_at": started}

    def test_the_required_checks_decide(self):
        runs = [self.run_("test"), self.run_("lint", conclusion="failure")]
        self.assertEqual(ci.check_states({"test"}, runs, []), {"test": "pass"})
        self.assertEqual(ci.check_states(set(), runs, []), {"lint": "fail", "test": "pass"})

    def test_a_rerun_replaces_its_attempt(self):
        runs = [self.run_("test", conclusion="failure", i=1),
                self.run_("test", conclusion="success", started="2026-12-16T11:00:00Z", i=2)]
        self.assertEqual(ci.check_states({"test"}, runs, []), {"test": "pass"})

    def test_statuses_and_missing(self):
        statuses = [{"context": "ci/legacy", "state": "failure", "updated_at": "1"},
                    {"context": "ci/legacy", "state": "success", "updated_at": "2"}]
        self.assertEqual(ci.check_states({"ci/legacy", "e2e"}, [], statuses), {"ci/legacy": "pass", "e2e": "missing"})

    def test_the_verdict(self):
        self.assertEqual(ci.verdict({}), "none")
        self.assertEqual(ci.verdict({}, running=True), "pending")
        self.assertEqual(ci.verdict({"a": "pass", "b": "pending"}), "pending")
        self.assertEqual(ci.verdict({"a": "pass", "b": "fail"}, running=True), "pending")
        self.assertEqual(ci.verdict({"a": "pass", "b": "fail"}), "red")
        self.assertEqual(ci.verdict({"a": "pass"}), "green")
        # A check that never ran, once CI's run finished, waits; on a writer's dispatch CI may not have started.
        self.assertEqual(ci.verdict({"a": "pass", "b": "missing"}), "waiting")
        self.assertEqual(ci.verdict({"a": "skipped"}), "waiting")
        self.assertEqual(ci.verdict({"a": "missing"}, trigger="dispatch"), "pending")
        # An hour on, nothing running means it never started: the sweep's look says so, with no required check either.
        self.assertEqual(ci.verdict({"a": "missing"}, trigger="late"), "waiting")
        self.assertEqual(ci.verdict({}, trigger="late"), "waiting")
        self.assertEqual(ci.verdict({"a": "missing"}, running=True, trigger="late"), "pending")


class Route(unittest.TestCase):
    def test_green_marks_only_a_ready_draft(self):
        self.assertEqual(ci.decide("green", True, True, set(), 0, 2)[0], "ready")
        self.assertIsNone(ci.decide("green", False, True, set(), 0, 2)[0])
        self.assertIsNone(ci.decide("green", True, False, set(), 0, 2)[0])

    def test_red_on_a_head_the_factory_didnt_finish_is_reported_once(self):
        self.assertEqual(ci.decide("red", False, True, set(), 0, 2)[0], "report")
        self.assertIsNone(ci.decide("red", False, True, {"report"}, 0, 2)[0])

    def test_red_on_a_ready_head(self):
        self.assertEqual(ci.decide("red", True, True, set(), 0, 2, infra=True)[0], "rerun")
        # Re-run once: a second failure at the head goes on.
        self.assertEqual(ci.decide("red", True, True, {"rerun"}, 0, 2, infra=True)[0], "revise")
        self.assertEqual(ci.decide("red", True, True, set(), 0, 2, also_on_default=True)[0], "escalate")
        self.assertEqual(ci.decide("red", True, True, set(), 1, 2)[0], "revise")
        self.assertEqual(ci.decide("red", True, True, set(), 2, 2)[0], "escalate")
        # Acted on already at this head: nothing more.
        for done in ({"revise"}, {"escalate"}, {"report", "revise"}):
            self.assertIsNone(ci.decide("red", True, True, done, 0, 2)[0])
        # Reported while it waited on CD, then handed over (CD accepted its findings): acted on now.
        self.assertEqual(ci.decide("red", True, True, {"report"}, 0, 2)[0], "revise")
        self.assertEqual(ci.decide("red", True, True, {"report"}, 0, 2, infra=True)[0], "rerun")

    def test_waiting_is_said_once_on_a_ready_draft(self):
        self.assertEqual(ci.decide("waiting", True, True, set(), 0, 2)[0], "wait")
        self.assertIsNone(ci.decide("waiting", True, True, {"wait"}, 0, 2)[0])
        self.assertIsNone(ci.decide("pending", True, True, set(), 0, 2)[0])

    def test_what_counts_as_the_runner_or_the_network(self):
        self.assertTrue(ci.is_infra([{"conclusion": "cancelled"}]))
        self.assertTrue(ci.is_infra([{"conclusion": "failure", "log": "Error: The runner has received a shutdown signal"}]))
        self.assertTrue(ci.is_infra([{"conclusion": "failure", "log": "curl: (6) Could not resolve host: x"}]))
        self.assertFalse(ci.is_infra([{"conclusion": "failure", "log": "AssertionError: 1 != 2"}]))
        # Every failed job, not one of them.
        self.assertFalse(ci.is_infra([{"conclusion": "cancelled"}, {"conclusion": "failure", "log": "assert"}]))
        self.assertFalse(ci.is_infra([]))

    def test_the_markers_count_by_the_app_and_the_head(self):
        comments = [ci_mark(HEAD, "revise", 1), ci_mark(OLD, "revise", 2), ci_mark(HEAD, "rerun", 3),
                    {**ci_mark(HEAD, "revise", 4), "user": {"id": 1, "type": "User"}}]
        self.assertEqual(ci.ci_fixes(comments, APP), 2)
        self.assertEqual([m["action"] for m in ci.marks(comments, APP, HEAD)], ["revise", "rerun"])


class Report(unittest.TestCase):
    def test_the_log_is_scrubbed_and_fenced(self):
        log = "job\tstep\t2026-12-16T10:00:00.1Z \x1b[31mFAIL\x1b[0m ```\ntoken ghp_" + "A" * 30 + "\n" + "x" * 5000
        text = ci.scrub(log)
        self.assertNotIn("\x1b", text)
        self.assertNotIn("ghp_" + "A" * 30, text)
        self.assertLessEqual(len(text), ci.LOG_TAIL)
        body = ci.report(HEAD, [{"name": "test @me #12", "conclusion": "failure", "job": "unit", "step": "pytest",
                                 "url": "https://github.com/o/r/actions/runs/1/job/2", "log": "```\nboom"}],
                         {"test @me #12": "fail", "lint": "pass"})
        self.assertIn("1 of the 2 checks that decide failed", body)
        self.assertIn("@​me #​12", body)
        self.assertIn("````\n```\nboom\n````", body)

    def test_an_escalation_says_what_the_pr_waits_as(self):
        base = {"action": "escalate", "head": HEAD, "run": 7, "fixes": 0, "limit": 0, "escalate_why": "limit"}
        self.assertIn("stays a draft", ci.comment({**base, "draft": True}, "https://run"))
        # Marked ready for review on a green run, then red again (a re-run, a later check): not a draft.
        ready = ci.comment({**base, "draft": False}, "https://run")
        self.assertNotIn("draft", ready)
        self.assertIn("It waits for you to decide", ready)
        self.assertNotIn("draft", ci.stopped_comment({"status": "escalated", "reason": "r"}, HEAD, 7, "https://run"))
        many = [{"severity": "major", "location": "a", "summary": f"s{i}"} for i in range(13)]
        self.assertIn("- And 3 more, in the result", ci.stopped_comment({"status": "escalated", "findings": many}, HEAD, 7, "u"))

    def test_the_excerpt_ends_at_the_failed_step_not_the_post_steps(self):
        log = "\n".join([
            "shard\tRun web tests\t2026-12-17T10:00:00.1Z FAIL src/cards.test.ts > rejects a bad id",
            "shard\tRun web tests\t2026-12-17T10:00:00.2Z AssertionError: expected 400, got 200",
            "shard\tRun web tests\t2026-12-17T10:00:00.3Z ##[error]Process completed with exit code 1.",
            "shard\tPost Run actions/upload-artifact\t2026-12-17T10:00:01.0Z Uploaded 3 files",
            "shard\tPost Setup pnpm\t2026-12-17T10:00:02.0Z Pruning the store",
            "shard\tComplete job\t2026-12-17T10:00:03.0Z Post job cleanup."])
        cut = ci.to_the_error(log)
        self.assertTrue(cut.endswith("##[error]Process completed with exit code 1."))
        self.assertIn("expected 400, got 200", ci.scrub(cut))
        self.assertNotIn("Post job cleanup", cut)
        # No error line: the whole log, as before.
        self.assertEqual(ci.to_the_error("just\nlines"), "just\nlines")
        self.assertEqual(ci.to_the_error(""), "")

    def test_each_comment_opens_with_its_marker(self):
        for action in ("ready", "wait", "report", "rerun", "revise", "escalate"):
            decision = {"action": action, "head": HEAD, "run": 7, "fixes": 1, "limit": 2, "report": "**CI failed.**",
                        "escalate_why": "limit", "states": {"e2e": "missing"}}
            body = ci.comment(decision, "https://run")
            self.assertEqual(markers.read(by_app(body), "ci", APP), {"v": 1, "head": HEAD, "action": action, "run": 7})
            self.assertTrue(body.endswith("<sub>factory ci · [run](https://run)</sub>\n"))
        self.assertIn("CI fix 2 of 2", ci.comment({"action": "revise", "head": HEAD, "run": 7, "fixes": 1, "limit": 2},
                                                  "https://run"))
        self.assertIn("`e2e`", ci.comment({"action": "wait", "head": HEAD, "run": 7, "states": {"e2e": "missing"}},
                                          "https://run"))


class FakeGitHub:
    repo = "o/r"

    def __init__(self, head=HEAD, draft=True, ready=True, checks=None, default_checks=(), pr_comments=(),
                 running=False):
        self.head, self.draft = head, draft
        self.issue = [stopped(5, HEAD, ready=ready)]
        self.pr_comments = list(pr_comments)
        self.checks = checks if checks is not None else [{"id": 1, "name": "test", "status": "completed",
                                                          "conclusion": "success", "started_at": "1"}]
        self.default_checks, self.is_running = list(default_checks), running

    def pr(self, n):
        return {"number": n, "state": "open", "draft": self.draft, "node_id": "N", "base": "main", "user": APP,
                "head": {"sha": self.head, "ref": "factory/7-impl", "repo": "o/r"}}

    def open_pr_for(self, branch):
        return 5

    def comments(self, n):
        return self.issue if n == 7 else self.pr_comments

    def required(self, branch):
        return {"test"}

    def check_runs(self, ref):
        return self.default_checks if ref == "main" else self.checks

    def statuses(self, ref):
        return []

    def running(self, sha):
        return self.is_running

    def cancelled(self, sha):
        return getattr(self, "cancelled_runs", set())

    def failure(self, run):
        return {"name": run["name"], "conclusion": run["conclusion"], "run": 11, "job": run["name"], "step": "pytest",
                "log": getattr(self, "logs", {}).get(run["name"], getattr(self, "log", "AssertionError")),
                "workflow": run.get("workflow", "ci")}


def failed(conclusion="failure"):
    return [{"id": 1, "name": "test", "status": "completed", "conclusion": conclusion, "started_at": "1"}]


class Look(unittest.TestCase):
    def look(self, gh, trigger="run", branch="factory/7-impl", pr=""):
        return ci.look(gh, pr, trigger, branch, "main", 77, APP, 2)

    def test_green_on_a_ready_draft(self):
        d = self.look(FakeGitHub())
        self.assertEqual((d["action"], d["verdict"], d["pr"], d["issue"], d["head"]), ("ready", "green", 5, 7, HEAD))

    def test_a_ready_record_for_an_older_head_is_not_this_ones(self):
        gh = FakeGitHub(head=OLD)
        self.assertIsNone(self.look(gh)["action"])

    def test_red_routes(self):
        d = self.look(FakeGitHub(checks=failed()))
        self.assertEqual(d["action"], "revise")
        self.assertIn("**CI failed on", d["report"])
        self.assertEqual(d["failures"][0]["run"], 11)
        self.assertEqual(self.look(FakeGitHub(checks=failed("cancelled")))["action"], "rerun")
        self.assertEqual(self.look(FakeGitHub(checks=failed(), default_checks=failed()))["action"], "escalate")
        spent = [ci_mark(OLD, "revise", 1), ci_mark("c" * 40, "revise", 2)]
        d = self.look(FakeGitHub(checks=failed(), pr_comments=spent))
        self.assertEqual((d["action"], d["escalate_why"]), ("escalate", "limit"))
        self.assertEqual(self.look(FakeGitHub(checks=failed(), ready=False))["action"], "report")

    def test_the_jobs_that_failed_beside_an_aggregate_check_come_first(self):
        # The one required check aggregates the others: its log says only that another job failed.
        checks = failed() + [
            {"id": 2, "name": "api tests", "status": "completed", "conclusion": "failure", "started_at": "0"},
            {"id": 3, "name": "web build", "status": "completed", "conclusion": "cancelled", "started_at": "0"},
            {"id": 4, "name": "advance", "status": "completed", "conclusion": "failure", "started_at": "0",
             "workflow": "factory-advance"},
            {"id": 5, "name": "lint", "status": "completed", "conclusion": "success", "started_at": "0"}]
        d = self.look(FakeGitHub(checks=checks))
        self.assertEqual([f["name"] for f in d["failures"]], ["api tests", "test"])
        self.assertIn("api tests", d["report"])
        # A job cancelled beside a failure isn't read as the runner's failure.
        self.assertEqual(d["action"], "revise")

    def test_a_runner_failure_beside_an_aggregate_check_is_re_run(self):
        # The aggregate runs under always(), so it fails after another job's runner did, and its log says only false.
        lost = {"id": 2, "name": "api tests", "status": "completed", "conclusion": "failure", "started_at": "0"}
        gh = FakeGitHub(checks=failed() + [lost])
        gh.logs = {"api tests": "##[error]The runner has received a shutdown signal.", "test": "false"}
        self.assertEqual(self.look(gh)["action"], "rerun")
        # A whole run cancelled: every job cancelled, and the aggregate failed after them.
        gh = FakeGitHub(checks=failed() + [{**lost, "conclusion": "cancelled"}])
        gh.logs = {"test": "false"}
        d = self.look(gh)
        self.assertEqual((d["action"], [f["name"] for f in d["failures"]]), ("rerun", ["api tests", "test"]))
        # Aggregates nest: a job that checks its shards fails after one lost its runner, under always(), beside the
        # required check. One lost runner is enough.
        shard = {**lost, "id": 3, "name": "web shard 2"}
        gh = FakeGitHub(checks=failed() + [shard, {**lost, "id": 4, "name": "web tests", "started_at": "1"}])
        gh.logs = {"web shard 2": "lost communication with the server", "web tests": "SHARD_RESULT: failure",
                   "test": "false"}
        self.assertEqual(self.look(gh)["action"], "rerun")
        # A run cancelled from outside, with nested aggregates: the shards cancelled, the job that checks them failed.
        gh = FakeGitHub(checks=failed() + [{**shard, "conclusion": "cancelled"},
                                           {**lost, "id": 4, "name": "web tests", "started_at": "1"}])
        gh.logs, gh.cancelled_runs = {"web tests": "web-test-shard result: cancelled", "test": "false"}, {11}
        self.assertEqual(self.look(gh)["action"], "rerun")
        # The same jobs in a run that wasn't cancelled: a real failure, fixed.
        gh.cancelled_runs = set()
        self.assertEqual(self.look(gh)["action"], "revise")
        # A real failure beside a lost runner gets the one re-run first (decide() then fixes it if it stays).
        gh = FakeGitHub(checks=failed() + [lost, {**lost, "id": 3, "name": "web build"}])
        gh.logs = {"api tests": "The runner has received a shutdown signal", "web build": "TypeError", "test": "false"}
        self.assertEqual(self.look(gh)["action"], "rerun")
        # A real failure with no runner lost is acted on, not re-run.
        gh = FakeGitHub(checks=failed() + [{**lost, "id": 3, "name": "web build"}])
        gh.logs = {"web build": "TypeError", "test": "false"}
        self.assertEqual(self.look(gh)["action"], "revise")
        # A deciding check that lost its own runner, with no other job failed, is re-run as before.
        gh = FakeGitHub(checks=failed())
        gh.logs = {"test": "lost communication with the server"}
        self.assertEqual(self.look(gh)["action"], "rerun")

    def test_a_red_head_reported_while_it_waited_is_fixed_once_cd_accepts_it(self):
        # Implement stopped with open findings, so CI's failure was only reported; CD then accepted the findings, and
        # the reply handler asked factory-ci to read CI on the head again.
        gh = FakeGitHub(checks=failed(), pr_comments=[ci_mark(HEAD, "report")])
        self.assertEqual(self.look(gh, trigger="dispatch", branch="", pr="5")["action"], "revise")

    def test_not_a_factory_code_pr_or_still_running(self):
        self.assertIsNone(self.look(FakeGitHub(), branch="feature/x")["action"])
        self.assertIsNone(self.look(FakeGitHub(), branch="factory/7-plan")["action"])
        self.assertIsNone(self.look(FakeGitHub(running=True))["action"])
        # A writer's dispatch names its PR.
        self.assertEqual(self.look(FakeGitHub(), trigger="dispatch", branch="", pr="5")["action"], "ready")


class Undone(unittest.TestCase):
    """A CI fix that was held or failed leaves no "fixing it" behind: CI red on that head again is acted on again."""

    def marks(self, *actions):
        return [{**ci_mark(HEAD, a), "id": i, "created_at": f"2026-12-16T10:0{i}:00Z"} for i, a in enumerate(actions)]

    def test_only_a_fix_that_never_happened_is_undone(self):
        for actions, done, fixes in ((("revise",), {"revise"}, 1), (("revise", "held"), set(), 0),
                                     (("revise", "failed"), set(), 1), (("rerun", "revise", "failed"), {"rerun"}, 1),
                                     (("revise", "failed", "revise"), {"revise"}, 2),
                                     (("revise", "escalate"), {"revise", "escalate"}, 1)):
            with self.subTest(actions):
                comments = self.marks(*actions)
                self.assertEqual(ci.acted(ci.marks(comments, APP, HEAD)), done)
                self.assertEqual(ci.ci_fixes(comments, APP), fixes)
        # The limit still ends it: failed fixes count.
        self.assertEqual(ci.decide("red", True, True, set(), 2, 2)[0], "escalate")
        self.assertEqual(ci.decide("red", True, True, set(), 1, 2)[0], "revise")

    def test_the_retry_is_dispatched_not_only_decided(self):
        # post() read the raw markers and refused what look() had decided.
        decision = {"action": "revise", "pr": 5, "issue": 7, "head": HEAD, "run": 77}
        for actions, starts in ((("revise", "failed"), True), (("revise", "held"), True), (("revise",), False)):
            with self.subTest(actions), mock.patch.object(ci, "gh") as fake_gh, mock.patch.object(ci.subprocess, "run") as fake_run:
                # Not halted (halt.py exits 1), then the comment posts.
                fake_run.side_effect = [subprocess.CompletedProcess([], code, "", "") for code in (1, 0)]
                ci.post(FakeGitHub(pr_comments=self.marks(*actions)), decision, APP, "https://run", "main")
                self.assertEqual(any(c.args[0][:3] == ["workflow", "run", "factory-revise.yml"] for c in fake_gh.call_args_list), starts)

    def test_the_run_that_didnt_fix_it_says_so_with_its_marker(self):
        gate = (FACTORY / "revise_gate.sh").read_text()
        self.assertIn('factory-ci: {\\"v\\":1,\\"head\\":\\"$sha\\",\\"action\\":\\"held\\",\\"run\\":$GITHUB_RUN_ID} -->', gate)
        failure = (FACTORY / "templates" / "factory-revise.yml").read_text()
        self.assertIn('factory-ci: {"v":1,"head":"%s","action":"failed","run":%s} -->', failure)


class Post(unittest.TestCase):
    def test_a_pr_that_moved_or_was_acted_on_gets_nothing(self):
        decision = {"action": "ready", "pr": 5, "issue": 7, "head": HEAD, "run": 77}
        with mock.patch.object(ci, "gh") as fake_gh, mock.patch.object(ci.subprocess, "run") as fake_run:
            self.assertIn("moved", ci.post(FakeGitHub(head=OLD), decision, APP, "https://run", "main"))
            self.assertIn("already", ci.post(FakeGitHub(pr_comments=[ci_mark(HEAD, "ready")]), decision, APP,
                                             "https://run", "main"))
            fake_gh.assert_not_called()
            fake_run.assert_not_called()

    def test_a_halted_issue_gets_nothing(self):
        decision = {"action": "revise", "pr": 5, "issue": 7, "head": HEAD, "run": 77}
        with mock.patch.object(ci, "gh") as fake_gh, mock.patch.object(ci.subprocess, "run") as fake_run:
            fake_run.return_value = subprocess.CompletedProcess([], 0, "factory:pause\n", "")
            self.assertIn("halted", ci.post(FakeGitHub(), decision, APP, "https://run", "main"))
            fake_gh.assert_not_called()

    def test_a_ci_fix_is_dispatched_with_its_run_and_head(self):
        decision = {"action": "revise", "pr": 5, "issue": 7, "head": HEAD, "run": 77, "fixes": 0, "limit": 2}
        with mock.patch.object(ci, "gh") as fake_gh, mock.patch.object(ci.subprocess, "run") as fake_run:
            fake_run.side_effect = [subprocess.CompletedProcess([], 1, "", ""), subprocess.CompletedProcess([], 0, "", "")]
            ci.post(FakeGitHub(), decision, APP, "https://run", "main")
        args = fake_gh.call_args_list[0][0][0]
        self.assertEqual(args[:4], ["workflow", "run", "factory-revise.yml", "--ref"])
        for want in ("pr=5", "requester=factory-ci", "ci_run=77", f"ci_head={HEAD}"):
            self.assertIn(want, args)
        body = fake_run.call_args_list[-1].kwargs["input"]
        self.assertEqual(markers.read(by_app(body), "ci", APP)["action"], "revise")


class Guard(unittest.TestCase):
    RESULT = {"status": "done", "summary": "Fixed the failing test.", "responses": [], "gate": "", "resolve": [],
              "verification": [], "findings": [], "follow_ups": [],
              "orchestrator": {"review_rounds": 1, "agents": []}}

    def test_a_ci_fix_publishes_only_done_and_answers_no_request(self):
        guard.check_ci_result(self.RESULT)
        for bad in ({"status": "escalated"}, {"responses": [{"request": "x", "action": "done", "note": ""}]},
                    {"gate": "G1"}, {"summary": " "}, {"findings": [{"severity": "major", "location": "a",
                                                                       "summary": "b"}]}):
            with self.assertRaises(guard.Refused, msg=bad):
                guard.check_ci_result({**self.RESULT, **bad})

    def test_its_comment_opens_with_a_ci_marker_and_counts_no_revision(self):
        fix = {"run": 77, "head": HEAD, "failed": ["test"]}
        body = guard.revise_comment(self.RESULT, 0, 0, "https://run", ["a.py"], head="c" * 40, ci=fix)
        self.assertTrue(body.startswith(markers.marker("ci", {"v": 1, "head": HEAD, "action": "fixed", "run": 77})))
        self.assertNotIn("factory-revise:", body)
        self.assertIn("\n\n## CI fix\n\nFixed the failing test", body)
        self.assertIn("a CI fix: request changes for a revision of your own</sub>", body)
        self.assertIn("### What CI failed", body)

    def test_ci_fix_reads_the_workflows_facts(self):
        report = base64.b64encode(json.dumps({"states": {"test": "fail", "lint": "pass"}}).encode()).decode()
        with mock.patch.dict(os.environ, {"CI_RUN": "77", "CI_HEAD": HEAD, "CI_REPORT": report}):
            self.assertEqual(guard.ci_fix(), {"run": 77, "head": HEAD, "failed": ["test"]})
        with mock.patch.dict(os.environ, {"CI_RUN": "77", "CI_HEAD": "x", "CI_REPORT": report}):
            with self.assertRaises(guard.Refused):
                guard.ci_fix()
        with mock.patch.dict(os.environ, {"CI_RUN": ""}):
            self.assertIsNone(guard.ci_fix())

    def test_a_resolve_keeps_ready_only_from_a_ready_head(self):
        result = {"status": "done", "findings": [], "responses": [], "gate": ""}
        for base_ready, want in (("yes", True), ("no", False)):
            with mock.patch.dict(os.environ, {"STOPPED_PR": "5", "STOPPED_BASE": "done", "STOPPED_BASE_READY": base_ready,
                                              "GITHUB_RUN_ID": "9", "NEXT_GATE": ""}):
                line = guard.stopped_marker(result, HEAD, resolve=True)
                self.assertEqual(markers.find(line, "stopped").get("ready", False), want)
                # A revision's or a CI fix's own clean finish is ready whatever its base was.
                self.assertTrue(markers.find(guard.stopped_marker(result, HEAD), "stopped")["ready"])


class Workflows(unittest.TestCase):
    """The workflows' shape: what tests the policy doesn't hold."""

    @classmethod
    def setUpClass(cls):
        import yaml
        cls.yaml = yaml

    def load(self, name):
        # The rendered workflow, beside the factory directory.
        return self.yaml.safe_load((FACTORY.parent / "workflows" / name).read_text())

    def test_a_run_that_skips_itself_never_replaces_a_waiting_one(self):
        # GitHub keeps one waiting run per group, and a skipped one counts: a factory workflow's completion waits apart.
        group = self.load("factory-ci.yml")["concurrency"]["group"]
        self.assertIn("startsWith(github.event.workflow_run.name, 'factory-') && github.run_id || "
                      "github.event.workflow_run.head_branch", group)
        self.assertLess(group.index("inputs.pr"), group.index("startsWith"))

    def test_factory_ci_reads_without_writing_and_skips_the_factorys_own_runs(self):
        wf = self.load("factory-ci.yml")
        on = wf.get("on") or wf.get(True)
        self.assertEqual(on["workflow_run"]["branches"], ["factory/**"])
        self.assertEqual(on["workflow_run"]["types"], ["completed"])
        look = wf["jobs"]["look"]
        self.assertIn("!startsWith(github.event.workflow_run.name, 'factory-')", look["if"])
        self.assertEqual(look["runs-on"], "ubuntu-latest")
        self.assertTrue(all(v == "read" for v in look["permissions"].values()), look["permissions"])
        self.assertNotIn("secrets.", json.dumps(look))
        act = wf["jobs"]["act"]
        self.assertEqual((act["needs"], act["if"]), ("look", "needs.look.outputs.action != ''"))
        ready = next(s for s in act["steps"] if s.get("id") == "ready")
        self.assertEqual(ready["if"], "needs.look.outputs.action == 'ready'")
        self.assertNotIn("claude", json.dumps(wf))

    def test_the_ci_fix_in_factory_revise(self):
        wf = self.load("factory-revise.yml")
        on = wf.get("on") or wf.get(True)
        self.assertEqual(set(on["workflow_dispatch"]["inputs"]) >= {"ci_run", "ci_head"}, True)
        gate = wf["jobs"]["gate"]
        step = next(s for s in gate["steps"] if s.get("id") == "gate")
        self.assertIn("inputs.ci_run && 'ci'", step["run"])
        read = next(s for s in gate["steps"] if s.get("id") == "ci")
        self.assertIn(".github/workflows/factory-ci.yml", read["run"])
        writer = wf["jobs"]["writer"]
        limit = next(s for s in writer["steps"] if s.get("name") == "Mark the revision limit")
        self.assertIn("inputs.ci_run == ''", limit["if"])
        ask = next(s for s in writer["steps"] if s.get("name") == "Ask for CI's read of the head")
        self.assertIn("factory-ci.yml", ask["run"])
        self.assertEqual(writer["permissions"]["actions"], "write")

    def test_implement_asks_for_cis_read_of_a_head_it_finished_clean(self):
        text = (FACTORY.parent / "workflows" / "factory-implement.yml").read_text()
        self.assertIn("gh workflow run factory-ci.yml --ref \"$DEFAULT_BRANCH\" -f pr=\"$pr_number\"", text)
        self.assertIn("[[ $stopped == *'\"ready\":true'* ]]", text)


if __name__ == "__main__":
    unittest.main()
