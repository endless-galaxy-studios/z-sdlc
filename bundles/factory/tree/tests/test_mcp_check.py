"""Tests for mcp_check.py: an agent run whose MCP service didn't connect fails, judged from the runtime's init
event against a list written before the agent, and the templates run that check from the frozen copy between the
agent step and packaging."""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import mcp_check  # noqa: E402
import render  # noqa: E402

try:
    import yaml
    HAS_YAML = True
except ImportError:
    HAS_YAML = False

TOOLS = ["mcp__memory__search", "mcp__memory__get"]
EXPECTED = {"stage": "implement", "services": [{"name": "memory", "tools": TOOLS}]}
# The shape of a real init event: a server's status and source, and every tool its servers offer.
CONNECTED = {"name": "memory", "status": "connected", "source": "dynamic"}
OFFERED = ["mcp__memory__search", "mcp__memory__get", "mcp__memory__not_allowed", "mcp__other__x"]


def init(servers, tools=OFFERED):
    return {"type": "system", "subtype": "init", "mcp_servers": servers, "tools": ["Bash", *tools]}


def judge(servers=(CONNECTED,), expected=EXPECTED, tools=OFFERED):
    return mcp_check.assess(expected, [{"type": "assistant"}, init(list(servers), tools), {"type": "result"}])[0]


class Judge(unittest.TestCase):
    def test_connected_with_its_tools_passes(self):
        self.assertEqual(judge(), [])
        # A server the stage doesn't expect (context7) is neither required nor refused.
        self.assertEqual(judge([CONNECTED, {"name": "context7", "status": "failed"}]), [])

    def test_any_other_status_fails_naming_server_and_status(self):
        for status in ("failed", "pending", "needs-auth", "disabled"):
            self.assertEqual(judge([dict(CONNECTED, status=status)]), [("memory", f"status {status}")], status)

    def test_an_odd_status_is_not_echoed(self):
        # Only the documented statuses are echoed: not a trailing newline (`$` would let it through), not any token.
        for odd in ("x\n::error::y", "failed\n", "anything", "a" * 30, "Failed", ""):
            self.assertEqual(judge([dict(CONNECTED, status=odd)]), [("memory", "status unrecognized")], repr(odd))
        self.assertEqual(judge([dict(CONNECTED, status=None)]), [("memory", "status unrecognized")])

    def test_an_absent_server_fails(self):
        self.assertEqual(judge([]), [("memory", "absent from the init event")])
        self.assertEqual(mcp_check.assess(EXPECTED, [{"type": "system", "subtype": "init"}])[0],
                         [("memory", "absent from the init event")])

    def test_a_server_listed_twice_fails(self):
        self.assertEqual(judge([CONNECTED, CONNECTED]), [("memory", "listed twice")])
        self.assertEqual(judge([CONNECTED, dict(CONNECTED, status="failed")]), [("memory", "listed twice")])

    def test_no_init_event_fails(self):
        self.assertEqual(mcp_check.assess(EXPECTED, [])[0], [("memory", "no init event in the execution file (the agent may not have started)")])
        self.assertEqual(mcp_check.assess(EXPECTED, [{"type": "result"}])[0], [("memory", "no init event in the execution file (the agent may not have started)")])

    def test_a_missing_listed_tool_fails(self):
        self.assertEqual(judge(tools=["mcp__memory__search"]), [("memory", "connected but doesn't offer mcp__memory__get")])
        # Another server's tool of the same name doesn't count.
        self.assertEqual(len(judge(tools=["mcp__memory__search", "mcp__other__get"])), 1)

    def test_tool_names_are_compared_verbatim(self):
        self.assertEqual(len(judge(tools=["memory__search", "mcp__memory__get"])), 1)

    def test_a_server_that_isnt_connected_isnt_judged_by_its_tools(self):
        self.assertEqual(judge([dict(CONNECTED, status="failed")], tools=[]), [("memory", "status failed")])

    def test_every_failing_service_is_named(self):
        expected = {"stage": "revise", "services": [{"name": "a", "tools": []}, {"name": "b", "tools": ["mcp__b__t"]}]}
        problems = mcp_check.assess(expected, [init([{"name": "a", "status": "failed"}, {"name": "b", "status": "connected"}], [])])[0]
        self.assertEqual(problems, [("a", "status failed"), ("b", "connected but doesn't offer mcp__b__t")])

    def test_no_mcp_services_passes_whatever_the_run_holds(self):
        self.assertEqual(mcp_check.assess({"stage": "implement", "services": []}, [])[0], [])
        self.assertEqual(mcp_check.assess({"stage": "implement", "services": []}, [init([])])[0], [])

    def test_a_rejected_entry_for_another_server_is_ignored(self):
        event = init([CONNECTED])
        event["mcp_server_errors"] = [{"name": "context7", "type": "invalid_config", "message": "bad"}]
        self.assertEqual(mcp_check.assess(EXPECTED, [event])[0], [])
        event["mcp_server_errors"] = [{"name": "memory", "type": "invalid_config", "message": "bad"}]
        self.assertEqual(mcp_check.assess(EXPECTED, [event])[0], [])  # it connected: the verdict is the status

    def test_a_rejected_expected_server_says_why_without_the_message(self):
        for kind in ("unknown_type", "url_missing_type", "invalid_config", "reserved_name"):
            event = init([])
            event["mcp_server_errors"] = [{"name": "memory", "type": kind, "message": "Bearer s3cret ::error::x"}]
            problems = mcp_check.assess(EXPECTED, [event])[0]
            self.assertEqual(problems, [("memory", f"rejected by config validation ({kind})")], kind)
            self.assertNotIn("s3cret", str(problems))
        for odd in ("something_else", "x\n::error::", None, 7):
            event = init([])
            event["mcp_server_errors"] = [{"name": "memory", "type": odd, "message": "m"}]
            self.assertEqual(mcp_check.assess(EXPECTED, [event])[0], [("memory", "rejected by config validation")], odd)
        for odd in (["invalid_config"], {"a": "invalid_config"}):  # unhashable: must not crash the check
            event = init([])
            event["mcp_server_errors"] = [{"name": "memory", "type": odd, "message": "m"}]
            self.assertEqual(mcp_check.assess(EXPECTED, [event])[0], [("memory", "rejected by config validation")], odd)
        event = init([])
        event["mcp_server_errors"] = "garbage"
        self.assertEqual(mcp_check.assess(EXPECTED, [event])[0], [("memory", "absent from the init event")])

    def test_only_a_top_level_init_event_counts(self):
        nested = {"type": "user", "message": {"content": [{"type": "tool_result", "content": init([CONNECTED])}]},
                  "init": init([CONNECTED])}
        self.assertEqual(mcp_check.assess(EXPECTED, [nested])[0], [("memory", "no init event in the execution file (the agent may not have started)")])
        # The first top-level init is the one judged.
        self.assertEqual(len(mcp_check.assess(EXPECTED, [init([dict(CONNECTED, status="failed")]), init([CONNECTED])])[0]), 1)

    def test_an_unreadable_list_fails(self):
        for bad in ({}, {"services": "x"}, {"services": [5]}, {"services": [{"name": ["x"]}]},
                    {"services": [{"name": "memory", "tools": 3}]}, {"services": [{"name": "memory", "tools": [1]}]}, [1]):
            self.assertEqual(mcp_check.assess(bad, [init([CONNECTED])])[0], [("expected list", "unreadable")], bad)

    def test_an_unreadable_init_event_is_its_own_cause(self):
        for bad in (dict(init([CONNECTED]), mcp_servers="x"), dict(init([CONNECTED]), mcp_servers=[5]),
                    dict(init([CONNECTED]), mcp_servers=[{"name": ["x"]}]), dict(init([CONNECTED]), tools="x"),
                    dict(init([CONNECTED]), tools=["ok", 3])):
            self.assertEqual(mcp_check.assess(EXPECTED, [bad])[0], [("init event", "unreadable")], bad)


class Cap(unittest.TestCase):
    def test_a_long_cause_is_cut_with_a_count(self):
        items = [f"service-{n}: status failed" for n in range(40)]
        why = mcp_check.cap(items)
        self.assertLessEqual(len(why), 340)
        self.assertRegex(why, r"; … and \d+ more$")
        self.assertEqual(mcp_check.cap(items[:2]), "service-0: status failed; service-1: status failed")

    def test_one_cause_over_the_cap_is_marked_cut(self):
        long = "memory: connected but doesn't offer " + ", ".join(f"mcp__memory__tool_{n}" for n in range(30))
        why = mcp_check.cap([long])
        self.assertTrue(why.startswith(long[:300]), why)
        self.assertRegex(why, r"… \(\d+ more characters\)$")
        self.assertEqual(why, f"{long[:300]}… ({len(long) - 300} more characters)")
        self.assertTrue(mcp_check.cap([long, "b: status failed", "c: status failed"]).endswith("; … and 2 more"))


class Script(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        self.summary, self.output = self.dir / "summary", self.dir / "output"
        for f in (self.summary, self.output):
            f.write_text("")

    def tearDown(self):
        self.tmp.cleanup()

    def run_check(self, expected, messages):
        paths = []
        for name, data in (("expected.json", expected), ("exec.json", messages)):
            path = self.dir / name
            if data is not None:
                path.write_text(data if isinstance(data, str) else json.dumps(data))
            paths.append(str(path))
        env = {**os.environ, "GITHUB_STEP_SUMMARY": str(self.summary), "GITHUB_OUTPUT": str(self.output)}
        return subprocess.run([sys.executable, "-I", str(FACTORY / "mcp_check.py"), *paths], env=env,
                              capture_output=True, text=True)

    def test_passes_quietly(self):
        r = self.run_check(EXPECTED, [init([CONNECTED])])
        self.assertEqual((r.returncode, r.stdout, self.summary.read_text(), self.output.read_text()), (0, "", "", ""))

    def test_failure_names_server_and_status_in_log_summary_and_output(self):
        r = self.run_check(EXPECTED, [init([dict(CONNECTED, status="failed")])])
        self.assertEqual(r.returncode, 1)
        self.assertIn("::error::an MCP service this stage needs didn't connect: memory: status failed", r.stdout)
        self.assertIn("### An MCP service didn't connect (implement)", self.summary.read_text())
        self.assertIn("- `memory`: status failed", self.summary.read_text())
        self.assertEqual(self.output.read_text(), "why=memory: status failed\n")

    def test_missing_or_broken_files_fail_closed(self):
        self.assertEqual(self.run_check(None, [init([CONNECTED])]).returncode, 1)  # no expected list
        (self.dir / "exec.json").unlink()
        self.assertEqual(self.run_check(EXPECTED, None).returncode, 1)  # no execution file
        self.assertEqual(self.run_check(EXPECTED, "not json").returncode, 1)
        self.assertEqual(self.run_check(EXPECTED, {"type": "system"}).returncode, 1)  # not an array
        self.assertEqual(self.run_check("{", [init([CONNECTED])]).returncode, 1)

    def test_every_way_to_fail_still_names_a_cause(self):
        for bad in ([1], {"services": [{"name": ["x"]}]}, {"services": [5]}, {"services": [{"name": "memory", "tools": 3}]}):
            self.output.write_text("")
            r = self.run_check(bad, [init([CONNECTED])])
            self.assertEqual(r.returncode, 1, bad)
            self.assertEqual(self.output.read_text(), "why=expected list: unreadable\n", bad)
        self.output.write_text("")
        self.assertEqual(self.run_check(EXPECTED, [dict(init([CONNECTED]), tools=["ok", 3])]).returncode, 1)
        self.assertEqual(self.output.read_text(), "why=init event: unreadable\n")

    def test_a_document_nested_too_deep_for_json_fails_with_a_cause(self):
        self.output.write_text("")
        r = self.run_check(EXPECTED, "[" * 100000)
        self.assertEqual(r.returncode, 1)
        self.assertTrue(self.output.read_text().startswith("why="))

    def test_the_output_is_written_even_when_the_summary_cant_be(self):
        env_summary = self.summary
        self.summary = self.dir / "no-such-dir" / "summary"  # opening it fails
        try:
            r = self.run_check(EXPECTED, [init([dict(CONNECTED, status="failed")])])
        finally:
            self.summary = env_summary
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.output.read_text(), "why=memory: status failed\n")

    def test_no_mcp_services_with_no_execution_file_passes(self):
        self.assertEqual(self.run_check({"stage": "implement", "services": []}, None).returncode, 0)


SOFT = {"stage": "plan", "services": [{"name": "memory", "tools": TOOLS},
                                      {"name": "sentry", "tools": ["mcp__sentry__find_issues"], "required": False}]}
SENTRY = {"name": "sentry", "status": "connected", "source": "dynamic"}
SENTRY_TOOLS = [*OFFERED, "mcp__sentry__find_issues"]


class SoftServices(unittest.TestCase):
    """A server with `required: false` that can't connect, or lacks a listed tool, doesn't fail the run: it lands in
    soft_missing. The run's other servers are judged as before."""

    def assess(self, servers, tools=SENTRY_TOOLS, expected=SOFT):
        return mcp_check.assess(expected, [init(list(servers), tools)])

    def test_a_soft_server_that_is_connected_with_its_tools_is_neither(self):
        self.assertEqual(self.assess([CONNECTED, SENTRY]), ([], []))

    def test_every_outage_is_soft_for_a_soft_server(self):
        # Not connected, whatever the documented status, and absent from the init event.
        for status in ("failed", "pending", "needs-auth", "disabled"):
            problems, soft = self.assess([CONNECTED, dict(SENTRY, status=status)])
            self.assertEqual(problems, [], status)
            self.assertEqual([(n, c) for n, _, c in soft], [("sentry", "not-connected")], status)
        problems, soft = self.assess([CONNECTED])
        self.assertEqual((problems, [(n, w, c) for n, w, c in soft]),
                         ([], [("sentry", "absent from the init event", "not-connected")]))

    def test_a_defect_is_hard_even_for_a_soft_server(self):
        # Config that was rejected, a name listed twice and a status the runtime never documents are not outages.
        for status in ("weird", None, "Failed", "x\n::error::y"):
            problems, soft = self.assess([CONNECTED, dict(SENTRY, status=status)])
            self.assertEqual((problems, soft), ([("sentry", "status unrecognized")], []), repr(status))
        self.assertEqual(self.assess([CONNECTED, SENTRY, SENTRY]), ([("sentry", "listed twice")], []))
        init_event = init([CONNECTED], SENTRY_TOOLS)
        init_event["mcp_server_errors"] = [{"name": "sentry", "type": "invalid_config", "message": "SECRET text"}]
        self.assertEqual(mcp_check.assess(SOFT, [init_event]),
                         ([("sentry", "rejected by config validation (invalid_config)")], []))

    def test_a_missing_listed_tool_is_soft_and_names_the_tool(self):
        problems, soft = self.assess([CONNECTED, SENTRY], tools=OFFERED)
        self.assertEqual(problems, [])
        self.assertEqual(soft, [("sentry", "connected but doesn't offer mcp__sentry__find_issues",
                                 "tool-missing=find_issues")])
        two = {"stage": "plan", "services": [{"name": "sentry", "required": False,
                                              "tools": ["mcp__sentry__a", "mcp__sentry__b", "mcp__sentry__c"]}]}
        self.assertEqual([c for _, _, c in mcp_check.assess(two, [init([SENTRY], ["mcp__sentry__b"])])[1]],
                         ["tool-missing=a+c"])

    def test_a_required_server_beside_a_soft_one_still_fails(self):
        problems, soft = self.assess([dict(CONNECTED, status="failed"), dict(SENTRY, status="failed")])
        self.assertEqual(problems, [("memory", "status failed")])
        self.assertEqual([n for n, _, _ in soft], ["sentry"])
        self.assertFalse(hasattr(mcp_check, "judge"), "assess() is the one API")

    def test_required_defaults_to_true_and_true_is_hard(self):
        for entry in ({}, {"required": True}):
            expected = {"stage": "plan", "services": [{"name": "sentry", "tools": [], **entry}]}
            problems, soft = mcp_check.assess(expected, [init([dict(SENTRY, status="failed")])])
            self.assertEqual((problems, soft), ([("sentry", "status failed")], []), entry)

    def test_a_run_that_cant_be_judged_fails_whatever_is_required(self):
        only_soft = {"stage": "plan", "services": [SOFT["services"][1]]}
        # No init event: the run can't be judged, so it isn't a soft miss (and a planning session isn't kept).
        self.assertEqual(mcp_check.assess(only_soft, [{"type": "assistant"}]),
                         ([("sentry", "no init event in the execution file (the agent may not have started)")], []))
        self.assertEqual(mcp_check.assess(only_soft, [{"type": "system", "subtype": "init", "mcp_servers": 7}]),
                         ([("init event", "unreadable")], []))
        for bad in ({"stage": "plan", "services": [{"name": "sentry", "tools": [], "required": "no"}]},
                    {"stage": "plan", "services": [{"name": "sentry", "tools": [], "required": None}]}):
            self.assertEqual(mcp_check.assess(bad, [init([SENTRY])]), ([("expected list", "unreadable")], []))

    def test_the_soft_output_is_codes_with_a_plain_cap(self):
        soft = [("sentry", "status failed", "not-connected"), ("typesense", "x", "tool-missing=search+get")]
        self.assertEqual(mcp_check.soft_output(soft), "sentry:not-connected,typesense:tool-missing=search+get")
        many = [(f"s{n}", "x", "not-connected") for n in range(12)]
        self.assertEqual(mcp_check.soft_output(many).count(":"), mcp_check.SOFT_CAP)

    def test_the_output_round_trips_into_the_guards_notice_parser(self):
        # mcp_check.py is frozen alone, so the format is written in both files; this holds them together.
        import implement_guard as guard
        soft = [("sentry", "w", "not-connected"), ("typesense", "w", "tool-missing=search_cards+get"),
                ("a-b", "w", "tool-missing=x_1")]
        raw = mcp_check.soft_output(soft)
        self.assertEqual(guard.soft_pairs(raw), [("sentry", None), ("typesense", ["search_cards", "get"]), ("a-b", ["x_1"])])
        self.assertNotIn("couldn't read", guard.soft_notice(raw))
        self.assertEqual(guard.soft_union(raw), raw)
        # And what the services' name and tool grammars allow is what the parser takes.
        import services
        for name in ("a", "a" * 31, "a-b-c9"):
            self.assertTrue(services.NAME.match(name))
            self.assertIsNotNone(guard.SOFT_PAIR.fullmatch(f"{name}:not-connected"), name)
        for tool in ("a", "A_b-9", "t" * 64):
            self.assertTrue(services.TOOL.match(tool))
            self.assertIsNotNone(guard.SOFT_PAIR.fullmatch(f"x:tool-missing={tool}"), tool)


class NameCaps(unittest.TestCase):
    def test_a_longest_tool_name_survives_plain(self):
        import services
        tool = "t" * 64
        self.assertTrue(services.TOOL.match(tool))
        self.assertEqual(mcp_check.plain(tool), tool)
        expected = {"stage": "plan", "services": [{"name": "s", "required": False, "tools": [f"mcp__s__{tool}"]}]}
        problems, soft = mcp_check.assess(expected, [init([{"name": "s", "status": "connected"}], [])])
        self.assertEqual([c for _, _, c in soft], [f"tool-missing={tool}"])


class SoftScript(unittest.TestCase):
    """mcp_check.py's exit code, output and summary for a soft miss."""

    setUp, tearDown, run_check = Script.setUp, Script.tearDown, Script.run_check

    def test_a_soft_miss_passes_with_an_output_a_warning_and_a_summary(self):
        r = self.run_check(SOFT, [init([CONNECTED, dict(SENTRY, status="failed")], SENTRY_TOOLS)])
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(self.output.read_text(), "soft=sentry:not-connected\n")
        self.assertIn("::warning::an optional MCP service wasn't available to this run: sentry: status failed", r.stdout)
        self.assertNotIn("::error::", r.stdout)
        self.assertIn("### An optional MCP service wasn't available (plan)", self.summary.read_text())
        self.assertNotIn("why=", self.output.read_text())

    def test_a_tool_rename_is_a_soft_miss_too(self):
        r = self.run_check(SOFT, [init([CONNECTED, SENTRY], OFFERED)])
        self.assertEqual((r.returncode, self.output.read_text()), (0, "soft=sentry:tool-missing=find_issues\n"))

    def test_nothing_missing_writes_nothing(self):
        r = self.run_check(SOFT, [init([CONNECTED, SENTRY], SENTRY_TOOLS)])
        self.assertEqual((r.returncode, r.stdout, self.summary.read_text(), self.output.read_text()), (0, "", "", ""))

    def test_a_hard_failure_beside_a_soft_miss_fails_and_names_only_the_hard_one(self):
        r = self.run_check(SOFT, [init([dict(CONNECTED, status="failed"), dict(SENTRY, status="failed")], SENTRY_TOOLS)])
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.output.read_text(), "why=memory: status failed\n")

    def test_the_runtimes_text_never_reaches_the_output(self):
        event = init([CONNECTED, dict(SENTRY, status="failed", error="::set-output name=x::SECRET\nsoft=evil")], SENTRY_TOOLS)
        event["mcp_server_errors"] = [{"name": "other", "type": "invalid_config", "message": "token SECRET"}]
        r = self.run_check(SOFT, [event])
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("SECRET", r.stdout + self.output.read_text() + self.summary.read_text())
        self.assertEqual(self.output.read_text(), "soft=sentry:not-connected\n")

    def test_a_rejected_soft_server_fails_without_the_message(self):
        event = init([CONNECTED], SENTRY_TOOLS)
        event["mcp_server_errors"] = [{"name": "sentry", "type": "invalid_config", "message": "token SECRET"}]
        r = self.run_check(SOFT, [event])
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("SECRET", r.stdout + self.output.read_text() + self.summary.read_text())
        self.assertEqual(self.output.read_text(), "why=sentry: rejected by config validation (invalid_config)\n")

    def test_a_full_disk_for_the_summary_still_passes(self):
        self.summary = pathlib.Path("/dev/full")
        r = self.run_check(SOFT, [init([CONNECTED, dict(SENTRY, status="failed")], SENTRY_TOOLS)])
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.output.read_text(), "soft=sentry:not-connected\n")


@unittest.skipUnless(HAS_YAML, "needs PyYAML")
class TemplatePlacement(unittest.TestCase):
    """The check sits between the agent step and packaging, runs the frozen copy on the frozen list, and its
    failure reaches the failure comment, in both stages that carry execution services."""

    CASES = (("factory-implement.yml", "implement"), ("factory-revise.yml", "revise"))
    STATUS_FUNCTIONS = ("always()", "cancelled()", "failure()")

    def setUp(self):
        self.rendered = render.render_all(FACTORY, FACTORY / "templates")
        self.flows = {n: yaml.safe_load(self.rendered[n]) for n in self.rendered}

    def steps(self, workflow, job):
        return self.flows[workflow]["jobs"][job]["steps"]

    @staticmethod
    def index(steps, step_id):
        return next(i for i, s in enumerate(steps) if s.get("id") == step_id)

    def test_it_runs_after_the_agent_and_before_packaging(self):
        for workflow, job in self.CASES:
            steps = self.steps(workflow, job)
            claude, check, package = (self.index(steps, i) for i in ("claude", "mcp", "package"))
            self.assertLess(claude, check, workflow)
            self.assertLess(check, package, workflow)
            # It judges a run whose agent step failed too (for the cause), never a cancelled one.
            self.assertIn("!cancelled()", steps[check]["if"], workflow)
            self.assertIn("steps.claude.outputs.execution_file", steps[check]["if"], workflow)
            # Packaging needs both, spelled out, so a skipped or failed check can't publish.
            self.assertEqual(steps[package]["if"], "steps.claude.outcome == 'success' && steps.mcp.outcome == 'success'", workflow)
            # Nothing from the check through packaging may run on a status function: a failed check ends the job's
            # forward steps there. The check itself is the one exception.
            for step in steps[check + 1:package + 1]:
                for word in self.STATUS_FUNCTIONS:
                    self.assertNotIn(word, str(step.get("if", "")), f"{workflow}: {step.get('name')}")

    def test_it_runs_only_from_the_frozen_copy_on_the_frozen_list(self):
        for workflow, job in self.CASES:
            steps = self.steps(workflow, job)
            check = steps[self.index(steps, "mcp")]
            run = check["run"]
            self.assertIn('"$CHECKS/mcp_check.py"', run, workflow)
            self.assertIn('"$CHECKS/mcp-expected.json"', run, workflow)
            self.assertNotIn(".github/factory", run, workflow)
            self.assertNotIn("services.json", run, workflow)
            self.assertEqual(check["env"]["EXEC"], "${{ steps.claude.outputs.execution_file }}", workflow)

    def test_the_list_is_written_before_the_agent_with_the_stage_name(self):
        for workflow, job in self.CASES:
            steps = self.steps(workflow, job)
            claude = self.index(steps, "claude")
            writers = [i for i, s in enumerate(steps) if "services.py" in str(s.get("run", ""))]
            self.assertEqual(len(writers), 1, workflow)
            self.assertLess(writers[0], claude, workflow)
            run = steps[writers[0]]["run"]
            self.assertIn('"$CHECKS/mcp-expected.json"', run, workflow)
            want = "\"${{ inputs.plan && 'execute' || 'implement' }}\"" if job == "implement" else '"revise"'
            self.assertIn(f"services.json {want}", run, workflow)

    def test_the_discovery_cache_is_off_for_the_agent(self):
        for workflow, job in self.CASES:
            steps = self.steps(workflow, job)
            self.assertEqual(steps[self.index(steps, "claude")]["env"]["MCP_DISCOVERY_CACHE"], "0", workflow)

    def test_the_failure_comment_keys_on_the_checks_outcome(self):
        for workflow, job in self.CASES:
            flow = self.flows[workflow]
            outputs = flow["jobs"][job]["outputs"]
            self.assertEqual(outputs["mcp-check"], "${{ steps.mcp.outcome }}", workflow)
            self.assertEqual(outputs["mcp"], "${{ steps.mcp.outputs.why }}", workflow)
            failure = flow["jobs"]["report-failure"]
            self.assertIn(job, failure["needs"], workflow)
            comment = next(s for s in failure["steps"] if s.get("name", "").startswith("Comment on the"))
            self.assertEqual(comment["env"]["MCPCHECK"], f"${{{{ needs.{job}.outputs.mcp-check }}}}", workflow)
            self.assertEqual(comment["env"]["MCP"], f"${{{{ needs.{job}.outputs.mcp }}}}", workflow)
            run = comment["run"]
            self.assertIn('"$MCPCHECK" = failure', run, workflow)
            self.assertIn("The MCP services check failed; the run page says why.", run, workflow)
            self.assertIn("nothing was published: $MCP", run, workflow)
            # It wins over the lost-agent branch, which an agent step that failed too would otherwise reach.
            self.assertLess(run.index('"$MCPCHECK" = failure'), run.index('-n "$LOST"'), workflow)

    def test_a_failed_check_publishes_nothing(self):
        for workflow, job in self.CASES:
            writer = self.flows[workflow]["jobs"]["writer"]
            self.assertIn(job, writer["needs"] if isinstance(writer["needs"], list) else [writer["needs"]], workflow)
            self.assertIn(f"needs.{job}.result == 'success'", writer["if"], workflow)
            check = next(s for s in writer["steps"] if s.get("id") == "check")
            self.assertIn(f"needs.{job}.outputs.bundle == 'yes'", check["if"], workflow)

    def test_smoke_judges_both_probes_from_the_frozen_copy(self):
        smoke = self.flows["factory-smoke.yml"]["jobs"]["mcp-services"]["steps"]
        standin = next(s for s in smoke if str(s.get("name", "")).startswith("Stand-in MCP services"))
        writer = next(s for s in smoke if "services.py" in str(s.get("run", "")) and "mcp-expected-$stage.json" in s["run"])
        self.assertIn('"$CHECKS/mcp-expected-$stage.json"', writer["run"])
        # Copied before either agent runs, and the agents have Bash with workspace write access.
        self.assertIn('install -m 644 .github/factory/mcp_check.py "$CHECKS/"', standin["run"])
        for step_id in ("plan", "exec"):
            self.assertEqual(smoke[self.index(smoke, step_id)]["env"]["MCP_DISCOVERY_CACHE"], "0", step_id)
        assertion = next(s for s in smoke if str(s.get("name", "")).startswith("Assert each credential"))
        run = assertion["run"]
        self.assertIn('/usr/local/bin/python3 -I "$CHECKS/mcp_check.py"', run)
        self.assertNotIn(".github/factory/mcp_check.py", run)
        # Smoke writes its own table row; the script's summary section would break it.
        self.assertIn("GITHUB_STEP_SUMMARY=/dev/null GITHUB_OUTPUT=/dev/null", run)
        # The hard check runs on the list without the optional stand-in (its outage is the next assertion, and would print a
        # warning here); the soft assertions below it use the full list.
        self.assertIn('"$RUNNER_TEMP/expected-$label-hard.json" "$file"', run)
        self.assertIn("select(.required != false)", run)
        self.assertIn('"$CHECKS/mcp-expected-$stage.json" "$file"', run)
        self.assertIn("plan plan FACTORY_SVC_1 Bearer", run)
        # Slot 4 and the hyphenated scheme on the execution entry, hashed under the scheme the entry names.
        self.assertIn("exec implement FACTORY_EXEC_SVC_4 Sentry-Bearer", run)
        self.assertIn("printf '%s %s' \"$scheme\" \"$real\"", run)
        self.assertIn("connected (init event): $connected", run)
        self.assertIn('"$connected" != yes', run)
        # The entry for both tiers is the knowledge service: the knowledge record, from the frozen copy and the stage's
        # expected list, must count the calls to it and see it connect.
        self.assertIn('install -m 644 .github/factory/knowledge_record.py "$CHECKS/"', standin["run"])
        self.assertIn('knowledge_record.py snapshot . "$CHECKS/knowledge"', standin["run"])
        self.assertIn('knowledge: true}]}', standin["run"])
        self.assertIn('MCP_EXPECTED="$CHECKS/mcp-expected-$stage.json"', run)
        self.assertIn('"$CHECKS/knowledge_record.py" record', run)
        self.assertIn('.service.name == "standin-both" and .service.connected == true', run)
        self.assertIn('[[ $knowledge =~ ^[1-9][0-9]*$ ]] && [ "$listed" = "$knowledge" ] || bad=1', run)
        # Each counted call is also listed in detail (the record's log), or the probe fails.
        self.assertIn('[.orchestrator.log[] | select(.tool == "header_digest")] | length', run)

    def test_a_failed_agent_is_named_beside_the_check(self):
        for workflow, job in self.CASES:
            failure = self.flows[workflow]["jobs"]["report-failure"]
            run = next(s for s in failure["steps"] if s.get("name", "").startswith("Comment on the"))["run"]
            self.assertIn('if [ "$RAN" != success ]; then', run, workflow)
            self.assertIn(f"The {job} agent $LOST.", run, workflow)
            self.assertIn(f"{job}-session-log", run, workflow)

    def test_tool_search_stays_out_of_the_execution_stages_tools(self):
        # With tool search on, MCP tools aren't in the init event's `tools`, and the tools check would fail healthy runs.
        for workflow, job in self.CASES:
            steps = self.steps(workflow, job)
            args = {m for s in steps for m in re.findall(r"\.github/factory/([\w-]+\.args)", str(s.get("run", "")))}
            self.assertEqual(args, {"implement-tools.args"}, workflow)
        # The planning stages load plan-tools.args, which the same rule covers.
        for name in ("implement-tools.args", "plan-tools.args"):
            text = (FACTORY / name).read_text()
            self.assertNotIn("ToolSearch", text, name)
            # Without a --tools line the policy reads "all tools": tool search turns on and this text check still passes.
            self.assertTrue(any(line.startswith("--tools ") for line in text.splitlines()), f"{name} has no --tools line")
        for workflow, job in (("factory-plan.yml", "plan"), ("factory-revise-doc.yml", "revise")):
            args = {m for s in self.steps(workflow, job) for m in re.findall(r"\.github/factory/([\w-]+\.args)", str(s.get("run", "")))}
            self.assertEqual(args, {"plan-tools.args"}, workflow)


@unittest.skipUnless(HAS_YAML, "needs PyYAML")
class PlanningPlacement(unittest.TestCase):
    """The planning stages (spec and plan, in factory-plan.yml, and a document's revision in factory-revise-doc.yml)
    fail closed on an MCP service that didn't connect, as implement and revise do."""

    # workflow, job, agent step ids (in order), the step that packages, the expression of the execution file
    CASES = (
        ("factory-plan.yml", "plan", ("fresh", "resumed"), "package",
         "${{ steps.resumed.outputs.execution_file || steps.fresh.outputs.execution_file }}"),
        ("factory-revise-doc.yml", "revise", ("claude",), "package", "${{ steps.claude.outputs.execution_file }}"),
    )
    STATUS_FUNCTIONS = ("always()", "cancelled()", "failure()")

    def setUp(self):
        rendered = render.render_all(FACTORY, FACTORY / "templates")
        self.flows = {n: yaml.safe_load(rendered[n]) for n in rendered}

    def steps(self, workflow, job):
        return self.flows[workflow]["jobs"][job]["steps"]

    @staticmethod
    def index(steps, step_id):
        return next(i for i, s in enumerate(steps) if s.get("id") == step_id)

    def test_the_list_is_written_before_every_agent_step(self):
        for workflow, job, agents, _, _ in self.CASES:
            steps = self.steps(workflow, job)
            writers = [i for i, s in enumerate(steps) if "services.py" in str(s.get("run", ""))]
            self.assertEqual(len(writers), 1, workflow)
            self.assertIn('"$CHECKS/mcp-expected.json"', steps[writers[0]]["run"], workflow)
            self.assertIn('services.json "$STAGE"', steps[writers[0]]["run"], workflow)
            for agent in agents:
                self.assertLess(writers[0], self.index(steps, agent), workflow)

    def test_the_check_follows_the_agent_and_precedes_everything_after_it(self):
        for workflow, job, agents, package, execution_file in self.CASES:
            steps = self.steps(workflow, job)
            check = self.index(steps, "mcp")
            for agent in agents:
                self.assertLess(self.index(steps, agent), check, workflow)
            body = steps[check]
            self.assertIn("!cancelled()", body["if"], workflow)
            for agent in agents:
                self.assertIn(f"steps.{agent}.outputs.execution_file", body["if"], workflow)
            self.assertEqual(body["env"]["EXEC"], execution_file, workflow)
            run = body["run"]
            self.assertEqual(run, '/usr/local/bin/python3 -I "$CHECKS/mcp_check.py" "$CHECKS/mcp-expected.json" "$EXEC"', workflow)
            # Packaging, which the publish job needs, requires a passing check, spelled out.
            self.assertIn("steps.mcp.outcome == 'success'", steps[self.index(steps, package)]["if"], workflow)
            # No step from the check through packaging runs on a status function.
            for step in steps[check + 1:self.index(steps, package) + 1]:
                if step.get("id") == "soft":
                    continue  # its own condition is pinned in test_the_union_step_runs_on_every_path_that_can_save_a_session
                for word in self.STATUS_FUNCTIONS:
                    self.assertNotIn(word, str(step.get("if", "")), f"{workflow}: {step.get('name')}")

    def rendered_text(self, workflow):
        return render.render_all(FACTORY, FACTORY / "templates")[workflow]

    def test_the_cache_switch_is_off_on_every_planning_agent_step(self):
        for workflow, job, _, _, _ in self.CASES:
            agents = [s for s in self.steps(workflow, job) if "--mcp-config" in str((s.get("with") or {}).get("claude_args", ""))]
            self.assertGreaterEqual(len(agents), 1, workflow)
            for step in agents:
                if step.get("id") == "shorten":  # no slot, and nothing judges it
                    self.assertNotIn("env", step, workflow)
                    continue
                self.assertEqual(step["env"]["MCP_DISCOVERY_CACHE"], "0", f"{workflow}: {step.get('name')}")

    def test_the_failure_report_names_the_cause_and_the_agent_too(self):
        for workflow, job, _, _, _ in self.CASES:
            flow = self.flows[workflow]
            outputs = flow["jobs"][job]["outputs"]
            self.assertEqual(outputs["mcp-check"], "${{ steps.mcp.outcome }}", workflow)
            self.assertEqual(outputs["mcp"], "${{ steps.mcp.outputs.why }}", workflow)
            comment = next(s for s in flow["jobs"]["report-failure"]["steps"] if s.get("name", "").startswith("Comment on the"))
            self.assertEqual(comment["env"]["MCPCHECK"], f"${{{{ needs.{job}.outputs.mcp-check }}}}", workflow)
            self.assertEqual(comment["env"]["MCP"], f"${{{{ needs.{job}.outputs.mcp }}}}", workflow)
            run = comment["run"]
            self.assertIn('"$MCPCHECK" = failure', run, workflow)
            self.assertIn("The MCP services check failed; the run page says why.", run, workflow)
            self.assertIn("nothing was published: $MCP", run, workflow)
            self.assertIn("agent $LOST.", run[run.index('"$MCPCHECK" = failure'):], workflow)
            self.assertIn('"$RAN" != success', run[run.index('"$MCPCHECK" = failure'):], workflow)
            self.assertEqual(comment["env"]["RAN"], f"${{{{ needs.{job}.outputs.ran }}}}", workflow)
            # The job exports `ran`, and the check's branch is reached before any branch that names the lost agent.
            self.assertIn("ran", outputs, workflow)
            self.assertIn(("steps.fresh.outcome" if job == "plan" else "steps.claude.outcome"), outputs["ran"], workflow)
            first_lost_branch = run.index('elif [ "$PLAN" = failure ] && [ -n "$LOST" ]') if job == "plan" \
                else run.index('elif [ "$RAN" != success ] && [ -n "$LOST" ]')
            self.assertLess(run.index('elif ' + ('[ "$PLAN" = failure ] && ' if job == "plan" else '') + '[ "$MCPCHECK" = failure ]'),
                            first_lost_branch, workflow)

    def test_a_lost_agent_cant_hide_the_check_behind_a_resumable_stop(self):
        run = next(s for s in self.flows["factory-plan.yml"]["jobs"]["report-failure"]["steps"]
                   if s.get("name", "").startswith("Comment on the"))["run"]
        resumable = next(line for line in run.splitlines() if '"$RESUMABLE" = yes' in line)
        self.assertIn('"$MCPCHECK" = success', resumable)

    def test_a_failed_check_publishes_nothing(self):
        for workflow, job, _, _, _ in self.CASES:
            writer = self.flows[workflow]["jobs"]["writer"]
            needs = writer["needs"] if isinstance(writer["needs"], list) else [writer["needs"]]
            self.assertIn(job, needs, workflow)
            self.assertIn(f"needs.{job}.result == 'success'", writer["if"], workflow)
            check = next(s for s in writer["steps"] if s.get("id") == "check")
            self.assertIn("bundle == 'yes'", check["if"], workflow)

    SMOKE_PROBE_JOBS = {"planning-sandbox", "services"}  # sandbox probes: no publish, judged by their own verdicts

    def test_every_workflow_that_wires_an_mcp_service_judges_it(self):
        """A new agent workflow that builds MCP config with services.py must also write the expected list, fail fast
        when it is missing, and run the check. Smoke's probe jobs are the explicit exception; its mcp-services job has
        its own test."""
        for name, flow in self.flows.items():
            for job_name, job in flow["jobs"].items():
                steps = job.get("steps") or []
                wires = [s for s in steps if "services.py" in str(s.get("run", ""))]
                if not wires or (name == "factory-smoke.yml" and (job_name in self.SMOKE_PROBE_JOBS or job_name == "mcp-services")):
                    continue
                where = f"{name}: {job_name}"
                writer = wires[0]["run"]
                self.assertIn('"$CHECKS/mcp-expected.json"', writer, where)
                self.assertIn('[ -s "$CHECKS/mcp-expected.json" ]', writer, where)
                ids = [s.get("id") for s in steps]
                self.assertIn("mcp", ids, where)
                self.assertIn("mcp_check.py", steps[ids.index("mcp")]["run"], where)
                self.assertLess(steps.index(wires[0]), ids.index("mcp"), where)

    def test_the_expected_list_is_checked_before_the_agent_in_all_four(self):
        for workflow, job in (("factory-implement.yml", "implement"), ("factory-revise.yml", "revise"),
                              ("factory-plan.yml", "plan"), ("factory-revise-doc.yml", "revise")):
            steps = self.flows[workflow]["jobs"][job]["steps"]
            writer = next(i for i, s in enumerate(steps) if "services.py" in str(s.get("run", "")))
            agent = next(i for i, s in enumerate(steps) if str(s.get("uses", "")).startswith("anthropics/claude-code-action"))
            run = steps[writer]["run"]
            self.assertLess(writer, agent, workflow)
            self.assertLess(run.index("services.py"), run.index('[ -s "$CHECKS/mcp-expected.json" ]'), workflow)
            self.assertIn("exit 1", run[run.index('[ -s "$CHECKS/mcp-expected.json" ]'):], workflow)
            self.assertIn("::error::services.py wrote no expected list", run, workflow)

    def test_a_failed_check_leaves_no_resumable_session(self):
        steps = self.flows["factory-plan.yml"]["jobs"]["plan"]["steps"]
        keep = next(s for s in steps if s.get("id") == "keep")
        # The one place the rule lives (CD, 2026-12-06): only a passed check keeps a session.
        self.assertEqual(keep["env"]["MCP_CHECK"], "${{ steps.mcp.outcome }}")
        self.assertIn('[ "$MCP_CHECK" = success ]', keep["run"])
        self.assertEqual(keep["if"], "always()")
        uploads = [s for s in steps if str(s.get("uses", "")).startswith("actions/upload-artifact")
                   and "factory-session-" in str((s.get("with") or {}).get("name", ""))]
        self.assertEqual(len(uploads), 2)
        for upload in uploads:
            self.assertIn("steps.keep.outputs.resume == 'yes'", upload["if"])
        lost = next(s for s in steps if s.get("id") == "lost")
        self.assertEqual(lost["env"]["RESUME"], "${{ steps.keep.outputs.resume }}")
        # The flag is written only inside the branch that requires it.
        self.assertIn('[ "$RESUME" = yes ] && [ -n "$session" ]', lost["run"])
        self.assertLess(lost["run"].index('[ "$RESUME" = yes ]'), lost["run"].index("resumable=yes"))
        # And the keep step is after the check, so it can read the outcome.
        ids = [s.get("id") for s in steps]
        self.assertLess(ids.index("mcp"), ids.index("keep"))
        self.assertLess(ids.index("keep"), ids.index("lost"))

    def test_only_a_passed_check_leaves_a_resumable_session(self):
        # Run the step's own shell. A check that never ran (the agent was lost with no execution file) leaves nothing
        # to judge the session by, so it isn't resumable either; a stop for a question has a successful agent and an
        # execution file, so its check ran and passed.
        keep = next(s for s in self.flows["factory-plan.yml"]["jobs"]["plan"]["steps"] if s.get("id") == "keep")
        for outcome, want in (("success", "yes"), ("failure", "no"), ("skipped", "no"), ("cancelled", "no"), ("", "no")):
            with tempfile.TemporaryDirectory() as d:
                out = pathlib.Path(d) / "output"
                out.write_text("")
                subprocess.run(["bash", "-c", keep["run"]], check=True, capture_output=True,
                               env={**os.environ, "MCP_CHECK": outcome, "GITHUB_OUTPUT": str(out)})
                self.assertEqual(out.read_text(), f"resume={want}\n", repr(outcome))

    def test_a_stop_for_a_question_keeps_its_session(self):
        steps = self.flows["factory-plan.yml"]["jobs"]["plan"]["steps"]
        check = next(s for s in steps if s.get("id") == "mcp")
        # A successful agent step runs the check even when no execution file is named, and the check's pass is what keeps
        # the needs-input session (the package step's upload).
        self.assertIn("steps.fresh.outcome == 'success'", check["if"])
        self.assertIn("steps.resumed.outcome == 'success'", check["if"])
        upload = next(s for s in steps if str(s.get("uses", "")).startswith("actions/upload-artifact")
                      and "steps.package.outputs.session" in str(s.get("if", "")))
        self.assertIn("steps.keep.outputs.resume == 'yes'", upload["if"])

    def test_no_other_workflow_saves_a_session(self):
        # Only the plan workflow resumes a session; if another starts to, it needs the same rule.
        for name, flow in self.flows.items():
            if name == "factory-plan.yml":
                continue
            for job_name, job in flow["jobs"].items():
                for step in job.get("steps") or []:
                    self.assertNotIn("factory-session-", str((step.get("with") or {}).get("name", "")), f"{name}: {job_name}")

    def test_a_soft_miss_keeps_the_session_and_a_hard_miss_does_not(self):
        # The keep step reads the check's outcome: run the real check, then the step's own shell on its result.
        keep = next(s for s in self.flows["factory-plan.yml"]["jobs"]["plan"]["steps"] if s.get("id") == "keep")
        down = {"name": "sentry", "status": "failed", "source": "dynamic"}
        cases = (("soft miss", SOFT, [init([CONNECTED, down], SENTRY_TOOLS)], "yes"),
                 ("tool renamed", SOFT, [init([CONNECTED, SENTRY], OFFERED)], "yes"),
                 ("required miss", SOFT, [init([dict(CONNECTED, status="failed"), SENTRY], SENTRY_TOOLS)], "no"),
                 ("no init event", SOFT, [{"type": "assistant"}], "no"))
        for label, expected, messages, want in cases:
            with tempfile.TemporaryDirectory() as d:
                d = pathlib.Path(d)
                (d / "expected.json").write_text(json.dumps(expected))
                (d / "exec.json").write_text(json.dumps(messages))
                (d / "output").write_text("")
                check = subprocess.run([sys.executable, "-I", str(FACTORY / "mcp_check.py"), str(d / "expected.json"),
                                        str(d / "exec.json")], capture_output=True, text=True,
                                       env={**os.environ, "GITHUB_OUTPUT": str(d / "o1"), "GITHUB_STEP_SUMMARY": str(d / "s")})
                outcome = "success" if check.returncode == 0 else "failure"
                subprocess.run(["bash", "-c", keep["run"]], check=True, capture_output=True,
                               env={**os.environ, "MCP_CHECK": outcome, "GITHUB_OUTPUT": str(d / "output")})
                self.assertEqual((d / "output").read_text(), f"resume={want}\n", label)

    AGENT_JOBS = {"factory-implement.yml": "implement", "factory-plan.yml": "plan", "factory-revise-doc.yml": "revise",
                  "factory-revise.yml": "revise"}

    def test_every_workflow_with_the_check_exports_the_soft_output_to_its_guard(self):
        # The notice is built by guard code from the job record, never by the agent: each workflow that runs the check exports
        # `soft` (plan's is the union with the runs it resumed) and hands it to every guard that renders a PR body or comment.
        for name, job_name in self.AGENT_JOBS.items():
            flow = self.flows[name]
            job = flow["jobs"][job_name]
            source = "steps.soft.outputs.soft" if name == "factory-plan.yml" else "steps.mcp.outputs.soft"
            self.assertEqual(job["outputs"]["mcp-soft"], "${{ " + source + " }}", name)
            guards = [s for jb in flow["jobs"].values() for s in jb.get("steps") or []
                      if re.search(r"python3 -I \.github/factory/(implement|revise_doc)_guard\.py(?! limits)", str(s.get("run", "")))]
            self.assertTrue(guards, name)
            for step in guards:
                self.assertEqual(step["env"].get("MCP_SOFT"), f"${{{{ needs.{job_name}.outputs.mcp-soft }}}}", name)

    def test_the_soft_value_never_reaches_an_agent_step(self):
        # An agent step's env is held exact (test_planning_probe); the soft output is a job-record value for later jobs.
        for flow in self.flows.values():
            for job in flow["jobs"].values():
                for step in job.get("steps") or []:
                    if str(step.get("uses", "")).startswith("anthropics/claude-code-action"):
                        self.assertNotIn("MCP_SOFT", step.get("env") or {})

    def report_step(self, workflow, job, marker):
        job = self.flows[workflow]["jobs"][job]
        return job, next(s for s in job["steps"] if marker in str(s.get("run", "")))

    def test_every_comment_a_run_posts_without_a_guard_carries_the_notice(self):
        # The writer job posts every agent-status comment: it passes the agent job's output straight in and prints the
        # notice with the one command, from its own checkout of the factory's scripts.
        for workflow in self.AGENT_JOBS:
            job, step = self.report_step(workflow, "writer", "soft-notice")
            agent = self.AGENT_JOBS[workflow]
            self.assertEqual(step["env"]["MCP_SOFT"], f"${{{{ needs.{agent}.outputs.mcp-soft }}}}", workflow)
            self.assertIn(agent, job["needs"], workflow)
            checkout = job["steps"][0]
            self.assertTrue(str(checkout.get("uses", "")).startswith("actions/checkout@"), workflow)
            self.assertIs(checkout["with"]["persist-credentials"], False, workflow)
        # The guard writes no soft file: the notice is one command's output.
        self.assertNotIn("soft.md", pathlib.Path(FACTORY / "implement_guard.py").read_text())

    def test_one_command_prints_the_notice(self):
        # The snippet is one command (the guard's `soft-notice`), the same in every template.
        for name, flow in self.flows.items():
            for job in flow["jobs"].values():
                for step in job.get("steps") or []:
                    run = str(step.get("run", ""))
                    if "soft-notice" in run:
                        self.assertEqual(re.findall(r"python3 -I \.github/factory/implement_guard\.py soft-notice", run).__len__(),
                                         run.count("soft-notice"), name)
                        self.assertEqual(run.count("soft-notice"), 1, name)

    def run_block(self, step, status, continue_pr, soft="sentry:not-connected"):
        """Run the comment step's own notice block (from its `case "$status"` to the `fi` after the command), in the
        project, writing to a scratch comment.md, and return what it added."""
        run = step["run"]
        start = run.rindex('case "$status" in', 0, run.index("say_soft=yes"))
        end = run.index("\nfi\n", run.index("soft-notice", start)) + len("\nfi")
        with tempfile.TemporaryDirectory() as d:
            comment = pathlib.Path(d) / "comment.md"
            block = run[start:end].replace("comment.md", str(comment))
            out = subprocess.run(["bash", "-c", f"set -euo pipefail\n{block}"], cwd=FACTORY.parents[1], capture_output=True,
                                 text=True, env={**os.environ, "status": status, "CONTINUE_PR": continue_pr, "MCP_SOFT": soft})
            self.assertEqual(out.returncode, 0, out.stderr)
            return comment.read_text() if comment.exists() else ""

    def test_implement_prints_it_once_per_stop_type(self):
        _, step = self.report_step("factory-implement.yml", "writer", "say_soft")
        for status in ("needs-input", "rescope", "failed"):
            for cont in ("", "12"):
                self.assertIn("Optional services missing", self.run_block(step, status, cont), (status, cont))
        # A PR was opened with the notice in its body: a first segment's comment doesn't say it again. A continued PR's
        # body isn't rewritten until the work is done, so its stop comment does.
        for status in ("awaiting-approval", "escalated", "unfinished"):
            self.assertEqual(self.run_block(step, status, ""), "", status)
            self.assertIn("Optional services missing", self.run_block(step, status, "12"), status)
        self.assertEqual(self.run_block(step, "done", ""), "")
        self.assertEqual(self.run_block(step, "done", "12"), "")
        self.assertEqual(self.run_block(step, "needs-input", "", soft=""), "")

    def test_plan_prints_it_for_the_stops_without_a_pr(self):
        _, step = self.report_step("factory-plan.yml", "writer", "soft-notice")
        run = step["run"]
        block = run[run.rindex('case "$status" in', 0, run.index("soft-notice")):run.index("soft-notice")]
        self.assertIn("needs-input|rescope|failed)", block)
        # The PR statuses (approval, escalation, split) carry it in the PR body, from the guard.
        for status in ("awaiting-approval", "escalated", "split"):
            self.assertNotIn(status, block, status)

    FIXED = "An optional service may have been unavailable to this run; the factory could not build the notice."

    def test_the_no_change_comments_carry_it_as_a_paragraph_and_survive_a_failing_command(self):
        for workflow in ("factory-revise.yml", "factory-revise-doc.yml"):
            _, step = self.report_step(workflow, "writer", "made no change")
            run = step["run"]
            self.assertIn("notice=$(python3 -I .github/factory/implement_guard.py soft-notice \"$RUNNER_TEMP/notice-result.json\") \\\n",
                          run, workflow)
            self.assertIn("|| notice=$'\\n'\"" + self.FIXED + "\"", run, workflow)
            self.assertIn('tail="${notice:+$nl$notice$nl}${k:+$nl$k$nl}"', run, workflow)

    def test_no_report_comment_is_blocked_by_a_failing_notice_command(self):
        for workflow in ("factory-plan.yml", "factory-implement.yml"):
            _, step = self.report_step(workflow, "writer", "soft-notice")
            self.assertIn("soft-notice result.json >> comment.md \\\n", step["run"], workflow)
            self.assertIn("|| printf '\\n%s\\n' \"" + self.FIXED + "\" >> comment.md", step["run"], workflow)

    def run_no_change_tail(self, workflow, soft, fail=False):
        """The failed revision's comment, from its notice through the body it writes, with the knowledge record stubbed
        out (none) and, with `fail`, the notice command failing."""
        _, step = self.report_step(workflow, "writer", "made no change")
        run = step["run"]
        start = run.index('notice=$(') if workflow == "factory-revise-doc.yml" else run.index('notice=$(')
        failed = run.index('if [ "$STATUS" = failed ]; then')
        body = run.index("> comment.md", run.index("made no change"))
        reason_at = run.index("reason=$(", failed)
        notice = run[start:run.index("\n", run.index("|| notice=", start))]
        rest = run[run.index("\n", reason_at) + 1:run.index("\n", body)]
        if workflow == "factory-revise-doc.yml":
            notice, rest = "", run[run.index("\n", reason_at) + 1:run.index("\n", body)]
        with tempfile.TemporaryDirectory() as d:
            stub = ("python3() { case \"$2\" in *knowledge_record.py) return 0 ;; *reply_state.py) echo LEDGER; return 0 ;; esac; "
                    + ("return 1" if fail else 'command python3 "$@"') + "; }")
            script = f"{stub}\nreason=why RUN_URL=u PR=1\ncd {FACTORY.parents[1]}\n{notice}\n{rest.replace('> comment.md', '> ' + d + '/comment.md')}"
            out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, cwd=d, env={**os.environ, "MCP_SOFT": soft})
            self.assertEqual(out.returncode, 0, out.stderr)
            return pathlib.Path(d, "comment.md").read_text()

    def test_the_no_change_comment_in_each_shape(self):
        for workflow in ("factory-revise.yml", "factory-revise-doc.yml"):
            plain = self.run_no_change_tail(workflow, "")
            kept = "**Your requests are kept** for the next revision of this PR: say to go on, and it starts."
            self.assertEqual(plain, f"LEDGER\n**The revision made no change.** why\n\n{kept} <sub>factory revise · [run](u)</sub>",
                             workflow)
            body = self.run_no_change_tail(workflow, "sentry:not-connected")
            before, keeps, notice, after = body.split("\n\n")
            self.assertEqual((before, keeps), ("LEDGER\n**The revision made no change.** why", kept), workflow)
            self.assertTrue(notice.startswith("**Optional services missing from this run:**"), workflow)
            self.assertEqual(after.strip(), "<sub>factory revise · [run](u)</sub>", workflow)
            failed = self.run_no_change_tail(workflow, "sentry:not-connected", fail=True)
            self.assertIn(self.FIXED, failed, workflow)
            self.assertTrue(failed.endswith("\n\n <sub>factory revise · [run](u)</sub>"), workflow)

    def test_the_union_step_runs_on_every_path_that_can_save_a_session(self):
        # A lost agent (its step failed, its check passed) is saved for a restart; a skipped union step would save an empty
        # value and erase the earlier segments' misses.
        steps = self.flows["factory-plan.yml"]["jobs"]["plan"]["steps"]
        soft = next(s for s in steps if s.get("id") == "soft")
        self.assertEqual(soft["if"], "${{ !cancelled() && steps.mcp.outcome == 'success' }}")
        # Everything that saves requires the check to have passed too, so the condition covers every such path.
        keep = next(s for s in steps if s.get("id") == "keep")
        self.assertIn('[ "$MCP_CHECK" = success ]', keep["run"])
        for step_id in ("package", "lost"):
            step = next(s for s in steps if s.get("id") == step_id)
            self.assertIn("soft-save", step["run"], step_id)
            self.assertLess(step["run"].index("soft-save"), step["run"].index("resume_state.py\" save"), step_id)
        # Every other new step in the four workflows has no condition of its own beyond its job's, but implement's comment
        # step, which only widens it: a question reaches CD even when publishing its work failed (CD, 2026-12-22).
        widened = "${{ !cancelled() && (success() || needs.implement.outputs.status == 'needs-input') }}"
        for name in ("factory-implement.yml", "factory-revise.yml", "factory-revise-doc.yml"):
            for job in self.flows[name]["jobs"].values():
                for step in job.get("steps") or []:
                    if "soft-notice" in str(step.get("run", "")):
                        if name == "factory-implement.yml" and step.get("name") == "Comment and label":
                            self.assertEqual(step.get("if"), widened)
                        else:
                            self.assertNotIn("if", step, name)

    def test_a_session_is_marked_kept_only_after_its_soft_record_is_saved(self):
        # Under `set -e` a failing soft-save would otherwise leave an uploaded session with no work.soft.json, which the
        # next run reads as "no misses".
        steps = self.flows["factory-plan.yml"]["jobs"]["plan"]["steps"]
        run = next(s for s in steps if s.get("id") == "package")["run"]
        self.assertLess(run.index("soft-save"), run.index('echo "session=yes"'))

    def test_a_lost_run_whose_union_failed_saves_the_unreadable_sentinel(self):
        steps = self.flows["factory-plan.yml"]["jobs"]["plan"]["steps"]
        lost = next(s for s in steps if s.get("id") == "lost")
        self.assertEqual(lost["env"]["SOFT_OUTCOME"], "${{ steps.soft.outcome }}")
        run = lost["run"]
        guard = '[ "$SOFT_OUTCOME" = success ] || MCP_SOFT=unreadable'
        self.assertIn(guard, run)
        self.assertLess(run.index(guard), run.index("soft-save"))
        # An empty value from a union that succeeded stays empty, and the sentinel reads as unknown, never as none.
        sys.path.insert(0, str(FACTORY))
        import implement_guard
        self.assertEqual(implement_guard.soft_union("unreadable"), implement_guard.SOFT_BAD)
        self.assertEqual(implement_guard.soft_union(""), "")

    def test_a_resumed_plan_session_carries_the_earlier_misses(self):
        steps = self.flows["factory-plan.yml"]["jobs"]["plan"]["steps"]
        ids = [s.get("id") for s in steps]
        soft = steps[ids.index("soft")]
        self.assertEqual(soft["env"], {"PRIOR": "${{ steps.prepare.outputs.soft_prior }}", "OWN": "${{ steps.mcp.outputs.soft }}"})
        self.assertIn('resume_state.py" soft-union "$PRIOR" "$OWN"', soft["run"])
        self.assertLess(ids.index("mcp"), ids.index("soft"))
        self.assertLess(ids.index("soft"), ids.index("package"))
        # The save steps (a stop for a question; a lost run) store the union, from the frozen copy.
        for step_id in ("package", "lost"):
            self.assertEqual(steps[ids.index(step_id)]["env"]["MCP_SOFT"], "${{ steps.soft.outputs.soft }}", step_id)
            self.assertIn('"$CHECKS/resume_state.py" save', steps[ids.index(step_id)]["run"], step_id)
        prepare = steps[ids.index("prepare")]["run"]
        self.assertIn("soft_prior=$(sed -n 's/^soft=//p' <<< \"$state\")", prepare)
        self.assertIn('echo "soft_prior=$soft_prior" >> "$GITHUB_OUTPUT"', prepare)


@unittest.skipUnless(HAS_YAML, "needs PyYAML")
class SmokeSoftProbe(unittest.TestCase):
    """Smoke's planning probe runs a stand-in server that can't connect (an optional one): its real init event must pass
    the check with the server named in `soft`, and fail it once the server is required."""

    def setUp(self):
        rendered = render.render_all(FACTORY, FACTORY / "templates")
        self.steps = yaml.safe_load(rendered["factory-smoke.yml"])["jobs"]["mcp-services"]["steps"]

    def test_the_stand_in_is_optional_unreachable_and_in_the_planning_entry_only(self):
        standin = next(s for s in self.steps if str(s.get("name", "")).startswith("Stand-in MCP services"))
        self.assertIn('name: "standin-soft", stages: ["plan"], slot: "FACTORY_SVC_2"', standin["run"])
        # The connectable execution stand-in sits on the last slot, under Sentry's hyphenated scheme, with the planning
        # stand-in's name (one entry per tier) and a key that can write (D2 rules 8 and 9).
        self.assertIn('name: "standin", stages: ["implement"], slot: "FACTORY_EXEC_SVC_4", attach: "mcp", read_only: false',
                      standin["run"])
        self.assertIn("FACTORY_EXEC_SVC_4=mcpexec", standin["run"])
        self.assertNotIn("FACTORY_EXEC_SVC_1", standin["run"])
        self.assertIn("required: false", standin["run"])
        self.assertIn("https://mcp-probe-unreachable.invalid/mcp", standin["run"])
        self.assertIn('prefix: "Sentry-Bearer "', standin["run"].split('name: "standin", stages: ["implement"]')[1])
        self.assertIn("FACTORY_SVC_2=mcpsoft", standin["run"])
        for step_id in ("plan", "exec"):
            self.assertNotIn("standin-soft", next(s for s in self.steps if s.get("id") == step_id)["with"]["prompt"])

    def test_the_services_json_it_writes_is_valid_and_lists_the_soft_entry_for_plan(self):
        import services
        standin = next(s for s in self.steps if str(s.get("name", "")).startswith("Stand-in MCP services"))
        body = re.search(r"jq -n '(.*?)' \\\n", standin["run"], re.S).group(1)
        with tempfile.TemporaryDirectory() as d:
            out = subprocess.run(["jq", "-n", body.replace("%{smoke.echo_host}", "echo.example")], capture_output=True, text=True)
            if out.returncode:
                self.skipTest("jq isn't installed")
            path = pathlib.Path(d) / "services.json"
            path.write_text(out.stdout)
            loaded = services.load(path)
        expected = services.expected(loaded, "plan")["services"]
        self.assertEqual([(e["name"], e["required"]) for e in expected],
                         [("standin", True), ("standin-soft", False), ("standin-both", True)])
        self.assertEqual([e["name"] for e in services.expected(loaded, "implement")["services"]], ["standin", "standin-both"])
        # The entry for both tiers is one slot in both stages' MCP config.
        for stage in ("plan", "implement"):
            self.assertEqual(services.mcp_servers(loaded, stage)["standin-both"]["headers"],
                             {"Authorization": "Bearer ${FACTORY_EXEC_SVC_3}"}, stage)
        # The planning entry's caveat is in the planning stage's context, which the verdict reads.
        self.assertEqual([e.get("caveat") for e in services.context(loaded, "plan")["services"] if e["name"] == "standin"],
                         ["smoke stand-in: it echoes a digest of the request, never real data"])
        self.assertNotIn("caveat", services.context(loaded, "implement")["services"][0])
        # Each probe's server is its own tier's entry: the slot and scheme the verdict checks for.
        self.assertEqual(services.mcp_servers(loaded, "plan")["standin"]["headers"],
                         {"Authorization": "Bearer ${FACTORY_SVC_1}"})
        self.assertEqual(services.mcp_servers(loaded, "implement")["standin"]["headers"],
                         {"Authorization": "Sentry-Bearer ${FACTORY_EXEC_SVC_4}"})

    def test_the_assertion_passes_a_soft_miss_and_fails_the_same_miss_when_required(self):
        run = next(s for s in self.steps if str(s.get("name", "")).startswith("Assert each credential"))["run"]
        self.assertIn('select(.name == "standin") | .caveat', run)
        self.assertIn('"$RUNNER_TEMP/services-context-plan.json"', run)
        self.assertIn('[ "$caveat" = yes ] || bad=1', run)
        self.assertIn("soft=standin-soft:not-connected", run)
        self.assertIn('GITHUB_OUTPUT="$soft_out"', run)
        self.assertIn('.required = true', run)
        self.assertIn('"$soft_pass" != yes', run)
        self.assertIn('"$required_fails" != yes', run)
        # The frozen copy again, never the workspace's.
        self.assertNotIn(".github/factory/mcp_check.py", run)

    def test_the_same_init_event_passes_soft_and_fails_required(self):
        # What the job does, on an init event of the shape the runtime writes for a server that failed to connect.
        event = init([dict(CONNECTED, name="standin"), {"name": "standin-soft", "status": "failed"}],
                     ["mcp__standin__header_digest"])
        expected = {"stage": "plan", "services": [{"name": "standin", "tools": ["mcp__standin__header_digest"], "required": True},
                                                  {"name": "standin-soft", "tools": ["mcp__standin-soft__noop"], "required": False}]}
        problems, soft = mcp_check.assess(expected, [event])
        self.assertEqual((problems, [n for n, _, _ in soft]), ([], ["standin-soft"]))
        expected["services"][1]["required"] = True
        self.assertEqual(mcp_check.assess(expected, [event])[0], [("standin-soft", "status failed")])



@unittest.skipUnless(HAS_YAML, "needs PyYAML")
class FailureComments(unittest.TestCase):
    """The failure comment's own shell, run with a stub `gh`: it names the right cause, and the check can't be skipped
    past by a flag that leaves the job green."""

    # workflow, job that ran the agent, the env that says the job failed after preparing and before the agent
    CASES = (
        ("factory-implement.yml", "implement", {"IMPLEMENT": "failure"}),
        ("factory-revise.yml", "revise", {"GATE": "success"}),
        ("factory-plan.yml", "plan", {"CLAIM": "success", "PLAN": "failure"}),
        ("factory-revise-doc.yml", "revise", {"GATE": "success"}),
    )

    def setUp(self):
        rendered = render.render_all(FACTORY, FACTORY / "templates")
        self.flows = {n: yaml.safe_load(rendered[n]) for n in rendered}

    def comment(self, workflow, env, result=None):
        step = next(s for s in self.flows[workflow]["jobs"]["report-failure"]["steps"] if s.get("name", "").startswith("Comment on the"))
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            stub = d / "bin"
            stub.mkdir()
            (stub / "gh").write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> "$GH_LOG"\n')
            (stub / "gh").chmod(0o755)
            base = {"PREPARED": "success", "PACKAGED": "skipped", "RAN": "skipped", "MCPCHECK": "skipped", "MCP": "", "LOST": "",
                    "LOST_LOG": "", "RESUMABLE": "", "APP_TOKEN": "", "PUBLISH": "skipped", "STOP": "skipped", "RUN_URL": "https://run",
                    "ISSUE_NUMBER": "1", "PR": "1", "GH_REPO": "o/r", "GH_TOKEN": "x", "GH_LOG": str(d / "log"),
                    "RUNNER_TEMP": str(d), "GITHUB_RUN_ID": "9"}
            if result is not None:
                (d / "result").mkdir()
                (d / "result" / "result.json").write_text(json.dumps(result))
            out = subprocess.run(["bash", "-c", step["run"]], capture_output=True, text=True,
                                 env={**os.environ, **base, **env, "PATH": f"{stub}:{os.environ['PATH']}"})
            log = (d / "log").read_text() if (d / "log").exists() else ""
            return out, log

    @unittest.skipUnless(shutil.which("jq"), "needs jq")
    def test_a_blocked_triage_says_what_blocked_it(self):
        env = {"START": "success", "TRIAGE": "success", "APPLY": "failure", "WITHHELD": ""}
        blocked = {"comment": "**Triage blocked:** the context file\nis missing; ask @cd about #12 <!-- x -->"}
        _, log = self.comment("factory-triage.yml", env, blocked)
        self.assertIn("Triage was blocked: the context file is missing; ask @\u200bcd about #\u200b12 &lt;!-- x -->", log)
        for other in (None, {"comment": "Looks ready."}, {"comment": "**Triage blocked:** ghp_" + "A" * 36}):
            _, log = self.comment("factory-triage.yml", env, other)
            self.assertIn("The triage result could not be applied", log)
            self.assertNotIn("ghp_", log)

    def test_a_revision_that_was_pushed_is_never_called_failed(self):
        for workflow in ("factory-revise.yml", "factory-revise-doc.yml"):
            _, log = self.comment(workflow, {"GATE": "success", "RAN": "success", "PACKAGED": "success", "CHECKED": "success",
                                             "PUSHED": "success", "BASE": "a" * 40, "MERGED": ""})
            self.assertIn("the revision is pushed to this PR, but a step after that failed", log, workflow)
            self.assertNotIn("doesn't count", log, workflow)

    def test_a_clean_merge_is_never_called_conflicted(self):
        for workflow in ("factory-revise.yml", "factory-revise-doc.yml"):
            _, log = self.comment(workflow, {"GATE": "success", "RESOLVE": "true", "CLEAN": "yes", "PUSHED": "", "BASE": "a" * 40,
                                             "MERGED": "b" * 40})
            self.assertIn("merges cleanly into this PR now", log, workflow)
            self.assertNotIn("still conflicted", log, workflow)

    @unittest.skipUnless(shutil.which("jq"), "needs jq")
    def test_a_resumable_plan_says_what_was_saved(self):
        env = {"CLAIM": "success", "PLAN": "failure", "MCPCHECK": "success", "LOST": "stopped at the limit", "RESUMABLE": "yes",
               "APP_TOKEN": "app"}
        for saved, words in (("yes", "Its session and its work so far are saved."),
                             ("", "Its session is saved, but the files it had written could not be")):
            _, log = self.comment("factory-plan.yml", {**env, "WORK_SAVED": saved})
            self.assertIn(words, log)
        outputs = self.flows["factory-plan.yml"]["jobs"]["plan"]["outputs"]
        self.assertIn("steps.lost-session.outcome == 'success'", outputs["resumable"])

    def test_a_run_stopped_before_the_agent_says_so(self):
        # What the pre-agent fail-fast produces: prepared, then the MCP config step failed, so no agent and no check ran.
        for workflow, job, env in self.CASES:
            out, log = self.comment(workflow, {**env, "PREPARED": "success", "MCPCHECK": "skipped", "RAN": "skipped", "LOST": ""})
            self.assertEqual(out.returncode, 0, (workflow, out.stderr))
            self.assertIn("before the agent started", log, workflow)
            self.assertNotIn("agent failed", log, workflow)
            self.assertIn("the MCP config step", log, workflow)

    def test_the_cause_still_wins_when_the_check_ran(self):
        for workflow, job, env in self.CASES:
            out, log = self.comment(workflow, {**env, "MCPCHECK": "failure", "MCP": "svc: status failed", "RAN": "success"})
            self.assertIn("svc: status failed", log, workflow)
            self.assertNotIn("before the agent started", log, workflow)

    def test_the_check_cannot_leave_the_job_green(self):
        for workflow, job, _ in self.CASES:
            flow = self.flows[workflow]
            check = next(s for s in flow["jobs"][job]["steps"] if s.get("id") == "mcp")
            self.assertNotIn("continue-on-error", check, workflow)
            # The writer job runs only on a successful job, so a green job with a skipped-past check would publish the
            # unchecked run.
            self.assertIn(f"needs.{job}.result == 'success'", flow["jobs"]["writer"]["if"], workflow)


if __name__ == "__main__":
    unittest.main()
