"""Whether CD has posted what a gate CD does by hand asks for (its plan's Report back field). Approving such a gate only
records CD's word, so an approval with nothing posted is how one goes through undone: CD approved one without knowing
there was work in it, and the next run wrote down a check nobody had made (CD, 2026-12-22). Execution waits instead.

Usage: python3 -I report_back.py missing <issue> <pr> <plan path> [--gate <G1>] [--words <file>]
  Prints the gate's ID when its values are asked for and CD has written nothing since it was first asked for, on the PR
  (a comment, a review or a line of one) or on the issue; prints nothing otherwise. --gate: the gate to look at (the report job's, whose result isn't posted
  yet); without it, the last gate the PR's results show done. --words: where to write what the hold says to CD.
  Any reply from CD counts, "nothing to report" included: this says whether CD has answered, and the agent, which reads
  the answer, whether every value is there (process/production-gates.md § At a Gate). A reply to an earlier request for
  the same gate counts too: CD never says a thing twice.
       python3 -I report_back.py replies <issue> <pr>
  Everything CD has written on the PR and the issue, oldest first, as [{"author", "created_at", "on", "body"}]: where the
  restarted agent finds the values, wherever CD posted them. The reply handler answers a reply in any of those places
  and starts the held run again, so all three read the same ones (reply_state.GitHub).
  Exit 2 when GitHub, the plan or a permission check can't be read: never read as "nothing missing".
Environment: GH_TOKEN (a read token: contents, issues, pull requests), GH_REPO or GITHUB_REPOSITORY.
"""

import argparse
import base64
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import approval_text as text  # noqa: E402
import gates  # noqa: E402
import implement_guard as guard  # noqa: E402
import people  # noqa: E402
import reply_state  # noqa: E402
import settings  # noqa: E402


def thread(gh, issue, pr):
    """(the PR's comments, everything written on the PR and the issue), as the reply handler reads them."""
    on_pr = gh.comments(pr)
    return on_pr, [*on_pr, *gh.reviews(pr), *gh.inline(pr), *gh.comments(issue)]


def last_done(state):
    """The newest gate whose result says it's done, by the order the PR's requests were posted in."""
    return next((e["request"]["gate"] for e in reversed(state["requests"])
                 if gates.gate_status(state, e["request"].get("gate"))[0] == "done"), None)


def first_asked(on_pr, app_id, gate_id):
    """When the PR first asked CD for the gate, or None."""
    for c in sorted(on_pr, key=lambda c: (c["created_at"], c["id"])):
        user = c.get("user") or {}
        name, payload = gates.parse_marker(c.get("body")) or (None, {})
        if user.get("type") == "Bot" and user.get("id") == app_id and name == gates.REQUEST \
                and (payload.get("request") or {}).get("gate") == gate_id:
            return c["created_at"]
    return None


def asked_back(plan_text, gate_id):
    """The gate's fields; where a code block hides them, what it asks for in general: an answer is owed all the same."""
    try:
        return text.gate_fields(plan_text, gate_id)
    except text.Unreadable:
        return {"Report back": "This step's results, as its section in the plan asks for them: it couldn't be shown here."}


def missing(on_pr, written, plan_text, app_id, pr, is_cd, gate_id=None):
    """The gate CD hasn't answered, as gates.parse_gates gives it, or None. on_pr: the PR's comments, which hold its
    requests and results; written: everything on the PR and the issue."""
    gate_id = gate_id or last_done(gates.pr_state(on_pr, app_id, pr))
    if gate_id is None:
        return None
    g = gates.gate(plan_text, gate_id)
    # Only a gate CD does by hand: the runner's own results carry its values, and a release gate is a check it makes.
    if g["block"] is not None or g["release"] or not text.reports(asked_back(plan_text, gate_id)):
        return None
    since = first_asked(on_pr, app_id, gate_id)
    answered = any((c.get("body") or "").strip() and (since is None or c["created_at"] > since) and is_cd(c.get("user"))
                   for c in written)
    return None if answered else g


def words(repo, pr, plan_text, g):
    """What the hold says: what's missing, where it goes, and what happens then."""
    asks = text.safe(asked_back(plan_text, g["id"])["Report back"])
    return "\n".join([
        f"**Waiting for you: {text.step(plan_text, g['id']).lower()} is approved, but what it asks for isn't posted.** "
        f"{guard.literal(g['title'])} is a step the runner doesn't do, on {text.pr_link(repo, pr)}, and the work after "
        "it uses its results.", "",
        "**Post this here or on that PR,** and the work goes on by itself:", "", asks, "",
        "- **Nothing to report?** Say so, and it goes on.",
        "- **Not done yet?** It has to be done first: the request on that PR has the steps, and a Claude session can "
        "handle them when you tell it to. Until the results are posted, nothing more runs."])


def main(argv):
    p = argparse.ArgumentParser(prog="report_back.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("missing")
    s.add_argument("issue", type=int)
    s.add_argument("pr", type=int)
    s.add_argument("plan")
    s.add_argument("--gate")
    s.add_argument("--words")
    s = sub.add_parser("replies")
    s.add_argument("issue", type=int)
    s.add_argument("pr", type=int)
    a = p.parse_args(argv)
    repo = os.environ.get("GH_REPO") or os.environ["GITHUB_REPOSITORY"]
    gh = reply_state.GitHub(repo)
    on_pr, written = thread(gh, a.issue, a.pr)
    if a.cmd == "replies":
        mine = [c for c in written if (c.get("body") or "").strip() and gh.people.is_cd(c.get("user"))]
        print(json.dumps([{"author": c["user"]["login"], "created_at": c["created_at"], "on": c["on"], "body": c["body"]}
                          for c in sorted(mine, key=reply_state.posted)]))
        return 0
    app_id = settings.lookup(settings.load(), "app.user_id")
    # From the default branch, as the broker reads it: what CD approved.
    content = reply_state.gh_lines("api", f"repos/{repo}/contents/{a.plan}", "--jq", "{content}")[0]["content"]
    plan_text = base64.b64decode(content).decode()
    g = missing(on_pr, written, plan_text, app_id, a.pr, gh.people.is_cd, a.gate)
    if g:
        if a.words:
            pathlib.Path(a.words).write_text(words(repo, a.pr, plan_text, g) + "\n")
        print(g["id"])
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (reply_state.Failed, people.Unknown, text.Unreadable, gates.Invalid, guard.Refused, OSError, ValueError, KeyError,
            TypeError) as e:
        print(f"::error::whether CD posted what the gate asks for isn't known: {type(e).__name__}: {str(e)[:300]}", file=sys.stderr)
        sys.exit(2)
