"""session_log.sh: what a stage keeps of an agent that ended without a result."""

import os
import pathlib
import subprocess
import tempfile
import time
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "session_log.sh"


class SessionLog(unittest.TestCase):
    def keep(self, text='{"type":"user"}\n', **env):
        """What it printed, and the files it kept, from a resumed session's folder under CHECKS."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            sessions = root / "checks" / ".claude" / "projects" / "-w-app"
            (sessions / "ab" / "subagents").mkdir(parents=True)
            (root / "stamp").write_text("")
            os.utime(root / "stamp", (time.time() - 60,) * 2)
            for f in (sessions / "ab.jsonl", sessions / "ab" / "subagents" / "c.jsonl"):
                f.write_text(text)
            r = subprocess.run(["bash", str(SCRIPT), str(root / "stamp"), str(root / "out"), "240"], capture_output=True,
                               text=True, env={**os.environ, "CHECKS": str(root / "checks"), **env})
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stdout, [f.relative_to(root / "out") for f in (root / "out").rglob("*") if f.is_file()]

    def test_no_kept_transcript_is_in_a_hidden_folder(self):
        # upload-artifact leaves hidden folders out: kept under .claude/, nothing was uploaded, and the comment said it was.
        said, kept = self.keep()
        self.assertIn("saved=yes", said)
        self.assertEqual(sorted(p.name for p in kept), ["ab.jsonl", "c.jsonl"])
        self.assertEqual([p for p in kept if any(part.startswith(".") for part in p.parts)], [])
        self.assertTrue(all("claude/projects/-w-app" in str(p) for p in kept))

    def test_a_transcript_with_a_token_is_not_kept(self):
        said, kept = self.keep(text="the token is s3cret\n", OAUTH="s3cret")
        self.assertIn("saved=no", said)
        self.assertEqual(kept, [])


if __name__ == "__main__":
    unittest.main()
