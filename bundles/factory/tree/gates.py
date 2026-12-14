"""Production gates (cc-sdlc design rule D4): a plan's gates, checked against the operations catalog,
turned into gate requests CD approves, and the results the production broker returns.

Pure functions over text and JSON, plus a CLI the workflows call. The broker on the production host
(production/factory_op.py) runs its installed copy of this module, so the workflows and the host build
the same request and the same digest.

  plan          ops/sdlc/process/production-gates.md: `### Gate G<n>: title` sections, each with an
                optional ```gate-ops block of catalog operations.
  catalog       production/ops.json.
  request       what CD approves: the gate's steps with values filled in, bound by a digest. The gate run
                (factory-gate.yml) builds it once, shows it in its summary, and hands its identity to the
                broker; CD approves the run in environment factory-production.
  receipt       what the broker did, which its ledger on the host keeps.
  PR comments   display records by the App, each led by one marker line:
                  <!-- factory-gate-tracker: {...} -->  the plan and the gate execution stopped at
                  <!-- factory-gate-request: {...} -->  a request's gate, attempt, kind and digest, and its run
                  <!-- factory-gate-result: {...} -->   the broker's receipt (or a CD gate's approval)
                Only the App's own comments are read. Nothing here authorizes anything: the broker
                re-derives every request, takes earlier gates' results from its own ledger, and checks
                CD's approval with GitHub's deployment records.
"""

import argparse
import hashlib
import json
import pathlib
import re
import sys

# python3 -I leaves this directory off the path: implement_guard lives beside this file.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

GATE_HEAD = re.compile(r"^###\s+Gate\s+(G[1-9][0-9]?)\s*:\s*(.+?)\s*$")
ITEM_HEAD = re.compile(r"^###\s+(Phase|Step)\s+([0-9]+)\b")
SECTION_END = re.compile(r"^#{1,3}\s")
FENCE_OPEN = re.compile(r"^```gate-ops\s*$")
FENCE_CLOSE = re.compile(r"^```\s*$")
STEP_ID = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
FIELD = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
PLACEHOLDER = re.compile(r"^\$\{([^{}]+)\}$")
GATE_REF = re.compile(r"^(G[1-9][0-9]?)\.([a-z][a-z0-9-]{0,31})\.([a-z][a-z0-9_]{0,31})$")
STEP_REF = re.compile(r"^steps\.([a-z][a-z0-9-]{0,31})\.([a-z][a-z0-9_]{0,31})$")
SHA = re.compile(r"^[0-9a-f]{40}$")
DIGEST = re.compile(r"^[0-9a-f]{64}$")
GATE_ID = re.compile(r"^G[1-9][0-9]?$")
PLAN_PATH = re.compile(r"^docs/current_work/(sdlc-lite|planning)/d[0-9]+[a-z]?_[a-z0-9_]+_plan\.md$")
KINDS = ("read", "change")
MAX_STEPS = 12
# A gate's run is one job, factory-gate.yml's `execute`, with timeout-minutes 300 (a test ties the two). The broker's
# own time and every step it may run sit inside it, so a gate whose worst case doesn't fit is refused in the plan
# (budget_errors), not killed by the job's limit partway through, which leaves what it changed unknown.
GATE_JOB_S = 300 * 60
MARKER = re.compile(r"\A<!-- (factory-gate-(?:tracker|request|result)): (\{.*?\}) -->\n", re.S)
TRACKER, REQUEST, RESULT = "factory-gate-tracker", "factory-gate-request", "factory-gate-result"
# A request's kind: the broker runs its block (ops), CD runs the runbook (cd), or CD merged its release PR (release).
REQUEST_KINDS = ("ops", "cd", "release")
# A release gate (D4 rule 13, a project whose production follows a release branch): a gate section's
# `**Release:**` line, saying what production needs from the work so far. Its commit is pinned on a branch of
# its own, `factory/release/<pr>-<gate>-<first 12 of the commit>`, which a ruleset keeps from moving.
GATE_RELEASE = re.compile(r"^\*\*Release:\*\*\s*(\S.*?)\s*$")
BRANCH = re.compile(r"^[A-Za-z0-9._/-]{1,100}$")
PIN = re.compile(r"^factory/release/([0-9]+)-(G[1-9][0-9]?)-([0-9a-f]{12})$")
# A broker receipt's status. Only done lets execution continue. refused: nothing ran. timed-out: a step ran past its
# catalog timeout_s and was stopped, so what it changed is unknown.
RECEIPT_STATUSES = ("done", "failed", "rolled-back", "refused", "timed-out")
# A result the report job posts without a receipt: CD rejected the run, or the runner returned nothing.
UNSIGNED_STATUSES = ("rejected", "error")
# Unsigned results a PR may show: those, and a refusal the broker made before it read the request.
UNSIGNED_RESULTS = UNSIGNED_STATUSES + ("refused",)
DIGEST_FIELDS = ("repo", "issue", "pr", "gate", "attempt", "plan", "plan_blob", "head", "kind", "steps",
                 "rollback", "ops_digest")


class Invalid(ValueError):
    """A plan, catalog, request, receipt or marker that breaks the rules."""


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


# ---------------------------------------------------------------- the catalog and its digest

def load_catalog(text):
    """The operations catalog, checked: every operation has a kind, a summary, anchored parameter and
    output patterns that compile, a timeout, and `requires` naming other operations."""
    try:
        cat = json.loads(text)
    except json.JSONDecodeError as e:
        raise Invalid(f"catalog isn't JSON: {e}") from e
    if not isinstance(cat, dict) or not isinstance(cat.get("operations"), dict):
        raise Invalid("catalog needs an operations object")
    ops = cat["operations"]
    for name, op in ops.items():
        if not STEP_ID.fullmatch(name) or not isinstance(op, dict):
            raise Invalid(f"catalog: bad operation {name!r}")
        if op.get("kind") not in KINDS or not isinstance(op.get("summary"), str) or not op["summary"].strip():
            raise Invalid(f"catalog: {name} needs kind (read or change) and a summary")
        if not isinstance(op.get("timeout_s"), int) or not 1 <= op["timeout_s"] <= 3600:
            raise Invalid(f"catalog: {name} needs timeout_s between 1 and 3600")
        for key in ("params", "outputs"):
            fields = op.get(key, {})
            if not isinstance(fields, dict):
                raise Invalid(f"catalog: {name}.{key} must be an object")
            for field, pattern in fields.items():
                if not FIELD.fullmatch(field) or not isinstance(pattern, str) or not pattern.startswith("^") or not pattern.endswith("$"):
                    raise Invalid(f"catalog: {name}.{key}.{field} needs an anchored pattern")
                try:
                    re.compile(pattern)
                except re.error as e:
                    raise Invalid(f"catalog: {name}.{key}.{field}: {e}") from e
        requires = op.get("requires", [])
        if not isinstance(requires, list) or any(r not in ops for r in requires):
            raise Invalid(f"catalog: {name}.requires must name operations in the catalog")
        if not isinstance(op.get("rollback_only", False), bool):
            raise Invalid(f"catalog: {name}.rollback_only must be true or false")
    # The broker's own word that it runs release gates' gate runs (kind release, D4 rule 13). Without it a release
    # gate would pin, open its release PR and deploy on CD's merge, and only then find the broker refusing its run.
    if not isinstance(cat.get("release_gates", False), bool):
        raise Invalid("catalog: release_gates must be true or false")
    # The broker's own word that it runs rollback steps (D4 rule 11). A checks-only broker says false: its gates'
    # failures are CD's to undo, so a plan may give no rollback, and CD is never told one will run.
    if not isinstance(cat.get("rollbacks", True), bool):
        raise Invalid("catalog: rollbacks must be true or false")
    # The broker's own word on its time, for the plan's budget check (budget_errors): gate_overhead_s, the worst case
    # of what it does around a gate's steps (its lock wait, fetches, state captures, the checks before a release
    # gate); step_margin_s, what stopping a step past its timeout takes; release_wait, the read operation it runs
    # itself before a release gate's steps unless the block starts with it. Each is optional and 0 or none without.
    for key, top in (("gate_overhead_s", GATE_JOB_S), ("step_margin_s", 3600)):
        value = cat.get(key, 0)
        if type(value) is not int or not 0 <= value <= top:
            raise Invalid(f"catalog: {key} must be a whole number of seconds from 0 to {top}")
    wait = cat.get("release_wait")
    if wait is not None and (not isinstance(wait, str) or ops.get(wait, {}).get("kind") != "read"
                             or ops[wait].get("rollback_only")):
        raise Invalid("catalog: release_wait must name a read operation in the catalog")
    return cat


def takes_release_gates(catalog):
    """Whether the project's broker runs release gates' gate runs (its catalog's `release_gates`)."""
    return catalog.get("release_gates") is True


def takes_rollbacks(catalog):
    """Whether the project's broker runs rollback steps (its catalog's `rollbacks`, true unless it says false)."""
    return catalog.get("rollbacks", True) is not False


RELEASE_GATES_REFUSED = ("a release gate, but the production broker doesn't take release gates (production/ops.json's "
                         "release_gates isn't true): merging its release PR would deploy, then the broker would refuse "
                         "its gate run")


def ops_digest(files):
    """sha256 over the operation package: {canonical name: bytes}. The names are the installed layout
    (gates.py, factory_op.py, ops.json, ops/<name>.sh, and each of BROKER_MODULES present, with
    config.json beside them), so main's copy and the host's installed copy hash the same when they match."""
    h = hashlib.sha256()
    for name in sorted(files):
        h.update(name.encode() + b"\0" + hashlib.sha256(files[name]).hexdigest().encode() + b"\n")
    return h.hexdigest()


# A broker's own modules beside factory_op.py, hashed by exact name when present: the factory-broker bundle's host
# module, which runs inside the broker's sandboxed steps. Named, never globbed, so a stray file can't enter the digest.
# A broker with one (the bundle's) also reads its config.json from beside it, and that file sets what root checks (the
# App's id, the release branch and its start, the environment, the host block): it is in the digest too.
# A broker without one (a project's own) hashes what it always has.
BROKER_MODULES = ("factory_op_host.py",)
BROKER_CONFIG = "config.json"


def repo_ops_files(factory_dir):
    """The operation package as it is in the repository (.github/factory)."""
    d = pathlib.Path(factory_dir)
    files = {"gates.py": (d / "gates.py").read_bytes(),
             "factory_op.py": (d / "production" / "factory_op.py").read_bytes(),
             "ops.json": (d / "production" / "ops.json").read_bytes()}
    modules = [name for name in BROKER_MODULES if (d / "production" / name).is_file()]
    for name in modules:
        files[name] = (d / "production" / name).read_bytes()
    if modules:
        files[BROKER_CONFIG] = (d / "production" / BROKER_CONFIG).read_bytes()
    for script in sorted((d / "production" / "ops").glob("*.sh")):
        files[f"ops/{script.name}"] = script.read_bytes()
    return files


def installed_ops_files(lib_dir):
    """The operation package as setup installs it on the host (/usr/local/lib/factory-prod)."""
    d = pathlib.Path(lib_dir)
    files = {n: (d / n).read_bytes() for n in ("gates.py", "factory_op.py", "ops.json")}
    modules = [name for name in BROKER_MODULES if (d / name).is_file()]
    for name in modules:
        files[name] = (d / name).read_bytes()
    if modules:
        files[BROKER_CONFIG] = (d / BROKER_CONFIG).read_bytes()
    for script in sorted((d / "ops").glob("*.sh")):
        files[f"ops/{script.name}"] = script.read_bytes()
    return files


# ---------------------------------------------------------------- the plan's gates

def parse_gates(plan):
    """The plan's gates, in order: [{id, title, block (dict or None), release (str or None), line}]. Also
    checks the shape the factory relies on: G1, G2, ... in order; at most one gate-ops block and one
    Release line per gate; a phase (or step) before the first gate and after the last. Raises Invalid."""
    lines = plan.splitlines()
    gates, items, current, fence = [], [], None, None
    for n, line in enumerate(lines, 1):
        if fence is not None:
            if FENCE_CLOSE.match(line):
                body = "\n".join(lines[fence:n - 1])
                if current is None:
                    raise Invalid(f"line {fence}: a gate-ops block outside a gate section")
                if current["block"] is not None:
                    raise Invalid(f"{current['id']}: more than one gate-ops block")
                try:
                    current["block"] = json.loads(body)
                except json.JSONDecodeError as e:
                    raise Invalid(f"{current['id']}: the gate-ops block isn't JSON: {e}") from e
                fence = None
            continue
        if FENCE_OPEN.match(line):
            fence = n
            continue
        m = GATE_HEAD.match(line)
        if m:
            current = {"id": m.group(1), "title": m.group(2), "block": None, "release": None, "line": n}
            gates.append(current)
            items.append(("gate", m.group(1)))
            continue
        m = ITEM_HEAD.match(line)
        if m:
            items.append(("phase", m.group(2)))
        if SECTION_END.match(line):
            current = None
        elif current is not None and (m := GATE_RELEASE.match(line)):
            if current["release"] is not None:
                raise Invalid(f"{current['id']}: more than one Release line")
            current["release"] = m.group(1)
    if fence is not None:
        raise Invalid(f"line {fence}: an unclosed gate-ops block")
    for i, g in enumerate(gates, 1):
        if g["id"] != f"G{i}":
            raise Invalid(f"gates must be numbered G1, G2, ... in order; found {g['id']} as gate {i}")
    if gates:
        if items[0][0] != "phase":
            raise Invalid("the factory needs a phase before the first gate (it has no PR to post the gate on)")
        if items[-1][0] != "phase":
            raise Invalid("the plan's last item must be a phase (it writes the records)")
    return gates


RELEASE_HEAD = re.compile(r"^###\s+Release\s*$")
RELEASE_WHY = re.compile(r"^\*\*Why:\*\*\s*(\S.*?)\s*$")


def parse_release(plan):
    """A plan's release declaration, for a project whose production follows a release branch (D4 rule 13,
    factory.json's release.branch): a `### Release` section whose `**Why:**` line says what production needs
    from this deliverable. When CD merges the plan's execution PR, the factory opens a release PR into the
    branch. Returns the reason, or None without the section. Raises Invalid for a section with no reason, or
    more than one."""
    found, why, section = 0, None, False
    for line in plan.splitlines():
        if RELEASE_HEAD.match(line):
            found += 1
            section = True
            continue
        if section and SECTION_END.match(line):
            section = False
        if section and why is None and (m := RELEASE_WHY.match(line)):
            why = m.group(1)
    if found > 1:
        raise Invalid("the plan has more than one Release section")
    if found and why is None:
        raise Invalid("the plan's Release section needs a **Why:** line (what production needs from it)")
    return why


def gate(plan, gate_id):
    for g in parse_gates(plan):
        if g["id"] == gate_id:
            return g
    raise Invalid(f"the plan has no gate {gate_id}")


def _value_errors(where, value, pattern, outputs_of, step_ids, in_rollback):
    """Errors for one parameter value: a literal matching its pattern, or exactly one placeholder."""
    if not isinstance(value, str):
        return [f"{where}: values are strings"]
    m = PLACEHOLDER.fullmatch(value)
    if not m:
        if "${" in value:
            return [f"{where}: a placeholder must be the whole value"]
        return [] if re.fullmatch(pattern, value) else [f"{where}: {value!r} doesn't match {pattern}"]
    ref = m.group(1)
    if ref == "head":
        return []
    g = GATE_REF.fullmatch(ref)
    if g:
        gate_id, step, field = g.groups()
        known = outputs_of.get(gate_id)
        if known is None:
            return [f"{where}: ${{{ref}}} names a gate that doesn't come earlier"]
        if field not in known.get(step, ()):
            return [f"{where}: ${{{ref}}}: {gate_id} has no step {step} with output {field}"]
        return []
    s = STEP_REF.fullmatch(ref)
    if s:
        if not in_rollback:
            return [f"{where}: ${{steps...}} is for rollback steps only"]
        step, field = s.groups()
        if field not in step_ids.get(step, ()):
            return [f"{where}: ${{{ref}}}: no step {step} with output {field} in this gate"]
        return []
    return [f"{where}: unknown placeholder ${{{ref}}}"]


def check_block(gate_id, block, catalog, outputs_of):
    """Errors in one gate's gate-ops block. outputs_of: {earlier gate ID: {step id: [output fields]}}."""
    ops = catalog["operations"]
    if not isinstance(block, dict) or set(block) - {"steps", "rollback"} or not isinstance(block.get("steps"), list):
        return [f"{gate_id}: the block is {{\"steps\": [...], \"rollback\": [...]}}"]
    errors, step_ids, seen_ops = [], {}, []
    if block.get("rollback") and not takes_rollbacks(catalog):
        errors.append(f"{gate_id}.rollback: this project's broker runs no rollback steps (production/ops.json's "
                      f"rollbacks is false), so a failed gate is CD's to undo: drop the rollback")
    for key in ("steps", "rollback"):
        items = block.get(key, [])
        if not isinstance(items, list) or (key == "steps" and not items) or len(items) > MAX_STEPS:
            errors.append(f"{gate_id}.{key}: 1 to {MAX_STEPS} steps" if key == "steps" else f"{gate_id}.rollback: at most {MAX_STEPS} steps")
            continue
        for i, step in enumerate(items, 1):
            where = f"{gate_id}.{key}[{i}]"
            if not isinstance(step, dict) or set(step) - {"id", "op", "with"}:
                errors.append(f"{where}: a step is {{\"id\", \"op\", \"with\"}}")
                continue
            name = step.get("op")
            op = ops.get(name)
            if op is None:
                errors.append(f"{where}: {name!r} isn't in the operations catalog")
                continue
            if op.get("rollback_only") and key == "steps":
                errors.append(f"{where}: {name} may only run as a rollback step")
            sid = step.get("id", name)
            if not isinstance(sid, str) or not STEP_ID.fullmatch(sid):
                errors.append(f"{where}: bad step id {sid!r}")
            elif key == "steps":
                if sid in step_ids:
                    errors.append(f"{where}: step id {sid} is used twice; give the step an id")
                step_ids[sid] = list(op.get("outputs", {}))
            for req in op.get("requires", []):
                if key == "steps" and req not in seen_ops:
                    errors.append(f"{where}: {name} needs a {req} step earlier in the same gate")
            if key == "steps":
                seen_ops.append(name)
            params, given = op.get("params", {}), step.get("with", {})
            if not isinstance(given, dict) or set(given) != set(params):
                errors.append(f"{where}: {name} takes exactly {sorted(params) or 'no parameters'}")
                continue
            for field, pattern in params.items():
                errors += _value_errors(f"{where}.{field}", given[field], pattern, outputs_of, step_ids, key == "rollback")
            if key == "rollback" and not any(STEP_REF.fullmatch((PLACEHOLDER.fullmatch(v) or [None, ""])[1] or "")
                                             for v in given.values() if isinstance(v, str)):
                # A rollback step runs only when the step it undoes was reached: it must name that
                # step's output, which exists only once the step got that far.
                errors.append(f"{where}: a rollback step must use an output of the step it undoes (${{steps.<id>.<field>}})")
    return errors


def budget_errors(g, catalog):
    """A gate whose worst case could outrun its run's job (GATE_JOB_S): the broker's own time (the catalog's
    gate_overhead_s), then every step it may run to its timeout and stop (timeout_s plus step_margin_s each): a release
    gate's wait (release_wait) when the block doesn't start with it, the steps, and the rollback, which runs after a
    failed step. A CD gate runs nothing, so it has none. Call it only on a gate whose block check_block passed."""
    ops = catalog["operations"]
    steps = [s["op"] for s in (g["block"] or {}).get("steps", [])]
    rollback = [s["op"] for s in (g["block"] or {}).get("rollback", [])]
    wait = catalog.get("release_wait")
    if g["release"] and wait and (not steps or steps[0] != wait):
        steps.insert(0, wait)
    if not steps and not rollback:
        return []
    overhead, margin = catalog.get("gate_overhead_s", 0), catalog.get("step_margin_s", 0)
    worst = overhead + sum(ops[name]["timeout_s"] + margin for name in steps + rollback)
    if worst <= GATE_JOB_S:
        return []
    return [f"{g['id']}: its steps could take {worst} s with the broker's own {overhead} s and the rollback, more than "
            f"the gate run's {GATE_JOB_S} s (factory-gate.yml's execute job): use fewer or shorter steps, or split the gate"]


def check_plan(plan, catalog):
    """Every error in the plan's gates against the catalog (check_gates, after parsing them)."""
    try:
        gates = parse_gates(plan)
    except Invalid as e:
        return [str(e)]
    return check_gates(gates, catalog)


def check_gates(gates, catalog):
    """Every error in a plan's parsed gates (parse_gates) against the catalog. A gate without a block is a CD gate,
    or, with a Release line, a release gate whose broker runs only its own wait."""
    errors, outputs_of = [], {}
    for g in gates:
        # Before the block is looked at: a release gate needs a broker that takes it, with or without a block.
        if g["release"] and not takes_release_gates(catalog):
            errors.append(f"{g['id']}: {RELEASE_GATES_REFUSED}")
        if g["block"] is None:
            outputs_of[g["id"]] = {}
            errors += budget_errors(g, catalog)
            continue
        block_errors = check_block(g["id"], g["block"], catalog, outputs_of)
        errors += block_errors
        if not block_errors:
            errors += budget_errors(g, catalog)
        if g["release"] and isinstance(g["block"], dict):
            # The release PR's merge is the deploy: the broker only checks production after it, and can't
            # deploy, so it can't roll a release back either (D4 rule 13).
            if g["block"].get("rollback"):
                errors.append(f"{g['id']}: a release gate has no rollback (its release is live from the merge; "
                              "rolling back is CD's, through the host)")
            for i, step in enumerate(g["block"].get("steps") or [], 1):
                op = catalog["operations"].get(step.get("op")) if isinstance(step, dict) else None
                if op and op.get("kind") != "read":
                    errors.append(f"{g['id']}.steps[{i}]: a release gate runs only read operations "
                                  f"({step['op']} is {op.get('kind')})")
        steps = g["block"].get("steps") if isinstance(g["block"], dict) else None
        outputs_of[g["id"]] = {
            s.get("id", s.get("op")): list(catalog["operations"].get(s.get("op"), {}).get("outputs", {}))
            for s in (steps or []) if isinstance(s, dict)
        }
    return errors


# ---------------------------------------------------------------- requests

def resolve(block, catalog, head, gate_outputs):
    """The block's steps and rollback with ${head} and ${G<n>.<step>.<field>} filled in.
    gate_outputs: {gate ID: {step id: {field: value}}} from earlier gates' results. ${steps...} stays
    for the broker to fill at run time. Every filled value must match its pattern."""
    if not SHA.fullmatch(head or ""):
        raise Invalid(f"head isn't a commit SHA: {head!r}")
    ops = catalog["operations"]

    def fill(step, in_rollback):
        op = ops[step["op"]]
        out = {"id": step.get("id", step["op"]), "op": step["op"], "with": {}}
        for field, value in step.get("with", {}).items():
            m = PLACEHOLDER.fullmatch(value)
            ref = m.group(1) if m else None
            if ref == "head":
                value = head
            elif ref and GATE_REF.fullmatch(ref):
                gate_id, sid, f = GATE_REF.fullmatch(ref).groups()
                try:
                    value = gate_outputs[gate_id][sid][f]
                except KeyError:
                    raise Invalid(f"{step['op']}.{field}: no result for ${{{ref}}}") from None
            elif ref and STEP_REF.fullmatch(ref) and in_rollback:
                out["with"][field] = value
                continue
            elif ref:
                raise Invalid(f"{step['op']}.{field}: unknown placeholder ${{{ref}}}")
            if not isinstance(value, str) or not re.fullmatch(op["params"][field], value):
                raise Invalid(f"{step['op']}.{field}: {value!r} doesn't match {op['params'][field]}")
            out["with"][field] = value
        return out

    return ([fill(s, False) for s in block["steps"]], [fill(s, True) for s in block.get("rollback", [])])


def digest(request):
    """sha256 over the request's binding fields: what CD approves is exactly what the broker runs. A release
    gate's also binds its release (the release PR and its merge commit); no other kind has the field, so their
    digests are what they always were."""
    fields = DIGEST_FIELDS + (("release",) if "release" in request else ())
    return hashlib.sha256(canonical({k: request[k] for k in fields}).encode()).hexdigest()


def pin_branch(pr, gate_id, head):
    """The branch a release gate's commit is pinned on: one per PR, gate and commit."""
    if not GATE_ID.fullmatch(gate_id or "") or not SHA.fullmatch(head or ""):
        raise Invalid(f"no pinned branch for {gate_id!r} at {head!r}")
    return f"factory/release/{int(pr)}-{gate_id}-{head[:12]}"


def release_binding(release_pr, *, repo, app_id, branch, pr, gate_id, head):
    """What a release gate's request binds: {branch, pr, merge}, from the release PR's record (GitHub's
    pulls API). The PR must be the App's, from the gate's pinned branch at the request's head, merged into the
    release branch. The broker checks it all again for itself, with who merged it."""
    if not BRANCH.fullmatch(branch or "") or ".." in branch:
        raise Invalid(f"not a release branch: {branch!r}")
    pin = pin_branch(pr, gate_id, head)
    h, b = release_pr.get("head") or {}, release_pr.get("base") or {}
    if h.get("ref") != pin or h.get("sha") != head or (h.get("repo") or {}).get("full_name") != repo:
        raise Invalid(f"release PR #{release_pr.get('number')} isn't from {pin} at {head[:12]}")
    if b.get("ref") != branch or (release_pr.get("user") or {}).get("id") != app_id:
        raise Invalid(f"release PR #{release_pr.get('number')} isn't the factory's into {branch}")
    merge = release_pr.get("merge_commit_sha") or ""
    if release_pr.get("merged") is not True or not SHA.fullmatch(merge):
        raise Invalid(f"release PR #{release_pr.get('number')} isn't merged")
    return {"branch": branch, "pr": int(release_pr["number"]), "merge": merge}


def build_request(*, repo, issue, pr, plan, plan_blob, plan_text, gate_id, attempt, head, catalog,
                  gate_outputs, ops_digest, release=None):
    """A gate request: the binding fields and their digest. kind is `ops` (the broker runs the block),
    `cd` (no block: CD does the runbook, then approves to continue) or `release` (a release gate: its
    release PR is merged, and the broker checks production serves it, then runs the block's read steps).
    release: a release gate's binding (release_binding), required for one and refused for any other."""
    if not PLAN_PATH.fullmatch(plan or ""):
        raise Invalid(f"not a plan path: {plan!r}")
    if not SHA.fullmatch(plan_blob or ""):
        raise Invalid(f"plan_blob isn't a SHA: {plan_blob!r}")
    if not DIGEST.fullmatch(ops_digest or ""):
        raise Invalid("ops_digest isn't a sha256")
    if not isinstance(attempt, int) or not 1 <= attempt <= 99:
        raise Invalid(f"attempt must be 1-99: {attempt!r}")
    g = gate(plan_text, gate_id)
    if g["release"]:
        if not isinstance(release, dict) or set(release) != {"branch", "pr", "merge"} \
                or not BRANCH.fullmatch(str(release["branch"])) or not isinstance(release["pr"], int) \
                or not SHA.fullmatch(str(release["merge"])):
            raise Invalid(f"{gate_id} is a release gate: its request needs its merged release PR")
        errors = check_plan(plan_text, catalog)
        if errors:
            raise Invalid("; ".join(errors))
        if not SHA.fullmatch(head or ""):
            raise Invalid(f"head isn't a commit SHA: {head!r}")
        steps, rollback = resolve(g["block"], catalog, head, gate_outputs) if g["block"] else ([], [])
        kind = "release"
    elif release is not None:
        raise Invalid(f"{gate_id} isn't a release gate")
    elif g["block"] is None:
        steps, rollback, kind = [], [], "cd"
        if not SHA.fullmatch(head or ""):
            raise Invalid(f"head isn't a commit SHA: {head!r}")
    else:
        errors = check_plan(plan_text, catalog)
        if errors:
            raise Invalid("; ".join(errors))
        steps, rollback = resolve(g["block"], catalog, head, gate_outputs)
        kind = "ops"
    request = {"v": 1, "repo": repo, "issue": int(issue), "pr": int(pr), "gate": gate_id, "attempt": attempt,
               "title": g["title"], "plan": plan, "plan_blob": plan_blob, "head": head, "kind": kind,
               "steps": steps, "rollback": rollback, "ops_digest": ops_digest}
    if kind == "release":
        request["release"] = dict(release)
    request["digest"] = digest(request)
    return request


def identity(msg):
    """{pr, gate, attempt, kind, digest}: the request a gate run's prepare job built and CD approved, as its execute
    job hands it to the broker. Raises Invalid."""
    try:
        out = {"pr": int(msg["pr"]), "gate": msg["gate"], "attempt": int(msg["attempt"]), "kind": msg["kind"],
               "digest": msg["digest"]}
    except (KeyError, TypeError, ValueError):
        raise Invalid("no request's identity") from None
    if not (isinstance(out["gate"], str) and GATE_ID.fullmatch(out["gate"]) and 1 <= out["attempt"] <= 99
            and out["kind"] in REQUEST_KINDS and isinstance(out["digest"], str) and DIGEST.fullmatch(out["digest"])):
        raise Invalid("not a request's identity")
    return out


# ---------------------------------------------------------------- receipts

def receipt_of(payload):
    """The broker's receipt in its reply or a result marker, {"receipt": {...}}. A reply from a broker installed
    before this one also carries "sig", which nothing reads. Raises Invalid."""
    receipt = payload.get("receipt") if isinstance(payload, dict) else None
    if not isinstance(receipt, dict):
        raise Invalid("no receipt")
    return receipt


def check_receipt(receipt, request, catalog):
    """A receipt that answers this request: same digest, a known status, the request's steps
    in order (a prefix, when it stopped early), and outputs the catalog allows."""
    if receipt.get("digest") != request["digest"] or receipt.get("status") not in RECEIPT_STATUSES \
            or receipt.get("pr") != request["pr"] or receipt.get("gate") != request["gate"]:
        raise Invalid("the receipt doesn't answer this request")
    ops = catalog["operations"]
    for key in ("steps", "rollback"):
        ran, asked = receipt.get(key) or [], request[key]
        if len(ran) > len(asked) or any(r.get("id") != a["id"] or r.get("op") != a["op"] for r, a in zip(ran, asked)):
            raise Invalid(f"the receipt's {key} aren't the request's")
        for r in ran:
            allowed = ops[r["op"]].get("outputs", {})
            for field, value in (r.get("outputs") or {}).items():
                if field not in allowed or not isinstance(value, str) or not re.fullmatch(allowed[field], value):
                    raise Invalid(f"the receipt's {r['op']}.{field} isn't an allowed output")
    if receipt["status"] == "done" and len(receipt.get("steps") or []) != len(request["steps"]):
        raise Invalid("a done receipt must cover every step")
    return receipt


def unbound_refusal(receipt):
    """A refusal the broker made before it could read the request (a malformed request, no usable token,
    the production lock, a run it couldn't check): bound to no digest, PR or gate."""
    return receipt.get("status") == "refused" and not receipt.get("digest") and receipt.get("pr") is None \
        and receipt.get("gate") is None and not receipt.get("steps") and not receipt.get("rollback")


def report_result(payload, request, catalog):
    """(the result to post, its status) for the broker's reply. Raises Invalid. An unbound refusal can't be this
    request's result, so it's posted as the report job's own (unsigned: not the broker's receipt), with the broker's
    reason: display only, like a rejected run, never done."""
    receipt = receipt_of(payload)
    if unbound_refusal(receipt):
        reason = receipt.get("reason") or "no reason given"
        return ({"unsigned": True, "digest": request["digest"], "status": "refused",
                 "reason": f"the production broker refused before reading the request: {reason}"},
                "refused")
    return {"receipt": receipt}, check_receipt(receipt, request, catalog)["status"]


# ---------------------------------------------------------------- PR comments

def marker(name, payload):
    text = canonical(payload)
    if "-->" in text:
        raise Invalid("a marker payload can't contain -->")
    return f"<!-- {name}: {text} -->\n"


def parse_marker(body):
    """(name, payload) of a comment's leading gate marker, or None."""
    m = MARKER.match(body or "")
    if not m:
        return None
    try:
        payload = json.loads(m.group(2))
    except json.JSONDecodeError:
        return None
    return (m.group(1), payload) if isinstance(payload, dict) else None


def app_markers(comments, app_id):
    """(name, payload) of each gate marker the App's comments lead with, oldest first. Comments by anyone but the
    App are ignored."""
    for c in sorted(comments, key=lambda c: (c["created_at"], c["id"])):
        user = c.get("user") or {}
        if user.get("type") == "Bot" and user.get("id") == app_id:
            parsed = parse_marker(c.get("body"))
            if parsed:
                yield parsed


def tracker_of(comments, app_id):
    """The PR's gate tracker (the App's first), or None."""
    return next((payload for name, payload in app_markers(comments, app_id) if name == TRACKER), None)


def pr_state(comments, app_id, pr=None):
    """What the PR's App comments say: the tracker, requests in order, and results by digest. A result counts
    only if it's the broker's receipt and names this PR; an unsigned result (the report job's own: a rejected run,
    or one that returned nothing) is display only and never counts as done."""
    state = {"tracker": None, "requests": [], "results": {}}
    for name, payload in app_markers(comments, app_id):
        if name == TRACKER and state["tracker"] is None:
            state["tracker"] = payload
        elif name == REQUEST and isinstance(payload.get("request"), dict):
            state["requests"].append(payload)
        elif name == RESULT:
            if payload.get("unsigned"):
                if payload.get("status") in UNSIGNED_RESULTS:
                    state["results"].setdefault(payload.get("digest"), payload)
                continue
            try:
                receipt = receipt_of(payload)
            except Invalid:
                continue
            if pr is not None and receipt.get("pr") != pr:
                continue
            state["results"][receipt.get("digest")] = receipt
    return state


def result_for(state, req):
    """The result answering a request: same digest and, for the broker's receipt, the same gate."""
    res = state["results"].get(req.get("digest"))
    if res and not res.get("unsigned") and res.get("gate") != req.get("gate"):
        return None
    return res


def gate_status(state, gate_id):
    """(status, latest request entry) of one gate on this PR: done, failed, rolled-back, refused, timed-out,
    rejected, error, waiting (a request without a result), or not-started."""
    latest = None
    for entry in state["requests"]:
        req = entry["request"]
        if req.get("gate") != gate_id:
            continue
        res = result_for(state, req)
        if res and res.get("status") == "done" and not res.get("unsigned"):
            return "done", entry
        latest = entry
    if latest is None:
        return "not-started", None
    res = result_for(state, latest["request"])
    return (res.get("status") if res else "waiting"), latest


def gate_outputs(state):
    """{gate ID: {step id: {field: value}}} from each gate's done result (CD gates have none)."""
    out = {}
    for entry in state["requests"]:
        req = entry["request"]
        res = result_for(state, req)
        if res and res.get("status") == "done" and not res.get("unsigned"):
            out[req["gate"]] = {s["id"]: s.get("outputs") or {} for s in res.get("steps") or []}
    return out


def next_attempt(state, gate_id):
    return 1 + max([e["request"].get("attempt", 0) for e in state["requests"] if e["request"].get("gate") == gate_id] or [0])


# ---------------------------------------------------------------- rendering (display only)

def _literal(text):
    from implement_guard import literal  # noqa: E402 (the guard's escaping for agent-written text)
    return literal(text)


def render_tracker(tracker, plan_text, state):
    lines = [marker(TRACKER, tracker).rstrip("\n"), "", "### Production gates", "",
             f"Plan: `{tracker['plan']}`. Each gate runs only after you approve its gate run in the "
             "`factory-production` environment (**Review deployments** on the run).", "",
             "| Gate | What | Kind | Status |", "|---|---|---|---|"]
    labels = {"done": "done", "waiting": "**awaiting your approval**", "not-started": "not reached",
              "failed": "failed", "rolled-back": "failed, rolled back", "refused": "refused (nothing ran)",
              "timed-out": "timed out", "rejected": "rejected"}
    for g in parse_gates(plan_text):
        status, entry = gate_status(state, g["id"])
        if status == "not-started" and tracker.get("stopped_at") == g["id"]:
            status = "requesting"
        cell = labels.get(status, status)
        if entry and entry.get("run_url"):
            cell += f" ([run]({entry['run_url']}))"
        kind = ("you merge its release PR, then the production runner checks" if g["release"]
                else "CD runs the runbook" if g["block"] is None else "production runner")
        lines.append(f"| {g['id']} | {_literal(g['title'])} | {kind} | {cell} |")
    lines += ["", "<sub>factory gates · updated by the factory</sub>"]
    return "\n".join(lines) + "\n"


def render_request(request, run_url, catalog, plan_text):
    g = gate(plan_text, request["gate"])
    # What the PR's readers use (gate_status, next_attempt, gate_outputs, the tracker's run link): the broker rebuilds
    # the request itself, and the run's summary shows it whole.
    shown = {k: request[k] for k in ("gate", "attempt", "kind", "digest")}
    lines = [marker(REQUEST, {"request": shown, "run_url": run_url}).rstrip("\n"), "",
             f"### Gate {request['gate']}: {_literal(g['title'])} (attempt {request['attempt']})", ""]
    if request["kind"] == "cd":
        lines += ["**You run this gate.** Do the runbook in the plan, post the report-back values as a comment "
                  "on this PR, then approve the run: the production runner records your approval (it runs nothing) "
                  "and execution continues.", ""]
    elif request["kind"] == "release":
        rel = request["release"]
        lines += [f"**Released:** release PR #{rel['pr']} merged into `{rel['branch']}` (merge `{rel['merge'][:12]}`); "
                  "production deploys that branch by itself. Once you approve the run, the production runner checks "
                  "that production serves the release" + (", then runs these read steps:" if request["steps"] else "."), ""]
        for i, s in enumerate(request["steps"], 1):
            op = catalog["operations"][s["op"]]
            args = ", ".join(f"`{k}={v}`" for k, v in s["with"].items())
            lines.append(f"{i}. `{s['op']}`{' (' + args + ')' if args else ''} ({op['kind']}): {op['summary']}")
        lines += ["", f"**If it fails:** nothing rolls back, since the release is live. Roll back through the host, "
                      f"then with a revert PR into `{rel['branch']}`.", ""]
    else:
        lines += ["**The production runner runs these steps, in order, once you approve the run:**", ""]
        for i, s in enumerate(request["steps"], 1):
            op = catalog["operations"][s["op"]]
            args = ", ".join(f"`{k}={v}`" for k, v in s["with"].items())
            lines.append(f"{i}. `{s['op']}`{' (' + args + ')' if args else ''} ({op['kind']}): {op['summary']}")
        lines += ["", "**If a step fails:** " + ("these rollback steps run, for the steps that were reached:" if request["rollback"]
                                                 else "nothing is rolled back; the gate stops.")]
        for s in request["rollback"]:
            args = ", ".join(f"`{k}={v}`" for k, v in s["with"].items())
            lines.append(f"- `{s['op']}` ({args})")
        lines.append("")
    lines += [f"**Code at this gate:** `{request['head']}`. **Plan:** `{request['plan']}` (blob `{request['plan_blob'][:12]}`).",
              f"**Approve:** [the gate run]({run_url}) → Review deployments → `factory-production`. "
              f"Digest `{request['digest'][:16]}`, also in the run's summary.", "",
              "<sub>factory gate request · comments are display only; the runner re-checks everything</sub>"]
    return "\n".join(lines) + "\n"


def commit_line(c):
    """A commit as a release PR lists it: short SHA, subject, and its GitHub author (or git's)."""
    who = (c.get("author") or {}).get("login") or ((c.get("commit") or {}).get("author") or {}).get("name") or "?"
    subject = ((c.get("commit") or {}).get("message") or "").split("\n", 1)[0]
    return f"- `{c['sha'][:12]}` {_literal(subject)} ({_literal(who)})"


def release_commits(compare_release, compare_default):
    """What merging a release gate's PR deploys, from GitHub's compare of the release branch and of the
    default branch with the gate's commit: (the PR's unreleased commits, the default branch's commits the
    release branch doesn't have yet, the total, whether GitHub listed them all). An earlier release gate's
    commits are on the release branch already, so they're in neither list."""
    pending = compare_release.get("commits") or []
    own = {c["sha"] for c in compare_default.get("commits") or []}
    total = compare_release.get("total_commits", len(pending))
    complete = len(pending) >= total and len(own) >= compare_default.get("total_commits", len(own))
    return ([c for c in pending if c["sha"] in own], [c for c in pending if c["sha"] not in own], total, complete)


def render_release_pr(*, pr, pr_title, gate_id, gate_title, why, head, branch, default_branch, own, others, total,
                      complete, run_url):
    """A release gate's release PR description: what merging it deploys, every commit by its author."""
    lines = [f"**Merging this deploys.** It is release gate {gate_id} of #{pr} ({_literal(pr_title)}): "
             f"{_literal(gate_title)}. Every host serving production deploys `{branch}` by itself "
             "(process/factory.md, D4 rule 13).", "",
             f"**Why now:** {_literal(why)}", "",
             f"**It brings `{branch}` to `{head[:12]}`,** a commit pinned on this PR's branch, which nothing can move. "
             f"Merging deploys {total} commit{'s' if total != 1 else ''}:", ""]
    if not complete:
        lines += ["GitHub listed only some of them, so the lists below are partial: see this PR's commits for all of "
                  "them.", ""]
    for heading, commits in ((f"#{pr}'s own, not released yet", own),
                             (f"From `{default_branch}`, which `{branch}` doesn't have yet", others)):
        if commits:
            lines += [f"**{heading} ({len(commits)}):**", ""] + [commit_line(c) for c in commits[:50]]
            if len(commits) > 50:
                lines.append(f"- and {len(commits) - 50} more: see this PR's commits")
            lines.append("")
    lines += ["**After merging,** approve the gate run the factory asks for: it checks production serves this "
              f"release, then execution continues on #{pr}. If no run follows, add `factory:gate-retry` to #{pr}.",
              "", f"<sub>factory release gate · [run]({run_url})</sub>"]
    return "\n".join(lines) + "\n"


def render_result(payload, request, run_url):
    """A result comment: the broker's receipt as its marker, and what happened in words."""
    rec = payload if payload.get("unsigned") else payload["receipt"]
    status = rec["status"]
    words = {"done": "done", "failed": "**failed**", "rolled-back": "**failed and rolled back**",
             "refused": "**refused: nothing ran**", "timed-out": "**timed out**",
             "rejected": "**rejected**"}.get(status, status)
    lines = [marker(RESULT, payload).rstrip("\n"), "",
             f"### Gate {request['gate']} (attempt {request['attempt']}): {words}", ""]
    if rec.get("reason"):
        lines += [f"**Why:** {_literal(rec['reason'])}", ""]
    for key, heading in (("steps", "Steps"), ("rollback", "Rollback")):
        rows = rec.get(key) or []
        if rows:
            lines += [f"**{heading}:**", "", "| Step | Status | Outputs |", "|---|---|---|"]
            for r in rows:
                outs = ", ".join(f"`{k}={v}`" for k, v in (r.get("outputs") or {}).items()) or "—"
                why = f" ({_literal(r['why'])})" if r.get("why") else ""
                lines.append(f"| `{r['id']}` | {r.get('status')}{why} | {outs} |")
            lines.append("")
    if status == "done":
        lines.append("Execution continues on this PR.")
    elif request.get("kind") == "release" and status not in ("refused", "rejected", "error"):
        # The release PR's merge deployed: nothing here rolls it back (D4 rule 13).
        branch = request["release"]["branch"]
        lines.append(f"**The release is live:** production runs what release PR #{request['release']['pr']} merged. "
                     f"Without a migration, roll back through the host and revert it in `{branch}`; with one, fix "
                     "forward. The broker blocks the next gate until you record a `baseline` for the revert. To try "
                     f"again after a revert, first revert the revert in `{branch}` (never a migration file), then add "
                     "`factory:gate-retry`.")
    elif status == "error":
        lines.append("Re-run this run's failed jobs and approve again: if the gate finished on the host, its recorded "
                     "result comes back without running anything; if it was interrupted, the broker says how to resolve it.")
    elif status == "timed-out":
        lines.append("A step ran past its timeout and was stopped, so what it changed is unknown. Inspect production "
                     "first; then, to try again, add `factory:gate-retry` to this PR. To fix the code first, request "
                     "changes; to stop, close the PR.")
    elif status == "refused" and "interrupted" in (rec.get("reason") or ""):
        lines.append("An earlier gate run was interrupted, so its outcome is unknown. Inspect production, then "
                     "resolve it on the host (`sudo factory-op resolve`), and add `factory:gate-retry` here.")
    else:
        lines.append("To try again, add `factory:gate-retry` to this PR (a fresh request, approved again). "
                     "To fix the code first, request changes; to stop, close the PR.")
    lines += ["", f"<sub>factory gate · [run]({run_url})" + (f" · host run `{rec['run']}`" if rec.get("run") else "") + "</sub>"]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- CLI for the workflows

def _ndjson(path):
    return [json.loads(line) for line in pathlib.Path(path).read_text().splitlines() if line.strip()]


def _context(args):
    """Everything a workflow fetched with `gh api`, as files: the PR, its comments (NDJSON), and the
    plan's contents-API record on the default branch (or none, before the tracker names a plan). The report
    command reads no state: its request comes with the run."""
    factory = pathlib.Path(args.factory_dir)
    catalog = load_catalog((factory / "production" / "ops.json").read_text())
    pr = json.loads(pathlib.Path(args.pr_json).read_text())
    m = re.fullmatch(r"^factory/([0-9]+)-impl$", (pr.get("head") or {}).get("ref", ""))
    if not m or pr.get("state") != "open" or (pr.get("user") or {}).get("id") != args.app_id \
            or (pr.get("head") or {}).get("repo", {}).get("full_name") != args.repo:
        raise Invalid(f"PR #{pr.get('number')} isn't an open factory execution PR")
    state = None if args.cmd == "report" else pr_state(_ndjson(args.comments), args.app_id, pr["number"])
    return factory, catalog, pr, int(m.group(1)), state


def _plan(args):
    meta = json.loads(pathlib.Path(args.plan_meta).read_text())
    import base64
    return meta["sha"], base64.b64decode(meta["content"]).decode()


def cli(argv):
    p = argparse.ArgumentParser(prog="gates.py")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check-plan", help="errors in a plan's gates (exit 1 if any)")
    c.add_argument("plan")
    c.add_argument("--catalog", default=str(pathlib.Path(__file__).resolve().parent / "production" / "ops.json"))
    pp = sub.add_parser("plan-path", help="the plan the PR's tracker names")
    pp.add_argument("--comments", required=True)
    pp.add_argument("--app-id", type=int, required=True)
    sp = sub.add_parser("stopped-at", help="the gate the PR's tracker says execution is stopped at (empty if none)")
    sp.add_argument("--comments", required=True)
    sp.add_argument("--app-id", type=int, required=True)
    rd = sub.add_parser("run-digests", help="each gate run that asked, and its request's digest: <run id> <digest>")
    rd.add_argument("--comments", required=True)
    rd.add_argument("--app-id", type=int, required=True)
    for name in ("request", "tracker", "report", "results", "release-gate", "release-pr"):
        s = sub.add_parser(name)
        s.add_argument("--repo", required=True)
        s.add_argument("--app-id", type=int, required=True)
        s.add_argument("--factory-dir", required=True)
        s.add_argument("--pr-json", required=True)
        s.add_argument("--comments", required=True)
        s.add_argument("--plan-meta")
        s.add_argument("--out", required=True)
        if name == "request":
            # A release gate's merged release PR (GitHub's pulls API record), and the branch it merged into.
            s.add_argument("--release-branch", default="")
            s.add_argument("--release-pr")
            # The PR comment that shows it, for the run that asks for approval.
            s.add_argument("--run-url")
            s.add_argument("--comment")
        if name == "release-pr":
            s.add_argument("--release-branch", required=True)
            s.add_argument("--default-branch", required=True)
            s.add_argument("--compare-release", required=True, help="compare/<release branch>...<head>")
            s.add_argument("--compare-default", required=True, help="compare/<default branch>...<head>")
            s.add_argument("--run-url", required=True)
        if name == "tracker":
            s.add_argument("--plan")
            s.add_argument("--stopped-at", default=None, help="the gate execution stopped at; empty clears it")
        if name == "report":
            s.add_argument("--request", required=True, help="the request the run's prepare job built (JSON)")
            s.add_argument("--receipt", help="the broker's signed receipt")
            s.add_argument("--cd-approved", choices=UNSIGNED_STATUSES,
                           help="no receipt: rejected (CD rejected the run) or error (the runner returned nothing)")
            s.add_argument("--run-url", required=True)
    args = p.parse_args(argv)
    out = lambda text: pathlib.Path(args.out).write_text(text)  # noqa: E731

    if args.cmd == "check-plan":
        errors = check_plan(pathlib.Path(args.plan).read_text(), load_catalog(pathlib.Path(args.catalog).read_text()))
        for e in errors:
            print(f"::error::{args.plan}: {e}")
        return 1 if errors else 0

    if args.cmd == "stopped-at":
        for c in _ndjson(args.comments):
            parsed = parse_marker(c.get("body"))
            if (c.get("user") or {}).get("id") == args.app_id and parsed and parsed[0] == TRACKER:
                gate_id = parsed[1].get("stopped_at") or ""
                print(gate_id if GATE_ID.fullmatch(gate_id) else "")
                return 0
        print("")
        return 0

    if args.cmd == "run-digests":
        # Oldest first: a run that asked twice (re-run from the start) is its last request.
        for name, payload in app_markers(_ndjson(args.comments), args.app_id):
            req = payload.get("request")
            m = re.search(r"/actions/runs/([0-9]+)$", str(payload.get("run_url", "")))
            if name == REQUEST and m and isinstance(req, dict) and DIGEST.fullmatch(str(req.get("digest", ""))):
                print(m.group(1), req["digest"])
        return 0

    if args.cmd == "plan-path":
        for c in _ndjson(args.comments):
            parsed = parse_marker(c.get("body"))
            if (c.get("user") or {}).get("id") == args.app_id and parsed and parsed[0] == TRACKER:
                plan = parsed[1].get("plan", "")
                if PLAN_PATH.fullmatch(plan):
                    print(plan)
                    return 0
        raise Invalid("no gate tracker naming a plan on this PR")

    factory, catalog, pr, issue, state = _context(args)
    if args.cmd == "tracker":
        tracker = dict(state["tracker"] or {})
        if args.plan:
            tracker["plan"] = args.plan
        if args.stopped_at is not None:
            tracker["stopped_at"] = args.stopped_at
        tracker.setdefault("stopped_at", "")
        if not PLAN_PATH.fullmatch(tracker.get("plan", "")) or (tracker["stopped_at"] and not GATE_ID.fullmatch(tracker["stopped_at"])):
            raise Invalid("the tracker needs a plan path and, if stopped, a gate ID")
        _, plan_text = _plan(args)
        out(render_tracker(tracker, plan_text, state))
        return 0

    tracker = (state or {}).get("tracker") or {}
    if args.cmd in ("release-gate", "release-pr"):
        # The gate execution is stopped at, if it's a release gate: its pinned branch (release-gate, as JSON),
        # or its release PR's description (release-pr).
        gate_id = tracker.get("stopped_at") or ""
        if not gate_id or tracker.get("plan") is None:
            raise Invalid("execution isn't stopped at a gate on this PR")
        _, plan_text = _plan(args)
        g = gate(plan_text, gate_id)
        head = pr["head"]["sha"]
        if gate_status(state, gate_id)[0] == "done":
            raise Invalid(f"{gate_id} is already done")
        if args.cmd == "release-gate":
            # Nothing is pinned for a broker that would refuse the gate run after the release PR's merge.
            if g["release"] and not takes_release_gates(catalog):
                raise Invalid(f"{gate_id}: {RELEASE_GATES_REFUSED}")
            out(canonical({"gate": gate_id, "pin": pin_branch(pr["number"], gate_id, head) if g["release"] else ""}))
            return 0
        if not g["release"]:
            raise Invalid(f"{gate_id} isn't a release gate")
        own, others, total, complete = release_commits(json.loads(pathlib.Path(args.compare_release).read_text()),
                                                       json.loads(pathlib.Path(args.compare_default).read_text()))
        out(render_release_pr(pr=pr["number"], pr_title=pr.get("title", ""), gate_id=gate_id, gate_title=g["title"],
                              why=g["release"], head=head, branch=args.release_branch,
                              default_branch=args.default_branch, own=own, others=others, total=total,
                              complete=complete, run_url=args.run_url))
        return 0

    if args.cmd == "request":
        plan_blob, plan_text = _plan(args)
        gate_id = tracker.get("stopped_at")
        if not gate_id:
            raise Invalid("execution isn't stopped at a gate on this PR")
        status, latest = gate_status(state, gate_id)
        if status == "done":
            raise Invalid(f"{gate_id} is already done")
        if tracker.get("plan") is None:
            raise Invalid("no gate tracker on this PR")
        release = None
        if gate(plan_text, gate_id)["release"]:
            if not args.release_branch or not args.release_pr:
                raise Invalid(f"{gate_id} is a release gate: its request needs its merged release PR")
            release = release_binding(json.loads(pathlib.Path(args.release_pr).read_text()), repo=args.repo,
                                      app_id=args.app_id, branch=args.release_branch, pr=pr["number"],
                                      gate_id=gate_id, head=pr["head"]["sha"])

        def build(attempt):
            return build_request(repo=args.repo, issue=issue, pr=pr["number"], plan=tracker["plan"], plan_blob=plan_blob,
                                 plan_text=plan_text, gate_id=gate_id, attempt=attempt, head=pr["head"]["sha"],
                                 catalog=catalog, gate_outputs=gate_outputs(state),
                                 ops_digest=ops_digest(repo_ops_files(factory)), release=release)
        request = build(next_attempt(state, gate_id))
        # Asked again while the gate's last request has no result (its run waits for approval): with nothing changed,
        # it's that request, attempt and digest, so the gate run finds the run that waits for it and asks for nothing.
        if status == "waiting":
            try:
                again = build(latest["request"].get("attempt"))
            except Invalid:
                again = None
            if again and again["digest"] == latest["request"].get("digest"):
                request = again
        out(canonical(request))
        if args.comment:
            pathlib.Path(args.comment).write_text(render_request(request, args.run_url, catalog, plan_text))
        return 0

    if args.cmd == "report":
        request = json.loads(pathlib.Path(args.request).read_text())
        if args.cd_approved in UNSIGNED_STATUSES:
            # No receipt: CD rejected the run, or the runner returned nothing (the host ledger has the truth).
            status = args.cd_approved
            payload = {"unsigned": True, "digest": request["digest"], "status": status,
                       "reason": "you rejected the run" if status == "rejected" else
                                 "the runner job returned no receipt (cancelled, timed out or failed)"}
        else:
            text = pathlib.Path(args.receipt).read_text().strip() if args.receipt else ""
            try:
                payload = json.loads(text.splitlines()[-1]) if text else None
                payload, status = report_result(payload, request, catalog)
            except (Invalid, ValueError, IndexError, KeyError, TypeError) as e:
                print(f"::error::no usable receipt: {e}")
                return 2
        out(render_result(payload, request, args.run_url))
        print(status)
        return 0

    if args.cmd == "results":
        results = []
        for entry in state["requests"]:
            req = entry["request"]
            res = result_for(state, req)
            if res and not res.get("unsigned"):
                results.append({"gate": req["gate"], "attempt": req["attempt"], "kind": res.get("kind", req["kind"]),
                                "status": res.get("status"), "head": res.get("head"), "steps": res.get("steps", []),
                                "rollback": res.get("rollback", [])})
        out(json.dumps({"plan": tracker.get("plan"), "gates": results}, indent=2))
        return 0
    return 2


if __name__ == "__main__":
    try:
        sys.exit(cli(sys.argv[1:]))
    except Invalid as e:
        print(f"::error::{e}")
        sys.exit(1)
