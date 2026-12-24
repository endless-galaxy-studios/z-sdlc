"""A merge of the default branch that CD asks a revision for (process/factory.md § Resolving conflicts, A merge CD asks
for): the agent's command for it (merge-default), what the publish guard takes and refuses, and the writer's part when a
workflow changed on the default branch meanwhile (factory_branch.sh merged-in). Fixture repositories stand in for GitHub."""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import implement_guard as guard  # noqa: E402
from test_implement_guard import LEDGER, check  # noqa: E402
from test_resolve import NEEDS_MERGE_TREE, RUN_URL, TOKEN, git, write  # noqa: E402

WORKFLOW = ".github/workflows/ci.yml"


def result(**kw):
    return {"status": "done", "gate": "", "reason": "", "summary": "Merged main and fixed c.", "resolve": [],
            "responses": [{"request": "Bring main in", "action": "done", "note": "Merged."}],
            "verification": [check()], "findings": [], "follow_ups": [],
            "orchestrator": {"review_rounds": 1, "agents": ["code-reviewer"], "self_edits": 0}, **kw}


@NEEDS_MERGE_TREE
class Merging(unittest.TestCase):
    """#401 as it was (2026-12-22): a PR that merges cleanly, behind a main with more commits than a run may make, among
    them a workflow, the agents' settings and a fixture holding a credential-like string."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.src = self.root / "src"
        self.src.mkdir()
        git(self.src, "init", "-q", "-b", "main")
        write(self.src, {"api/a.py": "a\n", "api/old.py": "old\n", WORKFLOW: "on: push\n", ".claude/settings.json": "{}\n"})
        self.commit(self.src, "base")
        git(self.src, "checkout", "-q", "-b", "factory/7-impl")
        write(self.src, {"api/c.py": "c\n"})
        self.commit(self.src, "the PR's work")
        self.base = git(self.src, "rev-parse", "HEAD")
        git(self.src, "checkout", "-q", "main")
        for i in range(guard.MAX_COMMITS + 1):
            write(self.src, {"api/count.py": f"{i}\n"})
            self.commit(self.src, f"main {i}")
        write(self.src, {"api/a.py": "a from main\n", WORKFLOW: "on: [push]\n", ".claude/settings.json": '{"a": 1}\n',
                         "api/tests/fixture.txt": f"key {TOKEN}\n"})
        (self.src / "api/old.py").unlink()
        self.main = self.commit(self.src, "main moves")
        # The agent's checkout: the PR's head, with the ref factory_branch.sh switch leaves.
        self.work = self.root / "work"
        git(self.root, "clone", "-q", str(self.src), str(self.work))
        # The factory's git identity, as agent_job.sh workspace sets it before the agent starts.
        git(self.work, "config", "user.name", "factory")
        git(self.work, "config", "user.email", "factory@example.invalid")
        git(self.work, "update-ref", "refs/factory/default", self.main)
        git(self.work, "checkout", "-q", "--detach", self.base)

    @staticmethod
    def commit(repo, message):
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", message)
        return git(repo, "rev-parse", "HEAD")

    def merge_default(self, expect=0):
        r = subprocess.run(["bash", str(FACTORY / "merge-default")], cwd=self.work, capture_output=True, text=True,
                           env={**os.environ, "ISSUE_NUMBER": "7"})
        self.assertEqual(r.returncode, expect, r.stdout + r.stderr)
        return r

    def bundle(self):
        out = self.root / "revise.bundle"
        git(self.work, "bundle", "create", "-q", str(out), "HEAD", f"^{self.base}")
        return out

    def writer(self):
        """The writer job's checkout: the default branch with its whole history, the PR's branch fetched."""
        pub = self.root / "pub"
        if not pub.exists():
            git(self.root, "clone", "-q", "-c", "gc.auto=0", "--no-local", "--branch", "main", f"file://{self.src}", str(pub))
        git(pub, "update-ref", "-d", "refs/factory/head", check_=False)
        git(pub, "fetch", "-q", "origin", "main", "factory/7-impl")
        git(pub, "checkout", "-q", "--detach", "origin/main")
        return pub

    def publish(self, expect=0, stage="revise", res=None):
        (self.root / "result.json").write_text(json.dumps(res or result()))
        env = {**{k: v for k, v in os.environ.items() if k != "MERGED"}, "REVISION": "1", "REVISION_LIMIT": "3",
               "REVISION_LEDGER": LEDGER, "DEFAULT_BRANCH": "main"}
        r = subprocess.run([sys.executable, "-I", str(FACTORY / "implement_guard.py"), str(self.bundle()), self.base,
                            str(self.root / "result.json"), "7", RUN_URL, str(self.root / "out"), stage],
                           cwd=self.writer(), env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, expect, r.stdout + r.stderr)
        return r.stdout if expect else (self.root / "out/comment.md").read_text()

    def merged_in(self, expect=0):
        """factory_branch.sh merged-in on the run's bundle: (what it prints, the bundle's head after it)."""
        bundle, pub = self.bundle(), self.writer()
        r = subprocess.run(["bash", str(FACTORY / "factory_branch.sh"), "merged-in", self.base, str(bundle),
                            "factory/7-impl"], cwd=pub, env={**os.environ, "RUNNER_TEMP": str(self.root), "READ_TOKEN": "t"}, capture_output=True, text=True)
        self.assertEqual(r.returncode, expect, r.stdout + r.stderr)
        if expect:
            return r.stderr, None
        return r.stdout.strip(), git(pub, "ls-remote", str(bundle), "HEAD").split()[0]


class Command(Merging):
    def test_it_makes_the_merge_git_makes(self):
        r = self.merge_default()
        self.assertEqual(git(self.work, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:], [self.base, self.main])
        self.assertEqual(git(self.work, "rev-parse", "HEAD^{tree}"),
                         git(self.work, "merge-tree", "--write-tree", self.base, self.main))
        self.assertIn("Refs #7", git(self.work, "log", "-1", "--format=%B"))
        # The checkout is the merge's, a file main deleted included, and there's nothing to commit.
        self.assertEqual((self.work / "api/a.py").read_text(), "a from main\n")
        self.assertFalse((self.work / "api/old.py").exists())
        self.assertEqual(git(self.work, "status", "--porcelain"), "")
        self.assertNotIn("can't write", r.stdout)
        self.assertIn("already", self.merge_default().stdout)

    @unittest.skipIf(os.geteuid() == 0, "root writes a read-only directory")
    def test_what_the_sandbox_wont_write_is_never_committed_back(self):
        # .github/ is read-only in the sandbox: the older workflow stays in the checkout, and committing everything must
        # not put it over main's.
        workflows = self.work / ".github/workflows"
        self.addCleanup(workflows.chmod, 0o755)
        (workflows / "ci.yml").chmod(0o444)
        workflows.chmod(0o555)
        r = self.merge_default()
        self.assertIn(f"  {WORKFLOW}\n", r.stdout)
        self.assertEqual((self.work / WORKFLOW).read_text(), "on: push\n")
        self.assertEqual(git(self.work, "status", "--porcelain"), "")
        write(self.work, {"api/c.py": "c fixed\n"})
        self.commit(self.work, "fix: c")
        self.assertEqual(git(self.work, "show", f"HEAD:{WORKFLOW}"), "on: [push]")
        self.assertIn("## Revision 1", self.publish())

    @unittest.skipIf(os.geteuid() == 0, "root writes a read-only directory")
    def test_a_file_main_deleted_never_comes_back(self):
        write(self.src, {"api/late.py": "late\n"})
        (self.src / WORKFLOW).unlink()
        gone = self.commit(self.src, "ci: gone")
        git(self.work, "fetch", "-q", "origin", "main")
        git(self.work, "update-ref", "refs/factory/default", gone)
        workflows = self.work / ".github/workflows"
        self.addCleanup(workflows.chmod, 0o755)
        workflows.chmod(0o555)
        self.assertIn(f"  {WORKFLOW}\n", self.merge_default().stdout)
        self.assertTrue((self.work / WORKFLOW).exists())
        write(self.work, {"api/c.py": "c fixed\n"})
        self.commit(self.work, "fix: c")  # git add -A
        self.assertEqual(git(self.work, "diff", "--name-only", "HEAD~1", "HEAD"), "api/c.py")

    def test_a_file_and_a_folder_that_trade_places(self):
        (self.src / "api/a.py").unlink()
        write(self.src, {"api/a.py/x.py": "x\n", "lib/y.py": "y\n"})
        self.commit(self.src, "a folder now")
        (self.src / "lib/y.py").unlink()
        (self.src / "lib").rmdir()
        write(self.src, {"lib": "a file now\n"})
        tip = self.commit(self.src, "a file now")
        git(self.work, "fetch", "-q", "origin", "main")
        git(self.work, "update-ref", "refs/factory/default", tip)
        self.merge_default()
        self.assertEqual(git(self.work, "status", "--porcelain"), "")
        self.assertEqual((self.work / "api/a.py/x.py").read_text(), "x\n")
        self.assertEqual((self.work / "lib").read_text(), "a file now\n")

    def test_it_changes_nothing_when_it_cant_merge(self):
        write(self.work, {"api/c.py": "not committed\n"})
        self.assertIn("commit your changes first", self.merge_default(1).stderr)
        git(self.work, "checkout", "-q", "--", ".")
        # Not tracked, and where main now has a file of its own: kept, never written over.
        write(self.work, {"api/count.py": "mine\n"})
        self.assertIn("  api/count.py\n", self.merge_default(1).stderr)
        self.assertEqual((self.work / "api/count.py").read_text(), "mine\n")
        (self.work / "api/count.py").unlink()
        write(self.work, {"api/a.py": "a from the PR\n"})
        head = self.commit(self.work, "a change main made too")
        r = self.merge_default(1)
        self.assertIn("api/a.py", r.stderr)
        self.assertEqual((git(self.work, "rev-parse", "HEAD"), git(self.work, "status", "--porcelain")), (head, ""))
        git(self.work, "update-ref", "-d", "refs/factory/default")
        self.assertIn("no default branch", self.merge_default(1).stderr)


class Published(Merging):
    def test_401(self):
        self.merge_default()
        write(self.work, {"api/c.py": "c fixed\n"})
        self.commit(self.work, "fix: c")
        text = self.publish()
        self.assertIn(f"**Merged `main` into this PR** at `{self.main[:7]}`", text)
        # The run's own file alone: none of main's, its commits, its workflow or its fixture.
        self.assertIn("- **Files changed in this revision:** 1\n  - `api/c.py`", text)

    def test_a_merge_isnt_one_of_the_runs_commits(self):
        self.merge_default()
        for i in range(guard.MAX_COMMITS):
            write(self.work, {"api/c.py": f"c {i}\n"})
            self.commit(self.work, f"c {i}")
        self.publish()
        write(self.work, {"api/c.py": "one more\n"})
        self.commit(self.work, "one more")
        git(self.root / "pub", "update-ref", "-d", "refs/factory/head")
        self.assertIn(f"{guard.MAX_COMMITS + 1} commits (cap {guard.MAX_COMMITS})", self.publish(1))

    def test_the_merge_alone_is_a_revision(self):
        self.merge_default()
        self.assertIn("- **Files changed in this revision:** 0", self.publish())

    def test_a_merge_after_the_runs_own_commits_and_a_second_one(self):
        write(self.work, {"api/c.py": "c fixed\n"})
        self.commit(self.work, "fix: c")
        self.merge_default()
        write(self.src, {"api/late.py": "late\n"})
        late = self.commit(self.src, "main moves again")
        git(self.work, "fetch", "-q", "origin", "main")
        git(self.work, "update-ref", "refs/factory/default", late)
        self.merge_default()
        text = self.publish()
        self.assertIn(f"at `{late[:7]}`", text)
        self.assertIn("- **Files changed in this revision:** 1\n  - `api/c.py`", text)

    def test_one_that_undoes_the_default_branch_is_refused(self):
        # What `git add -A` on a checkout the sandbox kept stale would make: a merge that puts the PR's older file back.
        tree = git(self.work, "rev-parse", f"{self.base}^{{tree}}")
        merge = git(self.work, "commit-tree", tree, "-p", self.base, "-p", self.main, "-m", "merge main")
        git(self.work, "checkout", "-q", "--detach", merge)
        self.assertIn("the merge commit changes a file git merged cleanly", self.publish(1))

    def test_another_branch_is_refused(self):
        git(self.work, "checkout", "-q", "-b", "side", self.base)
        write(self.work, {"api/side.py": "side\n"})
        self.commit(self.work, "side")
        git(self.work, "checkout", "-q", "--detach", self.base)
        git(self.work, "merge", "-q", "--no-ff", "-m", "merge side", "side")
        self.assertIn("brings in something other than the default branch", self.publish(1))

    def test_the_runs_own_commits_are_held_to_every_rule(self):
        self.merge_default()
        write(self.work, {WORKFLOW: "on: workflow_dispatch\n"})
        self.commit(self.work, "ci: my own")
        self.assertIn(f"{WORKFLOW}: ", self.publish(1))

    def test_what_the_run_wrote_before_the_merge_is_still_checked(self):
        for text, why in (("x" * (guard.MAX_BLOB_BYTES + 1), "a file version is"), (f"key {TOKEN}\n", "credential-like")):
            with self.subTest(why=why):
                git(self.work, "checkout", "-q", "--detach", self.base)
                write(self.work, {"api/mine.bin": text})
                self.commit(self.work, "mine")
                self.merge_default()
                self.assertIn(why, self.publish(1))

    def test_a_commit_main_corrected_before_it_took_it_is_refused(self):
        git(self.src, "checkout", "-q", "-b", "feature")
        write(self.src, {"api/feature.py": "wrong\n"})
        wrong = self.commit(self.src, "feature")
        write(self.src, {"api/feature.py": "right\n"})
        self.commit(self.src, "corrected")
        git(self.src, "checkout", "-q", "main")
        git(self.src, "merge", "-q", "--no-ff", "-m", "merge feature", "feature")
        git(self.work, "fetch", "-q", "origin", "main")
        git(self.work, "merge", "-q", "--no-ff", "-m", "merge main", wrong)
        self.assertIn("something other than the default branch", self.publish(1))

    def test_a_file_already_large_on_main_may_grow(self):
        write(self.src, {"docs/log.md": "line\n" * 50_000})
        tip = self.commit(self.src, "a large log")
        git(self.work, "fetch", "-q", "origin", "main")
        git(self.work, "update-ref", "refs/factory/default", tip)
        self.merge_default()
        write(self.work, {"docs/log.md": "line\n" * 50_000 + "mine\n"})
        self.commit(self.work, "log it")
        self.assertIn("`docs/log.md`", self.publish())

    def test_only_a_revision_merges(self):
        self.merge_default()
        cwd = os.getcwd()
        os.chdir(self.writer())
        try:
            with self.assertRaisesRegex(guard.Refused, "only a revision merges"):
                guard.check_commits(str(self.bundle()), self.base)
        finally:
            os.chdir(cwd)


class Writer(Merging):
    def test_nothing_without_a_merge(self):
        write(self.work, {"api/c.py": "c fixed\n"})
        head = self.commit(self.work, "fix: c")
        self.assertEqual(self.merged_in(), ("", head))

    def test_the_commit_it_merged(self):
        self.merge_default()
        head = git(self.work, "rev-parse", "HEAD")
        # main moving on is no reason to merge again: only a workflow is.
        write(self.src, {"api/late.py": "late\n"})
        self.commit(self.src, "main moves again")
        self.assertEqual(self.merged_in(), (self.main, head))

    def test_a_workflow_that_changed_meanwhile_brings_the_tip_in(self):
        # GitHub refused the App's push of a merge of an older main (2026-12-24), and took one of its tip.
        self.merge_default()
        head = git(self.work, "rev-parse", "HEAD")
        write(self.src, {WORKFLOW: "on: [push, pull_request]\n"})
        tip = self.commit(self.src, "ci: pull requests too")
        merged, new = self.merged_in()
        self.assertEqual(merged, tip)
        pub = self.root / "pub"
        git(pub, "fetch", "-q", str(self.root / "revise.bundle"), "HEAD:refs/t/head")
        self.assertEqual(git(pub, "rev-list", "--parents", "-n", "1", new).split()[1:], [head, tip])
        self.assertEqual(git(pub, "diff", "--name-only", tip, new, "--", ".github/workflows"), "")
        # A re-run of the job after its push finds that merge, though main has changed a workflow again since.
        git(self.src, "fetch", "-q", str(self.root / "revise.bundle"), "+HEAD:refs/heads/factory/7-impl")
        write(self.src, {WORKFLOW: "on: workflow_dispatch\n"})
        self.commit(self.src, "ci: by hand")
        self.assertEqual(self.merged_in(), (tip, new))

    def test_a_re_run_finds_a_push_that_needed_no_second_merge(self):
        self.merge_default()
        head = git(self.work, "rev-parse", "HEAD")
        git(self.src, "fetch", "-q", str(self.bundle()), "+HEAD:refs/heads/factory/7-impl")
        write(self.src, {WORKFLOW: "on: workflow_dispatch\n"})
        self.commit(self.src, "ci: by hand")
        self.assertEqual(self.merged_in(), (self.main, head))

    def test_a_merge_that_brings_no_workflow_in_needs_no_tip(self):
        # GitHub judges only the workflows a push changes.
        self.merge_default()
        self.base = git(self.work, "rev-parse", "HEAD")
        write(self.src, {"api/late.py": "late\n"})
        late = self.commit(self.src, "main moves again")
        git(self.work, "fetch", "-q", "origin", "main")
        git(self.work, "update-ref", "refs/factory/default", late)
        self.merge_default()
        head = git(self.work, "rev-parse", "HEAD")
        write(self.src, {WORKFLOW: "on: workflow_dispatch\n"})
        self.commit(self.src, "ci: by hand")
        git(self.src, "fetch", "-q", str(self.work), f"+{self.base}:refs/heads/factory/7-impl")
        self.assertEqual(self.merged_in(), (late, head))

    def test_a_tip_that_conflicts_stops_it(self):
        self.merge_default()
        write(self.work, {"api/a.py": "a from the run\n"})
        self.commit(self.work, "change a")
        write(self.src, {WORKFLOW: "on: [push, pull_request]\n", "api/a.py": "a from main, again\n"})
        self.commit(self.src, "main moves again")
        error, _ = self.merged_in(3)
        self.assertIn("ask for it again", error)

    def test_both_writers_ask(self):
        for name in ("factory-revise.yml", "factory-revise-doc.yml"):
            text = (FACTORY / "templates" / name).read_text()
            asks = 'merged_in=$(.github/factory/factory_branch.sh merged-in "$BASE" "$RUNNER_TEMP/in/revise.bundle" "$BRANCH")'
            self.assertEqual(text.count(asks), 1, name)
            # After the PR's branch, which the bundle builds on, and before the check of it.
            self.assertLess(text.index('factory_branch.sh fetch "$BRANCH"'), text.index(asks), name)
            self.assertLess(text.index(asks), text.index("_guard.py \"$RUNNER_TEMP/in/revise.bundle\""), name)
            self.assertIn('if [ -n "$merged_in" ] && [ "$(GH_TOKEN="$READ_TOKEN" gh api', text, name)


class Installed(unittest.TestCase):
    def test_the_agent_gets_the_command_and_what_it_merges(self):
        job, branch = ((FACTORY / f).read_text() for f in ("agent_job.sh", "factory_branch.sh"))
        self.assertIn('install -D -m 755 "$here/merge-default" /opt/factory/merge-default', job)
        self.assertIn('"$here/verify-gates" "$here/merge-default" "$CHECKS/"', job)
        self.assertLess(branch.index("update-ref refs/factory/default"), branch.index('git checkout -q --detach "$head"'))
        self.assertTrue(os.access(FACTORY / "merge-default", os.X_OK))
        for stage in ("revise", "revise-doc"):
            self.assertIn("/opt/factory/merge-default", guard.limits(stage))


if __name__ == "__main__":
    unittest.main()
