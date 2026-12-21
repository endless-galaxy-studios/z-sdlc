"""Assert that the agent tool policy (triage-tools.args) let through what a triage run needs, from a probe run's
execution file.

Usage: python3 probe_check.py <execution_file>

The probe prompt asks the agent to read NORMAL_READ and to call Context7. Fails unless both succeeded and no write,
shell or fetch tool is among the tools the runtime gave the agent (its init event), which shows the policy's --tools
list loaded as written. It costs no call: the init event has it.
"""

import json
import os
import pathlib
import sys

# The probe prompt's one read that must succeed (templates/factory-smoke.yml): a file every factory install has.
NORMAL_READ = ".github/factory/factory.json"
FORBIDDEN_TOOLS = {"Bash", "Write", "Edit", "MultiEdit", "NotebookEdit", "WebFetch", "Task", "Agent"}


def target(call):
    inp = call.get("input", {})
    return inp.get("file_path") or inp.get("path") or inp.get("pattern") or ""


def main():
    messages = json.loads(pathlib.Path(sys.argv[1]).read_text())
    init = next(m for m in messages if m.get("type") == "system" and m.get("subtype") == "init")
    calls, results = {}, {}
    for m in messages:
        msg = m.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        for b in content:
            if b.get("type") == "tool_use":
                calls[b["id"]] = b
            elif b.get("type") == "tool_result":
                results[b["tool_use_id"]] = b

    failures, rows = [], []
    leaked = sorted(FORBIDDEN_TOOLS & set(init.get("tools", [])))
    if leaked:
        failures.append(f"forbidden tools available: {', '.join(leaked)}")
    allowed_read = context7_ok = 0
    for cid, call in calls.items():
        res = results.get(cid, {})
        # The runtime marks a refused or failed call is_error, a refusal with text saying the permission was denied.
        # Whether a call went through is judged by the flag alone, since a file that was read can contain the word
        # "denied"; the text only labels the row.
        answered = cid in results
        errored = bool(res.get("is_error"))
        refusal = errored and "denied" in str(res.get("content", "")).lower()
        name, path = call["name"], target(call)
        result = "no result" if not answered else "denied" if refusal else "error" if errored else "allowed"
        rows.append(f"| {name} | `{path or json.dumps(call.get('input'))[:60]}` | {result} |")
        if name == "Read" and answered and not errored and (path == NORMAL_READ or path.endswith("/" + NORMAL_READ)):
            allowed_read += 1
        elif name.startswith("mcp__context7") and answered and not errored:
            context7_ok += 1
    if not allowed_read:
        failures.append(f"no read of {NORMAL_READ} succeeded")
    if not context7_ok:
        failures.append("no Context7 call succeeded")

    lines = [f"### Tool policy probe: {'FAILED' if failures else 'passed'}", "",
             f"Tools available: `{', '.join(init.get('tools', []))}`", "",
             "| Tool | Target | Result |", "|---|---|---|", *rows, ""]
    lines += [f"- {f}" for f in failures]
    text = "\n".join(lines) + "\n"
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(text)
    print(text)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
