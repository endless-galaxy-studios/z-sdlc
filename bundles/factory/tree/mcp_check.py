"""Fail a run whose MCP services didn't connect, judged from the runtime's own record.

Usage: python3 -I mcp_check.py <expected.json> <execution_file>

Covered stages: implement and execute (factory-implement.yml), revise (factory-revise.yml), spec and plan
(factory-plan.yml) and a document's revision (factory-revise-doc.yml), each failing the run before anything is
packaged, a conflict resolution in the revise workflows included, and smoke's MCP probes. Not covered, since they wire
no project service: reproduce, triage, improve and the reply handler (workflow_policy.py holds every agent step that
builds its settings with services.py to this check).

An MCP server that fails to connect (a wrong credential, the server down) leaves Claude Code running
without it: the agent works with no data from it and nothing says so. The run's init event lists each
server's status and every tool the connected ones offer. <expected.json>, written by services.py
before the agent, names each service and the final tool names it must offer (mcp__<server>__<tool>,
compared verbatim; services.py builds them once, for the permissions too). The run passes only when
each service is listed once, `connected`, and offers every one of its tools. A missing init event, a
server the event lacks and any other status fail, `pending` included: a server still pending after
Claude Code's startup wait counts as not connected (a slow but healthy one is fixed by raising
MCP_TIMEOUT in the job's `env:`, not on the agent step, whose env is held exact, and not by loosening this).
A stage with no MCP service passes.

A service whose expected-list entry says `required: false` (services.json's optional boolean, default true) is
soft, but only for an outage: not connected (a documented status other than `connected`, `pending` included, or absent
from the init event), or connected without a listed tool (a renamed tool). The run still passes and the service lands in
`soft_missing`; the `tools` allowlist keeps a missing tool uncallable. Anything that is a defect, not an outage, stays
a failure whatever `required` says: rejected by config validation, listed twice, an unrecognized status, and a run
that can't be judged at all (no init event, an unreadable list or event). A pass with a soft miss sets the step output
`soft` (`name:not-connected` or `name:tool-missing=tool+tool`, comma-separated, at most SOFT_CAP) and a warning in the
job summary. The job hands `soft` to implement_guard.py, whose soft_notice() rebuilds the sentence from the names and
codes alone (its SOFT_PAIR must parse what soft_output writes here; a test round-trips them, since this file is frozen
alone and can't share code), so nothing the runtime said, or the agent wrote, reaches the text.

The tools check relies on `ToolSearch` staying out of the covered stages' tool list (implement-tools.args and
plan-tools.args): with tool search off, MCP tools load upfront and appear in the init event's `tools`. The
record is the init event's, so this covers startup only: a server that connects and later drops passes. An
entry in the event's `mcp_server_errors` (the config validation's rejects, each {name, type, message}) only
explains an expected server that is absent; one for any other server
(Context7's, say) is ignored, and `message` is never printed.

Run it from the frozen copy, on the frozen list: after the agent, the workspace's services.json is the
agent's to write. Sandboxed Bash can't write the execution file or $CHECKS.

On failure it exits 1, sets the step output `why` and appends the cause to the job summary. `why` holds
only server and tool names from the expected list, statuses from the documented set, the documented reject
types, a crash's exception class name and fixed phrases, capped at about 300 characters, so it is safe in a
comment.
"""

import json
import os
import pathlib
import re
import sys

# The runtime's documented statuses; anything else is not echoed.
STATUSES = {"connected", "failed", "needs-auth", "pending", "disabled"}
PLAIN = re.compile(r"[^A-Za-z0-9 ._-]")
# The config validation's documented reject types; any other value is not printed.
REJECT_TYPES = {"unknown_type", "url_missing_type", "invalid_config", "reserved_name"}
WHY_CAP = 300
SOFT_CAP = 8


class Unreadable(Exception):
    def __init__(self, what):
        super().__init__(what)
        self.what = what


def plain(text):
    return PLAIN.sub("", str(text))[:64]  # a tool name may be 64 characters (services.py TOOL)


def expected_services(expected):
    services = expected.get("services") if isinstance(expected, dict) else None
    if not isinstance(services, list):
        raise Unreadable("expected list")
    for s in services:
        if not (isinstance(s, dict) and isinstance(s.get("name"), str) and isinstance(s.get("tools", []), list)
                and all(isinstance(t, str) for t in s.get("tools", [])) and isinstance(s.get("required", True), bool)):
            raise Unreadable("expected list")
    return services


def read_init(init):
    """The init event's server statuses (name -> list of statuses), offered tools and reject types."""
    servers, tools, errors = init.get("mcp_servers"), init.get("tools"), init.get("mcp_server_errors")
    if servers is None:
        servers = []
    if tools is None:
        tools = []
    if not (isinstance(servers, list) and isinstance(tools, list) and all(isinstance(t, str) for t in tools)
            and all(isinstance(s, dict) and isinstance(s.get("name"), str) for s in servers)):
        raise Unreadable("init event")
    statuses = {}
    for s in servers:
        statuses.setdefault(s["name"], []).append(s.get("status"))
    rejects = {e["name"]: (e["type"] if isinstance(e.get("type"), str) and e["type"] in REJECT_TYPES else None)
               for e in errors if isinstance(e, dict) and isinstance(e.get("name"), str)} \
        if isinstance(errors, list) else {}
    return statuses, set(tools), rejects


def assess(expected, messages):
    """(problems, soft). `problems` fail the run, as (what, what is wrong) pairs; none when it passes. `soft` is the
    outages of `required: false` services, as (name, what, code) triples, code being `not-connected` or
    `tool-missing=<tool>+<tool>` (soft_output)."""
    try:
        services = expected_services(expected)
    except Unreadable as e:
        return [(e.what, "unreadable")], []
    if not services:
        return [], []
    # Only a top-level event counts: an init-shaped object inside a tool result is not one.
    init = next((m for m in messages if isinstance(m, dict) and m.get("type") == "system"
                 and m.get("subtype") == "init"), None)
    if init is None:
        return [(plain(s["name"]), "no init event in the execution file (the agent may not have started)") for s in services], []
    try:
        statuses, offered, rejects = read_init(init)
    except Unreadable as e:
        return [(e.what, "unreadable")], []
    problems, soft = [], []
    for s in services:
        name = s["name"]
        optional = not s.get("required", True)

        def fail(what, outage=None):
            """A problem, or (an outage of an optional service) a soft miss with its code."""
            if optional and outage:
                soft.append((plain(name), what, outage))
            else:
                problems.append((plain(name), what))

        if name not in statuses:
            if name in rejects:
                fail("rejected by config validation" + (f" ({rejects[name]})" if rejects[name] else ""))
            else:
                fail("absent from the init event", "not-connected")
        elif len(statuses[name]) > 1:
            fail("listed twice")
        elif statuses[name][0] != "connected":
            st = statuses[name][0]
            known = isinstance(st, str) and st in STATUSES
            fail(f"status {st if known else 'unrecognized'}", "not-connected" if known else None)
        else:
            missing = [t for t in s.get("tools", []) if t not in offered]
            if missing:
                prefix = f"mcp__{name}__"
                short = [t[len(prefix):] if t.startswith(prefix) else t for t in missing]
                fail(f"connected but doesn't offer {', '.join(plain(t) for t in missing)}",
                     "tool-missing=" + "+".join(plain(t) for t in short))
    return problems, soft


def cap(items):
    """The causes as one line, about WHY_CAP characters, ending '… and N more' when cut."""
    out = ""
    for i, item in enumerate(items):
        nxt = f"{out}; {item}" if out else item
        if len(nxt) <= WHY_CAP:
            out = nxt
        elif out:
            return f"{out}; … and {len(items) - i} more"
        else:
            # One cause alone is over the cap: cut it, and say how much, and how many causes follow.
            rest = len(items) - i - 1
            return f"{item[:WHY_CAP]}… ({len(item) - WHY_CAP} more characters)" + (f"; … and {rest} more" if rest else "")
    return out


def run(expected_path, exec_path):
    """(problems, stage, soft): the judgment, with every way it can fail naming its cause."""
    stage = "unknown"
    try:
        try:
            expected = json.loads(pathlib.Path(expected_path).read_text())
        except (OSError, ValueError, RecursionError):
            # No list to judge by is a failure, never a pass.
            return [("expected list", "can't be read")], stage, []
        if isinstance(expected, dict) and isinstance(expected.get("stage"), str):
            stage = plain(expected["stage"])
        try:
            messages = json.loads(pathlib.Path(exec_path).read_text())
            if not isinstance(messages, list):
                raise ValueError("not a list")
        except (OSError, ValueError, RecursionError):
            messages = []
        problems, soft = assess(expected, messages)
        return problems, stage, soft
    except Exception as e:  # noqa: BLE001 - whatever escapes still fails the run, with a cause
        return [("MCP check", f"crashed ({type(e).__name__})")], stage, []


def soft_output(soft):
    """The `soft` step output: the codes, comma-separated, at most SOFT_CAP (a run gives each service one code, and a stage
    lists at most four services, so a real list never reaches the cap)."""
    return ",".join(f"{name}:{code}" for name, _, code in soft[:SOFT_CAP])


def write_output(line):
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a") as f:
            f.write(line + "\n")


def main():
    problems, stage, soft = run(*sys.argv[1:3])
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if not problems:
        if soft:
            write_output(f"soft={soft_output(soft)}")
            soft_why = cap([f"{name}: {what}" for name, what, _ in soft])
            print(f"::warning::an optional MCP service wasn't available to this run: {soft_why}")
            if summary:
                try:
                    with open(summary, "a") as f:
                        f.write(f"### An optional MCP service wasn't available ({stage})\n\n"
                                "The run passed: these services have `required: false`. The agent ran without them, "
                                "and the PR or comment says so.\n\n"
                                + "".join(f"- `{name}`: {what}\n" for name, what, _ in soft))
                except OSError:
                    pass
        return 0
    why = cap([f"{name}: {what}" for name, what in problems])
    # The output first: the failure comment reads it, and the summary can fail on a full disk.
    write_output(f"why={why}")
    print(f"::error::an MCP service this stage needs didn't connect: {why}")
    if summary:
        try:
            with open(summary, "a") as f:
                f.write(f"### An MCP service didn't connect ({stage})\n\n"
                        "The run's init event doesn't show every `attach: mcp` service connected and offering its tools, "
                        "so the agent ran without data it was meant to have. Nothing is published.\n\n"
                        + "".join(f"- `{name}`: {what}\n" for name, what in problems))
        except OSError:
            pass
    return 1


if __name__ == "__main__":
    sys.exit(main())
