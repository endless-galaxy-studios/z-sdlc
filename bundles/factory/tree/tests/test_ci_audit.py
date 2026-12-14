"""ci_audit.py: an inventory of the project's own CI for Enablement step 10. Every secret a job references and
whether it exists where that job can read it, by name through a fake gh (names only; a level it couldn't read is
"not checked", never empty); a reusable workflow's declared secrets; scheduled runs' gaps; exit statuses; --json;
and the script under `python3 -I`. Every workflow is a fixture in a temporary directory: no network, no gh."""

import contextlib
import io
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
import urllib.parse

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

try:
    import yaml  # noqa: F401
    import ci_audit as ci  # noqa: E402
    HAS_YAML = True
except ImportError:
    HAS_YAML = False

# A job that references no secret.
CLEAN = textwrap.dedent("""
    on: pull_request
    permissions:
      contents: read
    jobs:
      test:
        runs-on: ubuntu-latest
        steps:
          - uses: actions/checkout@v4
            with:
              persist-credentials: false
          - run: make test
""")


def refuse(args):
    raise AssertionError(f"gh called without --repo: {args}")


class FakeGitHub:
    """acme/app on GitHub, through gh: secret names by level, environments, the default branch, the token's
    default, and scheduled runs. Asserts every secrets call asks for names only."""

    def __init__(self):
        self.default_branch = "main"
        self.token_default = "read"
        self.repository = ["NPM_TOKEN", "UNUSED_TOKEN"]
        self.organization = ["ORG_TOKEN"]
        self.environments = {"production": ["DEPLOY_KEY"]}
        self.runs = {}
        self.fail = {}  # a path: gh's error for it
        self.calls = []

    def __call__(self, args):
        self.calls.append(list(args))
        if args[:2] == ["run", "list"]:
            workflow = args[args.index("--workflow") + 1]
            limit = int(args[args.index("--limit") + 1])
            assert args[args.index("--event") + 1] == "schedule" and args[args.index("--repo") + 1] == "acme/app"
            return 0, json.dumps([{"createdAt": t} for t in self.runs.get(workflow, [])[:limit]]), ""
        assert args[0] == "api", args
        rest = [a for a in args[1:] if a != "--paginate"]
        path, jq = rest[0], rest[rest.index("--jq") + 1]
        if path in self.fail:
            return 1, "", self.fail[path] + "\n"
        base = "repos/acme/app"
        if path == base:
            return 0, self.default_branch + "\n", ""
        if path == f"{base}/actions/permissions/workflow":
            return 0, self.token_default + "\n", ""
        names = {f"{base}/actions/secrets": self.repository, f"{base}/actions/organization-secrets": self.organization,
                 f"{base}/environments": list(self.environments)}
        for env, secrets in self.environments.items():
            names[f"{base}/environments/{urllib.parse.quote(env, safe='')}/secrets"] = secrets
        if path not in names:
            return 1, "", "gh: Not Found (HTTP 404)\n"
        assert jq.endswith("[].name"), jq  # names, never values
        return 0, "".join(n + "\n" for n in names[path]), ""


@unittest.skipUnless(HAS_YAML, "needs PyYAML")
class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.workflows = self.tmp / ".github" / "workflows"
        self.workflows.mkdir(parents=True)

    def workflow(self, name, text):
        (self.workflows / name).write_text(textwrap.dedent(text))

    def audit(self, **kw):
        kw.setdefault("gh", refuse)
        return ci.audit(self.workflows, **kw)

    def found(self, report, level="findings"):
        return sorted((f["workflow"], f["job"], f["rule"]) for f in report[level])

    def messages(self, report, rule, level="findings"):
        return [f["message"] for f in report[level] if f["rule"] == rule]

    def job(self, report, file, job_id):
        workflow = next(w for w in report["workflows"] if w["file"] == file)
        return next(j for j in workflow["jobs"] if j["id"] == job_id)

    def main(self, argv, gh=refuse):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            status = ci.main(argv, gh=gh)
        return status, out.getvalue()


class Existence(Case):
    def setUp(self):
        super().setUp()
        self.gh = FakeGitHub()
        self.workflow("deploy.yml", """
            on:
              push:
                branches: [main]
            permissions:
              contents: read
            jobs:
              publish:
                runs-on: ubuntu-latest
                steps:
                  - run: npm publish
                    env:
                      NPM_TOKEN: ${{ secrets.NPM_TOKEN }}
                      ORG: ${{ secrets.ORG_TOKEN }}
                      GH: ${{ secrets.GITHUB_TOKEN }}
              production:
                runs-on: ubuntu-latest
                environment: production
                steps:
                  - run: ./deploy.sh
                    env:
                      KEY: ${{ secrets.DEPLOY_KEY }}
              stray:
                runs-on: ubuntu-latest
                steps:
                  - run: ./deploy.sh
                    env:
                      KEY: ${{ secrets.DEPLOY_KEY }}
                      GONE: ${{ secrets.MISSING_ONE }}
              staging:
                runs-on: ubuntu-latest
                environment:
                  name: staging
                steps:
                  - run: "true"
        """)

    def statuses(self, report, job):
        return {s["name"]: s["status"] for s in self.job(report, "deploy.yml", job)["secrets"]}

    def test_each_secret_by_name_at_each_level(self):
        report = self.audit(repo="acme/app", gh=self.gh)
        self.assertEqual(self.statuses(report, "publish"), {"NPM_TOKEN": "exists", "ORG_TOKEN": "exists",
                                                            "GITHUB_TOKEN": "built in"})
        details = {s["name"]: s["detail"] for s in self.job(report, "deploy.yml", "publish")["secrets"]}
        self.assertEqual((details["NPM_TOKEN"], details["ORG_TOKEN"]), ("repository", "organization"))
        self.assertEqual(self.statuses(report, "production"), {"DEPLOY_KEY": "exists"})
        self.assertEqual(self.statuses(report, "stray"), {"DEPLOY_KEY": "missing", "MISSING_ONE": "missing"})
        missing = self.messages(report, "missing")
        self.assertEqual(len(missing), 2)
        self.assertIn("only in environment production, which this job doesn't use", missing[0])
        self.assertIn("MISSING_ONE", missing[1])
        self.assertEqual(self.found(report), [("deploy.yml", "stray", "missing"), ("deploy.yml", "stray", "missing")])
        info = self.found(report, "info")
        self.assertIn((None, None, "unused-secret"), info)
        self.assertEqual(self.messages(report, "unused-secret", "info"),
                         ["repository secret UNUSED_TOKEN exists, but no workflow here references it"])
        # The environment's secret is the production job's, never the stray one's, which can't read it.
        rows = {(r["level"], r["name"]): r["referenced_by"] for r in report["secrets"]}
        self.assertEqual(rows[("environment production", "DEPLOY_KEY")], ["deploy.yml/production"])
        self.assertEqual(rows[("repository", "NPM_TOKEN")], ["deploy.yml/publish"])
        self.assertIn("environment staging is referenced but doesn't exist", self.messages(report, "environment",
                                                                                          "info")[0])
        # Names only: every secrets call asks gh for .name.
        secret_calls = [c for c in self.gh.calls if "secrets" in " ".join(c)]
        self.assertTrue(secret_calls and all(c[-1].endswith("[].name") for c in secret_calls))

    def test_a_level_it_cant_read_is_not_checked_never_empty(self):
        self.gh.fail["repos/acme/app/actions/organization-secrets"] = "HTTP 403: Resource not accessible"
        report = self.audit(repo="acme/app", gh=self.gh)
        self.assertEqual(self.statuses(report, "stray")["MISSING_ONE"], "unknown")
        self.assertEqual(self.statuses(report, "publish")["ORG_TOKEN"], "unknown")
        self.assertEqual(self.found(report), [])
        self.assertIn("organization not readable", report["summary"])

    def test_without_repo_or_gh_existence_is_not_checked(self):
        report = self.audit()  # refuse: gh is never called
        self.assertEqual(self.statuses(report, "stray")["MISSING_ONE"], "not checked")
        self.assertTrue(report["summary"].endswith("secrets' existence not checked (no --repo)"))

        def no_gh(args):
            raise FileNotFoundError("gh")
        report = self.audit(repo="acme/app", gh=no_gh)
        self.assertIn("not checked (gh isn't installed)", report["summary"])
        self.assertEqual(self.found(report), [])
        status, out = self.main([str(self.workflows)])
        self.assertIn("not checked (no --repo)", out)


class Runs(Case):
    def test_gaps_between_scheduled_runs(self):
        self.workflow("nightly.yml", """
            on:
              schedule:
                - cron: "0 * * * *"
            jobs:
              check:
                runs-on: ubuntu-latest
                steps:
                  - run: "true"
        """)
        gh = FakeGitHub()
        gh.runs["nightly.yml"] = ["2026-11-16T03:10:00Z", "2026-11-16T01:40:00Z", "2026-11-16T01:05:00Z",
                                  "2026-11-15T23:20:00Z"]
        now = ci.parse_time("2026-11-16T04:00:00Z")
        report = self.audit(repo="acme/app", runs=4, gh=gh, now=now)
        row = report["schedules"][0]
        self.assertEqual(row["cron"], ["0 * * * *"])
        self.assertEqual(row["gaps_minutes"], [105.0, 35.0, 90.0])
        self.assertEqual(row["since_last_minutes"], 50.0)
        self.assertEqual(self.found(report), [])  # gaps are information
        self.assertIn("1h45m", ci.render(report))

    def test_runs_needs_repo(self):
        self.workflow("ci.yml", CLEAN)
        self.assertEqual(self.main([str(self.workflows), "--runs", "5"])[0], 2)




class Reusable(Case):
    def test_a_declared_secret_is_its_callers_to_pass(self):
        self.workflow("called.yml", """
            on:
              workflow_call:
                secrets:
                  DEPLOY_TOKEN:
                    required: true
            jobs:
              deploy:
                runs-on: ubuntu-latest
                steps:
                  - run: ./deploy.sh
                    env:
                      T: ${{ secrets.DEPLOY_TOKEN }}
        """)
        self.workflow("factory-x.yml", """
            on: workflow_dispatch
            jobs:
              slot:
                runs-on: ubuntu-latest
                steps:
                  - run: "true"
                    env:
                      S: ${{ secrets.FACTORY_SVC_2 }}
        """)
        gh = FakeGitHub()
        report = self.audit(repo="acme/app", gh=gh)
        self.assertEqual(self.job(report, "called.yml", "deploy")["secrets"][0]["status"], "passed")
        self.assertEqual(self.found(report), [])
        self.assertEqual([(f["workflow"], f["job"]) for f in report["info"] if f["rule"] == "missing"],
                         [("factory-x.yml", "slot")])  # an optional slot
        # A caller here that passes every secret: the name is looked up like any other.
        self.workflow("caller.yml", """
            on: push
            jobs:
              call:
                uses: ./.github/workflows/called.yml
                secrets: inherit
        """)
        report = self.audit(repo="acme/app", gh=gh)
        self.assertEqual(self.found(report), [("called.yml", "deploy", "missing")])


    def test_every_secret_passed_to_another_repositorys_workflow(self):
        self.workflow("ci.yml", """
            on: push
            jobs:
              call:
                uses: acme/shared/.github/workflows/build.yml@v1
                secrets: inherit
        """)
        unused = self.messages(self.audit(repo="acme/app", gh=FakeGitHub()), "unused-secret", "info")
        self.assertTrue(unused and all("a job here reads secrets by a name this audit can't see" in m for m in unused))

class Output(Case):
    def test_exit_statuses(self):
        self.assertEqual(self.main([str(self.tmp / "nowhere")])[0], 2)
        self.workflow("ci.yml", CLEAN)
        self.assertEqual(self.main([str(self.workflows)])[0], 0)
        self.assertEqual(self.main([str(self.workflows), "--repo", "not a repo"])[0], 2)
        self.assertEqual(self.main([str(self.workflows), "--bogus"])[0], 2)

    def test_a_workflow_that_doesnt_parse_is_a_finding(self):
        self.workflow("ci.yml", CLEAN)
        self.workflow("broken.yml", "on: [push\njobs: {")
        self.workflow("empty.yml", "")
        status, out = self.main([str(self.workflows)])
        self.assertEqual(status, 1)
        report = self.audit()
        self.assertEqual(self.found(report), [("broken.yml", None, "unreadable"), ("empty.yml", None, "unreadable")])

    def test_json_carries_the_same_findings_as_the_tables(self):
        self.workflow("ci.yml", CLEAN.replace("make test", "make test\n        env:\n          K: ${{ secrets.K }}"))
        status, text = self.main([str(self.workflows), "--repo", "acme/app"], gh=FakeGitHub())
        json_status, data = self.main([str(self.workflows), "--repo", "acme/app", "--json"], gh=FakeGitHub())
        data = json.loads(data)
        self.assertEqual((status, json_status), (1, 1))
        self.assertEqual([f["rule"] for f in data["findings"]], ["missing"])
        for f in data["findings"]:
            self.assertIn(f"[{f['rule']}] {f['workflow']} / {f['job']}: {f['message']}", text)
        self.assertEqual(text.rstrip().splitlines()[-1], data["summary"])

    def test_it_runs_isolated(self):
        self.workflow("ci.yml", CLEAN)
        self.workflow("broken.yml", "on: [push\njobs: {")
        r = subprocess.run([sys.executable, "-I", str(FACTORY / "ci_audit.py"), str(self.workflows)],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertTrue(r.stdout.rstrip().splitlines()[-1].startswith("ci audit: 2 workflows, 1 jobs, 1 findings"))

if __name__ == "__main__":
    unittest.main()
