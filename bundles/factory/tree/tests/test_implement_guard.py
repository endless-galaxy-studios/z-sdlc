"""Tests for implement_guard.py: the paths no factory commit may change, the commit checks against throwaway
repositories, the results and the PR bodies. They use the fixtures below, not the project's own settings or
operations catalog: test_codeowners.py (the project's) checks the real ones. Run by CI:
python -m unittest discover -s .github/factory/tests"""

import contextlib
import io
import json
import re
import shutil
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from unittest import mock

FACTORY = pathlib.Path(__file__).resolve().parents[1]
REPO = FACTORY.parents[1]
sys.path.insert(0, str(FACTORY))
import implement_guard as guard  # noqa: E402
import markers  # noqa: E402

# Three operations of an operations catalog (the production tier's production/ops.json, D4), for plans with gates.
FIXTURE_CATALOG = json.dumps({"version": 1, "operations": {
    "health": {"kind": "read", "summary": "Check the stack", "params": {},
               "outputs": {"healthy": "^(yes|no)$"}, "timeout_s": 180},
    "deploy": {"kind": "change", "summary": "Deploy the approved commit", "params": {"sha": "^[0-9a-f]{40}$"},
               "outputs": {"previous_sha": "^[0-9a-f]{40}$", "sha": "^[0-9a-f]{40}$"}, "timeout_s": 900},
    "rollback-deploy": {"kind": "change", "rollback_only": True, "summary": "Put the previous commit back",
                        "params": {"sha": "^[0-9a-f]{40}$"}, "outputs": {"sha": "^[0-9a-f]{40}$"},
                        "timeout_s": 900}}})


LEDGER = '<!-- factory-replies: {"v":1,"from":"2026-12-14T10:00:00Z","action":"revise","replies":{"review":[21]},"run":5} -->'


class TokenPattern(unittest.TestCase):
    def test_both_github_token_formats(self):
        """GitHub's 2026 installation tokens are ghs_<app id>_<JWT>; the classic ones ghs_ plus 36."""
        self.assertTrue(guard.TOKEN.search("x ghs_" + "A1" * 18 + " y"))
        self.assertTrue(guard.TOKEN.search("x ghs_5244270_eyJhbGciOiJFUzI1NiJ9.eyJ y"))
        self.assertIsNone(guard.TOKEN.search("the ghs_ prefix alone"))


class SchemaKeywords(unittest.TestCase):
    """Nothing checks a result's shape after the agent step: the CLI enforces its schema (--json-schema). These are
    the keywords it was shown to refuse a breaking output on (README § PR descriptions), and the guards read every
    field, so each object names all its fields as required and allows no others."""

    ENFORCED = {"type", "properties", "required", "additionalProperties", "items", "enum", "description",
                "maxLength", "minLength", "maxItems", "minItems", "minimum", "maximum", "pattern"}

    def test_every_schema_uses_only_keywords_the_cli_enforces(self):
        def walk(schema, where):
            self.assertLessEqual(set(schema), self.ENFORCED, where)
            if schema.get("type") == "object":
                self.assertIs(schema.get("additionalProperties"), False, where)
                self.assertEqual(set(schema.get("required", ())), set(schema["properties"]), where)
            for key, sub in (schema.get("properties") or {}).items():
                walk(sub, f"{where}.{key}")
            if "items" in schema:
                walk(schema["items"], f"{where}[]")
        for path in sorted(FACTORY.glob("*.schema.json")):
            walk(json.loads(path.read_text()), path.name)


class Refusals(unittest.TestCase):
    """refused(): the factory's control files, the agents' configuration, and the fallback's list."""

    def test_the_factory_s_control_files_and_the_agents_configuration_at_any_depth(self):
        for path in [".github/workflows/ci.yml", ".github/CODEOWNERS", ".github/factory/implement_guard.py",
                     ".claude/settings.json", "CLAUDE.md", "api/CLAUDE.md", "CLAUDE.local.md", ".mcp.json",
                     "web/src/.mcp.json", "docs/a/.claude/settings.json", "api/.github/x.yml", "CODEOWNERS",
                     "docs/CODEOWNERS", "ops/sdlc/process/factory.md", "ops/sdlc/process/factory-runbook.md",
                     "ops/sdlc/disciplines/x.md/CLAUDE.md", "a/.claude"]:
            self.assertIsNotNone(guard.refused(path), path)

    def test_whatever_the_case(self):
        """A case-insensitive checkout (macOS, Windows) puts .Claude/ in .claude/: every casing is the same."""
        for path in [".Claude/settings.local.json", ".GitHub/workflows/x.yml", "API/CLAUDE.MD", ".MCP.json",
                     "Ops/SDLC/process/Factory.md", ".github/codeowners"]:
            self.assertIsNotNone(guard.refused(path), path)

    def test_governing_knowledge(self):
        for path in guard.GOVERNING_KNOWLEDGE:
            self.assertIsNotNone(guard.refused(path), path)
        self.assertIsNotNone(guard.refused("ops/sdlc/knowledge/Architecture/Token-Economics.YAML"))
        for path in ["ops/sdlc/knowledge/coding/shell-patterns.yaml", "ops/sdlc/knowledge/architecture/x.yaml"]:
            self.assertIsNone(guard.refused(path), path)
        self.assertEqual(len(guard.GOVERNING_KNOWLEDGE), 8)

    def test_build_and_dependency_changes_reach_a_draft(self):
        for path in ["src/app.py", "docs/_index.md", "web/package.json", "api/requirements.txt", "api/pytest.ini",
                     "conftest.py", "web/eslint.config.js", "web/tsconfig.json", "web/vite.config.ts", "Makefile",
                     "docker-compose.yml", "api/Dockerfile", "AGENTS.md", ".vscode/tasks.json", "docs/claude-notes.md",
                     "ops/sdlc/process/review-fix-loop.md", "ops/sdlc/process/sdlc_changelog.md",
                     "ops/sdlc/disciplines/testing.md", "web/yarn.lock"]:
            self.assertIsNone(guard.refused(path), path)

    def test_lockfiles_reach_a_draft(self):
        # The implement sandbox reaches the package registries (CD, 2026-12-21): a run can install and test a
        # dependency change, so its lockfile goes to CI and CD's review like any other file.
        for path in ["web/package-lock.json", "npm-shrinkwrap.json", "web/pnpm-lock.yaml", "api/uv.lock",
                     "src/App/packages.lock.json", "src/App/packages.App.lock.json"]:
            self.assertIsNone(guard.refused(path), path)

    def test_the_fallback_s_infrastructure_when_given(self):
        infrastructure = ("docker-compose*", "docker/*", "*Dockerfile*", "Makefile", "*/.env*")
        for path in ["docker-compose.yml", "docker/nginx/site.conf", "api/Dockerfile.worker", "Makefile",
                     "web/.env.production"]:
            self.assertIn("D4 rule 13", guard.refused(path, infrastructure), path)
        for path in ["api/Makefile.md", "web/src/app.ts"]:
            self.assertIsNone(guard.refused(path, infrastructure), path)

    def test_fallback_paths_follow_the_release_setting(self):
        with tempfile.TemporaryDirectory() as tmp:
            tier, settings = pathlib.Path(tmp) / "config.json", pathlib.Path(tmp) / "factory.json"
            tier.write_text(json.dumps({"deny_deploy_paths": ["Makefile", "docker/*"]}))
            settings.write_text("{}")
            with mock.patch.object(guard, "TIER_CONFIG", tier), mock.patch.object(guard, "FOCUS_SETTINGS", settings):
                self.assertEqual(guard.fallback_paths(), ("Makefile", "docker/*"))
                settings.write_text(json.dumps({"release": {"branch": "release"}}))
                self.assertEqual(guard.fallback_paths(), ())
                settings.write_text("{}")
                tier.write_text(json.dumps({"deny_deploy_paths": "Makefile"}))
                with self.assertRaisesRegex(guard.Refused, "isn't a list"):
                    guard.fallback_paths()
            with mock.patch.object(guard, "TIER_CONFIG", pathlib.Path(tmp) / "none.json"), \
                    mock.patch.object(guard, "FOCUS_SETTINGS", settings):
                self.assertEqual(guard.fallback_paths(), ())

    def test_fold_is_caseless_and_normalization_insensitive(self):
        self.assertEqual(guard.fold(".Claude/Settings.json"), guard.fold(".claude/settings.json"))
        self.assertEqual(guard.fold("café.md"), guard.fold("café.md"))
        self.assertNotEqual(guard.fold("api/x.py"), guard.fold("web/x.py"))


class SandboxSettings(unittest.TestCase):
    # The registries the profiles install from (CD, 2026-12-21), and the test services on the job container's loopback.
    REGISTRIES = ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org", "registry.yarnpkg.com", "api.nuget.org",
                  "www.nuget.org", "globalcdn.nuget.org", "localhost"]

    def test_implement_settings_are_the_generic_ones_with_the_registries(self):
        probed = json.loads((FACTORY / "bash-sandbox.settings.json").read_text())
        implement = json.loads((FACTORY / "implement-sandbox.settings.json").read_text())
        self.assertEqual(implement["sandbox"]["network"]["allowedDomains"], self.REGISTRIES)
        # Every host the generic Bash sandbox (smoke's lost-session, services and mcp-services) allows, implement does.
        self.assertLessEqual(set(probed["sandbox"]["network"]["allowedDomains"]), set(self.REGISTRIES))
        probed["sandbox"]["network"]["allowedDomains"] = list(self.REGISTRIES)
        self.assertEqual(implement, probed)

    def test_no_permission_rule_opens_implement_s_proxy(self):
        # A WebFetch(domain:...) allow rule adds its host to the Bash sandbox's proxy, as planning's WebFetch(domain:*)
        # opens planning's to every host (D3 rule 5). Implement's proxy stays the registries alone: D6 rule 6's
        # offline default rests on it. The WebFetch tool itself (implement-tools.args) runs outside the sandbox.
        implement = json.loads((FACTORY / "implement-sandbox.settings.json").read_text())
        self.assertNotIn("permissions", implement)


def run(*args, cwd):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


class Commits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.src = pathlib.Path(self.tmp.name) / "src"
        self.src.mkdir()
        run("git", "init", "-q", "-b", "main", cwd=self.src)
        run("git", "config", "user.email", "t@example.com", cwd=self.src)
        run("git", "config", "user.name", "t", cwd=self.src)
        self.write("README.md", "hi\n")
        self.commit("base")
        self.base = self.rev("HEAD")
        # Not the project's production tier: a test that needs the fallback's list patches fallback_paths.
        patcher = mock.patch.object(guard, "fallback_paths", return_value=())
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path, text):
        p = self.src / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def commit(self, msg):
        run("git", "add", "-A", cwd=self.src)
        run("git", "commit", "-q", "-m", msg, cwd=self.src)

    def rev(self, ref):
        return subprocess.run(["git", "rev-parse", ref], cwd=self.src, check=True,
                              capture_output=True, text=True).stdout.strip()

    def check(self, checkout=True):
        """checkout=False leaves the clone without a working tree: a tree with names that collide on a
        case-insensitive filesystem (macOS) can't be checked out there, and the guard reads only objects."""
        bundle = pathlib.Path(self.tmp.name) / "out.bundle"
        run("git", "bundle", "create", "-q", str(bundle), f"{self.base}..HEAD", cwd=self.src)
        dst = pathlib.Path(self.tmp.name) / "dst"
        if checkout:
            run("git", "clone", "-q", "--no-local", str(self.src), str(dst), cwd=self.tmp.name)
            run("git", "checkout", "-q", "--detach", self.base, cwd=dst)
        else:
            run("git", "clone", "-q", "--no-local", "--no-checkout", str(self.src), str(dst), cwd=self.tmp.name)
        cwd = os.getcwd()
        os.chdir(dst)
        try:
            return guard.check_commits(str(bundle), self.base)
        finally:
            os.chdir(cwd)

    def test_accepts_a_plain_change(self):
        self.write("api/ml/config.py", "X = 1\n")
        self.commit("fix")
        head, paths = self.check()
        self.assertEqual(head, self.rev("HEAD"))
        self.assertEqual(paths, ["api/ml/config.py"])

    def test_refuses_a_control_file_in_any_commit(self):
        self.write(".github/workflows/x.yml", "on: push\n")
        self.commit("add")
        (self.src / ".github/workflows/x.yml").unlink()
        self.commit("remove")
        with self.assertRaisesRegex(guard.Refused, "own configuration"):
            self.check()

    def test_accepts_a_build_change(self):
        self.write("web/package.json", "{}\n")
        self.write("api/pytest.ini", "[pytest]\n")
        self.commit("build")
        _, paths = self.check()
        self.assertEqual(paths, ["api/pytest.ini", "web/package.json"])

    def on_the_base(self, files):
        """Files the default branch holds already."""
        for path, text in files.items():
            self.write(path, text)
        self.commit("base files")
        self.base = self.rev("HEAD")

    def move(self, old, new, edit=""):
        text = (self.src / old).read_text()
        (self.src / old).unlink()
        self.write(new, text + edit)

    @staticmethod
    def document(name, size):
        return "".join(f"{name} line {n}: {'x' * 60}\n" for n in range(size // 80))

    def test_a_moved_file_counts_once(self):
        # A finished deliverable's documents move to completed/, the plan with a Status line added: about 900 KB of
        # patches when each move is a file deleted and another added (#62's last stage was refused for that).
        self.on_the_base({f"docs/work/d{n}.md": self.document(f"d{n}", 150_000) for n in range(3)})
        for n in range(3):
            self.move(f"docs/work/d{n}.md", f"docs/work/completed/d{n}.md", "**Status:** Complete\n")
        self.commit("archive")
        _, paths = self.check()
        # The other checks still see both paths.
        self.assertEqual(paths, sorted(f"docs/work/{d}d{n}.md" for d in ("", "completed/") for n in range(3)))

    def test_moving_many_files_counts_each_once(self):
        self.on_the_base({f"docs/a/{n}.md": self.document(f"a{n}", 400) for n in range(guard.MAX_FILES + 1)})
        for n in range(guard.MAX_FILES):
            self.move(f"docs/a/{n}.md", f"docs/b/{n}.md")
        self.commit("move")
        # Moved on, in a later commit: still the same file.
        self.move("docs/b/0.md", "docs/c/0.md")
        self.commit("move again")
        self.check()

    def test_moving_more_files_than_the_cap_is_refused(self):
        self.on_the_base({f"docs/a/{n}.md": self.document(f"a{n}", 400) for n in range(guard.MAX_FILES + 1)})
        for n in range(guard.MAX_FILES + 1):
            self.move(f"docs/a/{n}.md", f"docs/b/{n}.md")
        self.commit("move")
        with self.assertRaisesRegex(guard.Refused, rf"^{guard.MAX_FILES + 1} files changed"):
            self.check()

    def test_a_large_file_may_move_and_change(self):
        self.on_the_base({"docs/log.md": self.document("log", guard.MAX_BLOB_BYTES + 50_000)})
        self.move("docs/log.md", "docs/old/log.md", "one more line\n")
        self.commit("move")
        self.check()

    def test_a_path_used_again_is_a_file_of_its_own(self):
        self.on_the_base({"docs/log.md": self.document("log", guard.MAX_BLOB_BYTES + 50_000),
                          **{f"docs/a/{n}.md": self.document(f"a{n}", 400) for n in range(guard.MAX_FILES)}})
        # Moved on twice, edited each time: every version keeps the large file's allowance.
        self.move("docs/log.md", "docs/b.md", "one\n")
        self.commit("move")
        self.move("docs/b.md", "docs/c.md", "two\n")
        self.commit("move on")
        self.check()
        shutil.rmtree(pathlib.Path(self.tmp.name) / "dst")
        # Another large file where it stood for a while doesn't.
        self.write("docs/b.md", self.document("new", guard.MAX_BLOB_BYTES + 50_000))
        self.commit("another")
        with self.assertRaisesRegex(guard.Refused, "a file version is"):
            self.check()
        shutil.rmtree(pathlib.Path(self.tmp.name) / "dst")
        # Nor is a new file at a path another moved from the same file.
        run("git", "checkout", "-q", "-B", "try", self.base, cwd=self.src)
        for n in range(guard.MAX_FILES):
            self.move(f"docs/a/{n}.md", f"docs/z/{n}.md")
        self.commit("archive")
        self.write("docs/a/0.md", "Moved to docs/z.\n")
        self.commit("leave a note")
        with self.assertRaisesRegex(guard.Refused, rf"^{guard.MAX_FILES + 1} files changed"):
            self.check()

    def test_a_moved_file_written_anew_counts_whole(self):
        self.on_the_base({f"docs/{n}.md": self.document(f"d{n}", 150_000) for n in range(4)})
        for n in range(4):
            (self.src / f"docs/{n}.md").unlink()
            self.write(f"docs/new/{n}.md", self.document(f"other{n}", 150_000).replace("x", "y"))
        self.commit("replace")
        with self.assertRaisesRegex(guard.Refused, "patches are"):
            self.check()

    def test_a_move_is_still_checked_at_both_its_paths(self):
        self.on_the_base({".github/notes.md": self.document("n", 2_000), "docs/n.md": self.document("m", 2_000)})
        for old, new in ((".github/notes.md", "docs/notes.md"), ("docs/n.md", ".github/n.md")):
            with self.subTest(old):
                run("git", "checkout", "-q", "-B", "try", self.base, cwd=self.src)
                self.move(old, new)
                self.commit("move")
                with self.assertRaisesRegex(guard.Refused, "own configuration"):
                    self.check()
                shutil.rmtree(pathlib.Path(self.tmp.name) / "dst")

    def test_a_credential_in_a_moved_file_is_still_found(self):
        self.on_the_base({"docs/n.md": self.document("n", 4_000)})
        self.move("docs/n.md", "docs/m.md", "ghp_" + "a" * 36 + "\n")
        self.commit("move")
        with self.assertRaisesRegex(guard.Refused, "credential-like"):
            self.check()

    def test_accepts_a_lockfile(self):
        self.write("web/package-lock.json", "{}\n")
        self.write("api/uv.lock", "version = 1\n")
        self.commit("lock")
        _, paths = self.check()
        self.assertEqual(paths, ["api/uv.lock", "web/package-lock.json"])

    def test_refuses_the_fallback_s_infrastructure(self):
        self.write("Makefile", "all:\n")
        self.commit("add")
        with mock.patch.object(guard, "fallback_paths", return_value=("Makefile",)):
            with self.assertRaisesRegex(guard.Refused, "D4 rule 13"):
                self.check()

    def add_blob(self, path, text):
        """Stage a path through the index only: on a case-insensitive filesystem (macOS) writing API/x.py
        would land in api/, so a colliding name can't be made through the working tree."""
        sha = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.src, input=text, check=True,
                             capture_output=True, text=True).stdout.strip()
        run("git", "update-index", "--add", "--cacheinfo", f"100644,{sha},{path}", cwd=self.src)

    def commit_index(self, msg):
        run("git", "commit", "-q", "-m", msg, cwd=self.src)

    def test_refuses_a_name_that_aliases_another_on_a_case_insensitive_checkout(self):
        self.add_blob("api/config.py", "X = 1\n")
        self.commit_index("base file")
        self.base = self.rev("HEAD")
        self.add_blob("API/new.py", "Y = 2\n")
        self.commit_index("alias")
        with self.assertRaisesRegex(guard.Refused, "case-insensitive checkout"):
            self.check(checkout=False)

    def test_refuses_a_file_that_aliases_another_file(self):
        self.add_blob("docs/Notes.md", "a\n")
        self.add_blob("docs/notes.md", "b\n")
        self.commit_index("two")
        with self.assertRaisesRegex(guard.Refused, "case-insensitive checkout"):
            self.check(checkout=False)

    def test_an_untouched_collision_on_the_base_is_left_alone(self):
        self.add_blob("old/Readme.md", "a\n")
        self.add_blob("old/README.md", "b\n")
        self.commit_index("already there")
        self.base = self.rev("HEAD")
        self.add_blob("api/ml/config.py", "X = 1\n")
        self.commit_index("fix")
        head, paths = self.check(checkout=False)
        self.assertEqual(paths, ["api/ml/config.py"])

    def test_refuses_nested_agent_config_under_a_writable_path(self):
        self.write("ops/sdlc/disciplines/x.md/CLAUDE.md", "notes\n")
        self.commit("nested")
        with self.assertRaisesRegex(guard.Refused, "own configuration"):
            self.check()

    def test_refuses_a_symlink(self):
        os.symlink("README.md", self.src / "link")
        self.commit("link")
        with self.assertRaisesRegex(guard.Refused, "symlink"):
            self.check()

    def test_refuses_a_merge(self):
        run("git", "checkout", "-q", "-b", "side", cwd=self.src)
        self.write("a.txt", "a\n")
        self.commit("side")
        run("git", "checkout", "-q", "main", cwd=self.src)
        self.write("b.txt", "b\n")
        self.commit("main")
        run("git", "merge", "-q", "--no-edit", "side", cwd=self.src)
        with self.assertRaisesRegex(guard.Refused, "the commits include a merge"):
            self.check()

    def test_a_long_branch_merged_in_is_refused_as_a_merge(self):
        # CD asked a revision to bring the default branch in (2026-12-22): 80 commits, "cap 20", and no word of the merge.
        run("git", "checkout", "-q", "-b", "side", cwd=self.src)
        for i in range(guard.MAX_COMMITS + 1):
            self.write("side.txt", f"{i}\n")
            self.commit(f"side {i}")
        run("git", "checkout", "-q", "main", cwd=self.src)
        self.write("main.txt", "x\n")
        self.commit("main")
        run("git", "merge", "-q", "--no-edit", "side", cwd=self.src)
        with self.assertRaisesRegex(guard.Refused, r"include a merge \([0-9a-f]{12}\): only a revision merges"):
            self.check()

    def test_refuses_a_token_in_an_added_line(self):
        self.write("api/x.py", "KEY = 'sk-ant-" + "a" * 30 + "'\n")
        self.commit("oops")
        with self.assertRaisesRegex(guard.Refused, "credential"):
            self.check()


    def test_refuses_a_token_added_then_removed(self):
        self.write("api/x.py", "KEY = 'ghp_" + "a" * 30 + "'\n")
        self.commit("add")
        self.write("api/x.py", "KEY = None\n")
        self.commit("remove")
        with self.assertRaisesRegex(guard.Refused, "credential"):
            self.check()

    def test_refuses_a_commit_that_adds_a_plus_plus_token_line(self):
        # The added line is `++ghp_...`: in a diff it begins `+++`, which a naive parser reads as a file header.
        self.write("api/x.py", "x = 1\n++ghp_" + "a" * 30 + "\n")
        self.commit("add")
        with self.assertRaisesRegex(guard.Refused, "credential"):
            self.check()

    def test_refuses_a_large_blob_even_if_deleted(self):
        (self.src / "big.bin").write_bytes(os.urandom(300_000))
        self.commit("big")
        (self.src / "big.bin").unlink()
        self.commit("gone")
        with self.assertRaisesRegex(guard.Refused, "cap"):
            self.check()

    def test_a_file_already_over_the_cap_may_grow(self):
        self.write("ops/sdlc/process/sdlc_changelog.md", "x\n" * 150_000)
        self.commit("large base")
        self.base = self.rev("HEAD")
        self.write("ops/sdlc/process/sdlc_changelog.md", "entry\n" + "x\n" * 150_000)
        self.commit("log")
        head, paths = self.check()
        self.assertEqual(paths, ["ops/sdlc/process/sdlc_changelog.md"])

    def test_refuses_a_file_that_crosses_the_cap(self):
        self.write("docs/notes.md", "y\n" * 99_000)
        self.commit("base")
        self.base = self.rev("HEAD")
        self.write("docs/notes.md", "y\n" * 101_000)
        self.commit("cross")
        with self.assertRaisesRegex(guard.Refused, "cap"):
            self.check()

    def test_refuses_a_new_large_file_beside_a_large_one(self):
        self.write("ops/sdlc/process/sdlc_changelog.md", "x\n" * 150_000)
        self.commit("large base")
        self.base = self.rev("HEAD")
        self.write("docs/copy.md", "entry\n" + "x\n" * 150_000)
        self.commit("copy")
        with self.assertRaisesRegex(guard.Refused, "cap"):
            self.check()

    def test_refuses_a_token_after_a_carriage_return(self):
        self.write("api/x.py", "x = 1\r k='ghp_" + "a" * 30 + "'\n")
        self.commit("cr")
        with self.assertRaisesRegex(guard.Refused, "credential"):
            self.check()

    def test_refuses_a_token_in_a_binary_file(self):
        (self.src / "fixture.bin").write_bytes(b"\0\1ghp_" + b"a" * 30 + b"\0")
        self.commit("bin")
        with self.assertRaisesRegex(guard.Refused, "credential"):
            self.check()

    def test_refuses_a_token_in_a_path(self):
        self.write("api/ghp_" + "a" * 30 + ".txt", "x\n")
        self.commit("path")
        with self.assertRaisesRegex(guard.Refused, "credential"):
            self.check()

    def test_refuses_a_token_in_a_path_with_a_newline(self):
        self.write("api/a\nghp_" + "a" * 30, "x\n")
        self.commit("nl")
        with self.assertRaisesRegex(guard.Refused, "credential"):
            self.check()

    def test_doc_stage_refuses_code(self):
        self.write("docs/current_work/d15_plan.md", "plan\n")
        self.write("api/x.py", "x = 1\n")
        self.commit("plan and code")
        bundle = pathlib.Path(self.tmp.name) / "doc.bundle"
        run("git", "bundle", "create", "-q", str(bundle), f"{self.base}..HEAD", cwd=self.src)
        dst = pathlib.Path(self.tmp.name) / "dst2"
        run("git", "clone", "-q", "--no-local", str(self.src), str(dst), cwd=self.tmp.name)
        run("git", "checkout", "-q", "--detach", self.base, cwd=dst)
        cwd = os.getcwd()
        os.chdir(dst)
        try:
            with self.assertRaisesRegex(guard.Refused, "may only change docs/"):
                guard.check_commits(str(bundle), self.base, "docs/")
        finally:
            os.chdir(cwd)

    def test_doc_stage_accepts_a_parking_lot_entry(self):
        self.write("docs/current_work/d15_plan.md", "plan\n")
        self.write("ops/sdlc/disciplines/testing.md", "- entry\n")
        self.commit("plan and parking lot")
        bundle = pathlib.Path(self.tmp.name) / "lot.bundle"
        run("git", "bundle", "create", "-q", str(bundle), f"{self.base}..HEAD", cwd=self.src)
        dst = pathlib.Path(self.tmp.name) / "dst3"
        run("git", "clone", "-q", "--no-local", str(self.src), str(dst), cwd=self.tmp.name)
        run("git", "checkout", "-q", "--detach", self.base, cwd=dst)
        cwd = os.getcwd()
        os.chdir(dst)
        try:
            _, paths = guard.check_commits(str(bundle), self.base, guard.DOC_STAGE_PATHS)
            self.assertEqual(paths, ["docs/current_work/d15_plan.md", "ops/sdlc/disciplines/testing.md"])
        finally:
            os.chdir(cwd)

    def test_refuses_a_token_in_a_commit_message(self):
        self.write("api/x.py", "x = 1\n")
        run("git", "add", "-A", cwd=self.src)
        run("git", "commit", "-q", "-m", "fix ghp_" + "a" * 30, cwd=self.src)
        with self.assertRaisesRegex(guard.Refused, "credential"):
            self.check()


def card(title="Bad values fail", what="A bad filter value returns a 400 error.", why="A typo no longer returns other data.",
         weight="major"):
    return {"title": title, "what": what, "why": why, "weight": weight}


def check(what="`pytest -q api/market/tests`", state="verified", note="12 passed"):
    return {"what": what, "state": state, "note": note}


def brief(code=True, **kw):
    b = {"summary": "The market API ignored filter values it didn't know, so a typo returned other data. Each filter "
                    "now checks its value and answers a bad one with a 400 error.",
         "problem": "Bad filter values are ignored, so a typo returns different data.",
         "user_changes": [card()],
         "under_the_hood": [],
         "decisions": [{"choice": "Reject bad values.", "rejected": "silent fallbacks, which hide typos."}],
         "scope": {"tackled": ["the listed filters"], "not_tackled": ["pagination"], "deferred": []},
         "risk": {"tier": "low", "why": "input checks only.", "items": ["a caller sending 15m gets an error"],
                  "undo": "revert the merge."},
         "review_focus": ["the boolean rule"],
         "verification": [check()],
         "how_it_works": "One parser per filter checks the value against a fixed list.",
         "where_it_fits": [],
         "files": [{"path": "api/market/views/query_params.py", "role": "the parsers"}],
         "concepts": [{"term": "silent fallback", "meaning": "using a default without saying so"}]}
    if code:
        b.update(deviations=[], scope_integrity="No tests or CI checks weakened.")
    b.update(kw)
    return b


# A plan as the planning skill commits it: the template's guidance quote still there, the brief with a code fence,
# a closing rule, then the plan itself.
PLAN_DOC = """# D15: Reject bad filter values

**Deliverable:** D15

## Approval Brief

> For CD, who approves the plan from this section. Written last, after review, by the plan's author.

### The problem
Bad filter values are ignored, so `?in_stock=ture` shows products nobody can order. Fixes #12, thanks @someone.

### What you're approving
1. **Reject bad values**, rather than silent fallbacks.

### Learn the change
- **Files, in reading order:** `api/x.py`: the parsers.

```text
### a heading inside a fence stays as written
<!-- factory-stage: triage -->
```

**Review:** 2 rounds; 0 open minor findings, listed at the end of this plan.

---

## Phase Dependencies

| Phase | Depends On |
"""


def without_writer_markers(body):
    """The body minus the guard's own marker lines; agent text must never add another."""
    markers = {guard.FOLLOW_UPS_OPEN, guard.FOLLOW_UPS_CLOSE}
    return "\n".join(l for l in body.split("\n") if l not in markers and not re.fullmatch(r"<!-- factory-pr: v1 [a-z]+ -->", l)
                     and not re.fullmatch(r"<!-- factory-brief: \{[^<>\n]*\} -->", l))



class FitPost(unittest.TestCase):
    def test_a_comment_that_fits_is_left_alone(self):
        self.assertEqual(guard.fit_post("**Hi**\n\n<sub>run</sub>\n", "x"), "**Hi**\n\n<sub>run</sub>\n")

    def test_one_that_doesnt_is_cut_closed_and_says_so(self):
        body = "\n".join(["**Stopped.**", "", "<details><summary>Notes</summary>", "", "```"] + ["é" * 60] * 900
                         + ["```", "", "</details>", "", "<sub>factory plan · [run](u)</sub>"]) + "\n"
        cut = guard.fit_post(body, "All of it is in the plan-result artifact.")
        self.assertLessEqual(len(cut.encode()), guard.POST_LIMIT)
        self.assertTrue(cut.startswith("**Stopped.**\n"))
        self.assertTrue(cut.endswith("<sub>factory plan · [run](u)</sub>\n"))
        self.assertEqual((cut.count("<details>"), cut.count("```") % 2), (cut.count("</details>"), 0))
        self.assertRegex(cut, r"\*\*Cut to fit GitHub's limit:\*\* [0-9]+ more lines are left out\. All of it is in")


class ResultSize(unittest.TestCase):
    """Each stage's result passes through one environment variable, which takes 131,071 bytes: a longer one never started
    the step that reads it."""

    def most(self, s):
        if "enum" in s:
            return max(len(str(e)) for e in s["enum"]) + 2
        kind = s["type"][0] if isinstance(s.get("type"), list) else s.get("type")
        if kind == "string":
            return s["maxLength"] + 2
        if kind == "array":
            return s["maxItems"] * (self.most(s["items"]) + 1) + 2
        if kind == "object":
            return sum(len(k) + 4 + self.most(v) for k, v in s.get("properties", {}).items()) + 2
        return 8

    def test_no_schema_lets_a_result_pass_the_limit(self):
        for path in sorted(FACTORY.glob("*.schema.json")):
            with self.subTest(path.name):
                self.assertLess(self.most(json.loads(path.read_text())), 131_071)


class LeftoversNotice(unittest.TestCase):
    """Files the agent left in the checkout without committing them (agent_job.sh bundle's leftovers): they never stop
    a result (CD, 2026-12-21), and the post says what wasn't published and where it's kept."""

    def test_a_failed_upload_never_reads_as_kept(self):
        raw = json.dumps({"n": 1, "paths": ["a.txt"], "kept": 1})
        self.assertIn("in this run's leftovers artifact for 7 days", guard.leftovers_notice(raw, "success"))
        said = guard.leftovers_notice(raw, "failure")
        self.assertIn("Their upload failed, so nothing keeps them.", said)
        self.assertNotIn("artifact for 7 days", said)

    def test_a_questions_uncommitted_edits_are_said(self):
        only = guard.leftovers_notice(json.dumps({"n": 0, "paths": [], "kept": 0, "edits": ["api/a.py", "api/b.py"]}))
        self.assertTrue(only.startswith("**Lost:** the agent had changed "))
        self.assertIn("api/a.py", only)
        self.assertNotIn("Not published", only)
        both = guard.leftovers_notice(json.dumps({"n": 1, "paths": ["a.txt"], "kept": 1, "edits": ["api/a.py"]}))
        self.assertIn("**Not published:**", both)
        self.assertIn("\n\n**Lost:**", both)
        for bad in ({"n": 0, "paths": [], "kept": 0}, {"n": 0, "paths": [], "kept": 0, "edits": [1]}):
            self.assertEqual(guard.leftovers_notice(json.dumps(bad)), guard.LEFTOVERS_UNREADABLE)

    def test_none(self):
        self.assertEqual(guard.leftovers_notice(""), "")
        self.assertEqual(guard.leftovers_notice("  "), "")

    def test_named_and_kept(self):
        line = guard.leftovers_notice(json.dumps({"n": 1, "paths": ["scripts/.probe"], "kept": 1}))
        self.assertEqual(line, "**Not published:** the agent left 1 file in the checkout it never committed: "
                               "`scripts/.probe`. They're in this run's leftovers artifact for 7 days. If one was meant "
                               "to be part of the work, add it in a revision.")

    def test_many_some_not_kept(self):
        paths = [f"out/f{i}.txt" for i in range(50)]
        line = guard.leftovers_notice(json.dumps({"n": 75, "paths": paths, "kept": 60}))
        self.assertIn("the agent left 75 files", line)
        self.assertIn("`out/f9.txt`, and 65 more.", line)
        self.assertNotIn("out/f10.txt", line)
        self.assertIn("keeps 60 of them for 7 days", line)

    def test_an_agent_chosen_name_is_neutralized(self):
        line = guard.leftovers_notice(json.dumps({"n": 1, "paths": ["@octocat fixes #12 `x` <!--"], "kept": 0}))
        for bad in ("@octocat", "#12", "`x`", "<!--"):
            self.assertNotIn(bad, line)

    def test_unreadable(self):
        for raw in ("{nope", "[1]", json.dumps({"n": 0, "paths": [], "kept": 0}),
                    json.dumps({"n": 1, "paths": [""], "kept": 0}), json.dumps({"n": 1, "paths": ["a"], "kept": 2}),
                    json.dumps({"n": True, "paths": ["a"], "kept": 0})):
            with self.subTest(raw=raw):
                self.assertEqual(guard.leftovers_notice(raw), guard.LEFTOVERS_UNREADABLE)

    def test_it_joins_the_notes_that_always_stay(self):
        with mock.patch.dict(os.environ, {"MCP_SOFT": "", "LEFTOVERS": json.dumps({"n": 1, "paths": ["a"], "kept": 1})}):
            options = guard.note_options("plan", "", "")
        self.assertTrue(all(o.startswith("**Not published:**") for o in options), options)


class SoftNotice(unittest.TestCase):
    """An optional MCP service the run went without: the guards print a line built from validated names and fixed
    phrases, in every PR body and comment, so the agent can't claim it checked what it never had."""

    def test_empty_means_nothing_was_missing(self):
        self.assertEqual(guard.soft_notice(""), "")
        self.assertEqual(guard.soft_notice(None), "")
        self.assertEqual(guard.soft_notice("  \n"), "")

    def test_each_failure_type_has_its_own_wording(self):
        down = guard.soft_notice("sentry:not-connected")
        self.assertIn("`sentry` wasn't connected, so the agent had no data from it", down)
        self.assertNotIn("didn't offer", down)
        renamed = guard.soft_notice("sentry:tool-missing=find_issues")
        self.assertIn("`sentry` connected but didn't offer `find_issues`; any other tools listed for it were available", renamed)
        self.assertNotIn("had no data from it", renamed)
        self.assertNotIn("wasn't connected", renamed)
        both = guard.soft_notice("a:not-connected,b-c:tool-missing=x+y_1")
        self.assertIn("`a` wasn't connected", both)
        self.assertIn("`b-c` connected but didn't offer `x`, `y_1`", both)
        self.assertIn("nothing the agent says about what they hold was checked by the run", both)

    def test_a_value_that_does_not_parse_is_a_fixed_line_never_text_from_it(self):
        for raw in ["sentry", "sentry:down", "Sentry:not-connected", "x\n::error::y", "a:not-connected,",
                    "<!-- x -->:not-connected", "+3", "a:not-connected,+3", "a" * 40 + ":not-connected",
                    "a:tool-missing", "a:tool-missing=", "a:tool-missing=x+", "a:not-connected=x", "a:tool-missing=1x"]:
            line = guard.soft_notice(raw)
            self.assertEqual(line, guard.SOFT_UNREADABLE, raw)
            self.assertNotIn("::error", line)

    def test_union_keeps_well_formed_pairs_once(self):
        self.assertEqual(guard.soft_union("", None, "a:not-connected"), "a:not-connected")
        self.assertEqual(guard.soft_union("a:not-connected", "b:tool-missing=t,a:not-connected"),
                         "a:not-connected,b:tool-missing=t")
        # A value that doesn't parse is never dropped silently: the result is the sentinel the notice words as its fixed
        # line, and it stays so through later unions. A long one is capped.
        for junk in ("junk,a:not-connected", 7, ["a:not-connected"], "x\n::error::y"):
            self.assertEqual(guard.soft_union(junk, "b:not-connected"), guard.SOFT_BAD, repr(junk))
        self.assertEqual(guard.soft_union(guard.soft_union("junk"), "b:not-connected"), guard.SOFT_BAD)
        self.assertEqual(guard.soft_notice(guard.SOFT_BAD), guard.SOFT_UNREADABLE)
        many = ",".join(f"s{n}:not-connected" for n in range(12))
        self.assertEqual(guard.soft_union(many).count(":"), guard.SOFT_CAP)

    def test_the_command_a_report_job_runs(self):
        run = lambda soft: subprocess.run([sys.executable, "-I", str(FACTORY / "implement_guard.py"), "soft-notice"],
                                          capture_output=True, text=True, env={**os.environ, "MCP_SOFT": soft})
        out = run("sentry:not-connected")
        self.assertEqual(out.returncode, 0)
        self.assertTrue(out.stdout.startswith("\n**Optional services missing from this run:**"), out.stdout)
        self.assertEqual(run("").stdout, "")
        self.assertEqual(run("garbage").stdout, "\n" + guard.SOFT_UNREADABLE + "\n")

    def test_it_leads_a_pr_body_and_a_revision_comment(self):
        notice = guard.soft_notice("sentry:not-connected")
        r = Result()
        for stage in ("implement", "execute"):
            body = guard.pr_body(r.ok(), "7", "https://r", ["a"], stage, lambda p: True, notes=notice)
            self.assertIn(notice + "\n", body)
        body = guard.pr_body(r.plan(), "7", "https://r", ["a"], "plan", lambda p: True, notes=notice,
                             document="## The problem\n\nThe plan's own words.\n")
        self.assertIn(notice + "\n", body)
        self.assertLess(body.index(notice), body.index("## The problem"))
        self.assertNotIn("Optional services missing", guard.pr_body(r.ok(), "7", "https://r", ["a"], "implement", 
                                                                   lambda p: True))
        comment = guard.revise_comment(Revise().ok(), 1, 3, "https://r", ["a"], notes=notice)
        self.assertIn(notice, comment)
        self.assertNotIn("Optional services missing", guard.revise_comment(Revise().ok(), 1, 3, "https://r", ["a"]))


class AddedLines(unittest.TestCase):
    """The patch parser follows hunk headers' counts: only inside a hunk is a line an added one."""

    PATCH = ("diff --git a/x.py b/x.py\nindex 1..2 100644\n--- a/x.py\n+++ b/x.py\n@@ -1,2 +1,3 @@\n"
             "-old\n+new\n+++bob@corp.io\n+@@ -9 +9 @@\n"
             "diff --git a/y.py b/y.py\n--- /dev/null\n+++ b/y.py\n@@ -0,0 +1 @@\n+++ b/evil.py\n")

    def test_a_line_starting_with_plus_plus_is_an_added_line(self):
        self.assertEqual(list(guard.added_lines(self.PATCH)), [
            ("x.py", 1, "new"), ("x.py", 2, "++bob@corp.io"), ("x.py", 3, "@@ -9 +9 @@"), ("y.py", 1, "++ b/evil.py")])

    def test_the_credential_scan_sees_such_a_line(self):
        # The old test skipped any added line that began with `+++`, so "++" + a token was never looked at.
        patch = "--- a/x\n+++ b/x\n@@ -0,0 +1 @@\n+++" + "ghp_" + "a" * 30 + "\n"
        self.assertTrue(any(guard.TOKEN.search(t) for _, _, t in guard.added_lines(patch)))

    def test_context_lines_and_no_newline_markers_count_right(self):
        patch = "+++ b/z\n@@ -1,3 +1,3 @@\n a\n-b\n+c\n\\ No newline at end of file\n d\n+++ b/after\n"
        self.assertEqual(list(guard.added_lines(patch)), [("z", 2, "c")])


class EmailNote(unittest.TestCase):
    """The warn-only note for email-shaped text in an execution run's added lines (CD's user-data rule, 2026-12-06)."""

    def test_what_is_flagged(self):
        for text in ["bob@corp.io", "ask bob.smith+tag@mail.corp.io now", "<a@b.co>", "A@B.COM", "x@evilexample.com",
                     "x@example.com.evil.io", "me@x2.com", "me@2xl.io", "x@notexample.org", "a" * 70 + "@corp.io", "ssh git@github.com/o/r",
                     "see https://host.io/x?mail=a@corp.io"]:
            self.assertTrue(guard.has_email(text), text)

    def test_what_is_skipped(self):
        for text in ["icon@2x.png", "logo@3x.webp", "img@1.5x.svg", "", "no at sign", "user@example.com", "U@EXAMPLE.ORG", "u@a.b.example.net", "u@h.example",
                     "u@h.TEST", "u@h.invalid", "u@h.localhost", "u@localhost", "7+x@users.noreply.github.com",
                     "noreply@anthropic.com", "noreply@github.com", "svc@proj.iam.gserviceaccount.com",
                     "svc@x.gserviceaccount.com", "pkg@1.2.3", "@types/node", "a@b", "git clone git@github.com:o/r.git",
                     "https://user@host.io/x", "https://user:pw@host.io", "postgres://u:p@db.corp.io:5432/x"]:
            self.assertFalse(guard.has_email(text), text)

    def test_no_input_is_slow(self):
        import time
        for line in ["a" * 500_000, "a." * 250_000, "a@" * 250_000, "@" * 500_000, "a@" + "b." * 250_000, "a-" * 250_000,
                     "x@" + "a" * 500_000 + ".com", "a@b." * 125_000, "@a.b" * 100_000, "://" * 100_000 + "@"]:
            start = time.monotonic()
            guard.has_email(line)
            self.assertLess(time.monotonic() - start, 2, line[:20])

    def test_the_note_names_places_and_never_the_address(self):
        note = guard.email_notice([("src/a.py", 2), ("docs/b.md", 14)])
        self.assertEqual(note, "**Email-shaped text was added in:** `src/a.py` line 2, `docs/b.md` line 14. Line numbers "
                               "are where a commit added the line; a later commit may have moved it. Check it isn't real "
                               "user data (the factory only flags it).")
        self.assertEqual(guard.email_notice([]), "")

    def test_at_most_five_places(self):
        note = guard.email_notice([(f"f{n}.py", n) for n in range(1, 9)])
        self.assertIn("`f5.py` line 5, and 3 more.", note)
        self.assertNotIn("f6.py", note)

    def test_a_file_name_that_looks_like_an_address_is_not_printed(self):
        note = guard.email_notice([("ann@corp.io.txt", 1), ("a b.py", 2)])
        self.assertIn("a file whose name looks like an email address line 1", note)
        self.assertNotIn("ann", note)
        self.assertNotIn("corp.io", note)


class Limits(unittest.TestCase):
    """The publish limits in each stage's prompt (CD, 2026-12-23): a run finished 649 KB of patches against a limit of
    550 KB no prompt mentioned. They're the guard's own values, so the two can't differ."""

    STAGES = guard.CODE_STAGES + guard.DOC_STAGES + ("revise", "revise-doc")

    def test_the_line_says_the_guards_values(self):
        with mock.patch.multiple(guard, MAX_COMMITS=3, MAX_FILES=7, MAX_DIFF_BYTES=1234567, MAX_BLOB_BYTES=7654):
            for stage in self.STAGES:
                line = guard.limits(stage)
                for value in ("3 commits", "7 changed files", "1,234,567 bytes", "7,654 bytes"):
                    self.assertIn(value, line, stage)
        for stage in guard.CODE_STAGES:
            target = guard.WORD_TARGET[stage]
            self.assertIn(f"past {target * guard.WORD_LIMIT_FACTOR} words above its dropdown (aim for {target})",
                          guard.limits(stage))
        # A document is refused for no length, and the planning skills give its target.
        for stage in guard.DOC_STAGES + ("revise", "revise-doc"):
            self.assertNotIn("dropdown", guard.limits(stage))

    def test_what_to_do_when_the_work_will_not_fit(self):
        for stage in self.STAGES:
            # A planning run goes on from the same base after a question, so stopping doesn't help it.
            self.assertEqual("stop as at the time limit" in guard.limits(stage), stage not in guard.DOC_STAGES, stage)
            self.assertEqual("stopping makes no room" in guard.limits(stage), stage in guard.DOC_STAGES, stage)

    def test_only_a_revision_is_told_how_to_merge(self):
        for stage in self.STAGES:
            revision = stage in ("revise", "revise-doc")
            self.assertEqual("/opt/factory/merge-default" in guard.limits(stage), revision, stage)
            self.assertEqual("A merge commit is refused too" in guard.limits(stage), not revision, stage)

    def test_it_goes_through_a_shell_string_as_one_line(self):
        for stage in self.STAGES:
            self.assertNotRegex(guard.limits(stage), r"[\n\"`$\\]")

    def test_the_command(self):
        command = lambda *args: subprocess.run(  # noqa: E731
            [sys.executable, "-I", str(FACTORY / "implement_guard.py"), "limits", *args], capture_output=True, text=True)
        self.assertEqual(command("execute").stdout, guard.limits("execute") + "\n")
        for args in ((), ("triage",)):
            r = command(*args)
            self.assertEqual((r.returncode, r.stdout), (1, ""), args)

    def test_every_prompt_that_publishes_carries_them(self):
        import render
        rendered = render.render_all(FACTORY, FACTORY / "templates")
        for name, asked, carried in (
                ("factory-implement.yml", 'limits "$([ -n "$PLAN" ] && echo execute || echo implement)")', 1),
                ("factory-plan.yml", 'limits "$STAGE")', 1),
                ("factory-revise.yml", "limits revise)", 2),            # a revision; a resolve or a CI fix
                ("factory-revise-doc.yml", "limits revise-doc)", 2)):   # a revision; a resolve
            text = rendered[name]
            self.assertEqual(text.count(asked), 1, name)
            # Read into a variable first, so a failure stops the step instead of leaving them out.
            self.assertRegex(text, r"\n +limits=\$\(python3 -I [^\n]*implement_guard\.py\"? " + re.escape(asked) + r"\n", name)
            budgets = [line for line in text.split("\n") if "Time budget: this run is stopped after $AGENT_MINUTES" in line]
            self.assertEqual(len(budgets), carried, name)
            for line in budgets:
                self.assertTrue(line.endswith(' $limits"'), f"{name}: {line[-80:]}")


class UserDataPrompt(unittest.TestCase):
    """CD's user-data rule (2026-12-06) is one file the prompts read, as the tools.args files are read. The file is the
    project's (a seed): its own words, or empty to turn the rule off. Missing, every prompt step fails, so this fails."""

    def setUp(self):
        import render
        self.rendered = render.render_all(FACTORY, FACTORY / "templates")
        self.rule = (FACTORY / "user-data.txt").read_text()

    def test_the_text_says_the_rule(self):
        if not self.rule.strip():
            self.skipTest("this project turned the user-data rule off (an empty user-data.txt)")
        if not self.rule.startswith("User data rule:"):
            self.skipTest("this project words the user-data rule its own way")
        self.assertEqual(self.rule.count("\n"), 1)  # one line: it goes through `tr` into an env file
        for phrase in ("emails", "names", "account fields", "commit", "test fixture", "evidence", "PR brief", "synthetic",
                       "example.com"):
            self.assertIn(phrase, self.rule)

    def test_implement_and_revise_read_the_file_and_do_not_repeat_it(self):
        implement, revise = self.rendered["factory-implement.yml"], self.rendered["factory-revise.yml"]
        self.assertIn("userdata=$(tr '\\n' ' ' < .github/factory/user-data.txt)", implement)
        prompts = re.findall(r'echo "FACTORY_PROMPT=/(?:\$skill|sdlc-implement)[^\n]*', implement)
        self.assertEqual(len(prompts), 2)
        for prompt in prompts:
            self.assertIn("$userdata $budget", prompt)
        self.assertIn("userdata=$(tr '\\n' ' ' < .github/factory/user-data.txt)\n          echo \"FACTORY_USER_DATA=$userdata\"", revise)
        # The browser route's note, empty when the route is off, comes last (browser.py).
        self.assertIn("${{ env.FACTORY_USER_DATA }} ${{ env.FACTORY_BUDGET }}${{ env.FACTORY_EXTERNAL_NOTE }}"
                      "${{ env.FACTORY_BROWSER_NOTE }}\"", revise)
        self.assertIn("prompt: \"/sdlc-revise ${{ env.FACTORY_REVISE_CONTEXT }} ", revise)
        for name, text in self.rendered.items():
            self.assertNotIn("User data rule", text, name)
            if self.rule.strip():
                self.assertNotIn(self.rule.split(",")[0], text, name)

    def test_planning_prompts_carry_the_rule_too(self):
        plan, revise_doc = self.rendered["factory-plan.yml"], self.rendered["factory-revise-doc.yml"]
        read = "userdata=$(tr '\\n' ' ' < .github/factory/user-data.txt)"
        for name, text in (("factory-plan.yml", plan), ("factory-revise-doc.yml", revise_doc)):
            self.assertEqual(text.count(read), 1, name)
        # Plan, spec and the full-plan restart share one printf, so every mode's prompt carries it, after its rules for
        # what the stage may commit.
        self.assertIn('"$hygiene" "$userdata" "$knowledge"', plan)
        self.assertLess(plan.index(read), plan.index('"$hygiene" "$userdata"'))
        # The revise-doc prompt opens with the skill, so the rule follows its first line.
        self.assertRegex(revise_doc, r'echo "/\$SKILL Headless[^\n]*\n\s+echo "\$userdata"')
        self.assertLess(revise_doc.index(read), revise_doc.index('echo "$userdata"'))

    READ = "userdata=$(tr '\\n' ' ' < .github/factory/user-data.txt)"

    def test_every_read_is_the_one_line_an_emptied_file_turns_off(self):
        # A project turns the rule off by emptying user-data.txt (CD, 2026-12-16): every prompt reads it with this one
        # line, so an empty or whitespace-only file leaves nothing in the prompt, and a missing one fails the step.
        reads = 0
        for name, text in self.rendered.items():
            for line in text.split("\n"):
                if "user-data.txt" in line and not line.strip().startswith("#"):
                    self.assertEqual(line.strip(), self.READ, name)
                    reads += 1
        self.assertEqual(reads, 5)  # implement, reproduce, revise, plan, revise-doc
        with tempfile.TemporaryDirectory() as d:
            (pathlib.Path(d) / ".github/factory").mkdir(parents=True)
            script = f"set -euo pipefail; {self.READ}; printf '%s' \"$userdata\""
            for content, want in (("", ""), (" \n\n", ""), ("Keep user data out.\n", "Keep user data out.")):
                (pathlib.Path(d) / ".github/factory/user-data.txt").write_text(content)
                out = subprocess.run(["bash", "-c", script], cwd=d, capture_output=True, text=True)
                self.assertEqual((out.returncode, out.stdout.strip()), (0, want), repr(content))
            (pathlib.Path(d) / ".github/factory/user-data.txt").unlink()
            self.assertNotEqual(subprocess.run(["bash", "-c", script], cwd=d, capture_output=True).returncode, 0)

    def test_reproduce_carries_the_rule(self):
        implement = self.rendered["factory-implement.yml"]
        prompt = re.search(r'echo "FACTORY_PROMPT=/sdlc-reproduce[^\n]*', implement).group(0)
        self.assertIn("$userdata Time budget", prompt)
        self.assertLess(implement.index("userdata=$(tr", implement.index("sdlc-reproduce") - 400), implement.index(prompt))


class Result(unittest.TestCase):
    def ok(self, **kw):
        r = {"status": "done", "reason": "", "title": "fix(api): x", "brief": brief(),
             "questions": [], "findings": [], "deferred": [], "outbound": [], "add_ons": [], "follow_ups": [],
             "orchestrator": {"self_edits": 0, "review_rounds": 1, "agents": ["fullstack-engineer"]}}
        r.update(kw)
        return r

    def plan(self, **kw):
        r = self.ok(status="awaiting-approval", deliverable="D15", document="docs/current_work/sdlc-lite/d15_x_plan.md")
        del r["brief"], r["add_ons"], r["follow_ups"]
        r["orchestrator"] = dict(r["orchestrator"], facts="mean 4.2; lowest 3.8 (phase 2)")
        r.update(kw)
        return r

    def body(self, result, stage="implement", paths=("a",), exists=lambda p: True):
        return guard.pr_body(result, "7", "https://r", list(paths), stage, exists)

    def test_accepts(self):
        guard.check_result(self.ok())
        guard.check_result(self.ok(), "execute")
        guard.check_result(self.ok(status="escalated", findings=[
            {"severity": "major", "location": "a.py:1", "summary": "Decision for CD: x"}]))
        unfinished = self.ok(status="unfinished", reason="The export is left")
        guard.check_result(unfinished, "execute")
        self.assertIn("**Unfinished:** the run stopped before it finished, with this left: The export is left ",
                      self.body(unfinished))

    def test_refuses(self):
        for kw in [{"status": "failed"}, {"title": ""}, {"title": "a\nb"},
                   {"brief": brief(problem="see github_pat_11 here")},
                   {"brief": brief(verification=[check(note="ghp_" + "a" * 30)])},
                   {"status": "escalated"}, {"status": "unfinished", "reason": " "}, {"questions": ["q"]},
                   {"orchestrator": {"self_edits": 0, "review_rounds": 1, "agents": ["sk-ant-api03-x"]}},
                   {"findings": [{"severity": "critical", "location": "a", "summary": "b"}]}]:
            with self.assertRaises(guard.Refused, msg=json.dumps(kw)):
                guard.check_result(self.ok(**kw))

    def test_a_question_after_committed_work_publishes(self):
        # CD, 2026-12-22: the commits of a needs-input stop are published so CD's answer carries them on.
        q = [{"found": "", "ask": "Which export?", "why": "", "options": []}]
        asked = self.ok(status="needs-input", reason="Phase 3 needs your call", questions=q)
        for stage in ("implement", "execute"):
            guard.check_result(asked, stage)
        self.assertIn("**Waiting on your answer:** the run stopped to ask you something, on the issue. This PR holds the "
                      "work so far, and your answer there carries it on from here. Phase 3 needs your call", self.body(asked))
        # It needs a question, a title and a full brief, as any code PR does; a document stage never publishes one.
        for bad in (dict(asked, questions=[]), dict(asked, title=""), dict(asked, brief=brief(summary=""))):
            with self.assertRaises(guard.Refused):
                guard.check_result(bad)
        with self.assertRaises(guard.Refused):
            guard.check_result(dict(self.plan(status="needs-input"), questions=q), "plan")
        # Questions still belong to a needs-input stop alone.
        with self.assertRaises(guard.Refused):
            guard.check_result(self.ok(questions=q))

    def test_gate_stop(self):
        stop = self.ok(status="awaiting-approval", gate="G1")
        guard.check_result(stop, "execute")
        body = self.body(stop, "execute")
        self.assertIn("Stopped before production gate G1", body)
        for result, stage in [(stop, "implement"), (self.ok(status="awaiting-approval", gate=""), "execute"),
                              (self.ok(status="awaiting-approval", gate="G0"), "execute"),
                              (self.ok(status="awaiting-approval", gate="G1\n"), "execute"),
                              (self.ok(gate="G1"), "execute"),
                              (self.ok(status="awaiting-approval", gate="G1", findings=[
                                  {"severity": "major", "location": "a", "summary": "b"}]), "execute")]:
            with self.assertRaises(guard.Refused, msg=f"{stage} {result['status']} {result.get('gate')}"):
                guard.check_result(result, stage)

    def test_plan_gates(self):
        catalog = FIXTURE_CATALOG
        plan = ("### Phase 1: Code\n\n### Gate G1: Deploy\n\n```gate-ops\n"
                '{"steps": [{"op": "health"}, {"id": "deploy", "op": "deploy", "with": {"sha": "${head}"}}],'
                ' "rollback": [{"op": "rollback-deploy", "with": {"sha": "${steps.deploy.previous_sha}"}}]}\n```\n\n'
                "### Gate G2: Look at the dashboard\n\n### Phase 2: Records\n")
        lines = guard.plan_gate_lines(plan, catalog)
        self.assertEqual(len(lines), 2)
        self.assertIn("`deploy`", lines[0])
        self.assertIn("**By hand, not by the runner:** the factory stops here until its steps are done", lines[1])
        self.assertEqual(guard.plan_gate_lines("### Phase 1: Code\n", catalog), [])
        with self.assertRaisesRegex(guard.Refused, "production gates"):
            guard.plan_gate_lines(plan.replace('"op": "health"', '"op": "rm-rf"'), catalog)
        body = guard.pr_body(self.plan(), "7", "https://r", ["a"], "plan", lambda p: True, plan_gates=lines,
                             document=guard.published_document(PLAN_DOC, "plan"))
        self.assertIn("This plan touches production", body)
        self.assertLess(body.index("This plan touches production"), body.index("## The problem"))

    def test_a_plan_that_releases(self):
        plan = "### Phase 1: Code\n\n### Release\n\n**Why:** users need the new endpoint.\n\n### Phase 2: Records\n"
        self.assertEqual(guard.release_line(plan, "release/production"),
                         ("release/production", "users need the new endpoint."))
        self.assertIsNone(guard.release_line("### Phase 1: Code\n", "release/production"))
        # Without a release branch, production steps are gates.
        with self.assertRaisesRegex(guard.Refused, "release branch"):
            guard.release_line(plan, "")
        with self.assertRaisesRegex(guard.Refused, "Why"):
            guard.release_line("### Release\n\nsoon\n", "release/production")
        release = ("release/production", "users need the new endpoint.")
        body = guard.pr_body(self.plan(), "7", "https://r", ["a"], "plan", lambda p: True, release=release,
                             document=guard.published_document(PLAN_DOC, "plan"))
        self.assertIn("**This plan releases.**", body)
        self.assertNotIn("<!-- factory-release v1 -->", body)
        # The execution PR carries the marker factory-advance looks for.
        body = guard.pr_body(self.ok(), "7", "https://r", ["a"], "execute", lambda p: True, release=release)
        self.assertIn("<!-- factory-release v1 -->", body.splitlines())
        self.assertIn("**Merging this releases.**", body)
        self.assertNotIn("<!-- factory-release v1 -->", guard.pr_body(self.ok(), "7", "https://r", ["a"], "execute",
                                                                       lambda p: True))

    def test_no_production_tier_means_no_gates(self):
        """Without an operations catalog (the project has no production tier), a plan may have no gates: CD
        gates go through the production broker too."""
        plan = "### Phase 1: Code\n\n### Gate G1: Look at the dashboard\n\n### Phase 2: Records\n"
        with self.assertRaisesRegex(guard.Refused, "no production tier"):
            guard.plan_gate_lines(plan, None)
        self.assertEqual(guard.plan_gate_lines("### Phase 1: Code\n\n### Phase 2: More\n", None), [])

    # The parts as the split record below lists them.
    PARTS = [{"part": "D34a", "name": "Interval table", "tier": "lite", "depends_on": [], "spec": "",
              "scope": "One canonical interval table."},
             {"part": "D34b", "name": "Point-in-time join", "tier": "full", "depends_on": ["D34a"],
              "spec": "docs/current_work/specs/d34_big_thing_spec.md", "scope": "Make the join point-in-time."}]

    def split(self, **kw):
        r = self.plan(status="split", deliverable="D34", document="docs/current_work/planning/d34_big_thing_split.md")
        r.update(kw)
        return r

    SPLIT_DOC = """# D34 Split

| Part | Name | Tier | Depends on | Spec | Scope |
|------|------|------|------------|------|-------|
| D34a | Interval table | lite | — | — | One canonical interval table. |
| D34b | Point-in-time join | full | D34a | `docs/current_work/specs/d34_big_thing_spec.md` | Make the join point-in-time. |
"""
    CATALOG = """**Next ID:** D35

| ID | Name | Status | Depends on | Spec | Plan | Result |
|----|------|--------|------------|------|------|--------|
| [D34](https://x/34) | Big thing | Draft | D34a, D34b | — | — | — |
| D34a | Interval table | Draft | — | — | — | — |
| D34b | Point-in-time join | Draft | D34a | — | — | — |
"""

    def test_split_stage(self):
        guard.check_result(self.split(), "split")
        for kw in [{"status": "awaiting-approval"}, {"document": "docs/current_work/planning/d34_big_thing_plan.md"},
                   {"document": "docs/current_work/planning/d35_other_split.md"},
                   {"deliverable": "D34a", "document": "docs/current_work/planning/d34a_x_split.md"}]:
            with self.assertRaises(guard.Refused, msg=json.dumps(kw)):
                guard.check_result(self.split(**kw), "split")
        with self.assertRaises(guard.Refused):
            guard.check_result(self.split(), "plan")  # only the split stage publishes a split
        body = guard.pr_body(self.split(), "7", "https://r", ["a"], "split", lambda p: True, parts=self.PARTS,
                             document=guard.published_document(self.SPLIT_DOC, "split"))
        self.assertIn("splits into 2 parts", body)
        # The split record itself, below its title: the table CD approves is the one merging registers.
        self.assertIn("| D34b | Point-in-time join | full | D34a |", body)
        self.assertNotIn("# D34 Split", body)
        self.assertIn("Refs #7", body)

    def test_split_docs(self):
        files = {"docs/current_work/planning/d34_big_thing_split.md": self.SPLIT_DOC, "docs/_index.md": self.CATALOG}
        self.assertEqual(guard.check_split_docs(self.split(), files.__getitem__, lambda p: True), self.PARTS)
        with self.assertRaises(guard.Refused):
            guard.check_split_docs(self.split(), files.__getitem__, lambda p: False)  # spec not approved
        bad = [("docs/_index.md", self.CATALOG.replace("| D34a, D34b |", "| D34a |")),       # parent misses a part
               ("docs/_index.md", self.CATALOG.replace("| Point-in-time join | Draft | D34a |", "| Point-in-time join | Draft | — |")),
               ("docs/_index.md", self.CATALOG.replace("| D34a | Interval table | Draft | — | — | — | — |\n", "")),
               ("docs/current_work/planning/d34_big_thing_split.md", self.SPLIT_DOC.replace("| full |", "| lite |")),
               # The table breaks the split rules: one part, out of order, a dependency on a later part, a token.
               ("docs/current_work/planning/d34_big_thing_split.md", self.SPLIT_DOC.split("| D34b")[0]),
               ("docs/current_work/planning/d34_big_thing_split.md",
                self.SPLIT_DOC.replace("| D34a | Interval", "| D34x | Interval")),
               ("docs/current_work/planning/d34_big_thing_split.md",
                self.SPLIT_DOC.replace("| lite | — |", "| lite | D34b |")),
               ("docs/current_work/planning/d34_big_thing_split.md",
                self.SPLIT_DOC.replace("One canonical interval table.", "key ghp_" + "a" * 30))]
        for path, text in bad:
            with self.assertRaises(guard.Refused, msg=path):
                guard.check_split_docs(self.split(), dict(files, **{path: text}).__getitem__, lambda p: True)
        with self.assertRaises(guard.Refused):
            guard.check_split_docs(self.split(), {}.__getitem__, lambda p: True)  # missing files refuse, not crash

    def test_plan_stage(self):
        guard.check_result(self.plan(), "plan")
        for kw in [{"status": "done"}, {"document": "api/x.py"}, {"document": "docs/../api/x.md"},
                   {"document": "docs/a`b.md"}, {"deliverable": "15"}, {"deliverable": ""}, {"deliverable": "D15\n"},
                   {"findings": [{"severity": "major", "location": "a", "summary": "b"}]},
                   # A plan run also marks the approved spec Ready: its PR publishes the plan, not the spec.
                   {"document": "docs/current_work/specs/d15_x_spec.md"}]:
            with self.assertRaises(guard.Refused, msg=json.dumps(kw)):
                guard.check_result(self.plan(**kw), "plan")
        with self.assertRaises(guard.Refused):
            guard.check_result(self.plan(), "implement")
        guard.check_result(self.plan(document="docs/current_work/specs/d15_x_spec.md"), "spec")
        body = guard.pr_body(self.plan(), "7", "https://r", ["a"], "plan", lambda p: True,
                             document=guard.published_document(PLAN_DOC, "plan"))
        self.assertIn("Refs #7", body)
        self.assertNotIn("Fixes #7", body)
        self.assertIn("**D15 plan, for your approval:**", body)
        self.assertIn("mean 4\\.2", body)

    def test_the_approval_brief_is_published_as_committed(self):
        published = guard.published_document(PLAN_DOC, "plan")
        # The template's guidance dropped, and the brief's headings one level up.
        self.assertTrue(published.startswith("## The problem\nBad filter values are ignored"), published[:80])
        self.assertIn("\n## What you're approving\n1. **Reject bad values**, rather than silent fallbacks.\n", published)
        self.assertIn("\n### a heading inside a fence stays as written\n", published)
        # Up to the next section, without the closing rule.
        self.assertTrue(published.endswith("listed at the end of this plan."), published[-80:])
        self.assertNotIn("Phase Dependencies", published)
        # No ref that would close an issue on merge, no mention, no marker.
        for text in ("#12", "@someone", "<!--"):
            self.assertNotIn(text, published)
        body = guard.pr_body(self.plan(), "7", "https://r", ["a"], "plan", lambda p: True, document=published)
        self.assertLess(body.index("**D15 plan, for your approval:**"), body.index("## The problem"))
        self.assertLess(body.index("Refs #7"), body.index("<details><summary>Agent record</summary>"))
        self.assertNotIn("<!--", without_writer_markers(body))

    def test_a_document_s_how_goes_in_the_dropdown_and_nothing_else_does(self):
        document = ("## The problem\nIt breaks.\n\n## How it works\nOne parser.\n\n### A detail\nMore.\n\n```\n## fenced\n```\n\n"
                    "## Rollout\nCD turns it on.\n\n## Learn the change\n- **Files:** `a.py`\n\n**Review:** 2 rounds.")
        top, how = guard.two_parts(document)
        # A section it doesn't know, after the how or not, stays where CD sees it; a heading in a fence isn't one.
        self.assertEqual(top, "## The problem\nIt breaks.\n\n## Rollout\nCD turns it on.")
        self.assertEqual([name for name, _ in how], ["How it works", "Learn the change"])
        self.assertIn("#### A detail", how[0][1])
        self.assertIn("## fenced", how[0][1])
        told = [{"when": "2026-12-14", "what": "CD asked for it."}, {"when": "2026-12-15", "what": "Review cut a phase."}]
        body = guard.pr_body(self.plan(what_happened=told, deferred=["Which name?"]), "7", "https://r", ["a"], "plan", 
                             lambda p: True, document=document)
        details = body.index("<details><summary>Details: what happened, why, how and when</summary>\n\n### What happened\n\n"
                             "- **2026\\-12\\-14:** CD asked for it\\.\n- **2026\\-12\\-15:** Review cut a phase\\.\n\n### How it works\n")
        self.assertLess(body.index("## Rollout"), details)
        # No What you're approving here, so the question goes at the end of the top, never below.
        self.assertLess(body.index("## Open questions"), details)
        self.assertLess(body.index("Refs #7"), details)
        self.assertLess(body.index("### Learn the change"), body.index("<details><summary>Agent record</summary>"))
        self.assertIn("- **Length:** 11 words above the dropdowns (target 350)", body)
        # A brief with no how, and a run from before the story had a field: no empty dropdown.
        self.assertNotIn(guard.DETAILS, guard.pr_body(self.plan(), "7", "https://r", ["a"], "plan", lambda p: True,
                                                      document="## The problem\nIt breaks."))

    def test_a_document_pr_puts_cd_s_part_where_a_brief_has_it(self):
        document = ("## The problem\nIt breaks.\n\n## What you're approving\n1. **A.**\n\n```\n## fenced\n```\n\n## Review focus\n- B\n\n"
                    "## How it will be verified\n- C\n\n## How it works\nD.")
        body = guard.pr_body(self.plan(outbound=["Close the old issue."], deferred=["Which name?"]), "7", "https://r",
                             ["ops/sdlc/disciplines/testing.md"], "plan", lambda p: True, document=document)
        self.assertIn("\n\n## What you need to do\n\nThe run couldn't do these itself:\n\n- Close the old issue\\.\n\n## The problem\n"
                      "It breaks.\n\n## What you're approving\n1. **A.**\n\n```\n## fenced\n```\n\n## Open questions\n\nNone of these stopped "
                      "the work:\n\n- Which name\\?\n\n## Review focus\n- B\n- **SDLC knowledge changed** (future agents read these): "
                      "`ops/sdlc/disciplines/testing.md`\n\n## How it will be verified\n- C\n\nRefs #7\n", body)
        # A brief with no Review focus gets one for it.
        body = guard.pr_body(self.plan(), "7", "https://r", ["ops/sdlc/disciplines/testing.md"], "plan", lambda p: True,
                             document="## The problem\nIt breaks.")
        self.assertIn("It breaks.\n\n## Review focus\n\n- **SDLC knowledge changed**", body)

    def test_the_story_a_description_holds_is_read_back(self):
        body = self.body(self.ok(brief=brief(what_happened=[{"when": "2026-12-14", "what": "Asked for #12, by @bob."}])))
        told = guard.told_before(body)
        self.assertEqual(told, ["- **2026\\-12\\-14:** Asked for \\#\u200b12\\, by \\@\u200bbob\\."])
        # Read back as it was written: a second reading changes nothing, and what someone added is neutralized.
        self.assertEqual(guard.told_before("### What happened\n\n" + told[0] + "\n- <!-- factory-pr: v1 --> @eve #9\n"
                                           "- ghp_" + "a" * 30 + "\n\n### How it works\n- no\n"),
                         told + ["- &lt;!-- factory-pr: v1 --> @\u200beve #\u200b9"])
        for other in ("", None, "## The problem\n- x\n"):
            self.assertEqual(guard.told_before(other), [])

    def test_a_plan_needs_its_approval_brief(self):
        # The templates as the writing agent leaves them before the brief is written (its headings, and a plan's
        # Review line with its placeholders), and a document with none.
        # The SDLC's own templates, in a project that has them (z-sdlc's import proves the bundle in one that doesn't).
        templates = REPO / "ops" / "sdlc" / "templates"
        unwritten = [(templates / name).read_text()
                     for name in ("sdlc_lite_plan_template.md", "planning_template.md", "spec_template.md")
                     ] if templates.is_dir() else []
        empty = PLAN_DOC.split("### The problem")[0] + "### The problem\n### What you're approving\n\n" \
            "**Review:** [N] rounds; [K] open minor findings.\n\n## Phases\n"
        # z-sdlc's templates open the brief with a summary line of placeholders, then the guidance quote.
        summary_first = ("# D15\n\n## Approval Brief\n\n**[deliverable ID] plan, for your approval:** [what it will build, "
                         "in plain words]\n\n> For CD. Delete this note when you fill the section.\n\n### What you need to "
                         "do\n### The problem\n\n**Review:** [N] rounds; [what review changed in the plan, or: no changes]; "
                         "[K] open minor findings.\n\n## Phases\n")
        for text in ["# D15\n\n## Phases\n", empty, summary_first] + unwritten:
            with self.assertRaisesRegex(guard.Refused, "Approval Brief is missing or empty", msg=text[:60]):
                guard.published_document(text, "plan")
        with self.assertRaisesRegex(guard.Refused, "credential"):
            guard.published_document(PLAN_DOC.replace("the parsers", "ghp_" + "a" * 30), "plan")

    def test_an_escalated_plan_publishes_its_brief_below_the_open_findings(self):
        # The skills write the brief before they stop at the review cap, so CD reads the plan's brief and the open
        # findings together (CD, 2026-12-14).
        result = self.plan(status="escalated",
                           findings=[{"severity": "major", "location": "Phase 2", "summary": "No rollback"}])
        guard.check_result(result, "plan")
        body = guard.pr_body(result, "7", "https://r", ["a"], "plan", lambda p: True,
                             document=guard.published_document(PLAN_DOC, "plan"))
        self.assertLess(body.index("**Escalated: findings are open for you to decide:**"),
                        body.index("- **Open major finding** at Phase 2: No rollback"))
        self.assertLess(body.index("- **Open major finding** at Phase 2: No rollback"),
                        body.index("\n## The problem\nBad filter values are ignored"))
        self.assertNotIn("No Approval Brief", body)

    def test_brief_needs_its_sections(self):
        for kw in [{"summary": " "}, {"problem": " "}, {"decisions": []}, {"decisions": [{"choice": "", "rejected": ""}]},
                   {"scope": {"tackled": [], "not_tackled": [], "deferred": []}},
                   {"risk": {"tier": "", "why": "w", "items": [], "undo": "u"}},
                   {"risk": {"tier": "low", "why": "w", "items": [], "undo": ""}},
                   {"review_focus": []}, {"verification": []}, {"verification": [check(what=" ")]},
                   {"how_it_works": ""}, {"files": []},
                   {"scope_integrity": ""}]:
            with self.assertRaisesRegex(guard.Refused, "empty", msg=json.dumps(kw)):
                guard.check_result(self.ok(brief=brief(**kw)))
        # Lists that can be empty don't force invention.
        guard.check_result(self.ok(brief=brief(user_changes=[], under_the_hood=[], where_it_fits=[], concepts=[],
                                               deviations=[])))
        # A code decision needs a rejected alternative only where one was weighed.
        guard.check_result(self.ok(brief=brief(decisions=[{"choice": "Merge the fix.", "rejected": ""}])))

    def test_brief_paths_are_safe(self):
        for path in ["a/../b.py", "./a.py", "/etc/passwd", "a`b.py", "a/(b)`c.py", "a/b&#96;.py", "a<b>.md", " a.py",
                     "a.py ", "a  b.py", "a/ b.py", "a /b.py", "a\tb.py", "a.py\n", "a/b.py\n## x", "a//b.py", ""]:
            with self.assertRaisesRegex(guard.Refused, "path", msg=repr(path)):
                guard.check_result(self.ok(brief=brief(files=[{"path": path, "role": "r"}])))

    def test_brief_paths_projects_use_render_in_one_code_span(self):
        # A wiki page named with spaces or an ampersand, a Next.js route group and dynamic segment, an asset variant.
        paths = ["docs/wiki/Release Notes Draft.md", "docs/wiki/Billing & Invoices.md",
                 "web/src/app/(shop)/orders/[orderId]/page.tsx", "ios/Assets/icon~ipad@2x.png"]
        r = self.ok(brief=brief(files=[{"path": p, "role": "r"} for p in paths]))
        guard.check_result(r)
        body = self.body(r)
        for p in paths:
            line = next(line for line in body.split("\n") if line.startswith(f"- `{p}`"))
            self.assertEqual(line.count("`"), 2, line)

    def test_the_user_changes_heading_is_the_projects(self):
        body = guard.pr_body(self.ok(), "7", "https://r", ["a"], "implement", lambda p: True,
                             user_changes="What changes for people")
        self.assertIn("\n## What changes for people\n", body)
        self.assertNotIn("for users", body)

    def test_the_footer_says_how_to_ask_for_changes(self):
        for stage, result in (("implement", self.ok()), ("execute", self.ok()), ("plan", self.plan())):
            document = guard.published_document(PLAN_DOC, "plan") if stage == "plan" else None
            footer = guard.pr_body(result, "7", "https://r", ["a"], stage, lambda p: True,
                                   document=document).rstrip().split("\n")[-1]
            self.assertIn("submit a review that requests changes, or comment and add the `factory:revise` label",
                          footer, stage)
        # A split's PR isn't revised.
        footer = guard.pr_body(self.ok(), "7", "https://r", ["a"], "implement", lambda p: True,
                               revisable=False).rstrip().split("\n")[-1]
        self.assertEqual(footer, "<sub>Opened by the factory, which never merges. It doesn't revise this PR: push "
                                 "fixes yourself or close it.</sub>")

    def test_word_limit(self):
        # Inside every field cap, but far past the word budget.
        def w(chars):
            return ("a " * (chars // 2)).strip()
        b = brief(user_changes=[card(w(60), w(200), w(200))] * 4, review_focus=[w(200)] * 4,
                  verification=[check(w(160), "not-tested", w(240))] * 12,
                  decisions=[{"choice": w(200), "rejected": w(160)}] * 6)
        self.assertGreater(guard.brief_words(b), 2 * guard.WORD_TARGET["implement"])
        with self.assertRaisesRegex(guard.Refused, "words"):
            guard.check_result(self.ok(brief=b))
        # The dropdown has no limit: the record is complete, and never costs a run its PR.
        record = brief(what_happened=[{"when": "2026-12-14", "what": w(300)}] * 8, how_it_works=w(500),
                       under_the_hood=[card(w(60), w(200), w(200))] * 4, verification=[check(w(160), note=w(240))] * 12,
                       concepts=[{"term": w(60), "meaning": w(200)}] * 3, files=[{"path": "a.py", "role": w(160)}] * 6)
        self.assertLess(guard.brief_words(record), 100)
        guard.check_result(self.ok(brief=record))
        # Only prose counts: enum values, paths and module names don't.
        names = brief(files=[{"path": "a/b c/d e.py", "role": "r"}] * 6,
                      where_it_fits=[{"module": "x y z", "change": "same"}] * 5)
        self.assertEqual(guard.brief_words(names), guard.brief_words(brief(files=[{"path": "a.py", "role": "r"}] * 6)))
        self.assertEqual(guard.brief_words(brief(risk={"tier": "low", "why": "", "items": [], "undo": ""})),
                         guard.brief_words(brief(risk={"tier": "medium", "why": "", "items": [], "undo": ""})))

    def test_body_sections_in_order(self):
        common = ["## The problem", "## What changes for users", "## What you're approving", "## Scope", "## Risk",
                  "## Review focus"]
        learn = ["### How it works", "### Learn the change", "#### Files, in reading order", "#### Concepts"]
        under = card("A shared parser", "One parser per filter replaces each view's own checks.", "", "minor")
        for stage, result, extra, verified in [
                ("implement", self.ok(), ["## Scope integrity"], "## How it was verified"),
                ("execute", self.ok(), ["## Deviations from the approved plan", "## Scope integrity"], "## How it was verified"),
                ("execute", self.ok(brief=brief(under_the_hood=[under])),
                 ["### Under the hood", "## Deviations from the approved plan", "## Scope integrity"], "## How it was verified")]:
            body = self.body(result, stage)
            headings = [line for line in body.split("\n") if line.startswith("#")]
            # What CD approves from, then the record: `##` on top and `###` in the dropdown.
            expected = common[:3] + [h for h in extra if "Deviations" in h] + ["## Scope"] \
                + [h for h in extra if "integrity" in h] + ["## Risk", "## Review focus", verified] \
                + ["### What was checked"] + [h for h in extra if "hood" in h] + learn
            self.assertEqual(headings, expected, stage)
            self.assertLess(body.index("Fixes #7"), body.index(f"<details><summary>{guard.DETAILS}</summary>"))
            self.assertLess(body.index("### Learn the change"), body.index("<details><summary>Agent record</summary>"))
        self.assertIn("## Deviations from the approved plan\n\nNone.\n", self.body(self.ok(), "execute"))
        self.assertIn("Nothing visible.", self.body(self.ok(brief=brief(user_changes=[]))))
        # The summary is the first paragraph, after the status lines and before The problem.
        body = self.body(self.ok(status="unfinished", reason="The export is left"))
        self.assertLess(body.index("**Unfinished:**"), body.index("The market API ignored filter values"))
        self.assertIn("\n\nThe market API ignored filter values it didn\\'t know\\, so a typo returned other data\\. Each "
                      "filter now checks its value and answers a bad one with a 400 error\\.\n\n## The problem\n", body)

    def follow_up(self, i, **kw):
        f = {"title": f"Follow-up {i}", "summary": "Do the thing.", "why_not_now": "Out of scope."}
        f.update(kw)
        return f

    def test_follow_ups_and_add_ons_validate(self):
        guard.check_result(self.ok(follow_ups=[self.follow_up(i) for i in range(1, 11)]), "execute")
        for bad in [[self.follow_up(1, title="")],
                    [self.follow_up(1, title="a\nb")], [self.follow_up(1, summary="ghp_" + "a" * 30)]]:
            with self.assertRaises(guard.Refused):
                guard.check_result(self.ok(follow_ups=bad), "execute")
        add = {"what": "Fix the typo", "why": "Same file", "paths": ["a"], "verified": "pytest"}
        guard.check_result(self.ok(add_ons=[add]))
        guard.check_add_on_paths(self.ok(add_ons=[add]), ["a"], "implement")
        with self.assertRaisesRegex(guard.Refused, "doesn't change"):
            guard.check_add_on_paths(self.ok(add_ons=[add]), ["b"], "implement")
        with self.assertRaises(guard.Refused):
            guard.check_result(self.ok(add_ons=[dict(add, paths=[])]))

    def test_follow_ups_render_as_a_checklist_only_for_execute(self):
        r = self.ok(follow_ups=[self.follow_up(1, title="Fix <!-- x --> #12 @bob")])
        body = self.body(r, "execute")
        self.assertTrue(body.startswith("<!-- factory-pr: v1 execute -->"))
        block = body[body.index(guard.FOLLOW_UPS_OPEN):body.index(guard.FOLLOW_UPS_CLOSE)]
        self.assertEqual([l for l in block.split("\n") if l.startswith("- [x] ")], ["- [x] File this as an issue"])
        self.assertNotIn("<!-- x", block[len(guard.FOLLOW_UPS_OPEN):])
        self.assertNotIn("#12", block)
        direct = self.body(r, "implement")
        self.assertIn("## Follow-ups to file by hand\n\nA direct fix files no follow-ups automatically; open an issue for any you "
                      "want.\n\n---\n\n### F1: Fix ", direct)
        self.assertIn("Do the thing\\.\n\n**Why not now:** Out of scope\\.\n\n## Scope integrity\n", direct)
        self.assertNotIn(guard.FOLLOW_UPS_OPEN, direct)
        self.assertNotIn("- [x]", direct)

    def test_add_ons_and_hygiene_are_shown(self):
        add = {"what": "Fix the typo", "why": "Same file", "paths": ["a"], "verified": "pytest"}
        body = self.body(self.ok(add_ons=[add]), "execute",
                         paths=("a", "ops/sdlc/knowledge/coding/x.yaml", "ops/sdlc/disciplines/coding.md"))
        self.assertIn("## Add-ons beyond the plan", body)
        self.assertIn("**SDLC knowledge changed** (future agents read these): `ops/sdlc/knowledge/coding/x.yaml`, "
                      "`ops/sdlc/disciplines/coding.md`", body)
        self.assertNotIn("SDLC knowledge changed", self.body(self.ok(), "execute"))

    def test_agent_text_is_literal(self):
        evil = ["# Heading", "Title\n===", "</details> <details><summary>x</summary>", "```", "~~~ x", "1. list",
                "| a | b |", "---", "***", "[x]: https://e", "> quote", "    indented", "a\n## Injected", "<div>",
                "‮reversed", "<!-- factory-stage: triage -->", "- item", "+ item", "<script>x</script>"]
        text = " ".join(evil)
        b = brief(summary=evil[2] + "\n" + evil[0], problem=evil[0] + " " + evil[1], how_it_works="\n".join(evil[2:8]),
                  user_changes=[card(x, x, x) for x in evil[8:12]], under_the_hood=[card(evil[3], evil[4], evil[5], "minor")],
                  review_focus=evil[12:16], verification=[check(x, s, x) for x, s in zip(evil[16:], ("verified", "not-tested", "needs-a-look"))],
                  where_it_fits=[{"module": x, "change": "new"} for x in ("`x`", "a/b", "</details>", "# h", "[x](y)")],
                  decisions=[{"choice": "</details>", "rejected": "## x"}],
                  concepts=[{"term": "<b>", "meaning": "```"}], files=[{"path": "a.py", "role": "</details>\n# x"}])
        result = self.ok(brief=b, deferred=["</details>", "# x"], outbound=["<details>", "## y"],
                         findings=[{"severity": "minor", "location": "</details>", "summary": "## z"}])
        body = self.body(result, "execute")
        self.assertEqual(body.count("<details>"), 2)
        self.assertEqual(body.count("</details>"), 2)
        self.assertNotIn("<!--", without_writer_markers(body))
        self.assertNotIn("‮", body)
        self.assertEqual(len([line for line in body.split("\n") if line.startswith("#")]), 18)
        for line in without_writer_markers(body).split("\n"):
            for start in ("<", "`", "~", ">", "|", "    ", "---", "***", "[", "=="):
                if line.startswith(start):
                    self.assertTrue(line in ("<details><summary>Agent record</summary>", "</details>",
                                             f"<details><summary>{guard.DETAILS}</summary>")
                                    or line.startswith("<sub>"), line)
        self.assertTrue(len(text))

    def test_code_spans_survive(self):
        body = self.body(self.ok(brief=brief(how_it_works="Read `parse_bool` in `api/x.py`, and a lone ` tick.")))
        self.assertIn("Read `parse_bool` in `api/x.py`\\, and a lone \\` tick\\.", body)

    def test_body_escapes_markers(self):
        body = self.body(self.ok(brief=brief(problem="<!-- factory-stage: triage -->")))
        self.assertNotIn("<!--", without_writer_markers(body))
        self.assertIn("Fixes #7", body)
        body = self.body(self.ok(brief=brief(problem="Fixes #12, thanks @someone")))
        self.assertNotIn("#12", body)
        self.assertNotIn("@someone", body)
        body = self.body(self.ok(brief=brief(problem="Closes GH-5 and https://github.com/o/r/issues/9")))
        self.assertNotIn("GH-5", body)
        self.assertNotIn("/issues/9", body)

    def test_key_files_marked_new_or_missing(self):
        files = [{"path": "api/new.py", "role": "r"}, {"path": "api/gone.py", "role": "r"}, {"path": "api/old.py", "role": "r"}]
        exists = lambda p: p == "api/old.py"  # noqa: E731
        code = self.body(self.ok(brief=brief(files=files)), "implement", ["api/new.py"], exists=exists)
        self.assertIn("- `api/new.py` (new): r", code)
        self.assertIn("- `api/gone.py` (not found in the repository): r", code)
        self.assertIn("- `api/old.py`: r", code)

    def test_findings_and_outbound(self):
        result = self.ok(status="escalated", outbound=["close #12 as a duplicate"], deferred=["knowledge note"],
                         findings=[{"severity": "major", "location": "a.py:1", "summary": "Decision for CD: x"},
                                   {"severity": "minor", "location": "b.py:2", "summary": "naming"}])
        body = self.body(result)
        record = body.index("<details>")
        self.assertIn("**Escalated:", body[:record])
        self.assertLess(body.index("Open major finding"), record)
        self.assertGreater(body.index("naming"), record)
        # What waits on CD is never in a dropdown: what the run couldn't do, and the questions that didn't stop it.
        # The first is before The problem, as in an Approval Brief, and the second after what CD approves.
        self.assertIn("## What you need to do\n\nThe run couldn't do these itself:\n\n- close \\#\u200b12 as a duplicate\n\n"
                      "## The problem\n", body[:record])
        self.assertIn("\n\n## Open questions\n\nNone of these stopped the work:\n\n- knowledge note\n\n## Scope\n", body[:record])
        self.assertLess(body.index("## What you're approving"), body.index("## Open questions"))

    def test_record(self):
        paths = ["api/x.py", "docs/current_work/sdlc-lite/completed/d13_x_plan.md",
                 "docs/current_work/sdlc-lite/completed/d13_x_result.md"]
        body = self.body(self.ok(), "execute", paths)
        record = body[body.index("<details><summary>Agent record</summary>"):]
        self.assertIn("- **Plan:** `docs/current_work/sdlc-lite/completed/d13_x_plan.md`", record)
        self.assertIn("- **Result:** `docs/current_work/sdlc-lite/completed/d13_x_result.md`", record)
        self.assertIn("words above the dropdowns (target 450)", record)
        # No cost line (CD, 2026-12-23): it was one run's, and read as the PR's.
        self.assertNotIn("cost", record.lower())

    def test_record_says_when_the_commits_moved_onto_a_newer_base(self):
        # factory_branch.sh onto: a workflow changed on the default branch during the run.
        body = guard.pr_body(self.ok(), "7", "https://r", ["a"], "implement", lambda p: True,
                             moved=("a" * 40, "b" * 40))
        record = body[body.index("<details>"):]
        self.assertIn("- **Moved onto a newer base:** the agent worked on `aaaaaaaaaaaa`; its commits were replayed onto "
                      "`bbbbbbbbbbbb`, the default branch's tip, because a workflow changed there during the run", record)
        self.assertNotIn("Moved onto", self.body(self.ok()))


HEAD = "c" * 40


class Walkthrough(unittest.TestCase):
    """A code PR's walkthrough (z-sdlc's design, Part 3): the summary, the cards, How it was verified with its gaps
    first, Where it fits, and the brief's machine-readable copy for the app."""

    def body(self, **kw):
        return guard.pr_body(Result().ok(brief=brief(**kw)), "7", "https://r", ["a"], "implement", lambda p: True,
                             head=HEAD)

    def test_cards(self):
        body = self.body(user_changes=[card(), card("Clearer errors", "The error names the filter.", "", "minor")],
                         under_the_hood=[card("One parser per filter", "The views share `query_params.py`.",
                                              "Copies had drifted.", "minor")])
        self.assertIn("## What changes for users\n\n- **Bad values fail** (major): A bad filter value returns a 400 "
                      "error\\. A typo no longer returns other data\\.\n- **Clearer errors** (minor): The error names the "
                      "filter\\.\n\n## What you're approving\n", body)
        self.assertIn("### Under the hood\n\n- **One parser per filter** (minor): The views share `query_params.py`\\. Copies "
                      "had drifted\\.\n", body)
        self.assertNotIn("Under the hood", self.body())

    def test_verification_counts_and_lists_the_gaps_first(self):
        items = [check(), check("`npm test`", note="40 passed"),
                 check("The retry delay under load", "needs-a-look", "The plan asked for p95 latency; no load test ran."),
                 check("The browser check", "not-tested", "No browser host; the API tests cover the error."),
                 check("`pytest -q api/x`", "failed", "1 failed: the timeout test, twice; it is the open finding.")]
        body = self.body(verification=items)
        section = body[body.index("## How it was verified"):body.index("## How it works")]
        self.assertEqual(section.split("\n")[2:8], [
            "2 verified, 1 failed, 1 needs a look, 1 not tested.", "",
            "- **Failed:** `pytest -q api/x`: 1 failed\\: the timeout test\\, twice\\; it is the open finding\\.",
            "- **Needs a look:** The retry delay under load: The plan asked for p95 latency\\; no load test ran\\.",
            "- **Not tested:** The browser check: No browser host\\; the API tests cover the error\\.", ""])
        # What passed is counted on top, with what it covers, and listed in the dropdown.
        self.assertIn("\n### What was checked\n\n- `pytest -q api/market/tests`: 12 passed\n- `npm test`: 40 passed\n", body)
        self.assertIn("\n1 verified.\n", self.body())
        self.assertIn("\n1 verified. The new tests send every filter a bad value\\.\n",
                      self.body(covers="The new tests send every filter a bad value."))
        self.assertIn("- `npm test`\n", self.body(verification=[check("`npm test`", note="")]))

    def test_a_gap_needs_its_note_and_a_card_its_title(self):
        for kw, why in [({"verification": [check(state="not-tested", note=" ")]}, "not-tested item"),
                        ({"verification": [check(state="failed", note="")]}, "failed item"),
                        ({"verification": [check(state="needs-a-look", note="")]}, "needs-a-look item"),
                        ({"verification": [check(), check(what=" ")]}, "says nothing"),
                        ({"user_changes": [card(title=" ")]}, "user_changes"),
                        ({"under_the_hood": [card(what="")]}, "under_the_hood")]:
            with self.subTest(why=why), self.assertRaisesRegex(guard.Refused, why):
                guard.check_result(Result().ok(brief=brief(**kw)))
        guard.check_result(Result().ok(brief=brief(user_changes=[card(why="")], verification=[check(note="")])))

    def test_a_failed_check_needs_a_stop_that_says_so(self):
        failed = [check(), check("`pytest -q api/x`", "failed", "The timeout test fails; it is the open finding.")]
        major = [{"severity": "major", "location": "api/x.py:1", "summary": "The timeout test still fails."}]
        for status, stage, kw in (("done", "implement", {}), ("done", "execute", {}),
                                  ("awaiting-approval", "execute", {"gate": "G1"})):
            with self.subTest(status=status, stage=stage), self.assertRaisesRegex(guard.Refused, "failed check"):
                guard.check_result(Result().ok(status=status, brief=brief(verification=failed), **kw), stage)
        guard.check_result(Result().ok(status="escalated", findings=major, brief=brief(verification=failed)))
        guard.check_result(Result().ok(status="unfinished", reason="The export is left", brief=brief(verification=failed)),
                           "execute")
        for bad in (Revise().ok(verification=failed),):
            with self.assertRaisesRegex(guard.Refused, "failed check"):
                guard.check_revise_result(bad)
        guard.check_revise_result(Revise().ok(status="escalated", reason="cap", findings=major, verification=failed))

    def test_a_result_that_contradicts_its_own_done_is_escalated(self):
        # 95 minutes of finished work were refused over one check the sandbox couldn't run (2026-12-26).
        failed = [check(), check("`pytest -q api/x`", "failed", "The sandbox blocks the host it needs.")]
        major = [{"severity": "major", "location": "api/x.py:1", "summary": "The timeout is wrong."}]
        minor = [{"severity": "minor", "location": "a.py", "summary": "A nit."}]
        for status, stage, gate in (("done", "implement", ""), ("done", "execute", ""), ("awaiting-approval", "execute", "G1")):
            with self.subTest(status=status, stage=stage):
                was = Result().ok(status=status, gate=gate, findings=minor, brief=brief(verification=failed))
                got = guard.settle(was)
                self.assertEqual((got["status"], got["gate"], got["findings"][1:]), ("escalated", "", minor))
                self.assertEqual(got["findings"][0], {"severity": "major", "location": "`pytest -q api/x`", "summary":
                                                      "This check still fails. The sandbox blocks the host it needs."})
                self.assertIn("a check it ran still fails", got["reason"])
                self.assertEqual(got["brief"], was["brief"])
                guard.check_result(got, stage)
                self.assertIs(guard.settle(got), got)
        # A serious finding with nothing said of it is the same contradiction; the finding is there already.
        got = guard.settle(Result().ok(findings=major))
        self.assertEqual((got["status"], got["findings"]), ("escalated", major))
        guard.check_result(got)
        # A plan that says it's ready for approval with a serious finding open: its PR opens with the finding listed.
        got = guard.settle(Result().plan(findings=major))
        self.assertEqual((got["status"], got["findings"]), ("escalated", major))
        guard.check_result(got, "plan")
        # A revision's checks sit at its top level.
        got = guard.settle(Revise().ok(verification=failed))
        self.assertEqual((got["status"], got["findings"][0]["severity"]), ("escalated", "major"))
        guard.check_revise_result(got)
        # What says so itself, or is clean, is as the agent gave it.
        for same in (Result().ok(), Result().ok(findings=minor), Revise().ok(),
                     Result().ok(status="escalated", findings=major, brief=brief(verification=failed)),
                     Result().ok(status="unfinished", reason="The export is left", brief=brief(verification=failed))):
            self.assertIs(guard.settle(same), same)

    def test_settle_prints_only_what_it_changes(self):
        script = pathlib.Path(guard.__file__)
        for result, status in ((Revise().ok(), None),
                               (Revise().ok(verification=[check("x", "failed", "1 failed.")]), "escalated")):
            r = subprocess.run([sys.executable, "-I", str(script), "settle"], input=json.dumps(result),
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)["status"] if r.stdout else None, status)

    def test_where_it_fits_ends_how_it_works(self):
        body = self.body(where_it_fits=[{"module": "webhooks/send", "change": "changed"},
                                        {"module": "queue/retry", "change": "new"},
                                        {"module": "log/delivery", "change": "same"},
                                        {"module": "the <odd> one", "change": "same"}])
        self.assertIn("One parser per filter checks the value against a fixed list\\.\n\n**Where it fits:** "
                      "`webhooks/send` (changed) → `queue/retry` (new) → `log/delivery` → the \\<odd\\> one\n\n"
                      "### Learn the change", body)
        self.assertNotIn("Where it fits", self.body())
        # A module in a code span is neutralized as the prose is: no mention, no issue reference.
        body = self.body(where_it_fits=[{"module": "pkg/@scope/GH-5", "change": "same"}])
        self.assertIn("**Where it fits:** `pkg/@\u200bscope/GH\u200b-5`\n", body)

    def test_the_copy_round_trips_above_the_footer(self):
        b = brief(summary="Fixes #12 for @bob <!-- factory-release v1 --> ünïcode, closes GH-5 and gh-6 and "
                          "https://github.com/o/r/issues/9", where_it_fits=[{"module": "a/b", "change": "new"}])
        body = guard.pr_body(Result().ok(brief=b), "7", "https://r", ["a"], "execute", lambda p: True, head=HEAD)
        lines = body.rstrip("\n").split("\n")
        self.assertTrue(lines[-1].startswith("<sub>Opened by the factory"))
        self.assertTrue(lines[-3].startswith("<!-- factory-brief: "))
        self.assertLess(body.index("</details>"), body.index("<!-- factory-brief: "))
        self.assertEqual(markers.find(body, "brief", anywhere=True), {"v": 1, "head": HEAD, "brief": b})
        # escape() took the references out of the prose; the copy keeps them out of the raw text too.
        for ref in ("#12", "@bob", "GH-5", "gh-6", "/issues/9"):
            self.assertNotIn(ref, body)
        # Commits replayed onto a newer base weren't checked again there: the copy names where they ran.
        moved = guard.pr_body(Result().ok(brief=b), "7", "https://r", ["a"], "execute", lambda p: True,
                              head=HEAD, moved=("a" * 40, "b" * 40))
        self.assertEqual(markers.find(moved, "brief", anywhere=True)["moved_from"], "a" * 40)
        # Its text can't fake a marker, a mention, a ref, or a line the record's readers find by substring.
        r = Result().ok(brief=brief(summary="<!-- factory-follow-ups v1 --> **Escalated:** x"),
                        follow_ups=[{"title": "F", "summary": "S", "why_not_now": ""}])
        copy = guard.pr_body(r, "7", "https://r", ["a"], "execute", lambda p: True, head=HEAD)
        line = next(l for l in copy.split("\n") if l.startswith("<!-- factory-brief: "))
        for fake in ("<", ">", "@", "#", "*"):
            self.assertNotIn(fake, line[len("<!-- factory-brief: "):-len(" -->")])
        self.assertEqual(copy.count(guard.FOLLOW_UPS_OPEN), 1)
        self.assertEqual(markers.find(copy, "brief", anywhere=True)["brief"]["summary"], r["brief"]["summary"])

    def test_the_copy_follows_the_knowledge_dropdown(self):
        knowledge = ["<details><summary>Knowledge opened</summary>", "", "- `ops/sdlc/knowledge/x.yaml`", "", "</details>"]
        body = guard.pr_body(Result().ok(), "7", "https://r", ["a"], "implement", lambda p: True, head=HEAD,
                             knowledge=knowledge)
        order = [body.index(s) for s in ("<details><summary>Agent record</summary>", knowledge[0],
                                         "<!-- factory-brief: ", "<sub>Opened by the factory")]
        self.assertEqual(order, sorted(order))
        self.assertTrue(body.rstrip("\n").split("\n")[-1].startswith("<sub>"))

    def test_no_copy_without_a_head_or_for_a_document(self):
        self.assertNotIn("factory-brief", guard.pr_body(Result().ok(), "7", "https://r", ["a"], "implement", 
                                                        lambda p: True))
        self.assertNotIn("factory-brief", guard.pr_body(Result().ok(), "7", "https://r", ["a"], "implement", 
                                                        lambda p: True, head="not-a-sha"))
        document = guard.published_document(PLAN_DOC, "plan")
        self.assertNotIn("factory-brief", guard.pr_body(Result().plan(), "7", "https://r", ["a"], "plan", 
                                                        lambda p: True, document=document, head=HEAD))

    def test_a_copy_that_would_pass_the_cap_is_left_out(self):
        body = self.body()
        size = len(body.encode())
        copy = len(next(l for l in body.split("\n") if l.startswith("<!-- factory-brief: ")).encode()) + 1
        with mock.patch.object(markers, "MAX_POST", size - 1), mock.patch.object(guard, "MAX_POST", size - 1):
            short = self.body()
        self.assertNotIn("factory-brief", short)
        self.assertIn("- **Machine-readable copy:** left out, since it would have made the description longer than "
                      "GitHub allows; everything above still holds", short)
        self.assertLess(len(short.encode()), size - 1)
        self.assertGreater(copy, 1)
        self.assertNotIn("Machine-readable copy", body)
        # A body that fits only without the copy and without the line saying so still publishes, saying nothing.
        bare = len(guard.pr_body(Result().ok(), "7", "https://r", ["a"], "implement", lambda p: True).encode())
        with mock.patch.object(guard, "MAX_POST", bare):
            self.assertEqual(len(self.body().encode()), bare)


class Revise(unittest.TestCase):
    def ok(self, **kw):
        r = {"status": "done", "gate": "", "reason": "", "summary": "Renamed the parser and added the missing test.",
             "responses": [{"request": "Rename parse_bool", "action": "done", "note": "Now parse_flag."},
                           {"request": "Drop the ADR", "action": "declined", "note": "The plan you approved requires it."}],
             "verification": [check(note="316 passed")], "findings": [], "follow_ups": [],
             "orchestrator": {"review_rounds": 1, "agents": ["fullstack-engineer"]}}
        r.update(kw)
        return r

    def test_accepts_and_refuses(self):
        guard.check_revise_result(self.ok())
        serious = [{"severity": "major", "location": "a.py:1", "summary": "x"}]
        guard.check_revise_result(self.ok(status="escalated", reason="cap", findings=serious))
        for bad in [self.ok(status="failed"), self.ok(summary=""), self.ok(responses=[]),
                    self.ok(findings=serious), self.ok(status="escalated"),
                    self.ok(summary="ghp_" + "a" * 30), self.ok(verification=[check(note="github_pat_11")])]:
            with self.assertRaises(guard.Refused):
                guard.check_revise_result(bad)

    PLAN = "docs/current_work/sdlc-lite/d19_x_plan.md"

    def test_an_execution_pr_may_stop_at_its_next_gate(self):
        guard.check_revise_result(self.ok(status="awaiting-approval", gate="G1"), self.PLAN, "G1")
        guard.check_revise_result(self.ok(status="awaiting-approval", gate="G2"), self.PLAN, "G2")
        guard.check_revise_result(self.ok(), self.PLAN, "G1")
        guard.check_revise_result(self.ok(), self.PLAN)
        serious = [{"severity": "major", "location": "a.py:1", "summary": "x"}]
        call = [{"request": "Skip on a registry error?", "action": "needs-your-call", "note": "Which error?"}]
        for bad, plan, next_gate in [(self.ok(status="awaiting-approval", gate="G1"), "", "G1"),
                                     (self.ok(status="awaiting-approval", gate="G1"), self.PLAN, ""),
                                     (self.ok(status="awaiting-approval", gate=""), self.PLAN, "G1"),
                                     (self.ok(status="awaiting-approval", gate="G0"), self.PLAN, "G1"),
                                     (self.ok(status="awaiting-approval", gate="1"), self.PLAN, "G1"),
                                     # Only the next gate: not a later one, not one the plan doesn't have.
                                     (self.ok(status="awaiting-approval", gate="G2"), self.PLAN, "G1"),
                                     (self.ok(status="awaiting-approval", gate="G99"), self.PLAN, "G1"),
                                     (self.ok(status="awaiting-approval", gate="G1"), self.PLAN, "G2"),
                                     (self.ok(status="awaiting-approval", gate="G1", findings=serious), self.PLAN, "G1"),
                                     (self.ok(status="awaiting-approval", gate="G1", responses=call), self.PLAN, "G1"),
                                     (self.ok(gate="G1"), self.PLAN, "G1"),
                                     (self.ok(status="escalated", reason="cap", findings=serious, gate="G1"), self.PLAN, "G1"),
                                     (self.ok(status="awaiting-approval", gate="G1234"), self.PLAN, "G1")]:
            with self.subTest(status=bad["status"], gate=bad["gate"], plan=plan, next_gate=next_gate):
                with self.assertRaises(guard.Refused):
                    guard.check_revise_result(bad, plan, next_gate)

    def test_the_count_past_the_limit(self):
        # The limit never refuses a revision (CD, 2026-12-13): the comment says where it stands.
        for revision, head, foot in ((2, "## Revision 2 of 3\n", "(1 left)"),
                                     (3, "## Revision 3 of 3\n", "(past the revision limit: it still runs"),
                                     (5, "## Revision 5, past the usual 3\n", "(past the revision limit: it still runs")):
            with self.subTest(revision=revision):
                body = guard.revise_comment(self.ok(), revision, 3, "https://r", [])
                self.assertTrue(body.startswith(f"<!-- factory-revise: {revision} -->\n"))
                self.assertIn(head, body)
                self.assertIn(foot, body)
                self.assertNotIn("-", body.split("request changes again")[1].split(")")[0].replace("past the", ""))

    def test_comment_at_a_gate(self):
        body = guard.revise_comment(self.ok(status="awaiting-approval", gate="G2"), 3, 3, "https://r", ["api/a.py"])
        self.assertIn("\n\n## Revision 3 of 3\n\n", body)
        self.assertIn("**Stopped before production gate G2.** The work before it is done", body)
        self.assertNotIn("Escalated", body)
        self.assertNotIn("Stopped before", guard.revise_comment(self.ok(), 1, 3, "https://r", []))

    def test_comment(self):
        r = self.ok(summary="Fixed <!-- factory-revise: 9 --> @bob #12",
                    follow_ups=[{"title": "Isolate the test DB", "summary": "Per run."}])
        body = guard.revise_comment(r, 1, 3, "https://r", ["api/a.py"])
        self.assertTrue(body.startswith("<!-- factory-revise: 1 -->\n"))
        self.assertEqual(body.count("<!--"), 1)
        self.assertNotIn("@bob", body)
        self.assertNotIn("#12", body)
        self.assertIn("\n\n## Revision 1 of 3\n\nFixed ", body)
        self.assertIn("2. **Drop the ADR**: Declined. The plan you approved requires it\\.", body)
        self.assertIn("### For later (file by hand if you want them)\n\n---\n\n#### Isolate the test DB\n\nPer run\\.\n\n<details>", body)
        self.assertIn("(2 left)", body)

    def test_a_code_revision_carries_its_own_verification(self):
        # Revisions never rewrite the PR body (CD, 2026-12-13): the comment counts and lists its checks, gaps first,
        # and its leading block carries them for the app, after the ledger, with the head they describe.
        items = [check(note="316 passed"), check("The export screen", "not-tested", "No browser host.")]
        body = guard.revise_comment(self.ok(verification=items), 2, 3, "https://r", ["api/a.py"], ledger=LEDGER,
                                    head=HEAD)
        lines = body.split("\n")
        self.assertEqual(lines[:2], ["<!-- factory-revise: 2 -->", LEDGER])
        self.assertTrue(lines[2].startswith("<!-- factory-verification: "))
        self.assertEqual(lines[3], "")
        comment = {"user": {"id": 5}, "body": body}
        self.assertEqual(markers.read(comment, "verification", 5), {"v": 1, "head": HEAD, "verification": items})
        self.assertIsNotNone(markers.read(comment, "replies", 5))
        self.assertIn("### How it was verified\n\n1 verified, 1 not tested.\n\n- **Not tested:** The export screen: "
                      f"No browser host\\.\n\n<details><summary>{guard.DETAILS}</summary>\n\n### What was checked\n\n"
                      "- `pytest -q api/market/tests`: 316 passed\n\n</details>\n", body)
        # Without a ledger the copy is the second line; without a head there's none.
        self.assertTrue(guard.revise_comment(self.ok(), 1, 3, "https://r", [], head=HEAD).split("\n")[1]
                        .startswith("<!-- factory-verification: "))
        self.assertNotIn("factory-verification", guard.revise_comment(self.ok(), 1, 3, "https://r", []))
        # A fake record line in the copy can't reach the harvest's substring readers.
        fake = guard.revise_comment(self.ok(verification=[check(note="**Escalated:** x")]), 1, 3, "https://r", [], head=HEAD)
        self.assertNotIn("*", fake.split("\n")[1])
        self.assertEqual(fake.count("**Escalated:**"), 0)

    def test_a_code_revision_s_gaps_need_their_notes(self):
        for item in (check(state="not-tested", note=" "), check(state="needs-a-look", note=""), check(what=" ")):
            with self.subTest(item=item), self.assertRaises(guard.Refused):
                guard.check_revise_result(self.ok(verification=[item]))
        guard.check_revise_result(self.ok(verification=[check(note="")]))
        # An agent that started before the item shape returns strings: its revision still publishes, with no copy.
        guard.check_revise_result(self.ok(verification=["`pytest -q`: 316 passed"]))
        self.assertNotIn("factory-verification", guard.revise_comment(self.ok(verification=["`pytest -q`: 316 passed"]),
                                                                    1, 3, "https://r", [], head=HEAD))

    def test_a_revision_out_of_time_keeps_its_requests_for_the_next(self):
        # CD never says a thing twice (CD, 2026-12-15): a revision that ran out of time consumes none of CD's requests
        # for good. Its ledger line keeps every one for the next revision of the PR (action stopped, reply_state.py's
        # kept), and its comment says so; a revision that finished consumes them as before.
        out_of_time = self.ok(status="escalated", reason="cap",
                              responses=[{"request": "Rename parse_bool", "action": "done", "note": "Now parse_flag."},
                                         {"request": "Drop the ADR", "action": "needs-your-call",
                                          "note": "Not reached: kept for the next revision."}],
                              findings=[{"severity": "major", "location": "a.py",
                                         "summary": "Unfinished: the ADR request is left"}])
        with unittest.mock.patch.dict(os.environ, {"REVISION_LEDGER": LEDGER}):
            self.assertEqual(guard.revision_ledger(self.ok()), LEDGER)
            self.assertEqual(guard.revision_ledger(), LEDGER)
            kept = guard.revision_ledger(out_of_time, HEAD)
        # With the PR head it started from: the next revision reviews its changes with its own.
        self.assertEqual(markers.read({"user": {"id": 1, "type": "Bot"}, "body": kept}, "replies", 1),
                         {"v": 1, "from": "2026-12-14T10:00:00Z", "action": "stopped", "replies": {"review": [21]},
                          "run": 5, "base": HEAD})
        body = guard.revise_comment(out_of_time, 2, 3, "https://r", [], ledger=kept)
        self.assertEqual(body.split("\n")[1], kept)
        self.assertIn("**Your requests are kept.** This revision ran out of time before it finished", body)
        self.assertNotIn("Your requests are kept", guard.revise_comment(self.ok(), 2, 3, "https://r", [], ledger=LEDGER))
        # A ledger line that isn't a revision's isn't turned into one.
        with unittest.mock.patch.dict(os.environ, {"REVISION_LEDGER": kept}), self.assertRaises(guard.Refused):
            guard.revision_ledger(out_of_time)

    def test_a_revision_records_whether_its_head_has_work_left(self):
        # Nothing is marked ready that isn't (CD, 2026-12-15): the head a revision pushes has work left when the
        # revision's own result leaves some, or when the head it started from had execution work, which a revision
        # never finishes.
        # A head with no work left that the revision finished clean is ready too (factory-ci.yml hands it over).
        stop = lambda work, ready=False: markers.marker("stopped", {"v": 1, "pr": 40, "head": HEAD, "run": 77,  # noqa: E731
                                                                    "work": work, **({"ready": True} if ready else {})})
        body = guard.revise_comment(self.ok(), 2, 3, "https://r", [], ledger=LEDGER, head=HEAD, stopped=stop("done"))
        lines = body.split("\n")
        # Its last leading line: the count, the ledger and the verification's copy keep their places.
        self.assertEqual(lines[:2], ["<!-- factory-revise: 2 -->", LEDGER])
        self.assertTrue(lines[2].startswith("<!-- factory-verification: "))
        self.assertEqual((lines[3], lines[4]), (stop("done"), ""))
        env = {"STOPPED_PR": "40", "GITHUB_RUN_ID": "77", "NEXT_GATE": ""}
        out_of_time = self.ok(status="escalated", reason="cap",
                              findings=[{"severity": "major", "location": "a.py", "summary": "Unfinished: request 2"}])
        for base, result, gate, work in (("done", self.ok(), "", "done"), ("unknown", self.ok(), "", "done"),
                                         ("execution", self.ok(), "", "execution"),
                                         ("revision", self.ok(), "", "done"),
                                         ("done", out_of_time, "", "revision"),
                                         ("done", self.ok(), "G2", "execution")):
            with self.subTest(base=base, status=result["status"], gate=gate), \
                    unittest.mock.patch.dict(os.environ, {**env, "STOPPED_BASE": base, "NEXT_GATE": gate}):
                self.assertEqual(guard.stopped_marker(result, HEAD), stop(work, work == "done"))
        with unittest.mock.patch.dict(os.environ, {"STOPPED_PR": ""}):
            self.assertEqual(guard.stopped_marker(self.ok(), HEAD), "")
        # A resolve of a head no record covers (a push no stop reported) records nothing: a merge never says a push it
        # didn't make is done. A revision of it says what it did.
        # A revision takes the requests the one before it kept, so its own result decides; a resolve answers none.
        with unittest.mock.patch.dict(os.environ, {**env, "STOPPED_BASE": "revision"}):
            self.assertEqual(guard.stopped_marker(self.ok(), HEAD, resolve=True), stop("revision"))
        with unittest.mock.patch.dict(os.environ, {**env, "STOPPED_BASE": "unrecorded"}):
            self.assertEqual(guard.stopped_marker(self.ok(), HEAD, resolve=True), "")
            self.assertEqual(guard.stopped_marker(self.ok(), HEAD), stop("done", True))
        with unittest.mock.patch.dict(os.environ, {**env, "STOPPED_BASE": "maybe"}), self.assertRaises(guard.Refused):
            guard.stopped_marker(self.ok(), HEAD)

    def test_requests_left_unanswered_are_kept_and_said(self):
        asked = ('<!-- factory-replies: {"v":1,"from":"2026-12-14T10:00:00Z","action":"revise",'
                 '"replies":{"review":[21],"comment":[13]},"run":5,"done":true} -->')
        result = self.ok(unanswered=["comment:13"])
        env = {"REVISION_LEDGER": asked, "RUN_URL": "https://github.com/o/r/actions/runs/5", "PR": "40"}
        with mock.patch.dict(os.environ, env):
            line = guard.revision_ledger(result)
            body = guard.revise_comment(result, 1, 3, env["RUN_URL"], [], ledger=line, head=HEAD)
            # Out of time: every request is kept, as before, whatever its answers cover.
            late = guard.revision_ledger({**result, "status": "escalated",
                                          "findings": [{"severity": "major", "summary": "Unfinished: x", "location": "a"}]})
        self.assertIn('"replies":{"review":[21]},"run":5,"done":true,"left":{"comment":[13]}}', line)
        self.assertIn("**Not answered yet:** [comment 13](https://github.com/o/r/pull/40#issuecomment-13).", body)
        self.assertIn("Until then the PR isn't finished, even if it was marked ready before.", body)
        self.assertIn('"action":"stopped","replies":{"review":[21],"comment":[13]}', late)
        self.assertNotIn('"left"', late)
        # Nothing reads it as finished.
        self.assertFalse(guard.unfinished_records.result_ready(result))
        self.assertEqual(guard.unfinished_records.result_work(result), "revision")
        self.assertNotIn("Not answered yet", guard.revise_comment(self.ok(), 1, 3, "https://r", [], ledger=LEDGER, head=HEAD))

    def test_a_revision_with_no_checks_says_so(self):
        body = guard.revise_comment(self.ok(verification=[]), 1, 3, "https://r", [], ledger=LEDGER, head=HEAD)
        self.assertEqual(markers.find(body.split("\n", 2)[2], "verification"), {"v": 1, "head": HEAD, "verification": []})
        self.assertIn("### How it was verified\n\nNo checks recorded for this revision.\n", body)
        # A doc revision (no head) says so as well, with no copy.
        doc = guard.revise_comment(self.ok(verification=[]), 1, 3, "https://r", [], ledger=LEDGER)
        self.assertIn("### How it was verified\n\nNo checks recorded for this revision.\n", doc)
        self.assertNotIn("factory-verification", doc)

    def test_a_copy_past_the_cap_is_left_out_of_the_comment(self):
        body = guard.revise_comment(self.ok(), 1, 3, "https://r", [], ledger=LEDGER, head=HEAD)
        with mock.patch.object(guard, "MAX_POST", len(body.encode()) - 1):
            short = guard.revise_comment(self.ok(), 1, 3, "https://r", [], ledger=LEDGER, head=HEAD)
        self.assertEqual(short.split("\n")[:3], ["<!-- factory-revise: 1 -->", LEDGER, ""])
        self.assertIn("- **Machine-readable copy:** left out, since it would have made the comment longer than GitHub "
                      "allows", short)

    def test_a_doc_revision_s_verification_is_still_strings(self):
        r = self.ok(verification=["Two review rounds; no open findings", "The brief's word count: 430"])
        body = guard.revise_comment(r, 1, 3, "https://r", [], ledger=LEDGER, head=HEAD)
        self.assertNotIn("factory-verification", body)
        self.assertIn("### How it was verified\n\n- Two review rounds\\; no open findings\n- The brief\\'s word "
                      "count\\: 430\n", body)


class RendererFixes(unittest.TestCase):
    def test_rather_than_is_not_doubled(self):
        r = Result().ok(brief=brief(decisions=[{"choice": "Reject bad values.", "rejected": "Rather than silent fallbacks."}]))
        body = Result().body(r)
        self.assertIn("Rather than silent fallbacks", body)
        self.assertNotIn("Rather than Rather than", body)

    def test_moved_plan_counts_once(self):
        old, new = "docs/current_work/sdlc-lite/d15_x_plan.md", "docs/current_work/sdlc-lite/completed/d15_x_plan.md"
        body = guard.pr_body(Result().ok(), "7", "https://r", ["a", old, new], "execute", lambda p: True,
                             present=["a", new])
        self.assertIn(f"- **Plan:** `{new}`", body)
        self.assertNotIn(f"`{old}`", body)
        self.assertIn("files changed: 2", body)

    def test_changelog_is_writable(self):
        self.assertIsNone(guard.refused("ops/sdlc/process/sdlc_changelog.md"))


class DocStagePaths(unittest.TestCase):
    def test_changelog_allowed_exactly(self):
        allowed = guard.DOC_STAGE_PATHS
        self.assertTrue("ops/sdlc/process/sdlc_changelog.md".startswith(allowed))
        self.assertFalse("ops/sdlc/process/review-fix-loop.md".startswith(allowed))




# Where to look (factory.json review.focus). Generic paths: these tests ship in z-sdlc's factory bundle.
def focus(*rules):
    return guard.focus_rules({"review": {"focus": list(rules)}})


MIGRATION = {"name": "Migration", "why": "changes the database", "tier": "high", "paths": ["**/migrations/**"]}
ENV = {"name": "Environment read", "why": "a setting production needs", "tier": "medium", "added": r"os\.environ",
       "except": ["**/tests/**"]}
ACCESS = {"name": "Access check", "why": "who may call what", "removed": "login_required"}
FLOAT = {"name": "Float field", "why": "money is Decimal", "tier": "high", "paths": ["/app/"], "added": "FloatField"}


def named(flags):
    return [(rule["name"], hits) for rule, hits in flags]


class FocusRules(unittest.TestCase):
    def test_no_rules_without_the_block(self):
        self.assertEqual(guard.focus_rules({}), [])
        self.assertEqual(guard.focus_rules({"review": {}}), [])
        self.assertEqual(guard.focus_rules({"review": {"_doc": "x", "focus": []}}), [])

    def test_the_projects_own_rules_load(self):
        # read_focus_rules() raises on a broken rule in this repository's factory.json, so CI fails on the PR
        # that adds one, before any publish job reads it.
        self.assertIsInstance(guard.read_focus_rules(), list)
        # The same for the PR body's heading over what changes for the people the product serves.
        self.assertIsInstance(guard.read_user_changes_heading(), str)

    def test_the_user_changes_heading(self):
        self.assertEqual(guard.user_changes_heading({}), "What changes for users")
        self.assertEqual(guard.focus_rules({"review": {"user_changes_heading": "What changes for people", "focus": []}}),
                         [])
        for good in ("What changes for people", "Was sich für Gäste ändert", "Changes (for staff & guests)"):
            self.assertEqual(guard.user_changes_heading({"review": {"user_changes_heading": good}}), good)
        for bad in ("", "x", " What", "What ", "What  changes", "## What", "What `x`", "*What*", "What\nchanges",
                    "[What](https://x)", "<b>What</b>", "x" * 61, 5, None):
            with self.assertRaisesRegex(guard.Refused, "user_changes_heading", msg=repr(bad)):
                guard.user_changes_heading({"review": {"user_changes_heading": bad}})

    def test_the_projects_line_regexes_finish_on_long_lines(self):
        # Line regexes read whole lines with no timeout, and a diff line can be most of MAX_DIFF_BYTES, so one that
        # backtracks badly would hang the publish job. Each of this project's rules runs on long lines in a child
        # process this test can stop, which says which rule it was on.
        script = """
import json, pathlib, sys, time
sys.path.insert(0, sys.argv[1])
import implement_guard as guard
n = 20000
lines = ["a" * n, " " * n, "(" * n, "x(" * (n // 2), '"' * n, "'" * n, "update " * (n // 7), "UPDATE a" + " " * n + "(",
         "text(" * (n // 5), "a." * (n // 2), '\"\"\"' + " " * n, "delete(" * (n // 7), "_" * n + "(", "\t" * n + "x",
         "a1" * (n // 2) + "!", "Aa" * (n // 2) + "(", "--" * (n // 2), "/" * n, ". " * (n // 2) + "x"]
slow = {}
for i, rule in enumerate(guard.read_focus_rules(), 1):
    for key in ("added", "removed", "changed"):
        if key in rule:
            print(f"rule {i} ({rule['name']}) {key}", file=sys.stderr, flush=True)
            start = time.perf_counter()
            for line in lines:
                rule[key].search(line)
            seconds = time.perf_counter() - start
            if seconds > 2:
                slow[f"rule {i} ({rule['name']}) {key}"] = round(seconds, 1)
print(json.dumps(slow))
"""
        try:
            run = subprocess.run([sys.executable, "-I", "-c", script, str(FACTORY)], capture_output=True, text=True,
                                 timeout=120)
        except subprocess.TimeoutExpired as e:
            started = (e.stderr.decode() if isinstance(e.stderr, bytes) else e.stderr or "").strip().splitlines()
            self.fail(f"factory.json review.focus: {started[-1] if started else 'a rule'} didn't finish on a long "
                      "line within 120 s; simplify its regex")
        self.assertEqual(run.returncode, 0, run.stderr[-2000:])
        self.assertEqual(json.loads(run.stdout), {}, "these review.focus line regexes take over 2 s on long lines; "
                                                     "simplify them")

    def test_refuses_broken_rules(self):
        good = {"name": "n", "why": "w", "paths": ["app/"]}
        for bad in [{"review": []}, {"review": {"fokus": [good]}}, {"review": {"focus": {}}},
                    {"review": {"focus": [good] * 31}}, {"review": {"focus": ["app/"]}}]:
            with self.assertRaises(guard.Refused, msg=bad):
                guard.focus_rules(bad)
        for change in [{"name": ""}, {"name": "n" * 41}, {"why": " "}, {"why": "w" * 161}, {"tier": "low"},
                       {"tier": "High"}, {"paths": "app/"}, {"paths": ["app dir/"]}, {"paths": ["app/#x"]},
                       {"paths": ["app/[ab]"]}, {"paths": [""]}, {"except": ["a b"]}, {"added": "("},
                       {"removed": 3}, {"changed": "x" * 501}, {"paths": [], "added": ""},
                       {"paths": [], "except": ["docs/"]}, {"owner": "cd"}]:
            with self.assertRaises(guard.Refused, msg=change):
                focus(dict(good, **change))

    def test_an_except_covers_whats_beneath_only_when_it_says_so(self):
        rule = focus(dict(ENV, **{"except": ["tests.py", "**/fixtures/"]}))[0]
        out = lambda p: any(rx.match(p) for rx in rule["except"])  # noqa: E731
        self.assertTrue(out("app/tests.py"))
        self.assertFalse(out("app/tests.py/views.py"))
        self.assertTrue(out("app/fixtures/a.py"))

    def test_paths_are_codeowners_patterns_covering_what_is_beneath(self):
        rule = focus({"name": "n", "why": "w", "paths": ["/app/models/", "**/migrations/**", "settings*.py"]})[0]
        hit = lambda p: any(rx.match(p) for rx in rule["paths"])  # noqa: E731
        for path in ["app/models/a.py", "app/models/x/y.py", "migrations/0001.py", "a/b/migrations/0002.py",
                     "settings.py", "conf/settings_prod.py"]:
            self.assertTrue(hit(path), path)
        for path in ["app/modelsx.py", "lib/app/models/a.py", "migrations.py", "conf/settings/prod.py"]:
            self.assertFalse(hit(path), path)

    def test_a_file_is_flagged_by_its_path_and_its_lines(self):
        rules = focus(MIGRATION, ENV, ACCESS, FLOAT,
                      {"name": "Raw SQL", "why": "unchecked SQL", "changed": "(?i:delete from)"})
        lines = {"app/migrations/0002.py": ([], []),
                 "app/views.py": (["x = os.environ['K']", "price = FloatField()"], []),
                 "app/tests/test_views.py": (["os.environ['K'] = 'x'"], []),
                 "lib/auth.py": ([], ["@login_required"]),
                 "lib/other.py": (["@login_required", "FloatField()"], ["os.environ", "DELETE FROM t"])}
        asked = []

        def changed(path, as_move):
            asked.append(path)
            return lines[path]
        flags = guard.look_here(rules, sorted(lines), changed)
        self.assertEqual(named(flags), [
            ("Migration", [("app/migrations/0002.py", "")]), ("Environment read", [("app/views.py", "")]),
            ("Access check", [("lib/auth.py", "")]), ("Float field", [("app/views.py", "")]),
            ("Raw SQL", [("lib/other.py", "")])])
        self.assertEqual(sorted(asked), sorted(set(asked)))  # each file's lines are read once
        asked.clear()
        self.assertEqual(len(guard.look_here(focus(MIGRATION), sorted(lines), changed)), 1)
        self.assertEqual(asked, [])  # a rule with only paths reads no lines
        self.assertEqual(guard.look_here(rules, [], changed), [])

    def test_a_file_changed_and_changed_back_flags_by_its_path(self):
        flags = guard.look_here(focus(MIGRATION, ENV), ["app/views.py"],
                                lambda path, as_move: (["os.environ"], []), ["app/migrations/0002.py", "app/views.py"])
        self.assertEqual(named(flags), [("Migration", [("app/migrations/0002.py", "changed and changed back")]),
                                        ("Environment read", [("app/views.py", "")])])

    def test_tier_is_the_highest_rule_flagging_the_final_diff(self):
        a, b = [("a", "")], [("b", "")]
        self.assertEqual(guard.focus_tier([]), "")
        self.assertEqual(guard.focus_tier([(focus(ACCESS)[0], a)]), "")
        self.assertEqual(guard.focus_tier([(focus(ENV)[0], a), (focus(MIGRATION)[0], b)]), "high")
        # A file changed and changed back is listed, but nothing of it is left to raise the rating.
        self.assertEqual(guard.focus_tier([(focus(MIGRATION)[0], [("b", "changed and changed back")])]), "")

    def test_a_regex_too_big_to_compile_is_a_broken_rule(self):
        with self.assertRaises(guard.Refused):
            focus(dict(ENV, added="a{99999999999}"))


class FocusRendering(unittest.TestCase):
    def ok(self, tier="low"):
        r = Result().ok()
        r["brief"] = brief(risk={"tier": tier, "why": "input checks only.", "items": [], "undo": "revert the merge."})
        return r

    def body(self, flags, tier="low", paths=("a",), focus_error=""):
        return guard.pr_body(self.ok(tier), "7", "https://r", list(paths), "implement", lambda p: True,
                             flags=flags, focus_error=focus_error)

    def test_where_to_look_leads_review_focus(self):
        flags = [(focus(MIGRATION)[0], [("app/migrations/0002.py", ""), ("app/migrations/0001.py", "changed and changed back")]),
                 (focus(ACCESS)[0], [("app/views.py", "")])]
        body = self.body(flags)
        section = body[body.index("## Review focus"):body.index("## How it was verified")]
        self.assertEqual(section.split("\n")[2:6], [
            "- **Where to look:** the files the project's review rules flag (found by the factory, not the agent)",
            "  - **Migration** (high risk: changes the database): `app/migrations/0002.py`, "
            "`app/migrations/0001.py` (changed and changed back)",
            "  - **Access check** (who may call what): `app/views.py`",
            "- the boolean rule"])
        self.assertNotIn("Where to look", self.body([]))

    def test_every_flagged_file_is_named(self):
        # Decoys can't push the real file out of the list.
        hits = [(f"app/a{n}/migrations/0001.py", "") for n in range(12)] + [("app/z/migrations/0042.py", "")]
        body = self.body([(focus(MIGRATION)[0], hits)])
        for path, _ in hits:
            self.assertIn(f"`{path}`", body)

    def test_long_paths_are_cut_in_the_middle(self):
        long = "app/migrations/" + "d" * 400 + "/0001_x.py"
        line = self.body([(focus(MIGRATION)[0], [(long, "")])])
        shown = re.search(r"database\): (\S+)", line).group(1)
        self.assertLess(len(shown), guard.MAX_SHOWN_PATH + 60)
        self.assertIn(r"\[\.\.\.\]", shown)
        self.assertTrue(shown.endswith(r"0001\_x\.py"))

    def test_odd_paths_are_literal_text(self):
        odd = "app/migrations/a`x`.py fe\u200bes\u0430.py"
        line = self.body([(focus(MIGRATION)[0], [(odd, "")])])
        self.assertIn(r"(high risk: changes the database): app\/migrations\/a\`x\`\.py fe\[U\+200B\]es\[U\+0430\]\.py", line)
        forged = "app/migrations/a\n  - **Money** (x): `app/fees.py`"
        line = self.body([(focus(MIGRATION)[0], [(forged, "")])])
        self.assertIn(r"app\/migrations\/a\[U\+000A\]  \- \*\*Money\*\* \(x\)\: \`app\/fees\.py\`", line)
        self.assertNotIn("`app/fees.py`", line)
        # A final line break is shown too, never left inside a code span.
        line = self.body([(focus(MIGRATION)[0], [("app/migrations/0001_x.py\n", "")])])
        self.assertIn(r"app\/migrations\/0001\_x\.py\[U\+000A\]", line)

    def test_a_rule_above_the_agents_rating_leads_the_risk_line(self):
        migration, env = focus(MIGRATION)[0], focus(ENV)[0]
        a, b = [("a", "")], [("b", "")]
        self.assertIn("**High** by the project's review rules (Migration); the agent rated it **Low**: input checks only\\.",
                      self.body([(env, a), (migration, b)]))
        self.assertIn("**Medium** by the project's review rules (Environment read); the agent rated it **Low**:",
                      self.body([(env, a)]))
        self.assertIn("## Risk\n\n**High**: input checks only", self.body([(env, a), (migration, b)], "high"))
        self.assertIn("## Risk\n\n**Low**: input checks only", self.body([(focus(ACCESS)[0], a)]))

    def test_the_copy_carries_the_rules_rating(self):
        migration, env = focus(MIGRATION)[0], focus(ENV)[0]
        a, b = [("a", "")], [("b", "")]

        def copy(flags, tier="low"):
            body = guard.pr_body(self.ok(tier), "7", "https://r", ["a"], "implement", lambda p: True,
                                 flags=flags, head=HEAD)
            return markers.find(body, "brief", anywhere=True)
        got = copy([(env, a), (migration, b)])
        self.assertEqual(got["risk"], {"tier": "high", "by": ["Migration"]})
        self.assertEqual(got["brief"]["risk"]["tier"], "low")
        self.assertNotIn("risk", copy([(env, a), (migration, b)], "high"))
        self.assertNotIn("risk", copy([]))

    def test_rules_that_dont_load_say_so(self):
        body = self.body([], focus_error="factory.json review.focus rule 2: added isn't a regex")
        self.assertIn("- **Where to look is off:** the project's review rules didn't load (factory\\.json review\\.focus "
                      "rule 2\\: added isn\\'t a regex). Fix `factory.json`'s `review.focus`", body)
        self.assertIn("## Risk\n\n**Low**:", body)
        comment = guard.revise_comment(Revise().ok(), 1, 3, "https://r", ["a"], [], "broken")
        self.assertIn("### Where to look\n\n- **Where to look is off:**", comment)

    def test_changed_paths_render_safely_everywhere(self):
        odd = "ops/sdlc/knowledge/a`@cd`.yaml"
        self.assertNotIn("`ops/sdlc/knowledge/a`", self.body([], paths=("a", odd)))
        comment = guard.revise_comment(Revise().ok(), 1, 3, "https://r", ["app/a`b.py", "app/c.py"])
        self.assertIn("  - `app/c.py`", comment)
        self.assertNotIn("`app/a`", comment)
        add = {"what": "Fix", "why": "Same file", "paths": ["app/a`b.py"], "verified": "pytest"}
        body = guard.pr_body(Result().ok(add_ons=[add]), "7", "https://r", ["app/a`b.py"], "implement", 
                             lambda p: True)
        self.assertIn("- **Fix**: Same file\n", body)
        self.assertIn(r"- **Add-on, Fix** (files: app\/a\`b\.py): pytest", body)

    def test_a_revision_lists_what_it_flags(self):
        flags = [(focus(MIGRATION)[0], [("app/migrations/0003.py", "")])]
        comment = guard.revise_comment(Revise().ok(), 1, 3, "https://r", ["app/migrations/0003.py"], flags)
        section = comment[comment.index("### Where to look"):comment.index("### How it was verified")]
        self.assertIn("- **Migration** (high risk: changes the database): `app/migrations/0003.py`", section)
        self.assertLess(comment.index("### What you asked for"), comment.index("### Where to look"))
        self.assertNotIn("Where to look", guard.revise_comment(Revise().ok(), 1, 3, "https://r", ["a"]))


# Long enough that git still sees a move after a one-line edit.
JOBS = "".join(f"def job_{n}():\n    return {n}\n\n" for n in range(8)) + "def purge():\n    {delete}\n    return {value}\n"


class FocusDiffs(unittest.TestCase):
    """The diff readers against throwaway repositories, and main()'s range in each publish job's checkout."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.src = self.root / "src"
        self.src.mkdir()
        run("git", "init", "-q", "-b", "main", cwd=self.src)
        run("git", "config", "user.email", "t@example.com", cwd=self.src)
        run("git", "config", "user.name", "t", cwd=self.src)
        self.write("app/views.py", "a = 1\n-- old comment\n")
        self.write("app/jobs.py", JOBS.format(delete="Job.objects.all().delete()", value=1))
        self.commit("base")
        self.base = self.rev("HEAD")
        self.cwd = os.getcwd()
        patcher = mock.patch.object(guard, "fallback_paths", return_value=())
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        os.chdir(self.cwd)
        self.tmp.cleanup()

    def write(self, path, text):
        p = self.src / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode() if isinstance(text, str) else text)

    def commit(self, msg):
        run("git", "add", "-A", cwd=self.src)
        run("git", "commit", "-q", "-m", msg, cwd=self.src)

    def rev(self, ref):
        return subprocess.run(["git", "rev-parse", ref], cwd=self.src, check=True,
                              capture_output=True, text=True).stdout.strip()

    def flags(self, *rules):
        os.chdir(self.src)
        return named(guard.focus_flags(focus(*rules), self.base, self.rev("HEAD")))

    def test_added_and_removed_lines(self):
        self.write("app/views.py", "a = 2\n++ new\n")
        self.commit("change")
        os.chdir(self.src)
        added, removed = guard.changed_lines(self.base, self.rev("HEAD"), "app/views.py")
        self.assertEqual(added, ["a = 2", "++ new"])  # content that looks like a diff header is still content
        self.assertEqual(removed, ["a = 1", "-- old comment"])

    def test_long_lines_and_nul_bytes_hide_nothing(self):
        self.write("app/long.py", "x = 1; " + " " * 5000 + "price = FloatField()\n")
        self.write("app/nul.js", b"// \0\nexport const k = os.environ.K;\n")
        self.commit("add")
        self.assertEqual(self.flags(FLOAT, ENV), [("Float field", [("app/long.py", "")]),
                                                  ("Environment read", [("app/nul.js", "")])])

    def test_pathspecs_are_literal(self):
        self.write("app/*.py", "x = 1\n")
        self.write("app/other.py", "secret = os.environ['K']\n")
        self.commit("add")
        os.chdir(self.src)
        self.assertEqual(guard.changed_lines(self.base, self.rev("HEAD"), "app/*.py"), (["x = 1"], []))

    def test_a_file_changed_and_changed_back(self):
        self.write("app/migrations/0002.py", "op = 1\n")
        self.write("app/views.py", "a = os.environ['A']\n-- old comment\n")
        self.commit("one")
        (self.src / "app/migrations/0002.py").unlink()
        self.write("app/views.py", "a = 1\n-- old comment\n")
        self.commit("back")
        self.assertEqual(self.flags(MIGRATION, ENV),
                         [("Migration", [("app/migrations/0002.py", "changed and changed back")])])
        self.assertEqual(guard.focus_flags([], self.base, self.rev("HEAD")), [])

    def test_a_move_counts_only_what_it_changes(self):
        bulk = {"name": "Bulk write", "why": "many rows", "tier": "high", "added": r"\.delete\(",
                "removed": r"\.delete\("}
        jobs = {"name": "Jobs", "why": "the job code", "paths": ["/app/jobs.py", "/app/tasks.py"]}
        run("git", "mv", "app/jobs.py", "app/tasks.py", cwd=self.src)
        self.commit("move")
        self.assertEqual(self.flags(bulk, jobs), [("Jobs", [("app/jobs.py", ""), ("app/tasks.py", "")])])
        self.write("app/tasks.py", JOBS.format(delete="Job.objects.all().delete()", value=2))
        self.commit("edit")
        self.assertEqual(self.flags(bulk), [])
        self.write("app/tasks.py", JOBS.format(delete="Job.objects.filter(old=True).delete()", value=2))
        self.commit("edit the delete")
        self.assertEqual(self.flags(bulk), [("Bulk write", [("app/tasks.py", "")])])

    def test_a_directory_replaced_by_a_file_reads_only_the_file(self):
        self.write("app/x/y.py", "permission_classes = [A]\n")
        self.commit("dir")
        self.base = self.rev("HEAD")
        (self.src / "app/x/y.py").unlink()
        (self.src / "app/x").rmdir()
        self.write("app/x", "hello\n")
        self.commit("file")
        os.chdir(self.src)
        self.assertEqual(guard.changed_lines(self.base, self.rev("HEAD"), "app/x"), (["hello"], []))

    def test_git_names_keep_what_isnt_utf8_visible(self):
        self.assertEqual(guard.git_names(b"a.py\0b/c.py\0"), ["a.py", "b/c.py"])
        self.assertEqual(guard.git_names(b"bad\xff.py\0"), ["bad�.py"])

    def test_a_move_across_a_rules_scope_reads_the_file_in_full(self):
        scoped = {"name": "Bulk write", "why": "many rows", "tier": "high", "paths": ["/app/"],
                  "except": ["/app/tests/**"], "changed": r"\.delete\("}
        self.write("app/tests/helpers.py", JOBS.format(delete="Job.objects.all().delete()", value=1))
        self.commit("helper")
        self.base = self.rev("HEAD")
        run("git", "mv", "app/tests/helpers.py", "app/services.py", cwd=self.src)
        self.commit("into scope")
        self.assertEqual(self.flags(scoped), [("Bulk write", [("app/services.py", "")])])
        self.base = self.rev("HEAD")
        run("git", "mv", "app/jobs.py", "app/tests/fixture.py", cwd=self.src)
        self.commit("out of scope")
        self.assertEqual(self.flags(scoped), [("Bulk write", [("app/jobs.py", "")])])  # its lines, all removed

    def test_a_move_beside_a_directory_of_the_same_name(self):
        # Pathspecs for app/q would also match app/q/a.py: a move compares the two versions directly.
        self.write("app/q", JOBS.format(delete="pass", value=1))
        self.write("app/z/a.py", "os.environ['A']\n")
        self.commit("setup")
        self.base = self.rev("HEAD")
        run("git", "mv", "app/q", "app/r", cwd=self.src)
        self.write("app/r", JOBS.format(delete="KEY = os.environ['K']", value=1))
        self.write("app/q/a.py", "a\n")
        self.write("app/q/b.py", "b\n")
        self.commit("move and edit")
        os.chdir(self.src)
        moved = guard.diff_changes(self.base, self.rev("HEAD"))[2]
        self.assertEqual(moved, {"app/r": "app/q"})
        self.assertEqual(guard.changed_lines(self.base, self.rev("HEAD"), "app/r", "app/q"),
                         (["    KEY = os.environ['K']"], ["    pass"]))
        self.assertEqual(self.flags(ENV), [("Environment read", [("app/r", "")])])

    def test_non_utf8_names_are_refused(self):
        sha = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.src, input=b"x\n", check=True,
                             capture_output=True).stdout.decode().strip()
        subprocess.run([b"git", b"update-index", b"--add", b"--cacheinfo", f"100644,{sha},".encode() + b"bad\xff.py"],
                       cwd=self.src, check=True, capture_output=True)
        run("git", "commit", "-q", "-m", "odd name", cwd=self.src)
        bundle = self.root / "out.bundle"
        run("git", "bundle", "create", "-q", str(bundle), f"{self.base}..HEAD", cwd=self.src)
        dst = self.root / "dst"
        run("git", "clone", "-q", "--no-local", "--no-checkout", f"file://{self.src}", str(dst), cwd=self.root)
        run("git", "checkout", "-q", "--detach", self.base, cwd=dst)
        os.chdir(dst)
        with self.assertRaisesRegex(guard.Refused, "isn't UTF-8"):
            guard.check_commits(str(bundle), self.base)

    # main() as each publish job runs it: in a checkout of the default branch, with the agent's bundle, and the
    # rules from a factory.json (FOCUS_SETTINGS) the test writes.
    def publish(self, bundle_from, stage, result, depth=None, env=None, settings=None, expect=0):
        run("git", "switch", "-q", "agent", cwd=self.src)
        bundle = self.root / "out.bundle"
        run("git", "bundle", "create", "-q", str(bundle), f"{bundle_from}..HEAD", cwd=self.src)
        run("git", "switch", "-q", "main", cwd=self.src)
        dst = self.root / "dst"
        # gc.auto 0, as actions/checkout sets it.
        run("git", "clone", "-q", "-c", "gc.auto=0", "--no-local", "--branch", "main", *(["--depth", str(depth)] if depth else []),
            f"file://{self.src}", str(dst), cwd=self.root)
        if not depth:
            run("git", "fetch", "-q", "origin", "agent", cwd=dst)  # factory_branch.sh fetch
        (self.root / "result.json").write_text(json.dumps(result))
        settings_file = self.root / "factory.json"
        if settings is None:
            settings = json.dumps({"review": {"focus": [MIGRATION, ENV]}})
        if settings is not False:
            settings_file.write_text(settings)
        out = self.root / "out"
        argv = ["implement_guard.py", str(bundle), bundle_from, str(self.root / "result.json"), "7", "https://r",
                str(out), stage]
        os.chdir(dst)
        with mock.patch.object(sys, "argv", argv), mock.patch.dict(os.environ, env or {}), \
                mock.patch.object(guard, "FOCUS_SETTINGS", settings_file):
            self.assertEqual(guard.main(), expect)
        if expect:
            return None
        main = (out / ("comment.md" if stage == "revise" else "pr-body.md")).read_text()
        segment = (out / "focus.md").read_text() if (out / "focus.md").exists() else None
        return main, segment

    def agent_adds_a_migration(self):
        run("git", "switch", "-q", "-c", "agent", cwd=self.src)
        self.write("app/migrations/0002.py", "op = 1\n")
        self.commit("agent")
        run("git", "switch", "-q", "main", cwd=self.src)

    def agent_adds(self, files):
        run("git", "switch", "-q", "-c", "agent", cwd=self.src)
        for path, text in files:
            self.write(path, text)
        self.commit("agent")
        run("git", "switch", "-q", "main", cwd=self.src)

    def test_main_notes_added_email_text_in_a_pr_body_without_the_address(self):
        self.agent_adds([("app/a.py", "x = 1\n# ask jane.doe@corp.io\n"), ("app/b.py", "ok = 'u@example.com'\n++c = 'bob@corp.io'\n")])
        body, _ = self.publish(self.base, "implement", Result().ok())
        self.assertIn("**Email-shaped text was added in:** `app/a.py` line 2, `app/b.py` line 2.", body)
        self.assertNotIn("jane", body)
        self.assertNotIn("corp.io", body)

    def test_main_notes_it_in_a_revision_comment(self):
        self.agent_adds([("app/a.py", "# jane@corp.io\n")])
        comment, _ = self.publish(self.base, "revise", Revise().ok(),
                                  env={"REVISION": "1", "REVISION_LIMIT": "3", "REVISION_LEDGER": LEDGER})
        self.assertIn("**Email-shaped text was added in:** `app/a.py` line 1.", comment)
        self.assertNotIn("jane", comment)

    def test_main_notes_nothing_for_reserved_addresses_and_never_fails_a_run(self):
        self.agent_adds([("app/a.py", "a = 'user@example.com'\nb = 'git@github.com:o/r.git'\n")])
        body, _ = self.publish(self.base, "implement", Result().ok())
        self.assertNotIn("Email-shaped", body)

    def test_a_note_and_the_missing_service_notice_share_the_notices_part(self):
        self.agent_adds([("app/a.py", "# jane@corp.io\n")])
        body, _ = self.publish(self.base, "implement", Result().ok(), env={"MCP_SOFT": "sentry:not-connected"})
        self.assertLess(body.index("Optional services missing"), body.index("Email-shaped text"))
        self.assertLess(body.index("Email-shaped text"), body.index("## The problem"))

    def test_the_leftovers_notice_in_a_published_body(self):
        self.agent_adds([("app/a.py", "a = 1\n")])
        body, _ = self.publish(self.base, "implement", Result().ok(),
                               env={"LEFTOVERS": json.dumps({"n": 1, "paths": ["scripts/.probe"], "kept": 1})})
        self.assertIn("**Not published:** the agent left 1 file in the checkout it never committed: `scripts/.probe`.",
                      body)
        self.assertLess(body.index("Not published"), body.index("## The problem"))

    def test_the_note_never_pushes_the_body_over_the_cap(self):
        # The body's own optional parts (the brief's copy) give way first (markers.fit); with them gone, the note shrinks
        # to its fixed line, then goes. The copy is left out here, so the note is all that can give way.
        self.agent_adds([("app/a.py", "# jane@corp.io\n")])
        no_copy = mock.patch.object(guard, "with_copy", lambda build, line: build(None))
        no_copy.start()
        self.addCleanup(no_copy.stop)
        with mock.patch.object(guard, "email_notice", return_value=""):
            plain, _ = self.publish(self.base, "implement", Result().ok())
        shutil.rmtree(self.root / "dst")
        size = len(plain.encode())
        # Room for the fixed line but not the full note: the fixed line, no paths.
        with mock.patch.object(guard, "MAX_POST", size + len(guard.EMAIL_NOTE_SHORT) + 2):
            short, _ = self.publish(self.base, "implement", Result().ok())
        self.assertIn(guard.EMAIL_NOTE_SHORT, short)
        self.assertNotIn("app/a.py", short.split("## The problem")[0])
        shutil.rmtree(self.root / "dst")
        with mock.patch.object(guard, "email_notice", return_value="x" * 5000), \
                mock.patch.object(guard, "MAX_POST", size + 20):
            dropped, _ = self.publish(self.base, "implement", Result().ok())
        self.assertNotIn("Email-shaped", dropped)
        self.assertLessEqual(len(dropped.encode()), size + 20)

    def test_an_emptied_user_data_file_turns_the_email_note_off(self):
        self.agent_adds([("app/a.py", "# jane@corp.io\n")])
        empty, kept = self.root / "user-data-empty.txt", self.root / "user-data-kept.txt"
        empty.write_text(" \n")
        kept.write_text("Keep user data out of commits.\n")
        with mock.patch.object(guard, "USER_DATA", empty):
            off, _ = self.publish(self.base, "implement", Result().ok(), env={"MCP_SOFT": "sentry:not-connected"})
        self.assertNotIn("Email-shaped", off)
        # The soft notice isn't the user-data rule's: it stays.
        self.assertIn("Optional services missing", off)
        shutil.rmtree(self.root / "dst")
        with mock.patch.object(guard, "USER_DATA", kept):
            on, _ = self.publish(self.base, "implement", Result().ok())
        self.assertIn("**Email-shaped text was added in:** `app/a.py` line 1.", on)

    def test_the_rule_is_on_unless_the_file_is_emptied(self):
        d = pathlib.Path(tempfile.mkdtemp(dir=self.root))
        for content, on in (("", False), ("  \n\t\n", False), ("Keep user data out.\n", True)):
            (d / "user-data.txt").write_text(content)
            with mock.patch.object(guard, "USER_DATA", d / "user-data.txt"):
                self.assertEqual(guard.user_data_rule(), on, repr(content))
        with mock.patch.object(guard, "USER_DATA", d / "missing.txt"):
            self.assertTrue(guard.user_data_rule())

    def test_the_locations_helper_never_raises(self):
        os.chdir(self.src)
        self.assertEqual(guard.email_locations("0" * 40, "1" * 40), [])

    def test_main_implement_in_a_shallow_checkout(self):
        self.agent_adds_a_migration()
        body, segment = self.publish(self.base, "implement", Result().ok(), depth=1)
        self.assertIn("**Migration** (high risk: changes the database): `app/migrations/0002.py`", body)
        self.assertEqual(segment, "")  # a first segment's list is in the body

    def test_main_split_takes_its_id_from_the_job_and_its_parts_from_the_record(self):
        self.write("docs/current_work/specs/d34_big_thing_spec.md", "# Spec\n")  # the approved spec D34b reuses
        self.commit("an approved spec")
        base = self.rev("HEAD")
        run("git", "switch", "-q", "-c", "agent", cwd=self.src)
        self.write("docs/current_work/planning/d34_big_thing_split.md", Result.SPLIT_DOC)
        self.write("docs/_index.md", Result.CATALOG)
        self.commit("split D34")
        run("git", "switch", "-q", "main", cwd=self.src)
        result = Result().split()
        del result["deliverable"]  # the agent doesn't return it: the job reserved it
        body, _ = self.publish(base, "split", result, env={"DELIVERABLE": "D34"})
        self.assertIn("**D34 splits into 2 parts, for your approval:**", body)
        self.assertIn("| D34b | Point-in-time join | full | D34a |", body)
        self.assertEqual(json.loads((self.root / "out" / "parts.json").read_text()),
                         [{"part": "D34a", "tier": "lite", "name": "Interval table"},
                          {"part": "D34b", "tier": "full", "name": "Point-in-time join"}])

    def agent_plans(self, doc=PLAN_DOC, **kw):
        run("git", "switch", "-q", "-c", "agent", cwd=self.src)
        self.write("docs/current_work/sdlc-lite/d15_x_plan.md", doc)
        self.commit("plan D15")
        run("git", "switch", "-q", "main", cwd=self.src)
        result = Result().plan(**kw)
        del result["deliverable"]  # the job reserved it
        return result

    ESCALATED = {"status": "escalated", "reason": "The review hit its cap.",
                 "findings": [{"severity": "major", "location": "Phase 2", "summary": "No rollback"}]}

    def test_main_plan_publishes_the_committed_brief(self):
        body, _ = self.publish(self.base, "plan", self.agent_plans(), env={"DELIVERABLE": "D15"})
        self.assertIn("**D15 plan, for your approval:** `docs/current_work/sdlc-lite/d15_x_plan.md`", body)
        self.assertIn("\n## The problem\nBad filter values are ignored", body)
        self.assertNotIn("Phase Dependencies", body)

    def test_main_plan_hands_the_notice_the_work_by_hand(self):
        # The issue's notice lists it before CD merges the plan (approval_text.py by_hand); wording never refuses a plan.
        import approval_text
        gates_ = ["- **G1**"]
        for i, (said, want) in enumerate(((mock.Mock(return_value="- Step 1 of 1: Do it"), "- Step 1 of 1: Do it\n"),
                           (mock.Mock(return_value=""), None), (mock.Mock(side_effect=KeyError("x")), None))):
            with self.subTest(want=want), mock.patch.object(guard, "plan_gate_lines", return_value=gates_), \
                    mock.patch.object(approval_text, "by_hand", said):
                if i:  # a fresh repository for each
                    self.tearDown()
                    self.setUp()
                body, _ = self.publish(self.base, "plan", self.agent_plans(), env={"DELIVERABLE": "D15"})
                self.assertIn("- **G1**", body)
                file = self.root / "out" / "by-hand.md"
                self.assertEqual(file.read_text() if file.exists() else None, want)

    def test_main_plan_moved_onto_a_newer_base_says_so(self):
        # The writer's second pass, after factory_branch.sh onto: MOVED_FROM is the base the agent worked on.
        result = self.agent_plans()
        body, _ = self.publish(self.base, "plan", result, env={"DELIVERABLE": "D15", "MOVED_FROM": "c" * 40})
        self.assertIn(f"the agent worked on `cccccccccccc`; its commits were replayed onto `{self.base[:12]}`", body)

    def test_main_refuses_a_moved_from_that_isnt_a_sha(self):
        self.publish(self.base, "plan", self.agent_plans(), env={"DELIVERABLE": "D15", "MOVED_FROM": "main"}, expect=1)

    def test_main_escalated_plan_publishes_its_brief_and_findings(self):
        body, _ = self.publish(self.base, "plan", self.agent_plans(**self.ESCALATED), env={"DELIVERABLE": "D15"})
        self.assertIn("- **Open major finding** at Phase 2: No rollback", body)
        self.assertIn("\n## The problem\nBad filter values are ignored", body)
        self.assertLess(body.index("No rollback"), body.index("## The problem"))

    def test_main_escalated_plan_without_its_brief_is_refused(self):
        # The brief as the template leaves it: an escalated stop is refused like any other.
        unwritten = PLAN_DOC.split("### The problem")[0] + "### The problem\n### What you're approving\n\n" \
            "**Review:** [N] rounds; [K] open minor findings.\n\n## Phases\n"
        with mock.patch("builtins.print") as printed:
            self.publish(self.base, "plan", self.agent_plans(unwritten, **self.ESCALATED), env={"DELIVERABLE": "D15"},
                         expect=1)
        self.assertIn("Approval Brief is missing or empty", str(printed.call_args_list))

    def test_main_plan_refuses_a_document_it_didnt_write(self):
        result = dict(self.agent_plans(), document="docs/current_work/sdlc-lite/d16_y_plan.md")
        self.publish(self.base, "plan", result, env={"DELIVERABLE": "D15"}, expect=1)

    def test_main_continued_execution_counts_every_segment(self):
        run("git", "switch", "-q", "-c", "agent", cwd=self.src)
        self.write("app/migrations/0002.py", "op = 1\n")
        self.commit("segment 1")
        segment_base = self.rev("HEAD")
        self.write("app/views.py", "a = os.environ['A']\n")
        self.commit("segment 2")
        run("git", "switch", "-q", "main", cwd=self.src)
        self.write("app/later.py", "b = os.environ['B']\n")  # the default branch moves on meanwhile
        self.commit("main moves")
        body, segment = self.publish(segment_base, "execute", Result().ok())
        self.assertIn("`app/migrations/0002.py`", body)  # segment 1, which base..head would miss
        self.assertIn("**Environment read** (medium risk: a setting production needs): `app/views.py`", body)
        self.assertNotIn("app/later.py", body)
        # The gate stop's comment gets this segment's alone.
        self.assertEqual(segment, "- **Environment read** (medium risk: a setting production needs): `app/views.py`\n")

    def test_main_counts_a_name_with_spaces_once_and_renders_the_projects_heading(self):
        run("git", "switch", "-q", "-c", "agent", cwd=self.src)
        self.write("docs/wiki/Release Notes Draft.md", "page\n")
        self.commit("agent")
        run("git", "switch", "-q", "main", cwd=self.src)
        settings = json.dumps({"review": {"focus": [], "user_changes_heading": "What changes for people"}})
        body, _ = self.publish(self.base, "implement", Result().ok(), settings=settings)
        self.assertIn("files changed: 1", body)
        self.assertIn("\n## What changes for people\n", body)
        self.assertIn("comment and add the `factory:revise` label", body)

    def test_main_reads_a_bracketed_route_folder_literally(self):
        # A Next.js dynamic segment is a glob to git unless pathspecs are literal.
        run("git", "switch", "-q", "-c", "agent", cwd=self.src)
        self.write("web/src/app/(shop)/orders/[orderId]/page.tsx", "const key = os.environ.KEY\n")
        self.commit("agent")
        run("git", "switch", "-q", "main", cwd=self.src)
        body, _ = self.publish(self.base, "implement", Result().ok())
        flagged = next(line for line in body.split("\n") if "**Environment read**" in line)
        self.assertIn("orderId", flagged)

    def test_main_publishes_with_the_default_heading_when_the_settings_dont_load(self):
        self.agent_adds_a_migration()
        settings = json.dumps({"review": {"focus": [], "user_changes_heading": "## What"}})
        body, _ = self.publish(self.base, "implement", Result().ok(), settings=settings)
        self.assertIn("\n## What changes for users\n", body)

    def test_main_continued_fix_counts_every_segment(self):
        # A direct fix carried on after an unfinished stop (unfinished.py): from the PR's head, as an execution after
        # a gate, and checked in implement mode.
        run("git", "switch", "-q", "-c", "agent", cwd=self.src)
        self.write("app/migrations/0002.py", "op = 1\n")
        self.commit("the run that stopped unfinished")
        segment_base = self.rev("HEAD")
        self.write("app/views.py", "a = os.environ['A']\n")
        self.commit("the run that carried on")
        run("git", "switch", "-q", "main", cwd=self.src)
        self.write("app/later.py", "b = os.environ['B']\n")
        self.commit("main moves")
        body, segment = self.publish(segment_base, "implement", Result().ok())
        self.assertIn("`app/migrations/0002.py`", body)
        self.assertIn("**Environment read** (medium risk: a setting production needs): `app/views.py`", body)
        self.assertNotIn("app/later.py", body)

    def test_main_continued_segment_with_nothing_flagged_says_so(self):
        run("git", "switch", "-q", "-c", "agent", cwd=self.src)
        self.write("app/migrations/0002.py", "op = 1\n")
        self.commit("segment 1")
        segment_base = self.rev("HEAD")
        self.write("README.md", "docs\n")
        self.commit("segment 2")
        run("git", "switch", "-q", "main", cwd=self.src)
        _, segment = self.publish(segment_base, "execute", Result().ok())
        self.assertEqual(segment, "- Nothing this segment changed matches the project's review rules.\n")

    def test_a_revision_needs_its_ledger_line(self):
        for line in ("", "<!-- factory-revise: 9 -->", LEDGER + "\nmore", "<!-- factory-replies: <b> -->"):
            with self.subTest(line=line), mock.patch.dict(os.environ, REVISION_LEDGER=line):
                with self.assertRaises(guard.Refused):
                    guard.revision_ledger()
        with mock.patch.dict(os.environ, REVISION_LEDGER=LEDGER):
            self.assertEqual(guard.revision_ledger(), LEDGER)

    def test_main_revise_counts_only_the_revision(self):
        run("git", "switch", "-q", "-c", "agent", cwd=self.src)
        self.write("app/migrations/0002.py", "op = 1\n")
        self.commit("the PR so far")
        pr_head = self.rev("HEAD")
        self.write("app/views.py", "a = os.environ['A']\n")
        self.commit("revision")
        run("git", "switch", "-q", "main", cwd=self.src)
        comment, segment = self.publish(pr_head, "revise", Revise().ok(),
                                        env={"REVISION": "4", "REVISION_LIMIT": "3", "REVISION_LEDGER": LEDGER})
        self.assertIn("## Revision 4, past the usual 3\n", comment)
        # The count first, where every reader anchors; the requests it answered second, in the leading block; then
        # its verification, for the app, with the head it pushed.
        lines = comment.splitlines()
        self.assertEqual(lines[:2], ["<!-- factory-revise: 4 -->", LEDGER])
        self.assertEqual(lines[3], "")
        self.assertEqual(markers.find("\n".join(lines[2:3]), "verification")["head"], self.rev("agent"))
        self.assertIn("### Where to look", comment)
        self.assertIn("`app/views.py`", comment)
        self.assertNotIn("0002", comment)
        self.assertIsNone(segment)

    def overlaps_file(self, *prs, **kw):
        path = self.root / "overlaps.json"
        path.write_text(overlaps(*prs, **kw))
        return {"OVERLAPS": str(path)}

    def test_main_lists_overlaps_in_the_body_and_a_segments_own_in_its_stop(self):
        run("git", "switch", "-q", "-c", "agent", cwd=self.src)
        self.write("app/migrations/0002.py", "op = 1\n")
        self.commit("segment 1")
        segment_base = self.rev("HEAD")
        self.write("app/views.py", "a = os.environ['A']\n")
        self.commit("segment 2")
        run("git", "switch", "-q", "main", cwd=self.src)
        env = self.overlaps_file(overlap(41, ["app/migrations/0002.py"], since=[]),
                                 overlap(42, ["app/views.py"], "conflicts", conflicts=["app/views.py"],
                                         since=["app/views.py"]))
        body, segment = self.publish(segment_base, "execute", Result().ok(), env=env)
        focus = body[body.index("## Review focus"):body.index("## How it was verified")]
        self.assertIn('  - #41 "PR 41" by someone: both change `app/migrations/0002.py`; merges cleanly', focus)
        self.assertIn("#42 ", focus)
        self.assertIn("- **Overlaps open PRs** (found by the factory, not the agent):\n"
                      '  - #42 "PR 42" by someone: both change `app/views.py`; **conflicts** in `app/views.py`\n',
                      segment)
        self.assertNotIn("#41", segment)

    def test_main_a_fresh_pr_lists_overlaps(self):
        self.agent_adds_a_migration()
        body, segment = self.publish(self.base, "implement", Result().ok(), depth=1,
                                     env=self.overlaps_file(overlap(7, ["app/migrations/0002.py"])))
        self.assertIn('  - #7 "PR 7" by someone: both change `app/migrations/0002.py`; merges cleanly', body)
        self.assertEqual(segment, "")

    def test_main_lists_overlaps_beside_the_knowledge_record_and_the_copy(self):
        # Both optional parts in one description: each where it goes, neither in the other's place.
        self.agent_adds_a_migration()
        env = {**self.overlaps_file(overlap(7, ["app/migrations/0002.py"])), "KNOWLEDGE": ""}
        body, _ = self.publish(self.base, "implement", Result().ok(), depth=1, env=env)
        # Under Review focus; then, at the tail, the agent record, the knowledge record, the brief's copy, the footer.
        order = ['  - #7 "PR 7"', "## How it was verified", "<details><summary>Agent record</summary>",
                 "**Knowledge opened", "<!-- factory-brief: ", "<sub>Opened by the factory"]
        self.assertEqual([body.index(x) for x in order], sorted(body.index(x) for x in order))

    def test_main_a_failed_read_says_so_and_publishes(self):
        self.agent_adds_a_migration()
        body, _ = self.publish(self.base, "implement", Result().ok(), depth=1,
                               env=self.overlaps_file(error="gh api graphql: HTTP 502"))
        self.assertIn("- **Overlaps open PRs:** not checked: the open PRs couldn't be read", body)

    def test_main_a_missing_record_says_so_and_publishes(self):
        self.agent_adds_a_migration()
        body, _ = self.publish(self.base, "implement", Result().ok(), depth=1,
                               env={"OVERLAPS": str(self.root / "missing.json")})
        self.assertIn("- **Overlaps open PRs:** not checked: the overlaps record isn't open_work.py's.", body)

    def test_main_a_full_description_drops_the_list_rather_than_the_run(self):
        self.agent_adds_a_migration()
        many = [overlap(n, ["app/migrations/0002.py"], title="t" * 80) for n in range(1, 11)]
        big = Result().ok()
        # A description that fits on its own, a few hundred bytes under the cap (its long problem leaves no room for the
        # brief's copy, which gives way first).
        big["brief"]["problem"] = "w" * 40_000
        body, _ = self.publish(self.base, "implement", big, depth=1)
        big["brief"]["problem"] = "w" * (40_000 + guard.MAX_POST - len(body.encode()) - 300)
        os.chdir(self.root)
        for name in ("dst", "out"):
            shutil.rmtree(self.root / name)
        body, _ = self.publish(self.base, "implement", big, depth=1, env=self.overlaps_file(*many))
        self.assertIn("- **Overlaps open PRs:** not shown: this post has no room left for the list.", body)
        self.assertLessEqual(len(body.encode()), guard.MAX_POST)

    def test_main_revise_lists_the_revisions_own_overlaps(self):
        run("git", "switch", "-q", "-c", "agent", cwd=self.src)
        self.write("app/migrations/0002.py", "op = 1\n")
        self.commit("the PR so far")
        pr_head = self.rev("HEAD")
        self.write("app/views.py", "a = os.environ['A']\n")
        self.commit("revision")
        run("git", "switch", "-q", "main", cwd=self.src)
        env = {"REVISION": "1", "REVISION_LIMIT": "3", "REVISION_LEDGER": LEDGER,
               **self.overlaps_file(overlap(41, ["app/migrations/0002.py"], since=[]),
                                    overlap(42, ["app/views.py"], since=["app/views.py"]))}
        comment, _ = self.publish(pr_head, "revise", Revise().ok(), env=env)
        section = comment[comment.index("### Other open PRs"):]
        self.assertIn("#42 ", section)
        self.assertNotIn("#41", comment)

    def test_main_publishes_when_the_rules_dont_load(self):
        self.agent_adds_a_migration()
        bad_rule = json.dumps({"review": {"focus": [dict(MIGRATION, name="")]}})
        for settings, reason in [("{not json", "Expecting property name"), (False, "No such file"),
                                 (bad_rule, "name must be 1 to 40 characters"),
                                 (json.dumps({"review": {"fokus": []}}), "may hold only focus")]:
            with self.subTest(reason=reason):
                for leftover in ("dst", "out"):
                    subprocess.run(["rm", "-rf", str(self.root / leftover)], check=True)
                (self.root / "factory.json").unlink(missing_ok=True)
                body, _ = self.publish(self.base, "implement", Result().ok(), settings=settings)
                self.assertIn("**Where to look is off:** the project's review rules didn't load (", body)
                self.assertIn(re.sub(r"([!-/:-@\[-`{-~])", r"\\\1", reason), body)

    def test_main_refuses_a_description_over_the_cap(self):
        self.agent_adds_a_migration()
        with mock.patch.object(guard, "MAX_POST", 500):
            self.assertIsNone(self.publish(self.base, "implement", Result().ok(), expect=1))



def overlap(number, shared=("a.py",), result="clean", **kw):
    return {"number": number, "draft": False, "title": f"PR {number}", "author": "someone", "shared": list(shared),
            "result": result, **kw}


def overlaps(*prs, error="", truncated=False, partial=0):
    return json.dumps({"error": error, "prs": list(prs), "truncated": truncated, "partial": partial})


class OverlapRendering(unittest.TestCase):
    """Overlaps open PRs (D7 rule 5): open_work.py overlaps's record, rendered under Review focus, after Where to
    look; in a revision's comment and a continued execution's segment, by each one's own files."""

    def test_the_list(self):
        text = overlaps(overlap(412, ["webhooks/send.py"], "conflicts", conflicts=["webhooks/send.py"], draft=True,
                                title="Retry webhook sends on timeout", author="some-login"),
                        overlap(398, ["log/delivery.py"], title="Log delivery failures"),
                        overlap(399, ["x.py"], "theirs"), overlap(400, ["y.py"], "untested", why="compare: 404"))
        self.assertEqual(guard.overlap_lines(text), [
            "- **Overlaps open PRs** (found by the factory, not the agent):",
            '  - #412 (draft) "Retry webhook sends on timeout" by some-login: both change `webhooks/send.py`; '
            "**conflicts** in `webhooks/send.py`",
            '  - #398 "Log delivery failures" by someone: both change `log/delivery.py`; merges cleanly',
            '  - #399 "PR 399" by someone: both change `x.py`; it already conflicts with the default branch, so the '
            "two weren't tested together",
            '  - #400 "PR 400" by someone: both change `y.py`; the merge wasn\'t tested'])

    def test_other_peoples_text_is_literal(self):
        long = "Fix @someone's <!-- factory-stage: x --> [link](https://x) #12 " + "y" * 100
        (line,) = guard.overlap_lines(overlaps(overlap(5, title=long, author="@not a login")))[1:]
        self.assertNotIn("<!--", line)
        self.assertNotRegex(line, r"@[A-Za-z0-9]")
        self.assertNotIn("](", line)
        self.assertIn("#​12", line)
        self.assertTrue(line.startswith("  - #5 "))
        title = line.split('"')[1]
        self.assertLessEqual(len(title.replace("\\", "")), 80 + 20)
        self.assertIn("…", title)

    def test_caps(self):
        many = [overlap(n, [f"f{i}.py" for i in range(8)], "conflicts", conflicts=[f"f{i}.py" for i in range(7)])
                for n in range(1, 14)]
        lines = guard.overlap_lines(overlaps(*many, truncated=True))
        self.assertIn("it read the 100 most recently updated", lines[0])
        self.assertEqual(len(lines), 1 + 10 + 1)
        self.assertEqual(lines[-1], "  - and 3 more open PRs change the same files")
        self.assertIn("`f4.py` and 3 more; **conflicts** in", lines[1])
        self.assertTrue(lines[1].endswith("`f4.py` and 2 more"))

    def test_nothing_and_failures(self):
        self.assertEqual(guard.overlap_lines(""), [])
        self.assertEqual(guard.overlap_lines(overlaps()), [])
        self.assertEqual(guard.overlap_lines(overlaps(error="gh api graphql: HTTP 502")),
                         ["- **Overlaps open PRs:** not checked: the open PRs couldn't be read (gh api graphql\\: HTTP "
                          "502)."])
        for bad in ('"unreadable"', "{", json.dumps({"error": "", "prs": [{"number": "1"}], "truncated": False, "partial": 0}),
                    json.dumps({"error": "", "prs": [], "truncated": False}),
                    overlaps(overlap(1, result="maybe"))):
            with self.subTest(bad=bad):
                (line,) = guard.overlap_lines(bad)
                self.assertTrue(line.startswith("- **Overlaps open PRs:** not checked: the overlaps "), line)

    def test_no_credential_like_string(self):
        token = "ghp_" + "a" * 30
        (line,) = guard.overlap_lines(overlaps(overlap(5, title=f"leak {token}", author=f"x {token}")))[1:]
        self.assertNotIn(token, line)
        self.assertIn("(its title isn't shown: it holds a credential-like string) by someone:", line)
        (line,) = guard.overlap_lines(overlaps(overlap(5, ["a.py", f"keys/{token}.txt"])))[1:]
        self.assertNotIn(token, line)
        self.assertIn("`a.py`, (a path not shown: it holds a credential-like string)", line)
        # A login GitHub allows can still look like a key.
        (line,) = guard.overlap_lines(overlaps(overlap(5, author="ctx7sk-dev")))[1:]
        self.assertIn(" by someone:", line)
        (line,) = guard.overlap_lines(overlaps(error=f"gh: bad token {token}"))
        self.assertEqual(line, "- **Overlaps open PRs:** not checked: the open PRs couldn't be read.")

    def test_the_list_keeps_to_its_share_of_the_post(self):
        # Paths outside printable ASCII render several times longer: the list stops at its share, with a count.
        odd = ["\u00e9" * 250 + f"{i}.py" for i in range(5)]
        lines = guard.overlap_lines(overlaps(*[overlap(n, odd, "conflicts", conflicts=odd) for n in range(1, 11)]))
        self.assertLessEqual(len("\n".join(lines).encode()), guard.MAX_OVERLAP_BYTES + 200)
        self.assertRegex(lines[-1], r"^  - and \d+ more open PRs change the same files$")

    def test_prs_past_githubs_file_cap_are_noted(self):
        self.assertEqual(guard.overlap_lines(overlaps(partial=2)),
                         ["- **Overlaps open PRs:** none found in the files compared; 2 open PRs change over 100 "
                          "files each, and only their first 100 were compared."])
        self.assertIn("2 open PRs change over 100 files each", guard.overlap_lines(overlaps(overlap(1), partial=2))[0])

    def test_none_among_a_cut_listing_says_so(self):
        self.assertEqual(guard.overlap_lines(overlaps(truncated=True)),
                         ["- **Overlaps open PRs:** none found among the 100 most recently updated open PRs."])
        self.assertEqual(guard.overlap_lines(overlaps(overlap(1, since=[]), truncated=True), "since"),
                         ["- **Overlaps open PRs:** none found among the 100 most recently updated open PRs."])

    def test_the_list_gives_way_when_the_post_has_no_room(self):
        lines = guard.overlap_lines(overlaps(overlap(1)))
        self.assertEqual(guard.fit(lambda o: "x" * 100 + "\n".join(o), lines, 10_000), "x" * 100 + "\n".join(lines))
        notice = "- **Overlaps open PRs:** not shown: this post has no room left for the list."
        self.assertGreater(len("x" * 100 + "\n".join(lines)), 100 + len(notice))
        self.assertEqual(guard.fit(lambda o: "x" * 100 + "\n".join(o), lines, 100 + len(notice)), "x" * 100 + notice)
        self.assertEqual(guard.fit(lambda o: "x" * 200 + "\n".join(o), [], 120), "x" * 200)
        # Not even the line fits: nothing in its place.
        self.assertEqual(guard.fit(lambda o: "x" * 100 + "\n".join(o), lines, 101), "x" * 100)

    def test_a_segment_or_revision_lists_its_own(self):
        text = overlaps(overlap(1, ["a.py"], since=[]), overlap(2, ["b.py"], since=["b.py"]))
        lines = guard.overlap_lines(text, "since")
        self.assertEqual(len(lines), 2)
        self.assertIn("#2 ", lines[1])
        self.assertEqual(guard.overlap_lines(overlaps(overlap(1, ["a.py"], since=[])), "since"), [])

    def test_in_the_pr_after_where_to_look(self):
        flags = [(focus(ACCESS)[0], [("app/views.py", "")])]
        lines = guard.overlap_lines(overlaps(overlap(9)))
        body = guard.pr_body(FocusRendering().ok(), "7", "https://r", ["a"], "implement", lambda p: True,
                             flags=flags, overlaps=lines)
        section = body[body.index("## Review focus"):body.index("## How it was verified")].split("\n")
        where = section.index("- **Where to look:** the files the project's review rules flag (found by the factory, "
                              "not the agent)")
        self.assertEqual(section[where + 2:where + 5], lines + ["- the boolean rule"])

    def test_in_a_revision_comment(self):
        lines = guard.overlap_lines(overlaps(overlap(9, since=["a.py"])), "since")
        body = guard.revise_comment(Revise().ok(), 1, 3, "https://r", ["a.py"], overlaps=lines)
        self.assertIn("### Other open PRs\n\n" + "\n".join(lines) + "\n", body)
        self.assertNotIn("Other open PRs", guard.revise_comment(Revise().ok(), 1, 3, "https://r", ["a.py"]))


if __name__ == "__main__":
    unittest.main()
