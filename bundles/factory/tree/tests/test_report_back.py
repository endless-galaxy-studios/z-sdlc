"""A gate CD does by hand asks for values, and its approval only records CD's word: execution waits until CD has
answered (report_back.py; CD, 2026-12-22, who approved one without knowing there was work in it).
Run by CI: python -m unittest discover -s .github/factory/tests"""

import base64
import json
import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import gates  # noqa: E402
import people  # noqa: E402
import report_back as rb  # noqa: E402
import reply_act as ra  # noqa: E402
import reply_state as rs  # noqa: E402
import test_release_gates as fixtures  # noqa: E402
from test_approval_text import PLAN  # noqa: E402
from test_starts import APP_ID, APP_USER, CD, DATA, PM, Steps, jobs, step, waiting_item  # noqa: E402

PR = fixtures.PR
PLAN_PATH = fixtures.PLAN_PATH


def at(minute):
    return f"2026-12-22T10:{minute:02d}:00Z"


def asked(gate, minute, digest="d" * 64):
    req = {"gate": gate, "attempt": 1, "kind": "cd", "digest": digest}
    return {"id": minute, "created_at": at(minute), "user": APP_USER,
            "body": gates.marker(gates.REQUEST, {"request": req, "run_url": "https://run"}) + "\nThe request"}


def done(gate, minute, digest="d" * 64):
    receipt = {"pr": PR, "gate": gate, "status": "done", "digest": digest, "steps": []}
    return {"id": minute, "created_at": at(minute), "user": APP_USER,
            "body": gates.marker(gates.RESULT, {"receipt": receipt}) + "\n### Gate"}


def said(body, minute, user=CD):
    return {"id": minute, "created_at": at(minute), "body": body, "user": user}


SESSION = {"login": "sessions[bot]", "type": "Bot"}
WHO = people.People(lambda login: "admin" if login == "cd" else "read", SESSION["login"])


def missing(on_pr, on_issue=(), plan=PLAN, gate_id=None):
    g = rb.missing(list(on_pr), [*on_pr, *on_issue], plan, APP_ID, PR, WHO, gate_id)
    return g and g["id"]


class Missing(unittest.TestCase):
    def test_an_approval_with_nothing_posted_is_missing(self):
        thread = [asked("G2", 1), done("G2", 5)]
        self.assertEqual(missing(thread), "G2")
        for what, on_pr, on_issue in (("on the PR", [said("version: abc", 3)], []),
                                      ("after the approval", [said("version: abc", 9)], []),
                                      ("on the issue", [], [said("nothing to report", 9)])):
            with self.subTest(what):
                self.assertIsNone(missing(thread + on_pr, on_issue))

    def test_a_gate_whose_fields_cant_be_read_still_waits_for_an_answer_and_takes_one(self):
        # An unclosed code block hides them: the next segment failed on every retry, answered or not.
        plan = PLAN.replace("### Gate G2:", "```\n### Gate G2:")
        thread = [asked("G2", 1), done("G2", 2)]
        self.assertEqual(missing(thread, plan=plan), "G2")
        self.assertIsNone(missing(thread + [said("All as expected.", 3)], plan=plan))
        self.assertIn("This step's results, as its section in the plan asks for them",
                      rb.words("o/r", PR, plan, rb.gates.gate(plan, "G2")))

    def test_only_cds_words_since_it_was_first_asked_count(self):
        thread = [asked("G2", 10), done("G2", 15)]
        self.assertEqual(missing(thread + [said("looks good", 2)]), "G2")
        self.assertEqual(missing(thread + [said("version: abc", 12, PM)]), "G2")
        self.assertEqual(missing(thread + [said("  ", 12)]), "G2")
        # Asked again (the head moved): what CD posted for the first request still counts.
        again = [asked("G2", 1, "a" * 64), said("version: abc", 3), asked("G2", 10), done("G2", 15)]
        self.assertIsNone(missing(again))

    def test_a_sessions_comment_counts_when_it_says_its_the_results(self):
        # How sessions wrote on these threads: the first kind lifted the hold with the gate not done (#494).
        thread = [asked("G2", 1), done("G2", 15)]
        for body in ("**Gate G2 isn't done yet.** This only records what a session checked itself.\n\n- `version`: abc",
                     "Checked it, all looks fine.", "G2's checks, made by a session before approving: `version`: abc",
                     "Merged by a session, on CD's word.", "G1's results: `version`: abc", "G22's results: abc",
                     "G2 results are still pending.", "G2's results are still pending.", "Gate G2 results: abc",
                     "G2's results will follow: `version`", "The operator posts G2's results on their issue.", "> **G2's results**\n\nWhere are these?"):
            with self.subTest(body):
                self.assertEqual(missing(thread + [said(body, 9, SESSION)]), "G2")
                # CD's own words count whatever they are.
                self.assertIsNone(missing(thread + [said(body, 9)]))
        for body in ("## G2's results: the app runs it\n\n- `version`: abc", "**G2's result.** `version`: abc",
                     "1a\n\n**G2\u2019s results.** `version`: abc", "Gate G2's results: abc", "g2's results: nothing to report",
                     "**G2's results**\n\n`version`: abc", "### G2's results\r\n\r\n`version`: abc"):
            with self.subTest(body):
                self.assertIsNone(missing(thread + [said(body, 9, SESSION)]))
        # Only since the gate was asked for, and only the sessions App's.
        self.assertEqual(missing([asked("G2", 10), said("G2's results: abc", 9, SESSION), done("G2", 15)]), "G2")
        self.assertEqual(missing(thread + [said("G2's results: abc", 9, {"login": "other[bot]", "type": "Bot"})]), "G2")

    def test_only_a_gate_cd_does_by_hand_that_asks_for_something(self):
        self.assertIsNone(missing([asked("G1", 1), done("G1", 5)]))
        self.assertIsNone(missing([asked("G2", 1), done("G2", 5)], plan=PLAN.replace("`version`: what it printed.", "none")))
        self.assertIsNone(missing([]))

    def test_the_report_job_names_the_gate_its_result_isnt_posted_yet(self):
        self.assertIsNone(missing([asked("G2", 1)]))
        self.assertEqual(missing([asked("G2", 1)], gate_id="G2"), "G2")

    def test_the_words_say_what_to_post_and_what_happens(self):
        words = rb.words("o/r", PR, PLAN, gates.gate(PLAN, "G2"))
        for part in ("**Waiting for you: step 2 of 3 is approved, but what it asks for isn't posted.**",
                     "`version`: what it printed.", "Nothing to report?", "Not done yet?",
                     "**A Claude session** opens its comment with `G2's results:`"):
            self.assertIn(part, words)


class Held(Steps):
    """factory-implement.yml's start job, as GitHub runs it."""

    def start(self, on_pr, reviews=(), inline=(), waiting="", cutoff=""):
        item = waiting_item(replied=False)
        data = {**DATA, **item, f"repos/o/r/issues/{PR}/comments": on_pr,
                f"repos/o/r/pulls/{PR}/reviews": list(reviews), f"repos/o/r/pulls/{PR}/comments": list(inline),
                f"repos/o/r/contents/{PLAN_PATH}": {"content": base64.b64encode(PLAN.encode()).decode()}}
        return self.run_steps(
            data, {"ISSUE_NUMBER": "7", "CONTINUE_PR": str(PR), "PLAN": PLAN_PATH},
            (step("factory-implement.yml", "Did CD post what the last gate asks for"), {}),
            (step("factory-implement.yml", "Start or hold"),
             lambda out: {"HALTED": "", "WAITING": waiting, "CUTOFF": cutoff, "VALUES_GATE": out["gate"], "APP_TOKEN": "app",
                          "RUN_ID": "991"}))

    def test_the_next_segment_waits_and_says_so_once(self):
        results, outputs, writes = self.start([asked("G2", 1), done("G2", 5)])
        self.assertEqual([r.returncode for r in results], [0, 0], [r.stderr for r in results])
        self.assertEqual((outputs["gate"], outputs["go"]), ("G2", "false"))
        body, = [w["fields"]["body"] for w in writes]
        self.assertTrue(body.startswith('<!-- factory-owed: {"v":1,"workflow":"factory-implement.yml","item":7,"run":991,"gate":"G2"} -->\n'
                                        "**Waiting for you: step 2 of 3 is approved"), body)

    def test_cds_reply_lets_the_same_run_go(self):
        results, outputs, writes = self.start([asked("G2", 1), done("G2", 5), said("version: abc", 9)])
        self.assertEqual([r.returncode for r in results], [0, 0], [r.stderr for r in results])
        self.assertEqual((outputs["gate"], outputs["go"], writes), ("", "true", []))

    def test_values_in_a_review_count_as_the_handler_counts_them(self):
        # The handler answers a review too and starts the held run again: read only as a comment, it held once more.
        review = {"id": 9, "submitted_at": at(9), "body": "version: abc", "user": CD, "state": "COMMENTED"}
        _, outputs, writes = self.start([asked("G2", 1), done("G2", 5)], [review])
        self.assertEqual((outputs["gate"], outputs["go"], writes), ("", "true", []))

    def test_a_waiting_reply_that_doesnt_give_them_is_held_for_them_too(self):
        # Held only for the reply, the handler answered it as if it started the work: nothing said what was missing.
        # The sessions App's bot, or, in a project without one, a bot that isn't CD: neither gives them here.
        import settings
        login = (settings.load().get("sessions") or {}).get("login")
        session = {"login": login or "sessions[bot]", "type": "Bot"}
        note = said("Checked it, all looks fine.", 4, session)
        cutoff = "2026-12-22T09:59:59Z"
        _, outputs, (held,) = self.start([asked("G2", 1), note, done("G2", 5)], waiting="comment:4", cutoff=cutoff)
        self.assertEqual((outputs["gate"], outputs["go"]), ("G2", "false"))
        body = held["fields"]["body"]
        self.assertIn('"run":991,"gate":"G2"}', body.split("\n")[0])
        self.assertIn(f'"from":"{cutoff}"', body.split("\n")[1])
        self.assertIn("**Waiting for you: step 2 of 3 is approved", body)
        # With none waiting too: one posted between this read and the hold isn't history to the next.
        _, _, (held,) = self.start([asked("G2", 1), done("G2", 5)], cutoff=cutoff)
        self.assertIn(f'"from":"{cutoff}"', held["fields"]["body"].split("\n")[1])
        # One that gives them holds for the reply alone, as before.
        gives = said("G2's results: abc", 4, session if login else CD)
        _, outputs, (held,) = self.start([asked("G2", 1), gives, done("G2", 5)],
                                         waiting="comment:4", cutoff=cutoff)
        self.assertEqual((outputs["gate"], outputs["go"]), ("", "false"))
        self.assertNotIn('"gate"', held["fields"]["body"])
        self.assertEqual([s.get("if", "").count("waiting") for s in jobs("factory-implement.yml")["start"]["steps"]
                          if s.get("id") == "values"], [0])

    def test_a_line_comment_counts_from_when_its_review_was_submitted(self):
        # Drafted before the gate was asked for and submitted after: the handler counted it and the start job didn't.
        review = {"id": 9, "submitted_at": at(9), "body": "See the line.", "user": PM, "state": "COMMENTED"}
        line = {"id": 3, "pull_request_review_id": 9, "created_at": at(0), "path": "a", "line": 1, "body": "version: abc", "user": CD}
        _, outputs, writes = self.start([asked("G2", 1), done("G2", 5)], [review], [line])
        self.assertEqual((outputs["gate"], outputs["go"], writes), ("", "true", []))

    def test_a_run_that_holds_twice_can_be_started_again(self):
        # Held, settled by a claim that re-ran it, and held again: the second hold is open, or nothing could start it.
        _, _, (first,) = self.start([asked("G2", 1), done("G2", 5)])
        held = lambda i, minute: {"id": i, "created_at": at(minute), "user": APP_USER, "body": first["fields"]["body"]}  # noqa: E731
        claim = {"id": 11, "created_at": at(7), "user": APP_USER,
                 "body": '<!-- factory-replies: {"v":1,"action":"answer","replies":{"comment":[5]},"owed":{"rerun":[991]}} -->'}
        for thread, runs in (([held(10, 6)], [991]), ([held(10, 6), claim], []), ([held(10, 6), claim, held(12, 8)], [991]),
                             ([held(10, 6), held(12, 8)], [991])):
            with self.subTest(thread=[c["id"] for c in thread]):
                self.assertEqual([o["run"] for o in rs.owed(thread, rs.ledger(thread)["settled"])], runs)

    def test_the_agent_gets_everything_cd_wrote(self):
        import os
        from unittest import mock
        gh = mock.Mock()
        gh.comments.side_effect = lambda n: [{"on": n, **c} for c in {PR: [said("on the PR", 3), said("not CD", 4, PM)],
                                                                      7: [said("on the issue", 8), asked("G2", 1)]}[n]]
        gh.reviews.return_value = [{"on": PR, **said("in a review", 6)}]
        gh.inline.return_value = [{"on": PR, **said("on a line", 7)}]
        gh.people.is_cd = lambda u: u["login"] == "cd"
        with mock.patch.object(rs, "GitHub", return_value=gh), mock.patch.dict(os.environ, {"GH_REPO": "o/r"}), \
                mock.patch("builtins.print") as out:
            self.assertEqual(rb.main(["replies", "7", str(PR)]), 0)
        got = json.loads(out.call_args[0][0])
        self.assertEqual([(c["on"], c["body"]) for c in got],
                         [(PR, "on the PR"), (PR, "in a review"), (PR, "on a line"), (7, "on the issue")])

    def test_a_failed_read_fails_the_job(self):
        (r,), _, writes = self.run_steps(DATA, {"ISSUE_NUMBER": "7", "CONTINUE_PR": str(PR), "PLAN": PLAN_PATH},
                                         (step("factory-implement.yml", "Did CD post what the last gate asks for"), {}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("isn't known", r.stderr)
        self.assertEqual(writes, [])


class Reply(unittest.TestCase):
    def test_the_handler_knows_what_the_held_run_waits_for(self):
        line = '<!-- factory-owed: {"v":1,"workflow":"factory-implement.yml","item":7,"run":991,"gate":"G2"} -->\nWaiting'
        held = rs.owed([{"id": 1, "created_at": at(6), "body": line, "user": APP_USER}], set())
        self.assertEqual([(o["run"], o["gate"]) for o in held], [(991, "G2")])
        pull = {"number": PR, "kind": "impl", "draft": True, "head": "a" * 40, "labels": []}
        read = {"state": {"owed": held, "prs": [pull], "labels": [], "label": None}, "row": "code PR",
                "actions": ["answer", "unclear", "revise", "carry-on"], "target": PR}
        told = ra.effects(read)
        self.assertIn("results from production gate G2", told["answer"])
        self.assertNotIn("production gate", told["unclear"])
        # CD's "go on" starts the held segment too, never a fresh gate request.
        self.assertEqual(ra.carry_on_case(read), ("resume", PR))
        read["state"]["owed"] = [{k: v for k, v in held[0].items() if k != "gate"}]
        self.assertNotIn("production gate", ra.effects(read)["answer"])
        # A reply that doesn't give them starts nothing, and the classifier is told so.
        read["state"]["owed"] = [{**held[0], "missing": True}]
        told = ra.effects(read)
        self.assertTrue(told["answer"].startswith("posts your answer; nothing moves. The held `factory-implement.yml` goes on "
                                                  "waiting"), told["answer"])
        self.assertNotIn("then starts", told["unclear"])


if __name__ == "__main__":
    unittest.main()
