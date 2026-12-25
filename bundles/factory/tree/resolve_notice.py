"""A resolve's comments on its PR (process/factory.md § Resolving conflicts), posted as the App.

Usage: python3 -I resolve_notice.py
         factory-revise.yml's writer job, in resolve mode: the run's outcome (below)
       python3 -I resolve_notice.py held <pr> <head> <merged> <why> [<next gate>]
         a hold (the revise gate's, or the conflict sweep's): the notice for that PR head and reason, once (a comment of
         the App's already carrying that head, held and why posts nothing). The sweep's are the holds its check found,
         and one it found at the dispatch
       python3 -I resolve_notice.py turn <pr> <head>
         the conflict sweep's notice that a PR past the resolves it starts in one run waits its turn, once per head: a
         factory-queued marker (kind conflict), never a resolve record, so it changes no resolve state
       python3 -I resolve_notice.py tried <pr> <head> [--run <id>]
         prints tried when the head was tried (its newest factory-resolve record of the App's isn't held or clean), or
         untried; any other outcome (exit non-zero: the PR's comments can't be read) says neither, and the sweep
         dispatches nothing. With --run (CD's dispatch of the sweep for one PR, which asks for a try whatever came
         before), only a start that run posted counts: a re-run of it after its dispatch finds that, and one whose
         dispatch failed doesn't
       python3 -I resolve_notice.py started <pr> <head> <merged> <conflicts.json> [<how many files in all>]
         the conflict sweep, as it dispatches a resolve: what conflicts, and that it's resolving, with the marker's
         started (and the sweep's run, GITHUB_RUN_ID), which makes the head tried however the run ends (one try per head)
       python3 -I resolve_notice.py skipped <why>
         print the line a revision's answer gives when it didn't merge a conflicted PR first (implement_guard.py
         MERGE_SKIPPED: dependency, manual, continuation)

What it posts, from the run's outcome:
- the resolve was done and its commits pushed: the guard's comment (COMMENT, base64), which says what the resolution
  chose and carries a factory-resolve marker, status resolved;
- the agent stopped, escalated (a decision for CD, or a check that wouldn't pass) or failed: why, and that nothing was
  pushed, with the marker, status escalated or failed;
- the merge left a dependency file in conflict, before any agent ran: that it's CD's to merge, with the marker, status
  escalated, why dependency;
- the default branch merges cleanly now: one line, with the marker's clean, which tried nothing.
A revision that merged first and stopped in its resolution (STOPPED=yes) posts the second, said as a revision's, with
a factory-replies marker that keeps its requests (REQUESTS) for the next revision: none was acted on, and CD needn't say
them again.
A marker makes this PR head tried (one try per head): only a new head, CD's continue or CD's dispatch tries it again.

Environment: GH_TOKEN (the App's issues and pull-requests token), GH_REPO, PR, RUN_URL, BASE (the PR's head the run
started from), MERGED (the default branch's commit merged in), DEFAULT_BRANCH, STATUS, BUNDLE, COMMENT, RESULT, CLEAN,
DEPENDENCY, WORKFLOWS, STOPPED, REQUESTS and CUTOFF (the gate's), GITHUB_RUN_ID.
"""

import base64
import json
import os
import pathlib
import re
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import implement_guard as guard  # noqa: E402
import json_lines  # noqa: E402
import markers  # noqa: E402

SHA = re.compile(r"[0-9a-f]{40}")


def marker(status, why=""):
    head, merged = os.environ.get("BASE", ""), os.environ.get("MERGED", "")
    if not SHA.fullmatch(head) or not SHA.fullmatch(merged):
        raise SystemExit("::error::resolve_notice.py: BASE and MERGED must be commits")
    return markers.marker("resolve", {"v": 1, "head": head, "merged": merged, "status": status,
                                      **({"why": why} if why else {})})


def body():
    """The comment to post, or None for none."""
    run_url = os.environ["RUN_URL"]
    default = os.environ.get("DEFAULT_BRANCH", "")
    if not guard.DEFAULT_BRANCH_NAME.fullmatch(default):
        raise SystemExit("::error::resolve_notice.py: no default branch name")
    merged = os.environ.get("MERGED", "")
    at = f"`{default}` at `{merged[:7]}`"
    footer = f"<sub>factory {'revise' if os.environ.get('STOPPED') == 'yes' else 'resolve'} · [run]({run_url})</sub>"
    if os.environ.get("CLEAN") == "yes":
        # Its marker says clean, which tried nothing: a later conflict on this head is tried again.
        return f"{marker('clean')}\nNothing to resolve: {at} merges into this PR cleanly now. {footer}\n"
    dependency = os.environ.get("DEPENDENCY", "")
    if dependency:
        return "\n".join([
            marker("escalated", "dependency"), "",
            f"**Not resolved:** merging {at} into this PR leaves a dependency file in conflict, "
            f"{guard.path_text(dependency)}. The factory doesn't merge one by hand: a lock file is regenerated, and the "
            f"stage's sandbox can't write one at the repository's root. Nothing was pushed, and the PR is still "
            f"conflicted: merge `{default}` into this branch yourself.", "", footer]) + "\n"
    status = os.environ.get("STATUS", "")
    if os.environ.get("BUNDLE") == "yes":
        # done for a code PR's resolve; awaiting-approval for a spec or plan PR's, which CD approves by merging.
        if status not in ("done", "awaiting-approval"):
            raise SystemExit(f"::error::resolve_notice.py: commits from a resolve that isn't done ({status!r})")
        return base64.b64decode(os.environ["COMMENT"]).decode("utf-8")
    if status not in ("escalated", "failed"):
        raise SystemExit(f"::error::resolve_notice.py: a resolve {status!r} with nothing to push")
    result = json.loads(os.environ["RESULT"])
    texts = [result.get("reason", ""), result.get("summary", "")] + [f[k] for f in result.get("findings", [])
                                                                       for k in ("location", "summary")] \
        + [f[k] for f in result.get("follow_ups", []) for k in ("title", "summary")]
    if any(guard.TOKEN.search(t or "") for t in texts):
        raise SystemExit("::error::resolve output contains a credential-like string; not posting")
    serious = [f for f in result.get("findings", []) if f["severity"] in ("critical", "major")]
    lead = "**Not revised: the merge stopped.**" if os.environ.get("STOPPED") == "yes" else "**Not resolved:**"
    head_markers = [marker(status)]
    stopped = os.environ.get("STOPPED") == "yes"
    kept = stopped and bool(os.environ.get("REQUESTS"))
    if kept:
        # A revision that stopped in its resolution keeps the requests it was given for the next revision of this PR
        # (reply_state.py's ledger, kept): consumed, so nothing acts on them before CD answers, never answered.
        import reply_state  # noqa: E402 -- only a stop needs the ledger's line
        head_markers.append(reply_state.ledger_line(os.environ["REQUESTS"], os.environ.get("CUTOFF", ""),
                                                    os.environ.get("GITHUB_RUN_ID", "0"), action="stopped"))
    lines = head_markers + ["", f"{lead} {guard.literal(result.get('reason') or result.get('summary') or '')}"]
    if serious:
        lines += ["", "### Open findings", ""]
        lines += [f"- **{f['severity'].capitalize()}** at {guard.literal(f['location'])}: {guard.literal(f['summary'])}"
                  for f in serious]
    # The external review it had once its rounds ran out: nothing is pushed, so this comment is where CD reads it.
    reviewed = guard.external_notice(result)[0]
    if reviewed:
        lines += ["", reviewed]
    # Work the review found outside this PR, as the guard's comment lists it when the resolve pushes.
    if result.get("follow_ups"):
        lines += ["", "### For later (file by hand if you want them)", ""] + guard.later(result["follow_ups"], "####")
    if stopped:
        # A revision that merged first and stopped in its resolution: CD's requests are kept, and wait for the decision
        # (a finding that says so) or for its cause to go (a check that wouldn't pass).
        decision = any(f["summary"].startswith("Decision for CD") for f in serious)
        needed = ("reply with the decision above (or request changes with it, or add `factory:revise`)" if decision else
                  "once the cause is gone, ask for the revision again (request changes, add `factory:revise`, or reply "
                  "that the factory should continue)")
        if kept:
            lines += ["", f"Nothing was pushed, and the PR is still conflicted with {at}. Your requests are kept: "
                          f"{needed}, and the next revision merges `{default}` first and answers them. Or resolve the "
                          f"conflict yourself. The conflict sweep doesn't try this PR head again on its own."]
        else:
            # The run that stopped didn't say which requests it had (REQUESTS): none could be kept.
            lines += ["", f"Nothing was pushed, and the PR is still conflicted with {at}. None of your requests was "
                          f"acted on, and the factory couldn't keep them: {needed}, with what you asked for, and the next "
                          f"revision merges `{default}` first and takes both. Or resolve the conflict yourself."]
    else:
        # CD's ways forward (process/factory.md § Resolving conflicts), by reply on this PR as the reply handler reads
        # it: a decision is a revision's request, and continue resolves again. Dispatching the resolve stays for a
        # state the handler reads first (factory:review-capped, say), where continue isn't offered.
        lines += ["", f"Nothing was pushed, and the PR is still conflicted with {at}. Reply on this PR with the "
                      f"decision, and a revision merges `{default}` in first and takes it; or, once the cause is gone, "
                      f"reply that the factory should continue, and it resolves again at `{default}`'s head (or "
                      f"dispatch the resolve); or resolve the conflict yourself. The conflict sweep doesn't try this "
                      f"PR head again on its own."]
    # Which knowledge files the run's agents opened (KNOWLEDGE, the agent job's record), as far as the post has room.
    return guard.fit_knowledge(lambda k: "\n".join(lines + ([""] + list(k) if k else []) + ["", footer]) + "\n",
                               guard.knowledge_lines())


# A hold's notice, by its reason: the conflict sweep tries again once the reason is gone, and CD may dispatch a resolve.
# The sweep runs at each merge into the default branch, at the end of each stage that writes a PR, and daily (a lift
# starts one too): NEXT says when, since nothing starts it the moment a hold ends.
NEXT = "at the next merge into `{default}`, when a factory stage next finishes, or its daily run"
HELD = {
    "gate": "Not resolved yet: this execution still has production gate {gate} to pass, and merging `{default}` in now "
            "would change the code the gates run on. The conflict sweep resolves it after the last gate, " + NEXT + ".",
    "halt": "Not resolved: the issue is under `factory:stop` or `factory:pause`. The conflict sweep resolves it once "
            "that's lifted.",
    "busy": "Not resolved yet: another revision of this PR is queued or running. The conflict sweep tries again after "
            "it ends, " + NEXT + ".",
    "continuation": "Not resolved yet: the factory carries this PR on from its current head (after a production gate, "
                    "or where a run stopped unfinished), and a merge now would strand that. The conflict sweep tries "
                    "again once that run has moved the PR on, " + NEXT + ".",
    "many": "Not resolved: merging `{default}` into this PR leaves more files in conflict than the factory resolves in "
            "one run. Merge `{default}` into this branch yourself.",
    "manual": "Not resolved: git stops merging `{default}` into this PR with no conflicted file to resolve (a directory "
              "one side moved while the other added to it). Merge `{default}` into this branch yourself.",
}
MAX_FILES = 10
# How many resolves the conflict sweep starts in one run, in words (open_work.py SWEEP_DISPATCHES, which a test holds
# this to).
TURNS = "two"


def post(pr, text):
    r = subprocess.run(["gh", "api", f"repos/{os.environ['GH_REPO']}/issues/{pr}/comments", "-f", f"body={text}"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(f"::error::posting the resolve's comment failed: {r.stderr.strip()[:300]}")
        return 1
    return 0


def records(pr, app_id):
    """The App's factory-resolve markers on the PR, oldest first. Raises SystemExit when they can't be read."""
    r = subprocess.run(["gh", "api", f"repos/{os.environ['GH_REPO']}/issues/{pr}/comments", "--paginate", "--jq",
                        ".[]"], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"::error::PR #{pr}'s comments couldn't be read: {r.stderr.strip()[:200]}")
    return [found for found in (markers.read(c, "resolve", app_id) for c in json_lines.parse(r.stdout)) if found]


def files(paths, total=0):
    """The files in conflict, the first MAX_FILES named; total, how many there are when paths was cut before."""
    if not paths:
        return "files git doesn't name"
    shown = ", ".join(guard.overlap_path(p) for p in paths[:MAX_FILES])
    more = max(total, len(paths)) - min(len(paths), MAX_FILES)
    return shown + (f" and {more} more" if more > 0 else "")


def held(pr, head, merged, why, gate=""):
    """The hold's notice, or None when this head's newest record already says it's held for this reason. The newest
    only: a head held, then started, then held again for the same reason gets the notice again, so its record says
    held, which the sweep tries once the hold clears."""
    app_id = int(guard.factory_settings.load()["app"]["user_id"])
    newest = ([m for m in records(pr, app_id) if m.get("head") == head] or [{}])[-1]
    if newest.get("status") == "held" and newest.get("why") == why:
        return None
    default = os.environ.get("DEFAULT_BRANCH", "")
    text = HELD[why].format(gate=gate or "(unknown: its plan or gates could not be read)",
                            default=default if guard.DEFAULT_BRANCH_NAME.fullmatch(default) else "the default branch")
    record = markers.marker("resolve", {"v": 1, "head": head, "merged": merged, "status": "held", "why": why})
    return f"{record}\n{text} <sub>factory resolve · [run]({os.environ['RUN_URL']})</sub>\n"


# A PR past the sweep's resolves for one run (open_work.py SWEEP_DISPATCHES), oldest PR first: it waits its turn.
TURN = ("Not resolved yet: the conflict sweep starts {turns} resolves at a time, the oldest PRs first, and this PR waits "
        "its turn. The next sweep checks it again and resolves it when its turn comes, " + NEXT + ".")


def turn(pr, head):
    """A PR's notice that it waits its turn, or None when one already says so for this head. Only a notice: its marker
    is factory-queued (kind conflict), never a resolve record, so it changes nothing the sweep, a resolve or the reply
    handler reads of the PR's resolves (one try per head; reply_state.conflicted), and the reply ledger's history cutoff
    passes over it (reply_state.only_a_wait)."""
    app_id = int(guard.factory_settings.load()["app"]["user_id"])
    r = subprocess.run(["gh", "api", f"repos/{os.environ['GH_REPO']}/issues/{pr}/comments", "--paginate", "--jq",
                        ".[]"], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"::error::PR #{pr}'s comments couldn't be read: {r.stderr.strip()[:200]}")
    for c in json_lines.parse(r.stdout):
        found = markers.read(c, "queued", app_id)
        if found and found.get("kind") == "conflict" and found.get("head") == head:
            return None
    default = os.environ.get("DEFAULT_BRANCH", "")
    text = TURN.format(turns=TURNS, default=default if guard.DEFAULT_BRANCH_NAME.fullmatch(default)
                       else "the default branch")
    record = markers.marker("queued", {"v": 1, "kind": "conflict", "pr": pr, "head": head})
    return f"{record}\n{text} <sub>factory conflict sweep · [run]({os.environ['RUN_URL']})</sub>\n"


def started(head, merged, paths, total=0):
    default = os.environ.get("DEFAULT_BRANCH", "")
    if not guard.DEFAULT_BRANCH_NAME.fullmatch(default):
        raise SystemExit("::error::resolve_notice.py: no default branch name")
    run = os.environ.get("GITHUB_RUN_ID", "")
    record = markers.marker("resolve", {"v": 1, "head": head, "merged": merged, "status": "started",
                                        **({"run": int(run)} if run.isdigit() else {})})
    return (f"{record}\n**Conflicts with `{default}` at `{merged[:7]}`** in {files(paths, total)}: the factory is merging "
            f"`{default}` in and resolving them. <sub>factory conflict sweep · [run]({os.environ['RUN_URL']})</sub>\n")


def main(argv):
    if argv[:1] == ["held"] and len(argv) in (5, 6) and argv[1].isdigit() and SHA.fullmatch(argv[2]) \
            and SHA.fullmatch(argv[3]) and argv[4] in HELD:
        text = held(int(argv[1]), argv[2], argv[3], argv[4], argv[5] if len(argv) == 6 else "")
        return post(int(argv[1]), text) if text else 0
    if argv[:1] == ["turn"] and len(argv) == 3 and argv[1].isdigit() and SHA.fullmatch(argv[2]):
        text = turn(int(argv[1]), argv[2])
        return post(int(argv[1]), text) if text else 0
    if argv[:1] == ["tried"] and len(argv) in (3, 5) and argv[1].isdigit() and SHA.fullmatch(argv[2]) \
            and (len(argv) == 3 or (argv[3] == "--run" and argv[4].isdigit())):
        # Said in a word, never by the exit: a failure of any kind (an unread record, a bad argument, an import) exits
        # non-zero, and that is neither.
        app_id = int(guard.factory_settings.load()["app"]["user_id"])
        found = records(int(argv[1]), app_id)
        if len(argv) == 5:
            # On any head: a re-run of every job reads the PR again, and its head may have moved since the run's start.
            hit = any(m.get("status") == "started" and m.get("run") == int(argv[4]) for m in found)
        else:
            newest = ([m for m in found if m.get("head") == argv[2]] or [{}])[-1]
            # As open_work.py's tried: a stop at a workflow, which the factory no longer makes, tried nothing.
            hit = newest.get("status") not in (None, "held", "clean") and newest.get("why") != "workflows"
        print("tried" if hit else "untried")
        return 0
    if argv[:1] == ["started"] and len(argv) in (5, 6) and argv[1].isdigit() and SHA.fullmatch(argv[2]) \
            and SHA.fullmatch(argv[3]) and all(a.isdigit() for a in argv[5:]):
        paths = json.loads(pathlib.Path(argv[4]).read_text())
        # Empty is a conflict git names no file for: its resolve has started, so its record is posted all the same.
        if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
            raise SystemExit("::error::resolve_notice.py started: <conflicts.json> isn't a list of paths")
        return post(int(argv[1]), started(argv[2], argv[3], paths, int(argv[5]) if len(argv) == 6 else 0))
    if argv[:1] == ["skipped"] and len(argv) == 2 and argv[1] in guard.MERGE_SKIPPED:
        print(guard.merge_skipped_line(argv[1]))
        return 0
    if argv:
        raise SystemExit(__doc__)
    text = body()
    if text is None:
        return 0
    return post(os.environ["PR"], text)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
