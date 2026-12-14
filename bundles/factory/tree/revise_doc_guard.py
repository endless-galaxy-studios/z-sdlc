"""Check a spec or plan revision before the factory pushes it (factory-revise-doc.yml, writer job).

Usage: python3 -I revise_doc_guard.py <bundle> <base> <result.json> <issue> <run-url> <out-dir> <stage> <merge-base> [<stats.json>]
       (REVISION, REVISION_LIMIT, DOCUMENT and DELIVERABLE in the environment)

<stage> is the document PR's: spec or plan. <base> is the PR's head the agent started from, <merge-base>
where the PR left main. DOCUMENT and DELIVERABLE are the PR's document and its ID, as the gate found them.
The result follows revise-doc.schema.json: a planning result (status, findings) plus a revision's
answers (summary, one response per request, verification, follow-ups). The PR keeps its title.

It applies the planning stage's own checks (implement_guard.py), so a revision can publish nothing a
plan run couldn't: commits in a straight line on <base>, only docs/ and the SDLC hygiene files, nothing
the guard refuses, the caps, no tokens; a result whose document path and findings pass the planning
rules; and the document is the PR's own, with its Approval Brief. On success it writes <out-dir>/head,
comment.md (the revision comment, with the App's factory-revise marker) and pr-body.md: the PR description
published again from the revised document's Approval Brief, since CD approves the document by merging the PR.
"""

import json
import os
import pathlib
import re
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import implement_guard as g  # noqa: E402

STAGES = ("spec", "plan")
REVISION_KEYS = ("summary", "responses", "verification", "follow_ups")


def check(result, stage):
    """The revision's own rules; its shape is revise-doc.schema.json's, which the agent step enforces."""
    if result["status"] not in ("awaiting-approval", "escalated"):
        raise g.Refused(f"nothing to publish for status {result['status']!r}")
    if not result["summary"].strip() or not result["responses"]:
        raise g.Refused("a revision needs a summary and a response to each request")
    for t in g.strings({k: result[k] for k in REVISION_KEYS}):
        if g.TOKEN.search(t):
            raise g.Refused("the result contains a credential-like string")
    # The planning stage's own rules for the rest: the document path, the findings.
    g.check_result({k: v for k, v in result.items() if k not in REVISION_KEYS}, stage, titled=False)


def main():
    bundle, base, result_path, issue, run_url, out_dir, stage, merge_base = sys.argv[1:9]
    stats_path = sys.argv[9] if len(sys.argv) > 9 else ""
    out = pathlib.Path(out_dir)
    try:
        if not re.fullmatch(r"[0-9a-f]{40}", base) or not re.fullmatch(r"[0-9a-f]{40}", merge_base) or not issue.isdigit():
            raise g.Refused("bad base, merge base or issue number")
        if stage not in STAGES:
            raise g.Refused(f"unknown document stage {stage!r}")
        revision, limit = int(os.environ["REVISION"]), int(os.environ["REVISION_LIMIT"])
        # Past the limit still runs (CD, 2026-12-13): only a revision below 1 is wrong.
        if revision < 1 or limit < 1:
            raise g.Refused(f"revision {revision} of {limit} isn't a revision")
        result = json.loads(pathlib.Path(result_path).read_text())
        # The document and its ID are the gate's, which the job knows: the agent doesn't return them.
        result = {**result, "document": os.environ.get("DOCUMENT", ""), "deliverable": os.environ.get("DELIVERABLE", "")}
        check(result, stage)
        head, paths = g.check_commits(bundle, base, g.DOC_STAGE_PATHS)
        # The document must be the PR's own, still there at the head.
        pr_paths = g.git_names(g.git("diff", "--name-only", "-z", "-M", merge_base, head, binary=True))
        present = g.git_names(g.git("diff", "--name-only", "-z", "-M", "--diff-filter=d", merge_base, head, binary=True))
        if result["document"] not in present:
            raise g.Refused(f"{result['document']} isn't a document this PR adds or changes")
        try:
            stats = json.loads(pathlib.Path(stats_path).read_text()) if stats_path else None
        except (OSError, ValueError):
            stats = None
        comment = g.revise_comment({**result, "status": "escalated" if result["status"] == "escalated" else "done"},
                                   revision, limit, run_url, paths, stats)
        # The revised document's Approval Brief, and the plan's gates and release, read as a plan run's publish
        # reads them, the release branch included.
        doc_text = g.git("show", f"{head}:{result['document']}")
        document = g.published_document(doc_text, stage)
        plan_gates, release = None, None
        if stage == "plan":
            branch = g.read_release_branch()
            plan_gates = g.plan_gate_lines(doc_text, g.read_catalog(), branch) or None
            release = g.release_line(doc_text, branch)
        body = g.pr_body({k: v for k, v in result.items() if k not in REVISION_KEYS}, issue, run_url, pr_paths, stage,
                         stats, present=present, plan_gates=plan_gates, release=release, document=document)
    except (g.Refused, ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError) as e:
        print(f"::error::{stage} revision refused: {e}")
        return 1
    out.mkdir(parents=True, exist_ok=True)
    (out / "head").write_text(head + "\n")
    (out / "comment.md").write_text(comment)
    (out / "pr-body.md").write_text(body)
    print(f"{stage} revision accepted: {head[:12]}, {len(paths)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
