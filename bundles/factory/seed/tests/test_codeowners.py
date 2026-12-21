"""This project's paths against the factory's publish guard, with its real settings (z-sdlc process/factory.md,
Enablement step 9): what no factory commit may change, what reaches a draft for review, what production runs from
while it deploys execution PRs, and the SDLC changelog's real publish path. The guard reads no CODEOWNERS, so this
test doesn't either: GitHub's required code-owner review holds the file to its owners. The path lists are this
project's; extend them with its other directories' lockfiles, its source paths and its test and build configuration.
Run by CI: python -m unittest discover -s .github/factory/tests"""

import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))
import implement_guard as guard  # noqa: E402

# A project may track files with Git LFS, and CI's checkout leaves them as pointers: a local clone would make
# git-lfs fetch objects that aren't there. These tests never read LFS content.
GIT_ENV = {**os.environ, "GIT_LFS_SKIP_SMUDGE": "1"}


def run(*args, cwd):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True, env=GIT_ENV)


class PublishGuard(unittest.TestCase):
    def test_refused(self):
        # The factory's and the agents' own files, at any depth and in any letter case.
        for path in [".github/workflows/ci.yml", ".github/CODEOWNERS", ".github/factory/implement_guard.py",
                     ".claude/settings.json", ".claude/skills/sdlc-implement/SKILL.md", "CLAUDE.md", "docs/CLAUDE.md",
                     "Claude.md", ".mcp.json", "ops/sdlc/process/factory.md",
                     "ops/sdlc/knowledge/agent-context-map.yaml"]:
            self.assertIsNotNone(guard.refused(path), path)

    def test_a_lockfile_is_no_factory_file(self):
        # The implement sandbox reaches the package registries (2026-12-21), so a run can install and test a
        # dependency change: the guard refuses no lockfile for what it is. On D4 rule 13's fallback the production
        # tier's list can still name one.
        for path in ["package-lock.json", "pnpm-lock.yaml", "uv.lock"]:
            self.assertIsNone(guard.refused(path), path)

    def test_what_production_runs_from_while_it_deploys_execution_prs(self):
        # D4 rule 13's fallback: with no release.branch, the production tier's deny_deploy_paths stay CD's. Add
        # what this project's production builds and runs from.
        infrastructure = guard.fallback_paths()
        if not infrastructure:
            self.skipTest("production follows a release branch, or there is no production tier")
        for path in ["Dockerfile", "docker-compose.yml", ".env"]:
            self.assertIsNotNone(guard.refused(path, infrastructure), path)

    def test_reaches_a_draft(self):
        # Add this project's source paths and its test and build configuration: agents must be able to change them,
        # and CI and CD's review decide.
        infrastructure = guard.fallback_paths()
        for path in ["README.md", "docs/_index.md", "notCLAUDE.md", "docs/CLAUDE.md.txt", "package.json",
                     "tsconfig.json", "ops/sdlc/disciplines/testing.md", "ops/sdlc/process/sdlc_changelog.md",
                     "ops/sdlc/process/review-fix-loop.md", "ops/sdlc/knowledge/coding/shell-patterns.yaml"]:
            self.assertIsNone(guard.refused(path, infrastructure), path)


class RealChangelog(unittest.TestCase):
    """The publish path a stage takes to commit to the SDLC changelog, on the real file: a shallow clone of
    this repository (publish checks out the base at depth 1), an entry added the way an agent adds one, the
    bundle, and the guard's commit check with the real settings and each stage's path rules. Nothing is
    pushed. It holds whether or not the changelog is over the blob cap."""

    LOG = "ops/sdlc/process/sdlc_changelog.md"

    def setUp(self):
        root = FACTORY.parents[1]
        if not (root / ".git").exists() or not (root / self.LOG).exists():
            self.skipTest("not in a checkout of this repository")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dst = pathlib.Path(self.tmp.name) / "dst"
        run("git", "clone", "-q", "--depth", "1", "--no-local", f"file://{root}", str(self.dst), cwd=self.tmp.name)
        run("git", "config", "user.email", "t@example.com", cwd=self.dst)
        run("git", "config", "user.name", "t", cwd=self.dst)
        self.base = self.git("rev-parse", "HEAD")
        log = self.dst / self.LOG
        text = log.read_text()
        first = re.search(r"^## \d{4}-\d{2}-\d{2}:", text, re.M)
        at = first.start() if first else len(text)
        entry = "## 2026-10-11: Smoke entry\n\n**Changes made:**\n\n1. A line.\n\n---\n\n"
        log.write_text(text[:at] + entry + text[at:])
        run("git", "commit", "-q", "-am", "log", cwd=self.dst)
        self.bundle = pathlib.Path(self.tmp.name) / "stage.bundle"
        run("git", "bundle", "create", "-q", str(self.bundle), f"{self.base}..HEAD", cwd=self.dst)
        run("git", "checkout", "-q", "--detach", self.base, cwd=self.dst)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.dst, check=True, capture_output=True, text=True,
                              env=GIT_ENV).stdout.strip()

    def check(self, allowed):
        cwd = os.getcwd()
        os.chdir(self.dst)
        try:
            return guard.check_commits(str(self.bundle), self.base, allowed)
        finally:
            os.chdir(cwd)

    def test_code_and_document_stages_may_commit_to_it(self):
        for stage, allowed in (("implement", None), ("plan", guard.DOC_STAGE_PATHS)):
            with self.subTest(stage=stage):
                head, paths = self.check(allowed)
                self.assertEqual(paths, [self.LOG])


if __name__ == "__main__":
    unittest.main()
