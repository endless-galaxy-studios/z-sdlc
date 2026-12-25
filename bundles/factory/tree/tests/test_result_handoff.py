"""The agent's result reaches the next job as a file (an artifact), never as a job output. GitHub drops a whole job
output when its log masking would change any part of it, says so only in the log, and leaves the job green: a reproduce
result was lost that way because the spec in it held `Bearer owner`, the Firestore emulator's public constant."""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

import yaml

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))
import render  # noqa: E402

AGENT = "anthropics/claude-code-action@"
KEEP, READ = "Keep the result for the next job", "Read the agent's result"
RESULT = {"status": "partially-reproduced", "summary": "Six errors show \u2014 \"as reported\", 100%.",
          "reason": "", "tried": ["Opened the deck; it's $HOME `whoami` \\n literal"], "failed_requests": [],
          "spec": {"path": "web/e2e/repro-42-deck.spec.ts",
                   "content": "const h = { Authorization: 'Bearer owner' };\n\ttest('x', async () => {});\n"},
          "ci_runs_spec": "yes"}


def workflows():
    for name, text in render.render_all(FACTORY, FACTORY / "templates").items():
        yield name, yaml.safe_load(text)["jobs"]


def step(job, name):
    return next((s for s in job["steps"] if s.get("name") == name), None)


def artifact(job, action):
    """The job's upload or download step of an agent's result, or None."""
    return next((s for s in job["steps"]
                 if f"actions/{action}@" in s.get("uses", "") and s["with"].get("name", "").endswith("-result")), None)


class TheResultIsAFile(unittest.TestCase):
    def test_no_job_output_carries_it(self):
        for name, jobs in workflows():
            for job_name, job in jobs.items():
                agent = any(AGENT in s.get("uses", "") for s in job.get("steps", []))
                for key, value in (job.get("outputs") or {}).items():
                    with self.subTest(workflow=name, job=job_name, output=key):
                        self.assertNotIn("structured_output", value)
                        # Nor by way of another step.
                        self.assertFalse(agent and key == "result")

    def test_every_agent_job_with_a_reader_keeps_it_and_every_reader_gets_it(self):
        readers = {}
        for name, jobs in workflows():
            for job_name, job in jobs.items():
                # A stage's wait job also has a RESULT, its own smoke wait's, which is no agent's.
                if any("steps.wait." not in (s.get("env") or {}).get("RESULT", "steps.wait.") for s in job.get("steps", [])) \
                        and not any(AGENT in s.get("uses", "") for s in job["steps"]):
                    readers[name, job_name] = jobs, job
        self.assertEqual(set(readers), {
            ("factory-implement.yml", "writer"), ("factory-implement.yml", "reproduce-report"),
            ("factory-improve.yml", "report"), ("factory-plan.yml", "writer"), ("factory-reply.yml", "act"),
            ("factory-revise-doc.yml", "writer"), ("factory-revise.yml", "writer"),
            ("factory-revise.yml", "finish-carry-on"), ("factory-triage.yml", "apply")})
        for (name, job_name), (jobs, job) in readers.items():
            with self.subTest(workflow=name, job=job_name):
                needs = [job["needs"]] if isinstance(job["needs"], str) else job["needs"]
                source = [j for j in needs if artifact(jobs[j], "upload-artifact")]
                self.assertEqual(len(source), 1, "one job it needs uploads the result")
                keeper = jobs[source[0]]
                up, down = artifact(keeper, "upload-artifact"), artifact(job, "download-artifact")
                # What every agent step of the job returned (planning has two: resumed or fresh), kept after it ran.
                agents = [s for s in keeper["steps"] if AGENT in s.get("uses", "")]
                for s in agents:
                    self.assertIn(f"steps.{s['id']}.outputs.structured_output", step(keeper, KEEP)["env"]["RESULT"])
                order = [keeper["steps"].index(s) for s in (*agents, step(keeper, KEEP), up)]
                self.assertEqual(order, sorted(order))
                # Kept when a later check in the agent's job refuses the work, so it can be recovered, for as long as
                # GitHub lets the reader be re-run; and a re-run of the agent's job replaces it.
                self.assertEqual({step(keeper, KEEP)["if"], up["if"]}, {"${{ !cancelled() }}"})
                self.assertEqual(up["with"], {"name": down["with"]["name"], "retention-days": 30, "overwrite": True,
                                              "path": "${{ runner.temp }}/result",
                                              "if-no-files-found": "error"})
                self.assertEqual(down["with"]["path"], "${{ runner.temp }}/result")
                self.assertEqual(step(job, READ)["id"], "result")
                # Read whenever the agent job ran: always, but for a reply that no classifier read.
                when = "needs.intake.outputs.mode == 'classify'" if name == "factory-reply.yml" else None
                self.assertEqual([down.get("if"), step(job, READ).get("if")], [when, when])
                using = [i for i, s in enumerate(job["steps"]) if "RESULT" in (s.get("env") or {})]
                self.assertLess(job["steps"].index(down), job["steps"].index(step(job, READ)))
                self.assertLess(job["steps"].index(step(job, READ)), using[0])
                for i in using:
                    self.assertEqual(job["steps"][i]["env"]["RESULT"], "${{ steps.result.outputs.json }}")
                # The evidence manifest holds the agent's captions, so it goes the same way.
                shown = [s["env"]["EVIDENCE_MANIFEST"] for s in job["steps"] if "EVIDENCE_MANIFEST" in (s.get("env") or {})]
                packs = any(s.get("name") == "Pack the browser evidence" for s in keeper["steps"])
                # Only the job that posts what the run left reads it, not the one that hands a carried-on draft over.
                posts = packs and job_name != "finish-carry-on"
                self.assertEqual(shown, ["${{ steps.result.outputs.evidence }}"] if posts else [])
                self.assertEqual("steps.evidence.outputs.manifest" in str(step(keeper, KEEP)), packs)
                self.assertNotIn("steps.evidence.outputs.manifest", str(keeper.get("outputs")))

    def carried(self, keeper, reader, text, evidence=""):
        """What the reader's step gives the steps after it, from what the agent step returned."""
        with tempfile.TemporaryDirectory() as tmp:
            output = pathlib.Path(tmp, "output")
            env = {"PATH": os.environ["PATH"], "RUNNER_TEMP": tmp, "GITHUB_OUTPUT": str(output)}
            for run, more in ((step(keeper, KEEP)["run"], {"RESULT": text, "EVIDENCE": evidence}), (step(reader, READ)["run"], {})):
                subprocess.run(["bash", "-e", "-c", run], env={**env, **more}, check=True, capture_output=True)
            line, *rest = output.read_text().splitlines()
            # A job that packs no browser evidence reads none.
            self.assertEqual(rest, [f"evidence={evidence}"] if "evidence.json" in step(reader, READ)["run"] else [])
            return line.removeprefix("json=")

    def test_it_arrives_as_it_was_returned(self):
        jobs = dict(workflows())["factory-implement.yml"]
        for text in (json.dumps(RESULT, ensure_ascii=False), json.dumps(RESULT)):
            self.assertEqual(self.carried(jobs["reproduce"], jobs["reproduce-report"], text, '{"files": []}'), text)
        # A resolve that merged cleanly runs no agent: its writer reads an empty result, as before.
        jobs = dict(workflows())["factory-revise.yml"]
        self.assertEqual(self.carried(jobs["revise"], jobs["writer"], ""), "")

    def test_a_reproduction_that_quotes_the_emulators_constant_is_posted(self):
        jobs = dict(workflows())["factory-implement.yml"]
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp, "result.json")
            path.write_text(self.carried(jobs["reproduce"], jobs["reproduce-report"], json.dumps(RESULT)))
            r = subprocess.run([sys.executable, "-I", str(FACTORY / "reproduce_report.py"), str(path), "42",
                                "https://github.com/acme/app/actions/runs/1", tmp], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("Bearer owner", pathlib.Path(tmp, "comment.md").read_text())


if __name__ == "__main__":
    unittest.main()
