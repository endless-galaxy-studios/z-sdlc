"""stages.json, the one stage registry (z-sdlc's design for v4.0.0, F5), and what reads it or is held to it: resume's
restart, each stage workflow's run-name, and run_metrics.py's stage names."""
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
ROOT = FACTORY.parents[1]
sys.path.insert(0, str(FACTORY))
import stages  # noqa: E402

REGISTRY = stages.load()
TEMPLATES = FACTORY / "templates"
PLAN = "docs/current_work/planning/d12_widget_plan.md"


def sample_title(text):
    """A run's title as GitHub would show it: 12 for the item, a word for anything else."""
    return stages.EXPRESSION.sub(lambda m: "12" if m.group(1) in stages.ITEM_EXPRESSIONS else "x", text)


class Registry(unittest.TestCase):
    def test_every_workflow_is_a_template(self):
        for workflow in REGISTRY["workflows"]:
            self.assertTrue((TEMPLATES / workflow).exists(), workflow)

    def test_every_title_is_one_stages_or_none(self):
        for template in sorted(TEMPLATES.glob("*.yml")):
            text = stages.run_name(template.name)
            if not text:
                continue
            with self.subTest(template=template.name):
                hit = stages.match_title(sample_title(text))
                if template.name in REGISTRY["workflows"] and stages.title_pattern(text):
                    self.assertEqual((hit[0], hit[2]), (template.name, 12))
                else:
                    self.assertIsNone(hit)

    def test_each_stages_item_kind(self):
        """What each stage's #<n> is, from its template's run-name: a run-name that lost its number would drop the
        stage from what a halt finds."""
        kinds = {w: stages.title_pattern(stages.run_name(w) or "") for w in REGISTRY["workflows"]}
        self.assertEqual({w: k[1] for w, k in kinds.items() if k},
                         {"factory-triage.yml": "issue", "factory-plan.yml": "issue", "factory-implement.yml": "issue",
                          "factory-revise.yml": "pr", "factory-revise-doc.yml": "pr", "factory-gate.yml": "pr",
                          "factory-release.yml": "issue"})

    def test_titles_are_matched_whole(self):
        self.assertEqual(stages.match_title("factory-triage #123"), ("factory-triage.yml", "issue", 123))
        self.assertEqual(stages.match_title("factory-gate #12"), ("factory-gate.yml", "pr", 12))
        for title in ("factory-triage #12 x", "factory-triage #", "xfactory-triage #12", "factory-revise-trigger: PR #12",
                      "factory-gate-request: PR #12", "factory-release-pr: PR #12", "factory-triage #1a"):
            with self.subTest(title=title):
                self.assertIsNone(stages.match_title(title))
        self.assertEqual(stages.match_title("factory-revise-doc: PR #7 claim-none"), ("factory-revise-doc.yml", "pr", 7))
        self.assertEqual(stages.match_title("factory-revise: PR #7 claim-901"), ("factory-revise.yml", "pr", 7))
        # A title from before the claim word (2026-12-15) is no revise run's now.
        self.assertIsNone(stages.match_title("factory-revise: PR #7"))


class Resume(unittest.TestCase):
    """The markers resume restarts, as its stage case gave them before the registry."""

    def test_each_stage(self):
        cases = {
            ("triage", ""): ("factory-triage.yml", "factory:triage", []),
            ("triage", " from=plan"): ("factory-triage.yml", "factory:triage", []),
            ("implement", ""): ("factory-implement.yml", "factory:ready-for-dispatch", []),
            # A fix carried on after an unfinished stop asks on its PR (unfinished.py).
            ("implement", " pr=45"): ("factory-implement.yml", "factory:ready-for-dispatch", [("continue_pr", "45")]),
            ("execute", f" plan={PLAN}"): ("factory-implement.yml", "factory:ready-for-dispatch", [("plan", PLAN)]),
            ("execute", f" plan={PLAN} pr=34"):
                ("factory-implement.yml", "factory:ready-for-dispatch", [("plan", PLAN), ("continue_pr", "34")]),
            ("plan", ""): ("factory-plan.yml", "factory:ready-to-plan", []),
            ("reproduce", ""): ("factory-implement.yml", "factory:ready-to-plan", [("reproduce", "true")]),
        }
        for (stage, kv), want in cases.items():
            with self.subTest(stage=stage, kv=kv):
                self.assertEqual(stages.resume(stage, kv), want)

    def test_what_it_refuses(self):
        cases = {
            ("", ""): "no factory-stage marker",
            ("spec", ""): "no workflow handles stage 'spec' yet",
            ("execute", ""): "the execute marker names no plan",
            ("execute", " plan=docs/x.md"): "the execute marker's plan isn't one",
            ("execute", f" plan={PLAN}x"): "the execute marker's plan isn't one",
            ("execute", f" plan={PLAN} pr=12a"): "the execute marker's pr isn't one",
            ("execute", f" plan={PLAN} plan={PLAN}"): "gives plan twice",
            ("implement", " stray"): "isn't a key=value",
        }
        for (stage, kv), message in cases.items():
            with self.subTest(stage=stage, kv=kv):
                with self.assertRaises(stages.Refused) as e:
                    stages.resume(stage, kv)
                self.assertIn(message, str(e.exception))

    def test_the_command(self):
        r = subprocess.run([sys.executable, "-I", str(FACTORY / "stages.py"), "resume", "execute", f" plan={PLAN} pr=3"],
                           capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (0, f"factory-implement.yml\nfactory:ready-for-dispatch\nplan={PLAN}\n"
                                                       "continue_pr=3\n"), r.stderr)
        r = subprocess.run([sys.executable, "-I", str(FACTORY / "stages.py"), "resume", "spec", ""],
                           capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout, r.stderr.strip()), (1, "", "no workflow handles stage 'spec' yet"))

    def test_resume_reads_the_registry(self):
        text = (TEMPLATES / "factory-resume.yml").read_text()
        self.assertIn("python3 -I .github/factory/stages.py resume", text)
        self.assertNotIn('case "$stage" in', text)


def bash_4():
    try:
        v = subprocess.run(["bash", "-c", 'echo "${BASH_VERSINFO[0]}"'], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return False
    return int(v.stdout.strip()) >= 4


@unittest.skipUnless(bash_4(), "the step runs on the runner's bash (4 or later): an empty array under set -u")
class RestartStep(unittest.TestCase):
    """Resume's restart, run as GitHub runs the rendered step, with gh replaced: what it dispatches for each marker,
    and that a refused marker dispatches nothing and changes no label."""

    def script(self):
        import yaml
        workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "factory-resume.yml").read_text())
        return [s for s in workflow["jobs"]["resume"]["steps"] if s.get("id") == "restart"][0]["run"]

    def run_step(self, marker, recheck="go", waiting="true", recheck_again=""):
        import yaml
        workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "factory-resume.yml").read_text())
        script = [s for s in workflow["jobs"]["resume"]["steps"] if s.get("id") == "restart"][0]["run"]
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            (d / "gh").write_text(
                "#!/bin/bash\n"
                'case "$1 $2" in\n'
                '  "issue view") echo "${WAITING:-true}" ;;\n'
                # The marker's comment ID, its stage and its inputs, as the step's jq prints them.
                f'  "api repos/acme/widget/issues/7/comments") if [ -n "$MARKER" ]; then printf "500\\t%s\\n" "$MARKER"; fi ;;\n'
                f'  "issue edit"|"workflow run"|"issue comment") echo "$*" >> {d}/calls ;;\n'
                "esac\n")
            (d / "gh").chmod(0o755)
            # The claim's recheck (reply_act.py, which reads GitHub) answers as the case says; every other script runs.
            (d / "python3").write_text(
                "#!/bin/bash\n"
                'if [ "$2" = .github/factory/reply_act.py ] && [ "$3" = recheck ]; then\n'
                f'  echo "GH_TOKEN=$GH_TOKEN APP_TOKEN=$APP_TOKEN" > {d}/recheck-env\n'
                f'  if [ -e {d}/rechecked ] && [ -n "$RECHECK_AGAIN" ]; then printf "%s\\n" "$RECHECK_AGAIN"; exit 0; fi\n'
                f'  touch {d}/rechecked; printf "%s\\n" "$RECHECK"; exit 0\n'
                'fi\n'
                f'exec {sys.executable} "$@"\n')
            (d / "python3").chmod(0o755)
            for name in ("out", "calls"):
                (d / name).write_text("")
            env = {**os.environ, "PATH": f"{d}:{os.environ['PATH']}", "GITHUB_OUTPUT": str(d / "out"),
                   "GITHUB_STEP_SUMMARY": os.devnull, "RUNNER_TEMP": tmp, "GH_REPO": "acme/widget",
                   "ISSUE_NUMBER": "7", "DEFAULT_BRANCH": "main", "GH_TOKEN": "t", "DISPATCH_TOKEN": "d",
                   "MARKER": marker, "CLAIM": "901", "RUN_ID": "66", "RUN_URL": "https://run", "RECHECK": recheck,
                   "WAITING": waiting, "RECHECK_AGAIN": recheck_again}
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script], env=env, cwd=ROOT,
                               capture_output=True, text=True)
            calls = (d / "calls").read_text().splitlines()
            self.recheck_env = (d / "recheck-env").read_text().strip() if (d / "recheck-env").exists() else None
            return r, calls

    def test_the_recheck_hands_a_claim_back_as_the_app(self):
        # Its hand-back (a release marker) is the App's (APP_TOKEN), or the ledger never reads it; its reads of the
        # repository's runs are the job's (GH_TOKEN). bash assigns a prefix left to right, so the order matters.
        r, _ = self.run_step("implement\t pr=45", "skip\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.recheck_env, "GH_TOKEN=d APP_TOKEN=t")

    def test_what_each_marker_dispatches(self):
        # Each with the claim, whose replies the restarted stage reads as CD's answer (agent_job.sh issue-context).
        cases = {
            "triage\t from=plan": ["issue edit 7 --add-label factory:triage --remove-label factory:needs-input",
                                   "workflow run factory-triage.yml --ref main -f issue_number=7 -f claim=901"],
            f"execute\t plan={PLAN} pr=34": [
                "issue edit 7 --add-label factory:ready-for-dispatch --remove-label factory:needs-input",
                f"workflow run factory-implement.yml --ref main -f issue_number=7 -f claim=901 -f plan={PLAN} "
                "-f continue_pr=34"],
            "implement\t pr=45": [
                "issue edit 7 --add-label factory:ready-for-dispatch --remove-label factory:needs-input",
                "workflow run factory-implement.yml --ref main -f issue_number=7 -f claim=901 -f continue_pr=45"],
            "reproduce\t": ["issue edit 7 --add-label factory:ready-to-plan --remove-label factory:needs-input",
                            "workflow run factory-implement.yml --ref main -f issue_number=7 -f claim=901 "
                            "-f reproduce=true"],
        }
        for marker, want in cases.items():
            with self.subTest(marker=marker):
                r, calls = self.run_step(marker)
                self.assertEqual((r.returncode, calls), (0, want), r.stderr)

    def test_a_restart_that_already_ran_isnt_run_again(self):
        # No work is done twice (CD, 2026-12-15): the claim's recheck says skip, and the step says why and starts nothing.
        r, calls = self.run_step("implement\t pr=45", "skip\nNot started again: `factory-implement.yml` already started.")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(calls, ["issue comment 7 --body Not started again: `factory-implement.yml` already started. "
                                 "<sub>factory resume · [run](https://run)</sub>"])
        # A stage run working: the recheck handed the reply back and said so itself; the step adds nothing.
        r, calls = self.run_step("implement\t pr=45", "skip\n")
        self.assertEqual((r.returncode, calls), (0, []), r.stderr)

    def test_a_newer_question_than_the_one_checked_isnt_answered(self):
        # The recheck checked question 499; the newest marker, asked since, is 500: CD's answer isn't taken for it.
        r, calls = self.run_step("implement\t pr=45", "go\nfactory-implement.yml\n499")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith("issue comment 7 --body Not restarted: the factory asked a newer question"))
        # The recheck read again names the question (reply_act.py question_note) when it can.
        r, calls = self.run_step("implement\t pr=45", "go\nfactory-implement.yml\n499",
                                 recheck_again="skip\nNot restarted: the factory asked a newer question since your reply."
                                               "\n1. Which cache? (`1a` Redis)")
        # The second recheck may hand the reply back too: as the App, like the first.
        self.assertEqual(self.recheck_env, "GH_TOKEN=d APP_TOKEN=t")
        # (The fake logs a call per line: the note's two lines are two.)
        self.assertEqual("\n".join(calls), "issue comment 7 --body Not restarted: the factory asked a newer question "
                                           "since your reply.\n1. Which cache? (`1a` Redis) <sub>factory resume · "
                                           "[run](https://run)</sub>")
        # The question it checked restarts as before.
        r, calls = self.run_step("implement\t pr=45", "go\nfactory-implement.yml\n500")
        self.assertEqual((r.returncode, calls[-1]),
                         (0, "workflow run factory-implement.yml --ref main -f issue_number=7 -f claim=901 "
                             "-f continue_pr=45"))

    def test_an_issue_no_longer_waiting_says_so(self):
        # Another start moved it on since CD's reply: the issue says nothing restarted, not just the run's summary.
        r, calls = self.run_step("implement\t pr=45", waiting="false")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith("issue comment 7 --body Not restarted: this issue isn't waiting"))
        # Its stage reads CD's answer in the issue's thread whatever restarts it: nothing to say again.
        self.assertNotIn("again", calls[0])
        # Open and moved on, the recheck says what waits now (a newer question, or what going on would start), and never
        # hands the reply back there: what moved it on started any run working on it, which reads the answer.
        self.assertIn('"$CLAIM" --no-hand-back', self.script())
        r, calls = self.run_step("implement\t pr=45", "skip\nNot started: your reply was to answer the factory's "
                                 "question and restart implement, and this issue has moved on since.", waiting="false")
        self.assertEqual(calls, ["issue comment 7 --body Not started: your reply was to answer the factory's question "
                                 "and restart implement, and this issue has moved on since. <sub>factory resume · "
                                 "[run](https://run)</sub>"])

    def test_a_refused_marker_touches_nothing(self):
        for marker, message in (("", "#7: no factory-stage marker"), ("execute\t pr=3", "#7: the execute marker names no plan"),
                                ("spec\t", "#7: no workflow handles stage 'spec' yet")):
            with self.subTest(marker=marker):
                r, calls = self.run_step(marker)
                self.assertEqual((r.returncode, calls), (1, []))
                self.assertIn(f"::error::{message}", r.stdout)


class ClaimReachesTheStage(unittest.TestCase):
    """The reply handler's claim goes with a restart (resume, release) to the stage, which reads its replies as CD's
    answer, on the issue or a PR (process/factory.md D1 rule 7)."""

    def flow(self, name):
        import yaml
        return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())

    def test_each_restartable_stage_takes_the_claim(self):
        for name in ("factory-triage.yml", "factory-plan.yml", "factory-implement.yml"):
            with self.subTest(workflow=name):
                flow = self.flow(name)
                self.assertEqual(flow[True]["workflow_dispatch"]["inputs"]["claim"]["default"], "")
                self.assertEqual(flow["env"]["REPLY_CLAIM"], "${{ inputs.claim }}")
        # A fresh plan run (no saved session) is told how to read it, as a resumed one is.
        plan = [s for s in self.flow("factory-plan.yml")["jobs"]["plan"]["steps"] if "FACTORY_PROMPT<<" in s.get("run", "")]
        self.assertIn('if [ -n "${REPLY_CLAIM:-}" ]; then', plan[0]["run"])
        self.assertIn('"$prompt" "$claimed" "$data"', plan[0]["run"])
        # Reproduce reads a PR's replies too (reviews and inline comments need pull-requests: read).
        self.assertEqual(self.flow("factory-implement.yml")["jobs"]["reproduce"]["permissions"]["pull-requests"],
                         "read")

    def test_release_passes_its_claim(self):
        run = [s for s in self.flow("factory-release.yml")["jobs"]["release"]["steps"] if "gh workflow run" in s.get("run", "")]
        text = run[0]["run"]
        self.assertLess(text.index('if [ -n "$CLAIM" ]; then extra+=(-f claim="$CLAIM"); fi'),
                        text.index('gh workflow run "$workflow"'))


class Metrics(unittest.TestCase):
    def test_each_workflow_records_only_its_own(self):
        """A workflow records metrics only if its entry names some, and only names its entry lists (plan's is its
        claim's, plan or spec, read at run time)."""
        for template in sorted(TEMPLATES.glob("*.yml")):
            text = template.read_text()
            records = re.search(r"agent_job\.sh\"? metrics", text) is not None
            named = set(re.findall(r"agent_job\.sh\"? metrics ([a-z]+)\b", text))
            for value in re.findall(r"METRICS_STAGE: (.+)", text):
                named |= set(re.findall(r"'([a-z]+)'", value)) | set(re.findall(r"^([a-z]+)$", value.strip()))
            listed = set(REGISTRY["workflows"].get(template.name, {}).get("metrics", []))
            with self.subTest(template=template.name):
                self.assertEqual(records, bool(listed))
                self.assertLessEqual(named, listed)

if __name__ == "__main__":
    unittest.main()
