"""A resolve (process/factory.md § Resolving conflicts): the agent job's bundle of a merge of the default branch into a
factory PR (agent_job.sh bundle with MERGED) and its context (resolve-context), the publish guard's rule for the merge
(implement_guard.py with MERGED: the commits checked are the merge and what follows, and the merge may change, from
git's own merge, only the files that merge left conflicted), what CD sees (the remerge diff), and the writer's
comment when a resolve stops (resolve_notice.py). Real repositories stand in for the PR, the default branch and the
publish job's checkout."""

import base64
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))
sys.path.insert(0, str(FACTORY / "tests"))

import implement_guard as guard  # noqa: E402
import markers  # noqa: E402
from test_implement_guard import LEDGER, check  # noqa: E402

APP = json.loads((FACTORY / "factory.json").read_text())["app"]
IDENTITY = ["-c", "user.name=t", "-c", "user.email=t@e", "-c", "commit.gpgSign=false"]
RUN_URL = "https://github.com/o/r/actions/runs/77"
TOKEN = "ghp_" + "a" * 30


def git_at_least(major, minor):
    import re
    m = re.search(r"(\d+)\.(\d+)", subprocess.run(["git", "--version"], capture_output=True, text=True).stdout)
    return bool(m) and (int(m[1]), int(m[2])) >= (major, minor)


# The guard's automatic merge (merge-tree --write-tree) needs git 2.38, as the hosted runners have; the job image has 2.39.
NEEDS_MERGE_TREE = unittest.skipUnless(git_at_least(2, 38), "needs git 2.38 or later (merge-tree --write-tree)")


def git(cwd, *args, check_=True):
    r = subprocess.run(["git", *IDENTITY, *args], cwd=cwd, capture_output=True, text=True)
    if check_ and r.returncode:
        raise AssertionError(f"git {' '.join(args)}: {r.stderr}")
    return r.stdout.strip()


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def result(**kw):
    r = {"status": "done", "gate": "", "reason": "", "summary": "Kept both sides of the parser change.",
         "responses": [], "verification": [check(note="12 passed")], "findings": [], "follow_ups": [],
         "orchestrator": {"review_rounds": 1, "agents": ["fullstack-engineer"]},
         "resolve": [{"path": "api/a.py", "kept": "The PR's new check and main's renamed helper."}]}
    r.update(kw)
    return r


class Fixture(unittest.TestCase):
    """main and a factory PR off it that both change api/a.py's first line; main also changes other files, a test
    fixture holding a credential-like string among them, and adds files the PR never touches."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.src = self.root / "src"
        self.src.mkdir()
        git(self.src, "init", "-q", "-b", "main")
        write(self.src, {"api/a.py": "one\ntwo\nthree\n", "api/b.py": "b\n", "README.md": "readme\n"})
        git(self.src, "add", "-A")
        git(self.src, "commit", "-q", "-m", "base")
        git(self.src, "checkout", "-q", "-b", "factory/7-impl")
        write(self.src, {"api/a.py": "one from the PR\ntwo\nthree\n", "api/c.py": "c\n"})
        git(self.src, "add", "-A")
        git(self.src, "commit", "-q", "-m", "the PR's work")
        self.base = git(self.src, "rev-parse", "HEAD")
        git(self.src, "checkout", "-q", "main")
        write(self.src, {"api/a.py": "one from main\ntwo\nthree\n", "api/b.py": "b from main\n",
                         "api/tests/fixture.txt": f"key {TOKEN}\n", "web/new.ts": "export {}\n"})
        git(self.src, "add", "-A")
        git(self.src, "commit", "-q", "-m", "main moves")
        self.merged = git(self.src, "rev-parse", "HEAD")
        # The agent job: the PR's head with main merged in (factory_branch.sh switch --merge's), resolved by the agent.
        self.work = self.root / "work"
        git(self.root, "clone", "-q", str(self.src), str(self.work))
        git(self.work, "checkout", "-q", "--detach", self.base)
        git(self.work, "merge", "-q", "--no-ff", "--no-commit", self.merged, check_=False)
        self.assertEqual(git(self.work, "diff", "--name-only", "--diff-filter=U"), "api/a.py")

    def tearDown(self):
        self.tmp.cleanup()

    def resolve(self, files=None, message="chore: merge main into factory/7-impl to resolve conflicts"):
        write(self.work, files or {"api/a.py": "one from the PR and main\ntwo\nthree\n"})
        git(self.work, "add", "-A")
        git(self.work, "commit", "-q", "-m", message)
        return git(self.work, "rev-parse", "HEAD")

    def fix(self, files, message="fix: call the renamed helper"):
        write(self.work, files)
        git(self.work, "add", "-A")
        git(self.work, "commit", "-q", "-m", message)

    def bundle(self):
        """agent_job.sh bundle, as the revise job runs it for a resolve."""
        out = self.root / "revise" / "revise.bundle"
        checks = self.root / "checks"
        checks.mkdir(exist_ok=True)
        (checks / "excludes").write_text("")
        files = {k: self.root / k for k in ("output", "summary")}
        for f in files.values():
            f.write_text("")
        env = {**os.environ, "CHECKS": str(checks), "MERGED": self.merged, "GITHUB_OUTPUT": str(files["output"]),
               "GITHUB_STEP_SUMMARY": str(files["summary"]), "RUNNER_TEMP": str(self.root / "temp")}
        # bundle runs leftovers.py with the job image's interpreter by path: the copy under test names this one.
        tree = self.root / "tree"
        if not tree.is_dir():
            tree.mkdir()
            (tree / "agent_job.sh").write_text((FACTORY / "agent_job.sh").read_text()
                                               .replace("/usr/local/bin/python3", sys.executable))
            (tree / "leftovers.py").write_text((FACTORY / "leftovers.py").read_text())
        r = subprocess.run(["bash", str(tree / "agent_job.sh"), "bundle", self.base, str(out), "done", "done"],
                           cwd=self.work, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("bundle=yes", files["output"].read_text())
        return out, files["summary"].read_text()

    def publish(self, bundle, merged=None, res=None, expect=0, env=None):
        """The writer job: a checkout of the default branch with its whole history, the PR's branch fetched, and the
        guard run from there, as a resolve's check step runs it."""
        pub = self.root / "pub"
        if not pub.exists():
            git(self.root, "clone", "-q", "--no-local", "--branch", "main", f"file://{self.src}", str(pub))
            git(pub, "fetch", "-q", "origin", "factory/7-impl")
        (self.root / "result.json").write_text(json.dumps(res or result()))
        out = self.root / "out"
        env = {**{k: v for k, v in os.environ.items() if k != "REVISION"}, "MERGED": merged or self.merged,
               "DEFAULT_BRANCH": "main", **(env or {})}
        r = subprocess.run([sys.executable, "-I", str(FACTORY / "implement_guard.py"), str(bundle), self.base,
                            str(self.root / "result.json"), "7", RUN_URL, str(out), "revise"], cwd=pub, env=env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, expect, r.stdout + r.stderr)
        return r, (out / "comment.md").read_text() if not expect else None



@NEEDS_MERGE_TREE
class Resolve(Fixture):
    # The bundle

    def test_the_bundle_carries_the_merge_and_not_the_default_branchs_commits(self):
        merge = self.resolve()
        bundle, summary = self.bundle()
        self.assertIn("Commits since the base: 1", summary)
        heads = git(self.work, "bundle", "list-heads", str(bundle))
        self.assertEqual(heads.split(), [merge, "HEAD"])
        objects = git(self.work, "rev-list", "--objects", merge, f"^{self.base}", f"^{self.merged}")
        self.assertNotIn("fixture.txt", objects)
        # It verifies where the publish job has the default branch's history and the PR's head.
        r, comment = self.publish(bundle)
        self.assertIn("revise output accepted", r.stdout)

    def test_a_pending_merge_isnt_bundled(self):
        # The agent stopped without committing the merge: the staged merge is an uncommitted change.
        checks = self.root / "checks"
        checks.mkdir()
        (checks / "excludes").write_text("")
        out = self.root / "output"
        out.write_text("")
        r = subprocess.run(["bash", str(FACTORY / "agent_job.sh"), "bundle", self.base, str(self.root / "b.bundle"),
                            "done", "done"], cwd=self.work, capture_output=True, text=True,
                           env={**os.environ, "CHECKS": str(checks), "MERGED": self.merged,
                                "GITHUB_OUTPUT": str(out), "GITHUB_STEP_SUMMARY": str(self.root / "s")})
        self.assertNotEqual(r.returncode, 0)

    # The guard's rule for a merge

    def test_the_resolution_and_a_fix_after_it_pass(self):
        merge = self.resolve()
        self.fix({"api/c.py": "c fixed\n"})
        bundle, _ = self.bundle()
        r, comment = self.publish(bundle)
        # The default branch's fixture, with its credential-like string, isn't this PR's: it was reviewed there.
        lines = comment.splitlines()
        self.assertEqual(markers.find(comment, "resolve"),
                         {"v": 1, "head": self.base, "merged": self.merged, "status": "resolved"})
        self.assertFalse(comment.startswith("<!-- factory-revise:"))
        self.assertIn(f"\n\n## Merged `main` into this PR\n\nMerged at `{self.merged[:7]}`, with conflicts resolved in "
                      "`api/a.py`. ", comment)
        self.assertIn("- `api/a.py`: The PR\\'s new check and main\\'s renamed helper\\.", lines)
        # What the resolution chose: the remerge diff, against git's own conflicted merge.
        self.assertIn("```diff", comment)
        self.assertIn("-<<<<<<< ", comment)
        self.assertIn("+one from the PR and main", comment)
        self.assertIn("### Commits after the merge", comment)
        self.assertIn("fix\\: call the renamed helper", comment)
        self.assertIn("- **Files the resolution changed:** 2", comment)
        self.assertNotIn("web/new.ts", comment)
        self.assertNotIn(TOKEN, comment)
        self.assertIn("<sub>factory resolve", comment)

    def tip_on_top(self, bundle, files):
        """main moves on by <files>, and factory_branch.sh merged-in runs in a writer job's checkout of its new tip."""
        git(self.src, "checkout", "-q", "main")
        write(self.src, files)
        git(self.src, "add", "-A")
        git(self.src, "commit", "-q", "-m", "main moves on")
        tip = git(self.src, "rev-parse", "HEAD")
        pub = self.root / "pub"
        git(self.root, "clone", "-q", "-c", "gc.auto=0", "--no-local", "--branch", "main", f"file://{self.src}", str(pub))
        git(pub, "fetch", "-q", "origin", "factory/7-impl")
        r = subprocess.run(["bash", str(FACTORY / "factory_branch.sh"), "merged-in", self.base, str(bundle), "factory/7-impl"],
                           cwd=pub, env={**os.environ, "RUNNER_TEMP": str(self.root), "READ_TOKEN": "t"},
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return tip, r.stdout.strip()

    def with_a_workflow(self):
        """main's side of the conflict brings a workflow in: the PR stopped there for CD until 2026-12-24."""
        git(self.work, "merge", "--abort")
        git(self.src, "checkout", "-q", "main")
        write(self.src, {".github/workflows/ci.yml": "on: push\n"})
        git(self.src, "add", "-A")
        git(self.src, "commit", "-q", "-m", "ci")
        self.merged = git(self.src, "rev-parse", "HEAD")
        git(self.work, "fetch", "-q", "origin", "main")
        git(self.work, "merge", "-q", "--no-ff", "--no-commit", self.merged, check_=False)
        self.resolve()
        self.fix({"api/c.py": "c fixed\n"})
        return self.bundle()[0]

    def test_a_merge_that_brings_a_workflow_in_publishes(self):
        _, comment = self.publish(self.with_a_workflow())
        self.assertIn("- **Files the resolution changed:** 2", comment)
        self.assertNotIn("ci.yml", comment)

    def test_a_workflow_that_changed_meanwhile_brings_the_tip_in_on_top(self):
        bundle = self.with_a_workflow()
        tip, newest = self.tip_on_top(bundle, {".github/workflows/ci.yml": "on: [push]\n", "web/late.ts": "late\n"})
        self.assertEqual(newest, tip)
        _, comment = self.publish(bundle)
        # The resolve is what it was: main's merge the agent resolved, and its own fix. Nothing the tip brought in.
        self.assertEqual(markers.find(comment, "resolve")["merged"], self.merged)
        self.assertIn("- **Files the resolution changed:** 2", comment)
        self.assertIn("fix\\: call the renamed helper", comment)
        for late in ("late", "ci.yml", "main moves on"):
            self.assertNotIn(late, comment)
        head = (self.root / "out/head").read_text().strip()
        self.assertEqual(git(self.root / "pub", "diff", "--name-only", tip, head, "--", ".github/workflows"), "")
        # A revision that merged first counts the same way.
        _, comment = self.publish(bundle, res=self.revision(), env={"REVISION": "2", "REVISION_LIMIT": "3",
                                                                    "REVISION_LEDGER": LEDGER})
        self.assertIn("- **Files changed in this revision:** 2", comment)

    def test_main_moving_on_without_a_workflow_adds_nothing(self):
        bundle = self.with_a_workflow()
        head = git(self.work, "rev-parse", "HEAD")
        _, newest = self.tip_on_top(bundle, {"web/late.ts": "late\n"})
        self.assertEqual(newest, self.merged)
        self.assertEqual(git(self.root / "pub", "ls-remote", str(bundle), "HEAD").split()[0], head)

    def test_a_resolves_follow_ups_reach_cd(self):
        # The shared schema lets a resolve's review report work outside this PR: the comment lists it, as a revision's.
        self.resolve()
        bundle, _ = self.bundle()
        later = [{"title": "Split the parser module", "summary": "Both sides grew it past one concern."}]
        _, comment = self.publish(bundle, res=result(follow_ups=later))
        self.assertIn("### For later (file by hand if you want them)", comment)
        self.assertIn("Split the parser module", comment)
        _, comment = self.publish(bundle)
        self.assertNotIn("### For later", comment)

    def test_a_conflict_marker_left_in_the_resolution_is_refused(self):
        self.resolve({"api/a.py": "<<<<<<< ours\none from the PR\n=======\none from main\n>>>>>>> theirs\ntwo\nthree\n"})
        bundle, _ = self.bundle()
        r, _ = self.publish(bundle, expect=1)
        self.assertIn("still holds a conflict marker", r.stdout)

    def test_a_separator_left_alone_is_refused_and_one_both_sides_have_isnt(self):
        self.resolve({"api/a.py": "one from the PR\n=======\none from main\ntwo\nthree\n"})
        bundle, _ = self.bundle()
        r, _ = self.publish(bundle, expect=1)
        self.assertIn("api/a.py: the merge commit still holds a conflict marker", r.stdout)

    def test_names_that_fold_to_one_from_each_side_are_refused(self):
        git(self.work, "merge", "--abort")
        for branch, name in (("factory/7-impl", "api/Foo.py"), ("main", "api/foo.py")):
            git(self.src, "checkout", "-q", branch)
            write(self.src, {name: f"{branch}\n"})
            git(self.src, "add", "-A")
            git(self.src, "commit", "-q", "-m", f"{branch} adds {name}")
        self.base = git(self.src, "rev-parse", "factory/7-impl")
        self.merged = git(self.src, "rev-parse", "main")
        git(self.work, "fetch", "-q", "origin", "+factory/7-impl:refs/remotes/origin/factory/7-impl",
            "+main:refs/remotes/origin/main")
        # The merge, made from objects: a case-insensitive filesystem (this Mac's) can't hold both names in a worktree.
        auto = git(self.work, "merge-tree", "--write-tree", "--name-only", "--no-messages", self.base, self.merged,
                   check_=False).split("\n")[0]
        index = self.root / "index"
        env = {**os.environ, "GIT_INDEX_FILE": str(index)}
        subprocess.run(["git", "read-tree", auto], cwd=self.work, env=env, check=True)
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.work, input="one from both\ntwo\nthree\n",
                              capture_output=True, text=True, check=True).stdout.strip()
        subprocess.run(["git", "update-index", "--cacheinfo", f"100644,{blob},api/a.py"], cwd=self.work, env=env, check=True)
        tree = subprocess.run(["git", "write-tree"], cwd=self.work, env=env, capture_output=True, text=True,
                              check=True).stdout.strip()
        merge = git(self.work, "commit-tree", tree, "-p", self.base, "-p", self.merged, "-m", "chore: merge main")
        out = self.root / "revise" / "revise.bundle"
        out.parent.mkdir()
        git(self.work, "update-ref", "refs/heads/resolved", merge)
        git(self.work, "symbolic-ref", "HEAD", "refs/heads/resolved")
        git(self.work, "bundle", "create", "-q", str(out), "HEAD", f"^{self.base}", f"^{self.merged}")
        r, _ = self.publish(out, expect=1)
        self.assertIn("case-insensitive checkout", r.stdout)

    def test_a_note_for_each_conflicted_file_and_no_other(self):
        self.resolve()
        bundle, _ = self.bundle()
        for notes in ([], [{"path": "api/b.py", "kept": "x"}], [{"path": "api/a.py", "kept": " "}],
                      [{"path": "api/a.py", "kept": "x"}, {"path": "api/a.py", "kept": "y"}]):
            with self.subTest(notes=notes):
                r, _ = self.publish(bundle, res=result(resolve=notes) if notes else {**result(), "resolve": []},
                                    expect=1)
                self.assertIn("refused", r.stdout)

    def test_a_prs_change_git_carries_into_a_protected_path_is_refused(self):
        # main moves api/tool.py to .claude/tool.py while the PR edits it: git's merge carries the PR's edit there
        # cleanly, beside the conflict in api/a.py.
        git(self.work, "merge", "--abort")
        git(self.src, "checkout", "-q", "main")
        git(self.src, "reset", "-q", "--hard", "HEAD~1")
        write(self.src, {"api/tool.py": "\n".join(f"line {i}" for i in range(30)) + "\n"})
        git(self.src, "add", "-A")
        git(self.src, "commit", "-q", "-m", "a tool")
        tool_base = git(self.src, "rev-parse", "HEAD")
        git(self.src, "checkout", "-q", "-B", "factory/7-impl", tool_base)
        write(self.src, {"api/a.py": "one from the PR\ntwo\nthree\n",
                         "api/tool.py": "\n".join(f"line {i}" for i in range(29)) + "\nline 29 from the PR\n"})
        git(self.src, "commit", "-q", "-am", "the PR's work")
        self.base = git(self.src, "rev-parse", "HEAD")
        git(self.src, "checkout", "-q", "main")
        (self.src / ".claude").mkdir()
        git(self.src, "mv", "api/tool.py", ".claude/tool.py")
        write(self.src, {"api/a.py": "one from main\ntwo\nthree\n"})
        git(self.src, "commit", "-q", "-am", "main moves the tool")
        self.merged = git(self.src, "rev-parse", "HEAD")
        git(self.work, "fetch", "-q", "origin", "+factory/7-impl:refs/remotes/origin/factory/7-impl", "+main:refs/remotes/origin/main")
        git(self.work, "checkout", "-q", "--detach", self.base)
        git(self.work, "merge", "-q", "--no-ff", "--no-commit", self.merged, check_=False)
        self.assertIn("line 29 from the PR", (self.work / ".claude/tool.py").read_text())
        self.resolve()
        bundle, _ = self.bundle()
        r, _ = self.publish(bundle, expect=1)
        self.assertIn(".claude/tool.py", r.stdout)
        self.assertIn("the merge brings this PR's change into it", r.stdout)

    def test_a_merge_that_changes_a_file_git_merged_cleanly_is_refused(self):
        self.resolve({"api/a.py": "one from the PR and main\ntwo\nthree\n", "api/b.py": "b, and something else\n"})
        bundle, _ = self.bundle()
        r, _ = self.publish(bundle, expect=1)
        self.assertIn("api/b.py: the merge commit changes a file git merged cleanly", r.stdout)

    def test_a_credential_in_the_resolution_is_refused(self):
        self.resolve({"api/a.py": f"one {TOKEN}\ntwo\nthree\n"})
        bundle, _ = self.bundle()
        r, _ = self.publish(bundle, expect=1)
        self.assertIn("credential-like", r.stdout)

    def test_a_protected_path_in_the_resolution_is_refused(self):
        # Both sides changed .claude/ (the PR couldn't really): the resolution's path checks still apply.
        git(self.work, "merge", "--abort")
        for branch, text in (("factory/7-impl", "pr\n"), ("main", "main\n")):
            git(self.src, "checkout", "-q", branch)
            write(self.src, {".claude/settings.json": text})
            git(self.src, "add", "-A")
            git(self.src, "commit", "-q", "-m", f"{branch} changes .claude")
        self.base = git(self.src, "rev-parse", "factory/7-impl")
        self.merged = git(self.src, "rev-parse", "main")
        git(self.work, "fetch", "-q", "origin", "factory/7-impl", "main")
        git(self.work, "checkout", "-q", "--detach", self.base)
        git(self.work, "merge", "-q", "--no-ff", "--no-commit", self.merged, check_=False)
        self.resolve({"api/a.py": "one\ntwo\nthree\n", ".claude/settings.json": "both\n"})
        bundle, _ = self.bundle()
        r, _ = self.publish(bundle, expect=1)
        self.assertIn(".claude/settings.json", r.stdout)

    def test_the_merges_parents_must_be_the_prs_head_then_the_default_branchs(self):
        git(self.work, "merge", "--abort")
        # The default branch merged the other way round: its head first.
        git(self.work, "checkout", "-q", "--detach", self.merged)
        git(self.work, "merge", "-q", "--no-ff", "--no-commit", self.base, check_=False)
        self.resolve()
        bundle, _ = self.bundle()
        r, _ = self.publish(bundle, expect=1)
        self.assertIn("the PR's head", r.stdout)

    def test_a_merged_commit_off_the_default_branch_is_refused(self):
        # A commit the PR's branch has that main never did, passed as MERGED.
        git(self.work, "merge", "--abort")
        side = self.root / "side"
        git(self.root, "clone", "-q", str(self.src), str(side))
        git(side, "checkout", "-q", "--detach", self.merged)
        write(side, {"api/a.py": "one from a side branch\ntwo\nthree\n"})
        git(side, "commit", "-q", "-am", "a side branch")
        other = git(side, "rev-parse", "HEAD")
        git(self.work, "fetch", "-q", str(side), other)
        git(self.work, "checkout", "-q", "--detach", self.base)
        git(self.work, "merge", "-q", "--no-ff", "--no-commit", other, check_=False)
        self.resolve()
        out = self.root / "revise" / "revise.bundle"
        out.parent.mkdir()
        git(self.work, "bundle", "create", "-q", str(out), "HEAD", f"^{self.base}", f"^{self.merged}")
        r, _ = self.publish(out, merged=other, expect=1)
        self.assertIn("refused", r.stdout)

    def test_a_second_merge_is_the_default_branchs_too_or_refused(self):
        self.resolve()
        resolved = git(self.work, "rev-parse", "HEAD")
        git(self.src, "checkout", "-q", "main")
        write(self.src, {"README.md": "readme again\n"})
        git(self.src, "commit", "-q", "-am", "main again")
        git(self.work, "fetch", "-q", "origin", "main")
        git(self.work, "merge", "-q", "--no-ff", "-m", "merge again", "FETCH_HEAD")
        bundle, _ = self.bundle()
        self.publish(bundle)
        git(self.work, "checkout", "-q", "-b", "side", self.base)
        write(self.work, {"api/side.py": "side\n"})
        git(self.work, "add", "-A")
        git(self.work, "commit", "-q", "-m", "side")
        git(self.work, "checkout", "-q", "--detach", resolved)
        git(self.work, "merge", "-q", "--no-ff", "-m", "merge side", "side")
        bundle, _ = self.bundle()
        git(self.root / "pub", "update-ref", "-d", "refs/factory/head")
        r, _ = self.publish(bundle, expect=1)
        self.assertIn("something other than the default branch", r.stdout)

    def revision(self, **kw):
        return result(responses=[{"request": "Rename parse_bool", "action": "done", "note": "Now parse_flag."}], **kw)

    def test_a_revision_merges_first(self):
        # CD asked for a revision of a conflicted PR: it merged main first, resolved, then answered the request.
        self.resolve()
        self.fix({"api/c.py": "c renamed\n"}, "refactor: rename parse_bool")
        bundle, _ = self.bundle()
        r, comment = self.publish(bundle, res=self.revision(),
                                  env={"REVISION": "2", "REVISION_LIMIT": "3", "REVISION_LEDGER": LEDGER})
        lines = comment.splitlines()
        # The count, the requests it answered, then the resolve record, all in the leading block.
        self.assertEqual(lines[0], "<!-- factory-revise: 2 -->")
        self.assertEqual(lines[1], LEDGER)
        self.assertEqual(markers.find(comment, "resolve"),
                         {"v": 1, "head": self.base, "merged": self.merged, "status": "resolved"})
        merged_first = comment.index("### Merged `main` first")
        self.assertLess(merged_first, comment.index("### What you asked for"))
        self.assertIn("- `api/a.py`: The PR\\'s new check and main\\'s renamed helper\\.", lines)
        self.assertIn("+one from the PR and main", comment)
        self.assertIn("1. **Rename parse\\_bool**: Done.", comment)
        self.assertNotIn("web/new.ts", comment)
        self.assertNotIn(TOKEN, comment)

    def test_a_revision_that_merged_first_and_ran_out_of_time_keeps_its_merge_as_base(self):
        # CD never says a thing twice (CD, 2026-12-15): it keeps CD's requests, with where its own work started, its
        # merge: the next revision reviews its changes from there, never the default branch's the merge brought in.
        merge = self.resolve()
        self.fix({"api/c.py": "c renamed\n"}, "refactor: rename parse_bool")
        bundle, _ = self.bundle()
        res = self.revision(status="escalated", reason="time",
                            findings=[{"severity": "major", "location": "api/c.py",
                                       "summary": "Unfinished: the second request is left"}])
        r, comment = self.publish(bundle, res=res,
                                  env={"REVISION": "2", "REVISION_LIMIT": "3", "REVISION_LEDGER": LEDGER})
        kept = markers.read({"user": {"id": 1, "type": "Bot"}, "body": comment.splitlines()[1]}, "replies", 1)
        self.assertEqual((kept["action"], kept["base"]), ("stopped", merge))

    def test_a_revision_that_merged_needs_its_notes_and_one_that_didnt_lists_none(self):
        self.resolve()
        bundle, _ = self.bundle()
        env = {"REVISION": "2", "REVISION_LIMIT": "3", "REVISION_LEDGER": LEDGER}
        r, _ = self.publish(bundle, res=self.revision(resolve=[]), env=env, expect=1)
        self.assertIn("one note per conflicted file", r.stdout)

    def test_a_revision_that_couldnt_merge_first_says_why(self):
        comment = guard.revise_comment(self.revision(resolve=[]), 2, 3, RUN_URL, ["api/a.py"], skipped="dependency")
        self.assertIn("**Not merged first:** this PR conflicts with the default branch, but a dependency file would be in "
                      "conflict", comment)
        self.assertLess(comment.index("**Not merged first:**"), comment.index("### What you asked for"))
        # Each reason has its line, and resolve_notice.py prints the same for an answer with no commit.
        for why in ("dependency", "manual", "continuation"):
            with self.subTest(why=why):
                r = subprocess.run([sys.executable, "-I", str(FACTORY / "resolve_notice.py"), "skipped", why],
                                   capture_output=True, text=True)
                self.assertEqual((r.returncode, r.stdout), (0, guard.merge_skipped_line(why) + "\n"))
        self.assertNotEqual(subprocess.run([sys.executable, "-I", str(FACTORY / "resolve_notice.py"), "skipped", "x"],
                                           capture_output=True).returncode, 0)
        # The guard takes no other reason.
        self.resolve()
        bundle, _ = self.bundle()
        r, _ = self.publish(bundle, res=self.revision(), expect=1,
                            env={"REVISION": "2", "REVISION_LIMIT": "3", "REVISION_LEDGER": LEDGER,
                                 "MERGE_SKIPPED": "because"})
        self.assertIn("bad MERGE_SKIPPED", r.stdout)

    def test_a_resolve_result_is_done_with_what_each_resolution_kept(self):
        guard.check_resolve_result(result())
        for bad in (result(status="escalated"), result(resolve=[]), result(summary=" "),
                    result(responses=[{"request": "x", "action": "done", "note": ""}]), result(gate="G1"),
                    result(summary=f"see {TOKEN}"),
                    result(findings=[{"severity": "major", "location": "a", "summary": "x"}])):
            with self.subTest(bad=bad):
                with self.assertRaises(guard.Refused):
                    guard.check_resolve_result(bad)


@NEEDS_MERGE_TREE
class Remerge(unittest.TestCase):
    """What the resolution chose, as CD sees it: fenced past any run of backticks, and cut when it's too long."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        git(self.root, "init", "-q", "-b", "main")
        write(self.root, {"a.md": "one\n"})
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "base")
        self.cwd = os.getcwd()
        os.chdir(self.root)

    def tearDown(self):
        os.chdir(self.cwd)
        self.tmp.cleanup()

    def merge(self, ours, theirs, resolved):
        git(self.root, "checkout", "-q", "-b", "pr")
        write(self.root, {"a.md": ours})
        git(self.root, "commit", "-q", "-am", "pr")
        git(self.root, "checkout", "-q", "main")
        write(self.root, {"a.md": theirs})
        git(self.root, "commit", "-q", "-am", "main")
        git(self.root, "checkout", "-q", "pr")
        git(self.root, "merge", "-q", "--no-ff", "--no-commit", "main", check_=False)
        write(self.root, {"a.md": resolved})
        git(self.root, "commit", "-q", "-am", "merge")
        return git(self.root, "rev-parse", "HEAD")

    def test_a_fence_longer_than_any_backticks_inside(self):
        merge = self.merge("````\nours\n", "````\ntheirs\n", "````\nboth\n")
        lines = guard.remerge_lines(merge, ["a.md"], RUN_URL)
        self.assertIn("`````diff", lines)
        self.assertEqual(lines[-3], "`````")

    def test_too_long_is_a_link(self):
        merge = self.merge("x" * 6000 + "\n", "y" * 6000 + "\n", "z\n")
        (line,) = guard.remerge_lines(merge, ["a.md"], RUN_URL)
        self.assertIn(f"(https://github.com/o/r/commit/{merge})", line)
        self.assertIn("too long to show here", line)

    def test_a_credential_from_either_side_isnt_shown(self):
        merge = self.merge("ours\n", f"{TOKEN}\n", "both\n")
        (line,) = guard.remerge_lines(merge, ["a.md"], RUN_URL)
        self.assertIn("isn't shown here", line)
        self.assertNotIn(TOKEN, line)


class ResolveContext(Fixture):
    def test_the_conflicted_files_and_the_default_branchs_commits_on_them(self):
        conflicts = self.root / "conflicts"
        conflicts.write_bytes(b"api/a.py\0")
        ws = self.work
        # The PR's description, read with the job's token.
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text('#!/bin/sh\n[ "$2" = repos/o/r/pulls/5 ] && echo "Fixes the parser."\n')
        (bin_dir / "gh").chmod(0o755)
        env = {**os.environ, "GITHUB_WORKSPACE": str(ws), "GITHUB_STEP_SUMMARY": str(self.root / "s"), "PR": "5",
               "ISSUE_NUMBER": "7", "BRANCH": "factory/7-impl", "BASE": self.base, "DEFAULT_BRANCH": "main",
               "GITHUB_REPOSITORY": "o/r", "RUNNER_TEMP": str(self.root), "PATH": f"{bin_dir}:{os.environ['PATH']}"}
        r = subprocess.run(["bash", str(FACTORY / "agent_job.sh"), "resolve-context", self.merged, str(conflicts)],
                           cwd=ws, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        ctx = json.loads((ws / ".factory/resolve-context.json").read_text())
        mb = git(ws, "merge-base", self.base, self.merged)
        self.assertEqual(ctx, {"mode": "resolve", "pr": 5, "issue": 7, "branch": "factory/7-impl",
                               "default_branch": "main", "head": self.base, "merged": self.merged, "merge_base": mb,
                               "body": "Fixes the parser.\n", "conflicted": [{"path": "api/a.py", "default_branch_commits": [
                                   {"commit": self.merged[:7], "subject": "main moves"}]}]})
        conflicts.write_bytes(b"")
        r = subprocess.run(["bash", str(FACTORY / "agent_job.sh"), "resolve-context", self.merged, str(conflicts)],
                           cwd=ws, env=env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)


class Notice(unittest.TestCase):
    """resolve_notice.py: the writer's comment for each way a resolve ends."""

    BASE, MERGED = "a" * 40, "b" * 40

    def body(self, **env):
        import importlib
        import resolve_notice
        importlib.reload(resolve_notice)
        full = {"RUN_URL": RUN_URL, "DEFAULT_BRANCH": "main", "BASE": self.BASE, "MERGED": self.MERGED, "STATUS": "",
                "BUNDLE": "", "CLEAN": "", "DEPENDENCY": "", "WORKFLOWS": "", **env}
        old = dict(os.environ)
        os.environ.update(full)
        try:
            return resolve_notice.body()
        finally:
            os.environ.clear()
            os.environ.update(old)

    def test_a_clean_merge_is_one_line_whose_marker_tried_nothing(self):
        text = self.body(CLEAN="yes")
        self.assertIn("\nNothing to resolve: `main` at `bbbbbbb` merges into this PR cleanly now.", text)
        self.assertEqual(markers.find(text, "resolve"), {"v": 1, "head": self.BASE, "merged": self.MERGED,
                                                         "status": "clean"})

    def test_a_dependency_conflict_is_cds(self):
        text = self.body(DEPENDENCY="web/package-lock.json")
        self.assertEqual(markers.find(text, "resolve"), {"v": 1, "head": self.BASE, "merged": self.MERGED,
                                                         "status": "escalated", "why": "dependency"})
        self.assertIn("`web/package-lock.json`", text)

    def test_an_escalated_resolve_pushes_nothing_and_says_why(self):
        res = result(status="escalated", reason="Keeping both would drop main's retry.",
                     findings=[{"severity": "major", "location": "api/a.py", "summary": "Decision for CD: which retry?"}])
        text = self.body(STATUS="escalated", RESULT=json.dumps(res))
        self.assertEqual(markers.find(text, "resolve")["status"], "escalated")
        self.assertIn("**Not resolved:** Keeping both would drop main\\'s retry\\.", text)
        self.assertIn("Decision for CD", text)
        self.assertIn("Nothing was pushed", text)
        # CD's ways forward are replies on the PR (the reply handler's conflicted row): a decision is a revision's
        # request, which merges first; continue resolves again; or CD resolves it.
        self.assertIn("Reply on this PR with the decision, and a revision merges `main` in first and takes it; or, once "
                      "the cause is gone, reply that the factory should continue, and it resolves again at `main`'s head "
                      "(or dispatch the resolve); or resolve the conflict yourself.", text)
        # A failed resolve has the same ways forward.
        failed = self.body(STATUS="failed", RESULT=json.dumps(result(status="failed", reason="The checks never ran.")))
        self.assertIn("reply that the factory should continue", failed)
        self.assertNotIn("### For later", text)
        # Its review's follow-ups reach CD as a pushed resolve's do; one holding a credential-like string posts nothing.
        later = [{"title": "Split the retry helper", "summary": "Both sides grew it."}]
        text = self.body(STATUS="escalated", RESULT=json.dumps({**res, "follow_ups": later}))
        self.assertIn("### For later (file by hand if you want them)", text)
        self.assertIn("Split the retry helper", text)
        with self.assertRaises(SystemExit):
            self.body(STATUS="escalated", RESULT=json.dumps({**res, "follow_ups": [{**later[0], "summary": TOKEN}]}))

    def test_a_stopped_resolve_carries_the_knowledge_record(self):
        res = result(status="failed", reason="The checks never ran.")
        text = self.body(STATUS="failed", RESULT=json.dumps(res), KNOWLEDGE="")
        self.assertIn("**Knowledge opened:** not recorded (the agent job recorded nothing).", text)
        self.assertTrue(text.rstrip().endswith("</sub>"))

    def test_a_done_resolve_posts_the_guards_comment(self):
        comment = markers.marker("resolve", {"v": 1, "head": self.BASE, "merged": self.MERGED, "status": "resolved"})
        text = self.body(STATUS="done", BUNDLE="yes", COMMENT=base64.b64encode(comment.encode()).decode())
        self.assertEqual(text, comment)

    def test_refusals(self):
        with self.assertRaises(SystemExit):
            self.body(STATUS="escalated", RESULT=json.dumps(result(status="escalated", reason=TOKEN)))
        with self.assertRaises(SystemExit):
            self.body(STATUS="escalated", RESULT=json.dumps(result(status="escalated", reason="x", findings=[
                {"severity": "major", "location": f"api/{TOKEN}.py", "summary": "x"}])))
        with self.assertRaises(SystemExit):
            self.body(STATUS="done")
        with self.assertRaises(SystemExit):
            self.body(STATUS="escalated", BUNDLE="yes", COMMENT="")
        with self.assertRaises(SystemExit):
            self.body(DEPENDENCY="x", MERGED="main")



class Workflow(unittest.TestCase):
    """factory-revise.yml's resolve mode, as rendered."""

    @classmethod
    def setUpClass(cls):
        import yaml
        cls.flow = yaml.safe_load((FACTORY.parent / "workflows" / "factory-revise.yml").read_text())
        cls.jobs = cls.flow["jobs"]

    def step(self, job, key, value):
        return next(s for s in self.jobs[job]["steps"] if s.get(key) == value)

    def test_the_input_and_the_title(self):
        resolve = self.flow[True]["workflow_dispatch"]["inputs"]["resolve"]
        self.assertEqual((resolve["type"], resolve["default"]), ("boolean", False))
        import stages
        self.assertEqual(stages.match_title("factory-revise: PR #7 claim-resolve"), ("factory-revise.yml", "pr", 7))
        self.assertEqual(stages.match_title("factory-revise: PR #7 claim-901"), ("factory-revise.yml", "pr", 7))

    def test_the_gate_checks_the_holds(self):
        gate = self.jobs["gate"]
        self.assertEqual(gate["permissions"]["actions"], "read")
        self.assertEqual(self.step("gate", "id", "gate")["run"],
                         ".github/factory/revise_gate.sh ${{ inputs.resolve && 'resolve' || inputs.ci_run && 'ci' || 'code' }}")

    def test_the_job_merges_before_the_agent(self):
        run = self.step("revise", "id", "prepare")["run"]
        self.assertIn('merged=$(git rev-parse HEAD)', run)
        # git's merge on objects says what to do before anything is switched to (factory_branch.sh test-merge, which
        # test_factory_branch.py runs on real repositories).
        self.assertIn('verdict=$("$CHECKS/factory_branch.sh" test-merge "$BASE" "$merged")', run)
        resolve = run[run.index("# A resolve: the job, never the agent"):
                      run.index("A revision of a PR the default branch conflicts with")]
        for word, output in (("clean)", 'echo "clean=yes"'),
                             ("dependency\\ *)", 'echo "dependency=${verdict#* }"')):
            with self.subTest(word=word):
                self.assertLess(resolve.index(word), resolve.index(output))
                self.assertLess(resolve.index(output), resolve.index('switch "$BASE" --merge'))
        self.assertIn('"$CHECKS/factory_branch.sh" switch "$BASE" --merge "$merged" "$RUNNER_TEMP/conflicts"', run)
        self.assertIn('"$CHECKS/agent_job.sh" resolve-context "$merged" "$RUNNER_TEMP/conflicts"', run)
        # Before the install reads the merged tree.
        self.assertLess(run.index("switch \"$BASE\" --merge"), run.index('"$CHECKS/agent_job.sh" workspace'))
        self.assertEqual(self.step("revise", "id", "claude")["if"],
                         "steps.prepare.outputs.clean != 'yes' && steps.prepare.outputs.dependency == ''")

    def test_a_revision_of_a_conflicted_pr_merges_first(self):
        run = self.step("revise", "id", "prepare")["run"]
        # Asked only when the gate says the revision may merge (a PR into the default branch), and at a head the
        # factory carries on from, a conflict skips the merge.
        self.assertIn('if [ "${RESOLVE:-}" = true ] || [ "${MERGE_FIRST:-no}" != no ]; then', run)
        revision = run[run.index("A revision of a PR the default branch conflicts with"):]
        self.assertIn('if [ "${MERGE_FIRST:-no}" = continuation ] && [ "${verdict:-clean}" != clean ]; then '
                      'verdict=continuation; fi', revision)
        conflicts = revision[revision.index("conflicts)"):revision.index(";;")]
        self.assertLess(conflicts.index('switch "$BASE" --merge'), conflicts.index('resolve-context "$merged"'))
        self.assertIn('echo "merge-skipped=${verdict%% *}" >> "$GITHUB_OUTPUT"', revision)
        self.assertLess(revision.index('resolve-context "$merged"'), revision.index('revise-context "$merge_base"'))
        self.assertEqual(self.jobs["revise"]["env"]["MERGE_FIRST"], "${{ needs.gate.outputs.merge_first }}")
        # The knowledge map after either switch (the checkout's knowledge, as every dispatch names it).
        self.assertLess(run.rindex('factory_branch.sh" switch "$BASE"'), run.index('agent_job.sh" knowledge-map'))
        # A resolve the factory may not merge stops before the agent: CD's to merge.
        self.assertIn("protected\\ *|many\\ *)", run)
        # The prompt says the run starts mid-merge.
        self.assertIn("FACTORY_MERGE=This revision starts mid-merge", run)
        self.assertIn("${{ env.FACTORY_MERGE }}", self.step("revise", "id", "claude")["with"]["prompt"])
        package = self.step("revise", "id", "package")["run"]
        self.assertIn('elif env.MERGED != "" then (.resolve | length) > 0 or .status == "failed" or '
                      '.status == "escalated"', package)
        # One that merged must push the merge; one that stopped at it pushes nothing, and says so.
        self.assertLess(package.index('echo "stopped=yes"'),
                        package.index('"$status" done escalated awaiting-approval'))
        self.assertEqual(self.jobs["revise"]["outputs"]["stopped"], "${{ steps.package.outputs.stopped }}")
        check = self.step("writer", "id", "check")
        self.assertNotIn("unset MERGED", check["run"])
        # A PR retargeted while it ran never gets the default branch's commits.
        self.assertLess(check["run"].index("isn't into $DEFAULT_BRANCH any more"), check["run"].index("implement_guard.py"))
        # One that failed before pushing records its try for the head.
        failure = self.step("report-failure", "name", "Comment on the PR")["run"]
        self.assertIn('if [ "$PUSHED" != success ] && [[ ${BASE:-} =~ ^[0-9a-f]{40}$ ]]', failure)
        self.assertIn('body="${record}Factory revise failed', failure)
        # A failed resolve's way forward is a reply too, when its try is recorded.
        self.assertIn('if [ -n "$record" ]; then again="reply on this PR that the factory should continue', failure)
        # Its overlap list counts its own files from git's merge of the two.
        self.assertIn('merge-tree --write-tree --no-messages "$BASE" "$merged_in"', check["run"])
        # Asked for a conflicted PR's merge too: the tip goes in on top when a workflow changed there meanwhile.
        self.assertIn('if [ -z "${CI_RUN:-}" ]; then\n  merged_in=$(.github/factory/factory_branch.sh merged-in', check["run"])
        self.assertIn('"$RUNNER_TEMP/in/revise.bundle" "$since" "$BRANCH"', check["run"])
        self.assertEqual(check["env"]["MERGE_SKIPPED"], "${{ needs.revise.outputs.merge-skipped }}")

    def test_a_stopped_merge_package_check(self):
        """The package step's stop test, run as the step runs it: a revision that merged first and returned escalated
        before answering any request, or before committing the merge (the agent answered unreached requests, say), or
        failed, is stopped; one that committed the merge and answered isn't."""
        import re
        package = self.step("revise", "id", "package")["run"]
        test = re.search(r'(if \[ "\$\{RESOLVE:-\}" != true \] && \[ -n "\$\{MERGED:-\}" \].*?then)\n', package, re.S).group(1)
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp)

            def g(*a):
                return subprocess.run(["git", *IDENTITY, *a], cwd=repo, check=True, capture_output=True,
                                      text=True).stdout.strip()
            g("init", "-q", "-b", "main")
            (repo / "a").write_text("a\n")
            g("add", "a")
            g("commit", "-q", "-m", "base")
            g("checkout", "-q", "-b", "pr")
            (repo / "a").write_text("pr\n")
            g("commit", "-q", "-am", "pr")
            base = g("rev-parse", "HEAD")
            g("checkout", "-q", "main")
            (repo / "a").write_text("main\n")
            g("commit", "-q", "-am", "main")
            merged = g("rev-parse", "HEAD")
            g("checkout", "-q", "--detach", base)
            subprocess.run(["git", *IDENTITY, "merge", "--no-commit", merged], cwd=repo, capture_output=True)
            self.assertEqual(g("rev-parse", "MERGE_HEAD"), merged)

            def stopped(status, responses=(), merged_env=merged):
                res = json.dumps({"status": status, "responses": list(responses)})
                r = subprocess.run(["bash", "-c", f"set -euo pipefail; {test} echo yes; else echo no; fi"], cwd=repo,
                                   env={**os.environ, "BASE": base, "MERGED": merged_env, "status": status,
                                        "RESULT": res}, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                return r.stdout.strip()
            answered = [{"request": "x", "action": "needs-your-call", "note": ""}]
            # Mid-merge: escalated is a stop whether or not it answered; failed always is.
            self.assertEqual([stopped("escalated"), stopped("escalated", answered), stopped("failed"), stopped("done")],
                             ["yes", "yes", "yes", "no"])
            self.assertEqual(stopped("escalated", merged_env=""), "no")
            # The merge committed: escalated with its answers publishes; with none, the resolution's review stopped it.
            (repo / "a").write_text("both\n")
            g("commit", "-q", "-am", "merge")
            self.assertEqual([stopped("escalated", answered), stopped("escalated"), stopped("failed")],
                             ["no", "yes", "yes"])

    def test_a_failed_runs_record_is_a_marker_of_its_own(self):
        """report-failure's failed record, run as GitHub runs the rendered step: the marker reader reads it (one try per
        head), for a resolve and for a revision that merged first."""
        step = self.step("report-failure", "name", "Comment on the PR")
        for resolve in ("true", ""):
            with self.subTest(resolve=resolve), tempfile.TemporaryDirectory() as tmp:
                d = pathlib.Path(tmp)
                (d / "gh").write_text(f"#!/bin/bash\nfor a in \"$@\"; do case $a in body=*) printf '%s' \"${{a#body=}}\" "
                                      f"> {d}/body ;; esac; done\n")
                (d / "gh").chmod(0o755)
                env = {**os.environ, "PATH": f"{d}:{os.environ['PATH']}", "GH_REPO": "o/r", "PR": "5", "RUN_URL": RUN_URL,
                       "GATE": "success", "PREPARED": "success", "RAN": "failure", "PUSHED": "skipped",
                       "RESOLVE": resolve, "BASE": "a" * 40, "MERGED": "b" * 40}
                r = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                body = (d / "body").read_text()
                self.assertEqual(markers.read({"user": {"id": APP["user_id"]}, "body": body}, "resolve", APP["user_id"]),
                                 {"v": 1, "head": "a" * 40, "merged": "b" * 40, "status": "failed"})
                if resolve:
                    # A recorded try: continue by reply resolves again (the reply handler's conflicted row).
                    self.assertIn("then reply on this PR that the factory should continue", body)
        # A resolve that failed before its merge started records no try, so continue by reply has nothing to act on:
        # the way forward is the dispatch.
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            (d / "gh").write_text(f"#!/bin/bash\nfor a in \"$@\"; do case $a in body=*) printf '%s' \"${{a#body=}}\" "
                                  f"> {d}/body ;; esac; done\n")
            (d / "gh").chmod(0o755)
            env = {**os.environ, "PATH": f"{d}:{os.environ['PATH']}", "GH_REPO": "o/r", "PR": "5", "RUN_URL": RUN_URL,
                   "GATE": "success", "PREPARED": "failure", "PUSHED": "skipped", "RESOLVE": "true", "BASE": "a" * 40,
                   "MERGED": ""}
            r = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            body = (d / "body").read_text()
            self.assertIsNone(markers.find(body, "resolve"))
            self.assertIn("Fix the cause, then dispatch the resolve again.", body)
        # A resolve that found a clean merge and failed to say so tried nothing: no record.
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            (d / "gh").write_text(f"#!/bin/bash\nfor a in \"$@\"; do case $a in body=*) printf '%s' \"${{a#body=}}\" "
                                  f"> {d}/body ;; esac; done\n")
            (d / "gh").chmod(0o755)
            env = {**os.environ, "PATH": f"{d}:{os.environ['PATH']}", "GH_REPO": "o/r", "PR": "5", "RUN_URL": RUN_URL,
                   "GATE": "success", "PREPARED": "success", "RAN": "skipped", "PACKAGED": "skipped",
                   "CHECKED": "skipped", "PUSHED": "skipped", "RESOLVE": "true", "BASE": "a" * 40, "MERGED": "b" * 40,
                   "CLEAN": "yes"}
            r = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIsNone(markers.find((d / "body").read_text(), "resolve"))

    def test_a_resolve_publishes_only_when_done(self):
        run = self.step("revise", "id", "package")["run"]
        self.assertIn('"$CHECKS/agent_job.sh" bundle "$BASE" "$RUNNER_TEMP/revise/revise.bundle" "$status" done\n', run)
        self.assertEqual(self.step("revise", "id", "package")["env"]["MERGED"], "${{ steps.prepare.outputs.merged }}")

    def test_a_resolve_queues_with_the_prs_revisions(self):
        # One group: a revision CD asks for while a resolve works queues behind it, and starts from the resolved head.
        self.assertEqual(self.flow["concurrency"]["group"], "factory-revise-${{ inputs.pr }}")
        self.assertEqual(self.step("revise", "name", "Write MCP config")["if"],
                         self.step("revise", "id", "claude")["if"])

    def test_a_failed_resolve_posts_only_on_a_factory_pr_and_records_the_try(self):
        step = self.step("report-failure", "name", "Comment on the PR")
        run = step["run"]
        self.assertIn('if [ "$GATE" = failure ]; then exit 0; fi', run)
        self.assertIn('"status":"failed"', run)
        self.assertEqual((step["env"]["BASE"], step["env"]["MERGED"]),
                         ("${{ needs.gate.outputs.base }}", "${{ needs.revise.outputs.merged }}"))

    def test_a_pushed_resolve_whose_comment_failed_says_so(self):
        run = self.step("report-failure", "name", "Comment on the PR")["run"]
        self.assertIn('if [ "$PUSHED" = success ]; then', run)
        self.assertIn("the merge is pushed to this PR, but its comment couldn't be posted", run)

    def test_the_writer(self):
        writer = self.jobs["writer"]
        self.assertEqual(writer["env"]["MERGED"], "${{ needs.revise.outputs.merged }}")
        post = self.step("writer", "name", "Post the revision comment")["run"]
        self.assertIn("python3 -I .github/factory/resolve_notice.py", post)
        self.assertEqual(self.step("writer", "name", "Mark the revision limit")["if"],
                         "needs.revise.outputs.bundle == 'yes' && !inputs.resolve && inputs.ci_run == ''")



class DocWorkflow(unittest.TestCase):
    """factory-revise-doc.yml's resolve mode, and its revision that merges first, as rendered: a spec or plan PR's."""

    @classmethod
    def setUpClass(cls):
        import yaml
        cls.flow = yaml.safe_load((FACTORY.parent / "workflows" / "factory-revise-doc.yml").read_text())
        cls.jobs = cls.flow["jobs"]

    def step(self, job, key, value):
        return next(s for s in self.jobs[job]["steps"] if s.get(key) == value)

    def test_the_dispatch(self):
        self.assertEqual(self.flow["run-name"], "factory-revise-doc: PR #${{ inputs.pr }} claim-${{ inputs.claim || "
                                                "inputs.resolve && 'resolve' || 'none' }}")
        self.assertEqual(self.flow[True]["workflow_dispatch"]["inputs"]["resolve"]["type"], "boolean")
        self.assertEqual(self.step("gate", "id", "gate")["run"],
                         ".github/factory/revise_gate.sh ${{ inputs.resolve && 'resolve' || 'doc' }}")
        self.assertEqual(self.jobs["gate"]["permissions"]["actions"], "read")
        # One group with the PR's code revisions: a resolve queues with the PR's revisions.
        self.assertEqual(self.flow["concurrency"]["group"], "factory-revise-${{ inputs.pr }}")

    def test_the_job_merges_before_the_agent(self):
        run = self.step("revise", "id", "prepare")["run"]
        # doc: the merged tree's paths are held to the planning stage's too.
        self.assertIn('verdict=$("$CHECKS/factory_branch.sh" test-merge "$BASE" "$merged" doc)', run)
        self.assertLess(run.index('switch "$BASE" --merge "$merged"'), run.index('"$CHECKS/agent_job.sh" workspace'))
        self.assertLess(run.index('resolve-context "$merged"'), run.index('agent_job.sh" knowledge-map'))
        # A resolve has its own prompt: the planning skill, headless, by sdlc-revise's Resolve mode.
        self.assertIn('echo "/$SKILL Headless resolve for GitHub issue #$ISSUE_NUMBER', run)
        self.assertIn("sdlc-revise/SKILL.md, Resolve mode", run)
        self.assertIn("This revision starts mid-merge.", run)
        for name in ("Write MCP config", "Mark the agent's start", "Revise the document"):
            with self.subTest(step=name):
                self.assertEqual(self.step("revise", "name", name)["if"],
                                 "steps.prepare.outputs.clean != 'yes' && steps.prepare.outputs.dependency == ''")

    def test_what_it_publishes(self):
        package = self.step("revise", "id", "package")
        self.assertEqual(package["env"]["MERGED"], "${{ steps.prepare.outputs.merged }}")
        self.assertIn('"$status" awaiting-approval\n  exit 0', package["run"])
        self.assertLess(package["run"].index('echo "stopped=yes"'),
                        package["run"].index('"$status" awaiting-approval escalated'))
        # The same stop as a code revision's: escalated with no response or before the merge commit, or failed.
        self.assertIn("""[ "$(printf '%s' "$RESULT" | jq '.responses | length')" = 0 ]""", package["run"])
        self.assertIn('rev-list --min-parents=2 --count HEAD "^$BASE" "^$MERGED"', package["run"])
        self.assertIn("stop with status escalated and responses empty", self.step("revise", "id", "prepare")["run"])
        writer = self.jobs["writer"]
        self.assertEqual((writer["env"]["MERGED"], writer["env"]["RESOLVE"]),
                         ("${{ needs.revise.outputs.merged }}", "${{ inputs.resolve }}"))
        self.assertIn("unset REVISION", self.step("writer", "id", "check")["run"])
        post = self.step("writer", "name", "Post the revision and update the PR's description")["run"]
        self.assertIn('if [ "${RESOLVE:-}" = true ] || [ "${STOPPED:-}" = yes ]; then', post)
        self.assertLess(post.index("resolve_notice.py"), post.index('gh api -X PATCH "repos/$GH_REPO/pulls/$PR"'))
        self.assertEqual(self.step("writer", "name", "Mark the revision limit")["if"],
                         "needs.revise.outputs.status != 'failed' && !inputs.resolve && "
                         "needs.revise.outputs.stopped != 'yes'")
        failure = self.step("report-failure", "name", "Comment on the PR")["run"]
        self.assertIn('"status":"failed"', failure)
        self.assertIn("Factory resolve failed", failure)

    def run_post(self, **env):
        """The writer's post step, run as GitHub runs it, from a checkout of the factory, against a gh that keeps what
        it's asked to post."""
        step = self.step("writer", "name", "Post the revision and update the PR's description")
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            (d / "ws" / ".github").mkdir(parents=True)
            (d / "ws" / ".github" / "factory").symlink_to(FACTORY)
            (d / "bin").mkdir()
            (d / "bin" / "gh").write_text(f"#!/bin/bash\necho \"$*\" | cut -c1-60 >> {d}/calls\n"
                                          f"for a in \"$@\"; do case $a in body=*) printf '%s' \"${{a#body=}}\" > {d}/body ;; "
                                          f"body=@*) cp \"${{a#body=@}}\" {d}/body ;; esac; done\n")
            (d / "bin" / "gh").chmod(0o755)
            full = {**os.environ, "PATH": f"{d / 'bin'}:{os.environ['PATH']}", "GH_REPO": "o/r", "PR": "5",
                    "GH_TOKEN": "t", "RUN_URL": RUN_URL, "RUNNER_TEMP": str(d), "DEFAULT_BRANCH": "main",
                    "BASE": "a" * 40, "MERGED": "b" * 40, "STATUS": "", "BUNDLE": "", "COMMENT": "", "BODY": "",
                    "RESULT": "{}", "CLEAN": "", "DEPENDENCY": "", "WORKFLOWS": "", "STOPPED": "", "RESOLVE": "", **env}
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], env=full,
                               cwd=d / "ws", capture_output=True, text=True)
            calls = (d / "calls").read_text().splitlines() if (d / "calls").exists() else []
            body = (d / "body").read_text() if (d / "body").exists() else ""
            return r, calls, body

    def test_a_resolves_post(self):
        # Clean: one line, with the clean record, and the description isn't touched.
        r, calls, body = self.run_post(RESOLVE="true", CLEAN="yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(markers.find(body, "resolve")["status"], "clean")
        self.assertFalse([c for c in calls if "PATCH" in c])
        # Resolved: the guard's comment, as the guard wrote it; the description stays the last revision's.
        comment = markers.marker("resolve", {"v": 1, "head": "a" * 40, "merged": "b" * 40, "status": "resolved"}) + "\nMerged."
        r, calls, body = self.run_post(RESOLVE="true", STATUS="awaiting-approval", BUNDLE="yes",
                                       COMMENT=base64.b64encode(comment.encode()).decode(), BODY="Ym9keQ==")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(body, comment)
        self.assertFalse([c for c in calls if "PATCH" in c])
        # A stop with CD's decision in it (revise-doc.schema.json's findings: severity, location, summary): a resolve's,
        # and a revision's that stopped at its merge, whose revise label comes off too.
        finding = {"severity": "major", "location": "docs/_index.md",
                   "summary": "Decision for CD: keep D14's row or this plan's? Both claim the same ID."}
        res = {"status": "escalated", "reason": "Both rows can't stay.", "summary": "", "findings": [finding],
               "responses": [], "resolve": [], "verification": [], "follow_ups": [], "deferred": [], "outbound": [],
               "orchestrator": {"review_rounds": 1, "agents": []}}
        for env, lead in (({"RESOLVE": "true"}, "**Not resolved:**"),
                          ({"STOPPED": "yes"}, "**Not revised: the merge stopped.**")):
            with self.subTest(env=env):
                r, calls, body = self.run_post(STATUS="escalated", RESULT=json.dumps(res), **env)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(markers.find(body, "resolve")["status"], "escalated")
                self.assertIn(f"{lead} Both rows can\\'t stay\\.", body)
                self.assertIn("### Open findings", body)
                self.assertIn("- **Major** at docs\\/\\_index\\.md: Decision for CD\\: keep D14", body)
                self.assertEqual(bool([c for c in calls if "DELETE" in c and "factory:revise" in c]),
                                 env.get("STOPPED") == "yes")


if __name__ == "__main__":
    unittest.main()
