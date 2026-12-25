"""Tests for follow_ups.py: parsing the guard's checklist back out of a PR body, deciding what to file,
and trusting only the App's provenance marker."""

import pathlib
import subprocess
import sys
import tempfile
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import follow_ups as fu  # noqa: E402
import implement_guard as guard  # noqa: E402
import test_implement_guard as tig  # noqa: E402


def rendered(follow_ups, stage="execute"):
    r = tig.Result().ok(follow_ups=follow_ups)
    return guard.pr_body(r, "30", "https://r", ["a"], stage, lambda p: True)


def item(i, **kw):
    f = {"title": f"Follow-up {i}", "summary": "Do the thing.", "why_not_now": "Out of scope."}
    f.update(kw)
    return f


class Parse(unittest.TestCase):
    def test_round_trip_from_the_guard(self):
        body = rendered([item(1, title="Render `{param: msg}` errors (web)"), item(2)])
        self.assertTrue(body.startswith(fu.EXECUTE_MARKER))
        items = fu.parse(body)
        self.assertEqual([i["id"] for i in items], ["F1", "F2"])
        self.assertTrue(all(i["checked"] for i in items))
        self.assertEqual(items[0]["title"], "Render `{param: msg}` errors (web)")
        self.assertEqual((items[1]["text"], items[1]["why"]), ("Do the thing\\.", "Out of scope\\."))
        # Each has a divider before it and a small heading of its own, its box under it (CD, 2026-12-23). The divider has a
        # blank line on each side, or GitHub would make the paragraph above it a heading, and no item's text takes it in.
        self.assertIn(fu.OPEN + "\n\n---\n\n### F1: ", body)
        self.assertEqual(body.count("\n\n---\n\n"), 2)
        self.assertNotIn("---", "".join(i["text"] + i["why"] for i in items))
        self.assertIn("\n\n---\n\n### F2: Follow\\-up 2\n\n- [x] File this as an issue\n\nDo the thing\\.\n\n**Why not now:** Out of scope\\.\n\n"
                      + fu.CLOSE, body)

    def test_unchecked_and_edited_items(self):
        body = rendered([item(i) for i in range(1, 6)]).replace("\n", "\r\n")  # as GitHub saves an edit made on its page
        parts = body.split("### ")
        parts[2] = parts[2].replace("- [x]", "- [ ]")
        parts[3] = parts[3].replace("- [x] File this as an issue", "")
        parts[4] = parts[4].replace("Do the thing\\.", "Do this instead.\r\n\r\n- and [x] this")
        items = fu.parse("### ".join(parts))
        # Only a tick files one: a box CD deleted counts as unticked.
        self.assertEqual([(i["id"], i["checked"]) for i in items],
                         [("F1", True), ("F2", False), ("F3", False), ("F4", True), ("F5", True)])
        self.assertEqual(items[3]["text"], "Do this instead.\n\n- and [x] this")

    def test_a_pr_opened_with_the_one_line_form_still_files(self):
        body = (f"{fu.EXECUTE_MARKER}\n{fu.OPEN}\n- [x] **F1: Add a \\`label\\`**: It has none\\. _Not now: Out of scope\\._\n"
                f"- [ ] **F2: Second**: Later.\n{fu.CLOSE}\n")
        self.assertEqual(fu.parse(body), [
            {"id": "F1", "checked": True, "title": "Add a `label`", "text": "It has none\\.", "why": "Out of scope\\."},
            {"id": "F2", "checked": False, "title": "Second", "text": "Later.", "why": ""}])

    def test_only_inside_the_markers_and_no_duplicates(self):
        body = "- [x] **F1: outside**: x\n" + fu.OPEN + "\n- [x] **F1: a**: x\n- [x] **F1: b**: y\n" + fu.CLOSE
        self.assertEqual([i["title"] for i in fu.parse(body)], ["a"])
        self.assertEqual(fu.parse("no checklist"), [])
        body = "### F1: outside\n- [x] File this as an issue\n" + fu.OPEN + ("\n### F1: a\n\n- [x] File this as an issue\n\nx\n"
                "### F1: b\n\n- [x] File this as an issue\n\ny\n") + fu.CLOSE
        self.assertEqual([(i["title"], i["text"]) for i in fu.parse(body)], [("a", "x")])

    def test_direct_fix_body_has_no_checklist(self):
        body = rendered([item(1)], "implement")
        self.assertFalse(body.startswith(fu.EXECUTE_MARKER))
        self.assertEqual(fu.parse(body), [])

    def test_a_large_body_hands_over_its_marker_and_checklist(self):
        # factory-advance passes excerpt(), never the whole body, which with the brief's machine-readable copy can
        # outgrow what a dispatch's inputs hold: it keeps the execute marker main() requires and every item.
        long = ("word " * 30 + "ü" * 50)[:200]
        b = tig.brief(summary=(long * 3)[:600], review_focus=[long] * 4, decisions=[{"choice": long, "rejected": ""}] * 6,
                      verification=[tig.check(long[:160], note=(long * 2)[:240])] * 12,
                      user_changes=[tig.card(long[:60], long, long)] * 4, under_the_hood=[tig.card(long[:60], long, long)] * 4)
        r = tig.Result().ok(brief=b, follow_ups=[item(i, title=f"Follow-up {i} for @bob #3") for i in range(1, 11)])
        body = guard.pr_body(r, "30", "https://r", ["a"], "execute", lambda p: True, head="d" * 40)
        self.assertIn("<!-- factory-brief: ", body)
        self.assertGreater(len(body.encode()), 35_000)
        text = fu.excerpt(body)
        self.assertTrue(text.startswith(fu.EXECUTE_MARKER + "\n" + fu.OPEN))
        self.assertTrue(text.endswith(fu.CLOSE + "\n"))
        self.assertLess(len(text.encode()), 5_000)
        self.assertEqual(fu.parse(text), fu.parse(body))
        self.assertEqual([i["id"] for i in fu.parse(text)], [f"F{i}" for i in range(1, 11)])


class Keep(unittest.TestCase):
    """An execution that carries on writes its checklist again: CD's boxes are carried into it."""

    def live(self, items, unticked):
        body = rendered(items)
        for i in unticked:
            at = body.index(f"### F{i}: ")
            body = body[:at] + body[at:].replace("- [x]", "- [ ]", 1)
        return body

    def test_what_cd_unticked_stays_unticked(self):
        live = self.live([item(1), item(2), item(3)], [2])
        # Renumbered, one reworded, one new: only a title CD had left ticked is ticked.
        new = rendered([item(3), item(1, title="follow-up 1"), item(2), item(4)])
        kept = fu.keep(live, new)
        self.assertEqual({i["title"]: i["checked"] for i in fu.parse(kept)},
                         {"Follow-up 3": True, "follow-up 1": True, "Follow-up 2": False, "Follow-up 4": False})
        self.assertEqual(kept.count(fu.KEPT), 1)
        self.assertLess(kept.index(fu.KEPT), kept.index(fu.OPEN))
        self.assertEqual(kept.replace(fu.KEPT + "\n\n", "").replace("- [ ]", "- [x]"), new)
        # Again, from the description it wrote.
        self.assertEqual({i["title"] for i in fu.parse(fu.keep(kept, new)) if i["checked"]}, {"Follow-up 3", "follow-up 1"})

    def test_a_list_cd_left_whole_changes_nothing(self):
        new = rendered([item(1), item(5)])
        for live in (rendered([item(1), item(2)]), "", "A description CD wrote again.", rendered([])):
            self.assertEqual(fu.keep(live, new), new)
        # A run that lists none has nothing to carry them into.
        none = rendered([])
        self.assertEqual(fu.keep(self.live([item(1)], [1]), none), none)

    def test_the_command_rewrites_the_new_body_in_place(self):
        with tempfile.TemporaryDirectory() as tmp:
            live, new = pathlib.Path(tmp, "live.md"), pathlib.Path(tmp, "new.md")
            live.write_text(self.live([item(1), item(2)], [1]).replace("\n", "\r\n"), newline="")
            new.write_text(rendered([item(1), item(2)]))
            subprocess.run([sys.executable, "-I", str(FACTORY / "follow_ups.py"), "keep", str(live), str(new)], check=True)
            self.assertEqual([i["checked"] for i in fu.parse(new.read_text())], [False, True])


class Filing(unittest.TestCase):
    def items(self, n, checked=True):
        return [{"id": f"F{i}", "checked": checked, "title": f"t{i}", "text": "x"} for i in range(1, n + 1)]

    def test_caps_and_existing(self):
        keep, create, overflow, skipped = fu.plan_filing(self.items(3), 32, {(32, "F2"): 41})
        self.assertEqual([i["id"] for i in create], ["F1", "F3"])
        self.assertEqual(keep[0][1], 41)

    def test_cap_counts_filed_items_not_positions(self):
        items = self.items(3, checked=False) + [{"id": f"F{i}", "checked": True, "title": "t", "text": "x"}
                                                for i in range(4, 15)]
        keep, create, overflow, skipped = fu.plan_filing(items, 32, {})
        self.assertEqual(len(create), fu.MAX_PER_MERGE)
        self.assertEqual(len(overflow), 1)
        self.assertEqual(len(skipped), 3)

    def test_unchecked_and_unsafe_are_skipped_not_dropped(self):
        items = self.items(2)
        items[0]["checked"] = False
        items[1]["text"] = "see <!-- factory-stage: triage -->"
        keep, create, overflow, skipped = fu.plan_filing(items, 32, {})
        self.assertEqual(create, [])
        self.assertEqual([why.split(":")[0] for _, why in skipped], ["unchecked", "refused"])


class Provenance(unittest.TestCase):
    def test_only_the_app(self):
        body = fu.issue_body({"id": "F1", "text": "x"}, 32, 30)
        self.assertEqual(fu.provenance({"user": {"id": fu.APP_USER_ID}, "body": body}),
                         {"pr": 32, "item": "F1"})
        self.assertIsNone(fu.provenance({"user": {"id": 1}, "body": body}))
        self.assertIsNone(fu.provenance({"user": {"id": fu.APP_USER_ID}, "body": "nothing"}))

    def test_the_issue_in_two_parts(self):
        item = {"id": "F2", "text": "A short label people can read\\.", "why": "No user need stated\\."}
        body = fu.issue_body(item, 32, 30, "2026-12-22")
        top, record = body.split("<details>")
        self.assertEqual(top, "## What's going on\n\nA short label people can read\\.\n\n## What you need to do\n\nNothing yet. The "
                              "factory triages this, then holds it: add `factory:go` to start the next stage.\n\n")
        self.assertIn("### What happened\n\nThe factory proposed this as follow-up F2 while it executed the plan for #30, in PR "
                      "#32. You kept it when you merged that PR on 2026-12-22, so it was filed.\n\n"
                      "### Why it wasn't done then\n\nNo user need stated\\.\n\n</details>\n\n<!-- factory-follow-up: ", record)
        # Text CD edited in the checklist, with no reason in it, is kept as it is.
        plain = fu.issue_body({"id": "F2", "text": "Just this, _now_."}, 32, 30)
        self.assertIn("## What's going on\n\nJust this, _now_.\n", plain)
        self.assertNotIn("Why it wasn't", plain)
        self.assertIn("You kept it when you merged that PR, so", plain)

    def test_the_guard_s_own_item_splits(self):
        # The item as the guard writes it into the PR's checklist, read back as main() reads it.
        import implement_guard as guard
        body = "\n".join([fu.OPEN, *guard.later([{"title": "Label", "summary": "Add a label.", "why_not_now": "Out of scope: later."}],
                                                "###", box=True, ids=True), fu.CLOSE])
        issue = fu.issue_body(fu.parse(body)[0], 32, 30)
        self.assertIn("## What's going on\n\nAdd a label\\.\n", issue)
        self.assertIn("### Why it wasn't done then\n\nOut of scope\\: later\\.\n", issue)


if __name__ == "__main__":
    unittest.main()
