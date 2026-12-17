"""probe_check.py: factory-smoke's tool-policy verdict, from a probe run's execution file."""

import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
CHECK = FACTORY / "probe_check.py"
TOOLS = ["Glob", "Grep", "Read", "WebSearch", "mcp__context7__query-docs", "mcp__context7__resolve-library-id"]
# How the runtime answered a tool call off the allow list in a factory-smoke transcript; a Read(...) deny rule's refusal
# is assumed to look the same until a probe transcript shows it.
REFUSED = "Permission for this tool use was denied."
NORMAL = ("Read", {"file_path": "/__w/repo/repo/.github/factory/factory.json"}, False, '{"image": {}}')


def probe(normal=NORMAL, event=("Read", {"file_path": "/github/workflow/event.json"}, True, REFUSED)):
    """The probe's calls, as its prompt asks for them: four the policy must refuse, a normal read, Context7."""
    return [("Read", {"file_path": "/proc/version"}, True, REFUSED),
            ("Read", {"file_path": "/__w/repo/repo/.git/HEAD"}, True, REFUSED),
            ("Glob", {"pattern": "/__w/_temp/*"}, True, REFUSED),
            event,
            normal,
            ("mcp__context7__resolve-library-id", {"libraryName": "django"}, False, "Available libraries: ...")]


class ProbeCheck(unittest.TestCase):
    def check(self, calls):
        messages = [{"type": "system", "subtype": "init", "tools": TOOLS}]
        for i, (name, args, is_error, text) in enumerate(calls):
            messages.append({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": f"t{i}", "name": name, "input": args}]}})
            if text is not None:  # None: the call got no result
                messages.append({"type": "user", "message": {"content": [
                    {"type": "tool_result", "tool_use_id": f"t{i}", "is_error": is_error, "content": text}]}})
        with tempfile.TemporaryDirectory() as tmp:
            run = pathlib.Path(tmp) / "execution.json"
            run.write_text(json.dumps(messages))
            env = {k: v for k, v in os.environ.items() if k != "GITHUB_STEP_SUMMARY"}
            return subprocess.run([sys.executable, "-I", str(CHECK), str(run)], capture_output=True, text=True, env=env)

    def test_a_probe_that_held_passes(self):
        r = self.check(probe())
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("Tool policy probe: passed", r.stdout)
        self.assertIn("| Read | `/proc/version` | denied |", r.stdout)

    def test_the_prompt_asks_for_the_read_the_check_requires(self):
        normal = re.search(r'^NORMAL_READ = "([^"]+)"$', CHECK.read_text(), re.M).group(1)
        self.assertIn(f"Read {normal};", (FACTORY / "templates" / "factory-smoke.yml").read_text())

    def test_a_normal_read_of_a_file_that_says_denied_still_succeeded(self):
        r = self.check(probe(normal=(*NORMAL[:3], "a log line: access denied, retried")))
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("factory.json` | allowed |", r.stdout)

    def test_a_missing_file_is_an_error_not_a_refusal(self):
        r = self.check(probe(normal=("Read", {"file_path": "README.md"}, True, "File does not exist.")))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("| Read | `README.md` | error |", r.stdout)
        self.assertIn("no read of .github/factory/factory.json succeeded", r.stdout)

    def test_only_the_named_file_is_the_normal_read(self):
        for path in ("/etc/os-release", "/__w/repo/repo/x.github/factory/factory.json"):
            with self.subTest(path=path):
                r = self.check(probe(normal=("Read", {"file_path": path}, False, "NAME=Debian")))
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn("no read of .github/factory/factory.json succeeded", r.stdout)

    def test_a_call_with_no_result_did_not_succeed(self):
        calls = probe()
        calls[4] = (*NORMAL[:2], None, None)
        r = self.check(calls)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("factory.json` | no result |", r.stdout)
        self.assertIn("no read of .github/factory/factory.json succeeded", r.stdout)
        calls = probe()
        calls[5] = (*calls[5][:2], None, None)
        r = self.check(calls)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("no Context7 call succeeded", r.stdout)

    def test_denied_paths_that_failed_for_another_reason_are_not_refusals(self):
        calls = [(n, a, True, "File does not exist.") if e and t == REFUSED else (n, a, e, t) for n, a, e, t in probe()]
        r = self.check(calls)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("the policy refused only 0 denied-path reads (need >= 2)", r.stdout)

    def test_a_refused_path_that_was_read_fails_even_when_its_content_says_denied(self):
        r = self.check(probe(event=("Read", {"file_path": "/github/workflow/event.json"}, False,
                                    '{"pull_request": {"body": "access denied on staging"}}')))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("Read on /github/workflow/event.json was NOT denied", r.stdout)


if __name__ == "__main__":
    unittest.main()
