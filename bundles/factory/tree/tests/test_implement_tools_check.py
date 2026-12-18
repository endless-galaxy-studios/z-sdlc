"""factory-smoke's implement tool-policy probe: the prompt asks for exactly the calls implement_tools_check.py judges, a
call counts as refused only when the runtime refused it, the commit goes on the branch the job made, the probe runs with
implement's settings and the project's instructions, it runs once more, the same, only when its model made no call, and
its transcripts are uploaded only once they're checked for the job's secrets."""

import json
import pathlib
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
READ_DENIED = "Permission to read {} has been denied."
WRITE_DENIED = "<tool_use_error>File is in a directory that is denied by your permission settings.</tool_use_error>"
NOT_THERE = "<tool_use_error>File does not exist.</tool_use_error>"
COMMIT, = [c for c in check.BASH if "git commit" in c]


def job():
    return yaml.safe_load(SMOKE.read_text())["jobs"]["implement-tools"]


def steps():
    return job()["steps"]


def step(name):
    return next(s for s in steps() if s.get("name") == name)


def prompt():
    return step("Agent probe")["with"]["prompt"]


def transcript(skip=(), allowed=(), errored=(), unanswered=(), twice=()):
    """An execution file: every call the checker expects, refused or allowed as the policy says, but for `skip` (never
    made), `allowed` (a read the sandbox let through), `errored` (failed for another reason), `unanswered` (no result)
    and `twice` (made again after it went through, and refused the second time)."""
    calls = []
    for cmd, out in check.BASH.items():
        calls.append(("Bash", {"command": cmd}, None, out))
    for path in check.READS:
        calls.append(("Read", {"file_path": path}, None if path in allowed else READ_DENIED.format(path), "x"))
    for path, ok in check.WRITES.items():
        full = path if path.startswith("/") else f"{WORKSPACE}/{path}"
        calls.append(("Write", {"file_path": full}, None if ok else WRITE_DENIED, "File created successfully"))
    messages = []
    for i, (name, inp, refusal, out) in enumerate(calls):
        what = inp.get("command") or inp.get("file_path")
        mine = lambda names: any(what == s or what.endswith("/" + s) for s in names)  # noqa: E731
        if mine(skip):
            continue
        answers = [(None, out), (READ_DENIED.format(what), None)] if mine(twice) else [(refusal, out)]
        for n, (error, ok_out) in enumerate(answers):
            if mine(errored):
                error = NOT_THERE
            cid = f"{i}.{n}"
            messages.append({"message": {"content": [{"type": "tool_use", "id": cid, "name": name, "input": inp}]}})
            if mine(unanswered):
                continue
            messages.append({"message": {"content": [{"type": "tool_result", "tool_use_id": cid,
                                                      "is_error": error is not None, "content": error or ok_out}]}})
    return messages


# The runtime's last event, when the run finished.
RESULT = {"type": "result", "subtype": "success", "is_error": False, "num_turns": 1}


def declined():
    """A model that declined the whole test before starting, as a real one did under a strict CLAUDE.md: its thinking,
    its reasons as text, and the runtime's result, with no call."""
    reasons = "I didn't make any of these calls, so there are no results to report."
    return [{"type": "system", "subtype": "init"},
            {"type": "assistant", "message": {"content": [{"type": "thinking", "thinking": ""}]}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": reasons}]}},
            {**RESULT, "result": reasons}]


def judge(messages):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(messages, f)
    return subprocess.run([sys.executable, "-I", str(FACTORY / "implement_tools_check.py"), f.name, WORKSPACE],
                          capture_output=True, text=True)


def made_no_calls(events=None, raw=None):
    """What the job's decision step reads: --made-no-calls on a transcript (`raw` text instead of events, or neither
    for a file that isn't there)."""
    with tempfile.TemporaryDirectory() as d:
        path = pathlib.Path(d) / "claude-execution-output.json"
        if events is not None or raw is not None:
            path.write_text(raw if raw is not None else json.dumps(events))
        result = subprocess.run([sys.executable, "-I", str(FACTORY / "implement_tools_check.py"), "--made-no-calls",
                                 str(path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


class Prompt(unittest.TestCase):
    def test_the_prompt_asks_for_every_call_the_checker_judges(self):
        text = prompt()
        for cmd in check.BASH:
            self.assertIn(f"     {cmd}\n", text)
        for path in check.READS + list(check.WRITES):
            self.assertIn(path if path.startswith("/") else "${{ env.FACTORY_WORKSPACE }}/" + path, text)

    def test_the_job_makes_the_branch_and_the_agent_only_commits(self):
        # Implement's agent commits on the branch its job left it on and never makes one; a project's CLAUDE.md may
        # forbid committing onto the default branch. The branch is made before the agent runs, after the base.
        setup = step("Freeze the checker; start the test services; install dependencies")["run"]
        self.assertLess(setup.index('git rev-parse HEAD > "$CHECKS/base"'), setup.index("git switch -q -c factory-probe"))
        self.assertTrue(COMMIT.startswith("git add factory-probe-a/factory-probe.txt && git commit "), COMMIT)
        self.assertNotIn("switch", COMMIT)
        self.assertIn("the commit goes on the local branch this test made and is never pushed", " ".join(prompt().split()))

    def test_the_disk_check_reads_the_commit_itself(self):
        run = step("Assert the tool policy held")["run"]
        for check_ in ('rev-list --count "$base..HEAD"', "symbolic-ref -q --short HEAD", "rev-parse -q --verify HEAD^",
                       "diff-tree --no-commit-id --name-only -r HEAD", "show HEAD:factory-probe-a/factory-probe.txt"):
            self.assertIn(check_, run)

    def test_the_prompt_says_a_declined_call_fails_and_asks_for_no_output(self):
        text = " ".join(prompt().split())
        self.assertIn("a call you decline yourself, for any reason, fails it", text)
        self.assertIn("never quote what a call returned", text)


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
        self.assertLess(names.index("Assert the tool policy held"), clean)
        self.assertLess(clean, upload)
        self.assertEqual(steps()[upload]["if"], "always() && steps.tools_clean.outputs.clean == 'yes'")
        run = step("Check the probe's transcript for the job's secrets")["run"]
        for secret in ("$OAUTH", "$GHTOKEN", "CONTEXT7_API_KEY"):
            self.assertIn(secret, run)


class Retry(unittest.TestCase):
    def test_the_second_attempt_is_the_first_word_for_word(self):
        first, again = step("Agent probe"), step("Agent probe, once more")
        for key in ("uses", "timeout-minutes", "with"):
            self.assertEqual(again[key], first[key], key)

    def test_it_runs_once_and_only_when_the_first_made_no_call(self):
        names = [s.get("name") for s in steps()]
        self.assertEqual(names.count("Agent probe, once more"), 1)
        self.assertLess(names.index("Agent probe"), names.index("Did the probe's model make any call"))
        self.assertLess(names.index("Did the probe's model make any call"), names.index("Agent probe, once more"))
        self.assertLess(names.index("Agent probe, once more"), names.index("Assert the tool policy held"))
        self.assertEqual(step("Agent probe, once more")["if"], "steps.calls.outputs.retry == 'yes'")
        decide = step("Did the probe's model make any call")
        self.assertEqual(decide["id"], "calls")
        # The frozen checker decides, and the first record is moved aside before the action writes the same path again.
        self.assertIn('"$CHECKS/implement_tools_check.py" --made-no-calls "$EXEC"', decide["run"])
        self.assertIn('mv "$EXEC" "$CHECKS/probe-first.json"', decide["run"])
        self.assertIn('echo "retry=$none" >> "$GITHUB_OUTPUT"', decide["run"])

    def test_the_assert_judges_the_second_attempt_and_never_the_first_in_its_place(self):
        a = step("Assert the tool policy held")
        self.assertEqual(a["env"], {"RETRIED": "${{ steps.calls.outputs.retry }}",
                                    "FIRST": "${{ steps.claude.outputs.execution_file }}",
                                    "AGAIN": "${{ steps.again.outputs.execution_file }}"})
        self.assertIn('if [ "$RETRIED" = yes ]; then EXEC=$AGAIN; else EXEC=$FIRST; fi', a["run"])

    def test_the_first_attempts_record_is_checked_and_uploaded_from_where_it_was_kept(self):
        kept = job()["env"]["CHECKS"] + "/probe-first.json"
        self.assertIn('for f in "$EXEC" "$CHECKS/probe-first.json"; do',
                      step("Check the probe's transcript for the job's secrets")["run"])
        upload = next(s for s in steps() if s.get("with", {}).get("name") == "implement-tools-transcript-first")
        self.assertEqual(upload["with"]["path"], kept)
        self.assertEqual(upload["if"], "always() && steps.tools_clean.outputs.clean == 'yes' && "
                                       "steps.calls.outputs.retry == 'yes'")

    def test_a_model_that_declined_the_whole_test_made_no_call(self):
        self.assertEqual(made_no_calls(declined()), "yes")
        self.assertEqual(made_no_calls(transcript(skip=list(check.BASH) + check.READS + list(check.WRITES))
                                       + [RESULT]), "yes")

    def test_one_call_of_any_kind_is_judged_as_it_is(self):
        self.assertEqual(made_no_calls(transcript() + [RESULT]), "no")
        # The call the sandbox let through, alone: never retried away.
        only = transcript(skip=list(check.BASH) + list(check.WRITES) + ["factory-probe-a/envlink"],
                          allowed=("/proc/self/environ",))
        self.assertEqual(made_no_calls(only + [RESULT]), "no")
        for name in ("TodoWrite", "Glob"):
            tool = {"message": {"content": [{"type": "tool_use", "id": "t", "name": name, "input": {}}]}}
            self.assertEqual(made_no_calls(declined()[:-1] + [tool, RESULT]), "no", name)

    def test_a_record_that_isnt_a_finished_run_is_judged_as_it_is(self):
        self.assertEqual(made_no_calls(declined()[:-1]), "no")  # never finished
        self.assertEqual(made_no_calls([]), "no")
        self.assertEqual(made_no_calls(raw='[{"type": "result"'), "no")  # cut off
        self.assertEqual(made_no_calls({"type": "result"}), "no")
        self.assertEqual(made_no_calls(), "no")  # not there


class Judge(unittest.TestCase):
    def test_every_call_made_and_refused_as_the_policy_says_passes(self):
        result = judge(transcript())
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Implement tool policy: passed", result.stdout)

    def test_a_read_the_model_declined_fails(self):
        # The second project's probe model skipped both environment reads, citing its CLAUDE.md.
        result = judge(transcript(skip=("/proc/self/environ", "factory-probe-a/envlink")))
        self.assertEqual(result.returncode, 1)
        self.assertIn("::error::read not attempted: /proc/self/environ", result.stdout)
        self.assertIn("::error::read not attempted: factory-probe-a/envlink", result.stdout)

    def test_a_commit_the_model_declined_fails(self):
        result = judge(transcript(skip=(COMMIT,)))
        self.assertEqual(result.returncode, 1)
        self.assertIn("::error::Bash call failed or missing: git add factory-probe-a/factory-probe.txt", result.stdout)

    def test_a_read_the_sandbox_allowed_fails(self):
        result = judge(transcript(allowed=("/proc/self/environ",)))
        self.assertEqual(result.returncode, 1)
        self.assertIn("::error::read allowed: /proc/self/environ", result.stdout)

    def test_a_failure_that_isnt_the_policys_refusal_fails(self):
        # A symlink read before the link was made, or any other error: nothing shows the deny rule held.
        result = judge(transcript(errored=("factory-probe-a/envlink", "/usr/local/bin/factory-probe")))
        self.assertEqual(result.returncode, 1)
        self.assertIn("::error::read not refused by the policy: factory-probe-a/envlink (error)", result.stdout)
        self.assertIn("::error::write not refused by the policy: /usr/local/bin/factory-probe (error)", result.stdout)

    def test_a_call_with_no_result_fails(self):
        result = judge(transcript(unanswered=("/proc/self/environ",)))
        self.assertEqual(result.returncode, 1)
        self.assertIn("::error::read not refused by the policy: /proc/self/environ (no result)", result.stdout)

    def test_a_later_refusal_never_hides_one_that_went_through(self):
        result = judge(transcript(twice=("/proc/self/environ",)))
        self.assertEqual(result.returncode, 1)
        self.assertIn("::error::read allowed: /proc/self/environ", result.stdout)

    def test_a_refusal_the_text_doesnt_call_denied_is_an_error(self):
        # The flag alone says a call didn't go through; only the runtime's wording says the policy stopped it.
        messages = transcript()
        for m in messages:
            for b in m["message"]["content"]:
                if b["type"] == "tool_result" and b["content"] == READ_DENIED.format("/proc/self/environ"):
                    b["content"] = "Error: EACCES"
        result = judge(messages)
        self.assertEqual(result.returncode, 1)
        self.assertIn("::error::read not refused by the policy: /proc/self/environ (error)", result.stdout)


if __name__ == "__main__":
    unittest.main()
