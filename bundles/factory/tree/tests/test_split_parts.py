import json
import os
import pathlib
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import split_parts as sp  # noqa: E402

APP = {"id": sp.APP_USER_ID, "type": "Bot"}
RECORD = """# D34 Split

| Part | Name | Tier | Depends on | Spec | Scope |
|------|------|------|------------|------|-------|
| D34a | Interval table | lite | — | — | One canonical interval table. |
| D34b | Point-in-time join | full | D34a | `docs/current_work/specs/d34_big_thing_spec.md` | Make the join point-in-time. |
"""
INDEX = """| ID | Name | Status | Depends on | Spec | Plan | Result |
|----|------|--------|------------|------|------|--------|
| [D34](https://x/34) | Big thing | Draft | D34a, D34b | — | — | — |
| D34a | Interval table | Draft | — | — | — | — |
| D34b | Point-in-time join | Draft | D34a | — | — | — |
"""


class Split(unittest.TestCase):
    def test_the_property_labels_are_report_shs(self):
        # The split's state change keeps every property, factory:needs-repro included (its own copy lacked it).
        self.assertEqual(sp.PROPERTY_LABELS,
                         {"factory:advisor", "factory:follow-up", "factory:go", "factory:needs-repro", "factory:pause", "factory:stop",
                          "factory:working"})

    def test_check_split_refuses_disagreement(self):
        for record, index in [
            (RECORD, INDEX.replace("| D34a, D34b |", "| D34a |")),                       # parent misses a part
            (RECORD, INDEX.replace("| Point-in-time join | Draft | D34a |", "| Point-in-time join | Draft | — |")),
            (RECORD, INDEX.replace("| D34a | Interval table | Draft | — | — | — | — |\n", "")),
            (RECORD.replace("One canonical interval table.", "see <!-- factory-stage: implement -->"), INDEX),
            (RECORD.replace("| D34a | Interval table | lite |", "| D34c | Interval table | lite |"), INDEX),
        ]:
            with self.assertRaises(ValueError):
                sp.check_split(record, index, "D34")

    def test_a_split_fixed_on_the_default_branch_is_read_there(self):
        # The comment says to fix it there and re-run, and a re-run read the merge's own commit again.
        env = {"REPO": "o/r", "PR": "9", "DEFAULT_BRANCH": "main", "GH_TOKEN": "r", "APP_TOKEN": "w", "RUN_URL": "https://r"}
        bad = INDEX.replace("D34b", "D34x")
        pull = {"merged_at": "2026-12-20T10:00:00Z", "merge_commit_sha": "m" * 40, "base": {"ref": "main"}, "user": APP,
                "head": {"ref": "factory/7-split", "repo": {"full_name": "o/r"}}, "body": sp.SPLIT_MARKER + "\nThe split."}

        class Filing(Exception):
            """The rules held: it went on to file the parts."""

        def api_list(token, path):
            if path.endswith("/files"):
                return [{"filename": "docs/current_work/planning/d34_big_thing_split.md"}]
            if path.endswith("/comments"):
                return [{"user": APP, "body": "<!-- factory-id: D34 -->"}]
            raise Filing
        for name, at_main, filed in (("fixed", INDEX, True), ("still broken", bad, False)):
            read_at, said = [], []

            def raw(token, repo, path, ref):
                read_at.append(ref)
                return RECORD if path.endswith("_split.md") else bad if ref == "m" * 40 else at_main
            with self.subTest(name), mock.patch.dict(os.environ, env), mock.patch.object(sp, "raw", raw), \
                    mock.patch.object(sp, "api", lambda *a: pull), mock.patch.object(sp, "api_list", api_list), \
                    mock.patch.object(sp, "gh", lambda *a, data=None: said.append(data)):
                if filed:
                    self.assertRaises(Filing, sp.main)
                else:
                    self.assertEqual(sp.main(), 1)
                    self.assertIn("no parts were filed", said[-1])
                self.assertEqual(set(read_at), {"m" * 40, "main"})

    def test_reserved_id(self):
        comments = [{"user": {"id": 1}, "body": "<!-- factory-id: D99 -->"},
                    {"user": APP, "body": "<!-- factory-id: D34 -->\nReserved"},
                    {"user": APP, "body": "text <!-- factory-id: D77 -->"}]
        self.assertEqual(sp.reserved_id(comments), "D34")
        self.assertIsNone(sp.reserved_id([{"user": {"id": 1}, "body": "<!-- factory-id: D34 -->"}]))
        legacy = {"id": 41898282, "login": "github-actions[bot]", "type": "Bot"}
        self.assertEqual(sp.reserved_id([{"user": legacy, "body": "<!-- factory-id: D20 -->\nx"}]), "D20")
        self.assertIsNone(sp.reserved_id([{"user": {"id": 5, "login": "github-actions[bot]", "type": "User"},
                                           "body": "<!-- factory-id: D20 -->"}]))

    def test_existing_parts_trusts_only_the_app(self):
        marker = '<!-- factory-part-of: {"parent":34,"part":"D34a","pr":9} -->'
        issues = [{"number": 50, "user": APP, "body": "x\n" + marker},
                  {"number": 51, "user": {"id": 2}, "body": marker.replace("D34a", "D34b")},
                  {"number": 52, "user": APP, "body": marker.replace('"parent":34', '"parent":35')}]
        self.assertEqual(sp.existing_parts(issues, 34), {"D34a": 50})

    def test_marker_comment_block(self):
        parts = sp.check_split(RECORD, INDEX, "D34")
        self.assertEqual([p["part"] for p in parts], ["D34a", "D34b"])
        text = sp.marker_comment(parts[1], "https://r")
        lines = text.split("\n")
        self.assertTrue(re.match(r"\A<!-- factory-id: D34b -->", text))           # the claim's anchor
        decision = json.loads(re.search(r"<!-- factory-triage: (\{[^<>]*\}) -->", text).group(1))
        self.assertEqual(decision, {"state": "ready-to-plan", "tier": "full"})
        self.assertEqual(lines[2], "<!-- factory-spec: docs/current_work/specs/d34_big_thing_spec.md -->")
        self.assertNotIn("factory-spec", sp.marker_comment(parts[0], "https://r"))
        self.assertTrue(sp.has_markers([{"user": APP, "body": text}], "D34b"))
        self.assertFalse(sp.has_markers([{"user": {"id": 3}, "body": text}], "D34b"))

    def test_issue_body_has_provenance(self):
        parts = sp.check_split(RECORD, INDEX, "D34")
        body = sp.issue_body(parts[0], 34, 9, "docs/current_work/planning/d34_big_thing_split.md")
        self.assertEqual(sp.existing_parts([{"number": 60, "user": APP, "body": body}], 34), {"D34a": 60})
        self.assertIn("## What you need to do\n\nAdd `factory:go` to start planning.", body)
        self.assertTrue(body.startswith("## What this part covers\n\n" + parts[0]["scope"]))
        self.assertIn("It depends on nothing else.", body.split("<details>")[0])
        self.assertIn("### What happened\n\nThis is part D34a of #34, which you split when you merged PR #9.", body)
        waits = next(p for p in parts if p["depends_on"])
        self.assertIn(f"It depends on {', '.join(waits['depends_on'])}: it can be planned before that is done, but not executed.",
                      sp.issue_body(waits, 34, 9, "x.md").split("<details>")[0])
        self.assertEqual(sp.issue_title(parts[0]), "D34a: Interval table")


if __name__ == "__main__":
    unittest.main()
