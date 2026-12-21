"""Tests for knowledge_record.py: the record of which knowledge files a run's agents opened, from the runtime's own
records (the execution file, or the session files), and the dropdown the writer renders from it. The fixtures are
hand-written in the shapes Claude Code 2.1.316 (the pinned action's) writes: never trimmed from a real transcript."""

import datetime
import json
import os
import pathlib
import sys
import tempfile
import unittest

FACTORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY))

import implement_guard as guard  # noqa: E402
import knowledge_record as kr  # noqa: E402
import run_metrics  # noqa: E402

WS = "/__w/repo/repo"
K = f"{WS}/ops/sdlc/knowledge"
FILES = ["agent-context-map.yaml", "README.md", "coding/a.yaml", "coding/b.yaml", "coding/deep/c.yaml", "testing/t.yaml"]


def use(uid, tool, **inp):
    return {"type": "tool_use", "id": uid, "name": tool, "input": inp}


def res(uid, error=None):
    block = {"type": "tool_result", "tool_use_id": uid, "content": "text"}
    if error is not None:
        block["is_error"] = error
    return block


def assistant(*blocks, parent=None, **extra):
    return {"type": "assistant", "parent_tool_use_id": parent, "message": {"role": "assistant", "content": list(blocks)},
            **extra}


def user(*blocks, parent=None, **extra):
    return {"type": "user", "parent_tool_use_id": parent, "message": {"role": "user", "content": list(blocks)}, **extra}


def knowledge():
    return kr.Knowledge(FILES, WS)


class Opened(unittest.TestCase):
    """What counts as opening a knowledge file."""

    def run_of(self, *calls, errors=(), unanswered=()):
        run = kr.Run("subagent")
        for i, (name, inp) in enumerate(calls):
            run.uses[f"t{i}"] = (name, inp)
        run.results = {f"t{i}" for i in range(len(calls)) if i not in unanswered}
        run.errors = {f"t{i}" for i in errors}
        return kr.opened(run, knowledge(), WS)

    def test_a_call_cut_off_before_its_result_opened_nothing(self):
        self.assertEqual(self.run_of(("Read", {"file_path": f"{K}/coding/a.yaml"}), unanswered=(0,)), set())
        self.assertEqual(self.run_of(("Bash", {"command": "cat ops/sdlc/knowledge/coding/a.yaml"}), unanswered=(0,)), set())
        # Nor does its cd move the next call.
        self.assertEqual(self.run_of(("Bash", {"command": "cd ops/sdlc/knowledge"}), ("Bash", {"command": "cat coding/a.yaml"}),
                                     unanswered=(0,)), set())
        # A Bash command that failed: grep finding nothing exits 1 having read the file; anything else may have been
        # refused or found nothing to open.
        self.assertEqual(self.run_of(("Bash", {"command": "grep -n x ops/sdlc/knowledge/coding/a.yaml"}), errors=(0,)),
                         {"coding/a.yaml"})
        self.assertEqual(self.run_of(("Bash", {"command": "cat ops/sdlc/knowledge/coding/a.yaml"}), errors=(0,)), set())
        # A grep after && in a command that failed may never have run: what came before it may be what failed.
        self.assertEqual(self.run_of(("Bash", {"command": "test -e x && grep -n y ops/sdlc/knowledge/coding/a.yaml"}),
                                     errors=(0,)), set())
        # Nor may one on the line after a line that ends in &&.
        self.assertEqual(self.run_of(("Bash", {"command": "false &&\ngrep -n y ops/sdlc/knowledge/coding/a.yaml"}),
                                     errors=(0,)), set())
        # A cd that may not have run leaves the next call's directory unknown too.
        self.assertEqual(self.run_of(("Bash", {"command": "false && cd ops/sdlc/knowledge; true"}),
                                     ("Bash", {"command": "cat coding/a.yaml"})), set())

    def test_read_counts_unless_it_failed(self):
        self.assertEqual(self.run_of(("Read", {"file_path": f"{K}/coding/a.yaml"})), {"coding/a.yaml"})
        self.assertEqual(self.run_of(("Read", {"file_path": f"{K}/coding/a.yaml"}), errors=(0,)), set())
        # Relative to the workspace, and normalized as text.
        self.assertEqual(self.run_of(("Read", {"file_path": "ops/sdlc/knowledge/coding/../testing/t.yaml"})), {"testing/t.yaml"})

    def test_paths_outside_the_knowledge_directory_never_count(self):
        for path in (f"{K}/../knowledge/coding/a.yaml/../../../../etc/passwd", f"{K}/../../../../other/ops/sdlc/knowledge/coding/a.yaml",
                     "/elsewhere/ops/sdlc/knowledge/coding/a.yaml", f"{K}/coding/missing.yaml", "~/ops/sdlc/knowledge/coding/a.yaml",
                     "$HOME/coding/a.yaml", f"{K}/coding"):
            with self.subTest(path=path):
                self.assertEqual(self.run_of(("Read", {"file_path": path})), set())

    def test_bash_reading_commands(self):
        for command, found in [
                ("sed -n '1,80p' ops/sdlc/knowledge/coding/a.yaml", {"coding/a.yaml"}),
                (f"cat {K}/coding/a.yaml {K}/testing/t.yaml | head -5", {"coding/a.yaml", "testing/t.yaml"}),
                ("LC_ALL=C grep -n x ops/sdlc/knowledge/testing/t.yaml", {"testing/t.yaml"}),
                ("/usr/bin/nl ops/sdlc/knowledge/coding/b.yaml", {"coding/b.yaml"}),
                # A glob, as the shell expands it: * doesn't cross a /.
                ("cat ops/sdlc/knowledge/coding/*.yaml", {"coding/a.yaml", "coding/b.yaml"}),
                ("cd ops/sdlc/knowledge && cat coding/b.yaml", {"coding/b.yaml"}),
                ("echo x; tail -3 ops/sdlc/knowledge/coding/a.yaml", {"coding/a.yaml"}),
                ("echo ops/sdlc/knowledge/coding/a.yaml", set()),
                ("ls ops/sdlc/knowledge/coding/a.yaml", set()),
                ("git show HEAD:ops/sdlc/knowledge/coding/a.yaml", set()),
                ("grep -rn x ops/sdlc/knowledge/", set()),
                ('cat "ops/sdlc/knowledge/coding/a.yaml"', {"coding/a.yaml"}),
                ("python3 -c 'open(\"ops/sdlc/knowledge/coding/a.yaml\")'", set()),
                # grep's first operand is its pattern, and a redirection's target is written.
                ("rg -F ops/sdlc/knowledge/agent-context-map.yaml .claude/agents", set()),
                ("grep -rn ops/sdlc/knowledge/coding/a.yaml ops/sdlc/knowledge/coding/b.yaml", {"coding/b.yaml"}),
                ("grep -e x ops/sdlc/knowledge/coding/a.yaml", {"coding/a.yaml"}),
                ("grep --regexp=x ops/sdlc/knowledge/coding/a.yaml", {"coding/a.yaml"}),
                ("cat ops/sdlc/knowledge/coding/a.yaml > ops/sdlc/knowledge/coding/b.yaml", {"coding/a.yaml"}),
                ("head -5 ops/sdlc/knowledge/coding/a.yaml 2>/dev/null", {"coding/a.yaml"}),
                # An option's value isn't a file it reads, and grep's pattern given by -e leaves every operand a file.
                ("rg -e ops/sdlc/knowledge/agent-context-map.yaml .claude/agents", set()),
                ("grep -C 2 x ops/sdlc/knowledge/coding/a.yaml", {"coding/a.yaml"}),
                ("sed -e 1p ops/sdlc/knowledge/coding/a.yaml", {"coding/a.yaml"}),
                # What runs only when the command before it failed may never have run; a subshell's cd stays in it.
                ("test -f README.md || cat ops/sdlc/knowledge/coding/a.yaml", set()),
                ("cat ops/sdlc/knowledge/coding/a.yaml || echo missing", {"coding/a.yaml"}),
                # After &&, a command ran only if what came before it succeeded: the whole command's success says so
                # unless a later ; & || or line could have let it succeed anyway.
                ("test -e x && cat ops/sdlc/knowledge/coding/a.yaml; true", set()),
                ("test -e x && cat ops/sdlc/knowledge/coding/a.yaml || true", set()),
                ("test -e x && cat ops/sdlc/knowledge/coding/a.yaml &\nwait", set()),
                ("test -e x && cat ops/sdlc/knowledge/coding/a.yaml\necho done", set()),
                ("test -e x && cat ops/sdlc/knowledge/coding/a.yaml | head -3", {"coding/a.yaml"}),
                ("test -e x && cat ops/sdlc/knowledge/coding/a.yaml && echo ok", {"coding/a.yaml"}),
                ("true; test -e x && cat ops/sdlc/knowledge/coding/a.yaml", {"coding/a.yaml"}),
                ("cat ops/sdlc/knowledge/coding/a.yaml && echo ok; true", {"coding/a.yaml"}),
                # A group, a background list, a fallback after a group, and a pipe after one all hide whether what was
                # skippable ran.
                ("false && (echo start; cat ops/sdlc/knowledge/coding/a.yaml); true", set()),
                ("false && cat ops/sdlc/knowledge/coding/a.yaml &", set()),
                ("false && (cat ops/sdlc/knowledge/coding/a.yaml) || true", set()),
                ("(false && cat ops/sdlc/knowledge/coding/a.yaml) | head", set()),
                # A group's reads that something in it could have skipped never count: the rule stays simple, and
                # the record may undercount.
                ("(cd ops/sdlc/knowledge && cat coding/a.yaml)", set()),
                ("echo hi; cd ops/sdlc/knowledge && cat coding/a.yaml", {"coding/a.yaml"}),
                ("test -e x && cat ops/sdlc/knowledge/coding/a.yaml;", {"coding/a.yaml"}),
                # || skips a whole pipeline after it, and a cd after it may not have run.
                ("true || printf x | cat ops/sdlc/knowledge/coding/a.yaml", set()),
                ("true || cd ops/sdlc/knowledge\ncat coding/a.yaml", set()),
                ("(false && cat ops/sdlc/knowledge/coding/a.yaml)|head", set()),
                ("echo $(false && cat ops/sdlc/knowledge/coding/a.yaml)", set()),
                # A file descriptor attached to a redirection is the redirection's; one apart from it is an argument.
                ("jq --arg name 2>/dev/null value '$name' ops/sdlc/knowledge/coding/b.yaml", {"coding/b.yaml"}),
                ("grep -e 2 >/dev/null --exclude ops/sdlc/knowledge/coding/a.yaml README.md", set()),
                # jq -n reads no input files.
                ("jq -n '$x' ops/sdlc/knowledge/coding/a.yaml", set()),
                ("jq -nr --rawfile d ops/sdlc/knowledge/coding/b.yaml '$d'", {"coding/b.yaml"}),
                # A backslash continues a line; a brace group's and backticks' separators stay inside them.
                ("false && \\\ncat ops/sdlc/knowledge/coding/a.yaml; true", set()),
                ("true || { :; cat ops/sdlc/knowledge/coding/a.yaml; }", set()),
                ("true || echo `:; cat ops/sdlc/knowledge/coding/a.yaml; :`", set()),
                # A continued line joins with nothing between: one word, not two.
                ("cat ops/sdlc/knowledge/coding/a.yaml\\\n.bak", set()),
                # A descriptor duplication is a redirection; a brace that's an argument is no group.
                ("jq --rawfile doc 2>&1 ops/sdlc/knowledge/coding/b.yaml '$doc'", {"coding/b.yaml"}),
                ("rg -F '{' ops/sdlc/knowledge/coding/a.yaml", {"coding/a.yaml"}),
                ("jq -Rn 'inputs' ops/sdlc/knowledge/coding/b.yaml", {"coding/b.yaml"}),
                # A compound command's body may run never, or many times: its reads never count, and the command
                # after its closer reads as before.
                ("if false; then\n  cat ops/sdlc/knowledge/coding/a.yaml\nfi", set()),
                ("if test -f x; then cat ops/sdlc/knowledge/coding/a.yaml; fi", set()),
                ("for f in a; do\n cat ops/sdlc/knowledge/coding/a.yaml\ndone\ncat ops/sdlc/knowledge/coding/b.yaml",
                 {"coding/b.yaml"}),
                ("case x in y) cat ops/sdlc/knowledge/coding/a.yaml ;; esac", set()),
                # A nested opener after then is still an opener: the inner fi leaves the outer if open.
                ("if false; then if true; then :; fi; cat ops/sdlc/knowledge/coding/a.yaml; fi", set()),
                # A line that ends with a group ends its list: the next line's read is certain.
                ("(echo ok)\ncat ops/sdlc/knowledge/coding/a.yaml", {"coding/a.yaml"}),
                # A cd that may not have run leaves the directory unknown.
                ("false && cd ops/sdlc/knowledge; cat coding/a.yaml", set()),
                (f"false && cd ops/sdlc/knowledge; cat {WS}/ops/sdlc/knowledge/coding/b.yaml", {"coding/b.yaml"}),
                # jq's --arg takes a name and a value, neither a file; --rawfile's second word is a file it reads.
                ("jq -n --arg path ops/sdlc/knowledge/coding/a.yaml '$path'", set()),
                ("jq -n --argjson n 1 --rawfile doc ops/sdlc/knowledge/coding/b.yaml '$doc'", {"coding/b.yaml"}),
                # A redirection between an option and its value is the shell's: its target is written, never read.
                ("jq -n --arg name >ops/sdlc/knowledge/coding/a.yaml value '$name'", set()),
                ("(cd api && pwd); cat ops/sdlc/knowledge/coding/a.yaml", {"coding/a.yaml"}),
                ("x=$(cd ops/sdlc/knowledge && ls); cat ops/sdlc/knowledge/coding/b.yaml", {"coding/b.yaml"}),
                # A heredoc's body is data; the command after its delimiter isn't.
                ("cat > notes.md <<'EOF'\ncat ops/sdlc/knowledge/coding/a.yaml\nEOF\ncat ops/sdlc/knowledge/coding/b.yaml",
                 {"coding/b.yaml"}),
                ("cat <<< ops/sdlc/knowledge/coding/a.yaml; cat ops/sdlc/knowledge/coding/b.yaml", {"coding/b.yaml"})]:
            with self.subTest(command=command):
                self.assertEqual(self.run_of(("Bash", {"command": command})), found)

    def test_a_cd_carries_to_the_next_call(self):
        self.assertEqual(self.run_of(("Bash", {"command": "cd ops/sdlc/knowledge"}), ("Bash", {"command": "cat coding/a.yaml"})),
                         {"coding/a.yaml"})

    def test_grep_on_a_file_counts_and_on_a_directory_doesnt(self):
        self.assertEqual(self.run_of(("Grep", {"pattern": "x", "path": f"{K}/testing/t.yaml"})), {"testing/t.yaml"})
        self.assertEqual(self.run_of(("Grep", {"pattern": "x", "path": f"{K}/testing"})), set())
        self.assertEqual(self.run_of(("Glob", {"pattern": "**/*.yaml", "path": K})), set())

    def test_the_map_is_seen_apart(self):
        self.assertEqual(self.run_of(("Read", {"file_path": f"{K}/agent-context-map.yaml"})), {kr.MAP})
        self.assertNotIn(kr.MAP, knowledge().files)

    def test_named(self):
        k = knowledge()
        self.assertEqual(k.named("Read [sdlc-root]/knowledge/coding/a.yaml and ops/sdlc/knowledge/testing/t.yaml first."),
                         {"coding/a.yaml", "testing/t.yaml"})
        # Only by its path under the knowledge directory: a bare name could be anything. The whole path: a backup
        # beside it isn't it, and sentence punctuation after it doesn't hide it.
        self.assertEqual(k.named("coding/a.yaml, and agent-context-map.yaml"), set())
        self.assertEqual(k.named("ops/sdlc/knowledge/coding/a.yaml.bak and ops/sdlc/knowledge/coding/a.yaml-old"), set())
        self.assertEqual(k.named("Read `ops/sdlc/knowledge/coding/a.yaml`. Then ops/sdlc/knowledge/testing/t.yaml."),
                         {"coding/a.yaml", "testing/t.yaml"})


def execution_events():
    """An orchestrator that read one file and dispatched three runs: one typed on its records, one typed only by its
    Agent call, and one no record types."""
    prompt = "Knowledge for this task: read what bears on it before you start.\n- ops/sdlc/knowledge/coding/a.yaml: quality"
    return [
        {"type": "system", "subtype": "init", "claude_code_version": "2.1.316"},
        assistant(use("toolu_A1", "Agent", subagent_type="code-reviewer", description="review", prompt=prompt),
                  use("toolu_A2", "Agent", subagent_type="sdet", description="tests", prompt="Write the tests."),
                  use("toolu_O1", "Read", file_path=f"{K}/testing/t.yaml")),
        {"type": "system", "subtype": "task_started", "task_id": "a1", "tool_use_id": "toolu_A1",
         "subagent_type": "code-reviewer", "prompt": prompt, "task_type": "local_agent"},
        assistant(use("s1", "Read", file_path=f"{K}/coding/a.yaml"), use("s2", "Read", file_path=f"{K}/coding/b.yaml"),
                  use("s3", "Read", file_path=f"{K}/agent-context-map.yaml"), use("s4", "Grep", pattern="x", path=f"{K}/README.md"),
                  use("s5", "Bash", command="echo ops/sdlc/knowledge/testing/t.yaml"),
                  parent="toolu_A1", agent_id="a1", subagent_type="code-reviewer"),
        user(res("s1"), res("s2", error=True), res("s3", error=False), res("s4"), res("s5"),
             parent="toolu_A1", agent_id="a1", subagent_type="code-reviewer"),
        {"type": "tool_progress", "parent_tool_use_id": "toolu_A1"},
        assistant(use("s6", "Bash", command="cd ops/sdlc/knowledge && cat coding/*.yaml"), parent="toolu_A2"),
        user(res("s6"), parent="toolu_A2"),
        assistant(use("s7", "Read", file_path=f"{K}/testing/t.yaml"), parent="toolu_X9"),
        user(res("s7"), parent="toolu_X9"),
        user(res("toolu_O1")),
        {"type": "result", "subtype": "success"},
    ]


class FromExecution(unittest.TestCase):
    def test_the_record(self):
        rec = kr.build(kr.from_execution(execution_events()), knowledge(), WS, "execution")
        self.assertEqual(rec, {
            "v": 1, "source": "execution",
            "agents": [{"type": "code-reviewer", "runs": 1, "map": 1, "named": ["coding/a.yaml"],
                        "opened": {"README.md": 1, "coding/a.yaml": 1}},
                       {"type": "sdet", "runs": 1, "map": 0, "named": [], "opened": {"coding/a.yaml": 1, "coding/b.yaml": 1}}],
            "orchestrator": {"opened": {"testing/t.yaml": 1}},
            "unidentified": {"runs": 1, "opened": {"testing/t.yaml": 1}},
            "truncated": False})
        self.assertEqual(kr.checked(kr.compact(rec)), rec)

    def test_an_array_with_no_runtime_event_isnt_the_record(self):
        root, stamp, _ = stamp_and_tree(self)
        (root / "exec.json").write_text("[]")
        (root / "snap").mkdir()
        (root / "snap/files").write_text("coding/a.yaml\n")
        self.assertEqual(kr.record_run(root / "snap", stamp, WS, [str(root / "none")], str(root / "exec.json"))["source"],
                         "none")

    def test_runs_of_one_type_add_up(self):
        events = []
        for i in range(3):
            events += [assistant(use(f"A{i}", "Agent", subagent_type="code-reviewer", prompt="p")),
                       assistant(use(f"r{i}", "Read", file_path=f"{K}/coding/a.yaml"), parent=f"A{i}"),
                       user(res(f"r{i}"), parent=f"A{i}")]
        rec = kr.build(kr.from_execution(events), knowledge(), WS, "execution")
        self.assertEqual(rec["agents"], [{"type": "code-reviewer", "runs": 3, "map": 0, "named": [],
                                          "opened": {"coding/a.yaml": 3}}])

    def test_a_run_the_runtime_started_counts_with_no_record_of_its_own(self):
        events = [assistant(use("A1", "Agent", subagent_type="sdet", prompt="see ops/sdlc/knowledge/coding/a.yaml")),
                  {"type": "system", "subtype": "task_started", "tool_use_id": "A1", "task_id": "a1",
                   "subagent_type": "sdet", "prompt": "see ops/sdlc/knowledge/coding/a.yaml", "task_type": "local_agent"},
                  {"type": "system", "subtype": "task_started", "tool_use_id": "B1", "task_type": "local_bash"}]
        rec = kr.build(kr.from_execution(events), knowledge(), WS, "execution")
        self.assertEqual(rec["agents"], [{"type": "sdet", "runs": 1, "map": 0, "named": ["coding/a.yaml"], "opened": {}}])
        self.assertEqual(rec["unidentified"]["runs"], 0)

    def test_a_type_the_runtime_wouldnt_write_is_unidentified(self):
        events = [assistant(use("A1", "Agent", subagent_type="x y\n<b>", prompt="p")),
                  assistant(use("r", "Read", file_path=f"{K}/coding/a.yaml"), parent="A1"),
                  user(res("r"), parent="A1")]
        rec = kr.build(kr.from_execution(events), knowledge(), WS, "execution")
        self.assertEqual((rec["agents"], rec["unidentified"]["runs"]), ([], 1))


def stamp_and_tree(test):
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    root = pathlib.Path(tmp.name)
    stamp = root / "agent-start"
    stamp.write_text("")
    past = stamp.stat().st_mtime - 3600
    os.utime(stamp, (past + 1800, past + 1800))
    return root, stamp, past


def iso(epoch):
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def write_jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records))


class FromSessions(unittest.TestCase):
    """The session files, for a step that left no execution file."""

    def setUp(self):
        self.root, self.stamp, past = stamp_and_tree(self)
        self.projects, self.checks = self.root / "projects", self.root / "checks"
        now = iso(self.stamp.stat().st_mtime + 60)
        session = self.projects / "-w-repo" / "S1"
        main = [
            assistant(use("T1", "Agent", subagent_type="code-reviewer", prompt="see ops/sdlc/knowledge/coding/b.yaml"),
                      use("T2", "Agent", subagent_type="sdet", name="rev-2", prompt="p"),
                      use("T3", "Agent", subagent_type="general-purpose", name="other", prompt="p")),
            # The named dispatch's result names the agent it started: the link its meta file lacks.
            {**user(res("T2")), "toolUseResult": {"agentId": "a2", "status": "async_launched"}},
            user(res("T1"), res("T3")),
            # A sidechain record in the main file (an older layout) is a subagent's, never the orchestrator's.
            {**assistant(use("X1", "Read", file_path=f"{K}/coding/deep/c.yaml")), "isSidechain": True},
        ]
        write_jsonl(self.projects / "-w-repo" / "S1.jsonl", [{**r, "timestamp": now, "cwd": WS} for r in main])
        subs = session / "subagents"
        agents = {
            "a1": ({"agentType": "code-reviewer", "toolUseId": "T1"},
                   [user({"type": "text", "text": "see ops/sdlc/knowledge/coding/b.yaml"}),
                    assistant(use("r1", "Read", file_path=f"{K}/coding/a.yaml"),
                              use("T6", "Agent", subagent_type="sdet", prompt="nested")), user(res("r1"), res("T6"))]),
            "a2": ({"agentType": "rev-2", "name": "rev-2"},
                   [assistant(use("r2", "Bash", command=f"head {K}/testing/t.yaml")), user(res("r2"))]),
            "a3": ({"agentType": "mate", "name": "mate", "spawnedAgentType": "infra-engineer", "taskKind": "in_process_teammate"},
                   [assistant(use("r3", "Read", file_path=f"{K}/README.md")), user(res("r3"))]),
            "a4": ({"agentType": "lonely", "name": "lonely"},
                   [assistant(use("r4", "Read", file_path=f"{K}/coding/a.yaml")), user(res("r4"))]),
            "a5": (None, [assistant(use("r5", "Read", file_path=f"{K}/coding/a.yaml")), user(res("r5"))]),
            "a6": ({"agentType": "sdet", "toolUseId": "T6", "parentAgentId": "a1"},
                   [assistant(use("r6", "Read", file_path=f"{K}/coding/b.yaml")), user(res("r6"))]),
        }
        for agent_id, (meta, records) in agents.items():
            write_jsonl(subs / f"agent-{agent_id}.jsonl", [{**r, "timestamp": now, "isSidechain": True} for r in records])
            if meta is not None:
                (subs / f"agent-{agent_id}.meta.json").write_text(json.dumps(meta))
        # A session from before this step: ignored.
        old = self.projects / "-w-repo" / "S0.jsonl"
        write_jsonl(old, [assistant(use("o", "Read", file_path=f"{K}/coding/deep/c.yaml"))])
        os.utime(old, (past, past))
        # A resumed session continues beside the file it resumed from: only its records since the step began count.
        write_jsonl(self.checks / "session.jsonl", [
            {**assistant(use("c1", "Read", file_path=f"{K}/coding/b.yaml")), "timestamp": iso(past)},
            {**user(res("c1")), "timestamp": iso(past)},
            {**assistant(use("c2", "Read", file_path=f"{K}/testing/t.yaml")), "timestamp": now},
            {**user(res("c2")), "timestamp": now}])

    def record(self, exec_path=""):
        snap = self.root / "snapshot"
        snap.mkdir(exist_ok=True)
        (snap / "files").write_text("\n".join(FILES) + "\n")
        return kr.record_run(snap, self.stamp, WS, [str(self.projects), str(self.checks)], exec_path)

    def test_each_run_typed_from_its_link(self):
        rec = self.record()
        self.assertEqual(rec["source"], "sessions")
        self.assertEqual({a["type"]: (a["runs"], a["named"], a["opened"]) for a in rec["agents"]}, {
            # meta toolUseId
            "code-reviewer": (1, ["coding/b.yaml"], {"coding/a.yaml": 1}),
            # the named dispatch, by the agentId its call's result names; and the nested one, by its parent's call
            "sdet": (2, [], {"testing/t.yaml": 1, "coding/b.yaml": 1}),
            # a teammate: spawnedAgentType
            "infra-engineer": (1, [], {"README.md": 1}),
        })
        # A name with no link, and no meta file at all.
        self.assertEqual(rec["unidentified"], {"runs": 2, "opened": {"coding/a.yaml": 2}})
        self.assertEqual(rec["orchestrator"], {"opened": {"testing/t.yaml": 1}})

    def test_the_execution_file_comes_first(self):
        exec_file = self.root / "exec.json"
        exec_file.write_text(json.dumps(execution_events()))
        self.assertEqual(self.record(str(exec_file))["source"], "execution")
        # One that isn't the action's record: the session files.
        exec_file.write_text("{not json")
        self.assertEqual(self.record(str(exec_file))["source"], "sessions")

    def test_a_missing_snapshot_is_no_record(self):
        rec = kr.record_run(self.root / "no-snapshot", self.stamp, WS, [str(self.projects)])
        self.assertEqual((rec["source"], rec["agents"]), ("no-snapshot", []))
        self.assertEqual(kr.dropdown(kr.compact(rec), kr.View(self.root)),
                         ["**Knowledge opened:** not recorded (the agent job had no copy of the default branch's knowledge "
                          "files)."])

    def test_no_stamp_reads_no_sessions(self):
        self.stamp.unlink()
        self.assertEqual(self.record()["source"], "none")

    def test_nothing_written_since_the_stamp(self):
        os.utime(self.stamp, None)
        future = self.stamp.stat().st_mtime + 10
        os.utime(self.stamp, (future, future))
        self.assertEqual(self.record()["source"], "none")


class Snapshot(unittest.TestCase):
    def test_files_and_map(self):
        root, _, _ = stamp_and_tree(self)
        base = root / "repo" / "ops/sdlc/knowledge"
        (base / "coding").mkdir(parents=True)
        (base / "coding/a.yaml").write_text("a")
        (base / "agent-context-map.yaml").write_text("mappings:\n")
        (base / "coding/link.yaml").symlink_to(base / "coding/a.yaml")
        self.assertEqual(kr.snapshot(root / "repo", root / "out"), 2)
        self.assertEqual((root / "out/files").read_text(), "agent-context-map.yaml\ncoding/a.yaml\n")
        self.assertEqual((root / "out" / kr.MAP).read_text(), "mappings:\n")
        # A project with no knowledge directory: an empty list, and no map.
        self.assertEqual(kr.snapshot(root / "empty", root / "out2"), 0)
        self.assertEqual((root / "out2/files").read_text(), "")
        self.assertFalse((root / "out2" / kr.MAP).exists())


class DispatchMap(unittest.TestCase):
    """The orchestrator's shortcut: each agent's mapped files with what each covers (agent_job.sh knowledge-map)."""

    def test_what_each_file_covers(self):
        root, _, _ = stamp_and_tree(self)
        base = root / "repo" / "ops/sdlc/knowledge"
        (base / "coding").mkdir(parents=True)
        (base / "testing").mkdir()
        (base / "coding/a.yaml").write_text("# A title\ndescription: >\n  Rules for code\n  that reviewers apply.\n"
                                            "spec_relevant: true\nentries:\n  - x\n")
        (base / "coding/b.yaml").write_text('# B\ndescription: "One line."\nspec_relevant: false  # code detail\n')
        (base / "testing/t.yaml").write_text("# Testing gotchas\n# what breaks\nentries: []\n")
        (base / "README.md").write_text("x" * 10 + "\ndescription: " + "word " * 100 + "\n")
        (base / kr.MAP).write_text(MAP_TEXT)
        kr.snapshot(root / "repo", root / "out")
        self.assertEqual(json.loads((root / "out/dispatch.json").read_text()), {"spec_filter": True, "agents": {
            "code-reviewer": [
                {"path": "ops/sdlc/knowledge/coding/a.yaml", "covers": "Rules for code that reviewers apply.",
                 "spec_relevant": True},
                {"path": "ops/sdlc/knowledge/coding/b.yaml", "covers": "One line.", "spec_relevant": False},
                {"path": "ops/sdlc/knowledge/testing/t.yaml", "covers": "Testing gotchas", "spec_relevant": None}],
            "infra-engineer": [{"path": "ops/sdlc/knowledge/README.md", "covers": ("word " * 40).strip()[:197] + "...",
                                "spec_relevant": None}],
            "sdet": []}})
        self.assertLessEqual(len(json.loads((root / "out/dispatch.json").read_text())["agents"]["infra-engineer"][0]["covers"]),
                             kr.MAX_COVERS)

    def test_the_spec_filter_and_the_workspaces_files(self):
        root, _, _ = stamp_and_tree(self)
        base = root / "repo/ops/sdlc/knowledge"
        (base / "coding").mkdir(parents=True)
        (base / "coding/a.yaml").write_text("spec_relevant: false\n")
        (base / "coding/b.yaml").write_text("x: 1\n")
        (base / kr.MAP).write_text('mappings:\n  sdet:\n    - "ops/sdlc/knowledge/coding/a.yaml"\n'
                                   '    - "ops/sdlc/knowledge/coding/b.yaml"\n')
        kr.snapshot(root / "repo", root / "out")
        self.assertFalse(json.loads((root / "out/dispatch.json").read_text())["spec_filter"])
        # Any file tagged true turns the filter on, mapped or not, in any YAML spelling of true.
        (base / "unmapped.yaml").write_text("spec_relevant: True\n")
        kr.snapshot(root / "repo", root / "out")
        self.assertTrue(json.loads((root / "out/dispatch.json").read_text())["spec_filter"])
        # The workspace's copy leaves out what the checkout doesn't have (an older tree after a switch).
        (base / "coding/b.yaml").unlink()
        self.assertTrue(kr.shortcut(root / "out", root / "repo", root / "ws/.factory/knowledge.json"))
        self.assertEqual([e["path"] for e in json.loads((root / "ws/.factory/knowledge.json").read_text())["agents"]["sdet"]],
                         ["ops/sdlc/knowledge/coding/a.yaml"])
        self.assertFalse(kr.shortcut(root / "nothing", root / "repo", root / "ws2/knowledge.json"))
        self.assertFalse((root / "ws2").exists())

    def test_the_workspace_copy_follows_the_checkout(self):
        root, _, _ = stamp_and_tree(self)
        main = root / "main/ops/sdlc/knowledge"
        main.mkdir(parents=True)
        (main / "a.yaml").write_text("spec_relevant: false\n")
        (main / "t.yaml").write_text("spec_relevant: true\n")
        (main / kr.MAP).write_text('mappings:\n  sdet:\n    - "ops/sdlc/knowledge/a.yaml"\n')
        kr.snapshot(root / "main", root / "snap")
        self.assertTrue(json.loads((root / "snap/dispatch.json").read_text())["spec_filter"])
        # An older checkout without the one file tagged true: its own tags decide the filter.
        old = root / "old/ops/sdlc/knowledge"
        old.mkdir(parents=True)
        (old / "a.yaml").write_text("description: older\nspec_relevant: false\n")
        out = root / "old/.factory/knowledge.json"
        self.assertTrue(kr.shortcut(root / "snap", root / "old", out))
        installed = json.loads(out.read_text())
        self.assertFalse(installed["spec_filter"])
        self.assertEqual(installed["agents"]["sdet"], [{"path": "ops/sdlc/knowledge/a.yaml", "covers": "older",
                                                       "spec_relevant": False}])
        # A symlink at the path is replaced, never written through.
        target = root / "elsewhere.json"
        target.write_text("keep")
        out.unlink()
        out.symlink_to(target)
        self.assertTrue(kr.shortcut(root / "snap", root / "old", out))
        self.assertFalse(out.is_symlink())
        self.assertEqual(target.read_text(), "keep")
        # No map now: the stale copy goes too.
        self.assertFalse(kr.shortcut(root / "nothing", root / "old", out))
        self.assertFalse(out.exists())
        # A map whose files aren't in the checkout (an adapter's store keeps them) is no shortcut either.
        self.assertFalse(kr.shortcut(root / "snap", root / "bare", root / "bare/.factory/knowledge.json"))
        self.assertFalse((root / "bare/.factory/knowledge.json").exists())
        # A .factory that is a symlink stops the step rather than write or delete through it.
        (root / "linked").mkdir()
        (root / "linked/.factory").symlink_to(root / "elsewhere-dir", target_is_directory=True)
        with self.assertRaises(ValueError):
            kr.shortcut(root / "snap", root / "old", root / "linked/.factory/knowledge.json")

    def test_a_block_header_with_a_comment(self):
        root, _, _ = stamp_and_tree(self)
        (root / "k.yaml").write_text("# Title\ndescription: >- # short summary\n  The real scope.\nentries: []\n")
        self.assertEqual(kr.covers(root / "k.yaml"), "The real scope.")

    def test_a_map_gone_since_takes_its_shortcut_with_it(self):
        root, _, _ = stamp_and_tree(self)
        base = root / "repo/ops/sdlc/knowledge"
        base.mkdir(parents=True)
        (base / "a.yaml").write_text("x: 1\n")
        (base / kr.MAP).write_text('mappings:\n  sdet:\n    - "ops/sdlc/knowledge/a.yaml"\n')
        kr.snapshot(root / "repo", root / "out")
        self.assertTrue((root / "out/dispatch.json").exists())
        (base / kr.MAP).unlink()
        kr.snapshot(root / "repo", root / "out")
        self.assertFalse((root / "out/dispatch.json").exists())
        self.assertFalse((root / "out" / kr.MAP).exists())

    def test_no_map_no_shortcut(self):
        root, _, _ = stamp_and_tree(self)
        (root / "repo/ops/sdlc/knowledge").mkdir(parents=True)
        (root / "repo/ops/sdlc/knowledge/a.yaml").write_text("x")
        kr.snapshot(root / "repo", root / "out")
        self.assertFalse((root / "out/dispatch.json").exists())
        (root / "repo/ops/sdlc/knowledge" / kr.MAP).write_text("agents:\n  x: y\n")
        kr.snapshot(root / "repo", root / "out2")
        self.assertFalse((root / "out2/dispatch.json").exists())


class Size(unittest.TestCase):
    def test_past_16_kb_the_file_lists_go(self):
        files = [f"area-{i:02d}/a-rather-long-knowledge-file-name-{j:02d}.yaml" for i in range(10) for j in range(10)]
        k = kr.Knowledge(files, WS)
        events = []
        for t in range(8):
            events.append(assistant(use(f"A{t}", "Agent", subagent_type=f"type-{t}", prompt=" ".join(
                f"ops/sdlc/knowledge/{f}" for f in files))))
            events.append(assistant(*[use(f"r{t}-{n}", "Read", file_path=f"{K}/{f}") for n, f in enumerate(files)],
                                    parent=f"A{t}"))
        rec = kr.build(kr.from_execution(events), k, WS, "execution")
        self.assertTrue(rec["truncated"])
        self.assertLessEqual(len(kr.compact(rec)), kr.MAX_RECORD)
        self.assertEqual(rec["agents"][0], {"type": "type-0", "runs": 1})
        self.assertEqual(kr.checked(kr.compact(rec)), rec)


MAP_TEXT = """# a comment
mappings:
  # ── Review ──
  code-reviewer:
    - "ops/sdlc/knowledge/coding/a.yaml"
    - "[sdlc-root]/knowledge/coding/b.yaml"   # trailing comment
    - ops/sdlc/knowledge/testing/t.yaml
    - "ops/sdlc/knowledge/coding/gone.yaml"

  sdet: []
  infra-engineer:
    - 'ops/sdlc/knowledge/README.md'

# Personal agents (not mapped)
notes:
  - "ignored"
"""


class Map(unittest.TestCase):
    def test_both_prefixes_quoted_or_not(self):
        self.assertEqual(kr.parse_map(MAP_TEXT), {
            "code-reviewer": ["coding/a.yaml", "coding/b.yaml", "testing/t.yaml", "coding/gone.yaml"],
            "sdet": [], "infra-engineer": ["README.md"]})

    def test_what_it_wont_read(self):
        for text in ("agents:\n  x:\n    - a\n", "mappings:\n  x:\n    files:\n      - a\n", "mappings:\n    - a\n"):
            with self.subTest(text=text), self.assertRaises(kr.Unreadable):
                kr.parse_map(text)

    def test_the_projects_own_map_parses(self):
        path = FACTORY.parents[1] / "ops/sdlc/knowledge/agent-context-map.yaml"
        if not path.is_file():
            self.skipTest("no map in this project")
        mapping = kr.parse_map(path.read_text())
        self.assertTrue(mapping)
        self.assertTrue(all(kr.REL.fullmatch(p) for paths in mapping.values() for p in paths))


def view(test, map_text=MAP_TEXT, agents=("code-reviewer", "sdet", "infra-engineer")):
    root, _, _ = stamp_and_tree(test)
    base = root / "ops/sdlc/knowledge"
    for f in ("README.md", "coding/a.yaml", "coding/b.yaml", "testing/t.yaml"):
        (base / f).parent.mkdir(parents=True, exist_ok=True)
        (base / f).write_text("x")
    if map_text is not None:
        (base / kr.MAP).write_text(map_text)
    (root / ".claude/agents").mkdir(parents=True)
    for a in agents:
        (root / f".claude/agents/{a}.md").write_text("---\n")
    return kr.View(root)


def record(**kw):
    rec = {"v": 1, "source": "execution",
           "agents": [{"type": "code-reviewer", "runs": 3, "map": 1, "named": ["coding/a.yaml", "coding/b.yaml"],
                       "opened": {"coding/a.yaml": 3, "README.md": 1}},
                      {"type": "sdet", "runs": 1, "map": 0, "named": [], "opened": {}},
                      {"type": "general-purpose", "runs": 2, "map": 0, "named": [], "opened": {"testing/t.yaml": 1}}],
           "orchestrator": {"opened": {"coding/b.yaml": 1}},
           "unidentified": {"runs": 0, "opened": {}}, "truncated": False}
    rec.update(kw)
    return json.dumps(rec)


class Dropdown(unittest.TestCase):
    def test_the_dropdown(self):
        lines = kr.dropdown(record(), view(self))
        self.assertEqual(lines[0], "<details><summary>Knowledge opened: 1 of 3 mapped files, by 3 agents in 6 runs</summary>")
        self.assertEqual(lines[-1], "</details>")
        body = lines[4:-2]
        self.assertEqual(body, [
            "- **code-reviewer** (3 runs): opened 1 of 3 mapped files; its dispatch named 2; read the map in 1 run",
            "  - Opened: `coding/a.yaml` (3 runs)",
            "  - Not opened: `coding/b.yaml`, `testing/t.yaml`",
            "  - Also opened, not mapped to it: `README.md` (1 run)",
            "- **sdet** (1 run): opened 0 of 0 mapped files; its dispatch named 0",
            "- **general-purpose** (2 runs): no entry in the map; opened 1",
            "  - Opened: `testing/t.yaml` (1 run)",
            "- **The orchestrator:** opened `coding/b.yaml`"])
        text = "\n".join(lines)
        # Nothing another reader matches: no marker, no footer, no Models and cost line.
        for s in ("<!--", "<sub>", "**Models and cost:**", "factory-", "@"):
            self.assertNotIn(s, text)

    def test_what_it_leaves_out(self):
        rec = json.loads(record())
        rec["agents"].append({"type": "not-installed", "runs": 2, "map": 0, "named": [], "opened": {}})
        rec["agents"].append({"type": "Bad Type`", "runs": 1, "map": 0, "named": [], "opened": {}})
        rec["agents"][0]["opened"]["coding/`evil`.yaml"] = 1
        rec["orchestrator"]["opened"]["../../etc/passwd"] = 1
        text = "\n".join(kr.dropdown(json.dumps(rec), view(self)))
        self.assertIn("- Left out: 3 runs of agent types not installed on the default branch and 2 paths not in its "
                      "knowledge directory.", text)
        for s in ("not-installed", "Bad Type", "evil", "passwd"):
            self.assertNotIn(s, text)

    def test_runs_it_couldnt_type_are_still_dispatches(self):
        rec = record(agents=[{"type": "not-installed", "runs": 2, "map": 0, "named": [], "opened": {}}],
                     unidentified={"runs": 1, "opened": {}})
        lines = kr.dropdown(rec, view(self))
        self.assertEqual(lines[0], "<details><summary>Knowledge opened: 0 of 0 mapped files, by 0 agents in 0 runs; 3 more "
                                   "runs it couldn't type</summary>")
        self.assertEqual(kr.dropdown(record(agents=[], unidentified={"runs": 0, "opened": {}}), view(self))[0],
                         "<details><summary>Knowledge opened: no agent was dispatched</summary>")

    def test_unidentified_runs(self):
        text = "\n".join(kr.dropdown(record(unidentified={"runs": 2, "opened": {"coding/a.yaml": 1}}), view(self)))
        self.assertIn("- **Unidentified agents** (2 runs): opened `coding/a.yaml` (1 run)", text)

    def test_without_a_map(self):
        for map_text, why in ((None, "there is no agent-context-map.yaml"), ("mappings:\n  x:\n    y: z\n",
                                                                             "agent-context-map.yaml doesn't parse")):
            with self.subTest(why=why):
                lines = kr.dropdown(record(), view(self, map_text))
                self.assertEqual(lines[0], f"<details><summary>Knowledge opened: 3 agents in 6 runs; not checked against "
                                           f"a map ({why})</summary>")
                self.assertIn("- **code-reviewer** (3 runs): opened 2 knowledge files; its dispatch named 2; read the map "
                              "in 1 run", lines)

    def test_not_recorded(self):
        v = view(self)
        for text, why in (("", "the agent job recorded nothing"), ("{nope", "the record isn't knowledge_record.py's"),
                          (json.dumps({"v": 2}), "the record isn't knowledge_record.py's"),
                          (record(agents=[{"type": "sdet", "runs": 0, "map": 0, "named": [], "opened": {}}]),
                           "the record isn't knowledge_record.py's"),
                          (record(agents=[{"type": "sdet", "runs": 1, "map": 2, "named": [], "opened": {}}]),
                           "the record isn't knowledge_record.py's"),
                          (record(orchestrator={"opened": {"a": True}}), "the record isn't knowledge_record.py's"),
                          (record(source="none"), "the runtime left no record of the run")):
            with self.subTest(text=text):
                self.assertEqual(kr.dropdown(text, v), [f"**Knowledge opened:** not recorded ({why})."])

    def test_truncated(self):
        rec = record(agents=[{"type": "sdet", "runs": 4}], orchestrator={}, unidentified={"runs": 0}, truncated=True)
        lines = kr.dropdown(rec, view(self))
        self.assertEqual(lines[0], "<details><summary>Knowledge opened: 1 agent in 4 runs (file lists left out)</summary>")
        self.assertIn("- **sdet** (4 runs)", lines)
        rec = record(agents=[{"type": "sdet", "runs": 4}], orchestrator={}, unidentified={"runs": 2}, truncated=True)
        lines = kr.dropdown(rec, view(self))
        self.assertEqual(lines[0], "<details><summary>Knowledge opened: 1 agent in 4 runs; 2 more runs it couldn't type "
                                   "(file lists left out)</summary>")
        self.assertIn("- **Unidentified agents** (2 runs)", lines)

    def test_past_its_share_the_file_lists_go(self):
        files = [f"coding/f{i:03d}-a-long-name-for-a-knowledge-file.yaml" for i in range(150)]
        map_text = "mappings:\n  code-reviewer:\n" + "".join(f'    - "ops/sdlc/knowledge/{f}"\n' for f in files)
        v = view(self, map_text)
        for f in files:
            (pathlib.Path(v_root(v)) / "ops/sdlc/knowledge" / f).write_text("x")
        v = kr.View(v_root(v))
        lines = kr.dropdown(record(), v)
        self.assertLessEqual(len("\n".join(lines)), kr.MAX_KNOWLEDGE)
        self.assertIn("- File lists left out for length.", lines)
        self.assertIn("- **code-reviewer** (3 runs): opened 0 of 150 mapped files; its dispatch named 0; read the map in "
                      "1 run", lines)

    def test_render_fits_the_room_left(self):
        import subprocess
        v = view(self)
        def render(room):
            r = subprocess.run([sys.executable, "-I", str(FACTORY / "knowledge_record.py"), "render", "--room", str(room)],
                               cwd=v.root, env={**os.environ, "KNOWLEDGE": record()}, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stdout
        full = render(0)
        self.assertTrue(full.startswith("\n<details><summary>Knowledge opened: "), full)
        self.assertEqual(render(kr.MAX_POST - kr.FOOTER_ROOM - 200),
                         "\n**Knowledge opened:** not recorded (left out: this post is at its size cap).\n")
        self.assertEqual(render(kr.MAX_POST), "")
        self.assertEqual(kr.MAX_POST, guard.MAX_POST)

    def test_the_label(self):
        self.assertTrue(kr.dropdown(record(), view(self), "Knowledge opened by the run that wrote this")[0]
                        .startswith("<details><summary>Knowledge opened by the run that wrote this: "))


def v_root(v):
    return v.root


# ── A knowledge service (services.json's knowledge: true): an adapter's memory store in place of the files ─────────

MEMORY_TOOLS = ["mcp__memory__search", "mcp__memory__get_detail", "mcp__memory__store"]


def expected_list(test, services):
    root, _, _ = stamp_and_tree(test)
    path = root / "mcp-expected.json"
    path.write_text(json.dumps({"stage": "plan", "services": services}))
    return str(path)


def service_events():
    """An orchestrator that searched before each dispatch (as Neuroloom's dispatches do) and stored a lesson, a subagent
    that read two entries, one run no record types, and calls the record mustn't count: another service's, a tool the
    entry doesn't list (refused), and one cut off before its result."""
    return [
        {"type": "system", "subtype": "init", "mcp_servers": [{"name": "memory", "status": "connected"},
                                                              {"name": "docs", "status": "connected"}]},
        assistant(use("o1", "mcp__memory__search", query="q"), use("o2", "mcp__memory__search", query="q"),
                  use("o3", "mcp__memory__store", title="t"), use("o4", "mcp__docs__lookup", q="x"),
                  use("o5", "mcp__memory__store_batch", items=[]), use("o6", "mcp__memory__search", query="q"),
                  use("o7", "mcp__memory__search", query="q")),
        user(res("o1"), res("o2"), res("o3"), res("o4"), res("o5", error=True), res("o6", error=True)),
        assistant(use("A1", "Agent", subagent_type="sdet", prompt="Knowledge: two entries bear on it.")),
        assistant(use("s1", "mcp__memory__get_detail", id="1"), use("s2", "mcp__memory__get_detail", id="1"),
                  parent="A1", subagent_type="sdet"),
        user(res("s1"), res("s2"), parent="A1", subagent_type="sdet"),
        assistant(use("u1", "mcp__memory__search", query="q"), parent="toolu_X9"),
        user(res("u1"), parent="toolu_X9"),
        {"type": "result", "subtype": "success"},
    ]


SERVICE = ("memory", frozenset(MEMORY_TOOLS))


class ServiceCallsRecorded(unittest.TestCase):
    def test_the_calls_by_caller(self):
        rec = kr.build(kr.from_execution(service_events()), kr.Knowledge([], WS), WS, "execution", SERVICE)
        self.assertEqual(rec["service"], {"name": "memory", "connected": True})
        self.assertEqual((rec["orchestrator"]["calls"], rec["orchestrator"]["failed"]), ({"search": 2, "store": 1}, 1))
        self.assertEqual(rec["agents"], [{"type": "sdet", "runs": 1, "map": 0, "named": [], "opened": {},
                                          "calls": {"get_detail": 2}, "failed": 0,
                                          "log": [{"tool": "get_detail", "args": {"id": "1"}}] * 2, "log_more": 0}])
        self.assertEqual(rec["unidentified"], {"runs": 1, "opened": {}, "calls": {"search": 1}, "failed": 0,
                                               "log": [{"tool": "search", "args": {"query": "q"}}], "log_more": 0})
        # Each call in order with its parameters: another service's, a tool the entry doesn't list and a call cut off
        # before its result aren't there.
        self.assertEqual(rec["orchestrator"]["log"], [
            {"tool": "search", "args": {"query": "q"}}, {"tool": "search", "args": {"query": "q"}},
            {"tool": "store", "args": {"title": "t"}}, {"tool": "search", "args": {"query": "q"}, "failed": True}])
        self.assertIs(rec["logs"], True)
        self.assertEqual(kr.checked(kr.compact(rec)), rec)

    def test_from_the_session_files(self):
        # A step that left no execution file: the same calls, from the session files, which have no init event.
        root, stamp, _ = stamp_and_tree(self)
        now = iso(stamp.stat().st_mtime + 60)
        projects = root / "projects" / "-w-repo"
        write_jsonl(projects / "S1.jsonl", [{**r, "timestamp": now, "cwd": WS} for r in (
            assistant(use("o1", "mcp__memory__search", query="q"), use("T1", "Agent", subagent_type="sdet", prompt="p")),
            user(res("o1"), res("T1")))])
        write_jsonl(projects / "S1/subagents/agent-a1.jsonl", [{**r, "timestamp": now, "cwd": WS} for r in (
            assistant(use("s1", "mcp__memory__get_detail", id="1"), use("s2", "mcp__memory__search", query="q")),
            user(res("s1"), res("s2", error=True)))])
        (projects / "S1/subagents/agent-a1.meta.json").write_text(json.dumps({"agentType": "sdet", "toolUseId": "T1"}))
        rec = kr.build(kr.from_sessions([str(root / "projects")], stamp.stat().st_mtime), kr.Knowledge([], WS), WS,
                       "sessions", SERVICE)
        self.assertEqual(rec["service"], {"name": "memory", "connected": None})
        self.assertEqual((rec["orchestrator"]["calls"], rec["orchestrator"]["failed"]), ({"search": 1}, 0))
        self.assertEqual([(a["type"], a["calls"], a["failed"]) for a in rec["agents"]], [("sdet", {"get_detail": 1}, 1)])
        self.assertEqual(rec["agents"][0]["log"], [{"tool": "get_detail", "args": {"id": "1"}},
                                                   {"tool": "search", "args": {"query": "q"}, "failed": True}])
        self.assertEqual(kr.checked(kr.compact(rec)), rec)

    def test_without_a_service_the_record_is_as_before(self):
        rec = kr.build(kr.from_execution(service_events()), kr.Knowledge([], WS), WS, "execution")
        self.assertNotIn("service", rec)
        self.assertNotIn("calls", rec["orchestrator"])
        self.assertNotIn("calls", rec["agents"][0])

    def test_connected(self):
        events = service_events()
        for servers, want in (([{"name": "memory", "status": "failed"}], False), ([{"name": "docs", "status": "connected"}],
                                                                                  False)):
            events[0] = {"type": "system", "subtype": "init", "mcp_servers": servers}
            rec = kr.build(kr.from_execution(events), kr.Knowledge([], WS), WS, "execution", SERVICE)
            self.assertIs(rec["service"]["connected"], want, servers)
        # No init event (the session files have none): unknown.
        rec = kr.build(kr.from_execution(service_events()[1:]), kr.Knowledge([], WS), WS, "execution", SERVICE)
        self.assertIsNone(rec["service"]["connected"])

    def test_the_service_from_the_expected_list(self):
        good = {"name": "memory", "tools": MEMORY_TOOLS, "required": True, "knowledge": True}
        self.assertEqual(kr.knowledge_service(expected_list(self, [{"name": "docs", "tools": []}, good])), SERVICE)
        for services in ([], [dict(good, knowledge=False)], [{k: v for k, v in good.items() if k != "knowledge"}],
                         [good, dict(good, name="other", tools=["mcp__other__x"])], [dict(good, name="Bad`")],
                         [dict(good, tools=["mcp__elsewhere__search"])], [dict(good, knowledge="true")]):
            with self.subTest(services=services):
                self.assertIsNone(kr.knowledge_service(expected_list(self, services)))
        self.assertIsNone(kr.knowledge_service(""))
        self.assertIsNone(kr.knowledge_service("/nonexistent/mcp-expected.json"))

    def test_record_run_reads_it(self):
        root, stamp, _ = stamp_and_tree(self)
        (root / "exec.json").write_text(json.dumps(service_events()))
        (root / "snap").mkdir()
        (root / "snap/files").write_text("")
        good = {"name": "memory", "tools": MEMORY_TOOLS, "required": True, "knowledge": True}
        rec = kr.record_run(root / "snap", stamp, WS, [], str(root / "exec.json"), expected_list(self, [good]))
        self.assertEqual(rec["orchestrator"]["calls"], {"search": 2, "store": 1})
        self.assertNotIn("service", kr.record_run(root / "snap", stamp, WS, [], str(root / "exec.json")))

    def test_a_long_record_keeps_the_calls(self):
        events = service_events()
        for i in range(400):
            kind = f"agent-{i:03d}-with-a-long-type-name"
            events += [assistant(use(f"B{i}", "Agent", subagent_type=kind, prompt="p")),
                       {"type": "system", "subtype": "task_started", "tool_use_id": f"B{i}", "subagent_type": kind,
                        "prompt": "p", "task_type": "local_agent"}]
        rec = kr.build(kr.from_execution(events), kr.Knowledge([], WS), WS, "execution", SERVICE)
        self.assertTrue(rec["truncated"])
        # The counts only: no call details in a truncated record.
        self.assertEqual(rec["orchestrator"], {"calls": {"search": 2, "store": 1}, "failed": 1})
        self.assertNotIn("logs", rec)
        self.assertEqual(rec["service"], {"name": "memory", "connected": True})
        self.assertEqual(kr.checked(kr.compact(rec)), rec)

    def test_a_service_record_that_doesnt_check(self):
        for change in ({"service": {"name": "Memory`", "connected": True}}, {"service": {"name": "memory", "connected": 1}},
                       {"service": "memory"},
                       {"orchestrator": {"opened": {}, "calls": {"bad tool": 1}, "failed": 0}},
                       {"orchestrator": {"opened": {}, "calls": {"search": 0}, "failed": 0}},
                       {"orchestrator": {"opened": {}, "calls": {}, "failed": -1}},
                       {"orchestrator": {"opened": {}}}):
            with self.subTest(change=change):
                with self.assertRaises(kr.Bad):
                    kr.checked(service_record(**change))


def service_record(**kw):
    rec = {"v": 1, "source": "execution",
           "agents": [{"type": "sdet", "runs": 2, "map": 0, "named": [], "opened": {}, "calls": {"get_detail": 2},
                       "failed": 0},
                      {"type": "code-reviewer", "runs": 1, "map": 0, "named": [], "opened": {}, "calls": {}, "failed": 0}],
           "orchestrator": {"opened": {}, "calls": {"search": 7, "store": 1}, "failed": 1},
           "unidentified": {"runs": 0, "opened": {}, "calls": {}, "failed": 0}, "truncated": False,
           "service": {"name": "memory", "connected": True}}
    rec.update(kw)
    return json.dumps(rec)


def bare_view(test, agents=("code-reviewer", "sdet")):
    """A checkout with no knowledge directory and no map: an adapter's install, whose knowledge is in its service."""
    root, _, _ = stamp_and_tree(test)
    (root / ".claude/agents").mkdir(parents=True)
    for a in agents:
        (root / f".claude/agents/{a}.md").write_text("---\n")
    return kr.View(root)


class ServiceDropdown(unittest.TestCase):
    def test_only_the_service(self):
        lines = kr.dropdown(service_record(), bare_view(self))
        self.assertEqual(lines[0], "<details><summary>Knowledge opened: 2 agents in 3 runs; 10 memory calls, 8 by the "
                                   "orchestrator</summary>")
        self.assertTrue(lines[2].startswith("A call to memory counts when its result came back"), lines[2])
        self.assertIn("the orchestrator may have searched for it before the dispatch", lines[2])
        self.assertEqual(lines[4:-2], [
            "- **sdet** (2 runs): memory calls: `get_detail` 2",
            "- **code-reviewer** (1 run): no memory call",
            "- **The orchestrator:** memory calls: `search` 7, `store` 1 (1 failed)"])
        self.assertNotIn("knowledge file", "\n".join(lines))
        self.assertNotIn("dispatch named", "\n".join(lines))

    def test_beside_the_files(self):
        # A port that kept its files and map: the file view as before, and the calls after each line.
        rec = json.loads(record())
        for part in (*rec["agents"], rec["orchestrator"], rec["unidentified"]):
            part.update(calls={}, failed=0)
        rec["orchestrator"]["calls"] = {"search": 3}
        rec["service"] = {"name": "memory", "connected": True}
        lines = kr.dropdown(json.dumps(rec), view(self))
        self.assertEqual(lines[0], "<details><summary>Knowledge opened: 1 of 3 mapped files, by 3 agents in 6 runs; "
                                   "3 memory calls, 3 by the orchestrator</summary>")
        self.assertTrue(lines[2].startswith(kr.NOTE + " A call to memory"), lines[2])
        self.assertIn("- **code-reviewer** (3 runs): opened 1 of 3 mapped files; its dispatch named 2; read the map in "
                      "1 run; no memory call", lines)
        self.assertIn("- **The orchestrator:** opened `coding/b.yaml`; memory calls: `search` 3", lines)
        # Knowledge files but no map: the files still show, unmapped.
        lines = kr.dropdown(json.dumps(rec), view(self, None))
        self.assertIn("- **code-reviewer** (3 runs): opened 2 knowledge files; its dispatch named 2; read the map in "
                      "1 run; no memory call", lines)

    def test_it_didnt_connect(self):
        lines = kr.dropdown(service_record(service={"name": "memory", "connected": False}), bare_view(self))
        self.assertEqual(lines[0], "<details><summary>Knowledge opened: 2 agents in 3 runs; memory didn't connect</summary>")

    def test_no_call(self):
        rec = json.loads(service_record())
        for part in (*rec["agents"], rec["orchestrator"]):
            part.update(calls={}, failed=0)
        self.assertEqual(kr.dropdown(json.dumps(rec), bare_view(self))[0],
                         "<details><summary>Knowledge opened: 2 agents in 3 runs; 0 memory calls</summary>")

    def test_truncated(self):
        rec = service_record(agents=[{"type": "sdet", "runs": 4, "calls": {"get_detail": 1}, "failed": 0}],
                             orchestrator={"calls": {"search": 2}, "failed": 0},
                             unidentified={"runs": 0, "calls": {}, "failed": 0}, truncated=True)
        lines = kr.dropdown(rec, bare_view(self))
        self.assertEqual(lines[0], "<details><summary>Knowledge opened: 1 agent in 4 runs (file lists left out); "
                                   "3 memory calls, 2 by the orchestrator</summary>")
        self.assertIn("- **sdet** (4 runs): memory calls: `get_detail` 1", lines)
        self.assertIn("- **The orchestrator:** memory calls: `search` 2", lines)

    def test_a_stage_without_the_projects_knowledge_service(self):
        # The project has one (services.json says so), and this run's record holds none of its calls: a stage that
        # doesn't list it (reproduce, say), or a run older than the count. No zeros of files it never had.
        v = bare_view(self)
        (v.root / ".github/factory").mkdir(parents=True)
        (v.root / ".github/factory/services.json").write_text(json.dumps({"services": [
            {"name": "memory", "stages": ["plan"], "knowledge": True}, {"name": "memory", "stages": ["implement"],
                                                                         "knowledge": True}]}))
        v = kr.View(v.root)
        self.assertEqual(v.service, "memory")
        rec = record(agents=[{"type": "code-reviewer", "runs": 3, "map": 0, "named": [], "opened": {}},
                             {"type": "sdet", "runs": 1, "map": 0, "named": [], "opened": {}}],
                     orchestrator={"opened": {}}, unidentified={"runs": 1, "opened": {}})
        lines = kr.dropdown(rec, v)
        self.assertEqual(lines[0], "<details><summary>Knowledge opened: 2 agents in 4 runs; 1 more run it couldn't type; "
                                   "no memory calls recorded</summary>")
        self.assertTrue(lines[2].startswith("This run's record holds no calls to memory"), lines[2])
        self.assertEqual(lines[4:-2], ["- **code-reviewer** (3 runs)", "- **sdet** (1 run)",
                                       "- **Unidentified agents** (1 run)", "- **The orchestrator:** no memory calls recorded"])
        # A services.json that doesn't read, or names two, is no knowledge service.
        for text in ("{nope", json.dumps({"services": [{"name": "a", "knowledge": True}, {"name": "b", "knowledge": True}]}),
                     json.dumps({"services": None}), json.dumps([1])):
            (v.root / ".github/factory/services.json").write_text(text)
            self.assertIsNone(kr.View(v.root).service, text)

    def test_a_record_from_before_the_service_still_renders(self):
        self.assertEqual(kr.dropdown(record(), bare_view(self))[0],
                         "<details><summary>Knowledge opened: 3 agents in 6 runs; not checked against a map (there is no "
                         "agent-context-map.yaml)</summary>")


# ── The knowledge service's calls in detail (CD, 2026-12-21): parameters, and what came back in short ───────────────


def answer(uid, payload, error=None):
    """A tool result whose text is <payload> as JSON, in the content blocks an MCP call's result has."""
    block = {"type": "tool_result", "tool_use_id": uid, "content": [{"type": "text", "text": json.dumps(payload)}]}
    if error is not None:
        block["is_error"] = error
    return block


SEARCH_ANSWER = {"count": 7, "query": "q", "results": [
    {"id": "e1", "title": "Retry budgets", "score": 0.9451349973678589, "snippet": "long text never kept"},
    {"id": "e2", "title": "  Idempotent\n writes ", "score": 0.5},
    {"id": "e3", "name": "Named, not titled"},
    {"id": "e4", "snippet": "no title"},
    {"id": "e5", "title": "Fifth", "score": True},
    {"id": "e6", "title": "Sixth", "score": 0.1},
    {"id": "e7", "title": "Seventh, past the five kept"}]}


def detail_events(searches=1):
    return [
        {"type": "system", "subtype": "init", "mcp_servers": [{"name": "memory", "status": "connected"}]},
        *[ev for i in range(searches) for ev in (
            assistant(use(f"o{i}", "mcp__memory__search", query=f"retries {i}", tags=["sdlc:knowledge", "sdlc:domain:api"],
                          limit=5)),
            user(answer(f"o{i}", SEARCH_ANSWER)))],
        assistant(use("d1", "mcp__memory__get_detail", id="e1"), use("d2", "mcp__memory__store", title="T",
                                                                       content="x" * 400, tags=["a"]),
                  use("d3", "mcp__memory__search", query="plain"), use("d4", "mcp__memory__search", query="nothing"),
                  use("d5", "mcp__memory__search", query="broken")),
        user(answer("d1", {"title": "Retry budgets", "narrative": "the entry's text, never kept"}),
             answer("d2", {"title": "T", "narrative": "x"}), res("d3"), answer("d4", {"count": 0, "results": []}),
             answer("d5", {"error": "down"}, error=True)),
        {"type": "result", "subtype": "success"},
    ]


def detailed(events):
    return kr.build(kr.from_execution(events), kr.Knowledge([], WS), WS, "execution", SERVICE)


class ServiceCallDetails(unittest.TestCase):
    def test_parameters_and_what_came_back(self):
        rec = detailed(detail_events())
        self.assertEqual(rec["orchestrator"]["log"], [
            {"tool": "search", "args": {"query": "retries 0", "tags": '["sdlc:knowledge","sdlc:domain:api"]', "limit": "5"},
             "results": 7, "titles": [["Retry budgets", 0.9451], ["Idempotent writes", 0.5], ["Named, not titled", None],
                                      ["Fifth", None], ["Sixth", 0.1]]},
            {"tool": "get_detail", "args": {"id": "e1"}, "titles": [["Retry budgets", None]]},
            {"tool": "store", "args": {"title": "T", "content": "x" * 149 + "\u2026", "tags": '["a"]'},
             "titles": [["T", None]]},
            # A result that isn't JSON says nothing; an empty list is 0 results; a failed call is marked.
            {"tool": "search", "args": {"query": "plain"}},
            {"tool": "search", "args": {"query": "nothing"}, "results": 0},
            {"tool": "search", "args": {"query": "broken"}, "failed": True}])
        text = kr.compact(rec)
        self.assertNotIn("never kept", text)
        self.assertNotIn("snippet", text)
        self.assertEqual(kr.checked(text), rec)

    def test_the_parameters_kept(self):
        events = [assistant(use("o1", "mcp__memory__search", **{f"k{i}": i for i in range(12)}, **{"bad key": 1})),
                  user(res("o1")),
                  assistant(use("o2", "mcp__memory__search", query="a\n\tb   c", nested={"x": [1, 2]})), user(res("o2"))]
        log = detailed(events)["orchestrator"]["log"]
        self.assertEqual(log[0]["args"], {f"k{i}": str(i) for i in range(kr.ARGS_KEPT)})
        self.assertEqual(log[1]["args"], {"query": "a b c", "nested": '{"x":[1,2]}'})

    def test_each_callers_first_calls(self):
        rec = detailed(detail_events(searches=kr.CALLS_KEPT + 3))
        self.assertEqual(len(rec["orchestrator"]["log"]), kr.CALLS_KEPT)
        self.assertEqual(rec["orchestrator"]["log_more"], 8)
        self.assertEqual(rec["orchestrator"]["log"][0]["args"]["query"], "retries 0")
        self.assertEqual(kr.checked(kr.compact(rec)), rec)

    def test_details_past_their_share_are_left_out(self):
        events = [ev for i in range(60) for ev in (
            assistant(use(f"A{i}", "Agent", subagent_type=f"agent-{i}", prompt="p")),
            assistant(*[use(f"s{i}-{j}", "mcp__memory__search", query=f"{i}-{j} " + "w" * 200, tags=["t" * 200])
                        for j in range(20)], parent=f"A{i}", subagent_type=f"agent-{i}"),
            user(*[answer(f"s{i}-{j}", SEARCH_ANSWER) for j in range(20)], parent=f"A{i}", subagent_type=f"agent-{i}"))]
        rec = detailed(events)
        self.assertFalse(rec["truncated"])
        self.assertIs(rec["logs"], False)
        self.assertNotIn("log", rec["agents"][0])
        self.assertEqual(rec["agents"][0]["calls"], {"search": 20})
        self.assertEqual(kr.checked(kr.compact(rec)), rec)
        agents = [f"agent-{i}" for i in range(60)]
        lines = kr.dropdown(kr.compact(rec), bare_view(self, agents))
        self.assertIn("- Call details left out: the record was too long for the job's output.", lines)

    def test_a_record_whose_details_dont_check(self):
        good = json.loads(service_record(logs=True))
        for part in (*good["agents"], good["orchestrator"], good["unidentified"]):
            part.update(log=[], log_more=0)
        self.assertEqual(kr.checked(json.dumps(good)), good)
        call = {"tool": "search", "args": {"query": "q"}, "results": 2, "titles": [["A", 0.5], ["B", None]]}
        for bad in ({"logs": "yes"}, {"logs": True, "truncated": True}, {"service": None, "logs": True},
                    {"orchestrator": {**good["orchestrator"], "log": [call] * (kr.CALLS_KEPT + 1)}},
                    {"orchestrator": {**good["orchestrator"], "log_more": -1}},
                    {"orchestrator": {**good["orchestrator"], "log": [{**call, "extra": 1}]}},
                    {"orchestrator": {**good["orchestrator"], "log": [{**call, "tool": "a b"}]}},
                    {"orchestrator": {**good["orchestrator"], "log": [{**call, "args": {"bad key": "v"}}]}},
                    {"orchestrator": {**good["orchestrator"], "log": [{**call, "args": {"q": 1}}]}},
                    {"orchestrator": {**good["orchestrator"], "log": [{**call, "args": {"q": "v" * (kr.VALUE_CUT + 1)}}]}},
                    {"orchestrator": {**good["orchestrator"], "log": [{**call, "failed": False}]}},
                    {"orchestrator": {**good["orchestrator"], "log": [{**call, "failed": True}]}},
                    {"orchestrator": {**good["orchestrator"], "log": [{**call, "titles": [["A", 0.5]] * 6}]}},
                    {"orchestrator": {**good["orchestrator"], "log": [{**call, "titles": [["", 0.5]]}]}},
                    {"orchestrator": {**good["orchestrator"], "log": [{**call, "titles": [["A", "0.5"]]}]}},
                    {"orchestrator": {**good["orchestrator"], "log": [{**call, "titles": [["A"]]}]}}):
            with self.subTest(bad=bad):
                with self.assertRaises(kr.Bad):
                    kr.checked(json.dumps({**good, **bad}))

    def test_the_dropdown_lists_them(self):
        rec = detailed(detail_events())
        rec["agents"] = []
        lines = kr.dropdown(kr.compact(rec), bare_view(self))
        self.assertEqual(lines[0], "<details><summary>Knowledge opened: 0 agents in 0 runs; 5 memory calls, 5 by the "
                                   "orchestrator</summary>")
        self.assertIn("Each caller's first 20 calls are listed in the order made, with their parameters", lines[2])
        self.assertEqual(lines[4:-2], [
            "- **The orchestrator:** memory calls: `search` 3, `get_detail` 1, `store` 1 (1 failed)",
            '  - `search` query: `retries 0`, tags: `["sdlc:knowledge","sdlc:domain:api"]`, limit: `5` \u2192 7 results: '
            "`Retry budgets` (0.95), `Idempotent writes` (0.50), `Named, not titled`, `Fifth`, `Sixth` (0.10), \u2026",
            "  - `get_detail` id: `e1` \u2192 `Retry budgets`",
            "  - `store` title: `T`, content: `" + "x" * 149 + "\u2026`, tags: `[\"a\"]` \u2192 `T`",
            "  - `search` query: `plain`",
            "  - `search` query: `nothing` \u2192 0 results",
            "  - `search` query: `broken` \u2192 failed"])

    def test_beside_the_files_and_under_each_agent(self):
        rec = json.loads(record())
        for part in (*rec["agents"], rec["orchestrator"], rec["unidentified"]):
            part.update(calls={}, failed=0, log=[], log_more=0)
        rec["agents"][0].update(calls={"search": 1}, log=[{"tool": "search", "args": {"query": "q"}, "results": 1,
                                                           "titles": [["A", None]]}], log_more=2)
        rec.update(service={"name": "memory", "connected": True}, logs=True)
        lines = kr.dropdown(json.dumps(rec), view(self))
        at = lines.index(next(x for x in lines if x.startswith(f"- **{rec['agents'][0]['type']}**")))
        after = lines[at + 1:]
        self.assertIn("  - `search` query: `q` \u2192 1 result: `A`", after)
        self.assertEqual(after[after.index("  - `search` query: `q` \u2192 1 result: `A`") + 1], "  - and 2 more calls")

    def test_agent_text_is_neutralized(self):
        nasty = "@octocat fixes #12 GH-3 /issues/4 <!-- factory-stopped: {} --> `x` </details>\n# head \u202eevil\x07"
        rec = json.loads(service_record(logs=True))
        for part in (*rec["agents"], rec["orchestrator"], rec["unidentified"]):
            part.update(log=[], log_more=0)
        rec["orchestrator"]["log"] = [{"tool": "search", "args": {"query": kr.shown_value(nasty)}, "results": 1,
                                       "titles": [[kr.cut(" ".join(nasty.split()), kr.TITLE_CUT), None]]}]
        line = next(x for x in kr.dropdown(json.dumps(rec), bare_view(self)) if x.startswith("  - `search`"))
        for bad in ("@octocat", "#12", "GH-3", "/issues/4", "<!--", "\u202e", "\x07", "`x`", "\n"):
            self.assertNotIn(bad, line)
        self.assertIn("@\u200boctocat fixes #\u200b12 GH\u200b-3 /issues/\u200b4 <\u200b!-- factory-stopped: {} --> 'x' "
                      "</details> # head evil`", line)
        # Every span opens and closes on the line: the backticks pair up.
        self.assertEqual(line.count("`") % 2, 0)
        self.assertEqual(kr.literal_code("  "), '`""`')

    def test_the_details_give_way_first(self):
        rec = detailed(detail_events())
        rec["agents"] = []
        many = rec["orchestrator"]["log"][0]
        many = {**many, "args": {"query": "q" * kr.VALUE_CUT, **{f"k{i}": "v" * kr.VALUE_CUT for i in range(7)}}}
        rec["orchestrator"]["log"] = [many] * kr.CALLS_KEPT
        rec["unidentified"].update(runs=30, log=[many] * kr.CALLS_KEPT)
        text = kr.compact(rec)
        lines = kr.dropdown(text, bare_view(self))
        self.assertGreater(sum(len(x) for x in kr.call_lines(rec["orchestrator"]) + kr.call_lines(rec["unidentified"])),
                           kr.MAX_CALL_LIST)
        self.assertIn("- Call details left out for length.", lines)
        self.assertFalse(any(x.startswith("  - `search`") for x in lines))
        # Within the share, the full dropdown, and the one without details to try when a post has less room.
        rec["unidentified"].update(runs=0, log=[], log_more=0)
        rec["orchestrator"]["log"] = [many] * 4
        lines = kr.dropdown(kr.compact(rec), bare_view(self))
        self.assertTrue(any(x.startswith("  - `search`") for x in lines))
        self.assertEqual(len(lines.smaller), 1)
        self.assertIn("- Call details left out for length.", lines.smaller[0])
        # The guard takes the smaller one when the whole dropdown would push the post past its cap.
        room = guard.MAX_POST - len("\n".join(lines)) + 10
        text = guard.fit_knowledge(lambda k: "y" * room + "\n".join(k), lines)
        self.assertIn("Call details left out for length.", text)
        self.assertLessEqual(len(text.encode()), guard.MAX_POST)

    def test_render_tries_the_smaller_dropdown(self):
        rec = detailed(detail_events())
        rec["agents"] = []
        v = bare_view(self)
        lines = kr.dropdown(kr.compact(rec), v)
        full = len("\n".join(lines).encode()) + 1
        old_cwd, old = os.getcwd(), os.environ.get("KNOWLEDGE")
        try:
            os.chdir(v.root)
            os.environ["KNOWLEDGE"] = kr.compact(rec)
            for room, want in ((0, "  - `search`"), (full - 5, "Call details left out for length.")):
                import contextlib
                import io
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    kr.main(["kr", "render", "--room", str(kr.MAX_POST - kr.FOOTER_ROOM - full + 5 if room else 0)])
                self.assertIn(want, out.getvalue(), room)
        finally:
            os.chdir(old_cwd)
            os.environ.pop("KNOWLEDGE", None)
            if old is not None:
                os.environ["KNOWLEDGE"] = old

    def test_metrics_keep_numbers_only(self):
        rec = detailed(detail_events())
        out = kr.metrics(rec, None)
        self.assertEqual((out["service_calls"], out["service_failed"]), (5, 1))
        self.assertNotIn("retries", json.dumps(out))
        self.assertNotIn("Retry", json.dumps(out))

    def test_without_the_details_the_dropdown_is_as_before(self):
        # A record from before the details (no logs key) renders as it did.
        lines = kr.dropdown(service_record(), bare_view(self))
        self.assertNotIn("Each caller's first", lines[2])
        self.assertFalse(any(x.startswith("  - ") for x in lines))


class Guard(unittest.TestCase):
    """Where the dropdown goes in the posts the guards write."""

    def setUp(self):
        import test_implement_guard as tig
        self.tig = tig
        self.knowledge = ["<details><summary>Knowledge opened: 0 of 0 mapped files</summary>", "", "x", "", "</details>"]

    def test_after_the_agent_record_and_before_the_footer(self):
        result = self.tig.Result().ok()
        body = guard.pr_body(result, "7", "https://r", ["a"], "implement", None, lambda p: True, knowledge=self.knowledge)
        self.assertLess(body.index("<details><summary>Agent record</summary>"), body.index("Knowledge opened"))
        self.assertLess(body.index("Knowledge opened"), body.index("<sub>Opened by the factory"))
        self.assertNotIn("Knowledge opened", guard.pr_body(result, "7", "https://r", ["a"], "implement", None, lambda p: True))
        comment = guard.revise_comment(self.tig.Revise().ok(), 1, 3, "https://r", ["a"], knowledge=self.knowledge)
        self.assertLess(comment.index("<details><summary>Agent record</summary>"), comment.index("Knowledge opened"))
        self.assertLess(comment.index("Knowledge opened"), comment.index("<sub>factory revise"))

    def test_it_never_costs_the_post(self):
        big = ["<details><summary>Knowledge opened</summary>", "x" * guard.MAX_POST, "</details>"]
        text = guard.fit_knowledge(lambda k: "head\n" + "\n".join(k) + "\nfoot\n", big)
        self.assertEqual(text, "head\n**Knowledge opened:** not recorded (left out: this post is at its size cap).\nfoot\n")
        # A post already at its cap gets neither.
        full = "y" * (guard.MAX_POST - 20)
        self.assertEqual(guard.fit_knowledge(lambda k: full + "\n".join(k), big), full)
        self.assertEqual(guard.fit_knowledge(lambda k: "\n".join(k), []), "")

    def test_knowledge_lines_reads_the_workflows_record(self):
        old = os.environ.pop("KNOWLEDGE", None)
        try:
            self.assertEqual(guard.knowledge_lines(), [])
            os.environ["KNOWLEDGE"] = ""
            self.assertEqual(guard.knowledge_lines(), ["**Knowledge opened:** not recorded (the agent job recorded nothing)."])
        finally:
            os.environ.pop("KNOWLEDGE", None)
            if old is not None:
                os.environ["KNOWLEDGE"] = old


class Metrics(unittest.TestCase):
    def test_numbers_against_the_frozen_map(self):
        root, _, _ = stamp_and_tree(self)
        snap = root / "snap"
        snap.mkdir()
        (snap / "files").write_text("\n".join(FILES) + "\n")
        (snap / kr.MAP).write_text(MAP_TEXT)
        (root / "k.json").write_text(record())
        self.assertEqual(run_metrics.knowledge(str(root / "k.json"), str(snap)),
                         {"agents": 3, "runs": 6, "mapped": 3, "named": 2, "opened": 1, "service_calls": None,
                          "service_failed": None})
        # Without the map: the counts it can still give.
        (snap / kr.MAP).unlink()
        self.assertEqual(run_metrics.knowledge(str(root / "k.json"), str(snap)),
                         {"agents": 3, "runs": 6, "mapped": None, "named": None, "opened": None, "service_calls": None,
                          "service_failed": None})
        # With a knowledge service: every caller's calls, and the failed ones.
        (root / "s.json").write_text(service_record())
        self.assertEqual({k: v for k, v in run_metrics.knowledge(str(root / "s.json"), str(snap)).items()
                          if k.startswith("service")}, {"service_calls": 10, "service_failed": 1})
        self.assertIsNone(run_metrics.knowledge(str(root / "missing.json"), str(snap)))
        self.assertIsNone(run_metrics.knowledge("", str(snap)))
        (root / "none.json").write_text(record(source="none"))
        self.assertIsNone(run_metrics.knowledge(str(root / "none.json"), str(snap)))


if __name__ == "__main__":
    unittest.main()
