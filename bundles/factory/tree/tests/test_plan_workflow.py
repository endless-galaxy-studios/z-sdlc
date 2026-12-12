"""factory-plan.yml's claim step run as Actions runs it, with a stand-in gh; and every agent step that loads the MCP
config carrying the credential slots its job's services wrote into it."""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))
import render  # noqa: E402

REPO, ISSUE = "o/r", 7

# A stand-in for gh: the catalog's raw text, the reservations' comments through --jq, and a logged comment.
FAKE_GH = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, subprocess, sys
    args = sys.argv[1:]
    fixture = json.load(open(os.environ["FAKE_GH_FIXTURE"]))
    if args[:2] == ["issue", "comment"]:
        open(os.environ["FAKE_GH_LOG"], "a").write(json.dumps(args) + "\\n")
        sys.exit(0)
    if args[1].endswith("/contents/docs/_index.md"):
        sys.stdout.write(fixture["catalog"])
        sys.exit(0)
    jq = args[args.index("--jq") + 1]
    sys.stdout.write(subprocess.run(["jq", "-r", jq], input=json.dumps(fixture["comments"]), capture_output=True,
                                    text=True, check=True).stdout)
""")


def step_script(template, name):
    """A rendered workflow step's run script, without a YAML parser: the block under its `run: |`."""
    text = render.render((FACTORY / "templates" / template).read_text(), render.settings(FACTORY))
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if line.strip() == f"- name: {name}")
    run = next(i for i in range(start, len(lines)) if lines[i].strip() == "run: |")
    indent = len(lines[run]) - len(lines[run].lstrip())
    body = []
    for line in lines[run + 1:]:
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
        body.append(line)
    return textwrap.dedent("\n".join(body))


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class Claim(unittest.TestCase):
    """The plan stage's claim step reserves one past the highest of the catalog's Next ID, its rows and earlier
    reservations."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = self.root = pathlib.Path(self.tmp.name)
        (root / "bin").mkdir()
        (root / "bin" / "gh").write_text(FAKE_GH)
        (root / "bin" / "gh").chmod(0o755)
        (root / "claim.sh").write_text(step_script("factory-plan.yml", "Reserve the deliverable ID"))
        self.env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "GH_TOKEN": "app-token",
                    "READ_TOKEN": "read-token", "GH_REPO": REPO, "ISSUE_NUMBER": str(ISSUE), "RUN_URL": "https://x/run",
                    "GITHUB_OUTPUT": str(root / "output"), "GITHUB_STEP_SUMMARY": str(root / "summary"),
                    "FAKE_GH_FIXTURE": str(root / "fixture.json"), "FAKE_GH_LOG": str(root / "gh.log")}

    def claim(self, catalog):
        for name in ("output", "summary", "gh.log"):
            (self.root / name).write_text("")
        (self.root / "fixture.json").write_text(json.dumps({"catalog": catalog, "comments": []}))
        r = subprocess.run(["bash", "-e", str(self.root / "claim.sh")], cwd=self.root, env=self.env,
                           capture_output=True, text=True)
        output = dict(line.split("=", 1) for line in (self.root / "output").read_text().splitlines())
        return r.returncode, output.get("id"), r.stdout + r.stderr

    def test_every_form_of_the_next_id_line(self):
        rows = "| ID | Name |\n|----|------|\n| [D12](https://x/12) | Done |\n"
        for line in ("Next ID: **D74**", "**Next ID:** D74", "**Next ID**: D74", "Next ID: D74", "next id: d74",
                     "- Next ID: **D74**"):
            with self.subTest(line=line):
                code, reserved, out = self.claim(f"# Project Deliverable Catalog\n\n{line}\n\n{rows}")
                self.assertEqual((code, reserved), (0, "D74"), out)
                self.assertNotIn("::warning::", out)

    def test_a_comment_that_names_the_line_doesnt_count(self):
        code, reserved, out = self.claim("<!-- keep this form: **Next ID:** D99 -->\nNext ID: **D74**\n")
        self.assertEqual((code, reserved), (0, "D74"), out)

    def test_a_catalog_with_no_rows_yet(self):
        code, reserved, out = self.claim("# Project Deliverable Catalog\n\nNext ID: **D1**\n\n## Active Deliverables\n")
        self.assertEqual((code, reserved), (0, "D1"), out)

    def test_the_rows_set_the_floor(self):
        code, reserved, out = self.claim("Next ID: **D5**\n\n| ID | Name |\n|----|------|\n| D12 | x |\n")
        self.assertEqual((code, reserved), (0, "D13"), out)

    def test_no_next_id_line_warns_and_reserves_past_the_rows(self):
        code, reserved, out = self.claim("| ID | Name |\n|----|------|\n| D12 | x |\n")
        self.assertEqual((code, reserved), (0, "D13"), out)
        self.assertIn("::warning::docs/_index.md has no Next ID line", out)


class McpSlots(unittest.TestCase):
    """A step that loads the MCP config after its job's services.py wrote the services' servers into it needs their
    credential slots in its env: the config names ${FACTORY_SVC_n} (planning) or ${FACTORY_EXEC_SVC_n} (execution),
    and a slot it can't fill fails the config."""

    STEP = re.compile(r"(?m)^ {6}- name: ")
    JOB = re.compile(r"(?m)^ {2}(?=[a-z][a-z0-9-]*:\n)")

    def test_every_step_that_loads_the_services_has_their_slots(self):
        checked = 0
        for template in sorted((FACTORY / "templates").glob("factory-*.yml")):
            for job in self.JOB.split(template.read_text())[1:]:
                if "services.py" not in job:
                    continue
                # Slots set for the whole job (factory-smoke's stand-in services) count for every step.
                job_wide = set(re.findall(r'echo "(FACTORY_(?:EXEC_)?SVC_[0-9])=', job))
                for step in self.STEP.split(job)[1:]:
                    if "--mcp-config ${{ env.FACTORY_MCP_CONFIG }}" not in step:
                        continue
                    name = step.split("\n", 1)[0]
                    slots = set(re.findall(r"(FACTORY_(?:EXEC_)?SVC_[0-9]): \$\{\{ secrets\.", step)) | job_wide
                    self.assertTrue(slots, f"{template.name}: {name} loads the services' MCP config without their slots")
                    if not job_wide:
                        planning = {f"FACTORY_SVC_{n}" for n in range(1, 5)}
                        execution = {f"FACTORY_EXEC_SVC_{n}" for n in range(1, 3)}
                        self.assertIn(slots, (planning, execution), f"{template.name}: {name}")
                    checked += 1
        self.assertGreaterEqual(checked, 5)


if __name__ == "__main__":
    unittest.main()
