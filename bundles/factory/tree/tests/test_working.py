"""working.py: factory:working, the property label that says a stage run is at work on an issue or PR now. A setter's
first writer job puts it on when its run goes, the run's clear-working job takes it off unless another stage run is
still at work on the item, and the hourly sweep puts on and takes off whatever those missed."""

import io
import json
import pathlib
import subprocess
import sys
import unittest
import unittest.mock
from contextlib import redirect_stderr, redirect_stdout

import yaml

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import bootstrap  # noqa: E402
import reply_act  # noqa: E402
import working  # noqa: E402

WORKFLOWS = FACTORY.parent / "workflows"


def run(rid, title, workflow, status="in_progress"):
    return {"id": rid, "display_title": title, "path": f".github/workflows/{workflow}", "status": status}


IMPLEMENT_7 = run(11, "factory-implement #7", "factory-implement.yml")
TRIAGE_7 = run(12, "factory-triage #7", "factory-triage.yml")
REVISE_20 = run(13, "factory-revise: PR #20 claim-none", "factory-revise.yml")
REVISE_DOC_21 = run(14, "factory-revise-doc: PR #21 claim-resolve", "factory-revise-doc.yml")
GATE_20 = run(15, "factory-gate #20", "factory-gate.yml")
RELEASE_7 = run(16, "factory-release #7 claim-none", "factory-release.yml")
REFS = {20: "factory/7-impl", 21: "factory/8-plan", 30: "factory/release/30-G1-0123456789ab", 40: "someone/else"}


class FakeGitHub:
    """working.GitHub's reads from a list of answers each (runs: one list a read), its writes recorded."""

    def __init__(self, runs=(), refs=None, labelled=None, states=None, clearing=(), held=(), waiting=(), marking=(),
                 fail=None):
        self._runs = list(runs) or [[]]
        self.refs = dict(REFS if refs is None else refs)
        self._labelled = dict(labelled or {})
        self.states = dict(states or {})
        # Runs whose clear-working job has started (ending), runs whose start didn't go (held), and runs queued behind
        # another of the item's runs (none of their jobs has run).
        self.clearing, self.held, self.waiting = set(clearing), set(held), set(waiting)
        # Runs whose marking step is running: the label is on, the step has no conclusion yet.
        self.marking = set(marking)
        self.jobs_read = []
        self.fail = fail
        self.writes = []
        self.reads = []

    def runs(self):
        if self.fail == "read":
            raise working.Failed("gh api: HTTP 502")
        self.reads.append("runs")
        return self._runs.pop(0) if len(self._runs) > 1 else self._runs[0]

    def pr_refs(self):
        return {n: r for n, r in self.refs.items()}

    def pr_ref(self, n):
        return self.refs[n]

    def state(self, n):
        return self.states.get(n, "open")

    def labelled(self):
        self.reads.append("labelled")
        return dict(self._labelled)

    def run_jobs(self, run_id):
        self.jobs_read.append(run_id)
        if run_id in self.waiting:
            return []
        if run_id in self.marking:
            mark = {"name": "Mark the issue working", "status": "in_progress", "conclusion": None}
        else:
            mark = {"name": "Mark the issue working", "status": "completed",
                    "conclusion": "skipped" if run_id in self.held else "success"}
        jobs = [{"name": "start", "status": "completed", "steps": [{"name": "Start or hold", "conclusion": "success"},
                                                                    mark]}]
        if run_id in self.clearing:
            jobs.append({"name": working.CLEAR_JOB, "status": "in_progress", "steps": []})
        return jobs

    def add(self, n):
        if self.fail == "write":
            raise working.Failed("gh api: HTTP 403")
        self.writes.append(("add", n))

    def remove(self, n):
        if self.fail == "write":
            raise working.Failed("gh api: HTTP 403")
        self.writes.append(("remove", n))


class AtWork(unittest.TestCase):
    def test_an_issue_stage_run_in_progress_is_at_work_on_its_issue(self):
        self.assertEqual(working.at_work([IMPLEMENT_7, TRIAGE_7], REFS, None), {7: [11, 12]})

    def test_a_revision_is_at_work_on_its_pr_and_the_prs_issue(self):
        self.assertEqual(working.at_work([REVISE_20, REVISE_DOC_21], REFS, None), {20: [13], 7: [13], 21: [14], 8: [14]})

    def test_a_pr_with_no_factory_issue_is_at_work_alone(self):
        for pr in (30, 40):
            with self.subTest(pr=pr):
                r = run(17, f"factory-revise: PR #{pr} claim-none", "factory-revise.yml")
                self.assertEqual(working.at_work([r], REFS, None), {pr: [17]})

    def test_every_unfinished_run_is_looked_at(self):
        # Between two jobs GitHub calls a run queued or waiting, not in progress (the incubator's trial, 2026-12-21: a
        # revision between its writer and clear-working jobs read as not at work). Whether it is, live() decides.
        for status in ("queued", "waiting", "pending", "requested", "in_progress"):
            with self.subTest(status=status):
                self.assertEqual(working.at_work([run(11, "factory-implement #7", "factory-implement.yml", status)],
                                                 REFS, None), {7: [11]})
        self.assertEqual(working.at_work([run(11, "factory-implement #7", "factory-implement.yml", "completed")],
                                         REFS, None), {})

    def test_a_gate_run_and_a_release_carry_none(self):
        self.assertEqual(working.at_work([GATE_20, RELEASE_7], REFS, None), {})

    def test_the_finished_run_isnt_counted(self):
        self.assertEqual(working.at_work([IMPLEMENT_7, TRIAGE_7], REFS, None, finished_run=11), {7: [12]})

    def test_a_title_that_isnt_its_workflows_isnt_counted(self):
        self.assertEqual(working.at_work([run(18, "factory-implement #7", "factory-plan.yml"),
                                          run(19, "something else", "factory-implement.yml")], REFS, None), {})

    def test_every_setter_is_a_stage_with_a_run_name_that_names_its_item(self):
        import stages
        registry = stages.load()
        for workflow in working.SETTERS:
            with self.subTest(workflow=workflow):
                self.assertIn(workflow, registry["workflows"])
                self.assertTrue(stages.title_pattern(stages.run_name(workflow) or ""), workflow)


class On(unittest.TestCase):
    def test_on_labels_the_issue(self):
        gh = FakeGitHub()
        self.assertEqual(working.on(gh, 7, None), [7])
        self.assertEqual(gh.writes, [("add", 7)])

    def test_on_labels_the_pr_and_its_issue(self):
        gh = FakeGitHub()
        working.on(gh, 7, 20)
        self.assertEqual(gh.writes, [("add", 7), ("add", 20)])

    def test_a_pr_alone_finds_its_issue_from_its_branch(self):
        gh = FakeGitHub()
        working.on(gh, None, 20)
        self.assertEqual(gh.writes, [("add", 20), ("add", 7)])
        gh = FakeGitHub()
        working.on(gh, None, 30)
        self.assertEqual(gh.writes, [("add", 30)])


class Off(unittest.TestCase):
    def test_off_when_no_other_run_is_at_work(self):
        gh = FakeGitHub(runs=[[IMPLEMENT_7]])
        self.assertEqual(working.off(gh, 7, None, finished_run=11), ([7], []))
        self.assertEqual(gh.writes, [("remove", 7)])

    def test_kept_while_another_run_is_at_work_on_the_issue(self):
        # A revision of the issue's code PR runs in its own concurrency group: the issue is still at work.
        gh = FakeGitHub(runs=[[IMPLEMENT_7, REVISE_20]])
        self.assertEqual(working.off(gh, 7, None, finished_run=11), ([], []))
        self.assertEqual(gh.writes, [])

    def test_a_revision_ending_keeps_the_issue_while_its_stage_runs(self):
        gh = FakeGitHub(runs=[[IMPLEMENT_7, REVISE_20]])
        self.assertEqual(working.off(gh, 7, 20, finished_run=13), ([20], []))
        self.assertEqual(gh.writes, [("remove", 20)])

    def test_two_runs_ending_together_dont_keep_it_for_each_other(self):
        # Implement on #7 ends while a revision of its PR #20 is in its clear-working job too: neither keeps #7.
        gh = FakeGitHub(runs=[[IMPLEMENT_7, REVISE_20]], clearing={13})
        self.assertEqual(working.off(gh, 7, None, finished_run=11), ([7], []))
        gh = FakeGitHub(runs=[[IMPLEMENT_7, REVISE_20]], clearing={11})
        self.assertEqual(working.off(gh, 7, 20, finished_run=13), ([7, 20], []))

    def test_kept_while_another_run_is_between_two_jobs(self):
        # The incubator's trial (2026-12-21): a revision between its writer and clear-working jobs, which GitHub calls
        # queued, still at work on the issue when the issue's triage ended.
        between = run(13, "factory-revise: PR #20 claim-none", "factory-revise.yml", "queued")
        gh = FakeGitHub(runs=[[TRIAGE_7, between]])
        self.assertEqual(working.off(gh, 7, None, finished_run=12), ([], []))
        self.assertEqual(gh.writes, [])

    def test_a_run_queued_behind_this_one_doesnt_keep_it(self):
        # It hasn't started: its own start puts the label back on when it does.
        queued = run(19, "factory-implement #7", "factory-implement.yml", "pending")
        gh = FakeGitHub(runs=[[TRIAGE_7, queued]], waiting={19})
        self.assertEqual(working.off(gh, 7, None, finished_run=12), ([7], []))

    def test_put_back_for_a_run_still_in_its_marking_step(self):
        # The label goes on inside the step, before GitHub gives the step a conclusion: the second read counts it.
        gh = FakeGitHub(runs=[[REVISE_20], [REVISE_20, TRIAGE_7]], marking={12})
        self.assertEqual(working.off(gh, 7, 20, finished_run=13), ([7, 20], [7]))

    def test_off_reads_only_the_jobs_of_runs_on_its_own_items(self):
        gh = FakeGitHub(runs=[[IMPLEMENT_7, run(30, "factory-implement #9", "factory-implement.yml")]])
        working.off(gh, 7, None, finished_run=99)
        # #9's run (30) is never read: a failed read of it can't stop #7's label from coming off.
        self.assertEqual(gh.jobs_read, [11])

    def test_put_back_when_a_run_started_meanwhile(self):
        gh = FakeGitHub(runs=[[IMPLEMENT_7], [IMPLEMENT_7, REVISE_20]])
        self.assertEqual(working.off(gh, 7, 20, finished_run=11), ([7, 20], [7, 20]))
        self.assertEqual(gh.writes, [("remove", 7), ("remove", 20), ("add", 7), ("add", 20)])


class Sync(unittest.TestCase):
    def test_on_where_a_run_is_at_work_and_off_everywhere_else(self):
        gh = FakeGitHub(runs=[[IMPLEMENT_7, REVISE_DOC_21]], labelled={7: "open", 9: "open", 21: "open"})
        self.assertEqual(working.sync(gh), ([8], [9]))
        self.assertEqual(gh.writes, [("remove", 9), ("add", 8)])

    def test_off_a_closed_item_even_while_a_run_is_at_work(self):
        gh = FakeGitHub(runs=[[IMPLEMENT_7]], labelled={7: "closed"})
        self.assertEqual(working.sync(gh), ([], [7]))

    def test_not_put_on_a_closed_item(self):
        gh = FakeGitHub(runs=[[IMPLEMENT_7]], states={7: "closed"})
        self.assertEqual(working.sync(gh), ([], []))

    def test_not_put_back_for_a_run_that_is_ending(self):
        # Its clear-working job has started: the label would outlive the run until the next sweep.
        gh = FakeGitHub(runs=[[IMPLEMENT_7]], clearing={11})
        self.assertEqual(working.sync(gh), ([], []))
        gh = FakeGitHub(runs=[[IMPLEMENT_7, TRIAGE_7]], clearing={11})
        self.assertEqual(working.sync(gh), ([7], []))

    def test_never_put_on_for_a_run_that_hasnt_started(self):
        gh = FakeGitHub(runs=[[run(19, "factory-implement #7", "factory-implement.yml", "pending")]], waiting={19})
        self.assertEqual(working.sync(gh), ([], []))

    def test_put_on_for_a_run_between_two_jobs(self):
        gh = FakeGitHub(runs=[[run(13, "factory-revise: PR #20 claim-none", "factory-revise.yml", "waiting")]])
        self.assertEqual(working.sync(gh), ([7, 20], []))

    def test_never_put_on_for_a_held_start(self):
        # In progress for its few seconds, but its marking step was skipped, and it has no clear-working job to take a
        # label off again.
        gh = FakeGitHub(runs=[[IMPLEMENT_7]], held={11})
        self.assertEqual(working.sync(gh), ([], []))

    def test_read_again_before_a_label_comes_off(self):
        # The runs are read one status at a time: a run moving between two can be missing from one read.
        gh = FakeGitHub(runs=[[], [IMPLEMENT_7]], labelled={7: "open"})
        self.assertEqual(working.sync(gh), ([], []))
        self.assertEqual(gh.writes, [])

    def test_the_labels_are_read_before_the_runs(self):
        # A start that puts the label on after the runs were read would otherwise be taken off as not at work.
        gh = FakeGitHub(runs=[[IMPLEMENT_7]])
        working.sync(gh)
        self.assertEqual(gh.reads[:2], ["labelled", "runs"])


class Main(unittest.TestCase):
    def main(self, argv, gh):
        out, err = io.StringIO(), io.StringIO()
        original = working.GitHub
        working.GitHub = lambda repo, token: gh
        try:
            with redirect_stdout(out), redirect_stderr(err), unittest.mock.patch.dict(
                    "os.environ", {"GH_REPO": "o/r", "APP_TOKEN": "app"}):
                code = working.main(argv)
        finally:
            working.GitHub = original
        return code, out.getvalue(), err.getvalue()

    def test_on_and_off_never_fail_the_stage(self):
        # on only writes; off reads the runs, then writes.
        for argv, fail in ((["on", "--issue", "7"], "write"), (["off", "--issue", "7", "--finished-run", "11"], "read"),
                           (["off", "--issue", "7", "--finished-run", "11"], "write")):
            with self.subTest(argv=argv, fail=fail):
                code, _, err = self.main(argv, FakeGitHub(runs=[[]], fail=fail))
                self.assertEqual(code, 0)
                self.assertIn("::warning::", err)
                self.assertIn("sweep puts it right", err)

    def test_sync_fails_when_github_cant_be_read(self):
        code, _, err = self.main(["sync"], FakeGitHub(fail="read"))
        self.assertEqual(code, 2)
        self.assertIn("::error::", err)

    def test_off_without_the_finished_run_leaves_it_to_the_sweep(self):
        gh = FakeGitHub(runs=[[]])
        code, _, err = self.main(["off", "--issue", "7"], gh)
        self.assertEqual((code, gh.writes), (0, []))
        self.assertIn("--finished-run", err)

    def test_nothing_named_labels_nothing(self):
        gh = FakeGitHub()
        code, _, _ = self.main(["on", "--issue", ""], gh)
        self.assertEqual((code, gh.writes), (0, []))

    def test_a_bad_number_is_refused(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            working.main(["on", "--issue", "07"])


class Wrapper(unittest.TestCase):
    """working.GitHub's calls to gh: what it asks for and how it reads the answers."""

    def setUp(self):
        self.calls, self.answers = [], {}
        original = working.gh

        def fake(args, token=None):
            self.calls.append((args, token))
            path = next(a for a in args if a.startswith("repos/"))
            answer = self.answers.get(path.split("?")[0], "")
            if isinstance(answer, Exception):
                raise answer
            return answer
        working.gh = fake
        self.addCleanup(setattr, working, "gh", original)
        self.github = working.GitHub("o/r", "app-token")

    def test_runs_reads_every_unfinished_status(self):
        self.answers["repos/o/r/actions/runs"] = json.dumps(IMPLEMENT_7) + "\n"
        self.assertEqual(len(self.github.runs()), len(working.reply_state.RUN_STATUSES))
        asked = {next(a for a in c[0] if a.startswith("repos/")) for c in self.calls}
        self.assertEqual(asked, {f"repos/o/r/actions/runs?status={s}&per_page=100"
                                 for s in ("queued", "pending", "requested", "in_progress", "waiting")})

    def test_pr_refs_leaves_out_forks(self):
        self.answers["repos/o/r/pulls"] = "\n".join(json.dumps(p) for p in (
            {"number": 20, "ref": "factory/7-impl", "repo": "o/r"}, {"number": 21, "ref": "factory/8-impl", "repo": "x/r"}))
        self.assertEqual(self.github.pr_refs(), {20: "factory/7-impl"})

    def test_labels_are_written_with_the_apps_token(self):
        self.github.add(7)
        self.github.remove(7)
        self.assertEqual([(c[0][:2], c[1]) for c in self.calls],
                         [(["api", "repos/o/r/issues/7/labels"], "app-token"),
                          (["api", "-X"], "app-token")])
        self.assertIn("labels[]=factory:working", self.calls[0][0])
        self.assertIn("repos/o/r/issues/7/labels/factory:working", self.calls[1][0])

    def test_a_label_already_gone_is_fine_and_anything_else_isnt(self):
        self.answers["repos/o/r/issues/7/labels/factory:working"] = working.Failed("gh api: Label does not exist (HTTP 404)")
        self.github.remove(7)
        self.answers["repos/o/r/issues/7/labels/factory:working"] = working.Failed("gh api: HTTP 403")
        with self.assertRaises(working.Failed):
            self.github.remove(7)

    def test_no_app_token_writes_nothing(self):
        github = working.GitHub("o/r", None)
        for write in (github.add, github.remove):
            with self.assertRaises(working.Failed):
                write(7)
        self.assertEqual(self.calls, [])

    def test_a_runs_jobs_say_whether_it_went_and_whether_it_is_ending(self):
        self.answers["repos/o/r/actions/runs/11/jobs"] = "\n".join(json.dumps(j) for j in (
            {"name": "start", "status": "completed", "steps": [{"name": "Mark the issue working", "conclusion": "success"}]},
            {"name": "clear-working", "status": "in_progress", "steps": []}))
        jobs = self.github.run_jobs(11)
        self.assertTrue(working.went(jobs))
        self.assertTrue(working.ending(jobs))
        for status in ("queued", "waiting", "pending"):
            self.assertFalse(working.ending([{"name": "clear-working", "status": status}]))
        for conclusion in ("skipped", None):
            self.assertFalse(working.went([{"name": "start", "steps": [{"name": "Mark the issue working",
                                                                        "status": "completed" if conclusion else "queued",
                                                                        "conclusion": conclusion}]}]))
        self.assertTrue(working.went([{"name": "start", "steps": [{"name": "Mark the issue working",
                                                                   "status": "in_progress", "conclusion": None}]}]))


def jobs(name):
    return yaml.safe_load((WORKFLOWS / name).read_text())["jobs"]


class Workflows(unittest.TestCase):
    """The rendered workflows: each setter puts the label on in its first writer job once its run goes, and takes it
    off in a clear-working job after every other job but drain, however they ended; the sweep syncs it."""

    # The first writer job, its output that says the run goes, and what it labels.
    FIRST = {"factory-triage.yml": ("start", "go", 'on --issue "$ISSUE_NUMBER"'),
             "factory-plan.yml": ("start", "go", 'on --issue "$ISSUE_NUMBER"'),
             "factory-implement.yml": ("start", "go", 'on --issue "$ISSUE_NUMBER"'),
             "factory-revise.yml": ("gate", "proceed", 'on --issue "$ISSUE" --pr "$PR"'),
             "factory-revise-doc.yml": ("gate", "proceed", 'on --issue "$ISSUE" --pr "$PR"')}

    def test_the_setters_are_these(self):
        self.assertEqual(set(self.FIRST), set(working.SETTERS))

    def test_each_setter_puts_it_on_in_its_first_job_once_the_run_goes(self):
        for name, (first, out, call) in self.FIRST.items():
            with self.subTest(workflow=name):
                went = f"steps.{first}.outputs.{out} == 'true'"
                steps = jobs(name)[first]["steps"]
                marks = [s for s in steps if "working.py on" in str(s.get("run", ""))]
                self.assertEqual(len(marks), 1)
                self.assertEqual(marks[0]["if"], went)
                self.assertIs(marks[0]["continue-on-error"], True)
                self.assertIn(call, marks[0]["run"])
                self.assertIn(marks[0]["name"], working.MARK_STEPS)
                # Its token: the App's (labels are the App's), from a minter that may fail without failing the start.
                token = marks[0]["env"]["APP_TOKEN"]
                minter = next(s for s in steps if f"steps.{s.get('id')}.outputs.token" in token)
                self.assertIn("create-github-app-token", minter["uses"])
                if minter.get("id") == "working":
                    self.assertEqual((minter["if"], minter["continue-on-error"]), (went, True))

    def test_each_setter_takes_it_off_after_every_other_job_however_they_ended(self):
        for name, (first, out, _) in self.FIRST.items():
            with self.subTest(workflow=name):
                all_jobs = jobs(name)
                job = all_jobs[working.CLEAR_JOB]
                self.assertEqual(set(job["needs"]), set(all_jobs) - {working.CLEAR_JOB, "drain"})
                self.assertEqual(job["if"], f"always() && needs.{first}.outputs.{out} == 'true'")
                self.assertEqual(job["runs-on"], "ubuntu-latest")
                # Nothing in it may fail the run: a failed job makes a stage that did its work read as failed, which
                # halt.py's lift and the reply sweep act on. The job's own flag covers what isn't a step (setting up,
                # a timeout); the steps' let the job succeed.
                self.assertIs(job["continue-on-error"], True)
                for step in job["steps"]:
                    self.assertIs(step.get("continue-on-error"), True, step.get("name") or step.get("uses"))
                call = next(s for s in job["steps"] if "working.py off" in str(s.get("run", "")))
                self.assertIn('--finished-run "$RUN_ID"', call["run"])
                self.assertEqual(call["env"]["RUN_ID"], "${{ github.run_id }}")
                # Drain follows it however it ended (always()), and stays the run's last job: a reply the handler
                # acts on fast never finds the drained run still at work (reply_act.py recheck).
                self.assertIn(working.CLEAR_JOB, all_jobs["drain"]["needs"])
                self.assertEqual(list(all_jobs)[-2:], [working.CLEAR_JOB, "drain"])

    def test_no_other_workflow_puts_it_on_or_takes_it_off(self):
        for path in WORKFLOWS.glob("factory-*.yml"):
            if path.name in self.FIRST:
                continue
            with self.subTest(workflow=path.name):
                text = path.read_text()
                self.assertNotIn("working.py on", text)
                self.assertNotIn("working.py off", text)

    def test_the_sweep_syncs_it(self):
        sweep = jobs("factory-reply.yml")["sweep"]
        step = next(s for s in sweep["steps"] if "working.py sync" in str(s.get("run", "")))
        self.assertEqual(step["if"], "${{ !cancelled() }}")
        self.assertIn("steps.app.outputs.token", step["env"]["APP_TOKEN"])


class Elsewhere(unittest.TestCase):
    def test_bootstrap_makes_it(self):
        self.assertIn(working.LABEL, {name for name, _, _ in bootstrap.LABELS})

    def test_every_state_change_keeps_it(self):
        out = subprocess.run(["bash", str(FACTORY / "report.sh"), "properties"], capture_output=True, text=True,
                             check=True).stdout.split()
        self.assertIn(working.LABEL, out)

    def test_a_prs_label_alone_isnt_a_move(self):
        def read(labels, working_runs=()):
            return {"item": {"issue": 7}, "pending": [], "asked": None,
                    "state": {"label": None, "halted": None, "working": list(working_runs),
                              "prs": [{"number": 20, "kind": "impl", "draft": True, "head": "abc", "labels": labels}]}}
        self.assertEqual(reply_act.moved(read([]), read([working.LABEL])), [])
        self.assertEqual(reply_act.moved(read([]), read(["factory:escalated"])), ["its prs changed"])


if __name__ == "__main__":
    unittest.main()
