"""Check a spec or plan revision before the factory pushes it (factory-revise-doc.yml, writer job).

Usage: python3 -I revise_doc_guard.py <bundle> <base> <result.json> <issue> <run-url> <out-dir> <stage> <merge-base>
       (REVISION, REVISION_LIMIT, DOCUMENT and DELIVERABLE in the environment; KNOWLEDGE, the agent job's knowledge
       record, for the dropdown in both the comment and the body; MERGED and DEFAULT_BRANCH for a run that merged the
       default branch in: a resolve, with no REVISION, or a revision that merged first; PR_BODY, a file with the PR's
       description as it is now)

<stage> is the document PR's: spec or plan. <base> is the PR's head the agent started from, <merge-base>
where the PR left main. DOCUMENT and DELIVERABLE are the PR's document and its ID, as the gate found them.
The result follows revise-doc.schema.json: a planning result (status, findings) plus a revision's
answers (summary, one response per request, verification, follow-ups). The PR keeps its title.

It applies the planning stage's own checks (implement_guard.py), so a revision can publish nothing a
plan run couldn't: commits in a straight line on <base>, only docs/ and the SDLC hygiene files, nothing
the guard refuses, the caps, no tokens; a result whose document path and findings pass the planning
rules; and the document is the PR's own, with its Approval Brief. On success it writes <out-dir>/head,
comment.md (the revision comment, with the App's factory-revise marker) and pr-body.md: the PR description
published again from the revised document's Approval Brief, since CD approves the document by merging the PR. Its What
happened keeps what the description already told, then says what this run did, and when.

A run that merged the default branch in (MERGED, process/factory.md § Resolving conflicts) is held to the publish
guard's rule for a merge (implement_guard.check_commits) and its notes to git's conflicted files. A resolve (no
REVISION) answers no request and counts toward no revision: its comment is the resolve's (implement_guard.
resolve_comment). A revision that merged first says what the resolution chose before CD's requests. Either way the PR's
files are counted from <merged>, the PR's merge base now.
"""

import datetime
import json
import os
import pathlib
import re
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import external_review  # noqa: E402
import implement_guard as g  # noqa: E402

STAGES = ("spec", "plan")
REVISION_KEYS = ("summary", "responses", "verification", "follow_ups")
SHA = re.compile(r"[0-9a-f]{40}")


def told(result, title, body_path, today=None):
    """The description's What happened after this run: the lines it already held, then this run's own."""
    try:
        before = g.told_before(pathlib.Path(body_path).read_text(encoding="utf-8")) if body_path else []
    except (OSError, UnicodeDecodeError):
        before = []
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    own = g.story([{"when": today.isoformat(), "what": f"{title}: {result['summary']}"}])
    # A re-run after the description was published finds this run's line there.
    return before + [line for line in own if line not in before]


def check(result, stage, resolve_only=False, merged=False):
    """The revision's own rules; its shape is revise-doc.schema.json's, which the agent step enforces. A resolve
    (resolve_only) answers no request, and publishes only when the document is ready for approval again; only a run that
    merged lists what its resolutions kept."""
    if result["status"] not in (("awaiting-approval",) if resolve_only else ("awaiting-approval", "escalated")):
        raise g.Refused(f"nothing to publish for status {result['status']!r}")
    if resolve_only:
        if not result["summary"].strip() or result["responses"]:
            raise g.Refused("a resolve needs a summary, and answers no request")
    elif not result["summary"].strip() or not result["responses"]:
        raise g.Refused("a revision needs a summary and a response to each request")
    if result.get("resolve") and not merged:
        raise g.Refused("only a run that merged the default branch lists what its resolutions kept")
    for t in g.strings({k: result.get(k) for k in REVISION_KEYS + ("resolve",)}):
        if g.TOKEN.search(t):
            raise g.Refused("the result contains a credential-like string")
    # The planning stage's own rules for the rest: the document path, the findings.
    g.check_result({k: v for k, v in result.items() if k not in REVISION_KEYS + ("resolve",)}, stage, titled=False)


def main():
    bundle, base, result_path, issue, run_url, out_dir, stage, merge_base = sys.argv[1:9]
    out = pathlib.Path(out_dir)
    try:
        if not re.fullmatch(r"[0-9a-f]{40}", base) or not re.fullmatch(r"[0-9a-f]{40}", merge_base) or not issue.isdigit():
            raise g.Refused("bad base, merge base or issue number")
        if stage not in STAGES:
            raise g.Refused(f"unknown document stage {stage!r}")
        merged = os.environ.get("MERGED", "")
        if merged and not SHA.fullmatch(merged):
            raise g.Refused("bad MERGED SHA")
        resolve_only = bool(merged) and not os.environ.get("REVISION")
        revision = limit = 0
        if not resolve_only:
            revision, limit = int(os.environ["REVISION"]), int(os.environ["REVISION_LIMIT"])
            # Past the limit still runs (CD, 2026-12-13): only a revision below 1 is wrong.
            if revision < 1 or limit < 1:
                raise g.Refused(f"revision {revision} of {limit} isn't a revision")
        default_branch = os.environ.get("DEFAULT_BRANCH", "")
        if merged and not g.DEFAULT_BRANCH_NAME.fullmatch(default_branch):
            raise g.Refused("no default branch name (DEFAULT_BRANCH)")
        result = json.loads(pathlib.Path(result_path).read_text())
        # The document and its ID are the gate's, which the job knows: the agent doesn't return them.
        result = {**result, "document": os.environ.get("DOCUMENT", ""), "deliverable": os.environ.get("DELIVERABLE", "")}
        check(result, stage, resolve_only, bool(merged))
        head, paths = g.check_commits(bundle, base, g.DOC_STAGE_PATHS, merged or None, may_merge=True)
        made = [] if merged else g.default_merges(head, base)
        later = g.later_merges(head, base) if merged else made
        # The default branch's commit the PR leaves it at now, when this run merged it in: the job's merge, or the
        # revision's own because CD asked.
        newest = later[-1][2] if later else merged
        if made and not g.DEFAULT_BRANCH_NAME.fullmatch(default_branch):
            raise g.Refused("no default branch name (DEFAULT_BRANCH)")
        resolution = None
        if newest:
            # What the PR brings to the default branch, as merged, stays the stage's own: git can carry this PR's edit
            # to a path the default branch moved a document to, beside the conflict it resolved.
            brought = g.git_names(g.git("diff", "--name-only", "-z", "--no-renames", newest, head, binary=True))
            outside = sorted(p for p in brought if not p.startswith(g.DOC_STAGE_PATHS))
            if outside:
                raise g.Refused(f"{outside[0]}: a planning stage may only change {', '.join(g.DOC_STAGE_PATHS)}")
            merge_base = newest
        if merged:
            auto, conflicted = g.auto_merge(base, merged)
            g.check_resolve_notes(result, conflicted)
            resolution = {"merge": g.git("rev-list", "--first-parent", "--reverse", head, f"^{base}").split()[0],
                          "merged": merged, "conflicted": conflicted, "default_branch": default_branch,
                          "pr_head": base}
        # The document must be the PR's own, still there at the head.
        pr_paths = g.git_names(g.git("diff", "--name-only", "-z", "-M", merge_base, head, binary=True))
        present = g.git_names(g.git("diff", "--name-only", "-z", "-M", "--diff-filter=d", merge_base, head, binary=True))
        if result["document"] not in present:
            raise g.Refused(f"{result['document']} isn't a document this PR adds or changes")
        # An optional MCP service this run went without (MCP_SOFT, the agent job's frozen check): in both. Known gap: the
        # PR body is rebuilt from the revised brief, so it names only the services this revision went without; a miss
        # noted by the planning run that opened the PR isn't carried over (that run's session state is gone by now). The
        # comment above it on the PR still has it.
        # The external review's words are the comment's in full, and one line in the body, which keeps the planning run's
        # and earlier revisions' own while they fit.
        whole, soft = g.run_notes(result)
        earlier = external_review.carried(os.environ.get("PR_BODY", ""), g.external_notice(result))
        body_notes = ["\n\n".join(n for n in (soft, e) if n) for e in (*earlier, "")]
        # The run's knowledge dropdown in both: the comment keeps it, the body shows the latest run's.
        if resolve_only:
            r = resolution
            comment = g.with_notes(lambda notes: g.fit_knowledge(
                lambda k: g.resolve_comment({**result, "status": "done"}, run_url, paths, r["merge"], merged,
                                            r["conflicted"], default_branch, pr_head=base, knowledge=k,
                                            notes=notes, newest=newest),
                g.knowledge_lines()), (whole, soft))
        else:
            if os.environ.get("MERGE_SKIPPED", "") not in ("",) + tuple(g.MERGE_SKIPPED):
                raise g.Refused("bad MERGE_SKIPPED")
            ledger = g.revision_ledger(result, resolution["merge"] if resolution else g.own_start(base, made))
            comment = g.with_notes(lambda notes: g.fit_knowledge(
                lambda k: g.revise_comment({**result, "status": "escalated" if result["status"] == "escalated" else "done"},
                                           revision, limit, run_url, paths, ledger=ledger, knowledge=k,
                                           resolution=resolution, skipped=os.environ.get("MERGE_SKIPPED", ""),
                                           notes=notes, brought_in=(default_branch, newest) if made else None),
                g.knowledge_lines()), (whole, soft))
        # The revised document's Approval Brief, and the plan's gates and release, read as a plan run's publish
        # reads them, the release branch included.
        doc_text = g.git("show", f"{head}:{result['document']}")
        document = g.published_document(doc_text, stage)
        plan_gates, release = None, None
        if stage == "plan":
            branch = g.read_release_branch()
            plan_gates = g.plan_gate_lines(doc_text, g.read_catalog(), branch) or None
            release = g.release_line(doc_text, branch)
        story = told(result, f"Merged {default_branch} in" if resolve_only else g.revision_count(revision, limit),
                     os.environ.get("PR_BODY", ""))
        body = g.with_notes(lambda notes: g.fit_knowledge(
            lambda lines: g.pr_body({k: v for k, v in result.items() if k not in REVISION_KEYS + ("resolve",)}, issue, run_url,
                                    pr_paths, stage, present=present, plan_gates=plan_gates, release=release,
                                    document=document, knowledge=lines, notes=notes, told=story),
            g.knowledge_lines(g.BODY_KNOWLEDGE)), body_notes)
        # Refused before anything is pushed: a post GitHub won't take would leave the push without its record.
        for name, text in (("comment", comment), ("description", body)):
            if len(text.encode()) > g.MAX_POST:
                raise g.Refused(f"the {name} would be {len(text.encode())} bytes (cap {g.MAX_POST})")
    except (g.Refused, ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError) as e:
        print(f"::error::{stage} revision refused: {e}")
        return 1
    out.mkdir(parents=True, exist_ok=True)
    (out / "head").write_text(head + "\n")
    (out / "comment.md").write_text(comment)
    (out / "pr-body.md").write_text(body)
    print(f"{stage} {'resolve' if resolve_only else 'revision'} accepted: {head[:12]}, {len(paths)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
