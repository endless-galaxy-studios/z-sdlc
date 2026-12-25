"""What the reply handler reads (z-sdlc's design for v4.0.0, Part 1): a factory item, CD's replies on it still to act
on, its state, and the actions that state allows. factory-reply.yml's intake reads it, and its act job reads it again
before acting. Nothing here writes.

Usage: python3 -I reply_state.py read <issue number | pr-<n>> [--finished-run <id>] [--sources issue|all]
                                         [--cap <t>]
  Prints {"item", "state", "row", "actions", "target", "pending", "cutoff", "claims", "asked", "thread"} as JSON
  (asked: the question the issue waits on, questions.py's), or {"item": null, "why"} for an issue or PR that isn't
  the factory's, or is closed. --finished-run is a drain's own run, which
  is still in progress while it dispatches and must not count as working. --sources issue reads only the issue
  thread's replies (the handler's first step: a PR's conversation is revise's until revise reads by ID). --cap: on
  an item with no ledger yet, the latest the history cutoff may be (ISO 8601): the second before the comment that
  started the handler, or the cutoff an earlier pass of it settled, so a factory comment posted since can't make
  that reply history.
  Exit 2 when GitHub or a permission check can't be read: never read as "nothing pending".
       python3 -I reply_state.py requests <pr> [--claim <id>] [--cap <t>] [--only <kind:id>[,<kind:id>...]]
  What a revision of the PR answers (R4), as {"requests", "ids", "cutoff"}: the claim's replies when the reply
  handler started it, else CD's replies on the PR that nothing consumed, since its last revision from before the
  ledger. --only keeps those IDs (the gate's), with their bodies. --cap caps the cutoff the revision's marker
  carries: `now` is the second before now, when the gate reads them.
       python3 -I reply_state.py waiting <issue number | pr-<n>> [--since-run <id>] [--cutoff-to <file>]
  CD's replies the reply handler hasn't acted on yet, as kind:id words (empty for none): a step the factory
  continued itself holds while any wait. On an item with no ledger yet: --since-run, the run that continued it (or
  asked for the gate), sets the history cutoff to the App's newest comment from before that run's latest attempt
  started (else that start), so a reply CD posted while it worked waits though its own report came after;
  --cutoff-to writes the cutoff used, which the hold writes to the ledger (reply_act.py owe --from). The run is read
  only then, never with a ledger.
       python3 -I reply_state.py ledger-line <kind:id>[,<kind:id>...] <cutoff> <run> [<claim>] [--left <kind:id>,...] [--stopped]
  A revision comment's factory-replies marker, for its second line: the requests it answered, consumed, and with --left
  those of them it didn't, kept for the next revision of the PR. With --stopped, a revision that failed keeps them all.
       python3 -I reply_state.py claimed <issue number> [<claim>]
  CD's answers as a stage reads them, wherever CD posted them (the issue or one of its PRs), each reply as the handler
  shows it: the claim's replies when the reply handler restarted the stage (claimed), the replies of the continue that
  answered the waiting question (accepted, whose picks the stage reads on this run and every later one), and CD's
  other answers on a PR (earlier): process/factory.md D1 rule 7, CD's rules for replies (claimed() below). Only open
  continue claims, and only replies whose author is still CD (people.py, read now). Exit 2 when the claim or one of its
  replies can't be read (a closed PR's thread, say), or none is CD's: a stage never starts on part of an answer.
Environment: GH_TOKEN (a read token that can read issues, pull requests and runs), GH_REPO or GITHUB_REPOSITORY.

The item (R10). An issue is the factory's when it carries a `factory:` label, the App triaged it (a factory-triage
marker), it has an open factory PR, or it's a weekly improve report. A PR is the factory's when its branch is `factory/<n>-<kind>` (impl, spec,
plan, split; an advisor's `impl-<name>`), which makes it issue n's, or `factory/release/<pr>-...`, a release PR, an
item of its own. A reply on an issue's PR is the issue's: one item, one concurrency group, one ledger.

The ledger (R4). Which replies were handled is spread across the App's comments on the item, never one marker that
grows with the thread: each comment the handler (or, later, a revision) posts starts with a factory-replies marker.
- A claim lists the reply IDs it acted on, by kind: {"v": 1, "action": ..., "replies": {"comment": [...],
  "review": [...], "inline": [...]}}. Those are consumed.
- A release gives a claim's IDs back: {"v": 1, "release": <the claim comment's ID>}.
- A revision that stopped in its resolution (process/factory.md § Resolving conflicts), or ran out of time (its own
  finding that starts "Unfinished": implement_guard.py revision_ledger), keeps the requests it was given for the next
  revision of that PR: {"v": 1, "from": ..., "action": "stopped", "replies": {...}, "run": ..., "done":
  true}. They stay consumed, so nothing acts on them before CD answers the decision, and the next revision of the PR
  takes them with whatever starts it (`kept`), until one answers them (its receipt, or a revise claim, lists them).
- Redirected, from before the restarted stage read the handler's claim (2026-12-15): an answer CD gave on a PR while
  the issue waited on a question was asked for on the issue instead, {"v": 1, "redirected": {...}}. No longer written;
  still read, so those replies stay handled: none is pending again, claimed by a continue or read as a revision
  request. Since then the stage reads a continue's claimed replies wherever CD posted them (claimed, below).
- An acknowledgement while a run works lists them as deferred: {"v": 1, "deferred": {...}}. That consumes nothing:
  they stay pending for the drain, and aren't acknowledged again.
- History: replies from before the handler first wrote are not pending, or the first run after the upgrade would
  act on months of them. Every marker carries "from", the cutoff its writer used, and the earliest of them holds,
  whichever comment carries it: two writers can each post before seeing the other's (a handler pass capped at its
  reply, a continuation's hold capped at its run), and a reply either one counts is never history. With
  no marker yet, the cutoff is the App's newest comment on the item (never a notice that only says something waits,
  which any run's wait can post: only_a_wait()), but never later than the cap the handler was started with (the second
  before CD's comment that started it), so a stage comment posted between that reply and the handler's first marker
  can't make it history.
  With neither, it's the epoch: everything is pending.
- Revise's own requests: while a revise run for a PR is queued or running, the replies on that PR from before it
  started are that run's, so they're not pending; a later one is, and waits for the run like any other. A resolve
  (claim-resolve in its title) reads no reply, so none is its own: the handler acts on them as it works.
- On an improve report, a reply in the harvest's grammar (`accept 1 3`, `reject 2: why`) is the harvest's.
A reply counts only when it's CD's (people.py), never the App's or any other bot's than CD's sessions'.

The state and the actions (§ Actions by item and state). The first row that matches decides; every row allows
"answer" and "unclear", and a state no row names allows only those. Slice E adds the rows for a stage that failed
with no label left and for a conflicted PR.
"""

import datetime as dt
import json
import os
import pathlib
import re
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import gates  # noqa: E402
import halt  # noqa: E402
import json_lines  # noqa: E402
import implement_guard  # noqa: E402
import improve_harvest  # noqa: E402
import markers  # noqa: E402
import people  # noqa: E402
import questions  # noqa: E402
import settings as factory_settings  # noqa: E402
import stages  # noqa: E402
import unfinished as unfinished_records  # noqa: E402

ACTIONS = ("answer", "continue", "revise", "carry-on", "unclear")
KINDS = ("comment", "review", "inline")
# The issue's state labels, in the order a row is chosen: the halt (a property) comes before every one of them.
STATES = ("factory:needs-input", "factory:review-capped", "factory:gate", "factory:wait",
          "factory:ready-for-dispatch", "factory:ready-to-plan", "factory:triage")
IN_FLIGHT = ("factory:triage", "factory:ready-for-dispatch", "factory:ready-to-plan")
BRANCH = re.compile(r"factory/(?P<n>[0-9]+)-(?P<kind>impl|spec|plan|split)(?:-[a-z0-9-]+)?")
# gates.PIN's grammar (pin_branch), which a test holds this to: the gate id is upper case (G2).
RELEASE_BRANCH = re.compile(r"factory/release/(?P<pr>[0-9]+)-G[1-9][0-9]?-[0-9a-f]{12}")
# Which PR an issue's reply goes to when the issue has no state label: code before plan before spec.
PR_ORDER = ("impl", "plan", "spec")
RUN_STATUSES = halt.ACTIVE + halt.WAITING


class Failed(Exception):
    """GitHub or a permission check couldn't be read."""


# ---- the item

def branch_kind(ref):
    """(issue, kind) for an issue's factory branch, ("release", pr) for a release PR's, None for any other."""
    m = BRANCH.fullmatch(ref or "")
    if m:
        return int(m.group("n")), m.group("kind")
    m = RELEASE_BRANCH.fullmatch(ref or "")
    if m:
        return "release", int(m.group("pr"))
    return None


def is_app(user, app_id):
    return isinstance(user, dict) and user.get("type") == "Bot" and user.get("id") == app_id


def factory_issue(issue, app_comments, app_id):
    """"issue", "improve" or None: whether an issue is the factory's, and which kind."""
    if is_app(issue.get("user"), app_id) and improve_harvest.report_marker(issue.get("body")):
        return "improve"
    if any(str(label).startswith("factory:") for label in issue.get("labels", [])):
        return "issue"
    if any(markers.find(c.get("body"), "triage", version=None) is not None for c in app_comments):
        return "issue"
    return None


# ---- the ledger

# What the revise writer's answer with no commit opens with (factory-revise.yml), after its ledger line.
NO_CHANGE = "**The revision made no change.**"
# A bare acknowledgement beside a report's decisions: nothing to answer.
ACK = re.compile(r"^(?:(?:thanks|thank you)\b[^?]*|(?:ty|ok|okay|lgtm|cheers|great|nice|got it|sounds good)[\s.!]*)$",
                 re.I)


def no_change(body):
    """Whether a comment is the no-commit answer: its first line past the leading markers opens with NO_CHANGE (a claim
    quoting it further down isn't)."""
    lines = (body or "").split("\n")
    rest = lines[len(markers.leading(body)):]
    return bool(rest) and rest[0].startswith(NO_CHANGE)


def marker_payloads(comment, name):
    """Every factory-<name> payload in a comment's leading block, as dicts (any version: the caller checks)."""
    out = []
    for got, payload in markers.leading(comment.get("body")):
        if got == name and payload is not None:
            data = markers.parse(payload, version=None)
            if data is not None:
                out.append(data)
    return out


def id_lists(value):
    """A replies or deferred field as {kind: set of IDs}, ignoring anything malformed."""
    out = {kind: set() for kind in KINDS}
    if isinstance(value, dict):
        for kind in KINDS:
            ids = value.get(kind)
            if isinstance(ids, list):
                out[kind] = {i for i in ids if isinstance(i, int) and not isinstance(i, bool) and i > 0}
    return out


def posted(comment):
    """A comment's place in the thread's order."""
    return comment.get("created_at") or "", comment.get("id") or 0


def ledger(app_comments):
    """The handled replies, from the App's comments (oldest first): consumed and deferred IDs, as (kind, id) sets,
    and the history cutoff, the earliest any marker carries (None when there's no marker yet)."""
    claims, released, deferred, cutoff, listed, settled, redirected = {}, set(), set(), None, [], {}, set()
    unanswered = {}
    for c in app_comments:
        for data in marker_payloads(c, "replies"):
            if data.get("v") != 1:
                continue
            # A held step the handler re-ran or dropped once it acted (factory-owed, below).
            if isinstance(data.get("owed"), dict):
                for k in ("rerun", "dropped"):
                    settled.update({r: posted(c) for r in data["owed"].get(k) or []
                                    if isinstance(r, int) and not isinstance(r, bool)})
            # The earliest cutoff any marker carries (above): never one a later-posted marker would make history.
            mark = data["from"] if isinstance(data.get("from"), str) and data["from"] else c.get("created_at")
            if mark and (cutoff is None or mark < cutoff):
                cutoff = mark
            if isinstance(data.get("release"), int):
                released.add(data["release"])
            if "replies" in data:
                # A revision's receipt can hold some it left unanswered (ledger_line's left): claimed too, and kept below.
                unanswered[c["id"]] = {(kind, i) for kind, ids in id_lists(data.get("left") or {}).items() for i in ids}
                claims[c["id"]] = {(kind, i) for kind, ids in id_lists(data["replies"]).items() for i in ids} \
                    | unanswered[c["id"]]
                d = data.get("dispatches")
                listed.append({"id": c["id"], "created_at": c.get("created_at"), "on": c.get("on"),
                               "action": data.get("action") if isinstance(data.get("action"), str) else None,
                               # A revision's receipt (ledger_line), from the run that did the work: its replies stay
                               # consumed, and no run will ever cite it. One from before "done" is known by the
                               # revision count it follows.
                               "done": data.get("done") is True
                               or any(name == "revise" for name, _ in markers.leading(c.get("body")))
                               # The no-commit answer's, from before "done": its writer's words open its text.
                               or (data.get("action") == "revise" and no_change(c.get("body"))),
                               # What a carry-on dispatched (its workflow's title can't cite the claim): the sweep
                               # finds that workflow's run for the item, started after the claim.
                               # The question a continue on a waiting issue answered, its comment's ID: the restart its
                               # route records (reply_act.py), ["restart", stage, comment].
                               "question": data["route"][2] if isinstance(data.get("route"), list)
                               and len(data["route"]) > 2 and data["route"][0] == "restart"
                               and isinstance(data["route"][2], int) and not isinstance(data["route"][2], bool)
                               else None,
                               # What the continue started (its route's first word: restart, start, lift), or None
                               # for a claim from before routes were recorded.
                               "route": data["route"][0] if isinstance(data.get("route"), list) and data["route"]
                               and isinstance(data["route"][0], str) else None,
                               "dispatches": d if isinstance(d, dict) and isinstance(d.get("workflow"), str)
                               and isinstance(d.get("item"), int) and not isinstance(d.get("item"), bool) else None,
                               # A revision out of time's: the PR head it started from (implement_guard.py
                               # revision_ledger), whose changes the next revision reviews with its own.
                               "base": data["base"] if isinstance(data.get("base"), str)
                               and re.fullmatch(r"[0-9a-f]{40}", data["base"]) else None})
            if "deferred" in data:
                deferred |= {(kind, i) for kind, ids in id_lists(data["deferred"]).items() for i in ids}
            if "redirected" in data:
                redirected |= {(kind, i) for kind, ids in id_lists(data["redirected"]).items() for i in ids}
    # A release of a revision's receipt (the old sweep's mistake: no run cites one) never gives its replies back.
    done = {c["id"] for c in listed if c["done"]}
    released -= done
    consumed = set().union(*(ids for cid, ids in claims.items() if cid not in released))
    # What a revision answered, or a revise claim started one for: CD's factory:revise or Request changes review takes
    # every other reply, an answered one included (CD asked for the revision).
    revised = set().union(*(ids for c in listed if c["action"] == "revise" and c["id"] not in released
                            for ids in [claims[c["id"]]]))
    # The requests a stopped revision kept, by the PR it stopped on, oldest first: until a revision of it answers them.
    kept = {}
    for c in listed:
        if c["id"] in released:
            continue
        if c["action"] == "stopped" and isinstance(c["on"], int):
            kept[c["on"]] = kept.get(c["on"], set()) | claims[c["id"]]
        elif c["action"] == "revise":
            kept = {pr: ids - claims[c["id"]] for pr, ids in kept.items()}
            if unanswered[c["id"]] and isinstance(c["on"], int):
                kept[c["on"]] = kept.get(c["on"], set()) | unanswered[c["id"]]
    # What continues claimed (a stage's answers, a go-on): never a change request for a revision that reads a PR's
    # unconsumed replies (requests()).
    continued = set().union(*(claims[c["id"]] for c in listed if c["action"] == "continue" and c["id"] not in released))
    for claim in listed:
        claim["released"] = claim["id"] in released
        claim["replies"] = sorted(claims[claim["id"]])
        # Its replies were claimed before, and that claim released: this is their second try.
        claim["again"] = any(cid in released and cid != claim["id"] and claims[cid] & claims[claim["id"]]
                             for cid in claims)
    return {"consumed": consumed, "revised": revised, "deferred": deferred, "cutoff": cutoff, "claims": listed,
            "settled": settled, "redirected": redirected, "kept": {pr: ids for pr, ids in kept.items() if ids},
            "continued": continued}


def owed(app_comments, settled):
    """The steps the factory held because CD's replies were waiting (factory-owed, posted by the held run's first
    job): [{"workflow", "item", "run", "at"}], those no claim has re-run or dropped yet, oldest first; with "gate" when
    what it waits for is CD's results from that gate (report_back.py). settled: {run: when a claim last settled it}. A
    run re-run after a claim can hold again (another reply, a gate's results still missing), so a hold posted since
    that claim is open; and a run is listed once, by its newest hold."""
    out = {}
    for c in app_comments:
        for data in marker_payloads(c, "owed"):
            if data.get("v") == 1 and isinstance(data.get("run"), int) \
                    and not (data["run"] in settled and posted(c) <= settled[data["run"]]) \
                    and isinstance(data.get("workflow"), str) and isinstance(data.get("item"), int):
                out.pop(data["run"], None)
                out[data["run"]] = ({"workflow": data["workflow"], "item": data["item"], "run": data["run"],
                            "at": c.get("created_at"),
                            **({"gate": data["gate"]} if isinstance(data.get("gate"), str)
                               and re.fullmatch(r"G[1-9][0-9]?", data["gate"]) else {})})
    return list(out.values())


def first_asked(comments, app_id, gate_id):
    """The App's comment that first asked CD for the gate, or None."""
    for c in sorted(comments, key=lambda c: (c["created_at"], c["id"])):
        name, payload = gates.parse_marker(c.get("body")) or (None, {})
        if is_app(c.get("user") or {}, app_id) and name == gates.REQUEST \
                and (payload.get("request") or {}).get("gate") == gate_id:
            return c
    return None


def results_given(written, asked, gate_id, is_cd, is_session):
    """Whether CD has answered what a gate done by hand asks for (report_back.py), in anything written since it was
    first asked for (asked: that comment). Any words of CD's own do: CD never says a thing twice. A session of CD's
    writes on these threads as it works, too, so its comment counts when a line of it opens with "<gate>'s results:":
    one that said "Gate G1 isn't done yet", beside four of its 62 values, read as the answer (#494)."""
    since = asked and asked["created_at"]
    # The mark may close, or the line end, in the colon's place: "**G1's results.**", "## G1's results".
    opens = re.compile(rf"^[ \t#*_]*(?:gate )?{re.escape(gate_id)}['\u2019]s results?[ \t*_]*(?:[:.]|\r?$)", re.I | re.M)
    return any((c.get("body") or "").strip() and (since is None or c["created_at"] > since) and is_cd(c.get("user"))
               and (not is_session(c.get("user")) or opens.search(c["body"])) for c in written)


EPOCH = "1970-01-01T00:00:00Z"
# A resolve's run title (factory-revise.yml's run-name): its claim word, where a revision's has its claim or none.
RESOLVE_TITLE = re.compile(r" claim-resolve$")


def only_a_wait(comment):
    """Whether an App comment only says that something waits: a wait notice (wait_notice.py's factory-queued, and
    halt.py's on a PR) or a resolve's hold (resolve_notice.py, status held). Any run's wait can post one, at any time;
    none is the handler's writing."""
    lead = markers.leading(comment.get("body"))
    if not lead:
        return False
    if lead[0][0] == "queued":
        return True
    return lead[0][0] == "resolve" and (markers.parse(lead[0][1] or "") or {}).get("status") == "held"


def history_cutoff(book, app_comments, cap=None):
    """Replies at or before this time are history: the ledger's own cutoff; or else the App's newest comment's, but
    never later than cap; or the epoch. Always a time, so every marker can carry it. A notice that only says something
    waits (only_a_wait()) isn't one the handler wrote: it never makes a reply history."""
    if book["cutoff"]:
        return book["cutoff"]
    times = [c.get("created_at") for c in app_comments if c.get("created_at") and not only_a_wait(c)]
    newest = max(times) if times else None
    if cap and (newest is None or newest > cap):
        return cap
    return newest or EPOCH


def pending(replies, book, cutoff, revise_started=None, improve=False):
    """CD's replies still to act on, oldest first, each with "deferred" when an acknowledgement already listed it.
    revise_started maps a PR to the creation time of its queued or running revise run."""
    revise_started = revise_started or {}
    out = []
    for r in replies:
        key = (r["kind"], r["id"])
        # Consumed by a claim, or (before the stage read claims) asked for on the issue, redirected: handled either way.
        if not r.get("cd") or key in book["consumed"] or key in book.get("redirected", ()):
            continue
        if cutoff and r["created_at"] <= cutoff:
            continue
        started = revise_started.get(r.get("on"))
        if started and r["created_at"] <= started:
            continue
        if improve and improve_harvest.clauses(r.get("body")):
            # The decisions are the harvest's. A question beside them is the handler's to answer, without them.
            rest = improve_harvest.unclaused(r.get("body"))
            # Something to answer: any line but a bare acknowledgement ("thanks").
            if not [line for line in rest.split("\n") if line.strip() and not ACK.match(line.strip())]:
                continue
            r = {**r, "body": rest}
        out.append({**r, "deferred": key in book["deferred"]})
    return sorted(out, key=lambda r: (r["created_at"], KINDS.index(r["kind"]), r["id"]))


# ---- the state

def open_halt(app_comments):
    """(label, set at) for the halt that's open on the issue, from the App's halt and lift markers; None otherwise.
    Stop replacing pause is a new halt: its own marker's time is when it was set, so a go-ahead from between the two
    can't lift the stop."""
    found = None
    for c in app_comments:
        for got, payload in markers.leading(c.get("body")):
            if got == "halt":
                data = markers.parse(payload, version=None) or {}
                label = data.get("label") if data.get("label") in halt.HALTS else halt.HALTS[0]
                found = (label, c.get("created_at"))
            elif got == "lift":
                found = None
    return found


def newest_stage(app_comments):
    """The stage the newest factory-stage marker names (a question waiting on CD), or None."""
    return newest_stage_marker(app_comments)[0]


def newest_stage_marker(app_comments):
    """The newest factory-stage marker: (its stage, its comment's ID), or (None, None). The ID tells one stop from the
    next, whose stage may be the same with another plan or PR."""
    stage, cid = None, None
    for c in app_comments:
        lead = markers.leading(c.get("body"))
        if lead and lead[0][0] == "stage" and lead[0][1]:
            stage, cid = lead[0][1].split()[0], c.get("id")
    return stage, cid


def working(runs, issue, prs, registry, finished_run=None):
    """The item's stage runs that are queued or running: [(workflow, run)], without the drain's own run. The handler's
    own runs aren't stages, so they never count."""
    out = []
    for run in runs:
        if run.get("id") == finished_run or run.get("status") not in RUN_STATUSES:
            continue
        hit = stages.match_title(run.get("display_title") or "", registry)
        workflow = (run.get("path") or "").rsplit("/", 1)[-1]
        if not hit or hit[0] != workflow:
            continue
        _, kind, n = hit
        if (kind == "issue" and n == issue) or (kind == "pr" and n in prs):
            out.append((workflow, run))
    return out


def filed_follow_up(issue, app_id):
    """Whether the factory filed this issue as a follow-up, so triage holds it until factory:go: the App's own
    provenance marker in the body, as triage's apply reads it, never the label, which anyone can add."""
    return is_app(issue.get("user"), app_id) and \
        markers.find(issue.get("body"), "follow-up", version=None, anywhere=True) is not None


def conflicted(item, app_comments):
    """The issue's own code, spec and plan PRs whose resolve stopped at their current head (process/factory.md § Resolving conflicts):
    the newest factory-resolve record of the App's on the PR is for its head and says escalated or failed. {PR number
    (a string, as JSON keeps it): {"status", "why"}}. A held one isn't here: its hold's notice says the conflict sweep
    resolves it once the hold clears, and continue would only be held again. Nor is a PR into another branch than the
    default one, which a resolve refuses."""
    out = {}
    for p in item["prs"]:
        if p["kind"] not in ("impl", "spec", "plan") or p.get("ref") != f"factory/{item['issue']}-{p['kind']}":
            continue
        if p.get("base") and p.get("default") and p["base"] != p["default"]:
            continue
        # The PR's newest record, whatever head it's for: an older one for this head (a branch reset to it) is stale.
        newest = None
        for c in app_comments:
            if c.get("on") == p["number"]:
                found = markers.find(c.get("body"), "resolve")
                if found:
                    newest = found
        if newest and newest.get("head") == p.get("head") and newest.get("status") in ("escalated", "failed"):
            out[str(p["number"])] = {"status": newest["status"], "why": newest.get("why", "")}
    return out


def state(item, labels, app_comments, runs, registry=None, finished_run=None, follow_up=False, unfinished=None,
          heads=None, takeable=None):
    """The item's state, as the action table reads it, with the steps held for CD's replies (owed), each code PR's
    newest unfinished-work record (unfinished.py), which carry-on continues from, and what work is left at each code PR's
    current head (unfinished.head_state: execution, revision, done, unrecorded or unknown), which carry-on's ready
    reads."""
    prs = {p["number"]: p for p in item["prs"]}
    work = working(runs, item["issue"], set(prs), registry or stages.load(), finished_run)
    revise_started = {}
    for workflow, run in work:
        # A resolve the sweep or CD dispatched answers no request (its title's claim word says so): it's working, but no
        # reply is its own. One CD's continue asked for carries that claim, like a revision, and the claim's marker
        # starts the ledger, so the replies it hides are pending again once it ends.
        if workflow in ("factory-revise.yml", "factory-revise-doc.yml") \
                and not RESOLVE_TITLE.search(run.get("display_title") or ""):
            hit = stages.match_title(run.get("display_title") or "", registry or stages.load())
            if hit and hit[1] == "pr":
                revise_started[hit[2]] = min(revise_started.get(hit[2], run["created_at"]), run["created_at"])
    found = open_halt(app_comments)
    halted = next((h for h in halt.HALTS if h in labels), None)
    stage, stage_comment = newest_stage_marker(app_comments)
    book = ledger(app_comments)
    return {
        "labels": sorted(labels),
        "label": next((s for s in STATES if s in labels), None),
        "halted": halted,
        # When the halt was set: the listener's marker for this label. A halt label the listener hasn't answered yet
        # (none, or the replaced one's) has none, and then no reply is newer than it.
        "halt_at": found[1] if found and halted and found[0] == halted else None,
        "follow_up": follow_up,
        # Its title too: a resolve (claim-resolve) is said as one, never as a revision (wait_notice.deferred).
        "working": [{"workflow": w, "run": r["id"], "status": r["status"], "title": r.get("display_title") or ""}
                    for w, r in work],
        "revise_started": revise_started,
        "prs": [{k: p.get(k) for k in ("number", "kind", "draft", "head", "labels")} for p in item["prs"]],
        "stage": stage,
        "stage_comment": stage_comment,
        "owed": owed(app_comments, book["settled"]),
        # How many requests a stopped revision of each PR kept for the next one (ledger's kept), by PR number: those
        # the next revision can take (requests()), CD's replies still there (takeable) and not asked for on the issue
        # since (redirected). One deleted since is no one's to answer, so it never starts a revision of its own.
        "kept": {str(pr): n for pr, ids in book["kept"].items()
                 if (n := len((ids - book["redirected"]) & takeable if takeable is not None else ids))},
        "unfinished": unfinished or {},
        "heads": heads or {},
        "conflicted": conflicted(item, app_comments),
    }


# ---- the actions

def choose(item, st, replies):
    """(row, actions, target) for the item's state and the replies to act on: the first row that matches. target is
    the PR a PR row acts on, or None. "continue" on a halt needs a reply newer than the halt (§ What lifts a halt):
    the halt's own cancels drain, and an older deferred reply must never lift what CD just set."""
    def row(name, actions, target=None):
        return name, [a for a in ACTIONS if a in actions or a in ("answer", "unclear")], target

    if item["kind"] == "improve":
        return row("improve report", [])
    if item["kind"] == "release":
        return row("release PR", [])
    if item["from_pr"] is not None:
        source = next((p for p in item["prs"] if p["number"] == item["from_pr"]), None)
        if source is None or source["kind"] == "split":
            return row("split or other PR", [])
    if st["halted"]:
        newest = max((r["created_at"] for r in replies), default="")
        after = bool(st["halt_at"]) and newest > st["halt_at"]
        return row("halted", ["continue"] if after else [])
    label = st["label"]
    if label == "factory:needs-input":
        # Continuing restarts the stage the question named: without its marker there's nothing to restart.
        return row("needs-input", ["continue"] if st["stage"] else [])
    if label in ("factory:review-capped", "factory:gate"):
        # The issue's own code PR (factory/<n>-impl), the only one a revision and a gate act on, wherever the reply was
        # posted: a retired advisor comparison's (factory/<n>-impl-<advisor>) left open beside it is never the target.
        code = next((p["number"] for p in item["prs"]
                     if p["kind"] == "impl" and p.get("ref") == f"factory/{item['issue']}-impl"), None)
        return row(label.split(":")[1], ["carry-on", "revise"] if code else [], code)
    if label == "factory:wait":
        return row("wait", ["continue"])
    if st["working"]:
        return row("working", [])
    if label in ("factory:ready-for-dispatch", "factory:ready-to-plan") and st["follow_up"]:
        return row("held follow-up", ["continue"])
    if label in IN_FLIGHT:
        return row("in flight, no run", ["continue"])
    # Only the issue's own branches (factory/<n>-impl, -spec, -plan), which the revision gate accepts: a retired
    # advisor comparison's (factory/<n>-impl-<advisor>) is never revised or carried on.
    own = [p for p in item["prs"] if p.get("ref") == f"factory/{item['issue']}-{p['kind']}"]
    target = item["from_pr"]
    if target is None:
        by_kind = {p["kind"]: p["number"] for p in own}
        target = next((by_kind[k] for k in PR_ORDER if k in by_kind), None)
    pr = next((p for p in own if p["number"] == target), None)
    if pr and pr["kind"] in ("impl", "spec", "plan") and str(target) in (st.get("conflicted") or {}):
        # Its resolve stopped (process/factory.md § Resolving conflicts): continue resolves it again, at the default
        # branch's head; a revision merges first, with CD's answer among its requests.
        return row(f"conflicted {'code' if pr['kind'] == 'impl' else pr['kind']} PR", ["revise", "continue", "carry-on"],
                   target)
    if pr and pr["kind"] == "impl":
        return row("code PR", ["revise", "carry-on"], target)
    if pr and pr["kind"] in ("spec", "plan"):
        return row(f"{pr['kind']} PR", ["revise", "carry-on"], target)
    return row("anything else", [])


# ---- reading GitHub

def gh_lines(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise Failed(f"gh {' '.join(args[:3])}: {r.stderr.strip()[:300]}")
    return json_lines.parse(r.stdout)


USER = "user: {login: .user.login, type: .user.type, id: .user.id}"


class GitHub:
    def __init__(self, repo):
        self.repo = repo
        self.people = people.People(people.gh_permission(repo))

    def issue(self, n):
        got = gh_lines("api", f"repos/{self.repo}/issues/{n}",
                       "--jq", "{number, state, body, labels: [.labels[].name], pull: (.pull_request != null), "
                               f"{USER}}}")
        return got[0]

    def pull(self, n):
        return gh_lines("api", f"repos/{self.repo}/pulls/{n}",
                        "--jq", "{number, state, ref: .head.ref, repo: .head.repo.full_name, draft, head: .head.sha, "
                                "labels: [.labels[].name], author: .user.id}")[0]

    def issue_prs(self, issue):
        out = []
        for p in gh_lines("api", "--paginate", f"repos/{self.repo}/pulls?state=open&per_page=100",
                          "--jq", ".[] | {number, ref: .head.ref, repo: .head.repo.full_name, draft, head: .head.sha, "
                                  "labels: [.labels[].name], author: .user.id, base: .base.ref, "
                                  "default: .base.repo.default_branch}"):
            hit = branch_kind(p["ref"])
            if p["repo"] == self.repo and hit and hit[0] == issue:
                out.append({**p, "kind": hit[1]})
        return sorted(out, key=lambda p: p["number"])

    def comments(self, n):
        return [{**c, "on": n} for c in gh_lines(
            "api", "--paginate", f"repos/{self.repo}/issues/{n}/comments?per_page=100",
            "--jq", f".[] | {{id, created_at, body, {USER}}}")]

    def reviews(self, n):
        """Every submitted review, one with no summary too: it says when its inline comments were posted (as_submitted),
        and is no reply itself (with_words)."""
        return [{**r, "on": n, "kind": "review"} for r in gh_lines(
            "api", "--paginate", f"repos/{self.repo}/pulls/{n}/reviews?per_page=100",
            "--jq", f".[] | select(.state != \"DISMISSED\" and .state != \"PENDING\") "
                    f"| {{id, state, created_at: .submitted_at, body: (.body // \"\"), {USER}}}")]

    def inline(self, n):
        return [{**r, "on": n, "kind": "inline"} for r in gh_lines(
            "api", "--paginate", f"repos/{self.repo}/pulls/{n}/comments?per_page=100",
            "--jq", f".[] | {{id, review: .pull_request_review_id, path, line: (.line // .original_line), "
                    f"created_at, body, {USER}}}")]

    def runs(self):
        out = []
        for status in RUN_STATUSES:
            out += gh_lines("api", "--paginate", f"repos/{self.repo}/actions/runs?status={status}&per_page=100",
                            "--jq", ".workflow_runs[] | {id, display_title, path, status, created_at}")
        return out


    def second_before_run(self, run):
        """The second before a run started (ISO 8601): what's posted from then on came during it. run is <id>.<attempt>,
        the attempt that dispatched the continuation (a re-run keeps the run's ID and created_at, and a later attempt
        starts after the first one's report), or a bare <id>, its latest attempt."""
        run_id, _, attempt = str(run).partition(".")
        path = f"repos/{self.repo}/actions/runs/{run_id}" + (f"/attempts/{attempt}" if attempt else "")
        got = gh_lines("api", path, "--jq", "{created_at, run_started_at}")[0]
        started = got.get("run_started_at") or got["created_at"]
        at = dt.datetime.strptime(started, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
        return (at - dt.timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def is_session(self, user):
        return self.people.is_session(user)

    def is_cd(self, user):
        try:
            return self.people.is_cd(user)
        except people.Unknown as e:
            raise Failed(str(e)) from e


class CachedGitHub(GitHub):
    """One pass over many items (the sweep): the repository's runs and open PRs are read once."""

    def __init__(self, repo):
        super().__init__(repo)
        self._runs = self._pulls = None

    def runs(self):
        if self._runs is None:
            self._runs = super().runs()
        return self._runs

    def issue_prs(self, issue):
        if self._pulls is None:
            self._pulls = gh_lines("api", "--paginate", f"repos/{self.repo}/pulls?state=open&per_page=100",
                                   "--jq", ".[] | {number, ref: .head.ref, repo: .head.repo.full_name, draft, "
                                           "head: .head.sha, labels: [.labels[].name], author: .user.id, "
                                           "base: .base.ref, default: .base.repo.default_branch}")
        out = []
        for p in self._pulls:
            hit = branch_kind(p["ref"])
            if p["repo"] == self.repo and hit and hit[0] == issue:
                out.append({**p, "kind": hit[1]})
        return sorted(out, key=lambda p: p["number"])


def with_words(reviews):
    """The reviews that say something themselves: one with no summary is its inline comments alone."""
    return [r for r in reviews if (r.get("body") or "").strip()]


def as_submitted(reviews, inline):
    """A PR's inline comments, each said when its review was submitted, however long before it was drafted: it counts
    from then, so a cutoff between the two never makes it history."""
    submitted = {r["id"]: r["created_at"] for r in reviews}
    return [{**c, "created_at": max(c["created_at"], submitted.get(c.get("review"), ""))} for c in inline]


def gather(gh, key, app_id, sources="all", open_pr=False):
    """An item and everything on its threads: (item, issue, labels, comments, replies, app_comments), or
    ({"item": None, "why": ...},) for one that isn't the factory's or is closed. Each reply carries "cd"."""
    number = int(key[3:]) if key.startswith("pr-") else int(key)
    first = gh.issue(number)
    from_pr, issue, release_pr = None, None, None
    if first["pull"]:
        pr = gh.pull(number)
        # A factory PR is one the App opened on a factory branch: a person's branch named like one is theirs.
        hit = branch_kind(pr["ref"]) if pr["repo"] == gh.repo and pr.get("author") == app_id else None
        if hit is None:
            return ({"item": None, "why": "not a factory PR"},)
        from_pr = number
        if hit[0] == "release":
            release_pr = pr
        else:
            issue = gh.issue(hit[0])
    else:
        issue = first
    # A closed item is done: a reply there moves nothing, and the handler doesn't answer it. A revision reads an
    # open PR whose issue CD closed (open_pr): the PR is what it revises.
    if (release_pr or issue)["state"].lower() != "open" and not (open_pr and from_pr is not None):
        return ({"item": None, "why": "closed"},)
    issue_comments = []
    if release_pr is not None:
        item = {"key": f"pr-{number}", "kind": "release", "issue": None, "from_pr": from_pr,
                "prs": [{**release_pr, "kind": "release"}]}
        threads, labels = [number], release_pr["labels"]
    else:
        n = issue["number"]
        prs = [p for p in gh.issue_prs(n) if p.get("author") == app_id]
        if from_pr is not None and from_pr not in {p["number"] for p in prs}:
            return ({"item": None, "why": "closed"},)
        issue_comments = gh.comments(n)
        kind = factory_issue(issue, [c for c in issue_comments if is_app(c["user"], app_id)], app_id)
        if kind is None and prs:
            # An open factory PR (the App's) makes it the factory's: a direct fix CD started by label loses that label
            # once the draft is published, and triage never ran.
            kind = "issue"
        if kind is None:
            return ({"item": None, "why": "not a factory issue"},)
        item = {"key": str(n), "kind": kind, "issue": n, "from_pr": from_pr, "prs": prs}
        threads, labels = [n] + [p["number"] for p in prs], issue["labels"]
    comments, reviews, inline = [], [], []
    for t in threads:
        comments += issue_comments if t == item["issue"] else gh.comments(t)
        if t != item["issue"]:
            got = gh.reviews(t)
            reviews += with_words(got)
            inline += as_submitted(got, gh.inline(t))
    app_comments = sorted((c for c in comments if is_app(c["user"], app_id)), key=lambda c: (c["created_at"], c["id"]))
    replies = [{**c, "kind": "comment"} for c in comments if not is_app(c["user"], app_id)] + reviews + inline
    if sources == "issue":
        replies = [r for r in replies if r["on"] == item["issue"]]
    for r in replies:
        r["cd"] = gh.is_cd(r["user"])
    return item, issue, labels, comments, replies, app_comments


KEEP = ("kind", "id", "on", "created_at", "body", "state", "path", "line", "review", "deferred")


def shown(r):
    """A reply as the handler and revise pass it on: its fields, and its author's login."""
    return {**{k: r[k] for k in KEEP if k in r}, "author": r["user"].get("login")}


def read(gh, key, app_id, finished_run=None, sources="all", registry=None, cap=None):
    """Everything the handler reads about one item, or {"item": None} for one that isn't the factory's."""
    got = gather(gh, key, app_id, sources)
    if len(got) == 1:
        return got[0]
    item, issue, labels, comments, replies, app_comments = got
    records, heads = {}, {}
    for pr in item["prs"]:
        if pr["kind"] == "impl":
            rec = unfinished_records.newest(app_comments, app_id, pr["number"])
            if rec:
                records[str(pr["number"])] = rec
            if pr.get("head"):
                heads[str(pr["number"])] = unfinished_records.head_state(app_comments, app_id, pr["number"], pr["head"])
    st = state(item, labels, app_comments, gh.runs(), registry, finished_run,
               follow_up=item["issue"] is not None and filed_follow_up(issue, app_id), unfinished=records, heads=heads,
               takeable={(r["kind"], r["id"]) for r in replies if r.get("cd")})
    for hold in st["owed"] if sources == "all" else []:
        # What it waits for isn't given yet, so no reply starts it (reply_act.settle). Where report_back.py looks: the PR
        # that asked, and the issue.
        if hold.get("gate"):
            asked_at = first_asked(app_comments, app_id, hold["gate"])
            there = [r for r in replies if asked_at is None or r["on"] in (asked_at.get("on"), item["issue"])]
            if not results_given(there, asked_at, hold["gate"], gh.is_cd, gh.is_session):
                hold["missing"] = True
    book = ledger(app_comments)
    cutoff = history_cutoff(book, app_comments, cap)
    todo = pending(replies, book, cutoff, st["revise_started"], item["kind"] == "improve")
    if item["from_pr"] is None and todo and todo[-1]["on"] in {p["number"] for p in item["prs"]}:
        # A pass the item's key started (a drain, a PR comment's handoff): the newest reply's PR is what it's about.
        item = {**item, "from_pr": todo[-1]["on"]}
    row, actions, target = choose(item, st, todo)
    return {"item": {k: item[k] for k in ("key", "kind", "issue", "from_pr")}, "state": st, "row": row,
            "actions": actions, "target": target, "cutoff": cutoff,
            "pending": [shown(r) for r in todo],
            "claims": book["claims"],
            "asked": asked(item, st, app_comments, app_id),
            "body": body_text(issue),
            "thread": thread(comments, replies, app_id)}


BODY_CHARS = 8000


def body_text(issue):
    """The issue's body without the App's leading markers (a weekly report's proposals, say), cut to BODY_CHARS: the
    classifier's evidence, never instructions. '' for a release PR, whose item has no issue."""
    text = (issue or {}).get("body") or ""
    lines = text.split("\n")
    text = "\n".join(lines[len(markers.leading(text)):]).strip()
    if implement_guard.TOKEN.search(text):
        # Neither the reply artifact nor the classifier holds a credential pasted into the issue.
        return "[not shown: a line in it looks like a credential]"
    return text if len(text) <= BODY_CHARS else text[:BODY_CHARS] + " [cut]"


def asked(item, st, app_comments, app_id):
    """The question the issue waits on, with its options' codes (questions.py; Part 2), or None: the handler's option
    shortcut reads CD's picks against it, and the classifier gets it. Only while the issue is in needs-input: a stop
    since (triage's wait, say) carries no stage marker, and the newest one's question is no longer open."""
    if st["label"] != "factory:needs-input":
        return None
    return questions.asked([c for c in app_comments if c.get("on") == item["issue"]], app_id)


def waiting(gh, key, app_id, since_run=None):
    """CD's replies on the item that the handler hasn't acted on (pending, deferred ones included), for a step the
    factory continued itself: it holds while they wait (CD, 2026-12-15). [(kind, id)]; waiting_read says more."""
    return waiting_read(gh, key, app_id, since_run)[0]


def waiting_read(gh, key, app_id, since_run=None):
    """waiting's replies, and the history cutoff it used when the item has no ledger yet (None with one): a hold writes
    it to the ledger, so every later read keeps it. With no ledger, since_run (the run that continued this step)
    caps the cutoff at the second before it started: the newest App comment is often that run's own report, posted
    after a reply CD gave while it worked. The run is read only then."""
    got = gather(gh, key, app_id)
    if len(got) == 1:
        return [], None
    item, _, _, _, replies, app_comments = got
    book = ledger(app_comments)
    if book["cutoff"] is None and since_run:
        # The App's newest comment from before the run, else the run's start: never later than a reply CD gave
        # while it worked, nor than one from before it whose own handler pass is still to come (that pass caps at
        # its reply, and the hold's cutoff, once written, is the ledger's for every pass).
        cap = gh.second_before_run(since_run)
        cutoff = history_cutoff(book, [c for c in app_comments if (c.get("created_at") or "") <= cap], cap)
    else:
        cutoff = history_cutoff(book, app_comments)
    todo = pending(replies, book, cutoff, improve=item["kind"] == "improve")
    return [(r["kind"], r["id"]) for r in todo], (cutoff if book["cutoff"] is None else None)


def legacy_revision(app_comments, pr):
    """When the PR's last revision from before the ledger was posted: one with a factory-revise marker and no
    factory-replies marker read every reply before it (by time, then). None when there's none."""
    out = None
    for c in app_comments:
        names = [n for n, _ in markers.leading(c.get("body"))]
        if c.get("on") == pr and "revise" in names and "replies" not in names:
            out = c["created_at"]
    return out


def requests(gh, pr, app_id, claim=None, cap=None, only=None):
    """What a revision of a PR answers (R4), by ID: the claim's replies when the handler started it, else CD's
    replies on the PR that no revision answered and no revise claim took, since its last revision from before the
    ledger. A reply the handler only answered counts: CD's label or Request changes review asks for this revision.
    The item's history cutoff isn't applied either. only: these IDs (the gate's), with their bodies. Returns {"requests": [...], "ids": {kind: [...]}, "cutoff"}: the cutoff (capped) that the
    revision's own marker carries, so a reply posted while it works stays pending."""
    got = gather(gh, f"pr-{pr}", app_id, open_pr=True)
    if len(got) == 1:
        raise Failed(f"PR #{pr}: {got[0]['why']}")
    item, _, _, _, replies, app_comments = got
    book = ledger(app_comments)
    if claim is not None:
        found = [c for c in app_comments if c["id"] == claim]
        claimed = [set(map(tuple, c["replies"])) for c in book["claims"] if c["id"] == claim]
        if not found or not claimed:
            raise Failed(f"claim {claim} isn't one of the factory's on this item")
        # Never one an old redirect asked for on the issue (redirected, no longer written): never a change request.
        picked = [r for r in replies
                  if (r["kind"], r["id"]) in claimed[0] and (r["kind"], r["id"]) not in book["redirected"]]
    else:
        since = legacy_revision(app_comments, pr)
        # Not an answer an old redirect asked CD to give on the issue (redirected): it was never a revision request.
        # Nor one a continue claimed (a stage's answer, a go-on), which was never a change request either.
        picked = [r for r in replies if r["on"] == pr and r.get("cd") and (r["kind"], r["id"]) not in book["revised"]
                  and (r["kind"], r["id"]) not in book["redirected"] and (r["kind"], r["id"]) not in book["continued"]
                  and (since is None or r["created_at"] > since)]
    # Never a reply a continue claimed (a stage's answer, a go-on), on any path: never a change request.
    picked = [r for r in picked if (r["kind"], r["id"]) not in book["continued"]]
    # What a revision of this PR that stopped in its resolution kept: this revision takes it too, however it started.
    # Still CD's (people.py, read now), as every request is, and never one an old redirect asked for on the issue.
    kept = book["kept"].get(pr, set()) - book["redirected"]
    picked += [r for r in replies if (r["kind"], r["id"]) in kept and r.get("cd") and r not in picked]
    if only is not None:
        picked = [r for r in picked if (r["kind"], r["id"]) in only]
    # The revisions that kept them, oldest first: the PR head each started from (whose changes, maybe unreviewed, this
    # revision reviews with its own) and what it said of each request (its comment, without its markers), so it never
    # does twice what one did, or answered.
    taken = {(r["kind"], r["id"]) for r in picked} & kept
    kept_from = []
    for c in book["claims"]:
        if c["action"] == "stopped" and c.get("on") == pr and not c["released"] \
                and taken & {tuple(x) for x in c["replies"]}:
            body = next((x.get("body") or "" for x in app_comments if x["id"] == c["id"]), "")
            answer = "\n".join(line for line in body.splitlines() if not line.startswith("<!-- factory-")).strip()
            # What it said of each request first: a cut never drops that for a resolution's diff before it.
            at = answer.find("### What you asked for")
            if at > 0:
                end = answer.find("\n### ", at + 1)
                end = len(answer) if end < 0 else end
                answer = answer[at:end].strip() + "\n\n" + (answer[:at] + answer[end:]).strip()
            kept_from.append({"base": c.get("base"),
                              "answer": answer if len(answer) <= KEPT_CHARS else answer[:KEPT_CHARS] + " [cut]"})
    picked.sort(key=lambda r: (r["created_at"], KINDS.index(r["kind"]), r["id"]))
    ids = {kind: sorted(r["id"] for r in picked if r["kind"] == kind) for kind in KINDS}
    # A kept request was given to an earlier revision that stopped before answering it (out of time, or in its
    # resolution): the revision reads what that one did (its commits and comment) and never does it twice.
    return {"requests": [{**shown(r), **({"kept": True} if (r["kind"], r["id"]) in kept else {})} for r in picked],
            "kept_from": kept_from, "ids": {k: v for k, v in ids.items() if v},
            "cutoff": history_cutoff(book, app_comments, cap)}


# How much of a kept request's earlier revision comment the next revision's context carries.
KEPT_CHARS = 8000
# The thread items the handler's agent sees as evidence, newest last: never instructions.
THREAD_ITEMS = 20
THREAD_CHARS = 3000
# A code revision's copy of its verification (implement_guard.py), for the app: its prose says the same, and the copy
# could fill the cut.
COPY_LINE = re.compile(r"^<!-- factory-verification: .* -->\n?", re.M)


def thread(comments, replies, app_id):
    """The item's last THREAD_ITEMS comments and reviews, each cut to THREAD_CHARS: who wrote it (the factory, CD or
    someone else), when, where, and what."""
    cd = {(r["kind"], r["id"]): r.get("cd") for r in replies}
    items = [{**c, "kind": "comment"} for c in comments] + [r for r in replies if r["kind"] != "comment"]
    items.sort(key=lambda r: (r["created_at"], KINDS.index(r["kind"]), r["id"]))
    out = []
    for r in items[-THREAD_ITEMS:]:
        who = "factory" if is_app(r["user"], app_id) else "CD" if cd.get((r["kind"], r["id"])) else "someone else"
        body = r.get("body") or ""
        if who == "factory":
            # Neither machine-readable copy: a revision's verification (COPY_LINE), nor the questions' marker, which is
            # the context's own field (asked).
            body = questions.unmarked(COPY_LINE.sub("", body))
        out.append({"kind": r["kind"], "id": r["id"], "on": r["on"], "created_at": r["created_at"], "from": who,
                    "body": body if len(body) <= THREAD_CHARS else body[:THREAD_CHARS] + " [cut]"})
    return out


def claimed(gh, issue, app_id, claim=None):
    """CD's answers as a stage reads them (claimed's usage above): {"accepted", "earlier", "earlier_unread"}, and with
    a claim "claimed" too.
    - claimed: this continue claim's replies, oldest first, wherever CD posted them (the reply that restarted it).
    - accepted: the replies of the continue that answered the question the issue waits on (the first open continue
      after it, for that question when its claim names one): the picks a stage reads, on this run or any later one.
      None when no continue answered it (CD's answer went another way, or none came yet).
    - earlier: CD's other replies on a PR that continues claimed, which the issue's own thread doesn't hold; and
      earlier_unread, those that can't be read now (their PR closed), as kind:id words.
    A claim that isn't an open continue, or whose replies can't be read or aren't CD's now, fails: a stage never starts
    on part of an answer. With no claim, an issue that isn't the factory's (yet) has nothing to add."""
    got = gather(gh, str(issue), app_id)
    if len(got) == 1:
        if claim is None:
            return {"accepted": None, "earlier": [], "earlier_unread": []}
        raise Failed(f"#{issue}: {got[0]['why']}")
    item, _, _, _, replies, app_comments = got
    book = ledger(app_comments)
    order = lambda r: (r["created_at"], KINDS.index(r["kind"]), r["id"])  # noqa: E731 -- the handler's order
    by_key = {(r["kind"], r["id"]): r for r in replies}

    def replies_of(c):
        ids = {tuple(k) for k in c["replies"]}
        missing = ids - set(by_key)
        if missing:
            raise Failed(f"claim {c['id']}'s replies " + ", ".join(f"{k}:{i}" for k, i in sorted(missing))
                         + " couldn't be read (a closed PR's thread, say)")
        got = sorted((by_key[k] for k in ids if by_key[k].get("cd")), key=order)
        if not got:
            raise Failed(f"none of claim {c['id']}'s replies is CD's now (people.py): nothing to act on")
        return got

    continues = [c for c in book["claims"] if c["action"] == "continue" and not c["released"]]
    out = {}
    this = None
    if claim is not None:
        this = next((c for c in continues if c["id"] == claim), None)
        if this is None:
            raise Failed(f"claim {claim} isn't an open continue of the factory's on #{issue} (its thread may be a closed "
                         "PR's)")
        out["claimed"] = [shown(r) for r in replies_of(this)]
    question = questions.asked(app_comments, app_id)
    answered = None
    if question is not None:
        # The continue since the question that answered it: a restart that names it, whatever came between (a start
        # whose recheck skipped it); else the first restart that couldn't name it, or a claim from before routes. A
        # start (factory-release's "try again", a stage label's) began a stage afresh, and a continue on a PR's row (a
        # revision, a resolve) is that PR's: neither answered it, whatever it said.
        since = [c for c in continues if (c.get("created_at") or "") > (question.get("created_at") or "")]
        answered = next((c for c in since if c.get("question") == question.get("comment")), None) or next(
            (c for c in since if c.get("question") is None and c.get("route") in (None, "restart")), None)
    try:
        # With the handler's ledger on the item, its claims are the only answers (CD, 2026-12-15): none means no picks
        # ([]), never picks read from the thread, where a question CD asked back ("1b? what would that cost") would
        # become one. Only an item with no ledger at all (from before the handler) reads the thread's, as before (None).
        out["accepted"] = [shown(r) for r in replies_of(answered)] if answered else (
            [] if book["cutoff"] is not None else None)
    except Failed:
        # Only this run's own claim must read whole; an older answer that can't be read now (a closed PR's thread) is
        # history at most: no picks, never the thread's in its place, and the replies it can't read named.
        if answered is this:
            raise
        out["accepted"] = []
        out["accepted_unread"] = [f"{k}:{i}" for k, i in sorted(tuple(k) for k in answered["replies"])
                                  if (k, i) not in by_key]
    mine = {tuple(k) for k in this["replies"]} if this else set()
    others = book["continued"] - mine
    out["earlier"] = [shown(r) for r in sorted((by_key[k] for k in others if k in by_key and by_key[k].get("cd")
                                                and by_key[k].get("on") != item["issue"]), key=order)]
    out["earlier_unread"] = [f"{k}:{i}" for k, i in sorted(k for k in others if k not in by_key)]
    return out


def ledger_line(words, cutoff, run, claim=None, action="revise", left=""):
    """A revision's factory-replies marker: the requests its context held, by ID, so they're consumed (R4), with
    the cutoff the gate settled and the run. words are kind:id. action stopped: a revision that stopped in its
    resolution, which keeps them for the next revision of the PR (ledger's kept), never answered. left: those of a
    revise's words that none of its answers covers, kept the same way in the same receipt."""
    if action not in ("revise", "stopped"):
        raise ValueError(f"not a revision's action: {action!r}")
    ids, kept = {}, {}
    unanswered = set(left.split(",")) - {""}
    if not unanswered <= set(words.split(",")):
        raise ValueError(f"not among the requests: {left!r}")
    for w in words.split(","):
        kind, _, n = w.partition(":")
        if kind not in KINDS or not n.isdigit() or int(n) < 1:
            raise ValueError(f"not a reply: {w!r}")
        (kept if w in unanswered else ids).setdefault(kind, []).append(int(n))
    if not re.fullmatch(TIME, cutoff or "") or not cutoff:
        raise ValueError(f"not a cutoff: {cutoff!r}")
    # done: the revision ran and this is its receipt, which no later run cites; the sweep never releases it.
    payload = {"v": 1, "from": cutoff, "action": action, "replies": {k: sorted(v) for k, v in ids.items()},
               "run": int(run), "done": True}
    if kept:
        payload["left"] = {k: sorted(v) for k, v in kept.items()}
    if claim:
        payload["claim"] = int(claim)
    return markers.marker("replies", payload)


TIME = r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z)?"
ONLY = re.compile(r"((comment|review|inline):[1-9][0-9]*)(,(comment|review|inline):[1-9][0-9]*)*")


def usage():
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


def main(argv):
    repo = os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY") or ""
    if argv[:1] == ["ledger-line"]:
        action = "stopped" if argv[-1] == "--stopped" else "revise"
        argv = argv[:-1] if action == "stopped" else argv
        argv, left = (argv[:-2], argv[-1]) if argv[-2] == "--left" else (argv, "")
        if len(argv) not in (4, 5) or not argv[3].isdigit() or (len(argv) == 5 and not argv[4].isdigit()):
            return usage()
        try:
            print(ledger_line(argv[1], argv[2], argv[3], argv[4] if len(argv) == 5 else None, action, left))
            return 0
        except ValueError as e:
            print(f"::error::reply_state.py ledger-line: {e}", file=sys.stderr)
            return 2
    if argv[:1] == ["claimed"]:
        if len(argv) not in (2, 3) or not all(re.fullmatch(r"[1-9][0-9]*", a) for a in argv[1:]) or "/" not in repo:
            return usage()
        try:
            app_id = int(factory_settings.load()["app"]["user_id"])
            print(json.dumps(claimed(GitHub(repo), int(argv[1]), app_id, int(argv[2]) if len(argv) == 3 else None)))
            return 0
        except (Failed, people.Unknown, KeyError, ValueError, OSError) as e:
            print(f"::error::reply_state.py claimed: {e}", file=sys.stderr)
            return 2
    if argv[:1] == ["waiting"]:
        opts = dict(zip(argv[2::2], argv[3::2]))
        if len(argv) < 2 or len(argv) % 2 or not re.fullmatch(r"(pr-)?[1-9][0-9]*", argv[1]) or "/" not in repo \
                or not set(opts) <= {"--since-run", "--cutoff-to"} \
                or not re.fullmatch(r"([1-9][0-9]*(\.[1-9][0-9]*)?)?", opts.get("--since-run", "")):
            return usage()
        try:
            app_id = int(factory_settings.load()["app"]["user_id"])
            words, cutoff = waiting_read(GitHub(repo), argv[1], app_id, opts.get("--since-run") or None)
            if opts.get("--cutoff-to"):
                pathlib.Path(opts["--cutoff-to"]).write_text(cutoff or "")
            print(" ".join(f"{k}:{i}" for k, i in words))
            return 0
        except (Failed, halt.Failed, people.Unknown, KeyError, ValueError, OSError) as e:
            print(f"::error::reply_state.py waiting: {e}", file=sys.stderr)
            return 2
    if len(argv) < 2 or argv[0] not in ("read", "requests") or "/" not in repo or len(argv) % 2:
        return usage()
    opts = dict(zip(argv[2::2], argv[3::2]))
    if opts.get("--cap") == "now":
        # The second before now: what's posted from here on stays pending.
        opts["--cap"] = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not re.fullmatch(TIME, opts.get("--cap", "")):
        return usage()
    if argv[0] == "read":
        if not re.fullmatch(r"(pr-)?[1-9][0-9]*", argv[1]) \
                or not set(opts) <= {"--finished-run", "--sources", "--cap"} \
                or opts.get("--sources", "all") not in ("all", "issue") \
                or not re.fullmatch(r"[0-9]*", opts.get("--finished-run", "")):
            return usage()
    elif not re.fullmatch(r"[1-9][0-9]*", argv[1]) or not set(opts) <= {"--claim", "--cap", "--only"} \
            or not re.fullmatch(r"([1-9][0-9]*)?", opts.get("--claim", "")) \
            or ("--only" in opts and not ONLY.fullmatch(opts["--only"])):
        return usage()
    try:
        app_id = int(factory_settings.load()["app"]["user_id"])
        if argv[0] == "read":
            finished = int(opts["--finished-run"]) if opts.get("--finished-run") else None
            got = read(GitHub(repo), argv[1], app_id, finished, opts.get("--sources", "all"),
                       cap=opts.get("--cap") or None)
        else:
            only = None
            if "--only" in opts:
                only = {(w.split(":")[0], int(w.split(":")[1])) for w in opts["--only"].split(",")}
            got = requests(GitHub(repo), int(argv[1]), app_id, int(opts["--claim"]) if opts.get("--claim") else None,
                           opts.get("--cap") or None, only)
        print(json.dumps(got, indent=1))
        return 0
    except (Failed, halt.Failed, people.Unknown, KeyError, ValueError, OSError) as e:
        print(f"::error::reply_state.py: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
