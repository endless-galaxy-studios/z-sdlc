"""Tests for git_guard.sh: what factory-implement's Package step (and planning's recovery) runs before it uses git on
the agent's repository: the sandbox's empty placeholders in .git removed, and .git a plain directory."""

import json
import os
import pathlib
import subprocess
import tempfile
import unittest

APP = json.loads((pathlib.Path(__file__).resolve().parents[1] / "factory.json").read_text())["app"]

GUARD = pathlib.Path(__file__).resolve().parents[1] / "git_guard.sh"


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


class GitGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        # What the job has after checkout and its prepare step: a clone with origin removed.
        src = root / "src"
        src.mkdir()
        git("init", "-q", "-b", "main", cwd=src)
        (src / "a.txt").write_text("a\n")
        git("add", "-A", cwd=src)
        git("-c", "user.name=t", "-c", "user.email=t@e", "commit", "-q", "-m", "base", cwd=src)
        self.repo = root / "ws"
        git("clone", "-q", "--no-local", str(src), str(self.repo), cwd=root)
        git("remote", "remove", "origin", cwd=self.repo)
        # What the action does during the agent step.
        git("config", "user.name", APP["login"], cwd=self.repo)
        git("config", "user.email", f"{APP['user_id']}+{APP['login']}@users.noreply.github.com", cwd=self.repo)

    def tearDown(self):
        self.tmp.cleanup()

    def guard(self):
        return subprocess.run(["bash", str(GUARD)], cwd=self.repo, capture_output=True, text=True)

    def test_accepts_a_normal_run(self):
        (self.repo / "b.txt").write_text("b\n")
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "-m", "work", cwd=self.repo)
        out = self.guard()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_removes_the_sandbox_placeholders(self):
        # What the sandbox leaves behind: empty files at the protected paths that didn't exist.
        info = self.repo / ".git" / "objects" / "info"
        info.mkdir(parents=True, exist_ok=True)
        placeholders = [self.repo / ".git" / "commondir", info / "alternates", self.repo / ".git" / "config.worktree"]
        for p in placeholders:
            p.write_text("")
        (self.repo / ".git" / "config.worktree.lock").mkdir()
        out = self.guard()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        for p in placeholders + [self.repo / ".git" / "config.worktree.lock"]:
            self.assertFalse(p.exists(), p)

    def test_refuses_a_symlinked_git_dir(self):
        real = pathlib.Path(self.tmp.name) / "elsewhere.git"
        os.rename(self.repo / ".git", real)
        os.symlink(real, self.repo / ".git")
        out = self.guard()
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("not a plain directory", out.stdout)


if __name__ == "__main__":
    unittest.main()
