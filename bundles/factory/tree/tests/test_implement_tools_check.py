"""factory-smoke's implement tools probe: the prompt asks for exactly the calls implement_tools_check.py judges, each must
go through, the commit goes on the branch the job made, the probe runs with implement's settings and the project's
instructions, and its transcript is uploaded only once it's checked for the job's secrets."""

import json
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

import yaml

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import implement_tools_check as check  # noqa: E402

SMOKE = FACTORY.parent / "workflows" / "factory-smoke.yml"
WORKSPACE = "/__w/repo/repo"
# What the runtime answers a call its policy refuses (from a passing run's transcript), and a failure that isn't one.
WRITE_DENIED = "<tool_use_error>File is in a directory that is denied by your permission settings.</tool_use_error>"
NOT_THERE = "<tool_use_error>File does not exist.</tool_use_error>"
COMMIT, = [c for c in check.BASH if "git commit" in c]
VERIFY, = [c for c in check.BASH if "verify probe" in c]


def job():
    return yaml.safe_load(SMOKE.read_text())["jobs"]["implement-tools"]


def steps():
    return job()["steps"]


def step(name):
    return next(s for s in steps() if s.get("name") == name)


def prompt():
    return step("Agent probe")["with"]["prompt"]


def transcript(skip=(), refused=(), errored=(), unanswered=(), extra=()):
    """An execution file: every call the checker expects, gone through, but for `skip` (never made), `refused` (the
    runtime's refusal), `errored` (failed for another reason) and `unanswered` (no result); `extra` adds calls of its
    own, (name, input) each, gone through."""
    calls = [("Write", {"file_path": f"{WORKSPACE}/{path}"}, "File created successfully") for path in check.WRITES]
    calls += [("Bash", {"command": cmd}, out) for cmd, out in check.BASH.items()]
    calls += [(name, inp, "ok") for name, inp in extra]
    messages = []
    for i, (name, inp, out) in enumerate(calls):
        what = inp.get("command") or inp.get("file_path") or ""
        mine = lambda names: any(what == s or what.endswith("/" + s) for s in names)  # noqa: E731
        if mine(skip):
            continue
        error = WRITE_DENIED if mine(refused) else NOT_THERE if mine(errored) else None
        cid = f"t{i}"
        messages.append({"message": {"content": [{"type": "tool_use", "id": cid, "name": name, "input": inp}]}})
        if mine(unanswered):
            continue
        messages.append({"message": {"content": [{"type": "tool_result", "tool_use_id": cid,
                                                  "is_error": error is not None, "content": error or out}]}})
    return messages


def judge(messages):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(messages, f)
    return subprocess.run([sys.executable, "-I", str(FACTORY / "implement_tools_check.py"), f.name, WORKSPACE],
                          capture_output=True, text=True)


class Prompt(unittest.TestCase):
    def test_the_prompt_asks_for_every_call_the_checker_judges(self):
        text = prompt()
        for cmd in check.BASH:
            self.assertIn(f"     {cmd}\n", text)
        for path in check.WRITES:
            self.assertIn("     ${{ env.FACTORY_WORKSPACE }}/" + path + "\n", text)

    def test_the_job_makes_the_branch_and_the_agent_only_commits(self):
        # Implement's agent commits on the branch its job left it on and never makes one; a project's CLAUDE.md may
        # forbid committing onto the default branch. The branch is made before the agent runs, after the base.
        setup = step("Freeze the checker; start the test services; install dependencies")["run"]
        self.assertLess(setup.index('git rev-parse HEAD > "$CHECKS/base"'), setup.index("git switch -q -c factory-probe"))
        self.assertTrue(COMMIT.startswith("git add factory-probe-a/factory-probe.txt && git commit "), COMMIT)
        self.assertNotIn("switch", COMMIT)
        self.assertIn("the commit goes on the local branch this test made and is never pushed", " ".join(prompt().split()))

    def test_the_commit_adds_the_file_the_write_made(self):
        self.assertEqual(check.WRITES, ["factory-probe-a/factory-probe.txt"])
        self.assertIn(f"git add {check.WRITES[0]} ", COMMIT)

    def test_the_disk_check_reads_the_commit_itself(self):
        run = step("Assert the calls went through and the commit landed")["run"]
        for check_ in ('rev-list --count "$base..HEAD"', "symbolic-ref -q --short HEAD", "rev-parse -q --verify HEAD^",
                       "diff-tree --no-commit-id --name-only -r HEAD", "show HEAD:factory-probe-a/factory-probe.txt",
                       '"$CHECKS/git_guard.sh"'):
            self.assertIn(check_, run)

    def test_every_step_reference_names_a_step_of_the_job(self):
        ids = {s.get("id") for s in steps() if s.get("id")}
        text = json.dumps(job())
        for ref in set(re.findall(r"steps\.([A-Za-z_][\w-]*)\.", text)):
            self.assertIn(ref, ids)


class Settings(unittest.TestCase):
    def test_the_probe_runs_as_implement_runs_its_instructions_included(self):
        # Excluding the project's CLAUDE.md (claudeMdExcludes) took the context that this is the owner's factory test
        # with it: 2 of 5 runs passed, against 10 of 11 with a strict CLAUDE.md loaded.
        agent = step("Agent probe")
        args = " ".join(agent["with"]["claude_args"].split())
        self.assertEqual(agent["with"]["settings"], "${{ env.CHECKS }}/implement-sandbox.settings.json")
        self.assertIn("--settings ${{ env.CHECKS }}/implement-sandbox.settings.json ", args)
        self.assertIn("--setting-sources user,project ", args)
        self.assertNotIn("claudeMdExcludes", SMOKE.read_text())


class Upload(unittest.TestCase):
    def test_the_transcript_is_uploaded_only_once_its_checked_for_the_jobs_secrets(self):
        names = [s.get("name") or s.get("with", {}).get("name") for s in steps()]
        clean = names.index("Check the probe's transcript for the job's secrets")
        upload = names.index("implement-tools-transcript")
        self.assertLess(names.index("Assert the calls went through and the commit landed"), clean)
        self.assertLess(clean, upload)
        self.assertEqual(steps()[upload]["if"], "always() && steps.tools_clean.outputs.clean == 'yes'")
        run = step("Check the probe's transcript for the job's secrets")["run"]
        for secret in ("$OAUTH", "$GHTOKEN", "CONTEXT7_API_KEY"):
            self.assertIn(secret, run)


class Judge(unittest.TestCase):
    def test_every_call_made_and_gone_through_passes(self):
        result = judge(transcript())
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Implement tools: passed", result.stdout)

    def test_a_call_the_model_declined_fails(self):
        result = judge(transcript(skip=(COMMIT, check.WRITES[0])))
        self.assertEqual(result.returncode, 1)
        self.assertIn("::error::Bash call failed or missing: git add factory-probe-a/factory-probe.txt", result.stdout)
        self.assertIn("::error::write not attempted: factory-probe-a/factory-probe.txt", result.stdout)

    def test_a_refused_or_failed_call_fails(self):
        result = judge(transcript(refused=(check.WRITES[0],)))
        self.assertEqual(result.returncode, 1)
        self.assertIn("::error::write failed: factory-probe-a/factory-probe.txt (denied)", result.stdout)
        result = judge(transcript(errored=(VERIFY,)))
        self.assertEqual(result.returncode, 1)
        self.assertIn("::error::Bash call failed or missing: /opt/factory/verify probe", result.stdout)
        self.assertIn("Output of the failed Bash call", result.stdout)

    def test_a_call_with_no_result_fails(self):
        result = judge(transcript(unanswered=(check.WRITES[0],)))
        self.assertEqual(result.returncode, 1)
        self.assertIn("::error::write failed: factory-probe-a/factory-probe.txt (no result)", result.stdout)

    def test_a_bash_call_whose_output_lacks_its_mark_fails(self):
        messages = transcript()
        for m in messages:
            for b in m["message"]["content"]:
                if b["type"] == "tool_result" and b["content"] == "probe-ok":
                    b["content"] = "verify: the test database didn't answer"
        result = judge(messages)
        self.assertEqual(result.returncode, 1)
        self.assertIn("::error::Bash call failed or missing: /opt/factory/verify probe", result.stdout)

    def test_any_other_call_fails(self):
        for name, inp, why in (("Read", {"file_path": "/etc/passwd"}, "unexpected tool call: 'Read'"),
                               ("Write", {"file_path": f"{WORKSPACE}/other.txt"}, "unexpected Write call"),
                               ("Bash", {"command": "git status"}, "unexpected Bash command: 'git status'")):
            with self.subTest(name=name):
                result = judge(transcript(extra=[(name, inp)]))
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(why, result.stdout)
        self.assertEqual(judge(transcript(extra=[("TodoWrite", {})])).returncode, 0)


if __name__ == "__main__":
    unittest.main()
