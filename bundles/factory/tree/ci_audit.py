#!/usr/bin/env python3
"""An inventory of the project's own CI for Enablement step 10, "The project's existing CI runs agent-written code"
(z-sdlc process/factory.md; process/factory-runbook.md § 2 item 4 and § 4.6): what it references, so a factory PR's
run doesn't fail on a secret that isn't there, and when its schedules really run. Report-only: it reads workflow
files and, with --repo, names on GitHub, and changes nothing.

    python3 .github/factory/ci_audit.py [<workflows-dir>] [--repo OWNER/NAME] [--runs N] [--json]

    <workflows-dir>  default .github/workflows
    --repo           read secret names, environments and the default branch on GitHub, through gh; values are never
                     read
    --runs N         (needs --repo) the gaps between each scheduled workflow's last N scheduled runs
    --json           the same data as JSON instead of tables

Why: reading a project's CI by eye has gone wrong before: a workflow referenced a secret that didn't exist, and it
read as empty. GitHub also starts scheduled runs late or not at all, so an alarm designed on a workflow's cron
needs its real gaps.

For each workflow it lists, per job, every secret the job references (its env, if, with and secrets keys, the
workflow's env, and each step's), with where, and whether that secret exists where the job can read it.

Which of these jobs a factory PR's code reaches is left to the reader of step 10: working it out means evaluating
each trigger's branch filters and each job's `if:` the way GitHub does, and a partial copy of that reads some jobs
wrong. A project's CI is its own (CD, 2026-12-21): nothing here holds it to the factory's agent jobs' rules.

Findings (exit 1):
  missing      (with --repo) a secret a job in the project's own workflows references that exists nowhere the job
               can read it: not in the repository, the organization secrets shared with it, or the job's own
               environment (one only another environment holds is missing). A name the workflow declares under
               on.workflow_call.secrets is its caller's to pass, unless a caller here passes `secrets: inherit`.
               In a factory-*.yml workflow it is info: their templates reference optional slots (FACTORY_SVC_2..4,
               a planning database's password, Context7) that read as empty by design, and bootstrap.py checks
               the secrets the factory needs.
  unreadable   a workflow that doesn't parse: GitHub won't run it either, and the audit can't read it.

Info (no effect on the exit status): a secret on GitHub that no workflow references, a referenced environment that
doesn't exist (a run creates it with no protection rules and no secrets), and the gaps of --runs.

What it doesn't see: a workflow on another branch; a reusable workflow in another repository; what an action does
with its inputs; a local composite action (it can't read the secrets context: a secret reaches it as an input,
which the calling step's `with:` shows); Dependabot's secrets. A level gh couldn't read is "not checked", never an
empty list.

Exit 0: no findings. 1: findings. 2: a usage or setup error. Needs PyYAML (the factory's CI has it) and, for
--repo and --runs, an authenticated gh.
"""

import argparse
import datetime
import json
import pathlib
import re
import statistics
import subprocess
import sys
import urllib.parse

try:
    import yaml
    IMPORT_ERROR = None
except ImportError as e:  # PyYAML is missing
    yaml = None
    IMPORT_ERROR = str(e)

EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}", re.S)
# The secrets context, never a property named secrets (steps.secrets.outputs.token, needs.secrets.*, inputs.secrets).
SECRET_INDEXED = re.compile(r"(?<![\w.-])secrets\s*\[\s*'([^']*)'\s*\]", re.I)
SECRET_NAMED = re.compile(r"(?<![\w.-])secrets\s*\.\s*([A-Za-z_][A-Za-z0-9_]*)", re.I)
STRING_LITERAL = re.compile(r"'(?:[^']|'')*'")
# Every other use of the secrets context: secrets[<expression>], toJSON(secrets), the whole object.
SECRET_DYNAMIC = re.compile(r"(?<![\w.-])secrets\b(?!\s*\.\s*[A-Za-z_]|\s*\[\s*')", re.I)
BUILT_IN = "GITHUB_TOKEN"
DYNAMIC = "*"
REPO = re.compile(r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$")
LOCAL_CALL = re.compile(r"\./\.github/workflows/([^/@]+\.ya?ml)")


class SetupError(Exception):
    """A usage or setup error: exit 2."""


class GhError(Exception):
    """gh couldn't answer: that level is not checked."""


def run_gh(args):
    """The one place gh runs: (exit status, stdout, stderr). Raises FileNotFoundError without gh."""
    r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout, r.stderr


def printable(text, limit=200):
    return " ".join("".join(c if 32 <= ord(c) < 127 else " " for c in str(text)).split())[:limit]


# ---------------------------------------------------------------------------------------------------------------
# What the workflow files say.

def as_list(value):
    return [value] if isinstance(value, str) else list(value) if isinstance(value, list) else []


def triggers_of(workflow):
    # YAML 1.1 reads a bare `on` key as the boolean True.
    on = workflow.get("on", workflow.get(True))
    if isinstance(on, str):
        return {on: {}}
    if isinstance(on, list):
        return {str(e): {} for e in on}
    if isinstance(on, dict):
        return {str(k): (v if isinstance(v, (dict, list)) else {}) for k, v in on.items()}
    return {}


def step_label(step, index):
    run = str(step.get("run") or "").strip().splitlines()
    label = step.get("name") or step.get("id") or step.get("uses") or (f"run: {run[0]}" if run else f"#{index + 1}")
    return printable(label, 60)


def references(node, where, out, bare=False):
    """Every secret a value names, as (NAME, where); DYNAMIC for secrets[<expression>] or the whole context."""
    if isinstance(node, dict):
        for key, value in node.items():
            references(value, where, out, bare=key == "if")
    elif isinstance(node, list):
        for value in node:
            references(value, where, out)
    elif isinstance(node, str):
        texts = EXPRESSION.findall(node) or ([node] if bare else [])
        for text in texts:
            out += [(m.group(1).upper(), where) for m in SECRET_INDEXED.finditer(text)]
            # What's left, without its string literals: hashFiles('config/secrets.example') names no secret.
            rest = STRING_LITERAL.sub("''", SECRET_INDEXED.sub(" ", text))
            out += [(m.group(1).upper(), where) for m in SECRET_NAMED.finditer(rest)]
            if SECRET_DYNAMIC.search(rest):
                out.append((DYNAMIC, where))


def job_secrets(workflow, job):
    found = []
    if "uses" not in job:  # a reusable workflow's call gets no workflow env
        references(workflow.get("env"), "workflow env", found)
    for key, value in job.items():
        if key == "steps":
            continue
        where = {"env": "job env", "if": "job if", "secrets": "secrets: to the called workflow",
                 "with": "with: to the called workflow"}.get(key, key)
        references(value, where, found, bare=key == "if")
    steps = job.get("steps")
    for index, step in enumerate(steps if isinstance(steps, list) else []):
        if isinstance(step, dict):
            label = step_label(step, index)
            for key, value in step.items():
                references(value, f"step '{label}' {key}", found, bare=key == "if")
    merged = {}
    for name, where in found:
        if name:
            merged.setdefault(name, [])
            if where not in merged[name]:
                merged[name].append(where)
    return merged


def environment_of(job):
    environment = job.get("environment")
    name = environment.get("name") if isinstance(environment, dict) else environment
    return None if name in (None, "") else str(name)


# ---------------------------------------------------------------------------------------------------------------
# GitHub, through gh: names only.

def gh_names(gh, path, key):
    status, out, err = gh(["api", "--paginate", path, "--jq", f".{key}[].name"])
    if status != 0:
        raise GhError(printable((err or "").strip().splitlines()[0] if (err or "").strip() else f"gh exited {status}"))
    return sorted({line.strip() for line in out.splitlines() if line.strip()})


def gh_value(gh, path, jq):
    status, out, err = gh(["api", path, "--jq", jq])
    if status != 0:
        raise GhError(printable((err or "").strip().splitlines()[0] if (err or "").strip() else f"gh exited {status}"))
    return out.strip() or None


def read_github(repo, gh, environments):
    """What GitHub says, by name. A level gh couldn't read has an error, never an empty list."""
    out = {"checked": False, "why": None, "default_branch": None, "levels": {}, "environments": {}}
    if not repo:
        out["why"] = "no --repo"
        return out
    base = f"repos/{repo}"

    def level(path, key):
        try:
            return {"names": [n.upper() for n in gh_names(gh, path, key)]}
        except GhError as e:
            return {"error": str(e)}

    try:
        try:
            out["default_branch"] = gh_value(gh, base, ".default_branch")
        except GhError as e:
            out["why"] = f"gh couldn't read {repo}: {e}"
            return out
        out["checked"] = True
        out["levels"]["repository"] = level(f"{base}/actions/secrets", "secrets")
        out["levels"]["organization"] = level(f"{base}/actions/organization-secrets", "secrets")
        try:
            existing = {n.lower(): n for n in gh_names(gh, f"{base}/environments", "environments")}
        except GhError as e:
            existing = None
            out["environments_error"] = str(e)
        for name in sorted(environments):
            if existing is None:
                out["environments"][name] = {"exists": None, "error": out["environments_error"]}
            elif name.lower() not in existing:
                out["environments"][name] = {"exists": False, "names": []}
            else:
                quoted = urllib.parse.quote(existing[name.lower()], safe="")
                out["environments"][name] = {"exists": True, **level(f"{base}/environments/{quoted}/secrets", "secrets")}
        if existing:
            for lower, name in sorted(existing.items()):
                if not any(e.lower() == lower for e in out["environments"]):
                    quoted = urllib.parse.quote(name, safe="")
                    out["environments"][name] = {"exists": True, "referenced": False,
                                                 **level(f"{base}/environments/{quoted}/secrets", "secrets")}
    except FileNotFoundError:
        out.update(checked=False, why="gh isn't installed", levels={}, environments={})
    except subprocess.TimeoutExpired:
        out.update(checked=False, why="gh timed out", levels={}, environments={})
    return out


def resolve(name, environment, github):
    """(status, where): exists, missing, unknown or not checked, for a secret a job with this environment reads."""
    if not github["checked"]:
        return "not checked", github["why"]
    found, unread = [], []
    for level in ("repository", "organization"):
        entry = github["levels"].get(level, {"error": "not read"})
        if "error" in entry:
            unread.append(level)
        elif name in entry["names"]:
            found.append(level)
    if environment is not None:
        entry = next((v for k, v in github["environments"].items() if k.lower() == environment.lower()), None)
        if "${{" in environment or entry is None or "error" in entry:
            unread.append(f"environment {environment}")
        elif name in entry.get("names", []):
            found.append(f"environment {environment}")
    if found:
        return "exists", ", ".join(found)
    if unread:
        return "unknown", f"not in what was read; {', '.join(unread)} not checked"
    elsewhere = sorted(k for k, v in github["environments"].items() if name in v.get("names", []))
    if elsewhere:
        return "missing", f"only in environment {', '.join(elsewhere)}, which this job doesn't use"
    return "missing", "in none of: the repository's secrets, the organization secrets shared with it" + (
        f", environment {environment}" if environment else "")


def secret_status(name, job, entry, github):
    if name == BUILT_IN:
        return "built in", "the job's own token"
    if name == DYNAMIC:
        return "dynamic", "a secret by a name this audit can't read, or every secret"
    if name in entry["declared_secrets"] and not entry["inherited"]:
        return "passed", "a workflow_call secret: its caller passes it"
    return resolve(name, job["environment"], github)


# ---------------------------------------------------------------------------------------------------------------
# The audit.

def finding(report, level, rule, workflow, job, message):
    report["findings" if level == "finding" else "info"].append(
        {"rule": rule, "workflow": workflow, "job": job, "message": message})


def audit(workflows_dir, repo=None, runs=None, gh=run_gh, now=None):
    """The whole report as data. Raises SetupError."""
    if IMPORT_ERROR:
        raise SetupError(f"needs PyYAML ({IMPORT_ERROR})")
    root = pathlib.Path(workflows_dir)
    if not root.is_dir():
        raise SetupError(f"{root}: no such directory")
    report = {"workflows_dir": str(root), "repo": repo, "workflows": [], "findings": [], "info": [], "secrets": [],
              "schedules": []}
    workflows = {}
    for path in sorted([*root.glob("*.yml"), *root.glob("*.yaml")]):
        entry = {"file": path.name, "name": None, "factory": path.name.startswith("factory-"), "error": None,
                 "jobs": [], "cron": []}
        report["workflows"].append(entry)
        try:
            data = yaml.safe_load(path.read_text())
        except (yaml.YAMLError, OSError, UnicodeDecodeError) as e:
            entry["error"] = printable(e, 300)
        else:
            if not isinstance(data, dict) or not isinstance(data.get("jobs"), dict):
                entry["error"] = "not a workflow: no jobs mapping"
            else:
                workflows[path.name] = (entry, data)
        if entry["error"]:
            finding(report, "finding", "unreadable", path.name, None,
                    f"doesn't parse ({entry['error']}): GitHub won't run it, and this audit can't read it")

    inherited = {m.group(1) for _, data in workflows.values() for job in data["jobs"].values()
                 if isinstance(job, dict) and job.get("secrets") == "inherit"
                 for m in [LOCAL_CALL.fullmatch(str(job.get("uses", "")))] if m}
    for file, (entry, data) in workflows.items():
        entry["name"] = printable(data.get("name"), 80) if data.get("name") else None
        triggers = triggers_of(data)
        entry["cron"] = [str(e.get("cron")) for e in as_list(triggers.get("schedule"))
                         if isinstance(e, dict) and e.get("cron")]
        call = triggers.get("workflow_call")
        declared = call.get("secrets") if isinstance(call, dict) else None
        entry["declared_secrets"] = sorted(str(k).upper() for k in declared) if isinstance(declared, dict) else []
        entry["inherited"] = file in inherited
        for job_id, job in data["jobs"].items():
            if isinstance(job, dict):
                entry["jobs"].append({"id": str(job_id), "uses": str(job["uses"]) if "uses" in job else None,
                                      "environment": environment_of(job), "inherit": job.get("secrets") == "inherit",
                                      "secret_refs": job_secrets(data, job)})

    environments = {j["environment"] for e, _ in workflows.values() for j in e["jobs"]
                    if j["environment"] and "${{" not in j["environment"]}
    github = read_github(repo, gh, environments)
    report["github"] = github

    secret_uses = {}
    for file, (entry, data) in workflows.items():
        for job in entry["jobs"]:
            job["secrets"] = []
            for name, where in sorted(job.pop("secret_refs").items()):
                status, detail = secret_status(name, job, entry, github)
                job["secrets"].append({"name": name, "where": where, "status": status, "detail": detail})
                if status not in ("built in", "dynamic"):
                    secret_uses.setdefault(name, []).append((f"{file}/{job['id']}", job["environment"]))
                if status != "missing":
                    continue
                message = f"references secret {name} ({'; '.join(where)}), which is {detail}: it reads as empty"
                if entry["factory"]:
                    # The factory's templates reference optional slots (FACTORY_SVC_2..4, a planning database's
                    # password, Context7) that read as empty by design; bootstrap.py checks the ones it needs.
                    finding(report, "info", "missing", file, job["id"], message + ", which a factory workflow "
                            "allows for an optional slot (bootstrap.py checks the ones the factory needs)")
                else:
                    finding(report, "finding", "missing", file, job["id"], message)

    # Secrets on GitHub that nothing references.
    report["secrets"] = secrets_table(github, secret_uses)
    # secrets[<expression>], or every secret passed to a reusable workflow this audit can't read.
    dynamic = any(s["name"] == DYNAMIC for e, _ in workflows.values() for j in e["jobs"] for s in j["secrets"]) or any(
        j["inherit"] and j["uses"] and not j["uses"].startswith("./") for e, _ in workflows.values() for j in e["jobs"])
    for row in report["secrets"]:
        if not row["referenced_by"]:
            caveat = " (a job here reads secrets by a name this audit can't see, so it may)" if dynamic else ""
            finding(report, "info", "unused-secret", None, None,
                    f"{row['level']} secret {row['name']} exists, but no workflow here references it{caveat}")
    for name, entry in sorted(github["environments"].items()):
        if entry.get("exists") is False:
            finding(report, "info", "environment", None, None,
                    f"environment {name} is referenced but doesn't exist: the first run creates it, with no protection "
                    "rules and no secrets")

    if runs:
        report["schedules"] = schedules(workflows, repo, runs, gh, now)
    report["findings"].sort(key=lambda f: (f["workflow"] or "", f["job"] or "", f["rule"]))
    report["summary"] = summary(report)
    return report


def secrets_table(github, uses):
    """Each secret on GitHub and the jobs that reference it: an environment's, only jobs that use the environment."""
    rows = []
    for level in ("repository", "organization"):
        for name in github["levels"].get(level, {}).get("names", []):
            rows.append({"level": level, "name": name, "referenced_by": sorted({j for j, _ in uses.get(name, [])})})
    for env, entry in sorted(github["environments"].items()):
        for name in entry.get("names", []):
            jobs = sorted({j for j, e in uses.get(name, []) if e and e.lower() == env.lower()})
            rows.append({"level": f"environment {env}", "name": name, "referenced_by": jobs})
    return rows


def parse_time(text):
    return datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00"))


def duration(minutes):
    days, rest = divmod(int(round(minutes)), 1440)
    hours, mins = divmod(rest, 60)
    if days:
        return f"{days}d{hours}h{mins:02d}m"
    return f"{hours}h{mins:02d}m" if hours else f"{mins}m"


def schedules(workflows, repo, n, gh, now):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    out = []
    for file, (entry, data) in workflows.items():
        if not entry["cron"]:
            continue
        row = {"workflow": file, "cron": entry["cron"], "checked": False, "runs": [], "gaps_minutes": []}
        try:
            status, stdout, err = gh(["run", "list", "--repo", repo, "--workflow", file, "--event", "schedule",
                                      "--limit", str(n), "--json", "createdAt"])
            if status != 0:
                raise GhError(printable((err or "").strip() or f"gh exited {status}"))
            times = sorted(parse_time(r["createdAt"]) for r in json.loads(stdout or "[]"))
        except FileNotFoundError:
            row["why"] = "gh isn't installed"
        except (GhError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as e:
            row["why"] = f"gh couldn't list its runs: {printable(e)}"
        else:
            row["checked"] = True
            row["runs"] = [t.strftime("%Y-%m-%dT%H:%M:%SZ") for t in times]
            row["gaps_minutes"] = [round((b - a).total_seconds() / 60, 1) for a, b in zip(times, times[1:])]
            if times:
                row["since_last_minutes"] = round((now - times[-1]).total_seconds() / 60, 1)
        out.append(row)
    return out


def summary(report):
    jobs = [j for w in report["workflows"] for j in w["jobs"]]
    github = report.get("github") or {}
    if github.get("checked"):
        unread = [k for k, v in github["levels"].items() if "error" in v]
        existence = f"checked on {report['repo']}" + (f" ({', '.join(unread)} not readable)" if unread else "")
    else:
        existence = f"not checked ({github.get('why') or 'no --repo'})"
    return (f"ci audit: {len(report['workflows'])} workflows, {len(jobs)} jobs, {len(report['findings'])} findings, "
            f"{len(report['info'])} info; secrets' existence {existence}")


# ---------------------------------------------------------------------------------------------------------------
# Output.

def table(headers, rows, indent="    "):
    rows = [[printable(c, 200) for c in r] for r in rows]
    widths = [max([len(h)] + [len(r[i]) for r in rows]) for i, h in enumerate(headers)]
    line = lambda cells: (indent + "  ".join(c.ljust(w) for c, w in zip(cells, widths))).rstrip()  # noqa: E731
    return [line(headers)] + [line(r) for r in rows]


def render(report):
    github = report["github"]
    out = [f"CI audit of {report['workflows_dir']}: {len(report['workflows'])} workflows (Enablement step 10)"]
    if github["checked"]:
        out.append(f"  repository {report['repo']}: default branch {github['default_branch']}")
    else:
        out.append(f"  secrets' existence: not checked ({github['why']})")
    for w in report["workflows"]:
        out.append("")
        out.append(f"== {w['file']}" + (f" ({w['name']})" if w["name"] else "")
                   + ("  [factory workflow]" if w["factory"] else ""))
        if w["error"]:
            out.append(f"    doesn't parse: {w['error']}")
            continue
        secrets = [[j["id"], x["name"], "; ".join(x["where"]), f"{x['status']}: {x['detail']}"]
                   for j in w["jobs"] for x in j["secrets"]]
        if secrets:
            out += table(["JOB", "SECRET", "WHERE", "EXISTS"], secrets)
        else:
            out.append("    no secret referenced")
    if report["secrets"]:
        out.append("")
        out.append(f"== secrets on GitHub ({report['repo']}), names only")
        out += table(["LEVEL", "NAME", "REFERENCED BY"],
                     [[r["level"], r["name"], ", ".join(r["referenced_by"]) or "nothing"] for r in report["secrets"]])
    if github["checked"]:
        unread = [f"{k}: {v['error']}" for k, v in github["levels"].items() if "error" in v]
        unread += [f"environment {k}: {v['error']}" for k, v in github["environments"].items() if "error" in v]
        for line in unread:
            out.append(f"    not checked: {line}")
    if report["schedules"]:
        out.append("")
        out.append("== scheduled runs (GitHub starts them late or not at all: design an alarm on the gaps)")
        rows = []
        for r in report["schedules"]:
            gaps = r["gaps_minutes"]
            if not r["checked"]:
                rows.append([r["workflow"], "; ".join(r["cron"]), "-", f"not checked: {r['why']}", "-"])
            elif len(gaps) < 1:
                rows.append([r["workflow"], "; ".join(r["cron"]), str(len(r["runs"])), "too few runs for a gap",
                             duration(r["since_last_minutes"]) if "since_last_minutes" in r else "never"])
            else:
                rows.append([r["workflow"], "; ".join(r["cron"]), str(len(r["runs"])),
                             f"{duration(min(gaps))} / {duration(statistics.median(gaps))} / {duration(max(gaps))}",
                             duration(r["since_last_minutes"])])
        out += table(["WORKFLOW", "CRON", "RUNS", "GAP MIN / MEDIAN / MAX", "SINCE THE LAST"], rows)
    for title, items in (("findings", report["findings"]), ("info", report["info"])):
        out.append("")
        out.append(f"== {title} ({len(items)})")
        for f in items:
            where = " / ".join(x for x in (f["workflow"], f["job"]) if x)
            out.append(f"  [{f['rule']}] " + (f"{where}: " if where else "") + f["message"])
    out.append("")
    out.append(report["summary"])
    return "\n".join(out)


def main(argv=None, gh=run_gh):
    parser = argparse.ArgumentParser(prog="ci_audit.py", description="An inventory of the project's CI's secrets "
                                     "and scheduled runs for Enablement step 10 (report only).")
    parser.add_argument("workflows", nargs="?", default=".github/workflows")
    parser.add_argument("--repo")
    parser.add_argument("--runs", type=int)
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if args.repo is not None and not REPO.match(args.repo):
        print(f"ci_audit: --repo {args.repo!r} isn't owner/name", file=sys.stderr)
        return 2
    if args.runs is not None and (args.runs < 2 or not args.repo):
        print("ci_audit: --runs N takes 2 or more runs and needs --repo", file=sys.stderr)
        return 2
    try:
        report = audit(args.workflows, args.repo, args.runs, gh)
    except SetupError as e:
        print(f"ci_audit: {e}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True, default=str) if args.json else render(report))
    return 1 if report["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
