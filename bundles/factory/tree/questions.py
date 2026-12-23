#!/usr/bin/env python3
"""The questions a stage asks CD, with lettered options (z-sdlc's design for v4.0.0, Part 2): checked, posted in words
and as a factory-questions marker, and CD's picks read back.

A stage that stops for CD (triage's state, every other stage's status, needs-input) returns 1 to 3 questions, each
{found, ask, why, options}, with 0 options (CD answers in words) or 2 to 4, each {label, consequence, recommended}.
At most one option is recommended, and it comes first. The writer posts them on the issue in words, each option with
its code (the question's number and the option's letter: 1a, 1b, 2a), and the same data as the comment's marker,
on the line after the stage marker (triage's decision record comes between them):

  <!-- factory-questions: {"v":1,"stage":"plan","questions":[{"id":"q1","found":"...","ask":"...?","options":
       [{"code":"1a","label":"...","consequence":"...","recommended":true}]}]} -->

A question's why, and an option's recommended, are left out when empty or false. Every string is agent text: the
marker has it with escape()'s neutralizing (no markers, mentions or issue links) and no invisible or bidi characters,
which the words have too. CD answers with a code, and may add words: a reply line that starts with one or more codes
picks them (1a, "1a, 2b", "1a. <its label>"), and so does a line that is only a letter, or a letter and `.`, `:` or `)`,
when there's one question. Words on the line and the lines after it are CD's own, with the pick. A quoted line (`>`)
never picks.

The question CD answers is the one the factory is waiting on: the newest of the App's comments on the issue that opens
with a stage marker, when it carries a readable questions marker. Replies are read against it only when they're
newer. A question from before this (no marker), a stop with no questions (rescope, a lost session), or a marker left
out for size has none: its replies are read as words, as before.

Usage: python3 -I questions.py check <stage> <result.json | ->
         the result's questions against what its schema can't say (above), and nothing credential-like in them.
         stage: triage, plan or implement. Exit 1, saying why.
       python3 -I questions.py render <stage> <result.json> <lead.md> <out.md> [--head <file>] [--notes <file>]
                                       [--run-url <url>]
         a stop's comment: the head's marker lines (the stage marker first), the questions marker, the lead, the
         questions, the line saying how to reply, the discovery notes (plan), and with --run-url the footer. Without
         it the writer adds the knowledge record and the footer, and the comment leaves the footer's room
         (knowledge_record.FOOTER_ROOM). Past markers.MAX_POST it cuts the notes, then leaves the marker out. stage: triage, plan, implement or execute (the marker's
         stage). The lead, head and notes are the writer's, cleaned already. Exit 1 on a result check refuses, or a
         comment too long even then.
       python3 -I questions.py context [--claimed <claimed.json>] < comments.json
         {"questions", "answers"} for a stage's issue context: the question the factory is waiting on (its comment,
         time, stage and questions; null when none), and CD's picks of its options since, as {reply, question,
         option, label, text}. comments: the issue's REST comments, each with user (its id) and cd (people.py
         annotate). --claimed: the replies of the reply handler's claim that restarted the stage (reply_state.py
         claimed), from the issue or a PR: the picks come from them alone, and the context carries them as claimed.
Tested in CI by tests/test_questions.py.
"""

import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import implement_guard as guard  # noqa: E402
import knowledge_record  # noqa: E402
import markers  # noqa: E402
import settings as factory_settings  # noqa: E402

NAME = "questions"
LETTERS = "abcd"
MAX_QUESTIONS = 3
MAX_OPTIONS = len(LETTERS)
# Control characters but newline and tab, and the invisible and bidi ones (reproduce_report.py's set).
INVISIBLE = re.compile("[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")
# What a stage's reply restarts, without options and with them; and the workflow its footer names.
REPLY = {"triage": ("to restart triage", "restarts triage"), "plan": ("to continue planning", "continues planning"),
         "implement": ("to restart implement", "restarts implement"),
         "execute": ("to restart implement", "restarts implement")}
FOOTER = {"triage": "triage", "plan": "plan", "implement": "implement", "execute": "implement"}
# A stop's dropdown, by what its notes are: a plan run's for its restart, or triage's evidence (its schema's field).
NOTES = "<details><summary>Discovery notes</summary>\n\n{}\n\n</details>"
EVIDENCE = "<details><summary>Details: what triage found, and why</summary>\n\n{}\n\n</details>"
NOTES_CUT = "_Cut here to fit GitHub's limit for a comment._"
# A code at a line's start: a question's number and an option's letter, then the end of the line, a space or
# punctuation. Codes may follow one another (1a, 2b). A bare letter picks only when there's one question.
# A dotted name (`1a.csv`, `b.csv`) isn't a pick.
CODE = re.compile(r"([1-9])([a-z])(?![0-9a-z_])(?!\.\w)", re.I)
SEPARATOR = re.compile(r"[\s,;]*")
BARE = re.compile(r"([a-z])(?:\s*$|[.:)](?=\s|$))", re.I)
# What comes between a code (or the label the app repeats after it) and CD's words: a mark on the code, then space.
# CD's own punctuation stays: `1a: -5`, `1a .env stays`.
DELIMITER = re.compile(r"[.:),;]?\s*")
# A fence: what's inside is an example, never a pick.
FENCE = re.compile(r"\s*(```|~~~)")
# A markdown list item in what was found, and its text.
LIST_ITEM = re.compile(r"\s*(?:[-*+]|[0-9]{1,3}[.)])\s+(.*)")


class Refused(Exception):
    pass


# ---- checking

def check(stage, result):
    """The rules the schema can't state. stage: triage reads the result's state, every other stage its status.
    Raises Refused."""
    asks = result.get("questions")
    if not isinstance(asks, list):
        raise Refused("questions isn't a list")
    stops = result.get("state" if stage == "triage" else "status") == "needs-input"
    if stops and not 1 <= len(asks) <= MAX_QUESTIONS:
        raise Refused(f"a needs-input stop asks 1 to {MAX_QUESTIONS} questions, not {len(asks)}")
    if not stops and asks:
        raise Refused("only a needs-input stop asks questions")
    for i, q in enumerate(asks, 1):
        if not isinstance(q, dict) or not isinstance(q.get("ask"), str) or not words(q["ask"]):
            raise Refused(f"question {i} asks nothing")
        options = q.get("options")
        if not isinstance(options, list) or len(options) == 1 or len(options) > MAX_OPTIONS:
            raise Refused(f"question {i} has {len(options) if isinstance(options, list) else 'no list of'} options: "
                          f"none, or 2 to {MAX_OPTIONS}")
        for j, o in enumerate(options):
            if not isinstance(o, dict) or not isinstance(o.get("label"), str) or not words(o["label"]):
                raise Refused(f"option {i}{LETTERS[j]} has no label")
            if o.get("recommended") is True and j > 0:
                raise Refused(f"option {i}{LETTERS[j]} is recommended: only a question's first option may be")
    # As written, and as posted: dropping invisible characters or folding whitespace mustn't join a credential back
    # together.
    for t in guard.strings(asks):
        shown = INVISIBLE.sub("", t)
        if any(guard.TOKEN.search(form) for form in (t, shown, " ".join(shown.split()))):
            raise Refused("the questions contain a credential-like string")


# ---- writing

def text(value, one_line=True):
    """Agent text as the marker carries it: escape()'s neutralizing, no invisible characters, and one line unless it's
    a finding (which keeps its markdown)."""
    value = guard.escape(INVISIBLE.sub("", value or ""))
    return " ".join(value.split()) if one_line else value.strip()


def words(value):
    """Agent text as one line of literal markdown in the comment (implement_guard.literal), invisible characters
    dropped first."""
    return guard.literal(INVISIBLE.sub("", value or ""))


def finding(value):
    """What was found, in the comment: each line literal (words()), a list item under the writer's own bullet, blank
    lines kept. Only the options make option rows, and nothing found is counted as a question."""
    out = []
    for line in INVISIBLE.sub("", value or "").strip().split("\n"):
        item = LIST_ITEM.match(line)
        if item:
            out.append("- " + words(item.group(1)))
        elif line.strip() or (out and out[-1]):
            out.append(words(line))
    return "\n".join(out).strip()


def payload(stage, asks):
    """The marker's data for the questions a result asks."""
    out = []
    for i, q in enumerate(asks, 1):
        item = {"id": f"q{i}", "found": text(q.get("found"), one_line=False), "ask": text(q["ask"])}
        if text(q.get("why")):
            item["why"] = text(q.get("why"))
        item["options"] = []
        for j, o in enumerate(q.get("options") or []):
            option = {"code": f"{i}{LETTERS[j]}", "label": text(o["label"]), "consequence": text(o.get("consequence"))}
            if o.get("recommended") is True:
                option["recommended"] = True
            item["options"].append(option)
        out.append(item)
    return {"v": 1, "stage": stage, "questions": out}


def section(stage, asks):
    """The questions in words, with each option's code, and how to reply."""
    lines = ["### Questions", ""]
    first = None
    for i, q in enumerate(asks, 1):
        lines.append(f"**{i}. {words(q['ask'])}**")
        # A finding of several lines (a check-in's list) is its own paragraph; a short one shares the line with why.
        found, why = finding(q.get("found")), words(q.get("why"))
        if "\n" in found:
            lines += ["", found] + (["", why] if why else [])
        elif found or why:
            lines.append(f"{found} {why}".strip())
        options = q.get("options") or []
        if options:
            lines.append("")
        for j, o in enumerate(options):
            code = f"{i}{LETTERS[j]}"
            first = first or code
            mark = " (recommended)" if o.get("recommended") is True else ""
            consequence = words(o.get("consequence"))
            lines.append(f"- **{code}. {words(o['label'])}**{mark}" + (f": {consequence}" if consequence else ""))
        lines.append("")
    plain, picked = REPLY[stage]
    if first:
        lines.append(f"_Reply on this issue with an option's code, like `{first}`, and add anything you want, or just "
                     f"write your answer. Your reply {picked}._")
    else:
        lines.append(f"_Reply on this issue {plain}._")
    return "\n".join(lines)


def comment(stage, asks, lead, head=(), notes="", run_url=None, line=None, cut=False):
    """The whole stop comment, with the marker line when given (or the line saying it was left out), and the footer
    when there's a run URL."""
    top = list(head) + ([line] if line else [])
    out = ("\n".join(top) + "\n" if top else "") + lead.rstrip("\n") + "\n\n" + section(stage, asks) + "\n"
    if notes.strip() or cut:
        out += "\n" + (EVIDENCE if stage == "triage" else NOTES).format(notes.rstrip("\n") + ("\n\n" + NOTES_CUT if cut else "")) + "\n"
    if line is None:
        out += "\n" + markers.LEFT_OUT + "\n"
    return out + (f"\n<sub>factory {FOOTER[stage]} · [run]({run_url})</sub>\n" if run_url is not None else "")


def shorten(value, size):
    """value cut to at most size bytes of UTF-8, at a line's end when one is near."""
    data = value.encode()[:max(size, 0)].decode(errors="ignore")
    end = data.rfind("\n")
    return data[:end] if end > len(data) // 2 else data


def render(stage, result, lead, head=(), notes="", run_url=None):
    """The stop comment, within markers.MAX_POST (less the footer's room, when the writer adds the footer itself): the
    notes cut first, then the marker left out. Raises Refused."""
    check(stage, result)
    asks = result["questions"]
    if not asks:
        raise Refused("nothing to ask: only a needs-input stop's comment carries questions")
    line = markers.marker(NAME, payload(stage, asks))
    cap = markers.MAX_POST - (0 if run_url is not None else knowledge_record.FOOTER_ROOM)
    for marker_line in (line, None):
        body = comment(stage, asks, lead, head, notes, run_url, marker_line)
        if len(body.encode()) <= cap:
            return body
        if notes:
            room = cap - len(comment(stage, asks, lead, head, "", run_url, marker_line, cut=True).encode())
            if room > 0:
                body = comment(stage, asks, lead, head, shorten(notes, room), run_url, marker_line, cut=True)
                if len(body.encode()) <= cap:
                    return body
    raise Refused(f"the comment would be {len(body.encode())} bytes even without its marker (cap {cap})")


# ---- reading

def readable(data):
    """A marker's questions when they're the shape this writes, else None: a reader falls back to the words."""
    asks = data.get("questions") if isinstance(data, dict) else None
    if not isinstance(asks, list) or not asks:
        return None
    for q in asks:
        if not isinstance(q, dict) or not isinstance(q.get("id"), str) or not isinstance(q.get("options"), list):
            return None
        for o in q["options"]:
            if not isinstance(o, dict) or not isinstance(o.get("code"), str) or not isinstance(o.get("label"), str):
                return None
    return asks


def asked(comments, app_id):
    """The question the factory is waiting on, from the issue's comments: {comment, created_at, stage, questions} for
    the newest App comment that opens with a stage marker, when it carries a readable questions marker; else None."""
    newest = None
    for c in sorted(comments, key=lambda c: (c.get("created_at") or "", c.get("id") or 0)):
        if (c.get("user") or {}).get("id") != app_id:
            continue
        lead = markers.leading(c.get("body"))
        if lead and lead[0][0] == "stage" and lead[0][1]:
            newest = c
    if newest is None:
        return None
    data = markers.read(newest, NAME, app_id)
    asks = readable(data)
    if asks is None:
        return None
    return {"comment": newest.get("id"), "created_at": newest.get("created_at"),
            "stage": data.get("stage") if isinstance(data.get("stage"), str) else None, "questions": asks}


def codes_at(line, options, single):
    """The codes a line starts with and the rest of it, or ([], None) when it starts with none. options: code to label;
    single: the one question's number, when there's one."""
    s = line.lstrip()
    if s.startswith(">"):
        return [], None
    got, pos, end = [], 0, 0
    while True:
        m = CODE.match(s, pos)
        if not m or (m.group(1) + m.group(2).lower()) not in options:
            break
        got.append(m.group(1) + m.group(2).lower())
        end = m.end()
        pos = SEPARATOR.match(s, end).end()
    if not got and single:
        m = BARE.match(s)
        if m and single + m.group(1).lower() in options:
            got, end = [single + m.group(1).lower()], m.end()
    if not got:
        return [], None
    tail = s[end:]
    # The label the app repeats after a code, exactly as it posts it (`1a. <label>`), ending the line or followed by a
    # mark: "CSV-ish" isn't "CSV", and in `1a: no new dependencies` or `1a. No new dependencies` the words are CD's.
    echo = ". " + options[got[-1]]
    if tail.startswith(echo) and (len(tail) == len(echo) or tail[len(echo)] in ":,;)" or not tail[len(echo):].strip()):
        tail = tail[len(echo):]
    return got, tail[DELIMITER.match(tail).end():]


def picks(body, asks):
    """CD's picks in a reply: ([{question, option, label, text}], the words before the first pick). text is the rest
    of the pick's line and the lines up to the next pick."""
    options = {o["code"]: o["label"] for q in asks for o in q["options"]}
    by_code = {o["code"]: q["id"] for q in asks for o in q["options"]}
    single = "1" if len(asks) == 1 else None
    out, before, fenced = [], [], False
    for line in (body or "").splitlines():
        if FENCE.match(line):
            fenced = not fenced
        got, rest = ([], None) if fenced or FENCE.match(line) else codes_at(line, options, single)
        if got:
            out += [{"question": by_code[c], "option": c, "label": options[c], "text": ""} for c in got]
            out[-1]["text"] = rest
        elif out:
            out[-1]["text"] += "\n" + line
        else:
            before.append(line)
    for p in out:
        p["text"] = p["text"].strip()
    return out, "\n".join(before).strip()


def unmarked(body):
    """A comment's text without its questions marker, which the reply handler's classifier gets as its own field: in
    the thread its evidence is cut short, and the marker would push the words out."""
    lines = (body or "").split("\n")
    lead = len(markers.leading(body))
    return "\n".join(line for i, line in enumerate(lines)
                     if not (i < lead and line.strip().startswith(f"<!-- factory-{NAME}:")))


def newer(reply, question):
    """Whether a comment came after the question: by time, then by ID, since GitHub's times are to the second. A
    review or an inline comment (another ID space) in the question's own second can't be told apart: never after it."""
    if reply.get("kind", "comment") != "comment":
        return (reply.get("created_at") or "") > (question.get("created_at") or "")
    return ((reply.get("created_at") or "", reply.get("id") or 0)
            > (question.get("created_at") or "", question.get("comment") or 0))


def answers(question, replies):
    """CD's picks of the waiting question's options, from the replies newer than it (each a comment with id,
    created_at, body and cd), oldest first."""
    if question is None:
        return []
    out = []
    # The reply handler's order (reply_state.py): time, then kind, then ID.
    kinds = ("comment", "review", "inline")
    for r in sorted(replies, key=lambda r: (r.get("created_at") or "", kinds.index(r.get("kind", "comment"))
                                            if r.get("kind", "comment") in kinds else 0, r.get("id") or 0)):
        if r.get("cd") is True and newer(r, question):
            out += [{"reply": r.get("id"), **p} for p in picks(r.get("body"), question["questions"])[0]]
    return out


def context(comments, app_id, handoff=None):
    """What a stage's issue context adds: the waiting question and CD's picks since. handoff: what the reply handler's
    ledger says of CD's answers (reply_state.py claimed): the replies of the continue that answered the question
    (accepted), on the issue or a PR, are its picks alone, so a question CD asked back ("what about 1b?") that the
    handler answered is never read as a pick; with no such continue, CD's picks since the question, as before. The
    context carries the claim that restarted this run (claimed), and CD's other answers on a PR (earlier)."""
    question = asked(comments, app_id)
    if handoff is None:
        return {"questions": question, "answers": answers(question, comments)}
    if isinstance(handoff, list):
        handoff = {"claimed": handoff, "accepted": handoff}
    accepted = handoff.get("accepted")
    # An empty accepted is the ledger's word that nothing answered it (the issue left it behind): no picks, and none
    # read from the thread. Only None (no ledger to say) reads the thread's replies, as before the reply handler.
    picks = answers(question, [{**r, "cd": True} for r in accepted]) if accepted is not None else answers(question, comments)
    return {"questions": question, "answers": picks,
            **{k: handoff[k] for k in ("claimed", "accepted_unread", "earlier", "earlier_unread") if handoff.get(k)}}


def main(argv):
    try:
        if argv[:1] == ["check"] and len(argv) == 3 and argv[1] in ("triage", "plan", "implement"):
            raw = sys.stdin.read() if argv[2] == "-" else pathlib.Path(argv[2]).read_text()
            check(argv[1], json.loads(raw))
            return 0
        if argv[:1] == ["render"] and len(argv) >= 5 and argv[1] in REPLY and len(argv) % 2 == 1:
            opts = dict(zip(argv[5::2], argv[6::2]))
            if not set(opts) <= {"--head", "--notes", "--run-url"}:
                raise ValueError(f"unknown option in {sorted(opts)}")
            result = json.loads(pathlib.Path(argv[2]).read_text())
            head = pathlib.Path(opts["--head"]).read_text().splitlines() if "--head" in opts else []
            notes = pathlib.Path(opts["--notes"]).read_text() if "--notes" in opts else ""
            body = render(argv[1], result, pathlib.Path(argv[3]).read_text(), head, notes.strip(),
                          opts.get("--run-url"))
            pathlib.Path(argv[4]).write_text(body)
            return 0
        if argv[:1] == ["context"] and (len(argv) == 1 or (len(argv) == 3 and argv[1] == "--claimed")):
            comments = json.load(sys.stdin)
            if not isinstance(comments, list):
                raise ValueError("the comments aren't a JSON array")
            claimed = json.loads(pathlib.Path(argv[2]).read_text()) if len(argv) == 3 else None
            if claimed is not None and not (isinstance(claimed, dict) and "accepted" in claimed):
                raise ValueError("the claimed replies aren't reply_state.py claimed's output")
            print(json.dumps(context(comments, int(factory_settings.load()["app"]["user_id"]), claimed)))
            return 0
    except (Refused, ValueError, KeyError, TypeError, AttributeError, OSError) as e:
        print(f"::error::questions.py {argv[0]}: {e}")
        return 1
    print(__doc__[__doc__.index("Usage:"):__doc__.index("Tested in CI")].rstrip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
