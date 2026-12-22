---
name: sdlc-migrate
description: >
  Migrate a project's z-sdlc framework to the latest version — content-aware updates that preserve
  project-specific customizations (parking lots, agent names, build commands, maturity tracker) while
  updating framework sections (skills, knowledge, process docs, agents) to match the current z-sdlc.
  Also installs an opt-in bundle CD names, with the migration or, on a project already on the latest
  release, on its own.
  Triggers on "migrate my SDLC", "update the SDLC", "migrate SDLC framework", "update SDLC framework",
  "upgrade SDLC", "sync SDLC with upstream", "install the factory bundle", "add the design bundle",
  "install a bundle".
  Do NOT use for first-time installation — use sdlc-initialize.
  Do NOT use when neither ops/sdlc/ nor .claude/sdlc/ exists — use sdlc-initialize. A project still on the
  old .claude/sdlc/ root runs this skill: its pre-flight stops and says how to move to ops/sdlc/.
---

# SDLC Migrate

Apply z-sdlc upstream updates to a project while keeping the changes the project marked (and asking about any it didn't). Unlike the initial installation (which copies files and skips modified ones), this skill is **content-aware** — it understands which sections are framework-level vs project-customized and updates them independently.

**Argument:** `$ARGUMENTS` (optional — local path to a z-sdlc clone. If omitted, resolve via `.sdlc-manifest.json` → `source_repo`, or ask user.)

<!-- MIRROR-START: headless-mode.md#headless-stop-rule -->
**Headless runs (no person present).** This run is headless if the caller's prompt or appended system prompt has a line starting `SDLC headless mode:`, or if no ask-the-user tool (`AskUserQuestion`, or the harness's equivalent such as OpenCode's `question`) can be used — none is available or loadable, or a call to it is denied without an answer. A dispatched subagent is never headless itself; in a headless run the orchestrator tells each subagent so, and the limits below bind it too. In a headless run, every point in this skill that asks CD something the next step depends on, waits for CD's approval, or escalates to CD **stops the run there**: save the work so far, return the questions, the document or action plan awaiting approval, or the open-findings table as the run's result (in the caller's output schema if it passed one), and end the turn normally — a stop is a result, not an error. A missing precondition the caller must fix ends the run with status `failed` and the reason. Never guess an answer, take a default for a decision CD owns, approve your own work, or skip the gate. List questions the next step does not depend on in the result instead of stopping. Take the no path on optional offers. Cause no side effect outside the working tree — no push, post, comment, label, publish, external send, or live-system change — unless the caller's prompt names it; list those actions in the result. Two exceptions stand: the skill's own knowledge-layer updates count as local work, even when an adapter writes them to its memory store (a subagent's own memory-store writes don't), and the External Review Gate may send to a hosted provider the project has durably authorized (`[sdlc-root]/process/external-review-gate.md` § Data egress). Reads are fine. A question the prompt or thread already answers is not a gate. Full rule and result format: `[sdlc-root]/process/headless-mode.md`.
<!-- MIRROR-END: headless-mode.md#headless-stop-rule -->

## Source Repo Access Rule

**All reads from z-sdlc MUST use git commands** (`git -C [z-sdlc-path] show [target_tag]:<path>`), never filesystem reads. **Never redirect into a project file** (`git show > file`) — it silently destroys targets on failure; a new file in a scratch directory outside the project is allowed once the command's exit status is checked. Full rules and safe extraction patterns: see `[sdlc-root]/process/source-repo-safety.md`.

**`[target_tag]`** is the latest semver release tag in the z-sdlc source repo (e.g., `v1.4.0`). Resolved once during Pre-Flight and used as the git ref for every source read. Never use bare `HEAD` while the source has a release tag — it may point past the latest release if the source repo has unreleased commits. Only a source with no release tags at all falls back to `HEAD` (Pre-Flight 1b), and the report says the run targeted unreleased commits.

## Transaction Log

Every phase start/end, gate decision, mutation, and failure writes an append-only JSONL entry to `.sdlc-transaction-log` in the project root. Schema and event types: see `[sdlc-root]/process/transaction-log-schema.md`.

**Run ID convention for migrate:** `migrate-{6-char-random-hex}` (e.g., `migrate-def456`).

**Migrate-specific events to log:**
- `drift_detected` — when §1.2a finds a drifted file (one entry per file)
- `drift_decision` — CD's choice at the drift gate (`overwrite`/`keep`/`extract_markers`; `extract_markers` means mark the edits, in any of the three kinds)
- `deviation_detected` — when §2.1c finds non-marker project customizations
- `deviation_decision` — CD's choice for a file's deviations (`mark`/`overwrite`/`skip`), or for a missing framework file (`keep_removed` with CD's why / `restore`), logged in Phase 1
- `marker_review_decision` — CD's choice for a §2.1d finding (`keep`/`update`/`remove`/`merge`), logged in Phase 1
- `marker_preserved` — when a PROJECT-SECTION block or removal line is kept by §2.1 step 4 (or §2.2–§2.4)
- `marker_dropped` — when a mark is dropped: quietly, as one on a unit upstream never had (§2.1b), or by CD's review decision
- `phase_skip` — when an entire phase is skipped (e.g., no skills changed in §1.3)

**Recovery from migrate crash:**
```bash
tail -n 100 .sdlc-transaction-log | jq 'select(.run_id | startswith("migrate-"))'
# Last mutation event = what was last committed
# Last phase_start without phase_end = crash point
# checkpoint: point_of_no_return event tells you whether mutations started
```

## Pre-Flight Check

Before starting, verify this is a migration (not initialization):

**The SDLC root is `ops/sdlc/`, and no other.** The factory treats `.claude/` as protected agent configuration and refuses to edit anything under it, so z-sdlc dropped the `.claude/sdlc/` root that older adapter releases moved projects to. Check for it first, before the `ops/sdlc/` check below, because a project on the old root has no `ops/sdlc/` and would otherwise be sent to `sdlc-initialize`, which would install a second tree:

<!-- MIRROR-START: path-mappings.md#sdlc-root-check -->
```bash
# Files left on the old root: tracked or new unignored ones that still exist (a plain mv leaves
# the old paths in the index until it is staged). Ignored leftovers don't count. -z lists each
# path unquoted, so one with a space or a non-ASCII letter is tested as it is.
if git rev-parse --git-dir >/dev/null 2>&1; then
  OLD_ROOT=$(git ls-files -z --cached --others --exclude-standard -- .claude/sdlc | while IFS= read -r -d '' p; do [ -e "$p" ] && printf '%s\n' "$p"; done | head -3)
else
  OLD_ROOT=$( [ -e .claude/sdlc ] && echo .claude/sdlc )
fi
# The manifest naming another root, or files under the old one
# (a manifest that isn't one JSON object, an empty file or one that doesn't parse included,
# can't be checked, so it counts as a hit)
OLD_MANIFEST=
if [ -f .sdlc-manifest.json ]; then
  OLD_MANIFEST=$(jq -rs '
    if length != 1 or (.[0] | type) != "object" then error("not one JSON object") else .[0] end
    | [ ((.sdlc_root // "ops/sdlc") | rtrimstr("/") | select(. != "ops/sdlc") | "sdlc_root \"\(.)\""),
        ((.installed_files // {}), (.declined_files // {}) | keys[] | select(startswith(".claude/sdlc/"))),
        ((.bundle_fragments // {}) | .[] | strings | select(startswith(".claude/sdlc/"))) ] | .[]' .sdlc-manifest.json) \
    || OLD_MANIFEST=".sdlc-manifest.json isn't one JSON object"
  OLD_MANIFEST=$(printf '%s\n' "$OLD_MANIFEST" | head -3)
fi
if [ -n "$OLD_ROOT$OLD_MANIFEST" ]; then printf 'OLD ROOT:\n%s\n%s\n' "$OLD_ROOT" "$OLD_MANIFEST"; fi
```

If it prints `OLD ROOT`, stop before any change and tell CD what it found. A manifest that isn't one JSON object has nothing to move: restore it from git or repair it, then run the check again. For anything else it found, tell CD how to move:
1. Move the contents of `.claude/sdlc/` into `ops/sdlc/` with `git mv` (or stage the move), so the old paths leave the index.
2. In `.sdlc-manifest.json`, set `"sdlc_root": "ops/sdlc"`, re-key every `installed_files` and `declined_files` entry from `.claude/sdlc/...` to `ops/sdlc/...` with its value unchanged, and update the `bundle_fragments` target paths.
3. Update the live references that name the old root (`CLAUDE.md`, `.claude/agents/`, `.claude/skills/`, `.claude/agent-memory/`, scripts and CI). Leave changelog and deliverable history as written.
4. With an adapter, install or update to a version that supports only `ops/sdlc/` (`claude plugin update <plugin>`), then restart Claude Code so the session loads it. The manifest names the plugin, not its install path, so nothing in it changes.
5. Commit the move, then run `sdlc-migrate` again.
<!-- MIRROR-END: path-mappings.md#sdlc-root-check -->

**Headless run:** end with status `failed` and what it found: the move, or the manifest's repair, is CD's.

If `ops/sdlc/` doesn't exist → tell user to run `sdlc-initialize` instead and stop.

**Step 0 — Check the project's branch is current with its remote.** Drift detection (§1.2a), the merges and deviation detection all read the project's own files. On a branch behind the remote default branch, they compare against an old tree: work the default branch already landed is done twice, and the result conflicts with it.

```bash
git fetch --quiet origin && {
  DEFAULT=$(git symbolic-ref --quiet --short refs/remotes/origin/HEAD 2>/dev/null || git remote show origin 2>/dev/null | sed -n 's/^ *HEAD branch: //p')
  DEFAULT=${DEFAULT#origin/}
  [ "$DEFAULT" = "(unknown)" ] && DEFAULT=
  [ -n "$DEFAULT" ] && git rev-list --count "HEAD..origin/$DEFAULT"
}
```

If the count is above 0, tell CD how many commits the branch is behind `origin/<default>` and ask: bring the branch up to date first (recommended), or migrate this tree anyway. **Headless run:** stop with `needs-input`. If it prints no count (no remote, a failed fetch, or a default branch it can't resolve), go on and report `Base: couldn't check` with the reason in the assessment; never skip the check silently.

**Step 1 — Resolve z-sdlc source and target release:**

**1a. Resolve source to a local path** (in priority order):
1. `$ARGUMENTS` — if the user passed a local clone path, verify with `git -C [path] rev-parse HEAD`
2. `.sdlc-manifest.json` → `source_repo` field (git remote URL) — **clone it immediately:**
   ```bash
   git clone --filter=blob:none [source_repo] /tmp/z-sdlc-migrate
   ```
   This is safe and expected — it's a clone of the user's own repo, with its tags and history (file contents arrive as they're read), since deviation detection reads every file at `source_version` as well as at the release. Use `/tmp/z-sdlc-migrate` as `[z-sdlc-path]` for all subsequent phases. Clean up with `rm -rf /tmp/z-sdlc-migrate` after migration completes.
3. If neither is available, ask the user.

**1b. Resolve `[target_tag]`** — the latest semver release tag in the z-sdlc source repo:

```bash
# Fetch tags if shallow clone
git -C [z-sdlc-path] fetch --tags 2>/dev/null

# Get the latest semver tag (vN.N.N), sorted by version
TARGET_TAG=$(git -C [z-sdlc-path] tag -l 'v[0-9]*.[0-9]*.[0-9]*' --sort=-v:refname | head -1)
TARGET_SHA=$(git -C [z-sdlc-path] rev-parse "$TARGET_TAG")

if [ -z "$TARGET_TAG" ]; then
  echo "WARNING: No release tags found in z-sdlc source — falling back to HEAD"
  TARGET_TAG="HEAD"
  TARGET_SHA=$(git -C [z-sdlc-path] rev-parse HEAD)
fi
```

Use `[target_tag]` (the resolved tag, e.g., `v1.4.0`) as the git ref for **every** source read in subsequent phases. This ensures the migration targets a stable release, not unreleased commits.

**1c. Follow the release's own rules.** This installed copy runs the migration, so a release's new merge rules would otherwise apply only from the migration after it. Compare this skill, with any marks the project made in it set aside, with the release's: `git -C [z-sdlc-path] show [target_tag]:skills/sdlc-migrate/SKILL.md`. If they differ, read the release's `SKILL.md` and its `references/` from `[target_tag]` (git reads only, as everywhere), and follow them for the rest of this run instead of this copy; Phase 2 still installs them as usual. Whichever copy runs, read every `[sdlc-root]/process/` doc it says to follow (`project-section-markers.md`, `path-mappings.md`, `headless-mode.md`, `source-repo-safety.md` and the rest) from `[target_tag]:process/<name>`, never the project's copy, which is still the old one until Phase 2. Log `MIGRATE RULES: following [target_tag]'s sdlc-migrate` (or `this copy`) in the migration report. When you switch to the release's copy, run its Pre-Flight checks that come before Step 1 (the SDLC root, the branch) again before going on: this copy ran its own before it had read the release's, and a newer check must still stop the run. A copy installed before this step existed can't take it: to migrate to the release that introduced it, tell the migrating session to follow that release's `sdlc-migrate` and process docs, read from the z-sdlc source at its tag, instead of the installed copy (that release's changelog entry says so).

**Step 2 — Detect project structure:**

The z-sdlc source uses canonical paths (`knowledge/`, `disciplines/`, `process/`). A project has them under `ops/sdlc/`, its one SDLC root, so `[sdlc-root]` is `ops/sdlc` throughout. If this run hasn't run the SDLC root check in the Pre-Flight Check (an installed copy from an earlier release ran its own pre-flight, then 1c switched to this one), run it now, and stop as it says on a hit, before anything is written:

```bash
SDLC_ROOT="ops/sdlc"
```

**Adapter lifecycle detection:** After reading `.sdlc-manifest.json`, check for the `adapter` block:

```
If manifest.adapter exists and is not null:
  Find the plugin's directory by its id (adapter-lifecycle-protocol.md § Finding the plugin):
    the install of adapter.plugin enabled for this project, or for the user (claude plugin list
    --json, matched on projectPath), else a copy vendored in the project; neither → stop
    (headless: failed)
  Resolve handler doc: {plugin dir}/{adapter.phase_handlers}
  If handler doc missing or unreadable → halt with error (headless: failed)
  Parse which H2 sections exist → these are the adapter's declared phases
  Read supported_zsdlc_version from the live adapter.json (adapter may have been updated; an adapter
  written before the rename declares supported_ccsdlc_version)
  For §4.5 to write (never now, so a run the version gate halts leaves the manifest as it was):
  supported_zsdlc_version under the new key, with no supported_ccsdlc_version key;
  adapter.plugin as the full id the lookup matched (<name>@<marketplace>), and no
  adapter.plugin_root that is absolute or outside the project: an install's path is looked up
  on every run, never recorded
  Log: adapter_detected event with plugin name and declared phases
```

**The knowledge layer is the adapter's** when the adapter declares `knowledge-update` and the project has no `[sdlc-root]/knowledge/agent-context-map.yaml`: the same condition as §3.3, so an adapter that keeps the map, and the files with it, stays on the ordinary path. The adapter then holds some of the files under `[sdlc-root]/knowledge/` and `[sdlc-root]/disciplines/` in its backend, and keeps the rest on disk: text its backend doesn't hold (the READMEs, `provenance_log.md`) and files the project edited. This skill can't see the backend, so it decides file by file:
- **A file the adapter took** is one under those two folders that isn't on disk, has no `installed_files` entry, isn't in `declined_files`, and was in upstream's `source_files` at `source_version` (so not one upstream added since). The adapter removed its copy and dropped its entry (in `knowledge-seed` at install, or `knowledge-update` at a migration), and updates it in its backend from the z-sdlc source at `[target_tag]`. This skill copies none of these (§2.1), has none to remove (§2.1a) or merge (§2.1b, §2.3), asks about none and records none as declined (§2.1c), checks none (§2.5's tracker and parking-lot checks, §3.4's discipline and knowledge rows) and records no hash for any (§4.5).
- **Every other file there** is handled like any framework file. One on disk is updated, merged and checked as usual, except a knowledge YAML: it is left to the adapter's `knowledge-update` (§2.1b), which updates it or lists upstream's changes to it for CD. One with an `installed_files` entry that isn't on disk was deleted by hand, and is asked about (§2.1c). One upstream added since `source_version` is copied (§2.1), and the adapter's `knowledge-update` takes it when its backend holds that content.
- **In a full migration** (no `source_version`), a file off disk with no entry can't be told from a new one: copy it, as a full migration copies every framework file, and the adapter's `knowledge-update` takes it again. §2.1 never copies the map or `provenance_log.md`, so neither is created.

A declined record still stands, and the adapter honours it. Two cases only the adapter can tell, since they look like others to this skill:
- **A copy on disk whose content the backend also holds** (an older adapter's, which it never removed) looks like a file the adapter keeps. This skill handles it as a file on disk, and the adapter takes it or lists it in its `post-operation` (§4.4a).
- **A file off disk that the backend doesn't hold** (an older adapter removed it without ingesting it, such as a README) looks like one the adapter took. This skill can't restore it, so the adapter restores it from the z-sdlc source or lists it in its `post-operation` for CD.

When an adapter is detected, this skill delegates specific phases (knowledge-update, post-file-write, post-operation) to the adapter's handler doc instructions. Non-delegated phases run identically to the non-adapter path. See `[sdlc-root]/process/adapter-lifecycle-protocol.md` for the full protocol.

**Adapter version gate:** During §1.2 (Changelog Review Gate), if an adapter is detected, compare each `[contract-change]` entry's z-sdlc version against `adapter.supported_zsdlc_version`. If any entry's version exceeds the adapter's declared support → halt with a message identifying the uncovered entries and the adapter's current version. The adapter maintainer must update their `adapter.json` before migration can proceed. **Headless run:** end with status `failed`, the uncovered entries and the adapter's version as the reason.

When `manifest.adapter` is `null` or absent, behavior is identical to before this protocol existed.

**Step 3 — Report assessment:**

```
MIGRATION ASSESSMENT
SDLC root: ops/sdlc
Has .sdlc-manifest.json: [yes/no]
Has .claude/agents/: [yes/no]
Has .claude/skills/: [yes/no]
z-sdlc source: [local path or "cloned from [URL] to /tmp/z-sdlc-migrate"]
z-sdlc target release: [target_tag] ([TARGET_SHA short])
Project installed version: [source_version] (from .sdlc-manifest.json)
Base: [up to date with origin/<default> | N commits behind, migrated anyway at CD's word | couldn't check (reason)]
```

---

## Path Transformation Rules

Source-to-project path mappings (e.g., `knowledge/` → `[sdlc-root]/knowledge/`, `agents/` → `.claude/agents/`) and the list of project-specific files that must never be overwritten (`agent-selection.yaml`, `agent-context-map.yaml`, `provenance_log.md`): see `[sdlc-root]/process/path-mappings.md`.

## Phase 1: Detect What Changed

### 1.0 A Bundle CD Asks to Install

When CD asks for a bundle by name ("install the factory bundle", or a headless caller's prompt naming one), this run installs it, even if CD declined its debut offer in an earlier migration. Check each named bundle first, against `skeleton/manifest.json` → `bundles` at `[target_tag]`:

- **It exists.** A name the manifest doesn't list: tell CD which bundles it does list, and stop (headless: `failed`).
- **It isn't installed.** One already in `installed_bundles` has nothing to install: say so, and go on without it (a migration keeps its files current). With nothing else to install and nothing to migrate, the run ends there. One whose files are on disk but isn't recorded there is an install that stopped partway, since the bundle is recorded last: install it again. The predecessor check below finds its files, which match the bundle's.
- **Its `requires` hold.** An `sdlc_root` other than the project's: say why, and stop (headless: `failed`). A `requires.bundles` entry the project hasn't installed: ask CD whether to install that bundle too in this run, first (headless: `needs-input`).
- **It isn't a pilot.** A bundle marked `"pilot": true` is installed by its own process doc's steps, not by this skill: say so, and stop (headless: `failed`).
- **Nothing stands in for it.** Run §4.7's predecessor detection for it now. Its adopt-or-skip question goes to the Phase 1 decision point (§1.2a) with the others. Skip leaves the project as it is: nothing installed, nothing recorded as declined.

A bundle that passes joins §2.0a's effective install set as installed, so Phase 2 installs it at `[target_tag]` like any installed bundle's files, together with the migration's own writes: every skill and process file, its `tree`, and each `seed` file the project has nothing at. Each of its fragments goes into its target file per `[sdlc-root]/process/project-section-markers.md` § BUNDLE-SECTION Markers (by §2.1 step 7 when this run writes that file), and the adapter's `post-file-write` follows each. Then its `render` runs (§2.0a, §2.1). Every file it brings is new to the project, so none is asked about as a deviation or as a file the project lacks. §4.5 records it in `installed_bundles` and `bundle_fragments` after its files are written, so a run that stops partway installs it again on the next run. When its process docs hold an `enable` runbook, §4.7 offers to start it.

### 1.1 Identify Source Version

Read the project's `.sdlc-manifest.json` to get:
- `source_repo` — the git remote URL for the z-sdlc repo (used to clone if no local path given)
- `source_version` — the release tag (e.g., `v1.2.0`) from the last install/migration

**Resolve `source_version` to a git ref:**

| `source_version` value | Interpretation | Diff base |
|------------------------|----------------|-----------|
| Semver tag (e.g., `v1.2.0`) | Normal — project tracks releases | `v1.2.0` |
| 40-char hex SHA (legacy) | Pre-tag manifest — resolve to nearest tag | `git -C [z-sdlc-path] describe --tags --abbrev=0 [SHA]` (falls back to SHA if no tag contains it) for the changelog and change list. The baseline for deviation detection (§2.1c) and the mark review (§2.1d) is the install itself: `source_version_sha` if the manifest has it, else this SHA. If `git cat-file -e [ref]` fails, there's no baseline (§2.1c § No baseline), and the report says so |
| `"unknown"` or missing | First migration after legacy install | Full migration — compare all files |

**Already up to date?** If `source_version` equals `[target_tag]`, the project is already on the latest release. With no bundle to install (§1.0), report "Already on [target_tag] — nothing to migrate" and stop. With one, this is a **bundle-only run**, which writes the bundle's files and nothing else:
- **Phase 1:** §1.0's checks, then the Phase 1 decision point (§1.2a), which puts the install to CD: the bundle, the files it brings (§4.7's offer lists them) and any predecessor question. There's no upstream change to review, so §1.2's summary says so, and there's no drift, deviation or mark pass over the rest of the install.
- **Phase 2:** the bundle's files only (§2.0a, §2.1), each followed by the adapter's `post-file-write` (§2.1-post). Nothing else is copied, removed or merged: §2.1a–§2.5 and Phase 3 have no changes to apply, and the adapter's `knowledge-update` doesn't run.
- **Phase 4:** as usual. Tell §4.4's auditor it was a bundle-only run and pass the files this run wrote. §4.5 keeps `source_version` and `last_applied_contract_id`. §4.5b titles its entry `## YYYY-MM-DD: Installed the <bundle> bundle (z-sdlc vX.Y.Z)`.

Then check what changed in z-sdlc between the project's version and the target release:

```bash
git -C [z-sdlc-path] log --oneline [source_version]..[target_tag]
git -C [z-sdlc-path] diff --name-only [source_version]..[target_tag]
```

If `source_version` is `"unknown"` or missing, treat this as a **full migration** — compare all framework files against the project. Don't stop here: a full migration is the correct fallback. With no baseline, deviation detection can't tell a project change from an upstream one and asks about each difference (§2.1c § No baseline), so a headless run ends at the change plan's `awaiting-approval` stop (§1.2a).

### 1.2 Changelog Review Gate

**Before categorizing or applying anything**, read the changelog entries since the project's source version.

Read the changelog entries this release adds: those whose `## ` heading is in `process/sdlc_changelog.md` at `[target_tag]` but in neither the changelog nor its archive at `source_version` (`git -C [z-sdlc-path] show <ref>:process/sdlc_changelog.md`, and each `process/changelog-archive/YYYY-Qn.md` from `git -C [z-sdlc-path] ls-tree --name-only <ref> process/changelog-archive/`). Compare headings, not dates: several releases can share a date. Entries archived since `source_version` are found in `[target_tag]`'s archive the same way. A tag from before archiving has no archive; its changelog holds everything. With no baseline, read the entries dated on or after the manifest's `install_date`. This is the migration's release notes — it surfaces:

- **Breaking changes** — renamed concepts, moved files, added structural markers, changed conventions
- **New capabilities** — new knowledge files, new disciplines, new agent roles the project may want
- **Human-judgment items** — changes where the project team should decide (e.g., "do you want the new BA discipline wired to an agent?")

**Gate rule:** If any changelog entry describes a breaking change or convention rename, note it for the CLAUDE-SDLC.md compatibility check in §4.3a. If any entry describes a new capability that requires project-team input (new agent roles, new discipline areas), flag it for user review before applying.

Prepare a brief migration summary. It's asked at the Phase 1 decision point (end of §1.2a), with every drift, deviation and mark question, so CD sees what the migration will ask and change before saying proceed:

```
Migration summary: [source_version] → [target_tag]
- N commits, M changelog entries
- Breaking changes: [list or "none"]
- New capabilities: [list or "none"]
- Items needing your input: [list or "none"]
Proceed with migration?
```

**Gate:** Wait for CD's confirmation, given at the Phase 1 decision point, before continuing to Phase 2. Interactive and headless runs share that one point: interactive asks it with `AskUserQuestion`; headless treats it as the approval gate of migrate's change plan (`[sdlc-root]/process/headless-mode.md`): it stops with `awaiting-approval`, the change plan in the result in full, and the next run executes exactly what was approved.

### 1.2a Operational Drift Detection

Before computing upstream-vs-project diffs, detect **drift** — files where the hash recorded at install time (`installed_files[path].sha256` in `.sdlc-manifest.json`) no longer matches the current on-disk hash. Drift indicates the file was edited post-install without going through PROJECT-SECTION markers.

For each path in `manifest.installed_files`:

```
current_hash = sha256(file contents on disk)
installed_hash = manifest.installed_files[path].sha256

if current_hash != installed_hash:
  categorize based on upstream comparison:
    - DRIFTED-CLEAN:    project edited, upstream unchanged since install
    - DRIFTED-CONFLICT: project edited AND upstream changed
    - DRIFTED-ORPHAN:   project edited, file removed/moved in upstream
```

**A file identical to `[target_tag]`'s is not drift either:** whatever its hash, there's nothing to decide, and Phase 2 records its new hash.

**A declined file is never drift and never written** (`.sdlc-manifest.json` → `declined_files`, `[sdlc-root]/process/project-section-markers.md` § Deleted Files): leave it out of every Phase 1 and Phase 2 step. A declined path that exists on disk again is asked about with the Phase 1 pass: take it back (drop its record; the file merges as usual) or keep it declined (the file is left as it is, unmanaged, and the report says so).

**Project-owned files are not drift.** Skip every file on the never-overwrite list (`[sdlc-root]/process/path-mappings.md` § Project-Specific Files): the project edits them by design, and migration never overwrites them, so a changed hash there needs no decision.

**Drift categories and defaults:**

| Category | Meaning | Gate Action |
|----------|---------|-------------|
| `DRIFTED-CLEAN` | Project edited, upstream unchanged | Prompt: overwrite with upstream / keep project version / mark the project's edits (`PROJECT-SECTION` blocks, with `replaces <target>` where they stand in for upstream's, or `PROJECT-SECTION-REMOVED` lines) |
| `DRIFTED-CONFLICT` | Project edited AND upstream changed | Hard prompt: show both diffs, require three-way decision |
| `DRIFTED-ORPHAN` | Project edited, file removed upstream | Prompt: keep as project-owned / move to legacy / delete |

**Size a drifted file by its hunks, not its conflict count.** Diff the project's file against the upstream version it was installed from (`source_version`) and classify each project hunk against upstream's change to the same file:

- **Subsumed** — upstream now carries the same change or one that supersedes it (often upstream took this project's own fix): take upstream.
- **Untouched** — upstream didn't change that region: re-apply the hunk to the new upstream text.
- **Combined** — both sides changed the region: merge them, showing CD both.

A `DRIFTED-CONFLICT` file with many conflicts can be all subsumed, and one with a single conflict can hide a combined hunk, so the gate shows the classes per hunk. An untouched or combined hunk that fixes framework text rather than adding project content is also an upstream candidate (§2.1c). The gate's "mark the project's edits" option doesn't apply to an edit markers can't hold (frontmatter, or a change to upstream's lines in a script: §2.1c): offer re-applying it instead.

Surface drifted files in the §1.3 change manifest with a `⚠ DRIFT` marker so CD sees them before any mutation. Phase 2's direct-copy operations (§2.1) and content-merges (§2.2+) must consult drift status before acting — if a file is drifted, the Phase 2 default action is overridden by the drift gate decision.

**Why this matters:** Without drift detection, migration silently overwrites manual edits to framework files. With it, every unexpected edit gets surfaced and consented before being touched.

**Deviations and marks are decided here too, before anything is written.** After the drift gate, run deviation detection (§2.1c) and the mark review (§2.1d), reading only, over the files Phase 2 will write, which §2.1 defines from the §1.1 change list: those upstream changed since `source_version`, those upstream added, every framework file in a full migration, a plugin guide that differs from the release's, every file of a bundle this run installs (§1.0), and each skill or process doc an installed bundle lists that the project lacks (§2.0a). Add every framework file the project lacks that isn't declined (§2.1c § A framework file the project lacks). Phase 2 writes nothing else, so a file it won't write isn't asked about; its unmarked changes come up when a release next changes it. Ask once per file: a drifted file's `drift_decision` is its deviation decision, a re-applied hunk is written as a mark (an addition or a replacement), never left bare, and a file kept unmarked by an earlier migration's rules (its hash is clean, its content differs from upstream at `source_version`) is asked about as a deviation. **The Phase 1 decision point:** put the §1.2 summary, its "Proceed with migration?", and every question this pass found to CD together, as one message: the summary first; then, per file, each question with its options and a proposed answer (a proposed mark's label, target and why written out, so CD can edit it in place); then Proceed / Stop. Interactive runs ask the file questions with `AskUserQuestion` (one question per file, an option per answer, CD's edits in its free-text field). **Run by a subagent,** which has no ask tool: stop with the decision point as a headless run does, and the orchestrator asks CD, one question per file as above, and passes the answers to the run that does Phase 2 (`[sdlc-root]/process/headless-mode.md` § Subagents). Log each answer with what Phase 2 needs to act on it (`gate` for proceed; `deviation_decision` with each mark's label, target and why; `marker_review_decision`). Phase 2 writes the marks and applies the decisions, and asks nothing. **Headless:** ask nothing: the decision point is the approval gate of migrate's change plan (`[sdlc-root]/process/headless-mode.md`, the Approval gate row). Put the plan in the result in full: the §1.2 summary, and every drift, deviation, mark and missing-file question with its proposed answer (each mark's label, target and why). Stop with `awaiting-approval`, nothing written to the project's files. The next run executes exactly what CD approved, and stops again if the project changed since.

**Back-fill path (projects initialized before `installed_files` was introduced):**

If `.sdlc-manifest.json` lacks an `installed_files` field:
1. Log: "Drift detection unavailable — manifest predates installed_files field"
2. Back-fill: hash each file listed in `skeleton/manifest.json` source_files at its installed path, except the never-overwrite files (`[sdlc-root]/process/path-mappings.md` § Project-Specific Files), record to `installed_files` with `installed_at: "backfilled-{CURRENT_VERSION}"`
3. Proceed without drift analysis for this migration — it becomes available starting with the next migration

### 1.3 Categorize Changes

Group the changed z-sdlc files by migration strategy:

| File Type | Location | Strategy |
|-----------|----------|----------|
| **Skills** | `skills/*/SKILL.md` listed in `skeleton/manifest.json` (`sdlc-initialize` is the installer, never installed) | Content-merge: update framework sections, keeping the project's marks (§2.2) |
| **Skill scripts** | `skills/*/scripts/*` (manifest-listed) | Direct copy to `.claude/skills/*/scripts/`; never content-merged |
| **Skill references** | `skills/*/references/*` (manifest-listed) | Direct copy to `.claude/skills/*/references/`, with the project's marks kept (§2.1); a dual-audience skill's merge by their marks (§2.2 Step 0); `sdlc-audit`'s follow §2.4 |
| **Agent template** | `templates/agent-template.md` | Direct copy to `[sdlc-root]/templates/` (no project customizations) |
| **Audit skill** | `skills/sdlc-audit/SKILL.md` + `references/` | Content-merge: update audit methodology, preserve project-specific additions |
| **Knowledge YAMLs** | `knowledge/**/*.yaml` | Marked merge, key by key and item by item: upstream's version unless the project marked a replacement or removal; the project's own keys kept (§2.1b). Check for moved/deleted files (§2.1a) |
| **Process docs** | `process/*.md` | Direct copy (framework-level), except the changelog (next row) |
| **Process changelog** | `process/sdlc_changelog.md` | Never overwrite — the project's record of its own process changes. Migration prepends one entry for itself (§4.5b) |
| **Changelog archive** | `process/changelog-archive/` | Not installed: z-sdlc's archive is its own history (§1.2 reads it). The project's archive is never overwritten; §4.5c adds to it |
| **Disciplines** | `disciplines/*.md` | Content-merge (§2.3): framework sections follow the marks; project data (parking-lot entries, `## Project Context`, `## Active Questions`, the tracker) kept whole |
| **Context map** | `knowledge/agent-context-map.yaml` | Never overwrite — project has its own agent names. Update paths for moved/deleted files (§3.3) |
| **Provenance log** | `knowledge/provenance_log.md` | Never overwrite — project's append-only ingestion/research records |
| **Project agents** | Project `.claude/agents/*.md` | Targeted section updates (see Phase 3) |
| **CLAUDE-SDLC.md** | `CLAUDE-SDLC.md` | Content-merge into project's `CLAUDE.md` (§2.1e). No separate file. |
| **Templates** | `templates/*` (all manifest-listed files, incl. `.html` and `.sh.template`) | Direct copy (framework-level). Skip `templates/optional/` (source-only). Never copy a `*.sh.template` to the executable wrapper path — projects enable wrappers themselves. |
| **Plugin guides** | `plugins/*.md` | Direct copy to `[sdlc-root]/plugins/` (framework-level; §4.4b's readiness check lives there) |
| **Framework agents** | `agents/sdlc-reviewer.md`, `agents/sdlc-compliance-auditor.md` | Direct copy to `.claude/agents/`, keeping the project's marks (§2.1). Phase 3 updates the project's own agents |
| **Playbooks, examples, READMEs** | `playbooks/*.md`, `examples/*.md`, `README.md`, `knowledge/README.md`, `knowledge/**/README.md` | Direct copy, keeping the project's marks; a playbook upstream never had is the project's (§2.1) |
| **Bundle files** | An installed bundle's `skills`, `process`, `tree`, `seed` and `fragments` (`skeleton/manifest.json` → `bundles`) | Skills and process docs as their type above, and one the project lacks copied back, since a bundle is declined whole (§2.0a); `tree` files direct copy, refreshed; `seed` files never overwritten; fragments re-injected fresh (`BUNDLE-SECTION`, §2.1 step 7). A bundle not installed is left alone, unless CD asked to install it (§1.0) |
| **Declined files** | Any path in `.sdlc-manifest.json` → `declined_files` | Never copied or asked about; upstream's changes to one are reported (`[sdlc-root]/process/project-section-markers.md` § Deleted Files) |

---

## PROJECT-SECTION Marker Convention

Read and follow `[sdlc-root]/process/project-section-markers.md` — the canonical definition of the marker convention. It defines the syntax (Markdown and YAML), the three kinds of change (an addition, a replacement with `replaces <target>`, a removal with `PROJECT-SECTION-REMOVED`), label format, rules, and validation. Producing skills (`sdlc-develop-agent`, `sdlc-develop-skill`, `sdlc-audit`, `sdlc-ingest`, the factory's code stages) reference that document. Markers cover process docs, skills and their references, knowledge YAMLs' upstream entries, and `CLAUDE.md`'s SDLC sections; discipline files and agent-context-map are project data and don't need them.

This migration skill is responsible for **consuming** markers: extracting, preserving, and re-injecting marked blocks, and leaving out what a replacement or removal names, during framework updates. **The marks decide** (CD, 2026-11-20): a project's deliberate change is the one it marked, and everything unmarked follows upstream. A diff never decides: it finds a change but can't say it was meant, and without a baseline a key the project deleted looks exactly like one upstream added. Existing project content that differs from upstream without a mark is found by deviation detection (§2.1c), which asks before anything is overwritten.

---

## Phase 2: Apply Framework Updates

> ## ⚠ POINT OF NO RETURN
>
> **Phase 1 was read-only** — source version identification, changelog review, drift, deviation and mark decisions, and change categorization. All completed without touching the project's files: only the transaction log and fetched remote refs (Pre-Flight Step 0's in the project, the source clone's) were written. Cancellation at any Phase 1 point left no trace.
>
> **Phase 2 is the first phase that commits mutations.** The first file write in §2.1 overwrites on disk. Once that has run, **cancellation leaves partial state**. The good news: migrations are designed to be resumable — re-running `/sdlc-migrate` from a crash point will complete via PROJECT-SECTION marker re-extraction and idempotent copy. The bad news: the workspace `source_version` will be in an intermediate state until the re-run completes.
>
> Before proceeding, verify:
> - §1.2 changelog review gate returned `approved`
> - If drift was detected in §1.2a, every drifted file has a `drift_decision` logged
> - Every file with deviations (§2.1c) has a `deviation_decision` logged, and every non-`OK` mark finding (§2.1d) a `marker_review_decision`
> - Transaction log has the corresponding `gate` events with `approved` results
>
> Log a `checkpoint: point_of_no_return` event to the transaction log immediately before the first file write.

### 2.0 Load Contract Changes

Read `skeleton/contract_changes.yaml` from the z-sdlc source (via `git -C [z-sdlc-path] show [target_tag]:skeleton/contract_changes.yaml`).

**If the file is absent** (the upstream z-sdlc predates the contract-changes system): skip this step entirely. `pending_changes` is empty. §4.3a falls back to its inherent path-integrity and convention checks with no rename set. §4.5 does not update `last_applied_contract_id`. §4.7 is skipped. Log `CONTRACT CHANGES: not present in upstream — skipping contract-driven steps`.

Otherwise, read `.sdlc-manifest.json` → `last_applied_contract_id` (treat as `"0000"` if absent — this covers projects installed before contract_changes.yaml existed).

Select entries with `id` > `last_applied_contract_id`. Call this set **pending_changes**. It drives:

- §2.0a bundle detection (entries with `type: bundle_debut`)
- §2.1a upstream-deletion exemptions (bundle skill paths are exempt regardless of contract entry; see below)
- §4.3a CLAUDE.md compatibility check (entries with `type: rename_skill`)
- §4.5 manifest update (entries with `type: manifest_field_added`; also persists `last_applied_contract_id`)
- §4.5a catalog columns (entries with `type: catalog_column_added`)
- §4.7 bundle offer (entries with `type: bundle_debut` not yet installed)

Log the selection so CD can see what's being applied:

```
CONTRACT CHANGES SINCE 0005:
  0006 rename_skill          Merge review-commit + review-diff into sdlc-review-code
  0007 manifest_field_added  Introduce optional skill bundles (installed_bundles)
  0008 bundle_debut          Debut design bundle
```

If pending_changes is empty, log `CONTRACT CHANGES: up to date` and skip the §4.3a contract-driven rename step (it has nothing to do). The rest of §4.3a (path integrity, convention checks) still runs.

**Unknown entry types:** If an entry's `type` isn't one of the defined values, log a warning and skip it. Do not fail the migration — schema-forward compatibility lets adapter plugins extend the set.

### 2.0a Bundle Detection

Before any file copying, compute the **effective install set** for this project — the default `source_files` list plus any opt-in bundles the project has already adopted.

**Process:**

1. Read `skeleton/manifest.json` from the z-sdlc source.
2. Read `.sdlc-manifest.json` from the project. If it has an `installed_bundles` array, treat that as the authoritative list of installed bundles.
3. **Fallback for pre-bundles installs:** If `installed_bundles` is missing (projects installed before the bundles manifest existed), for each bundle in `manifest.bundles` check whether **any** of its listed **skill** paths exist as installed skills in the project. If yes, mark the bundle as **installed** and append it to `installed_bundles` — the migrate's §4.5 manifest update will persist this. **Bundle `process` paths are deliberately excluded from this detection:** a project can hand-roll a process doc at the same path before the bundle ever debuts (that is exactly the predecessor case §4.7 exists for), and auto-marking such a project as bundle-installed would blind-overwrite its hand-rolled version and skip the adopt/preserve-config flow.
4. Build the effective skills list: `source_files.skills` ∪ (bundle.skills for every installed bundle). Likewise the effective process list: `source_files.process` ∪ (bundle.process for every installed bundle that declares any).
5. Log the detection result to the migration report:
   ```
   BUNDLE DETECTION
   - design: installed (source: installed_bundles | file-existence fallback)
   - testing: not installed
   ```

**Rules:**

- **Never remove** installed bundle skills, even when a bundle is detected as only partially installed.
- **A skill or process doc an installed bundle lists that the project lacks is copied**, whether the bundle gained it since `source_version` or listed it then and the project deleted it: a bundle is declined whole, by staying out of `installed_bundles`, never file by file (§2.1c; `[sdlc-root]/process/project-section-markers.md` § Deleted Files). So a bundle the fallback above marked installed from some of its skills gets the rest. None is asked about; list each in the §1.2 summary and the report (§4.6). A bundle this run installs (§1.0) is copied whole the same way.
- Bundle skill paths are **exempt from §2.1a "Remove Deleted and Moved Files"** — they are not considered upstream-deleted even though they live outside `source_files.skills`. Bundle `process` paths get the same exemption.
- Bundle skills are **eligible for §2.1 direct-copy updates**: if the bundle is installed, its skill files propagate upstream changes the same way `source_files` skills do. Bundle `process` files likewise.
- Bundle `fragments` are **refreshed, not preserved**: §2.1's marker step discards any existing `BUNDLE-SECTION` blocks in a target file and injects the current fragment content from the z-sdlc source (step 7 of the marker-preservation flow below). Hand-edits inside `BUNDLE-SECTION` markers are lost by design — see `[sdlc-root]/process/project-section-markers.md` § BUNDLE-SECTION Markers.
- Bundle `tree` files (contract 0019) are **eligible for §2.1 direct-copy updates** like `source_files`: copy every file under `tree.from` at `[target_tag]` to the same path under `tree.to`, keeping executable bits, with the usual drift check against `installed_files`. In a tree script only an addition can be marked (`[sdlc-root]/process/project-section-markers.md` § What Markers Can't Hold): a project's change to upstream's lines is decided at the drift gate (§1.2a). When upstream deletes one, §2.1a removes it from the project. Files under `tree.to` that the bundle doesn't list (a project's own additions, such as a production tier) are never touched.
- Bundle `seed` files are **never touched by migration**: written once at install, they are the project's. A seed file upstream adds later is written only where the project has nothing at that path. A bundle this run installs (§1.0) gets each of its seed files the project has nothing at.
- **Render after the copy.** When §2.1 is done, run each installed bundle's `render` command from the project root (for the factory, `python3 .github/factory/render.py`), so its generated files follow the new templates. Before it, delete each generated file whose template §2.1a just removed (for the factory, `.github/workflows/<name>.yml` for a removed `.github/factory/templates/<name>.yml`): it's the bundle's output, not the project's, and the factory's render refuses a workflow with no template. A render failure is a migration finding (usually a setting the project must add), not a reason to stop: report it with the command's output.
- **After migrating.** After the render, for each installed bundle whose process docs (the copies §2.1 just wrote) have a section headed `## After migrating` (`[sdlc-root]/process/runbooks.md` § After migrating), follow it: it names what a release can make due, judged by comparing the bundle's files at `source_version` with `[target_tag]`. List each item that applies, with CD's step, under the report's **Bundles** (§4.6). Do none of CD's steps; a headless run lists them too.
- **A bundle's `requires`** holds on every migration: one whose `requires.bundles` names a bundle the project doesn't have installed isn't copied; report it, with the bundle it needs.
- Bundles not installed in the project are **not** copied during §2.1, except one CD asked for (§1.0), which this run installs. The rest are offered at the end of migration (§4.7). A bundle marked `"pilot": true` is never offered: it has no `bundle_debut` entry until its pilot passes, and the pilot project adds it to `installed_bundles` by hand (its process doc says how).

### 2.1 Direct Copy Files

**Step 0 — Load exclusion list before any writes.** Read `[sdlc-root]/process/path-mappings.md` § "Project-Specific Files (Never Overwrite)". For every file about to be written in this phase, confirm it does NOT appear on that list. If it does, skip it — no exceptions, no "I'll just update the header" rationalizations. Current exclusions: `agent-selection.yaml`, `agent-context-map.yaml`, `provenance_log.md`, `sdlc_changelog.md`, `process/changelog-archive/`, and the project's `.claude/skills/verify/`.

**Which files are written:** only the set the Phase 1 pass checked (§1.2a), never a declined one (`declined_files`): a file upstream changed since `source_version`, one upstream added that the project lacks, one CD chose to restore, every framework file in a full migration, a plugin guide that differs from `[target_tag]`'s with its marks set aside, every file of a bundle this run installs (§1.0), and each skill or process doc an installed bundle lists that the project lacks (§2.0a). A file outside that set isn't touched, even when it differs from upstream: its unmarked changes are asked about when a release next changes it, and the audit (§4.4, 7c) reports them meanwhile. Within the set, copy each one directly from z-sdlc to the project's `[sdlc-root]/` directory, applying its Phase 1 decision and keeping its marks, and none the adapter took (Pre-Flight Check, Step 2, The knowledge layer is the adapter's):

- `process/*.md`, top level only (excluding `agent-selection.yaml` and `sdlc_changelog.md` — project-specific, protected by Step 0). Never copy `process/changelog-archive/`: it's z-sdlc's history
- `skills/*/scripts/*` (manifest-listed) → `.claude/skills/*/scripts/`
- `skills/*/references/*` (manifest-listed) → `.claude/skills/*/references/`, with the project's marks kept; a dual-audience skill's merge by their marks (§2.2 Step 0); `sdlc-audit`'s follow §2.4
- `knowledge/**/*.yaml` the project doesn't have yet (but NOT `agent-context-map.yaml`); an existing one merges by its marks (§2.1b)
- `knowledge/README.md` and each `knowledge/**/README.md` (to `[sdlc-root]/knowledge/`) — NOT `knowledge/provenance_log.md`; that's project-specific (see "Project-Specific Files")
- `plugins/*.md` (to `[sdlc-root]/plugins/`): the plugin guides and their readiness check (§4.4b). Copy each one that differs from `[target_tag]`'s once its marks, and blank lines beside them, are set aside, whether or not this release changed it: migrations before v2.7.0 never copied them, so an older project's are as old as its install
- `README.md` (to `[sdlc-root]/`)
- `templates/agent-template.md` → `[sdlc-root]/templates/` (agent template moved from agents/ to templates/)
- `agents/sdlc-reviewer.md`, `agents/sdlc-compliance-auditor.md` → `.claude/agents/` (framework subagents must be in `.claude/agents/` for Claude Code to dispatch them, not just `[sdlc-root]/agents/`)
- `playbooks/*.md` (a project's own playbook, one upstream never had, is the project's and stays; a changed upstream one is a deviation, §2.1c)
- `examples/*.md`
- `templates/*` (to `[sdlc-root]/templates/` — all manifest-listed files, including `.html` and `.sh.template`; never overwrite a project's enabled `[sdlc-root]/external-review*.sh` wrappers, which are project-authored)

**Not direct-copied:**
- `templates/optional/` — Conditional CLAUDE.md appendices. Read from z-sdlc source during initialization when needed, not installed.
- `CLAUDE-SDLC.md` — See §2.1e for CLAUDE-SDLC.md handling (merge into CLAUDE.md, not a separate file).

**All reads from the z-sdlc source repo must use git commands** (e.g., `git -C [z-sdlc-path] show [target_tag]:path/to/file`), not filesystem reads. This ensures you're reading the target release, not unreleased working tree state.

**PROJECT-SECTION preservation with content review (mandatory for all direct-copy files):**

Before overwriting any file:
1. Scan the project's current version for `PROJECT-SECTION-START` / `PROJECT-SECTION-END` marker pairs and `PROJECT-SECTION-REMOVED` lines: whole-line marks outside code fences only (a mark quoted in prose or fenced is an example; `[sdlc-root]/process/project-section-markers.md` rule 8)
2. Extract each marked block along with its label, its `replaces` target if it has one, and the heading it appears under (nearest `#`/`##`/`###` above); extract each removal line with its target
3. **Review each marked block and removal against upstream changes** (see §2.1d below)
4. After copying the upstream file, leave out of it every section a replacement or a removal names (the heading through the next heading at its level or above). Re-inject each replacement in its target's place, each addition at its original heading position (after the same upstream line it followed, counting only non-blank lines, else at the end of that heading's section; a block of table rows after the same upstream row, else at the table's end), and each removal line where its target was (unless user chose to update/remove during review)
5. If the heading no longer exists in the upstream file, append the block at the end of the file with a warning comment in the file's own syntax: `<!-- MIGRATION WARNING: heading "[heading]" no longer exists in upstream — block preserved at end of file -->`, or for YAML `# MIGRATION WARNING: key "[key]" no longer exists in upstream — block preserved at end of file`
6. Log all re-injected blocks and review decisions in the migration report
7. **Inject bundle fragments (`BUNDLE-SECTION`).** After PROJECT-SECTION re-injection: strip any `BUNDLE-SECTION` blocks remaining in the file, then for each installed bundle whose `fragments` map targets this file (alphabetical bundle order), append the fragment content **read from the z-sdlc source at `[target_tag]`** wrapped in `BUNDLE-SECTION-START/END: [bundle]/[fragment]` markers. No content review — these blocks are upstream-owned; hand-edits inside them are discarded by design. Injection counts as a file write for the adapter `post-file-write` callout. Log each injected fragment in the migration report.

### 2.1d PROJECT-SECTION Content Review

Markers preserve project content, but that content can become stale, conflicting, or improvable as upstream evolves. Before blindly re-injecting, review each marked block against upstream changes. **The review runs in Phase 1** with deviation detection (§1.2a); Phase 2 applies the logged decisions.

**For each extracted `PROJECT-SECTION` block and `PROJECT-SECTION-REMOVED` line:**

0. **A replacement or a removal** is reviewed against its target, not its surroundings: compare the target (the section, key or item it names) at `source_version` with the same target at `[target_tag]`. Upstream changed it → `REVIEW`: show the change, since an upstream fix to something the project set aside would otherwise never reach it. Upstream no longer has it → `ORPHAN`: offer to drop the mark. Unchanged → `OK`.

1. **Identify the surrounding context:**
   - Which section heading is it under?
   - What was the upstream content in that section at `source_version`?
   - What is the upstream content in that section at `[target_tag]`?

2. **Detect upstream changes to the same area:**
   ```bash
   # Get the section content at old version
   git -C [z-sdlc-path] show [source_version]:<path> | ... extract section ...
   
   # Get the section content at target release
   git -C [z-sdlc-path] show [target_tag]:<path> | ... extract section ...
   
   # Compare
   diff <(old_section) <(new_section)
   ```

3. **Classify the marker review finding** — types: `OK`, `REVIEW`, `ORPHAN`, `OPPORTUNITY`, `CONFLICT`. Full classification table, detection thresholds, and user prompt format: see `references/marker-review-findings.md`.

4. **Build the review findings list** — collect all non-`OK` findings across all files

5. **Ask at the Phase 1 decision point** (§1.2a), in the prompt format of `references/marker-review-findings.md`: CD chooses per finding — keep, update, remove, or merge. Phase 2 applies the logged decisions and logs per that reference.

   <!-- Prompt format, decision application, and logging format extracted to references/marker-review-findings.md -->
   <!-- Finding type detection rules (REVIEW, ORPHAN, OPPORTUNITY, CONFLICT thresholds) also in that reference -->

**When to skip review:**

- If `source_version` is unknown (first migration after legacy install), skip review — no baseline to compare against
- If an addition is < 7 days old (parse date from label), skip its review — too recent to be stale. A replacement or removal is always compared with its target (step 0), whatever its age: a fresh mark on a section upstream just fixed is the case the review exists for.

**Why this matters:** Markers protect project content from being overwritten, but they don't protect it from becoming stale. A discipline capture from 6 months ago may reference patterns that upstream has since improved. An agent wiring entry may use outdated dispatcher logic. Blind re-injection preserves content but also preserves technical debt. This review step ensures markers serve their purpose (preserving project work) without becoming a mechanism for accumulating outdated customizations.

### 2.1f Agent Memory Gitignore (Phase 2)

**Ensure `.claude/agent-memory/` is gitignored.** This is a Phase 2 write, made with §2.1's copies, not during the Phase 1 review above. Agent memories are not source-controlled — check the project's `.gitignore` for the entry. If missing, append:

```
# Agent memory — private scratchpad, not source-controlled
# Reusable learnings flow through knowledge_feedback → discipline capture → knowledge stores
.claude/agent-memory/
```

If the project was previously committing agent memory files, note this in the migration report. The files can remain in the working tree but should not be committed going forward. If agent memory files are currently tracked by git, unstage them:

```bash
git rm -r --cached .claude/agent-memory/ 2>/dev/null
```

### 2.1-post: Adapter Post-File-Write

**Adapter delegation:** After each file is written or merged (§2.1 direct copies, §2.1e CLAUDE-SDLC.md merge, §2.2–§2.4 content merges), if the adapter declares a `post-file-write` phase:

1. Check whether the file matches the adapter's declared filter (from the handler doc's `**Applies to:**` and `**Skip:**` lines)
2. If it matches, execute the adapter's `post-file-write` instructions on that file
3. If the adapter's handler specifies `halt` on failure, stop the migration on transformation error

When no adapter is declared, this step is skipped entirely — no overhead for non-adapter projects.

### 2.1a Remove Deleted and Moved Files

When the knowledge layer is the adapter's (Pre-Flight Check, Step 2, The knowledge layer is the adapter's), a file the adapter took has no copy here to remove or move: its `knowledge-update` retires or moves it in the backend. A file under those folders that is on disk is removed or moved as usual.

Check the z-sdlc changelog for files that were **deleted, moved, or renamed** since the project's `source_version`. These require explicit cleanup in the downstream project — direct copy only adds files, it doesn't remove stale ones.

**Process:**

1. From the diff in Phase 1.1, identify any files that were deleted or moved:
   ```bash
   git -C [z-sdlc-path] diff --name-status [source_version]..[target_tag] | grep -E '^[DR]'
   ```

   Ignore paths under `process/changelog-archive/`: z-sdlc's archive is never installed, so nothing of it is in the project to remove or move.

2. For each deleted file: remove it from the downstream project's `[sdlc-root]/` directory. A declined one (`declined_files`) isn't there: drop its record, and log it.

3. For each moved/renamed file: the new location was already copied in §2.1. Remove the old location. A declined one stays declined: move its record to the new path, and don't copy the new location. Then check whether the project's `agent-context-map.yaml` references the old path — if so, update the path (see §3.3).

4. **Scan agent memory files for stale paths (if they exist locally).** Agent memory files (`.claude/agent-memory/*.md`) are not git-tracked but may exist locally and contain hardcoded knowledge file paths that bypass the context map. For each deleted or moved file path, grep agent memories:
   ```bash
   grep -rl "old/path/to/file.yaml" .claude/agent-memory/ 2>/dev/null
   ```
   Update any matches to the new path, or remove references to deleted files.

5. Log all removals and path fixes so the migration report (Phase 4.6) includes them.

6. **Clean up legacy files no longer installed to child projects:**
   
   - **Standalone CLAUDE-SDLC.md:** If `[sdlc-root]/CLAUDE-SDLC.md` exists as a separate file, verify its content is already in `CLAUDE.md` (via §2.1e), then remove it:
     ```bash
     rm [sdlc-root]/CLAUDE-SDLC.md
     ```
   - **Contract-driven cleanups:** Check `pending_changes` (from §2.0) for entries that describe file relocations or removals. Apply them here — delete old-path files after verifying the new-path copy landed.
   
   Log any removals in the migration report.

**Why this matters:** Without cleanup, downstream projects accumulate orphan files. Worse, if a file was moved (e.g., `knowledge/architecture/foo.yaml` → `knowledge/coding/foo.yaml`), agents mapped to the old path load a stale copy while the updated version sits unwired at the new path. Agent memories are a second source of path references that §3.3 (context map) doesn't cover — they must be scanned separately.

### 2.1b Knowledge YAML Key-Level Merge

**Adapter delegation:** If the adapter declares a `knowledge-update` phase (H2 section exists in handler doc), skip this entire subsection. Execute the adapter's `knowledge-update` instructions instead — the adapter handles knowledge updates via its backend's native diff/upsert semantics. Continue with §2.1e after the adapter's phase completes (or halts on failure); §2.1c already ran in Phase 1 and left the files the adapter took to it.

---

Knowledge YAML files hold upstream's entries and the project's own. Upstream's entries follow upstream, so an upstream fix reaches the project, unless the project marked its own change to one (`[sdlc-root]/process/project-section-markers.md`). The project's own entries stay.

**The unit** is a top-level key, and, in a top-level key whose value is a list of mappings with a unique field, each item, named `key[field=value]`. Inside a unit the same rules hold at every level, so the merge recurses: a nested key or list item upstream never had is the project's and stays without a mark, and one upstream has follows upstream unless a mark names it (a nested key path, an item of a nested list). Targets, what text a unit holds, order, comments and `last_updated` follow `[sdlc-root]/process/project-section-markers.md` § Target Grammar. A whole file the project replaced (`` `*` ``) is one unit: the project's.

**Merge strategy, at each unit** (read the rows top down; the first that fits applies):

| The unit | Result |
|---|---|
| Named by a `PROJECT-SECTION-REMOVED` line | Left out; the line stays where it was |
| Inside a `PROJECT-SECTION` block that `replaces` it | The project's block, in its place |
| Inside a `PROJECT-SECTION` block with no `replaces` | The project's block, as an addition |
| Upstream's, with no mark | Upstream's version at `[target_tag]`: added if new, updated if upstream changed it |
| Upstream had it at `source_version` and dropped it since, with no mark | Dropped, as upstream did. A project change to it with no mark is a deviation (§2.1c) |
| Never upstream's (not at `source_version`, not at `[target_tag]`) | The project's: kept, marked or not. A removal or replacement mark naming one is dropped quietly and logged |
| New upstream since `source_version`, and the project has its own unit of that name | A `CONFLICT` (§2.1d): show both and ask; never pick one silently |
| `spec_relevant` and other values the file leaves for the project to set | The project's: special handling below |

**Process for each knowledge YAML:**

1. **A file the project doesn't have:** if it's in `declined_files`, leave it out. Otherwise, if upstream added it since `source_version`, copy it as-is. If upstream had it at `source_version`, the project removed it without recording it (or never installed it): asked about once in Phase 1 (§2.1c § A framework file the project lacks), never copied back silently. With no baseline, ask the same.

2. **Existing file:** apply the deviation decisions logged in Phase 1 (§2.1c, which covers knowledge YAMLs: every unit where the project's version differs from upstream's at `source_version` without a mark was asked about, batched per file). Then merge unit by unit per the table, as a text edit: never through a YAML parser and dumper, which drops the comments the marks are. With no baseline (`source_version` unknown), the rows that need it fall back as §2.1c § No baseline says.

3. **`spec_relevant` handling** (a project-owned field):
   - Project `true` + upstream `false` → keep project's `true` (project override)
   - Project `false` + upstream `true` → keep project's `false`, flag for review:
     ```
     Knowledge spec_relevant upstream upgrade: [file] — upstream now marks as spec-relevant. Review whether to adopt.
     ```
   - Missing in project → copy from upstream

4. **Report** every replaced or removed unit whose upstream version changed since `source_version` (§2.1d `REVIEW`), so CD sees upstream improvements to entries the project set aside:
   ```
   Knowledge marks to review:
   - [file]: upstream changed `[unit]`, which the project [replaced | removed] ([label])
   ```

**First migration under marked merges:** a project whose knowledge files predate this rule has changed upstream entries without marks: edits, and entries removed in a sweep. Deviation detection finds each one and asks before upstream's version replaces it. That migration asks more than the ones after it; a project that wants fewer questions marks its changes first.

**First migration introducing `spec_relevant`:** If no knowledge file in the project has `spec_relevant` at all (the field didn't exist before this migration), all files will receive `spec_relevant: false` from upstream. After Phase 4 completes, read `[sdlc-root]/knowledge/README.md` § "Tagging a project's stores" (the copy this migration wrote) and walk CD through it. If CD skips it, every store stays `false` and `sdlc-plan`'s filtering stays off, as before.

**Why marked merges:** Knowledge YAMLs capture domain patterns — both framework patterns (upstream) and project-specific patterns (local additions like custom enum mappings, project conventions, incident learnings). Direct-copy destroys project knowledge; keeping every project version of an upstream key kept upstream's fixes out, and adding back every upstream key restored entries a project had removed on purpose. Marks say which is which.

### 2.1c Deviation Detection

**Runs in Phase 1** (§1.2a), before the point of no return, over every file Phase 2 will write, copy or merge (process docs, skills and their references and scripts, dual-audience skills included, templates, playbooks, plugin guides, the framework agents, knowledge YAMLs, and `CLAUDE.md`'s SDLC sections): detect whether the project has made custom changes outside existing marks. Phase 2 applies the logged decision. For a knowledge YAML, compare unit by unit (§2.1b), and batch the questions per file. A knowledge YAML an adapter's `knowledge-update` phase handles (§2.1b) is the adapter's, and isn't checked here.

**Process:**

1. Read the project's current version of the file
2. Read the previous upstream version (at `source_version` commit): `git -C [z-sdlc-path] show [source_version]:<path>`
3. Diff the project's version against the previous upstream version, after setting aside what isn't a project change: the values the framework leaves the project to set (`[sdlc-root]/process/project-section-markers.md` § When Markers Are Needed: filled placeholders, agent names, resolved guards, the SDLC root (the chosen path, not `CLAUDE.md`'s note naming both roots, which is framework text), `spec_relevant`, `last_updated`), `BUNDLE-SECTION` blocks (upstream's), what existing marks cover, separators and blank lines (between sections, and beside marks within one: they follow upstream; § Target Grammar), a discipline file's project-data sections (§2.3), and, in an adapter-backed project, the adapter's own transforms (run its `post-file-write` transform on the baseline copy before diffing)
4. Identify changes that are:
   - **Inside markers** — already protected, will be preserved automatically (§2.1 marker preservation)
   - **Outside markers** — project customizations that will be lost on overwrite

5. If the project modified content outside existing markers, put the customizations to CD at the Phase 1 decision point (§1.2a):

```
DEVIATION DETECTED: [file path]

The project has customized this framework file outside of any PROJECT-SECTION markers.
These changes will be lost when the upstream version is copied.

Customized sections:
  [heading or line range]: [brief description of what changed]
  [heading or line range]: [brief description of what changed]

Options, answered per customized section (or once for all of them):
1. Mark it — as an addition, a replacement (``replaces `<target>` ``) or a removal (`PROJECT-SECTION-REMOVED`): kept in this and future migrations. A moved line or reordered list is marked by replacing its section
2. Overwrite — accept upstream's version, discard the customization
3. Skip — don't update this file (the whole file)

For each section marked, propose the mark: its label, target and why
  [section]: PROJECT-SECTION-START: deviation-YYYY-MM-DD-<topic> replaces `[heading]` — [why]
Confirm or edit each.
```

A removal is shown as one: "the project removed `[target]`, which upstream still has". Marking it keeps it removed.

**A framework file the project lacks** (any file in `skeleton/manifest.json` → `source_files` at `[target_tag]`, at its installed path per `[sdlc-root]/process/path-mappings.md`, that isn't on disk and isn't in `declined_files`, whether or not this release changed it) is asked about once. A file the adapter took (Pre-Flight Check, Step 2, The knowledge layer is the adapter's), and in a full migration any file under those folders that is off disk with no `installed_files` entry (§2.1 copies it for the adapter to take), isn't one the project lacks, and is never asked about: a "keep it removed" record would stop the adapter from updating it. `.claude/agents/AGENT_SUGGESTIONS.md` is the exception: the installer deletes it once the project's agents exist (`sdlc-initialize` Phase 12), so it is never asked about, recorded or restored.

```
MISSING: [installed path] (upstream: [source path])
1. Keep it removed — recorded in declined_files. Why: [proposed from the commit that deleted it, if one did; else ask]
2. Restore it — Phase 2 copies upstream's and records its hash
```

Several missing files may be put as one table, a row per file with these fields and a proposed answer. Restoring needs no why: it puts back what upstream ships.

§4.5 writes a kept removal with CD's why and the date CD answered (headless: the date CD approved the change plan). `declined_files` absent from the manifest reads as empty. This is also how a file comes back: CD removes its record, and the next migration asks. A bundle file the project lacks is copied back: a bundle is declined whole.

**Headless run:** ask nothing and take no default: the Phase 1 pass (§1.2a) puts every deviation, with its options and a proposed answer, into the change plan's `awaiting-approval` stop. A deviation is CD's to decide.

**No baseline** (`source_version` unknown, a legacy install): a project change can't be told from an upstream one, so every unmarked difference from `[target_tag]` is shown as a possible deviation, and an upstream unit the project lacks as a possible removal. §2.1b's rows that need `source_version` (dropped upstream, never upstream's) can't be told apart either: a project unit upstream lacks is asked about as one, never dropped. A headless run ends at the change plan's `awaiting-approval` stop (§1.2a).

6. If the user chooses option 1: migration proposes each mark (label `deviation-YYYY-MM-DD-<topic>`, its target, and a why from what the change does), CD confirms or edits it, and the decision is logged. Phase 2 then writes them before applying the upstream copy, in the file's own comment syntax: each customized section wrapped in a `PROJECT-SECTION-START` / `-END` pair (with ``replaces `<target>` `` when it stands in for upstream's section, key or item), and each removal as one line, ``PROJECT-SECTION-REMOVED: deviation-YYYY-MM-DD-<topic> `<target>` — <why>; CD, <date>``. Then it proceeds with marker-preserving copy
7. If option 2: direct copy as normal
8. If option 3: skip this file, log in migration report. Its differences show again at the next migration, some of them upstream's own older changes, since `source_version` moves past them: the report says so.

**Some customizations can't be marked** (`[sdlc-root]/process/project-section-markers.md` § What Markers Can't Hold): anything in YAML frontmatter, and a change to upstream's own lines in a script (a bundle's or a skill's), where a replacement or removal has no target; an addition there is marked as anywhere else. A table row the project added is a block of rows inside the table; a changed or removed upstream row, like a sentence, is marked by replacing its section. For frontmatter or a script's upstream lines, drop option 1 and offer, in its place, re-applying the edit by hand to the new upstream copy, where it shows as drift at the next migration.

Any deviation that fixes framework text rather than adding project content, markable or not, is also listed under **Upstream Candidates** in the report (§4.6) whichever option CD picks: a mark keeps it for this project, and upstream is where it helps every project.

**Why this matters:** Without deviation detection, `sdlc-migrate` silently destroys intentional project-specific changes. Users invest time customizing business suite content, discipline captures, and agent wiring — a migration that discards that work without warning erodes trust in the framework.

### 2.1e CLAUDE-SDLC.md Merge

**CLAUDE-SDLC.md is not maintained as a separate file in child projects.** Its content lives directly in the project's `CLAUDE.md`. During migration, update the SDLC sections in `CLAUDE.md` rather than copying a separate file.

**Process:**

1. **Read the upstream CLAUDE-SDLC.md** content via git:
   ```bash
   git -C [z-sdlc-path] show [target_tag]:CLAUDE-SDLC.md
   ```

2. **Identify the SDLC section boundaries** in the project's `CLAUDE.md`:
   - If it has `<!-- SDLC-START -->` / `<!-- SDLC-END -->` lines (the installer writes them), the region between them is the SDLC content.
   - Otherwise, an SDLC section is a `##` section (with its `###` subsections, up to the next `##`) whose heading is a `##` heading of `CLAUDE-SDLC.md` at `[target_tag]` or at `source_version`, so a section upstream renamed is still found. A `##` section matching neither is the project's own, outside the SDLC region: kept whole, with no mark needed. Phase 2 then writes the two lines around the SDLC sections it found, so later migrations needn't match headings: `SDLC-START` before the first, `SDLC-END` after the last, with any adapter-written lines at the end of that section inside it (they're the adapter's, § When Markers Are Needed). Everything between the two lines counts as SDLC text from then on, so a project's own `##` section sitting between two SDLC sections would be fenced in with them and read as a deviation at every later migration. Before the lines are written, ask CD at the Phase 1 decision point (§1.2a) about each such section, by its heading: move it outside the region (after `SDLC-END`, or before `SDLC-START`), or keep it inside as a `PROJECT-SECTION` addition (`[sdlc-root]/process/project-section-markers.md`). Never wrap it silently.
   - With the two lines already there, a `##` section inside them whose heading is a `##` heading of `CLAUDE-SDLC.md` at neither version, and carries no `PROJECT-SECTION` mark, is the project's own fenced in by an earlier migration: ask the same question, rather than treating it as a deviation. Lines in an adapter's own form (the block an adapter plugin writes, which it finds by its opening line) stay the adapter's when the manifest names no adapter now: kept, not asked about as a deviation, and listed under the report's **Preserved** so CD can remove them if the adapter is gone.
   - A `##` section upstream added goes after the SDLC section it follows upstream.

3. **Compare and update:**
   - Diff the project's SDLC sections against the upstream CLAUDE-SDLC.md
   - Apply framework updates (new skills, changed workflow rules, updated paths)
   - Preserve the project's marked changes within the SDLC sections (`PROJECT-SECTION` additions and replacements, `PROJECT-SECTION-REMOVED` lines); an unmarked difference from upstream is a deviation (§2.1c), asked about before upstream's text replaces it
   - **The preamble** (the lines before upstream's first `##` heading) is upstream text too. Inside the two lines, it updates like any SDLC section. An install without the two lines may still carry an old copy just before its first SDLC section: a `# CLAUDE-SDLC.md` heading and a line that opens "This file is a **drop-in addition**". Neither `##` matching nor step 2 finds it, so look for it there: remove it, and put upstream's current preamble right after the `SDLC-START` line Phase 2 writes. It is not the project's, so it is no deviation question.

4. **Clean up stale separate file:** If `[sdlc-root]/CLAUDE-SDLC.md` exists as a separate file (legacy from older installations), delete it after verifying its content is already in `CLAUDE.md`:
   ```bash
   rm [sdlc-root]/CLAUDE-SDLC.md
   ```

**Why this matters:** Maintaining CLAUDE-SDLC.md as a separate file creates confusion — users must remember to read two files, and updates to the separate file don't automatically propagate to what Claude Code actually sees. Merging into CLAUDE.md keeps everything in one place.

### 2.2 Content-Merge: Skills

**Step 0 — Dual-audience skill detection.** Before content-merging any skill, check whether z-sdlc source has a framework-dev counterpart at `.claude/skills/zsdlc-{name}/` (e.g., `zsdlc-ingest` exists alongside `skills/sdlc-ingest/`). If a `zsdlc-*` counterpart exists, the installed skill is **dual-audience** — its source version is a generic template that projects customize heavily after installation. Dual-audience skills merge **by their marks**, as every other skill does: a project's customized section is a marked replacement or addition, and is kept; everything unmarked follows upstream, so upstream's fixes to existing sections land (an additive-only merge skipped them). Their references merge the same way. A dual-audience skill customized before this rule has unmarked customizations: deviation detection (§2.1c) shows each and asks before upstream's text replaces it, so the first migration under this rule marks them once.

Current dual-audience skills: `sdlc-audit`, `sdlc-ingest`, `sdlc-develop-skill` (its counterpart is `zsdlc-create-skill`), `sdlc-research`.

Skills have two layers:
1. **Framework structure** — dispatch patterns, gate logic, manager rules, cross-domain injection
2. **Project customizations** — build commands, agent names, project-specific examples, tech stack references

**Migration process for each non-dual-audience skill:**

1. Read the z-sdlc source version of the skill
2. Read the project's version of the skill
3. Identify framework-level changes (new sections, updated dispatch logic, added/removed gates)
4. Apply those changes while preserving the project's marked changes (additions, replacements and removals, §2.1) and the values the framework leaves for it to set (`[sdlc-root]/process/project-section-markers.md` § When Markers Are Needed):
   - A filled `[build command]`-style placeholder: a build, test or start command, a health-check URL (e.g., `pnpm build` vs `[build command]`)
   - The project's agent names where the framework names a canonical agent (dispatch tables, examples)
   - `[PLUGIN: ...]` guards that have been resolved to direct invocations

   Anything else that differs from upstream (examples, terminology, rewritten steps) is a deviation, decided in Phase 1 (§2.1c): marked, or upstream's.

**Verbatim rule:** Framework content must be copied verbatim from the z-sdlc source — do not summarize, rephrase, condense, or rewrite in your own words. The source text is the canonical version. When merging, replace the project's framework sections with the exact z-sdlc text, then re-apply the project-set values step 4 lists (build commands, agent names, resolved guards) into the appropriate placeholders. If a framework section contains `[build command]` or similar placeholders, substitute the project's actual values — but do not rephrase the surrounding framework text.

**Key rule:** If a section exists in z-sdlc but not in the project, add it, unless a `PROJECT-SECTION-REMOVED` line names it. If a section was removed from z-sdlc, remove it from the project. If a section was modified in z-sdlc, update the framework logic while keeping project-specific values, unless a marked replacement stands in for it (then show the upstream change for review, §2.1d). Any other difference from upstream is a deviation (§2.1c).

**PROJECT-SECTION preservation with review:** If `PROJECT-SECTION` blocks exist within a skill being content-merged, apply the §2.1d content review's logged decisions (asked in Phase 1) before re-injection. These blocks contain project-specific content (e.g., dispatcher table entries added by `sdlc-develop-agent`, custom modifications from `sdlc-develop-skill`) that survive migration — but may need updating if upstream changed the surrounding framework patterns.

**BUNDLE-SECTION fragment injection (applies to every content-merged framework file, §2.2–§2.4 alike):** after the merge (and any PROJECT-SECTION re-injection) completes for a file, run the same fragment pass as §2.1 step 7 — strip any remaining `BUNDLE-SECTION` blocks, then for each installed bundle whose `fragments` map targets this file, append the current fragment from the z-sdlc source at `[target_tag]`. Most fragment targets are content-merged skills, so skipping this pass here would leave their bundle hooks stale or stripped while only direct-copied targets refresh.

### 2.3 Content-Merge: Disciplines

When the knowledge layer is the adapter's (Pre-Flight Check, Step 2, The knowledge layer is the adapter's), skip the discipline files the adapter took. One on disk merges as below.

Discipline files have:
1. **Framework structure** — knowledge store reference, summary, mutation verification rules, level definitions (in process-improvement.md only), each `## Parking Lot` heading with its italic instruction line, and the tracker's heading
2. **Project additions** — parking lot entries (with triage markers), active questions, project context sections
3. **Project-assessed data** — the status line, which the project assesses for itself, and the Process Maturity Tracker in `process-improvement.md` (between its `PROJECT-TRACKER` lines; levels reflect the downstream project's state, not the source repo's). A parking lot's data runs from after its heading and instruction line to the next `##`, in every `## Parking Lot` a file has

**Migration process:**
1. Update framework sections to match z-sdlc — **verbatim, not rephrased** — keeping the project's marks in them (§2.1)
2. Preserve all parking lot entries with their triage markers (these are project-specific knowledge)
3. Preserve active questions
4. Preserve project context sections (added by `sdlc-initialize` Phase 7)
5. Add the seeded insights upstream added since `source_version` (absent from its file then) — but do NOT overwrite triage markers on existing entries (the project may have triaged differently than the source repo). A seeded entry upstream had at `source_version` that the project lacks was removed by the project: leave it out
6. **Preserve project parking lot entries.** Discipline parking lot entries are project data — they need no PROJECT-SECTION markers, since this step keeps the project-data sections whole (`## Parking Lot`'s entries and triage markers, `## Project Context`, `## Active Questions`, the tracker). The framework sections around them follow the marks like any framework file: a project's change to one is marked, and an unmarked one is a deviation (§2.1c).
7. **Preserve the Process Maturity Tracker table as-is.** The tracker is delimited by `<!-- PROJECT-TRACKER-START -->` and `<!-- PROJECT-TRACKER-END -->` markers. Everything between these markers (including the table and last-updated note) reflects the project's assessed levels — never overwrite it. Update the framework sections *outside* the markers (level definitions, assessment procedure) to match z-sdlc. If the downstream file lacks these markers, treat the entire `### Process Maturity Tracker` section through the next heading as project data and preserve it.

### 2.4 Content-Merge: Audit Skill

`sdlc-audit` is a **dual-audience skill** (see §2.2 Step 0). Its reference docs (`compliance-methodology.md`, `improvement-methodology.md`) are heavily customized by projects to match their audit scope (deliverable catalogs, artifact chains, project-specific dimensions). The z-sdlc source version audits the framework source repo itself — a fundamentally different audience.

**Marked merge for the skill and its reference docs** (as every dual-audience skill, §2.2 Step 0):

1. Read the z-sdlc source versions of all audit skill files
2. Read the project's versions
3. Run deviation detection (§2.1c) on each: a project's audit dimension, improvement category or report format that differs from upstream without a mark was asked about in Phase 1, and is marked when CD kept it (usually as a replacement of upstream's section).
4. Update `SKILL.md` and each `references/*.md` from upstream, keeping the project's marked additions and replacements and leaving out what its removals name. Add new reference files that don't exist in the project.
5. Show, for review (§2.1d), every upstream change to a section the project replaced or removed.

**Auditor agent:** `sdlc-audit` dispatches the `sdlc-compliance-auditor` subagent, so the project needs its current version in `.claude/agents/`. Update an old copy, and re-install it if a prior migration removed it.

### 2.5 Content-Merge Verification Gate

**Before proceeding to agent updates**, verify the content-merge results from §2.2–2.4 didn't corrupt project data. This catches merge errors before they propagate into agent wiring.

**Quick checks (< 2 minutes):** (when the knowledge layer is the adapter's (Pre-Flight Check, Step 2, The knowledge layer is the adapter's), skip checks 1 and 2 for the files the adapter took)

1. **Tracker integrity** — read `[sdlc-root]/disciplines/process-improvement.md` and verify:
   - `<!-- PROJECT-TRACKER-START -->` / `<!-- PROJECT-TRACKER-END -->` markers are present
   - The table between markers contains the project's levels (not the z-sdlc source repo's levels)
   - Level definitions outside the markers were updated to match z-sdlc

2. **Parking lot preservation** — spot-check 2 discipline files:
   - Project-specific entries (dates, deliverable references) are still present
   - Triage markers (`[NEEDS VALIDATION]`, `[DEFERRED]`, `Promoted →`) were not overwritten
   - New seeded insights from z-sdlc were added without disturbing existing entries

3. **Skill customization preservation** — spot-check 1 skill:
   - The project's marked changes and project-set values (build commands, agent names) are intact
   - Framework sections were updated (compare against z-sdlc source)

4. **Audit skill** — verify all reference files were updated and any project-specific audit dimensions preserved

**Gate rule:** If any check fails, fix the merge before continuing. Do not proceed to Phase 3 with corrupted content — agent wiring decisions depend on accurate discipline and knowledge state.

---

## Phase 3: Update Project Agents

Project agents are NOT framework files — they're project-specific. But some sections come from the framework template and should be updated when the template changes.

### 3.1 Identify Template-Derived Sections

These sections originate from the framework and should be updated across all project agents:

| Section | Source | Update Rule |
|---------|--------|-------------|
| `## Knowledge Context` | agent-template | Must exist in every agent. If missing, add it. If present, update to match template wording. |
| `## Communication Protocol` | agent-template | Update the canonical protocol reference and the progress-update sentence after it to the template's wording (an old "Emit structured JSON progress updates" sentence becomes the template's "Send short plain-text progress updates to the orchestrator…" one). Preserve domain-specific handoff fields. |
| Memory section header/guidelines | agent-template | Update generic guidelines and "Surfacing Learnings to the SDLC" section. Preserve domain-specific "what to save" content. |

**NOT template-derived:** the frontmatter `description` field and the body's `## When to invoke` section are author/project-owned and are never added or auto-updated here, even when `agent-template.md`'s convention for them changes (e.g., the no-dialogue-examples rule). Overwriting a project's hand-tuned triggers and scenarios with framework defaults would be a regression, not an update. §3.4 offers an advisory-only fix suggestion instead — the project team decides.

### 3.2 Apply Template Updates

For each agent in `.claude/agents/`:
1. Check if `## Knowledge Context` section exists — add if missing, after the opening scope paragraphs and after `## When to invoke` when the agent has one
2. Verify Communication Protocol references `[sdlc-root]/knowledge/architecture/agent-communication-protocol.yaml`, and replace its progress-update sentence with the template's (§3.1). An agent whose restricted `tools:` line lacks `SendMessage` then has no channel for those updates: `tools:` is project-owned, so don't add it here; §3.4 lists the agent under Tool grants for the user to decide
3. Verify memory section guidelines match the latest template, sentence by sentence: a section that kept its heading but lost sentences (the Surfacing Learnings bullets' routing sentences, say) is out of date too
4. Do NOT touch: scope ownership, core principles, workflow, anti-rationalization tables, self-verification checklists, domain-specific content

### 3.3 Update Agent-Context-Map (if needed)

**Adapter delegation:** If the adapter declares a `knowledge-update` phase and the project has no `agent-context-map.yaml`, the adapter routes knowledge through its backend and keeps no map: skip this subsection, and never create the map. The adapter's handler doc says what stands in for it.

The agent-context-map is **never overwritten** because projects have their own agent names. But it must be updated for five scenarios. A declined knowledge file (`declined_files`) is never wired in, under any of them:

**New mappings for existing roles:** If z-sdlc added new YAML files that are relevant to existing agents, or mapped an existing file to a role (a path added to a role's list in the source's `agent-context-map.yaml` since `source_version`):
1. Read the project's `agent-context-map.yaml`
2. Read the z-sdlc source's `agent-context-map.yaml` for the new mappings (`git diff [source_version]..[target_tag] -- knowledge/agent-context-map.yaml` shows what was added)
3. Add new file paths to the project's existing agent entries (matching by role, not by exact name)

**Restored knowledge files:** A knowledge file CD chose to restore (§2.1c, a framework file the project lacks) is wired like a new one: add the source map's paths for it to the project's matching agent entries.

**New role entries:** If z-sdlc added an entirely new role section to the agent-context-map (e.g., `business-analyst`):
1. Read the project's `agent-context-map.yaml`
2. Check if the project has an agent that matches the new role (by role name or responsibility — e.g., the project may use `ba-agent` instead of `business-analyst`)
3. If a matching agent exists: add the new role section using the project's agent name, with the z-sdlc knowledge file paths
4. If no matching agent exists: add the role section as-is (the project can customize or remove it later)
5. Note the addition in the migration report so the project team can review the wiring

**Moved/renamed knowledge files:** If z-sdlc moved a file from one directory to another (identified in §2.1a):
1. Search the project's `agent-context-map.yaml` for the old path
2. Replace with the new path
3. Verify the new path exists on disk

**Removed knowledge files:** If z-sdlc deleted a knowledge file:
1. Search the project's `agent-context-map.yaml` for references to the deleted file
2. Remove those references
3. Note the removal in the migration report

Never remove project-specific mappings that aren't in the z-sdlc source — those were added during initialization or by the project team.

### 3.4 Downstream Impact Analysis

New or updated knowledge files and process docs may conflict with or improve the child project's existing artifacts — skills, agents, discipline entries, and knowledge overrides. This step identifies those impacts so the project team can decide what to act on.

**When to run:** Only when the migration includes new or substantively changed knowledge files, discipline insights, or process docs (identified in §1.2/§1.3). Skip if the migration is purely structural (file moves, template updates, manifest changes).

**Adapter delegation:** Under §3.3's condition (the adapter declares a `knowledge-update` phase and the project has no `agent-context-map.yaml`), the knowledge lives in the adapter's backend. Skip the knowledge-wiring check (the table's Agent definitions row, step 3's cross-reference): the adapter's lookup finds newly landed knowledge without wiring. Skip steps 4 and 5 for every file the adapter took: there's no file to read. The other checks run as written.

**What to scan in the child project:**

| Child Artifact | Where | What to Check Against New Knowledge |
|----------------|-------|-------------------------------------|
| Skill descriptions | `.claude/skills/*/SKILL.md` frontmatter | Activation framing rules — flag advisory descriptions ("best practices", "guidance for") that should say when the skill applies |
| Skill bodies | `.claude/skills/*/SKILL.md` content | AVOID example safety — flag unguarded anti-pattern examples missing the correct-pattern pairing |
| Skill bodies | `.claude/skills/*/SKILL.md` content | Deterministic-first — flag procedural instructions (file scanning, API calls, pattern matching) that could be scripts |
| Agent definitions | `.claude/agents/*.md` | New knowledge wiring — do any agents work in domains covered by newly added knowledge files but aren't wired to them? (Not under the adapter's delegation, above.) |
| Agent descriptions | `.claude/agents/*.md` frontmatter | Description-economy convention — flag `<example>` or `<commentary>` blocks, a missing "Do NOT use for" boundary sentence, a missing `## When to invoke` body section, or a description without its `Typical triggers include ...` sentence and pointer; suggest a fix (advisory only, see §3.1) |
| Agent tools | `.claude/agents/*.md` frontmatter | Tool-grant convention — flag a restricted `tools:` line that leaves out `SendMessage` on an agent whose Communication Protocol section says to send progress updates (its updates have no channel), that leaves out a tool the project's CLAUDE.md requires of agents doing that agent's work (its Agent Conventions grant list, Context7 for code against external libraries), or that grants an MCP server by prefix (`mcp__server`) instead of naming its tools; suggest the grant (advisory only: `tools:` is project-owned) |
| Discipline parking lots | `[sdlc-root]/disciplines/*.md` | Stale entries — do any `[NEEDS VALIDATION]` entries now have evidence from newly landed knowledge? (Not for a file the adapter took.) |
| Project knowledge | `[sdlc-root]/knowledge/**/*.yaml` | Contradictions — do any project-specific knowledge rules conflict with newly landed upstream rules? (Not for a file the adapter took.) |

**Process:**

1. **Read the changelog entries being applied** (from §1.2) to identify which new knowledge files and process changes are landing. Extract the key principles, rules, and patterns from each.

2. **Scan child skills:**
   - Glob `.claude/skills/*/SKILL.md`
   - For each skill, read the frontmatter `description` field and check activation framing
   - For each skill, grep for AVOID/DON'T/NEVER patterns without an adjacent correct-pattern ("Instead do", "DO this")
   - For each skill, grep for procedural instructions that describe step-by-step API calls, file reads, or pattern matching that could be a script
   - **Do not modify skills.** Collect findings.

3. **Scan child agents:**
   - Glob `.claude/agents/*.md` (excluding framework agents: `sdlc-reviewer.md`, `sdlc-compliance-auditor.md`)
   - For each agent, read its domain expertise description
   - Cross-reference against newly added knowledge files — if a new knowledge file covers a domain the agent works in but isn't in the agent's `## Knowledge Context` section, flag it (not under the adapter's delegation, above)
   - For each agent, check the frontmatter `description` field for `<example>` or `<commentary>` blocks or a missing "Do NOT use for" boundary sentence, and the body for a missing `## When to invoke` section or a description without its `Typical triggers include ...` sentence and `See When to invoke in the agent body.` pointer — flag against the description-economy convention
   - For each agent with a `tools:` line, check for `SendMessage` when its Communication Protocol section says to send progress updates, for each tool the project's CLAUDE.md requires of agents doing its work, and for an MCP server granted by prefix rather than by exact tool names — flag against the tool-grant convention. An agent with no `tools:` line inherits every tool and needs no grant.
   - **Do not modify agents.** Collect findings.

4. **Scan discipline parking lots:**
   - Read each `[sdlc-root]/disciplines/*.md` parking lot (none the adapter took)
   - For each `[NEEDS VALIDATION]` entry, check if newly landed knowledge provides evidence that would change the triage marker (promote to knowledge, or mark as validated)
   - **Do not modify entries.** Collect findings.

5. **Scan project knowledge:**
   - Read each `[sdlc-root]/knowledge/**/*.yaml` that the project has customized (none the adapter took) (use `git diff HEAD -- [sdlc-root]/knowledge/` to identify project-modified files)
   - Compare project-added rules against newly landed upstream rules for contradictions
   - **Do not modify files.** Collect findings.

**Present findings via `AskUserQuestion`** (run by a subagent: return them for the orchestrator to ask, `[sdlc-root]/process/headless-mode.md` § Subagents):

```
DOWNSTREAM IMPACT ANALYSIS
═══════════════════════════════════════════════════════════════

New knowledge landing this migration:
  [list of new/changed knowledge files and their key principles]

SKILL FINDINGS ([count] skills scanned)
  Activation framing:
    [skill-name] — description uses advisory framing: "[current text]"
      → Suggest: "[trigger reframing]"
  AVOID examples:
    [skill-name] — line N has unguarded anti-pattern
      → Suggest: pair with correct pattern
  Deterministic candidates:
    [skill-name] — §N describes procedural [API call/file scan] inline
      → Suggest: extract to scripts/ for consistency

AGENT FINDINGS ([count] agents scanned)
  Missing knowledge wiring:
    [agent-name] — works in [domain] but not wired to new [knowledge-file]
      → Suggest: add to agent-context-map.yaml
  Description economy:
    [agent-name] — description has `<example>` / `<commentary>` blocks / missing Do-NOT-use boundary / no When to invoke section / no typical-triggers sentence or pointer
      → Suggest: move `<example>` scenarios into a `## When to invoke` body section as prose bullets and name them in the description's typical triggers, end its prose with `See When to invoke in the agent body.`, drop `<commentary>`, add boundary sentence
  Tool grants:
    [agent-name] — sends progress updates but `tools:` has no SendMessage / lacks [tool] the project's CLAUDE.md requires / grants [mcp__server] by prefix
      → Suggest: add `SendMessage` or [tool] to `tools:` by exact name; name the server's tools the agent uses one by one

PARKING LOT FINDINGS
  Evidence available:
    [discipline] — "[entry title]" marked [NEEDS VALIDATION], new knowledge
    in [file] provides supporting evidence
      → Suggest: promote or update triage marker

KNOWLEDGE CONFLICTS
  [file] rule [id] conflicts with upstream [file] rule [id]: [description]
    → Suggest: reconcile — project rule may need updating

No findings in a category? Omit that category entirely.
Apply any of these? (list numbers, "all", or "skip")
```

**Gate rule:** User chooses which findings to apply. For each approved finding:
- Skill description reframing → edit the skill's frontmatter
- AVOID example fixes → edit the skill body
- Agent knowledge wiring → edit `agent-context-map.yaml`
- Agent description fix → edit the agent's frontmatter `description` field, and add or edit its `## When to invoke` section
- Agent tool grant → edit the agent's frontmatter `tools:` line
- Parking lot triage updates → edit the discipline file
- Knowledge conflict resolution → edit the project knowledge file

Log all applied changes in the migration report (§4.6). Log all skipped findings too — they serve as tech debt awareness.

**Why this matters:** Without this step, new knowledge lands in `[sdlc-root]/knowledge/` but the project's existing skills and agents continue operating with stale assumptions. The knowledge is available but not applied. This step closes the gap between "framework updated" and "project benefits from the update."

---

## Phase 4: Verification

### 4.1 File Path Integrity

**Adapter delegation:** When the knowledge layer is the adapter's (Pre-Flight Check, Step 2, The knowledge layer is the adapter's), there's no map to check: skip the loop below, and write the report's map line as `n/a (no map: the adapter holds the knowledge layer)`. With a map on disk, run it as usual.

```bash
# Verify all agent-context-map paths resolve
for path in $(grep -E '^\s+- ' [sdlc-root]/knowledge/agent-context-map.yaml | sed 's/.*- //'); do
  [ -f "$path" ] || echo "BROKEN: $path"
done
```

### 4.2 Agent Consistency

```bash
# Verify all agents have Knowledge Context section
for agent in .claude/agents/*.md; do
  grep -q '## Knowledge Context' "$agent" || echo "MISSING Knowledge Context: $agent"
done
```

### 4.3 Skill Verification

Spot-check 2-3 skills to confirm:
- Framework sections updated correctly
- Project customizations preserved
- No orphaned references to removed framework features

### 4.3a CLAUDE-SDLC.md Compatibility Check

The project's `CLAUDE.md` contains CLAUDE-SDLC.md content — skill names, process file paths, conventions, and workflow rules. If the migration renamed a skill, changed a convention, or modified a path, the project's CLAUDE.md will have stale references.

**Check for:**

1. **Skill name references (guarded renames)** — driven by `skeleton/contract_changes.yaml` entries with `type: rename_skill`. Only rename references to skills that actually exist in the project. Full guarded rename rules for both skills and agents (inventory check, chained renames, logging): see `references/guarded-renames.md`.

2. **Agent name references in dispatching skills (guarded renames)** — skills that dispatch subagents contain project-specific agent names. Do NOT rename to match upstream unless the target agent exists. Full rules: see `references/guarded-renames.md`.

3. **Process file paths** — verify paths like `[sdlc-root]/process/overview.md`, `[sdlc-root]/process/sdlc_changelog.md`, `[sdlc-root]/process/compliance_audit.md` still exist

4. **Convention changes** — if the changelog (§1.2) flagged breaking convention changes (renamed concepts, changed workflow rules), check whether the project's CLAUDE.md still uses the old terminology

5. **New sections in CLAUDE-SDLC.md** — compare the project's CLAUDE.md SDLC sections against the current `CLAUDE-SDLC.md` source. If new sections were added (e.g., new workflow rules, new verification policies), they should be merged into the project's CLAUDE.md

6. **Optional sections** — some SDLC sections are conditionally included based on project characteristics. Check if the project should have optional sections it doesn't currently have:

   | Optional Section | Detection Signals | Template |
   |-----------------|-------------------|----------|
   | Data Pipeline Integrity | `seeds/`, `scrapers/`, `etl/`, `pipelines/` dirs; `*seed*.{ts,js,py}`, `*scrape*.{ts,js,py}` files; allowlist/blocklist files | `templates/optional/data-pipeline-integrity.md` |
   
   If signals are detected but the section is missing from the project's CLAUDE.md, ask CD whether to add it.

**Gate rule:** If the project's CLAUDE.md references a renamed skill or removed path, fix it. If dispatching skills reference nonexistent agents, keep the project's original agent names. Stale references cause silent process failures — Claude Code follows the instructions but they point nowhere.

### 4.4 Post-Migration Compliance Audit

**MANDATORY — do not skip.** Dispatch the `sdlc-compliance-auditor` subagent directly to verify migration integrity. Do not ask the user to invoke `/sdlc-audit` separately — dispatch the subagent yourself as part of this skill's execution.

**Dispatch prompt for the subagent:**

> Run a compliance audit focused on migration integrity. Check all 9 dimensions, with special attention to:
> - Dimension 7 (Migration Integrity): All framework files match the z-sdlc source at [target_tag], except where this run's decisions say otherwise: files CD skipped, drift CD kept, marked replacements and removals, values the project sets, and adapter-transformed text. Those differences are expected; pass the list: [decisions from the transaction log]. When the knowledge layer is the adapter's, the files it took under `[sdlc-root]/knowledge/` and `[sdlc-root]/disciplines/` have no copy on disk and no `installed_files` entry, and aren't missing: pass their paths: [files the adapter took]
> - No orphaned files from previous versions remain
> - Agent-context-map paths all resolve (n/a when the knowledge layer is the adapter's: there's no map)
> - Content-merge preserved project data (tracker levels, parking lot entries, skill customizations)
> - CLAUDE-SDLC.md references in CLAUDE.md are valid
> - `.claude/agents/sdlc-compliance-auditor.md` is present and current
> - The manifest §4.5 is about to write. `.sdlc-manifest.json` on disk keeps the previous version's values until then, so judge Dimension 7 against these instead: `source_version` [target_tag], `source_version_sha` [the tag's commit], `declined_files` [after this run's decisions], `file_count` [§4.5 step 4c], and the new hash of every file this run wrote: [path → sha256]
>
> **Context:** This audit runs immediately after migration applied changes. Uncommitted files in the working tree are expected — the user has not committed yet. Do NOT flag uncommitted migration files as findings.

Present the subagent's findings to the user before proceeding to §4.5.

If the audit returns findings:
- **Critical/Major:** Fix before continuing. Re-dispatch the auditor after fixes.
- **Minor/Info:** Log in the migration report, continue to §4.5.

### 4.4a Adapter Post-Operation

**Adapter delegation:** If the adapter declares a `post-operation` phase, execute the adapter's post-operation instructions after the compliance audit (§4.4) and before the manifest update. This is the adapter's opportunity to run its own integrity verification (e.g., contract residue scan, backend consistency check).

If the adapter's handler specifies `warn-continue` on failure (recommended for this phase), log the warning and proceed to §4.5. If `halt`, stop and report.

When no adapter is declared, skip to §4.4b.

### 4.4b Verify Plugin Readiness

Run the readiness check in `[sdlc-root]/plugins/README.md` § Readiness check (the copy §2.1 just wrote), for the project's languages and UI, on every migration, so a gap that appeared after setup shows up too. Log the results for the migration report (§4.6).

### 4.5 Update Manifest

After migration, update `.sdlc-manifest.json`:

1. **Update `source_version`** to the target release tag (e.g., `v1.4.0`). Also set `source_version_sha` to the tag's commit hash for precise diff resolution.
1a. **Point `source_repo` at the framework's current home.** The repository moved from `Inpacchi/cc-sdlc` to `endless-galaxy-studios/z-sdlc` (2026-10-12); GitHub redirects the old URL, but only until something takes the old name. If `source_repo` names `github.com/Inpacchi/cc-sdlc` (HTTPS or SSH, with or without `.git`), rewrite it to the same form at the new home: `https://github.com/endless-galaxy-studios/z-sdlc.git` or `git@github.com:endless-galaxy-studios/z-sdlc.git`. Leave any other value alone (a fork or a local path is deliberate).
2. **Add missing fields** if the manifest predates this migration:
   - `sdlc_root`: set to `ops/sdlc`
   - `installed_files`: back-fill if absent (hash every file in `skeleton/manifest.json` source_files **plus every installed bundle's `skills`, `process` and `tree` files** at its installed path (never its seeds), except the never-overwrite files; mark `installed_at: "backfilled-{CURRENT_VERSION}"`)
   - `installed_bundles`: back-fill from the §2.0a detection result (empty array if no bundles detected)
   - `last_applied_contract_id`: if absent, back-fill to `"0000"` before consuming pending_changes; if already set, leave untouched until step 5 below
   - **Any field added by a `manifest_field_added` contract entry in pending_changes** — apply its `default` value
2b. **Refresh the `adapter` block** (when it isn't null) as Pre-Flight's adapter detection resolved it: `supported_zsdlc_version` from the live `adapter.json` under the new key, `plugin` as the full id the lookup matched (`<name>@<marketplace>`), and no `plugin_root` that is absolute or outside the project (`[sdlc-root]/process/adapter-lifecycle-protocol.md` § Detection during migration). An adapter's `post-operation` check compares against these values.
3. **Refresh `installed_files` hashes.** For every file the migration just touched — direct copies, content-merges, drift resolutions — recompute SHA-256 of the final on-disk content and update the corresponding entry. For drift cases where CD chose "keep mine", record the current hash so the next migration sees a clean baseline. For files CD chose to overwrite with upstream, the new hash reflects the upstream content. This keeps drift detection accurate for the next migration. A file the adapter took during this run (its `knowledge-update` removed the copy) gets no entry, and an entry it had is dropped.
4. **Update `installed_bundles`** to include each bundle this run installed (§1.0). A debut CD accepts in §4.7 is recorded by its own bundle-only run.
4a. **Update `bundle_fragments`** to reflect every `BUNDLE-SECTION` fragment injected this run (§2.1 step 7, and §1.0's installs): label `bundle/fragment` → target path. Remove entries for fragments upstream no longer declares (their blocks were stripped by §2.1 step 7's strip pass and not re-added).
4b. **Update `declined_files`** from the run's decisions: add each file CD kept removed (`{"why": ..., "decided": "CD, <date>"}`), drop each one CD took back or upstream deleted, and move each one upstream moved. A declined file has no `installed_files` entry: drop it there.
4c. **Set `file_count`** to the number of `installed_files` entries after steps 2 to 4b, as `sdlc-initialize` counts it (add the field if the manifest lacks it).
5. **Update `last_applied_contract_id`** to the newest `id` in `contract_changes.yaml`. Do this only after §4.3a, §4.7, and every other pending-change consumer has run successfully — if any of them failed, leave the old id so the next migration retries.

```bash
# Read existing manifest
MANIFEST=$(cat .sdlc-manifest.json)

# Update source_version to release tag
MANIFEST=$(echo "$MANIFEST" | jq --arg v "$TARGET_TAG" '.source_version = $v')

# Store the tag's commit SHA for precise diff resolution
MANIFEST=$(echo "$MANIFEST" | jq --arg v "$TARGET_SHA" '.source_version_sha = $v')

# Add sdlc_root if missing
if ! echo "$MANIFEST" | jq -e '.sdlc_root' >/dev/null 2>&1; then
  MANIFEST=$(echo "$MANIFEST" | jq --arg r "$SDLC_ROOT" '.sdlc_root = $r')
fi

echo "$MANIFEST" > .sdlc-manifest.json
```

### 4.5a Catalog Columns

For each `catalog_column_added` entry in pending_changes, update the project's `docs/_index.md` (skip if the file doesn't exist):

1. Find the active deliverables table: the first table whose header row starts `| ID | Name | Status`. If its header already has the entry's `column`, skip the entry (the project added it by hand or a previous run did).
2. Insert the column after the entry's `after` column in the header, a `---` cell in the separator row, and the entry's `default` in every data row of that table. Leave every other table alone.
3. If the entry has a `note` and the file has a `## Notes` section, append the note as a bullet there unless an equivalent bullet already exists.
4. Show CD the diff of `docs/_index.md` with the migration summary. It is project content, so it's never overwritten wholesale. Run this before §4.5 step 5, so a failure leaves `last_applied_contract_id` where it was.

### 4.5b Record the Migration in the Project Changelog

The project's changelog is its own record (§1.3, never overwritten), so the migration records itself there. Prepend one entry above the newest one, in the file's format:

- **Title:** `## YYYY-MM-DD: Migrated to z-sdlc vX.Y.Z (from vA.B.C)`
- **Origin:** the migration, and who ran it.
- **What happened:** one or two sentences: what kind of release it was (fixes, new capabilities, contract changes).
- **Changes made:** the titles of the upstream changelog entries applied (from §1.2), each one line, and what the project decided: drift resolutions, bundles accepted or declined, PROJECT-SECTION reviews, files removed.
- **Rationale:** omit unless the project made a choice worth explaining.

Never copy upstream entries into the project's changelog: the source repo's changelog at the target tag is the full framework history (§1.2 reads it there).

### 4.5c Archive the Project Changelog

After §4.5b's entry is in, run the archive script the migration just installed (§2.1), giving it z-sdlc's changelog and archive files at the target tag:

```bash
{ git -C [z-sdlc-path] show [target_tag]:process/sdlc_changelog.md
  for f in $(git -C [z-sdlc-path] ls-tree --name-only [target_tag] process/changelog-archive/); do
    git -C [z-sdlc-path] show "[target_tag]:$f"
  done
} | python3 .claude/skills/sdlc-archive/scripts/changelog_archive.py archive [sdlc-root]/process/sdlc_changelog.md --upstream -
```

Two kinds of entry move, unedited and in their order, to `[sdlc-root]/process/changelog-archive/YYYY-Qn.md`, and the changelog gets one pointer line:
- **Entries copied from z-sdlc** (older installs and migrations copied them; a `## YYYY-MM-DD: Title` line that matches one upstream), whatever their date and the file's size: the project's changelog holds only its own entries (CD, 2026-10-11).
- **The project's own entries** dated before the previous calendar quarter, once the file is over about 150 KB.

This is automatic (contract 0017): don't ask CD. Exit 2 means the files didn't parse or an entry appears twice, and nothing was written: report it and leave the changelog as it is. Put the counts it prints in §4.6's report. If an adapter declares `post-file-write`, don't run it on the archive files (hard exclusions).

### 4.6 Report to User

```markdown
## SDLC Migration Complete — {N} files updated, all gates passed

[1-2 sentences: what the migration brought (e.g., "Upgraded from v1.2 to v1.3 — added 3 new knowledge files, merged 2 expanded skills, wired 4 agent roles"). State any items needing manual review.]

### Source Version
- Previous: [source_version] ([old SHA short])
- Current: [target_tag] ([TARGET_SHA short])

### Changes Applied
- Agent memory gitignored: yes/already present
- Previously tracked agent memories unstaged: yes/no/not applicable
- Skills updated: N (framework sections merged, the project's marked changes kept)
- Migrate rules: this copy / followed [target_tag]'s sdlc-migrate (§1c)
- Knowledge files added: N [list new files from upstream]
- Knowledge files merged: N (upstream's entries updated, the project's own entries and marked changes kept)
- Knowledge marks to review: N [list each replaced or removed entry whose upstream version changed since source_version (§2.1b step 4)]
- Knowledge conflicts: N [list units both upstream and the project added under one name (§2.1b)]
- Knowledge spec_relevant overrides preserved: N [list files where project `true` was kept]
- Knowledge spec_relevant upstream upgrades: N [list files where upstream is now `true` — review recommended]
- Knowledge files removed (moved/deleted in source): N [list old paths]
- Declined files (`declined_files`): N kept · upstream changed: [list — remove an entry to take one back] · recorded this run: [list] · taken back: [list]
- New agent roles added to context-map: N [list roles] (n/a when the adapter holds the knowledge layer, §3.3)
- Process docs updated: N (direct copy, excluding agent-selection.yaml)
- Templates updated: N (direct copy, excluding templates/optional/)
- Agent template updated: yes/no
- Agents updated: N (Knowledge Context / Communication Protocol sections)
- Agent-context-map paths updated: N (moved/removed file paths corrected; n/a when the adapter holds the knowledge layer, §3.3)
- Auditor updated: yes/no
- Plugin setup guides added: N [list new plugin setup files — recommend installation to user]
- CLAUDE-SDLC.md merged into CLAUDE.md: yes/no/not needed
- Changelog archived: N entries moved to `changelog-archive/` [list quarter files], changelog now N KB / not needed (under 150 KB or nothing older than the previous quarter)

### Legacy Cleanup
- Standalone CLAUDE-SDLC.md removed: yes/no/not present

### PROJECT-SECTION Content Review (§2.1d)
- Marked blocks found: N
- Reviewed (non-OK findings): N
- Decisions:
  - Kept as-is: N (list labels)
  - Updated by user: N (list labels)
  - Removed: N (list labels)
  - Merged: N (list labels)
- Blocks skipped (too recent or no baseline): N
- Replacements and removals kept: N (list labels and targets)

### Deviations (§2.1c)
- Files with unmarked project changes: N
- Marked: N (list files and labels) · Overwritten with upstream: N (list files) · Skipped: N (list files; their differences show again next time)

### Preserved
- The project's marked changes, and the values the framework leaves it to set (build commands, agent names, resolved guards)
- Discipline parking lot entries and triage markers
- Process Maturity Tracker (project-assessed levels, not source repo levels)
- Agent-context-map agent names and project-specific mappings
- The project's process changelog (one migration entry prepended, §4.5b; old quarters archived unedited, §4.5c)
- Project agent domain content (scope, principles, workflow, anti-rationalization)
- Knowledge file project additions (project-specific keys preserved via key-level merge)
- Knowledge file `spec_relevant` project overrides (true values preserved)

### Upstream Candidates
- [file]: [the project's fix to framework text that markers can't hold, §2.1c] / none
- Send these to z-sdlc (CD decides how); until a release carries them, the project re-applies them after each migration.

### Downstream Impact Analysis (§3.4)
- Skills scanned: N
- Agents scanned: N
- Findings: N (applied: N, skipped: N)
- Applied: [list changes made]
- Skipped: [list findings deferred — serves as tech debt awareness]

### Gates Passed
- §1.2 Changelog review: user confirmed migration summary
- §2.5 Content-merge verification: tracker intact, parking lots preserved, skills spot-checked
- §3.4 Downstream impact: user reviewed findings
- §4.3a CLAUDE-SDLC.md compatibility: no stale references / [list fixes]

### Bundles
- Installed on request (§1.0): [each bundle: its files written, its render's result, its `enable` runbook if it has one] / none
- Copied back (§2.0a): [each skill or process doc an installed bundle lists that the project lacked] / none
- After migrating (§2.0a): [each item a bundle's `## After migrating` section makes due, with CD's step] / nothing due
- Open runbooks: [each installed bundle's `enable` runbook whose record isn't done, and each `setup` runbook whose record isn't done or declined: id, Status ("no record yet" when there's none), Next; continue with `sdlc-run-runbook <id>`] / none

### Plugins
- context7: [installed / NOT INSTALLED — see [sdlc-root]/plugins/context7-setup.md]
- LSP: [installed / not applicable / NOT INSTALLED — see [sdlc-root]/plugins/lsp-setup.md]
- Playwright MCP: [installed / not applicable (no UI) / NOT INSTALLED — see [sdlc-root]/plugins/playwright-mcp-setup.md]

### Verification
- All agent-context-map paths resolve: yes/no (n/a when the adapter holds the knowledge layer, §4.1)
- All agents have Knowledge Context: yes/no
- Spot-check passed: yes/no
- Post-migration audit: passed/findings fixed (auditor dispatched automatically in §4.4)

### Next Steps
1. Commit the migration with: `sdlc(migrate): upgrade z-sdlc from [source_version] to [target_tag]` (a bundle-only run: `sdlc(migrate): install the <bundle> bundle (z-sdlc [target_tag])`)
2. Do the **Bundles** section's after-migrating steps (CD's), each before what it guards (the next production gate, a runner more than 30 days behind)
3. If the migration goes up as a pull request, check it merges cleanly (`gh pr view --json mergeStateStatus`; `DIRTY` means conflicts). GitHub runs no `pull_request` workflows on a PR with merge conflicts, so CI shows nothing instead of a failure.
```

### 4.7 Offer Newly Debuted Bundles and Setup Runbooks

Two offers follow the migration report, each made whether or not the other has anything to offer: newly debuted bundles, then `setup` runbooks (the end of this section). Run by a subagent, return both offers for the orchestrator to put to CD (`[sdlc-root]/process/headless-mode.md` § Subagents).

After the migration report, surface any `bundle_debut` entry in **pending_changes** whose bundle isn't already installed. Only debut entries pending for this migration trigger the offer — bundles CD previously declined (debut entry is no longer pending because `last_applied_contract_id` has advanced past it) are not re-offered. This prevents nagging every migration about the same bundle.

For each such bundle:

> New bundle available since your last migration: **`[bundle.name]`** — [bundle.description]
>
> Skills it would add: [list bundle.skills]
> Process docs it would add: [list bundle.process — omit line if none]
> Framework files it would hook into: [list distinct bundle.fragments targets — omit line if none]
> Project files it would install: [bundle.tree.to and bundle.seed.to, with a count of each — omit line if neither]
> Requires: [bundle.requires — omit line if none]
>
> Install it now?

**Predecessor detection (before the offer, for bundles carrying `process` files):** check whether any of the bundle's `process` file paths already exist in the project. A hit means the project hand-rolled an equivalent of this bundle before it existed upstream (or received one from another project). Do **not** blind-overwrite. Say what was found and ask CD: **adopt** (preserve the existing file's `PROJECT-SECTION` blocks — including any configuration block — into the bundle's version, replace the body, then flag any project-local `PROJECT-SECTION` blocks in *other* framework files that duplicate what the bundle's fragments now provide, so CD can retire them) or **skip** (leave the hand-rolled version alone; the bundle is not installed and the debut entry is consumed as declined).

**Predecessor detection for bundles carrying a `tree`:** if the project already has files under `tree.to` (it incubated the bundle, or copied it), offer **adopt**: list every tree file whose content differs from the project's copy, with the diff, and on CD's yes replace them; leave the files at seed paths and any files the bundle doesn't list as they are; then render. **Skip** leaves everything alone and declines the bundle. A bundle whose `requires` the project doesn't meet (an `sdlc_root` other than the one required) is not offered; log why.

If CD accepts: install it after this run's own steps, as a bundle-only run of that one bundle (§1.0, and §1.1's bundle-only run). §4.5 has put the project on `[target_tag]`, and CD's yes here, with any predecessor answer, is that run's Phase 1 decision point: §1.0's other checks still run, and one that fails stops that install, not this run. It writes the bundle's files with the adapter's `post-file-write` after each, runs its `render`, dispatches §4.4's auditor and the adapter's `post-operation` (§4.4a) over what it wrote, records the bundle in `installed_bundles` and `bundle_fragments` once its files are written (§4.5 steps 4 and 4a), adds its own changelog entry (§4.5b) and reports (§4.6). It is a run of its own, with its own run ID (§ Transaction Log), so an adapter's snapshot, counts and undo cover only that bundle's files. It makes no §4.7 offers of its own. Several accepted bundles are installed one run each, in the order offered. Run by a subagent, the run the orchestrator starts with CD's answers does the installs. If the bundle's process docs hold an `enable` runbook (a `**Runbook:**` marker line, `[sdlc-root]/process/runbooks.md`), tell CD and offer to start it now with `sdlc-run-runbook <id>`, or in any later session — installing without enabling is valid and leaves the bundle inert. **Headless run:** offer nothing; list each runbook's id in the result.

A bundle this run installed on request (§1.0) gets the same `enable` runbook offer here, before the debut offers.

If CD declines: do nothing. The debut entry will be marked consumed when §4.5 advances `last_applied_contract_id`, so this bundle won't be offered again automatically. CD can still install it later by asking for it by name (§1.0), with a migration or on its own. Don't add it to `installed_bundles` by hand without its files: that records a bundle whose files were never installed.

Do **not** auto-install bundles. Do **not** remove installed bundles the project chose to adopt.

**Then offer each `setup` runbook the project has no record of** (a marker with `**When:** setup` in `[sdlc-root]/process/*.md`, the copies §2.1 wrote; `[sdlc-root]/process/runbooks.md`). The test is the record, not the release that shipped the runbook, so a project that skipped releases, or migrated with a copy of this skill from before it, is still offered it. Tell CD what it sets up, and what the project already has that its first step will adopt (an executable `[sdlc-root]/external-review.sh`, a root verify command; declining changes neither). Offer three answers: now (`sdlc-run-runbook <id>`), later (nothing written; the next migration offers it again), or not for this project (its record, at the marker's path, with **Status:** `declined` and the date, so it isn't offered again). Then tell CD how the report's Open runbooks line changes with the answers. **Headless run:** offer nothing and write nothing; list each id in the result.

---

## Recovery / Emergency Restore

If migration fails, crashes, or leaves the workspace inconsistent, see `references/recovery-procedures.md` for diagnosis commands, state-to-action mapping, and last-resort procedures. Migration is designed to be resumable — most scenarios resolve via re-running `/sdlc-migrate`.

---

## Red Flags

Common anti-patterns and their corrections (direct-copy temptation, agent name assumptions, verbatim rule, guarded renames, marker staleness, and more): see `references/red-flags.md`.

## Integration

- **Feeds into:** `sdlc-audit` skill (post-migration compliance audit)
- **Depends on:** z-sdlc source repo (reads via git), `.sdlc-manifest.json` (version tracking)
- **Uses:** `AskUserQuestion` (changelog review gate, user confirmation), `[sdlc-root]/process/adapter-lifecycle-protocol.md` (when adapter declared), `.claude/skills/sdlc-archive/scripts/changelog_archive.py` (§4.5c)
- **Related:** `sdlc-initialize` (first-time setup — use that, not this, for new projects)

## Migration vs Initialization

| Concern | Initialization (`sdlc-initialize`) | Migration (`sdlc-migrate`) |
|---------|-------------------------------------|----------------------------|
| When | First install | Framework update |
| Agent creation | Creates new agents from scratch | Updates template-derived sections in existing agents |
| Skills | Copies from z-sdlc | Merges framework changes into project-customized skills |
| Context map | Wires generic roles to project agents | Adds new knowledge file mappings only |
| Disciplines | Copies templates | Preserves parking lot entries, updates framework sections |
| Destructive? | No (creates new) | No: merges, keeping marked project changes; an unmarked difference is replaced only after CD says so (§2.1c) |
