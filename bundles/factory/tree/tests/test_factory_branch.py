"""Tests for factory_branch.sh: reading a factory branch in an agent job (fetch, check, switch),
fast-forwarding it in a writer job (push), and publishing a new one (onto, create). Fixture repositories stand
in for GitHub; push and create reach the local remote through a url.insteadOf rewrite of the https URL they
build."""

import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

FACTORY = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = FACTORY / "factory_branch.sh"
IDENTITY = ["-c", "user.name=t", "-c", "user.email=t@e"]


def git(*args, cwd, env=None):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout.strip()


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


# The changelog and the catalog in their real shapes: entries added at the changelog's top, rows at the end of the
# catalog's active table.
CHANGELOG = "ops/sdlc/process/sdlc_changelog.md"
LOG_TOP = "# SDLC Process Changelog\n\nA living record of how the process evolves.\n\n---\n\n"
LOG_REST = ("## 2026-12-01: an older entry\n\n**Origin:** older.\n\n**Changes made:**\n\n1. **`old.py`:** older.\n\n"
            "**Rationale:** older.\n\n---\n")
CATALOG = "docs/_index.md"
CATALOG_TOP = ("# Project Deliverable Catalog\n\n**Next ID:** D4\n\n## Active Deliverables\n\n| ID | Name | Status |\n"
               "|----|------|--------|\n| D2 | Two | In progress |\n| D3 | Three | In progress |\n")
CATALOG_REST = ("\n## Completed Deliverables\n\n| ID | Name | Chronicle Location |\n|----|------|-------------------|\n"
                "| D1 | One | `docs/chronicle/one/` |\n")
RUN_ROW = "| [D4](https://github.com/o/r/issues/9) | Four | Planned |\n"
ATTRIBUTES = "*.bin binary\n"


def entry(name, origin="it started"):
    """A changelog entry in the house shape: two of them share every line but the ones naming them."""
    return (f"## 2026-12-14: {name}\n\n**Origin:** {name}: {origin}.\n\n**Changes made:**\n\n1. **`{name}.py`:** "
            f"{name} changed.\n\n**Rationale:** {name} explains.\n\n---\n\n")


class FactoryBranch(unittest.TestCase):
    BRANCH = "factory/7-impl"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        # main: CODEOWNERS (the real file's shape) and agent configuration.
        src = self.root / "src"
        src.mkdir()
        git("init", "-q", "-b", "main", cwd=src)
        write(src, {
            ".github/CODEOWNERS": "/.github/ @cd\n.claude/ @cd\nCLAUDE.md @cd\n/ops/sdlc/ @cd\n/ops/sdlc/disciplines/*.md\n",
            ".claude/settings.json": '{"v": "old"}\n', "CLAUDE.md": "old\n", "api/a.py": "a\n",
            ".github/factory/services.json": '{"services": []}\n', ".github/factory/services.py": "old = 1\n",
            "docs/current_work/planning/d1_x_plan.md": "plan\n"})
        git("add", "-A", cwd=src)
        git(*IDENTITY, "commit", "-q", "-m", "base", cwd=src)
        # The factory branch, off this base.
        git("checkout", "-q", "-b", self.BRANCH, cwd=src)
        write(src, {"api/b.py": "b\n"})
        git("add", "-A", cwd=src)
        git(*IDENTITY, "commit", "-q", "-m", "work", cwd=src)
        self.head = self.work = git("rev-parse", "HEAD", cwd=src)
        # main moves on: newer agent configuration, and a new skill.
        git("checkout", "-q", "main", cwd=src)
        write(src, {".claude/settings.json": '{"v": "new"}\n', ".claude/skills/s/SKILL.md": "skill\n",
                    ".github/factory/services.json": '{"services": ["new"]}\n', ".github/factory/services.py": "new = 1\n"})
        git("add", "-A", cwd=src)
        git(*IDENTITY, "commit", "-q", "-m", "main moves", cwd=src)
        self.remote = self.root / "remote.git"
        git("clone", "-q", "--bare", str(src), str(self.remote), cwd=self.root)
        self.src = src
        # The job's checkout of main, with origin still set (the fetch happens before it is removed).
        self.ws = self.root / "ws"
        git("clone", "-q", "--no-local", "--single-branch", "-b", "main", str(self.remote), str(self.ws), cwd=self.root)
        self.temp = self.root / "runner-temp"
        self.temp.mkdir()
        self.env = {**os.environ, "READ_TOKEN": "read-token", "RUNNER_TEMP": str(self.temp)}

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, *args, env=None):
        return subprocess.run(["bash", str(SCRIPT), *args], cwd=self.ws, env=env or self.env,
                              capture_output=True, text=True)

    def add_to_branch(self, files):
        """Someone pushes one more commit to the branch, on top of the factory's work."""
        git("checkout", "-q", "-B", self.BRANCH, self.work, cwd=self.src)
        write(self.src, files)
        git("add", "-A", cwd=self.src)
        git(*IDENTITY, "commit", "-q", "-m", "more", cwd=self.src)
        git("push", "-q", "--force", str(self.remote), self.BRANCH, cwd=self.src)
        self.head = git("rev-parse", "HEAD", cwd=self.src)


class Fetch(FactoryBranch):
    def test_prints_the_branch_head_and_keeps_no_fetch_head(self):
        r = self.run_script("fetch", self.BRANCH)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), self.head)
        self.assertFalse((self.ws / ".git/FETCH_HEAD").exists())
        # Fetched, not checked out: the workspace stays on main.
        self.assertEqual(git("rev-parse", "--abbrev-ref", "HEAD", cwd=self.ws), "main")


class Check(FactoryBranch):
    def test_a_clean_branch_passes_printing_its_merge_base(self):
        r = self.run_script("check", self.BRANCH, self.head, "code")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout, git("merge-base", "HEAD", self.head, cwd=self.ws) + "\n")

    def test_a_moved_branch_is_refused(self):
        r = self.run_script("check", self.BRANCH, "0" * 40, "code")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"::error::{self.BRANCH} is at {self.head}, not {'0' * 40}", r.stderr)
        self.assertEqual(r.stdout, "")

    def test_a_fetch_that_fails_stops_there(self):
        # Inside $(...), where set -e doesn't reach: the failure has to come back as fetch's own.
        r = self.run_script("check", "factory/no-such-branch", self.head, "code")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")
        self.assertIn("refs/heads/factory/no-such-branch", r.stderr)  # git's own reason
        self.assertNotIn("FETCH_HEAD", r.stderr)
        self.assertNotIn("pushed to since this run started", r.stderr)

    def test_what_the_publish_guard_refuses_is_refused(self):
        # Not a lockfile: the guard refuses none for what it is (D2 rule 2, CD 2026-12-21); only a project's own
        # production list can name one (D4 rule 13's fallback), which this test doesn't read.
        for path in (".claude/settings.json", "api/CLAUDE.md", ".github/workflows/x.yml", "ops/sdlc/process/factory.md",
                     "web/.mcp.json"):
            with self.subTest(path=path):
                self.add_to_branch({path: "changed\n"})
                r = self.run_script("check", self.BRANCH, self.head, "code")
                self.assertEqual(r.returncode, 1, r.stderr)
                self.assertIn(path, r.stderr.splitlines())
                self.assertIn("changes paths this stage may not", r.stderr)
                self.assertEqual(r.stdout, "")

    def test_sdlc_hygiene_and_build_config_pass(self):
        self.add_to_branch({"ops/sdlc/disciplines/testing.md": "entry\n", "web/eslint.config.js": "export default []\n"})
        self.assertEqual(self.run_script("check", self.BRANCH, self.head, "code").returncode, 0)

    def test_a_document_branch_may_change_only_document_paths(self):
        self.add_to_branch({"docs/current_work/planning/d1_x_plan.md": "revised\n"})
        # The branch's first commit changed api/b.py, which a document stage may not.
        r = self.run_script("check", self.BRANCH, self.head, "doc")
        self.assertEqual(r.returncode, 1)
        self.assertIn("api/b.py", r.stderr.splitlines())
        self.assertEqual(self.run_script("check", self.BRANCH, self.head, "code").returncode, 0)

    def test_unknown_kind(self):
        self.assertEqual(self.run_script("check", self.BRANCH, self.head, "other").returncode, 1)


class Switch(FactoryBranch):
    def test_main_agent_configuration_over_the_branch_hidden_from_git(self):
        self.assertEqual(self.run_script("check", self.BRANCH, self.head, "code").returncode, 0)
        r = self.run_script("switch", self.head)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(git("rev-parse", "HEAD", cwd=self.ws), self.head)
        self.assertTrue((self.ws / "api/b.py").exists())
        # main's copies, not the branch's.
        self.assertEqual((self.ws / ".claude/settings.json").read_text(), '{"v": "new"}\n')
        self.assertEqual((self.ws / ".claude/skills/s/SKILL.md").read_text(), "skill\n")
        # The services list the MCP step reads from the working tree is main's current one too.
        self.assertEqual((self.ws / ".github/factory/services.json").read_text(), '{"services": ["new"]}\n')
        self.assertEqual((self.ws / ".github/factory/services.py").read_text(), "new = 1\n")
        # Nothing of it shows as a change or can be committed.
        self.assertEqual(git("status", "--porcelain", cwd=self.ws), "")
        self.assertIn("S .claude/settings.json", git("ls-files", "-v", ".claude", cwd=self.ws))


@unittest.skipUnless(subprocess.run(["git", "merge-tree", "--write-tree", "HEAD", "HEAD"], cwd=FACTORY,
                                    capture_output=True).returncode == 0, "needs git merge-tree --write-tree")
class MergeDefault(FactoryBranch):
    def test_a_revision_merges_the_head_the_job_checked_out(self):
        # The checkout merge-default finds: main's agent configuration over the PR's, hidden from git, one file of it new.
        main = git("rev-parse", "HEAD", cwd=self.ws)
        self.assertEqual(self.run_script("check", self.BRANCH, self.head, "code").returncode, 0)
        self.assertEqual(self.run_script("switch", self.head).returncode, 0)
        git("remote", "remove", "origin", cwd=self.ws)
        r = subprocess.run(["bash", str(FACTORY / "merge-default")], cwd=self.ws, capture_output=True, text=True, env={
            **self.env, **{f"GIT_{who}_{what}": "t@e" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(git("rev-list", "--parents", "-n", "1", "HEAD", cwd=self.ws).split()[1:], [self.head, main])
        self.assertEqual(git("status", "--porcelain", cwd=self.ws), "")
        # Committing everything afterwards adds nothing of it.
        write(self.ws, {"api/b.py": "b fixed\n"})
        git("add", "-A", cwd=self.ws)
        git(*IDENTITY, "commit", "-q", "-m", "fix", cwd=self.ws)
        self.assertEqual(git("diff", "--name-only", "HEAD~1", "HEAD", cwd=self.ws), "api/b.py")
        self.assertEqual(git("show", "HEAD:.claude/skills/s/SKILL.md", cwd=self.ws), "skill")


class SwitchMerge(FactoryBranch):
    """switch --merge (a resolve): the job merges the default branch into the PR's head, so the files sandboxed Bash
    can't write (a root package.json, .claude/) land, and the agent is left only the conflicted files."""

    def setUp(self):
        super().setUp()
        # The PR changes api/a.py and adds api/b.py; main then changes api/a.py the other way, a root package.json and
        # .claude/, and adds a file of its own.
        self.add_to_branch({"api/a.py": "a from the PR\n"})
        git("checkout", "-q", "main", cwd=self.src)
        write(self.src, {"api/a.py": "a from main\n", "package.json": '{"private": true, "v": 2}\n',
                         ".claude/settings.json": '{"v": "newer"}\n', "web/new.ts": "export {}\n"})
        git("add", "-A", cwd=self.src)
        git(*IDENTITY, "commit", "-q", "-m", "main moves again", cwd=self.src)
        git("push", "-q", str(self.remote), "main", cwd=self.src)
        git("pull", "-q", "--ff-only", cwd=self.ws)
        self.merged = git("rev-parse", "HEAD", cwd=self.ws)
        self.conflicts = self.temp / "conflicts"

    def merge(self):
        self.assertEqual(self.run_script("fetch", self.BRANCH).returncode, 0)
        return self.run_script("switch", self.head, "--merge", self.merged, str(self.conflicts))

    def test_the_default_branchs_files_land_and_only_the_conflict_is_left(self):
        r = self.merge()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.conflicts.read_text(), "api/a.py\0")
        self.assertEqual(git("rev-parse", "MERGE_HEAD", cwd=self.ws), self.merged)
        self.assertEqual(git("rev-parse", "HEAD", cwd=self.ws), self.head)
        # Merged by the job: the root package.json and main's new file, staged; the PR's own file still there.
        self.assertEqual((self.ws / "package.json").read_text(), '{"private": true, "v": 2}\n')
        self.assertEqual((self.ws / "web/new.ts").read_text(), "export {}\n")
        self.assertEqual((self.ws / "api/b.py").read_text(), "b\n")
        self.assertIn("<<<<<<<", (self.ws / "api/a.py").read_text())
        self.assertIn("|||||||", (self.ws / "api/a.py").read_text())  # diff3: the merge base's lines too
        unmerged = git("diff", "--name-only", "--diff-filter=U", cwd=self.ws).splitlines()
        self.assertEqual(unmerged, ["api/a.py"])
        # The configuration is main's, hidden from git after the merge, and still main's in the index.
        self.assertEqual((self.ws / ".claude/settings.json").read_text(), '{"v": "newer"}\n')
        self.assertIn("S .claude/settings.json", git("ls-files", "-v", ".claude", cwd=self.ws))
        # The agent's part: resolve, add, commit. The merge commit's tree carries main's configuration and package.json.
        write(self.ws, {"api/a.py": "a from both\n"})
        git("add", "api/a.py", cwd=self.ws)
        git(*IDENTITY, "commit", "-q", "-m", "chore: merge main", cwd=self.ws)
        self.assertEqual(git("log", "-1", "--format=%P", cwd=self.ws).split(), [self.head, self.merged])
        self.assertEqual(git("show", "HEAD:.claude/settings.json", cwd=self.ws), '{"v": "newer"}')
        self.assertEqual(git("show", "HEAD:package.json", cwd=self.ws), '{"private": true, "v": 2}')
        self.assertEqual(git("status", "--porcelain", cwd=self.ws), "")

    def test_a_clean_merge_is_left_staged_with_no_conflicts(self):
        write(self.src, {"api/a.py": "a from the PR\n"})  # main now agrees with the PR
        git("add", "-A", cwd=self.src)
        git(*IDENTITY, "commit", "-q", "-m", "main agrees", cwd=self.src)
        git("push", "-q", str(self.remote), "main", cwd=self.src)
        git("pull", "-q", "--ff-only", cwd=self.ws)
        self.merged = git("rev-parse", "HEAD", cwd=self.ws)
        r = self.merge()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.conflicts.read_bytes(), b"")
        self.assertEqual(git("rev-parse", "MERGE_HEAD", cwd=self.ws), self.merged)

    def test_a_merge_that_carries_the_prs_edit_into_a_protected_path_stops_before_the_install(self):
        # main moves api/tool.py to .claude/ while the PR edits it: git carries the edit there cleanly, beside the
        # conflict in api/a.py. The install would run from that tree, so the merge stops here.
        git("checkout", "-q", "main", cwd=self.src)
        write(self.src, {"api/tool.py": "".join(f"line {i}\n" for i in range(30))})
        git("add", "-A", cwd=self.src)
        git(*IDENTITY, "commit", "-q", "-m", "a tool", cwd=self.src)
        git("checkout", "-q", "-B", self.BRANCH, "main", cwd=self.src)
        write(self.src, {"api/a.py": "a from the PR\n",
                         "api/tool.py": "".join(f"line {i}\n" for i in range(29)) + "line 29 from the PR\n"})
        git(*IDENTITY, "commit", "-q", "-am", "the PR edits the tool", cwd=self.src)
        git("push", "-q", "--force", str(self.remote), self.BRANCH, cwd=self.src)
        self.head = git("rev-parse", "HEAD", cwd=self.src)
        git("checkout", "-q", "main", cwd=self.src)
        git("mv", "api/tool.py", ".claude/tool.py", cwd=self.src)
        write(self.src, {"api/a.py": "a from main, again\n"})
        git(*IDENTITY, "commit", "-q", "-am", "main moves the tool", cwd=self.src)
        git("push", "-q", str(self.remote), "main", cwd=self.src)
        git("pull", "-q", "--ff-only", cwd=self.ws)
        self.merged = git("rev-parse", "HEAD", cwd=self.ws)
        r = self.merge()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn(".claude/tool.py", r.stderr)
        self.assertIn("a path the factory never changes", r.stderr)
        self.assertEqual(subprocess.run(["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=self.ws).returncode, 1)

    def test_a_pr_that_has_the_default_branch_already_has_nothing_to_merge(self):
        # A repeat dispatch after a resolve: the PR's head contains the default branch's.
        self.assertEqual(self.run_script("fetch", self.BRANCH).returncode, 0)
        r = self.run_script("switch", self.merged, "--merge", self.merged, str(self.conflicts))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.conflicts.read_bytes(), b"")
        self.assertEqual(subprocess.run(["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=self.ws).returncode, 1)

    def test_a_merge_that_cant_start_fails(self):
        self.assertEqual(self.run_script("fetch", self.BRANCH).returncode, 0)
        r = self.run_script("switch", self.head, "--merge", "0" * 40, str(self.conflicts))
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.run_script("switch", self.head, "--merge", "main", str(self.conflicts)).returncode, 2)


from test_resolve import git_at_least  # noqa: E402


@unittest.skipUnless(git_at_least(2, 38), "needs git 2.38 or later (merge-tree --write-tree)")
class TestMerge(SwitchMerge):
    """test-merge: whether merging the default branch's head into the PR's conflicts, and whether the factory may merge
    it, from git's merge on objects. The resolve and a revision that merges first both ask it."""

    def verdict(self, head=None):
        self.assertEqual(self.run_script("fetch", self.BRANCH).returncode, 0)
        r = self.run_script("test-merge", head or self.head, self.merged)
        self.assertEqual(r.returncode, 0, r.stderr)
        # Nothing is checked out or merged.
        self.assertEqual(subprocess.run(["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=self.ws).returncode, 1)
        self.assertEqual(git("rev-parse", "HEAD", cwd=self.ws), self.merged)
        return r.stdout

    def main_moves(self, files):
        git("checkout", "-q", "main", cwd=self.src)
        write(self.src, files)
        git("add", "-A", cwd=self.src)
        git(*IDENTITY, "commit", "-q", "-m", "main moves once more", cwd=self.src)
        git("push", "-q", str(self.remote), "main", cwd=self.src)
        git("pull", "-q", "--ff-only", cwd=self.ws)
        self.merged = git("rev-parse", "HEAD", cwd=self.ws)

    def test_a_conflict_to_resolve(self):
        # main's root package.json and .claude/ merge cleanly: only api/a.py conflicts.
        self.assertEqual(self.verdict(), "conflicts\n")

    def test_a_clean_merge_and_a_pr_that_has_it_already(self):
        self.main_moves({"api/a.py": "a from the PR\n"})
        self.assertEqual(self.verdict(), "clean\n")
        self.assertEqual(self.verdict(self.merged), "clean\n")

    def test_a_workflow_the_merge_brings_in_is_no_reason_to_stop(self):
        self.main_moves({".github/workflows/ci.yml": "on: push\n"})
        self.assertEqual(self.verdict(), "conflicts\n")
        self.main_moves({"api/a.py": "a from the PR\n"})
        self.assertEqual(self.verdict(), "clean\n")

    def test_a_dependency_file_in_conflict_is_cds(self):
        for path in ("package.json", "web/package-lock.json", "api/requirements-dev.txt", "pyproject.toml",
                     "src/App/App.csproj", "src/Lib/Lib.fsproj", "App.sln", "src/App.slnx", "uv.lock",
                     "pnpm-workspace.yaml",
                     ".config/dotnet-tools.json", "firebase.json", "NuGet.Config", "src/nuget.config",
                     "Directory.Build.targets", "Directory.Packages.props"):
            with self.subTest(path=path):
                self.add_to_branch({"api/a.py": "a from the PR\n", path: "from the PR\n"})
                self.main_moves({path: f"from main {path}\n"})
                self.assertEqual(self.verdict(), f"dependency {path}\n")

    def test_a_file_named_like_one_isnt_a_dependency(self):
        for path in ("docs/package.json.md", "web/src/package.ts", "api/a_requirements.py"):
            with self.subTest(path=path):
                self.add_to_branch({"api/a.py": "a from the PR\n", path: "from the PR\n"})
                self.main_moves({path: f"from main {path}\n"})
                self.assertEqual(self.verdict(), "conflicts\n")

    def test_more_conflicted_files_than_a_result_notes_is_cds(self):
        many = {f"api/m{i}.py": "from the PR\n" for i in range(41)}
        self.add_to_branch({"api/a.py": "a from the PR\n", **many})
        self.main_moves({p: f"from main {p}\n" for p in many})
        self.assertEqual(self.verdict(), "many 42\n")

    def test_a_merge_that_carries_the_prs_edit_into_a_protected_path_is_cds(self):
        # switch --merge's own refusal (its test above), found on objects first: a revision then answers CD unmerged.
        git("checkout", "-q", "main", cwd=self.src)
        write(self.src, {"api/tool.py": "".join(f"line {i}\n" for i in range(30))})
        git("add", "-A", cwd=self.src)
        git(*IDENTITY, "commit", "-q", "-m", "a tool", cwd=self.src)
        git("checkout", "-q", "-B", self.BRANCH, "main", cwd=self.src)
        write(self.src, {"api/a.py": "a from the PR\n",
                         "api/tool.py": "".join(f"line {i}\n" for i in range(29)) + "line 29 from the PR\n"})
        git(*IDENTITY, "commit", "-q", "-am", "the PR edits the tool", cwd=self.src)
        git("push", "-q", "--force", str(self.remote), self.BRANCH, cwd=self.src)
        self.head = git("rev-parse", "HEAD", cwd=self.src)
        git("checkout", "-q", "main", cwd=self.src)
        git("mv", "api/tool.py", ".claude/tool.py", cwd=self.src)
        self.main_moves({"api/a.py": "a from main, again\n"})
        self.assertEqual(self.verdict(), "protected .claude/tool.py\n")

    def test_a_document_prs_edit_carried_out_of_its_paths_is_cds(self):
        # A spec or plan PR (doc): main moves a document the PR edits out of docs/, beside a conflict, and git carries
        # the PR's edit to the new path. Any stage's merge would take it; a planning stage's may not.
        plan = "docs/current_work/planning/d1_x_plan.md"
        lines = "".join(f"line {i}\n" for i in range(30))
        git("checkout", "-q", "main", cwd=self.src)
        write(self.src, {plan: lines, "docs/_index.md": "| D1 | x | Draft |\n"})
        git("add", "-A", cwd=self.src)
        git(*IDENTITY, "commit", "-q", "-m", "a longer plan", cwd=self.src)
        git("checkout", "-q", "-B", self.BRANCH, "main", cwd=self.src)
        write(self.src, {"docs/_index.md": "| D1 | x | Draft |\n| D2 | y | Draft |\n",
                         plan: lines.replace("line 29\n", "line 29 from the PR\n")})
        git(*IDENTITY, "commit", "-q", "-am", "the PR edits the plan", cwd=self.src)
        git("push", "-q", "--force", str(self.remote), self.BRANCH, cwd=self.src)
        self.head = git("rev-parse", "HEAD", cwd=self.src)
        git("checkout", "-q", "main", cwd=self.src)
        git("mv", plan, "api/plan.md", cwd=self.src)
        self.main_moves({"docs/_index.md": "| D1 | x | Draft |\n| D3 | z | Draft |\n"})
        self.assertEqual(self.verdict(), "conflicts\n")
        self.assertEqual(self.run_script("test-merge", self.head, self.merged, "doc").stdout, "protected api/plan.md\n")
        self.assertEqual(self.run_script("test-merge", self.head, self.merged, "spec").returncode, 1)

    def test_bad_arguments(self):
        self.assertEqual(self.run_script("test-merge", "main", self.merged).returncode, 1)
        self.assertEqual(self.run_script("test-merge", self.head, "0" * 40).returncode, 1)


class Push(FactoryBranch):
    def setUp(self):
        super().setUp()
        # The agent's commit on top of the branch head, as the publish job has it after the guard.
        self.run_script("fetch", self.BRANCH)
        git("checkout", "-q", "--detach", self.head, cwd=self.ws)
        write(self.ws, {"api/c.py": "c\n"})
        git("add", "-A", cwd=self.ws)
        git(*IDENTITY, "commit", "-q", "-m", "revision", cwd=self.ws)
        self.new = git("rev-parse", "HEAD", cwd=self.ws)
        (self.temp / "out").mkdir()
        (self.temp / "out/head").write_text(self.new + "\n")
        # The https URL the script builds, rewritten to the fixture remote.
        url = "https://x-access-token:app-token@github.com/o/r.git"
        gitconfig = self.root / "gitconfig"
        gitconfig.write_text(f'[url "{self.remote}"]\n\tinsteadOf = {url}\n')
        self.env.update(GH_TOKEN="app-token", GH_REPO="o/r", GIT_CONFIG_GLOBAL=str(gitconfig))

    def remote_head(self):
        return git("rev-parse", f"refs/heads/{self.BRANCH}", cwd=self.remote)

    def test_fast_forwards_from_the_base(self):
        r = self.run_script("push", self.BRANCH, self.head)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.remote_head(), self.new)
        # The writer job re-run after its push: the branch is already there, and the job goes on to report.
        r = self.run_script("push", self.BRANCH, self.head)
        self.assertEqual((r.returncode, self.remote_head()), (0, self.new), r.stdout + r.stderr)

    def test_refuses_a_branch_that_moved(self):
        self.add_to_branch({"api/d.py": "d\n"})
        moved = self.remote_head()
        r = self.run_script("push", self.BRANCH, self.work)
        self.assertEqual(r.returncode, 1)
        self.assertIn("moved since this run started", r.stdout)
        self.assertEqual(self.remote_head(), moved)


class NewBranch(unittest.TestCase):
    """onto and create, as a new branch's writer job runs them: in a checkout one commit deep at the agent's base,
    with no git identity, holding the commits the guard accepted (refs/factory/head, out/head), while the default
    branch may have moved on."""
    BRANCH = "factory/9-plan"
    # The agent's commits: its own identity and dates, which a replay must keep.
    AGENT = {"GIT_AUTHOR_NAME": "factory", "GIT_AUTHOR_EMAIL": "factory@e", "GIT_AUTHOR_DATE": "1690000000 -0500",
             "GIT_COMMITTER_NAME": "factory-bot", "GIT_COMMITTER_EMAIL": "bot@e", "GIT_COMMITTER_DATE": "1700000000 +0100"}
    WORKFLOW = ".github/workflows/ci.yml"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.src = self.root / "src"
        self.src.mkdir()
        git("init", "-q", "-b", "main", cwd=self.src)
        write(self.src, {self.WORKFLOW: "on: push\n", "api/a.py": "a = 1\n", "docs/x.md": "x\n",
                         CHANGELOG: LOG_TOP + LOG_REST, CATALOG: CATALOG_TOP + CATALOG_REST,
                         ".gitattributes": ATTRIBUTES})
        git("add", "-A", cwd=self.src)
        git(*IDENTITY, "commit", "-q", "-m", "base", cwd=self.src)
        self.base = git("rev-parse", "HEAD", cwd=self.src)
        self.remote = self.root / "remote.git"
        git("clone", "-q", "--bare", str(self.src), str(self.remote), cwd=self.root)
        # The base as a tag, so each writer checkout can be one commit deep at it whatever main does.
        git("tag", "base", self.base, cwd=self.remote)
        self.agent(({"api/b.py": "b = 1\n"}, "Add b\n\nRefs #9"), ({"docs/x.md": "x, revised\n"}, "Revise x"))
        # No user or system git config for the script: the runner has no identity, and nothing of the developer's
        # (signing, hooks) applies. The https URLs it builds reach the fixture remote.
        gitconfig = self.root / "gitconfig"
        gitconfig.write_text(f'[url "{self.remote}"]\n\tinsteadOf = https://x-access-token:app-token@github.com/o/r.git\n')
        self.temp = self.root / "runner-temp"
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": str(gitconfig), "GIT_CONFIG_NOSYSTEM": "1",
                    "READ_TOKEN": "read-token", "RUNNER_TEMP": str(self.temp), "GH_TOKEN": "app-token", "GH_REPO": "o/r"}
        self.writer()

    def tearDown(self):
        self.tmp.cleanup()

    def agent(self, *commits):
        """The agent's commits on the base, (files, message) each, or a function of the commit before that gives them,
        as the agent job bundles them."""
        agent = self.root / f"agent{len(list(self.root.glob('agent[0-9]*')))}"
        git("clone", "-q", str(self.remote), str(agent), cwd=self.root)
        git("checkout", "-q", "-B", "work", self.base, cwd=agent)
        env = {**os.environ, **self.AGENT}
        for commit in commits:
            files, message = commit(git("rev-parse", "HEAD", cwd=agent)) if callable(commit) else commit
            write(agent, files)
            git("add", "-A", cwd=agent)
            git("commit", "-q", "-m", message, cwd=agent, env=env)
        self.head = git("rev-parse", "HEAD", cwd=agent)
        self.agent_bundle = self.root / "agent.bundle"
        git("bundle", "create", "-q", str(self.agent_bundle), f"{self.base}..HEAD", cwd=agent)

    def plan_run(self, catalog=CATALOG_TOP.replace("**Next ID:** D4", "**Next ID:** D5") + RUN_ROW + CATALOG_REST):
        """A plan run's commits, with a writer job to publish them: its changelog entry at the top, its catalog row
        at the end with Next ID past it, an edit of x and the plan; then its entry revised."""
        self.agent(({CHANGELOG: LOG_TOP + entry("the run") + LOG_REST, CATALOG: catalog,
                     "docs/x.md": "x, planned\n", "docs/plan.md": "plan\n"}, "Plan D4\n\nRefs #9"),
                   ({CHANGELOG: LOG_TOP + entry("the run", "revised") + LOG_REST}, "Revise the changelog entry"))
        self.writer()

    def reset_main(self):
        """main back at the base, and no branch published yet, for the next case."""
        git("push", "-q", "-f", str(self.remote), f"{self.base}:refs/heads/main", cwd=self.src)
        git("checkout", "-q", "-B", "main", self.base, cwd=self.src)
        git("update-ref", "-d", f"refs/heads/{self.BRANCH}", cwd=self.remote)

    def show(self, rev, path):
        return subprocess.run(["git", "show", f"{rev}:{path}"], cwd=self.ws, check=True, capture_output=True,
                              text=True).stdout

    def writer(self):
        """A writer job's start: a checkout one commit deep at the base, and the guard's first pass (the agent's
        commits fetched from the bundle to refs/factory/head, their head in out/head). gc.auto is 0 there, as
        actions/checkout sets it: else a fetch may start maintenance in the background, which rewrites .git/shallow
        under the job's next fetch and fails it."""
        self.ws = self.root / f"ws{len(list(self.root.glob('ws*')))}"
        git("clone", "-q", "-c", "gc.auto=0", "--depth", "1", "--branch", "base", f"file://{self.remote}", str(self.ws), cwd=self.root)
        git("fetch", "-q", str(self.agent_bundle), "HEAD:refs/factory/head", cwd=self.ws)
        shutil.rmtree(self.temp, ignore_errors=True)
        (self.temp / "out").mkdir(parents=True)
        (self.temp / "out/head").write_text(self.head + "\n")
        (self.temp / "in").mkdir()  # the run's artifact: its bundle, and what the job handed over beside it

    def move_main(self, files, message="main moves"):
        git("checkout", "-q", "main", cwd=self.src)
        git("pull", "-q", "--ff-only", str(self.remote), "main", cwd=self.src)
        write(self.src, files)
        git("add", "-A", cwd=self.src)
        git(*IDENTITY, "commit", "-q", "-m", message, cwd=self.src)
        git("push", "-q", str(self.remote), "main", cwd=self.src)
        return git("rev-parse", "HEAD", cwd=self.src)

    def run_script(self, *args):
        return subprocess.run(["bash", str(SCRIPT), *args], cwd=self.ws, env=self.env, capture_output=True, text=True)

    def onto(self):
        return self.run_script("onto", self.BRANCH, self.base, "main", str(self.temp / "in/onto.bundle"))

    def guard_again(self, base):
        """The guard's second pass, as far as this script's caller needs it: the bundle's commits, on <base>."""
        bundle = self.temp / "in/onto.bundle"
        git("bundle", "verify", "-q", str(bundle), cwd=self.ws)
        git("fetch", "-q", str(bundle), "HEAD:refs/factory/head", cwd=self.ws)
        head = git("rev-parse", "refs/factory/head", cwd=self.ws)
        self.assertEqual(git("rev-parse", f"{head}~2", cwd=self.ws), base)
        (self.temp / "out").mkdir()
        (self.temp / "out/head").write_text(head + "\n")
        return head

    def remote_branch(self):
        return subprocess.run(["git", "rev-parse", "-q", "--verify", f"refs/heads/{self.BRANCH}"], cwd=self.remote,
                              capture_output=True, text=True).stdout.strip()

    def commits(self, base, head):
        return git("log", "--format=%an <%ae> %ad%n%cn <%ce> %cd%n%B", "--date=raw", f"{base}..{head}", cwd=self.ws)

    def assert_unmoved(self):
        self.assertEqual(git("rev-parse", "HEAD", cwd=self.ws), self.base)
        self.assertEqual(git("rev-parse", "refs/factory/head", cwd=self.ws), self.head)
        self.assertEqual((self.temp / "out/head").read_text(), self.head + "\n")
        self.assertEqual(len(git("worktree", "list", "--porcelain", cwd=self.ws).split("\n\n")), 1)
        self.assertFalse((self.temp / "in/onto.bundle").exists())

    def test_a_new_branch_behind_a_workflow_change_is_replayed_onto_the_tip_and_pushed(self):
        tip = self.move_main({self.WORKFLOW: "on: [push, pull_request]\n", "api/c.py": "c = 1\n"})
        r = self.onto()
        self.assertEqual((r.returncode, r.stdout), (0, tip + "\n"), r.stderr)
        # The checkout is the new base, for the guard's second pass, and nothing of its first pass is left.
        self.assertEqual(git("rev-parse", "HEAD", cwd=self.ws), tip)
        self.assertFalse((self.temp / "out").exists())
        self.assertEqual(git("for-each-ref", "refs/factory", cwd=self.ws), "")
        head = self.guard_again(tip)
        # The same commits (author, committer, dates, message), with the tip's workflow and the agent's work.
        self.assertEqual(self.commits(tip, head), self.commits(self.base, self.head))
        self.assertEqual(git("show", f"{head}:{self.WORKFLOW}", cwd=self.ws), "on: [push, pull_request]")
        self.assertEqual(git("show", f"{head}:api/b.py", cwd=self.ws), "b = 1")
        self.assertEqual(git("show", f"{head}:docs/x.md", cwd=self.ws), "x, revised")
        r = self.run_script("create", self.BRANCH)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.remote_branch(), head)

    def test_what_the_run_wrote_of_its_own_commits_names_the_published_ones(self):
        # A result doc told an operator to fetch a script from a commit GitHub never had (#494).
        doc = "script_commit: `{}`, in short {} ({}x is no commit, nor is " + "f" * 40 + ")\nbase {}\n"
        self.agent(({"api/b.py": "b = 1\n"}, "Add b\n\nRefs #9"),
                   lambda old: ({"docs/x.md": doc.format(old, old[:7], old[:9], self.base)},
                                f"Record {old[:12]}\n\nRefs #9"))
        self.writer()
        old = git("rev-parse", "refs/factory/head~1", cwd=self.ws)
        result = {"summary": f"The script is at {old}.", "notes": f"{old[:8]} and {self.head[:10]}"}
        (self.temp / "result.json").write_text(json.dumps(result))
        tip = self.move_main({self.WORKFLOW: "on: [push, pull_request]\n"})
        r = self.onto()
        self.assertEqual((r.returncode, r.stdout), (0, tip + "\n"), r.stderr)
        head = self.guard_again(tip)
        new = git("rev-parse", f"{head}~1", cwd=self.ws)
        self.assertNotEqual(new, old)
        self.assertEqual(self.show(head, "docs/x.md"), doc.format(new, new[:7], old[:9], self.base))
        self.assertEqual(git("log", "-1", "--format=%B", head, cwd=self.ws), f"Record {new[:12]}\n\nRefs #9")
        self.assertEqual(json.loads((self.temp / "result.json").read_text()),
                         {"summary": f"The script is at {new}.", "notes": f"{new[:8]} and {head[:10]}"})
        # Who made it and when are the agent's still.
        who = "--format=%an <%ae> %ad%n%cn <%ce> %cd"
        self.assertEqual(git("log", who, "--date=raw", f"{tip}..{head}", cwd=self.ws),
                         git("log", who, "--date=raw", f"{self.base}..{self.head}", cwd=self.ws))
        # The writer job re-run after its push replays to the same commits, and finds its own branch.
        self.assertEqual(self.run_script("create", self.BRANCH).returncode, 0)
        self.writer()
        (self.temp / "result.json").write_text(json.dumps(result))
        self.assertEqual(self.onto().stdout, tip + "\n")
        self.assertEqual(self.guard_again(tip), head)
        self.assertIn(new, (self.temp / "result.json").read_text())

    def test_a_later_edit_beside_a_renamed_commit_still_replays(self):
        # Renamed as they were replayed, the run's own next commit to the line, or the one beside it, conflicted.
        self.agent(({"api/b.py": "b = 1\n"}, "Add b"),
                   lambda old: ({"docs/x.md": f"commit: {old}\nstate: started\n"}, "Record b"),
                   lambda _: ({"docs/x.md": f"commit: {self.first()}\nstate: done\n", "api/c.py": "c = 1\n"}, "Finish"),
                   lambda _: ({"docs/x.md": f"commit: {self.first()} (checked)\nstate: done\n"}, "Check"))
        self.writer()
        tip = self.move_main({self.WORKFLOW: "on: [push, pull_request]\n"})
        r = self.onto()
        self.assertEqual((r.returncode, r.stdout), (0, tip + "\n"), r.stderr)
        git("fetch", "-q", str(self.temp / "in/onto.bundle"), "HEAD:refs/factory/head", cwd=self.ws)
        shas = git("rev-list", "--reverse", f"{tip}..refs/factory/head", cwd=self.ws).split()
        self.assertEqual(len(shas), 4)
        self.assertEqual([self.show(sha, "docs/x.md") for sha in shas[1:]],
                         [f"commit: {shas[0]}\nstate: started\n", f"commit: {shas[0]}\nstate: done\n",
                          f"commit: {shas[0]} (checked)\nstate: done\n"])
        self.assertEqual(self.show(shas[3], "api/c.py"), "c = 1\n")

    def first(self):
        """The agent's first commit, in the clone it's working in."""
        agent = max(self.root.glob("agent[0-9]*"), key=lambda p: int(p.name[5:]))
        return git("rev-list", "--reverse", f"{self.base}..HEAD", cwd=agent).split()[0]

    def test_a_branch_that_doesnt_move_names_its_commits_as_they_are(self):
        (self.temp / "result.json").write_text(json.dumps({"summary": self.head}))
        self.assertEqual(self.onto().stdout, self.base + "\n")
        self.assertIn(self.head, (self.temp / "result.json").read_text())

    def test_the_writers_fetch_starts_no_repack(self):
        # In the foreground (autoDetach off), so the trace holds all the fetch started.
        trace = self.root / "trace"
        with mock.patch.dict(os.environ, {
                "GIT_TRACE": str(trace), "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "maintenance.autoDetach",
                "GIT_CONFIG_VALUE_0": "false", "GIT_CONFIG_KEY_1": "gc.autoDetach", "GIT_CONFIG_VALUE_1": "false"}):
            self.writer()
        text = trace.read_text()
        self.assertIn("built-in: git fetch ", text)
        self.assertNotIn("git repack ", text)

    def test_a_rerun_after_the_push_leaves_the_branch_as_it_is(self):
        tip = self.move_main({self.WORKFLOW: "on: [push, pull_request]\n"})
        self.assertEqual(self.onto().stdout, tip + "\n")
        pushed = self.guard_again(tip)
        self.assertEqual(self.run_script("create", self.BRANCH).returncode, 0)
        # The writer job re-run (its report failed): once as it is, then after another workflow change on main.
        for files in ({}, {self.WORKFLOW: "on: [push]\n"}):
            with self.subTest(main_moved=bool(files)):
                if files:
                    self.move_main(files)
                self.writer()
                r = self.onto()
                self.assertEqual((r.returncode, r.stdout), (0, tip + "\n"), r.stderr)
                self.assertEqual(self.guard_again(tip), pushed)
                r = self.run_script("create", self.BRANCH)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(self.remote_branch(), pushed)

    def test_a_conflict_refuses_and_changes_nothing(self):
        cases = {"a conflict": {"docs/x.md": "x, elsewhere\n"},
                 "a commit the default branch already made": {"api/b.py": "b = 1\n"}}
        for case, files in cases.items():
            with self.subTest(case):
                self.move_main({self.WORKFLOW: f"on: push  # {case}\n", **files})
                self.writer()
                r = self.onto()
                self.assertEqual((r.returncode, r.stdout), (3, ""), r.stderr)
                self.assertIn("::error::the default branch changed what this run touched", r.stderr)
                self.assertIn("re-run. The commits are in this run's bundle artifact.", r.stderr)
                self.assert_unmoved()
                self.assertEqual(self.remote_branch(), "")

    def test_a_base_at_the_tip_is_pushed_as_before(self):
        r = self.onto()
        self.assertEqual((r.returncode, r.stdout), (0, self.base + "\n"), r.stderr)
        self.assert_unmoved()
        r = self.run_script("create", self.BRANCH)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.remote_branch(), self.head)

    def test_a_tip_with_no_workflow_change_keeps_the_base(self):
        # Even one that would conflict: the PR merges it, as before, and the run isn't lost.
        self.move_main({"docs/x.md": "x, elsewhere\n"})
        r = self.onto()
        self.assertEqual((r.returncode, r.stdout), (0, self.base + "\n"), r.stderr)
        self.assert_unmoved()
        self.assertEqual(self.run_script("create", self.BRANCH).returncode, 0)
        self.assertEqual(self.remote_branch(), self.head)

    def test_an_existing_branch_is_untouched(self):
        # Another run's branch, two commits on the base, and a workflow change on main since.
        other = self.root / "other"
        git("clone", "-q", str(self.remote), str(other), cwd=self.root)
        for name in ("api/z.py", "api/y.py"):
            write(other, {name: "z\n"})
            git("add", "-A", cwd=other)
            git(*IDENTITY, "commit", "-q", "-m", name, cwd=other)
        git("push", "-q", "origin", f"HEAD:refs/heads/{self.BRANCH}", cwd=other)
        theirs = self.remote_branch()
        self.move_main({self.WORKFLOW: "on: [push, pull_request]\n"})
        r = self.onto()
        self.assertEqual((r.returncode, r.stdout), (0, self.base + "\n"), r.stderr)
        self.assert_unmoved()
        r = self.run_script("create", self.BRANCH)
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"::error::{self.BRANCH} already exists", r.stdout)
        self.assertEqual(self.remote_branch(), theirs)

    def test_a_replay_keeps_both_changelog_entries_whole_the_runs_above(self):
        self.plan_run()
        mains = entry("main's fix")
        tip = self.move_main({self.WORKFLOW: "on: [push, pull_request]\n", CHANGELOG: LOG_TOP + mains + LOG_REST})
        r = self.onto()
        self.assertEqual((r.returncode, r.stdout), (0, tip + "\n"), r.stderr)
        pushed = self.guard_again(tip)
        # The run's entry, with its second commit's revision, is above main's: newest first.
        self.assertEqual(self.show(pushed, CHANGELOG), LOG_TOP + entry("the run", "revised") + mains + LOG_REST)
        self.assertEqual(self.commits(tip, pushed), self.commits(self.base, self.head))
        self.assertEqual(self.run_script("create", self.BRANCH).returncode, 0)
        # The writer job re-run after its push replays to the same commits, and finds its own branch.
        self.writer()
        r = self.onto()
        self.assertEqual((r.returncode, r.stdout), (0, tip + "\n"), r.stderr)
        self.assertEqual(self.guard_again(tip), pushed)

    def test_a_replay_keeps_both_catalog_rows_mains_first(self):
        self.plan_run()
        # A split merged on main: its parts' rows, Next ID unchanged.
        parts = "| D3a | Three, part a | Planned |\n| D3b | Three, part b | Planned |\n"
        tip = self.move_main({self.WORKFLOW: "on: [push, pull_request]\n", CATALOG: CATALOG_TOP + parts + CATALOG_REST})
        r = self.onto()
        self.assertEqual((r.returncode, r.stdout), (0, tip + "\n"), r.stderr)
        head = self.guard_again(tip)
        self.assertEqual(self.show(head, CATALOG),
                         CATALOG_TOP.replace("**Next ID:** D4", "**Next ID:** D5") + parts + RUN_ROW + CATALOG_REST)

    def test_a_replay_of_two_plans_takes_the_higher_next_id(self):
        # Each plan's ID is reserved before its agent starts, the highest the catalog, its rows and earlier
        # reservations know plus one, so main's plan and the run's took D4 and D5 between them, in either order, and
        # the next free ID is past the higher. Both rows are kept, main's first.
        def plan(n, issue):
            return (CATALOG_TOP.replace("**Next ID:** D4", f"**Next ID:** D{n + 1}"),
                    f"| [D{n}](https://github.com/o/r/issues/{issue}) | Plan {n} | Planned |\n")
        for case, (main_id, run_id) in {"main's plan took the higher ID": (5, 4), "the run's took it": (4, 5)}.items():
            with self.subTest(case):
                self.reset_main()
                main_top, main_row = plan(main_id, 8)
                run_top, run_row = plan(run_id, 9)
                tip = self.move_main({self.WORKFLOW: "on: [push, pull_request]\n",
                                      CATALOG: main_top + main_row + CATALOG_REST})
                self.plan_run(run_top + run_row + CATALOG_REST)
                r = self.onto()
                self.assertEqual((r.returncode, r.stdout), (0, tip + "\n"), r.stderr)
                pushed = self.guard_again(tip)
                self.assertEqual(self.show(pushed, CATALOG), CATALOG_TOP.replace("**Next ID:** D4", "**Next ID:** D6")
                                 + main_row + run_row + CATALOG_REST)
                self.assertEqual(self.commits(tip, pushed), self.commits(self.base, self.head))
                self.assertEqual(self.run_script("create", self.BRANCH).returncode, 0)
                # The writer job re-run after its push replays to the same commits, and finds its own branch.
                self.writer()
                r = self.onto()
                self.assertEqual((r.returncode, r.stdout), (0, tip + "\n"), r.stderr)
                self.assertEqual(self.guard_again(tip), pushed)

    def test_a_next_id_only_main_moved_is_mains(self):
        # main's plan took D4; the run added a split part's row and left Next ID as it was.
        mains, part = "| [D4](https://github.com/o/r/issues/8) | Four | Planned |\n", "| D3a | Three, part a | Planned |\n"
        tip = self.move_main({self.WORKFLOW: "on: [push, pull_request]\n",
                              CATALOG: CATALOG_TOP.replace("**Next ID:** D4", "**Next ID:** D5") + mains + CATALOG_REST})
        self.plan_run(CATALOG_TOP + part + CATALOG_REST)
        r = self.onto()
        self.assertEqual((r.returncode, r.stdout), (0, tip + "\n"), r.stderr)
        self.assertEqual(self.show(self.guard_again(tip), CATALOG),
                         CATALOG_TOP.replace("**Next ID:** D4", "**Next ID:** D5") + mains + part + CATALOG_REST)

    def test_a_conflict_keep_both_cannot_settle_is_refused(self):
        mains = LOG_TOP + entry("main's fix") + LOG_REST
        cases = {
            "main rewrote the changelog line below the run's entry":
                {CHANGELOG: LOG_TOP + LOG_REST.replace("an older entry", "an older entry, retitled")},
            # Two plans, and main also changed the row the run's follows: the higher Next ID settles only that line.
            "both moved the catalog's Next ID, and main changed the row above the run's":
                {CATALOG: CATALOG_TOP.replace("**Next ID:** D4", "**Next ID:** D6").replace("Three | In progress",
                                                                                           "Three | Complete")
                 + "| [D5](https://github.com/o/r/issues/8) | Five | Planned |\n" + CATALOG_REST},
            "another file both changed, the changelog's entries aside": {CHANGELOG: mains, "docs/x.md": "x, elsewhere\n"},
        }
        for case, files in cases.items():
            with self.subTest(case):
                self.reset_main()
                self.move_main({self.WORKFLOW: "on: [push, pull_request]\n", **files})
                self.plan_run()
                r = self.onto()
                self.assertEqual((r.returncode, r.stdout), (3, ""), r.stderr)
                self.assertIn("::error::the default branch changed what this run touched", r.stderr)
                self.assert_unmoved()
                self.assertEqual(self.remote_branch(), "")

    def test_the_repositorys_attributes_and_its_own_cherry_picks_are_as_they_were(self):
        self.plan_run()
        tip = self.move_main({self.WORKFLOW: "on: [push, pull_request]\n",
                              CHANGELOG: LOG_TOP + entry("main's fix") + LOG_REST})
        self.assertEqual(self.onto().returncode, 0)
        head = self.guard_again(tip)
        # Nothing of keep-both is in the commits, the checkout or its configuration.
        self.assertEqual(self.show(head, ".gitattributes"), ATTRIBUTES)
        self.assertEqual((self.ws / ".gitattributes").read_text(), ATTRIBUTES)
        self.assertFalse((self.ws / ".git/info/attributes").exists())
        r = subprocess.run(["git", "config", "--get-regexp", r"^merge\.|^core\.attributesfile"], cwd=self.ws,
                           env=self.env, capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        # A cherry-pick of the run's first commit outside the replay conflicts on the changelog, as it always did.
        r = subprocess.run(["git", *IDENTITY, "cherry-pick", f"{self.head}~1"], cwd=self.ws, env=self.env,
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(git("diff", "--name-only", "--diff-filter=U", cwd=self.ws, env=self.env), CHANGELOG)


class KeepBoth(unittest.TestCase):
    """keep-both on its own, as git runs it on three files, the result in main's: with next-id, as on the catalog."""

    def merge(self, base, main, replayed, *mode):
        with tempfile.TemporaryDirectory() as tmp:
            paths = [pathlib.Path(tmp) / name for name in ("base", "main", "replayed")]
            for path, text in zip(paths, (base, main, replayed)):
                path.write_text(text)
            r = subprocess.run(["bash", str(SCRIPT), "keep-both", "main", *map(str, paths), *mode], cwd=tmp,
                               capture_output=True, text=True)
            return r.returncode, paths[1].read_text()

    @staticmethod
    def catalog(next_id, *rows):
        """The catalog with this Next ID line and these rows added to the active table's end."""
        return ("# Project Deliverable Catalog\n\n" + next_id + "\n\n## Active Deliverables\n\n| ID | Name |\n"
                "|----|------|\n| D21 | Old |\n" + "".join(f"| D{n} | Plan {n} |\n" for n in rows)
                + "\n## Completed Deliverables\n")

    def test_two_moved_next_ids_take_the_higher_in_either_order(self):
        # Main's plan and the run's took D22 and D23 between them: Next ID D23 against D24.
        for form in ("Next ID: **D{}**", "**Next ID:** D{}"):
            for main_id, run_id in ((23, 22), (22, 23)):
                with self.subTest(form=form, main=main_id, run=run_id):
                    self.assertEqual(self.merge(self.catalog(form.format(22)),
                                                self.catalog(form.format(main_id + 1), main_id),
                                                self.catalog(form.format(run_id + 1), run_id), "next-id"),
                                     (0, self.catalog(form.format(24), main_id, run_id)))

    def test_ids_compare_as_numbers_and_a_tie_keeps_mains_line(self):
        cases = {"D9 against D10": ("Next ID: **D8**", "Next ID: **D10**", "Next ID: **D9**", "Next ID: **D10**"),
                 "D10 against D9": ("Next ID: **D8**", "Next ID: **D9**", "Next ID: **D10**", "Next ID: **D10**"),
                 "one ID written two ways": ("**Next ID:** D8", "**Next ID:** D9", "Next ID: **D9**", "**Next ID:** D9")}
        for case, (base, main, run, merged) in cases.items():
            with self.subTest(case):
                self.assertEqual(self.merge(self.catalog(base), self.catalog(main, 8), self.catalog(run, "8a"),
                                            "next-id"), (0, self.catalog(merged, 8, "8a")))

    def test_a_next_id_one_side_moved_is_that_sides(self):
        # One side's plan took D22; the other added a split part's row and left Next ID as it was.
        moved, part = self.catalog("Next ID: **D23**", 22), self.catalog("Next ID: **D22**", "21a")
        base = self.catalog("Next ID: **D22**")
        self.assertEqual(self.merge(base, moved, part, "next-id"), (0, self.catalog("Next ID: **D23**", 22, "21a")))
        self.assertEqual(self.merge(base, part, moved, "next-id"), (0, self.catalog("Next ID: **D23**", "21a", 22)))

    def test_anything_else_both_changed_is_still_a_conflict(self):
        base, main = self.catalog("Next ID: **D22**"), self.catalog("Next ID: **D24**", 23)
        run = self.catalog("Next ID: **D23**", 22)
        def see(text):
            return text.replace("Next ID", "See Next ID")
        cases = {
            "a row both changed, beside two moved Next IDs":
                (base, main.replace("| D21 | Old |", "| D21 | Done |"), run.replace("| D21 | Old |", "| D21 | Closed |"),
                 "next-id"),
            "a Next ID line with more on it":
                (base, self.catalog("Next ID: **D24** (D23 reserved)", 23), run, "next-id"),
            "a line that only mentions Next ID": (see(base), see(main), see(run), "next-id"),
            # The changelog's merge has no Next ID to settle.
            "without next-id": (base, main, run),
        }
        for case, (b, m, r, *mode) in cases.items():
            with self.subTest(case):
                self.assertEqual(self.merge(b, m, r, *mode), (1, m))


class Usage(FactoryBranch):
    def test_unknown_command(self):
        self.assertEqual(self.run_script("nope").returncode, 2)


if __name__ == "__main__":
    unittest.main()
