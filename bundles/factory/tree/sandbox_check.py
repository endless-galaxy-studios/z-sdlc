"""Judge sandbox_probe.py output.

Usage: python3 -I sandbox_check.py <agent-output> <services>

The probe ran as sandboxed agent Bash under the planning stages' sandbox settings (factory-smoke's planning-sandbox
job). Every service the services file lists ("<label> <port>" a line: the stack profile's test services and, with a
planning database, pgbouncer in front of it) must answer through the sandbox's proxy, and the package registries
must answer through it too (D3 rule 5's open internet). A missing or malformed services file fails.

The job copies this file out of the workspace before the agent runs.
"""

import os
import re
import secrets
import sys

REACHABLE = {"https://pypi.org/simple/", "https://registry.npmjs.org/"}
REQUIRED_KINDS = ["localsvc", "net"]
SERVICE_LINE = re.compile(r"([a-z][a-z0-9-]*) ([1-9][0-9]{0,4})")


def read_services(path):
    """The services the probe must reach on the job container's loopback, "<label> <port>" a line: [] when it lists
    none, None when it's missing or a line is malformed (the probe parses it the same way)."""
    try:
        text = open(path).read()
    except OSError:
        return None
    services = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        m = SERVICE_LINE.fullmatch(line)
        if not m or int(m[2]) > 65535:
            return None
        services.append((m[1], int(m[2])))
    return services


def services_answered(lines, services):
    """Each listed service answers through the sandbox's proxy."""
    if services is None:
        return ["the services file is missing or malformed"]
    return [f"service unreachable: {label}" for label, _ in services if f"localsvc {label} connected" not in lines]


def judge_agent(lines, services):
    failures = services_answered(lines, services)
    seen = {}
    for l in lines:
        parts = l.split()
        if len(parts) == 3 and parts[0] == "net" and parts[2].isdigit():
            seen.setdefault(parts[1], int(parts[2]))
    for url in sorted(REACHABLE):
        if url not in seen:
            failures.append(f"probe output has no line for {url}")
        elif not 200 <= seen[url] < 400:
            failures.append(f"package registry unreachable through the proxy: {url} ({seen[url]:03d})")
    return failures


def main():
    path = sys.argv[1]
    shown = open(path).read().splitlines()
    failures = []
    # Claude Code appends its own notes (such as <sandbox_violations>) after a command's output:
    # judge the probe's lines up to its end marker, show everything.
    if "end" in shown:
        lines = shown[:shown.index("end") + 1]
    else:
        lines = shown
        failures.append("probe output is incomplete (no end marker)")
    kinds = {l.split(" ", 1)[0] for l in lines}
    failures += [f"probe output has no '{k}' line" for k in REQUIRED_KINDS if k not in kinds]
    failures += judge_agent(lines, read_services(sys.argv[2]))

    # The output is agent-influenced: stop workflow-command parsing and fence it safely.
    token = secrets.token_hex(16)
    fence = "~" * max([3] + [len(l.lstrip(" ")) - len(l.lstrip(" ").lstrip("~")) + 1 for l in shown])
    body = [f"### Planning sandbox's services: {'FAILED' if failures else 'passed'}", "",
            fence, *shown, fence, "", *[f"- {f}" for f in failures]]
    print(f"::stop-commands::{token}")
    print("\n".join(body))
    print(f"::{token}::")
    for f in failures:
        print(f"::error::{f}")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as s:
            s.write("\n".join(body) + "\n")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
