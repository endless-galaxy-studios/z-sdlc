"""The halt: CD's `factory:stop` or `factory:pause` on an issue or one of its PRs stops the factory there (z-sdlc's
design for v4.0.0, Part 1, Pause and stop). They differ only in what happens to a run whose agent is working:
`factory:stop` cancels it at once, and what it hadn't published is dropped. Under `factory:pause`, an agent job the
registry names in pause_jobs (implement's) stops at its next step, keeping its work as an unfinished-work record
(unfinished.py), and any other agent that has started finishes and publishes. Under either, a run whose agent hasn't
started is cancelled and held, a run that's publishing finishes, and every start is held. Adding `factory:stop` while
`factory:pause` is on replaces it, and cancels what's still on its way to a pause.

Usage: python3 -I halt.py <command> <issue> [args]
  halted <issue>           print the halt label on the issue and exit 0; exit 1 when it has none
  hold <issue> <workflow> <item> <run>
                           a start that found the item halted: record the run as held work (a factory-held marker on
                           the issue), to be re-run when the halt is lifted
  drop <issue> <why>       CD started something else (<why>): take the halt off the issue and its PRs and say so; the
                           held work is dropped, since CD chose what runs next. Does nothing when there's no halt
  set <issue>              the listener, while the issue carries the halt: cancel the item's runs that haven't
                           published, record each as held work, and say what it did and what it let finish. HALT_AT,
                           when the label was added (ISO 8601), tells CD's release (factory:go) from the halt's own
                           run of factory-release
  undo <issue>             the reply handler, when CD's reply said to go on under a halt: take the halt off the issue and
                           its PRs (the listener ignores the App's label changes), then lift it as below
  lift <issue>             the listener, once CD took the halt off: take it off the PRs too, re-run the held work
                           recorded since it was set (the newest run for each workflow and item), carry on each PR's
                           newest unfinished-work record since then (implement's continue_pr), start the conflict
                           sweep when the issue has an open PR (a resolve the halt held), and say so
Exit 2 when GitHub can't be read or written: never read as "not halted".
Environment: GH_TOKEN (the App's issues and pull-requests token, for labels and comments), ACTIONS_TOKEN (set and
lift: the job's token with actions: write, which lists, cancels and re-runs runs; the App has no actions permission),
GH_REPO or GITHUB_REPOSITORY, RUN_URL, DEFAULT_BRANCH (lift: the branch a carry-on is dispatched on).

Held work is a run, re-run when the halt is lifted (`POST /actions/runs/{id}/rerun`): a re-run has the original event
and dispatch inputs, which a run's title doesn't carry (implement's says nothing of its plan) and GitHub's API doesn't
return. The markers are the App's, in the leading block of its comments (D1 rule 5): factory-halt when the listener
sets one, factory-lift when it's lifted or dropped, factory-held for each held run; lift also reads the
unfinished-work records (factory-unfinished) posted since the halt.
"""

import json
import os
import pathlib
import re
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import settings as factory_settings  # noqa: E402
import json_lines  # noqa: E402
import stages  # noqa: E402
import unfinished  # noqa: E402

STOP, PAUSE = "factory:stop", "factory:pause"
# Stop first: with both on, the issue is stopped.
HALTS = (STOP, PAUSE)
# What the listener acts on, and what it only reports: a run waiting for CD's approval is CD's to decide.
ACTIVE = ("queued", "pending", "requested", "in_progress")
# How long a lift waits for a cancelled run to finish cancelling, in seconds: GitHub refuses to re-run a run until it
# has (403; in the incubator, 2026-12-13, a cancel took about 20 seconds).
FINISH_WAIT = int(os.environ.get("HALT_FINISH_WAIT", "90"))
WAITING = ("waiting",)
LEADING = re.compile(r"\A(?:<!-- [^\n]* -->\n)+")
MARKER = re.compile(r"<!-- factory-(halt|lift|held|stopping|unfinished): (\{[^<>\n]*\}) -->")


class Failed(Exception):
    """GitHub couldn't be read or written."""


def actions_env():
    """The environment for a call on runs: ACTIONS_TOKEN as gh's token, when it's set."""
    token = os.environ.get("ACTIONS_TOKEN")
    return {**os.environ, "GH_TOKEN": token} if token else None


def gh(*args, actions=False):
    r = subprocess.run(["gh", *args], capture_output=True, text=True, env=actions_env() if actions else None)
    if r.returncode != 0:
        raise Failed(f"gh {' '.join(args[:3])}: {r.stderr.strip()[:300]}")
    return r.stdout


def gh_json_lines(*args, actions=False):
    return json_lines.parse(gh(*args, actions=actions))


class Halt:
    def __init__(self, repo, issue, app_id, run_url="", default_branch="main"):
        self.repo, self.issue, self.app_id, self.run_url = repo, int(issue), app_id, run_url
        self.default_branch = default_branch

    # Reading

    def labels(self, number):
        return json.loads(gh("api", f"repos/{self.repo}/issues/{number}", "--jq", "[.labels[].name]"))

    def halted(self):
        on = self.labels(self.issue)
        return next((label for label in HALTS if label in on), None)

    def prs(self):
        """The issue's open factory PRs: factory/<issue>-impl, -impl-<advisor>, -spec, -plan, -split."""
        head = re.compile(rf"factory/{self.issue}-[a-z0-9-]+")
        pulls = gh_json_lines("api", "--paginate", f"repos/{self.repo}/pulls?state=open&per_page=100",
                              "--jq", ".[] | {number, ref: .head.ref, repo: .head.repo.full_name}")
        return sorted(p["number"] for p in pulls if p["repo"] == self.repo and head.fullmatch(p["ref"] or ""))

    def markers(self):
        """The App's markers on the issue, oldest first: (kind, payload, comment id)."""
        comments = gh_json_lines("api", "--paginate", f"repos/{self.repo}/issues/{self.issue}/comments?per_page=100",
                                 "--jq", ".[] | {id, body, user: {id: .user.id, type: .user.type}}")
        out = []
        for c in comments:
            user = c.get("user") or {}
            if user.get("type") != "Bot" or user.get("id") != self.app_id:
                continue
            lead = LEADING.match(c.get("body") or "")
            for kind, payload in MARKER.findall(lead.group(0) if lead else ""):
                try:
                    out.append((kind, json.loads(payload), c["id"]))
                except ValueError:
                    continue
        return out

    def opened(self):
        """The open halt, when there is one: its label, and the markers since it, oldest first; None otherwise. A halt
        marker while one is open replaces its label (stop added over pause) and keeps what it recorded."""
        label, since, open_ = None, [], False
        for kind, payload, _ in self.markers():
            if kind == "halt":
                label, since, open_ = payload.get("label"), since if open_ else [], True
            elif kind == "lift":
                label, since, open_ = None, [], False
            elif open_:
                since.append((kind, payload))
        return (label if label in HALTS else HALTS[0], since) if open_ else None

    @staticmethod
    def held(since):
        """The held runs among an open halt's markers (opened()'s second part)."""
        return [p for kind, p in since
                if kind == "held" and isinstance(p.get("run"), int) and isinstance(p.get("workflow"), str)]

    # Writing

    def say(self, markers, text):
        lead = "".join(f"<!-- factory-{kind}: {json.dumps(payload, separators=(',', ':'))} -->\n"
                       for kind, payload in markers)
        sub = f" <sub>factory halt · [run]({self.run_url})</sub>" if self.run_url else ""
        gh("api", f"repos/{self.repo}/issues/{self.issue}/comments", "-f", f"body={lead}{text}{sub}")

    def unlabel(self, number, label):
        r = subprocess.run(["gh", "api", "-X", "DELETE", f"repos/{self.repo}/issues/{number}/labels/{label}"],
                           capture_output=True, text=True)
        if r.returncode != 0 and "HTTP 404" not in r.stderr:
            raise Failed(f"removing {label} from #{number}: {r.stderr.strip()[:300]}")

    def take_off(self, label):
        """The halt off the issue and every one of its PRs."""
        for number in [self.issue, *self.prs()]:
            if label in self.labels(number):
                self.unlabel(number, label)

    def hold(self, workflow, item, run):
        held = {"workflow": workflow, "item": int(item), "run": int(run)}
        label = self.halted()
        if label is None:
            # Lifted between the caller's check and this hold: holding now would leave the run where no lift comes.
            raise Failed("the issue isn't halted any more: nothing to hold the run under")
        # A start can see the label before the listener opens the halt (its own marker): then this opens it, so the
        # lift reads the hold (opened() reads only what follows an open halt), and the listener's set, under the same
        # label, keeps it.
        opening = [] if self.opened() is not None else [("halt", {"label": label})]
        self.say([*opening, ("held", held)],
                 f"Held: `{workflow}` didn't start, since this issue is under `{label}`. Taking the label off re-runs it.")
        self.say_on_pr(held, f"Held: `{workflow}` for this PR didn't start, since #{self.issue} is under `{label}`. "
                             f"Taking the label off re-runs it.")

    def say_on_pr(self, held, text):
        """A PR's run held or cancelled under the halt (a revision, a gate request): said on the PR too, where CD's
        reply and the factory's answer to it are (nothing waits in silence, CD, 2026-12-15). The held marker stays on
        the issue, where the lift reads it; this one's factory-queued marker (kind halt) keeps it out of the reply
        ledger's history cutoff (reply_state.py). The hold is recorded already: a notice GitHub refuses is a warning,
        never a failed hold."""
        if held["item"] == self.issue:
            return
        lead = "<!-- factory-queued: " + json.dumps({"v": 1, "kind": "halt", **held}, separators=(",", ":")) + " -->\n"
        # The run itself, linked: the footer is this job's run (the listener's, for a cancel).
        url = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{self.repo}/actions/runs/{held['run']}"
        sub = f" <sub>factory halt · [run]({self.run_url})</sub>" if self.run_url else ""
        try:
            gh("api", f"repos/{self.repo}/issues/{held['item']}/comments", "-f",
               f"body={lead}{text} [The run]({url}).{sub}")
        except Failed as e:
            print(f"::warning::the hold is on #{self.issue}, but saying it on #{held['item']} failed: {e}",
                  file=sys.stderr)

    def drop(self, why):
        label = self.halted()
        if label is None and self.opened() is None:
            return False
        for halt in HALTS:
            self.take_off(halt)
        self.say([("lift", {})],
                 f"Lifted `{label or HALTS[0]}`: {why}. What it held won't run: you chose what runs next.")
        return True

    def runs(self):
        """The repository's runs that haven't finished, each with its status. Read twice: GitHub lists runs one status
        at a time, so a run moving between two statuses while they're read (from its start job to its agent's, say)
        is missing from that read, and a halt that missed it would neither cancel nor hold it, so its agent would run
        under the stop. A run that moves during both reads is missed by both (once, 2026-12: "Nothing was running"
        while a triage published), so the newest 100 runs are read once more whatever their status, in one
        request: a run that moves is in it either way. Where a run is in several, the last read's status is the newest, and one it shows
        finished is left out; the first read's order is kept."""
        found = {}
        for query in [f"status={status}&" for _ in range(2) for status in (*ACTIVE, *WAITING)] + [""]:
            # Without a status, only the newest page: every page would be the repository's whole history.
            for run in gh_json_lines("api", *(["--paginate"] if query else []),
                                     f"repos/{self.repo}/actions/runs?{query}per_page=100",
                                     "--jq", ".workflow_runs[] | {id, display_title, path, event, status, html_url, "
                                             "created_at}", actions=True):
                if run["status"] in (*ACTIVE, *WAITING):
                    found[run["id"]] = run
                elif not query:
                    found.pop(run["id"], None)
        return list(found.values())

    def jobs(self, run):
        return gh_json_lines("api", "--paginate", f"repos/{self.repo}/actions/runs/{run}/jobs?per_page=100",
                             "--jq", ".jobs[] | {name, status, conclusion}", actions=True)

    def ours(self, registry):
        """The item's unfinished stage runs: (run, workflow, item)."""
        prs = set(self.prs())
        seen, out = set(), []
        for run in self.runs():
            if run["id"] in seen:
                continue
            seen.add(run["id"])
            hit = stages.match_title(run.get("display_title") or "", registry)
            workflow = (run.get("path") or "").rsplit("/", 1)[-1]
            if not hit or hit[0] != workflow:
                continue
            _, kind, n = hit
            if (kind == "issue" and n == self.issue) or (kind == "pr" and n in prs):
                out.append((run, workflow, n))
        return out

    def set(self, label, registry=None, halt_at=""):
        """Cancel what hasn't published; record it as held. Returns what it did, for the comment and the log."""
        registry = registry or stages.load()
        replaced = None
        if label == STOP and PAUSE in self.labels(self.issue):
            # Stop replaces pause: what's still on its way to a pause is cancelled below.
            self.take_off(PAUSE)
            replaced = PAUSE
        # A halt already open under this label (the label on the issue and on a PR, or an event repeated) gains what
        # this one cancels. One open under the other label is replaced: a halt marker under this label, which keeps
        # what the first recorded (opened).
        opened = self.opened()
        already = opened is not None and opened[0] == label
        if opened is not None and not already:
            replaced = replaced or opened[0]
        cancelled, finishing, stopping, waiting = [], [], [], []
        for run, workflow, item in self.ours(registry):
            entry = registry["workflows"][workflow]
            name = f"[`{workflow}` for #{item}]({run.get('html_url')})"
            agents = entry.get("agent_jobs")
            if run["status"] in WAITING:
                waiting.append(name)
                continue
            if run.get("event") == "issues":
                # Only factory-release starts on a label (CD's factory:go; the stages start by dispatch, through
                # factory-start.yml): every label on the issue starts a run of it, titled like a release, whose job
                # skips unless the label was factory:go. The halt's own was created after the halt (HALT_AT); one
                # created before is CD's release, which finishes in seconds. Without HALT_AT, none counts.
                if not halt_at or (run.get("created_at") or "") >= halt_at:
                    continue
            if not agents:
                # A gate run (its production steps finish) or a release (seconds): what it starts is held there.
                finishing.append(name)
                continue
            # Every unfinished run's jobs, not only one GitHub calls in progress: between two jobs it says queued, and a
            # run past its agent there (publishing, or in its clear-working or drain job) must finish, never be held to
            # run its agent again (the incubator's trial, 2026-12-21: triage held between apply and clear-working).
            jobs = self.jobs(run["id"]) if run["status"] in ACTIVE else []
            # Skipped is completed too: a sibling agent job that didn't run (implement's reproduce) isn't an end.
            if any(j["name"] in agents and j["status"] == "completed" and j.get("conclusion") not in (None, "skipped")
                   for j in jobs):
                finishing.append(name)  # publishing what its agent made: cancelling would leave it half done
                continue
            if label == PAUSE:
                # An agent at work: one that stops itself at its next step does (its job reads the label), and any
                # other finishes. A job waiting for a runner hasn't started, so the run is cancelled and held.
                working = [j["name"] for j in jobs if j["name"] in agents and j["status"] == "in_progress"]
                if working and set(working) & set(entry.get("pause_jobs", [])):
                    # Recorded: one that stops before its first commit fails (nothing to publish) and leaves no
                    # unfinished-work record, so the lift starts it again.
                    stopping.append(({"workflow": workflow, "item": item, "run": run["id"]}, name))
                    continue
                if working:
                    finishing.append(name)
                    continue
            r = subprocess.run(["gh", "api", "-X", "POST", f"repos/{self.repo}/actions/runs/{run['id']}/cancel"],
                               capture_output=True, text=True, env=actions_env())
            if r.returncode != 0:
                if "HTTP 409" in r.stderr:
                    continue  # it finished as the cancel arrived
                raise Failed(f"cancelling run {run['id']}: {r.stderr.strip()[:300]}")
            cancelled.append(({"workflow": workflow, "item": item, "run": run["id"]}, name))
        if already and not (cancelled or stopping):
            return {"cancelled": [], "finishing": finishing, "stopping": [s for s, _ in stopping], "waiting": waiting}
        lines = [f"**`{label}`:** the factory has " + ("paused" if label == PAUSE else "stopped") + " on this issue."
                 + (f" It replaces `{replaced}`." if replaced else "")]
        if cancelled:
            lines.append("Cancelled, to re-run when it's lifted: " + ", ".join(n for _, n in cancelled) + ".")
        if stopping:
            lines.append("Stopping at its next step, keeping its work, to carry on when it's lifted: "
                         + ", ".join(n for _, n in stopping) + ".")
        if finishing:
            lines.append("Left to finish, since stopping it would leave things half done: " + ", ".join(finishing)
                         + ". What it would start next is held.")
        if waiting:
            lines.append("Waiting for your approval, untouched: " + ", ".join(waiting) + ".")
        if not (cancelled or stopping or finishing or waiting):
            lines.append("Nothing was running.")
        lines.append(f"Anything that would start here is held. Take `{label}` off the issue or a PR to lift it.")
        halt = [] if already else [("halt", {"label": label})]
        self.say([*halt, *(("held", h) for h, _ in cancelled), *(("stopping", s) for s, _ in stopping)],
                 "\n\n".join(lines))
        # The run the lift re-runs: the newest for each workflow and item (lift()), so a PR hears of that one.
        newest = {}
        for h, _ in cancelled:
            key = (h["workflow"], h["item"])
            newest[key] = max(newest.get(key, h), h, key=lambda x: x["run"])
        for h in newest.values():
            self.say_on_pr(h, f"Cancelled: `{h['workflow']}` for this PR stopped before it published, since "
                              f"#{self.issue} is under `{label}`. Taking the label off re-runs it.")
        return {"cancelled": [h for h, _ in cancelled], "finishing": finishing, "stopping": [s for s, _ in stopping],
                "waiting": waiting}

    def finished(self, run):
        """Waits, up to FINISH_WAIT seconds, for a run to finish (a cancel takes a while); a run that can't be read is
        left to the re-run, which says whether it took."""
        deadline = time.monotonic() + FINISH_WAIT
        while True:
            r = subprocess.run(["gh", "api", f"repos/{self.repo}/actions/runs/{run}", "--jq", ".status"],
                               capture_output=True, text=True, env=actions_env())
            if r.returncode or r.stdout.strip() == "completed" or time.monotonic() >= deadline:
                return
            time.sleep(5)

    def ended(self, run):
        """A run's conclusion once it has finished; empty while it hasn't, or when it can't be read."""
        r = subprocess.run(["gh", "api", f"repos/{self.repo}/actions/runs/{run}", "--jq",
                            'if .status == "completed" then .conclusion // "" else "" end'],
                           capture_output=True, text=True, env=actions_env())
        return r.stdout.strip() if r.returncode == 0 else ""

    def lift(self, opened):
        """Re-run the held work of the open halt (opened(), read once by the caller), newest run for each workflow and
        item, and carry on each PR's newest unfinished-work record since the halt was set. Returns what it did."""
        label, since = opened
        # Read before anything is started again: a failed read here leaves nothing half done.
        prs = self.prs()
        for halt in HALTS:
            self.take_off(halt)
        newest = {}
        for h in self.held(since):
            newest[(h["workflow"], h.get("item"))] = h
        # Work a run left unfinished while the halt was on (a pause stops it so): carried on from its PR's head, with
        # the run's own plan. Implement's continue check refuses a head that has moved since.
        records, recorded = {}, set()
        for kind, payload in since:
            if kind == "unfinished" and unfinished.valid(payload):
                recorded.add(payload.get("run"))
                # A question stop's record waits for CD's answer, which continues it; the lift doesn't.
                if payload.get("asked"):
                    records.pop(payload["pr"], None)
                else:
                    records[payload["pr"]] = payload
        # A run the pause stopped before its first commit failed (nothing to publish) and left no record: start it
        # again, once. One that published (a record, or done) or is still stopping is left as it is.
        for kind, s in since:
            if (kind == "stopping" and isinstance(s.get("run"), int) and isinstance(s.get("workflow"), str)
                    and s["run"] not in recorded and (s["workflow"], s.get("item")) not in newest
                    and self.ended(s["run"]) == "failure"):
                newest[(s["workflow"], s.get("item"))] = s
        rerun, failed = [], []
        for h in newest.values():
            self.finished(h["run"])
            r = subprocess.run(["gh", "api", "-X", "POST", f"repos/{self.repo}/actions/runs/{h['run']}/rerun"],
                               capture_output=True, text=True, env=actions_env())
            (rerun if r.returncode == 0 else failed).append(f"`{h['workflow']}` for #{h.get('item')}")
        carried, not_carried, retired = [], [], []
        for rec in records.values():
            if rec.get("advisor"):
                # An advisor comparison's (its PR on factory/<n>-impl-<advisor>): implement no longer runs one.
                retired.append(f"#{rec['pr']}")
                continue
            args = ["-f", f"issue_number={self.issue}", "-f", f"continue_pr={rec['pr']}"]
            if rec.get("plan"):
                args += ["-f", f"plan={rec['plan']}"]
            r = subprocess.run(["gh", "workflow", "run", "factory-implement.yml", "--ref", self.default_branch, *args],
                               capture_output=True, text=True, env=actions_env())
            (carried if r.returncode == 0 else not_carried).append(f"#{rec['pr']}")
        # A conflicted PR the halt held from its resolve is resolved by the first conflict sweep after the lift (process/
        # factory.md § Resolving conflicts): one starts now rather than at the next push or the daily run. It tries
        # nothing it tried already, and a PR that isn't conflicted it leaves alone.
        swept = None
        if prs:
            r = subprocess.run(["gh", "workflow", "run", "factory-conflicts.yml", "--ref", self.default_branch],
                               capture_output=True, text=True, env=actions_env())
            swept = r.returncode == 0
            if not swept:
                print(f"::warning::couldn't start the conflict sweep: {r.stderr.strip()[:200]}", file=sys.stderr)
        text = f"Lifted `{label}`."
        text += (" Re-ran " + ", ".join(rerun) + ".") if rerun else ""
        text += (" Carrying on " + ", ".join(carried) + " from where it stopped.") if carried else ""
        if not (rerun or carried or failed or not_carried or retired):
            text += " Nothing was held."
        if failed:
            text += " Couldn't re-run " + ", ".join(failed) + ": start them again by hand."
        if not_carried:
            text += (" Couldn't carry on " + ", ".join(not_carried)
                     + ": its comment on this issue gives the command.")
        if retired:
            text += (" Not carrying on " + ", ".join(retired)
                     + ": an advisor comparison's PR, which the factory no longer runs. Review it as it is, or close it.")
        if swept is False:
            text += (" Couldn't start the conflict sweep: a conflicted PR here is resolved at the next merge into the "
                     "default branch or the daily sweep, or dispatch `factory-conflicts.yml` yourself.")
        self.say([("lift", {})], text)
        return {"rerun": rerun, "failed": failed, "carried": carried, "not_carried": not_carried, "retired": retired,
                "swept": swept}

def main(argv):
    repo = os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY") or ""
    counts = {"halted": 1, "hold": 4, "drop": 2, "set": 1, "lift": 1, "undo": 1}
    if not argv or argv[0] not in counts or len(argv) - 1 != counts[argv[0]] or not argv[1].isdigit() or "/" not in repo:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    try:
        app_id = factory_settings.load()["app"]["user_id"]
        h = Halt(repo, argv[1], int(app_id), os.environ.get("RUN_URL", ""), os.environ.get("DEFAULT_BRANCH") or "main")
        cmd = argv[0]
        if cmd == "halted":
            label = h.halted()
            if label:
                print(label)
            return 0 if label else 1
        if cmd == "hold":
            workflow, item, run = argv[2:]
            if not (re.fullmatch(r"factory-[a-z-]+\.yml", workflow) and item.isdigit() and run.isdigit()):
                print("halt.py hold: <workflow> <item> <run>", file=sys.stderr)
                return 2
            h.hold(workflow, item, run)
        elif cmd == "drop":
            print("dropped" if h.drop(argv[2]) else "no halt")
        elif cmd == "set":
            label = h.halted()
            print(json.dumps(h.set(label, halt_at=os.environ.get("HALT_AT", "")) if label else None))
        elif cmd in ("lift", "undo"):
            if cmd == "undo":
                for label in HALTS:
                    h.take_off(label)
            if h.halted():
                print("still halted")
                return 0
            opened = h.opened()
            print(json.dumps(h.lift(opened) if opened else None))
        return 0
    except (Failed, KeyError, ValueError, OSError) as e:
        print(f"::error::halt.py {argv[0]}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
