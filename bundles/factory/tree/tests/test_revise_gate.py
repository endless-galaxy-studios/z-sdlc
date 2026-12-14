"""Tests for revise_gate.sh: which PRs a revise stage takes, who may ask, the revision limit, and the plan
and next gate an execution PR's revision may stop before, and (stopped) what a revision that stopped there left
for its gate stop; and for gate_stop.sh, what a revision that stopped there does. A fake gh serves fixture responses (applying --jq with jq) and logs every write, so the
comments, labels, dispatches and outputs are checked exactly. The scripts run from a copy of the factory
directory with an empty catalog (a project with a production tier has one): the plan's gates are CD gates, so the
tests need no project's operations."""

import base64
import itertools
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))
import gates  # noqa: E402

APP = json.loads((FACTORY / "factory.json").read_text())["app"]
APP_USER_ID = APP["user_id"]
RUN_URL = "https://github.com/o/r/actions/runs/1"
HEAD = "a" * 40
LITE_PLAN = "docs/current_work/sdlc-lite/d19_x_plan.md"
# Two CD gates (no gate-ops block: CD runs the runbook).
PLAN = """# D19: X

### Phase 1: Code

Write it.

### Gate G1: Check by hand

**Runbook:**
- [ ] read the pre-flight facts

### Gate G2: Confirm by hand

**Runbook:**
- [ ] check the dashboard

### Phase 2: Records

Write the result.
"""

FAKE_GH = textwrap.dedent("""\
    #!/usr/bin/env python3
    # A stand-in for gh: GET requests read the fixture, anything else is logged.
    import json, os, subprocess, sys
    args = sys.argv[1:]
    log = open(os.environ["FAKE_GH_LOG"], "a")
    if args[:2] in (["issue", "edit"], ["workflow", "run"]):
        log.write(json.dumps({"call": args, "token": os.environ.get("GH_TOKEN")}) + "\\n")
        sys.exit(0)
    if args[:2] == ["issue", "view"]:
        issue = json.load(open(os.environ["FAKE_GH_FIXTURE"]))["issue"]
        jq = args[args.index("-q") + 1]
        sys.stdout.write(subprocess.run(["jq", "-r", jq], input=json.dumps(issue), capture_output=True, text=True,
                                        check=True).stdout)
        sys.exit(0)
    assert args[0] == "api", args
    method, path, jq, fields = "GET", None, None, {}
    i = 1
    while i < len(args):
        a = args[i]
        if a == "-X":
            method = args[i + 1]; i += 2
        elif a == "--jq":
            jq = args[i + 1]; i += 2
        elif a in ("-f", "-F"):
            k, _, v = args[i + 1].partition("="); fields[k] = v; i += 2
            method = "POST" if method == "GET" else method
        elif a == "--paginate":
            i += 1
        elif a == "-H":
            i += 2
        else:
            path = a; i += 1
    if method != "GET":
        log.write(json.dumps({"method": method, "path": path, "fields": fields,
                              "token": os.environ.get("GH_TOKEN")}) + "\\n")
        print("{}")
        sys.exit(0)
    data = json.load(open(os.environ["FAKE_GH_FIXTURE"]))
    if path not in data:
        print("gh: Not Found (HTTP 404)", file=sys.stderr)
        sys.exit(1)
    if isinstance(data[path], str):
        # A raw file (Accept: application/vnd.github.raw).
        sys.stdout.write(data[path])
        sys.exit(0)
    body = json.dumps(data[path])
    if jq is None:
        print(body)
    else:
        sys.stdout.write(subprocess.run(["jq", "-c", "-r", jq], input=body, capture_output=True, text=True,
                                        check=True).stdout)
""")


IDS = itertools.count(100)


def comment(body, user_id=APP_USER_ID, kind="Bot", login=APP["login"]):
    return {"id": next(IDS), "user": {"id": user_id, "type": kind, "login": login}, "body": body,
            "created_at": "2026-10-12T00:00:00Z"}


def gate_marker(name, payload):
    return comment(gates.marker(name, payload) + "\nhuman text")


def passed(gate_id, pr=5, user_id=APP_USER_ID, kind="Bot"):
    """The App's request comment for one of PLAN's gates on PR #5, and the broker's done result (posted by user_id)."""
    req = gates.build_request(repo="o/r", issue=7, pr=pr, plan=LITE_PLAN, plan_blob="b" * 40, plan_text=PLAN,
                              gate_id=gate_id, attempt=1, head=HEAD, catalog=None, gate_outputs={},
                              ops_digest="c" * 64)
    steps = [{"id": s["id"], "op": s["op"], "status": "done", "outputs": {}} for s in req["steps"]]
    receipt = {"v": 1, "digest": req["digest"], "pr": req["pr"], "gate": req["gate"], "kind": req["kind"],
               "head": req["head"], "status": "done", "steps": steps, "rollback": []}
    return [gate_marker(gates.REQUEST, {"request": req}),
            comment(gates.marker(gates.RESULT, {"receipt": receipt}) + "\nhuman text", user_id, kind)]


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class ReviseGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        # The factory directory, with an empty catalog.
        self.factory = self.root / "factory"
        shutil.copytree(FACTORY, self.factory, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        (self.factory / "production").mkdir(exist_ok=True)
        (self.factory / "production" / "ops.json").write_text('{"operations": {}}\n')
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        self.log = self.root / "gh.log"
        self.fixture = self.root / "fixture.json"
        self.output = self.root / "output"
        self.summary = self.root / "summary"
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_GH_LOG": str(self.log),
                    "FAKE_GH_FIXTURE": str(self.fixture), "PR": "5", "REQUESTER": "cd", "RUN_URL": RUN_URL,
                    "GH_REPO": "o/r", "GH_TOKEN": "read-token", "APP_TOKEN": "app-token",
                    "RUNNER_TEMP": str(self.root), "GITHUB_OUTPUT": str(self.output),
                    "GITHUB_STEP_SUMMARY": str(self.summary)}
        self.fresh()

    def fresh(self):
        """A new case: no calls logged, no outputs, the default fixture (an open factory code PR, one
        earlier revision by the App, and markers by others that don't count)."""
        for f in (self.log, self.output, self.summary):
            f.write_text("")
        self.data = {
            "repos/o/r/pulls/5": {"head": {"ref": "factory/7-impl", "sha": "a" * 40, "repo": {"full_name": "o/r"}},
                                  "state": "open", "user": {"id": APP_USER_ID}},
            "repos/o/r/collaborators/cd/permission": {"permission": "admin"},
            # people.py looks the requester up: a dispatch carries a login, not an ID.
            "users/cd": {"id": 42, "login": "cd", "type": "User"},
            "repos/o/r/issues/5/comments": [comment("<!-- factory-revise: 1 -->\nRevised."),
                                            comment("<!-- factory-revise: 2 -->\nby a person", 1, "User"),
                                            comment("<!-- factory-revise: 3 -->\nanother bot", 41898282)],
            "repos/o/r/pulls/5/files": [],
            # The plan stage's reservation on the issue.
            "repos/o/r/issues/7/comments": [comment("<!-- factory-id: D19 -->\nReserved **D19**.")],
            # halt.py's read of the issue: no halt.
            "repos/o/r/issues/7": {"labels": []},
            "repos/o/r/issues/7/comments?per_page=100": [],
        }

    def tearDown(self):
        self.tmp.cleanup()

    def run_gate(self, kind, limit):
        self.fixture.write_text(json.dumps(self.data))
        return subprocess.run(["bash", str(self.factory / "revise_gate.sh"), kind],
                              env={**self.env, "REVISION_LIMIT": str(limit)}, cwd=self.root, capture_output=True,
                              text=True)

    def outputs(self):
        out = {}
        for line in self.output.read_text().splitlines():
            k, _, v = line.partition("=")
            out[k] = v
        return out

    def writes(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def doc_pr(self, ref, files):
        self.data["repos/o/r/pulls/5"]["head"]["ref"] = ref
        self.data["repos/o/r/pulls/5/files"] = [{"filename": f, "status": s} for f, s in files]

    def execution(self, files, on_main=(LITE_PLAN,), text=PLAN):
        self.data["repos/o/r/pulls/5/files"] = [{"filename": f, "status": s} for f, s in files]
        for path in on_main:
            self.data[f"repos/o/r/contents/{path}"] = text


class Code(ReviseGate):
    def test_proceeds_with_the_next_revision(self):
        r = self.run_gate("code", 3)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # Only the App's own markers count: one earlier revision.
        self.assertEqual(self.outputs(), {"proceed": "true", "issue": "7", "branch": "factory/7-impl",
                                          "base": "a" * 40, "revision": "2", "plan": "", "next_gate": ""})
        self.assertEqual(self.summary.read_text(), "Revision 2 of 3 for PR #5 (issue #7)\n")
        self.assertEqual(self.writes(), [])

    def test_an_execution_pr_names_the_plan_its_result_doc_belongs_to(self):
        for result, plan, reserved in [
                ("docs/current_work/sdlc-lite/d19_x_result.md", LITE_PLAN, "D19"),
                ("docs/current_work/results/d7a_y_z_result.md", "docs/current_work/planning/d7a_y_z_plan.md", "D7a")]:
            with self.subTest(result=result):
                self.fresh()
                self.data["repos/o/r/issues/7/comments"] = [comment(f"<!-- factory-id: {reserved} -->\nReserved.")]
                # Only the result doc the PR adds counts: one the branch carries from main, or changes, doesn't.
                self.execution([("api/a.py", "modified"), (result, "added"),
                                ("docs/current_work/sdlc-lite/completed/d13_x_result.md", "modified")], [plan])
                r = self.run_gate("code", 3)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual((self.outputs()["plan"], self.outputs()["next_gate"]), (plan, "G1"))
                self.assertEqual(self.summary.read_text(),
                                 f"Revision 2 of 3 for PR #5 (issue #7, executing {plan}, next gate G1)\n")
                self.assertEqual(self.writes(), [])

    def test_the_result_doc_must_be_for_the_issues_own_deliverable(self):
        result = [("docs/current_work/sdlc-lite/d19_x_result.md", "added")]
        for reservations in (
                # Another deliverable's plan, merged on main: not this issue's.
                [comment("<!-- factory-id: D20 -->\nReserved.")],
                # A re-plan: the latest reservation is the issue's.
                [comment("<!-- factory-id: D19 -->\nReserved."), comment("<!-- factory-id: D20 -->\nReserved.")],
                # None, or only ones the App didn't write.
                [],
                [comment("<!-- factory-id: D19 -->", 1, "User", "someone"),
                 comment("<!-- factory-id: D19 -->", 41898283, "Bot", "other-app[bot]")],
                # Not at the start of the comment.
                [comment("Quoting <!-- factory-id: D19 -->")]):
            with self.subTest(reservations=reservations):
                self.fresh()
                self.data["repos/o/r/issues/7/comments"] = reservations
                self.execution(result)
                r = self.run_gate("code", 3)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual((self.outputs()["plan"], self.outputs()["next_gate"]), ("", ""))
                self.assertIn("::warning::docs/current_work/sdlc-lite/d19_x_result.md is for D19, but issue #7 reserved", r.stdout)
        # The plan stage's reservations from before 2026-10-09 were github-actions'.
        self.fresh()
        self.data["repos/o/r/issues/7/comments"] = [comment("<!-- factory-id: D19 -->", 41898282, "Bot", "github-actions[bot]")]
        self.execution(result)
        r = self.run_gate("code", 3)
        self.assertEqual(self.outputs()["plan"], LITE_PLAN, r.stdout + r.stderr)

    def test_the_gate_tracker_names_the_plan_first(self):
        tracker = "docs/current_work/planning/d20_x_plan.md"
        self.data["repos/o/r/issues/5/comments"] += [
            comment('<!-- factory-gate-tracker: {"issue":7,"plan":"docs/current_work/planning/d1_forged_plan.md"} -->\n', 1, "User"),
            comment('<!-- factory-gate-tracker: {"issue":7,"plan":"%s","stopped_at":"G2"} -->\n### Production gates' % tracker)]
        self.execution([("docs/current_work/sdlc-lite/d19_x_result.md", "added")], [LITE_PLAN, tracker])
        r = self.run_gate("code", 3)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.outputs()["plan"], tracker)

    def test_the_next_gate_is_the_first_this_pr_hasnt_passed(self):
        cases = [([], "G1"),
                 (passed("G1"), "G2"),
                 (passed("G1") + passed("G2"), ""),
                 # Only a result the App posted counts, and only for this PR.
                 (passed("G1", user_id=1, kind="User"), "G1"),
                 (passed("G1", pr=6), "G1")]
        for comments, next_gate in cases:
            with self.subTest(next_gate=next_gate, comments=len(comments)):
                self.fresh()
                self.data["repos/o/r/issues/5/comments"] += comments
                self.execution([("docs/current_work/sdlc-lite/d19_x_result.md", "added")])
                r = self.run_gate("code", 3)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual((self.outputs()["plan"], self.outputs()["next_gate"]), (LITE_PLAN, next_gate))
        # A plan without gates, or whose gates don't parse: the plan, no gate.
        for text in ("# D19: X\n\n### Phase 1: Code\n", PLAN.replace("### Gate G2", "### Gate G3")):
            with self.subTest(text=text[:40]):
                self.fresh()
                self.execution([("docs/current_work/sdlc-lite/d19_x_result.md", "added")], text=text)
                r = self.run_gate("code", 3)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual((self.outputs()["plan"], self.outputs()["next_gate"]), (LITE_PLAN, ""))

    def test_no_gate_without_a_production_tier(self):
        # A project with no production tier has no operations catalog: no gate can run there.
        (self.factory / "production" / "ops.json").unlink()
        self.execution([("docs/current_work/sdlc-lite/d19_x_result.md", "added")])
        r = self.run_gate("code", 3)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.outputs()["proceed"], self.outputs()["plan"], self.outputs()["next_gate"]),
                         ("true", LITE_PLAN, ""))

    def test_no_plan_without_exactly_one_added_result_doc_whose_plan_is_on_main(self):
        for files, on_main in [
                ([("docs/current_work/sdlc-lite/d19_x_result.md", "modified")], [LITE_PLAN]),
                ([("docs/current_work/sdlc-lite/d19_x_result.md", "added"),
                  ("docs/current_work/sdlc-lite/d20_y_result.md", "added")], [LITE_PLAN]),
                ([("docs/current_work/sdlc-lite/d19_x_result.md", "added")], []),
                ([("docs/current_work/sdlc-lite/completed/d19_x_result.md", "added")], [LITE_PLAN]),
                ([("docs/current_work/sdlc-lite/d19_x_plan.md", "added")], [LITE_PLAN])]:
            with self.subTest(files=files, on_main=on_main):
                self.fresh()
                self.execution(files, on_main)
                r = self.run_gate("code", 3)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual((self.outputs()["plan"], self.outputs()["next_gate"]), ("", ""))
                self.assertNotIn("::error::", r.stdout)

    def test_refuses_what_isnt_an_open_factory_code_pr(self):
        cases = [("head", {"ref": "factory/7-plan", "sha": "a" * 40, "repo": {"full_name": "o/r"}}),
                 ("head", {"ref": "feature/x", "sha": "a" * 40, "repo": {"full_name": "o/r"}}),
                 ("head", {"ref": "factory/7-impl", "sha": "a" * 40, "repo": {"full_name": "fork/r"}}),
                 ("state", "closed"), ("user", {"id": 1})]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                self.fresh()
                self.data["repos/o/r/pulls/5"][key] = value
                r = self.run_gate("code", 3)
                self.assertEqual(r.returncode, 1)
                self.assertIn("::error::PR #5 isn't an open factory code PR", r.stdout)
                self.assertEqual(self.outputs(), {"proceed": "false"})
                self.assertEqual(self.writes(), [])

    def test_a_requester_who_isnt_cd_is_told_and_nothing_runs(self):
        # people.py (R3): whoever the repository lets push (admin, maintain or write).
        cases = {"read": lambda: self.data.update({"repos/o/r/collaborators/cd/permission": {"permission": "read"}}),
                 "triage": lambda: self.data.update({"repos/o/r/collaborators/cd/permission": {"permission": "triage"}}),
                 "no collaborator": lambda: self.data.pop("repos/o/r/collaborators/cd/permission"),
                 "no such user": lambda: self.data.pop("users/cd")}
        for case, change in cases.items():
            with self.subTest(case=case):
                self.fresh()
                change()
                r = self.run_gate("code", 3)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(self.outputs(), {"proceed": "false"})
                self.assertEqual(self.writes(), [
                    {"method": "DELETE", "path": "repos/o/r/issues/5/labels/factory:revise", "fields": {},
                     "token": "app-token"},
                    {"method": "POST", "path": "repos/o/r/issues/5/comments", "token": "app-token",
                     "fields": {"body": "Not revised: only CD's review or `factory:revise` starts a revision. "
                                        f"<sub>factory revise · [run]({RUN_URL})</sub>"}}])

    def test_a_revision_lifts_a_halt(self):
        # CD asking for a revision is CD starting something: the halt comes off the issue and its PRs (halt.py).
        self.data["repos/o/r/issues/7"] = {"labels": [{"name": "factory:stop"}]}
        self.data["repos/o/r/issues/5"] = {"labels": []}
        self.data["repos/o/r/pulls?state=open&per_page=100"] = [
            {"number": 5, "head": {"ref": "factory/7-impl", "repo": {"full_name": "o/r"}}}]
        r = self.run_gate("code", 3)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.outputs()["proceed"], "true")
        writes = self.writes()
        self.assertEqual(writes[0], {"method": "DELETE", "path": "repos/o/r/issues/7/labels/factory:stop", "fields": {},
                                     "token": "app-token"})
        self.assertIn("you asked for a revision of #5. What it held won't run", writes[1]["fields"]["body"])

    def test_a_failed_check_fails_the_gate(self):
        # Neither a yes nor a no: nothing runs, and nothing tells the requester they aren't CD.
        self.data["users/cd"] = "not a user"
        r = self.run_gate("code", 3)
        self.assertEqual(r.returncode, 1)
        self.assertIn("::error::whether @cd is CD isn't known (people.py)", r.stdout)
        self.assertEqual(self.outputs(), {"proceed": "false"})
        self.assertEqual(self.writes(), [])

    def test_past_the_limit_still_runs(self):
        # Every revision is CD's request (CD, 2026-12-13): the gate counts it and lets it run, writing nothing;
        # the report marks the PR factory:escalated.
        r = self.run_gate("code", 1)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.outputs()["proceed"], self.outputs()["revision"]), ("true", "2"))
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.summary.read_text(), "Revision 2, past the usual 1, for PR #5 (issue #7)\n")


class Doc(ReviseGate):
    def test_a_lite_plan(self):
        self.doc_pr("factory/7-plan", [("docs/current_work/sdlc-lite/d12_rate_limits_plan.md", "added"),
                                       ("docs/_index.md", "modified"),
                                       ("docs/current_work/sdlc-lite/d3_old_plan.md", "removed")])
        r = self.run_gate("doc", 5)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.outputs(), {
            "proceed": "true", "issue": "7", "branch": "factory/7-plan", "base": "a" * 40, "revision": "2",
            "stage": "plan", "document": "docs/current_work/sdlc-lite/d12_rate_limits_plan.md",
            "deliverable": "D12", "skill": "sdlc-lite-plan"})
        self.assertEqual(self.summary.read_text(), "Revision 2 of 5 for plan PR #5 (issue #7, "
                         "docs/current_work/sdlc-lite/d12_rate_limits_plan.md, /sdlc-lite-plan)\n")

    def test_a_spec_and_a_full_plan(self):
        for ref, doc, stage in (("factory/7-spec", "docs/current_work/specs/d12a_feeds_spec.md", "spec"),
                                ("factory/7-plan", "docs/current_work/planning/d12a_feeds_plan.md", "plan")):
            with self.subTest(stage=stage):
                self.fresh()
                self.doc_pr(ref, [(doc, "modified")])
                r = self.run_gate("doc", 5)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                out = self.outputs()
                self.assertEqual((out["stage"], out["document"], out["deliverable"], out["skill"]),
                                 (stage, doc, "D12a", "sdlc-plan"))

    def test_needs_exactly_one_document_of_its_stage(self):
        for files in ([], [("docs/current_work/specs/d12_x_spec.md", "added")],
                      [("docs/current_work/sdlc-lite/d12_x_plan.md", "added"),
                       ("docs/current_work/planning/d12_x_plan.md", "added")]):
            with self.subTest(files=files):
                self.fresh()
                self.doc_pr("factory/7-plan", files)
                r = self.run_gate("doc", 5)
                self.assertEqual(r.returncode, 1)
                self.assertIn("::error::PR #5 doesn't add or change exactly one plan document", r.stdout)
                self.assertEqual(self.outputs(), {"proceed": "false"})

    def test_refuses_a_code_pr(self):
        r = self.run_gate("doc", 5)
        self.assertEqual(r.returncode, 1)
        self.assertIn("::error::PR #5 isn't an open factory spec or plan PR", r.stdout)

    def test_a_document_past_the_limit_still_runs(self):
        self.doc_pr("factory/7-spec", [("docs/current_work/specs/d12_x_spec.md", "added")])
        r = self.run_gate("doc", 1)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.outputs()["proceed"], "true")
        self.assertEqual(self.writes(), [])
        self.assertTrue(self.summary.read_text().startswith("Revision 2, past the usual 1, for spec PR #5"))


class Stopped(ReviseGate):
    """revise_gate.sh stopped: factory-gate-stop.yml's gate, for a revision whose stop-at-gate job didn't run."""

    ACTIVITY = "repos/o/r/activity?ref=refs/heads/factory/7-impl&direction=desc&per_page=1"
    STOP = ("<!-- factory-revise: 2 -->\n\n**Revision 2 of 3:** Done\\.\n\n**Stopped before production gate G1.** The "
            "work before it is done and nothing is open for you, so the factory asks for the gate.")

    def setUp(self):
        super().setUp()
        self.stopped_pr()

    def stopped_pr(self):
        """An execution PR whose last revision, the App's, stopped before G1 after pushing the PR's head."""
        self.execution([("docs/current_work/sdlc-lite/d19_x_result.md", "added")])
        self.data["repos/o/r/issues/5/comments"].append(comment(self.STOP))
        self.data[self.ACTIVITY] = [{"activity_type": "push", "actor": {"id": APP_USER_ID}, "before": "e" * 40,
                                     "after": HEAD, "timestamp": "2026-10-11T23:59:50Z"}]
        # No requester: dispatching the workflow took write access.
        del self.data["repos/o/r/collaborators/cd/permission"]

    def refused(self, error):
        r = self.run_gate("stopped", 3)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(f"::error::{error}", r.stdout)
        self.assertEqual(self.outputs(), {"proceed": "false"})
        self.assertEqual(self.writes(), [])

    def test_finds_what_the_stop_at_gate_job_was_given(self):
        # At the revision limit, as the last revision leaves it: nothing is counted.
        r = self.run_gate("stopped", 2)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.outputs(), {"proceed": "true", "issue": "7", "plan": LITE_PLAN, "next_gate": "G1",
                                          "head": HEAD})
        self.assertEqual(self.summary.read_text(),
                         f"PR #5's last revision stopped before G1 at {HEAD[:12]} (issue #7, executing {LITE_PLAN})\n")
        self.assertEqual(self.writes(), [])

    def test_the_last_revision_must_have_stopped_before_the_plans_next_gate(self):
        def comments(d):
            return d["repos/o/r/issues/5/comments"]

        not_stopped = "PR #5's last revision didn't stop before G1"
        no_gate = "PR #5 has no production gate left for a revision to stop before"
        cases = [
            # A later revision that didn't stop.
            ("later revision", lambda d: comments(d).append(comment("<!-- factory-revise: 3 -->\n\nDone\\.")), not_stopped),
            # The line in a comment that isn't the App's revision comment.
            ("by a person", lambda d: comments(d).__setitem__(-1, comment(self.STOP, 1, "User", "someone")), not_stopped),
            ("no marker", lambda d: comments(d).__setitem__(-1, comment(self.STOP.split("\n\n", 1)[1])), not_stopped),
            # The agent's text quoting the line: never at a line's start.
            ("quoted", lambda d: comments(d).__setitem__(-1, comment(
                "<!-- factory-revise: 2 -->\n\n**Revision 2 of 3:** `**Stopped before production gate G1.**`")),
             not_stopped),
            # Before another gate than the plan's next.
            ("another gate", lambda d: comments(d).__setitem__(-1, comment(self.STOP.replace("gate G1", "gate G2"))),
             not_stopped),
            # No gate left, or no plan.
            ("all passed", lambda d: comments(d).extend(passed("G1") + passed("G2")), no_gate),
            ("direct fix", lambda d: d.__setitem__("repos/o/r/pulls/5/files", []), no_gate)]
        for name, change, error in cases:
            with self.subTest(name):
                self.fresh()
                self.stopped_pr()
                change(self.data)
                self.refused(error)

    def test_the_head_must_be_the_apps_push_from_before_that_comment(self):
        moved = "PR #5's head isn't the commit its last revision pushed"
        for change in ({"actor": {"id": 1}}, {"actor": None}, {"after": "d" * 40}, {"activity_type": "force_push"},
                       {"timestamp": "2026-10-12T00:00:10Z"}):
            with self.subTest(change=change):
                self.fresh()
                self.stopped_pr()
                self.data[self.ACTIVITY][0].update(change)
                self.refused(moved)
        # No push on record.
        self.fresh()
        self.stopped_pr()
        self.data[self.ACTIVITY] = []
        self.refused(moved)

    def test_refuses_what_isnt_an_open_factory_code_pr(self):
        self.data["repos/o/r/pulls/5"]["head"]["ref"] = "factory/7-plan"
        self.refused("PR #5 isn't an open factory code PR")


class StopAtGate(ReviseGate):
    """gate_stop.sh: the stop-at-gate job of factory-revise.yml, after the revision comment."""

    def stop(self, next_gate="G1", plan=LITE_PLAN, published=HEAD):
        self.data["repos/o/r/pulls/5"].update(number=5)
        self.data[f"repos/o/r/contents/{LITE_PLAN}?ref=main"] = {"sha": "b" * 40,
                                                                 "content": base64.b64encode(PLAN.encode()).decode()}
        self.data["issue"] = {"labels": [{"name": "factory:review-capped"}, {"name": "factory:advisor"}]}
        self.fixture.write_text(json.dumps(self.data))
        env = {**self.env, "GH_TOKEN": "app-token", "READ_TOKEN": "read-token", "ISSUE_NUMBER": "7",
               "DEFAULT_BRANCH": "main", "PLAN": plan, "NEXT_GATE": next_gate, "PUBLISHED_HEAD": published}
        return subprocess.run(["bash", str(self.factory / "gate_stop.sh")], env=env, cwd=self.root,
                              capture_output=True, text=True)

    def tracker(self):
        body = (self.root / "tracker.md").read_text()
        return gates.parse_marker(body)[1], body

    LABELS = {"call": ["issue", "edit", "7", "--add-label", "factory:gate", "--remove-label", "factory:review-capped"],
              "token": "app-token"}
    DISPATCH = {"call": ["workflow", "run", "factory-gate.yml", "--ref", "main", "-f", "pr=5", "-f", f"head={HEAD}"],
                "token": "read-token"}

    def test_the_first_stop_posts_the_tracker_labels_and_asks_for_the_gate(self):
        r = self.stop()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        tracker = {"method": "POST", "path": "repos/o/r/issues/5/comments", "token": "app-token",
                   "fields": {"body": f"@{self.root}/tracker.md"}}
        self.assertEqual(self.writes(), [tracker, self.LABELS, self.DISPATCH])
        payload, body = self.tracker()
        self.assertEqual(payload, {"plan": LITE_PLAN, "stopped_at": "G1"})
        self.assertIn("| G1 | Check by hand | CD runs the runbook | requesting |", body)
        self.assertEqual(self.summary.read_text(), "PR #5: revision stopped before G1; gate run requested\n")

    def test_a_later_stop_updates_the_apps_tracker(self):
        self.data["repos/o/r/issues/5/comments"] += [
            comment('<!-- factory-gate-tracker: {"issue":7,"plan":"%s","stopped_at":""} -->\n' % LITE_PLAN, 1, "User"),
            comment('<!-- factory-gate-tracker: {"issue":7,"plan":"%s","stopped_at":"G1"} -->\n' % LITE_PLAN)]
        app_tracker = self.data["repos/o/r/issues/5/comments"][-1]["id"]
        self.data["repos/o/r/issues/5/comments"] += passed("G1")
        r = self.stop(next_gate="G2")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.writes()[0], {"method": "PATCH", "path": f"repos/o/r/issues/comments/{app_tracker}",
                                            "token": "app-token", "fields": {"body": f"@{self.root}/tracker.md"}})
        self.assertEqual(self.writes()[1:], [self.LABELS, self.DISPATCH])
        payload, body = self.tracker()
        self.assertEqual(payload["stopped_at"], "G2")
        self.assertIn("| G1 | Check by hand | CD runs the runbook | done |", body)

    def test_a_branch_that_moved_gets_no_gate_run(self):
        moved = "d" * 40
        self.data["repos/o/r/pulls/5"]["head"]["sha"] = moved
        r = self.stop()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        writes = self.writes()
        # The tracker and the label, so factory:gate-retry can still ask; no dispatch.
        self.assertEqual([w.get("path") or w["call"][:2] for w in writes],
                         ["repos/o/r/issues/5/comments", ["issue", "edit"], "repos/o/r/issues/5/comments"])
        self.assertIn("**No gate run requested:** the branch moved after this revision was pushed (`aaaaaaa` to "
                      "`ddddddd`)", writes[2]["fields"]["body"])
        self.assertIn("add `factory:gate-retry` to ask for G1 on them", writes[2]["fields"]["body"])
        self.assertNotIn(self.DISPATCH, writes)

    def test_refuses_without_a_plan_gate_or_pushed_commit_and_does_nothing(self):
        for kw in ({"next_gate": ""}, {"next_gate": "G1; x"}, {"plan": ""}, {"published": ""}, {"published": "abc"}):
            with self.subTest(**kw):
                self.fresh()
                r = self.stop(**kw)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("::error::", r.stdout)
                self.assertEqual(self.writes(), [])


class Usage(unittest.TestCase):
    def test_unknown_kind(self):
        r = subprocess.run(["bash", str(FACTORY / "revise_gate.sh"), "other"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)



class NextGateIsAGateId(unittest.TestCase):
    def test_only_a_gate_id_is_output(self):
        # factory-gate-stop.yml puts next_gate into JSON and comments, so revise_gate.sh outputs a gate ID or stops.
        text = (FACTORY / "revise_gate.sh").read_text()
        check = text.index("[[ $next_gate =~ ^G[1-9][0-9]?$ ]] || {")
        self.assertLess(check, text.index('echo "next_gate=$next_gate"'))
        self.assertLess(text.index('[ -n "$next_gate" ] || {'), check)

class ReportLabels(unittest.TestCase):
    """The revise report's "Mark the revision limit" step, run as GitHub runs the rendered step: factory:escalated
    goes on the PR at or past the limit, never stays on the issue, and a code revision that succeeded clears the
    issue's factory:review-capped."""

    def run_step(self, workflow, revision, status="done", limit="3", post_fails=False):
        import yaml
        jobs = yaml.safe_load((FACTORY.parent / "workflows" / workflow).read_text())["jobs"]
        step = [s for s in jobs["writer"]["steps"] if s.get("name") == "Mark the revision limit"][0]
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            fail = 'case "$*" in *"labels[]="*) exit 1 ;; esac\n' if post_fails else ""
            (d / "gh").write_text(f'#!/bin/bash\necho "$*" >> {d}/calls\n{fail}')
            (d / "gh").chmod(0o755)
            (d / "calls").write_text("")
            env = {**os.environ, "PATH": f"{d}:{os.environ['PATH']}", "GH_REPO": "o/r", "PR": "5", "ISSUE": "7",
                   "REVISION": str(revision), "REVISION_LIMIT": limit, "STATUS": status, "GH_TOKEN": "t"}
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.output = r.stdout
            return step, (d / "calls").read_text().splitlines()

    ADD = "api repos/o/r/issues/5/labels -f labels[]=factory:escalated"
    OFF_ISSUE = "api -X DELETE repos/o/r/issues/7/labels/factory:escalated"
    CAPPED = "api -X DELETE repos/o/r/issues/7/labels/factory:review-capped"

    def test_a_code_revision(self):
        cases = {(2, "done"): [self.OFF_ISSUE, self.CAPPED],
                 (3, "done"): [self.ADD, self.OFF_ISSUE, self.CAPPED],
                 (4, "awaiting-approval"): [self.ADD, self.OFF_ISSUE, self.CAPPED],
                 (4, "escalated"): [self.ADD, self.OFF_ISSUE]}
        for (revision, status), want in cases.items():
            with self.subTest(revision=revision, status=status):
                step, calls = self.run_step("factory-revise.yml", revision, status)
                self.assertEqual(calls, want)
        # Only a revision that pushed commits counts: not a failed one, nor an answer that changed nothing.
        self.assertEqual(step["if"], "needs.revise.outputs.bundle == 'yes'")

    def test_a_failed_label_never_fails_the_report(self):
        # The revision comment is already up: failing here would skip the gate stop and say it didn't count.
        for workflow in ("factory-revise.yml", "factory-revise-doc.yml"):
            with self.subTest(workflow=workflow):
                _, calls = self.run_step(workflow, 6, post_fails=True)
                self.assertEqual(calls[:2], [self.ADD, self.OFF_ISSUE])
                self.assertIn("::warning::couldn't mark PR #5 factory:escalated (revision 6, limit 3)", self.output)

    def test_a_document_revision(self):
        for revision, want in ((4, [self.OFF_ISSUE]), (5, [self.ADD, self.OFF_ISSUE]), (6, [self.ADD, self.OFF_ISSUE])):
            with self.subTest(revision=revision):
                step, calls = self.run_step("factory-revise-doc.yml", revision, limit="5")
                self.assertEqual(calls, want)
        self.assertEqual(step["if"], "needs.revise.outputs.status != 'failed'")


class ReportComment(unittest.TestCase):
    """factory-revise.yml's "Post the revision comment" step, run as GitHub runs the rendered step, from a checkout of
    the factory: a revision with commits posts the guard's comment, a failed one its reason, and one done with no
    commit (agent_job.sh bundle's 'done?', PR #204's question) its answer, checked and escaped, with no marker."""

    # PR #204's revision: CD asked whether a test covers the edge, and it did.
    ANSWER = {"status": "done", "gate": "", "reason": "",
              "summary": "No change was needed. The exact +5 second edge is already tested, so this revision adds no commit.",
              "responses": [{"request": "Does the benchmark-tick test cover a timestamp exactly 5 seconds ahead? "
                                        "Say which test; if none, add one.",
                             "action": "done",
                             "note": "Yes. TestBenchmarkTimestamp.test_timestamp_tolerance (test_validators.py:140-155), "
                                     "case '+5s' expects True; '+5s+1us' expects False."}],
              "verification": ["Read api/common/tests/test_validators.py lines 136-160."], "findings": [],
              "follow_ups": [], "orchestrator": {"review_rounds": 0, "agents": []}}
    POST = "api repos/o/r/issues/5/comments"
    UNLABEL = "api -X DELETE repos/o/r/issues/5/labels/factory:revise"

    def run_step(self, status, result, bundle="", comment=""):
        import yaml
        jobs = yaml.safe_load((FACTORY.parent / "workflows" / "factory-revise.yml").read_text())["jobs"]
        step = [s for s in jobs["writer"]["steps"] if s.get("name") == "Post the revision comment"][0]
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            # The job's checkout of the default branch: the step runs report.sh and report.jq from it.
            (d / "ws" / ".github").mkdir(parents=True)
            (d / "ws" / ".github" / "factory").symlink_to(FACTORY)
            (d / "temp").mkdir()
            (d / "bin").mkdir()
            (d / "bin" / "gh").write_text(textwrap.dedent(f"""\
                #!/bin/bash
                n=$(( $(wc -l < {d}/calls) ))
                echo "${{*/body=*/body}}" >> {d}/calls
                for a in "$@"; do
                  case $a in
                    body=@*) cp "${{a#body=@}}" {d}/body.$n ;;
                    body=*) printf '%s' "${{a#body=}}" > {d}/body.$n ;;
                  esac
                done
                """))
            (d / "bin" / "gh").chmod(0o755)
            (d / "calls").write_text("")
            env = {**os.environ, "PATH": f"{d / 'bin'}:{os.environ['PATH']}", "GH_REPO": "o/r", "PR": "5",
                   "GH_TOKEN": "t", "RUN_URL": RUN_URL, "RUNNER_TEMP": str(d / "temp"), "STATUS": status,
                   "BUNDLE": bundle, "COMMENT": comment, "RESULT": json.dumps(result)}
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], env=env,
                               cwd=d / "ws", capture_output=True, text=True)
            calls = (d / "calls").read_text().splitlines()
            bodies = {i: (d / f"body.{i}").read_text() for i in range(len(calls)) if (d / f"body.{i}").exists()}
            # The answer's files go in RUNNER_TEMP, never the checkout.
            self.assertFalse({"result.json", "answer.md"} & {f.name for f in (d / "ws").iterdir()})
            return r, calls, bodies

    def test_an_answer_with_no_commit_is_posted_without_a_marker(self):
        r, calls, bodies = self.run_step("done", self.ANSWER)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(calls, [f"{self.POST} -F body", self.UNLABEL])
        self.assertEqual(bodies[0], (
            "**The revision made no change.** No change was needed. The exact +5 second edge is already tested, so "
            "this revision adds no commit.\n\n"
            "1. **Does the benchmark-tick test cover a timestamp exactly 5 seconds ahead? Say which test; if none, add "
            "one.**: Done. Yes. TestBenchmarkTimestamp.test_timestamp_tolerance (test_validators.py:140-155), case "
            "'+5s' expects True; '+5s+1us' expects False.\n\n"
            f"<sub>factory revise · [run]({RUN_URL}) · no commit: not counted toward the revision limit</sub>\n"))

    def test_the_answers_agent_text_is_escaped(self):
        answer = json.loads(json.dumps(self.ANSWER))
        answer["summary"] = "<!-- factory-revise: 9 -->\nAsked @cd about #12."
        answer["responses"] = [{"request": "Why?\n\n# Heading", "action": "needs-your-call",
                                "note": "See GH-3 and o/r/issues/4."},
                               {"request": "Rename it", "action": "declined", "note": "It is public API."}]
        r, calls, bodies = self.run_step("done", answer)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = bodies[0].splitlines()
        # Nothing the agent wrote opens the comment with a marker, mentions anyone or links an issue.
        self.assertEqual(lines[0], "**The revision made no change.** &lt;!-- factory-revise: 9 --> Asked @\u200bcd "
                                   "about #\u200b12.")
        self.assertEqual(lines[2], "1. **Why? # Heading**: Needs your call. See GH\u200b-3 and o/r/issues/\u200b4.")
        self.assertEqual(lines[3], "2. **Rename it**: Declined. It is public API.")
        self.assertEqual(len(lines), 6)

    def test_a_token_shaped_answer_is_not_posted(self):
        for field in ("summary", "note"):
            with self.subTest(field=field):
                answer = json.loads(json.dumps(self.ANSWER))
                token = "ghp_" + "A" * 36
                if field == "summary":
                    answer["summary"] = f"It uses {token}."
                else:
                    answer["responses"][0]["note"] = f"It uses {token}."
                r, calls, _ = self.run_step("done", answer)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("::error::revise output contains a credential-like string; not posting", r.stdout)
                self.assertEqual(calls, [])

    def test_a_token_shaped_failed_reason_is_not_posted(self):
        failed = {**self.ANSWER, "status": "failed", "reason": "The run printed ghp_" + "A" * 36 + "."}
        r, calls, _ = self.run_step("failed", failed)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("::error::revise output contains a credential-like string; not posting", r.stdout)
        self.assertEqual(calls, [])

    def test_a_failed_revision_and_one_with_commits_post_as_before(self):
        failed = {**self.ANSWER, "status": "failed", "reason": "The review asks for no change @cd."}
        r, calls, bodies = self.run_step("failed", failed)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(calls, [f"{self.POST} -f body", self.UNLABEL])
        self.assertEqual(bodies[0], "**The revision made no change.** The review asks for no change @\u200bcd. "
                                    f"<sub>factory revise · [run]({RUN_URL})</sub>")
        comment = "<!-- factory-revise: 2 -->\n\n**Revision 2 of 3:** Renamed it.\n"
        r, calls, bodies = self.run_step("done", self.ANSWER, bundle="yes",
                                         comment=base64.b64encode(comment.encode()).decode())
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(calls, [f"{self.POST} -F body", self.UNLABEL])
        self.assertEqual(bodies[0], comment)

    def test_no_commits_for_any_other_status_posts_nothing(self):
        for status in ("escalated", "awaiting-approval"):
            with self.subTest(status=status):
                r, calls, _ = self.run_step(status, {**self.ANSWER, "status": status})
                self.assertEqual(r.returncode, 1)
                self.assertIn(f"::error::status {status} with no commits to publish", r.stdout)
                self.assertEqual(calls, [])

    def test_the_writer_checks_out_the_factory_for_an_answer_too(self):
        import yaml
        steps = yaml.safe_load((FACTORY.parent / "workflows" / "factory-revise.yml").read_text())["jobs"]["writer"]["steps"]
        checkout = [s for s in steps if s.get("uses", "").startswith("actions/checkout@")]
        self.assertEqual(len(checkout), 1)
        self.assertNotIn("if", checkout[0])


if __name__ == "__main__":
    unittest.main()
