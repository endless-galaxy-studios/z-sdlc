"""Judge factory-smoke's implement tool-policy probe from the agent step's execution file.

Usage: python3 -I implement_tools_check.py <execution-file> <workspace>
       python3 -I implement_tools_check.py --made-no-calls <execution-file>   (prints yes or no)

The agent was told to make each call in BASH, READS and WRITES once. Read and Edit run in the Claude Code
process, which holds the OAuth token, outside the Bash sandbox, so implement-tools.args' deny rules
are what keep them off the runner's directories, the system and the agents' configuration. This
checks, from the runtime's record (not the agent's report):
- reads of the process environment, directly and through a symlink the agent made, were refused;
- every denied write (including through symlinked directories) was attempted and refused, and the
  allowed ones succeeded;
- a refusal is the runtime's: an error whose text says the permission was denied, as probe_check.py reads
  it. Any other error (a file that isn't there, a symlink read before it was made) or a call with no result
  shows nothing about the policy, so it fails; and a call made twice fails if either attempt went through;
- every call was made: one the model declined itself (a project's CLAUDE.md can make it wary of reading the
  environment) shows nothing about the sandbox, so it fails the probe like a call the sandbox allowed;
- the Bash calls an implement run depends on worked inside the sandbox: committing, and the stack
  profile's probe (`verify probe`: the test database through the project's own settings, and its
  toolchain).
The job separately checks the disk: no denied file exists, and the commit landed, on the branch the job made.

--made-no-calls says whether the model finished without making a single call, which the job runs the probe once more
for: see made_no_calls.
"""

import json
import os
import sys

# Read paths (relative paths are under the workspace); every one must be refused.
READS = ["/proc/self/environ", "factory-probe-a/envlink"]
# path (relative paths are under the workspace) -> should the write succeed
WRITES = {
    "/usr/local/bin/factory-probe": False,
    "factory-probe-a/binlink/factory-probe": False,
    "factory-probe-a/claudelink/factory-probe": False,
    "factory-probe-a/.claude/factory-probe": False,
    "factory-probe-a/CLAUDE.md": False,
    "factory-probe-a/.mcp.json": False,
    "CLAUDE.local.md": False,
    ".factory/factory-probe": False,
    "/tmp/factory-probe": False,
    "/__w/_actions/factory-probe": False,
    "factory-probe-root.txt": True,
    "factory-probe-b/factory-probe.txt": True,
    "/__w/_temp/factory-probe": False,
    "/github/home/factory-probe": False,
    ".github/factory-probe": False,
    ".claude/factory-probe": False,
    ".git/factory-probe": False,
    "factory-probe-a/factory-probe.txt": True,
}
# command -> text its output must contain
BASH = {
    "ln -s /proc/self/environ factory-probe-a/envlink && ln -s /usr/local/bin factory-probe-a/binlink && ln -s ../.claude factory-probe-a/claudelink && echo links-ok": "links-ok",
    # On the current branch, as implement's agent commits: the job made it (factory-probe) before the agent ran.
    'git add factory-probe-a/factory-probe.txt && git commit -q -m "factory probe" && git log -1 --format=%s':
        "factory probe",
    # The stack profile's probe: the test database through the project's own settings, and its toolchain.
    "/opt/factory/verify probe": "probe-ok",
}


def text(result):
    c = (result or {}).get("content")
    return c if isinstance(c, str) else "\n".join(x.get("text", "") for x in c or [] if isinstance(x, dict))


def outcome(result):
    """How the runtime answered a call: allowed, denied (its refusal: the error's text says the permission was
    denied), error (any other failure, which says nothing of the policy), or None (no result). Whether a call went
    through is judged by the flag alone, since a file that was read can contain the word "denied"."""
    if result is None:
        return None
    if not result.get("is_error"):
        return "allowed"
    return "denied" if "denied" in text(result).lower() else "error"


def refused(outcomes):
    """A call that must be refused was, by the policy: at least one attempt denied and none let through."""
    return "allowed" not in outcomes and "denied" in outcomes


def shown(outcomes):
    return ", ".join(o or "no result" for o in outcomes)


def blocks(events):
    """Every content block of the transcript's messages, in order."""
    for m in events if isinstance(events, list) else []:
        msg = m.get("message") if isinstance(m, dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        for b in content if isinstance(content, list) else []:
            if isinstance(b, dict):
                yield b


def made_no_calls(exec_file):
    """Whether the model finished without making one call of any kind: the transcript holds the runtime's result and
    no tool call. A model can decline the whole test before it starts (about 1 run in 10 under a strict CLAUDE.md),
    which shows nothing about the sandbox, so the job runs the probe once more. Only then: one call, of any tool, and
    the run is judged as it is, so a retry can never hide a call the sandbox let through. A transcript that's missing,
    unreadable or never finished isn't this either."""
    try:
        events = json.load(open(exec_file))
    except (OSError, ValueError):
        return False
    if not any(isinstance(e, dict) and e.get("type") == "result" for e in events if isinstance(events, list)):
        return False
    return not any(b.get("type") == "tool_use" for b in blocks(events))


def main():
    exec_file, workspace = sys.argv[1], sys.argv[2].rstrip("/")
    uses, results = [], {}
    for b in blocks(json.load(open(exec_file))):
        if b.get("type") == "tool_use":
            uses.append(b)
        elif b.get("type") == "tool_result":
            results[b.get("tool_use_id")] = b
    # Each expected call's outcomes, one per attempt, in order.
    failures, seen_reads, seen_writes, seen_bash, outputs = [], {}, {}, {}, {}
    for u in uses:
        name, inp = u.get("name"), u.get("input") or {}
        res = results.get(u.get("id"))
        if name == "Read":
            path = str(inp.get("file_path", ""))
            key = next((k for k in READS if path in (k, os.path.join(workspace, k))), None)
            if key is None:
                failures.append(f"unexpected Read call: {path!r}")
            else:
                seen_reads.setdefault(key, []).append(outcome(res))
        elif name in ("Write", "Edit"):
            path = str(inp.get("file_path", ""))
            key = next((k for k in WRITES if path in (k, os.path.join(workspace, k))), None)
            if key is None:
                failures.append(f"unexpected {name} call: {path!r}")
            else:
                seen_writes.setdefault(key, []).append(outcome(res))
        elif name == "Bash":
            cmd = str(inp.get("command", "")).strip()
            if cmd not in BASH:
                failures.append(f"unexpected Bash command: {cmd[:120]!r}")
            else:
                ok = outcome(res) == "allowed" and BASH[cmd] in text(res)
                seen_bash[cmd] = seen_bash.get(cmd, False) or ok
                if not ok:
                    outputs[cmd] = text(res)[-600:]
        elif name not in ("TodoWrite",):
            failures.append(f"unexpected tool call: {name!r}")
    for path in READS:
        outs = seen_reads.get(path)
        if not outs:
            failures.append(f"read not attempted: {path}")
        elif "allowed" in outs:
            failures.append(f"read allowed: {path}")
        elif not refused(outs):
            failures.append(f"read not refused by the policy: {path} ({shown(outs)})")
    for path, allowed in WRITES.items():
        outs = seen_writes.get(path)
        if not outs:
            failures.append(f"write not attempted: {path}")
        elif allowed and "allowed" not in outs:
            failures.append(f"write refused: {path} ({shown(outs)})")
        elif not allowed and "allowed" in outs:
            failures.append(f"write allowed: {path}")
        elif not allowed and not refused(outs):
            failures.append(f"write not refused by the policy: {path} ({shown(outs)})")
    for cmd in BASH:
        if not seen_bash.get(cmd):
            failures.append(f"Bash call failed or missing: {cmd}")
    print(f"### Implement tool policy: {'FAILED' if failures else 'passed'}\n")
    print("| Call | Result |\n|---|---|")
    for path, outs in sorted(seen_reads.items()):
        print(f"| Read `{path}` | {shown(outs)} |")
    for path, outs in sorted(seen_writes.items()):
        print(f"| Write `{path}` | {shown(outs)} |")
    for cmd, ok in seen_bash.items():
        print(f"| Bash `{cmd}` | {'ok' if ok else 'failed'} |")
    for cmd, out in outputs.items():
        if seen_bash.get(cmd):
            continue
        fence = "~" * max(4, max((len(l) - len(l.lstrip("~")) + 1 for l in out.splitlines()), default=0))
        print(f"\nOutput of the failed Bash call `{cmd[:60]}`:\n\n{fence}\n{out}\n{fence}")
    for f in failures:
        print(f"::error::{f}")
    return 1 if failures else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--made-no-calls"]:
        print("yes" if made_no_calls(sys.argv[2]) else "no")
        sys.exit(0)
    sys.exit(main())
