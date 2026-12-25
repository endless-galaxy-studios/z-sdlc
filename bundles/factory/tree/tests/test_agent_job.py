"""Tests for agent_job.sh: the scaffolding the agent jobs share. What it decides (which statuses bundle,
when the commits are refused, which files are frozen) and what it writes (the issue context, the MCP
config, the schema and advisor variables) must match what the workflows did inline before."""

import json
import os
import pathlib
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
APP = json.loads((FACTORY / "factory.json").read_text())["app"]
PROFILE = json.loads((FACTORY / "factory.json").read_text())["stack"]["profile"]
SCRIPT = FACTORY / "agent_job.sh"
NEEDS_JQ = unittest.skipUnless(shutil.which("jq"), "needs jq")


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


# What every stack profile has; a profile may add more (dotnet-node's excludes), and freeze copies all of it.
REQUIRED_PROFILE_FILES = ("Dockerfile", "install.sh", "services", "test-services.sh", "verify", "with-test-services")


def profile_files(factory, profile):
    """The files freeze copies from a profile: every one at its top level."""
    return sorted(p.name for p in (factory / "profiles" / profile).iterdir() if p.is_file())


class AgentJob(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.temp = self.root / "runner-temp"
        self.temp.mkdir()
        self.checks = self.root / "checks"
        self.files = {k: self.root / k for k in ("env", "output", "summary")}
        for f in self.files.values():
            f.write_text("")
        self.env = {**os.environ, "RUNNER_TEMP": str(self.temp), "CHECKS": str(self.checks),
                    "GITHUB_ENV": str(self.files["env"]), "GITHUB_OUTPUT": str(self.files["output"]),
                    "GITHUB_STEP_SUMMARY": str(self.files["summary"])}
        self.env.pop("CONTEXT7_API_KEY", None)

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, *args, script=SCRIPT, cwd=None, env=None):
        return subprocess.run(["bash", str(script), *args], cwd=cwd or self.root, env=env or self.env,
                              capture_output=True, text=True)

    def lines(self, name):
        return self.files[name].read_text().splitlines()


class Freeze(AgentJob):
    def test_freezes_scripts_guards_schemas_and_the_named_settings(self):
        r = self.run_script("freeze", "implement-sandbox.settings.json")
        self.assertEqual(r.returncode, 0, r.stderr)
        frozen = {p.name for p in self.checks.iterdir()}
        for name in ("agent_job.sh", "factory_branch.sh", "git_guard.sh", "session_log.sh", "run_metrics.py",
                     "implement_guard.py", "catalog.py", "gates.py", "implement.schema.json", "plan.schema.json",
                     "implement-sandbox.settings.json", "factory.json", "defaults.json", "stages.json", "settings.py",
                     "profiles"):
            self.assertIn(name, frozen)
        # Only the named settings: a planning stage builds its own settings file at that path.
        self.assertNotIn("planning-sandbox.settings.json", frozen)
        self.assertEqual(stat.S_IMODE(self.checks.stat().st_mode), 0o700)
        self.assertTrue(os.access(self.checks / "git_guard.sh", os.X_OK))
        # The scripts the workspace step installs at /opt/factory from the frozen copy (agent_job.sh's $here is
        # $CHECKS in a stage): a file workspace installs that freeze doesn't copy stops every agent job.
        for name in ("with-browser", "verify-gates", "merge-default"):
            self.assertTrue(os.access(self.checks / name, os.X_OK), name)
        script = (FACTORY / "agent_job.sh").read_text()
        workspace = script.split("\n  workspace)\n", 1)[1].split("\n    ;;\n", 1)[0]
        for name in re.findall(r'install -D -m \d+ "\$here/([^"$]+)"', workspace):
            self.assertTrue((self.checks / name).exists(), f"workspace installs {name}, which freeze doesn't copy")
        # The project's stack profile, at the same path as in the repository: its services list among it, which
        # the sandbox check reads out of the agent's reach.
        profile = self.checks / "profiles" / PROFILE
        self.assertEqual(sorted(p.name for p in profile.iterdir()), profile_files(FACTORY, PROFILE))
        for name in ("install.sh", "test-services.sh", "verify", "with-test-services"):
            self.assertTrue(os.access(profile / name, os.X_OK), name)
        self.assertEqual(stat.S_IMODE((self.checks / "run_metrics.py").stat().st_mode), 0o644)
        # The production tier's settings, which the guard's fallback_paths reads beside it.
        if (FACTORY / "production" / "config.json").is_file():
            self.assertTrue((self.checks / "production" / "config.json").is_file())

    def test_freezes_every_shipped_profile_whole(self):
        # Each profile the bundle ships, not only this project's: a file added to one (dotnet-node's excludes, say)
        # is caught wherever the tests run, not only in the projects on that profile.
        for name in sorted(p.name for p in (FACTORY / "profiles").iterdir() if p.is_dir()):
            with self.subTest(profile=name):
                self.assertLessEqual(set(REQUIRED_PROFILE_FILES), set(profile_files(FACTORY, name)))
                tree = self.root / f"tree-{name}"
                shutil.copytree(FACTORY, tree, ignore=shutil.ignore_patterns("tests", "host", "__pycache__"))
                config = json.loads((tree / "factory.json").read_text())
                config["stack"]["profile"] = name
                (tree / "factory.json").write_text(json.dumps(config))
                checks = self.root / f"checks-{name}"
                r = self.run_script("freeze", script=tree / "agent_job.sh", env={**self.env, "CHECKS": str(checks)})
                self.assertEqual(r.returncode, 0, r.stderr)
                frozen = checks / "profiles" / name
                self.assertEqual(sorted(p.name for p in frozen.iterdir()), profile_files(FACTORY, name))
                for p in frozen.iterdir():
                    self.assertEqual(p.read_bytes(), (FACTORY / "profiles" / name / p.name).read_bytes(), p.name)

    def test_a_missing_named_file_fails(self):
        self.assertNotEqual(self.run_script("freeze", "no-such.settings.json").returncode, 0)

    def test_knowledge_map_puts_the_shortcut_in_the_workspace(self):
        self.assertEqual(self.run_script("freeze").returncode, 0)
        ws = self.root / "ws"
        ws.mkdir()
        r = self.run_script("knowledge-map", script=self.checks / "agent_job.sh", env={**self.env, "GITHUB_WORKSPACE": str(ws)})
        self.assertEqual(r.returncode, 0, r.stderr)
        # A workspace without the knowledge files gets no shortcut: the skills' own lookup applies.
        self.assertFalse((ws / ".factory/knowledge.json").exists())
        if (self.checks / "knowledge/dispatch.json").is_file():
            # A checkout with the repository's own knowledge gets what the snapshot has.
            full = self.root / "ws-full"
            shutil.copytree(FACTORY.parents[1] / "ops/sdlc/knowledge", full / "ops/sdlc/knowledge", symlinks=True)
            r = self.run_script("knowledge-map", script=self.checks / "agent_job.sh",
                                env={**self.env, "GITHUB_WORKSPACE": str(full)})
            self.assertEqual(r.returncode, 0, r.stderr)
            installed = json.loads((full / ".factory/knowledge.json").read_text())
            frozen = json.loads((self.checks / "knowledge/dispatch.json").read_text())
            self.assertEqual(installed, frozen)

    def test_freezes_the_knowledge_files_and_map(self):
        # The default branch's knowledge, for the knowledge record after the agent: the list, and the map when there is one.
        r = self.run_script("freeze")
        self.assertEqual(r.returncode, 0, r.stderr)
        base = FACTORY.parents[1] / "ops/sdlc/knowledge"
        listed = (self.checks / "knowledge/files").read_text().split()
        self.assertEqual(listed, sorted(str(p.relative_to(base)) for p in base.rglob("*") if p.is_file() and not p.is_symlink())
                         if base.is_dir() else [])
        self.assertEqual((self.checks / "knowledge/agent-context-map.yaml").is_file(), (base / "agent-context-map.yaml").is_file())


@NEEDS_JQ
class Mcp(AgentJob):
    def test_no_key_stops_the_stage(self):
        # The key is required: a keyless Context7 shares a monthly quota that runs out.
        for env in (self.env, {**self.env, "CONTEXT7_API_KEY": ""}):
            r = self.run_script("mcp", env=env)
            self.assertEqual(r.returncode, 1)
            self.assertIn("CONTEXT7_API_KEY isn't set", r.stderr)
            self.assertEqual(r.stdout, "")
            self.assertFalse((self.temp / "factory-mcp.json").exists())
            self.assertEqual(self.lines("env"), [])

    def test_context7_with_a_key_names_the_variable_never_the_value(self):
        r = self.run_script("mcp", env={**self.env, "CONTEXT7_API_KEY": "ctx7sk-secret"})
        self.assertEqual(r.returncode, 0, r.stderr)
        cfg = self.temp / "factory-mcp.json"
        self.assertEqual(r.stdout.strip(), str(cfg))
        self.assertEqual(self.lines("env"), [f"FACTORY_MCP_CONFIG={cfg}"])
        text = cfg.read_text()
        self.assertNotIn("ctx7sk-secret", text)
        self.assertEqual(json.loads(text)["mcpServers"]["context7"]["headers"],
                         {"CONTEXT7_API_KEY": "${CONTEXT7_API_KEY}"})


@NEEDS_JQ
class Schema(AgentJob):
    def test_sets_the_stage_variable(self):
        for name, var in (("implement", "FACTORY_IMPLEMENT_SCHEMA"), ("revise-doc", "FACTORY_REVISE_DOC_SCHEMA"),
                          ("triage", "FACTORY_TRIAGE_SCHEMA")):
            self.files["env"].write_text("")
            r = self.run_script("schema", name)
            self.assertEqual(r.returncode, 0, r.stderr)
            key, _, value = self.lines("env")[0].partition("=")
            self.assertEqual(key, var)
            self.assertEqual(json.loads(value), json.loads((FACTORY / f"{name}.schema.json").read_text()))
            self.assertNotIn("\n", value)

    def test_writes_an_apostrophe_as_an_escape(self):
        # claude_args wraps the schema in single quotes: an apostrophe is written as \u0027, the same JSON. The action
        # splits claude_args with shell-quote, which reads single quotes as POSIX shlex does (a backslash in them is
        # literal), so shlex stands in for it here; shell-quote 1.8.4 itself was checked by hand (2026-12-13).
        d = self.root / "factory"
        d.mkdir()
        shutil.copy(SCRIPT, d)
        schema = {"description": "the agent's result, CD's words", "properties": {"a": {"enum": ["it's"]}}}
        (d / "quoted.schema.json").write_text(json.dumps(schema))
        r = self.run_script("schema", "quoted", script=d / "agent_job.sh")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        key, _, value = self.lines("env")[0].partition("=")
        self.assertEqual(key, "FACTORY_QUOTED_SCHEMA")
        self.assertNotIn("'", value)
        self.assertEqual(json.loads(value), schema)
        args = shlex.split(f"--model x\n--json-schema '{value}'\n--max-turns 3")
        self.assertEqual(json.loads(args[args.index("--json-schema") + 1]), schema)

    def test_refuses_a_schema_that_isnt_json(self):
        d = self.root / "factory"
        d.mkdir()
        shutil.copy(SCRIPT, d)
        (d / "bad.schema.json").write_text('{"description": ')
        r = self.run_script("schema", "bad", script=d / "agent_job.sh")
        self.assertEqual(r.returncode, 1)
        self.assertIn("bad.schema.json isn't JSON", r.stdout)
        self.assertEqual(self.lines("env"), [])

    def test_refuses_a_path(self):
        self.assertEqual(self.run_script("schema", "../implement").returncode, 1)


class Advisor(AgentJob):
    def test_values(self):
        for value, expected in (("none", ["FACTORY_ADVISOR=opus", "CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1"]),
                                ("opus", ["FACTORY_ADVISOR=opus"]), ("fable", ["FACTORY_ADVISOR=fable"])):
            self.files["env"].write_text("")
            r = self.run_script("advisor", value)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(self.lines("env"), expected)

    def test_unknown(self):
        r = self.run_script("advisor", "auto")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.lines("env"), [])


@NEEDS_JQ
class IssueContext(AgentJob):
    ISSUE = {"number": 7, "title": "A title", "body": "Body with <!-- a marker --> and @someone",
             "author": {"login": "cd"}, "labels": [{"name": "factory:triage"}, {"name": "bug"}],
             "state": "OPEN", "url": "https://github.com/o/r/issues/7"}
    CD = {"login": "cd", "id": 42, "type": "User"}
    # The REST comments: CD (a private organization member, so CONTRIBUTOR to the workflow token), someone who isn't a
    # collaborator, and a bot. Only people.py's check decides `cd`.
    API = {
        "repos/o/r/issues/7/comments": [
            {"id": 11, "user": CD, "author_association": "CONTRIBUTOR", "created_at": "2026-10-12T00:00:00Z",
             "body": "a reply"},
            {"id": 12, "user": {"login": "x", "id": 9, "type": "User"}, "author_association": "NONE",
             "created_at": "2026-10-12T01:00:00Z", "body": "a stranger"},
            {"id": 13, "user": {"login": "app[bot]", "id": 5, "type": "Bot"}, "author_association": "NONE",
             "created_at": "2026-10-12T02:00:00Z", "body": "the factory"}],
        "repos/o/r/collaborators/cd/permission": {"permission": "admin"},
        # What the handler's ledger reader (reply_state.py claimed) reads on every start: the issue and its open PRs.
        "repos/o/r/issues/7": {"number": 7, "state": "open", "body": "", "labels": [{"name": "factory:triage"}],
                               "pull_request": None, "user": CD},
        "repos/o/r/pulls": [],
    }
    COMMENTS = [
        {"id": 11, "author": "cd", "cd": True, "created_at": "2026-10-12T00:00:00Z", "body": "a reply"},
        {"id": 12, "author": "x", "cd": False, "created_at": "2026-10-12T01:00:00Z", "body": "a stranger"},
        {"id": 13, "author": "app[bot]", "cd": False, "created_at": "2026-10-12T02:00:00Z", "body": "the factory"}]

    def setUp(self):
        super().setUp()
        from test_revise_gate import FAKE_GH
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        fixture = self.root / "issue-fixture.json"
        fixture.write_text(json.dumps(self.ISSUE))
        self.api = self.root / "api-fixture.json"
        self.api.write_text(json.dumps(self.API))
        (bin_dir / "gh-api").write_text(FAKE_GH)
        (bin_dir / "gh-api").chmod(0o755)
        gh = bin_dir / "gh"
        gh.write_text(f'#!/usr/bin/env bash\nif [ "$1 $2" = "issue view" ]; then cat "{fixture}"; '
                      f'else exec "{bin_dir}/gh-api" "$@"; fi\n')
        gh.chmod(0o755)
        self.workspace = self.root / "ws"
        self.workspace.mkdir()
        self.env.update(PATH=f"{bin_dir}:{self.env['PATH']}", ISSUE_NUMBER="7", GITHUB_REPOSITORY="o/r",
                        GITHUB_WORKSPACE=str(self.workspace), FAKE_GH_FIXTURE=str(self.api),
                        FAKE_GH_LOG=str(self.root / "gh.log"))

    def context(self):
        return json.loads((self.workspace / ".factory/issue-context.json").read_text())

    def test_the_context(self):
        r = self.run_script("issue-context", "abc123")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.context(), {
            "repo": "o/r", "base": "abc123",
            "issue": {"number": 7, "title": "A title", "body": "Body with <!-- a marker --> and @someone",
                      "author": "cd", "labels": ["factory:triage", "bug"], "state": "OPEN",
                      "url": "https://github.com/o/r/issues/7"},
            "comments": self.COMMENTS, "questions": None, "answers": []})
        self.assertEqual(list(self.context()), ["repo", "base", "issue", "comments", "questions", "answers"])
        self.assertEqual(json.loads((self.temp / "issue.json").read_text()), self.ISSUE)

    def test_every_stage_with_an_agent_on_an_issue_gives_it_this(self):
        # Revise wrote the issue's title and body only, so "do what I decided on the issue" pointed at nothing.
        for name, call in (("factory-implement.yml", 'issue-context "$base"'), ("factory-plan.yml", 'issue-context "$base"'),
                           ("factory-revise.yml", 'issue-context "$BASE"'), ("factory-revise-doc.yml", 'issue-context "$BASE"')):
            text = (FACTORY / "templates" / name).read_text()
            self.assertIn(f'"$CHECKS/agent_job.sh" {call}', text, name)
            self.assertNotIn('> "$GITHUB_WORKSPACE/.factory/issue-context.json"', text, name)

    def test_with_a_deliverable(self):
        r = self.run_script("issue-context", "abc123", "D12a")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(list(self.context()),
                         ["repo", "base", "deliverable", "issue", "comments", "questions", "answers"])
        self.assertEqual(self.context()["deliverable"], "D12a")

    def test_issue_comments(self):
        r = self.run_script("issue-comments")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout), self.COMMENTS)

    def test_the_waiting_question_and_cds_picks(self):
        # The App's question (by its user ID, which the agent's copy of the comments leaves out), then CD's pick.
        sys.path.insert(0, str(FACTORY))
        import markers
        app = {"login": APP["login"] + "[bot]", "id": APP["user_id"], "type": "Bot"}
        line = markers.marker("questions", {"v": 1, "stage": "plan", "questions": [
            {"id": "q1", "found": "", "ask": "Which?", "options": [
                {"code": "1a", "label": "CSV", "consequence": "Simple.", "recommended": True},
                {"code": "1b", "label": "JSON", "consequence": "Nested."}]}]})
        api = dict(self.API, **{"repos/o/r/issues/7/comments": self.API["repos/o/r/issues/7/comments"] + [
            {"id": 14, "user": app, "created_at": "2026-10-12T03:00:00Z",
             "body": f"<!-- factory-stage: plan -->\n{line}\n**Planning stopped for your input.**"},
            {"id": 15, "user": self.CD, "created_at": "2026-10-12T04:00:00Z", "body": "1b, nested please"},
            {"id": 16, "user": {"login": "x", "id": 9, "type": "User"}, "created_at": "2026-10-12T05:00:00Z",
             "body": "1a"}]})
        self.api.write_text(json.dumps(api))
        r = self.run_script("issue-context", "abc123")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        context = self.context()
        self.assertEqual((context["questions"]["comment"], context["questions"]["stage"]), (14, "plan"))
        self.assertEqual(context["answers"], [{"reply": 15, "question": "q1", "option": "1b", "label": "JSON",
                                               "text": "nested please"}])
        self.assertNotIn("user", context["comments"][0])
        # Triage's context reads the same file.
        (self.temp / "asked.json").unlink(missing_ok=True)
        r = self.run_script("issue-comments", str(self.temp / "asked.json"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads((self.temp / "asked.json").read_text())["answers"], context["answers"])

    def test_a_restart_reads_the_handlers_claim(self):
        # The stage the reply handler restarted for CD's continue (REPLY_CLAIM): CD asked back on the issue ("1b? what
        # would that cost"), then answered "1a, go ahead" on the code PR, which the claim took. The context carries the
        # claimed reply, and this stop's picks are its alone.
        sys.path.insert(0, str(FACTORY))
        import markers
        app = {"login": APP["login"] + "[bot]", "id": APP["user_id"], "type": "Bot"}
        line = markers.marker("questions", {"v": 1, "stage": "plan", "questions": [
            {"id": "q1", "found": "", "ask": "Which?", "options": [
                {"code": "1a", "label": "CSV", "consequence": "Simple.", "recommended": True},
                {"code": "1b", "label": "JSON", "consequence": "Nested."}]}]})
        claim = markers.marker("replies", {"v": 1, "from": "2026-10-12T00:00:00Z", "action": "continue",
                                           "replies": {"comment": [21]}})
        issue_thread = self.API["repos/o/r/issues/7/comments"] + [
            {"id": 14, "user": app, "created_at": "2026-10-12T03:00:00Z",
             "body": f"<!-- factory-stage: plan -->\n{line}\n**Planning stopped for your input.**"},
            {"id": 15, "user": self.CD, "created_at": "2026-10-12T04:00:00Z", "body": "1b? what would that cost"}]
        api = dict(self.API, **{
            "repos/o/r/issues/7/comments": issue_thread,
            # The issue's open PR and its thread, which the ledger reader reads too.
            "repos/o/r/pulls": [{"number": 40, "head": {"ref": "factory/7-impl", "sha": "c" * 40,
                                                        "repo": {"full_name": "o/r"}},
                                 "draft": True, "labels": [], "user": {"id": APP["user_id"]}}],
            "repos/o/r/issues/40/comments": [
                {"id": 21, "user": self.CD, "created_at": "2026-10-12T05:00:00Z", "body": "1a, go ahead"},
                {"id": 22, "user": app, "created_at": "2026-10-12T05:01:00Z", "body": f"{claim}\nContinuing."}],
            "repos/o/r/pulls/40/reviews": [], "repos/o/r/pulls/40/comments": []})
        self.api.write_text(json.dumps(api))
        self.env["REPLY_CLAIM"] = "22"
        r = self.run_script("issue-context", "abc123")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        context = self.context()
        self.assertEqual([(c["id"], c["on"], c["body"]) for c in context["claimed"]], [(21, 40, "1a, go ahead")])
        self.assertEqual(context["answers"], [{"reply": 21, "question": "q1", "option": "1a", "label": "CSV",
                                               "text": "go ahead"}])
        # Triage's reads the same file.
        r = self.run_script("issue-comments", str(self.temp / "asked.json"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads((self.temp / "asked.json").read_text())["claimed"], context["claimed"])
        # A claim that can't be read writes no context: the stage never starts on part of an answer.
        (self.workspace / ".factory/issue-context.json").unlink()
        self.env["REPLY_CLAIM"] = "99"
        r = self.run_script("issue-context", "abc123")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("claim 99", r.stderr)
        self.assertFalse((self.workspace / ".factory/issue-context.json").exists())

    @unittest.skipUnless(shutil.which("jq"), "needs jq")
    def test_triage_takes_the_same_comments(self):
        import re
        import yaml
        step = [s for s in yaml.safe_load((FACTORY.parent / "workflows" / "factory-triage.yml").read_text())
                ["jobs"]["triage"]["steps"] if s.get("name") == "Fetch issue context"][0]["run"]
        self.assertIn('.github/factory/agent_job.sh issue-comments "$RUNNER_TEMP/asked.json" > '
                      '"$RUNNER_TEMP/issue-comments.json"', step)
        program = re.search(r"--slurpfile a \"\$RUNNER_TEMP/asked.json\" '(.*?)' >", step, re.S).group(1)
        self.assertIn("--json number,title,labels,body", step)
        (self.temp / "issue.json").write_text(json.dumps(self.ISSUE))
        (self.temp / "open.json").write_text(json.dumps([
            {"number": 7, "title": "A title", "labels": [], "body": "this one"},
            {"number": 8, "title": "Other", "labels": [{"name": "bug"}], "body": "é" * 601},
            {"number": 9, "title": "Empty", "labels": [], "body": None}]))
        (self.temp / "issue-comments.json").write_text(json.dumps(self.COMMENTS))
        (self.temp / "asked.json").write_text(json.dumps({"questions": None, "answers": []}))
        r = subprocess.run(["jq", "-n", "--slurpfile", "i", str(self.temp / "issue.json"), "--slurpfile", "o",
                            str(self.temp / "open.json"), "--slurpfile", "c", str(self.temp / "issue-comments.json"),
                            "--slurpfile", "a", str(self.temp / "asked.json"),
                            program], env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        context = json.loads(r.stdout)
        self.assertEqual(context["comments"], self.COMMENTS)
        self.assertEqual((context["questions"], context["answers"]), (None, []))
        # Each other open issue's body too, cut to 600 characters, so triage judges a duplicate on more than its title.
        self.assertEqual(context["related_open_issues"], [
            {"number": 8, "title": "Other", "labels": ["bug"], "body": "é" * 600 + "…"},
            {"number": 9, "title": "Empty", "labels": [], "body": ""}])
        self.assertEqual(context["issue"]["author"], "cd")
        self.assertNotIn("claimed", context)
        # A restart for the handler's claim: its replies go with the context.
        claimed = [{"kind": "comment", "id": 21, "on": 40, "created_at": "2026-10-12T05:00:00Z", "body": "1a",
                    "author": "cd"}]
        (self.temp / "asked.json").write_text(json.dumps({"questions": None, "answers": [], "claimed": claimed}))
        r = subprocess.run(["jq", "-n", "--slurpfile", "i", str(self.temp / "issue.json"), "--slurpfile", "o",
                            str(self.temp / "open.json"), "--slurpfile", "c", str(self.temp / "issue-comments.json"),
                            "--slurpfile", "a", str(self.temp / "asked.json"),
                            program], env=self.env, capture_output=True, text=True)
        self.assertEqual(json.loads(r.stdout)["claimed"], claimed)

    def test_a_failed_check_writes_no_context(self):
        api = dict(self.API, **{"repos/o/r/collaborators/cd/permission": [1]})
        self.api.write_text(json.dumps(api))
        r = self.run_script("issue-context", "abc123")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("::error::people.py", r.stderr)
        self.assertFalse((self.workspace / ".factory/issue-context.json").exists())


class Repo(AgentJob):
    """A clone with origin removed and its hooks hashed, as an agent job has before the agent."""

    def setUp(self):
        super().setUp()
        src = self.root / "src"
        src.mkdir()
        git("init", "-q", "-b", "main", cwd=src)
        (src / "a.txt").write_text("a\n")
        git("add", "-A", cwd=src)
        git("-c", "user.name=t", "-c", "user.email=t@e", "commit", "-q", "-m", "base", cwd=src)
        self.repo = self.root / "ws"
        git("clone", "-q", "--no-local", str(src), str(self.repo), cwd=self.root)
        git("remote", "remove", "origin", cwd=self.repo)
        git("config", "user.name", APP["login"], cwd=self.repo)
        git("config", "user.email", f"{APP['user_id']}+{APP['login']}@users.noreply.github.com", cwd=self.repo)
        self.checks.mkdir(mode=0o700)
        self.base = git("rev-parse", "HEAD", cwd=self.repo).strip()
        self.bundle = self.temp / "implement" / "implement.bundle"
        # bundle runs leftovers.py with the job image's interpreter by path: the copy under test names this one.
        tree = self.root / "tree"
        tree.mkdir()
        (tree / "agent_job.sh").write_text(SCRIPT.read_text().replace("/usr/local/bin/python3", sys.executable))
        shutil.copy(FACTORY / "leftovers.py", tree / "leftovers.py")
        self.patched = tree / "agent_job.sh"

    def commit(self, name="b.txt"):
        (self.repo / name).write_text("b\n")
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "-m", "work", cwd=self.repo)

    def bundle_run(self, status, *publishing):
        return self.run_script("bundle", self.base, str(self.bundle), status, *publishing, script=self.patched,
                               cwd=self.repo)


class Bundle(Repo):
    def test_a_publishing_status_bundles_the_commits(self):
        self.commit()
        r = self.bundle_run("done", "done", "escalated", "awaiting-approval")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.lines("output"), ["bundle=yes"])
        self.assertEqual(self.lines("summary"), ["Commits since the base: 1"])
        self.assertEqual(stat.S_IMODE(self.bundle.parent.stat().st_mode), 0o700)
        heads = git("bundle", "list-heads", str(self.bundle), cwd=self.repo)
        self.assertIn(git("rev-parse", "HEAD", cwd=self.repo).strip(), heads)

    def test_a_status_that_doesnt_publish_bundles_nothing(self):
        self.commit()
        for status in ("needs-input", "failed", "rescope"):
            r = self.bundle_run(status, "done", "escalated", "awaiting-approval")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(self.bundle.exists())
        self.assertEqual(self.lines("output"), [])

    def test_a_publishing_status_without_a_commit_is_refused(self):
        r = self.bundle_run("escalated", "done", "escalated")
        self.assertEqual(r.returncode, 1)
        self.assertIn("::error::status escalated but the agent made no commit", r.stdout)
        self.assertFalse(self.bundle.exists())
        self.assertEqual(self.lines("summary"), ["Commits since the base: 0"])

    # revise's call: done may come back with no commit (an answer to CD's question), the others may not.
    REVISE = ("done?", "escalated", "awaiting-approval")

    def test_an_answer_with_no_commit_ends_with_no_bundle(self):
        r = self.bundle_run("done", *self.REVISE)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("::error::", r.stdout)
        self.assertFalse(self.bundle.exists())
        self.assertEqual(self.lines("output"), [])
        self.assertEqual(self.lines("summary"), ["Commits since the base: 0"])

    def test_a_status_marked_so_still_bundles_its_commits(self):
        self.commit()
        r = self.bundle_run("done", *self.REVISE)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.lines("output"), ["bundle=yes"])
        self.assertIn(git("rev-parse", "HEAD", cwd=self.repo).strip(),
                      git("bundle", "list-heads", str(self.bundle), cwd=self.repo))

    def test_an_answer_that_left_changes_is_refused(self):
        # No commit and a dirty tree is a commit the agent forgot, not an answer.
        (self.repo / "a.txt").write_text("changed\n")
        r = self.bundle_run("done", *self.REVISE)
        self.assertEqual(r.returncode, 1)
        self.assertIn("::error::status done but the agent left changes to tracked files uncommitted:", r.stdout)
        self.assertFalse(self.bundle.exists())

    def test_only_the_marked_status_may_come_back_empty(self):
        for status in ("escalated", "awaiting-approval"):
            with self.subTest(status=status):
                r = self.bundle_run(status, *self.REVISE)
                self.assertEqual(r.returncode, 1)
                self.assertIn(f"::error::status {status} but the agent made no commit", r.stdout)
        # The mark belongs to the publishing list: an agent's status of done? is no status there.
        r = self.bundle_run("done?", "done", "escalated")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.lines("output"), [])

    def test_each_workflows_call_as_rendered(self):
        # Only revise marks a status; implement's done with no commit still fails, as does every other caller's.
        calls = {}
        for wf in sorted((FACTORY.parent / "workflows").glob("factory-*.yml")):
            lines = wf.read_text().splitlines()
            for i, line in enumerate(lines):
                if '/agent_job.sh" bundle ' in line:
                    text = line
                    while text.endswith("\\"):
                        i += 1
                        text = text[:-1] + lines[i]
                    args = shlex.split(text)
                    calls.setdefault(wf.name, []).append(args[args.index("bundle") + 4:])
        self.assertEqual(sorted(calls), ["factory-implement.yml", "factory-plan.yml", "factory-revise-doc.yml",
                                         "factory-revise.yml"])
        # revise's three: a resolve publishes only done; a revision that merged first must push its merge; any other
        # revision may come back with no commit.
        self.assertEqual(calls["factory-revise.yml"], [["done"], ["done", "escalated", "awaiting-approval"],
                                                       list(self.REVISE)])
        # revise-doc's two: a resolve publishes only a document ready for approval again; a revision either way.
        self.assertEqual(calls["factory-revise-doc.yml"], [["awaiting-approval"], ["awaiting-approval", "escalated"]])
        calls = {wf: c[-1] for wf, c in calls.items()}
        # Implement's list is an array its step sets: the publishing statuses, or needs-input alone when the agent
        # asked after committing work (CD, 2026-12-22), which a question with nothing committed never bundles.
        self.assertEqual(calls["factory-implement.yml"], ["${publishing[@]}"])
        text = (FACTORY.parent / "workflows" / "factory-implement.yml").read_text()
        self.assertIn("publishing=(done escalated unfinished awaiting-approval)", text)
        guard = text.split("publishing=(done escalated unfinished awaiting-approval)", 1)[1].split("publishing=(needs-input)", 1)[0]
        self.assertIn('if [ "$status" = needs-input ]', guard)
        self.assertIn('rev-list --count "$BASE..HEAD")" -gt 0 ]', guard)
        calls["factory-implement.yml"] = ["done", "escalated", "unfinished", "awaiting-approval"]
        self.assertEqual([wf for wf, statuses in calls.items() if any(s.endswith("?") for s in statuses)],
                         ["factory-revise.yml"])
        r = self.bundle_run("done", *calls["factory-implement.yml"])
        self.assertEqual(r.returncode, 1)
        self.assertIn("::error::status done but the agent made no commit", r.stdout)
        self.assertFalse(self.bundle.exists())

    def test_a_question_after_committed_work_is_bundled_and_never_refused(self):
        # needs-input, which implement passes only when the agent committed before asking: the commits are bundled for
        # the writer, and a tracked change left uncommitted is a warning, never the question's loss.
        self.commit()
        (self.repo / "a.txt").write_text("changed\n")
        r = self.bundle_run("needs-input", "needs-input")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("::warning::the agent asked with changes to tracked files uncommitted; they're not published:\n  a.txt",
                      r.stdout)
        self.assertTrue(self.bundle.exists())
        # The question's comment names it too: nothing publishes or keeps it.
        self.assertEqual(self.lines("output"), ['leftovers={"n":0,"paths":[],"kept":0,"edits":["a.txt"]}', "bundle=yes"])

    def test_a_question_before_any_commit_names_what_it_left(self):
        (self.repo / "a.txt").write_text("changed\n")
        (self.repo / "new.txt").write_text("new\n")
        r = self.bundle_run("needs-input", "needs-input?")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(self.bundle.exists())
        self.assertEqual(self.lines("output"), ['leftovers={"n":1,"paths":["new.txt"],"kept":1,"edits":["a.txt"]}'])

    def test_uncommitted_changes_are_refused_after_bundling(self):
        self.commit()
        (self.repo / "a.txt").write_text("changed\n")
        (self.repo / "new.txt").write_text("new\n")
        r = self.bundle_run("split", "awaiting-approval", "escalated", "split")
        self.assertEqual(r.returncode, 1)
        self.assertIn("::error::status split but the agent left changes to tracked files uncommitted:\n  a.txt\n",
                      r.stdout)
        # The untracked file is named apart and kept: only the tracked change fails the result.
        self.assertNotIn("new.txt", r.stdout.split("uncommitted:")[1])
        # The bundle stays, so the commits can be uploaded for CD; publish won't run.
        self.assertTrue(self.bundle.exists())
        self.assertEqual(self.lines("output"), ['leftovers={"n":1,"paths":["new.txt"],"kept":1}', "bundle=yes",
                                                "incomplete=yes"])


    def test_the_sandboxs_empty_placeholders_are_removed_before_the_check(self):
        self.commit()
        # workspace excluded them before the agent started.
        self.assertEqual(self.run_script("excludes", "dotnet-node", cwd=self.repo).returncode, 0)
        for name in (".bashrc", ".gitconfig", ".zshrc", ".vscode"):
            (self.repo / name).write_text("")
        (self.repo / ".idea").mkdir()
        r = self.bundle_run("done", "done")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("removed the sandbox's empty placeholder .bashrc", r.stdout)
        self.assertIn("removed the sandbox's empty placeholder .vscode\n", r.stdout)
        self.assertIn("removed the sandbox's empty placeholder .idea/", r.stdout)
        self.assertFalse((self.repo / ".bashrc").exists())
        # One with content is left in place and named as a leftover, though the exclude hides it from git status; it
        # never stops the result.
        (self.repo / ".profile").write_text("export X=1\n")
        (self.repo / ".idea").mkdir()
        (self.repo / ".idea" / "workspace.xml").write_text("<x/>")
        (self.repo / ".zshrc").symlink_to("/dev/null")
        r = self.bundle_run("done", "done")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for name in (".profile", ".idea", ".zshrc"):
            self.assertIn(f"\n  {name}\n", r.stdout)
        self.assertTrue((self.repo / ".zshrc").is_symlink())

    def test_one_the_project_ignores_isnt_the_checks(self):
        (self.repo / ".gitignore").write_text(".idea/\n")
        git("add", ".gitignore", cwd=self.repo)
        git("commit", "-q", "-m", "ignore", cwd=self.repo)
        self.assertEqual(self.run_script("excludes", "dotnet-node", cwd=self.repo).returncode, 0)
        (self.repo / ".idea").mkdir()
        (self.repo / ".idea" / "workspace.xml").write_text("<x/>")
        with open(self.repo / ".git/info/exclude", "a") as f:
            f.write("::warning::planted\n")
        r = self.bundle_run("done", "done")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("::warning", r.stdout)


class Excludes(Repo):
    MOUNTS = ["/.bash_profile", "/.bashrc", "/.gitconfig", "/.profile", "/.ripgreprc", "/.zprofile", "/.idea", "/.vscode"]

    def excludes(self, profile="dotnet-node"):
        r = self.run_script("excludes", profile, cwd=self.repo)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_each_name_the_sandbox_mounts_over_is_excluded_where_none_exists(self):
        (self.repo / ".zshrc").write_text("# the project's own\n")
        exclude = self.repo / ".git/info/exclude"
        before = exclude.read_text().splitlines() if exclude.exists() else []
        for _ in range(2):
            self.excludes()
        lines = exclude.read_text().splitlines()
        self.assertEqual(lines[:len(before)], before)
        # The profile's tool state follows, and the frozen copy holds the same patterns.
        self.assertEqual(lines[len(before):], self.MOUNTS + [".aspnet/"])
        self.assertEqual((self.checks / "excludes").read_text().splitlines(), self.MOUNTS + [".aspnet/"])
        # A last line without its newline keeps its own line.
        exclude.write_text("/kept")
        self.excludes()
        self.assertEqual(exclude.read_text().splitlines()[:2], ["/kept", "/.bash_profile"])
        exclude.write_text("\n".join(lines) + "\n")
        # A profile with no tool state of its own.
        self.excludes("python-node")
        self.assertEqual((self.checks / "excludes").read_text().splitlines(), self.MOUNTS)
        self.assertEqual(self.run_script("excludes", "../x", cwd=self.repo).returncode, 2)
        # The placeholders are files: git status lists none of them, and still lists the same name below the root.
        for name in (".bashrc", ".gitconfig", ".vscode", ".idea"):
            (self.repo / name).write_text("")
        (self.repo / "sub").mkdir()
        (self.repo / "sub" / ".bashrc").write_text("")
        self.assertEqual(git("status", "--porcelain", cwd=self.repo).split(), ["??", ".zshrc", "??", "sub/"])

    def test_the_bundle_check_reads_the_frozen_copy(self):
        self.commit()
        self.excludes()
        # Whatever the session leaves in .git/info/exclude, the check reads the job's own patterns.
        (self.repo / ".git/info/exclude").write_text("")
        (self.repo / ".bashrc").write_text("")
        keys = self.repo / "src" / "Server" / ".aspnet" / "DataProtection-Keys"
        keys.mkdir(parents=True)
        (keys / "key-1.xml").write_text("<key/>")
        r = self.bundle_run("done", "done")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("removed the sandbox's empty placeholder .bashrc", r.stdout)
        # Still named, as leftovers: one with content at a mount point, and any other untracked file, each by its own
        # path. Neither stops the result.
        (self.repo / ".profile").write_text("export X=1\n")
        (self.repo / "src" / "Server" / "obj").mkdir()
        (self.repo / "src" / "Server" / "obj" / "out.txt").write_text("x")
        self.files["output"].write_text("")
        r = self.bundle_run("done", "done")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("\n  .profile\n", r.stdout)
        self.assertIn("\n  src/Server/obj/out.txt\n", r.stdout)
        self.assertNotIn(".aspnet", r.stdout.split("never committed")[1])
        left = json.loads(self.lines("output")[0][len("leftovers="):])
        self.assertEqual(sorted(left["paths"]), [".profile", "src/Server/obj/out.txt"])

    def test_an_untracked_file_never_stops_a_result(self):
        # The pilot project's #92: the agent's Write tool made scripts/.probe, which its sandboxed Bash couldn't
        # remove, and the whole finished run was refused for it.
        self.commit()
        (self.repo / "scripts").mkdir()
        (self.repo / "scripts" / ".probe").write_text("")
        r = self.bundle_run("done", "done", "escalated", "unfinished", "awaiting-approval")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("::warning::the agent left 1 untracked file(s) it never committed; they're not published, and "
                      "the run's leftovers artifact keeps 1 of them:\n  scripts/.probe\n", r.stdout)
        self.assertEqual(self.lines("output"), ['leftovers={"n":1,"paths":["scripts/.probe"],"kept":1}', "bundle=yes"])
        self.assertTrue((self.temp / "leftovers" / "scripts" / ".probe").is_file())
        # The commits are the agent's, and the leftover isn't among them.
        self.assertNotIn("scripts/.probe", git("ls-tree", "-r", "--name-only", "HEAD", cwd=self.repo))
        # An answer with no commit, and a leftover, still publishes its answer.
        (self.temp / "leftovers").rename(self.temp / "first")
        git("reset", "-q", "--hard", self.base, cwd=self.repo)
        (self.repo / "scripts" / ".probe").write_text("")
        r = self.bundle_run("done", *Bundle.REVISE)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_what_the_leftovers_artifact_keeps(self):
        self.commit()
        (self.repo / "big.bin").write_bytes(b"x" * (5 * 1024 * 1024 + 1))
        (self.repo / "link").symlink_to("a.txt")
        (self.repo / "odd:name.txt").write_text("x")
        (self.repo / "ok.txt").write_text("ok")
        r = self.bundle_run("done", "done")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        left = json.loads(self.lines("output")[0][len("leftovers="):])
        # Every one named; only the plain, small, uploadable file kept.
        self.assertEqual((left["n"], sorted(left["paths"]), left["kept"]),
                         (4, ["big.bin", "link", "odd:name.txt", "ok.txt"], 1))
        kept = sorted(str(p.relative_to(self.temp / "leftovers")) for p in (self.temp / "leftovers").rglob("*"))
        self.assertEqual(kept, ["ok.txt"])

    def test_the_leftovers_reach_the_writer_and_the_artifact(self):
        # Each workflow that bundles: the agent job's output, each writer's LEFTOVERS, and the upload, size-capped by
        # leftovers.py, hidden files included (a probe file is often a dot file).
        for wf in ("implement", "plan", "revise", "revise-doc"):
            with self.subTest(wf=wf):
                text = (FACTORY.parent / "workflows" / f"factory-{wf}.yml").read_text()
                self.assertEqual(text.count("leftovers: ${{ steps.package.outputs.leftovers }}"), 1)
                self.assertEqual(text.count("LEFTOVERS: ${{ needs."), 2)
                step = text.split(f"name: {wf}-leftovers", 1)[1].split("\n\n", 1)[0]
                self.assertIn("path: ${{ runner.temp }}/leftovers", step)
                self.assertIn("include-hidden-files: true", step)
                self.assertIn("if: always() && steps.package.outputs.leftovers != ''",
                              text.split(f"name: {wf}-leftovers", 1)[0].rsplit("- uses:", 1)[1])


class Quiesce(Repo):
    def test_a_clean_repository_passes(self):
        r = self.run_script("quiesce", cwd=self.repo)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_runs_git_guard(self):
        (self.repo / ".git/commondir").write_text("")
        r = self.run_script("quiesce", cwd=self.repo)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((self.repo / ".git/commondir").exists())


@NEEDS_JQ
class ReviseContext(AgentJob):
    """The requests the gate gave by ID, read again with their bodies (reply_state.py requests), through a fake gh
    (test_revise_gate's)."""
    # The jq program revise and revise-doc ran inline before agent_job.sh (revise-doc's adds the document).
    OLD = """{pr: ($pr | tonumber), issue: ($issue | tonumber), branch: $branch, base: $base, merge_base: $merge_base,
              revision: ($revision | tonumber), limit: ($limit | tonumber), body: $body, requests: $requests[0]}"""
    OLD_DOC = """{pr: ($pr | tonumber), issue: ($issue | tonumber), stage: $stage, document: $document,
              deliverable: $deliverable, branch: $branch, base: $base, merge_base: $merge_base,
              revision: ($revision | tonumber), limit: ($limit | tonumber), body: $body, requests: $requests[0]}"""

    def setUp(self):
        super().setUp()
        from test_revise_gate import FAKE_GH
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(FAKE_GH)
        (bin_dir / "gh").chmod(0o755)
        self.workspace = self.root / "ws"
        self.workspace.mkdir()
        self.fixture = self.root / "fixture.json"
        (self.root / "gh.log").write_text("")
        self.env.update(PATH=f"{bin_dir}:{self.env['PATH']}", FAKE_GH_LOG=str(self.root / "gh.log"),
                        FAKE_GH_FIXTURE=str(self.fixture), GITHUB_REPOSITORY="o/r", GITHUB_WORKSPACE=str(self.workspace),
                        PR="5", ISSUE_NUMBER="7", BRANCH="factory/7-impl", BASE="b" * 40, REVISION="2",
                        REVISION_LIMIT="3", REQUESTS="review:21,inline:31,comment:13")
        cd = {"login": "cd", "type": "User", "id": 42}
        app = {"login": APP["login"], "type": "Bot", "id": APP["user_id"]}
        pr = {"number": 5, "state": "open", "body": "The PR's description.", "draft": True, "labels": [], "user": app,
              "head": {"ref": "factory/7-impl", "sha": "b" * 40, "repo": {"full_name": "o/r"}}}
        self.data = {
            "repos/o/r/pulls/5": pr,
            "repos/o/r/pulls": [pr],
            "repos/o/r/issues/5": {"number": 5, "state": "open", "body": "", "labels": [], "pull_request": {},
                                   "user": app},
            "repos/o/r/issues/7": {"number": 7, "state": "open", "body": "", "labels": [{"name": "factory:gate"}],
                                   "user": cd},
            "repos/o/r/issues/7/comments": [],
            "repos/o/r/issues/5/comments": [
                {"id": 11, "user": app, "created_at": "2026-10-10T00:00:00Z", "body": "<!-- factory-revise: 1 -->\nRevised."},
                {"id": 12, "user": cd, "created_at": "2026-10-09T00:00:00Z", "body": "before it"},
                {"id": 13, "user": cd, "created_at": "2026-10-11T03:00:00Z", "body": "a comment"},
                {"id": 14, "user": {"login": "x", "type": "User", "id": 9}, "created_at": "2026-10-11T04:00:00Z",
                 "body": "a stranger"},
                {"id": 15, "user": app, "created_at": "2026-10-11T05:00:00Z", "body": "a bot"}],
            "repos/o/r/pulls/5/reviews": [
                {"id": 21, "user": cd, "submitted_at": "2026-10-11T01:00:00Z", "state": "CHANGES_REQUESTED",
                 "body": "a review"},
                {"id": 22, "user": cd, "submitted_at": "2026-10-11T02:00:00Z", "state": "COMMENTED", "body": ""}],
            "repos/o/r/pulls/5/comments": [
                {"id": 31, "pull_request_review_id": 22, "user": cd, "created_at": "2026-10-11T02:30:00Z",
                 "path": "api/a.py", "line": None, "original_line": 4, "body": "inline"}],
            # people.py's check: cd can push; x isn't a collaborator (a 404).
            "repos/o/r/collaborators/cd/permission": {"permission": "admin"},
        }

    def run_context(self, *args):
        self.fixture.write_text(json.dumps(self.data))
        return self.run_script("revise-context", "c" * 40, *args, cwd=self.workspace)

    def old(self, program, *extra):
        args = ["-n", "--arg", "pr", "5", "--arg", "issue", "7", "--arg", "branch", "factory/7-impl", "--arg", "base",
                "b" * 40, "--arg", "merge_base", "c" * 40, "--arg", "revision", "2", "--arg", "limit", "3", *extra,
                "--rawfile", "body", str(self.temp / "body.md"), "--slurpfile", "requests", str(self.temp / "requests.json")]
        return subprocess.run(["jq", *args, program], check=True, capture_output=True, text=True).stdout

    def test_the_gates_requests_by_id_oldest_first(self):
        r = self.run_context()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        context = json.loads((self.workspace / ".factory/revise-context.json").read_text())
        self.assertEqual([(q["kind"], q["id"], q["body"]) for q in context["requests"]],
                         [("review", 21, "a review"), ("inline", 31, "inline"), ("comment", 13, "a comment")])
        self.assertEqual(context["requests"][1]["line"], 4)
        self.assertEqual(context["requests"][0]["state"], "CHANGES_REQUESTED")
        self.assertEqual(context["body"], "The PR's description.\n")
        self.assertEqual(self.lines("summary"), ["Requests this revision answers: 3"])

    def test_a_kept_request_comes_with_the_revision_that_kept_it(self):
        # CD never says a thing twice (CD, 2026-12-15): a revision that ran out of time kept comment 13 for this one
        # (a stopped ledger line, with the PR head it started from). The context marks it kept, and carries where that
        # revision started (step 5 reviews its changes with this one's) and what it said, without its markers.
        line = ('<!-- factory-replies: {"v":1,"from":"2026-10-11T00:00:00Z","action":"stopped",'
                '"replies":{"comment":[13]},"run":77,"done":true,"base":"' + "d" * 40 + '"} -->')
        self.data["repos/o/r/issues/5/comments"].append(
            {"id": 17, "user": {"login": APP["login"], "type": "Bot", "id": APP["user_id"]},
             "created_at": "2026-10-11T03:30:00Z", "body": "<!-- factory-revise: 2 -->\n" + line
             + "\n\n**Revision 2 of 3:** ran out of time.\n\n1. **a comment**: Done. Renamed it."})
        r = self.run_context()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        context = json.loads((self.workspace / ".factory/revise-context.json").read_text())
        self.assertEqual([(q["id"], q.get("kept")) for q in context["requests"]], [(21, None), (31, None), (13, True)])
        self.assertEqual(context["kept_from"], [{"base": "d" * 40, "answer": "**Revision 2 of 3:** ran out of time."
                                                                            "\n\n1. **a comment**: Done. Renamed it."}])
        # None kept: no kept_from at all.
        self.data["repos/o/r/issues/5/comments"].pop()
        self.run_context()
        self.assertNotIn("kept_from", json.loads((self.workspace / ".factory/revise-context.json").read_text()))

    def test_each_revision_is_told_what_kept_means(self):
        # A code revision reads it in sdlc-revise; a document revision runs a planning skill, so its prompt says it.
        root = pathlib.Path(__file__).resolve().parents[3]
        skill = root / ".claude/skills/sdlc-revise/SKILL.md"
        if skill.exists():  # a project that installed the bundle has its skills; a bare tree has none
            self.assertIn("`kept_from` lists each such revision", skill.read_text())
        self.assertIn("kept_from in $ctx lists each", (root / ".github/workflows/factory-revise-doc.yml").read_text())

    def test_the_body_leaves_out_the_briefs_copy(self):
        # The walkthrough's machine-readable copy (implement_guard.py's factory-brief) is the app's: the revision reads
        # the prose, which says the same. A body CD edited on the web may end its lines with a carriage return.
        copy = '<!-- factory-brief: {"v":1,"head":"' + "c" * 40 + '","brief":{"summary":"x"}} -->'
        for eol in ("\n", "\r\n"):
            with self.subTest(eol=repr(eol)):
                self.data["repos/o/r/pulls/5"]["body"] = eol.join(["The summary.", "", "</details>", "", copy, "",
                                                                  "<sub>footer</sub>"])
                r = self.run_context()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                context = json.loads((self.workspace / ".factory/revise-context.json").read_text())
                self.assertNotIn("factory-brief", context["body"])
                # (The fake gh's text pipes turn a carriage return and newline into a newline.)
                self.assertEqual(context["body"].replace("\r", ""),
                                 "\n".join(["The summary.", "", "</details>", "", "", "<sub>footer</sub>"]) + "\n")

    def test_only_the_gates_ids(self):
        # A comment posted after the gate read the requests (13 here) isn't this revision's: it stays pending.
        self.env["REQUESTS"] = "review:21"
        self.assertEqual(self.run_context().returncode, 0)
        context = json.loads((self.workspace / ".factory/revise-context.json").read_text())
        self.assertEqual([q["id"] for q in context["requests"]], [21])

    def test_a_private_member_is_cd(self):
        # The workflow token reads a private organization member's comments as CONTRIBUTOR (the 2026-12-13 drop):
        # who counts is the permission check's.
        member = {"login": "pm", "type": "User", "id": 77}
        self.data["repos/o/r/issues/5/comments"].append(
            {"id": 16, "user": member, "created_at": "2026-10-11T06:00:00Z", "body": "private"})
        self.data["repos/o/r/collaborators/pm/permission"] = {"permission": "write"}
        self.env["REQUESTS"] += ",comment:16"
        r = self.run_context()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        context = json.loads((self.workspace / ".factory/revise-context.json").read_text())
        self.assertEqual([q["body"] for q in context["requests"]], ["a review", "inline", "a comment", "private"])
        self.assertEqual(context["requests"][3], {"kind": "comment", "id": 16, "author": "pm",
                                                  "created_at": "2026-10-11T06:00:00Z", "body": "private"})

    def test_a_failed_permission_check_fails_rather_than_drop(self):
        # An answer jq can't read: the fake gh fails on that call alone, as an API error would (not a 404).
        self.data["repos/o/r/collaborators/cd/permission"] = [1]
        r = self.run_context()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("the permission check for cd failed", r.stderr)
        self.assertFalse((self.workspace / ".factory/revise-context.json").exists())

    def test_same_bytes_as_the_inline_versions(self):
        self.assertEqual(self.run_context().returncode, 0)
        self.assertEqual((self.workspace / ".factory/revise-context.json").read_text(), self.old(self.OLD))
        r = self.run_context("plan", "docs/current_work/sdlc-lite/d12_x_plan.md", "D12")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.workspace / ".factory/revise-context.json").read_text(),
                         self.old(self.OLD_DOC, "--arg", "stage", "plan", "--arg", "document",
                                  "docs/current_work/sdlc-lite/d12_x_plan.md", "--arg", "deliverable", "D12"))

    def test_an_execution_pr_names_its_plan_and_next_gate(self):
        self.env["PLAN"] = "docs/current_work/sdlc-lite/d19_x_plan.md"
        self.env["NEXT_GATE"] = "G1"
        r = self.run_context()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        context = json.loads((self.workspace / ".factory/revise-context.json").read_text())
        self.assertEqual(list(context)[:4], ["pr", "issue", "plan", "gate"])
        self.assertEqual((context["plan"], context["gate"]), ("docs/current_work/sdlc-lite/d19_x_plan.md", "G1"))
        # A plan with no gate left: the plan, no gate.
        self.env["NEXT_GATE"] = ""
        self.assertEqual(self.run_context().returncode, 0)
        context = json.loads((self.workspace / ".factory/revise-context.json").read_text())
        self.assertEqual(context["plan"], "docs/current_work/sdlc-lite/d19_x_plan.md")
        self.assertNotIn("gate", context)
        self.env["PLAN"] = ""
        self.assertEqual(self.run_context().returncode, 0)
        context = json.loads((self.workspace / ".factory/revise-context.json").read_text())
        self.assertNotIn("plan", context)
        self.assertNotIn("gate", context)

    def test_no_requests_is_refused(self):
        for requests, why in (("", "the gate gave this revision no requests"),
                              ("comment:99", "none of the gate's requests can be read")):
            with self.subTest(requests=requests):
                self.env["REQUESTS"] = requests
                r = self.run_context()
                self.assertEqual(r.returncode, 1)
                self.assertIn(f"::error::{why}", r.stdout)
                self.assertFalse((self.workspace / ".factory/revise-context.json").exists())


class Lost(AgentJob):
    def test_reports_why_and_whether_the_log_was_kept(self):
        # A copy of the script beside a stand-in session_log.sh that echoes what it was given.
        d = self.root / "factory"
        d.mkdir()
        shutil.copy(SCRIPT, d)
        (d / "session_log.sh").write_text('#!/usr/bin/env bash\necho "why=stopped at the $3-minute limit ($1 $2 [$4])"\n'
                                          'echo saved=yes\n')
        (d / "session_log.sh").chmod(0o755)
        r = self.run_script("lost", "revise", script=d / "agent_job.sh", env={**self.env, "AGENT_MINUTES": "240"})
        self.assertEqual(r.returncode, 0, r.stderr)
        why = f"stopped at the 240-minute limit ({self.temp}/agent-start {self.temp}/session-log [])"
        self.assertEqual(self.lines("output"), [f"why={why}", "saved=yes"])
        self.assertIn(f"::error::The revise agent {why}.", r.stdout)
        self.assertEqual(self.lines("summary"), [f"The revise agent {why}. Session log kept: yes"])


@unittest.skipUnless(os.access("/usr/local/bin/python3", os.X_OK), "needs the job image's /usr/local/bin/python3")
class Metrics(AgentJob):
    def test_writes_the_record(self):
        r = self.run_script("metrics", "revise", env={**self.env, "ISSUE_NUMBER": "7", "WORKFLOW": "factory-revise"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        record = json.loads((self.temp / "metrics/metrics.json").read_text())
        self.assertEqual((record.get("stage"), record.get("issue")), ("revise", 7))
        self.assertIsNone(record["knowledge"])


@unittest.skipUnless(os.access("/usr/local/bin/python3", os.X_OK) and shutil.which("jq"),
                     "needs the job image's /usr/local/bin/python3, and jq")
class Knowledge(AgentJob):
    """freeze, then knowledge after the agent, then metrics: the record from the execution file, as the job runs them."""

    def test_the_record_and_its_numbers(self):
        self.assertEqual(self.run_script("freeze").returncode, 0)
        files = [f for f in (self.checks / "knowledge/files").read_text().split() if f != "agent-context-map.yaml"]
        if not files:
            self.skipTest("no knowledge files in this project")
        (self.temp / "agent-start").write_text("")
        ws = "/__w/repo/repo"
        exec_file = self.root / "exec.json"
        exec_file.write_text(json.dumps([
            {"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
                {"type": "tool_use", "id": "A1", "name": "Agent", "input": {"subagent_type": "sdet", "prompt": "p"}}]}},
            {"type": "assistant", "parent_tool_use_id": "A1", "subagent_type": "sdet", "message": {"content": [
                {"type": "tool_use", "id": "r1", "name": "Read", "input": {"file_path": f"{ws}/ops/sdlc/knowledge/{files[0]}"}}]}},
            {"type": "user", "parent_tool_use_id": "A1", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "r1", "content": "text"}]}}]))
        env = {**self.env, "EXEC": str(exec_file), "GITHUB_WORKSPACE": ws}
        r = self.run_script("knowledge", script=self.checks / "agent_job.sh", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        record = json.loads((self.temp / "knowledge.json").read_text())
        self.assertEqual((record["source"], record["agents"]),
                         ("execution", [{"type": "sdet", "runs": 1, "map": 0, "named": [], "opened": {files[0]: 1}}]))
        self.assertEqual(self.lines("output"), ["record=" + json.dumps(record, separators=(",", ":"))])
        self.assertEqual(self.lines("summary"), ["Knowledge record (execution): 1 subagent runs of 1 types"])
        r = self.run_script("metrics", "revise", script=self.checks / "agent_job.sh",
                            env={**self.env, "ISSUE_NUMBER": "7", "WORKFLOW": "factory-revise"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        numbers = json.loads((self.temp / "metrics/metrics.json").read_text())["knowledge"]
        self.assertEqual((numbers["agents"], numbers["runs"]), (1, 1))

    def test_the_knowledge_services_calls_from_the_frozen_expected_list(self):
        self.assertEqual(self.run_script("freeze").returncode, 0)
        (self.temp / "agent-start").write_text("")
        (self.checks / "mcp-expected.json").write_text(json.dumps({"stage": "plan", "services": [
            {"name": "memory", "tools": ["mcp__memory__search"], "required": True, "knowledge": True}]}))
        exec_file = self.root / "exec.json"
        exec_file.write_text(json.dumps([
            {"type": "system", "subtype": "init", "mcp_servers": [{"name": "memory", "status": "connected"}]},
            {"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
                {"type": "tool_use", "id": "m1", "name": "mcp__memory__search", "input": {"query": "q"}}]}},
            {"type": "user", "parent_tool_use_id": None, "message": {"content": [
                {"type": "tool_result", "tool_use_id": "m1", "content": "text"}]}}]))
        env = {**self.env, "EXEC": str(exec_file), "GITHUB_WORKSPACE": "/__w/repo/repo"}
        r = self.run_script("knowledge", script=self.checks / "agent_job.sh", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        record = json.loads((self.temp / "knowledge.json").read_text())
        self.assertEqual((record["service"], record["orchestrator"]["calls"]),
                         ({"name": "memory", "connected": True}, {"search": 1}))
        self.assertEqual(self.lines("summary"), ["Knowledge record (execution): 0 subagent runs of 0 types; memory: 1 calls"])


class Services(AgentJob):
    """services runs the stack profile's test-services.sh with the project's database, into its env file."""

    def setUp(self):
        super().setUp()
        self.factory = self.root / "factory"
        (self.factory / "profiles/stub").mkdir(parents=True)
        shutil.copy(SCRIPT, self.factory)
        (self.factory / "factory.json").write_text(json.dumps({"stack": {
            "profile": "stub", "python": "srv", "node": "ui", "env_file": "srv/.env", "database": "projdb"}}))
        (self.factory / "profiles/stub/test-services.sh").write_text('#!/usr/bin/env bash\necho "dir=$1 db=$2"\n')
        (self.factory / "profiles/stub/test-services.sh").chmod(0o755)
        self.workspace = self.root / "ws"
        (self.workspace / "srv").mkdir(parents=True)
        self.env["GITHUB_WORKSPACE"] = str(self.workspace)

    def test_into_a_named_file(self):
        out = self.root / "elsewhere"
        self.assertEqual(self.run_script("services", str(out), script=self.factory / "agent_job.sh").returncode, 0)
        self.assertTrue(out.read_text().startswith("dir="))
        self.assertFalse((self.workspace / "srv/.env").exists())

    def test_a_profile_that_doesnt_exist(self):
        (self.factory / "factory.json").write_text(json.dumps({"stack": {"profile": "nope"}}))
        r = self.run_script("services", script=self.factory / "agent_job.sh")
        self.assertEqual(r.returncode, 1)
        self.assertIn("names no profile", r.stdout)


    def test_the_third_argument_is_the_stack_s_python_directory(self):
        (self.factory / "profiles/stub/test-services.sh").write_text('#!/usr/bin/env bash\necho "dir=$1 db=$2 python=$3"\n')
        r = self.run_script("services", script=self.factory / "agent_job.sh")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.workspace / "srv/.env").read_text(),
                         f"dir={self.workspace}/.factory/db db=projdb python=srv\n")

    def test_the_shipped_profiles_without_the_argument_read_only_the_first_two(self):
        # Each takes <socket dir> <database> at the top of the script and reads no other positional parameter outside its
        # own as() helper, so a third argument changes nothing for them.
        for profile in ("python-node", "python-uv-node", "dotnet-node"):
            with self.subTest(profile=profile):
                text = (FACTORY / "profiles" / profile / "test-services.sh").read_text()
                self.assertIn("dir=$1 db=$2", text)
                self.assertNotRegex(text, r"\$3|\$#|\$\*|\"\$@\"(?<!-- \"\$@\")")


@NEEDS_JQ
class WorkspaceRecordHook(Repo):
    """agent_job.sh workspace runs a profile's optional `record` before install.sh. The step
    writes /opt/factory and calls /usr/local/bin/python3 by path, so the copy under test names a temporary directory and
    this interpreter instead, and `install -D` (GNU only) is a stand-in."""

    def setUp(self):
        super().setUp()
        self.opt = self.root / "opt-factory"
        self.tree = self.root / "factory"
        (self.tree / "profiles/stub").mkdir(parents=True)
        text = SCRIPT.read_text().replace("/opt/factory", str(self.opt)).replace("/usr/local/bin/python3", sys.executable)
        (self.tree / "agent_job.sh").write_text(text)
        for name in ("with-browser", "evidence_film.mjs", "verify-gates", "merge-default"):
            shutil.copy(FACTORY / name, self.tree)
        (self.tree / "factory.json").write_text(json.dumps({"app": APP, "stack": {
            "profile": "stub", "python": ".", "node": ".", "env_file": ".env", "database": "demo-x", "env": {}}}))
        for name in ("with-test-services", "verify"):
            self.stub("profiles/stub/" + name, "#!/usr/bin/env bash\n")
        self.marker = self.root / "install-ran"
        self.stub("profiles/stub/install.sh", f'#!/usr/bin/env bash\ntouch {self.marker}\n')
        self.bin = self.root / "bin"
        self.bin.mkdir()
        # install -D -m MODE SRC DST, as GNU install does it.
        (self.bin / "install").write_text('#!/usr/bin/env bash\nmode=$3; mkdir -p "$(dirname "$5")" && cp "$4" "$5" && chmod "$mode" "$5"\n')
        (self.bin / "install").chmod(0o755)
        self.env.update(PATH=f"{self.bin}:{os.environ['PATH']}", GITHUB_WORKSPACE=str(self.repo), CHECKS=str(self.checks))

    def stub(self, name, text):
        path = self.tree / name
        path.write_text(text)
        path.chmod(0o755)
        return path

    def workspace(self, *args, **env):
        return self.run_script("workspace", *args, script=self.tree / "agent_job.sh", cwd=self.repo,
                               env={**self.env, **env})

    def test_the_hook_runs_when_the_profile_has_the_file(self):
        self.stub("profiles/stub/record", '#!/usr/bin/env python3\nimport sys\nprint("recorded=" + "+".join(sys.argv[1:]))\n')
        r = self.workspace()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        conf = (self.opt / "verify.conf").read_text().splitlines()
        # After the stack's lines, in the order the step writes them.
        self.assertEqual(conf, ["python=.", "node=.", "database=demo-x", "ceiling=600000", "recorded=record+."])
        self.assertTrue(os.access(self.opt / "record", os.X_OK))
        self.assertTrue(self.marker.exists())

    def test_without_the_file_verify_conf_is_what_it_always_was(self):
        r = self.workspace()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.opt / "verify.conf").read_bytes(),
                         b"python=.\nnode=.\ndatabase=demo-x\nceiling=600000\n")
        self.assertFalse((self.opt / "record").exists())
        self.assertTrue(self.marker.exists())

    def test_a_failing_hook_stops_the_job_before_install(self):
        self.stub("profiles/stub/record", "#!/usr/bin/env python3\nimport sys\nprint('nope', file=sys.stderr)\nsys.exit(3)\n")
        r = self.workspace()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("::error::profiles/stub/record couldn't record the workspace", r.stdout + r.stderr)
        self.assertFalse(self.marker.exists())

    def with_stack(self, **extra):
        config = json.loads((self.tree / "factory.json").read_text())
        config["stack"].update(extra)
        (self.tree / "factory.json").write_text(json.dumps(config))

    def test_the_stack_s_test_settings_reach_verify_conf_after_the_directories(self):
        self.with_stack(test_settings="site.settings_test")
        r = self.workspace()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.opt / "verify.conf").read_text().splitlines()[:4],
                         ["python=.", "node=.", "database=demo-x", "test_settings=site.settings_test"])

    def test_an_empty_or_null_test_settings_writes_no_line(self):
        for value in ("", None):
            with self.subTest(value=value):
                self.with_stack(test_settings=value)
                r = self.workspace()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertNotIn("test_settings", (self.opt / "verify.conf").read_text())

    def test_a_test_settings_that_is_not_a_dotted_module_name_fails_the_job(self):
        for value in ("site.settings test", "site/settings", "1site.settings", "site..settings", "site.settings;x",
                      5, ["a"], "a\nb"):
            with self.subTest(value=value):
                self.marker.unlink(missing_ok=True)
                self.with_stack(test_settings=value)
                r = self.workspace()
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("stack.test_settings isn't a dotted Python module name", r.stdout + r.stderr)
                self.assertFalse(self.marker.exists())

    def conf(self):
        return (self.opt / "verify.conf").read_text().splitlines()

    def test_the_suite_s_minutes_follow_the_test_settings(self):
        self.with_stack(test_settings="site.settings_test", suite_minutes=55)
        r = self.workspace()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.conf()[3:5], ["test_settings=site.settings_test", "suite_minutes=55"])
        self.with_stack(suite_minutes=None)
        self.assertEqual(self.workspace().returncode, 0)
        self.assertNotIn("suite_minutes", (self.opt / "verify.conf").read_text())

    def test_suite_minutes_that_are_not_a_whole_number_fail_the_job(self):
        for value in (0, -5, 1000, 5.5, "abc", ["1"]):
            with self.subTest(value=value):
                self.marker.unlink(missing_ok=True)
                self.with_stack(suite_minutes=value)
                r = self.workspace()
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("stack.suite_minutes isn't a whole number", r.stdout + r.stderr)
                self.assertFalse(self.marker.exists())

    def test_the_project_s_gates_reach_verify_conf_and_verify_gates_is_installed(self):
        self.with_stack(gates=["node scripts/size.mjs --check", "true"])
        r = self.workspace()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([ln for ln in self.conf() if ln.startswith("gate=")],
                         ["gate=node scripts/size.mjs --check", "gate=true"])
        self.assertTrue((self.opt / "verify-gates").exists())
        self.with_stack(gates=None)
        self.assertEqual(self.workspace().returncode, 0)
        self.assertNotIn("gate=", (self.opt / "verify.conf").read_text())

    def test_gates_that_are_not_plain_commands_fail_the_job(self):
        for value in ("true", ["a; b"], ["echo $X"], ["x\ny"], [1], ["a" * 201], ["t"] * 31):
            with self.subTest(value=value):
                self.marker.unlink(missing_ok=True)
                self.with_stack(gates=value)
                r = self.workspace()
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("stack.gates must be a list", r.stdout + r.stderr)
                self.assertFalse(self.marker.exists())

    def test_the_deadline_is_the_agent_step_s_minutes_from_now(self):
        now = int(time.time())
        r = self.workspace("240")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        deadline = [int(ln[9:]) for ln in self.conf() if ln.startswith("deadline=")]
        self.assertEqual(len(deadline), 1)
        self.assertLess(abs(deadline[0] - (now + 240 * 60)), 5)

    def test_no_deadline_without_the_step_s_minutes_and_junk_minutes_fail(self):
        self.assertEqual(self.workspace().returncode, 0)
        self.assertFalse([ln for ln in self.conf() if ln.startswith("deadline=")])
        for junk in ("0", "012", "-5", "abc", "10000", "1.5"):
            with self.subTest(junk=junk):
                r = self.workspace(junk)
                self.assertEqual(r.returncode, 2)
                self.assertIn("<minutes> isn't a whole number", r.stdout + r.stderr)

    def test_the_ceiling_is_the_project_s_command_minutes_or_claude_code_s_default(self):
        self.assertEqual(self.workspace(FACTORY_COMMAND_MINUTES="").returncode, 0)
        self.assertIn("ceiling=600000", self.conf())
        self.assertNotIn("BASH_MAX_TIMEOUT_MS", self.files["env"].read_text())
        r = self.workspace(FACTORY_COMMAND_MINUTES="120")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ceiling=7200000", self.conf())
        # For the agent step, written after install.sh so nothing it ran can replace it.
        self.assertEqual(self.lines("env")[-1], "BASH_MAX_TIMEOUT_MS=7200000")
        for junk in ("0", "012", "abc", "60000", "1e3"):
            with self.subTest(junk=junk):
                r = self.workspace(FACTORY_COMMAND_MINUTES=junk)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("limits.command_minutes isn't a whole number", r.stdout + r.stderr)


class Verify(unittest.TestCase):
    """The python-node profile's verify: the commands the factory's skills used to name, per area."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        shutil.copy(FACTORY / "profiles/python-node/verify", self.dir)
        (self.dir / "verify.conf").write_text("python=api\nnode=web\n")

    def tearDown(self):
        self.tmp.cleanup()

    def verify(self, *args):
        # In the temp directory: verify's directories are relative, and a checkout may have its own (web/).
        return subprocess.run(["bash", str(self.dir / "verify"), *args], capture_output=True, text=True, cwd=self.dir)

    def test_print_shows_the_commands(self):
        r = self.verify("--print")
        self.assertEqual(r.returncode, 0, r.stderr)
        wrap = f"{self.dir}/with-test-services"
        self.assertEqual(r.stdout.splitlines(), [
            f"python: {wrap} bash -c 'cd api && pytest -q'",
            "node: cd web && npx --no-install eslint . && npx --no-install tsc -b"
            " && NODE_OPTIONS=--max-old-space-size=4096 npx --no-install vite build"])
        self.assertIn("npx --no-install tsc --version) && echo probe-ok", self.verify("--print", "probe").stdout)

    def test_runs_every_area_and_reports_the_failures(self):
        # Stand-ins: a wrapper that runs its command, and neither directory exists, so both areas fail.
        (self.dir / "with-test-services").write_text('#!/usr/bin/env bash\nexec "$@"\n')
        (self.dir / "with-test-services").chmod(0o755)
        r = self.verify("python", "node")
        self.assertEqual(r.returncode, 1)
        self.assertIn("== verify python:", r.stdout)
        self.assertIn("== verify node:", r.stdout)
        self.assertIn("verify: failed: python node", r.stdout)

    def test_unknown_area_or_missing_conf(self):
        self.assertEqual(self.verify("everything").returncode, 2)
        (self.dir / "verify.conf").write_text("")
        self.assertEqual(self.verify("--print").returncode, 2)


class VerifyDotnetNode(Verify):
    """The dotnet-node profile's verify: verify.conf's python= is the .NET directory."""

    def setUp(self):
        super().setUp()
        shutil.copy(FACTORY / "profiles/dotnet-node/verify", self.dir)
        (self.dir / "verify.conf").write_text("python=.\nnode=src/Web\n")

    def test_print_shows_the_commands(self):
        r = self.verify("--print")
        self.assertEqual(r.returncode, 0, r.stderr)
        wrap = f"{self.dir}/with-test-services"
        lines = [re.sub(r"--maxWorkers=[12]\b", "--maxWorkers=N", ln) for ln in r.stdout.splitlines()]
        # The note first: an agent's own dotnet commands need -m:1 in the sandbox too.
        self.assertIn("-m:1", lines[0])
        self.assertEqual(lines[1:], [
            f"dotnet: {wrap} bash -c 'cd . && dotnet test --no-restore -c Release -m:1"
            " --filter \"Category!=Nightly&Category!=External\"'",
            "node: cd src/Web && node_modules/.bin/eslint . && node_modules/.bin/tsc -b && node_modules/.bin/vitest run --maxWorkers=N"
            " && NODE_OPTIONS=--max-old-space-size=4096 node_modules/.bin/vite build"])
        probe = self.verify("--print", "probe").stdout
        self.assertIn("dotnet build --no-restore -c Release -m:1", probe)
        self.assertIn("node_modules/.bin/tsc --version) && echo probe-ok", probe)
        # What HOME the sandbox gives, printed first, never failing the probe.
        self.assertIn('probe: { h=${HOME-}; if [ -z "$h" ]; then echo "home: unset or empty"', probe)
        for home, want in (("/srv/h", "home: /srv/h (absolute, missing, not writable)"), ("", "home: unset or empty"),
                           ("rel", "home: rel (relative, missing, not writable)")):
            cmd = probe.split("probe: ", 1)[1].split("; } && ")[0] + "; }"
            out = subprocess.run(["bash", "-c", cmd], env={**os.environ, "HOME": home}, capture_output=True,
                                 text=True).stdout.splitlines()
            self.assertEqual(out[0], want)
            self.assertRegex(out[1], r"^uid \d+: (has a|no) passwd entry$")

    def test_runs_every_area_and_reports_the_failures(self):
        (self.dir / "with-test-services").write_text('#!/usr/bin/env bash\nexec "$@"\n')
        (self.dir / "with-test-services").chmod(0o755)
        (self.dir / "verify.conf").write_text("python=no-such-dir\nnode=no-such-dir\n")
        r = self.verify("dotnet", "node")
        self.assertEqual(r.returncode, 1)
        self.assertIn("== verify dotnet:", r.stdout)
        self.assertIn("== verify node:", r.stdout)
        self.assertIn("verify: failed: dotnet node", r.stdout)
        # The python-node area names aren't this profile's.
        self.assertEqual(self.verify("python").returncode, 2)



class VerifyPythonUvNode(Verify):
    """The python-uv-node profile's verify: every top-level uv project, and python= the one with the database."""

    def setUp(self):
        super().setUp()
        shutil.copy(FACTORY / "profiles/python-uv-node/verify", self.dir)
        (self.dir / "verify.conf").write_text("python=api\nnode=web\ndatabase=app\n")
        for project in ("api", "mcp"):
            (self.dir / project).mkdir()
            (self.dir / project / "uv.lock").write_text("")
            (self.dir / project / "pyproject.toml").write_text("")
        # A directory with a lockfile but no project beside it isn't a uv project.
        (self.dir / "scripts").mkdir()
        (self.dir / "scripts" / "uv.lock").write_text("")

    def test_print_shows_the_commands(self):
        r = self.verify("--print")
        self.assertEqual(r.returncode, 0, r.stderr)
        wrap = f"{self.dir}/with-test-services"
        lines = r.stdout.splitlines()
        # The note first: an agent's own Python commands use each project's .venv.
        self.assertIn(".venv/bin", lines[0])
        python = ("cd {p} && .venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy && "
                  f"{wrap} .venv/bin/pytest -q -p no:cacheprovider --ignore=tests/integration")
        self.assertEqual(lines[1], "python api: " + python.format(p="api"))
        self.assertEqual(lines[2], "python mcp: " + python.format(p="mcp"))
        self.assertTrue(lines[3].startswith(f"migrations: {wrap} bash -c 'cd api && dropdb --if-exists"))
        self.assertIn("createdb -h 127.0.0.1 -U app app_migrations && export DATABASE_URL="
                      "postgresql+asyncpg://app@127.0.0.1:5432/app_migrations && .venv/bin/alembic upgrade head && "
                      ".venv/bin/alembic downgrade -1 && .venv/bin/alembic upgrade head", lines[3])
        self.assertIn("tests/integration -m \"not slow\"", lines[4])
        self.assertEqual(re.sub(r"--maxWorkers=[12]\b", "--maxWorkers=N", lines[5]),
                         "node: cd web && node_modules/.bin/eslint . --max-warnings 0 && node_modules/.bin/tsc -b"
                         " && node_modules/.bin/vitest run --maxWorkers=N")
        probe = self.verify("--print", "probe").stdout
        self.assertIn(".venv/bin/alembic current > /dev/null && echo db-ok", probe)
        self.assertIn("node_modules/.bin/tsc --version) && echo probe-ok", probe)

    def test_runs_every_area_and_reports_the_failures(self):
        (self.dir / "with-test-services").write_text('#!/usr/bin/env bash\nexec "$@"\n')
        (self.dir / "with-test-services").chmod(0o755)
        (self.dir / "verify.conf").write_text("python=api\nnode=no-such-dir\ndatabase=app\n")
        r = self.verify("python", "node")
        self.assertEqual(r.returncode, 1)
        for label in ("python api", "python mcp", "node"):
            self.assertIn(f"== verify {label}:", r.stdout)
        self.assertIn("verify: failed: python api python mcp node", r.stdout)
        # The other profiles' area names aren't this one's.
        self.assertEqual(self.verify("dotnet").returncode, 2)

    def test_a_check_that_reads_its_input_leaves_the_next_checks_to_run(self):
        # A check reads /dev/null, not the loop's input: this ruff stand-in reads to the end, which would take the
        # python mcp line, and verify would report python mcp neither run nor failed.
        (self.dir / "with-test-services").write_text('#!/usr/bin/env bash\nexec "$@"\n')
        (self.dir / "with-test-services").chmod(0o755)
        ruff = self.dir / "api" / ".venv" / "bin" / "ruff"
        ruff.parent.mkdir(parents=True)
        ruff.write_text("#!/usr/bin/env bash\ncat > /dev/null\nexit 1\n")
        ruff.chmod(0o755)
        (self.dir / "verify.conf").write_text("python=api\nnode=no-such-dir\ndatabase=app\n")
        r = self.verify("python", "node")
        self.assertEqual(r.returncode, 1)
        self.assertIn("== verify python mcp:", r.stdout)
        self.assertIn("verify: failed: python api python mcp node", r.stdout)

    def test_the_database_areas_need_a_uv_project_and_a_database(self):
        (self.dir / "verify.conf").write_text("python=web\nnode=web\ndatabase=app\n")
        r = self.verify("--print", "migrations")
        self.assertEqual(r.returncode, 2)
        self.assertIn("isn't a uv project", r.stderr)
        (self.dir / "verify.conf").write_text("python=api\nnode=web\n")
        for area in ("migrations", "integration", "probe"):
            r = self.verify("--print", area)
            self.assertEqual(r.returncode, 2, area)
            self.assertIn("no database= line", r.stderr)
        # The python and node areas don't need one.
        self.assertEqual(self.verify("--print", "python", "node").returncode, 0)


class InstallDotnetNode(unittest.TestCase):
    """The dotnet-node profile's install.sh: .NET's and ASP.NET Core's state in .factory/, with stand-ins for dotnet
    and pnpm that record their calls."""

    def test_puts_the_tools_state_in_the_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            ws, bin_, calls, env_file = root / "ws", root / "bin", root / "calls", root / "github_env"
            (ws / "web").mkdir(parents=True)
            (ws / "web" / "pnpm-lock.yaml").write_text("")
            bin_.mkdir()
            for tool in ("dotnet", "pnpm"):
                (bin_ / tool).write_text(f'#!/usr/bin/env bash\necho "{tool} $*" >> {calls}\n')
                (bin_ / tool).chmod(0o755)
            env_file.write_text("")
            env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "GITHUB_WORKSPACE": str(ws),
                   "GITHUB_ENV": str(env_file)}
            r = subprocess.run(["bash", str(FACTORY / "profiles/dotnet-node/install.sh"), ".", "web"], cwd=ws, env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(calls.read_text().splitlines()[0], "dotnet restore --verbosity quiet")
            settings = env_file.read_text().splitlines()
            # ASP.NET Core's keys go under LOCALAPPDATA before HOME: in .factory/, never a relative .aspnet/.
            for name in ("DOTNET_CLI_HOME", "NUGET_PACKAGES", "XDG_DATA_HOME", "LOCALAPPDATA"):
                line = next(l for l in settings if l.startswith(f"{name}="))
                self.assertTrue(line.startswith(f"{name}={ws}/.factory/"), line)
                self.assertTrue(pathlib.Path(line.split("=", 1)[1]).is_dir(), line)
            # The sandbox reaches NuGet's feed (CD, 2026-12-21): a restore there audits as CI's does.
            self.assertFalse([l for l in settings if l.startswith("NuGetAudit")], settings)


class InstallPythonUvNode(unittest.TestCase):
    """The python-uv-node profile's install.sh: uv sync in every uv project, pnpm in the Node one, caches in
    .factory/, and uv left online for the agent (its sandbox reaches PyPI), with stand-ins for uv and pnpm that record
    their calls."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = pathlib.Path(self.tmp.name)
        self.ws, self.bin, self.calls = root / "ws", root / "bin", root / "calls"
        self.ws.mkdir()
        self.bin.mkdir()
        for tool in ("uv", "pnpm"):
            (self.bin / tool).write_text(f'#!/usr/bin/env bash\necho "{tool} $(basename "$PWD") $*" >> {self.calls}\n')
            (self.bin / tool).chmod(0o755)
        for project in ("api", "mcp"):
            (self.ws / project).mkdir()
            (self.ws / project / "uv.lock").write_text("")
            (self.ws / project / "pyproject.toml").write_text("")
        (self.ws / "web").mkdir()
        (self.ws / "web" / "pnpm-lock.yaml").write_text("")
        self.env_file = root / "github_env"
        self.env_file.write_text("")

    def install(self, python_dir="api", node_dir="web"):
        env = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "GITHUB_WORKSPACE": str(self.ws),
               "GITHUB_ENV": str(self.env_file)}
        return subprocess.run(["bash", str(FACTORY / "profiles/python-uv-node/install.sh"), python_dir, node_dir],
                              cwd=self.ws, env=env, capture_output=True, text=True)

    def test_installs_every_uv_project_and_the_node_one(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = self.calls.read_text().splitlines()
        self.assertEqual(calls[:2], ["uv api sync --locked --quiet", "uv mcp sync --locked --quiet"])
        self.assertTrue(calls[2].startswith(f"pnpm web install --frozen-lockfile --store-dir {self.ws}/.factory/pnpm-store"))
        settings = self.env_file.read_text().splitlines()
        for line in (f"UV_CACHE_DIR={self.ws}/.factory/uv-cache", f"MYPY_CACHE_DIR={self.ws}/.factory/mypy-cache",
                     f"RUFF_CACHE_DIR={self.ws}/.factory/ruff-cache", "UV_PYTHON_DOWNLOADS=never"):
            self.assertIn(line, settings)
        # The agent may lock and sync a dependency change (CD, 2026-12-21): uv isn't held offline.
        self.assertFalse([line for line in settings if line.startswith("UV_OFFLINE")], settings)

    def test_refuses_a_python_dir_that_isnt_a_uv_project(self):
        r = self.install(python_dir="web")
        self.assertEqual(r.returncode, 1)
        self.assertIn("isn't a uv project", r.stderr)
        self.assertFalse(self.calls.exists())

    def test_refuses_a_node_dir_without_a_pnpm_lockfile(self):
        r = self.install(node_dir="api")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no pnpm-lock.yaml", r.stderr)

class Usage(AgentJob):
    def test_unknown_command(self):
        self.assertEqual(self.run_script("nope").returncode, 2)
        self.assertEqual(self.run_script().returncode, 2)


if __name__ == "__main__":
    unittest.main()
