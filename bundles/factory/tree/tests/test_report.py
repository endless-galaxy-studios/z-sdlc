"""Tests for report.sh and report.jq: what the report jobs refuse to post, what they do to agent text, and
how they set an issue's factory labels. The checks are the strictest of the three copies they replaced
(implement's, plan's and triage's), so each pattern any of them refused is refused for every stage."""

import json
import re
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

from test_revise_gate import FAKE_GH

FACTORY = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = FACTORY / "report.sh"
ZWSP = "​"


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class Report(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.result = self.root / "result.json"
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(FAKE_GH)
        (bin_dir / "gh").chmod(0o755)
        self.log = self.root / "gh.log"
        self.log.write_text("")
        self.fixture = self.root / "fixture.json"
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_GH_LOG": str(self.log),
                    "FAKE_GH_FIXTURE": str(self.fixture), "ISSUE_NUMBER": "7", "GH_REPO": "o/r", "GH_TOKEN": "app"}

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, *args):
        return subprocess.run(["bash", str(SCRIPT), *args], env=self.env, capture_output=True, text=True)

    def jq(self, program, value):
        return subprocess.run(["jq", "-L", str(FACTORY), "-r", f'include "report"; {program}'], input=json.dumps(value),
                              capture_output=True, text=True, check=True).stdout


class Check(Report):
    FIELDS = "[.reason, .notes, .questions[]]"

    def check(self, **result):
        self.result.write_text(json.dumps({"reason": "", "notes": "", "questions": [], **result}))
        return self.run_script("check", "plan", str(self.result), self.FIELDS)

    def test_plain_text_passes(self):
        r = self.check(reason="Fixed #12 for @cd; see GH-3 and <code>x < y</code>.", questions=["Which one?"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_credential_like_strings_are_refused_in_every_field(self):
        samples = ("sk-ant-api03-x", "ghp_" + "a" * 20, "gho_" + "Z" * 36, "ghs_" + "1" * 20, "ghr_" + "_" * 20,
                   "ghu_" + "Ab9_" * 5, "github_pat_11", "ctx7sk-abc",
                   "-----BEGIN RSA PRIVATE KEY-----", "-----BEGIN PRIVATE KEY-----")
        cases = [("reason", text) for text in samples] + [(field, samples[0]) for field in ("notes", "questions")]
        for field, text in cases:
            with self.subTest(text=text, field=field):
                r = self.check(**{field: [text] if field == "questions" else f"see {text} here"})
                self.assertEqual(r.returncode, 1)
                self.assertIn("::error::plan output contains a credential-like string; not posting", r.stdout)

    def test_names_that_only_start_like_a_token_pass(self):
        # The prefix and a few characters are ordinary names: the same pattern as implement_guard.py's TOKEN.
        for text in ("highs_today", "ghp_short", "the gho_ prefix", "ghs_" + "x" * 19):
            with self.subTest(text=text):
                r = self.check(reason=f"see {text} here")
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_every_string_in_an_object_is_checked(self):
        # A question is an object: before, `test` failed on it, which read as nothing found.
        question = {"found": "f", "ask": "Which?", "options": [{"label": "a", "consequence": "ghp_" + "a" * 20}]}
        r = self.check(questions=[question])
        self.assertEqual(r.returncode, 1)
        self.assertIn("::error::plan output contains a credential-like string; not posting", r.stdout)
        r = self.check(questions=[{"found": "f", "ask": "Which?", "options": [{"label": "a", "recommended": True}]}])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_field_jq_cant_evaluate_refuses(self):
        self.result.write_text(json.dumps({"reason": "", "notes": "", "questions": None}))
        r = self.run_script("check", "plan", str(self.result), self.FIELDS)
        self.assertEqual(r.returncode, 1)
        self.assertIn("::error::plan output couldn't be checked", r.stdout)
        self.result.write_text("not json")
        r = self.run_script("check", "plan", str(self.result), self.FIELDS)
        self.assertEqual(r.returncode, 1)

    def test_the_token_pattern_is_the_guards(self):
        import re
        import sys
        sys.path.insert(0, str(FACTORY))
        import implement_guard
        jq_pattern = re.search(r'def credential_like: test\("(.*?)"\);', (FACTORY / "report.jq").read_text()).group(1)
        self.assertEqual(jq_pattern, implement_guard.TOKEN.pattern)

    def test_names_the_stage(self):
        self.result.write_text(json.dumps({"comment": "ghp_" + "x" * 20, "advisor_reason": "", "questions": []}))
        r = self.run_script("check", "triage", str(self.result), "[.comment, .advisor_reason, .questions[]]")
        self.assertIn("::error::triage output contains a credential-like string; not posting", r.stdout)


class Filters(Report):
    TEXT = "<!-- factory-stage: x --> @cd #12 gh-3 GH-4 /issues/5 a#b @ x"
    # The filter implement and plan ran inline before report.jq.
    OLD_CLEAN = ('gsub("<!--"; "&lt;!--") | gsub("@(?=[A-Za-z0-9])"; "@\\u200b") | gsub("(?i)\\\\bGH-(?=[0-9])"; "GH\\u200b-")'
                 ' | gsub("/issues/(?=[0-9])"; "/issues/\\u200b") | gsub("#(?=[0-9])"; "#\\u200b")')

    def test_clean_matches_the_inline_filter(self):
        old = subprocess.run(["jq", "-r", self.OLD_CLEAN], input=json.dumps(self.TEXT), capture_output=True,
                             text=True, check=True).stdout
        self.assertEqual(self.jq("clean", self.TEXT), old)
        for part in ("&lt;!-- factory-stage", f"@{ZWSP}cd", f"#{ZWSP}12", f"GH{ZWSP}-4", f"/issues/{ZWSP}5", "a#b", "@ x"):
            self.assertIn(part, old)

    def test_unmark_only_escapes_markers(self):
        self.assertEqual(self.jq("unmark", self.TEXT), self.TEXT.replace("<!--", "&lt;!--") + "\n")

    def test_unmention_keeps_refs(self):
        # Triage's comment: no one notified, and the issues and PRs it names still link (D7 rule 4).
        self.assertEqual(self.jq("unmark | unmention", self.TEXT),
                         self.TEXT.replace("<!--", "&lt;!--").replace("@cd", f"@{ZWSP}cd") + "\n")

    def test_triage_posts_its_text_unmarked_and_unmentioned(self):
        import yaml
        step = next(s for s in yaml.safe_load((FACTORY.parent / "workflows" / "factory-triage.yml").read_text())
                    ["jobs"]["apply"]["steps"] if s.get("name") == "Apply label and comment")["run"]
        for field in (".comment", '.evidence // ""', ".advisor_reason"):
            self.assertIn(f"{field} | unmark | unmention", step)
        self.assertNotRegex(step, r"unmark'|unmark\)|unmark \| gsub")
        # The questions are questions.py's, which posts them literal: no marker, mention or issue link
        # (test_questions.Render.test_agent_text_cant_mark_mention_or_link).
        self.assertIn("questions.py render triage", step)


class Labels(Report):
    def labels(self, names, *args):
        self.fixture.write_text(json.dumps({"issue": {"labels": [{"name": n} for n in names]}}))
        r = self.run_script("labels", *args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return [w["call"][2:] for w in map(json.loads, self.log.read_text().splitlines())]

    def test_the_new_state_replaces_the_others_and_properties_stay(self):
        calls = self.labels(["factory:implementing", "factory:review-capped", "factory:advisor", "factory:follow-up",
                             "factory:go", "factory:needs-repro", "bug"], "factory:needs-input")
        self.assertEqual(calls, [["7", "--add-label", "factory:needs-input",
                                  "--remove-label", "factory:implementing,factory:review-capped"]])

    def test_no_new_state_only_removes(self):
        self.assertEqual(self.labels(["factory:implementing", "bug"], ""),
                         [["7", "--remove-label", "factory:implementing"]])

    def test_nothing_to_change_calls_nothing(self):
        self.assertEqual(self.labels(["factory:advisor", "bug"], ""), [])
        self.assertEqual(self.labels(["factory:gate"], "factory:gate"), [["7", "--add-label", "factory:gate"]])

    def test_triage_sets_the_advisor_property(self):
        self.assertEqual(self.labels(["factory:triage"], "factory:ready-to-plan", "fable"),
                         [["7", "--add-label", "factory:ready-to-plan,factory:advisor", "--remove-label", "factory:triage"]])
        self.log.write_text("")
        self.assertEqual(self.labels(["factory:triage", "factory:advisor"], "factory:wait", "none"),
                         [["7", "--add-label", "factory:wait", "--remove-label", "factory:triage,factory:advisor"]])
        self.log.write_text("")
        self.assertEqual(self.labels(["factory:triage"], "factory:wait", "none"),
                         [["7", "--add-label", "factory:wait", "--remove-label", "factory:triage"]])

    def test_every_copy_of_the_list_is_report_shs(self):
        # The copies drifted (factory-plan.yml's and split_parts.py's lacked factory:needs-repro). split_parts.py reads
        # report.sh's; a failure report keeps its own inline, since it posts even when a checkout would fail, and it
        # must be the same list.
        want = self.run_script("properties").stdout.split()
        copies = 0
        for path in [*FACTORY.glob("templates/*.yml"), *FACTORY.glob("*.py"), *FACTORY.glob("*.sh")]:
            text = path.read_text()
            with self.subTest(path=path.name):
                self.assertNotRegex(text, r'\{"factory:advisor", "factory:follow-up"', "a copy of the property list")
                for m in re.finditer(r'IN\(("factory:advisor"[^)]*)\)', text):
                    copies += 1
                    self.assertEqual(re.findall(r'"([^"]+)"', m.group(1)), want, path.name)
        self.assertEqual(copies, 1, "factory-plan.yml's failure report")

    def test_an_open_code_prs_state_stays(self):
        # A start that found the issue's own code PR open starts nothing: its in-flight label and a wait it moved past
        # go; the PR's own state (factory:review-capped, factory:gate), a question still waiting on CD (a continued
        # execution's, which resume needs the label for) and the properties stay.
        self.fixture.write_text(json.dumps({"issue": {"labels": [{"name": n} for n in (
            "factory:triage", "factory:ready-for-dispatch", "factory:wait", "factory:needs-input",
            "factory:review-capped", "factory:gate", "factory:advisor", "bug")]}}))
        r = self.run_script("pr-labels")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = [w["call"][2:] for w in map(json.loads, self.log.read_text().splitlines())]
        self.assertEqual(calls, [["7", "--remove-label", "factory:triage,factory:ready-for-dispatch,factory:wait"]])
        # Every state but the PR's own and a question: reply_state's list, less review-capped, gate and needs-input.
        import sys
        sys.path.insert(0, str(FACTORY))
        import reply_state
        self.assertEqual(set(reply_state.STATES) - {"factory:review-capped", "factory:gate", "factory:needs-input"},
                         set(re.findall(r'"(factory:[a-z-]+)"', SCRIPT.read_text().split("pr-labels)")[1].split(";;")[0])))
        # Triage's advisor decision is followed here too: the label stayed when it decided on none.
        for advisor, change in (("none", ["--remove-label", "factory:triage,factory:ready-for-dispatch,factory:wait,factory:advisor"]),
                                ("fable", ["--add-label", "factory:advisor", "--remove-label",
                                           "factory:triage,factory:ready-for-dispatch,factory:wait"])):
            self.log.write_text("")
            r = self.run_script("pr-labels", advisor)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            calls = [w["call"][2:] for w in map(json.loads, self.log.read_text().splitlines())]
            self.assertEqual(calls, [["7", *change]])
        # Nothing to drop: no call.
        self.log.write_text("")
        self.fixture.write_text(json.dumps({"issue": {"labels": [{"name": "factory:review-capped"}]}}))
        self.assertEqual(self.run_script("pr-labels").returncode, 0)
        self.assertEqual(self.log.read_text(), "")

    def test_unknown_advisor(self):
        self.fixture.write_text(json.dumps({"issue": {"labels": []}}))
        self.assertEqual(self.run_script("labels", "factory:wait", "auto").returncode, 1)


if __name__ == "__main__":
    unittest.main()
