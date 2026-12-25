"""File a merged execute PR's checked follow-ups as issues, then start triage on each (factory-follow-ups.yml).

Usage: python3 -I follow_ups.py   (inputs in the environment: REPO, PR, CHECKLIST_B64, DEFAULT_BRANCH, RUN_URL;
       GH_TOKEN reads and dispatches, APP_TOKEN writes issues and comments as the factory App)
       python3 -I follow_ups.py excerpt < body   (factory-advance: the checklist to pass, base64, or nothing)
       python3 -I follow_ups.py keep <live body> <new body>   (a continued execution, before it rewrites the PR's
       description: CD's boxes as they are, carried into the new checklist, in place)

Policy (CD, 2026-10-09; design: README § Follow-ups):
- Only a merged, factory-opened execute PR files follow-ups (an executed plan; never a direct fix). Its
  writer marker `<!-- factory-pr: v1 execute -->` and the App as author prove which stage opened it.
- The checklist between the guard's markers is the source: checked items are filed, unchecked ones are
  dropped. factory-advance passes the checklist as it was at merge (`excerpt`: the body's leading execute marker and
  the block between the markers, never the whole body, which can be larger than a dispatch's inputs hold), so later
  edits change nothing.
- A follow-up's own follow-ups are never filed (depth 1): the source issue's App-written provenance
  marker says it was a follow-up, and the items are listed on it for CD instead.
- Each filed issue is triaged, then held: triage starts no stage for it until CD adds `factory:go`.
- At most MAX_PER_MERGE items per merge (the checklist's cap); any beyond it are listed on the source
  issue for CD to file by hand. No daily cap (CD): the hold after triage is what bounds the work. Nothing
  is dropped silently.
- Re-runs are safe: an item already filed (same PR and item id, open or closed) is not filed again, and
  triage is started for any filed item that hasn't been triaged yet.
"""

import base64
import json
import os
import pathlib
import re
import subprocess
import sys

# The factory App's bot user, from this repository's factory.json (beside this file).
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import implement_guard as guard  # noqa: E402
import json_lines  # noqa: E402
import settings as factory_settings  # noqa: E402

APP = factory_settings.load()["app"]
APP_USER_ID = APP["user_id"]
MAX_PER_MERGE = 10
OPEN, CLOSE = "<!-- factory-follow-ups v1 -->", "<!-- /factory-follow-ups -->"
EXECUTE_MARKER = "<!-- factory-pr: v1 execute -->"
# An item: its heading, then its box, what it is and why it wasn't done (implement_guard.later()).
HEADING = re.compile(r"^### (F(?:[1-9]|10)): (.+)$")
BOX = re.compile(r"^- \[([ xX])\]")
# An item as one checklist line, in PRs opened before 2026-12-23.
ITEM = re.compile(r"^- \[([ xX])\] \*\*(F(?:[1-9]|10)): (.+?)\*\*: (.*)$")
# Such a line's text: what it is, then why it wasn't done in the PR.
NOT_NOW = re.compile(r"^(.*\S)\s+_Not now: (.+)_$")
PROVENANCE = re.compile(r"<!-- factory-follow-up: (\{[^<>]*\}) -->")
HEAD = re.compile(r"^factory/(\d+)-impl$")
UNESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
# What the guard refuses in agent text, re-checked because the body is editable until merge.
UNSAFE = re.compile(r"<!--|sk-ant-|gh[pousr]_[A-Za-z0-9_]{20}|github_pat_|ctx7sk|-----BEGIN [A-Z ]*PRIVATE KEY-----", re.I)
STATE_LABELS = {"factory:ready-for-dispatch", "factory:ready-to-plan", "factory:needs-input", "factory:wait"}


class Stop(Exception):
    """Nothing to file, for a reason worth reporting (not a failure)."""


def plain_title(text):
    return " ".join(UNESCAPE.sub(r"\1", text).split())[:120]


def parse(body):
    """The items between the markers: [{id, checked, title, text, why}], in order. `title` is plain text for the issue
    title; `text` and `why` (why it wasn't done, or '') stay the guard's neutralized markdown for the issue body. An item
    whose box CD deleted isn't checked: only a tick files one."""
    if OPEN not in body or CLOSE not in body:
        return []
    block = body[body.index(OPEN) + len(OPEN):body.index(CLOSE)].replace("\r", "")
    items, seen, item = [], set(), None
    for line in block.split("\n"):
        head, old = HEADING.match(line.strip()), ITEM.match(line.strip())
        if head:
            item = None
            if head.group(1) not in seen:
                item = {"id": head.group(1), "checked": False, "title": plain_title(head.group(2)), "text": "", "why": ""}
        elif old:
            item = None
            if old.group(2) not in seen:
                split = NOT_NOW.match(old.group(4))
                item = {"id": old.group(2), "checked": old.group(1) != " ", "title": plain_title(old.group(3)),
                        "text": split.group(1) if split else old.group(4), "why": split.group(2) if split else ""}
        elif line.strip() == guard.DIVIDER:
            continue  # it comes before the next item, and is no part of this one
        elif item and BOX.match(line) and guard.FILE_IT in line:
            item["checked"] = BOX.match(line).group(1) != " "
            continue
        elif item and line.startswith(guard.NOT_NOW):
            item["why"] = line[len(guard.NOT_NOW):].strip()
            continue
        elif item:
            item["text"] += "\n" + line
            continue
        if item and item["id"] not in seen:
            seen.add(item["id"])
            items.append(item)
    for item in items:
        item["text"] = item["text"].strip()
    return items


KEPT = ("**You unticked some of these before.** This run wrote the list again, so only an item with the same title as one "
        "you had left ticked is ticked now. Tick any other you want.")


def keep(live, new):
    """The new description with CD's boxes from the live one. An execution that carries on writes its checklist again,
    every box ticked, its items reworded and renumbered: once CD has unticked any, an item is ticked only when the live
    list has it ticked under the same title, so nothing CD turned down is filed. The list says so. A live list CD
    left whole, or none, changes nothing."""
    before = parse(live)
    if not any(not i["checked"] for i in before) or OPEN not in new or CLOSE not in new:
        return new
    wanted = {i["title"].casefold() for i in before if i["checked"]}
    start, end = new.index(OPEN) + len(OPEN), new.index(CLOSE)
    out, title = [], None
    for line in new[start:end].split("\n"):
        head = HEADING.match(line.strip())
        if head:
            title = plain_title(head.group(2)).casefold()
        elif title is not None and BOX.match(line) and guard.FILE_IT in line and title not in wanted:
            line = BOX.sub("- [ ]", line)
        out.append(line)
    return new[:start].removesuffix(OPEN) + KEPT + "\n\n" + OPEN + "\n".join(out) + new[end:]


def provenance(issue):
    """The App-written follow-up marker on an issue (its body, App-authored), or None."""
    if (issue.get("user") or {}).get("id") != APP_USER_ID:
        return None
    m = PROVENANCE.search(issue.get("body") or "")
    if not m:
        return None
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def excerpt(body):
    """What factory-advance passes for a merged PR's body: its leading execute marker, if it has one, and the
    checklist block, markers included; '' when there's no checklist. parse() and main()'s checks read it as they
    would the whole body."""
    if OPEN not in body or CLOSE not in body:
        return ""
    lead = EXECUTE_MARKER + "\n" if body.lstrip().startswith(EXECUTE_MARKER) else ""
    return lead + body[body.index(OPEN):body.index(CLOSE) + len(CLOSE)] + "\n"


def plan_filing(items, pr, existing):
    """Decide each item's fate. `existing` maps (pr, item id) to an issue number already filed.
    Returns (keep, create, overflow, skipped): keep = [(item, number)], create = [item], overflow =
    [item] over the per-merge cap, skipped = [(item, reason)]."""
    keep, create, overflow, skipped = [], [], [], []
    for item in items:
        if not item["checked"]:
            skipped.append((item, "unchecked"))
        elif UNSAFE.search(" ".join((item["title"], item["text"], item.get("why", "")))):
            skipped.append((item, "refused: a marker or credential-like string"))
        elif (pr, item["id"]) in existing:
            keep.append((item, existing[(pr, item["id"])]))
        elif len(create) >= MAX_PER_MERGE:
            overflow.append(item)
        else:
            create.append(item)
    return keep, create, overflow, skipped


def issue_body(item, pr, source, merged=""):
    """The filed issue, in two parts (process/writing-for-cd.md § GitHub Bodies): what it is and what CD does next, then
    where it came from. `merged` is the date CD merged the PR."""
    # What a re-run matches on: the PR and the item. The source issue is in the text; a follow-up's own are never
    # filed, which the marker's presence says.
    marker = json.dumps({"pr": pr, "item": item["id"]}, separators=(",", ":"))
    on = f" on {merged}" if merged else ""
    record = [("What happened", [f"The factory proposed this as follow-up {item['id']} while it executed the plan for "
                                 f"#{source}, in PR #{pr}. You kept it when you merged that PR{on}, so it was filed."])]
    if item.get("why"):
        record.append(("Why it wasn't done then", [item["why"]]))
    return "\n".join(["## What's going on", "", item["text"], "",
                      "## What you need to do", "",
                      "Nothing yet. The factory triages this, then holds it: add `factory:go` to start the next stage.",
                      *guard.details(record), "", f"<!-- factory-follow-up: {marker} -->"]) + "\n"


def gh(token, *args, data=None):
    env = dict(os.environ, GH_TOKEN=token)
    out = subprocess.run(["gh", *args], input=data, capture_output=True, text=True, env=env)
    if out.returncode:
        raise RuntimeError(f"gh {' '.join(args[:3])}: {out.stderr.strip()[:300]}")
    return out.stdout


def api(token, path):
    return json.loads(gh(token, "api", path) or "null")


def api_list(token, path):
    """Every item across a paginated list endpoint."""
    return json_lines.parse(gh(token, "api", "--paginate", path, "--jq", ".[] | tojson"))


def main():
    repo, pr, default = os.environ["REPO"], int(os.environ["PR"]), os.environ["DEFAULT_BRANCH"]
    read, write, run_url = os.environ["GH_TOKEN"], os.environ["APP_TOKEN"], os.environ["RUN_URL"]
    body = base64.b64decode(os.environ["CHECKLIST_B64"]).decode("utf-8", errors="replace")

    pull = api(read, f"repos/{repo}/pulls/{pr}")
    head = HEAD.match(pull["head"]["ref"])
    checks = [(pull.get("merged_at") is not None, "it isn't merged"),
              (pull["base"]["ref"] == default, f"it didn't merge into {default}"),
              (pull["head"]["repo"] and pull["head"]["repo"]["full_name"] == repo, "its branch is from a fork"),
              (head is not None, "its branch isn't factory/<issue>-impl"),
              ((pull.get("user") or {}).get("id") == APP_USER_ID, "the factory App didn't open it"),
              (body.lstrip().startswith(EXECUTE_MARKER), "it wasn't opened by the execute stage (a direct fix files none)")]
    for ok, why in checks:
        if not ok:
            print(f"No follow-ups filed for PR #{pr}: {why}.")
            return 0
    source = int(head.group(1))
    items = parse(body)
    if not items:
        print(f"PR #{pr} has no follow-up checklist.")
        return 0

    def comment(text):
        gh(write, "issue", "comment", str(source), "-R", repo, "--body-file", "-",
           data=text + f"\n\n<sub>factory follow-ups · [run]({run_url})</sub>\n")

    def listed(entries):
        return "\n\n".join(f"### {i['id']}: {guard.literal(i['title'])}\n\n{i['text']}" for i in entries)

    if provenance(api(read, f"repos/{repo}/issues/{source}")):
        comment(f"**Follow-ups from PR #{pr} were not filed:** this issue is itself a follow-up, and the factory "
                f"never files a follow-up's follow-ups. File any you want by hand:\n\n"
                f"{listed([i for i in items if i['checked']])}")
        return 0

    children = api_list(read, f"repos/{repo}/issues?labels=factory:follow-up&state=all&per_page=100")
    existing = {}
    for child in children:
        mark = provenance(child)
        if not mark:
            continue
        existing[(mark.get("pr"), mark.get("item"))] = child["number"]
    keep, create, overflow, skipped = plan_filing(items, pr, existing)

    filed, failed = [], []
    for item in create:
        try:
            url = gh(write, "issue", "create", "-R", repo, "--title", item["title"], "--label", "factory:follow-up",
                     "--body-file", "-", data=issue_body(item, pr, source, (pull["merged_at"] or "")[:10])).strip()
            filed.append((item, int(url.rstrip("/").rsplit("/", 1)[1])))
        except (RuntimeError, ValueError, IndexError) as e:
            failed.append((item, f"filing failed: {e}"))
    triaged, started = [], []
    for item, number in keep + filed:
        labels = {l["name"] for l in api(read, f"repos/{repo}/issues/{number}").get("labels") or []}
        if labels & STATE_LABELS:
            triaged.append((item, number))
            continue
        try:
            gh(read, "workflow", "run", "factory-triage.yml", "-R", repo, "--ref", default, "-f", f"issue_number={number}")
            started.append((item, number))
        except RuntimeError as e:
            failed.append((item, f"#{number} filed, but starting triage failed (re-run this workflow): {e}"))

    lines = [f"**Follow-ups from PR #{pr}:**", ""]
    lines += [f"- #{n} ({i['id']}): filed, triage started; it will hold for `factory:go`" for i, n in started]
    lines += [f"- #{n} ({i['id']}): already triaged" for i, n in triaged]
    lines += [f"- {i['id']} ({i['title']}): not filed: {why}" for i, why in skipped if why != "unchecked"]
    lines += [f"- {i['id']} ({i['title']}): {why}" for i, why in failed]
    if overflow:
        lines += ["", f"Over the cap of {MAX_PER_MERGE} per merge; file these by hand:", "", listed(overflow)]
    unchecked = [i["id"] for i, why in skipped if why == "unchecked"]
    if unchecked:
        lines += ["", f"Unchecked at merge, so not filed: {', '.join(unchecked)}."]
    comment("\n".join(lines))
    print("\n".join(lines))
    return 1 if failed else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["excerpt"]:
        text = excerpt(sys.stdin.read())
        print(base64.b64encode(text.encode()).decode() if text else "")
        sys.exit(0)
    if len(sys.argv) == 4 and sys.argv[1] == "keep":
        body = pathlib.Path(sys.argv[3])
        body.write_text(keep(pathlib.Path(sys.argv[2]).read_text(), body.read_text()))
        sys.exit(0)
    sys.exit(main())
