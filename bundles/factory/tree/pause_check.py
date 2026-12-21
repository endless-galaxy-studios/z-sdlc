"""Judge factory-smoke's stop-hook probe: the hook pause_hook.py installed in Claude Code's managed settings, run the way
Claude Code runs it before a tool call, refuses the call while the pause file is there and lets it go on when it isn't.

Usage: python3 -I pause_check.py <managed settings file>

The implement-tools job installs the hook with implement's own command line, in implement's container, and this reads
it back from the file Claude Code reads: managed hooks only, one PreToolUse hook on every tool. Then it runs that hook's
command through the shell, with a PreToolUse event on stdin and the hook's own timeout, as Claude Code does, for each
case below. The pause and start files are the ones the installed command names (the stage's .factory/pause, which
pause_watch.sh keeps while factory:pause is on, and the agent step's start mark); the probe makes and removes them
itself, and refuses to start if either is there already, since its first case needs neither.

What it can't show: that Claude Code loads the managed settings and runs the hook before each of the agent's calls,
its subagents' included, under the sandbox settings' disableAllHooks, and that the agent stops when refused. That
takes an agent session. Nor that pause_watch.sh mirrors the label into the file: tests/test_halt.py runs it against a
stand-in gh.
"""

import json
import os
import pathlib
import shlex
import subprocess
import sys
import time

PAUSED = "CD has paused the factory on this issue"
LEFTOVERS = "Before you return: the checkout has untracked files"
BUDGET = "This run's time budget is spent"
HANDBACK = "hand back to the agent that started you"


def event(tool, agent=None, **given):
    """A PreToolUse event as Claude Code hands it to the hook."""
    e = {"session_id": "factory-smoke", "cwd": os.getcwd(), "hook_event_name": "PreToolUse", "tool_name": tool,
         "tool_input": given}
    if agent:
        e.update(agent_id=agent, agent_type="general-purpose")
    return e


def read(settings_file):
    """The hook's command, timeout and argv from the managed settings, or the failures that stop the probe."""
    try:
        settings = json.loads(pathlib.Path(settings_file).read_text())
    except (OSError, ValueError) as e:
        return None, [f"can't read the managed settings {settings_file}: {e}"]
    failures = []
    if not isinstance(settings, dict):
        return None, [f"the managed settings {settings_file} aren't a JSON object"]
    if settings.get("allowManagedHooksOnly") is not True:
        failures.append("the managed settings don't set allowManagedHooksOnly, so the repository's own hooks would run")
    groups = (settings.get("hooks") or {}).get("PreToolUse") if isinstance(settings.get("hooks"), dict) else None
    if not (isinstance(groups, list) and len(groups) == 1 and isinstance(groups[0], dict)):
        return None, failures + ["the managed settings hold no single PreToolUse hook group"]
    if groups[0].get("matcher") != "*":
        failures.append(f"the PreToolUse hook matches {groups[0].get('matcher')!r}, not every tool ('*')")
    hooks = groups[0].get("hooks")
    if not (isinstance(hooks, list) and len(hooks) == 1 and isinstance(hooks[0], dict)
            and hooks[0].get("type") == "command" and isinstance(hooks[0].get("command"), str)):
        return None, failures + ["the PreToolUse group holds no single command hook"]
    timeout = hooks[0].get("timeout")
    if not (isinstance(timeout, int) and not isinstance(timeout, bool) and timeout > 0):
        return None, failures + [f"the hook's timeout is {timeout!r}, not a whole number of seconds"]
    command = hooks[0]["command"]
    try:
        argv = shlex.split(command)
    except ValueError as e:
        return None, failures + [f"the hook's command can't be read: {e}"]
    if "--pause" not in argv[:-1]:
        return None, failures + ["the hook's command names no pause file (--pause)"]
    return {"command": command, "timeout": timeout, "argv": argv}, failures


def option(argv, name):
    return argv[argv.index(name) + 1] if name in argv[:-1] else None


def run(hook, e):
    """The hook's answer to one call: 'allowed', ('denied', reason), or what went wrong."""
    try:
        r = subprocess.run(hook["command"], shell=True, input=json.dumps(e), capture_output=True, text=True,
                           timeout=hook["timeout"])
    except subprocess.TimeoutExpired:
        return f"no answer within its {hook['timeout']} s timeout (Claude Code lets the call go on)"
    if r.returncode != 0:
        return f"exit {r.returncode} (Claude Code lets the call go on): {(r.stderr or r.stdout).strip()[-300:]!r}"
    if not r.stdout.strip():
        return "allowed"
    try:
        out = json.loads(r.stdout)["hookSpecificOutput"]
    except (ValueError, KeyError, TypeError):
        return f"output that isn't a PreToolUse decision: {r.stdout.strip()[:300]!r}"
    if out.get("hookEventName") != "PreToolUse" or out.get("permissionDecision") != "deny":
        return f"a decision that isn't a PreToolUse deny: {r.stdout.strip()[:300]!r}"
    return "denied", str(out.get("permissionDecisionReason", ""))


def leftover_cases(hook, expect, failures):
    """The check before the result: the installed command, pointed at a scratch repository and state file of the
    probe's own, turns the main agent's result back once while the checkout holds a leftover, and lets the same
    leftovers through the second time, with git as the job image has it."""
    argv = hook["argv"]
    if "--leftovers" not in argv[:-1] or "--workspace" not in argv[:-1]:
        failures.append("the hook's command names no check before the result (--leftovers, --workspace)")
        return
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        repo, state = pathlib.Path(tmp, "repo"), pathlib.Path(tmp, "told")
        swapped = list(argv)
        swapped[swapped.index("--leftovers") + 1] = str(state)
        swapped[swapped.index("--workspace") + 1] = str(repo)
        scratch = {**hook, "command": shlex.join(swapped)}
        git = ["git", "-c", "user.name=probe", "-c", "user.email=probe@invalid", "-c", "core.hooksPath=/dev/null"]
        try:
            repo.mkdir()
            subprocess.run(git + ["init", "-q"], cwd=repo, check=True, capture_output=True)
            subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "base"], cwd=repo, check=True,
                           capture_output=True)
        except (OSError, subprocess.CalledProcessError) as e:
            failures.append(f"the probe couldn't make its scratch repository: {e}")
            return

        def scratch_expect(case, e, want, *words):
            real, hook["command"] = hook["command"], scratch["command"]
            try:
                expect(case, e, want, *words)
            finally:
                hook["command"] = real

        scratch_expect("clean checkout: the result", event("StructuredOutput", status="done"), "allowed")
        (repo / ".probe").write_text("")
        scratch_expect("a leftover: the result", event("StructuredOutput", status="done"), "denied", LEFTOVERS,
                       ".probe")
        scratch_expect("the same leftover again: the result", event("StructuredOutput", status="done"), "allowed")
        scratch_expect("a leftover: a subagent's call", event("Bash", agent="a1", command="npm test"), "allowed")


def judge(settings_file):
    """The report's rows (case, expected, got) and the failures, one line each."""
    hook, failures = read(settings_file)
    if hook is None:
        return [], failures
    pause = pathlib.Path(option(hook["argv"], "--pause"))
    start = option(hook["argv"], "--start")
    start = pathlib.Path(start) if start else None
    there = [str(p) for p in (pause, start) if p is not None and p.exists()]
    if there:
        return [], failures + [f"already there before the probe: {', '.join(there)}; it needs neither to start"]
    rows = []

    def expect(case, e, want, *words):
        got = run(hook, e)
        ok = got == "allowed" if want == "allowed" else (
            isinstance(got, tuple) and all(w in got[1] for w in words) and got[1].startswith(words[0]))
        rows.append((case, want, got if isinstance(got, str) else f"denied: {got[1][:160]}"))
        if not ok:
            failures.append(f"{case}: expected {want}, got {got if isinstance(got, str) else 'denied: ' + got[1]}")

    made = not pause.parent.exists()
    try:
        expect("no pause file: Bash", event("Bash", command="npm test"), "allowed")
        pause.parent.mkdir(parents=True, exist_ok=True)
        pause.touch()
        expect("paused: Bash", event("Bash", command="npm test"), "denied", PAUSED)
        expect("paused: Edit", event("Edit", file_path="a.py", old_string="a", new_string="b"), "denied", PAUSED)
        expect("paused: a subagent's Bash", event("Bash", agent="a1", command="npm test"), "denied", PAUSED, HANDBACK)
        expect("paused: git commit", event("Bash", command="git add -A && git commit -m wip"), "allowed")
        expect("paused: the result", event("StructuredOutput", status="unfinished"), "allowed")
        pause.unlink()
        expect("pause lifted: Bash", event("Bash", command="npm test"), "allowed")
        minutes, margin = option(hook["argv"], "--minutes"), option(hook["argv"], "--margin")
        if start is not None and minutes and margin and minutes.isdigit() and margin.isdigit():
            # The time budget: spent once the step has --margin minutes left.
            start.touch()
            expect("budget not spent: Bash", event("Bash", command="npm test"), "allowed")
            began = time.time() - (int(minutes) - int(margin)) * 60 - 60
            os.utime(start, (began, began))
            expect("budget spent: Bash", event("Bash", command="npm test"), "denied", BUDGET)
        else:
            failures.append("the hook's command names no time budget (--start, --minutes, --margin)")
        if start is not None:
            start.unlink(missing_ok=True)
        leftover_cases(hook, expect, failures)
    finally:
        pause.unlink(missing_ok=True)
        if start is not None:
            start.unlink(missing_ok=True)
        if made:
            try:
                pause.parent.rmdir()
            except OSError:
                pass
    return rows, failures


def main():
    rows, failures = judge(sys.argv[1])
    print(f"### Stop hook: {'FAILED' if failures else 'passed'}\n")
    if rows:
        print("| Call | Expected | Hook |\n|---|---|---|")
        for case, want, got in rows:
            print(f"| {case} | {want} | {got.replace('|', '/')} |")
        print()
    print("Claude Code loading the managed settings, and the agent stopping when refused, need an agent session: "
          "this probe doesn't show them.")
    for f in failures:
        print(f"::error::{f}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
