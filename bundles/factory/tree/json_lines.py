"""JSON lines, as `gh api --jq '.[]'`, `--jq '.[] | tojson'` and `jq -c` print them: one value a line.

Split on "\\n" only, never with str.splitlines(). jq escapes the control characters below U+0020 inside a string, but
prints U+2028, U+2029 and U+0085 as they are, and splitlines() splits on all three: a comment holding one (pasted text
often does) came apart into two halves that aren't JSON, and the whole read failed. tests/test_json_lines.py holds
every factory module to this: no JSON read over splitlines().

Usage: python3 -I json_lines.py ascii <file>
         rewrite the file's JSON lines in place, ASCII only (json.dumps' escapes, one compact value a line), for
         gates.py: the production broker's installed copy, whose bytes are in every gate request's digest, still splits
         its input with splitlines() until the broker's next refresh. Every gh read a gates.py command is given passes
         through this (tests/test_json_lines.py). Fails, and leaves the file, on a line that isn't JSON.
"""

import json
import pathlib
import sys


def parse(text):
    """Each non-blank line of text, parsed. Raises ValueError (json.JSONDecodeError) on a line that isn't JSON."""
    return [json.loads(line) for line in (text or "").split("\n") if line.strip()]


def read(path):
    """parse() of a file's text: the ndjson a workflow step saved from gh, as written (no newline translation: a bare
    carriage return between two values isn't a line's end)."""
    return parse(pathlib.Path(path).read_bytes().decode("utf-8"))


def ascii(path):
    """Rewrite path's JSON lines ASCII only, in place (see the module's usage)."""
    p = pathlib.Path(path)
    values = read(p)
    p.write_text("".join(json.dumps(v, separators=(",", ":")) + "\n" for v in values))


if __name__ == "__main__":
    if sys.argv[1:2] == ["ascii"] and len(sys.argv) == 3:
        ascii(sys.argv[2])
        sys.exit(0)
    print(__doc__, file=sys.stderr)
    sys.exit(2)
