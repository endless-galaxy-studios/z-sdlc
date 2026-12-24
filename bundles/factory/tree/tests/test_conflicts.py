"""The conflict sweep (process/factory.md § Resolving conflicts): open_work.py conflicts against real repositories (an
origin with the PRs' heads at refs/pull/<n>/head, the sweep's checkout of the default branch with its whole history),
one try per PR head by the App's factory-resolve markers, the holds the revise gate's --check names, the cap and the
order; resolve_notice.py's start and held notices; and factory-conflicts.yml's shape."""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
import unittest.mock

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))
sys.path.insert(0, str(FACTORY / "tests"))

import markers  # noqa: E402
from test_open_work import page, pr, git, git_at_least  # noqa: E402

APP = json.loads((FACTORY / "factory.json").read_text())["app"]
APP_ID = int(APP["user_id"])
BOT = {"__typename": "Bot", "login": "the-factory", "databaseId": APP_ID}
OTHER_BOT = {"__typename": "Bot", "login": "another-app", "databaseId": APP_ID + 1}
PERSON = {"__typename": "User", "login": "someone", "databaseId": 7}
RUN_URL = "https://github.com/o/r/actions/runs/9"

# A stand-in for gh: `api graphql` answers the fixture's listing; `api repos/o/r/issues/<n>/comments` its comments, one
# a line (as --jq '.[]' prints them, U+2028 and the like left as they are); a POST (a comment) and a `workflow run` (a
# dispatch) are logged.
FAKE_GH = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    args = sys.argv[1:]
    fixture = json.load(open(os.environ["FAKE_GH_FIXTURE"]))
    if args[:2] == ["api", "graphql"]:
        number = next((a.split("=", 1)[1] for a in args if a.startswith("number=")), None)
        if number is not None:
            node = fixture.get("prs", {}).get(number)
            print(json.dumps({"data": {"repository": {"pullRequest": node}}}))
        else:
            print(json.dumps(fixture["graphql"]))
        sys.exit(0)
    if args[:2] == ["workflow", "run"]:
        if os.environ.get("FAKE_DISPATCH_FAILS"):
            sys.exit(1)
        with open(os.environ["FAKE_GH_LOG"], "a") as log:
            log.write(json.dumps({"dispatch": args[2:]}) + "\\n")
        sys.exit(0)
    assert args[0] == "api", args
    path = args[1]
    if "-f" in args:
        body = args[args.index("-f") + 1].partition("=")[2]
        with open(os.environ["FAKE_GH_LOG"], "a") as log:
            log.write(json.dumps({"path": path, "body": body}) + "\\n")
        print("{}")
        sys.exit(0)
    if path in fixture.get("raw", {}):
        # A value --jq would print (a PR's head.sha). A commit needs contents access, which only the job's token has
        # (the App's token is issues and pull requests only): GitHub answers the App's with 404 on a private repo.
        if "/commits/" in path and os.environ.get("GH_TOKEN") not in (None, "actions"):
            print("gh: Not Found (HTTP 404)", file=sys.stderr)
            sys.exit(1)
        print(fixture["raw"][path])
        sys.exit(0)
    if path not in fixture.get("comments", {}):
        print("gh: Not Found (HTTP 404)", file=sys.stderr)
        sys.exit(1)
    for c in fixture["comments"][path]:
        print(json.dumps(c, ensure_ascii=False))
""")

# revise_gate.sh resolve --check, as a stand-in: the hold the case gives each PR (FAKE_HOLDS), none by default.
FAKE_GATE = textwrap.dedent("""\
    #!/usr/bin/env bash
    [ "$1 $2" = "resolve --check" ] || exit 2
    jq -r --arg pr "$PR" '.[$pr] // "none"' <<< "${FAKE_HOLDS:-{\\}}"
""")


def resolve_marker(head, status, why=None, user_id=APP_ID, kind="Bot"):
    data = {"v": 1, "head": head, "merged": "f" * 40, "status": status, **({"why": why} if why else {})}
    return {"id": 1, "user": {"id": user_id, "type": kind}, "body": markers.marker("resolve", data) + "\nText."}


@unittest.skipUnless(git_at_least(2, 38), "needs git 2.38 or later (merge-tree --write-tree)")
class Sweep(unittest.TestCase):
    """main, and factory PRs off it: some conflict with main's later change to a.py, one only falls behind."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.factory = self.root / "factory"
        shutil.copytree(FACTORY, self.factory, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        (self.factory / "revise_gate.sh").write_text(FAKE_GATE)
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(FAKE_GH)
        (bin_dir / "gh").chmod(0o755)
        self.origin = self.root / "origin"
        self.origin.mkdir()
        git(self.origin, "init", "-q", "-b", "main")
        self.write({"a.py": "1\n2\n3\n", "b.py": "1\n"})
        base = self.commit("base")
        self.heads = {}
        # 20, 22, 23, 27, 28 and the out-of-scope ones change a.py's first line, as main does next; 21 changes only b.py.
        for number in (20, 21, 22, 23, 24, 25, 26, 27, 28, 29):
            git(self.origin, "checkout", "-q", "--detach", base)
            self.write({"b.py": "b from 21\n"} if number == 21 else {"a.py": f"one from {number}\n2\n3\n"})
            self.heads[number] = self.commit(f"pr {number}")
            git(self.origin, "update-ref", f"refs/pull/{number}/head", self.heads[number])
        git(self.origin, "checkout", "-q", "main")
        self.write({"a.py": "one from main\n2\n3\n"})
        self.main = self.commit("main moves")
        self.checkout = self.root / "sweep"
        git(self.root, "clone", "-q", str(self.origin), str(self.checkout))
        self.nodes = [pr(20, head="factory/20-impl", author=BOT, sha=self.heads[20]),
                      pr(21, head="factory/21-impl", author=BOT, sha=self.heads[21]),
                      pr(22, head="factory/22-impl", author=BOT, sha=self.heads[22]),
                      pr(23, head="factory/23-impl", author=BOT, sha=self.heads[23]),
                      pr(24, head="fix-something", author=PERSON, sha=self.heads[24]),
                      pr(25, head="factory/25-impl-fable", author=BOT, sha=self.heads[25]),
                      pr(26, head="factory/26-split", author=BOT, sha=self.heads[26]),
                      pr(27, head="factory/27-impl", author=BOT, sha=self.heads[27]),
                      pr(28, head="factory/28-impl", author=BOT, sha=self.heads[28]),
                      pr(29, head="factory/29-impl", author=OTHER_BOT, sha=self.heads[29])]
        # 22's head was tried (a resolve started on it); 23's was only held, so it's still untried.
        self.comments = {f"repos/o/r/issues/{n}/comments": [] for n in range(20, 30)}
        self.comments["repos/o/r/issues/22/comments"] = [resolve_marker(self.heads[22], "started")]
        self.comments["repos/o/r/issues/23/comments"] = [resolve_marker(self.heads[23], "held", "busy")]
        self.log = self.root / "gh.log"
        self.log.write_text("")
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "GH_REPO": "o/r", "GH_TOKEN": "t",
                    "DEFAULT_BRANCH": "main", "FAKE_GH_FIXTURE": str(self.root / "fixture.json"),
                    "FAKE_GH_LOG": str(self.log), "FAKE_HOLDS": "{}"}

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, files):
        for name, text in files.items():
            (self.origin / name).write_text(text)

    def commit(self, message):
        git(self.origin, "add", "-A")
        git(self.origin, "commit", "-q", "-m", message)
        return git(self.origin, "rev-parse", "HEAD")

    def sweep(self, *args, holds=None, expect=0):
        prs = {str(n["number"]): {**n, "state": "OPEN", "baseRefName": "main"} for n in self.nodes}
        (self.root / "fixture.json").write_text(json.dumps({"graphql": page(self.nodes), "comments": self.comments,
                                                            "prs": prs}))
        out = self.root / "conflicts.json"
        env = {**self.env, **({"FAKE_HOLDS": json.dumps(holds)} if holds else {})}
        r = subprocess.run([sys.executable, "-I", str(self.factory / "open_work.py"), "conflicts", str(out), *args],
                           cwd=self.checkout, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, expect, r.stdout + r.stderr)
        return json.loads(out.read_text()) if not expect else None

    def test_what_a_sweep_finds(self):
        data = self.sweep(holds={"23": "busy"})
        self.assertEqual(data["merged"], self.main)
        # Oldest first, two at most: 20 and 27 resolve, 28 waits for the next sweep. 21 merges cleanly (only behind),
        # 22's head was tried, 23 is held, and 24 to 26 and 29 aren't factory code PRs of the App's.
        self.assertEqual([(e["pr"], e["head"], e["workflow"], e["conflicted"]) for e in data["resolve"]],
                         [(20, self.heads[20], "factory-revise.yml", ["a.py"]),
                          (27, self.heads[27], "factory-revise.yml", ["a.py"])])
        self.assertEqual([e["pr"] for e in data["waiting"]], [28])
        self.assertEqual([(e["pr"], e["why"]) for e in data["held"]], [(23, "busy")])
        self.assertEqual(data["errors"], [])

    def test_spec_and_plan_prs_are_resolved_by_revise_doc(self):
        # A document PR's revise workflow resolves it; a split PR (26) stays out.
        self.nodes[7] = pr(27, head="factory/27-spec", author=BOT, sha=self.heads[27])
        self.nodes[8] = pr(28, head="factory/28-plan", author=BOT, sha=self.heads[28])
        data = self.sweep(holds={"20": "halt", "23": "busy"})
        self.assertEqual([(e["pr"], e["workflow"]) for e in data["resolve"]],
                         [(27, "factory-revise-doc.yml"), (28, "factory-revise-doc.yml")])

    def test_a_comment_with_a_line_separator_is_one_comment(self):
        # jq prints U+2028, U+0085 and U+2029 as they are: 22's head is still tried, and its PR isn't an error.
        person = {"id": 2, "user": {"id": 1, "type": "User"}, "body": "first\u2028second\u0085third\u2029fourth"}
        self.comments["repos/o/r/issues/22/comments"].insert(0, person)
        data = self.sweep()
        self.assertEqual(data["errors"], [])
        self.assertNotIn(22, [e["pr"] for e in data["resolve"]])

    def test_held_prs_dont_take_a_dispatch(self):
        data = self.sweep(holds={"20": "halt", "27": "gate G2"})
        self.assertEqual([e["pr"] for e in data["resolve"]], [23, 28])
        self.assertEqual([(e["pr"], e["why"], e.get("gate")) for e in data["held"]],
                         [(20, "halt", None), (27, "gate", "G2")])

    def test_a_held_marker_or_anyone_elses_doesnt_make_a_head_tried(self):
        # 20's newest marker for its head is held; one by a person says started: neither counts.
        self.comments["repos/o/r/issues/20/comments"] = [resolve_marker(self.heads[20], "started", user_id=1, kind="User"),
                                                         resolve_marker(self.heads[20], "held", "halt")]
        # 27 was tried on an older head: a new head is untried.
        self.comments["repos/o/r/issues/27/comments"] = [resolve_marker("e" * 40, "escalated")]
        data = self.sweep()
        self.assertEqual([e["pr"] for e in data["resolve"]], [20, 23])

    def test_cds_dispatch_tries_a_tried_head_again(self):
        # The PR is read directly, however many PRs are open.
        data = self.sweep("--pr", "22")
        self.assertEqual([e["pr"] for e in data["resolve"]], [22])
        self.assertEqual((data["held"], data["waiting"]), ([], []))

    def test_a_clean_record_tried_nothing(self):
        # The resolve found main merging cleanly (main moved on), then main conflicted again: the head is untried.
        self.comments["repos/o/r/issues/22/comments"].append(resolve_marker(self.heads[22], "clean"))
        data = self.sweep()
        self.assertEqual([e["pr"] for e in data["resolve"]], [20, 22])

    def test_a_stop_at_a_workflow_is_tried_again(self):
        # The factory stopped there until 2026-12-24, and CD had to merge: it resolves such a PR now.
        self.comments["repos/o/r/issues/22/comments"].append(resolve_marker(self.heads[22], "escalated", "workflows"))
        self.assertEqual([e["pr"] for e in self.sweep()["resolve"]], [20, 22])
        self.comments["repos/o/r/issues/22/comments"].append(resolve_marker(self.heads[22], "escalated", "dependency"))
        self.assertNotIn(22, [e["pr"] for e in self.sweep()["resolve"]])

    def test_a_conflict_git_names_no_file_for_is_held_for_cd(self):
        # git stops with no conflicted file to name (a directory one side moved while the other added to it, in some
        # versions): nothing to resolve, so it's CD's, held as manual and never dispatched.
        import open_work
        real = open_work.merge_tree
        r1 = subprocess.CompletedProcess([], 1, "", "")
        cwd = os.getcwd()
        (self.root / "fixture.json").write_text(json.dumps({"graphql": page(self.nodes[:1]), "comments": self.comments}))
        try:
            os.chdir(self.checkout)
            open_work.merge_tree = lambda *a: (r1, "tree", [])
            with unittest.mock.patch.dict(os.environ, self.env):
                data = open_work.conflicts("o/r", "main", app_id=APP_ID)
        finally:
            open_work.merge_tree = real
            os.chdir(cwd)
        self.assertEqual([(e["pr"], e["why"]) for e in data["held"]], [(20, "manual")])
        self.assertEqual(data["resolve"], [])

    def test_more_conflicted_files_than_a_resolve_notes_is_held_for_cd(self):
        import open_work
        real = open_work.merge_tree
        r1 = subprocess.CompletedProcess([], 1, "", "")
        cwd = os.getcwd()
        (self.root / "fixture.json").write_text(json.dumps({"graphql": page(self.nodes[:1]), "comments": self.comments}))
        try:
            os.chdir(self.checkout)
            open_work.merge_tree = lambda *a: (r1, "tree", [f"api/f{i}.py" for i in range(41)])
            with unittest.mock.patch.dict(os.environ, self.env):
                data = open_work.conflicts("o/r", "main", app_id=APP_ID)
        finally:
            open_work.merge_tree = real
            os.chdir(cwd)
        self.assertEqual([(e["pr"], e["why"]) for e in data["held"]], [(20, "many")])

    def test_a_pr_that_cant_be_read_is_an_error_and_the_sweep_goes_on(self):
        git(self.origin, "update-ref", "-d", "refs/pull/20/head")
        data = self.sweep()
        self.assertEqual([e["pr"] for e in data["errors"]], [20])
        self.assertEqual([e["pr"] for e in data["resolve"]], [23, 27])

    def test_a_head_pushed_since_the_listing_is_an_error(self):
        git(self.origin, "update-ref", "refs/pull/27/head", self.heads[28])
        data = self.sweep()
        self.assertIn("moved", next(e["why"] for e in data["errors"] if e["pr"] == 27))

    def test_a_gate_check_that_fails_is_an_error(self):
        (self.factory / "revise_gate.sh").write_text("#!/usr/bin/env bash\necho '::error::nope'\nexit 1\n")
        data = self.sweep()
        self.assertEqual(data["resolve"], [])
        self.assertEqual(sorted(e["pr"] for e in data["errors"]), [20, 23, 27, 28])

    def test_a_listing_that_fails_fails_the_sweep(self):
        (self.root / "bin" / "gh").write_text("#!/bin/sh\nexit 1\n")
        self.sweep(expect=2)


class Notices(unittest.TestCase):
    """resolve_notice.py started and held: what the sweep posts as the App."""

    HEAD, MERGED = "a" * 40, "b" * 40

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(FAKE_GH)
        (bin_dir / "gh").chmod(0o755)
        self.log = self.root / "gh.log"
        self.log.write_text("")
        self.comments = {"repos/o/r/issues/5/comments": []}
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "GH_REPO": "o/r", "GH_TOKEN": "app",
                    "DEFAULT_BRANCH": "main", "RUN_URL": RUN_URL, "FAKE_GH_FIXTURE": str(self.root / "fixture.json"),
                    "FAKE_GH_LOG": str(self.log), "GITHUB_RUN_ID": "9"}

    def tearDown(self):
        self.tmp.cleanup()

    def notice(self, *args):
        (self.root / "fixture.json").write_text(json.dumps({"comments": self.comments}))
        r = subprocess.run([sys.executable, "-I", str(FACTORY / "resolve_notice.py"), *args], env=self.env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_the_start(self):
        conflicts = self.root / "conflicted.json"
        conflicts.write_text(json.dumps([f"api/f{i}.py" for i in range(12)]))
        (posted,) = self.notice("started", "5", self.HEAD, self.MERGED, str(conflicts))
        self.assertEqual(posted["path"], "repos/o/r/issues/5/comments")
        self.assertEqual(markers.find(posted["body"], "resolve"),
                         {"v": 1, "head": self.HEAD, "merged": self.MERGED, "status": "started", "run": 9})
        self.assertIn("**Conflicts with `main` at `bbbbbbb`** in `api/f0.py`", posted["body"])
        self.assertIn("and 2 more: the factory is merging `main` in and resolving them.", posted["body"])

    def test_a_hold_once_per_head_and_reason(self):
        (posted,) = self.notice("held", "5", self.HEAD, self.MERGED, "gate", "G2")
        self.assertEqual(markers.find(posted["body"], "resolve"),
                         {"v": 1, "head": self.HEAD, "merged": self.MERGED, "status": "held", "why": "gate"})
        self.assertIn("production gate G2 to pass", posted["body"])
        self.assertIn("The conflict sweep resolves it after the last gate, at the next merge into `main`, when a factory "
                      "stage next finishes, or its daily run.", posted["body"])
        # The same head and reason again: nothing; a person's copy of the marker doesn't count.
        self.comments["repos/o/r/issues/5/comments"] = [{"id": 1, "user": {"id": APP_ID, "type": "Bot"},
                                                          "body": posted["body"]}]
        self.log.write_text("")
        self.assertEqual(self.notice("held", "5", self.HEAD, self.MERGED, "gate", "G2"), [])
        self.comments["repos/o/r/issues/5/comments"][0]["user"] = {"id": 1, "type": "User"}
        self.assertEqual(len(self.notice("held", "5", self.HEAD, self.MERGED, "gate", "G2")), 1)

    def test_tried_reads_the_heads_newest_record(self):
        def tried(*run):
            """Its word, or None for a failure (a non-zero exit), which the writer reads as neither."""
            (self.root / "fixture.json").write_text(json.dumps({"comments": self.comments}))
            r = subprocess.run([sys.executable, "-I", str(FACTORY / "resolve_notice.py"), "tried", "5", self.HEAD, *run],
                               env=self.env, capture_output=True, text=True)
            return r.stdout.strip() if r.returncode == 0 else None
        self.assertEqual(tried(), "untried")
        for status, word in (("started", "tried"), ("failed", "tried"), ("held", "untried"), ("clean", "untried"),
                             ("resolved", "tried")):
            with self.subTest(status=status):
                self.comments["repos/o/r/issues/5/comments"] = [resolve_marker(self.HEAD, status, "busy")]
                self.assertEqual(tried(), word)
        self.comments["repos/o/r/issues/5/comments"] = [resolve_marker(self.HEAD, "escalated", "workflows")]
        self.assertEqual(tried(), "untried")
        # A comment with a line separator in it, which jq prints as it is, is one comment (json_lines.py).
        person = {"id": 2, "user": {"id": 1, "type": "User"}, "body": "first\u2028second\u0085third\u2029fourth"}
        self.comments["repos/o/r/issues/5/comments"] = [person]
        self.assertEqual(tried(), "untried")
        self.comments["repos/o/r/issues/5/comments"] = [person, resolve_marker(self.HEAD, "started")]
        self.assertEqual(tried(), "tried")
        # CD's dispatch for one PR (--run): only a start that run posted counts.
        self.comments["repos/o/r/issues/5/comments"] = [resolve_marker(self.HEAD, "started")]
        self.assertEqual(tried("--run", "9"), "untried")
        mine = {"v": 1, "head": self.HEAD, "merged": self.MERGED, "status": "started", "run": 9}
        self.comments["repos/o/r/issues/5/comments"].append(
            {"id": 3, "user": {"id": APP_ID, "type": "Bot"}, "body": markers.marker("resolve", mine) + "\nText."})
        self.assertEqual(tried("--run", "9"), "tried")
        self.assertEqual(tried("--run", "10"), "untried")
        # That run's start on an older head counts too: a re-run of every job reads the PR's head again.
        self.comments["repos/o/r/issues/5/comments"][-1]["body"] = markers.marker(
            "resolve", {**mine, "head": "c" * 40}) + "\nText."
        self.assertEqual(tried("--run", "9"), "tried")
        # Comments that can't be read, or read as something else, and a bad argument say neither: only the word
        # untried dispatches.
        self.comments["repos/o/r/issues/5/comments"] = ["not a comment"]
        self.assertIsNone(tried())
        del self.comments["repos/o/r/issues/5/comments"]
        self.assertIsNone(tried())
        self.assertIsNone(tried("--run", "9"))
        self.comments["repos/o/r/issues/5/comments"] = []
        self.assertIsNone(tried("--run", "x"))

    def test_a_credential_like_path_isnt_shown_in_the_start(self):
        conflicts = self.root / "conflicted.json"
        conflicts.write_text(json.dumps(["api/a.py", "keys/ghp_" + "a" * 30 + ".txt"]))
        (posted,) = self.notice("started", "5", self.HEAD, self.MERGED, str(conflicts))
        self.assertNotIn("ghp_", posted["body"])
        self.assertIn("(a path not shown: it holds a credential-like string)", posted["body"])

    def test_bad_arguments(self):
        for args in (["held", "5", self.HEAD, self.MERGED, "maybe"], ["held", "x", self.HEAD, self.MERGED, "halt"],
                     ["started", "5", "main", self.MERGED, "f"], ["other"]):
            with self.subTest(args=args):
                r = subprocess.run([sys.executable, "-I", str(FACTORY / "resolve_notice.py"), *args], env=self.env,
                                   capture_output=True, text=True)
                self.assertNotEqual(r.returncode, 0)


class Writer(unittest.TestCase):
    """factory-conflicts.yml's writer step, as rendered, with gh and the revise gate's check stood in for: one try per
    PR head, CD's dispatch for one PR tries a tried head again, and records that can't be read start nothing."""

    HEAD, MERGED = "a" * 40, "b" * 40

    def setUp(self):
        import yaml
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        shutil.copytree(FACTORY, self.root / ".github" / "factory", ignore=shutil.ignore_patterns("tests", "__pycache__"))
        (self.root / ".github" / "factory" / "revise_gate.sh").write_text(FAKE_GATE)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        (self.bin / "gh").write_text(FAKE_GH)
        (self.bin / "gh").chmod(0o755)
        (self.root / "temp").mkdir()
        flow = yaml.safe_load((FACTORY.parent / "workflows" / "factory-conflicts.yml").read_text())
        self.script = flow["jobs"]["writer"]["steps"][-1]["run"]
        self.comments = {"repos/o/r/issues/5/comments": []}

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, one_pr="", dispatch_fails=False, holds=None, waiting=(), heads=None, base=None, base_unread=False):
        """The step's run: its exit, the dispatches and the comments it posted. holds: the revise gate's check of each
        PR just before its dispatch; waiting: the PRs past the sweep's resolves; heads: each PR's head now (by default
        the one the check found)."""
        heads = heads or {5: self.HEAD, **{w["pr"]: w["head"] for w in waiting}}
        (self.root / "fixture.json").write_text(json.dumps({"comments": self.comments, "raw": {
            **{f"repos/o/r/pulls/{pr}": head for pr, head in heads.items()},
            **({} if base_unread else {"repos/o/r/commits/main": base or self.MERGED})}}))
        log = self.root / "gh.log"
        log.write_text("")
        found = {"merged": self.MERGED, "held": [], "waiting": list(waiting),
                 "resolve": [{"pr": 5, "head": self.HEAD, "workflow": "factory-revise.yml", "conflicted": ["api/a.py"]}]}
        env = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "GH_REPO": "o/r", "GH_TOKEN": "app",
               "ACTIONS_TOKEN": "actions", "DEFAULT_BRANCH": "main", "RUN_URL": RUN_URL, "FOUND": json.dumps(found),
               "ONE_PR": one_pr, "GITHUB_RUN_ID": "9", "RUNNER_TEMP": str(self.root / "temp"),
               **({"FAKE_DISPATCH_FAILS": "1"} if dispatch_fails else {}),
               "GITHUB_STEP_SUMMARY": str(self.root / "summary"), "FAKE_GH_FIXTURE": str(self.root / "fixture.json"),
               "FAKE_GH_LOG": str(log), "FAKE_HOLDS": json.dumps(holds or {})}
        r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", self.script], cwd=self.root,
                           env=env, capture_output=True, text=True)
        writes = [json.loads(line) for line in log.read_text().splitlines()]
        return r, [w["dispatch"] for w in writes if "dispatch" in w], [w for w in writes if "path" in w]

    def test_the_sweep_tries_each_head_once(self):
        r, dispatched, posted = self.write()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(dispatched), 1)
        self.assertIn("pr=5", dispatched[0])
        self.assertEqual(markers.find(posted[0]["body"], "resolve")["status"], "started")
        self.comments["repos/o/r/issues/5/comments"] = [resolve_marker(self.HEAD, "started")]
        r, dispatched, posted = self.write()
        self.assertEqual((r.returncode, dispatched, posted), (0, [], []))

    def test_cds_dispatch_for_one_pr_tries_a_tried_head_again(self):
        self.comments["repos/o/r/issues/5/comments"] = [resolve_marker(self.HEAD, "failed")]
        # Its dispatch fails: nothing is posted, and a re-run of the run still tries.
        r, dispatched, posted = self.write(one_pr="5", dispatch_fails=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual((dispatched, posted), ([], []))
        r, dispatched, posted = self.write(one_pr="5")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(dispatched), 1)
        self.assertEqual(len(posted), 1)
        # A re-run of that run after its dispatch finds the start it posted, whatever the resolve has posted since:
        # never a second resolve.
        self.comments["repos/o/r/issues/5/comments"] += [
            {"id": 2, "user": {"id": APP_ID, "type": "Bot"}, "body": posted[0]["body"]},
            resolve_marker(self.HEAD, "failed")]
        r, dispatched, posted = self.write(one_pr="5")
        self.assertEqual((r.returncode, dispatched, posted), (0, [], []))
        # The sweep, on that head, doesn't try it again either.
        r, dispatched, posted = self.write()
        self.assertEqual((r.returncode, dispatched, posted), (0, [], []))

    def test_a_hold_found_at_the_dispatch_is_said(self):
        # Nothing waits in silence (CD, 2026-12-15): a revision that started since the check holds the resolve, and the
        # PR hears why, once per head and reason, as for a hold the check found.
        for hold, why in (("busy", "busy"), ("gate G3", "gate")):
            with self.subTest(hold=hold):
                self.comments["repos/o/r/issues/5/comments"] = []
                r, dispatched, posted = self.write(holds={"5": hold})
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(dispatched, [])
                (notice,) = posted
                self.assertEqual(markers.find(notice["body"], "resolve"),
                                 {"v": 1, "head": self.HEAD, "merged": self.MERGED, "status": "held", "why": why})
                if why == "gate":
                    self.assertIn("production gate G3 to pass", notice["body"])
                self.comments["repos/o/r/issues/5/comments"] = [
                    {"id": 2, "user": {"id": APP_ID, "type": "Bot"}, "body": notice["body"]}]
                r, dispatched, posted = self.write(holds={"5": hold})
                self.assertEqual((r.returncode, dispatched, posted), (0, [], []), "once")

    def test_a_pr_past_the_sweeps_resolves_waits_its_turn_and_says_so(self):
        self.comments["repos/o/r/issues/6/comments"] = []
        waiting = [{"pr": 6, "head": "c" * 40, "workflow": "factory-revise.yml", "conflicted": ["api/b.py"]}]
        r, dispatched, posted = self.write(waiting=waiting)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(dispatched), 1, "PR #5's resolve")
        notice = [p for p in posted if p["path"] == "repos/o/r/issues/6/comments"]
        self.assertEqual(len(notice), 1)
        self.assertEqual(markers.find(notice[0]["body"], "queued"), {"v": 1, "kind": "conflict", "pr": 6,
                                                                      "head": "c" * 40})
        self.assertIn("the conflict sweep starts two resolves at a time, the oldest PRs first, and this PR waits its "
                      "turn. The next sweep checks it again and resolves it when its turn comes, at the next merge into "
                      "`main`, when a factory stage next finishes, or its daily run.",
                      notice[0]["body"])

    def test_a_turn_notice_changes_no_resolve_state(self):
        # Only a notice: a resolve record posted after it (an escalation, between the check and a re-run of the writer)
        # stays the newest, so the head stays tried and the handler still offers its retry.
        self.comments["repos/o/r/issues/6/comments"] = []
        waiting = [{"pr": 6, "head": "c" * 40}]
        r, dispatched, posted = self.write(waiting=waiting)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        (notice,) = [p for p in posted if p["path"] == "repos/o/r/issues/6/comments"]
        self.assertIsNone(markers.find(notice["body"], "resolve"))
        self.comments["repos/o/r/issues/6/comments"] = [
            resolve_marker("c" * 40, "escalated"), {"id": 3, "user": {"id": APP_ID, "type": "Bot"}, "body": notice["body"]}]
        import open_work
        self.assertTrue(open_work.tried(self.comments["repos/o/r/issues/6/comments"], "c" * 40, APP_ID))
        # Said once per head.
        self.comments["repos/o/r/issues/6/comments"] = [{"id": 3, "user": {"id": APP_ID, "type": "Bot"},
                                                          "body": notice["body"]}]
        r, dispatched, posted = self.write(waiting=waiting)
        self.assertEqual([p for p in posted if p["path"] == "repos/o/r/issues/6/comments"], [])

    def test_a_default_branch_head_that_cant_be_read_says_so(self):
        # Neither moved nor the same: no notice this sweep, and the job fails, saying why.
        r, dispatched, posted = self.write(waiting=[{"pr": 6, "head": "c" * 40}], base_unread=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("the default branch's head couldn't be read", r.stdout)
        self.assertEqual([p for p in posted if p["path"] == "repos/o/r/issues/6/comments"], [])
        # With no PR waiting it isn't read: a sweep whose resolves went fine doesn't fail on it.
        r, dispatched, posted = self.write(base_unread=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(dispatched), 1)

    def test_no_turn_once_the_default_branch_moved(self):
        # A merge since the check may have cleared the conflict, and its own sweep checks the PR again.
        self.comments["repos/o/r/issues/6/comments"] = []
        r, dispatched, posted = self.write(waiting=[{"pr": 6, "head": "c" * 40}], base="f" * 40)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([p for p in posted if p["path"] == "repos/o/r/issues/6/comments"], [])

    def test_no_turn_for_a_head_tried_since(self):
        # A re-run of the writer after a resolve escalated that head: no sweep tries it again, so none is promised.
        self.comments["repos/o/r/issues/6/comments"] = [resolve_marker("c" * 40, "escalated")]
        r, dispatched, posted = self.write(waiting=[{"pr": 6, "head": "c" * 40}])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([p for p in posted if p["path"] == "repos/o/r/issues/6/comments"], [])

    def test_a_rerun_posts_no_hold_for_a_head_pushed_since(self):
        # The PR moved on (and a resolve may have tried its new head): a notice for the old head would be the newest
        # resolve record, which tried and the handler read.
        waiting = [{"pr": 6, "head": "c" * 40, "workflow": "factory-revise.yml", "conflicted": ["api/b.py"]}]
        self.comments["repos/o/r/issues/6/comments"] = []
        r, dispatched, posted = self.write(waiting=waiting, holds={"5": "busy"}, heads={5: "e" * 40, 6: "d" * 40})
        self.assertEqual((r.returncode, dispatched, posted), (0, [], []), r.stdout + r.stderr)

    def test_records_that_cant_be_read_start_nothing(self):
        del self.comments["repos/o/r/issues/5/comments"]
        r, dispatched, posted = self.write()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("PR #5's resolve records couldn't be read: not dispatching", r.stdout)
        self.assertEqual((dispatched, posted), ([], []))


class Workflow(unittest.TestCase):
    """factory-conflicts.yml, as rendered."""

    @classmethod
    def setUpClass(cls):
        import yaml
        cls.flow = yaml.safe_load((FACTORY.parent / "workflows" / "factory-conflicts.yml").read_text())
        cls.jobs = cls.flow["jobs"]

    def test_its_triggers_and_one_sweep_at_a_time(self):
        on = self.flow[True]
        self.assertEqual(on["push"], {"branches": ["main"]})
        self.assertIn("cron", on["schedule"][0])
        self.assertIn("pr", on["workflow_dispatch"]["inputs"])
        self.assertEqual(self.flow["concurrency"], {"group": "factory-conflicts"})

    def test_each_stage_that_writes_a_pr_starts_it_as_it_ends(self):
        # A PR's own last push conflicted, and nothing looked until the next merge (CD's live trials, 2026-12-23).
        import yaml
        for name in ("plan", "implement", "revise", "revise-doc"):
            with self.subTest(name):
                jobs = yaml.safe_load((FACTORY.parent / "workflows" / f"factory-{name}.yml").read_text())["jobs"]
                step = jobs["drain"]["steps"][-1]
                self.assertEqual(step["run"], 'gh workflow run factory-conflicts.yml --ref "$DEFAULT_BRANCH" -f finished_run="$RUN_ID"')
                self.assertIs(step["continue-on-error"], True)
        # GitHub sent no workflow_run event for a stage's end, since the workflow token starts each: the first version
        # of this never ran, and its tests passed.
        self.assertNotIn("workflow_run", self.flow[True])
        self.assertIn("finished_run", self.flow[True]["workflow_dispatch"]["inputs"])
        for job, step in (("check", 1), ("writer", -1)):
            self.assertEqual(self.jobs[job]["steps"][step]["env"]["FINISHED_RUN"], "${{ inputs.finished_run }}")

    def test_the_check_reads_and_runs_no_agent(self):
        check = self.jobs["check"]
        self.assertEqual(check["runs-on"], "ubuntu-latest")
        self.assertEqual(check["permissions"], {"contents": "read", "pull-requests": "read", "issues": "read",
                                                "actions": "read"})
        self.assertNotIn("environment", check)
        checkout = check["steps"][0]["with"]
        self.assertEqual((checkout["fetch-depth"], checkout["persist-credentials"]), (0, False))
        self.assertIn("open_work.py conflicts", check["steps"][1]["run"])

    def test_the_writer_dispatches_then_records_the_start(self):
        writer = self.jobs["writer"]
        self.assertEqual(writer["permissions"], {"actions": "write", "contents": "read", "pull-requests": "read",
                                                 "issues": "read"})
        run = writer["steps"][-1]["run"]
        # A re-run never dispatches a tried head again, and the holds are read again just before each dispatch.
        self.assertLess(run.index("resolve_notice.py tried"), run.index("revise_gate.sh resolve --check"))
        self.assertLess(run.index("revise_gate.sh resolve --check"), run.index("gh workflow run"))
        dispatch = run.index("gh workflow run \"$workflow\"")
        self.assertIn("-f requester=factory-conflicts -f resolve=true", run)
        self.assertLess(dispatch, run.index("resolve_notice.py started"))
        self.assertIn("resolve_notice.py held", run)

    def test_the_check_hands_the_writer_the_prs_that_wait_their_turn(self):
        run = self.jobs["check"]["steps"][1]["run"]
        # The PR and its head alone: a long list of paths could pass the environment's limit for FOUND.
        self.assertIn("waiting: [.waiting[] | {pr, head}]", run)
        self.assertIn("(.resolve | length) + (.held | length) + (.waiting | length) > 0", run)

    def test_the_turn_notice_counts_what_the_sweep_starts(self):
        import open_work
        import resolve_notice
        self.assertEqual(resolve_notice.TURNS, {2: "two", 3: "three"}[open_work.SWEEP_DISPATCHES])

    def test_its_title_is_no_stages(self):
        import stages
        self.assertIsNone(stages.match_title("factory-conflicts for PR 12"))
        self.assertIsNone(stages.match_title("factory-conflicts"))


if __name__ == "__main__":
    unittest.main()
