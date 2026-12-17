"""A project's own CI checks (process/factory.md § Stack Profiles, Project gates): verify-gates runs factory.json's
stack.gates, which agent_job.sh workspace writes to verify.conf as gate= lines, and every profile's verify runs it as
its gates area, last in its default set when the project lists any. A migration that drops the area from a profile,
or stops reading the lines, fails here."""

import os
import pathlib
import shutil
import subprocess
import tempfile
import time
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
PROFILES = ("python-node", "python-uv-node", "dotnet-node", "django-node", "node-firebase")


class Runner(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        shutil.copy(FACTORY / "verify-gates", self.dir)
        self.work = self.dir / "work"
        self.work.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def conf(self, *gates, extra=""):
        (self.dir / "verify.conf").write_text("python=.\nnode=.\n" + extra + "".join(f"gate={g}\n" for g in gates))

    def run_gates(self, *args):
        return subprocess.run(["bash", str(self.dir / "verify-gates"), *args], capture_output=True, text=True,
                              cwd=self.work)

    def test_any(self):
        self.conf()
        self.assertEqual(self.run_gates("--any").returncode, 1)
        self.conf("true")
        self.assertEqual(self.run_gates("--any").returncode, 0)

    def test_none_listed_is_refused(self):
        self.conf()
        r = self.run_gates()
        self.assertEqual(r.returncode, 2)
        self.assertIn("stack.gates", r.stderr)

    def test_print_lists_each_and_runs_nothing(self):
        self.conf("touch ran", "node scripts/size.mjs --check")
        r = self.run_gates("--print")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), ["gate: touch ran", "gate: node scripts/size.mjs --check"])
        self.assertFalse((self.work / "ran").exists())

    def test_every_gate_runs_after_one_fails_from_the_current_directory(self):
        self.conf("touch first", "false", "touch third")
        r = self.run_gates()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertTrue((self.work / "first").exists())
        self.assertTrue((self.work / "third").exists())
        self.assertIn("verify: failed gate: false", r.stdout)
        self.assertTrue(r.stdout.startswith("note: "))

    def test_all_pass(self):
        self.conf("true", "touch done")
        r = self.run_gates()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("verify: passed: 2 gates", r.stdout)

    def test_a_line_that_isnt_a_plain_command_is_refused(self):
        for bad in ("echo hi; touch x", "echo $HOME", "cat < /etc/passwd", "echo `id`", "a" * 201, "echo 'q'"):
            with self.subTest(bad=bad):
                self.conf("true", bad)
                r = self.run_gates()
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertFalse((self.work / "x").exists())

    def test_a_gate_reads_no_stdin(self):
        # A gate that reads its stdin gets nothing, so it can't take the next gate's line.
        self.conf("cat", "touch after")
        r = self.run_gates()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue((self.work / "after").exists())

    def test_no_time_left_before_the_deadline_runs_nothing(self):
        self.conf("touch ran", extra=f"deadline={int(time.time()) + 60}\n")
        r = self.run_gates()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("not run: the run's time is spent", r.stdout)
        self.assertFalse((self.work / "ran").exists())


class Profiles(unittest.TestCase):
    """Each profile's verify: `gates` is an area, it runs verify-gates, and the default set ends with it only when the
    project lists a gate."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def setup_profile(self, profile):
        d = self.root / profile
        d.mkdir()
        shutil.copy(FACTORY / "profiles" / profile / "verify", d)
        shutil.copy(FACTORY / "verify-gates", d)
        return d

    def verify(self, d, *args):
        return subprocess.run(["bash", str(d / "verify"), *args], capture_output=True, text=True, cwd=d)

    def test_every_profile_has_the_area(self):
        for profile in PROFILES:
            text = (FACTORY / "profiles" / profile / "verify").read_text()
            with self.subTest(profile=profile):
                self.assertIn('"$here/verify-gates" --any 2> /dev/null && areas+=(gates)', text)
                self.assertIn('"$here/verify-gates"', text.replace('"$here/verify-gates" --any', ""))

    def test_simple_profiles_print_the_area_last_when_listed(self):
        for profile, conf in (("python-node", "python=api\nnode=web\n"), ("dotnet-node", "python=.\nnode=src/Web\n")):
            d = self.setup_profile(profile)
            with self.subTest(profile=profile):
                (d / "verify.conf").write_text(conf)
                labels = [ln.split(":", 1)[0] for ln in self.verify(d, "--print").stdout.splitlines()]
                self.assertNotIn("gates", labels)
                (d / "verify.conf").write_text(conf + "gate=true\n")
                r = self.verify(d, "--print")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout.splitlines()[-1], f"gates: {d}/verify-gates")
                r = self.verify(d, "--print", "gates")
                self.assertEqual(r.stdout.splitlines()[-1], f"gates: {d}/verify-gates")

    def test_python_uv_node_prints_the_area_last_when_listed(self):
        d = self.setup_profile("python-uv-node")
        (d / "api").mkdir()
        (d / "api/uv.lock").write_text("")
        (d / "api/pyproject.toml").write_text("")
        (d / "verify.conf").write_text("python=api\nnode=web\ndatabase=app\ngate=true\n")
        r = self.verify(d, "--print")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], f"gates: {d}/verify-gates")

    def test_a_profile_runs_the_gates_and_counts_a_failure(self):
        d = self.setup_profile("python-node")
        (d / "verify.conf").write_text("python=api\nnode=web\ngate=false\n")
        r = self.verify(d, "gates")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("verify: failed: gates", r.stdout)


if __name__ == "__main__":
    unittest.main()
