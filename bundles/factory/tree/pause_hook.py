#!/usr/bin/env python3
"""The stop hook: implement's agent stops when CD pauses the factory, or when its time budget is nearly spent, without
having to look (z-sdlc process/factory.md, Pause and stop). The prompt tells the agent to look for the pause file
between steps and to watch the clock, but in two real runs it never looked mid-run and worked on through its review
subagents. Claude Code runs this hook before every tool call, its subagents' included, and while either holds it
refuses the call with a reason the agent reads: commit what is done and return unfinished, what is left as the reason
(a subagent: hand back to the agent that started it). The agent still makes its own commit and says what's left; the
prompt stays as the second line of defense, and the step's timeout as the last.

  install <settings file> [--pause FILE [--start FILE --minutes N --margin M]] [--leftovers STATE --excludes FILE
          --workspace DIR]
        write Claude Code's managed settings (/etc/claude-code/managed-settings.json in the job's container) with this
        hook on every tool's PreToolUse, run by this interpreter from this file's own path ($CHECKS, frozen before the
        agent), and allowManagedHooksOnly. Managed hooks are the ones the settings file's disableAllHooks leaves on
        (a hook in that file is off with the rest), and allowManagedHooksOnly keeps the repository's own hooks off as
        disableAllHooks does. Refuses to replace a file that's there: the job image ships none.
  check [--pause FILE [--start FILE --minutes N --margin M]] [--leftovers STATE --excludes FILE --workspace DIR]
        the hook: reads the PreToolUse event on stdin; prints a deny decision, or nothing to let the call go on.
        --pause: the file pause_watch.sh keeps there while factory:pause is on the issue. --start: the file touched
        just before the agent step, which is stopped --minutes after it starts; from --margin minutes before that, the
        time budget is spent. Without --start, only the pause counts. --leftovers: also look at the checkout when the
        main agent hands in its result (below), remembering what it said in STATE; --excludes, the job's frozen
        excludes, as agent_job.sh bundle reads them; --workspace, the checkout (the job's, whatever directory the
        agent is in).

Implement installs it with both; revise with --leftovers alone, since the pause and the time budget tell the agent to
return unfinished, which a revision has no status for. One of the two is required.

Before the result (CD, 2026-12-21): when the main agent calls the tool that returns a result that publishes
(StructuredOutput, the pinned Claude Code's; not needs-input, rescope or failed, which commit nothing their skill
doesn't say to) and the checkout has anything it didn't commit, the call is refused once, naming what's left, so
the agent commits what's part of the work and removes what isn't while it still can. The same leftovers a second time
go through: the agent's Write tool can make a file its sandboxed Bash can't remove, and an untracked file never stops
the result (agent_job.sh bundle), so a leftover it can't clear never strands the run. Not while paused or past the time
budget, when the agent is told to finish at once; and anything it can't read (git failing, a timeout) lets the call go.

What it refuses is new work: the tools the factory grants its agents (WORK, and MCP tools). Anything else goes on, so
the tools Claude Code uses to return the result (StructuredOutput) or hand a subagent's report back are never
refused, whatever a version names them. Bash is new work unless it starts with git (after an optional `cd <dir> &&`)
and add, rm, mv, commit, status, diff, log, show, restore, reset or clean (so the agent can leave the tree clean,
which an unfinished result needs); what follows in the same call isn't read, so a commit message written
in a heredoc still commits. It stops work, it doesn't contain the agent: anything it can't read (an event that isn't
JSON, a start file that's gone) lets the call go on, and the prompt and the step's timeout still bound the run.
"""

import argparse
import json
import os
import pathlib
import re
import shlex
import sys
import time

# What the agent is told: the main agent commits and returns; a subagent hands back to it.
PAUSED = "CD has paused the factory on this issue (factory:pause), so this call was refused."
BUDGET = ("This run's time budget is spent (about {left} minutes are left before the run is stopped), so this call was "
          "refused.")
# The result is refused if anything is left uncommitted (agent_job.sh bundle): half-done work is committed too.
MAIN = (" Start nothing new. Commit everything, half-done work included, so nothing is left uncommitted (git add, "
        "commit, status, diff, restore and clean still run), then finish at once with status unfinished, what is left "
        "as its reason, and the brief for the work so far.")
SUBAGENT = (" Stop now and hand back to the agent that started you: say why you stopped, what you did and what is "
            "left. Commit nothing; that agent commits.")
# The tools the factory grants its agents (the stages' *-tools.args) that do new work. Anything else goes on: what
# returns the result or hands a subagent's report back is Claude Code's own, named differently from one version to
# the next (2.1.346's subagents hand back through a SubagentHandback tool, 2.1.316's by ending their turn), and
# refusing it would strand the run.
WORK = {"Read", "Grep", "Glob", "Edit", "MultiEdit", "Write", "NotebookEdit", "Bash", "Agent", "Task", "TodoWrite",
        "WebSearch", "WebFetch", "Skill"}
# A Bash call that commits, looks at what's committed, or leaves the tree clean, still runs. Not stash: stashed work
# isn't published.
GIT = re.compile(r"\A\s*(?:cd\s+[^\s;&|]+\s*&&\s*)?git(?:\s+(?:-C|-c)\s+\S+|\s+--no-pager)*"
                 r"\s+(?:add|rm|mv|commit|status|diff|log|show|restore|reset|clean)(?:\s|\Z)")


def new_work(event):
    """True for a call that does new work: one of WORK or an MCP tool, but for a git call that commits or looks."""
    tool = event.get("tool_name")
    if not isinstance(tool, str):
        return False
    if tool == "Bash":
        given = event.get("tool_input")
        command = given.get("command") if isinstance(given, dict) else None
        return not (isinstance(command, str) and GIT.match(command))
    return tool in WORK or tool.startswith("mcp__")


def why(pause, start, minutes, margin, now):
    """The reason new work is refused now, or None."""
    if pause is not None and pause.exists():
        return PAUSED
    if start is not None:
        try:
            began = start.stat().st_mtime
        except OSError:
            return None
        if now >= began + (minutes - margin) * 60:
            return BUDGET.format(left=max(0, round((began + minutes * 60 - now) / 60)))
    return None


def decide(event, pause, start=None, minutes=0, margin=0, now=None):
    """The hook's output for one PreToolUse event: a deny decision, or None to let the call go on."""
    reason = why(pause, start, minutes, margin, time.time() if now is None else now)
    if reason is None or not new_work(event):
        return None
    reason += SUBAGENT if event.get("agent_id") else MAIN
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


RESULT_TOOL = "StructuredOutput"
QUIET = ("needs-input", "rescope", "failed")
MAX_LEFTOVERS_TOLD = 20
LEFTOVERS = ("Before you return: the checkout has {what} you didn't commit: {paths}. Commit what is part of the work, and "
             "remove what isn't (a probe or scratch file), then return again. A change to a tracked file must be "
             "committed or restored, or the result is refused. An untracked file never stops the result: it isn't "
             "published, and the PR names it. If you can't remove one (the Write tool can create files where your "
             "sandboxed Bash can't delete them), say nothing more about it and return again.")


def leftovers(workspace, excludes):
    """What the checkout holds that isn't committed, as agent_job.sh bundle reads it (leftovers.py), or None when git
    can't say."""
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    try:
        import leftovers as lo
        cwd = os.getcwd()
        os.chdir(workspace)
        try:
            tracked, untracked = lo.status(excludes)
        finally:
            os.chdir(cwd)
    except Exception:  # noqa: BLE001 - the hook never strands the run
        return None
    return tracked, untracked


def before_result(event, state, workspace, excludes):
    """A deny decision for the main agent's result call while the checkout holds leftovers it hasn't been told about,
    or None. STATE keeps the last set it was told, so the same set goes through the second time."""
    if event.get("tool_name") != RESULT_TOOL or event.get("agent_id"):
        return None
    # Only a result that publishes: a question, a rescope or a failure commits nothing it wasn't told to (a question
    # after committed work publishes that, and anything else is named and left), so the check would only tell the agent
    # to do what its skill says not to.
    given = event.get("tool_input")
    if isinstance(given, dict) and given.get("status") in QUIET:
        return None
    found = leftovers(workspace, excludes)
    if not found or not (found[0] or found[1]):
        return None
    tracked, untracked = found
    told = json.dumps({"tracked": sorted(tracked), "untracked": sorted(untracked)})
    try:
        if state.read_text() == told:
            return None
    except OSError:
        pass
    try:
        state.write_text(told)
    except OSError:
        return None
    paths = (tracked + untracked)[:MAX_LEFTOVERS_TOLD]
    more = len(tracked) + len(untracked) - len(paths)
    what = " and ".join(x for x in ("changes to tracked files" if tracked else "", "untracked files" if untracked else "")
                        if x)
    reason = LEFTOVERS.format(what=what, paths=", ".join(paths) + (f", and {more} more" if more > 0 else ""))
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def arguments(argv):
    p = argparse.ArgumentParser(prog="pause_hook.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("install", "check"):
        s = sub.add_parser(name)
        if name == "install":
            s.add_argument("settings")
        s.add_argument("--pause")
        s.add_argument("--start")
        s.add_argument("--minutes", type=int, default=0)
        s.add_argument("--margin", type=int, default=0)
        s.add_argument("--leftovers")
        s.add_argument("--excludes", default="/dev/null")
        s.add_argument("--workspace")
    a = p.parse_args(argv)
    if a.pause is None and a.leftovers is None:
        p.error("--pause or --leftovers: a hook with neither does nothing")
    if a.start is not None and not 0 <= a.margin < a.minutes:
        p.error("--start needs --minutes above --margin")
    return a


def install(a):
    command = [sys.executable, "-I", str(pathlib.Path(__file__).resolve()), "check"]
    if a.pause is not None:
        command += ["--pause", a.pause]
    if a.start is not None:
        command += ["--start", a.start, "--minutes", str(a.minutes), "--margin", str(a.margin)]
    if a.leftovers is not None:
        command += ["--leftovers", a.leftovers, "--excludes", a.excludes, "--workspace", a.workspace or os.getcwd()]
    settings = {
        "allowManagedHooksOnly": True,
        "hooks": {"PreToolUse": [{"matcher": "*", "hooks": [
            {"type": "command", "command": shlex.join(command), "timeout": 10}]}]},
    }
    path = pathlib.Path(a.settings)
    if path.exists():
        # The job image ships none; one that does needs its settings merged by hand, not overwritten.
        sys.exit(f"pause_hook.py: {path} exists already; refusing to replace it")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2) + "\n")
    os.chmod(path, 0o644)


def check(a):
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    if not isinstance(event, dict):
        return
    pause, start = pathlib.Path(a.pause) if a.pause else None, pathlib.Path(a.start) if a.start else None
    out = decide(event, pause, start, a.minutes, a.margin)
    # The leftover check only while the agent may still act: not paused, and not past the time budget.
    if out is None and a.leftovers and why(pause, start, a.minutes, a.margin, time.time()) is None:
        out = before_result(event, pathlib.Path(a.leftovers), a.workspace or os.getcwd(), a.excludes)
    if out is not None:
        print(json.dumps(out))


def main(argv=None):
    a = arguments(sys.argv[1:] if argv is None else argv)
    if a.cmd == "install":
        install(a)
    else:
        check(a)


if __name__ == "__main__":
    main()
