"""Tests for revise_doc_guard.py: a spec or plan revision publishes only what a planning run could, answers
every request, and renders both the revision comment and the PR description again. The fixture repository
uses test_implement_guard's CODEOWNERS and operations catalog, not the project's."""

import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))
sys.path.insert(0, str(FACTORY / "tests"))

import revise_doc_guard as rdg  # noqa: E402
import test_implement_guard as tig  # noqa: E402
import test_release_gates as trg  # noqa: E402

SCRIPT = FACTORY / "revise_doc_guard.py"
DOC = "docs/current_work/sdlc-lite/d15_x_plan.md"


def git(*args, cwd):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@e", "-c", "gc.auto=0", "-c", "maintenance.auto=false",
                           *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


def result(**kw):
    r = tig.Result().plan(document=DOC)
    r.update(summary="Narrowed the scope to the market views, as asked.",
             responses=[{"request": "Drop the web change", "action": "done", "note": "Removed phase 3."},
                        {"request": "Use a new table", "action": "needs-your-call", "note": "That is a schema change: approve it?"}],
             verification=["Plan review round 2: clean"], follow_ups=[])
    r["notes"] = "round 2"
    r.update(kw)
    return r


class ReviseDocGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = pathlib.Path(self.tmp.name)
        self.src = root / "src"
        (self.src / ".github/factory/production").mkdir(parents=True)
        git("init", "-q", "-b", "main", cwd=self.src)
        (self.src / ".github/CODEOWNERS").write_text(tig.FIXTURE_CODEOWNERS)
        (self.src / ".github/factory/production/ops.json").write_text(tig.FIXTURE_CATALOG)
        (self.src / "README.md").write_text("hi\n")
        git("add", "-A", cwd=self.src)
        git("commit", "-q", "-m", "base", cwd=self.src)
        self.merge_base = git("rev-parse", "HEAD", cwd=self.src)
        # The plan PR: the factory's first plan commit.
        git("checkout", "-q", "-b", "factory/15-plan", cwd=self.src)
        self.write(DOC, "# Plan v1\n")
        self.write("docs/_index.md", "| D15 | x | Draft |\n")
        self.commit("plan")
        self.base = git("rev-parse", "HEAD", cwd=self.src)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path, text):
        f = self.src / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)

    def commit(self, msg):
        git("add", "-A", cwd=self.src)
        git("commit", "-q", "-m", msg, cwd=self.src)

    def checkout(self, res):
        """The publish job's checkout of main, the agent's commits as a bundle, and the result: the guard's args."""
        root = pathlib.Path(tempfile.mkdtemp(dir=self.tmp.name))
        bundle = root / "revise.bundle"
        git("bundle", "create", "-q", str(bundle), f"{self.base}..HEAD", cwd=self.src)
        dst = root / "dst"
        git("clone", "-q", "--no-local", str(self.src), str(dst), cwd=root)
        git("checkout", "-q", "main", cwd=dst)
        (root / "result.json").write_text(json.dumps(res))
        args = [str(bundle), self.base, str(root / "result.json"), "15", "https://run", str(root / "out"), "plan",
                self.merge_base]
        return root, dst, args

    def run_guard(self, res, revision="2", limit="5"):
        root, dst, args = self.checkout(res)
        out = subprocess.run([sys.executable, "-I", str(SCRIPT), *args],
                             cwd=dst, capture_output=True, text=True,
                             env=dict(os.environ, REVISION=revision, REVISION_LIMIT=limit))
        return out, root / "out"

    def run_with_settings(self, res, settings):
        """The guard in this process, reading the factory.json given (FOCUS_SETTINGS: the default branch's)."""
        root, dst, args = self.checkout(res)
        (root / "factory.json").write_text(json.dumps(settings))
        stdout, cwd = io.StringIO(), os.getcwd()
        os.chdir(dst)
        try:
            with mock.patch.object(sys, "argv", ["revise_doc_guard.py", *args]), \
                    mock.patch.dict(os.environ, REVISION="2", REVISION_LIMIT="5"), \
                    mock.patch.object(rdg.g, "FOCUS_SETTINGS", root / "factory.json"), \
                    contextlib.redirect_stdout(stdout):
                code = rdg.main()
        finally:
            os.chdir(cwd)
        return code, stdout.getvalue(), root / "out"

    def revise(self, path=DOC, text="# Plan v2\n"):
        self.write(path, text)
        self.commit("revise(#16): narrow scope")

    def test_accepts_and_renders(self):
        self.revise()
        out, o = self.run_guard(result())
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        comment = (o / "comment.md").read_text()
        self.assertTrue(comment.startswith("<!-- factory-revise: 2 -->"))
        self.assertIn("**Revision 2 of 5:**", comment)
        self.assertIn("Needs your call", comment)
        body = (o / "pr-body.md").read_text()
        self.assertTrue(body.startswith("<!-- factory-pr: v1 plan -->"))
        self.assertIn("Refs #15", body)
        self.assertEqual((o / "head").read_text().strip(), git("rev-parse", "HEAD", cwd=self.src))

    def test_counts_a_name_with_spaces_once(self):
        # The plan PR's first run also updated a wiki page named with spaces.
        self.write("docs/wiki/Release Notes Draft.md", "page\n")
        self.commit("plan: the wiki page")
        self.base = git("rev-parse", "HEAD", cwd=self.src)
        self.revise()
        out, o = self.run_guard(result())
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("files changed: 3", (o / "pr-body.md").read_text())  # the plan, the catalog and the page

    def refused(self, res, why, **kw):
        out, _ = self.run_guard(res, **kw)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn(why, out.stdout)

    def test_refuses_code(self):
        self.revise("api/x.py", "x = 1\n")
        self.refused(result(), "may only change")

    def test_refuses_an_owned_sdlc_file(self):
        self.revise("ops/sdlc/knowledge/README.md", "x\n")
        self.refused(result(), "CODEOWNERS")

    def test_refuses_knowledge_that_governs_agents_by_name(self):
        self.revise("ops/sdlc/knowledge/agent-context-map.yaml", "x: 1\n")
        self.refused(result(), "agent or gate configuration")

    def test_refuses_another_document(self):
        self.revise()
        self.refused(result(document="docs/current_work/sdlc-lite/d99_other_plan.md"), "isn't a document this PR")

    def test_refuses_nothing_to_publish(self):
        self.revise()
        self.refused(result(status="failed"), "nothing to publish")
        self.refused(result(status="done"), "nothing to publish")

    def test_planning_rules_apply(self):
        self.revise()
        self.refused(result(status="escalated"), "no critical or major finding")
        self.refused(result(responses=[]), "a response to each request")
        self.refused(result(summary="key ghp_" + "a" * 30), "credential")

    def test_revision_range(self):
        self.revise()
        self.refused(result(), "outside 1..5", revision="6")

    def test_a_project_without_a_production_tier_revises_plans(self):
        # The guard runs in a checkout of main, so main has no catalog.
        git("checkout", "-q", "main", cwd=self.src)
        git("rm", "-q", ".github/factory/production/ops.json", cwd=self.src)
        git("commit", "-q", "-m", "no production tier", cwd=self.src)
        git("checkout", "-q", "factory/15-plan", cwd=self.src)
        self.revise()
        out, _ = self.run_guard(result())
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.revise(text="# Plan v3\n\n### Phase 1: A\n\n### Gate G1: Look at it\n\n### Phase 2: B\n")
        self.refused(result(), "no production tier")

    def test_a_plan_that_releases_revises_as_it_published(self):
        """A plan run's publish reads factory.json's release.branch for the plan's release gates and its Release
        section; a revision reads it too, so a plan that published isn't refused at its revision."""
        git("checkout", "-q", "main", cwd=self.src)
        self.write(".github/factory/production/ops.json", trg.CATALOG_TEXT)  # a broker that takes release gates
        self.commit("production follows a release branch")
        git("checkout", "-q", "factory/15-plan", cwd=self.src)
        releases = {"release": {"branch": "release/production"}}
        self.revise(text=trg.PLAN)
        code, out, o = self.run_with_settings(result(), releases)
        self.assertEqual(code, 0, out)
        body = (o / "pr-body.md").read_text()
        self.assertIn("**G3: The API reaches production.** A release: the factory opens a release PR into "
                      "`release/production` at this gate", body)
        code, out, _ = self.run_with_settings(result(), {})
        self.assertEqual(code, 1, out)
        self.assertIn("G3 is a release gate, but this project's production doesn't follow a release branch", out)
        # A Release section: the plan releases when its execution PR merges.
        self.revise(text="# Plan v3\n\n### Phase 1: Code\n\n### Release\n\n**Why:** users need the new endpoint."
                         "\n\n### Phase 2: Records\n")
        code, out, o = self.run_with_settings(result(), releases)
        self.assertEqual(code, 0, out)
        self.assertIn("**This plan releases.** When its execution PR merges, the factory opens a release PR into "
                      "`release/production`", (o / "pr-body.md").read_text())
        code, out, _ = self.run_with_settings(result(), {})
        self.assertEqual(code, 1, out)
        self.assertIn("the plan has a Release section, but this project's production doesn't follow a release branch",
                      out)


if __name__ == "__main__":
    unittest.main()
