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
import markers  # noqa: E402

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
        # A dispatch GitHub refuses, when the case names its workflow.
        sys.exit(1 if args[:3] == ["workflow", "run", os.environ.get("FAKE_GH_REFUSE", "")] else 0)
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
        # What GitHub answers a new comment with, through the caller's --jq (reply_act.py reads its ID).
        print(subprocess.run(["jq", "-r", jq], input='{"id": 4242}', capture_output=True, text=True,
                             check=True).stdout.strip() if jq else "{}")
        sys.exit(0)
    data = json.load(open(os.environ["FAKE_GH_FIXTURE"]))
    if path not in data and path and "?" in path:
        # A fixture names a path without its query (per_page=100, state=open) unless it needs one.
        path = path.split("?")[0]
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
        # reply_state.py's requests has its own tests (test_reply_state.py); here it's a stub that logs its call and
        # gives the requests the case sets.
        self.rs_log = self.root / "reply_state.log"
        (self.factory / "reply_state.py").write_text(
            "import json, os, sys\n"
            "open(os.environ['FAKE_RS_LOG'], 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
            "print(os.environ['FAKE_REQUESTS'])\n")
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
                    "GITHUB_STEP_SUMMARY": str(self.summary), "FAKE_RS_LOG": str(self.rs_log),
                    "FAKE_REQUESTS": json.dumps({"requests": [{"kind": "review", "id": 9}], "ids": {"review": [9]},
                                                 "cutoff": "2026-12-14T10:00:00Z"})}
        self.fresh()

    def fresh(self):
        """A new case: no calls logged, no outputs, the default fixture (an open factory code PR, one
        earlier revision by the App, and markers by others that don't count)."""
        for f in (self.log, self.output, self.summary, self.rs_log):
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
                                          "base": "a" * 40, "revision": "2", "plan": "", "next_gate": "",
                                          "requests": "review:9", "cutoff": "2026-12-14T10:00:00Z",
                                          "merge_first": "no"})
        self.assertEqual(self.summary.read_text(), "Revision 2 of 3 for PR #5 (issue #7)\n")
        self.assertEqual(self.writes(), [])
        # The requests by ID, read once, with the cutoff capped at now.
        self.assertEqual([json.loads(l) for l in self.rs_log.read_text().splitlines()],
                         [["requests", "5", "--cap", "now"]])

    def test_a_revision_into_the_default_branch_merges_it_first_unless_the_factory_carries_it_on(self):
        self.env["DEFAULT_BRANCH"] = "main"
        self.data["repos/o/r/pulls/5"]["base"] = {"ref": "main"}
        r = self.run_gate("code", 3)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.outputs()["merge_first"], "yes")
        # Its head is where implement carries it on from (the newest unfinished record's): a merge would strand that.
        record = markers.marker("unfinished", {"v": 1, "pr": 5, "head": "a" * 40, "run": 9, "left": "the rest"})
        self.fresh()
        self.env["DEFAULT_BRANCH"] = "main"
        self.data["repos/o/r/pulls/5"]["base"] = {"ref": "main"}
        self.data["repos/o/r/issues/7/comments"].append(comment(record + "\nUnfinished."))
        r = self.run_gate("code", 3)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.outputs()["merge_first"], "continuation")
        # An execution whose plan can't be read: whether its head is a finished gate's isn't known.
        self.fresh()
        self.env["DEFAULT_BRANCH"] = "main"
        self.data["repos/o/r/pulls/5"]["base"] = {"ref": "main"}
        self.execution([("docs/current_work/sdlc-lite/d19_x_result.md", "added")], on_main=())
        r = self.run_gate("code", 3)
        self.assertEqual((r.returncode, self.outputs()["merge_first"]), (0, "continuation"), r.stdout + r.stderr)
        # Into another branch: the default branch's commits don't belong there.
        self.fresh()
        self.data["repos/o/r/pulls/5"]["base"] = {"ref": "release"}
        r = self.run_gate("code", 3)
        self.assertEqual((r.returncode, self.outputs()["merge_first"]), (0, "no"), r.stdout + r.stderr)

    def test_the_handlers_claim_is_what_it_answers(self):
        self.env["CLAIM"] = "901"
        r = self.run_gate("code", 3)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([json.loads(l) for l in self.rs_log.read_text().splitlines()],
                         [["requests", "5", "--claim", "901", "--cap", "now"]])

    def test_nothing_left_to_revise_says_so_and_starts_nothing(self):
        # CD's factory:revise after the reply handler already revised for the same comment: no failure, one line.
        self.env["FAKE_REQUESTS"] = json.dumps({"requests": [], "ids": {}, "cutoff": "2026-12-14T10:00:00Z"})
        self.data["repos/o/r/issues/7"] = {"labels": [{"name": "factory:pause"}]}
        r = self.run_gate("code", 3)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.outputs(), {"proceed": "false"})
        self.assertIn("Nothing new to revise on PR #5", self.summary.read_text())
        # The label comes off and the PR hears why, once; the halt stays, since nothing started.
        writes = self.writes()
        self.assertEqual([(w.get("method"), w.get("path")) for w in writes],
                         [("DELETE", "repos/o/r/issues/5/labels/factory:revise"), ("POST", "repos/o/r/issues/5/comments")])
        self.assertIn("Nothing to revise", writes[1]["fields"]["body"])

    def test_a_failed_read_of_the_requests_fails_the_gate(self):
        (self.factory / "reply_state.py").write_text("import sys\nsys.exit(2)\n")
        r = self.run_gate("code", 3)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.outputs(), {"proceed": "false"})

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

    def test_a_comment_with_a_line_separator_doesnt_hide_the_tracker(self):
        # jq prints U+2028, U+0085 and U+2029 as they are: CD's comment is one comment, and the tracker still names the
        # plan (once, the read failed and the result doc's sibling stood in for it).
        tracker = "docs/current_work/planning/d20_x_plan.md"
        self.data["repos/o/r/issues/5/comments"] += [
            comment("first\u2028second\u0085third\u2029fourth", 1, "User", "cd"),
            comment('<!-- factory-gate-tracker: {"issue":7,"plan":"%s"} -->\n### Production gates' % tracker)]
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
        for text, unknown in (("# D19: X\n\n### Phase 1: Code\n", None),
                              (PLAN.replace("### Gate G2", "### Gate G3"), "yes")):
            with self.subTest(text=text[:40]):
                self.fresh()
                self.execution([("docs/current_work/sdlc-lite/d19_x_result.md", "added")], text=text)
                r = self.run_gate("code", 3)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual((self.outputs()["plan"], self.outputs()["next_gate"]), (LITE_PLAN, ""))
                # Gates it couldn't read: whether one is left isn't known, so a carry-on never marks the PR ready.
                self.assertEqual(self.outputs().get("gates_unknown"), unknown)

    def test_it_says_when_execution_is_stopped_at_that_gate_already(self):
        def stopped(gate, user=APP_USER_ID, kind="Bot"):
            return comment(gates.marker(gates.TRACKER, {"plan": LITE_PLAN, "stopped_at": gate}) + "\nhuman text", user, kind)

        def asked(gate):
            # As the factory posts it: the marker holds only these of the request.
            name, payload = gates.parse_marker(passed(gate)[0]["body"])
            payload["request"] = {k: payload["request"][k] for k in ("attempt", "digest", "gate", "kind")}
            return comment(gates.marker(name, payload) + "\nhuman text")
        digest = gates.parse_marker(asked("G1")["body"])[1]["request"]["digest"]
        rejected = comment(gates.marker(gates.RESULT, {"digest": digest, "status": "rejected", "unsigned": True}) + "\nhuman text")
        for name, comments, want in (
                ("never stopped", [], ("G1", None)),
                ("waiting", [stopped("G1"), asked("G1")], ("G1", "yes")),
                ("rejected", [stopped("G1"), asked("G1"), rejected], ("G1", "yes")),
                # No request to be found: a release gate's is its release PR, and one can fail to be built.
                ("stopped, nothing asked", [stopped("G1")], ("G1", "yes")),
                # Past G1 and not at G2 yet: the work before G2 may be unfinished.
                ("on to the next", [stopped(""), *passed("G1")], ("G2", None)),
                ("a tracker left at the last", [stopped("G1"), *passed("G1")], ("G2", None)),
                ("stopped at the next", [stopped("G2"), *passed("G1"), asked("G2")], ("G2", "yes")),
                ("all passed", [stopped(""), *passed("G1"), *passed("G2")], ("", None)),
                ("by someone else", [stopped("G1", 1, "User")], ("G1", None))):
            with self.subTest(name):
                self.fresh()
                self.data["repos/o/r/issues/5/comments"] += comments
                self.execution([("docs/current_work/sdlc-lite/d19_x_result.md", "added")])
                r = self.run_gate("code", 3)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual((self.outputs()["next_gate"], self.outputs().get("gate_asked")), want)

    def test_no_gate_without_a_production_tier(self):
        # A project with no production tier has no operations catalog: no gate can run there.
        (self.factory / "production" / "ops.json").unlink()
        self.execution([("docs/current_work/sdlc-lite/d19_x_result.md", "added")])
        r = self.run_gate("code", 3)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.outputs()["proceed"], self.outputs()["plan"], self.outputs()["next_gate"],
                          self.outputs().get("gates_unknown")), ("true", LITE_PLAN, "", None))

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

    def test_a_claimed_revision_holds_under_a_newer_halt(self):
        # The reply handler claimed CD's reply, then CD stopped the issue: an older reply never lifts a newer halt.
        # The revision is held (lifting the halt re-runs it), and the halt stays.
        self.env.update(CLAIM="901", GITHUB_RUN_ID="4444")
        self.data["repos/o/r/issues/7"] = {"labels": [{"name": "factory:stop"}]}
        r = self.run_gate("code", 3)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.outputs(), {"proceed": "false"})
        writes = self.writes()
        # On the issue, with the marker the lift reads; and on the PR, where CD's reply and the claim are (nothing waits
        # in silence, CD, 2026-12-15).
        self.assertEqual([(w["method"], w["path"]) for w in writes], [("POST", "repos/o/r/issues/7/comments"),
                                                                      ("POST", "repos/o/r/issues/5/comments")])
        self.assertIn('factory-held: {"workflow":"factory-revise.yml","item":5,"run":4444}', writes[0]["fields"]["body"])
        self.assertIn("Held: `factory-revise.yml` for this PR didn't start, since #7 is under `factory:stop`.",
                      writes[1]["fields"]["body"])
        self.assertIn("Held: #7 is under factory:stop.", self.summary.read_text())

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
            "deliverable": "D12", "skill": "sdlc-lite-plan", "requests": "review:9",
            "cutoff": "2026-12-14T10:00:00Z", "merge_first": "no"})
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


class Resolve(ReviseGate):
    """revise_gate.sh resolve (process/factory.md § Resolving conflicts): a code PR to merge the default branch into, with
    no requester and no revision counted, unless a hold applies: a production gate to pass, a halt, another revise run
    of the PR. A hold posts one notice per PR head and reason, with a factory-resolve marker; --check posts nothing."""

    RUNS = "repos/o/r/actions/workflows/factory-revise.yml/runs"

    def setUp(self):
        super().setUp()
        # The gate job's checkout of the default branch: the notice names its head.
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-q", "--allow-empty", "-m", "main"],
                       cwd=self.root, check=True)
        self.main = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root, capture_output=True, text=True,
                                   check=True).stdout.strip()
        self.data[self.RUNS] = {"workflow_runs": [{"id": 1, "display_title": "factory-revise: PR #5 claim-resolve"}]}
        self.data["repos/o/r/pulls/5"]["base"] = {"ref": "main"}
        self.env.update(GITHUB_RUN_ID="1", DEFAULT_BRANCH="main", RESOLVE_KIND="code")
        # No requester: the dispatch is the request.
        self.env.pop("REQUESTER")
        del self.data["repos/o/r/collaborators/cd/permission"]

    def run_resolve(self, *flags):
        self.fixture.write_text(json.dumps(self.data))
        return subprocess.run(["bash", str(self.factory / "revise_gate.sh"), "resolve", *flags],
                              env={**self.env, "REVISION_LIMIT": "3"}, cwd=self.root, capture_output=True, text=True)

    def held(self, why):
        r = self.run_resolve()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.outputs(), {"proceed": "false"})
        (write,) = self.writes()
        self.assertEqual((write["method"], write["path"], write["token"]), ("POST", "repos/o/r/issues/5/comments",
                                                                          "app-token"))
        body = write["fields"]["body"]
        self.assertEqual(markers.read(comment(body), "resolve", APP_USER_ID),
                         {"v": 1, "head": HEAD, "merged": self.main, "status": "held", "why": why})
        self.assertIn(f"Held PR #5 ({why})", self.summary.read_text())
        return body

    def test_proceeds_with_no_requester_and_no_revision(self):
        r = self.run_resolve()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.outputs(), {"proceed": "true", "issue": "7", "branch": "factory/7-impl", "base": HEAD,
                                          "revision": "", "requests": "", "cutoff": "", "plan": "", "next_gate": ""})
        self.assertEqual(self.writes(), [])
        # No requests read, and no one's permission checked.
        self.assertEqual(self.rs_log.read_text(), "")
        self.assertIn("Resolve PR #5", self.summary.read_text())

    def test_an_execution_with_a_gate_to_pass_is_held(self):
        self.execution([("docs/current_work/sdlc-lite/d19_x_result.md", "added")])
        body = self.held("gate")
        self.assertIn("production gate G1 to pass", body)
        self.assertIn("merging `main` in now", body)

    def test_an_execution_whose_gates_cant_be_read_is_held(self):
        # Its plan isn't readable on the default branch: whether a gate is left isn't known.
        self.execution([("docs/current_work/sdlc-lite/d19_x_result.md", "added")], on_main=())
        body = self.held("gate")
        self.assertIn("could not be read", body)

    def test_an_execution_named_by_its_tracker_whose_plan_cant_be_read_is_held(self):
        # The plan comes from the gate tracker, and isn't readable on the default branch.
        self.data["repos/o/r/issues/5/comments"].append(
            comment('<!-- factory-gate-tracker: {"issue":7,"plan":"%s"} -->\n### Production gates' % LITE_PLAN))
        self.held("gate")

    def test_a_tracker_that_cant_be_read_is_held_never_no_plan(self):
        # An execution with no result doc yet, which only its tracker names: a failed read of the tracker was "no
        # tracker", a direct fix with no gate, and the resolve went ahead mid-plan.
        tracker = comment('<!-- factory-gate-tracker: {"issue":7,"plan":"%s"} -->\n### Production gates' % LITE_PLAN)
        cases = {
            # The App's tracker names no plan, or its marker doesn't parse.
            "no plan": lambda: self.data["repos/o/r/issues/5/comments"].append(
                comment('<!-- factory-gate-tracker: {"issue":7} -->\n### Production gates')),
            "unparsed": lambda: self.data["repos/o/r/issues/5/comments"].append(
                comment('<!-- factory-gate-tracker: {"issue":7,"plan": -->\n### Production gates')),
            # Named a tracker, written without the space the marker has: it's still the App's tracker.
            "unspaced": lambda: self.data["repos/o/r/issues/5/comments"].append(
                comment('<!-- factory-gate-tracker:{"issue":7,"plan":"%s"} -->\n### Production gates' % LITE_PLAN)),
            # Named a tracker behind leading space, as markers.leading reads one.
            "indented": lambda: self.data["repos/o/r/issues/5/comments"].append(
                comment(' <!-- factory-gate-tracker: {"issue":7,"plan":"%s"} -->\n### Production gates' % LITE_PLAN)),
            # The first tracker is the broker's (gates.tracker_of): a later one naming a plan doesn't stand in for it.
            "first has none": lambda: self.data["repos/o/r/issues/5/comments"].extend([
                comment('<!-- factory-gate-tracker: {"issue":7} -->\n### Production gates'),
                comment('<!-- factory-gate-tracker: {"issue":7,"plan":"%s"} -->\n### Production gates' % LITE_PLAN)]),
        }
        saved = (self.factory / "json_lines.py").read_text()
        for name, make in cases.items():
            with self.subTest(case=name):
                comments = list(self.data["repos/o/r/issues/5/comments"])
                for f in (self.log, self.output, self.summary):
                    f.write_text("")
                make()
                self.data["repos/o/r/pulls/5/files"] = []
                self.data[f"repos/o/r/contents/{LITE_PLAN}"] = PLAN
                try:
                    body = self.held("gate")
                    self.assertIn("could not be read", body)
                finally:
                    self.data["repos/o/r/issues/5/comments"] = comments
                    (self.factory / "json_lines.py").write_text(saved)
        # Comments that can't be read fail the gate as they're saved (json_lines.py ascii): nothing goes ahead.
        unread = "def read(path):\n    raise ValueError('comments.ndjson: not JSON')\n\n\n"
        main = saved.index('if __name__ == "__main__":')
        try:
            (self.factory / "json_lines.py").write_text(saved[:main] + unread + saved[main:])
            for f in (self.log, self.output, self.summary):
                f.write_text("")
            r = self.run_resolve()
            self.assertNotEqual(r.returncode, 0)
            self.assertNotEqual(self.outputs().get("proceed"), "true")
            # And should the tracker's own read fail after that, it holds.
            (self.factory / "json_lines.py").write_text(saved + "\n\n" + unread)
            for f in (self.log, self.output, self.summary):
                f.write_text("")
            self.assertIn("could not be read", self.held("gate"))
        finally:
            (self.factory / "json_lines.py").write_text(saved)
        # No tracker of the App's is a direct fix's answer: no hold. A person's copy of one isn't the App's.
        for f in (self.log, self.output, self.summary):
            f.write_text("")
        self.data["repos/o/r/issues/5/comments"].append({**tracker, "user": {"id": 1, "type": "User", "login": "cd"}})
        r = self.run_resolve()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.outputs()["proceed"], "true")

    def test_the_brokers_tracker_is_the_first_that_parses(self):
        # gates.tracker_of skips a tracker that doesn't parse: the later one names the plan, whose gate is still to pass.
        self.data["repos/o/r/issues/5/comments"] += [
            comment('<!-- factory-gate-tracker: {"issue":7,"plan": -->\n### Production gates'),
            comment('<!-- factory-gate-tracker: {"issue":7,"plan":"%s"} -->\n### Production gates' % LITE_PLAN)]
        self.execution([], [LITE_PLAN])
        body = self.held("gate")
        self.assertIn("production gate G1 to pass", body)

    def test_an_unread_tracker_falls_back_to_the_result_doc(self):
        # As before the tracker was read here: the result doc the PR adds names the plan, whose gate is still to pass.
        self.data["repos/o/r/issues/5/comments"].append(
            comment('<!-- factory-gate-tracker: {"issue":7,"plan": -->\n### Production gates'))
        self.execution([("docs/current_work/sdlc-lite/d19_x_result.md", "added")])
        body = self.held("gate")
        self.assertIn("production gate G1 to pass", body)

    def test_a_tracker_beside_a_line_separator_holds_at_its_gate(self):
        # The real reader: CD's comment with U+2028, U+0085 and U+2029 beside the tracker of an execution with no result
        # doc yet. A failed read made it a direct fix, resolved mid-plan.
        self.data["repos/o/r/issues/5/comments"] += [
            comment("first\u2028second\u0085third\u2029fourth", 1, "User", "cd"),
            comment('<!-- factory-gate-tracker: {"issue":7,"plan":"%s"} -->\n### Production gates' % LITE_PLAN)]
        self.execution([], [LITE_PLAN])
        body = self.held("gate")
        self.assertIn("production gate G1 to pass", body)

    def test_an_execution_whose_gates_dont_parse_is_held(self):
        self.execution([("docs/current_work/sdlc-lite/d19_x_result.md", "added")])
        (self.factory / "gates.py").write_text(
            "import sys\nclass Invalid(Exception):\n    pass\n"
            "def pr_state(*a):\n    return {}\n"
            "def parse_gates(text):\n    raise Invalid('bad')\n"
            "def gate_status(*a):\n    return ('done',)\n"
            "TRACKER = 'factory-gate-tracker'\n"
            "def tracker_of(*a):\n    return None\n")
        self.held("gate")

    def test_a_head_an_unfinished_run_left_is_held(self):
        # implement's continue_pr carries the PR on from the newest unfinished record's head: a push there strands it.
        record = markers.marker("unfinished", {"v": 1, "pr": 5, "head": HEAD, "run": 9, "left": "the rest"})
        self.data["repos/o/r/issues/7/comments"].append(comment(record + "\nUnfinished."))
        body = self.held("continuation")
        self.assertIn("carries this PR on from its current head", body)
        # A record for an older head doesn't hold it.
        self.data["repos/o/r/issues/7/comments"][-1] = comment(
            markers.marker("unfinished", {"v": 1, "pr": 5, "head": "c" * 40, "run": 9, "left": "x"}))
        self.fresh_writes()
        self.assertEqual(self.run_resolve().returncode, 0)
        self.assertEqual(self.outputs()["proceed"], "true")

    def test_an_execution_whose_reservation_doesnt_match_is_held(self):
        # The result doc names D19, but the issue reserved nothing: its plan isn't identified, so neither are its gates.
        self.execution([("docs/current_work/sdlc-lite/d19_x_result.md", "added")])
        self.data["repos/o/r/issues/7/comments"] = []
        self.held("gate")

    def test_a_spec_or_plan_pr_is_resolved_by_revise_doc(self):
        # A document PR: its document, deliverable and skill for revise-doc's resolve, and its revise-doc runs hold it.
        for ref, doc, stage in (("factory/7-spec", "docs/current_work/specs/d12a_feeds_spec.md", "spec"),
                                ("factory/7-plan", "docs/current_work/sdlc-lite/d12_rate_limits_plan.md", "plan")):
            with self.subTest(stage=stage):
                self.fresh_writes()
                self.doc_pr(ref, [(doc, "modified")])
                self.data["repos/o/r/actions/workflows/factory-revise-doc.yml/runs"] = {"workflow_runs": []}
                # Only revise-doc resolves it: factory-revise.yml's agent and guard are a code PR's.
                r = self.run_resolve()
                self.assertEqual(r.returncode, 1)
                self.assertIn("which factory-revise-doc.yml resolves", r.stdout)
                self.fresh_writes()
                self.env["RESOLVE_KIND"] = "doc"
                r = self.run_resolve()
                self.env["RESOLVE_KIND"] = "code"
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                out = self.outputs()
                self.assertEqual((out["proceed"], out["stage"], out["document"], out["revision"], out["requests"]),
                                 ("true", stage, doc, "", ""))
                self.assertNotIn("plan", out)
                # Another revise-doc run of the PR holds it; a code revise run of another PR's doesn't.
                self.fresh_writes()
                self.data["repos/o/r/actions/workflows/factory-revise-doc.yml/runs"] = {"workflow_runs": [
                    {"id": 2, "display_title": "factory-revise-doc: PR #5 claim-901"}]}
                r = self.run_resolve("--check")
                self.assertEqual((r.returncode, r.stdout), (0, "busy\n"), r.stderr)
                del self.data["repos/o/r/actions/workflows/factory-revise-doc.yml/runs"]

    def test_a_pr_into_another_branch_isnt_resolved(self):
        self.data["repos/o/r/pulls/5"]["base"] = {"ref": "release"}
        r = self.run_resolve()
        self.assertEqual(r.returncode, 1)
        self.assertIn("isn't into the default branch", r.stdout)
        self.assertEqual(self.writes(), [])

    def test_a_halted_issue_is_held(self):
        self.data["repos/o/r/issues/7"] = {"labels": [{"name": "factory:pause"}]}
        self.held("halt")

    def test_another_revise_run_of_the_pr_holds_it(self):
        self.data[self.RUNS]["workflow_runs"].append({"id": 2, "display_title": "factory-revise: PR #5 claim-901"})
        self.held("busy")

    def test_the_run_that_asked_for_the_sweep_as_it_ended_holds_nothing(self):
        # A revision's last job starts the conflict sweep while the run is still in progress (FINISHED_RUN).
        self.data[self.RUNS]["workflow_runs"].append({"id": 2, "display_title": "factory-revise: PR #5 claim-901"})
        for finished, said in (("2", "none\n"), ("3", "busy\n"), ("", "busy\n")):
            with self.subTest(finished=finished):
                self.env["FINISHED_RUN"] = finished
                r = self.run_resolve("--check")
                self.assertEqual((r.returncode, r.stdout), (0, said), r.stderr)
        self.env["FINISHED_RUN"] = "2) | halt"
        r = self.run_resolve("--check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("isn't a run's ID", r.stdout)

    def test_runs_of_other_prs_and_its_own_dont_hold_it(self):
        self.data[self.RUNS]["workflow_runs"].append({"id": 2, "display_title": "factory-revise: PR #51 claim-none"})
        r = self.run_resolve()
        self.assertEqual(self.outputs()["proceed"], "true", r.stdout + r.stderr)

    def test_a_held_notice_isnt_repeated_for_the_same_head_and_reason(self):
        self.data["repos/o/r/issues/7"] = {"labels": [{"name": "factory:pause"}]}
        posted = self.held("halt")
        self.data["repos/o/r/issues/5/comments"].append(comment(posted))
        self.fresh_writes()
        r = self.run_resolve()
        self.assertEqual((r.returncode, self.writes()), (0, []), r.stdout + r.stderr)
        # Started (or held for another reason) since: the newest record isn't this hold, so the notice comes again, and
        # the head's record says held, which the sweep tries once the hold clears.
        started = markers.marker("resolve", {"v": 1, "head": HEAD, "merged": self.main, "status": "started"})
        self.data["repos/o/r/issues/5/comments"].append(comment(started + "\nResolving."))
        self.fresh_writes()
        self.run_resolve()
        self.assertEqual(len(self.writes()), 1)
        self.data["repos/o/r/issues/5/comments"].pop()
        # Someone else's copy of the marker doesn't count.
        self.data["repos/o/r/issues/5/comments"][-1] = comment(posted, 1, "User")
        self.fresh_writes()
        self.run_resolve()
        self.assertEqual(len(self.writes()), 1)

    def fresh_writes(self):
        for f in (self.log, self.output, self.summary):
            f.write_text("")

    def test_check_says_the_hold_and_posts_nothing(self):
        r = self.run_resolve("--check")
        self.assertEqual((r.returncode, r.stdout), (0, "none\n"), r.stderr)
        self.data["repos/o/r/issues/7"] = {"labels": [{"name": "factory:stop"}]}
        r = self.run_resolve("--check")
        self.assertEqual((r.returncode, r.stdout), (0, "halt\n"), r.stderr)
        self.assertEqual(self.writes(), [])

    def test_a_failed_read_of_the_runs_fails_the_gate(self):
        del self.data[self.RUNS]
        r = self.run_resolve()
        self.assertEqual(r.returncode, 1)
        self.assertIn("::error::the PR's revise runs couldn't be read", r.stdout)
        self.assertEqual(self.writes(), [])

    def test_only_a_code_pr(self):
        self.doc_pr("factory/7-plan", [(LITE_PLAN, "added")])
        self.assertEqual(self.run_resolve().returncode, 1)
        r = subprocess.run(["bash", str(self.factory / "revise_gate.sh"), "code", "--check"], env=self.env,
                           cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


class CiFix(ReviseGate):
    """revise_gate.sh ci (process/factory.md D1, a finished code PR handed over ready): factory-ci.yml's CI fix of a
    code PR, with no requester and no revision counted, of the head CI failed on (CI_HEAD), held as a resolve is, with a
    line on the PR and no factory-resolve marker."""

    def setUp(self):
        super().setUp()
        # As Resolve's: the default branch checked out, no requester, this run the only revise run.
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-q", "--allow-empty", "-m", "main"],
                       cwd=self.root, check=True)
        self.data[Resolve.RUNS] = {"workflow_runs": [{"id": 1, "display_title": "factory-revise: PR #5 claim-ci"}]}
        self.data["repos/o/r/pulls/5"]["base"] = {"ref": "main"}
        self.env.update(GITHUB_RUN_ID="1", DEFAULT_BRANCH="main", CI_HEAD=HEAD)
        self.env.pop("REQUESTER")
        del self.data["repos/o/r/collaborators/cd/permission"]

    def run_ci(self):
        self.fixture.write_text(json.dumps(self.data))
        return subprocess.run(["bash", str(self.factory / "revise_gate.sh"), "ci"],
                              env={**self.env, "REVISION_LIMIT": "3"}, cwd=self.root, capture_output=True, text=True)

    def test_proceeds_with_no_requester_no_revision_and_no_merge(self):
        r = self.run_ci()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.outputs(), {"proceed": "true", "issue": "7", "branch": "factory/7-impl", "base": HEAD,
                                          "revision": "", "requests": "", "cutoff": "", "plan": "", "next_gate": "",
                                          "merge_first": "no"})
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.rs_log.read_text(), "")
        self.assertIn("CI fix of PR #5", self.summary.read_text())

    def test_a_pr_that_moved_since_ci_failed_gets_no_fix(self):
        self.env["CI_HEAD"] = "b" * 40
        r = self.run_ci()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.outputs(), {"proceed": "false"})
        self.assertEqual(self.writes(), [])
        self.assertIn("moved since CI failed", self.summary.read_text())

    def test_a_hold_is_one_line_on_the_pr_never_a_resolve_record(self):
        self.execution([("docs/current_work/sdlc-lite/d19_x_result.md", "added")])
        r = self.run_ci()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.outputs(), {"proceed": "false"})
        (write,) = self.writes()
        body = write["fields"]["body"]
        self.assertIn("**The CI fix is held:** a production gate is still to pass", body)
        self.assertIsNone(markers.read(comment(body), "resolve", APP_USER_ID))

    def test_only_a_code_pr(self):
        self.doc_pr("factory/7-plan", [(LITE_PLAN, "added")])
        r = self.run_ci()
        self.assertEqual(r.returncode, 1)
        self.assertIn("isn't an open factory code PR", r.stdout + r.stderr)


class Packaged(unittest.TestCase):
    """factory-revise.yml's package step: a revision that only says it's done, on a PR stopped at its next gate
    already, stops before that gate. One did say so, and the request at the older commit waited (#504)."""

    def package(self, result, commits=1, **env):
        from test_starts import step
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            repo, checks = root / "repo", root / "checks"
            repo.mkdir()
            checks.mkdir()
            (checks / "agent_job.sh").write_text('#!/usr/bin/env bash\necho "$*" >> "$CALLS"\n')
            (checks / "agent_job.sh").chmod(0o755)
            (checks / "implement_guard.py").symlink_to(FACTORY / "implement_guard.py")

            def git(*args):
                return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e", "-c", "commit.gpgSign=false", *args],
                                      cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
            git("init", "-q")
            git("commit", "-q", "--allow-empty", "-m", "the PR's head")
            base = git("rev-parse", "HEAD")
            for n in range(commits):
                git("commit", "-q", "--allow-empty", "-m", str(n))
            run = step("factory-revise.yml", "Package the commits")["run"].replace("/usr/local/bin/python3", sys.executable)
            r = subprocess.run(["bash", "-c", run], cwd=repo,
                               env={**os.environ, "CHECKS": str(checks), "CALLS": str(root / "calls"), "BASE": base,
                                    "RUNNER_TEMP": tmp, "GITHUB_OUTPUT": str(root / "out"),
                                    "GITHUB_STEP_SUMMARY": str(root / "summary"), "PLAN": LITE_PLAN, "NEXT_GATE": "G2",
                                    "GATE_ASKED": "yes", "RESOLVE": "", "CI_RUN": "", "MERGED": "",
                                    "RESULT": json.dumps(result), **env}, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            out = dict(line.split("=", 1) for line in (root / "out").read_text().splitlines())
            return out, (root / "calls").read_text()

    DONE = {"status": "done", "gate": "", "summary": "Say so\nput back.", "resolve": [],
            "responses": [{"request": "Put it back", "action": "done", "note": "Did."}]}

    def test_a_finished_revision_answers_something(self):
        # One that answered nothing consumed every request it was given, with nothing said of any.
        none = {**self.DONE, "responses": []}
        for result, env in ((none, {}), ({**none, "resolve": ["kept both"]}, {"MERGED": "a" * 40}),
                            ({**none, "status": "awaiting-approval", "gate": "G2"}, {})):
            with self.subTest(result["status"], **env), self.assertRaises(AssertionError) as refused:
                self.package(result, 0, **env)
            self.assertIn("breaks the output rules", str(refused.exception))
        self.package({**none, "status": "failed"}, 0)

    def test_a_request_no_answer_covers_goes_with_the_result(self):
        asked = "review:21,comment:13"
        some = {**self.DONE, "responses": [{**self.DONE["responses"][0], "covers": ["review:21"]}]}
        both = {**some, "responses": [{**some["responses"][0], "covers": ["review:21", "comment:13"]}]}
        # Never finished, nor a stop before the gate: the next revision has the rest to answer first.
        for result in (some, {**some, "status": "awaiting-approval", "gate": "G2"}):
            out, _ = self.package(result, REQUESTS=asked)
            self.assertEqual(out["status"], "done")
            self.assertEqual(json.loads(out["result"]), {**some, "unanswered": ["comment:13"]})
        out, _ = self.package({**some, "status": "escalated"}, REQUESTS=asked)
        self.assertEqual((out["status"], json.loads(out["result"])["unanswered"]), ("escalated", ["comment:13"]))
        # All covered, or an agent from before covers, which can't be told: as before.
        self.assertNotIn("unanswered", self.package(both, REQUESTS=asked)[0]["result"])
        self.assertNotIn("unanswered", self.package(self.DONE, REQUESTS=asked)[0]["result"])
        self.assertEqual(self.package({**some, "status": "failed"}, REQUESTS=asked)[0], {"status": "failed"})

    def test_done_becomes_a_stop_before_the_gate(self):
        out, calls = self.package(self.DONE)
        self.assertEqual(out["status"], "awaiting-approval")
        self.assertEqual(json.loads(out["result"]), {**self.DONE, "status": "awaiting-approval", "gate": "G2"})
        self.assertIn(" awaiting-approval done? escalated awaiting-approval\n", calls)

    def test_done_with_a_check_that_still_fails_is_escalated(self):
        # Never refused over its label, nor taken on to the gate: CD decides (implement_guard.py settle).
        failing = {**self.DONE, "findings": [], "reason": "",
                   "verification": [{"what": "`pytest -q`", "state": "failed", "note": "1 failed."}]}
        for result in (failing, {**failing, "status": "awaiting-approval", "gate": "G2"}):
            out, calls = self.package(result)
            got = json.loads(out["result"])
            self.assertEqual((out["status"], got["status"], got["gate"]), ("escalated", "escalated", ""))
            self.assertEqual(got["findings"], [{"severity": "major", "location": "`pytest -q`",
                                                "summary": "This check still fails. 1 failed."}])
            self.assertIn(" escalated done? escalated awaiting-approval\n", calls)
        # A resolve's or a CI fix's stays as the agent gave it: escalated, it would push nothing and say it changed
        # nothing. The guard refuses it, and its commits are kept.
        alone = {**failing, "responses": []}
        for env in ({"RESOLVE": "true"}, {"CI_RUN": "9"}):
            with self.subTest(**env):
                self.assertEqual(self.package(alone, **env)[0], {"status": "done"})

    def test_what_stays_as_the_agent_said(self):
        asks = {**self.DONE, "responses": [*self.DONE["responses"], {"request": "x", "action": "needs-your-call", "note": "y"}]}
        for name, result, commits, env in (
                ("the gate was never asked for", self.DONE, 1, {"GATE_ASKED": ""}),
                ("it changed nothing", self.DONE, 0, {}),
                ("it left a call for CD", asks, 1, {}),
                ("escalated", {**self.DONE, "status": "escalated"}, 1, {}),
                ("stopped there itself", {**self.DONE, "status": "awaiting-approval", "gate": "G2"}, 1, {}),
                ("a resolve", {**self.DONE, "responses": []}, 1, {"RESOLVE": "true"}),
                ("a CI fix", {**self.DONE, "responses": []}, 1, {"CI_RUN": "9"})):
            with self.subTest(name):
                out, _ = self.package(result, commits, **env)
                self.assertEqual(out, {"status": result["status"]})

    def test_the_jobs_after_it_read_what_the_step_decided(self):
        from test_starts import jobs
        revise = jobs("factory-revise.yml")
        # The result travels as a file (test_result_handoff.py): the keep step's is the one the jobs after it read.
        kept = next(x for x in revise["revise"]["steps"] if x.get("name") == "Keep the result for the next job")
        self.assertEqual(kept["env"]["RESULT"],
                         "${{ steps.package.outputs.result || steps.claude.outputs.structured_output }}")
        self.assertEqual(revise["gate"]["outputs"]["gate_asked"], "${{ steps.gate.outputs.gate_asked }}")
        self.assertIn("needs.revise.outputs.status == 'awaiting-approval'", revise["stop-at-gate"]["if"])
        metrics = next(x for x in revise["revise"]["steps"] if x.get("name") == "Record the run's metrics")
        self.assertEqual(metrics["env"]["RESULT"], kept["env"]["RESULT"])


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
        # A resolve isn't a revision: it marks nothing.
        self.assertEqual(step["if"], "needs.revise.outputs.bundle == 'yes' && !inputs.resolve && inputs.ci_run == ''")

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
        # A resolve isn't a revision, and one that stopped at its merge revised nothing.
        self.assertEqual(step["if"], "needs.revise.outputs.status != 'failed' && !inputs.resolve && "
                                     "needs.revise.outputs.stopped != 'yes'")


class ReportComment(unittest.TestCase):
    """factory-revise.yml's "Post the revision comment" step, run as GitHub runs the rendered step, from a checkout of
    the factory: a revision with commits posts the guard's comment, a failed one its reason, and one done with no
    commit (agent_job.sh bundle's 'done?', PR #204's question) its answer, checked and escaped, with the ledger's
    marker and no count."""

    # PR #204's revision: CD asked whether a test covers the edge, and it did.
    ANSWER = {"status": "done", "gate": "", "reason": "",
              "summary": "No change was needed. The exact +5 second edge is already tested, so this revision adds no commit.",
              "responses": [{"request": "Does the benchmark-tick test cover a timestamp exactly 5 seconds ahead? "
                                        "Say which test; if none, add one.",
                             "action": "done",
                             "note": "Yes. TestBenchmarkTimestamp.test_timestamp_tolerance (test_validators.py:140-155), "
                                     "case '+5s' expects True; '+5s+1us' expects False."}],
              "verification": [{"what": "Read api/common/tests/test_validators.py lines 136-160.", "state": "verified",
                                "note": "The +5s case is there."}], "findings": [],
              "follow_ups": [], "orchestrator": {"review_rounds": 0, "agents": []}}
    POST = "api repos/o/r/issues/5/comments"
    UNLABEL = "api -X DELETE repos/o/r/issues/5/labels/factory:revise"

    def run_step(self, status, result, bundle="", comment="", knowledge=None, existing=(), **extra):
        """existing: the PR's comments, which report.sh said reads (that read isn't among the calls)."""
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
            (d / "existing").write_text("".join(json.dumps(c) + "\n" for c in existing))
            (d / "bin" / "gh").write_text(textwrap.dedent(f"""\
                #!/bin/bash
                # report.sh said's read of the PR's comments, before it posts.
                case " $* " in *" --paginate "*) cat {d}/existing; exit 0 ;; esac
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
                   "BUNDLE": bundle, "COMMENT": comment, "RESULT": json.dumps(result),
                   "REQUESTS": "review:21,comment:13", "CUTOFF": "2026-12-14T10:00:00Z", "CLAIM": "",
                   "GITHUB_RUN_ID": "555"}
            if knowledge is not None:
                env["KNOWLEDGE"] = knowledge
            env.update(extra)
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], env=env,
                               cwd=d / "ws", capture_output=True, text=True)
            calls = (d / "calls").read_text().splitlines()
            bodies = {i: (d / f"body.{i}").read_text() for i in range(len(calls)) if (d / f"body.{i}").exists()}
            # The answer's files go in RUNNER_TEMP, never the checkout.
            self.assertFalse({"result.json", "answer.md"} & {f.name for f in (d / "ws").iterdir()})
            return r, calls, bodies

    LEDGER = ('<!-- factory-replies: {"v":1,"from":"2026-12-14T10:00:00Z","action":"revise",'
              '"replies":{"review":[21],"comment":[13]},"run":555,"done":true} -->')

    def test_an_answer_that_didnt_merge_a_conflicted_pr_first_says_why(self):
        r, calls, bodies = self.run_step("done", self.ANSWER, MERGE_SKIPPED="dependency")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("\n\n**Not merged first:** this PR conflicts with the default branch, but a dependency file would "
                      "be in conflict", bodies[0])
        self.assertTrue(bodies[0].startswith(self.LEDGER))

    def test_a_revision_that_stopped_at_its_merge_says_so_and_keeps_the_requests(self):
        res = {**self.ANSWER, "status": "escalated", "reason": "Keeping both would drop main's retry.", "resolve": [],
               "findings": [{"severity": "major", "location": "api/a.py", "summary": "Decision for CD: which retry?"}]}
        r, calls, bodies = self.run_step("escalated", res, STOPPED="yes", BASE="a" * 40, MERGED="b" * 40,
                                         DEFAULT_BRANCH="main")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(calls, [f"{self.POST} -f body", self.UNLABEL])
        # CD's requests are kept for the next revision (a stopped ledger line: consumed, never answered); the head's
        # record makes it tried.
        self.assertEqual(markers.find(bodies[0], "replies"),
                         {"v": 1, "from": "2026-12-14T10:00:00Z", "action": "stopped",
                          "replies": {"comment": [13], "review": [21]}, "run": 555, "done": True})
        self.assertEqual(markers.find(bodies[0], "resolve"), {"v": 1, "head": "a" * 40, "merged": "b" * 40,
                                                              "status": "escalated"})
        self.assertIn("**Not revised: the merge stopped.** Keeping both", bodies[0])
        self.assertIn("Decision for CD", bodies[0])
        self.assertIn("factory revise · [run]", bodies[0])
        # It says the requests are kept and what's needed, never to say them again.
        self.assertIn("Your requests are kept: reply with the decision above (or request changes with it, or add "
                      "`factory:revise`), and the next revision merges `main` first and answers them.", bodies[0])
        self.assertNotIn("again what you asked", bodies[0])
        # A check that wouldn't pass is no decision: the way on is continue, once its cause is gone.
        check = {**res, "findings": [{"severity": "major", "location": "api/a.py", "summary": "The API tests fail."}]}
        r, calls, bodies = self.run_step("escalated", check, STOPPED="yes", BASE="a" * 40, MERGED="b" * 40,
                                         DEFAULT_BRANCH="main")
        self.assertIn("Your requests are kept: once the cause is gone, ask for the revision again (request changes, add "
                      "`factory:revise`, or reply that the factory should continue)", bodies[0])
        # A run that didn't pass its requests (an older post step) can't keep them, and says so.
        r, calls, bodies = self.run_step("escalated", res, STOPPED="yes", BASE="a" * 40, MERGED="b" * 40,
                                         DEFAULT_BRANCH="main", REQUESTS="")
        self.assertIsNone(markers.find(bodies[0], "replies"))
        self.assertIn("the factory couldn't keep them", bodies[0])

    def test_an_answer_with_no_commit_is_posted_without_a_count(self):
        # No factory-revise marker, so it isn't counted; the ledger's marker opens it, so what it answered is
        # consumed (R4).
        r, calls, bodies = self.run_step("done", self.ANSWER)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(calls, [f"{self.POST} -F body", self.UNLABEL])
        self.assertEqual(bodies[0], self.LEDGER + "\n" + (
            "**The revision made no change.** No change was needed. The exact +5 second edge is already tested, so "
            "this revision adds no commit.\n\n"
            "1. **Does the benchmark-tick test cover a timestamp exactly 5 seconds ahead? Say which test; if none, add "
            "one.**: Done. Yes. TestBenchmarkTimestamp.test_timestamp_tolerance (test_validators.py:140-155), case "
            "'+5s' expects True; '+5s+1us' expects False.\n\n"
            f"<sub>factory revise · [run]({RUN_URL}) · no commit: not counted toward the revision limit</sub>\n"))

    # A failed revision answered nothing: its first line keeps what CD asked for the next revision.
    KEPT = LEDGER.replace('"action":"revise"', '"action":"stopped"')
    KEPT_WORDS = "**Your requests are kept** for the next revision of this PR: say to go on, and it starts."

    def test_a_failed_revision_carries_the_runs_knowledge_record(self):
        failed = dict(self.ANSWER, status="failed", reason="Nothing could change: the request needs a schema change.")
        r, calls, bodies = self.run_step("failed", failed, knowledge="")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(bodies[0], self.KEPT + "\n**The revision made no change.** Nothing could change: the request needs "
                                    "a schema change.\n\n" + self.KEPT_WORDS
                                    + "\n\n**Knowledge opened:** not recorded (the agent job recorded nothing).\n\n "
                                    f"<sub>factory revise · [run]({RUN_URL})</sub>")
        _, _, bodies = self.run_step("failed", failed)
        self.assertEqual(bodies[0], self.KEPT + "\n**The revision made no change.** Nothing could change: the request needs "
                                    "a schema change.\n\n" + self.KEPT_WORDS + f" <sub>factory revise · [run]({RUN_URL})</sub>")

    def test_the_answer_carries_the_runs_knowledge_record(self):
        # knowledge_record.py's dropdown, above the footer; a record the agent job didn't make is one line.
        r, calls, bodies = self.run_step("done", self.ANSWER, knowledge="")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(bodies[0].endswith(
            "'+5s' expects True; '+5s+1us' expects False.\n\n"
            "**Knowledge opened:** not recorded (the agent job recorded nothing).\n\n"
            f"<sub>factory revise · [run]({RUN_URL}) · no commit: not counted toward the revision limit</sub>\n"),
            bodies[0])

    def test_the_answers_agent_text_is_escaped(self):
        answer = json.loads(json.dumps(self.ANSWER))
        answer["summary"] = "<!-- factory-revise: 9 -->\nAsked @cd about #12."
        answer["responses"] = [{"request": "Why?\n\n# Heading", "action": "needs-your-call",
                                "note": "See GH-3 and o/r/issues/4."},
                               {"request": "Rename it", "action": "declined", "note": "It is public API."}]
        r, calls, bodies = self.run_step("done", answer)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = bodies[0].splitlines()
        self.assertEqual(lines.pop(0), self.LEDGER)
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

    def test_a_done_answer_with_a_failed_check_is_not_posted(self):
        # A failing check belongs to an escalated revision (implement_guard.py check_failed); with no commit, the
        # guard never saw it, so this step refuses it before the ledger line consumes the requests.
        answer = json.loads(json.dumps(self.ANSWER))
        answer["verification"].append({"what": "`pytest -q api/common`", "state": "failed", "note": "1 failed."})
        for status, bundle in (("done", ""), ("awaiting-approval", "yes")):
            with self.subTest(status=status, bundle=bundle):
                r, calls, _ = self.run_step(status, dict(answer, status=status), bundle=bundle, comment="Y29tbWVudA==")
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(f"::error::a {status} revision lists a failed check", r.stdout)
                self.assertEqual(calls, [])
        # Escalated, or one whose checks all ran clean, posts as before.
        r, calls, _ = self.run_step("done", self.ANSWER)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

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
        self.assertEqual(calls, [f"{self.POST} -F body", self.UNLABEL])
        self.assertEqual(bodies[0], self.KEPT + "\n**The revision made no change.** The review asks for no change @\u200bcd.\n\n"
                                    + self.KEPT_WORDS + f" <sub>factory revise · [run]({RUN_URL})</sub>")
        comment = "<!-- factory-revise: 2 -->\n\n**Revision 2 of 3:** Renamed it.\n"
        r, calls, bodies = self.run_step("done", self.ANSWER, bundle="yes",
                                         comment=base64.b64encode(comment.encode()).decode())
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(calls, [f"{self.POST} -F body", self.UNLABEL])
        self.assertEqual(bodies[0], comment)
        # A re-run of the job finds the revision comment an earlier attempt posted: it isn't posted again, so its
        # factory-revise marker counts once toward the limit. Another user's copy of it doesn't count.
        app = json.loads((FACTORY / "factory.json").read_text())["app"]["user_id"]
        r, calls, _ = self.run_step("done", self.ANSWER, bundle="yes", comment=base64.b64encode(comment.encode()).decode(),
                                    existing=[{"id": 1, "user": {"id": app}, "body": comment}])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(calls, [self.UNLABEL])
        r, calls, _ = self.run_step("done", self.ANSWER, bundle="yes", comment=base64.b64encode(comment.encode()).decode(),
                                    existing=[{"id": 1, "user": {"id": app + 1}, "body": comment}])
        self.assertEqual(calls, [f"{self.POST} -F body", self.UNLABEL])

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
