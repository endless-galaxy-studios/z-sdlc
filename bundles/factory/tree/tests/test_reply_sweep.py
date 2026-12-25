"""reply_sweep.py: the reply handler's hourly sweep. An item whose replies wait with no run coming gets the handler;
a claim that started nothing, or whose run failed, is released once (never one older than the runs it can see); a
classifier queued too long gets one notice that the replies runner isn't taking work."""

import datetime as dt
import pathlib
import sys
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import markers  # noqa: E402
import reply_sweep as rsw  # noqa: E402

NOW = dt.datetime(2026, 12, 14, 12, 0, tzinfo=dt.timezone.utc)


def ago(minutes):
    return (NOW - dt.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def claim(cid, minutes, action="continue", released=False, again=False):
    return {"id": cid, "created_at": ago(minutes), "action": action, "released": released, "again": again,
            "replies": [("comment", cid + 1)]}


def read(pending=1, working=False, claims=()):
    return {"item": {"key": "7", "issue": 7}, "cutoff": ago(600), "claims": list(claims),
            "pending": [{"kind": "comment", "id": 10 + i} for i in range(pending)],
            "state": {"working": [{"workflow": "factory-plan.yml", "run": 1}] if working else []}}


class Rules(unittest.TestCase):
    def test_due(self):
        self.assertTrue(rsw.due(read()))
        self.assertFalse(rsw.due(read(pending=0)))
        self.assertFalse(rsw.due(read(working=True)))
        self.assertFalse(rsw.due({"item": None}))

    def test_a_claim_that_started_nothing_is_released(self):
        self.assertEqual(rsw.to_release([claim(100, 20)], {}, NOW), [(100, "stranded")])
        # Too young: act may still be dispatching.
        self.assertEqual(rsw.to_release([claim(100, 5)], {}, NOW), [])
        # Too old: its run may have dropped off the runs the sweep can see.
        self.assertEqual(rsw.to_release([claim(100, 49 * 60)], {}, NOW), [])
        # A run no runner took is cancelled after 24 hours queued, and only then can its claim be released.
        queued = {100: [{"status": "completed", "conclusion": "cancelled"}]}
        self.assertEqual(rsw.to_release([claim(100, 25 * 60)], queued, NOW), [(100, "its run failed")])
        # Released already, or an answer (which starts no run).
        self.assertEqual(rsw.to_release([claim(100, 20, released=True), claim(102, 20, action="answer")], {}, NOW),
                         [])

    def test_a_carry_on_claim_is_checked_by_what_it_dispatched(self):
        carry = {**claim(100, 30, action="carry-on"), "dispatches": {"workflow": "factory-implement.yml", "item": 7}}
        self.assertEqual(rsw.to_release([carry], {}, NOW), [(100, "stranded")])
        self.assertEqual(rsw.to_release([carry], {100: [{"status": "completed", "conclusion": "failure"}]}, NOW),
                         [(100, "its run failed")])
        # A gate run fails when CD rejects it: the request was made, so it's never replayed.
        gate = {**carry, "dispatches": {"workflow": "factory-gate.yml", "item": 40}}
        self.assertEqual(rsw.to_release([gate], {100: [{"status": "completed", "conclusion": "failure"}]}, NOW), [])
        # One that dispatched nothing (marked ready, explained a merge) is never checked.
        self.assertEqual(rsw.to_release([claim(101, 30, action="carry-on")], {}, NOW), [])

    def test_dispatched_finds_the_items_run_after_the_claim(self):
        runs = [{"display_title": "factory-implement #7", "status": "in_progress", "conclusion": None,
                 "created_at": ago(10)},
                {"display_title": "factory-implement #7", "status": "completed", "conclusion": "success",
                 "created_at": ago(90)},
                {"display_title": "factory-implement #8", "status": "in_progress", "conclusion": None,
                 "created_at": ago(10)}]
        carry = {**claim(100, 30, action="carry-on"), "dispatches": {"workflow": "factory-implement.yml", "item": 7}}
        old = {**claim(102, 50 * 60, action="carry-on"), "dispatches": {"workflow": "factory-gate.yml", "item": 40}}
        real = rsw.reply_state.gh_lines
        calls = []
        rsw.reply_state.gh_lines = lambda *a: calls.append(a[1:3]) or runs
        try:
            got = rsw.dispatched("o/r", [carry, old], NOW)
        finally:
            rsw.reply_state.gh_lines = real
        self.assertEqual([r["created_at"] for r in got[100]], [ago(10)])
        # Only the claim in the window was read for: never the older one's workflow.
        # Every page of the window's runs: the newest 100 alone could leave a busy workflow's run out.
        self.assertEqual(calls, [("--paginate", "repos/o/r/actions/workflows/factory-implement.yml/runs?per_page=100"
                                                "&event=workflow_dispatch&created=%3E%3D2026-12-12T11:00:00Z")])

    def test_a_claim_whose_run_failed_is_released_once(self):
        failed = {100: [{"status": "completed", "conclusion": "failure"}]}
        self.assertEqual(rsw.to_release([claim(100, 30)], failed, NOW), [(100, "its run failed")])
        self.assertEqual(rsw.to_release([claim(100, 30, again=True)], failed, NOW), [])
        for runs in ([{"status": "completed", "conclusion": "success"}], [{"status": "in_progress", "conclusion": None}],
                     [{"status": "completed", "conclusion": "failure"}, {"status": "completed", "conclusion": "success"}]):
            with self.subTest(runs=runs):
                self.assertEqual(rsw.to_release([claim(100, 30)], {100: runs}, NOW), [])

    def test_an_items_own_check(self):
        self.assertEqual(rsw.item_releases(read(pending=0, claims=[claim(100, 30)]), {}, NOW),
                         [{"claim": 100, "why": "stranded"}])
        self.assertEqual(rsw.item_releases({"item": None}, {}, NOW), [])

    def test_an_items_own_check_reads_the_time_once(self):
        # A carry-on claim 14.5 minutes old when its dispatched run would be looked up isn't in the window then, so
        # the run isn't read; were the release check's clock read again later, the claim would be of age with no
        # run found, and released while its run works.
        import contextlib
        import io
        import json
        import os
        import tempfile
        from unittest import mock
        carry = {"id": 100, "created_at": "2026-12-14T11:45:30Z", "action": "carry-on", "released": False,
                 "again": False, "replies": [], "dispatches": {"workflow": "factory-implement.yml", "item": 7}}
        clock = iter([NOW + dt.timedelta(seconds=s) for s in (0, 60, 120)])

        class Clock(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return next(clock)
        fake_dt = mock.Mock(datetime=Clock, timezone=dt.timezone, timedelta=dt.timedelta)
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "read.json"
            path.write_text(json.dumps(read(pending=0, claims=[carry])))
            out = io.StringIO()
            with mock.patch.object(rsw, "dt", fake_dt), mock.patch.dict(os.environ, GH_REPO="o/r"), \
                    mock.patch.object(rsw.reply_state, "gh_lines", lambda *a: []), contextlib.redirect_stdout(out):
                self.assertEqual(rsw.main(["releases", str(path)]), 0)
        self.assertEqual(json.loads(out.getvalue()), [])

    def test_a_stuck_classifier(self):
        jobs = {5: ("factory-reply: 7", [{"name": "intake", "status": "completed", "created_at": ago(40)},
                                         {"name": "classify", "status": "queued", "created_at": ago(20)}]),
                6: ("factory-reply: pr-9 (drain)", [{"name": "classify", "status": "queued", "created_at": ago(20)}]),
                8: ("factory-reply: 11", [{"name": "classify", "status": "queued", "created_at": ago(5)}]),
                9: ("factory-reply: 12", [{"name": "classify", "status": "in_progress", "created_at": ago(50)}])}
        self.assertEqual(rsw.stuck_classifiers(jobs, NOW), {"7": 5, "pr-9": 6})

    def test_a_continue_claims_resolve_is_its_run(self):
        # CD's continue on a conflicted PR: the resolve it dispatched (factory-revise.yml, or revise-doc's for a document
        # PR) cites the claim in its title, so the claim is never read as stranded while it works.
        from unittest import mock
        claim = {"id": 901, "created_at": ago(30), "action": "continue", "released": False, "again": False,
                 "replies": []}
        for workflow, title in (("factory-revise.yml", "factory-revise: PR #40 claim-901"),
                                ("factory-revise-doc.yml", "factory-revise-doc: PR #41 claim-901")):
            with self.subTest(workflow=workflow):
                runs = {workflow: [{"display_title": title, "status": "in_progress", "conclusion": None}]}
                with mock.patch.object(rsw, "runs_since", lambda repo, wf, now: runs.get(wf, [])):
                    found = rsw.cited("o/r", now=NOW)
                self.assertEqual([r["display_title"] for r in found[901]], [title])
                self.assertEqual(rsw.to_release([claim], found, NOW), [])

    def test_the_claim_in_a_title(self):
        self.assertEqual(rsw.CLAIM_IN_TITLE.search("factory-resume #7 claim-901").group(1), "901")
        # continue's resolve on a conflicted PR runs in the PR's revise workflow, whose title cites the claim.
        self.assertEqual(rsw.CLAIM_IN_TITLE.search("factory-revise: PR #40 claim-901").group(1), "901")
        self.assertIn("factory-revise.yml", rsw.STARTS["continue"])
        self.assertIn("factory-revise-doc.yml", rsw.STARTS["continue"])
        self.assertIsNone(rsw.CLAIM_IN_TITLE.search("factory-resume #7 claim-"))


class FakeAct:
    def __init__(self):
        self.repo, self.run_url = "o/r", ""
        self.posts, self.dispatches = [], []

    def comment(self, number, body):
        self.posts.append((number, body))
        return 500 + len(self.posts)

    def dispatch(self, workflow, inputs):
        self.dispatches.append((workflow, inputs))


class FakeRead:
    """What the sweep reads of an item's PRs."""

    def __init__(self, prs=(), comments=None):
        self.prs, self.said = list(prs), comments or {}

    def issue_prs(self, issue):
        return self.prs

    def comments(self, n):
        return self.said.get(n, [])


class Pass(unittest.TestCase):
    def sweep(self, reads, cited=None, stuck_jobs=None, read_gh=None):
        s = rsw.Sweep.__new__(rsw.Sweep)
        s.repo, s.act_gh, s.read_gh, s.app_id = "o/r", FakeAct(), read_gh or FakeRead(), 4242
        s.items = lambda: list(reads)
        s.cited = lambda: cited or {}
        s.queued_replies = lambda: stuck_jobs or {}
        real = rsw.reply_state.read
        rsw.reply_state.read = lambda gh, key, app_id, **kw: reads[key]
        try:
            log = s.run(NOW)
        finally:
            rsw.reply_state.read = real
        return s.act_gh, log

    def test_a_finished_draft_ci_never_looked_at_is_asked_about(self):
        head, app = "a" * 40, {"id": 4242, "type": "Bot"}

        def done(minutes):
            body = markers.marker("stopped", {"v": 1, "pr": 40, "head": head, "run": 9, "work": "done", "ready": True})
            return {"id": 1, "user": app, "created_at": ago(minutes), "body": body + "\nDone."}
        told = {"id": 2, "user": app, "created_at": ago(5),
                "body": markers.marker("ci", {"v": 1, "head": head, "action": "ready", "run": 9}) + "\nReady."}
        pr = {"number": 40, "kind": "impl", "draft": True, "head": head, "author": 4242}
        for name, prs, comments, asked in (
                ("an hour on", [pr], [done(90)], True), ("CI may still start", [pr], [done(20)], False),
                ("CI answered", [pr], [done(90), told], False), ("handed over", [{**pr, "draft": False}], [done(90)], False),
                ("a head since then", [{**pr, "head": "b" * 40}], [done(90)], False),
                ("a plan's PR", [{**pr, "kind": "plan"}], [done(90)], False)):
            with self.subTest(name):
                gh, log = self.sweep({"7": read(pending=0)}, read_gh=FakeRead(prs, {40: comments}))
                self.assertEqual(gh.dispatches, [("factory-ci.yml", {"pr": "40", "late": "true"})] if asked else [])

    def test_a_halted_issues_draft_is_left_alone(self):
        # The look does nothing under a halt and leaves nothing to say so: every sweep would ask again.
        class Drafts(FakeRead):
            def issue_prs(self, issue):
                raise AssertionError("read under a halt")
        halted = read(pending=0)
        halted["state"]["halted"] = "factory:pause"
        gh, _ = self.sweep({"7": halted}, read_gh=Drafts())
        self.assertEqual(gh.dispatches, [])

    def test_waiting_replies_get_the_handler(self):
        gh, log = self.sweep({"7": read(), "8": read(pending=0), "9": read(working=True), "10": {"item": None}})
        self.assertEqual(gh.dispatches, [("factory-reply.yml", {"item": "7", "source": "sweep"})])
        self.assertEqual(log, [{"item": "7", "dispatched": 1}])

    def test_two_stranded_claims_on_one_item_are_both_released(self):
        # The second release still has the item's cutoff, and the item is read again once.
        gh, log = self.sweep({"7": read(pending=0, claims=[claim(100, 30), claim(102, 40)])})
        self.assertEqual(['"release":100' in gh.posts[0][1], '"release":102' in gh.posts[1][1]], [True, True])
        self.assertEqual(gh.dispatches, [("factory-reply.yml", {"item": "7", "source": "sweep"})])

    def test_a_stranded_claim_is_released_and_read_again(self):
        gh, log = self.sweep({"7": read(pending=0, claims=[claim(100, 30)])})
        self.assertIn('"release":100', gh.posts[0][1])
        self.assertEqual(gh.dispatches, [("factory-reply.yml", {"item": "7", "source": "sweep"})])

    def test_a_release_prs_claims_are_released_on_the_pr(self):
        # A release PR is an item of its own (pr-<n>), with no issue.
        release = {**read(pending=0, claims=[claim(100, 30)]), "item": {"key": "pr-41", "issue": None}}
        gh, log = self.sweep({"pr-41": release})
        self.assertEqual([n for n, _ in gh.posts], [41])
        self.assertEqual(gh.dispatches, [("factory-reply.yml", {"item": "pr-41", "source": "sweep"})])

    def test_a_stuck_classifier_is_said_with_its_run(self):
        # Nothing waits in silence (CD, 2026-12-15): the notice links the run whose classifier waits.
        said = []
        real = rsw.reply_act.notice
        rsw.reply_act.notice = lambda gh, key, words, field, text: said.append((key, words, field, text)) or 9
        try:
            gh, log = self.sweep({"7": read()}, stuck_jobs={})
            self.assertEqual(said, [])
            real_stuck = rsw.stuck_classifiers
            rsw.stuck_classifiers = lambda jobs, now: {"7": 55}
            try:
                gh, log = self.sweep({"7": read()})
            finally:
                rsw.stuck_classifiers = real_stuck
        finally:
            rsw.reply_act.notice = real
        (key, words, field, text), = said
        self.assertEqual((key, words, field), ("7", [("comment", 10)], "waiting"))
        self.assertTrue(text.startswith(rsw.WAITING_TEXT))
        self.assertTrue(text.endswith(" [The run that waits](https://github.com/o/r/actions/runs/55)."), text)
        self.assertEqual(log, [{"item": "7", "runner": "queued", "notice": 9}])

    def test_an_item_that_cant_be_read_is_skipped(self):
        reads = {"7": read()}

        def boom(gh, key, app_id, **kw):
            raise rsw.reply_state.Failed("HTTP 502")
        s = rsw.Sweep.__new__(rsw.Sweep)
        s.repo, s.act_gh, s.read_gh, s.app_id = "o/r", FakeAct(), None, 4242
        s.items, s.cited, s.queued_replies = (lambda: list(reads)), (lambda: {}), (lambda: {})
        real = rsw.reply_state.read
        rsw.reply_state.read = boom
        try:
            log = s.run(NOW)
        finally:
            rsw.reply_state.read = real
        self.assertEqual(log, [{"item": "7", "skipped": "HTTP 502"}])


@unittest.skipUnless(__import__("shutil").which("jq"), "needs jq")
class Items(unittest.TestCase):
    """The items the sweep visits: every kind the handler takes, from the two lists it reads anyway."""

    def test_improve_reports_and_release_prs_too(self):
        import json
        import subprocess
        app_id = 4242
        issues = [
            {"number": 7, "labels": [{"name": "factory:wait"}], "user": {"id": 1}, "body": ""},
            # The weekly improve report: the App's, with its marker and no label.
            {"number": 9, "labels": [], "user": {"id": app_id}, "body": '<!-- factory-improve: {"v":1} -->\nWeek 50'},
            # The same marker from anyone else, an unlabelled issue, and a PR: none of them.
            {"number": 10, "labels": [], "user": {"id": 1}, "body": '<!-- factory-improve: {"v":1} -->'},
            {"number": 11, "labels": [{"name": "bug"}], "user": {"id": 1}, "body": None},
            {"number": 13, "labels": [{"name": "factory:wait"}], "user": {"id": 1}, "body": "", "pull_request": {}}]

        def gh_lines(*args):
            assert "issues?state=open" in args[2], args
            jq = args[args.index("--jq") + 1]
            out = subprocess.run(["jq", "-c", jq], input=json.dumps(issues), capture_output=True, text=True, check=True)
            return [json.loads(line) for line in out.stdout.splitlines()]

        s = rsw.Sweep.__new__(rsw.Sweep)
        s.repo, s.app_id = "o/r", app_id
        s.read_gh = rsw.reply_state.CachedGitHub.__new__(rsw.reply_state.CachedGitHub)
        s.read_gh.repo = "o/r"
        s.read_gh._pulls = [{"number": n, "ref": ref, "repo": "o/r"} for n, ref in (
            (40, "factory/12-plan"), (41, "factory/release/40-G2-0123456789ab"), (42, "feat/x"))]
        real = rsw.reply_state.gh_lines
        rsw.reply_state.gh_lines = gh_lines
        try:
            self.assertEqual(s.items(), ["12", "9", "7", "pr-41"])
        finally:
            rsw.reply_state.gh_lines = real


class Drain(unittest.TestCase):
    """Every stage whose runs are an item's ends with a drain job: after every other job, however they ended, unless
    the stage's first job was skipped; hosted, with only actions: write; dispatching the handler for its item, a PR's
    run for its PR. The handler itself has none."""

    def test_every_items_stage_drains(self):
        import yaml
        import stages
        workflows = FACTORY.parent / "workflows"
        registry = stages.load()
        items = {w: stages.title_pattern(stages.run_name(w) or "") for w in registry["workflows"]}
        items = {w: k[1] for w, k in items.items() if k}
        self.assertEqual(set(items), {"factory-triage.yml", "factory-plan.yml", "factory-implement.yml",
                                      "factory-revise.yml", "factory-revise-doc.yml", "factory-gate.yml",
                                      "factory-release.yml"})
        for workflow, kind in sorted(items.items()):
            with self.subTest(workflow=workflow):
                jobs = yaml.safe_load((workflows / workflow).read_text())["jobs"]
                names = list(jobs)
                drain = jobs["drain"]
                self.assertEqual(names[-1], "drain")
                self.assertEqual(drain["needs"], names[:-1])
                self.assertEqual(drain["if"], f"always() && needs.{names[0]}.result != 'skipped'")
                self.assertEqual(drain["permissions"], {"actions": "write"})
                self.assertEqual(drain["runs-on"], "ubuntu-latest")
                self.assertNotIn("environment", drain)
                item = drain["steps"][0]["env"]["ITEM"]
                self.assertTrue(item.startswith("pr-") if kind == "pr" else not item.startswith("pr-"), item)
                self.assertIn("-f source=drain -f finished_run=", drain["steps"][0]["run"])
                # A failed dispatch never fails the stage's run: the sweep covers it.
                self.assertIs(drain["steps"][0]["continue-on-error"], True)
        self.assertNotIn("drain", yaml.safe_load((workflows / "factory-reply.yml").read_text())["jobs"])


if __name__ == "__main__":
    unittest.main()
