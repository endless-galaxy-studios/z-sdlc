"""Tests for resume_state.py: a planning run's work is saved when it stops and restored on the restart, and
nothing a planning stage couldn't publish is ever restored into the tree the next run loads settings from."""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = FACTORY / "resume_state.py"
sys.path.insert(0, str(FACTORY))

import resume_state as rs  # noqa: E402

def git(*args, cwd, check=True):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e", "-c", "gc.auto=0", "-c", "maintenance.auto=false",
                           *args], cwd=cwd, check=check,
                          capture_output=True, text=True).stdout.strip()


def write(root, path, text):
    f = root / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)


def run(*args, cwd, env=None):
    out = subprocess.run([sys.executable, "-I", str(SCRIPT), *args], cwd=cwd, capture_output=True, text=True,
                         env={**os.environ, **env} if env else None)
    assert out.returncode == 0, out.stdout + out.stderr
    return dict(line.split("=", 1) for line in out.stdout.splitlines() if "=" in line)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = pathlib.Path(self.tmp.name)
        self.src = self.root / "src"
        self.src.mkdir()
        git("init", "-q", "-b", "main", cwd=self.src)
        write(self.src, ".claude/skills/x/SKILL.md", "old skill\n")
        write(self.src, "CLAUDE.md", "old\n")
        # The services list and the script that reads it, which the stage's MCP step runs from the working tree.
        write(self.src, ".github/factory/services.py", "old services.py\n")
        write(self.src, ".github/factory/services.json", '{"services": []}\n')
        write(self.src, "docs/_index.md", "catalog\n")
        write(self.src, "api/app.py", "code\n")
        write(self.src, ".gitignore", ".factory/\n.env\n")
        git("add", "-A", cwd=self.src)
        git("commit", "-q", "-m", "base", cwd=self.src)
        self.base = git("rev-parse", "HEAD", cwd=self.src)
        # The first run's workspace.
        self.ws = self.root / "ws1"
        git("clone", "-q", "--no-local", str(self.src), str(self.ws), cwd=self.root)
        self.state = self.root / "state"

    def tearDown(self):
        self.tmp.cleanup()

    def work(self, commits=(), uncommitted=()):
        for path, text in commits:
            write(self.ws, path, text)
            git("add", "-A", cwd=self.ws)
            git("commit", "-q", "-m", f"add {path}", cwd=self.ws)
        for path, text in uncommitted:
            write(self.ws, path, text)

    def save(self):
        return run("save", str(self.state), self.base, cwd=self.ws)

    def fresh(self, main_moves=True):
        """The restart: main may have moved on (newer skills), a fresh full clone of it."""
        if main_moves:
            write(self.src, ".claude/skills/x/SKILL.md", "new skill\n")
            write(self.src, ".github/factory/services.py", "new services.py\n")
            write(self.src, ".github/factory/services.json", '{"services": ["new"]}\n')
            write(self.src, "api/app.py", "newer code\n")
            git("add", "-A", cwd=self.src)
            git("commit", "-q", "-m", "main moves", cwd=self.src)
        ws2 = self.root / "ws2"
        git("clone", "-q", "--no-local", str(self.src), str(ws2), cwd=self.root)
        return ws2, git("rev-parse", "HEAD", cwd=ws2)

    def restore(self, ws2, main, stage="spec"):
        return run("restore", str(self.state), stage, main, cwd=ws2)


class WorkBase(Base):
    """A restart starts on the earlier run's base. An agent that moves its work onto the newer main (to read
    what merged since) builds on main: its commits since the old base carry main's own commits, so packing
    them from the old base gets them refused, at publish and at the next restore. `base` measures it."""

    def restarted(self):
        self.work(commits=[("docs/current_work/specs/d1_x_spec.md", "draft 1\n")])
        self.save()
        ws2, main = self.fresh()
        self.assertEqual(self.restore(ws2, main)["restored"], "yes")
        return ws2, main

    def onto_main(self, ws2, *move):
        # Restore hides main's agent configuration in the tree (skip-worktree); the agent's own move to main
        # has to get past that the way any checkout of main would.
        tracked = [p for p in git("ls-files", "-v", cwd=ws2).splitlines() if p.startswith("S ")]
        if tracked:
            git("update-index", "--no-skip-worktree", "--", *[p[2:] for p in tracked], cwd=ws2)
        git("checkout", "-q", "--", ".", cwd=ws2)
        git(*move, cwd=ws2)

    def rebase_onto_main(self, ws2):
        self.onto_main(ws2, "rebase", "-q", "main")

    def measure(self, ws2, base, main):
        return run("base", base, main, cwd=ws2).get("base")

    def bundle(self, ws2, base):
        bundle = self.root / f"out-{base[:7]}.bundle"
        git("bundle", "create", "-q", str(bundle), f"{base}..HEAD", cwd=ws2)
        return bundle

    def publish(self, bundle, base):
        """The publish job: a checkout of the base it is given, and the guard's check of a planning stage."""
        dst = self.root / f"publish-{bundle.stem}"
        git("clone", "-q", "--no-local", str(self.src), str(dst), cwd=self.root)
        git("checkout", "-q", "--detach", base, cwd=dst)
        cwd = os.getcwd()
        os.chdir(dst)
        try:
            return rs.guard.check_commits(str(bundle), base, rs.guard.DOC_STAGE_PATHS)
        finally:
            os.chdir(cwd)

    def test_work_left_on_the_restored_base_keeps_it(self):
        ws2, main = self.restarted()
        self.assertEqual(self.measure(ws2, self.base, main), self.base)
        self.publish(self.bundle(ws2, self.base), self.base)

    def test_work_moved_onto_main_is_measured_from_main(self):
        ws2, main = self.restarted()
        self.rebase_onto_main(ws2)
        self.assertEqual(self.measure(ws2, self.base, main), main)
        # From the measured base, publish takes the agent's one commit.
        _, paths = self.publish(self.bundle(ws2, main), main)
        self.assertEqual(sorted(paths), ["docs/current_work/specs/d1_x_spec.md"])
        # From the restored base, the same work carries main's commit, which changes code: refused.
        with self.assertRaises(rs.guard.Refused):
            self.publish(self.bundle(ws2, self.base), self.base)

    def test_main_merged_into_the_work_is_refused_from_either_base(self):
        # The restart prompt says to rebase, never merge: a merge commit is refused whichever base it's checked from.
        ws2, main = self.restarted()
        self.onto_main(ws2, "merge", "-q", "--no-edit", "main")
        self.assertEqual(self.measure(ws2, self.base, main), main)
        for base in (main, self.base):
            with self.assertRaisesRegex(rs.guard.Refused, "merge"):
                self.publish(self.bundle(ws2, base), base)

    def test_work_moved_onto_main_saves_for_the_next_restore(self):
        ws2, main = self.restarted()
        self.rebase_onto_main(ws2)
        state = self.root / "state2"
        self.assertEqual(run("save", str(state), self.measure(ws2, self.base, main), cwd=ws2)["saved"], "yes")
        ws3 = self.root / "ws3"
        git("clone", "-q", "--no-local", str(self.src), str(ws3), cwd=self.root)
        out = run("restore", str(state), "spec", main, cwd=ws3)
        self.assertEqual((out["restored"], out["base"], out["commits"]), ("yes", main, "1"))

    def test_a_fresh_run_is_unchanged(self):
        self.work(commits=[("docs/current_work/specs/d1_x_spec.md", "draft 1\n")])
        self.assertEqual(self.measure(self.ws, self.base, self.base), self.base)

    def test_head_not_on_main_keeps_the_base(self):
        ws2, main = self.restarted()
        # main gone from HEAD's history (a tree the agent reset elsewhere): only the run's base can come out.
        git("checkout", "-q", "--detach", self.base, cwd=ws2)
        self.assertEqual(self.measure(ws2, self.base, main), self.base)

    def test_bad_input_prints_no_base(self):
        self.assertIsNone(self.measure(self.ws, "nope", self.base))


class OptionalServicesCarryForward(Base):
    """The optional MCP services (mcp_check.py's `soft` output) a run went without are kept with its session, so a
    resumed run's notice names them too: the earlier segment's work was done without that data. They have their own file,
    written apart from the work tree's save, so no refusal of that save (or a failed git_guard.sh) loses them."""

    def save_with(self, soft, work=True):
        run("soft-save", str(self.state), cwd=self.ws, env={"MCP_SOFT": soft})
        return run("save", str(self.state), self.base, cwd=self.ws) if work else None

    def test_a_saved_miss_comes_back_on_restore(self):
        self.work(commits=[("docs/current_work/specs/d1_x_spec.md", "draft\n")])
        self.assertEqual(self.save_with("sentry:not-connected")["saved"], "yes")
        self.assertEqual(json.loads((self.state / "work.soft.json").read_text())["soft_missing"], "sentry:not-connected")
        ws2, main = self.fresh()
        self.assertEqual(self.restore(ws2, main)["soft"], "sentry:not-connected")

    def test_nothing_missing_restores_nothing(self):
        self.work(commits=[("docs/current_work/specs/d1_x_spec.md", "draft\n")])
        self.save_with("")
        ws2, main = self.fresh()
        self.assertEqual(self.restore(ws2, main)["soft"], "")

    def test_the_union_is_what_the_next_save_stores(self):
        # Segment 1 went without sentry; segment 2 (resumed) went without typesense's tool. Segment 2's job output is the
        # union (the plan template's soft step), and that is what it saves for segment 3.
        self.work(commits=[("docs/current_work/specs/d1_x_spec.md", "draft\n")])
        self.save_with("sentry:not-connected")
        ws2, main = self.fresh()
        prior = self.restore(ws2, main)["soft"]
        union = run("soft-union", prior, "typesense:tool-missing=search", cwd=ws2)["soft"]
        self.assertEqual(union, "sentry:not-connected,typesense:tool-missing=search")
        self.assertEqual(run("soft-union", prior, "sentry:not-connected", cwd=ws2)["soft"], "sentry:not-connected")
        self.assertEqual(run("soft-union", "", "", cwd=ws2)["soft"], "")

    def test_a_refused_restore_still_carries_the_misses(self):
        # The session resumes even when its work tree can't be restored, so the notice must still name what it lacked.
        self.work(commits=[("api/app.py", "not a document\n")])
        self.save_with("sentry:not-connected")
        ws2, main = self.fresh()
        out = self.restore(ws2, main)
        self.assertEqual((out["restored"], out["soft"]), ("no", "sentry:not-connected"))

    def test_a_session_kept_without_work_json_keeps_its_misses(self):
        # git_guard.sh failing in the lost step, or the work tree's save refusing: no work.json, the misses still saved.
        self.save_with("sentry:not-connected", work=False)
        self.assertFalse((self.state / "work.json").exists())
        ws2, main = self.fresh()
        out = self.restore(ws2, main)
        self.assertEqual((out["restored"], out["soft"]), ("no", "sentry:not-connected"))

    def test_an_oversized_patch_refuses_the_save_not_the_misses(self):
        self.work(uncommitted=[("docs/big.md", "x" * (rs.MAX_PATCH_BYTES + 10))])
        run("soft-save", str(self.state), cwd=self.ws, env={"MCP_SOFT": "sentry:not-connected"})
        self.assertEqual(run("save", str(self.state), self.base, cwd=self.ws)["saved"], "no")
        self.assertEqual(self.restore(*self.fresh())["soft"], "sentry:not-connected")

    def test_no_saved_state_carries_nothing(self):
        ws2, main = self.fresh()
        self.assertEqual(self.restore(ws2, main)["soft"], "")

    def test_a_value_that_does_not_parse_becomes_the_fixed_lines_sentinel(self):
        # The state is a downloaded artifact: whatever the file says reaches an output and a comment only as parsed
        # pairs, and a value that can't be read becomes the sentinel the notice words as its fixed line, never nothing.
        ws2, main = self.fresh()
        self.state.mkdir(parents=True, exist_ok=True)
        for bad in ("evil\nsoft=x::error::y", "<!-- a -->:not-connected", "a:not-connected,junk", 7, ["a:not-connected"]):
            (self.state / "work.soft.json").write_text(json.dumps({"soft_missing": bad}))
            self.assertEqual(self.restore(ws2, main)["soft"], "unreadable", repr(bad))
        (self.state / "work.soft.json").write_text("not json")
        self.assertEqual(self.restore(ws2, main)["soft"], "unreadable")
        # Nesting deep enough that json.loads raises RecursionError on every supported Python.
        (self.state / "work.soft.json").write_text('{"soft_missing": ' + "[" * 10**6 + "]" * 10**6 + "}")
        self.assertEqual(self.restore(ws2, main)["soft"], "unreadable")
        (self.state / "work.soft.json").write_text("{}")
        self.assertEqual(self.restore(ws2, main)["soft"], "")


class SaveAndRestore(Base):
    def test_round_trip(self):
        self.work(commits=[("docs/current_work/specs/d1_x_spec.md", "draft 1\n")],
                  uncommitted=[("docs/current_work/specs/d1_x_spec.md", "draft 2\n"),
                               ("ops/sdlc/disciplines/testing.md", "new entry\n"),
                               (".factory/issue-context.json", "{}"), ("api/.env", "SECRET=1\n")])
        self.assertEqual(self.save()["saved"], "yes")
        meta = json.loads((self.state / "work.json").read_text())
        self.assertEqual((meta["head"] != meta["base"], meta["patch"], (self.state / "work.bundle").is_file()),
                         (True, True, True))
        patch = (self.state / "work.patch").read_text()
        self.assertNotIn(".factory", patch)
        self.assertNotIn("SECRET", patch)
        # The agent's own index is left as it was.
        self.assertEqual(git("diff", "--cached", "--name-only", cwd=self.ws), "")
        ws2, main = self.fresh()
        out = self.restore(ws2, main)
        self.assertEqual((out["restored"], out["base"], out["commits"], out["patch"]), ("yes", self.base, "1", "yes"))
        self.assertEqual((ws2 / "docs/current_work/specs/d1_x_spec.md").read_text(), "draft 2\n")
        self.assertEqual((ws2 / "ops/sdlc/disciplines/testing.md").read_text(), "new entry\n")
        # main's agent configuration is laid over the older tree and hidden from git.
        self.assertEqual((ws2 / ".claude/skills/x/SKILL.md").read_text(), "new skill\n")
        self.assertNotIn(".claude", git("status", "--porcelain", cwd=ws2))
        # So are the services list and its script: a base from before the expected list ran its own copy, wrote none,
        # and failed the MCP check on every reply.
        self.assertEqual((ws2 / ".github/factory/services.py").read_text(), "new services.py\n")
        self.assertEqual((ws2 / ".github/factory/services.json").read_text(), '{"services": ["new"]}\n')
        self.assertNotIn("services", git("status", "--porcelain", cwd=ws2))
        # The code is the saved base's, not main's: the restored commits sit on their own base.
        self.assertEqual((ws2 / "api/app.py").read_text(), "code\n")

    def test_nothing_to_save(self):
        self.assertEqual(self.save()["saved"], "no")
        ws2, main = self.fresh()
        self.assertEqual(self.restore(ws2, main)["restored"], "yes")
        self.assertEqual(git("rev-parse", "HEAD", cwd=ws2), self.base)

    def test_no_saved_state(self):
        ws2, main = self.fresh()
        out = self.restore(ws2, main)
        self.assertEqual((out["restored"], out["base"]), ("no", main))

    def test_find_session(self):
        checks, projects = self.root / "checks", self.root / "projects"
        (projects / "proj" / "abc" / "subagents").mkdir(parents=True)
        checks.mkdir()
        old = projects / "proj" / "old.jsonl"
        old.write_text("x")
        os.utime(old, (time.time() - 100, time.time() - 100))
        stamp = self.root / "stamp"
        stamp.write_text("")
        os.utime(stamp, (time.time() - 50, time.time() - 50))
        (checks / "session.jsonl").write_text("the file it resumed from")
        (projects / "proj" / "abc" / "subagents" / "agent-1.jsonl").write_text("subagent " * 100)
        main = projects / "proj" / "abc.jsonl"
        main.write_text("main session " * 10)
        self.assertEqual(rs.find_session(stamp, checks, projects), main)
        resumed = checks / "abc.jsonl"
        resumed.write_text("resumed session " * 20)
        self.assertEqual(rs.find_session(stamp, checks, projects), resumed)
        self.assertIsNone(rs.find_session(stamp, self.root / "none", self.root / "none"))


class Refusals(Base):
    def refused(self, why, stage="spec", main_moves=True):
        ws2, main = self.fresh(main_moves)
        before = git("rev-parse", "HEAD", cwd=ws2)
        out = self.restore(ws2, main, stage)
        self.assertEqual(out["restored"], "no", out)
        self.assertIn(why, out["why"])
        self.assertEqual(out["base"], main)
        # A refusal leaves main checked out, untouched.
        self.assertEqual(git("rev-parse", "HEAD", cwd=ws2), before)
        self.assertEqual(git("status", "--porcelain", cwd=ws2), "")

    def test_agent_configuration_in_commits(self):
        self.work(commits=[("docs/a.md", "a\n"), (".claude/settings.json", "{}")])
        self.save()
        self.refused(".claude/settings.json")

    def test_governing_knowledge_in_changes(self):
        self.work(uncommitted=[("ops/sdlc/knowledge/agent-context-map.yaml", "x: 1\n")])
        self.save()
        self.refused("agent-context-map.yaml")

    def test_code_in_a_planning_stage(self):
        self.work(uncommitted=[("api/app.py", "changed\n")])
        self.save()
        self.refused("api/app.py")

    def test_claude_md_anywhere(self):
        self.work(uncommitted=[("docs/sub/CLAUDE.md", "x\n")])
        self.save()
        self.refused("CLAUDE.md")

    def test_symlink(self):
        os.symlink("../api/app.py", self.ws / "docs" / "link.md")
        self.save()
        self.refused("symlink")

    def test_tampered_bundle(self):
        self.work(commits=[("docs/a.md", "a\n")])
        self.save()
        meta = json.loads((self.state / "work.json").read_text())
        meta["head"] = "0" * 40
        (self.state / "work.json").write_text(json.dumps(meta))
        self.refused("saved head")

    def test_base_not_on_main(self):
        self.work(commits=[("docs/a.md", "a\n")])
        self.save()
        meta = json.loads((self.state / "work.json").read_text())
        meta["base"] = meta["head"]  # a commit main doesn't have
        meta["commits"] = 0
        (self.state / "work.json").write_text(json.dumps(meta))
        self.refused("isn't in this repository")

    def test_merge_in_commits(self):
        git("checkout", "-q", "-b", "side", cwd=self.ws)
        self.work(commits=[("docs/side.md", "s\n")])
        git("checkout", "-q", "-", cwd=self.ws)
        self.work(commits=[("docs/a.md", "a\n")])
        git("merge", "-q", "--no-edit", "side", cwd=self.ws)
        self.save()
        self.refused("merge")

    def test_bad_metadata(self):
        self.state.mkdir()
        (self.state / "work.json").write_text('{"base": "x", "head": "y"}')
        self.refused("no valid commits")


if __name__ == "__main__":
    unittest.main()
