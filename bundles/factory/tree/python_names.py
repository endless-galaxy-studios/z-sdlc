#!/usr/bin/env python3
"""The module names a project's Python directory must not take, and the rule both checks of them apply.

Usage:
  python3 -I python_names.py applies <profile>                   prints yes when the profile's runner needs the names,
                                                                 else no (a crash prints neither)
  python3 -I python_names.py record <python dir>                 the names, as JSON, to stdout
  python3 -I python_names.py check <python dir> <names.json>     the working tree against them (verify's early check)

A profile whose runner puts the Python directory first on sys.path (django-node: `manage.py` does) lets a module there
replace the standard-library or installed module of the same name, for everything the run imports, the test runner
included. For such a profile (PROFILES), `agent_job.sh workspace` runs `record` in the job's image after install.sh and
before the agent, so it sees
the interpreter and the packages the run uses, and writes the JSON where the sandbox can't reach it ($CHECKS, handed to
the publish job beside the run's bundle) and, read-only, at /opt/factory for verify. Its keys:
  python                  the interpreter's version
  stdlib                  sys.stdlib_module_names
  installed               every top-level module or package on sys.path without the Python directory: each installed
                          distribution's (claimed(): its top_level.txt, which hatchling, flit, poetry-core and pdm
                          don't write and Python 3.10's packages_distributions reads alone, and the first part of every
                          file its RECORD lists, or an egg-info install's SOURCES.txt) and whatever else the path's
                          directories hold
  namespace               the installed names that are namespace packages (no __init__ anywhere on sys.path) and that
                          an installed distribution claims (importlib.metadata), so a stray directory isn't one
  base_modules, base_dirs the Python directory's own top-level modules and directories at the run's base (git ls-tree
                          HEAD, before the agent): what the project already has is its reviewed code, never refused
The publish guard (implement_guard.py) applies `refusal` to every path the run's commits add or change, against the
base it is given; verify applies it to the working tree, against base_modules and base_dirs. A module is a file
`<name>.py` (or compiled: .pyc, .so, .pyd) or a directory holding an `__init__`. A directory without one is a namespace
portion, which import uses only when no regular module of the name exists anywhere on sys.path, so it replaces nothing
beside the standard library or a regular package; beside an installed namespace package (the `google.*` family) import
merges every portion, so a new directory of that name is refused whatever it holds. An editable install served by a
finder on sys.meta_path, whose RECORD lists only a .pth file or the finder's module, is claimed by no name, so a bare
directory of its name would win: the profile requires none among its requirements. Nothing here imports the project's
code: `record` lists directories, reads installed metadata and asks the path finder where a name is, and `check` lists
the Python directory.
"""

import csv
import importlib.machinery
import importlib.metadata
import inspect
import io
import json
import os
import pathlib
import pkgutil
import re
import subprocess
import sys

# The profiles whose test runner puts the Python directory first on sys.path: workspace records the names only for these,
# and the publish guard checks only these. django-node's manage.py does from the start; python-node's pytest-django does
# when it loads (django_find_project, on by default: sys.path.insert(0, <manage.py's directory>)), before the tests import
# the project, so a module there named like a later import's replaces it.
PROFILES = ("django-node", "python-node")
MODULE_SUFFIXES = (".py", ".pyc", ".so", ".pyd")
KEYS = ("python", "stdlib", "installed", "namespace", "base_modules", "base_dirs")
# Names every interpreter's standard library has: a recorded list without them is malformed.
CORE = {"os", "sys", "json", "importlib", "unittest"}


class Invalid(Exception):
    pass


def module_of(parts):
    """The top-level module a path (its parts, relative to the Python directory) makes importable, or None."""
    if len(parts) == 1 and parts[0].endswith(MODULE_SUFFIXES):
        name = parts[0].split(".", 1)[0]
    elif len(parts) == 2 and parts[1].endswith(MODULE_SUFFIXES) and parts[1].split(".", 1)[0] == "__init__":
        name = parts[0]
    else:
        return None
    return name if name.isidentifier() else None


def base_names(paths):
    """(modules, directories) at the top of the Python directory, from its file paths relative to it."""
    parts = [p.split("/") for p in paths]
    return {m for p in parts if (m := module_of(p))}, {p[0] for p in parts if len(p) > 1}


def refusal(parts, names, base_modules, base_dirs):
    """Why a path (its parts, relative to the Python directory) would replace another module for the run, or None. Only
    what the base doesn't already have counts."""
    name = module_of(parts)
    if name and name not in base_modules:
        if name in names["stdlib"]:
            return f"would replace `{name}` from the standard library"
        if name in names["installed"]:
            return f"would replace `{name}` from an installed package"
    top = parts[0]
    if len(parts) > 1 and top != "__pycache__" and top not in base_dirs and top in names["namespace"]:
        return f"would merge into the installed namespace package `{top}` and shadow its own modules"
    return None


def load(path):
    """A names file, every key checked for its shape: a list of plain names, or the version string."""
    try:
        data = json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError) as e:
        raise Invalid(f"can't read the recorded Python names ({path}): {e}")
    if not isinstance(data, dict) or set(KEYS) - set(data):
        raise Invalid(f"{path} isn't a names file: it needs {', '.join(KEYS)}")
    out = {"python": str(data["python"])}
    for key in KEYS[1:]:
        value = data[key]
        if not isinstance(value, list) or not all(isinstance(n, str) and n.isidentifier() for n in value):
            raise Invalid(f"{path}: {key} isn't a list of module names")
        out[key] = set(value)
    if not CORE <= out["stdlib"]:
        raise Invalid(f"{path}: stdlib lacks {', '.join(sorted(CORE - out['stdlib']))}, so it isn't an interpreter's")
    # Nothing else is added: the guard (on the publish runner's Python) and verify (in the image) read the same file and
    # so give the same answer. The file is the job's own, written before the agent where the sandbox can't reach it.
    return out


def plain_dir(python_dir):
    d = os.path.normpath(python_dir or ".")
    if d != "." and (d.startswith(("/", "..")) or not re.fullmatch(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*", d)):
        raise Invalid(f"{python_dir!r} isn't a directory of the checkout")
    return d


def label(dist):
    """A distribution's name, for a message; where it lives when its metadata can't be read either."""
    try:
        name = dist.metadata["Name"]
    except (ImportError, UnicodeDecodeError, OSError, KeyError, ValueError, TypeError):  # the message must survive
        name = None
    return f"the distribution {name!r}" if name else f"a distribution in {dist.locate_file('')}"


def claimed():
    """The top-level names installed distributions claim, the same on any version: top_level.txt where a distribution has
    one, and the first part of each file its RECORD lists, a top-level file by its module name. An egg-info install
    with no RECORD is read from SOURCES.txt, as 3.10's Distribution.files does (3.12+ reads installed-files.txt first):
    its source-tree names (setup, tests, docs, src) are claimed too, which only ever refuses more; never a path outside site-packages, the dist-info or data directories or a cache. Only names an import
    statement can use: a PEP 561 stub-only distribution claims `django-stubs`. Read here, RECORD's path column only, as
    strict CSV with only its own line breaks, rather than through Distribution.files, which on 3.10 raises TypeError or
    ValueError on a blank row, a fourth column or a size that isn't a number. A file that can't be read as UTF-8 or as
    strict CSV (an unterminated quote would swallow every row after it) raises Invalid naming the distribution: skipping
    it would leave its names out, which lets them through."""
    names = set()
    for dist in importlib.metadata.distributions():
        try:
            top = dist.read_text("top_level.txt") or ""
            record = dist.read_text("RECORD")
            if record is not None:
                paths = [row[0] for row in csv.reader(io.StringIO(record, newline=""), strict=True) if row]
            else:
                paths = (dist.read_text("SOURCES.txt") or "").splitlines()
        except (UnicodeDecodeError, csv.Error, OSError) as e:
            raise Invalid(f"can't read the top_level.txt, RECORD or SOURCES.txt of {label(dist)}: {e}")
        names.update(top.split())
        for path in paths:
            if not path.strip():
                continue  # a blank row names no file
            parts = pathlib.PurePosixPath(path.strip()).parts
            if not parts or parts[0] in ("/", "..", "__pycache__") or parts[0].endswith((".dist-info", ".data")):
                continue
            names.add(parts[0] if len(parts) > 1 else (inspect.getmodulename(parts[0]) or ""))
    return {n for n in names if n.isidentifier()}


def record(python_dir):
    if not sys.flags.isolated:
        raise Invalid("record must run as python3 -I, so that nothing from the checkout is on sys.path")
    d = plain_dir(python_dir)
    dirs = [p for p in sys.path if p and os.path.isdir(p)]
    claims = claimed()
    installed = claims | {m.name for m in pkgutil.iter_modules(dirs)}
    namespace = set()
    for path in dirs:
        with os.scandir(path) as listing:
            for e in listing:
                # Only a name an installed distribution claims: a stray directory on the path (a `tests` or an
                # `include` some package left beside its own) is no package anyone imports.
                if (e.is_dir() and e.name in claims and e.name != "__pycache__"
                        and not any(os.path.exists(os.path.join(e.path, "__init__" + s)) for s in MODULE_SUFFIXES)):
                    spec = importlib.machinery.PathFinder.find_spec(e.name)
                    if spec is not None and spec.origin is None and spec.submodule_search_locations is not None:
                        namespace.add(e.name)
    # A namespace package is installed too: a regular module of its name in the Python directory would replace it.
    installed |= namespace
    ls = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "ls-tree", "-r", "-z", "--name-only", "HEAD", "--",
                         "." if d == "." else d + "/"], capture_output=True)
    if ls.returncode != 0:
        raise Invalid(f"git ls-tree HEAD found no tree for {d}: {ls.stderr.decode(errors='replace').strip()}")
    files = [p.decode(errors="replace") for p in ls.stdout.split(b"\0") if p]
    modules, top_dirs = base_names([f if d == "." else f[len(d) + 1:] for f in files])
    return {"python": sys.version.split()[0], "stdlib": sorted(sys.stdlib_module_names),
            "installed": sorted(n for n in installed if n.isidentifier()), "namespace": sorted(namespace),
            "base_modules": sorted(modules), "base_dirs": sorted(n for n in top_dirs if n.isidentifier())}


def check(python_dir, names_path):
    """The problems, one line each, for the working tree's Python directory."""
    d = plain_dir(python_dir)
    names = load(names_path)
    problems = []
    with os.scandir(d) as listing:
        entries = sorted(listing, key=lambda e: e.name)
    for e in entries:
        # A symlinked directory too: import follows it. (The publish guard refuses a symlink outright.)
        if e.is_dir():
            with os.scandir(e.path) as inside:
                paths = [[e.name, f.name] for f in inside] or [[e.name, ""]]
        else:
            paths = [[e.name]]
        for parts in paths:
            why = refusal(parts, names, names["base_modules"], names["base_dirs"])
            if why:
                problems.append(f"{d}/{'/'.join(p for p in parts if p)} {why}")
                break
    return problems


def main(argv):
    try:
        if len(argv) == 2 and argv[0] == "applies":
            # An answer on stdout, never an exit status: Python exits 1 on a crash too, which mustn't read as "no".
            print("yes" if argv[1] in PROFILES else "no")
            return 0
        if len(argv) == 2 and argv[0] == "record":
            print(json.dumps(record(argv[1]), indent=1))
            return 0
        if len(argv) == 3 and argv[0] == "check":
            if not sys.flags.isolated:
                raise Invalid("check must run as python3 -I, so that nothing from the checkout is on sys.path")
            problems = check(argv[1], argv[2])
            for p in problems:
                print(f"verify: {p}, for everything the run imports. Rename it, or leave the change to CD.")
            if not problems:
                print(f"syspath-ok {argv[1]}")
            return 1 if problems else 0
    except (Invalid, OSError) as e:
        print(f"python_names: {e}", file=sys.stderr)
        return 2
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
