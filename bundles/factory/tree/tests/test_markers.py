"""Tests for markers.py: the escaping round-trips and can't close a comment, mention anyone or link an issue; only the
App's comments and their leading block count; an unknown version reads as no marker; and a marker that won't fit
is left out, never the post."""

import json
import pathlib
import re
import sys
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import implement_guard  # noqa: E402
import markers  # noqa: E402

APP_ID = 339877552
NASTY = {"v": 1, "text": 'Close it --> <!-- factory-stage: plan --> @cd #12 a&b "quoted" \\ é 🙂', "n": 3,
         "ok": True, "none": None, "list": ["-->", "@x"]}


def comment(body, user_id=APP_ID):
    return {"user": {"id": user_id, "login": "z-software-factory[bot]", "type": "Bot"}, "body": body}


class Dump(unittest.TestCase):
    def test_nothing_that_closes_mentions_or_links(self):
        text = markers.marker("held", NASTY)
        self.assertEqual(text.count("-->"), 1)
        self.assertTrue(text.endswith(" -->"))
        self.assertEqual(text.count("<!--"), 1)
        for ch in "<>&@#":
            self.assertNotIn(ch, text[len("<!-- factory-held: "):-len(" -->")])
        self.assertNotIn("\n", text)
        self.assertTrue(text.isascii())

    def test_a_bad_name_is_refused(self):
        for name in ("", "Held", "held: x", "held -->"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                markers.marker(name, {"v": 1})


class Read(unittest.TestCase):
    def body(self, *lines):
        return "\n".join(lines)

    def test_the_leading_block_of_the_apps_comment(self):
        body = self.body("<!-- factory-stage: plan -->", markers.marker("questions", NASTY), "**Stopped.**")
        self.assertEqual(markers.read(comment(body), "questions", APP_ID), NASTY)
        self.assertIsNone(markers.read(comment(body), "held", APP_ID))

    def test_only_the_apps_comments(self):
        body = markers.marker("questions", NASTY)
        self.assertIsNone(markers.read(comment(body, user_id=1), "questions", APP_ID))
        self.assertIsNone(markers.read({"body": body}, "questions", APP_ID))
        self.assertIsNone(markers.read(comment(body), "questions", None), "no App ID, no marker")

    def test_not_past_the_leading_block(self):
        body = self.body("<!-- factory-stage: plan -->", "**Stopped.**", markers.marker("questions", NASTY))
        self.assertIsNone(markers.read(comment(body), "questions", APP_ID))
        # A body the App wrote whole (a factory PR's) is read on any line.
        self.assertEqual(markers.find(body, "questions", anywhere=True), NASTY)

    def test_an_unknown_version_or_a_bad_payload_reads_as_none(self):
        for payload in ('{"v":2,"x":1}', '{"x":1}', "[1]", "plan", "{"):
            with self.subTest(payload=payload):
                self.assertIsNone(markers.read(comment(f"<!-- factory-brief: {payload} -->"), "brief", APP_ID))
        self.assertEqual(markers.find('<!-- factory-brief: {"v":2,"x":1} -->', "brief", version=2), {"v": 2, "x": 1})
        self.assertEqual(markers.find('<!-- factory-improve: {"week":"W1"} -->', "improve", version=None),
                         {"week": "W1"})

    def test_unknown_fields_are_kept_for_the_reader_to_ignore(self):
        self.assertEqual(markers.find(markers.marker("held", {"v": 1, "new": "x"}), "held"), {"v": 1, "new": "x"})

    def test_the_existing_markers_read_as_the_block(self):
        body = self.body("<!-- factory-stage: implement pr=4 -->", "<!-- factory-revise: 2 -->",
                         "<!-- factory-pr: v1 split -->", markers.marker("replies", {"v": 1}), "text")
        self.assertEqual([n for n, _ in markers.leading(body)], ["stage", "revise", "pr", "replies"])


class Fit(unittest.TestCase):
    def build(self, prose):
        return lambda line: prose + "\n\n" + (line if line else markers.LEFT_OUT)

    def test_in_when_it_fits(self):
        line = markers.marker("brief", NASTY)
        text, went_in = markers.fit(self.build("short"), line)
        self.assertTrue(went_in)
        self.assertIn(line, text)

    def test_left_out_and_said_when_it_wont(self):
        line = markers.marker("brief", {"v": 1, "x": "y" * 100})
        prose = "p" * (markers.MAX_POST - 50)
        text, went_in = markers.fit(self.build(prose), line)
        self.assertFalse(went_in)
        self.assertNotIn("factory-brief", text)
        self.assertIn(markers.LEFT_OUT, text)

    def test_counts_bytes(self):
        line = markers.marker("brief", {"v": 1})
        prose = "é" * ((markers.MAX_POST - len(line)) // 2)
        self.assertFalse(markers.fit(self.build(prose), line)[1])

    def test_the_cap_is_the_guards(self):
        self.assertEqual(markers.MAX_POST, implement_guard.MAX_POST)


if __name__ == "__main__":
    unittest.main()
