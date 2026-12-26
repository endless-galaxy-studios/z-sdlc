"""reply_act.py: the reply handler's writer. It re-reads the item before acting and re-dispatches the handler once
when the item moved; acknowledges replies once while a run works; answers, or continues a needs-input issue through
factory-resume.yml with the claim; releases a claim whose dispatch failed; turns an action the state doesn't allow
into an answer; answers a bare "stop" with the labels; and posts a failure notice once."""

import contextlib
import copy
import io
import json
import os
import pathlib
import sys
import unittest
import unittest.mock

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import markers  # noqa: E402
import questions  # noqa: E402
import reply_act as ra  # noqa: E402

T1, T2 = "2026-12-14T11:00:00Z", "2026-12-14T12:00:00Z"
# test_reply_state's T0: the history cutoff its worlds read with.
T0_STATE = "2026-12-14T10:00:00Z"


def pending(rid, body="B, please", deferred=False):
    return {"kind": "comment", "id": rid, "on": 7, "created_at": T2, "body": body, "deferred": deferred,
            "author": "cd"}


def reading(row="needs-input", actions=("answer", "continue", "unclear"), replies=(pending(11),), working=(),
            label="factory:needs-input", stage="plan", target=None, prs=(), owed=()):
    return {"item": {"key": "7", "kind": "issue", "issue": 7, "from_pr": None}, "row": row, "actions": list(actions),
            "target": target, "cutoff": T1, "pending": [dict(r) for r in replies],
            "state": {"label": label, "halted": None, "working": list(working), "prs": list(prs), "stage": stage,
                      "owed": list(owed)}}


class FakeGitHub:
    def __init__(self, now, fail_dispatch=False):
        self.repo, self.run_url, self.default_branch = "o/r", "https://run", "main"
        self.now, self.fail_dispatch = now, fail_dispatch
        self.posts, self.dispatches, self.caps, self.reruns, self.stale, self.lifts = [], [], [], [], set(), []
        self.readied, self.unlabels = [], []

    def read(self, key, cap=None):
        self.caps.append(cap)
        return copy.deepcopy(self.now)

    def mergeable(self, pr):
        return getattr(self, "merges", True)

    def read_item(self, key, finished_run=None):
        self.read_items = getattr(self, "read_items", []) + [(key, finished_run)]
        return copy.deepcopy(self.now)

    def comment(self, number, body):
        self.posts.append((number, body))
        return 900 + len(self.posts)

    def dispatch(self, workflow, inputs):
        if self.fail_dispatch:
            raise ra.Failed("HTTP 500")
        self.dispatches.append((workflow, inputs))
        return 777

    def rerun(self, run):
        self.reruns.append(run)

    def hand_over(self, pr):
        # A finished draft handed to factory-ci.yml, which marks it ready once CI passes (CD, 2026-12-16).
        self.readied.append(pr)

    def unlabel(self, number, label):
        self.unlabels.append((number, label))

    def lift(self, issue):
        self.lifts.append(issue)

    def halted(self, issue):
        return getattr(self, "still_halted", True)

    def newer(self, workflow, item, run):
        return run in self.stale

    # What a release or resume run's recheck reads: the item as a start reads it, its claim, and the stage's runs.
    def read_for_start(self, key, run_id=None):
        return copy.deepcopy(getattr(self, "start_now", self.now))

    def comment_by_id(self, cid):
        return getattr(self, "claims", {}).get(cid)

    def started_since(self, workflow, issue, since, own=None):
        self.asked_runs = (workflow, issue, since, own)
        return getattr(self, "started", {}).get(workflow)

    def run_link(self, run):
        return f"https://github.com/o/r/actions/runs/{run}"

    def marker(self, i, name="replies"):
        return markers.find(self.posts[i][1], name)


class Act(unittest.TestCase):
    def test_an_answer_claims_the_replies(self):
        gh = FakeGitHub(reading())
        got = ra.act(gh, {**reading(), "mode": "classify"}, "Plan B is the one.", "answer", run_id=55)
        self.assertEqual(got, {"did": "answer", "comment": 901, "reran": []})
        self.assertEqual(gh.marker(0), {"v": 1, "from": T1, "run": 55, "action": "answer", "replies": {"comment": [11]}})
        self.assertIn("Plan B is the one.", gh.posts[0][1])
        self.assertEqual(gh.dispatches, [])

    def test_continue_restarts_the_stage_with_the_claim(self):
        gh = FakeGitHub(reading())
        got = ra.act(gh, {**reading(), "mode": "classify"}, "Going with B.", "continue")
        self.assertEqual(got["did"], "continue")
        self.assertEqual(gh.dispatches, [("factory-resume.yml", {"issue_number": 7, "claim": 901, "requester": "cd"})])
        self.assertEqual(gh.marker(0)["route"], ["restart", "plan", None])
        self.assertIn("`plan`", gh.posts[0][1])

    def test_revise_starts_the_prs_revision_with_the_claim(self):
        for kind, workflow in (("impl", "factory-revise.yml"), ("plan", "factory-revise-doc.yml")):
            with self.subTest(kind=kind):
                on_pr = {**pending(11, "Rename it to apply_rule."), "on": 40}
                now = reading(row="code PR" if kind == "impl" else "plan PR", actions=("answer", "revise", "unclear"),
                              replies=[on_pr], label=None, target=40,
                              prs=[{"number": 40, "kind": kind, "draft": True, "head": "a" * 40, "labels": []}])
                gh = FakeGitHub(now)
                got = ra.act(gh, {**now, "mode": "classify"}, "I'll rename it.", "revise")
                self.assertEqual(got, {"did": "revise", "comment": 901, "pr": 40})
                self.assertEqual(gh.dispatches, [(workflow, {"pr": 40, "requester": "cd", "claim": 901})])
                # On the thread CD wrote on: the PR.
                self.assertEqual(gh.posts[0][0], 40)
                self.assertEqual(gh.marker(0)["action"], "revise")

    def conflicted(self, head="a" * 40):
        on_pr = {**pending(11, "Keep main's retry and add the PR's check."), "on": 40}
        return reading(row="conflicted code PR", actions=("answer", "revise", "continue", "carry-on", "unclear"),
                       replies=[on_pr], label=None, target=40,
                       prs=[{"number": 40, "kind": "impl", "draft": False, "head": head, "labels": []}])

    def test_continue_on_a_conflicted_pr_resolves_it_again_with_the_claim(self):
        now = self.conflicted()
        now["state"]["conflicted"] = {"40": {"status": "escalated", "why": ""}}
        gh = FakeGitHub(now)
        got = ra.act(gh, {**now, "mode": "classify"}, "", "continue")
        self.assertEqual(got, {"did": "continue", "comment": 901, "pr": 40})
        # The claim is the run's title word (claim-901), which the sweep finds it by.
        self.assertEqual(gh.dispatches, [("factory-revise.yml", {"pr": 40, "requester": "cd", "resolve": "true",
                                                                 "claim": 901})])
        self.assertEqual((gh.posts[0][0], gh.marker(0)["action"]), (40, "continue"))
        # Its route says it's the PR's resolve, so it answers no question of the issue's (reply_state.py claimed).
        self.assertEqual(gh.marker(0)["route"], ["resolve", 40, "a" * 40])
        self.assertIn("**Resolving** #40 again", gh.posts[0][1])
        # What the classifier is told it does.
        self.assertIn("resolves its conflicts", ra.effects(now)["continue"])
        self.assertIn("its last resolve escalated", ra.effects(now)["continue"])
        self.assertEqual(ra.continue_route(now), ("resolve", 40, "a" * 40))
        # Stopped before the agent: resolving again stops the same way, which the classifier is told.
        now["state"]["conflicted"] = {"40": {"status": "escalated", "why": "dependency"}}
        self.assertIn("stops the same way while a dependency file in conflict holds", ra.effects(now)["continue"])

    def test_continue_on_a_conflicted_plan_pr_resolves_it_with_revise_doc(self):
        now = self.conflicted()
        now["row"] = "conflicted plan PR"
        now["state"]["prs"][0]["kind"] = "plan"
        gh = FakeGitHub(now)
        got = ra.act(gh, {**now, "mode": "classify"}, "", "continue")
        self.assertEqual(got["did"], "continue")
        self.assertEqual(gh.dispatches, [("factory-revise-doc.yml", {"pr": 40, "requester": "cd", "resolve": "true",
                                                                     "claim": 901})])

    def test_continue_while_a_stopped_revision_keeps_requests_revises(self):
        # The last revision stopped in its resolution and kept CD's requests: going on is that revision again, which
        # merges first and answers them with this reply, never a bare resolve that would leave them waiting.
        now = self.conflicted()
        now["state"]["kept"] = {"40": 2}
        gh = FakeGitHub(now)
        got = ra.act(gh, {**now, "mode": "classify"}, "", "continue")
        self.assertEqual(got, {"did": "continue", "comment": 901, "pr": 40})
        self.assertEqual(gh.dispatches, [("factory-revise.yml", {"pr": 40, "requester": "cd", "claim": 901})])
        self.assertIn("**Revising** #40", gh.posts[0][1])
        # The claim is a revision's in the ledger: no other revision takes this reply.
        self.assertEqual(gh.marker(0)["action"], "revise")
        self.assertIn("answers the 2 request(s) the last revision kept", ra.effects(now)["continue"])
        self.assertIn("merging the default branch first", ra.effects(now)["continue"])
        self.assertEqual(ra.continue_route(now), ("revise", 40, "a" * 40))
        # A merge that's CD's (a dependency file) stays CD's: the revision takes the requests without merging.
        now["state"]["conflicted"] = {"40": {"status": "escalated", "why": "dependency"}}
        self.assertIn("without merging the default branch while a dependency file in conflict holds",
                      ra.effects(now)["continue"])
        gh = FakeGitHub(now)
        ra.act(gh, {**now, "mode": "classify"}, "", "continue")
        self.assertIn("without merging the default branch: that merge is yours", gh.posts[0][1])

    def test_continue_on_a_conflicted_pr_that_moved_answers_instead(self):
        # A push since intake: another head, which the conflict sweep tries itself.
        intake = {**self.conflicted(), "mode": "classify"}
        gh = FakeGitHub(self.conflicted("b" * 40))
        got = ra.act(gh, intake, "", "continue", retry=True)
        self.assertEqual(got["did"], "refused")
        self.assertEqual(gh.dispatches, [])

    def test_a_failed_resolve_dispatch_releases_the_claim(self):
        now = self.conflicted()
        gh = FakeGitHub(now, fail_dispatch=True)
        with self.assertRaises(ra.Failed):
            ra.act(gh, {**now, "mode": "classify"}, "", "continue")
        self.assertEqual(gh.marker(1), {"v": 1, "from": T1, "release": 901})

    def test_a_failed_revise_dispatch_releases_the_claim(self):
        now = reading(row="code PR", actions=("answer", "revise", "unclear"), label=None, target=40,
                      prs=[{"number": 40, "kind": "impl", "draft": True, "head": "a" * 40, "labels": []}])
        gh = FakeGitHub(now, fail_dispatch=True)
        with self.assertRaises(ra.Failed):
            ra.act(gh, {**now, "mode": "classify"}, "", "revise")
        self.assertEqual(gh.marker(1), {"v": 1, "from": T1, "release": 901})

    def test_continue_releases_a_waiting_held_or_stalled_issue(self):
        for row, label in (("wait", "factory:wait"), ("held follow-up", "factory:ready-to-plan"),
                           ("in flight, no run", "factory:triage")):
            with self.subTest(row=row):
                now = reading(row=row, label=label)
                gh = FakeGitHub(now)
                got = ra.act(gh, {**now, "mode": "classify"}, "Going ahead.", "continue")
                self.assertEqual(got, {"did": "continue", "comment": 901})
                self.assertEqual(gh.dispatches,
                                 [("factory-release.yml", {"issue_number": 7, "requester": "cd", "claim": 901})])
                self.assertEqual(gh.marker(0)["action"], "continue")
                # What it starts, which the release run checks again when it starts.
                self.assertEqual(gh.marker(0)["route"], list(ra.continue_route(now)))

    def test_a_retry_never_continues_into_something_else(self):
        # Read in wait (triage again); by the retry the issue is in flight with no run (start the plan again): the
        # enum is still allowed, but continue would do something else, so it answers with what changed.
        intake = {**reading(row="wait", label="factory:wait"), "mode": "classify"}
        now = reading(row="in flight, no run", label="factory:ready-to-plan")
        gh = FakeGitHub(now)
        got = ra.act(gh, intake, "Going ahead.", "continue", retry=True)
        self.assertEqual((got["did"], got["action"], gh.dispatches), ("refused", "continue", []))
        self.assertEqual(gh.marker(0)["action"], "answer")
        text = gh.posts[0][1]
        self.assertIn("going on here triages the issue again", text)
        self.assertIn("its label changed", text)
        self.assertIn("going on now starts planning again", text)
        # The same effect after the move: a retry acts on it.
        gh = FakeGitHub(reading(row="wait", label="factory:wait", owed=()))
        moved_too = {**intake, "state": {**intake["state"], "prs": [{"number": 40}]}}
        self.assertEqual(ra.act(gh, moved_too, "Going ahead.", "continue", retry=True)["did"], "continue")
        # Another row that starts the same thing: wait and an in-flight factory:triage both triage again.
        gh = FakeGitHub(reading(row="in flight, no run", label="factory:triage"))
        self.assertEqual(ra.act(gh, intake, "Going ahead.", "continue", retry=True)["did"], "continue")
        # Continue wasn't offered when the reply was read: never acted on, and said so.
        unoffered = {**reading(row="anything else", label=None, actions=("answer", "unclear")), "mode": "classify"}
        gh = FakeGitHub(reading(row="wait", label="factory:wait"))
        got = ra.act(gh, unoffered, "Going ahead.", "continue", retry=True)
        self.assertEqual((got["did"], gh.dispatches), ("refused", []))
        self.assertIn("going on here wasn't something it could do", gh.posts[0][1])

    def test_a_retry_never_restarts_another_stop_or_lifts_another_halt(self):
        # The same stage asking again (another plan or PR in its marker), or the halt set again: another target.
        asked = {**reading(), "mode": "classify"}
        asked["state"]["stage_comment"] = 500
        later = reading()
        later["state"]["stage_comment"] = 501
        gh = FakeGitHub(later)
        self.assertEqual(ra.act(gh, asked, "Going ahead.", "continue", retry=True)["did"], "refused")
        self.assertEqual(gh.dispatches, [])
        # CD never says a thing twice unless nothing else can work: the refusal names the newer question (a readable
        # one changed since intake is read again, OptionShortcut), which is CD's to answer, rather than asking for the
        # reply again.
        self.assertIn("Not done: the factory asked a newer question while it read your reply "
                      "([here](https://github.com/o/r/issues/7#issuecomment-501)), and your reply was to what came "
                      "before it, so it isn't taken as this one's answer. It waits for your answer there.",
                      gh.posts[0][1])
        self.assertNotIn("again", gh.posts[0][1].split("-->", 1)[1])
        halted = {**reading(row="halted", label="factory:ready-to-plan"), "mode": "classify"}
        halted["state"].update(halted="factory:pause", halt_at=T1)
        again = reading(row="halted", label="factory:ready-to-plan")
        again["state"].update(halted="factory:pause", halt_at=T2)
        gh = FakeGitHub(again)
        self.assertEqual(ra.act(gh, halted, "Carry on.", "continue", retry=True)["did"], "refused")
        self.assertEqual(gh.lifts, [])
        self.assertIn("Since then the halt was set again,", gh.posts[0][1])

    def test_a_first_route_change_reads_again_and_a_refusal_keeps_the_held_step(self):
        # factory:needs-repro added: the label is the same, but going on now starts reproduction, not planning. The
        # first read dispatches the handler again rather than refusing.
        intake = {**reading(row="in flight, no run", label="factory:ready-to-plan"), "mode": "classify"}
        now = reading(row="in flight, no run", label="factory:ready-to-plan")
        now["state"]["labels"] = ["factory:ready-to-plan", "factory:needs-repro"]
        gh = FakeGitHub(now)
        got = ra.act(gh, intake, "Going ahead.", "continue")
        self.assertEqual((got["did"], gh.posts), ("re-read", []))
        self.assertEqual(gh.dispatches[0][1]["retry"], "true")
        # Whatever the classifier picked: an answer that going on would start planning is stale too.
        gh = FakeGitHub(now)
        self.assertEqual(ra.act(gh, intake, "It would start planning.", "answer")["did"], "re-read")
        # On the retry it answers. A held plan stays held: it may now need reproduction first, and CD's next reply,
        # which the answer asks for, settles it.
        held = {"workflow": "factory-plan.yml", "item": 7, "run": 77, "at": T1}
        now["state"]["owed"] = [held]
        gh = FakeGitHub(now)
        got = ra.act(gh, intake, "Going ahead.", "continue", retry=True)
        self.assertEqual((got["did"], gh.reruns), ("refused", []))
        self.assertNotIn("owed", gh.marker(0))

    def test_continue_under_a_halt_lifts_it(self):
        now = reading(row="halted", label="factory:ready-to-plan")
        now["state"]["halted"] = "factory:pause"
        gh = FakeGitHub(now)
        got = ra.act(gh, {**now, "mode": "classify"}, "Carry on.", "continue")
        self.assertEqual(got, {"did": "lift", "comment": 901})
        self.assertEqual(gh.lifts, [7])
        # Its own action word: no run cites it, so the sweep must never read it as stranded.
        self.assertEqual(gh.marker(0)["action"], "lift")
        self.assertIn("**Lifting** `factory:pause`", gh.posts[0][1])

    def test_a_failed_lift_gives_the_reply_back(self):
        # The sweep never checks a lift (it starts no run), so one that fails releases its claim: the reply waits.
        now = reading(row="halted", label="factory:ready-to-plan")
        now["state"]["halted"] = "factory:pause"
        gh = FakeGitHub(now)

        def broken(issue):
            raise ra.Failed("halt.py undo 7: HTTP 502")
        gh.lift = broken
        # Still halted: nothing changed, the reply goes back. Its notice is said: the run adds none (exit 1).
        with self.assertRaises(ra.Reported):
            ra.act(gh, {**now, "mode": "classify"}, "Carry on.", "continue")
        self.assertEqual(gh.marker(1), {"v": 1, "from": T1, "release": 901})
        self.assertIn("didn't lift `factory:pause`", gh.posts[1][1])
        # The label off already: the lift is part done, so the reply stays answered and CD hears what to check.
        gh = FakeGitHub(now)
        gh.lift, gh.still_halted = broken, False
        with self.assertRaises(ra.Reported):
            ra.act(gh, {**now, "mode": "classify"}, "Carry on.", "continue")
        self.assertIsNone(gh.marker(1))
        self.assertIn("`factory:pause` is off, but the factory couldn't finish lifting it", gh.posts[1][1])
        # Not known (the read failed): the same, never a release that could read the reply in another state.
        gh = FakeGitHub(now)
        gh.lift, gh.still_halted = broken, None
        with self.assertRaises(ra.Reported):
            ra.act(gh, {**now, "mode": "classify"}, "Carry on.", "continue")
        self.assertIsNone(gh.marker(1))
        self.assertIn("`factory:pause` may be off", gh.posts[1][1])

    def test_a_refused_rerun_is_said(self):
        # The answer settles the held step; when GitHub refuses its re-run, CD reads that on the issue, with the run.
        now = reading(owed=[{"workflow": "factory-plan.yml", "item": 7, "run": 70, "at": T1},
                            {"workflow": "factory-gate.yml", "item": 40, "run": 71, "at": T1}])
        gh = FakeGitHub(now)

        def refused(run):
            if run == 70:
                raise ra.Failed("HTTP 403: too old to re-run")
            gh.reruns.append(run)
        gh.rerun = refused
        got = ra.act(gh, {**now, "mode": "classify"}, "Plan B.", "answer")
        self.assertEqual(got["reran"], [71])
        self.assertEqual(gh.marker(0)["owed"], {"rerun": [70, 71]})
        self.assertEqual(gh.posts[1][0], 7)
        self.assertIn("The held `factory-plan.yml` didn't start again: GitHub refused its re-run (HTTP 403: too old to "
                      "re-run). Re-run [its run](https://github.com/o/r/actions/runs/70) yourself", gh.posts[1][1])
        # When whether a newer run replaced it can't be read, nothing is re-run, and CD is told to check first.
        gh = FakeGitHub(now)

        def unknown(workflow, item, run):
            raise ra.Failed("HTTP 502")
        gh.newer = unknown
        got = ra.act(gh, {**now, "mode": "classify"}, "Plan B.", "answer")
        self.assertEqual((got["reran"], gh.reruns), ([], []))
        self.assertIn("couldn't tell whether a newer run replaced it (HTTP 502). If none did, re-run", gh.posts[1][1])

    def test_a_claim_over_two_threads_goes_on_the_issue(self):
        # A PR's ledger is read only while it's open: a claim that also consumes the issue's replies stays on the issue.
        both = reading(replies=[pending(11), {**pending(12), "on": 40}])
        gh = FakeGitHub(both)
        ra.act(gh, {**both, "mode": "classify"}, "Plan B.", "answer")
        self.assertEqual(gh.posts[0][0], 7)
        one = reading(replies=[{**pending(12), "on": 40}])
        gh = FakeGitHub(one)
        ra.act(gh, {**one, "mode": "classify"}, "Plan B.", "answer")
        self.assertEqual(gh.posts[0][0], 40)

    def code_pr(self, label=None, draft=True, unfinished=None, pr_labels=(), kind="impl", row="code PR"):
        prs = [{"number": 40, "kind": kind, "draft": draft, "head": "a" * 40, "labels": list(pr_labels)}]
        now = reading(row=row, label=label, actions=("answer", "revise", "carry-on", "unclear"), target=40, prs=prs)
        now["state"]["labels"] = [label] if label else []
        now["state"]["unfinished"] = unfinished or {}
        return now

    def test_carry_on_by_what_is_left(self):
        rec = {"v": 1, "pr": 40, "head": "a" * 40, "run": 5, "left": "phase 3",
               "plan": "docs/current_work/sdlc-lite/d9_x_plan.md"}
        for name, now, case, dispatched, dispatches in (
                ("ready", self.code_pr(label="factory:review-capped", row="review-capped"), "ready", [], None),
                ("merge", self.code_pr(draft=False), "merge", [], None),
                ("explain", self.code_pr(kind="plan", draft=False, row="plan PR"), "explain", [], None),
                ("gate", self.code_pr(label="factory:gate", row="gate"), "gate",
                 [("factory-gate.yml", {"pr": 40, "requester": "cd", "claim": 901, "head": "a" * 40})],
                 {"workflow": "factory-gate.yml", "item": 40}),
                ("continue", self.code_pr(unfinished={"40": rec}), "continue",
                 [("factory-implement.yml", {"issue_number": 7, "continue_pr": 40,
                                             "plan": "docs/current_work/sdlc-lite/d9_x_plan.md"})],
                 {"workflow": "factory-implement.yml", "item": 7})):
            with self.subTest(case=name):
                gh = FakeGitHub(now)
                got = ra.act(gh, {**now, "mode": "classify", "carry_on": ra.classified(now)}, "", "carry-on")
                self.assertEqual((got["did"], got["case"]), ("carry-on", case))
                self.assertEqual(gh.dispatches, dispatched)
                marker = gh.marker(0)
                self.assertEqual(marker["action"], "carry-on")
                # Claimed first, naming what it dispatches: the sweep finds the run by it.
                self.assertEqual(marker.get("dispatches"), dispatches)
                self.assertEqual(gh.readied, [40] if case == "ready" else [])
                if name == "ready":
                    self.assertIn((7, "factory:review-capped"), gh.unlabels)

    def test_a_failed_carry_on_dispatch_releases_its_claim(self):
        now = self.code_pr(label="factory:gate", row="gate")
        gh = FakeGitHub(now, fail_dispatch=True)
        with self.assertRaises(ra.Failed):
            ra.act(gh, {**now, "mode": "classify"}, "", "carry-on")
        self.assertEqual(gh.marker(1), {"v": 1, "from": T1, "release": 901})

    def test_accepting_the_findings_records_the_head_ready_in_the_claim(self):
        # No mark here: the claim records the head ready (a stop record, factory-ci.yml reads it), and factory-ci.yml
        # is asked to read CI on it, which marks the draft ready once CI passes (CD, 2026-12-16).
        now = self.code_pr(label="factory:review-capped", row="review-capped")
        gh = FakeGitHub(now)
        ra.act(gh, {**now, "mode": "classify"}, "", "carry-on")
        head = next(p["head"] for p in now["state"]["prs"] if p["number"] == 40)
        record = gh.marker(0, "stopped")
        self.assertEqual((record["pr"], record["head"], record["work"], record["ready"]), (40, head, "done", True))
        self.assertEqual(gh.marker(0)["action"], "carry-on")
        self.assertEqual(gh.readied, [40])
        self.assertIn("once CI passes on it", gh.posts[0][1])

    def test_carry_on_does_only_what_was_classified(self):
        rec = {"v": 1, "pr": 40, "head": "a" * 40, "run": 5, "left": "x"}
        before = self.code_pr(unfinished={"40": rec})
        now = self.code_pr()  # the record went (a push): it would mark the draft ready instead
        gh = FakeGitHub(now)
        got = ra.act(gh, {**before, "mode": "classify", "carry_on": ra.classified(before)}, "", "carry-on", retry=True)
        self.assertEqual(got["did"], "refused")
        self.assertEqual((gh.dispatches, gh.readied), ([], []))
        self.assertIn("changed while the factory read your reply", gh.posts[0][1])
        # It asks CD only with why: the reply was about what it would have done, not what it would do now.
        self.assertIn("which your reply wasn't about: say so if you want it.", gh.posts[0][1])

    def test_a_held_segment_is_resumed_not_marked_ready(self):
        held = [{"workflow": "factory-implement.yml", "item": 7, "run": 70, "at": T1}]
        now = self.code_pr()
        now["state"]["owed"] = held
        gh = FakeGitHub(now)
        got = ra.act(gh, {**now, "mode": "classify"}, "", "carry-on")
        self.assertEqual(got["case"], "resume")
        self.assertEqual((gh.reruns, gh.readied), ([70], []))
        self.assertEqual(gh.marker(0)["owed"], {"rerun": [70]})
        # The run it re-runs isn't one it drops: the reply says only that it's starting.
        self.assertNotIn("won't start", gh.posts[0][1])

    def test_a_head_with_work_left_is_never_marked_ready(self):
        # Nothing is marked ready that isn't (CD, 2026-12-15): review-capped, but its head still has unfinished work
        # (a revision that ran out of time, or a head that moved past an unfinished stop with no record it got done).
        now = self.code_pr(label="factory:review-capped", row="review-capped")
        now["state"]["heads"] = {"40": "execution"}
        self.assertEqual(ra.carry_on_case(now), ("unfinished", 40))
        gh = FakeGitHub(now)
        got = ra.act(gh, {**now, "mode": "classify", "carry_on": ra.classified(now)}, "", "carry-on")
        self.assertEqual((got["case"], gh.readied, gh.dispatches), ("unfinished", [], []))
        self.assertIn("still has unfinished work", gh.posts[0][1])
        self.assertNotIn("mark it ready yourself once", gh.posts[0][1])
        self.assertNotIn((7, "factory:review-capped"), gh.unlabels)
        self.assertIn("unfinished work", ra.effects(now)["carry-on"])
        # A head the PR's stop records don't cover (a push no stop reported) is parked, not marked ready.
        now["state"]["heads"] = {"40": "unrecorded"}
        self.assertEqual(ra.carry_on_case(now), ("parked", 40))
        # A finished head, or a PR from before these records, is marked ready as before.
        for state in ("done", "unknown"):
            now["state"]["heads"] = {"40": state}
            self.assertEqual(ra.carry_on_case(now), ("ready", 40))
        # The unfinished stop at the head itself is carried on, not refused.
        rec = {"v": 1, "pr": 40, "head": "a" * 40, "run": 5, "left": "x"}
        now = self.code_pr(label="factory:review-capped", row="review-capped", unfinished={"40": rec})
        now["state"]["heads"] = {"40": "execution"}
        self.assertEqual(ra.carry_on_case(now), ("continue", 40))
        # A question stop's record (asked) waits for CD's answer to the question: carrying on never continues it.
        now = self.code_pr(label="factory:review-capped", row="review-capped", unfinished={"40": {**rec, "asked": True}})
        now["state"]["heads"] = {"40": "execution"}
        self.assertEqual(ra.carry_on_case(now), ("unfinished", 40))

    def test_carrying_on_with_kept_requests_revises_them(self):
        # CD never says a thing twice (CD, 2026-12-15): a revision that ran out of time kept CD's requests (the ledger's
        # kept). Carrying on starts the revision that answers them, with this reply among them, before anything is
        # marked ready or merged: never "mark it ready yourself".
        for name, now in (("review-capped", self.code_pr(label="factory:review-capped", row="review-capped")),
                          ("ready already", self.code_pr(draft=False)),
                          ("spec", self.code_pr(kind="spec", draft=False, row="spec PR"))):
            with self.subTest(name):
                now["state"]["kept"] = {"40": 2}
                now["state"]["heads"] = {"40": "revision"}
                self.assertEqual(ra.carry_on_case(now), ("revise", 40))
                self.assertIn("answers the 2 request(s) its last revision kept", ra.effects(now)["carry-on"])
                self.assertIn("and the 2 request(s) its last revision kept", ra.effects(now)["revise"])
                gh = FakeGitHub(now)
                got = ra.act(gh, {**now, "mode": "classify", "carry_on": ra.classified(now)}, "", "carry-on")
                workflow = "factory-revise-doc.yml" if name == "spec" else "factory-revise.yml"
                self.assertEqual((got["case"], gh.readied, gh.dispatches),
                                 ("revise", [], [(workflow, {"pr": 40, "requester": "cd", "claim": 901})]))
                # The claim is a revision's in the ledger: it takes CD's reply as a request, and the run cites it. It
                # names the PR as CD's carry-on, which the revision finishes (finish_carry_on).
                claim = markers.read({"user": {"id": APP, "type": "Bot"}, "body": gh.posts[0][1]}, "replies", APP)
                self.assertEqual((claim["action"], claim["carry_on"]), ("revise", 40))
                # Only a draft code PR's revision is promised the ready.
                then = ", and marks the draft ready once it finishes with nothing left" if name == "review-capped" else ""
                self.assertIn("**Carrying on:** the factory starts a revision of #40, which answers the 2 request(s) "
                              f"its last revision kept, with this reply among them{then}.", gh.posts[0][1])
                self.assertEqual(ra.effects(now)["carry-on"].endswith("with this reply among them" + then), True)
        # Once a revision answered them (kept is empty), a finished head is marked ready as before, and so is the head
        # the timed-out revision left when the next one only answered (no commit, so no stop record of its own): the
        # ledger says its requests were answered.
        now = self.code_pr(label="factory:review-capped", row="review-capped")
        for head in ("done", "revision"):
            now["state"]["kept"], now["state"]["heads"] = {}, {"40": head}
            self.assertEqual(ra.carry_on_case(now), ("ready", 40))
        # Execution work left there still isn't.
        now["state"]["heads"] = {"40": "execution"}
        self.assertEqual(ra.carry_on_case(now), ("unfinished", 40))
        # A retry that pushed and finished: the revise writer takes factory:review-capped off, as after any revision
        # CD asked for, so carry-on parks the draft for CD to mark ready (no review stopped with findings open).
        now = self.code_pr(row="code PR")
        now["state"]["kept"], now["state"]["heads"] = {}, {"40": "done"}
        self.assertEqual(ra.carry_on_case(now), ("parked", 40))

    def finished(self, **state):
        now = self.code_pr(row="code PR")
        now["pending"] = []
        now["state"].update({"kept": {}, "heads": {"40": "done"}, **state})
        return now

    def test_a_finished_carry_on_revision_is_marked_ready(self):
        # CD said carry on, which means finish it (CD, 2026-12-16): a revision it started that leaves nothing to do
        # marks the draft ready, as carry-on does; parking it would be a step CD didn't ask for. The revise writer
        # has taken factory:review-capped off by then (parked), or it hasn't (ready): either is finished.
        for label in (None, "factory:review-capped"):
            now = self.finished(label=label, labels=[label] if label else [])
            self.assertEqual(ra.carried_on_finished(now, 40), (True, ""))
        # A timed-out revision's head whose requests a later revision answered (none kept) is finished too.
        self.assertEqual(ra.carried_on_finished(self.finished(heads={"40": "revision"}), 40), (True, ""))
        # Nothing is marked ready that isn't: any work left, and it stays a draft.
        rec = {"v": 1, "pr": 40, "head": "a" * 40, "run": 5, "left": "x"}
        owed = [{"workflow": "factory-implement.yml", "run": 7}]
        halted = self.finished(halted="factory:pause")
        moved_row = self.finished()
        moved_row["row"], moved_row["actions"] = "halted", ["answer", "unclear"]
        newer = self.finished()
        newer["pending"] = [pending(12)]
        for why, now in (("requests a revision kept", self.finished(kept={"40": 1})),
                         ("newer replies of yours wait", newer),
                         ("`factory-revise.yml` is working on it",
                          self.finished(working=[{"workflow": "factory-revise.yml", "run": 8, "status": "queued"}])),
                         ("it's under `factory:pause`", halted),
                         ("it's under `factory:stop`", self.finished(prs=[{"number": 40, "kind": "impl", "draft": True,
                                                                           "head": "a" * 40,
                                                                           "labels": ["factory:stop"]}])),
                         ("carry-on isn't something its state offers now (halted)", moved_row),
                         ("no record that its work is done (execution)", self.finished(heads={"40": "execution"})),
                         ("no record that its work is done (unrecorded)", self.finished(heads={"40": "unrecorded"})),
                         ("no record that its work is done (unknown)", self.finished(heads={"40": "unknown"})),
                         ("carry-on would gate", self.finished(label="factory:gate")),
                         ("carry-on would resume", self.finished(owed=owed)),
                         ("carry-on would continue", self.finished(unfinished={"40": rec})),
                         ("is ready already", None)):
            with self.subTest(why):
                if now is None:
                    now = self.finished()
                    now["state"]["prs"][0]["draft"] = False
                done, said = ra.carried_on_finished(now, 40)
                self.assertFalse(done)
                self.assertIn(why, said)
        # The PR moved on from the head the revision left: not that revision's to finish.
        self.assertEqual(ra.carried_on_finished(self.finished(), 40, head="a" * 40), (True, ""))
        self.assertEqual(ra.carried_on_finished(self.finished(), 40, head="b" * 40),
                         (False, "#40's head moved since the revision"))

    def test_finish_carry_on_marks_only_a_carry_ons_finished_revision(self):
        def claim(**extra):
            payload = {"v": 1, "from": T1, "action": "revise", "replies": {"comment": [11]}, **extra}
            return {"id": 901, "user": {"id": APP, "type": "Bot"}, "created_at": T2,
                    "body": markers.marker("replies", payload) + "\n**Carrying on.**"}
        now = self.finished(label="factory:review-capped", labels=["factory:review-capped"])
        now["item"]["issue"] = 7
        now["claims"] = [{"id": 901, "released": False, "action": "revise"}]
        # CD's revise (no carry_on), or a carry-on for another PR: never marked ready here.
        for c in (claim(), claim(carry_on=41)):
            gh = FakeGitHub(now)
            gh.claims = {901: c}
            self.assertEqual(ra.finish_carry_on(gh, 40, 901, mark=True, result={"status": "done"}),
                             (False, "the revision wasn't one CD's carry-on started"))
            self.assertEqual((gh.readied, gh.posts), ([], []))
        gh = FakeGitHub(now)
        gh.claims = {901: claim(carry_on=40)}
        done_result = {"status": "done", "responses": [{"request": "x", "action": "done", "note": "Done."}],
                       "findings": [{"severity": "minor", "location": "a.py", "summary": "A nit."}]}
        # The check alone writes nothing.
        self.assertEqual(ra.finish_carry_on(gh, 40, 901, result=done_result), (True, ""))
        self.assertEqual((gh.readied, gh.posts, gh.unlabels), ([], [], []))
        self.assertEqual(ra.finish_carry_on(gh, 40, 901, mark=True, result=done_result), (True, ""))
        self.assertEqual((gh.readied, gh.unlabels), ([40], [(7, "factory:review-capped")]))
        (number, body), = gh.posts
        self.assertEqual(number, 40)
        self.assertIn("**Carried on:** the revision your carry-on started finished with nothing left", body)
        # The revise run posts it: its footer names that workflow, not the reply handler's.
        self.assertTrue(body.endswith("\n\n<sub>factory revise · [run](https://run)</sub>"), body)
        # It read the item without its own run.
        self.assertEqual(gh.read_items[-1], ("pr-40", None))
        # Work left: the check says why, and nothing is marked. A response that asks CD, a merge left undone, or a
        # claim handed back since, the same.
        left = self.finished(kept={"40": 2})
        left["claims"] = now["claims"]
        released = copy.deepcopy(now)
        released["claims"] = [{"id": 901, "released": True, "action": "revise"}]
        asks = {"responses": [{"request": "x", "action": "needs-your-call", "note": "Which one?"}]}
        serious = {**done_result, "findings": [{"severity": "major", "location": "a.py", "summary": "Broken."}]}
        for why, state, kw in (("requests a revision kept", left, {}),
                               ("a response needs your call", now, {"result": {**done_result, **asks}}),
                               ("a serious finding open", now, {"result": serious}),
                               ("didn't finish done", now, {"result": {**done_result, "status": "escalated"}}),
                               ("the default branch still needs merging in", now, {"merge_skipped": "dependency"}),
                               ("a production gate is still to pass", now, {"gate": "G2"}),
                               ("whether a production gate is left couldn't be read", now, {"gate": "unknown"}),
                               ("doesn't merge cleanly", now, {"merges": False}),
                               ("doesn't merge cleanly", now, {"merges": None}),
                               ("the carry-on's claim was handed back", released, {})):
            with self.subTest(why):
                gh = FakeGitHub(state)
                gh.claims = {901: claim(carry_on=40)}
                gh.merges = kw.pop("merges", True)
                kw.setdefault("result", done_result)
                done, said = ra.finish_carry_on(gh, 40, 901, mark=True, run_id=66, **kw)
                self.assertFalse(done)
                self.assertIn(why, said)
                self.assertEqual((gh.readied, gh.posts), ([], []))
        # A PR marked ready before: there's no draft to keep, so nothing is said of one, whatever the revision left
        # (the incubator's PR #558, 2026-12-26, was told it "is ready already, so it stays a draft").
        for state, kw in ((now, {}), (left, {}), (now, {"gate": "G2"}), (now, {"result": {**done_result, **asks}})):
            ready = copy.deepcopy(state)
            ready["state"]["prs"][0]["draft"] = False
            with self.subTest(ready=kw):
                gh = FakeGitHub(ready)
                gh.claims = {901: claim(carry_on=40)}
                kw.setdefault("result", done_result)
                self.assertEqual(ra.finish_carry_on(gh, 40, 901, mark=True, run_id=66, **kw), (False, ra.READY_ALREADY))
                self.assertEqual((gh.readied, gh.posts), ([], []))

    def test_a_ready_pr_is_no_draft_that_waits(self):
        # The job says why a draft stays one only on "not finished".
        with unittest.mock.patch.dict(os.environ, {"GH_REPO": "o/r"}), \
                unittest.mock.patch.object(ra, "finish_carry_on", return_value=(False, ra.READY_ALREADY)), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ra.main(["finish-carry-on", "40", "901"]), 0)
        self.assertEqual(out.getvalue().split("\n")[0], "ready already")

    def test_marking_needs_the_revisions_head_and_result(self):
        # A manual re-run can't mark a different head, or a revision still waiting on CD: --mark needs both.
        with unittest.mock.patch.dict(os.environ, {"GH_REPO": "o/r"}), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(ra.main(["finish-carry-on", "40", "901", "--mark"]), 2)
            self.assertEqual(ra.main(["finish-carry-on", "40", "901", "--head", "a" * 40, "--mark"]), 2)

    def test_a_retired_comparison_is_not_continued(self):
        rec = {"v": 1, "pr": 40, "head": "a" * 40, "run": 5, "left": "x", "advisor": "opus"}
        self.assertEqual(ra.carry_on_case(self.code_pr(unfinished={"40": rec})), ("retired", 40))

    def test_a_moved_head_is_no_unfinished_continue(self):
        rec = {"v": 1, "pr": 40, "head": "b" * 40, "run": 5, "left": "x"}
        self.assertEqual(ra.carry_on_case(self.code_pr(unfinished={"40": rec})), ("parked", 40))

    def test_only_review_capped_says_the_work_is_finished(self):
        # Any other draft may have phases left (a gate's next segment that never started): it stays parked.
        self.assertEqual(ra.carry_on_case(self.code_pr()), ("parked", 40))
        self.assertEqual(ra.carry_on_case(self.code_pr(label="factory:review-capped", row="review-capped")),
                         ("ready", 40))
        gh = FakeGitHub(self.code_pr())
        got = ra.act(gh, {**self.code_pr(), "mode": "classify"}, "", "carry-on")
        self.assertEqual((got["case"], gh.readied, gh.dispatches), ("parked", [], []))

    def test_a_ready_pr_still_loses_a_stale_review_cap(self):
        now = self.code_pr(draft=False, label="factory:review-capped", row="review-capped")
        gh = FakeGitHub(now)
        ra.act(gh, {**now, "mode": "classify"}, "", "carry-on")
        self.assertIn((7, "factory:review-capped"), gh.unlabels)

    def test_a_revision_is_of_the_pr_the_reply_was_read_about(self):
        now = self.code_pr()
        gh = FakeGitHub(now)
        got = ra.act(gh, {**now, "mode": "classify", "target": 41}, "", "revise", retry=True)
        self.assertEqual((got["did"], gh.dispatches), ("refused", []))

    def test_releasing_a_follow_up_flagged_for_reproduction_says_so(self):
        now = reading(row="held follow-up", label="factory:ready-to-plan")
        now["state"]["labels"] = ["factory:ready-to-plan", "factory:needs-repro"]
        self.assertIn("reproduction", ra.effects(now)["continue"])

    def test_a_decision_clears_escalated(self):
        now = self.code_pr(pr_labels=["factory:escalated"])
        gh = FakeGitHub(now)
        ra.act(gh, {**now, "mode": "classify"}, "", "carry-on")
        self.assertIn((40, "factory:escalated"), gh.unlabels)
        # An answer is no decision: the label stays.
        gh = FakeGitHub(now)
        ra.act(gh, {**now, "mode": "classify"}, "Here's why.", "answer")
        self.assertEqual(gh.unlabels, [])

    def test_the_classifier_sees_what_each_action_does(self):
        eff = ra.effects(reading(row="held follow-up", label="factory:ready-for-dispatch"))
        self.assertIn("implementation", eff["continue"])
        eff = ra.effects(self.code_pr(label="factory:gate", row="gate"))
        self.assertIn("fresh production gate", eff["carry-on"])
        self.assertNotIn("continue", eff)
        held = reading(row="wait", label="factory:wait", owed=[{"workflow": "factory-plan.yml", "item": 7, "run": 70}])
        self.assertIn("then starts the held `factory-plan.yml`", ra.effects(held)["answer"])

    def test_under_a_halt_the_replies_say_which_came_after_it(self):
        import tempfile
        now = reading(row="halted", replies=[pending(11), {**pending(12), "created_at": "2026-12-14T13:00:00Z"}])
        now["state"].update(halted="factory:pause", halt_at="2026-12-14T12:30:00Z")
        with tempfile.TemporaryDirectory() as d:
            ra.intake({**now, "thread": []}, d, diff="diff --git a/x b/x\n+y\n", diff_of=40)
            ctx = json.loads((pathlib.Path(d) / "reply-context.json").read_text())
        self.assertEqual([r["after_halt"] for r in ctx["replies"]], [False, True])
        self.assertEqual(ctx["diff"]["pr"], 40)
        self.assertIn("effects", ctx)
        # The issue's body is evidence the classifier gets beside the thread.
        with tempfile.TemporaryDirectory() as d:
            ra.intake({**now, "thread": [], "body": "1. Proposal one."}, d)
            self.assertEqual(json.loads((pathlib.Path(d) / "reply-context.json").read_text())["body"], "1. Proposal one.")

    def test_the_classifier_never_reads_a_credential_in_the_diff(self):
        import tempfile
        now = reading()

        def context(diff):
            with tempfile.TemporaryDirectory() as d:
                ra.intake({**now, "thread": []}, d, diff=diff, diff_of=40)
                return json.loads((pathlib.Path(d) / "reply-context.json").read_text())["diff"]["text"]
        # A secret file's lines go, its name stays; the rest of the diff is read as it was.
        text = context("diff --git a/api/.env b/api/.env\n-DB_PASSWORD=hunter2\n+DB_PASSWORD=swordfish\n"
                       "diff --git a/certs/tls.key b/certs/tls.key\n-abc\n"
                       "diff --git a/api/x.py b/api/x.py\n+x = 1\n")
        self.assertNotIn("hunter2", text)
        self.assertNotIn("swordfish", text)
        self.assertNotIn("abc", text)
        self.assertIn("diff --git a/api/.env b/api/.env [its lines aren't shown: it may hold credentials]", text)
        self.assertIn("+x = 1", text)
        # A named env file and its example are env files too, and a path git quotes is one this can't read.
        text = context("diff --git a/docker/alert.env.example b/docker/alert.env.example\n+QT_HC_URL=https://x/uuid-1\n"
                       "diff --git \"a/x\\ty/.env\" \"b/x\\ty/.env\"\n+PASSWORD=hunter2\n"
                       "diff --git a/api/x.py b/api/x.py\n+x = 1\n")
        self.assertNotIn("uuid-1", text)
        self.assertNotIn("hunter2", text)
        self.assertIn("+x = 1", text)
        # A backup or direnv file is one too, and so is a header whose paths a space makes ambiguous.
        text = context("diff --git a/alert.env~ b/alert.env~\n+PW=one\ndiff --git a/.envrc b/.envrc\n+PW=two\n"
                       "diff --git a/x b/y.pem b/x b/y.pem\n-PW=three\ndiff --git a/api/x.py b/api/x.py\n+x = 1\n")
        for secret in ("one", "two", "three"):
            self.assertNotIn(f"PW={secret}", text)
        self.assertIn("+x = 1", text)
        # A header that quotes either side, and the project's own env file whatever its name (stack.env_file).
        from unittest import mock
        with mock.patch.object(ra, "env_file", return_value="config/runtime.conf"):
            text = context("diff --git a/k.txt \"b/k\\t.pem\"\n-KEYBODY\n"
                           "diff --git a/config/runtime.conf b/config/runtime.conf\n-DB_PASSWORD=four\n"
                           "diff --git a/api/x.py b/api/x.py\n+x = 1\n")
        self.assertNotIn("KEYBODY", text)
        self.assertNotIn("four", text)
        self.assertIn("+x = 1", text)
        # A key's backup is a key, and the configured env file counts as git names it.
        text = context("diff --git a/certs/pk.pem.bak b/certs/pk.pem.bak\n-MIIEbody\ndiff --git a/a.py b/a.py\n+x = 1\n")
        self.assertNotIn("MIIEbody", text)
        with mock.patch.object(ra.factory_settings, "load", return_value={"stack": {"env_file": "./config/./run.conf"}}):
            self.assertEqual(ra.env_file(), "config/run.conf")
        # Any other line that looks like a credential, added or removed, keeps the whole diff out.
        for line in ("-TOKEN = 'ghp_" + "A" * 36 + "'", "+-----BEGIN RSA PRIVATE KEY-----"):
            with self.subTest(line=line[:12]):
                self.assertEqual(context(f"diff --git a/a.py b/a.py\n{line}\n"),
                                 "[not shown: a line in it looks like a credential]")

    def test_a_carriage_return_in_a_hunk_starts_no_file(self):
        # The diff is read as bytes: a lone carriage return inside an env file's hunk stays in its line, so what
        # follows it is still the env file's, and hidden.
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            diff = pathlib.Path(d) / "pr.diff"
            diff.write_bytes(b"diff --git a/.env b/.env\n+A=1\rdiff --git a/x b/x\n+PASSWORD=hunter2\n")
            text = ra.screened(ra.read_diff(diff))
        self.assertNotIn("hunter2", text)

    def test_a_failed_dispatch_releases_the_claim(self):
        gh = FakeGitHub(reading(), fail_dispatch=True)
        with self.assertRaises(ra.Failed):
            ra.act(gh, {**reading(), "mode": "classify"}, "", "continue")
        self.assertEqual(gh.marker(1), {"v": 1, "from": T1, "release": 901})

    def test_an_action_the_state_doesnt_allow_is_an_answer(self):
        now = reading(row="wait", label="factory:wait")
        gh = FakeGitHub(now)
        got = ra.act(gh, {**now, "mode": "classify"}, "Starting.", "revise")
        self.assertEqual(got["did"], "refused")
        self.assertEqual(gh.marker(0)["action"], "answer")
        self.assertNotIn("Starting.", gh.posts[0][1])
        self.assertEqual(gh.dispatches, [])

    def test_a_bare_stop_gets_the_labels(self):
        now = reading(replies=[pending(11, "Stop!")])
        gh = FakeGitHub(now)
        self.assertEqual(ra.mode(now), "shortcut")
        ra.act(gh, {**now, "mode": "shortcut"})
        self.assertIn("`factory:pause`", gh.posts[0][1])
        self.assertEqual(gh.marker(0)["action"], "answer")
        self.assertEqual(ra.shortcut([pending(1, "please stop reviewing and carry on")]), None)

    def test_a_working_run_gets_one_acknowledgement(self):
        run = {"workflow": "factory-plan.yml", "run": 77, "status": "in_progress"}
        now = reading(working=[run])
        self.assertEqual(ra.mode(now), "defer")
        gh = FakeGitHub(now)
        got = ra.act(gh, {**now, "mode": "defer"})
        self.assertEqual(got["did"], "deferred")
        self.assertEqual(gh.marker(0), {"v": 1, "from": T1, "deferred": {"comment": [11]}})
        # The run it waits for, linked, and what ends the wait (nothing waits in silence, CD, 2026-12-15).
        self.assertIn("I'll act on your reply when the factory's [planning run](https://github.com/o/r/actions/runs/77) "
                      "on this ends.", gh.posts[0][1])
        # Once listed, it isn't acknowledged again.
        acked = reading(working=[run], replies=[pending(11, deferred=True)])
        self.assertEqual(ra.mode(acked), "none")
        self.assertEqual(ra.act(FakeGitHub(acked), {**acked, "mode": "defer"})["did"], "nothing")

    def test_a_gate_run_waiting_for_approval_says_cd_ends_the_wait(self):
        run = {"workflow": "factory-gate.yml", "run": 78, "status": "waiting"}
        now = reading(working=[run])
        gh = FakeGitHub(now)
        # A request for that gate (CD's carry-on) waits for it too: nothing starts beside it, and it runs after its drain.
        self.assertEqual(ra.act(gh, {**now, "mode": "defer"})["did"], "deferred")
        self.assertEqual(gh.dispatches, [])
        self.assertIn("The factory's [gate run](https://github.com/o/r/actions/runs/78) on this waits for your approval. "
                      "Approve or reject it there, and I'll act on your reply once the run ends.", gh.posts[0][1])

    def test_a_move_since_intake_reads_again_once(self):
        before = reading()
        now = reading(replies=[pending(11), pending(12)])
        gh = FakeGitHub(now)
        got = ra.act(gh, {**before, "mode": "classify"}, "B.", "continue")
        self.assertEqual(got["did"], "re-read")
        self.assertEqual(gh.dispatches,
                         [("factory-reply.yml", {"item": "7", "source": "drain", "retry": "true", "cutoff": T1})])
        self.assertEqual(gh.posts, [])
        # On the retry it acts, on the replies it read only; never a stage's restart, though, which reads the batch
        # again (AnswerOnAPr).
        gh = FakeGitHub(now)
        ra.act(gh, {**before, "mode": "classify"}, "B.", "answer", retry=True)
        self.assertEqual(gh.marker(0)["replies"], {"comment": [11]})

    def test_intakes_cutoff_holds(self):
        # A factory comment since intake would move a re-computed cutoff past the reply: act keeps intake's.
        now = {**reading(), "cutoff": T2}
        gh = FakeGitHub(now)
        ra.act(gh, {**reading(), "mode": "classify"}, "B.", "answer")
        self.assertEqual(gh.caps, [T1])
        self.assertEqual(gh.marker(0)["from"], T1)

    def test_a_deferral_whose_run_ended_leaves_the_replies_waiting(self):
        run = {"workflow": "factory-plan.yml", "run": 77, "status": "in_progress"}
        gh = FakeGitHub(reading())
        got = ra.act(gh, {**reading(working=[run]), "mode": "defer"}, retry=True)
        self.assertEqual(got["did"], "nothing")
        self.assertEqual((gh.posts, gh.dispatches), ([], []))

    def test_a_run_going_from_queued_to_in_progress_isnt_a_move(self):
        queued = reading(working=[{"workflow": "factory-plan.yml", "run": 77, "status": "queued"}])
        running = reading(working=[{"workflow": "factory-plan.yml", "run": 77, "status": "in_progress"}])
        self.assertEqual(ra.moved(queued, running), [])
        self.assertEqual(ra.moved(reading(), reading(label="factory:wait")), ["its label changed"])
        self.assertEqual(ra.moved(reading(), {"item": None}), ["the item is closed"])

    def test_nothing_left_to_do(self):
        gh = FakeGitHub({"item": None, "why": "closed"})
        self.assertEqual(ra.act(gh, {**reading(), "mode": "classify"}, "", "answer", retry=True)["did"], "nothing")
        gh = FakeGitHub(reading(replies=[]))
        self.assertEqual(ra.act(gh, {**reading(replies=[]), "mode": "classify"}, "x", "answer")["did"], "nothing")

    def test_a_held_step_runs_after_an_answer(self):
        # CD, 2026-12-15: an answer (or unclear) lets the held step run, with CD's reply in its thread.
        held = [{"workflow": "factory-plan.yml", "item": 7, "run": 70, "at": T1},
                {"workflow": "factory-implement.yml", "item": 7, "run": 71, "at": T1}]
        now = reading(row="wait", label="factory:wait", owed=held)
        gh = FakeGitHub(now)
        gh.stale = {71}  # CD started implement again meanwhile: that held run is stale
        got = ra.act(gh, {**now, "mode": "classify"}, "Noted.", "answer")
        self.assertEqual(gh.marker(0)["owed"], {"rerun": [70, 71]})
        self.assertEqual((got["reran"], gh.reruns), ([70], [70]))

    def test_cds_other_direction_drops_the_held_step(self):
        held = [{"workflow": "factory-plan.yml", "item": 7, "run": 70, "at": T1}]
        now = reading(owed=held)
        gh = FakeGitHub(now)
        ra.act(gh, {**now, "mode": "classify"}, "Going with B.", "continue")
        self.assertEqual(gh.marker(0)["owed"], {"dropped": [70]})
        self.assertIn("The held `factory-plan.yml` won't start", gh.posts[0][1])
        self.assertEqual(gh.reruns, [])

    def test_a_step_that_waits_for_a_gates_results_starts_only_once_they_are_given(self):
        held = {"workflow": "factory-implement.yml", "item": 7, "run": 70, "at": T1, "gate": "G2"}
        other = {"workflow": "factory-plan.yml", "item": 7, "run": 71, "at": T1}
        still = "**Still waiting for G2's results:**"
        for action, answer in (("answer", "Noted."), ("unclear", "Which one?"), ("continue", "")):
            with self.subTest(action):
                # A vague reply: it's answered, the step stays held, and the comment never reads as if it were taken.
                gh = FakeGitHub(reading(row="in flight", actions=("answer", "unclear"), owed=[{**held, "missing": True}, other]))
                got = ra.act(gh, {**gh.now, "mode": "classify"}, answer, action)
                self.assertEqual((gh.marker(0)["owed"], gh.reruns, got["reran"]), ({"rerun": [71]}, [71], [71]))
                self.assertIn(still, gh.posts[0][1])
        gh = FakeGitHub(reading(row="in flight", actions=("answer", "unclear"), owed=[{**held, "missing": True}]))
        ra.act(gh, {**gh.now, "mode": "classify"}, "Noted.", "answer")
        self.assertNotIn("owed", gh.marker(0))
        self.assertEqual(gh.reruns, [])
        # Given: it starts, and nothing says it waits.
        gh = FakeGitHub(reading(row="in flight", actions=("answer", "unclear"), owed=[held]))
        ra.act(gh, {**gh.now, "mode": "classify"}, "Got G2's results.", "answer")
        self.assertEqual((gh.marker(0)["owed"], gh.reruns), ({"rerun": [70]}, [70]))
        self.assertNotIn(still, gh.posts[0][1])
        # "Carry on" from a session isn't the results either: nothing starts, and the step stays held.
        pr = {"number": 40, "kind": "impl", "draft": True, "head": "c" * 40, "labels": []}
        for hold, case, reran in (({**held, "missing": True}, "waits", []), (held, "resume", [70])):
            with self.subTest(case):
                gh = FakeGitHub(reading(row="code PR", label="factory:x", actions=("answer", "unclear", "revise", "carry-on"),
                                        target=40, prs=[pr], owed=[hold]))
                self.assertEqual(ra.carry_on_case(gh.now), (case, 40))
                ra.act(gh, {**gh.now, "mode": "classify", "carry_on": ra.classified(gh.now)}, "", "carry-on")
                self.assertEqual((gh.reruns, gh.dispatches), (reran, []))
                self.assertEqual(gh.marker(0).get("owed"), {"rerun": [70]} if reran else None)
                self.assertEqual(still in gh.posts[0][1], not reran)
                self.assertEqual("Carrying on" in gh.posts[0][1], bool(reran))
                self.assertIn("nothing" if not reran else "starts the next segment", ra.effects(gh.now)["carry-on"])
        # The gate's label, left on by a removal that failed, never comes before a step held for that gate's results.
        for hold, case in ((held, "resume"), ({**held, "missing": True}, "waits"),
                           ({k: v for k, v in held.items() if k != "gate"}, "gate")):
            self.assertEqual(ra.carry_on_case(reading(row="code PR", label="factory:gate", target=40, prs=[pr], owed=[hold]))[0], case)
        # Of two held runs, only the one that waits for nothing more starts.
        gh = FakeGitHub(reading(row="code PR", label="factory:x", actions=("answer", "unclear", "revise", "carry-on"), target=40,
                                prs=[pr], owed=[{**held, "missing": True}, {**held, "run": 72, "gate": None}]))
        ra.act(gh, {**gh.now, "mode": "classify", "carry_on": ra.classified(gh.now)}, "", "carry-on")
        self.assertEqual((gh.marker(0)["owed"], gh.reruns), ({"rerun": [72]}, [72]))
        # A reply that asks for something else drops it, given or not.
        self.assertEqual(ra.settle(reading(owed=[{**held, "missing": True}]), "revise"), {"dropped": [70]})

    def test_a_bare_stop_settles_nothing(self):
        held = [{"workflow": "factory-plan.yml", "item": 7, "run": 70, "at": T1}]
        now = reading(replies=[pending(11, "stop")], owed=held)
        gh = FakeGitHub(now)
        ra.act(gh, {**now, "mode": "shortcut"})
        self.assertNotIn("owed", gh.marker(0))
        self.assertEqual(gh.reruns, [])

    def test_owe_posts_the_held_marker(self):
        gh = FakeGitHub(reading())
        ra.owe(gh, 7, "factory-plan.yml", 7, 555)
        self.assertEqual(gh.marker(0, "owed"), {"v": 1, "workflow": "factory-plan.yml", "item": 7, "run": 555})
        self.assertIn("Held: `factory-plan.yml`", gh.posts[0][1])

    def test_a_hold_with_no_ledger_yet_writes_its_cutoff(self):
        # The ledger's first marker, beside the owed one: every later read keeps the cutoff the hold read with.
        gh = FakeGitHub(reading())
        ra.owe(gh, 7, "factory-plan.yml", 7, 555, "2026-12-14T10:59:59Z")
        self.assertEqual(gh.marker(0, "owed")["run"], 555)
        self.assertEqual(gh.marker(0), {"v": 1, "from": "2026-12-14T10:59:59Z"})
        import reply_state
        app = {"id": 1, "created_at": T2, "on": 7, "body": gh.posts[0][1]}
        self.assertEqual(reply_state.ledger([app])["cutoff"], "2026-12-14T10:59:59Z")
        # The CLI takes only a cutoff the ledger would write: anything else never reaches the writer.
        from unittest import mock
        with mock.patch.dict(os.environ, {"GH_REPO": "o/r"}), \
                mock.patch.object(ra, "owe", side_effect=AssertionError("posted")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(ra.main(["owe", "7", "factory-plan.yml", "7", "555", "--from", "yesterday"]), 2)

    def test_every_pass_releases_the_items_stranded_claims(self):
        # The sweep is hourly only when GitHub starts schedules on time (CD, 2026-12-15): each pass checks its item.
        stranded = [{"claim": 900, "why": "stranded"}]
        self.assertEqual(ra.mode(reading(replies=[]), releases=stranded), "release")
        self.assertEqual(ra.mode({"item": None}, releases=stranded), "none")
        now = {**reading(replies=[]), "claims": [{"id": 900, "released": False}, {"id": 901, "released": True}]}
        gh = FakeGitHub(now)
        got = ra.act(gh, {**reading(replies=[]), "mode": "release",
                          "releases": stranded + [{"claim": 901, "why": "its run failed"}]})
        self.assertEqual(got, {"did": "released", "claims": [900]})
        self.assertEqual(gh.marker(0), {"v": 1, "from": T1, "release": 900})
        self.assertIn("never started", gh.posts[0][1])
        self.assertEqual(gh.dispatches, [("factory-reply.yml", {"item": "7", "source": "drain", "cutoff": T1})])

    def test_a_pr_comment_is_handed_to_a_dispatched_run(self):
        # On a PR's event, claude-code-action sets up the PR's branch, and the agent job has no remote: the
        # classifier runs in a dispatched run instead, which reads from intake's cutoff.
        self.assertEqual(ra.mode(reading(), handoff=True), "handoff")
        self.assertEqual(ra.mode(reading(replies=[pending(11, "stop")]), handoff=True), "shortcut")
        gh = FakeGitHub(reading())
        self.assertEqual(ra.act(gh, {**reading(), "mode": "handoff"}), {"did": "handoff"})
        self.assertEqual(gh.dispatches,
                         [("factory-reply.yml", {"item": "7", "source": "comment", "cutoff": T1})])
        self.assertEqual((gh.posts, gh.caps), ([], []))

    def test_what_intake_offers(self):
        self.assertEqual(ra.built("needs-input", ["answer", "continue", "unclear"]), ["answer", "continue", "unclear"])
        self.assertEqual(ra.built("wait", ["answer", "continue", "unclear"]), ["answer", "continue", "unclear"])
        self.assertEqual(ra.built("anything else", ["answer", "unclear"]), ["answer", "unclear"])
        self.assertEqual(ra.built("code PR", ["answer", "revise", "carry-on", "unclear"]),
                         ["answer", "revise", "carry-on", "unclear"])
        self.assertEqual(ra.mode({"item": None}), "none")
        self.assertEqual(ra.mode(reading(replies=[])), "none")
        self.assertEqual(ra.mode(reading()), "classify")


class AnswerOnAPr(unittest.TestCase):
    """An answer on a PR while the issue waits on a question: continue claims it, and the restarted stage reads the
    claim's replies wherever CD posted them (factory-resume passes the claim). CD never gives it again on the issue (CD,
    2026-12-15: "we should never be asked to say something again unless absolutely necessary")."""

    ON_PR = {**pending(11, "Use the cache, and keep the old path for a week."), "on": 40}

    def test_an_answer_on_a_pr_continues_the_stage_with_the_claim(self):
        now = reading(replies=[self.ON_PR])
        gh = FakeGitHub(now)
        got = ra.act(gh, {**now, "mode": "classify"}, "Going with the cache.", "continue")
        self.assertEqual(got, {"did": "continue", "comment": 901})
        self.assertEqual(gh.dispatches, [("factory-resume.yml", {"issue_number": 7, "claim": 901, "requester": "cd"})])
        # Claimed on the thread CD wrote on, the PR: the claim lists the PR reply, which the stage reads.
        (number, body), = gh.posts
        self.assertEqual((number, gh.marker(0)["action"], gh.marker(0)["replies"]), (40, "continue", {"comment": [11]}))
        self.assertNotIn("Not restarted yet", body)

    def test_a_reply_since_intake_is_read_again(self):
        # Intake read an answer on the issue; CD corrected it on the PR before act: a move, read again, claiming nothing.
        intake = {**reading(replies=[pending(12, "Use A.")]), "mode": "classify"}
        now = reading(replies=[pending(12, "Use A."), {**self.ON_PR, "created_at": "2026-12-14T12:30:00Z"}])
        gh = FakeGitHub(now)
        got = ra.act(gh, intake, "Going with A.", "continue")
        self.assertEqual((got["did"], gh.posts), ("re-read", []))
        self.assertEqual(gh.dispatches, [("factory-reply.yml", {"item": "7", "source": "drain", "retry": "true",
                                                                "cutoff": T1})])

    def test_a_batch_that_changed_is_read_again_on_a_retry_too(self):
        # The retry acts on a second move, but never restarts the stage on a batch that isn't the one read: a correction
        # since (on the PR), or a reply gone since (its PR closed), reads it again, claiming nothing.
        for intake_replies, now_replies in (([pending(12, "Use A.")],
                                             [pending(12, "Use A."), {**self.ON_PR, "created_at": "2026-12-14T12:30:00Z"}]),
                                            ([pending(12, "Which costs less?"), self.ON_PR], [pending(12, "Which costs less?")])):
            with self.subTest(now=[r["id"] for r in now_replies]):
                gh = FakeGitHub(reading(replies=now_replies))
                got = ra.act(gh, {**reading(replies=intake_replies), "mode": "classify"}, "Going on.", "continue",
                             retry=True)
                self.assertEqual((got["did"], gh.posts), ("re-read", []))
                self.assertEqual(gh.dispatches[0][0], "factory-reply.yml")

    def test_the_claim_names_the_question_it_answers(self):
        # A stage restarted for this claim, now or by a rerun later, takes it as that question's answer only.
        # Its route (the restart, by the question's comment), which reply_state.py claimed binds the answer to.
        now = reading(replies=[self.ON_PR])
        now["state"]["stage_comment"] = 500
        gh = FakeGitHub(now)
        ra.act(gh, {**now, "mode": "classify"}, "", "continue")
        self.assertEqual(gh.marker(0)["route"], ["restart", "plan", 500])

    def test_a_go_on_reads_a_changed_batch_again_too(self):
        # "Go ahead" read on a waiting issue, "actually, leave it" since: the newer reply wins, so nothing starts.
        intake = {**reading(row="wait", label="factory:wait", replies=[pending(12, "Go ahead.")]), "mode": "classify"}
        gh = FakeGitHub(reading(row="wait", label="factory:wait",
                                replies=[pending(12, "Go ahead."), {**pending(13, "Actually, leave it."),
                                                                    "created_at": "2026-12-14T12:30:00Z"}]))
        got = ra.act(gh, intake, "Going on.", "continue", retry=True)
        self.assertEqual((got["did"], gh.posts), ("re-read", []))

    def test_the_classifier_hears_what_continue_does_with_a_pr_answer(self):
        self.assertIn("wherever CD posted them (the issue or a PR)", ra.effects(reading(replies=[self.ON_PR]))["continue"])
        self.assertNotIn("on the issue instead", ra.effects(reading(replies=[self.ON_PR]))["continue"])

    def test_the_issues_answers_still_continue(self):
        now = reading(replies=[pending(12, "B, please")])
        gh = FakeGitHub(now)
        self.assertEqual(ra.act(gh, {**now, "mode": "classify"}, "Going with B.", "continue")["did"], "continue")
        self.assertEqual(gh.dispatches, [("factory-resume.yml", {"issue_number": 7, "claim": 901, "requester": "cd"})])

    def test_a_mixed_batch_continues_with_the_answer_alone(self):
        # An answer on the issue beside an unrelated comment on the code PR: the classifier's action is for the answer
        # (replies), so continue claims it alone and the stage starts; the PR comment stays pending, for the restarted
        # stage's drain to read once it has run (then on its PR's row).
        unrelated = {**pending(13, "Rename the helper while you're there."), "on": 40}
        now = reading(replies=[pending(12, "B, please"), unrelated])
        gh = FakeGitHub(now)
        got = ra.act(gh, {**now, "mode": "classify"}, "Going with B.", "continue", only=["comment:12"])
        self.assertEqual((got["did"], got["left"]), ("continue", ["comment:13"]))
        self.assertEqual(gh.marker(0)["replies"], {"comment": [12]})
        self.assertEqual(gh.dispatches, [("factory-resume.yml", {"issue_number": 7, "claim": 901, "requester": "cd"})])
        # On the thread the answer is on: the issue. It says the PR comment waits for the stage: nothing waits in silence.
        self.assertEqual(gh.posts[0][0], 7)
        self.assertIn("Your other reply (on #40) isn't part of that answer: the factory reads it on its own once the "
                      "stage has run.", gh.posts[0][1])

    def test_a_partial_answer_reads_the_rest_now_and_keeps_a_held_step_held(self):
        # The classifier answers one reply and leaves the other: nothing starts, so the handler reads the rest again
        # now, and a step held for CD's replies stays held until the last one is handled.
        held = [{"workflow": "factory-plan.yml", "item": 7, "run": 55, "at": T1}]
        now = reading(replies=[pending(12, "Why B?"), {**pending(13, "Rename it."), "on": 40}], owed=held)
        gh = FakeGitHub(now)
        got = ra.act(gh, {**now, "mode": "classify"}, "Because it's cheaper.", "answer", only=["comment:12"])
        self.assertEqual((got["did"], got["left"], got["reran"]), ("answer", ["comment:13"], []))
        self.assertNotIn("owed", gh.marker(0))
        self.assertEqual(gh.dispatches, [("factory-reply.yml", {"item": "7", "source": "drain", "cutoff": T1})])

    def test_replies_the_action_is_for_default_to_all(self):
        # None named, every one, one intake never read, or a row whose actions and target are the whole batch's: the
        # whole batch, as before, and nothing left to read again.
        # A leftover on a split PR too: read alone, it would make the row the split PR's, and the start's recheck
        # would find the issue moved on.
        for only, row, on in ((None, "needs-input", 40), ([], "needs-input", 40),
                              (["comment:12", "comment:13"], "needs-input", 40),
                              (["comment:12", "comment:99"], "needs-input", 40), (["comment:12"], "wait", 40),
                              (["comment:12"], "needs-input", 43)):
            with self.subTest(only=only, row=row, on=on):
                now = reading(row=row, label="factory:wait" if row == "wait" else "factory:needs-input",
                              replies=[pending(12, "B, please"), {**pending(13, "and the PR"), "on": on}])
                now["state"]["prs"] = [{"number": 40, "kind": "impl"}, {"number": 43, "kind": "split"}]
                gh = FakeGitHub(now)
                got = ra.act(gh, {**now, "mode": "classify"}, "", "continue", only=only)
                self.assertEqual(gh.marker(0)["replies"], {"comment": [12, 13]})
                self.assertNotIn("left", got)

    def test_no_redirect_is_written_any_more(self):
        self.assertFalse(hasattr(ra, "redirect"))
        self.assertFalse(hasattr(ra, "REDIRECT_TEXT"))


T0 = "2026-12-14T10:00:00Z"


def question(*options_per_question, at=T0, cid=500):
    """The waiting question as reply_state.py read gives it (questions.asked): one question per tuple of labels."""
    asks = [{"found": "", "ask": f"Question {i}?", "why": "",
             "options": [{"label": label, "consequence": "", "recommended": False} for label in labels]}
            for i, labels in enumerate(options_per_question, 1)]
    return {"comment": cid, "created_at": at, "stage": "plan",
            "questions": questions.payload("plan", asks)["questions"]}


def picking(*bodies, asked=None, **kw):
    replies = [pending(11 + i, body) for i, body in enumerate(bodies)]
    return {**reading(replies=replies, **kw), "asked": asked or question(("CSV", "JSON"))}


class OptionShortcut(unittest.TestCase):
    """Part 2: on a waiting question, replies that only pick its options continue its stage with no agent."""

    def test_codes_alone_continue(self):
        for bodies in (["1a"], ["1b."], ["b"], ["1a. CSV"], [" 1B "]):
            with self.subTest(bodies=bodies):
                self.assertEqual(ra.mode(picking(*bodies)), "shortcut")
        two = question(("CSV", "JSON"), ("Now", "Later"))
        self.assertEqual(ra.mode(picking("1a, 2b", asked=two)), "shortcut")
        self.assertEqual(ra.mode(picking("1a", "2b", asked=two)), "shortcut")

    def test_anything_more_goes_to_the_classifier(self):
        two = question(("CSV", "JSON"), ("Now", "Later"))
        # A question CD answers in words, beside one with options: a code can't answer it.
        words = question(("CSV", "JSON"), ())
        for bodies, asked in ((["1a but gzip it"], None), (["Thanks!\n1a"], None), (["1a"], two), (["1a"], words),
                              (["1a", "1b"], None), (["1c"], None), (["go with CSV"], None), (["> 1a"], None),
                              (["b"], two)):
            with self.subTest(bodies=bodies):
                self.assertEqual(ra.mode(picking(*bodies, asked=asked)), "classify")

    def test_only_against_the_question_waiting_now(self):
        # A pick older than the question, a question from before options (none), another row, or a reply on a PR.
        self.assertEqual(ra.mode(picking("1a", asked=question(("CSV", "JSON"), at=T2, cid=12))), "classify")
        # In the question's own second, the comment ID says which came first.
        self.assertEqual(ra.mode(picking("1a", asked=question(("CSV", "JSON"), at=T2, cid=10))), "shortcut")
        self.assertEqual(ra.mode({**picking("1a"), "asked": None}), "classify")
        self.assertEqual(ra.mode(picking("1a", row="wait", label="factory:wait")), "classify")
        self.assertEqual(ra.mode(picking("1a", actions=("answer", "unclear"))), "classify")
        # Picks on a PR, in a comment or a review, continue too: the restarted stage reads the claim wherever it is.
        on_pr = {**picking("1a"), "pending": [{**pending(11, "1a"), "on": 40}]}
        self.assertEqual(ra.mode(on_pr, handoff=True), "shortcut")
        review = {**picking("1a"), "pending": [{**pending(11, "1a"), "kind": "review", "on": 40}]}
        self.assertEqual(ra.mode(review), "shortcut")

    def test_a_pick_continues_with_the_claim(self):
        now = picking("1b")
        gh = FakeGitHub(now)
        got = ra.act(gh, {**now, "mode": "shortcut", "shortcut": "continue"})
        self.assertEqual(got, {"did": "continue", "comment": 901})
        self.assertEqual(gh.dispatches, [("factory-resume.yml", {"issue_number": 7, "claim": 901, "requester": "cd"})])
        self.assertEqual(gh.marker(0)["action"], "continue")
        self.assertIn("You picked **1b** (JSON).", gh.posts[0][1])
        self.assertIn("**Continuing:** the factory restarts the stage that asked (`plan`).", gh.posts[0][1])

    def test_a_newer_question_is_a_move(self):
        now = picking("1a")
        newer = {**picking("1a"), "asked": question(("CSV", "JSON"), cid=501)}
        # Even on the retry, which acts on a second move: what was read answered the old question.
        for retry, intake in ((False, {**now, "mode": "shortcut", "shortcut": "continue"}),
                              (True, {**picking("1a: with headers"), "mode": "classify"})):
            with self.subTest(retry=retry):
                gh = FakeGitHub(newer)
                got = ra.act(gh, intake, "Going with CSV.", "continue", retry=retry)
                self.assertEqual(got["did"], "re-read")
                self.assertIn("the factory asked a newer question", got["why"])
                self.assertEqual(gh.posts, [])

    def test_a_code_after_the_handler_answered_is_the_classifiers(self):
        # The handler answered since the question (which option to explain?): a code may answer the handler.
        answered = {"id": 600, "created_at": T2, "on": 7, "action": "unclear", "released": False}
        self.assertEqual(ra.mode({**picking("1b"), "claims": [answered]}), "classify")
        # On a PR too: a code there may answer the handler as well.
        self.assertEqual(ra.mode({**picking("1b"), "claims": [{**answered, "on": 40}]}), "classify")
        for other in ({**answered, "created_at": "2026-12-14T09:00:00Z"}, {**answered, "released": True},
                      {**answered, "action": "continue"}):
            with self.subTest(other=other):
                self.assertEqual(ra.mode({**picking("1b"), "claims": [other]}), "shortcut")

    def test_picks_that_changed_since_intake_are_read_again_never_claimed(self):
        # Edited into words, joined by a newer reply (on the retry, which acts on a second move), or no question left
        # waiting: nothing is claimed, and they're read again together for the classifier, from intake's cutoff.
        intake = {**picking("1a"), "mode": "shortcut", "shortcut": "continue"}
        edited = picking("1a, but what happens to the old files?")
        joined = {**picking("1a"), "pending": [pending(11, "1a"), {**pending(12, "wait"), "created_at": T2}]}
        gone = {**picking("1a"), "asked": None}
        for now, retry in ((edited, False), (joined, True), (gone, True)):
            with self.subTest(now=now["pending"], retry=retry):
                gh = FakeGitHub(now)
                got = ra.act(gh, intake, retry=retry)
                self.assertEqual((got["did"], gh.posts), ("re-read", []))
                # The question gone is a move even on the retry (it's read again as one); the others are the picks'.
                self.assertEqual([(w, {k: v for k, v in i.items() if k != "retry"}) for w, i in gh.dispatches],
                                 [("factory-reply.yml", {"item": "7", "source": "drain", "cutoff": T1})])

    def test_the_classifier_sees_the_question_only_while_it_waits(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            ra.intake({**picking("1a: with headers", row="wait", label="factory:wait"), "thread": []}, d)
            ctx = json.loads((pathlib.Path(d) / "reply-context.json").read_text())
            self.assertEqual((ctx["questions"], ctx["answers"]), (None, []))

    def test_a_bare_stop_is_still_the_labels(self):
        now = reading(replies=[pending(11, "stop")])
        gh = FakeGitHub(now)
        ra.act(gh, {**now, "mode": "shortcut", "shortcut": "stop"})
        self.assertIn("`factory:pause`", gh.posts[0][1])

    def test_intake_says_which_and_gives_the_classifier_the_question(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(ra.intake({**picking("1a"), "thread": []}, d)[0], "shortcut")
            self.assertEqual(json.loads((pathlib.Path(d) / "intake.json").read_text())["shortcut"], "continue")
            how, _ = ra.intake({**picking("1a: with headers"), "thread": []}, d)
            self.assertEqual(how, "classify")
            ctx = json.loads((pathlib.Path(d) / "reply-context.json").read_text())
            self.assertEqual(ctx["questions"]["comment"], 500)
            self.assertEqual(ctx["answers"], [{"reply": 11, "question": "q1", "option": "1a", "label": "CSV",
                                               "text": "with headers"}])
            self.assertIsNone(json.loads((pathlib.Path(d) / "intake.json").read_text())["shortcut"])
            ra.intake({**reading(replies=[pending(11, "pause")]), "thread": []}, d)
            self.assertEqual(json.loads((pathlib.Path(d) / "intake.json").read_text())["shortcut"], "stop")


class Intake(unittest.TestCase):
    def test_what_it_writes(self):
        import tempfile
        read = {**reading(), "thread": [{"kind": "comment", "id": 1, "from": "factory", "body": "Which?"}]}
        with tempfile.TemporaryDirectory() as d:
            how, words = ra.intake(read, d)
            self.assertEqual((how, words), ("classify", ["comment:11"]))
            ctx = json.loads((pathlib.Path(d) / "reply-context.json").read_text())
            self.assertEqual(ctx["allowed"], ["answer", "continue", "unclear"])
            self.assertEqual([r["id"] for r in ctx["replies"]], [11])
            self.assertNotIn("author", ctx["replies"][0])
            self.assertEqual(json.loads((pathlib.Path(d) / "intake.json").read_text())["mode"], "classify")
            self.assertEqual(ra.intake({"item": None, "why": "closed"}, d), ("none", []))


class Notice(unittest.TestCase):
    def test_once(self):
        posted = []

        class RG:
            def __init__(self, repo):
                pass

            def comments(self, n):
                return list(posted)

        gh = FakeGitHub(reading())
        app = {"type": "Bot", "id": 4242}
        real_rg, real_app = ra.reply_state.GitHub, ra.app_id
        ra.reply_state.GitHub, ra.app_id = RG, lambda: 4242
        try:
            self.assertEqual(ra.notice(gh, "7", [("comment", 11)]), 901)
            self.assertEqual(gh.marker(0)["noticed"], {"comment": [11]})
            posted.append({"id": 901, "created_at": T2, "body": gh.posts[0][1], "user": app})
            self.assertIsNone(ra.notice(gh, "7", [("comment", 11)]))
            self.assertEqual(ra.notice(gh, "7", [("comment", 11), ("comment", 12)]), 902)
        finally:
            ra.reply_state.GitHub, ra.app_id = real_rg, real_app


WORKFLOWS = FACTORY.parent / "workflows"


class Workflow(unittest.TestCase):
    """factory-reply.yml as rendered, and the one reply consumer per comment."""

    @classmethod
    def setUpClass(cls):
        import yaml
        cls.yaml = yaml
        cls.flow = yaml.safe_load((WORKFLOWS / "factory-reply.yml").read_text())
        cls.jobs = cls.flow["jobs"]
        cls.labels = json.loads(__import__("subprocess").run(
            [sys.executable, "-I", str(FACTORY / "settings.py"), "get", "runners"],
            capture_output=True, text=True, check=True).stdout)

    def test_only_replies_take_the_replies_runner(self):
        label = self.labels["general_replies"]
        users = []
        for path in sorted(WORKFLOWS.glob("factory-*.yml")):
            for name, job in (self.yaml.safe_load(path.read_text()).get("jobs") or {}).items():
                if job.get("runs-on") == ["self-hosted", label]:
                    users.append((path.name, name))
        self.assertEqual(users, [("factory-reply.yml", "classify"), ("factory-smoke.yml", "general-replies")])

    def test_act_runs_after_the_classifier_or_without_it(self):
        cond = self.jobs["act"]["if"]
        for word in ("always()", "needs.intake.result == 'success'", "needs.classify.result == 'success'",
                     "'shortcut'", "'defer'", "'handoff'", "'release'"):
            self.assertIn(word, cond)
        self.assertEqual(self.jobs["act"]["needs"], ["intake", "classify"])
        self.assertEqual(self.jobs["act"]["concurrency"]["group"], "factory-reply-${{ needs.intake.outputs.item }}")

    def test_no_contents_token_a_draft_is_handed_to_ci(self):
        # Carry-on never marks a draft ready itself: factory-ci.yml does once CI passes (CD, 2026-12-16).
        steps = {s.get("id"): s for s in self.jobs["act"]["steps"]}
        self.assertNotIn("ready", steps)
        self.assertNotIn("permission-contents", json.dumps(self.jobs["act"]))
        self.assertIn("echo \"carry_on=$(jq -r '.carry_on.case // \"\"' \"$RUNNER_TEMP/reply/intake.json\")\"",
                      steps["answer"]["run"])

    def test_notice_only_for_a_failure(self):
        cond = self.jobs["notice"]["if"]
        self.assertTrue(cond.strip().startswith("failure()"))
        self.assertNotIn("always()", cond)
        self.assertNotIn("cancelled()", cond)

    def test_the_sweep_runs_on_its_schedule_or_by_hand(self):
        self.assertIn("inputs.item == 'all' && inputs.source == 'sweep'", self.jobs["sweep"]["if"])
        self.assertIn("github.event_name == 'schedule'", self.jobs["sweep"]["if"])
        self.assertIn("inputs.item != 'all'", self.jobs["intake"]["if"])

    def test_the_sweep_dispatches_on_the_default_branch_from_a_schedule(self):
        # A schedule's event can leave the repository out, and reply_sweep.py would fall back to "main": the run's
        # own ref is the default branch then, as factory-improve.yml has it.
        sweep = next(s for s in self.jobs["sweep"]["steps"] if s.get("name") == "Sweep")
        self.assertEqual(sweep["env"]["DEFAULT_BRANCH"],
                         "${{ github.event.repository.default_branch || github.ref_name }}")

    def test_the_app_can_post_on_a_pr(self):
        for job in ("act", "notice", "sweep"):
            with self.subTest(job=job):
                token = [st for st in self.jobs[job]["steps"] if st.get("id") == "app"][0]["with"]
                self.assertEqual((token["permission-issues"], token["permission-pull-requests"]), ("write", "write"))
        self.assertEqual(self.jobs["notice"]["permissions"]["pull-requests"], "read")

    def test_intake_only_reads(self):
        self.assertTrue(all(v == "read" for v in self.jobs["intake"]["permissions"].values()))
        self.assertNotIn("environment", self.jobs["intake"])
        self.assertNotIn("environment", self.jobs["classify"])

    def test_other_reviews_go_to_the_handler(self):
        trigger = self.yaml.safe_load((WORKFLOWS / "factory-revise-trigger.yml").read_text())["jobs"]
        cond = trigger["handler"]["if"]
        self.assertIn("github.event.review.state != 'changes_requested'", cond)
        self.assertIn("startsWith(github.event.pull_request.head.ref, 'factory/')", cond)
        self.assertIn('-f item="pr-$PR" -f source=review', trigger["handler"]["steps"][0]["run"])
        # Capped at the second before the review: a factory comment posted before intake can't make it history.
        self.assertIn('-f cutoff="$cutoff"', trigger["handler"]["steps"][0]["run"])
        self.assertEqual(trigger["handler"]["permissions"], {"actions": "write"})
        self.assertEqual(trigger["handler"]["steps"][0]["env"]["SUBMITTED_AT"], "${{ github.event.review.submitted_at }}")
        # A "Request changes" review still starts the revision itself.
        self.assertIn("github.event.review.state == 'changes_requested'", trigger["dispatch"]["if"])

    def test_a_comment_on_a_pr_is_its_item(self):
        self.assertIn("format('pr-{0}', github.event.issue.number)", self.flow["env"]["ITEM"])
        self.assertNotIn("pull_request", self.jobs["intake"]["if"])

    def test_one_consumer_per_reply(self):
        # Resume used to read every comment itself; now only the handler does, and dispatches resume.
        resume = self.yaml.safe_load((WORKFLOWS / "factory-resume.yml").read_text())
        self.assertEqual(list(resume[True]), ["workflow_dispatch"])
        listeners = [p.name for p in sorted(WORKFLOWS.glob("factory-*.yml"))
                     if "issue_comment" in (self.yaml.safe_load(p.read_text()).get(True) or {})]
        self.assertEqual(listeners, ["factory-reply.yml"])


class Steps(unittest.TestCase):
    """The handler's step scripts, run as GitHub runs a step (bash -e, pipefail), from the rendered workflow, with
    the factory's scripts faked where they'd reach GitHub."""

    @classmethod
    def setUpClass(cls):
        import yaml
        flow = yaml.safe_load((WORKFLOWS / "factory-reply.yml").read_text())
        cls.steps = {(job, s.get("name")): s["run"] for job, j in flow["jobs"].items() for s in j["steps"] if "run" in s}
        r = __import__("subprocess").run(["date", "-u", "-d", "@0", "+%s"], capture_output=True, text=True)
        cls.gnu_date = r.returncode == 0

    def run_step(self, job, name, env, fake_python=None, cwd=None, fake_gh=None):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            (d / "out").write_text("")
            (d / "summary").write_text("")
            path = os.environ["PATH"]
            if fake_python:
                (d / "bin").mkdir()
                (d / "bin" / "python3").write_text("#!/bin/bash\n" + fake_python)
                (d / "bin" / "python3").chmod(0o755)
                path = f"{d / 'bin'}:{path}"
            if fake_gh:
                (d / "bin").mkdir(exist_ok=True)
                (d / "bin" / "gh").write_text("#!/bin/bash\n" + fake_gh)
                (d / "bin" / "gh").chmod(0o755)
                path = f"{d / 'bin'}:{os.environ['PATH']}" if not fake_python else path
            full = {**os.environ, "PATH": path, "GITHUB_OUTPUT": str(d / "out"), "GITHUB_STEP_SUMMARY": str(d / "summary"),
                    "RUNNER_TEMP": str(d), **env}
            # A step that writes result.json into its checkout (Check the answer) runs in a scratch copy's place: run
            # from the repository's root, it left one there, which was committed.
            work = pathlib.Path(cwd) if cwd else d / "ws"
            if not cwd:
                (work / ".github").mkdir(parents=True)
                (work / ".github" / "factory").symlink_to(FACTORY)
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", self.steps[(job, name)]],
                               env=full, capture_output=True, text=True, cwd=work)
            outs = dict(line.split("=", 1) for line in (d / "out").read_text().splitlines() if "=" in line)
            extra = {f: (d / f).read_text() for f in ("answer.md", "args") if (d / f).exists()}
            return r, outs, extra

    READ = """case "$*" in
  *reply_state.py\ read*) echo "$*" > "$RUNNER_TEMP/args"; echo '{"item": {"key": "7"}, "pending": []}' ;;
  *reply_sweep.py\ releases*) echo '[]' ;;
  *reply_act.py\ intake*) printf 'classify\ncomment:11 comment:12\n' ;;
  *) exit 9 ;;
esac
"""

    def test_read_the_item(self):
        r, outs, _ = self.run_step("intake", "Read the item",
                                   {"ITEM": "7", "CUTOFF": "2026-12-14T11:00:00Z", "COMMENTED_AT": "", "FINISHED_RUN": ""}, self.READ)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(outs, {"cap": "2026-12-14T11:00:00Z", "item": "7", "mode": "classify",
                                "replies": "comment:11 comment:12"})

    def test_read_the_item_caps_at_the_second_before_the_comment(self):
        if not self.gnu_date:
            self.skipTest("GitHub's runners have GNU date; this one doesn't")
        r, outs, _ = self.run_step("intake", "Read the item",
                                   {"ITEM": "7", "CUTOFF": "", "COMMENTED_AT": "2026-12-14T12:00:00Z", "FINISHED_RUN": ""}, self.READ)
        self.assertEqual((r.returncode, outs["cap"]), (0, "2026-12-14T11:59:59Z"), r.stderr)

    def test_a_drain_caps_at_its_runs_start(self):
        if not self.gnu_date:
            self.skipTest("GitHub's runners have GNU date; this one doesn't")
        r, outs, extra = self.run_step("intake", "Read the item",
                                       {"ITEM": "pr-9", "CUTOFF": "", "COMMENTED_AT": "", "FINISHED_RUN": "555",
                                        "GH_REPO": "o/r"}, self.READ, fake_gh='echo "2026-12-14T10:00:00Z"\n')
        self.assertEqual((r.returncode, outs["cap"]), (0, "2026-12-14T09:59:59Z"), r.stderr)
        self.assertIn("--finished-run 555", extra["args"])

    def test_read_the_item_refuses_a_bad_run(self):
        r, _, _ = self.run_step("intake", "Read the item",
                                {"ITEM": "7", "CUTOFF": "", "COMMENTED_AT": "", "FINISHED_RUN": "5 x"}, self.READ)
        self.assertNotEqual(r.returncode, 0)

    def test_a_pr_comment_asks_for_the_handoff(self):
        r, outs, extra = self.run_step("intake", "Read the item",
                                       {"ITEM": "pr-9", "CUTOFF": "2026-12-14T11:00:00Z", "COMMENTED_AT": "",
                                        "FINISHED_RUN": "", "PR_COMMENT": "true"},
                                       self.READ.replace('*reply_act.py\\ intake*) printf', '*reply_act.py\\ intake*) echo "$*" > "$RUNNER_TEMP/args"; printf'))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--handoff", extra["args"])

    def test_read_the_item_refuses_a_bad_item(self):
        r, _, _ = self.run_step("intake", "Read the item", {"ITEM": "7; rm", "CUTOFF": "", "COMMENTED_AT": "", "FINISHED_RUN": ""},
                                self.READ)
        self.assertNotEqual(r.returncode, 0)

    def test_a_failed_read_fails_the_step(self):
        r, _, _ = self.run_step("intake", "Read the item", {"ITEM": "7", "CUTOFF": "", "COMMENTED_AT": "", "FINISHED_RUN": ""},
                                "exit 2\n")
        self.assertNotEqual(r.returncode, 0)

    def test_check_the_answer(self):
        result = json.dumps({"action": "answer", "answer": "Plan B. <!-- factory-stage: plan --> done",
                             "replies": ["comment:12", "review:3"]})
        r, outs, extra = self.run_step("act", "Check the answer", {"RESULT": result})
        self.assertEqual(r.returncode, 0, r.stderr)
        # The replies the action is for, which act claims (a mixed batch's answer alone).
        self.assertEqual(outs, {"action": "answer", "replies": "comment:12,review:3", "carry_on": ""})
        import yaml
        act = [st for st in yaml.safe_load((FACTORY.parent / "workflows" / "factory-reply.yml").read_text())["jobs"]["act"]
               ["steps"] if st.get("id") == "act"][0]
        self.assertEqual(act["env"]["REPLIES"], "${{ steps.answer.outputs.replies }}")
        # A reply that isn't a kind:id word breaks the output rules.
        bad = json.dumps({"action": "answer", "answer": "Plan B.", "replies": ["comment:12; rm"]})
        self.assertNotEqual(self.run_step("act", "Check the answer", {"RESULT": bad})[0].returncode, 0)
        self.assertNotIn("<!--", extra["answer.md"])
        self.assertIn("Plan B.", extra["answer.md"])

    def test_check_the_answer_says_what_carry_on_was_classified_to_do(self):
        import tempfile
        result = json.dumps({"action": "carry-on", "answer": "Carrying on.", "replies": ["comment:12"]})
        for case, want in (({"case": "ready", "pr": 40, "head": "a" * 40}, "ready"),
                           ({"case": "gate", "pr": 40, "head": "a" * 40}, "gate"), (None, "")):
            with self.subTest(want=want), tempfile.TemporaryDirectory() as tmp:
                (pathlib.Path(tmp) / "reply").mkdir()
                (pathlib.Path(tmp) / "reply" / "intake.json").write_text(
                    json.dumps({"mode": "classify", **({"carry_on": case} if case else {})}))
                r, outs, _ = self.run_step("act", "Check the answer", {"RESULT": result, "RUNNER_TEMP": tmp})
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(outs, {"action": "carry-on", "replies": "comment:12", "carry_on": want})

    def test_check_the_answer_refuses_a_token(self):
        result = json.dumps({"action": "answer", "answer": "here: ghp_" + "A" * 36, "replies": []})
        r, _, extra = self.run_step("act", "Check the answer", {"RESULT": result})
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("answer.md", extra)

    def test_act_says_when_it_already_told_cd(self):
        for code, reported in ((0, None), (1, "true"), (2, None)):
            with self.subTest(code=code):
                r, outs, _ = self.run_step("act", "Act", {}, f"echo '{{}}'\nexit {code}\n")
                self.assertEqual((r.returncode, outs.get("reported")), (code, reported), r.stderr)


class Cli(unittest.TestCase):
    def test_intake_through_main(self):
        # The step calls the command, not the function: a name main shadowed once failed every intake on GitHub.
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "read.json"
            path.write_text(json.dumps({**reading(), "thread": []}))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(ra.main(["intake", str(path), str(pathlib.Path(d) / "reply")]), 0)
            self.assertEqual(out.getvalue().splitlines(), ["classify", "comment:11"])

    def test_usage(self):
        for argv in ([], ["act"], ["notice", "7"], ["notice", "x", "comment:1"], ["notice", "7", "issue:1"]):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(ra.main(argv), 2, argv)




APP = json.loads((FACTORY / "factory.json").read_text())["app"]["user_id"]


class NothingStranded(unittest.TestCase):
    """A mixed batch never waits whole, and no reply is stranded (CD's rules for replies): the classifier names the
    replies its action is for, and the ones it leaves out stay pending until a later pass answers them. Each pass reads
    the item as the handler does (reply_state.read) and acts on it; what act posts is the next pass's ledger."""

    def setUp(self):
        import test_reply_state as trs
        self.trs, self.posted = trs, []

    def world(self, labels=("factory:needs-input",), runs=()):
        # Issue 7 waits on plan's question. In one batch, CD answered it on the issue (comment 1) and asked for a change
        # on the code PR (comment 3), which isn't about the question.
        trs = self.trs
        comments = {7: [trs.Claimed.QUESTION, trs.c(1, trs.T1, "1a, go ahead")],
                    40: [trs.c(3, trs.T1, "Rename the helper while you're there.")]}
        for i, (on, body) in enumerate(self.posted):
            comments[on].append(trs.app(950 + i, body, (trs.T2, trs.T3, trs.T4)[i], on=on))
        return trs.FakeGitHub([trs.issue(7, list(labels)), trs.issue(40, [], pull=True)],
                              [trs.pull(40, "factory/7-impl")], comments=comments, runs=runs)

    def read(self, **kw):
        return ra.reply_state.read(self.world(**kw), "7", self.trs.APP)

    def act(self, now, answer, action, only=None):
        gh = FakeGitHub(now)
        # What act posts gets the ID the next pass's world gives it, so a dispatched claim is the one recorded.
        first = 950 + len(self.posted)
        gh.comment = lambda number, body: (gh.posts.append((number, body)), first + len(gh.posts) - 1)[1]
        got = ra.act(gh, {**now, "mode": "classify"}, answer, action, only=only)
        self.posted += gh.posts
        return got, gh

    def test_a_continue_leaves_the_pr_comment_for_its_pr_row(self):
        now = self.read()
        self.assertEqual(([r["id"] for r in now["pending"]], now["row"]), ([1, 3], "needs-input"))
        got, gh = self.act(now, "Going with 1a.", "continue", only=["comment:1"])
        self.assertEqual((got["did"], got["left"]), ("continue", ["comment:3"]))
        self.assertEqual(gh.dispatches[0][0], "factory-resume.yml")
        # While the restarted stage works, the PR comment is still pending and waits for it: the stage's drain hands it
        # over when it ends.
        plan = self.trs.run(77, "factory-plan #7", "factory-plan.yml", created=self.trs.T2)
        now = self.read(labels=("factory:ready-to-plan",), runs=[plan])
        self.assertEqual(([r["id"] for r in now["pending"]], now["row"]), ([3], "working"))
        self.assertEqual([w["workflow"] for w in now["state"]["working"]], ["factory-plan.yml"])
        # The stage ran (the issue's code PR is what's left): the next pass reads it on its own, on the PR's row.
        now = self.read(labels=())
        self.assertEqual(([r["id"] for r in now["pending"]], now["row"], now["target"]), ([3], "code PR", 40))
        got, gh = self.act(now, "Renaming it.", "revise")
        self.assertEqual((got["did"], got["pr"]), ("revise", 40))
        self.assertEqual(self.read(labels=())["pending"], [])
        # The revision, with the claim it was dispatched with, answers the PR comment alone: the issue's answer was the
        # continue's.
        claim = gh.dispatches[0][1]["claim"]
        self.assertEqual(ra.reply_state.requests(self.world(labels=()), 40, self.trs.APP, claim=claim)["ids"],
                         {"comment": [3]})

    def test_an_answer_leaves_the_rest_for_a_pass_at_once(self):
        got, gh = self.act(self.read(), "1a is the CSV export.", "answer", only=["comment:1"])
        self.assertEqual((got["did"], got["left"]), ("answer", ["comment:3"]))
        self.assertEqual(gh.dispatches, [("factory-reply.yml", {"item": "7", "source": "drain", "cutoff": T0_STATE})])
        now = self.read()
        self.assertEqual(([r["id"] for r in now["pending"]], now["row"]), ([3], "needs-input"))
        got, _ = self.act(now, "That's for after the question: the factory waits on 1a or 1b.", "answer")
        self.assertEqual(got["did"], "answer")
        self.assertEqual(self.read()["pending"], [])


class Recheck(unittest.TestCase):
    """No work is done twice (CD, 2026-12-15): a release or resume run checks again, when it starts, what its claim's
    continue starts."""

    def claim(self, route=None, action="continue", at=T2):
        payload = {"v": 1, "from": T1, "action": action, "replies": {"comment": [11]}, **({"route": route} if route else {})}
        return {"id": 901, "user": {"id": APP, "type": "Bot"}, "created_at": at,
                "body": markers.marker("replies", payload) + "\n**Going on.**"}

    def gh(self, claim_route, now, started=None, claim=None, released=False):
        now = {**now, "claims": [{"id": 901, "released": released, "action": "continue"}]}
        gh = FakeGitHub(now)
        gh.claims = {901: claim or self.claim(claim_route)}
        gh.started = started or {}
        return gh

    def test_a_start_nothing_beat_goes_ahead(self):
        now = reading(row="wait", label="factory:wait")
        gh = self.gh(["start", "triage"], now)
        self.assertEqual(ra.recheck(gh, 7, 901, 66), (True, "factory-triage.yml"))
        # It looked for runs of the stage the claim starts, since the claim, other than its own.
        self.assertEqual(gh.asked_runs, ("factory-triage.yml", 7, T2, 66))

    def test_a_stage_that_started_since_the_claim_isnt_started_again(self):
        now = reading(row="wait", label="factory:wait")
        gh = self.gh(["start", "triage"], now, started={"factory-triage.yml": 555})
        go, note = ra.recheck(gh, 7, 901, 66)
        self.assertFalse(go)
        self.assertIn("`factory-triage.yml` already started for this issue since your reply", note)
        self.assertIn("https://github.com/o/r/actions/runs/555", note)

    def test_an_issue_that_moved_on_starts_nothing(self):
        # Read in wait (triage again); by the time the release run starts, triage ran and the label moved on.
        now = reading(row="in flight, no run", label="factory:ready-to-plan")
        go, note = ra.recheck(self.gh(["start", "triage"], now), 7, 901, 66)
        self.assertFalse(go)
        # Going on now would start what CD's reply wasn't about: that's CD's to say, and the note says why.
        self.assertEqual(note, "Not started: your reply was to triage it again, and this issue has moved on since (it's "
                               "at `factory:ready-to-plan` now). Going on now starts planning again, which your reply "
                               "wasn't about, so the factory doesn't start it on your reply: say so if you want it.")

    def test_a_newer_question_isnt_restarted_on_an_older_answer(self):
        now = reading()
        now["state"]["stage_comment"] = 600
        now["asked"] = {"comment": 600, "created_at": T2, "stage": "plan", "questions": [
            {"id": "q1", "ask": "Which cache?", "options": [{"code": "1a", "label": "Redis"}]},
            {"id": "q2", "ask": "Ship it behind a flag?", "options": []}]}
        go, note = ra.recheck(self.gh(["restart", "plan", 500], now), 7, 901, 66)
        self.assertFalse(go)
        # What waits on CD now, named: the newer question with its options, never "reply again".
        self.assertEqual(note, "Not restarted: the factory asked a newer question since your reply "
                               "([here](https://github.com/o/r/issues/7#issuecomment-600)), and your reply was to what "
                               "came before it, so it isn't taken as this one's answer. Waiting on you now:\n"
                               "1. Which cache\\? (`1a` Redis)\n2. Ship it behind a flag\\?")
        # A question it can't read is named by its link.
        del now["asked"]
        go, note = ra.recheck(self.gh(["restart", "plan", 500], now), 7, 901, 66)
        self.assertTrue(note.endswith("so it isn't taken as this one's answer. It waits for your answer there."), note)
        now["state"]["stage_comment"] = 500
        gh = self.gh(["restart", "plan", 500], now)
        # The question it checked goes with it: the resume restarts from that one only.
        self.assertEqual(ra.recheck(gh, 7, 901, 66), (True, "factory-plan.yml\n500"))
        self.assertEqual(gh.asked_runs[0], "factory-plan.yml")

    def test_a_claim_from_before_routes_is_checked_by_its_runs(self):
        now = reading(row="wait", label="factory:wait")
        self.assertEqual(ra.recheck(self.gh(None, now), 7, 901, 66), (True, "factory-triage.yml"))
        go, _ = ra.recheck(self.gh(None, now, started={"factory-triage.yml": 555}), 7, 901, 66)
        self.assertFalse(go)

    def test_a_halt_since_the_claim_is_the_stages_to_hold(self):
        # The resumed stage's start job holds it under the halt and the lift re-runs it: the halted row is no move.
        now = reading()
        now["state"]["halted"] = "factory:pause"
        now["row"] = "halted"
        self.assertEqual(ra.recheck(self.gh(["restart", "plan", None], now), 7, 901, 66), (True, "factory-plan.yml\n"))
        # The halt isn't a move, but a newer question beneath it is: the old answer restarts nothing.
        now["state"]["stage_comment"] = 600
        self.assertFalse(ra.recheck(self.gh(["restart", "plan", None], now), 7, 901, 66)[0])

    def test_reproduction_is_started_as_reproduction(self):
        now = reading(row="held follow-up", label="factory:ready-to-plan")
        now["state"]["labels"] = ["factory:ready-to-plan", "factory:needs-repro"]
        self.assertEqual(ra.recheck(self.gh(["start", "reproduction"], now), 7, 901, 66),
                         (True, "factory-implement.yml reproduce=true"))

    def test_a_released_claim_or_an_unknown_start_starts_nothing(self):
        now = reading(row="wait", label="factory:wait")
        go, note = ra.recheck(self.gh(["start", "triage"], now, released=True), 7, 901, 66)
        self.assertFalse(go)
        self.assertIn("handed back", note)
        # A claim from before routes, while a run of the issue works: what going on starts can't be told.
        working = reading(row="working", label="factory:ready-to-plan", actions=("answer", "unclear"))
        go, note = ra.recheck(self.gh(None, working), 7, 901, 66)
        self.assertFalse(go)
        self.assertEqual(note, "Not started: going on starts nothing in this issue's state now (working), so nothing ran.")

    def test_a_stage_run_working_on_the_issue_hands_the_reply_back(self):
        # One that started between the claim's read and its post is older than the claim: the runs since miss it. As
        # act defers a reply while a run works, the claim is released: its replies are pending again, and the run's
        # drain hands them to the handler when it ends, so CD says nothing twice.
        now = reading(row="wait", label="factory:wait")
        now["state"]["working"] = [{"workflow": "factory-triage.yml", "run": 444, "status": "in_progress"}]
        gh = self.gh(["start", "triage"], now)
        self.assertEqual(ra.recheck(gh, 7, 901, 66), (False, ""))
        (number, body), = gh.posts
        self.assertEqual(number, 7)
        self.assertEqual(markers.read({"user": {"id": APP, "type": "Bot"}, "body": body}, "replies", APP),
                         {"v": 1, "from": T1, "release": 901})
        # It says what it waits on and that the factory acts once it ends: nothing for CD to say again.
        self.assertIn("Not started yet: your reply waits for the factory's `factory-triage.yml` run on this "
                      "([run](https://github.com/o/r/actions/runs/444)), and the factory acts on it once that run ends",
                      body)
        self.assertNotIn("again", body.split("-->", 1)[1])

    def test_a_resume_whose_issue_moved_on_never_hands_the_reply_back(self):
        # The issue left needs-input (another start) and that stage's run works: it reads CD's answer in the thread, so
        # handing the reply back could act on it twice. The note says so; nothing is posted or released.
        now = reading(row="working", label="factory:ready-to-plan", actions=("answer", "unclear"))
        now["state"]["working"] = [{"workflow": "factory-plan.yml", "run": 444, "status": "in_progress"}]
        gh = self.gh(["restart", "plan", 500], now)
        go, note = ra.recheck(gh, 7, 901, 66, hand_back=False)
        self.assertEqual((go, gh.posts), (False, []))
        self.assertEqual(note, "Not restarted: this issue isn't waiting on its question any more, and the factory's "
                               "`factory-plan.yml` run on it is working ([run](https://github.com/o/r/actions/runs/444)), "
                               "which reads your answer in the issue's thread, so nothing ran twice.")
        # The release's and resume's own recheck hands it back, as before.
        self.assertEqual(ra.recheck(gh, 7, 901, 66), (False, ""))
        self.assertEqual(len(gh.posts), 1)

    def test_runs_since_the_claim_include_re_runs(self):
        # Every run created in the 30 days a run can be re-run, and one counts when it was created or re-run since
        # the claim: an older run re-run since is a start too.
        gh = ra.GitHub("o/r")
        rows = ["300\tfactory-triage #7\t2026-12-01T00:00:00Z\t2026-12-01T00:00:00Z",
                "301\tfactory-triage #8\t2026-12-15T11:00:00Z\t2026-12-15T11:00:00Z",
                "66\tfactory-triage #7\t2026-12-15T11:00:00Z\t2026-12-15T11:00:00Z"]
        asked = []
        gh._run = lambda args, app=False: asked.append(args) or "\n".join(rows) + "\n"
        self.assertIsNone(gh.started_since("factory-triage.yml", 7, "2026-12-15T10:00:00Z", own=66))
        self.assertEqual(asked[0][:2], ["api", "--paginate"])
        self.assertIn("created=>=2026-11-15T10:00:00Z", asked[0][2])
        rows.append("302\tfactory-triage #7\t2026-12-02T00:00:00Z\t2026-12-15T10:30:00Z")
        self.assertEqual(gh.started_since("factory-triage.yml", 7, "2026-12-15T10:00:00Z", own=66), 302)

    def test_a_claim_it_cant_read_starts_nothing(self):
        now = reading(row="wait", label="factory:wait")
        for claim in ({"id": 901, "user": {"id": APP + 1, "type": "User"}, "created_at": T2,
                       "body": self.claim(["start", "triage"])["body"]},
                      self.claim(["start", "triage"], action="answer")):
            gh = self.gh(None, now, claim=claim)
            self.assertFalse(ra.recheck(gh, 7, 901, 66)[0])
        gh = self.gh(None, now)
        gh.claims = {}
        self.assertFalse(ra.recheck(gh, 7, 901, 66)[0])


class StartsCheckAgain(unittest.TestCase):
    """The release and resume runs a claim starts run the recheck before they start anything, and the revise writer
    reads the head it started from's stop record before the guard writes the revision's."""

    @classmethod
    def setUpClass(cls):
        import yaml
        cls.yaml = yaml

    def step(self, workflow, job, name):
        jobs = self.yaml.safe_load((WORKFLOWS / workflow).read_text())["jobs"]
        return next(s for s in jobs[job]["steps"] if s.get("name") == name)["run"]

    def test_the_revise_writer_finishes_a_carry_on(self):
        # Its own job after the writer, which never fails the run: check, then the hand-over, which checks again,
        # records the head ready and asks factory-ci.yml to read CI on it (no contents token: CI marks it ready).
        jobs = self.yaml.safe_load((WORKFLOWS / "factory-revise.yml").read_text())["jobs"]
        job = jobs["finish-carry-on"]
        self.assertEqual(job["needs"], ["gate", "revise", "writer"])
        self.assertIn("needs.writer.result == 'success' && needs.revise.outputs.status == 'done'", job["if"])
        self.assertIn("inputs.claim != '' && !inputs.resolve", job["if"])
        self.assertIs(job["continue-on-error"], True)
        self.assertEqual(job["permissions"], {"actions": "write", "contents": "read", "issues": "read",
                                              "pull-requests": "read"})
        self.assertIn("finish-carry-on", jobs["drain"]["needs"])
        names = [s.get("name") or s.get("id") for s in job["steps"]]
        check, mark = (job["steps"][names.index(n)] for n in ("Is CD's carry-on finished", "Hand the carried-on draft over"))
        self.assertNotIn("ready", names)
        self.assertIn('finish-carry-on "$PR" "$CLAIM" --head "$HEAD_SHA"', check["run"])
        self.assertEqual(check["env"]["HEAD_SHA"], "${{ needs.writer.outputs.head || needs.gate.outputs.base }}")
        self.assertEqual(mark["if"], "steps.finish.outputs.ready == 'yes'")
        self.assertNotIn("READY_TOKEN", mark["env"])
        self.assertIn("--mark", mark["run"])
        for step in (check, mark):
            self.assertEqual((step["env"]["NEXT_GATE"], step["env"]["GATES_UNKNOWN"]),
                             ("${{ needs.gate.outputs.next_gate }}", "${{ needs.gate.outputs.gates_unknown }}"))
        # A carry-on that can't finish says why on the PR: its draft never waits in silence.
        say = job["steps"][names.index("Say why the carried-on draft stays a draft")]
        self.assertEqual(say["if"], "steps.finish.outputs.say == 'yes'")
        self.assertIn("**Not marked ready:** $WHY", say["run"])
        self.assertNotIn("Is CD's carry-on finished", [s.get("name") for s in jobs["writer"]["steps"]])

    def test_release_and_resume_recheck_before_they_start(self):
        for workflow, job, name, starts in (
                ("factory-release.yml", "release", "Start the triaged stage", 'gh workflow run "$workflow"'),
                ("factory-resume.yml", "resume", "Restart the waiting stage", 'gh workflow run "$workflow"')):
            with self.subTest(workflow=workflow):
                run = self.step(workflow, job, name)
                self.assertIn("reply_act.py recheck", run)
                self.assertLess(run.index("reply_act.py recheck"), run.index(starts))
                # A claim's start reads the item as the handler does: its PRs too.
                perms = self.yaml.safe_load((WORKFLOWS / workflow).read_text())["jobs"][job]["permissions"]
                self.assertEqual(perms.get("pull-requests"), "read")

    def test_the_revise_writer_reads_the_base_heads_state_before_the_guard(self):
        run = self.step("factory-revise.yml", "writer", "Check the commits and the result")
        self.assertLess(run.index("unfinished.py head-state"), run.index("implement_guard.py"))
        self.assertIn("export STOPPED_BASE STOPPED_BASE_READY STOPPED_PR=$PR", run)


if __name__ == "__main__":
    unittest.main()
