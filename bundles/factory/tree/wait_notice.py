"""Nothing waits in silence (CD, 2026-12-15): when one of an item's runs waits on another run, or on a runner, the item
says so once (process/factory.md D1 rule 7). These are the two waits GitHub shows only on its own pages:
- **a turn:** a stage run waiting in its workflow's concurrency group behind another run for the same item. The factory
  runs one stage of an issue at a time (triage, plan and implement share `factory-issue-<n>`) and changes a PR in one
  run at a time (a revision or a resolve: `factory-revise-<pr>`). The waiting run runs no job, so it can't say so
  itself: what dispatched it does (`factory-start.yml`, `factory-release.yml` and `factory-resume.yml` inline;
  `factory-revise-trigger.yml`, whose review path holds no App token, through `factory-waiting.yml`), and the hourly
  sweep says what they didn't, once it has lasted SWEEP_MINUTES.
- **a runner:** a stage's agent job (stages.json's agent_jobs) queued over RUNNER_MINUTES for its self-hosted runner,
  which is busy with other work or offline (the hourly sweep). The reply handler's classifier has its own notice
  (reply_sweep.py).
Each is said in its own comment, as the App, on the run's item (the issue, or the PR a revision changes), with a link
to the waiting run and the one it waits for. Its leading block is a factory-queued marker, which says it once:
{"v": 1, "kind": "turn", "workflow", "item", "run", "behind"} for a turn (once per workflow, item and run ahead: when
GitHub replaces a waiting run with a newer one of the same workflow, it's the same wait, and the notice is edited to
link the newer run), or {"v": 1, "kind": "runner", "workflow", "item", "run", "job", "job_id"} for a runner (once per
queued job: a re-run's job is another). halt.py's notice on a PR uses the marker too (kind halt), as does the plan
run's notice that the issue's plan is already open (kind planned). The reply ledger's
history cutoff passes over these notices (reply_state.only_a_wait), so one never makes a reply CD posted before it
history.

Usage: python3 -I wait_notice.py check <issue n | pr-<n>> [--expect <workflow> --since <time>]
         after a dispatch: the item's runs waiting their turn, each said once. With --expect, it first reads the runs
         again, EXPECT_SECONDS at most, until GitHub lists a run of that workflow for the item created at or after
         --since (the dispatcher's clock just before its dispatch, less SLACK_SECONDS): a dispatched run is listed a
         moment after the dispatch.
       python3 -I wait_notice.py sweep
         every item's turns and runner waits that have lasted SWEEP_MINUTES and RUNNER_MINUTES: the reply handler's
         hourly sweep (factory-reply.yml).
       python3 -I wait_notice.py replaced-by <pr> <run> <attempt>
         print the run whose replacement notice on the PR names that gate run's attempt as the one it cancelled, or
         nothing: factory-gate.yml's report, which then posts no result of its own.
Environment: GH_TOKEN (reads the runs and their jobs: actions read; and the item's comments), APP_TOKEN (the App's
issues and pull-requests token: posts), GH_REPO or GITHUB_REPOSITORY, GITHUB_SERVER_URL, RUN_URL.
Exit 2 when GitHub can't be read or written.
"""

import datetime as dt
import json
import os
import pathlib
import re
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import markers  # noqa: E402
import reply_state  # noqa: E402
import settings as factory_settings  # noqa: E402
import stages  # noqa: E402

# The workflows that take turns, by their concurrency group: one stage of an issue at a time, one revision or resolve of
# a PR at a time (tests/test_wait_notice.py holds this to the rendered workflows' concurrency groups).
TURNS = {"factory-triage.yml": "factory-issue", "factory-plan.yml": "factory-issue",
         "factory-implement.yml": "factory-issue", "factory-revise.yml": "factory-revise",
         "factory-revise-doc.yml": "factory-revise"}
# A run that hasn't started. GitHub holds a run waiting for its concurrency group as pending; a queued one has the group
# and waits for a runner, or waits behind one that's running.
NOT_STARTED = ("pending", "queued", "requested")
# A run that holds its group: running, or waiting for an environment's approval.
HOLDING = ("in_progress", "waiting")
STATUSES = NOT_STARTED + HOLDING
SWEEP_MINUTES = 15
RUNNER_MINUTES = 15
EXPECT_SECONDS = 30
# The dispatcher's clock and GitHub's, both to the second, can disagree by a second or two.
SLACK_SECONDS = 3
TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
# What each run is, in CD's words.
WORDS = {"factory-triage.yml": "triage run", "factory-plan.yml": "planning run",
         "factory-implement.yml": "implementation run", "factory-revise.yml": "revision",
         "factory-revise-doc.yml": "revision", "factory-gate.yml": "gate run", "factory-release.yml": "release run"}


class Failed(Exception):
    """GitHub couldn't be read or written."""


def iso(value):
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def minutes_since(value, now):
    return (now - iso(value)).total_seconds() / 60


def started(run):
    """When a run's latest attempt was asked for: a re-run (a lift's, say) keeps the run's ID and created_at."""
    return run.get("run_started_at") or run.get("created_at") or ""


def run_url(repo, run):
    return f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{repo}/actions/runs/{run}"


def words(workflow, title=""):
    """A run as CD reads it, by its title's claim word for a revise run: claim-resolve is a resolve, claim-none a
    revision CD's review or label asked for, and a claim's ID either one CD's reply asked for (continue on a conflicted
    PR resolves under the claim), so it's said as the run for CD's reply."""
    if workflow in ("factory-revise.yml", "factory-revise-doc.yml"):
        claim = (title or "").rpartition(" claim-")[2]
        if claim == "resolve":
            return "resolve"
        if claim.isdigit():
            return "run for your reply"
    return WORDS.get(workflow, f"`{workflow}` run")


def item_runs(runs, registry):
    """The runs a stage's title names an item in: [{**run, "workflow", "kind", "n"}]."""
    out = []
    for run in runs:
        hit = stages.match_title(run.get("display_title") or "", registry)
        workflow = (run.get("path") or "").rsplit("/", 1)[-1]
        if hit and hit[0] == workflow:
            out.append({**run, "workflow": workflow, "kind": hit[1], "n": hit[2]})
    return out


def turns(runs, registry, now, min_minutes=0, only=None):
    """The runs waiting their turn: [{"run", "behind"}], each a run of item_runs(). A run that hasn't started waits
    behind the run of its concurrency group, for the same item, that holds it: one running (or waiting for an
    approval), else, for a pending run, one that has the group and waits for a runner. Never by creation order alone: a
    re-run keeps its run's created_at. only: (kind, n), one item's."""
    mine = [r for r in item_runs(runs, registry) if r["workflow"] in TURNS]
    out = []
    for r in sorted(mine, key=lambda r: (started(r), r["id"])):
        if r.get("status") not in NOT_STARTED or (only and (r["kind"], r["n"]) != only):
            continue
        if min_minutes and minutes_since(started(r), now) < min_minutes:
            continue
        group = [a for a in mine if a["id"] != r["id"] and TURNS[a["workflow"]] == TURNS[r["workflow"]]
                 and (a["kind"], a["n"]) == (r["kind"], r["n"])]
        holders = [a for a in group if a.get("status") in HOLDING]
        if not holders and r.get("status") == "pending":
            holders = [a for a in group if a.get("status") in ("queued", "requested")]
        if holders:
            out.append({"run": r, "behind": min(holders, key=lambda a: (started(a), a["id"]))})
    return out


# Jobs on a self-hosted runner that aren't agents (stages.json's agent_jobs, which a halt reads): a gate's execute,
# which after CD's approval waits for the production runner.
RUNNER_JOBS = {"factory-gate.yml": {"execute"}}


def runner_waits(runs, jobs_of, registry, now, min_minutes=RUNNER_MINUTES, log=None):
    """The stage runs whose agent job (or RUNNER_JOBS's) has waited over min_minutes for a runner: [{"run", "job"}].
    jobs_of(run id) -> the run's jobs, each {id, name, status, created_at, labels}. A gate's execute waiting for CD's
    approval is waiting, never queued. A run whose jobs can't be read is logged (log) and skipped: it never silences
    the others."""
    out = []
    agents = {wf: set(e.get("agent_jobs") or []) | RUNNER_JOBS.get(wf, set())
              for wf, e in registry["workflows"].items()}
    for r in item_runs(runs, registry):
        if not agents.get(r["workflow"]) or r.get("status") not in ("queued", "in_progress"):
            continue
        try:
            jobs = jobs_of(r["id"])
        except Failed as e:
            if log is not None:
                log.append({"run": r["id"], "skipped": str(e)[:200]})
            continue
        for job in jobs:
            if job.get("name") in agents[r["workflow"]] and job.get("status") == "queued" and job.get("created_at") \
                    and minutes_since(job["created_at"], now) >= min_minutes:
                out.append({"run": r, "job": job})
    return out


def runner_name(job):
    """The runner a job asks for, by its label (the one that isn't self-hosted), or None."""
    labels = [label for label in job.get("labels") or [] if label != "self-hosted"]
    return labels[0] if len(labels) == 1 else None


def where(run):
    """(this item's words, the number a notice goes on) for a run."""
    return ("this issue's" if run["kind"] == "issue" else "this PR's"), run["n"]


def turn_text(repo, wait):
    r, a = wait["run"], wait["behind"]
    whose, _ = where(r)
    why = ("the factory runs one stage of an issue at a time" if TURNS[r["workflow"]] == "factory-issue"
           else "the factory changes a PR in one run at a time")
    state = {"in_progress": "running", "waiting": "waiting for your approval"}.get(a.get("status"), "queued")
    waiting = f"[{words(r['workflow'], r.get('display_title'))}]({run_url(repo, r['id'])})"
    ahead = f"[{words(a['workflow'], a.get('display_title'))}]({run_url(repo, a['id'])})"
    return f"**Waiting:** {whose} {waiting} starts once the {ahead} already {state} on it ends: {why}."


def runner_text(repo, wait, now):
    r, job = wait["run"], wait["job"]
    whose, _ = where(r)
    name = runner_name(job)
    runner = f"a `{name}` runner" if name else "a runner"
    minutes = int(minutes_since(job["created_at"], now))
    return (f"**Waiting for a runner:** {whose} [{words(r['workflow'], r.get('display_title'))}]"
            f"({run_url(repo, r['id'])}) has waited {minutes} minutes for {runner} to take it. One may be busy with "
            f"other work or offline, or its runner group may not allow this workflow. It starts as soon as one takes "
            f"it; GitHub cancels a job that waits a day.")


def key(payload):
    """What a factory-queued marker says once."""
    if payload.get("kind") == "turn":
        return ("turn", payload.get("workflow"), payload.get("item"), payload.get("behind"))
    if payload.get("kind") == "runner":
        # A re-run keeps its run's ID and its jobs' names, never their IDs: a job that waits again is a new wait.
        return ("runner", payload.get("run"), payload.get("job"), payload.get("job_id"))
    return (payload.get("kind"), payload.get("run"))


def turn_marker(wait):
    r = wait["run"]
    return {"v": 1, "kind": "turn", "workflow": r["workflow"], "item": r["n"], "run": r["id"],
            "behind": wait["behind"]["id"]}


def runner_marker(wait):
    r = wait["run"]
    return {"v": 1, "kind": "runner", "workflow": r["workflow"], "item": r["n"], "run": r["id"],
            "job": wait["job"]["name"], **({"job_id": wait["job"]["id"]} if wait["job"].get("id") else {})}


def deferred(repo, runs):
    """The reply handler's acknowledgement while the item's runs work (reply_act.py; runs: reply_state.py's working,
    each {workflow, run, status}): each run, linked, and what ends the wait. A gate run waiting for CD's approval waits
    on CD: approving or rejecting it lets the run go on, and the reply is acted on once it ends."""
    shown = [f"[{words(r['workflow'], r.get('title'))}]({run_url(repo, r['run'])})" for r in runs]
    approval = [s for s, r in zip(shown, runs) if r.get("status") == "waiting"]
    if len(shown) == 1 and approval:
        return (f"The factory's {shown[0]} on this waits for your approval. Approve or reject it there, and I'll act "
                f"on your reply once the run ends.")
    names = shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " and " + shown[-1]
    text = f"I'll act on your reply when the factory's {names} on this {'ends' if len(shown) == 1 else 'end'}."
    if approval:
        text += (f" The {' and the '.join(approval)} {'waits' if len(approval) == 1 else 'wait'} for your approval: "
                 f"approve or reject {'it' if len(approval) == 1 else 'them'} there.")
    return text


class GitHub:
    def __init__(self, repo):
        self.repo = repo
        self.app_id = int(factory_settings.load()["app"]["user_id"])

    def _lines(self, *args):
        try:
            return reply_state.gh_lines(*args)
        except reply_state.Failed as e:
            raise Failed(str(e)) from e

    def runs(self):
        """The repository's runs that haven't finished, each with its latest attempt's start. The statuses are read in
        turn, the way a run moves: one read twice keeps the later status (a holder moving from queued to running)."""
        out = {}
        for status in STATUSES:
            for run in self._lines("api", "--paginate", f"repos/{self.repo}/actions/runs?status={status}&per_page=100",
                                   "--jq", ".workflow_runs[] | {id, display_title, path, status, created_at, "
                                           "run_started_at}"):
                out[run["id"]] = run
        return list(out.values())

    def jobs(self, run):
        return self._lines("api", "--paginate", f"repos/{self.repo}/actions/runs/{run}/jobs?per_page=100",
                           "--jq", ".jobs[] | {id, name, status, created_at, labels}")

    def app_comments(self, number):
        return [c for c in self._lines("api", "--paginate", f"repos/{self.repo}/issues/{number}/comments?per_page=100",
                                       "--jq", f".[] | {{id, created_at, body, {reply_state.USER}}}")
                if reply_state.is_app(c["user"], self.app_id)]

    def _app(self, args):
        # As the App only (D1 rule 4): never the job's token, which would post as github-actions.
        if not os.environ.get("APP_TOKEN"):
            raise Failed("no App token to post with")
        r = subprocess.run(["gh", "api", *args], capture_output=True, text=True,
                           env={**os.environ, "GH_TOKEN": os.environ["APP_TOKEN"]})
        if r.returncode != 0:
            raise Failed(f"gh api {args[0]}: {r.stderr.strip()[:300]}")
        return r.stdout

    def comment(self, number, body):
        return int(self._app([f"repos/{self.repo}/issues/{number}/comments", "-f", f"body={body}", "--jq", ".id"])
                   .strip() or 0)

    def edit(self, comment, body):
        self._app(["-X", "PATCH", f"repos/{self.repo}/issues/comments/{comment}", "-f", f"body={body}", "--jq", ".id"])
        return comment


def said(gh, number):
    """The factory-queued markers already on a number: {key: (comment ID, payload)}, the newest for each key."""
    out = {}
    for c in gh.app_comments(number):
        found = markers.read(c, "queued", gh.app_id)
        if found:
            out[key(found)] = (c["id"], found)
    return out


def post(gh, payload, text, run):
    """The notice, once: nothing when the run's item has one with the same key, unless that one names another run
    (GitHub replaced the waiting run with a newer one), which is edited to name this one. Returns the comment's ID, or
    None."""
    _, number = where(run)
    sub = f" <sub>factory · [run]({os.environ['RUN_URL']})</sub>" if os.environ.get("RUN_URL") else ""
    body = f"{markers.marker('queued', payload)}\n{text}{sub}\n"
    found = said(gh, number).get(key(payload))
    if found is None:
        return gh.comment(number, body)
    if found[1].get("run") != payload["run"]:
        return gh.edit(found[0], body)
    return None


def replaced_by(gh, pr, run, attempt):
    """The run that replaced a gate run's attempt, by its replacement notice on the PR (factory-gate.yml's
    prepare: factory-queued, kind replaced, naming the run and attempt it cancelled), or None. Read per comment, the
    App's only (markers.read): a malformed or unversioned marker is no notice, and never hides one next to it."""
    found = None
    for c in gh.app_comments(pr):
        data = markers.read(c, "queued", gh.app_id)
        if data and data.get("kind") == "replaced" and data.get("run") == run and data.get("attempt") == attempt \
                and isinstance(data.get("by"), int) and not isinstance(data.get("by"), bool):
            found = data["by"]
    return found


def parse_item(value):
    """("issue" | "pr", n) for an item key: <n> or pr-<n>."""
    pr = value.startswith("pr-")
    n = value.removeprefix("pr-")
    if not n.isdigit() or int(n) < 1:
        raise ValueError(f"not an item: {value!r}")
    return ("pr" if pr else "issue"), int(n)


def check(gh, item, expect=None, since=None, now=None, sleep=time.sleep, registry=None):
    """After a dispatch: say each of the item's runs that waits its turn. Returns the comments posted or edited."""
    registry = registry or stages.load()
    floor = (iso(since) - dt.timedelta(seconds=SLACK_SECONDS)) if since else None
    deadline = time.monotonic() + EXPECT_SECONDS
    while True:
        runs = gh.runs()
        listed = [r for r in item_runs(runs, registry) if r["workflow"] == expect and (r["kind"], r["n"]) == item
                  and (floor is None or iso(started(r)) >= floor)]
        if expect is None or listed or time.monotonic() >= deadline:
            break
        sleep(5)
    out = []
    for wait in turns(runs, registry, now or dt.datetime.now(dt.timezone.utc), only=item):
        cid = post(gh, turn_marker(wait), turn_text(gh.repo, wait), wait["run"])
        if cid:
            out.append(cid)
    return out


def sweep(gh, now=None, registry=None):
    """Every item's waits that have lasted long enough: what the dispatchers didn't say. A run or item that can't be
    read or written is logged and skipped. Returns the log."""
    registry = registry or stages.load()
    now = now or dt.datetime.now(dt.timezone.utc)
    runs = gh.runs()
    log = []
    found = [(turn_marker(w), turn_text(gh.repo, w), w["run"]) for w in turns(runs, registry, now, SWEEP_MINUTES)]
    found += [(runner_marker(w), runner_text(gh.repo, w, now), w["run"])
              for w in runner_waits(runs, gh.jobs, registry, now, log=log)]
    for payload, text, run in found:
        try:
            cid = post(gh, payload, text, run)
        except Failed as e:
            log.append({"run": run["id"], "skipped": str(e)[:200]})
            continue
        log.append({"run": run["id"], "kind": payload["kind"], "notice": cid})
    return log


def main(argv):
    repo = os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY") or ""
    try:
        if "/" not in repo:
            raise ValueError("no repository (GH_REPO)")
        if argv[:1] == ["check"] and len(argv) in (2, 6) \
                and (len(argv) == 2 or (argv[2] == "--expect" and argv[4] == "--since" and TIME.fullmatch(argv[5]))):
            item = parse_item(argv[1])
            expect, since = (argv[3], argv[5]) if len(argv) == 6 else (None, None)
            if expect is not None and expect not in TURNS:
                raise ValueError(f"not a workflow that takes turns: {expect!r}")
            print(json.dumps({"notices": check(GitHub(repo), item, expect, since)}))
            return 0
        if argv[:1] == ["replaced-by"] and len(argv) == 4 and all(a.isdigit() for a in argv[1:]):
            by = replaced_by(GitHub(repo), int(argv[1]), int(argv[2]), int(argv[3]))
            if by is not None:
                print(by)
            return 0
        if argv == ["sweep"]:
            for line in sweep(GitHub(repo)):
                print(json.dumps(line))
            return 0
    except (Failed, reply_state.Failed) as e:
        print(f"::error::wait_notice.py {argv[0]}: {e}", file=sys.stderr)
        return 2
    except (KeyError, ValueError, OSError) as e:
        print(f"::error::wait_notice.py {argv[0] if argv else ''}: {e}", file=sys.stderr)
        return 2
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
