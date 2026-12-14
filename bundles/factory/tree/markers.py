"""The factory's JSON markers: `<!-- factory-<name>: <json> -->`, one line, written and read the same way everywhere.

Writing (dump, marker): the JSON is json.dumps with ensure_ascii, then every `<`, `>`, `&`, `@` and `#` written as
\\uXXXX. So a payload can't close the comment, start another marker, mention anyone or link an issue, and json.loads
still gives back exactly what was written. Agent text in a payload needs nothing more. (gates.py's canonical() doesn't
escape `<` or `>`: never use it for agent text.) A payload read through parse, find or read carries "v": 1, which
they check by default; one only a plain json.loads reads needs none. A reader ignores fields it doesn't know, so adding
an optional field needs no new version; renaming or removing one does.

Reading (read, find): a marker counts only from a comment by the factory App, matched by its user ID, and only from
the block of marker lines a comment starts with (process/factory.md, D1 rule 5). A body the App wrote whole (a factory
PR's) can be read on any line. A payload that isn't a JSON object, or whose "v" isn't the one the reader knows, reads
as no marker: the reader falls back to the prose, which always says the same in words.

Size (fit): a marker never costs a post. When it would push a comment or body past MAX_POST, the text goes out without
it, and says so.
"""

import json
import re

# implement_guard.py's MAX_POST: the most a comment or body may hold, in bytes (GitHub's cap is 65,536 characters).
MAX_POST = 60_000
NAME = re.compile(r"^[a-z][a-z0-9-]*$")
LINE = re.compile(r"^<!-- factory-([a-z][a-z0-9-]*)(?::? (.*?))? -->$")
LEFT_OUT = ("_The machine-readable copy of this comment was left out: it would have made the comment longer than "
            "GitHub allows. Everything above still holds._")


def dump(data):
    """data as one line of JSON that can't close a comment, mention anyone or link an issue."""
    text = json.dumps(data, separators=(",", ":"), ensure_ascii=True)
    for ch in "<>&@#":
        text = text.replace(ch, f"\\u{ord(ch):04x}")
    return text


def marker(name, data):
    """The marker line for data under name (factory-<name>)."""
    if not NAME.match(name):
        raise ValueError(f"bad marker name {name!r}")
    return f"<!-- factory-{name}: {dump(data)} -->"


def leading(text):
    """The marker lines a text starts with: (name, payload text or None) for each, up to the first other line."""
    out = []
    for line in (text or "").splitlines():
        m = LINE.match(line.strip())
        if not m:
            break
        out.append((m.group(1), m.group(2)))
    return out


def parse(payload, version=1):
    """A marker's payload as a dict, or None when it isn't a JSON object or its "v" isn't version (None: any)."""
    try:
        data = json.loads(payload)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or (version is not None and data.get("v") != version):
        return None
    return data


def find(text, name, version=1, anywhere=False):
    """The first factory-<name> marker's payload in text: in its leading block, or on any line when anywhere (a body
    the App wrote whole). None when there's none that reads."""
    if anywhere:
        found = []
        for line in (text or "").splitlines():
            m = LINE.match(line.strip())
            if m:
                found.append((m.group(1), m.group(2)))
    else:
        found = leading(text)
    for got, payload in found:
        if got == name and payload is not None:
            return parse(payload, version)
    return None


def read(comment, name, app_id, version=1):
    """A comment's factory-<name> marker (a REST comment: user.id and body), or None: only the App's comments count,
    by user ID, and only their leading block."""
    user = comment.get("user") or {}
    if not isinstance(app_id, int) or user.get("id") != app_id:
        return None
    return find(comment.get("body"), name, version)


def fit(build, line, limit=MAX_POST):
    """build(line) when it fits in limit bytes, else build(None), which leaves the marker out and says so (LEFT_OUT).
    Returns (text, whether the marker went in). A text too long even without the marker is the caller's to refuse."""
    text = build(line)
    if len(text.encode()) <= limit:
        return text, True
    return build(None), False
