"""The unfinished-work record (unfinished.py): an implement run that stops before its time limit records what it left,
and continue_pr carries on from the PR's head when the newest record for that PR names it."""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import gates  # noqa: E402
import markers  # noqa: E402
import unfinished  # noqa: E402
from test_starts import GH  # noqa: E402

FACTORY = pathlib.Path(__file__).resolve().parents[1]
WORKFLOW = FACTORY.parent / "workflows" / "factory-implement.yml"
APP = json.loads((FACTORY / "factory.json").read_text())["app"]["user_id"]

# A plan with two production gates, and the gate markers gates.pr_state reads, made here: these tests never read the
# project's own production tier or its gate tests (tests/test_gates.py is the incubator's, which the bundle leaves out).
GATED = """# D99: Thing

### Phase 1: Code

Write it.

### Gate G1: Deploy

**Runbook:**
- [ ] deploy it

### Gate G2: Confirm by hand

**Runbook:**
- [ ] check the dashboard

### Phase 2: Records

Write the result.
"""


def gate_comment(cid, at, name, payload):
    """One of the App's gate comments on a PR (gates.py's marker)."""
    return {"id": cid, "created_at": at, "user": {"id": APP, "type": "Bot"}, "body": gates.marker(name, payload) + "\nText."}


def gate_request(gate, pr):
    """A gate request's marker payload, as much of it as pr_state and gate_status read."""
    return {"request": {"gate": gate, "digest": f"{gate}-{pr}", "pr": pr, "kind": "cd"}}


def gate_done(gate, pr):
    """The broker's receipt that gate is done on pr, in its result marker's payload."""
    return {"receipt": {"digest": f"{gate}-{pr}", "pr": pr, "gate": gate, "status": "done"}}


def gates_passed(pr, upto=2):
    """The PR's comments for its gates G1..G<upto> asked for and done."""
    out = []
    for n, gate in enumerate(("G1", "G2")[:upto]):
        out += [gate_comment(10 + 2 * n, f"2026-10-10T1{n}:01:00Z", gates.REQUEST, gate_request(gate, pr)),
                gate_comment(11 + 2 * n, f"2026-10-10T1{n}:30:00Z", gates.RESULT, gate_done(gate, pr))]
    return out
HEAD, MOVED = "a" * 40, "b" * 40
LEFT = "Unfinished: phase 3 of 4 (the export) is left; phases 1 and 2 are committed."


def result(status="unfinished", left=LEFT):
    return {"status": status, "reason": left, "title": "Fix it", "brief": {},
            "findings": [{"severity": "minor", "summary": "An open minor finding", "location": "a.py"}],
            "add_ons": [], "follow_ups": [], "questions": [], "gate": None}


def escalated(summary):
    return {**result(status="escalated", left="A decision for you."),
            "findings": [{"severity": "major", "summary": summary, "location": "b.py"}]}


def prose(body):
    """A comment without its leading markers."""
    lines = body.split("\n")
    return "\n".join(lines[len(markers.leading(body)):])


def by_app(body, user_id=APP):
    return {"id": 1, "user": {"id": user_id, "type": "Bot"}, "body": body}


def record_comment(pr=45, head=HEAD, left=LEFT, user_id=APP, **more):
    line = markers.marker("unfinished", {"v": 1, "pr": pr, "head": head, "run": 9, "left": left, **more})
    return by_app(f"{line}\n**Unfinished:** ...", user_id)


class Record(unittest.TestCase):
    def test_an_unfinished_stop_is_its_status_and_what_is_left_its_reason(self):
        self.assertEqual(unfinished.left(result()), LEFT)
        self.assertEqual(unfinished.left(result(left="  the export  ")), "the export")
        for status in ("done", "escalated", "awaiting-approval"):
            self.assertIsNone(unfinished.left(result(status=status)))
        # A question stop's reason is its record's left (CD, 2026-12-22: a question after committed work keeps it).
        self.assertEqual(unfinished.left(result(status="needs-input")), LEFT)
        for empty in ("", "   ", None):
            self.assertIsNone(unfinished.left(result(left=empty)))

    def test_the_record_carries_the_pr_its_head_the_run_and_what_is_left(self):
        self.assertEqual(unfinished.record(result(), 45, HEAD, 9), {"v": 1, "pr": 45, "head": HEAD, "run": 9, "left": LEFT})
        self.assertIsNone(unfinished.record(result(status="done"), 45, HEAD, 9))
        for pr, head, run in ((0, HEAD, 9), (45, "abc", 9), (45, "", 9), (45, HEAD, 0)):
            with self.subTest(pr=pr, head=head, run=run), self.assertRaises(ValueError):
                unfinished.record(result(), pr, head, run)

    def test_the_record_carries_what_a_later_run_needs(self):
        plan = "docs/current_work/planning/d12_export_plan.md"
        self.assertEqual(unfinished.record(result(), 45, HEAD, 9, plan),
                         {"v": 1, "pr": 45, "head": HEAD, "run": 9, "left": LEFT, "plan": plan})
        for bad in ("docs/x.md", plan + "\n"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                unfinished.record(result(), 45, HEAD, 9, bad)
        # A record whose plan isn't one implement takes reads as no record.
        line = markers.marker("unfinished", {"v": 1, "pr": 45, "head": HEAD, "run": 9, "left": LEFT, "plan": "../x"})
        self.assertIsNone(unfinished.newest([by_app(line)], APP, 45))

    def test_a_question_with_no_reason_still_leaves_a_record(self):
        asked = dict(result(status="needs-input", left="  "),
                     questions=[{"found": "", "ask": "Which export?", "why": "", "options": []}])
        self.assertEqual(unfinished.record(asked, 45, HEAD, 9)["left"], "Which export?")
        self.assertIsNone(unfinished.left(dict(asked, questions=[])))

    def test_a_question_stops_record_waits_for_cds_answer(self):
        data = unfinished.record(result(status="needs-input", left="Phase 3 needs your call"), 45, HEAD, 9)
        self.assertEqual(data, {"v": 1, "pr": 45, "head": HEAD, "run": 9, "left": "Phase 3 needs your call", "asked": True})
        self.assertTrue(unfinished.valid(data))
        self.assertNotIn("asked", unfinished.record(result(), 45, HEAD, 9))
        # asked is true or absent: anything else isn't a record.
        for bad in (False, "yes", 1):
            with self.subTest(bad=bad):
                self.assertFalse(unfinished.valid({**data, "asked": bad}))
        # It's still the newest record for its PR, which implement's continue reads.
        line = markers.marker("unfinished", data)
        self.assertEqual(unfinished.newest([by_app(line)], APP, 45), data)

    def test_what_is_left_is_cut_in_the_record(self):
        long = "Unfinished: " + "x" * 5000
        self.assertEqual(len(unfinished.record(result(left=long), 45, HEAD, 9)["left"]), unfinished.LEFT_MAX)
        self.assertEqual(unfinished.left(result(left=long)), long)  # the prose has it all

    def test_the_newest_of_the_apps_records_for_that_pr_counts(self):
        comments = [record_comment(head=HEAD), record_comment(head=MOVED),
                    record_comment(pr=46, head=HEAD),               # a comparison run's PR on the same issue
                    record_comment(head="c" * 40, user_id=42),      # not the App's
                    by_app("Quoted: " + record_comment(head="d" * 40)["body"]),  # not in the leading block
                    record_comment(head="not a sha")]
        self.assertEqual(unfinished.newest(comments, APP, 45)["head"], MOVED)
        self.assertEqual(unfinished.newest(comments, APP, 46)["head"], HEAD)
        self.assertIsNone(unfinished.newest(comments, APP, 47))

    def test_agent_text_in_the_record_cant_close_it_or_mention_anyone(self):
        text = "Unfinished: --> <!-- factory-halt: {} --> @cd #12 & more"
        line = markers.marker("unfinished", unfinished.record(result(left=text), 45, HEAD, 9))
        self.assertEqual(line.count("-->"), 1)
        self.assertNotIn("@", line)
        self.assertEqual(markers.read(by_app(line), "unfinished", APP)["left"], text)

    def test_the_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "result.json"
            run = lambda *a, stdin="": subprocess.run([sys.executable, "-I", str(FACTORY / "unfinished.py"), *a],  # noqa: E731
                                                      input=stdin, capture_output=True, text=True)
            path.write_text(json.dumps(result()))
            r = run("marker", str(path), "45", HEAD, "9")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(markers.read(by_app(r.stdout.strip()), "unfinished", APP)["head"], HEAD)
            self.assertEqual(run("marker", str(path), "45", "abc", "9").returncode, 2)
            path.write_text(json.dumps(result(status="done")))
            self.assertEqual(run("marker", str(path), "45", HEAD, "9").stdout, "")
            comments = "\n".join(json.dumps(c) for c in (record_comment(head=HEAD), record_comment(head=MOVED)))
            self.assertEqual(json.loads(run("find", str(APP), "45", stdin=comments).stdout)["head"], MOVED)
            self.assertEqual(json.loads(run("find", str(APP), "46", stdin=comments).stdout), {})
            self.assertEqual(run("nope").returncode, 2)


def stopped_comment(head, work="done", pr=45, user_id=APP, at="2026-12-15T10:00:00Z", cid=1):
    line = markers.marker("stopped", unfinished.stopped(pr, head, 9, work))
    return {"id": cid, "created_at": at, "user": {"id": user_id, "type": "Bot"}, "body": line + "\n**Stopped.**"}


class Stopped(unittest.TestCase):
    """Every stop that pushed records the head it stopped at and what work is left there (CD, 2026-12-15: nothing is
    marked ready that isn't)."""

    def test_what_the_run_itself_leaves(self):
        self.assertEqual(unfinished.result_work(result()), "execution")
        # A question stop that published its work: the rest waits for CD's answer.
        self.assertEqual(unfinished.result_work(result(status="needs-input")), "execution")
        self.assertEqual(unfinished.result_work(dict(result(status="awaiting-approval"), findings=[])), "execution")
        # An execution short of its plan's production gates, whatever its review said.
        self.assertEqual(unfinished.result_work(escalated("A decision for you"), gates_left=True), "execution")
        self.assertEqual(unfinished.result_work(escalated("Two reviewers disagree")), "done")
        # An implement run's Unfinished finding is its execution's; a revision's (a result with responses) its own.
        self.assertEqual(unfinished.result_work(escalated("Unfinished: phase 3")), "execution")
        self.assertEqual(unfinished.result_work({**escalated("Unfinished: request 2 is left"), "responses": []}),
                         "revision")
        self.assertEqual(unfinished.result_work(dict(result(status="done"), findings=[])), "done")
        with self.assertRaises(ValueError):
            unfinished.stopped(45, "abc", 9, "done")
        with self.assertRaises(ValueError):
            unfinished.stopped(45, HEAD, 9, True)

    def test_what_a_revision_carries_on(self):
        # An execution's work left at the head a revision or resolve started from stays: neither finishes it. A
        # revision out of time kept CD's requests for the next revision (reply_state.py's kept), which takes every
        # one: its own result decides that part. A resolve answers none, so it stays.
        self.assertEqual(unfinished.carried("done", "execution"), "execution")
        self.assertEqual(unfinished.carried("done", "revision"), "done")
        self.assertEqual(unfinished.carried("execution", "revision"), "execution")
        self.assertEqual(unfinished.carried("done", "revision", resolve=True), "revision")
        self.assertEqual(unfinished.carried("done", "execution", resolve=True), "execution")
        # A revision out of time on top of execution work: the execution's work stays at its head (the kept requests
        # are the ledger's), and the revision that answers them leaves it there.
        self.assertEqual(unfinished.carried("revision", "execution"), "execution")
        self.assertEqual(unfinished.carried("done", "execution"), "execution")
        self.assertEqual(unfinished.carried("revision", "done"), "revision")
        self.assertEqual(unfinished.carried("done", "done"), "done")
        for base in ("unrecorded", "unknown", ""):
            self.assertEqual(unfinished.carried("done", base), "done")

    def test_the_heads_own_record_decides(self):
        comments = [stopped_comment(HEAD, "execution", at="2026-12-15T10:00:00Z", cid=1),
                    stopped_comment(MOVED, "done", at="2026-12-15T11:00:00Z", cid=2)]
        self.assertEqual(unfinished.head_state(comments, APP, 45, HEAD), "execution")
        self.assertEqual(unfinished.head_state(comments, APP, 45, MOVED), "done")
        # Another PR's, or not the App's, never counts.
        self.assertEqual(unfinished.head_state([stopped_comment(HEAD, "execution", pr=46)], APP, 45, HEAD), "unknown")
        self.assertEqual(unfinished.head_state([stopped_comment(HEAD, "execution", user_id=42)], APP, 45, HEAD),
                         "unknown")

    def test_a_revisions_unfinished_work_and_the_next_revision(self):
        # A revision out of time leaves revision work at its head. The next revision, which takes the requests it kept,
        # records its own: done clears it. CD's kept requests themselves are the ledger's (reply_state.py's kept),
        # which carry-on reads first.
        timed_out = stopped_comment(HEAD, "revision", at="2026-12-15T10:00:00Z", cid=1)
        self.assertEqual(unfinished.head_state([timed_out], APP, 45, HEAD), "revision")
        # A push past it no stop covers is unrecorded (parked), whatever settled its requests: only execution work
        # carries past a head with no record.
        self.assertEqual(unfinished.head_state([timed_out], APP, 45, MOVED), "unrecorded")
        later = stopped_comment(MOVED, "done", at="2026-12-15T11:00:00Z", cid=2)
        self.assertEqual(unfinished.head_state([timed_out, later], APP, 45, MOVED), "done")
        # Execution work outranks it in a run's own result (the kept requests are the ledger's): a revision out of time
        # with gates still to pass records the execution's.
        self.assertEqual(unfinished.result_work({**escalated("Unfinished: request 2 is left"), "responses": []},
                                                gates_left=True), "execution")
        # Only the time budget's stop counts: escalated, with a major finding. A finished run's minor finding that
        # happens to start "Unfinished" is no stop.
        minor = {"status": "done", "responses": [],
                 "findings": [{"severity": "minor", "location": "a.py", "summary": "Unfinished tooltip text"}]}
        self.assertEqual(unfinished.result_work(minor), "done")
        self.assertEqual(unfinished.result_work({**minor, "status": "escalated"}), "done")

    def test_a_head_that_moved_past_unfinished_work_with_no_record_is_unfinished(self):
        # The bug: a run carried the work on and stopped escalated, moving the head past the unfinished record. Without
        # its own record nothing says that head's work is done, so it isn't marked ready.
        old = dict(record_comment(head=HEAD), created_at="2026-12-15T09:00:00Z")
        self.assertEqual(unfinished.head_state([old], APP, 45, HEAD), "execution")
        self.assertEqual(unfinished.head_state([old], APP, 45, MOVED), "execution")
        # With its record, the moved head is what that run says.
        done = stopped_comment(MOVED, "done", at="2026-12-15T12:00:00Z", cid=3)
        self.assertEqual(unfinished.head_state([old, done], APP, 45, MOVED), "done")
        # A push no stop covers (a writer that never reported, CD's own push): unrecorded, which isn't marked ready.
        self.assertEqual(unfinished.head_state([old, done], APP, 45, "c" * 40), "unrecorded")
        # A PR with no stop record at all (one from before these records): unknown, read as before.
        self.assertEqual(unfinished.head_state([], APP, 45, HEAD), "unknown")

    def test_the_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "result.json"
            run = lambda *a, stdin="": subprocess.run([sys.executable, "-I", str(FACTORY / "unfinished.py"), *a],  # noqa: E731
                                                      input=stdin, capture_output=True, text=True)
            path.write_text(json.dumps(dict(result(status="done"), findings=[])))
            r = run("stopped", str(path), "45", HEAD, "9")
            # Finished clean: ready, so factory-ci.yml hands it over once CI passes.
            self.assertEqual(markers.read(by_app(r.stdout.strip()), "stopped", APP),
                             {"v": 1, "pr": 45, "head": HEAD, "run": 9, "work": "done", "ready": True})
            # A revision of a head with execution work left carries it on to the head it pushes; gates still to pass
            # are execution work too.
            r = run("stopped", str(path), "45", MOVED, "9", "--base", "execution")
            self.assertEqual(markers.read(by_app(r.stdout.strip()), "stopped", APP)["work"], "execution")
            r = run("stopped", str(path), "45", MOVED, "9", "--gates-left")
            self.assertEqual(markers.read(by_app(r.stdout.strip()), "stopped", APP)["work"], "execution")
            self.assertEqual(run("stopped", str(path), "45", MOVED, "9", "--base", "maybe").returncode, 2)
            comments = json.dumps(stopped_comment(HEAD, "execution"))
            self.assertEqual(run("head-state", str(APP), "45", HEAD, stdin=comments).stdout.strip(), "execution")
            self.assertEqual(run("head-state", str(APP), "45", MOVED, stdin=comments).stdout.strip(), "execution")
            self.assertEqual(run("head-state", str(APP), "45", "xyz", stdin=comments).returncode, 2)

    def test_gates_left(self):
        # The plan's gates against the gate results on the PR (gates.py), as revise's gate reads its next gate.
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(unfinished.production_tier(tmp))
            (pathlib.Path(tmp) / "production").mkdir()
            (pathlib.Path(tmp) / "production" / "ops.json").write_text("{}")
            self.assertTrue(unfinished.production_tier(tmp))
        self.assertTrue(unfinished.gates_left(GATED, [], APP, 8))
        self.assertTrue(unfinished.gates_left(GATED, gates_passed(8, upto=1), APP, 8))  # G2 still to pass
        self.assertFalse(unfinished.gates_left(GATED, gates_passed(8), APP, 8))
        self.assertTrue(unfinished.gates_left(GATED, gates_passed(8), APP, 9))  # another PR's results
        self.assertFalse(unfinished.gates_left("# A plan\n\n### Phase 1: Code\n\nWrite it.\n", [], APP, 8))
        self.assertTrue(unfinished.gates_left("### Gate G2: out of order\n", [], APP, 8))  # unreadable gates


def prepare_step():
    return [s for s in yaml.safe_load(WORKFLOW.read_text())["jobs"]["implement"]["steps"] if s.get("id") == "prepare"][0]


def continue_block():
    """The prepare step's continue_pr block, from its check to the prompt, as the step runs it (set -e, its trap): the
    rest of the step needs the runner. budget, skill and userdata stand in for what the step sets before it."""
    run = prepare_step()["run"]
    start = run.index('continued=""\n')
    end = run.index('"$CHECKS/agent_job.sh" services\n')
    trap = run[run.index("trap "):].split("\n", 1)[0]
    return f"set -euo pipefail\n{trap}\nbudget=BUDGET skill=sdlc-lite-execute userdata=USERDATA\n" + run[start:end]


# The frozen copies the block runs from ($CHECKS): unfinished.py and markers.py as they are, the rest stand-ins.
BRANCH_STUB = '#!/bin/sh\necho "$@" >> "$STUB_LOG"\n'
# agent_job.sh: the open-work snapshot (open_work.py, D7), which a continued PR takes without the claim check.
AGENT_JOB_STUB = '#!/bin/sh\necho "$@" >> "$AGENT_JOB_LOG"\n'
GATES_STUB = """#!/usr/bin/env python3
import json, os, sys
out = sys.argv[sys.argv.index("--out") + 1]
open(out, "w").write(json.dumps({"plan": None, "gates": json.loads(os.environ.get("FAKE_GATES", "[]"))}))
"""
# report_back.py: CD's replies, which its own tests cover (test_report_back.py); here, what it was asked for.
REPORT_BACK_STUB = """#!/usr/bin/env python3
import json, sys
print(json.dumps([{"author": "cd", "created_at": "2026-12-22T10:00:00Z", "on": 45, "body": " ".join(sys.argv[1:])}]))
"""


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class Continue(unittest.TestCase):
    """The continue check: from the newest record's head for this PR, or (an execution) the last done gate's."""

    PLAN = "docs/current_work/sdlc-lite/d7_fix_plan.md"

    def carry_on(self, comments, pr_head=HEAD, plan="", gates=(), pr_ref="factory/7-impl", real_gates=False,
                 production=True, claim="321"):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            checks = root / "checks"
            checks.mkdir()
            for name in ("unfinished.py", "markers.py", "json_lines.py"):
                shutil.copy(FACTORY / name, checks / name)
            if real_gates:
                # The frozen copies as agent_job.sh freeze lays them out: gates.py reads the settings beside it.
                for f in [*FACTORY.glob("*.py"), FACTORY / "factory.json", FACTORY / "defaults.json"]:
                    shutil.copy(f, checks / f.name)
            for name, text in (("factory_branch.sh", BRANCH_STUB), ("gates.py", GATES_STUB), ("report_back.py", REPORT_BACK_STUB),
                               ("agent_job.sh", AGENT_JOB_STUB)):
                if not (real_gates and name == "gates.py"):
                    (checks / name).write_text(text)
                    (checks / name).chmod(0o755)
            prod = root / ".github" / "factory" / "production"
            prod.mkdir(parents=True)
            # A production tier with an empty catalog: a project's own production/ isn't the bundle's, so the test
            # never reads one. Without it, a project with no production tier.
            if production:
                (prod / "ops.json").write_text('{"operations": {}}\n')
            (root / "bin").mkdir()
            (root / "bin" / "gh").write_text(GH)
            (root / "bin" / "gh").chmod(0o755)
            data = {"repos/o/r/pulls/45": {"number": 45, "state": "open", "body": "", "head": {"ref": pr_ref, "sha": pr_head,
                                                                      "repo": {"full_name": "o/r"}},
                                           "user": {"id": APP}},
                    "repos/o/r/issues/7/comments": comments, "repos/o/r/issues/45/comments": []}
            (root / "fixture.json").write_text(json.dumps(data))
            for name in ("gh.log", "stub.log", "agent-job.log", "output", "env"):
                (root / name).write_text("")
            (root / "tmp").mkdir()
            env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "GH_TOKEN": "t",
                   "FAKE_GH_FIXTURE": str(root / "fixture.json"), "FAKE_GH_LOG": str(root / "gh.log"),
                   "STUB_LOG": str(root / "stub.log"), "AGENT_JOB_LOG": str(root / "agent-job.log"), "GITHUB_OUTPUT": str(root / "output"), "RUNNER_TEMP": str(root / "tmp"),
                   "CHECKS": str(checks), "GITHUB_REPOSITORY": "o/r", "BRANCH": "factory/7-impl", "ISSUE_NUMBER": "7",
                   "CONTINUE_PR": "45", "PLAN": plan, "FAKE_GATES": json.dumps(list(gates)), "REPLY_CLAIM": claim,
                   "GITHUB_ENV": str(root / "env"), "GITHUB_WORKSPACE": str(root)}
            r = subprocess.run(["bash", "--noprofile", "--norc", "-c", continue_block()], env=env, cwd=root,
                               capture_output=True, text=True)
            # The step's outputs, and what it sets for later steps (FACTORY_PROMPT).
            outputs = dict(line.split("=", 1) for line in [*(root / "output").read_text().splitlines(),
                                                            *(root / "env").read_text().splitlines()])
            files = {p.name: json.loads(p.read_text()) for p in (root / ".factory").glob("*.json")} \
                if (root / ".factory").is_dir() else {}
            self.agent_job = (root / "agent-job.log").read_text().splitlines()
            return r, outputs, files, (root / "stub.log").read_text().splitlines()

    def test_a_fix_carries_on_from_the_records_head(self):
        r, outputs, files, calls = self.carry_on([record_comment(head=MOVED), record_comment(head=HEAD)])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(outputs["base"], HEAD)
        prompt = outputs["FACTORY_PROMPT"]
        self.assertIn("Headless restart after an unfinished stop", prompt)
        self.assertTrue(prompt.startswith("/sdlc-implement "), prompt)
        self.assertIn("and this fix's draft PR is #45.", prompt)
        self.assertNotIn("gate-results.json", prompt)
        self.assertIn("The brief describes the whole PR, all the work so far. USERDATA BUDGET", prompt)
        self.assertIn("never redo a finished one", prompt)
        self.assertEqual(files, {"unfinished.json": {"pr": 45, "head": HEAD, "run": 9, "left": LEFT}})
        self.assertEqual(calls, [f"check factory/7-impl {HEAD} code", f"switch {HEAD}"])
        # The snapshot, with no claim check: the PR carries its own effort on.
        self.assertEqual(self.agent_job, ["open-work"])

    def test_a_push_since_the_record_is_refused(self):
        # The PR moved on after the record (a continued run that pushed and then finished, or a person's push).
        r, outputs, files, calls = self.carry_on([record_comment(head=HEAD)], pr_head=MOVED)
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"PR #45 is at {MOVED}, where no gate finished and no run stopped unfinished", r.stdout)
        self.assertNotIn(f"switch {MOVED}", calls)

    def test_only_the_apps_record_for_this_pr_counts(self):
        for comments in ([record_comment(head=HEAD, user_id=42)], [record_comment(pr=46, head=HEAD)], []):
            with self.subTest(comments=comments):
                r, *_ = self.carry_on(comments)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_an_execution_carries_on_after_a_gate_as_before(self):
        r, outputs, files, _ = self.carry_on([], plan=self.PLAN, gates=[{"status": "done", "head": HEAD}])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Headless restart after a production gate", outputs["FACTORY_PROMPT"])
        self.assertEqual(set(files), {"gate-results.json"})

    def test_an_execution_carries_on_from_a_record_with_its_gate_results(self):
        # Stopped unfinished before its first gate: no gate results yet, and the record's head is the PR's.
        r, outputs, files, _ = self.carry_on([record_comment(head=HEAD, plan=self.PLAN)], plan=self.PLAN, real_gates=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Headless restart after an unfinished stop", outputs["FACTORY_PROMPT"])
        self.assertIn("and this deliverable's draft PR is #45.", outputs["FACTORY_PROMPT"])
        self.assertIn(".factory/gate-results.json (none before the first gate). Read what is committed", outputs["FACTORY_PROMPT"])
        self.assertEqual(files["gate-results.json"], {"plan": None, "gates": [], "cd_comments": [
            {"author": "cd", "created_at": "2026-12-22T10:00:00Z", "on": 45, "body": "replies 7 45"}]})
        self.assertEqual(files["unfinished.json"]["head"], HEAD)

    def test_cds_answer_carries_on_a_question_stops_record(self):
        # The question stop published its work (CD, 2026-12-22): its asked record at the PR's head is continued, and
        # the restart says CD answered, where the answer is, and to carry on from the step the question was about.
        rec = record_comment(head=HEAD, plan=self.PLAN, left="Phase 3 needs your call", asked=True)
        r, outputs, files, _ = self.carry_on([rec], plan=self.PLAN, real_gates=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        prompt = outputs["FACTORY_PROMPT"]
        self.assertIn("Headless restart after your question: the earlier run stopped to ask CD something, and CD's answer "
                      "restarted this run (the issue context's claimed field holds the reply, and answers the picks of the "
                      "options). this deliverable's draft PR is #45.", prompt)
        self.assertIn("carry on from the step the question was about, as CD's answer says: never redo a finished one", prompt)
        self.assertNotIn("its time budget, or CD's factory:pause", prompt)
        self.assertEqual(files["unfinished.json"], {"pr": 45, "head": HEAD, "run": 9, "left": "Phase 3 needs your call"})

    def test_a_question_stops_record_needs_cds_answer(self):
        # Re-running a continue with no claim (no reply restarted it) never goes on as if CD had answered.
        rec = record_comment(head=HEAD, plan=self.PLAN, left="Phase 3 needs your call", asked=True)
        r, outputs, files, _ = self.carry_on([rec], plan=self.PLAN, real_gates=True, claim="")
        self.assertEqual(r.returncode, 1)
        self.assertIn("PR #45 waits for CD's answer to the question its run asked", r.stdout)
        self.assertNotIn("FACTORY_PROMPT", outputs)

    def test_an_execution_carries_on_in_a_project_without_the_production_tier(self):
        # No production/ops.json (the production tier is its own bundle): no gates to read, and the continue goes on.
        r, outputs, files, _ = self.carry_on([record_comment(head=HEAD, plan=self.PLAN)], plan=self.PLAN, real_gates=True,
                                             production=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Headless restart after an unfinished stop", outputs["FACTORY_PROMPT"])
        self.assertEqual(files["gate-results.json"]["gates"], [])

    def test_a_record_is_carried_on_with_its_own_plan(self):
        # An advisor comparison's record (from before it was retired) is carried on by nothing.
        for record, plan in (({}, self.PLAN), ({"plan": self.PLAN}, ""), ({"advisor": "opus"}, "")):
            with self.subTest(record=record, plan=plan):
                r, *_ = self.carry_on([record_comment(head=HEAD, **record)], plan=plan)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("was another plan's run, or an advisor comparison's", r.stdout)

    def test_a_gate_that_ran_on_another_head_doesnt_count(self):
        r, *_ = self.carry_on([], plan=self.PLAN, gates=[{"status": "done", "head": MOVED}])
        self.assertEqual(r.returncode, 1)

    def test_a_pr_that_isnt_the_issues_is_refused(self):
        r, *_ = self.carry_on([record_comment(head=HEAD)], pr_ref="factory/8-impl")
        self.assertEqual(r.returncode, 1)
        self.assertIn("PR #45 isn't this issue's open factory PR", r.stdout)


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class RestartPrompt(unittest.TestCase):
    """A failed substitution in the prepare step must name the command that failed."""

    def test_a_command_that_fails_without_a_word_is_named(self):
        run = prepare_step()["run"]
        trap = run[run.index("trap "):].split("\n", 1)[0]
        self.assertLess(run.index(trap), run.index("budget="))
        r = subprocess.run(["bash", "--noprofile", "--norc", "-c", f'set -euo pipefail\n{trap}\nx="$(false)"\necho never'],
                           capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (1, '::error::preparing failed at: x="$(false)"\n'))


def report_step():
    return [s for s in yaml.safe_load(WORKFLOW.read_text())["jobs"]["writer"]["steps"] if s.get("name") == "Comment and label"][0]


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class Report(unittest.TestCase):
    def comment(self, res, plan="", continue_pr="", paused="", knowledge=None, fixture=None, tier=None,
                pr_url="https://github.com/o/r/pull/45", bundle="yes", checked=None):
        """The report step's comment. tier: whether the copy has the production tier (its operations catalog);
        None leaves it as the project has it."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            shutil.copytree(FACTORY, root / ".github" / "factory", ignore=shutil.ignore_patterns("tests", "__pycache__"))
            ops = root / ".github" / "factory" / "production" / "ops.json"
            if tier is True and not ops.exists():
                ops.parent.mkdir(exist_ok=True)
                ops.write_text("{}")
            elif tier is False and ops.exists():
                ops.unlink()
            (root / "bin").mkdir()
            (root / "bin" / "gh").write_text(GH)
            (root / "bin" / "gh").chmod(0o755)
            (root / "fixture.json").write_text(json.dumps({"issue": {"labels": [], "state": "OPEN"},
                                                           "repos/o/r/issues/7": {"labels": []}, **(fixture or {})}))
            (root / "gh.log").write_text("")
            (root / "temp").mkdir()
            if checked:
                (root / "temp" / "result.json").write_text(json.dumps(checked))
            env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "GH_TOKEN": "t", "READ_TOKEN": "t",
                   "GH_REPO": "o/r", "FAKE_GH_FIXTURE": str(root / "fixture.json"), "FAKE_GH_LOG": str(root / "gh.log"),
                   "GITHUB_STEP_SUMMARY": str(root / "summary"), "RESULT": json.dumps(res),
                   "RUNNER_TEMP": str(root / "temp"),
                   "PR_URL": pr_url, "PUBLISHED_HEAD": HEAD if pr_url else "", "FOCUS": "", "PLAN": plan, "BUNDLE": bundle,
                   "DEFAULT_BRANCH": "main", "RUN_ID": "9", "ISSUE_NUMBER": "7", "RUN_URL": "https://run",
                   "CONTINUE_PR": continue_pr, "PAUSED": paused}
            if knowledge is not None:
                env["KNOWLEDGE"] = knowledge
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", report_step()["run"]],
                               env=env, cwd=root, capture_output=True, text=True)
            body = (root / "comment.md").read_text() if (root / "comment.md").exists() else ""
            return r, body

    def test_the_comment_names_the_commits_as_published(self):
        # The check step's copy of the result, renamed when the commits moved, is what the comment is made from.
        old, new = result(left="Finish what f44ca35c started."), result(left="Finish what f62ddb86 started.")
        for checked, said in ((None, "f44ca35c"), (new, "f62ddb86")):
            r, body = self.comment(old, plan=Continue.PLAN, checked=checked)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn(f"Finish what {said} started.", body)
            self.assertEqual(body.count("f44ca35c") > 0, checked is None)

    def test_an_unfinished_stop_leads_with_its_record_and_says_how_to_carry_on(self):
        r, body = self.comment(result(left=LEFT + " See @cd and #12."), plan=Continue.PLAN)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        first = body.splitlines()[0]
        self.assertEqual(markers.read(by_app(first), "unfinished", APP),
                         {"v": 1, "pr": 45, "head": HEAD, "run": 9, "left": LEFT + " See @cd and #12.", "plan": Continue.PLAN})
        self.assertIn("**Unfinished:** https://github.com/o/r/pull/45 holds the work so far.", body)
        self.assertNotIn("@cd", body.split("\n", 1)[1])  # the prose is cleaned
        self.assertIn(f"-f issue_number=7 -f continue_pr=45 -f plan={Continue.PLAN}`", body)

    def test_a_continued_run_that_stops_with_findings_says_so(self):
        r, body = self.comment(escalated("Two reviewers disagree on the cache."), continue_pr="45")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(prose(body).startswith("**Stopped with open findings on** https://github.com/o/r/pull/45"), body)
        # Its head's stop record: findings open, but no work left there.
        self.assertEqual(markers.read(by_app(body), "stopped", APP),
                         {"v": 1, "pr": 45, "head": HEAD, "run": 9, "work": "done"})

    def test_an_escalated_stop_offers_carry_on_only_with_no_work_left(self):
        # Nothing is marked ready that isn't, and CD never says a thing twice (CD, 2026-12-15): carry-on refuses a head
        # with work left, so its stop never offers it.
        _, done = self.comment(escalated("Two reviewers disagree on the cache."))
        self.assertIn("say to carry on and the factory marks the PR ready for review", done)
        r, left = self.comment(escalated("Unfinished: the export is left"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(markers.read(by_app(left), "stopped", APP)["work"], "execution")
        self.assertNotIn("carry on and the factory marks", left)
        self.assertIn("Work is still left at this head", left)
        self.assertIn("**What ends the wait:** your reply, here or on the PR. Say what to change", left)
        # An execution whose plan or gate results can't be read: gates count as left, so carry-on won't mark it ready,
        # and the comment says why: what it couldn't read, not that work is left.
        r, body = self.comment(escalated("A decision for you"), plan=Continue.PLAN, fixture={}, tier=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(markers.read(by_app(body), "stopped", APP)["work"], "execution")
        self.assertNotIn("Work is still left", body)
        self.assertIn("could not read this execution's production gates", body)
        self.assertIn("carrying on does not mark it ready for review", body)

    def test_every_stop_that_pushed_records_its_head(self):
        # Nothing is marked ready that isn't (CD, 2026-12-15): carry-on reads whether the head a run pushed has work
        # left, from the run's own stop (unfinished, or an Unfinished finding, as a revision out of time returns).
        for res, work in ((result(), "execution"), (escalated("Unfinished: the export is left"), "execution"),
                          (dict(result(status="done"), findings=[]), "done")):
            with self.subTest(status=res["status"]):
                r, body = self.comment(res)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(markers.read(by_app(body), "stopped", APP),
                                 {"v": 1, "pr": 45, "head": HEAD, "run": 9, "work": work,
                                  **({"ready": True} if work == "done" else {})})

    def test_done_with_a_gate_to_pass_is_never_announced_as_finished(self):
        plan_path, passed = f"repos/o/r/contents/{Continue.PLAN}", gates_passed(45)
        done = dict(result(status="done"), findings=[])
        for fixture, says in (({plan_path: GATED, "repos/o/r/issues/45/comments": passed[:2]}, "has not passed on this PR"),
                              ({}, "could not read its production gates")):
            r, body = self.comment(done, plan=Continue.PLAN, continue_pr="45", fixture=fixture, tier=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("**Execution says it is finished on** https://github.com/o/r/pull/45", body)
            self.assertIn(says, body)
            self.assertIn("The PR stays a draft.", body)
            self.assertIn(f"-f continue_pr=45 -f plan={Continue.PLAN}`", body)
            self.assertNotIn("every production gate is done", body)
            self.assertNotIn('"ready":true', body)
            # What the command, and CD's carry-on, go on from: implement refuses a head with no gate passed and no record.
            record = markers.read(by_app(body), "unfinished", APP)
            self.assertEqual((record["pr"], record["head"], record["plan"]), (45, HEAD, Continue.PLAN))
            self.assertIn("A production gate of the plan has not passed", record["left"])
        r, body = self.comment(done, plan=Continue.PLAN, continue_pr="45", tier=True,
                               fixture={plan_path: GATED, "repos/o/r/issues/45/comments": passed})
        self.assertIn("every production gate is done", body)
        self.assertIn('"ready":true', body)
        self.assertIsNone(markers.read(by_app(body), "unfinished", APP))

    def test_an_execution_records_the_gates_its_plan_still_has(self):
        # An execution that stops short of its plan's production gates (escalated for CD's decision, rule 17) has
        # work left however its review ended; one past every gate, or a gate result it can't read, says so too. With
        # the production tier (its operations catalog), which a project may not have: this run's copy has one.
        passed = gates_passed(45)
        plan_path = f"repos/o/r/contents/{Continue.PLAN}"
        decision = escalated("A decision for you")
        # One that says it's done is held to the same: its word alone announced every gate passed.
        done = dict(result(status="done"), findings=[])
        for res, fixture, work in ((done, {plan_path: GATED, "repos/o/r/issues/45/comments": passed}, "done"),
                                   (done, {plan_path: GATED, "repos/o/r/issues/45/comments": passed[:2]}, "execution"),
                                   (done, {}, "execution"),
                                   (decision, {plan_path: GATED, "repos/o/r/issues/45/comments": passed}, "done"),
                                   (decision, {plan_path: GATED, "repos/o/r/issues/45/comments": passed[:2]},
                                    "execution"),
                                   (decision, {"repos/o/r/issues/45/comments": passed}, "execution")):
            with self.subTest(status=res["status"], work=work, plan=plan_path in fixture):
                r, body = self.comment(res, plan=Continue.PLAN, fixture=fixture, tier=True)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(markers.read(by_app(body), "stopped", APP)["work"], work)
        # Without the production tier no gate can run, so none is left, and nothing is read.
        r, body = self.comment(decision, plan=Continue.PLAN, tier=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(markers.read(by_app(body), "stopped", APP)["work"], "done")

    def test_a_credential_in_what_is_left_isnt_posted(self):
        r, body = self.comment(result(left="Unfinished: the key ghp_" + "a" * 36 + " is left"))
        self.assertEqual((r.returncode, body), (1, ""))
        self.assertIn("contains a credential-like string", r.stdout)

    def test_the_comment_says_why_it_stopped(self):
        _, body = self.comment(result())
        self.assertIn("The run stopped before its time limit, with this left:", body)
        self.assertNotIn("factory:pause", body)
        r, body = self.comment(result(), paused="yes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("The run stopped for `factory:pause`, with this left:", body)
        self.assertIn("Taking `factory:pause` off carries it on from there.", body)
        # One way only: under the pause the command's run would be held, then run as well as the lift's.
        self.assertNotIn("gh workflow run", body)

    def test_the_comment_carries_the_runs_knowledge_record(self):
        # knowledge_record.py's dropdown, just above the footer; a record the agent job didn't make is one line.
        r, body = self.comment(escalated("Two reviewers disagree on the cache."), knowledge="")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(body.endswith("\n\n**Knowledge opened:** not recorded (the agent job recorded nothing).\n\n"
                                      "<sub>factory implement · [run](https://run)</sub>\n"), body)
        _, body = self.comment(escalated("Two reviewers disagree on the cache."))
        self.assertNotIn("Knowledge opened", body)

    def test_another_escalated_stop_has_no_record(self):
        r, body = self.comment(escalated("Two reviewers disagree on the cache."))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(prose(body).startswith("**Draft PR opened with open findings:**"), body)
        self.assertIsNone(markers.read(by_app(body), "unfinished", APP))

    def test_a_continued_fix_that_finishes_says_so(self):
        done = dict(result(status="done"), findings=[])
        r, body = self.comment(done, continue_pr="45")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(prose(body).startswith("**Fix finished on** https://github.com/o/r/pull/45"), body)

    def test_a_continued_fix_that_needs_input_resumes_on_its_pr(self):
        ask = dict(result(status="needs-input"), findings=[],
                   questions=[{"found": "", "ask": "Which export format?", "why": "", "options": []}])
        # Nothing committed this segment: no bundle, no push, and the question resumes on the PR it continued.
        r, body = self.comment(ask, continue_pr="45", pr_url="", bundle="")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(body.startswith("<!-- factory-stage: implement pr=45 -->\n<!-- factory-questions: "), body)
        self.assertEqual(markers.read(by_app(body), "questions", APP)["stage"], "implement")
        self.assertIn("**1. Which export format\\?**", body)
        self.assertIn("_Reply on this issue to restart implement._", body)

    def test_a_question_after_committed_work_publishes_it_and_resumes_on_its_pr(self):
        # CD, 2026-12-22: an execution that asks at a phase triage after finishing phases keeps them. Its comment leads
        # with the marker naming the PR it published to, the record the answer continues from (asked) and the head's
        # stop record (execution work left, so the draft isn't marked ready).
        ask = dict(result(status="needs-input", left="Phase 3 needs your call"), findings=[],
                   questions=[{"found": "Two exports exist.", "ask": "Which one?", "why": "", "options": []}])
        r, body = self.comment(ask, plan=Continue.PLAN)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        top = body.split("\n")
        self.assertEqual(top[0], f"<!-- factory-stage: execute plan={Continue.PLAN} pr=45 -->")
        rec = markers.read(by_app(body), "unfinished", APP)
        self.assertEqual(rec, {"v": 1, "pr": 45, "head": HEAD, "run": 9, "left": "Phase 3 needs your call",
                               "plan": Continue.PLAN, "asked": True})
        self.assertEqual(markers.read(by_app(body), "stopped", APP)["work"], "execution")
        self.assertNotIn('"ready":true', body)
        self.assertEqual(markers.read(by_app(body), "questions", APP)["stage"], "execute")
        self.assertIn("The work so far is on https://github.com/o/r/pull/45, a draft. Your answer, here or on the PR, "
                      "carries it on from there.", body)
        # Its markers lead the comment, ahead of any prose.
        self.assertTrue(all(line.startswith("<!-- factory-") for line in top[:4]), top[:4])

    def test_a_question_whose_work_couldnt_be_published_still_reaches_cd(self):
        ask = dict(result(status="needs-input"), findings=[],
                   questions=[{"found": "", "ask": "Which one?", "why": "", "options": []}])
        r, body = self.comment(ask, plan=Continue.PLAN, pr_url="", bundle="yes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(body.startswith(f"<!-- factory-stage: execute plan={Continue.PLAN} -->\n"), body)
        self.assertIn("The work it committed couldn't be published, so your answer starts it again. Its commits are in "
                      "this run's implement-bundle artifact for 30 days.", body)
        self.assertNotIn("factory-unfinished", body)
        # A continued PR's: the answer carries on from the PR as the earlier run left it.
        r, body = self.comment(ask, plan=Continue.PLAN, continue_pr="45", pr_url="", bundle="yes")
        self.assertTrue(body.startswith(f"<!-- factory-stage: execute plan={Continue.PLAN} pr=45 -->\n"), body)
        self.assertIn("starts it again from PR #45 as it was before this run.", body)

    def test_an_execution_that_needs_input_resumes_as_execution(self):
        ask = dict(result(status="needs-input"), findings=[],
                   questions=[{"found": "Two exports exist.", "ask": "Which one?", "why": "",
                               "options": [{"label": "CSV", "consequence": "Simple.", "recommended": True},
                                           {"label": "JSON", "consequence": "Nested.", "recommended": False}]}])
        # Asked before any commit: no PR, so CD's answer starts the execution from the default branch.
        r, body = self.comment(ask, plan=Continue.PLAN, pr_url="", bundle="")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(body.startswith(f"<!-- factory-stage: execute plan={Continue.PLAN} -->\n"), body)
        self.assertNotIn("factory-unfinished", body)
        self.assertNotIn("factory-stopped", body)
        self.assertEqual(markers.read(by_app(body), "questions", APP)["stage"], "execute")
        self.assertIn("- **1a. CSV** (recommended): Simple\\.", body)
        self.assertIn("Your reply restarts implement._", body)
        self.assertTrue(body.rstrip().endswith("<sub>factory implement · [run](https://run)</sub>"), body)



class QuestionWiring(unittest.TestCase):
    """The writer publishes a question stop's commits only once they check, and a question whose commits don't check or
    don't push still reaches CD (CD, 2026-12-22)."""

    def steps(self):
        writer = yaml.safe_load(WORKFLOW.read_text())["jobs"]["writer"]["steps"]
        return {s.get("id") or s.get("name"): s for s in writer}

    def test_nothing_unchecked_is_pushed(self):
        steps = self.steps()
        for sid in ("publish-token", "pr"):
            self.assertEqual(steps[sid]["if"], "needs.implement.outputs.bundle == 'yes' && steps.check.outcome == 'success'")

    def test_only_a_question_carries_on_past_a_failed_check_or_push(self):
        steps = self.steps()
        for sid in ("check", "pr"):
            self.assertEqual(steps[sid]["continue-on-error"], "${{ needs.implement.outputs.status == 'needs-input' }}")
        # The comment step, and the token it posts with, run for a question whatever happened to publishing its work.
        for name in ("Comment and label", "app"):
            self.assertEqual(steps[name]["if"],
                             "${{ !cancelled() && (success() || needs.implement.outputs.status == 'needs-input') }}")
        self.assertEqual(steps["Comment and label"]["env"]["BUNDLE"], "${{ needs.implement.outputs.bundle }}")

    def test_a_continued_question_rewrites_the_prs_description(self):
        run = self.steps()["pr"]["run"]
        rewrites = run[run.index('[ "$STATUS" = needs-input ]; then\n'):]
        self.assertLess(rewrites.index("gh api -X PATCH"), rewrites.index("\n  elif "))
        # The head is recorded (url) before the description update, which may fail without losing the question's PR.
        self.assertLess(run.index('echo "url=$GITHUB_SERVER_URL/$GH_REPO/pull/$CONTINUE_PR"'), run.index("gh api -X PATCH"))
        # A lookup that fails stops the step, with the branch left for a re-run, which finds it at its own head
        # (test_publish_step.py): going on to open a second PR deleted the first one's branch.
        self.assertIn("""--json url --jq '.[0].url // ""')\n""", run)

    def test_the_package_step_bundles_a_question_only_with_commits(self):
        # The rendered step's own decision, run in a repository: none past the base bundles nothing, one bundles it.
        step = [s for s in yaml.safe_load(WORKFLOW.read_text())["jobs"]["implement"]["steps"] if s.get("id") == "package"][0]
        run = step["run"]
        block = run[run.index("publishing=(done"):run.index('"$CHECKS/agent_job.sh" bundle')]
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp)
            g = ["git", "-c", "user.name=t", "-c", "user.email=t@e"]
            subprocess.run(g + ["init", "-q"], cwd=repo, check=True)
            subprocess.run(g + ["commit", "-q", "--allow-empty", "-m", "base"], cwd=repo, check=True)
            base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()

            def publishing(status):
                r = subprocess.run(["bash", "-euo", "pipefail", "-c", block + 'echo "${publishing[@]}"'], cwd=repo,
                                   env={**os.environ, "BASE": base, "status": status}, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                return r.stdout.split()

            # With none, the question goes through the step all the same, which names what it left uncommitted.
            self.assertEqual(publishing("needs-input"), ["needs-input?"])
            self.assertEqual(publishing("done"), ["done", "escalated", "unfinished", "awaiting-approval"])
            subprocess.run(g + ["commit", "-q", "--allow-empty", "-m", "phase 1"], cwd=repo, check=True)
            self.assertEqual(publishing("needs-input"), ["needs-input"])
            self.assertEqual(publishing("done"), ["done", "escalated", "unfinished", "awaiting-approval"])


if __name__ == "__main__":
    unittest.main()
