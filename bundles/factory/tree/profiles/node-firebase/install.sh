#!/usr/bin/env bash
# node-firebase profile: install the project's dependencies before the agent runs, outside the sandbox
# (so a run starts with them; implement's sandbox reaches the package registries and no other host). Run by
# agent_job.sh workspace from the frozen copy, in the workspace, after the test services start and after any
# secret is out of the environment: this runs the project's dependency manifests.
# Usage: install.sh <firebase-dir> <node-dir>
#   <node-dir> is the pnpm workspace root: it gets `pnpm install --frozen-lockfile`, which installs every package the
#   workspace names. <firebase-dir> must hold firebase.json (test-services.sh already read it).
set -euo pipefail

firebase_dir=$1 node_dir=$2
[ -f "$firebase_dir/firebase.json" ] || { echo "install.sh: no firebase.json in $firebase_dir (stack.python)" >&2; exit 1; }
[ -f "$node_dir/pnpm-lock.yaml" ] || { echo "install.sh: no pnpm-lock.yaml in $node_dir (this profile installs with pnpm)" >&2; exit 1; }
[ -f "$node_dir/pnpm-workspace.yaml" ] || { echo "install.sh: no pnpm-workspace.yaml in $node_dir (this profile finds its packages there)" >&2; exit 1; }

# The project must gitignore .factory/ (this profile requires it): the caches below live there, and an untracked file
# there would stop the publish. Checked now, with a message, not at the publish.
(cd "$GITHUB_WORKSPACE" && git -c core.hooksPath=/dev/null -c core.fsmonitor=false check-ignore -q .factory/pnpm-store) \
  || { echo "install.sh: .factory/ isn't gitignored in the workspace (or git couldn't check): add .factory/ to the project's .gitignore; this profile keeps its caches there" >&2; exit 1; }

# HOME is unreadable in the sandbox and the root is read-only: the caches live in the workspace's .factory/.
factory=$GITHUB_WORKSPACE/.factory
install -d "$factory/pnpm-store" "$factory/cache" "$factory/config"
settings=(
  "XDG_CACHE_HOME=$factory/cache"
  "XDG_CONFIG_HOME=$factory/config"
  NO_UPDATE_NOTIFIER=1
)
export "${settings[@]}"

(cd "$node_dir" && pnpm install --frozen-lockfile --store-dir "$factory/pnpm-store" --reporter=append-only)

printf '%s\n' "${settings[@]}" >> "$GITHUB_ENV"
