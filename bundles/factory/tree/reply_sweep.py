"""The reply handler's hourly sweep (z-sdlc's design for v4.0.0, Part 1, § The handler: schedule). Each stage's drain
hands CD's waiting replies to the handler when the stage's run ends; the sweep frees what no drain will:
- **Replies with nothing coming:** an item with CD's replies pending and no run of its working gets the handler
  dispatched for it (a run that never reached its drain job, a failed classifier on an item with no run coming).
- **A stranded claim:** a claim whose action starts a run (continue starts factory-resume.yml), older than
  STRANDED_MINUTES and younger than CLAIM_HOURS, that no run cites and nothing released: act died between the claim
  and its dispatch. Its replies are released, so the next pass acts on them.
- **A claim whose run failed or was cancelled** is released the same way, once. When its replies were released
  before (their second try), it isn't: resume's own failure report already told CD.
- **The replies runner:** a classify job queued over QUEUED_MINUTES gets one notice on its item, that the general
  tier's replies runner isn't taking work. GitHub cancels it after 24 hours queued, and notice skips a cancelled run.

- **A finished draft CI never looked at:** a draft code PR whose head the factory finished over CI_SILENT_MINUTES ago, with
  nothing said about CI there. factory-ci.yml hears of a CI run that ends, so one that never started would leave the draft
  waiting in silence: it's asked to look, and says so on the PR.

Usage: python3 -I reply_sweep.py
  Prints what it did, one JSON line each. Exit 2 when GitHub can't be read; one item that can't be read is logged
  and skipped, so it never stops the rest.
       python3 -I reply_sweep.py releases <read.json>
  The release check for one item (reply_state.py read's output), which every handler pass runs too: the claims to
  release, as [{"claim", "why"}]. Reads only.
Environment: GH_TOKEN (the job's: reads, and dispatches with actions: write), APP_TOKEN (the App's issues token, for
releases and notices), GH_REPO or GITHUB_REPOSITORY, RUN_URL, DEFAULT_BRANCH.
"""

import datetime as dt
import json
import os
import pathlib
import re
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import ci_result  # noqa: E402
import reply_act  # noqa: E402
import reply_state  # noqa: E402
import stages  # noqa: E402
import unfinished  # noqa: E402
import wait_notice  # noqa: E402

STRANDED_MINUTES = 15
QUEUED_MINUTES = 15
CI_SILENT_MINUTES = 60
# Only claims this recent are checked: the runs read are this window's (runs_since()), and a claim whose run can't
# be seen must never read as stranded.
# Two days: a job no runner takes is cancelled by GitHub after 24 hours queued, and only then can its claim be released.
CLAIM_HOURS = 48
# An action whose claim starts a run, and the workflows that run, whose titles cite the claim as `claim-<id>`.
# continue on a conflicted PR's row starts its resolve, in the PR's revise workflow.
STARTS = {"continue": ("factory-resume.yml", "factory-release.yml", "factory-revise.yml", "factory-revise-doc.yml"),
          "revise": ("factory-revise.yml", "factory-revise-doc.yml")}
CLAIM_IN_TITLE = re.compile(r"\bclaim-([1-9][0-9]*)\b")
FAILED = {"failure", "cancelled", "timed_out", "startup_failure"}
REPLY_TITLE = re.compile(r"^factory-reply: ((?:pr-)?[1-9][0-9]*)\b")
WAITING_TEXT = ("The factory hasn't started reading your reply: its replies runner (the general tier's) isn't taking "
                "work. It's read as soon as the runner is back; GitHub drops a job queued for a day, and the next "
                "sweep starts it again.")


def iso(value):
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def ci_silent(pr, comments, app_id, now):
    """Whether a draft's head was finished clean over CI_SILENT_MINUTES ago with nothing said of CI there since: neither
    handed over nor reported. comments: the PR's and its issue's."""
    if not pr.get("draft") or not unfinished.head_ready(comments, app_id, pr["number"], pr["head"]) \
            or ci_result.marks(comments, app_id, pr["head"]):
        return False
    said = [c["created_at"] for c in comments if c.get("created_at")
            and (unfinished.markers.read(c, unfinished.STOPPED, app_id) or {}).get("head") == pr["head"]]
    return bool(said) and minutes_since(max(said), now) >= CI_SILENT_MINUTES


def minutes_since(value, now):
    return (now - iso(value)).total_seconds() / 60


def due(read):
    """Whether the handler should run for an item: CD's replies wait, and no run of the item's works to drain them."""
    return read.get("item") is not None and bool(read["pending"]) and not read["state"]["working"]


def to_release(claims, cited, now):
    """The claims the sweep releases: [(claim id, why)]. cited maps a claim's ID to the runs citing it, each
    {status, conclusion}."""
    out = []
    for c in claims:
        # A claim needs a run when its action starts one (cited in the run's title), or when it names what it
        # dispatched (a carry-on's, whose workflow's title can't cite it).
        # A revision's receipt (done) was posted by the run that did the work: no run cites it, and it's never released.
        if c["released"] or c.get("done") or not c.get("created_at") \
                or (c["action"] not in STARTS and not c.get("dispatches")):
            continue
        age = minutes_since(c["created_at"], now)
        if age < STRANDED_MINUTES or age > CLAIM_HOURS * 60:
            continue
        runs = cited.get(c["id"], [])
        if not runs:
            out.append((c["id"], "stranded"))
        elif (all(r.get("status") == "completed" and r.get("conclusion") in FAILED for r in runs) and not c["again"]
              # A gate run fails when CD rejects it: the request was made, which is what the reply asked for.
              and (c.get("dispatches") or {}).get("workflow") != "factory-gate.yml"):
            out.append((c["id"], "its run failed"))
    return out


def stuck_classifiers(jobs_by_run, now):
    """The items whose classify job has been queued over QUEUED_MINUTES: {item: run id}."""
    out = {}
    for run, (title, jobs) in jobs_by_run.items():
        m = REPLY_TITLE.match(title or "")
        if not m:
            continue
        for job in jobs:
            if job.get("name") == "classify" and job.get("status") == "queued" and job.get("created_at") \
                    and minutes_since(job["created_at"], now) >= QUEUED_MINUTES:
                out[m.group(1)] = run
    return out




def eligible(claims, now):
    """The claims in the release window: unreleased, older than STRANDED_MINUTES, younger than CLAIM_HOURS."""
    return [c for c in claims if not c.get("released") and c.get("created_at")
            and STRANDED_MINUTES <= minutes_since(c["created_at"], now) <= CLAIM_HOURS * 60]


def runs_since(repo, workflow, now):
    """A workflow's dispatched runs created in the release window (and the hour before it), every page: a claim that
    can be released is younger than CLAIM_HOURS, and the run it started was dispatched after it, so none of them is
    missed however many runs came since (the newest 100 alone could leave a busy workflow's run out, and its claim
    read as stranded). Only dispatches: a label's runs, every one a workflow skips, never cite a claim."""
    since = (now - dt.timedelta(hours=CLAIM_HOURS + 1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return reply_state.gh_lines(
        "api", "--paginate",
        f"repos/{repo}/actions/workflows/{workflow}/runs?per_page=100&event=workflow_dispatch&created=%3E%3D{since}",
        "--jq", ".workflow_runs[] | {display_title, status, conclusion, created_at}")


def dispatched(repo, claims, now=None):
    """The runs a carry-on claim dispatched ({claim: [...]}): its workflow's runs for its item, created at or after
    the claim. Read only for claims in the release window, each workflow's runs once."""
    now = now or dt.datetime.now(dt.timezone.utc)
    want = [c for c in eligible(claims, now) if c.get("dispatches")]
    runs_of, out = {}, {}
    registry = stages.load()
    for c in want:
        wf = c["dispatches"]["workflow"]
        if wf not in runs_of:
            runs_of[wf] = runs_since(repo, wf, now)
        for run in runs_of[wf]:
            hit = stages.match_title(run.get("display_title") or "", registry)
            if hit and hit[0] == wf and hit[2] == c["dispatches"]["item"] and run["created_at"] >= c["created_at"]:
                out.setdefault(c["id"], []).append(run)
    return out


def cited(repo, claims=(), now=None):
    """The runs that cite each claim ({claim: [{display_title, status, conclusion}]}): in their titles, from every run
    of each workflow a claim starts in the release window (runs_since()); and what a carry-on claim dispatched (dispatched(), at `now`, the time
    the release check then uses too: a claim that came of age between the two would read as stranded unlooked)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    out = dict(dispatched(repo, claims, now)) if claims else {}
    for workflow in sorted({w for ws in STARTS.values() for w in ws}):
        for run in runs_since(repo, workflow, now):
            m = CLAIM_IN_TITLE.search(run.get("display_title") or "")
            if m:
                out.setdefault(int(m.group(1)), []).append(run)
    return out


def item_releases(read, cited_runs, now=None):
    """An item's own release check, which every pass of the reply handler runs (CD, 2026-12-15): the sweep is hourly
    only when GitHub starts schedules on time. [{"claim", "why"}] for reply_state.py read's output."""
    if read.get("item") is None:
        return []
    now = now or dt.datetime.now(dt.timezone.utc)
    return [{"claim": c, "why": why} for c, why in to_release(read["claims"], cited_runs, now)]


class Sweep:
    def __init__(self, repo, run_url="", default_branch="main"):
        self.repo = repo
        self.act_gh = reply_act.GitHub(repo, run_url, default_branch)
        self.read_gh = reply_state.CachedGitHub(repo)
        self.app_id = reply_act.app_id()

    def items(self):
        """The items a reply could be waiting on, as the handler's keys: the open issues with a factory label, those
        with an open factory PR (an issue whose plan PR is open has no state label), the App's weekly improve reports
        (they carry no label: their report marker opens the body), and the release PRs (pr-<n>, items of their own).
        From the two lists the sweep reads anyway: no call of its own. reply_state.read decides what's the factory's.
        Not an issue the App triaged that has since lost its label and has no open PR: finding one would read every
        open issue's comments."""
        issues = reply_state.gh_lines(
            "api", "--paginate", f"repos/{self.repo}/issues?state=open&per_page=100",
            "--jq", ".[] | select(.pull_request == null) "
                    "| select(any(.labels[]; .name | startswith(\"factory:\")) or "
                    f"(.user.id == {self.app_id} and ((.body // \"\") | startswith(\"<!-- factory-improve: \")))) "
                    "| .number")
        self.read_gh.issue_prs(0)  # reads the open PRs once
        hits = [(p, reply_state.branch_kind(p["ref"])) for p in self.read_gh._pulls or [] if p["repo"] == self.repo]
        with_prs = {hit[0] for _, hit in hits if hit and hit[0] != "release"}
        releases = sorted((p["number"] for p, hit in hits if hit and hit[0] == "release"), reverse=True)
        return [str(n) for n in sorted(set(issues) | with_prs, reverse=True)] + [f"pr-{n}" for n in releases]

    def cited(self):
        return cited(self.repo)


    def queued_replies(self):
        out = {}
        for run in reply_state.gh_lines(
                "api", f"repos/{self.repo}/actions/workflows/factory-reply.yml/runs?status=queued&per_page=100",
                "--jq", ".workflow_runs[] | {id, display_title}") + reply_state.gh_lines(
                "api", f"repos/{self.repo}/actions/workflows/factory-reply.yml/runs?status=in_progress&per_page=100",
                "--jq", ".workflow_runs[] | {id, display_title}"):
            jobs = reply_state.gh_lines("api", f"repos/{self.repo}/actions/runs/{run['id']}/jobs",
                                        "--jq", ".jobs[] | {name, status, created_at}")
            out[run["id"]] = (run["display_title"], jobs)
        return out

    def silent_drafts(self, item, now):
        """The item's draft code PRs whose finished head CI never answered (ci_silent)."""
        if item.get("issue") is None:
            return []
        drafts = [p for p in self.read_gh.issue_prs(item["issue"])
                  if p["kind"] == "impl" and p.get("draft") and p.get("author") == self.app_id]
        there = self.read_gh.comments(item["issue"]) if drafts else []
        return [p["number"] for p in drafts if ci_silent(p, there + self.read_gh.comments(p["number"]), self.app_id, now)]

    def run(self, now=None):
        now = now or dt.datetime.now(dt.timezone.utc)
        log = []
        cited = self.cited()
        stuck = stuck_classifiers(self.queued_replies(), now)
        for key in self.items():
            try:
                read = reply_state.read(self.read_gh, key, self.app_id)
            except (reply_state.Failed, ValueError, KeyError) as e:
                log.append({"item": key, "skipped": str(e)[:200]})
                continue
            if read.get("item") is None:
                continue
            # A release PR is an item of its own, with no issue: its releases go on the PR.
            issue = read["item"]["issue"] or int(key.removeprefix("pr-"))
            try:
                # Not under a halt, where the look does nothing and leaves nothing to say it looked: every sweep would ask.
                for pr in [] if read["state"].get("halted") else self.silent_drafts(read["item"], now):
                    self.act_gh.dispatch("factory-ci.yml", {"pr": str(pr), "late": "true"})
                    log.append({"item": key, "ci": "never looked at", "pr": pr})
            except (reply_state.Failed, reply_act.Failed) as e:
                log.append({"item": key, "ci": str(e)[:200]})
            try:
                carried = dispatched(self.repo, read["claims"], now)
            except reply_state.Failed as e:
                log.append({"item": key, "skipped": str(e)[:200]})
                continue
            cutoff = read["cutoff"]
            for claim, why in to_release(read["claims"], {**cited, **carried}, now):
                cid = reply_act.post(self.act_gh, issue, {"from": cutoff, "release": claim},
                                     reply_act.RELEASE_TEXT[why])
                log.append({"item": key, "released": claim, "why": why, "comment": cid})
                read = None
            if key in stuck:
                words = [(r["kind"], r["id"]) for r in (read or {}).get("pending", [])]
                if words:
                    # With the run that waits, linked (nothing waits in silence, CD, 2026-12-15).
                    url = wait_notice.run_url(self.repo, stuck[key])
                    cid = reply_act.notice(self.act_gh, key, words, field="waiting",
                                           text=WAITING_TEXT + f" [The run that waits]({url}).")
                    log.append({"item": key, "runner": "queued", "notice": cid})
                continue
            if read is None:
                # A release just put replies back: the handler reads the item fresh.
                self.act_gh.dispatch("factory-reply.yml", {"item": key, "source": "sweep"})
                log.append({"item": key, "dispatched": "after a release"})
            elif due(read):
                self.act_gh.dispatch("factory-reply.yml", {"item": key, "source": "sweep"})
                log.append({"item": key, "dispatched": len(read["pending"])})
        return log


def main(argv):
    repo = os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY") or ""
    if argv[:1] == ["releases"] and len(argv) == 2 and "/" in repo:
        try:
            read = json.loads(pathlib.Path(argv[1]).read_text())
            now = dt.datetime.now(dt.timezone.utc)
            print(json.dumps(item_releases(read, cited(repo, read["claims"], now), now) if read.get("claims") else []))
            return 0
        except (reply_state.Failed, KeyError, ValueError, OSError) as e:
            print(f"::error::reply_sweep.py releases: {e}", file=sys.stderr)
            return 2
    if argv or "/" not in repo:
        print(__doc__.split("\n\n")[-2], file=sys.stderr)
        return 2
    try:
        for line in Sweep(repo, os.environ.get("RUN_URL", ""), os.environ.get("DEFAULT_BRANCH") or "main").run():
            print(json.dumps(line))
        return 0
    except (reply_state.Failed, reply_act.Failed, subprocess.SubprocessError, KeyError, ValueError, OSError) as e:
        print(f"::error::reply_sweep.py: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
