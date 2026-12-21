#!/usr/bin/env bash
# django-node profile: install the project's dependencies before the agent runs, outside the sandbox
# (so a run starts with them; implement's sandbox reaches the package registries and no other host). Run by
# agent_job.sh workspace from the frozen copy, in the workspace, after the test services start and after any
# secret is out of the environment: this runs the project's dependency manifests. Filesystem and package managers
# only: it never imports the project's settings or runs manage.py, whose code an earlier run could have changed.
# Usage: install.sh <python-dir> <node-dir>
#   <python-dir>/requirements.txt is pip-installed into the image's Python. Every top-level directory with a
#   pnpm-lock.yaml beside its package.json is a Node root, and gets
#   `pnpm install --frozen-lockfile`; <node-dir> (stack.node) must be one of them. `record` lists the roots for
#   verify.conf by package.json and refuses one with no pnpm-lock.yaml, so where it succeeds the two lists agree.
set -euo pipefail

python_dir=${1%/} node_dir=${2%/}
[ -f "$python_dir/requirements.txt" ] || { echo "install.sh: no requirements.txt in $python_dir (stack.python)" >&2; exit 1; }
[ -f "$python_dir/manage.py" ] || { echo "install.sh: no manage.py in $python_dir (stack.python): this profile runs Django's" >&2; exit 1; }
# A factory commit may add a root (a pnpm-lock.yaml reaches a draft like any other file, CD 2026-12-21): a run installs
# what its checkout holds, and `record` still refuses a root with another installer's lockfile.
roots=()
for lock in */pnpm-lock.yaml; do
  [ -f "$lock" ] && [ -f "${lock%/pnpm-lock.yaml}/package.json" ] && roots+=("${lock%/pnpm-lock.yaml}")
done
[ ${#roots[@]} -gt 0 ] || { echo "install.sh: no top-level directory has a pnpm-lock.yaml beside a package.json" >&2; exit 1; }
printf '%s\n' "${roots[@]}" | grep -qxF "$node_dir" \
  || { echo "install.sh: $node_dir (stack.node) has no pnpm-lock.yaml beside a package.json" >&2; exit 1; }

# HOME is unreadable in the sandbox and the root is read-only: the pnpm store lives in the workspace's .factory/,
# which is gitignored, so a tool's cache never leaves an untracked file that stops the publish.
factory=$GITHUB_WORKSPACE/.factory
install -d "$factory/pnpm-store"

pip install --quiet --no-cache-dir --root-user-action=ignore -r "$python_dir/requirements.txt"
# Some requirements float (no exact pin), so the log records the versions this job installed and tested against.
pip freeze
for root in "${roots[@]}"; do
  (cd "$root" && pnpm install --frozen-lockfile --store-dir "$factory/pnpm-store" --reporter=append-only)
done
