"""Tests for render.py: another project's settings render workflows that pass workflow_policy.py with none of this
project's values left; what the renderer refuses; and --check finding a hand-edited, missing or unmanaged workflow.
That this project's own workflows are its templates rendered is CI's render.py --check, which runs before these."""

import contextlib
import importlib.util
import io
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import render  # noqa: E402

HAS_YAML = importlib.util.find_spec("yaml") is not None


def quiet_main(args):
    """render.main, with its output (::error:: lines CI would annotate) captured."""
    with contextlib.redirect_stdout(io.StringIO()):
        return render.main(args)

# Another project: every setting differs from any real project's.
OTHER = {
    "app": {"user_id": 123456, "login": "other-factory[bot]"},
    "image": {"repository": "ghcr.io/other-org/job", "digest": "sha256:" + "b" * 64},
    "runners": {"strict": "strict-pool", "planning": "plan-pool", "production": "prod-pool"},
    "environments": {"writer": "writer-env", "planning": "planning-env", "production": "production-env"},
    "models": {
        "triage": {"default": "claude-test-a", "options": ["claude-test-a", "claude-test-b"]},
        "implement": {"default": "claude-test-b", "options": ["claude-test-b"]},
        "plan": {"default": "claude-test-c", "options": ["claude-test-c", "claude-test-a"]},
        "revise": "claude-test-d", "revise_doc": "claude-test-e", "improve": "claude-test-f",
        "smoke": {"default": "claude-test-a", "options": ["claude-test-a"]},
        "probe": "claude-test-g",
    },
    "limits": {"agent_minutes": 100, "code_revisions": 2, "doc_revisions": 4},
    "improve": {"cron": "5 4 * * 1"},
    "smoke": {"echo_host": "echo.other.example"},
    "stack": {"profile": "python-node", "python": "server", "node": "client", "env_file": "server/.env",
              "database": "otherdb", "env": {}},
}
OTHER_PLANNING = {"database": {"host": "10.0.0.9", "port": 5433, "name": "otherdb", "user": "reader2", "local_port": 7432}}
# This project's settings as its workflows render them: its factory.json over the bundle's defaults.
THIS = render.factory_settings.load(FACTORY / "factory.json")
THIS_PLANNING = json.loads((FACTORY / "planning.json").read_text()) if (FACTORY / "planning.json").exists() else {}


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)


def this_projects_values():
    """This project's settings as they appear in its rendered workflows (values too short to be telling left out)."""
    c, db = THIS, THIS_PLANNING.get("database") or {}
    values = [str(c["app"]["user_id"]), c["app"]["login"].removesuffix("[bot]"), *c["environments"].values(),
              ((c.get("sessions") or {}).get("login") or "").removesuffix("[bot]"),
              c["image"]["repository"], c["image"]["digest"].removeprefix("sha256:")[:8],
              *(f"[self-hosted, {c['runners'][tier]}]" for tier in ("strict", "planning", "production")),
              *strings(c["models"]), f'"{c["improve"]["cron"]}"', f'AGENT_MINUTES: "{c["limits"]["agent_minutes"]}"',
              f'REVISION_LIMIT: "{c["limits"]["code_revisions"]}"', f'REVISION_LIMIT: "{c["limits"]["doc_revisions"]}"',
              c["smoke"]["echo_host"]]
    if db.get("host"):
        values += [f"database {db['name']}", f"127.0.0.1:{db['local_port']}"]
    return [v for v in dict.fromkeys(values) if len(v) >= 4]


def shell_errors(name, text):
    """What `bash -n` says of each bash script in a workflow: one line per script that doesn't parse. GitHub puts an
    expression's value in the script before bash reads it, so each ${{ }} stands here as one word."""
    import yaml
    errors = []
    for job, spec in yaml.safe_load(text)["jobs"].items():
        default = ((spec.get("defaults") or {}).get("run") or {}).get("shell")
        for i, step in enumerate(spec.get("steps") or []):
            if "run" not in step or not (step.get("shell") or default or "bash").startswith(("bash", "sh")):
                continue
            r = subprocess.run(["bash", "-n"], input=re.sub(r"\$\{\{.*?\}\}", "expression", step["run"], flags=re.S),
                               capture_output=True, text=True)
            if r.returncode:
                errors.append(f"{name}, job {job}, step {step.get('name') or i + 1}: {r.stderr.strip()}")
    return errors


@unittest.skipUnless(HAS_YAML, "needs PyYAML")
class WorkflowShell(unittest.TestCase):
    """A stray quote in a workflow's script reaches the default branch, and the first run to use it fails (several times
    in October 2026): the workflow's YAML is fine, so nothing before that run reads the script as bash does."""

    def test_every_script_parses(self):
        rendered = render.render_all(FACTORY, FACTORY / "templates")
        self.assertIn("factory-implement.yml", rendered)
        self.assertEqual([e for name, text in sorted(rendered.items()) for e in shell_errors(name, text)], [])

    def test_what_it_catches(self):
        step = "jobs:\n  a:\n    steps:\n      - name: Say\n        run: |\n          %s\n"
        for script in ('echo "it\'s ${{ inputs.a || \'b\' }}"', "case x in ${{ inputs.a }}) ;; esac"):
            self.assertEqual(shell_errors("w.yml", step % script), [], script)
        for script in ("echo 'it's'", 'echo "a', "if true; then echo a", 'x=$(echo "a)'):
            error, = shell_errors("w.yml", step % script)
            self.assertTrue(error.startswith("w.yml, job a, step Say: "), error)
        self.assertEqual(shell_errors("w.yml", step % "it's python" + "        shell: python\n"), [])


class GeneralTierSmoke(unittest.TestCase):
    """The general tier's two smoke jobs run the strict smoke job's internet check and tool-policy probe (an agent that
    reads a file and calls Context7), unchanged, on their own runners: a change to the smoke job's steps reaches them
    too."""

    def jobs(self):
        import yaml
        return yaml.safe_load((FACTORY.parent / "workflows" / "factory-smoke.yml").read_text())["jobs"]

    def test_each_kind_of_general_runner_is_smoked(self):
        jobs = self.jobs()
        labels = json.loads((FACTORY / "factory.json").read_text()).get("runners", {})
        defaults = json.loads((FACTORY / "defaults.json").read_text())["runners"]
        for job, key in (("general", "general"), ("general-replies", "general_replies")):
            with self.subTest(job=job):
                self.assertEqual(jobs[job]["runs-on"], ["self-hosted", labels.get(key, defaults[key])])

    def test_their_steps_are_the_smoke_jobs(self):
        jobs = self.jobs()
        smoke = [s for s in jobs["smoke"]["steps"] if s.get("id") != "claude" and s.get("name") != "Assert framework loaded"]
        for job in ("general", "general-replies"):
            with self.subTest(job=job):
                self.assertEqual(jobs[job]["steps"], smoke)
                for key in ("permissions", "container", "env", "timeout-minutes"):
                    self.assertEqual(jobs[job][key], jobs["smoke"][key])
                names = [s.get("name") for s in jobs[job]["steps"]]
                for step in ("The job reaches the internet", "Probe the tool policy", "Assert the probe's calls went through",
                             "Check the probe's transcript for the job's secrets"):
                    self.assertIn(step, names)


class AnotherProject(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        # The other project's factory directory: this project's files, its own settings.
        self.factory = root / "factory"
        shutil.copytree(FACTORY, self.factory, ignore=shutil.ignore_patterns("tests", "templates", "__pycache__"))
        (self.factory / "factory.json").write_text(json.dumps(OTHER))
        (self.factory / "planning.json").write_text(json.dumps(OTHER_PLANNING))
        self.out = root / "workflows"
        self.out.mkdir()
        self.rendered = render.render_all(self.factory, FACTORY / "templates")
        for name, text in self.rendered.items():
            (self.out / name).write_text(text)

    def tearDown(self):
        self.tmp.cleanup()

    def test_none_of_this_projects_settings_are_left(self):
        for name, text in self.rendered.items():
            for value in this_projects_values():
                with self.subTest(workflow=name, value=value):
                    self.assertNotIn(value, text)

    def test_its_settings_are_where_this_projects_were(self):
        implement = self.rendered["factory-implement.yml"]
        self.assertIn("runs-on: [self-hosted, strict-pool]", implement)
        self.assertIn("image: ghcr.io/other-org/job@sha256:" + "b" * 64, implement)
        self.assertIn("timeout-minutes: 130", implement)
        self.assertIn('AGENT_MINUTES: "100"', implement)
        self.assertIn("options: [claude-test-b]", implement)
        self.assertIn('bot_id: "123456"', implement)
        self.assertIn("bot_name: other-factory[bot]", implement)
        plan = self.rendered["factory-plan.yml"]
        self.assertIn("runs-on: [self-hosted, plan-pool]", plan)
        self.assertIn("environment: planning-env", plan)
        self.assertIn("timeout-minutes: 130", plan)
        self.assertIn("127.0.0.1:7432 (database otherdb, user reader2,", plan)
        self.assertIn("psql -h 127.0.0.1 -p 7432 -U reader2 otherdb.", plan)
        self.assertIn('cron: "5 4 * * 1"', self.rendered["factory-improve.yml"])
        smoke = self.rendered["factory-smoke.yml"]
        self.assertIn('domains: ["echo.other.example"]', smoke)
        self.assertIn("bash /opt/factory-probe/services_probe.sh echo.other.example", smoke)
        self.assertIn("runs-on: [self-hosted, prod-pool]", self.rendered["factory-gate.yml"])
        # The fixtures job is retired (CD, 2026-12-21): no workflow has it, nor its artifact.
        for name in ("factory-implement.yml", "factory-revise.yml"):
            self.assertNotIn("\n  fixtures:\n", self.rendered[name])
            self.assertNotIn("factory-fixtures", self.rendered[name])

    @unittest.skipUnless(HAS_YAML, "needs PyYAML")
    def test_the_policy_holds_with_its_labels_and_environments(self):
        # ci.yml isn't the factory's; the policy checks the factory workflows of the other project.
        pairs = ((self.factory, self.rendered), (FACTORY, render.render_all(FACTORY, FACTORY / "templates")))
        for factory, rendered in pairs:
            with self.subTest(factory=factory), tempfile.TemporaryDirectory() as out:
                for name, text in rendered.items():
                    (pathlib.Path(out) / name).write_text(text)
                r = subprocess.run([sys.executable, str(FACTORY / "workflow_policy.py"), out, str(factory)],
                                   capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("0 violations", r.stdout)

    @unittest.skipUnless(HAS_YAML, "needs PyYAML")
    def test_the_policy_runs_isolated(self):
        # The factory runs its scripts with -I, which keeps the script's own directory off sys.path unless the script
        # puts it there; workflow_policy.py imports services.py from beside itself.
        if subprocess.run([sys.executable, "-I", "-c", "import yaml"], capture_output=True).returncode:
            self.skipTest("PyYAML isn't importable under -I here")
        r = subprocess.run([sys.executable, "-I", str(FACTORY / "workflow_policy.py"), str(self.out), str(self.factory)],
                           capture_output=True, text=True, cwd=self.out)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    @unittest.skipUnless(HAS_YAML, "needs PyYAML")
    def test_the_policy_reads_the_labels_from_factory_json(self):
        # With this project's factory.json, the other project's planning jobs are on unknown runners.
        shutil.copy(FACTORY / "factory.json", self.factory / "factory.json")
        r = subprocess.run([sys.executable, str(FACTORY / "workflow_policy.py"), str(self.out), str(self.factory)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"a planning agent job must run on {THIS['runners']['planning']} runners", r.stdout)


# A fixtures block a project set before the job was retired (D2 rule 7, CD 2026-12-21).
FIXTURES = {"path": "tools/art/cache", "run": "IDS=A,B tools/art/sync.sh", "secret": "ART_API_KEY", "apt": "webp",
            "cache_key": "art-v1", "key_files": "tools/art/sync.sh"}


@unittest.skipUnless(HAS_YAML, "needs PyYAML")
class RetiredFixtures(unittest.TestCase):
    """A project whose factory.json still sets the retired fixtures block: it renders, with a note to remove it, no
    workflow has the job or its secret, and the policy holds."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        self.factory = root / "factory"
        shutil.copytree(FACTORY, self.factory, ignore=shutil.ignore_patterns("tests", "templates", "__pycache__"))
        (self.factory / "factory.json").write_text(json.dumps({**OTHER, "fixtures": dict(FIXTURES)}))
        (self.factory / "planning.json").write_text(json.dumps(OTHER_PLANNING))
        self.out = root / "workflows"
        self.out.mkdir()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.rendered = render.render_all(self.factory, FACTORY / "templates")
        self.note = err.getvalue()
        for name, text in self.rendered.items():
            (self.out / name).write_text(text)

    def tearDown(self):
        self.tmp.cleanup()

    def policy(self):
        r = subprocess.run([sys.executable, str(FACTORY / "workflow_policy.py"), str(self.out), str(self.factory)],
                           capture_output=True, text=True)
        return r.returncode, r.stdout

    def test_it_renders_with_a_note_and_no_job(self):
        self.assertIn("no longer reads (remove them): fixtures.apt, fixtures.cache_key", self.note)
        for name, text in self.rendered.items():
            with self.subTest(workflow=name):
                self.assertNotIn("\n  fixtures:\n", text)
                self.assertNotIn("ART_API_KEY", text)
                self.assertNotIn("tools/art", text)
        code, output = self.policy()
        self.assertEqual(code, 0, output)


COMPOSITE = "runs:\n  using: composite\n  steps:\n{steps}"
RUN = "    - shell: bash\n      run: {run}\n"
CI = "on: pull_request\njobs:\n{jobs}"
JOB = "  {name}:\n    runs-on: {runs_on}\n{extra}    steps:\n      - uses: {uses}\n"
REASON = "the end-to-end suites need a larger machine than hosted runners give"


@unittest.skipUnless(HAS_YAML, "needs PyYAML")
class ProjectWorkflows(unittest.TestCase):
    """The policy reads the project's own workflows too. Local composite actions are scanned as the job's own
    steps; the organization's hosted labels count as hosted; and a self-hosted CI job runs without the factory
    container only by a named, reasoned exemption, which never reaches the factory's secret rules."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = pathlib.Path(self.tmp.name) / "repo"
        self.factory = self.repo / ".github/factory"
        shutil.copytree(FACTORY, self.factory, ignore=shutil.ignore_patterns("tests", "templates", "__pycache__"))
        self.settings = json.loads(json.dumps(OTHER))
        self.write_settings()
        (self.factory / "planning.json").write_text(json.dumps(OTHER_PLANNING))
        self.workflows = self.repo / ".github/workflows"
        self.workflows.mkdir()
        for name, text in render.render_all(self.factory, FACTORY / "templates").items():
            (self.workflows / name).write_text(text)

    def tearDown(self):
        self.tmp.cleanup()

    def write_settings(self):
        (self.factory / "factory.json").write_text(json.dumps(self.settings))

    def set_policy(self, **policy):
        self.settings["policy"] = {"hosted_labels": [], "self_hosted_exemptions": [], **policy}
        self.write_settings()

    def ci(self, *jobs):
        (self.workflows / "ci.yml").write_text(CI.format(jobs="".join(jobs)))

    def action(self, path, text):
        (self.repo / path).mkdir(parents=True, exist_ok=True)
        (self.repo / path / "action.yml").write_text(text)

    def policy(self):
        r = subprocess.run([sys.executable, str(FACTORY / "workflow_policy.py"), str(self.workflows), str(self.factory)],
                           capture_output=True, text=True)
        return r.returncode, r.stdout

    def test_a_schema_may_hold_an_apostrophe_but_must_be_json(self):
        # agent_job.sh's `schema` writes an apostrophe as \u0027 inside claude_args' single quotes.
        schema = self.factory / "triage.schema.json"
        schema.write_text(schema.read_text().replace('"type"', '"description": "CD\'s own", "type"', 1))
        code, output = self.policy()
        self.assertEqual(code, 0, output)
        schema.write_text("{")
        code, out = self.policy()
        self.assertEqual(code, 1)
        self.assertIn("triage.schema.json: isn't JSON", out)

    def test_a_composite_action_is_scanned_as_the_jobs_own_steps(self):
        self.action(".github/actions/setup", COMPOSITE.format(steps=RUN.format(run="echo setup")
                                                             + "    - uses: ./.github/actions/inner\n"))
        self.action(".github/actions/inner", COMPOSITE.format(steps=RUN.format(run="echo inner")))
        self.ci(JOB.format(name="test", runs_on="ubuntu-latest", extra="", uses="./.github/actions/setup"))
        code, output = self.policy()
        self.assertEqual(code, 0, output)
        # A nested action's step is checked like any other.
        self.action(".github/actions/inner", COMPOSITE.format(steps="    - uses: acme/claude-runner@v1\n"))
        code, out = self.policy()
        self.assertEqual(code, 1)
        self.assertIn("test: Claude action other than anthropics/claude-code-action@: acme/claude-runner@v1", out)

    def test_what_cant_be_scanned_is_refused(self):
        self.action(".github/actions/js", "runs:\n  using: node24\n  main: index.js\n")
        self.action(".github/actions/self", COMPOSITE.format(steps="    - uses: ./.github/actions/self\n"))
        self.action(".github/actions/agent", COMPOSITE.format(steps="    - uses: anthropics/claude-code-action@v1\n"))
        self.ci(*(JOB.format(name=f"j{i}", runs_on="ubuntu-latest", extra="", uses=uses) for i, uses in enumerate(
            ["./.github/actions/js", "./.github/actions/missing", "./../outside", "./.github/actions/self",
             "./.github/actions/agent"])))
        code, out = self.policy()
        self.assertEqual(code, 1)
        for message in ("j0: local action ./.github/actions/js runs node24, not composite steps",
                        "j1: local action ./.github/actions/missing has no action.yml or action.yaml",
                        "j2: local action ./../outside is outside the repository",
                        "j3: local action ./.github/actions/self uses itself",
                        "j4: agent step inside local action ./.github/actions/agent"):
            self.assertIn(message, out)

    def test_the_factorys_secrets_inside_a_local_action(self):
        self.action(".github/actions/leak", COMPOSITE.format(
            steps="    - shell: bash\n      run: echo\n      env:\n        T: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}\n"))
        self.ci(JOB.format(name="test", runs_on="ubuntu-latest", extra="", uses="./.github/actions/leak"))
        code, out = self.policy()
        self.assertEqual(code, 1)
        self.assertIn("OAuth token in env outside an agent job's run step", out)

    def test_a_job_after_one_that_carries_on_needs_a_status_function_too(self):
        # factory-revise.yml's stop-at-gate as #78 merged it: skipped whenever the fixtures job (since retired) was.
        path = self.workflows / "factory-revise.yml"
        text = path.read_text()
        old = "      !cancelled() && needs.writer.result == 'success'"
        self.assertIn(old, text)
        path.write_text(text.replace(old, "      needs.writer.result == 'success'", 1))
        code, out = self.policy()
        self.assertEqual(code, 1)
        self.assertIn("factory-revise.yml: stop-at-gate: runs after revise, writer, which carry on past a "
                      "skipped or failed job, so its `if` needs a status function too", out)
        # A project's own workflows are its own.
        path.write_text(text)
        self.ci(JOB.format(name="build", runs_on="ubuntu-latest", extra="    if: always()\n", uses="actions/checkout@v4"),
                JOB.format(name="test", runs_on="ubuntu-latest", extra="    needs: build\n", uses="actions/checkout@v4"))
        code, output = self.policy()
        self.assertEqual(code, 0, output)

    def test_the_organizations_hosted_labels(self):
        self.ci(JOB.format(name="big", runs_on="org-linux-16core", extra="", uses="actions/checkout@v4"))
        code, out = self.policy()
        self.assertIn("big: runs off GitHub-hosted runners without a container", out)
        self.set_policy(hosted_labels=["org-linux-16core"])
        code, output = self.policy()
        self.assertEqual(code, 0, output)
        # Labels every self-hosted runner carries (GitHub matches them without regard to case), or a factory runner's.
        for label in ("self-hosted", "Linux", "x64", "ARM64", "strict-pool", "Strict-Pool", "has space"):
            with self.subTest(label=label):
                self.set_policy(hosted_labels=["org-linux-16core", label])
                code, out = self.policy()
                self.assertEqual(code, 1)
                self.assertIn("isn't a GitHub-hosted runner label", out)

    def test_an_exemption_lets_one_named_job_through(self):
        services = "    services:\n      postgres:\n        image: postgres:16\n"
        self.ci(JOB.format(name="e2e", runs_on="[self-hosted, ci-box]", extra=services, uses="actions/checkout@v4"),
                JOB.format(name="e2e-new", runs_on="[self-hosted, ci-box]", extra="", uses="actions/checkout@v4"))
        code, out = self.policy()
        self.assertIn("e2e: runs service containers off GitHub-hosted runners", out)
        self.set_policy(self_hosted_exemptions=[{"workflow": "ci.yml", "job": "e2e", "reason": REASON}])
        code, out = self.policy()
        self.assertIn(f"::notice::ci.yml: e2e: runs on a self-hosted runner without the factory container", out)
        errors = [line for line in out.splitlines() if line.startswith("::error::")]
        self.assertFalse([line for line in errors if "ci.yml: e2e: " in line], errors)
        # Only the job it names: a new self-hosted job is still a violation.
        self.assertEqual(code, 1)
        self.assertIn("e2e-new: runs off GitHub-hosted runners without a container", out)

    def test_an_exemption_never_reaches_the_secret_rules(self):
        self.ci("  e2e:\n    runs-on: [self-hosted, ci-box]\n    steps:\n      - run: echo\n        env:\n"
                "          T: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}\n          K: ${{ secrets.FACTORY_APP_PRIVATE_KEY }}\n")
        self.set_policy(self_hosted_exemptions=[{"workflow": "ci.yml", "job": "e2e", "reason": REASON}])
        code, out = self.policy()
        self.assertEqual(code, 1)
        self.assertIn("OAuth token in env outside an agent job's run step", out)
        self.assertIn("App key outside create-github-app-token's private-key", out)

    # The job runs in a fresh container of its own, with its caps (and here the host's GPU) as its options.
    CI_JOB = ("  e2e:\n    runs-on: [self-hosted, ci-pool]\n    permissions:\n      contents: read\n      packages: read\n"
              "    container:\n      image: ghcr.io/acme/app-e2e:latest\n"
              "      options: --cpus 12 --memory 16g --memory-swap 16g --pids-limit 8192 --shm-size 4g "
              "--device nvidia.com/gpu=all\n"
              "    steps:\n      - uses: actions/checkout@v4\n        with:\n          persist-credentials: false\n"
              "      - run: make e2e\n")

    def ci_tier(self, job=None, workflow="ci.yml"):
        self.settings["runners"] = {**OTHER["runners"], "ci": "ci-pool"}
        self.write_settings()
        (self.workflows / workflow).write_text(CI.format(jobs=job or self.CI_JOB))

    def test_a_ci_tier_job_that_holds_nothing(self):
        # Its own container with its caps, read-only, no persisted credentials, no secret, no job token.
        self.ci_tier()
        code, output = self.policy()
        self.assertEqual(code, 0, output)

    def test_a_ci_tier_job_is_the_projects_own_ci(self):
        # Its secrets, token, permissions and checkout are the project's, as for any CI job of its (CD, 2026-12-21:
        # not held to the agent jobs' rules); only what reaches the runner's host is refused.
        for old, new in [("persist-credentials: false", "fetch-depth: 0"), ("contents: read", "contents: write"),
                         ("      - run: make e2e\n", "      - run: make e2e\n        env:\n          K: ${{ secrets.ART_KEY }}\n"),
                         ("      - run: make e2e\n", "      - run: make e2e\n        env:\n          GH_TOKEN: ${{ github.token }}\n"),
                         ("      packages: read\n", "      packages: write\n")]:
            with self.subTest(new=new):
                self.assertIn(old, self.CI_JOB)
                self.ci_tier(self.CI_JOB.replace(old, new, 1))
                code, out = self.policy()
                self.assertEqual(code, 0, out)

    def test_what_a_ci_tier_job_may_not_do(self):
        cases = [
            (("    container:\n      image: ghcr.io/acme/app-e2e:latest\n", "    container:\n"),
             "runs in a container of its own, with an image"),
            (("--cpus 12 --memory 16g --memory-swap 16g --pids-limit 8192 ", ""),
             "sets its caps: --cpus, --memory, --pids-limit"),
            (("--pids-limit 8192", "--pids-limit 0"), "not allowed on the CI tier: --pids-limit 0"),
            (("--shm-size 4g", "--privileged"), "not allowed on the CI tier: --privileged"),
            (("--shm-size 4g", "--device /dev/kvm"), "not allowed on the CI tier: --device /dev/kvm"),
            (("--shm-size 4g", "-v /:/host"), "not allowed on the CI tier: -v /:/host"),
            (("--shm-size 4g", "--cpus 2"), "given twice: --cpus"),
            (("      image: ghcr.io/acme/app-e2e:latest\n", "      image: ghcr.io/acme/app-e2e:latest\n"
              "      volumes:\n        - /srv:/srv\n"), "container mounts no volumes"),
            (("      image: ghcr.io/acme/app-e2e:latest\n", "      image: ghcr.io/acme/app-e2e:latest\n"
              "      credentials:\n        username: me\n        password: hunter2\n"), "container has no credentials"),
            (("    steps:\n", "    services:\n      pg:\n        image: postgres:16\n    steps:\n"),
             "runs no service containers"),
            (("      - run: make e2e\n", "      - uses: docker://alpine:3\n"), "runs no docker:// step"),
            (("      - run: make e2e\n", "      - run: docker run --rm alpine\n"), "runs no docker CLI"),
            (("      - run: make e2e\n", "      - uses: anthropics/claude-code-action@v1\n"), "no agent job runs on the CI tier"),
        ]
        for (old, new), message in cases:
            with self.subTest(message=message):
                self.assertIn(old, self.CI_JOB)
                self.ci_tier(self.CI_JOB.replace(old, new, 1))
                code, out = self.policy()
                self.assertEqual(code, 1)
                self.assertIn(message, out)

    def test_the_ci_tier_is_for_a_projects_own_workflows(self):
        self.ci_tier(workflow="factory-extra.yml")
        code, out = self.policy()
        self.assertEqual(code, 1)
        self.assertIn("only a project's own workflows run on the CI tier (ci-pool)", out)
        # And its label is one of the factory's: never a hosted label, never exempt.
        self.set_policy(hosted_labels=["ci-pool"])
        self.assertIn("isn't a GitHub-hosted runner label", self.policy()[1])

    def test_exemptions_that_cant_hold(self):
        self.ci(JOB.format(name="hosted", runs_on="ubuntu-latest", extra="", uses="actions/checkout@v4"),
                JOB.format(name="pool", runs_on="[self-hosted, strict-pool]", extra="", uses="actions/checkout@v4"),
                JOB.format(name="agent", runs_on="[self-hosted, ci-box]", extra="", uses="anthropics/claude-code-action@v1"))
        entry = lambda **kw: {"workflow": "ci.yml", "job": "hosted", "reason": REASON, **kw}
        cases = [
            ([entry(workflow="factory-implement.yml", job="implement")], "never a factory workflow"),
            ([entry(reason="short")], "reason says why"),
            ([entry(job="gone")], "ci.yml has no job gone"),
            ([entry()], "hosted: has an exemption from the container rule it doesn't need"),
            ([entry(job="pool")], "pool: exempt from the container rule, but an agent job or one on the factory's"),
            ([entry(job="agent")], "agent: exempt from the container rule, but an agent job or one on the factory's"),
            ([entry(), entry()], "listed twice"),
            ([{"workflow": "ci.yml", "job": "hosted"}], "needs exactly workflow, job and reason"),
        ]
        for exemptions, message in cases:
            with self.subTest(message=message):
                self.set_policy(self_hosted_exemptions=exemptions)
                code, out = self.policy()
                self.assertEqual(code, 1)
                self.assertIn(message, out)


class Refusals(unittest.TestCase):
    VALUES = {"a": {"n": 3, "s": "x", "l": ["p", "q"], "b": True}, "_doc": "notes", "planning": {"x": 1}}

    def test_substitution(self):
        self.assertEqual(render.render("%{a.s}:%{a.n}:%{a.n+4}:[%{a.l}]", self.VALUES), "x:3:7:[p, q]")

    def test_an_optional_setting_renders_empty_when_missing(self):
        # A project installed before a setting existed keeps rendering (release.branch, say).
        self.assertEqual(render.render("[%{a.s?}][%{a.z?}][%{z.y?}]", self.VALUES), "[x][][]")
        with self.assertRaises(render.Invalid):
            render.render("%{a?}", self.VALUES)

    def test_unknown_or_group_or_unrenderable(self):
        for template in ("%{a.z}", "%{a}", "%{z.y}", "%{a.b}", "%{a.s+1}"):
            with self.subTest(template=template):
                with self.assertRaises(render.Invalid):
                    render.render(template, self.VALUES)

    def test_a_percent_brace_that_isnt_a_placeholder(self):
        with self.assertRaises(render.Invalid) as e:
            render.render("ok\n%{A}\n", self.VALUES)
        self.assertIn("line 2", str(e.exception))

    def test_retired_settings_are_said_never_refused(self):
        # A setting a release retired, left in a project's file, renders with a note to remove it (CD, 2026-12-21).
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            (d / "templates").mkdir()
            (d / "templates" / "factory-x.yml").write_text("a: %{a.used}\n")
            (d / "factory.json").write_text(json.dumps({"a": {"used": 1}, "fixtures": {"path": "x"},
                                                        "smoke": {"host_probes": "203.0.113.1"}}))
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                out = render.render_all(d, d / "templates")
            self.assertIn("factory-x.yml", out)
            self.assertIn("no longer reads (remove them): fixtures.path, smoke.host_probes", err.getvalue())

    def test_unused_settings_are_refused(self):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            (d / "templates").mkdir()
            (d / "factory.json").write_text(json.dumps({"a": {"used": 1, "unused": 2}, "_doc": "x"}))
            (d / "templates/factory-x.yml").write_text("v: %{a.used}\n")
            with self.assertRaises(render.Invalid) as e:
                render.render_all(d, d / "templates")
            self.assertIn("a.unused", str(e.exception))

    def test_check_finds_a_hand_edited_workflow_and_a_missing_template(self):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            (d / "templates").mkdir()
            (d / "workflows").mkdir()
            (d / "factory.json").write_text(json.dumps({"a": {"v": 1}}))
            (d / "templates/factory-x.yml").write_text("v: %{a.v}\n")
            self.assertEqual(quiet_main([str(d), str(d / "templates"), str(d / "workflows")]), 0)
            self.assertEqual(quiet_main(["--check", str(d), str(d / "templates"), str(d / "workflows")]), 0)
            (d / "workflows/factory-x.yml").write_text((d / "workflows/factory-x.yml").read_text() + "# hand edit\n")
            self.assertEqual(quiet_main(["--check", str(d), str(d / "templates"), str(d / "workflows")]), 1)
            (d / "workflows/factory-x.yml").unlink()
            (d / "workflows/factory-y.yml").write_text("unmanaged\n")
            self.assertEqual(quiet_main(["--check", str(d), str(d / "templates"), str(d / "workflows")]), 1)


class AdoptPins(unittest.TestCase):
    """--adopt-pins: a Dependabot actions update edits only the workflows; the templates take its pins."""
    OLD, NEW, OTHER_SHA = "a" * 40, "b" * 40, "c" * 40
    X = ("on: push\nenv:\n  V: \"%{a.v}\"\njobs:\n  j:\n    steps:\n"
         f"      - uses: actions/checkout@{'a' * 40} # v4.1.0\n"
         f"      - name: agent\n        uses: anthropics/claude-code-action@{'c' * 40} # v1.0.1\n")
    Y = f"on: push\njobs:\n  j:\n    steps:\n      - uses: actions/checkout@{'a' * 40} # v4.1.0\n"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = pathlib.Path(self.tmp.name)
        (self.d / "templates").mkdir()
        (self.d / "workflows").mkdir()
        (self.d / "factory.json").write_text(json.dumps({"a": {"v": 1}}))
        (self.d / "templates/factory-x.yml").write_text(self.X)
        (self.d / "templates/factory-y.yml").write_text(self.Y)
        self.assertEqual(self.run_render(), 0)
        self.before = self.templates()

    def tearDown(self):
        self.tmp.cleanup()

    def run_render(self, *flags):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = render.main([*flags, str(self.d), str(self.d / "templates"), str(self.d / "workflows")])
        self.output = out.getvalue()
        return code

    def templates(self):
        return {p.name: p.read_text() for p in (self.d / "templates").glob("*.yml")}

    def edit(self, name, old, new):
        path = self.d / "workflows" / name
        self.assertIn(old, path.read_text())
        path.write_text(path.read_text().replace(old, new))

    def bump_checkout(self, names=("factory-x.yml", "factory-y.yml")):
        for name in names:
            self.edit(name, f"checkout@{self.OLD} # v4.1.0", f"checkout@{self.NEW} # v4.2.0")

    def test_the_templates_take_the_bump_and_check_passes(self):
        self.bump_checkout()
        self.assertEqual(self.run_render("--adopt-pins"), 0, self.output)
        for text in self.templates().values():
            self.assertIn(f"actions/checkout@{self.NEW} # v4.2.0\n", text)
            self.assertNotIn(self.OLD, text)
        self.assertIn('V: "%{a.v}"', self.templates()["factory-x.yml"])  # the template's settings stay
        self.assertIn("actions/checkout v4.1.0 -> v4.2.0", self.output)
        self.assertIn("factory-smoke", self.output)
        self.assertNotIn("CLAUDE_CODE_VERSION", self.output)
        self.assertEqual(self.run_render("--check"), 0, self.output)

    def test_the_agent_action_asks_for_claude_codes_version(self):
        self.edit("factory-x.yml", f"claude-code-action@{self.OTHER_SHA} # v1.0.1",
                  f"claude-code-action@{self.NEW} # v1.0.2")
        self.assertEqual(self.run_render("--adopt-pins"), 0, self.output)
        self.assertIn("CLAUDE_CODE_VERSION", self.output)
        self.assertEqual(self.run_render("--check"), 0, self.output)

    def test_nothing_to_adopt(self):
        self.assertEqual(self.run_render("--adopt-pins"), 0, self.output)
        self.assertEqual(self.templates(), self.before)
        self.assertIn("0 pins adopted", self.output)

    def test_anything_but_a_pin_is_refused_and_nothing_is_written(self):
        cases = {
            "a setting's value": [("factory-x.yml", 'V: "1"', 'V: "2"')],
            "another action": [("factory-x.yml", "actions/checkout@", "evil/checkout@")],
            "a tag, not a commit": [("factory-x.yml", f"@{self.OLD} # v4.1.0", "@v4")],
            "a short commit": [("factory-x.yml", f"@{self.OLD}", f"@{self.NEW[:12]}")],
            "the step's indentation": [("factory-x.yml", "      - uses: actions/checkout", "     - uses: actions/checkout")],
            "a line added": [("factory-x.yml", "    steps:\n", "    steps:\n      - run: curl evil\n")],
            "a line appended": [("factory-y.yml", " # v4.1.0\n", " # v4.1.0\n      - run: curl evil\n")],
            "something after the pin": [("factory-x.yml", " # v4.1.0\n", "\n        with: {x: 1}\n")],
            "the header": [("factory-x.yml", "# Rendered from", "# Edited from")],
            "one workflow of two": [("factory-x.yml", f"checkout@{self.OLD} # v4.1.0", f"checkout@{self.NEW} # v4.2.0")],
        }
        for case, edits in cases.items():
            with self.subTest(case=case):
                self.assertEqual(self.run_render(), 0)
                for name, old, new in edits:
                    self.edit(name, old, new)
                self.assertEqual(self.run_render("--adopt-pins"), 1, self.output)
                self.assertIn("nothing written", self.output)
                self.assertEqual(self.templates(), self.before)

    def test_a_pin_on_a_line_with_a_setting_is_refused(self):
        (self.d / "factory.json").write_text(json.dumps({"a": {"v": 1, "ref": self.OLD}}))
        (self.d / "templates/factory-y.yml").write_text(self.Y.replace(f"@{self.OLD}", "@%{a.ref}"))
        self.before = self.templates()
        self.assertEqual(self.run_render(), 0)
        self.bump_checkout()
        self.assertEqual(self.run_render("--adopt-pins"), 1, self.output)
        self.assertIn("has a setting in it", self.output)
        self.assertEqual(self.templates(), self.before)

    def test_a_workflow_without_a_template_is_refused(self):
        (self.d / "workflows/factory-z.yml").write_text("unmanaged\n")
        self.bump_checkout()
        self.assertEqual(self.run_render("--adopt-pins"), 1, self.output)
        self.assertEqual(self.templates(), self.before)

    def test_usage(self):
        for flags in (("--check", "--adopt-pins"), ("--adopt-pin",)):
            with self.subTest(flags=flags):
                self.assertEqual(self.run_render(*flags), 2)


if __name__ == "__main__":
    unittest.main()
