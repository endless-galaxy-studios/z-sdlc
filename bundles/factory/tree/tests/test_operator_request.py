"""operator_request.py: the project's production operator is asked for a gate's change once, in the repository the project
names, with everything they need to do it; and whatever stops that is said on the PR, never the gate's problem."""

import base64
import contextlib
import io
import json
import pathlib
import re
import subprocess
import sys
import unittest
from unittest import mock

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))
import approval_text as text  # noqa: E402
import gates  # noqa: E402
import markers  # noqa: E402
import operator_request as ask  # noqa: E402

APP, REPO, RUN = 77, "acme/shop", "https://github.com/acme/shop/actions/runs/9"
PLAN = """# D9: Thing

## Approval Brief

### The problem

The report folder is on one machine only (seen in #12 by @someone).

## Overview

### Phase 1: Script

Write it.

### Gate G1: Copy the folder to a second machine

**After:** Phase 1. **Changes production:** yes. A new folder on the second machine.
**What you're approving:** A second copy of the reports. Nobody notices.
**Preconditions:** Nothing is writing to the folder.

**Runbook:**
- [ ] Session: count the files.
  ```
  find /srv/reports -type f | wc -l
  ```
- [ ] Operator: copy it.
  ```
  rsync -a /srv/reports/ backup:/srv/reports/   # see #12
  ```
- [ ] Session: compare the two.

**Report back:** `files`: how many were copied.
**Rollback:** delete the copy.

### Gate G2: Look at it

**Changes production:** no.
**Runbook:**
- [ ] Look.

### Phase 2: Records

Write the result.
"""
OP = {"name": "the platform team", "repo": "acme/hosts", "label": "please", "contact": "", "people": [], "problems": []}
HEAD, DIGEST = "a" * 40, "d" * 64


def request(gate="G1", kind="cd", head=HEAD, digest=DIGEST):
    return {"repo": REPO, "issue": 7, "pr": 8, "gate": gate, "kind": kind, "attempt": 1, "digest": digest, "head": head,
            "plan": "docs/p.md", "plan_blob": "b" * 40, "title": gates.gate(PLAN, gate)["title"], "steps": [], "rollback": []}


class GitHub:
    """Both repositories, as GitHub answers: it drops a label or an assignee it won't take, in silence."""

    def __init__(self):
        self.issues, self.replies, self.writes, self.pr_comments = [], {}, [], []
        self.plan = self.plan_at_head = PLAN
        self.pr = {"number": 8, "title": "feat[D9](ops): copy the reports", "base": {"ref": "main"}, "state": "open",
                   "created_at": "2026-12-20T00:00:00Z", "head": {"sha": HEAD}}
        self.refuse, self.wont_take, self.no_answer = (), set(), False
        self.asks()

    def asks(self, digest=DIGEST, gate="G1"):
        self.pr_comments.append({"user": {"id": APP}, "body": gates.marker(gates.REQUEST, {
            "request": {"attempt": 1, "digest": digest, "gate": gate, "kind": "cd"}, "run_url": RUN}) + "\nThe request."})

    def said(self):
        return [c["body"] for c in self.pr_comments if "factory-operator-request" in c["body"]]

    def __call__(self, token, path, data=None, method=None):
        if any(r in path for r in self.refuse):
            raise ask.NotAsked("GitHub refused it: HTTP 502")
        repo, route = "/".join(path.split("?")[0].split("/")[1:3]), path.split("?")[0].split("/")[3:]
        page = int(path.rsplit("page=", 1)[1]) if "page=" in path else 1
        if repo == REPO and route[0] != "issues":
            words = self.plan if route[:2] == ["git", "blobs"] else self.plan_at_head
            return self.pr if route[0] == "pulls" else {"content": base64.b64encode(words.encode()).decode()}
        if repo == REPO and route[:2] == ["issues", "8"]:
            if data is None:
                return self.pr_comments[100 * (page - 1):100 * page]
            return self.pr_comments.append({"user": {"id": APP}, "body": data["body"]})
        if data is None:
            if route == ["issues"]:
                return list(reversed(self.issues))[100 * (page - 1):100 * page]
            if route[-1] == "comments":
                return self.replies.get(int(route[1]), [])[100 * (page - 1):100 * page]
            return self.issue(route[1])
        self.writes.append("/".join([repo, *route]))
        if route == ["issues"]:
            self.issues.append({"number": 1 + len(self.issues), "state": "open", "user": {"id": APP}, "body": data["body"],
                                "title": data["title"], "created_at": "2026-12-23T00:00:00Z", "assignees": [],
                                "labels": [{"name": n} for n in data["labels"] if n not in self.wont_take]})
            if self.no_answer:
                raise subprocess.TimeoutExpired("gh", 60)
            return self.issues[-1]
        issue = self.issue(route[1])
        if route[-1] == "comments":
            self.replies.setdefault(issue["number"], []).append({"user": {"id": APP}, "body": data["body"]})
        elif route[-1] in ("labels", "assignees"):
            key = {"labels": "name", "assignees": "login"}[route[-1]]
            issue[route[-1]] += [{key: n} for n in data[route[-1]] if n not in self.wont_take]
        else:
            issue.update(data)
        return issue

    def issue(self, number):
        return next(i for i in self.issues if i["number"] == int(number))


class Case(unittest.TestCase):
    def setUp(self):
        self.hub = GitHub()

    def ask(self, op=OP, token="t", run=RUN, does=ask.file, **kw):
        env = {"REQUEST": json.dumps(request(**kw)), "APP_ID": str(APP), "RUN_URL": run, "OPERATOR_TOKEN": token, "GH_TOKEN": "g",
               "READ_TOKEN": "r"}
        with mock.patch.object(ask, "gh", self.hub), mock.patch.object(text, "operator", return_value=op):
            return does(env)

    def reject(self, digest=DIGEST, **kw):
        """CD rejects the request, and the report job has posted that."""
        self.hub.pr_comments.append({"user": {"id": APP}, "body": '<!-- factory-gate-result: {"digest":"' + digest + '"} -->\nx'})
        return self.ask(does=ask.called_off, digest=digest, **kw)

    def not_asked(self, *said, **kw):
        writes = list(self.hub.writes)
        words = self.ask(**kw)
        self.assertTrue(words.startswith(f"**The factory couldn't ask {kw.get('op', OP)['name']} for this step's work:** "), words)
        for s in said:
            self.assertIn(s, words)
        self.assertEqual(self.hub.writes, writes)


class Asking(Case):
    def test_it_asks_once_where_the_project_says_and_links_it(self):
        self.ask()
        (issue,) = self.hub.issues
        self.assertEqual((issue["title"], issue["labels"]), ("Copy the folder to a second machine", [{"name": "please"}]))
        self.assertIn("**The platform team have been asked for this step's work,** in [acme/hosts#1]"
                      "(https://github.com/acme/hosts/issues/1)", self.hub.said()[0])
        # The same request again (a re-run, a retry): nothing, there or here.
        self.ask()
        self.assertEqual((self.hub.writes, len(self.hub.said())), (["acme/hosts/issues"], 1))

    def test_they_get_the_step_whole_and_word_for_word(self):
        odd = ("\n        ssh ops@host sync   \n  Run npm install @acme/tool.\n  ~~~\n  cat > doc <<EOF\n  ````\n- [ ] Session: x"
               "\n  <!-- keep -->\n  EOF\n  ~~~\n")
        self.hub.plan = self.hub.plan_at_head = PLAN.replace("- [ ] Operator: copy it.\n", "- [ ] Operator: copy it.\n" + odd)
        self.ask()
        body, plan = self.hub.issues[0]["body"], self.hub.plan
        gate = plan[plan.index("### Gate G1"):plan.index("### Gate G2")].rstrip("\n")
        self.assertIn(f"`````markdown\n{gate}\n`````\n", body)
        # Round it, whose steps are whose, and nothing that calls anyone or links in their repository.
        self.assertIn("**Do the steps marked `Operator:`.** If none are marked, do the ones it doesn't give to someone else.", body)
        self.assertIn("wait until they say on this issue that it passed", body)
        self.assertIn("[#8](https://github.com/acme/shop/pull/8)", body)
        around = body.replace(gate, "")
        self.assertNotIn("#12 by", around)
        self.assertNotIn("@someone", around)
        self.assertIn("Nothing here approves it.", body)

    def test_it_is_the_gate_and_not_a_heading_like_it(self):
        rehearsed = PLAN.replace("Write it.\n", "Write it.\n\n#### Gate G1: rehearsal\n\nOnly practice.\n")
        self.hub.plan, self.hub.plan_at_head = rehearsed, rehearsed.replace("rsync -a", "rsync -a --delete")
        self.not_asked("different steps for this gate")
        self.hub.plan_at_head = rehearsed
        self.ask()
        self.assertNotIn("Only practice", self.hub.issues[0]["body"])

    def test_a_code_block_that_runs_into_the_next_gate_stops_it(self):
        # A plan here has one: its closing fence is joined to the next line, and G2's request held G3's deploy.
        self.hub.plan = self.hub.plan_at_head = PLAN.replace("# see #12\n  ```\n", "# see #12\n  ``` - [ ]\n")
        self.not_asked("never closes before the next phase or gate starts")
        for gate in ("G1", "G2"):  # CD's own request falls back to its plain text, the swallowed gate's too
            with self.assertRaises(text.Unreadable):
                text.gate_fields(self.hub.plan, gate)
        # The gate parser takes a phase's heading without its colon, so this does too.
        for head in ("### Phase 3 - Look", "### Phase 1b: Look"):
            last = PLAN.replace("### Gate G2: Look at it", head).replace("# see #12\n  ```\n", "# see #12\n  ``` - [ ]\n")
            self.hub.plan = self.hub.plan_at_head = last
            self.not_asked("never closes before the next phase or gate starts")

    def test_the_appendices_it_sends_them_to_come_along(self):
        plan = PLAN.replace("copy it.", "follow Appendix A.") + (
            "\n## Appendix A: The copy\n\nUse the blue cable, then Appendix B.\n\n### Why\n\nIt fits.\n\n## Appendix B: Undoing\n\n"
            "Pull it out.\n\n## Appendix C: Not theirs\n\nNo.\n")
        self.hub.plan, self.hub.plan_at_head = plan, plan + "## Later\n\nWords.\n"
        self.ask()
        body = self.hub.issues[0]["body"]
        self.assertIn("## Appendix A: The copy\n\nUse the blue cable, then Appendix B.\n\n### Why\n\nIt fits.\n", body)
        self.assertIn("## Appendix B: Undoing\n\nPull it out.\n", body)
        self.assertNotIn("Not theirs", body)
        # And a change to one alone is a change to what was approved.
        self.hub.plan_at_head = plan.replace("Pull", "Cut")
        self.not_asked("different steps for this gate")
        self.hub.plan = self.hub.plan_at_head = plan.replace("Appendix B: Undoing", "Undoing")
        self.not_asked("the plan has no Appendix B, which this gate sends its reader to")

    def test_a_changed_request_is_a_comment_on_the_same_issue(self):
        self.ask()
        self.hub.issues[0]["state"] = "closed"
        self.hub.pr["head"]["sha"] = "c" * 40  # the same steps, for another commit
        self.hub.asks("e" * 64)
        self.ask(head="c" * 40, digest="e" * 64)
        self.assertEqual(self.hub.writes[1:], ["acme/hosts/issues/1", "acme/hosts/issues/1/comments"])
        self.assertEqual((len(self.hub.issues), self.hub.issues[0]["state"]), (1, "open"))
        self.assertIn("**This is asked for again, and replaces what was asked before.** If you've done it already", self.hub.replies[1][0]["body"])
        self.assertIn("for `ccccccc`", self.hub.said()[-1])
        self.ask(head="c" * 40, digest="e" * 64)
        self.assertEqual((len(self.hub.writes), len(self.hub.said())), (3, 2))
        # Rejected and asked again at the same commit: they hear of it too, with the run that waits now.
        self.hub.asks("f" * 64)
        self.ask(head="c" * 40, digest="f" * 64)
        self.assertEqual((len(self.hub.replies[1]), len(self.hub.said())), (2, 3))
        # And of another run that waits for the same request.
        self.ask(head="c" * 40, digest="f" * 64, run=RUN + "9")
        self.assertIn(RUN + "9", self.hub.replies[1][2]["body"])

    def test_a_run_that_died_before_saying_so_is_picked_up_without_a_word_to_the_operator(self):
        self.ask()
        self.hub.pr_comments = self.hub.pr_comments[:1]
        self.hub.issues[0]["state"] = "closed"  # they've done it meanwhile
        # Any number of later issues doesn't hide it, nor does somebody's copy of it.
        self.hub.issues += [{"number": 2 + n, "user": {"id": 1}, "body": self.hub.issues[0]["body"], "state": "open",
                             "created_at": "2026-12-24T00:00:00Z"} for n in range(350)]
        self.ask()
        self.assertEqual((self.hub.writes, self.hub.issues[0]["state"]), (["acme/hosts/issues"], "closed"))
        self.assertIn("[acme/hosts#1]", self.hub.said()[0])

    def test_an_opening_github_never_answered_is_found_the_next_time(self):
        self.hub.no_answer = True
        words = self.ask()
        self.assertIn("the request may be in `acme/hosts` all the same. Trying again looks there first", words)
        self.hub.no_answer = False
        self.ask()
        self.assertEqual((len(self.hub.issues), len(self.hub.said())), (1, 2))

    def test_what_github_drops_is_put_on_or_said(self):
        op = {**OP, "repo": "", "people": ["Mona", "octocat"]}
        self.hub.wont_take = {"Mona", "please"}
        said = self.ask(op=op)
        self.assertIn("**GitHub couldn't add the label `please`, Mona** to that issue", said)
        self.assertIn("then add `factory:gate-retry`", said)
        self.assertEqual((self.hub.writes[0], self.hub.issues[0]["assignees"]), ("acme/shop/issues", [{"login": "octocat"}]))
        self.hub.wont_take = set()
        self.assertNotIn("couldn't add", self.ask(op=op))
        self.assertEqual(len(self.hub.issues), 1)


class WhateverStopsIt(Case):
    def test_is_said_once_and_tried_again(self):
        self.hub.refuse = ["acme/hosts/issues"]
        for _ in range(2):
            self.not_asked("HTTP 502", "Add `factory:gate-retry` to try again.")
        self.assertEqual(len(self.hub.said()), 1)
        self.hub.refuse = []
        self.assertIn("have been asked", self.ask())

    def test_each_thing_that_can(self):
        self.not_asked("can't open issues in `acme/hosts`: install it there", token="")
        self.not_asked("needs fixing: `name` is missing", op={**OP, "problems": ["`name` is missing"]})
        self.hub.plan_at_head = PLAN.replace("# see #12", "# see #12 ")
        self.not_asked("different steps for this gate than the one that was approved")
        for words, why in (("ghp_" + "a" * 36, "credential-like"), ("x" * markers.MAX_POST, "longer than a comment")):
            self.hub.plan = self.hub.plan_at_head = PLAN.replace("copy it.", words)
            self.not_asked(why)
        for part in ("contents/", "git/blobs", "pulls/8"):
            self.hub.refuse = [part]
            self.not_asked("HTTP 502")
        said = len(self.hub.said())
        self.not_asked("HTTP 502")
        self.assertEqual(len(self.hub.said()), said, "said once, though the PR couldn't be read")
        self.hub.refuse = []
        self.hub.pr["head"]["sha"] = "f" * 40
        self.not_asked("a newer commit than the one the request is for")

    def test_elsewhere_in_the_plan_is_nothing_to_them(self):
        self.hub.plan_at_head = PLAN.replace("Write it.", "Written.")
        self.assertIn("have been asked", self.ask())

    def test_a_request_that_is_over_asks_nobody(self):
        result = '<!-- factory-gate-result: {"receipt":{"digest":"' + DIGEST + '"}} -->\nRejected.'
        for change in (lambda h: h.pr.update(state="closed"), lambda h: h.asks("e" * 64),
                       lambda h: h.pr_comments.append({"user": {"id": APP}, "body": result})):
            self.setUp()
            change(self.hub)
            self.assertIn("this request is over", self.ask())
            self.assertEqual((self.hub.writes, self.hub.said()), ([], []))
        # Another gate's request, or a person's copy of a result, changes nothing.
        self.setUp()
        self.hub.asks("e" * 64, gate="G2")
        self.hub.pr_comments.append({"user": {"id": 5}, "body": result})
        self.assertIn("have been asked", self.ask())


class CallingItOff(Case):
    NEW = {"head": "c" * 40, "digest": "e" * 64}

    def anew(self, digest, head=HEAD):
        self.hub.pr["head"]["sha"] = head
        self.hub.asks(digest)

    def test_a_rejected_request_is_called_off_where_it_was_asked(self):
        self.ask()
        said = self.reject()
        self.assertEqual(self.hub.writes[1:], ["acme/hosts/issues/1/comments"])
        told = self.hub.replies[1][0]["body"]
        self.assertIn("**Please don't do this: it's off.** The project's owner rejected it.\n", told)
        self.assertIn("[#8](https://github.com/acme/shop/pull/8), production gate G1", told)
        self.assertEqual(said, "**The platform team have been told not to do this step's work,** in [acme/hosts#1]"
                               "(https://github.com/acme/hosts/issues/1), since you rejected it. `factory:gate-retry` asks them again.")
        self.assertIn(said, self.hub.said()[-1])
        # The job again: nothing more, there or here.
        writes, lines = list(self.hub.writes), len(self.hub.said())
        self.assertIn("nothing of this request stands", self.reject())
        self.assertEqual((self.hub.writes, len(self.hub.said())), (writes, lines))
        # Asked for again, they're asked again, and that one can be called off too.
        self.anew("e" * 64)
        self.assertIn("have been asked", self.ask(digest="e" * 64))
        self.assertIn("**This is asked for again", self.hub.replies[1][1]["body"])
        self.reject("e" * 64)
        self.assertIn("it's off", self.hub.replies[1][2]["body"])
        self.assertEqual((len(self.hub.issues), len(self.hub.replies[1])), (1, 3))

    def test_a_newer_request_is_never_called_off_for_an_older_ones_rejection(self):
        self.ask()
        self.anew("e" * 64)
        self.ask(digest="e" * 64)
        writes = list(self.hub.writes)
        self.assertIn("nothing of this request stands", self.reject())
        self.assertEqual(self.hub.writes, writes)

    def test_one_rejected_before_it_was_sent_calls_off_the_one_before_it(self):
        self.ask()
        self.anew(**self.NEW)
        self.reject("e" * 64)  # before its own ask job has looked, which then finds it over
        self.assertIn("this request is over", self.ask(**self.NEW))
        self.assertIn("it's off", self.hub.replies[1][0]["body"])

    def test_nobody_was_asked_so_nobody_is_told(self):
        for kw in ({}, {"token": ""}):
            self.assertIn("nothing of this request stands", self.reject(**kw))
        self.assertEqual((self.hub.writes, self.hub.said()), ([], []))

    def test_one_that_cant_be_sent_calls_off_the_one_before_it(self):
        self.ask()
        self.anew(**self.NEW)
        self.hub.plan_at_head = PLAN.replace("# see #12", "# see #12 ")
        words = self.ask(**self.NEW)
        self.assertIn("different steps for this gate than the one that was approved", words)
        self.assertIn("They've been told that what they were asked before is off, in [acme/hosts#1]", words)
        self.assertIn("**Please don't do this: it's off.** It has been replaced", self.hub.replies[1][0]["body"])
        # Tried again, with the same outcome: they've heard, and so has CD.
        writes, lines = list(self.hub.writes), len(self.hub.said())
        self.ask(**self.NEW)
        self.assertEqual((self.hub.writes, len(self.hub.said())), (writes, lines))
        # Put right, it's sent on the same issue.
        self.hub.plan_at_head = PLAN
        self.assertIn("have been asked", self.ask(**self.NEW))
        self.assertIn("**This is asked for again", self.hub.replies[1][1]["body"])

    def test_a_request_that_stands_is_not_called_off_by_a_try_that_fails(self):
        self.ask()
        self.hub.refuse = ["git/blobs"]
        self.assertNotIn("off", self.ask())
        self.assertNotIn("off", self.ask(token=""))
        self.assertEqual(self.hub.replies, {})

    def test_what_stops_that_is_said_so_somebody_tells_them(self):
        self.ask()
        for refuse, kw, why in ((["acme/hosts/issues"], {}, "HTTP 502"), (["pulls/8"], {}, "GitHub didn't show it this PR"),
                                (["issues/8/comments?"], {}, "GitHub didn't show it this PR"), ([], {"token": ""}, "install it there")):
            with self.subTest(refuse=refuse, **kw):
                self.hub.refuse = refuse
                said = self.reject(**kw)
                self.assertTrue(said.startswith("**The factory couldn't tell the platform team that you rejected this step:** "), said)
                self.assertIn(why, said)
                self.assertIn("They may still do it, so tell them it's off.", said)
        self.hub.refuse = ["acme/hosts/issues"]
        self.anew(**self.NEW)
        for _ in range(2):
            words = self.ask(**self.NEW)
            self.assertIn("**If they were asked for this before, they may still do it.** Tell them it's off", words)
        self.assertEqual(sum("If they were asked for this before" in c for c in self.hub.said()), 1)


class WhoseWork(unittest.TestCase):
    def test_a_gate_that_only_reads_is_never_theirs(self):
        # An inner fence of another length ends nothing, for this or for the request CD reads.
        plan = PLAN.replace("Write it.\n", "Write it.\n\n````\n```\n````\n")
        self.assertTrue(ask.is_theirs(request("G1"), plan))
        self.assertFalse(ask.is_theirs(request("G2"), plan))
        self.assertIn("no", text.gate_fields(plan, "G2")["Changes production"])

    def test_a_gate_that_cant_be_read_goes_on_so_the_pr_hears_why(self):
        broken = PLAN.replace("# see #12\n  ```\n", "# see #12\n  ``` - [ ]\n")
        with mock.patch.object(text, "operator", return_value=OP), mock.patch.object(text, "read_json", return_value=request()), \
                mock.patch.object(text, "read_plan", return_value=broken):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(ask.main(["needed", "--request", "r", "--plan-meta", "p"]), 0)
            self.assertEqual(out.getvalue(), "owner=acme\nname=hosts\n")

    def test_what_the_gate_is_told(self):
        for op, gate, kind, said in (
                (OP, "G1", "cd", "owner=acme\nname=hosts\n"), ({**OP, "repo": "", "people": ["octocat"]}, "G1", "cd", "owner=acme\nname=shop\n"),
                ({**OP, "repo": "nope", "problems": ["x"]}, "G1", "cd", "owner=acme\nname=shop\n"),
                # A gate that only reads, the runner's own, somebody the factory can't ask, and nobody.
                (OP, "G2", "cd", ""), (OP, "G1", "ops", ""), ({**OP, "repo": "", "contact": "#ops"}, "G1", "cd", ""), (None, "G1", "cd", "")):
            with self.subTest(op=op, gate=gate, kind=kind), mock.patch.object(text, "operator", return_value=op), \
                    mock.patch.object(text, "read_json", return_value=request(gate, kind)), \
                    mock.patch.object(text, "read_plan", return_value=PLAN):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(ask.main(["needed", "--request", "r", "--plan-meta", "p"]), 0)
                self.assertEqual(out.getvalue(), said)


class TheWorkflow(unittest.TestCase):
    def test_the_gate_waits_for_none_of_it(self):
        import yaml
        jobs = yaml.safe_load((FACTORY.parent / "workflows" / "factory-gate.yml").read_text())["jobs"]
        job = jobs["ask"]
        self.assertEqual((job["needs"], job["if"], job["continue-on-error"]), ("prepare", "needs.prepare.outputs.ask != ''", True))
        self.assertEqual(jobs["execute"]["needs"], "prepare")
        self.assertNotIn("ask", jobs["report"]["needs"])
        self.assertEqual(job["steps"][-1]["if"], "failure()")
        # Every step before it stops in time for it to speak.
        self.assertLess(sum(s["timeout-minutes"] for s in job["steps"][:-1]), job["timeout-minutes"])
        # Issues, in that one repository.
        token = next(s["with"] for s in job["steps"] if s.get("id") == "there")
        self.assertEqual({k: v for k, v in token.items() if k.startswith("permission-")}, {"permission-issues": "write"})
        self.assertEqual(token["repositories"], "${{ needs.prepare.outputs.ask_name }}")
        # A request that already waits, asked for again, is another try, and links the run whose approval waits.
        build = next(s["run"] for s in jobs["prepare"]["steps"] if s.get("id") == "request")
        standing = build[build.index('if [ "$theirs" = "$digest" ]; then'):]
        self.assertLess(standing.index('ask "$GITHUB_SERVER_URL/$GH_REPO/actions/runs/$id"'), standing.index("exit 0"))
        self.assertIn('ask "$RUN_URL"', standing)

    def test_a_rejection_reaches_the_operator_after_the_result_and_never_in_its_way(self):
        import yaml
        jobs = yaml.safe_load((FACTORY.parent / "workflows" / "factory-gate.yml").read_text())["jobs"]
        job = jobs["call-off"]
        self.assertEqual((job["needs"], job["continue-on-error"]), (["prepare", "ask", "report"], True))
        self.assertEqual(job["if"], "always() && needs.prepare.outputs.ask != '' && needs.report.outputs.rejected == 'true'")
        self.assertEqual(jobs["report"]["outputs"], {"rejected": "${{ steps.result.outputs.rejected }}"})
        (result,) = [s for s in jobs["report"]["steps"] if s.get("id") == "result"]
        # Only CD's own rejection says so, never a run that ended without an answer, whose request still stands.
        branch = result["run"][result["run"].index('if [ "$rejected" != 0 ]; then'):]
        self.assertLess(branch.index('echo "rejected=true"'), branch.index("elif"))
        self.assertEqual(result["run"].count("rejected=true"), 1)
        self.assertEqual(job["env"], jobs["ask"]["env"])
        self.assertEqual(job["steps"][-1]["if"], "failure()")
        self.assertIn("operator_request.py call-off >>", job["steps"][-2]["run"])
        self.assertLess(sum(s["timeout-minutes"] for s in job["steps"][:-1]), job["timeout-minutes"])
        there = [next(s for s in jobs[j]["steps"] if s.get("id") == "there") for j in ("ask", "call-off")]
        self.assertEqual(there[0], there[1])
        self.assertIn("call-off", jobs["drain"]["needs"])


if __name__ == "__main__":
    unittest.main()
