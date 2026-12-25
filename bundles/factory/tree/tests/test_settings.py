"""Tests for settings.py and defaults.json: a project's factory.json over the bundle's defaults, key by key; a setting
missing from factory.json takes its default, a project's own value wins, and a setting with no default still refuses
to render; every default is used; host/setup.sh merges the same defaults; and a jq read of factory.json reads only
settings with no default."""

import contextlib
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import render  # noqa: E402
import settings  # noqa: E402

DEFAULTS = json.loads((FACTORY / "defaults.json").read_text())
SETUP = FACTORY / "host" / "setup.sh"
# What only a project or its organization has: the settings no default may supply.
OWN = {"app": {"user_id": 123456, "login": "other-factory[bot]"},
       "image": {"repository": "ghcr.io/other-org/job", "digest": "sha256:" + "b" * 64},
       "smoke": {"echo_host": "echo.other.example"},
       "stack": {"profile": "python-node", "python": "server", "node": "client", "env_file": "server/.env",
                 "database": "otherdb", "env": {}}}
PLANNING = {"database": {"host": "203.0.113.9", "port": 5433, "name": "otherdb", "user": "reader2", "local_port": 7432}}


def leaves(values, prefix=""):
    for key, value in values.items():
        if key.startswith("_"):
            continue
        if isinstance(value, dict):
            yield from leaves(value, f"{prefix}{key}.")
        else:
            yield f"{prefix}{key}"


class Merge(unittest.TestCase):
    def test_key_by_key_at_any_depth(self):
        base = {"a": {"b": 1, "c": {"d": 2, "e": 3}}, "f": 4}
        self.assertEqual(settings.merge(base, {"a": {"c": {"e": 30}}, "g": 5}),
                         {"a": {"b": 1, "c": {"d": 2, "e": 30}}, "f": 4, "g": 5})
        self.assertEqual(base, {"a": {"b": 1, "c": {"d": 2, "e": 3}}, "f": 4}, "the defaults aren't changed")

    def test_a_list_or_another_kind_replaces_the_default_whole(self):
        self.assertEqual(settings.merge({"a": [1, 2]}, {"a": [3]}), {"a": [3]})
        self.assertEqual(settings.merge({"a": {"b": 1}}, {"a": "x"}), {"a": "x"})
        self.assertEqual(settings.merge({"a": "x"}, {"a": {"b": 1}}), {"a": {"b": 1}})
        self.assertEqual(settings.merge({"a": "x"}, {"a": ""}), {"a": ""}, "an empty value is a value")


class Load(unittest.TestCase):
    def load(self, own):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "factory.json"
            path.write_text(json.dumps(own))
            return settings.load(path)

    def test_a_missing_setting_takes_its_default_and_a_projects_own_wins(self):
        values = self.load({**OWN, "runners": {"strict": "acme-strict"}, "limits": {"code_revisions": 7}})
        self.assertEqual(values["runners"]["strict"], "acme-strict")
        self.assertEqual(values["runners"]["planning"], DEFAULTS["runners"]["planning"])
        self.assertEqual(values["limits"], {**DEFAULTS["limits"], "code_revisions": 7})
        self.assertEqual(values["app"], OWN["app"])
        self.assertEqual(values["environments"], DEFAULTS["environments"])

    def test_without_defaults_json_it_reads_factory_json_alone(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(settings, "DEFAULTS", pathlib.Path(tmp) / "defaults.json"):
            self.assertEqual(self.load(OWN), OWN)

    def test_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "factory.json"
            path.write_text("[1]")
            with self.assertRaises(ValueError):
                settings.load(path)
            path.write_text("{")
            with self.assertRaises(ValueError):
                settings.load(path)
            with self.assertRaises(OSError):
                settings.load(pathlib.Path(tmp) / "missing.json")


class Command(unittest.TestCase):
    def run_settings(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = settings.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_get(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "factory.json"
            path.write_text(json.dumps(OWN))
            self.assertEqual(self.run_settings("get", "runners.strict", str(path)), (0, "factory\n", ""))
            self.assertEqual(self.run_settings("get", "app.user_id", str(path)), (0, "123456\n", ""))
            self.assertEqual(self.run_settings("get", "limits.agent_minutes", str(path))[:2],
                             (0, f"{DEFAULTS['limits']['agent_minutes']}\n"))
            code, out, err = self.run_settings("get", "release.branch", str(path))
            self.assertEqual((code, out), (1, ""))
            self.assertIn("release.branch isn't set", err)
            code, out, _ = self.run_settings("json", str(path))
            self.assertEqual((code, json.loads(out)), (0, settings.merge(DEFAULTS, OWN)))

    def test_usage(self):
        for args in ([], ["get"], ["set", "a"], ["get", "a", "b", "c"], ["json", "a", "b"]):
            with self.subTest(args=args):
                self.assertEqual(self.run_settings(*args)[0], 2)

    def test_isolated_from_the_command_line(self):
        r = subprocess.run([sys.executable, "-I", str(FACTORY / "settings.py"), "get", "runners.planning"],
                           capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (0, settings.load()["runners"]["planning"] + "\n"), r.stderr)


class Defaults(unittest.TestCase):
    def factory_dir(self, tmp, own):
        d = pathlib.Path(tmp)
        (d / "factory.json").write_text(json.dumps(own))
        (d / "planning.json").write_text(json.dumps(PLANNING))
        return d

    def test_a_project_without_the_defaulted_settings_renders_as_with_them(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            short = render.render_all(self.factory_dir(a, OWN), FACTORY / "templates")
            full = render.render_all(self.factory_dir(b, settings.merge(DEFAULTS, OWN)), FACTORY / "templates")
        self.assertEqual(short, full)

    def test_a_setting_with_no_default_still_refuses_to_render(self):
        for missing in ("app", "image", "stack"):
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as tmp:
                own = {k: v for k, v in OWN.items() if k != missing}
                with self.assertRaisesRegex(render.Invalid, rf"unknown setting %\{{{missing}\."):
                    render.render_all(self.factory_dir(tmp, own), FACTORY / "templates")

    def test_only_what_any_project_can_share_has_a_default(self):
        self.assertFalse(set(DEFAULTS) & {"app", "image", "stack", "review", "release", "browser",
                                          "evidence", "ci", "policy"})
        self.assertNotIn("echo_host", DEFAULTS.get("smoke", {}))
        self.assertNotIn("ci", DEFAULTS["runners"], "the CI tier is optional: without runners.ci a project has none")
        self.assertNotIn("command_minutes", DEFAULTS["limits"])

    def test_every_default_is_used(self):
        # By a template, or at run time: by host/setup.sh and bootstrap.py (the runner groups), and by approval_text.py
        # (who makes a production change the runner doesn't) and external_review.py.
        values, used = settings.merge(DEFAULTS, {**OWN, "planning": PLANNING}), set()
        for template in sorted((FACTORY / "templates").glob("factory-*.yml")):
            render.render(template.read_text(), values, used)
        unused = [k for k in leaves(DEFAULTS) if k not in used
                  and not k.startswith(("runners.groups.", "production.operator.", "external_review."))]
        self.assertEqual(unused, [])

    def test_the_runner_groups_match_bootstraps(self):
        import bootstrap
        self.assertEqual(DEFAULTS["runners"]["groups"], {"shared": bootstrap.SHARED_GROUP, "ci": bootstrap.CI_GROUP})


class HostSetup(unittest.TestCase):
    """host/setup.sh merges the same defaults.json (it's bash, so it can't import settings.py)."""

    def print_settings(self, own, defaults=None):
        with tempfile.TemporaryDirectory() as tmp:
            conf, cfg = pathlib.Path(tmp) / "host.conf", pathlib.Path(tmp) / "factory.json"
            conf.write_text("FACTORY_ORG=acme\n")
            cfg.write_text(json.dumps(own))
            env = {**os.environ, "HOST_CONF": str(conf), "FACTORY_JSON": str(cfg), "TIER": "strict"}
            if defaults is not None:
                env["DEFAULTS_JSON"] = str(pathlib.Path(tmp) / "defaults.json")
                if defaults:
                    (pathlib.Path(tmp) / "defaults.json").write_text(json.dumps(defaults))
            r = subprocess.run(["bash", str(SETUP), "--print-settings"], capture_output=True, text=True, env=env)
        return r.returncode, dict(line.split("=", 1) for line in r.stdout.splitlines()), r.stderr

    def test_a_label_and_group_missing_from_factory_json_take_the_defaults(self):
        code, s, err = self.print_settings({})
        self.assertEqual(code, 0, err)
        self.assertEqual((s["RUNNER_LABELS"], s["RUNNER_GROUP"]),
                         (DEFAULTS["runners"]["strict"], DEFAULTS["runners"]["groups"]["shared"]))

    def test_factory_jsons_own_win(self):
        code, s, err = self.print_settings({"runners": {"strict": "acme-strict", "groups": {"shared": "acme-pool"}}})
        self.assertEqual(code, 0, err)
        self.assertEqual((s["RUNNER_LABELS"], s["RUNNER_GROUP"]), ("acme-strict", "acme-pool"))

    def test_a_host_repository_without_defaults_json(self):
        code, s, err = self.print_settings({"runners": {"strict": "s"}}, defaults={})
        self.assertEqual((code, s["RUNNER_LABELS"], s["RUNNER_GROUP"]), (0, "s", "factory-pool"), err)
        code, _, err = self.print_settings({}, defaults={})
        self.assertEqual(code, 1)
        self.assertIn("KeyError: 'runners'", err, "no label at all: refused, as before defaults.json")

    def test_setup_checks_the_defaults_it_reads(self):
        # As root, setup reads the checkout's defaults.json, which must be the default branch's like its other files.
        text = SETUP.read_text()
        self.assertIn("':/.github/factory/defaults.json'", text)
        self.assertIn("overridden=${FACTORY_JSON:-}${DEFAULTS_JSON:-}${HOST_CONF:-}", text)
        self.assertIn('[[ -z $overridden ]] || die', text)

    def test_the_same_merge_as_settings_py(self):
        script = re.search(r"^SETTINGS_PY='(.*?)'$", SETUP.read_text(), re.S | re.M).group(1)
        cases = [({"a": {"b": 1, "c": 2}, "d": [1]}, {"a": {"c": 3}, "d": [2], "e": "x"}),
                 ({"a": {"b": 1}}, {"a": "s"}), ({"a": "s"}, {"a": {"b": 1}})]
        for base, over in cases:
            with self.subTest(base=base, over=over), tempfile.TemporaryDirectory() as tmp:
                b, o = pathlib.Path(tmp) / "d.json", pathlib.Path(tmp) / "f.json"
                b.write_text(json.dumps(base))
                o.write_text(json.dumps(over))
                r = subprocess.run([sys.executable, "-I", "-c", script + "\nprint(json.dumps(values))", str(o), str(b)],
                                   capture_output=True, text=True)
                self.assertEqual(json.loads(r.stdout), settings.merge(base, over), r.stderr)


class JqReads(unittest.TestCase):
    """A step that reads factory.json with jq reads it alone, without the defaults: so it may read only settings
    that have none. A setting that gains a default moves its readers to settings.py first."""

    PATH = re.compile(r"(?<![\w\]\)])\.([a-z_]+(?:\.[a-z_]+)*)")

    def test_no_jq_read_of_a_defaulted_setting(self):
        files = [*FACTORY.glob("templates/*.yml"), *FACTORY.glob("*.sh"), *FACTORY.glob("host/*.sh"),
                 *FACTORY.glob("profiles/*/*")]
        defaulted = set(leaves(DEFAULTS)) | {k.rsplit(".", 1)[0] for k in leaves(DEFAULTS)} | set(DEFAULTS)
        seen = []
        for path in files:
            if not path.is_file():
                continue
            for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
                if "jq" not in line or "factory.json" not in line:
                    continue
                for key in self.PATH.findall(line.split("factory.json")[0]):
                    if key in ("json", "github", "github/factory") or key.endswith("json"):
                        continue
                    seen.append(key)
                    self.assertNotIn(key, defaulted, f"{path.relative_to(FACTORY)}:{n} reads {key} with jq, past its "
                                                     "default: read it with settings.py")
        self.assertIn("app.user_id", seen, "the scan finds the jq reads")


if __name__ == "__main__":
    unittest.main()
