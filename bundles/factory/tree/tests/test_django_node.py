"""The django-node stack profile (profiles/django-node/): `record` (the Node roots, and each root's config pins and checks),
`verify` (with python_names.py's sys.path check), `install.sh` and the files the job image's checks read. test-services.sh and the Dockerfile need
root, Postgres 18 and the image's packages: they are proven in the job image (process/factory.md, Stack Profiles), not here."""

import json
import os
import pathlib
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

FACTORY = pathlib.Path(__file__).resolve().parents[1]
PROFILE = FACTORY / "profiles" / "django-node"


def write(path, text="", mode=None):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    if mode:
        path.chmod(mode)
    return path


def node_root(repo, name, deps=(), scripts=("build",), lock="pnpm-lock.yaml", files=()):
    d = pathlib.Path(repo) / name
    write(d / "package.json", json.dumps({"name": name, "scripts": {s: "x" for s in scripts},
                                          "devDependencies": {dep: "1" for dep in deps}}))
    if lock:
        write(d / lock, "lockfileVersion: '9.0'\n")
    for f in files:
        write(d / f)
    return d


class Repo(unittest.TestCase):
    """A Django project with two Node roots, and /opt/factory's record, node_configs.py, python_names.py and the names
    it recorded, beside each other."""

    def setUp(self):
        # What the job's workflow sets must not leak into a test through the machine running it (a factory job's own
        # unittest run has both).
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("BASH_MAX_TIMEOUT_MS", None)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.repo = self.root / "repo"
        self.opt = self.root / "opt"
        self.opt.mkdir()
        for src in (PROFILE / "record", FACTORY / "node_configs.py", FACTORY / "python_names.py", PROFILE / "verify",
                    PROFILE / "with-test-services"):
            shutil.copy(src, self.opt)
        self.names()
        write(self.repo / "api/manage.py")
        write(self.repo / "api/requirements.txt")
        node_root(self.repo, "app", ("eslint", "typescript", "vitest", "vite"), files=(
            "tsconfig.json", "eslint.config.js", "vite.config.ts"))
        node_root(self.repo, "web", ("eslint", "typescript", "vitest", "next"), files=(
            "tsconfig.json", "eslint.config.mjs", "vitest.config.ts", "next.config.ts"))

    def names(self, **keys):
        """The names agent_job.sh workspace records (python_names.py record), here written as the test needs them."""
        names = {"python": "3.10.0", "stdlib": sorted(sys.stdlib_module_names), "installed": ["django", "slack", "yaml"],
                 "namespace": ["nsx"], "base_modules": ["manage"], "base_dirs": ["proj"], **keys}
        (self.opt / "python-names.json").write_text(json.dumps(names))

    def record(self, *args, cwd=None):
        return subprocess.run([sys.executable, "-I", str(self.opt / "record"), *args], cwd=cwd or self.repo,
                              capture_output=True, text=True)

    def recorded(self, node="app"):
        r = self.record("record", node)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.splitlines()


class Record(Repo):
    def test_records_each_root_its_pins_and_the_checks_its_package_json_can_run(self):
        self.assertEqual(self.recorded(), [
            "node_roots=app web",
            "app:eslint_config=eslint.config.js", "app:vite_config=vite.config.ts", "app:vitest_config=vite.config.ts",
            "app:vitest_workspace=", "app:checks=eslint tsc vitest vite",
            "web:eslint_config=eslint.config.mjs", "web:vite_config=", "web:vitest_config=vitest.config.ts",
            "web:vitest_workspace=", "web:checks=eslint tsc vitest next"])

    def test_a_check_needs_its_dependency_and_a_build_script(self):
        # No build script: no build. No eslint, no TypeScript: neither check. Next wins over Vite, and Vite with no
        # recorded config isn't built.
        node_root(self.repo, "app", ("typescript", "vitest", "vite"), scripts=(), files=("vite.config.ts",))
        node_root(self.repo, "web", ("vitest", "next", "vite"), scripts=("build",))
        node_root(self.repo, "docs", ("vite",), scripts=("build",))
        lines = self.recorded()
        self.assertIn("app:checks=tsc vitest", lines)
        self.assertIn("web:checks=vitest next", lines)
        self.assertIn("docs:checks=", lines)

    def test_the_stack_s_node_directory_must_be_a_root(self):
        r = self.record("record", "api")
        self.assertEqual(r.returncode, 2)
        self.assertIn("api (stack.node) has no pnpm-lock.yaml", r.stderr)
        self.assertEqual(self.record("record", "../app").returncode, 2)

    def test_a_root_has_exactly_one_lockfile_and_it_is_pnpm_s(self):
        node_root(self.repo, "docs", lock="package-lock.json")
        r = self.record("record", "app")
        self.assertEqual(r.returncode, 2)
        self.assertIn("docs has a package.json and no pnpm-lock.yaml", r.stderr)
        write(self.repo / "docs/pnpm-lock.yaml")
        r = self.record("record", "app")
        self.assertEqual(r.returncode, 2)
        self.assertIn("exactly one lockfile", r.stderr)

    def test_a_directory_with_no_package_json_is_not_a_root_and_a_reserved_name_is_refused(self):
        write(self.repo / "docs/notes.md")
        write(self.repo / ".hidden/package.json", "{}")
        write(self.repo / "node_modules/x/package.json", "{}")
        self.assertEqual(self.recorded()[0], "node_roots=app web")
        node_root(self.repo, "django")
        r = self.record("record", "app")
        self.assertEqual(r.returncode, 2)
        self.assertIn("a name verify uses", r.stderr)

    def test_a_directory_name_that_could_inject_a_line_is_refused(self):
        node_root(self.repo, "a:b")
        self.assertEqual(self.record("record", "app").returncode, 2)

    def test_check_and_load_read_one_root_s_recorded_keys(self):
        conf = write(self.root / "verify.conf", "\n".join(self.recorded()) + "\n")
        self.assertEqual(self.record("check", "app", str(conf), "eslint", "vite", "vitest").returncode, 0)
        write(self.repo / "app/vitest.config.ts")  # now Vitest would load this, not vite.config.ts
        r = self.record("check", "app", str(conf), "vitest")
        self.assertEqual(r.returncode, 1)
        self.assertIn("vitest would load vitest.config.ts in app", r.stdout)
        self.assertEqual(self.record("check", "web", str(conf), "eslint", "vitest").returncode, 0)
        # A root with no recorded lines, and a name that isn't a directory, are refused.
        self.assertEqual(self.record("check", "docs", str(conf), "eslint").returncode, 2)
        self.assertEqual(self.record("check", "../app", str(conf), "eslint").returncode, 2)

    def test_load_reports_a_config_vite_cannot_load(self):
        conf = write(self.root / "verify.conf", "\n".join(self.recorded()) + "\n")
        r = self.record("load", "app", str(conf))
        if shutil.which("node") is None:
            self.skipTest("needs node")
        self.assertEqual(r.returncode, 1)  # no node_modules in the fixture: Vite isn't there to load it
        self.assertIn("Vite couldn't load vite.config.ts in app", r.stdout)

    def test_usage_on_anything_else(self):
        self.assertEqual(self.record().returncode, 2)
        # record has no sys.path command: verify runs python_names.py check against the names the job recorded.
        self.assertEqual(self.record("syspath", "api").returncode, 2)


class Syspath(Repo):
    """The sys.path check verify runs first (python_names.py check), against the names recorded in the image. The rule
    itself, and how the names are recorded, are test_python_names.py's."""

    def check(self):
        return subprocess.run([sys.executable, "-I", str(self.opt / "python_names.py"), "check", "api",
                               str(self.opt / "python-names.json")], cwd=self.repo, capture_output=True, text=True)

    def test_a_clean_directory_passes(self):
        write(self.repo / "api/proj/__init__.py")
        write(self.repo / "api/proj/json.py")  # inside a package: nothing to replace
        r = self.check()
        self.assertEqual((r.returncode, r.stdout), (0, "syspath-ok api\n"), r.stderr)

    def test_refuses_new_names_of_the_standard_library_installed_packages_and_namespace_packages(self):
        for path, why in (("api/json.py", "`json` from the standard library"),
                          ("api/logging/__init__.py", "`logging` from the standard library"),
                          ("api/yaml.py", "`yaml` from an installed package"),
                          ("api/nsx/sub/__init__.py", "the installed namespace package `nsx`")):
            with self.subTest(path=path):
                top = self.repo / "api" / path.split("/")[1]
                write(self.repo / path)
                r = self.check()
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(why, r.stdout)
                self.assertIn("Rename it, or leave the change to CD.", r.stdout)
                if top.is_dir():
                    shutil.rmtree(top)
                else:
                    top.unlink()

    def test_what_the_base_already_had_is_the_project_s_own(self):
        self.names(base_modules=["manage", "json"], base_dirs=["proj", "nsx"])
        write(self.repo / "api/json.py")
        write(self.repo / "api/nsx/x.py")
        self.assertEqual(self.check().returncode, 0)

    def test_an_init_added_to_a_namespace_directory_the_base_had_makes_it_a_module(self):
        self.names(base_dirs=["proj", "email"])
        write(self.repo / "api/email/notes.py")
        self.assertEqual(self.check().returncode, 0)
        write(self.repo / "api/email/__init__.py")
        self.assertIn("`email` from the standard library", self.check().stdout)

    def test_names_that_cannot_be_read_stop_it(self):
        (self.opt / "python-names.json").write_text("{not json")
        r = self.check()
        self.assertEqual(r.returncode, 2)
        self.assertIn("can't read the recorded Python names", r.stderr)


CONFIG = textwrap.dedent("""\
    python=api
    node=app
    database=app
    test_settings=proj.settings_test
    suite_minutes=30
    """)


class Verify(Repo):
    def setUp(self):
        super().setUp()
        self.conf = self.opt / "verify.conf"
        self.set_conf()

    def set_conf(self, head=CONFIG, roots=None):
        lines = roots if roots is not None else self.recorded()
        self.conf.write_text(head + "\n".join(lines) + "\n")

    def verify(self, *args, cwd=None):
        return subprocess.run(["bash", str(self.opt / "verify"), *args], cwd=cwd or self.repo, capture_output=True,
                              text=True)

    def commands(self, *args):
        r = self.verify("--print", *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertTrue(lines[0].startswith("note: "))
        return {line.split(": ", 1)[0]: line.split(": ", 1)[1] for line in lines[1:]}

    def test_print_shows_every_area_but_probe(self):
        self.with_deadline(3 * 3600)
        cmds = self.commands()
        self.assertEqual(list(cmds), ["django", "migrations", "app", "web"])
        py = f"/usr/local/bin/python3 -I {self.opt}/record"
        wrap = f"{self.opt}/with-test-services"
        check = f"/usr/local/bin/python3 -I {self.opt}/python_names.py check api {self.opt}/python-names.json"
        self.assertRegex(cmds["django"], re.escape(f"{check} && exec timeout -k 30 ") + r"\d+ " + re.escape(
            f"{wrap} bash -c 'cd api && python manage.py test --settings=proj.settings_test --noinput --parallel=1'"))
        self.assertEqual(cmds["app"], f"{py} check app {self.conf} eslint vitest vite && cd app"
                                      " && node_modules/.bin/eslint . --config eslint.config.js"
                                      " && node_modules/.bin/tsc --noEmit"
                                      " && node_modules/.bin/vitest run --config vite.config.ts"
                                      " && NODE_OPTIONS=--max-old-space-size=4096 node_modules/.bin/vite build --config vite.config.ts")
        self.assertEqual(cmds["web"], f"{py} check web {self.conf} eslint vitest && cd web"
                                      " && node_modules/.bin/eslint . --config eslint.config.mjs"
                                      " && node_modules/.bin/tsc --noEmit"
                                      " && node_modules/.bin/vitest run --config vitest.config.ts"
                                      " && NEXT_TELEMETRY_DISABLED=1 node_modules/.bin/next build")

    def test_next_build_gets_placeholders_for_the_names_the_example_lists_and_never_their_values(self):
        (self.repo / "web" / ".env.example").write_text(
            "PROJECT_ID=real-looking-value\n"
            "export API_VERSION=2025-03-04\n"
            "SITE_URL=https://example.com\n"
            "READ_TOKEN=s3cret-value\n"
            "ALREADY_SET=x\n"
            "NODE_OPTIONS=--require=evil\n"
            "LD_PRELOAD=evil.so\n"
            "PATH=/evil\n"
            "lower_case=x\n"
            "9LEADING_DIGIT=x\n"
            "BAD NAME=x\n"
            "# COMMENTED=x\n")
        env = {**os.environ, "ALREADY_SET": "kept"}
        r = subprocess.run(["bash", str(self.opt / "verify"), "--print", "web"], cwd=self.repo, capture_output=True,
                           text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        cmd = [x for x in r.stdout.splitlines() if x.startswith("web: ")][0]
        self.assertIn(" && API_VERSION=2000-01-01 PROJECT_ID=placeholder READ_TOKEN=placeholder "
                      "SITE_URL=http://localhost NEXT_TELEMETRY_DISABLED=1 ", cmd)
        for absent in ("real-looking-value", "example.com", "s3cret", "ALREADY_SET", "evil", "lower_case",
                       "LEADING_DIGIT", "BAD", "COMMENTED", "2025-03-04"):
            self.assertNotIn(absent, cmd)

    def test_django_runs_serial_and_takes_labels(self):
        cmd = self.commands("django", "shop.tests.test_x.Case.test_y", "shared", "shop/tests/test_z.py")["django"]
        self.assertTrue(cmd.endswith("--noinput --parallel=1 shop.tests.test_x.Case.test_y shared "
                                     "shop/tests/test_z.py'"), cmd)
        self.assertNotIn("PYTHONSAFEPATH", cmd)

    def test_labels_must_follow_django_and_stay_plain(self):
        for args in (["shop"], ["migrations", "shop"], ["django", "-v"], ["django", "../x"],
                     ["django", "a;b"], ["django", "a b;rm"], ["django", "$(x)"], ["django", "a'b"], ["django", "--help"]):
            with self.subTest(args=args):
                self.assertEqual(self.verify("--print", *args).returncode, 2)
        self.assertEqual(self.verify("--print", "django", "shop", "app").returncode, 0)

    def test_migrations_run_in_the_sandbox_after_the_guard_and_in_one_script(self):
        cmd = self.commands("migrations")["migrations"]
        self.assertTrue(cmd.startswith(f"/usr/local/bin/python3 -I {self.opt}/python_names.py check api "
                                       f"{self.opt}/python-names.json && {self.opt}/with-test-services bash -c "))
        self.assertNotIn("_shared", cmd)  # no project's aliases are named here: the settings are asked

    def test_probe_proves_the_database_the_toolchain_every_root_and_the_guard(self):
        cmd = self.commands("probe")["probe"]
        self.assertIn("python_names.py check api", cmd)
        self.assertIn("python manage.py migrate --plan --settings=proj.settings_test > /dev/null && echo db-ok", cmd)
        self.assertIn("(cd app && node_modules/.bin/tsc --version)", cmd)
        self.assertIn(f"record load app {self.conf} && ", cmd)
        self.assertIn(f"record load web {self.conf} && echo probe-ok", cmd)

    def test_the_areas_are_the_recorded_roots(self):
        node_root(self.repo, "docs", ("vitest",))
        self.set_conf()
        self.assertEqual(list(self.commands()), ["django", "migrations", "app", "docs", "web"])
        self.assertEqual(self.verify("--print", "nothing").returncode, 2)

    def test_a_pin_that_names_no_config_file_never_reaches_a_command_line(self):
        lines = self.recorded()
        for bad in ("app:eslint_config=x;touch y", "app:vite_config=$(id)", "app:checks=eslint;rm", "app:checks=nope",
                    "node_roots=app web;x", "node_roots=../x", "test_settings=a;b", "database=Bad-Name", "python=../x",
                    "node=/abs", "web:eslint_config=a b", "deadline=soon", "deadline=12"):
            with self.subTest(bad=bad):
                key = bad.split("=", 1)[0]
                self.set_conf(roots=[ln for ln in lines if not ln.startswith(key + "=")] + [bad])
                r = self.verify("--print")
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn("can't use safely", r.stderr)

    def test_a_second_line_for_a_key_is_refused(self):
        for dup in ("database=other", "test_settings=a.b", "suite_minutes=9", "node_roots=app", "app:checks=tsc",
                    "deadline=1800000000"):
            with self.subTest(dup=dup):
                self.set_conf(roots=[ln for ln in self.recorded() if not ln.startswith("deadline=")]
                              + ["deadline=1800000000", dup])
                r = self.verify("--print")
                self.assertEqual(r.returncode, 2)
                self.assertIn("a second", r.stderr)

    def test_missing_lines_fail_with_the_name_of_the_setting(self):
        for head, message in (("python=api\nnode=app\ntest_settings=proj.settings_test\n", "no database="),
                              ("python=api\nnode=app\ndatabase=app\n", "set stack.test_settings"),
                              ("node=app\ndatabase=app\ntest_settings=a.b\n", "no python or node directory")):
            with self.subTest(message=message):
                self.set_conf(head=head)
                r = self.verify("--print")
                self.assertEqual(r.returncode, 2)
                self.assertIn(message, r.stderr)
        self.set_conf(roots=[])
        self.assertIn("no node_roots=", self.verify("--print").stderr)
        self.set_conf(roots=[ln for ln in self.recorded() if not ln.startswith("web:checks=")])
        r = self.verify("--print")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no web:checks= line", r.stderr)
        self.conf.unlink()
        self.assertEqual(self.verify("--print").returncode, 2)

    def test_a_root_with_nothing_to_run_fails_naming_it(self):
        lines = [ln.replace("web:checks=eslint tsc vitest next", "web:checks=") for ln in self.recorded()]
        self.set_conf(roots=lines)
        r = self.verify("--print", "web")
        self.assertEqual(r.returncode, 2)
        self.assertIn("web has no check to run", r.stderr)

    def test_runs_every_area_asked_for_and_reports_the_failures(self):
        # A wrapper that runs its command, a manage.py that fails and no node_modules, so each area fails.
        write(self.opt / "with-test-services", '#!/usr/bin/env bash\nexec "$@"\n', 0o755)
        write(self.repo / "api/manage.py", "raise SystemExit(1)\n")
        write(self.root / "bin/timeout", '#!/usr/bin/env bash\nshift 3\n"$@"\n', 0o755)
        r = subprocess.run(["bash", str(self.opt / "verify"), "django", "shop", "app"], cwd=self.repo,
                           capture_output=True, text=True,
                           env={**os.environ, "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("== verify django:", r.stdout)
        self.assertIn("== verify app:", r.stdout)
        self.assertIn("verify: failed: django app", r.stdout)

    # Behaviour: verify runs, with the tools it calls stood in for by scripts that log their arguments.
    def stubs(self, status_timeout=0, settings_lines=""):
        """A PATH of stand-ins, and verify's record interpreter pointed at the one running the tests (the image's
        /usr/local/bin/python3 isn't here). Returns the log file."""
        self.calls = self.root / "calls.log"
        bin_dir = self.root / "bin"
        log = f'echo "$(basename "$0") $*" >> {self.calls}\n'
        write(bin_dir / "python", f'#!/usr/bin/env bash\n{log}'
              'case "$*" in *"manage.py shell"*) cat "$SETTINGS_LINES" ;; *"manage.py test"*) sleep 1 ;; esac\n', 0o755)
        write(bin_dir / "timeout", f'#!/usr/bin/env bash\n{log}shift 3\n"$@"\nrc=$?\n[ -n "$FORCE_TIMEOUT" ] && exit $FORCE_TIMEOUT\nexit $rc\n', 0o755)
        write(bin_dir / "sleep", f'#!/usr/bin/env bash\n{log}[ "$1" = 1 ] && exec /bin/sleep 1\n', 0o755)
        for tool in ("dropdb", "createdb"):
            write(bin_dir / tool, f'#!/usr/bin/env bash\n{log}', 0o755)
        write(self.opt / "with-test-services", '#!/usr/bin/env bash\nexec "$@"\n', 0o755)
        verify = self.opt / "verify"
        verify.write_text(verify.read_text().replace("/usr/local/bin/python3", sys.executable))
        self.settings_lines = write(self.root / "settings.lines", settings_lines)
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "SETTINGS_LINES": str(self.settings_lines)}
        return self.calls

    def run_verify(self, *args, **env):
        return subprocess.run(["bash", str(self.opt / "verify"), *args], cwd=self.repo, capture_output=True, text=True,
                              env={**self.env, **env})

    def logged(self):
        return self.calls.read_text() if self.calls.exists() else ""

    def with_deadline(self, seconds_from_now, ceiling_ms=7200000):
        lines = [ln for ln in self.recorded() if not ln.startswith(("deadline=", "ceiling="))]
        self.set_conf(roots=lines + [f"deadline={int(time.time()) + seconds_from_now}", f"ceiling={ceiling_ms}"])

    def test_a_clean_run_prints_the_path_through_syspath_and_passes(self):
        self.stubs()
        r = self.run_verify("django", "shop.tests.test_x")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("syspath-ok api", r.stdout)
        self.assertIn("verify: passed: django", r.stdout)
        self.assertIn("python manage.py test --settings=proj.settings_test --noinput --parallel=1 shop.tests.test_x",
                      self.logged())

    def test_a_syspath_refusal_stops_the_django_run_and_the_migrations(self):
        self.stubs()
        write(self.repo / "api/json.py")
        for area in ("django", "migrations", "probe"):
            with self.subTest(area=area):
                r = self.run_verify(area, "shop") if area == "django" else self.run_verify(area)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("would replace `json` from the standard library", r.stdout)
                self.assertIn(f"verify: failed: {area}", r.stdout)
        self.assertNotIn("manage.py", self.logged())

    def test_the_failing_run_still_went_through_syspath(self):
        write(self.opt / "with-test-services", '#!/usr/bin/env bash\nexec "$@"\n', 0o755)
        verify = self.opt / "verify"
        verify.write_text(verify.read_text().replace("/usr/local/bin/python3", sys.executable))
        write(self.repo / "api/manage.py", "raise SystemExit(1)\n")
        write(self.root / "bin/timeout", '#!/usr/bin/env bash\nshift 3\n"$@"\n', 0o755)
        env = {**os.environ, "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}"}
        r = subprocess.run(["bash", str(verify), "django", "shop", "app"], cwd=self.repo, capture_output=True,
                           text=True, env=env)
        self.assertIn("syspath-ok api", r.stdout)
        self.assertIn("verify: failed: django app", r.stdout)

    def test_an_area_that_cannot_be_built_fails_before_any_runs(self):
        self.stubs()
        self.set_conf(roots=[ln for ln in self.recorded() if not ln.startswith("web:checks=")])
        r = self.run_verify("django", "shop", "web")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.logged(), "")

    def cap(self):
        return int(re.search(r"timeout -k 30 (\d+) ", self.logged()).group(1))

    def test_every_django_run_is_capped_at_the_time_left_before_the_deadline(self):
        self.stubs()
        self.with_deadline(3600)
        for args in (("django", "shop"), ("django",)):
            with self.subTest(args=args):
                self.calls.unlink(missing_ok=True)
                r = self.run_verify(*args)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertLessEqual(abs(self.cap() - (3600 - 25 * 60)), 5)

    def test_the_cap_never_passes_the_recorded_ceiling_less_two_minutes(self):
        self.stubs()
        for ceiling_ms in (7200000, 3600000, 900000):
            with self.subTest(ceiling_ms=ceiling_ms):
                self.with_deadline(5 * 3600, ceiling_ms)
                self.calls.unlink(missing_ok=True)
                self.assertEqual(self.run_verify("django", "shop").returncode, 0)
                self.assertEqual(self.cap(), ceiling_ms // 1000 - 120)

    def test_the_ceiling_is_read_from_the_conf_and_never_from_the_agent_s_environment(self):
        self.stubs()
        self.with_deadline(5 * 3600, 3600000)
        self.assertEqual(self.run_verify("django", "shop", BASH_MAX_TIMEOUT_MS="99999999").returncode, 0)
        self.assertEqual(self.cap(), 3600 - 120)

    def test_without_a_ceiling_line_the_default_applies_and_a_junk_one_is_refused(self):
        self.stubs()
        self.set_conf(roots=[ln for ln in self.recorded() if not ln.startswith(("deadline=", "ceiling="))]
                      + [f"deadline={int(time.time()) + 5 * 3600}"])
        self.assertEqual(self.run_verify("django", "shop").returncode, 0)
        self.assertEqual(self.cap(), 600 - 120)
        for bad in ("ceiling=0", "ceiling=abc", "ceiling=0600000", "ceiling=-5", "ceiling=12345678901"):
            with self.subTest(bad=bad):
                self.set_conf(roots=[ln for ln in self.recorded() if not ln.startswith("ceiling=")] + [bad])
                self.assertEqual(self.run_verify("django", "shop").returncode, 2)

    def test_the_full_suite_s_floor_is_the_suite_s_own_time_and_unknown_means_refused(self):
        self.stubs()
        self.set_conf(head=CONFIG.replace("suite_minutes=30", "suite_minutes=55"),
                      roots=self.recorded() + [f"deadline={int(time.time()) + 25 * 60 + 55 * 60 - 20}", "ceiling=7200000"])
        r = self.run_verify("django")
        self.assertEqual(r.returncode, 1)
        self.assertIn("under the 55 the full suite needs", r.stderr)
        self.set_conf(head=CONFIG.replace("suite_minutes=30\n", ""),
                      roots=self.recorded() + [f"deadline={int(time.time()) + 5 * 3600}", "ceiling=7200000"])
        r = self.run_verify("django")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no suite_minutes= line (factory.json's stack.suite_minutes", r.stderr)
        self.assertNotIn("manage.py test", self.logged())
        self.assertEqual(self.run_verify("django", "shop").returncode, 0)  # a labelled run doesn't need it

    def test_a_suite_time_that_isn_t_minutes_is_refused_as_a_line(self):
        for bad in ("suite_minutes=0", "suite_minutes=1000", "suite_minutes=abc", "suite_minutes=055"):
            with self.subTest(bad=bad):
                self.set_conf(head=CONFIG.replace("suite_minutes=30", bad))
                self.assertEqual(self.verify("--print", "django", "shop").returncode, 2)

    def test_a_run_is_refused_under_its_floor_and_nothing_runs(self):
        self.stubs()
        # A labelled run needs three minutes, the full suite thirty, after the 25 kept for packaging.
        for label, floor, args in (("labelled", 180, ("django", "shop")), ("full", 1800, ("django",))):
            with self.subTest(run=label):
                self.with_deadline(25 * 60 + floor - 20)
                r = self.run_verify(*args)
                self.assertEqual(r.returncode, 1)
                self.assertIn("verify: django not started: ", r.stderr)
                self.assertIn("verify: failed: django", r.stdout)
                self.assertNotIn("passed", r.stdout)
                self.assertEqual(self.logged(), "")
                self.with_deadline(25 * 60 + floor + 20)
                self.assertEqual(self.run_verify(*args).returncode, 0)
                self.calls.unlink()

    def test_without_a_deadline_the_full_suite_is_refused_and_a_labelled_run_is_capped_by_the_ceiling(self):
        self.stubs()
        self.set_conf(roots=[ln for ln in self.recorded() if not ln.startswith(("deadline=", "ceiling="))] + ["ceiling=7200000"])
        r = self.run_verify("django")
        self.assertEqual(r.returncode, 1)
        self.assertIn("has no deadline= line", r.stderr)
        self.assertEqual(self.logged(), "")
        r = self.run_verify("django", "shop")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.cap(), 7200 - 120)

    def test_a_deadline_with_a_leading_zero_or_junk_is_refused_as_a_line(self):
        self.stubs()
        for bad in ("deadline=0123456789", "deadline=12345678", "deadline=1e9", "deadline=-1800000000"):
            with self.subTest(bad=bad):
                self.set_conf(roots=[ln for ln in self.recorded() if not ln.startswith("deadline=")] + [bad])
                self.assertEqual(self.run_verify("django", "shop").returncode, 2)

    def test_a_run_the_cap_killed_waits_for_the_redis_claim_and_says_why(self):
        self.stubs()
        self.with_deadline(3 * 3600)
        for code in ("124", "137"):
            with self.subTest(code=code):
                self.calls.unlink(missing_ok=True)
                r = self.run_verify("django", "shop", FORCE_TIMEOUT=code)
                self.assertEqual(r.returncode, 1)
                self.assertIn("sleep 65", self.logged())
                self.assertIn("killed (the time limit, or memory)", r.stderr)
        self.calls.unlink()
        self.assertEqual(self.run_verify("django", "shop").returncode, 0)
        self.assertNotIn("sleep 65", self.logged())

    def test_a_refused_area_means_no_passed_line(self):
        self.stubs()
        self.with_deadline(60)
        r = self.run_verify("django", "shop", "probe")
        self.assertNotIn("verify: passed", r.stdout)
        self.assertEqual(r.returncode, 1)

    def test_a_signal_to_verify_is_handed_to_the_run_and_verify_exits_143(self):
        self.stubs()
        self.with_deadline(3 * 3600)
        marker = self.root / "got-term"
        write(self.root / "bin/timeout", f'#!/usr/bin/env bash\ntrap "echo term > {marker}; exit 143" TERM\n/bin/sleep 30 >/dev/null 2>&1 &\nwait\n', 0o755)
        proc = subprocess.Popen(["bash", str(self.opt / "verify"), "django", "shop"], cwd=self.repo, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(3)
        proc.terminate()
        out, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 143, out + err)
        self.assertTrue(marker.exists())
        self.assertIn("stopped by a signal", err)

    def test_a_signal_stops_a_node_area_s_tools_and_what_they_started(self):
        # eslint stands in for any tool that starts a helper (next build's workers, vitest's); both must be gone.
        self.stubs()
        pidfile = self.root / "helper.pid"
        write(self.repo / "app/node_modules/.bin/eslint",
              f'#!/usr/bin/env bash\n/bin/sleep 60 >/dev/null 2>&1 &\necho $! > {pidfile}\nwait\n', 0o755)
        # Its own session, so that if verify ever stops giving areas their own group, the cleanup's group kill
        # lands on verify's group rather than on the test runner's.
        proc = subprocess.Popen(["bash", str(self.opt / "verify"), "app"], cwd=self.repo, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)

        def reap():
            # A failing run must leave no verify, eslint stub or sleep behind.
            if proc.poll() is None:
                proc.kill()
            if pidfile.exists() and pidfile.read_text().strip():
                try:
                    os.killpg(os.getpgid(int(pidfile.read_text())), signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
            proc.communicate()
        self.addCleanup(reap)
        for _ in range(100):
            if pidfile.exists() and pidfile.read_text().strip():
                break
            time.sleep(0.1)
        helper = int(pidfile.read_text())
        os.kill(helper, 0)  # running
        proc.terminate()
        proc.communicate(timeout=15)
        self.assertEqual(proc.returncode, 143)
        time.sleep(0.5)
        with self.assertRaises(ProcessLookupError):
            os.kill(helper, 0)

    def test_a_signal_during_the_redis_wait_ends_verify_at_once(self):
        self.stubs()
        self.with_deadline(3 * 3600)
        write(self.root / "bin/sleep", '#!/usr/bin/env bash\nexec /bin/sleep "$@"\n', 0o755)
        proc = subprocess.Popen(["bash", str(self.opt / "verify"), "django", "shop"], cwd=self.repo,
                                env={**self.env, "FORCE_TIMEOUT": "124"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True)
        time.sleep(4)  # past the run, into the 65 s wait
        sent = time.time()
        proc.terminate()
        out, err = proc.communicate(timeout=15)
        self.assertEqual(proc.returncode, 143, out + err)
        self.assertLess(time.time() - sent, 6)
        self.assertIn("waiting 65 s", err)

    def test_print_shows_the_cap_or_refuses_it(self):
        self.with_deadline(3 * 3600)
        self.assertRegex(self.commands("django")["django"], r"python-names.json && exec timeout -k 30 \d+ ")
        self.with_deadline(60)
        self.assertIn("exec timeout -k 30 REFUSED ", self.commands("django")["django"])

    def test_the_note_says_the_full_suite_waits_for_its_time(self):
        self.set_conf(head=CONFIG.replace("suite_minutes=30\n", ""))
        note = self.verify("--print", "django", "shop").stdout.splitlines()[0]
        self.assertIn("the full suite is refused until factory.json's stack.suite_minutes is set", note)

    def test_the_timing_note_is_printed_on_every_run_and_holds_no_measurements(self):
        self.stubs()
        self.with_deadline(3 * 3600)
        r = self.run_verify("django", "shop")
        note = r.stdout.splitlines()[0]
        self.assertIn("7200000 for django", note)
        for part in ("600000 for migrations", "<module label>s", "needs 3 min of cap", "the full suite 30", "capped"):
            self.assertIn(part, note)
        self.assertNotIn("at most once", note)
        self.assertNotIn("CI", note)
        self.assertNotRegex(note, r"6,840|M4")

    def test_migrations_make_a_fresh_database_for_each_alias_the_settings_name(self):
        lines = ("noise from the settings\n"
                 "factory-db default app_migrations\n"
                 "factory-db shared app_migrations_shared\n"
                 "factory-db other_alias app_migrations_other\n")
        self.stubs(settings_lines=lines)
        r = self.run_verify("migrations")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        log = self.logged().splitlines()
        self.assertEqual([x for x in log if x.startswith(("dropdb", "createdb"))], [
            "dropdb --if-exists --force -h 127.0.0.1 -U app app_migrations",
            "createdb -h 127.0.0.1 -U app app_migrations",
            "dropdb --if-exists --force -h 127.0.0.1 -U app app_migrations_shared",
            "createdb -h 127.0.0.1 -U app app_migrations_shared",
            "dropdb --if-exists --force -h 127.0.0.1 -U app app_migrations_other",
            "createdb -h 127.0.0.1 -U app app_migrations_other"])
        self.assertEqual([x for x in log if "manage.py migrate" in x], [
            "python manage.py migrate --noinput --settings=proj.settings_test",
            "python manage.py migrate --noinput --database=shared --settings=proj.settings_test",
            "python manage.py migrate --noinput --database=other_alias --settings=proj.settings_test"])
        self.assertTrue(log[-1].startswith("python manage.py makemigrations --check --dry-run"))

    def test_migrations_fail_naming_an_alias_whose_database_does_not_derive_from_postgres_db(self):
        for lines, named in (("factory-db default app_migrations\nfactory-db evil production\n", "evil(production)"),
                             ("factory-db default app\n", "default(app)"),
                             ("factory-db default app_migrations\nfactory-db slack app_migrations_x; rm\n", "slack(app_migrations_x; rm)")):
            with self.subTest(lines=lines):
                self.stubs(settings_lines=lines)
                self.calls.unlink(missing_ok=True)
                r = self.run_verify("migrations")
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn(named, r.stderr)
                self.assertEqual([x for x in self.logged().splitlines() if x.startswith(("dropdb", "createdb"))], [])
                self.assertNotIn("manage.py migrate", self.logged())

    def test_migrations_need_a_default_alias_and_at_least_one_database(self):
        for lines in ("", "factory-db shared app_migrations_shared\n"):
            with self.subTest(lines=lines):
                self.stubs(settings_lines=lines)
                self.calls.unlink(missing_ok=True)
                r = self.run_verify("migrations")
                self.assertEqual(r.returncode, 1)
                self.assertIn("no default database alias", r.stderr)
                self.assertEqual([x for x in self.logged().splitlines() if x.startswith(("dropdb", "createdb"))], [])

    def test_the_example_s_names_are_read_from_crlf_and_indented_lines(self):
        (self.repo / "web/.env.example").write_bytes(b"  PROJECT_ID=a\r\n\tREAD_TOKEN=b\r\nexport  SITE_URL=c\r\nGIT_DIR=x\r\n"
                                                     b"XDG_HOME=x\r\nSSL_CERT_FILE=x\r\nTMPDIR=x\r\nOPENSSL_CONF=x\r\n")
        cmd = self.commands("web")["web"]
        self.assertIn(" && PROJECT_ID=placeholder READ_TOKEN=placeholder SITE_URL=http://localhost "
                      "NEXT_TELEMETRY_DISABLED=1 ", cmd)
        for skipped in ("GIT_DIR", "XDG_HOME", "SSL_CERT_FILE", "TMPDIR", "OPENSSL_CONF"):
            self.assertNotIn(skipped, cmd)

    def test_no_pin_for_eslint_above_the_root(self):
        lines = [ln.replace("app:eslint_config=eslint.config.js", "app:eslint_config=../eslint.config.js")
                 for ln in self.recorded()]
        self.set_conf(roots=lines)
        self.assertNotIn("--config eslint.config.js", self.commands("app")["app"])
        self.assertNotIn("--config ../eslint.config.js", self.commands("app")["app"])


class Install(Repo):
    """install.sh with pip and pnpm stood in for by scripts that log their arguments and the directory they ran in."""

    def setUp(self):
        super().setUp()
        self.bin = self.root / "bin"
        self.log = self.root / "calls.log"
        self.workspace = self.repo.resolve()
        for tool in ("pip", "pnpm"):
            write(self.bin / tool, f'#!/usr/bin/env bash\nrel=${{PWD#{self.workspace}}}\necho "{tool} $* @ ${{rel#/}}" >> {self.log}\n',
                  0o755)

    def install(self, python_dir="api", node_dir="app"):
        env = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "GITHUB_WORKSPACE": str(self.workspace)}
        return subprocess.run(["bash", str(PROFILE / "install.sh"), python_dir, node_dir], cwd=self.repo, env=env,
                              capture_output=True, text=True)

    def test_installs_the_requirements_and_every_root_from_its_lockfile(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        store = f"--store-dir {self.workspace}/.factory/pnpm-store"
        self.assertEqual(self.log.read_text().splitlines(), [
            "pip install --quiet --no-cache-dir --root-user-action=ignore -r api/requirements.txt @ ",
            "pip freeze @ ",
            f"pnpm install --frozen-lockfile {store} --reporter=append-only @ app",
            f"pnpm install --frozen-lockfile {store} --reporter=append-only @ web"])

    def test_refuses_what_it_cannot_install_before_installing_anything(self):
        (self.repo / "api/manage.py").unlink()
        r = self.install()
        self.assertEqual(r.returncode, 1)
        self.assertIn("no manage.py in api", r.stderr)
        write(self.repo / "api/manage.py")
        (self.repo / "api/requirements.txt").unlink()
        self.assertIn("no requirements.txt in api", self.install().stderr)
        write(self.repo / "api/requirements.txt")
        self.assertIn("stack.node", self.install(node_dir="api").stderr)
        (self.repo / "app/pnpm-lock.yaml").unlink()
        (self.repo / "web/pnpm-lock.yaml").unlink()
        self.assertIn("no top-level directory has a pnpm-lock.yaml", self.install().stderr)
        self.assertFalse(self.log.exists())

    def test_never_runs_the_project_s_code(self):
        text = (PROFILE / "install.sh").read_text()
        for forbidden in ("manage.py test", "manage.py migrate", "python manage", "import "):
            self.assertNotIn(forbidden, "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#")))


class Files(unittest.TestCase):
    def test_the_profile_has_the_six_required_files_and_record(self):
        # What git tracks (or would): a local __pycache__ from loading `record` isn't the profile's.
        listed = subprocess.run(["git", "ls-files", "-c", "-o", "--exclude-standard", "."], cwd=PROFILE,
                                capture_output=True, text=True)
        names = ({p.name for p in PROFILE.iterdir()} if listed.returncode
                 else {n for n in (line.split("/")[0] for line in listed.stdout.split()) if (PROFILE / n).exists()})
        self.assertEqual(names, {"Dockerfile", "install.sh", "services", "test-services.sh", "verify",
                                 "with-test-services", "record"})
        for name in ("install.sh", "test-services.sh", "verify", "with-test-services", "record"):
            self.assertTrue(os.stat(PROFILE / name).st_mode & stat.S_IXUSR, name)

    def test_test_services_start_what_the_project_s_settings_and_runner_read(self):
        text = (PROFILE / "test-services.sh").read_text()
        for name in ("POSTGRES_HOST=127.0.0.1", "POSTGRES_PORT=5432", "POSTGRES_DB=$db", "POSTGRES_USER=$db",
                     "POSTGRES_PASSWORD=", "REDIS_URL=redis://127.0.0.1:6379/0", "DJANGO_SECRET_KEY="):
            self.assertIn("\n" + name, text)
        # Serial runs only (RB18): the runner treats Redis as shared unless told, and the ephemeral line is deferred.
        self.assertNotIn("\nTEST_SERVICES_EPHEMERAL", text)
        self.assertIn("--databases 16", text)
        # pgvector in template1's own schema, resolvable by the role, with both fail-closed checks.
        for part in ("-d template1", "CREATE EXTENSION vector SCHEMA extensions", "GRANT USAGE ON SCHEMA extensions TO PUBLIC",
                     "search_path = \\\"\\$user\\\", public, extensions", "pgvector doesn't resolve for $db",
                     "owns the vector extension", "CREATE ROLE $db LOGIN CREATEDB", "/usr/lib/postgresql/18/bin"):
            self.assertIn(part, text)
        self.assertNotIn("SUPERUSER", text.replace("a superuser can run", ""))

    def test_the_dockerfile_pins_what_the_checks_assume(self):
        text = (PROFILE / "Dockerfile").read_text()
        for part in ("FROM python:3.10-slim-bookworm", "FROM node:22-bookworm-slim", "ge 22.22.2", "pnpm@10.33.0",
                     "postgresql-18 postgresql-18-pgvector", "ge '0.8.0'", "ge '5:7.0.15-1~deb12u6'",
                     "/opt/factory/mkcert", "sha256sum -c -", "mkcert-v1.4.4-linux-$arch"):
            self.assertIn(part, text)
        self.assertNotIn("corepack", text.replace("not corepack", ""))
        self.assertNotIn(":latest", text)


if __name__ == "__main__":
    unittest.main()
