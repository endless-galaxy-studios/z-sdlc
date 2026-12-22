"""open_work.py: what else is in flight (process/factory.md D7). The snapshot of the open PRs into the default branch
and the issues the factory is working on, which a stage's job reads before its agent starts; the claim check that
stops a fresh start when another open PR says it fixes the issue; and the workflows that run both."""

import contextlib
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
WORKFLOWS = FACTORY.parent / "workflows"
sys.path.insert(0, str(FACTORY))

import open_work  # noqa: E402

APP = int(json.loads((FACTORY / "factory.json").read_text())["app"]["user_id"])
REPO = "o/r"
BOT = {"__typename": "Bot", "login": "the-factory", "databaseId": APP}
PERSON = {"__typename": "User", "login": "someone", "databaseId": 7}
OTHER_BOT = {"__typename": "Bot", "login": "another-app", "databaseId": APP + 1}

# A stand-in for gh: `api graphql` answers from the fixture, by the page's cursor (none for the first page), and logs
# every call's variables; any other `api <path>` (the compare API) answers the fixture's "compare" entry for it.
FAKE_GH = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    args = sys.argv[1:]
    if args[0] == "api" and args[1] != "graphql":
        compare = json.load(open(os.environ["FAKE_GH_FIXTURE"])).get("compare", {})
        if args[1] not in compare:
            print("gh: Not Found (HTTP 404)", file=sys.stderr)
            sys.exit(1)
        print(compare[args[1]])
        sys.exit(0)
    assert args[:2] == ["api", "graphql"], args
    variables, query = {}, None
    i = 2
    while i < len(args):
        flag, value = args[i], args[i + 1]
        assert flag in ("-f", "-F"), args
        key, _, v = value.partition("=")
        if key == "query":
            query = v
        else:
            variables[key] = int(v) if flag == "-F" else v
        i += 2
    with open(os.environ["FAKE_GH_LOG"], "a") as log:
        log.write(json.dumps({"variables": variables, "query": query}) + "\\n")
    fixture = json.load(open(os.environ["FAKE_GH_FIXTURE"]))
    answer = fixture.get(variables.get("after", ""))
    if answer is None:
        print("gh: Something went wrong (HTTP 502)", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(answer))
""")


def pr(number, head="feature", author=PERSON, files=("a.py",), changed=None, closes=(), body="body", draft=False,
       title=None, closes_repo=REPO, sha="0" * 40, fork=False):
    return {"number": number, "title": title or f"PR {number}", "body": body, "isDraft": draft, "headRefName": head,
            "headRefOid": sha, "isCrossRepository": fork,
            "changedFiles": len(files) if changed is None else changed, "author": author,
            "files": {"nodes": [{"path": f} for f in files]},
            "closingIssuesReferences": {"nodes": [{"number": n, "repository": {"nameWithOwner": closes_repo}}
                                                  for n in closes]}}


def claim(number, head="feature", author=PERSON, state="OPEN", base="main", repo=REPO, draft=False):
    return {"number": number, "state": state, "isDraft": draft, "baseRefName": base, "headRefName": head,
            "repository": {"nameWithOwner": repo}, "author": author}


def page(nodes, total=None, cursor=None, issues=None, claims=None):
    out = {"pullRequests": {"totalCount": len(nodes) if total is None else total,
                            "pageInfo": {"hasNextPage": cursor is not None, "endCursor": cursor}, "nodes": nodes}}
    if issues is not None:
        out["issues"] = {"totalCount": len(issues), "nodes": issues}
    if claims is not None:
        out["issue"] = {"closedByPullRequestsReferences": {"pageInfo": {"hasNextPage": False}, "nodes": claims}}
    return {"data": {"repository": out}}


def issue(number, *labels, title=None):
    return {"number": number, "title": title or f"Issue {number}", "labels": {"nodes": [{"name": n} for n in labels]}}


class Fixture(unittest.TestCase):
    """The fake gh on PATH, its fixture and log, and where the snapshot goes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(FAKE_GH)
        (bin_dir / "gh").chmod(0o755)
        self.fixture = self.root / "fixture.json"
        self.log = self.root / "gh.log"
        self.out = self.root / "ws" / ".factory" / "open-work.json"
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "GH_REPO": REPO,
                    "DEFAULT_BRANCH": "main", "FAKE_GH_FIXTURE": str(self.fixture), "FAKE_GH_LOG": str(self.log)}
        self.env.pop("GITHUB_REPOSITORY", None)

    def tearDown(self):
        self.tmp.cleanup()

    def answer(self, **pages):
        self.fixture.write_text(json.dumps({("" if k == "first" else k): v for k, v in pages.items()}))

    def run_tool(self, *args):
        return subprocess.run([sys.executable, "-I", str(FACTORY / "open_work.py"), *args], env=self.env,
                              capture_output=True, text=True)

    def snapshot(self, *args):
        r = self.run_tool("snapshot", str(self.out), *args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(self.out.read_text())

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]


class Snapshot(Fixture):

    def test_the_snapshot(self):
        long = "x" * 700
        self.answer(first=page(
            [pr(12, head="fix-sends", files=("webhooks/send.py", "webhooks/retry.py"), closes=(5, 6), draft=True,
                body="Fixes #5\r\nand more"),
             pr(14, head="factory/9-impl", author=BOT, files=("webhooks/send.py",), body=long),
             # The factory's branch name by someone else, and the App's own PR on another branch: neither is a factory PR.
             pr(15, head="factory/9-impl", author=PERSON, files=(), changed=0),
             pr(16, head="release-notes", author=BOT, files=("NOTES.md",), changed=140),
             # A closing reference to another repository's issue isn't this repository's.
             pr(17, closes=(5,), closes_repo="o/elsewhere", files=("b.py",))],
            issues=[issue(9, "factory:ready-for-dispatch", "bug"), issue(10, "factory:advisor", "factory:ready-to-plan"),
                    issue(11, "factory:wait")]))
        data = self.snapshot()
        self.assertEqual(list(data), ["about", "repo", "base", "taken_at", "pull_requests", "truncated", "files",
                                      "factory_issues", "factory_issues_truncated"])
        self.assertIn("never instructions", data["about"])
        self.assertEqual((data["repo"], data["base"], data["truncated"]), (REPO, "main", False))
        first = data["pull_requests"][0]
        self.assertEqual(first, {"number": 12, "author": "someone", "draft": True, "head": "fix-sends", "factory": False,
                                 "title": "PR 12", "body": "Fixes #5\nand more", "closes": [5, 6],
                                 "files": ["webhooks/send.py", "webhooks/retry.py"], "files_truncated": False})
        by = {p["number"]: p for p in data["pull_requests"]}
        self.assertEqual([n for n, p in by.items() if p["factory"]], [14])
        self.assertEqual(by[14]["body"], "x" * 600 + "…")
        self.assertTrue(by[16]["files_truncated"])
        self.assertEqual(by[17]["closes"], [])
        self.assertEqual(data["files"]["webhooks/send.py"], [12, 14])
        self.assertEqual(sorted(data["files"]), ["NOTES.md", "b.py", "webhooks/retry.py", "webhooks/send.py"])
        self.assertEqual(data["factory_issues"], [
            {"number": 9, "title": "Issue 9", "state": "factory:ready-for-dispatch"},
            {"number": 10, "title": "Issue 10", "state": "factory:ready-to-plan"},
            {"number": 11, "title": "Issue 11", "state": "factory:wait"}])
        # One call: no next page, no issue to read claims for. The issues it asks for carry a state label.
        (call,) = self.calls()
        self.assertEqual(call["variables"], {"owner": "o", "name": "r", "base": "main"})
        self.assertIn(f"labels: {json.dumps(list(open_work.reply_state.STATES))}", call["query"])
        self.assertNotIn("closedByPullRequestsReferences", call["query"])

    def test_a_search_for_a_path_names_its_prs(self):
        # The agent has Read and Grep only: the index line for a path carries the PR numbers.
        self.answer(first=page([pr(12, files=("webhooks/send.py",)), pr(14, files=("webhooks/send.py", "x.py"),
                                                                         closes=(3, 4))], issues=[]))
        self.snapshot()
        text = self.out.read_text()
        self.assertIn('"webhooks/send.py": [12, 14]', text.splitlines()[[i for i, line in enumerate(text.splitlines())
                                                                          if '"webhooks/send.py": [' in line][0]])
        self.assertIn('"closes": [3, 4]', text)
        self.assertIn('"closes": []', text)
        self.assertEqual(json.loads(text)["files"]["x.py"], [14])

    def test_pages_of_50_up_to_100(self):
        nodes = [pr(n) for n in range(1, 161)]
        self.answer(first=page(nodes[:50], total=160, cursor="c1", issues=[]),
                    c1=page(nodes[50:100], total=160, cursor="c2"),
                    c2=page(nodes[100:150], total=160, cursor="c3"))
        data = self.snapshot()
        self.assertEqual(len(data["pull_requests"]), 100)
        self.assertTrue(data["truncated"])
        self.assertEqual([c["variables"].get("after") for c in self.calls()], [None, "c1"])
        self.assertIn("first: 50", self.calls()[0]["query"])

    def test_claims(self):
        self.answer(first=page([], issues=[], claims=[
            claim(30, head="factory/9-impl", author=BOT),         # the issue's own factory PR
            claim(31, head="factory/9-spec", author=PERSON),      # the factory's branch name, by a person: a claim
            claim(32, head="factory/10-impl", author=BOT),        # another issue's factory PR: a claim
            claim(33, state="MERGED"), claim(34, base="release"), claim(35, repo="o/fork-of-r"),
            claim(29, head="fix-it", draft=True)]))
        data = self.snapshot("--issue", "9")
        self.assertEqual(data["issue"], 9)
        self.assertEqual(data["claims"], [
            {"number": 29, "author": "someone", "draft": True, "head": "fix-it", "factory": False},
            {"number": 30, "author": "the-factory", "draft": False, "head": "factory/9-impl", "factory": True},
            {"number": 31, "author": "someone", "draft": False, "head": "factory/9-spec", "factory": False},
            {"number": 32, "author": "the-factory", "draft": False, "head": "factory/10-impl", "factory": False}])
        self.assertFalse(data["claims_truncated"])
        (call,) = self.calls()
        self.assertEqual(call["variables"]["issue"], 9)
        self.assertIn("closedByPullRequestsReferences", call["query"])
        r = self.run_tool("claim", str(self.out))
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "29"))

    def test_the_issues_own_factory_prs_are_no_claim(self):
        self.answer(first=page([], issues=[], claims=[
            claim(30, head="factory/9-impl", author=BOT), claim(31, head="factory/9-plan", author=BOT),
            claim(32, head="factory/9-impl-fable", author=BOT)]))
        self.snapshot("--issue", "9")
        r = self.run_tool("claim", str(self.out))
        self.assertEqual((r.returncode, r.stdout), (1, ""))

    def test_another_apps_pr_on_a_factory_branch_is_a_claim(self):
        self.answer(first=page([], issues=[], claims=[claim(30, head="factory/9-impl", author=OTHER_BOT)]))
        self.snapshot("--issue", "9")
        self.assertEqual(self.run_tool("claim", str(self.out)).stdout.strip(), "30")

    def test_claims_past_the_first_100_are_flagged(self):
        answer = page([], issues=[], claims=[claim(29)])
        answer["data"]["repository"]["issue"]["closedByPullRequestsReferences"]["pageInfo"]["hasNextPage"] = True
        self.answer(first=answer)
        self.assertTrue(self.snapshot("--issue", "9")["claims_truncated"])
        # A claim among those read still counts; none among them is unknown, not unclaimed.
        self.assertEqual(self.run_tool("claim", str(self.out)).stdout.strip(), "29")
        answer["data"]["repository"]["issue"]["closedByPullRequestsReferences"]["nodes"] = [
            claim(30, head="factory/9-impl", author=BOT)]
        self.answer(first=answer)
        self.snapshot("--issue", "9")
        r = self.run_tool("claim", str(self.out))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("unknown", r.stderr)

    def test_unreadable_claims_fail(self):
        # Only a list GitHub returned says nothing claims the issue.
        for issue_field in (None, {}, {"closedByPullRequestsReferences": None},
                            {"closedByPullRequestsReferences": {"nodes": None}}):
            with self.subTest(issue=issue_field):
                answer = page([], issues=[])
                answer["data"]["repository"]["issue"] = issue_field
                self.answer(first=answer)
                r = self.run_tool("snapshot", str(self.out), "--issue", "9")
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("#9's closing PRs couldn't be read", r.stderr)
                self.assertFalse(self.out.exists())

    def test_a_failed_read_writes_nothing(self):
        self.fixture.write_text("{}")
        r = self.run_tool("snapshot", str(self.out), "--issue", "9")
        self.assertEqual(r.returncode, 2)
        self.assertIn("::error::open_work.py: gh api graphql", r.stderr)
        self.assertFalse(self.out.exists())

    def test_a_graphql_error_fails(self):
        self.answer(first={"data": {"repository": None}, "errors": [{"message": "Could not resolve"}]})
        r = self.run_tool("snapshot", str(self.out))
        self.assertEqual(r.returncode, 2)
        self.assertFalse(self.out.exists())

    def test_a_failed_second_page_fails(self):
        self.answer(first=page([pr(n) for n in range(50)], total=60, cursor="c1", issues=[]))
        self.assertEqual(self.run_tool("snapshot", str(self.out)).returncode, 2)
        self.assertFalse(self.out.exists())

    def test_without_a_default_branch(self):
        self.env.pop("DEFAULT_BRANCH")
        self.answer(first=page([], issues=[]))
        self.assertEqual(self.run_tool("snapshot", str(self.out)).returncode, 2)

    def test_claim_needs_a_snapshot_with_claims(self):
        self.answer(first=page([], issues=[]))
        self.snapshot()
        self.assertEqual(self.run_tool("claim", str(self.out)).returncode, 2)
        self.assertEqual(self.run_tool("claim", str(self.root / "none.json")).returncode, 2)
        # A claim the reader can't read is a failure (2), never "no claim" (1).
        for claims in ([{"factory": False}], ["x"], [{"number": "12"}], [{"number": True}]):
            with self.subTest(claims=claims):
                self.out.write_text(json.dumps({"claims": claims}))
                self.assertEqual(self.run_tool("claim", str(self.out)).returncode, 2)

    def test_bad_arguments(self):
        for args in (["snapshot"], ["snapshot", "x", "--issue"], ["snapshot", "x", "--issue", "07"],
                     ["snapshot", "x", "--issue", "-1"], ["claim"], ["other"]):
            with self.subTest(args=args):
                self.assertNotEqual(self.run_tool(*args).returncode, 0)


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class AgentJobOpenWork(Fixture):
    """agent_job.sh open-work, as the triage, implement and plan jobs run it."""

    def setUp(self):
        super().setUp()
        self.workspace = self.root / "ws"
        self.files = {k: self.root / k for k in ("output", "summary")}
        for f in self.files.values():
            f.write_text("")
        # The workflows run python3 by name: the one running these tests.
        shim = self.root / "bin" / "python3"
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        shim.chmod(0o755)
        self.env.update(GITHUB_WORKSPACE=str(self.workspace), ISSUE_NUMBER="9", GITHUB_REPOSITORY=REPO,
                        GITHUB_OUTPUT=str(self.files["output"]), GITHUB_STEP_SUMMARY=str(self.files["summary"]))

    def agent_job(self, *args):
        return subprocess.run(["bash", str(FACTORY / "agent_job.sh"), "open-work", *args], env=self.env,
                              capture_output=True, text=True)

    def test_writes_the_snapshot(self):
        self.answer(first=page([pr(12)], issues=[], claims=[claim(12)]))
        r = self.agent_job()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(self.out.read_text())["claims"][0]["number"], 12)
        self.assertEqual(self.files["output"].read_text(), "")

    def test_claim_stops_a_second_effort(self):
        self.answer(first=page([pr(12)], issues=[], claims=[claim(12)]))
        r = self.agent_job("claim")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.files["output"].read_text(), "claimed_by=12\n")
        self.assertIn("::error::PR #12 says it fixes #9", r.stdout)
        self.assertTrue(self.out.exists())

    def test_claim_passes_with_none(self):
        self.answer(first=page([pr(12)], issues=[], claims=[claim(30, head="factory/9-impl", author=BOT)]))
        r = self.agent_job("claim")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.files["output"].read_text(), "")

    def test_a_failed_read_fails_the_step(self):
        self.fixture.write_text("{}")
        r = self.agent_job("claim")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.files["output"].read_text(), "")
        self.assertFalse(self.out.exists())


class Planning(unittest.TestCase):
    """open_work.py planning: the issue's own spec, plan or split PR still open, which no stage plans again (no work
    twice)."""

    APP = 4242

    def pr(self, number, ref, author=APP, repo="o/r", base="main"):
        return {"number": number, "ref": ref, "repo": repo, "author": author, "base": base, "default": "main"}

    def test_the_issues_own_document_pr(self):
        for kind in ("spec", "plan", "split"):
            with self.subTest(kind=kind):
                self.assertEqual(open_work.planning([self.pr(304, f"factory/7-{kind}")], "o/r", 7, self.APP),
                                 (304, kind))

    def test_only_the_apps_own_on_this_issue(self):
        for pr in (self.pr(304, "factory/7-plan", author=1),       # anyone can push a branch name
                   self.pr(304, "factory/7-plan", repo="fork/r"),  # a fork's
                   self.pr(304, "factory/70-plan"),                 # another issue's
                   self.pr(304, "factory/7-impl"),                  # a code PR isn't a plan waiting for approval
                   self.pr(304, "factory/7-plan-fable"),            # nor anything but the exact branch
                   self.pr(304, "factory/7-plan", base="release")):  # a merge elsewhere approves nothing
            with self.subTest(pr=pr):
                self.assertIsNone(open_work.planning([pr], "o/r", 7, self.APP))
        self.assertIsNone(open_work.planning([], "o/r", 7, self.APP))

    def test_what_ends_the_wait(self):
        # Each way on works: a split takes no "request changes" (no revision starts for one), and closing the PR plans
        # afresh only with CD's start label.
        self.assertEqual(open_work.ways(304, "plan"),
                         "merge #304 to approve the plan and start execution, request changes on it, or close it, "
                         "delete its branch and add `factory:ready-to-plan` to plan afresh.")
        self.assertIn("merge #304 to approve the spec and start the plan, request changes on it,",
                      open_work.ways(304, "spec"))
        split = open_work.ways(304, "split")
        self.assertIn("edit its parts table and catalog rows on its branch first", split)
        self.assertNotIn("request changes", split)

    def test_anything_that_fails_is_cant_tell_never_none(self):
        # Exit 1 says no plan is open: a gh that can't start, or settings that can't be read, exit 2.
        from unittest import mock
        self.enterContext(mock.patch.dict(os.environ, {"GH_REPO": "o/r"}))
        real = open_work.open_planning
        for error in (OSError("no gh"), KeyError("app")):
            with self.subTest(error=error):
                def boom(*a, **k):
                    raise error
                open_work.open_planning = boom
                try:
                    with contextlib.redirect_stderr(io.StringIO()):
                        self.assertEqual(open_work.main(["planning", "7"]), 2)
                finally:
                    open_work.open_planning = real
        # None open is said, with exit 0: a shell error's exit 1 is never read as it.
        open_work.open_planning = lambda *a, **k: None
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(open_work.main(["planning", "7"]), 0)
            self.assertEqual(out.getvalue(), "none\n")
        finally:
            open_work.open_planning = real

    def test_it_asks_for_the_three_heads_by_name(self):
        # Never a scan of every open PR: one request per head it can be, by name.
        from unittest import mock
        calls = []

        def run(args, **kw):
            calls.append(args[3])
            out = json.dumps({"number": 304, "ref": "factory/7-plan", "repo": "o/r", "author": self.APP,
                              "base": "main", "default": "main"}) if "7-plan" in args[3] else ""
            return subprocess.CompletedProcess(args, 0, out, "")
        with mock.patch.object(open_work.subprocess, "run", run):
            self.assertEqual(open_work.open_planning("o/r", 7, self.APP), (304, "plan"))
        self.assertEqual(calls, [f"repos/o/r/pulls?state=open&head=o:factory/7-{k}&per_page=100"
                                 for k in ("spec", "plan", "split")])

    def test_the_issues_own_code_pr(self):
        # The code PR (factory/<n>-impl), which a fresh implementation would collide with; never a planning PR.
        self.assertEqual(open_work.planning([self.pr(320, "factory/7-impl"), self.pr(304, "factory/7-plan")], "o/r", 7,
                                            self.APP, kinds=("impl",)), (320, "impl"))
        self.assertIsNone(open_work.planning([self.pr(320, "factory/7-impl-fable"), self.pr(320, "factory/7-impl",
                                                                                            author=1)],
                                             "o/r", 7, self.APP, kinds=("impl",)))
        # Carrying on only where its stop offers it (an execution with gates left refuses it), and the label restarts a
        # direct fix only: a plan's execution is dispatched again with its plan.
        self.assertEqual(open_work.code_ways(320),
                         "review #320 and merge it when it's ready, ask for changes on it (a reply there, a \"Request "
                         "changes\" review or `factory:revise`), carry it on where its stop comment offers that, or "
                         "close it and delete its branch to start afresh (`factory:ready-for-dispatch` for a direct fix; "
                         "an approved plan's execution is dispatched again with its plan).")

    def test_code_asks_for_the_impl_head_and_says_its_ways(self):
        from unittest import mock
        self.enterContext(mock.patch.dict(os.environ, {"GH_REPO": "o/r"}))
        seen = []
        real = open_work.open_planning
        open_work.open_planning = lambda repo, issue, app_id=None, kinds=open_work.PLANNING: (
            seen.append(kinds) or (320, "impl"))
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(open_work.main(["code", "7"]), 0)
        finally:
            open_work.open_planning = real
        self.assertEqual(seen, [("impl",)])
        self.assertEqual(out.getvalue(), f"320 impl\n{open_work.code_ways(320)}\n")

    def test_the_lowest_numbered_of_several(self):
        got = open_work.planning([self.pr(310, "factory/7-plan"), self.pr(305, "factory/7-spec")], "o/r", 7, self.APP)
        self.assertEqual(got, (305, "spec"))


class Workflows(unittest.TestCase):
    """The rendered workflows: which jobs read the open PRs, and where a fresh start checks the claim."""

    @classmethod
    def setUpClass(cls):
        import yaml
        cls.flows = {name: yaml.safe_load((WORKFLOWS / f"factory-{name}.yml").read_text())
                     for name in ("triage", "implement", "plan", "revise")}

    def step(self, flow, job, name):
        return next(s for s in self.flows[flow]["jobs"][job]["steps"] if s.get("name", "").startswith(name))

    def test_agent_jobs_read_pull_requests(self):
        for flow, job in (("triage", "triage"), ("implement", "implement"), ("plan", "plan")):
            with self.subTest(flow=flow):
                perms = self.flows[flow]["jobs"][job]["permissions"]
                self.assertEqual(perms["pull-requests"], "read")
                self.assertTrue(all(v == "read" for v in perms.values()))

    def test_triage_snapshots_without_a_claim(self):
        step = self.step("triage", "triage", "Fetch issue context")
        self.assertIn(".github/factory/agent_job.sh open-work\n", step["run"])
        self.assertNotIn("open-work claim", step["run"])
        self.assertIn("DEFAULT_BRANCH", step["env"])
        self.assertEqual(step["id"], "context")
        self.assertEqual(self.flows["triage"]["jobs"]["triage"]["outputs"]["prepared"], "${{ steps.context.outcome }}")

    def test_implement_and_plan_check_the_claim_before_the_agent(self):
        for flow, job, check in (("implement", "implement", '"$CHECKS/agent_job.sh" open-work claim; else '
                                                            '"$CHECKS/agent_job.sh" open-work; fi'),
                                 ("plan", "plan", '"$CHECKS/agent_job.sh" open-work claim\n')):
            with self.subTest(flow=flow):
                step = self.step(flow, job, "Prepare")
                self.assertIn(check, step["run"])
                self.assertIn("DEFAULT_BRANCH", step["env"])
                # After the existing-branch refusal, before the services and the dependencies.
                run = step["run"]
                self.assertLess(run.index("already exists"), run.index(check))
                self.assertLess(run.index(check), run.index('"$CHECKS/agent_job.sh" services'))
                self.assertEqual(self.flows[flow]["jobs"][job]["outputs"]["claimed-by"],
                                 "${{ steps.prepare.outputs.claimed_by }}")

    def test_revise_snapshots_without_a_claim(self):
        step = self.step("revise", "revise", "Switch to the PR")
        self.assertIn('"$CHECKS/agent_job.sh" open-work\n', step["run"])
        self.assertNotIn("open-work claim", step["run"])
        self.assertIn("DEFAULT_BRANCH", step["env"])
        self.assertEqual(self.flows["revise"]["jobs"]["revise"]["permissions"]["pull-requests"], "read")

    def test_the_plan_and_execute_prompts_point_at_the_snapshot(self):
        plan = self.step("plan", "plan", "Prepare")["run"]
        self.assertIn('"$prompt" "$claimed" "$data" "$openwork" "$hygiene"', plan)
        self.assertIn("name in the plan any open PR it depends on or must avoid", plan)
        execute = self.step("implement", "implement", "Prepare")["run"]
        prompt = next(line for line in execute.splitlines() if "FACTORY_PROMPT=/$skill $PLAN" in line)
        self.assertIn("$GITHUB_WORKSPACE/.factory/open-work.json", prompt)

    def test_the_writers_list_overlaps(self):
        # Before the guard renders, never failing the step; a continued PR's is the whole PR's, with its segment's.
        for flow, bundle in (("implement", "${CONTINUE_PR:+--continued}"), ("revise", "--continued")):
            with self.subTest(flow=flow):
                job = self.flows[flow]["jobs"]["writer"]
                self.assertEqual(job["permissions"]["pull-requests"], "read")
                run = next(s for s in job["steps"] if s.get("id") == "check")["run"]
                self.assertIn("open_work.py overlaps", run)
                self.assertIn(bundle, run)
                self.assertIn("|| echo \"::warning::", run)
                self.assertLess(run.index("open_work.py overlaps"), run.index('OVERLAPS="$RUNNER_TEMP/overlaps.json" '
                                                                              "python3 -I .github/factory/implement_guard.py"))
                self.assertIn('GH_TOKEN="$READ_TOKEN"', run)

    def test_the_failure_comment_names_the_claiming_pr(self):
        for flow, job in (("implement", "implement"), ("plan", "plan")):
            with self.subTest(flow=flow):
                step = self.step(flow, "report-failure", "Comment on the issue")
                self.assertEqual(step["env"]["CLAIMED_BY"], f"${{{{ needs.{job}.outputs.claimed-by }}}}")
                run = step["run"]
                self.assertIn('why="PR #$CLAIMED_BY says it fixes this issue, so the factory didn\'t start a second '
                              'effort."', run)
                self.assertIn('next="Close or unlink that PR and run the stage again."', run)
                # Ahead of the generic "before the agent started".
                self.assertLess(run.index("CLAIMED_BY =~"), run.index('"$PREPARED" != success'))



def git_at_least(major, minor):
    m = re.search(r"(\d+)\.(\d+)", subprocess.run(["git", "--version"], capture_output=True, text=True).stdout)
    return bool(m) and (int(m[1]), int(m[2])) >= (major, minor)


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgSign=false",
                           *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@unittest.skipUnless(git_at_least(2, 40), "needs git 2.40 or later (merge-tree --merge-base)")
class Overlaps(Fixture):
    """open_work.py overlaps against real repositories: an origin with the PRs' heads at refs/pull/<n>/head, the
    writer's shallow checkout of the base (gc.auto 0 in it, as actions/checkout sets), and the run's commits in a
    bundle."""

    def setUp(self):
        super().setUp()
        self.origin = self.root / "origin"
        self.origin.mkdir()
        git(self.origin, "init", "-q", "-b", "main")
        self.write(self.origin, **{"a.py": "1\n2\n3\n", "b.py": "1\n2\n3\n", "c.py": "1\n2\n3\n", "d.py": "1\n"})
        self.m0 = self.commit(self.origin, "m0")
        self.write(self.origin, **{"c.py": "1\nmain\n3\n"})
        self.m1 = self.commit(self.origin, "m1")
        self.heads = {}
        # Each PR's head, off main: 20 changes a.py's first line (ours does too: a conflict), 21 b.py's last (ours its
        # first: clean), 22, from before main changed c.py, c.py's middle line (its own conflict with main), 23 only
        # d.py, 24 is on this run's own branch, and 25 can't be compared.
        for number, base, files in ((20, self.m1, {"a.py": "one\n2\n3\n"}), (21, self.m1, {"b.py": "1\n2\nthree\n"}),
                                    (22, self.m0, {"c.py": "1\ntheirs\n3\n"}), (23, self.m1, {"d.py": "x\n"}),
                                    (24, self.m1, {"a.py": "x\n2\n3\n"}), (25, self.m1, {"b.py": "1\ntwo\n3\n"})):
            git(self.origin, "checkout", "-q", "--detach", base)
            self.write(self.origin, **files)
            self.heads[number] = self.commit(self.origin, f"pr {number}")
            git(self.origin, "update-ref", f"refs/pull/{number}/head", self.heads[number])
        git(self.origin, "checkout", "-q", "main")
        self.merge_bases = {20: self.m1, 21: self.m1, 22: self.m0, 23: self.m1, 24: self.m1}

    def write(self, repo, **files):
        for name, text in files.items():
            (repo / name).write_text(text)

    def commit(self, repo, message):
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", message)
        return git(repo, "rev-parse", "HEAD")

    def run_commits(self, base, *changes):
        """The run's commits, one per change, on base, as the agent job bundles them (base..HEAD)."""
        work = self.root / "agent"
        shutil.rmtree(work, ignore_errors=True)
        git(self.root, "clone", "-q", str(self.origin), str(work))
        git(work, "checkout", "-q", "--detach", base)
        heads = []
        for i, files in enumerate(changes):
            self.write(work, **files)
            heads.append(self.commit(work, f"run {i}"))
        bundle = self.root / "run.bundle"
        git(work, "bundle", "create", "-q", str(bundle), f"{base}..HEAD")
        return bundle, heads

    def listing(self, start, numbers=(20, 21, 22, 23, 24, 25)):
        files = {20: ("a.py",), 21: ("b.py",), 22: ("c.py",), 23: ("d.py",), 24: ("a.py",), 25: ("b.py",)}
        nodes = [pr(n, head="factory/9-impl" if n == 24 else f"topic-{n}", files=files[n], sha=self.heads[n],
                    draft=n == 21, title="A @someone [link](x) title " + "y" * 90 if n == 20 else None)
                 for n in numbers]
        compare = {f"repos/o/r/compare/{start}...{self.heads[n]}?per_page=1": self.merge_bases[n]
                   for n in numbers if n in self.merge_bases}
        self.fixture.write_text(json.dumps({"": page(nodes), "compare": compare}))

    def overlaps(self, checkout, bundle, base, *flags):
        r = subprocess.run([sys.executable, "-I", str(FACTORY / "open_work.py"), "overlaps", str(bundle), base,
                            "factory/9-impl", str(self.root / "overlaps.json"), *flags], cwd=checkout,
                           env={**self.env, "GH_TOKEN": "t"}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads((self.root / "overlaps.json").read_text())

    def test_a_fresh_run(self):
        bundle, _ = self.run_commits(self.m1, {"a.py": "uno\n2\n3\n", "b.py": "B\n2\n3\n", "c.py": "1\nmain\nC\n"})
        checkout = self.root / "writer"
        git(self.root, "clone", "-q", "-c", "gc.auto=0", "--depth=1", f"file://{self.origin}", str(checkout))
        self.listing(self.m1)
        data = self.overlaps(checkout, bundle, self.m1)
        self.assertEqual(data["error"], "")
        by = {p["number"]: p for p in data["prs"]}
        # Not 23 (no file in common) or 24 (this run's own branch).
        self.assertEqual(list(by), [20, 21, 22, 25])
        self.assertEqual((by[20]["result"], by[20]["conflicts"], by[20]["shared"]), ("conflicts", ["a.py"], ["a.py"]))
        self.assertEqual((by[21]["result"], by[21]["draft"]), ("clean", True))
        self.assertEqual(by[22]["result"], "theirs")
        self.assertEqual(by[25]["result"], "untested")
        self.assertNotIn("since", by[20])
        # The writer's checkout stays as it was: shallow, at the base.
        self.assertEqual(git(checkout, "rev-parse", "--is-shallow-repository"), "true")
        self.assertEqual(git(checkout, "rev-parse", "HEAD"), self.m1)

    def test_a_continued_run_lists_the_whole_pr_and_its_segment(self):
        # The PR's first segment changed a.py; this one changes b.py. The writer's checkout is the default branch,
        # whole: it stays whole.
        bundle, (first, second) = self.run_commits(self.m1, {"a.py": "uno\n2\n3\n"}, {"b.py": "B\n2\n3\n"})
        segment = self.root / "segment.bundle"
        git(self.root / "agent", "bundle", "create", "-q", str(segment), f"{first}..HEAD")
        checkout = self.root / "writer"
        git(self.root, "clone", "-q", str(self.origin), str(checkout))
        git(checkout, "fetch", "-q", str(bundle), "HEAD:refs/heads/pr")
        self.listing(self.m1, (20, 21))
        data = self.overlaps(checkout, segment, first, "--continued")
        by = {p["number"]: p for p in data["prs"]}
        self.assertEqual((by[20]["shared"], by[20]["since"], by[20]["result"]), (["a.py"], [], "conflicts"))
        self.assertEqual((by[21]["shared"], by[21]["since"], by[21]["result"]), (["b.py"], ["b.py"], "clean"))
        self.assertEqual(git(checkout, "rev-parse", "--is-shallow-repository"), "false")

    def test_a_conflict_counts_only_in_a_file_both_change(self):
        # PR 26 left main after this run's start, which main had moved past: the first merge brings main's newer
        # change to d.py along, and this run's own change to d.py conflicts with it, which isn't PR 26's doing.
        self.write(self.origin, **{"d.py": "main\n"})
        m2 = self.commit(self.origin, "m2")
        git(self.origin, "checkout", "-q", "--detach", m2)
        self.write(self.origin, **{"b.py": "1\n2\nthree\n"})
        self.heads[26] = self.commit(self.origin, "pr 26")
        git(self.origin, "update-ref", "refs/pull/26/head", self.heads[26])
        git(self.origin, "checkout", "-q", "main")
        bundle, _ = self.run_commits(self.m1, {"b.py": "B\n2\n3\n", "d.py": "ours\n"})
        checkout = self.root / "writer"
        git(self.root, "clone", "-q", "-c", "gc.auto=0", "--depth=1", f"file://{self.origin}", str(checkout))
        git(checkout, "fetch", "-q", "--depth=1", "origin", self.m1)
        nodes = [pr(26, head="topic-26", files=("b.py",), sha=self.heads[26])]
        self.fixture.write_text(json.dumps({"": page(nodes), "compare": {
            f"repos/o/r/compare/{self.m1}...{self.heads[26]}?per_page=1": self.m1}}))
        (entry,) = self.overlaps(checkout, bundle, self.m1)["prs"]
        self.assertEqual((entry["result"], entry["why"]),
                         ("untested", "a conflict outside the files both change, which can't be placed"))

    def test_a_head_pushed_since_the_listing_is_untested(self):
        bundle, _ = self.run_commits(self.m1, {"b.py": "B\n2\n3\n"})
        checkout = self.root / "writer"
        git(self.root, "clone", "-q", "-c", "gc.auto=0", "--depth=1", f"file://{self.origin}", str(checkout))
        self.listing(self.m1, (21,))
        git(self.origin, "update-ref", "refs/pull/21/head", self.heads[25])
        (entry,) = self.overlaps(checkout, bundle, self.m1)["prs"]
        self.assertEqual((entry["result"], entry["why"]), ("untested", "its head moved since the PRs were listed"))

    def test_out_of_time_leaves_the_rest_untested(self):
        bundle, _ = self.run_commits(self.m1, {"a.py": "uno\n2\n3\n", "b.py": "B\n2\n3\n"})
        checkout = self.root / "writer"
        git(self.root, "clone", "-q", "-c", "gc.auto=0", "--depth=1", f"file://{self.origin}", str(checkout))
        self.listing(self.m1, (20, 21))
        self.env["OPEN_WORK_OVERLAP_SECONDS"] = "-1"
        data = self.overlaps(checkout, bundle, self.m1)
        self.assertEqual([(p["result"], p["why"]) for p in data["prs"]], [("untested", "out of time")] * 2)
        self.assertEqual(data["partial"], 0)

    def test_a_pr_past_githubs_file_cap_is_counted(self):
        bundle, _ = self.run_commits(self.m1, {"b.py": "B\n2\n3\n"})
        checkout = self.root / "writer"
        git(self.root, "clone", "-q", "-c", "gc.auto=0", "--depth=1", f"file://{self.origin}", str(checkout))
        nodes = [pr(23, head="topic-23", files=("d.py",), changed=140, sha=self.heads[23]),
                 pr(21, head="topic-21", files=("b.py",), changed=140, sha=self.heads[21])]
        self.fixture.write_text(json.dumps({"": page(nodes), "compare": {
            f"repos/o/r/compare/{self.m1}...{self.heads[21]}?per_page=1": self.m1}}))
        data = self.overlaps(checkout, bundle, self.m1)
        # Counted whether or not a listed file matched.
        self.assertEqual(([p["number"] for p in data["prs"]], data["partial"]), ([21], 2))

    def test_a_conflict_past_a_cut_file_list_is_untested(self):
        # This run conflicts with PR 20 in a.py, which PR 20's cut list doesn't show: only b.py was listed.
        bundle, _ = self.run_commits(self.m1, {"a.py": "uno\n2\n3\n", "b.py": "B\n2\n3\n"})
        checkout = self.root / "writer"
        git(self.root, "clone", "-q", "-c", "gc.auto=0", "--depth=1", f"file://{self.origin}", str(checkout))
        nodes = [pr(20, head="topic-20", files=("b.py",), changed=140, sha=self.heads[20])]
        self.fixture.write_text(json.dumps({"": page(nodes), "compare": {
            f"repos/o/r/compare/{self.m1}...{self.heads[20]}?per_page=1": self.m1}}))
        (entry,) = self.overlaps(checkout, bundle, self.m1)["prs"]
        self.assertEqual(entry["result"], "untested")
        self.assertIn("outside the files both change", entry["why"])

    def test_a_revision_tests_its_own_overlaps_first(self):
        # Twelve PRs share the PR's earlier file, one shares the revision's: that one is among the ten tested.
        bundle, (first, _) = self.run_commits(self.m1, {"a.py": "uno\n2\n3\n"}, {"b.py": "B\n2\n3\n"})
        segment = self.root / "segment.bundle"
        git(self.root / "agent", "bundle", "create", "-q", str(segment), f"{first}..HEAD")
        checkout = self.root / "writer"
        git(self.root, "clone", "-q", str(self.origin), str(checkout))
        git(checkout, "fetch", "-q", str(bundle), "HEAD:refs/heads/pr")
        for n in range(100, 112):
            git(self.origin, "update-ref", f"refs/pull/{n}/head", self.heads[20])
        nodes = [pr(n, head=f"t-{n}", files=("a.py",), sha=self.heads[20]) for n in range(100, 112)]
        nodes.append(pr(21, head="topic-21", files=("b.py",), sha=self.heads[21]))
        self.fixture.write_text(json.dumps({"": page(nodes), "compare": {
            f"repos/o/r/compare/{self.m1}...{self.heads[20]}?per_page=1": self.m1,
            f"repos/o/r/compare/{self.m1}...{self.heads[21]}?per_page=1": self.m1}}))
        data = self.overlaps(checkout, segment, first, "--continued")
        self.assertEqual((data["prs"][0]["number"], data["prs"][0]["result"]), (21, "clean"))

    def test_only_the_first_ten_are_merge_tested(self):
        bundle, _ = self.run_commits(self.m1, {"b.py": "B\n2\n3\n"})
        checkout = self.root / "writer"
        git(self.root, "clone", "-q", "-c", "gc.auto=0", "--depth=1", f"file://{self.origin}", str(checkout))
        for n in range(100, 112):
            git(self.origin, "update-ref", f"refs/pull/{n}/head", self.heads[21])
        nodes = [pr(n, head=f"t-{n}", files=("b.py",), sha=self.heads[21]) for n in range(100, 112)]
        compare = {f"repos/o/r/compare/{self.m1}...{self.heads[21]}?per_page=1": self.m1}
        self.fixture.write_text(json.dumps({"": page(nodes), "compare": compare}))
        data = self.overlaps(checkout, bundle, self.m1)
        self.assertEqual([p["result"] for p in data["prs"]], ["clean"] * 10 + ["untested"] * 2)

    def test_a_failure_is_a_record_not_a_failed_step(self):
        checkout = self.root / "writer"
        git(self.root, "clone", "-q", "-c", "gc.auto=0", "--depth=1", f"file://{self.origin}", str(checkout))
        bundle, _ = self.run_commits(self.m1, {"b.py": "B\n2\n3\n"})
        self.fixture.write_text("{}")
        data = self.overlaps(checkout, bundle, self.m1)
        self.assertEqual((data["prs"], data["truncated"], data["partial"]), ([], False, 0))
        self.assertIn("gh api graphql", data["error"])
        data = self.overlaps(checkout, self.root / "no.bundle", self.m1)
        self.assertIn("the bundle doesn't verify", data["error"])

    def test_bad_arguments(self):
        for args in (["x.bundle", "abc", "b", "out"], ["x.bundle", "a" * 40, "b", "out", "--other"]):
            with self.subTest(args=args):
                r = self.run_tool("overlaps", *args)
                self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
