"""Every start checks that it's CD's (R3): people.py's rule at the label starts, revise, release, the gate retry and
resume. The label starts run it in factory-start.yml, which dispatches the stage; a label that isn't CD's is removed,
with a comment, and a failed check says so and fails that job alone."""

import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

import yaml

from test_revise_gate import FAKE_GH

FACTORY = pathlib.Path(__file__).resolve().parents[1]
WORKFLOWS = FACTORY.parent / "workflows"
# Each stage a label starts through factory-start.yml: its label, and the jobs its start job's go gates.
LABEL_STARTS = {"factory-triage.yml": ("factory:triage", ["triage"]),
                "factory-plan.yml": ("factory:ready-to-plan", ["claim"]),
                "factory-implement.yml": ("factory:ready-for-dispatch", ["fixtures", "implement"])}


# The shared fake gh, which also logs `gh issue comment` (release says why with it).
GH = FAKE_GH.replace('if args[:2] in (["issue", "edit"], ["workflow", "run"]):',
                     'if args[:2] in (["issue", "edit"], ["workflow", "run"], ["issue", "comment"]):')
assert GH != FAKE_GH


def jobs(workflow):
    return yaml.safe_load((WORKFLOWS / workflow).read_text())["jobs"]


def step(workflow, name):
    return [s for j in jobs(workflow).values() for s in j["steps"] if s.get("name") == name][0]


class Steps(unittest.TestCase):
    """A rendered step, run from a checkout's root (people.py at .github/factory) against the fake gh."""

    def run_steps(self, data, env, *steps):
        """Runs each (step, extra env) in turn while the last succeeded; returns the results, the step outputs
        and the logged writes."""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            shutil.copytree(FACTORY, root / ".github" / "factory", ignore=shutil.ignore_patterns("tests", "__pycache__"))
            (root / "bin").mkdir()
            (root / "bin" / "gh").write_text(GH)
            (root / "bin" / "gh").chmod(0o755)
            (root / "fixture.json").write_text(data if isinstance(data, str) else json.dumps(data))
            (root / "gh.log").write_text("")
            output = root / "output"
            output.write_text("")
            base = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "GH_REPO": "o/r", "GH_TOKEN": "t",
                    "FAKE_GH_FIXTURE": str(root / "fixture.json"), "FAKE_GH_LOG": str(root / "gh.log"),
                    "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(root / "summary"),
                    "RUN_URL": "https://run", **env}
            results = []
            for s, extra in steps:
                if callable(extra):
                    extra = extra(dict(line.split("=", 1) for line in output.read_text().splitlines()))
                    if extra is None:
                        continue  # the step's condition is false: GitHub skips it
                results.append(subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", s["run"]],
                                              env={**base, **extra}, cwd=root, capture_output=True, text=True))
                if results[-1].returncode:
                    break
            outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
            writes = [json.loads(line) for line in (root / "gh.log").read_text().splitlines()]
            return results, outputs, writes


CD = {"login": "cd", "type": "User"}
PM = {"login": "pm", "type": "User"}
DATA = {"repos/o/r/collaborators/cd/permission": {"permission": "admin"},
        "repos/o/r/collaborators/pm/permission": {"permission": "triage"},
        "users/cd": CD, "users/pm": PM}


class OneRule(unittest.TestCase):
    def test_nothing_asks_the_permission_api_but_people_py(self):
        # Write access was a second, wider answer to "is this CD?" once factory.json names CD. The harvest hands
        # people.People its own API client for the same call.
        found = []
        for path in sorted([*FACTORY.glob("*.sh"), *FACTORY.glob("*.py"), *(FACTORY / "templates").glob("*.yml")]):
            if path.name not in ("people.py", "improve_harvest.py") and re.search(r"collaborators/[^ ]*/permission", path.read_text()):
                found.append(path.name)
        self.assertEqual(found, [])

    def test_every_start_runs_people_py(self):
        for workflow in ("factory-release.yml", "factory-resume.yml", "factory-gate.yml",
                         "factory-pause-stop.yml", "factory-start.yml"):
            with self.subTest(workflow=workflow):
                self.assertIn("people.py is-cd", (WORKFLOWS / workflow).read_text())
        self.assertIn("people.py\" is-cd --login \"$REQUESTER\"", (FACTORY / "revise_gate.sh").read_text())


class LabelStarts(Steps):
    """factory-start.yml: CD's start label dispatches its stage; and each stage's start job, which every dispatch
    meets first, holds it under a halt."""

    def test_the_listener_takes_the_three_labels_and_the_stages_start_by_dispatch(self):
        listener = jobs("factory-start.yml")["start"]
        for label in {label for label, _ in LABEL_STARTS.values()}:
            self.assertIn(f"github.event.label.name == '{label}'", listener["if"])
        self.assertIn("github.event.sender.type != 'Bot'", listener["if"])
        self.assertEqual(listener["runs-on"], "ubuntu-latest", "never an agent runner")
        for workflow, (_, first) in LABEL_STARTS.items():
            with self.subTest(workflow=workflow):
                on = yaml.safe_load((WORKFLOWS / workflow).read_text())[True]
                self.assertEqual(list(on), ["workflow_dispatch"], "a label reaches the stage through factory-start")
                j = jobs(workflow)
                self.assertNotIn("needs", j["start"])
                self.assertEqual(j["start"]["runs-on"], "ubuntu-latest", "never an agent runner")
                for name in first:
                    needs = j[name]["needs"]
                    self.assertIn("start", [needs] if isinstance(needs, str) else needs)
                    self.assertTrue(j[name]["if"].startswith("!cancelled() && "), j[name]["if"])
                    self.assertIn("needs.start.outputs.go == 'true'", j[name]["if"])
                failure = j["report-failure"]
                self.assertIn("start", failure["needs"])
                self.assertIn('[ "$START" = failure ]; then', str(failure["steps"]))

    def run_listener(self, sender, data, label="factory:triage"):
        """factory-start's steps in order, each skipped as its condition says."""
        env = {"ISSUE_NUMBER": "7", "SENDER": sender["login"], "SENDER_TYPE": sender["type"], "LABEL": label,
               "DEFAULT_BRANCH": "main"}
        not_cd = ("false", "unknown")
        return self.run_steps(
            data, env,
            (step("factory-start.yml", "Is the label CD's"), {}),
            (step("factory-start.yml", "Remove the label"),
             lambda out: {"CD": out["cd"]} if out.get("cd") in not_cd else None),
            (step("factory-start.yml", "Lift a halt"),
             lambda out: {} if out.get("cd") == "true" else None),
            (step("factory-start.yml", "Start the stage"), lambda out: {} if out.get("cd") == "true" else None),
            (step("factory-start.yml", "Stop on a check that failed"),
             lambda out: {} if out.get("cd") == "unknown" else None))

    CD, DATA = CD, {**DATA, "repos/o/r/issues/7": {"labels": [{"name": "factory:triage"}]}}

    def test_cds_label_starts_its_stage(self):
        for workflow, (label, _) in LABEL_STARTS.items():
            with self.subTest(workflow=workflow):
                results, outputs, writes = self.run_listener(self.CD, self.DATA, label)
                self.assertEqual([r.returncode for r in results], [0, 0, 0], [r.stderr for r in results])
                self.assertEqual(outputs, {"cd": "true"})
                self.assertEqual(writes, [{"call": ["workflow", "run", workflow, "--ref", "main", "-f", "issue_number=7"],
                                           "token": "t"}])

    def test_anyone_elses_is_removed_with_a_comment(self):
        for label in ("factory:triage", "factory:ready-for-dispatch"):
            with self.subTest(label=label):
                results, outputs, writes = self.run_listener(PM, self.DATA, label)
                self.assertEqual([r.returncode for r in results], [0, 0], [r.stderr for r in results])
                self.assertEqual(outputs, {"cd": "false", "said": "true"}, "nothing dispatched")
                self.assertEqual(writes, [
                    {"method": "DELETE", "path": f"repos/o/r/issues/7/labels/{label}", "fields": {}, "token": "t"},
                    {"method": "POST", "path": "repos/o/r/issues/7/comments", "token": "t", "fields": {
                        "body": f"Not started: only CD's `{label}` starts the factory, so it's removed. "
                                "<sub>factory · [run](https://run)</sub>"}}])

    def test_a_failed_check_says_so_and_fails(self):
        # The fake gh fails every read on a fixture that isn't JSON, as an API error would; writes still log.
        results, outputs, writes = self.run_listener(self.CD, "not json")
        self.assertEqual([r.returncode for r in results], [0, 0, 1], "said, then failed")
        self.assertEqual(outputs, {"cd": "unknown", "said": "true"})
        self.assertEqual(writes[0]["path"], "repos/o/r/issues/7/labels/factory:triage")
        self.assertIn("couldn't be checked, so it's removed. Add it again to retry.", writes[1]["fields"]["body"])

    HALTED = {"repos/o/r/issues/7": {"labels": [{"name": "factory:stop"}]},
              "repos/o/r/issues/45": {"labels": [{"name": "factory:stop"}]},
              "repos/o/r/pulls?state=open&per_page=100": [{"number": 45, "head": {"ref": "factory/7-impl",
                                                                                 "repo": {"full_name": "o/r"}}}],
              "repos/o/r/issues/7/comments?per_page=100": []}

    @staticmethod
    def labeled(*names):
        """The issue's label events, oldest first: GitHub's ids only grow."""
        return {"repos/o/r/issues/7/events?per_page=100": [
            {"id": 100 + i, "event": "labeled", "label": {"name": n}} for i, n in enumerate(names)]}

    def test_cds_label_lifts_a_halt_drops_what_it_held_and_starts_its_stage(self):
        results, outputs, writes = self.run_listener(
            self.CD, {**DATA, **self.HALTED, **self.labeled("factory:stop", "factory:ready-to-plan")},
            "factory:ready-to-plan")
        self.assertEqual([r.returncode for r in results], [0, 0, 0], [r.stderr for r in results])
        self.assertEqual(outputs, {"cd": "true"})
        self.assertEqual([w["path"] for w in writes if w.get("method") == "DELETE"],
                         ["repos/o/r/issues/7/labels/factory:stop", "repos/o/r/issues/45/labels/factory:stop"])
        self.assertIn("you added `factory:ready-to-plan`. What it held won't run", writes[-2]["fields"]["body"])
        self.assertEqual(writes[-1]["call"][:3], ["workflow", "run", "factory-plan.yml"])

    def test_a_halt_added_after_the_label_stays_and_holds_the_stage(self):
        # CD's stop a second after the label. The trial on the incubator's #202 showed the event's own labels already
        # hold it, so only the order of the issue's events says it came after.
        results, outputs, writes = self.run_listener(
            self.CD, {**DATA, **self.HALTED, **self.labeled("factory:ready-to-plan", "factory:stop")},
            "factory:ready-to-plan")
        self.assertEqual([r.returncode for r in results], [0, 0, 0], [r.stderr for r in results])
        self.assertEqual(writes, [{"call": ["workflow", "run", "factory-plan.yml", "--ref", "main",
                                            "-f", "issue_number=7"], "token": "t"}], "no lift: the stage holds it")

    def run_start(self, workflow, data):
        """A stage's start job, as a dispatch meets it."""
        return self.run_steps(
            data, {"ISSUE_NUMBER": "7"},
            (step(workflow, "Is the issue halted"), {}),
            (step(workflow, "Start or hold"), lambda out: {"HALTED": out.get("halted", ""), "RUN_ID": "991"}))

    def test_a_dispatch_goes_on(self):
        for workflow in LABEL_STARTS:
            with self.subTest(workflow=workflow):
                results, outputs, writes = self.run_start(workflow, {"repos/o/r/issues/7": {"labels": []}})
                self.assertEqual((outputs, writes), ({"halted": "", "go": "true"}, []))

    def test_a_dispatch_under_a_halt_is_held_as_this_run(self):
        # factory-start's own dispatch too: a halt that arrived after it looked holds the run here.
        for workflow in LABEL_STARTS:
            with self.subTest(workflow=workflow):
                results, outputs, writes = self.run_start(workflow, self.HALTED)
                self.assertEqual([r.returncode for r in results], [0, 0], [r.stderr for r in results])
                self.assertEqual(outputs, {"halted": "factory:stop", "go": "false"})
                body, = [w["fields"]["body"] for w in writes]
                self.assertTrue(body.startswith(
                    f'<!-- factory-held: {{"workflow":"{workflow}","item":7,"run":991}} -->\n'), body)


class Release(Steps):
    def release(self, sender, data=DATA):
        (r,), _, writes = self.run_steps(data, {"APP_TOKEN": "app", "ISSUE": "7", "DEFAULT_BRANCH": "main",
                                                       "SENDER": sender["login"],
                                                       "SENDER_TYPE": sender["type"]},
                                         (step("factory-release.yml", "Start the triaged stage"), {}))
        return r, writes

    def test_only_cd_releases(self):
        for who in (PM,):
            with self.subTest(who=who["login"]):
                r, writes = self.release(who)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual([w["call"] for w in writes], [
                    ["issue", "edit", "7", "--remove-label", "factory:go"],
                    ["issue", "comment", "7", "--body",
                     "Not released: only CD's `factory:go` releases an issue. <sub>factory release · [run](https://run)</sub>"]])

    def test_cd_goes_on(self):
        # Past the check, the release lifts a halt and reads the issue's labels, which the fixture hasn't: the step
        # stops there.
        r, writes = self.release(CD)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(writes, [])
        self.assertIn("HTTP 404", r.stderr)
        self.assertNotIn("isn't known", r.stdout)

    def test_a_failed_check_fails_the_step(self):
        r, writes = self.release(CD, data="not json")
        self.assertEqual(r.returncode, 1)
        self.assertIn("::error::whether @cd is CD isn't known (people.py)", r.stdout)
        self.assertEqual(writes, [])


class GateRetry(Steps):
    def test_only_cds_label_asks_again(self):
        # The halt step's answer (GateRequestHalt): the request step doesn't ask again.
        for requester, is_cd, want in (("pm", "no", "refused"), ("cd", "yes", "on")):
            with self.subTest(requester=requester):
                (r,), _, writes = self.run_steps(
                    {}, {"APP_TOKEN": "app", "PR": "5", "REQUESTER": requester, "REQUESTER_IS_CD": is_cd,
                         "RELEASE_BRANCH": "", "DEFAULT_BRANCH": "main", "APP_ID": "1"},
                    (step("factory-gate.yml", "Build the request"), {}))
                said = [w["fields"]["body"] for w in writes if w.get("method") == "POST"]
                if want == "refused":
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertEqual(said, ["Not asked: only CD's `factory:gate-retry` asks for a gate run again. "
                                            "<sub>factory gate request · [run](https://run)</sub>"])
                else:
                    # Past the check, it reads the PR, which the fixture hasn't: the step stops there.
                    self.assertEqual((r.returncode, said), (1, []))
                    self.assertIn("HTTP 404", r.stderr)
                    self.assertNotIn("isn't known", r.stdout)



class GateRequestHalt(Steps):
    HALTED = {"repos/o/r/pulls/45": {"head": {"ref": "factory/7-impl"}},
              "repos/o/r/issues/7": {"labels": [{"name": "factory:stop"}]}, "repos/o/r/issues/45": {"labels": []},
              "repos/o/r/pulls?state=open&per_page=100": [{"number": 45, "head": {"ref": "factory/7-impl",
                                                                                 "repo": {"full_name": "o/r"}}}],
              "repos/o/r/issues/7/comments?per_page=100": []}

    def request(self, requester, released=""):
        return self.run_steps({**DATA, **self.HALTED}, {"PR": "45", "REQUESTER": requester, "RELEASED": released,
                                                            "RUN_ID": "991", "READ_TOKEN": "job"},
                              (step("factory-gate.yml", "Hold or lift a halt"), {}))

    def test_cds_merge_of_the_release_pr_lifts_it(self):
        # factory-advance's release-gate run has the release branch's ref, so the request lifts the halt for it.
        (r,), outputs, writes = self.request("", released="41")
        self.assertEqual((r.returncode, outputs), (0, {}), r.stderr)
        self.assertEqual(writes[0]["path"], "repos/o/r/issues/7/labels/factory:stop")
        self.assertIn("you merged #41", writes[-1]["fields"]["body"])

    def test_the_factorys_own_request_is_held(self):
        (r,), outputs, writes = self.request("")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(outputs, {"held": "true"})
        self.assertTrue(writes[0]["fields"]["body"].startswith(
            '<!-- factory-held: {"workflow":"factory-gate.yml","item":45,"run":991} -->'))

    def test_cds_gate_retry_lifts_it(self):
        (r,), outputs, writes = self.request("cd")
        self.assertEqual((r.returncode, outputs), (0, {"requester_is_cd": "yes"}), r.stderr)
        self.assertEqual(writes[0]["path"], "repos/o/r/issues/7/labels/factory:stop")
        self.assertIn("you added `factory:gate-retry` on #45", writes[-1]["fields"]["body"])

    def test_a_failed_check_fails_the_step(self):
        # Swallowed as "not CD", the request would go on under the halt: a requester skips the hold.
        self.HALTED = {**self.HALTED, "users/cd": "not a user"}
        (r,), outputs, writes = self.request("cd")
        self.assertEqual((r.returncode, outputs, writes), (1, {}, []))
        self.assertIn("::error::whether @cd is CD isn't known (people.py)", r.stdout)

    def test_anyone_elses_lifts_nothing(self):
        (r,), outputs, writes = self.request("pm")
        self.assertEqual((r.returncode, outputs, writes), (0, {"requester_is_cd": "no"}, []), r.stderr)

    def test_the_answer_is_asked_once_for_the_job(self):
        steps = {s["name"]: s for s in jobs("factory-gate.yml")["prepare"]["steps"] if "name" in s}
        self.assertIn("people.py is-cd", steps["Hold or lift a halt"]["run"])
        for name in ("Find a release gate's pinned branch", "Build the request"):
            self.assertNotIn("people.py", steps[name]["run"])
            self.assertEqual(steps[name]["env"]["REQUESTER_IS_CD"], "${{ steps.halt.outputs.requester_is_cd }}")


# What makes a run's ref a PR's merge ref (refs/pull/<n>/merge), even after the merge: an environment's branch rule
# refuses it, so a job on one of these holds no environment (run 49261915661: advance in the writer environment).
MERGE_REF_EVENTS = {"pull_request", "pull_request_review", "pull_request_review_comment"}


def triggers(workflow):
    on = yaml.safe_load((WORKFLOWS / workflow).read_text())[True]
    return set([on] if isinstance(on, str) else on)


def dispatch_inputs(workflow):
    return yaml.safe_load((WORKFLOWS / workflow).read_text())[True]["workflow_dispatch"]["inputs"]


class Advance(Steps):
    """CD's merge of a factory PR into the default branch, in two hops. factory-advance, on the merge's pull_request
    event, works out the route from the branch once and dispatches factory-merged on the default branch, which lifts a
    halt on the issue as the App, says what comes next, then starts it (release-gate's merges into the release branch:
    test_release_gates, and the request's lift above)."""

    HALTED = {"repos/o/r/issues/7": {"labels": [{"name": "factory:stop"}]}, "repos/o/r/issues/7/comments?per_page=100": [],
              "repos/o/r/pulls?state=open&per_page=100": []}
    PLAN = "docs/current_work/sdlc-lite/d12_widget_plan.md"
    FILES = {"repos/o/r/pulls/45/files": [{"status": "modified", "filename": "docs/_index.md"},
                                          {"status": "added", "filename": PLAN}]}

    def dispatches(self, writes):
        """Each `gh workflow run` logged, as (workflow, inputs, token), its inputs held to what the workflow declares:
        the fake gh takes any, where GitHub refuses an undeclared or missing one."""
        out = []
        for w in writes:
            call = w.get("call", [])
            if call[:2] != ["workflow", "run"]:
                continue
            self.assertEqual(call[3:5], ["--ref", "main"], call)
            pairs = call[5:]
            self.assertEqual(pairs[::2], ["-f"] * (len(pairs) // 2), call)
            inputs = dict(kv.split("=", 1) for kv in pairs[1::2])
            declared = dispatch_inputs(call[2])
            self.assertLessEqual(set(inputs), set(declared), call)
            self.assertLessEqual({k for k, v in declared.items() if v.get("required")}, set(inputs), call)
            out.append((call[2], inputs, w["token"]))
        return out

    def advance(self, head_ref, body="", release_branch=""):
        route, hand_on = step("factory-advance.yml", "Route the merge"), step("factory-advance.yml", "Hand the merge on")
        env = {"PR": "45", "BODY": body, "RELEASE_BRANCH": release_branch, "DEFAULT_BRANCH": "main", "GH_TOKEN": "job"}
        return self.run_steps(DATA, {"HEAD_REF": head_ref, **env}, (route, {}),
                              (hand_on, lambda out: {"ROUTE": out["route"], "ISSUE": out["issue"]} if out.get("route") else None))

    def merged(self, inputs, data=None):
        """factory-merged's steps, with the inputs advance dispatched it with."""
        lift, start = step("factory-merged.yml", "Lift a halt"), step("factory-merged.yml", "Start what comes next")
        env = {"ISSUE": inputs["issue_number"], "PR": inputs["pr"], "DEFAULT_BRANCH": "main"}
        return self.run_steps({**DATA, **self.HALTED, **self.FILES, **(data or {})}, env, (lift, {"GH_TOKEN": "app"}),
                              (start, {"ROUTE": inputs["route"], "CHECKLIST_B64": inputs.get("checklist_b64", ""),
                                       "RELEASE": inputs.get("release", "false"), "GH_TOKEN": "job", "APP_TOKEN": "app"}))

    def test_the_merge_events_job_holds_no_environment(self):
        # The writer environment refuses a merge ref, so advance only dispatches, with the job's token; the App key and
        # every environment stay in workflows a dispatch runs on the default branch.
        for path in sorted(WORKFLOWS.glob("factory-*.yml")):
            if not triggers(path.name) & MERGE_REF_EVENTS:
                continue
            with self.subTest(workflow=path.name):
                for name, job in jobs(path.name).items():
                    self.assertNotIn("environment", job, f"{name} runs on a merge ref")
                self.assertNotIn("FACTORY_APP_PRIVATE_KEY", path.read_text())
        self.assertEqual(triggers("factory-advance.yml"), {"pull_request"})
        self.assertEqual(jobs("factory-advance.yml")["advance"]["permissions"], {"actions": "write", "contents": "read"})
        self.assertEqual(triggers("factory-merged.yml"), {"workflow_dispatch"})
        start = jobs("factory-merged.yml")["start"]
        self.assertEqual((start["environment"], start["runs-on"]), ("factory-writer", "ubuntu-latest"))

    def test_each_merge_is_handed_on_once(self):
        for kind in ("spec", "plan", "split", "impl"):
            with self.subTest(kind=kind):
                results, outputs, writes = self.advance(f"factory/7-{kind}", body="A direct fix.")
                self.assertEqual([r.returncode for r in results], [0, 0], [r.stderr for r in results])
                self.assertEqual(outputs, {"issue": "7", "route": kind})
                # It posts nothing: one dispatch, with the job's token, is all it does.
                self.assertEqual(len(writes), 1, writes)
                self.assertEqual(self.dispatches(writes),
                                 [("factory-merged.yml", {"pr": "45", "issue_number": "7", "route": kind}, "job")])

    def test_another_branch_starts_nothing(self):
        results, outputs, writes = self.advance("factory/7-review")
        self.assertEqual(([r.returncode for r in results], outputs, writes), ([0], {}, []))

    def test_merged_lifts_says_then_starts(self):
        # The lift first, so the stage never meets the halt; the dispatch last, so a run that failed before it started
        # nothing and its re-run starts the stage once.
        starts = {"spec": [("factory-plan.yml", {"issue_number": "7"})],
                  "plan": [("factory-implement.yml", {"issue_number": "7", "plan": self.PLAN})],
                  "split": [("factory-split.yml", {"pr": "45"})],
                  "impl": []}
        for kind, want in starts.items():
            with self.subTest(kind=kind):
                results, _, writes = self.merged({"pr": "45", "issue_number": "7", "route": kind})
                self.assertEqual([r.returncode for r in results], [0, 0], [r.stderr for r in results])
                self.assertEqual((writes[0]["path"], writes[0]["token"]), ("repos/o/r/issues/7/labels/factory:stop", "app"))
                lift = [w for w in writes if "you merged #45" in str(w.get("fields", {}).get("body", ""))]
                self.assertEqual([w["token"] for w in lift], ["app"])
                notices = [w for w in writes if w.get("call", [""])[:2] == ["issue", "comment"]]
                self.assertTrue(all(w["token"] == "app" for w in notices), notices)
                self.assertEqual(len(notices), 1 if kind in ("spec", "plan") else 0)
                self.assertEqual([(wf, inputs) for wf, inputs, token in self.dispatches(writes)], want)
                kinds = ["dispatch" if w.get("call", [""])[:2] == ["workflow", "run"] else
                         "notice" if w in notices else "lift" for w in writes]
                self.assertEqual(kinds, sorted(kinds, key=["lift", "notice", "dispatch"].index), kinds)
                self.assertEqual(kinds.count("dispatch"), len(want))
                self.assertTrue(all(w["token"] == "job" for w in writes if w.get("call", [""])[:2] == ["workflow", "run"]))

    def test_a_plan_pr_that_added_no_plan_starts_nothing(self):
        results, _, writes = self.merged({"pr": "45", "issue_number": "7", "route": "plan"},
                                         {"repos/o/r/pulls/45/files": [{"status": "modified", "filename": self.PLAN}]})
        self.assertEqual(results[-1].returncode, 1)
        self.assertIn("PR #45 added no plan", results[-1].stdout)
        self.assertEqual([w for w in writes if "call" in w], [], "no notice, no dispatch")

    def test_a_large_body_passes_only_its_checklist_to_the_filer(self):
        # An execution PR's body may be up to 60,000 bytes, more than a dispatch's inputs hold once encoded: only
        # the checklist goes, through factory-merged to factory-follow-ups, which reads it as it would the body.
        import base64
        import follow_ups
        body = (follow_ups.EXECUTE_MARKER + "\n<!-- factory-release v1 -->\n" + "Long brief. " * 6000 + "\n" + follow_ups.OPEN
                + "\n- [x] **F1: Cache the export**: Later.\n- [ ] **F2: Drop the flag**: Later.\n" + follow_ups.CLOSE + "\n")
        self.assertGreater(len(body), 60000)
        results, _, writes = self.advance("factory/7-impl", body=body, release_branch="release/production")
        self.assertEqual([r.returncode for r in results], [0, 0], [r.stderr for r in results])
        (workflow, handed, _), = self.dispatches(writes)
        self.assertEqual((workflow, handed["route"], handed["release"]), ("factory-merged.yml", "impl", "true"))
        self.assertLess(len(handed["checklist_b64"]), 1000)
        results, _, writes = self.merged(handed)
        self.assertEqual([r.returncode for r in results], [0, 0], [r.stderr for r in results])
        (follow, filed, token), (release, released, _) = self.dispatches(writes)
        self.assertEqual((follow, filed["pr"], token), ("factory-follow-ups.yml", "45", "job"))
        self.assertEqual(filed["checklist_b64"], handed["checklist_b64"])
        self.assertEqual((release, released), ("factory-release-pr.yml", {"pr": "45"}))
        # The filer's step reads that input, and finds the checklist as merged.
        filer = step("factory-follow-ups.yml", "File the follow-ups and start triage")
        self.assertEqual(filer["env"]["CHECKLIST_B64"], "${{ inputs.checklist_b64 }}")
        text = base64.b64decode(filed["checklist_b64"]).decode()
        self.assertTrue(text.startswith(follow_ups.EXECUTE_MARKER))
        self.assertEqual([(i["id"], i["checked"]) for i in follow_ups.parse(text)], [("F1", True), ("F2", False)])

    def test_an_impl_pr_without_a_checklist_or_release_only_lifts(self):
        results, _, writes = self.advance("factory/7-impl", body="A direct fix. <!-- factory-release v1 -->")
        (_, handed, _), = self.dispatches(writes)
        # No release branch: the marker asks for nothing.
        self.assertEqual(handed, {"pr": "45", "issue_number": "7", "route": "impl"})
        results, _, writes = self.merged(handed)
        self.assertEqual([r.returncode for r in results], [0, 0], [r.stderr for r in results])
        self.assertEqual(self.dispatches(writes), [])
        self.assertIn("No follow-up checklist in PR #45.", results[-1].stdout)
        self.assertEqual(writes[0]["path"], "repos/o/r/issues/7/labels/factory:stop")


class Listener(Steps):
    """factory-pause-stop.yml's job: CD's factory:stop, on the issue or a PR, stops or lifts by the issue's labels."""

    ISSUE = {"repos/o/r/pulls?state=open&per_page=100": [{"number": 45, "head": {"ref": "factory/7-impl",
                                                                                "repo": {"full_name": "o/r"}}}],
             "repos/o/r/issues/45": {"labels": []}}

    def listen(self, who, data, action, number="7", head_ref="", label="factory:stop"):
        check, act = step("factory-pause-stop.yml", "Is it CD's"), step("factory-pause-stop.yml", "Stop or lift")
        runs = {f"repos/o/r/actions/runs?status={s}&per_page=100": {"workflow_runs": []}
                for s in ("queued", "pending", "requested", "in_progress", "waiting")}
        return self.run_steps(
            {**DATA, **runs, **self.ISSUE, **data},
            {"SENDER": who["login"], "SENDER_TYPE": who["type"], "ACTIONS_TOKEN": "job"},
            (check, {}), (act, lambda out: {"CD": out["cd"], "ACTION": action, "LABEL": label,
                                            "NUMBER": number, "HEAD_REF": head_ref}))

    def test_anyone_elses_change_is_put_back(self):
        for action, write in (("labeled", {"method": "DELETE", "path": "repos/o/r/issues/7/labels/factory:stop"}),
                              ("unlabeled", {"method": "POST", "path": "repos/o/r/issues/7/labels"})):
            with self.subTest(action=action):
                results, _, writes = self.listen(PM, {}, action)
                self.assertEqual([r.returncode for r in results], [0, 0], [r.stderr for r in results])
                self.assertEqual({k: writes[0][k] for k in write}, write)
                self.assertIn("Put back: only CD's `factory:stop` stops the factory or lifts it.", writes[1]["fields"]["body"])
                self.assertEqual(len(writes), 2)

    def test_cds_label_on_a_pr_goes_to_the_issue_and_stops(self):
        halted = {"repos/o/r/issues/7": {"labels": [{"name": "factory:stop"}]},
                  "repos/o/r/issues/7/comments?per_page=100": []}
        results, _, writes = self.listen(CD, halted, "labeled", number="45", head_ref="factory/7-impl")
        self.assertEqual([r.returncode for r in results], [0, 0], [r.stderr for r in results])
        self.assertEqual(writes[0], {"method": "POST", "path": "repos/o/r/issues/7/labels",
                                     "fields": {"labels[]": "factory:stop"}, "token": "t"})
        self.assertTrue(writes[1]["fields"]["body"].startswith('<!-- factory-halt: {"label":"factory:stop"} -->'))

    def test_cd_taking_it_off_reruns_what_it_held(self):
        app = json.loads((FACTORY / "factory.json").read_text())["app"]["user_id"]
        lifted = {"repos/o/r/issues/7": {"labels": []}, "repos/o/r/issues/7/comments?per_page=100": [
            {"id": 1, "user": {"id": app, "type": "Bot"},
             "body": '<!-- factory-halt: {"v":1,"label":"factory:stop"} -->\n'
                     '<!-- factory-held: {"v":1,"workflow":"factory-implement.yml","item":7,"run":101} -->\nStopped.'}]}
        results, _, writes = self.listen(CD, lifted, "unlabeled")
        self.assertEqual([r.returncode for r in results], [0, 0], [r.stderr for r in results])
        self.assertEqual([(w["path"], w["token"]) for w in writes if w["path"].endswith("/rerun")],
                         [("repos/o/r/actions/runs/101/rerun", "job")])
        self.assertTrue(writes[-1]["fields"]["body"].startswith('<!-- factory-lift: {} -->'))

    def test_cds_pause_on_the_issue_pauses_it(self):
        paused = {"repos/o/r/issues/7": {"labels": [{"name": "factory:pause"}]},
                  "repos/o/r/issues/7/comments?per_page=100": []}
        results, _, writes = self.listen(CD, paused, "labeled", label="factory:pause")
        self.assertEqual([r.returncode for r in results], [0, 0], [r.stderr for r in results])
        self.assertTrue(writes[0]["fields"]["body"].startswith('<!-- factory-halt: {"label":"factory:pause"} -->'))
        self.assertIn("**`factory:pause`:** the factory has paused on this issue.", writes[0]["fields"]["body"])

    def test_the_listener_takes_both_labels(self):
        cond = jobs("factory-pause-stop.yml")["halt"]["if"]
        self.assertIn("github.event.label.name == 'factory:stop' || github.event.label.name == 'factory:pause'", cond)

    def test_a_pr_that_isnt_the_factorys_is_left_alone(self):
        results, _, writes = self.listen(CD, {}, "labeled", number="45", head_ref="feature/x")
        self.assertEqual(([r.returncode for r in results], writes), ([0, 0], []))

if __name__ == "__main__":
    unittest.main()
