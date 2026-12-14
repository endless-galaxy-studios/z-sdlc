"""The factory's settings: this repository's factory.json over the bundle's defaults.json.

Usage: python3 -I settings.py get <dotted.key> [<factory.json>]   one setting: a string as it is, anything else as
                                                                  JSON; exit 1 when it isn't set
       python3 -I settings.py json [<factory.json>]               every setting, merged, as JSON
       (default: the factory.json beside this script)

defaults.json is bundle code, so every migration refreshes it, while factory.json is a seed, copied once and never
overwritten. So a setting the bundle adds gets its default there, and a project that never heard of it still renders
and runs. load() merges the project's factory.json over the defaults key by key, at any depth: a project sets a key
only to change it, and its value wins (a list or a value of another kind replaces the default whole). What only a
project or its organization has (the App, the job image, the echo service, the stack) has no default, so a
factory.json without it still refuses to render.

The defaults are always the ones beside this script, whichever factory.json is read: they ship with the code that
reads them. A missing defaults.json reads as no defaults. Every reader of factory.json reads through load(): the
Python here imports it, and host/setup.sh merges the same file in its own `setting` (it runs as root from a staged
copy, before any of this is trusted). The shell and template steps that read factory.json with jq read only keys
that have no default (test_settings.py holds them to it).
"""

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
DEFAULTS = HERE / "defaults.json"
FACTORY_JSON = HERE / "factory.json"


def merge(base, over):
    """over's settings on top of base's, key by key at any depth: both dicts merge, anything else is over's."""
    if not isinstance(base, dict) or not isinstance(over, dict):
        return over
    out = dict(base)
    for key, value in over.items():
        out[key] = merge(base[key], value) if key in base else value
    return out


def defaults():
    """defaults.json, or nothing when it's missing."""
    try:
        return json.loads(DEFAULTS.read_text())
    except FileNotFoundError:
        return {}


def load(path=None):
    """The factory.json at path (default: the one beside this script) over the defaults. Raises what reading or
    parsing it raises (OSError, ValueError)."""
    own = json.loads(pathlib.Path(path or FACTORY_JSON).read_text())
    if not isinstance(own, dict):
        raise ValueError(f"{path or FACTORY_JSON}: not a JSON object")
    return merge(defaults(), own)


def lookup(values, key):
    """The setting at a dotted key; KeyError when it isn't set."""
    for part in key.split("."):
        if not isinstance(values, dict) or part not in values:
            raise KeyError(key)
        values = values[part]
    return values


def main(argv):
    if argv[:1] == ["get"] and len(argv) in (2, 3):
        key, path = argv[1], argv[2] if len(argv) == 3 else None
    elif argv[:1] == ["json"] and len(argv) in (1, 2):
        key, path = None, argv[1] if len(argv) == 2 else None
    else:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    try:
        values = load(path)
    except (OSError, ValueError) as e:
        print(f"settings: can't read factory.json: {e}", file=sys.stderr)
        return 1
    if key is None:
        print(json.dumps(values, indent=2))
        return 0
    try:
        value = lookup(values, key)
    except KeyError:
        print(f"settings: {key} isn't set in factory.json or defaults.json", file=sys.stderr)
        return 1
    print(value if isinstance(value, str) else json.dumps(value))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
