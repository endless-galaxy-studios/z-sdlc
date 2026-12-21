"""The knowledge record: which knowledge files a factory run's agents opened (z-sdlc process/factory.md § The
knowledge record). CD reads it as a dropdown in the run's comment and in the PR body it writes, to see whether
agents read the knowledge their dispatch named (CD, 2026-12-13).

Usage:
  python3 -I knowledge_record.py snapshot <repo root> <out dir>
      Before the agent (agent_job.sh freeze): the base's knowledge files (<out dir>/files, one path per line,
      relative to ops/sdlc/knowledge/) and its map (<out dir>/agent-context-map.yaml), when it has one, with the
      orchestrator's shortcut to it (<out dir>/dispatch.json: each agent's mapped files with what each covers, which
      agent_job.sh knowledge-map puts in the workspace as .factory/knowledge.json).
  python3 -I knowledge_record.py shortcut <snapshot dir> <workspace> <out>
      Before the agent (agent_job.sh knowledge-map): the shortcut, less the files the workspace doesn't have.
  python3 -I knowledge_record.py record <snapshot dir> <stamp> <workspace> [<sessions dir> ...]
      After the agent (agent_job.sh knowledge; D2 rule 4: run from $CHECKS, reading nothing in the workspace).
      Prints the record, compact JSON, from the runtime's own account of the run: the step's execution file (EXEC
      in the environment), or, when the step left none (a time limit, a crash), the session files written since
      <stamp> under the <sessions dir>s. <workspace> is the agent's working directory: relative paths are resolved
      against it as text, and nothing there is read. MCP_EXPECTED in the environment is the stage's expected list
      (services.py, frozen in $CHECKS): when an entry there is the project's knowledge service (`knowledge: true`),
      the record also counts each run's calls to that entry's listed tools.
  python3 -I knowledge_record.py render [--label TEXT] [--room BYTES]
      In a writer job, at the root of the default branch's checkout: the dropdown for the record in KNOWLEDGE (the
      agent job's output), counted against this checkout's map, knowledge files and installed agents, after a blank
      line, to append to a post. Prints one "not recorded" line when the record is empty or doesn't check, and nothing
      when KNOWLEDGE isn't set. BYTES is how much of the post is written already: the dropdown gives way to one line,
      and that to nothing, rather than take the post past MAX_POST.

The record holds what happened: each subagent run's type, the knowledge files its dispatch prompt named and the ones it
opened, the files the orchestrator opened, as types, paths and numbers; with a knowledge service, how many calls to
each of its listed tools came back without an error, and how many failed, by the same callers, and whether the run's
init event saw the server connect. Its one agent text is the knowledge service's calls (CD, 2026-12-21): each caller's
first CALLS_KEPT, in order, with each parameter cut to VALUE_CUT characters, and a short form of what came back (how
many results and the first titles, never their text); the writer shows them only inside code spans, neutralized. The
metrics record (metrics) keeps only numbers. A file counts as opened
when a call whose result came back read it with Read (and the read didn't fail), grepped it with Grep, or ran a
reading command on it in Bash (cat, head, tail, sed, awk, less, more, grep, rg, jq, yq, nl), a glob included. Glob,
and a Grep or grep -r over a directory, don't count. In Bash it errs toward not counting: grep's pattern, an option's
value, a redirection's target, a heredoc's body and a command after || aren't reads, a cd in a subshell stays there,
and of a call that failed only grep and rg reads count (finding nothing exits 1). The map itself isn't a knowledge
file here: reads of it are counted apart, as an agent looking up its own entry. A run's type comes from the runtime: in the
execution file, the subagent's records and its task_started event carry it; in the session files, the parent's Agent
call does (found by the meta file's toolUseId, or by the agentId the call's result names), else the meta file's
spawnedAgentType, else its agentType when the dispatch wasn't named. Anything else is an unidentified run.

The writer checks what it shows (render): types must be installed agents on the default branch (or Claude Code's
built-in ones), paths must be knowledge files in its own checkout; anything else is left out and counted.
Standard library only, so nothing new goes into the job image.
"""

import collections
import datetime
import fnmatch
import json
import os
import pathlib
import posixpath
import re
import shlex
import sys

KNOWLEDGE = "ops/sdlc/knowledge"
MAP = "agent-context-map.yaml"
# The map's paths, as installed maps write them.
MAP_PREFIXES = ("ops/sdlc/knowledge/", "[sdlc-root]/knowledge/")
READERS = {"cat", "head", "tail", "sed", "awk", "less", "more", "grep", "rg", "jq", "yq", "nl"}
# Readers whose first operand is a pattern, not a file, unless an option gives the pattern.
PATTERN_FIRST = {"grep", "rg"}
PATTERN_OPTIONS = {"-e", "-f", "--regexp", "--file"}
# Options whose value is the next word, per reader (the ones whose value could be taken for a file it reads).
VALUE_OPTIONS = {
    "grep": {"-e", "-f", "--regexp", "--file", "-A", "-B", "-C", "-m", "--max-count", "--context", "--after-context",
             "--before-context", "--include", "--exclude"},
    "rg": {"-e", "-f", "--regexp", "--file", "-A", "-B", "-C", "-m", "--max-count", "--context", "--after-context",
           "--before-context", "-g", "--glob", "-t", "--type", "-T", "--type-not"},
    "sed": {"-e", "-f", "--expression", "--file"},
    "awk": {"-f", "-v", "-F"},
    "head": {"-n", "-c"}, "tail": {"-n", "-c"},
    "jq": {"-f", "--from-file"},
}
# Options that take two words: (the words that aren't files, then whether the last is a file it reads).
TWO_WORD_OPTIONS = {"jq": {"--arg": False, "--argjson": False, "--slurpfile": True, "--rawfile": True}}
# Redirections whose next word isn't a file read: an output's target, a heredoc's delimiter, a here-string's text.
REDIRECTS = {">", ">>", ">|", "&>", "&>>", "<>", "<<", "<<-", "<<<", ">&", "<&"}
# A type as the runtime writes it (plugin agents carry a colon); the writer narrows it to installed agents.
RUN_TYPE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")
SHOWN_TYPE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,63}$")
BUILT_IN = {"general-purpose", "Explore", "Plan", "claude", "claude-code-guide", "statusline-setup"}
# A knowledge file's path, relative to ops/sdlc/knowledge/: plain enough to show in a code span.
REL = re.compile(r"^[A-Za-z0-9_.@+-]+(?:/[A-Za-z0-9_.@+-]+)*$")
MAX_RECORD = 16_000
# The knowledge service's call details, on top of MAX_RECORD: the record travels as a job output into the writer step's
# environment, where one variable can hold 128 KiB. Past it the details are left out and the counts stay.
MAX_LOG = 48_000
# The dropdown's share of a PR body or comment, and the whole post (implement_guard.MAX_POST, which a test holds this
# to). The shell report steps pass how much of the post is written already (render --room).
MAX_KNOWLEDGE = 6_000
# The call details' own share, beside the dropdown's: past it, or past the post's room, they give way first.
MAX_CALL_LIST = 24_000
MAX_POST = 60_000
FOOTER_ROOM = 400
OPERATORS = set(";&|()")
# Compound commands' reserved words: what runs between an opener and its closer may run never, or many times.
OPENERS = {"if", "while", "until", "for", "case", "select"}
CLOSERS = {"fi", "done", "esac"}
LEADERS = {"then", "do", "else", "elif", "!"}
# Where a record came from; the last two are no record of the run.
SOURCES = ("execution", "sessions", "none", "no-snapshot")
# A knowledge service's name and its tools' names, as services.py takes them.
SERVICE_NAME = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
TOOL = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
# A knowledge service call's details (CD, 2026-12-21): each caller's first CALLS_KEPT calls; of each, its first
# ARGS_KEPT parameters, each cut to VALUE_CUT characters, and of what came back the count and the first TITLES_KEPT
# titles, each cut to TITLE_CUT, with their scores.
CALLS_KEPT = 20
ARGS_KEPT = 8
VALUE_CUT = 150
TITLES_KEPT = 5
TITLE_CUT = 80
ARG = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,39}$")
CALL_KEYS = {"tool", "args", "failed", "results", "titles"}


# ── Before the agent ────────────────────────────────────────────────────────────────────────────────────────────


def snapshot(repo, out):
    """The base's knowledge files and map, for the record after the agent. A project with none writes an empty list."""
    base = pathlib.Path(repo) / KNOWLEDGE
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    files = sorted(knowledge_files(base))
    (out / "files").write_text("".join(f + "\n" for f in files))
    for stale in (MAP, "dispatch.json"):
        (out / stale).unlink(missing_ok=True)
    if (base / MAP).is_file() and not (base / MAP).is_symlink():
        (out / MAP).write_bytes((base / MAP).read_bytes())
        # The orchestrator's shortcut (agent_job.sh knowledge-map puts it in the workspace): each agent's mapped
        # files with what each covers, so a dispatch names them without opening the map and every file.
        try:
            entries = dispatch_map(base, parse_map((base / MAP).read_text(encoding="utf-8")), set(files))
        except (Unreadable, OSError, UnicodeDecodeError):
            entries = None
        if entries is not None and any(entries["agents"].values()):
            (out / "dispatch.json").write_text(json.dumps(entries, indent=1) + "\n")
    return len(files)


MAX_COVERS = 200


def covers(path):
    """What a knowledge file covers, in one line: its top-level `description:` (inline, or a folded or literal block),
    else its first heading or title comment. Cut to MAX_COVERS characters."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    text = ""
    for i, line in enumerate(lines):
        m = re.match(r"^description:\s*(.*)$", line)
        if m:
            value = m.group(1).strip()
            # A block header may carry a comment: `description: >- # summary`.
            if re.fullmatch(r"(?:[>|][+-]?)?\s*(?:#.*)?", value):
                block = []
                for nxt in lines[i + 1:]:
                    if nxt.strip() and not nxt.startswith((" ", "\t")):
                        break
                    block.append(nxt.strip())
                value = " ".join(b for b in block if b)
            text = value.strip("\"'")
            break
    if not text:
        text = next((re.sub(r"^#+\s*", "", l).strip() for l in lines if re.match(r"^#+\s*\S", l)), "")
    text = " ".join(text.split())
    return text if len(text) <= MAX_COVERS else text[:MAX_COVERS - 3].rstrip() + "..."


def spec_relevant(path):
    """A knowledge file's top-level `spec_relevant:` (sdlc-plan's spec-time filter), or None when it has none."""
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r"^spec_relevant:\s*(true|True|TRUE|false|False|FALSE)\s*(?:#.*)?$", line)
            if m:
                return m.group(1).lower() == "true"
    except OSError:
        pass
    return None


def dispatch_map(base, mapping, files):
    """For each agent with an entry: its mapped files that exist, as repository paths, each with what it covers and
    its `spec_relevant` (true, false or null), so sdlc-plan's spec-time filter needs no file opened; and whether that
    filter is on at all (`spec_filter`: some knowledge file in the project, mapped or not, is tagged true)."""
    base = pathlib.Path(base)
    return {"spec_filter": any(spec_relevant(base / f) for f in sorted(files) if f.endswith((".yaml", ".yml"))),
            "agents": {agent: [{"path": f"{KNOWLEDGE}/{f}", "covers": covers(base / f),
                                "spec_relevant": spec_relevant(base / f)}
                               for f in paths if f in files and f != MAP]
                       for agent, paths in sorted(mapping.items())}}


def shortcut(snapshot_dir, workspace, out):
    """The workspace's .factory/knowledge.json: the default branch's map (freeze's snapshot), with the paths, what
    each covers, `spec_relevant` and `spec_filter` read from the agent's own checkout, which a resumed plan or a
    continued PR may have on an older tree: a mapped file it doesn't have is left out. Before the agent only. False,
    with no file left behind, when there's no map to install from."""
    out = pathlib.Path(out)
    if out.parent.is_symlink():
        raise ValueError(f"{out.parent} is a symlink")
    try:
        mapping = parse_map(pathlib.Path(snapshot_dir, MAP).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        mapping = None
    base = pathlib.Path(workspace) / KNOWLEDGE
    entries = dispatch_map(base, mapping, knowledge_files(base)) if mapping is not None \
        and pathlib.Path(snapshot_dir, "dispatch.json").is_file() else None
    # A map whose files aren't on disk (an adapter that keeps knowledge in its own store) is no shortcut: the skills'
    # own lookup applies.
    if entries is None or not any(entries["agents"].values()):
        if out.is_symlink() or out.is_file():
            out.unlink()
        return False
    # Written beside it and moved into place, never through whatever already sits at the path.
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    tmp.unlink(missing_ok=True)
    tmp.write_text(json.dumps(entries, indent=1) + "\n")
    os.replace(tmp, out)
    return True


def knowledge_files(base):
    """Every regular file under the knowledge directory, relative to it, the map included; no symlinks."""
    base = pathlib.Path(base)
    out = set()
    if not base.is_dir() or base.is_symlink():
        return out
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))]
        for name in filenames:
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, base).replace(os.sep, "/")
            if not os.path.islink(path) and os.path.isfile(path) and REL.fullmatch(rel):
                out.add(rel)
    return out


# ── After the agent: the runtime's account of the run ───────────────────────────────────────────────────────────


class Run:
    """One thread of the run: the orchestrator's, or one subagent's (one Agent call)."""

    def __init__(self, kind):
        self.kind = kind          # "orchestrator" or "subagent"
        self.type = None
        self.prompt = ""
        self.uses = {}            # tool_use id -> (name, input), in order
        self.results = set()      # tool_use ids whose result came back
        self.errors = set()       # tool_use ids whose result was an error
        self.outputs = {}         # tool_use id -> an MCP call's result content (what came back)
        self.cwd = None
        self.servers = None       # the orchestrator's: MCP server name -> the statuses its init events gave

    def add(self, message):
        """A message's tool calls and failed results."""
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            return
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use" and isinstance(block.get("id"), str):
                self.uses.setdefault(block["id"], (block.get("name"), block.get("input")))
            elif block.get("type") == "tool_result":
                self.results.add(block.get("tool_use_id"))
                used = self.uses.get(block.get("tool_use_id"))
                if used and isinstance(used[0], str) and used[0].startswith("mcp__"):
                    self.outputs[block.get("tool_use_id")] = block.get("content")
                if block.get("is_error") is True:
                    self.errors.add(block.get("tool_use_id"))


def agent_calls(runs):
    """Every Agent call in the run, from any thread (a nested subagent's call is in its parent's): id -> input."""
    calls = {}
    for run in runs:
        for uid, (name, inp) in run.uses.items():
            if name in ("Agent", "Task") and isinstance(inp, dict):
                calls[uid] = inp
    return calls


def text_of(content):
    """A first message's text: the string, or its text blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content
                         if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str))
    return ""


def valid_type(value):
    return value if isinstance(value, str) and RUN_TYPE.fullmatch(value) else None


def from_execution(events):
    """The threads in the agent step's execution file (claude-code-action's record of the stream). The orchestrator's
    records have no parent_tool_use_id; a subagent's carry its Agent call's ID, and (Claude Code 2.1.316, the pinned
    action's) its subagent_type, as its task_started event does."""
    orchestrator, subagents, tasks = Run("orchestrator"), {}, {}
    for e in events:
        if not isinstance(e, dict):
            continue
        if e.get("type") == "system" and e.get("subtype") == "task_started" and isinstance(e.get("tool_use_id"), str):
            tasks[e["tool_use_id"]] = e
            continue
        if e.get("type") == "system" and e.get("subtype") == "init" and e.get("parent_tool_use_id") is None \
                and isinstance(e.get("mcp_servers"), list):
            orchestrator.servers = orchestrator.servers or {}
            for s in e["mcp_servers"]:
                if isinstance(s, dict) and isinstance(s.get("name"), str):
                    orchestrator.servers.setdefault(s["name"], set()).add(s.get("status"))
            continue
        if e.get("type") not in ("assistant", "user"):
            continue
        parent = e.get("parent_tool_use_id")
        if parent is None:
            run = orchestrator
        elif isinstance(parent, str):
            run = subagents.setdefault(parent, Run("subagent"))
            run.type = run.type or valid_type(e.get("subagent_type"))
        else:
            continue
        run.add(e.get("message"))
    # A subagent the runtime started is a run even when it stopped before a record of its own.
    for parent, task in tasks.items():
        if task.get("task_type", "local_agent") == "local_agent":
            subagents.setdefault(parent, Run("subagent"))
    calls = agent_calls([orchestrator, *subagents.values()])
    for parent, run in subagents.items():
        task, call = tasks.get(parent) or {}, calls.get(parent) or {}
        run.type = run.type or valid_type(task.get("subagent_type")) or valid_type(call.get("subagent_type"))
        prompt = task.get("prompt") if isinstance(task.get("prompt"), str) else call.get("prompt")
        run.prompt = prompt if isinstance(prompt, str) else ""
    return [orchestrator, *subagents.values()]


def timestamp(value):
    try:
        return datetime.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError, TypeError):
        return None


def transcript(path, since):
    """A session file's assistant and user records written since <since> (a resumed session's file holds the earlier
    run's too), one at a time."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(r, dict) or r.get("type") not in ("assistant", "user"):
                    continue
                at = timestamp(r.get("timestamp"))
                if at is not None and at < since:
                    continue
                yield r
    except OSError:
        return


def session_files(roots, since):
    """The session files written since <since>: (main transcripts, subagent transcripts). A fresh session is
    <projects>/<project>/<session>.jsonl, its subagents in <session>/subagents/agent-<id>.jsonl; a resumed one
    continues beside the file it resumed from ($CHECKS)."""
    mains, subs = [], []
    for root in roots:
        if not os.path.isdir(root):
            continue
        top = root.rstrip("/").count("/")
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))]
            if dirpath.rstrip("/").count("/") - top >= 4:
                dirnames[:] = []
            for name in filenames:
                path = os.path.join(dirpath, name)
                if not name.endswith(".jsonl") or os.path.islink(path):
                    continue
                try:
                    if os.path.getmtime(path) < since:
                        continue
                except OSError:
                    continue
                if os.path.basename(dirpath) == "subagents" and name.startswith("agent-"):
                    subs.append(path)
                else:
                    mains.append(path)
    return sorted(mains), sorted(subs)


def read_meta(path):
    try:
        with open(path, encoding="utf-8") as f:
            meta = json.load(f)
        return meta if isinstance(meta, dict) else {}
    except (OSError, ValueError):
        return {}


def from_sessions(roots, since):
    """The threads in the session files: the main transcripts are the orchestrator's (a sidechain record in one is
    a subagent's in an older layout, and left out); each subagents/agent-<id>.jsonl is one subagent run."""
    mains, subs = session_files(roots, since)
    orchestrator, runs, results = Run("orchestrator"), [], {}
    if not mains and not subs:
        return []

    def take(run, records):
        """Each record into the run; returns the first user message's text, the dispatch prompt."""
        first = None
        for r in records:
            if first is None and r.get("type") == "user" and isinstance(r.get("message"), dict):
                first = text_of(r["message"].get("content"))
            run.cwd = run.cwd or (r.get("cwd") if isinstance(r.get("cwd"), str) else None)
            run.add(r.get("message"))
            # An Agent call's result names the agent it started: the link when the meta file has no toolUseId.
            result, message = r.get("toolUseResult"), r.get("message")
            if isinstance(result, dict) and isinstance(result.get("agentId"), str) and isinstance(message, dict):
                content = message.get("content")
                for block in content if isinstance(content, list) else []:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        results[result["agentId"]] = block.get("tool_use_id")
        return first or ""

    for path in mains:
        take(orchestrator, (r for r in transcript(path, since) if r.get("isSidechain") is not True))
    subagents = []
    for path in subs:
        run = Run("subagent")
        run.prompt = take(run, transcript(path, since))
        agent_id = os.path.basename(path)[len("agent-"):-len(".jsonl")]
        subagents.append((run, agent_id, read_meta(path[:-len(".jsonl")] + ".meta.json")))
    calls = agent_calls([orchestrator] + [run for run, _, _ in subagents])
    names = collections.defaultdict(list)
    for call in calls.values():
        if isinstance(call.get("name"), str):
            names[call["name"]].append(call)
    for run, agent_id, meta in subagents:
        call = calls.get(meta.get("toolUseId")) or calls.get(results.get(agent_id))
        if call is None and len(names.get(meta.get("agentType"), [])) == 1 and "name" in meta:
            call = names[meta["agentType"]][0]
        if call:
            run.type = valid_type(call.get("subagent_type"))
            if isinstance(call.get("prompt"), str):
                run.prompt = call["prompt"]
        run.type = run.type or valid_type(meta.get("spawnedAgentType"))
        if run.type is None and "name" not in meta and not meta.get("isFork"):
            run.type = valid_type(meta.get("agentType"))
        runs.append(run)
    return [orchestrator, *runs]


# ── What a run opened ───────────────────────────────────────────────────────────────────────────────────────────


class Knowledge:
    """The base's knowledge files (the map left out), as paths relative to the knowledge directory and as the
    absolute paths the agent's tools would use in <workspace>."""

    def __init__(self, files, workspace):
        self.files = {f for f in files if REL.fullmatch(f) and f != MAP}
        self.has_map = MAP in files
        self.prefix = posixpath.normpath(workspace) + "/" + KNOWLEDGE + "/"

    def path(self, value, cwd):
        """The knowledge file <value> names, resolved as text against <cwd>, or None."""
        if not isinstance(value, str) or not value or "\0" in value or value.startswith("~") or "$" in value:
            return None
        if cwd is None and not value.startswith("/"):
            return None  # the directory is unknown (a cd that may not have run)
        full = posixpath.normpath(posixpath.join(cwd or "/", value))
        if not full.startswith(self.prefix):
            return None
        rel = full[len(self.prefix):]
        return rel if rel in self.files or (rel == MAP and self.has_map) else None

    def glob(self, value, cwd):
        """The knowledge files a shell glob names (a * doesn't cross a /)."""
        if not isinstance(value, str) or "$" in value or value.startswith("~") or (cwd is None and not value.startswith("/")):
            return set()
        pattern = posixpath.normpath(posixpath.join(cwd or "/", value))
        depth = pattern.count("/")
        return {f for f in self.files | ({MAP} if self.has_map else set())
                if (self.prefix + f).count("/") == depth and fnmatch.fnmatchcase(self.prefix + f, pattern)}

    def named(self, prompt):
        """The knowledge files a dispatch prompt names, by their path under the knowledge directory."""
        if not prompt:
            return set()
        return {f for f in self.files
                if re.search(r"knowledge/" + re.escape(f) + r"(?![A-Za-z0-9_@+-]|\.[A-Za-z0-9_])", prompt)}


HEREDOC = re.compile(r"(?<!<)<<(?!<)(-?)\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2")


def joins(op):
    """How an operator token joins what follows it: "or" (||), "and" (&&), "end" (; or a background &, which end a
    command list), "pipe" (a pipe), or "group" (parentheses alone, a group's or a substitution's)."""
    core = op.replace("(", "").replace(")", "")
    if "||" in core:
        return "or"
    if "&&" in core:
        return "and"
    if core in ("|", "|&"):
        return "pipe"
    return "group" if not core else "end"


def segments(command):
    """A Bash command's simple commands, as (commands, lists): commands are [words, depth, skippable, list], split
    on lines and on ; & | ( ), with the subshell depth each runs at (a cd inside parentheses stays there); whether
    anything before it in its list could have skipped it (an && or ||, a parenthesis, a group's or a substitution's,
    or a backtick); and which top-level list it's in. A list ends at a ; or a background & outside parentheses, or
    at a line that ends a command: what follows runs whatever came before. lists holds each list's joins (joins()).
    A heredoc's body is data, never commands."""
    # A backslash at a line's end continues the command on the next line, as if neither were there.
    out, lists, depth, lines, i = [], [set()], 0, re.sub(r"\\\n", "", command).splitlines(), 0
    # nest: how deep in a group's or a substitution's parentheses, a brace group or backticks, where a ; or a line
    # doesn't end the top-level list (depth counts parentheses alone: a cd in braces stays after them).
    skippable, nest, ticks, compound = False, 0, False, 0

    def command(seg):
        # Inside a compound command (if, while, until, for, case, select, to its fi, done or esac) a command may run
        # never, or more than once: like a group's, it's skippable and its list is never proven, and a ; or a line
        # inside doesn't end the top-level list.
        nonlocal skippable, compound
        # The command word, past the reserved words that can come before it (then if, do while, ! cat).
        first = next((w for w in seg if w not in LEADERS), "")
        if first in OPENERS:
            compound += 1
        if compound:
            skippable = True
            lists[-1].add("group")
        out.append([seg, depth, skippable, len(lists) - 1])
        if first in CLOSERS and compound:
            compound -= 1

    while i < len(lines):
        # A file descriptor attached to a redirection (2>/dev/null) is the redirection's, never a word.
        line = re.sub(r"(^|\s)[0-9]+(?=[<>])", r"\1", lines[i])
        i += 1
        heredoc = HEREDOC.search(line)
        try:
            lex = shlex.shlex(line, posix=True, punctuation_chars=True)
            lex.whitespace_split = True
            words = list(lex)
        except ValueError:
            words = line.split()
        seg, how = [], None
        for w in words:
            if w and set(w) <= OPERATORS:
                if seg:
                    command(seg)
                seg = []
                how = joins(w)
                depth = max(0, depth + w.count("(") - w.count(")"))
                nest = max(0, nest + w.count("(") - w.count(")"))
                if (")" in w or "(" in w) and how != "group":
                    lists[-1].add("group")
                if how == "end" and nest == 0 and not ticks and not compound:
                    # A background list's status is never the call's.
                    if "&" in w.replace("&&", ""):
                        lists[-1].add("background")
                    lists.append(set())
                    skippable = False
                else:
                    lists[-1].add(how)
                    skippable = skippable or how != "pipe"
            elif (w == "{" and not seg) or (w == "}" and not seg and nest):
                # A brace group: its ; and lines stay inside it, as a group's do.
                if seg:
                    command(seg)
                seg, how = [], "group"
                nest = max(0, nest + (1 if w == "{" else -1))
                lists[-1].add("group")
                skippable = True
            else:
                if "`" in w:
                    lists[-1].add("group")
                    skippable = True
                    ticks = ticks != (w.count("`") % 2 == 1)
                seg.append(w)
                how = None
        # A line that ends a command (a word, or a group that closed) ends the top-level list, unless it's inside one.
        if seg:
            command(seg)
        if (seg or how == "group") and nest == 0 and not ticks and not compound:
            lists.append(set())
            skippable = False
        if heredoc:
            # Skip to the delimiter's line (indented with tabs after <<-).
            while i < len(lines) and (lines[i].lstrip("\t") if heredoc.group(1) else lines[i]) != heredoc.group(3):
                i += 1
            i += 1
    return out, lists


def operands(verb, words):
    """The words a reading command reads as files: not options or their values, not a redirection's target, and not
    grep's or rg's pattern (its first operand, unless -e or -f gives the pattern). An option that takes two words
    (jq's --arg name value) skips both, or skips the name and reads the file (--rawfile name file)."""
    out, skip, given, then = [], False, False, None
    redirected, files = False, []
    # jq -n reads no input: its positional words aren't files it opens (--rawfile's and --slurpfile's still are).
    null_input = verb == "jq" and any(w == "--null-input" or (w.startswith("-") and not w.startswith("--")
                                                              and "n" in w[1:]) for w in words)
    for w in words:
        if redirected:
            redirected = False
        elif w in REDIRECTS:
            # The shell's, wherever it stands (even between an option and its value): its target is never read.
            redirected = True
        elif skip:
            skip = False
        elif then is not None:
            if then:
                files.append(w)
            then = None
        elif w in TWO_WORD_OPTIONS.get(verb, {}):
            skip, then = True, TWO_WORD_OPTIONS[verb][w]
        elif w in VALUE_OPTIONS.get(verb, ()):
            skip = True
            given = given or w in PATTERN_OPTIONS
        elif w.startswith("-") and w != "-":
            given = given or w.startswith(("--regexp=", "--file="))
        else:
            out.append(w)
    if null_input and not any("input" in w for w in out[:1]):
        # Unless its filter reads input itself (input, inputs).
        out = []
    return files + (out[1:] if verb in PATTERN_FIRST and not given else out)


def bash_reads(command, knowledge, cwd, failed=False):
    """The knowledge files a Bash command reads with a reading command, and the directory a cd leaves it in. When the
    command failed, only grep's and rg's reads count (finding nothing exits 1, having read the file); anything else
    may have been refused or found nothing to open."""
    found = set()
    if not isinstance(command, str):
        return found, cwd
    dirs = [cwd]
    segs, lists = segments(command)
    # A command that something before it in its list could have skipped ran for certain only when the call succeeded,
    # it's in the last list (whose status is the call's), and that list joins its commands with && and | alone: then
    # the call's success says each of them ran. Anywhere else (an earlier list, ||, a group, a substitution) it may not
    # have, and its reads don't count: the record may undercount, never overcount.
    last = max((s[3] for s in segs), default=0)
    proven = not failed and lists[last] <= {"and", "pipe"}
    for seg, depth, skippable, which in segs:
        unsure = skippable and not (proven and which == last)
        del dirs[depth + 1:]
        while len(dirs) <= depth:
            dirs.append(dirs[-1])
        words = list(seg)
        while words and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
            words.pop(0)
        if not words:
            continue
        verb = posixpath.basename(words[0])
        if verb == "cd" and len(words) > 1 and "$" not in words[1] and not words[1].startswith(("~", "-")):
            # A cd that may not have run leaves the directory unknown (None) until a cd to an absolute path.
            if unsure:
                dirs[depth] = None
            elif words[1].startswith("/") or dirs[depth] is not None:
                dirs[depth] = posixpath.normpath(posixpath.join(dirs[depth] or "/", words[1]))
        elif verb in READERS and not unsure and (not failed or verb in PATTERN_FIRST):
            for w in operands(verb, words[1:]):
                if any(c in w for c in "*?["):
                    found |= knowledge.glob(w, dirs[depth])
                else:
                    hit = knowledge.path(w, dirs[depth])
                    if hit:
                        found.add(hit)
    return found, dirs[0]


def opened(run, knowledge, workspace):
    """The knowledge files one run opened. A call counts only once its result came back (a run cut off mid-call
    opened nothing with it), and a Read or Grep only when that result wasn't an error. Of a Bash command that failed,
    only its grep and rg reads count: finding nothing exits 1, having read the file."""
    found, cwd = set(), run.cwd or workspace
    for uid, (name, inp) in run.uses.items():
        inp = inp if isinstance(inp, dict) else {}
        if uid not in run.results:
            continue
        if name == "Read" and uid not in run.errors:
            hit = knowledge.path(inp.get("file_path"), cwd)
        elif name == "Grep" and uid not in run.errors:
            hit = knowledge.path(inp.get("path"), cwd)
        elif name == "Bash":
            reads, cwd = bash_reads(inp.get("command"), knowledge, cwd, uid in run.errors)
            found |= reads
            continue
        else:
            continue
        if hit:
            found.add(hit)
    return found


def knowledge_service(path):
    """The stage's knowledge service, from its expected list (services.py): (name, its listed tools' final names), or
    None when there's no list, it doesn't read, or no one entry in it says knowledge true."""
    if not path:
        return None
    try:
        data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return None
    entries = data.get("services") if isinstance(data, dict) else None
    flagged = [s for s in entries if isinstance(s, dict) and s.get("knowledge") is True] \
        if isinstance(entries, list) else []
    if len(flagged) != 1:
        return None
    name, tools = flagged[0].get("name"), flagged[0].get("tools")
    if not (isinstance(name, str) and SERVICE_NAME.fullmatch(name) and isinstance(tools, list)):
        return None
    prefix = f"mcp__{name}__"
    final = frozenset(t for t in tools if isinstance(t, str) and t.startswith(prefix) and TOOL.fullmatch(t[len(prefix):]))
    return (name, final) if final else None


def service_calls(run, service):
    """One run's calls to the knowledge service's listed tools whose result came back: (tool -> calls that weren't an
    error, how many were). A call cut off before its result, or to a tool the entry doesn't list, isn't counted."""
    name, tools = service
    done, failed = collections.Counter(), 0
    for uid, (tool, _) in run.uses.items():
        if tool not in tools or uid not in run.results:
            continue
        if uid in run.errors:
            failed += 1
        else:
            done[tool[len(f"mcp__{name}__"):]] += 1
    return done, failed


def cut(text, limit):
    return text if len(text) <= limit else text[:limit - 1] + "\u2026"


def shown_value(value):
    """A parameter as the record keeps it: a string as it is, anything else as compact JSON, whitespace collapsed and
    cut to VALUE_CUT."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return cut(" ".join(text.split()), VALUE_CUT)


def score(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and abs(value) < 1e9:
        return round(float(value), 4)
    return None


def summary_of(content):
    """What a call's result says, in short: (how many results, [(title, score)]), when its text is a JSON object with a
    `results` list (its `count` when it gives one) or is that list, each result an object with a `title` (or `name`)
    and maybe a `score`; or (None, [(title, None)]) for an object with a `title`, one entry read or saved. Anything
    else: (None, None), and nothing is shown of it."""
    text = text_of(content)
    try:
        data = json.loads(text) if text.lstrip().startswith(("{", "[")) else None
    except (ValueError, RecursionError):
        return None, None
    items = data if isinstance(data, list) else data.get("results") if isinstance(data, dict) else None
    if isinstance(items, list):
        n = data.get("count") if isinstance(data, dict) else None
        n = n if isinstance(n, int) and not isinstance(n, bool) and n >= len(items) else len(items)
        titles = []
        for item in items:
            title = item.get("title", item.get("name")) if isinstance(item, dict) else None
            if isinstance(title, str) and " ".join(title.split()):
                titles.append([cut(" ".join(title.split()), TITLE_CUT), score(item.get("score"))])
            if len(titles) == TITLES_KEPT:
                break
        return n, titles
    if isinstance(data, dict) and isinstance(data.get("title"), str) and " ".join(data["title"].split()):
        return None, [[cut(" ".join(data["title"].split()), TITLE_CUT), None]]
    return None, None


def service_log(run, service):
    """One run's calls to the knowledge service's listed tools whose result came back, in order: each one's tool, its
    parameters, whether it failed, and what its result says in short (summary_of)."""
    name, tools = service
    log = []
    for uid, (tool, inp) in run.uses.items():
        if tool not in tools or uid not in run.results:
            continue
        args = {}
        for key, value in (inp.items() if isinstance(inp, dict) else ()):
            if isinstance(key, str) and ARG.fullmatch(key) and len(args) < ARGS_KEPT:
                args[key] = shown_value(value)
        entry = {"tool": tool[len(f"mcp__{name}__"):], "args": args}
        if uid in run.errors:
            entry["failed"] = True
        else:
            n, titles = summary_of(run.outputs.get(uid))
            if n is not None:
                entry["results"] = n
            if titles:
                entry["titles"] = titles
        log.append(entry)
    return log


def connected(runs, name):
    """Whether the run's init event saw the service connect: None when the record has no init event (the session
    files have none), and False when the server isn't among those it lists."""
    servers = next((r.servers for r in runs if r.kind == "orchestrator"), None)
    if servers is None:
        return None
    return "connected" in servers.get(name, set())


def build(runs, knowledge, workspace, source, service=None):
    """The record: per agent type, its runs, the files its dispatches named and how many runs opened each file; with a
    knowledge service, each caller's calls to it."""
    types = {}
    orchestrator = collections.Counter()
    unidentified = {"runs": 0, "opened": collections.Counter()}
    # (kind, type) -> [calls by tool, failed]: the orchestrator's type is None, as an unidentified run's is.
    calls = collections.defaultdict(lambda: [collections.Counter(), 0])
    logs = collections.defaultdict(list)
    for run in runs:
        files = opened(run, knowledge, workspace)
        if service:
            done, failed = service_calls(run, service)
            caller = (run.kind, None if run.kind == "orchestrator" else run.type)
            calls[caller][0].update(done)
            calls[caller][1] += failed
            logs[caller] += service_log(run, service)
        if run.kind == "orchestrator":
            orchestrator.update(files)
            continue
        if run.type is None:
            unidentified["runs"] += 1
            unidentified["opened"].update(files)
            continue
        entry = types.setdefault(run.type, {"runs": 0, "named": set(), "opened": collections.Counter(), "map": 0})
        entry["runs"] += 1
        entry["named"] |= knowledge.named(run.prompt)
        # Reading the map is how an agent looks up its own entry (its definition's Knowledge Context): counted
        # apart, as runs, since it isn't knowledge itself.
        entry["map"] += MAP in files
        entry["opened"].update(files - {MAP})
    orchestrator.pop(MAP, None)
    unidentified["opened"].pop(MAP, None)

    def used(kind, kind_type):
        done, failed = calls.get((kind, kind_type), (collections.Counter(), 0))
        return {"calls": dict(sorted(done.items())), "failed": failed} if service else {}

    record = {
        "v": 1, "source": source,
        "agents": [{"type": t, "runs": e["runs"], "map": e["map"], "named": sorted(e["named"]),
                    "opened": dict(sorted(e["opened"].items())), **used("subagent", t)} for t, e in sorted(types.items())],
        "orchestrator": {"opened": dict(sorted(orchestrator.items())), **used("orchestrator", None)},
        "unidentified": {"runs": unidentified["runs"], "opened": dict(sorted(unidentified["opened"].items())),
                         **used("subagent", None)},
        "truncated": False,
    }
    if service:
        record["service"] = {"name": service[0], "connected": connected(runs, service[0])}
    if len(compact(record)) > MAX_RECORD:
        # Too long for a job output: the run counts stay, and the service's calls, which its tools list bounds.
        record = {"v": 1, "source": source,
                  "agents": [{"type": a["type"], "runs": a["runs"], **used("subagent", a["type"])}
                             for a in record["agents"]],
                  "orchestrator": used("orchestrator", None),
                  "unidentified": {"runs": unidentified["runs"], **used("subagent", None)}, "truncated": True,
                  **({"service": record["service"]} if service else {})}
        return record
    if service:
        # Each caller's calls in detail, in its own share: past it they're left out (logs false), the counts kept.
        detailed = json.loads(compact(record))
        for part, key in [*((a, ("subagent", a["type"])) for a in detailed["agents"]),
                          (detailed["orchestrator"], ("orchestrator", None)), (detailed["unidentified"], ("subagent", None))]:
            log = logs.get(key, [])
            part.update(log=log[:CALLS_KEPT], log_more=max(0, len(log) - CALLS_KEPT))
        detailed["logs"] = True
        record = detailed if len(compact(detailed)) <= MAX_RECORD + MAX_LOG else {**record, "logs": False}
    return record


def compact(record):
    return json.dumps(record, separators=(",", ":"))


def record_run(snapshot_dir, stamp, workspace, roots, exec_path="", expected_path=""):
    """The record of the agent step: from its execution file when it left one, else from the session files; with the
    stage's knowledge service when its expected list (<expected_path>) names one."""
    try:
        files = pathlib.Path(snapshot_dir, "files").read_text().split()
    except OSError:
        # Without freeze's list nothing can be told apart from a knowledge file: not a record of zero reads.
        return build([], Knowledge([], workspace), workspace, "no-snapshot")
    knowledge = Knowledge(files, workspace)
    runs, source = None, "none"
    if exec_path and os.path.isfile(exec_path):
        try:
            with open(exec_path, encoding="utf-8", errors="replace") as f:
                events = json.load(f)
            # The action's record holds runtime events; an array with none of them is no evidence, so the sessions are read.
            if isinstance(events, list) and any(isinstance(e, dict) and e.get("type") in ("system", "assistant", "user",
                                                                                         "result") for e in events):
                runs, source = from_execution(events), "execution"
        except (OSError, ValueError, RecursionError):
            runs = None
    if runs is None:
        # Only what the runtime wrote since the agent's start: HOME's projects directory outlives the job on a runner
        # that isn't ephemeral, so without the mark there's no telling this run's sessions from earlier ones.
        try:
            since = os.stat(stamp).st_mtime
        except OSError:
            since = None
        runs = from_sessions(roots, since) if since is not None else []
        source = "sessions" if runs else "none"
    return build(runs, knowledge, posixpath.normpath(workspace), source, knowledge_service(expected_path))


# ── The writer: the map and the dropdown ────────────────────────────────────────────────────────────────────────


class Unreadable(ValueError):
    pass


def parse_map(text):
    """agent-context-map.yaml's mappings: type -> paths relative to the knowledge directory. A small line parser for
    the map's one shape (a `mappings:` block of `  <agent>:` keys, each over `    - "<path>"` items), quoted or not,
    with either prefix installed maps use. Anything else in the block raises Unreadable."""
    mapping, current, inside, seen = {}, None, False, False
    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not line.startswith((" ", "\t")):
            inside = line.split("#", 1)[0].strip() == "mappings:"
            seen = seen or inside
            current = None
            continue
        if not inside:
            continue
        key = re.fullmatch(r"  ([A-Za-z0-9][A-Za-z0-9_.:-]{0,63}):\s*(\[\s*\])?\s*(#.*)?", line)
        item = re.fullmatch(r"\s+-\s+(\"[^\"]*\"|'[^']*'|[^\s#\"']+)\s*(#.*)?", line)
        if key:
            current = key.group(1)
            mapping.setdefault(current, [])
        elif item and current is not None:
            value = item.group(1).strip("\"'")
            for prefix in MAP_PREFIXES:
                if value.startswith(prefix) and value[len(prefix):] not in mapping[current]:
                    mapping[current].append(value[len(prefix):])
        else:
            raise Unreadable("a line in mappings isn't an agent or a path")
    if not seen:
        raise Unreadable("no mappings block")
    return mapping


class View:
    """The writer's own checkout of the default branch: its knowledge files, map and installed agents, and its
    knowledge service (services.json's entry with knowledge true), when it has one."""

    def __init__(self, root="."):
        root = self.root = pathlib.Path(root)
        self.files = knowledge_files(root / KNOWLEDGE) - {MAP}
        self.agents = {p.stem for p in (root / ".claude" / "agents").glob("*.md") if p.is_file()} \
            if (root / ".claude" / "agents").is_dir() else set()
        path = root / KNOWLEDGE / MAP
        self.map_state, self.mapping = "found", {}
        if not path.is_file():
            self.map_state = "missing"
        else:
            try:
                self.mapping = {t: [f for f in paths if f in self.files]
                                for t, paths in parse_map(path.read_text(encoding="utf-8")).items()}
            except (Unreadable, OSError, UnicodeDecodeError):
                self.map_state = "unreadable"
        self.service = None
        try:
            data = json.loads((root / ".github/factory/services.json").read_text(encoding="utf-8"))
            names = {e.get("name") for e in data.get("services") if isinstance(e, dict) and e.get("knowledge") is True}
            name = names.pop() if len(names) == 1 else None
            self.service = name if isinstance(name, str) and SERVICE_NAME.fullmatch(name) else None
        except (OSError, ValueError, UnicodeDecodeError, RecursionError, AttributeError, TypeError):
            pass

    def known(self, kind):
        return SHOWN_TYPE.fullmatch(kind) is not None and (kind in self.agents or kind in BUILT_IN)


class Bad(ValueError):
    pass


def counts(value):
    """A {path: runs} object, checked."""
    if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(n, int) and not isinstance(n, bool)
                                              and n >= 1 for k, n in value.items()):
        raise Bad()
    return value


def paths(value):
    if not isinstance(value, list) or not all(isinstance(p, str) for p in value):
        raise Bad()
    return value


def tool_counts(value):
    """A {tool: calls} object, checked."""
    if not isinstance(value, dict) or not all(isinstance(k, str) and TOOL.fullmatch(k) and isinstance(n, int)
                                              and not isinstance(n, bool) and n >= 1 for k, n in value.items()):
        raise Bad()
    return value


def count(value):
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise Bad()
    return value


def checked(text):
    """The agent job's record, its shape checked; raises Bad."""
    try:
        rec = json.loads(text)
    except (ValueError, RecursionError):
        raise Bad()
    if not isinstance(rec, dict) or rec.get("v") != 1 or rec.get("source") not in SOURCES \
            or not isinstance(rec.get("truncated"), bool) or not isinstance(rec.get("agents"), list) \
            or not isinstance(rec.get("orchestrator"), dict) or not isinstance(rec.get("unidentified"), dict):
        raise Bad()
    runs = rec["unidentified"].get("runs")
    if not isinstance(runs, int) or isinstance(runs, bool) or runs < 0:
        raise Bad()
    for a in rec["agents"]:
        if not isinstance(a, dict) or not isinstance(a.get("type"), str) or not isinstance(a.get("runs"), int) \
                or isinstance(a.get("runs"), bool) or a["runs"] < 1:
            raise Bad()
        if not rec["truncated"]:
            paths(a.get("named"))
            counts(a.get("opened"))
            if not isinstance(a.get("map"), int) or isinstance(a.get("map"), bool) or not 0 <= a["map"] <= a["runs"]:
                raise Bad()
    if not rec["truncated"]:
        counts(rec["orchestrator"].get("opened"))
        counts(rec["unidentified"].get("opened"))
    # The knowledge service's calls (optional: a record from before them, or of a stage without one, has none).
    service = rec.get("service")
    if service is not None:
        up = service.get("connected") if isinstance(service, dict) else None
        if not isinstance(service, dict) or not isinstance(service.get("name"), str) \
                or not SERVICE_NAME.fullmatch(service["name"]) or not (up is None or isinstance(up, bool)):
            raise Bad()
        for part in (*rec["agents"], rec["orchestrator"], rec["unidentified"]):
            tool_counts(part.get("calls"))
            count(part.get("failed"))
            if rec.get("logs") is True:
                call_log(part.get("log"))
                count(part.get("log_more"))
    if "logs" in rec and (not isinstance(rec["logs"], bool) or service is None or rec["truncated"]):
        raise Bad()
    return rec


def call_log(value):
    """A caller's call details, checked: at most CALLS_KEPT, each in the shape service_log writes."""
    if not isinstance(value, list) or len(value) > CALLS_KEPT:
        raise Bad()
    for e in value:
        if not isinstance(e, dict) or not set(e) <= CALL_KEYS or not isinstance(e.get("tool"), str) \
                or not TOOL.fullmatch(e["tool"]) or not isinstance(e.get("args"), dict) or len(e["args"]) > ARGS_KEPT:
            raise Bad()
        if not all(isinstance(k, str) and ARG.fullmatch(k) and isinstance(v, str) and len(v) <= VALUE_CUT
                   for k, v in e["args"].items()):
            raise Bad()
        if "failed" in e and e["failed"] is not True:
            raise Bad()
        if "results" in e:
            count(e["results"])
        titles = e.get("titles", [])
        if not isinstance(titles, list) or len(titles) > TITLES_KEPT or ("failed" in e and ("titles" in e or "results" in e)):
            raise Bad()
        for t in titles:
            if not (isinstance(t, list) and len(t) == 2 and isinstance(t[0], str) and 0 < len(t[0]) <= TITLE_CUT
                    and (t[1] is None or score(t[1]) == t[1])):
                raise Bad()


def code(files):
    return ", ".join(f"`{f}`" for f in sorted(files))


def code_runs(opened):
    return ", ".join(f"`{f}` ({n} run{'s' if n != 1 else ''})" for f, n in sorted(opened.items(), key=lambda x: (-x[1], x[0])))


def plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


# Characters agent text never brings into a post: C0 and C1 controls, and bidi overrides and isolates.
UNSEEN = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


def literal_code(text):
    """Agent text as one code span: its controls dropped, whitespace collapsed, a backtick made a quote, and (as
    implement_guard.escape does) no marker, @mention or #ref, in case the span is ever read as text."""
    text = " ".join(UNSEEN.sub(" ", text).split()).replace("`", "'")
    text = text.replace("<!--", "<\u200b!--")
    text = re.sub(r"@(?=[A-Za-z0-9])", "@\u200b", text)
    text = re.sub(r"(?i)\bGH-(?=\d)", "GH\u200b-", text)
    text = re.sub(r"/issues/(?=\d)", "/issues/\u200b", text)
    text = re.sub(r"#(?=\d)", "#\u200b", text)
    return f"`{text}`" if text.strip() else '`""`'


def call_lines(part):
    """A caller's calls in detail, one nested line each, in the order made: the tool, its parameters, and what came
    back in short."""
    out = []
    for e in part.get("log") or []:
        line = f"  - `{e['tool']}`"
        if e["args"]:
            line += " " + ", ".join(f"{k}: {literal_code(v)}" for k, v in e["args"].items())
        if e.get("failed"):
            line += " \u2192 failed"
        elif "results" in e:
            titles = e.get("titles") or []
            shown = ", ".join(literal_code(t) + (f" ({s:.2f})" if s is not None else "") for t, s in titles)
            line += f" \u2192 {plural(e['results'], 'result')}" + (f": {shown}" if shown else "") \
                + (", \u2026" if titles and e["results"] > len(titles) else "")
        elif e.get("titles"):
            line += f" \u2192 {literal_code(e['titles'][0][0])}"
        out.append(line)
    if part.get("log_more"):
        out.append(f"  - and {plural(part['log_more'], 'more call')}")
    return out


class Lines(list):
    """A dropdown's lines, with the smaller dropdowns to try in turn when it doesn't fit a post (`smaller`)."""

    def __init__(self, lines, smaller=()):
        super().__init__(lines)
        self.smaller = [list(x) for x in smaller]


NOTE = ("\"Opened\" means the agent read the file, or ran a command that printed it. It doesn't show that the agent "
        "applied it. Each agent was asked to read what bears on its task, so \"not opened\" is its judgment, not a "
        "skipped step.")


def not_recorded(why):
    return [f"**Knowledge opened:** not recorded ({why})."]


def service_text(name, part):
    """One caller's calls to the knowledge service, for its line: by tool, most first, and the failed ones apart."""
    calls, failed = part.get("calls") or {}, part.get("failed") or 0
    done = ", ".join(f"`{t}` {n}" for t, n in sorted(calls.items(), key=lambda x: (-x[1], x[0])))
    return (f"{name} calls: {done}" if done else f"no {name} call") + (f" ({failed} failed)" if failed else "")


def service_note(name, files, details=False):
    """The note's sentences on the service's calls: after the file note, or alone when only the calls are shown."""
    calls = (f"A call to {name} counts when its result came back, and one that failed is counted apart. Neither shows "
             f"what the agent made of the answer.")
    if details:
        calls += (f" Each caller's first {CALLS_KEPT} calls are listed in the order made, with their parameters (each cut "
                  f"at {VALUE_CUT} characters) and, when {name} answers in a form the record reads, how many results "
                  f"came back and the first titles, never their text.")
    if files:
        return f"{NOTE} {calls}"
    return (f"{calls} Each agent was asked to search for what bears on its task, and the orchestrator may have "
            f"searched for it before the dispatch.")


def dropdown(text, view, label="Knowledge opened"):
    """The dropdown's lines for the agent job's record (its JSON text). It never refuses: a record that's empty or
    doesn't check is one "not recorded" line."""
    if not (text or "").strip():
        return not_recorded("the agent job recorded nothing")
    try:
        rec = checked(text)
    except Bad:
        return not_recorded("the record isn't knowledge_record.py's")
    if rec["source"] == "none":
        return not_recorded("the runtime left no record of the run")
    if rec["source"] == "no-snapshot":
        return not_recorded("the agent job had no copy of the default branch's knowledge files")
    dropped_runs, dropped_paths = 0, set()
    service = rec.get("service")
    name = service["name"] if service else None
    # The project has a knowledge service, and this record holds none of its calls: the stage doesn't list it, or the
    # run is older than the count.
    absent = None if service else view.service
    # A project whose knowledge is all in its service (no knowledge file on the default branch, and no map) is shown
    # the calls alone: its file counts would be zeros that say nothing.
    files = not ((service or absent) and view.map_state == "missing" and not view.files)
    details = bool(service) and rec.get("logs") is True
    if service:
        note = service_note(name, files, details)
    elif absent and not files:
        note = (f"This run's record holds no calls to {absent}: its stage doesn't list it in services.json, or the run "
                f"is older than the count. Each agent was asked to search for what bears on its task.")
    else:
        note = NOTE

    def keep(found):
        good = {f: n for f, n in (found.items() if isinstance(found, dict) else ((f, 1) for f in found))
                if f in view.files}
        dropped_paths.update(f for f in found if f not in view.files)
        return good

    def calls_in(part):
        return f"; {service_text(name, part)}" if service else ""

    agents = []
    for a in rec["agents"]:
        if not view.known(a["type"]):
            dropped_runs += a["runs"]
            continue
        agents.append(a if rec["truncated"] else {**a, "named": set(keep(a["named"])), "opened": keep(a["opened"])})
    runs = sum(a["runs"] for a in agents)
    mapped = view.mapping if view.map_state == "found" else None

    def summed(part):
        return sum((part.get("calls") or {}).values())

    if service and service.get("connected") is False:
        about_service = f"; {name} didn't connect"
    elif service:
        total = sum(summed(p) for p in (*agents, rec["orchestrator"], rec["unidentified"]))
        mine = summed(rec["orchestrator"])
        about_service = f"; {plural(total, f'{name} call')}" + (f", {mine} by the orchestrator" if total and mine else "")
    elif absent and not files:
        about_service = f"; no {absent} calls recorded"
    else:
        about_service = ""
    if rec["truncated"]:
        lines = [f"- **{a['type']}** ({plural(a['runs'], 'run')})" + (f": {service_text(name, a)}" if service else "")
                 for a in agents]
        if rec["unidentified"]["runs"]:
            lines.append(f"- **Unidentified agents** ({plural(rec['unidentified']['runs'], 'run')})"
                         + (f": {service_text(name, rec['unidentified'])}" if service else ""))
        if service:
            lines.append(f"- **The orchestrator:** {service_text(name, rec['orchestrator'])}")
        lines.append("- File lists left out: the record was too long for the job's output.")
        others = rec["unidentified"]["runs"] + dropped_runs
        more = f"; {plural(others, 'more run')} it couldn't type" if others else ""
        summary = f"{label}: {plural(len(agents), 'agent')} in {plural(runs, 'run')}{more} (file lists left out){about_service}"
        return wrap(summary, lines, dropped_runs, dropped_paths, note)
    orchestrator = keep(rec["orchestrator"]["opened"])
    unidentified = keep(rec["unidentified"]["opened"])

    def lines_for(full, detail=False):
        out, hit, total = [], 0, 0

        def calls_of(part):
            return call_lines(part) if detail else []

        for a in agents:
            head = f"- **{a['type']}** ({plural(a['runs'], 'run')})"
            looked = f"; read the map in {plural(a['map'], 'run')}" if a["map"] else ""
            entry = mapped.get(a["type"]) if mapped is not None else None
            if not files:
                out.append(f"{head}: {service_text(name, a)}{looked}" if service
                           else head + (f": {looked[2:]}" if looked else ""))
                out += calls_of(a)
                continue
            if mapped is None:
                out.append(f"{head}: opened {plural(len(a['opened']), 'knowledge file')}; its dispatch named "
                           f"{len(a['named'])}{looked}{calls_in(a)}")
                if full and a["opened"]:
                    out.append(f"  - Opened: {code_runs(a['opened'])}")
                out += calls_of(a)
                continue
            if entry is None:
                out.append(f"{head}: no entry in the map" + (f"; opened {len(a['opened'])}" if a["opened"] else "")
                           + looked + calls_in(a))
                if full and a["opened"]:
                    out.append(f"  - Opened: {code_runs(a['opened'])}")
                out += calls_of(a)
                continue
            mine = {f: n for f, n in a["opened"].items() if f in entry}
            hit, total = hit + len(mine), total + len(entry)
            out.append(f"{head}: opened {len(mine)} of {plural(len(entry), 'mapped file')}; its dispatch named "
                       f"{len(a['named'] & set(entry))}{looked}{calls_in(a)}")
            if full:
                if mine:
                    out.append(f"  - Opened: {code_runs(mine)}")
                missed = [f for f in entry if f not in mine]
                if missed:
                    out.append(f"  - Not opened: {code(missed)}")
                other = {f: n for f, n in a["opened"].items() if f not in entry}
                if other:
                    out.append(f"  - Also opened, not mapped to it: {code_runs(other)}")
            out += calls_of(a)
        if rec["unidentified"]["runs"]:
            head = f"- **Unidentified agents** ({plural(rec['unidentified']['runs'], 'run')}): "
            if not files:
                out.append(head + service_text(name, rec["unidentified"]) if service else head.rstrip(": "))
            else:
                out.append(head + (f"opened {code_runs(unidentified)}" if full and unidentified
                                   else f"opened {plural(len(unidentified), 'knowledge file')}")
                           + calls_in(rec["unidentified"]))
            out += calls_of(rec["unidentified"])
        if not files:
            out.append(f"- **The orchestrator:** {service_text(name, rec['orchestrator'])}" if service
                       else f"- **The orchestrator:** no {absent} calls recorded")
        else:
            out.append("- **The orchestrator:** " + (f"opened {code(orchestrator)}" if full and orchestrator
                                                     else f"opened {plural(len(orchestrator), 'knowledge file')}")
                       + calls_in(rec["orchestrator"]))
        out += calls_of(rec["orchestrator"])
        return out, hit, total

    lines, hit, total = lines_for(True)
    # Runs it saw but can't show by type: unidentified, or of a type the default branch doesn't install.
    others = rec["unidentified"]["runs"] + dropped_runs
    more = f"; {plural(others, 'more run')} it couldn't type" if others else ""
    if not files:
        summary = f"{label}: {plural(len(agents), 'agent')} in {plural(runs, 'run')}{more}{about_service}"
    elif mapped is None:
        why = "there is no agent-context-map.yaml" if view.map_state == "missing" else "agent-context-map.yaml doesn't parse"
        summary = (f"{label}: {plural(len(agents), 'agent')} in {plural(runs, 'run')}{more}; not checked against a map "
                   f"({why}){about_service}")
    elif not agents and not others:
        summary = f"{label}: no agent was dispatched{about_service}"
    else:
        summary = (f"{label}: {hit} of {plural(total, 'mapped file')}, by {plural(len(agents), 'agent')} in "
                   f"{plural(runs, 'run')}{more}{about_service}")
    # The dropdowns to try, largest first, each within its share: the call details give way first, then the file lists.
    left = ["- Call details left out: the record was too long for the job's output."] \
        if service and rec.get("logs") is False else []
    tries = []
    if details:
        tries.append((wrap(summary, lines_for(True, True)[0] + left, dropped_runs, dropped_paths, note),
                      MAX_KNOWLEDGE + MAX_CALL_LIST))
        left = ["- Call details left out for length."]
    tries.append((wrap(summary, lines + left, dropped_runs, dropped_paths, note), MAX_KNOWLEDGE))
    if files:
        tries.append((wrap(summary, lines_for(False)[0] + left + ["- File lists left out for length."], dropped_runs,
                           dropped_paths, note), None))
    fits = [i for i, (out, share) in enumerate(tries) if share is None or len("\n".join(out)) <= share]
    first = fits[0] if fits else len(tries) - 1
    return Lines(tries[first][0], [out for out, _ in tries[first + 1:]])


def wrap(summary, lines, dropped_runs, dropped_paths, note=NOTE):
    left = []
    if dropped_runs:
        left.append(f"{plural(dropped_runs, 'run')} of agent types not installed on the default branch")
    if dropped_paths:
        left.append(f"{plural(len(dropped_paths), 'path')} not in its knowledge directory")
    if left:
        lines = lines + [f"- Left out: {' and '.join(left)}."]
    return [f"<details><summary>{summary}</summary>", "", note, "", *lines, "", "</details>"]


def metrics(rec, mapping):
    """The record in numbers, for run_metrics.py: the agent types identified, every subagent run (unidentified ones
    included), and (against the frozen map) the mapped files of the types dispatched, how many their dispatches named
    and how many they opened; with a knowledge service, the calls to it that came back (`service_calls`, every
    caller's) and the ones that failed (`service_failed`). None when not recorded."""
    if not isinstance(rec, dict) or rec.get("source") in (None, "none", "no-snapshot"):
        return None
    agents = [a for a in rec.get("agents") or [] if isinstance(a, dict)]
    unidentified = (rec.get("unidentified") or {}).get("runs")
    out = {"agents": len(agents), "runs": sum(a.get("runs", 0) for a in agents if isinstance(a.get("runs"), int))
           + (unidentified if isinstance(unidentified, int) else 0),
           "mapped": None, "named": None, "opened": None, "service_calls": None, "service_failed": None}
    if isinstance(rec.get("service"), dict):
        parts = [p for p in (*agents, rec.get("orchestrator"), rec.get("unidentified")) if isinstance(p, dict)]
        out["service_calls"] = sum(n for p in parts if isinstance(p.get("calls"), dict)
                                   for n in p["calls"].values() if isinstance(n, int))
        out["service_failed"] = sum(p["failed"] for p in parts if isinstance(p.get("failed"), int))
    if mapping is not None and not rec.get("truncated"):
        entries = [(a, set(mapping[a["type"]])) for a in agents if a.get("type") in mapping]
        out["mapped"] = sum(len(e) for _, e in entries)
        out["named"] = sum(len(e & set(a.get("named") or [])) for a, e in entries)
        out["opened"] = sum(len(e & set(a.get("opened") or {})) for a, e in entries)
    return out


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "snapshot" and len(argv) == 4:
        print(f"knowledge files: {snapshot(argv[2], argv[3])}")
        return 0
    if cmd == "shortcut" and len(argv) == 5:
        print(f"knowledge shortcut: {'installed' if shortcut(argv[2], argv[3], argv[4]) else 'none (no map with files)'}")
        return 0
    if cmd == "record" and len(argv) >= 5:
        print(compact(record_run(argv[2], argv[3], argv[4], argv[5:], os.environ.get("EXEC", ""),
                                 os.environ.get("MCP_EXPECTED", ""))))
        return 0
    if cmd == "render":
        opts = dict(zip(argv[2::2], argv[3::2]))
        label = opts.get("--label", "Knowledge opened")
        room = MAX_POST - FOOTER_ROOM - (int(opts["--room"]) if opts.get("--room", "").isdigit() else 0)
        if "KNOWLEDGE" not in os.environ:
            return 0
        try:
            lines = dropdown(os.environ["KNOWLEDGE"], View("."), label)
        except Exception:  # noqa: BLE001 - the dropdown never stops a report
            lines = not_recorded("the record couldn't be rendered")
        # After a blank line, to append to a post; a smaller dropdown when it doesn't fit, the one-line notice when none
        # does, and nothing when that doesn't either.
        for text in ("\n".join(lines), *("\n".join(x) for x in getattr(lines, "smaller", ())),
                     "\n".join(not_recorded("left out: this post is at its size cap"))):
            if len(text.encode()) + 1 <= room:
                print("\n" + text)
                break
        return 0
    print("usage: knowledge_record.py snapshot <repo> <out> | record <snapshot> <stamp> <workspace> [<dir> ...] | "
          "render [--label TEXT]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
