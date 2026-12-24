"""The run's own commits under their published names. When a run's commits move onto a newer base as they're published
(factory_branch.sh onto), each gets a new SHA, and whatever the run wrote about an earlier one names a commit GitHub
never had: a result doc told an operator to fetch a script from one (#494).

Usage: python3 -I moved_commits.py commits <repository> <onto> <picked> <map>
         <picked> has a line `<old> <picked>` for each of the run's commits as replayed on <onto>, oldest first. Each is
         made again, on the one before it, with every mention of the run's earlier commits, in the text files the run
         changed and in its message, under their new names. Author, committer and dates stay, so the same commits on
         the same base come out the same. Writes `<old> <new>` lines to <map> and prints the last new commit. The
         replay itself never sees a renamed file: a later commit that touches the line would conflict with it.
       python3 -I moved_commits.py result <map> <file>
         The same in the strings of one JSON file: the run's result, which the PR's description and comments are
         written from.
A mention is the whole SHA or its first 7 or more characters, on its own. The guard checks the moved commits and the
result again after this."""

import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

MENTION = re.compile(r"(?<![0-9A-Za-z])[0-9a-f]{7,40}(?![0-9A-Za-z])")


def read_map(path):
    p = pathlib.Path(path)
    return [line.split() for line in p.read_text().splitlines()] if p.is_file() else []


def renamed(text, pairs):
    """text with every mention of an old commit as the new one, at the length it was written."""
    def new(m):
        said = m.group(0)
        return next((new[:len(said)] for old, new in pairs if old.startswith(said)), said)
    return MENTION.sub(new, text)


def git(repo, *args, data=None, **env):
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-C", str(repo), *args],
                          check=True, capture_output=True, input=data, env={**os.environ, **env}).stdout


def rename_bytes(data, pairs):
    """A file's contents renamed. Text only: one with a NUL (git calls it binary) or that isn't UTF-8 stays as it is."""
    try:
        return data if b"\0" in data else renamed(data.decode(), pairs).encode()
    except UnicodeDecodeError:
        return data


def rename_strings(value, pairs):
    """A JSON value with its strings renamed. Not the file's raw text: there a line break is written \\n, whose n would
    join a commit that starts the next line."""
    if isinstance(value, str):
        return renamed(value, pairs)
    if isinstance(value, list):
        return [rename_strings(v, pairs) for v in value]
    return {k: rename_strings(v, pairs) for k, v in value.items()} if isinstance(value, dict) else value


def remake(repo, onto, commit, parent, pairs, index):
    """<commit>, replayed on <onto>, made again on <parent> with the run's earlier commits renamed."""
    changed = git(repo, "diff-tree", "-r", "-z", "--no-renames", "--diff-filter=AMT", onto, commit).split(b"\0")
    entries = b""
    for meta, path in zip(changed[0::2], changed[1::2]):
        mode, blob = meta.split()[1], meta.split()[3].decode()
        if mode not in (b"100644", b"100755"):
            continue
        data = git(repo, "cat-file", "blob", blob)
        after = rename_bytes(data, pairs)
        if after != data:
            entries += mode + b" " + git(repo, "hash-object", "-w", "--stdin", data=after).strip() + b"\t" + path + b"\0"
    git(repo, "read-tree", commit, GIT_INDEX_FILE=index)
    git(repo, "update-index", "-z", "--index-info", data=entries, GIT_INDEX_FILE=index)
    tree = git(repo, "write-tree", GIT_INDEX_FILE=index).decode().strip()
    who = git(repo, "log", "-1", "--date=raw", "--format=%an%x00%ae%x00%ad%x00%cn%x00%ce%x00%cd%x00%B", commit).decode(
        errors="surrogateescape").split("\0")
    names = ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_AUTHOR_DATE", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL",
             "GIT_COMMITTER_DATE")
    message = renamed(who[6], pairs).rstrip("\n") + "\n"
    return git(repo, "commit-tree", tree, "-p", parent, data=message.encode(errors="surrogateescape"),
               **dict(zip(names, who))).decode().strip()


def remake_all(repo, onto, picked):
    pairs, parent = [], onto
    with tempfile.TemporaryDirectory() as tmp:
        for old, commit in picked:
            parent = remake(repo, onto, commit, parent, pairs, os.path.join(tmp, "index"))
            pairs.append([old, parent])
    return pairs


def main(argv):
    if len(argv) == 5 and argv[0] == "commits":
        pairs = remake_all(argv[1], argv[2], read_map(argv[3]))
        pathlib.Path(argv[4]).write_text("".join(f"{old} {new}\n" for old, new in pairs))
        print(pairs[-1][1] if pairs else argv[2])
        return 0
    if len(argv) == 3 and argv[0] == "result":
        pairs, path = read_map(argv[1]), pathlib.Path(argv[2])
        if pairs:
            # ASCII: half of a character pair, which an agent's JSON can hold, has no UTF-8 to write.
            path.write_text(json.dumps(rename_strings(json.loads(path.read_text()), pairs)))
        return 0
    print("usage: moved_commits.py commits <repository> <onto> <picked> <map> | result <map> <file>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
