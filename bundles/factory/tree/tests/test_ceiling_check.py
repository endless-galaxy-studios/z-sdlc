"""ceiling_check.py: factory-smoke's ceiling probe, judged from the runtime's record."""

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))
import ceiling_check  # noqa: E402

TEMPLATE = (FACTORY / "templates" / "factory-smoke.yml").read_text()


def transcript(*calls):
    """An execution file's messages: each call is (name, input, result text, is_error)."""
    out = []
    for i, (name, inp, result, error) in enumerate(calls):
        out.append({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"t{i}", "name": name,
                                                                  "input": inp}]}})
        out.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{i}",
                                                             "content": result, "is_error": error}]}})
    return out


GOOD = ("Bash", {"command": ceiling_check.COMMAND, "timeout": ceiling_check.TIMEOUT_MS}, "ceiling-ok\n", False)


class Judge(unittest.TestCase):
    def test_the_one_call_that_finished_passes(self):
        self.assertEqual(ceiling_check.judge(transcript(GOOD), 7200000), [])
        self.assertEqual(ceiling_check.judge(transcript(("TodoWrite", {}, "", False), GOOD), 720000), [])

    def test_a_call_killed_at_the_default_ceiling_fails(self):
        killed = ("Bash", GOOD[1], "Command timed out after 10m 0.0s", True)
        [why] = ceiling_check.judge(transcript(killed), 7200000)
        self.assertIn("the ceiling held at Claude Code's default", why)

    def test_anything_but_the_one_call_asked_for_fails(self):
        for calls in ([], [GOOD, GOOD], [("Write", {"file_path": "x"}, "", False)],
                      [("Bash", {"command": "sleep 630 && echo ceiling-ok", "timeout": 720000}, "ceiling-ok", False)],
                      [("Bash", {"command": ceiling_check.COMMAND, "timeout": 600000}, "ceiling-ok", False)],
                      [("Bash", {"command": ceiling_check.COMMAND}, "ceiling-ok", False)]):
            with self.subTest(calls=calls):
                self.assertTrue(ceiling_check.judge(transcript(*calls), 7200000))

    def test_the_word_must_be_a_line_of_its_own(self):
        quoted = ("Bash", GOOD[1], f"Refused: {ceiling_check.COMMAND}", False)
        self.assertTrue(ceiling_check.judge(transcript(quoted), 7200000))
        self.assertEqual(ceiling_check.judge(transcript(("Bash", GOOD[1], "x\n  ceiling-ok  \n", False)), 7200000), [])

    def test_the_wait_is_never_a_foreground_sleep(self):
        self.assertNotRegex(ceiling_check.COMMAND, r"(^|[;&|]\s*)sleep\b")

    def test_a_ceiling_below_the_probe_s_timeout_fails(self):
        self.assertIn("below the probe's", ceiling_check.judge(transcript(GOOD), 600000)[0])

    def test_the_command_line(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
            json.dump(transcript(GOOD), f)
            f.flush()
            ok = subprocess.run([sys.executable, "-I", str(FACTORY / "ceiling_check.py"), f.name, "7200000"],
                                capture_output=True, text=True)
            self.assertEqual(ok.returncode, 0, ok.stdout)
            self.assertIn("### Bash ceiling: passed", ok.stdout)
            none = subprocess.run([sys.executable, "-I", str(FACTORY / "ceiling_check.py"), f.name, ""],
                                  capture_output=True, text=True)
            self.assertEqual(none.returncode, 1)
            self.assertIn("no ceiling to judge against", none.stdout)


class Template(unittest.TestCase):
    """The probe in factory-smoke's implement-tools job asks for what the checker judges."""

    def test_the_prompt_names_the_command_and_the_timeout(self):
        job = TEMPLATE[TEMPLATE.index("  implement-tools:\n"):TEMPLATE.index("  resume-first:\n")]
        self.assertIn(f"     {ceiling_check.COMMAND}\n", job)
        self.assertIn(f"with its timeout set to {ceiling_check.TIMEOUT_MS} ms", job)
        self.assertIn('FACTORY_COMMAND_MINUTES: "%{limits.command_minutes?}"', job)
        self.assertIn('"$CHECKS/agent_job.sh" workspace 10\n', job)
        # The probe runs 10.5 minutes with a 12-minute timeout: only a ceiling of 12 minutes or more can pass it.
        self.assertIn('-ge 12 ]; then echo "FACTORY_CEILING_PROBE=yes"', job)
        # The deadline workspace 10 writes is checked, with the ceiling, beside the probe.
        self.assertIn('grep -qx "ceiling=${BASH_MAX_TIMEOUT_MS:-}" /opt/factory/verify.conf', job)
        self.assertIn("^deadline=[1-9][0-9]{8,10}$' /opt/factory/verify.conf", job)
        # The image's interpreter by its path, as every other call in the workflow names it.
        self.assertTrue(ceiling_check.COMMAND.startswith("/usr/local/bin/python3 "))

    def test_no_long_call_is_moved_to_the_background(self):
        # Workflow-wide, so the implement-tools job has it as an implement job does (workflow_policy.py requires it).
        head = TEMPLATE[:TEMPLATE.index("\njobs:")]
        self.assertIn('\n  CLAUDE_CODE_DISABLE_BACKGROUND_TASKS: "1"\n', head)
        self.assertEqual(ceiling_check.TIMEOUT_MS, 12 * 60000)


if __name__ == "__main__":
    unittest.main()
