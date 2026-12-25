"""smoke_wait.py and the `smoke` job in front of every stage (process/factory.md D2 rule 5; CD, 2026-12-22): a stage
starts only on factory files a smoke test has passed. What counts as passed, by the files and not the commit; the wait,
and the item's notice of it; the hand-over to a new run when the run's own workflow file has changed; and that the push
which starts factory-smoke is of the same files the wait compares."""

import datetime as dt
import fnmatch
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr

import yaml

FACTORY = pathlib.Path(__file__).resolve().parents[1]
REPO = FACTORY.parents[1]
WORKFLOWS = FACTORY.parent / "workflows"
sys.path.insert(0, str(FACTORY))

import markers  # noqa: E402
import reply_state  # noqa: E402
import smoke_wait as sw  # noqa: E402
import wait_notice  # noqa: E402

APP_ID = int(json.loads((FACTORY / "factory.json").read_text())["app"]["user_id"])
START = dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.timezone.utc)
STAGES = {"factory-triage.yml": "start", "factory-plan.yml": "start", "factory-implement.yml": "start",
          "factory-revise.yml": "gate", "factory-revise-doc.yml": "gate"}
IMPLEMENT, REVISE = ".github/workflows/factory-implement.yml", ".github/workflows/factory-revise.yml"
OLD, NEW = {IMPLEMENT: "a", ".github/factory/x.py": "1"}, {IMPLEMENT: "a", ".github/factory/x.py": "2"}
# What fixed the smoke test changed implement's and revise's workflow files too.
FIXED = {IMPLEMENT: "b", REVISE: "b", ".github/factory/x.py": "2"}


class Endless(Exception):
    """The wait went on for 100 hours: nothing here ends it but a cancel."""


def smoke(rid, sha, status="completed", conclusion="success"):
    return {"id": rid, "head_sha": sha, "status": status, "conclusion": conclusion if status == "completed" else None}


def stage_run(rid, workflow, title, status):
    return {"id": rid, "display_title": title, "path": f".github/workflows/{workflow}", "status": status,
            "created_at": "2026-12-22T12:00:00Z"}


class World(sw.GitHub):
    """GitHub as the wait sees it, moving with its clock: at(minutes) changes things before the look at that minute."""

    def __init__(self, files, smokes=(), runs=(), comments=(), labels=(), ref="factory/7-impl"):
        self.repo, self.app_id, self.default_branch = "o/r", APP_ID, "main"
        self.by_sha, self.main = files, "new"
        self.smoke_runs, self._runs, self.labels, self.ref = list(smokes), list(runs), set(labels), ref
        self.comments = [dict(c) for c in comments]
        self.started, self.later, self.now, self.broken, self.post_fails = [], [], START, False, False
        self.start_fails, self.waivers = False, []

    def at(self, minutes, change):
        self.later.append((START + dt.timedelta(minutes=minutes), change))

    def sleep(self, seconds):
        self.now += dt.timedelta(seconds=seconds)
        due = [c for t, c in self.later if t <= self.now]
        self.later = [(t, c) for t, c in self.later if t > self.now]
        for change in due:
            change()
        if (self.now - START).total_seconds() > 100 * 3600:
            raise Endless

    def head(self):
        if self.broken:
            raise sw.Failed("HTTP 502")
        return self.main

    def files(self, sha):
        if sha not in self.by_sha:
            raise sw.Failed("HTTP 404")
        return self.by_sha[sha]

    def newest(self, workflow):
        if workflow == sw.WAIVER and self.waivers is None:
            raise sw.Failed("HTTP 502")
        return sorted(self.smoke_runs if workflow == sw.SMOKE else self.waivers, key=lambda r: -r["id"])

    def runs(self):
        return self._runs

    def start(self, workflow, inputs):
        if self.start_fails:
            raise sw.Failed("HTTP 422")
        self.started.append((workflow, inputs))

    def issue(self, kind, n):
        import working
        return n if kind == "issue" else working.issue_of(self.ref)

    def halts(self, issue):
        return self.labels & {"factory:stop", "factory:pause"}

    def app_comments(self, n):
        return [c for c in self.comments if c["on"] == n]

    def comment(self, n, body):
        if self.post_fails:
            raise sw.Failed("HTTP 401")
        self.comments.append({"id": 900 + len(self.comments), "on": n, "body": body,
                              "user": {"id": APP_ID, "type": "Bot"},
                              "created_at": self.now.strftime("%Y-%m-%dT%H:%M:%SZ")})
        return self.comments[-1]["id"]

    def edit(self, cid, body):
        if self.post_fails:
            raise sw.Failed("HTTP 401")
        next(c for c in self.comments if c["id"] == cid)["body"] = body
        return cid


def env(workflow="factory-implement.yml", item="7", sha="new", run=50, **inputs):
    return {"ITEM": item, "RUN_ID": str(run), "RUN_URL": f"https://github.com/o/r/actions/runs/{run}",
            "INPUTS": json.dumps(inputs or {"issue_number": "7"}), "GITHUB_WORKFLOW_SHA": sha,
            "GITHUB_WORKFLOW_REF": f"o/r/.github/workflows/{workflow}@refs/heads/main"}


def states(world):
    return [markers.read(c, "queued", APP_ID)["state"] for c in world.comments]


class Case(unittest.TestCase):
    def wait(self, world, me=None):
        w = sw.Wait(world, sw.Me(me or env()), clock=lambda: world.now, sleep=world.sleep)
        self.log = io.StringIO()
        with redirect_stderr(self.log):
            return w.run()

    def minutes(self, world):
        return (world.now - START).total_seconds() / 60


class Verdict(unittest.TestCase):
    FILES = {"old": OLD, "new": NEW, "docs": NEW}

    def verdict(self, *runs, current=NEW):
        state, run = sw.verdict(sorted(runs, key=lambda r: -r["id"]), self.FILES.get, current)
        return state, run and run["id"]

    def test_the_files_decide_not_the_commit(self):
        self.assertEqual(self.verdict(smoke(1, "new")), ("passed", 1))
        # A later commit that changed no factory file is covered by it.
        self.assertEqual(self.verdict(smoke(1, "docs")), ("passed", 1))
        self.assertEqual(self.verdict(smoke(1, "old")), ("none", None))

    def test_running_and_red(self):
        self.assertEqual(self.verdict(smoke(2, "new", "in_progress"), smoke(1, "old")), ("running", 2))
        for status in sw.UNFINISHED:
            self.assertEqual(self.verdict(smoke(2, "new", status))[0], "running", status)
        for conclusion in ("failure", "timed_out", "startup_failure"):
            self.assertEqual(self.verdict(smoke(2, "new", conclusion=conclusion)), ("red", 2), conclusion)
        # A try by hand is running after a failure; and the newest failure is what a red one links.
        failed = smoke(2, "new", conclusion="failure")
        self.assertEqual(self.verdict(smoke(3, "new", "queued"), failed), ("running", 3))
        self.assertEqual(self.verdict(smoke(3, "new", conclusion="failure"), failed), ("red", 3))

    def test_one_that_passed_decides_whatever_came_after(self):
        self.assertEqual(self.verdict(smoke(3, "new", conclusion="failure"), smoke(2, "new")), ("passed", 2))
        self.assertEqual(self.verdict(smoke(3, "new", "in_progress"), smoke(2, "new")), ("passed", 2))

    def test_one_that_never_ran_or_cant_be_read_says_nothing(self):
        for conclusion in sw.NO_VERDICT:
            self.assertEqual(self.verdict(smoke(2, "new", conclusion=conclusion)), ("none", None), conclusion)
        self.assertEqual(self.verdict(smoke(2, "gone"), smoke(1, "new")), ("passed", 1))


class Waits(Case):
    def test_it_goes_at_once_when_passed(self):
        world = World({"new": NEW}, [smoke(1, "new")])
        self.assertEqual((self.wait(world), world.comments, world.started), ("go", [], []))

    def test_a_running_one_is_waited_for_and_said_once(self):
        world = World({"new": NEW}, [smoke(1, "new", "in_progress")])
        world.at(5, lambda: world.smoke_runs.__setitem__(0, smoke(1, "new")))
        self.assertEqual(self.wait(world), "go")
        self.assertEqual(self.minutes(world), 5)
        self.assertEqual(states(world), ["waiting"])
        body = world.comments[0]["body"]
        self.assertIn("[smoke test](https://github.com/o/r/actions/runs/1)", body)
        self.assertIn("this issue's [implementation run](https://github.com/o/r/actions/runs/50) starts by itself",
                      body)

    def test_a_red_one_holds_it_in_a_new_comment_until_a_fix_passes(self):
        world = World({"new": NEW, "fix": {**NEW, ".github/factory/x.py": "3"}}, [smoke(1, "new", "in_progress")])
        world.at(5, lambda: world.smoke_runs.__setitem__(0, smoke(1, "new", conclusion="failure")))

        def merged():
            self.assertEqual(states(world), ["over", "red"])
            red = world.comments[1]["body"]
            self.assertIn("**Held: the factory's [smoke test](https://github.com/o/r/actions/runs/1) failed.**", red)
            self.assertIn("run [the waiver](https://github.com/o/r/actions/workflows/factory-smoke-waiver.yml)", red)
            world.main = "fix"
            world.smoke_runs.append(smoke(2, "fix", "in_progress"))

        world.at(60, merged)
        world.at(66, lambda: world.smoke_runs.__setitem__(1, smoke(2, "fix")))
        # The run was started from the first commit, and the fix left implement's own file as it was: it goes on itself.
        self.assertEqual(self.wait(world), "go")
        self.assertEqual((states(world), world.started), (["over", "waiting"], []))
        self.assertTrue(66 <= self.minutes(world) <= 68)

    def test_a_failed_one_re_run_to_a_pass_lets_it_go(self):
        world = World({"new": NEW}, [smoke(1, "new", conclusion="failure")])
        world.at(10, lambda: world.smoke_runs.__setitem__(0, smoke(1, "new")))
        self.assertEqual(self.wait(world), "go")
        self.assertEqual(states(world), ["red"])

    def test_a_waiver_lets_a_held_start_go(self):
        world = World({"new": NEW}, [smoke(1, "new", conclusion="failure")])
        world.at(20, lambda: world.waivers.append(smoke(2, "new")))
        self.assertEqual((self.wait(world), world.started), ("go", []))

    def test_a_waiver_that_hasnt_passed_changes_nothing_said(self):
        world = World({"new": NEW}, [smoke(1, "new", conclusion="failure")])

        def still_red():
            self.assertEqual(states(world), ["red"])
            self.assertIn("(https://github.com/o/r/actions/runs/1) failed", world.comments[0]["body"])

        world.at(5, lambda: world.waivers.append(smoke(2, "new", "queued")))
        world.at(10, still_red)
        world.at(11, lambda: world.waivers.__setitem__(0, smoke(2, "new", conclusion="failure")))
        world.at(20, still_red)
        world.at(30, lambda: world.waivers.append(smoke(3, "new")))
        self.assertEqual(self.wait(world), "go")
        self.assertTrue(30 <= self.minutes(world) <= 33)

    def test_waivers_that_cant_be_read_end_no_wait(self):
        world = World({"new": NEW}, [smoke(1, "new", conclusion="failure")])
        world.waivers = None
        world.at(sw.UNREADABLE_MINUTES * 4, lambda: world.smoke_runs.append(smoke(2, "new")))
        self.assertEqual((self.wait(world), states(world)), ("go", ["red"]))

    def test_none_on_these_files_starts_one(self):
        world = World({"old": OLD, "new": NEW}, [smoke(1, "old")])
        real = world.start

        def start(workflow, inputs):
            real(workflow, inputs)
            world.smoke_runs.append(smoke(2, "new", "queued"))
            world.at(self.minutes(world) + 5, lambda: world.smoke_runs.__setitem__(1, smoke(2, "new")))

        world.start = start
        self.assertEqual(self.wait(world), "go")
        self.assertEqual(world.started, [("factory-smoke.yml", {})])

    def test_a_pushs_run_listed_a_moment_late_starts_no_second_one(self):
        world = World({"old": OLD, "new": NEW}, [smoke(1, "old")])
        world.at(2, lambda: world.smoke_runs.append(smoke(2, "new", "in_progress")))
        world.at(6, lambda: world.smoke_runs.__setitem__(1, smoke(2, "new")))
        self.assertEqual((self.wait(world), world.started), ("go", []))

    def test_nothing_is_posted_on_a_pr_that_isnt_the_factorys(self):
        world = World({"new": NEW}, [smoke(1, "new", conclusion="failure")], ref="someone/patch")
        self.assertEqual(self.wait(world, env("factory-revise.yml", "pr-40", pr="40")), "go")
        self.assertEqual(world.comments, [])

    def test_a_github_that_cant_be_read_is_read_again_then_given_up_on(self):
        world = World({"new": NEW}, [smoke(1, "new")])
        world.broken = True
        world.at(10, lambda: setattr(world, "broken", False))
        self.assertEqual(self.wait(world), "go")
        world = World({"new": NEW}, [smoke(1, "new")])
        world.broken = True
        with self.assertRaises(sw.GaveUp):
            self.wait(world)
        self.assertTrue(15 <= self.minutes(world) <= 18)


class HandsOver(Case):
    def fixed(self, **more):
        world = World({"new": NEW, "fix": FIXED}, [smoke(1, "new", conclusion="failure")], **more)
        world.at(30, lambda: (setattr(world, "main", "fix"), world.smoke_runs.append(smoke(2, "fix"))))
        return world

    def test_a_fix_to_its_own_workflow_file_starts_it_again_with_its_inputs(self):
        world = self.fixed()
        me = env(issue_number="7", plan="docs/p.md", claim="", reproduce="false")
        self.assertEqual(self.wait(world, me), "handed-over")
        self.assertEqual(world.started, [("factory-implement.yml", {"issue_number": "7", "plan": "docs/p.md",
                                                                   "claim": "", "reproduce": "false"})])

    def test_a_run_on_an_old_workflow_file_hands_over_though_it_never_waited(self):
        # A re-run keeps its first commit's file.
        world = World({"new": NEW, "fix": FIXED}, [smoke(2, "fix")])
        world.main = "fix"
        self.assertEqual((self.wait(world), world.comments), ("handed-over", []))
        self.assertEqual(len(world.started), 1)

    def test_never_over_a_run_that_waits_its_turn_behind_it(self):
        world = self.fixed(runs=[stage_run(50, "factory-implement.yml", "factory-implement #7", "in_progress"),
                                 stage_run(51, "factory-plan.yml", "factory-plan #7", "pending")])
        self.assertEqual((self.wait(world), world.started), ("go", []))
        self.assertIn("goes on with the workflow file it started with", self.log.getvalue())

    def test_one_that_cant_be_started_again_goes_on(self):
        world = self.fixed()
        world.start_fails = True
        self.assertEqual(self.wait(world), "go")

    def test_never_once_a_halt_arrives(self):
        # A revision CD's review asked for, started again, would lift the stop CD set after it.
        world = self.fixed()
        world.at(20, lambda: world.labels.add("factory:stop"))
        with self.assertRaises(Endless):  # it waits on, for the halt's listener to cancel it
            self.wait(world, env("factory-revise.yml", "pr-40", pr="40", requester="cd"))
        self.assertEqual(world.started, [])
        # Nor does it go on, with nothing of its own changed: its gate would lift the stop the same way.
        world = World({"new": NEW}, [smoke(1, "new", "in_progress")])
        world.at(5, lambda: (world.labels.add("factory:stop"), world.smoke_runs.__setitem__(0, smoke(1, "new"))))
        with self.assertRaises(Endless):
            self.wait(world, env("factory-revise.yml", "pr-40", pr="40", requester="cd"))
        # A stop that replaced the pause the review was written under is newer than the review too.
        world = World({"new": NEW}, [smoke(1, "new", "in_progress")], labels={"factory:pause"})
        world.at(5, lambda: (setattr(world, "labels", {"factory:stop"}),
                             world.smoke_runs.__setitem__(0, smoke(1, "new"))))
        with self.assertRaises(Endless):
            self.wait(world, env("factory-revise.yml", "pr-40", pr="40", requester="cd"))

    def test_a_halt_from_before_changes_nothing(self):
        world = World({"new": NEW, "fix": FIXED}, [smoke(2, "fix")], labels={"factory:stop"})
        world.main = "fix"
        self.assertEqual(self.wait(world), "handed-over")

    def test_a_long_wait_goes_on_in_a_new_run_and_in_the_same_notice(self):
        world = World({"new": NEW}, [smoke(1, "new", conclusion="failure")])
        self.assertEqual(self.wait(world), "handed-over")
        self.assertTrue(sw.HAND_OVER_MINUTES <= self.minutes(world) <= sw.HAND_OVER_MINUTES + 3)
        world.at(self.minutes(world) + 4, lambda: world.smoke_runs.__setitem__(0, smoke(1, "new")))
        self.assertEqual(self.wait(world, env(run=60)), "go")
        self.assertEqual(states(world), ["red"])
        self.assertIn("/actions/runs/60", world.comments[0]["body"])

    def test_it_gives_up_after_three_days_on_one_notice(self):
        world = World({"new": NEW}, [smoke(1, "new", conclusion="failure")])
        for run in range(50, 80):
            try:
                self.assertEqual(self.wait(world, env(run=run)), "handed-over")
            except sw.GaveUp:
                break
        self.assertTrue(sw.MAX_HOURS * 60 <= self.minutes(world) <= (sw.MAX_HOURS + 6) * 60)
        self.assertEqual(len(world.comments), 1)

    def test_a_failure_the_old_token_cant_say_is_said_by_the_next_run(self):
        world = World({"new": NEW}, [smoke(1, "new", "in_progress")])
        world.at(60, lambda: (setattr(world, "post_fails", True),
                              world.smoke_runs.__setitem__(0, smoke(1, "new", conclusion="failure"))))
        self.assertEqual(self.wait(world), "handed-over")
        self.assertTrue(60 <= self.minutes(world) <= 63)

    def test_a_hold_nobody_can_see_ends_in_a_failure(self):
        """An App key that never posts: no hand-over could post either, so none starts: the failure report says it."""
        world = World({"new": NEW}, [smoke(1, "new", conclusion="failure")])
        world.post_fails = True
        with self.assertRaises(sw.GaveUp):
            self.wait(world)
        self.assertTrue(sw.HAND_OVER_MINUTES <= self.minutes(world) <= sw.HAND_OVER_MINUTES + 3)
        self.assertEqual(world.started, [])

    def test_a_notice_that_cant_be_posted_never_ends_the_wait(self):
        world = World({"new": NEW}, [smoke(1, "new", "in_progress")])
        world.post_fails = True
        world.at(6, lambda: world.smoke_runs.__setitem__(0, smoke(1, "new")))
        self.assertEqual(self.wait(world), "go")


class Ends(Case):
    def test_each_end_is_said_in_the_open_notice(self):
        for how, words in (("go", "it passed, or was waived, and this issue's"), ("cancelled", "was cancelled"),
                           ("failed", "ended without one that passed")):
            with self.subTest(how=how):
                world = World({"new": NEW}, [smoke(1, "new", conclusion="failure")])
                world.at(10, lambda: world.smoke_runs.__setitem__(0, smoke(1, "new")))
                self.wait(world)
                sw.Notice(world, sw.Me(env()), world.now).end(how)
                self.assertEqual(states(world), ["over"])
                self.assertIn(words, world.comments[0]["body"])

    def test_a_hand_over_leaves_it_and_another_stages_stays(self):
        world = World({"new": NEW}, [smoke(1, "new", conclusion="failure")])
        world.at(10, lambda: world.smoke_runs.__setitem__(0, smoke(1, "new")))
        self.wait(world)
        sw.Notice(world, sw.Me(env()), world.now).end("handed-over")
        self.assertEqual(states(world), ["red"])
        self.assertIsNone(sw.Notice(world, sw.Me(env("factory-plan.yml")), world.now).id)

    def test_one_older_than_a_wait_can_be_is_never_taken_over(self):
        world = World({"new": NEW}, [smoke(1, "new", conclusion="failure")])
        world.at(10, lambda: world.smoke_runs.__setitem__(0, smoke(1, "new")))
        self.wait(world)
        later = world.now + dt.timedelta(hours=sw.MAX_HOURS + 7)
        self.assertIsNone(sw.Notice(world, sw.Me(env()), later).id)

    def test_the_reply_handler_reads_it_as_a_wait_only(self):
        world = World({"new": NEW}, [smoke(1, "new", conclusion="failure")])
        world.at(10, lambda: world.smoke_runs.__setitem__(0, smoke(1, "new")))
        self.wait(world)
        self.assertTrue(reply_state.only_a_wait(world.comments[0]))
        # wait_notice.py's own notices are told apart from it.
        found = markers.read(world.comments[0], "queued", APP_ID)
        self.assertEqual(wait_notice.key(found), ("smoke", 50))


class Words(unittest.TestCase):
    def test_each_run_in_cds_words(self):
        for workflow, item, inputs, want in (
                ("factory-triage.yml", "7", {}, "this issue's [triage run]"),
                ("factory-revise.yml", "pr-40", {"claim": ""}, "this PR's [revision]"),
                ("factory-revise.yml", "pr-40", {"claim": "88"}, "this PR's [run for your reply]"),
                ("factory-revise.yml", "pr-40", {"resolve": "true"}, "this PR's [resolve]"),
                ("factory-revise.yml", "pr-40", {"resolve": "false", "ci_run": "3"}, "this PR's [CI fix]")):
            with self.subTest(workflow=workflow, inputs=inputs):
                self.assertTrue(sw.Me(env(workflow, item, **inputs)).words().startswith(want))


# A gh that answers by the first of $FAKE's keys its arguments contain, one JSON value a line, and logs each call.
GH = """#!/usr/bin/env python3
import json, os, sys
args = " ".join(sys.argv[1:])
open(os.environ["LOG"], "a").write(json.dumps([args, os.environ.get("GH_TOKEN")]) + "\\n")
for key, lines in json.loads(os.environ["FAKE"]).items():
    if key in args:
        if lines is None:
            sys.stderr.write("HTTP 502"); sys.exit(1)
        print("\\n".join(json.dumps(x) for x in lines)); sys.exit(0)
sys.stderr.write("no answer for " + args); sys.exit(1)
"""


def blob(path, sha, mode="100644"):
    return {"path": path, "mode": mode, "sha": sha}


class Command(unittest.TestCase):
    """The script as the job runs it: its reads as gh calls, and its outputs."""

    ANSWERS = {"commits/main": [{"sha": "s1"}],
               "git/trees/s1:.github/factory?recursive=1": [blob("x.py", "1"), blob("tests/t.py", "9")],
               "git/trees/s1:.github/workflows": [blob("factory-implement.yml", "a"), blob("ci.yml", "8")],
               "workflows/factory-smoke.yml/runs": [smoke(1, "s1")], "workflows/factory-smoke-waiver.yml/runs": [],
               "issues/7/comments": []}

    def run_it(self, *args, answers=None, **more):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            (tmp / "gh").write_text(GH)
            (tmp / "gh").chmod(0o755)
            r = subprocess.run([sys.executable, "-I", str(FACTORY / "smoke_wait.py"), *args], capture_output=True,
                               text=True, env={**env(sha="s1"), "PATH": f"{tmp}:{os.environ['PATH']}",
                                               "GH_REPO": "o/r", "GH_TOKEN": "job", "DEFAULT_BRANCH": "main",
                                               "GITHUB_OUTPUT": str(tmp / "out"), "LOG": str(tmp / "log"),
                                               "FAKE": json.dumps({**self.ANSWERS, **(answers or {})}), **more})
            out, log = ((tmp / f).read_text() if (tmp / f).exists() else "" for f in ("out", "log"))
        return r, out, [json.loads(line) for line in log.splitlines()]

    def test_state(self):
        open_notice = {"id": 5, "created_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                       "user": {"id": APP_ID, "type": "Bot"}, "body": markers.marker("queued", {
                           "v": 1, "kind": "smoke", "workflow": "factory-implement.yml", "item": 7, "run": 49,
                           "smoke": 1, "state": "red"})}
        red = {"workflows/factory-smoke.yml/runs": [smoke(1, "s1", conclusion="failure")]}
        old = {"git/trees/s0:.github/factory?recursive=1": [], "git/trees/s0:.github/workflows": []}
        waivers = "workflows/factory-smoke-waiver.yml/runs"
        other = {"git/trees/s3:.github/factory?recursive=1": [blob("x.py", "0")], "git/trees/s3:.github/workflows": []}
        # The same content, no longer executable: another factory.
        mode = {"workflows/factory-smoke.yml/runs": [smoke(1, "s2")],
                "git/trees/s2:.github/factory?recursive=1": [blob("x.py", "1", "100755")],
                "git/trees/s2:.github/workflows": [blob("factory-implement.yml", "a")]}
        same = {**mode, "git/trees/s2:.github/factory?recursive=1": [blob("x.py", "1"), blob("README.md", "7")]}
        for name, answers, more, want in (
                ("passed", {}, {}, "go=true\n"),
                ("failed", red, {}, "wait=true\n"),
                ("failed, then waived", {**red, waivers: [smoke(2, "s1")]}, {}, "go=true\n"),
                ("waivers that can't be read", {**red, waivers: None}, {}, "wait=true\n"),
                ("passed, and waivers that can't be read", {waivers: None}, {}, "go=true\n"),
                ("a waiver of other files", {**red, **other, waivers: [smoke(2, "s3")]}, {}, "wait=true\n"),
                ("a waiver that hasn't passed", {**red, waivers: [smoke(3, "s1", "queued"), smoke(
                    2, "s1", conclusion="failure")]}, {}, "wait=true\n"),
                ("a file's mode", mode, {}, "wait=true\n"),
                ("another commit, the same files", same, {}, "go=true\n"),
                ("unreadable", {"commits/main": None}, {}, "wait=true\n"),
                ("an open notice", {"issues/7/comments": [open_notice]}, {}, "wait=true\n"),
                ("an old workflow file", old, {"GITHUB_WORKFLOW_SHA": "s0"}, "wait=true\n")):
            with self.subTest(name):
                r, out, _ = self.run_it("state", answers=answers, **more)
                self.assertEqual((r.returncode, out), (0, want), r.stderr)

    def test_wait_and_the_dispatch(self):
        r, out, _ = self.run_it("wait", answers={"api repos/o/r/issues/7 ": []})
        self.assertEqual((r.returncode, out), (0, "result=go\ngo=true\n"), r.stderr)
        old = {"git/trees/s0:.github/factory?recursive=1": [], "git/trees/s0:.github/workflows": [],
               "api repos/o/r/issues/7 ": [], "actions/runs?status=": [], "workflow run": []}
        r, out, log = self.run_it("wait", answers=old, GITHUB_WORKFLOW_SHA="s0",
                                  INPUTS=json.dumps({"issue_number": "7", "claim": "", "reproduce": "false"}))
        self.assertEqual((r.returncode, out), (0, "result=handed-over\n"), r.stderr)
        self.assertEqual(log[-1], ["workflow run factory-implement.yml --repo o/r --ref main -f issue_number=7 "
                                   "-f reproduce=false", "job"])

    def test_a_bad_call(self):
        for args in ((), ("ended",), ("ended", "maybe"), ("state", "x")):
            self.assertEqual(self.run_it(*args)[0].returncode, 2, args)


class Workflows(unittest.TestCase):
    def test_smokes_push_paths_are_the_live_files(self):
        """What starts a smoke test and what the wait compares are the same files, over every file there is."""
        trigger = yaml.safe_load((WORKFLOWS / "factory-smoke-trigger.yml").read_text())
        on = trigger[True]
        self.assertEqual((list(on), on["push"]["branches"]), (["push"], ["main"]))
        self.assertEqual(trigger["jobs"]["dispatch"]["steps"][0]["run"],
                         'gh workflow run factory-smoke.yml --ref "$DEFAULT_BRANCH"')

        def pushed(path):
            hit = False
            for pattern in on["push"]["paths"]:  # in order, the last that matches decides
                glob = pattern.lstrip("!").replace("**", "\0")
                deep = "\0" in glob or path.count("/") == glob.count("/")  # one * never crosses a /
                if deep and fnmatch.fnmatchcase(path, glob.replace("\0", "*")):
                    hit = not pattern.startswith("!")
            return hit

        listed = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True, check=True).stdout
        paths = [*listed.splitlines(), ".github/factory/triage-policy.md", ".github/factory/tests/a/b.py",
                 ".github/factory/README.md", ".github/workflows/ci.yml", ".github/workflows/factory-x.yml"]
        self.assertEqual([p for p in paths if pushed(p) != sw.live(p)], [])
        self.assertTrue(sw.live(".github/factory/triage-policy.md"), "triage reads it")

    def test_no_agent_runs_on_an_event_or_for_an_actor_its_action_refuses(self):
        """claude-code-action throws on any other event before its agent starts (its src/github/context.ts): a push's
        smoke run would always have failed."""
        takes = {"issues", "issue_comment", "pull_request", "pull_request_target", "pull_request_review",
                 "pull_request_review_comment", "workflow_dispatch", "repository_dispatch", "schedule", "workflow_run"}
        agents = {p.name: set(yaml.safe_load(p.read_text())[True]) for p in WORKFLOWS.glob("factory-*.yml")
                  if "uses: anthropics/claude-code-action@" in p.read_text()}
        self.assertIn("factory-smoke.yml", agents)
        # Nor for an actor it refuses: a workflow starts most of these as github-actions, smoke too since its trigger,
        # and CD's sessions start any of them, or post the reply that does, as the sessions App.
        import settings
        login = (settings.load().get("sessions") or {}).get("login", "")
        self.assertLessEqual({sw.SMOKE, *STAGES, "factory-reply.yml", "factory-improve.yml"}, set(agents))
        for workflow in agents:
            steps = [s for j in yaml.safe_load((WORKFLOWS / workflow).read_text())["jobs"].values() for s in j["steps"]
                     if str(s.get("uses", "")).startswith("anthropics/claude-code-action@")]
            self.assertTrue(steps, workflow)
            self.assertEqual({s["with"].get("allowed_bots") for s in steps}, {f"github-actions, {login}"}, workflow)
        self.assertEqual({w: on - takes for w, on in agents.items() if on - takes}, {})

    def test_the_waiver_is_run_by_hand_and_only_passes(self):
        waiver = yaml.safe_load((WORKFLOWS / sw.WAIVER).read_text())
        self.assertEqual((waiver[True], waiver["permissions"]), ({"workflow_dispatch": None}, {}))
        (job,) = waiver["jobs"].values()
        (step,) = job["steps"]
        # From another branch it would pass and let nothing go: the wait reads the default branch's runs.
        for ref, code in (("main", 0), ("feat/x", 1)):
            with tempfile.TemporaryDirectory() as tmp:
                r = subprocess.run(["bash", "-e", "-c", step["run"]], capture_output=True, text=True, env={
                    "PATH": os.environ["PATH"], "REF": ref, "DEFAULT_BRANCH": "main", "SHA": "s", "WHO": "cd",
                    "GITHUB_STEP_SUMMARY": f"{tmp}/summary"})
            self.assertEqual(r.returncode, code, ref)

    def test_smoke_tests_the_commit_it_was_started_with(self):
        """The wait credits a pass to the run's commit: every job checks that one out, and a re-run the same."""
        smoke_test = yaml.safe_load((WORKFLOWS / "factory-smoke.yml").read_text())
        default = "github.event.repository.default_branch"
        self.assertEqual(smoke_test["env"]["SMOKED"],
                         f"${{{{ github.ref_name == {default} && github.sha || {default} }}}}")
        refs = [s["with"].get("ref") for j in smoke_test["jobs"].values() for s in j["steps"]
                if str(s.get("uses", "")).startswith("actions/checkout@")]
        self.assertGreater(len(refs), 5)
        self.assertEqual(set(refs), {"${{ env.SMOKED }}"})

    def test_every_stage_waits_first(self):
        self.assertEqual(set(STAGES), set(wait_notice.TURNS))
        for workflow, first in STAGES.items():
            with self.subTest(workflow=workflow):
                jobs = yaml.safe_load((WORKFLOWS / workflow).read_text())["jobs"]
                self.assertEqual(list(jobs)[:2], ["smoke", first])
                job = jobs["smoke"]
                self.assertNotIn("needs", job)
                self.assertNotIn("if", job)
                self.assertEqual((jobs[first]["needs"], jobs[first]["if"]),
                                 ("smoke", "needs.smoke.outputs.go == 'true'"))
                self.assertEqual((job["runs-on"], job["environment"]), ("ubuntu-latest", "factory-writer"))
                self.assertEqual(job["permissions"], {"contents": "read", "issues": "read", "pull-requests": "read",
                                                      "actions": "write"})
                self.assertTrue(sw.HAND_OVER_MINUTES + 30 < job["timeout-minutes"] < 360)
                self.assertEqual(job["env"]["ITEM"],
                                 "pr-${{ inputs.pr }}" if first == "gate" else "${{ inputs.issue_number }}")
                # Everything but the read is skipped for a start that goes at once.
                waits = "steps.state.outputs.wait == 'true'"
                self.assertEqual([s.get("if") for s in job["steps"]],
                                 [None, None, waits, waits, "steps.wait.outputs.result == 'handed-over'",
                                  f"always() && {waits}", f"always() && {waits}"])
                # Its failure is reported, by its own words; and nothing else runs on it.
                report = jobs["report-failure"]
                self.assertIn("smoke", report["needs"])

    def test_a_failed_wait_is_reported_as_itself(self):
        """Each stage's failure report, run as it runs when the wait failed and every job after it was skipped."""
        for workflow, name, inputs in [*((w, "report-failure", {}) for w in STAGES),
                                       ("factory-revise.yml", "report-failure", {"RESOLVE": "true"}),
                                       ("factory-revise.yml", "report-failure", {"CI_RUN": "9"}),
                                       ("factory-implement.yml", "reproduce-failure", {})]:
            with self.subTest(workflow=workflow, job=name, inputs=inputs), tempfile.TemporaryDirectory() as tmp:
                tmp = pathlib.Path(tmp)
                (tmp / "gh").write_text(GH)
                (tmp / "gh").chmod(0o755)
                job = yaml.safe_load((WORKFLOWS / workflow).read_text())["jobs"][name]
                step = job["steps"][-1]
                self.assertIn("smoke", job["needs"])
                results = {k: "" for k in step["env"]}
                results |= {k: "skipped" for k, v in step["env"].items() if str(v).endswith(".result }}")}
                r = subprocess.run(["bash", "-e", "-c", step["run"]], capture_output=True, text=True, env={
                    "PATH": f"{tmp}:{os.environ['PATH']}", **results, **inputs, "SMOKE": "failure", "GH_REPO": "o/r",
                    "GH_TOKEN": "app", "ISSUE_NUMBER": "7", "PR": "40", "RUN_URL": "https://run", "GITHUB_RUN_ID": "9",
                    "LOG": str(tmp / "log"),
                    "FAKE": json.dumps({"issue comment": [], "issues/40/comments": [], "labels/factory:revise": []})})
                self.assertEqual(r.returncode, 0, r.stderr)
                said = [json.loads(line)[0] for line in (tmp / "log").read_text().splitlines()]
                # The label that asked for a revision goes, so it can ask again.
                labels = [s for s in said if "labels/factory:revise" in s]
                self.assertEqual(len(labels), int(workflow.startswith("factory-revise") and not inputs))
                # A CI fix's report first reads the PR's head, whose "fixing it" it undoes.
                looked = [s for s in said if s.startswith("api repos/o/r/pulls/40 --jq")]
                self.assertEqual(len(looked), int("CI_RUN" in inputs))
                said = [s for s in said if s not in labels + looked]
                self.assertEqual(len(said), 1, said)
                self.assertTrue(set(job["permissions"]) & {"issues", "pull-requests"}, "the fallback token may post")
                self.assertIn("didn't start ([run](https://run)): its wait for the factory's smoke test failed",
                              said[0])
                # Never "request changes again": a new revision leaves out the replies this one's claim took.
                self.assertIn("use **Re-run all jobs** there", said[0])
                # The reply handler starts a claim's failed run again once: a re-run then would do the work twice.
                self.assertIn("the factory may have started it again itself", said[0])

    def test_the_five_jobs_are_one(self):
        """The same job in each template, but for its item: a change to one is a change to all."""
        jobs = []
        for workflow in STAGES:
            job = yaml.safe_load((WORKFLOWS / workflow).read_text())["jobs"]["smoke"]
            job["env"].pop("ITEM")
            jobs.append(job)
        self.assertTrue(all(j == jobs[0] for j in jobs))


if __name__ == "__main__":
    unittest.main()
