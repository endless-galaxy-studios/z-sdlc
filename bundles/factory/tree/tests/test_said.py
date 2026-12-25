"""One comment for each body an attempt builds: a re-run of a writer job keeps its run's ID, which its comment's
footer links, so the comment it builds again is the one an earlier attempt posted. report.sh said finds it, and the
job goes on to what failed after it (a label change, a dispatch) without posting it again. Each writer step runs here
as Actions runs it, attempt after attempt, against a stand-in gh that keeps what was posted."""

import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import textwrap
import unittest

import yaml

from test_stages import bash_4

FACTORY = pathlib.Path(__file__).resolve().parents[1]
WORKFLOWS = FACTORY.parent / "workflows"
APP = json.loads((FACTORY / "factory.json").read_text())["app"]["user_id"]
RUN_URL = "https://github.com/o/r/actions/runs/9"

# A stand-in for gh that keeps state between calls: a comment posted (as the App) is on its item for the next read,
# and a label change changes the issue's labels. FAKE_GH_FAIL names the call that fails ("issue edit", "workflow run");
# FAKE_GH_UNREADABLE makes reading comments fail.
FAKE_GH = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, subprocess, sys
    args = sys.argv[1:]
    path = os.environ["FAKE_GH_STATE"]
    state = json.load(open(path))
    token = os.environ.get("GH_TOKEN")

    def save():
        json.dump(state, open(path, "w"))

    def flag(name):
        return args[args.index(name) + 1] if name in args else None

    def jq(program, value):
        return subprocess.run(["jq", "-c", "-r", program], input=json.dumps(value), capture_output=True, text=True,
                              check=True).stdout

    def post(n, body):
        state["comments"].setdefault(str(n), []).append(
            {"id": 100 + len(state["log"]), "user": {"id": int(os.environ["FAKE_GH_APP"]), "type": "Bot"}, "body": body})
        state["log"].append({"post": int(n), "body": body, "token": token})
        save()

    fail = os.environ.get("FAKE_GH_FAIL", "")
    if args[:2] == ["issue", "comment"]:
        post(args[2], open(flag("-F")).read() if "-F" in args else flag("--body"))
        sys.exit(0)
    if args[:2] == ["issue", "view"]:
        sys.stdout.write(jq(flag("-q"), {"state": "OPEN", "labels": [{"name": n} for n in state["labels"]]}))
        sys.exit(0)
    if args[:2] == ["issue", "edit"]:
        if fail == "issue edit":
            print("gh: HTTP 502", file=sys.stderr)
            sys.exit(1)
        for opt, keep in (("--remove-label", False), ("--add-label", True)):
            for name in (flag(opt) or "").split(","):
                if name and keep and name not in state["labels"]:
                    state["labels"].append(name)
                elif name and not keep and name in state["labels"]:
                    state["labels"].remove(name)
        state["log"].append({"edit": args[2:]})
        save()
        sys.exit(0)
    if args[:2] == ["workflow", "run"]:
        if fail == "workflow run":
            print("gh: HTTP 502", file=sys.stderr)
            sys.exit(1)
        state["log"].append({"dispatch": args[2:]})
        save()
        sys.exit(0)
    assert args[0] == "api", args
    method, where, program, fields, i = "GET", None, None, {}, 1
    while i < len(args):
        a = args[i]
        if a == "-X":
            method = args[i + 1]; i += 2
        elif a == "--jq":
            program = args[i + 1]; i += 2
        elif a in ("-f", "-F"):
            k, _, v = args[i + 1].partition("="); fields[k] = v; i += 2
            method = "POST" if method == "GET" else method
        elif a == "--paginate":
            i += 1
        elif a == "-H":
            i += 2
        else:
            where = a; i += 1
    parts = where.split("/")
    if parts[:3] == ["repos", "o", "r"] and parts[3:4] == ["issues"] and parts[5:] == ["comments"]:
        if method == "POST":
            body = fields["body"]
            post(parts[4], open(body[1:]).read() if body.startswith("@") else body)
            print("{}")
            sys.exit(0)
        state["log"].append({"read": int(parts[4]), "token": token})
        save()
        if os.environ.get("FAKE_GH_UNREADABLE"):
            print("gh: HTTP 502", file=sys.stderr)
            sys.exit(1)
        sys.stdout.write(jq(program or ".", state["comments"].get(parts[4], [])))
        sys.exit(0)
    if method != "GET":
        state["log"].append({"write": method, "where": where})
        save()
        print("{}")
        sys.exit(0)
    print(f"gh: Not Found (HTTP 404): {method} {where}", file=sys.stderr)
    sys.exit(1)
""")


def step(workflow, name):
    """A rendered workflow's step, by name."""
    jobs = yaml.safe_load((WORKFLOWS / workflow).read_text())["jobs"]
    return [s for j in jobs.values() for s in j["steps"] if s.get("name") == name][0]


def by(user, body):
    return {"id": 1, "user": {"id": user, "type": "Bot" if user == APP else "User"}, "body": body}


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class Said(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = self.root = pathlib.Path(self.tmp.name)
        (root / ".github").mkdir()
        (root / ".github" / "factory").symlink_to(FACTORY)
        (root / "bin").mkdir()
        (root / "bin" / "gh").write_text(FAKE_GH)
        (root / "bin" / "gh").chmod(0o755)
        (root / "temp").mkdir()
        self.state = root / "state.json"
        self.env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "FAKE_GH_STATE": str(self.state),
                    "FAKE_GH_APP": str(APP), "GH_TOKEN": "app", "READ_TOKEN": "read", "GH_REPO": "o/r",
                    "ISSUE_NUMBER": "7", "RUN_ID": "9", "RUN_URL": RUN_URL, "RUNNER_TEMP": str(root / "temp"),
                    "GITHUB_STEP_SUMMARY": str(root / "summary"), "GITHUB_OUTPUT": str(root / "output"),
                    "GITHUB_RUN_ID": "9", "GITHUB_RUN_ATTEMPT": "1", "DEFAULT_BRANCH": "main"}

    def given(self, labels=(), comments=None):
        self.state.write_text(json.dumps({"labels": list(labels), "comments": comments or {}, "log": []}))

    def attempt(self, script, **env):
        """One attempt of a step: its script, with env over the job's."""
        return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
                              env={**self.env, **env}, cwd=self.root, capture_output=True, text=True)

    def log(self, kind):
        return [e for e in json.loads(self.state.read_text())["log"] if kind in e]

    def labels(self):
        return json.loads(self.state.read_text())["labels"]


class Helper(Said):
    """report.sh said alone: what counts as the comment already posted."""

    def said(self, number, body, comments):
        self.given(comments={str(number): comments})
        (self.root / "c.md").write_text(body)
        return subprocess.run(["bash", str(FACTORY / "report.sh"), "said", str(number), "c.md"], env=self.env,
                              cwd=self.root, capture_output=True, text=True)

    def test_the_apps_comment_with_this_body_is_said(self):
        body = f"**Draft PR opened:** https://github.com/o/r/pull/45\n\n<sub>factory implement · [run]({RUN_URL})</sub>\n"
        r = self.said(7, body, [by(APP, "Earlier."), by(APP, body.rstrip("\n").replace("\n", "\r\n") + "  ")])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Already on #7", r.stdout)
        # Read with the token it's given (the one that posts), never anything posted.
        self.assertEqual(self.log("read"), [{"read": 7, "token": "app"}])
        self.assertFalse(self.log("post"))

    def test_anything_else_is_not(self):
        body = f"**Draft PR opened:** https://github.com/o/r/pull/45\n\n<sub>factory implement · [run]({RUN_URL})</sub>\n"
        for name, comments in (
                ("nothing yet", []),
                # Someone else's copy of it isn't the App's comment.
                ("another user's", [by(4242, body)]),
                # The run's other comments: its failure report, a notice, another stage's footer.
                ("the run's failure report", [by(APP, f"Factory implement failed ([run]({RUN_URL})). The agent failed.")]),
                ("the run's notice", [by(APP, f"<!-- factory-queued: {{}} -->\nOpen. <sub>factory implement · [run]({RUN_URL})</sub>")]),
                # The same words from another run: its footer links that run.
                ("another run's", [by(APP, body.replace("/runs/9)", "/runs/8)"))]),
                # A re-run of the agent that says something else.
                ("another outcome", [by(APP, body.replace("pull/45", "pull/46"))])):
            with self.subTest(name):
                r = self.said(7, body, comments)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_comments_that_cant_be_read_post(self):
        self.env["FAKE_GH_UNREADABLE"] = "1"
        r = self.said(7, "x", [])
        self.assertEqual(r.returncode, 1)
        self.assertIn("::warning::#7's comments couldn't be read, so this posts without checking", r.stdout)

    def test_it_takes_an_item_number(self):
        r = self.said("7; x", "x", [])
        self.assertEqual(r.returncode, 2)
        self.assertFalse(self.log("read"))


class Implement(Said):
    """The bug: implement's writer job, re-run after its comment was posted, posted it again."""

    SCRIPT = step("factory-implement.yml", "Comment and label")["run"]

    def result(self, status="done", reason="Done."):
        return {"status": status, "reason": reason, "title": "Fix it", "brief": {}, "findings": [], "add_ons": [],
                "follow_ups": [], "questions": [], "gate": None}

    def implement(self, result=None, **env):
        return self.attempt(self.SCRIPT, **{"RESULT": json.dumps(result or self.result()),
                                            "PR_URL": "https://github.com/o/r/pull/45", "PUBLISHED_HEAD": "a" * 40, "FOCUS": "",
                                            "PLAN": "", "CONTINUE_PR": "", "PAUSED": "", "BUNDLE": "", **env})

    def test_a_stop_with_no_pr_says_what_it_leaves_cd(self):
        # A PR's description lists them; with none, they were said nowhere.
        left = {"outbound": ["Turn the flag on in the console."], "deferred": ["Keep the old route? Yes / no."]}
        for status in ("rescope", "failed", "needs-input"):
            asks = [{"found": "x", "ask": "y?", "why": "", "options": []}] if status == "needs-input" else []
            with self.subTest(status):
                self.given()
                r = self.implement({**self.result(status, "Why."), **left, "questions": asks}, PR_URL="")
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                body = self.log("post")[0]["body"]
                self.assertIn("**What you need to do:** the run couldn't do these itself.\n\n- Turn the flag on", body)
                self.assertIn("**Open questions:** none of these stopped the run.\n\n- Keep the old route", body)
                self.given()
                self.implement({**self.result(status, "Why."), "questions": asks}, PR_URL="")
                self.assertNotIn("What you need to do", self.log("post")[0]["body"])

    def test_a_rerun_after_its_label_change_failed_posts_nothing_new(self):
        self.given(labels=["factory:ready-for-dispatch", "factory:advisor"])
        first = self.implement(FAKE_GH_FAIL="issue edit")
        self.assertNotEqual(first.returncode, 0)
        posts = self.log("post")
        self.assertEqual(len(posts), 1)
        self.assertIn("**PR opened:** https://github.com/o/r/pull/45. It is a draft until CI passes on it", posts[0]["body"])
        self.assertTrue(posts[0]["body"].endswith(f"<sub>factory implement · [run]({RUN_URL})</sub>\n"))
        # Attempt 2: the same run, so the same comment, already on the issue. It goes on to the labels.
        second = self.implement(GITHUB_RUN_ATTEMPT="2")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("Already on #7: an earlier attempt of this run posted it", second.stdout)
        self.assertEqual(self.log("post"), posts)
        self.assertEqual(self.labels(), ["factory:advisor"])

    def test_a_rerun_after_its_gate_request_failed_asks_again_but_says_it_once(self):
        # A stop before a production gate: the tracker on the PR is updated in place, the comment said once, and the
        # gate run asked for again (its dispatch is what failed).
        self.given(labels=["factory:ready-for-dispatch"])
        gated = {**self.result("awaiting-approval"), "gate": "G1"}
        # The gate tracker reads the PR and the plan, which this test leaves out: it's gates.py's to test.
        script = self.SCRIPT
        for read in ('GH_TOKEN="$READ_TOKEN" gh api "repos/$GH_REPO/pulls/$pr_number" > pr.json',
                     'GH_TOKEN="$READ_TOKEN" gh api "repos/$GH_REPO/contents/$PLAN?ref=$DEFAULT_BRANCH" > plan.json',
                     "python3 -I .github/factory/gates.py tracker"):
            self.assertIn(read, script)
            script = script.replace(read, "true")
        (self.root / "tracker.md").write_text('<!-- factory-gate-tracker: {"v":1} -->\nGates.')
        env = dict(RESULT=json.dumps(gated), PR_URL="https://github.com/o/r/pull/45", PUBLISHED_HEAD="a" * 40,
                   FOCUS="", PLAN="docs/current_work/sdlc-lite/d9_x_plan.md", CONTINUE_PR="", PAUSED="")
        first = self.attempt(script, FAKE_GH_FAIL="workflow run", **env)
        self.assertNotEqual(first.returncode, 0)
        issue_posts = [p for p in self.log("post") if p["post"] == 7]
        self.assertEqual(len(issue_posts), 1)
        self.assertIn("**Stopped before production gate G1**", issue_posts[0]["body"])
        second = self.attempt(script, GITHUB_RUN_ATTEMPT="2", **env)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual([p for p in self.log("post") if p["post"] == 7], issue_posts)
        self.assertEqual(len(self.log("dispatch")), 1)
        self.assertEqual(self.labels(), ["factory:gate"])

    def test_the_runs_other_comments_dont_stop_it(self):
        # The run's failure report and someone's quote of the comment are on the issue: it still posts, once.
        self.given(labels=["factory:ready-for-dispatch"])
        self.implement(FAKE_GH_FAIL="issue edit")
        quote = self.log("post")[0]["body"]
        self.given(labels=["factory:ready-for-dispatch"], comments={"7": [
            by(APP, f"Factory implement failed ([run]({RUN_URL})). The agent failed. Check the labels, then re-run."),
            by(4242, quote)]})
        r = self.implement()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([p["body"] for p in self.log("post")], [quote])

    def test_a_rerun_of_the_agent_that_says_otherwise_posts_it(self):
        # Re-run all jobs: the agent ran again, under the same run ID, and stopped for a rescope this time.
        self.given(labels=["factory:ready-for-dispatch"])
        self.implement(FAKE_GH_FAIL="issue edit")
        r = self.implement(self.result("rescope", "This is bigger than a direct fix."), GITHUB_RUN_ATTEMPT="2")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        posts = self.log("post")
        self.assertEqual(len(posts), 2)
        self.assertTrue(posts[1]["body"].startswith("<!-- factory-stage: triage from=implement -->"), posts[1]["body"])
        self.assertEqual(self.labels(), ["factory:needs-input"])

    def test_comments_that_cant_be_read_still_post(self):
        self.given(labels=["factory:ready-for-dispatch"])
        r = self.implement(FAKE_GH_UNREADABLE="1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(self.log("post")), 1)


class OtherStages(Said):
    """The other writer steps that post and then do something that can fail, run twice the same way."""

    def twice(self, script, fail, adds=0, **env):
        """Attempt 1 fails at `fail` after posting; attempt 2 posts nothing it posted, and `adds` of its own. Returns the
        posts."""
        first = self.attempt(script, FAKE_GH_FAIL=fail, **env)
        self.assertNotEqual(first.returncode, 0, first.stdout + first.stderr)
        posts = self.log("post")
        self.assertTrue(posts)
        second = self.attempt(script, GITHUB_RUN_ATTEMPT="2", **env)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        after = self.log("post")
        self.assertEqual((after[:len(posts)], len(after) - len(posts)), (posts, adds))
        return after

    @unittest.skipUnless(bash_4(), "the step runs on the runner's bash (4 or later): ${STAGE^}")
    def test_plan(self):
        self.given(labels=["factory:ready-to-plan"])
        result = {"status": "awaiting-approval", "reason": "", "notes": "", "questions": []}
        posts = self.twice(step("factory-plan.yml", "Comment and label")["run"], "issue edit", STAGE="plan",
                           RESULT=json.dumps(result), PR_URL="https://github.com/o/r/pull/46", PARTS="")
        self.assertEqual(len(posts), 1)
        self.assertTrue(posts[0]["body"].startswith("**Plan ready for your approval:** https://github.com/o/r/pull/46"))
        self.assertEqual(self.labels(), [])

    def test_reproduce(self):
        self.given(labels=["factory:ready-to-plan", "factory:needs-repro"])
        (self.root / "temp" / "out").mkdir()
        (self.root / "temp" / "out" / "comment.md").write_text(
            f"**Reproduced.**\n\n<sub>factory reproduce · issue #7 · [run]({RUN_URL})</sub>\n")
        posts = self.twice(step("factory-implement.yml", "Comment, label and start the next stage")["run"],
                           "workflow run", NEXT="plan", DISPATCH_TOKEN="actions")
        # Attempt 1's comment, and its word that the plan didn't start; attempt 2 starts it, saying neither again.
        self.assertEqual(len(posts), 2)
        self.assertTrue(posts[0]["body"].startswith("**Reproduced.**"))
        self.assertTrue(posts[1]["body"].startswith("The reproduce step could not start the plan"))
        self.assertEqual(len(self.log("dispatch")), 1)

    def test_merged(self):
        # CD's merge of a spec PR: said, then the plan started. Read and posted with the App's token: the job's own
        # has no issues permission.
        self.given()
        posts = self.twice(step("factory-merged.yml", "Start what comes next")["run"], "workflow run", adds=1,
                           GH_TOKEN="actions", APP_TOKEN="app", ROUTE="spec", ISSUE="7", PR="46", CHECKLIST_B64="", RELEASE="")
        self.assertEqual([(p["body"], p["token"]) for p in posts],
                         [(f"Spec approved (#46 merged): planning started. <sub>factory advance · [run]({RUN_URL})</sub>",
                           "app"),
                          # The notice stays up, so the attempt that couldn't start it says that it didn't.
                          (f"**It didn't start:** #46 merged, but the factory couldn't start `factory-plan.yml`. Re-run the "
                           f"failed job of [this run]({RUN_URL}), or run `gh workflow run factory-plan.yml -f issue_number=7`. "
                           f"<sub>factory advance · [run]({RUN_URL})</sub>", "app"),
                          # And the re-run that starts it says so, or that line would be the last word.
                          (f"**Started now:** `factory-plan.yml`, for #46's merge. <sub>factory advance · [run]({RUN_URL})</sub>",
                           "app")])
        self.assertEqual({e["token"] for e in self.log("read")}, {"app"})
        self.assertEqual(len(self.log("dispatch")), 1)

    def test_every_writer_post_that_something_can_fail_after_checks_first(self):
        # The stage comments a re-run of their job would post again: each is said once (report.sh said).
        for workflow, name, posts in (
                ("factory-triage.yml", "Apply label and comment", 1),
                ("factory-plan.yml", "Comment and label", 1),
                ("factory-implement.yml", "Comment and label", 1),
                ("factory-implement.yml", "Comment, label and start the next stage", 1),
                ("factory-revise.yml", "Post the revision comment", 5),
                ("factory-revise-doc.yml", "Post the revision and update the PR's description", 2),
                ("factory-gate.yml", "Check the result, post it, and continue", 1),
                ("factory-merged.yml", "Start what comes next", 1)):
            with self.subTest(workflow=workflow, step=name):
                self.assertEqual(step(workflow, name)["run"].count('report.sh said "'), posts)


if __name__ == "__main__":
    unittest.main()
