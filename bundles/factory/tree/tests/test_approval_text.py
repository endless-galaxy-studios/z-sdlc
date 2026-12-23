"""What CD reads when the factory asks to touch production (approval_text.py; process/writing-for-cd.md § Approval
Requests): a gate's request, its result and a release PR each stand on their own, for a reader who has never opened the
plan. And wording never holds up a gate: when the text can't be built, gates.py's plain one is posted.
Run by CI: python -m unittest discover -s .github/factory/tests"""

import base64
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import approval_text as text  # noqa: E402
import gates  # noqa: E402
import implement_guard as guard  # noqa: E402
import markers  # noqa: E402
import render  # noqa: E402
import test_release_gates as fixtures  # noqa: E402

FACTORY = HERE.parent
CATALOG, REPO, PR, HEAD = fixtures.CATALOG, fixtures.REPO, fixtures.PR, fixtures.HEAD
RUN = "https://github.com/o/r/actions/runs/1"
PLAN = """# D99: Thing

## Approval Brief

### The problem

Nobody can see which version is running (reported in #12 by @someone).

### What changes for users

- **Version page** (major): shows the running version.

## Overview

### Phase 1: Code

Write it.

### Gate G1: Deploy the version page

**After:** Phase 1. **Changes production:** yes. The api restarts, for under a minute.
**What you're approving:** The version page goes live, with a short restart.
**Why here:** Phase 2 reads the page.

**Preconditions:** The nightly backup finished.

**Runbook:**
- [ ] The runner deploys.

**Report back:** `previous_sha`.

**Rollback:** automatic, back to the commit before.

```gate-ops
{"steps": [{"id": "deploy", "op": "deploy", "with": {"sha": "${head}"}}],
 "rollback": [{"op": "deploy", "with": {"sha": "${steps.deploy.previous_sha}"}}]}
```

### Gate G2: Confirm the page by hand

**Changes production:** no.

**Runbook** (CD, on the host):

- [ ] 1. Read it:
  ```
  # not a heading
  ssh me@host 'curl -s localhost/version'   # see #12
  ```

**Report back:** `version`: what it printed.

### Phase 2: Release the API

Write the API.

### Gate G3: The API reaches production

**After:** Phase 2. **Changes production:** yes.
**Release:** the web app needs the new endpoint

**Rollback:** redeploy the version before.

### Phase 3: Records

Write the result.
"""
# A project's own names for these (factory.json): the bundle's tests run in every project.
USERS, PRODUCTION = guard.read_user_changes_heading(), text.production_environment()
PLAN = PLAN.replace("### What changes for users", f"### {USERS}")
PULL = {"number": PR, "title": "feat[D99](api): show the running `version`", "base": {"ref": "main"},
        "head": {"ref": "factory/7-impl", "sha": HEAD}}


def request(gate_id, plan=PLAN):
    return fixtures.request(gate_id, fixtures.binding() if gate_id == "G3" else None, plan=plan)


def shown(gate_id, plan=PLAN, pr=PULL):
    return text.request_text(request(gate_id, plan), RUN, CATALOG, plan, pr)


def opened(body):
    """What CD sees without opening the dropdown."""
    return re.sub(r"<details>.*?</details>", "", body, flags=re.S)


class Requests(unittest.TestCase):
    def test_each_kind_stands_on_its_own(self):
        # What a reader who never opened the plan needs: the work, the problem, who it's for, what approving does,
        # the risk, what to do, where to approve, and what comes next.
        for gate_id, title, lead, nxt in (
                ("G1", "Deploy the version page", "run by the production runner", "step 2 of 3, **Confirm the page by hand**"),
                ("G2", "Confirm the page by hand", "checks the runner can't make", "**Release the API**"),
                ("G3", "The API reaches production", "a check of the release you merged", "**Records**")):
            with self.subTest(gate=gate_id):
                body = shown(gate_id)
                # The PR's name is the heading, and the gate's is labelled as one of its steps: on its own, a gate's
                # title read as the PR's (CD, 2026-12-22).
                what = "Checks to make on" if gate_id == "G2" else "Production approval for"
                self.assertIn(f"\n## {what} [#{PR}](https://github.com/{REPO}/pull/{PR}): "
                              f"Show the running `version`\n\n**Step {gate_id[1]} of 3, {lead}: {title}.** ", body)
                self.assertIn("### The problem\n\nNobody can see which version is running", body)
                self.assertIn(f"### {USERS}\n\n- **Version page** (major): shows the running version.", body)
                about, todo = ["### The problem", f"### {USERS}", "### What you're approving", "### Risk"], ["### What you need to do"]
                # CD's own work comes before everything about it: last, it read as one more thing to approve.
                order = [body.index(h) for h in (todo + about if gate_id == "G2" else about + todo)]
                self.assertEqual(order, sorted(order))
                self.assertIn(f"[the gate run]({RUN}) → **Review deployments** → `{PRODUCTION}`", body)
                self.assertIn(nxt, body)

    def test_paths_and_hashes_wait_in_the_dropdown(self):
        for gate_id in ("G2", "G3"):
            with self.subTest(gate=gate_id):
                req, body = request(gate_id), shown(gate_id)
                for technical in (fixtures.PLAN_PATH, HEAD, req["digest"][:16], "b" * 12):
                    self.assertIn(technical, body)
                    self.assertNotIn(technical, opened(body).split("\n", 1)[1])

    def test_the_gates_readers_still_find_the_request(self):
        for gate_id in ("G1", "G2", "G3"):
            req = request(gate_id)
            name, data = gates.parse_marker(shown(gate_id))
            self.assertEqual((name, data["run_url"]), (gates.REQUEST, RUN))
            self.assertEqual(data["request"], {k: req[k] for k in ("gate", "attempt", "kind", "digest")})

    def test_the_plans_own_words_say_what_is_approved(self):
        self.assertIn("### What you're approving\n\nThe version page goes live, with a short restart.\n", shown("G1"))
        # A plan written before the field has none: what runs is still said, in the catalog's words.
        older = PLAN.replace("**What you're approving:** The version page goes live, with a short restart.\n", "")
        self.assertIn("### What you're approving\n\n1. Deploy a commit. (`deploy`, changes production, `sha`", shown("G1", older))
        self.assertIn("### What you're approving\n\nYour word that this is done: **Confirm the page by hand**.", shown("G2"))

    def test_the_risk_says_what_changes_and_how_its_undone(self):
        self.assertIn("- **Changes production:** yes. The api restarts, for under a minute.\n"
                      "- **If something fails,** the runner undoes what it reached by itself, with `deploy`.\n"
                      "- **Undo:** automatic, back to the commit before.", shown("G1"))
        self.assertIn("- **Changes production:** no.\n", shown("G2"))
        self.assertIn("nothing rolls back by itself, since the release is live", shown("G3"))

    def test_a_command_is_copied_exactly_and_prose_mentions_no_one(self):
        body = shown("G2")
        self.assertIn("**Then do this:**\n\nCD, on the host:\n\n- [ ] 1. Read it:\n  ```\n  # not a heading\n"
                      "  ssh me@host 'curl -s localhost/version'   # see #12\n  ```", body)
        self.assertIn("**Post these in a comment on [#8]", body)
        self.assertIn("The factory doesn't go on until you have", body)
        for live in ("#12 by", "@someone"):
            self.assertNotIn(live, body)

    def test_every_request_says_at_the_top_what_cd_has_to_do(self):
        # CD approved a gate without knowing there was work in it (CD, 2026-12-22).
        top = lambda body: body.split("\n### ")[0]  # noqa: E731
        self.assertIn("**Your part: these checks have to be made before you approve.** Tell a Claude session to handle this "
                      "gate: it makes them, posts the results here and approves. Or do the steps below yourself, post what "
                      "it asks for in a comment here, then approve.", top(shown("G2")))
        self.assertIn("**Your part:** check what must be true first (below), then approve or reject.", top(shown("G1")))
        self.assertIn("**Your part:** approve or reject. There is nothing else for you to do.", top(shown("G3")))
        # Nothing to post: neither the line nor the section asks for it.
        none = shown("G2", PLAN.replace("`version`: what it printed.", "none: nothing reads it."))
        self.assertIn("it makes them, then approves. Or do the steps below yourself, then approve.", top(none))
        self.assertNotIn("Post these in a comment", none)

    def test_an_appendix_a_gate_sends_cd_to_is_in_the_request(self):
        # The work behind a precondition that only says "Appendix A is done" lived in the plan (CD, 2026-12-22).
        plan = PLAN.replace("**Runbook** (CD, on the host):", "**Preconditions:** Appendix A is done; see Appendix C too.\n\n"
                            "**Runbook** (CD, on the host):") + (
            "\n## Appendix A: Rollout by hand (CD)\n\n### Before\n\n1. Merge the compose change.\n```\n# not a heading\n```\n"
            "2. Restart.\n\n## Appendix B: Notes\n\nNot for this gate.\n")
        body = shown("G2", plan)
        self.assertRegex(body, r"<details><summary>Appendix A: Rollout by hand \(CD\) \([0-9]+ words\)</summary>\n\n### Before\n\n"
                               r"1\. Merge the compose change\.\n```\n# not a heading\n```\n2\. Restart\.\n\n</details>")
        self.assertNotIn("Not for this gate.", body)
        self.assertIn("**First, this must be true.** What isn't yet has to be done before the steps:", body)
        self.assertLess(body.index("Merge the compose change."), body.index("Then approve or reject"))

    def test_an_appendix_a_runners_gate_only_cites_is_a_link(self):
        # Shown whole, it read as work to do, and CD had done it already (#401's G2, 2026-12-22).
        plan = PLAN.replace("The nightly backup finished.", "The nightly backup finished (Appendix A step 4's rule).") + (
            "\n## Appendix A: Rollout by hand\n\nMerge the compose change.\n")
        body = shown("G1", plan)
        self.assertIn("Appendix A, named above, is in [the plan](", body)
        self.assertIn("It isn't work for this step.", body)
        self.assertNotIn("Merge the compose change.", body)

    def test_who_does_a_gate_the_runner_doesnt(self):
        # CD, 2026-12-22: "an organization where everybody has their responsibilities". Only what CD decides is CD's.
        changes = PLAN.replace("**Changes production:** no.", "**Changes production:** yes. The api restarts.")
        named = {"name": "the sysadmins", "repo": "acme/hosts", "label": "", "contact": "", "people": [], "problems": []}
        reached = {**named, "repo": "", "contact": "ops@example.com"}
        for operator, plan, title, part, whose in (
                (named, PLAN, "Checks to make on", "it makes them, posts the results here and approves", "checks a Claude session can make"),
                (None, PLAN, "Checks to make on", "it makes them, posts the results here and approves", "checks a Claude session can make"),
                (named, changes, "Work for the sysadmins on", "The factory asks them itself, in a minute or two, and says in a "
                 "comment here where. Then tell a Claude session to handle this gate: it works with them there, posts the results here "
                 "and approves. If that comment says they couldn't be asked, it says what to do.", "a change for the sysadmins"),
                (reached, changes, "Work for the sysadmins on", "The factory can't ask them itself. Reach them this way: ` ops@example.com `. "
                 "Then approve once it's done and its results are posted here.", "a change for the sysadmins"),
                (None, changes, "Work for you on", "A Claude session can do it when you tell it to.", "yours to do")):
            with self.subTest(title=title, operator=operator), mock.patch.object(text, "operator", return_value=operator):
                body = shown("G2", plan)
                self.assertIn(f"\n## {title} [#{PR}](", body)
                self.assertIn(part, body[:body.index("### What you need to do")])
                self.assertIn(f"\n- Step 2 of 3: Confirm the page by hand ({whose})", text.by_hand(plan))
                self.assertIn(f" can be approved** ({whose}): Confirm the page by hand", text.stopped_before(plan, "G2", "https://pr"))

    def operator(self, **setting):
        with mock.patch.object(text.settings, "load", return_value={"production": {"operator": setting}}):
            return text.operator()

    def test_the_operator_is_the_projects_setting(self):
        op = self.operator(_doc="Who.", name="ops", repo="a/b", label="ask", people=["octocat", "@mona-cat_octo"])
        self.assertEqual(op, {"name": "ops", "repo": "a/b", "label": "ask", "contact": "", "people": ["octocat", "mona-cat_octo"],
                              "problems": []})
        for one in ({"repo": "a/b"}, {"people": ["octocat"]}, {"people": ["octocat"], "label": "x"}, {"contact": "the ops channel"}):
            self.assertEqual(self.operator(name="ops", **one)["problems"], [])
        # Nothing set, or no setting at all: CD's.
        blank = text.settings.defaults()["production"]["operator"]
        self.assertEqual(blank, {"name": "", "repo": "", "label": "", "people": [], "contact": ""})
        self.assertIsNone(self.operator(**blank))
        with mock.patch.object(text.settings, "load", return_value={}):
            self.assertIsNone(text.operator())

    def test_an_operator_who_cant_be_asked_as_set_is_never_cd_in_silence(self):
        for setting, said in (({"repo": "a/b"}, "`name` is missing"), ({"name": "ops"}, "not how to reach them"),
                              ({"name": "ops", "repo": "ab"}, "`repo` has to be an"), ({"name": "ops", "people": "octocat"}, "has to be a list"),
                              ({"name": "ops", "people": ["a b"]}, "isn't a login"), ({"name": "ops", "people": ["acme/devops"]}, "to a team"),
                              ({"name": "ops", "repo": [], "people": ["octocat"]}, "`repo` has to be text"), ({"repo": []}, "`repo` has to be text"),
                              ({"name": "ops", "label": "x", "contact": "y"}, "`label` needs"), ({"name": "ops", "repo": "a/b", "assignees": ["x"]}, "`assignees` isn't"),
                              ({"name": "ops", "repo": "a/b", "contact": "y"}, "goes without `repo`")):
            with self.subTest(setting=setting):
                op = self.operator(**setting)
                self.assertIn(said, "; ".join(op["problems"]))
                self.assertEqual(op["contact"], "", "said by the job that would ask, so it has to run")
        with mock.patch.object(text.settings, "load", return_value={"production": {"operator": []}}):
            self.assertIn("it has to hold", text.operator()["problems"][0])

    def test_an_appendix_that_cant_be_shown_costs_only_itself(self):
        plan = PLAN.replace("**Runbook** (CD, on the host):", "**Preconditions:** Appendix A is done.\n\n**Runbook** (CD, on the host):")
        for what, text_ in (("too long", "x" * markers.MAX_POST), ("a credential", "ghp_" + "a" * 36)):
            with self.subTest(what):
                body = shown("G2", plan + f"\n## Appendix A: Rollout\n\n{text_}\n")
                self.assertIn("**Your part: these checks have to be made before you approve.**", body)
                self.assertIn("**Read Appendix A in [the plan](", body)
                self.assertNotIn(text_, body)

    def test_the_plan_notice_lists_the_work_by_hand(self):
        from test_starts import step
        script = step("factory-plan.yml", "Comment and label")["run"]
        block = script[script.index("  if [ -s \"$RUNNER_TEMP/out/by-hand.md\" ]"):].split(";;")[0]
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "out"
            out.mkdir()
            run = lambda: subprocess.run(["bash", "-euo", "pipefail", "-c", block], env={"RUNNER_TEMP": tmp, "PATH": "/usr/bin:/bin"},  # noqa: E731
                                         capture_output=True, text=True)
            self.assertEqual((run().returncode, run().stdout), (0, ""))
            (out / "by-hand.md").write_text(text.by_hand(PLAN) + "\n")
            self.assertIn("\n- Step 2 of 3: Confirm the page by hand (checks a Claude session can make)\n", run().stdout)

    def test_the_notices_say_whose_work_a_gate_is(self):
        mine = text.stopped_before(PLAN, "G2", "https://pr")
        self.assertTrue(mine.startswith("**There is work to do before step 2 of 3 can be approved** (checks a Claude session can make): "
                                        "Confirm the page by hand"), mine)
        self.assertTrue(text.stopped_before(PLAN, "G1", "https://pr").startswith("**Stopped before production gate G1** on https://pr"))
        self.assertTrue(text.stopped_before(PLAN, "G3", "https://pr").startswith("**Stopped before production gate G3**"))
        # Before CD approves the plan: only what the runner doesn't do.
        told = text.by_hand(PLAN)
        self.assertIn("**Merging also leaves work to do by hand, later.**", told)
        self.assertEqual([line for line in told.split("\n") if line.startswith("- ")],
                         ["- Step 2 of 3: Confirm the page by hand (checks a Claude session can make)"])
        self.assertEqual(text.by_hand(PLAN[:PLAN.index("### Gate G2")] + "### Phase 2: Records\n\nWrite.\n"), "")

    def test_an_unclosed_fence_or_a_marker_cant_swallow_the_rest(self):
        self.assertEqual(text.safe("a\n```\nb"), "a\n```\nb\n```")
        self.assertNotIn("<!--", text.safe("x <!-- factory-stage: triage -->\n`<!-- y -->`\n```\n<!-- z -->\n```"))

    def test_a_long_field_is_short_where_its_read_and_whole_below(self):
        why = "Phase 2 reads `the page`. " + "It has a long history. " * 40 + "The end of it."
        body = shown("G1", PLAN.replace("Phase 2 reads the page.", why))
        self.assertIn("**Why now:** Phase 2 reads `the page`. It has a long history.", body)
        self.assertIn("(In full below.)", body)
        self.assertNotIn("The end of it.", opened(body))
        self.assertIn("**Why here, in full:**", body)
        self.assertIn("The end of it.", body)
        # Steps CD does by hand fold whole, never cut.
        steps = shown("G2", PLAN.replace("what it printed.", "what it printed. " + "More to post. " * 100))
        self.assertIn("<details><summary>What to post (3", steps)
        # A code span is never cut in two, and one long sentence isn't shown as its own summary.
        self.assertEqual(text.in_short("Run `a. " + "b " * 90 + "`."), ("(In full below.)", False))

    def test_a_plan_without_a_brief_still_gets_a_request(self):
        bare = shown("G2", PLAN.replace("## Approval Brief", "## Notes"))
        self.assertNotIn("### The problem", bare)
        self.assertIn("**Step 2 of 3, checks the runner can't make: ", bare)

    def test_what_cant_be_shown_is_refused_for_the_plain_text(self):
        with self.assertRaises(text.Unreadable):
            shown("G2", PLAN.replace("what it printed", "ghp_" + "a" * 36))
        with self.assertRaises(text.Unreadable):
            shown("G2", PLAN.replace("what it printed", "x" * markers.MAX_POST))

    def test_after_the_last_gate_the_work_finishes(self):
        last = PLAN[:PLAN.index("### Phase 3")]
        self.assertEqual(text.after(last, "G3"), "the factory finishes the work on the PR")

    def test_a_release_gate_next_is_a_pr_to_merge(self):
        # The factory asks for a release gate only after CD merges its release PR.
        near = PLAN.replace("### Phase 2: Release the API\n\nWrite the API.\n\n", "")
        self.assertEqual(text.after(near, "G2"), "the factory opens the release PR for step 3 of 3, "
                                                 "**The API reaches production**, for you to merge")

    def test_the_undo_is_never_cut(self):
        long = "automatic, back to the commit before. " + "Then check the page. " * 100 + "A timed-out step blocks gates."
        body = shown("G1", PLAN.replace("automatic, back to the commit before.", long))
        self.assertRegex(body, r"<details><summary>How to undo it \([0-9]+ words\)</summary>\n\nautomatic, back")
        self.assertIn("A timed-out step blocks gates.", body)
        self.assertLess(body.index("How to undo it"), body.index("### What you need to do"))

    def test_a_wording_change_never_touches_the_hosts(self):
        # The production broker hashes gates.py and what it runs: this file isn't among them, so a change here never
        # has a host refuse gates until its setup runs again.
        self.assertNotIn("approval_text", (FACTORY / "gates.py").read_text())


class Results(unittest.TestCase):
    def test_a_result_names_the_gate_and_what_comes_next(self):
        for status, words in (("done", "**Step 1 of 3 is done: Deploy the version page.**"),
                              ("rolled-back", "**Step 1 of 3 failed and was rolled back: Deploy the version page.**"),
                              ("rejected", "**Step 1 of 3 was rejected by you: Deploy the version page.**")):
            with self.subTest(status=status):
                req = request("G1")
                payload = {"receipt": {"gate": "G1", "attempt": 1, "digest": req["digest"], "status": status, "steps": []}}
                plain = gates.render_result(payload, req, RUN)
                body = text.result_text(plain, req, PLAN, PULL)
                self.assertIn(words, body)
                self.assertIn("### Production result for [#8](https://github.com/o/r/pull/8): Show the running `version`\n", body)
                self.assertEqual(gates.parse_marker(body), gates.parse_marker(plain))
                self.assertEqual("**Next:** the factory asks you to approve step 2 of 3" in body, status == "done")

    def test_the_commands_the_report_job_runs(self):
        # As the workflow calls them, python3 -I, from files alone.
        req = request("G1")
        payload = {"receipt": {"gate": "G1", "attempt": 1, "digest": req["digest"], "status": "done", "steps": []}}
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            (d / "request.json").write_text(json.dumps(req))
            (d / "pr.json").write_text(json.dumps(PULL))
            (d / "plan.json").write_text(json.dumps({"content": base64.b64encode(PLAN.encode()).decode()}))
            (d / "result.md").write_text(gates.render_result(payload, req, RUN))

            def run(*args):
                r = subprocess.run([sys.executable, "-I", str(FACTORY / "approval_text.py"), *args, "--plan-meta",
                                    "plan.json"], cwd=d, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                return r.stdout
            run("result", "--request", "request.json", "--pr-json", "pr.json", "--result", "result.md", "--out", "out.md")
            self.assertIn("**Step 1 of 3 is done: Deploy the version page.**", (d / "out.md").read_text())
            self.assertTrue(run("gate-done", "--request", "request.json").startswith("**Step 1 of 3 in production is done on #8:** Deploy"))
            self.assertEqual(run("gate-title", "--gate", "G3"), "The API reaches production\n")

    def test_the_issue_hears_it_in_words(self):
        self.assertEqual(text.gate_done(request("G2"), PLAN),
                         "**Step 2 of 3 in production is done on #8:** Confirm the page by hand. Now the factory carries on "
                         "with the next phase, **Release the API**.")


def commit(sha, message, parents=()):
    return {"sha": sha * 40, "commit": {"message": message, "author": {"name": "A"}}, "parents": [{"sha": p * 40} for p in parents]}


BRIEF = {"summary": "Shows the running version.", "problem": "Nobody could see it.",
         "user_changes": [{"title": "Version page", "weight": "major", "what": "Shows the version.", "why": ""}],
         "risk": {"tier": "low", "why": "Read only.", "items": ["The page is public."], "undo": "Revert it."},
         "verification": [{"what": "The tests", "state": "verified", "note": ""},
                          {"what": "The page in a browser", "state": "not-tested", "note": "No browser."}]}


def merged(brief=None):
    body = "**Shows it.**\n" + (markers.marker("brief", {"v": 1, "head": HEAD, "risk": {"tier": "high", "by": ["The api"]},
                                                          "brief": brief})
                                if brief else "")
    return {**PULL, "body": body, "merge_commit_sha": "c" * 40, "merged": True}


COMPARE = {"total_commits": 4, "ahead_by": 4, "commits": [
    commit("e", "fix: a thing (#5)"), commit("a", "work"),
    commit("c", "Merge pull request #8 from o/x\n\nfeat: version", ("d", "a")),
    commit("f", "Merge pull request #9 from o/y\n\nfix(web): the @menu", ("c", "b"))]}
COMPARE["commits"][2]["parents"][0]["sha"] = "e" * 40


class Releases(unittest.TestCase):
    def release(self, brief):
        return text.release_pr(repo=REPO, pr=merged(brief), own=["a" * 40], compare=COMPARE,
                               branch="release/production", run_url=RUN)

    def test_a_release_pr_says_what_goes_live_and_the_risk(self):
        title, body = self.release(BRIEF)
        self.assertEqual(title, "Release: Show the running `version` (#8)")
        self.assertTrue(body.startswith("**Merging this deploys to production.**\n\nIt releases [#8]"))
        for said in ("Shows the running version", "## The problem\n\nNobody could see it", "**Version page** (major)",
                     "## Risk\n\n**High** by the project's review rules (The api); the agent rated it **Low**: Read only", "The page in a browser", "**Undo:** Revert it", "1. Merge this PR. That is the deploy."):
            self.assertIn(said, body)
        # Everything else merging it deploys, by what it is; its own commits aren't listed as someone else's.
        also = body[body.index("## What else goes live"):body.index("## Risk")]
        self.assertEqual(re.findall(r"^- #([0-9]+): ", also, re.M), ["9", "5"])
        self.assertNotIn("@menu", also)

    def test_without_a_brief_it_points_at_the_pr(self):
        for brief in (None, {"summary": "half of one"}):
            title, body = self.release(brief)
            self.assertIn("What it changes, its risk and how it was verified are in [#8]", body)
            self.assertIn("## What else goes live", body)

    def test_a_deliverable_that_joins_says_the_same(self):
        body = text.release_joined(repo=REPO, pr=merged(BRIEF), run_url=RUN)
        self.assertIn("**This release now carries [#8]", body)
        for said in ("### The problem", "### Risk", "**Undo:** Revert it", "Merging this PR deploys it with the rest."):
            self.assertIn(said, body)

    def test_a_release_gates_pr(self):
        own, others = [commit("a", "work")], [commit("e", "fix: a thing (#5)")]
        title, body = text.release_gate_pr(repo=REPO, pr=PULL, plan_text=PLAN, gate_id="G3", head=HEAD,
                                           branch="release/production", own=own, others=others, total=2, complete=True,
                                           run_url=RUN)
        self.assertEqual(title, "Release: Show the running `version` (#8, step 3 of 3)")
        self.assertIn("This is step 3 of 3 in production: The API reaches production.", body)
        self.assertTrue(body.startswith("**Merging this deploys to production.**"))
        for said in ("## The problem", "**Why now:** the web app needs the new endpoint", "## What else goes live",
                     "**Undo:** redeploy the version before", "Deploying 2 commits now: 1 from #8, and 1 already on `main`"):
            self.assertIn(said, body)
        self.assertNotIn(HEAD[:12], opened(body))


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class InTheWorkflows(fixtures.FakeGhCase):
    """The steps that post each text, run against a fake gh: the readable one, or the plain one with a warning."""

    def stop_at(self, gate_id):
        self.data[f"repos/{REPO}/issues/{PR}/comments"][0]["body"] = gates.marker(
            gates.TRACKER, {"v": 1, "issue": 7, "plan": fixtures.PLAN_PATH, "stopped_at": gate_id})

    def without_the_text(self):
        (self.root / ".github" / "factory" / "approval_text.py").write_text("import sys; sys.exit('no text')\n")

    def test_the_request_on_the_pr_and_the_run_is_the_readable_one(self):
        self.stop_at("G2")
        code, calls, err = self.run_step(whole=True)
        self.assertEqual(code, 0, err)
        posted, page = (self.root / "request-comment.md").read_text(), (self.root / "summary").read_text()
        # A change by hand: the project's operator's, or CD's (factory.json's production.operator).
        self.assertRegex(posted, r"\*\*Step 2 of 3, (a change for [^:*]+|done by you): ")
        self.assertIn(posted.split("\n", 1)[1].strip(), page)
        self.assertNotIn("(attempt 1), PR", page)
        self.assertIn('"digest"', page)

    def test_a_request_that_cant_be_written_well_is_still_asked(self):
        self.without_the_text()
        self.stop_at("G2")
        code, calls, err = self.run_step(whole=True)
        self.assertEqual(code, 0, err)
        self.assertIn("**You run this gate.**", (self.root / "request-comment.md").read_text())
        self.assertIn(f"## Gate G2 (attempt 1), PR #{PR}", (self.root / "summary").read_text())
        self.assertIn("@request-comment.md", self.said(calls))
        # The short form leaves out what has to be true first, so it says where that is.
        self.assertIn("**Read gate G2 in the plan before you approve.**", (self.root / "request-comment.md").read_text())

    def test_the_release_gates_pr_is_the_readable_one_or_the_plain_one(self):
        for plain, title in ((False, f"Release: The thing (#{PR}, step 3 of 3)"), (True, f"Release G3 of #{PR}")):
            with self.subTest(plain=plain):
                if plain:
                    self.without_the_text()
                code, calls, err = self.run_step()
                self.assertEqual(code, 0, err)
                (create,) = [c["call"] for c in calls if c.get("call", [""])[:2] == ["pr", "create"]]
                self.assertEqual(create[create.index("--title") + 1], title)
                self.assertTrue((self.root / "release-pr.md").read_text().startswith("**Merging this deploys"))
                self.assertEqual("into `release/production`: The API reaches production." in self.said(calls), not plain)

    def test_the_result_is_posted_once_and_named_or_plain(self):
        # The report job's own step, for a gate CD rejected: the readable result on the PR and the run's page; a re-run
        # finds it there and posts nothing; and gates.py's result stands in when the readable one can't be built.
        self.stop_at("G2")
        code, calls, err = self.run_step()
        self.assertEqual(code, 0, err)
        rejected = [{"state": "rejected", "environments": [{"name": PRODUCTION}], "user": {"login": "cd"}}]
        asked = json.loads(self.outputs["request"])
        report = fixtures.ReleaseGateRequest.report
        posts = lambda calls: [c for c in calls if c.get("method") == "POST"]
        r, calls = report(self, 1000, rejected, asked)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        result = (self.root / "result.md").read_text()
        self.assertRegex(result, r"### Production result for \[#8\][^\n]*: The thing\n\n\*\*Step 2 of 3 was rejected by you: Confirm by hand")
        self.assertIn(result.split("\n", 1)[1].strip(), (self.root / "summary").read_text())
        self.assertEqual([c["fields"]["body"] for c in posts(calls)], ["@result.md"])
        self.data[f"repos/{REPO}/issues/{PR}/comments"].append(
            {"id": 90, "created_at": "2026-11-05T00:20:00Z", "user": {"id": fixtures.APP, "type": "Bot"}, "body": result})
        r, calls = report(self, 1000, rejected, asked)
        self.assertEqual((r.returncode, posts(calls)), (0, []), r.stdout + r.stderr)
        self.data[f"repos/{REPO}/issues/{PR}/comments"].pop()
        self.without_the_text()
        r, calls = report(self, 1000, rejected, asked)
        self.assertEqual((r.returncode, len(posts(calls))), (0, 1), r.stdout + r.stderr)
        self.assertIn("### Gate G2 (attempt 1)", (self.root / "result.md").read_text())
        self.assertIn("::warning::the result is in its plain form", r.stdout)

    def release_workflow(self, open_pr=None, brief=BRIEF):
        import yaml
        values = render.settings(self.root / ".github" / "factory")
        job = yaml.safe_load(render.render((FACTORY / "templates" / "factory-release-pr.yml").read_text(), values))["jobs"]["open"]
        script = next(s for s in job["steps"] if s.get("name") == "Open or update the release PR")["run"]
        self.data.update({
            f"repos/{REPO}/pulls/{PR}": {**merged(brief), "user": {"login": "app[bot]"}},
            f"repos/{REPO}/branches/release/production": {},
            f"repos/{REPO}/compare/release/production...main": COMPARE,
            f"repos/{REPO}/pulls/{PR}/commits?per_page=100": [{"sha": "a" * 40}],
            f"repos/{REPO}/pulls?state=open&base=release/production&head=o:main": [{"number": open_pr}] if open_pr else []})
        self.data[f"repos/{REPO}/pulls/{PR}"]["body"] += "\n<!-- factory-release v1 -->"
        self.fixture.write_text(json.dumps(self.data))
        self.log.write_text("")
        r = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script], cwd=self.root, capture_output=True, text=True,
                           env={**self.env, "RELEASE": "release/production", "APP_LOGIN": "app[bot]"})
        self.assertEqual(r.returncode, 0, r.stderr)
        return [json.loads(line)["call"] for line in self.log.read_text().splitlines()], r.stdout

    def test_a_finished_deliverables_release_pr(self):
        calls, out = self.release_workflow()
        create = next(c for c in calls if c[:2] == ["pr", "create"])
        self.assertEqual(create[create.index("--title") + 1], "Release: Show the running `version` (#8)")
        self.assertIn("## The problem", (self.root / create[create.index("--body-file") + 1]).read_text())
        self.assertNotIn("::warning::", out)

    def test_a_release_that_joins_an_open_one(self):
        calls, _ = self.release_workflow(open_pr=50)
        self.assertEqual([c[:3] for c in calls], [["pr", "comment", "50"], ["pr", "comment", str(PR)]])
        self.assertIn("**This release now carries [#8]", (self.root / "joined.md").read_text())

    def test_a_release_that_cant_be_described_well_still_opens(self):
        self.without_the_text()
        calls, out = self.release_workflow()
        create = next(c for c in calls if c[:2] == ["pr", "create"])
        self.assertIn("**Merging this deploys.**", (self.root / "body.md").read_text())
        self.assertIn("Release: #8", create[create.index("--title") + 1])
        self.assertIn("::warning::", out)
        self.release_workflow(open_pr=50)
        self.assertIn("Also releases #8", (self.root / "joined.md").read_text())


if __name__ == "__main__":
    unittest.main()
