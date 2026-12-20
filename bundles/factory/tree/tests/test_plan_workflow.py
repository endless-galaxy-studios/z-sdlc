"""factory-plan.yml's claim step run as Actions runs it, with a stand-in gh; and every agent step that loads the MCP
config carrying the credential slots its job's services wrote into it."""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))
import render  # noqa: E402
import yaml  # noqa: E402

WORKFLOWS = FACTORY.parent / "workflows"

REPO, ISSUE = "o/r", 7

# A stand-in for gh: the catalog's raw text, the reservations' comments through --jq, and a logged comment.
FAKE_GH = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, subprocess, sys
    args = sys.argv[1:]
    fixture = json.load(open(os.environ["FAKE_GH_FIXTURE"]))
    if args[:2] == ["issue", "comment"]:
        open(os.environ["FAKE_GH_LOG"], "a").write(json.dumps(args) + "\\n")
        sys.exit(0)
    if args[1].endswith("/contents/docs/_index.md"):
        sys.stdout.write(fixture["catalog"])
        sys.exit(0)
    jq = args[args.index("--jq") + 1]
    sys.stdout.write(subprocess.run(["jq", "-r", jq], input=json.dumps(fixture["comments"]), capture_output=True,
                                    text=True, check=True).stdout)
""")


def step_script(template, name):
    """A rendered workflow step's run script, without a YAML parser: the block under its `run: |`."""
    text = render.render((FACTORY / "templates" / template).read_text(), render.settings(FACTORY))
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if line.strip() == f"- name: {name}")
    run = next(i for i in range(start, len(lines)) if lines[i].strip() == "run: |")
    indent = len(lines[run]) - len(lines[run].lstrip())
    body = []
    for line in lines[run + 1:]:
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
        body.append(line)
    return textwrap.dedent("\n".join(body))


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class Claim(unittest.TestCase):
    """The plan stage's claim step reserves one past the highest of the catalog's Next ID, its rows and earlier
    reservations."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = self.root = pathlib.Path(self.tmp.name)
        (root / "bin").mkdir()
        (root / "bin" / "gh").write_text(FAKE_GH)
        (root / "bin" / "gh").chmod(0o755)
        (root / "claim.sh").write_text(step_script("factory-plan.yml", "Reserve the deliverable ID"))
        self.env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "GH_TOKEN": "app-token",
                    "READ_TOKEN": "read-token", "GH_REPO": REPO, "ISSUE_NUMBER": str(ISSUE), "RUN_URL": "https://x/run",
                    "GITHUB_OUTPUT": str(root / "output"), "GITHUB_STEP_SUMMARY": str(root / "summary"),
                    "FAKE_GH_FIXTURE": str(root / "fixture.json"), "FAKE_GH_LOG": str(root / "gh.log")}

    def claim(self, catalog):
        for name in ("output", "summary", "gh.log"):
            (self.root / name).write_text("")
        (self.root / "fixture.json").write_text(json.dumps({"catalog": catalog, "comments": []}))
        r = subprocess.run(["bash", "-e", str(self.root / "claim.sh")], cwd=self.root, env=self.env,
                           capture_output=True, text=True)
        output = dict(line.split("=", 1) for line in (self.root / "output").read_text().splitlines())
        return r.returncode, output.get("id"), r.stdout + r.stderr

    def test_every_form_of_the_next_id_line(self):
        rows = "| ID | Name |\n|----|------|\n| [D12](https://x/12) | Done |\n"
        for line in ("Next ID: **D74**", "**Next ID:** D74", "**Next ID**: D74", "Next ID: D74", "next id: d74",
                     "- Next ID: **D74**"):
            with self.subTest(line=line):
                code, reserved, out = self.claim(f"# Project Deliverable Catalog\n\n{line}\n\n{rows}")
                self.assertEqual((code, reserved), (0, "D74"), out)
                self.assertNotIn("::warning::", out)

    def test_a_comment_that_names_the_line_doesnt_count(self):
        code, reserved, out = self.claim("<!-- keep this form: **Next ID:** D99 -->\nNext ID: **D74**\n")
        self.assertEqual((code, reserved), (0, "D74"), out)

    def test_a_catalog_with_no_rows_yet(self):
        code, reserved, out = self.claim("# Project Deliverable Catalog\n\nNext ID: **D1**\n\n## Active Deliverables\n")
        self.assertEqual((code, reserved), (0, "D1"), out)

    def test_the_rows_set_the_floor(self):
        code, reserved, out = self.claim("Next ID: **D5**\n\n| ID | Name |\n|----|------|\n| D12 | x |\n")
        self.assertEqual((code, reserved), (0, "D13"), out)

    def test_no_next_id_line_warns_and_reserves_past_the_rows(self):
        code, reserved, out = self.claim("| ID | Name |\n|----|------|\n| D12 | x |\n")
        self.assertEqual((code, reserved), (0, "D13"), out)
        self.assertIn("::warning::docs/_index.md has no Next ID line", out)


class OpenFixtures:
    """An issue whose own PR may be open, and the PRs as GitHub lists them."""

    APP = json.loads((FACTORY / "factory.json").read_text())["app"]["user_id"]

    def data(self, pulls, decided=True, labels=("factory:ready-to-plan",)):
        decision = '<!-- factory-triage: {"state":"ready-to-plan","tier":"lite","advisor":"none"} -->\nReady.'
        issue = {"user": {"id": 1}, "body": "", "labels": [{"name": n} for n in labels]}
        out = {"issue": issue, "repos/o/r/issues/7": issue,
               "repos/o/r/issues/7/comments": [{"id": 1, "user": {"type": "Bot", "id": self.APP, "login": "app"},
                                                "body": decision}] if decided else []}
        if pulls is not None:
            out["repos/o/r/pulls"] = pulls
        return out

    def plan_pr(self, ref="factory/7-plan"):
        return {"number": 304, "state": "open", "head": {"ref": ref, "repo": {"full_name": "o/r"}},
                "base": {"ref": "main", "repo": {"default_branch": "main"}}, "user": {"id": self.APP}}


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class PlanAlreadyOpen(OpenFixtures, unittest.TestCase):
    """No work twice (CD, 2026-12-15): an issue whose own plan PR is still open, waiting for CD's approval, isn't
    planned again. Triage doesn't start the plan run, and a plan run reached anyway (CD's label, a reply's restart)
    plans nothing: both say the plan is open in #N, with what ends the wait, and leave the issue as that PR has it,
    where the run failed on the PR's existing branch and left factory:ready-to-plan behind."""

    def claim(self, pulls, decided=True):
        from test_starts import Steps, step
        env = {"APP_TOKEN": "app", "ISSUE_NUMBER": "7", "TIER": "auto", "GITHUB_RUN_ID": "991"}
        # The check first; the mode only when nothing is open (its step's condition).
        return Steps().run_steps(self.data(pulls, decided), {"ISSUE_NUMBER": "7"},
                                 (step("factory-plan.yml", "Is the issue's plan already open"), env),
                                 (step("factory-plan.yml", "Choose the mode"), lambda out: None if out.get("pr") else env))

    def test_a_plan_run_with_its_plan_open_plans_nothing(self):
        results, outputs, writes = self.claim([self.plan_pr()])
        self.assertEqual([r.returncode for r in results], [0], [r.stdout + r.stderr for r in results])
        self.assertEqual(outputs, {"looked": "yes", "pr": "304"})
        comment = [w["call"] for w in writes if w.get("call", [])[:2] == ["issue", "comment"]]
        self.assertEqual(len(comment), 1)
        self.assertIn("**The plan for this issue is already open in #304**, waiting for your approval, so this run "
                      "plans nothing. **What ends the wait:** merge #304 to approve the plan and start execution, "
                      "request changes on it, or close it, delete its branch and add `factory:ready-to-plan` to plan "
                      "afresh.", comment[0][-1])
        # A notice that only says something waits: never the history cutoff that would make a reply CD posted before
        # it history (reply_state.only_a_wait).
        import reply_state
        self.assertTrue(comment[0][-1].startswith('<!-- factory-queued: {"v":1,"kind":"planned","item":7,"pr":304'))
        self.assertTrue(reply_state.only_a_wait({"body": comment[0][-1]}))
        # Back to the state the open PR gives the issue: no state label left behind.
        self.assertIn(["issue", "edit", "7", "--remove-label", "factory:ready-to-plan"],
                      [w["call"] for w in writes if w.get("call", [])[:2] == ["issue", "edit"]])
        # A re-run of the job (its label change failed) finds the notice and doesn't say it twice.
        from test_starts import Steps, step
        data = self.data([self.plan_pr()])
        data["repos/o/r/issues/7/comments"].append({"id": 2, "user": {"type": "Bot", "id": self.APP},
                                                    "body": comment[0][-1]})
        again_results, _, again = Steps().run_steps(
            data, {"ISSUE_NUMBER": "7"}, (step("factory-plan.yml", "Is the issue's plan already open"),
                                          {"APP_TOKEN": "app", "ISSUE_NUMBER": "7", "GITHUB_RUN_ID": "991"}))
        self.assertEqual([r.returncode for r in again_results], [0], [r.stdout + r.stderr for r in again_results])
        self.assertFalse([w for w in again if w.get("call", [])[:2] == ["issue", "comment"]])
        self.assertTrue([w for w in again if w.get("call", [])[:2] == ["issue", "edit"]])
        # And the run's jobs see it: the ID isn't reserved, and the planning job doesn't start (nor its failure report).
        plan = yaml.safe_load((WORKFLOWS / "factory-plan.yml").read_text())["jobs"]
        self.assertIn("needs.claim.outputs.open == ''", plan["plan"]["if"])
        self.assertEqual(plan["claim"]["outputs"]["open"], "${{ steps.open.outputs.pr }}")
        for name in ("Choose the mode", "Reserve the deliverable ID"):
            later = [s for s in plan["claim"]["steps"] if s.get("name") == name][0]
            self.assertEqual(later["if"], "steps.open.outputs.pr == ''")
        names = [s.get("name") for s in plan["claim"]["steps"]]
        self.assertLess(names.index("Is the issue's plan already open"), names.index("Choose the mode"))
        # A failed check is said as itself, not as a failed reservation; and a failure once the lookup worked is the
        # notice's or the label's.
        report = yaml.safe_dump(plan["report-failure"], width=1000)
        self.assertIn("Checking whether this issue's plan is already open failed", report)
        self.assertIn("This issue's plan is already open, and saying so or clearing its state label failed", report)
        self.assertEqual(plan["claim"]["outputs"]["open-check"], "${{ steps.open.outcome }}")
        self.assertEqual(plan["claim"]["outputs"]["open-looked"], "${{ steps.open.outputs.looked }}")


    def test_a_merged_spec_plans_at_full_tier_whatever_triage_said_since(self):
        # A re-triage said lite while the spec waited; the spec merged: the plan run (its restart's too, with no tier)
        # plans from the approved spec.
        data = {"repos/o/r/pulls?state=closed&head=o:factory/7-spec&per_page=20":
                [{"number": 300, "merged_at": "2026-12-16T00:00:00Z"}],
                "repos/o/r/pulls/300/files": [{"status": "added", "filename": "docs/current_work/specs/d25_x_spec.md"}]}
        from test_starts import Steps, step
        env = {"APP_TOKEN": "app", "ISSUE_NUMBER": "7", "TIER": "auto"}
        results, outputs, _ = Steps().run_steps({**self.data([]), **data}, {"ISSUE_NUMBER": "7"},
                                                (step("factory-plan.yml", "Choose the mode"), env))
        self.assertEqual(results[-1].returncode, 0, results[-1].stdout + results[-1].stderr)
        self.assertEqual((outputs["mode"], outputs["spec"]), ("full-plan", "docs/current_work/specs/d25_x_spec.md"))

    def test_a_run_with_no_triage_decision_says_so_too(self):
        # A plan opened by a manual dispatch (an explicit tier, no triage decision), then CD's start label: the check
        # comes before the mode, which would fail on the missing decision.
        results, outputs, writes = self.claim([self.plan_pr()], decided=False)
        self.assertEqual(([r.returncode for r in results], outputs), ([0], {"looked": "yes", "pr": "304"}))

    def test_a_spec_says_so_too(self):
        results, outputs, writes = self.claim([self.plan_pr("factory/7-spec")])
        self.assertEqual(outputs["pr"], "304")
        comment = [w["call"][-1] for w in writes if w.get("call", [])[:2] == ["issue", "comment"]][0]
        self.assertIn("**The spec for this issue is already open in #304**", comment)
        self.assertIn("merge #304 to approve the spec and start the plan", comment)
        comment = [w["call"][-1] for w in self.claim([self.plan_pr("factory/7-split")])[2]
                   if w.get("call", [])[:2] == ["issue", "comment"]][0]
        self.assertIn("**The split for this issue is already open in #304**", comment)
        self.assertNotIn("request changes", comment)

    def test_with_none_open_it_plans_and_a_failed_read_fails(self):
        results, outputs, writes = self.claim([])
        self.assertEqual([r.returncode for r in results], [0, 0])
        self.assertNotIn("pr", outputs)
        self.assertEqual(outputs["stage"], "plan")
        self.assertEqual(writes, [])
        # The open PRs can't be read: whether a plan is open isn't known, and the job fails rather than plan twice.
        results, _, writes = self.claim(None)
        self.assertEqual(results[-1].returncode, 1)
        self.assertIn("::error::whether #7's plan is already open isn't known", results[-1].stdout)
        self.assertEqual(writes, [])

    def triage(self, pulls, repro=False):
        from test_starts import Steps, step
        settings = {"browser": {"host": "10.0.0.5", "stages": ["reproduce"]}} if repro else {}
        result = {"state": "ready-to-plan", "tier": "lite", "advisor": "none", "needs_repro": repro,
                  "comment": "Same decision as before. The plan is waiting for your approval in PR #304.",
                  "advisor_reason": "", "questions": [],
                  "estimate": {"validity": "high", "correctness": "high", "effort": "light"}}
        return Steps().run_steps(
            self.data(pulls), {"ISSUE_NUMBER": "7", "DEFAULT_BRANCH": "main", "GITHUB_RUN_ID": "555",
                               "GITHUB_RUN_ATTEMPT": "1", "READ_TOKEN": "read"},
            ({"run": 'printf "%s" "$SETTINGS" > .github/factory/factory.json'},
             {"SETTINGS": json.dumps({**{k: v for k, v in json.loads((FACTORY / "factory.json").read_text()).items()
                                         if k != "browser"}, **settings})}),
            (step("factory-triage.yml", "Apply label and comment"), {"RESULT": json.dumps(result)}),
            ({"run": "cat comment.md"}, {}),
            (step("factory-triage.yml", "Start the next stage"),
             lambda out: None if out["open"] else {"REPRO": out["repro"], "STATE": out["state"]}))

    def test_triage_doesnt_start_a_plan_whose_plan_is_open(self):
        results, outputs, writes = self.triage([self.plan_pr()])
        self.assertEqual([r.returncode for r in results], [0, 0, 0], [r.stdout + r.stderr for r in results])
        self.assertEqual(outputs["open"], "304")
        self.assertIn("**Already open:** this issue's plan is waiting for your approval in #304, so the factory "
                      "doesn't plan it again. **What ends the wait:** merge #304 to approve the plan and start "
                      "execution, request changes on it, or close it, delete its branch and add "
                      "`factory:ready-to-plan` to plan afresh.", results[2].stdout)
        calls = [w["call"] for w in writes if "call" in w]
        self.assertFalse([c for c in calls if c[:2] == ["workflow", "run"]])
        # No factory:ready-to-plan: the issue keeps the state its open plan PR gives it.
        edits = [c for c in calls if c[:2] == ["issue", "edit"]]
        self.assertIn(["issue", "edit", "7", "--remove-label", "factory:ready-to-plan"], edits)
        self.assertFalse([c for c in edits if "--add-label" in c])
        dispatch = [s for s in yaml.safe_load((WORKFLOWS / "factory-triage.yml").read_text())["jobs"]["apply"]["steps"]
                    if s.get("name") == "Start the next stage"][0]
        self.assertIn("steps.apply.outputs.open == ''", dispatch["if"])

    def test_triage_with_no_plan_open_starts_it_as_before(self):
        for pulls in ([], [self.plan_pr("factory/7-impl")], None):
            with self.subTest(pulls=pulls):
                results, outputs, writes = self.triage(pulls)
                self.assertEqual([r.returncode for r in results], [0, 0, 0, 0], [r.stderr for r in results])
                self.assertEqual(outputs["open"], "")
                self.assertNotIn("Already open", results[2].stdout)
                self.assertEqual([w["call"][2] for w in writes if w.get("call", [])[:2] == ["workflow", "run"]],
                                 ["factory-plan.yml"])
                if pulls is None:
                    # A read that fails starts it as before: the plan run's claim job checks again.
                    self.assertIn("::warning::whether #7's plan is already open isn't known", results[1].stdout)

    def test_triage_never_starts_a_reproduction_on_a_read_that_failed(self):
        # Reproduction starts before any plan run's check: it waits for a read that works.
        results, _, writes = self.triage(None, repro=True)
        self.assertEqual(results[-1].returncode, 1)
        self.assertIn("::error::whether #7's plan is already open isn't known, so reproduction doesn't start",
                      results[-1].stdout)
        self.assertEqual(writes, [])
        # The failure report says why, not that the result broke the rules.
        triage = yaml.safe_load((WORKFLOWS / "factory-triage.yml").read_text())["jobs"]
        self.assertEqual(triage["apply"]["outputs"]["withheld"], "${{ steps.apply.outputs.withheld }}")
        self.assertIn("whether its plan is already open couldn't be read", yaml.safe_dump(triage["report-failure"], width=1000))
        # With the PRs read, and none open, it reproduces as before.
        results, _, writes = self.triage([], repro=True)
        self.assertEqual([w["call"][2:] for w in writes if w.get("call", [])[:2] == ["workflow", "run"]],
                         [["factory-implement.yml", "--ref", "main", "-f", "issue_number=7", "-f",
                           "continuation=555.1", "-f", "reproduce=true"]])


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class CodeAlreadyOpen(OpenFixtures, unittest.TestCase):
    """No work twice (CD, 2026-12-16): the same for implementation. An issue whose own code PR (factory/<n>-impl) is
    still open isn't implemented again: a re-triage's ready-for-dispatch doesn't start implement, and an implement run
    reached anyway starts nothing. Both say the code PR is open in #N, with what ends the wait, and the issue keeps the
    PR's state, where the run failed on the PR's existing branch."""

    def code_pr(self):
        return self.plan_pr("factory/7-impl")

    def triage_code(self, pulls, labels=("factory:triage", "factory:review-capped")):
        from test_starts import Steps, step
        result = {"state": "ready-for-dispatch", "tier": "direct", "advisor": "none", "needs_repro": False,
                  "comment": "Ready to run directly.", "advisor_reason": "", "questions": [],
                  "estimate": {"validity": "high", "correctness": "high", "effort": "light"}}
        return Steps().run_steps(
            self.data(pulls, labels=labels), {"ISSUE_NUMBER": "7", "DEFAULT_BRANCH": "main", "GITHUB_RUN_ID": "555",
                                              "GITHUB_RUN_ATTEMPT": "1", "READ_TOKEN": "read"},
            (step("factory-triage.yml", "Apply label and comment"), {"RESULT": json.dumps(result)}),
            ({"run": "cat comment.md"}, {}),
            (step("factory-triage.yml", "Start the next stage"),
             lambda out: None if out["open"] else {"REPRO": out["repro"], "STATE": out["state"]}))

    def test_triage_doesnt_start_implement_while_its_code_pr_is_open(self):
        results, outputs, writes = self.triage_code([self.code_pr()])
        self.assertEqual([r.returncode for r in results], [0, 0], [r.stdout + r.stderr for r in results])
        self.assertEqual(outputs["open"], "304")
        self.assertIn("**Already open:** this issue's code PR is open in #304, so the factory doesn't start "
                      "implementation again. **What ends the wait:** review #304 and merge it when it's ready, ask for "
                      "changes on it", results[1].stdout)
        calls = [w["call"] for w in writes if "call" in w]
        self.assertFalse([c for c in calls if c[:2] == ["workflow", "run"]])
        # The PR's own state stays: only CD's start label goes, and no ready-for-dispatch is added.
        edits = [c for c in calls if c[:2] == ["issue", "edit"]]
        self.assertIn(["issue", "edit", "7", "--remove-label", "factory:triage"], edits)
        self.assertFalse([c for c in edits if "--add-label" in c or "factory:review-capped" in " ".join(c)])

    def test_triage_with_no_code_pr_open_starts_implement_as_before(self):
        for pulls in ([], [self.plan_pr()]):
            with self.subTest(pulls=pulls):
                results, outputs, writes = self.triage_code(pulls, labels=("factory:triage",))
                self.assertEqual([r.returncode for r in results], [0, 0, 0], [r.stderr for r in results])
                self.assertEqual(outputs["open"], "")
                self.assertEqual([w["call"][2] for w in writes if w.get("call", [])[:2] == ["workflow", "run"]],
                                 ["factory-implement.yml"])

    def test_triage_withholds_its_decision_on_a_read_that_failed(self):
        # Its labels would replace the open PR's state (review-capped, gate), which implement's start can't put back:
        # nothing is posted or labelled, and the failure report says why.
        results, outputs, writes = self.triage_code(None)
        self.assertEqual(results[0].returncode, 1)
        self.assertIn("::error::whether #7's code PR is already open isn't known, so the decision isn't applied",
                      results[0].stdout)
        self.assertEqual((outputs.get("withheld"), writes), ("implement", []))
        report = yaml.safe_dump(yaml.safe_load((WORKFLOWS / "factory-triage.yml").read_text())["jobs"]["report-failure"],
                                width=1000)
        self.assertIn("whether its code PR is already open couldn't be read", report)

    def start(self, pulls, inputs=None):
        """implement's start job: the code-PR check (when its condition holds), then start or hold."""
        from test_starts import Steps, step
        check = step("factory-implement.yml", "Is the issue's code PR already open")
        hold = step("factory-implement.yml", "Start or hold")
        env = {"ISSUE_NUMBER": "7", "RUN_ID": "991", "APP_TOKEN": "app", "HALTED": "", "WAITING": "", "CUTOFF": ""}
        return Steps().run_steps(self.data(pulls, labels=("factory:ready-for-dispatch", "factory:review-capped")),
                                 {"ISSUE_NUMBER": "7"}, (check, env),
                                 (hold, lambda out: {**env, "CODE_PR": out.get("pr", ""), "CODE_WAYS": out.get("ways", "")}))

    def test_an_implement_run_with_its_code_pr_open_starts_nothing(self):
        results, outputs, writes = self.start([self.code_pr()])
        self.assertEqual([r.returncode for r in results], [0, 0], [r.stdout + r.stderr for r in results])
        self.assertEqual((outputs["pr"], outputs["go"]), ("304", "false"))
        comment = [w["call"][-1] for w in writes if w.get("call", [])[:2] == ["issue", "comment"]]
        self.assertEqual(len(comment), 1)
        self.assertIn("**This issue's code PR is already open in #304**, so this run starts nothing. **What ends the "
                      "wait:** review #304 and merge it when it's ready", comment[0])
        import reply_state
        self.assertTrue(comment[0].startswith('<!-- factory-queued: {"v":1,"kind":"code","item":7,"pr":304,"run":991}'))
        self.assertTrue(reply_state.only_a_wait({"body": comment[0]}))
        self.assertEqual([w["call"] for w in writes if w.get("call", [])[:2] == ["issue", "edit"]],
                         [["issue", "edit", "7", "--remove-label", "factory:ready-for-dispatch"]])
        # A re-run of the job (its label change failed) finds the notice and doesn't say it twice.
        data = self.data([self.code_pr()], labels=("factory:ready-for-dispatch",))
        data["repos/o/r/issues/7/comments"] = [{"id": 2, "user": {"type": "Bot", "id": self.APP}, "body": comment[0]}]
        from test_starts import Steps, step
        env = {"ISSUE_NUMBER": "7", "RUN_ID": "991", "APP_TOKEN": "app", "HALTED": "", "WAITING": "", "CUTOFF": ""}
        _, _, again = Steps().run_steps(data, {"ISSUE_NUMBER": "7"},
                                        (step("factory-implement.yml", "Is the issue's code PR already open"), env),
                                        (step("factory-implement.yml", "Start or hold"),
                                         lambda out: {**env, "CODE_PR": out.get("pr", ""), "CODE_WAYS": out.get("ways", "")}))
        self.assertFalse([w for w in again if w.get("call", [])[:2] == ["issue", "comment"]])
        self.assertTrue([w for w in again if w.get("call", [])[:2] == ["issue", "edit"]])
        # The check runs only for a fresh start that isn't held: a continued PR and a reproduction are its own work.
        start = yaml.safe_load((WORKFLOWS / "factory-implement.yml").read_text())["jobs"]["start"]
        check = [s for s in start["steps"] if s.get("name") == "Is the issue's code PR already open"][0]
        self.assertEqual(check["if"], "steps.halt.outputs.halted == '' && steps.replies.outputs.waiting == '' && "
                                      "inputs.continue_pr == '' && !inputs.reproduce")
        names = [s.get("name") or s.get("id") for s in start["steps"]]
        self.assertLess(names.index("Is the issue's code PR already open"), names.index("Start or hold"))
        app = [s for s in start["steps"] if s.get("id") == "app"][0]
        self.assertIn("steps.code.outputs.pr != ''", app["if"])
        self.assertEqual(start["outputs"]["code-pr"], "${{ steps.code.outputs.pr }}")

    def report(self, **env):
        """implement's failure report, as it words a failed start."""
        from test_starts import Steps, step
        results, _, writes = Steps().run_steps(self.data([]), {"ISSUE_NUMBER": "7"},
                                               (step("factory-implement.yml", "Comment on the issue"), env))
        self.assertEqual(results[-1].returncode, 0, results[-1].stderr)
        return [w["call"][-1] for w in writes if w.get("call", [])[:2] == ["issue", "comment"]][0]

    def test_a_failed_start_says_which_part_failed(self):
        # The notice or the labels failed (in Start or hold, after the check found the PR), the lookup failed (the
        # check itself), or the halt check: three causes, three words.
        self.assertIn("This issue's code PR is already open in #304, and saying so or putting its labels back failed",
                      self.report(START="failure", CODE_CHECK="success", CODE_PR="304"))
        self.assertIn("Checking whether this issue's code PR is already open failed",
                      self.report(START="failure", CODE_CHECK="failure", CODE_PR=""))
        self.assertIn("The start check failed: whether the issue is under",
                      self.report(START="failure", CODE_CHECK="skipped", CODE_PR=""))

    def test_an_implement_run_with_none_open_goes_and_a_failed_read_fails(self):
        results, outputs, writes = self.start([self.plan_pr()])
        self.assertEqual(([r.returncode for r in results], outputs.get("go"), writes), ([0, 0], "true", []))
        results, _, writes = self.start(None)
        self.assertEqual(results[-1].returncode, 1)
        self.assertIn("::error::whether #7's code PR is already open isn't known", results[-1].stdout)
        self.assertEqual(writes, [])


class McpSlots(unittest.TestCase):
    """A step that loads the MCP config after its job's services.py wrote the services' servers into it needs their
    credential slots in its env: the config names ${FACTORY_SVC_n} (planning) or ${FACTORY_EXEC_SVC_n} (execution, or
    an entry for both tiers), and a slot it can't fill fails the config."""

    STEP = re.compile(r"(?m)^ {6}- name: ")
    JOB = re.compile(r"(?m)^ {2}(?=[a-z][a-z0-9-]*:\n)")

    def test_every_step_that_loads_the_services_has_their_slots(self):
        checked = 0
        for template in sorted((FACTORY / "templates").glob("factory-*.yml")):
            for job in self.JOB.split(template.read_text())[1:]:
                if "services.py" not in job:
                    continue
                # Slots set for the whole job (factory-smoke's stand-in services) count for every step.
                job_wide = set(re.findall(r'echo "(FACTORY_(?:EXEC_)?SVC_[0-9])=', job))
                for step in self.STEP.split(job)[1:]:
                    if "--mcp-config ${{ env.FACTORY_MCP_CONFIG }}" not in step:
                        continue
                    name = step.split("\n", 1)[0]
                    slots = set(re.findall(r"(FACTORY_(?:EXEC_)?SVC_[0-9]): \$\{\{ secrets\.", step)) | job_wide
                    self.assertTrue(slots, f"{template.name}: {name} loads the services' MCP config without their slots")
                    if not job_wide:
                        # A planning step holds the execution slots too: an entry for both tiers is in one of them.
                        planning = {f"FACTORY_SVC_{n}" for n in range(1, 5)}
                        execution = {f"FACTORY_EXEC_SVC_{n}" for n in range(1, 5)}
                        self.assertIn(slots, (planning | execution, execution), f"{template.name}: {name}")
                    checked += 1
        self.assertGreaterEqual(checked, 5)


if __name__ == "__main__":
    unittest.main()
