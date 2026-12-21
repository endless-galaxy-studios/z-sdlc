"""factory:working: the property label that says a factory stage run is at work on an issue or PR right now
(process/factory.md § Labels). A stage's first writer job puts it on when the run goes, the run's clear-working job
takes it off when the run ends however it ended, and the reply handler's hourly sweep puts right what either missed.

The stages that carry it are SETTERS: triage, plan and implement on their issue; revise (a revision, a CI fix, a
resolve) and revise-doc on their PR and its issue. A gate run waits for CD's approval and a release only dispatches,
so neither does. A run is at work when it went (its marking step ran) and isn't ending (its clear-working job hasn't
started), whatever GitHub calls its status: between two jobs it says queued or waiting, not in progress. So a run
queued behind another of the item's runs (none of its jobs has run) and a held start (its marking step is skipped, and
it has no clear-working job) never count.

Usage: python3 -I working.py on [--issue <n>] [--pr <n>]
         the stage's first writer job, once its run goes: the label on the issue and the PR (a PR's issue, from its
         factory branch, when --issue is empty)
       python3 -I working.py off [--issue <n>] [--pr <n>] --finished-run <id>
         the stage's clear-working job: the label off each item no other stage run is at work on (one that's ending
         doesn't count), then the runs read again and the label put back where one started meanwhile (a revise run
         and an issue's stage run are in different concurrency groups, so two can be at work on one issue)
       python3 -I working.py sync
         the hourly sweep: the label off every item no stage run is at work on, closed ones included, and on each open
         item a stage run that went (its marking step ran) and isn't ending is at work on
on and off never fail a stage: what goes wrong is a warning, and they exit 0, since the sweep puts it right. sync
exits 2 when GitHub can't be read.
Environment: GH_TOKEN (the job's token: reads runs, PRs and issues), APP_TOKEN (the App's issues and pull-requests
token: labels are the App's, D1 rule 4), GH_REPO or GITHUB_REPOSITORY.
"""

import argparse
import os
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import json_lines  # noqa: E402
import reply_state  # noqa: E402
import stages  # noqa: E402

LABEL = "factory:working"
SETTERS = ("factory-triage.yml", "factory-plan.yml", "factory-implement.yml", "factory-revise.yml",
           "factory-revise-doc.yml")
# The clear-working job of every setter: once it has started, its run is ending, so neither off nor the sweep counts
# that run as at work.
CLEAR_JOB = "clear-working"
# The step that puts the label on, in the setters' first jobs: it runs only when the run goes.
MARK_STEPS = ("Mark the issue working", "Mark the PR and its issue working")


class Failed(Exception):
    """GitHub couldn't be read or written."""


def issue_of(ref):
    """The issue a factory branch is for, or None (a release PR's branch, or anyone else's)."""
    hit = reply_state.branch_kind(ref)
    return hit[0] if hit and isinstance(hit[0], int) else None


def at_work(runs, pr_refs, registry, finished_run=None):
    """{item: [run ID]}: the issues and PRs the setters' unfinished runs are on, other than finished_run: the runs to
    look at, which live() narrows to those at work. A revise run's PR is on it, and so is its issue. pr_refs: {PR
    number: its head branch} for the open PRs."""
    out = {}
    for run in runs:
        if run.get("id") == finished_run or run.get("status") == "completed":
            continue
        workflow = (run.get("path") or "").rsplit("/", 1)[-1]
        if workflow not in SETTERS:
            continue
        hit = stages.match_title(run.get("display_title") or "", registry)
        if not hit or hit[0] != workflow:
            continue
        _, kind, n = hit
        items = [n]
        if kind == "pr":
            issue = issue_of(pr_refs.get(n))
            if issue:
                items.append(issue)
        for item in items:
            out.setdefault(item, []).append(run["id"])
    return out


class Live:
    """Whether a run is at work (it went and isn't ending), each run's jobs read once."""

    def __init__(self, github):
        self.github, self.jobs = github, {}

    def __call__(self, run_id):
        if run_id not in self.jobs:
            self.jobs[run_id] = self.github.run_jobs(run_id)
        return went(self.jobs[run_id]) and not ending(self.jobs[run_id])

    def items(self, busy):
        """The items of at_work()'s that a live run is on."""
        return {n for n, runs in busy.items() if any(self(r) for r in runs)}


def ending(jobs):
    """Whether a run is ending: its clear-working job has started (in progress or done)."""
    return any(j.get("name") == CLEAR_JOB and j.get("status") in ("in_progress", "completed") for j in jobs)


def went(jobs):
    """Whether a run went: its first job's marking step is running or ran (it's skipped for a held start or a refused
    revision). Running counts: the label goes on inside the step, before GitHub gives the step a conclusion."""
    return any(s.get("name") in MARK_STEPS and (s.get("status") == "in_progress"
                                                or s.get("conclusion") in ("success", "failure"))
               for j in jobs for s in j.get("steps") or [])


def gh(args, token=None):
    env = {**os.environ, "GH_TOKEN": token} if token else None
    r = subprocess.run(["gh", *args], capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise Failed(f"gh {' '.join(args[:3])}: {r.stderr.strip()[:300]}")
    return r.stdout


class GitHub:
    def __init__(self, repo, app_token):
        self.repo, self.app_token = repo, app_token

    def runs(self):
        """The unfinished runs, by every status GitHub gives one: a run between two jobs is queued or waiting."""
        out = []
        for status in reply_state.RUN_STATUSES:
            out += json_lines.parse(gh(["api", "--paginate",
                                        f"repos/{self.repo}/actions/runs?status={status}&per_page=100",
                                        "--jq", ".workflow_runs[] | {id, display_title, path, status}"]))
        return out

    def pr_refs(self):
        """{number: head branch} for the open PRs from this repository."""
        return {p["number"]: p["ref"] for p in json_lines.parse(gh(
            ["api", "--paginate", f"repos/{self.repo}/pulls?state=open&per_page=100",
             "--jq", ".[] | {number, ref: .head.ref, repo: .head.repo.full_name}"])) if p["repo"] == self.repo}

    def pr_ref(self, n):
        return gh(["api", f"repos/{self.repo}/pulls/{n}", "--jq", ".head.ref"]).strip()

    def state(self, n):
        return gh(["api", f"repos/{self.repo}/issues/{n}", "--jq", ".state"]).strip()

    def labelled(self):
        """{number: state} for the issues and PRs that carry the label, closed ones included."""
        return {i["number"]: i["state"] for i in json_lines.parse(gh(
            ["api", "--paginate", f"repos/{self.repo}/issues?labels={LABEL}&state=all&per_page=100",
             "--jq", ".[] | {number, state}"]))}

    def run_jobs(self, run_id):
        """The run's jobs (its latest attempt), each with its status and its steps' names and conclusions."""
        return json_lines.parse(gh(["api", "--paginate", f"repos/{self.repo}/actions/runs/{run_id}/jobs?per_page=100",
                                    "--jq", ".jobs[] | {name, status, steps: [(.steps // [])[] | {name, status, conclusion}]}"]))

    def add(self, n):
        if not self.app_token:
            raise Failed("no App token: labels are the App's")
        gh(["api", f"repos/{self.repo}/issues/{n}/labels", "-f", f"labels[]={LABEL}"], self.app_token)

    def remove(self, n):
        """The label off; one already gone is fine."""
        if not self.app_token:
            raise Failed("no App token: labels are the App's")
        try:
            gh(["api", "-X", "DELETE", f"repos/{self.repo}/issues/{n}/labels/{LABEL}"], self.app_token)
        except Failed as e:
            if "404" not in str(e) and "Not Found" not in str(e):
                raise


def items(github, issue, pr):
    """The issue and the PR, with the PR's issue from its branch when no issue was given."""
    out = [n for n in (issue, pr) if n]
    if pr and not issue:
        found = issue_of(github.pr_ref(pr))
        if found:
            out.append(found)
    return out


def on(github, issue, pr):
    done = []
    for n in items(github, issue, pr):
        github.add(n)
        done.append(n)
    return done


def off(github, issue, pr, finished_run, registry=None):
    """Takes the label off each item no other setter run is at work on; then, from a fresh read, puts it back on one a
    run started on meanwhile. Returns (taken off, put back)."""
    registry = registry or stages.load()
    targets = items(github, issue, pr)
    refs = github.pr_refs()
    # Another run that's ending (its clear-working job has started) doesn't count: counting it would leave the label on
    # once both have ended, each having kept it for the other.
    def on_targets(found):
        # Only the runs on this run's own items: their jobs are all off needs to read.
        return {n: runs for n, runs in found.items() if n in targets}

    busy = Live(github).items(on_targets(at_work(github.runs(), refs, registry, finished_run)))
    taken = []
    for n in targets:
        if n not in busy:
            github.remove(n)
            taken.append(n)
    back = []
    if taken:
        again = Live(github).items(on_targets(at_work(github.runs(), refs, registry, finished_run)))
        for n in taken:
            if n in again:
                github.add(n)
                back.append(n)
    return taken, back


def sync(github, registry=None):
    """The label off every item no setter run is at work on, and on each open item a run that went and isn't ending is
    at work on. Returns (added, removed). The labels are read before the runs: a start that puts the label on after
    that read isn't in it, so it's never taken off here."""
    registry = registry or stages.load()
    have = github.labelled()
    # Only a run that went (a held start puts nothing on) and isn't ending (its clear-working job takes the label off,
    # and putting it back after that would outlive the run).
    refs = github.pr_refs()
    busy = Live(github).items(at_work(github.runs(), refs, registry))
    idle = [n for n, state in sorted(have.items()) if state == "open" and n not in busy]
    if idle:
        # Read again before taking a label off: GitHub's runs are read one status at a time, so a run moving between
        # two (in progress, then queued between two jobs) can be missed by one read.
        again = Live(github).items({n: r for n, r in at_work(github.runs(), refs, registry).items() if n in idle})
        idle = [n for n in idle if n not in again]
    removed = []
    for n, state in sorted(have.items()):
        if state != "open" or n in idle:
            github.remove(n)
            removed.append(n)
    added = []
    for n in sorted(busy):
        if n in have or github.state(n) != "open":
            continue
        github.add(n)
        added.append(n)
    return added, removed


def number(text):
    if text in (None, ""):
        return None
    if not text.isdigit() or text.startswith("0"):
        raise argparse.ArgumentTypeError(f"not an issue or PR number: {text}")
    return int(text)


def main(argv):
    parser = argparse.ArgumentParser(prog="working.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("on", "off", "sync"))
    parser.add_argument("--issue", type=number)
    parser.add_argument("--pr", type=number)
    parser.add_argument("--finished-run", type=number)
    args = parser.parse_args(argv)
    repo = os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY")
    if not repo:
        print("::error::working.py: GH_REPO or GITHUB_REPOSITORY isn't set", file=sys.stderr)
        return 2
    github = GitHub(repo, os.environ.get("APP_TOKEN"))
    if args.command == "sync":
        try:
            added, removed = sync(github)
        except (Failed, ValueError) as e:
            print(f"::error::{LABEL} couldn't be synced: {e}", file=sys.stderr)
            return 2
        print(f"{LABEL}: on {', '.join(f'#{n}' for n in added) or 'nothing'}; "
              f"off {', '.join(f'#{n}' for n in removed) or 'nothing'}")
        return 0
    if not (args.issue or args.pr):
        print(f"::warning::working.py {args.command}: no issue or PR, so nothing to label", file=sys.stderr)
        return 0
    if args.command == "off" and not args.finished_run:
        print("::warning::working.py off: no --finished-run, so the run's own label stays for the sweep", file=sys.stderr)
        return 0
    # Never fails the stage: the hourly sweep puts the label right.
    try:
        if args.command == "on":
            done = on(github, args.issue, args.pr)
            print(f"{LABEL} on {', '.join(f'#{n}' for n in done)}")
        else:
            taken, back = off(github, args.issue, args.pr, args.finished_run)
            print(f"{LABEL} off {', '.join(f'#{n}' for n in taken) or 'nothing (another run is at work)'}"
                  + (f"; back on {', '.join(f'#{n}' for n in back)} (a run started meanwhile)" if back else ""))
    except (Failed, ValueError) as e:
        print(f"::warning::{LABEL} couldn't be {'put on' if args.command == 'on' else 'taken off'}: {e}. "
              "The hourly sweep puts it right.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
