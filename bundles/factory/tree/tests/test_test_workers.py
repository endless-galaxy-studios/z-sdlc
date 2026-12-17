"""Vitest's worker count in every profile that runs Vitest (process/factory.md § Test workers): one workers()
function, the same in each profile's verify, capped at the strict tier's default share of host/setup.sh's
defaults, fewer under a smaller limit the job's own cgroup shows, and never fewer than one."""

import math
import pathlib
import re
import subprocess
import tempfile
import unittest

TREE = pathlib.Path(__file__).resolve().parent.parent
PROFILES = ("node-firebase", "django-node", "dotnet-node", "python-uv-node")
GIB = 1024 ** 3


def block(profile):
    text = (TREE / "profiles" / profile / "verify").read_text()
    m = re.search(r"^# Vitest's --maxWorkers.*?^}\n", text, re.S | re.M)
    if not m:
        raise AssertionError(f"{profile}/verify has no workers() block")
    return m.group(0)


class TestWorkers(unittest.TestCase):
    def test_every_profile_that_runs_vitest_passes_the_count(self):
        for profile in PROFILES:
            code = [ln for ln in (TREE / "profiles" / profile / "verify").read_text().splitlines()
                    if not ln.lstrip().startswith("#")]
            runs = [m for ln in code for m in re.findall(r"vitest run[^\"']*", ln)]
            self.assertTrue(runs, profile)
            for cmd in runs:
                self.assertIn("--maxWorkers=", cmd, f"{profile}: {cmd}")

    def test_the_function_is_the_same_in_every_profile(self):
        first = block(PROFILES[0])
        for profile in PROFILES[1:]:
            self.assertEqual(block(profile), first, profile)

    def test_the_cap_is_the_strict_tiers_default_share(self):
        # A change to the strict tier's defaults in host/setup.sh moves the cap with it, and the other way round.
        setup = (TREE / "host" / "setup.sh").read_text()
        quota = int(re.search(r"CPU_QUOTA=\$\{STRICT_CPU_QUOTA:-(\d+)%\}", setup).group(1))
        runners = int(re.search(r"\$\{STRICT_RUNNERS:-(\d+)\}", setup).group(1))
        cap = int(re.search(r"^max_workers=(\d+)$", block(PROFILES[0]), re.M).group(1))
        self.assertEqual(cap, max(1, math.ceil(quota / 100 / runners)))

    def workers(self, cpu=None, memory=None):
        with tempfile.TemporaryDirectory() as d:
            cg = pathlib.Path(d)
            if cpu is not None:
                (cg / "cpu.max").write_text(cpu + "\n")
            if memory is not None:
                (cg / "memory.max").write_text(memory + "\n")
            r = subprocess.run(["bash", "-c", block(PROFILES[0]) + "workers"], capture_output=True, text=True,
                               env={"PATH": "/usr/bin:/bin", "VERIFY_CGROUP_DIR": d})
            self.assertEqual(r.returncode, 0, r.stderr)
            return int(r.stdout.strip())

    def test_the_count(self):
        self.assertEqual(self.workers(), 2)                                  # nothing it can read: the cap
        self.assertEqual(self.workers("max 100000", "max"), 2)               # unlimited: the cap
        self.assertEqual(self.workers("400000 100000", str(16 * GIB)), 2)    # more than the share: the cap
        self.assertEqual(self.workers("150000 100000", "max"), 2)            # 1.5 CPUs, rounded up
        self.assertEqual(self.workers("100000 100000", "max"), 1)            # one CPU
        self.assertEqual(self.workers("max 100000", str(2 * GIB)), 1)        # memory: one worker per 1.5 GiB
        self.assertEqual(self.workers("max 100000", str(GIB)), 1)            # never fewer than one


if __name__ == "__main__":
    unittest.main()
