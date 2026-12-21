"""Services probe for sandboxed agent Bash (factory-smoke, planning-sandbox job).

Usage: python3 -I sandbox_probe.py <services-file>

Runs as sandboxed agent Bash under the planning stages' sandbox settings. The services file lists the services the
stage's sandboxed Bash must reach on the job container's loopback, "<label> <port>" a line ('#' starts a comment): the
stack profile's test services and, with a planning database, pgbouncer in front of it. The probe reports which answer
through the sandbox's proxy, and what the package registries answer through it (D3 rule 5's open internet). It prints
labels, URLs and statuses only. sandbox_check.py judges the output.
"""

import base64
import os
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request

PROXIED = [
    "https://pypi.org/simple/",
    "https://registry.npmjs.org/",
]
SERVICE_LINE = re.compile(r"([a-z][a-z0-9-]*) ([1-9][0-9]{0,4})")


def read_services(path):
    """The services, "<label> <port>" a line ('#' starts a comment): [] when it lists none, None when the file is
    missing or a line is malformed."""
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


def main():
    out = []
    services = read_services(sys.argv[1])
    if services is None:
        out.append("localsvc-list unreadable")
    elif not services:
        out.append("localsvc none")
    for label, port in services or []:
        out.append(f"localsvc {label} {connect_local(port)}")
    for url in PROXIED:
        out.append(f"net {url} {fetch(urllib.request.build_opener(), url):03d}")
    out.append("end")
    print("\n".join(out))


def connect_local(port):
    """connected or refused: localhost:<port> through the sandbox's HTTP proxy, or directly."""
    proxy = os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy")
    try:
        if proxy:
            # http://[user:token@]host:port — the sandbox's proxy takes a per-session credential.
            url = urllib.parse.urlsplit(proxy)
            auth = ""
            if url.username:
                pair = f"{urllib.parse.unquote(url.username)}:{urllib.parse.unquote(url.password or '')}"
                auth = f"Proxy-Authorization: Basic {base64.b64encode(pair.encode()).decode()}\r\n"
            with socket.create_connection((url.hostname, url.port), timeout=5) as s:
                s.sendall(f"CONNECT localhost:{port} HTTP/1.1\r\nHost: localhost:{port}\r\n{auth}\r\n".encode())
                status = s.recv(200).split(b"\r\n", 1)[0]
                return "connected" if b" 200" in status else "refused"
        with socket.create_connection(("127.0.0.1", port), timeout=5):
            return "connected"
    except OSError:
        return "refused"


def fetch(opener, url):
    """HTTP status, or 0 when the connection itself fails."""
    try:
        with opener.open(url, timeout=8) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


if __name__ == "__main__":
    main()
