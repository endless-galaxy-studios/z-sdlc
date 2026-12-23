"""Asks the project's production operator for a gate's change, when execution stops at a gate the runner can't do
(process/factory.md, D4 rule 5). Who that is, and where they're asked, is the project's own setting (factory.json's
production.operator): an issue in a repository, with a label, or assigned to people. The factory opens it as its App and
links it on the PR.

- They get the gate as CD approved it, whole and word for word, and nothing is cut out of it or rewritten: the plan marks
  each step `Session:` or `Operator:`, and the issue says to do their own and wait where another comes first.
- One issue per PR and gate. The issue carries this gate's marker, so every run finds the one there is, and a request that
  has changed since is a comment on it.
- Never in a gate's way: factory-gate.yml's `ask` job, which the gate's approval doesn't wait for. Whatever stops it is said
  on the PR, once, and `factory:gate-retry` tries again.
- A request that no longer holds is called off on that issue, so nobody does it: when CD rejects the gate, and when a new
  request can't be sent, which leaves the one before it standing there.
- What comes back is a session's or CD's to read and post on the PR (report_back.py reads only the PR and its issue): an
  answer from outside the project never counts as a result by itself.

Usage: python3 -I operator_request.py needed --request <json> --plan-meta <json>
         owner= and name= of the repository to ask in, when this gate is the operator's; nothing otherwise. No network.
       REQUEST=<the request, JSON> APP_ID=... RUN_URL=<the run whose approval waits> OPERATOR_TOKEN=... GH_TOKEN=...
       READ_TOKEN=... python3 -I operator_request.py file
         OPERATOR_TOKEN writes issues in the operator's repository, GH_TOKEN comments on the PR, READ_TOKEN reads this one
       The same, python3 -I operator_request.py call-off
         once CD has rejected that request
"""

import base64
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys

# python3 -I leaves this directory off the path.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import approval_text as text  # noqa: E402
import gates  # noqa: E402
import implement_guard as guard  # noqa: E402
import markers  # noqa: E402

MARK = "operator-request"
AGAIN = "Add `factory:gate-retry` to try again."
ASKED = "have been asked for this step's work,"
OFF = "off"  # what an issue asks for once it's called off, in its marker


class NotAsked(Exception):
    """Why nobody was asked, in words for the PR."""


def is_theirs(request, plan_text):
    """Whether the gate is the operator's: the runner doesn't do it, and it changes production."""
    lines = section(plan_text, request["gate"]).split("\n")
    changes = next((m.group(1) for line in lines if (m := text.CHANGES.search(line))), "")
    return request["kind"] == "cd" and not re.match(r"no\b", changes, re.I)


def section(plan_text, gate_id=None, appendix=None):
    """A gate's section, or an appendix's, as the plan has it: from its heading to the next of its level or above."""
    out, level = [], 0
    for line, code in text.lines_outside(plan_text):
        head = None if code else re.match(r"^(#{1,4})\s+(.+?)\s*$", line)
        if head and out and len(head.group(1)) <= level:
            break
        if out and gate_id and text.starts_another(line):
            raise NotAsked("a code block in this gate's steps never closes before the next phase or gate starts, so where they end "
                           "isn't certain: close it in the plan")
        if head and not out:
            gate = gates.GATE_HEAD.match(line)
            if gate and gate.group(1) == gate_id if gate_id else re.match(rf"Appendix {appendix}\b", head.group(2)):
                level = len(head.group(1))
        if level:
            out.append(line)
    if not out:
        raise NotAsked(f"the plan has no {f'gate {gate_id}' if gate_id else f'Appendix {appendix}, which this gate sends its reader to'}")
    return "\n".join(out).rstrip("\n") + "\n"  # the blank lines before the next heading are no part of it


def approved(plan_text, gate_id):
    """The gate's section and each appendix it sends its reader to, whole, in one text."""
    parts, seen = [section(plan_text, gate_id)], []
    for part in parts:  # grows as an appendix sends its reader to another
        for letter in text.APPENDIX.findall(part):
            if letter not in seen:
                seen.append(letter)
                parts.append(section(plan_text, appendix=letter))
    return "\n".join(parts)


def asks(request, run_url):
    """Which request this is, and the run whose approval waits for it, in a word."""
    return hashlib.sha256(f"{request['digest']} {run_url}".encode()).hexdigest()[:16]


def body(request, plan_text, work, pr, run_url, again=False):
    """The issue, or a comment with its new version. The gate goes in a block, so nothing in it is rendered, linked or
    calls anyone, and a command is copied as it was approved."""
    here = text.pr_link(request["repo"], request["pr"])
    fence = "`" * max([3] + [len(m) + 1 for m in re.findall(r"`{3,}", work)])
    mark = markers.marker(MARK, {"v": 1, "repo": request["repo"], "pr": request["pr"], "gate": request["gate"],
                                 "asks": asks(request, run_url)})
    out = [mark, "**This is asked for again, and replaces what was asked before.** If you've done it already and nothing you did is "
           "different here, don't do it twice: say so." if again else
           f"A change to production is waiting for you. It's one step of {here}, "
           f"{guard.literal(text.plain_title(pr.get('title')))}, and the work after it can't go on until it's done.", ""]
    out += text.why_it_exists(plan_text) if not again else []
    out += ["## What to do", "",
            "The step is below, exactly as it was approved.", "",
            "- **Do the steps marked `Operator:`.** If none are marked, do the ones it doesn't give to someone else.",
            "- **Leave the ones marked `Session:`.** Someone from the project makes them. Where one comes before a step of "
            "yours, wait until they say on this issue that it passed.",
            "- **Then answer here** with what it asks to report back, or with what stopped you.", "",
            f"{fence}markdown\n{work}{fence}", ""]
    record = [f"- **PR:** {here}, production gate {request['gate']}", f"- **Request:** {run_url}",
              f"- **Code:** `{request['head']}`",
              "- **Approval:** the project's owner approves the gate once your answer is on the PR. Nothing here approves it."]
    out = "\n".join(out + guard.details([("Where this comes from", record)])) + "\n"
    if guard.TOKEN.search(out):
        raise NotAsked("the step holds a credential-like string")
    return text.sized(out)


def off(request, run_url, why):
    """The comment that calls the request off."""
    mark = markers.marker(MARK, {"v": 1, "repo": request["repo"], "pr": request["pr"], "gate": request["gate"], "asks": OFF})
    return "\n".join([mark, f"**Please don't do this: it's off.** {why}", "",
                      "- **If you haven't done it,** there is nothing to do. Stop whatever you've set up for it, such as a "
                      "change that waits to run.",
                      "- **If you've done any of it,** leave it as it is, and say here what you did.",
                      "- **If it's wanted again,** the factory asks again on this issue.", "",
                      f"<sub>{text.pr_link(request['repo'], request['pr'])}, production gate {request['gate']} · "
                      f"[run]({run_url})</sub>"]) + "\n"


def gh(token, path, data=None, method=None):
    args = ["gh", "api", path] + (["-X", method] if method else []) + (["--input", "-"] if data is not None else [])
    r = subprocess.run(args, input=json.dumps(data) if data is not None else None, capture_output=True, text=True,
                       timeout=60, env={**os.environ, "GH_TOKEN": token})
    if r.returncode != 0:
        raise NotAsked("GitHub refused it: " + " ".join((r.stderr or r.stdout).split())[:200])
    return json.loads(r.stdout) if r.stdout.strip() else {}


def pages(call, path):
    """Every item of a list, page by page, as it's needed."""
    n = 1
    while True:
        got = call(f"{path}{'&' if '?' in path else '?'}per_page=100&page={n}")
        yield from got
        if len(got) < 100:
            return
        n += 1


def the_apps(comment, app_id):
    return (comment.get("user") or {}).get("id") == app_id


def newest(request, comments, app_id):
    """Whether this is the PR's newest request for the gate, and whether its result is there."""
    last, over = "", False
    for c in comments:
        first = (c.get("body") or "").split("\n", 1)[0] if the_apps(c, app_id) else ""
        if first.startswith(f"<!-- {gates.REQUEST}: ") and f'"gate":"{request["gate"]}"' in first:
            last = first
        over = over or first.startswith(f"<!-- {gates.RESULT}: ") and f'"digest":"{request["digest"]}"' in first
    return f'"digest":"{request["digest"]}"' in last, over


def existing(there, repo, request, app_id, since):
    """(the gate's issue, what it asks for now), or (None, None). It can't be older than the PR, and only the factory's own
    counts. What it asks is its newest version's: its body's, or a later comment's."""
    for issue in pages(there, f"repos/{repo}/issues?state=all&sort=created&direction=desc"):
        if issue["created_at"] < since:
            break
        m = markers.find(issue.get("body"), MARK) if the_apps(issue, app_id) and "pull_request" not in issue else None
        if m and (m.get("repo"), m.get("pr"), m.get("gate")) == (request["repo"], request["pr"], request["gate"]):
            asked = m.get("asks")
            for c in pages(there, f"repos/{repo}/issues/{issue['number']}/comments"):
                asked = ((markers.find(c.get("body"), MARK) if the_apps(c, app_id) else None) or {}).get("asks", asked)
            return issue, asked
    return None, None


def route(there, repo, issue, op):
    """Put the label and the people on the issue, and name what GitHub wouldn't take: it drops some without an error."""
    path = f"repos/{repo}/issues/{issue['number']}"

    def lacks(i):
        labels, people = ({x[k].lower() for x in i.get(key) or []} for key, k in (("labels", "name"), ("assignees", "login")))
        return ([op["label"]] if op["label"] and op["label"].lower() not in labels else [],
                [p for p in op["people"] if p.lower() not in people])
    label, people = lacks(issue)
    for path_, data in ((f"{path}/labels", {"labels": label}), (f"{path}/assignees", {"assignees": people})):
        if any(data.values()):
            try:
                there(path_, data, "POST")
            except NotAsked:
                pass
    if label or people:
        label, people = lacks(there(path))
    return [f"the label `{x}`" for x in label] + people


def link(repo, issue):
    return f"[{repo}#{issue['number']}](https://github.com/{repo}/issues/{issue['number']})"


def call_off(request, run_url, app_id, since, repo, there, why, is_off):
    """Say on the gate's issue that what it asks for now is off, if it is: is_off says, told whether that's this very
    request. The issue, or None when nothing there is off that wasn't already."""
    issue, asked = existing(there, repo, request, app_id, since)
    if issue is None or asked == OFF or not is_off(asked == asks(request, run_url)):
        return None
    there(f"repos/{repo}/issues/{issue['number']}/comments", {"body": off(request, run_url, why)}, "POST")
    return issue


def ask(request, plan_text, head_text, pr, comments, app_id, run_url, op, there):
    """Open the gate's issue, or bring it up to date. The words for the PR."""
    gate, repo = request["gate"], op["repo"] or request["repo"]
    work = approved(plan_text, gate)
    if approved(head_text, gate) != work:
        raise NotAsked("this PR's copy of the plan has different steps for this gate than the one that was approved. Settle "
                       "which is right first")
    issue_body = body(request, plan_text, work, pr, run_url)
    issue, asked = existing(there, repo, request, app_id, pr["created_at"])
    if issue is None:
        try:
            issue = there(f"repos/{repo}/issues", {"title": guard.literal(request["title"])[:200], "body": issue_body,
                                                   "labels": [op["label"]] if op["label"] else []}, "POST")
        except subprocess.TimeoutExpired:
            raise NotAsked(f"GitHub gave no answer, so the request may be in `{repo}` all the same. Trying again looks there "
                           "first") from None
    elif asked != asks(request, run_url):
        if issue["state"] == "closed":  # open first: once the new version is on it, a later run takes it as delivered
            there(f"repos/{repo}/issues/{issue['number']}", {"state": "open"}, "PATCH")
        there(f"repos/{repo}/issues/{issue['number']}/comments",
              {"body": body(request, plan_text, work, pr, run_url, again=True)}, "POST")
    missing = route(there, repo, issue, op)
    name = guard.literal(op["name"][:1].upper() + op["name"][1:])
    return (f"**{name} {ASKED}** in {link(repo, issue)}, for `{request['head'][:7]}`. Tell a Claude session to handle "
            "this gate: it makes the checks marked `Session:`, tells them there when they can go on, posts their answer here "
            "and approves. Or do that yourself."
            + (f"\n\n**GitHub couldn't add {', '.join(missing)}** to that issue, so they may not have seen it. Correct "
               "`production.operator` in `factory.json`, or give them access there, then add `factory:gate-retry`." if missing
               else ""))


STOPS = (NotAsked, text.Unreadable, KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError)


def because(e):
    return guard.escape(" ".join(str(e).split())[:400]).rstrip(".") or type(e).__name__


class Job:
    """What both commands work with: the request, whose it is, and the two repositories."""

    def __init__(self, env):
        self.env, self.request, self.app_id, self.op = env, json.loads(env["REQUEST"]), int(env["APP_ID"]), text.operator()
        self.here, self.repo = f"repos/{self.request['repo']}", self.op["repo"] or self.request["repo"]
        self.name, self.comments, self.pr = guard.literal(self.op["name"]), [], {}

    def read(self, path):
        return gh(self.env["READ_TOKEN"], f"{self.here}/{path}")

    def there(self, path, data=None, method=None):
        if not self.env.get("OPERATOR_TOKEN"):
            raise NotAsked(f"the factory's App can't open issues in `{self.repo}`: install it there, with Issues read and write")
        return gh(self.env["OPERATOR_TOKEN"], path, data, method)

    def look(self):
        self.comments = list(pages(self.read, f"issues/{self.request['pr']}/comments"))
        self.pr = self.read(f"pulls/{self.request['pr']}")

    def ours(self):
        """This gate's lines on the PR, newest first: (marker, body)."""
        return [(m, c["body"]) for c in reversed(self.comments)
                if (m := markers.read(c, MARK, self.app_id)) and m.get("gate") == self.request["gate"]]

    def call_off(self, why, is_off):
        """(the issue it was called off on, or None; what stopped that, unless the PR shows they were never asked)."""
        try:
            if not self.pr:
                raise NotAsked("GitHub didn't show it this PR")
            return call_off(self.request, self.env["RUN_URL"], self.app_id, self.pr["created_at"], self.repo, self.there, why,
                            is_off), ""
        except STOPS as e:
            return None, because(e) if not self.comments or any(ASKED in body for _, body in self.ours()) else ""

    def say(self, words, more=""):
        """On the PR, unless it's the last thing said there for this gate. more: what this run did besides, always said."""
        said = hashlib.sha256(f"{self.request['digest']} {words}".encode()).hexdigest()[:16]
        asked = {"asks": asks(self.request, self.env["RUN_URL"])} if ASKED in words else {}
        if more or next((m.get("said") for m, _ in self.ours()), "") != said:
            gh(self.env["GH_TOKEN"], f"{self.here}/issues/{self.request['pr']}/comments",
               {"body": markers.marker(MARK, {"v": 1, "gate": self.request["gate"], "said": said, **asked}) + f"\n{words}{more}\n\n"
                        f"<sub>factory gate request · [run]({self.env['RUN_URL']})</sub>"})
        return words + more


def file(env):
    """The ask job's step. Says on the PR where they were asked, or why they weren't; never the same thing twice."""
    job = Job(env)
    request, op, more = job.request, job.op, ""

    def plan(got):
        return base64.b64decode(got["content"]).decode("utf-8")
    try:
        job.look()
        if job.pr["state"] != "open" or newest(request, job.comments, job.app_id) != (True, False):
            return "this request is over: nobody was asked"  # the PR's own next one asks, for what it has then
        if job.pr["head"]["sha"] != request["head"]:
            raise NotAsked("this PR has a newer commit than the one the request is for")
        if op["problems"]:
            raise NotAsked("`production.operator` in `factory.json` needs fixing: " + "; ".join(op["problems"]))
        words = ask(request, plan(job.read(f"git/blobs/{request['plan_blob']}")),
                    plan(job.read(f"contents/{request['plan']}?ref={request['head']}")), job.pr, job.comments, job.app_id,
                    env["RUN_URL"], op, job.there)
    except STOPS as e:
        words = (f"**The factory couldn't ask {job.name} for this step's work:** {because(e)}. {AGAIN} Or tell a "
                 "Claude session to handle this gate.")
        # The request before this one waits for nothing any more, and still stands where they were asked. This very one, asked
        # for again, still counts.
        issue, stopped = job.call_off("It has been replaced, and the factory can't send you the new request yet.",
                                      lambda this: not this)
        if issue:
            more = f"\n\nThey've been told that what they were asked before is off, in {link(job.repo, issue)}."
        elif stopped and not any(m.get("asks") == asks(request, env["RUN_URL"]) for m, _ in job.ours()):
            words += (f"\n\n**If they were asked for this before, they may still do it.** Tell them it's off: the factory "
                      f"couldn't ({stopped}).")
    return job.say(words, more)


def called_off(env):
    """The call-off job's step, once CD has rejected the request."""
    job = Job(env)
    try:
        job.look()
    except STOPS:
        pass  # call_off says what it can't do without them
    # Whatever stands there is this request or one before it, unless the gate has been asked for again since.
    latest, _ = newest(job.request, job.comments, job.app_id)
    issue, stopped = job.call_off("The project's owner rejected it.", lambda this: this or latest)
    if issue:
        return job.say(f"**{job.name[:1].upper() + job.name[1:]} have been told not to do this step's work,** in "
                       f"{link(job.repo, issue)}, since you rejected it. `factory:gate-retry` asks them again.")
    if stopped:
        return job.say(f"**The factory couldn't tell {job.name} that you rejected this step:** {stopped}. They may still do it, "
                       "so tell them it's off.")
    return "nothing of this request stands with the operator"


def main(argv, env=os.environ):
    if argv in (["file"], ["call-off"]):
        print((file if argv == ["file"] else called_off)(env))
        return 0
    if len(argv) != 5 or argv[0] != "needed" or (argv[1], argv[3]) != ("--request", "--plan-meta"):
        print(__doc__, file=sys.stderr)
        return 2
    request, op = text.read_json(argv[2]), text.operator()
    if not op or op["contact"] or request["kind"] != "cd":
        return 0
    try:
        theirs = is_theirs(request, text.read_plan(argv[4]))
    except NotAsked:
        theirs = True  # whose it is can't be read, and `file` says why on the PR
    if theirs:
        # A repository that can't be read as one still goes on, to its own project's: `file` says what's wrong with it.
        owner, name = (op["repo"] if text.REPOSITORY.fullmatch(op["repo"]) else request["repo"]).split("/")
        print(f"owner={owner}\nname={name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
