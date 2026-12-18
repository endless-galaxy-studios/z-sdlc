"""json_lines.py: JSON lines as gh and jq print them, split on "\\n" only. jq prints U+2028, U+2029 and U+0085 inside a
string as they are, and str.splitlines() splits on them: a comment holding one broke every reader that split that way.
Each reader runs on gh output with all three in a comment, and no factory module may read JSON over splitlines()."""

import ast
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
import unittest.mock

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import json_lines  # noqa: E402
import markers  # noqa: E402

APP_ID = int(json.loads((FACTORY / "factory.json").read_text())["app"]["user_id"])
# Each one, in a comment's body: the three characters jq leaves as they are and splitlines() splits on.
SEPARATED = "first second\u0085third fourth"
PERSON = {"id": 1, "user": {"id": 7, "type": "User"}, "body": SEPARATED}
RECORD = {"v": 1, "head": "a" * 40, "merged": "b" * 40, "status": "started"}
APP_COMMENT = {"id": 2, "user": {"id": APP_ID, "type": "Bot"}, "body": markers.marker("resolve", RECORD) + "\nText."}
# What `gh api --paginate --jq '.[]'` prints for those two comments: one a line, the characters raw, as jq writes them.
OUTPUT = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in (PERSON, APP_COMMENT))

# A stand-in for gh: whatever it's asked, it prints OUTPUT (from FAKE_GH_OUTPUT).
FAKE_GH = textwrap.dedent("""\
    #!/usr/bin/env python3
    import os, sys
    sys.stdout.write(open(os.environ["FAKE_GH_OUTPUT"], encoding="utf-8").read())
""")


class Parse(unittest.TestCase):
    def test_each_separator_stays_inside_its_value(self):
        self.assertIn(" ", OUTPUT)
        self.assertEqual(json_lines.parse(OUTPUT), [PERSON, APP_COMMENT])
        # What splitlines() made of it: four pieces of the first comment, none of them JSON.
        self.assertEqual(len(OUTPUT.splitlines()), 5)

    def test_blank_lines_and_none(self):
        self.assertEqual(json_lines.parse('\n{"a": 1}\n\n  \n[2]\n'), [{"a": 1}, [2]])
        self.assertEqual(json_lines.parse(""), [])
        self.assertEqual(json_lines.parse(None), [])

    def test_a_line_that_isnt_json_raises(self):
        with self.assertRaises(ValueError):
            json_lines.parse('{"a": 1}\n{"b": \n')

    def test_a_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "comments.ndjson"
            path.write_text(OUTPUT, encoding="utf-8")
            self.assertEqual(json_lines.read(path), [PERSON, APP_COMMENT])

    def test_ascii_rewrites_a_file_gates_py_can_split(self):
        # gates.py, the broker's installed copy, splits its input with splitlines(): what it's given is ASCII.
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "comments.ndjson"
            path.write_text(OUTPUT, encoding="utf-8")
            r = subprocess.run([sys.executable, "-I", str(FACTORY / "json_lines.py"), "ascii", str(path)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            text = path.read_text(encoding="utf-8")
            self.assertTrue(text.isascii())
            self.assertEqual([json.loads(line) for line in text.splitlines() if line.strip()], [PERSON, APP_COMMENT])
            # A line that isn't JSON fails it, and the file is left as it was: a bare carriage return isn't a line's end.
            for bad in ('{"a": 1}\n{"b": \n', '{}\r{}\n'):
                with self.subTest(bad=bad):
                    path.write_bytes(bad.encode())
                    r = subprocess.run([sys.executable, "-I", str(FACTORY / "json_lines.py"), "ascii", str(path)],
                                       capture_output=True, text=True)
                    self.assertNotEqual(r.returncode, 0)
                    self.assertEqual(path.read_bytes(), bad.encode())


class EveryReader(unittest.TestCase):
    """The readers of gh's JSON lines, each on OUTPUT: the person's comment whole, beside the App's. (revise_gate.sh's
    own readers run in tests/test_revise_gate.py, on the same characters from real jq. gates.py's wait for the
    broker's next refresh: ALLOWED.)"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        (root / "bin").mkdir()
        (root / "bin" / "gh").write_text(FAKE_GH)
        (root / "bin" / "gh").chmod(0o755)
        (root / "output").write_text(OUTPUT, encoding="utf-8")
        self.ndjson = root / "output"
        env = {"PATH": f"{root / 'bin'}:{os.environ['PATH']}", "FAKE_GH_OUTPUT": str(root / "output"),
               "GH_REPO": "o/r", "GH_TOKEN": "t"}
        patch = unittest.mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_each_reads_the_comment_whole(self):
        import follow_ups
        import halt
        import improve_harvest
        import open_work
        import reply_state
        import resolve_notice
        import split_parts
        readers = {
            "reply_state.gh_lines": lambda: reply_state.gh_lines("api", "repos/o/r/issues/5/comments"),
            "halt.gh_json_lines": lambda: halt.gh_json_lines("api", "repos/o/r/issues/5/comments"),
            "follow_ups.api_list": lambda: follow_ups.api_list("t", "repos/o/r/issues/5/comments"),
            "split_parts.api_list": lambda: split_parts.api_list("t", "repos/o/r/issues/5/comments"),
            "improve_harvest.GhApi.list": lambda: improve_harvest.GhApi("t").list("repos/o/r/issues/5/comments"),
            "open_work.pr_comments": lambda: open_work.pr_comments("o/r", 5),
        }
        for name, read in readers.items():
            with self.subTest(reader=name):
                self.assertEqual(read(), [PERSON, APP_COMMENT])
        # resolve_notice.records keeps the App's resolve records: the person's comment no longer fails the read.
        self.assertEqual(resolve_notice.records(5, APP_ID), [RECORD])


# Where splitlines() may still read JSON lines, and why: the production broker's operation package, whose installed
# bytes are in every gate request's digest (gates.ops_digest), so a change to it refuses gates until the broker is
# set up again (README § Production gates, step 8). Fold the fix in at the package's next change.
ALLOWED = {
    # The PR's comments, saved from gh by the gate workflows: a comment holding U+2028 fails the read (closed: the
    # revise gate reads the tracker and the gate state itself, through json_lines).
    ("gates.py", "_ndjson"),
    # A receipt's last line: the broker writes it with json.dumps, ASCII only.
    ("gates.py", "cli"),
    # The broker's own ledger, which it writes with json.dumps, ASCII only. A project without a production tier has
    # no such file.
    ("production/factory_op.py", "ledger_entries"),
}

# Where a script's Python may call splitlines() on text that isn't JSON lines, by the line's whole text: the
# factory-broker bundle's setup reads the tier's production.conf (KEY=value lines) and nft's ruleset as text. Nothing
# checks they're still there: a project with a broker of its own (the incubator) keeps its own setup-production.sh,
# and an entry excuses only its exact line.
SCRIPT_LINES_ALLOWED = {
    ("factory/host/setup-production.sh", "for n, line in enumerate(text.splitlines(), 1):"),
    ("factory/host/setup-production.sh", "for line in raw.splitlines():"),
}


def splitlines_call(node):
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "splitlines"
               for n in ast.walk(node))


def json_loads_call(node):
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "loads"
               and isinstance(n.func.value, ast.Name) and n.func.value.id == "json" for n in ast.walk(node))


def json_over_splitlines(tree):
    """(line, enclosing function) of each JSON read over splitlines(): a loop or comprehension over a splitlines() call
    whose body parses JSON, or json.loads() of a piece of one."""
    found = []

    def visit(node, function):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            body = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
            if any(splitlines_call(g.iter) for g in node.generators) and any(json_loads_call(b) for b in body):
                found.append((node.lineno, function))
        if isinstance(node, ast.For) and splitlines_call(node.iter) and any(json_loads_call(b) for b in node.body):
            found.append((node.lineno, function))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "loads"
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "json"
                and any(splitlines_call(a) for a in node.args)):
            found.append((node.lineno, function))
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    visit(tree, None)
    return found


class NoJsonOverSplitlines(unittest.TestCase):
    def test_the_rule_finds_each_shape(self):
        for source in ("[json.loads(l) for l in out.splitlines() if l]",
                       "for line in out.splitlines():\n    x = json.loads(line)",
                       "json.loads(text.splitlines()[-1])",
                       "{c['id']: c for c in (json.loads(l) for l in out.splitlines())}"):
            with self.subTest(source=source):
                self.assertTrue(json_over_splitlines(ast.parse(source)))
        self.assertFalse(json_over_splitlines(ast.parse("[l.strip() for l in text.splitlines()]\njson.loads(x)")))

    def test_no_factory_module_reads_json_over_splitlines(self):
        found = []
        for path in sorted(FACTORY.rglob("*.py")):
            rel = path.relative_to(FACTORY).as_posix()
            # Tests read what their own fakes wrote: the factory's and the broker bundle's (production/tests/).
            if "tests" in path.relative_to(FACTORY).parts:
                continue
            for line, function in json_over_splitlines(ast.parse(path.read_text(), str(path))):
                if (rel, function) not in ALLOWED:
                    found.append(f"{rel}:{line} ({function})")
        self.assertEqual(found, [], "read gh's or jq's JSON lines with json_lines.parse or json_lines.read")

    def test_the_allowed_ones_are_still_there(self):
        # An entry nothing matches any more is dropped, so it can't excuse a new reader. Not the broker's own module,
        # which a project writes (process/factory.md D4 rule 16): a project's may read its ledger some other way.
        for rel, function in ALLOWED:
            if rel.startswith("production/") or not (FACTORY / rel).is_file():
                continue
            with self.subTest(path=rel, function=function):
                hits = json_over_splitlines(ast.parse((FACTORY / rel).read_text()))
                self.assertIn(function, [f for _, f in hits])

    def scripts(self):
        """The factory's own shell scripts and workflows (a project's own workflows aren't its)."""
        return sorted([*(p for p in FACTORY.rglob("*.sh") if "tests" not in p.relative_to(FACTORY).parts),
                       *(FACTORY / "templates").glob("*.yml"), *(FACTORY.parent / "workflows").glob("factory-*.yml")])

    def test_no_factory_script_or_workflow_calls_splitlines(self):
        # Python inside a shell script or a workflow step (revise_gate.sh's gate-state reader was one).
        found = []
        for path in self.scripts():
            rel = path.relative_to(FACTORY.parent).as_posix()
            for n, line in enumerate(path.read_text().splitlines(), 1):
                if re.search(r"\.splitlines\(\)", line) and (rel, line.strip()) not in SCRIPT_LINES_ALLOWED:
                    found.append(f"{rel}:{n}")
        self.assertEqual(found, [], "read JSON lines there with json_lines.read")

    def test_every_thread_saved_for_gates_py_is_made_ascii(self):
        # Each `gh api .../comments --jq '.[]' > <file>.ndjson` a script or workflow saves and gives gates.py
        # (`--comments <file>`) is rewritten ASCII only on the lines that follow (json_lines.py ascii), so gates.py's
        # splitlines() reads it whole.
        saved = re.compile(r"--jq '\.\[\]' > (\S+\.ndjson\"?)")
        found, missing = 0, []
        for path in self.scripts():
            text = path.read_text()
            lines = text.splitlines()
            for n, line in enumerate(lines):
                m = saved.search(line)
                if m and re.search(r"--comments " + re.escape(m.group(1)), text):
                    found += 1
                    # Between the save and the next line that hands the file to gates.py (a function defined above
                    # it, revise_gate.sh's checkpoint, runs later: then the three lines that follow).
                    uses = [i for i in range(n + 1, len(lines)) if "--comments " + m.group(1) in lines[i]]
                    before = "\n".join(lines[n + 1:min(uses[0], n + 4) if uses else n + 4])
                    if not re.search(r"json_lines\.py\"? ascii " + re.escape(m.group(1)), before):
                        missing.append(f"{path.relative_to(FACTORY.parent).as_posix()}:{n + 1}")
        self.assertGreaterEqual(found, 9)
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
