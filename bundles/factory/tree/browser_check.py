"""Judge browser_probe.mjs output: factory-smoke's browser-host job (process/factory.md, D6).

Usage: python3 -I browser_check.py <output> [gpu|nogpu] [<first browser.allow host, or "">]

The probe ran as sandboxed agent Bash, under the implement stage's sandbox with the route added. It connected to the
browser host's front end through with-browser. The browser loaded the app the probe started on its own command's
loopback, with its WebSocket. WebGL renders on the GPU (unless the project's browser block says the host has none). A
screenshot, the trace and the video came back to the client. The outside world, by name and by address, is refused,
and no credential is seen, by name or by value. The sandbox's proxy refuses the browser host's next port, since the
stage's sandbox allows the one front end's port. Given the project's first allowed outside host (browser.allow),
Node's fetch reaches it through the sandbox's proxy: the path a project's route helper depends on. With the entry's
probe path, the probe's GET of it must answer 2xx, so the host serves what specs fetch; without one, any answer to a
HEAD of its root counts. With none allowed, the probe says so. The filmed pass's overlay (evidence_film.mjs): the
same stepped move, filmed and not, hits the same elements and sends the same pointer coordinates, an observer of the
body sees nothing, the pointer is drawn, and each step of a filmed gesture is held. A proof's (video, no --film)
pointer is drawn the same way, with the same hits, path and body as the plain run, no caption, and a gesture that
paces and counts nothing (film-proof). Its pace checks, by count and logged reason: what page.mouse and page.keyboard send (a double-click and
a bare down too) counts as paced, and a locator click where the pointer already is, after a double-click too, as
unpaced (film-claims); presses, keys and moves into or across a frame, one inside an open shadow root too, as not
checked or unpaced as the module's rules say (film-frames), and a move across or into a frame in a closed shadow root
as unpaced, by the jump the page saw, with where a move ended inside it not checked, never read as a locator's move.
The gesture's "Watch" caption is gone after it (film-caption), and its typed keys arrive at least half of STEP_MS
apart (film-typed).

The job copies this file out of the workspace before the agent runs.
"""

import os
import secrets
import sys

CHECKS = {
    "connect": "ok",
    "app": "loaded",
    "websocket": "echoed",
    "screenshot": "png",
    "trace": "zip",
    "video": "webm",
    "film-hits": "same",
    "film-path": "same",
    "film-observed": "none",
    "film-drawn": "drawn",
    "film-paced": "paced",
    "film-proof": "drawn",
    "film-claims": "checked",
    "film-frames": "checked",
    "film-caption": "cleared",
    "film-typed": "spaced",
    "outside-name": "refused",
    "outside-ip": "refused",
    "credentials": "clean",
    "narrow": "refused",
}
WHY = {
    "connect": "the client could not connect to the browser host",
    "app": "the browser did not load the app from the client's loopback",
    "websocket": "the app's WebSocket did not round-trip through the tunnel",
    "screenshot": "no screenshot came back",
    "trace": "no trace came back",
    "video": "no video came back",
    "narrow": "the sandbox's proxy didn't refuse the browser host's next port",
    "gpu": "WebGL renders in software",
    "film-hits": "the filmed pass's overlay changed what elementFromPoint finds",
    "film-path": "a filmed gesture sent the pointer along a different path than the same move unfilmed",
    "film-observed": "the filmed pass's overlay showed up for an observer of the page's body",
    "film-drawn": "the filmed pass drew no pointer",
    "film-paced": "a filmed gesture didn't hold each step for a person to see",
    "film-proof": "the proof's video wasn't drawn as the filmed pass's is, or the drawing changed what the page "
                  "received, or the proof showed a caption, or its gesture was paced or counted",
    "film-claims": "the filmed pass's pace checks didn't tell what page.mouse and page.keyboard sent from what went "
                   "around them, so a video's claim to be filmed at a person's pace can't be trusted",
    "film-frames": "the filmed pass's frame checks didn't tell a press, key or move into a frame from what the page "
                   "itself received, so a video's claim to be filmed at a person's pace can't be trusted near a frame",
    "film-typed": "a filmed gesture's typed string wasn't spaced out, so it appeared at once under a claim of a person's "
                  "pace",
    "film-caption": "a gesture's \"Watch\" caption didn't show during it, or stayed after it, so what followed read as "
                    "part of the gesture",
    "allowed": "Node's fetch didn't reach the project's allowed outside host (browser.allow): a spec's context.route "
               "helper can't serve it",
}


def results(lines):
    """{check: (result, detail)} from the probe's lines, up to its end marker; a repeated check keeps its first."""
    seen = {}
    for line in lines:
        parts = line.split(" ", 2)
        if len(parts) >= 2 and parts[0] not in seen and parts[0] not in ("secret", "env-name"):
            seen[parts[0]] = (parts[1], parts[2] if len(parts) > 2 else "")
    return seen


def judge(lines, gpu=True, allow=None):
    """allow: the project's first browser.allow host ("" when it has none), or None to leave the check out."""
    failures = []
    got = results(lines)
    if allow is not None:
        want_allowed, detail = ("reached", allow) if allow else ("none", "")
        if "allowed" not in got:
            failures.append("probe output has no 'allowed' line")
        elif got["allowed"][0] != want_allowed or (allow and got["allowed"][1].split(" ", 1)[0] != allow):
            reason = WHY["allowed"] if allow else "the probe saw an allowed host, but factory.json's browser.allow has none"
            if allow and got["allowed"][0] == "answered":
                reason = ("the project's allowed outside host answered browser.allow's probe path with a status other "
                          "than 2xx: it doesn't serve what the specs fetch")
            failures.append(f"{reason}: {got['allowed'][0]} {got['allowed'][1]}".rstrip())
    for check, result in CHECKS.items():
        if check not in got:
            failures.append(f"probe output has no '{check}' line")
        elif got[check][0] != result:
            detail = got[check][1]
            reason = WHY.get(check) or f"{check}: expected {result}"
            if check in ("outside-name", "outside-ip"):
                reason = f"the sandboxed client reached the outside world through the browser ({check})"
            elif check == "credentials":
                reason = "a credential is visible to sandboxed Bash"
            failures.append(f"{reason}: {got[check][0]} {detail}".rstrip())
    if gpu:
        if "gpu" not in got:
            failures.append("probe output has no 'gpu' line")
        elif got["gpu"][0] != "hardware":
            failures.append(f"{WHY['gpu']}: {got['gpu'][1]}")
    failures += [f"credential visible: {l}" for l in lines if l.startswith(("secret ", "env-name "))]
    if "probe" in got:
        failures.append(f"the probe crashed: {got['probe'][1]}")
    return failures


def main():
    path = sys.argv[1]
    gpu = (sys.argv[2] if len(sys.argv) > 2 else "gpu") != "nogpu"
    allow = sys.argv[3] if len(sys.argv) > 3 else None
    shown = open(path).read().splitlines()
    failures = []
    # Claude Code appends its own notes after a command's output: judge the probe's lines up to its end marker.
    if "end" in shown:
        lines = shown[:shown.index("end") + 1]
    else:
        lines = shown
        failures.append("probe output is incomplete (no end marker)")
    if any(l.startswith("UNAVAILABLE: browser host") for l in shown):
        failures.append("with-browser found no browser host: " + next(l for l in shown if l.startswith("UNAVAILABLE")))
    failures += judge(lines, gpu, allow)

    # The output is agent-influenced: stop workflow-command parsing and fence it safely.
    token = secrets.token_hex(16)
    fence = "~" * max([3] + [len(l.lstrip(" ")) - len(l.lstrip(" ").lstrip("~")) + 1 for l in shown])
    body = [f"### Browser host probe: {'FAILED' if failures else 'passed'}", "",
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
