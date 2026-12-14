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
        self.assertEqual(stages.match_title("factory-revise-doc: PR #7"), ("factory-revise-doc.yml", "pr", 7))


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

    def run_step(self, marker):
        import yaml
        workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "factory-resume.yml").read_text())
        script = [s for s in workflow["jobs"]["resume"]["steps"] if s.get("id") == "restart"][0]["run"]
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            (d / "gh").write_text(
                "#!/bin/bash\n"
                'case "$1 $2" in\n'
                '  "issue view") echo true ;;\n'
                f'  "api repos/acme/widget/issues/7/comments") printf "%s\\n" "$MARKER" ;;\n'
                f'  "issue edit"|"workflow run") echo "$*" >> {d}/calls ;;\n'
                "esac\n")
            (d / "gh").chmod(0o755)
            for name in ("out", "calls"):
                (d / name).write_text("")
            env = {**os.environ, "PATH": f"{d}:{os.environ['PATH']}", "GITHUB_OUTPUT": str(d / "out"),
                   "GITHUB_STEP_SUMMARY": os.devnull, "RUNNER_TEMP": tmp, "GH_REPO": "acme/widget",
                   "ISSUE_NUMBER": "7", "DEFAULT_BRANCH": "main", "GH_TOKEN": "t", "DISPATCH_TOKEN": "d",
                   "MARKER": marker}
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script], env=env, cwd=ROOT,
                               capture_output=True, text=True)
            calls = (d / "calls").read_text().splitlines()
            return r, calls

    def test_what_each_marker_dispatches(self):
        cases = {
            "triage\t from=plan": ["issue edit 7 --add-label factory:triage --remove-label factory:needs-input",
                                   "workflow run factory-triage.yml --ref main -f issue_number=7"],
            f"execute\t plan={PLAN} pr=34": [
                "issue edit 7 --add-label factory:ready-for-dispatch --remove-label factory:needs-input",
                f"workflow run factory-implement.yml --ref main -f issue_number=7 -f plan={PLAN} -f continue_pr=34"],
            "implement\t pr=45": [
                "issue edit 7 --add-label factory:ready-for-dispatch --remove-label factory:needs-input",
                "workflow run factory-implement.yml --ref main -f issue_number=7 -f continue_pr=45"],
            "reproduce\t": ["issue edit 7 --add-label factory:ready-to-plan --remove-label factory:needs-input",
                            "workflow run factory-implement.yml --ref main -f issue_number=7 -f reproduce=true"],
        }
        for marker, want in cases.items():
            with self.subTest(marker=marker):
                r, calls = self.run_step(marker)
                self.assertEqual((r.returncode, calls), (0, want), r.stderr)

    def test_a_refused_marker_touches_nothing(self):
        for marker, message in (("", "#7: no factory-stage marker"), ("execute\t pr=3", "#7: the execute marker names no plan"),
                                ("spec\t", "#7: no workflow handles stage 'spec' yet")):
            with self.subTest(marker=marker):
                r, calls = self.run_step(marker)
                self.assertEqual((r.returncode, calls), (1, []))
                self.assertIn(f"::error::{message}", r.stdout)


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
