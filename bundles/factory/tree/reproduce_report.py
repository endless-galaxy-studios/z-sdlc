"""Check a reproduce run's result and write its issue comment (factory-implement.yml's reproduce-report job; D6
rule 8). Runs on a GitHub-hosted runner, from the default branch's checkout, so nothing the agent touched runs here.

Usage: python3 -I reproduce_report.py <result.json> <issue> <run-url> <out-dir>
       (KNOWLEDGE, the agent job's knowledge record, for the comment's dropdown)

The result is the agent's (reproduce.schema.json): every text field is checked like any agent text (no
credential-like string) and posted as literal text, and the spec is posted in a fenced block
whose fence the writer picks, longer than any run of backticks in it. The browser evidence links come from the
same place as a PR's (EVIDENCE_MANIFEST, EVIDENCE_REPORT, EVIDENCE_VIDEO, EVIDENCE_TRACE; implement_guard.py), so
the writer builds them itself.

Writes <out-dir>/comment.md and <out-dir>/next: `plan` when the run reproduced the bug, partly reproduced it or was
blocked (planning goes on; a blocked run says the cause is unconfirmed), `needs-input` when it didn't reproduce
it (CD answers before any plan is written, and the reply restarts the reproduce step). Exits 1 on a result it
won't post, saying why. PLAN_WAITING=no (the issue isn't at factory:ready-to-plan, so the job starts no plan) makes
the headline say so instead of promising one. BROWSER_RUNS, how many commands the run gave the browser (with-browser's
own count; empty when it isn't known), keeps a run that never opened one from reading as a reproduction or as ruling
the bug out.

A run that didn't reproduce the bug asks CD what would let it, and the writer builds that question, not the agent:
its comment carries the factory-questions marker (questions.py) after the stage marker, with the summary as what was
found and no options. A comment too long for GitHub drops the spec's text first, then the marker.
"""

import json
import pathlib
import re
import sys

# The shared renderer and checks sit beside this script, in the default branch's checkout.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import implement_guard as guard  # noqa: E402
import markers  # noqa: E402
import questions  # noqa: E402

INVISIBLE = re.compile("[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")
# A kept spec: repro-<issue>-<slug>.spec.<ext> at a plain relative path (process/factory.md § Reproducing in a
# browser).
SPEC_PATH = re.compile(r"([A-Za-z0-9_.-]+/)*repro-[0-9]+-[a-z0-9][a-z0-9-]{0,60}\.spec\.(ts|tsx|js|mjs|cjs)")
HEADLINE = {
    "reproduced": "**Reproduced in a real browser.** Planning starts from the failing spec below.",
    "partially-reproduced": "**Partly reproduced in a real browser.** Planning starts from what the spec below shows; "
                            "the summary says which part didn't reproduce.",
    "not-reproduced": "**Not reproduced.** The steps and variations below all behaved, so nothing is planned yet.",
    "blocked": "**Not confirmed: the reproduce step was blocked.** Planning goes on, with the cause unconfirmed.",
}
# When the issue isn't waiting for a plan (CD re-triaged it, or it waits on CD's answer: PLAN_WAITING=no), the job
# starts none, so the headline doesn't promise one.
NOT_WAITING = {
    "reproduced": "**Reproduced in a real browser.** The issue isn't waiting for a plan, so this run starts none; the "
                  "failing spec below is there for the one that follows.",
    "partially-reproduced": "**Partly reproduced in a real browser.** The issue isn't waiting for a plan, so this run "
                            "starts none; the summary says which part didn't reproduce.",
    "not-reproduced": HEADLINE["not-reproduced"],
    "blocked": "**Not confirmed: the reproduce step was blocked.** The issue isn't waiting for a plan, so this run "
               "starts none, and the cause is unconfirmed.",
}
# A run that never tried the bug in the browser, whatever its status: no spec for one that says it didn't reproduce
# (the skill leaves it empty when none ran), or no browser command at all.
UNTRIED = "**Not tried in a browser:** this neither reproduces nor rules out the bug, so nothing is planned yet."
UNPROVEN = ("**Not confirmed: this run says it reproduced the bug, but it ran nothing in the browser.** Read the spec below "
            "as a proposal. ")


# The question a run that didn't reproduce the bug asks CD (questions.py's shape, built here: the agent asks none).
ASK = "What would let me reproduce it?"


class Refused(Exception):
    pass


def check(result):
    """The writer's own rules. The result's shape (its fields, statuses and caps) is reproduce.schema.json's, which
    the agent step enforces (--json-schema). Raises Refused."""
    if not result["summary"].strip():
        raise Refused("summary is empty")
    spec = result["spec"]
    if bool(spec["path"]) != bool(spec["content"].strip()):
        raise Refused("a spec needs both its path and its content")
    if spec["path"] and (not SPEC_PATH.fullmatch(spec["path"]) or ".." in spec["path"].split("/")):
        raise Refused(f"the spec's path isn't repro-<issue>-<slug>.spec.<ext> at a plain relative path: "
                      f"{spec['path'][:80]!r}")
    if result["status"] in ("reproduced", "partially-reproduced") and not spec["path"]:
        raise Refused(f"a {result['status']} result needs the spec that shows it")
    if result["status"] in ("blocked", "not-reproduced") and not result["reason"].strip():
        raise Refused(f"a {result['status']} result says why in reason")
    if result["status"] == "not-reproduced" and spec["path"] and not result["tried"]:
        raise Refused("a not-reproduced result lists what was tried")
    texts = [result["summary"], result["reason"], spec["path"], *result["tried"], *result["failed_requests"]]
    for t in texts + [spec["content"]]:
        # As written, and as the question's marker carries it (questions.py drops invisible characters).
        if guard.TOKEN.search(t) or guard.TOKEN.search(INVISIBLE.sub("", t)):
            raise Refused("the result contains a credential-like string")
        try:
            t.encode("utf-8")
        except UnicodeEncodeError:
            raise Refused("the result has text that isn't UTF-8")
    # Code CD and the planner read must show what it does: no bidirectional or other invisible control characters
    # (a Trojan-source spec reads one way and runs another), and no control characters but newline and tab.
    if INVISIBLE.search(spec["content"]):
        raise Refused("the spec holds bidirectional or other invisible control characters")


def fenced(content):
    """The content in a fenced block whose fence is longer than any run of backticks in it."""
    longest = max((len(m) for m in re.findall(r"`+", content)), default=0)
    fence = "`" * max(3, longest + 1)
    return [fence + "ts", content.rstrip("\n"), fence]


def question(result):
    """The factory-questions marker line for a run that didn't reproduce the bug: its summary, and what would let it."""
    asks = [{"found": result["summary"], "ask": ASK, "why": "", "options": []}]
    return markers.marker(questions.NAME, questions.payload("reproduce", asks))


def untried(result, runs=None):
    """Whether a run that says it didn't reproduce the bug never tried it: it wrote no spec, or ran nothing in the
    browser (runs, None when it isn't known)."""
    return result["status"] == "not-reproduced" and (not result["spec"]["path"] or runs == 0)


def headline(result, waiting=True, runs=None):
    status = result["status"]
    if untried(result, runs):
        return UNTRIED
    if status in ("reproduced", "partially-reproduced") and runs == 0:
        return UNPROVEN + ("Planning goes on, with the cause unconfirmed." if waiting else
                           "The issue isn't waiting for a plan, so this run starts none.")
    return (HEADLINE if waiting else NOT_WAITING)[status]


def browser_runs(text):
    """BROWSER_RUNS as a number, or None when the job couldn't count."""
    return int(text) if re.fullmatch(r"[0-9]{1,6}", (text or "").strip()) else None


def comment(result, issue, run_url, evidence=(), spec_text=True, knowledge=(), marker=True, waiting=True, runs=None):
    status = result["status"]
    lines = []
    if status == "not-reproduced":
        # Stage marker first (D1 rule 5): CD's reply restarts the reproduce step. The question's marker next, in the
        # same leading block, unless the comment is too long for it.
        lines += ["<!-- factory-stage: reproduce -->"] + ([question(result)] if marker else []) + [""]
    lines += [headline(result, waiting, runs), "", guard.literal(result["summary"])]
    if result["reason"].strip():
        label = "What blocked it" if status == "blocked" else "What would change it" \
            if status == "not-reproduced" else "Note"
        lines += ["", f"**{label}:** {guard.literal(result['reason'])}"]
    if result["tried"]:
        lines += ["", "### What was tried", ""] + [f"{i}. {guard.literal(t)}" for i, t in enumerate(result["tried"], 1)]
    lines += ["", "### Requests that failed", ""]
    lines += guard.bullets(result["failed_requests"]) or ["None."]
    if evidence:
        lines += ["", "### Browser evidence", ""] + list(evidence)
    spec = result["spec"]
    if spec["path"]:
        ci = {"yes": "The project's CI runs a spec at that path.",
              "no": "The project's CI doesn't run it: the spec is this step's own evidence.",
              "unknown": "Whether the project's CI runs it wasn't found."}[result["ci_runs_spec"]]
        lines += ["", "### The reproducing spec", "",
                  f"`{spec['path']}`, not committed: the plan and its execution keep it. {ci}", ""]
        lines += fenced(spec["content"]) if spec_text else [
            f"_Too long to post with the rest: it's in the result in the run's `reproduce-result` artifact, kept 30 days "
            f"(`gh run download {run_url.rstrip('/').rsplit('/', 1)[-1]} -n reproduce-result`)._"]
    if status == "not-reproduced":
        lines += ["", "_Reply on this issue with what the steps above are missing (data, an account, a setting, other "
                      "steps) to run the reproduce step again, or move the issue on yourself._"]
        if not marker:
            lines += ["", markers.LEFT_OUT]
    if knowledge:
        lines += [""] + list(knowledge)
    lines += ["", f"<sub>factory reproduce · issue #{issue} · [run]({run_url})</sub>"]
    return "\n".join(lines) + "\n"


def video_flag(record, status):
    """A reproduce run records video (process/factory.md D6 rules 5 and 7): said when this one kept none. A blocked
    run is exempt, and a record evidence_lines can't read is said there already."""
    if status == "blocked":
        return []
    try:
        rec = guard.evidence_record(record) if (record or "").strip() else None
    except (guard.Refused, TypeError, KeyError, AttributeError, ValueError, RecursionError):
        return []
    if rec and rec["video"]:
        return []
    return ["- **No video:** this reproduce run kept none (D6 rules 5 and 7), so its result rests on its screenshots "
            "and trace, if any."]


def main():
    import os
    result_path, issue, run_url, out_dir = sys.argv[1:5]
    out = pathlib.Path(out_dir)
    try:
        if not issue.isascii() or not issue.isdigit():
            raise Refused("bad issue number")
        result = json.loads(pathlib.Path(result_path).read_text())
        check(result)
        record = os.environ.get("EVIDENCE_MANIFEST", "")
        waiting = os.environ.get("PLAN_WAITING", "yes") != "no"
        evidence = guard.evidence_lines(record,
                                        {k: os.environ.get(f"EVIDENCE_{k.upper()}", "") for k in ("report", "video", "trace")},
                                        run_url, issue, guard.evidence_archive())
        runs = browser_runs(os.environ.get("BROWSER_RUNS"))
        # A run that never opened the browser has no video to miss.
        evidence = ([] if untried(result, runs) else video_flag(record, result["status"])) + list(evidence)
        knowledge = guard.knowledge_lines()
        # The spec is the one part that can be long: post the rest rather than lose the run, and the question's
        # marker only if it must (markers.fit's rule: a marker never costs a post). The knowledge record fits into
        # whatever is left, or stands aside (guard.fit_knowledge).
        for spec_text, marker in ((True, True), (False, True), (False, False)):
            body = guard.fit_knowledge(lambda k: comment(result, issue, run_url, evidence, spec_text, k, marker, waiting,
                                                         runs),
                                       knowledge)
            if len(body.encode()) <= guard.MAX_POST:
                break
        else:
            raise Refused(f"the comment would be {len(body.encode())} bytes (cap {guard.MAX_POST})")
    except (Refused, ValueError, OSError, KeyError, TypeError, AttributeError) as e:
        print(f"::error::reproduce output refused: {e}")
        return 1
    out.mkdir(parents=True, exist_ok=True)
    (out / "comment.md").write_text(body)
    nxt = "needs-input" if result["status"] == "not-reproduced" else "plan"
    (out / "next").write_text(nxt + "\n")
    print(f"reproduce: {result['status']}, next {nxt}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
