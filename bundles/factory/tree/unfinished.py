#!/usr/bin/env python3
"""The unfinished-work record: what an implement run left when it stopped before its time limit, so a later run can
carry on from there (z-sdlc's design for v4.0.0, Part 1, § Carrying on unfinished work).

A run that stops itself unfinished returns status unfinished, with what is left as its reason (the time budget in its
prompt; headless-mode.md, Stop before a time limit). The writer job pushes what it committed, and its comment on the
issue starts with this record:

  <!-- factory-unfinished: {"v":1,"pr":45,"head":"<sha>","run":123,"left":"<what is left>","plan":"<path>"} -->

pr and head are the PR the run published to and the commit it pushed; run is the run's ID; left is the result's
reason, agent text, which markers.dump escapes, cut at LEFT_MAX characters. The prose under it says it in full.
What a later run needs to carry on, since a run's inputs can't be read back, is there only when the run had it: plan,
an execution's approved plan, matched whole when it's read. A record from before implement's advisor comparison was
retired may name the comparison's advisor (its PR is on its own branch, factory/<n>-impl-<advisor>): it still reads as
a record, and nothing carries it on.

Implement's continue_pr carries on from a PR's head when the newest record for that PR names that head, as well as
from the head the last finished gate ran on: a push since either wasn't part of the stop. A run that continued and
pushed nothing (it failed early) leaves the head where the record has it, so retrying it is accepted.

  marker <result.json> <pr> <head> <run> [plan]
                                           the record's line when the result is an unfinished stop; nothing otherwise
  find <app_id> <pr> < comments.ndjson     the newest record for that PR among the issue's comments (the App's, in
                                           their leading block), as JSON; {} when there's none
"""

import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import markers  # noqa: E402

NAME = "unfinished"
SHA = re.compile(r"[0-9a-f]{40}")
# What implement's plan input takes (factory-implement.yml, stages.json's execute marker).
PLAN = re.compile(r"docs/current_work/(sdlc-lite|planning)/d[0-9]+[a-z]?_[a-z0-9_]+_plan\.md")
# The advisor a retired comparison run's record names.
ADVISOR = re.compile(r"opus|fable")
# The most of what's left the record carries, in characters: the comment says it all in prose too, and the escaped
# marker stays far below markers.MAX_POST.
LEFT_MAX = 2000


def left(result):
    """What an unfinished stop left (its reason), or None when the result isn't one."""
    if not isinstance(result, dict) or result.get("status") != "unfinished":
        return None
    what = result.get("reason")
    return what.strip() if isinstance(what, str) and what.strip() else None


def record(result, pr, head, run, plan=""):
    """The record's payload, or None when the result isn't an unfinished stop."""
    what = left(result)
    if what is None:
        return None
    if not (isinstance(pr, int) and pr > 0 and SHA.fullmatch(head or "") and isinstance(run, int) and run > 0):
        raise ValueError("a record needs a PR number, a commit and a run ID")
    if plan and not PLAN.fullmatch(plan):
        raise ValueError("a record's plan isn't one implement takes")
    data = {"v": 1, "pr": pr, "head": head, "run": run, "left": what if len(what) <= LEFT_MAX else what[:LEFT_MAX - 1] + "…"}
    return {**data, **({"plan": plan} if plan else {})}


def valid(data):
    """Whether a record's payload is well formed: what a later run is started with is checked whole."""
    return (isinstance(data, dict) and data.get("v") == 1 and isinstance(data.get("pr"), int) and data["pr"] > 0
            and isinstance(data.get("head"), str) and bool(SHA.fullmatch(data["head"]))
            and isinstance(data.get("left"), str)
            and (not data.get("plan") or (isinstance(data["plan"], str) and bool(PLAN.fullmatch(data["plan"]))))
            and (not data.get("advisor") or (isinstance(data["advisor"], str) and bool(ADVISOR.fullmatch(data["advisor"])))))


def newest(comments, app_id, pr):
    """The newest well-formed record for pr among the comments (oldest first, as the API lists them), or None."""
    found = None
    for c in comments:
        data = markers.read(c, NAME, app_id)
        if valid(data) and data["pr"] == pr:
            found = data
    return found


def main(argv):
    if len(argv) in (5, 6) and argv[0] == "marker":
        result = json.loads(pathlib.Path(argv[1]).read_text())
        data = record(result, int(argv[2]), argv[3], int(argv[4]), *argv[5:])
        if data:
            print(markers.marker(NAME, data))
        return 0
    if len(argv) == 3 and argv[0] == "find":
        comments = [json.loads(line) for line in sys.stdin if line.strip()]
        print(json.dumps(newest(comments, int(argv[1]), int(argv[2])) or {}))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, OSError) as e:
        print(f"::error::unfinished.py: {e}", file=sys.stderr)
        sys.exit(2)
