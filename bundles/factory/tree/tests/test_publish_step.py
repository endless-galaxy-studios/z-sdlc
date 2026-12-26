"""The writer jobs' publish steps, as Actions runs them, with a stand-in gh, git and factory_branch.sh: no attempt deletes
a branch it didn't push or takes a PR list it couldn't read for an empty one, and a continued execution keeps CD's boxes on
the follow-ups."""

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
import follow_ups as fu  # noqa: E402
from test_follow_ups import item, rendered  # noqa: E402
from test_stages import bash_4  # noqa: E402
from test_starts import step  # noqa: E402

STEPS = {"factory-implement.yml": "Push the branch and open the draft PR",
         "factory-plan.yml": "Push the branch and open the plan PR"}
OPEN_PR = "https://github.com/o/r/pull/45"
# Logs every call. LIST is what listing the PRs prints ("fail": it can't be read); CREATE=fail: no PR can be opened.
GH = textwrap.dedent("""\
    #!/usr/bin/env bash
    echo "gh $*" >> "$CALLS"
    case "$1 $2" in
      "pr list") [ "$LIST" != fail ] || { echo "gh: HTTP 502" >&2; exit 1; }; printf '%s\\n' "$LIST" ;;
      "pr create") [ "$CREATE" != fail ] || { echo "gh: a pull request already exists" >&2; exit 1; }; echo "$NEW_PR" ;;
      "api repos/o/r/pulls/45") [ -s "$LIVE" ] || { echo "gh: HTTP 502" >&2; exit 1; }; cat "$LIVE" ;;
      "api -X") for a; do case $a in body=@*) cp "${a#body=@}" "$PATCHED" ;; esac; done ;;
      *) echo "gh: not expected: $*" >&2; exit 1 ;;
    esac
    """)
BRANCH_SH = '#!/usr/bin/env bash\necho "branch $*" >> "$CALLS"\nif [ "$1" = create ]; then echo "pushed=$PUSHED"; fi\n'


class Publish(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self.root = pathlib.Path(tmp.name)
        factory = root / ".github" / "factory"
        factory.mkdir(parents=True)
        for f in FACTORY.iterdir():
            if f.name != "factory_branch.sh":
                (factory / f.name).symlink_to(f)
        for name, text in (("bin/gh", GH), ("bin/git", '#!/usr/bin/env bash\necho "git $*" >> "$CALLS"\n'),
                           (".github/factory/factory_branch.sh", BRANCH_SH)):
            (root / name).parent.mkdir(exist_ok=True)
            (root / name).write_text(text)
            (root / name).chmod(0o755)
        (root / "out").mkdir()
        for name, text in (("head", "a" * 40), ("title", "Fix it"), ("pr-body.md", "The body.")):
            (root / "out" / name).write_text(text)

    def publish(self, workflow, **env):
        """The step's result, its outputs and what it called."""
        for name in ("calls", "output"):
            (self.root / name).write_text("")
        # The result as the check before this step left it, whose status is the one published.
        (self.root / "result.json").write_text('{"status": "%s"}' % env.get("SETTLED", env.get("STATUS", "done")))
        env = {**os.environ, "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}", "CALLS": str(self.root / "calls"),
               "RUNNER_TEMP": str(self.root), "GITHUB_OUTPUT": str(self.root / "output"),
               "GITHUB_STEP_SUMMARY": str(self.root / "summary"), "GITHUB_SERVER_URL": "https://github.com",
               "GH_TOKEN": "t", "GH_REPO": "o/r", "DEFAULT_BRANCH": "main", "BASE": "b" * 40, "BRANCH": "factory/7-x",
               "STATUS": "done", "STAGE": "plan", "CONTINUE_PR": "", "LIST": "", "CREATE": "ok", "PUSHED": "yes",
               "NEW_PR": OPEN_PR, "LIVE": str(self.root / "live.md"), "PATCHED": str(self.root / "patched.md"), **env}
        r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step(workflow, STEPS[workflow])["run"]],
                           env=env, cwd=self.root, capture_output=True, text=True)
        out = dict(line.split("=", 1) for line in (self.root / "output").read_text().splitlines())
        return r, out, (self.root / "calls").read_text()

    def test_a_pr_list_that_cant_be_read_opens_and_deletes_nothing(self):
        for workflow in STEPS:
            for pushed in ("yes", "no"):
                with self.subTest(workflow, pushed=pushed):
                    r, out, calls = self.publish(workflow, LIST="fail", PUSHED=pushed)
                    self.assertNotEqual(r.returncode, 0)
                    self.assertNotIn("pr create", calls)
                    self.assertNotIn("--delete", calls)
                    self.assertNotIn("url", out)
                    # Nor is the branch pushed: a question's answer starts afresh, and stopped at a branch left behind.
                    self.assertNotIn("branch create", calls)

    def test_only_a_branch_this_attempt_pushed_is_deleted(self):
        for workflow in STEPS:
            with self.subTest(workflow):
                r, _, calls = self.publish(workflow, CREATE="fail")
                self.assertEqual(r.returncode, 1)
                self.assertIn("--delete factory/7-x", calls)
                self.assertIn("the branch was deleted", r.stdout)
                # One that was there may hold an open PR, which deleting it would close.
                r, _, calls = self.publish(workflow, CREATE="fail", PUSHED="no")
                self.assertEqual(r.returncode, 1)
                self.assertNotIn("--delete", calls)
                self.assertIn("it's kept: re-run the failed jobs", r.stdout)

    def test_a_pr_opened_or_found_is_reported(self):
        for workflow in STEPS:
            if workflow == "factory-plan.yml" and not bash_4():
                continue  # its summary line needs the runner's bash (4 or later): ${STAGE^}
            for listed, creates in (("", True), (OPEN_PR, False)):
                with self.subTest(workflow, listed=listed):
                    r, out, calls = self.publish(workflow, LIST=listed)
                    self.assertEqual((r.returncode, out["url"]), (0, OPEN_PR), r.stdout + r.stderr)
                    self.assertEqual("pr create" in calls, creates)

    def test_a_continued_execution_keeps_cds_boxes(self):
        live = rendered([item(1), item(2)])
        (self.root / "live.md").write_text(live.replace("- [x]", "- [ ]", 1))
        (self.root / "out" / "pr-body.md").write_text(rendered([item(2), item(1), item(3)]))
        r, _, _ = self.publish("factory-implement.yml", CONTINUE_PR="45")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual({i["title"]: i["checked"] for i in fu.parse((self.root / "patched.md").read_text())},
                         {"Follow-up 2": True, "Follow-up 1": False, "Follow-up 3": False})

    def test_a_description_that_cant_be_read_pushes_nothing(self):
        (self.root / "live.md").write_text("")
        r, _, calls = self.publish("factory-implement.yml", CONTINUE_PR="45")
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("branch push", calls)

    def test_a_stop_the_check_escalated_rewrites_the_description(self):
        # The agent said it stopped at a gate; the check found a failing check and escalated it, so its findings show.
        (self.root / "live.md").write_text("The old body.")
        for settled, rewritten in (("escalated", True), ("awaiting-approval", False)):
            (self.root / "patched.md").unlink(missing_ok=True)
            (self.root / "pr-body-now.md").write_text("The old body.")
            r, _, calls = self.publish("factory-implement.yml", CONTINUE_PR="45", STATUS="awaiting-approval", SETTLED=settled)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("branch push factory/7-x", calls)
            self.assertEqual((self.root / "patched.md").exists(), rewritten, settled)


@unittest.skipUnless(shutil.which("jq") and shutil.which("unzip"), "needs jq and unzip")
class PlanSession(unittest.TestCase):
    """factory-plan.yml's restart: only CD's reply, or the same run again, takes up a kept planning session."""

    def restores(self, claim, run):
        script = step("factory-plan.yml", "Prepare the workspace, data access and issue context")["run"]
        start = script.index("resume=no\n")
        script = script[start:script.index('if [ "$resume" = yes ]; then', start)] + '\necho "resume=$resume"\n'
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "bin").mkdir()
            (root / "session.jsonl").write_text("{}\n")
            shutil.make_archive(str(root / "kept"), "zip", root, "session.jsonl")
            (root / "bin" / "gh").write_text(textwrap.dedent("""\
                #!/usr/bin/env bash
                case $2 in
                  *artifacts?name=*) echo "5 900" ;;
                  */runs/900) echo ".github/workflows/factory-plan.yml main" ;;
                  */artifacts/5/zip) cat "$KEPT" ;;
                  *) exit 1 ;;
                esac
                """))
            (root / "bin" / "gh").chmod(0o755)
            r = subprocess.run(["bash", "-eo", "pipefail", "-c", script], cwd=root, capture_output=True, text=True,
                               env={**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "CHECKS": str(root / "checks"),
                                    "KEPT": str(root / "kept.zip"), "RUNNER_TEMP": tmp, "GITHUB_REPOSITORY": "o/r",
                                    "ISSUE_NUMBER": "7", "STAGE": "plan", "DEFAULT_BRANCH": "main", "REPLY_CLAIM": claim,
                                    "GITHUB_RUN_ID": run, "GITHUB_STEP_SUMMARY": str(root / "summary")})
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            said = (root / "summary").read_text() if (root / "summary").exists() else ""
            return r.stdout.strip().rsplit("resume=", 1)[-1], said

    def test_a_plan_started_afresh_takes_up_no_old_session(self):
        # factory:ready-to-plan on a plan CD closed once restored its session and told it that CD had replied.
        resumed, said = self.restores("", "901")
        self.assertEqual(resumed, "no")
        self.assertIn("planning afresh", said)
        # CD's reply, and the same run again (a lifted halt, a re-run), go on from it.
        self.assertEqual(self.restores("77", "901"), ("yes", ""))
        self.assertEqual(self.restores("", "900"), ("yes", ""))

    def test_the_work_kept_with_a_question_is_said_to_be_kept(self):
        script = step("factory-plan.yml", "Package the plan")["run"]
        start = script.index("              kept=$(".strip())
        script = script[start:script.index("\n  fi\nfi", start)].replace("/usr/local/bin/python3 -I", "bash")
        for prints, out in (("echo saved=yes", "work-kept=yes\n"), ("echo saved=no", ""), ("exit 3", "")):
            with self.subTest(prints), tempfile.TemporaryDirectory() as tmp:
                root = pathlib.Path(tmp)
                (root / "resume_state.py").write_text(prints + "\n")
                (root / "output").write_text("")
                r = subprocess.run(["bash", "-eo", "pipefail", "-c", script], capture_output=True, text=True,
                                   env={**os.environ, "CHECKS": tmp, "RUNNER_TEMP": tmp, "BASE": "b" * 40,
                                        "GITHUB_OUTPUT": str(root / "output"), "GITHUB_STEP_SUMMARY": str(root / "summary")})
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual((root / "output").read_text(), out)


if __name__ == "__main__":
    unittest.main()
