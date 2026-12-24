"""moved_commits.py: what a run wrote of its own commits, once they're published under new names. The replay that calls it
is tested in test_factory_branch.py.
Run by CI: python -m unittest discover -s .github/factory/tests"""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import moved_commits as mc  # noqa: E402

OLD, NEW = "f44ca35c" + "1" * 32, "f62ddb86" + "2" * 32
OLDER, NEWER = "a" * 39 + "b", "c" * 40


class Mentions(unittest.TestCase):
    def test_a_mention_is_the_commit_or_its_start_on_its_own(self):
        for text, want in (
                (f"at {OLD}.", f"at {NEW}."),
                ("`f44ca35c`", "`f62ddb86`"),
                ("f44ca35", "f62ddb8"),
                (f"{OLD}\n{OLDER[:9]}", f"{NEW}\n{NEWER[:9]}"),
                ("o/r@f44ca35c1111 and /commit/f44ca35c", "o/r@f62ddb862222 and /commit/f62ddb86"),
                # Too short to be one, part of something longer, another commit, a longer hash.
                ("f44ca3", "f44ca3"), ("xf44ca35c", "xf44ca35c"), ("f44ca35cg", "f44ca35cg"),
                ("f44ca35d", "f44ca35d"), (OLD + "0", OLD + "0"), ("F44CA35C", "F44CA35C")):
            with self.subTest(text):
                self.assertEqual(mc.renamed(text, [(OLD, NEW), (OLDER, NEWER)]), want)

    def test_only_text_is_renamed(self):
        for data in (b"\xff\xfe" + OLD.encode(), b"records\0" + OLD.encode() + b"\0"):
            self.assertEqual(mc.rename_bytes(data, [(OLD, NEW)]), data)
        self.assertEqual(mc.rename_bytes(OLD.encode() + b"\r\n", [(OLD, NEW)]), NEW.encode() + b"\r\n")

    def test_a_symlink_made_a_file_is_renamed_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, env = pathlib.Path(tmp) / "r", {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}

            def git(*args):
                return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e", *args], cwd=repo, check=True, env=env,
                                      capture_output=True, text=True).stdout.strip()
            repo.mkdir()
            git("init", "-q")
            (repo / "note").symlink_to("elsewhere")
            git("add", "-A")
            git("commit", "-q", "-m", "base")
            base = git("rev-parse", "HEAD")
            (repo / "note").unlink()
            (repo / "note").write_text(f"at {OLD}\n")
            git("add", "-A")
            git("commit", "-q", "-m", "note")
            head = mc.remake(repo, base, git("rev-parse", "HEAD"), base, [(OLD, NEW)], str(repo / ".git" / "other"))
            self.assertEqual(git("show", f"{head}:note"), f"at {NEW}")
            self.assertEqual(git("rev-parse", f"{head}~1"), base)

    def test_a_run_with_no_map_is_left_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            doc, pairs = tmp / "doc", tmp / "map"
            doc.write_text(OLD)
            self.assertEqual(mc.main(["result", str(pairs), str(doc)]), 0)
            self.assertEqual(doc.read_text(), OLD)

    def test_every_string_of_a_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            pairs, result = pathlib.Path(tmp) / "map", pathlib.Path(tmp) / "result.json"
            pairs.write_text(f"{OLD} {NEW}\n")
            # At the start of a line, where the file's raw text has a backslash and an n before it.
            result.write_text(json.dumps({"notes": f"The script:\n{OLD}\n\tf44ca35c \u2014 done", "gate": "", "n": 3, "none": "\ud83d",
                                          "findings": [{"summary": "at f44ca35"}], "yes": True}))
            self.assertEqual(mc.main(["result", str(pairs), str(result)]), 0)
            self.assertEqual(json.loads(result.read_text()),
                             {"notes": f"The script:\n{NEW}\n\tf62ddb86 \u2014 done", "gate": "", "n": 3, "none": "\ud83d",
                              "findings": [{"summary": "at f62ddb8"}], "yes": True})

    def test_wrong_words(self):
        r = subprocess.run([sys.executable, "-I", str(HERE.parent / "moved_commits.py"), "move"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("usage", r.stderr)


if __name__ == "__main__":
    unittest.main()
