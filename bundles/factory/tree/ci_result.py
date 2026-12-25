"""A factory code PR handed over ready once CI passes (process/factory.md D1, CD, 2026-12-16: "wait for ci. on green,
mark ready. on red, triage the failure and report. take action if it's something an agent can act on or escalate to me
if it needs CD"). factory-ci.yml runs it when a CI run on a factory branch finishes, and when a writer dispatches it after
finishing a head clean. No agent runs here: the routing is the factory's own.

A code PR opens as a draft. Its head is ready to hand over when the factory finished it clean: the newest stop record
for that head says `ready` (unfinished.py head_ready: implement done with nothing open and no gate left, a revision or
CI fix done clean, a resolve of a ready head, or CD accepting a draft's open findings). The checks that decide are the
default branch's required ones (its rulesets' required_status_checks and its branch protection's contexts), or every
check on the head when none is required. Then:
- **green** (every one passed): a ready draft is marked ready for review, and the PR says so.
- **red** (one failed, none still running), on a ready head: the PR gets a report once per head (each failed check, its
  job and step, and the end of its log), then one action:
  - the runner's or the network's failure (a job cancelled, timed out or never started, or a log that says the runner
    or the network failed, or a job whose CI run was cancelled): the failed jobs re-run, once per head. One such job
    is enough: an aggregate check (a ci-ok that needs the others, under always()) fails after any of them, aggregates
    nest, and an aggregate's own failure never looks like the runner's;
  - the same check failing on the default branch too: not this PR's, so CD decides (factory:escalated);
  - otherwise a CI-fix revision (factory-revise.yml with ci_run): at most limits.ci_fixes of them per PR (2 by default,
    counted from the factory's markers), then CD decides. The revision limit never refuses a revision (CD,
    2026-12-13), so this counter is the CI fixes' own bound.
  A red head the factory didn't finish (it waits on CD, or a run is still working) gets the report only, once;
  once it's ready (CD accepts its findings, say), it's acted on as above.
- **waiting** (nothing failed or runs, and a required check never ran on the head: skipped, or never started) on a
  ready draft: the PR says once what it waits for, since CI may skip drafts (nothing waits in silence).
- **pending** (a check or a CI run still running) and **none** (no check at all, on a writer's dispatch, before CI has
  started): nothing yet; CI's own completion runs this again.
Each comment's leading block is a factory-ci marker, {"v": 1, "head", "action", "run"}: once per head and action, and
the CI fixes' count.

Usage: python3 -I ci_result.py look <pr or ''> <out-dir>
         TRIGGER (run: a CI run finished, HEAD_BRANCH its branch; dispatch: a writer asked, the PR given;
         late: the hourly sweep asked, for a finished head nothing was said of in an hour),
         DEFAULT_BRANCH, GH_REPO, RUN_ID; GH_TOKEN reads (contents, pull-requests, issues, checks, statuses and actions
         read). Writes <out-dir>/decision.json and, when CI failed, <out-dir>/ci-report.json (the CI fix's request);
         prints action=, pr= and head= lines for $GITHUB_OUTPUT.
       python3 -I ci_result.py stopped <result.json>
         a CI fix that stopped (escalated or failed: it pushes nothing): print its comment, which says why and that it's
         CD's, with a factory-ci marker (escalate) for the head CI failed on (CI_HEAD), so this head isn't acted on again.
         RUN_URL, GITHUB_RUN_ID.
       python3 -I ci_result.py post <decision.json>
         as the App (GH_TOKEN: issues and pull-requests write): reads the PR again, and when it's where the decision
         found it, does the decision's action and says so. READY_TOKEN (contents and pull-requests write) marks it ready;
         ACTIONS_TOKEN (actions write) re-runs the failed jobs or dispatches the CI fix. RUN_URL, RUN_ID, DEFAULT_BRANCH.
Exit 2 when GitHub can't be read or written.
"""

import json
import os
import pathlib
import re
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import json_lines  # noqa: E402
import markers  # noqa: E402
import settings as factory_settings  # noqa: E402
import unfinished as unfinished_records  # noqa: E402

HERE = pathlib.Path(__file__).resolve().parent
SHA = re.compile(r"[0-9a-f]{40}")
BRANCH = re.compile(r"factory/([0-9]+)-impl")
MARKER = "ci"
ACTIONS = ("ready", "wait", "report", "rerun", "revise", "escalate", "fixed", "held", "failed")
# What the CI fix's own run says when it never got to fix anything: held before it started, or failed (acted()).
UNDONE = ("held", "failed")
PASS = ("success", "neutral")
# A job that never ran its steps, or was stopped from outside: the runner's or GitHub's, not the PR's.
INFRA_CONCLUSIONS = ("cancelled", "timed_out", "startup_failure")
INFRA_LOG = re.compile(
    r"The runner has received a shutdown signal|lost communication with the server|The hosted runner (?:encountered an "
    r"error|lost communication)|No space left on device|Could not resolve host|Temporary failure in name resolution|"
    r"ECONNRESET|ETIMEDOUT|EAI_AGAIN|Connection (?:reset by peer|timed out)|\b(?:502|503|504) (?:Bad Gateway|Service "
    r"Unavailable|Gateway Time-?out)", re.IGNORECASE)
# The report keeps each failed job's log to its last LOG_TAIL characters, and at most MAX_FAILURES jobs.
LOG_TAIL = 3000
MAX_FAILURES = 5
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# A log line as `gh run view --log-failed` prints it: job, step, then the runner's timestamp.
LOG_PREFIX = re.compile(r"^[^\t]*\t[^\t]*\t(?:\d{4}-\d\d-\d\dT[0-9:.]+Z )?")
TOKEN = re.compile(r"sk-ant-[A-Za-z0-9_-]*|gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]*|ctx7sk[A-Za-z0-9_-]*|"
                   r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
JOB_URL = re.compile(r"/actions/runs/([0-9]+)/job/([0-9]+)")


class Failed(Exception):
    """GitHub couldn't be read or written."""


# --- What decides --------------------------------------------------------------------------------------------------

def check_states(required, check_runs, statuses):
    """{check name: pass | fail | skipped | pending | missing} for the checks that decide: the required ones, or every
    check on the head when none is required. A check run's newest attempt counts (a re-run replaces it); a commit
    status's newest state per context."""
    newest = {}
    for r in check_runs:
        name = r.get("name")
        if name and (name not in newest or (r.get("started_at") or "", r.get("id") or 0)
                     >= (newest[name].get("started_at") or "", newest[name].get("id") or 0)):
            newest[name] = r
    status = {}
    for s in statuses:
        ctx = s.get("context")
        if ctx and (ctx not in status or (s.get("updated_at") or "") >= (status[ctx].get("updated_at") or "")):
            status[ctx] = s
    names = sorted(set(required)) if required else sorted(set(newest) | set(status))
    out = {}
    for name in names:
        r, st = newest.get(name), status.get(name)
        if r is not None:
            if r.get("status") != "completed":
                out[name] = "pending"
            elif r.get("conclusion") == "skipped":
                out[name] = "skipped"
            else:
                out[name] = "pass" if r.get("conclusion") in PASS else "fail"
        elif st is not None:
            out[name] = {"success": "pass", "failure": "fail", "error": "fail"}.get(st.get("state"), "pending")
        else:
            out[name] = "missing"
    return out


def verdict(states, running=False, trigger="run"):
    """green, red, waiting, pending or none, from check_states. running: a CI run at the head hasn't finished. A missing
    check after a CI run finished never ran (waiting); on a writer's dispatch, CI may not have started yet (pending). On
    the sweep's (late), it had an hour to: nothing running means it never started (waiting), and nothing else will say so."""
    if not states:
        return "pending" if running else "waiting" if trigger == "late" else "none"
    values = set(states.values())
    if "pending" in values or running:
        return "pending"
    if "fail" in values:
        return "red"
    if values == {"pass"}:
        return "green"
    return "waiting" if trigger in ("run", "late") else "pending"


def marks(comments, app_id, head=None):
    """The factory-ci markers on the PR (the App's, oldest first), for one head when given."""
    out = []
    for c in sorted(comments, key=lambda c: (c.get("created_at") or "", c.get("id") or 0)):
        data = markers.read(c, MARKER, app_id)
        if (isinstance(data, dict) and data.get("action") in ACTIONS and isinstance(data.get("head"), str)
                and SHA.fullmatch(data["head"]) and (head is None or data["head"] == head)):
            out.append(data)
    return out


def acted(marked):
    """What the factory did about one head's failure, from its markers in order. A CI fix that was held, or failed, undoes
    the "fixing it" before it: CI red on that head again is acted on again, up to the limit, never taken for handled."""
    done = set()
    for m in marked:
        if m["action"] in UNDONE:
            done.discard("revise")
        else:
            done.add(m["action"])
    return done


def ci_fixes(comments, app_id):
    """How many CI fixes the factory started on the PR: its revise markers, any head, less the held ones, which never ran."""
    actions = [m["action"] for m in marks(comments, app_id)]
    return max(0, actions.count("revise") - actions.count("held"))


def to_the_error(log):
    """A failed job's log up to the end of its last `##[error]` line: the failed step ends there, and the post-steps
    (checkout's, setup-node's, an artifact upload's, "Post job cleanup.") run after it and would fill the end of the
    excerpt. The whole log when it has no such line."""
    at = (log or "").rfind("##[error]")
    if at < 0:
        return log or ""
    end = log.find("\n", at)
    return log if end < 0 else log[:end]


def is_infra(failures):
    """Whether every failed job is the runner's or the network's: a conclusion that never ran the steps or was stopped
    from outside, or a log that says the runner or the network failed."""
    return bool(failures) and all(f.get("conclusion") in INFRA_CONCLUSIONS or INFRA_LOG.search(f.get("log") or "")
                                  for f in failures)


def decide(verdict_, ready, draft, done, fixes, limit, infra=False, also_on_default=False):
    """(action, why) or (None, why). done: the actions already taken at this head (its markers)."""
    if verdict_ == "green":
        if ready and draft:
            return "ready", "every check that decides passed"
        return None, "green, but the head isn't one the factory finished clean as a draft"
    if verdict_ == "waiting":
        if ready and draft and "wait" not in done:
            return "wait", "a check that decides never ran on this head"
        return None, "waiting, said already or not the factory's to say"
    if verdict_ != "red":
        return None, f"CI is {verdict_}"
    if not ready:
        return (None, "reported already") if done else ("report", "the factory didn't finish this head")
    # A report alone was made while the head waited on CD (or a run): once CD hands it over (accepting its findings,
    # say), its failure is acted on like any ready head's. Accepting the review's findings isn't accepting a red CI.
    if done & {"revise", "escalate"}:
        return None, "this head's failure was acted on already"
    if infra and "rerun" not in done:
        return "rerun", "the runner or the network failed, not the PR's code"
    if also_on_default:
        return "escalate", "the same check fails on the default branch too"
    if fixes >= limit:
        return "escalate", f"{fixes} CI fixes already, the limit ({limit})"
    return "revise", "the PR's own code or tests"


# --- The report ----------------------------------------------------------------------------------------------------

def scrub(log):
    """A log tail fit to post: no colour codes or runner prefixes, nothing credential-shaped, the last LOG_TAIL
    characters."""
    lines = [LOG_PREFIX.sub("", ANSI.sub("", line)) for line in (log or "").splitlines()]
    text = TOKEN.sub("[redacted]", "\n".join(lines)).strip()
    return text if len(text) <= LOG_TAIL else "…" + text[-(LOG_TAIL - 1):]


def fenced(text):
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}\n{text}\n{fence}"


def plain(text, limit=200):
    """A name GitHub or a project wrote (a check, a job, a step), as one plain line: no markup, mentions or #refs."""
    one = re.sub(r"\s+", " ", str(text or "")).strip()[:limit]
    one = one.replace("<", "&lt;").replace(">", "&gt;").replace("`", "'")
    return re.sub(r"#(?=[0-9])", "#​", re.sub(r"@(?=[A-Za-z0-9])", "@​", one))


def report(head, failures, states):
    """What failed, where, and the end of each failed job's log."""
    failed = [n for n, s in states.items() if s == "fail"]
    lines = [f"**CI failed on `{head[:7]}`.** {len(failed)} of the {len(states)} checks that decide failed: "
             + ", ".join(f"`{plain(n, 80)}`" for n in failed) + "."]
    for f in failures[:MAX_FAILURES]:
        where = f"job `{plain(f.get('job'), 80)}`" + (f", step `{plain(f.get('step'), 80)}`" if f.get("step") else "")
        lines += ["", f"- **{plain(f.get('name'), 80)}** ({plain(f.get('conclusion'), 30)}): {where}."
                  + (f" [Log]({f['url']})" if str(f.get("url") or "").startswith("https://") else "")]
        if f.get("log"):
            lines += ["", "<details><summary>The end of its log</summary>", "", fenced(scrub(f["log"])), "",
                      "</details>"]
    if len(failures) > MAX_FAILURES:
        lines += ["", f"_{len(failures) - MAX_FAILURES} more failed jobs aren't shown._"]
    return "\n".join(lines)


ACTION_TEXT = {
    "ready": "**CI passed on `{short}`:** every check that decides is green, so the factory marked this PR ready for "
             "review.",
    "wait": "**Waiting for CI on `{short}`:** {why_checks} The factory marks this draft ready once they pass. If CI skips "
            "draft PRs, mark it ready yourself and CI runs then; the factory still reports a failure.",
    "report": "The factory didn't finish this head (it waits on you, or a run is still working on it), so it only "
              "reports the failure.",
    "rerun": "**Re-running the failed jobs once:** the failure looks like the runner's or the network's, not this PR's "
             "code. A second failure at this head goes to a CI fix.",
    "revise": "**The factory is fixing it:** a CI-fix revision of this PR started (CI fix {n} of {limit}). It changes "
              "only what this PR's own code or tests broke, and CI runs again on its push.",
    "escalate": "**Needs you:** {why} {waits}",
}
# What an escalated PR waits for: a draft stays one, and a PR already ready for review (CI went red after the factory
# handed it over: a re-run, a later check) waits as it is.
WAITS = {True: "The PR stays a draft until you decide: fix it, ask for a revision, or mark it ready.",
         False: "It waits for you to decide: fix it, ask for a revision, or take it as it is."}


def comment(decision, run_url):
    action, head = decision["action"], decision["head"]
    line = markers.marker(MARKER, {"v": 1, "head": head, "action": action, "run": int(decision["run"])})
    why = {"also_on_default": "the same check fails on the default branch too, so it isn't this PR's to fix.",
           "limit": f"the factory has tried {decision.get('fixes', 0)} CI fixes on this PR (the limit is "
                    f"{decision.get('limit')}) and CI still fails."}.get(decision.get("escalate_why", ""), "")
    missing = [n for n, s in (decision.get("states") or {}).items() if s in ("skipped", "missing")]
    why_checks = ("these checks never ran on it: " + ", ".join(f"`{plain(n, 80)}`" for n in missing[:10]) + "."
                  if missing else "no check ran on it.")
    text = ACTION_TEXT[action].format(short=head[:7], n=decision.get("fixes", 0) + 1, limit=decision.get("limit"),
                                      why=why, why_checks=why_checks, waits=WAITS[decision.get("draft", True) is not False])
    parts = [line, ""]
    if action in ("report", "rerun", "revise", "escalate"):
        parts += [decision.get("report") or f"**CI failed on `{head[:7]}`.**", ""]
    parts += [text, "", f"<sub>factory ci · [run]({run_url})</sub>"]
    body = "\n".join(parts) + "\n"
    if len(body.encode()) > markers.MAX_POST:
        body = "\n".join([line, "", f"**CI failed on `{head[:7]}`** (the report is too long to post: see the run).",
                          "", text, "", f"<sub>factory ci · [run]({run_url})</sub>"]) + "\n"
    return body


# --- GitHub --------------------------------------------------------------------------------------------------------

def gh(args, token=None, text=False):
    env = {**os.environ, **({"GH_TOKEN": token} if token else {})}
    r = subprocess.run(["gh", *args], capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise Failed(f"gh {' '.join(args[:3])}: {r.stderr.strip()[:300]}")
    return r.stdout if text else json_lines.parse(r.stdout)


class GitHub:
    def __init__(self, repo):
        self.repo, self._runs = repo, {}

    def pr(self, n):
        return gh(["api", f"repos/{self.repo}/pulls/{n}", "--jq",
                   "{number, state, draft, node_id, head: {sha: .head.sha, ref: .head.ref, repo: .head.repo.full_name}, "
                   "base: .base.ref, user: .user.id}"])[0]

    def open_pr_for(self, branch):
        owner = self.repo.split("/")[0]
        got = gh(["api", f"repos/{self.repo}/pulls?state=open&head={owner}:{branch}", "--jq", ".[] | .number"])
        return got[0] if len(got) == 1 else None

    def comments(self, n):
        return gh(["api", f"repos/{self.repo}/issues/{n}/comments", "--paginate", "--jq",
                   ".[] | {id, created_at, body, user: {id: .user.id, type: .user.type}}"])

    def required(self, branch):
        """The branch's required checks: its rulesets' (rules for a branch, read access) and its branch protection's
        contexts (the branch's own protection summary, which read access shows)."""
        found = set()
        for rule in gh(["api", f"repos/{self.repo}/rules/branches/{branch}", "--paginate", "--jq", ".[]"]):
            if rule.get("type") == "required_status_checks":
                found |= {c.get("context") for c in (rule.get("parameters") or {}).get("required_status_checks") or []}
        for ctx in gh(["api", f"repos/{self.repo}/branches/{branch}", "--jq",
                       ".protection.required_status_checks.contexts // [] | .[]"]):
            found.add(ctx)
        return {c for c in found if c}

    def check_runs(self, ref):
        return gh(["api", f"repos/{self.repo}/commits/{ref}/check-runs?per_page=100", "--paginate", "--jq",
                   ".check_runs[] | {id, name, status, conclusion, started_at, details_url, html_url}"])

    def statuses(self, ref):
        return gh(["api", f"repos/{self.repo}/commits/{ref}/status", "--jq",
                   ".statuses[] | {context, state, updated_at, target_url}"])

    def runs(self, sha):
        """The workflow runs at sha, the factory's own aside (each run's newest attempt)."""
        if sha not in self._runs:
            runs = gh(["api", f"repos/{self.repo}/actions/runs?head_sha={sha}&per_page=100", "--jq",
                       ".workflow_runs[] | {id, name, status, conclusion}"])
            self._runs[sha] = [r for r in runs if not str(r.get("name") or "").startswith("factory-")]
        return self._runs[sha]

    def running(self, sha):
        """Whether a workflow run at sha, the factory's own aside, hasn't finished."""
        return any(r.get("status") != "completed" for r in self.runs(sha))

    def cancelled(self, sha):
        """The ids of the workflow runs at sha that were cancelled, the factory's own aside."""
        return {r.get("id") for r in self.runs(sha) if r.get("conclusion") == "cancelled"}

    def failure(self, run):
        """A failed check run's job, its failed step and the end of its log (GitHub Actions' jobs only)."""
        out = {"name": run.get("name"), "conclusion": run.get("conclusion"),
               "url": run.get("html_url") or run.get("details_url") or ""}
        m = JOB_URL.search(str(run.get("details_url") or run.get("html_url") or ""))
        if not m:
            return out
        job = gh(["api", f"repos/{self.repo}/actions/jobs/{m.group(2)}", "--jq",
                  "{name, conclusion, workflow_name, steps: [.steps[]? | select(.conclusion == \"failure\") | .name]}"])[0]
        out.update({"run": int(m.group(1)), "job": job.get("name"), "step": (job.get("steps") or [None])[0],
                    "conclusion": job.get("conclusion") or out["conclusion"], "workflow": job.get("workflow_name") or ""})
        try:
            log = gh(["run", "view", m.group(1), "--job", m.group(2), "--log-failed", "-R", self.repo], text=True)
            out["log"] = to_the_error(log)[-(LOG_TAIL * 4):]
        except Failed:
            out["log"] = ""
        return out


def look(github, pr_arg, trigger, head_branch, default, run_id, app_id, limit):
    """The decision, as a dict: what CI says at the PR's head, and what to do."""
    base = {"run": run_id, "action": None}
    pr = int(pr_arg) if str(pr_arg or "").isdigit() else None
    if pr is None:
        if not BRANCH.fullmatch(head_branch or ""):
            return {**base, "why": f"{head_branch or 'no branch'} isn't a factory code PR's branch"}
        pr = github.open_pr_for(head_branch)
        if pr is None:
            return {**base, "why": f"no open PR from {head_branch}"}
    p = github.pr(pr)
    m = BRANCH.fullmatch(p["head"]["ref"] or "")
    if (not m or p["state"] != "open" or p["head"]["repo"] != github.repo or p["user"] != app_id
            or p["base"] != default):
        return {**base, "pr": pr, "why": f"#{pr} isn't an open factory code PR into {default}"}
    issue, head = int(m.group(1)), p["head"]["sha"]
    pr_comments, issue_comments = github.comments(pr), github.comments(issue)
    ready = unfinished_records.head_ready(issue_comments + pr_comments, app_id, pr, head)
    runs = github.check_runs(head)
    states = check_states(github.required(default), runs, github.statuses(head))
    v = verdict(states, github.running(head), trigger)
    done = acted(marks(pr_comments, app_id, head))
    fixes = ci_fixes(pr_comments, app_id)
    failures, infra, also = [], False, False
    if v == "red":
        by_name, causes, cancelled = {}, {}, {}
        for r in sorted(runs, key=lambda r: (r.get("started_at") or "", r.get("id") or 0)):
            if r.get("status") != "completed":
                continue
            if states.get(r.get("name")) == "fail":
                by_name[r["name"]] = r
            elif r.get("conclusion") in ("failure", "timed_out", "startup_failure"):
                causes[r["name"]] = r
            elif r.get("conclusion") == "cancelled":
                cancelled[r["name"]] = r

        def jobs(rs):
            """Each run's failure, leaving out the factory's own workflows' jobs."""
            return [f for f in (github.failure(r) for r in list(rs.values())[:MAX_FAILURES * 2])
                    if not str(f.get("workflow") or "").startswith("factory-")]
        # The jobs that failed beside a deciding check come first: a project's one required check is often an
        # aggregate of its other jobs (a ci-ok), whose log says only that another job failed. A job cancelled beside
        # a failure (a matrix's fail-fast) isn't one of them, but when nothing else failed, the cancelled jobs are
        # the cause: the run was cancelled, and an aggregate that runs under always() failed after it.
        found = jobs(causes) or jobs(cancelled)
        failures = (found + [github.failure(r) for r in by_name.values()])[:MAX_FAILURES * 2]
        failures += [{"name": n, "conclusion": "failure"} for n, s in states.items()
                     if s == "fail" and n not in by_name]
        # The runner's or the network's failure: a failed job whose run was cancelled from outside, or any one failed
        # job (beside the deciding checks when there are any) that never ran its steps or whose log says so. An
        # aggregate's own failure only follows from the jobs it needs, and aggregates nest (a job that checks its
        # shards, under always(), then the one required check), so no aggregate's failure can clear it. A real
        # failure beside a runner's gets the one re-run first, and is acted on when it stays.
        cancelled_runs = github.cancelled(head)
        infra = (any(f.get("run") in cancelled_runs for f in failures)
                 or any(is_infra([f]) for f in (found or failures)))
        default_states = check_states(set(n for n, s in states.items() if s == "fail"), github.check_runs(default),
                                      github.statuses(default))
        also = any(s == "fail" for s in default_states.values())
    action, why = decide(v, ready, bool(p["draft"]), done, fixes, limit, infra, also)
    out = {**base, "pr": pr, "issue": issue, "head": head, "draft": bool(p["draft"]), "ready": ready, "verdict": v,
           "states": states, "action": action, "why": why, "fixes": fixes, "limit": limit}
    if action == "escalate":
        out["escalate_why"] = "also_on_default" if also else "limit"
    if v == "red":
        out["report"] = report(head, failures, states)
        out["failures"] = [{k: (scrub(f[k]) if k == "log" else f[k]) for k in
                            ("name", "conclusion", "job", "step", "url", "run", "log") if f.get(k) not in (None, "")}
                           for f in failures]
    return out


def post(github, decision, app_id, run_url, default):
    """Do the decision's action, when the PR is where the decision found it and the head hasn't been acted on since."""
    action, pr, head = decision.get("action"), decision.get("pr"), decision.get("head")
    if action is None:
        return "nothing to do"
    p = github.pr(pr)
    if p["state"] != "open" or p["head"]["sha"] != head:
        return f"#{pr} moved since CI was read: nothing done"
    if action in acted(marks(github.comments(pr), app_id, head)):
        return f"#{pr}'s head was {action} already: nothing done"
    # A halt (factory:stop or factory:pause) stops the factory on the issue: nothing is done, and CI's next run, or
    # the writer that carries the work on, reads it again.
    halted = subprocess.run([sys.executable, "-I", str(HERE / "halt.py"), "halted", str(decision["issue"])],
                            capture_output=True, text=True).returncode
    if halted == 0:
        return f"#{decision['issue']} is halted: nothing done"
    if halted != 1:
        raise Failed(f"whether #{decision['issue']} is halted isn't known")
    if action == "ready":
        if not p["draft"]:
            return f"#{pr} is ready already"
        gh(["api", "graphql", "-f", "query=mutation($id: ID!) { markPullRequestReadyForReview(input: {pullRequestId: "
            "$id}) { pullRequest { isDraft } } }", "-f", f"id={p['node_id']}"], token=os.environ.get("READY_TOKEN"))
    elif action == "rerun":
        for run in sorted({f["run"] for f in decision.get("failures") or [] if isinstance(f.get("run"), int)}):
            gh(["run", "rerun", str(run), "--failed", "-R", github.repo], token=os.environ.get("ACTIONS_TOKEN"),
               text=True)
    elif action == "revise":
        gh(["workflow", "run", "factory-revise.yml", "--ref", default, "-f", f"pr={pr}", "-f", "requester=factory-ci",
            "-f", f"ci_run={decision['run']}", "-f", f"ci_head={head}"], token=os.environ.get("ACTIONS_TOKEN"),
           text=True)
    elif action == "escalate":
        gh(["api", f"repos/{github.repo}/issues/{pr}/labels", "-f", "labels[]=factory:escalated"], text=True)
    body = comment(decision, run_url)
    r = subprocess.run(["gh", "api", f"repos/{github.repo}/issues/{pr}/comments", "-F", "body=@-"], input=body,
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise Failed(f"commenting on #{pr}: {r.stderr.strip()[:300]}")
    return f"#{pr}: {action}"


def stopped_comment(result, head, run, run_url):
    """A CI fix that stopped: why, the serious findings, and that the PR waits on CD."""
    def one(text, limit=500):
        return plain(text, limit)
    lines = [markers.marker(MARKER, {"v": 1, "head": head, "action": "escalate", "run": run}), "",
             f"**The CI fix stopped without a change** ({one(result.get('status'), 20)}): "
             f"{one(result.get('reason') or result.get('summary') or 'no reason given')}"]
    serious = [f for f in result.get("findings") or [] if isinstance(f, dict) and f.get("severity") in ("critical", "major")]
    if serious:
        lines += [""] + [f"- **{one(f.get('severity'), 10).capitalize()}** at {one(f.get('location'), 200)}: "
                         f"{one(f.get('summary'))}" for f in serious[:10]]
        if len(serious) > 10:
            lines.append(f"- And {len(serious) - 10} more, in the result in this run's revise-result artifact (30 days).")
    # The external review a CI fix had once its rounds ran out: nothing is pushed, so this comment is where CD reads it.
    import external_review  # noqa: E402 -- only a stopped fix needs it
    reviewed = external_review.notice(os.environ.get("EXTERNAL_REVIEW", ""), result.get("external_review"))[0]
    if reviewed:
        lines += ["", reviewed]
    # True of a draft and of a PR already ready for review alike: a CI fix also runs on one whose CI went red after the
    # factory handed it over.
    lines += ["", "**Needs you:** nothing was pushed, and CI still fails on this head. Fix it, ask for a revision, or "
                  "take the PR as it is.", "", f"<sub>factory revise · [run]({run_url})</sub>"]
    return "\n".join(lines) + "\n"


def main(argv):
    if len(argv) == 2 and argv[0] == "stopped":
        head, run = os.environ.get("CI_HEAD", ""), int(os.environ.get("GITHUB_RUN_ID") or 0)
        if not SHA.fullmatch(head) or run <= 0:
            raise SystemExit("::error::ci_result.py stopped needs CI_HEAD and GITHUB_RUN_ID")
        result = json.loads(pathlib.Path(argv[1]).read_text())
        sys.stdout.write(stopped_comment(result if isinstance(result, dict) else {}, head, run,
                                         os.environ.get("RUN_URL", "")))
        return 0
    repo = os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY", "")
    cfg = factory_settings.load()
    # The workflow renders limits.ci_fixes into CI_FIXES; the settings give it when run by hand.
    fixes = os.environ.get("CI_FIXES", "")
    app_id = int(cfg["app"]["user_id"])
    limit = int(fixes) if fixes.isdigit() else int((cfg.get("limits") or {}).get("ci_fixes", 2))
    default, run_id = os.environ.get("DEFAULT_BRANCH", ""), int(os.environ.get("RUN_ID") or 0)
    if not repo or not default or run_id <= 0:
        raise SystemExit("::error::ci_result.py needs GH_REPO, DEFAULT_BRANCH and RUN_ID")
    github = GitHub(repo)
    if len(argv) == 3 and argv[0] == "look":
        out = pathlib.Path(argv[2])
        out.mkdir(parents=True, exist_ok=True)
        decision = look(github, argv[1], os.environ.get("TRIGGER", "run"), os.environ.get("HEAD_BRANCH", ""), default,
                        run_id, app_id, limit)
        (out / "decision.json").write_text(json.dumps(decision))
        if decision.get("verdict") == "red":
            (out / "ci-report.json").write_text(json.dumps(
                {k: decision[k] for k in ("pr", "issue", "head", "states", "failures") if k in decision}))
        print(f"action={decision.get('action') or ''}")
        print(f"pr={decision.get('pr') or ''}")
        print(f"head={decision.get('head') or ''}")
        print(f"ci: {decision.get('verdict', '-')}, {decision.get('action') or 'nothing'}: {decision.get('why', '')}",
              file=sys.stderr)
        return 0
    if len(argv) == 2 and argv[0] == "post":
        decision = json.loads(pathlib.Path(argv[1]).read_text())
        print(post(github, decision, app_id, os.environ.get("RUN_URL", ""), default))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Failed as e:
        print(f"::error::ci_result.py: {e}", file=sys.stderr)
        sys.exit(2)
