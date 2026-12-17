"""evidence_helper.mjs, the factory's evidence helper (process/factory.md D6 rule 7): its own Node tests
(tests/evidence_helper_check.mjs, which pack its output with evidence.py), run in the factory's suite."""

import pathlib
import shutil
import subprocess
import unittest

FACTORY = pathlib.Path(__file__).resolve().parent.parent


@unittest.skipUnless(shutil.which("node"), "needs node")
class EvidenceHelper(unittest.TestCase):
    def test_the_helpers_own_tests_pass(self):
        run = subprocess.run(["node", "--test", str(FACTORY / "tests" / "evidence_helper_check.mjs")],
                             cwd=FACTORY, capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout[-4000:] + run.stderr[-2000:])

    def test_it_loads_as_commonjs_too(self):
        # A spec Playwright compiles to CommonJS reaches it with require(): an ES module with no top-level await.
        run = subprocess.run(["node", "-e", "const h = require(process.argv[1]); if (typeof h.withEvidence !== 'function') process.exit(1)",
                              str(FACTORY / "evidence_helper.mjs")], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == "__main__":
    unittest.main()
