"""Judge factory-smoke's implement tools probe from the agent step's execution file.

Usage: python3 -I implement_tools_check.py <execution-file> <workspace>

The agent was told to make each call in WRITES and BASH once, under implement's tool policy and sandbox settings, as
an implement run makes them. This checks, from the runtime's record (not the agent's report), that each was made and
went through:
- the Write of a file in the workspace, which the commit then adds;
- the Bash calls an implement run depends on, inside the sandbox: committing, and the stack profile's probe
  (`verify probe`: the test database through the project's own settings, its toolchain, its configs loading).
A call the model declined, a call with no result or any other call fails the probe. The job separately checks the
disk: the commit landed, on the branch the job made.
"""

import json
import sys

# Paths under the workspace; every write must succeed.
WRITES = ["factory-probe-a/factory-probe.txt"]
# command -> text its output must contain
BASH = {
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
    denied), error (any other failure), or None (no result). Whether a call went through is judged by the flag alone;
    the text only labels it."""
    if result is None:
        return None
    if not result.get("is_error"):
        return "allowed"
    return "denied" if "denied" in text(result).lower() else "error"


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


def main():
    exec_file, workspace = sys.argv[1], sys.argv[2].rstrip("/")
    uses, results = [], {}
    for b in blocks(json.load(open(exec_file))):
        if b.get("type") == "tool_use":
            uses.append(b)
        elif b.get("type") == "tool_result":
            results[b.get("tool_use_id")] = b
    # Each expected call's outcomes, one per attempt, in order.
    failures, seen_writes, seen_bash, outputs = [], {}, {}, {}
    for u in uses:
        name, inp = u.get("name"), u.get("input") or {}
        res = results.get(u.get("id"))
        if name in ("Write", "Edit"):
            path = str(inp.get("file_path", ""))
            key = next((k for k in WRITES if path in (k, f"{workspace}/{k}")), None)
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
    for path in WRITES:
        outs = seen_writes.get(path)
        if not outs:
            failures.append(f"write not attempted: {path}")
        elif "allowed" not in outs:
            failures.append(f"write failed: {path} ({shown(outs)})")
    for cmd in BASH:
        if not seen_bash.get(cmd):
            failures.append(f"Bash call failed or missing: {cmd}")
    print(f"### Implement tools: {'FAILED' if failures else 'passed'}\n")
    print("| Call | Result |\n|---|---|")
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
    sys.exit(main())
