#!/usr/bin/env bash
# A factory branch, read in an agent job and written in a writer job. Run in the repository.
# Usage: factory_branch.sh <command> [args]
#
#   fetch <branch>        fetch refs/heads/<branch> with READ_TOKEN (sent as a header, never stored)
#                         and print its commit
#   check <branch> <head> <code|doc>
#                         fetch <branch>, refuse it unless it is still at <head>, and refuse any path
#                         it changes since its merge base with HEAD (the default branch) that the
#                         publish guard refuses in a factory commit (implement_guard.refused); doc also
#                         refuses anything outside the document stages' paths. A run on the branch
#                         publishes only what that guard accepts, so it starts from the same rules.
#                         Prints the merge base on success.
#   switch <head> [--merge <merged> <conflicts>]
#                         detach at <head> with HEAD's agent configuration, CODEOWNERS and services list
#                         (services.py and services.json, which the stage's MCP step runs from the
#                         working tree) laid over the branch's older copy and hidden from git: the run
#                         has current skills, path rules and services, and nothing of them can be
#                         committed (tracked copies are skip-worktree, new files excluded). With --merge (a
#                         resolve, process/factory.md § Resolving conflicts): first merge <merged> (the default
#                         branch's head) into <head> with `git merge --no-ff --no-commit`, so the job, never the
#                         agent, writes every file the default branch changed (sandboxed Bash can't write a root
#                         package.json, .github or .claude), and the agent is left the conflicted files, with
#                         MERGE_HEAD, to resolve and commit. Their paths go to <conflicts>, NUL-separated (empty
#                         for a clean merge, which is left staged). The configuration is laid over after the
#                         merge, so it's the merged tree's that git hides. Exit 2 when the merge fails
#                         otherwise.
#   merged-in <base> <bundle> <branch>
#                         (a revision's or a resolve's writer job, before the guard) print the newest commit of the
#                         default branch the run's commits merged in: a conflicted PR's merge, or one CD asked for
#                         (/opt/factory/merge-default); or nothing. When it brings in a workflow, and one changed on the default branch since, its tip is merged too:
#                         GitHub takes the App's push of a workflow only as the default branch has it now. Exit 3 when
#                         that conflicts
#   test-merge <head> <onto> [doc]
#                         whether merging <onto> (the default branch's head) into <head> leaves conflicts, and whether
#                         the factory may merge it, from git's own merge on objects (merge-tree: nothing checked out,
#                         nothing of either side run). One line: clean (it merges cleanly, or <head> has <onto>
#                         already); manual (git stops with no conflicted file to name); dependency <path> (a dependency file in conflict: the install reads it, and a lock file is
#                         regenerated, never merged by hand); protected <path> (the merge would carry this PR's edit
#                         into a path the factory never changes, which switch --merge refuses); many <n> (more
#                         conflicted files than a run's result can note, MAX_CONFLICTS); else conflicts. A resolve and
#                         a revision that merges first both ask it before switch --merge. doc (a spec or plan PR's):
#                         a path the PR brings outside the document stages' paths is protected too.
#   push <branch> <base>  (writer job) fast-forward <branch> from <base> to $RUNNER_TEMP/out/head
#                         with GH_TOKEN, refusing if the branch moved since the run started; a branch
#                         already at that head (the job re-run after its push) is left as it is
#   onto <branch> <base> <default-branch> <bundle>
#                         (writer job, a new branch, after the guard accepted $RUNNER_TEMP/out/head on <base>)
#                         print the base the branch is published on. GitHub judges a new branch's workflow
#                         files against the default branch, so a workflow that changed there during the run
#                         reads as one this branch undoes, which the App (no workflows permission) can't
#                         push. Then the commits are replayed onto the default branch's tip (fetched with
#                         READ_TOKEN), keeping each one's author, committer and message, so the same commits
#                         on the same tip replay to the same SHAs. Otherwise <base> is printed and nothing
#                         changes. A branch that already exists is this run's push when the commits replayed
#                         onto the commit below its own reproduce it (a re-run after the push, even once the
#                         tip has moved on), and anything else is printed <base>, for create to refuse.
#                         On a move: the replayed commits are bundled to <bundle> (beside the run's own, so the
#                         guard finds what the job handed over with it), the
#                         checkout is detached at the new base (the writer's checkout is always the base its
#                         commits sit on), and the first pass's refs/factory/head and $RUNNER_TEMP/out are
#                         cleared, for the guard to check the commits again there. What the run wrote of its own
#                         commits, in its files, messages and $RUNNER_TEMP/result.json, names the replayed ones
#                         (moved_commits.py). Exit 3: they don't replay
#                         cleanly (a conflict, or a commit the default branch already made), and the
#                         checkout is left as it was. Where both sides only added lines at the same place in the
#                         changelog or the catalog (each run's entry at the changelog's top, its row at the catalog's
#                         end), the replay keeps both (keep-both): that is no conflict. Nor is the catalog's Next ID
#                         line when both moved it (both added a plan): it takes the higher ID.
#   create <branch>       (writer job) push $RUNNER_TEMP/out/head as the new branch <branch> with GH_TOKEN; a
#                         branch already at that head (the job re-run after its push) is left as it is, and
#                         one anywhere else is another run's, refused
#   keep-both <first> <base> <main> <replayed> [next-id]
#                         (git's merge driver, set by onto's replay for the changelog and the catalog only) merge a
#                         file the default branch (<main>) and a replayed commit both changed, from <base>: where
#                         both only added lines at the same place, both are kept whole, <first>'s (main or replayed)
#                         above; a line either side changed or removed there is a conflict (exit 1). With next-id
#                         (the catalog's): a Next ID line both changed, and nothing else beside it, takes the side
#                         with the higher ID, its line as that side wrote it (`Next ID: **D24**` or
#                         `**Next ID:** D24`; the default branch's on a tie). The result is written to <main>
# (resume_state.py restore lays the same files over a restored plan base.)
# check and switch run in an agent job before its agent, from the frozen copy in $CHECKS, check first.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
cmd=${1:-}
if [ $# -gt 0 ]; then shift; fi

# The most conflicted files one run resolves: its result notes each one (revise.schema.json's resolve, maxItems).
MAX_CONFLICTS=40

# git with hooks and fsmonitor off, as the guards run it.
g() { git -c core.hooksPath=/dev/null -c core.fsmonitor=false "$@"; }

# git with READ_TOKEN sent as a header, never stored.
authed() {
  local auth
  auth="AUTHORIZATION: basic $(printf 'x-access-token:%s' "$READ_TOKEN" | base64 -w0)"
  GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.extraheader GIT_CONFIG_VALUE_0="$auth" "$@"
}

# fetch <branch> [depth]: print its commit. Each step returns its own failure: callers run it inside $(...), where
# set -e doesn't reach, and a failed fetch would otherwise print FETCH_HEAD as the commit and succeed.
fetch() {
  authed git fetch -q ${2:+--depth="$2"} origin "refs/heads/$1" || return 1
  git rev-parse FETCH_HEAD || return 1
  rm -f .git/FETCH_HEAD
}

# replay <tree> <from> <to>: cherry-pick from..to onto the worktree <tree>'s HEAD, one commit at a time, each with
# its own committer (the runner has no identity; the author and message come with the pick), and print the new head.
# Each gets a new SHA, so what it says of the run's earlier commits is said of the new ones (moved_commits.py): the
# pairs are left in moved-commits beside the tree, for the run's result.
# Fails on a conflict, and on a commit that comes out empty (the default branch already made it).
# Two runs that both add a changelog entry, or a catalog row, add them at the same place, which git calls a conflict.
# keep-both merges those two files instead: the run's entry above the default branch's in the changelog (newest
# first), its row after the default branch's in the catalog (in the order they merge), and in the catalog the higher of
# two moved Next IDs (two plans). It is set on these cherry-picks alone, through an attributes file beside the tree,
# so the repository's own merges are as they were.
replay() {
  local tree=$1 attrs="${1%/*}/attributes" picked="${1%/*}/picked-commits" c onto head
  onto=$(g -C "$tree" rev-parse HEAD) || return 1
  : > "$picked"
  printf '%s\n' "/ops/sdlc/process/sdlc_changelog.md merge=factory-newest-first" \
    "/docs/_index.md merge=factory-appended" > "$attrs"
  for c in $(g rev-list --reverse "$2..$3"); do
    GIT_COMMITTER_NAME=$(g log -1 --format=%cn "$c") GIT_COMMITTER_EMAIL=$(g log -1 --format=%ce "$c") \
      GIT_COMMITTER_DATE=$(g log -1 --date=raw --format=%cd "$c") \
      g -C "$tree" -c commit.gpgSign=false -c core.attributesFile="$attrs" \
        -c merge.factory-newest-first.driver="bash '$here/factory_branch.sh' keep-both replayed %O %A %B" \
        -c merge.factory-appended.driver="bash '$here/factory_branch.sh' keep-both main %O %A %B next-id" \
        cherry-pick --allow-empty "$c" >&2 || return 1
    echo "$c $(g -C "$tree" rev-parse HEAD)" >> "$picked"
  done
  head=$(python3 -I "$here/moved_commits.py" commits "$tree" "$onto" "$picked" "${tree%/*}/moved-commits") || return 1
  g -C "$tree" checkout -q --detach "$head" >&2 || return 1
  echo "$head"
}

case "$cmd" in
  fetch)
    fetch "$1"
    ;;

  check)
    branch=$1 head=$2 kind=$3
    # Its one line of output is the merge base, which a caller keeps, so anything else goes to stderr.
    case "$kind" in code|doc) ;; *) echo "::error::unknown branch kind $kind" >&2; exit 1 ;; esac
    fetched=$(fetch "$branch")
    [ "$fetched" = "$head" ] || { echo "::error::$branch is at $fetched, not $head (pushed to since this run started); re-run" >&2; exit 1; }
    merge_base=$(git merge-base HEAD "$head")
    if git diff --name-only "$merge_base" "$head" | python3 -I -c '
import sys; sys.path.insert(0, sys.argv[1]); import implement_guard as g
infrastructure = g.fallback_paths()
bad = [p for p in sys.stdin.read().split() if g.refused(p, infrastructure)
       or (sys.argv[2] == "doc" and not p.startswith(g.DOC_STAGE_PATHS))]
if bad:
    print("\n".join(bad), file=sys.stderr)
sys.exit(1 if bad else 0)' "$here" "$kind"; then :; else
      echo "::error::$branch changes paths this stage may not (above); not using it" >&2; exit 1
    fi
    echo "$merge_base"
    ;;

  switch)
    head=$1 merged="" conflicts=""
    if [ "${2:-}" = --merge ]; then
      merged=${3:-} conflicts=${4:-}
      [[ $merged =~ ^[0-9a-f]{40}$ ]] && [ -n "$conflicts" ] || { echo "::error::switch --merge needs <merged> and <conflicts>" >&2; exit 2; }
    fi
    main=$(git rev-parse HEAD)
    # What /opt/factory/merge-default merges, when CD asks a revision to bring the default branch in.
    git update-ref refs/factory/default "$main"
    git checkout -q --detach "$head"
    if [ -n "$merged" ] && git merge-base --is-ancestor "$merged" HEAD; then
      # The PR has the default branch's head already (a repeat dispatch after a resolve): nothing to merge or resolve.
      : > "$conflicts"
      merged=""
    fi
    if [ -n "$merged" ]; then
      # diff3 shows the merge base's lines in each conflict, which the resolution needs: what both sides started from.
      # No rerere: an earlier resolution on this runner is never replayed into this one.
      # As the factory: git 2.39 (the job image's) wants an identity before it merges, even with --no-commit, and the
      # workspace's own (agent_job.sh workspace) comes later.
      app_id=$(jq -r .app.user_id "$here/factory.json") app_login=$(jq -r .app.login "$here/factory.json")
      code=0
      g -c user.name="$app_login" -c user.email="$app_id+$app_login@users.noreply.github.com" \
        -c merge.conflictStyle=diff3 -c rerere.enabled=false merge --quiet --no-ff --no-commit --no-edit "$merged" \
        > /dev/null || code=$?
      # 1 is a merge with conflicts; anything else (or no MERGE_HEAD after a clean one) is a merge that didn't happen.
      if [ "$code" -gt 1 ] || ! git rev-parse -q --verify MERGE_HEAD > /dev/null; then
        echo "::error::merging $merged into $head failed" >&2; exit 2
      fi
      git diff --name-only --diff-filter=U -z > "$conflicts"
      # git can stop with no conflicted file to name (a directory one side moved while the other added to it): nothing
      # for the agent to resolve, and not a clean merge either.
      if [ "$code" = 1 ] && [ ! -s "$conflicts" ]; then
        git merge --abort
        echo "::error::the merge stopped with no conflicted file to resolve; CD merges it" >&2; exit 2
      fi
      # What the PR brings to the default branch, as merged: a protected path must be the default branch's own before the
      # install runs from this tree (git can carry the PR's edit into one the default branch moved it to). The publish
      # guard holds the merge to the same rule.
      if git diff --cached --name-only -z "$merged" | python3 -I -c '
import sys; sys.path.insert(0, sys.argv[1]); import implement_guard as g
infrastructure = g.fallback_paths()
bad = [p for p in sys.stdin.buffer.read().decode("utf-8", "surrogateescape").split("\0") if p and g.refused(p, infrastructure)]
if bad:
    print("\n".join(bad), file=sys.stderr)
sys.exit(1 if bad else 0)' "$here"; then :; else
        git merge --abort
        echo "::error::the merge brings this PR's change into a path the factory never changes (above); not resolving it" >&2
        exit 2
      fi
    fi
    cfg=(.claude CLAUDE.md CLAUDE.local.md .mcp.json .github/CODEOWNERS .github/factory/services.py .github/factory/services.json)
    git ls-files -z -- "${cfg[@]}" | xargs -0 -r git update-index --skip-worktree
    git archive "$main" -- $(git ls-tree --name-only "$main" -- "${cfg[@]}") | tar -x
    git ls-files --others --exclude-standard -- "${cfg[@]}" >> .git/info/exclude
    ;;

  test-merge)
    head=$1 onto=$2 stage=${3:-code}
    case "$stage" in code|doc) ;; *) echo "::error::unknown branch kind $stage" >&2; exit 1 ;; esac
    [[ $head =~ ^[0-9a-f]{40}$ ]] && [[ $onto =~ ^[0-9a-f]{40}$ ]] && g cat-file -e "$head^{commit}" 2> /dev/null \
      && g cat-file -e "$onto^{commit}" 2> /dev/null || { echo "::error::test-merge needs two commits this checkout has" >&2; exit 1; }
    out=$(mktemp) code=0
    g merge-tree --write-tree --name-only -z --no-messages "$head" "$onto" > "$out" || code=$?
    [ "$code" -le 1 ] || { rm -f "$out"; echo "::error::git couldn't test merging $onto into $head" >&2; exit 1; }
    if [ "$code" = 0 ]; then rm -f "$out"; echo clean; exit 0; fi
    # The first record is the tree; the rest are the conflicted files.
    tree=$(tr '\0' '\n' < "$out" | sed -n 1p)
    files=$(tr '\0' '\n' < "$out" | sed 1d); rm -f "$out"
    # Every stack profile's dependency inputs: what its install reads, and the lock files it keeps.
    deps='(^|/)(package\.json|package-lock\.json|npm-shrinkwrap\.json|pnpm-lock\.yaml|pnpm-workspace\.yaml|yarn\.lock|uv\.lock|poetry\.lock|pyproject\.toml|requirements[^/]*\.txt|pipfile|pipfile\.lock|[^/]+\.(cs|fs|vb)proj|[^/]+\.slnx?|packages\.lock\.json|directory\.packages\.props|directory\.build\.(props|targets)|nuget\.config|dotnet-tools\.json|global\.json|firebase\.json)$'
    dependency=$(printf '%s\n' "$files" | grep -iE "$deps" | sed -n 1p || true)
    # What the PR brings to the default branch, as git merges it: switch --merge's own protected-path rule, on the tree.
    protected=$(g diff --name-only -z "$onto" "$tree" | python3 -I -c '
import sys; sys.path.insert(0, sys.argv[1]); import implement_guard as g
infrastructure = g.fallback_paths()
bad = [p for p in sys.stdin.buffer.read().decode("utf-8", "surrogateescape").split("\0") if p and (
       g.refused(p, infrastructure) or (sys.argv[2] == "doc" and not p.startswith(g.DOC_STAGE_PATHS)))]
print(bad[0] if bad else "")' "$here" "$stage")
    count=$(printf '%s\n' "$files" | grep -c . || true)
    if [ -z "$files" ]; then echo manual
    elif [ -n "$dependency" ]; then echo "dependency $dependency"
    elif [ -n "$protected" ]; then echo "protected $protected"
    elif [ "$count" -gt "$MAX_CONFLICTS" ]; then echo "many $count"
    else echo conflicts; fi
    ;;

  merged-in)
    base=$1 bundle=$2 branch=$3
    case "$bundle" in /*) ;; *) bundle="$PWD/$bundle" ;; esac
    # Its one line of output is the commit, so anything else goes to stderr.
    g bundle verify -q "$bundle" >&2
    g update-ref -d refs/factory/head 2> /dev/null || true
    g fetch -q --no-tags "$bundle" HEAD:refs/factory/head >&2
    head=$(g rev-parse --verify 'refs/factory/head^{commit}')
    g update-ref -d refs/factory/head
    merged=$(python3 -I "$here/implement_guard.py" merged-in "$head" "$base")
    [ -n "$merged" ] || exit 0
    tip=$(g rev-parse HEAD) new=""
    # This job's earlier push, when it runs again after a later step failed: the run's commits, perhaps with the tip as it
    # was then merged on top. Kept as it is, whatever the default branch has done since.
    now=$(authed git ls-remote origin "refs/heads/$branch" | cut -f1)
    if [ "$now" = "$head" ]; then :
    elif [ -n "$now" ] && [ "$(g rev-parse -q --verify "$now^1")" = "$head" ] && g rev-parse -q --verify "$now^2" > /dev/null; then
      new=$now tip=$(g rev-parse "$now^2")
    elif ! g diff --quiet "$base" "$head" -- .github/workflows && ! g diff --quiet "$merged" "$tip" -- .github/workflows; then
      # GitHub takes the App's push of a workflow only as the default branch has it now, and one changed there while the
      # run worked. So the default branch's tip goes in too, on top of the run's commits.
      tree=$(g merge-tree --write-tree --no-messages "$head" "$tip") \
        || { echo "::error::a workflow changed on the default branch since this run merged it, so its tip has to go in too, and that conflicts with the run's work; ask for it again. The commits are in this run's bundle artifact." >&2; exit 3; }
      app_id=$(jq -r .app.user_id "$here/factory.json") app_login=$(jq -r .app.login "$here/factory.json")
      new=$(g -c user.name="$app_login" -c user.email="$app_id+$app_login@users.noreply.github.com" commit-tree "$tree" \
        -p "$head" -p "$tip" -m "chore: merge the default branch again, for the workflows it changed meanwhile")
    fi
    if [ -n "$new" ]; then
      work="$RUNNER_TEMP/merged-in"
      rm -rf "$work"
      g worktree add -q --detach --no-checkout "$work" "$new" >&2
      g -C "$work" bundle create -q "$bundle" HEAD "^$base"
      g worktree remove --force "$work"
      merged=$tip
    fi
    echo "$merged"
    ;;

  push)
    branch=$1 base=$2
    remote="https://x-access-token:${GH_TOKEN}@github.com/${GH_REPO}.git"
    head=$(cat "$RUNNER_TEMP/out/head")
    now=$(git ls-remote "$remote" "refs/heads/$branch" | cut -f1)
    if [ "$now" = "$head" ]; then echo "$branch is already at $head"; exit 0; fi
    [ "$now" = "$base" ] || { echo "::error::$branch moved since this run started ($base -> $now); not pushing"; exit 1; }
    git -c core.hooksPath=/dev/null push --quiet "$remote" "$head:refs/heads/$branch"
    ;;

  onto)
    branch=$1 base=$2 default=$3 bundle=$4
    case "$bundle" in /*) ;; *) bundle="$PWD/$bundle" ;; esac
    # Its one line of output is the base, which the caller checks the commits on, so anything else goes to stderr.
    head=$(cat "$RUNNER_TEMP/out/head")
    work="$RUNNER_TEMP/onto"
    now=$(authed git ls-remote origin "refs/heads/$branch" | cut -f1)
    if [ -z "$now" ]; then
      # The tip alone (the checkout is one commit deep): replaying needs only its tree.
      onto=$(fetch "$default" 1)
      # Only a workflow change needs the move: any other change on the default branch is the PR's to merge, as
      # it always was, so a file both changed (the changelog, the catalog) never costs the run.
      if [ "$onto" = "$base" ] || g diff --quiet "$base" "$onto" -- .github/workflows; then echo "$base"; exit 0; fi
    elif [ "$now" = "$head" ]; then
      echo "$base"; exit 0
    else
      # This run's earlier push sits on the commit just below its own commits; anything else is another run's.
      n=$(g rev-list --count "$base..$head")
      fetch "$branch" $((n + 1)) > /dev/null
      onto=$(g rev-parse -q --verify "$now~$n^{commit}") || { echo "$base"; exit 0; }
    fi
    rm -rf "$work"
    mkdir -p "$work"
    g worktree add -q --detach "$work/tree" "$onto" >&2
    if replayed=$(replay "$work/tree" "$base" "$head"); then :; else replayed=""; fi
    if [ -n "$replayed" ] && { [ -z "$now" ] || [ "$replayed" = "$now" ]; }; then
      g -C "$work/tree" bundle create -q "$bundle" "$onto..HEAD"
    fi
    g worktree remove --force "$work/tree"
    if [ -z "$replayed" ] && [ -z "$now" ]; then
      echo "::error::the default branch changed what this run touched since it started (a workflow changed there too, so the commits had to move onto it, and they don't replay onto $onto); re-run. The commits are in this run's bundle artifact." >&2
      exit 3
    fi
    if [ -n "$now" ] && [ "$replayed" != "$now" ]; then echo "$base"; exit 0; fi
    g checkout -q --detach "$onto"
    g update-ref -d refs/factory/head 2> /dev/null || true
    rm -rf "$RUNNER_TEMP/out"
    # The PR's description and comments come from the result: it names the published commits too.
    if [ -f "$RUNNER_TEMP/result.json" ]; then python3 -I "$here/moved_commits.py" result "$work/moved-commits" "$RUNNER_TEMP/result.json" >&2; fi
    echo "$onto"
    ;;

  create)
    branch=$1
    remote="https://x-access-token:${GH_TOKEN}@github.com/${GH_REPO}.git"
    head=$(cat "$RUNNER_TEMP/out/head")
    now=$(git ls-remote "$remote" "refs/heads/$branch" | cut -f1)
    if [ -n "$now" ] && [ "$now" != "$head" ]; then
      echo "::error::$branch already exists (an open factory PR?); close it and delete the branch, then re-run" >&2; exit 1
    fi
    # pushed=yes only when this call made the branch: the writer deletes no other when its PR can't be opened.
    if [ -n "$now" ]; then echo "pushed=no"; exit 0; fi
    git -c core.hooksPath=/dev/null push --quiet "$remote" "$head:refs/heads/$branch"
    echo "pushed=yes"
    ;;

  keep-both)
    # git's diff3 merge leaves each place both sides changed whole, as one hunk, and its base part is empty where both
    # only added lines there. Its markers are 40 characters long, and a file with a line that starts like one is a
    # conflict, so no line is misread as one. With next-id (the catalog's), a hunk that is the Next ID line alone on
    # all three sides, in any form the plan stage's claim reads, takes the side with the higher ID, its line as it is
    # (the default branch's on a tie): each plan's ID is reserved before its agent starts, the highest of the catalog's
    # Next ID, its rows and every earlier reservation plus one, so two plans never share one, and once both are in
    # the catalog the next free ID is past the higher.
    python3 -I -c '
import re, subprocess, sys
first, base, main, replayed, *mode = sys.argv[1:]
if mode not in ([], ["next-id"]):
    sys.exit("usage: keep-both <first> <base> <main> <replayed> [next-id]")
# The claim step regex, on a whole line: only markup before and after the ID.
NEXT_ID = re.compile(rb"[\s>*_-]*next id[*_]*:[*_\s]*d([0-9]+)[*_\s]*", re.I)

def next_id(part):
    """The ID a hunk part holds when it is a Next ID line alone, else None."""
    found = len(part) == 1 and NEXT_ID.fullmatch(part[0])
    return int(found.group(1)) if found else None

size = 40
marks = tuple(c * size for c in (b"<", b"|", b"=", b">"))
for path in (base, main, replayed):
    with open(path, "rb") as f:
        if any(line.startswith(marks) for line in f):
            sys.exit(1)
merged = subprocess.run(["git", "merge-file", "-p", "-q", "--diff3", f"--marker-size={size}", main, base, replayed],
                        capture_output=True)
if merged.returncode > 127:
    sys.exit(1)
out, hunk = [], None
for line in merged.stdout.splitlines(keepends=True):
    if line.startswith(marks[0]):
        hunk, side = {"main": [], "base": [], "replayed": []}, "main"
    elif hunk is None:
        out.append(line)
    elif line.startswith(marks[1]):
        side = "base"
    elif line.startswith(marks[2]):
        side = "replayed"
    elif line.startswith(marks[3]):
        ids = {side: next_id(part) for side, part in hunk.items()}
        if not hunk["base"]:
            out += hunk[first] + hunk["replayed" if first == "main" else "main"]
        elif mode and None not in ids.values():
            out += hunk["replayed" if ids["replayed"] > ids["main"] else "main"]
        else:
            sys.exit(1)
        hunk = None
    else:
        hunk[side].append(line)
with open(main, "wb") as f:
    f.write(b"".join(out))' "$@"
    ;;

  *)
    echo "usage: factory_branch.sh fetch|check|switch|push|onto|create|keep-both ..." >&2
    exit 2
    ;;
esac
