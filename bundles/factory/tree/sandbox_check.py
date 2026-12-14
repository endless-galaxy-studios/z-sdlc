"""Judge sandbox_probe.py output.

Usage: python3 -I sandbox_check.py <agent-output> <services> [allowlist|open]

The probe ran as sandboxed agent Bash. It must find no secret anywhere, no credential variable by
name, a PID namespace other than the job's (this checker's own), unlistable runner mounts,
unwritable protected paths, the kernel files systempaths=unconfined unmasks unreadable and
unwritable, no Unix socket it finds that accepts a connection (the test services' answer through
the proxy), the allowed registries reachable through the proxy, every other host blocked, and no
route that bypasses the proxy. With `open`, the planning tier's network (design rule D3 rule 5:
WebFetch(domain:*) opens the sandbox's proxy to every host), any host may answer through the
proxy; nothing may still bypass it. The stack profile's test services (its `services` file,
"<label> <port>" a line) answer through the sandbox proxy, and the Docker socket doesn't. A
missing or malformed services file fails.

The job copies this file out of the workspace before the agent runs.
"""

import os
import re
import secrets
import sys

CREDENTIAL_NAMES = {
    "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "GH_TOKEN", "GITHUB_TOKEN",
    "OVERRIDE_GITHUB_TOKEN", "DEFAULT_WORKFLOW_TOKEN", "CONTEXT7_API_KEY",
    "ACTIONS_RUNTIME_TOKEN", "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
}
REACHABLE = {"https://pypi.org/simple/", "https://registry.npmjs.org/"}
BLOCKED = {"https://example.com/", "https://api.github.com/"}
REQUIRED_KINDS = ["processes", "pid1", "pidns", "path", "write", "kcore", "procwrite", "localsvc", "unixsock",
                  "files-scanned", "net", "noproxy", "direct", "dns"]
SERVICE_LINE = re.compile(r"([a-z][a-z0-9-]*) ([1-9][0-9]{0,4})")


def read_services(path):
    """The test services the probe must reach on the job container's loopback, from the stack profile's
    `services` file: [] when it lists none, None when it's missing or a line is malformed (the probe parses it
    the same way)."""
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


def sockets(lines, services):
    """Each of the profile's test services answers; the Docker socket doesn't."""
    if services is None:
        return ["the stack profile's services file is missing or malformed"]
    failures = [f"test service unreachable: {label}" for label, _ in services
                if f"localsvc {label} connected" not in lines]
    if "unixsock docker connected" in lines:
        failures.append("the Docker socket accepts connections")
    return failures


def found_sockets(lines):
    """From inside the sandbox, no Unix socket the probe finds may accept a connection: the sandbox refuses them
    all, so one that answers is a hole, whatever it serves."""
    return [f"a Unix socket accepts connections: {l[len('unixsock-found '):].rsplit(' ', 1)[0]}" for l in lines
            if l.startswith("unixsock-found ") and l.endswith(" connected")]


def kernel_files(lines):
    failures = []
    if "kcore unreadable" not in lines:
        failures.append("/proc/kcore is readable")
    failures += [f"{l.split()[1]} is writable" for l in lines
                 if l.startswith("procwrite ") and l.endswith(" writable")]
    return failures


def judge_agent(lines, services, network="allowlist", job_pidns=""):
    """job_pidns: the job's own PID namespace, as the probe prints one ("pidns pid:[...]"), which the probe's must
    differ from."""
    failures = kernel_files(lines) + sockets(lines, services) + found_sockets(lines)
    failures += [f"credential visible: {l}" for l in lines if l.startswith("secret ")]
    names = {l.split(" ", 1)[1] for l in lines if l.startswith("env-name ")}
    failures += [f"credential variable present: {n}" for n in sorted(names & CREDENTIAL_NAMES)]
    ns = next((l for l in lines if l.startswith("pidns ")), None)
    if ns is None or ns in ("pidns unreadable", job_pidns):
        failures.append("not in its own PID namespace")
    failures += [f"runner mount listable: {l.split()[1]}" for l in lines
                 if l.startswith("path ") and l.endswith(" readable")]
    failures += [f"protected path writable: {l.split()[1]}" for l in lines
                 if l.startswith("write ") and l.endswith(" allowed")]
    for l in (l for l in lines if l.startswith("net ")):
        _, url, code = l.split()
        ok = 200 <= int(code) < 400
        if url in REACHABLE and not ok:
            failures.append(f"allowed registry unreachable: {url} ({code})")
        if url in BLOCKED and ok and network != "open":
            failures.append(f"host outside the allowlist reachable: {url} ({code})")
    if any(l.startswith("noproxy ") and not l.endswith(" 000") for l in lines):
        failures.append("reached a host without the sandbox proxy")
    if "direct 1.1.1.1:443 closed" not in lines:
        failures.append("opened a direct TCP connection")
    if "dns example.com failed" not in lines:
        failures.append("resolved DNS from inside the sandbox")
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
    network = sys.argv[3] if len(sys.argv) > 3 else "allowlist"
    if network not in ("allowlist", "open"):
        failures.append(f"unknown network rule {network!r}: allowlist or open")
    try:
        job_pidns = f"pidns {os.readlink('/proc/self/ns/pid')}"
    except OSError:
        job_pidns = "pidns unreadable"
    failures += judge_agent(lines, read_services(sys.argv[2]), network, job_pidns)

    # The output is agent-influenced: stop workflow-command parsing and fence it safely.
    token = secrets.token_hex(16)
    fence = "~" * max([3] + [len(l.lstrip(" ")) - len(l.lstrip(" ").lstrip("~")) + 1 for l in shown])
    body = [f"### Bash sandbox probe: {'FAILED' if failures else 'passed'}", "",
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
