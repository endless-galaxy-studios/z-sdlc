"""factory-gate.yml's report step, from the tracker on: a gate that's done clears its stop and starts the next segment, and a
start that fails puts the stop back, so a re-run starts it, once."""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from test_starts import step  # noqa: E402

BEFORE = "<!-- factory-gate-tracker: {} -->\nStopped at G1."
GH = textwrap.dedent("""\
    #!/usr/bin/env bash
    case "$1 $2" in
      "workflow run") echo "dispatch $*" >> "$CALLS"; [ "$DISPATCH" = ok ] || { echo "HTTP 502" >&2; exit 1; } ;;
      "issue edit") ;;
      "issue comment") echo "said $*" >> "$CALLS" ;;
      "api -X") [ "$RESTORE" = ok ] || [ ! -f patched ] || exit 1; touch patched
                for a; do case $a in body=@*) echo "tracker $(tail -n 1 "${a#body=@}")" >> "$CALLS" ;; esac; done ;;
      "api repos/o/r/issues/45/comments") for a; do case $a in body=*) echo "pr ${a#body=}" >> "$CALLS" ;; esac; done ;;
      *) echo "gh: not expected: $*" >&2; exit 1 ;;
    esac
    """)


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class Continue(unittest.TestCase):
    def end(self, dispatch="ok", restore="ok"):
        script = step("factory-gate.yml", "Check the result, post it, and continue")["run"]
        script = script[script.index("          tracker=$(jq -r".strip()):]
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "bin").mkdir()
            (root / "bin" / "gh").write_text(GH)
            (root / "bin" / "gh").chmod(0o755)
            (root / "comments.ndjson").write_text(json.dumps({"id": 5, "user": {"id": 1}, "body": "x"}) + "\n"
                                                  + json.dumps({"id": 6, "user": {"id": 4242}, "body": BEFORE}) + "\n")
            (root / "tracker.md").write_text("<!-- factory-gate-tracker: {} -->\nNot stopped.")
            r = subprocess.run(["bash", "-euo", "pipefail", "-c", script], cwd=root, capture_output=True, text=True,
                               env={**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "CALLS": str(root / "calls"),
                                    "DISPATCH": dispatch, "RESTORE": restore, "APP_ID": "4242", "APP_TOKEN": "app", "GH_REPO": "o/r",
                                    "PR": "45", "GATE": "G1", "continue_": "yes", "issue": "7", "plan": "docs/p.md",
                                    "unreported": "x", "DEFAULT_BRANCH": "main", "RUN_URL": "https://run",
                                    "GITHUB_RUN_ID": "9", "GITHUB_RUN_ATTEMPT": "1"})
            return r, (root / "calls").read_text().splitlines()

    def test_a_done_gate_starts_the_next_segment(self):
        r, calls = self.end()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([c.split()[0] for c in calls], ["tracker", "dispatch"])
        self.assertEqual(calls[0], "tracker Not stopped.")

    def test_a_start_that_fails_puts_the_stop_back(self):
        r, calls = self.end(dispatch="fail")
        self.assertEqual(r.returncode, 1)
        # The stop is on the tracker again, which is what a re-run of this step looks for.
        self.assertEqual([calls[0], calls[2]], ["tracker Not stopped.", "tracker Stopped at G1."])
        self.assertIn("pr **Gate G1 is done, but the factory couldn't start what comes after it.** Re-run this run's failed jobs", calls[3])
        # Couldn't be put back either: CD gets the command, since a re-run would find nothing to continue.
        r, calls = self.end(dispatch="fail", restore="fail")
        self.assertEqual(r.returncode, 1)
        self.assertIn("gh workflow run factory-implement.yml -f issue_number=7 -f plan=docs/p.md -f continue_pr=45", calls[-1])


if __name__ == "__main__":
    unittest.main()
