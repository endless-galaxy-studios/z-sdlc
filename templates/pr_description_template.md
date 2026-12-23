# Pull Request Description

The description of a pull request that asks CD to approve agent-written work. Write it for CD, who owns the project but didn't watch the work, not for the agent that executes it. The plan, spec and result documents stay the agent's contract and keep their detail. The PR is where CD decides, and for code it is usually where CD starts reading.

**Use it for:**
- **Plan and spec PRs** (the plan variant): a document for CD to approve, from `sdlc-plan`, `sdlc-lite-plan` or a factory plan stage.
- **Code PRs** (the code variant): from `sdlc-execute`, `sdlc-lite-execute`, direct dispatch, or a factory implement or execute stage.
- **Headless runs** whose output schema has PR-description fields: fill those fields per this template, one field per section (`[sdlc-root]/process/headless-mode.md` § Ending a Headless Run). The caller renders the headings, the dropdowns and the formatting, so write plain sentences with no markdown, except backticks around a file path or code name. The caller's own length limit holds, and a section its schema has no field for is the caller's to write.

## Rules

The rules for anything CD reads come first: `[sdlc-root]/process/writing-for-cd.md`. Lead with what CD needs, use plain language, say each thing once, show evidence over claims, say where you're unsure, don't invent, and avoid stock phrasing. On top of those, a PR:

- **Has two parts** (`[sdlc-root]/process/writing-for-cd.md` § GitHub Bodies). On top is what CD needs to approve the change, seen from ten feet. In a dropdown is the record: what happened, why, how and when, for a reviewer now and for CD coming back later. Every section, in both parts, has a real heading.
- **Tells CD, for sure:** the original problem, what changes for users, what CD is approving, what's tackled and what's left out, the risk, and how it will be (or was) verified. A code PR says first, in one paragraph, what the whole change is, and shows what wasn't verified before what was.
- **Keeps code names in the dropdown:** files, functions, commands and commits. On top, say what a thing is. The exception is something CD has to open or check, under Review focus.
- **Keeps the fixed order and headings.** The sections below, in this order. Omit a section only where it says so, and add none. Detail that doesn't fit on top goes in the dropdown.
- **Fits about 450 words above the dropdowns** for a code PR, and about 350 for a plan or spec PR (about 450 for a plan's brief from an interactive run), with each section's share given below. If the change won't fit, it is probably too big for one PR. A PR has one purpose you can state in a sentence.
- **Has no word limit in the dropdown.** It's complete and still plain. The shares given for How it works and Learn the change are for an Approval Brief, which CD also reads in a terminal.
- **Gives each section one job.** The problem describes today; What changes for users describes afterwards; What you're approving names the choices; Scope names the boundaries; What happened tells the story; How it works explains the flow; Learn the change explains files and terms.
- **Puts the approach here and lines in code.** How it works explains the approach and how the pieces fit. Why a particular line exists goes in a comment beside it.
- **Leaves an empty list empty.** No Deferred, Deviations or Concepts is fine.

**A plan or spec PR's description is the document's Approval Brief** (`[sdlc-root]/process/writing-for-cd.md` § Approval Briefs), which already passed a fresh reader. A plan's brief from an interactive run carries that section's additions (a title line, What you need to do, The phases) and no Files line, and its PR keeps them as they are. Everything in the brief from How it works on goes in the dropdown, after What happened, which whoever opens the PR writes. For a code PR, **before opening it,** give a fresh reader only the description and the diff (in a skill run, a subagent dispatched in the foreground). It answers two questions. Could someone who didn't watch the work explain the problem, the change, the choices, the risks and the evidence from the description alone? Does every statement match the diff? Fix what it finds, then cut every sentence CD needs neither to approve the change nor to learn from it.

## Risk Tiers

The highest tier that fits wins.

| Tier | When |
|---|---|
| **High** | Money, data integrity (migrations, deletes, bulk writes), authentication and permissions, security; any effect a revert doesn't undo (data written or lost, messages sent, external calls); and the project's always-high areas |
| **Medium** | Changes what valid use gets (results, defaults, screens, API responses) or what the system stores, and a revert fully undoes it |
| **Low** | Valid use works exactly as before, nothing stored changes, and a revert fully undoes it: tests, docs, internal changes covered by tests, rejecting input that was never valid |

A project lists its always-high areas under this heading, inside its own `PROJECT-SECTION` block (`[sdlc-root]/process/project-section-markers.md`), so migrations keep them. A project on the software factory checks them as `high` rules in `factory.json`'s `review.focus`, whose flagged files the factory lists on every code PR, and says so in the block.

## Plan and Spec PR

Word shares in brackets.

```markdown
## What you need to do
What CD must do that the work couldn't, one line each. Only when there's something, and only actions. Not in a headless run's committed Approval Brief: whoever opens the PR writes it.

## The problem
[≤50] What prompted this, and the symptom a user sees, in 2–3 sentences.

## What changes for users
[≤30] - Each visible change, in the user's terms. Or: Nothing visible.

## What you're approving
[≤90] 1. **The decision.** Rather than the alternative it rejects, and why, in one clause.
Anything beyond what the issue asked for is a numbered decision here that says so.

## Open questions
Questions for CD that didn't stop the work, one line each with its options. Only when there are some, and not in a committed Approval Brief: whoever opens the PR writes it. A remark CD doesn't have to answer goes in the dropdown.

## Scope
[≤40] - **Tackled:** what this does
- **Not tackled:** non-goals
- **Add-ons:** small fixes beyond the plan or issue, and why each came along; their files and checks go in the dropdown (omit when none)
- **Follow-ups:** each as `F1: issue-ready title` (omit when none; a code PR gives them a section of their own)

## Risk
[≤45] **Low | Medium | High**: why, in one clause, by the Risk Tiers table.
- The top 1–3 risks
- **Undo:** how to back it out

## Review focus
[≤40] - Where the author is least sure, and why
- What CD may not have thought of
- Any open critical or major review finding (escalated runs)

## How it will be verified
[≤35] - The tests and checks that will run, and what each proves
- What CD will be able to see or try

<details>
<summary>Details: what happened, why, how and when</summary>

### What happened
How this came up, what was decided on the way and by whom, what review changed, and why: in order, each with its date. Not in a committed Approval Brief: whoever opens the PR writes it.

### How it works
[≤55] The approach at a high level, how the pieces fit, and why it is shaped this way when that isn't obvious. A spec explains only the approach it settles.

### Learn the change
[≤65] - **Files, in reading order:** `path` (new) — its role in this change. Read the file, or the plan's file list, before naming it.
- **Concepts:** **term** — a plain definition (0–3 of them)

</details>

<details>
<summary>Agent record</summary>

Review rounds and open minor findings, FACTS scores, models and cost, deferred notes from the run, and the path of the full plan or spec.

</details>
```

## Code PR

The same skeleton, with these changes. Together they walk CD through the change in plain words: what it is, what changes for people and underneath, and how far it was verified.

- **The summary** [≤80] opens the description, before The problem, with no heading: the whole change in one plain paragraph, for someone who hasn't read the issue. What was wrong, what this does about it, and what it means for the people the product serves.
- **What changes for users** [≤50] lists each visible change as a card, most important first: `**title** (major): what changes, and why.` **Major** marks a change CD must know about to approve; the rest are **minor**. Or: Nothing visible.
- **What you're approving** names the behavior being merged. A decision needs a rejected alternative only where one was weighed.
- **Deviations from the approved plan** [≤30] follows What you're approving: what changed from the plan, and why. Omit it for a direct fix with no plan.
- **Follow-ups** come after Scope in a section of their own, in full and on top, since CD picks which become issues; leave it out when there are none. Its words don't count toward the 450. Each has a divider before it and a small heading, so CD can tell them apart (CD, 2026-12-23), with a blank line on each side of the divider: straight under a paragraph, `---` turns that paragraph into a heading. Where the project files them (the software factory, for an executed plan), the ticked ones become issues on merge; elsewhere, leave the box out.

  ```markdown
  ---

  ### F1: Show the running commit on the status page

  - [x] File this as an issue

  Support can't tell which version a customer is on without asking an engineer.

  **Why not now:** it needs a design for the page's loading and error states.
  ```
- **Scope integrity** [≤20] follows Scope, or Follow-ups: "No tests or CI checks weakened; touched only the planned files", or each exception with its reason.
- **How it was verified** [≤60] replaces How it will be verified. Results, not intent. It opens with the count by state ("7 verified, 1 needs a look, 1 not tested"), and what the passing checks cover, in a sentence: "tests passed" says nothing unless a test covers this change. The links to screenshots or video, when there are any, come last. In between, the gaps, one line each:
  - **Failed:** a check that ran and didn't pass, and what that means for the change.
  - **Needs a look:** something the plan or issue asked for that wasn't measured, and what CD should check.
  - **Not tested:** a check that couldn't run, why, and what covers it instead.
- **The dropdown** holds these, in this order, under `###` headings:
  - **What happened**, as in a plan PR, with where the work departed from the plan and what review found.
  - **What was checked:** each check that passed, one line each: the command or check and its outcome, with counts (tests, CI status, screenshots or video for a UI change). For a bug fix, the new test failing before the fix and passing after, or why none could fail first. Each add-on's files and its check.
  - **Under the hood:** cards of the same shape as What changes for users, for what no user sees but a reviewer should know (a new table, a changed contract, a moved boundary). Omit it when there are none. One that CD must weigh to approve is also a decision under What you're approving.
  - **How it works** and **Learn the change**.
- **How it works** ends with a **Where it fits** line when the change passes through more than one place: the modules in the order data flows, each marked (new) or (changed) when it is.
- **Files, in reading order** name files in the diff.
- **In a software factory PR,** the factory adds Where to look above the author's Review focus: the changed files the project's review rules flag. The Risk line leads with the rules' tier when it's above the author's rating (`[sdlc-root]/process/factory.md` § Where to look). After it, Overlaps open PRs: the other open PRs that change the same files, and whether each would merge (`[sdlc-root]/process/factory.md` § Overlaps open PRs). The author's own Review focus and rating don't change: the author doesn't see the rules' results. An overlap the author found with another open PR goes in their own Review focus, by the PR's number.
- **Every software factory PR** (code, plan or spec) also carries a dropdown after its agent record: the knowledge files the agents of the run that wrote it opened, against what was mapped to them and what their dispatch named (`[sdlc-root]/process/factory.md` § The knowledge record). The factory builds it from the runtime's record of the run; the author writes nothing for it.

## Example: Plan PR

A plan PR for a small API change, everything but the agent record: about 350 words on top, then the dropdown:

```markdown
## The problem
The orders API ignores filter values it doesn't recognize. `?in_stock=ture`, a typo, quietly turns off the filter that hides products nobody can order, so a customer sees products the store believes it filtered out.

## What changes for users
- A bad filter value returns a 400 error naming the filter and its allowed values.
- The web app sends only valid values, so its screens don't change.

## What you're approving
1. **Bad values become 400 errors on every filter the issue lists**, rather than silent fallbacks: checkout screens fail loudly.
2. **True/false filters accept only `true` and `false`**, rather than also `1` and `0`, which mean true on one filter and false on another today.
3. **Also check `period` on the sales report, and both filters on order history**, beyond the issue's list, so neighbouring endpoints follow one rule. Strike these if you prefer.
4. **Delete two lists of valid values that the shared parsers replace**, rather than keep copies that can drift.

## Scope
- **Tackled:** those filters, a written convention for new endpoints (an ADR), tests for every endpoint.
- **Not tackled:** admin filters, pagination, request bodies, and which list of periods is canonical (its own deliverable).
- **Deferred:** the web app shows these errors as "Bad Request"; a one-line fix is proposed as a follow-up.

## Risk
**Medium**: a blank or space-padded value now gets real results instead of empty or wrong ones, and a bad value now fails.
- `?period=hourly` on the sales report now errors instead of returning an empty list. Nothing reports hourly sales today.
- **Undo:** revert the merge; nothing stored changes.

## Review focus
- The reject-or-fallback table in the plan, row by row: it is the decision.
- A bad `period` on a report detail page now gives 400 where it gave 404.

## How it will be verified
- Tests written first against today's endpoints fail, then pass after the change.
- One deliberate break in each parser makes its tests fail.
- The full API test suite passes.

<details>
<summary>Details: what happened, why, how and when</summary>

### What happened
- **March 3:** a customer reported seeing products they couldn't order (#118). The link they used had a typo in its stock filter.
- **March 4:** the same silent fallback turned up on every filter of the orders API, so the plan covers them all instead of the one reported.
- **March 5:** two review rounds. The first found that a blank value would have become an error, so blank now means "not filtered".

### How it works
One shared set of parsers reads each filter, trims spaces, checks it against a fixed list of allowed values, and returns a 400 listing them. Each view calls its parsers before reading any data. An existing "product not found" 404 keeps its place, so only the filter checks are new.

### Learn the change
- **Files, in reading order:** `api/orders/views/query_params.py`: the parsers and the convention. `api/orders/views/catalog.py`: the stock filter that motivated this. `api/orders/tests/test_query_params.py` (new): what each parser accepts.
- **Concepts:** **orderable stock**: units on hand that aren't already reserved by an open order. **Silent fallback**: using a default when a value isn't recognized, without telling the caller.

</details>
```

## Example: Code PR Sections

The sections that differ, for the same change after execution. The values are illustrative:

```markdown
The orders API ignored filter values it didn't recognize, so a typo such as `?in_stock=ture` showed customers products nobody can order. Every filter the issue lists now checks its value and answers a bad one with a 400 error naming the allowed values. The web app sends only valid values, so its screens don't change.

## The problem
...

## What changes for users
- **Bad filter values fail** (major): A bad filter value returns a 400 error naming the filter and its allowed values, so a typo no longer returns other data.

## What you're approving
...

## Deviations from the approved plan
- None.

## Scope integrity
No tests or CI checks weakened; touched only the 15 planned files.

## How it was verified
4 verified, 1 not tested. The new tests send every filter a bad value; they failed before the change and pass now.

- **Not tested:** the web app in a browser. No screen changed, and the API tests cover every error it can get.

<details>
<summary>Details: what happened, why, how and when</summary>

### What happened
...

### What was checked
- `pytest -q api/orders/tests`: 64 new tests failed before the change and pass after; 412 passed in all.
- Breaking `parse_bool`: 9 tests failed.
- CI: lint, type check and the API suite green on the PR.
- A request with `?in_stock=ture`: 400, naming `true` and `false`.

### Under the hood
- **One set of parsers** (minor): Every view reads its filters through `query_params.py`, which replaces two lists of valid values that had drifted apart.

### How it works
...
**Where it fits:** `api/orders/views/catalog.py` (changed) → `api/orders/views/query_params.py` (new) → `api/orders/errors.py`

### Learn the change
...

</details>
```
