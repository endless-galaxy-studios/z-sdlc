"""What CD reads when the factory asks to touch production: a gate's request, its result, and a release PR.

Each stands on its own (process/writing-for-cd.md § Approval Requests): CD opens it from a notification, without
having read the plan, so it says what the work is for, what approving does and what CD has to do, in the shape of a PR
description. Paths, commits and digests come last, in a dropdown. The words come from what CD already approved: the
plan's Approval Brief (the problem, what changes for users) and the gate's own section, or, for a finished
deliverable's release, the merged PR's brief.

Display only, and never in a gate's way. gates.py builds and checks every request and result, and writes a plain
version of each; a workflow puts this one in its place, and keeps the plain one when this can't be built (exit 1, with
the reason). It lives outside gates.py on purpose: the production broker hashes that file (gates.ops_digest), so a
change of wording there would have every production host refuse gates until its setup runs again.

Usage: python3 -I approval_text.py <command> ... (each command's --help)
  request          a gate's request, for its PR comment and its run's page
  result           a gate's result comment, from gates.py's own
  gate-done        the issue's one line when a gate is done
  gate-title       a gate's title, for a line that names it
  release-gate-pr  a release gate's release PR: title and description
  release-pr       a finished deliverable's release PR: title and description
  release-joined   the comment on an open release PR another deliverable joins
"""

import argparse
import base64
import json
import pathlib
import re
import sys

# python3 -I leaves this directory off the path.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import gates  # noqa: E402
import implement_guard as guard  # noqa: E402
import markers  # noqa: E402
import settings  # noqa: E402

# A gate section's fields (process/production-gates.md § The Gate Section), each starting a line. A plan may put words
# between the label and its colon (`**Runbook** (CD, on the host):`).
FIELDS = ("After", "What you're approving", "Why here", "Release", "Preconditions", "Runbook", "Report back", "Rollback")
FIELD = re.compile(r"^\*\*(" + "|".join(re.escape(f).replace("'", "['’]") for f in FIELDS) + r")(?::\*\*|\*\*)\s*(.*)$")
CHANGES = re.compile(r"\*\*Changes production:\*\*\s*(\S.*)$")
ITEM = re.compile(r"^###\s+(?:(Phase|Step)\s+([0-9]+[a-z]?)|Gate\s+(G[1-9][0-9]?))\s*:\s*(.+?)\s*$")
SECTION = re.compile(r"^#{1,3}\s")
HEADING = re.compile(r"^## (.+?)\s*$")
FENCE = re.compile(r"^\s*(?:```|~~~)")
# A conventional commit's prefix, which a PR title starts with: `feat[D12](api): `.
PREFIX = re.compile(r"^[a-z]+(?:\[[^\]]*\])?(?:\([^)]*\))?!?:\s*")
MERGE_SUBJECT = re.compile(r"^Merge pull request #([0-9]+) from ")
SQUASH_SUBJECT = re.compile(r"^(.*\S)\s+\(#([0-9]+)\)$")
MAX_LISTED = 50
# A plan's field longer than this (in words) is shortened where CD reads it, or folded when CD needs all of it: an older
# plan's gate can run to thousands. The whole field is always one click away.
SHORT_FIELD, LONG_FIELD = 80, 250
MAX_TITLE = 200


class Unreadable(Exception):
    """The text can't be built from what the plan or the PR says: the caller keeps the plain one."""


# ---------------------------------------------------------------- text from the plan

def lines_outside(text):
    """(line, whether it's inside a code fence or is one) for each line."""
    fenced = False
    for line in text.split("\n"):
        if FENCE.match(line):
            yield line, True
            fenced = not fenced
        else:
            yield line, fenced


def safe(text):
    """Markdown from an approved document, published as it is: guard.escape()'s neutralizing of markers, mentions and
    refs outside code, and nothing but the invisible characters and markers touched inside it, so a command CD copies
    is the command the plan gives (`ssh me@host`, `#1`). A credential-like string is refused, as a document PR's is."""
    if guard.TOKEN.search(text):
        raise Unreadable("the text holds a credential-like string")
    out, fences = [], 0
    for line, code in lines_outside(guard.INVISIBLE.sub("", text)):
        fences += bool(FENCE.match(line))
        if code:
            out.append(line.replace("<!--", "<\u200b!--"))
            continue
        done, pos = [], 0
        for m in guard.CODE_SPAN.finditer(line):
            done += [guard.escape(line[pos:m.start()]), m.group(0).replace("<!--", "<\u200b!--")]
            pos = m.end()
        out.append("".join(done + [guard.escape(line[pos:])]))
    if fences % 2:
        out.append("```")  # an unclosed fence would swallow everything after it
    return "\n".join(out).strip("\n")


def brief(plan_text):
    """The plan's Approval Brief as {heading: text}, in CD's own approved words; {} when it has none that reads."""
    try:
        text = guard.approval_brief(plan_text)
    except guard.Refused:
        return {}
    out, name = {}, None
    for line, code in lines_outside(text):
        m = None if code else HEADING.match(line)
        if m:
            name = m.group(1)
            out[name] = []
        elif name:
            out[name].append(line)
    return {k: "\n".join(v).strip("\n") for k, v in out.items() if "\n".join(v).strip()}


def gate_fields(plan_text, gate_id):
    """A gate section's fields as the plan writes them, {label: text}, with `Changes production` from its line. Reads
    past a `#` comment inside a code fence, and leaves the gate-ops block out."""
    inside, name, out, ops, asides = False, None, {}, False, []
    for line, code in lines_outside(plan_text):
        if gates.FENCE_OPEN.match(line):
            ops = True
        if ops:
            ops = not gates.FENCE_CLOSE.match(line)
            continue
        if not code and SECTION.match(line):
            m = gates.GATE_HEAD.match(line)
            inside, name = bool(m and m.group(1) == gate_id), None
            continue
        if not inside:
            continue
        m = None if code else FIELD.match(line)
        if m:
            name = m.group(1).replace("’", "'")
            rest = m.group(2)
            # `**Runbook** (CD, on the host):` keeps who and where, without the brackets.
            aside = re.fullmatch(r"\((.*)\):?", rest)
            out[name] = [aside.group(1)[:1].upper() + aside.group(1)[1:] + ("" if ":" in rest[:-1] else ":")] if aside else [rest]
            asides += [name] if aside else []
            changes = CHANGES.search(line)
            if changes:
                out["Changes production"] = [changes.group(1)]
        elif not code and (changes := CHANGES.match(line)):
            out["Changes production"], name = [changes.group(1)], "Changes production"
        elif name:
            out[name].append(line)
    for name in asides:
        if len(out[name]) > 1 and out[name][1].strip():
            out[name].insert(1, "")
    return {k: "\n".join(v).strip("\n") for k, v in out.items() if "\n".join(v).strip()}


def items(plan_text):
    """The plan's phases and gates in order: [(kind, id, title)], kind `phase` or `gate`."""
    out = []
    for line, code in lines_outside(plan_text):
        m = None if code else ITEM.match(line)
        if m:
            out.append(("gate", m.group(3), m.group(4)) if m.group(3) else ("phase", m.group(2), m.group(4)))
    return out


def after(plan_text, gate_id):
    """What the factory does once the gate is done, as a clause: the next item, in the plan's words."""
    order = items(plan_text)
    at = next((i for i, item in enumerate(order) if item[:2] == ("gate", gate_id)), None)
    if at is None or at + 1 >= len(order):
        return "the factory finishes the work on the PR"
    kind, ident, title = order[at + 1]
    if kind == "gate" and gates.gate(plan_text, ident)["release"]:
        return f"the factory opens the release PR for {step(plan_text, ident).lower()}, **{guard.literal(title)}**, for you to merge"
    if kind == "gate":
        return f"the factory asks you to approve {step(plan_text, ident).lower()}, **{guard.literal(title)}**, separately"
    return f"the factory carries on with the next phase, **{guard.literal(title)}**"


def step(plan_text, gate_id):
    """`Step 2 of 3`: the gate's place among the plan's gates, which is what CD approves one by one. A gate is always
    called a step of its PR where CD reads it: its title alone reads as the PR's own name (CD, 2026-12-22)."""
    ids = [g["id"] for g in gates.parse_gates(plan_text)]
    return f"Step {ids.index(gate_id) + 1} of {len(ids)}"


def in_short(text):
    """(a field's opening, whether that's all of it): whole when it's short, else its first sentences, never cut inside
    a code span or a fence."""
    if len(text.split()) <= SHORT_FIELD:
        return safe(text), True
    opening = ""
    for sentence in re.split(r"(?<=[.!?])\s+", text.split("\n\n")[0].split("```")[0]):
        longer = f"{opening} {sentence}".strip()
        if opening and len(longer.split()) > SHORT_FIELD:
            break
        opening = longer
    if opening.count("`") % 2 or len(opening.split()) > 2 * SHORT_FIELD:
        opening = ""
    return f"{safe(opening)} (In full below.)".strip(), False


def folded(summary, text):
    """A field CD needs whole: as it is, or in its own dropdown when it's long."""
    shown = safe(text)
    if len(text.split()) <= LONG_FIELD:
        return [shown, ""]
    return [f"<details><summary>{summary} ({len(text.split())} words)</summary>", "", shown, "", "</details>", ""]


# ---------------------------------------------------------------- pieces

def plain_title(title):
    """A PR's title without its conventional-commit prefix, for a sentence."""
    text = PREFIX.sub("", " ".join((title or "").split()))
    return text[:1].upper() + text[1:] if text else "this deliverable"


def section(heading, text):
    return [f"## {heading}", "", text, ""] if text else []


def one_level_down(lines):
    """Sections for a comment, whose title is its `##`: a PR's title is its own, so there they stay `##`."""
    return [re.sub(r"^## ", "### ", line) for line in lines]


def pr_link(repo, number):
    return f"[#{number}](https://github.com/{repo}/pull/{number})"


def first_sentence(text):
    """An operation's summary up to its first sentence: the catalog's may run to a paragraph."""
    m = re.match(r"(.+?[.!?])(?:\s|$)", " ".join(text.split()))
    return (m.group(1) if m else " ".join(text.split())).rstrip(".")


def step_line(step, catalog):
    """An operation in words first, then its name and values."""
    op = catalog["operations"][step["op"]]
    values = "".join(f", `{k}` = `{v}`" for k, v in step["with"].items())
    does = "changes production" if op["kind"] == "change" else "reads only"
    return f"{guard.literal(first_sentence(op['summary']))}. (`{step['op']}`, {does}{values})"


def production_environment():
    return settings.lookup(settings.load(), "environments.production")


def plan_link(request, base):
    return f"[the plan](https://github.com/{request['repo']}/blob/{base}/{request['plan']})"


def why_it_exists(plan_text):
    """The problem and what changes for users, as the plan's approved brief says them."""
    told = brief(plan_text)
    heading = guard.publish_user_changes_heading()
    lines = section("The problem", safe(told.get("The problem", "")))
    return lines + section(heading, safe(told.get(heading) or told.get(guard.USER_CHANGES_HEADING) or ""))


# ---------------------------------------------------------------- a gate's request

# Who does the step, then what approving does.
LEADS = {
    "cd": ("done by you", "Approving only records that you've done it. Nothing runs in production."),
    "ops": ("run by the production runner", "Approving starts it: the runner does what's listed below, in order."),
    "release": ("a check of the release you merged",
                "That release is already live. Approving checks that production really serves it."),
}


def request_text(request, run_url, catalog, plan_text, pr):
    """A gate's request: the comment on its PR, and its run's page. Leads with the marker gates.py's readers use."""
    gate_id, kind = request["gate"], request["kind"]
    fields = gate_fields(plan_text, gate_id)
    here, base = pr_link(request["repo"], request["pr"]), pr["base"]["ref"]
    shown = {k: request[k] for k in ("gate", "attempt", "kind", "digest")}
    who, does = LEADS[kind]
    again = f" This is request {request['attempt']} for this step." if request["attempt"] > 1 else ""
    top = [gates.marker(gates.REQUEST, {"request": shown, "run_url": run_url}).rstrip("\n"), "",
           f"## Production approval for {here}: {guard.literal(plain_title(pr.get('title')))}", "",
           f"**{step(plan_text, gate_id)}, {who}: {guard.literal(request['title'])}.** {does}{again}", ""]
    lines = why_it_exists(plan_text) + approving(request, catalog, fields) + risk(request, fields)

    lines += ["## What you need to do", ""]
    if fields.get("Preconditions"):
        lines += ["**First, check that this is true:**", ""] + folded("What must be true first", fields["Preconditions"])
    if kind == "cd":
        lines += ["**Then do this:**", ""] + (folded("What to do", fields["Runbook"]) if fields.get("Runbook") else
                                              [f"The plan gives no steps for it: see {plan_link(request, base)}.", ""])
        if fields.get("Report back"):
            lines += [f"**Post these in a comment on {here},** since later work uses them:", ""]
            lines += folded("What to post", fields["Report back"])
    lines += [f"**Then approve or reject:** [the gate run]({run_url}) → **Review deployments** → "
              f"`{production_environment()}`.", "",
              f"- **Once it's done,** {after(plan_text, gate_id)}.",
              f"- **If you reject it,** nothing runs, and a comment on {here} says how to try again, change the code or "
              "stop.", ""]
    record = ["<details><summary>Commit, plan and digest</summary>", "",
              f"- **Gate:** {gate_id}, request {request['attempt']}",
              f"- **Code:** `{request['head']}`",
              f"- **Plan:** {plan_link(request, base)}, `{request['plan']}` (blob `{request['plan_blob'][:12]}`)",
              f"- **Digest:** `{request['digest'][:16]}`. The production runner checks all of this again for itself, "
              "and refuses if the plan, the PR or an earlier result has changed since."]
    for name in ("Changes production", "Why here"):
        if fields.get(name) and not in_short(fields[name])[1]:
            record += ["", f"**{name}, in full:**", "", safe(fields[name]), ""]
    if kind != "cd":
        record += [f"- **`{s['op']}`, in full:** {guard.literal(catalog['operations'][s['op']]['summary'])}"
                   for s in request["steps"] + request["rollback"]]
        for name, title in (("Runbook", "The plan's runbook"), ("Report back", "What comes back")):
            if fields.get(name):
                record += ["", f"**{title}:**", "", safe(fields[name])]
    return sized("\n".join(top + one_level_down(lines) + record + ["", "</details>", "",
                                                                   "<sub>factory gate request</sub>"]) + "\n")


def approving(request, catalog, fields):
    """What CD's approval of this gate does, in the plan's words when it gives them, then exactly what runs."""
    kind = request["kind"]
    lines = ["## What you're approving", ""]
    if fields.get("What you're approving"):
        lines += [safe(fields["What you're approving"]), ""]
    if kind == "cd":
        lines += [f"Your word that this is done: **{guard.literal(request['title'])}**. Nothing else happens in "
                  "production when you approve.", ""]
    elif kind == "release":
        rel = request["release"]
        lines += [f"A check that production serves the release {pr_link(request['repo'], rel['pr'])} put on "
                  f"`{rel['branch']}`" + (", then:" if request["steps"] else "."), ""]
    if request["steps"]:
        lines += [f"{i}. {step_line(s, catalog)}" for i, s in enumerate(request["steps"], 1)] + [""]
    return lines + ([f"**Why now:** {in_short(fields['Why here'])[0]}", ""] if fields.get("Why here") else [])


def risk(request, fields):
    kind = request["kind"]
    lines = ["## Risk", ""]
    if fields.get("Changes production"):
        lines += [f"- **Changes production:** {in_short(fields['Changes production'])[0]}"]
    if kind == "ops":
        names = ", ".join(f"`{s['op']}`" for s in request["rollback"])
        lines += [f"- **If something fails,** the runner undoes what it reached by itself, with {names}." if names else
                  "- **If something fails,** the runner stops there and nothing is rolled back."]
    elif kind == "release":
        lines += ["- **If the check fails,** nothing rolls back by itself, since the release is live. Roll back through "
                  f"the host, then with a revert PR into `{request['release']['branch']}`."]
    if fields.get("Rollback"):
        # Never cut: what it leaves out would be found out while something is broken.
        undo = folded("How to undo it", fields["Rollback"])
        lines += [f"- **Undo:** {undo[0]}"] if len(undo) == 2 else [""] + undo
    return lines + [""] if len(lines) > 2 else []


def sized(text):
    if len(text.encode()) > markers.MAX_POST:
        raise Unreadable(f"the text is longer than a comment may be ({len(text.encode())} bytes)")
    return text


# ---------------------------------------------------------------- a gate's result

OUTCOMES = {"done": "is done", "failed": "failed", "rolled-back": "failed and was rolled back",
            "refused": "was refused, so nothing ran", "timed-out": "timed out", "rejected": "was rejected by you",
            "error": "sent back no result"}


def result_text(plain, request, plan_text, pr):
    """gates.py's own result comment, named in words: what the gate was, how it ended, and what comes next. Its
    marker, reasons, step table and advice stay as gates.py wrote them."""
    parsed = gates.parse_marker(plain)
    if not parsed or parsed[0] != gates.RESULT:
        raise Unreadable("not a gate's result")
    status = (parsed[1] if parsed[1].get("unsigned") else parsed[1]["receipt"])["status"]
    lines = plain.split("\n")
    at = next((i for i, line in enumerate(lines) if line.startswith("### Gate ")), None)
    if at is None:
        raise Unreadable("the result has no heading")
    head = [f"### Production result for {pr_link(request['repo'], request['pr'])}: "
            f"{guard.literal(plain_title(pr.get('title')))}", "",
            f"**{step(plan_text, request['gate'])} {OUTCOMES.get(status, guard.literal(status))}: "
            f"{guard.literal(request['title'])}.** (Gate {request['gate']}, request {request['attempt']}.)"]
    rest = [f"**Next:** {after(plan_text, request['gate'])}." if line == "Execution continues on this PR." else line
            for line in lines[at + 1:]]
    return sized("\n".join(lines[:at] + head + rest))


def gate_done(request, plan_text):
    return (f"**{step(plan_text, request['gate'])} in production is done on #{request['pr']}:** "
            f"{guard.literal(request['title'])}. Now {after(plan_text, request['gate'])}.")


# ---------------------------------------------------------------- release PRs

def release_title(words, tag):
    room = MAX_TITLE - len(tag)
    words = " ".join(guard.INVISIBLE.sub("", words).split())
    return "Release: " + (words if len(words) <= room else words[:room - 1].rstrip() + "…") + f" ({tag})"


def commits_word(n):
    return f"{n} commit{'' if n == 1 else 's'}"


def listed(lines, more="see this PR's commits"):
    return lines[:MAX_LISTED] + ([f"- and {len(lines) - MAX_LISTED} more: {more}"] if len(lines) > MAX_LISTED else [])


def release_gate_pr(*, repo, pr, plan_text, gate_id, head, branch, own, others, total, complete, run_url):
    """A release gate's release PR, (title, description): merging it deploys the work so far."""
    g = gates.gate(plan_text, gate_id)
    fields, number, default = gate_fields(plan_text, gate_id), pr["number"], pr["base"]["ref"]
    here = pr_link(repo, number)
    lines = ["**Merging this deploys to production.**", "",
             f"It releases part of {here}, **{guard.literal(plain_title(pr.get('title')))}**. This is "
             f"{step(plan_text, gate_id).lower()} in production: {guard.literal(g['title'])}.", ""]
    lines += why_it_exists(plan_text)
    lines += ["## What you're approving", ""]
    if fields.get("What you're approving"):
        lines += [safe(fields["What you're approving"]), ""]
    lines += [f"Deploying {commits_word(total)} now: {len(own)} from #{number}"
              + (f", and {len(others)} already on `{default}` that production doesn't have yet (below)" if others else "")
              + f". Every host serving production deploys `{branch}` by itself.", "",
              f"**Why now:** {safe(g['release'])}", ""]
    if others:
        lines += ["## What else goes live", "", f"These are on `{default}` already, from other work:", ""]
        lines += listed([gates.commit_line(c) for c in others]) + [""]
    if not complete:
        lines += ["GitHub listed only some of the commits, so these lists are partial: see this PR's commits.", ""]
    lines += ["## Risk", ""]
    if fields.get("Changes production"):
        lines += [f"- **Changes production:** {safe(fields['Changes production'])}"]
    lines += ["- **If it goes wrong,** nothing rolls back by itself: the release is live from the merge.",
              f"- **Undo:** {safe(fields['Rollback'])}" if fields.get("Rollback") else
              f"- **Undo:** roll back through the host, then with a revert PR into `{branch}`.", "",
              "## What you need to do", ""]
    if fields.get("Preconditions"):
        lines += ["**First, check that this is true:**", "", safe(fields["Preconditions"]), ""]
    lines += ["1. Merge this PR. That is the deploy.",
              "2. Approve the gate run the factory then asks for: it checks that production serves this release. Once "
              f"it does, {after(plan_text, gate_id)}. If no run follows, add `factory:gate-retry` to {here}.", "",
              f"<details><summary>#{number}'s own commits ({len(own)}), and what this PR is pinned to</summary>", ""]
    lines += listed([gates.commit_line(c) for c in own])
    lines += ["", f"This PR's branch is pinned at `{head[:12]}`: nothing can move it, so what you review is what "
                  f"deploys (gate {gate_id}).", "", "</details>", "",
              f"<sub>factory release gate · [run]({run_url})</sub>"]
    return release_title(plain_title(pr.get("title")), f"#{number}, {step(plan_text, gate_id).lower()}"), sized("\n".join(lines) + "\n")


def landed(compare, skip):
    """What reached the default branch in a compare, one line per change: its first-parent commits, newest first, each a
    merged PR by its title where the message says so. `skip`: commits that are the release's own deliverable's.
    Returns (lines, whether GitHub listed every commit)."""
    commits = {c["sha"]: c for c in compare.get("commits") or []}
    out, at = [], (compare.get("commits") or [{}])[-1].get("sha")
    while at in commits:
        c = commits.pop(at)
        parents = c.get("parents") or []
        at = parents[0]["sha"] if parents else None
        if c["sha"] in skip:
            continue
        message = ((c.get("commit") or {}).get("message") or "").split("\n")
        body = next((line.strip() for line in message[1:] if line.strip()), "")
        if (m := MERGE_SUBJECT.match(message[0])) and body:
            out.append(f"- #{m.group(1)}: {guard.literal(plain_title(body))}")
        elif m := SQUASH_SUBJECT.match(message[0]):
            out.append(f"- #{m.group(2)}: {guard.literal(plain_title(m.group(1)))}")
        else:
            out.append(gates.commit_line(c))
    return out, len(compare.get("commits") or []) >= compare.get("total_commits", 0)


def merged_brief(pr):
    """The merged PR's own brief, from its machine-readable copy (implement_guard.py's factory-brief), and the risk the
    PR states ({tier, by}: the review rules can rate it higher); None when the PR carries none that reads."""
    data = markers.find(pr.get("body"), "brief", anywhere=True)
    told = (data or {}).get("brief")
    if not isinstance(told, dict):
        return None
    return told, data.get("risk") or {}


def told_in_words(pr):
    """(what the change is, its sections) from the merged PR's brief: the problem, what changes for users, and the
    risk with how to undo it. ("", []) without one: the PR's link has it all."""
    found = merged_brief(pr)
    if not found:
        return "", []
    told, raised = found
    try:
        gaps = [v for v in told["verification"] if v["state"] != "verified"]
        risk = told["risk"]
        rated = f"**{guard.literal(risk['tier']).capitalize()}**"
        if raised.get("tier") and raised.get("by") and raised["tier"] != risk["tier"]:
            # As the PR's own Risk line says it (implement_guard.py).
            rated = (f"**{guard.literal(raised['tier']).capitalize()}** by the project's review rules "
                     f"({guard.literal(', '.join(raised['by']))}); the agent rated it {rated}")
        changes = "\n".join(guard.cards(told["user_changes"])) or "Nothing visible."
        lines = section("The problem", guard.literal(told["problem"]))
        lines += section(guard.publish_user_changes_heading(), changes)
        lines += ["## Risk", "", f"{rated}: {guard.literal(risk['why'])}", ""]
        lines += guard.bullets(risk["items"]) + [f"- **Undo:** {guard.literal(risk['undo'])}", ""]
        if gaps:
            lines += ["## What wasn't verified", ""]
            lines += [line for line in guard.verification_lines(gaps)[2:]] + [""]
        return guard.literal(told["summary"]), lines
    except (KeyError, TypeError, AttributeError, IndexError):
        return "", []


def release_pr(*, repo, pr, own, compare, branch, run_url):
    """A finished deliverable's release PR, (title, description): the default branch into the release branch."""
    number, default = pr["number"], pr["base"]["ref"]
    here, title = pr_link(repo, number), plain_title(pr.get("title"))
    summary, sections = told_in_words(pr)
    total = compare.get("total_commits", len(compare.get("commits") or []))
    others, complete = landed(compare, set(own) | {pr.get("merge_commit_sha")})
    lines = ["**Merging this deploys to production.**", "", f"It releases {here}, **{guard.literal(title)}**. {summary}".rstrip(), ""]
    if not sections:
        lines += [f"What it changes, its risk and how it was verified are in {here}.", ""]
    # The risk comes after what's being approved, as in a PR description.
    cut = next((i for i, line in enumerate(sections) if line == "## Risk"), len(sections))
    lines += sections[:cut]
    lines += ["## What you're approving", "",
              f"Deploying everything on `{default}` that production doesn't have yet: {commits_word(total)}, "
              f"#{number} among them" + (" and other work with it (below)" if others else "") + ". Every host serving "
              f"production deploys `{branch}` by itself.", ""]
    if others:
        lines += ["## What else goes live", ""] + listed(others) + [""]
        if not complete:
            lines += ["GitHub listed only some of the commits, so this list is partial: see this PR's commits.", ""]
    lines += sections[cut:]
    lines += ["## What you need to do", "",
              "1. Merge this PR. That is the deploy.",
              "2. Check production once the hosts finish: the factory doesn't check it after this kind of release.", "",
              f"Anything merged into `{default}` before you merge this joins the release.", "",
              f"<sub>factory release · [run]({run_url})</sub>"]
    return release_title(title, f"#{number}"), sized("\n".join(lines) + "\n")


def release_joined(*, repo, pr, run_url):
    """The comment on an open release PR when another finished deliverable joins it."""
    here = pr_link(repo, pr["number"])
    summary, sections = told_in_words(pr)
    lines = [f"**This release now carries {here} too: {guard.literal(plain_title(pr.get('title')))}.** {summary}".rstrip(), ""]
    lines += one_level_down(sections)
    lines += [f"Merging this PR deploys it with the rest. <sub>factory release · [run]({run_url})</sub>"]
    return sized("\n".join(lines) + "\n")


# ---------------------------------------------------------------- CLI for the workflows

def read_json(path):
    return json.loads(pathlib.Path(path).read_text())


def read_plan(path):
    """The plan's text, from its contents-API record."""
    return base64.b64decode(read_json(path)["content"]).decode()


def cli(argv):
    p = argparse.ArgumentParser(prog="approval_text.py")
    sub = p.add_subparsers(dest="cmd", required=True)

    def command(name, *needs, **optional):
        s = sub.add_parser(name)
        for need in needs:
            s.add_argument(f"--{need}", required=True)
        for opt, default in optional.items():
            s.add_argument(f"--{opt.replace('_', '-')}", default=default)
    command("request", "request", "pr-json", "plan-meta", "factory-dir", "run-url", "out")
    command("result", "request", "pr-json", "plan-meta", "result", "out")
    command("gate-done", "request", "plan-meta")
    command("gate-title", "plan-meta", "gate")
    command("release-gate-pr", "repo", "pr-json", "plan-meta", "gate", "release-branch", "compare-release",
            "compare-default", "run-url", "out", "title-out")
    command("release-pr", "repo", "pr-json", "commits", "compare", "release-branch", "run-url", "out", "title-out")
    command("release-joined", "repo", "pr-json", "run-url", "out")
    a = p.parse_args(argv)
    out = lambda path, text: pathlib.Path(path).write_text(text)  # noqa: E731

    if a.cmd == "request":
        catalog = gates.load_catalog((pathlib.Path(a.factory_dir) / "production" / "ops.json").read_text())
        out(a.out, request_text(read_json(a.request), a.run_url, catalog, read_plan(a.plan_meta), read_json(a.pr_json)))
    elif a.cmd == "result":
        out(a.out, result_text(pathlib.Path(a.result).read_text(), read_json(a.request), read_plan(a.plan_meta),
                               read_json(a.pr_json)))
    elif a.cmd == "gate-done":
        print(gate_done(read_json(a.request), read_plan(a.plan_meta)))
    elif a.cmd == "gate-title":
        print(guard.literal(gates.gate(read_plan(a.plan_meta), a.gate)["title"]))
    elif a.cmd == "release-gate-pr":
        pr = read_json(a.pr_json)
        own, others, total, complete = gates.release_commits(read_json(a.compare_release), read_json(a.compare_default))
        title, body = release_gate_pr(repo=a.repo, pr=pr, plan_text=read_plan(a.plan_meta), gate_id=a.gate,
                                      head=pr["head"]["sha"], branch=a.release_branch, own=own, others=others,
                                      total=total, complete=complete, run_url=a.run_url)
        out(a.out, body)
        out(a.title_out, title + "\n")
    elif a.cmd == "release-pr":
        title, body = release_pr(repo=a.repo, pr=read_json(a.pr_json), own=pathlib.Path(a.commits).read_text().split(),
                                 compare=read_json(a.compare), branch=a.release_branch, run_url=a.run_url)
        out(a.out, body)
        out(a.title_out, title + "\n")
    elif a.cmd == "release-joined":
        out(a.out, release_joined(repo=a.repo, pr=read_json(a.pr_json), run_url=a.run_url))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(cli(sys.argv[1:]))
    except (Unreadable, gates.Invalid, guard.Refused, OSError, ValueError, KeyError, TypeError, AttributeError,
            IndexError) as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
