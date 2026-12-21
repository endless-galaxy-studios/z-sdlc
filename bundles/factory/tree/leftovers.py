"""What an agent left in the checkout without committing it, for agent_job.sh bundle (z-sdlc process/factory.md, the
stages' sandbox): changes to tracked files, which fail a result that publishes (the work isn't all in its commits), and
untracked files, which never do (CD, 2026-12-21: a finished run is never lost over a file that was never committed).
The agent's Write tool can create a file where its sandboxed Bash can't remove it, so a leftover can be one the agent
had no way to clean up (the pilot project's #92, scripts/.probe).

Usage: python3 -I leftovers.py <excludes file> <out dir> [<extra untracked path> ...]
  Run in the workspace after quiesce and git_guard.sh. Reads `git status` (hooks and fsmonitor off, the frozen
  excludes) and prints one JSON object: {"tracked": [paths], "untracked": [paths], "kept": n}. The untracked files are
  copied into <out dir> at their paths, for the run's leftovers artifact: regular files only, at most MAX_FILES of them,
  each at most MAX_FILE bytes and MAX_TOTAL in all, and only names the artifact upload takes. The extra paths (the
  sandbox's root mount points the job's excludes hide) count as untracked. Standard library only.
"""

import json
import os
import pathlib
import shutil
import subprocess
import sys

MAX_FILES = 200
MAX_FILE = 5 * 1024 * 1024
MAX_TOTAL = 25 * 1024 * 1024
# Characters actions/upload-artifact refuses in a path.
UNUPLOADABLE = set('"<>:|*?\r\n')


def status(excludes):
    """(tracked, untracked) paths from `git status --porcelain -z`: a rename or copy names its new path."""
    out = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
                          "-c", "diff.ignoreSubmodules=all", "-c", f"core.excludesFile={excludes}", "status",
                          "--porcelain=v1", "-z", "--untracked-files=all", "--ignore-submodules=all"],
                         capture_output=True, check=True).stdout
    fields = out.decode("utf-8", errors="surrogateescape").split("\0")
    tracked, untracked, i = [], [], 0
    while i < len(fields):
        entry = fields[i]
        i += 1
        if len(entry) < 4:
            continue
        code, path = entry[:2], entry[3:]
        if code == "??":
            untracked.append(path)
        else:
            tracked.append(path)
            if "R" in code or "C" in code:
                i += 1  # the old path follows
    return tracked, untracked


def keep(paths, out):
    """Copy what the artifact can hold of <paths> into <out>; returns how many were kept."""
    kept, total = 0, 0
    root = pathlib.Path.cwd().resolve()
    for path in paths:
        source = pathlib.Path(path)
        if kept >= MAX_FILES or UNUPLOADABLE & set(path) or source.is_symlink() or not source.is_file():
            continue
        try:
            if root not in source.resolve().parents:
                continue
            size = source.stat().st_size
        except OSError:
            continue
        if size > MAX_FILE or total + size > MAX_TOTAL:
            continue
        target = pathlib.Path(out, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        kept, total = kept + 1, total + size
    return kept


def main(argv):
    if len(argv) < 3:
        print("usage: leftovers.py <excludes file> <out dir> [<extra untracked path> ...]", file=sys.stderr)
        return 2
    excludes, out, extra = argv[1], argv[2], argv[3:]
    tracked, untracked = status(excludes)
    untracked += [p for p in extra if p not in untracked]
    os.makedirs(out, exist_ok=True)
    print(json.dumps({"tracked": tracked, "untracked": untracked, "kept": keep(untracked, out)}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
