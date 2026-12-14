"""Check an implement run's output before the factory pushes it (factory-implement.yml, writer job).

Usage: python3 -I implement_guard.py <bundle> <base-sha> <result.json> <issue-number> <run-url> <out-dir> [<stage> [<stats.json>]]

<stage> is implement (the default) or execute, which publish code; revise, which adds commits to an open
factory code PR (the base is the PR's head; REVISION, REVISION_LIMIT and, for an execution PR, PLAN and
NEXT_GATE in the environment) and renders the revision comment instead of a PR body; or
plan or spec, which publish a
document for CD to approve by merging: those may touch only docs/ and the discipline parking lots, return `awaiting-approval` with
the document path, and reference the issue (`Refs #n`) rather than close it; or split, the same for a split
record: status `split`, whose parts are the split record's parts table at the head, which must follow the split
rules and match the catalog rows there (catalog.py reads both). A document stage's deliverable ID is the one the
job reserved, in DELIVERABLE: the agent doesn't return it.

Runs on a GitHub-hosted runner, in a fresh checkout of the default branch at <base-sha>, so nothing
the agent touched runs here: a bundle carries objects and refs only, never config or hooks. Refuses:
- a bundle that doesn't verify, or whose commits don't sit on <base-sha> as a straight line (no
  merges), or with no commits or too many;
- any commit touching the factory's own control files or the agents' configuration (refused(): the
  workflows, CODEOWNERS, the factory's settings and scripts, .claude/, CLAUDE.md, .mcp.json, the factory's
  process docs and the knowledge that governs agents), a lockfile the run couldn't install from, or, while
  production deploys execution PRs, what the production tier lists as infrastructure. Every other path
  reaches a draft, where CI and GitHub's required code-owner review decide;
- symlinks and submodules; a file version over the size cap, in any commit (unless the file was
  already over it on the base: the SDLC changelog); patches over the size cap; token-shaped strings
  in any file version's bytes, any path, or any commit's message or author; a file name that isn't UTF-8;
- a result that breaks the output rules its schema can't state (which statuses publish, a gate only at a gate
  stop, an escalation only with a serious finding), or carries token-shaped strings;
- a code PR's brief that leaves a required section empty, names an unsafe path, or runs far past its word
  budget; a plan or spec whose Approval Brief is missing or empty, or a document this run didn't change.

The result's shape (its fields, types, enums and caps) is its schema's alone: the agent step passes the schema
with `--json-schema`, the CLI refuses an output that breaks it and makes the agent return it again, and the
action fails the step when none conforms, so no result reaches this guard otherwise (README § PR descriptions).

On success it fetches the commits to refs/factory/head and writes <out-dir>/head (the commit SHA),
<out-dir>/title and <out-dir>/pr-body.md. Every refusal is printed as ::error:: and exits 1.

MOVED_FROM, when set, is the base the agent worked on, before the writer replayed its commits onto <base-sha>, the
default branch's tip (factory_branch.sh onto: a workflow changed there during the run). The guard then checks them
again on the new base, and the PR's agent record says they moved.

The PR body follows ops/sdlc/templates/pr_description_template.md. A code PR's is rendered from the
result's `brief` fields in a fixed order, and agent text is literal: one line per field, every ASCII
punctuation mark escaped outside `code spans`, so only this script makes headings, lists and the
collapsed agent record. A plan's or spec's is the document's own Approval Brief as committed (a split's, its
split record), the text CD approves by merging, with markers, mentions and refs neutralized; this script adds
the lines around it: what merging does, the plan's gates, open findings, and the agent record. A document
whose brief is missing or empty is refused, whatever the run's status: a run that stops at its review cap
(escalated) writes its brief first, and its PR lists the open findings above it. <stats.json> is the run's
cost, turns and models, read from the runtime's record in the agent job; without it the record says they
weren't recorded.

Browser evidence (ops/sdlc/process/factory.md D6 rule 7): evidence.py's record from the agent job, in EVIDENCE_MANIFEST,
and the IDs of the artifacts the job uploaded, in EVIDENCE_REPORT, EVIDENCE_VIDEO and EVIDENCE_TRACE. The guard builds
every link itself, from <run-url> and an ID, and the archive path from factory.json's `evidence.archive`. The agent's
captions are text like every other field; a record that doesn't check turns the section into one line saying so.

Where to look (ops/sdlc/process/factory.md § Where to look): factory.json's `review.focus` rules, read from
the factory.json beside this script (the default branch's), flag changed files. A code PR's body lists them
over the whole PR, from where it leaves the checkout; a continued execution's segment also gets its own
list in <out-dir>/focus.md for the gate stop's comment, and a revision's comment lists its own. Rules that
don't load turn the lists off with a line saying so, rather than costing the run.
"""

import fnmatch
import json
import os
import pathlib
import re
import subprocess
import sys
import unicodedata

# The shared catalog reader sits beside this script, in the base checkout (never the agent's tree).
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import catalog  # noqa: E402
import settings as factory_settings  # noqa: E402

MAX_COMMITS = 20
MAX_FILES = 40
MAX_DIFF_BYTES = 550_000
MAX_BLOB_BYTES = 200_000
TOKEN = re.compile(r"sk-ant-|gh[pousr]_[A-Za-z0-9_]{20}|github_pat_|ctx7sk|-----BEGIN [A-Z ]*PRIVATE KEY-----")
SYMLINK, GITLINK = "120000", "160000"
# What no factory run changes, whatever the stage (z-sdlc process/factory.md, D2): the factory's own control files and
# the agents' configuration, at any depth. Compared case-folded: on a case-insensitive checkout (macOS, Windows)
# .Claude/ is .claude/. Everything else reaches a draft, where CI and CD's required review decide.
# - .github/: the workflows, CODEOWNERS and the factory's settings and scripts, this guard included.
# - .claude/, CLAUDE.md, CLAUDE.local.md, .mcp.json: what Claude Code loads into every run (factory_branch.sh switch and
#   resume_state.py restore lay the default branch's copies over a branch, so a branch's own would never run anyway).
# - CODEOWNERS wherever GitHub reads it, and the factory's process docs.
CONTROL_DIRS = {".github", ".claude"}
CONTROL_FILES = {"codeowners", "claude.md", "claude.local.md", ".mcp.json"}
CONTROL_PREFIXES = ("ops/sdlc/process/factory",)
# The knowledge that routes agents or governs how they work, talk, are tiered, prompted and budgeted, and how their work
# is security-reviewed (z-sdlc process/factory.md, Enablement step 9). Every other knowledge YAML is agent-writable on
# purpose (SDLC hygiene), with CD's PR review as the control; these never are.
GOVERNING_KNOWLEDGE = tuple("ops/sdlc/knowledge/" + name for name in (
    "agent-context-map.yaml",
    "architecture/agent-communication-protocol.yaml",
    "architecture/agent-orchestration-patterns.yaml",
    "architecture/knowledge-management-methodology.yaml",
    "architecture/model-tier-strategy.yaml",
    "architecture/prompt-engineering-patterns.yaml",
    "architecture/token-economics.yaml",
    "architecture/security-review-taxonomy.yaml",
))
# The lockfiles the profiles install from (npm, pnpm, uv, NuGet). The job installs them before the agent starts and
# no stage's sandbox reaches a package registry, so a run that changes one never installed or tested it.
LOCKFILES = {"package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "uv.lock", "packages.lock.json"}
NUGET_LOCK = re.compile(r"^packages\..+\.lock\.json$")
# D4 rule 13's fallback: with no release branch, a deploy gate deploys the execution PR's head, and on a Compose host a
# restart doesn't rebuild. What the host builds or runs production from stays CD's: the production tier lists it
# (production/config.json, deny_deploy_paths, which the deploy operation refuses too), and the guard refuses it in a
# factory commit. Glob patterns on the whole path, as the deploy operation matches them (* also matches /).
TIER_CONFIG = pathlib.Path(__file__).resolve().parent / "production" / "config.json"


def fallback_paths():
    """The tier's deploy-refused patterns when the project deploys execution PRs (no release.branch), else none. A
    project with no production tier has no gates, so nothing to refuse."""
    try:
        release = read_release_branch()
    except (OSError, ValueError) as e:
        raise Refused(f"can't read factory.json's release setting: {e}")
    if release or not TIER_CONFIG.is_file():
        return ()
    try:
        patterns = json.loads(TIER_CONFIG.read_text()).get("deny_deploy_paths", [])
    except (OSError, ValueError, AttributeError) as e:
        raise Refused(f"can't read the production tier's deny_deploy_paths ({TIER_CONFIG.name}): {e}")
    if not isinstance(patterns, list) or not all(isinstance(p, str) for p in patterns):
        raise Refused("the production tier's deny_deploy_paths isn't a list of patterns")
    return tuple(p for p in patterns if p)


def refused(path, infrastructure=()):
    """Why no factory run may change path, or None."""
    folded = fold(path)
    parts = folded.split("/")
    if any(part in CONTROL_DIRS for part in parts) or parts[-1] in CONTROL_FILES or folded.startswith(CONTROL_PREFIXES) \
            or folded in GOVERNING_KNOWLEDGE:
        return "the factory's or the agents' own configuration"
    if parts[-1] in LOCKFILES or NUGET_LOCK.match(parts[-1]):
        return "a lockfile, which no stage can install from (its sandbox reaches no package registry)"
    match = next((p for p in infrastructure if fnmatch.fnmatchcase(path, p)), None)
    if match:
        return f"what production runs from ({match}): with execution-PR deploys it stays CD's (D4 rule 13)"
    return None


# Where to look (factory.json review.focus). Line patterns read whole lines: the patch cap bounds them, and
# the patterns are CD's. A shown path is cut to MAX_SHOWN_PATH characters, and a body or comment over
# MAX_POST bytes is refused before anything is pushed (GitHub's cap is 65,536 characters; bytes, because
# a revision's comment and a segment's list travel base64-encoded in one environment variable).
FOCUS_SETTINGS = pathlib.Path(__file__).resolve().parent / "factory.json"
MAX_SHOWN_PATH = 300
MAX_POST = 60_000
FOCUS_PATH_KEYS = ("paths", "except")
FOCUS_LINE_KEYS = ("added", "removed", "changed")
FOCUS_KEYS = {"name", "why", "tier", *FOCUS_PATH_KEYS, *FOCUS_LINE_KEYS}
FOCUS_TIERS = ("medium", "high")
MAX_FOCUS_RULES = 30


def fold(path):
    """A path as a case- and normalization-insensitive filesystem sees it (APFS, NTFS): canonical caseless
    matching, NFD(casefold(NFD(path)))."""
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", path).casefold())


GATE_ID = re.compile(r"^G[1-9][0-9]?$")


CATALOG = ".github/factory/production/ops.json"


def read_catalog():
    """The operations catalog's text, or None for a project without a production tier (D4: the tier and its
    catalog are the project's own, and the factory bundle doesn't install them)."""
    path = pathlib.Path(CATALOG)
    return path.read_text() if path.exists() else None


def plan_gate_lines(plan_text, catalog_text, release_branch=""):
    """The plan's production gates, checked against the operations catalog (gates.py), as PR body lines.
    A plan whose gates break the rules is refused here, before CD is asked to approve it. Without a catalog
    (catalog_text None) the project has no production tier, so a plan may have no gates: CD gates run
    through the production broker too. A release gate (a `**Release:**` line) needs a release branch
    (factory.json's release.branch, D4 rule 13): without one, a deploy is a gate's operation."""
    import gates  # noqa: E402 (beside this file)
    try:
        found = gates.parse_gates(plan_text)
    except gates.Invalid as e:
        raise Refused(f"the plan's production gates break the rules: {e}") from None
    if catalog_text is None:
        if found:
            raise Refused(f"the plan has production gates ({', '.join(g['id'] for g in found)}), but this project "
                          f"has no production tier ({CATALOG}), which every gate runs through, CD's included")
        return []
    catalog = gates.load_catalog(catalog_text)
    # A release gate without a release branch first: the broker's own support (check_gates) comes after it.
    for g in found:
        if g["release"] and not release_branch:
            raise Refused(f"{g['id']} is a release gate, but this project's production doesn't follow a release "
                          "branch (factory.json's release.branch): there, a deploy is a gate's operation")
    errors = gates.check_gates(found, catalog)
    if errors:
        raise Refused("the plan's production gates break the rules: " + "; ".join(errors)[:600])
    lines = []
    for g in found:
        if g["release"]:
            checks = ", ".join(f"`{s['op']}`" for s in (g["block"] or {}).get("steps", []))
            lines.append(f"- **{g['id']}: {literal(g['title'])}.** A release: the factory opens a release PR into "
                         f"`{escape(release_branch)}` at this gate, and merging it deploys. The production runner then "
                         f"checks production serves it{', then runs ' + checks if checks else ''}; it can't roll back. "
                         f"Why: {literal(g['release'])}")
            continue
        if g["block"] is None:
            lines.append(f"- **{g['id']}: {literal(g['title'])}.** You run its runbook, then approve the gate run.")
            continue
        ops = ", ".join(f"`{s['op']}`" for s in g["block"]["steps"])
        rb = ", ".join(f"`{s['op']}`" for s in g["block"].get("rollback", [])) or "none"
        lines.append(f"- **{g['id']}: {literal(g['title'])}.** The production runner runs {ops}; rollback: {rb}.")
    return lines


CODE_STAGES = ("implement", "execute")
DOC_STAGES = ("plan", "spec", "split")
SPLIT_DOC = re.compile(r"^docs/current_work/planning/(d\d+)_[a-z0-9_]+_split\.md$")
DOC_PREFIX = "docs/"
# What a document stage may change: its documents, and the discipline parking lots agents write to.
DOC_STAGE_PATHS = (DOC_PREFIX, "ops/sdlc/disciplines/", "ops/sdlc/knowledge/", "ops/sdlc/process/sdlc_changelog.md")
# SDLC files future agents read: every change to one is named in the PR (Review focus).
SDLC_HYGIENE = ("ops/sdlc/disciplines/", "ops/sdlc/knowledge/")
# Writer markers around the follow-up checklist; factory-follow-ups.yml parses between them.
FOLLOW_UPS_OPEN, FOLLOW_UPS_CLOSE = "<!-- factory-follow-ups v1 -->", "<!-- /factory-follow-ups -->"
DELIVERABLE = re.compile(r"^D\d+[a-z]?$")
# The PR brief. Its caps per field live in the stage's schema, which the CLI enforces at generation; the total
# is measured against the template's target, and refused only far past it.
REVISE_ACTIONS = {"done": "Done", "declined": "Declined", "needs-your-call": "Needs your call"}
WORD_TARGET = {"plan": 450, "spec": 450, "split": 450, "implement": 500, "execute": 500}
WORD_LIMIT_FACTOR = 2
TIERS = ("low", "medium", "high")
SAFE_PATH = re.compile(r"^[A-Za-z0-9_.@+-]+(?:/[A-Za-z0-9_.@+-]+)*$")
# A path in the brief's reading list, which renders only inside one code span (and is checked with exists()): the
# names projects really use, such as a wiki page with spaces or an ampersand, or a Next.js route folder,
# `app/(group)/[id]/page.tsx`. Single spaces inside a segment only, never a backtick, and no `.` or `..` segment.
_BRIEF_SEGMENT = r"[A-Za-z0-9_.@+~&()\[\]-]+(?: [A-Za-z0-9_.@+~&()\[\]-]+)*"
BRIEF_PATH = re.compile(rf"{_BRIEF_SEGMENT}(?:/{_BRIEF_SEGMENT})*")
# The PR body's heading over brief.user_changes, unless factory.json's review.user_changes_heading names another.
USER_CHANGES_HEADING = "What changes for users"
PUNCT = re.compile(r"([!-/:-@\[-`{-~])")
CODE_SPAN = re.compile(r"`([^`]{1,200})`")
# Control characters, and characters that reorder or hide text in what GitHub shows.
INVISIBLE = re.compile(r"[\x00-\x08\x0e-\x1b\x7f\u202a-\u202e\u2066-\u2069]")
MODEL = re.compile(r"^claude-[a-z0-9.-]{1,60}$")
# The deliverable's documents, lite (sdlc-lite/, moved to completed/) or full tier (specs/, planning/, results/).
LITE_DOC = re.compile(r"^docs/current_work/(?:sdlc-lite/(?:completed/)?|specs/|planning/|results/)"
                      r"d\d+[a-z]?_[a-z0-9_]+_(plan|result|spec)\.md$")


class Refused(Exception):
    pass


def git(*args, binary=False):
    """git with hooks and fsmonitor off; raises on failure."""
    out = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", *args],
                         capture_output=True, check=False)
    if out.returncode:
        raise Refused(f"git {' '.join(args[:2])} failed: {out.stderr.decode(errors='replace').strip()[:300]}")
    return out.stdout if binary else out.stdout.decode()


def path_regex(pattern, beneath=True):
    """A CODEOWNERS path pattern as a regex: `beneath` also covers everything under a directory, as an
    owned line does."""
    anchored = pattern.startswith("/") or "/" in pattern.strip("/")
    body = pattern.strip("/")
    regex, i = "", 0
    while i < len(body):
        if body.startswith("**/", i):
            regex, i = regex + "(?:.*/)?", i + 3
        elif body.startswith("**", i):
            regex, i = regex + ".*", i + 2
        elif body[i] == "*":
            regex, i = regex + "[^/]*", i + 1
        elif body[i] == "?":
            regex, i = regex + "[^/]", i + 1
        else:
            regex, i = regex + re.escape(body[i]), i + 1
    suffix = "(?:/.*)?$" if beneath else "$"
    return re.compile(("^" if anchored else "^(?:.*/)?") + regex + suffix)


def case_collisions(commits, changed):
    """Refuse a changed path that aliases another on a case- or normalization-insensitive checkout (macOS
    APFS, Windows): two names in one commit's tree, files or the directories above them, that fold to the
    same name, where one is a changed path or a directory above one. Checked out there, one lands in the
    other (.Claude/settings.local.json inside .claude/). Every commit: each can be checked out."""
    touched = set()
    for path in changed:
        parts = path.split("/")
        touched.update("/".join(parts[:i]) for i in range(1, len(parts) + 1))
    for sha in commits:
        raw = git("ls-tree", "-r", "-z", "--name-only", sha, binary=True)
        seen = {}
        for name in filter(None, raw.decode("utf-8", errors="surrogateescape").split("\0")):
            parts = name.split("/")
            for i in range(1, len(parts) + 1):
                prefix = "/".join(parts[:i])
                seen.setdefault(fold(prefix), set()).add(prefix)
        for group in seen.values():
            if len(group) > 1 and group & touched:
                first, second = sorted(group)[:2]
                raise Refused(f"{first} and {second} are the same path on a case-insensitive checkout "
                              f"(macOS, Windows); the factory never adds one beside the other")


def strings(value):
    """Every string in a JSON value, at any depth."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)
    elif isinstance(value, dict):
        for v in value.values():
            yield from strings(v)


def check_extras(result, stage):
    """Add-ons and follow-ups (code stages): one-line titles, and an add-on that says what it is and names its
    files."""
    if stage not in CODE_STAGES:
        return
    for i, f in enumerate(result["follow_ups"], 1):
        if not f["title"].strip() or "\n" in f["title"]:
            raise Refused(f"follow-up F{i} has an empty or multi-line title")
    for a in result["add_ons"]:
        if not a["what"].strip() or not a["paths"]:
            raise Refused("an add-on needs what it is and the files it changed")


def check_add_on_paths(result, paths, stage):
    """Every add-on names only files this PR changes."""
    if stage not in CODE_STAGES:
        return
    for a in result["add_ons"]:
        for path in a["paths"]:
            if path not in paths:
                raise Refused(f"add-on {a['what'][:40]!r} names {path[:80]!r}, which this PR doesn't change")


def brief_words(brief):
    return sum(len(s.split()) for s in strings(brief))


def check_brief(brief, stage):
    """A code PR's description sections (ops/sdlc/templates/pr_description_template.md): every section a PR needs
    filled (the schema allows an empty one), safe paths, and the word budget. A plan's or spec's description is the
    document's own Approval Brief (approval_brief())."""
    missing = [name for name, filled in (
        ("problem", brief["problem"].strip()),
        ("decisions", brief["decisions"] and all(d["choice"].strip() for d in brief["decisions"])),
        ("scope.tackled", any(s.strip() for s in brief["scope"]["tackled"])),
        ("risk.why", brief["risk"]["why"].strip()),
        ("risk.undo", brief["risk"]["undo"].strip()),
        ("review_focus", any(s.strip() for s in brief["review_focus"])),
        ("verification", any(s.strip() for s in brief["verification"])),
        ("how_it_works", brief["how_it_works"].strip()),
        ("files", brief["files"]),
        ("scope_integrity", brief["scope_integrity"].strip()),
    ) if not filled]
    if brief["risk"]["tier"] not in TIERS:
        missing.append("risk.tier")
    if missing:
        raise Refused(f"the PR brief leaves {', '.join(missing)} empty")
    for f in brief["files"]:
        if not BRIEF_PATH.fullmatch(f["path"]) or {".", ".."} & set(f["path"].split("/")):
            raise Refused(f"brief.files has a path this check won't render: {f['path'][:80]!r}")
    words, limit = brief_words(brief), WORD_TARGET[stage] * WORD_LIMIT_FACTOR
    if words > limit:
        raise Refused(f"the PR brief is {words} words (target {WORD_TARGET[stage]}, limit {limit})")


def check_revise_result(result, plan="", next_gate=""):
    """A revision's result: something to report, and no tokens. A
    revision of an execution PR (<plan>, the plan it executes) that leaves nothing open for CD may stop before
    the plan's next gate this PR hasn't passed (<next_gate>), as the execute stage does: awaiting-approval,
    naming that gate."""
    if result["status"] not in ("done", "escalated", "awaiting-approval"):
        raise Refused(f"nothing to publish for revise status {result['status']!r}")
    if not result["summary"].strip() or not result["responses"]:
        raise Refused("a revision needs a summary and a response to each request")
    for t in strings(result):
        if TOKEN.search(t):
            raise Refused("the result contains a credential-like string")
    serious = any(f["severity"] in ("critical", "major") for f in result["findings"])
    if (result["status"] == "escalated") != serious:
        raise Refused("escalated if and only if a critical or major finding is open")
    if result["status"] == "awaiting-approval":
        if not plan:
            raise Refused("only a revision of an execution PR stops at a production gate")
        if not next_gate or result["gate"] != next_gate:
            raise Refused(f"a revision stops only before the plan's next gate ({next_gate or 'none left'}), "
                          f"not {result['gate']!r}")
        if any(r["action"] == "needs-your-call" for r in result["responses"]):
            raise Refused("a revision that leaves a request for CD's call doesn't stop at a gate (that is done)")
    elif result["gate"]:
        raise Refused("only a revision stopped at a production gate names a gate")


def revision_count(revision, limit):
    """'Revision 2 of 3', or past the limit, which never refuses one (CD, 2026-12-13): 'Revision 4, past the usual 3'."""
    return f"Revision {revision} of {limit}" if revision <= limit else f"Revision {revision}, past the usual {limit}"


def revisions_left(revision, limit):
    """The footer's count: how many are left before the limit, or that more still run past it."""
    if revision < limit:
        return f" ({limit - revision} left)"
    return " (past the revision limit: it still runs, and the PR is marked factory:escalated)"


def revise_comment(result, revision, limit, run_url, paths, stats=None, flags=(), focus_error="", evidence=()):
    """The revision comment on the PR. The writer's marker opens it; factory-revise.yml counts them.
    `flags` is focus_flags() over this revision's commits; `focus_error` says why the rules didn't load."""
    lines = [f"<!-- factory-revise: {revision} -->", "",
             f"**{revision_count(revision, limit)}:** {literal(result['summary'])}", ""]
    if result["status"] == "escalated":
        lines += [f"**Escalated:** {literal(result['reason'])} The open findings are below.", ""]
    if result["status"] == "awaiting-approval":
        lines += [f"**Stopped before production gate {escape(result['gate'])}.** The work before it is done and nothing "
                  "is open for you, so the factory asks for the gate: the gate tracker on this PR shows the request. "
                  "Approve its gate run when you want it to run; to change the code first, request changes again.", ""]
    lines += ["### What you asked for", ""]
    for i, r in enumerate(result["responses"], 1):
        lines.append(f"{i}. **{literal(r['request'])}**: {REVISE_ACTIONS[r['action']]}. {literal(r['note'])}")
    if focus_error:
        lines += ["", "### Where to look", ""] + focus_off(focus_error)
    elif flags:
        lines += ["", "### Where to look", "",
                  "The files this revision changes that the project's review rules flag (found by the factory, "
                  "not the agent):", ""] + focus_bullets(flags)
    if result["verification"]:
        lines += ["", "### How it was verified", ""] + bullets(result["verification"])
    if evidence:
        lines += ["", "### Browser evidence", ""] + list(evidence)
    serious = [f for f in result["findings"] if f["severity"] in ("critical", "major")]
    minor = [f for f in result["findings"] if f["severity"] == "minor"]
    if serious:
        lines += ["", "### Open findings", ""]
        lines += [f"- **{f['severity'].capitalize()}** at {literal(f['location'])}: {literal(f['summary'])}" for f in serious]
    if result["follow_ups"]:
        lines += ["", "### For later (file by hand if you want them)", ""]
        lines += [f"- **{literal(f['title'])}**: {literal(f['summary'])}" for f in result["follow_ups"]]
    orch = result["orchestrator"]
    record = [f"- **Review rounds:** {orch['review_rounds']}; agents: {literal(', '.join(orch['agents'])) or 'none'}",
              f"- **Models and cost:** {run_stats(stats) or 'not recorded'}",
              f"- **Files changed in this revision:** {len(paths)}"] + [f"  - {path_text(p)}" for p in paths[:20]]
    if minor:
        record += ["", "**Open minor findings**", ""] + [f"- {literal(f['location'])}: {literal(f['summary'])}" for f in minor]
    lines += ["", "<details><summary>Agent record</summary>", ""] + record + ["", "</details>", "",
              f"<sub>factory revise · [run]({run_url}) · request changes again for another revision"
              f"{revisions_left(revision, limit)}</sub>"]
    return "\n".join(lines) + "\n"


def check_split(result):
    """A split result: a split record for this deliverable."""
    m = SPLIT_DOC.match(result.get("document") or "")
    if not m or m.group(1) != str(result.get("deliverable", "")).lower():
        raise Refused("a split needs its split record at docs/current_work/planning/dNN_name_split.md, for its deliverable")


def check_split_docs(result, read, spec_exists=lambda path: pathlib.Path(path).is_file()):
    """The split's parts: the split record's parts table at the head, which follows the split rules and agrees
    with the catalog there. `read` returns a file's text at the head; `spec_exists` says whether a reused spec is
    approved (on the default branch, this checkout). Returns the parts, which the PR lists and CD approves by
    merging: the same table factory-split.yml files from."""
    try:
        parts = catalog.split_parts(read(result["document"]))
        catalog.check_parts(result["deliverable"], parts)
    except (KeyError, ValueError) as e:
        raise Refused(f"split parts: {e}")
    for t in strings(parts):
        if TOKEN.search(t):
            raise Refused("the split record's parts table contains a credential-like string")
    for p in parts:
        if p["spec"] and not spec_exists(p["spec"]):
            raise Refused(f"{p['part']} reuses {p['spec']}, which isn't an approved spec on the default branch")
    try:
        rows = catalog.catalog_rows(read("docs/_index.md"))
        parent = result["deliverable"]
        if parent not in rows:
            raise Refused(f"the catalog has no row for {parent}")
        missing = [p["part"] for p in parts if p["part"] not in catalog.ids(rows[parent]["Depends on"])]
        if missing:
            raise Refused(f"the catalog's {parent} row doesn't depend on its parts {missing}")
        for p in parts:
            row = rows.get(p["part"])
            if row is None:
                raise Refused(f"the catalog has no row for {p['part']}")
            if catalog.ids(row["Depends on"]) != p["depends_on"]:
                raise Refused(f"the catalog's {p['part']} row doesn't depend on {p['depends_on']}")
    except (KeyError, ValueError) as e:
        raise Refused(f"split documents: {e}")
    return parts


APPROVAL_BRIEF = "## Approval Brief"
# The plan templates' line under the brief, which they hold before the brief is written: "[N] rounds".
REVIEW_LINE = "**Review:**"
FENCE = re.compile(r"^ {0,3}(```|~~~)")
RULE = re.compile(r"^ {0,3}([-*_])(?: *\1){2,} *$")
# A template's placeholder, such as `[deliverable ID]`: square brackets not followed by a link's `(`.
PLACEHOLDER = re.compile(r"\[[^\]\n]+\](?!\()")


def approval_brief(text):
    """A plan's or spec's Approval Brief, as committed, for its PR description: the section the skills write and count
    (`## Approval Brief` to the next `## ` heading), without the template's guidance (a quote before its first
    heading) or a closing rule, and with its headings one level up, so its `###` sections are the PR's `##` ones. A
    brief with nothing but its headings, the template's guidance quote and lines that still hold a placeholder (its
    summary line and its Review line) isn't written yet, and is refused like a missing one, at every status: an
    escalated run writes its brief before it stops at its review cap."""
    lines, section = text.split("\n"), None
    for line in lines:
        if section is None:
            if line.startswith(APPROVAL_BRIEF):
                section = []
        elif line.startswith("## "):
            break
        else:
            section.append(line)
    while section and (not section[0].strip() or section[0].lstrip().startswith(">")):
        section.pop(0)
    while section and (not section[-1].strip() or RULE.match(section[-1])):
        section.pop()
    if not any(line.strip() and not line.lstrip().startswith(("#", ">", REVIEW_LINE)) and not PLACEHOLDER.search(line)
               for line in section or ()):
        raise Refused("the document's Approval Brief is missing or empty, and it is the PR description CD approves")
    out, fenced = [], False
    for line in section:
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced and re.match(r"#{3,6} ", line):
            line = line[1:]
        out.append(line)
    return "\n".join(out)


def split_record(text):
    """A split record, as committed, for its PR description: everything below its title."""
    lines = text.split("\n")
    if lines and lines[0].startswith("# "):
        lines = lines[1:]
    return "\n".join(lines).strip("\n")


def published_document(text, stage):
    """The committed document's part a document PR publishes (a split record, or a plan's or spec's Approval Brief),
    with escape()'s neutralizing of markers, mentions and refs, and no control or bidi characters: a closing keyword
    would close an issue on merge, and a marker would be read as the factory's."""
    section = split_record(text) if stage == "split" else approval_brief(text)
    if TOKEN.search(section):
        raise Refused("the document's published section contains a credential-like string")
    return "\n".join(INVISIBLE.sub("", escape(line)) for line in section.split("\n"))


def check_result(result, stage="implement", titled=True):
    """The result's own rules. titled=False for a document revision, whose PR keeps its title."""
    # A code stage that stops before its time limit, or for factory:pause, publishes what it committed (unfinished.py).
    publishable = ("done", "escalated", "unfinished") if stage in CODE_STAGES else ("split",) if stage == "split" \
        else ("awaiting-approval", "escalated")
    if stage == "execute":
        # Stopped before a production gate (design rule D4): the work so far opens or extends the PR.
        publishable += ("awaiting-approval",)
    if result["status"] not in publishable:
        raise Refused(f"nothing to publish for status {result['status']!r} at the {stage} stage")
    gate = result.get("gate", "")
    if stage == "execute" and result["status"] == "awaiting-approval":
        if not GATE_ID.fullmatch(gate):
            raise Refused("an execution stopped at a gate needs the gate's ID (G1, G2, ...)")
    elif gate:
        raise Refused("only an execution stopped at a production gate names a gate")
    if result.get("questions"):
        raise Refused(f"a {result['status']} result carries questions")
    if stage in DOC_STAGES:
        document = result["document"]
        if not document.startswith(DOC_PREFIX) or not document.endswith(".md") \
                or not SAFE_PATH.fullmatch(document) or {".", ".."} & set(document.split("/")):
            raise Refused("a document result needs a docs/*.md path")
        if not DELIVERABLE.fullmatch(result["deliverable"]):
            raise Refused("a document stage needs its reserved deliverable ID (Dnn)")
        # Its PR publishes the document's own Approval Brief, so the document is the stage's: a plan run that also
        # marks the approved spec Ready changes that spec too.
        if stage in ("plan", "spec") and not document.endswith(f"_{stage}.md"):
            raise Refused(f"a {stage} result names its {stage} (docs/..._{stage}.md), not {document[:80]!r}")
    if titled and (not result["title"].strip() or "\n" in result["title"]):
        raise Refused("the PR title is empty or multi-line")
    if stage in CODE_STAGES:
        check_brief(result["brief"], stage)
    check_extras(result, stage)
    if stage == "split":
        check_split(result)
    for t in strings(result):
        if TOKEN.search(t):
            raise Refused("the result contains a credential-like string")
    serious = any(f["severity"] in ("critical", "major") for f in result["findings"])
    if result["status"] == "escalated" and not serious:
        raise Refused("an escalated result lists no critical or major finding")
    if result["status"] == "unfinished" and not result["reason"].strip():
        raise Refused("an unfinished result says nothing of what is left (its reason)")
    if result["status"] in ("done", "awaiting-approval") and serious:
        raise Refused(f"a {result['status']} result lists a critical or major finding (that is escalated)")


def grows_a_large_file(base, path, size):
    """A file already over the blob cap on the base (the SDLC changelog, 750 KB) may still change: its
    new versions stay within the base size plus the patch cap, which bounds the growth anyway. A file
    under the cap on the base that crosses it is still refused, however small the change."""
    if not path:
        return False
    found = subprocess.run(["git", "cat-file", "-s", f"{base}:{path}"], capture_output=True, text=True)
    if found.returncode != 0:
        return False
    old = int(found.stdout)
    return old > MAX_BLOB_BYTES and size <= old + MAX_DIFF_BYTES


def check_commits(bundle, base, allowed_prefix=None):
    git("bundle", "verify", bundle)
    git("fetch", "--no-tags", "--quiet", bundle, "HEAD:refs/factory/head")
    head = git("rev-parse", "--verify", "refs/factory/head^{commit}").strip()
    git("merge-base", "--is-ancestor", base, head)
    commits = git("rev-list", f"{base}..{head}").split()
    if not commits:
        raise Refused("the bundle has no new commits")
    if len(commits) > MAX_COMMITS:
        raise Refused(f"{len(commits)} commits (cap {MAX_COMMITS})")
    if git("rev-list", "--min-parents=2", f"{base}..{head}").strip():
        raise Refused("the commits include a merge")
    # Every commit, not only the final tree: each is pushed and each can be checked out.
    paths = set()
    for sha in commits:
        raw = git("diff-tree", "-r", "-z", "--no-renames", "--root", "--no-commit-id", sha, binary=True)
        fields = raw.split(b"\0")
        for meta, path in zip(fields[0::2], fields[1::2]):
            if not meta:
                continue
            new_mode = meta.decode().split()[1]
            try:
                name = path.decode()
            except UnicodeDecodeError:
                raise Refused("a changed file's name isn't UTF-8")
            if new_mode in (SYMLINK, GITLINK):
                raise Refused(f"{name}: symlinks and submodules aren't allowed")
            paths.add(name)
    infrastructure = fallback_paths()
    for path in sorted(paths):
        why = refused(path, infrastructure)
        if why:
            raise Refused(f"{path}: {why}; the factory never changes it")
    case_collisions(commits, paths)
    if allowed_prefix:
        allowed = (allowed_prefix,) if isinstance(allowed_prefix, str) else tuple(allowed_prefix)
        outside = [path for path in sorted(paths) if not path.startswith(allowed)]
        if outside:
            raise Refused(f"{outside[0]}: this stage may only change {' or '.join(allowed)}")
    if len(paths) > MAX_FILES:
        raise Refused(f"{len(paths)} files changed (cap {MAX_FILES})")
    # Every object the push would carry (commits with all their headers, trees with their names,
    # every file version including ones a later commit deletes): blobs size-capped, and the raw bytes
    # of all of them scanned. diff-tree --binary encodes binary contents and log formats skip extra
    # headers, so only the raw objects show everything.
    objects = [o.split(" ", 1) for o in git("rev-list", "--objects", f"{base}..{head}").split("\n") if o]
    shas = [o[0] for o in objects]
    names = {o[0]: o[1] for o in objects if len(o) == 2}
    raw = subprocess.run(["git", "cat-file", "--batch"], input=("\n".join(shas) + "\n").encode(),
                         capture_output=True, check=True).stdout
    pos = 0
    while pos < len(raw):
        header_end = raw.index(b"\n", pos)
        sha, kind, size = raw[pos:header_end].decode().split(" ")
        size = int(size)
        body = raw[header_end + 1:header_end + 1 + size]
        pos = header_end + 1 + size + 1
        if kind == "blob" and size > MAX_BLOB_BYTES and not grows_a_large_file(base, names.get(sha), size):
            raise Refused(f"a file version is {size} bytes (cap {MAX_BLOB_BYTES})")
        if TOKEN.search(body.decode("latin-1")):
            raise Refused(f"a {kind} contains a credential-like string")
    # Each commit's patch (binary contents included) and message, not just the final diff.
    total = 0
    for sha in commits:
        patch = git("diff-tree", "-p", "--binary", "--no-color", "--no-ext-diff", "--no-textconv", "-U0",
                    "--root", "--no-commit-id", sha, binary=True)
        total += len(patch)
        for line in patch.decode("utf-8", errors="replace").split("\n"):
            if line.startswith("+") and not line.startswith("+++") and TOKEN.search(line):
                raise Refused(f"commit {sha[:12]} adds a credential-like string")
        if TOKEN.search(git("log", "-1", "--format=%an%n%ae%n%cn%n%ce%n%B", sha)):
            raise Refused(f"commit {sha[:12]}'s message or author contains a credential-like string")
    if total > MAX_DIFF_BYTES:
        raise Refused(f"the commits' patches are {total} bytes (cap {MAX_DIFF_BYTES})")
    return head, sorted(paths)


def focus_rules(settings):
    """factory.json's review.focus, checked and compiled; [] when the project has none. A rule flags a
    changed file that matches one of its `paths` (CODEOWNERS patterns; a directory covers everything
    beneath it) and none of its `except` patterns, and, when it has line regexes, whose diff adds
    (`added`), removes (`removed`) or does either to (`changed`) a matching line. A rule with paths and
    line regexes needs both to match; it needs at least one of them."""
    review = settings.get("review", {})
    if not isinstance(review, dict) or any(k not in ("focus", "user_changes_heading") and not k.startswith("_")
                                           for k in review):
        raise Refused("factory.json review may hold only focus and user_changes_heading (and _ notes)")
    rules = review.get("focus", [])
    if not isinstance(rules, list) or len(rules) > MAX_FOCUS_RULES:
        raise Refused(f"factory.json review.focus must be a list of at most {MAX_FOCUS_RULES} rules")
    out = []
    for n, rule in enumerate(rules, 1):
        where = f"factory.json review.focus rule {n}"
        if not isinstance(rule, dict) or not set(rule) <= FOCUS_KEYS:
            raise Refused(f"{where}: an object with only {', '.join(sorted(FOCUS_KEYS))}")
        name, why, tier = rule.get("name"), rule.get("why"), rule.get("tier", "")
        if not isinstance(name, str) or not 0 < len(name.strip()) <= 40:
            raise Refused(f"{where}: name must be 1 to 40 characters")
        if not isinstance(why, str) or not 0 < len(why.strip()) <= 160:
            raise Refused(f"{where}: why must be 1 to 160 characters")
        if tier not in ("",) + FOCUS_TIERS:
            raise Refused(f"{where}: tier must be {' or '.join(FOCUS_TIERS)}, or left out")
        compiled = {"name": name.strip(), "why": why.strip(), "tier": tier}
        for key in FOCUS_PATH_KEYS:
            patterns = rule.get(key, [])
            if not isinstance(patterns, list) or not all(
                    isinstance(p, str) and re.fullmatch(r"[^\s#\[\]\\!]{1,200}", p) for p in patterns):
                raise Refused(f"{where}: {key} must be CODEOWNERS patterns, without spaces, #, [, ], \\ or !")
            # An except pattern covers what's beneath it only when it says so (a trailing / or /**): `tests.py`
            # must not leave out a directory of that name.
            compiled[key] = [path_regex(p, key == "paths" or p.endswith("/")) for p in patterns]
        for key in FOCUS_LINE_KEYS:
            pattern = rule.get(key, "")
            if not isinstance(pattern, str) or len(pattern) > 500:
                raise Refused(f"{where}: {key} must be a regex of at most 500 characters")
            if pattern:
                try:
                    compiled[key] = re.compile(pattern)
                except (re.error, OverflowError, RecursionError) as e:
                    raise Refused(f"{where}: {key} isn't a regex ({e})")
        if not compiled["paths"] and not any(k in compiled for k in FOCUS_LINE_KEYS):
            raise Refused(f"{where}: needs paths, or one of added, removed and changed")
        out.append(compiled)
    return out


def read_release_branch():
    """factory.json's release.branch from the default branch's settings: the branch production deploys from,
    or "" when production follows the execution PRs' gates (D4 rule 13)."""
    branch = ((factory_settings.load(FOCUS_SETTINGS).get("release") or {}).get("branch") or "").strip()
    if branch and not re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", branch):
        raise Refused(f"factory.json's release.branch isn't a branch name: {branch!r}")
    return branch


def release_line(plan_text, branch):
    """A plan's release, as (branch, why) for the PR body, or None. A Release section in a project whose
    production doesn't follow a release branch is refused: there, production steps are gates."""
    import gates  # noqa: E402 (beside this file)
    try:
        why = gates.parse_release(plan_text)
    except gates.Invalid as e:
        raise Refused(f"the plan's Release section: {e}") from None
    if why and not branch:
        raise Refused("the plan has a Release section, but this project's production doesn't follow a release "
                      "branch (factory.json's release.branch): its production steps are gates")
    return (branch, why) if why else None


def read_focus_rules():
    """review.focus from FOCUS_SETTINGS: the default branch's, in every writer job."""
    return focus_rules(factory_settings.load(FOCUS_SETTINGS))


def user_changes_heading(settings):
    """factory.json's review.user_changes_heading, or the default: a project whose own words for the people its
    product serves differ (its PR template's heading) names them here. One short plain line, since the writer job
    prints it as a heading: letters, digits, spaces and plain punctuation, with no Markdown."""
    review = settings.get("review") or {}
    heading = review.get("user_changes_heading", USER_CHANGES_HEADING) if isinstance(review, dict) \
        else USER_CHANGES_HEADING
    if not isinstance(heading, str) or not re.fullmatch(r"(?:[^\W_]|[,.'’&()/:;!?-])(?:[^\W_]|[ ,.'’&()/:;!?-]){0,58}"
                                                        r"(?:[^\W_]|[,.'’&()/:;!?-])", heading) or "  " in heading:
        raise Refused("factory.json review.user_changes_heading must be one plain line of 2 to 60 letters, digits, "
                      "single spaces and plain punctuation")
    return heading


def read_user_changes_heading():
    """review.user_changes_heading from FOCUS_SETTINGS: the default branch's, in every writer job."""
    return user_changes_heading(factory_settings.load(FOCUS_SETTINGS))


def publish_user_changes_heading():
    """read_user_changes_heading(), or the default when factory.json or the setting doesn't load: like the focus
    rules, a publish never fails on it. The project's CI runs read_user_changes_heading() on its own factory.json,
    so a bad heading fails the PR that adds it."""
    try:
        return read_user_changes_heading()
    except (Refused, OSError, ValueError):
        return USER_CHANGES_HEADING


def git_names(raw):
    """NUL-separated file names from git. The agent's are UTF-8 (check_commits refuses others); a name from
    an earlier commit that isn't shows with replacement characters."""
    return [name.decode("utf-8", errors="replace") for name in raw.split(b"\0") if name]


def diff_changes(start, head):
    """(net, touched, moved): the files the net diff from <start> to <head> changes (a move as both its
    names), every file a commit in start..head touched, and each moved file's new name -> old name."""
    net = git_names(git("diff", "--name-only", "-z", "--no-renames", start, head, binary=True))
    touched = git_names(git("log", "--no-merges", "--no-renames", "--name-only", "-z", "--format=",
                            f"{start}..{head}", binary=True))
    fields = git("diff", "--raw", "-z", "-M", "--no-abbrev", start, head, binary=True).split(b"\0")
    moved, i = {}, 0
    while i < len(fields):
        status = fields[i].split()[-1:] if fields[i].startswith(b":") else []
        if status and status[0].startswith(b"R"):
            old, new = git_names(fields[i + 1] + b"\0" + fields[i + 2])
            moved[new] = old
            i += 3
        else:
            i += 2 if status else 1
    return net, touched, moved


def changed_lines(start, head, path, old=None):
    """The lines one file's diff adds and removes from <start> to <head>. For a move (its old name given)
    the two versions are compared directly, so only what the move changed counts. --text, so a NUL byte
    can't hide a file's lines; literal pathspecs, because the agent chose the names."""
    which = [f"{start}:{old}", f"{head}:{path}"] if old else [start, head, "--", path]
    patch = git("--literal-pathspecs", "diff", "-U0", "--text", "--no-color", "--no-ext-diff", "--no-textconv",
                "--no-renames", *which, binary=True).decode("utf-8", errors="replace")
    added, removed, files, hunks = [], [], 0, False
    for line in patch.split("\n"):
        if line.startswith("diff "):
            # The file's own section only: a directory replaced by a file brings the directory's entries after it.
            files, hunks = files + 1, False
            if files > 1:
                break
        elif line.startswith("@@"):
            hunks = True
        elif hunks and line.startswith("+"):
            added.append(line[1:])
        elif hunks and line.startswith("-"):
            removed.append(line[1:])
    return added, removed


def selects(rule, path):
    """Whether a path is in a rule's scope: one of its paths (any, when it has none) and none of its excepts."""
    return ((not rule["paths"] or any(rx.match(path) for rx in rule["paths"]))
            and not any(rx.match(path) for rx in rule["except"]))


def look_here(rules, net, lines, touched=(), moved=None):
    """[(rule, [(path, note)])] in the rules' order, files in diff order. `lines(path, as_move)` gives the
    file's (added, removed) in the net diff, for a moved file's new name with as_move only what the move
    changed. A rule reads a move as one when both its names are in the rule's scope; otherwise the new name's
    lines count as added and the old name's as removed, so code moved into or out of a scope is read in full.
    A file a commit touched that the net diff doesn't change has no lines, so only rules without line
    regexes flag it, noted as changed and changed back."""
    moved = moved or {}
    origin = {old: new for new, old in moved.items()}
    back = sorted(set(touched) - set(net))
    seen, flags = {}, []
    for rule in rules:
        hits = []
        for path in list(net) + back:
            if not selects(rule, path):
                continue
            if any(k in rule for k in FOCUS_LINE_KEYS):
                if path in back:
                    continue
                partner = moved.get(path) or origin.get(path)
                as_move = partner is not None and selects(rule, partner)
                if as_move and path in origin:
                    continue  # the move is read under its new name
                if (path, as_move) not in seen:
                    seen[path, as_move] = lines(path, as_move)
                added, removed = seen[path, as_move]
                if not any(rule[k].search(line) for k, side in (("added", added), ("removed", removed),
                                                                ("changed", added + removed))
                           if k in rule for line in side):
                    continue
            hits.append((path, "changed and changed back" if path in back else ""))
        if hits:
            flags.append((rule, hits))
    return flags


def focus_flags(rules, start, head):
    """The files from <start> to <head> the rules flag."""
    if not rules:
        return []
    net, touched, moved = diff_changes(start, head)
    return look_here(rules, net, lambda path, as_move: changed_lines(start, head, path, as_move and moved[path]),
                     touched, moved)


def escape(text):
    """Agent text in a PR body: no markers, no @mentions, and no #refs (a closing keyword before one
    would close that issue on merge). The guard adds the one `Fixes #<issue>` itself."""
    text = text.replace("<!--", "&lt;!--")
    text = re.sub(r"@(?=[A-Za-z0-9])", "@\u200b", text)
    text = re.sub(r"(?i)\bGH-(?=\d)", "GH\u200b-", text)
    text = re.sub(r"/issues/(?=\d)", "/issues/\u200b", text)
    return re.sub(r"#(?=\d)", "#\u200b", text)


def literal(text):
    """Agent text as one line of literal markdown: escape()'s neutralizing, whitespace collapsed,
    control and bidi characters dropped, and every ASCII punctuation mark backslash-escaped outside
    `code spans`. Nothing in it can start a heading, list, table, fence, HTML block or link."""
    text = " ".join(INVISIBLE.sub("", escape(text)).split())
    out, pos = [], 0
    for m in CODE_SPAN.finditer(text):
        out += [PUNCT.sub(r"\\\1", text[pos:m.start()]), m.group(0)]
        pos = m.end()
    return "".join(out + [PUNCT.sub(r"\\\1", text[pos:])])


def bullets(items, prefix="- "):
    return [prefix + literal(x) for x in items if x.strip()]


def path_text(path):
    """A changed file's path: a code span when it's plain; otherwise every punctuation mark escaped (the
    agent chose the name, and a backtick would open or end a span) and every character outside printable
    ASCII shown as its code point (an invisible or lookalike one would make it read as another file). A long
    one is cut in the middle."""
    if len(path) > MAX_SHOWN_PATH:
        path = path[:MAX_SHOWN_PATH // 2] + "[...]" + path[-(MAX_SHOWN_PATH // 2):]
    if SAFE_PATH.fullmatch(path):
        return f"`{path}`"
    text = "".join(c if " " <= c <= "~" else f"[U+{ord(c):04X}]" for c in path)
    return PUNCT.sub(r"\\\1", escape(text))


def focus_bullets(flags, prefix="- "):
    """One line per flagging rule: its name, tier, why it matters and every file it flags."""
    out = []
    for rule, hits in flags:
        why = f"{rule['tier']} risk: {literal(rule['why'])}" if rule["tier"] else literal(rule["why"])
        files = ", ".join(path_text(path) + (f" ({note})" if note else "") for path, note in hits)
        out.append(f"{prefix}**{literal(rule['name'])}** ({why}): {files}")
    return out


def focus_off(error, prefix="- "):
    """The line that says the project's rules didn't load, so nothing was checked."""
    return [f"{prefix}**Where to look is off:** the project's review rules didn't load ({literal(error)}). "
            "Fix `factory.json`'s `review.focus` on the default branch; nothing here was checked against them."]


def focus_tier(flags):
    """The highest tier among the rules that flag a file the net diff changes, or ''."""
    tiers = [rule["tier"] for rule, hits in flags if rule["tier"] and any(not note for _, note in hits)]
    return max(tiers, key=TIERS.index) if tiers else ""


def run_stats(stats):
    """Cost, turns and models from the agent job's record of the run, or None."""
    if not isinstance(stats, dict):
        return None
    cost, turns = stats.get("cost"), stats.get("turns")
    models = [m for m in stats.get("models") or [] if isinstance(m, str) and MODEL.match(m)]
    if not isinstance(cost, (int, float)) or isinstance(cost, bool) or cost < 0 or not models:
        return None
    turns = f"; {turns} turns" if isinstance(turns, int) and not isinstance(turns, bool) else ""
    return f"{', '.join(models)}; ${cost:.2f} at API rates{turns}"


EVIDENCE_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(png|webm|zip)")
EVIDENCE_KINDS = {"png": "screenshot", "webm": "video", "zip": "trace"}
RUN_URL = re.compile(r"https://[A-Za-z0-9.-]+/[A-Za-z0-9_.-]+/([A-Za-z0-9_.-]+)/actions/runs/([0-9]+)")
ARCHIVE_ROOT = re.compile(r"/[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*")
ARTIFACT_ID = re.compile(r"[0-9]{1,20}")
# The Browser evidence section's share of a PR body or comment (MAX_POST is the whole): past it, the manifest lines
# give way to one line pointing at the report, so evidence never costs the run.
MAX_EVIDENCE = 12_000


def evidence_record(text):
    """evidence.py's record, checked, with what its kept files say was kept (report, video, trace: which uploads it
    made). Raises Refused."""
    try:
        rec = json.loads(text)
    except ValueError:
        raise Refused("the evidence record isn't JSON")
    if not isinstance(rec, dict) or not {"files", "dropped"} <= set(rec) \
            or set(rec) - {"files", "dropped", "video_in_report", "issue", "run"} \
            or not all(isinstance(rec.get(k, 0), int) and not isinstance(rec.get(k, 0), bool) for k in ("issue", "run")) \
            or not isinstance(rec.get("video_in_report", False), bool) \
            or not isinstance(rec["files"], list) or not isinstance(rec["dropped"], list) \
            or len(rec["files"]) > 30 or len(rec["dropped"]) > 21:
        raise Refused("the evidence record isn't evidence.py's")
    texts = []
    for f in rec["files"]:
        if not isinstance(f, dict) or set(f) != {"file", "step", "shows", "bug"} \
                or not isinstance(f["file"], str) or not EVIDENCE_FILE.fullmatch(f["file"]) \
                or not isinstance(f["step"], int) or isinstance(f["step"], bool) or not 1 <= f["step"] <= 999 \
                or not isinstance(f["shows"], str) or not 0 < len(f["shows"]) <= 300 or not isinstance(f["bug"], bool):
            raise Refused("an evidence entry isn't evidence.py's")
        texts.append(f["shows"])
    for d in rec["dropped"]:
        if not isinstance(d, dict) or set(d) != {"file", "why"} or not all(isinstance(d[k], str) for k in d) \
                or len(d["file"]) > 80 or len(d["why"]) > 300:
            raise Refused("a dropped-evidence entry isn't evidence.py's")
        texts += [d["file"], d["why"]]
    suffixes = {f["file"].rsplit(".", 1)[-1] for f in rec["files"]}
    rec = {**rec, "report": bool(rec["files"]), "video": "webm" in suffixes, "trace": "zip" in suffixes}
    if rec.get("video_in_report") and not rec["video"]:
        raise Refused("the evidence record isn't evidence.py's")
    for t in texts:
        try:
            t.encode("utf-8")
        except UnicodeEncodeError:
            raise Refused("the evidence record has text that isn't UTF-8")
        if TOKEN.search(t):
            raise Refused("the evidence record contains a credential-like string")
    return rec


def evidence_archive():
    """factory.json's evidence.archive (the default branch's): the root the archive keeps runs under, or ''."""
    try:
        root = (factory_settings.load(FOCUS_SETTINGS).get("evidence") or {}).get("archive") or ""
    except (OSError, ValueError, AttributeError):
        return ""
    return root.rstrip("/") if isinstance(root, str) and ARCHIVE_ROOT.fullmatch(root.rstrip("/") or "x") else ""


def evidence_lines(text, ids, run_url, issue, archive=""):
    """The Browser evidence lines for a PR body or a revision comment: [] when the run left none."""
    if not (text or "").strip():
        return []
    try:
        rec = evidence_record(text)
    except (Refused, TypeError, KeyError, AttributeError, ValueError, RecursionError) as e:
        why = e if isinstance(e, Refused) else "the evidence record isn't evidence.py's"
        return [f"- Not shown: {why}. The run's artifacts still hold what was uploaded."]
    if not rec["files"] and not rec["dropped"]:
        return []
    links, inside = [], rec.get("video_in_report", False)
    for key, label in (("report", "report, with the video" if inside else "report"), ("video", "video"),
                       ("trace", "Playwright trace")):
        if rec[key] and not (key == "video" and inside):
            ident = str(ids.get(key) or "")
            links.append(f"[{label}]({run_url}/artifacts/{ident})" if ARTIFACT_ID.fullmatch(ident)
                         else f"{label} (its upload failed)")
    lines = []
    if links:
        has = "the video, the screenshots" if inside else "the screenshots"
        lines.append(f"- **From this run, kept 90 days:** {', '.join(links)}. The report has {has} and what each "
                     f"shows.")
        m = RUN_URL.fullmatch(run_url)
        if archive and m:
            keeps = "the report" + ("" if inside or not rec["video"] else " and the video")
            lines.append(f"- **After that:** the archive keeps {keeps}, at `{archive}/{m.group(1)}/{issue}/{m.group(2)}/`"
                         + (" (the trace isn't kept)" if rec["trace"] else ""))
    entries = []
    for f in sorted(rec["files"], key=lambda f: (f["step"], f["file"])):
        bug = " **Shows the bug.**" if f["bug"] else ""
        kind = EVIDENCE_KINDS[f["file"].rsplit(".", 1)[-1]]
        entries.append(f"- Step {f['step']}, `{f['file']}` ({kind}): {literal(f['shows'])}{bug}")
    for d in rec["dropped"]:
        name = f"`{d['file']}`" if EVIDENCE_FILE.fullmatch(d["file"]) or d["file"] == "manifest.json" else literal(d["file"])
        entries.append(f"- Dropped by the factory: {name}: {literal(d['why'])}")
    size = len("\n".join(lines).encode())
    for i, line in enumerate(entries):
        size += len(line.encode()) + 1
        if size > MAX_EVIDENCE:
            return lines + entries[:i] + [f"- And {len(entries) - i} more, in the report."]
    return lines + entries


def code_sections(result, stage, paths, exists, flags, focus_error, evidence, user_changes, hygiene, open_findings):
    """A code PR's sections, rendered from the result's brief in the template's fixed order."""
    brief, lines = result["brief"], []
    lines += ["## The problem", "", literal(brief["problem"])]
    lines += ["", f"## {user_changes}", ""] + (bullets(brief["user_changes"]) or ["Nothing visible."])
    lines += ["", "## What you're approving", ""]
    for i, d in enumerate(brief["decisions"], 1):
        # The renderer supplies "Rather than"; drop the agent's own copy of it.
        alt = re.sub(r"(?i)^\s*rather than[\s,:]*", "", d["rejected"])
        rejected = f" Rather than {literal(alt)}" if alt.strip() else ""
        lines.append(f"{i}. **{literal(d['choice'])}**{rejected}")
    if stage == "execute":
        lines += ["", "## Deviations from the approved plan", ""] + (bullets(brief["deviations"]) or ["None."])
    scope = brief["scope"]
    lines += ["", "## Scope", ""]
    for key, label in (("tackled", "Tackled"), ("not_tackled", "Not tackled"), ("deferred", "Deferred")):
        if any(s.strip() for s in scope[key]):
            lines += [f"- **{label}:**"] + bullets(scope[key], "  - ")
    if result["add_ons"]:
        lines += ["", "## Add-ons beyond the plan" if stage == "execute" else "## Add-ons beyond the issue", ""]
        for a in result["add_ons"]:
            files = ", ".join(path_text(p) for p in a["paths"])
            lines.append(f"- **{literal(a['what'])}**: {literal(a['why'])} Files: {files}. Verified: {literal(a['verified'])}")
    if result["follow_ups"]:
        if stage == "execute":
            lines += ["", "## Follow-ups", "", "Checked items become issues when you merge this PR; each is triaged, "
                      "then held until you add `factory:go`. Uncheck any you don't want.", "", FOLLOW_UPS_OPEN]
            box = "- [x] "
        else:
            lines += ["", "## Follow-ups to file by hand", "",
                      "A direct fix files no follow-ups automatically; open an issue for any you want."]
            box = "- "
        # Each item's ID is its place in the list: the filing keeps it, so CD's edits to the checklist and a
        # re-run file each item once (follow_ups.py).
        for i, f in enumerate(result["follow_ups"], 1):
            why = f" _Not now: {literal(f['why_not_now'])}_" if f["why_not_now"].strip() else ""
            lines.append(f"{box}**F{i}: {literal(f['title'])}**: {literal(f['summary'])}{why}")
        if stage == "execute":
            lines.append(FOLLOW_UPS_CLOSE)
    lines += ["", "## Scope integrity", "", literal(brief["scope_integrity"])]
    risk = brief["risk"]
    rated = f"**{risk['tier'].capitalize()}**"
    raised = focus_tier(flags)
    if raised and TIERS.index(raised) > TIERS.index(risk["tier"]):
        names = ", ".join(literal(rule["name"]) for rule, hits in flags
                          if rule["tier"] == raised and any(not note for _, note in hits))
        rated = f"**{raised.capitalize()}** by the project's review rules ({names}); the agent rated it {rated}"
    lines += ["", "## Risk", "", f"{rated}: {literal(risk['why'])}", ""]
    lines += bullets(risk["items"]) + [f"- **Undo:** {literal(risk['undo'])}"]
    lines += ["", "## Review focus", ""]
    if focus_error:
        lines += focus_off(focus_error)
    elif flags:
        lines.append("- **Where to look:** the files the project's review rules flag (found by the factory, "
                     "not the agent)")
        lines += focus_bullets(flags, "  - ")
    lines += bullets(brief["review_focus"])
    lines += hygiene + open_findings
    lines += ["", "## How it was verified", ""] + bullets(brief["verification"])
    if evidence:
        lines += ["", "### Browser evidence", ""] + list(evidence)
    lines += ["", "## How it works", "", literal(brief["how_it_works"])]
    lines += ["", "## Learn the change", "", "**Files, in reading order**", ""]
    for f in brief["files"]:
        path = f["path"]
        mark = "" if exists(path) else " (new)" if path in paths else " (not found in the repository)"
        lines.append(f"- `{path}`{mark}: {literal(f['role'])}")
    concepts = [c for c in brief["concepts"] if c["term"].strip()]
    if concepts:
        lines += ["", "**Concepts**", ""] + [f"- **{literal(c['term'])}**: {literal(c['meaning'])}" for c in concepts]
    if result.get("outbound"):
        lines += ["", "**Not done: needs a person**", ""] + bullets(result["outbound"])
    return lines


def pr_body(result, issue, run_url, paths, stage="implement", stats=None, exists=None, present=None, plan_gates=None,
            flags=(), focus_error="", release=None, evidence=(), user_changes=USER_CHANGES_HEADING, revisable=None,
            parts=None, document=None, moved=None):
    """The PR description. A code PR's is rendered from the result's brief, in the template's fixed order; a document
    PR's is the committed document's own (`document`, published_document(): a plan's or spec's Approval Brief, a split
    record), with the factory's lines around it. `parts` is a split's, from its split record. `exists` says whether a
    path is in the base checkout (the default branch), to mark a key file new or not found. `present` is the changed
    paths that still exist at the head (a moved file counts once, at its new path); defaults to `paths`.
    `flags` is focus_flags() over the whole PR; `focus_error` says why the rules didn't load. `user_changes`
    is the heading over brief.user_changes (read_user_changes_heading()). `revisable` says whether
    factory-revise-trigger acts on this PR, which the footer tells CD: every stage's but a split's, by default.
    `moved` is (the base the agent worked on, the one its commits were replayed onto), when they were."""
    present = paths if present is None else present
    exists = exists or (lambda path: pathlib.Path(path).exists())
    code = stage in CODE_STAGES
    findings = result.get("findings") or []
    serious = [f for f in findings if f["severity"] in ("critical", "major")]
    minor = [f for f in findings if f["severity"] == "minor"]
    open_findings = [f"- **Open {f['severity']} finding** at {literal(f['location'])}: {literal(f['summary'])}"
                     for f in serious]
    hygiene = [p for p in paths if p.startswith(SDLC_HYGIENE)]
    hygiene = ["- **SDLC knowledge changed** (future agents read these): " + ", ".join(path_text(p) for p in hygiene)
               ] if hygiene else []
    # Writer marker: which stage opened this PR (factory-follow-ups.yml files follow-ups for execute only).
    lines = [f"<!-- factory-pr: v1 {stage} -->", ""]
    if stage == "split":
        lines += [f"**{escape(result['deliverable'])} splits into {len(parts)} parts, for your approval:** "
                  f"`{escape(result['document'])}`. Merging this PR approves the split: the factory files an issue per "
                  f"part, linked under this one, each held until you add `factory:go`. To change the split, edit the "
                  f"parts table and the catalog rows on this branch before merging; closing it stops the issue.", ""]
    elif not code:
        lines += [f"**{escape(result['deliverable'])} {stage}, for your approval:** `{escape(result['document'])}`. "
                  f"Merging this PR approves it and starts the next stage; closing it stops the issue.", ""]
    if result.get("status") == "unfinished":
        lines += [f"**Unfinished:** the run stopped before it finished, with this left: {literal(result['reason'])} "
                  f"The issue's comment says how to carry it on.", ""]
    if serious and code:
        lines += ["**Escalated: findings are open for you to decide.** They are under Review focus.", ""]
    elif serious:
        lines += ["**Escalated: findings are open for you to decide:**", ""] + open_findings + [""]
    if stage == "execute" and result.get("status") == "awaiting-approval":
        lines += [f"**Stopped before production gate {escape(result['gate'])}.** This PR stays open for the whole "
                  f"deliverable: the gate tracker comment shows each gate, each gate's request and signed result "
                  f"appear as comments, and later segments add their commits here. Merge it, with a merge commit, "
                  f"when execution finishes.", ""]
    if plan_gates:
        lines += ["**This plan touches production.** Merging it approves what each gate below may do; each gate "
                  "still runs only after you approve its gate run (environment `factory-production`).", ""]
        lines += plan_gates + [""]
    if release and stage == "plan":
        lines += [f"**This plan releases.** When its execution PR merges, the factory opens a release PR into "
                  f"`{escape(release[0])}`; merging that one deploys. Why: {literal(release[1])}", ""]
    if release and stage == "execute":
        # Writer marker: factory-advance finds it in a merged PR; factory-merged dispatches factory-release-pr.yml.
        lines += ["<!-- factory-release v1 -->",
                  f"**Merging this releases.** The factory then opens a release PR into `{escape(release[0])}`, "
                  f"and merging that one deploys. The plan's Release section: {literal(release[1])}", ""]

    if not code:
        lines.append(document)
        if hygiene:
            lines += [""] + hygiene
        if result.get("outbound"):
            lines += ["", "**Not done: needs a person**", ""] + bullets(result["outbound"])
        lines += ["", f"Refs #{issue}"]
        words = len(document.split())
    else:
        lines += code_sections(result, stage, paths, exists, flags, focus_error, evidence, user_changes, hygiene,
                               open_findings)
        lines += ["", f"Fixes #{issue}"]
        words = brief_words(result["brief"])

    orch = result.get("orchestrator") or {}
    target = WORD_TARGET[stage]
    record = []
    if not code:
        record.append(f"- **{stage.capitalize()}:** `{escape(result['document'])}`")
    for path in present:
        kind = LITE_DOC.match(path)
        if code and kind:
            record.append(f"- **{kind.group(1).capitalize()}:** `{path}`")
    record.append(f"- **Review rounds:** {orch.get('review_rounds', '?')}; agents: "
                  f"{literal(', '.join(orch.get('agents') or [])) or 'none'}; orchestrator edits: {orch.get('self_edits', '?')}")
    if (orch.get("facts") or "").strip():
        record.append(f"- **FACTS:** {literal(orch['facts'])}")
    record.append(f"- **Models and cost:** {run_stats(stats) or 'not recorded'}")
    record.append(f"- **Length:** {words} words above this record (target {target})")
    record.append(f"- **Run:** [factory {stage}]({run_url}); files changed: {len(present)}")
    if moved:
        record.append(f"- **Moved onto a newer base:** the agent worked on `{moved[0][:12]}`; its commits were replayed "
                      f"onto `{moved[1][:12]}`, the default branch's tip, because a workflow changed there during the run")
    if minor:
        record += ["", "**Open minor findings**", ""]
        record += [f"- {literal(f['location'])}: {literal(f['summary'])}" for f in minor]
    if result.get("deferred"):
        record += ["", "**Deferred by the run**", ""] + bullets(result["deferred"])
    if revisable is None:
        revisable = stage != "split"
    # factory-revise-trigger revises a code, spec or plan PR (factory/<n>-impl, -spec, -plan), never a split's or a
    # retired advisor comparison's (factory/<n>-impl-<advisor>).
    footer = ("To have it revise this PR, submit a review that requests changes, or comment and add the "
              "`factory:revise` label." if revisable else
              "It doesn't revise this PR: push fixes yourself or close it.")
    lines += ["", "<details><summary>Agent record</summary>", ""] + record + ["", "</details>",
              "", f"<sub>Opened by the factory, which never merges. {footer}</sub>"]
    return "\n".join(lines) + "\n"


def main():
    bundle, base, result_path, issue, run_url, out_dir = sys.argv[1:7]
    stage = sys.argv[7] if len(sys.argv) > 7 else "implement"
    stats_path = sys.argv[8] if len(sys.argv) > 8 else ""
    out = pathlib.Path(out_dir)
    try:
        if not re.fullmatch(r"[0-9a-f]{40}", base) or not issue.isdigit():
            raise Refused("bad base SHA or issue number")
        moved_from = os.environ.get("MOVED_FROM", "")
        if moved_from and not re.fullmatch(r"[0-9a-f]{40}", moved_from):
            raise Refused("bad MOVED_FROM SHA")
        if stage not in CODE_STAGES + DOC_STAGES + ("revise",):
            raise Refused(f"unknown stage {stage!r}")
        result = json.loads(pathlib.Path(result_path).read_text())
        if stage in DOC_STAGES:
            # The ID the plan job reserved on the issue: the job knows it, so the agent doesn't return it.
            result = {**result, "deliverable": os.environ.get("DELIVERABLE", "")}
        if stage == "revise":
            check_revise_result(result, os.environ.get("PLAN", ""), os.environ.get("NEXT_GATE", ""))
        else:
            check_result(result, stage)
        rules, focus_error = [], ""
        if stage in CODE_STAGES + ("revise",):
            try:
                rules = read_focus_rules()
            except (Refused, OSError, ValueError) as e:
                focus_error = str(e)
        head, paths = check_commits(bundle, base, DOC_STAGE_PATHS if stage in DOC_STAGES else None)
        parts, document = None, None
        if stage == "split":
            parts = check_split_docs(result, lambda path: git("show", f"{head}:{path}"))
        if stage in DOC_STAGES:
            # The PR publishes the document as this run committed it.
            if result["document"] not in paths:
                raise Refused(f"{result['document']} isn't a document this run changes")
            doc_text = git("show", f"{head}:{result['document']}")
            document = published_document(doc_text, stage)
        plan_gates, release = None, None
        if stage == "plan":
            plan_gates = plan_gate_lines(doc_text, read_catalog(), read_release_branch()) or None
            release = release_line(doc_text, read_release_branch())
        if stage == "execute" and os.environ.get("PLAN"):
            release = release_line(git("show", f"{head}:{os.environ['PLAN']}"), read_release_branch())
        if stage != "revise":
            check_add_on_paths(result, paths, stage)
        try:
            stats = json.loads(pathlib.Path(stats_path).read_text()) if stats_path else None
        except (OSError, ValueError):
            stats = None
        evidence = evidence_lines(os.environ.get("EVIDENCE_MANIFEST", ""),
                                  {k: os.environ.get(f"EVIDENCE_{k.upper()}", "") for k in ("report", "video", "trace")},
                                  run_url, issue, evidence_archive()) if stage in CODE_STAGES + ("revise",) else []
        if stage == "revise":
            revision, limit = int(os.environ["REVISION"]), int(os.environ["REVISION_LIMIT"])
            # Past the limit still runs (CD, 2026-12-13): only a revision below 1 is wrong.
            if revision < 1 or limit < 1:
                raise Refused(f"revision {revision} of {limit} isn't a revision")
            body = revise_comment(result, revision, limit, run_url, paths, stats, focus_flags(rules, base, head),
                                  focus_error, evidence)
        else:
            # Changed paths that exist at the head: a move is one file, at its new path.
            present = git_names(git("diff", "--name-only", "-z", "-M", "--diff-filter=d", base, head, binary=True))
            # Where to look covers the whole PR: from where it leaves the checkout (the default branch). For a
            # continued execution <base> is the PR's head before this segment, so base..head would miss the rest.
            start = git("merge-base", "HEAD", head).strip() if rules else base
            body = pr_body(result, issue, run_url, paths, stage, stats, present=present, plan_gates=plan_gates,
                           flags=focus_flags(rules, start, head), focus_error=focus_error, release=release,
                           evidence=evidence, user_changes=publish_user_changes_heading(),
                           parts=parts, document=document, moved=(moved_from, base) if moved_from else None)
            # A continued execution's body is rewritten only when it's done, so its gate stop's comment lists
            # what this segment changed.
            if focus_error and stage in CODE_STAGES:
                segment = focus_off(focus_error)
            elif start != base:
                segment = focus_bullets(focus_flags(rules, base, head)) or [
                    "- Nothing this segment changed matches the project's review rules."]
            else:
                segment = []
            size = len("\n".join(segment).encode())
            if size > MAX_POST // 2:
                raise Refused(f"this segment's Where to look is {size} bytes (cap {MAX_POST // 2})")
        if len(body.encode()) > MAX_POST:
            raise Refused(f"the {'comment' if stage == 'revise' else 'description'} would be {len(body.encode())} "
                          f"bytes (cap {MAX_POST})")
    except (Refused, ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError) as e:
        print(f"::error::{stage} output refused: {e}")
        return 1
    out.mkdir(parents=True, exist_ok=True)
    (out / "head").write_text(head + "\n")
    if stage == "revise":
        (out / "comment.md").write_text(body)
        print(f"revise output accepted: {head[:12]}, {len(paths)} files")
        return 0
    title = result["title"].strip()
    if stage in DOC_STAGES:
        title = f"{result['deliverable']}: {title}"
    (out / "title").write_text(title + "\n")
    (out / "pr-body.md").write_text(body)
    if parts is not None:
        # For the issue's summary (the writer job's comment): the parts as the PR lists them.
        (out / "parts.json").write_text(json.dumps([{k: p[k] for k in ("part", "tier", "name")} for p in parts]) + "\n")
    if stage in CODE_STAGES:
        (out / "focus.md").write_text("\n".join(segment) + ("\n" if segment else ""))
    print(f"{stage} output accepted: {head[:12]}, {len(paths)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
