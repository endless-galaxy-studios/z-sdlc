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

A run that stops to ask CD something after it committed work (status needs-input; CD, 2026-12-22) publishes that
work too, and its question comment carries a record marked `"asked": true`, with the question's reason as left: CD's
answer, through the question's stage marker (pr=), continues from it, and nothing else does. A halt's lift and a
carry-on leave such a record alone, since the run is waiting for CD's answer, not for a lift.

Implement's continue_pr carries on from a PR's head when the newest record for that PR names that head, as well as
from the head the last finished gate ran on: a push since either wasn't part of the stop. A run that continued and
pushed nothing (it failed early) leaves the head where the record has it, so retrying it is accepted.

Every stop that pushed to a code PR also records the head it stopped at, and whether work is left there (CD,
2026-12-15: "Nothing is marked ready that isn't"):

  <!-- factory-stopped: {"v":1,"pr":45,"head":"<sha>","run":123,"work":"execution"} -->

implement's writer puts it in its comment on the issue for every stop that pushed (done, escalated, unfinished, a gate
stop), and a revision's or a resolve's comment on the PR carries it too. work is what's left at that head: "execution"
(an unfinished stop, a gate stop or production gates still to pass, an implement run's "Unfinished" finding, or the
execution work left at the head a revision or resolve started from, which neither finishes), "revision" (a revision's
own "Unfinished" finding: a revision out of time, which keeps CD's requests for the next revision of the PR, as
reply_state.py's ledger says (kept); a resolve, which answers none, carries it on, and the next revision, which takes
them, records its own), or "done". A resolve of a head no record covers records nothing: a merge never says a push it
didn't make is done.
Carry-on marks a draft ready only when its current head has no work left (head_state): a run that carried the work on
and stopped escalated moves the head past its unfinished record, and only this record tells a head that's done from
one that isn't.

A stop record for a head the run finished clean also says so, `"ready": true` (result_ready: done, nothing open for CD,
no gate left), and so does the reply handler's record when CD accepts a draft's open findings: the factory hands such
a head over ready once CI passes on it (factory-ci.yml, ci_result.py; CD, 2026-12-16: "wait for ci. on green, mark
ready"). head_ready reads it. A reader that knows no `ready` reads the record as before.

  marker <result.json> <pr> <head> <run> [plan]
                                           the record's line when the result is an unfinished stop; nothing otherwise
  find <app_id> <pr> < comments.ndjson     the newest record for that PR among the issue's comments (the App's, in
                                           their leading block), as JSON; {} when there's none
  stopped <result.json> <pr> <head> <run> [--base <state>] [--gates-left]
                                           the stop record's line for a run that pushed head; --base is head-state's
                                           for the head a revision or resolve started from, --gates-left says an
                                           execution's plan has gates still to pass (gates-left). It says ready when
                                           the result is a clean finish (result_ready) and no work is left
  head-state <app_id> <pr> <head> < comments.ndjson
                                           what work is left at head (HEAD_STATES)
  head-ready <app_id> <pr> <head> < comments.ndjson
                                           yes when the newest stop record for head says the run finished it clean
                                           (and its work is done), else no
  gates-left <plan file> <app_id> <pr> < pr-comments.ndjson
                                           yes when an execution's plan has a production gate its PR hasn't passed;
                                           no without the production tier, reading nothing
"""

import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import markers  # noqa: E402

NAME = "unfinished"
STOPPED = "stopped"
SHA = re.compile(r"[0-9a-f]{40}")
# What implement's plan input takes (factory-implement.yml, stages.json's execute marker).
PLAN = re.compile(r"docs/current_work/(sdlc-lite|planning)/d[0-9]+[a-z]?_[a-z0-9_]+_plan\.md")
# The advisor a retired comparison run's record names.
ADVISOR = re.compile(r"opus|fable")
# The most of what's left the record carries, in characters: the comment says it all in prose too, and the escaped
# marker stays far below markers.MAX_POST.
LEFT_MAX = 2000


def left(result):
    """What an unfinished stop left (its reason), or a question stop's reason, or None when the result is neither."""
    if not isinstance(result, dict) or result.get("status") not in ("unfinished", "needs-input"):
        return None
    what = result.get("reason")
    if isinstance(what, str) and what.strip():
        return what.strip()
    # A question stop with no reason still leaves a record its answer continues from: its first question says it.
    asks = result.get("questions") if result.get("status") == "needs-input" else None
    first = asks[0].get("ask") if isinstance(asks, list) and asks and isinstance(asks[0], dict) else None
    return first.strip() if isinstance(first, str) and first.strip() else None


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
    # A question stop's record waits for CD's answer (asked): only the answer continues it.
    return {**data, **({"plan": plan} if plan else {}), **({"asked": True} if result["status"] == "needs-input" else {})}


def valid(data):
    """Whether a record's payload is well formed: what a later run is started with is checked whole."""
    return (isinstance(data, dict) and data.get("v") == 1 and isinstance(data.get("pr"), int) and data["pr"] > 0
            and isinstance(data.get("head"), str) and bool(SHA.fullmatch(data["head"]))
            and isinstance(data.get("left"), str)
            and (not data.get("plan") or (isinstance(data["plan"], str) and bool(PLAN.fullmatch(data["plan"]))))
            and (not data.get("advisor") or (isinstance(data["advisor"], str) and bool(ADVISOR.fullmatch(data["advisor"]))))
            and data.get("asked", True) is True)


def newest(comments, app_id, pr):
    """The newest well-formed record for pr among the comments (oldest first, as the API lists them), or None."""
    found = None
    for c in comments:
        data = markers.read(c, NAME, app_id)
        if valid(data) and data["pr"] == pr:
            found = data
    return found


WORK = ("done", "execution", "revision")


def result_work(result, gates_left=False):
    """What work a run's own result leaves at the head it pushed: "revision" for a revision that ran out of time
    (escalated, with a major finding that starts "Unfinished"), which keeps CD's requests for the next revision (the
    ledger's kept, which carry-on reads first, so execution work outranks it here); "execution" for an unfinished stop, a gate stop, an execution with
    production gates still to pass (gates_left), or an implement run's finding that starts "Unfinished"; "done"
    otherwise."""
    if not isinstance(result, dict):
        return "done"
    # The time budget's stop: escalated, with a major finding whose summary starts "Unfinished" (a minor finding that
    # happens to start so, on a run that finished, is no stop).
    unfinished = result.get("status") == "escalated" and any(
        isinstance(f, dict) and f.get("severity") in ("critical", "major") and isinstance(f.get("summary"), str)
        and f["summary"].lstrip().startswith("Unfinished") for f in result.get("findings") or [])
    # A revision that left requests unanswered (the package step's unanswered) keeps them for the next one.
    kept = isinstance(result.get("unanswered"), list) and bool(result["unanswered"])
    # A question stop that published its work left the rest of it for after CD's answer.
    if result.get("status") in ("unfinished", "awaiting-approval", "needs-input") or gates_left:
        return "execution"
    if unfinished:
        return "revision" if "responses" in result else "execution"
    return "revision" if kept else "done"


def out_of_time(result):
    """Whether a revision ran out of time (result_work's "Unfinished" finding): it keeps every request it was given."""
    return result_work({**result, "unanswered": []}) == "revision"


def carried(own, base, resolve=False):
    """The work left at a head a revision or resolve pushed: the more of its own and its base's (execution, then
    revision, then done). Neither finishes an execution's work. A revision out of time kept CD's requests for the next
    revision of the PR (reply_state.py's kept, which carry-on reads first), which takes every one, so a revision's own
    result decides that part; a resolve answers none, so it stays. A base with no record (unrecorded, unknown) adds
    nothing."""
    rank = {"done": 0, "revision": 1, "execution": 2}
    if base == "revision" and not resolve:
        base = "done"
    return max(own, base if base in rank else "done", key=rank.__getitem__)


def stopped(pr, head, run, work, ready=False):
    """The stop record's payload: the head a run pushed and what work is left there, and, for a head with none, whether
    the run finished it clean (ready: the factory marks the PR ready once CI passes on it)."""
    if not (isinstance(pr, int) and pr > 0 and SHA.fullmatch(head or "") and isinstance(run, int) and run > 0
            and work in WORK):
        raise ValueError("a stop record needs a PR number, a commit, a run ID and what work is left")
    return {"v": 1, "pr": pr, "head": head, "run": run, "work": work, **({"ready": True} if ready and work == "done" else {})}


def result_ready(result):
    """Whether a run's result finished its head clean: done, no critical or major finding open, no response that
    needs CD's call and no gate named. Anything else is CD's to look at before the PR is ready."""
    if not isinstance(result, dict) or result.get("status") != "done" or result.get("gate") or result.get("unanswered"):
        return False
    if any(isinstance(f, dict) and f.get("severity") in ("critical", "major") for f in result.get("findings") or []):
        return False
    return not any(isinstance(r, dict) and r.get("action") == "needs-your-call" for r in result.get("responses") or [])


def stopped_valid(data):
    return (isinstance(data, dict) and data.get("v") == 1 and isinstance(data.get("pr"), int) and data["pr"] > 0
            and isinstance(data.get("head"), str) and bool(SHA.fullmatch(data["head"])) and data.get("work") in WORK)


# What head_state says of a code PR's commit: work of a kind left there, done, unrecorded (the factory recorded stops
# for this PR, none for this head: a push no stop covers, whose writer may never have reported), or unknown (no stop
# record for this PR at all: one from before these records).
HEAD_STATES = ("execution", "revision", "done", "unrecorded", "unknown")


def head_state(comments, app_id, pr, head):
    """What work is left at head, a code PR's commit (HEAD_STATES). The comments are the issue's and its PRs' (any
    order: they're read oldest first). The newest stop record for head decides, and an unfinished record at head means
    execution work. With neither, the PR's newest stop does: one that left execution work means head moved past it with
    no record that the work got done, so it's left there too; otherwise it's unrecorded when the PR has stop records,
    and unknown when it has none. CD's requests a revision kept are the ledger's (reply_state.py's kept), which carry-on reads
    first: a later run's stop that never took them (an execution's segment) doesn't settle them."""
    at, last, recorded = None, None, False
    for c in sorted(comments, key=lambda c: (c.get("created_at") or "", c.get("id") or 0)):
        rec = markers.read(c, STOPPED, app_id)
        if stopped_valid(rec) and rec["pr"] == pr:
            recorded, last = True, rec["work"]
            if rec["head"] == head:
                at = rec["work"]
        old = markers.read(c, NAME, app_id)
        if valid(old) and old["pr"] == pr:
            last = "execution"
            if old["head"] == head and at is None:
                at = "execution"
    if at is not None:
        return at
    # Only execution work carries past a head no record covers: a revision's is the ledger's kept, and a push no stop
    # covers is unrecorded however its requests were settled.
    if last == "execution":
        return "execution"
    return "unrecorded" if recorded else "unknown"


def head_ready(comments, app_id, pr, head):
    """Whether head, a code PR's commit, was finished clean (the newest stop record for head says ready, and its work
    is done), so the factory hands the PR over ready once CI passes on it. An unfinished record at head says not."""
    ready = False
    for c in sorted(comments, key=lambda c: (c.get("created_at") or "", c.get("id") or 0)):
        rec = markers.read(c, STOPPED, app_id)
        if stopped_valid(rec) and rec["pr"] == pr and rec["head"] == head:
            ready = rec["work"] == "done" and rec.get("ready") is True
        old = markers.read(c, NAME, app_id)
        if valid(old) and old["pr"] == pr and old["head"] == head:
            ready = False
    return ready


def production_tier(factory_dir):
    """Whether the project has the production tier (its operations catalog), without which no gate can run."""
    return (pathlib.Path(factory_dir) / "production" / "ops.json").is_file()


def gates_left(plan_text, comments, app_id, pr):
    """Whether an execution's plan has a production gate its PR hasn't passed (gates.py, as revise's gate reads its next
    gate). True when the plan's gates can't be read. Only with the production tier (production_tier)."""
    import gates  # noqa: E402 (the production tier's: only an execution's stop reads it)
    state = gates.pr_state(comments, app_id, pr)
    try:
        return any(gates.gate_status(state, g["id"])[0] != "done" for g in gates.parse_gates(plan_text))
    except gates.Invalid:
        return True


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
    if len(argv) >= 5 and argv[0] == "stopped":
        result = json.loads(pathlib.Path(argv[1]).read_text())
        opts, base, left = argv[5:], "", False
        while opts:
            if opts[0] == "--base" and len(opts) > 1 and opts[1] in HEAD_STATES:
                base, opts = opts[1], opts[2:]
            elif opts[0] == "--gates-left":
                left, opts = True, opts[1:]
            else:
                raise ValueError(f"not an option: {opts[0]}")
        work = carried(result_work(result, left), base)
        print(markers.marker(STOPPED, stopped(int(argv[2]), argv[3], int(argv[4]), work, result_ready(result))))
        return 0
    if len(argv) == 4 and argv[0] == "head-state":
        if not SHA.fullmatch(argv[3]):
            raise ValueError("not a commit")
        comments = [json.loads(line) for line in sys.stdin if line.strip()]
        print(head_state(comments, int(argv[1]), int(argv[2]), argv[3]))
        return 0
    if len(argv) == 4 and argv[0] == "head-ready":
        if not SHA.fullmatch(argv[3]):
            raise ValueError("not a commit")
        comments = [json.loads(line) for line in sys.stdin if line.strip()]
        print("yes" if head_ready(comments, int(argv[1]), int(argv[2]), argv[3]) else "no")
        return 0
    if len(argv) == 4 and argv[0] == "gates-left":
        # No production tier: no gate can run, so none is left, and neither the plan nor the comments are read.
        if not production_tier(pathlib.Path(__file__).resolve().parent):
            print("no")
            return 0
        comments = [json.loads(line) for line in sys.stdin if line.strip()]
        print("yes" if gates_left(pathlib.Path(argv[1]).read_text(), comments, int(argv[2]), int(argv[3])) else "no")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, OSError) as e:
        print(f"::error::unfinished.py: {e}", file=sys.stderr)
        sys.exit(2)
