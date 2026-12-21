"""The planning stages' smoke job (factory-smoke's planning-sandbox job, D2 rule 5, D3): it runs on the planning tier
in the planning stages' job setup, and the workflow policy lets that one job, and no other smoke job, use the
planning runners, environment and service slots. The planning tool policy is implement's, which smoke runs
(WebFetch included, CD 2026-12-21); planning's sandbox settings add WebFetch(domain:*) (D3 rule 5)."""

import pathlib
import shlex
import sys
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import render  # noqa: E402

try:
    import yaml  # noqa: F401
    import workflow_policy as policy  # noqa: E402
    HAS_YAML = True
except ImportError:
    HAS_YAML = False


@unittest.skipUnless(HAS_YAML, "needs PyYAML")
class PlanningProbe(unittest.TestCase):
    def setUp(self):
        self.assertEqual(policy.configure(FACTORY), [])
        smoke = yaml.safe_load(render.render_all(FACTORY, FACTORY / "templates")["factory-smoke.yml"])
        self.workflow_env = smoke.get("env") or {}
        self.jobs = smoke["jobs"]
        self.probe = self.jobs["planning-sandbox"]

    def failures(self, name, job):
        return policy.job_failures(name, job, self.workflow_env, FACTORY, "factory-smoke.yml", set())

    def test_it_runs_where_the_planning_stages_run(self):
        self.assertIn(policy.PLANNING_LABEL, self.probe["runs-on"])
        self.assertEqual(self.probe["environment"], policy.PLANNING_ENVIRONMENT)
        run = "\n".join(str(s.get("run", "")) for s in self.probe["steps"])
        self.assertIn("planning-services.sh", run)  # the reader password, held by pgbouncer
        self.assertIn("python3 -I .github/factory/services.py .github/factory/services.json plan", run)
        agent = next(s for s in self.probe["steps"] if str(s.get("uses", "")).startswith(policy.ACTION))
        self.assertIn("planning-sandbox.settings.json", agent["with"]["settings"])
        self.assertEqual(set(agent["env"]), policy.SERVICE_SLOTS | policy.EXEC_SERVICE_SLOTS)

    def test_no_other_smoke_job_may_use_the_planning_tier(self):
        failures = self.failures("bash-sandbox-on-planning", self.probe)
        self.assertTrue(any("only the planning workflows may run on" in f for f in failures), failures)
        self.assertTrue(any("FACTORY_SVC_1 reaches the agent" in f for f in failures), failures)

    def test_the_probe_reads_the_services_it_must_reach_and_the_verdict_its_own_copy(self):
        # The probe's copy is read-only to it; the verdict's is out of its reach (D2 rule 4).
        agent = next(s for s in self.probe["steps"] if str(s.get("uses", "")).startswith(policy.ACTION))
        self.assertIn("sandbox_probe.py /opt/factory-probe/services\n", agent["with"]["prompt"])
        run = "\n".join(str(s.get("run", "")) for s in self.probe["steps"])
        self.assertIn('expected = "/usr/local/bin/python3 -I /opt/factory-probe/sandbox_probe.py /opt/factory-probe/services"', run)
        self.assertIn('"$CHECKS/sandbox_check.py" "$CHECKS/agent.txt" "$CHECKS/planning-probe.services" ||', run)
        # The planning database through pgbouncer is one of them, when planning.json names one.
        self.assertRegex(run, r'echo "planning-db [0-9]+" >> "\$services"')

    def test_the_probe_must_run_on_the_planning_tier(self):
        moved = {**self.probe, "runs-on": ["self-hosted", self.jobs["smoke"]["runs-on"][1]]}
        failures = self.failures("planning-sandbox", moved)
        self.assertTrue(any("sandbox probe must run on" in f for f in failures), failures)


class PlanningToolPolicy(unittest.TestCase):
    def words(self, name):
        return shlex.split((FACTORY / name).read_text())

    def test_plan_is_implement(self):
        """plan-tools.args has no probe of its own in factory-smoke: it is implement's (probed by implement-tools),
        WebFetch included (CD, 2026-12-21: implement has it too), with the same denies. WebFetch runs outside the Bash
        sandbox; what opens planning's Bash proxy to every host is its settings' WebFetch(domain:*) (D3 rule 5)."""
        plan, implement = self.words("plan-tools.args"), self.words("implement-tools.args")
        tools = lambda w: set(w[w.index("--tools") + 1].split(","))  # noqa: E731
        allowed = lambda w: set(w[w.index("--allowedTools") + 1:w.index("--disallowedTools")])  # noqa: E731
        denies = lambda w: w[w.index("--disallowedTools"):]  # noqa: E731 - every deny rule, in order
        self.assertIn("WebFetch", tools(plan))
        self.assertEqual(tools(plan), tools(implement))
        self.assertEqual(allowed(plan), allowed(implement))
        self.assertEqual(denies(plan), denies(implement))


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAS_YAML, "needs PyYAML")
class ServiceSlotTiers(unittest.TestCase):
    """A planning credential stays in its tier: FACTORY_SVC_n only in planning agent jobs. FACTORY_EXEC_SVC_n is in
    implement, revise and the planning agent jobs, since an entry with an execution stage may serve the planning
    stages too (CD, 2026-12-19). Either only where the job builds its settings with services.py, which masks every
    slot (process/factory.md, D2 rule 9, D3)."""

    def setUp(self):
        self.assertEqual(policy.configure(FACTORY), [])
        rendered = render.render_all(FACTORY, FACTORY / "templates")
        self.flows = {name: yaml.safe_load(rendered[name]) for name in ("factory-implement.yml", "factory-revise.yml", "factory-plan.yml", "factory-revise-doc.yml")}

    def agent_job(self, workflow):
        jobs = self.flows[workflow]["jobs"]
        name = next(n for n, j in jobs.items() if any(str(s.get("uses", "")).startswith(policy.ACTION)
                                                      for s in j.get("steps", [])))
        return name, jobs[name]

    def failures(self, workflow, name, job):
        flow = self.flows[workflow]
        return policy.job_failures(name, job, flow.get("env") or {}, FACTORY, workflow, set())

    def with_agent_env(self, job, env):
        steps = [dict(s, env={**(s.get("env") or {}), **env}) if str(s.get("uses", "")).startswith(policy.ACTION) else s
                 for s in job["steps"]]
        return dict(job, steps=steps)

    EXECUTION = ("factory-implement.yml", "factory-revise.yml")

    def agent_env_problems(self, workflow, agent, bare=False):
        """The agent step's env, exactly: its slots (the execution workflows, implement and revise, hold
        FACTORY_EXEC_SVC_1..4; the planning workflows, plan and revise-doc, FACTORY_SVC_1..4 and FACTORY_EXEC_SVC_1..4), and
        MCP_DISCOVERY_CACHE, as the string "0", in all four (an unlisted key would carry any value, a token
        included, past the guards). `bare` is the planning brief rewrite: no slot, nothing judges it, no env at all."""
        want = policy.EXEC_SERVICE_SLOTS if workflow in self.EXECUTION else policy.SERVICE_SLOTS | policy.EXEC_SERVICE_SLOTS
        env = dict(agent.get("env") or {})
        problems = []
        if bare:
            return [f"env keys {sorted(env)}, expected none"] if env else []
        cache = env.pop("MCP_DISCOVERY_CACHE", None)
        if cache != "0":
            problems.append(f"MCP_DISCOVERY_CACHE is {cache!r}, expected '0'")
        if set(env) != want:
            problems.append(f"env keys {sorted(env)}, expected {sorted(want)}")
        return problems

    def test_the_rendered_workflows_hold(self):
        for workflow in self.flows:
            name, job = self.agent_job(workflow)
            self.assertEqual(self.failures(workflow, name, job), [], workflow)
            agent = next(s for s in job["steps"] if str(s.get("uses", "")).startswith(policy.ACTION))
            self.assertEqual(self.agent_env_problems(workflow, agent), [], workflow)

    def test_the_cache_switch_is_not_a_free_env_key(self):
        for workflow, bad in (("factory-plan.yml", "1"), ("factory-plan.yml", "${{ github.token }}"),
                              ("factory-revise-doc.yml", "${{ github.token }}"),
                              ("factory-implement.yml", "${{ github.token }}"), ("factory-revise.yml", "${{ github.token }}")):
            name, job = self.agent_job(workflow)
            moved = self.with_agent_env(job, {"MCP_DISCOVERY_CACHE": bad})
            agent = next(s for s in moved["steps"] if str(s.get("uses", "")).startswith(policy.ACTION))
            self.assertNotEqual(self.agent_env_problems(workflow, agent), [], (workflow, bad))

    def test_an_unlisted_key_on_an_execution_agent_step_is_caught(self):
        for workflow in self.flows:
            name, job = self.agent_job(workflow)
            moved = self.with_agent_env(job, {"FOO": "${{ github.token }}"})
            agent = next(s for s in moved["steps"] if str(s.get("uses", "")).startswith(policy.ACTION))
            self.assertIn("env keys", " ".join(self.agent_env_problems(workflow, agent)), workflow)

    def test_every_planning_agent_step_pins_the_cache_switch(self):
        # Every step that loads the MCP config, the brief rewrite included, not only the first agent step.
        for workflow in ("factory-plan.yml", "factory-revise-doc.yml"):
            _, job = self.agent_job(workflow)
            agents = [s for s in job["steps"] if str(s.get("uses", "")).startswith(policy.ACTION)
                      and "--mcp-config" in s["with"]["claude_args"]]
            self.assertGreaterEqual(len(agents), 1, workflow)
            for step in agents:
                self.assertEqual(self.agent_env_problems(workflow, step, bare=step.get("id") == "shorten"), [],
                                 f"{workflow}: {step.get('name')}")

    def test_both_tiers_have_four_slots_in_services_py_the_policy_and_the_agent_steps(self):
        import services
        self.assertEqual(policy.EXEC_SERVICE_SLOTS, set(services.EXEC_SLOTS))
        self.assertEqual(policy.SERVICE_SLOTS, set(services.SLOTS))
        self.assertEqual(len(policy.EXEC_SERVICE_SLOTS), 4)
        for workflow in self.flows:
            _, agent = self.agent_job(workflow)
            step = next(s for s in agent["steps"] if str(s.get("uses", "")).startswith(policy.ACTION))
            slots = {k: v for k, v in step["env"].items() if k.startswith("FACTORY_EXEC_SVC_")}
            self.assertEqual(slots, {f"FACTORY_EXEC_SVC_{n}": f"${{{{ secrets.FACTORY_EXEC_SVC_{n} }}}}" for n in range(1, 5)},
                             workflow)

    def mcp_failures(self, workflow, job):
        name, _ = self.agent_job(workflow)
        return [f for f in self.failures(workflow, name, job) if "MCP" in f or "mcp" in f]

    def test_every_job_that_wires_services_has_the_mcp_check(self):
        for workflow in self.flows:
            name, job = self.agent_job(workflow)
            self.assertEqual(policy.mcp_check_failures(name, job["steps"]), [], workflow)
            self.assertEqual(sum(1 for s in job["steps"] if s.get("id") == "mcp"), 1, workflow)

    def test_the_policy_refuses_a_job_whose_mcp_check_was_dropped_moved_or_weakened(self):
        for workflow in self.flows:
            _, job = self.agent_job(workflow)
            steps = job["steps"]
            i = next(n for n, s in enumerate(steps) if s.get("id") == "mcp")
            package = next(n for n, s in enumerate(steps) if s.get("id") == "package")
            first = next(n for n, s in enumerate(steps) if str(s.get("uses", "")).startswith(policy.ACTION))
            cases = {
                "dropped": steps[:i] + steps[i + 1:],
                "before the agent": steps[:first] + [steps[i]] + [s for n, s in enumerate(steps[first:], first) if n != i],
                "another list": steps[:i] + [dict(steps[i], run=steps[i]["run"].replace("mcp-expected", "other"))] + steps[i + 1:],
                "skipped on failure": steps[:i] + [dict(steps[i], **{"if": "steps.claude.outcome == 'success'"})] + steps[i + 1:],
                "package not gated": steps[:package] + [dict(steps[package], **{"if": "always()"})] + steps[package + 1:],
                "no expected list": [dict(s, run=str(s["run"]).replace(' "$CHECKS/mcp-expected.json"\n', "\n"))
                                     if "services.py .github/factory/services.json" in str(s.get("run", "")) else s
                                     for s in steps],
            }
            for why, changed in cases.items():
                self.assertNotEqual(self.mcp_failures(workflow, dict(job, steps=changed)), [], f"{workflow}: {why}")
            cache = self.with_agent_env(job, {"MCP_DISCOVERY_CACHE": "1"})
            self.assertNotEqual(self.mcp_failures(workflow, cache), [], f"{workflow}: cache on")

    def test_a_planning_slot_never_reaches_an_execution_job(self):
        name, job = self.agent_job("factory-implement.yml")
        moved = self.with_agent_env(job, {"FACTORY_SVC_1": "${{ secrets.FACTORY_SVC_1 }}"})
        self.assertIn(f"{name}: Implement env FACTORY_SVC_1 reaches the agent", self.failures("factory-implement.yml", name, moved))

    def test_an_execution_slot_reaches_a_planning_job_only_as_its_own_secret_beside_services_py(self):
        # An entry for both tiers is in an execution slot, so the planning agent steps hold them too (CD, 2026-12-19).
        name, job = self.agent_job("factory-plan.yml")
        self.assertEqual(self.failures("factory-plan.yml", name, job), [])
        swapped = self.with_agent_env(job, {"FACTORY_EXEC_SVC_1": "${{ secrets.FACTORY_EXEC_SVC_2 }}"})
        self.assertTrue(any("FACTORY_EXEC_SVC_1 reaches the agent" in f
                            for f in self.failures("factory-plan.yml", name, swapped)))
        unbuilt = dict(job, steps=[dict(s, run=str(s["run"]).replace("python3 -I .github/factory/services.py", "true"))
                                   if "services.py" in str(s.get("run", "")) else s for s in job["steps"]])
        self.assertTrue(any("FACTORY_EXEC_SVC_1 reaches the agent" in f
                            for f in self.failures("factory-plan.yml", name, unbuilt)))

    def test_an_execution_slot_needs_services_py(self):
        name, job = self.agent_job("factory-implement.yml")
        unbuilt = dict(job, steps=[dict(s, run=str(s["run"]).replace("python3 -I .github/factory/services.py", "true"))
                                   if "services.py" in str(s.get("run", "")) else s for s in job["steps"]])
        self.assertTrue(any("FACTORY_EXEC_SVC_1 reaches the agent" in f
                            for f in self.failures("factory-implement.yml", name, unbuilt)))



@unittest.skipUnless(HAS_YAML, "needs PyYAML")
class McpServicesProbe(unittest.TestCase):
    """factory-smoke's mcp-services job runs two agent steps, and claude-code-action writes every run's execution
    output to one fixed path: the verdict must read a copy of the first, never the second's file twice."""

    def setUp(self):
        smoke = yaml.safe_load(render.render_all(FACTORY, FACTORY / "templates")["factory-smoke.yml"])
        self.job = smoke["jobs"]["mcp-services"]

    def test_the_planning_transcript_is_copied_before_the_next_agent_step(self):
        steps = self.job["steps"]
        ids = [s.get("id") for s in steps]
        copy = next(i for i, s in enumerate(steps) if "mcp-plan-execution.json" in str(s.get("run", "")))
        self.assertLess(ids.index("plan"), copy)
        self.assertLess(copy, ids.index("exec"))
        verdict = next(s for s in steps if "authorization-sha256" in str(s.get("run", "")))
        self.assertIn("$RUNNER_TEMP/mcp-plan-execution.json", verdict["run"])
        self.assertNotIn("steps.plan.outputs.execution_file", str(verdict.get("env", {})))
