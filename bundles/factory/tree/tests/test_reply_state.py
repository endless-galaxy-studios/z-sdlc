"""reply_state.py: what the reply handler reads. The item (an issue, a PR mapped to its issue, a release PR), CD's
replies still to act on (the ledger spread over the App's factory-replies markers, history before the first one,
revise's own requests, the improve harvest's grammar), the state, and the first row of the action table that matches
(z-sdlc's design for v4.0.0, Part 1, § Actions by item and state)."""

import contextlib
import io
import json
import pathlib
import shutil
import subprocess
import sys
import unittest
from unittest import mock

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import gates  # noqa: E402
import markers  # noqa: E402
import questions  # noqa: E402
import reply_state as rs  # noqa: E402
import stages  # noqa: E402

APP = 4242
CD = {"login": "cd", "type": "User", "id": 1}
OTHER = {"login": "someone", "type": "User", "id": 2}
BOT = {"login": "z-software-factory[bot]", "type": "Bot", "id": APP}
T0, T1, T2, T3, T4 = ("2026-12-14T10:00:00Z", "2026-12-14T11:00:00Z", "2026-12-14T12:00:00Z",
                      "2026-12-14T13:00:00Z", "2026-12-14T14:00:00Z")


def app(cid, body, at=T0, on=7):
    return {"id": cid, "on": on, "created_at": at, "body": body, "user": BOT}


def replies_marker(**payload):
    return markers.marker("replies", {"v": 1, **payload})


def reply(rid, at, body="please carry on", kind="comment", cd=True, on=7, **extra):
    return {"kind": kind, "id": rid, "on": on, "created_at": at, "body": body, "user": CD if cd else OTHER, "cd": cd,
            **extra}


def book(app_comments):
    return rs.ledger(app_comments)


class Item(unittest.TestCase):
    def test_branches(self):
        self.assertEqual(rs.branch_kind("factory/12-impl"), (12, "impl"))
        self.assertEqual(rs.branch_kind("factory/12-impl-opus"), (12, "impl"))
        self.assertEqual(rs.branch_kind("factory/12-spec"), (12, "spec"))
        self.assertEqual(rs.branch_kind("factory/12-plan"), (12, "plan"))
        self.assertEqual(rs.branch_kind("factory/12-split"), (12, "split"))
        # A release PR's branch is the gate's pin, as gates.py makes it (its gate id upper case).
        import gates
        self.assertEqual(rs.branch_kind(gates.pin_branch(40, "G2", "0123456789ab" + "0" * 28)), ("release", 40))
        self.assertIsNone(rs.branch_kind("factory/release/40-g2-0123456789ab"))
        for ref in ("feat/thing", "factory/x-impl", "factory/12-other", "factory/12-impl/evil", None):
            self.assertIsNone(rs.branch_kind(ref), ref)

    def test_factory_issue(self):
        self.assertEqual(rs.factory_issue({"labels": ["factory:wait"], "user": CD}, [], APP), "issue")
        triaged = app(1, '<!-- factory-triage: {"state":"wait","tier":"lite"} -->\nWaiting.')
        self.assertEqual(rs.factory_issue({"labels": [], "user": CD}, [triaged], APP), "issue")
        improve = {"labels": [], "user": BOT, "body": "<!-- factory-improve: " + json.dumps(
            {"week": "2026-W50", "until": T1, "items": []}) + " -->\nReport"}
        self.assertEqual(rs.factory_issue(improve, [], APP), "improve")
        self.assertIsNone(rs.factory_issue({"labels": ["bug"], "user": CD}, [], APP))
        # Someone else's issue with an improve-looking body isn't a report.
        self.assertIsNone(rs.factory_issue({**improve, "user": CD}, [], APP))


class Ledger(unittest.TestCase):
    def test_a_redirect_is_the_last_word_on_its_replies(self):
        asked = app(100, replies_marker(**{"from": T0}, redirected={"comment": [11]}) + "\nReply on #7.", T1, on=40)
        b = book([asked])
        self.assertEqual((b["consumed"], b["redirected"]), (set(), {("comment", 11)}))
        replies = [reply(11, T1, on=40), reply(12, T2)]
        self.assertEqual([r["id"] for r in rs.pending(replies, b, T0)], [12])

    def test_the_earliest_cutoff_any_marker_carries_holds(self):
        # A continuation's hold (capped at its run) and a delayed handler pass (capped at its own reply) each post
        # before seeing the other: whichever comes first, a reply either counts is never history.
        hold = app(100, replies_marker(**{"from": T2}) + "\nHeld.", T3)
        late = app(101, replies_marker(**{"from": T1}, deferred={"comment": [11]}), T4)
        self.assertEqual(book([hold, late])["cutoff"], T1)
        self.assertEqual(book([late, hold])["cutoff"], T1)
        self.assertEqual([r["id"] for r in rs.pending([reply(11, "2026-12-14T11:30:00Z")], book([hold, late]), T1)],
                         [11])

    def test_a_claim_consumes_and_a_release_gives_back(self):
        claim = app(100, replies_marker(action="continue", replies={"comment": [11, 12], "review": [21]}) + "\nOn it.")
        b = book([claim])
        self.assertEqual(b["consumed"], {("comment", 11), ("comment", 12), ("review", 21)})
        released = app(101, replies_marker(release=100) + "\nThat didn't start.", at=T1)
        self.assertEqual(book([claim, released])["consumed"], set())

    def test_the_claims_listed(self):
        first = app(100, replies_marker(action="continue", replies={"comment": [11]}), T1)
        released = app(101, replies_marker(release=100), T2)
        second = app(102, replies_marker(action="continue", replies={"comment": [11, 12]}), T3)
        b = book([first, released, second])
        self.assertEqual([(c["id"], c["action"], c["released"], c["again"]) for c in b["claims"]],
                         [(100, "continue", True, False), (102, "continue", False, True)])
        self.assertEqual(b["claims"][1]["replies"], [("comment", 11), ("comment", 12)])

    def test_a_revisions_receipt_is_done(self):
        # The revise writer's receipt (ledger-line) is posted by the run that did the work: no run cites it, and the
        # sweep must never release it, or a label-started revision's requests would be revised again.
        receipt = app(100, "<!-- factory-revise: 1 -->\n" + rs.ledger_line("review:21", T1, 5) + "\n\nRevised.", T2,
                      on=40)
        legacy = app(101, "<!-- factory-revise: 2 -->\n" + replies_marker(
            **{"from": T1, "action": "revise", "replies": {"review": [22]}, "run": 6}) + "\n\nRevised.", T3, on=40)
        no_commit = app(102, replies_marker(**{"from": T1, "action": "revise", "replies": {"review": [23]}, "run": 7})
                        + "\n**The revision made no change.** x", T3, on=40)
        claim = app(103, replies_marker(action="revise", replies={"review": [24]}), T3)
        quoting = app(104, replies_marker(action="revise", replies={"review": [25]}) + "\nLast time: **The revision "
                      "made no change.** This time it will.", T3)
        b = book([receipt, legacy, no_commit, claim, quoting])
        self.assertEqual([(c["id"], c["done"]) for c in b["claims"]],
                         [(100, True), (101, True), (102, True), (103, False), (104, False)])
        # A receipt the old sweep released keeps its replies consumed: no run ever cited it.
        released = app(105, replies_marker(release=101), T3)
        self.assertIn(("review", 22), book([receipt, legacy, released])["consumed"])
        import reply_sweep
        aged = [{**c, "created_at": "2026-12-14T09:00:00Z"} for c in b["claims"]]
        now = __import__("datetime").datetime(2026, 12, 14, 10, 0, tzinfo=__import__("datetime").timezone.utc)
        self.assertEqual(reply_sweep.to_release(aged, {}, now), [(103, "stranded"), (104, "stranded")])

    def test_deferred_consumes_nothing(self):
        ack = app(100, replies_marker(deferred={"comment": [11]}) + "\nI'll act on this when the run finishes.")
        b = book([ack])
        self.assertEqual(b["consumed"], set())
        self.assertEqual(b["deferred"], {("comment", 11)})
        todo = rs.pending([reply(11, T1)], b, T0)
        self.assertEqual([(r["id"], r["deferred"]) for r in todo], [(11, True)])

    def test_malformed_and_other_versions_are_ignored(self):
        bad = [app(1, markers.marker("replies", {"v": 2, "replies": {"comment": [5]}})),
               app(2, replies_marker(replies={"comment": ["5", True, -1, 0], "review": "x"})),
               app(3, "text first\n" + replies_marker(replies={"comment": [6]})),
               {**app(4, replies_marker(replies={"comment": [7]})), "user": CD}]
        self.assertEqual(book([c for c in bad if rs.is_app(c["user"], APP)])["consumed"], set())

    def test_history_is_before_the_first_marker(self):
        # No ledger yet: the App's newest comment is the cutoff.
        plain = [app(1, "old", T0), app(2, "newer", T2)]
        self.assertEqual(rs.history_cutoff(book(plain), plain), T2)
        # The earliest marker's "from" holds, whatever the App posted since.
        comments = [app(1, replies_marker(**{"from": T1, "replies": {"comment": [5]}}), T2),
                    app(2, replies_marker(**{"from": T3, "replies": {"comment": [6]}}), T4)]
        self.assertEqual(rs.history_cutoff(book(comments), comments), T1)
        # A marker without "from" (a revision's) cuts at its own time.
        comments = [app(1, replies_marker(replies={"comment": [5]}), T2)]
        self.assertEqual(rs.history_cutoff(book(comments), comments), T2)
        self.assertEqual(rs.history_cutoff(book([]), []), rs.EPOCH)

    def test_the_cap_keeps_the_reply_that_started_the_handler(self):
        # CD replied at T2; a stage comment landed at T3, before the handler's first marker. Capped at the second
        # before CD's comment, the reply stays pending.
        comments = [app(1, "**Triage:** waiting.", T1), app(2, "**Plan stage report.**", T3)]
        b = book(comments)
        self.assertEqual(rs.history_cutoff(b, comments), T3)
        cap = "2026-12-14T11:59:59Z"
        self.assertEqual(rs.history_cutoff(b, comments, cap), cap)
        self.assertEqual([r["id"] for r in rs.pending([reply(9, T2)], b, rs.history_cutoff(b, comments, cap))], [9])
        # An earlier App comment stands; with none, the cap is the cutoff.
        self.assertEqual(rs.history_cutoff(book(comments[:1]), comments[:1], cap), T1)
        self.assertEqual(rs.history_cutoff(book([]), [], cap), cap)
        # A ledger's own cutoff is never capped.
        led = [app(3, replies_marker(**{"from": T0, "replies": {"comment": [5]}}), T4)]
        self.assertEqual(rs.history_cutoff(book(led), led, cap), T0)

    def test_a_marker_without_a_from_string_cuts_at_its_own_time(self):
        comments = [app(1, replies_marker(**{"from": None, "deferred": {"comment": [5]}}), T2)]
        self.assertEqual(rs.history_cutoff(book(comments), comments), T2)

    def test_replies_older_than_the_app_on_an_item_with_no_ledger_are_history(self):
        comments = [app(1, "**Waiting on you.**", T2)]
        b = book(comments)
        todo = rs.pending([reply(10, T1), reply(11, T3)], b, rs.history_cutoff(b, comments))
        self.assertEqual([r["id"] for r in todo], [11])

    def test_only_cds_replies_count(self):
        todo = rs.pending([reply(10, T1, cd=False), reply(11, T1)], book([]), None)
        self.assertEqual([r["id"] for r in todo], [11])

    def test_a_reply_posted_mid_revision_is_still_pending_afterwards(self):
        # The lost-comment regression: a revision reads what was there when it started, and lists those.
        during = reply(31, T2, on=40)
        revision = app(200, replies_marker(action="revise", replies={"comment": [30]}) + "\nRevision 1.", T3, on=40)
        todo = rs.pending([reply(30, T1, on=40), during], book([revision]), T0)
        self.assertEqual([r["id"] for r in todo], [31])

    def test_revises_own_requests_wait_for_its_run(self):
        review = reply(50, T1, kind="review", on=40, state="CHANGES_REQUESTED", body="Fix the name.")
        later = reply(51, T3, on=40)
        todo = rs.pending([review, later], book([]), T0, revise_started={40: T2})
        self.assertEqual([r["id"] for r in todo], [51])
        # Once no revise run works, an unconsumed request is the handler's.
        self.assertEqual([r["id"] for r in rs.pending([review, later], book([]), T0)], [50, 51])

    def test_the_improve_harvest_keeps_its_grammar(self):
        replies = [reply(60, T1, "accept 1 3"), reply(61, T1, "reject 2: not now"), reply(62, T2, "Why is 4 high?")]
        self.assertEqual([r["id"] for r in rs.pending(replies, book([]), T0, improve=True)], [62])
        self.assertEqual([r["id"] for r in rs.pending(replies, book([]), T0)], [60, 61, 62])
        # A question beside the decisions is the handler's, without them; a decision with only a remark isn't.
        both = [reply(63, T2, "accept 1\nWhy is proposal 2 high priority?"), reply(64, T2, "accept 1\nthanks"),
                reply(65, T2, "reject 3\nPlease explain the cost estimate"), reply(66, T2, "defer 4\nExplain proposal 2."),
                reply(67, T2, "accept 2\nThanks for the update")]
        todo = rs.pending(both, book([]), T0, improve=True)
        self.assertEqual([(r["id"], r["body"]) for r in todo],
                         [(63, "Why is proposal 2 high priority?"), (65, "Please explain the cost estimate"),
                          (66, "Explain proposal 2.")])

    def test_oldest_first(self):
        todo = rs.pending([reply(3, T3), reply(2, T1, kind="inline"), reply(1, T1, kind="review")], book([]), None)
        self.assertEqual([(r["kind"], r["id"]) for r in todo], [("review", 1), ("inline", 2), ("comment", 3)])


def run(rid, title, workflow, status="in_progress", created=T1):
    return {"id": rid, "display_title": title, "path": f".github/workflows/{workflow}", "status": status,
            "created_at": created}


def item(kind="issue", issue=7, prs=(), from_pr=None):
    return {"key": str(issue), "kind": kind, "issue": issue, "from_pr": from_pr,
            "prs": [{"number": n, "kind": k, "draft": True, "head": "a" * 40, "labels": [], "ref": f"factory/{issue}-{k}"}
                    for n, k in prs]}


class State(unittest.TestCase):
    def test_working_runs(self):
        reg = stages.load()
        runs = [run(1, "factory-triage #7", "factory-triage.yml"),
                run(2, "factory-revise: PR #40 claim-none", "factory-revise.yml", "queued"),
                run(3, "factory-triage #8", "factory-triage.yml"),
                run(4, "factory-plan #7", "factory-plan.yml", "completed"),
                run(5, "factory-reply: #7", "factory-reply.yml"),
                run(6, "factory-implement #7", "factory-implement.yml")]
        got = rs.working(runs, 7, {40}, reg, finished_run=6)
        self.assertEqual([r["id"] for _, r in got], [1, 2])

    def test_a_gate_run_waiting_for_approval_is_working(self):
        # So a reply on the item, a request for that gate included, waits for it (CD's rules for replies: an older gate
        # waiting for approval is handled first), and runs after its drain.
        runs = [run(8, "factory-gate #40", "factory-gate.yml", "waiting")]
        self.assertEqual([r["id"] for _, r in rs.working(runs, 7, {40}, stages.load())], [8])

    def test_state_fields(self):
        halt_on = app(1, '<!-- factory-halt: {"label":"factory:pause"} -->\nPaused.', T1)
        stage_q = app(2, "<!-- factory-stage: plan -->\n**Question**", T0)
        runs = [run(9, "factory-revise-doc: PR #41 claim-901", "factory-revise-doc.yml", created=T2)]
        st = rs.state(item(prs=[(41, "plan")]), ["factory:needs-input", "factory:pause"],
                      [stage_q, halt_on], runs, follow_up=True)
        self.assertEqual(st["label"], "factory:needs-input")
        self.assertEqual((st["halted"], st["halt_at"]), ("factory:pause", T1))
        self.assertTrue(st["follow_up"])
        self.assertEqual(st["stage"], "plan")
        self.assertEqual(st["revise_started"], {41: T2})
        self.assertEqual(st["working"], [{"workflow": "factory-revise-doc.yml", "run": 9, "status": "in_progress",
                                          "title": "factory-revise-doc: PR #41 claim-901"}])

    def test_a_resolve_works_but_owns_no_reply(self):
        # A resolve answers no request: its run is the PR's work, but the replies before it started aren't its own.
        runs = [run(9, "factory-revise: PR #41 claim-resolve", "factory-revise.yml", created=T2)]
        st = rs.state(item(prs=[(41, "impl")]), [], [], runs)
        self.assertEqual(st["revise_started"], {})
        # Its title, which says it's a resolve (wait_notice.deferred says so).
        self.assertEqual(st["working"], [{"workflow": "factory-revise.yml", "run": 9, "status": "in_progress",
                                          "title": "factory-revise: PR #41 claim-resolve"}])
        # A document PR's resolve too.
        runs = [run(9, "factory-revise-doc: PR #41 claim-resolve", "factory-revise-doc.yml", created=T2)]
        st = rs.state(item(prs=[(41, "plan")]), [], [], runs)
        self.assertEqual((st["revise_started"], len(st["working"])), ({}, 1))
        # A revision, the review's (claim-none) or a claim's, still owns them.
        for title in ("factory-revise: PR #41 claim-none", "factory-revise: PR #41 claim-905"):
            with self.subTest(title=title):
                st = rs.state(item(prs=[(41, "impl")]), [], [], [run(9, title, "factory-revise.yml", created=T2)])
                self.assertEqual(st["revise_started"], {41: T2})

    def test_a_lifted_halt_is_gone(self):
        comments = [app(1, '<!-- factory-halt: {"label":"factory:stop"} -->', T1),
                    app(2, "<!-- factory-lift: {} -->", T2)]
        self.assertIsNone(rs.open_halt(comments))
        st = rs.state(item(), [], comments, [])
        self.assertEqual((st["halted"], st["halt_at"]), (None, None))

    def test_stop_over_pause_is_set_when_its_own_marker_was(self):
        # A go-ahead between the pause and the stop that replaced it must never lift the stop.
        comments = [app(1, '<!-- factory-halt: {"label":"factory:pause"} -->', T1),
                    app(2, '<!-- factory-halt: {"label":"factory:stop"} -->', T2)]
        self.assertEqual(rs.open_halt(comments), ("factory:stop", T2))
        # The stop's label before the listener answered it: the pause's marker isn't this halt's time.
        st = rs.state(item(), ["factory:stop"], comments[:1], [])
        self.assertEqual((st["halted"], st["halt_at"]), ("factory:stop", None))


class Rows(unittest.TestCase):
    def choose(self, labels=(), it=None, app_comments=(), runs=(), replies=(reply(1, T3),), follow_up=False):
        it = it or item()
        st = rs.state(it, list(labels), list(app_comments), list(runs), follow_up=follow_up)
        return rs.choose(it, st, list(replies))

    def test_every_row_allows_answer_and_unclear(self):
        for labels in ([], ["factory:needs-input"], ["factory:wait"], ["factory:gate"], ["factory:stop"]):
            _, actions, _ = self.choose(labels)
            self.assertIn("answer", actions)
            self.assertIn("unclear", actions)

    def test_needs_input(self):
        question = [app(1, "<!-- factory-stage: triage -->\n**Which?**", T0)]
        self.assertEqual(self.choose(["factory:needs-input"], app_comments=question),
                         ("needs-input", ["answer", "continue", "unclear"], None))
        # No question marker: nothing to restart.
        self.assertEqual(self.choose(["factory:needs-input"])[:2], ("needs-input", ["answer", "unclear"]))

    def test_wait(self):
        self.assertEqual(self.choose(["factory:wait"])[:2], ("wait", ["answer", "continue", "unclear"]))

    def test_held_follow_up(self):
        for state in ("factory:ready-for-dispatch", "factory:ready-to-plan"):
            self.assertEqual(self.choose([state, "factory:follow-up"], follow_up=True)[:2],
                             ("held follow-up", ["answer", "continue", "unclear"]))
        # The label alone, which anyone can add, isn't the factory's provenance.
        self.assertEqual(self.choose(["factory:ready-to-plan", "factory:follow-up"])[0], "in flight, no run")

    def test_filed_follow_up(self):
        body = 'Found in review.\n<!-- factory-follow-up: {"pr":40} -->'
        self.assertTrue(rs.filed_follow_up({"user": BOT, "body": body}, APP))
        self.assertFalse(rs.filed_follow_up({"user": CD, "body": body}, APP))
        self.assertFalse(rs.filed_follow_up({"user": BOT, "body": "no marker"}, APP))

    def test_in_flight_with_no_run(self):
        for state in rs.IN_FLIGHT:
            self.assertEqual(self.choose([state])[:2], ("in flight, no run", ["answer", "continue", "unclear"]))

    def test_a_working_run_moves_nothing(self):
        runs = [run(1, "factory-triage #7", "factory-triage.yml")]
        self.assertEqual(self.choose(["factory:triage"], runs=runs)[:2], ("working", ["answer", "unclear"]))

    def test_review_capped_and_gate_act_on_the_code_pr(self):
        it = item(prs=[(40, "impl")])
        self.assertEqual(self.choose(["factory:review-capped"], it),
                         ("review-capped", ["answer", "revise", "carry-on", "unclear"], 40))
        self.assertEqual(self.choose(["factory:gate"], it), ("gate", ["answer", "revise", "carry-on", "unclear"], 40))
        # With no code PR open there's nothing to carry on or revise.
        self.assertEqual(self.choose(["factory:gate"])[:2], ("gate", ["answer", "unclear"]))

    def test_a_pr_row_acts_only_on_a_branch_the_revision_gate_takes(self):
        # A retired advisor comparison (factory/7-impl-opus) is never revised or carried on: the revision gate takes
        # factory/7-impl alone. Its larger number no longer wins either.
        two = item(prs=[(40, "impl"), (41, "impl")])
        two["prs"][1]["ref"] = "factory/7-impl-opus"
        self.assertEqual(self.choose([], two)[2], 40)
        on_comparison = {**two, "from_pr": 41}
        self.assertEqual(self.choose([], on_comparison)[:2], ("anything else", ["answer", "unclear"]))
        alone = item(prs=[(41, "impl")])
        alone["prs"][0]["ref"] = "factory/7-impl-opus"
        self.assertEqual(self.choose([], alone)[:2], ("anything else", ["answer", "unclear"]))
        # The issue's own code PR, which a revision and a gate act on, before a retired advisor comparison's left open
        # beside it, wherever the reply was posted.
        for from_pr in (40, 41, None):
            two = item(prs=[(40, "impl"), (41, "impl")], from_pr=from_pr)
            two["prs"][0]["ref"] = "factory/7-impl-opus"
            with self.subTest(from_pr=from_pr):
                self.assertEqual(self.choose(["factory:review-capped"], two)[2], 41)
                self.assertEqual(self.choose(["factory:gate"], two)[2], 41)
        # A comparison alone is no target: a revision and a gate would refuse its branch.
        alone = item(prs=[(40, "impl")])
        alone["prs"][0]["ref"] = "factory/7-impl-opus"
        self.assertEqual(self.choose(["factory:gate"], alone), ("gate", ["answer", "unclear"], None))

    def test_halted_continues_only_from_a_reply_after_the_halt(self):
        halt_on = [app(1, '<!-- factory-halt: {"label":"factory:stop"} -->', T2)]
        labels = ["factory:stop", "factory:needs-input"]
        self.assertEqual(self.choose(labels, app_comments=halt_on, replies=[reply(5, T3)])[:2],
                         ("halted", ["answer", "continue", "unclear"]))
        self.assertEqual(self.choose(labels, app_comments=halt_on, replies=[reply(5, T1)])[:2],
                         ("halted", ["answer", "unclear"]))
        # A halt label the listener hasn't answered yet: nothing is newer than it.
        self.assertEqual(self.choose(labels, replies=[reply(5, T3)])[:2], ("halted", ["answer", "unclear"]))

    def test_the_prs_row(self):
        moves = ["answer", "revise", "carry-on", "unclear"]
        self.assertEqual(self.choose([], item(prs=[(40, "impl")])), ("code PR", moves, 40))
        self.assertEqual(self.choose([], item(prs=[(41, "spec")])), ("spec PR", moves, 41))
        self.assertEqual(self.choose([], item(prs=[(42, "plan")]))[0], "plan PR")
        # From the issue, code before plan before spec; from a PR, that PR.
        both = [(41, "spec"), (42, "plan"), (40, "impl")]
        self.assertEqual(self.choose([], item(prs=both))[2], 40)
        self.assertEqual(self.choose([], item(prs=both, from_pr=41))[:3:2], ("spec PR", 41))

    def test_a_code_pr_whose_resolve_stopped_at_its_head(self):
        def resolve(status, head="a" * 40, on=40, **extra):
            body = markers.marker("resolve", {"v": 1, "head": head, "merged": "b" * 40, "status": status, **extra})
            return app(len(head) + len(status), body + "\nNot resolved.", T1, on=on)
        moves = ["answer", "continue", "revise", "carry-on", "unclear"]
        it = item(prs=[(40, "impl")])
        for status in ("escalated", "failed"):
            with self.subTest(status=status):
                self.assertEqual(self.choose([], it, app_comments=[resolve(status)]), ("conflicted code PR", moves, 40))
        st = rs.state(it, [], [resolve("escalated", why="dependency")], [])
        self.assertEqual(st["conflicted"], {"40": {"status": "escalated", "why": "dependency"}})
        # Not when the newest record is for another head (a push since), a hold (the sweep resolves it once the hold
        # clears), a start, a resolution or a clean merge; nor one on another thread. (Only the App's comments are
        # read at all: gather's.)
        for comments in ([resolve("escalated", head="c" * 40)], [resolve("held", why="gate")],
                         [resolve("escalated"), resolve("started")], [resolve("resolved")], [resolve("clean")],
                         [resolve("escalated", on=7)]):
            with self.subTest(comments=[c["body"][:80] for c in comments]):
                self.assertEqual(self.choose([], it, app_comments=comments)[:3:2], ("code PR", 40))
        # The PR's newest record decides: one for another head since (the branch reset to this head after) is newer.
        self.assertEqual(self.choose([], it, app_comments=[resolve("failed"), resolve("escalated", head="c" * 40)])[0],
                         "code PR")
        # A PR retargeted away from the default branch, which a resolve refuses.
        retargeted = item(prs=[(40, "impl")])
        retargeted["prs"][0].update(base="release", default="main")
        self.assertEqual(self.choose([], retargeted, app_comments=[resolve("escalated")])[0], "code PR")
        # A spec or plan PR has its own (revise-doc resolves it).
        plan = item(prs=[(42, "plan")])
        plan["prs"][0]["number"] = 40
        self.assertEqual(self.choose([], plan, app_comments=[resolve("escalated")])[:3:2], ("conflicted plan PR", 40))
        # A run on the item comes first: a resolve that works is working.
        runs = [run(9, "factory-revise: PR #40 claim-resolve", "factory-revise.yml")]
        self.assertEqual(self.choose([], it, app_comments=[resolve("escalated")], runs=runs)[0], "working")

    def test_answer_only_rows(self):
        self.assertEqual(self.choose([], item(kind="improve"))[:2], ("improve report", ["answer", "unclear"]))
        rel = {"key": "pr-50", "kind": "release", "issue": None, "from_pr": 50,
               "prs": [{"number": 50, "kind": "release", "draft": False, "head": "b" * 40, "labels": []}]}
        self.assertEqual(self.choose([], rel)[:2], ("release PR", ["answer", "unclear"]))
        self.assertEqual(self.choose([], item(prs=[(43, "split")], from_pr=43))[:2],
                         ("split or other PR", ["answer", "unclear"]))
        # A state no row names allows only an answer.
        self.assertEqual(self.choose(["factory:advisor"])[:2], ("anything else", ["answer", "unclear"]))


SESSION = {"login": "sessions[bot]", "id": 77, "type": "Bot"}


class FakeGitHub:
    """reply_state.GitHub's reads, from fixed data."""

    def __init__(self, issues, pulls=(), comments=None, reviews=None, inline=None, runs=(), cd_fails=False):
        self.repo = "o/r"
        self._issues = {i["number"]: i for i in issues}
        self._pulls = {p["number"]: p for p in pulls}
        self._comments, self._reviews, self._inline = comments or {}, reviews or {}, inline or {}
        self._runs, self.cd_fails = list(runs), cd_fails

    def issue(self, n):
        return self._issues[n]

    def pull(self, n):
        return self._pulls[n]

    def issue_prs(self, issue):
        out = []
        for p in self._pulls.values():
            hit = rs.branch_kind(p["ref"])
            if p["state"] == "open" and hit and hit[0] == issue:
                out.append({**p, "kind": hit[1]})
        return out

    def comments(self, n):
        return [{**c, "on": n} for c in self._comments.get(n, [])]

    def reviews(self, n):
        return [{**r, "on": n, "kind": "review"} for r in self._reviews.get(n, [])]

    def inline(self, n):
        return [{**r, "on": n, "kind": "inline"} for r in self._inline.get(n, [])]

    def runs(self):
        return self._runs

    def is_cd(self, user):
        if self.cd_fails:
            raise rs.Failed("the permission check failed")
        return user in (CD, SESSION)

    def is_session(self, user):
        return user == SESSION


def issue(n, labels, state="open", user=CD, body="", pull=False):
    return {"number": n, "state": state, "labels": labels, "user": user, "body": body, "pull": pull}


def pull(n, ref, state="open", author=APP):
    return {"number": n, "state": state, "ref": ref, "repo": "o/r", "draft": True, "head": "c" * 40, "labels": [],
            "author": author}


def c(cid, at, body, user=CD):
    return {"id": cid, "created_at": at, "body": body, "user": user}


class RunStart(unittest.TestCase):
    def test_a_reruns_own_start_counts(self):
        # A re-run keeps the run's created_at: the attempt's start (run_started_at) is when it began working.
        got = []
        real = rs.gh_lines
        rs.gh_lines = lambda *a: got.append(a) or [{"created_at": "2026-12-10T09:00:00Z",
                                                   "run_started_at": "2026-12-14T11:00:00Z"}]
        gh = rs.GitHub.__new__(rs.GitHub)
        gh.repo = "o/r"
        try:
            self.assertEqual(gh.second_before_run("555.2"), "2026-12-14T10:59:59Z")
            gh.second_before_run("555")
        finally:
            rs.gh_lines = real
        # The attempt that dispatched it, or a bare run's latest.
        self.assertEqual([a[1] for a in got], ["repos/o/r/actions/runs/555/attempts/2", "repos/o/r/actions/runs/555"])


class RealGitHub(unittest.TestCase):
    def test_it_has_every_read_the_fake_has(self):
        # The fake stands in for it everywhere else: a method only the fake has passes every test and fails on GitHub
        # (is_cd once moved into the sweep's subclass, and every intake failed).
        wanted = {name for name in vars(FakeGitHub) if not name.startswith("_")}
        for cls in (rs.GitHub, rs.CachedGitHub):
            with self.subTest(cls=cls.__name__):
                self.assertEqual({n for n in wanted if not callable(getattr(cls, n, None))}, set())

    @unittest.skipUnless(shutil.which("jq"), "needs jq")
    def test_a_review_with_only_inline_comments_dates_them(self):
        # Its filter once dropped a review with no summary, so a comment CD drafted before the App's newest comment and
        # submitted after it read as history, and was never answered.
        cd = {"login": "cd", "id": 5, "type": "User"}
        answers = {"reviews": [{"id": 70, "state": "COMMENTED", "submitted_at": T3, "body": None, "user": cd},
                               {"id": 71, "state": "PENDING", "submitted_at": None, "body": "", "user": cd},
                               {"id": 72, "state": "APPROVED", "submitted_at": T2, "body": "Fine.", "user": cd}],
                   "comments": [{"id": 73, "pull_request_review_id": 70, "path": "a.py", "line": 3, "created_at": T0,
                                 "body": "Rename this.", "user": cd}]}

        def gh_lines(*args):
            data = json.dumps(answers[args[2].split("?")[0].rsplit("/", 1)[-1]])
            out = subprocess.run(["jq", "-c", args[args.index("--jq") + 1]], input=data, capture_output=True, text=True,
                                 check=True).stdout
            return [json.loads(line) for line in out.splitlines()]
        gh = rs.GitHub.__new__(rs.GitHub)
        gh.repo = "o/r"
        with mock.patch.object(rs, "gh_lines", gh_lines):
            got = gh.reviews(40)
            self.assertEqual([(r["id"], r["created_at"], r["body"]) for r in got], [(70, T3, ""), (72, T2, "Fine.")])
            self.assertEqual([r["id"] for r in rs.with_words(got)], [72])
            self.assertEqual([c["created_at"] for c in rs.as_submitted(got, gh.inline(40))], [T3])


class Unanswered(unittest.TestCase):
    """A request none of a revision's answers covers is kept for the next one, in the same receipt that consumes the rest:
    with a comment of its own, a post that failed left it consumed and unsaid."""

    ASKED = "comment:3,review:6,inline:7"

    def test_one_receipt_consumes_the_answered_and_keeps_the_rest(self):
        line = rs.ledger_line(self.ASKED, T1, 9, 77, left="review:6,inline:7")
        self.assertIn('"replies":{"comment":[3]}', line)
        self.assertIn('"left":{"review":[6],"inline":[7]}', line)
        book = rs.ledger([app(20, line + "\n**Revision 1 of 3:** Done.", T2, on=40)])
        self.assertEqual(book["consumed"], {("comment", 3), ("review", 6), ("inline", 7)})
        self.assertEqual(book["kept"], {40: {("review", 6), ("inline", 7)}})
        # The next revision, given them, answers them.
        after = app(21, rs.ledger_line("review:6,inline:7", T1, 10) + "\nDone.", T3, on=40)
        self.assertEqual(rs.ledger([app(20, line + "\nDone.", T2, on=40), after])["kept"], {})
        with self.assertRaises(ValueError):
            rs.ledger_line(self.ASKED, T1, 9, left="comment:99")

    def test_a_receipt_with_none_left_is_as_before(self):
        self.assertEqual(rs.ledger_line(self.ASKED, T1, 9, 77), rs.ledger_line(self.ASKED, T1, 9, 77, left=""))
        self.assertNotIn("left", rs.ledger_line(self.ASKED, T1, 9, 77))


class Read(unittest.TestCase):
    def world(self, **kw):
        q = app(1, "<!-- factory-stage: plan -->\n**Which one?**", T1)
        return FakeGitHub(
            [issue(7, ["factory:needs-input"]), issue(40, [], pull=True), issue(9, ["bug"]),
             issue(60, [], pull=True), issue(61, [], pull=True), issue(8, ["factory:wait"], state="closed")],
            [pull(40, "factory/7-impl"), pull(60, "feat/x"), pull(61, "factory/release/40-G1-0123456789ab")],
            comments={7: [q, c(2, T0, "old"), c(3, T2, "B, please"), c(4, T2, "drive-by", OTHER)],
                      40: [c(5, T3, "on the PR")]},
            reviews={40: [{"id": 6, "state": "COMMENTED", "created_at": T3, "body": "looks off", "user": CD}]},
            inline={40: [{"id": 7, "review": 6, "path": "a.py", "line": 3, "created_at": T3, "body": "here",
                          "user": CD}]},
            **kw)

    def test_an_issue(self):
        got = rs.read(self.world(), "7", APP)
        # The newest reply is on PR 40: a pass the issue's key started is about it.
        self.assertEqual(got["item"], {"key": "7", "kind": "issue", "issue": 7, "from_pr": 40})
        self.assertEqual((got["row"], got["cutoff"]), ("needs-input", T1))
        self.assertEqual([(r["kind"], r["id"]) for r in got["pending"]],
                         [("comment", 3), ("comment", 5), ("review", 6), ("inline", 7)])
        self.assertEqual(got["pending"][3]["path"], "a.py")

    def test_whether_each_code_prs_head_has_work_left(self):
        # Carry-on's ready reads it (CD, 2026-12-15: nothing is marked ready that isn't): the head's own stop record.
        world = self.world()
        self.assertEqual(rs.read(world, "7", APP)["state"]["heads"], {"40": "unknown"})
        stop = markers.marker("stopped", {"v": 1, "pr": 40, "head": "c" * 40, "run": 9, "work": "revision"})
        world._comments[40] = world._comments[40] + [app(8, stop + "\n**Revision 1 of 3:** ...", T3)]
        self.assertEqual(rs.read(world, "7", APP)["state"]["heads"], {"40": "revision"})

    def test_the_thread_is_evidence(self):
        got = rs.read(self.world(), "7", APP)
        self.assertEqual([(t["id"], t["from"]) for t in got["thread"]],
                         [(2, "CD"), (1, "factory"), (3, "CD"), (4, "someone else"), (5, "CD"), (6, "CD"), (7, "CD")])
        self.assertEqual(got["pending"][0]["author"], "cd")
        long = self.world()
        long._comments[7].append(c(8, T4, "x" * 5000))
        self.assertTrue(rs.read(long, "7", APP)["thread"][-1]["body"].endswith(" [cut]"))
        # A code revision's copy of its verification is the app's: the answers it carries in words fit the cut.
        copy = markers.marker("verification", {"v": 1, "head": "c" * 40, "verification": [{"what": "x" * 160}] * 20})
        revision = self.world()
        revision._comments[7].append(app(8, f"<!-- factory-revise: 1 -->\n{copy}\n\n**Revision 1 of 3:** done.", T4))
        self.assertEqual(rs.read(revision, "7", APP)["thread"][-1]["body"],
                         "<!-- factory-revise: 1 -->\n\n**Revision 1 of 3:** done.")

    def test_the_question_the_issue_waits_on(self):
        # The waiting question's marker is read once, as asked; the thread has its words without it.
        import questions
        result = {"status": "needs-input", "questions": [{"found": "", "ask": "Which one?", "why": "", "options": [
            {"label": "A", "consequence": "", "recommended": True}, {"label": "B", "consequence": "", "recommended": False}]}]}
        body = questions.render("plan", result, "**Stopped.**", ["<!-- factory-stage: plan -->"], "", "https://run")
        world = self.world()
        world._comments[7][0] = app(1, body, T1)
        got = rs.read(world, "7", APP)
        self.assertEqual((got["asked"]["comment"], got["asked"]["stage"]), (1, "plan"))
        self.assertEqual([o["code"] for o in got["asked"]["questions"][0]["options"]], ["1a", "1b"])
        factory = next(t for t in got["thread"] if t["id"] == 1)
        self.assertTrue(factory["body"].startswith("<!-- factory-stage: plan -->\n**Stopped.**"), factory["body"])
        # Nor once the issue has moved on (triage's wait, say, posts no stage marker).
        world._issues[7] = issue(7, ["factory:wait"])
        self.assertIsNone(rs.read(world, "7", APP)["asked"])
        world._issues[7] = issue(7, ["factory:needs-input"])
        # A question from before options, or on a PR, isn't waited on.
        self.assertIsNone(rs.read(self.world(), "7", APP)["asked"])
        world._comments[40] = [app(1, body, T1)]
        world._comments[7] = world._comments[7][1:]
        self.assertIsNone(rs.read(world, "7", APP)["asked"])

    def test_the_issue_body_is_evidence(self):
        # A weekly report's proposals are in its body: the classifier gets it, without the App's leading markers, cut
        # to its share.
        world = self.world()
        world._issues[7]["body"] = '<!-- factory-triage: {"state":"wait"} -->\nThe report.\n1. Proposal one.'
        self.assertEqual(rs.read(world, "7", APP)["body"], "The report.\n1. Proposal one.")
        world._issues[7]["body"] = "x" * (rs.BODY_CHARS + 50)
        self.assertTrue(rs.read(world, "7", APP)["body"].endswith(" [cut]"))
        # A credential pasted into the issue never reaches the reply artifact or the classifier.
        world._issues[7]["body"] = "Use this key:\n-----BEGIN RSA PRIVATE KEY-----\nMIIE"
        self.assertEqual(rs.read(world, "7", APP)["body"], "[not shown: a line in it looks like a credential]")
        self.assertEqual(rs.read(self.world(), "pr-61", APP).get("body", ""), "")

    def test_an_inline_comment_counts_from_its_reviews_submission(self):
        # Drafted before a cutoff, published after it with its review: it's said when the review is submitted.
        world = self.world()
        world._reviews[40] = [{"id": 70, "state": "COMMENTED", "created_at": T3, "body": "", "user": CD}]
        world._inline[40] = [{"id": 71, "review": 70, "path": "a.py", "line": 3, "created_at": T0, "body": "Rename this.",
                              "user": CD}]
        got = rs.read(world, "pr-40", APP)
        # The review itself says nothing, so its comment is the one reply.
        self.assertEqual([(r["kind"], r["id"]) for r in got["pending"] if r["on"] == 40 and r["kind"] != "comment"],
                         [("inline", 71)])

    def test_the_issue_thread_only(self):
        got = rs.read(self.world(), "7", APP, sources="issue")
        self.assertEqual([r["id"] for r in got["pending"]], [3])

    def test_a_pr_is_its_issues(self):
        got = rs.read(self.world(), "pr-40", APP)
        self.assertEqual(got["item"], {"key": "7", "kind": "issue", "issue": 7, "from_pr": 40})

    def test_an_issue_with_a_factory_pr_is_the_factorys(self):
        # A direct fix started by its label loses the label when the draft is published, and triage never ran.
        world = self.world()
        world._issues[9] = issue(9, ["bug"])
        world._pulls[44] = pull(44, "factory/9-impl")
        world._issues[44] = issue(44, [], pull=True)
        self.assertEqual(rs.read(world, "pr-44", APP)["item"]["key"], "9")
        self.assertEqual(rs.read(world, "9", APP)["item"]["kind"], "issue")
        # Only a PR the App opened: a person's branch named like the factory's leaves the issue a person's.
        world._pulls[44]["author"] = 77
        self.assertEqual(rs.read(world, "9", APP), {"item": None, "why": "not a factory issue"})
        self.assertEqual(rs.read(world, "pr-44", APP), {"item": None, "why": "not a factory PR"})
        # Beside the App's PR on the same issue, a person's is never one of the item's: its threads aren't read.
        world._pulls[44]["author"] = APP
        world._pulls[45] = pull(45, "factory/9-impl-mine", author=77)
        world._issues[45] = issue(45, [], pull=True)
        self.assertEqual([p["number"] for p in rs.read(world, "9", APP)["state"]["prs"]], [44])
        self.assertEqual(rs.read(world, "pr-45", APP), {"item": None, "why": "not a factory PR"})

    def test_not_the_factorys(self):
        self.assertEqual(rs.read(self.world(), "9", APP), {"item": None, "why": "not a factory issue"})
        self.assertEqual(rs.read(self.world(), "pr-60", APP), {"item": None, "why": "not a factory PR"})
        self.assertEqual(rs.read(self.world(), "8", APP), {"item": None, "why": "closed"})

    def test_a_release_pr(self):
        got = rs.read(self.world(), "pr-61", APP)
        self.assertEqual((got["item"]["key"], got["item"]["kind"], got["row"]), ("pr-61", "release", "release PR"))

    def test_a_drains_own_run_isnt_working(self):
        runs = [run(77, "factory-plan #7", "factory-plan.yml")]
        self.assertEqual(rs.read(self.world(runs=runs), "7", APP)["state"]["working"][0]["run"], 77)
        self.assertEqual(rs.read(self.world(runs=runs), "7", APP, finished_run=77)["state"]["working"], [])

    def test_a_reply_from_before_a_resolve_started_is_pending_while_it_works(self):
        # CD's PR comment (T3), read after the conflict sweep dispatched a resolve (T4): the intake pass acts on it. Left
        # to the resolve's drain, it would be history there (no marker yet; the cap is the second before the run).
        resolve = run(88, "factory-revise: PR #40 claim-resolve", "factory-revise.yml", created=T4)
        got = rs.read(self.world(runs=[resolve]), "pr-40", APP, cap="2026-12-14T12:59:59Z")
        self.assertEqual(got["state"]["working"][0]["run"], 88)
        self.assertIn(5, [r["id"] for r in got["pending"]])

    def test_a_failed_permission_check_fails_the_read(self):
        with self.assertRaises(rs.Failed):
            rs.read(self.world(cd_fails=True), "7", APP)


class Owed(unittest.TestCase):
    """A step the factory continued itself is held while CD's replies wait (CD, 2026-12-15)."""

    def test_held_until_a_claim_settles_it(self):
        held = app(1, markers.marker("owed", {"v": 1, "workflow": "factory-plan.yml", "item": 7, "run": 70}) +
                   "\nHeld.", T1)
        other = app(2, markers.marker("owed", {"v": 1, "workflow": "factory-implement.yml", "item": 7, "run": 71}), T1)
        self.assertEqual([o["run"] for o in rs.owed([held, other], set())], [70, 71])
        rerun = app(3, replies_marker(action="answer", replies={"comment": [5]}, owed={"rerun": [70]}), T2)
        dropped = app(4, replies_marker(action="revise", replies={"comment": [6]}, owed={"dropped": [71]}), T3)
        comments = [held, other, rerun, dropped]
        self.assertEqual(rs.owed(comments, rs.ledger(comments)["settled"]), [])
        st = rs.state(item(), [], [held, other, rerun], [])
        self.assertEqual([o["run"] for o in st["owed"]], [71])
        # Malformed or another version: not a held step.
        bad = app(5, markers.marker("owed", {"v": 2, "workflow": "factory-plan.yml", "item": 7, "run": 72}), T1)
        self.assertEqual(rs.owed([bad], set()), [])

    def test_a_hold_for_a_gates_results_says_while_theyre_missing(self):
        asked = app(20, gates.marker(gates.REQUEST, {"request": {"gate": "G2"}, "run_url": "https://run"}) + "\nDo it.", T2)
        hold = app(21, markers.marker("owed", {"v": 1, "workflow": "factory-implement.yml", "item": 7, "run": 71, "gate": "G2"})
                   + "\nWaiting for you.", T3)
        plain = app(22, markers.marker("owed", {"v": 1, "workflow": "factory-plan.yml", "item": 7, "run": 72}) + "\nHeld.", T3)

        def missing(*said, on=40):
            gh = FakeGitHub([issue(7, ["factory:gate"], user={"id": APP, "type": "Bot"}), issue(40, [], pull=True)],
                            [pull(40, "factory/7-impl"), pull(41, "factory/7-plan")],
                            {7: [hold, plain], 40: [asked], 41: []})
            gh._comments[on] = gh._comments[on] + list(said)
            return [(o["run"], o.get("missing")) for o in rs.read(gh, "7", APP)["state"]["owed"]]

        waits, given = [(71, True), (72, None)], [(71, None), (72, None)]
        self.assertEqual(missing(), waits)
        self.assertEqual(missing(c(30, T4, "Checked it, all looks fine.", SESSION)), waits)
        self.assertEqual(missing(c(30, T4, "**G2's results.** `version`: abc", SESSION)), given)
        self.assertEqual(missing(c(30, T4, "nothing to report"), on=7), given)
        # On another PR of the issue: report_back.py, which the held run reads, doesn't look there.
        self.assertEqual(missing(c(30, T4, "**G2's results.** `version`: abc", SESSION), on=41), waits)
        # From before the gate was asked for, or not CD's.
        self.assertEqual(missing(c(30, T1, "nothing to report")), waits)
        self.assertEqual(missing(c(30, T4, "G2's results: abc", {"login": "pm", "id": 5, "type": "User"})), waits)

    def test_waiting_is_cds_pending_replies(self):
        world = Read().world()
        self.assertEqual(rs.waiting(world, "7", APP), [("comment", 3), ("comment", 5), ("review", 6), ("inline", 7)])
        self.assertEqual(rs.waiting(world, "9", APP), [])

    def test_a_hold_reads_the_continuing_run_only_with_no_ledger(self):
        world = Read().world()
        read_runs = []
        # No ledger. The run started after the App's question (T1) and before CD's replies; the factory's report
        # came after them (T4). The cutoff is the App's newest comment from before the run: the question, not the
        # report, and never later than a reply whose own handler pass is still to come.
        world._comments[7].append(app(81, "**Ready for a plan.**", T4))
        # A reply from just before the run (its own handler pass still to come) stays pending too.
        world._comments[7].append(c(9, "2026-12-14T11:15:00Z", "first thoughts"))
        world.second_before_run = lambda run: read_runs.append(run) or "2026-12-14T11:29:59Z"
        words, cutoff = rs.waiting_read(world, "7", APP, since_run="555")
        self.assertEqual((cutoff, read_runs), (T1, ["555"]))
        self.assertEqual(words, [("comment", 9), ("comment", 3), ("comment", 5), ("review", 6), ("inline", 7)])
        world._comments[7] = [x for x in world._comments[7] if x["id"] != 9]
        # With no App comment from before the run, the run's start.
        world._comments[7] = [x for x in world._comments[7] if x["id"] not in (1, 81)]
        self.assertEqual(rs.waiting_read(world, "7", APP, since_run="555")[1], "2026-12-14T11:29:59Z")
        # Uncapped, the report makes them history.
        world._comments[7].append(app(81, "**Ready for a plan.**", T4))
        self.assertEqual(rs.waiting_read(world, "7", APP), ([], T4))
        # With a ledger, its cutoff holds: the run is never read, and nothing more is written.
        world._comments[7].insert(0, app(80, replies_marker(**{"from": T0}, deferred={"comment": [3]}), T0))
        read_runs.clear()
        self.assertEqual(rs.waiting_read(world, "7", APP, since_run="555")[1], None)
        self.assertEqual(read_runs, [])

    def test_a_redirected_reply_holds_nothing(self):
        # The PR comment the handler asked CD to give on the issue is handled: nothing waits on it.
        world = Read().world()
        world._comments[40] = world._comments.get(40, []) + [
            app(90, replies_marker(**{"from": T0}, redirected={"comment": [5]}) + "\nReply on #7.", T4, on=40)]
        self.assertEqual(rs.waiting(world, "7", APP), [("comment", 3), ("review", 6), ("inline", 7)])


class Claimed(unittest.TestCase):
    """reply_state.py claimed: CD's answers as a stage reads them, wherever CD posted them (process/factory.md D1 rule
    7): the claim that restarted it, the continue that answered the waiting question, and CD's other PR answers."""

    def world(self, extra_issue=(), extra_pr=(), **kw):
        return FakeGitHub(
            [issue(7, ["factory:needs-input"]), issue(40, [], pull=True)], [pull(40, "factory/7-impl")],
            comments={7: [c(1, T1, "1b? what would that cost"), *extra_issue],
                      40: [c(3, T2, "1a, go ahead"), c(4, T2, "drive-by", OTHER), *extra_pr]}, **kw)

    QUESTION = app(50, '<!-- factory-stage: plan -->\n' + markers.marker("questions", {"v": 1, "stage": "plan", "questions": [
        {"id": "q1", "found": "", "ask": "Which?", "options": [
            {"code": "1a", "label": "CSV", "consequence": "", "recommended": False},
            {"code": "1b", "label": "JSON", "consequence": "", "recommended": False}]}]}) + "\n**Stopped.**", T0)

    def test_a_claims_replies_on_the_issue_and_a_pr(self):
        claim = app(32, replies_marker(action="continue", replies={"comment": [3, 1]}) + "\nContinuing.", T3, on=40)
        got = rs.claimed(self.world(extra_issue=[self.QUESTION], extra_pr=[claim]), 7, APP, 32)
        # Oldest first, as the handler shows them; the continue that answered the question is this one.
        self.assertEqual([(r["id"], r["on"], r["body"]) for r in got["claimed"]], [(1, 7, "1b? what would that cost"),
                                                                                   (3, 40, "1a, go ahead")])
        self.assertEqual(got["accepted"], got["claimed"])
        self.assertEqual((got["earlier"], got["earlier_unread"]), ([], []))

    def test_only_cds_and_none_left_fails(self):
        claim = app(32, replies_marker(action="continue", replies={"comment": [3, 4]}), T3, on=40)
        self.assertEqual([r["id"] for r in rs.claimed(self.world(extra_pr=[claim]), 7, APP, 32)["claimed"]], [3])
        only_other = app(32, replies_marker(action="continue", replies={"comment": [4]}), T3, on=40)
        with self.assertRaises(rs.Failed):
            rs.claimed(self.world(extra_pr=[only_other]), 7, APP, 32)

    def test_a_claim_or_reply_that_cant_be_read_fails(self):
        # The claim's comment isn't there (its PR closed, say), or one of its replies isn't: never part of an answer.
        with self.assertRaises(rs.Failed):
            rs.claimed(self.world(), 7, APP, 32)
        claim = app(32, replies_marker(action="continue", replies={"comment": [3, 9]}), T3, on=40)
        with self.assertRaises(rs.Failed) as e:
            rs.claimed(self.world(extra_pr=[claim]), 7, APP, 32)
        self.assertIn("comment:9", str(e.exception))

    def test_only_an_open_continue(self):
        # A released claim, an answer's or a revision's receipt is no restart's answer.
        for marker in (replies_marker(action="answer", replies={"comment": [3]}),
                       replies_marker(action="revise", replies={"comment": [3]})):
            with self.subTest(marker=marker), self.assertRaises(rs.Failed):
                rs.claimed(self.world(extra_pr=[app(32, marker, T3, on=40)]), 7, APP, 32)
        claim = app(32, replies_marker(action="continue", replies={"comment": [3]}), T3, on=40)
        release = app(33, replies_marker(release=32), T4, on=40)
        with self.assertRaises(rs.Failed):
            rs.claimed(self.world(extra_pr=[claim, release]), 7, APP, 32)

    def test_a_mixed_batchs_leftover_keeps_the_issue_waiting(self):
        # The answer on the issue (comment 1) was claimed alone; CD's unrelated comment on the code PR (3) stays
        # pending. The issue still waits on its question, so the resume's recheck reads the restart its claim recorded.
        first = app(32, replies_marker(**{"from": T0}, action="continue", replies={"comment": [1]},
                                       route=["restart", "plan", 50]), T2)
        got = rs.read(self.world(extra_issue=[self.QUESTION, first]), "7", APP)
        self.assertEqual([r["id"] for r in got["pending"]], [3])
        self.assertEqual((got["row"], "continue" in got["actions"]), ("needs-input", True))

    def test_a_later_start_reads_the_accepted_answer_and_earlier_pr_answers(self):
        # Triage's question (50) was answered on the PR (comment 3, continue 32); a later stage starts with no claim (a
        # continuation): its picks are the accepted answer's, never the reply CD asked back on the issue (comment 1).
        first = app(32, replies_marker(action="continue", replies={"comment": [3]}, route=["restart", "plan", 50]), T2, on=40)
        got = rs.claimed(self.world(extra_issue=[self.QUESTION], extra_pr=[first]), 7, APP)
        self.assertNotIn("claimed", got)
        self.assertEqual([r["id"] for r in got["accepted"]], [3])
        self.assertEqual([(r["id"], r["on"]) for r in got["earlier"]], [(3, 40)])
        # A go-on later (factory-release's "try again", continue 54): its own reply is claimed, the picks stay 1a's.
        again = app(54, replies_marker(action="continue", replies={"comment": [6]}), T4)
        world = self.world(extra_issue=[self.QUESTION, c(6, T3, "try again"), again], extra_pr=[first])
        got = rs.claimed(world, 7, APP, 54)
        self.assertEqual(([r["id"] for r in got["claimed"]], [r["id"] for r in got["accepted"]]), ([6], [3]))
        # The accepted answer's PR closed since: no picks, never the thread's in its place, and the reply named.
        world = self.world(extra_issue=[self.QUESTION, c(6, T3, "try again"), again])
        world._comments[7].append(app(36, replies_marker(action="continue", replies={"comment": [9]},
                                                         route=["restart", "plan", 50]), T2))
        got = rs.claimed(world, 7, APP, 54)
        self.assertEqual((got["accepted"], got["accepted_unread"]), ([], ["comment:9"]))
        self.assertEqual(questions.context([], APP, got)["accepted_unread"], ["comment:9"])
        # An answer whose PR closed since can't be read: said, not silently dropped.
        world = self.world(extra_issue=[self.QUESTION, c(6, T3, "try again"), again])
        world._comments[7].append(app(35, replies_marker(action="continue", replies={"comment": [8]}), T2))
        got = rs.claimed(world, 7, APP, 54)
        self.assertEqual(got["earlier_unread"], ["comment:8"])

    def test_a_claim_for_another_question_doesnt_answer_this_one(self):
        # A continue that answered an older question (its claim names it), rerun while the issue waits on question 50:
        # it doesn't answer 50, so the picks aren't its.
        old = app(32, replies_marker(action="continue", replies={"comment": [3]}, route=["restart", "plan", 10]), T2, on=40)
        got = rs.claimed(self.world(extra_issue=[self.QUESTION], extra_pr=[old]), 7, APP, 32)
        # The handler's ledger is on the item, and nothing in it answered 50: no picks, never the thread's.
        self.assertEqual(got["accepted"], [])

    def test_a_continue_that_started_something_else_answered_no_question(self):
        # The issue moved on from question 50 with no restart claim; CD's later "try again" started triage from wait
        # (route start): the question was left behind, so no reply is its answer, neither "try again" nor "1b? what
        # would that cost" (comment 1, a question CD asked back), and the stage gets no picks.
        start = app(54, replies_marker(action="continue", replies={"comment": [6]}, route=["start", "triage"]), T4)
        world = self.world(extra_issue=[self.QUESTION, c(6, T3, "try again"), start])
        got = rs.claimed(world, 7, APP)
        self.assertEqual(got["accepted"], [])
        self.assertEqual([r["id"] for r in rs.claimed(world, 7, APP, 54)["claimed"]], [6])
        # The issue's thread as the stage's context reads it, CD's comments annotated (people.py).
        comments = [dict(x, on=7, cd=x["user"] == CD) for x in world._comments[7]]
        self.assertEqual(questions.context(comments, APP, got)["answers"], [])
        # Without the ledger's word (no claim at all), the thread's replies are read as before.
        self.assertNotEqual(questions.context(comments[:-1], APP, None)["answers"], [])
        # A start whose recheck skipped it, then a restart that names the question: the restart answers it.
        restart = app(56, replies_marker(action="continue", replies={"comment": [8]}, route=["restart", "plan", 50]), T4)
        world = self.world(extra_issue=[self.QUESTION, c(6, T3, "try again"), start, c(8, T4, "1a"), restart])
        self.assertEqual([r["id"] for r in rs.claimed(world, 7, APP)["accepted"]], [8])
        # A conflicted PR's resolve, as the writer claims it (its route), is the PR's: it answers nothing of the issue's,
        # before a restart that does or with none at all, when the stage gets no picks (not "1b? what would that cost").
        resolve = app(57, replies_marker(action="continue", replies={"comment": [3]}, route=["resolve", 40, "a" * 40]),
                      T3, on=40)
        world = self.world(extra_issue=[self.QUESTION, c(8, T4, "1a"), restart], extra_pr=[resolve])
        self.assertEqual([r["id"] for r in rs.claimed(world, 7, APP)["accepted"]], [8])
        world = self.world(extra_issue=[self.QUESTION], extra_pr=[resolve])
        got = rs.claimed(world, 7, APP)
        self.assertEqual(got["accepted"], [])
        thread = [dict(x, on=7, cd=x["user"] == CD) for x in world._comments[7]]
        self.assertEqual(questions.context(thread, APP, got)["answers"], [])
        # A restart with no question recorded, and a claim from before routes, still answer it. (A lift's claim is its
        # own action, never a continue: reply_act.py.)
        for route in (["restart", "plan"], None):
            with self.subTest(route=route):
                claim = app(54, replies_marker(action="continue", replies={"comment": [6]},
                                               **({"route": route} if route else {})), T4)
                world = self.world(extra_issue=[self.QUESTION, c(6, T3, "1a"), claim])
                self.assertEqual([r["id"] for r in rs.claimed(world, 7, APP)["accepted"]], [6])

    def test_an_issue_that_isnt_the_factorys_yet_has_nothing_to_add(self):
        world = FakeGitHub([issue(7, ["bug"])])
        self.assertEqual(rs.claimed(world, 7, APP), {"accepted": None, "earlier": [], "earlier_unread": []})
        with self.assertRaises(rs.Failed):
            rs.claimed(world, 7, APP, 32)


class Requests(unittest.TestCase):
    """What a revision answers (R4): read by ID, so a reply posted while a revision works is never lost."""

    def world(self, extra_app=(), **kw):
        legacy = app(30, "<!-- factory-revise: 1 -->\n\n**Revision 1 of 3:** done.", T1, on=40)
        return FakeGitHub(
            [issue(7, ["factory:review-capped"]), issue(40, [], pull=True)],
            [pull(40, "factory/7-impl")],
            comments={7: [c(1, T0, "on the issue")],
                      40: [legacy, c(2, T0, "before revision 1"), c(3, T2, "rename it"), c(4, T2, "drive-by", OTHER),
                           *extra_app]},
            reviews={40: [{"id": 5, "state": "CHANGES_REQUESTED", "created_at": T3, "body": "and the test",
                           "user": CD}]},
            inline={40: [{"id": 6, "review": 5, "path": "a.py", "line": 3, "created_at": T3, "body": "here",
                          "user": CD}]}, **kw)

    def test_cds_unconsumed_replies_on_the_pr_since_its_last_legacy_revision(self):
        got = rs.requests(self.world(), 40, APP)
        self.assertEqual(got["ids"], {"comment": [3], "review": [5], "inline": [6]})
        self.assertEqual([r["author"] for r in got["requests"]], ["cd", "cd", "cd"])
        self.assertEqual(got["requests"][-1]["path"], "a.py")

    def test_an_answer_asked_for_on_the_issue_is_never_a_revision_request(self):
        # Comment 3 was an answer to the issue's question, which the handler asked CD to give on the issue.
        asked = app(33, replies_marker(**{"from": T0}, redirected={"comment": [3]}) + "\nReply on #7.", T2, on=40)
        got = rs.requests(self.world([asked]), 40, APP)
        self.assertEqual(got["ids"], {"review": [5], "inline": [6]})

    def test_a_claims_reply_asked_for_on_the_issue_since_isnt_a_request(self):
        claim = app(32, replies_marker(action="revise", replies={"comment": [1, 3]}) + "\nRevising.", T3, on=7)
        asked = app(34, replies_marker(**{"from": T0}, redirected={"comment": [3]}) + "\nReply on #7.", T4, on=40)
        world = self.world([asked])
        world._comments[7].append(claim)
        self.assertEqual(rs.requests(world, 40, APP, claim=32)["ids"], {"comment": [1]})

    def test_a_revision_or_claim_consumes(self):
        revision = app(31, "<!-- factory-revise: 2 -->\n" + replies_marker(action="revise", replies={"comment": [3]}),
                       T3, on=40)
        got = rs.requests(self.world([revision]), 40, APP)
        self.assertEqual(got["ids"], {"review": [5], "inline": [6]})

    def test_the_claims_replies_wherever_they_were(self):
        claim = app(32, replies_marker(action="revise", replies={"comment": [1, 3]}) + "\nRevising.", T3, on=7)
        world = self.world()
        world._comments[7].append(claim)
        got = rs.requests(world, 40, APP, claim=32)
        self.assertEqual(got["ids"], {"comment": [1, 3]})
        with self.assertRaises(rs.Failed):
            rs.requests(world, 40, APP, claim=999)

    def stop(self, cid, replies, at=T3, on=40):
        """A revision's stop in its resolution (resolve_notice.py, STOPPED): its requests kept for the next revision."""
        return app(cid, markers.marker("resolve", {"v": 1, "head": "a" * 40, "merged": "b" * 40, "status": "escalated"})
                   + "\n" + rs.ledger_line(replies, T1, 77, action="stopped") + "\n\n**Not revised: the merge stopped.**",
                   at, on=on)

    def test_a_stopped_revisions_requests_are_kept_for_the_next(self):
        # The handler's claim started a revision (comment 1 on the issue, comment 3 on the PR) that stopped in its
        # resolution: both stay consumed, so nothing acts on them before CD answers, and are no one's answer.
        claim = app(32, replies_marker(action="revise", replies={"comment": [1, 3]}) + "\nRevising.", T2, on=7)
        stop = self.stop(35, "comment:1,comment:3")
        b = book([claim, stop])
        self.assertLessEqual({("comment", 1), ("comment", 3)}, b["consumed"])
        self.assertEqual(b["kept"], {40: {("comment", 1), ("comment", 3)}})
        world = self.world([stop])
        world._comments[7].append(claim)
        # CD answers the decision by reply: the handler's next claim takes its own reply and the kept ones.
        answer = app(36, replies_marker(action="revise", replies={"review": [5]}) + "\nRevising.", T4, on=40)
        world._comments[40].append(answer)
        self.assertEqual(rs.requests(world, 40, APP, claim=36)["ids"], {"comment": [1, 3], "review": [5]})
        # Or by review and factory:revise (no claim): the PR's unrevised replies, and the kept ones, the issue's too.
        world._comments[40].remove(answer)
        self.assertEqual(rs.requests(world, 40, APP)["ids"], {"comment": [1, 3], "review": [5], "inline": [6]})
        # One the handler since asked CD to give on the issue (redirected) isn't a change request any more.
        asked = app(39, replies_marker(**{"from": T0}, redirected={"comment": [3]}) + "\nReply on #7.", T4, on=40)
        world._comments[40].append(asked)
        self.assertEqual(rs.requests(world, 40, APP)["ids"], {"comment": [1], "review": [5], "inline": [6]})
        world._comments[40].remove(asked)
        # A reply whose author isn't CD now (people.py, read live) isn't taken.
        world._comments[7] = [c(1, T0, "on the issue", OTHER)]
        world._comments[7].append(claim)
        self.assertEqual(rs.requests(world, 40, APP)["ids"], {"comment": [3], "review": [5], "inline": [6]})
        # Once a revision answered them (its receipt lists them), they're no one's again.
        receipt = app(37, "<!-- factory-revise: 2 -->\n" + rs.ledger_line("comment:1,comment:3,review:5", T1, 5), T4,
                      on=40)
        self.assertEqual(book([claim, stop, receipt])["kept"], {})
        # A revise claim that took only some of them keeps the rest.
        partial = app(38, replies_marker(action="revise", replies={"comment": [3]}), T4, on=40)
        self.assertEqual(book([claim, stop, partial])["kept"], {40: {("comment", 1)}})

    def test_an_out_of_time_revisions_requests_are_kept_for_the_next(self):
        # CD never says a thing twice (CD, 2026-12-15): a revision that ran out of time posts its comment with its
        # ledger line kept (implement_guard.py revision_ledger: action stopped). Its requests stay consumed, are kept
        # for the next revision of the PR, which takes every one, marked kept for its context, and clears them.
        claim = app(32, replies_marker(action="revise", replies={"comment": [1, 3]}) + "\nRevising.", T2, on=7)
        line = rs.ledger_line("comment:1,comment:3", T1, 77, action="stopped").replace(
            '"done":true', '"done":true,"base":"' + "c" * 40 + '"')
        out_of_time = app(35, "<!-- factory-revise: 2 -->\n" + line
                          + "\n\n**Revision 2 of 3:** ran out of time.", T3, on=40)
        b = book([claim, out_of_time])
        self.assertLessEqual({("comment", 1), ("comment", 3)}, b["consumed"])
        self.assertEqual(b["kept"], {40: {("comment", 1), ("comment", 3)}})
        world = self.world([out_of_time])
        world._comments[7].append(claim)
        got = rs.requests(world, 40, APP)
        self.assertEqual(got["ids"], {"comment": [1, 3], "review": [5], "inline": [6]})
        self.assertEqual({(r["kind"], r["id"]): r.get("kept") for r in got["requests"]},
                         {("comment", 1): True, ("comment", 3): True, ("review", 5): None, ("inline", 6): None})
        # And the revision that kept them: where it started, whose changes this one reviews with its own, and what it
        # said of each request, without its markers.
        self.assertEqual(got["kept_from"], [{"base": "c" * 40, "answer": "**Revision 2 of 3:** ran out of time."}])
        self.assertEqual(rs.requests(world, 40, APP, only={("review", 5)})["kept_from"], [])
        # What it said of each request comes first: a cut never drops it for a resolution's diff before it.
        world._comments[40][0] = dict(out_of_time, body=out_of_time["body"] + "\n\n### Merged `main` first\n\n"
                                      + "x" * 9000 + "\n\n### What you asked for\n\n1. **rename it**: Done.")
        answer = rs.requests(world, 40, APP)["kept_from"][0]["answer"]
        self.assertTrue(answer.startswith("### What you asked for\n\n1. **rename it**: Done.\n\n**Revision 2 of 3:**"),
                        answer[:200])
        self.assertTrue(answer.endswith(" [cut]"))
        # The state counts what the next revision can take: CD's replies still there, not asked for on the issue since.
        # One deleted since never starts a revision of its own, which could never answer it.
        self.assertEqual(rs.read(world, "7", APP)["state"]["kept"], {"40": 2})
        world._comments[40] = [r for r in world._comments[40] if r["id"] != 3]
        self.assertEqual(rs.read(world, "7", APP)["state"]["kept"], {"40": 1})
        world._comments[7].append(app(39, replies_marker(**{"from": T0}, redirected={"comment": [1]}) + "\nOn #7.", T4,
                                      on=7))
        self.assertEqual(rs.read(world, "7", APP)["state"]["kept"], {})
        # The next revision's receipt answers them: kept no more.
        receipt = app(37, "<!-- factory-revise: 3 -->\n" + rs.ledger_line("comment:1,comment:3,review:5", T1, 5),
                      T4, on=40)
        self.assertEqual(book([claim, out_of_time, receipt])["kept"], {})

    def test_kept_requests_are_the_pr_they_stopped_on(self):
        # A sibling plan PR's revision never takes the code PR's kept requests.
        stop = self.stop(35, "comment:3")
        world = self.world([stop])
        world._pulls[41] = {**world._pulls[40], "number": 41, "ref": "factory/7-plan"}
        self.assertEqual(book([stop])["kept"], {40: {("comment", 3)}})
        self.assertNotIn(41, book([stop])["kept"])

    def test_a_stop_line_is_a_revisions(self):
        with self.assertRaises(ValueError):
            rs.ledger_line("comment:3", T1, 5, action="answer")

    def test_a_stage_answer_is_never_a_change_request(self):
        # A continue claimed comment 3 on the PR (the stage's answer): a later factory:revise doesn't take it as a
        # request, though an answer the handler only answered still counts.
        cont = app(33, replies_marker(action="continue", replies={"comment": [3]}) + "\nContinuing.", T3, on=40)
        self.assertEqual(rs.requests(self.world([cont]), 40, APP)["ids"], {"review": [5], "inline": [6]})
        # Nor by a revision's own claim (an old one rerun after its release, say).
        old = app(31, replies_marker(action="revise", replies={"comment": [3], "review": [5]}), T2, on=40)
        released = app(32, replies_marker(release=31), T2, on=40)
        self.assertEqual(rs.requests(self.world([old, released, cont]), 40, APP, claim=31)["ids"], {"review": [5]})

    def test_only_the_gates_ids(self):
        got = rs.requests(self.world(), 40, APP, only={("review", 5)})
        self.assertEqual([r["id"] for r in got["requests"]], [5])

    def test_the_cutoff_is_capped(self):
        got = rs.requests(self.world(), 40, APP, cap="2026-12-14T10:30:00Z")
        self.assertEqual(got["cutoff"], "2026-12-14T10:30:00Z")

    def test_an_open_pr_whose_issue_is_closed(self):
        # CD closed the issue and kept the PR: the PR is what the revision revises.
        world = self.world()
        world._issues[7]["state"] = "closed"
        self.assertEqual(rs.requests(world, 40, APP)["ids"], {"comment": [3], "review": [5], "inline": [6]})
        world._pulls[40]["state"] = "closed"
        with self.assertRaises(rs.Failed):
            rs.requests(world, 40, APP)

    def test_a_reply_the_handler_only_answered_is_still_revisable(self):
        # CD's factory:revise asks for a revision: a reply the handler answered (or refused, or asked about) counts.
        answered = app(33, replies_marker(action="answer", replies={"comment": [3]}) + "\nIt's already right.", T3,
                       on=40)
        self.assertEqual(rs.requests(self.world([answered]), 40, APP)["ids"],
                         {"comment": [3], "review": [5], "inline": [6]})
        # One a revise claim took is that revision's.
        claimed = app(34, replies_marker(action="revise", replies={"comment": [3]}) + "\nRevising.", T3, on=40)
        self.assertEqual(rs.requests(self.world([claimed]), 40, APP)["ids"], {"review": [5], "inline": [6]})


class Cli(unittest.TestCase):
    def test_usage(self):
        for argv in ([], ["read"], ["read", "x"], ["read", "7", "--sources", "pr"], ["read", "7", "--finished-run"],
                     ["read", "7", "--cap", "yesterday"], ["requests", "pr-7"], ["requests", "7", "--claim", "x"],
                     ["requests", "7", "--only", "issue:3"], ["requests", "7", "--sources", "issue"],
                     ["read", "7", "--finished-run", "x"], ["other", "7"]):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(rs.main(argv), 2, argv)


if __name__ == "__main__":
    unittest.main()
