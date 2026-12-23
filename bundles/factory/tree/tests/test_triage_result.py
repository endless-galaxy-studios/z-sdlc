"""factory-triage.yml's "Validate the result" step: the rules triage's result has that its schema can't state. The agent
step holds the result to triage.schema.json (--json-schema), and that schema lets `tier` be null whatever the state,
so a null tier where the state needs one (G6: one shape check, incubator #199) is refused here, by the state/tier
pairing, and nowhere else. Run as Actions runs the step, from a checkout's root."""

import json
import pathlib
import shutil
import unittest

from test_starts import Steps, step

FACTORY = pathlib.Path(__file__).resolve().parents[1]
REFUSED = "::error::triage result breaks the output rules"

QUESTION = {"found": "The export runs nightly.", "ask": "Which format should the export use?", "why": "",
            "options": [{"label": "CSV", "consequence": "Simple; loses nesting.", "recommended": True},
                        {"label": "JSON", "consequence": "Keeps nesting; bigger files.", "recommended": False}]}
# A result each state's other rules accept, with the tier its state takes: only the tier changes below.
BASE = {"advisor": "none", "advisor_reason": "", "needs_repro": False, "questions": [], "comment": "Triaged."}
RESULTS = {
    "ready-for-dispatch": {**BASE, "tier": "direct",
                           "estimate": {"validity": "high", "correctness": "high", "effort": "light"}},
    "ready-to-plan": {**BASE, "tier": "lite", "advisor_reason": "The plan follows the existing pattern.",
                      "estimate": {"validity": "high", "correctness": "medium", "effort": "moderate"}},
    "needs-input": {**BASE, "tier": None, "questions": [QUESTION],
                    "estimate": {"validity": "low", "correctness": "medium", "effort": "light"}},
    "wait": {**BASE, "tier": None, "estimate": {"validity": "medium", "correctness": "medium", "effort": "light"}},
}
PAIRS = {("ready-for-dispatch", "direct"), ("ready-to-plan", "lite"), ("ready-to-plan", "full"),
         ("needs-input", None), ("wait", None)}


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class StateTierPairing(unittest.TestCase):
    def validate(self, state, tier):
        result = {**RESULTS[state], "state": state, "tier": tier}
        [r], _, _ = Steps().run_steps({}, {}, (step("factory-triage.yml", "Validate the result"),
                                               {"RESULT": json.dumps(result)}))
        return r

    def test_the_schema_lets_tier_be_null_in_every_state(self):
        # Why the pairing check is the one refusal: the schema names no state beside the tier.
        tier = json.loads((FACTORY / "triage.schema.json").read_text())["properties"]["tier"]
        self.assertEqual(tier["type"], ["string", "null"])
        self.assertIn(None, tier["enum"])

    def test_each_state_passes_with_its_own_tier(self):
        for state, tier in sorted(PAIRS, key=str):
            with self.subTest(state=state, tier=tier):
                r = self.validate(state, tier)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertNotIn(REFUSED, r.stdout)

    def test_the_comment_is_the_decision_and_its_dropdown_the_evidence(self):
        for state in RESULTS:
            tier = next(t for s, t in sorted(PAIRS, key=str) if s == state)
            result = {**RESULTS[state], "state": state, "tier": tier, "comment": "**Decided.** Because of this.",
                      "evidence": "Estimate: validity high\n\n- `api/a.py` holds it <!-- factory-x --> @cd"}
            issue = {"number": 7, "body": "", "user": {"id": 1}, "labels": []}
            data = {"issue": issue, "repos/o/r/issues/7": issue, "repos/o/r/issues/7/comments": [], "repos/o/r/pulls": []}
            for case in ("some", "empty", "none"):  # none: a run from before the field
                with self.subTest(state=state, evidence=case):
                    evidence = case == "some"
                    r = result if evidence else {**result, "evidence": ""} if case == "empty" \
                        else {k: v for k, v in result.items() if k != "evidence"}
                    results, _, _ = Steps().run_steps(
                        data, {"ISSUE_NUMBER": "7", "DEFAULT_BRANCH": "main", "GITHUB_RUN_ID": "5", "GITHUB_RUN_ATTEMPT": "1",
                               "READ_TOKEN": "read"},
                        (step("factory-triage.yml", "Apply label and comment"), {"RESULT": json.dumps(r)}),
                        ({"run": "cat comment.md"}, {}))
                    self.assertEqual(results[0].returncode, 0, results[0].stdout + results[0].stderr)
                    body = results[1].stdout
                    top, _, record = body.partition("<details><summary>Details: what triage found, and why</summary>")
                    self.assertIn("**Decided.** Because of this.", top)
                    self.assertNotIn("Estimate:", top)
                    self.assertEqual("\n- `api/a.py` holds it &lt;!-- factory-x --> @\u200bcd\n" in record, evidence)
                    self.assertEqual("### Planning advisor\n\nnone. The plan follows" in record, state == "ready-to-plan")
                    self.assertNotIn("Planning advisor", top)
                    self.assertEqual(body.count("<details>"), 1 if evidence or state == "ready-to-plan" else 0)
                    self.assertEqual(body.count("</details>"), body.count("<details>"))
                    self.assertNotIn("Discovery notes", body)
                    if state == "needs-input":
                        self.assertIn("### Questions", top)

    def test_a_null_tier_where_the_state_needs_one_is_refused(self):
        for state in ("ready-for-dispatch", "ready-to-plan"):
            with self.subTest(state=state):
                r = self.validate(state, None)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(REFUSED, r.stdout)

    def test_every_other_pairing_is_refused(self):
        for state in RESULTS:
            for tier in ("direct", "lite", "full", None, "medium", "", "Direct", 0, False):
                if (state, tier) in PAIRS:
                    continue
                with self.subTest(state=state, tier=tier):
                    r = self.validate(state, tier)
                    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                    self.assertIn(REFUSED, r.stdout)


if __name__ == "__main__":
    unittest.main()
