"""python_names.py: the module names a profile's Python directory must not take, recorded in the job's image before the
agent starts, and the one rule the publish guard and verify apply to them."""

import json
import pathlib
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))
import python_names  # noqa: E402

NAMES = {"python": "3.10.0", "stdlib": {"email", "json", "logging", "_socket"} | python_names.CORE,
         "installed": {"yaml", "django"},
         "namespace": {"nsx"}, "base_modules": set(), "base_dirs": set()}


def why(path, base_modules=(), base_dirs=()):
    return python_names.refusal(path.split("/"), NAMES, set(base_modules), set(base_dirs))


class Rule(unittest.TestCase):
    def test_a_module_file_or_a_package_init_takes_its_name(self):
        for path, name in (("json.py", "json"), ("os.pyc", "os"), ("_socket.cpython-310-x86_64-linux-gnu.so", "_socket"),
                           ("email/__init__.py", "email"), ("logging/__init__.pyc", "logging")):
            with self.subTest(path=path):
                self.assertEqual(python_names.module_of(path.split("/")), name)
                self.assertIn(f"`{name}` from the standard library", why(path))

    def test_installed_names_and_namespace_packages(self):
        self.assertIn("`yaml` from an installed package", why("yaml.py"))
        self.assertIn("the installed namespace package `nsx`", why("nsx/sub/__init__.py"))
        self.assertIn("the installed namespace package `nsx`", why("nsx/notes.md"))

    def test_what_replaces_nothing(self):
        for path in ("email/x.py",  # no __init__: a namespace portion, which the real `email` outranks
                     "json/helpers/__init__.py", "json.md", "jsonx.py", "proj/json.py", "__init__.py", "manage.py",
                     "not-ident.py", "__pycache__/json.cpython-310.pyc", "yaml/x.py"):
            with self.subTest(path=path):
                self.assertIsNone(why(path))

    def test_the_base_s_own_modules_and_directories_are_never_refused(self):
        self.assertIsNone(why("json.py", base_modules=["json"]))
        self.assertIsNone(why("nsx/x.py", base_dirs=["nsx"]))
        # A directory the base had with no __init__ becomes a module when one is added: that is new.
        self.assertIn("`email`", why("email/__init__.py", base_dirs=["email"]))

    def test_base_names_from_paths(self):
        self.assertEqual(python_names.base_names(["manage.py", "proj/__init__.py", "proj/settings.py", "email/notes.py",
                                                  "README.md"]),
                         ({"manage", "proj"}, {"proj", "email"}))


class Load(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = pathlib.Path(self.tmp.name) / "names.json"

    def test_a_names_file_loads_as_sets(self):
        self.path.write_text(json.dumps({k: sorted(v) if isinstance(v, set) else v for k, v in NAMES.items()}))
        loaded = python_names.load(self.path)
        self.assertEqual(loaded["stdlib"], NAMES["stdlib"])
        self.assertEqual(loaded["installed"], NAMES["installed"])

    def test_nothing_is_added_so_the_guard_and_verify_agree(self):
        recorded = {k: sorted(v) if isinstance(v, set) else v for k, v in NAMES.items()}
        self.path.write_text(json.dumps(recorded))
        self.assertEqual(python_names.load(self.path)["stdlib"], NAMES["stdlib"])

    def test_a_standard_library_without_the_core_names_is_refused(self):
        for stdlib in ([], ["json"], sorted(python_names.CORE - {"os"})):
            with self.subTest(stdlib=stdlib):
                self.path.write_text(json.dumps({**{k: [] for k in python_names.KEYS}, "python": "3.10.0",
                                                 "stdlib": stdlib}))
                with self.assertRaisesRegex(python_names.Invalid, "isn't an interpreter's"):
                    python_names.load(self.path)

    def test_anything_else_is_refused(self):
        for text in ("{not json", "[]", json.dumps({"stdlib": []}),
                     json.dumps({**{k: [] for k in python_names.KEYS}, "installed": ["a b"]}),
                     json.dumps({**{k: [] for k in python_names.KEYS}, "namespace": "nsx"})):
            with self.subTest(text=text):
                self.path.write_text(text)
                with self.assertRaises(python_names.Invalid):
                    python_names.load(self.path)
        with self.assertRaises(python_names.Invalid):
            python_names.load(pathlib.Path(self.tmp.name) / "missing.json")


class Record(unittest.TestCase):
    """`record` in a checkout, with a site directory of the test's own on sys.path, so what is installed doesn't depend
    on the machine running it. Python 3.10's packages_distributions reads only top_level.txt, so a regression to it
    shows only on 3.10 (the job image's Python); test_claims_never_rest_on_packages_distributions catches it on any."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = pathlib.Path(self.tmp.name)
        self.site = root / "site"
        # nsx is a namespace package a distribution installed (its dist-info claims it); the stray_ ones are stray
        # directories some package left on the path, which no distribution claims.
        for path, text in (("regular/__init__.py", ""), ("single_module.py", ""), ("nsx/sub/__init__.py", ""),
                           ("not-ident/x.py", ""), ("stray_tests/x.py", ""), ("stray_include/y.h", ""),
                           ("nsx_dist-1.0.dist-info/METADATA", "Metadata-Version: 2.1\nName: nsx-dist\nVersion: 1.0\n"),
                           ("nsx_dist-1.0.dist-info/top_level.txt", "nsx\n"),
                           # A namespace package from a distribution with a RECORD and no top_level.txt (hatchling,
                           # flit, poetry-core and pdm write none), which Python 3.10's packages_distributions misses.
                           ("nsrec/trace/__init__.py", ""),
                           ("nsrec_dist-1.0.dist-info/METADATA", "Metadata-Version: 2.1\nName: nsrec-dist\nVersion: 1.0\n"),
                           ("nsrec_dist-1.0.dist-info/RECORD", "nsrec/trace/__init__.py,,\nnsrec_dist-1.0.dist-info/METADATA,,\n"
                                                               "nsrec_dist-1.0.dist-info/RECORD,,\n../../bin/nsrec-tool,,\n"),
                           # A PEP 561 stub-only distribution: it claims a directory no import statement can name.
                           ("django-stubs/__init__.pyi", ""),
                           ("django_stubs-1.0.dist-info/METADATA", "Metadata-Version: 2.1\nName: django-stubs\nVersion: 1.0\n"),
                           ("django_stubs-1.0.dist-info/top_level.txt", "django-stubs\n")):
            (self.site / path).parent.mkdir(parents=True, exist_ok=True)
            (self.site / path).write_text(text)
        self.repo = root / "repo"
        for path in ("api/manage.py", "api/proj/__init__.py", "api/email/notes.py", "web/page.ts", "json.py"):
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text("")
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@e"]
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=self.repo, check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True)
        subprocess.run([*git, "commit", "-q", "-m", "base"], cwd=self.repo, check=True)
        (self.repo / "api/added_after.py").write_text("")  # not committed: the base is HEAD

    def record(self, python_dir="api", isolated=True, cwd=None):
        code = textwrap.dedent(f"""\
            import runpy, sys
            sys.path.append({str(self.site)!r})
            sys.argv = ["python_names.py", "record", {python_dir!r}]
            runpy.run_path({str(FACTORY / "python_names.py")!r}, run_name="__main__")
            """)
        return subprocess.run([sys.executable, *(["-I"] if isolated else []), "-c", code], cwd=cwd or self.repo,
                              capture_output=True, text=True)

    def test_records_the_interpreter_s_names_and_the_base_s_own(self):
        r = self.record()
        self.assertEqual(r.returncode, 0, r.stderr)
        names = json.loads(r.stdout)
        self.assertEqual(set(names), set(python_names.KEYS))
        self.assertTrue({"json", "email", "os"} <= set(names["stdlib"]))
        self.assertTrue({"regular", "single_module", "nsx"} <= set(names["installed"]))
        self.assertNotIn("not-ident", names["installed"])
        self.assertIn("nsx", names["namespace"])
        self.assertIn("nsrec", names["namespace"])  # claimed by its RECORD alone, on any Python
        self.assertIn("nsrec", names["installed"])
        self.assertNotIn("regular", names["namespace"])
        # Names no host's own distribution claims, so the result doesn't depend on the machine (a host may well have a
        # distribution that ships a top-level `tests`).
        for stray in ("stray_tests", "stray_include", "django-stubs"):
            self.assertNotIn(stray, names["namespace"])
            self.assertNotIn(stray, names["installed"])
        # What record writes is always a file load reads: the guard and verify refuse everything when it isn't.
        path = self.repo.parent / "names.json"
        path.write_text(r.stdout)
        loaded = python_names.load(path)["namespace"]
        self.assertTrue({"nsx", "nsrec"} <= loaded)  # the host's own namespace packages may be there too
        self.assertFalse({"stray_tests", "stray_include", "django-stubs"} & loaded)
        self.assertEqual(names["base_modules"], ["manage", "proj"])
        self.assertEqual(names["base_dirs"], ["email", "proj"])

    def test_claims_never_rest_on_packages_distributions(self):
        # Version-independent: 3.11+'s packages_distributions reads RECORD too, so only this shows a return to it there.
        with mock.patch.object(sys, "path", [str(self.site)] + sys.path), \
                mock.patch.object(python_names.importlib.metadata, "packages_distributions", side_effect=AssertionError):
            claims = python_names.claimed()
        self.assertTrue({"nsx", "nsrec"} <= claims)
        self.assertNotIn("django-stubs", claims)

    def test_the_root_may_be_the_python_directory(self):
        names = json.loads(self.record(".").stdout)
        self.assertEqual(names["base_modules"], ["json"])
        self.assertEqual(names["base_dirs"], ["api", "web"])

    def test_it_runs_only_isolated_and_on_a_directory_of_the_checkout(self):
        # Not from the checkout itself: without -I its json.py would replace the json this module imports, which is the
        # point of the check.
        r = self.record(isolated=False, cwd=self.site)
        self.assertEqual(r.returncode, 2)
        self.assertIn("must run as python3 -I", r.stderr)
        for bad in ("/etc", "../x", "a b"):
            with self.subTest(bad=bad):
                self.assertEqual(self.record(bad).returncode, 2)


class Malformed(unittest.TestCase):
    """claimed() on distributions whose metadata Distribution.files would choke on (Python 3.10 raises TypeError or
    ValueError there), or that can't be read at all."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.site = pathlib.Path(self.tmp.name)

    def dist(self, name, record=b"", top_level=None):
        info = self.site / f"{name}-1.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n")
        (info / "RECORD").write_bytes(record)
        if top_level is not None:
            (info / "top_level.txt").write_bytes(top_level)
        return info

    def claimed(self):
        # The standard library stays (metadata parsing imports from it lazily); the host's installed packages don't.
        stdlib = [p for p in sys.path if p and "site-packages" not in p and "dist-packages" not in p]
        with mock.patch.object(sys, "path", [str(self.site)] + stdlib):
            return python_names.claimed()

    def test_rows_files_would_refuse_still_give_their_paths(self):
        self.dist("odd", b"\nodd_pkg/__init__.py,sha256=x,12,extra\nodd_mod.py,,not-a-number\na\x0cb_pkg/x.py,,\n"
                         b"/abs/elsewhere.py,,\n../../bin/tool,,\n")
        # The form feed splits no row: one path, whose first part isn't a name, so b_pkg isn't claimed.
        self.assertEqual(self.claimed(), {"odd_pkg", "odd_mod"})

    def test_a_quote_that_never_ends_is_refused_rather_than_swallowing_the_rows_after_it(self):
        self.dist("quoted", b"first_pkg/x.py,,\n\"odd/x.py,,\nlater_pkg/y.py,,\nlater_mod.py,,\n")
        with self.assertRaisesRegex(python_names.Invalid, "the distribution 'quoted'"):
            self.claimed()

    def test_an_egg_info_install_is_read_from_its_sources(self):
        info = self.site / "eggy-1.0-py3.10.egg-info"
        info.mkdir()
        (info / "PKG-INFO").write_text("Metadata-Version: 2.1\nName: eggy\nVersion: 1.0\n")
        (info / "SOURCES.txt").write_text("setup.py\neggy_pkg/__init__.py\neggy-1.0.egg-info/PKG-INFO\n")
        self.assertEqual(self.claimed(), {"setup", "eggy_pkg"})

    def test_a_record_or_top_level_that_isnt_utf8_is_refused_naming_the_distribution(self):
        for record, top_level in ((b"bad\xff/x.py,,\n", None), (b"ok/x.py,,\n", b"bad\xff\n")):
            with self.subTest(record=record, top_level=top_level):
                info = self.dist("broken", record, top_level)
                with self.assertRaisesRegex(python_names.Invalid, "the distribution 'broken'"):
                    self.claimed()
                for f in info.iterdir():
                    f.unlink()
                info.rmdir()

    def test_a_record_csv_refuses_is_refused_too(self):
        self.dist("x", b"x/y.py,,\n")
        with mock.patch.object(python_names.csv, "reader", side_effect=python_names.csv.Error("line contains NUL")):
            with self.assertRaisesRegex(python_names.Invalid, "line contains NUL"):
                self.claimed()


class Profiles(unittest.TestCase):
    """A profile opts in to the names check in two places, together: python_names.PROFILES, which the publish guard and
    agent_job.sh workspace read, and its verify, which runs the early check."""

    def test_every_profile_s_verify_runs_the_check_exactly_when_it_is_listed(self):
        for profile in sorted(p.name for p in (FACTORY / "profiles").iterdir() if p.is_dir()):
            with self.subTest(profile=profile):
                verify = (FACTORY / "profiles" / profile / "verify").read_text()
                self.assertEqual("-I $here/python_names.py check" in verify, profile in python_names.PROFILES)


class Check(unittest.TestCase):
    """`check`: verify's early look at the working tree, against a names file."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = pathlib.Path(self.tmp.name)
        self.names = root / "names.json"
        self.names.write_text(json.dumps({**{k: sorted(v) if isinstance(v, set) else v for k, v in NAMES.items()},
                                          "base_modules": ["manage"], "base_dirs": ["proj"]}))
        self.repo = root / "repo"
        (self.repo / "api/proj").mkdir(parents=True)
        (self.repo / "api/manage.py").write_text("")
        (self.repo / "api/proj/__init__.py").write_text("")

    def check(self):
        return subprocess.run([sys.executable, "-I", str(FACTORY / "python_names.py"), "check", "api", str(self.names)],
                              cwd=self.repo, capture_output=True, text=True)

    def test_a_clean_directory_passes_and_each_new_name_is_reported_once(self):
        r = self.check()
        self.assertEqual((r.returncode, r.stdout), (0, "syspath-ok api\n"))
        (self.repo / "api/json.py").write_text("")
        (self.repo / "api/nsx").mkdir()
        (self.repo / "api/nsx/a.py").write_text("")
        (self.repo / "api/nsx/b.py").write_text("")
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertEqual(len(r.stdout.splitlines()), 2, r.stdout)
        self.assertIn("api/json.py would replace `json` from the standard library", r.stdout)
        self.assertIn("installed namespace package `nsx`", r.stdout)

    def test_a_symlinked_directory_counts_as_the_directory(self):
        target = self.repo.parent / "elsewhere"
        target.mkdir()
        (target / "__init__.py").write_text("")
        (self.repo / "api/json").symlink_to(target, target_is_directory=True)
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("`json` from the standard library", r.stdout)

    def test_applies_names_the_profiles_that_need_the_names(self):
        for profile, answer in (("django-node", "yes"), ("python-node", "yes"), ("python-uv-node", "no"),
                                ("node-firebase", "no"), ("x", "no")):
            with self.subTest(profile=profile):
                r = subprocess.run([sys.executable, "-I", str(FACTORY / "python_names.py"), "applies", profile],
                                   capture_output=True, text=True)
                self.assertEqual((r.returncode, r.stdout), (0, answer + "\n"))

    def test_usage(self):
        self.assertEqual(subprocess.run([sys.executable, "-I", str(FACTORY / "python_names.py")], capture_output=True)
                         .returncode, 2)


if __name__ == "__main__":
    unittest.main()
