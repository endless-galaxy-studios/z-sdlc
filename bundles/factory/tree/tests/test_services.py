"""Tests for services.py: validation, every slot masked in every run, wiring only for listed stages,
nothing secret in the agent's context, and MCP servers by slot."""

import json
import pathlib
import sys
import tempfile
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import services as svc  # noqa: E402

ENV = {"name": "sentry", "stages": ["plan", "spec"], "slot": "FACTORY_SVC_1", "attach": "env", "read_only": True,
       "domains": ["sentry.io", "*.sentry.io"], "auth": "Authorization: Bearer $FACTORY_SVC_1"}
MCP = {"name": "linear", "stages": ["plan"], "slot": "FACTORY_SVC_2", "attach": "mcp", "read_only": True,
       "url": "https://mcp.linear.app/mcp", "prefix": "Bearer "}
EXEC = {"name": "memory", "stages": ["implement", "execute", "revise"], "slot": "FACTORY_EXEC_SVC_1", "attach": "mcp",
        "read_only": True, "url": "https://memory.example/mcp", "prefix": "Bearer ",
        "tools": ["memory_search", "memory_get"]}
BASE = {"sandbox": {"network": {"allowedDomains": ["localhost"]}, "credentials": {"envVars": []}}}


def load(services):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump({"services": services}, f)
    return svc.load(f.name)


class Validation(unittest.TestCase):
    def test_accepts(self):
        self.assertEqual(len(load([ENV])), 1)
        self.assertEqual(load([]), [])
        self.assertEqual(len(load([ENV, MCP, EXEC])), 3)
        self.assertEqual(len(load([dict(MCP, tools=["list_issues"])])), 1)

    def test_read_only_required(self):
        for bad in [[{k: v for k, v in ENV.items() if k != "read_only"}], [dict(ENV, read_only=False)],
                    [dict(MCP, read_only=False)], [dict(EXEC, read_only=False)]]:
            with self.assertRaises(svc.Invalid, msg=bad):
                load(bad)

    def test_mcp_needs_an_https_url(self):
        # The credential always goes in Authorization (mcp_servers), so an entry names no header.
        with self.assertRaisesRegex(svc.Invalid, "unknown fields"):
            load([dict(MCP, header="Authorization")])
        with self.assertRaises(svc.Invalid):
            load([dict(MCP, url="http://mcp.linear.app/mcp")])

    def test_one_tier_per_entry(self):
        for bad in [[dict(MCP, stages=["plan", "implement"])], [dict(EXEC, stages=["revise", "spec"])]]:
            with self.assertRaisesRegex(svc.Invalid, "never both", msg=bad):
                load(bad)

    def test_execution_entries(self):
        with self.assertRaisesRegex(svc.Invalid, "must be attach mcp"):
            load([dict(ENV, stages=["implement"], slot="FACTORY_EXEC_SVC_1")])
        with self.assertRaisesRegex(svc.Invalid, "required for an execution stage"):
            load([{k: v for k, v in EXEC.items() if k != "tools"}])
        # Each tier has its own slots: a planning secret never reaches a strict-tier job.
        with self.assertRaisesRegex(svc.Invalid, "slot must be one of"):
            load([dict(EXEC, slot="FACTORY_SVC_1")])
        with self.assertRaisesRegex(svc.Invalid, "slot must be one of"):
            load([dict(MCP, slot="FACTORY_EXEC_SVC_1")])

    def test_tools_lists(self):
        for tools in ([], ["ok", "ok"], ["bad tool"], ["../x"], [1], "memory_search"):
            with self.assertRaises(svc.Invalid, msg=tools):
                load([dict(EXEC, tools=tools)])

    def test_refuses(self):
        for bad in [[dict(ENV, domains=["*"])], [dict(ENV, domains=["*.com"])], [dict(ENV, domains=[])],
                    [dict(ENV, stages=["implement"])], [dict(ENV, stages=[])], [dict(ENV, slot="FACTORY_SVC_9")],
                    [ENV, dict(ENV, name="other")], [ENV, dict(ENV, slot="FACTORY_SVC_3")],
                    [dict(ENV, name="Bad Name")], [dict(ENV, attach="file")],
                    [dict(ENV, extra=1)], [dict(ENV, domains=["e.com/path"])]]:
            with self.assertRaises(svc.Invalid, msg=bad):
                load(bad)


class Prefix(unittest.TestCase):
    def test_a_scheme_word_hyphens_inside_and_one_optional_space(self):
        # Sentry takes a direct API token as "Authorization: Sentry-Bearer <token>".
        for good in ("", "Bearer ", "Bearer", "Token ", "Sentry-Bearer ", "X "):
            load([dict(MCP, prefix=good)])
        for bad in (" ", "Bearer- ", "-Bearer ", "Sentry--", "Bearer\n", "Bearer \n", "Bearer  ", "Bearer x",
                    "B" * 21 + " ", "Sentry_Bearer ", 5):
            with self.assertRaises(svc.Invalid, msg=repr(bad)):
                load([dict(MCP, prefix=bad)])

    def test_the_server_sends_the_scheme_before_the_slot(self):
        servers = svc.mcp_servers(load([dict(MCP, prefix="Sentry-Bearer ")]), "plan")
        self.assertEqual(servers["linear"]["headers"], {"Authorization": "Sentry-Bearer ${FACTORY_SVC_2}"})


class WholeValues(unittest.TestCase):
    def test_a_trailing_line_break_is_refused(self):
        # A pattern ending in $ matches before a final line break: each value is matched whole.
        for bad in ([dict(ENV, name="sentry\n")], [dict(ENV, domains=["sentry.io\n"])],
                    [dict(MCP, url="https://mcp.linear.app/mcp\n")], [dict(EXEC, tools=["memory_search\n"])]):
            with self.assertRaises(svc.Invalid, msg=repr(bad)):
                load(bad)
        load([ENV, MCP, EXEC])

class Settings(unittest.TestCase):
    def masks(self, out):
        return {v["name"]: v for v in out["sandbox"]["credentials"]["envVars"]}

    def test_every_slot_masked_even_with_no_services(self):
        out = svc.settings(BASE, [], "plan")
        masks = self.masks(out)
        self.assertEqual(set(masks), set(svc.SLOTS + svc.EXEC_SLOTS))
        self.assertTrue(all(m["mode"] == "mask" and m["injectHosts"] == [] for m in masks.values()))
        self.assertEqual(out["sandbox"]["network"]["allowedDomains"], ["localhost"])
        self.assertNotIn("tlsTerminate", out["sandbox"]["network"])

    def test_env_service_wired_for_its_stages_only(self):
        services = load([ENV, MCP])
        out = svc.settings(BASE, services, "plan")
        self.assertEqual(self.masks(out)["FACTORY_SVC_1"]["injectHosts"], ["sentry.io", "*.sentry.io"])
        self.assertEqual(self.masks(out)["FACTORY_SVC_2"]["injectHosts"], [])  # mcp: never in the sandbox
        self.assertEqual(out["sandbox"]["network"]["allowedDomains"], ["localhost", "sentry.io", "*.sentry.io"])
        self.assertEqual(out["sandbox"]["network"]["tlsTerminate"], {})
        other = svc.settings(BASE, services, "implement")
        self.assertTrue(all(m["injectHosts"] == [] for m in self.masks(other).values()))
        self.assertEqual(other["sandbox"]["network"]["allowedDomains"], ["localhost"])
        self.assertNotIn("permissions", other)

    def test_mcp_tools_allowed_for_their_stages_only(self):
        services = load([ENV, MCP, EXEC])
        self.assertEqual(svc.settings(BASE, services, "plan")["permissions"]["allow"], ["mcp__linear"])
        self.assertEqual(svc.settings(BASE, services, "execute")["permissions"]["allow"],
                         ["mcp__memory__memory_search", "mcp__memory__memory_get"])
        self.assertNotIn("permissions", svc.settings(BASE, services, "spec"))
        # An execution slot is masked with nothing injected, like every mcp slot.
        masks = self.masks(svc.settings(BASE, services, "implement"))
        self.assertEqual(masks["FACTORY_EXEC_SVC_1"]["injectHosts"], [])
        base = {"permissions": {"allow": ["mcp__context7", "mcp__memory__memory_get"]}}
        self.assertEqual(svc.settings(base, services, "revise")["permissions"]["allow"],
                         ["mcp__context7", "mcp__memory__memory_get", "mcp__memory__memory_search"])

    def test_base_is_not_mutated_and_slots_not_duplicated(self):
        base = {"sandbox": {"credentials": {"envVars": [{"name": "FACTORY_SVC_1", "mode": "mask", "injectHosts": ["x.io"]},
                                                        {"name": "OTHER", "mode": "mask", "injectHosts": []}]}}}
        snapshot = json.dumps(base)
        out = svc.settings(base, [], "plan")
        self.assertEqual(json.dumps(base), snapshot)
        names = [v["name"] for v in out["sandbox"]["credentials"]["envVars"]]
        self.assertEqual(sorted(names), sorted(svc.SLOTS + svc.EXEC_SLOTS + ["OTHER"]))


class ContextAndMcp(unittest.TestCase):
    def test_context_has_no_values(self):
        ctx = svc.context(load([ENV, MCP, EXEC]), "plan")
        self.assertEqual([e["name"] for e in ctx["services"]], ["sentry", "linear"])
        self.assertEqual(ctx["services"][0]["variable"], "FACTORY_SVC_1")
        self.assertEqual(svc.context(load([ENV]), "implement"), {"services": []})
        exec_ctx = svc.context(load([EXEC]), "revise")["services"][0]
        self.assertEqual((exec_ctx["name"], exec_ctx["tools"]), ("memory", ["memory_search", "memory_get"]))
        self.assertNotIn("variable", exec_ctx)

    def test_mcp_server_by_slot(self):
        self.assertEqual(svc.mcp_servers(load([EXEC]), "implement")["memory"]["headers"],
                         {"Authorization": "Bearer ${FACTORY_EXEC_SVC_1}"})
        servers = svc.mcp_servers(load([ENV, MCP]), "plan")
        self.assertEqual(servers, {"linear": {"type": "http", "url": "https://mcp.linear.app/mcp",
                                              "headers": {"Authorization": "Bearer ${FACTORY_SVC_2}"}}})
        self.assertEqual(svc.mcp_servers([MCP], "spec"), {})

    def test_expected_list_is_the_stages_mcp_services_only(self):
        services = load([ENV, MCP, EXEC])
        self.assertEqual(svc.expected(services, "revise"),
                         {"stage": "revise", "services": [{"name": "memory", "tools": ["mcp__memory__memory_search", "mcp__memory__memory_get"],
                                                           "required": True}]})
        # env services aren't MCP servers, and a stage with none has an empty list.
        self.assertEqual(svc.expected(services, "spec"), {"stage": "spec", "services": []})
        self.assertEqual(svc.expected(services, "execute")["services"][0]["name"], "memory")
        self.assertEqual(svc.expected([ENV], "plan")["services"], [])

    def test_expected_tools_are_the_names_the_permissions_allow(self):
        # One naming rule: the check compares what the settings let the agent call.
        services = load([EXEC, dict(MCP, tools=["list_issues"], stages=["implement"], slot="FACTORY_EXEC_SVC_2")])
        allowed = svc.settings(BASE, services, "implement")["permissions"]["allow"]
        listed = [t for s in svc.expected(services, "implement")["services"] for t in s["tools"]]
        self.assertEqual(sorted(listed), sorted(allowed))
        # A planning entry with no tools is allowed as a whole server; there is no tool name to check.
        self.assertEqual(svc.expected(load([MCP]), "plan")["services"], [{"name": "linear", "tools": [], "required": True}])


class Required(unittest.TestCase):
    """`required` (default true) on an mcp entry: whether the stage's run fails when the server doesn't connect."""

    def test_default_is_true_and_the_value_goes_into_the_expected_list(self):
        self.assertTrue(svc.expected(load([EXEC]), "implement")["services"][0]["required"])
        soft = load([dict(EXEC, required=False)])
        self.assertEqual(soft[0]["required"], False)
        self.assertIs(svc.expected(soft, "implement")["services"][0]["required"], False)
        self.assertIs(svc.expected(load([dict(EXEC, required=True)]), "implement")["services"][0]["required"], True)

    def test_a_planning_entry_may_be_optional_too(self):
        self.assertIs(svc.expected(load([dict(MCP, required=False)]), "plan")["services"][0]["required"], False)

    def test_only_a_boolean_and_only_on_mcp(self):
        for value in ("false", 0, 1, None, "no", [], {}):
            with self.assertRaisesRegex(svc.Invalid, "required must be true or false", msg=repr(value)):
                load([dict(EXEC, required=value)])
        # An env service has no startup check to require: refused, with the reason, not as an unknown field.
        for value in (True, False):
            with self.assertRaisesRegex(svc.Invalid, "required applies only to an attach mcp service"):
                load([dict(ENV, required=value)])

    def test_it_changes_nothing_but_the_list(self):
        hard, soft = load([EXEC]), load([dict(EXEC, required=False)])
        self.assertEqual(svc.settings(BASE, hard, "implement"), svc.settings(BASE, soft, "implement"))
        self.assertEqual(svc.mcp_servers(hard, "implement"), svc.mcp_servers(soft, "implement"))


class OptionalInContext(unittest.TestCase):
    """The agent's context says which services are optional, so it reports one that is absent instead of implying it checked."""

    def test_an_optional_service_says_so(self):
        entries = svc.context(load([dict(MCP, required=False)]), "plan")["services"]
        self.assertIs(entries[0]["required"], False)
        self.assertIn("optional", entries[0]["note"])
        self.assertIn("say so in your result", entries[0]["note"])

    def test_a_required_one_does_not(self):
        entry = svc.context(load([MCP]), "plan")["services"][0]
        self.assertIs(entry["required"], True)
        self.assertNotIn("optional", entry["note"])


class ExecutionSlots(unittest.TestCase):
    """Execution stages have four credential slots, as planning does."""

    def test_four_slots_each_used_once(self):
        self.assertEqual(svc.EXEC_SLOTS, [f"FACTORY_EXEC_SVC_{n}" for n in range(1, 5)])
        self.assertEqual(len(svc.EXEC_SLOTS), len(svc.SLOTS))
        entries = [dict(EXEC, name=f"s{n}", slot=f"FACTORY_EXEC_SVC_{n}") for n in range(1, 5)]
        self.assertEqual(len(load(entries)), 4)
        masks = {e["name"] for e in svc.settings(BASE, load(entries), "implement")["sandbox"]["credentials"]["envVars"]}
        for slot in svc.EXEC_SLOTS:
            self.assertIn(slot, masks)
        for bad in ("FACTORY_EXEC_SVC_5", "FACTORY_EXEC_SVC_0", "FACTORY_SVC_3"):
            with self.assertRaisesRegex(svc.Invalid, "slot must be one of"):
                load([dict(EXEC, slot=bad)])
        with self.assertRaisesRegex(svc.Invalid, "each used once"):
            load([entries[3], dict(entries[3], name="again")])


class ExpectedFile(unittest.TestCase):
    """main() writes the expected list only when asked: the six-argument call sites (plan, revise-doc and two in
    smoke, in three templates) keep working."""

    def run_main(self, *extra):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            (d / "services.json").write_text(json.dumps({"services": [EXEC]}))
            (d / "base.json").write_text(json.dumps(BASE))
            (d / "mcp.json").write_text('{"mcpServers": {}}')
            args = ["services.py", str(d / "services.json"), "implement", str(d / "base.json"), str(d / "out.json"),
                    str(d / "context.json"), str(d / "mcp.json"), *[str(d / e) for e in extra]]
            old, sys.argv = sys.argv, args
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    code = svc.main()
            finally:
                sys.argv = old
            return code, {f.name: f.read_text() for f in d.iterdir()}

    def test_written_when_a_path_is_given(self):
        code, files = self.run_main("expected.json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(files["expected.json"]),
                         {"stage": "implement", "services": [{"name": "memory", "tools": ["mcp__memory__memory_search", "mcp__memory__memory_get"],
                                                      "required": True}]})

    def test_six_arguments_still_work(self):
        code, files = self.run_main()
        self.assertEqual(code, 0)
        self.assertNotIn("expected.json", files)


if __name__ == "__main__":
    unittest.main()
