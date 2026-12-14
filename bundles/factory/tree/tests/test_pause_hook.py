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

    def test_the_hook_is_frozen_with_the_other_scripts(self):
        # agent_job.sh freeze copies every *.py beside it to $CHECKS, where the installed command runs it from.
        self.assertIn('install -m 644 "$here"/*.py', (FACTORY / "agent_job.sh").read_text())
        self.assertTrue((FACTORY / "pause_hook.py").is_file())


if __name__ == "__main__":
    unittest.main()
