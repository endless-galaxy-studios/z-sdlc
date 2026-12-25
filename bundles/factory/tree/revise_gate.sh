#!/usr/bin/env bash
# The revise stages' gate (F15/F16): is this an open factory PR, and did CD ask for the revision? Its revision
# limit never refuses one (CD, 2026-12-13): every revision is CD's request, so one past the limit runs, and the
# report marks the PR factory:escalated. Run by the gate job of factory-revise.yml (code) and
# factory-revise-doc.yml (doc), on a GitHub-hosted runner, from the default branch. factory-gate-stop.yml runs
# it as `stopped`: a code PR whose last revision stopped before a production gate, for that revision's gate
# stop, with no requester, no revision counted and nothing written.
# resolve (process/factory.md § Resolving conflicts): a code, spec or plan PR to merge the default branch into, with no
# requester (the dispatch is the request) and no revision counted. It holds, with a notice on the PR (one per PR head and reason,
# carrying a factory-resolve marker), an execution PR with a production gate still to pass, a halted issue, and a PR
# with another revise run queued or running. `resolve --check` (the conflict sweep's) says the hold and posts nothing.
# ci (process/factory.md D1, a finished code PR handed over ready): a CI fix of a code PR, which factory-ci.yml dispatches
# when CI failed on a head the factory finished clean, with no requester (the dispatch is the request) and no revision
# counted: held as a resolve is (a production gate to pass, a halted issue, a head the factory carries on from, another
# revise run), with one line on the PR, and nothing when the PR moved since CI failed (CI_HEAD, the head it failed on).
# Usage: revise_gate.sh <code|doc|stopped|resolve|ci> [--check]
# Environment: PR, REQUESTER, REVISION_LIMIT, RUN_URL, GH_REPO, CLAIM (the reply handler's claim, when it started
# this); GH_TOKEN (the job's read-only token)
# and APP_TOKEN (the App's issues token: the requester notice and the revise label). stopped
# needs only PR, GH_REPO and GH_TOKEN.
# Writes proceed=true and the PR's facts to $GITHUB_OUTPUT when the revision may run (for a code PR, the
# plan it executes and that plan's next gate, if any; the requests it answers, as kind:id words, and the ledger's
# cutoff); proceed=false otherwise, quietly when nothing is left to revise. Exits 1 when the PR isn't
# one this stage revises. stopped writes the issue, plan, next gate and the commit the revision pushed (head),
# or exits 1.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
# The factory App's bot user (factory.json, beside this script).
app_id=$(jq -r .app.user_id "$here/factory.json")
[[ $app_id =~ ^[0-9]+$ ]] || { echo "::error::factory.json has no app.user_id"; exit 1; }
kind=${1:-}
case "$kind" in
  code|stopped) pattern='^factory/([0-9]+)-impl$'; what="factory code PR" ;;
  resolve) pattern='^factory/([0-9]+)-(impl|spec|plan)$'; what="factory code, spec or plan PR" ;;
  ci) pattern='^factory/([0-9]+)-impl$'; what="factory code PR" ;;
  doc) pattern='^factory/([0-9]+)-(spec|plan)$'; what="factory spec or plan PR" ;;
  *) echo "usage: revise_gate.sh code|doc|stopped|resolve|ci [--check]" >&2; exit 2 ;;
esac
check=no
if [ "${2:-}" = --check ]; then
  [ "$kind" = resolve ] || { echo "usage: only resolve takes --check" >&2; exit 2; }
  check=yes
fi

# Whether <sha>, the PR's head, is where implement's continue_pr carries the PR on from: the newest unfinished-work
# record's head, or the last finished gate's (an execution PR's). Exit 0 yes, 1 no, 3 when the gate results couldn't be
# read (whether the next segment starts there isn't known). A comment read that fails fails the gate.
checkpoint() {
  local sha=$1 record done_head
  gh api "repos/$GH_REPO/issues/$issue/comments" --paginate --jq '.[]' > "$RUNNER_TEMP/issue-comments.ndjson" \
    || { echo "::error::issue #$issue's comments couldn't be read"; exit 1; }
  # Called where a failure doesn't stop the script (set -e is off in a condition): each read fails it by hand.
  record=$(python3 -I "$here/unfinished.py" find "$app_id" "$PR" < "$RUNNER_TEMP/issue-comments.ndjson" | jq -r '.head // ""') \
    || { echo "::error::issue #$issue's unfinished-work records couldn't be read"; exit 1; }
  [ "$record" != "$sha" ] || return 0
  if [ -n "$plan" ] && [ -f "$here/production/ops.json" ]; then
    if python3 -I "$here/gates.py" results --repo "$GH_REPO" --app-id "$app_id" --factory-dir "$here" --pr-json "$pr" \
         --comments "$RUNNER_TEMP/comments.ndjson" --out "$RUNNER_TEMP/gates.json" > /dev/null 2>&1; then
      done_head=$(jq -r '[.gates[] | select(.status == "done")] | last | .head // ""' "$RUNNER_TEMP/gates.json") || return 3
      [ "$done_head" != "$sha" ] || return 0
    else
      return 3
    fi
  fi
  return 1
}

# REST issue endpoints: the App token is issues-only, and gh pr uses GraphQL, which needs more.
say() { GH_TOKEN="$APP_TOKEN" gh api "repos/$GH_REPO/issues/$PR/comments" -f body="$1 <sub>factory revise · [run]($RUN_URL)</sub>" > /dev/null; }
unlabel() { GH_TOKEN="$APP_TOKEN" gh api -X DELETE "repos/$GH_REPO/issues/$PR/labels/factory:revise" > /dev/null 2>&1 || true; }
echo "proceed=false" >> "$GITHUB_OUTPUT"
pr="$RUNNER_TEMP/pr.json"
gh api "repos/$GH_REPO/pulls/$PR" > "$pr"
head=$(jq -r .head.ref "$pr")
if [[ ! $head =~ $pattern ]] || [ "$(jq -r .state "$pr")" != open ] \
   || [ "$(jq -r .head.repo.full_name "$pr")" != "$GH_REPO" ] || [ "$(jq -r .user.id "$pr")" != "$app_id" ]; then
  echo "::error::PR #$PR isn't an open $what"; exit 1
fi
issue=${BASH_REMATCH[1]}
stage=${BASH_REMATCH[2]:-code}
# A resolve's code PR is a code stage's like any other.
if [ "$stage" = impl ]; then stage=code; fi
# Only CD's review or label starts a revision (R3): people.py's check, whoever the repository lets push. A failed
# check fails the gate rather than read as a no. stopped, resolve and ci have no requester: dispatching
# factory-gate-stop.yml, a resolve or a CI fix takes write access.
if [ "$kind" != stopped ] && [ "$kind" != resolve ] && [ "$kind" != ci ]; then
  code=0
  python3 -I "$here/people.py" is-cd --login "$REQUESTER" || code=$?
  case $code in
    0) ;;
    1) unlabel; say "Not revised: only CD's review or \`factory:revise\` starts a revision."; exit 0 ;;
    *) echo "::error::whether @$REQUESTER is CD isn't known (people.py)"; exit 1 ;;
  esac
  # What this revision answers, by reply ID (R4; reply_state.py requests): the claim's replies when the reply handler
  # started it, else CD's replies on the PR that no revision answered and no revise claim took (one the handler only
  # answered counts: CD asked for this revision). None left (CD's factory:revise after the handler already revised
  # for the same comment) ends here: no failure, one line on the PR, and the halt stays, since nothing started. The
  # cutoff, capped a second before now, goes on the revision's marker, so a reply posted while it works stays pending.
  python3 -I "$here/reply_state.py" requests "$PR" ${CLAIM:+--claim "$CLAIM"} --cap now > "$RUNNER_TEMP/requests.json"
  requests=$(jq -r '[.ids | to_entries[] | .key as $k | .value[] | "\($k):\(.)"] | join(",")' "$RUNNER_TEMP/requests.json")
  if [ -z "$requests" ]; then
    unlabel
    say "Nothing to revise: a revision already answered every request on this PR. Comment what to change, then add \`factory:revise\` again."
    echo "Nothing new to revise on PR #$PR: every request was answered by an earlier revision or claim." >> "$GITHUB_STEP_SUMMARY"
    exit 0
  fi
  if [ -n "${CLAIM:-}" ]; then
    # CD's reply asked for it (the reply handler's claim): a halt set since holds it, since an older reply never
    # lifts a newer halt. Lifting the halt re-runs it.
    code=0
    label=$(python3 -I "$here/halt.py" halted "$issue") || code=$?
    case $code in
      0) workflow=factory-revise.yml; [ "$kind" = doc ] && workflow=factory-revise-doc.yml
         GH_TOKEN="$APP_TOKEN" python3 -I "$here/halt.py" hold "$issue" "$workflow" "$PR" "$GITHUB_RUN_ID" \
           || { echo "::error::couldn't hold the revision under the halt on #$issue (halt.py)"; exit 1; }
         echo "Held: #$issue is under $label." >> "$GITHUB_STEP_SUMMARY"
         exit 0 ;;
      1) ;;
      *) echo "::error::whether #$issue is halted isn't known (halt.py)"; exit 1 ;;
    esac
  else
    # CD asking for a revision (a review, factory:revise) is CD starting something: it lifts a halt on the issue, and
    # drops what it held.
    GH_TOKEN="$APP_TOKEN" python3 -I "$here/halt.py" drop "$issue" "you asked for a revision of #$PR" > /dev/null \
      || { echo "::error::couldn't lift the halt on #$issue (halt.py)"; exit 1; }
  fi
fi

# The PR's conversation, read once: an execution PR's gate tracker and last revision, and every PR's earlier
# revisions.
gh api "repos/$GH_REPO/issues/$PR/comments" --paginate --jq '.[]' > "$RUNNER_TEMP/comments.ndjson"
# ASCII only, for gates.py (the broker's copy splits its input with splitlines()): json_lines.py.
python3 -I "$here/json_lines.py" ascii "$RUNNER_TEMP/comments.ndjson"

plan="" next_gate=""
if [ "$stage" != code ]; then
  # The PR's document, and the planning skill that wrote it.
  # Doubled backslashes: the pattern lands inside a jq string literal.
  if [ "$stage" = spec ]; then docpattern='^docs/current_work/specs/d[0-9]+[a-z]?_[a-z0-9_]+_spec\\.md$'
  else docpattern='^docs/current_work/(sdlc-lite|planning)/d[0-9]+[a-z]?_[a-z0-9_]+_plan\\.md$'; fi
  docs=$(gh api "repos/$GH_REPO/pulls/$PR/files" --paginate --jq ".[] | select(.status != \"removed\") | .filename | select(test(\"$docpattern\"))")
  [ "$(grep -c . <<< "$docs")" = 1 ] || { echo "::error::PR #$PR doesn't add or change exactly one $stage document"; exit 1; }
  case "$docs" in
    docs/current_work/sdlc-lite/*) skill=sdlc-lite-plan ;;
    *) skill=sdlc-plan ;;
  esac
  deliverable=$(basename "$docs" | sed -E 's/^d([0-9]+[a-z]?)_.*/D\1/')
else
  # An execution PR's plan, which a revision may stop at a production gate of: the one its gate tracker
  # names, or else the sibling of the one result doc the PR adds, if that plan is on the default branch and
  # is for the issue's own deliverable (the ID the plan stage reserved on the issue, as the App). Empty for
  # a direct fix.
  # The tracker is read here, not by gates.py plan-path: its "no tracker" and a read that failed exit alike, and
  # gates.py is the production broker's installed copy (its bytes are in the gate request's digest), so it changes
  # only with a broker refresh. The broker's tracker (gates.tracker_of: the App's first that parses): exit 0 with its
  # plan, 4 when it names none. With none, 3, unless a comment of the App's is named a tracker that doesn't parse
  # (however it's spaced or its payload written): 4. Anything else is a read that failed.
  code=0
  plan=$(python3 -I - "$here" "$RUNNER_TEMP/comments.ndjson" "$app_id" <<'PY'
import re, sys
sys.path.insert(0, sys.argv[1])
import gates  # noqa: E402
import json_lines  # noqa: E402
comments, app_id = json_lines.read(sys.argv[2]), int(sys.argv[3])
tracker = gates.tracker_of(comments, app_id)
if tracker is not None:
    plan = tracker.get("plan", "")
    if isinstance(plan, str) and gates.PLAN_PATH.fullmatch(plan):
        print(plan)
        sys.exit(0)
    sys.exit(4)
named = re.compile(r"\A\s*<!--\s*" + re.escape(gates.TRACKER) + r"\b")
sys.exit(4 if any((c.get("user") or {}).get("type") == "Bot" and (c.get("user") or {}).get("id") == app_id
                  and named.match(c.get("body") or "") for c in comments) else 3)
PY
) || code=$?
  case $code in
    # An execution PR (its gate tracker names its plan): a resolve that can't read the plan or its gates doesn't
    # know whether a gate is still to pass.
    0) execution=yes ;;
    # No gate tracker: a direct fix, or an execution whose result doc names its plan (below).
    3) plan="" ;;
    # A tracker that names no plan or doesn't parse, or comments that couldn't be read: an execution whose gates
    # aren't known, held as an unreadable plan is (a resolve waits, a revision merges nothing first), never read as
    # no tracker. The result doc the PR adds may still name the plan (below), whose next gate a revision stops at.
    *) echo "::warning::PR #$PR's gate tracker couldn't be read"
       plan="" execution=yes tracker_read=failed ;;
  esac
  if [ -z "$plan" ]; then
    results=$(gh api "repos/$GH_REPO/pulls/$PR/files" --paginate \
              --jq '.[] | select(.status == "added") | .filename | select(test("^docs/current_work/(sdlc-lite|results)/d[0-9]+[a-z]?_[a-z0-9_]+_result\\.md$"))')
    if [ "$(grep -c . <<< "$results")" = 1 ]; then
      plan=$(sed -E -e 's#^docs/current_work/results/#docs/current_work/planning/#' -e 's/_result\.md$/_plan.md/' <<< "$results")
      # An execution PR: a resolve that can't read its plan or its gates doesn't know whether a gate is still to pass.
      execution=yes
      # The reservation as the plan stage reads it: the latest by the App or, before 2026-10-09, github-actions.
      reserved=$(gh api "repos/$GH_REPO/issues/$issue/comments" --paginate \
                 --jq '.[] | select(.user.type == "Bot" and (.user.id == '"$app_id"' or .user.login == "github-actions[bot]")) | .body | capture("\\A<!-- factory-id: (?<id>D[0-9]+[a-z]?) -->")? | .id' | tail -1)
      ours=$(basename "$plan" | sed -E 's/^d([0-9]+[a-z]?)_.*/D\1/')
      if [ "$ours" != "$reserved" ]; then
        echo "::warning::$results is for $ours, but issue #$issue reserved ${reserved:-no ID}: no production gate for this revision"
        plan="" gate_state=unknown
      fi
    fi
    if [ "${tracker_read:-}" = failed ]; then gate_state=unknown; fi
  fi
  # The plan as it is on the default branch, and its next gate this PR hasn't passed (by the broker's results):
  # the one gate a revision may stop before. Empty when the plan has none left, and in a project with no
  # production tier (no operations catalog), where no gate can run. gate_asked: execution is stopped at that gate
  # already (the tracker says so, whatever became of the request for it), so the work before it was done, and a revision
  # that moves the PR leaves what was asked behind.
  next_gate="" gate_asked=""
  if [ -n "$plan" ]; then
    if ! gh api "repos/$GH_REPO/contents/$plan" -H "Accept: application/vnd.github.raw" > "$RUNNER_TEMP/plan.md" 2> /dev/null; then
      plan="" gate_state=unknown
    elif [ -f "$here/production/ops.json" ]; then
      next_gate=$(python3 -I - "$here" "$RUNNER_TEMP/plan.md" "$RUNNER_TEMP/comments.ndjson" "$app_id" "$PR" <<'PY'
import pathlib, sys
sys.path.insert(0, sys.argv[1])
import gates  # noqa: E402
import json_lines  # noqa: E402
factory, plan, comments, app_id, pr = sys.argv[1:]
state = gates.pr_state(json_lines.read(comments), int(app_id), int(pr))
try:
    gate = next((g["id"] for g in gates.parse_gates(pathlib.Path(plan).read_text())
                 if gates.gate_status(state, g["id"])[0] != "done"), "")
    print(gate + (" asked" if gate and (state["tracker"] or {}).get("stopped_at") == gate else ""))
except gates.Invalid:
    sys.exit(3)
PY
) || { echo "::warning::couldn't read the gates of $plan: no production gate for this revision"; next_gate=""; gate_state=unknown; }
      case $next_gate in *" asked") gate_asked=yes next_gate=${next_gate% asked} ;; esac
    fi
  fi
fi

if [ "$kind" = stopped ]; then
  # What the revision's stop-at-gate job was given, from what its run left on GitHub: the App's last revision
  # comment says it stopped before this plan's next gate (a line that starts so is the guard's own: the agent's
  # text there is one escaped line after a fixed prefix), and the branch's last push, by GitHub's record of it,
  # is the App's push of the PR's head, from before that comment.
  [ -n "$next_gate" ] || { echo "::error::PR #$PR has no production gate left for a revision to stop before"; exit 1; }
  # A gate ID and nothing else: it goes into later steps' JSON and comments.
  [[ $next_gate =~ ^G[1-9][0-9]?$ ]] || { echo "::error::PR #$PR's next gate isn't a gate ID: ${next_gate:0:20}"; exit 1; }
  last=$(jq -sc --argjson app "$app_id" \
         '[.[] | select(.user.type == "Bot" and .user.id == $app and (.body | test("\\A<!-- factory-revise: [0-9]+ -->")))] | last' \
         "$RUNNER_TEMP/comments.ndjson")
  if ! jq -e --arg line "**Stopped before production gate $next_gate.**" '.body // "" | split("\n") | any(startswith($line))' <<< "$last" > /dev/null; then
    echo "::error::PR #$PR's last revision didn't stop before $next_gate"; exit 1
  fi
  sha=$(jq -r .head.sha "$pr")
  push=$(gh api "repos/$GH_REPO/activity?ref=refs/heads/$head&direction=desc&per_page=1" --jq '.[0]')
  if ! jq -e --argjson app "$app_id" --arg sha "$sha" --arg at "$(jq -r .created_at <<< "$last")" \
       '.activity_type == "push" and .actor.id == $app and .after == $sha
        and (.timestamp | fromdateiso8601) <= ($at | fromdateiso8601)' <<< "${push:-null}" > /dev/null; then
    echo "::error::PR #$PR's head isn't the commit its last revision pushed: the branch moved after it"; exit 1
  fi
  { echo "issue=$issue"; echo "plan=$plan"; echo "next_gate=$next_gate"; echo "head=$sha"; echo "proceed=true"; } >> "$GITHUB_OUTPUT"
  echo "PR #$PR's last revision stopped before $next_gate at ${sha:0:12} (issue #$issue, executing $plan)" >> "$GITHUB_STEP_SUMMARY"
  exit 0
fi

if [ "$kind" = resolve ] || [ "$kind" = ci ]; then
  # A resolve runs in its PR's revise workflow (RESOLVE_KIND, the workflow's: code or doc), whose agent and publish
  # guard are that kind's. The sweep's --check reads any.
  if [ "$kind" = resolve ] && [ "$check" != yes ]; then
    want=code flow=factory-revise.yml
    if [ "$stage" != code ]; then want=doc flow=factory-revise-doc.yml; fi
    [ "${RESOLVE_KIND:-}" = "$want" ] \
      || { echo "::error::PR #$PR is a $stage PR, which $flow resolves, not this workflow (${RESOLVE_KIND:-none})"; exit 1; }
  fi
  sha=$(jq -r .head.sha "$pr")
  # A CI fix is of the head CI failed on: a push since (a revision, CD's own) gets CI's own run, and its own decision.
  if [ "$kind" = ci ] && [ "$sha" != "${CI_HEAD:-}" ]; then
    echo "PR #$PR moved since CI failed on ${CI_HEAD:0:12}: no CI fix" >> "$GITHUB_STEP_SUMMARY"
    exit 0
  fi
  # The default branch's head now, which the notice names; the run merges the default branch as it is when it starts.
  merged=$(git rev-parse HEAD)
  why=""
  # Only a PR into the default branch: merging it into one retargeted elsewhere would push unrelated work into it.
  [ "$(jq -r .base.ref "$pr")" = "${DEFAULT_BRANCH:-}" ] \
    || { echo "::error::PR #$PR isn't into the default branch (${DEFAULT_BRANCH:-unset}); not resolving it"; exit 1; }
  # An execution with a production gate to pass: a push mid-plan breaks "continue only from the code the last gate ran
  # on", and a resolve doesn't ask CD for a gate. After the last gate, or by a revision CD asks for (which stops
  # before the gate, D4 rule 17). An execution whose plan or gates couldn't be read is held the same way: whether a
  # gate is left isn't known.
  if [ -n "$next_gate" ] || { [ "${execution:-}" = yes ] && [ "${gate_state:-}" = unknown ]; }; then why=gate; fi
  # A halted issue: a resolve is one of the factory's own continuations. A failed read fails the gate.
  if [ -z "$why" ]; then
    code=0
    python3 -I "$here/halt.py" halted "$issue" > /dev/null || code=$?
    case $code in 0) why=halt ;; 1) ;; *) echo "::error::whether #$issue is halted isn't known"; exit 1 ;; esac
  fi
  # A continuation's checkpoint: implement's continue_pr carries the PR on only from the newest unfinished record's head
  # or the last finished gate's, so a resolve's push there would strand it. Held until that run has moved the head.
  if [ -z "$why" ]; then
    code=0
    checkpoint "$sha" || code=$?
    case $code in 0) why=continuation ;; 1) ;; *) why=gate ;; esac
  fi
  # Another run of this PR's revise workflow, queued or running: dispatching one more could displace a revision CD asked
  # for (GitHub cancels a pending run when another joins its concurrency group). A spec or plan PR's is revise-doc.
  if [ -z "$why" ]; then
    flow=factory-revise
    if [ "$stage" != code ]; then flow=factory-revise-doc; fi
    # The run whose last job asked for this sweep (FINISHED_RUN) has done its work, and holds nothing.
    finished=${FINISHED_RUN:-0}
    [[ $finished =~ ^[0-9]+$ ]] || { echo "::error::FINISHED_RUN isn't a run's ID"; exit 1; }
    for status in queued in_progress waiting pending requested; do
      # A failed read fails the gate: whether one is running isn't known.
      titles=$(gh api "repos/$GH_REPO/actions/workflows/$flow.yml/runs?status=$status&per_page=100" \
               --jq ".workflow_runs[] | select(.id != ${GITHUB_RUN_ID:-0} and .id != ${finished:-0}) | .display_title") \
        || { echo "::error::the PR's revise runs couldn't be read"; exit 1; }
      if grep -qE "^$flow: PR #$PR( |$)" <<< "$titles"; then why=busy; break; fi
    done
  fi
  if [ "$check" = yes ]; then
    # The hold's word, and for a gate the gate's ID when it's known: the sweep's notice names it.
    if [ "$why" = gate ] && [ -n "$next_gate" ]; then echo "gate $next_gate"; else echo "${why:-none}"; fi
    exit 0
  fi
  if [ -n "$why" ] && [ "$kind" = ci ]; then
    # Nothing waits in silence: the hold in a line on the PR. CI's next run, or CD, starts it again.
    case $why in
      gate) words="a production gate is still to pass on this PR, and a CI fix doesn't push past one" ;;
      halt) words="the issue is halted" ;;
      continuation) words="the factory carries this PR on from its head, and a push now would strand that" ;;
      *) words="another revision of this PR is queued or running" ;;
    esac
    # Its first line undoes the "fixing it" the factory posted for this head (ci_result.py acted): CI red here again is
    # acted on again.
    say "<!-- factory-ci: {\"v\":1,\"head\":\"$sha\",\"action\":\"held\",\"run\":$GITHUB_RUN_ID} -->

**The CI fix is held:** $words. The PR stays a draft; CI's next run on it, or your review, decides what's next."
    echo "Held the CI fix of PR #$PR ($why) at ${sha:0:12}" >> "$GITHUB_STEP_SUMMARY"
    exit 0
  fi
  if [ -n "$why" ]; then
    # One held notice per PR head and reason (resolve_notice.py held reads the App's markers on the PR first).
    GH_TOKEN="$APP_TOKEN" python3 -I "$here/resolve_notice.py" held "$PR" "$sha" "$merged" "$why" ${next_gate:+"$next_gate"}
    echo "Held PR #$PR ($why) at ${sha:0:12}" >> "$GITHUB_STEP_SUMMARY"
    exit 0
  fi
  {
    echo "issue=$issue"; echo "branch=$head"; echo "base=$sha"; echo "revision="; echo "requests="; echo "cutoff="
    if [ "$stage" != code ]; then
      echo "stage=$stage"; echo "document=$docs"; echo "deliverable=$deliverable"; echo "skill=$skill"
    else
      echo "plan=$plan"; echo "next_gate=$next_gate"
    fi
    if [ "$kind" = ci ]; then echo "merge_first=no"; fi
    echo "proceed=true"
  } >> "$GITHUB_OUTPUT"
  if [ "$kind" = ci ]; then
    echo "CI fix of PR #$PR at ${sha:0:12} (issue #$issue)" >> "$GITHUB_STEP_SUMMARY"
  else
    echo "Resolve PR #$PR at ${sha:0:12} (issue #$issue): merging the default branch in" >> "$GITHUB_STEP_SUMMARY"
  fi
  exit 0
fi

# A revision merges the default branch first when they conflict (process/factory.md § Resolving
# conflicts): not one into another branch, where the default branch's commits don't belong, and not at a head the
# factory carries on from (or may: the gate results unread), where a merge would strand the next segment.
merge_first=""
if [ "$kind" = code ] || [ "$kind" = doc ]; then
  merge_first=yes
  if [ "$(jq -r .base.ref "$pr")" != "${DEFAULT_BRANCH:-}" ]; then merge_first=no
  # An execution whose plan or gates couldn't be read: whether its head is a finished gate's isn't known.
  elif [ "${execution:-}" = yes ] && [ "${gate_state:-}" = unknown ]; then merge_first=continuation
  else
    code=0
    checkpoint "$(jq -r .head.sha "$pr")" || code=$?
    if [ "$code" != 1 ]; then merge_first=continuation; fi
  fi
fi

# Earlier revisions: the App's factory-revise markers on the PR (matched by the App's user ID).
done_=$(jq -s --argjson app "$app_id" \
        '[.[] | select(.user.type == "Bot" and .user.id == $app and (.body | test("\\A<!-- factory-revise: [0-9]+ -->")))] | length' \
        "$RUNNER_TEMP/comments.ndjson")
revision=$((done_ + 1))
# "Revision 2 of 3", or past it: "revision 4, past the usual 3".
if [ "$revision" -gt "$REVISION_LIMIT" ]; then count="Revision $revision, past the usual $REVISION_LIMIT,"; else count="Revision $revision of $REVISION_LIMIT"; fi
{
  echo "issue=$issue"; echo "branch=$head"; echo "base=$(jq -r .head.sha "$pr")"; echo "revision=$revision"
  echo "requests=$requests"; echo "cutoff=$(jq -r .cutoff "$RUNNER_TEMP/requests.json")"
  if [ "$kind" = doc ]; then
    echo "stage=$stage"; echo "document=$docs"; echo "deliverable=$deliverable"; echo "skill=$skill"
    echo "merge_first=$merge_first"
  else
    echo "plan=$plan"; echo "next_gate=$next_gate"; echo "merge_first=$merge_first"
    if [ -n "$gate_asked" ]; then echo "gate_asked=yes"; fi
    # An execution whose plan or gates couldn't be read: whether a gate is left isn't known (a carry-on's finish).
    if [ "${execution:-}" = yes ] && [ "${gate_state:-}" = unknown ]; then echo "gates_unknown=yes"; fi
  fi
  echo "proceed=true"
} >> "$GITHUB_OUTPUT"
if [ "$kind" = code ]; then
  echo "$count for PR #$PR (issue #$issue${plan:+, executing $plan}${next_gate:+, next gate $next_gate})" >> "$GITHUB_STEP_SUMMARY"
else
  echo "$count for $stage PR #$PR (issue #$issue, $docs, /$skill)" >> "$GITHUB_STEP_SUMMARY"
fi
