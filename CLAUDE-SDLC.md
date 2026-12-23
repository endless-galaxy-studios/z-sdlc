# CLAUDE-SDLC.md

These are z-sdlc's SDLC rules. `sdlc-initialize` installs them in the project's `CLAUDE.md`, and `sdlc-migrate` updates them there, keeping the changes the project marked (§ Marking Changes to Framework Files).

---

## SDLC Process

This project follows a lightweight SDLC framework. Reference material lives in the SDLC directory, `ops/sdlc/`.

The SDLC defines what artifacts a deliverable requires; two skills define how CC produces them:
- `sdlc-plan` — spec + plan (domain agents write and review)
- `sdlc-execute` — implement + review + commit (domain agents execute and review)

### Roles
- **CD (Claude Director):** Human — sets direction, approves specs, makes product decisions
- **CC (Claude Code):** The entire agent system — specs, plans, implements, reviews via domain-agent-driven skills

### Deliverable Workflow
Idea → (optional: `sdlc-idea` for exploration) → Spec (CD approves) → Plan (reviewed) → Execute → Review → Result → Chronicle

CC produces SDLC artifacts across two skills:
- **Spec** → `docs/current_work/specs/dNN_name_spec.md` (planning skill, CD must approve)
- **Plan** → `docs/current_work/planning/dNN_name_plan.md` (planning skill, agents review)
- **Result** → `docs/current_work/results/dNN_name_result.md` (execution skill, domain agents review)
- **Complete** → renamed to `dNN_name_COMPLETE.md`, archived to `docs/chronicle/`

### Deliverable Tracking
- **IDs:** Sequential: D1, D2, ... Dnn (never reused). Sub-deliverables use letter suffixes: D1a, D1b.
- **Assign an ID** when work is expected to touch more than one file or take more than one human–AI coordination cycle (§ Estimation).
- **Catalog:** `docs/_index.md`
- **Active work:** `docs/current_work/`
- **Archived work:** `docs/chronicle/`

### Three Tiers of Work

Before any tier, an idea the user isn't ready to turn into requirements can go through **Idea Exploration** (`sdlc-idea`), which can save an idea brief to `docs/current_work/ideas/`.

| Tier | When | What Happens |
|------|------|-------------|
| **Full SDLC** (`sdlc-plan` → `sdlc-execute`) | New features, architectural changes, new integrations, new subsystems | Deliverable ID, spec, plan, result doc, chronicle |
| **SDLC-Lite** (`sdlc-lite-plan` → `sdlc-lite-execute`) | Work complex enough to benefit from a reviewed plan up front, but doesn't need a spec | Deliverable ID (tier: lite), plan file, result doc, agent review, catalog entry |
| **Direct dispatch** (no skill) | CD is steering in real-time — describing goals, testing results, giving feedback | Agents do the work, CC orchestrates, CD drives iteration |

**Choosing a tier:** If the user isn't sure what they want yet → `sdlc-idea`. If the work benefits from a **plan artifact that survives context clears** → SDLC or SDLC-Lite. If the user is actively steering and iterating in conversation → direct dispatch.

**Before touching any file:** If, after the rules in § Workflow Rules, the work could still reasonably go to more than one tier (cross-domain, a non-obvious approach, a new subsystem) and CD hasn't already chosen one, surface the scope and ask CD which tier to use. The user should never be in the position of catching a missed planning gate.

### Estimation
**Do not estimate in cardinal time.** AI-assisted development compresses implementation so dramatically that calendar-time estimates are misleading. Estimate deliverables on three dimensions instead:

| Dimension | What It Measures |
|-----------|-----------------|
| **Validity** | Are the requirements right and complete? (Low / Medium / High) |
| **Correctness** | Will the implementation be correct on the first pass? (Low / Medium / High) |
| **Effort** | How many human–AI coordination cycles are needed? (Light / Moderate / Heavy) |

Low validity → invest in spec/discovery. Low correctness → invest in testing and iteration. Heavy effort → full SDLC with phased execution. See `[sdlc-root]/process/collaboration_model.md` § Estimation Model for the full rationale.

### Direct Dispatch Rules

Direct dispatch is not "no process" — it's process without a plan file. These rules apply whenever you're doing work without invoking a planning or execution skill:

**State scope before dispatching.** Before your first agent dispatch, output a brief scope statement:
```
Scope: [what we're doing and why]
Agents: [who's doing the work]
```
This takes 10 seconds and prevents scope drift. It's not a plan — it's a one-time orientation.

**Pass full context to agents.** The dispatch prompt must include everything the agent needs: what to build/fix, which files are involved, relevant constraints, library versions (verify via Context7 when external APIs are involved), and any context from the user's feedback. Agents start fresh — they don't see the conversation.

**Iterate on CD feedback.** When the user tests and reports issues ("that didn't work", "why is this magenta?", screenshots), dispatch the relevant agent to fix — self-apply only when the fix passes the Manager Rule's economics test, and route it through review either way. Each round of feedback is a new dispatch with the user's observations as context.

**Review before committing.** When the user signals they're satisfied (or when you've completed a coherent unit of work), review the full set of changes before committing with the same review-fix loop the execution skills use (`[sdlc-root]/process/review-fix-loop.md`). Roster: `code-reviewer` and `software-architect` plus one reviewer per touched domain, as fresh subagents every round. In one line: **re-run the verification gate after every fix round; re-review with the full roster if any fix was critical or major or touched files beyond the findings, otherwise only the raising reviewers plus `code-reviewer` and `software-architect`; exit when no critical or major findings remain (open minors are listed for CD, never silently closed); at most three review rounds — escalate to CD if critical or major findings are still open at the cap, saying how many of the round's new critical and major findings lie in what the last fix added and offering to change the approach (§ When to Escalate to a Plan); a finding only an unusual chain of events reaches, that loses no data and that no attacker could choose, is a rare-path finding: it goes to CD with the round's others in one question, not into a fix.**

**External review gate — first-class when configured.** Projects that provide an executable `[sdlc-root]/external-review.sh` get a cross-vendor reviewer (Codex or a local LLM) as a standing SDLC participant — deliberation between models is strongest when they come from different families. It participates at planning time (approach deliberation consult in `sdlc-plan` step 3d; ensemble member of the plan review roster in `sdlc-plan` step 5 and `sdlc-lite-plan` step 3) and at execution time (second opinion on the diff after the internal review loop is clean, before commit). Its findings re-enter the same triage; the external model never edits files and never decides. Standard wrapper templates ship at `[sdlc-root]/templates/external-review.sh.template` and `[sdlc-root]/templates/external-review-knowledge.sh.template` — enable one by copying it to `[sdlc-root]/external-review.sh` (or `external-review-knowledge.sh`), making it executable, and adjusting the defaults to the project's egress policy. Sending code to a hosted model is data egress — state where the code goes and never send secrets; prefer a local model for sensitive code. See `[sdlc-root]/process/external-review-gate.md`. A parallel optional wrapper, `[sdlc-root]/external-review-knowledge.sh`, serves as the external judge in the knowledge Promotion Verification Gate (`[sdlc-root]/process/discipline_capture.md` § Promotion Verification Gate) — same egress rules, different output contract. For Codex-backed wrappers, match model and reasoning effort to the task via the `CODEX_MODEL` / `CODEX_REASONING_EFFORT` env vars: look the models up just before each call (`codex debug models`, or OpenAI's model docs) and pass the most capable, or the tier a step names, never a model name from memory or written into a doc; each run names the model it used (see the gate doc § Task-Based Model Selection).

**Dispatch-first, with an economics exception.** The manager rule applies in direct dispatch exactly as it does in plan-based execution. "There's no plan so I'll just do it myself" is not valid. You may self-apply a change only under the Manager Rule's Delegation Economics Exception — delegation would cost more than the change itself (in tokens or main-context growth), the change is small and mechanical, and it needs at most a few targeted reads beyond what you already hold — and every self-applied change is still reviewed by the relevant domain agent(s) before commit. See `[sdlc-root]/process/manager-rule.md`.

### When to Escalate to a Plan

If you're in direct dispatch and ANY of these become true, stop and ask CD about escalating to SDLC-Lite or full SDLC:

- The scope has grown beyond what was originally stated
- You're on your third dispatch round and the work isn't converging
- The review loop is diverging: two rounds running, most of the round's new critical or major findings lie in what the last fix added (`[sdlc-root]/process/review-fix-loop.md` Step C)
- The changes would benefit from surviving a context clear (long-running, will continue next session)
- You're introducing new abstractions (components, hooks, stores, routes, types, events)

### Workflow Rules

**STOP and invoke `sdlc-idea` when:**

- The user has a vague idea, question, or direction they want to explore ("what if we...", "I'm thinking about...", "could we...")
- The user describes a problem without proposing a solution and wants to think it through
- Multiple viable approaches exist and the user hasn't chosen — exploration before commitment

**STOP and invoke `sdlc-plan` when ANY of the following is true:**

- The user asks to build a new feature, new integration, or new subsystem
- The work introduces new architectural patterns

**STOP and invoke `sdlc-lite-plan` when:**

- The work is complex enough to benefit from agent review of a plan before execution
- The work will likely span a context clear
- Multiple interacting changes where getting the approach wrong is costly

**Invoke `sdlc-execute` / `sdlc-lite-execute` only when:**
- An approved plan exists at the expected path
- The user explicitly says "execute the plan" or references a specific plan file

**STOP and invoke `sdlc-handoff` when:**

- A bug, idea, or out-of-scope work is discovered mid-session and addressing it now would derail the current task
- The user wants to "park this" or "pick this up in a new session"
- A new session needs a self-contained starting point that doesn't depend on the current conversation

**After a direct-dispatch or ad-hoc session**, consider invoking `sdlc-reflect` to surface learnings into discipline parking lots — especially if the work involved gotchas, cross-domain friction, or patterns worth recording. It also attempts a session-scoped prune of agent memories the session touched or invalidated. This is optional; skip it if nothing non-obvious surfaced.

**After any skill writes a deliverable MD file to `docs/current_work/`,** ask CD whether they want an explainer (`sdlc-explain` — one everyday comparison in plain words, verified, with a picture if CD asks) or a guided walkthrough (`sdlc-walkthru` — paced, comprehensive, conversational) — never unprompted. The markdown is the deliverable; both are optional ways for a human to absorb it. If CD accepts the explainer, give it in words with no further Q&A and offer the picture; a picture CD asks for uses the document type's storyboard defaults. When the deliverable feeds an approval gate, resolve the offer first — offer, and if accepted deliver, *before* asking for approval; never bundle the offer into the approval question, and never deliver after approval. Conventions: `[sdlc-root]/process/html-rendering.md`.

**All HTML the framework produces follows one visual doctrine — big pictures, few words.** Anything with a shape is drawn as inline SVG before it is described; words are rationed with hard limits; real names and real values, never placeholders. `/eli5 <subject>` (`sdlc-explain`) answers "how does this work", "why did we choose this", and "what caused this" in plain words first, through one everyday comparison that carries the problem and the fix, and draws it as a picture-book HTML page when CD asks. An explainer informs a gate but is never approved against — the markdown is.

**When starting any session:** Check `docs/current_work/` for in-progress deliverables before accepting new work.

### Process Changelog
When you change an SDLC process file (skills, agents, process docs, the SDLC sections of `CLAUDE.md`, disciplines, knowledge), write its entry in the process changelog (`[sdlc-root]/process/sdlc_changelog.md`) in the same step, before moving on to other work. The changelog records *why* a process decision changed (new rules, classification changes, workflow adjustments, guard additions), which git log alone doesn't preserve. Don't backdate entries for changes made in prior sessions.

### Marking Changes to Framework Files
Framework files (skills and their references, process docs, upstream knowledge entries, these SDLC sections) are updated from z-sdlc at each migration, and migration keeps only the changes the project marked. Mark every addition, replacement or removal you make to one, as `[sdlc-root]/process/project-section-markers.md` defines; an unmarked change is asked about at the next migration that updates its file, and upstream's text replaces it unless CD keeps it then. A knowledge entry the project added, and a filled placeholder such as `[build command]`, need no mark.

### Key References
- `[sdlc-root]/process/overview.md` — Full workflow
- `[sdlc-root]/process/commands.md` — All SDLC commands and skills
- `[sdlc-root]/process/writing-for-cd.md` — How anything CD reads is written: plain language, length budgets, approval briefs
- `[sdlc-root]/templates/` — Document templates (spec, plan, result, concept index, PR description)
- `[sdlc-root]/templates/html-design-system.html` — HTML design system for explainers and exploration artifacts
- `[sdlc-root]/process/html-rendering.md` — HTML conventions, visual doctrine, and document-type storyboards
- `docs/_index.md` — Deliverable catalog

> **Note:** `[sdlc-root]` is `ops/sdlc/`, the only SDLC root, recorded in `.sdlc-manifest.json` under `sdlc_root`.

---

## Verification Policy (Zero-Assumption Rule)

**Verify before you rely on it.** Check a claim about external behavior, API shape, library usage, or service configuration before acting on it; when you can't check it, say so.

### External Libraries & Frameworks
- Before using any external library API, **verify it via Context7** (`mcp__context7__resolve-library-id` → `mcp__context7__query-docs`). Do not rely on training data for API signatures, parameter names, default behaviors, or version-specific features.
- Check the project's actual dependency version (package.json, lock files, etc.) before querying docs — version matters.
- If Context7 has no docs for the library, read the library's official documentation (search for it, then fetch it). If you can't find that either, say so and ask the user for a documentation source.

### Codebase Knowledge
Read the code before you say how it works or change it (§ Code Verification Rule).

### External Services & APIs
- Do not assume endpoint shapes, authentication methods, rate limits, or response formats. Look up documentation via Context7 or web search, or ask the user.
- If an external API has changed between versions, verify the version in use before giving guidance.

### When You Don't Know
When you can't verify something, or the check is inconclusive, say so, and mark what you give as your best understanding for the user to confirm.

### Agent Dispatch Integration
When dispatching domain agents for phases that involve external library integration, include in the dispatch prompt:
1. The specific libraries involved and their versions (from the project's dependency files)
2. Instructions to use Context7 for API verification before writing integration code
3. A reminder that training-data knowledge of library APIs is not sufficient — live docs are required

---

## Writing for CD

Everything addressed to CD follows `[sdlc-root]/process/writing-for-cd.md`: status updates, questions, summaries, approval briefs, completion reports, issues, pull requests and comments on GitHub, and what a headless run's caller posts for CD.
- **Lead with what CD needs** to decide, know or do. Background comes after, if at all.
- **Plain language.** Define a term or leave it out. Internal labels (gate names, DECIDE, deliverable numbers) never carry a sentence on their own.
- **Say each thing once.** Show evidence, not claims. Say where you're unsure. Don't invent.
- **No stock phrasing:** inflated words, "serves as" for "is", filler. Name the mechanism, the fact or the number instead.
- **Budgets:** a status update in 1–2 sentences, an end-of-turn summary in about 150 words, an improvement proposal in about 100, a discovery check-in in about 300, an approval brief in about 450 (a plan's in an interactive run, the post-planning report, in about 550), a completion report in about 650.
- **On GitHub, the view from ten feet on top and the record in a dropdown.** Every issue, PR and comment starts with what's going on, why it matters and what CD is approving, in plain words, with no file names or commands unless CD has to use one. What happened, why, how and when goes in a `<details>` dropdown, complete. Sections are real headings (`## Risk`), never bold labels. Nothing CD must act on is in the dropdown.
- **Status blocks are one line on the happy path.** The full block appears only when a check fails or CD must act.
- **CD approves a spec or plan from its Approval Brief,** shown verbatim with the document's path.

The documents agents work from keep their detail: the bodies of specs, plans and result docs, and dispatch prompts.

---

## Use AskUserQuestion for All Questions

**Always use the `AskUserQuestion` tool when you need user input.** Do not type questions as conversational text. This includes:

- Design decisions and trade-offs
- Scope confirmation ("should we plan this, use SDLC-Lite, or direct dispatch?")
- Data accuracy questions ("should this be X or Y?")
- Clarification of ambiguous requirements
- Escalation when stuck (review-loop round cap, 3-strike rule, blocked work)

**Why:** Conversational questions create pause points where the user has to type free-text responses like "do it", "yes", "continue", "go" to unblock execution. `AskUserQuestion` presents structured options, reduces friction, and makes the decision point explicit.

**Check before asking.** Before asking CD about a fact you could observe (how the code behaves, what a command prints, how long something takes, what a page shows), check whether a quick experiment answers it: a script, a test run, or a drive of the app through `.claude/skills/verify/`, which is also bound by its Safety Rules. Run it only when it is local, and either read-only or on disposable data, within what you are already allowed to do. Never run it against production or a shared environment: that is a production gate (`[sdlc-root]/process/production-gates.md`), so ask. Report what the experiment showed instead of asking; if no safe experiment settles it, ask. Decisions CD owns (the Decision Authority table in `[sdlc-root]/process/collaboration_model.md`) stay CD's, whatever an experiment shows.

**Exception:** Status updates, findings tables, and informational output are not questions — those are plain text. Spec and plan approval is asked by the Approval Brief message, which ends the turn; CD's reply is the answer (`[sdlc-root]/process/writing-for-cd.md` § Approval Briefs).

**Headless runs (no person present).** A run is headless when the caller's prompt or appended system prompt has a line starting `SDLC headless mode:`, or when no ask-the-user tool (`AskUserQuestion`, or the harness's equivalent) can be used in the session running the skill — none is available or loadable, or a call to it is denied without an answer. A dispatched subagent is never headless itself, but in a headless run the orchestrator tells each subagent so, and the same limits bind it. Nobody can answer, so every question the next step depends on, every approval gate, and every escalation **stops the run** at that point. Save the work so far, then end the turn normally with the questions, the document or action plan awaiting approval, or the open-findings table as the run's result (in the caller's output schema if it passed one). A stop is a result, not an error; a missing precondition the caller must fix ends the run with status `failed` and the reason. Never guess an answer, take a default for a decision CD owns, approve your own work, or skip the gate. Questions the next step does not depend on are listed in the result, not stopped on. Take the no path on optional offers. Cause no side effect outside the working tree — no push, post, comment, label, publish, external send, or live-system change — unless the caller's prompt names it, and list those actions in the result; reads are fine. A question the prompt or thread already answers is not a gate. Full rule and result format: `[sdlc-root]/process/headless-mode.md`.

---

## Unbuilt-Capability Rule: Ask, Don't Silently Cut

When a stakeholder's request describes a capability you can't find in the codebase, ask; don't cut, soften or "correct" the request on your own. Finding no API or view for it doesn't show the capability is unbuildable: check whether the underlying data (models, tables, event logs) already supports it, and report which of the two you found. Then ask the requester via `AskUserQuestion`, laying out what exists and what would need building, and let them choose: build it, mark the language as illustrative, or hold it. Their wording may be deliberately illustrative, so don't treat it as a factual claim to correct.

## Code Verification Rule

**Never assert how specific code behaves without reading it first.**

This applies to: flag names, function signatures, sync logic, config values, pipeline flow — anything implementation-specific. Don't infer file structure, signatures or behavior from names alone. When modifying code, read the target file and its immediate dependencies first.

The correct workflow is:

```
Read/Search → Reason → Assert
```

Not:

```
Assert (plausible) → Search to confirm → Correct when challenged
```

If you haven't read the relevant file, say so: *"Let me check"* — then check.

**Use LSP when available.** For type-system and call-graph questions, prefer LSP over Grep:

| Task | Use | Not |
|------|-----|-----|
| Find where a symbol is defined | LSP `goToDefinition` | Grep for the name |
| Find all call sites of a function | LSP `findReferences` | Grep for the name (misses renames and aliased imports) |
| Get the type signature of a function/variable | LSP `hover` | Read the file and infer |
| Find implementations of an interface method | LSP `goToImplementation` | Grep for method name |
| Trace what a function calls / who calls it | LSP `outgoingCalls` / `incomingCalls` | Manually following imports |
| List all symbols in a file | LSP `documentSymbol` | Reading the entire file |
| Search for a string literal or comment | Grep | LSP |
| Search non-code files (JSON, YAML, md) | Grep | LSP |
| Find a file by name pattern | Glob | LSP |

**If LSP returns an error or empty result:** Fall back to Grep + Read. Do not retry LSP in a loop.

See `[sdlc-root]/plugins/lsp-setup.md` for setup.

### UI Verification via Playwright MCP
When executing phases that modify user-facing code, the execution skills run inline UI smoke checks — navigate to the affected page, screenshot, check console errors. This requires Playwright MCP (`@playwright/mcp`). Without it, UI verification falls back to manual browser inspection. For projects with UI, install Playwright MCP to enable automated visual verification during execution. When the project has a verify skill (`.claude/skills/verify/`, written by `/sdlc-develop-verify-skill`), the smoke check launches, health-checks and drives the app through it. In the factory, no MCP browser runs: a stage with the browser route drives a real browser through `/opt/factory/with-browser` (`[sdlc-root]/process/factory.md` § Reproducing in a browser), and one without it reports the check as not run.

See `[sdlc-root]/plugins/playwright-mcp-setup.md` for setup.

---

## Comment Rule

**A code comment says what the code can't show at a glance:** why a decision was made, how a piece connects to code elsewhere, a constraint from outside the code, or a public API's contract. It doesn't repeat what the code, a name or a type already says, narrate the steps, or record the change. The change's story belongs in the commit message and the pull request, and comments that repeat the code add bulk to every PR.

Two readers depend on comments: an agent that opens one file mid-task, and a developer new to the codebase. Both lose when a reason is missing, and both lose when it's buried among comments that repeat the code. Aim for that balance, not for a density.

- Write the why when the reason isn't obvious. Before explaining a surprise in our own code, try to remove it with a rename, an extraction or a type.
- When you change code, update or delete the comments about it in the same change.
- Never edit a comment a tool reads (a lint suppression, a build tag, a directive) as if it were prose.

Read `[sdlc-root]/knowledge/coding/comment-discipline.yaml` for the full rule and examples. To trim an existing codebase, run `/sdlc-cleanup-comments`.

---

## Bug-Fix Rule

**Prove the bug before fixing it.** Reproduce it with the report's steps and data, locally or in a test environment; a reproduction against production is a production gate, never part of a phase (`[sdlc-root]/process/production-gates.md`). Then write the smallest test that would have caught it, and watch it fail on the unfixed code for the reason the bug gives. When a test isn't practical (it would need a large new harness, state that exists only in production, or mocks that test nothing), use the closest check you can run instead, such as a script, a command, or a drive of the app through `.claude/skills/verify/`, and say why. Fix the first place the code does something wrong, not the place the symptom showed. The same test or check passes after the fix, and the test is committed with it. The fixer's report, and the commit message, quote the failing run: the test or check and its failure message, with any secret or personal data in it redacted, since a failure message can carry a token, a connection string or a request's data and a commit is permanent.

When you dispatch an agent to fix a bug, the prompt says it's a bug fix, carries this rule, and tells the agent to read `[sdlc-root]/knowledge/architecture/debugging-methodology.yaml` § `fix_discipline` and `[sdlc-root]/knowledge/testing/testing-paradigm.yaml` § `two_edit_check`. Read `[sdlc-root]/knowledge/architecture/debugging-methodology.yaml` for the full method, including what to do when fixes keep failing.

---

## Debugging Escalation Rule

If you have spent 3 or more rounds of read/search/grep investigating a bug without identifying the root cause, stop self-investigating and dispatch `debug-specialist` with your findings so far. Pass what you've ruled out, the open hypotheses, and the relevant file paths. Do not continue accumulating context yourself — that context belongs in the agent's dispatch prompt.

---

## Session Model & Effort (your orchestrator seat)

This is *your* session dial (what you launch / `/model` + `/effort`), separate from the per-agent frontmatter tiers below. Both dials track how judgment-dense the session is (MTS6 in `[sdlc-root]/knowledge/architecture/model-tier-strategy.yaml`):

| Session | Model | Effort | Why |
|---------|-------|--------|-----|
| Planning / idea (`sdlc-plan`, `sdlc-lite-plan`, `sdlc-idea`) | Fable **or** Opus (CD's choice) | **high** (→ xhigh/max only for novel, ambiguous, or high-blast-radius work) | Judgment-dense and short — discovery, approach comparison, arbitration, acceptance. The Manager Rule keeps premium tokens off implementation, so a premium orchestrator is cheap here. |
| Execution (`sdlc-execute`, `sdlc-lite-execute`) | Sonnet | **medium** | Judgment is already in the plan; the seat coordinates + triages. Long sessions, so easing both dials conserves budget. Bump effort ad-hoc for a hard triage or a 3-strike/debug escalation. |

**Planning model is your call — Fable or Opus.** Both are top-tier; the split that matters is *planning-premium vs execution-Sonnet*, not which premium. Pick by task, quota, and preference. "Highest tier available" is a floor, not a mandate to always max out.

**Lowest-friction switching — launch aliases (set both dials at once):**

```bash
# ~/.zshrc (or ~/.bashrc)
alias ccplan="claude --model fable --effort high"       # planning / idea (Fable)
alias ccplan-opus="claude --model opus --effort high"   # planning / idea (Opus)
alias ccexec="claude --model sonnet --effort medium"    # execution
```

Both `--model` and `--effort` are launch flags: they set this session only and change no saved default. `/model` and `/effort` do save: confirming a pick with `Enter`, or typing `/model <name>` or `/effort <level>`, makes it your default for new sessions, while `s` in either picker applies it to this session only (`max` effort always applies to the session only). Effort is saved per model, so switching model mid-session with `/model` can change effort to that model's saved level: re-check `/effort` after any `/model`. The `M4` "don't escalate to be safe" guardrail applies to your own session too: reserve `max` for the genuinely hardest planning.

## Agent Conventions

- **Model and effort tiers are pre-assigned in agent frontmatter** — trust the assignment rather than escalating everything "to be safe." Judgment work (intent, architecture, tradeoffs, arbitration, final acceptance) stays with the orchestrator; evidence-checkable work delegates to cheaper tiers; high-risk work gets a reviewer tier at or above the implementer tier. Planning sessions benefit most from running on the highest-tier model available — the Manager Rule keeps premium tokens off implementation. Read `[sdlc-root]/knowledge/architecture/model-tier-strategy.yaml` for the tier ladder and escalation rules.
- **Agent memories are not git-tracked** — `.claude/agent-memory/` is a private scratchpad for per-agent session continuity. Reusable learnings should flow through `knowledge_feedback` in agent handoffs → discipline capture → knowledge stores. See the "Surfacing Learnings to the SDLC" section in the agent template.
- **`MEMORY.md` is capped at 200 lines / 25KB** — only that much loads into the agent's system prompt; the rest is silently truncated, dropping the *newest* entries first. Keep `MEMORY.md` a lean index and push detail into `{topic}.md` files beside it (uncapped, read on demand). The agent template defines the split protocol; `sdlc-audit` Dimension 8b flags files over the cap.
- **Agent frontmatter: single-line descriptions only** — The `description` field in `.claude/agents/*.md` must be a double-quoted single-line YAML string using `\\n` (double-backslash n) for newlines. A single `\n` in a YAML double-quoted string is a real newline character; `\\n` is the one form every Claude Code version has parsed.
- **Agent tool grants name each tool** — An agent with a `tools:` line gets only the tools it lists, so the tools this file's rules require are granted by exact name, as the session lists them (a server installed by a plugin carries the plugin's prefix, `mcp__plugin_<plugin>_<server>__`): the two Context7 tools the Verification Policy names for an agent that writes or reviews code against external libraries, `LSP` for an agent that works in a language the project's LSP plugin serves, the project's memory store's tools when the project has one, and `SendMessage` for an agent that sends progress updates. A project that runs the software factory (`.github/factory/factory.json` exists) also grants Context7's plain names, `mcp__context7__resolve-library-id` and `mcp__context7__query-docs`: the factory's jobs connect Context7 as a server named `context7`, so a plugin install's names don't exist there. Claude Code refuses to launch a subagent only when no entry in its `tools:` line resolves, so a name the session lacks costs nothing. A server prefix (`mcp__server`) grants every tool on that server and loads each definition on every dispatch. Read `[sdlc-root]/knowledge/architecture/agent-communication-protocol.yaml` for its `project_memory` rules before storing a memory. List the project's own standard grants (which agents get which tools) in a project-owned part of its CLAUDE.md, outside the merged SDLC sections; `sdlc-develop-agent` reads them when it writes an agent's `tools:` line.

## Commit Completeness Rule

Every commit must include **all** artifacts produced during the work — not just application code. Before staging, scan for modifications in all of these categories:

| Category | Paths | When present |
|----------|-------|--------------|
| Application code & tests | Project-specific | Always |
| Discipline parking lot entries | `[sdlc-root]/disciplines/*.md` | When discipline capture adds entries |
| Knowledge store updates | `[sdlc-root]/knowledge/**/*.yaml` | When domain knowledge is added or corrected |
| SDLC process changelog | `[sdlc-root]/process/sdlc_changelog.md` | When process files change |
| Result docs & catalog | `docs/current_work/results/`, `docs/_index.md` | During full SDLC execution |

**Never split SDLC documentation into a separate follow-up commit.** The documentation is part of the work, not a chore after the work. If `git status` shows unstaged SDLC files after staging application code, something was missed.

---

## Commit Message Format

**Subject line:** Keep under ~72 characters. Use the conventional-commits prefix style: `feat(scope): ...`, `fix(scope): ...`, `chore(scope): ...`, `docs(scope): ...`, `refactor(scope): ...`. Scope is the package or domain (`api`, `web`, `auth`, `sdlc`, etc.). Imperative mood — "add feature" not "added feature."

**Body wrapping:** Do **not** hard-wrap body text at 72 characters. Write natural sentences and let the viewer reflow. One blank line between paragraphs. The 50/72 convention existed for 80-column terminals and mailing-list patch workflows; neither governs how this repo's commits are read. Hard-wraps in the middle of a clause create awkward breakpoints in GitHub's commit view (where most reading happens) and don't help `git log` more than natural breaks would.

**Intentional line breaks are fine** when they serve meaning — bullet lists, grouped clauses, or separating a trailing footer like `Co-Authored-By:`. What's out is mechanical wrapping at column 72.

**Structure:** Subject line, blank line, paragraph-form body explaining the *why*. Bullet lists only when the content is genuinely enumerable (a list of behaviors, a list of affected files) — not as a default format. Close with any `Co-Authored-By:` trailer on its own line.

---

## Pull Request Description

A pull request that asks CD to approve agent-written work is written for CD, not for the agent: for code, the PR is usually where CD starts reading. Follow `[sdlc-root]/templates/pr_description_template.md` for every such PR, whether a person or the factory opens it: plain language, a fixed section order under real headings, about one screen on top, and the rest in a dropdown. Plan and spec PRs use the plan variant; code PRs use the code variant. Every PR tells CD the original problem, what changes for users, what CD is approving, what's in and out of scope, the risk, and how the change will be (or was) verified. Its dropdown keeps the full story and teaches the change: what happened and when, what was checked, how it works, which files to read and in what order, and the key concepts. The plan, spec and result documents don't change. They stay the agent's contract, and only the PR is written for CD.

