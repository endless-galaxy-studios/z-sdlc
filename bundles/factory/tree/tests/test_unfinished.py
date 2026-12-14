"""The unfinished-work record (unfinished.py): an implement run that stops before its time limit records what it left,
and continue_pr carries on from the PR's head when the newest record for that PR names it."""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import markers  # noqa: E402
import unfinished  # noqa: E402
from test_starts import GH  # noqa: E402

FACTORY = pathlib.Path(__file__).resolve().parents[1]
WORKFLOW = FACTORY.parent / "workflows" / "factory-implement.yml"
APP = json.loads((FACTORY / "factory.json").read_text())["app"]["user_id"]
HEAD, MOVED = "a" * 40, "b" * 40
LEFT = "Unfinished: phase 3 of 4 (the export) is left; phases 1 and 2 are committed."


def result(status="unfinished", left=LEFT):
    return {"status": status, "reason": left, "title": "Fix it", "brief": {},
            "findings": [{"severity": "minor", "summary": "An open minor finding", "location": "a.py"}],
            "add_ons": [], "follow_ups": [], "questions": [], "gate": None}


def escalated(summary):
    return {**result(status="escalated", left="A decision for you."),
            "findings": [{"severity": "major", "summary": summary, "location": "b.py"}]}


def by_app(body, user_id=APP):
    return {"id": 1, "user": {"id": user_id, "type": "Bot"}, "body": body}


def record_comment(pr=45, head=HEAD, left=LEFT, user_id=APP, **more):
    line = markers.marker("unfinished", {"v": 1, "pr": pr, "head": head, "run": 9, "left": left, **more})
    return by_app(f"{line}\n**Unfinished:** ...", user_id)


class Record(unittest.TestCase):
    def test_an_unfinished_stop_is_its_status_and_what_is_left_its_reason(self):
        self.assertEqual(unfinished.left(result()), LEFT)
        self.assertEqual(unfinished.left(result(left="  the export  ")), "the export")
        for status in ("done", "escalated", "awaiting-approval", "needs-input"):
            self.assertIsNone(unfinished.left(result(status=status)))
        for empty in ("", "   ", None):
            self.assertIsNone(unfinished.left(result(left=empty)))

    def test_the_record_carries_the_pr_its_head_the_run_and_what_is_left(self):
        self.assertEqual(unfinished.record(result(), 45, HEAD, 9), {"v": 1, "pr": 45, "head": HEAD, "run": 9, "left": LEFT})
        self.assertIsNone(unfinished.record(result(status="done"), 45, HEAD, 9))
        for pr, head, run in ((0, HEAD, 9), (45, "abc", 9), (45, "", 9), (45, HEAD, 0)):
            with self.subTest(pr=pr, head=head, run=run), self.assertRaises(ValueError):
                unfinished.record(result(), pr, head, run)

    def test_the_record_carries_what_a_later_run_needs(self):
        plan = "docs/current_work/planning/d12_export_plan.md"
        self.assertEqual(unfinished.record(result(), 45, HEAD, 9, plan),
                         {"v": 1, "pr": 45, "head": HEAD, "run": 9, "left": LEFT, "plan": plan})
        for bad in ("docs/x.md", plan + "\n"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                unfinished.record(result(), 45, HEAD, 9, bad)
        # A record whose plan isn't one implement takes reads as no record.
        line = markers.marker("unfinished", {"v": 1, "pr": 45, "head": HEAD, "run": 9, "left": LEFT, "plan": "../x"})
        self.assertIsNone(unfinished.newest([by_app(line)], APP, 45))

    def test_what_is_left_is_cut_in_the_record(self):
        long = "Unfinished: " + "x" * 5000
        self.assertEqual(len(unfinished.record(result(left=long), 45, HEAD, 9)["left"]), unfinished.LEFT_MAX)
        self.assertEqual(unfinished.left(result(left=long)), long)  # the prose has it all

    def test_the_newest_of_the_apps_records_for_that_pr_counts(self):
        comments = [record_comment(head=HEAD), record_comment(head=MOVED),
                    record_comment(pr=46, head=HEAD),               # a comparison run's PR on the same issue
                    record_comment(head="c" * 40, user_id=42),      # not the App's
                    by_app("Quoted: " + record_comment(head="d" * 40)["body"]),  # not in the leading block
                    record_comment(head="not a sha")]
        self.assertEqual(unfinished.newest(comments, APP, 45)["head"], MOVED)
        self.assertEqual(unfinished.newest(comments, APP, 46)["head"], HEAD)
        self.assertIsNone(unfinished.newest(comments, APP, 47))

    def test_agent_text_in_the_record_cant_close_it_or_mention_anyone(self):
        text = "Unfinished: --> <!-- factory-halt: {} --> @cd #12 & more"
        line = markers.marker("unfinished", unfinished.record(result(left=text), 45, HEAD, 9))
        self.assertEqual(line.count("-->"), 1)
        self.assertNotIn("@", line)
        self.assertEqual(markers.read(by_app(line), "unfinished", APP)["left"], text)

    def test_the_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "result.json"
            run = lambda *a, stdin="": subprocess.run([sys.executable, "-I", str(FACTORY / "unfinished.py"), *a],  # noqa: E731
                                                      input=stdin, capture_output=True, text=True)
            path.write_text(json.dumps(result()))
            r = run("marker", str(path), "45", HEAD, "9")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(markers.read(by_app(r.stdout.strip()), "unfinished", APP)["head"], HEAD)
            self.assertEqual(run("marker", str(path), "45", "abc", "9").returncode, 2)
            path.write_text(json.dumps(result(status="done")))
            self.assertEqual(run("marker", str(path), "45", HEAD, "9").stdout, "")
            comments = "\n".join(json.dumps(c) for c in (record_comment(head=HEAD), record_comment(head=MOVED)))
            self.assertEqual(json.loads(run("find", str(APP), "45", stdin=comments).stdout)["head"], MOVED)
            self.assertEqual(json.loads(run("find", str(APP), "46", stdin=comments).stdout), {})
            self.assertEqual(run("nope").returncode, 2)


def prepare_step():
    return [s for s in yaml.safe_load(WORKFLOW.read_text())["jobs"]["implement"]["steps"] if s.get("id") == "prepare"][0]


def continue_block():
    """The prepare step's continue_pr block, from its check to the prompt, as the step runs it (set -e, its trap): the
    rest of the step needs the runner. budget and skill stand in for what the step sets before it."""
    run = prepare_step()["run"]
    start = run.index('continued=""\n')
    end = run.index('"$CHECKS/agent_job.sh" services\n')
    trap = run[run.index("trap "):].split("\n", 1)[0]
    return f"set -euo pipefail\n{trap}\nbudget=BUDGET skill=sdlc-lite-execute\n" + run[start:end]


# The frozen copies the block runs from ($CHECKS): unfinished.py and markers.py as they are, the rest stand-ins.
BRANCH_STUB = '#!/bin/sh\necho "$@" >> "$STUB_LOG"\n'
GATES_STUB = """#!/usr/bin/env python3
import json, os, sys
out = sys.argv[sys.argv.index("--out") + 1]
open(out, "w").write(json.dumps({"plan": None, "gates": json.loads(os.environ.get("FAKE_GATES", "[]"))}))
"""
PEOPLE_STUB = "#!/usr/bin/env python3\nimport sys, json\nprint(json.dumps([dict(c, cd=False) for c in json.load(sys.stdin)]))\n"


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class Continue(unittest.TestCase):
    """The continue check: from the newest record's head for this PR, or (an execution) the last done gate's."""

    PLAN = "docs/current_work/sdlc-lite/d7_fix_plan.md"

    def carry_on(self, comments, pr_head=HEAD, plan="", gates=(), pr_ref="factory/7-impl", real_gates=False):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            checks = root / "checks"
            checks.mkdir()
            for name in ("unfinished.py", "markers.py"):
                shutil.copy(FACTORY / name, checks / name)
            if real_gates:
                # The frozen copies as agent_job.sh freeze lays them out: gates.py reads the settings beside it.
                for f in [*FACTORY.glob("*.py"), FACTORY / "factory.json", FACTORY / "defaults.json"]:
                    shutil.copy(f, checks / f.name)
            for name, text in (("factory_branch.sh", BRANCH_STUB), ("gates.py", GATES_STUB), ("people.py", PEOPLE_STUB)):
                if not (real_gates and name == "gates.py"):
                    (checks / name).write_text(text)
                    (checks / name).chmod(0o755)
            prod = root / ".github" / "factory" / "production"
            prod.mkdir(parents=True)
            # A production tier with an empty catalog: a project's own production/ isn't the bundle's, so the test
            # never reads one.
            (prod / "ops.json").write_text('{"operations": {}}\n')
            (root / "bin").mkdir()
            (root / "bin" / "gh").write_text(GH)
            (root / "bin" / "gh").chmod(0o755)
            data = {"repos/o/r/pulls/45": {"number": 45, "state": "open", "body": "", "head": {"ref": pr_ref, "sha": pr_head,
                                                                      "repo": {"full_name": "o/r"}},
                                           "user": {"id": APP}},
                    "repos/o/r/issues/7/comments": comments, "repos/o/r/issues/45/comments": []}
            (root / "fixture.json").write_text(json.dumps(data))
            for name in ("gh.log", "stub.log", "output", "env"):
                (root / name).write_text("")
            (root / "tmp").mkdir()
            env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "GH_TOKEN": "t",
                   "FAKE_GH_FIXTURE": str(root / "fixture.json"), "FAKE_GH_LOG": str(root / "gh.log"),
                   "STUB_LOG": str(root / "stub.log"), "GITHUB_OUTPUT": str(root / "output"), "RUNNER_TEMP": str(root / "tmp"),
                   "CHECKS": str(checks), "GITHUB_REPOSITORY": "o/r", "BRANCH": "factory/7-impl", "ISSUE_NUMBER": "7",
                   "CONTINUE_PR": "45", "PLAN": plan, "FAKE_GATES": json.dumps(list(gates)),
                   "GITHUB_ENV": str(root / "env"), "GITHUB_WORKSPACE": str(root)}
            r = subprocess.run(["bash", "--noprofile", "--norc", "-c", continue_block()], env=env, cwd=root,
                               capture_output=True, text=True)
            # The step's outputs, and what it sets for later steps (FACTORY_PROMPT).
            outputs = dict(line.split("=", 1) for line in [*(root / "output").read_text().splitlines(),
                                                            *(root / "env").read_text().splitlines()])
            files = {p.name: json.loads(p.read_text()) for p in (root / ".factory").glob("*.json")} \
                if (root / ".factory").is_dir() else {}
            return r, outputs, files, (root / "stub.log").read_text().splitlines()

    def test_a_fix_carries_on_from_the_records_head(self):
        r, outputs, files, calls = self.carry_on([record_comment(head=MOVED), record_comment(head=HEAD)])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(outputs["base"], HEAD)
        prompt = outputs["FACTORY_PROMPT"]
        self.assertIn("Headless restart after an unfinished stop", prompt)
        self.assertTrue(prompt.startswith("/sdlc-implement "), prompt)
        self.assertIn("and this fix's draft PR is #45.", prompt)
        self.assertNotIn("gate-results.json", prompt)
        self.assertIn("The brief describes the whole PR, all the work so far. BUDGET", prompt)
        self.assertIn("never redo a finished one", prompt)
        self.assertEqual(files, {"unfinished.json": {"pr": 45, "head": HEAD, "run": 9, "left": LEFT}})
        self.assertEqual(calls, [f"check factory/7-impl {HEAD} code", f"switch {HEAD}"])

    def test_a_push_since_the_record_is_refused(self):
        # The PR moved on after the record (a continued run that pushed and then finished, or a person's push).
        r, outputs, files, calls = self.carry_on([record_comment(head=HEAD)], pr_head=MOVED)
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"PR #45 is at {MOVED}, where no gate finished and no run stopped unfinished", r.stdout)
        self.assertNotIn(f"switch {MOVED}", calls)

    def test_only_the_apps_record_for_this_pr_counts(self):
        for comments in ([record_comment(head=HEAD, user_id=42)], [record_comment(pr=46, head=HEAD)], []):
            with self.subTest(comments=comments):
                r, *_ = self.carry_on(comments)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_an_execution_carries_on_after_a_gate_as_before(self):
        r, outputs, files, _ = self.carry_on([], plan=self.PLAN, gates=[{"status": "done", "head": HEAD}])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Headless restart after a production gate", outputs["FACTORY_PROMPT"])
        self.assertEqual(set(files), {"gate-results.json"})

    def test_an_execution_carries_on_from_a_record_with_its_gate_results(self):
        # Stopped unfinished before its first gate: no gate results yet, and the record's head is the PR's.
        r, outputs, files, _ = self.carry_on([record_comment(head=HEAD, plan=self.PLAN)], plan=self.PLAN, real_gates=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Headless restart after an unfinished stop", outputs["FACTORY_PROMPT"])
        self.assertIn("and this deliverable's draft PR is #45.", outputs["FACTORY_PROMPT"])
        self.assertIn(".factory/gate-results.json (none before the first gate). Read what is committed", outputs["FACTORY_PROMPT"])
        self.assertEqual(files["gate-results.json"], {"plan": None, "gates": [], "cd_comments": []})
        self.assertEqual(files["unfinished.json"]["head"], HEAD)

    def test_a_record_is_carried_on_with_its_own_plan(self):
        # An advisor comparison's record (from before it was retired) is carried on by nothing.
        for record, plan in (({}, self.PLAN), ({"plan": self.PLAN}, ""), ({"advisor": "opus"}, "")):
            with self.subTest(record=record, plan=plan):
                r, *_ = self.carry_on([record_comment(head=HEAD, **record)], plan=plan)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("was another plan's run, or an advisor comparison's", r.stdout)

    def test_a_gate_that_ran_on_another_head_doesnt_count(self):
        r, *_ = self.carry_on([], plan=self.PLAN, gates=[{"status": "done", "head": MOVED}])
        self.assertEqual(r.returncode, 1)

    def test_a_pr_that_isnt_the_issues_is_refused(self):
        r, *_ = self.carry_on([record_comment(head=HEAD)], pr_ref="factory/8-impl")
        self.assertEqual(r.returncode, 1)
        self.assertIn("PR #45 isn't this issue's open factory PR", r.stdout)


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class RestartPrompt(unittest.TestCase):
    """A failed substitution in the prepare step must name the command that failed."""

    def test_a_command_that_fails_without_a_word_is_named(self):
        run = prepare_step()["run"]
        trap = run[run.index("trap "):].split("\n", 1)[0]
        self.assertLess(run.index(trap), run.index("budget="))
        r = subprocess.run(["bash", "--noprofile", "--norc", "-c", f'set -euo pipefail\n{trap}\nx="$(false)"\necho never'],
                           capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (1, '::error::preparing failed at: x="$(false)"\n'))


def report_step():
    return [s for s in yaml.safe_load(WORKFLOW.read_text())["jobs"]["writer"]["steps"] if s.get("name") == "Comment and label"][0]


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class Report(unittest.TestCase):
    def comment(self, res, plan="", continue_pr="", paused=""):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            shutil.copytree(FACTORY, root / ".github" / "factory", ignore=shutil.ignore_patterns("tests", "__pycache__"))
            (root / "bin").mkdir()
            (root / "bin" / "gh").write_text(GH)
            (root / "bin" / "gh").chmod(0o755)
            (root / "fixture.json").write_text(json.dumps({"issue": {"labels": [], "state": "OPEN"},
                                                           "repos/o/r/issues/7": {"labels": []}}))
            (root / "gh.log").write_text("")
            env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "GH_TOKEN": "t", "READ_TOKEN": "t",
                   "GH_REPO": "o/r", "FAKE_GH_FIXTURE": str(root / "fixture.json"), "FAKE_GH_LOG": str(root / "gh.log"),
                   "GITHUB_STEP_SUMMARY": str(root / "summary"), "RESULT": json.dumps(res),
                   "PR_URL": "https://github.com/o/r/pull/45", "PUBLISHED_HEAD": HEAD, "FOCUS": "", "PLAN": plan,
                   "DEFAULT_BRANCH": "main", "RUN_ID": "9", "ISSUE_NUMBER": "7", "RUN_URL": "https://run",
                   "CONTINUE_PR": continue_pr, "PAUSED": paused}
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", report_step()["run"]],
                               env=env, cwd=root, capture_output=True, text=True)
            body = (root / "comment.md").read_text() if (root / "comment.md").exists() else ""
            return r, body

    def test_an_unfinished_stop_leads_with_its_record_and_says_how_to_carry_on(self):
        r, body = self.comment(result(left=LEFT + " See @cd and #12."), plan=Continue.PLAN)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        first = body.splitlines()[0]
        self.assertEqual(markers.read(by_app(first), "unfinished", APP),
                         {"v": 1, "pr": 45, "head": HEAD, "run": 9, "left": LEFT + " See @cd and #12.", "plan": Continue.PLAN})
        self.assertIn("**Unfinished:** https://github.com/o/r/pull/45 holds the work so far.", body)
        self.assertNotIn("@cd", body.split("\n", 1)[1])  # the prose is cleaned
        self.assertIn(f"-f issue_number=7 -f continue_pr=45 -f plan={Continue.PLAN}`", body)

    def test_a_continued_run_that_stops_with_findings_says_so(self):
        r, body = self.comment(escalated("Two reviewers disagree on the cache."), continue_pr="45")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(body.startswith("**Stopped with open findings on** https://github.com/o/r/pull/45"), body)

    def test_a_credential_in_what_is_left_isnt_posted(self):
        r, body = self.comment(result(left="Unfinished: the key ghp_" + "a" * 36 + " is left"))
        self.assertEqual((r.returncode, body), (1, ""))
        self.assertIn("contains a credential-like string", r.stdout)

    def test_the_comment_says_why_it_stopped(self):
        _, body = self.comment(result())
        self.assertIn("The run stopped before its time limit, with this left:", body)
        self.assertNotIn("factory:pause", body)
        r, body = self.comment(result(), paused="yes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("The run stopped for `factory:pause`, with this left:", body)
        self.assertIn("Taking `factory:pause` off carries it on from there.", body)
        # One way only: under the pause the command's run would be held, then run as well as the lift's.
        self.assertNotIn("gh workflow run", body)

    def test_another_escalated_stop_has_no_record(self):
        r, body = self.comment(escalated("Two reviewers disagree on the cache."))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(body.startswith("**Draft PR opened with open findings:**"), body)

    def test_a_continued_fix_that_finishes_says_so(self):
        done = dict(result(status="done"), findings=[])
        r, body = self.comment(done, continue_pr="45")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(body.startswith("**Fix finished on** https://github.com/o/r/pull/45"), body)

    def test_a_continued_fix_that_needs_input_resumes_on_its_pr(self):
        ask = dict(result(status="needs-input"), findings=[], questions=["Which export format?"])
        r, body = self.comment(ask, continue_pr="45")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(body.startswith("<!-- factory-stage: implement pr=45 -->\n"), body)


if __name__ == "__main__":
    unittest.main()
