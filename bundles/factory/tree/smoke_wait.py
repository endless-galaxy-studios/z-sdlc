"""A stage starts only on a factory its smoke test has passed (process/factory.md D2 rule 5; CD, 2026-12-22). A change
to the factory is live as soon as it merges, so factory-smoke-trigger.yml starts factory-smoke.yml on every push that
changes it, and each stage's first job (`smoke`, in triage, plan, implement, revise and revise-doc) runs this before
anything else looks at the item:
- **passed:** a smoke test passed on the factory's current files: the stage goes on at once.
- **running:** the run waits here, on a hosted runner, and goes on by itself when it passes. It is an ordinary running
  run of its item meanwhile, so its turn (the concurrency group), a halt (halt.py cancels it, and the lift re-runs it),
  the reply handler and its claim all read it as they read any other.
- **red:** it failed: the run keeps waiting, and the item says so in a new comment, with the smoke run and what ends the
  wait: a smoke test that passes, on a fix or a re-run.
- **none:** a push's run is listed a moment after the push, and none starts for a push too large for GitHub's path
  filter: after MISSING_SECONDS this starts one.
CD's way past one that fails for something that doesn't matter is factory-smoke-waiver.yml, run by hand: a run of it
counts as a smoke test that passed on its commit's files, so every start held on them goes.
What counts is the files, never the commit: a smoke test covers every commit whose factory files (live()) are the same,
so a push that changes no factory file asks for nothing. A manual smoke test that fails after one passed holds nothing,
and a failed one re-run to a pass lets everything go.

A run keeps the workflow file it was started with, a re-run too. So one whose own workflow file has changed since (what
fixed the smoke test, often) hands over: it dispatches itself again with the same inputs, on the file the smoke test
passed, and cancels itself. It also hands over after HAND_OVER_MINUTES, inside GitHub's six hours for a hosted job. It
hands over nothing while another run waits its turn behind it (GitHub keeps one waiting run per group, so the new one
would replace it): a run on an old file then goes on with it. Once a halt arrives during the wait it neither goes on nor
hands over: the halt's listener is about to cancel it and hold it, and a revision that went on would read as CD's newer
request and lift the halt (revise_gate.sh). It gives up after MAX_HOURS on one notice, or at HAND_OVER_MINUTES when none
could be posted, since nobody could see that hold; the stage's failure report says so.

The notice is one comment on the run's item, as the App: a factory-queued marker {"v": 1, "kind": "smoke", "workflow",
"item", "run", "smoke", "state"}, state waiting or red while it waits and over once it has ended.

Usage: python3 -I smoke_wait.py state
         go=true when the stage may go on, else wait=true, to $GITHUB_OUTPUT. A read that fails waits: the wait reads
         again. So does a run whose workflow file has changed, or whose item still has an open notice: the wait goes at
         once, and hands over or ends it.
       python3 -I smoke_wait.py wait
         waits; result=go or handed-over, and go=true for the first, to $GITHUB_OUTPUT. Exit 1 when it gives up.
       python3 -I smoke_wait.py ended <go | handed-over | cancelled | failed>
         edits the notice, if there is one, to say how the wait ended. Its own step, with a new App token: one lasts an
         hour. A run that handed over leaves its notice for the run it started.
Environment: GH_TOKEN (the job's: reads, and dispatches with actions: write), APP_TOKEN (the App's issues and
pull-requests token: posts), GH_REPO, DEFAULT_BRANCH, ITEM (<issue> or pr-<n>), INPUTS (the dispatch's inputs, JSON),
RUN_ID, RUN_URL, and GITHUB_WORKFLOW_REF and GITHUB_WORKFLOW_SHA (the run's own workflow file).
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
import halt  # noqa: E402
import markers  # noqa: E402
import reply_state  # noqa: E402
import stages  # noqa: E402
import wait_notice  # noqa: E402
import working  # noqa: E402

SMOKE, WAIVER = "factory-smoke.yml", "factory-smoke-waiver.yml"
# The files a factory change is, as factory-smoke-trigger.yml's push paths say it (tests/test_smoke_wait.py holds the
# two together): the bundle without its tests and README, and the rendered workflows.
FACTORY = ".github/factory/"
WORKFLOWS = ".github/workflows/"
NOT_LIVE = (FACTORY + "tests/", FACTORY + "README.md")
UNFINISHED = ("queued", "pending", "requested", "waiting", "in_progress")
# A smoke run that says nothing about the factory: it never ran, or was replaced or stopped before it could.
NO_VERDICT = ("cancelled", "skipped", "neutral", "stale")
POLL_SECONDS, SLOW_POLL_SECONDS, SLOW_AFTER_MINUTES = 30, 120, 15
MISSING_SECONDS = 180
UNREADABLE_MINUTES = 15
TOKEN_MINUTES = 55
HAND_OVER_MINUTES = 300
MAX_HOURS = 72

Failed = wait_notice.Failed


class GaveUp(Exception):
    """The wait ended without a smoke test that passed."""


def live(path):
    """Whether a repository path is part of the running factory."""
    if path.startswith(FACTORY):
        return not path.startswith(NOT_LIVE[0]) and path != NOT_LIVE[1]
    return re.fullmatch(re.escape(WORKFLOWS) + r"factory-[^/]*\.yml", path) is not None


def verdict(runs, files_of, current):
    """(state, run) for the factory's current files, from the smoke runs on the default branch, newest first: passed,
    running, red, or none (run is None). files_of(sha) -> that commit's live files. One that passed decides, whatever
    came after it: a manual try that fails holds nothing."""
    same = []
    for run in runs:
        if run.get("status") == "completed" and run.get("conclusion") in NO_VERDICT:
            continue
        if files_of(run["head_sha"]) != current:
            continue
        if run.get("status") == "completed" and run.get("conclusion") == "success":
            return "passed", run
        same.append(run)
    for run in same:
        if run.get("status") in UNFINISHED:
            return "running", run
    return ("red", same[0]) if same else ("none", None)


class GitHub(wait_notice.GitHub):
    def __init__(self, repo, default_branch):
        super().__init__(repo)
        self.default_branch = default_branch
        self._files = {}

    def head(self):
        return self._lines("api", f"repos/{self.repo}/commits/{self.default_branch}", "--jq", "{sha}")[0]["sha"]

    def files(self, sha):
        """{path: mode and blob} of a commit's live files. A commit is what it is: read once."""
        if sha not in self._files:
            found = {}
            for folder, query in ((FACTORY, "?recursive=1"), (WORKFLOWS, "")):
                for f in self._lines("api", f"repos/{self.repo}/git/trees/{sha}:{folder.rstrip('/')}{query}", "--jq",
                                     '.tree[] | select(.type == "blob") | {path, mode, sha}'):
                    if live(folder + f["path"]):
                        found[folder + f["path"]] = f"{f['mode']} {f['sha']}"
            self._files[sha] = found
        return self._files[sha]

    def smoked(self, sha):
        """files() for a past smoke run's commit; None when it can't be read, which is no evidence either way."""
        try:
            return self.files(sha)
        except Failed as e:
            print(f"::warning::the factory's files at {sha[:8]}: {e}", file=sys.stderr)
            return None

    def newest(self, workflow):
        """A workflow's newest runs on the default branch, newest first."""
        return self._lines(
            "api", f"repos/{self.repo}/actions/workflows/{workflow}/runs?branch={self.default_branch}&per_page=10",
            "--jq", ".workflow_runs[] | {id, status, conclusion, head_sha}")

    def look(self):
        """(state, run, the current files) now."""
        current = self.files(self.head())
        state, run = verdict(self.newest(SMOKE), self.smoked, current)
        if state != "passed":
            try:
                waived, by = verdict(self.newest(WAIVER), self.smoked, current)
            except Failed as e:
                print(f"::warning::the waivers: {e}", file=sys.stderr)
            else:
                # CD's waiver counts once it has passed: one that failed, or is still running, says nothing.
                if waived == "passed":
                    return waived, by, current
        return state, run, current

    def start(self, workflow, inputs):
        args = [a for k, v in inputs.items() if v not in (None, "") for a in ("-f", f"{k}={v}")]
        r = subprocess.run(["gh", "workflow", "run", workflow, "--repo", self.repo, "--ref", self.default_branch,
                            *args], capture_output=True, text=True)
        if r.returncode != 0:
            raise Failed(f"starting {workflow}: {r.stderr.strip()[:300]}")

    def issue(self, kind, n):
        """The item's issue: its own number, or the one a factory PR's branch names (None: not a factory PR)."""
        if kind == "issue":
            return n
        pull = self._lines("api", f"repos/{self.repo}/pulls/{n}", "--jq", "{ref: .head.ref}")[0]
        return working.issue_of(pull["ref"])

    def halts(self, issue):
        """The halt labels on an issue."""
        return {x["name"] for x in self._lines("api", f"repos/{self.repo}/issues/{issue}", "--jq",
                                                ".labels[] | {name}")} & set(halt.HALTS)


class Me:
    """This run: its item, its inputs and its own workflow file."""

    def __init__(self, env):
        self.item = wait_notice.parse_item(env["ITEM"])
        self.kind, self.n = self.item
        self.run, self.url = int(env["RUN_ID"]), env["RUN_URL"]
        self.path = env["GITHUB_WORKFLOW_REF"].partition("@")[0].split("/", 2)[2]
        self.workflow = self.path.rsplit("/", 1)[-1]
        self.sha = env["GITHUB_WORKFLOW_SHA"]
        self.inputs = json.loads(env.get("INPUTS") or "{}") or {}
        if self.workflow not in wait_notice.TURNS:
            raise ValueError(f"not a stage that takes turns: {self.workflow!r}")

    def words(self):
        """This run as CD reads it: this issue's [implementation run](url)."""
        claim = self.inputs.get("claim") or ("resolve" if self.inputs.get("resolve") == "true" else "none")
        name = "CI fix" if self.inputs.get("ci_run") else wait_notice.words(self.workflow, f"x claim-{claim}")
        return f"this {'issue' if self.kind == 'issue' else 'PR'}'s [{name}]({self.url})"


class Notice:
    """The wait, said on the item. say() posts or edits only when what it says has changed."""

    def __init__(self, gh, me, now):
        self.gh, self.me, self.id, self.data, self.since = gh, me, None, None, None
        for c in gh.app_comments(me.n):
            found = markers.read(c, "queued", gh.app_id)
            # A hand-over's or a re-run's: this wait goes on in it. One older than a wait can be was left by a run that
            # never got to end it.
            if found and found.get("kind") == "smoke" and found.get("workflow") == me.workflow \
                    and found.get("state") in ("waiting", "red") \
                    and wait_notice.minutes_since(c["created_at"], now) < (MAX_HOURS + 6) * 60:
                self.id, self.data, self.since = c["id"], found, wait_notice.iso(c["created_at"])

    def body(self, state, smoke, text):
        data = {"v": 1, "kind": "smoke", "workflow": self.me.workflow, "item": self.me.n, "run": self.me.run,
                "smoke": smoke, "state": state}
        return data, f"{markers.marker('queued', data)}\n{text} <sub>factory · [run]({self.me.url})</sub>\n"

    def text(self, state, smoke):
        link = f"[smoke test]({wait_notice.run_url(self.gh.repo, smoke)})" if smoke else "smoke test"
        mine = self.me.words()
        server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
        waiver = f"{server}/{self.gh.repo}/actions/workflows/{WAIVER}"
        if state == "red":
            return (f"**Held: the factory's {link} failed.** The factory changed, and its smoke test failed on what's "
                    f"live now, so {mine} hasn't started. It starts by itself once a smoke test passes: merge a fix, "
                    f"or re-run that run's failed jobs if nothing is wrong. To let every start held on this version of "
                    f"the factory go without it, run [the waiver]({waiver}).")
        return (f"**Waiting for the factory's {link}:** the factory just changed, and {mine} starts by itself once the "
                f"test passes, usually within minutes. If it fails, I'll say so here.")

    def say(self, state, smoke, now):
        was = self.data or {}
        if (was.get("state"), was.get("smoke"), was.get("run")) == (state, smoke, self.me.run):
            return
        data, body = self.body(state, smoke, self.text(state, smoke))
        # A failure is CD's to act on, and GitHub tells nobody of an edit: its own comment.
        if self.id is None or (state == "red" and was.get("state") == "waiting"):
            old = self.id
            self.id, self.data, self.since = self.gh.comment(self.me.n, body), data, now
            if old is not None:
                self.gh.edit(old, self.body("over", smoke, "The factory's smoke test failed: held, as the next comment "
                                                           "says.")[1])
        else:
            self.gh.edit(self.id, body)
            self.data = data

    def end(self, how):
        """Edit the open notice to say how the wait ended. Nothing without one, or after a hand-over: the wait goes on
        in the run it started."""
        if self.id is None or how == "handed-over":
            return
        mine = self.me.words()
        text = {"go": f"The wait for the factory's smoke test is over: it passed, or was waived, and {mine} went "
                      f"ahead.",
                "cancelled": f"The wait for the factory's smoke test was cancelled, and {mine} with it.",
                "failed": f"The wait for the factory's smoke test ended without one that passed, and {mine} didn't "
                          f"start."}[how]
        self.gh.edit(self.id, self.body("over", self.data.get("smoke"), text)[1])


class Wait:
    def __init__(self, gh, me, clock=None, sleep=time.sleep, registry=None):
        self.gh, self.me, self.sleep = gh, me, sleep
        self.clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))
        self.registry = registry or stages.load()
        self.began = self.clock()
        self.notice, self.issue, self.before = None, None, set()

    def minutes(self, since=None):
        return (self.clock() - (since or self.began)).total_seconds() / 60

    def behind(self):
        """Whether another run waits its turn behind this one: a dispatch now would replace it."""
        return any(w["behind"]["id"] == self.me.run for w in
                   wait_notice.turns(self.gh.runs(), self.registry, self.clock(), only=self.me.item))

    def halting(self):
        """Whether a halt has arrived since the wait began (a stop that replaced a pause, too): its listener is about to
        cancel this run and hold it."""
        return bool(self.gh.halts(self.issue) - self.before)

    def hand_over(self):
        """Start this stage again with the same inputs, on the default branch's workflow file. Whether it did."""
        try:
            if self.behind():
                print("Not handing over: another run waits its turn behind this one", file=sys.stderr)
                return False
            self.gh.start(self.me.workflow, self.me.inputs)
            return True
        except Failed as e:
            print(f"::warning::couldn't hand over: {e}", file=sys.stderr)
            return False

    def begin(self):
        """Read what the wait needs to know of its item. False when it's no factory item: the stage's own first job
        refuses it, and nothing is posted there (D7 Forbids 2)."""
        self.issue = self.gh.issue(self.me.kind, self.me.n)
        if self.issue is None:
            return False
        self.before = self.gh.halts(self.issue)
        self.notice = Notice(self.gh, self.me, self.clock())
        return True

    def passed(self, current):
        """What a smoke test that passed lets this run do: go, handed-over, or None: a halt is about to cancel it."""
        if self.halting():
            return None
        if self.gh.files(self.me.sha).get(self.me.path) == current.get(self.me.path):
            return "go"
        if self.hand_over():
            return "handed-over"
        print("::warning::this run goes on with the workflow file it started with, which has changed since",
              file=sys.stderr)
        return "go"

    def look(self):
        """One look: go, handed-over, or None to wait on."""
        if self.notice is None and not self.begin():
            return "go"
        state, smoke, current = self.gh.look()
        if state == "passed":
            return self.passed(current)
        if state != "none":
            self.asked = self.clock()
        elif self.minutes(self.asked) * 60 >= MISSING_SECONDS:
            print("No smoke test on the factory's current files: starting one", file=sys.stderr)
            self.gh.start(SMOKE, {})
            self.asked = self.clock()
        try:
            self.notice.say("red" if state == "red" else "waiting", smoke["id"] if smoke else None, self.clock())
        except Failed as e:
            # The App's token lasts an hour, and this one worked: the run that takes over has a new one, and says it.
            if self.notice.id and self.minutes() >= TOKEN_MINUTES and not self.halting() and self.hand_over():
                return "handed-over"
            print(f"::warning::the notice couldn't be posted, so the next look tries again: {e}", file=sys.stderr)
        if self.minutes() < HAND_OVER_MINUTES or self.halting():
            return None
        if self.notice.since is None:
            raise GaveUp("no notice of the wait could be posted on the item")
        if self.minutes(self.notice.since) >= MAX_HOURS * 60:
            raise GaveUp(f"no smoke test passed in {MAX_HOURS} hours")
        if self.hand_over():
            return "handed-over"
        raise GaveUp("the job's time is up, and it couldn't be started again")

    def run(self):
        """go or handed-over; GaveUp when neither can be."""
        read = self.asked = self.began
        while True:
            try:
                done = self.look()
                if done:
                    return done
                read = self.clock()
            except (Failed, reply_state.Failed) as e:
                print(f"::warning::{e}", file=sys.stderr)
                if self.minutes(read) >= UNREADABLE_MINUTES:
                    raise GaveUp(f"GitHub couldn't be read for {UNREADABLE_MINUTES} minutes: {e}") from e
            self.sleep(POLL_SECONDS if self.minutes() < SLOW_AFTER_MINUTES else SLOW_POLL_SECONDS)


def output(**values):
    with open(os.environ.get("GITHUB_OUTPUT") or os.devnull, "a") as f:
        for k, v in values.items():
            f.write(f"{k}={v}\n")
    print(json.dumps(values))


def main(argv):
    env = os.environ
    try:
        if argv == ["state"]:
            gh = GitHub(env["GH_REPO"], env["DEFAULT_BRANCH"])
            me = Me(env)
            try:
                # The wait step, which has the App's token, takes the rest: a run whose workflow file has changed hands
                # over, and a notice still open (a wait this run takes over, or one whose run never got to end it) ends.
                state, _, current = gh.look()
                go = state == "passed" and gh.files(me.sha).get(me.path) == current.get(me.path) \
                    and Notice(gh, me, dt.datetime.now(dt.timezone.utc)).id is None
            except (Failed, reply_state.Failed) as e:
                print(f"::warning::{e}", file=sys.stderr)
                go = False
            output(**({"go": "true"} if go else {"wait": "true"}))
            return 0
        if argv == ["wait"]:
            result = Wait(GitHub(env["GH_REPO"], env["DEFAULT_BRANCH"]), Me(env)).run()
            output(result=result, **({"go": "true"} if result == "go" else {}))
            return 0
        if len(argv) == 2 and argv[0] == "ended" and argv[1] in ("go", "handed-over", "cancelled", "failed"):
            gh = GitHub(env["GH_REPO"], env["DEFAULT_BRANCH"])
            Notice(gh, Me(env), dt.datetime.now(dt.timezone.utc)).end(argv[1])
            return 0
    except GaveUp as e:
        print(f"::error::the wait for the factory's smoke test ended: {e}", file=sys.stderr)
        return 1
    except (Failed, reply_state.Failed, KeyError, ValueError, IndexError, OSError) as e:
        print(f"::error::smoke_wait.py {argv[0] if argv else ''}: {e!r}", file=sys.stderr)
        return 2
    print(__doc__.split("\n\n")[-1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
