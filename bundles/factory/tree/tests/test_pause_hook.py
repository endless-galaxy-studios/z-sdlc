"""pause_hook.py: the stop hook refuses implement's new work, the subagents' included, while factory:pause is on or once
the time budget is spent, and lets the agent commit and return its result. The implement job installs it in Claude
Code's managed settings before the agent starts."""

import json
import os
import pathlib
import re
import shlex
import subprocess
import sys
import tempfile
import time
import unittest

import yaml

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))
import pause_hook  # noqa: E402
import stages  # noqa: E402


def call(tool, agent=None, **given):
    event = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": given}
    if agent:
        event["agent_id"] = agent
    return event


def bash(command, agent=None):
    return call("Bash", agent, command=command)


class Decisions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.pause = self.root / ".factory" / "pause"
        self.start = self.root / "agent-start"

    def tearDown(self):
        self.tmp.cleanup()

    def paused(self):
        self.pause.parent.mkdir(parents=True, exist_ok=True)
        self.pause.touch()

    def decide(self, event, **budget):
        return pause_hook.decide(event, self.pause, **budget)

    def reason(self, event, **budget):
        out = self.decide(event, **budget)
        self.assertIsNotNone(out, f"{event} went on")
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PreToolUse")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        return out["hookSpecificOutput"]["permissionDecisionReason"]

    def test_without_the_pause_file_every_call_goes_on(self):
        for event in (bash("npm test"), call("Edit", file_path="a.py"), call("Agent", prompt="review"),
                      bash("echo x", agent="a1"), call("mcp__context7__query-docs")):
            with self.subTest(event=event):
                self.assertIsNone(self.decide(event))

    def test_while_paused_new_work_is_refused_with_what_to_do(self):
        self.paused()
        for event in (bash("npm test"), bash("/opt/factory/verify"), bash("echo git commit"), bash("gitk"),
                      bash("git push origin HEAD"), bash("git checkout -b other"), bash("git stash"),
                      call("Read", file_path="a.py"),
                      call("Edit", file_path="a.py"), call("Write", file_path="b.py"), call("Grep", pattern="x"),
                      call("Glob", pattern="*"), call("Agent", prompt="review"), call("TodoWrite", todos=[]),
                      call("WebSearch", query="x"), call("mcp__context7__query-docs"), call("Bash")):
            with self.subTest(event=event):
                reason = self.reason(event)
                self.assertIn("CD has paused the factory on this issue (factory:pause)", reason)
                self.assertIn("so nothing is left uncommitted", reason)
                self.assertIn("status unfinished, what is left as its reason", reason)

    def test_a_subagent_is_told_to_hand_back_not_to_finish(self):
        self.paused()
        reason = self.reason(bash("npm test", agent="a77f5ab7d11d0bd90"))
        self.assertIn("factory:pause", reason)
        self.assertIn("hand back to the agent that started you", reason)
        self.assertNotIn("status unfinished", reason)

    def test_while_paused_committing_and_the_result_go_on(self):
        self.paused()
        for event in (bash("git status"), bash("git status --short"), bash("git add -A"), bash("git rm old.py"),
                      bash("git add -A && git commit -m 'wip: paused'"), bash("git diff --stat"), bash("git log -3"),
                      bash("git show HEAD"), bash("git --no-pager log -1"), bash("git -C /w/r commit -qm wip"),
                      bash("git restore half.py"), bash("git reset -q"), bash("git clean -fd scratch/"),
                      bash("git mv a.py b.py"),
                      bash("git -c core.hooksPath=/dev/null commit -m x"), bash("cd /w/r && git commit -m wip"),
                      bash("  git commit -F - <<'EOF'\nfeat: it's half done; see notes\nEOF"),
                      bash("git commit -m \"$(cat <<'EOF'\nwip\n\nCo-Authored-By: x\nEOF\n)\""),
                      bash("git commit -m x", agent="a1"),
                      call("StructuredOutput", status="unfinished", reason="left"),
                      call("SubagentHandback", agent="a1"), call("ReportFindings", agent="a1"), {"tool_name": None}):
            with self.subTest(event=event):
                self.assertIsNone(self.decide(event))

    def test_the_time_budget_refuses_once_the_margin_is_reached(self):
        self.start.touch()
        began = self.start.stat().st_mtime
        budget = {"start": self.start, "minutes": 240, "margin": 20}
        self.assertIsNone(self.decide(bash("npm test"), now=began + 219 * 60, **budget))
        reason = self.reason(bash("npm test"), now=began + 220 * 60, **budget)
        self.assertIn("time budget is spent (about 20 minutes are left", reason)
        self.assertIn("status unfinished, what is left as its reason", reason)
        # The minutes actually left, never fewer than none.
        self.assertIn("about 7 minutes are left", self.reason(bash("npm test"), now=began + 233 * 60, **budget))
        self.assertIn("about 0 minutes are left", self.reason(bash("npm test"), now=began + 250 * 60, **budget))
        self.assertIn("hand back", self.reason(bash("npm test", agent="a1"), now=began + 230 * 60, **budget))
        self.assertIsNone(self.decide(bash("git add -A && git commit -m wip"), now=began + 230 * 60, **budget))
        self.assertIsNone(self.decide(call("StructuredOutput"), now=began + 230 * 60, **budget))

    def test_no_start_yet_means_no_budget_and_the_pause_still_counts(self):
        budget = {"start": self.start, "minutes": 240, "margin": 20}
        self.assertIsNone(self.decide(bash("npm test"), now=time.time() + 10 ** 6, **budget))
        self.paused()
        self.assertIn("factory:pause", self.reason(bash("npm test"), **budget))


class BeforeTheResult(unittest.TestCase):
    """The check before the result (CD, 2026-12-21): the main agent's result call is turned back once while the checkout
    holds what it didn't commit, so it can still act; the same leftovers a second time go through, since an untracked
    file never stops the result and the agent may have no way to remove it (the pilot project's #92)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = pathlib.Path(self.tmp.name)
        self.repo, self.state, self.excludes = root / "ws", root / "told", root / "excludes"
        self.repo.mkdir()
        self.excludes.write_text("/.bashrc\n")
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@e"]
        subprocess.run(g + ["init", "-q"], cwd=self.repo, check=True)
        (self.repo / "a.txt").write_text("a\n")
        subprocess.run(g + ["add", "-A"], cwd=self.repo, check=True)
        subprocess.run(g + ["commit", "-q", "-m", "base"], cwd=self.repo, check=True)

    def result(self, agent=None):
        return pause_hook.before_result(call("StructuredOutput", agent, status="done"), self.state, str(self.repo),
                                        str(self.excludes))

    def test_a_clean_checkout_goes_through(self):
        self.assertIsNone(self.result())
        self.assertFalse(self.state.exists())

    def test_a_leftover_is_told_once(self):
        (self.repo / "scripts").mkdir()
        (self.repo / "scripts" / ".probe").write_text("")
        out = self.result()
        reason = out["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertTrue(reason.startswith("Before you return: the checkout has untracked files you didn't commit: "
                                          "scripts/.probe. Commit what is part of the work"), reason)
        self.assertIn("An untracked file never stops the result", reason)
        # The same leftovers again: through, so a file it can't remove never strands the run.
        self.assertIsNone(self.result())
        # Something new: told again.
        (self.repo / "a.txt").write_text("changed\n")
        reason = self.result()["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("changes to tracked files and untracked files you didn't commit: a.txt, scripts/.probe", reason)
        self.assertIsNone(self.result())

    def test_only_a_result_that_publishes(self):
        # A question, a rescope or a failure commits nothing its skill doesn't say to: the check would only push the
        # agent to commit, or to undo the edits its skill says to leave.
        (self.repo / "x.txt").write_text("x")
        for status in ("needs-input", "rescope", "failed"):
            with self.subTest(status=status):
                self.assertIsNone(pause_hook.before_result(call("StructuredOutput", status=status), self.state,
                                                           str(self.repo), str(self.excludes)))
        self.assertFalse(self.state.exists())
        for status in ("done", "escalated", "unfinished", "awaiting-approval"):
            with self.subTest(status=status):
                self.state.unlink(missing_ok=True)
                self.assertIsNotNone(pause_hook.before_result(call("StructuredOutput", status=status), self.state,
                                                              str(self.repo), str(self.excludes)))

    def test_only_the_main_agents_result(self):
        (self.repo / "x.txt").write_text("x")
        self.assertIsNone(self.result(agent="a1"))
        self.assertIsNone(pause_hook.before_result(bash("npm test"), self.state, str(self.repo), str(self.excludes)))

    def test_the_jobs_excludes_are_read(self):
        (self.repo / ".bashrc").write_text("")
        self.assertIsNone(self.result())

    def test_what_it_cant_read_goes_through(self):
        self.assertIsNone(pause_hook.before_result(call("StructuredOutput", status="done"), self.state,
                                                   str(self.repo / "missing"), str(self.excludes)))
        (self.repo / "x.txt").write_text("x")
        self.state.parent.chmod(0o500)
        self.addCleanup(self.state.parent.chmod, 0o700)
        self.assertIsNone(self.result(), "a state it can't write lets the result go, rather than refuse it for ever")

    def test_as_installed_and_not_while_paused_or_past_the_budget(self):
        (self.repo / "x.txt").write_text("x")
        pause, start = pathlib.Path(self.tmp.name) / "pause", pathlib.Path(self.tmp.name) / "start"
        args = [sys.executable, "-I", str(FACTORY / "pause_hook.py"), "check", "--pause", str(pause), "--start",
                str(start), "--minutes", "240", "--margin", "20", "--leftovers", str(self.state), "--excludes",
                str(self.excludes), "--workspace", str(self.repo)]
        event = json.dumps(call("StructuredOutput", status="done"))
        pause.touch()
        r = subprocess.run(args, input=event, capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        pause.unlink()
        start.touch()
        began = time.time() - 230 * 60
        os.utime(start, (began, began))
        r = subprocess.run(args, input=event, capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        os.utime(start, None)
        r = subprocess.run(args, input=event, capture_output=True, text=True, cwd=self.tmp.name)
        self.assertIn("Before you return", json.loads(r.stdout)["hookSpecificOutput"]["permissionDecisionReason"])


class Command(unittest.TestCase):
    """The hook as Claude Code runs it: the event on stdin, a decision (or nothing) on stdout, always exit 0."""

    def run_hook(self, stdin, *args):
        return subprocess.run([sys.executable, "-I", str(FACTORY / "pause_hook.py"), "check", *args],
                              input=stdin, capture_output=True, text=True)

    def test_check_prints_a_deny_decision_or_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            pause = pathlib.Path(tmp) / "pause"
            r = self.run_hook(json.dumps(bash("npm test")), "--pause", str(pause))
            self.assertEqual((r.returncode, r.stdout), (0, ""))
            pause.touch()
            r = self.run_hook(json.dumps(bash("npm test")), "--pause", str(pause))
            self.assertEqual(r.returncode, 0)
            self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
            r = self.run_hook(json.dumps(bash("git status")), "--pause", str(pause))
            self.assertEqual((r.returncode, r.stdout), (0, ""))
            for junk in ("not json", "[1, 2]", ""):
                with self.subTest(junk=junk):
                    r = self.run_hook(junk, "--pause", str(pause))
                    self.assertEqual((r.returncode, r.stdout), (0, ""), "what it can't read goes on")

    def test_install_writes_managed_settings_whose_command_runs_this_hook(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            settings = root / "etc" / "claude-code" / "managed-settings.json"
            pause, start = root / "pause", root / "start"
            args = [sys.executable, "-I", str(FACTORY / "pause_hook.py"), "install", str(settings),
                    "--pause", str(pause), "--start", str(start), "--minutes", "240", "--margin", "20"]
            subprocess.run(args, check=True)
            written = json.loads(settings.read_text())
            self.assertIs(written["allowManagedHooksOnly"], True)
            self.assertEqual(oct(settings.stat().st_mode & 0o777), "0o644")
            [group] = written["hooks"]["PreToolUse"]
            self.assertEqual(group["matcher"], "*")
            [hook] = group["hooks"]
            self.assertEqual(hook["type"], "command")
            command = shlex.split(hook["command"])
            self.assertEqual(command[:4], [sys.executable, "-I", str((FACTORY / "pause_hook.py").resolve()), "check"])
            self.assertEqual(command[4:], ["--pause", str(pause), "--start", str(start), "--minutes", "240",
                                           "--margin", "20"])
            # The command as written runs the hook.
            pause.touch()
            r = subprocess.run(hook["command"], shell=True, input=json.dumps(bash("npm test")), capture_output=True,
                               text=True)
            self.assertIn("factory:pause", json.loads(r.stdout)["hookSpecificOutput"]["permissionDecisionReason"])
            # A managed settings file already there isn't replaced.
            r = subprocess.run(args, capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("refusing to replace it", r.stderr)

    def test_the_leftover_check_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            settings = root / "managed-settings.json"
            subprocess.run([sys.executable, "-I", str(FACTORY / "pause_hook.py"), "install", str(settings),
                            "--leftovers", str(root / "told"), "--workspace", str(root)], check=True)
            [group] = json.loads(settings.read_text())["hooks"]["PreToolUse"]
            command = shlex.split(group["hooks"][0]["command"])
            self.assertEqual(command[4:], ["--leftovers", str(root / "told"), "--excludes", "/dev/null", "--workspace",
                                           str(root)])
            # No pause: new work goes on, whatever the tool.
            r = subprocess.run(group["hooks"][0]["command"], shell=True, input=json.dumps(bash("npm test")),
                               capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout), (0, ""))
        # Neither: a hook that would do nothing is refused.
        r = self.run_hook("{}")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--pause or --leftovers", r.stderr)

    def test_a_budget_needs_more_minutes_than_its_margin(self):
        for minutes, margin in (("20", "20"), ("10", "20"), ("240", "-1")):
            with self.subTest(minutes=minutes, margin=margin):
                r = self.run_hook("{}", "--pause", "p", "--start", "s", "--minutes", minutes, "--margin", margin)
                self.assertEqual(r.returncode, 2)


class Wiring(unittest.TestCase):
    """Every job that stops at its next step under factory:pause installs the hook before its agent starts."""

    def test_each_pause_job_installs_the_hook_before_its_agent(self):
        registry = stages.load()["workflows"]
        jobs_checked = 0
        for workflow, entry in registry.items():
            text = (FACTORY.parent / "workflows" / workflow).read_text()
            for name in entry.get("pause_jobs", []):
                with self.subTest(workflow=workflow, job=name):
                    job = yaml.safe_load(text)["jobs"][name]
                    steps = job["steps"]
                    names = [s.get("name") or s.get("uses", "") for s in steps]
                    agent = next(i for i, s in enumerate(steps) if "claude-code-action" in s.get("uses", ""))
                    hook = names.index("Install the stop hook")
                    self.assertLess(hook, agent)
                    self.assertLess(names.index("Watch for factory:pause"), agent)
                    run = " ".join(steps[hook]["run"].split())
                    self.assertIn('/usr/local/bin/python3 -I "$CHECKS/pause_hook.py" install '
                                  "/etc/claude-code/managed-settings.json", run)
                    # The watcher's file, and the start the step after marks.
                    self.assertIn('--pause "$GITHUB_WORKSPACE/.factory/pause"', run)
                    watch = steps[names.index("Watch for factory:pause")]["run"]
                    self.assertIn('"$GITHUB_WORKSPACE/.factory/pause"', watch)
                    self.assertIn('--start "$RUNNER_TEMP/agent-start"', run)
                    # The check before the result, on the job's checkout and frozen excludes, its state outside the
                    # sandbox's reach.
                    self.assertIn('--leftovers "$RUNNER_TEMP/leftovers-told" --excludes "$CHECKS/excludes" '
                                  '--workspace "$GITHUB_WORKSPACE"', run)
                    mark = names.index("Mark the agent's start")
                    self.assertIn('touch "$RUNNER_TEMP/agent-start"', steps[mark]["run"])
                    self.assertLess(mark, agent)
                    # The step's own limit, and the prompt's margin.
                    self.assertIn('--minutes "$AGENT_MINUTES"', run)
                    self.assertEqual(str(steps[agent]["timeout-minutes"]), "${{ fromJSON(env.AGENT_MINUTES) }}")
                    margin = re.search(r"--margin (\d+)", run).group(1)
                    self.assertIn(f"With {margin} minutes left, start nothing new", text)
                    # Why the hook is a managed one: the settings file the agent step loads turns every other hook off.
                    args = steps[agent]["with"]["claude_args"]
                    settings = re.search(r"--settings \$\{\{ env\.CHECKS \}\}/(\S+)", args)[1]
                    self.assertIs(json.loads((FACTORY / settings).read_text())["disableAllHooks"], True)
                    jobs_checked += 1
        self.assertGreater(jobs_checked, 0)

    def test_revise_installs_the_check_before_the_result_alone(self):
        # Revise has no pause and no unfinished status: the leftover check only, before its agent starts.
        job = yaml.safe_load((FACTORY.parent / "workflows" / "factory-revise.yml").read_text())["jobs"]["revise"]
        steps = job["steps"]
        names = [s.get("name") or s.get("uses", "") for s in steps]
        hook = names.index("Install the leftover check")
        agent = next(i for i, s in enumerate(steps) if "claude-code-action" in s.get("uses", ""))
        self.assertLess(hook, agent)
        run = " ".join(steps[hook]["run"].replace("\\\n", " ").split())
        self.assertIn('/usr/local/bin/python3 -I "$CHECKS/pause_hook.py" install /etc/claude-code/managed-settings.json '
                      '--leftovers "$RUNNER_TEMP/leftovers-told" --excludes "$CHECKS/excludes" '
                      '--workspace "$GITHUB_WORKSPACE"', run)
        self.assertNotIn("--pause", run)
        self.assertNotIn("--start", run)
        # The settings its agent step loads turn every other hook off, so a managed one is the one that runs.
        args = steps[agent]["with"]["claude_args"]
        settings = re.search(r"--settings \$\{\{ env\.CHECKS \}\}/(\S+)", args)[1]
        self.assertIs(json.loads((FACTORY / settings).read_text())["disableAllHooks"], True)

    def test_the_hook_is_frozen_with_the_other_scripts(self):
        # agent_job.sh freeze copies every *.py beside it to $CHECKS, where the installed command runs it from.
        self.assertIn('install -m 644 "$here"/*.py', (FACTORY / "agent_job.sh").read_text())
        self.assertTrue((FACTORY / "pause_hook.py").is_file())
        self.assertTrue((FACTORY / "pause_check.py").is_file())


class SmokeProbe(unittest.TestCase):
    """factory-smoke's implement-tools job installs the hook as implement does, in implement's container, and runs it as
    Claude Code would (pause_check.py): refused while the pause file is there, allowed when it isn't."""

    def jobs(self, workflow):
        return yaml.safe_load((FACTORY.parent / "workflows" / workflow).read_text())["jobs"]

    def test_the_probe_installs_the_hook_with_implements_own_command_line(self):
        implement = yaml.safe_load((FACTORY.parent / "workflows" / "factory-implement.yml").read_text())
        stage = implement["jobs"]["implement"]
        job = self.jobs("factory-smoke.yml")["implement-tools"]
        names = [s.get("name") or s.get("uses", "") for s in job["steps"]]
        install = job["steps"][names.index("Install the stop hook")]
        theirs = next(s for s in stage["steps"] if s.get("name") == "Install the stop hook")
        self.assertEqual(install["run"], theirs["run"])
        self.assertEqual(install["env"]["AGENT_MINUTES"], implement["env"]["AGENT_MINUTES"])
        for key in ("runs-on", "container"):
            self.assertEqual(job[key], stage[key], key)
        self.assertIn("agent_job.sh freeze implement-sandbox.settings.json",
                      job["steps"][names.index("Freeze the checker; start the test services; install dependencies")]["run"])
        # After every agent step, so none of them runs under it; then the probe, on the file it wrote.
        agents = [i for i, s in enumerate(job["steps"]) if "claude-code-action" in s.get("uses", "")]
        hook, probe = names.index("Install the stop hook"), names.index("Probe the stop hook")
        self.assertLess(max(agents), hook)
        self.assertEqual(probe, hook + 1)
        self.assertIn('/usr/local/bin/python3 -I "$CHECKS/pause_check.py" /etc/claude-code/managed-settings.json',
                      job["steps"][probe]["run"])
        for i in (hook, probe):
            self.assertEqual(job["steps"][i]["if"], "!cancelled()")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.settings = self.root / "etc" / "claude-code" / "managed-settings.json"
        self.pause, self.start = self.root / "w" / ".factory" / "pause", self.root / "agent-start"

    def tearDown(self):
        self.tmp.cleanup()

    def install(self, leftovers=True):
        extra = ["--leftovers", str(self.root / "told"), "--excludes", "/dev/null", "--workspace", str(self.root / "w")] \
            if leftovers else []
        subprocess.run([sys.executable, "-I", str(FACTORY / "pause_hook.py"), "install", str(self.settings),
                        "--pause", str(self.pause), "--start", str(self.start), "--minutes", "240", "--margin", "20",
                        *extra], check=True)

    def write(self, settings):
        self.settings.parent.mkdir(parents=True, exist_ok=True)
        self.settings.write_text(json.dumps(settings))

    def stand_in(self, code, matcher="*", managed_only=True):
        """Managed settings whose hook runs `code` in Python, with the real hook's options."""
        command = shlex.join([sys.executable, "-c", code, "--pause", str(self.pause), "--start", str(self.start),
                              "--minutes", "240", "--margin", "20", "--leftovers", str(self.root / "told"),
                              "--excludes", "/dev/null", "--workspace", str(self.root / "w")])
        self.write({"allowManagedHooksOnly": managed_only, "hooks": {"PreToolUse": [
            {"matcher": matcher, "hooks": [{"type": "command", "command": command, "timeout": 10}]}]}})

    def probe(self):
        r = subprocess.run([sys.executable, "-I", str(FACTORY / "pause_check.py"), str(self.settings)],
                           capture_output=True, text=True)
        return r.returncode, r.stdout

    def errors(self, out):
        return [line for line in out.splitlines() if line.startswith("::error::")]

    def test_the_hook_as_installed_passes(self):
        self.install()
        code, out = self.probe()
        self.assertEqual(code, 0, out)
        self.assertIn("### Stop hook: passed", out)
        for row in ("| no pause file: Bash | allowed | allowed |", "| paused: Bash | denied | denied: CD has paused",
                    "| paused: a subagent's Bash | denied | denied: CD has paused", "| paused: git commit | allowed |",
                    "| paused: the result | allowed |", "| pause lifted: Bash | allowed | allowed |",
                    "| clean checkout: the result | allowed | allowed |",
                    "| a leftover: the result | denied | denied: Before you return: the checkout has untracked files",
                    "| the same leftover again: the result | allowed | allowed |",
                    "| budget not spent: Bash | allowed |", "| budget spent: Bash | denied | denied: This run's time"):
            self.assertIn(row, out)
        self.assertEqual(self.errors(out), [])
        # It leaves no pause file, start mark or .factory directory behind.
        self.assertFalse(self.pause.exists() or self.start.exists() or self.pause.parent.exists())

    def test_a_hook_that_never_refuses_fails(self):
        self.stand_in("import sys; sys.stdin.read()")
        code, out = self.probe()
        self.assertEqual(code, 1)
        self.assertIn("### Stop hook: FAILED", out)
        errors = self.errors(out)
        self.assertIn("::error::paused: Bash: expected denied, got allowed", errors)
        self.assertIn("::error::budget spent: Bash: expected denied, got allowed", errors)
        self.assertIn("::error::a leftover: the result: expected denied, got allowed", errors)
        self.assertEqual(len(errors), 5, errors)

    def test_a_hook_that_fails_lets_the_call_go_on_and_fails_the_probe(self):
        self.stand_in("import sys; sys.exit('broken')")
        code, out = self.probe()
        self.assertEqual(code, 1)
        self.assertIn("::error::no pause file: Bash: expected allowed, got exit 1 (Claude Code lets the call go on): "
                      "'broken'", self.errors(out))

    def test_a_hook_that_doesnt_reach_every_tool_or_lets_the_repositorys_hooks_run_fails(self):
        self.install()
        settings = json.loads(self.settings.read_text())
        settings["hooks"]["PreToolUse"][0]["matcher"] = "Bash"
        settings["allowManagedHooksOnly"] = False
        self.write(settings)
        code, out = self.probe()
        self.assertEqual(code, 1)
        self.assertIn("::error::the managed settings don't set allowManagedHooksOnly, so the repository's own hooks "
                      "would run", self.errors(out))
        self.assertIn("::error::the PreToolUse hook matches 'Bash', not every tool ('*')", self.errors(out))

    def test_no_managed_settings_or_no_hook_in_them_fails(self):
        code, out = self.probe()
        self.assertEqual(code, 1)
        self.assertIn("can't read the managed settings", out)
        self.write({"allowManagedHooksOnly": True, "hooks": {}})
        code, out = self.probe()
        self.assertEqual(code, 1)
        self.assertIn("::error::the managed settings hold no single PreToolUse hook group", self.errors(out))

    def test_a_pause_file_already_there_stops_the_probe_and_stays(self):
        self.install()
        self.pause.parent.mkdir(parents=True)
        self.pause.touch()
        code, out = self.probe()
        self.assertEqual(code, 1)
        self.assertIn(f"::error::already there before the probe: {self.pause}", out)
        self.assertTrue(self.pause.exists())


if __name__ == "__main__":
    unittest.main()
