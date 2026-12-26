"""Check an implement run's output before the factory pushes it (factory-implement.yml, writer job).

Usage: python3 -I implement_guard.py <bundle> <base-sha> <result.json> <issue-number> <run-url> <out-dir> [<stage>]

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
  process docs and the knowledge that governs agents) or, while production deploys execution PRs, what the
  production tier lists as infrastructure. Every other path, a lockfile included, reaches a draft, where CI and
  GitHub's required code-owner review decide;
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
collapsed agent record. A code PR opens with the brief's summary, a paragraph, and its How it was verified counts
the states and lists the gaps first. Its body ends, above the footer, with a machine-readable copy of the brief and
the head it describes (factory-brief, for the app), and a code revision's comment carries its own verification the
same way (factory-verification): revisions never rewrite the PR body (CD, 2026-12-13). A copy that would push the
text past MAX_POST is left out, and the record says so. A plan's or spec's is the document's own Approval Brief as
committed (a split's, its split record), the text CD approves by merging, with markers, mentions and refs neutralized; this script adds
the lines around it: what merging does, the plan's gates, open findings, and the agent record. A document
whose brief is missing or empty is refused, whatever the run's status: a run that stops at its review cap
(escalated) writes its brief first, and its PR lists the open findings above it.

`implement_guard.py limits <stage>` prints the publish limits as one line for the stage's prompt (limits()), so a run
knows them before its work is finished; <stage> is one of this script's, or revise-doc. `implement_guard.py merged-in
<head> <base>` prints the newest commit of the default branch a revision merged in itself, or nothing
(factory_branch.sh merged-in).

An optional MCP service the run went without (MCP_SOFT in the environment, from mcp_check.py's `soft` output): the
body or comment leads with a line built here from validated names and fixed phrases (soft_notice), so the agent can't
claim it checked a service it didn't have. The report jobs print the same line, for the comments no guard renders, with
`implement_guard.py soft-notice` (MCP_SOFT in the environment). A resumed planning run's misses include its earlier
segments' (resume_state.py soft-save and soft-union). A continued execution's segments are separate runs with no kept
state, so its final PR body names only the last segment's misses and each earlier gate stop's comment carried that
segment's own.

The external review (external_review.py, EXTERNAL_REVIEW in the environment: the record the agent's job left) goes with
that line, in the same posts: what it found and what became of each finding, or why one that was needed didn't run.
PR_BODY names a file with a continued PR's description, whose earlier reviews the new one keeps.

The user-data rule (user-data.txt beside this file): a code stage's body or comment also
carries a warn-only note when an added line holds email-shaped text (email_notice: where, never what). A project that
empties user-data.txt turns the rule off, the prompt line and this note both.

Browser evidence (ops/sdlc/process/factory.md D6 rule 7): evidence.py's record from the agent job, in EVIDENCE_MANIFEST,
and the IDs of the artifacts the job uploaded, in EVIDENCE_REPORT, EVIDENCE_VIDEO and EVIDENCE_TRACE. The guard builds
every link itself, from <run-url> and an ID, and the archive path from factory.json's `evidence.archive`. The agent's
captions are text like every other field; a record that doesn't check turns the section into one line saying so.

Where to look (ops/sdlc/process/factory.md § Where to look): factory.json's `review.focus` rules, read from
the factory.json beside this script (the default branch's), flag changed files. A code PR's body lists them
over the whole PR, from where it leaves the checkout; a continued execution's segment also gets its own
list in <out-dir>/focus.md for the gate stop's comment, and a revision's comment lists its own. Rules that
don't load turn the lists off with a line saying so, rather than costing the run.

Overlaps (ops/sdlc/process/factory.md D7 rule 5): open_work.py overlaps's record, in the file OVERLAPS names, lists
the open PRs that change the same files and whether they'd merge. A code PR's body lists them under Review focus,
after Where to look; a continued execution's segment and a revision list those that share a file with their own
commits (the record's `since`). Other PRs' titles and logins are rendered literally, a login without `@`; the `#<n>`
links are the guard's own, and put a cross-reference on each PR's timeline. A record that doesn't check, or one that
says the read failed, is one line saying so: never a refusal.
"""

import base64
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
import knowledge_record  # noqa: E402
import markers  # noqa: E402
import settings as factory_settings  # noqa: E402
import unfinished as unfinished_records  # noqa: E402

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
# GitHub takes 65,536 characters; a comment its writer couldn't keep under MAX_POST is cut here (fit_post).
POST_LIMIT = 65_000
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
            lines.append(f"- **{g['id']}: {literal(g['title'])}.** **By hand, not by the runner:** the factory stops here until its "
                         "steps are done, what it asks for is posted and you've approved the gate run. The request says whose "
                         "work it is.")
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
# Words above the dropdowns: what CD reads to approve (process/writing-for-cd.md § GitHub Bodies). The dropdown has no
# target: it's the record, complete rather than short.
WORD_TARGET = {"plan": 350, "spec": 350, "split": 450, "implement": 450, "execute": 450}
# A code brief's fields that go in the dropdown: how it was done, not what CD approves.
RECORD_FIELDS = {"what_happened", "under_the_hood", "how_it_works", "where_it_fits", "files", "concepts"}
# A committed Approval Brief's sections that do. Any other section, one this list doesn't know included, stays on top.
RECORD_SECTIONS = ("How it works", "Learn the change", "Under the hood")
DETAILS = "Details: what happened, why, how and when"
WHAT_HAPPENED = "What happened"
# A code brief's fields that aren't prose (enum values, paths and module names): the word budget skips them.
NOT_PROSE = {"tier", "weight", "state", "change", "path", "module", "when"}
# How it was verified, gaps first: each state, its label on an item, and its words in the count.
VERIFICATION = (("failed", "Failed", "failed"), ("needs-a-look", "Needs a look", "needs a look"),
                ("not-tested", "Not tested", "not tested"), ("verified", "Verified", "verified"))
FITS = {"new": " (new)", "changed": " (changed)", "same": ""}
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


def prose(value):
    """Every string in a brief that a reader reads as prose: not an enum value, a path or a module (NOT_PROSE)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for v in value:
            yield from prose(v)
    elif isinstance(value, dict):
        for k, v in value.items():
            if k not in NOT_PROSE:
                yield from prose(v)


def brief_words(brief):
    """The words of a code brief CD reads above the dropdown: every field but the record's, and of the checks only the
    gaps, since the ones that passed are counted there and listed below."""
    top = {k: v for k, v in brief.items() if k not in RECORD_FIELDS}
    top["verification"] = [v for v in brief["verification"] if v["state"] != "verified"]
    return sum(len(s.split()) for s in prose(top))


def check_verification(items, where):
    """A code stage's verification items: each says what was checked, and a gap (failed, needs a look, not tested) says
    what it means, what was left or what covers it. A doc revision's are strings (revise-doc.schema.json), and so are a code revision's
    whose agent started before the item shape: neither has states."""
    for v in items:
        if isinstance(v, str):
            continue
        if not v["what"].strip():
            raise Refused(f"an item in {where} says nothing of what was checked")
        if v["state"] != "verified" and not v["note"].strip():
            raise Refused(f"a {v['state']} item in {where} has no note saying what it means, what was left or what "
                          f"covers it")


def check_failed(result, verification):
    """A check that ran and still fails belongs to a stop that says so (escalated, or unfinished), never to done or a
    gate stop: the implement skill escalates a failure that survives two fixes, and a regression test that failed
    before the fix and passes after is verified."""
    if result["status"] in ("done", "awaiting-approval") and any(
            isinstance(v, dict) and v["state"] == "failed" for v in verification):
        raise Refused(f"a {result['status']} result lists a failed check (that is escalated, with the failure as a "
                      f"finding)")


def settle(result):
    """The result as the factory publishes it. One that says it's finished, or stops at a gate, while a check it lists
    still fails or a critical or major finding is open contradicts itself. It's escalated: the same commits on a draft,
    with what's open listed for CD, never refused, so finished work isn't lost over its label (2026-12-26: 95 minutes of
    it was, for two test files the sandbox can't run). Every other result comes back as it is."""
    failed = [v for v in (result.get("brief") or result).get("verification") or []
              if isinstance(v, dict) and v.get("state") == "failed"]
    findings = result.get("findings") or []
    serious = any(f["severity"] in ("critical", "major") for f in findings)
    if result.get("status") not in ("done", "awaiting-approval") or not (failed or serious):
        return result
    if not serious:
        findings = [{"severity": "major", "location": v["what"][:200], "summary": f"This check still fails. {v['note']}"[:400]}
                    for v in failed] + findings
    open_now = "a serious finding is still open" if serious else "a check it ran still fails"
    return {**result, "status": "escalated", "findings": findings, **({"gate": ""} if "gate" in result else {}),
            "reason": (result.get("reason") or "").strip()
            or f"The run said it was finished, but {open_now}, so what to do about it is yours to decide."}


def check_brief(brief, stage):
    """A code PR's description sections (ops/sdlc/templates/pr_description_template.md): every section a PR needs
    filled (the schema allows an empty one, for a stop without a PR), every card titled, every gap in its verification
    explained, safe paths, and the word budget. A plan's or spec's description is the
    document's own Approval Brief (approval_brief())."""
    missing = [name for name, filled in (
        ("summary", brief["summary"].strip()),
        ("problem", brief["problem"].strip()),
        ("decisions", brief["decisions"] and all(d["choice"].strip() for d in brief["decisions"])),
        ("scope.tackled", any(s.strip() for s in brief["scope"]["tackled"])),
        ("risk.why", brief["risk"]["why"].strip()),
        ("risk.undo", brief["risk"]["undo"].strip()),
        ("review_focus", any(s.strip() for s in brief["review_focus"])),
        ("verification", any(v["what"].strip() for v in brief["verification"])),
        ("how_it_works", brief["how_it_works"].strip()),
        ("files", brief["files"]),
        ("scope_integrity", brief["scope_integrity"].strip()),
    ) if not filled]
    if brief["risk"]["tier"] not in TIERS:
        missing.append("risk.tier")
    if missing:
        raise Refused(f"the PR brief leaves {', '.join(missing)} empty")
    for key in ("user_changes", "under_the_hood"):
        if not all(c["title"].strip() and c["what"].strip() for c in brief[key]):
            raise Refused(f"a card in brief.{key} has no title or no what")
    check_verification(brief["verification"], "brief.verification")
    for f in brief["files"]:
        if not BRIEF_PATH.fullmatch(f["path"]) or {".", ".."} & set(f["path"].split("/")):
            raise Refused(f"brief.files has a path this check won't render: {f['path'][:80]!r}")
    words, limit = brief_words(brief), WORD_TARGET[stage] * WORD_LIMIT_FACTOR
    if words > limit:
        raise Refused(f"the PR brief is {words} words above its dropdown (target {WORD_TARGET[stage]}, limit {limit})")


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
    check_verification(result["verification"], "verification")
    check_failed(result, result["verification"])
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


LEDGER_LINE = re.compile(r"^<!-- factory-replies: \{[^<>\n]*\} -->$")
# What an out-of-time revision's comment says of CD's requests, which it keeps for the next revision (revision_ledger).
KEPT_TEXT = ("**Your requests are kept.** This revision ran out of time before it finished, so the factory keeps every "
             "request it was given for the next revision of this PR, which answers what's left (what this one did is "
             "in its commits). Say to go on, and that revision starts; anything new you ask goes with them. Until then "
             "the PR isn't finished, even if it was marked ready before.")


def revision_ledger(result=None, base=""):
    """The revision's factory-replies marker (REVISION_LEDGER, reply_state.py ledger-line): the requests its context
    held, by ID, which this comment consumes (R4). Refused unless it's one well-formed marker line. A revision that ran
    out of time (its own finding that starts "Unfinished": unfinished.result_work) keeps them for the next revision of
    the PR instead (action stopped, reply_state.py's kept), as one stopped in its resolution does: its result can't say
    which request it reached (a response answers a request in words, never by ID), so the next revision takes every
    one, with what this one did in its commits and comment, and reviews this one's changes with its own from base, the
    PR head this one started from (its commit may be unreviewed). CD never says them again (CD, 2026-12-15)."""
    line = os.environ.get("REVISION_LEDGER", "")
    if not LEDGER_LINE.match(line):
        raise Refused("the revision's ledger line (REVISION_LEDGER) isn't one factory-replies marker")
    late, left = result is not None and unfinished_records.out_of_time(result), (result or {}).get("unanswered") or []
    if left and not late:
        # Those none of its answers covers, moved from what this receipt consumes to what it keeps (reply_state.py's left).
        data = ledger_data(line)
        given = {f"{kind}:{i}" for kind, ids in (data.get("replies") or {}).items() for i in ids}
        if data.get("action") != "revise" or not set(left) <= given:
            raise Refused("the requests left unanswered aren't the revision's")
        pick = lambda keep: {k: v for k, v in ((kind, [i for i in ids if (f"{kind}:{i}" in left) == keep])  # noqa: E731
                                               for kind, ids in data["replies"].items()) if v}
        line = markers.marker("replies", {**data, "replies": pick(False), "left": pick(True)})
    if late:
        data = ledger_data(line)
        if data.get("action") != "revise":
            raise Refused("the revision's ledger line isn't a revision's")
        line = markers.marker("replies", {**data, "action": "stopped",
                                          **({"base": base} if re.fullmatch(r"[0-9a-f]{40}", base or "") else {})})
    return line


def unanswered_lines(result):
    """What a revision's comment says of the requests none of its answers covers (the package step's unanswered)."""
    left = result.get("unanswered") or []
    if not left:
        return []
    m = RUN_URL.fullmatch(os.environ.get("RUN_URL", ""))
    pr = os.environ.get("PR", "")
    base = os.environ["RUN_URL"].split("/actions/")[0] + f"/pull/{pr}" if m and pr.isdigit() else ""
    anchor = {"comment": "issuecomment-", "review": "pullrequestreview-", "inline": "discussion_r"}
    named = [(kind, i) for kind, _, i in (w.partition(":") for w in left)]
    links = [f"[{kind} {i}]({base}#{anchor[kind]}{i})" if base and kind in anchor else f"{kind} {i}" for kind, i in named]
    return ["", f"**Not answered yet:** {', '.join(links)}. The answers above leave {'it' if len(left) == 1 else 'them'} out, so "
            "the factory keeps what you asked there for the next revision of this PR: say to go on, and it starts. Until then "
            "the PR isn't finished, even if it was marked ready before."]


def ledger_data(line):
    """A ledger line's payload (LEDGER_LINE), or {} for none."""
    if not LEDGER_LINE.match(line or ""):
        return {}
    data = json.loads(line[len("<!-- factory-replies: "):-len(" -->")])
    return data if isinstance(data, dict) else {}


def kept_ledger(ledger):
    """Whether a revision's ledger line keeps its requests for the next revision (revision_ledger: out of time)."""
    return ledger_data(ledger).get("action") == "stopped"


# Why a revision of a conflicted PR answered CD without merging the default branch first (factory-revise.yml's
# merge-skipped, from factory_branch.sh test-merge and the gate's merge_first).
MERGE_SKIPPED = {
    "dependency": "a dependency file would be in conflict, which the factory doesn't merge by hand. Merge it into this "
                  "branch yourself",
    "manual": "git stops that merge with no conflicted file to resolve. Merge it into this branch yourself",
    "protected": "the merge would carry this PR's change into a path the factory never changes. Merge it into this "
                 "branch yourself",
    "many": "more files conflict than the factory resolves in one run. Merge it into this branch yourself",
    "continuation": "the factory carries this PR on from its current head (after a production gate, or where a run "
                    "stopped unfinished), and a merge now would strand that. The conflict sweep resolves it once that "
                    "run has moved the PR on",
}


def brought_in_line(default_branch, sha):
    """The revision comment's line when the run merged the default branch in, as CD asked: the factory's own finding."""
    return (f"**Merged `{default_branch}` into this PR** at `{sha[:7]}`, as git merges the two. What came with it isn't this "
            f"revision's work, so nothing below counts it.")


def merge_skipped_line(why):
    """The revision comment's line for a conflicted PR it didn't merge first."""
    return f"**Not merged first:** this PR conflicts with the default branch, but {MERGE_SKIPPED[why]}."


def revise_comment(result, revision, limit, run_url, paths, flags=(), focus_error="", evidence=(),
                   ledger="", head="", overlaps=(), knowledge=(), resolution=None, skipped="", stopped="", notes="",
                   ci=None, brought_in=None):
    """The revision comment on the PR. The writer's marker opens it; factory-revise.yml counts them. The ledger's
    marker (the requests it answered) is the second line, in the leading block, after the count every reader of
    `factory-revise: N` anchors on. `flags` is focus_flags() over this revision's commits; `focus_error` says why
    the rules didn't load. A code revision's `head` (the commit it pushed) puts its verification's machine-readable
    copy (factory-verification) in the leading block, after the ledger, since revisions never rewrite the PR body:
    left out, with a line in the record saying so, when it would push the comment past MAX_POST (markers.fit). A doc
    revision's verification is strings, and gets none. `overlaps` is overlap_lines() over this revision's own files.
    `knowledge` is the run's knowledge dropdown (knowledge_lines()), after the agent record. `resolution` (a revision of
    a conflicted PR, which merged the default branch first: merge, merged, conflicted, default_branch, pr_head) puts
    what the resolution chose before CD's requests, and its factory-resolve marker, resolved, in the leading block after
    the ledger. `skipped` says why a conflicted PR's revision didn't merge first (MERGE_SKIPPED). `brought_in` (the default
    branch's name and commit) is a merge the run made itself, because CD asked. `stopped` is the
    head's stop record (stopped_marker()), the leading block's last line, after the verification's copy. `notes` is the
    workflow's own notices (soft_notice() and the email note), after the count. `ci` (a CI fix, ci_fix()) opens it
    with a factory-ci marker instead of the revision's count and ledger: a CI fix is no revision CD asked for, and
    counts toward no revision limit; what CI failed stands where CD's requests would."""
    if ci:
        lead_markers = [markers.marker("ci", {"v": 1, "head": ci["head"], "action": "fixed", "run": ci["run"]})]
    else:
        lead_markers = [f"<!-- factory-revise: {revision} -->"] + ([ledger] if ledger else [])
    if resolution:
        lead_markers.append(markers.marker("resolve", {"v": 1, "head": resolution["pr_head"],
                                                       "merged": resolution["merged"], "status": "resolved"}))
    title = "CI fix" if ci else revision_count(revision, limit)
    lines = lead_markers + ["", f"## {title}", "", literal(result["summary"]), ""]
    if notes:
        lines += [notes, ""]
    if result["status"] == "escalated":
        lines += [f"**Escalated:** {literal(result['reason'])} The open findings are below.", ""]
    if result["status"] == "awaiting-approval":
        lines += [f"**Stopped before production gate {escape(result['gate'])}.** The work before it is done and nothing "
                  "is open for you, so the factory asks for the gate: the gate tracker on this PR shows the request. "
                  "Approve its gate run when you want it to run; to change the code first, request changes again.", ""]
    if resolution:
        kept = {k["path"]: k["kept"] for k in result.get("resolve") or []}
        files = ", ".join(path_text(p) for p in resolution["conflicted"])
        lines += [f"### Merged `{resolution['default_branch']}` first", "",
                  f"This PR conflicted with `{resolution['default_branch']}` at `{resolution['merged'][:7]}`, so the "
                  f"revision merged it in before your requests and resolved {files}.", ""]
        lines += [f"- {path_text(p)}: {literal(kept[p]) if p in kept else 'no note from the agent'}"
                  for p in resolution["conflicted"]]
        lines += [""] + remerge_lines(resolution["merge"], resolution["conflicted"], run_url) + [""]
    elif skipped and not brought_in:
        lines += [merge_skipped_line(skipped), ""]
    if brought_in:
        lines += [brought_in_line(*brought_in), ""]
    if ci:
        lines += ["### What CI failed", "", f"CI failed on `{ci['head'][:7]}`: "
                  + (", ".join(f"`{escape(n)}`" for n in ci["failed"]) or "the checks that decide") + ". This is the "
                  "factory's fix (process/factory.md D1, a finished code PR handed over ready), not a revision you asked "
                  "for, and it counts toward no revision limit. CI runs again on its push, and the factory marks the PR "
                  "ready once CI passes."]
    else:
        lines += ["### What you asked for", ""]
        for i, r in enumerate(result["responses"], 1):
            lines.append(f"{i}. **{literal(r['request'])}**: {REVISE_ACTIONS[r['action']]}. {literal(r['note'])}")
    if kept_ledger(ledger):
        # Out of time (revision_ledger): CD's requests pass to the next revision, never asked for again.
        lines += ["", KEPT_TEXT]
    else:
        lines += unanswered_lines(result)
    if focus_error:
        lines += ["", "### Where to look", ""] + focus_off(focus_error)
    elif flags:
        lines += ["", "### Where to look", "",
                  "The files this revision changes that the project's review rules flag (found by the factory, "
                  "not the agent):", ""] + focus_bullets(flags)
    if overlaps:
        lines += ["", "### Other open PRs", ""] + list(overlaps)
    if result["verification"]:
        lines += ["", "### How it was verified", ""] + verification_lines(result["verification"])
    else:
        lines += ["", "### How it was verified", "", "No checks recorded for this revision."]
    lines += evidence_parts(evidence)[0]
    serious = [f for f in result["findings"] if f["severity"] in ("critical", "major")]
    minor = [f for f in result["findings"] if f["severity"] == "minor"]
    if serious:
        lines += ["", "### Open findings", ""]
        lines += [f"- **{f['severity'].capitalize()}** at {literal(f['location'])}: {literal(f['summary'])}" for f in serious]
    if result["follow_ups"]:
        lines += ["", "### For later (file by hand if you want them)", ""] + later(result["follow_ups"], "####")
    lines += details([("What was checked", checked(result["verification"])), ("Browser evidence", evidence_parts(evidence)[1])])
    orch = result["orchestrator"]
    record = [f"- **Review rounds:** {orch['review_rounds']}; agents: {literal(', '.join(orch['agents'])) or 'none'}",
              f"- **Files changed in this revision:** {len(paths)}"] + [f"  - {path_text(p)}" for p in paths[:20]]
    listed = len(record)
    if minor:
        record += ["", "### Open minor findings", ""] + [f"- {literal(f['location'])}: {literal(f['summary'])}" for f in minor]
    tail = ["", "</details>"] + ([""] + list(knowledge) if knowledge else []) + [
        "", (f"<sub>factory revise · [run]({run_url}) · a CI fix: request changes for a revision of your own</sub>"
             if ci else f"<sub>factory revise · [run]({run_url}) · request changes again for another revision"
                        f"{revisions_left(revision, limit)}</sub>")]
    lead = len(lead_markers)

    def build(copy, tried=False):
        left_out = [copy_left_out("comment")] if tried and not copy else []
        return "\n".join(lines[:lead] + ([copy] if copy else []) + ([stopped] if stopped else []) + lines[lead:]
                         + ["", "<details><summary>Agent record</summary>", ""] + record[:listed] + left_out
                         + record[listed:] + tail) + "\n"
    verification = result["verification"]
    if re.fullmatch(r"[0-9a-f]{40}", head) and all(isinstance(v, dict) for v in verification):
        return with_copy(build, copy_line("verification", {"v": 1, "head": head, "verification": verification}))
    return build(None)


# What CD sees of a resolve (process/factory.md § Resolving conflicts): the merge's remerge diff, cut past this many
# characters to the conflicted files and a link to the commit.
MAX_REMERGE = 10_000
# A conflict marker line git writes (diff3's base section included): the marker, then a space and a label, or nothing.
CONFLICT_MARKER = re.compile(rb"^(<{7}|>{7}|\|{7})( .*)?$|^={7}$")
DEFAULT_BRANCH_NAME = re.compile(r"[A-Za-z0-9._/-]{1,100}")


def remerge_lines(merge, conflicted, run_url):
    """What the resolution chose: `git show --remerge-diff` of the merge, made here (never by the agent), in a dropdown
    and a fence longer than any run of backticks in it. GitHub shows a merge against its first parent, which is every
    change on the default branch; this shows only what the resolution decided. Past MAX_REMERGE characters, or
    holding a credential-like string from either side (D2 rule 3), a line and a link to the commit instead."""
    diff = git("show", "--remerge-diff", "--format=", "--no-color", "--no-ext-diff", "--no-textconv", merge,
               binary=True).decode("utf-8", errors="replace")
    m = RUN_URL.fullmatch(run_url)
    link = f"[the merge commit](https://{run_url.split('/')[2]}/{run_url.split('/')[3]}/{m.group(1)}/commit/{merge})" \
        if m else f"the merge commit `{merge[:12]}`"
    if TOKEN.search(diff):
        return [f"The resolution's diff isn't shown here: it holds a credential-like string. See {link}."]
    if len(diff) > MAX_REMERGE:
        return [f"The resolution's diff is {len(diff):,} characters, too long to show here: see {link}, or run "
                f"`git show --remerge-diff {merge[:12]}`."]
    longest = max((len(r) for r in re.findall(r"`+", diff)), default=0)
    fence = "`" * max(3, longest + 1)
    return ["<details><summary>What the resolution chose (<code>git show --remerge-diff</code>)</summary>", "",
            fence + "diff", diff.rstrip("\n"), fence, "", "</details>"]


def resolve_comment(result, run_url, paths, merge, merged, conflicted, default_branch, flags=(),
                    focus_error="", evidence=(), pr_head="", knowledge=(), stopped="", notes="", newest=""):
    """A resolve's comment on the PR (resolve-only: no request, so no factory-revise marker, and it counts toward no
    revision limit). Its factory-resolve marker opens it: the PR head it started from, the default branch's commit it
    merged, and resolved, which makes this PR head tried (one try per head). `notes` is the workflow's own notices
    (soft_notice() and the email note), after the opening line. `newest` is the last of the default branch's commits it
    holds, when the publish job merged the tip in too."""
    record = markers.marker("resolve", {"v": 1, "head": pr_head, "merged": merged, "status": "resolved"})
    kept = {k["path"]: k["kept"] for k in result.get("resolve") or []}
    files = ", ".join(path_text(p) for p in conflicted)
    lines = [record] + ([stopped] if stopped else [])
    lines += ["", f"## Merged `{default_branch}` into this PR", "", f"Merged at `{merged[:7]}`, with conflicts resolved in "
              f"{files}. {literal(result['summary'])}", ""] + ([notes, ""] if notes else []) \
        + ["### What each resolution kept", ""]
    lines += [f"- {path_text(p)}: {literal(kept[p]) if p in kept else 'no note from the agent'}" for p in conflicted]
    lines += [""] + remerge_lines(merge, conflicted, run_url)
    fixes = [f"- `{sha[:12]}` {literal(git('log', '-1', '--format=%s', sha).strip())}"
             for sha in git("rev-list", "--reverse", "--no-merges", "refs/factory/head", f"^{merge}", f"^{newest or merged}").split()]
    if focus_error:
        lines += ["", "### Where to look", ""] + focus_off(focus_error)
    elif flags:
        lines += ["", "### Where to look", "", "The files the resolution changes that the project's review rules flag "
                  "(found by the factory, not the agent):", ""] + focus_bullets(flags)
    lines += ["", "### How it was verified", ""] + (verification_lines(result["verification"]) if result["verification"]
                                                    else ["No checks recorded for this resolution."])
    lines += evidence_parts(evidence)[0]
    # Work the resolution's review found outside this PR, as a revision's comment lists it.
    if result["follow_ups"]:
        lines += ["", "### For later (file by hand if you want them)", ""] + later(result["follow_ups"], "####")
    lines += details([("Commits after the merge", fixes), ("What was checked", checked(result["verification"])),
                      ("Browser evidence", evidence_parts(evidence)[1])])
    minor = [f for f in result["findings"] if f["severity"] == "minor"]
    orch = result["orchestrator"]
    record_lines = [f"- **Review rounds:** {orch['review_rounds']}; agents: {literal(', '.join(orch['agents'])) or 'none'}",
                    f"- **Files the resolution changed:** {len(paths)}"] + [f"  - {path_text(p)}" for p in paths[:20]]
    if minor:
        record_lines += ["", "### Open minor findings", ""] + [f"- {literal(f['location'])}: {literal(f['summary'])}"
                                                               for f in minor]
    lines += ["", "<details><summary>Agent record</summary>", ""] + record_lines + ["", "</details>"]
    lines += ([""] + list(knowledge) if knowledge else [])
    lines += ["", f"<sub>factory resolve · [run]({run_url}) · a resolve isn't a revision: it counts toward no revision "
              f"limit</sub>"]
    return "\n".join(lines) + "\n"


def check_resolve_notes(result, conflicted):
    """One note per conflicted file, and nothing else: what CD reads beside the remerge diff."""
    notes = [k["path"] for k in result.get("resolve") or []]
    if sorted(notes) != sorted(set(notes)) or set(notes) != set(conflicted) \
            or any(not k["kept"].strip() for k in result["resolve"]):
        raise Refused("a resolve needs one note per conflicted file, saying what its resolution kept: "
                      + ", ".join(conflicted))


def check_resolve_result(result):
    """A resolve's result (resolve-only: no request): done, with what each conflicted file's resolution kept. An
    escalated or failed resolve pushes nothing (process/factory.md § When a resolve stops)."""
    if result["status"] != "done":
        raise Refused(f"a resolve publishes only when it's done, not {result['status']!r}")
    if not result["summary"].strip() or not result.get("resolve"):
        raise Refused("a resolve needs a summary and what each conflicted file's resolution kept")
    if result["responses"] or result["gate"]:
        raise Refused("a resolve answers no request and stops at no gate")
    for t in strings(result):
        if TOKEN.search(t):
            raise Refused("the result contains a credential-like string")
    check_verification(result["verification"], "verification")
    check_failed(result, result["verification"])
    if any(f["severity"] in ("critical", "major") for f in result["findings"]):
        raise Refused("a resolve with a critical or major finding open is escalated, and pushes nothing")


def check_ci_result(result):
    """A CI fix's result (no request: what CI failed is its task): done, with a summary. It answers no request, stops at
    no gate and resolves no merge. An escalated or failed CI fix pushes nothing, and CD decides (factory-revise.yml)."""
    if result["status"] != "done":
        raise Refused(f"a CI fix publishes only when it's done, not {result['status']!r}")
    if not result["summary"].strip():
        raise Refused("a CI fix needs a summary")
    if result["responses"] or result["gate"] or result.get("resolve"):
        raise Refused("a CI fix answers no request, stops at no gate and resolves no merge")
    for t in strings(result):
        if TOKEN.search(t):
            raise Refused("the result contains a credential-like string")
    check_verification(result["verification"], "verification")
    check_failed(result, result["verification"])
    if any(f["severity"] in ("critical", "major") for f in result["findings"]):
        raise Refused("a CI fix with a critical or major finding open is escalated, and pushes nothing")


def ci_fix():
    """A CI fix's facts from the workflow (factory-revise.yml with ci_run): CI_RUN, the factory-ci run that found the
    failure; CI_HEAD, the head CI failed on; CI_REPORT (base64 JSON, ci_result.py's report), for the checks that failed.
    None when this run isn't a CI fix."""
    run = os.environ.get("CI_RUN", "")
    if not run:
        return None
    head = os.environ.get("CI_HEAD", "")
    if not run.isdigit() or not re.fullmatch(r"[0-9a-f]{40}", head):
        raise Refused("bad CI_RUN or CI_HEAD")
    try:
        report = json.loads(base64.b64decode(os.environ.get("CI_REPORT", "")).decode())
    except (ValueError, UnicodeDecodeError):
        raise Refused("CI_REPORT isn't the CI report")
    states = report.get("states") if isinstance(report, dict) else None
    failed = sorted(n for n, s in (states or {}).items() if isinstance(n, str) and s == "fail")[:20]
    return {"run": int(run), "head": head, "failed": failed}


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


def two_parts(document):
    """A published Approval Brief as (what CD approves from, [(heading, lines)] for the dropdown): the brief is one text
    in its document, since CD also reads it in a terminal, and its how (RECORD_SECTIONS) goes below the rest here. A
    section moves only by its name, so one this doesn't know stays where CD sees it."""
    top, record, into, fenced = [], [], None, False
    for line in document.split("\n"):
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced and line.startswith("## "):
            name = line[3:].strip()
            into = None
            if name.startswith(RECORD_SECTIONS):
                into = []
                record.append((name, into))
                continue
        elif not fenced and into is not None and re.match(r"#{3,5} ", line):
            line = "#" + line
        (top if into is None else into).append(line)
    return "\n".join(top).strip("\n"), [(name, "\n".join(lines).strip("\n").split("\n")) for name, lines in record]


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
    # A code stage that stops before its time limit, or for factory:pause, publishes what it committed (unfinished.py), and
    # so does one that stops to ask CD something after it committed work (needs-input; CD, 2026-12-22): its question
    # goes on the issue, and CD's answer carries the PR on.
    publishable = ("done", "escalated", "unfinished", "needs-input") if stage in CODE_STAGES else ("split",) \
        if stage == "split" \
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
    if result.get("questions") and result["status"] != "needs-input":
        raise Refused(f"a {result['status']} result carries questions")
    if result["status"] == "needs-input" and not result.get("questions"):
        raise Refused("a needs-input result asks no question")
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
        check_failed(result, result["brief"]["verification"])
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


def limits(stage):
    """What this guard refuses finished work for, as one line for the stage's prompt: the values above, so the prompt
    and the check can't differ. No double quote, backtick, dollar sign or newline: a workflow's shell puts it in a string."""
    if stage not in CODE_STAGES + DOC_STAGES + ("revise", "revise-doc"):
        raise Refused(f"unknown stage {stage!r}")
    line = (f"Publish limits: the factory refuses everything this run made when the commits it adds pass any of these: "
            f"{MAX_COMMITS} commits; {MAX_FILES} changed files (a moved file is one); {MAX_DIFF_BYTES:,} bytes of "
            f"patches, added up commit by commit, so a line written in one commit and rewritten in the next counts "
            f"twice; {MAX_BLOB_BYTES:,} bytes in any one version of a file, unless the file was larger already. Plan "
            f"the work to fit, and check the totals before each large commit. ")
    # A planning run stops with a question and goes on from the same base, so what it committed still counts.
    line += ("What this run committed before a question to CD counts too, so stopping makes no room."
             if stage in DOC_STAGES else
             "When what is left will not fit, commit what does and stop as at the time limit.")
    if stage in CODE_STAGES:
        line += (f" The brief is refused past {WORD_TARGET[stage] * WORD_LIMIT_FACTOR} words above its dropdown (aim "
                 f"for {WORD_TARGET[stage]}).")
    if stage in ("revise", "revise-doc"):
        line += (" When CD asks for the default branch to be merged in, run /opt/factory/merge-default before your other "
                 "changes: it makes the merge commit, and says what it could not bring up to date in your checkout. What it "
                 "brings in counts toward no limit. Make no merge another way: the factory refuses one that differs from "
                 "git's own, or that brings in any other branch.")
    else:
        line += " A merge commit is refused too: only a revision merges, when CD asks for it."
    return line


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


def auto_merge(base, merged):
    """git's own merge of <merged> (the default branch's commit a resolve merged) into <base> (the PR's head), as a
    commit whose parents are those two, and the files it left conflicted: what a resolve's merge commit is checked
    against. merge-tree writes only objects, and runs nothing from either side."""
    r = subprocess.run(["git", "merge-tree", "--write-tree", "--name-only", "-z", "--no-messages", base, merged],
                       capture_output=True)
    if r.returncode not in (0, 1):
        raise Refused(f"git couldn't merge {merged[:12]} into {base[:12]} to check the resolution")
    fields = r.stdout.decode("utf-8", errors="surrogateescape").split("\0")
    conflicted = sorted({f for f in fields[1:fields.index("", 1) if "" in fields[1:] else None] if f})
    ident = {"GIT_AUTHOR_NAME": "factory", "GIT_AUTHOR_EMAIL": "factory@invalid", "GIT_AUTHOR_DATE": "@0 +0000",
             "GIT_COMMITTER_NAME": "factory", "GIT_COMMITTER_EMAIL": "factory@invalid", "GIT_COMMITTER_DATE": "@0 +0000"}
    commit = subprocess.run(["git", "commit-tree", fields[0].strip(), "-p", base, "-p", merged, "-m", "git's own merge"],
                            capture_output=True, text=True, check=True, env={**os.environ, **ident}).stdout.strip()
    return commit, conflicted


def commit_changes(sha, auto=None):
    """One commit's changed files, as diff-tree's raw -z output: against its parent, or, for a resolve's merge commit,
    against git's own merge (<auto>), so only what the resolution decided counts."""
    if auto:
        return git("diff-tree", "-r", "-z", "--no-renames", auto, sha, binary=True)
    return git("diff-tree", "-r", "-z", "--no-renames", "--root", "--no-commit-id", sha, binary=True)


def moves(against):
    """{new path: old path} of the files one commit moved, as git's rename detection sees them (a moved file may be
    edited too). against: diff-tree's own words for what the commit is compared with. Only the caps read it, so a move
    is one file and its patch is what changed in it: every other check sees both paths (commit_changes)."""
    fields = git("diff-tree", "-r", "-z", "-M", "--diff-filter=R", "--name-status", *against, binary=True).split(b"\0")
    return {new.decode(errors="replace"): old.decode(errors="replace")
            for _, old, new in zip(fields[0::3], fields[1::3], fields[2::3])}


HUNK = re.compile(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def added_lines(patch):
    """(path, line number, text) for every line a unified patch adds. It follows the hunk headers' counts, so a line is an
    added one only inside a hunk, and a line whose content starts with `++` or `@@` is neither a file header nor skipped.
    `path` is "" when the patch doesn't name one (a deletion, a quoted name)."""
    path, old, new, number = "", 0, 0, 0
    for line in patch.split("\n"):
        if old > 0 or new > 0:
            if line.startswith("+"):
                new -= 1
                yield path, number, line[1:]
                number += 1
            elif line.startswith("-"):
                old -= 1
            elif line.startswith(" "):
                old -= 1
                new -= 1
                number += 1
            continue
        m = HUNK.match(line)
        if m:
            old = int(m.group(1)) if m.group(1) is not None else 1
            number, new = int(m.group(2)), int(m.group(3)) if m.group(3) is not None else 1
        elif line.startswith("diff --git "):
            path = ""
        elif line.startswith("+++ b/"):
            path = line[6:].split("\t")[0]


# CD's user-data rule (2026-12-06) is a prompt (user-data.txt); this is its warn-only echo. An added line holding an
# email-shaped string gets a note in the PR body or comment, never a refusal. The scan anchors at each `@` and looks back
# and ahead a bounded distance, so no input is slow, and it skips what is never a person's address.
LOCAL_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._%+-")
EMAIL_DOMAIN = re.compile(r"((?:[A-Za-z0-9-]{1,63}\.){1,8}[A-Za-z]{2,24})(?![A-Za-z0-9-])")
USERINFO = re.compile(r"://[^/\s@]{0,150}$")
RESERVED_DOMAINS = ("example.com", "example.org", "example.net", "gserviceaccount.com", "users.noreply.github.com")
RETINA_LABEL = re.compile(r"\d+(?:\.\d+)?x\.")
RESERVED_TLDS = {"example", "test", "invalid", "localhost"}
FACTORY_ADDRESSES = {"noreply@anthropic.com", "noreply@github.com"}
MAX_AT_SIGNS = 100
MAX_EMAIL_NOTES = 5


def has_email(text):
    """Whether `text` holds an email-shaped string that isn't a reserved example address, URL userinfo, `git@host:`, a
    service account or an address the factory writes (a suffix match on a label boundary: `evilexample.com` isn't
    `example.com`)."""
    at = -1
    for _ in range(MAX_AT_SIGNS):
        at = text.find("@", at + 1)
        if at < 0:
            return False
        start = at
        while start > 0 and at - start < 64 and text[start - 1] in LOCAL_CHARS:
            start -= 1
        m = EMAIL_DOMAIN.match(text, at + 1) if start < at else None
        if not m:
            continue
        local, domain = text[start:at].lower(), m.group(1).lower()
        # `icon@2x.png`, `logo@1.5x.webp`: a retina asset name, never an address.
        if RETINA_LABEL.match(domain) \
                or domain.rsplit(".", 1)[-1] in RESERVED_TLDS or f"{local}@{domain}" in FACTORY_ADDRESSES \
                or any(domain == d or domain.endswith("." + d) for d in RESERVED_DOMAINS):
            continue
        if (local == "git" and text[m.end():m.end() + 1] == ":") or USERINFO.search(text[max(0, start - 160):start]):
            continue
        return True
    return False


def email_locations(base, head, merged=""):
    """(path, line) of every added line in base..head that holds an email-shaped string, in order, once each; with
    <merged> (a run that merged the default branch), never the default branch's own commits. Never raises: the note is
    a courtesy, not a gate."""
    found = []
    try:
        for sha in git("rev-list", head, f"^{base}", *([f"^{merged}"] if merged else [])).split():
            patch = git("diff-tree", "-p", "--binary", "--no-color", "--no-ext-diff", "--no-textconv", "-U0", "--root",
                        "--no-commit-id", sha, binary=True).decode("utf-8", errors="replace")
            for path, number, text in added_lines(patch):
                if has_email(text) and (path, number) not in found:
                    found.append((path, number))
                    if len(found) > 1000:
                        return found
    except Exception:  # noqa: BLE001 - a warn-only note never costs the run
        return found
    return found


USER_DATA = pathlib.Path(__file__).resolve().parent / "user-data.txt"


def user_data_rule():
    """Whether the project keeps the user-data rule on: user-data.txt beside this file holds text. A project that empties
    it turns off the prompt line and the email note both; a missing file keeps the note (the prompt steps fail without
    it, so a run never gets this far without one)."""
    try:
        return bool(USER_DATA.read_text().strip())
    except FileNotFoundError:
        return True
    except (OSError, UnicodeDecodeError):
        return True


EMAIL_NOTE_SHORT = "**Email-shaped text was added.** Check it isn't real user data (the factory only flags it)."


def with_notes(build, options):
    """build(notes) with the fullest notes that fit MAX_POST. The email note is warn-only, so past the cap it shrinks
    to a fixed line (no paths), then goes, before it could refuse the run; the soft notice always stays."""
    body = build(options[0])
    for notes in options[1:]:
        if len(body.encode()) <= MAX_POST:
            break
        body = build(notes)
    return body


def external_notice(result):
    """external_review.py's notice for the record the agent's job left (EXTERNAL_REVIEW) and what the run says became of
    each finding: (all of it, its first line)."""
    import external_review  # noqa: E402 (beside this file; it imports this one)
    return external_review.notice(os.environ.get("EXTERNAL_REVIEW", ""), (result or {}).get("external_review"))


def run_notes(result):
    """The notes every post of a run carries whatever its stage: the external review (whole, or its first line alone), the
    soft notice for an optional MCP service the run went without (MCP_SOFT), and the files the agent left uncommitted
    (LEFTOVERS). (whole, short)."""
    fixed = [soft_notice(os.environ.get("MCP_SOFT", "")), leftovers_notice(os.environ.get("LEFTOVERS", ""),
                                                                              os.environ.get("LEFTOVERS_UPLOAD", ""))]
    return tuple("\n\n".join(n for n in (*fixed, external) if n) for external in external_notice(result))


def note_options(stage, base, head, merged="", result=None):
    """The workflow's own notes for a body or comment, fullest first (with_notes): run_notes(), whose short form always
    stays, and, for a code stage while the project keeps the user-data rule on, the email note."""
    whole, soft = run_notes(result)
    if stage in CODE_STAGES:
        # A continued PR's description is written anew: an earlier segment's external review stays on it.
        import external_review  # noqa: E402 (beside this file; it imports this one)
        before = external_review.carried(os.environ.get("PR_BODY", ""), external_notice(result))
        whole, soft = ("\n\n".join(n for n in pair if n) for pair in zip((whole, soft), before))
    email = email_notice(email_locations(base, head, merged)) \
        if stage in CODE_STAGES + ("revise",) and user_data_rule() else ""
    full = "\n\n".join(n for n in (whole, email) if n)
    brief = "\n\n".join(n for n in (soft, email) if n)
    short = "\n\n".join(n for n in (soft, EMAIL_NOTE_SHORT if email else "") if n)
    options = [full]
    for n in (brief, short, soft):
        if n not in options:
            options.append(n)
    return options


def email_notice(locations):
    """The line a PR body or comment carries when added lines hold email-shaped text: where, never what."""
    if not locations:
        return ""
    shown = []
    for path, number in locations[:MAX_EMAIL_NOTES]:
        name = "a file whose name looks like an email address" if has_email(path) \
            else path_text(path) if path else "a changed file"
        shown.append(f"{name} line {number}")
    more = len(locations) - MAX_EMAIL_NOTES
    return ("**Email-shaped text was added in:** " + ", ".join(shown) + (f", and {more} more" if more > 0 else "")
            + ". Line numbers are where a commit added the line; a later commit may have moved it. Check it isn't real "
            "user data (the factory only flags it).")


def on_default_branch(sha):
    """Whether <sha> is on the default branch, by this checkout's history (the writer's, at its tip)."""
    return subprocess.run(["git", "merge-base", "--is-ancestor", sha, "HEAD"], capture_output=True).returncode == 0


def default_merges(head, base):
    """The merges of the default branch that <base>..<head> makes on its own line, oldest first: (the merge, the commit
    it was made on, the default branch's commit it brought in). One of anything else is refused: its commits are neither
    the run's work nor merged and reviewed already. The commit is one the default branch was at, on its own first-parent
    line: a branch merged there has commits it corrected before that."""
    made, line = [], None
    for row in reversed(git("rev-list", "--first-parent", "--parents", head, f"^{base}").splitlines()):
        sha, *parents = row.split()
        if len(parents) < 2:
            continue
        line = line or set(git("rev-list", "--first-parent", "HEAD").split())
        if len(parents) != 2 or parents[1] not in line:
            raise Refused(f"the merge {sha[:12]} brings in something other than the default branch, which a revision "
                          f"never publishes")
        made.append((sha, *parents))
    return made


def later_merges(head, base):
    """The merges of the default branch after the first commit of <base>..<head>, as default_merges gives them. A resolve's
    or a revision's that merged first: the publish job's, of the tip, when a workflow changed there while the run worked
    (factory_branch.sh merged-in)."""
    first = git("rev-list", "--first-parent", "--reverse", head, f"^{base}").split()[:1]
    return default_merges(head, first[0]) if first else []


def own_start(base, made):
    """Where a run's own work starts, for the next revision's review: the merge of the default branch it opened with
    (default_merges), or the PR's head."""
    return made[0][0] if made and made[0][1] == base else base


def check_commits(bundle, base, allowed_prefix=None, merged=None, may_merge=False):
    """The bundle's commits on <base>, checked; (head, the paths they change). <merged>, for a resolve (process/
    factory.md § Resolving conflicts): the default branch's commit the oldest of them, a merge, brought in. Then the
    commits checked are head ^base ^merged, the default branch's own being reviewed and merged there already: the
    merge's parents must be <base> and <merged>, <merged> on the default branch (this checkout's history), any later
    merge one of the default branch too (later_merges), and the merge may change, from git's own merge of the two, only the files that merge left
    conflicted. What the merge is checked for is that difference; anything else the run changed is a commit after
    it, checked as every commit is. <may_merge>, for a revision: it may merge the default branch in itself, when CD asks
    (CD, 2026-12-24: "factory should not reject merges"), at any point and more than once, and each such merge is held to
    the same rule, with or without a conflict."""
    git("bundle", "verify", bundle)
    git("fetch", "--no-tags", "--quiet", bundle, "HEAD:refs/factory/head")
    head = git("rev-parse", "--verify", "refs/factory/head^{commit}").strip()
    git("merge-base", "--is-ancestor", base, head)
    if merged:
        # The run's first commit is the merge the job started: its parents, then whatever merges follow it.
        first = git("rev-list", "--first-parent", "--reverse", "--parents", head, f"^{base}").splitlines()[:1]
        merge, *parents = first[0].split() if first else [""]
        if parents[:1] != [base] or (len(parents) > 1 and parents != [base, merged]):
            raise Refused(f"the merge's parents aren't the PR's head and {merged[:12]}, in that order")
        if not on_default_branch(merged):
            raise Refused(f"{merged[:12]} isn't on the default branch")
        made = [(merge, base, merged), *later_merges(head, base)]
    else:
        made = default_merges(head, base) if may_merge else []
    since = [head, f"^{base}"] + [f"^{theirs}" for _, _, theirs in made]
    commits = git("rev-list", *since).split()
    if not commits:
        raise Refused("the bundle has no new commits")
    merges = git("rev-list", "--min-parents=2", *since).split()
    if set(merges) != {sha for sha, _, _ in made}:
        if merged:
            raise Refused("a resolve's commits start with its merge of the default branch")
        # Before the count, which the other branch's commits would fill: "80 commits" said nothing of the merge.
        raise Refused(f"the commits include a merge ({merges[0][:12]}): only a revision merges, and only the default "
                      f"branch")
    # A merge of the default branch isn't one of the run's: the writer can add one to a run already at the cap.
    if len(commits) - len(made) > MAX_COMMITS:
        raise Refused(f"{len(commits) - len(made)} commits (cap {MAX_COMMITS})")
    autos = {}
    for merge, ours, theirs in made:
        auto, conflicted = auto_merge(ours, theirs)
        autos[merge] = auto
        if merged and theirs == merged and not conflicted:
            raise Refused("git merges the two cleanly: there's nothing for a resolve to decide")
        outside = sorted(set(git_names(git("diff", "--name-only", "-z", "--no-renames", auto, merge, binary=True)))
                         - set(conflicted))
        if outside:
            raise Refused(f"{outside[0]}: the merge commit changes a file git merged cleanly; a change the merge "
                          f"didn't need goes in a commit after it")
        # What the PR brings to the default branch, as merged: a protected path must be the default branch's own. Git's
        # merge can carry this PR's edit into one cleanly (the default branch moved a file the PR changed to a protected
        # name), so the merge's own difference from git's isn't enough.
        infrastructure = fallback_paths()
        brought = git_names(git("diff", "--name-only", "-z", "--no-renames", theirs, merge, binary=True))
        for path in brought:
            why = refused(path, infrastructure)
            if why:
                raise Refused(f"{path}: {why}; the merge brings this PR's change into it, which the factory never makes")
        # Two names that fold to one on a case-insensitive checkout, one from each side: neither parent had them both.
        case_collisions([merge], brought)
        # A conflict marker the resolution kept (git add clears a file's conflict whatever it still holds): a marker line
        # in a resolved file that neither side's version of it has.
        for path in conflicted:
            resolved = git("cat-file", "-p", f"{merge}:{path}", binary=True) if git(
                "ls-tree", merge, "--", path).strip() else b""
            sides = b"".join(git("cat-file", "-p", f"{rev}:{path}", binary=True) if git("ls-tree", rev, "--", path).strip()
                             else b"" for rev in (ours, theirs)).split(b"\n")
            for line in resolved.split(b"\n"):
                if CONFLICT_MARKER.match(line) and line not in sides:
                    raise Refused(f"{path}: the merge commit still holds a conflict marker")
    # What each commit is compared with: its parent, or git's own merge for a merge.
    against = {sha: [autos[sha], sha] if sha in autos else ["--root", "--no-commit-id", sha] for sha in commits}
    # Every commit, not only the final tree: each is pushed and each can be checked out.
    # moved: where a file now at a path was on the base; origin: the same for each version of a file; left: the paths
    # moved away from, and not used again since.
    paths, moved, origin, left = set(), {}, {}, set()
    for sha in reversed(commits):
        # Oldest first, each move followed back to the path the file had on the base.
        renames, names = moves(against[sha]), set()
        came = {new: moved.get(old, old) for new, old in renames.items()}
        moved = {**{path: was for path, was in moved.items() if path not in renames.values()}, **came}
        raw = commit_changes(sha, autos.get(sha))
        fields = raw.split(b"\0")
        for meta, path in zip(fields[0::2], fields[1::2]):
            if not meta:
                continue
            _, new_mode, _, blob, _ = meta.decode().split()
            try:
                name = path.decode()
            except UnicodeDecodeError:
                raise Refused("a changed file's name isn't UTF-8")
            if new_mode in (SYMLINK, GITLINK):
                raise Refused(f"{name}: symlinks and submodules aren't allowed")
            names.add(name)
            origin[blob] = moved.get(name, name)
        paths |= names
        left = (left - names) | set(renames.values())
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
    files = len(paths - left)
    if files > MAX_FILES:
        raise Refused(f"{files} files changed (cap {MAX_FILES})")
    # Every object the push would carry (commits with all their headers, trees with their names,
    # every file version including ones a later commit deletes): blobs size-capped, and the raw bytes
    # of all of them scanned. diff-tree --binary encodes binary contents and log formats skip extra
    # headers, so only the raw objects show everything.
    objects = [o.split(" ", 1) for o in git("rev-list", "--objects", *since).split("\n") if o]
    # What git's own merge wrote (a file both sides changed in different places, the trees above it) isn't the run's: only
    # what the resolution and the commits after it made. What the run wrote before the merge is still in the merge's tree,
    # and stays the run's.
    by_git = set()
    for merge, ours, _ in made:
        tree = {line.split()[2] for line in git("ls-tree", "-r", "-t", autos[merge]).split("\n") if line}
        tree.add(git("rev-parse", f"{autos[merge]}^{{tree}}").strip())
        before = git("rev-list", "--objects", ours, *since[1:]).split("\n")
        by_git |= tree - ({o.split(" ", 1)[0] for o in before if o} - by_git)
    objects = [o for o in objects if o[0] not in by_git]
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
        if kind == "blob" and size > MAX_BLOB_BYTES and not any(
                grows_a_large_file(rev, origin.get(sha, names.get(sha)), size) for rev in [base] + [m[2] for m in made]):
            raise Refused(f"a file version is {size} bytes (cap {MAX_BLOB_BYTES})")
        if TOKEN.search(body.decode("latin-1")):
            raise Refused(f"a {kind} contains a credential-like string")
    # Each commit's patch (binary contents included) and message, not just the final diff.
    total = 0
    for sha in commits:
        patch, size = (git("diff-tree", "-p", "--binary", "--no-color", "--no-ext-diff", "--no-textconv", "-U0",
                           how, *against[sha], binary=True) for how in ("--no-renames", "-M"))
        total += len(size)
        # Hunk by hunk: an added line that starts with `++` is still an added line (a `+++` test would skip it). The
        # whole-object scan above already sees every new file version; this names the commit.
        for _, _, text in added_lines(patch.decode("utf-8", errors="replace")):
            if TOKEN.search(text):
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


def details(sections):
    """The record under a post, in one dropdown: each section that has lines, under its own `###` heading. [] when none
    has any (process/writing-for-cd.md § GitHub Bodies)."""
    out = []
    for heading, lines in sections:
        if lines:
            out += [f"### {heading}", ""] + list(lines) + [""]
    return ["", f"<details><summary>{DETAILS}</summary>", ""] + out + ["</details>"] if out else []


def story(items):
    """What happened, in order, each with its date (a brief's what_happened: {when, what})."""
    return [f"- **{literal(i['when'])}:** {literal(i['what'])}" if i["when"].strip() else f"- {literal(i['what'])}"
            for i in items or () if i["what"].strip()]


def told_before(body):
    """The What happened lines a PR's description already holds, as the factory rendered them: a document revision
    publishes the description again, and the story goes on from there (revise_doc_guard.py). Markers, mentions and refs
    are neutralized again, since anyone who can edit the PR can edit them."""
    lines, inside = [], False
    for line in (body or "").replace("\r", "").split("\n"):
        if line == f"### {WHAT_HAPPENED}":
            inside = True
        elif inside and (line.startswith("#") or line == "</details>"):
            break
        elif inside and line.startswith("- ") and not TOKEN.search(line):
            lines.append(INVISIBLE.sub("", escape(line)))
    return lines


def cards(items):
    """A code brief's cards (user_changes, under_the_hood), one line each: title, weight, what, then why."""
    return [f"- **{literal(c['title'])}** ({literal(c['weight'])}): {literal(c['what'])}"
            + (f" {literal(c['why'])}" if c["why"].strip() else "") for c in items]


def check_line(v, label=""):
    return "- " + (f"**{label}:** " if label else "") + literal(v["what"]) \
        + (f": {literal(v['note'])}" if v["note"].strip() else "")


def verification_gaps(items):
    """The checks CD has to know about before approving: failed, then needs a look, then not tested."""
    return [check_line(v, label) for state, label, _ in VERIFICATION if state != "verified"
            for v in items if v["state"] == state]


def verification_lines(items, covers=""):
    """How it was verified, as CD reads it to approve: a code stage's items ({what, state, note}) counted by state, what
    the passing ones cover (`covers`), then the gaps. The checks that passed are listed in the dropdown (checked()). A
    doc revision's items are strings (revise-doc.schema.json) with no state to tell a gap by, so all are listed here."""
    if all(isinstance(v, str) for v in items):
        return bullets(items)
    counts = [(sum(1 for v in items if v["state"] == state), words) for state, _, words in VERIFICATION]
    count = ", ".join(f"{n} {words}" for n, words in counts[-1:] + counts[:-1] if n) + "."
    gaps = verification_gaps(items)
    return [f"{count} {literal(covers)}".rstrip()] + ([""] + gaps if gaps else [])


def checked(items):
    """The checks that passed, for the dropdown's What was checked."""
    return [check_line(v) for v in items if not isinstance(v, str) and v["state"] == "verified"]


def where_it_fits(items):
    """The line that ends How it works: the modules the change passes through, in the order data flows, each a code
    span when it's a plain path and literal text otherwise, marked new or changed."""
    if not items:
        return []
    steps = [(f"`{escape(m['module'])}`" if BRIEF_PATH.fullmatch(m["module"]) else literal(m["module"]))
             + FITS.get(m["change"], "") for m in items]
    return ["", "**Where it fits:** " + " → ".join(steps)]


def copy_line(name, data):
    """A machine-readable copy for the app (factory-brief, factory-verification): markers.py's escaping, plus `*`, so
    no line of it reads as one the record's readers find by substring (`**Escalated:**`), and
    `/` and GH-'s `-`, so no issue reference escape() took out of the prose (`GH-5`, `.../issues/9`) is back in the
    raw text. Each is a JSON escape: json.loads gives back what was written."""
    line = markers.marker(name, data).replace("*", "\\u002a").replace("/", "\\/")
    return re.sub(r"(?i)(gh)-", r"\1\\u002d", line)


def copy_left_out(what):
    """The agent record's line when a copy would have pushed the text past MAX_POST (markers.fit)."""
    return (f"- **Machine-readable copy:** left out, since it would have made the {what} longer than GitHub allows; "
            f"everything above still holds")


def with_copy(build, line):
    """build(line), the text with its copy, when it fits in MAX_POST (markers.fit); else the text without it, which
    says so (build(None, True)) when that fits too, or says nothing (build(None)), so a copy never costs a post."""
    text, kept = markers.fit(lambda copy: build(copy, True), line, MAX_POST)
    return text if kept or len(text.encode()) <= MAX_POST else build(None)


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


# Overlaps open PRs (D7 rule 6): at most this many PRs, and files each, then "and N more"; and at most this many bytes,
# MAX_EVIDENCE's way, so the list never costs the post (a path outside printable ASCII renders several times longer).
MAX_OVERLAP_PRS = 10
MAX_OVERLAP_FILES = 5
MAX_OVERLAP_TITLE = 80
MAX_OVERLAP_BYTES = 8_000
OVERLAP_RESULTS = {
    "clean": "merges cleanly",
    "theirs": "it already conflicts with the default branch, so the two weren't tested together",
    "untested": "the merge wasn't tested",
}
LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})(?:\[bot\])?")


def overlap_record(text):
    """open_work.py overlaps's record, checked. Raises Refused."""
    try:
        rec = json.loads(text)
    except ValueError:
        raise Refused("the overlaps record isn't JSON")
    if not isinstance(rec, dict) or set(rec) != {"error", "prs", "truncated", "partial"} \
            or not isinstance(rec["error"], str) or not isinstance(rec["prs"], list) \
            or not isinstance(rec["truncated"], bool) or len(rec["prs"]) > 100 \
            or not isinstance(rec["partial"], int) or isinstance(rec["partial"], bool) or rec["partial"] < 0:
        raise Refused("the overlaps record isn't open_work.py's")
    strs = lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v)  # noqa: E731
    for pr in rec["prs"]:
        if not isinstance(pr, dict) or not {"number", "draft", "title", "author", "shared", "result"} <= set(pr) \
                or not isinstance(pr["number"], int) or isinstance(pr["number"], bool) or pr["number"] < 1 \
                or not isinstance(pr["draft"], bool) or not isinstance(pr["title"], str) \
                or not isinstance(pr["author"], str) or not strs(pr["shared"]) or not strs(pr.get("since", [])) \
                or not strs(pr.get("conflicts", [])) or pr["result"] not in (*OVERLAP_RESULTS, "conflicts"):
            raise Refused("the overlaps record has an entry that isn't open_work.py's")
    return rec


def overlap_path(path):
    """A shared or conflicting path, as path_text() renders it, unless it looks like a credential (D2 rule 3)."""
    return "(a path not shown: it holds a credential-like string)" if TOKEN.search(path) else path_text(path)


def overlap_lines(text, key="shared", prefix="- "):
    """The Overlaps open PRs lines: the open PRs that change a file this run changes (`shared`, the whole PR's; `since`,
    a segment's or revision's own), and whether each would merge. [] when there's no record or no overlap."""
    if not (text or "").strip():
        return []
    try:
        rec = overlap_record(text)
    except Refused as e:
        return [f"{prefix}**Overlaps open PRs:** not checked: {e}."]
    if rec["error"]:
        # Never a credential-like string, from anywhere (D2 rule 3).
        why = "" if TOKEN.search(rec["error"]) else f" ({literal(rec['error'][:300])})"
        return [f"{prefix}**Overlaps open PRs:** not checked: the open PRs couldn't be read{why}."]
    prs = [pr for pr in rec["prs"] if pr.get(key)]
    partial = (f"; {rec['partial']} open PRs change over 100 files each, and only their first 100 were compared"
               if rec["partial"] else "")
    if not prs:
        if not (partial or rec["truncated"]):
            return []
        among = " among the 100 most recently updated open PRs" if rec["truncated"] else " in the files compared"
        return [f"{prefix}**Overlaps open PRs:** none found{among}{partial}."]
    lines = [f"{prefix}**Overlaps open PRs** (found by the factory, not the agent"
             + ("; it read the 100 most recently updated" if rec["truncated"] else "") + partial + "):"]
    inner = "  " + prefix
    size = len(lines[0].encode())
    for i, pr in enumerate(prs[:MAX_OVERLAP_PRS]):
        title = pr["title"] if len(pr["title"]) <= MAX_OVERLAP_TITLE else pr["title"][:MAX_OVERLAP_TITLE - 1] + "…"
        title = "(its title isn't shown: it holds a credential-like string)" if TOKEN.search(pr["title"]) \
            else f'"{literal(title)}"'
        who = "someone" if TOKEN.search(pr["author"]) else pr["author"] if LOGIN.fullmatch(pr["author"]) \
            else literal(pr["author"])
        shared = pr[key]
        files = ", ".join(overlap_path(f) for f in shared[:MAX_OVERLAP_FILES])
        if len(shared) > MAX_OVERLAP_FILES:
            files += f" and {len(shared) - MAX_OVERLAP_FILES} more"
        if pr["result"] == "conflicts":
            where = pr.get("conflicts") or []
            result = "**conflicts**" + (" in " + ", ".join(overlap_path(f) for f in where[:MAX_OVERLAP_FILES]) if where
                                        else "") + (f" and {len(where) - MAX_OVERLAP_FILES} more"
                                                    if len(where) > MAX_OVERLAP_FILES else "")
        else:
            result = OVERLAP_RESULTS[pr["result"]]
        draft = " (draft)" if pr["draft"] else ""
        line = f'{inner}#{pr["number"]}{draft} {title} by {who}: both change {files}; {result}'
        size += len(line.encode()) + 1
        if size > MAX_OVERLAP_BYTES:
            return lines + [f"{inner}and {len(prs) - i} more open PRs change the same files"]
        lines.append(line)
    if len(prs) > MAX_OVERLAP_PRS:
        lines.append(f"{inner}and {len(prs) - MAX_OVERLAP_PRS} more open PRs change the same files")
    return lines


def fit(render, overlaps, cap):
    """render(overlaps), or, when the overlap list alone takes it past cap bytes, render() with one line in its place:
    the list is information, and never costs the post (D7 rule 6)."""
    text = render(list(overlaps))
    if overlaps and len(text.encode()) > cap:
        text = render(["- **Overlaps open PRs:** not shown: this post has no room left for the list."])
    if overlaps and len(text.encode()) > cap:
        text = render([])
    return text


def read_overlaps():
    """The overlaps record's text, from the file OVERLAPS names, or ''. A file that can't be read is a line saying so."""
    path = os.environ.get("OVERLAPS", "")
    if not path:
        return ""
    try:
        return pathlib.Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return '"unreadable"'


def knowledge_lines(label="Knowledge opened"):
    """The run's knowledge dropdown (knowledge_record.py) for the record the workflow passes in KNOWLEDGE (the agent
    job's output), counted against this checkout, the default branch's: [] when the workflow passes none. It never
    refuses: a record that's missing or doesn't check is one "not recorded" line."""
    if "KNOWLEDGE" not in os.environ:
        return []
    try:
        return knowledge_record.dropdown(os.environ["KNOWLEDGE"], knowledge_record.View("."), label)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return knowledge_record.not_recorded("the record couldn't be rendered")


def stopped_marker(result, head, resolve=False):
    """The head's stop record for a code revision or resolve (unfinished.py stopped), from the workflow's STOPPED_PR and
    STOPPED_BASE (head-state's for the head the run started from): what work is left at the head it pushed. The more of
    its own (a finding that starts "Unfinished", a gate stop, or NEXT_GATE: an execution's gate still to pass) and its
    base's (unfinished.carried: a revision takes the requests a revision before it kept, a resolve none). '' when the workflow names no PR, and for a resolve of a head no record covers (a
    merge never says a push it didn't make is done)."""
    pr, base = os.environ.get("STOPPED_PR", ""), os.environ.get("STOPPED_BASE", "")
    if not pr:
        return ""
    if not pr.isdigit() or base not in ("",) + unfinished_records.HEAD_STATES:
        raise Refused("bad STOPPED_PR or STOPPED_BASE")
    if resolve and base == "unrecorded":
        return ""
    run = int(os.environ.get("GITHUB_RUN_ID") or 0)
    own = unfinished_records.result_work(result, bool(os.environ.get("NEXT_GATE")))
    # Finished clean (unfinished.result_ready), so the factory hands the PR over ready once CI passes: a revision's or a
    # CI fix's own result says so; a resolve answers nothing, so only a head that was ready before it stays ready
    # (STOPPED_BASE_READY, head-ready's for the head it started from).
    ready = unfinished_records.result_ready(result) and (not resolve or os.environ.get("STOPPED_BASE_READY") == "yes")
    return markers.marker(unfinished_records.STOPPED, unfinished_records.stopped(
        int(pr), head, run, unfinished_records.carried(own, base, resolve), ready))


def fit_knowledge(render, knowledge):
    """A body or comment with its knowledge dropdown, or a smaller one (its `smaller`) when it would take the post past
    MAX_POST, or the one line that stands in for it when none fits, or neither when that line would take it past too:
    the record never costs the post."""
    text = render(knowledge)
    if not knowledge or len(text.encode()) <= MAX_POST:
        return text
    # A smaller dropdown first (knowledge_record.Lines: the call details, then the file lists, left out), then the line.
    for smaller in (*getattr(knowledge, "smaller", ()), knowledge_record.not_recorded("left out: this post is at its size cap")):
        text = render(smaller)
        if len(text.encode()) <= MAX_POST:
            return text
    return render([])


# mcp_check.py's `soft` output, as soft_output() writes it: `name:not-connected` or `name:tool-missing=tool+tool`,
# comma-separated. The two files are frozen apart, so each states the format; test_mcp_check round-trips them.
_TOOL = r"[A-Za-z][A-Za-z0-9_-]{0,63}"
SOFT_PAIR = re.compile(rf"([a-z][a-z0-9-]{{0,30}}):(?:(not-connected)|tool-missing=({_TOOL}(?:\+{_TOOL})*))")
SOFT_CAP = 8
SOFT_UNREADABLE = ("**An optional service wasn't available to this run** (the factory couldn't read which). The agent "
                   "worked without it, so nothing it says about that service was checked by the run.")


def soft_pairs(raw):
    """mcp_check.py's `soft` value as (name, tools) pairs, tools None for a service that wasn't connected; None when it
    doesn't parse, and [] when it's empty."""
    raw = (raw or "").strip()
    if not raw:
        return []
    pairs = []
    for item in raw.split(","):
        m = SOFT_PAIR.fullmatch(item)
        if not m:
            return None
        pairs.append((m.group(1), m.group(3).split("+") if m.group(3) else None))
    return pairs


SOFT_BAD = "unreadable"


def soft_union(*raws):
    """The `soft` values of one deliverable's runs (a resumed session's earlier runs and this one) as one value: well-formed
    pairs, each once, in order. A value that doesn't parse makes the whole result SOFT_BAD, which soft_notice words as its
    fixed line (and which stays so through later unions): a miss that can't be read is never silently dropped. Pairs past
    SOFT_CAP are dropped, which no stage reaches: each lists at most four services."""
    seen = []
    for raw in raws:
        if raw is None or raw == "":
            continue
        pairs = soft_pairs(raw) if isinstance(raw, str) else None
        if pairs is None:
            return SOFT_BAD
        for name, tools in pairs:
            code = "not-connected" if tools is None else "tool-missing=" + "+".join(tools)
            if f"{name}:{code}" not in seen:
                seen.append(f"{name}:{code}")
    return ",".join(seen[:SOFT_CAP])


def soft_notice(raw):
    """The paragraph a PR body or comment carries when an optional MCP service (`required: false`) wasn't available to
    the run: mcp_check.py's `soft` output, from the frozen job record, rebuilt here from validated names and fixed
    phrases, so neither the runtime's text nor the agent's can shape it. "" when nothing was missing; a fixed line
    when the value can't be read, never nothing."""
    pairs = soft_pairs(raw)
    if pairs is None:
        return SOFT_UNREADABLE
    if not pairs:
        return ""
    said = []
    for name, tools in pairs:
        if tools is None:
            said.append(f"`{name}` wasn't connected, so the agent had no data from it")
        else:
            said.append(f"`{name}` connected but didn't offer {', '.join(f'`{t}`' for t in tools)}; any other tools "
                        "listed for it were available")
    return ("**Optional services missing from this run:** " + "; ".join(said) + ". The run went on without them, "
            "and nothing the agent says about what they hold was checked by the run.")


# The files the agent left in the checkout without committing them (agent_job.sh bundle's `leftovers`): how many name.
MAX_LEFTOVERS_SHOWN = 10
LEFTOVERS_UNREADABLE = ("**Not published:** the agent left files in the checkout it never committed, and the factory "
                        "couldn't read which. They're in this run's leftovers artifact for 7 days.")


def leftovers_notice(raw, upload=""):
    """The paragraph a post carries when the agent left untracked files it never committed (LEFTOVERS, agent_job.sh
    bundle's output: {n, paths, kept}). They aren't published, which loses nothing that was committed, and the run's
    leftovers artifact keeps them, so CD can fetch one that was meant to be part of the work, unless its upload failed
    (upload, the step's outcome), which the paragraph says. "" when there were none; a fixed line when the value can't
    be read."""
    if not raw.strip():
        return ""
    try:
        data = json.loads(raw)
    except ValueError:
        return LEFTOVERS_UNREADABLE
    n, paths, kept = (data.get(k) for k in ("n", "paths", "kept")) if isinstance(data, dict) else (None, None, None)
    edits = data.get("edits", []) if isinstance(data, dict) else None
    if not (isinstance(n, int) and not isinstance(n, bool) and isinstance(paths, list) and isinstance(edits, list)
            and (n > 0) == bool(paths) and (n > 0 or edits)
            and all(isinstance(x, str) and x for x in paths + edits) and isinstance(kept, int) and not isinstance(kept, bool)
            and 0 <= kept <= n):
        return LEFTOVERS_UNREADABLE
    # A question stop's changes to tracked files, never committed: no artifact holds them.
    lost = ("**Lost:** the agent had changed " + ", ".join(path_text(x) for x in edits[:MAX_LEFTOVERS_SHOWN])
            + (f", and {len(edits) - MAX_LEFTOVERS_SHOWN} more," if len(edits) > MAX_LEFTOVERS_SHOWN else "")
            + " without committing it when it stopped to ask. Your answer starts from what it committed.") if edits else ""
    if not n:
        return lost
    shown = [path_text(x) for x in paths[:MAX_LEFTOVERS_SHOWN]]
    more = n - len(shown)
    where = ("Their upload failed, so nothing keeps them." if upload == "failure"
             else "They're in this run's leftovers artifact for 7 days." if kept == n
             else f"This run's leftovers artifact keeps {kept} of them for 7 days: links, very large files and names "
                  f"an upload can't take are left out.")
    return (f"**Not published:** the agent left {n} file{'s' if n != 1 else ''} in the checkout it never committed: "
            + ", ".join(shown) + (f", and {more} more" if more > 0 else "") + f". {where} If one was meant to be part "
            "of the work, add it in a revision.") + (f"\n\n{lost}" if lost else "")


EVIDENCE_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(png|webm|zip)")
EVIDENCE_KINDS = {"png": "screenshot", "webm": "video", "zip": "trace"}
RUN_URL = re.compile(r"https://[A-Za-z0-9.-]+/[A-Za-z0-9_.-]+/([A-Za-z0-9_.-]+)/actions/runs/([0-9]+)")
ARCHIVE_ROOT = re.compile(r"/[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*")
ARTIFACT_ID = re.compile(r"[0-9]{1,20}")
# The Browser evidence section's share of a PR body or comment (MAX_POST is the whole): past it, the manifest lines
# give way to one line pointing at the report, so evidence never costs the run.
MAX_EVIDENCE = 12_000
# The dropdown's summary in a PR body, which a later run may rewrite: it names whose record it is.
BODY_KNOWLEDGE = "Knowledge opened by the run that wrote this"


def chapter_lines(rec):
    """The video's chapters (evidence.py's optional `chapters`: where each caption of the filmed pass first shows), as
    the lines that go under the video's link, `0:24` and the caption, at most half of MAX_EVIDENCE and the rest left to
    the report, which also holds any evidence.py couldn't fit in the record (its dropped list then names chapters.json
    first). [] without any. Raises Refused for chapters evidence.py wouldn't write; their text is agent text, which
    evidence_record checks with the rest."""
    if "chapters" not in rec:
        return []
    chapters = rec["chapters"]
    if rec.get("video") is not True or not isinstance(chapters, list) or not 0 < len(chapters) <= 50:
        raise Refused("the video's chapters aren't evidence.py's")
    lines, last, more = ["- **The video's chapters,** where each caption first shows:"], 0, 0
    # The heading and the line that points at the report count too.
    size = len(lines[0].encode()) + 1 + len("  - And 50 more, in the report.") + 1
    for c in chapters:
        if not isinstance(c, dict) or set(c) != {"step", "at_ms", "text"} \
                or c["step"] is not None and (not isinstance(c["step"], int) or isinstance(c["step"], bool)
                                              or not 1 <= c["step"] <= 999) \
                or not isinstance(c["at_ms"], int) or isinstance(c["at_ms"], bool) \
                or not last <= c["at_ms"] <= 24 * 3600 * 1000 \
                or not isinstance(c["text"], str) or not 0 < len(c["text"]) <= 300 or not c["text"].strip() \
                or not c["text"].isprintable():
            raise Refused("the video's chapters aren't evidence.py's")
        last = c["at_ms"]
        m, sec = divmod(last // 1000, 60)
        line = f"  - `{f'{m // 60}:{m % 60:02}:{sec:02}' if m >= 60 else f'{m}:{sec:02}'}` {literal(c['text'])}"
        size += len(line.encode()) + 1
        if more or size > MAX_EVIDENCE // 2:
            more += 1
        else:
            lines.append(line)
    trimmed = bool(rec["dropped"]) and isinstance(rec["dropped"][0], dict) and rec["dropped"][0].get("file") == "chapters.json"
    if trimmed:
        return lines + ["  - And more, in the report."]
    return lines + ([f"  - And {more} more, in the report."] if more else [])


def evidence_record(text):
    """evidence.py's record, checked, with what its kept files say was kept (report, video, trace: which uploads it
    made). Raises Refused."""
    try:
        rec = json.loads(text)
    except ValueError:
        raise Refused("the evidence record isn't JSON")
    if not isinstance(rec, dict) or not {"files", "dropped"} <= set(rec) \
            or set(rec) - {"files", "dropped", "video_in_report", "issue", "run", "chapters"} \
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
    chapter_lines(rec)
    texts += [c["text"] for c in rec.get("chapters", ())]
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
        return [f"{EVIDENCE_HIDDEN}{why}. The run's artifacts still hold what was uploaded."]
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
        lines.append(f"{EVIDENCE_LINKS}{', '.join(links)}. The report has {has} and what each "
                     f"shows.")
        lines += chapter_lines(rec)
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


# A follow-up's lines around its heading: the divider before it, the box CD unticks, and why it wasn't done here.
# follow_ups.py reads them back.
DIVIDER = "---"
FILE_IT = "File this as an issue"
NOT_NOW = "**Why not now:**"


def later(items, level, box=False, ids=False):
    """Work for later, each item after a divider and under a small heading of its own so CD can tell them apart (CD,
    2026-12-23): its box when ticking it files it, what it is, then why it wasn't done here."""
    lines = []
    for i, f in enumerate(items, 1):
        # Blank lines around it: straight under a paragraph, a divider would make that paragraph a heading.
        lines += [DIVIDER, "", f"{level} {f'F{i}: ' if ids else ''}{literal(f['title'])}", ""]
        lines += [f"- [x] {FILE_IT}", ""] if box else []
        lines += [literal(f["summary"]), ""]
        lines += [f"{NOT_NOW} {literal(f['why_not_now'])}", ""] if f.get("why_not_now", "").strip() else []
    return lines if box else lines[:-1]


def left_to_do(result):
    """What the run couldn't do itself (outbound), before The problem, as an Approval Brief has it. Never in a dropdown,
    where CD would miss it; nor are the questions that didn't stop the run (open_questions())."""
    todo = bullets(result.get("outbound") or [])
    return ["## What you need to do", "", "The run couldn't do these itself:", ""] + todo + [""] if todo else []


def open_questions(result):
    """The run's questions that didn't stop it (deferred), after what CD approves."""
    asked = bullets(result.get("deferred") or [])
    return ["", "## Open questions", "", "None of these stopped the work:", ""] + asked if asked else []


def stop_notes(result):
    """What a stop that opened no PR leaves CD (outbound and deferred), for its comment: a PR's description lists both,
    and without one the comment is the only place they're said. "" when there is neither."""
    out = []
    for key, says in (("outbound", "**What you need to do:** the run couldn't do these itself."),
                      ("deferred", "**Open questions:** none of these stopped the run.")):
        said = bullets(result.get(key) or [])
        if said:
            out += ["", says, ""] + said
    return "\n".join(out)


def fit_post(text, kept):
    """A comment cut to what GitHub takes, at a line's end: its footer stays, what the cut left open is closed, and it
    says where the whole of it is (kept). One that fits is returned as it is."""
    if len(text.encode()) <= POST_LIMIT:
        return text
    lines = text.rstrip("\n").split("\n")
    footer = [lines.pop()] if lines[-1].startswith("<sub>") else []
    room = POST_LIMIT - 1_000 - len("".join(footer).encode())
    out, size = [], 0
    for line in lines:
        size += len(line.encode()) + 1
        if size > room:
            break
        out.append(line)
    fence = None
    for line in out:
        m = FENCE.match(line)
        if m:
            fence = None if fence else re.match(r"\s*(`+|~+)", line).group(1)
    out += [fence] if fence else []
    body = "\n".join(out)
    out += [""] + ["</details>"] * max(0, body.count("<details>") - body.count("</details>"))
    out += ["", f"**Cut to fit GitHub's limit:** {len(lines) - len(body.splitlines()) + (1 if fence else 0)} more lines are left out. {kept}", ""]
    return "\n".join(out + footer) + "\n"


def after_section(top, heading, lines):
    """A document's top with lines at the end of its section of that name, or at its own end when it has none."""
    out, at, inside, fenced = top.split("\n"), None, False, False
    for i, line in enumerate(out):
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced and line.startswith("## "):
            if inside:
                at = i
                break
            inside = line[3:].strip() == heading
    if at is None:
        return "\n".join(out + lines)
    while out[at - 1] == "":
        at -= 1
    return "\n".join(out[:at] + lines + out[at:])


# The evidence line that belongs on top: its links, or why it isn't shown (evidence_lines()).
EVIDENCE_LINKS = "- **From this run, kept 90 days:** "
EVIDENCE_HIDDEN = "- Not shown: "


def evidence_parts(evidence):
    """The Browser evidence lines as (what goes on top, as a paragraph of its own; the rest, for the dropdown)."""
    top, rest = [], []
    for line in evidence:
        if line.startswith(EVIDENCE_LINKS) and not top:
            top = ["", "**Browser evidence,** from this run, kept 90 days: " + line[len(EVIDENCE_LINKS):]]
        elif line.startswith(EVIDENCE_HIDDEN) and not top:
            top = ["", "**Browser evidence** isn't shown: " + line[len(EVIDENCE_HIDDEN):]]
        else:
            rest.append(line)
    return top, rest


def code_sections(result, stage, paths, flags, focus_error, evidence, user_changes, hygiene, open_findings,
                  overlaps=()):
    """A code PR's sections above the dropdown, rendered from the result's brief in the template's fixed order: what CD
    needs to approve it. How it was done is in code_record()."""
    brief, lines = result["brief"], []
    lines += ["## The problem", "", literal(brief["problem"])]
    lines += ["", f"## {user_changes}", ""] + (cards(brief["user_changes"]) or ["Nothing visible."])
    lines += ["", "## What you're approving", ""]
    for i, d in enumerate(brief["decisions"], 1):
        # The renderer supplies "Rather than"; drop the agent's own copy of it.
        alt = re.sub(r"(?i)^\s*rather than[\s,:]*", "", d["rejected"])
        rejected = f" Rather than {literal(alt)}" if alt.strip() else ""
        lines.append(f"{i}. **{literal(d['choice'])}**{rejected}")
    if stage == "execute":
        lines += ["", "## Deviations from the approved plan", ""] + (bullets(brief["deviations"]) or ["None."])
    scope = brief["scope"]
    lines += open_questions(result)
    lines += ["", "## Scope", ""]
    for key, label in (("tackled", "Tackled"), ("not_tackled", "Not tackled"), ("deferred", "Deferred")):
        if any(s.strip() for s in scope[key]):
            lines += [f"- **{label}:**"] + bullets(scope[key], "  - ")
    if result["add_ons"]:
        lines += ["", "## Add-ons beyond the plan" if stage == "execute" else "## Add-ons beyond the issue", ""]
        lines += [f"- **{literal(a['what'])}**: {literal(a['why'])}" for a in result["add_ons"]]
    if result["follow_ups"]:
        if stage == "execute":
            lines += ["", "## Follow-ups", "", "Checked items become issues when you merge this PR; each is triaged, "
                      "then held until you add `factory:go`. Uncheck any you don't want.", "", FOLLOW_UPS_OPEN, ""]
        else:
            lines += ["", "## Follow-ups to file by hand", "",
                      "A direct fix files no follow-ups automatically; open an issue for any you want.", ""]
        # Each item's ID is its place in the list: the filing keeps it, so CD's edits to the checklist and a
        # re-run file each item once (follow_ups.py).
        lines += later(result["follow_ups"], "###", box=stage == "execute", ids=True)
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
    lines += list(overlaps)
    lines += bullets(brief["review_focus"])
    lines += hygiene + open_findings
    lines += ["", "## How it was verified", ""] + verification_lines(brief["verification"], brief.get("covers", ""))
    return lines + evidence_parts(evidence)[0]


def code_record(result, paths, exists, evidence):
    """A code PR's dropdown: what happened, why, how and when, for a reviewer now and for CD coming back later."""
    brief = result["brief"]
    passed = checked(brief["verification"])
    for a in result["add_ons"]:
        files = ", ".join(path_text(p) for p in a["paths"])
        passed.append(f"- **Add-on, {literal(a['what'])}** (files: {files}): {literal(a['verified'])}")
    files = []
    for f in brief["files"]:
        path = f["path"]
        mark = "" if exists(path) else " (new)" if path in paths else " (not found in the repository)"
        files.append(f"- `{path}`{mark}: {literal(f['role'])}")
    learn = ["#### Files, in reading order", ""] + files
    concepts = [c for c in brief["concepts"] if c["term"].strip()]
    if concepts:
        learn += ["", "#### Concepts", ""] + [f"- **{literal(c['term'])}**: {literal(c['meaning'])}" for c in concepts]
    return details([(WHAT_HAPPENED, story(brief.get("what_happened"))),
                    ("What was checked", passed),
                    ("Browser evidence", evidence_parts(evidence)[1]),
                    ("Under the hood", cards(brief["under_the_hood"])),
                    ("How it works", [literal(brief["how_it_works"])] + where_it_fits(brief["where_it_fits"])),
                    ("Learn the change", learn)])


def pr_body(result, issue, run_url, paths, stage="implement", exists=None, present=None, plan_gates=None,
            flags=(), focus_error="", release=None, evidence=(), user_changes=USER_CHANGES_HEADING, revisable=None,
            parts=None, document=None, moved=None, head="", overlaps=(), knowledge=(), notes="", told=None):
    """The PR description, in two parts (process/writing-for-cd.md § GitHub Bodies): what CD needs to approve it, then a
    dropdown with what happened, why, how and when. A code PR's is rendered from the result's brief, in the template's
    fixed order; a document PR's is the committed document's own (`document`, published_document(): a plan's or spec's
    Approval Brief, a split record), with the factory's lines around it and its how in the dropdown (two_parts()).
    `told` is a document's What happened, rendered, when it isn't the result's own (a revision's: told_before()).
    `parts` is a split's, from its split record. `exists` says whether a
    path is in the base checkout (the default branch), to mark a key file new or not found. `present` is the changed
    paths that still exist at the head (a moved file counts once, at its new path); defaults to `paths`.
    `flags` is focus_flags() over the whole PR; `focus_error` says why the rules didn't load. `user_changes`
    is the heading over brief.user_changes (read_user_changes_heading()). `revisable` says whether
    factory-revise-trigger acts on this PR, which the footer tells CD: every stage's but a split's, by default.
    `moved` is (the base the agent worked on, the one its commits were replayed onto), when they were. `head` is the
    commit a code PR's body describes: its machine-readable copy of the brief (factory-brief, for the app) carries it,
    and is left out, with a line in the record saying so, when it would push the body past MAX_POST (markers.fit).
    `overlaps` is overlap_lines() over the whole PR: a code PR lists them under Review focus. `knowledge` is the
    knowledge dropdown of the run that wrote this body (knowledge_lines()), after the agent record;
    the copy goes before it does when the body is at its size cap. `notes` is the workflow's own notices (an optional
    MCP service the run went without, and the email note), after the opening line."""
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
    if notes:
        lines += [notes, ""]
    if result.get("status") == "unfinished":
        lines += [f"**Unfinished:** the run stopped before it finished, with this left: {literal(result['reason'])} "
                  f"The issue's comment says how to carry it on.", ""]
    if result.get("status") == "needs-input":
        lines += [f"**Waiting on your answer:** the run stopped to ask you something, on the issue. This PR holds the "
                  f"work so far, and your answer there carries it on from here. {literal(result['reason'])}", ""]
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
        top, how = (document, []) if stage == "split" else two_parts(document)
        words = len(top.split())
        top = after_section(top, "What you're approving", open_questions(result))
        if hygiene:
            top = after_section(top, "Review focus", hygiene if "## Review focus" in top.split("\n")
                                else ["", "## Review focus", ""] + hygiene)
        lines += left_to_do(result) + [top, "", f"Refs #{issue}"]
        lines += details([(WHAT_HAPPENED, story(result.get("what_happened")) if told is None else list(told))] + how)
    else:
        # The walkthrough opens with the whole change in one paragraph, after the status lines.
        if result["brief"]["summary"].strip():
            lines += [literal(result["brief"]["summary"]), ""]
        lines += left_to_do(result)
        lines += code_sections(result, stage, paths, flags, focus_error, evidence, user_changes, hygiene,
                               open_findings, overlaps)
        lines += ["", f"Fixes #{issue}"] + code_record(result, paths, exists, evidence)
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
    record.append(f"- **Length:** {words} words above the dropdowns (target {target})")
    record.append(f"- **Run:** [factory {stage}]({run_url}); files changed: {len(present)}")
    if moved:
        record.append(f"- **Moved onto a newer base:** the agent worked on `{moved[0][:12]}`; its commits were replayed "
                      f"onto `{moved[1][:12]}`, the default branch's tip, because a workflow changed there during the run")
    listed = len(record)
    if minor:
        record += ["", "### Open minor findings", ""]
        record += [f"- {literal(f['location'])}: {literal(f['summary'])}" for f in minor]
    if revisable is None:
        revisable = stage != "split"
    # factory-revise-trigger revises a code, spec or plan PR (factory/<n>-impl, -spec, -plan), never a split's or a
    # retired advisor comparison's (factory/<n>-impl-<advisor>).
    footer = ("To have it revise this PR, submit a review that requests changes, or comment and add the "
              "`factory:revise` label." if revisable else
              "It doesn't revise this PR: push fixes yourself or close it.")
    footer = f"<sub>Opened by the factory, which never merges. {footer}</sub>"
    dropdown = [""] + list(knowledge) if knowledge else []

    def build(copy, tried=False):
        # After the record and the knowledge dropdown, the copy, just above the footer, which stays last.
        left_out = [copy_left_out("description")] if tried and not copy else []
        return "\n".join(lines + ["", "<details><summary>Agent record</summary>", ""] + record[:listed] + left_out
                         + record[listed:] + ["", "</details>"] + dropdown + [""] + ([copy, ""] if copy else [])
                         + [footer]) + "\n"
    if code and re.fullmatch(r"[0-9a-f]{40}", head):
        # A move onto a newer base replays the commits without checking them again: the copy names where they ran.
        # When the project's review rules rate the risk above the agent, the copy says so, as the Risk line does.
        raised, risk = focus_tier(flags), result["brief"]["risk"]["tier"]
        rules = sorted({rule["name"] for rule, hits in flags if rule["tier"] == raised and any(not n for _, n in hits)})
        copy = {"v": 1, "head": head, **({"moved_from": moved[0]} if moved else {}),
                **({"risk": {"tier": raised, "by": rules}} if raised and TIERS.index(raised) > TIERS.index(risk)
                   else {}),
                "brief": result["brief"]}
        return with_copy(build, copy_line("brief", copy))
    return build(None)


def main():
    if sys.argv[1:2] == ["soft-notice"]:
        # A report job's comment: the notice for MCP_SOFT (the agent job's `mcp-soft` output) and, given the run's result,
        # the external review's, after a blank line, or nothing.
        try:
            result = json.loads(pathlib.Path(sys.argv[2]).read_text()) if len(sys.argv) > 2 else None
        except (OSError, ValueError):
            result = None
        notice = "\n\n".join(n for n in (soft_notice(os.environ.get("MCP_SOFT", "")),
                                          external_notice(result if isinstance(result, dict) else None)[0]) if n)
        if notice:
            print(f"\n{notice}")
        return 0
    if sys.argv[1:2] == ["fit"] and len(sys.argv) == 4:
        post = pathlib.Path(sys.argv[2])
        post.write_text(fit_post(post.read_text(), f"All of it is in this run's {sys.argv[3]} artifact for 30 days."))
        return 0
    if sys.argv[1:2] == ["stop-notes"]:
        notes = stop_notes(json.loads(pathlib.Path(sys.argv[2]).read_text()))
        # Nothing is lost that planning keeps with its session: CD's answer goes on from it (factory-plan.yml, WORK_KEPT).
        left = "" if os.environ.get("WORK_KEPT") == "yes" else \
            leftovers_notice(os.environ.get("LEFTOVERS", ""), os.environ.get("LEFTOVERS_UPLOAD", ""))
        for part in (notes, f"\n{left}" if left else ""):
            if part:
                print(part)
        return 0
    if sys.argv[1:2] == ["settle"] and len(sys.argv) == 2:
        # The result on stdin: printed as it's published when settle() changes it, nothing when it doesn't.
        result = json.load(sys.stdin)
        if (settled := settle(result)) is not result:
            print(json.dumps(settled))
        return 0
    if sys.argv[1:2] == ["unanswered"]:
        for line in unanswered_lines(json.loads(pathlib.Path(sys.argv[2]).read_text())):
            print(line)
        return 0
    if sys.argv[1:2] == ["merged-in"]:
        try:
            made = default_merges(*sys.argv[2:4])
        except Refused:
            made = []  # the check says why
        if made:
            print(made[-1][2])
        return 0
    if sys.argv[1:2] == ["limits"]:
        try:
            print(limits(*sys.argv[2:3] or [""]))
        except Refused as e:
            print(f"::error::{e}", file=sys.stderr)
            return 1
        return 0
    bundle, base, result_path, issue, run_url, out_dir = sys.argv[1:7]
    stage = sys.argv[7] if len(sys.argv) > 7 else "implement"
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
        if stage != "revise" and (settled := settle(result)) is not result:
            # Written back: the steps after this one read the status there. (A revision's is settled in its own job, whose
            # status starts the jobs after it.)
            result = settled
            pathlib.Path(result_path).write_text(json.dumps(result))
        if stage in DOC_STAGES:
            # The ID the plan job reserved on the issue: the job knows it, so the agent doesn't return it.
            result = {**result, "deliverable": os.environ.get("DELIVERABLE", "")}
        # A resolve (process/factory.md § Resolving conflicts): the default branch's commit the job merged in. Only a
        # revise stage merges, and a resolve-only run (no REVISION) answers no request.
        merged = os.environ.get("MERGED", "")
        if merged and (not re.fullmatch(r"[0-9a-f]{40}", merged) or stage != "revise"):
            raise Refused("bad MERGED SHA, or a stage that doesn't merge")
        resolve_only = bool(merged) and not os.environ.get("REVISION")
        ci = ci_fix() if stage == "revise" else None
        if ci and merged:
            raise Refused("a CI fix merges nothing")
        if resolve_only:
            check_resolve_result(result)
        elif ci:
            check_ci_result(result)
        elif stage == "revise":
            # A revision that merged first (MERGED with a REVISION): CD's requests, and the resolution's notes, which the
            # notes' check below holds to git's conflicted files.
            check_revise_result(result, os.environ.get("PLAN", ""), os.environ.get("NEXT_GATE", ""))
        else:
            check_result(result, stage)
        rules, focus_error = [], ""
        if stage in CODE_STAGES + ("revise",):
            try:
                rules = read_focus_rules()
            except (Refused, OSError, ValueError) as e:
                focus_error = str(e)
        head, paths = check_commits(bundle, base, DOC_STAGE_PATHS if stage in DOC_STAGES else None, merged or None,
                                    may_merge=stage == "revise" and not ci)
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
        evidence = evidence_lines(os.environ.get("EVIDENCE_MANIFEST", ""),
                                  {k: os.environ.get(f"EVIDENCE_{k.upper()}", "") for k in ("report", "video", "trace")},
                                  run_url, issue, evidence_archive()) if stage in CODE_STAGES + ("revise",) else []
        if resolve_only:
            default_branch = os.environ.get("DEFAULT_BRANCH", "")
            if not DEFAULT_BRANCH_NAME.fullmatch(default_branch):
                raise Refused("no default branch name (DEFAULT_BRANCH)")
            _, conflicted = auto_merge(base, merged)
            check_resolve_notes(result, conflicted)
            merge = git("rev-list", "--first-parent", "--reverse", head, f"^{base}").split()[0]
            newest = ([merged] + [m[2] for m in later_merges(head, base)])[-1]
            auto = auto_merge(base, newest)[0]
            # Where to look and the knowledge record, from git's own merge: what the resolution and its fixes changed.
            flags = focus_flags(rules, auto, head)
            stopped = stopped_marker(result, head, resolve=True)
            body = with_notes(lambda n: fit_knowledge(
                lambda k: resolve_comment(result, run_url, paths, merge, merged, conflicted, default_branch, flags,
                                          focus_error, evidence, pr_head=base, knowledge=k, stopped=stopped, notes=n,
                                          newest=newest),
                knowledge_lines()), note_options(stage, base, head, newest, result))
        elif ci:
            # A CI fix: no revision count and no ledger (it answers none of CD's requests), its stop record says ready
            # when it finished clean (stopped_marker), and CI decides again on its push.
            flags, stopped = focus_flags(rules, base, head), stopped_marker(result, head)
            body = with_notes(lambda n: fit(lambda o: fit_knowledge(
                lambda k: revise_comment(result, 0, 0, run_url, paths, flags, focus_error, evidence, head=head,
                                         overlaps=o, knowledge=k, stopped=stopped, notes=n, ci=ci),
                knowledge_lines()), overlap_lines(read_overlaps(), "since"), MAX_POST),
                note_options(stage, base, head, merged, result))
        elif stage == "revise":
            revision, limit = int(os.environ["REVISION"]), int(os.environ["REVISION_LIMIT"])
            # Past the limit still runs (CD, 2026-12-13): only a revision below 1 is wrong.
            if revision < 1 or limit < 1:
                raise Refused(f"revision {revision} of {limit} isn't a revision")
            resolution, brought_in, start, own, newest = None, None, base, base, ""
            made = [] if merged else default_merges(head, base)
            if made:
                # It merged the default branch in because CD asked: its own changes are counted from git's own merge.
                default_branch = os.environ.get("DEFAULT_BRANCH", "")
                if not DEFAULT_BRANCH_NAME.fullmatch(default_branch):
                    raise Refused("no default branch name (DEFAULT_BRANCH)")
                newest = made[-1][2]
                brought_in = (default_branch, newest)
                start = auto_merge(base, newest)[0]
                own = own_start(base, made)
            if merged:
                # Merged first: its comment says what the resolution chose before CD's requests, and its own changes are
                # counted from git's own merge, never the default branch's.
                default_branch = os.environ.get("DEFAULT_BRANCH", "")
                if not DEFAULT_BRANCH_NAME.fullmatch(default_branch):
                    raise Refused("no default branch name (DEFAULT_BRANCH)")
                _, conflicted = auto_merge(base, merged)
                check_resolve_notes(result, conflicted)
                newest = ([merged] + [m[2] for m in later_merges(head, base)])[-1]
                start = auto_merge(base, newest)[0]
                resolution = {"merge": git("rev-list", "--first-parent", "--reverse", head, f"^{base}").split()[0],
                              "merged": merged, "conflicted": conflicted, "default_branch": default_branch,
                              "pr_head": base}
                own = resolution["merge"]
            elif result.get("resolve"):
                raise Refused("only a run that merged the default branch lists what its resolutions kept")
            skipped = os.environ.get("MERGE_SKIPPED", "")
            if skipped and skipped not in MERGE_SKIPPED:
                raise Refused("bad MERGE_SKIPPED")
            # A revision that merged the default branch first did its own work on the merge: that's where the next
            # revision reviews its changes from, never the default branch's the merge brought in.
            flags, ledger, stopped = (focus_flags(rules, start, head),
                                      revision_ledger(result, own), stopped_marker(result, head))
            # The optional parts never cost the post: the verification's copy gives way first (markers.fit), then the
            # knowledge dropdown, then the overlap list.
            body = with_notes(lambda n: fit(lambda o: fit_knowledge(
                lambda k: revise_comment(result, revision, limit, run_url, paths, flags, focus_error, evidence,
                                         ledger=ledger, head=head, overlaps=o, knowledge=k, resolution=resolution,
                                         skipped=skipped, stopped=stopped, notes=n, brought_in=brought_in),
                knowledge_lines()), overlap_lines(read_overlaps(), "since"), MAX_POST),
                note_options(stage, base, head, newest, result))
        else:
            # Changed paths that exist at the head: a move is one file, at its new path.
            present = git_names(git("diff", "--name-only", "-z", "-M", "--diff-filter=d", base, head, binary=True))
            # Where to look covers the whole PR: from where it leaves the checkout (the default branch). For a
            # continued execution <base> is the PR's head before this segment, so base..head would miss the rest.
            whole = git("merge-base", "HEAD", head).strip()
            start = whole if rules else base
            flags, user_changes = focus_flags(rules, start, head), publish_user_changes_heading()
            # The optional parts never cost the post: the brief's copy gives way first (markers.fit), then the
            # knowledge dropdown, then the overlap list.
            body = with_notes(lambda n: fit(lambda o: fit_knowledge(
                lambda k: pr_body(result, issue, run_url, paths, stage, present=present, plan_gates=plan_gates,
                                  flags=flags, focus_error=focus_error, release=release, evidence=evidence,
                                  user_changes=user_changes, parts=parts, document=document,
                                  moved=(moved_from, base) if moved_from else None, head=head, overlaps=o, knowledge=k,
                                  notes=n),
                knowledge_lines(BODY_KNOWLEDGE)), overlap_lines(read_overlaps()) if stage in CODE_STAGES else [],
                MAX_POST), note_options(stage, base, head, result=result))
            # A continued execution's body is rewritten only when it's done, so its gate stop's comment lists
            # what this segment changed.
            if focus_error and stage in CODE_STAGES:
                segment = focus_off(focus_error)
            elif start != base:
                segment = focus_bullets(focus_flags(rules, base, head)) or [
                    "- Nothing this segment changed matches the project's review rules."]
            else:
                segment = []
            # A continued execution's stop also lists the open PRs this segment's own files overlap (D7 rule 5).
            if whole != base and stage in CODE_STAGES:
                listed = segment
                segment = fit(lambda lines: "\n".join(listed + lines), overlap_lines(read_overlaps(), "since"),
                              MAX_POST // 2).split("\n")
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
    if stage == "plan" and plan_gates:
        # For the issue's notice too: what merging the plan leaves CD to do by hand (approval_text.py).
        # Wording never refuses a plan: when it can't be built the notice goes without, and the PR still says it.
        try:
            import approval_text  # noqa: E402 (beside this file; it imports this one)
            mine = approval_text.by_hand(doc_text)
        except Exception as e:
            print(f"::warning::the notice won't list the work by hand: {type(e).__name__}: {str(e)[:200]}")
            mine = ""
        if mine:
            (out / "by-hand.md").write_text(mine + "\n")
    if stage in CODE_STAGES:
        (out / "focus.md").write_text("\n".join(segment) + ("\n" if segment else ""))
    print(f"{stage} output accepted: {head[:12]}, {len(paths)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
