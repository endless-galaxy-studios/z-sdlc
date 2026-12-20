"""External services for factory agents (.github/factory/services.json; process/factory.md D2 rules 9 and 10).

Usage: python3 -I services.py <services.json> <stage> <base-settings> <out-settings> <context-out> <mcp-config> [<expected-out>]

Builds a stage's sandbox settings from a frozen base file plus the services that stage may use, writes
a non-secret services context for the agent, and adds MCP servers to the MCP config. Credentials sit
in fixed slots, GitHub secrets the agent step's env references literally (a workflow can't name a secret
at runtime): FACTORY_SVC_1..4 for the planning stages (plan, spec; the factory-planning environment's
secrets) and FACTORY_EXEC_SVC_1..4 for an entry with an execution stage (implement, execute, revise; repository
secrets, which every stage's agent step references, so an entry for both tiers is one secret). The slot values never
pass through this script.

- env services (planning only): the slot is masked in the Bash sandbox (sandboxed commands see a
  placeholder) and the proxy injects the real value only on requests to the service's domains, which
  are allowed.
- mcp services: an HTTP MCP server in the main process's config with the slot in its Authorization
  header, as Context7 has its key. The sandbox never sees the value. The header is always Authorization,
  so an entry doesn't name it: Node's fetch, which the MCP client is built on, drops Authorization on a
  redirect to another origin but keeps a custom header, so the credential reaches no URL but the configured one.
  The tools the agent may call are the entry's `tools` (all the server's when an entry gives none, for
  planning only): they go into the settings' permissions.allow, and auto mode can't prompt for others.
- With <expected-out>, the stage's mcp services (names and final tool names, built as the permissions' are) are also written there, for mcp_check.py to
  judge the run by after the agent. An entry's `required` (default true; mcp entries only) goes with each: a server with
  required false that doesn't connect, or lacks a listed tool, doesn't fail the run: mcp_check.py reports it as
  soft_missing, which the publish guard prints in the PR or comment (the `tools` allowlist still keeps a missing tool
  uncallable). Give it a path the agent can't write (the frozen $CHECKS): the agent step
  starts with the workspace's services.json, which the agent may have changed by the time the run is judged.
- Every slot is masked in every run, configured or not, so a secret set for a service another stage
  uses never reaches sandboxed Bash in plain text (the env scrub only strips credential-shaped names).
- A service is wired only for the stages it lists. An entry with an execution stage must be an mcp service
  with a tools list (CD 2026-11-05; planning-only before, CD 2026-10-10) and takes an execution slot, so a
  planning slot never reaches a strict-tier job. Its stages may include planning ones too (CD 2026-12-19): one
  entry and one secret serve a service both tiers use, since an mcp credential sits in the server's header,
  out of every stage's sandbox, and a stage's tools are its list either way.
- A name is unique within each tier it serves, so the same server can instead have a planning entry and an
  execution entry under one name, each with its own slot, url and tools (CD 2026-12-18), when the tiers need
  different keys or tools: the project's agents are granted a server's tools by name (mcp__<name>__*), whichever
  stage runs them. A stage gets only the entries that list it.
- Masking limits where a credential goes, not what it can do: every entry declares read_only. true is CD's
  attestation that the credential itself is read-only at its source (the key can't write on the server,
  a database login has only SELECT; a service's own read-only mode or a tools list isn't enough, D2 rule
  9). false says it can write, which CD accepts per project (D2 rule 8, 2026-12-18): only an mcp entry
  with a tools list may say it, so the list bounds what the agent can do with the key. A response that
  echoes request headers back would show the agent the real value, so never point a real credential at one.
- An entry may carry a caveat: one line of at most 700 characters the agent reads with the service in its context
  (how old a copy's data is, say), written as the project gave it.
- An mcp entry may say it is the project's knowledge layer (`knowledge: true`, CD 2026-12-20): an adapter that keeps
  the knowledge in a memory store, in place of ops/sdlc/knowledge/. At most one entry a stage says so. The expected
  list carries the flag, and the knowledge record (knowledge_record.py) counts each agent's calls to that entry's
  listed tools beside the files it opened.
- The project's own .claude/settings.json (the agent steps load it, --setting-sources user,project) may
  not allow a stage's mcp server more than its entry's tools list: main() refuses the stage when its
  permissions.allow names the whole server or a tool the list leaves out.
"""

import fnmatch

import json
import pathlib
import re
import sys

SLOTS = [f"FACTORY_SVC_{n}" for n in range(1, 5)]
EXEC_SLOTS = [f"FACTORY_EXEC_SVC_{n}" for n in range(1, 5)]
STAGES = {"plan", "spec"}
EXEC_STAGES = {"implement", "execute", "revise"}
NAME = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
TOOL = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
HOST = re.compile(r"^(\*\.)?([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


class Invalid(Exception):
    pass


def load(path):
    """services.json, validated. Raises Invalid with the reason."""
    try:
        data = json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError) as e:
        raise Invalid(f"can't read {path}: {e}")
    services = data.get("services") if isinstance(data, dict) else None
    if not isinstance(services, list) or set(data) != {"services"}:
        raise Invalid('services.json must be {"services": [...]}')
    names, slots = set(), set()
    for s in services:
        if not isinstance(s, dict):
            raise Invalid("each service must be an object")
        name = s.get("name")
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise Invalid(f"bad service name {name!r}")
        where = f"service {name}"
        allowed = {"name", "stages", "slot", "attach", "read_only", "domains", "auth", "caveat"} \
            if s.get("attach") == "env" \
            else {"name", "stages", "slot", "attach", "read_only", "url", "prefix", "tools", "required", "caveat",
                  "knowledge"}
        if "required" in s and s.get("attach") != "mcp":
            raise Invalid(f"{where}: required applies only to an attach mcp service (an env service has no startup "
                          f"check to require)")
        if "knowledge" in s and s.get("attach") != "mcp":
            raise Invalid(f"{where}: knowledge applies only to an attach mcp service (the knowledge record counts an "
                          f"mcp server's tool calls)")
        if set(s) - allowed:
            raise Invalid(f"{where}: unknown fields {sorted(set(s) - allowed)}")
        caveat = s.get("caveat", "")
        if not isinstance(caveat, str) or len(caveat) > 700 or not caveat.isprintable():
            raise Invalid(f"{where}: caveat must be one printable line of at most 700 characters")
        stages = s.get("stages")
        if not isinstance(stages, list) or not stages or not all(isinstance(x, str) for x in stages) \
                or not set(stages) <= STAGES | EXEC_STAGES:
            raise Invalid(f"{where}: stages must be a non-empty list of {sorted(STAGES)} (planning) and "
                          f"{sorted(EXEC_STAGES)} (execution) stages")
        # Any execution stage makes it an execution entry: an mcp service with a tools list, in an execution slot.
        execution = bool(set(stages) & EXEC_STAGES)
        tiers = [t for t, ts in (("planning", STAGES), ("execution", EXEC_STAGES)) if set(stages) & ts]
        for tier in tiers:
            if (tier, name) in names:
                raise Invalid(f"duplicate service name {name!r} in the {tier} tier (a name may have one entry per "
                              f"tier, and an entry for both tiers is that name's only one)")
            names.add((tier, name))
        tier_slots = EXEC_SLOTS if execution else SLOTS
        slot = s.get("slot")
        if slot not in tier_slots or slot in slots:
            raise Invalid(f"{where}: slot must be one of {tier_slots}, each used once"
                          f"{' (an entry with an execution stage takes an execution slot)' if execution else ''}")
        slots.add(slot)
        if not isinstance(s.get("read_only"), bool):
            raise Invalid(f"{where}: read_only must be true (the credential is read-only at its source) or false (it "
                          f"can write; masking limits where it goes, not what it can do)")
        if s["read_only"] is False and (s.get("attach") != "mcp" or "tools" not in s):
            raise Invalid(f"{where}: a credential that can write (read_only false) serves only an attach mcp service "
                          f"with a tools list, which bounds what the agent can do with it (D2 rule 8)")
        if execution and s.get("attach") != "mcp":
            raise Invalid(f"{where}: an execution stage's service must be attach mcp (Bash runs agent-written code)")
        if "tools" in s or execution:
            tools = s.get("tools")
            if not isinstance(tools, list) or not tools or not all(isinstance(t, str) and TOOL.fullmatch(t) for t in tools) \
                    or len(set(tools)) != len(tools):
                raise Invalid(f"{where}: tools must be a non-empty list of distinct tool names"
                              f"{' (required for an execution stage)' if execution else ''}")
        if s.get("attach") == "env":
            domains = s.get("domains")
            if not isinstance(domains, list) or not domains or not all(isinstance(d, str) and HOST.fullmatch(d) for d in domains):
                raise Invalid(f"{where}: domains must be host names (a leading *. is allowed; no bare *)")
            if not isinstance(s.get("auth", ""), str) or len(s.get("auth", "")) > 200:
                raise Invalid(f"{where}: auth must be a short description of how to send the credential")
        elif s.get("attach") == "mcp":
            url = s.get("url")
            if not isinstance(url, str) or not re.fullmatch(r"^https://[a-z0-9.-]+(:[0-9]+)?(/[\w./-]*)?$", url):
                raise Invalid(f"{where}: url must be an https URL")
            # A scheme word, hyphens inside it allowed (Sentry takes its API tokens as "Sentry-Bearer <token>"),
            # then one optional space; fullmatch, so a trailing line break can't add a header line.
            if not isinstance(s.get("prefix", ""), str) \
                    or not re.fullmatch(r"(?:[A-Za-z](?:[A-Za-z-]{0,18}[A-Za-z])? ?)?", s.get("prefix", "")):
                raise Invalid(f"{where}: prefix must be a short scheme such as 'Bearer ' or 'Sentry-Bearer '")
            if "required" in s and not isinstance(s["required"], bool):
                raise Invalid(f"{where}: required must be true or false")
            if "knowledge" in s and not isinstance(s["knowledge"], bool):
                raise Invalid(f"{where}: knowledge must be true or false")
            if s.get("knowledge") and "tools" not in s:
                raise Invalid(f"{where}: a knowledge service needs a tools list: the knowledge record counts the calls "
                              f"to the tools it lists")
        else:
            raise Invalid(f"{where}: attach must be env or mcp")
    for stage in sorted(STAGES | EXEC_STAGES):
        flagged = [s["name"] for s in services if s.get("knowledge") is True and stage in s["stages"]]
        if len(flagged) > 1:
            raise Invalid(f"the {stage} stage has more than one knowledge service ({', '.join(flagged)}): at most one "
                          f"entry a stage may say knowledge true")
    return services


def for_stage(services, stage):
    return [s for s in services if stage in s["stages"]]


def mcp_services(services, stage):
    """The stage's MCP services: what is wired into its config, its permissions and its expected list."""
    return [s for s in for_stage(services, stage) if s["attach"] == "mcp"]


def tool_names(s):
    """The final names of the tools an entry lists, as the runtime shows and permits them. mcp_check.py compares
    these verbatim."""
    return [f"mcp__{s['name']}__{t}" for t in s.get("tools", [])]


def mcp_tools(services, stage):
    """The MCP tools the stage's agent may call: each entry's tools, or its whole server when it lists none."""
    names = []
    for s in mcp_services(services, stage):
        names += tool_names(s) or [f"mcp__{s['name']}"]
    return names


def widening(project, services, stage):
    """The rules in the project's own settings (.claude/settings.json, which the agent steps load) that would let the
    stage's agent call more of an mcp server than its entry's tools list: the whole server, a wildcard, or a tool the
    list leaves out. An entry with no list (planning only) allows its whole server anyway."""
    permissions = project.get("permissions") if isinstance(project, dict) else None
    allow = permissions.get("allow") if isinstance(permissions, dict) else None
    rules = [r for r in allow if isinstance(r, str)] if isinstance(allow, list) else []
    wide = []
    for s in mcp_services(services, stage):
        if "tools" not in s:
            continue
        server, listed = f"mcp__{s['name']}", set(tool_names(s))
        # "-" can't start a listed tool's name (TOOL), so a rule that matches it would match an unlisted tool too.
        wide += [r for r in rules if r not in wide and (fnmatch.fnmatchcase(server, r) or fnmatch.fnmatchcase(
            f"{server}__-", r) or (r.startswith(f"{server}__") and r not in listed))]
    return wide


def settings(base, services, stage):
    """The stage's sandbox settings: the base, every slot masked, env services' domains allowed and
    injected, and the stage's MCP tools allowed."""
    out = json.loads(json.dumps(base))
    sandbox = out.setdefault("sandbox", {})
    network = sandbox.setdefault("network", {})
    creds = sandbox.setdefault("credentials", {})
    every = SLOTS + EXEC_SLOTS
    env_vars = [v for v in creds.get("envVars", []) if v.get("name") not in every]
    wired = {s["slot"]: s for s in for_stage(services, stage) if s["attach"] == "env"}
    for slot in every:
        hosts = wired[slot]["domains"] if slot in wired else []
        env_vars.append({"name": slot, "mode": "mask", "injectHosts": hosts})
    creds["envVars"] = env_vars
    if wired:
        allowed = list(network.get("allowedDomains", []))
        for s in wired.values():
            allowed += [d for d in s["domains"] if d not in allowed]
        network["allowedDomains"] = allowed
        network.setdefault("tlsTerminate", {})
    tools = mcp_tools(services, stage)
    if tools:
        allow = out.setdefault("permissions", {}).setdefault("allow", [])
        allow += [t for t in tools if t not in allow]
    return out


def context(services, stage):
    """What the agent may know: names, how to call them, which variable to use. No values."""
    entries = []
    for s in for_stage(services, stage):
        if s["attach"] == "env":
            entries.append({"name": s["name"], "variable": s["slot"], "domains": s["domains"],
                            "how": s.get("auth", "") or f"send ${s['slot']} as the service's credential",
                            "note": "the variable holds a placeholder; the proxy swaps in the real value "
                                    "only on requests to these domains"})
        else:
            note = ("use its MCP tools (the listed ones, or all of the server's when none are listed); "
                    "its credential never reaches the sandbox")
            required = s.get("required", True)
            if not required:
                note += ("; this service is optional: if its tools aren't available to you, say so in your result "
                         "and never imply you checked it")
            entries.append({"name": s["name"], "mcp_server": s["name"], "tools": s.get("tools", []),
                            "required": required, "note": note})
        if s.get("caveat"):
            entries[-1]["caveat"] = s["caveat"]
    return {"services": entries}


def mcp_servers(services, stage):
    return {s["name"]: {"type": "http", "url": s["url"],
                        "headers": {"Authorization": f"{s.get('prefix', '')}${{{s['slot']}}}"}}
            for s in mcp_services(services, stage)}


def expected(services, stage):
    """The MCP servers the stage's run must have connected, and the tools each must offer (mcp_check.py); the
    knowledge service, when one is, says so (knowledge_record.py)."""
    return {"stage": stage, "services": [{"name": s["name"], "tools": tool_names(s), "required": s.get("required", True),
                                          **({"knowledge": True} if s.get("knowledge") is True else {})}
                                         for s in mcp_services(services, stage)]}


def main():
    path, stage, base_path, out_path, context_path, mcp_path = sys.argv[1:7]
    expected_path = sys.argv[7] if len(sys.argv) > 7 else None
    try:
        services = load(path)
        project_path = pathlib.Path(".claude/settings.json")
        project = json.loads(project_path.read_text()) if project_path.is_file() else {}
        wide = widening(project, services, stage)
        if wide:
            raise Invalid(f".claude/settings.json's permissions.allow lets the {stage} agent call more than its "
                          f"services' tools lists: {wide}. Name only listed tools there, or list them in services.json")
        base = json.loads(pathlib.Path(base_path).read_text())
        pathlib.Path(out_path).write_text(json.dumps(settings(base, services, stage), indent=2) + "\n")
        pathlib.Path(context_path).write_text(json.dumps(context(services, stage), indent=2) + "\n")
        mcp = json.loads(pathlib.Path(mcp_path).read_text())
        extra = mcp_servers(services, stage)
        clash = set(extra) & set(mcp.get("mcpServers", {}))
        if clash:
            raise Invalid(f"service names clash with existing MCP servers: {sorted(clash)}")
        mcp.setdefault("mcpServers", {}).update(extra)
        pathlib.Path(mcp_path).write_text(json.dumps(mcp) + "\n")
        if expected_path:
            pathlib.Path(expected_path).write_text(json.dumps(expected(services, stage)) + "\n")
    except (Invalid, OSError, ValueError) as e:
        print(f"::error::services: {e}")
        return 1
    wired = [s["name"] for s in for_stage(services, stage)]
    print(f"services for {stage}: {', '.join(wired) or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
