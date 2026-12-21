"""sandbox_check.py and sandbox_probe.py: the services factory-smoke's planning-sandbox job requires come from the stack
profile's `services` file (with the planning database's line added), not a fixed list, so a profile without Redis
passes on its Postgres alone; a missing or malformed list fails; the package registries must answer through the
sandbox's proxy; and every profile's list names only ports its with-test-services forwards."""

import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import sandbox_check as check  # noqa: E402
import sandbox_probe as probe  # noqa: E402

PROFILES = sorted(p for p in (FACTORY / "profiles").iterdir() if p.is_dir())
REGISTRIES = ["net https://pypi.org/simple/ 200", "net https://registry.npmjs.org/ 200"]


def services_file(text):
    d = tempfile.mkdtemp()
    path = pathlib.Path(d, "services")
    path.write_text(text)
    return str(path)


class Services(unittest.TestCase):
    def test_every_profile_lists_its_services_and_forwards_each_port(self):
        self.assertTrue(PROFILES)
        for profile in PROFILES:
            listed = check.read_services(str(profile / "services"))
            self.assertTrue(listed, f"{profile.name}: no services file, or a malformed one")
            forwarding = re.search(r"for p in ([0-9 ]+); do", (profile / "with-test-services").read_text())
            forwarded = {int(p) for p in forwarding[1].split()}
            for label, port in listed:
                self.assertIn(port, forwarded, f"{profile.name}: {label} ({port}) isn't forwarded to sandboxed Bash")

    def test_the_probe_and_the_check_read_a_list_alike(self):
        for text in ("db 5432\nredis 6379\n", "# comment\n\ndb 5432  # Postgres\n", "", "db 5432\nbad line\n",
                     "db 70000\n", "Db 5432\n", "db 5432\nplanning-db 6432\n"):
            path = services_file(text)
            self.assertEqual(check.read_services(path), probe.read_services(path), text)
        self.assertEqual(check.read_services(services_file("# none\n")), [])
        self.assertIsNone(check.read_services(services_file("db 5432\nbad line\n")))
        self.assertIsNone(check.read_services("/nonexistent/services"))

    def test_a_profile_without_redis_passes_on_its_postgres(self):
        lines = ["localsvc db connected", *REGISTRIES]
        self.assertEqual(check.judge_agent(lines, [("db", 5432)]), [])
        self.assertEqual(check.judge_agent(lines, [("db", 5432), ("redis", 6379)]), ["service unreachable: redis"])

    def test_every_listed_service_must_answer_the_planning_database_too(self):
        services = [("db", 5432), ("planning-db", 6432)]
        lines = ["localsvc db connected", "localsvc planning-db refused", *REGISTRIES]
        self.assertEqual(check.judge_agent(lines, services), ["service unreachable: planning-db"])
        self.assertEqual(check.judge_agent(["localsvc none", *REGISTRIES], []), [])

    def test_the_registries_must_answer_through_the_proxy(self):
        lines = ["localsvc db connected", "net https://pypi.org/simple/ 403", REGISTRIES[1]]
        self.assertEqual(check.judge_agent(lines, [("db", 5432)]),
                         ["package registry unreachable through the proxy: https://pypi.org/simple/ (403)"])
        self.assertEqual(check.judge_agent(["localsvc db connected", REGISTRIES[0]], [("db", 5432)]),
                         ["probe output has no line for https://registry.npmjs.org/"])
        # A later line can't overwrite a failure.
        self.assertTrue(check.judge_agent(lines + ["net https://pypi.org/simple/ 200"], [("db", 5432)]))

    def test_a_missing_or_malformed_list_fails_the_job(self):
        self.assertEqual(check.services_answered(["localsvc db connected"], None),
                         ["the services file is missing or malformed"])

    def test_main(self):
        services = services_file("db 5432\n")
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "agent.txt"
            out.write_text("\n".join(["localsvc db connected", *REGISTRIES, "end", "<sandbox_violations>x"]) + "\n")
            r = subprocess.run([sys.executable, "-I", str(FACTORY / "sandbox_check.py"), str(out), services],
                               capture_output=True, text=True, env={})
            self.assertEqual(r.returncode, 0, r.stdout)
            out.write_text("localsvc db connected\n")
            r = subprocess.run([sys.executable, "-I", str(FACTORY / "sandbox_check.py"), str(out), services],
                               capture_output=True, text=True, env={})
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn("::error::probe output is incomplete (no end marker)", r.stdout)
            self.assertIn("::error::probe output has no 'net' line", r.stdout)


if __name__ == "__main__":
    unittest.main()
