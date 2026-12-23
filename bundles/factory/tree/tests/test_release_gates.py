"""Release gates (z-sdlc process/factory.md, D4 rule 13): a gate with a **Release:** line, in a project whose
production follows a release branch. Its commit is pinned, CD's merge of its release PR is the deploy, and its
gate run (kind release) binds that PR and its merge. The other kinds' requests and digests don't change.
Run by CI: python -m unittest discover -s .github/factory/tests"""

import base64
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))
import gates  # noqa: E402
import markers  # noqa: E402
import implement_guard as guard  # noqa: E402
import render  # noqa: E402

CATALOG_TEXT = json.dumps({"release_gates": True, "operations": {
    "health": {"kind": "read", "summary": "Production's health", "timeout_s": 60, "outputs": {"status": "^(ok|down)$"}},
    "deploy": {"kind": "change", "summary": "Deploy a commit", "timeout_s": 600, "params": {"sha": "^[0-9a-f]{40}$"},
               "outputs": {"previous_sha": "^[0-9a-f]{40}$"}},
}})
CATALOG = gates.load_catalog(CATALOG_TEXT)
APP, REPO, PR, HEAD = 339877552, "o/r", 8, "a" * 40
MERGE = "d" * 40
PLAN_PATH = "docs/current_work/planning/d99_thing_plan.md"
PLAN = """# D99: Thing

### Phase 1: Code

Write it.

### Gate G1: Deploy it

**After:** Phase 1. **Changes production:** yes.

```gate-ops
{"steps": [{"id": "deploy", "op": "deploy", "with": {"sha": "${head}"}}],
 "rollback": [{"op": "deploy", "with": {"sha": "${steps.deploy.previous_sha}"}}]}
```

### Gate G2: Confirm by hand

**Runbook:**
- [ ] check the dashboard

### Phase 2: Release the API

Write the API.

### Gate G3: The API reaches production

**After:** Phase 2. **Changes production:** yes.
**Release:** the web app needs the new endpoint before Phase 3 builds on it

```gate-ops
{"steps": [{"op": "health"}]}
```

### Phase 3: Records

Write the result.
"""


def request(gate_id, release=None, plan=PLAN):
    return gates.build_request(repo=REPO, issue=7, pr=PR, plan=PLAN_PATH, plan_blob="b" * 40, plan_text=plan,
                               gate_id=gate_id, attempt=1, head=HEAD, catalog=CATALOG, gate_outputs={},
                               ops_digest="c" * 64, release=release)


def release_pr(**changes):
    pr = {"number": 41, "merged": True, "merge_commit_sha": MERGE, "user": {"id": APP},
          "base": {"ref": "release/production"},
          "head": {"ref": f"factory/release/{PR}-G3-{HEAD[:12]}", "sha": HEAD, "repo": {"full_name": REPO}}}
    for key, value in changes.items():
        if isinstance(value, dict):
            pr[key] = {**pr[key], **value}
        else:
            pr[key] = value
    return pr


def binding(pr=None):
    return gates.release_binding(pr or release_pr(), repo=REPO, app_id=APP, branch="release/production", pr=PR,
                                 gate_id="G3", head=HEAD)


class ReleaseGates(unittest.TestCase):
    def test_the_release_line_makes_a_release_gate(self):
        gs = gates.parse_gates(PLAN)
        self.assertEqual([g["release"] for g in gs],
                         [None, None, "the web app needs the new endpoint before Phase 3 builds on it"])
        self.assertEqual(gates.check_plan(PLAN, CATALOG), [])
        with self.assertRaisesRegex(gates.Invalid, "G3: more than one Release line"):
            gates.parse_gates(PLAN.replace("**Release:** the web", "**Release:** twice\n**Release:** the web"))
        # A Release line outside a gate section is no gate's.
        self.assertEqual([g["release"] for g in gates.parse_gates(PLAN.replace(
            "Write it.", "Write it.\n**Release:** not a gate"))][0], None)

    def test_a_release_gate_runs_only_read_steps_and_has_no_rollback(self):
        bad = PLAN.replace('{"steps": [{"op": "health"}]}',
                           '{"steps": [{"id": "deploy", "op": "deploy", "with": {"sha": "${head}"}}],\n'
                           ' "rollback": [{"op": "deploy", "with": {"sha": "${steps.deploy.previous_sha}"}}]}')
        errors = gates.check_plan(bad, CATALOG)
        self.assertIn("G3: a release gate has no rollback (its release is live from the merge; rolling back is CD's, "
                      "through the host)", errors)
        self.assertIn("G3.steps[1]: a release gate runs only read operations (deploy is change)", errors)
        # Without a block, it only checks production serves the release.
        bare = PLAN.replace('```gate-ops\n{"steps": [{"op": "health"}]}\n```\n', "")
        self.assertEqual(gates.check_plan(bare, CATALOG), [])
        self.assertEqual(request("G3", binding(), plan=bare)["steps"], [])

    def test_a_release_request_binds_its_release_pr_and_merge(self):
        req = request("G3", binding())
        self.assertEqual(req["kind"], "release")
        self.assertEqual(req["release"], {"branch": "release/production", "pr": 41, "merge": MERGE})
        self.assertEqual([s["op"] for s in req["steps"]], ["health"])
        self.assertEqual(req["rollback"], [])
        other = request("G3", {**binding(), "merge": "e" * 40})
        self.assertNotEqual(req["digest"], other["digest"])
        with self.assertRaisesRegex(gates.Invalid, "G3 is a release gate: its request needs its merged release PR"):
            request("G3")
        with self.assertRaisesRegex(gates.Invalid, "G1 isn't a release gate"):
            request("G1", binding())

    def test_the_other_kinds_keep_their_digests(self):
        # Computed with gates.py before release gates: these kinds' fields and digest formula are unchanged. (The
        # operations digest still hashes gates.py itself, so a host re-runs its setup to install the new copy.)
        self.assertEqual(request("G1")["digest"], "ae13698a91f35575f7b3a9b3c580baa1be7e9972c737ad74e0c191c74256c9bf")
        self.assertEqual(request("G2")["digest"], "656fb2ecb3be76e0a7cfd5174ffab01b686b0e54510ffec65fd524060a76008d")
        self.assertNotIn("release", request("G1"))

    def test_the_release_pr_must_be_the_pinned_one_merged(self):
        self.assertEqual(gates.pin_branch(PR, "G3", HEAD), f"factory/release/{PR}-G3-{HEAD[:12]}")
        for changes, why in [
                ({"head": {"ref": f"factory/release/{PR}-G2-{HEAD[:12]}"}}, "isn't from"),
                ({"head": {"sha": "f" * 40}}, "isn't from"),
                ({"head": {"repo": {"full_name": "fork/r"}}}, "isn't from"),
                ({"base": {"ref": "main"}}, "isn't the factory's into release/production"),
                ({"user": {"id": 1}}, "isn't the factory's into release/production"),
                ({"merged": False}, "isn't merged"),
                ({"merge_commit_sha": None}, "isn't merged")]:
            with self.subTest(changes=changes), self.assertRaisesRegex(gates.Invalid, why):
                binding(release_pr(**changes))
        with self.assertRaisesRegex(gates.Invalid, "not a release branch"):
            gates.release_binding(release_pr(), repo=REPO, app_id=APP, branch="release/../main", pr=PR, gate_id="G3",
                                  head=HEAD)

    def test_the_release_pr_lists_what_merging_deploys(self):
        def c(sha, subject, login):
            return {"sha": sha, "author": {"login": login}, "commit": {"message": subject + "\n\nbody"}}
        body = gates.render_release_pr(pr=PR, pr_title="Add `x` <img src=y>", gate_id="G3", gate_title="The API",
                                       why="the web app needs it", head=HEAD, branch="release/production",
                                       default_branch="main", own=[c("1" * 40, "One", "factory[bot]"),
                                                                   c("2" * 40, "Two", "a-writer")],
                                       others=[c("3" * 40, "Fix <b>it</b>", "someone")], total=3, complete=True,
                                       run_url="https://x/run")
        self.assertTrue(body.startswith("**Merging this deploys.**"))
        self.assertIn("Merging deploys 3 commits:", body)
        self.assertIn("**#8's own, not released yet (2):**", body)
        self.assertIn("- `222222222222` Two (a\\-writer)", body)  # agent-written text, escaped
        self.assertIn("**From `main`, which `release/production` doesn't have yet (1):**", body)
        self.assertNotIn("partial", body)
        partial = gates.render_release_pr(pr=PR, pr_title="t", gate_id="G3", gate_title="g", why="w", head=HEAD,
                                          branch="release/production", default_branch="main", own=[], others=[],
                                          total=300, complete=False, run_url="https://x/run")
        self.assertIn("Merging deploys 300 commits", partial)
        self.assertIn("the lists below are partial", partial)
        # Agent-written text is shown escaped, never rendered.
        self.assertIn("\\<img src\\=y\\>", body)
        self.assertIn("Fix \\<b\\>it", body)

    def test_a_list_github_cut_short_is_partial(self):
        own_c, mine = {"sha": "1" * 40}, {"sha": "1" * 40}
        full = gates.release_commits({"total_commits": 1, "commits": [own_c]}, {"total_commits": 1, "commits": [mine]})
        self.assertEqual((len(full[0]), full[2], full[3]), (1, 1, True))
        # GitHub's compare lists at most 250 commits: a total above the list is a partial list, either side.
        self.assertFalse(gates.release_commits({"total_commits": 300, "commits": [own_c]},
                                               {"total_commits": 1, "commits": [mine]})[3])
        self.assertFalse(gates.release_commits({"total_commits": 1, "commits": [own_c]},
                                               {"total_commits": 260, "commits": [mine]})[3])

    def test_the_tracker_and_request_say_how_a_release_gate_runs(self):
        state = {"tracker": None, "requests": [], "results": {}}
        tracker = gates.render_tracker({"plan": PLAN_PATH, "stopped_at": "G3"}, PLAN, state)
        self.assertIn("| G3 | The API reaches production | you merge its release PR, then the production runner checks |",
                      tracker)
        req = request("G3", binding())
        text = gates.render_request(req, "https://x/run", CATALOG, PLAN)
        self.assertIn("release PR #41 merged into `release/production`", text)
        self.assertIn("nothing rolls back, since the release is live", text)
        # A failed release gate: the release is live, and only reverting a revert brings it back.
        failed = {"unsigned": True, "digest": req["digest"], "status": "failed"}
        text = gates.render_result(failed, req, "https://x/run")
        self.assertIn("**The release is live:**", text)
        self.assertIn("record a `baseline`", text)
        self.assertIn("first revert the revert", text)
        self.assertNotIn("request changes", text)


class ReleaseGateCli(unittest.TestCase):
    """The commands factory-gate.yml runs, on the files it fetches."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = pathlib.Path(self.tmp.name)
        (d / "factory" / "production").mkdir(parents=True)
        (d / "factory" / "production" / "ops.json").write_text(CATALOG_TEXT)
        # The operations' digest covers gates.py and the broker.
        (d / "factory" / "gates.py").write_bytes((FACTORY / "gates.py").read_bytes())
        (d / "factory" / "production" / "factory_op.py").write_text("# a stand-in broker\n")
        tracker = gates.marker(gates.TRACKER, {"plan": PLAN_PATH, "stopped_at": "G3"})
        (d / "comments.ndjson").write_text(json.dumps({"id": 1, "created_at": "2026-11-05T00:00:00Z",
                                                       "user": {"id": APP, "type": "Bot"}, "body": tracker}) + "\n")
        import base64
        (d / "plan.json").write_text(json.dumps({"sha": "b" * 40, "content": base64.b64encode(PLAN.encode()).decode()}))
        (d / "pr.json").write_text(json.dumps({"number": PR, "state": "open", "title": "The thing", "user": {"id": APP}, "base": {"ref": "main"},
                                               "head": {"ref": "factory/7-impl", "sha": HEAD,
                                                        "repo": {"full_name": REPO}}}))
        (d / "release-pr.json").write_text(json.dumps(release_pr()))
        self.d = d

    def run_cli(self, cmd, *extra):
        d = self.d
        out = d / "out"
        code = gates.cli([cmd, "--repo", REPO, "--app-id", str(APP), "--factory-dir", str(d / "factory"),
                          "--pr-json", str(d / "pr.json"), "--comments", str(d / "comments.ndjson"),
                          "--plan-meta", str(d / "plan.json"), "--out", str(out), *extra])
        return code, out.read_text()

    def test_release_gate_names_the_pinned_branch(self):
        code, out = self.run_cli("release-gate")
        self.assertEqual(json.loads(out), {"gate": "G3", "pin": f"factory/release/{PR}-G3-{HEAD[:12]}"})

    def test_a_done_release_gate_opens_nothing(self):
        req = request("G3", binding())
        receipt = {"v": 1, "digest": req["digest"], "pr": PR, "gate": "G3", "kind": "release", "head": HEAD,
                   "status": "done", "steps": [], "rollback": []}
        lines = [json.loads(line) for line in (self.d / "comments.ndjson").read_text().splitlines()]
        for i, (name, payload) in enumerate([(gates.REQUEST, {"request": req, "run_url": "https://x/run"}),
                                             (gates.RESULT, {"receipt": receipt})], 2):
            lines.append({"id": i, "created_at": f"2026-11-05T00:0{i}:00Z", "user": {"id": APP, "type": "Bot"},
                          "body": gates.marker(name, payload)})
        (self.d / "comments.ndjson").write_text("".join(json.dumps(c) + "\n" for c in lines))
        with self.assertRaisesRegex(gates.Invalid, "G3 is already done"):
            self.run_cli("release-gate")

    def test_the_request_needs_the_merged_release_pr(self):
        with self.assertRaisesRegex(gates.Invalid, "needs its merged release PR"):
            self.run_cli("request")
        code, out = self.run_cli("request", "--release-branch", "release/production",
                                 "--release-pr", str(self.d / "release-pr.json"))
        req = json.loads(out)
        self.assertEqual((req["kind"], req["release"]["merge"]), ("release", MERGE))

    def test_release_pr_splits_the_pr_s_commits_from_the_rest(self):
        (self.d / "compare-release.json").write_text(json.dumps({"total_commits": 2, "commits": [
            {"sha": "1" * 40, "commit": {"message": "From main\n\nbody", "author": {"name": "Ann"}}},
            {"sha": "2" * 40, "author": {"login": "factory[bot]"}, "commit": {"message": "The PR's"}}]}))
        # The PR's own: 2, and 0 that an earlier release gate shipped (on the release branch already).
        (self.d / "compare-default.json").write_text(json.dumps({"total_commits": 2, "commits": [{"sha": "0" * 40},
                                                                                                {"sha": "2" * 40}]}))
        code, out = self.run_cli("release-pr", "--release-branch", "release/production", "--default-branch", "main",
                                 "--compare-release", str(self.d / "compare-release.json"),
                                 "--compare-default", str(self.d / "compare-default.json"), "--run-url", "https://x/run")
        self.assertIn("Merging deploys 2 commits", out)
        self.assertIn("- `222222222222` The PR\\'s (factory\\[bot\\])", out)
        self.assertIn("**From `main`, which `release/production` doesn't have yet (1):**\n\n- `111111111111` From main (Ann)", out)
        self.assertNotIn("000000000000", out)


# A stand-in for gh: GET requests read the fixture (applying --jq with jq), writes are logged with their token.
FAKE_GH = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, subprocess, sys
    args = sys.argv[1:]
    log = open(os.environ["FAKE_GH_LOG"], "a")
    if args[0] in ("pr", "workflow"):
        log.write(json.dumps({"call": args, "token": os.environ.get("GH_TOKEN")}) + "\\n")
        if args[:2] == ["pr", "create"]:
            if os.environ.get("FAKE_GH_CREATE_FAIL"):
                print("GraphQL: A pull request already exists (createPullRequest)", file=sys.stderr)
                sys.exit(1)
            print("https://github.com/o/r/pull/77")
        sys.exit(0)
    method, path, jq, fields, i = "GET", None, None, {}, 1
    while i < len(args):
        a = args[i]
        if a == "-X":
            method = args[i + 1]; i += 2
        elif a == "--jq":
            jq = args[i + 1]; i += 2
        elif a in ("-f", "-F"):
            k, _, v = args[i + 1].partition("="); fields[k] = v; i += 2
            method = "POST" if method == "GET" else method
        elif a == "--paginate":
            i += 1
        else:
            path = a; i += 1
    if method != "GET":
        log.write(json.dumps({"method": method, "path": path, "fields": fields, "token": os.environ.get("GH_TOKEN")}) + "\\n")
        if path == os.environ.get("FAKE_GH_REFUSE") or (
                os.environ.get("FAKE_GH_REFUSE_BODY") and os.environ["FAKE_GH_REFUSE_BODY"] in fields.get("body", "")):
            print("gh: Reference already exists (HTTP 422)", file=sys.stderr)
            sys.exit(1)
        if path.endswith("/git/refs") and fields.get("ref", "").startswith("refs/heads/"):
            data = json.load(open(os.environ["FAKE_GH_FIXTURE"]))
            data[path[: -len("refs")] + "ref/heads/" + fields["ref"][len("refs/heads/"):]] = {"object": {"sha": fields["sha"]}}
            json.dump(data, open(os.environ["FAKE_GH_FIXTURE"], "w"))
        print("{}")
        sys.exit(0)
    data = json.load(open(os.environ["FAKE_GH_FIXTURE"]))
    if path not in data:
        print(f"gh: Not Found (HTTP 404) {path}", file=sys.stderr)
        sys.exit(1)
    body = json.dumps(data[path])
    if jq is None:
        print(body)
    else:
        sys.stdout.write(subprocess.run(["jq", "-c", "-r", jq], input=body, capture_output=True, text=True,
                                        check=True).stdout)
""")


class FakeGhCase(unittest.TestCase):
    """A project with a release branch and a production tier, its PR stopped at release gate G3, and a fake gh."""

    PIN = f"factory/release/{PR}-G3-{HEAD[:12]}"
    LIST = f"repos/{REPO}/pulls?state=all&base=release/production&head=o:{PIN}&per_page=100"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = self.root = pathlib.Path(self.tmp.name)
        factory = root / ".github" / "factory"
        shutil.copytree(FACTORY, factory, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        (factory / "production").mkdir(exist_ok=True)
        (factory / "production" / "ops.json").write_text(CATALOG_TEXT)
        (factory / "production" / "factory_op.py").write_text("# a stand-in broker\n")
        values = render.settings(factory)
        values.setdefault("release", {})["branch"] = "release/production"  # optional: a project may not have one
        values["app"]["user_id"] = APP
        (factory / "factory.json").write_text(json.dumps(values))
        import yaml
        workflow = yaml.safe_load(render.render((FACTORY / "templates" / "factory-gate.yml").read_text(), values))
        steps = workflow["jobs"]["prepare"]["steps"]
        self.steps = {name: next(st for st in steps if st.get("name", "").startswith(name))
                      for name in ("Find a release gate", "Pin the release gate", "Build the request", "Show the request",
                                   "Say which waiting gate run")}
        self.assertEqual(self.steps["Build the request"]["env"]["RELEASE_BRANCH"], "release/production")
        for name, st in self.steps.items():
            (root / f"{name.split()[0].lower()}.sh").write_text(st["run"])
        self.runner_temp = root / "runner-temp"
        self.runner_temp.mkdir()
        bin_dir = root / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(FAKE_GH)
        (bin_dir / "gh").chmod(0o755)
        self.log, self.fixture = root / "gh.log", root / "fixture.json"
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_GH_LOG": str(self.log),
                    "FAKE_GH_FIXTURE": str(self.fixture), "PR": str(PR), "APP_ID": str(APP), "RUN_URL": "https://x/run",
                    "GH_REPO": REPO, "GH_TOKEN": "read-token", "APP_TOKEN": "app-token",
                    "RELEASE_BRANCH": "release/production", "REQUESTER": "", "STOPPED_HEAD": HEAD,
                    "DEFAULT_BRANCH": "main", "GITHUB_STEP_SUMMARY": str(root / "summary"),
                    "GITHUB_RUN_ID": "1000", "GITHUB_SERVER_URL": "https://github.com"}
        tracker = gates.marker(gates.TRACKER, {"plan": PLAN_PATH, "stopped_at": "G3"})
        self.data = {
            f"repos/{REPO}/pulls/{PR}": {"number": PR, "state": "open", "title": "The thing", "user": {"id": APP}, "base": {"ref": "main"},
                                         "head": {"ref": "factory/7-impl", "sha": HEAD, "repo": {"full_name": REPO}}},
            f"repos/{REPO}/issues/{PR}/comments": [{"id": 1, "created_at": "2026-11-05T00:00:00Z",
                                                    "user": {"id": APP, "type": "Bot"}, "body": tracker}],
            f"repos/{REPO}/contents/{PLAN_PATH}?ref=main": {"sha": "b" * 40,
                                                           "content": base64.b64encode(PLAN.encode()).decode()},
            self.LIST: [],
            f"repos/{REPO}/pulls?state=open&base=release/production&per_page=100": [],
            f"repos/{REPO}/compare/release/production...{HEAD}": {"total_commits": 1, "commits": [
                {"sha": HEAD, "commit": {"message": "The work"}}]},
            f"repos/{REPO}/compare/main...{HEAD}": {"commits": [{"sha": HEAD}]},
            # The pinned branches' ruleset (factory/release/**), as GitHub lists the rules covering one.
            f"repos/{REPO}/rules/branches/{self.PIN}": [{"type": "update"}, {"type": "non_fast_forward"},
                                                         {"type": "deletion"}],
        }
        for status in ("waiting", "queued", "in_progress", "pending", "requested"):
            self.data[f"repos/{REPO}/actions/workflows/factory-gate.yml/runs?status={status}&per_page=100"] = {
                "workflow_runs": []}

    def run_step(self, whole=False):
        """The job's three steps in order, as Actions runs them: the pin step only for a release gate, and only it
        with the contents token."""
        self.log.write_text("")
        self.fixture.write_text(json.dumps(self.data))
        (self.runner_temp / "pin-result.txt").unlink(missing_ok=True)
        output = self.root / "github-output"
        output.write_text("")
        env = {**self.env, "GITHUB_OUTPUT": str(output), "RUNNER_TEMP": str(self.runner_temp)}
        def run(script, **more):
            return subprocess.run(["bash", "-e", "-o", "pipefail", str(self.root / script)], cwd=self.root,
                                  env={**env, **more}, capture_output=True, text=True)
        calls = lambda: [json.loads(line) for line in self.log.read_text().splitlines()]
        r = run("find.sh")
        if r.returncode:
            return r.returncode, calls(), r.stderr
        self.outputs = dict(line.split("=", 1) for line in output.read_text().splitlines() if "=" in line)
        if self.outputs.get("pin"):
            r = run("pin.sh", PIN_TOKEN="pin-token", PIN=self.outputs["pin"], PIN_HEAD=self.outputs["head"])
            if r.returncode:
                return r.returncode, calls(), r.stderr
        r = run("build.sh", PINNED=self.outputs.get("pin", ""))
        self.outputs = dict(line.split("=", 1) for line in output.read_text().splitlines() if "=" in line)
        if whole:
            # The job's last steps, as Actions runs them: the request shown and the tracker updated when it asked, then
            # the replacement notice whatever happened (always()), told whether the request was shown.
            shown = None
            if self.outputs.get("digest"):
                shown = run("show.sh", GH_TOKEN="app-token", READ_TOKEN="read-token", GATE=self.outputs["gate"],
                            ATTEMPT=self.outputs["attempt"], DIGEST=self.outputs["digest"])
            said = run("say.sh", GH_TOKEN="app-token", READ_TOKEN="read-token",
                       ASKED="true" if shown is not None and shown.returncode == 0 else "false")
            self.assertEqual(said.returncode, 0, said.stderr)
            self.last_step_out = said.stdout + said.stderr
        return r.returncode, calls(), r.stderr

    def said(self, calls):
        return " ".join(c["fields"].get("body", "") for c in calls if c.get("path", "").endswith("/comments"))



@unittest.skipUnless(shutil.which("jq"), "needs jq")
class ReleaseGateRequest(FakeGhCase):
    """factory-gate.yml's prepare steps, rendered for a release branch and run against a fake gh."""

    def test_the_first_stop_pins_the_commit_and_opens_the_release_pr(self):
        code, calls, err = self.run_step()
        self.assertEqual(code, 0, err)
        pins = [c for c in calls if c.get("path") == f"repos/{REPO}/git/refs"]
        self.assertEqual(pins, [{"method": "POST", "path": f"repos/{REPO}/git/refs", "token": "pin-token",
                                 "fields": {"ref": f"refs/heads/{self.PIN}", "sha": HEAD}}])
        create = [c for c in calls if c.get("call", [""])[:2] == ["pr", "create"]]
        self.assertEqual(len(create), 1)
        self.assertEqual(create[0]["token"], "app-token")
        self.assertIn("--head", create[0]["call"])
        self.assertEqual(create[0]["call"][create[0]["call"].index("--head") + 1], self.PIN)
        self.assertEqual(create[0]["call"][create[0]["call"].index("--base") + 1], "release/production")
        self.assertIn("G3 deploys when you merge", self.said(calls))
        self.assertNotIn("digest", self.outputs)  # nothing to approve until CD merges it

    def test_ops_and_cd_gates_are_asked_for_as_before(self):
        # The step every production project runs: a gate without a Release line pins nothing, opens nothing, and
        # asks for approval, with or without a release branch.
        comments = f"repos/{REPO}/issues/{PR}/comments"
        for gate_id, kind in (("G1", "ops"), ("G2", "cd")):
            for release_branch in ("release/production", ""):
                with self.subTest(gate=gate_id, release_branch=release_branch):
                    self.env["RELEASE_BRANCH"] = release_branch
                    self.data[comments] = [{"id": 1, "created_at": "2026-11-05T00:00:00Z", "user": {"id": APP, "type": "Bot"},
                                            "body": gates.marker(gates.TRACKER, {"v": 1, "issue": 7, "plan": PLAN_PATH,
                                                                                 "stopped_at": gate_id})}]
                    code, calls, err = self.run_step()
                    self.assertEqual(code, 0, err)
                    self.assertEqual((self.outputs["gate"], self.outputs["kind"]), (gate_id, kind))
                    self.assertFalse([c for c in calls if c.get("path") == f"repos/{REPO}/git/refs"
                                      or c.get("call", [""])[:2] in (["pr", "create"], ["pr", "close"])])
                    request = json.loads((self.root / "request.json").read_text())
                    self.assertEqual(request["kind"], kind)
                    self.assertNotIn("release", request)
                    self.assertEqual(self.outputs.get("pin"), "")  # so no contents token is minted
                    self.assertFalse([c for c in calls if c.get("token") == "pin-token"])

    def test_a_waiting_run_is_found_by_its_request_on_the_pr(self):
        # Other runs' requests are read from their comments, which name their runs: the same request asked again
        # while its run waits asks for nothing; a waiting run on an older one is cancelled; this run itself, re-run
        # after it had asked, is never in the way.
        comments = f"repos/{REPO}/issues/{PR}/comments"
        tracker = {"id": 1, "created_at": "2026-11-05T00:00:00Z", "user": {"id": APP, "type": "Bot"},
                   "body": gates.marker(gates.TRACKER, {"v": 1, "issue": 7, "plan": PLAN_PATH, "stopped_at": "G1"})}
        self.data[comments] = [tracker]
        code, calls, err = self.run_step()
        self.assertEqual(code, 0, err)
        first = json.loads(self.outputs["request"])

        def asked(run, digest, attempt=1):
            return {"id": run, "created_at": f"2026-11-05T00:0{run % 10}:00Z", "user": {"id": APP, "type": "Bot"},
                    "body": gates.marker(gates.REQUEST, {"request": {"gate": "G1", "attempt": attempt, "kind": "ops",
                                                                     "digest": digest},
                                                         "run_url": f"https://github.com/{REPO}/actions/runs/{run}"})}
        runs = f"repos/{REPO}/actions/workflows/factory-gate.yml/runs?status=%s&per_page=100"
        self.data[runs % "waiting"] = {"workflow_runs": [{"id": 901, "status": "waiting", "display_title": f"factory-gate #{PR}"}]}
        self.data[runs % "in_progress"] = {"workflow_runs": [{"id": 1000, "status": "in_progress",
                                                              "display_title": f"factory-gate #{PR}"}]}
        self.data[comments] = [tracker, asked(901, first["digest"]), asked(1000, "f" * 64)]
        code, calls, err = self.run_step()
        self.assertEqual(code, 0, err)
        self.assertIn("Gate G1 already has a run waiting for your approval: [run 901]", self.said(calls))
        self.assertNotIn("digest", self.outputs)
        self.assertFalse([c for c in calls if c.get("path", "").endswith("/cancel")])
        # The waiting run asked for something that has changed since: it goes, and this run asks for attempt 2.
        self.data[comments] = [tracker, asked(901, "0" * 64), asked(1000, "f" * 64)]
        code, calls, err = self.run_step()
        self.assertEqual(code, 0, err)
        self.assertEqual([c["path"] for c in calls if c.get("path", "").endswith("/cancel")],
                         [f"repos/{REPO}/actions/runs/901/cancel"])
        self.assertEqual(json.loads(self.outputs["request"])["attempt"], 2)

    def replacement(self):
        """A PR stopped at G1, whose earlier request's run (901) waits for CD's approval, asking for something that
        has changed since; this run is 1000. Returns asked() for more runs' requests."""
        comments = f"repos/{REPO}/issues/{PR}/comments"
        self.tracker = {"id": 1, "created_at": "2026-11-05T00:00:00Z", "user": {"id": APP, "type": "Bot"},
                        "body": gates.marker(gates.TRACKER, {"v": 1, "issue": 7, "plan": PLAN_PATH, "stopped_at": "G1"})}
        self.data[comments] = [self.tracker]
        self.data[f"repos/{REPO}/issues/comments/1"] = {}
        code, calls, err = self.run_step()
        self.assertEqual(code, 0, err)
        self.first = json.loads(self.outputs["request"])
        # No other run: the request's attempt is what execute hands the broker.
        self.assertEqual(self.outputs["attempt"], str(self.first["attempt"]))

        def asked(run, digest):
            return {"id": run, "created_at": f"2026-11-05T00:0{run % 10}:00Z", "user": {"id": APP, "type": "Bot"},
                    "body": gates.marker(gates.REQUEST, {"request": {"gate": "G1", "attempt": 1, "kind": "ops",
                                                                     "digest": digest},
                                                         "run_url": f"https://github.com/{REPO}/actions/runs/{run}"})}
        self.runs = f"repos/{REPO}/actions/workflows/factory-gate.yml/runs?status=%s&per_page=100"
        self.data[self.runs % "waiting"] = {"workflow_runs": [{"id": 901, "status": "waiting",
                                                               "display_title": f"factory-gate #{PR}"}]}
        self.data[comments] = [self.tracker, asked(901, "0" * 64)]
        # GitHub shows each cancelled run as completed by the time the notice is said.
        for run in (901, 902, 903):
            self.data[f"repos/{REPO}/actions/runs/{run}/attempts/1"] = {"status": "completed", "conclusion": "cancelled"}
        return asked

    def replaced(self, calls):
        return [c["fields"]["body"] for c in calls if c.get("path", "").endswith("/comments")
                and "**Replaced:**" in c["fields"].get("body", "")]

    def test_a_replaced_run_is_said_once_this_run_has_asked(self):
        # Nothing waits in silence (CD, 2026-12-15): the PR hears which run was cancelled, why, and which takes its
        # place, once (the cancelled run waits no more), as a notice the reply ledger's history cutoff passes over.
        self.replacement()
        code, calls, err = self.run_step(whole=True)
        self.assertEqual(code, 0, err)
        self.assertEqual([c["path"] for c in calls if c.get("path", "").endswith("/cancel")],
                         [f"repos/{REPO}/actions/runs/901/cancel"])
        # The request's identity, as execute hands it to the broker: never the listed run's attempt.
        request = json.loads(self.outputs["request"])
        self.assertEqual((self.outputs["gate"], self.outputs["attempt"], self.outputs["kind"], self.outputs["digest"]),
                         (request["gate"], str(request["attempt"]), request["kind"], request["digest"]))
        self.assertEqual(self.outputs["attempt"], "2")
        (notice,) = self.replaced(calls)
        self.assertEqual(markers.find(notice, "queued"), {"v": 1, "kind": "replaced", "run": 901, "attempt": 1, "by": 1000})
        self.assertIn(f"**Replaced:** the [gate run](https://github.com/{REPO}/actions/runs/901/attempts/1) that waited for your "
                      f"approval is cancelled, so approving it does nothing: the factory asked for this gate again at "
                      f"the PR's head now. [This run](https://x/run) asks for the gate instead: approve it when you want "
                      f"the gate to run.", notice)
        import reply_state
        self.assertTrue(reply_state.only_a_wait({"body": notice}))
        # Said after this run's request is on the PR, never before.
        posts = [c["fields"].get("body", "") for c in calls if c.get("path", "").endswith(f"issues/{PR}/comments")]
        self.assertLess(posts.index("@request-comment.md"), posts.index(notice))
        # CD asking again (factory:gate-retry, or a reply's carry-on): said as that.
        self.env.update(REQUESTER="cd", REQUESTER_IS_CD="yes", STOPPED_HEAD="")
        code, calls, err = self.run_step(whole=True)
        self.assertEqual(code, 0, err)
        self.assertIn("approving it does nothing: you asked for this gate again. [This run](https://x/run) asks for "
                      "the gate instead", self.said(calls))

    def test_a_cancel_still_under_way_is_said_as_that(self):
        # GitHub accepted the cancel but hasn't finished it when the notice is said: never "approving it does nothing".
        self.replacement()
        self.data[f"repos/{REPO}/actions/runs/901/attempts/1"] = {"status": "waiting"}
        code, calls, err = self.run_step(whole=True)
        self.assertEqual(code, 0, err)
        (notice,) = self.replaced(calls)
        self.assertIn("that waited for your approval is being cancelled: don't approve it: the factory asked", notice)
        self.assertNotIn("does nothing", notice)
        # Approved after the last read, it finished before the cancel took: said as what it was, never as cancelled.
        self.data[f"repos/{REPO}/actions/runs/901/attempts/1"] = {"status": "completed", "conclusion": "success"}
        code, calls, err = self.run_step(whole=True)
        self.assertEqual(code, 0, err)
        (notice,) = self.replaced(calls)
        self.assertIn("that waited for your approval ended (success) before the cancel took: its page has its result",
                      notice)
        self.assertNotIn("is cancelled", notice)
        # Unreadable: only that the cancel was asked for.
        del self.data[f"repos/{REPO}/actions/runs/901/attempts/1"]
        code, calls, err = self.run_step(whole=True)
        self.assertEqual(code, 0, err)
        (notice,) = self.replaced(calls)
        self.assertIn("was asked to cancel, and how it ended couldn't be read: don't approve it (its page shows how it "
                      "ended)", notice)

    def test_the_notice_names_the_attempt_it_cancelled(self):
        # A re-run keeps the run's ID: the attempt cancelled (2 here) is the one read and linked, never a later one.
        self.replacement()
        self.data[self.runs % "waiting"]["workflow_runs"][0]["run_attempt"] = 2
        self.data[f"repos/{REPO}/actions/runs/901/attempts/2"] = {"status": "completed", "conclusion": "cancelled"}
        self.data[f"repos/{REPO}/actions/runs/901/attempts/1"] = {"status": "completed", "conclusion": "failure"}
        code, calls, err = self.run_step(whole=True)
        self.assertEqual(code, 0, err)
        (notice,) = self.replaced(calls)
        self.assertIn(f"[gate run](https://github.com/{REPO}/actions/runs/901/attempts/2) that waited for your approval "
                      f"is cancelled", notice)

    def test_a_failed_second_cancel_still_says_the_first(self):
        # Two stale runs, and GitHub refuses the second cancel: the step fails, and the first cancellation is said,
        # with no run to approve.
        asked = self.replacement()
        self.data[self.runs % "waiting"]["workflow_runs"].append({"id": 903, "status": "waiting",
                                                                  "display_title": f"factory-gate #{PR}"})
        self.data[f"repos/{REPO}/issues/{PR}/comments"].append(asked(903, "1" * 64))
        self.env["FAKE_GH_REFUSE"] = f"repos/{REPO}/actions/runs/903/cancel"
        code, calls, err = self.run_step(whole=True)
        self.assertEqual(code, 1)
        (notice,) = self.replaced(calls)
        self.assertIn("actions/runs/901/attempts/1) that waited for your approval is cancelled", notice)
        # What this job knows: this run isn't the replacement. Not that nothing waits: 903 may still.
        self.assertIn("[This run](https://x/run) doesn't take its place: it stopped before its gate could run (its page "
                      "says why). Add `factory:gate-retry` to ask for the gate again.", notice)
        self.assertNotIn("No gate run waits", notice)

    def test_a_request_that_fails_to_show_says_no_run_waits(self):
        # The cancel went through, but the tracker couldn't be updated: execute won't run, so nothing waits.
        self.replacement()
        self.env["FAKE_GH_REFUSE"] = f"repos/{REPO}/issues/comments/1"
        code, calls, err = self.run_step(whole=True)
        self.assertEqual(code, 0, err)  # the request step's own exit; the show step failed after it
        (notice,) = self.replaced(calls)
        self.assertIn("[This run](https://x/run) doesn't take its place", notice)
        self.assertNotIn("asks for the gate instead", notice)

    def test_a_run_approved_mid_read_is_never_cancelled(self):
        # The status reads are separate: CD approved 901 between the waiting read and the in-progress one, so it's in
        # both. Its last read status holds: it runs, and nothing is cancelled or named as a replacement.
        self.replacement()
        self.data[self.runs % "in_progress"] = {"workflow_runs": [{"id": 901, "status": "in_progress",
                                                                   "display_title": f"factory-gate #{PR}"}]}
        code, calls, err = self.run_step(whole=True)
        self.assertEqual(code, 0, err)
        self.assertFalse([c for c in calls if c.get("path", "").endswith("/cancel")])
        self.assertEqual(self.replaced(calls), [])
        self.assertIn("A gate run is in progress ([run 901]", self.said(calls))

    def test_a_waiting_run_after_one_approved_mid_read_is_still_met(self):
        # 901 approved mid-read (waiting, then in progress) and 903 still waiting on a stale request: the waiting ones
        # come first, as the reads always met them, so 903 is cancelled before 901's run is met; and 901 is never.
        asked = self.replacement()
        self.data[self.runs % "waiting"]["workflow_runs"].append({"id": 903, "status": "waiting",
                                                                  "display_title": f"factory-gate #{PR}"})
        self.data[self.runs % "in_progress"] = {"workflow_runs": [{"id": 901, "status": "in_progress",
                                                                   "display_title": f"factory-gate #{PR}"}]}
        self.data[f"repos/{REPO}/issues/{PR}/comments"].append(asked(903, "1" * 64))
        code, calls, err = self.run_step(whole=True)
        self.assertEqual(code, 0, err)
        self.assertEqual([c["path"] for c in calls if c.get("path", "").endswith("/cancel")],
                         [f"repos/{REPO}/actions/runs/903/cancel"])
        (notice,) = self.replaced(calls)
        self.assertIn(f"[Run 901](https://github.com/{REPO}/actions/runs/901) is already under way: wait for its result",
                      notice)

    def test_the_run_that_stays_is_said_once(self):
        # A stale run, then one waiting on this same request: the stale one goes, and the one notice names the run
        # that stays, never this one, which asks for nothing; no second line about the same run.
        asked = self.replacement()
        self.data[self.runs % "waiting"]["workflow_runs"].append({"id": 902, "status": "waiting",
                                                                  "display_title": f"factory-gate #{PR}"})
        self.data[f"repos/{REPO}/issues/{PR}/comments"].append(asked(902, self.first["digest"]))
        code, calls, err = self.run_step(whole=True)
        self.assertEqual(code, 0, err)
        self.assertNotIn("digest", self.outputs)
        (notice,) = self.replaced(calls)
        self.assertIn(f"is cancelled, so approving it does nothing: the factory asked for this gate again at the PR's "
                      f"head now. [Run 902](https://github.com/{REPO}/actions/runs/902) waits for your approval of the "
                      f"same request: approve it when you want the gate to run.", notice)
        self.assertEqual([b for b in [c["fields"].get("body", "") for c in calls if c.get("path", "").endswith("/comments")]
                          if "runs/902" in b], [notice])

    def test_a_refused_notice_never_stops_the_request(self):
        # GitHub refuses the notice alone: the request is shown, the notice was tried, and its step ends well (run_step
        # holds the last step to exit 0), with a warning.
        self.replacement()
        self.env["FAKE_GH_REFUSE_BODY"] = "**Replaced:**"
        code, calls, err = self.run_step(whole=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(self.outputs["request"])["attempt"], 2)
        bodies = [c["fields"].get("body", "") for c in calls if c.get("path", "").endswith(f"issues/{PR}/comments")]
        self.assertIn("@request-comment.md", bodies)
        self.assertEqual(len([b for b in bodies if "**Replaced:**" in b]), 1)
        self.assertIn("::warning::gate run 901 was asked to cancel, but saying so on PR", self.last_step_out)

    def test_the_merge_is_the_reason_only_for_the_release_pr_the_request_binds(self):
        # A release gate's request binds the release PR whose merge it checks (#41). Its merge is why a waiting run went
        # only when this run is the one that merge asked for (released=41): a dispatch naming another PR, or none,
        # isn't told the merge was the reason.
        self.data[f"repos/{REPO}/git/ref/heads/{self.PIN}"] = {"object": {"sha": HEAD}}
        self.data[self.LIST] = [{"number": 41, "state": "closed", "merged_at": "2026-11-05T00:00:00Z",
                                 "user": {"id": APP}, "head": {"sha": HEAD, "repo": {"full_name": REPO}}}]
        self.data[f"repos/{REPO}/pulls/41"] = release_pr()
        stale = {"id": 2, "created_at": "2026-11-05T00:01:00Z", "user": {"id": APP, "type": "Bot"},
                 "body": gates.marker(gates.REQUEST, {"request": {"gate": "G3", "attempt": 1, "kind": "release",
                                                                  "digest": "0" * 64},
                                                      "run_url": f"https://github.com/{REPO}/actions/runs/901"})}
        self.data[f"repos/{REPO}/issues/{PR}/comments"].append(stale)
        self.data[f"repos/{REPO}/actions/workflows/factory-gate.yml/runs?status=waiting&per_page=100"] = {
            "workflow_runs": [{"id": 901, "status": "waiting", "display_title": f"factory-gate #{PR}"}]}
        self.data[f"repos/{REPO}/actions/runs/901/attempts/1"] = {"status": "completed", "conclusion": "cancelled"}
        for released, why in (("41", "release PR #41 merged"), ("40", "the factory asked for this gate again"),
                              ("", "the factory asked for this gate again")):
            with self.subTest(released=released):
                self.env["RELEASED"] = released
                code, calls, err = self.run_step(whole=True)
                self.assertEqual(code, 0, err)
                (notice,) = self.replaced(calls)
                self.assertIn(f"approving it does nothing: {why}", notice)

    def test_the_notice_step_reads_the_outcome_where_actions_allows(self):
        # Status functions (cancelled(), always()) are for an `if` alone: in a step's env Actions rejects the
        # workflow, and no gate starts. The job's status says whether it was cancelled.
        say = self.steps["Say which waiting gate run"]
        self.assertEqual(say["if"], "always() && steps.halt.outputs.held != 'true'")
        for value in say["env"].values():
            self.assertNotRegex(str(value), r"\b(cancelled|always|failure|success)\(\)")
        self.assertEqual(say["env"]["ASKED"], "${{ steps.show.outcome == 'success' && job.status != 'cancelled' }}")

    def report(self, run_id, approvals, request, replaced_by=None, attempt=1, executed=None):
        """factory-gate.yml's report step, as run `run_id` runs it once execute has ended with no receipt: its own
        prepare's request and the run's deployment reviews. replaced_by: the run whose replacement notice names this
        one's attempt 1, on the PR; attempt: the report's; executed: execute's (by default the report's)."""
        executed = executed or attempt
        import yaml
        values = render.settings(self.root / ".github" / "factory")
        steps = yaml.safe_load(render.render((FACTORY / "templates" / "factory-gate.yml").read_text(),
                                             values))["jobs"]["report"]["steps"]
        script = next(st for st in steps if st.get("name") == "Check the result, post it, and continue")["run"]
        (self.root / "report.sh").write_text(script)
        self.data[f"repos/{REPO}/actions/runs/{run_id}/approvals"] = approvals
        comments = self.data[f"repos/{REPO}/issues/{PR}/comments"]
        self.data[f"repos/{REPO}/issues/{PR}/comments"] = [c for c in comments if c.get("id") != 77] + ([{
            "id": 77, "created_at": "2026-11-05T00:09:30Z", "user": {"id": APP, "type": "Bot"},
            "body": markers.marker("queued", {"v": 1, "kind": "replaced", "run": run_id, "attempt": 1, "by": replaced_by})
            + "\n**Replaced:** ..."}] if replaced_by else [])
        # The attempts execute ran in (a re-run of report alone is a later attempt of the run).
        self.data[f"repos/{REPO}/actions/runs/{run_id}/jobs?filter=all&per_page=100"] = {"jobs": [
            {"name": "prepare", "run_attempt": 1}, {"name": "execute", "run_attempt": executed},
            {"name": "report", "run_attempt": attempt}]}
        # As wait_notice.py reads them (this fake gh keeps a path's query).
        self.data[f"repos/{REPO}/issues/{PR}/comments?per_page=100"] = self.data[f"repos/{REPO}/issues/{PR}/comments"]
        self.fixture.write_text(json.dumps(self.data))
        self.log.write_text("")
        (self.root / "result.md").unlink(missing_ok=True)
        env = {**self.env, "GITHUB_RUN_ID": str(run_id), "RUN_URL": f"https://github.com/{REPO}/actions/runs/{run_id}",
               "GH_TOKEN": "read-token", "REQUEST": json.dumps(request), "GATE": "G1", "RECEIPT": "",
               "GITHUB_OUTPUT": str(self.root / "report-output"), "RUNNER_TEMP": str(self.runner_temp),
               "REPLACED_WAIT": "0", "GITHUB_RUN_ATTEMPT": str(attempt)}
        r = subprocess.run(["bash", "-e", "-o", "pipefail", str(self.root / "report.sh")], cwd=self.root, env=env,
                           capture_output=True, text=True)
        return r, [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_a_run_replaced_before_any_approval_reports_nothing(self):
        # Live in scratch trial #319: the stale run (901) a newer request's prepare cancelled ran its always() report,
        # which posted "error: re-run this run's failed jobs and approve again" right after the replacement notice.
        # Never reviewed in production, and named by the replacing run's notice, it posts nothing and leaves the tracker
        # to the run that replaced it.
        self.replacement()
        code, calls, err = self.run_step()
        self.assertEqual(code, 0, err)
        newest = json.loads(self.outputs["request"])
        stale = {**newest, "attempt": 1, "digest": "0" * 64}
        production = render.settings(self.root / ".github" / "factory")["environments"]["production"]
        writer = render.settings(self.root / ".github" / "factory")["environments"]["writer"]
        r, calls = self.report(901, [], stale, replaced_by=1000)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([c for c in calls if c.get("method") in ("POST", "PATCH")], [])
        self.assertIn("replaced by run 1000 before any approval", (self.root / "summary").read_text())
        # A review in another environment (the writer's) isn't the gate's approval: still replaced.
        reviewed = lambda env: [{"state": "approved", "environments": [{"name": env}], "user": {"login": "cd"}}]
        r, calls = self.report(901, reviewed(writer), stale, replaced_by=1000)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([c for c in calls if c.get("method") in ("POST", "PATCH")], [])
        # Approved in production before the cancel: something may have run, so it reports its own result.
        r, calls = self.report(901, reviewed(production), stale, replaced_by=1000)
        self.assertIn("@result.md", [c["fields"].get("body", "") for c in calls if c.get("method") == "POST"],
                      r.stdout + r.stderr)
        self.assertIn('"digest":"' + "0" * 64 + '"', (self.root / "result.md").read_text())
        # The report alone re-run (attempt 2, execute's still attempt 1): the notice names execute's attempt.
        r, calls = self.report(901, [], stale, replaced_by=1000, attempt=2, executed=1)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([c for c in calls if c.get("method") in ("POST", "PATCH")], [])
        # A re-run keeps the run's ID: attempt 2, cancelled by hand, isn't the attempt the notice named.
        r, calls = self.report(901, [], stale, replaced_by=1000, attempt=2)
        self.assertIn("@result.md", [c["fields"].get("body", "") for c in calls if c.get("method") == "POST"],
                      r.stdout + r.stderr)
        # Never approved, and no notice names it (cancelled by hand, or timed out): its error, as before.
        # (Its exit isn't checked: the tracker update after the post uses an empty array, which macOS's bash 3.2 calls
        # unbound under set -u; GitHub's runners have bash 5.)
        r, calls = self.report(1000, [], newest)
        self.assertIn("@result.md", [c["fields"].get("body", "") for c in calls if c.get("method") == "POST"],
                      r.stdout + r.stderr)
        self.assertIn('"status":"error"', (self.root / "result.md").read_text())

    def test_the_replacement_says_what_a_gate_of_its_kind_takes(self):
        # A CD gate's runbook and report-back come before its approval (the broker runs nothing for one).
        run_ = self.steps["Build the request"]["run"]
        self.assertIn('if [ "$kind" = cd ]; then todo="do the runbook its request gives, post the report-back values, '
                      'then approve it"', run_)

    def test_a_pinned_name_at_another_commit_is_never_used(self):
        self.data[f"repos/{REPO}/git/ref/heads/{self.PIN}"] = {"object": {"sha": "f" * 40}}
        code, calls, err = self.run_step()
        self.assertEqual(code, 1)
        self.assertIn("already exists, at `ffffffffffff`", self.said(calls))
        self.assertFalse([c for c in calls if c.get("path") == f"repos/{REPO}/git/refs" or "call" in c])

    def test_someone_else_s_pr_from_the_pinned_name_is_refused_never_used(self):
        self.data[f"repos/{REPO}/git/ref/heads/{self.PIN}"] = {"object": {"sha": HEAD}}
        self.data[self.LIST] = [
            {"number": 50, "state": "open", "merged_at": None, "user": {"id": 1},
             "head": {"sha": HEAD, "repo": {"full_name": REPO}}},
            {"number": 51, "state": "closed", "merged_at": "2026-11-05T00:00:00Z", "user": {"id": APP},
             "head": {"sha": HEAD, "repo": {"full_name": "fork/r"}}}]
        code, calls, err = self.run_step()
        self.assertEqual(code, 1)
        self.assertIn("#50, not the factory's, is open", self.said(calls))
        # Neither #50 nor the fork's merged #51 counts as the release: nothing is created, merged or asked for.
        self.assertFalse([c for c in calls if "call" in c or c.get("path") == f"repos/{REPO}/git/refs"])

    def test_a_refused_release_pr_is_said_and_closes_nothing(self):
        self.env["FAKE_GH_CREATE_FAIL"] = "1"
        self.data[f"repos/{REPO}/pulls?state=open&base=release/production&per_page=100"] = [
            {"number": 40, "user": {"id": APP}, "head": {"ref": f"factory/release/{PR}-G3-{'f' * 12}",
                                                        "repo": {"full_name": REPO}}}]
        code, calls, err = self.run_step()
        self.assertEqual(code, 1)
        self.assertIn("GitHub refused it (GraphQL: A pull request already exists", self.said(calls))
        self.assertFalse([c for c in calls if c.get("call", [""])[:2] == ["pr", "close"]])

    def test_the_gate_s_stale_release_prs_and_waiting_runs_go(self):
        self.data[f"repos/{REPO}/pulls?state=open&base=release/production&per_page=100"] = [
            {"number": 40, "user": {"id": APP}, "head": {"ref": f"factory/release/{PR}-G3-{'f' * 12}",
                                                        "repo": {"full_name": REPO}}},
            {"number": 39, "user": {"id": APP}, "head": {"ref": f"factory/release/{PR}-G30-{'f' * 12}",
                                                        "repo": {"full_name": REPO}}},
            {"number": 38, "user": {"id": 1}, "head": {"ref": f"factory/release/{PR}-G3-{'e' * 12}",
                                                      "repo": {"full_name": REPO}}}]
        self.data[f"repos/{REPO}/actions/workflows/factory-gate.yml/runs?status=waiting&per_page=100"] = {
            "workflow_runs": [{"id": 900, "display_title": f"factory-gate #{PR}"},
                              {"id": 901, "display_title": f"factory-gate #{PR}0"}]}
        self.data[f"repos/{REPO}/actions/runs/900/attempts/1"] = {"status": "completed", "conclusion": "cancelled"}
        code, calls, err = self.run_step(whole=True)
        self.assertEqual(code, 0, err)
        closed = [c["call"][2] for c in calls if c.get("call", [""])[:2] == ["pr", "close"]]
        self.assertEqual(closed, ["40"])  # not G30's, not someone else's
        cancels = [c["path"] for c in calls if c.get("path", "").endswith("/cancel")]
        self.assertEqual(cancels, [f"repos/{REPO}/actions/runs/900/cancel"])
        # The PR hears which waiting run went, and why.
        self.assertIn(f"**Replaced:** the [gate run](https://github.com/{REPO}/actions/runs/900/attempts/1) that waited for your "
                      f"approval is cancelled, so approving it does nothing: G3 is now at `{HEAD[:12]}`. Merge "
                      f"https://github.com/o/r/pull/77 to deploy that, then approve the gate run that follows.",
                      self.said(calls))

    def test_nothing_to_release_is_said(self):
        self.data[f"repos/{REPO}/compare/release/production...{HEAD}"] = {"total_commits": 0, "commits": []}
        code, calls, err = self.run_step()
        self.assertEqual(code, 1)
        self.assertIn("already has `aaaaaaaaaaaa`, so G3 has nothing to release", self.said(calls))
        self.assertFalse([c for c in calls if "call" in c])

    def test_an_open_release_pr_waits_for_cd(self):
        self.data[f"repos/{REPO}/git/ref/heads/{self.PIN}"] = {"object": {"sha": HEAD}}
        self.data[self.LIST] = [{"number": 41, "state": "open", "merged_at": None, "user": {"id": APP},
                                 "head": {"sha": HEAD, "repo": {"full_name": REPO}}}]
        code, calls, err = self.run_step()
        self.assertEqual(code, 0, err)
        self.assertIn("release PR #41", self.said(calls))
        self.assertFalse([c for c in calls if "call" in c])

    def test_a_merged_release_pr_asks_for_the_release_gate_run(self):
        self.data[f"repos/{REPO}/git/ref/heads/{self.PIN}"] = {"object": {"sha": HEAD}}
        self.data[self.LIST] = [{"number": 41, "state": "closed", "merged_at": "2026-11-05T00:00:00Z",
                                 "user": {"id": APP}, "head": {"sha": HEAD, "repo": {"full_name": REPO}}}]
        self.data[f"repos/{REPO}/pulls/41"] = release_pr()
        code, calls, err = self.run_step()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.outputs["kind"], "release")
        request = json.loads(self.outputs["request"])  # what execute's broker and report get
        self.assertEqual(request["release"], {"branch": "release/production", "pr": 41, "merge": MERGE})
        self.assertFalse([c for c in calls if c.get("call", [""])[:2] == ["pr", "create"]])

    def test_a_release_merged_at_an_older_commit_is_reported(self):
        older = "9" * 40
        self.env.update(STOPPED_HEAD=older, RELEASED="41")
        self.data[f"repos/{REPO}/pulls/41"] = release_pr(head={"ref": f"factory/release/{PR}-G3-{older[:12]}", "sha": older})
        code, calls, err = self.run_step()
        self.assertEqual(code, 1)
        self.assertIn("Release PR #41 deployed `999999999999`, not this PR's head `aaaaaaaaaaaa`", self.said(calls))
        # Said only of the App's release PR from this PR's pin at that commit: otherwise it's only "moved".
        for forged in (release_pr(user={"id": 1}, head={"ref": f"factory/release/{PR}-G3-{older[:12]}", "sha": older}),
                       release_pr(head={"ref": f"factory/release/9{PR}-G3-{older[:12]}", "sha": older}),
                       release_pr(merged=False, head={"ref": f"factory/release/{PR}-G3-{older[:12]}", "sha": older})):
            with self.subTest(forged=forged["head"]["ref"]):
                self.data[f"repos/{REPO}/pulls/41"] = forged
                code, calls, err = self.run_step()
                self.assertEqual(code, 1)
                self.assertNotIn("deployed", self.said(calls))
                self.assertIn("the branch moved", self.said(calls))

    def test_a_refused_pin_is_said(self):
        self.env["FAKE_GH_REFUSE"] = f"repos/{REPO}/git/refs"
        code, calls, err = self.run_step()
        self.assertEqual(code, 1)
        self.assertIn("GitHub refused the pinned branch", self.said(calls))
        self.assertFalse([c for c in calls if "call" in c])

    def test_without_the_pinned_branches_ruleset_nothing_is_pinned(self):
        # Without it the pinned branch could move after CD reviewed it, and CD would merge another commit.
        for rules in ([], [{"type": "non_fast_forward"}, {"type": "deletion"}], None):
            with self.subTest(rules=rules):
                if rules is None:
                    del self.data[f"repos/{REPO}/rules/branches/{self.PIN}"]  # GitHub didn't answer
                else:
                    self.data[f"repos/{REPO}/rules/branches/{self.PIN}"] = rules
                code, calls, err = self.run_step()
                self.assertEqual(code, 1)
                self.assertIn("No release PR opened:", self.said(calls))
                self.assertIn("no ruleset keeps" if rules is not None else "didn't say which rules", self.said(calls))
                self.assertFalse([c for c in calls if c.get("path") == f"repos/{REPO}/git/refs" or "call" in c])

    def test_a_broker_that_doesn_t_take_release_gates_pins_nothing(self):
        catalog = json.loads(CATALOG_TEXT)
        del catalog["release_gates"]
        (self.root / ".github" / "factory" / "production" / "ops.json").write_text(json.dumps(catalog))
        code, calls, err = self.run_step()
        self.assertEqual(code, 1)
        self.assertEqual(self.outputs["pin"], "")
        self.assertIn("the production broker doesn't take release gates", self.said(calls))
        self.assertFalse([c for c in calls if c.get("path") == f"repos/{REPO}/git/refs" or "call" in c])

    def test_the_contents_token_is_the_pin_step_s_alone(self):
        token_step = next(st for st in self.steps_all() if st.get("id") == "pin")
        self.assertEqual(token_step["if"], "steps.release.outputs.pin != ''")
        self.assertEqual(self.steps["Pin the release gate"]["if"], "steps.release.outputs.pin != ''")
        for name in ("Find a release gate", "Build the request"):
            self.assertNotIn("PIN_TOKEN", self.steps[name]["env"])
            self.assertNotIn("steps.pin.", json.dumps(self.steps[name]))
        code, calls, err = self.run_step()
        self.assertEqual(code, 0, err)
        self.assertEqual([c["path"] for c in calls if c.get("token") == "pin-token"], [f"repos/{REPO}/git/refs"])

    def steps_all(self):
        import yaml
        values = render.settings(self.root / ".github" / "factory")
        return yaml.safe_load(render.render((FACTORY / "templates" / "factory-gate.yml").read_text(),
                                            values))["jobs"]["prepare"]["steps"]

    def test_the_release_pr_is_announced_before_the_cleanup(self):
        self.data[f"repos/{REPO}/pulls?state=open&base=release/production&per_page=100"] = [
            {"number": 40, "user": {"id": APP}, "head": {"ref": f"factory/release/{PR}-G3-{'f' * 12}",
                                                        "repo": {"full_name": REPO}}}]
        self.data[f"repos/{REPO}/actions/workflows/factory-gate.yml/runs?status=waiting&per_page=100"] = {
            "workflow_runs": [{"id": 900, "display_title": f"factory-gate #{PR}"}]}
        self.env["FAKE_GH_REFUSE"] = f"repos/{REPO}/actions/runs/900/cancel"
        code, calls, err = self.run_step()
        self.assertEqual(code, 1)  # the cancel failed
        self.assertIn("G3 deploys when you merge** https://github.com/o/r/pull/77", self.said(calls))

    def test_a_retry_that_finds_the_release_pr_open_still_cleans_up(self):
        # The run that opened #41 failed during the cleanup: its retry finds #41 open and finishes it.
        self.data[f"repos/{REPO}/git/ref/heads/{self.PIN}"] = {"object": {"sha": HEAD}}
        self.data[self.LIST] = [{"number": 41, "state": "open", "merged_at": None, "user": {"id": APP},
                                 "head": {"sha": HEAD, "repo": {"full_name": REPO}}}]
        self.data[f"repos/{REPO}/pulls?state=open&base=release/production&per_page=100"] = [
            {"number": 40, "user": {"id": APP}, "head": {"ref": f"factory/release/{PR}-G3-{'f' * 12}",
                                                        "repo": {"full_name": REPO}}},
            {"number": 41, "user": {"id": APP}, "head": {"ref": self.PIN, "repo": {"full_name": REPO}}}]
        self.data[f"repos/{REPO}/actions/workflows/factory-gate.yml/runs?status=waiting&per_page=100"] = {
            "workflow_runs": [{"id": 900, "display_title": f"factory-gate #{PR}"}]}
        code, calls, err = self.run_step()
        self.assertEqual(code, 0, err)
        self.assertIn("release PR #41", self.said(calls))
        self.assertFalse([c for c in calls if c.get("call", [""])[:2] == ["pr", "create"]])
        closes = [c["call"] for c in calls if c.get("call", [""])[:2] == ["pr", "close"]]
        self.assertEqual([c[2] for c in closes], ["40"])  # never the release PR itself
        self.assertTrue(closes[0][closes[0].index("--comment") + 1].startswith("Replaced by #41:"))
        cancels = [c["path"] for c in calls if c.get("path", "").endswith("/cancel")]
        self.assertEqual(cancels, [f"repos/{REPO}/actions/runs/900/cancel"])

@unittest.skipUnless(shutil.which("jq"), "needs jq")
class ReleaseMergeAndGateRun(FakeGhCase):
    """factory-advance's release-gate job, run the same way."""

    def step(self, workflow, job, name):
        import yaml
        values = render.settings(self.root / ".github" / "factory")
        text = render.render((FACTORY / "templates" / workflow).read_text(), values)
        steps = yaml.safe_load(text)["jobs"][job]["steps"]
        script = self.root / f"{job}.sh"
        script.write_text(next(st for st in steps if st.get("name", "").startswith(name))["run"])
        return script

    def run_script(self, script, **env):
        self.log.write_text("")
        self.fixture.write_text(json.dumps(self.data))
        r = subprocess.run(["bash", "-e", "-o", "pipefail", str(script)], cwd=self.root, env={**self.env, **env},
                           capture_output=True, text=True)
        return r.returncode, [json.loads(line) for line in self.log.read_text().splitlines()], r.stdout + r.stderr

    def test_the_merge_asks_for_the_gate_run_of_its_own_pr(self):
        import yaml
        values = render.settings(self.root / ".github" / "factory")
        job = yaml.safe_load(render.render((FACTORY / "templates" / "factory-advance.yml").read_text(), values))["jobs"]["release-gate"]
        self.assertIn("github.event.pull_request.base.ref == 'release/production'", job["if"])
        self.assertIn("startsWith(github.event.pull_request.head.ref, 'factory/release/')", job["if"])
        # It only dispatches: its run has the release branch's ref, so the request lifts a halt for it.
        self.assertEqual(job["permissions"], {"actions": "write"})
        script = self.step("factory-advance.yml", "release-gate", "Ask for the release gate's run")
        merged = dict(HEAD_REF=self.PIN, HEAD_SHA=HEAD, AUTHOR=str(APP), RELEASE_PR="41")
        code, calls, out = self.run_script(script, **merged)
        self.assertEqual(code, 0, out)
        self.assertEqual([c["call"] for c in calls], [["workflow", "run", "factory-gate.yml", "--ref", "main",
                                                       "-f", f"pr={PR}", "-f", f"head={HEAD}", "-f", "released=41"]])
        for changes in ({"AUTHOR": "1"}, {"HEAD_REF": f"factory/release/{PR}-G3-x"}, {"HEAD_REF": "factory/7-impl"}):
            with self.subTest(changes=changes):
                code, calls, out = self.run_script(script, **{**merged, **changes})
                self.assertEqual((code, calls), (0, []))
        # A branch not at the commit its name pins asks for nothing.
        code, calls, out = self.run_script(script, **{**merged, "HEAD_SHA": "f" * 40})
        self.assertEqual((code, calls), (1, []))


class TheBrokerTakesReleaseGates(unittest.TestCase):
    def test_check_plan_refuses_a_release_gate_the_broker_doesn_t_take(self):
        self.assertEqual(gates.check_plan(PLAN, CATALOG), [])
        for declared in (None, False):
            with self.subTest(release_gates=declared):
                catalog = json.loads(CATALOG_TEXT)
                if declared is None:
                    del catalog["release_gates"]
                else:
                    catalog["release_gates"] = declared
                errors = gates.check_plan(PLAN, gates.load_catalog(json.dumps(catalog)))
                self.assertEqual(len(errors), 1)
                self.assertIn("G3: a release gate, but the production broker doesn't take release gates", errors[0])
        with self.assertRaisesRegex(gates.Invalid, "release_gates must be true or false"):
            gates.load_catalog(json.dumps({**json.loads(CATALOG_TEXT), "release_gates": "yes"}))


class TokensThatOpenPrs(unittest.TestCase):
    """`gh pr create` reads the repository's default branch before it opens anything, and GitHub answers that only for a
    token with contents access: without it, it says "Resource not accessible by integration
    (repository.defaultBranchRef)" and no PR opens. The fake gh above has no permissions, so it can't show this."""

    def test_every_token_that_opens_a_pr_can_read_the_repository(self):
        import yaml
        values = render.settings(FACTORY)
        opened = []
        for path in sorted((FACTORY / "templates").glob("factory-*.yml")):
            for name, job in yaml.safe_load(render.render(path.read_text(), values))["jobs"].items():
                steps = job.get("steps", [])
                minted = {s["id"]: s["with"] for s in steps if "create-github-app-token@" in s.get("uses", "")}
                for step in steps:
                    if "gh pr create" not in step.get("run", ""):
                        continue
                    used = [i for i in minted if f"steps.{i}.outputs.token" in json.dumps(step.get("env", {}))]
                    with self.subTest(workflow=path.name, job=name, step=step.get("name")):
                        self.assertTrue(used, "no App token found for the step")
                        for i in used:
                            self.assertIn(minted[i].get("permission-contents"), ("read", "write"))
                    opened.append(path.name)
        self.assertLessEqual({"factory-gate.yml", "factory-release-pr.yml"}, set(opened))


class PlanPrBody(unittest.TestCase):
    def test_a_release_gate_needs_a_release_branch(self):
        with self.assertRaisesRegex(guard.Refused, "G3 is a release gate, but this project's production doesn't follow"):
            guard.plan_gate_lines(PLAN, CATALOG_TEXT)
        lines = guard.plan_gate_lines(PLAN, CATALOG_TEXT, "release/production")
        self.assertIn("A release: the factory opens a release PR into `release/production` at this gate, and merging "
                      "it deploys.", lines[2])
        self.assertIn("then runs `health`; it can't roll back", lines[2])


if __name__ == "__main__":
    unittest.main()
