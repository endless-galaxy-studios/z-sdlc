"""The factory's stages, from stages.json, written once and read by everything that needs them (z-sdlc's design for
v4.0.0, F5).

Usage: python3 -I stages.py resume <stage> '<marker key=value ...>'
  The workflow that restarts a factory-stage marker's stage, the label that shows it in flight, then each dispatch
  input as key=value, one line each. Exit 1, with the reason on stderr, for a stage no workflow restarts, or an input
  the marker lacks or doesn't give whole.
"""

import functools
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
# A run's title is its workflow's run-name, read from the template beside this script: written once, there. The
# expressions a run-name gives the item's number with say whether it's an issue or a PR.
ITEM_EXPRESSIONS = {"github.event.issue.number || inputs.issue_number": "issue", "github.event.issue.number": "issue",
                    "inputs.issue_number": "issue", "inputs.pr": "pr", "github.event.pull_request.number": "pr"}
EXPRESSION = re.compile(r"\$\{\{\s*(.*?)\s*\}\}")


class Refused(Exception):
    """A marker resume can't restart."""


def load(path=None):
    return json.loads((path or HERE / "stages.json").read_text())


def marker_pairs(text):
    """A marker's key=value words. A word that isn't one, or a key given twice, is refused rather than guessed at."""
    pairs = {}
    for word in text.split():
        key, sep, value = word.partition("=")
        if not sep or not re.fullmatch(r"[a-z_]+", key):
            raise Refused(f"the marker's {word!r} isn't a key=value")
        if key in pairs:
            raise Refused(f"the marker gives {key} twice")
        pairs[key] = value
    return pairs


def resume(stage, kv, registry=None):
    """(workflow, label, [(input, value)]) for a factory-stage marker's stage and key-values."""
    registry = registry or load()
    if not stage:
        raise Refused("no factory-stage marker")
    found = [(wf, e["markers"][stage]) for wf, e in registry["workflows"].items() if stage in e.get("markers", {})]
    if not found:
        raise Refused(f"no workflow handles stage '{stage}' yet")
    workflow, marker = found[0]
    pairs = marker_pairs(kv)
    inputs = []
    for name, spec in marker.get("inputs", {}).items():
        if "value" in spec:
            inputs.append((name, spec["value"]))
            continue
        value = pairs.get(spec["from"])
        if value is None:
            if spec.get("required"):
                raise Refused(f"the {stage} marker names no {spec['from']}")
            continue
        if not re.fullmatch(spec["pattern"], value):
            raise Refused(f"the {stage} marker's {spec['from']} isn't one: {value!r}")
        inputs.append((name, value))
    return workflow, marker["label"], inputs


@functools.lru_cache(maxsize=None)
def run_name(workflow, templates=None):
    """A workflow's run-name, from its template's `run-name:` line; None when it has none. Read once per process: a
    halt matches every run of an item against each stage."""
    m = re.search(r'^run-name:\s*"(.*)"\s*$', ((templates or HERE / "templates") / workflow).read_text(), re.M)
    return m and m.group(1)


def title_pattern(text):
    """(regex for fullmatch, item kind) for a run-name: the item's number is a group n, any other expression one
    word (or none). None when the run-name doesn't give exactly one item number."""
    out, kinds = [], []
    for i, part in enumerate(EXPRESSION.split(text)):
        if i % 2 == 0:
            out.append(re.escape(part))
        elif part in ITEM_EXPRESSIONS:
            kinds.append(ITEM_EXPRESSIONS[part])
            out.append(r"(?P<n>[0-9]+)")
        else:
            out.append(r"[^ ]*")
    return (re.compile("".join(out)), kinds[0]) if len(kinds) == 1 else None


def match_title(title, registry=None, templates=None):
    """(workflow, item kind, n) for a run's title, or None when no stage's run-name gives it."""
    registry = registry or load()
    hits = []
    for workflow in registry["workflows"]:
        pattern = title_pattern(run_name(workflow, templates) or "")
        m = pattern and pattern[0].fullmatch(title)
        if m:
            hits.append((workflow, pattern[1], int(m.group("n"))))
    if len(hits) > 1:
        raise ValueError(f"{title!r} is the title of {len(hits)} stages: {[h[0] for h in hits]}")
    return hits[0] if hits else None


def main(argv):
    if len(argv) != 3 or argv[0] != "resume":
        print(__doc__, file=sys.stderr)
        return 2
    try:
        workflow, label, inputs = resume(argv[1], argv[2])
    except Refused as e:
        print(e, file=sys.stderr)
        return 1
    print(workflow)
    print(label)
    for name, value in inputs:
        print(f"{name}={value}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
