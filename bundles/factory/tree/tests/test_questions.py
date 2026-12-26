"""questions.py: a stage's questions with lettered options (z-sdlc's design for v4.0.0, Part 2). The rules the schemas
can't state; the stop comment, in words and as the factory-questions marker, within GitHub's limit; CD's picks read
back from a reply; the question the factory is waiting on; and the three writers that post it."""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))
import markers  # noqa: E402
import questions as Q  # noqa: E402

APP_ID = json.loads((FACTORY / "factory.json").read_text())["app"]["user_id"]
RUN = "https://run"
TOKEN = "ghp_" + "a" * 36


def option(label, consequence="It costs this.", recommended=False):
    return {"label": label, "consequence": consequence, "recommended": recommended}


def ask(text="Which format should the export use?", found="The export runs nightly.", why="", options=None):
    return {"found": found, "ask": text, "why": why, "options": options if options is not None else []}


FORMATS = ask(why="It decides the parser.", options=[option("CSV", "Simple; loses nesting.", True),
                                                     option("JSON lines", "Keeps nesting; bigger files.")])


def stop(*asks, status="needs-input"):
    return {"status": status, "questions": list(asks)}


def by_app(body, cid=5, at="2026-12-15T10:00:00Z", user_id=APP_ID):
    return {"id": cid, "user": {"id": user_id, "type": "Bot"}, "created_at": at, "body": body}


def reply(body, cid=20, at="2026-12-15T11:00:00Z", cd=True):
    return {"id": cid, "user": {"id": 1, "type": "User"}, "created_at": at, "body": body, "cd": cd}


class Check(unittest.TestCase):
    def refused(self, result, stage="plan"):
        with self.assertRaises(Q.Refused) as e:
            Q.check(stage, result)
        return str(e.exception)

    def test_a_stop_with_options_and_one_without(self):
        Q.check("plan", stop(FORMATS, ask("What value did you expect?")))
        Q.check("plan", {"status": "awaiting-approval", "questions": []})
        Q.check("triage", {"state": "needs-input", "questions": [FORMATS]})

    def test_only_a_needs_input_stop_asks_and_it_asks_one_to_three(self):
        self.assertIn("1 to 3", self.refused(stop()))
        self.assertIn("1 to 3", self.refused(stop(FORMATS, FORMATS, FORMATS, FORMATS)))
        self.assertIn("only a needs-input stop", self.refused(stop(FORMATS, status="escalated")))
        # Triage reads its state, not a status.
        self.assertIn("only a needs-input stop", self.refused({"state": "wait", "questions": [FORMATS]}, "triage"))
        self.assertIn("1 to 3", self.refused({"state": "needs-input", "questions": []}, "triage"))

    def test_none_or_two_to_four_options(self):
        self.assertIn("1 options", self.refused(stop(ask(options=[option("Only")]))))
        five = [option(x) for x in "ABCDE"]
        self.assertIn("5 options", self.refused(stop(ask(options=five))))
        Q.check("plan", stop(ask(options=five[:4])))

    def test_only_the_first_option_may_be_recommended(self):
        self.assertIn("1b is recommended", self.refused(stop(ask(options=[option("A"), option("B", recommended=True)]))))
        self.assertIn("1b is recommended",
                      self.refused(stop(ask(options=[option("A", recommended=True), option("B", recommended=True)]))))

    def test_an_ask_and_every_label(self):
        self.assertIn("question 1 asks nothing", self.refused(stop(ask(text="  "))))
        self.assertIn("option 2a has no label", self.refused(stop(FORMATS, ask(options=[option(" "), option("B")]))))
        # Nothing left once the writer drops invisible characters is nothing.
        self.assertIn("question 1 asks nothing", self.refused(stop(ask(text="\u200b"))))
        self.assertIn("option 1b has no label", self.refused(stop(ask(options=[option("A"), option("\u2066")]))))

    def test_a_credential_anywhere_is_refused(self):
        # Joined back together by the writer's dropping of invisible characters, too.
        hidden = "ghp_" + "a" * 10 + "\u200b" + "a" * 26
        folded = "-----BEGIN RSA\nPRIVATE KEY-----"
        for q in (ask(found=f"the key {TOKEN}"), ask(why=TOKEN), ask(options=[option("A", TOKEN), option("B")]),
                  ask(options=[option(f"use {TOKEN}"), option("B")]), ask(found=hidden), ask(text=hidden + "?"),
                  ask(why=folded)):
            with self.subTest(q=q):
                self.assertIn("credential-like", self.refused(stop(q)))

    def test_the_cli_reads_a_file_or_stdin(self):
        with tempfile.TemporaryDirectory() as tmp:
            good, bad = pathlib.Path(tmp, "good.json"), pathlib.Path(tmp, "bad.json")
            good.write_text(json.dumps(stop(FORMATS)))
            bad.write_text(json.dumps(stop(ask(options=[option("Only")]))))
            run = lambda *a, stdin=None: subprocess.run([sys.executable, "-I", str(FACTORY / "questions.py"), *a],
                                                        input=stdin, capture_output=True, text=True)
            self.assertEqual(run("check", "plan", str(good)).returncode, 0)
            r = run("check", "implement", "-", stdin=bad.read_text())
            self.assertEqual(r.returncode, 1)
            self.assertIn("::error::questions.py check: question 1 has 1 options", r.stdout)
            self.assertEqual(run("check", "reply", str(good)).returncode, 2)


class Render(unittest.TestCase):
    HEAD = ["<!-- factory-stage: plan -->"]

    def render(self, *asks, stage="plan", lead="**Planning stopped for your input.** Why.", head=None, notes=""):
        result = {"state": "needs-input", "questions": list(asks)} if stage == "triage" else stop(*asks)
        return Q.render(stage, result, lead, self.HEAD if head is None else head, notes, RUN)

    def test_the_comment(self):
        body = self.render(FORMATS, ask("What value did you expect?", found="", options=[]), notes="Some notes.")
        lines = body.split("\n")
        self.assertEqual(lines[0], "<!-- factory-stage: plan -->")
        self.assertTrue(lines[1].startswith("<!-- factory-questions: "))
        self.assertEqual(body[body.index("**Planning"):], (
            "**Planning stopped for your input.** Why.\n\n"
            "### Questions\n\n"
            "**1. Which format should the export use\\?**\n"
            "The export runs nightly\\. It decides the parser\\.\n\n"
            "- **1a. CSV** (recommended): Simple\\; loses nesting\\.\n"
            "- **1b. JSON lines**: Keeps nesting\\; bigger files\\.\n\n"
            "**2. What value did you expect\\?**\n\n"
            "_Reply on this issue with an option's code, like `1a`, and add anything you want, or just write your "
            "answer. Your reply continues planning._\n\n"
            "<details><summary>Discovery notes</summary>\n\nSome notes.\n\n</details>\n\n"
            f"<sub>factory plan · [run]({RUN})</sub>\n"))

    def test_the_marker_holds_the_same_questions(self):
        body = self.render(FORMATS, ask("Ship it?", found="- one\n- two"))
        self.assertEqual(markers.read(by_app(body), "questions", APP_ID), {"v": 1, "stage": "plan", "questions": [
            {"id": "q1", "found": "The export runs nightly.", "ask": "Which format should the export use?",
             "why": "It decides the parser.", "options": [
                 {"code": "1a", "label": "CSV", "consequence": "Simple; loses nesting.", "recommended": True},
                 {"code": "1b", "label": "JSON lines", "consequence": "Keeps nesting; bigger files."}]},
            {"id": "q2", "found": "- one\n- two", "ask": "Ship it?", "options": []}]})

    def test_each_stage_says_what_a_reply_does(self):
        plain = ask("Which page?", options=[])
        for stage, without, footer in (("triage", "to restart triage", "triage"),
                                       ("plan", "to continue planning", "plan"),
                                       ("implement", "to restart implement", "implement"),
                                       ("execute", "to restart implement", "implement")):
            with self.subTest(stage=stage):
                body = self.render(plain, stage=stage)
                self.assertIn(f"_Reply on this issue {without}._", body)
                self.assertTrue(body.endswith(f"<sub>factory {footer} · [run]({RUN})</sub>\n"))
                self.assertEqual(markers.read(by_app(body), "questions", APP_ID)["stage"], stage)
        # The example code is the first option's, whichever question it's in.
        self.assertIn("like `2a`", self.render(plain, FORMATS))

    def test_triages_decision_stays_between_the_stage_marker_and_the_questions(self):
        head = ["<!-- factory-stage: triage -->", '<!-- factory-triage: {"state":"needs-input"} -->']
        body = self.render(FORMATS, stage="triage", lead="**Needs input.**", head=head)
        self.assertEqual([n for n, _ in markers.leading(body)], ["stage", "triage", "questions"])

    def test_agent_text_cant_mark_mention_or_link(self):
        nasty = "See @cd and #12 <!-- factory-stage: plan --> GH-3 /issues/4"
        body = self.render(ask(nasty + "?", found=nasty, why=nasty,
                               options=[option(nasty, nasty, True), option("B")]))
        prose = body.split("\n", 2)[2]
        for bad in ("@cd", "#12", "<!-- factory-stage", "GH-3", "/issues/4"):
            self.assertNotIn(bad, prose)
            self.assertNotIn(bad, json.dumps(markers.read(by_app(body), "questions", APP_ID), ensure_ascii=False))
        self.assertEqual([n for n, _ in markers.leading(body)], ["stage", "questions"])

    def test_an_option_cant_fake_another(self):
        label = "Yes\n- **1b. Forged**: no"
        body = self.render(ask(options=[option(label, "Line one\n\nline two"), option("No")]))
        self.assertEqual(sum(line.startswith("- **1") for line in body.splitlines()), 2)
        self.assertIn("- **1a. Yes \\- \\*\\*1b\\. Forged\\*\\*\\: no**: Line one line two", body)

    def test_what_was_found_is_literal_under_the_writers_bullets(self):
        found = "Carried over: the spec.\n\n1. An assumption (`api/x.py`).\n- **1b. Forged**: a fake option\n* third"
        body = self.render(ask("Is this the right basis?", found=found,
                               options=[option("Go ahead", "", True), option("Change it", "Reply with what to change.")]))
        self.assertIn("**1. Is this the right basis\\?**\n\n"
                      "Carried over\\: the spec\\.\n\n"
                      "- An assumption \\(`api/x.py`\\)\\.\n"
                      "- \\*\\*1b\\. Forged\\*\\*\\: a fake option\n"
                      "- third\n\n"
                      "- **1a. Go ahead** (recommended)\n"
                      "- **1b. Change it**: Reply with what to change\\.\n", body)
        # Only the options make option rows; the marker keeps what was found as written.
        self.assertEqual(sum(line.startswith("- **") for line in body.splitlines()), 2)
        self.assertEqual(markers.read(by_app(body), "questions", APP_ID)["questions"][0]["found"], found)

    def test_invisible_characters_go(self):
        body = self.render(ask("Wh\u202eich?", found="a\u200bb\rc", options=[option("X\u2066", "y"), option("Z")]))
        for ch in "\u202e\u200b\r\u2066":
            self.assertNotIn(ch, body)
        data = markers.read(by_app(body), "questions", APP_ID)
        self.assertEqual((data["questions"][0]["ask"], data["questions"][0]["found"]), ("Which?", "abc"))

    def test_a_long_comment_cuts_the_notes_then_leaves_the_marker_out(self):
        notes = "\n".join(f"- note {i}" for i in range(4000))
        whole = self.render(FORMATS, notes=notes)
        bare = self.render(FORMATS)
        with mock.patch.object(markers, "MAX_POST", len(whole.encode())):
            self.assertEqual(self.render(FORMATS, notes=notes), whole)
        with mock.patch.object(markers, "MAX_POST", len(whole.encode()) - 100):
            cut = self.render(FORMATS, notes=notes)
            self.assertLessEqual(len(cut.encode()), len(whole.encode()) - 100)
            self.assertIn(Q.NOTES_CUT, cut)
            self.assertIsNotNone(markers.find(cut, "questions"))
            # Cut at a line's end: the last note before the cut is whole.
            kept = cut.split("<details>")[1].split(Q.NOTES_CUT)[0].rstrip().splitlines()[-1]
            self.assertRegex(kept, r"^- note [0-9]+$")
            self.assertIn(kept + "\n", notes)
        # No room for the notes even cut, with the marker: the marker goes, and the comment says so.
        with mock.patch.object(markers, "MAX_POST", len(bare.encode()) - 1):
            left = self.render(FORMATS)
            self.assertIsNone(markers.find(left, "questions"))
            self.assertIn(markers.LEFT_OUT, left)
            self.assertEqual(markers.leading(left)[0][0], "stage")
        with mock.patch.object(markers, "MAX_POST", 100), self.assertRaises(Q.Refused):
            self.render(FORMATS)

    def test_without_a_run_url_the_writer_adds_the_footer(self):
        # Plan and implement add the knowledge record and the footer themselves: the comment leaves the footer's room.
        import knowledge_record
        notes = "\n".join(f"- note {i}" for i in range(4000))
        body = Q.render("plan", stop(FORMATS), "**Stopped.**", self.HEAD, "", None)
        self.assertNotIn("<sub>factory", body)
        self.assertTrue(body.endswith("Your reply continues planning._\n"), body[-200:])
        cut = Q.render("plan", stop(FORMATS), "**Stopped.**", self.HEAD, notes, None)
        with mock.patch.object(markers, "MAX_POST", len(cut.encode()) + knowledge_record.FOOTER_ROOM):
            self.assertEqual(Q.render("plan", stop(FORMATS), "**Stopped.**", self.HEAD, notes, None), cut)
        with mock.patch.object(markers, "MAX_POST", len(cut.encode()) + knowledge_record.FOOTER_ROOM - 1):
            self.assertIn(Q.NOTES_CUT, Q.render("plan", stop(FORMATS), "**Stopped.**", self.HEAD, notes, None))

    def test_only_a_stop_that_asks_renders(self):
        with self.assertRaises(Q.Refused):
            Q.render("plan", {"status": "failed", "questions": []}, "x", [], "", RUN)
        with self.assertRaises(Q.Refused):
            Q.render("plan", stop(ask(options=[option("Only")])), "x", [], "", RUN)

    def test_the_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            (d / "r.json").write_text(json.dumps(stop(FORMATS)))
            (d / "lead.md").write_text("**Implement stopped for your input.** Why.\n")
            (d / "head.txt").write_text("<!-- factory-stage: implement pr=45 -->\n")
            r = subprocess.run([sys.executable, "-I", str(FACTORY / "questions.py"), "render", "implement",
                                str(d / "r.json"), str(d / "lead.md"), str(d / "out.md"), "--head", str(d / "head.txt"),
                                "--run-url", RUN], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(Q.render("implement", stop(FORMATS), "**Implement stopped for your input.** Why.\n",
                                      ["<!-- factory-stage: implement pr=45 -->"], "", RUN), (d / "out.md").read_text())
            r = subprocess.run([sys.executable, "-I", str(FACTORY / "questions.py"), "render", "implement",
                                str(d / "r.json"), str(d / "lead.md"), str(d / "out.md"), "--bogus", "x"],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)


class Picks(unittest.TestCase):
    ASKS = Q.payload("plan", [FORMATS, ask("Ship it?", options=[option("Now"), option("Later")])])["questions"]
    ONE = Q.payload("plan", [FORMATS])["questions"]

    def picks(self, body, asks=None):
        got, before = Q.picks(body, self.ASKS if asks is None else asks)
        return [(p["option"], p["text"]) for p in got], before

    def test_a_code_picks_its_option(self):
        self.assertEqual(self.picks("1a"), ([("1a", "")], ""))
        self.assertEqual(self.picks("  2B."), ([("2b", "")], ""))
        self.assertEqual(self.picks("1b: and quote fields"), ([("1b", "and quote fields")], ""))
        got, _ = Q.picks("1b", self.ASKS)
        self.assertEqual(got, [{"question": "q1", "option": "1b", "label": "JSON lines", "text": ""}])

    def test_several_codes_and_lines(self):
        self.assertEqual(self.picks("1a, 2b"), ([("1a", ""), ("2b", "")], ""))
        self.assertEqual(self.picks("1a 2a because it's late"), ([("1a", ""), ("2a", "because it's late")], ""))
        self.assertEqual(self.picks("1b\nkeep headers\n\n2a\nship"), ([("1b", "keep headers"), ("2a", "ship")], ""))

    def test_the_label_the_app_repeats_isnt_cds_words(self):
        self.assertEqual(self.picks("1a. CSV"), ([("1a", "")], ""))
        self.assertEqual(self.picks("1b. JSON lines: but gzip it"), ([("1b", "but gzip it")], ""))
        self.assertEqual(self.picks("1a CSVs are fine"), ([("1a", "CSVs are fine")], ""))
        self.assertEqual(self.picks("1a CSV-ish support too"), ([("1a", "CSV-ish support too")], ""))

    def test_cds_punctuation_stays(self):
        self.assertEqual(self.picks("1a: -5"), ([("1a", "-5")], ""))
        self.assertEqual(self.picks("1b: --dry-run only"), ([("1b", "--dry-run only")], ""))
        self.assertEqual(self.picks("1a - but keep it"), ([("1a", "- but keep it")], ""))
        self.assertEqual(self.picks("1a. CSV: (quoted)"), ([("1a", "(quoted)")], ""))
        self.assertEqual(self.picks("1a .env must stay"), ([("1a", ".env must stay")], ""))

    def test_only_the_apps_own_echo_of_a_label_is_dropped(self):
        asks = Q.payload("plan", [ask(options=[option("No"), option("Yes")])])["questions"]
        self.assertEqual(self.picks("1a: no new dependencies", asks), ([("1a", "no new dependencies")], ""))
        self.assertEqual(self.picks("1a no new dependencies", asks), ([("1a", "no new dependencies")], ""))
        self.assertEqual(self.picks("1a. No: but say why", asks), ([("1a", "but say why")], ""))
        self.assertEqual(self.picks("1a. Nothing else", asks), ([("1a", "Nothing else")], ""))
        self.assertEqual(self.picks("1a. No new dependencies", asks), ([("1a", "No new dependencies")], ""))
        self.assertEqual(self.picks("1a. No  ", asks), ([("1a", "")], ""))

    def test_a_fenced_example_never_picks(self):
        self.assertEqual(self.picks("1a\n```\n1b\n```"), ([("1a", "```\n1b\n```")], ""))
        self.assertEqual(self.picks("~~~\n2a\n~~~\n1b"), ([("1b", "")], "~~~\n2a\n~~~"))

    def test_a_bare_letter_only_with_one_question(self):
        self.assertEqual(self.picks("b", self.ONE), ([("1b", "")], ""))
        self.assertEqual(self.picks("A) since it's simple", self.ONE), ([("1a", "since it's simple")], ""))
        self.assertEqual(self.picks("b.", self.ONE), ([("1b", "")], ""))
        self.assertEqual(self.picks("b"), ([], "b"))
        # A word that starts with a letter isn't a pick.
        self.assertEqual(self.picks("A better approach would be a cache.", self.ONE),
                         ([], "A better approach would be a cache."))
        self.assertEqual(self.picks("c", self.ONE), ([], "c"))
        # A dotted name isn't a pick.
        self.assertEqual(self.picks("b.csv is the affected file", self.ONE), ([], "b.csv is the affected file"))
        self.assertEqual(self.picks("1a.csv too"), ([], "1a.csv too"))

    def test_what_isnt_a_pick(self):
        for body in ("> 1a", "I like 1a", "1c", "3a", "1ab", "1a2b", "", "go ahead"):
            with self.subTest(body=body):
                self.assertEqual(self.picks(body)[0], [])

    def test_words_before_the_first_pick(self):
        self.assertEqual(self.picks("Thanks.\n1a"), ([("1a", "")], "Thanks."))

    def test_a_question_with_no_options_takes_no_code(self):
        asks = Q.payload("plan", [ask(options=[])])["questions"]
        self.assertEqual(self.picks("1a", asks), ([], "1a"))
        self.assertEqual(self.picks("a", asks), ([], "a"))


class Asked(unittest.TestCase):
    def question(self, asks=(FORMATS,), stage_line="<!-- factory-stage: plan -->", **kw):
        return by_app(Q.render("plan", stop(*asks), "**Stopped.**", [stage_line], "", RUN), **kw)

    def test_the_newest_stage_comment_with_its_questions(self):
        older = self.question(cid=1, at="2026-12-15T09:00:00Z")
        newer = self.question(asks=(ask("Ship it?", options=[option("Now"), option("Later")]),), cid=2)
        got = Q.asked([newer, older, by_app("a plain comment", cid=3, at="2026-12-15T12:00:00Z")], APP_ID)
        self.assertEqual((got["comment"], got["created_at"], got["stage"]), (2, "2026-12-15T10:00:00Z", "plan"))
        self.assertEqual(got["questions"][0]["ask"], "Ship it?")

    def test_a_stop_without_questions_is_waited_on_with_none(self):
        # Rescope after a question: the older question's options no longer pick anything.
        old = self.question(cid=1, at="2026-12-15T09:00:00Z")
        rescope = by_app("<!-- factory-stage: triage from=plan -->\n**This needs a different tier.**", cid=2)
        self.assertIsNone(Q.asked([old, rescope], APP_ID))

    def test_a_question_from_before_options(self):
        legacy = by_app("<!-- factory-stage: plan -->\n**Planning stopped for your input.**\n\n### Questions\n\n1. A?")
        self.assertIsNone(Q.asked([legacy], APP_ID))

    def test_only_the_apps_and_only_a_marker_it_can_read(self):
        self.assertIsNone(Q.asked([self.question(user_id=APP_ID + 1)], APP_ID))
        line = markers.marker("questions", {"v": 2, "questions": []})
        self.assertIsNone(Q.asked([by_app(f"<!-- factory-stage: plan -->\n{line}")], APP_ID))
        for broken in ({"v": 1, "questions": "x"}, {"v": 1, "questions": [{"id": "q1"}]},
                       {"v": 1, "questions": [{"id": "q1", "options": [{"code": "1a"}]}]}, {"v": 1, "questions": []}):
            with self.subTest(broken=broken):
                line = markers.marker("questions", broken)
                self.assertIsNone(Q.asked([by_app(f"<!-- factory-stage: plan -->\n{line}")], APP_ID))
        # A marker below the leading block is anyone's text.
        line = markers.marker("questions", markers.read(self.question(), "questions", APP_ID))
        self.assertIsNone(Q.asked([by_app(f"<!-- factory-stage: plan -->\n**Stopped.**\n{line}")], APP_ID))

    def test_cds_picks_since_the_question(self):
        q = self.question()
        comments = [q, reply("1b", cid=10, at="2026-12-15T09:30:00Z"), reply("1a. CSV: with headers", cid=11),
                    reply("1b", cid=12, cd=False), reply("Why not JSON?", cid=13)]
        got = Q.context(comments, APP_ID)
        self.assertEqual(got["questions"]["comment"], 5)
        self.assertEqual(got["answers"], [{"reply": 11, "question": "q1", "option": "1a", "label": "CSV",
                                           "text": "with headers"}])
        self.assertEqual(Q.context([reply("1a")], APP_ID), {"questions": None, "answers": []})

    def test_a_restart_for_the_handlers_claim_reads_its_picks_alone(self):
        # CD asked back on the issue ("1b? what would that cost"), which the handler answered, then said "1a, go ahead"
        # on the PR, which continue claimed: only the claimed reply picks, wherever it was, and the context carries it.
        q = self.question()
        asked_back = reply("1b? what would that cost", cid=10)
        claimed = [{"kind": "comment", "id": 31, "on": 40, "created_at": "2026-12-15T12:00:00Z",
                    "body": "1a, go ahead", "author": "cd"}]
        got = Q.context([q, asked_back], APP_ID, claimed)
        self.assertEqual(got["answers"], [{"reply": 31, "question": "q1", "option": "1a", "label": "CSV",
                                           "text": "go ahead"}])
        self.assertEqual(got["claimed"], claimed)
        # Without a claim (a first run, a label, a manual dispatch): every pick of CD's since the question, as before.
        self.assertEqual([a["option"] for a in Q.context([q, asked_back], APP_ID)["answers"]], ["1b"])
        self.assertNotIn("claimed", Q.context([q, asked_back], APP_ID))
        # A claimed reply from before the question answers an earlier stop, never this one.
        older = [{**claimed[0], "created_at": "2026-12-15T09:00:00Z"}]
        self.assertEqual(Q.context([q], APP_ID, older)["answers"], [])
        # A go-on for a stage that had answered the question already (factory-release's "try again"): the picks are the
        # accepted answer's (1a, on the PR), never the reply asked back on the issue, and the go-on is claimed.
        accepted = [{**claimed[0], "id": 30, "body": "1a"}]
        go_on = [{**claimed[0], "id": 33, "on": 7, "body": "try again"}]
        got = Q.context([q, asked_back], APP_ID, {"claimed": go_on, "accepted": accepted, "earlier": accepted,
                                                  "earlier_unread": ["comment:29"]})
        self.assertEqual([a["option"] for a in got["answers"]], ["1a"])
        self.assertEqual((got["claimed"], got["earlier"], got["earlier_unread"]), (go_on, accepted, ["comment:29"]))
        # No continue answered the question (accepted None): CD's picks since, as before.
        got = Q.context([q, asked_back], APP_ID, {"accepted": None, "earlier": [], "earlier_unread": []})
        self.assertEqual(([a["option"] for a in got["answers"]], list(got)), (["1b"], ["questions", "answers"]))

    def test_a_review_in_the_questions_own_second_isnt_after_it(self):
        # A review's or inline comment's ID is another sequence than the question comment's: no tie-break by ID, so one
        # in the question's own second can't be told to come after it, and its code never picks.
        q = self.question(cid=50)
        review = {"kind": "review", "id": 3, "created_at": q["created_at"], "body": "1a", "cd": True}
        self.assertEqual(Q.answers(Q.asked([q], APP_ID), [review]), [])
        later = {**review, "created_at": "2026-12-15T10:00:01Z"}
        self.assertEqual([a["reply"] for a in Q.answers(Q.asked([q], APP_ID), [later])], [3])

    def test_a_reply_in_the_questions_own_second(self):
        # GitHub's times are to the second: the comment ID says which came first.
        q = self.question(cid=50)
        same = [reply("1a", cid=49, at=q["created_at"]), reply("1b", cid=51, at=q["created_at"])]
        self.assertEqual([a["reply"] for a in Q.context([q, *same], APP_ID)["answers"]], [51])

    def test_the_cli(self):
        comments = [self.question(), reply("1a")]
        r = subprocess.run([sys.executable, "-I", str(FACTORY / "questions.py"), "context"],
                           input=json.dumps(comments), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout)["answers"][0]["option"], "1a")
        r = subprocess.run([sys.executable, "-I", str(FACTORY / "questions.py"), "context"], input="{}",
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        # --claimed: the claim's replies from a file (reply_state.py claimed's output).
        claimed = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory())) / "claimed.json"
        claimed.write_text(json.dumps({"claimed": [{"kind": "comment", "id": 31, "on": 40,
                                                    "created_at": "2026-12-15T12:00:00Z", "body": "1b", "author": "cd"}],
                                       "accepted": [{"kind": "comment", "id": 31, "on": 40,
                                                     "created_at": "2026-12-15T12:00:00Z", "body": "1b", "author": "cd"}],
                                       "earlier": [], "earlier_unread": []}))
        r = subprocess.run([sys.executable, "-I", str(FACTORY / "questions.py"), "context", "--claimed", str(claimed)],
                           input=json.dumps(comments), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([a["option"] for a in json.loads(r.stdout)["answers"]], ["1b"])
        claimed.write_text("{}")
        r = subprocess.run([sys.executable, "-I", str(FACTORY / "questions.py"), "context", "--claimed", str(claimed)],
                           input=json.dumps(comments), capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)


class IssueContextKeys(unittest.TestCase):
    def test_each_stage_context_keeps_what_the_handoff_adds(self):
        # What context() carries beyond the question and its picks reaches every stage's issue-context.json: the
        # implement and plan stages' (agent_job.sh issue-context) and triage's own. A key one of them drops is a reply
        # the stage never hears of (accepted_unread once: an accepted answer whose PR closed).
        source = (FACTORY / "questions.py").read_text()
        kept = source[source.index('for k in ("claimed"'):].split(")", 1)[0]
        keys = [k.strip().strip('"') for k in kept.split("(", 1)[1].split(",")]
        self.assertIn("accepted_unread", keys)
        for path in (FACTORY / "agent_job.sh", FACTORY / "templates" / "factory-triage.yml"):
            text = path.read_text()
            for key in keys:
                with self.subTest(path=path.name, key=key):
                    self.assertIn(f'.key == "{key}"', text)


class RoundTrip(unittest.TestCase):
    def test_a_result_to_cds_pick(self):
        result = stop(FORMATS)
        Q.check("plan", result)
        body = Q.render("plan", result, "**Planning stopped for your input.** Why.",
                        ["<!-- factory-stage: plan -->"], "", RUN)
        question = Q.asked([by_app(body)], APP_ID)
        self.assertEqual([o["code"] for o in question["questions"][0]["options"]], ["1a", "1b"])
        got = Q.answers(question, [reply("1b")])
        self.assertEqual(got, [{"reply": 20, "question": "q1", "option": "1b", "label": "JSON lines", "text": ""}])


class Schemas(unittest.TestCase):
    """The three schemas ask the same shape, each with its own cap on what was found."""

    def test_the_shape(self):
        for name, found in (("triage", 300), ("plan", 2400), ("implement", 800)):
            with self.subTest(name=name):
                schema = json.loads((FACTORY / f"{name}.schema.json").read_text())["properties"]["questions"]
                self.assertEqual(schema["maxItems"], Q.MAX_QUESTIONS)
                item = schema["items"]
                self.assertEqual(item["required"], ["found", "ask", "why", "options"])
                caps = {k: v.get("maxLength") for k, v in item["properties"].items()}
                self.assertEqual(caps, {"found": found, "ask": 200, "why": 200, "options": None})
                options = item["properties"]["options"]
                self.assertEqual(options["maxItems"], Q.MAX_OPTIONS)
                self.assertEqual({k: (v["type"], v.get("maxLength")) for k, v in options["items"]["properties"].items()},
                                 {"label": ("string", 60), "consequence": ("string", 200),
                                  "recommended": ("boolean", None)})


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class Writers(unittest.TestCase):
    """Each writer's needs-input comment, run as Actions runs the step, with a stand-in gh."""

    def post(self, workflow, step, result, checked=None, **env):
        import yaml
        from test_starts import GH
        steps = [s for j in yaml.safe_load((FACTORY.parent / "workflows" / workflow).read_text())["jobs"].values()
                 for s in j["steps"] if s.get("name") == step]
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            shutil.copytree(FACTORY, root / ".github" / "factory", ignore=shutil.ignore_patterns("tests", "__pycache__"))
            (root / "bin").mkdir()
            (root / "bin" / "gh").write_text(GH)
            (root / "bin" / "gh").chmod(0o755)
            issue = {"user": {"id": 1}, "body": "", "labels": [], "state": "OPEN"}
            (root / "fixture.json").write_text(json.dumps({"issue": issue, "repos/o/r/issues/7": issue}))
            (root / "gh.log").write_text("")
            (root / "temp").mkdir()
            if checked:
                (root / "temp" / "result.json").write_text(checked)
            full = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "GH_TOKEN": "t", "GH_REPO": "o/r",
                    "FAKE_GH_FIXTURE": str(root / "fixture.json"), "FAKE_GH_LOG": str(root / "gh.log"),
                    "GITHUB_OUTPUT": str(root / "out"), "GITHUB_STEP_SUMMARY": str(root / "summary"),
                    "RUNNER_TEMP": str(root / "temp"),
                    "ISSUE_NUMBER": "7", "RUN_URL": RUN, "RESULT": json.dumps(result), **env}
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", steps[0]["run"]], env=full,
                               cwd=root, capture_output=True, text=True)
            body = (root / "comment.md").read_text() if (root / "comment.md").exists() else ""
            posted = [json.loads(line) for line in (root / "gh.log").read_text().splitlines()]
            return r, body, posted

    def test_triage(self):
        result = {"state": "needs-input", "tier": None, "advisor": "none", "needs_repro": False,
                  "comment": "**Needs input.** Which page? See #12.", "advisor_reason": "", "questions": [FORMATS],
                  "estimate": {"validity": "low", "correctness": "medium", "effort": "light"}}
        r, body, posted = self.post("factory-triage.yml", "Apply label and comment", result)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([n for n, _ in markers.leading(body)], ["stage", "triage", "questions"])
        self.assertEqual(markers.find(body, "triage", version=None)["state"], "needs-input")
        # Triage's comment names related issues on purpose: only unmarked.
        self.assertIn("**Needs input.** Which page? See #12.\n\n### Questions\n", body)
        self.assertIn("- **1a. CSV** (recommended)", body)
        self.assertIn("Your reply restarts triage._", body)
        self.assertTrue(any(p.get("call", [])[:2] == ["issue", "comment"] for p in posted), posted)

    def test_triage_refuses_a_question_with_one_option(self):
        from test_starts import step
        result = {"state": "needs-input", "tier": None, "advisor": "none", "needs_repro": False, "comment": "x",
                  "advisor_reason": "", "questions": [ask(options=[option("Only")])],
                  "estimate": {"validity": "low", "correctness": "medium", "effort": "light"}}
        r, _, _ = self.post("factory-triage.yml", "Validate the result", result)
        self.assertEqual(r.returncode, 1)
        self.assertIn("question 1 has 1 options", r.stdout)
        self.assertIn("questions.py check triage", step("factory-triage.yml", "Validate the result")["run"])

    def test_the_comment_names_the_commits_as_published(self):
        # The check step's result.json, renamed when the commits moved (moved_commits.py), is what the comment is made from.
        result = {"status": "needs-input", "reason": "The script is at f44ca35c.", "notes": "", "questions": [FORMATS],
                  "document": "", "title": "", "findings": [], "deferred": [], "outbound": []}
        moved = json.dumps({**result, "reason": "The script is at f62ddb86."})
        for there, said in ((None, "f44ca35c"), (moved, "f62ddb86")):
            r, body, _ = self.post("factory-plan.yml", "Comment and label", result, checked=there, STAGE="plan", PR_URL="", PARTS="")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn(f"The script is at {said}.", body)

    def test_plan(self):
        result = {"status": "needs-input", "reason": "A choice for @cd.", "notes": "What was found.",
                  "questions": [FORMATS], "document": "", "title": "", "findings": [], "deferred": [], "outbound": []}
        r, body, _ = self.post("factory-plan.yml", "Comment and label", result, STAGE="plan", PR_URL="", PARTS="")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([n for n, _ in markers.leading(body)], ["stage", "questions"])
        self.assertIn("**Planning stopped for your input.** A choice for @\u200bcd.\n\n### Questions\n", body)
        self.assertIn("<details><summary>Discovery notes</summary>\n\nWhat was found.\n\n</details>", body)
        self.assertIn("Your reply continues planning._", body)

    def test_a_plan_question_loses_no_edit_its_session_keeps(self):
        # Planning's uncommitted work is kept with its session, and CD's answer goes on from it: "Lost" would be untrue.
        result = {"status": "needs-input", "reason": "A choice.", "notes": "", "questions": [FORMATS],
                  "document": "", "title": "", "findings": [], "deferred": [], "outbound": []}
        left = json.dumps({"n": 1, "paths": ["docs/new.md"], "kept": 1, "edits": ["docs/_index.md"]})
        for kept, said in (("yes", False), ("", True)):
            with self.subTest(kept=kept):
                r, body, _ = self.post("factory-plan.yml", "Comment and label", result, STAGE="plan", PR_URL="", PARTS="",
                                       LEFTOVERS=left, LEFTOVERS_UPLOAD="success", WORK_KEPT=kept)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual("**Lost:** the agent had changed `docs/_index.md`" in body, said, body)
                self.assertEqual("**Not published:**" in body, said, body)
        # Kept only once the session's upload went through.
        import yaml
        plan = yaml.safe_load((FACTORY.parent / "workflows" / "factory-plan.yml").read_text())["jobs"]["plan"]
        self.assertEqual(plan["outputs"]["work-kept"],
                         "${{ steps.session-upload.outcome == 'success' && steps.package.outputs.work-kept || '' }}")
        upload = next(s for s in plan["steps"] if s.get("id") == "session-upload")
        self.assertIn("factory-session-", upload["with"]["name"])

    def test_a_plan_with_nothing_to_publish_reports_from_the_default_branch(self):
        # A restarted session's base can predate questions.py, while its schema is the default branch's.
        import yaml
        writer = yaml.safe_load((FACTORY.parent / "workflows" / "factory-plan.yml").read_text())["jobs"]["writer"]
        self.assertEqual(writer["steps"][0]["with"]["ref"], "${{ needs.plan.outputs.bundle == 'yes' && "
                         "needs.plan.outputs.base || github.event.repository.default_branch }}")

    def test_plan_and_implement_check_before_anything_is_published(self):
        from test_starts import step
        self.assertIn('"$CHECKS/questions.py" check plan -', step("factory-plan.yml", "Package the plan")["run"])
        self.assertIn('"$CHECKS/questions.py" check implement -',
                      step("factory-implement.yml", "Package the commits")["run"])


if __name__ == "__main__":
    unittest.main()
