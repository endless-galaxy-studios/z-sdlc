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

    def test_read_only_declared(self):
        # Declared on every entry, as a boolean: a missing or other value is refused.
        for bad in [[{k: v for k, v in e.items() if k != "read_only"}] for e in (ENV, MCP, EXEC)] + \
                   [[dict(EXEC, read_only=v)] for v in ("false", 0, 1, None)]:
            with self.assertRaisesRegex(svc.Invalid, "read_only must be true", msg=bad):
                load(bad)

    def test_a_key_that_can_write_serves_only_an_mcp_entry_with_a_tools_list(self):
        # D2 rule 8 (CD, 2026-12-18): the tools list bounds what the agent can do with the key.
        self.assertEqual(load([dict(EXEC, read_only=False)])[0]["read_only"], False)
        self.assertEqual(len(load([dict(MCP, read_only=False, tools=["list_issues"])])), 1)
        for bad in [[dict(ENV, read_only=False)], [dict(MCP, read_only=False)]]:
            with self.assertRaisesRegex(svc.Invalid, "serves only an attach mcp service with a tools list", msg=bad):
                load(bad)

    def test_mcp_needs_an_https_url(self):
        # The credential always goes in Authorization (mcp_servers), so an entry names no header.
        with self.assertRaisesRegex(svc.Invalid, "unknown fields"):
            load([dict(MCP, header="Authorization")])
        with self.assertRaises(svc.Invalid):
            load([dict(MCP, url="http://mcp.linear.app/mcp")])

    def test_stages_are_known_names(self):
        for bad in ([], ["deploy"], ["plan", "triage"], "plan", [["plan"]], None):
            with self.assertRaisesRegex(svc.Invalid, "stages must be a non-empty list", msg=bad):
                load([dict(EXEC, stages=bad)])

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


PLAN_FS = {"name": "firestore", "stages": ["plan", "spec"], "slot": "FACTORY_SVC_1", "attach": "mcp", "read_only": True,
           "url": "https://plan.example/mcp", "prefix": "Bearer ", "tools": ["query"]}
EXEC_FS = {"name": "firestore", "stages": ["implement", "execute", "revise"], "slot": "FACTORY_EXEC_SVC_2",
           "attach": "mcp", "read_only": False, "url": "https://exec.example/mcp", "prefix": "Sentry-Bearer ",
           "tools": ["get_document"]}


class PerTierNames(unittest.TestCase):
    """A name is unique within its tier (CD, 2026-12-18): the same server can have a planning entry and an execution
    entry under one name, since the project's agents are granted its tools by name, and each stage gets only its own
    tier's entry."""

    def test_one_entry_per_tier(self):
        self.assertEqual(len(load([PLAN_FS, EXEC_FS])), 2)
        with self.assertRaisesRegex(svc.Invalid, "duplicate service name 'firestore' in the planning tier"):
            load([PLAN_FS, dict(PLAN_FS, slot="FACTORY_SVC_2", stages=["spec"])])
        with self.assertRaisesRegex(svc.Invalid, "duplicate service name 'firestore' in the execution tier"):
            load([EXEC_FS, dict(EXEC_FS, slot="FACTORY_EXEC_SVC_3", stages=["revise"])])

    def test_each_tier_is_still_held_to_its_own_rules(self):
        # Sharing a name with a planning entry doesn't let an execution entry be an env service, go without a tools
        # list, or take a planning slot.
        for bad in [dict(ENV, name="firestore", stages=["implement"], slot="FACTORY_EXEC_SVC_2"),
                    {k: v for k, v in EXEC_FS.items() if k != "tools"}, dict(EXEC_FS, slot="FACTORY_SVC_2")]:
            with self.assertRaises(svc.Invalid, msg=bad):
                load([PLAN_FS, bad])

    def test_a_stage_gets_only_its_own_tiers_url_slot_and_tools(self):
        services = load([PLAN_FS, EXEC_FS])
        for stages, own, other in ((("plan", "spec"), PLAN_FS, EXEC_FS),
                                   (("implement", "execute", "revise"), EXEC_FS, PLAN_FS)):
            for stage in stages:
                self.assertEqual(svc.mcp_servers(services, stage), {"firestore": {
                    "type": "http", "url": own["url"],
                    "headers": {"Authorization": f"{own['prefix']}${{{own['slot']}}}"}}}, stage)
                allow = svc.settings(BASE, services, stage)["permissions"]["allow"]
                self.assertEqual(allow, [f"mcp__firestore__{own['tools'][0]}"], stage)
                self.assertNotIn(f"mcp__firestore__{other['tools'][0]}", allow, stage)
                self.assertEqual(svc.expected(services, stage)["services"],
                                 [{"name": "firestore", "tools": [f"mcp__firestore__{own['tools'][0]}"],
                                   "required": True}], stage)
                self.assertEqual([e["tools"] for e in svc.context(services, stage)["services"]], [own["tools"]], stage)
                # Neither slot reaches sandboxed Bash in plain text, whichever tier the stage is in.
                masks = {v["name"]: v for v in svc.settings(BASE, services, stage)["sandbox"]["credentials"]["envVars"]}
                self.assertEqual((masks[own["slot"]]["mode"], masks[other["slot"]]["mode"]), ("mask", "mask"))


BOTH = {"name": "memory", "stages": ["plan", "spec", "implement", "execute", "revise"], "slot": "FACTORY_EXEC_SVC_3",
        "attach": "mcp", "read_only": False, "url": "https://memory.example/mcp", "prefix": "Bearer ",
        "tools": ["memory_search", "memory_store"]}


class BothTiers(unittest.TestCase):
    """One entry for a service both tiers use (CD, 2026-12-19): one slot, one secret, the same url and tools in every
    stage it lists. It's held to the execution tier's rules, and takes its name in both tiers."""

    def test_one_entry_serves_every_stage_it_lists(self):
        services = load([BOTH])
        for stage in sorted(svc.STAGES | svc.EXEC_STAGES):
            self.assertEqual(svc.mcp_servers(services, stage), {"memory": {
                "type": "http", "url": BOTH["url"], "headers": {"Authorization": "Bearer ${FACTORY_EXEC_SVC_3}"}}},
                stage)
            settings = svc.settings(BASE, services, stage)
            self.assertEqual(settings["permissions"]["allow"], ["mcp__memory__memory_search", "mcp__memory__memory_store"],
                             stage)
            masks = {v["name"]: v["mode"] for v in settings["sandbox"]["credentials"]["envVars"]}
            self.assertEqual(masks["FACTORY_EXEC_SVC_3"], "mask", stage)
            self.assertEqual([e["name"] for e in svc.expected(services, stage)["services"]], ["memory"], stage)
        # Only the stages it lists.
        services = load([dict(BOTH, stages=["plan", "implement"])])
        self.assertEqual(svc.mcp_servers(services, "spec"), {})
        self.assertEqual(svc.mcp_servers(services, "revise"), {})
        self.assertEqual(list(svc.mcp_servers(services, "plan")), ["memory"])

    def test_it_is_held_to_the_execution_tiers_rules(self):
        # An execution slot (a repository secret, which both tiers' jobs reference), attach mcp, a tools list: a
        # planning slot never reaches a strict-tier job, and Bash runs agent-written code there.
        for bad, why in ((dict(BOTH, slot="FACTORY_SVC_1"), "an entry with an execution stage takes an execution slot"),
                         ({k: v for k, v in dict(BOTH, read_only=True).items() if k != "tools"},
                          "required for an execution stage"),
                         (dict(ENV, stages=["plan", "implement"], slot="FACTORY_EXEC_SVC_3"), "must be attach mcp")):
            with self.assertRaisesRegex(svc.Invalid, why, msg=bad):
                load([bad])

    def test_its_name_is_taken_in_both_tiers(self):
        for other, tier in ((dict(PLAN_FS, name="memory"), "planning"), (dict(EXEC_FS, name="memory"), "execution")):
            for services in ([BOTH, other], [other, BOTH]):
                with self.assertRaisesRegex(svc.Invalid, f"duplicate service name 'memory' in the {tier} tier"):
                    load(services)
        # Beside other services, each in its own slot.
        self.assertEqual(len(load([BOTH, PLAN_FS, EXEC_FS])), 3)

    def test_the_project_settings_check_covers_every_stage(self):
        services = load([BOTH])
        wide = {"permissions": {"allow": ["mcp__memory"]}}
        for stage in ("plan", "implement"):
            self.assertEqual(svc.widening(wide, services, stage), ["mcp__memory"], stage)


class KnowledgeService(unittest.TestCase):
    """An mcp entry may say it's the project's knowledge layer (CD, 2026-12-20): an adapter's memory store. The
    expected list carries the flag, for the knowledge record to count the calls to its listed tools."""

    def test_the_expected_list_carries_it(self):
        services = load([dict(BOTH, knowledge=True), dict(EXEC_FS, stages=["implement"])])
        for stage in ("plan", "implement"):
            entries = {e["name"]: e for e in svc.expected(services, stage)["services"]}
            self.assertIs(entries["memory"]["knowledge"], True, stage)
        self.assertNotIn("knowledge", {e["name"]: e for e in svc.expected(services, "implement")["services"]}["firestore"])
        # False, or left out, adds nothing to the list: the expected lists of projects without one don't change.
        for entry in (dict(BOTH, knowledge=False), BOTH):
            self.assertNotIn("knowledge", svc.expected(load([entry]), "plan")["services"][0])

    def test_only_an_mcp_entry_with_a_tools_list(self):
        for bad, why in ((dict(ENV, knowledge=True), "knowledge applies only to an attach mcp service"),
                         (dict(MCP, knowledge=True), "a knowledge service needs a tools list"),
                         (dict(BOTH, knowledge="yes"), "knowledge must be true or false"),
                         (dict(BOTH, knowledge=1), "knowledge must be true or false")):
            with self.assertRaisesRegex(svc.Invalid, why, msg=bad):
                load([bad])
        self.assertEqual(len(load([dict(MCP, knowledge=True, tools=["search"])])), 1)

    def test_at_most_one_a_stage(self):
        with self.assertRaisesRegex(svc.Invalid, "the plan stage has more than one knowledge service"):
            load([dict(BOTH, knowledge=True), dict(MCP, knowledge=True, tools=["search"])])
        # One entry per tier under one name (different keys): each tier's is that tier's one.
        planning = dict(BOTH, stages=["plan", "spec"], slot="FACTORY_SVC_1", read_only=True, knowledge=True)
        execution = dict(BOTH, stages=["implement", "execute", "revise"], knowledge=True)
        self.assertEqual(len(load([planning, execution])), 2)


class Caveat(unittest.TestCase):
    """An entry's caveat: one line the agent reads with the service in its context (how old a copy's data is)."""

    def test_it_reaches_the_agent_with_its_service_and_only_for_its_stages(self):
        words = "a nightly copy: its data can be a day old"
        services = load([dict(ENV, caveat=words), dict(EXEC, caveat=words), MCP])
        for stage, names in (("plan", ["sentry", "linear"]), ("implement", ["memory"])):
            entries = svc.context(services, stage)["services"]
            self.assertEqual([e["name"] for e in entries], names)
            self.assertEqual([e.get("caveat") for e in entries], [words] + [None] * (len(names) - 1) if stage == "plan"
                             else [words])
        # It changes nothing else: the settings, the servers and the expected list are the same without it.
        plain = load([ENV, EXEC, MCP])
        for stage in ("plan", "implement"):
            self.assertEqual(svc.settings(BASE, services, stage), svc.settings(BASE, plain, stage))
            self.assertEqual(svc.mcp_servers(services, stage), svc.mcp_servers(plain, stage))
            self.assertEqual(svc.expected(services, stage), svc.expected(plain, stage))

    def test_one_printable_line_of_at_most_700_characters(self):
        self.assertEqual(len(load([dict(MCP, caveat="x" * 700)])), 1)
        for bad in ("x" * 701, "two\nlines", "tab\there", 7, None, ["a"]):
            with self.assertRaisesRegex(svc.Invalid, "caveat must be one printable line", msg=bad):
                load([dict(MCP, caveat=bad)])


class ProjectSettings(unittest.TestCase):
    """The project's own .claude/settings.json, which the agent steps load, can't allow a stage's mcp server more than
    its entry's tools list."""

    def wide(self, allow, stage="implement", services=(PLAN_FS, EXEC_FS)):
        return svc.widening({"permissions": {"allow": allow}}, load(list(services)), stage)

    def test_the_whole_server_a_wildcard_or_an_unlisted_tool_widens_it(self):
        for rule in ("mcp__firestore", "mcp__firestore__*", "mcp__*", "mcp__fire*", "mcp__*__*", "mcp__firestore__delete"):
            self.assertEqual(self.wide([rule]), [rule], rule)

    def test_a_listed_tool_another_server_or_another_kind_of_rule_does_not(self):
        self.assertEqual(self.wide(["mcp__firestore__get_document", "mcp__firestore-admin__x", "mcp__context7",
                                    "Bash(ls:*)", "Read", 7]), [])
        self.assertEqual(svc.widening({}, load([EXEC_FS]), "implement"), [])
        self.assertEqual(svc.widening({"permissions": {"allow": "mcp__firestore"}}, load([EXEC_FS]), "implement"), [])

    def test_each_stage_is_judged_by_its_own_tiers_list(self):
        self.assertEqual(self.wide(["mcp__firestore__get_document"], stage="plan"), ["mcp__firestore__get_document"])
        self.assertEqual(self.wide(["mcp__firestore__query"], stage="plan"), [])
        self.assertEqual(self.wide(["mcp__firestore__query"], stage="revise"), ["mcp__firestore__query"])

    def test_a_planning_entry_with_no_list_allows_its_whole_server_anyway(self):
        self.assertEqual(self.wide(["mcp__linear"], stage="plan", services=(MCP,)), [])


class ExpectedFile(unittest.TestCase):
    """main() writes the expected list only when asked: the six-argument call sites (plan, revise-doc and two in
    smoke, in three templates) keep working."""

    def run_main(self, *extra, project=None):
        import contextlib
        import io
        import os
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            (d / "services.json").write_text(json.dumps({"services": [EXEC]}))
            (d / "base.json").write_text(json.dumps(BASE))
            (d / "mcp.json").write_text('{"mcpServers": {}}')
            if project is not None:
                (d / ".claude").mkdir()
                (d / ".claude" / "settings.json").write_text(json.dumps(project))
            args = ["services.py", str(d / "services.json"), "implement", str(d / "base.json"), str(d / "out.json"),
                    str(d / "context.json"), str(d / "mcp.json"), *[str(d / e) for e in extra]]
            # main() reads the project's settings from the working directory, the checkout's root in a job.
            old, sys.argv, cwd = sys.argv, args, os.getcwd()
            out = io.StringIO()
            try:
                os.chdir(d)
                with contextlib.redirect_stdout(out):
                    code = svc.main()
            finally:
                sys.argv = old
                os.chdir(cwd)
            self.output = out.getvalue()
            return code, {f.name: f.read_text() for f in d.iterdir() if f.is_file()}

    def test_a_project_setting_that_widens_a_list_stops_the_stage(self):
        code, files = self.run_main("expected.json", project={"permissions": {"allow": ["mcp__memory"]}})
        self.assertEqual(code, 1)
        self.assertIn("::error::services: .claude/settings.json's permissions.allow", self.output)
        self.assertNotIn("expected.json", files)
        code, _ = self.run_main("expected.json", project={"permissions": {"allow": ["mcp__memory__memory_get"]}})
        self.assertEqual(code, 0)
        code, _ = self.run_main("expected.json", project={"permissions": "not json's shape"})
        self.assertEqual(code, 0)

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
