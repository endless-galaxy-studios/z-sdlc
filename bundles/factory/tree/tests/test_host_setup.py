"""host/setup.sh's settings: the runner labels from factory.json, this host's from host.conf, defaults for
the rest (--print-settings resolves them without root). The setup itself needs root, systemd and rootless
Docker on the host, so its parts that decide something (whether the checkout is current, the tier's owner, the apt
plan, the runner homes' base, the CI tier's GPUs and its job-started hook) are functions, run here on their own with
stand-ins for the system's tools; the rest of the CI tier's block is checked as text."""
import ipaddress
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "host" / "setup.sh"
PRELUDE = 'die() { printf "ERROR: %s\\n" "$*" >&2; exit 1; }\nlog() { :; }\n'


def function(name):
    """One function of setup.sh, as written there."""
    m = re.search(rf"^{name}\(\) {{\n.*?^}}\n", SCRIPT.read_text(), re.S | re.M)
    assert m, name
    return m.group(0)


class HostSettings(unittest.TestCase):
    def settings(self, host_conf="", tier="strict", factory=None):
        with tempfile.TemporaryDirectory() as tmp:
            conf, cfg = pathlib.Path(tmp) / "host.conf", pathlib.Path(tmp) / "factory.json"
            conf.write_text(host_conf)
            cfg.write_text(json.dumps(factory or {"runners": {"strict": "strict-pool", "planning": "plan-pool"}}))
            env = {**os.environ, "HOST_CONF": str(conf), "FACTORY_JSON": str(cfg), "TIER": tier}
            r = subprocess.run(["bash", str(SCRIPT), "--print-settings"], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            return dict(line.split("=", 1) for line in r.stdout.splitlines())

    def test_defaults(self):
        s = self.settings("FACTORY_ORG=acme\nRUNNER_NAME_PREFIX=box\n")
        self.assertEqual(s["RUNNER_URL"], "https://github.com/acme")
        self.assertEqual(s["RUNNER_GROUP"], "factory-pool")
        self.assertEqual(s["RUNNER_LABELS"], "strict-pool")
        self.assertEqual(s["RUNNER_HOME"], "/var/lib/factory/factory-runner")
        self.assertEqual((s["RUNNER_COUNT"], s["MEM_HIGH"], s["MEM_MAX"], s["CPU_QUOTA"]), ("3", "8G", "10G", "400%"))
        self.assertEqual(s["SLICE_TASKS"], "16384")
        self.assertEqual(s["RUNNER_NAMES"], "box-factory box-factory-2 box-factory-3")
        self.assertEqual((s["DB_PORT"], s["LAN_DNS"]), ("", ""))

    def test_the_planning_tier(self):
        s = self.settings("FACTORY_ORG=acme\nRUNNER_NAME_PREFIX=box\nPLANNING_DB_PORT=5433\n", tier="planning")
        self.assertEqual(s["RUNNER_LABELS"], "plan-pool")
        self.assertEqual(s["RUNNER_USER"], "factory-planner")
        self.assertEqual(s["DB_PORT"], "5433")
        self.assertEqual(s["DB_HOST"], "")
        self.assertEqual(s["RUNNER_NAMES"], "box-planner-1 box-planner-2")
        # Production on another machine: the exception names its one address.
        s = self.settings("FACTORY_ORG=acme\nPLANNING_DB_PORT=5432\nPLANNING_DB_HOST=203.0.113.7\n", tier="planning")
        self.assertEqual((s["DB_PORT"], s["DB_HOST"]), ("5432", "203.0.113.7"))
        # The strict tier never gets one.
        s = self.settings("FACTORY_ORG=acme\nPLANNING_DB_PORT=5432\nPLANNING_DB_HOST=203.0.113.7\n")
        self.assertEqual((s["DB_PORT"], s["DB_HOST"]), ("", ""))

    def test_a_remote_planning_database_is_one_address_with_a_port(self):
        for conf in ("PLANNING_DB_PORT=5432\nPLANNING_DB_HOST=db-host\n",
                     "PLANNING_DB_PORT=5432\nPLANNING_DB_HOST=203.0.113.300\n",
                     "PLANNING_DB_PORT=5432\nPLANNING_DB_HOST=10.0.0.1,10.0.0.2\n",
                     "PLANNING_DB_HOST=203.0.113.7\n"):
            with self.subTest(conf=conf), tempfile.TemporaryDirectory() as tmp:
                host_conf = pathlib.Path(tmp) / "host.conf"
                host_conf.write_text("FACTORY_ORG=acme\n" + conf)
                cfg = pathlib.Path(tmp) / "factory.json"
                cfg.write_text(json.dumps({"runners": {"strict": "strict-pool", "planning": "plan-pool"}}))
                r = subprocess.run(["bash", str(SCRIPT), "--print-settings"], capture_output=True, text=True,
                                   env={**os.environ, "HOST_CONF": str(host_conf), "FACTORY_JSON": str(cfg),
                                        "TIER": "planning"})
                self.assertEqual(r.returncode, 1)
                self.assertIn("PLANNING_DB_HOST must be one IPv4 address, with PLANNING_DB_PORT set", r.stderr)

    def test_the_strict_tiers_browser_host(self):
        # D6: the strict tier's one opening, the browser host's front-end ports on one address.
        s = self.settings("FACTORY_ORG=acme\nSTRICT_BROWSER_HOST=10.20.30.40\n")
        self.assertEqual((s["BROWSER_HOST"], s["BROWSER_PORTS"]), ("10.20.30.40", "3100-3199"))
        s = self.settings("FACTORY_ORG=acme\nSTRICT_BROWSER_HOST=10.20.30.40\nSTRICT_BROWSER_PORTS=3161\n")
        self.assertEqual(s["BROWSER_PORTS"], "3161")
        # Off by default, and never another tier's.
        self.assertEqual((self.settings("FACTORY_ORG=acme\n")["BROWSER_HOST"], self.settings("FACTORY_ORG=acme\n")["BROWSER_PORTS"]),
                         ("", ""))
        s = self.settings("FACTORY_ORG=acme\nSTRICT_BROWSER_HOST=10.20.30.40\n", tier="planning")
        self.assertEqual((s["BROWSER_HOST"], s["BROWSER_PORTS"]), ("", ""))

    def test_the_browser_host_is_one_address_and_its_ports_a_range(self):
        bad_host = "STRICT_BROWSER_HOST must be one private or tailnet IPv4 address"
        for conf, error in (("STRICT_BROWSER_HOST=browser-host\n", bad_host),
                            ("STRICT_BROWSER_HOST=10.20.30.300\n", bad_host),
                            ("STRICT_BROWSER_HOST=10.20.30.40,10.20.30.41\n", bad_host),
                            # Public: reached as the internet, so the firewall would never be the lock.
                            ("STRICT_BROWSER_HOST=203.0.113.9\n", bad_host),
                            # Loopback and the unspecified address: the opening would reach this host's own ports.
                            ("STRICT_BROWSER_HOST=127.0.0.1\n", bad_host),
                            ("STRICT_BROWSER_HOST=0.0.0.0\n", bad_host),
                            ("STRICT_BROWSER_HOST=10.20.30.40\nSTRICT_BROWSER_PORTS=' 3100'\n", "STRICT_BROWSER_PORTS must be"),
                            ("STRICT_BROWSER_HOST=10.20.30.40\nSTRICT_BROWSER_PORTS=3_100\n", "STRICT_BROWSER_PORTS must be"),
                            ("STRICT_BROWSER_HOST=10.20.30.40\nSTRICT_BROWSER_PORTS=22\n", "STRICT_BROWSER_PORTS must be"),
                            ("STRICT_BROWSER_HOST=10.20.30.40\nSTRICT_BROWSER_PORTS=3199-3100\n", "STRICT_BROWSER_PORTS must be"),
                            ("STRICT_BROWSER_HOST=10.20.30.40\nSTRICT_BROWSER_PORTS=2000-9000\n", "STRICT_BROWSER_PORTS must be"),
                            ("STRICT_BROWSER_HOST=10.20.30.40\nSTRICT_BROWSER_PORTS='3100 3101'\n", "STRICT_BROWSER_PORTS must be")):
            with self.subTest(conf=conf), tempfile.TemporaryDirectory() as tmp:
                host_conf = pathlib.Path(tmp) / "host.conf"
                host_conf.write_text("FACTORY_ORG=acme\n" + conf)
                cfg = pathlib.Path(tmp) / "factory.json"
                cfg.write_text(json.dumps({"runners": {"strict": "strict-pool", "planning": "plan-pool"}}))
                r = subprocess.run(["bash", str(SCRIPT), "--print-settings"], capture_output=True, text=True,
                                   env={**os.environ, "HOST_CONF": str(host_conf), "FACTORY_JSON": str(cfg), "TIER": "strict"})
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn(error, r.stderr)

    def test_the_browser_hosts_rule_comes_before_the_blocks(self):
        # The browser host is on a tailnet or LAN address, which the blocked set rejects: its accept rule must come first.
        text = SCRIPT.read_text()
        chain = re.search(r"^  chain runner_out \{\n(.*?)^  \}\n", text, re.S | re.M).group(1)
        lines = [l.strip() for l in chain.splitlines()]
        self.assertIn("$browser_rule", lines)
        self.assertLess(lines.index("$browser_rule"), lines.index('oifname "lo" counter reject comment "host-local services"'))
        self.assertLess(lines.index("$browser_rule"), lines.index("ip daddr @blocked4 counter reject"))
        self.assertIn('browser_rule="ip daddr $BROWSER_HOST tcp dport $BROWSER_PORTS counter accept', text)

    def test_the_ci_tier(self):
        runners = {"strict": "strict-pool", "planning": "plan-pool", "ci": "ci-pool"}
        s = self.settings("FACTORY_ORG=acme\nRUNNER_NAME_PREFIX=box\n", tier="ci", factory={"runners": runners})
        self.assertEqual((s["RUNNER_LABELS"], s["RUNNER_GROUP"]), ("ci-pool", "factory-ci"))
        self.assertEqual((s["RUNNER_USER"], s["RUNNER_UNIT"], s["FW_UNIT"], s["NFT_TABLE"], s["NFT_FILE"]),
                         ("factory-ci", "factory-ci", "factory-ci-firewall", "factory_ci", "/etc/factory-runner/ci-firewall.nft"))
        self.assertEqual((s["RUNNER_COUNT"], s["MEM_HIGH"], s["MEM_MAX"], s["CPU_QUOTA"], s["DB_PORT"]),
                         ("2", "14G", "16G", "800%", ""))
        self.assertEqual(s["RUNNER_NAMES"], "box-ci-1 box-ci-2")
        self.assertEqual(s["SLICE_TASKS"], "16384")
        # Registered runners: no registration App, and the jobs' caps are their workflows' (container.options), never
        # host settings. No CPU weight either: it would rank the CI user against other users only; the slice's
        # CPUQuota is the bound.
        for gone in ("CI_APP_CLIENT_ID", "CI_JOB_CPUS", "CI_JOB_MEMORY", "CI_JOB_PIDS", "CI_JOB_SHM", "CI_JOB_HOURS",
                     "CI_IDLE_HOURS", "CI_MIN_FREE_GB", "CPU_WEIGHT"):
            self.assertNotIn(gone, s)
        # host.conf's caps, factory.json's group, and a second organization's names.
        s = self.settings("FACTORY_ORG=other\nRUNNER_INSTANCE=other\nCI_RUNNERS=3\nCI_CPU_QUOTA=1200%\n", tier="ci",
                          factory={"runners": {**runners, "groups": {"shared": "other-pool", "ci": "other-ci"}}})
        self.assertEqual((s["RUNNER_COUNT"], s["CPU_QUOTA"], s["RUNNER_GROUP"]), ("3", "1200%", "other-ci"))
        self.assertEqual((s["RUNNER_USER"], s["FW_UNIT"], s["NFT_TABLE"]),
                         ("factory-ci-other", "factory-ci-firewall-other", "factory_ci_other"))
        # The other tiers keep the shared pool.
        self.assertEqual(self.settings("FACTORY_ORG=acme\n", factory={"runners": runners})["RUNNER_GROUP"], "factory-pool")

    def test_ci_job_gpus_is_off_by_default_and_listed_when_set(self):
        runners = {"strict": "s", "planning": "p", "ci": "ci-pool"}
        s = self.settings("FACTORY_ORG=acme\n", tier="ci", factory={"runners": runners})
        self.assertNotIn("CI_JOB_GPUS", s)
        s = self.settings("FACTORY_ORG=acme\nCI_JOB_GPUS=GPU-abc\n", tier="ci", factory={"runners": runners})
        self.assertEqual(s["CI_JOB_GPUS"], "GPU-abc")
        # No other tier has the setting.
        self.assertNotIn("CI_JOB_GPUS", self.settings("FACTORY_ORG=acme\nCI_JOB_GPUS=0\n", factory={"runners": runners}))

    def test_a_factory_json_from_before_the_ci_tier(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = pathlib.Path(tmp) / "factory.json"
            cfg.write_text(json.dumps({"runners": {"strict": "s", "planning": "p"}}))
            env = {**os.environ, "HOST_CONF": "/nonexistent", "FACTORY_JSON": str(cfg), "TIER": "ci"}
            r = subprocess.run(["bash", str(SCRIPT), "--print-settings"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("factory.json names no runner label of its own for the ci tier (runners.ci)", r.stderr)

    def test_a_tier_needs_a_label_of_its_own(self):
        # A runner with none of the factory's labels would take any job asking only for self-hosted.
        for label in (",", " , ", "", "self-hosted", "Self-Hosted, ,", "self-hosted,Linux,X64"):
            with self.subTest(label=label), tempfile.TemporaryDirectory() as tmp:
                conf, cfg = pathlib.Path(tmp) / "host.conf", pathlib.Path(tmp) / "factory.json"
                conf.write_text("FACTORY_ORG=acme\n")
                cfg.write_text(json.dumps({"runners": {"strict": label, "planning": "p"}}))
                r = subprocess.run(["bash", str(SCRIPT), "--print-settings"], capture_output=True, text=True,
                                   env={**os.environ, "HOST_CONF": str(conf), "FACTORY_JSON": str(cfg), "TIER": "strict"})
                self.assertEqual(r.returncode, 1)
                self.assertIn("names no runner label of its own for the strict tier", r.stderr)

    def test_host_conf_overrides(self):
        s = self.settings("FACTORY_ORG=acme\nRUNNER_HOME_BASE=/srv/f\nLAN_DNS=10.1.1.1\n"
                          "STRICT_RUNNERS=1\nSTRICT_MEMORY_HIGH=2G\nPROBE_PORTS=\"22 5432\"\n")
        self.assertEqual((s["RUNNER_HOME"], s["LAN_DNS"]), ("/srv/f/factory-runner", "10.1.1.1"))
        self.assertEqual((s["RUNNER_COUNT"], s["MEM_HIGH"], s["PROBE_PORTS"]), ("1", "2G", "22 5432"))

    def test_outside_a_checkout_the_org_is_unset(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = pathlib.Path(tmp) / "setup.sh"
            script.write_text(SCRIPT.read_text())
            (pathlib.Path(tmp) / "factory.json").write_text(json.dumps({"runners": {"strict": "s", "planning": "p"}}))
            env = {**os.environ, "HOST_CONF": "/nonexistent", "FACTORY_JSON": str(pathlib.Path(tmp) / "factory.json"),
                   "GIT_CEILING_DIRECTORIES": tmp}
            env.pop("FACTORY_ORG", None)
            r = subprocess.run(["bash", str(script), "--print-settings"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("FACTORY_ORG=\n", r.stdout)

    def test_a_second_organization_gets_its_own_names(self):
        first = self.settings("FACTORY_ORG=acme\nRUNNER_NAME_PREFIX=box\n")
        self.assertEqual((first["RUNNER_USER"], first["RUNNER_UNIT"], first["FW_UNIT"], first["NFT_TABLE"], first["NFT_FILE"]),
                         ("factory-runner", "factory-runner", "factory-firewall", "factory_runner",
                          "/etc/factory-runner/firewall.nft"))
        s = self.settings("FACTORY_ORG=other\nRUNNER_NAME_PREFIX=box\nRUNNER_INSTANCE=other\n")
        self.assertEqual((s["RUNNER_USER"], s["RUNNER_UNIT"], s["FW_UNIT"], s["NFT_TABLE"], s["NFT_FILE"]),
                         ("factory-runner-other", "factory-runner-other", "factory-firewall-other", "factory_runner_other",
                          "/etc/factory-runner/firewall-other.nft"))
        self.assertEqual(s["RUNNER_HOME"], "/var/lib/factory/factory-runner-other")
        self.assertEqual(s["RUNNER_NAMES"], "box-factory-1 box-factory-2 box-factory-3")
        p = self.settings("FACTORY_ORG=other\nRUNNER_INSTANCE=other\n", tier="planning")
        self.assertEqual((p["RUNNER_USER"], p["FW_UNIT"], p["NFT_TABLE"]),
                         ("factory-planner-other", "factory-planner-firewall-other", "factory_planner_other"))

    def test_a_bad_instance_name_is_refused(self):
        for name in ("Acme", "1acme", "acme-co", "a" * 13):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                conf = pathlib.Path(tmp) / "host.conf"
                conf.write_text(f"RUNNER_INSTANCE={name}\n")
                env = {**os.environ, "HOST_CONF": str(conf)}
                r = subprocess.run(["bash", str(SCRIPT), "--print-settings"], capture_output=True, text=True, env=env)
                self.assertEqual(r.returncode, 1)
                self.assertIn("RUNNER_INSTANCE must be", r.stderr)

    def test_another_organizations_runners_are_never_taken_over(self):
        # Checked before anything else, root or not: the runner directory belongs to another organization.
        with tempfile.TemporaryDirectory() as tmp:
            runner = pathlib.Path(tmp) / "factory-runner" / "actions-runner"
            runner.mkdir(parents=True)
            (runner / ".runner").write_bytes(b"\xef\xbb\xbf" + json.dumps(
                {"agentName": "box-factory", "gitHubUrl": "https://github.com/first-org"}).encode())
            conf, cfg = pathlib.Path(tmp) / "host.conf", pathlib.Path(tmp) / "factory.json"
            conf.write_text(f"FACTORY_ORG=second-org\nRUNNER_HOME_BASE={tmp}\n")
            cfg.write_text(json.dumps({"runners": {"strict": "s", "planning": "p"}}))
            env = {**os.environ, "HOST_CONF": str(conf), "FACTORY_JSON": str(cfg)}
            r = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("registered to https://github.com/first-org, not https://github.com/second-org", r.stderr)
        self.assertIn("set RUNNER_INSTANCE", r.stderr)

    def test_host_conf_never_sets_the_tier_or_its_owner(self):
        # A claim must name its tier on the command line; a host.conf default would claim for it.
        for line, env in (("TIER=${TIER:-ci}", {}), ("TIER=ci", {"TIER": "strict"}),
                          ("TIER_OWNER=acme/app", {"TIER": "ci"}),
                          # Any assignment, even one equal to the command line's, as the docs say.
                          ("TIER=planning", {"TIER": "planning"}), ("  export TIER=ci", {"TIER": "ci"}),
                          ("declare -x TIER_OWNER=acme/app", {"TIER": "ci", "TIER_OWNER": "acme/app"})):
            with self.subTest(line=line), tempfile.TemporaryDirectory() as tmp:
                conf = pathlib.Path(tmp) / "host.conf"
                conf.write_text(f"FACTORY_ORG=acme\n{line}\n")
                base = {k: v for k, v in os.environ.items() if k not in ("TIER", "TIER_OWNER")}
                r = subprocess.run(["bash", str(SCRIPT), "--print-settings"], capture_output=True, text=True,
                                   env={**base, "HOST_CONF": str(conf), **env})
                self.assertEqual(r.returncode, 1)
                self.assertIn("sets TIER or TIER_OWNER: they belong on the command line", r.stderr)
        # A comment that mentions them is no assignment.
        self.assertEqual(self.settings("FACTORY_ORG=acme\n# TIER=ci never goes here\n", tier="planning")["TIER"],
                         "planning")

    def test_the_general_tier(self):
        # Replies first, then the light jobs, each kind with its own label; strict's firewall with no opening, even
        # where host.conf names the planning database or a browser host.
        s = self.settings("FACTORY_ORG=acme\nRUNNER_NAME_PREFIX=box\nPLANNING_DB_PORT=5432\nPLANNING_DB_HOST=203.0.113.7\n"
                          "STRICT_BROWSER_HOST=10.0.0.9\n", tier="general")
        self.assertEqual((s["RUNNER_USER"], s["RUNNER_UNIT"], s["NFT_TABLE"], s["FW_UNIT"]),
                         ("factory-general", "factory-general", "factory_general", "factory-general-firewall"))
        self.assertEqual(s["RUNNER_GROUP"], "factory-pool")
        self.assertEqual((s["RUNNER_LABELS"], s["REPLY_LABELS"]), ("factory-general", "factory-general-replies"))
        self.assertEqual((s["GENERAL_REPLY_RUNNERS"], s["GENERAL_RUNNERS"], s["RUNNER_COUNT"]), ("1", "2", "3"))
        self.assertEqual(s["RUNNER_NAMES"], "box-general-replies-1 box-general-2 box-general-3")
        self.assertEqual(s["RUNNER_KINDS"], "box-general-replies-1:factory-general-replies "
                                            "box-general-2:factory-general box-general-3:factory-general")
        self.assertEqual((s["MEM_HIGH"], s["MEM_MAX"], s["CPU_QUOTA"]), ("4G", "5G", "300%"))
        self.assertEqual((s["DB_PORT"], s["DB_HOST"], s["BROWSER_HOST"]), ("", "", ""))

    def test_raising_the_general_runners_adds_them_at_the_end(self):
        s = self.settings("FACTORY_ORG=acme\nRUNNER_NAME_PREFIX=box\nGENERAL_RUNNERS=4\nGENERAL_MEMORY_HIGH=8G\n",
                          tier="general")
        self.assertEqual(s["RUNNER_NAMES"], "box-general-replies-1 box-general-2 box-general-3 box-general-4 box-general-5")
        self.assertEqual(s["MEM_HIGH"], "8G")

    def general_refused(self, host_conf, factory=None, env=None):
        with tempfile.TemporaryDirectory() as tmp:
            conf, cfg = pathlib.Path(tmp) / "host.conf", pathlib.Path(tmp) / "factory.json"
            conf.write_text("FACTORY_ORG=acme\n" + host_conf)
            cfg.write_text(json.dumps(factory or {"runners": {"strict": "factory", "planning": "factory-plan"}}))
            r = subprocess.run(["bash", str(SCRIPT), "--print-settings"], capture_output=True, text=True,
                               env={**os.environ, "HOST_CONF": str(conf), "FACTORY_JSON": str(cfg), "TIER": "general",
                                    **(env or {})})
            self.assertEqual(r.returncode, 1, r.stdout)
            return r.stderr

    def test_neither_kind_of_general_runner_is_ever_zero(self):
        for conf in ("GENERAL_REPLY_RUNNERS=0\n", "GENERAL_RUNNERS=0\n", "GENERAL_RUNNERS=x\n",
                     "GENERAL_REPLY_RUNNERS=50\nGENERAL_RUNNERS=50\n"):
            with self.subTest(conf=conf):
                self.assertIn("must each be 1 or more", self.general_refused(conf))

    def test_the_general_tier_counts_by_kind_not_runner_count(self):
        self.assertIn("not RUNNER_COUNT", self.general_refused("", env={"RUNNER_COUNT": "5"}))
        self.assertEqual(self.settings("FACTORY_ORG=acme\n", tier="general")["RUNNER_COUNT"], "3")

    def test_the_general_tiers_labels_are_its_own(self):
        strict = {"strict": "factory", "planning": "factory-plan"}
        cases = [
            ({**strict, "general": "factory-general", "general_replies": "self-hosted,linux"}, "no runner label of its own"),
            ({**strict, "general": "light,shared", "general_replies": "replies,shared"}, "share shared"),
            ({**strict, "general_replies": "factory"}, "another tier's: factory"),
            ({**strict, "general": "factory-plan"}, "another tier's: factory-plan"),
        ]
        for runners, message in cases:
            with self.subTest(runners=runners):
                self.assertIn(message, self.general_refused("", factory={"runners": runners}))

    def test_a_host_repository_from_before_the_defaults_is_refused_plainly(self):
        # Its factory.json names strict's and planning's labels, and it has no defaults.json to name the general tier's.
        message = self.general_refused("", env={"DEFAULTS_JSON": "/nonexistent/defaults.json"})
        self.assertIn("factory.json names no runner label of its own for the general tier (runners.general)", message)
        self.assertNotIn("Traceback", message)

    def test_an_unknown_tier_is_refused(self):
        env = {**os.environ, "HOST_CONF": "/nonexistent", "TIER": "prod"}
        r = subprocess.run(["bash", str(SCRIPT), "--print-settings"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("TIER must be strict, planning, ci or general", r.stderr)


class SetupParts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def tool(self, name, body):
        (self.bin / name).write_text("#!/usr/bin/env bash\n" + body)
        (self.bin / name).chmod(0o755)

    def bash(self, script, **env):
        return subprocess.run(["bash", "-c", PRELUDE + script], capture_output=True, text=True,
                              env={**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", **env})

    def test_a_general_runner_keeps_the_labels_it_registered_with(self):
        homes = self.root / "home"
        script = "".join(function(f) for f in ("runner_dir", "runner_work", "runner_name", "replies_runner",
                                                 "runner_labels", "labels_kept", "record_labels"))
        setup = (f"TIER=general RUNNER_INSTANCE= RUNNER_HOME={homes} NAME_PREFIX=box-general GENERAL_REPLY_RUNNERS=1 "
                 "REPLY_LABELS=factory-general-replies RUNNER_LABELS=factory-general RUNNER_COUNT=3\n"
                 "legacy_first() { false; }\nas_runner() { bash -c \"$1\"; }\n" + script)
        for i, labels in ((1, "factory-general-replies"), (2, "factory-general")):
            d = homes / f"actions-runner-{i}"
            d.mkdir(parents=True)
            (d / ".runner").write_text("{}")
            (d / ".factory-labels").write_text(labels)
        r = self.bash(setup + "labels_kept && echo kept")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "kept"), r.stderr)
        # GENERAL_REPLY_RUNNERS raised to 2: runner 2 would become a replies runner.
        r = self.bash(setup.replace("GENERAL_REPLY_RUNNERS=1", "GENERAL_REPLY_RUNNERS=2") + "labels_kept && echo kept")
        self.assertEqual(r.returncode, 1)
        self.assertIn("runner 2 (box-general-replies-2) is registered with the labels factory-general, but this run "
                      "would give it factory-general-replies", r.stderr)
        self.assertIn(f"remove its registration files from {homes}/actions-runner-2", r.stderr)
        # The operator removes its registration: the stale record is no refusal, and once it registers again
        # (setup's config.sh writes .runner) the record is its new labels, which the next run keeps.
        raised = setup.replace("GENERAL_REPLY_RUNNERS=1", "GENERAL_REPLY_RUNNERS=2")
        (homes / "actions-runner-2" / ".runner").unlink()
        r = self.bash(raised + "labels_kept && echo kept")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "kept"), r.stderr)
        (homes / "actions-runner-2" / ".runner").write_text("{}")
        r = self.bash(raised + "for i in 1 2 3; do record_labels $i; done; labels_kept && echo kept")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "kept"), r.stderr)
        self.assertEqual((homes / "actions-runner-2" / ".factory-labels").read_text(), "factory-general-replies")
        self.assertEqual((homes / "actions-runner-1" / ".factory-labels").read_text(), "factory-general-replies")
        self.assertFalse((homes / "actions-runner-3").exists())  # not registered: no record
        # Another tier's runners get no record.
        r = self.bash(raised.replace("TIER=general", "TIER=strict") + "record_labels 3 && echo none")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "none"), r.stderr)

    def test_the_apt_plan_never_upgrades_or_removes(self):
        self.tool("dpkg-query", "exit 1\n")  # nothing installed
        self.tool("apt-cache", "exit 0\n")  # every candidate known
        self.tool("apt-get", f'echo "$*" >> {self.root}/apt.log\n'
                             f'if [[ $1 == install && $2 == -s ]]; then cat {self.root}/plan; fi\n')
        plans = {
            "Inst libicu74 (74.2-1ubuntu3 Ubuntu:24.04/noble [amd64])\n": None,
            "Inst libssl3t64 [3.0.13-0ubuntu3.4] (3.0.13-0ubuntu3.5 Ubuntu:24.04/noble [amd64])\n":
                "would upgrade libssl3t64",
            "Remv libfoo1 [1.0-1]\nInst libicu74 (74.2-1ubuntu3 Ubuntu:24.04/noble [amd64])\n": "would remove libfoo1",
        }
        for plan, refusal in plans.items():
            with self.subTest(plan=plan):
                (self.root / "plan").write_text(plan)
                (self.root / "apt.log").unlink(missing_ok=True)
                r = self.bash(function("runner_deps") + "runner_deps\n")
                installs = [line for line in (self.root / "apt.log").read_text().splitlines()
                            if line.startswith("install -y")]
                if refusal:
                    self.assertEqual(r.returncode, 1)
                    self.assertIn(refusal, r.stderr)
                    self.assertEqual(installs, [])
                else:
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertEqual(len(installs), 1)

    def claim(self, repo, **env):
        stub = 'install() { mkdir -p "${@: -2}"; }\n'  # root's install -o root, as a plain mkdir
        stub += f"checkout_repo() {{ echo {shlex.quote(repo or '')}; }}\n"  # the checkout's origin
        return self.bash(stub + function("claim_tier") + f"claim_tier {self.root}/etc/tiers\n",
                         RUNNER_UNIT="factory-runner", TIER="strict", **env)

    def test_a_tier_belongs_to_the_repository_that_claimed_it(self):
        owner = self.root / "etc" / "tiers" / "factory-runner"
        r = self.claim("acme/app")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no repository owns the strict tier", r.stderr)
        r = self.claim("acme/app", TIER_OWNER="acme/app")
        self.assertIn("name the tier you're giving acme/app", r.stderr)  # a dropped TIER would claim strict
        self.assertFalse(owner.exists())
        r = self.claim("acme/app", TIER_OWNER="acme/app", tier_named="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(owner.read_text(), "acme/app\n")
        self.assertEqual(self.claim("acme/app").returncode, 0)  # the same repository
        r = self.claim("acme/other", TIER_OWNER="acme/other", tier_named="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("is set up from acme/app", r.stderr)
        self.assertEqual(owner.read_text(), "acme/app\n")
        r = self.claim("acme/app", TIER_OWNER="acme/other")  # the operator meant another repository's checkout
        self.assertIn("this checkout is acme/app's", r.stderr)
        r = self.claim(None)  # an origin that isn't a GitHub repository
        self.assertIn("isn't a GitHub repository", r.stderr)

    def test_a_runner_home_base_a_person_owns_is_warned_about(self):
        base = self.root / "workbench" / "factory"
        base.mkdir(parents=True)
        r = self.bash(function("warn_home_base") + f"warn_home_base {base}\n", RUNNER_USER="factory-runner")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"WARNING: {base.resolve()} (at or above RUNNER_HOME_BASE) is owned by uid {os.getuid()}",
                      r.stdout)
        # A link is followed: the directories warned about are the ones the homes would really be in.
        link = self.root / "link"
        link.symlink_to(base)
        r = self.bash(function("warn_home_base") + f"warn_home_base {link}\n", RUNNER_USER="factory-runner")
        self.assertIn(f"WARNING: {base.resolve()} (at or above", r.stdout)
        self.assertNotIn(f"WARNING: {link} ", r.stdout)
        # Root's all the way up, a base not created yet included: nothing to say.
        r = self.bash(function("warn_home_base") + "warn_home_base /usr/factory-not-here\n",
                      RUNNER_USER="factory-runner")
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def runner_tools(self, busy=(), curl_rc=0):
        """The tools runner_install calls: pgrep answering from the busy list (one line a look; the last one stays),
        curl exiting curl_rc, and curl, systemctl and tar logged in the order they ran. Returns the log's path."""
        log = self.root / "log"
        log.unlink(missing_ok=True)
        (self.root / "busy").write_text("".join(f"{int(b)}\n" for b in busy) or "0\n")
        self.tool("pgrep", f'b={self.root}/busy; v=$(head -1 "$b"); [[ $(wc -l < "$b") -gt 1 ]] && sed -i.x 1d "$b"\n'
                           '[[ $v == 1 ]]\n')
        self.tool("curl", f'echo curl >> {log}; touch "$3"; exit {curl_rc}\n')  # a failed one leaves a partial file
        self.tool("sha256sum", "cat > /dev/null\n")
        self.tool("tar", f'echo "tar $*" >> {log}\n')
        self.tool("systemctl", f'echo "systemctl $*" >> {log}\n')
        return log

    def runner_at(self, n, installed=None):
        """Runner n's directory, installed at a version (None: not installed)."""
        runner = self.root / f"runner-{n}"
        shutil.rmtree(runner, ignore_errors=True)
        if installed:
            (runner / "bin").mkdir(parents=True)
            (runner / "config.sh").write_text("#!/bin/sh\n")
            (runner / "config.sh").chmod(0o755)
            (runner / "bin" / "Runner.Listener").write_text(f"#!/bin/sh\necho {installed}\n")
            (runner / "bin" / "Runner.Listener").chmod(0o755)
        return runner

    def install_runners(self, *installed, busy=(), curl_rc=0):
        """runner_install for runners 1, 2, ... in turn, as setup's loop runs it, each at the version given (None: not
        installed). Returns (result, the log of curl, systemctl and tar)."""
        log = self.runner_tools(busy, curl_rc)
        calls = "".join(f"runner_install {n} {self.runner_at(n, v)} {self.root / f'work-{n}'}\n"
                        for n, v in enumerate(installed, 1))
        stub = 'as_runner() { bash -c "$1"; }\nRUNNER_ARCHIVE=$RUNNER_HOME/.actions-runner-$RUNNER_VERSION.tgz\n'
        r = self.bash(stub + function("runner_archive") + function("runner_busy") + function("runner_install") + calls,
                      RUNNER_USER="factory-runner", RUNNER_UNIT="factory-runner", RUNNER_VERSION="2.338.2",
                      RUNNER_SHA256="0" * 64, RUNNER_HOME=str(self.root))
        return r, log.read_text().splitlines() if log.exists() else []

    def archive(self):
        return self.root / ".actions-runner-2.338.2.tgz"

    def test_a_runner_is_stopped_for_an_upgrade_only_once_the_download_is_checked(self):
        # A download that fails leaves the runner as it was, running.
        r, log = self.install_runners("2.337.0", curl_rc=22)
        self.assertEqual(r.returncode, 1)
        self.assertIn("couldn't download actions/runner v2.338.2 (above): every runner is as it was", r.stderr)
        self.assertEqual(log, ["curl"])
        self.assertFalse(self.archive().exists())
        # A good one: downloaded, then the runner stopped, then unpacked.
        r, log = self.install_runners("2.337.0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(log, ["curl", "systemctl stop factory-runner@1.service", f"tar xzf {self.archive()}"])
        # Running a job: left alone, nothing downloaded.
        r, log = self.install_runners("2.337.0", busy=[True])
        self.assertEqual((r.returncode, log), (0, []))
        self.assertIn("running a job: not upgraded", r.stdout)
        # A job that starts during the download keeps its runner.
        r, log = self.install_runners("2.337.0", busy=[False, True])
        self.assertEqual((r.returncode, log), (0, ["curl"]))
        self.assertIn("took a job meanwhile", r.stdout)
        # At the version already: nothing to do.
        r, log = self.install_runners("2.338.2")
        self.assertEqual((r.returncode, log), (0, []))

    def test_runners_share_one_download_so_a_failed_one_stops_none(self):
        # Two runners to upgrade: one download, then each stopped and unpacked in turn.
        r, log = self.install_runners("2.337.0", "2.337.0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(log, ["curl", "systemctl stop factory-runner@1.service", f"tar xzf {self.archive()}",
                               "systemctl stop factory-runner@2.service", f"tar xzf {self.archive()}"])
        # The first at the version already, the second's download failing: setup stops with neither stopped.
        r, log = self.install_runners("2.338.2", "2.337.0", curl_rc=22)
        self.assertEqual(r.returncode, 1)
        self.assertIn("every runner is as it was", r.stderr)
        self.assertEqual(log, ["curl"])
        # An archive a setup that stopped partway left, at another version, goes with the next download.
        stale = self.root / ".actions-runner-2.337.0.tgz"
        stale.touch()
        r, log = self.install_runners(None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(stale.exists())
        # Setup removes the archive once the runners' loop is done.
        self.assertIn("[[ -z $archive_ready ]] || as_runner \"rm -f '$RUNNER_ARCHIVE'\"\n", SCRIPT.read_text())

    def test_a_new_runner_is_downloaded_and_unpacked(self):
        r, log = self.install_runners(None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(log, ["curl", f"tar xzf {self.archive()}"])

    def test_the_planning_databases_own_host_is_probed_beyond_its_port(self):
        # The firewall file as step 3 writes it: its blocked4 set, from setup.sh's own heredoc.
        nft = self.root / "firewall.nft"
        nft.write_text(re.search(r"^  set blocked4 \{\n.*?^  \}\n", SCRIPT.read_text(), re.S | re.M).group(0))
        def ports(db_host, db_port="5432", probe="22 80 443 5432 6379", nft_file=nft):
            return self.bash(function("db_host_other_ports") + "db_host_other_ports\n", DB_HOST=db_host,
                             DB_PORT=db_port, PROBE_PORTS=probe, NFT_FILE=str(nft_file))
        def ok(*args):
            r = ports(*args)
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stdout
        # On a tailnet or LAN address the firewall blocks, every probe port but the database's must stay closed.
        tailnet = str(ipaddress.IPv4Address((100 << 24) | (101 << 16) | (102 << 8) | 103))  # the shared range, RFC 6598
        self.assertEqual(ok(tailnet), "22 80 443 6379")
        self.assertEqual(ok("192.168.1.20", "6379"), "22 80 443 5432")
        self.assertEqual(ok("10.0.0.5", "22", "22"), "")
        # No remote database host (its port is on this host, probed with the rest), or a public one the tier reaches
        # like the internet: nothing more to probe.
        self.assertEqual(ok(""), "")
        self.assertEqual(ok("203.0.113.7"), "")
        # A firewall file it can't read the set from stops setup, never skips the probe.
        (self.root / "other.nft").write_text("table inet t {}\n")
        r = ports("10.0.0.5", nft_file=self.root / "other.nft")
        self.assertEqual(r.returncode, 1)
        self.assertIn("can't read the blocked4 set", r.stderr)

    def test_the_browser_hosts_other_ports_are_probed_closed(self):
        def ports(host, browser_ports="3100-3199", probe="22 80 443 3000 5432"):
            r = self.bash(function("browser_host_other_ports") + "browser_host_other_ports\n", BROWSER_HOST=host,
                          BROWSER_PORTS=browser_ports, PROBE_PORTS=probe)
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stdout.strip()
        # Every probe port outside the opening, and the ports just past each end of it.
        self.assertEqual(ports("10.20.30.40"), "22 80 443 3000 5432 3099 3200")
        self.assertEqual(ports("10.20.30.40", "3161", "22 3161"), "22 3160 3162")
        self.assertEqual(ports("10.20.30.40", "3100-3199", "22 3150"), "22 3099 3200")
        # No browser host: nothing to probe.
        self.assertEqual(ports(""), "")

    def test_ci_job_gpus_are_uuids_on_a_host_with_one_runner(self):
        uuid = "GPU-00000000-0000-4000-8000-000000000001"
        run = lambda ids, runners: self.bash(function("check_ci_gpus") + f'check_ci_gpus "{ids}" {runners}\n')  # noqa: E731
        for ids in (uuid, f"{uuid} GPU-aaa", f"{uuid},GPU-aaa"):
            with self.subTest(ids=ids):
                self.assertEqual(run(ids, 1).returncode, 0, run(ids, 1).stderr)
        refused = (("0", 1, "isn't a GPU's UUID"), ("all", 1, "isn't a GPU's UUID"), ("MIG-abc", 1, "isn't a GPU's UUID"),
                   ("GPU-a;id", 1, "isn't a GPU's UUID"), ("nvidia.com/gpu=" + uuid, 1, "isn't a GPU's UUID"),
                   ("", 1, "names no GPU"), ("GPU-AbC GPU-abc", 1, "names GPU-abc twice"),
                   # Every job's container gets every GPU, so a second runner would share them.
                   (uuid, 2, "a GPU host runs one runner (CI_RUNNERS=1)"))
        for ids, runners, message in refused:
            with self.subTest(ids=ids, runners=runners):
                r = run(ids, runners)
                self.assertEqual(r.returncode, 1)
                self.assertIn(message, r.stderr)

    # What `nvidia-smi -L` prints in a container given a host's GPU through its CDI spec: one line a GPU (the shape
    # the pilot project's CI host printed on 2026-11-16, with a made-up UUID).
    SMI = "GPU 0: Quadro P1000 (UUID: GPU-0a1b2c3d-4e5f-6a7b-8c9d-0e1f2a3b4c5d)\n"

    def ci_block(self):
        """The CI tier's block in setup.sh (between the isolation test and the runners)."""
        m = re.search(r"^CI_HOOK=\nif \[\[ \$TIER == ci \]\]; then\n.*?^fi\n", SCRIPT.read_text(), re.S | re.M)
        self.assertTrue(m)
        return m.group(0)

    def gpu_check(self, gpus, smi, rc=0):
        """The CI block's GPU check, with a stand-in for the runner user's `docker run ... nvidia-smi -L`."""
        block = re.search(r"^  if \[\[ -n \$CI_JOB_GPUS \]\]; then\n    seen=.*?^  fi\n", self.ci_block(), re.S | re.M)
        self.assertTrue(block)
        script = (f"CI_JOB_GPUS={shlex.quote(gpus)}\n"
                  f"as_runner() {{ echo \"$1\" > {self.root}/ran; printf '%s' {shlex.quote(smi)}; return {rc}; }}\n"
                  + function("gpu_uuids") + block.group(0))
        return self.bash(script)

    def test_setup_checks_a_jobs_container_sees_exactly_the_hosts_gpus(self):
        uuid = "GPU-0a1b2c3d-4e5f-6a7b-8c9d-0e1f2a3b4c5d"
        r = self.gpu_check(uuid, self.SMI)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"GPU: a job's container sees {uuid}", r.stdout)
        # Given every GPU, as ci.yml gives a job's container, and nothing else of the host.
        ran = (self.root / "ran").read_text()
        self.assertIn("docker run --rm --network none --device nvidia.com/gpu=all python:3.12-slim nvidia-smi -L", ran)
        self.assertEqual(self.gpu_check(uuid.upper(), self.SMI).returncode, 0)  # in any case
        two = self.SMI + "GPU 1: Other (UUID: GPU-bbbb)\n"
        for gpus, smi, rc, message in (
                ("GPU-other", self.SMI, 0, "not CI_JOB_GPUS (GPU-other)"),
                (uuid, two, 0, "not CI_JOB_GPUS"),  # a GPU host.conf doesn't name: every job would get it too
                (f"{uuid} GPU-bbbb", self.SMI, 0, "not CI_JOB_GPUS"),
                (uuid, "", 0, "not CI_JOB_GPUS"),
                (uuid, "", 125, "couldn't list them")):  # no CDI spec, no driver: docker run fails
            with self.subTest(gpus=gpus, smi=smi, rc=rc):
                r = self.gpu_check(gpus, smi, rc)
                self.assertEqual(r.returncode, 1)
                self.assertIn(message, r.stderr)

    def hook(self, home):
        """The job-started hook setup writes, for a runner home."""
        body = re.search(r'cat > "\$CI_HOOK\.new" <<EOF\n(.*?\n)EOF\n', self.ci_block(), re.S)
        self.assertTrue(body)
        r = subprocess.run(["bash", "-c", "cat <<EOF\n" + body.group(1) + "EOF\n"], capture_output=True, text=True,
                           env={**os.environ, "RUNNER_HOME": str(home)})
        self.assertEqual(r.returncode, 0, r.stderr)
        path = self.root / "job-started.sh"
        path.write_text(r.stdout)
        path.chmod(0o755)
        return path

    def test_each_job_starts_in_an_empty_workspace(self):
        home = self.root / "home"
        hook = self.hook(home)
        ws = home / "_work-1" / "app" / "app"
        (ws / "node_modules" / "x").mkdir(parents=True)
        (ws / "left-over.txt").write_text("from the job before")
        (ws / ".hidden").write_text("")
        (ws / "node_modules" / "x" / "f").write_text("")
        (ws / "node_modules" / "x").chmod(0o500)  # read-only, as some tools leave a directory
        run = lambda workspace: subprocess.run([str(hook)], capture_output=True, text=True,  # noqa: E731
                                               env={**os.environ, "GITHUB_WORKSPACE": str(workspace)})
        r = run(ws)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(ws.is_dir())
        self.assertEqual(list(ws.iterdir()), [])
        # A first job has no workspace yet.
        self.assertEqual(run(home / "_work-1" / "new" / "new").returncode, 0)
        # Never anything outside this runner's work folders.
        outside = self.root / "elsewhere"
        outside.mkdir()
        (outside / "keep").write_text("")
        r = run(outside)
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a workspace of this runner's", r.stderr)
        self.assertTrue((outside / "keep").exists())
        self.assertNotEqual(subprocess.run([str(hook)], capture_output=True,
                                           env={**os.environ, "GITHUB_WORKSPACE": ""}).returncode, 0)

    def test_the_ci_tier_runs_registered_runners(self):
        text = SCRIPT.read_text()
        block = self.ci_block()
        # The CI tier no longer stops after its own block: it goes on to the runners (steps 7 and 8), as every tier does.
        self.assertNotRegex(block, r"(?m)^  (exit|log \"done\")")
        self.assertNotIn("setup-ci.sh", text)
        self.assertLess(text.index(block), text.index('log "7/8 GitHub Actions runner'))
        # The jobs' caps need the controllers delegated.
        self.assertIn("delegated || die", block)
        self.assertIn("Delegate=cpu cpuset io memory pids", text)
        # The hook is root's file, and only the CI tier's runners get it.
        self.assertIn('chown root:root "$CI_HOOK.new" && chmod 755 "$CI_HOOK.new" && mv -f "$CI_HOOK.new" "$CI_HOOK"', block)
        self.assertIn("${CI_HOOK:+'ACTIONS_RUNNER_HOOK_JOB_STARTED=$CI_HOOK'}", text)
        self.assertIn("ACTIONS_RUNNER_HOOK_JOB_STARTED\\)=/d' .env", text)
        # The launcher's units: its slots stop before the files their stop reads go, and the registration App's key is
        # left for the operator.
        self.assertLess(block.index('systemctl disable --now "$unit"'), block.index('rm -f "/etc/systemd/system/$RUNNER_UNIT-$unit"'))
        self.assertLess(block.index('systemctl disable --now "$unit"'), block.index("launcher.json"))
        self.assertNotIn("app.pem\"", block)
        self.assertNotRegex(block, r"rm [^\n]*app\.pem")
        for unit in ("slot@.service", "gate.service", "check.service", "check.timer", "fw.service", "fw.timer", "trip.service"):
            self.assertIn(unit, block)


class TheCheckout(unittest.TestCase):
    """Setup checks the checkout it runs from before it changes anything: its origin is the tier's repository, and its
    setup files are what that origin's default branch holds now."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.remote = self.root / "remote"
        files = {".github/factory/host/setup.sh": "echo setup\n", ".github/factory/host/host.conf": "LAN_DNS=\n",
                 ".github/factory/factory.json": "{}\n", "app.py": "print(1)\n"}
        for name, text in files.items():
            (self.remote / name).parent.mkdir(parents=True, exist_ok=True)
            (self.remote / name).write_text(text)
        self.git("init", "-q", "-b", "trunk", cwd=self.remote)
        self.commit(self.remote, "first")
        self.checkout = self.root / "checkout"
        self.git("clone", "-q", str(self.remote), str(self.checkout))

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, where, message):
        self.git("add", "-A", cwd=where)
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", message, cwd=where)

    def current(self):
        script = PRELUDE + f"SCRIPT_DIR={shlex.quote(str(self.checkout / '.github/factory/host'))}\n" \
            + function("checkout_git") + function("check_current") + 'check_current && echo "$SETUP_TIP"\n'
        return subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=os.environ)

    def test_a_current_checkout_passes_and_names_the_default_branchs_commit(self):
        r = self.current()
        self.assertEqual((r.returncode, r.stdout.strip()), (0, self.git("rev-parse", "HEAD", cwd=self.remote)), r.stderr)
        (self.remote / "app.py").write_text("print(2)\n")  # the branch moved, but not in a setup file
        self.commit(self.remote, "app")
        self.assertEqual(self.current().returncode, 0)

    def test_a_checkout_behind_or_with_a_local_edit_is_refused(self):
        conf = self.checkout / ".github/factory/host/host.conf"
        conf.write_text("LAN_DNS=10.0.0.1\n")  # an uncommitted edit
        r = self.current()
        self.assertEqual(r.returncode, 1)
        self.assertIn("aren't origin's trunk", r.stderr)
        self.git("checkout", "-q", "--", ".", cwd=self.checkout)
        (self.remote / ".github/factory/host/setup.sh").write_text("echo newer\n")  # the branch moved on
        self.commit(self.remote, "newer")
        self.assertIn("it's behind", self.current().stderr)
        self.git("pull", "-q", cwd=self.checkout)
        self.assertEqual(self.current().returncode, 0)

    def test_an_origin_it_cant_read_is_refused(self):
        self.git("remote", "set-url", "origin", str(self.root / "gone"), cwd=self.checkout)
        r = self.current()
        self.assertEqual(r.returncode, 1)
        self.assertIn("couldn't read the default branch", r.stderr)

    def test_the_checks_come_before_any_change(self):
        text = SCRIPT.read_text()
        first_change = text.index('log "1/8')
        for check in ("flock -n 9 ||", "\ncheck_current\n", 'claim_tier "$TIERS_DIR"',
                      "doesn't hold only a runner registration token"):
            with self.subTest(check=check):
                self.assertLess(text.index(check), first_change)

    def test_the_repository_is_the_origins(self):
        def repo(url):
            self.git("remote", "set-url", "origin", url, cwd=self.checkout)
            script = f"SCRIPT_DIR={shlex.quote(str(self.checkout))}\n" + function("checkout_git") \
                + function("checkout_repo") + "checkout_repo\n"
            return subprocess.run(["bash", "-c", script], capture_output=True, text=True).stdout.strip()
        for url in ("https://github.com/acme/app.git", "git@github.com:acme/app.git", "ssh://git@github.com/acme/app",
                    "https://github.com/acme/app"):
            with self.subTest(url=url):
                self.assertEqual(repo(url), "acme/app")
        self.assertEqual(repo("https://example.com/acme/app.git"), "")


if __name__ == "__main__":
    unittest.main()
