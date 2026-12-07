"""Judge factory-smoke's ceiling probe from the agent step's execution file.

Usage: python3 -I ceiling_check.py <execution-file> <ceiling ms>

A project that raises limits.command_minutes gets that ceiling as BASH_MAX_TIMEOUT_MS in its implement and revise
agent steps (agent_job.sh workspace writes it), so one Bash call may run past Claude Code's default of 10 minutes: a
serial test suite, say. If the variable never reached Claude Code, the first such call in a real run would be killed
at 10 minutes. The probe asks for exactly one call that runs 10.5 minutes with a 12-minute timeout. This checks, from
the runtime's record (not the agent's report), that it was that call, that the timeout asked for is within the
recorded ceiling, and that it finished and printed its word.
"""

import json
import sys

# Waits in Python, not with `sleep`: recent Claude Code refuses a foreground `sleep N` followed by another command.
COMMAND = "/usr/local/bin/python3 -c 'import time; time.sleep(630)' && echo ceiling-ok"
TIMEOUT_MS = 720000


def text(result):
    c = (result or {}).get("content")
    return c if isinstance(c, str) else "\n".join(x.get("text", "") for x in c or [] if isinstance(x, dict))


def judge(messages, ceiling_ms):
    """The failures, one line each."""
    uses, results = [], {}
    for m in messages:
        msg = m.get("message") if isinstance(m, dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        for b in content if isinstance(content, list) else []:
            if b.get("type") == "tool_use":
                uses.append(b)
            elif b.get("type") == "tool_result":
                results[b.get("tool_use_id")] = b
    if ceiling_ms < TIMEOUT_MS:
        return [f"the recorded ceiling, {ceiling_ms} ms, is below the probe's {TIMEOUT_MS} ms timeout"]
    calls = [u for u in uses if u.get("name") != "TodoWrite"]
    if len(calls) != 1 or calls[0].get("name") != "Bash":
        return [f"expected exactly one Bash call, found: {', '.join(str(u.get('name')) for u in calls) or 'none'}"]
    inp = calls[0].get("input") or {}
    failures = []
    if str(inp.get("command", "")).strip() != COMMAND:
        failures.append(f"the Bash call ran {str(inp.get('command', ''))[:120]!r}, not {COMMAND!r}")
    if inp.get("timeout") != TIMEOUT_MS:
        failures.append(f"the Bash call asked for a timeout of {inp.get('timeout')!r} ms, not {TIMEOUT_MS}")
    res = results.get(calls[0].get("id"))
    # A whole line: a refusal that quotes the command holds the word too.
    lines = [line.strip() for line in text(res).splitlines()]
    if res is None or res.get("is_error") or "ceiling-ok" not in lines:
        failures.append("the call didn't finish with ceiling-ok, so the ceiling held at Claude Code's default: "
                        f"{text(res)[-300:]!r}")
    return failures


def main():
    exec_file, ceiling = sys.argv[1], sys.argv[2]
    if not ceiling.isdigit():
        print(f"::error::no ceiling to judge against (BASH_MAX_TIMEOUT_MS is {ceiling!r})")
        return 1
    failures = judge(json.load(open(exec_file)), int(ceiling))
    print(f"### Bash ceiling: {'FAILED' if failures else 'passed'}\n")
    print(f"One call of {COMMAND!r} with a {TIMEOUT_MS} ms timeout, under a ceiling of {ceiling} ms: "
          f"{'it ran past 10 minutes' if not failures else 'it did not finish'}.")
    for f in failures:
        print(f"::error::{f}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
