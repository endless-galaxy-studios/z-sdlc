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
# Environment: ISSUE_NUMBER; GH_TOKEN and GH_REPO for labels.
# Tested in CI by tests/test_report.py.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
# The one list of property labels: not states, so every state change keeps them.
PROPERTIES=(factory:advisor factory:follow-up factory:go factory:needs-repro factory:pause factory:stop)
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
    case "$advisor" in
      "") ;;
      fable) add="${add:+$add,}factory:advisor" ;;
      none)
        if [ "$(gh issue view "$ISSUE_NUMBER" --json labels -q '[.labels[].name] | index("factory:advisor") != null')" = true ]; then
          old="${old:+$old,}factory:advisor"
        fi ;;
      *) echo "::error::unknown advisor $advisor"; exit 1 ;;
    esac
    if [ -n "$add$old" ]; then
      gh issue edit "$ISSUE_NUMBER" ${add:+--add-label "$add"} ${old:+--remove-label "$old"}
    fi
    ;;

  pr-labels)
    # The states that aren't the open code PR's: a start's in-flight label, and a wait it moved past.
    old=$(gh issue view "$ISSUE_NUMBER" --json labels -q '[.labels[].name | select(startswith("factory:")
          and IN("factory:triage", "factory:ready-for-dispatch", "factory:ready-to-plan", "factory:wait"))] | join(",")')
    if [ -n "$old" ]; then gh issue edit "$ISSUE_NUMBER" --remove-label "$old"; fi
    ;;

  properties)
    printf '%s\n' "${PROPERTIES[@]}"
    ;;

  *)
    echo "usage: report.sh check|labels|properties ..." >&2
    exit 2
    ;;
esac
