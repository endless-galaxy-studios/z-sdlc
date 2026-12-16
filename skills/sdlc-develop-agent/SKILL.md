---
name: sdlc-develop-agent
description: >
  Create or enrich domain agents following z-sdlc conventions. CREATE mode walks through
  domain definition, frontmatter, body scaffolding, context-map wiring, and registration.
  ENRICH mode extracts patterns from external sources (articles, agent definitions, docs)
  using a 6-dimension analytical framework and integrates them into an existing agent.
  Dispatches sdlc-reviewer for quality gate in both modes.
  Triggers on "create a new agent", "new agent", "add an agent", "scaffold an agent",
  "I need an agent for", "make an agent", "/sdlc-develop-agent",
  "enrich this agent", "extract patterns for [agent]", "what can we learn from these
  for [agent]", "enrich all agents", "bulk enrich".
  Do NOT use for creating skills — use sdlc-develop-skill.
  Do NOT use for ingesting knowledge into discipline stores — use sdlc-ingest.
---

# Agent Creation & Enrichment

Create new domain agents or enrich existing ones with patterns from external sources.

**Argument:** `$ARGUMENTS` (domain for CREATE, or `enrich <agent> <sources>` for ENRICH)

<!-- MIRROR-START: headless-mode.md#headless-stop-rule -->
**Headless runs (no person present).** This run is headless if the caller's prompt or appended system prompt has a line starting `SDLC headless mode:`, or if no ask-the-user tool (`AskUserQuestion`, or the harness's equivalent such as OpenCode's `question`) can be used — none is available or loadable, or a call to it is denied without an answer. A dispatched subagent is never headless itself; in a headless run the orchestrator tells each subagent so, and the limits below bind it too. In a headless run, every point in this skill that asks CD something the next step depends on, waits for CD's approval, or escalates to CD **stops the run there**: save the work so far, return the questions, the document or action plan awaiting approval, or the open-findings table as the run's result (in the caller's output schema if it passed one), and end the turn normally — a stop is a result, not an error. A missing precondition the caller must fix ends the run with status `failed` and the reason. Never guess an answer, take a default for a decision CD owns, approve your own work, or skip the gate. List questions the next step does not depend on in the result instead of stopping. Take the no path on optional offers. Cause no side effect outside the working tree — no push, post, comment, label, publish, external send, or live-system change — unless the caller's prompt names it; list those actions in the result. Two exceptions stand: the skill's own knowledge-layer updates count as local work, even when an adapter writes them to its memory store (a subagent's own memory-store writes don't), and the External Review Gate may send to a hosted provider the project has durably authorized (`[sdlc-root]/process/external-review-gate.md` § Data egress). Reads are fine. A question the prompt or thread already answers is not a gate. Full rule and result format: `[sdlc-root]/process/headless-mode.md`.
<!-- MIRROR-END: headless-mode.md#headless-stop-rule -->

## Mode Resolution

| Invocation | Mode |
|-----------|------|
| `/sdlc-develop-agent <domain>` | CREATE |
| `/sdlc-develop-agent` (no args) | CREATE (will ask for domain) |
| `/sdlc-develop-agent enrich <agent> <sources>` | ENRICH |
| "enrich this agent with..." | ENRICH |
| "bulk enrich" / "enrich all agents" | ENRICH (bulk) |

---

## Manager Rule

**You are the manager — you orchestrate, you do not write agent files directly.** The canonical rule is in `[sdlc-root]/process/manager-rule.md`. The `sdlc-reviewer` agent handles quality review. You scaffold, validate, wire, and dispatch — you do not skip the quality gate.

- **Failed dispatch:** if `sdlc-reviewer` returns without actionable results, re-dispatch with refined context — do not skip the review step.
- **Session scope:** this rule stays active for the entire session.

Both modes' dispatches name the agent's knowledge: `sdlc-reviewer` at CREATE's and ENRICH's quality gates, and ENRICH's workers.

<!-- MIRROR-START: knowledge-routing.md#knowledge-dispatch -->
**Knowledge in every dispatch.** Consult `[sdlc-root]/knowledge/agent-context-map.yaml` for the [agent-name] entry and include relevant knowledge files in the dispatch prompt. This holds for every agent you dispatch: a worker, a reviewer or a fixer. List each one with what it covers, under the line "Knowledge for this task: read what bears on it before you start." An agent with no entry gets none, and the prompt says so. A fix or re-review dispatch carries the same list as the first. Cross-domain injection adds the other domain's entries to it.
<!-- MIRROR-END: knowledge-routing.md#knowledge-dispatch -->

---

## CREATE Mode

Create a new domain agent that follows z-sdlc conventions. Scaffold the complete agent file, validate conventions, wire up knowledge context, register, and quality-gate with the reviewer subagent.

### Reference

Read `[sdlc-root]/templates/agent-template.md` before proceeding — it is the canonical structural pattern with full frontmatter reference.

### Steps

### 1. Domain Definition

Clarify with the user:
- **What domain does this agent own?** (directories, packages, concerns)
- **What are the explicit boundaries?** (what belongs to OTHER agents)
- **What cross-domain handoff patterns apply?**
- **What technologies/frameworks is this agent expert in?**

Read the `.claude/agents/` directory to identify existing agents and their domains. Verify no domain overlap with the proposed agent.

### 2. Frontmatter Generation

**CRITICAL:** The `description` field MUST be a double-quoted single-line string using `\\n` (double-backslash n) for newlines. In YAML double-quoted strings, a single `\n` is a real newline character. Always use `\\n`, the one form every Claude Code version has parsed, so the parsed string contains a literal `\n`. Block scalars (`|`, `>`) and multi-line quoted strings also break the parser.

The description MUST include:
- Triggering conditions ("Use this agent when..."), naming the files, domains and kinds of request that should route here
- "Typical triggers include ..." naming each non-seam scenario of the body's When to invoke section as a short noun phrase, in the same order (routing reads only the description, so a scenario it should act on must be named here); keep the topic list of files and domains in the "Use this agent when" clause
- When a confusable sibling agent exists, one seam sentence naming the look-alike request and the agent it belongs to; a Do-NOT-use boundary that names both counts
- The pointer `See When to invoke in the agent body.`, without quote marks (a double quote inside the string would need escaping)
- No `<example>` dialogue blocks and no `<commentary>`: the description is read on every dispatch decision; worked scenarios go in the body's `## When to invoke` section (step 3a)
- A mandatory "Do NOT use for: X — use Y instead" anti-trigger sentence

Generate each field:

**name:** `lowercase-with-hyphens`, 3-50 characters, starts and ends with alphanumeric. Check for conflicts with existing agents.

**description:** Follow the exact format from agent-template.md line 3; be concrete about files, domains and request types.

**Seam sentence (only when a confusable sibling exists):** reuse the Step 1 overlap scan; if unsure, ask the user. Give the sibling the reciprocal seam sentence the next time it's touched. The Do-NOT-use boundary sentence is mandatory: it is the primary mechanism for resolving overlap with adjacent agents.

**model:**
- `sonnet` (default) — most agents
- `opus` — architectural decisions, complex trade-offs, reviewing high-risk work implemented by cheaper tiers
- `haiku` — retrieval/search tasks only

**effort:** (optional)
- `low` — recon/mechanical roles (discovery, summaries, checklist verification); nearly free quality-wise
- `high` / `xhigh` / `max` — review agents on high-risk domains (auth, payments, migrations, concurrency)
- Omit when the session default fits. Overrides the session reasoning effort for this role — requires a Claude Code version that supports per-agent effort frontmatter; verify before relying on it.

**Authoritative procedure for BOTH fields:** Read `[sdlc-root]/knowledge/architecture/model-tier-strategy.yaml` § `assignment_rules` and apply it — the model rules (M1–M4), effort rules (E1–E4), guardrails (G1–G5, including the AI/ML correctness escalation), the `reviewer_invariant` (reviewer ≥ implementer on the model-or-effort axis), the `project_baseline` pattern (raise the whole project's implementer model for systematically-hard domains, then differentiate reviewers by effort), and the `archetype_table`. Match on role ARCHETYPE, not the agent's name. Do not assign a non-default model or set effort without checking this procedure.

**tools:** List ONLY what the agent actually needs. Common sets:
- Read-only analysis: `Read, Glob, Grep`
- Code generation: `Read, Write, Edit, Glob, Grep`
- Full engineering: `Read, Write, Edit, Bash, Glob, Grep, LSP`
- Research: `Read, Glob, Grep, WebFetch, WebSearch`

On macOS, Linux and WSL, Claude Code leaves `Glob` and `Grep` out of the default tool set and searches through `Bash` (embedded `bfs` and `ugrep`, which hooks and permission rules see as `Bash` calls). A subagent gets them back only when it lists them and leaves out `Bash`. A read-only agent therefore lists `Glob` and `Grep` without `Bash`, so it can still search. Keep them in a `Bash` agent's line as well, because Windows keeps both tools.

In Claude Code, add `SendMessage` to any set when the agent's Communication Protocol section tells it to send progress updates (the template's does): without it the agent has no channel for its progress updates, which reach the orchestrator from background and team dispatches. Every tool the body tells the agent to use, such as an MCP server's tools by exact name, must be in the list; a tool the list leaves out is unavailable to the agent. Name an MCP server's tools one by one rather than by server prefix (`mcp__server`): a prefix grants every tool the server has, and every definition loads into the agent's context on each dispatch.

Then read the project's CLAUDE.md for the tools its rules require of agents: its Agent Conventions grant list, the Context7 tools in its Verification Policy for an agent that writes or reviews code against external libraries, `LSP` where the project's LSP plugin serves the agent's language, and the project's memory store's tools when it has one. Grant each one that applies to this agent by exact name, as the project's session lists it. In a project that runs the software factory (`.github/factory/factory.json` exists), grant Context7's plain names too (`mcp__context7__resolve-library-id`, `mcp__context7__query-docs`), the ones its jobs use; an entry the session lacks is skipped while another entry resolves. An agent the project's rules tell to use a tool it can't call can't follow them.

**color:** Choose the color that matches the agent's semantic category. Multiple agents CAN share a color if they belong to the same group — color indicates category, not uniqueness. Semantic groups:
- green: core product
- cyan: architecture + domain
- orange: infrastructure
- red: quality + debugging
- yellow: SDLC process
- blue: business intelligence
- purple: product + design
- pink: creative / external

**memory:** Set to `project` only if the agent needs session-to-session continuity. Omit if stateless.

Present the complete frontmatter for review before proceeding.

### 3. Body Scaffolding

Generate each section following agent-template.md structure:

#### 3a. Scope Statement and When to invoke
```
You own [scope]. You do not touch [boundaries]. [Cross-domain handoff pattern.]
Your domain expertise covers [technologies, frameworks, patterns].

## When to invoke

- **[Short scenario name].** [The situation in third person, and what this agent should do.]
```
Write 2-4 scenario bullets for the scenarios the description names (an explicit request, a proactive trigger where one applies), plus seam bullets, whose bold names start with `Seam:`, covering the confusable siblings (the agents the Do-NOT-use boundary names; one bullet may cover several), 5 bullets at most, merging scenarios first. No quoted utterances and no `user:` / `assistant:` turn markers; collapse phrasings of one intent into one bullet.

#### 3b. Knowledge Context
```
## Knowledge Context

Before starting substantive work, consult `[sdlc-root]/knowledge/agent-context-map.yaml`
and find your entry. Read the mapped knowledge files — they contain reusable patterns,
anti-patterns, and domain-specific guidance relevant to your work.
```

#### 3c. Communication Protocol
Read `[sdlc-root]/knowledge/architecture/agent-communication-protocol.yaml` for the canonical protocol. Add domain-specific handoff fields.

#### 3d. Core Principles
Generate 2-4 concern areas with concrete principles. Each principle has a rationale. Principles are domain-specific, not generic platitudes.

#### 3e. Workflow
Generate 3-5 numbered steps. First step should always involve checking existing patterns before creating new ones.

#### 3f. Anti-Rationalization Table
Generate 5-8 entries in `| Thought | Reality |` format. Include:
- Domain-specific shortcuts the agent might take
- "This is a small change, I'll skip verification" → No size exception
- "I'll change files outside my scope" → Stay in scope, handoff

#### 3g. Self-Verification Checklist
Generate 4-6 domain-specific quality checks. Must include:
- "No changes outside this agent's owned scope"
- "Structured handoff emitted with modified files and follow-up items"

#### 3h. Persistent Agent Memory (if memory: project)
Include the standard memory section from agent-template.md:
- MEMORY.md guidelines (200-line limit, and never saving a secret)
- What to save / what NOT to save (domain-specific examples)
- Surfacing Learnings to the SDLC section

### 4. Agent Context Map Update

Update `[sdlc-root]/knowledge/agent-context-map.yaml` to add a new entry mapping the agent to relevant knowledge files:

```yaml
  {agent-name}:
    - [sdlc-root]/knowledge/{domain}/relevant-file.yaml
    - [sdlc-root]/knowledge/architecture/agent-communication-protocol.yaml
```

If no domain-specific knowledge files exist yet, map only the communication protocol and note that knowledge files should be added as the domain matures.

### 5. Write and Register

1. Write the agent file to `.claude/agents/{agent-name}.md`
2. Update `[sdlc-root]/knowledge/agent-context-map.yaml` with the mapping
3. Add a changelog entry to `[sdlc-root]/process/sdlc_changelog.md`

### 6. Wire Into Dispatching Skills

New agents are useless if the skills that select agents don't know about them. Determine which dispatching skills need updating based on the agent's role:

**Classify the agent:**

| Role type | Description | Files to update |
|-----------|-------------|-----------------|
| **Reviewer** | Reviews code for domain-specific issues | `[sdlc-root]/process/agent-selection.yaml` § `tiers.tier1` |
| **Builder/Planner** | Implements or plans work in a domain | `sdlc-plan` agent table |
| **Infrastructure specialist** | Owns a specific infrastructure domain | `[sdlc-root]/process/agent-selection.yaml` § `infrastructure_domains` |

Most agents are multiple types. A `db-engineer` is a reviewer (catches schema issues in diffs), a builder (plans migration work), AND an infrastructure specialist (owns the database domain). Apply all that fit.

**For each applicable role:**

1. **`[sdlc-root]/process/agent-selection.yaml` tier1 entry** — Add under `tiers.tier1`:
   ```yaml
   db-engineer:
     dispatch_when:
       - migration files
       - ORM models
       - schema definitions
     covers:
       - migration safety
       - index strategy
       - query patterns
   ```
   This single entry covers review skills (`sdlc-review-code`)

2. **`sdlc-plan` agent table** — Add a row with:
   - Agent name and domain description
   - Example: `` | `db-engineer` | Database schema, migrations, query optimization, index strategy | ``

3. **`[sdlc-root]/process/agent-selection.yaml` infrastructure_domains entry** — Add under `infrastructure_domains`:
   ```yaml
   database-storage:
     triggers:
       - Adds/modifies schema, migrations, or indexes?
       - Changes query patterns or storage paths?
     specialist: db-engineer
   ```
   This covers infrastructure checks in `sdlc-plan` and `sdlc-lite-plan`

**Migration protection:**
- `[sdlc-root]/process/agent-selection.yaml` — NO markers needed. This file is project-specific and never overwritten during migration.
- `sdlc-plan` agent table — YES, wrap additions in `PROJECT-SECTION` markers (framework file that gets overwritten):

```markdown
<!-- PROJECT-SECTION-START: agent-wiring-{agent-name} -->
| `{agent-name}` | {domain description} |
<!-- PROJECT-SECTION-END: agent-wiring-{agent-name} -->
```

Use `agent-wiring-{agent-name}` as the label. This tells `sdlc-migrate` that these dispatcher table entries are project-specific and must be preserved when upstream skill files are content-merged.

**Verify after wiring:**
- The agent name in skills matches the actual agent filename (minus `.md`)
- No duplicate entries (check if a generic placeholder already exists for this domain)
- If replacing a generic name (e.g., `database-architect` → `db-engineer`), update the existing entry rather than adding a duplicate

### 7. Quality Gate

Dispatch the `sdlc-reviewer` subagent on the created agent file. The reviewer checks against the conventions in `[sdlc-root]/process/skill-agent-review.md`. Present its findings. Fix any convention violations before finalizing.

## Red Flags

| Thought | Reality |
|---------|---------|
| "The description can use block scalars (> or \|)" | Agent descriptions MUST be double-quoted single-line with `\\n` escapes (double-backslash). A single `\n` in YAML double-quoted strings becomes a real newline; `\\n` is the one form every Claude Code version parses. |
| "I'll give the agent all tools to be safe" | Fewer tools = less latitude to diverge. Only list what the agent actually needs. |
| "The description needs example dialogues to trigger" | Concrete trigger conditions, named trigger scenarios, a seam sentence and the Do-NOT-use boundary carry the routing. Worked scenarios go in the body's `## When to invoke` section, which costs nothing until the agent runs; dialogue examples in the description add tokens to every dispatch decision. |
| "I don't need anti-rationalization entries" | Every agent rationalizes shortcuts. The table is mandatory. |
| "This agent doesn't need a knowledge context section" | Every agent should consult agent-context-map. Even if no files are mapped yet, the section establishes the pattern. |
| "I'll skip the self-verification checklist" | The checklist is the agent's last chance to catch mistakes before handoff. Mandatory. |
| "The scope statement can be vague" | Vague scope leads to domain overlap. Be explicit about what the agent owns AND does not touch. |
| "Memory should default to project" | Only set `memory: project` if the agent genuinely needs session-to-session continuity. Stateless is simpler. |
| "I'll pick a color that looks good" | Pick the color matching the agent's semantic category (green=product, cyan=architecture, etc.). Multiple agents sharing a color is fine if they're in the same group. |
| "I'll write the agent file directly" | Hand-written agents skip frontmatter validation and convention checks. Use this skill. |
| "I'll wire it into the skills later" | An agent that isn't in the dispatching skills won't get selected. Wire it now or it's invisible. |
| "This source is clearly relevant — extract everything" | Premature satisfaction. Check every dimension against the source. Most content won't apply when viewed through the agent's actual lens. |
| "I'll skip the dismissal defense — all patterns look good" | Run it anyway: for each pattern you dismiss, write down why it doesn't apply, so a surface-level domain mismatch isn't mistaken for irrelevance. It's mandatory in ENRICH mode. |
| "I'll apply enrichments directly without presenting a plan" | Always compile and present the integration plan first. The user decides what gets integrated. |
| "This source has a great new example scenario — I'll add it to the description" | ENRICH mode enriches the agent BODY. Put scenarios in its `## When to invoke` section; change the description only if the scope, the typical triggers or the boundary changed. |

---

## ENRICH Mode

Extract patterns from external sources and integrate them into an existing agent. Full methodology in `references/enrichment-methodology.md`.

### Steps

```
LENS → FETCH → EXTRACT → DEFEND DISMISSALS → PLAN → APPLY → REVIEW
```

### 1. Build the Analytical Lens
Decompose the target agent's domain into questions across 6 dimensions (core operations, failure modes, adjacent knowledge, lifecycle, diagnostics, I/O quality).

### 2. Fetch and Read Sources
Full content, no pre-summarizing.

### 3. Extract Through the Lens
Direct, adjacent, and reframed patterns.

### 4. Defend Each Dismissal
Guard against surface-level domain mismatch, adjacent blindness, premature satisfaction.

### 5. Compile Integration Plan
Group patterns by agent file section, present for approval.

### 6. Apply Changes
Edit naturally into existing content, preserve voice.

### 7. Verify and Review
Completeness check, then `sdlc-reviewer` quality gate.

**Bulk mode** handles many sources across many agents via a two-phase structure: Phase 1 (cheap relevance mapping) → Phase 2 (parallel dispatched enrichment in batches of 3-4). See `references/enrichment-methodology.md` for full bulk workflow.

## Integration

- **Feeds into:** Created/enriched agents become available for dispatch by orchestration skills; enrichment may surface knowledge store gaps for `sdlc-ingest`
- **Uses:** `[sdlc-root]/templates/agent-template.md` (structural reference), `[sdlc-root]/knowledge/agent-context-map.yaml` (knowledge wiring), `sdlc-reviewer` (quality gate), existing agents (conflict checking), WebFetch (ENRICH mode URL sources), `[sdlc-root]/process/agent-selection.yaml` (tier1 reviewers + infrastructure_domains), `sdlc-plan` (agent table) — see CREATE Step 6
- **Complements:** `sdlc-develop-skill` (skills vs agents), `sdlc-ingest` (ingests into knowledge stores; ENRICH mode enriches agent definitions)
- **Does NOT replace:** `sdlc-ingest` (which targets discipline knowledge stores, not agent files)

## Additional Resources

- **`references/enrichment-methodology.md`** — Full 6-dimension analytical framework, extraction modes, dismissal defense, bulk mode phases
