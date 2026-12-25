#!/usr/bin/env bash
# The scaffolding every agent job shares, around the steps that stay in the workflow (the checkout,
# `git remote remove origin`, the tool policy and the agent step).
# Usage: agent_job.sh <command> [args]
#
# Before the agent:
#   freeze [file ...]   copy the factory's scripts, guards, schemas, factory.json, defaults.json and stages.json (and
#                       production/config.json, when there is one), plus the named files (a stage's sandbox
#                       settings), to $CHECKS, with the default branch's knowledge file list and map
#                       ($CHECKS/knowledge, for the knowledge record). Run from .github/factory/
#                       before anything can switch the workspace away from the default branch; every
#                       later call runs the frozen copy in $CHECKS.
#   mcp                 write the MCP config (Context7), set FACTORY_MCP_CONFIG for the next steps and
#                       print its path (a stage that adds servers to it does so in the same step)
#   services [file]     start the stack profile's test services (test-services.sh <socket dir> <database> <stack.python>);
#                       their settings go into the project's env file (factory.json stack.env_file), or into the
#                       file named
#   workspace [<minutes>]
#                       install the profile's test-services wrapper and verify at /opt/factory, with
#                       verify.conf (the stack's directories, plus the lines of the profile's optional
#                       `record` file), run its install.sh (the dependencies), point the project's
#                       paths (stack.env) into the workspace, set the factory's git identity, exclude
#                       what's never the run's work (excludes). Run
#                       after services, and after any secret is out of the environment. <minutes> is the
#                       agent step's own time limit, for verify.conf's deadline= (none without it); the
#                       job's FACTORY_COMMAND_MINUTES (limits.command_minutes) sets the agent's Bash ceiling.
#   excludes <profile>  exclude what's never the run's work from git status: each name the sandbox mounts
#                       over at the workspace's root that doesn't exist there, and the tool state the
#                       profile names (profiles/<profile>/excludes). In .git/info/exclude, for the agent's
#                       git status, and in $CHECKS/excludes, for bundle's check (workspace runs it)
#   browser <stage> <settings>
#                       the browser route (D6): when factory.json's browser block lists the stage (smoke
#                       always counts), add the browser host's front end for the project's Playwright to
#                       the frozen sandbox settings and write /opt/factory/browser.conf for with-browser,
#                       which workspace installed. Run after workspace (it reads the installed client).
#   knowledge-map       the orchestrator's shortcut to the knowledge each dispatch names (Part 1 of z-sdlc's
#                       knowledge-record design): each agent's mapped files on the default branch with what each
#                       covers, from freeze's snapshot, as .factory/knowledge.json, less any file the checkout
#                       doesn't have (run it after a switch). Nothing when there's no map.
#   issue-context <base> [deliverable]
#                       the issue and its comments as .factory/issue-context.json (and $RUNNER_TEMP/issue.json), with
#                       the question the factory is waiting on and CD's picks of its options (questions, answers)
#   issue-comments [<file>]
#                       the issue's comments as JSON: id, author, cd (people.py), created_at, body; oldest first. With
#                       a file, the waiting question and CD's picks there too ({questions, answers})
#   open-work [claim]   what else is in flight (process/factory.md D7): the open PRs into the default branch and the
#                       issues the factory is working on, as .factory/open-work.json (open_work.py snapshot, with
#                       ISSUE_NUMBER's claims). With claim, a fresh start stops here when another open PR says it
#                       closes the issue: its number goes in the step output claimed_by, for the failure report
#   schema <name>       check <name>.schema.json and set FACTORY_<NAME>_SCHEMA for --json-schema
#   advisor <none|opus|fable>
#                       set FACTORY_ADVISOR for --advisor; none switches the advisor tool off
#   resolve-context <merged> <conflicts>
#                       (a resolve) what the agent resolves, as .factory/resolve-context.json: the PR, the issue, the
#                       PR head (BASE) and the default branch's commit merged into it, their merge base, and each file
#                       <conflicts> (switch --merge's, NUL-separated) names, with the default branch's commits since the
#                       merge base that touched it, by subject (the newest 10): data about the other side's intent
#   revise-context <merge base> [<stage> <document> <deliverable>]
#                       (revise stages) the requests the gate gave by ID (REQUESTS, CLAIM), with the PR's facts, as
#                       .factory/revise-context.json
#                       for the agent; fails when there is none. The document stage names its document;
#                       a code PR that executes a plan names the plan and its next gate (PLAN and
#                       NEXT_GATE, from the gate job).
#   ci-context <merge base>
#                       (a CI fix) what CI failed (CI_REPORT, factory-ci's report from the gate), with the PR's facts
#                       and no request, as .factory/ci-context.json
# After the agent (D2 rule 4: run only from $CHECKS):
#   quiesce             no sandbox process may outlive the agent step, and git_guard.sh must pass
#                       before the job runs git in the agent's repository again
#   bundle <base> <bundle> <status> <publishing status> ...
#                       count the commits since <base> (and, with MERGED, a resolve's merge of the default branch's
#                       commit, not since that either: HEAD ^base ^merged); when <status> is one that publishes, require a
#                       commit, write <bundle>, remove the sandbox's empty placeholders at the root and
#                       refuse uncommitted changes, but for $CHECKS/excludes. A publishing status written
#                       with a trailing ? (quoted, so the shell doesn't glob it: revise's 'done?') may also
#                       come back with no commit: then there is no bundle, and the same check of the tree.
#                       needs-input, which implement passes only when the agent committed before asking, never
#                       fails on a tracked change: the question must reach CD, so it's a warning.
#   knowledge           which knowledge files the run's agents opened (knowledge_record.py record: from EXEC, or
#                       from the session files written since the agent's start when the step left no EXEC), as
#                       $RUNNER_TEMP/knowledge.json and the step output record, for the writer's dropdown and
#                       the metrics record; with the calls to the stage's knowledge service when its expected
#                       list ($CHECKS/mcp-expected.json, services.py) names one, each listed with its
#                       parameters and its result in short. It reads nothing in the workspace.
#   lost <who>          an agent step that ended with no result: keep its session log (session_log.sh,
#                       with OAUTH and GHTOKEN to refuse) and say why, as "the <who> agent ..."
#   metrics <stage>     the run's metrics record for the improve loop (run_metrics.py, inputs in the
#                       environment, the knowledge record's numbers included when knowledge made one) at
#                       $RUNNER_TEMP/metrics/metrics.json
# Tested in CI by tests/test_agent_job.py.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
# The issue's comments, oldest first, each with its ID and whether it's CD's (`cd`, people.py's check; never
# author_association, which the workflow token reads as CONTRIBUTOR for a private organization member). From the REST
# API, which gives each author's login, type and ID. A failed check fails the pipeline rather than mislabel CD's words.
# With a path, also the question the factory is waiting on and CD's picks of its options there (questions.py context),
# read from the same comments: a marker counts only from the App's, by its user ID, which the agent's copy leaves out.
issue_comments() {
  local annotated
  annotated=$(gh api "repos/$GITHUB_REPOSITORY/issues/$ISSUE_NUMBER/comments" --paginate \
    --jq '.[] | {id, author: .user.login, created_at, body, user: (.user | {login, type, id})}' \
    | jq -s . | GH_REPO="$GITHUB_REPOSITORY" python3 -I "$here/people.py" annotate)
  if [ -n "${1:-}" ]; then
    # CD's answers as the reply handler's ledger has them (process/factory.md D1 rule 7), wherever CD posted them: the
    # continue that answered the waiting question gives the picks, on this run and every later one; a stage the handler
    # restarted (REPLY_CLAIM) gets that claim's replies; CD's other answers on a PR go with them. A claim or a reply that
    # can't be read fails here: a stage never starts on part of an answer.
    [ -z "${REPLY_CLAIM:-}" ] || [[ $REPLY_CLAIM =~ ^[1-9][0-9]*$ ]] || { echo "::error::not a claim: $REPLY_CLAIM" >&2; exit 1; }
    GH_REPO="$GITHUB_REPOSITORY" python3 -I "$here/reply_state.py" claimed "$ISSUE_NUMBER" ${REPLY_CLAIM:+"$REPLY_CLAIM"} \
      > "$RUNNER_TEMP/claimed.json" || { echo "::error::CD's answers (the reply handler's claims${REPLY_CLAIM:+, claim $REPLY_CLAIM}) couldn't be read" >&2; exit 1; }
    printf '%s' "$annotated" | python3 -I "$here/questions.py" context --claimed "$RUNNER_TEMP/claimed.json" > "$1"
  fi
  printf '%s' "$annotated" | jq '[.[] | {id, author, cd, created_at, body}]'
}

# The factory App's bot user (factory.json, frozen beside this script).
app() {
  app_id=$(jq -r .app.user_id "$here/factory.json")
  app_login=$(jq -r .app.login "$here/factory.json")
  [[ $app_id =~ ^[0-9]+$ ]] || { echo "::error::factory.json has no app.user_id"; exit 1; }
}
# The stack profile and this project's layout (factory.json's stack).
stack() {
  profile=$(jq -r .stack.profile "$here/factory.json")
  [[ $profile =~ ^[a-z0-9-]+$ ]] && [ -d "$here/profiles/$profile" ] \
    || { echo "::error::factory.json's stack.profile names no profile in $here/profiles"; exit 1; }
  python_dir=$(jq -r .stack.python "$here/factory.json")
  node_dir=$(jq -r .stack.node "$here/factory.json")
  env_file=$(jq -r .stack.env_file "$here/factory.json")
  database=$(jq -r .stack.database "$here/factory.json")
  # Optional: the Django settings module a django-node profile's verify passes as --settings. Empty for any other.
  # `// empty` because jq prints a missing key as the word null, which looks like a module name.
  test_settings=$(jq -r '.stack.test_settings // empty' "$here/factory.json")
  [[ -z $test_settings || $test_settings =~ ^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$ ]] \
    || { echo "::error::factory.json's stack.test_settings isn't a dotted Python module name"; exit 1; }
  # Optional: how long the project's full test suite takes, run serially on the runner, in minutes; a profile's verify
  # starts the full suite only when that much time is left (django-node). Empty for a project that hasn't timed it.
  suite_minutes=$(jq -r '.stack.suite_minutes // empty' "$here/factory.json")
  [[ -z $suite_minutes || $suite_minutes =~ ^[1-9][0-9]{0,2}$ ]] \
    || { echo "::error::factory.json's stack.suite_minutes isn't a whole number of minutes from 1 to 999"; exit 1; }
  # Optional: the project's own CI checks that no verify area runs (stack.gates; verify-gates runs them). Each is one
  # plain command line, the shape verify-gates checks again: at most 30 of them, each at most 200 characters; \A and \z,
  # since ^ and $ would let a newline carry a second line into verify.conf. Anything else stops the job.
  gate_lines=$(jq -r '.stack.gates // [] | if type != "array" or length > 30 then error("not a list of at most 30")
      else .[] | if type == "string" and length <= 200 and test("\\A[A-Za-z0-9._/@=:,+-]+( [A-Za-z0-9._/@=:,+-]+)*\\z")
      then "gate=" + . else error("not a plain command: " + (tostring | .[0:80])) end end' "$here/factory.json") \
    || { echo "::error::factory.json's stack.gates must be a list of at most 30 plain command lines (words of letters, digits and ._/@=:,+-, at most 200 characters)"; exit 1; }
}
# The names the sandbox mounts over at the workspace's root (Claude Code 2.1.330's sandbox). Where none exists it
# makes an empty file there to mount on, which sandboxed `git status` lists as untracked while a command runs, and
# removes it when the command ends, unless the sandbox is killed: both seen in the pilot project's first implement
# run, whose agent saw all nine in every `git status` and whose bundle step found none.
ROOT_MOUNTS=".bash_profile .bashrc .gitconfig .profile .ripgreprc .zprofile .zshrc .idea .vscode"
# Excluded where none exists, so the agent never stages one, or spends turns on a file it can't remove. No trailing
# slash: the placeholder is a file, which /.vscode/ wouldn't match. Only where none exists: a project's own stays seen.
# Then the profile's tool state, which its tools write in the checkout (ASP.NET Core's .aspnet/, say). The same
# patterns go in $CHECKS/excludes, which the sandbox can't write, since whether Claude Code keeps the job's lines in
# .git/info/exclude when it writes its own isn't seen yet: bundle's check reads that copy.
excludes() {
  local profile=$1 p patterns=()
  for p in $ROOT_MOUNTS; do
    if [ ! -e "$p" ] && [ ! -L "$p" ]; then patterns+=("/$p"); fi
  done
  if [ -f "$here/profiles/$profile/excludes" ]; then
    while IFS= read -r p; do
      case $p in ''|'#'*) continue ;; esac
      [[ $p =~ ^[A-Za-z0-9._/*-]+$ ]] || { echo "::error::profiles/$profile/excludes: not a plain pattern: $p"; exit 1; }
      patterns+=("$p")
    done < "$here/profiles/$profile/excludes"
  fi
  mkdir -p .git/info
  # A last line without its newline would take the first pattern onto it.
  if [ -s .git/info/exclude ] && [ -n "$(tail -c 1 .git/info/exclude)" ]; then echo >> .git/info/exclude; fi
  : > "$CHECKS/excludes"
  for p in ${patterns[@]+"${patterns[@]}"}; do
    grep -qxF -- "$p" .git/info/exclude 2> /dev/null || echo "$p" >> .git/info/exclude
    echo "$p" >> "$CHECKS/excludes"
  done
  chmod 644 "$CHECKS/excludes"
}
cmd=${1:-}
if [ $# -gt 0 ]; then shift; fi

case "$cmd" in
  freeze)
    install -d -m 700 "$CHECKS"
    # Where a runner host signed in to ChatGPT leaves the external review's token (host/review_login.py). The sandbox
    # refuses it to the agent, so it's there on every runner: a path that isn't can't be refused.
    if [ "${RUNNER_TEMP:-}" = /__w/_temp ]; then mkdir -p /__w/_factory-review; fi
    install -m 644 "$here"/*.py "$here"/*.schema.json "$CHECKS/"
    install -m 755 "$here"/*.sh "$CHECKS/"
    install -m 644 "$here/factory.json" "$here/defaults.json" "$here/stages.json" "$CHECKS/"
    # The production tier's settings, when the project has one: the guard's branch and resume checks read its
    # deny_deploy_paths while production deploys execution PRs (implement_guard.fallback_paths).
    if [ -f "$here/production/config.json" ]; then
      install -d -m 700 "$CHECKS/production"
      install -m 644 "$here/production/config.json" "$CHECKS/production/"
    fi
    # The browser route's wrapper and smoke probe (D6), the project gates' runner (verify-gates), and a revision's merge
    # of the default branch (merge-default).
    install -m 755 "$here/with-browser" "$here/verify-gates" "$here/merge-default" "$CHECKS/"
    install -m 644 "$here"/*.mjs "$CHECKS/"
    # The stack profile's scripts, at the same path below $CHECKS.
    stack
    install -d -m 700 "$CHECKS/profiles/$profile"
    find "$here/profiles/$profile" -maxdepth 1 -type f -exec install -m 755 {} "$CHECKS/profiles/$profile/" \;
    for f in "$@"; do install -m 644 "$here/$f" "$CHECKS/"; done
    # The default branch's knowledge files and map, for the knowledge record after the agent (D2 rule 4: it reads
    # this copy, never the workspace). A project with no knowledge directory gets an empty list.
    python3 -I "$here/knowledge_record.py" snapshot "$here/../.." "$CHECKS/knowledge" > /dev/null \
      || echo "::warning::the knowledge record's snapshot failed; the run's knowledge won't be recorded"
    ;;

  services)
    # The profile's throwaway test services, their settings into the project's env file (gitignored;
    # the env scrub strips credential-named variables from sandboxed Bash, so they go in a file), or
    # into the file named.
    stack
    out=${1:-$GITHUB_WORKSPACE/$env_file}
    "$here/profiles/$profile/test-services.sh" "$GITHUB_WORKSPACE/.factory/db" "$database" "$python_dir" > "$out"
    ;;

  mcp)
    # Every stage needs Context7, and without a key it shares a keyless monthly quota that runs out (CD, 2026-12-18:
    # the key is required). The message goes to stderr: most callers read the config's path from stdout.
    if [ -z "${CONTEXT7_API_KEY:-}" ]; then
      echo "::error::the repository secret CONTEXT7_API_KEY isn't set: every factory stage needs Context7, and without a key it shares a monthly quota that runs out. Create a key at https://context7.com/dashboard and set it (ops/sdlc/process/factory.md, Enablement step 7)" >&2
      exit 1
    fi
    cfg="$RUNNER_TEMP/factory-mcp.json"
    jq -n '{mcpServers:{context7:{type:"http",url:"https://mcp.context7.com/mcp",headers:{CONTEXT7_API_KEY:"${CONTEXT7_API_KEY}"}}}}' > "$cfg"
    echo "FACTORY_MCP_CONFIG=$cfg" >> "$GITHUB_ENV"
    echo "$cfg"
    ;;

  workspace)
    stack
    # The agent step's time limit, and the longest one of its Bash calls may run (Claude Code's own ceiling, 10 minutes,
    # unless factory.json's limits.command_minutes, rendered into the job's FACTORY_COMMAND_MINUTES, raises it).
    minutes=${1:-}
    [[ -z $minutes || $minutes =~ ^[1-9][0-9]{0,3}$ ]] || { echo "::error::workspace: <minutes> isn't a whole number"; exit 2; }
    command_minutes=${FACTORY_COMMAND_MINUTES:-}
    [[ -z $command_minutes || $command_minutes =~ ^[1-9][0-9]{0,3}$ ]] \
      || { echo "::error::factory.json's limits.command_minutes isn't a whole number of minutes"; exit 1; }
    ceiling=$(( ${command_minutes:-10} * 60000 ))
    # Sandboxed Bash reaches the test services (started outside the sandbox) only through this wrapper,
    # and runs the project's checks with verify (the factory's skills name it, not the commands).
    install -D -m 755 "$here/profiles/$profile/with-test-services" /opt/factory/with-test-services
    install -D -m 755 "$here/profiles/$profile/verify" /opt/factory/verify
    # The project's own CI checks, which every profile's verify runs as its gates area (stack.gates).
    install -D -m 755 "$here/verify-gates" /opt/factory/verify-gates
    install -D -m 755 "$here/merge-default" /opt/factory/merge-default
    # Every stage has the wrapper; without browser.conf (agent_job.sh browser) it reports the browser host
    # unavailable, so a run without the route says `blocked` rather than guessing.
    install -D -m 755 "$here/with-browser" /opt/factory/with-browser
    # The filmed pass's overlay and pacing (D6 rule 7), which the evidence helper (evidence_helper.mjs) loads in with-browser --film.
    install -D -m 644 "$here/evidence_film.mjs" /opt/factory/evidence_film.mjs
    printf 'python=%s\nnode=%s\ndatabase=%s\n' "$python_dir" "$node_dir" "$database" > /opt/factory/verify.conf
    if [ -n "$test_settings" ]; then printf 'test_settings=%s\n' "$test_settings" >> /opt/factory/verify.conf; fi
    if [ -n "$suite_minutes" ]; then printf 'suite_minutes=%s\n' "$suite_minutes" >> /opt/factory/verify.conf; fi
    # When the agent step is stopped at the latest (recorded now, so the real stop comes later), and the longest one Bash
    # call may run: a profile's verify keeps a long check inside both, and reads them here, never from the agent's
    # environment. No deadline= when the step's limit wasn't given (reproduce, plan, revise-doc, and smoke's jobs but
    # implement-tools, which gives its agent probe's): a verify then doesn't guess one.
    if [ -n "$minutes" ]; then printf 'deadline=%s\n' "$(( $(date +%s) + minutes * 60 ))" >> /opt/factory/verify.conf; fi
    printf 'ceiling=%s\n' "$ceiling" >> /opt/factory/verify.conf
    if [ -n "$gate_lines" ]; then printf '%s\n' "$gate_lines" >> /opt/factory/verify.conf; fi
    # A profile's optional `record` file: run as `python3 -I record record <node dir>` (installed at /opt/factory), its
    # stdout is appended to verify.conf, before install.sh runs any of the project's code. It is written to here only,
    # before the agent.
    if [ -f "$here/profiles/$profile/record" ]; then
      install -D -m 755 "$here/profiles/$profile/record" /opt/factory/record
      /usr/local/bin/python3 -I /opt/factory/record record "$node_dir" >> /opt/factory/verify.conf \
        || { echo "::error::profiles/$profile/record couldn't record the workspace"; exit 1; }
    fi
    chmod 644 /opt/factory/verify.conf
    "$here/profiles/$profile/install.sh" "$python_dir" "$node_dir"
    # Paths this project's code reads, moved into the workspace: the sandbox's root is read-only (the
    # model directory, /app/ml_models by default).
    jq -r '.stack.env // {} | to_entries[] | "\(.key)=\(env.GITHUB_WORKSPACE)/\(.value)"' "$here/factory.json" >> "$GITHUB_ENV"
    # The agent commits locally as the factory; the publish job pushes the commits unchanged.
    app
    git config user.name "$app_login"
    git config user.email "$app_id+$app_login@users.noreply.github.com"
    excludes "$profile"
    # The agent step's Bash ceiling, written last so nothing install.sh ran can replace it.
    if [ -n "$command_minutes" ]; then echo "BASH_MAX_TIMEOUT_MS=$ceiling" >> "$GITHUB_ENV"; fi
    ;;

  excludes)
    [[ ${1:-} =~ ^[a-z0-9-]+$ ]] && [ -d "$here/profiles/$1" ] || { echo "::error::excludes: no profile ${1:-}"; exit 2; }
    excludes "$1"
    ;;

  browser)
    stage=$1 settings=$2
    /usr/local/bin/python3 -I "$here/browser.py" "$here/factory.json" "$stage" "$GITHUB_WORKSPACE" "$settings" \
      /opt/factory/browser.conf
    ;;

  knowledge-map)
    # Run after any switch to an older tree: a file the checkout doesn't have is left out.
    python3 -I "$here/knowledge_record.py" shortcut "$CHECKS/knowledge" "$GITHUB_WORKSPACE" \
      "$GITHUB_WORKSPACE/.factory/knowledge.json"
    ;;

  issue-context)
    base=$1 id=${2:-}
    # The agent gets the issue as a file, so it needs no GitHub access of its own.
    gh issue view "$ISSUE_NUMBER" -R "$GITHUB_REPOSITORY" \
      --json number,title,body,author,labels,state,url > "$RUNNER_TEMP/issue.json"
    issue_comments "$RUNNER_TEMP/asked.json" > "$RUNNER_TEMP/issue-comments.json"
    install -d "$GITHUB_WORKSPACE/.factory"
    # questions: the question the factory is waiting on, with its options' codes (null when none, or from before
    # questions carried options); answers: CD's picks of them since (questions.py context).
    jq --arg base "$base" --arg id "$id" --slurpfile comments "$RUNNER_TEMP/issue-comments.json" \
       --slurpfile asked "$RUNNER_TEMP/asked.json" \
       '{repo: env.GITHUB_REPOSITORY, base: $base}
        + (if $id == "" then {} else {deliverable: $id} end)
        + {issue: {number, title, body, author: .author.login, labels: [.labels[].name], state, url},
           comments: $comments[0], questions: $asked[0].questions, answers: $asked[0].answers}
        + ($asked[0] | with_entries(select(.key == "claimed" or .key == "accepted_unread" or .key == "earlier" or .key == "earlier_unread")))' \
      "$RUNNER_TEMP/issue.json" > "$GITHUB_WORKSPACE/.factory/issue-context.json"
    ;;

  issue-comments)
    issue_comments "${1:-}"
    ;;

  open-work)
    # The open PRs and the factory's issues, read with the job's read-only token before the agent starts, and given to
    # it as data. A failed read fails the step, as the issue context's does: whether another PR claims the issue
    # isn't known.
    install -d "$GITHUB_WORKSPACE/.factory"
    out="$GITHUB_WORKSPACE/.factory/open-work.json"
    python3 -I "$here/open_work.py" snapshot "$out" --issue "$ISSUE_NUMBER"
    if [ "${1:-}" = claim ]; then
      # Not a second effort (Q2): the issue's own factory PRs don't count, and only a closing reference is a claim.
      code=0
      pr=$(python3 -I "$here/open_work.py" claim "$out") || code=$?
      case $code in
        0)
          [[ $pr =~ ^[0-9]+$ ]] || { echo "::error::open_work.py claim printed no PR number"; exit 1; }
          echo "claimed_by=$pr" >> "$GITHUB_OUTPUT"
          echo "::error::PR #$pr says it fixes #$ISSUE_NUMBER, so the factory didn't start a second effort"
          echo "Not started: PR #$pr says it fixes #$ISSUE_NUMBER." >> "$GITHUB_STEP_SUMMARY"
          exit 1 ;;
        1) ;;
        *) exit 1 ;;
      esac
    fi
    ;;

  schema)
    name=$1
    [[ $name =~ ^[a-z][a-z-]*$ ]] || { echo "::error::bad schema name $name"; exit 1; }
    # claude_args wraps the schema in single quotes, so an apostrophe is written as JSON's \u0027: the same schema
    # to any JSON reader, and no quote for the action's shell-quote parser to end on. An apostrophe can only be
    # inside a JSON string, so every one is replaced.
    var=FACTORY_$(tr 'a-z-' 'A-Z_' <<< "$name")_SCHEMA
    compact=$(jq -c . "$here/$name.schema.json") || { echo "::error::$name.schema.json isn't JSON"; exit 1; }
    echo "$var=$(sed "s/'/\\\\u0027/g" <<< "$compact")" >> "$GITHUB_ENV"
    ;;

  advisor)
    # --advisor needs a model; for none it is passed but the tool is switched off.
    case "$1" in
      none) { echo "FACTORY_ADVISOR=opus"; echo "CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1"; } >> "$GITHUB_ENV" ;;
      opus|fable) echo "FACTORY_ADVISOR=$1" >> "$GITHUB_ENV" ;;
      *) echo "::error::unknown advisor $1" >&2; exit 1 ;;
    esac
    ;;

  resolve-context)
    merged=$1 conflicts=$2
    [[ $merged =~ ^[0-9a-f]{40}$ ]] || { echo "::error::resolve-context: <merged> isn't a commit"; exit 1; }
    mb=$(git merge-base "$BASE" "$merged")
    install -d "$GITHUB_WORKSPACE/.factory"
    # One JSON object per file, from NUL-separated paths, each read whole (a name may hold a newline) and passed to git
    # literally; the paths go through jq as strings, never through a shell word.
    while IFS= read -r -d '' path; do
      [ -n "$path" ] || continue
      git -c core.hooksPath=/dev/null --literal-pathspecs log --no-merges -n 10 --format='%h%x09%s' "$mb..$merged" -- "$path" \
        | jq -R -s --arg path "$path" '{path: $path, default_branch_commits: [split("\n")[] | select(. != "")
                                         | split("\t") | {commit: .[0], subject: (.[1:] | join("\t"))}]}'
    done < "$conflicts" > "$RUNNER_TEMP/conflicted.ndjson"
    # The PR's description: what this PR set out to do, the resolution's guide to its side (data, as every PR text).
    gh api "repos/$GITHUB_REPOSITORY/pulls/$PR" --jq .body > "$RUNNER_TEMP/body.md"
    jq -s --arg pr "$PR" --arg issue "$ISSUE_NUMBER" --arg branch "$BRANCH" --arg head "$BASE" \
          --arg merged "$merged" --arg mb "$mb" --arg default "${DEFAULT_BRANCH:-}" --rawfile body "$RUNNER_TEMP/body.md" \
      '{mode: "resolve", pr: ($pr | tonumber), issue: ($issue | tonumber), branch: $branch, default_branch: $default,
        head: $head, merged: $merged, merge_base: $mb, body: $body, conflicted: .}' "$RUNNER_TEMP/conflicted.ndjson" \
      > "$GITHUB_WORKSPACE/.factory/resolve-context.json"
    n=$(jq '.conflicted | length' "$GITHUB_WORKSPACE/.factory/resolve-context.json")
    echo "Conflicted files to resolve: $n" >> "$GITHUB_STEP_SUMMARY"
    [ "$n" -gt 0 ] || { echo "::error::resolve-context: no conflicted file"; exit 1; }
    ;;

  revise-context)
    merge_base=$1 stage=${2:-} document=${3:-} deliverable=${4:-}
    app
    # What this revision answers, by reply ID (R4): the gate's list (REQUESTS, kind:id words, and CLAIM when the reply
    # handler started it), read again here with their bodies through reply_state.py, the one reader: people.py's CD
    # (never author_association, which the workflow token reads as CONTRIBUTOR for a private organization member),
    # no other bot's than CD's sessions', oldest first. A failed permission check fails the step rather than drop CD's
    # words. A reply posted since the gate read them isn't here: it stays pending, and the reply handler acts on it
    # after this run.
    [ -n "${REQUESTS:-}" ] || { echo "::error::the gate gave this revision no requests"; exit 1; }
    python3 -I "$here/reply_state.py" requests "$PR" ${CLAIM:+--claim "$CLAIM"} --only "$REQUESTS" \
      > "$RUNNER_TEMP/request-read.json"
    jq '[.requests[] | {kind, id, state, author, created_at, body, path, line, kept} | with_entries(select(.value != null))]' \
      "$RUNNER_TEMP/request-read.json" > "$RUNNER_TEMP/requests.json"
    # The revisions that kept any of them (out of time, or stopped in their resolution): where each started and what it
    # said of each request, which this revision reviews and never does twice.
    jq '[.kept_from[]? | {base, answer} | with_entries(select(.value != null))]' "$RUNNER_TEMP/request-read.json" \
      > "$RUNNER_TEMP/kept-from.json"
    n=$(jq length "$RUNNER_TEMP/requests.json")
    echo "Requests this revision answers: $n" >> "$GITHUB_STEP_SUMMARY"
    [ "$n" -gt 0 ] || { echo "::error::none of the gate's requests can be read (deleted since?)"; exit 1; }
    install -d "$GITHUB_WORKSPACE/.factory"
    # The PR's description, without its machine-readable copy of the brief (implement_guard.py's factory-brief, for
    # the app), which says again what the prose does.
    gh api "repos/$GITHUB_REPOSITORY/pulls/$PR" \
      --jq '(.body // "") | split("\n") | map(select(test("^<!-- factory-brief: .* -->\r?$") | not)) | join("\n")' \
      > "$RUNNER_TEMP/body.md"
    jq -n --arg pr "$PR" --arg issue "$ISSUE_NUMBER" --arg branch "$BRANCH" --arg base "$BASE" \
          --arg merge_base "$merge_base" --arg revision "$REVISION" --arg limit "$REVISION_LIMIT" \
          --arg stage "$stage" --arg document "$document" --arg deliverable "$deliverable" --arg plan "${PLAN:-}" \
          --arg gate "${NEXT_GATE:-}" --rawfile body "$RUNNER_TEMP/body.md" --slurpfile requests "$RUNNER_TEMP/requests.json" \
          --slurpfile kept "$RUNNER_TEMP/kept-from.json" \
      '{pr: ($pr | tonumber), issue: ($issue | tonumber)}
       + (if $plan == "" then {} else {plan: $plan} end) + (if $gate == "" then {} else {gate: $gate} end)
       + (if $stage == "" then {} else {stage: $stage, document: $document, deliverable: $deliverable} end)
       + {branch: $branch, base: $base, merge_base: $merge_base,
          revision: ($revision | tonumber), limit: ($limit | tonumber), body: $body, requests: $requests[0]}
       + (if ($kept[0] | length) == 0 then {} else {kept_from: $kept[0]} end)' \
      > "$GITHUB_WORKSPACE/.factory/revise-context.json"
    ;;

  ci-context)
    # A CI fix (factory-revise.yml with ci_run; process/factory.md D1, a finished code PR handed over ready): what CI
    # failed, from factory-ci's report (CI_REPORT, the gate's, base64 JSON), with the PR's facts. No request: it
    # answers none of CD's, and counts toward no revision limit.
    merge_base=$1
    [ -n "${CI_REPORT:-}" ] || { echo "::error::the gate gave this CI fix no report"; exit 1; }
    printf '%s' "$CI_REPORT" | base64 -d > "$RUNNER_TEMP/ci-report.json"
    jq -e '(.failures | type) == "array" and (.head | type) == "string"' "$RUNNER_TEMP/ci-report.json" > /dev/null \
      || { echo "::error::the CI report isn't one factory-ci wrote"; exit 1; }
    install -d "$GITHUB_WORKSPACE/.factory"
    # The PR's description, without its machine-readable copy of the brief, as revise-context gives it.
    gh api "repos/$GITHUB_REPOSITORY/pulls/$PR" \
      --jq '(.body // "") | split("\n") | map(select(test("^<!-- factory-brief: .* -->\r?$") | not)) | join("\n")' \
      > "$RUNNER_TEMP/body.md"
    jq -n --arg pr "$PR" --arg issue "$ISSUE_NUMBER" --arg branch "$BRANCH" --arg base "$BASE" \
          --arg merge_base "$merge_base" --arg plan "${PLAN:-}" --arg gate "${NEXT_GATE:-}" \
          --rawfile body "$RUNNER_TEMP/body.md" --slurpfile ci "$RUNNER_TEMP/ci-report.json" \
      '{pr: ($pr | tonumber), issue: ($issue | tonumber)}
       + (if $plan == "" then {} else {plan: $plan} end) + (if $gate == "" then {} else {gate: $gate} end)
       + {branch: $branch, base: $base, merge_base: $merge_base, body: $body, requests: [],
          ci: {head: $ci[0].head, checks: $ci[0].states, failures: $ci[0].failures}}' \
      > "$GITHUB_WORKSPACE/.factory/ci-context.json"
    echo "CI fix: $(jq '.ci.failures | length' "$GITHUB_WORKSPACE/.factory/ci-context.json") failed jobs" >> "$GITHUB_STEP_SUMMARY"
    ;;

  quiesce)
    # Killed sandboxes become zombies (the container's init never reaps them); only live ones count.
    pkill -9 -x bwrap || true
    sleep 1
    if ps -eo stat=,comm= | awk '$2 == "bwrap" && $1 !~ /^Z/ { found = 1 } END { exit !found }'; then
      echo "::error::sandbox processes survived the agent step"; exit 1
    fi
    # Before any git: the sandbox's placeholders in .git removed, and .git a plain directory.
    "$here/git_guard.sh"
    ;;

  bundle)
    base=$1 bundle=$2 status=$3
    shift 3
    # Hooks and fsmonitor off, and never into a nested repository (git_guard.sh ran first). The status check reads the
    # frozen copy of the job's excludes, whatever .git/info/exclude now holds.
    g() { git -c core.hooksPath=/dev/null -c core.fsmonitor=false -c diff.ignoreSubmodules=all "$@"; }
    gx() { g -c core.excludesFile="$CHECKS/excludes" "$@"; }
    # A resolve (MERGED, the default branch's commit the job merged in): its commits are the merge and what follows,
    # never the default branch's own, which the publish job's checkout has already.
    since=("$base..HEAD")
    if [ -n "${MERGED:-}" ]; then
      [[ $MERGED =~ ^[0-9a-f]{40}$ ]] || { echo "::error::MERGED isn't a commit"; exit 1; }
      since=(HEAD "^$base" "^$MERGED")
    fi
    n=$(g rev-list --count "${since[@]}")
    echo "Commits since the base: $n" >> "$GITHUB_STEP_SUMMARY"
    publishes=no empty=no
    for s in "$@"; do
      if [ "$s" = "$status" ]; then publishes=yes
      # A revision that answers CD's question and changes nothing (revise's 'done?'): no commit, no bundle.
      elif [ "$s" = "$status?" ]; then publishes=yes empty=yes; fi
    done
    [ "$publishes" = yes ] || exit 0
    # The sandbox's mount points at the root (ROOT_MOUNTS): one a killed sandbox left (quiesce kills one that outlived
    # the agent) is an empty, untracked placeholder, so remove it. One that isn't empty counts as a leftover below,
    # named here when only the job's excludes hide it, and not when the project ignores it.
    left=()
    for p in $ROOT_MOUNTS; do
      if g ls-files --error-unmatch -- "$p" > /dev/null 2>&1; then continue
      elif [ ! -L "$p" ] && [ -f "$p" ] && [ ! -s "$p" ]; then rm -f -- "$p"; echo "removed the sandbox's empty placeholder $p"
      elif [ ! -L "$p" ] && [ -d "$p" ] && [ -z "$(ls -A -- "$p")" ]; then
        rmdir -- "$p"; echo "removed the sandbox's empty placeholder $p/"
      elif [ -e "$p" ] || [ -L "$p" ]; then
        case $(gx check-ignore -v -- "$p" 2> /dev/null || true) in .git/info/exclude:*|"$CHECKS/excludes":*) left+=("$p") ;; esac
      fi
    done
    # What the agent left uncommitted (leftovers.py). An untracked file never stops a result that publishes (CD,
    # 2026-12-21): it was never committed, so publishing loses nothing, and the agent's Write tool can make one its
    # sandboxed Bash can't remove. It's named in the post (LEFTOVERS, the writer's) and kept in the run's leftovers
    # artifact. A change to a tracked file still fails the result, below: the work isn't all in its commits.
    leftovers=$(/usr/local/bin/python3 -I "$here/leftovers.py" "$CHECKS/excludes" "$RUNNER_TEMP/leftovers" ${left[@]+"${left[@]}"}) \
      || { echo "::error::what the agent left uncommitted couldn't be read"; exit 1; }
    untracked=$(jq '.untracked | length' <<< "$leftovers")
    # A question stop's uncommitted changes to tracked files go in the post too: nothing publishes or keeps them.
    edits='[]'
    if [ "$status" = needs-input ]; then edits=$(jq -c '.tracked[:50]' <<< "$leftovers"); fi
    if [ "$untracked" -gt 0 ] || [ "$edits" != '[]' ]; then
      echo "leftovers=$(jq -c --argjson edits "$edits" '{n: (.untracked | length), paths: .untracked[:50], kept} + (if $edits == [] then {} else {edits: $edits} end)' <<< "$leftovers")" >> "$GITHUB_OUTPUT"
    fi
    if [ "$untracked" -gt 0 ]; then
      echo "::warning::the agent left $untracked untracked file(s) it never committed; they're not published, and the run's leftovers artifact keeps $(jq .kept <<< "$leftovers") of them:"
      jq -r '.untracked[:20][] | "  \(.)"' <<< "$leftovers"
    fi
    if [ "$n" -gt 0 ]; then
      install -d -m 700 "$(dirname "$bundle")"
      g bundle create -q "$bundle" "${since[@]}"
      # The bundle is uploaded either way, so the commits survive for CD; publish won't run.
      echo "bundle=yes" >> "$GITHUB_OUTPUT"
    elif [ "$empty" = no ]; then
      echo "::error::status $status but the agent made no commit"; exit 1
    fi
    tracked=$(jq -r '.tracked[] | "  \(.)"' <<< "$leftovers")
    if [ -n "$tracked" ] && [ "$status" = needs-input ]; then
      # A question stop publishes its commits so CD's answer can carry them on: an uncommitted change never costs the
      # question, and goes unpublished, named here.
      echo "::warning::the agent asked with changes to tracked files uncommitted; they're not published:"; printf '%s\n' "$tracked" | head -20 || true
    elif [ -n "$tracked" ]; then
      echo "incomplete=yes" >> "$GITHUB_OUTPUT"
      echo "::error::status $status but the agent left changes to tracked files uncommitted:"; printf '%s\n' "$tracked" | head -20 || true
      exit 1
    fi
    ;;

  knowledge)
    # The runtime's own account of the run, outside the workspace: the execution file, or the session files (a fresh
    # session under HOME's projects directory; a resumed one beside the file it resumed from, in $CHECKS).
    # With the stage's knowledge service, when services.py's expected list names one (none without the list).
    MCP_EXPECTED="$CHECKS/mcp-expected.json" \
      /usr/local/bin/python3 -I "$here/knowledge_record.py" record "$CHECKS/knowledge" "$RUNNER_TEMP/agent-start" \
      "$GITHUB_WORKSPACE" /github/home/.claude/projects "$CHECKS" > "$RUNNER_TEMP/knowledge.json"
    echo "record=$(cat "$RUNNER_TEMP/knowledge.json")" >> "$GITHUB_OUTPUT"
    summary='"Knowledge record (\(.source)): \(.agents | map(.runs) | add // 0) subagent runs of \(.agents | length) types"'
    summary+=' + (if .service then "; \(.service.name): \([.orchestrator, .unidentified, .agents[]]'
    summary+=' | map(.calls // {} | [.[]] | add // 0) | add) calls" else "" end)'
    jq -r "$summary" "$RUNNER_TEMP/knowledge.json" >> "$GITHUB_STEP_SUMMARY" || true
    ;;

  lost)
    who=$1
    # The time limit, the turn limit or a crash leaves no execution file: the session files are all there is.
    out=$("$here/session_log.sh" "$RUNNER_TEMP/agent-start" "$RUNNER_TEMP/session-log" "$AGENT_MINUTES" "${EXEC:-}")
    printf '%s\n' "$out" >> "$GITHUB_OUTPUT"
    why=$(sed -n 's/^why=//p' <<< "$out")
    echo "::error::The $who agent $why."
    echo "The $who agent $why. Session log kept: $(sed -n 's/^saved=//p' <<< "$out")" >> "$GITHUB_STEP_SUMMARY"
    ;;

  metrics)
    install -d "$RUNNER_TEMP/metrics"
    # The knowledge record, when this job made one (agent_job.sh knowledge).
    KNOWLEDGE_RECORD=${KNOWLEDGE_RECORD:-$RUNNER_TEMP/knowledge.json} \
      /usr/local/bin/python3 -I "$here/run_metrics.py" "$1" "${ISSUE_NUMBER:-0}" "$RUNNER_TEMP/metrics/metrics.json"
    ;;

  *)
    echo "usage: agent_job.sh freeze|mcp|services|workspace|excludes|browser|issue-context|issue-comments|open-work|schema|resolve-context|advisor|revise-context|knowledge-map|quiesce|bundle|knowledge|lost|metrics ..." >&2
    exit 2
    ;;
esac
