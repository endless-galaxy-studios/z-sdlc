#!/usr/bin/env bash
# What the writer jobs do around posting an agent's result as the factory App: factory-implement.yml's
# and factory-plan.yml's writer jobs and factory-triage.yml's apply job, on a GitHub-hosted runner, from
# the default branch. The text filters are in report.jq.
# Usage: report.sh <command> [args]
#
#   check <stage> <result.json> <fields>
#                  refuse to post (exit 1) when any string in <fields>, a jq expression giving what the
#                  job posts (for example '[.reason, .questions[]]'; objects are searched at any depth),
#                  holds a credential-like string, or when jq can't evaluate it
#   labels <new> [fable|none]
#                  make <new> (a factory:* state label, or empty for none) the issue's only state label;
#                  the properties (below) stay. fable adds factory:advisor, none removes it.
#   pr-labels      the issue's own code PR is open, so its state is the PR's: drop a start's in-flight label and a
#                  wait it moved past, as a start that found it open starts nothing. The PR's own state
#                  (factory:review-capped, factory:gate) stays, and so does a question (factory:needs-input): a
#                  continued execution's question on the PR still waits for CD's answer.
#   properties     print the property labels, one a line: the labels that aren't states, which every state
#                  change keeps (split_parts.py reads them here)
#   said <n> <file>
#                  exit 0 when the App already posted <file> on issue or PR <n>: a comment of its whose body is
#                  the file's (line endings and trailing space aside). A re-run of a writer job keeps its run's ID,
#                  which the comment's footer links, so an earlier attempt's comment is this one, and the job goes
#                  on without posting it again: `report.sh said "$n" comment.md || gh issue comment "$n" -F
#                  comment.md`. Not said, or the comments can't be read: exit non-zero, and the caller posts.
#                  Another of the run's comments (a failure report, a reservation) is another body, and a re-run
#                  of the agent that says something else is news: both post.
# Environment: ISSUE_NUMBER; GH_TOKEN and GH_REPO for labels, and for said (a token that reads the item's
# comments: the one that posts).
# Tested in CI by tests/test_report.py.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
# The one list of property labels: not states, so every state change keeps them.
PROPERTIES=(factory:advisor factory:follow-up factory:go factory:needs-repro factory:pause factory:stop factory:working)
# Triage's advisor decision, into the label change under way (add, old): fable adds factory:advisor, none takes it off,
# and no decision leaves it.
follow_advisor() {
  case "$1" in
    "") ;;
    fable) add="${add:+$add,}factory:advisor" ;;
    none)
      # On its own line, so labels that can't be read fail the change, never leave the label on unsaid.
      has=$(gh issue view "$ISSUE_NUMBER" --json labels -q '[.labels[].name] | index("factory:advisor") != null')
      if [ "$has" = true ]; then old="${old:+$old,}factory:advisor"; fi ;;
    *) echo "::error::unknown advisor $1"; exit 1 ;;
  esac
}
cmd=${1:-}
if [ $# -gt 0 ]; then shift; fi

case "$cmd" in
  check)
    stage=$1 result=$2 fields=$3
    # Every string in the fields, at any depth (a question is an object), and a jq error refuses: before, an object
    # made `test` fail, which read as "nothing found".
    found=$(jq -L "$here" "include \"report\"; [$fields | .. | strings] | any(credential_like)" "$result") \
      || { echo "::error::$stage output couldn't be checked ($fields); not posting"; exit 1; }
    case "$found" in
      false) ;;
      true) echo "::error::$stage output contains a credential-like string; not posting"; exit 1 ;;
      *) echo "::error::$stage output couldn't be checked ($fields); not posting"; exit 1 ;;
    esac
    ;;

  labels)
    new=$1 advisor=${2:-}
    kept=$(printf '"%s",' "${PROPERTIES[@]}")
    old=$(gh issue view "$ISSUE_NUMBER" --json labels \
          -q "[.labels[].name | select(startswith(\"factory:\") and . != \"$new\" and (IN(${kept%,}) | not))] | join(\",\")")
    add=$new
    follow_advisor "$advisor"
    if [ -n "$add$old" ]; then
      gh issue edit "$ISSUE_NUMBER" ${add:+--add-label "$add"} ${old:+--remove-label "$old"}
    fi
    ;;

  pr-labels)
    # The states that aren't the open code PR's: a start's in-flight label, and a wait it moved past. With triage's
    # advisor decision, factory:advisor follows it, as under labels.
    old=$(gh issue view "$ISSUE_NUMBER" --json labels -q '[.labels[].name | select(startswith("factory:")
          and IN("factory:triage", "factory:ready-for-dispatch", "factory:ready-to-plan", "factory:wait"))] | join(",")')
    add=""
    follow_advisor "${1:-}"
    if [ -n "$add$old" ]; then
      gh issue edit "$ISSUE_NUMBER" ${add:+--add-label "$add"} ${old:+--remove-label "$old"}
    fi
    ;;

  properties)
    printf '%s\n' "${PROPERTIES[@]}"
    ;;

  said)
    number=$1 file=$2
    [[ $number =~ ^[1-9][0-9]*$ ]] || { echo "::error::report.sh said: not an issue or PR number: $number"; exit 2; }
    app=$(jq -r .app.user_id "$here/factory.json")
    [[ $app =~ ^[0-9]+$ ]] || { echo "::error::factory.json has no app.user_id"; exit 2; }
    # Read whole before matching: a reader that stops at the first match would cut gh off mid-page.
    comments=$(gh api "repos/$GH_REPO/issues/$number/comments" --paginate --jq '.[]') \
      || { echo "::warning::#$number's comments couldn't be read, so this posts without checking for an earlier attempt's"; exit 1; }
    if jq -n -e --argjson app "$app" --rawfile want "$file" '
         def norm: gsub("\r"; "") | sub("\\s+\\z"; "");
         ($want | norm) as $want | any(inputs; .user.id == $app and ((.body // "") | norm) == $want)' \
         <<< "$comments" > /dev/null; then
      echo "Already on #$number: an earlier attempt of this run posted it, so it isn't posted again."
      exit 0
    fi
    exit 1
    ;;

  *)
    echo "usage: report.sh check|labels|pr-labels|properties|said ..." >&2
    exit 2
    ;;
esac
