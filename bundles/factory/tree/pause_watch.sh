#!/usr/bin/env bash
# factory:pause's watcher (halt.py; z-sdlc's design for v4.0.0, Part 1, Pause and stop). Implement's agent job starts
# it in the background before the agent step and stops it after. Every 30 seconds it reads the issue's labels with
# the job's read-only token, and the pause file mirrors the label: there while factory:pause is on, gone once it's off,
# so a pause lifted before the agent looks strands nothing. The prompt tells the agent to look for the file between
# steps and, when it's there, to stop as the time budget's stop does: commit what's done and return unfinished, which
# the report records as unfinished work. The seen file, outside the workspace (the sandbox can't reach it), records
# that the pause was seen at all, for the report's wording.
#
# Usage: pause_watch.sh <repo> <issue> <pause file> <seen file> [seconds between reads]
# A read that fails leaves the pause file as it was: the agent's time budget still bounds the run.
set -u
repo=$1 issue=$2 file=$3 seen=$4 every=${5:-30}
[[ $issue =~ ^[0-9]+$ ]] || { echo "pause_watch.sh: not an issue number: $issue" >&2; exit 2; }
mkdir -p "$(dirname "$file")"
while :; do
  if on=$(gh api "repos/$repo/issues/$issue" --jq '[.labels[].name] | index("factory:pause") != null' 2>/dev/null); then
    case $on in
      true) touch "$file" "$seen" ;;
      false) rm -f "$file" ;;
    esac
  fi
  sleep "$every"
done
