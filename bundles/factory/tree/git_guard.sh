#!/usr/bin/env bash
# Tidy the agent's repository before the job runs git in it again (D2 rule 4).
# Usage: git_guard.sh   (run in the workspace)
#
# Claude Code's sandbox protects some paths inside .git by mounting over them, which leaves an empty file
# or directory behind where the path didn't exist: remove those placeholders, so git doesn't read them.
# Then require .git to be a plain directory, the repository the job checked out. Exit 1 with a ::error::
# line otherwise. The job's own git calls run with hooks and fsmonitor off (agent_job.sh's g), and the
# bundle step checks that the commits sit on the run's base. Copied out of the workspace before the agent
# runs, like every check. Tested in CI by tests/test_git_guard.py.
set -euo pipefail

fail() { echo "::error::$1"; exit 1; }

for p in .git/commondir .git/objects/info/alternates .git/objects/info/http-alternates \
         .git/config.worktree .git/config.worktree.lock; do
  if [ -L "$p" ]; then continue
  elif [ -f "$p" ] && [ ! -s "$p" ]; then rm -f -- "$p"
  elif [ -d "$p" ] && [ -z "$(ls -A -- "$p")" ]; then rmdir -- "$p"
  fi
done

[ -d .git ] && [ ! -L .git ] || fail "the repository's .git is not a plain directory"
