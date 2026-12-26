"""The reply handler's writer (z-sdlc's design for v4.0.0, Part 1, factory-reply.yml's act and notice jobs). The agent
only picks an action and writes an answer (R9): this re-reads the item, checks the action against what its state
allows, works out every target itself, and writes the ledger's markers (reply_state.py reads them).

Usage: python3 -I reply_act.py intake <read.json> <dir> [--handoff] [--releases <releases.json>]
                                     [--diff <file> <pr>]
         from reply_state.py read's output: writes <dir>/intake.json (what act needs) and <dir>/reply-context.json
         (what the classifier reads: the item, its state, the actions it may pick, CD's pending replies, and the
         recent thread as evidence), and prints the mode, then the pending replies as kind:id words.
       python3 -I reply_act.py act <intake.json> [<answer.md>]
         intake.json: what intake read (reply_state.py read's output, plus "mode": classify, shortcut or defer, and
         "shortcut": which shortcut, stop or continue). answer.md: the classifier's checked, unmarked answer; its action
         is $ACTION. Re-reads the item first: when it moved since intake and this isn't $RETRY, it dispatches the
         handler again (once) and stops.
       python3 -I reply_act.py owe <issue> <workflow> <item> <run> [--from <cutoff> | --gate <G1> <words file>]
         a step the factory continued itself, held while CD's replies wait: its factory-owed marker on the issue. With
         --from (reply_state.py waiting's cutoff, on an item with no ledger yet), the ledger's first marker too, so
         the replies that held it stay pending for every later read (the drain's, the sweep's)
       python3 -I reply_act.py finish-carry-on <pr> <claim> [--head <sha>] [--result <result.json>] [--mark]
         in factory-revise.yml's finish-carry-on job, after a revision a claim started: "finished" when the claim is a
         carry-on's and the PR is left with nothing to do (finish_carry_on: at --head, the result asking CD nothing,
         $MERGE_SKIPPED empty, $RUN_ID's own run aside), else "not finished" and why. --mark records the head
         ready and asks factory-ci.yml to read CI on it, which marks the draft ready once CI passes, and says so.
       python3 -I reply_act.py recheck <issue> <claim> [--no-hand-back]
         in a release or resume run the handler dispatched with its claim, before it starts anything: "go" and the
         workflow to start (with " reproduce=true" for reproduction), or "skip" and a line for the issue when what the claim's continue starts has already started or finished since (a run of
         that stage for the issue since the claim) or where it leads moved (the claim's route, against the item now;
         RUN_ID is this run's own, which never counts). No work is done twice (CD, 2026-12-15). A stage run working
         hands the claim back, except with --no-hand-back (a resume whose issue no longer waits: that run reads the
         answer in the thread), which only says so.
       python3 -I reply_act.py notice <item> <kind:id>...
         the once-only comment that the factory couldn't read these replies yet; they stay pending. $CAP caps its
         history cutoff, as reply_state.py's --cap does.
Environment: GH_TOKEN (the job's: reads, and dispatches with actions: write; the App has no actions permission),
APP_TOKEN (the App's issues token: comments show as the factory App), GH_REPO or GITHUB_REPOSITORY, RUN_URL,
RUN_ID, DEFAULT_BRANCH, RETRY ("true" on the handler's own re-dispatch).
Exit 1 when a dispatch failed (its claim is released, and the comment says so); 2 when GitHub can't be read.

What each action does, for now: **answer** and **unclear** post the answer and claim the replies; **continue** on
`factory:needs-input` dispatches factory-resume.yml with the claim, which restarts the stage the question named;
**revise** on a factory PR (its code, spec or plan PR, or the issue's at `factory:review-capped` or `factory:gate`)
dispatches that PR's revise workflow with the claim, whose replies are what the revision answers. The answer goes on
the thread CD wrote on last. Every other action the table allows waits for a later slice, so intake offers the agent
only these (BUILT), and the answer says how to do the rest by hand. A request that is only "stop", "halt" or
"pause" is answered with the labels, which are the only stop (R7). On a waiting question, replies that only pick its
options (questions.py), one for each question that has them, continue its stage with no agent (Part 2's option
shortcut); a pick with words, or one that leaves a question open, goes to the classifier, which gets the question
and CD's picks too. While a run for the item is queued or running,
the replies get one acknowledgement and wait for it (deferred).
"""

import datetime
import json
import os
import pathlib
import posixpath
import re
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import implement_guard as guard  # noqa: E402
import markers  # noqa: E402
import questions  # noqa: E402
import reply_state  # noqa: E402
import settings as factory_settings  # noqa: E402
import stages  # noqa: E402
import unfinished as unfinished_records  # noqa: E402
import wait_notice  # noqa: E402
import working  # noqa: E402

# What act can do so far, by the action table's row: every row answers. Past the revision limit, revise still runs
# (R5).
BUILT = {"needs-input": ("continue",), "code PR": ("revise", "carry-on"), "spec PR": ("revise", "carry-on"),
         "conflicted code PR": ("revise", "continue", "carry-on"), "conflicted spec PR": ("revise", "continue", "carry-on"),
         "conflicted plan PR": ("revise", "continue", "carry-on"),
         "plan PR": ("revise", "carry-on"), "review-capped": ("revise", "carry-on"), "gate": ("revise", "carry-on"),
         "wait": ("continue",), "held follow-up": ("continue",), "in flight, no run": ("continue",),
         "halted": ("continue",)}
# The decisions that clear factory:escalated on the item's PRs (R5: it's cleared when CD's next decision is claimed).
DECISIONS = ("revise", "continue", "carry-on", "lift")
# What each label's stage is, for the classifier's effects.
STAGE_OF = {"factory:triage": "triage", "factory:ready-for-dispatch": "implementation",
            "factory:ready-to-plan": "planning"}
DIFF_MAX = 40_000
# A diff's files whose every line may be a credential (an env file, a key): the classifier gets their names, not their
# lines. Any other file's line that looks like a credential (implement_guard.TOKEN) keeps the whole diff out.
SECRET_FILE = re.compile(r"(?:^|/)(?:[^/]*\.env[^/]*|[^/]*\.(?:pem|key|p12|pfx)(?:[.~][^/]*)?)$", re.I)
DIFF_FILE = re.compile(r"^diff --git a/(.*) b/(.*)$")


def env_file():
    """The project's env file (factory.json's stack.env_file), whatever its name, or ''."""
    try:
        value = (factory_settings.load().get("stack") or {}).get("env_file") or ""
    except (OSError, ValueError, AttributeError):
        return ""
    if not isinstance(value, str) or not value:
        return ""
    # As git names it: config/./runtime.conf is config/runtime.conf.
    return posixpath.normpath(value).lstrip("/")


def read_diff(path):
    """A diff file as text, read as bytes: a lone carriage return in a hunk stays inside its line, never a new header
    (text mode would make it a line break)."""
    return pathlib.Path(path).read_bytes().decode("utf-8", errors="replace")


def screened(diff):
    """A PR's diff as the classifier may read it: a secret file's lines dropped (its header says so), and None when any
    line left looks like a credential. The reply artifact and the classifier's context never hold one."""
    out, hidden, own = [], False, env_file()
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            # A path git quotes (a tab, a quote) on either side, or a header a space in a path makes ambiguous
            # (" b/" twice), isn't one this can read: its lines are left out too. So is the project's own env file.
            m = DIFF_FILE.match(line)
            hidden = not m or '"' in line or line.count(" b/") != 1 or any(
                SECRET_FILE.search(name) or (own and name == own) for name in m.groups())
            out.append(line + (" [its lines aren't shown: it may hold credentials]" if hidden else ""))
        elif not hidden:
            out.append(line)
    text = "\n".join(out)
    return None if guard.TOKEN.search(text) else text
# continue by row: resume restarts a waiting question's stage; factory-release.yml releases a held follow-up, starts
# a start label's stage again, and triages a waiting issue again; under a halt, the handler lifts it itself.
RELEASES = ("wait", "held follow-up", "in flight, no run")
# The rows of a PR whose resolve stopped at its head: continue resolves it again.
CONFLICTED = ("conflicted code PR", "conflicted spec PR", "conflicted plan PR")
# The workflow that revises a PR of each kind.
REVISE = {"impl": "factory-revise.yml", "spec": "factory-revise-doc.yml", "plan": "factory-revise-doc.yml"}
ANSWER_ONLY = ("answer", "unclear")
# A cutoff as the ledger writes it.
TIME = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"
STOP = re.compile(r"^\s*(stop|halt|pause)\s*[.!]*\s*$", re.I)
STOP_ANSWER = ("A reply can't stop the factory. Add `factory:pause` to the issue or its PR to stop at the next step "
               "and keep the work, or `factory:stop` to stop at once and drop what it hadn't published. Taking the "
               "label off lifts it.")
RELEASE_TEXT = {
    "stranded": "The factory claimed your reply but never started what it said it would, so the reply is waiting "
                "again; the next pass acts on it.",
    "its run failed": "What the factory started for your reply failed before it acted, so the reply is waiting "
                      "again; the next pass acts on it once more.",
}


# What intake compares with the live state before acting: a change in any of these is a move, and so is a newer
# question (moved).
MOVES = ("label", "halted", "working", "prs")


class Failed(Exception):
    """GitHub couldn't be read or written."""


class Reported(Failed):
    """A failure the handler has told CD of already: the run's notice says nothing more (exit 1)."""


def built(row, actions):
    """The actions intake offers the agent: the row's, cut to what act can do so far."""
    return [a for a in actions if a in ANSWER_ONLY or a in BUILT.get(row, ())]


def shortcut(pending):
    """The action a reply needs no agent for, or None. A request to stop gets the labels' answer."""
    if pending and all(STOP.match(r.get("body") or "") for r in pending):
        return "stop"
    return None


def picked(read):
    """The option shortcut (Part 2): on a waiting question whose every part has options, CD's replies that only pick
    them, one for each, newer than the question, on the issue or a PR (the restarted stage reads the claim's replies
    wherever they are). The picks, or None: the classifier reads them. A
    question CD answers in words can't be answered by a code, so a stop that has one is never continued by codes; nor
    is one the handler has answered on since, since a code may then answer the handler (which option to explain)."""
    question = read.get("asked")
    if read.get("row") != "needs-input" or "continue" not in built(read["row"], read["actions"]) or not question \
            or not all(q["options"] for q in question["questions"]) \
            or any(not c.get("released") and c.get("action") in ANSWER_ONLY
                   and (c.get("created_at") or "") >= (question.get("created_at") or "")
                   for c in read.get("claims") or []):
        return None
    chosen = {}
    for r in read["pending"]:
        if not questions.newer(r, question):
            return None
        got, before = questions.picks(r.get("body"), question["questions"])
        if not got or before or any(p["text"] for p in got):
            return None
        for p in got:
            # Two different picks for one question: which one CD means is the classifier's to read.
            if chosen.setdefault(p["question"], p)["option"] != p["option"]:
                return None
    return list(chosen.values()) if set(chosen) == {q["id"] for q in question["questions"]} else None


def waiting_question(read):
    """The question the classifier is shown, and CD's picks of its options in the pending replies, on the issue or a PR
    (with words, or leaving a question open, they're its to read): only while the issue waits on it (the needs-input
    row). The same reading the restarted stage gives the claim's replies (questions.py context --claimed)."""
    question = read.get("asked") if read.get("row") == "needs-input" else None
    return question, questions.answers(question, [{**r, "cd": True} for r in read["pending"]])


def shortcut_act(intake, now, replies):
    """A shortcut's action and words, read again against the live item: a bare stop gets the labels, and picks
    continue the waiting stage only when every reply waiting now is the ones intake read, and they still pick (none
    newer, none edited, the same question). (None, None) otherwise: nothing is claimed, and they're read again."""
    if intake.get("shortcut") != "continue":
        return "answer", STOP_ANSWER
    got = picked(now)
    if got is None or {(r["kind"], r["id"]) for r in now["pending"]} != {(r["kind"], r["id"]) for r in replies}:
        return None, None
    return "continue", "You picked " + ", ".join(f"**{p['option']}** ({questions.words(p['label'])})" for p in got) + "."


def mode(read, handoff=False, releases=()):
    """What intake does with what it read: release (a claim of the item's stranded or whose run failed, which
    every pass checks: CD, 2026-12-15), none (nothing to act on), defer (a run is working; acknowledge what no
    acknowledgement listed yet), shortcut, classify, or handoff: classify in a run act dispatches, for a comment on
    a PR, whose event claude-code-action would set the PR's branch up for."""
    if read.get("item") is not None and releases:
        return "release"
    if read.get("item") is None or not read["pending"]:
        return "none"
    if read["state"]["working"]:
        return "defer" if any(not r["deferred"] for r in read["pending"]) else "none"
    if shortcut(read["pending"]) or picked(read):
        return "shortcut"
    return "handoff" if handoff else "classify"


def carry_on_case(now):
    """What carry-on does in this state, worked out from live state (R6): (case, PR number).
    revise: CD's requests a revision kept for the next one (reply_state.py's kept), which that revision answers;
    explain: a spec or plan PR (CD's merge is what starts the next stage); gate: a fresh gate request at the code PR's
    head (the issue is at factory:gate); resume: the next segment of execution is held for CD's reply (a factory-owed
    implement run), so it's re-run; waits: that segment is held for a gate's results, which nobody has given yet
    (settle), and a session's "carry on" isn't them; continue: the code PR's head is its newest unfinished-work record's, so implement
    carries on from there; retired: that record is a retired advisor comparison's, which implement no longer continues;
    unfinished: a draft whose current head still has work left (unfinished.head_state: a revision that ran out of time,
    production gates still to pass, or a head that moved past an unfinished stop with no record that the work got
    done), which is never marked ready; a head the PR's stop records don't cover is parked;
    ready: a draft code PR with nothing held or unfinished is marked ready, with the findings CD accepted recorded;
    merge: a code PR that's ready already. None when there's no PR to act on."""
    pr = next((p for p in now["state"]["prs"] if p["number"] == now.get("target")), None)
    if pr is None:
        return None, None
    # CD never says a thing twice (CD, 2026-12-15): a revision that ran out of time, or stopped in its resolution,
    # kept CD's requests (reply_state.py's kept). Carrying on is the revision that answers them, before anything is
    # marked ready or merged.
    if pr["kind"] in REVISE and (now["state"].get("kept") or {}).get(str(pr["number"])):
        return "revise", pr["number"]
    if pr["kind"] in ("spec", "plan"):
        return "explain", pr["number"]
    if pr["kind"] != "impl":
        return None, None
    held = [o for o in now["state"].get("owed") or [] if o["workflow"] == "factory-implement.yml"]
    # A segment held for a gate's results comes after that gate, so the label is only one that wasn't taken off.
    if now["state"].get("label") == "factory:gate" and not any(o.get("gate") for o in held):
        return "gate", pr["number"]
    if held:
        return ("waits" if all(o.get("missing") for o in held) else "resume"), pr["number"]
    rec = (now["state"].get("unfinished") or {}).get(str(pr["number"]))
    # A question stop's record (asked) is continued by CD's answer to the question, never by a carry-on.
    if rec and rec.get("head") == pr.get("head") and not rec.get("asked"):
        return ("retired" if rec.get("advisor") else "continue"), pr["number"]
    if not pr.get("draft"):
        return "merge", pr["number"]
    # Nothing is marked ready that isn't (CD, 2026-12-15): a head with work left stays a draft, whatever its label, and
    # so does one the factory has no stop record for, though it recorded this PR's stops (a push no stop covers).
    # A revision's own work is CD's requests it kept, which the ledger holds (kept, above): with none kept, a later
    # receipt answered them (a revision that only answered, at the same head, records no stop of its own).
    at = (now["state"].get("heads") or {}).get(str(pr["number"]))
    if at == "execution":
        return "unfinished", pr["number"]
    if at == "unrecorded":
        return "parked", pr["number"]
    # Only review-capped says the work is finished (its review stopped with findings open). Any other draft may have
    # phases left (a gate's next segment that never started, say): it stays parked, and the answer says how to go on.
    return ("ready" if now["state"].get("label") == "factory:review-capped" else "parked"), pr["number"]


def classified(read):
    """What carry-on was classified to do: its case, PR and the PR's head. act refuses to do anything else."""
    case, pr = carry_on_case(read)
    head = next((p.get("head") for p in read["state"]["prs"] if p["number"] == pr), None)
    return {"case": case, "pr": pr, "head": head}


def effects(read):
    """What each action the classifier may pick does here, in words: it picks by what CD asked for, never by what a
    word in the reply resembles."""
    st, row = read["state"], read["row"]
    held = ", ".join(f"`{o['workflow']}`" for o in st.get("owed") or [] if not o.get("missing"))
    then = f", then starts the held {held} (it waited for this reply)" if held else "; nothing moves"
    out = {"answer": "posts your answer" + then, "unclear": "posts your question back" + then}
    hold = next((o for o in st.get("owed") or [] if o.get("gate")), None)
    if hold and hold.get("missing"):
        out["answer"] += (f". The held `{hold['workflow']}` goes on waiting: it needs the results of production gate "
                          f"{hold['gate']}, done by hand, and no reply gives them yet. A session's reply counts as them only "
                          f"when it opens with \"{hold['gate']}'s results:\"")
    elif hold:
        out["answer"] += (f". The held work waits for CD's results from production gate {hold['gate']}, which CD did by "
                          "hand: a reply that gives them, or says there is nothing to report, is this action, never a "
                          "revision. The work reads the reply for each value the gate asks for, and stops to ask for any "
                          "that's missing")
    stage = label_stage(st)
    stop = (st.get("conflicted") or {}).get(str(read.get("target")), {})
    last = stop.get("status", "stopped")
    # A stop before the agent (a dependency file in conflict): resolving again stops the same way while that holds, and a
    # revision answers without merging. CD merges it.
    blocked = {"dependency": "a dependency file in conflict"}.get(stop.get("why", ""))
    # Requests a revision that stopped in its resolution kept: going on is that revision's, not a bare resolve.
    kept = (st.get("kept") or {}).get(str(read.get("target")), 0)
    cont = {"needs-input": (f"restarts the stage that asked ({st.get('stage')}), with the replies continue claims as "
                            "CD's answer, wherever CD posted them (the issue or a PR)"),
            "wait": "triages the issue again",
            "held follow-up": (f"releases the held follow-up: starts its {stage or 'triaged'} stage, "
                               "as factory:go does"),
            "in flight, no run": f"starts {stage or 'its stage'} again",
            "halted": f"takes {st.get('halted')} off and lifts it: what it held runs again",
            **{f"conflicted {kind} PR": (f"starts a revision of PR #{read.get('target')}, which answers the {kept} "
                                         f"request(s) the last revision kept, with this reply among them, "
                                         + (f"without merging the default branch while {blocked} holds (that merge "
                                            f"is CD's)" if blocked else "merging the default branch first")
                                         if kept else
                                         f"tries the resolve of PR #{read.get('target')} again, which stops the same "
                                         f"way while {blocked} holds: that's CD's to merge, and a revision doesn't merge "
                                         f"it either"
                                         if blocked else
                                         f"merges the default branch into PR #{read.get('target')} again and resolves "
                                         f"its conflicts, as the conflict sweep would (its last resolve {last}); a "
                                         f"revision merges first too, with CD's reply among its requests")
               for kind in ("code", "spec", "plan")}}
    if row in cont:
        out["continue"] = cont[row]
    if read.get("target"):
        out["revise"] = f"starts a revision of PR #{read['target']} that answers CD's reply" + (
            f" and the {kept} request(s) its last revision kept" if kept else "")
        case, pr = carry_on_case(read)
        out["carry-on"] = {
            "revise": f"starts a revision of PR #{pr}, which answers the {kept} request(s) its last revision kept, "
                      f"with this reply among them{readies(read, pr)}",
            "explain": f"says what CD's merge of PR #{pr} starts; nothing else moves (a spec or plan PR is ready)",
            "gate": f"asks for a fresh production gate run at PR #{pr}'s head (it never approves one)",
            "resume": f"starts the next segment of PR #{pr}'s execution, held for this reply",
            "waits": f"nothing: the next segment of PR #{pr}'s execution waits for a production gate's results, which no "
                     "reply gives yet",
            "continue": f"carries the unfinished execution in PR #{pr} on from where it stopped",
            "retired": f"nothing: PR #{pr} is a retired advisor comparison's, which the factory no longer continues",
            "parked": f"nothing: the factory can't tell PR #{pr}'s execution finished, so it stays a draft",
            "unfinished": f"nothing: PR #{pr}'s current head still has unfinished work, so it stays a draft",
            "ready": f"records that CD accepted PR #{pr}'s open findings and marks the draft ready for review",
            "merge": f"says PR #{pr} is ready already: CD merges it",
        }.get(case, "nothing: there's no PR to carry on")
    return {a: e for a, e in out.items() if a in built(row, read["actions"])}


def label_stage(st):
    """The stage the issue's state label starts: reproduction first when the plan's issue needs it."""
    label = st.get("label")
    return ("reproduction" if label == "factory:ready-to-plan" and "factory:needs-repro" in (st.get("labels") or [])
            else STAGE_OF.get(label))


def continue_route(read):
    """What continue starts from a state, as (what, stage): the same for two rows that start the same thing (wait,
    and an in-flight factory:triage with no run, both triage again). None where it isn't offered."""
    row, st = read["row"], read["state"]
    if "continue" not in built(row, read["actions"]):
        return None
    # The stop it restarts (its plan and PR are its marker's), and the halt it lifts (one CD set again is another).
    if row == "needs-input":
        return ("restart", st.get("stage"), st.get("stage_comment"))
    if row == "halted":
        return ("lift", st.get("halted"), st.get("halt_at"))
    if row in CONFLICTED:
        # The PR and the head its resolve stopped at: a push since is another head, which the sweep tries itself.
        head = next((p.get("head") for p in st.get("prs") or [] if p["number"] == read.get("target")), None)
        # A revision kept requests: going on revises, with them.
        if (st.get("kept") or {}).get(str(read.get("target"))):
            return ("revise", read.get("target"), head)
        return ("resolve", read.get("target"), head)
    return ("start", "triage" if row == "wait" else label_stage(st))


def intake(read, out_dir, handoff=False, releases=(), diff=None, diff_of=None):
    """Write what act and the classifier read; returns (mode, the pending replies as kind:id words)."""
    out_dir = pathlib.Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    how = mode(read, handoff, releases)
    extra = {"carry_on": classified(read)} if read.get("item") is not None and read.get("target") else {}
    which = None
    if how == "shortcut":
        which = "stop" if shortcut(read["pending"]) else "continue"
    (out_dir / "intake.json").write_text(json.dumps({**read, "mode": how, "releases": list(releases), **extra,
                                                     "shortcut": which}))
    if read.get("item") is not None:
        halt_at = read["state"].get("halt_at") if read["state"].get("halted") else None
        question, picks = waiting_question(read)
        context = {"item": read["item"], "row": read["row"], "allowed": built(read["row"], read["actions"]),
                   "effects": effects(read),
                   "state": {k: read["state"][k] for k in ("label", "halted", "stage", "prs", "working")},
                   "replies": [{**{k: r[k] for k in ("kind", "id", "created_at", "body", "path", "line") if k in r},
                                # Under a halt, only a reply after it can lift it (a go-ahead from before can't).
                                **({"after_halt": bool(halt_at) and r["created_at"] > halt_at}
                                   if read["state"].get("halted") else {})}
                               for r in read["pending"]],
                   # The question the issue waits on, with its options' codes, and CD's picks of them (Part 2).
                   "questions": question, "answers": picks,
                   # The issue's body (a weekly report's proposals, say): evidence, like the thread.
                   "body": read.get("body", ""),
                   "thread": read["thread"]}
        if diff is not None and diff_of:
            # The PR's changes, which the classifier can't read from its checkout of the default branch, without what
            # may be a credential.
            text = screened(diff)
            context["diff"] = {"pr": diff_of, "text": (
                "[not shown: a line in it looks like a credential]" if text is None
                else text if len(text) <= DIFF_MAX else text[:DIFF_MAX] + "\n[cut]")}
        (out_dir / "reply-context.json").write_text(json.dumps(context, indent=1))
    words = [f"{r['kind']}:{r['id']}" for r in (read.get("pending") or [])]
    return how, words


def ids(replies):
    out = {kind: [] for kind in reply_state.KINDS}
    for r in replies:
        out[r["kind"]].append(r["id"])
    return {k: sorted(v) for k, v in out.items() if v}


def moved(before, now):
    """What changed between intake's read and this one, in words; empty when nothing did."""
    if now.get("item") is None:
        return ["the item is closed"]
    out = []
    if {(r["kind"], r["id"]) for r in before["pending"]} != {(r["kind"], r["id"]) for r in now["pending"]}:
        out.append("a newer reply came in")
    for key in MOVES:
        if comparable(before["state"], key) != comparable(now["state"], key):
            out.append(f"its {key} changed")
    if newer_question(before, now):
        out.append("the factory asked a newer question")
    return out


def newer_question(before, now):
    """Whether the question the issue waits on changed since intake read it."""
    return (before.get("asked") or {}).get("comment") != (now.get("asked") or {}).get("comment")


def comparable(st, key):
    """A state field as moves compare it: a run going from queued to in progress is the same run."""
    if key == "working":
        return sorted((w["workflow"], w["run"]) for w in st.get("working") or [])
    if key == "prs":
        # factory:working comes and goes with the runs, which working compares: a PR's label alone isn't a move.
        return [{**p, "labels": [x for x in p.get("labels") or [] if x != working.LABEL]} for p in st.get("prs") or []]
    return st.get(key)


class GitHub:
    def __init__(self, repo, run_url="", default_branch="main"):
        self.repo, self.run_url, self.default_branch = repo, run_url, default_branch

    def _run(self, args, app=False):
        env = None
        if app and os.environ.get("APP_TOKEN"):
            env = {**os.environ, "GH_TOKEN": os.environ["APP_TOKEN"]}
        r = subprocess.run(["gh", *args], capture_output=True, text=True, env=env)
        if r.returncode != 0:
            raise Failed(f"gh {' '.join(args[:3])}: {r.stderr.strip()[:300]}")
        return r.stdout

    def comment(self, number, body):
        """Post a comment as the App; returns its ID."""
        return int(self._run(["api", f"repos/{self.repo}/issues/{number}/comments", "-f", f"body={body}",
                              "--jq", ".id"], app=True).strip())

    def dispatch(self, workflow, inputs):
        """Start workflow on the default branch; returns the run's ID when gh prints its URL, else None."""
        args = ["workflow", "run", workflow, "--ref", self.default_branch]
        for k, v in inputs.items():
            args += ["-f", f"{k}={v}"]
        m = re.search(r"/actions/runs/([0-9]+)", self._run(args))
        return int(m.group(1)) if m else None

    def hand_over(self, pr):
        """A finished draft is handed over ready once CI passes (CD, 2026-12-16): factory-ci.yml reads CI on it now
        (the head's ready stop record is already posted), and marks it ready when CI is green. A dispatch that fails
        leaves it to CI's next run on the PR."""
        try:
            self.dispatch("factory-ci.yml", {"pr": pr})
        except Failed as e:
            print(f"::warning::couldn't ask factory-ci.yml to read CI on #{pr}: {e}", file=sys.stderr)

    def unlabel(self, number, label):
        """Take a label off an issue or PR as the App; one that's gone already is no error."""
        env = {**os.environ, "GH_TOKEN": os.environ.get("APP_TOKEN") or os.environ.get("GH_TOKEN", "")}
        r = subprocess.run(["gh", "api", "-X", "DELETE", f"repos/{self.repo}/issues/{number}/labels/{label}"],
                           capture_output=True, text=True, env=env)
        if r.returncode != 0 and "HTTP 404" not in r.stderr:
            raise Failed(f"removing {label} from #{number}: {r.stderr.strip()[:300]}")

    def halted(self, issue):
        """Whether the issue carries a halt label now (halt.py halted): True, False, or None when it can't be read."""
        r = subprocess.run([sys.executable, "-I", str(pathlib.Path(__file__).resolve().parent / "halt.py"), "halted",
                            str(issue)], capture_output=True, text=True)
        return {0: True, 1: False}.get(r.returncode)

    def lift(self, issue):
        """Take the halt off the issue and its PRs, then lift it (halt.py undo), as the App with the job's actions."""
        env = {**os.environ, "ACTIONS_TOKEN": os.environ.get("GH_TOKEN", ""),
               "GH_TOKEN": os.environ.get("APP_TOKEN") or os.environ.get("GH_TOKEN", "")}
        r = subprocess.run([sys.executable, "-I", str(pathlib.Path(__file__).resolve().parent / "halt.py"), "undo",
                            str(issue)], capture_output=True, text=True, env=env)
        if r.returncode != 0:
            raise Failed(f"halt.py undo {issue}: {r.stderr.strip()[:300]}")

    def rerun(self, run):
        """Re-run a run the factory held (the job's token: the App has no actions permission)."""
        self._run(["api", "-X", "POST", f"repos/{self.repo}/actions/runs/{run}/rerun"])

    def newer(self, workflow, item, run):
        """Whether a run of workflow for item started after run (CD's own start, say): then the held one is stale."""
        out = self._run(["api", f"repos/{self.repo}/actions/workflows/{workflow}/runs?per_page=30",
                         "--jq", ".workflow_runs[] | [.id, .display_title] | @tsv"])
        registry = stages.load()
        for line in out.splitlines():
            rid, _, title = line.partition("\t")
            hit = stages.match_title(title, registry)
            if rid.isdigit() and int(rid) > run and hit and hit[0] == workflow and hit[2] == item:
                return True
        return False

    def read(self, key, cap=None):
        return reply_state.read(reply_state.GitHub(self.repo), key, app_id(), cap=cap)

    def mergeable(self, pr):
        """GitHub's mergeable for the PR against its base now: True, False, or None when it hasn't worked it out."""
        out = self._run(["api", f"repos/{self.repo}/pulls/{pr}", "--jq", ".mergeable"]).strip()
        return {"true": True, "false": False}.get(out)

    def read_item(self, key, finished_run=None):
        """The item as the handler reads it, without finished_run (the run reading it)."""
        return reply_state.read(reply_state.GitHub(self.repo), key, app_id(), finished_run=finished_run)

    def read_for_start(self, key, run_id=None):
        """The item as a start reads it: without the release and resume runs (Starting), nor this run."""
        return reply_state.read(Starting(self.repo), key, app_id(), finished_run=run_id)

    def comment_by_id(self, cid):
        """An issue or PR comment by its ID, or None when it's gone."""
        r = subprocess.run(["gh", "api", f"repos/{self.repo}/issues/comments/{cid}"], capture_output=True, text=True)
        if r.returncode != 0:
            if "HTTP 404" in r.stderr:
                return None
            raise Failed(f"reading comment {cid}: {r.stderr.strip()[:300]}")
        return json.loads(r.stdout)

    def started_since(self, workflow, issue, since, own=None):
        """The ID of a run of workflow for the issue that started at or after since (ISO 8601), other than own, or
        None: a run created since, or one re-run since (a re-run keeps its created_at; its attempt's start is
        run_started_at), from every run created in the 30 days GitHub lets a run be re-run."""
        start = datetime.datetime.fromisoformat(since.replace("Z", "+00:00")) - datetime.timedelta(days=RERUN_DAYS)
        window = start.strftime("%Y-%m-%dT%H:%M:%SZ")
        jq = ".workflow_runs[] | [.id, .display_title, .created_at, (.run_started_at // .created_at)] | @tsv"
        out = self._run(["api", "--paginate",
                         f"repos/{self.repo}/actions/workflows/{workflow}/runs?per_page=100&created=>={window}",
                         "--jq", jq])
        registry = stages.load()
        for line in out.splitlines():
            rid, title, created, started = (line.split("\t") + ["", "", ""])[:4]
            hit = stages.match_title(title, registry)
            if rid.isdigit() and int(rid) != own and max(created, started) >= since and hit and hit[0] == workflow \
                    and hit[1] == "issue" and hit[2] == int(issue):
                return int(rid)
        return None

    def run_link(self, run):
        return f"https://github.com/{self.repo}/actions/runs/{run}"


def app_id():
    return int(factory_settings.load()["app"]["user_id"])


def footer(run_url):
    return f"\n\n<sub>factory reply · [run]({run_url})</sub>" if run_url else ""


def post(gh, number, payload, text, marker=None):
    """A comment that opens with the ledger's marker (or another), as the App. The marker never costs the post
    (markers.fit)."""
    sub = footer(gh.run_url)
    body, _ = markers.fit(lambda line: (line + "\n" if line else "") + text + sub,
                          marker or markers.marker("replies", {"v": 1, **payload}))
    return gh.comment(number, body)


OWED_TEXT = ("Held: `{workflow}` waits until the factory has acted on your reply: it starts once your reply is "
             "answered, and a revision or a continue you ask for takes its place.")


def owe(gh, issue, workflow, item, run, cutoff=None, gate=None, said=None):
    """A step the factory continued itself, held because CD's replies wait (CD, 2026-12-15): its marker, which the
    handler settles once it acts (re-run after an answer, dropped for CD's other direction). cutoff: the history
    cutoff the hold read with, on an item with no ledger yet; written as the ledger's first marker, so a later read
    (the held run's drain, the sweep) keeps it rather than taking the newest App comment, which may be later than CD's
    reply, and the reply that held the step is never left behind. gate, said: the hold isn't for a reply CD posted but
    for one CD hasn't: what a gate CD does by hand asks for (report_back.py), whose words say what to post."""
    line = markers.marker("owed", {"v": 1, "workflow": workflow, "item": int(item), "run": int(run),
                                   **({"gate": gate} if gate else {})})
    if cutoff:
        line += "\n" + markers.marker("replies", {"v": 1, "from": cutoff})
    return post(gh, issue, None, said or OWED_TEXT.format(workflow=workflow), marker=line)


def settle(now, action):
    """How the claim settles the held steps: {"rerun": [...]} for an answer (the step runs, with CD's reply in its
    thread), {"dropped": [...]} when CD's reply asked for something else; None when there are none. An answer leaves a
    step whose gate results still aren't given held: it would only hold again, and ask again."""
    other = action in ("revise", "continue", "carry-on")
    runs = [o["run"] for o in now["state"].get("owed") or [] if other or not o.get("missing")]
    if not runs:
        return None
    return {"dropped": runs} if other else {"rerun": runs}


STILL_TEXT = ("**Still waiting for {gate}'s results:** no reply gives them yet, so the work after that step doesn't start. The "
              "comment that asks for them lists what to post, and a Claude session opens its comment with `{gate}'s "
              "results:`.")


def still_waits(now):
    """What an answer says of a step it leaves held (settle), so no reply reads as if the results were taken."""
    gate = next((o["gate"] for o in now["state"].get("owed") or [] if o.get("missing")), None)
    return "\n\n" + STILL_TEXT.format(gate=gate) if gate else ""


RERUN_FAILED = ("The held `{workflow}` didn't start again: GitHub refused its re-run ({why}). Re-run [its run]({url}) "
                "yourself, or start its stage again with its label.")
NEWER_UNKNOWN = ("The held `{workflow}` wasn't started again: the factory couldn't tell whether a newer run replaced it "
                 "({why}). If none did, re-run [its run]({url}) yourself.")


def rerun_owed(gh, now, settled):
    """Re-run the held steps the claim settled with rerun, but none a newer run of its workflow already replaced. The
    claim has settled them already, so a re-run GitHub refuses is said on the issue, where CD reads it, rather than
    left held with nothing to start it."""
    done = []
    for o in now["state"].get("owed") or []:
        if o["run"] not in (settled or {}).get("rerun", []):
            continue
        url = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{gh.repo}/actions/runs/{o['run']}"
        try:
            if gh.newer(o["workflow"], o["item"], o["run"]):
                continue
        except Failed as e:
            gh.comment(now["item"]["issue"], NEWER_UNKNOWN.format(workflow=o["workflow"], why=str(e)[:200], url=url)
                       + footer(gh.run_url))
            continue
        try:
            gh.rerun(o["run"])
        except Failed as e:
            gh.comment(now["item"]["issue"], RERUN_FAILED.format(workflow=o["workflow"], why=str(e)[:200], url=url)
                       + footer(gh.run_url))
            continue
        done.append(o["run"])
    return done


CARRY_ON_TEXT = {
    "revise": "**Carrying on:** the factory starts a revision of #{pr}, which answers the {kept} request(s) its last "
              "revision kept, with this reply among them{readies}.",
    "explain": "**Carrying on:** merging #{pr} is what starts the next stage: the factory waits for your merge.",
    "gate": "**Carrying on:** the factory asks for a fresh production gate run at #{pr}'s current head. It never "
            "approves one: approve the gate run when you want it to run.",
    "resume": "**Carrying on:** the factory starts the next segment of #{pr}'s execution, which waited for your reply.",
    # What it waits for is said by still_waits.
    "waits": "**Not carried on.**",
    "continue": "**Carrying on:** the factory continues the unfinished execution in #{pr} from where it stopped.",
    "retired": "**Not carried on:** #{pr} is a retired advisor comparison's: review it as it is, or close it.",
    "parked": "**Not carried on:** the factory can't tell #{pr}'s execution finished, so it stays a draft. Mark it "
              "ready yourself if it is, or say what's left and the factory revises it.",
    "unfinished": "**Not carried on:** #{pr}'s current head still has unfinished work: a run that pushed to it stopped "
                  "before it finished (production gates still to pass, say), or it moved past an unfinished stop with "
                  "no record that the work got done, which the factory can't carry on from. So it stays a draft rather "
                  "than be marked ready: what's left is yours to say (the factory revises it), or mark it ready "
                  "yourself if it's done.",
    "ready": "**Carrying on:** you accepted #{pr}'s open findings, so the factory marks the draft ready for review "
             "once CI passes on it, or reports what failed.",
    "merge": "**Carrying on:** #{pr} is ready already: merge it when you're satisfied.",
}
# The cases that start a run, its workflow, and the number its title gives (the sweep finds the run by these).
DISPATCHES = {"gate": "factory-gate.yml", "continue": "factory-implement.yml"}


def carry_on(gh, now, where, base, replies, answer, owed, dropped, classified_as=None):
    """CD's "stop reviewing and carry on" (R6), by what's left, worked out from live state (carry_on_case). It does only
    what the reply was classified to do: a case, PR or head that moved since refuses, and the next pass reads again."""
    case, pr = carry_on_case(now)
    if case is None:
        raise Failed(f"act has no PR to carry on for {now['row']}")
    live = classified(now)
    if classified_as and classified_as != live:
        cid = post(gh, where, {**base, "action": "answer", "replies": ids(replies)},
                   f"Not carried on: #{pr} changed while the factory read your reply (it was going to "
                   f"{classified_as.get('case')}, and would now {live['case']}), which your reply wasn't about: say "
                   "so if you want it.")
        return {"did": "refused", "action": "carry-on", "comment": cid}
    issue = now["item"]["issue"]
    # Resume re-runs the held implement run rather than dropping it, so the reply says nothing of dropping.
    kept = (now["state"].get("kept") or {}).get(str(pr), 0)
    text = (answer.strip() + "\n\n" if answer.strip() else "") \
        + CARRY_ON_TEXT[case].format(pr=pr, kept=kept, readies=readies(now, pr)) \
        + (still_waits(now) if case == "waits" else "" if case == "resume" else dropped)
    # A revision's claim is a revision's in the ledger (it takes these replies, so no other revision does), and its run
    # cites it in its title (claim-<id>), as a conflicted PR's continue does.
    payload = {**base, "action": "revise" if case == "revise" else "carry-on", "replies": ids(replies),
               **({"owed": owed} if owed and case != "waits" else {})}
    if case == "revise":
        # CD said carry on, which means finish it: the revision this starts marks the draft ready once it finishes
        # with nothing left (finish_carry_on, in factory-revise.yml's writer).
        payload["carry_on"] = pr
    requester = replies[-1].get("author") or ""
    if case == "resume":
        # The held implement run waited for this reply: carry-on runs it (settle's rerun), not a new one.
        payload["owed"] = {"rerun": [o["run"] for o in now["state"]["owed"]
                                     if o["workflow"] == "factory-implement.yml" and not o.get("missing")]}
    if case in ("ready", "merge"):
        # Before the claim: one that fails leaves the reply pending, and the next pass finds the PR handed over (merge),
        # which takes the label off if it's still there.
        if "factory:review-capped" in now["state"]["labels"]:
            gh.unlabel(issue, "factory:review-capped")
    if case in DISPATCHES:
        # Claimed first, naming the workflow and the number its run's title gives, so the sweep finds the run without
        # the dispatch's output; a failed dispatch releases the claim.
        payload["dispatches"] = {"workflow": DISPATCHES[case], "item": pr if case == "gate" else issue}
    ready_record = ""
    if case == "ready":
        # CD accepted the open findings: this head is handed over ready once CI passes, recorded in the claim itself
        # (unfinished.py's stop record, ready), which factory-ci.yml reads.
        head = next(p["head"] for p in now["state"]["prs"] if p["number"] == pr)
        ready_record = markers.marker(unfinished_records.STOPPED, unfinished_records.stopped(
            pr, head, int(os.environ.get("RUN_ID") or 0) or 1, "done", True))
    cid = post(gh, where, payload, text,
               marker=(markers.marker("replies", {"v": 1, **payload}) + "\n" + ready_record) if ready_record else None)
    if case == "ready":
        gh.hand_over(pr)
    clear_escalated(gh, now)
    if case == "resume":
        rerun_owed(gh, now, payload["owed"])
    if case == "revise":
        kind = next(p["kind"] for p in now["state"]["prs"] if p["number"] == pr)
        try:
            gh.dispatch(REVISE[kind], {"pr": pr, "requester": requester, "claim": cid})
        except Failed as e:
            post(gh, where, {**base, "release": cid},
                 f"That didn't start: the factory couldn't dispatch `{REVISE[kind]}`, so your reply is still waiting. "
                 "It's read again on your next reply, or within the hour.")
            raise Failed(f"dispatching {REVISE[kind]}: {e}") from e
    if case in DISPATCHES:
        if case == "gate":
            # The claim marks it CD's reply, not a label retry: a halt set since holds it (never lifted by this reply).
            inputs = {"pr": pr, "requester": requester, "claim": cid, "head": live["head"]}
        else:
            rec = now["state"]["unfinished"][str(pr)]
            inputs = {"issue_number": issue, "continue_pr": pr, **({"plan": rec["plan"]} if rec.get("plan") else {})}
        try:
            gh.dispatch(DISPATCHES[case], inputs)
        except Failed as e:
            post(gh, where, {**base, "release": cid},
                 f"That didn't start: the factory couldn't dispatch `{DISPATCHES[case]}`, so your reply is still "
                 "waiting. It's read again on your next reply, or within the hour.")
            raise Failed(f"dispatching {DISPATCHES[case]}: {e}") from e
    return {"did": "carry-on", "case": case, "comment": cid, "pr": pr}


def readies(read, pr):
    """What a carry-on's revision adds for a draft code PR, which it marks ready once finished (finish_carry_on); a
    spec or plan PR's revision, or one of a PR that's ready already, only answers."""
    p = next((x for x in read["state"]["prs"] if x["number"] == pr), None)
    return (", and marks the draft ready once it finishes with nothing left"
            if p and p["kind"] == "impl" and p.get("draft") else "")


def carried_on_finished(now, pr, head=None):
    """Whether code PR pr, which a revision carry-on started has just revised, is finished, so the draft is marked
    ready as carry-on would: (True, "") or (False, why). now is the item as the handler reads it, without the run
    asking. Nothing is marked ready that isn't (CD, 2026-12-15): the PR at head (the commit the revision left), no
    request kept (reply_state.py's kept), no newer reply of CD's waiting, no other run working on it, no halt, carry-on
    still offered, a head whose stop record says no work is left (done, or a timed-out revision's whose requests a
    later one answered), and nothing else carry-on would do first (a gate, a held segment, an unfinished execution)."""
    st = now["state"]
    p = next((x for x in st["prs"] if x["number"] == pr), None)
    if p is None or p["kind"] != "impl":
        return False, f"#{pr} isn't the issue's code PR"
    if not p.get("draft"):
        return False, f"#{pr} is ready already"
    if head and p.get("head") != head:
        return False, f"#{pr}'s head moved since the revision"
    if (st.get("kept") or {}).get(str(pr)):
        return False, f"requests a revision kept are still to answer on #{pr}"
    if now.get("pending"):
        return False, "newer replies of yours wait for the factory"
    if st.get("working"):
        return False, f"`{st['working'][0]['workflow']}` is working on it"
    halt_labels = [x for x in (st.get("halted"),) + tuple(p.get("labels") or ()) if x in reply_state.halt.HALTS]
    if halt_labels:
        return False, f"it's under `{halt_labels[0]}`"
    if "carry-on" not in built(now["row"], now["actions"]):
        return False, f"carry-on isn't something its state offers now ({now['row']})"
    at = (st.get("heads") or {}).get(str(pr))
    if at not in ("done", "revision"):
        return False, f"#{pr}'s head has no record that its work is done ({at})"
    case, _ = carry_on_case({**now, "target": pr})
    if case not in ("ready", "parked"):
        return False, f"carry-on would {case} #{pr} first"
    return True, ""


CARRY_ON_NOT_MINE = "the revision wasn't one CD's carry-on started"
# A PR marked ready before the carry-on: there's no draft to hand over, whatever the revision left.
READY_ALREADY = "the PR was marked ready before"


def finish_carry_on(gh, pr, claim, mark=False, head=None, run_id=None, result=None, merge_skipped="", gate=""):
    """CD's carry-on, finished (CD, 2026-12-16: carry on means finish it): when the revision the claim started (a
    carry-on's, `carry_on` naming this PR, still live on the ledger) leaves the PR with nothing left
    (carried_on_finished; and its result asks CD nothing and left no merge undone), mark the draft ready and say so;
    parking a finished PR for CD to mark ready is a step CD didn't ask for. (finished, why); mark=False only checks."""
    c = gh.comment_by_id(claim)
    data = markers.read(c, "replies", app_id()) if c else None
    if not isinstance(data, dict) or data.get("action") != "revise" or data.get("carry_on") != pr:
        return False, CARRY_ON_NOT_MINE
    now = gh.read_item(f"pr-{pr}", finished_run=run_id)
    if any(p["number"] == pr and not p.get("draft") for p in (now.get("state") or {}).get("prs") or []):
        return False, READY_ALREADY
    if not isinstance(result, dict) or result.get("status") != "done":
        return False, "the revision didn't finish done"
    if any(r.get("action") == "needs-your-call" for r in result.get("responses") or []):
        return False, "a response needs your call"
    if any(f.get("severity") in ("critical", "major") for f in result.get("findings") or []):
        return False, "the revision left a serious finding open"
    if merge_skipped:
        return False, "the default branch still needs merging in"
    if gate:
        return False, ("a production gate is still to pass" if gate != "unknown" else
                       "whether a production gate is left couldn't be read")
    if now.get("item") is None:
        return False, now.get("why", "not the factory's")
    own = next((k for k in now.get("claims") or [] if k.get("id") == claim), None)
    if own is None or own.get("released"):
        return False, "the carry-on's claim was handed back"
    done, why = carried_on_finished(now, pr, head)
    if done and gh.mergeable(pr) is not True:
        # GitHub's answer for the default branch now: a conflict, or one it hasn't worked out, is never ready.
        done, why = False, f"#{pr} doesn't merge cleanly with the default branch now (or GitHub hasn't said)"
    if done and mark:
        if "factory:review-capped" in now["state"].get("labels") or []:
            gh.unlabel(now["item"]["issue"], "factory:review-capped")
        # Posted by the revise run that finished the carry-on, so its footer names that workflow, not the reply handler.
        # Its stop record says this head is ready (a revision that answered without a commit records none of its
        # own), which factory-ci.yml reads: the draft is handed over ready once CI passes (CD, 2026-12-16).
        at = head or next((p.get("head") for p in now["state"]["prs"] if p["number"] == pr), "")
        record = markers.marker(unfinished_records.STOPPED, unfinished_records.stopped(
            pr, at, int(run_id or 0) or 1, "done", True))
        gh.comment(pr, record + "\n" + f"**Carried on:** the revision your carry-on started finished with nothing "
                       f"left, so the factory marks #{pr} ready for review once CI passes on it, or reports what failed."
                       + (f"\n\n<sub>factory revise · [run]({gh.run_url})</sub>" if gh.run_url else ""))
        gh.hand_over(pr)
    return done, why


def clear_escalated(gh, now):
    """CD's decision was claimed: factory:escalated comes off the item's PRs (R5), until a revision past the limit
    sets it again."""
    done = []
    for p in now["state"].get("prs") or []:
        if "factory:escalated" in (p.get("labels") or []):
            try:
                gh.unlabel(p["number"], "factory:escalated")
                done.append(p["number"])
            except Failed as e:
                # The decision is claimed already: a label left on is noise, never a reason to stop what it started.
                print(f"::warning::couldn't take factory:escalated off #{p['number']}: {e}", file=sys.stderr)
    return done


def act(gh, intake, answer="", action="", retry=False, run_id=None, only=None):
    """Act on what intake read, after reading it again. Returns what it did, for the log. only: the replies the
    classifier's action is for, as kind:id words. A mixed batch on a waiting issue (an answer to its question, beside an
    unrelated PR comment) never waits whole: the action claims those alone, and the rest stay pending. After a
    continue the restarted stage's drain reads them, once it has run; after an answer the handler reads them again now.
    Any other row acts on the whole batch, as its actions and target are the whole batch's; so does a selection that
    names a reply intake never read."""
    seen = {f"{r['kind']}:{r['id']}" for r in intake.get("pending") or []}
    named = set(only or ())
    # A leftover is read with the item as it waits: on the issue or one of its own PRs the issue still waits on its
    # question (the row a start's recheck reads), where one on a split PR would make that row the split PR's.
    split = {p["number"] for p in (intake.get("state") or {}).get("prs") or [] if p.get("kind") == "split"}
    on_split = any(r.get("on") in split for r in intake.get("pending") or []
                   if f"{r['kind']}:{r['id']}" not in named)
    use = named if named and named < seen and intake.get("row") == "needs-input" and not on_split else None
    leftover = seen - use if use else set()
    got = _act(gh, intake, answer, action, retry, run_id, use)
    if leftover:
        got = {**got, "left": sorted(leftover)}
        if got.get("did") in ANSWER_ONLY + ("refused",):
            # Nothing started, so no run's drain reads them: the handler does, now.
            try:
                gh.dispatch("factory-reply.yml", {"item": intake["item"]["key"], "source": "drain",
                                                  "cutoff": intake["cutoff"]})
            except Failed as e:
                # Never undoes what was done: the hourly sweep reads them otherwise.
                print(f"::warning::couldn't read the other replies again now: {e}", file=sys.stderr)
    return got


def waits_for_stage(now, seen, only):
    """What a partial continue leaves for the restarted stage's drain, said in its claim: nothing waits in silence."""
    if not only:
        return ""
    left = [r for r in now["pending"] if (r["kind"], r["id"]) in seen and f"{r['kind']}:{r['id']}" not in only]
    if not left:
        return ""
    where = sorted({r.get("on") for r in left if r.get("on") is not None})
    return (f" Your other {'reply' if len(left) == 1 else 'replies'} (on " + ", ".join(f"#{n}" for n in where)
            + ") isn't part of that answer: the factory reads it on its own once the stage has run.")


def _act(gh, intake, answer="", action="", retry=False, run_id=None, only=None):
    key, cutoff = intake["item"]["key"], intake["cutoff"]
    if intake.get("mode") == "release":
        # The item's stranded or failed claims, checked again live: each released once, then a fresh pass.
        now = gh.read(key, cap=cutoff)
        if now.get("item") is None:
            return {"did": "nothing", "why": now.get("why", "not the factory's")}
        open_ = {c["id"] for c in now["claims"] if not c["released"]}
        done = []
        for r in intake.get("releases", []):
            if r.get("claim") in open_ and r.get("why") in RELEASE_TEXT:
                post(gh, now["item"]["issue"] or int(key.removeprefix("pr-")), {"from": cutoff, "release": r["claim"]},
                     RELEASE_TEXT[r["why"]])
                done.append(r["claim"])
        if done:
            gh.dispatch("factory-reply.yml", {"item": key, "source": "drain", "cutoff": cutoff})
        return {"did": "released", "claims": done}
    if intake.get("mode") == "handoff":
        # A PR comment's reply is classified in a dispatched run, which reads the item again from intake's cutoff.
        gh.dispatch("factory-reply.yml", {"item": key, "source": "comment", "cutoff": cutoff})
        return {"did": "handoff"}
    # The cutoff intake settled holds: re-computed now, a factory comment posted since could make the reply history.
    now = gh.read(key, cap=cutoff)
    change = moved(intake, now)
    # Where continue leads can move with no label moving (factory:needs-repro): the classifier reads that once too,
    # whatever it picked (an answer that going on would start reproduction may be stale).
    if not change and continue_route(intake) != continue_route(now):
        change = ["where going on leads changed"]
    # A second move is acted on, but never a newer question: what was read answered the old one.
    if change and (not retry or newer_question(intake, now)):
        gh.dispatch("factory-reply.yml", {"item": key, "source": "drain", "retry": "true", "cutoff": cutoff})
        return {"did": "re-read", "why": change}
    if now.get("item") is None:
        return {"did": "nothing", "why": now.get("why", "not the factory's")}
    issue = now["item"]["issue"] or int(key.removeprefix("pr-"))
    # Only the replies intake read and the agent answered: a newer one is the next run's.
    seen = {(r["kind"], r["id"]) for r in intake["pending"]}
    replies = [r for r in now["pending"] if (r["kind"], r["id"]) in seen]
    if only:
        # The classifier's action is for these; the rest are read again on their own (act's drain).
        replies = [r for r in replies if f"{r['kind']}:{r['id']}" in only]
    if not replies:
        return {"did": "nothing", "why": "every reply was handled meanwhile"}
    base = {"from": cutoff, "run": run_id} if run_id else {"from": cutoff}
    # The answer goes on the thread CD wrote on last: the issue, or the PR.
    # The thread CD wrote on; a claim over replies on more than one goes on the issue, whose ledger is read as long as
    # the item is: a PR's is read only while it's open, and its claim would go with it.
    where = (replies[-1].get("on") if len({r.get("on") for r in replies}) == 1 else None) or issue
    if now["state"]["working"]:
        fresh = [r for r in replies if not r["deferred"]]
        if not fresh:
            return {"did": "nothing", "why": "already acknowledged"}
        # Nothing waits in silence (CD, 2026-12-15): which runs the reply waits for, linked, and what ends the wait.
        cid = post(gh, where, {**base, "deferred": ids(fresh)}, wait_notice.deferred(gh.repo, now["state"]["working"]))
        return {"did": "deferred", "comment": cid, "replies": ids(fresh)}
    if intake.get("mode") == "defer":
        # Intake only meant to acknowledge, and no agent read the replies: they wait for the next pass.
        return {"did": "nothing", "why": "the run it waited for ended; the replies wait for the next pass"}
    if intake.get("mode") == "shortcut":
        action, answer = shortcut_act(intake, now, replies)
        if action is None:
            # The picks don't stand as intake read them: read them again, with whatever came since and from intake's
            # cutoff, so the newest factory comment can't make them history; never claimed as they were. Each pass
            # reads what the last one saw, so they agree unless the item changes again.
            gh.dispatch("factory-reply.yml", {"item": key, "source": "drain", "cutoff": cutoff})
            return {"did": "re-read", "why": ["the picks changed since intake"]}
    allowed = built(now["row"], now["actions"])
    if action not in allowed:
        why = (f"Your reply asked for `{action}`, which the factory can't do from a reply in this state "
               f"({now['row']}). Nothing moved." if change == [] else
               f"Your reply asked for `{action}`, but {', '.join(change)} meanwhile, so nothing moved.")
        # A held step waits for every reply: with some still pending (a partial batch), it's settled by the last.
        owed = None if only else settle(now, "answer")
        cid = post(gh, where, {**base, "action": "answer", "replies": ids(replies), **({"owed": owed} if owed else {})},
                   why + still_waits(now))
        return {"did": "refused", "action": action, "comment": cid, "reran": rerun_owed(gh, now, owed)}
    if action in ANSWER_ONLY:
        # A bare "stop" settles nothing: the held step neither runs nor goes until CD halts or says more.
        owed = None if intake.get("mode") == "shortcut" or only else settle(now, action)
        cid = post(gh, where, {**base, "action": action, "replies": ids(replies), **({"owed": owed} if owed else {})},
                   answer.strip() + ("" if intake.get("mode") == "shortcut" else still_waits(now)))
        return {"did": action, "comment": cid, "reran": rerun_owed(gh, now, owed)}
    if action == "continue" and continue_route(intake) != continue_route(now):
        # A retry acts on a second move, but only to do what CD was read as asking for: continue starts something
        # else in each row (triage again, the stage the label names, a lift), so one that would now start something
        # else answers instead. Carry-on and revise check their own (classified, the target).
        then = effects(intake).get(action, "wasn't something it could do")
        # What changed, in words: the same words either side mean another stop, or the halt set again.
        route = continue_route(now)
        what = ", ".join(change) if change and change != ["where going on leads changed"] else \
            "the factory stopped again, with a newer question" if route and route[0] == "restart" else \
            "the halt was set again" if route and route[0] == "lift" else "where going on leads changed"
        # A step held for CD's reply stays held, as after carry-on's and revise's moved refusals: the issue moved under
        # it (a held plan may now need reproduction first), and CD's next reply, which this asks for, settles it.
        text = (question_note(gh, now, "done").replace("since your reply", "while it read your reply", 1)
                if action == "continue" and asks_another(now, continue_route(intake)) else
                f"Not done: when the factory read your reply, going on here {then}. Since then {what}, and going "
                f"on now {effects(now)[action]}, which your reply wasn't about: say so if you want it.")
        cid = post(gh, where, {**base, "action": "answer", "replies": ids(replies)}, text)
        return {"did": "refused", "action": action, "comment": cid}
    owed = settle(now, action)
    dropped = ("\n\nThe held " + ", ".join(f"`{o['workflow']}`" for o in now["state"].get("owed") or [])
               + " won't start: your reply asked for this instead.") if owed else ""
    if action == "revise":
        if intake.get("target") is not None and intake.get("target") != now["target"]:
            cid = post(gh, where, {**base, "action": "answer", "replies": ids(replies)},
                       f"Not revised: your reply was read as about #{intake['target']}, and the factory would now "
                       f"revise #{now['target']}. Say which PR to revise.")
            return {"did": "refused", "action": action, "comment": cid}
        pr = next((p for p in now["state"]["prs"] if p["number"] == now["target"]), None)
        if pr is None or pr["kind"] not in REVISE:
            raise Failed(f"act has no PR to revise for {now['row']}")
        requester = replies[-1].get("author") or ""
        cid = post(gh, where, {**base, "action": action, "replies": ids(replies), **({"owed": owed} if owed else {})},
                   (answer.strip() + "\n\n" if answer.strip() else "")
                   + f"**Revising** #{pr['number']}: the factory answers your reply in a revision." + dropped)
        # CD's decision is claimed: factory:escalated comes off the item's PRs (R5).
        clear_escalated(gh, now)
        try:
            gh.dispatch(REVISE[pr["kind"]], {"pr": pr["number"], "requester": requester, "claim": cid})
        except Failed as e:
            post(gh, where, {**base, "release": cid},
                 "That didn't start: the factory couldn't dispatch the revision, so your reply is still waiting. "
                 "It's read again on your next reply, or within the hour.")
            raise Failed(f"dispatching {REVISE[pr['kind']]}: {e}") from e
        return {"did": "revise", "comment": cid, "pr": pr["number"]}
    if action == "carry-on":
        return carry_on(gh, now, where, base, replies, answer, owed, dropped, intake.get("carry_on"))
    if action == "continue" and (now["row"] in RELEASES or now["row"] == "needs-input") \
            and {(r["kind"], r["id"]) for r in now["pending"]} != seen:
        # A stage starts with the claim's replies as CD's word: only on the batch intake read, so a reply that came or
        # went since (a correction, a PR closed) reads the batch again, claiming nothing, on a retry too.
        gh.dispatch("factory-reply.yml", {"item": key, "source": "drain", "cutoff": cutoff})
        return {"did": "re-read", "why": ["a reply came or went since intake"]}
    if action == "continue" and now["row"] in RELEASES:
        requester = replies[-1].get("author") or ""
        # What it starts, which the release run checks again when it starts (recheck): no work is done twice.
        cid = post(gh, where, {**base, "action": action, "replies": ids(replies), "route": list(continue_route(now)),
                               **({"owed": owed} if owed else {})},
                   (answer.strip() + "\n\n" if answer.strip() else "")
                   + "**Going on:** the factory starts the issue's next stage." + dropped)
        # CD's decision is claimed: factory:escalated comes off the item's PRs (R5).
        clear_escalated(gh, now)
        try:
            gh.dispatch("factory-release.yml", {"issue_number": issue, "requester": requester, "claim": cid})
        except Failed as e:
            post(gh, where, {**base, "release": cid},
                 "That didn't start: the factory couldn't dispatch it, so your reply is still waiting. It's read "
                 "again on your next reply, or within the hour.")
            raise Failed(f"dispatching factory-release.yml: {e}") from e
        return {"did": "continue", "comment": cid}
    if action == "continue" and now["row"] == "halted":
        # The listener ignores the App's label changes, so the lift is the handler's: the claim's action is lift,
        # which starts no run a sweep would wait for.
        label = now["state"]["halted"]
        cid = post(gh, where, {**base, "action": "lift", "replies": ids(replies), **({"owed": owed} if owed else {})},
                   (answer.strip() + "\n\n" if answer.strip() else "")
                   + f"**Lifting** `{label}`: the factory re-runs what it held and carries on what it left unfinished."
                   + dropped)
        # CD's decision is claimed: factory:escalated comes off the item's PRs (R5).
        clear_escalated(gh, now)
        try:
            gh.lift(issue)
        except Failed as e:
            # The sweep never checks a lift (it starts no run). Still halted: nothing changed, so the reply goes back
            # and the next pass lifts again. The label off already: what it held may be part started, so CD is told,
            # rather than the reply read again in a state it wasn't about.
            still = gh.halted(issue)
            if still:
                post(gh, where, {**base, "release": cid},
                     f"That didn't lift `{label}`: the factory couldn't take it off, so your reply is still waiting. It's "
                     "read again on your next reply, or within the hour.")
            else:
                # Off, or not known: the reply stays answered, never read again in a state it wasn't about.
                state = "is off" if still is False else "may be off"
                gh.comment(where, f"`{label}` {state}, but the factory couldn't finish lifting it ({str(e)[:200]}): "
                                  "what it held may not have started again. Check this issue's labels and held runs, and "
                                  "re-run any that didn't." + footer(gh.run_url))
            raise Reported(f"lifting {label}: {e}") from e
        return {"did": "lift", "comment": cid}
    if action == "continue" and now["row"] in CONFLICTED:
        pr = now["target"]
        kind = next((p["kind"] for p in now["state"]["prs"] if p["number"] == pr), None)
        if kind not in REVISE:
            raise Failed(f"act has no PR to resolve for {now['row']}")
        requester = replies[-1].get("author") or ""
        # A revision that stopped in its resolution kept CD's requests: going on is that revision again, which merges
        # first and takes them with this reply. Otherwise the resolve again.
        revising = bool((now["state"].get("kept") or {}).get(str(pr)))
        blocked_merge = (now["state"].get("conflicted") or {}).get(str(pr), {}).get("why") == "dependency"
        # The ledger's action is what the claim starts: a revision's (it takes these replies, so no other revision
        # does), though CD said to go on.
        # Its route (resolve or revise, the PR, its head) says it's the PR's: it answers no question of the issue's.
        cid = post(gh, where, {**base, "action": "revise" if revising else action, "replies": ids(replies),
                               "route": list(continue_route(now)), **({"owed": owed} if owed else {})},
                   (answer.strip() + "\n\n" if answer.strip() else "")
                   + (f"**Revising** #{pr}: the factory answers the requests its last revision kept, with this reply"
                      + (", without merging the default branch: that merge is yours (it leaves a dependency file in "
                         "conflict)." if blocked_merge else ", merging the default branch in first.")
                      if revising else
                      f"**Resolving** #{pr} again: the factory merges the default branch in and resolves the conflicts.")
                   + dropped)
        # CD's decision is claimed: factory:escalated comes off the item's PRs (R5).
        clear_escalated(gh, now)
        try:
            # The claim is the run's title word (claim-<id>), which the sweep finds it by; the resolve's gate holds it
            # if a hold has come up since.
            gh.dispatch(REVISE[kind], {"pr": pr, "requester": requester, "claim": cid,
                                       **({} if revising else {"resolve": "true"})})
        except Failed as e:
            post(gh, where, {**base, "release": cid},
                 "That didn't start: the factory couldn't dispatch the resolve, so your reply is still waiting. It's "
                 "read again on your next reply, or within the hour.")
            raise Failed(f"dispatching {REVISE[kind]}: {e}") from e
        return {"did": "continue", "comment": cid, "pr": pr}
    if action == "continue" and now["row"] == "needs-input":
        # The restarted stage reads the claim's replies as CD's answer, on the issue or a PR (factory-resume passes the
        # claim; agent_job.sh issue-context reads it).
        requester = replies[-1].get("author") or ""
        # What it restarts, which the resume run checks again when it starts (recheck): no work is done twice.
        cid = post(gh, where, {**base, "action": action, "replies": ids(replies), "route": list(continue_route(now)),
                               **({"owed": owed} if owed else {})},
                   (answer.strip() + "\n\n" if answer.strip() else "")
                   + f"**Continuing:** the factory restarts the stage that asked (`{now['state']['stage']}`)."
                   + waits_for_stage(now, seen, only) + dropped)
        # CD's decision is claimed: factory:escalated comes off the item's PRs (R5).
        clear_escalated(gh, now)
        try:
            gh.dispatch("factory-resume.yml", {"issue_number": issue, "claim": cid, "requester": requester})
        except Failed as e:
            post(gh, where, {**base, "release": cid},
                 "That didn't start: the factory couldn't dispatch its restart, so your reply is still waiting. "
                 "It's read again on your next reply, or within the hour.")
            raise Failed(f"dispatching factory-resume.yml: {e}") from e
        return {"did": "continue", "comment": cid}
    raise Failed(f"act has no route for {action} on {now['row']}")


# The stage each start label's continue starts, by its workflow: what a release run's recheck looks for runs of.
START_WORKFLOW = {"triage": "factory-triage.yml", "implementation": "factory-implement.yml",
                  "planning": "factory-plan.yml", "reproduction": "factory-implement.yml"}
# The runs that carry out a continue: they never count as the item's work when one checks what it would start.
STARTERS = ("factory-release.yml", "factory-resume.yml")
# How long GitHub lets a run be re-run: a re-run of any run created in it counts as a start (started_since).
RERUN_DAYS = 30


class Starting(reply_state.GitHub):
    """reply_state's reads, without the release and resume runs: a start that waited in a queue reads the item as the
    claim did, whatever other starts are queued beside it."""

    def runs(self):
        return [r for r in super().runs() if (r.get("path") or "").rsplit("/", 1)[-1] not in STARTERS]


def route_workflow(route, registry=None):
    """The workflow a continue's route starts: a start label's stage, or the stage a question's marker names."""
    if not route:
        return None
    if route[0] == "start":
        return START_WORKFLOW.get(route[1])
    if route[0] == "restart":
        found = [wf for wf, e in (registry or stages.load())["workflows"].items() if route[1] in e.get("markers", {})]
        return found[0] if found else None
    return None


def recheck(gh, issue, claim, run_id, hand_back=True):
    """No work is done twice (CD, 2026-12-15): a release or resume run, which may have waited in a queue, checks again
    what the claim's continue starts. (go, note): go is False, with the note for the issue, when where going on leads
    moved since the claim (the label moved on, a newer question), when a run of that stage for the issue started since
    the claim (a newer run, CD's own start, a re-run), or when a stage run of the issue is working, which hands the
    claim back (its note is empty: the hand-back said it). A claim from
    before routes were recorded is checked by its runs only. With go, the note is what was checked: the workflow to
    start (" reproduce=true" for reproduction) and, for a restart, a second line with its question's comment ID, which
    the resume compares with the marker it restarts from."""
    c = gh.comment_by_id(claim)
    data = markers.read(c, "replies", app_id()) if c else None
    if not isinstance(data, dict) or data.get("action") != "continue":
        return False, "Not started: the factory couldn't read the reply's claim, so it started nothing twice."
    now = gh.read_for_start(str(issue), run_id)
    if now.get("item") is None:
        return False, "Not started: this isn't the factory's issue any more."
    # The claim this run acts for, live on this issue's ledger: one released since (its run failed, the reply went
    # back) or another item's starts nothing.
    own = next((k for k in now.get("claims") or [] if k.get("id") == claim), None)
    if own is None or own.get("released"):
        return False, "Not started: the reply this was for was handed back (or isn't this issue's), so nothing ran twice."
    # A stage run of the issue that's queued or running (one that started between the claim's read and its post is
    # older than the claim, so the runs since miss it): what it does decides what going on starts. As act defers a
    # reply while a run works, the claim is handed back (released, as the App): its replies are pending again, and
    # the run's drain hands them to the handler when it ends, so CD never says it twice. The note is that post's.
    working = now["state"].get("working") or []
    if working and not hand_back:
        # A resume that finds the issue no longer waiting: whatever moved it on started that run, which reads CD's
        # answer in the issue's thread. Handing the reply back could act on it twice.
        run = working[0]
        return False, (f"Not restarted: this issue isn't waiting on its question any more, and the factory's "
                       f"`{run['workflow']}` run on it is working ([run]({gh.run_link(run['run'])})), which reads your "
                       "answer in the issue's thread, so nothing ran twice.")
    if working:
        run = working[0]
        post(gh, issue, {**({"from": data["from"]} if data.get("from") else {}), "release": claim},
             f"Not started yet: your reply waits for the factory's `{run['workflow']}` run on this ([run]"
             f"({gh.run_link(run['run'])})), and the factory acts on it once that run ends, so nothing runs twice.")
        return False, ""
    live = continue_route(now)
    route = data.get("route")
    if now["state"].get("halted") and isinstance(route, list):
        # Under a halt set since the claim, the stage's own start holds what this starts, and the lift re-runs it. The
        # halt isn't a move, but what going on would start beneath it still has to be what the claim was for.
        live = unhalted_route(now, route[0])
    if isinstance(route, list) and (live is None or list(live) != route):
        return False, moved_note(gh, now, route)
    workflow = route_workflow(route if isinstance(route, list) else (list(live) if live else None))
    if workflow is None:
        # A claim from before routes, in a state where going on starts nothing: there's nothing for it to start.
        return False, f"Not started: going on starts nothing in this issue's state now ({now['row']}), so nothing ran."
    started = gh.started_since(workflow, issue, c["created_at"], run_id)
    if started:
        return False, (f"Not started again: `{workflow}` already started for this issue since your reply "
                       f"([run]({gh.run_link(started)})), so it isn't run twice.")
    # What was checked, so the start dispatches exactly it.
    target = route if isinstance(route, list) else list(live)
    checked = workflow + (" reproduce=true" if target[:2] == ["start", "reproduction"] else "")
    if target[0] == "restart":
        checked += "\n" + (str(target[2]) if len(target) > 2 and target[2] else "")
    return True, checked


def route_words(route):
    """What a continue's route was for, in words."""
    if route[0] == "start":
        return "triage it again" if route[1] == "triage" else f"start {route[1]}"
    if route[0] == "restart":
        return f"answer the factory's question and restart {route[1]}"
    return "go on"


def asks_another(now, route=None):
    """Whether the issue waits on a question other than the one route restarts (None: any question waiting)."""
    st = now["state"]
    if st.get("label") != "factory:needs-input" or not st.get("stage_comment"):
        return False
    return not (route and route[0] == "restart" and len(route) > 2 and route[2] == st["stage_comment"])


def question_note(gh, now, verb="started"):
    """What a reply that waited finds instead: a newer question, named with its options, which CD's answer to the one
    before isn't taken for (CD never says a thing twice, unless nothing else can work: a newer question is CD's)."""
    st, asked = now["state"], now.get("asked") or {}
    cid = asked.get("comment") or st.get("stage_comment")
    link = f" ([here](https://github.com/{gh.repo}/issues/{now['item']['issue']}#issuecomment-{cid}))" if cid else ""
    lines = [f"Not {verb}: the factory asked a newer question since your reply{link}, and your reply was to what came "
             "before it, so it isn't taken as this one's answer. Waiting on you now:"]
    for i, q in enumerate(asked.get("questions") or [], 1):
        opts = "; ".join(f"`{o['code']}` {questions.words(o.get('label'))}" for o in q.get("options") or [])
        lines.append(f"{i}. {questions.words(q.get('ask'))}" + (f" ({opts})" if opts else ""))
    if len(lines) == 1:
        lines[0] = lines[0].replace(" Waiting on you now:", " It waits for your answer there.")
    return "\n".join(lines)


def moved_note(gh, now, route):
    """Why a start that waited starts nothing, the issue having moved on since the reply (recheck): a newer question,
    named; or where going on leads now, which CD's reply wasn't about, so it's CD's to say (the one case nothing else
    can work); or nothing to go on to."""
    if asks_another(now, route):
        return question_note(gh, now, "restarted" if route[0] == "restart" else "started")
    st = now["state"]
    where = f"`{st['label']}`" if st.get("label") else "no factory label"
    then = effects(now).get("continue")
    if then:
        return (f"Not started: your reply was to {route_words(route)}, and this issue has moved on since (it's at "
                f"{where} now). Going on now {then}, which your reply wasn't about, so the factory doesn't start it on "
                "your reply: say so if you want it.")
    return (f"Not started: your reply was to {route_words(route)}, and this issue has moved on since (it's at {where} "
            "now), where going on starts nothing, so nothing ran.")


def unhalted_route(now, kind):
    """What going on would start from the issue's labels and question, as continue_route says it, with the halt left
    out: a restart of the question waiting, or the start of the label's stage."""
    st = now["state"]
    if kind == "restart":
        return ("restart", st.get("stage"), st.get("stage_comment")) if st.get("label") == "factory:needs-input" \
            else None
    if kind == "start":
        stage = "triage" if st.get("label") == "factory:wait" else label_stage(st)
        return ("start", stage) if stage else None
    return None


NOTICE_TEXT = ("The factory couldn't read your reply yet. It stays waiting, and the next reply or run reads it again; "
               "the run linked below says what failed.")


def notice(gh, key, wanted, cap=None, field="noticed", text=NOTICE_TEXT):
    """Say once that these replies couldn't be read yet: they stay pending. Returns the comment's ID, or None when a
    notice of this kind (field) already listed them all. Reads only the App's comments, so a failed permission check
    can't stop it."""
    number = int(key.removeprefix("pr-"))
    rg = reply_state.GitHub(gh.repo)
    app = app_id()
    comments = sorted((c for c in rg.comments(number) if reply_state.is_app(c["user"], app)),
                      key=lambda c: (c["created_at"], c["id"]))
    noticed = set()
    for c in comments:
        for data in reply_state.marker_payloads(c, "replies"):
            if data.get("v") == 1 and field in data:
                noticed |= {(k, i) for k, v in reply_state.id_lists(data[field]).items() for i in v}
    fresh = [w for w in wanted if w not in noticed]
    if not fresh:
        return None
    book = reply_state.ledger(comments)
    cutoff = reply_state.history_cutoff(book, comments, cap)
    listed = {kind: sorted(i for k, i in fresh if k == kind) for kind in reply_state.KINDS}
    return post(gh, number, {"from": cutoff, field: {k: v for k, v in listed.items() if v}}, text)


def main(argv):
    repo = os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY") or ""
    gh = GitHub(repo, os.environ.get("RUN_URL", ""), os.environ.get("DEFAULT_BRANCH") or "main")
    try:
        if argv[:1] == ["intake"] and len(argv) >= 3:
            opts, rest = argv[3:], {}
            while opts:
                if opts[0] == "--handoff":
                    rest["handoff"], opts = True, opts[1:]
                elif opts[0] == "--releases" and len(opts) > 1:
                    rest["releases"], opts = json.loads(pathlib.Path(opts[1]).read_text()), opts[2:]
                elif opts[0] == "--diff" and len(opts) > 2 and opts[2].isdigit():
                    rest["diff"] = read_diff(opts[1])
                    rest["diff_of"], opts = int(opts[2]), opts[3:]
                else:
                    print(__doc__.split("\n\n")[1], file=sys.stderr)
                    return 2
            how, words = intake(json.loads(pathlib.Path(argv[1]).read_text()), argv[2], **rest)
            print(how)
            print(" ".join(words))
            return 0
        if argv[:1] == ["act"] and len(argv) in (2, 3) and "/" in repo:
            # Not named intake: that would make intake() above a local here, unbound in the intake branch.
            read = json.loads(pathlib.Path(argv[1]).read_text())
            answer = pathlib.Path(argv[2]).read_text() if len(argv) == 3 else ""
            run_id = int(os.environ["RUN_ID"]) if os.environ.get("RUN_ID", "").isdigit() else None
            only = [w for w in os.environ.get("REPLIES", "").split(",") if re.fullmatch(r"(comment|review|inline):[1-9][0-9]*", w)]
            print(json.dumps(act(gh, read, answer, os.environ.get("ACTION", ""),
                                 os.environ.get("RETRY") == "true", run_id, only)))
            return 0
        if argv[:1] == ["owe"] and len(argv) in (5, 7) and "/" in repo and argv[1].isdigit() and argv[3].isdigit() \
                and argv[4].isdigit() and re.fullmatch(r"factory-[a-z-]+\.yml", argv[2]) \
                and (len(argv) == 5 or (argv[5] == "--from" and re.fullmatch(TIME, argv[6]))):
            cutoff = argv[6] if len(argv) == 7 else None
            print(json.dumps({"owed": owe(gh, int(argv[1]), argv[2], int(argv[3]), int(argv[4]), cutoff)}))
            return 0
        if argv[:1] == ["owe"] and len(argv) in (8, 10) and "/" in repo and argv[1].isdigit() and argv[3].isdigit() \
                and argv[4].isdigit() and re.fullmatch(r"factory-[a-z-]+\.yml", argv[2]) and argv[5] == "--gate" \
                and re.fullmatch(r"G[1-9][0-9]?", argv[6]) \
                and (len(argv) == 8 or (argv[8] == "--from" and re.fullmatch(TIME, argv[9]))):
            print(json.dumps({"owed": owe(gh, int(argv[1]), argv[2], int(argv[3]), int(argv[4]),
                                          argv[9] if len(argv) == 10 else None, gate=argv[6],
                                          said=pathlib.Path(argv[7]).read_text().strip())}))
            return 0
        if argv[:1] == ["finish-carry-on"] and len(argv) >= 3 and "/" in repo and argv[1].isdigit() \
                and re.fullmatch(r"[1-9][0-9]*", argv[2]):
            opts, mark, head, result = argv[3:], False, None, None
            while opts:
                if opts[0] == "--mark":
                    mark, opts = True, opts[1:]
                elif opts[0] == "--head" and len(opts) > 1 and re.fullmatch(r"[0-9a-f]{40}", opts[1]):
                    head, opts = opts[1], opts[2:]
                elif opts[0] == "--result" and len(opts) > 1:
                    result, opts = json.loads(pathlib.Path(opts[1]).read_text()), opts[2:]
                else:
                    print(__doc__.split("\n\n")[1], file=sys.stderr)
                    return 2
            if mark and (head is None or result is None):
                print("--mark needs --head and --result: the revision's head and its result", file=sys.stderr)
                return 2
            run_id = int(os.environ["RUN_ID"]) if os.environ.get("RUN_ID", "").isdigit() else None
            gate = os.environ.get("NEXT_GATE", "") or ("unknown" if os.environ.get("GATES_UNKNOWN") == "yes" else "")
            done, why = finish_carry_on(gh, int(argv[1]), int(argv[2]), mark=mark, head=head, run_id=run_id,
                                        result=result, merge_skipped=os.environ.get("MERGE_SKIPPED", ""), gate=gate)
            # Neither is said on the PR: the revision's own comment says what it left.
            if not done and why in (CARRY_ON_NOT_MINE, READY_ALREADY):
                print("not a carry-on" if why == CARRY_ON_NOT_MINE else "ready already")
                print(why)
                return 0
            print("finished" if done else "not finished")
            print(why)
            return 0
        if argv[:1] == ["recheck"] and len(argv) in (3, 4) and "/" in repo and argv[1].isdigit() \
                and re.fullmatch(r"[1-9][0-9]*", argv[2]) and argv[3:] in ([], ["--no-hand-back"]):
            run_id = int(os.environ["RUN_ID"]) if os.environ.get("RUN_ID", "").isdigit() else None
            go, note = recheck(gh, int(argv[1]), int(argv[2]), run_id, hand_back=argv[3:] == [])
            print("go" if go else "skip")
            print(note)
            return 0
        if argv[:1] == ["notice"] and len(argv) >= 3 and "/" in repo \
                and re.fullmatch(r"(pr-)?[1-9][0-9]*", argv[1]) \
                and all(re.fullmatch(r"(comment|review|inline):[1-9][0-9]*", w) for w in argv[2:]):
            wanted = [(w.split(":")[0], int(w.split(":")[1])) for w in argv[2:]]
            print(json.dumps({"notice": notice(gh, argv[1], wanted, os.environ.get("CAP") or None)}))
            return 0
    except (Failed, reply_state.Failed) as e:
        print(f"::error::reply_act.py {argv[0]}: {e}", file=sys.stderr)
        return 1 if isinstance(e, Reported) or "dispatching" in str(e) else 2
    except (KeyError, ValueError, OSError) as e:
        print(f"::error::reply_act.py {argv[0]}: {e}", file=sys.stderr)
        return 2
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
