# Writing for CD

How an SDLC session writes anything CD reads. CD owns the project but doesn't watch the work. Long, dense output gets skimmed or skipped, and an approval CD couldn't follow isn't a real approval.

## Where It Applies

Everything addressed to CD:
- status updates and end-of-turn summaries;
- questions, including the text of an `AskUserQuestion` call;
- approval briefs for specs and plans (§ Approval Briefs);
- completion reports (`sdlc-execute` and `sdlc-lite-execute` step 5);
- issue bodies, PR descriptions and comments on GitHub (§ GitHub Bodies);
- approval requests: a production gate, a deploy, a release PR (§ Approval Requests), and what a tool posts for CD in an agent's place (an agent factory's comments, notices and run pages);
- findings CD must act on, and improvement proposals (`sdlc-audit` improvement mode, including an agent factory's weekly report);
- the parts of a headless run's result that a caller shows CD: the questions, the reason for a stop, findings and deferred items (`[sdlc-root]/process/headless-mode.md` § Ending a Headless Run). The result's `notes` are for the next run and keep their detail.

It doesn't apply to what agents work from: the body of a spec, plan or result doc, and dispatch prompts. Those keep their detail.

A personal output style can sit on top, for example to set how deeply terms get taught. This standard sets what is said and how long it runs. A style can't override it, and the framework doesn't ship one: only one style can be active, and styles don't reach dispatched agents.

## The Rules

1. **Lead with what CD needs:** the decision, the outcome or the action. Background comes after, if at all.
2. **Plain language.** Write for someone who knows the product but not this change. Define a term the first time you use it, or leave it out. Internal labels (gate names, finding classes such as DECIDE, phase and deliverable numbers) can tag a line, but the sentence must make sense without them.
3. **Say each thing once.** Don't restate what CD just saw, and don't summarize your own summary.
4. **Evidence over claims.** Show what ran and what came out. "All tests pass" on its own is a claim.
5. **Say where you're unsure:** the part you're least confident in, and what CD may not have thought of.
6. **Don't invent.** A section with nothing true to say is left out.
7. **Keep to the budget.** If it won't fit, cut what CD needs neither to decide nor to learn, and point to the document that has the rest. On GitHub, it moves to the dropdown instead (§ GitHub Bodies).
8. **No stock phrasing.** Rewrite words and patterns that read as machine-written, because they say less than they sound like they do:
   - inflated words: crucial, pivotal, delve, robust, seamless, leverage, utilize, showcase, underscore, landscape, testament;
   - "serves as" or "stands as" where "is" will do, and "not just X, but Y";
   - a trailing "-ing" clause that adds nothing ("…, ensuring reliability");
   - unnamed authorities ("experts say", "industry reports suggest");
   - chat openers and closers ("Great question", "I hope this helps");
   - filler ("in order to", "it's important to note that") and stacked hedges ("could potentially").

   These are prompts to rewrite, not banned words: the test is whether the sentence names a mechanism, a fact or a number.

## Length Budgets

| What | Budget |
|---|---|
| A status update while working | 1–2 sentences |
| A question | What was found, the decision in one sentence, why it matters, and each option's consequence in a line, the recommended one first. Each option is a real alternative, never a strawman beside the recommended one |
| The reason a headless run stopped | 1–2 sentences |
| A discovery check-in (`sdlc-plan`, headless) | About 300 words: only what CD hasn't already decided, one line per assumption and per choice |
| An end-of-turn summary | About 150 words |
| An approval brief: a spec's, or a plan's in a headless run | About 450 words |
| A plan's approval brief in an interactive run (the post-planning report) | About 550 words |
| An approval request | About 300 words before the steps done by hand, which are given in full |
| A completion report | About 650 words, and What you need to do and Commits come on top |
| A PR description, above its dropdowns | About 450 words for code, 350 for a plan or spec (450 for a plan whose brief is a post-planning report) |
| An issue body, above its dropdown | About 200 words |
| An improvement proposal | About 100 words: the change, why (with its evidence) and the expected effect, a line or two each |

## Status Blocks

Skills print status blocks (gates, review checklists, scores) as proof that a step ran. **On the happy path a block is one line. The full block appears only when a check fails or CD must act.** Each skill defines both forms; print one, never both.

A soft gate (FAR, FACTS) that passes prints its line and the run continues; CD can still stop it. When it fails, show the scores and wait for CD.

Before a findings table, one plain sentence says what it means for CD: how many findings, how many get fixed now, and which need CD's decision.

## GitHub Bodies

CD reads an issue, a pull request or a comment as a CTO reads a report from people whose daily work they don't see (CD, 2026-12-22): what's going on, why it matters and what they're approving, then the detail when they come back to understand something. So every body a session or a tool writes on GitHub has two parts.

**On top, the view from ten feet.** What happened or what's wrong, why it matters, what changes, what CD is approving or must do, the risk, and what nobody has checked.
- **Short, not thin.** Enough detail to judge by, in plain sentences: "the export stops at 1,000 rows, so a large customer's file is missing orders" and not "fixes an export bug".
- **What and why, not how.** Say what a thing is, not what it's called in the code. File names, commands, commits and finding numbers stay out, unless CD has to use one: a command to run, a PR to open, a file to look at.
- **Nothing CD must act on or know to decide sits in a dropdown:** a decision, an open finding, a check that failed or didn't run, an exception to a rule.

**In a dropdown, the record:** what happened, why, how and when. The approach, the files, the evidence, the choices weighed and the dates, for a reviewer now and for CD in six months. It's complete, not short: a detail taken off the top moves here, and is never dropped.

**Sections are real headings,** so CD finds one at a glance: `##` on top, `###` inside the dropdown. A comment with sections opens with a `##` title, and its sections are `###`. Bold never marks a section: "**Risk:** Low…" is a `## Risk` heading with "Low…" under it. It's fine for a status line above the sections, a labelled line or list item inside one, or the lead sentence of a notice too short to have any. A terminal is the exception: a Completion Report keeps bold labels, which read better there.

**Follow-ups each get a divider and a small heading,** wherever a body lists them (CD, 2026-12-23): `[sdlc-root]/templates/pr_description_template.md` § Code PR has the form.

**A stage whose caller posts its text** (a headless run with an output schema, such as the software factory's) writes each field as its skill and schema say, with no headings or dropdown of its own. The caller builds both.

**The dropdown** needs its blank lines, or GitHub shows the Markdown raw:

```markdown
<details>
<summary>Details: what happened, why, how and when</summary>

### What happened
...

</details>
```

| Body | On top | In the dropdown |
|---|---|---|
| Pull request | `[sdlc-root]/templates/pr_description_template.md` | The same template |
| Issue | What's going on, Why it matters, What I'd propose, and What you need to do when CD has something to do or decide | Evidence, Likely cause, What happened (with dates), How it would be fixed: those there is something true to say about |
| Checkpoint comment or issue (`github-provenance` bundle) | `[sdlc-root]/process/github-checkpoints.md` § Comment Templates | The same templates |
| Any other comment | The answer first. Headings only when it has sections | Whatever is left past about six lines |

**Before renaming a heading or a label that a tool posts,** search for what reads it. Scripts find some bodies' parts by their words, and older bodies keep the old ones.

## Approval Briefs

CD approves a spec or a plan from its **Approval Brief**, a section at the top of the document. It is written for CD in the shape of the plan variant of `[sdlc-root]/templates/pr_description_template.md`. The rest of the document stays the agents' contract, so approving the brief must never approve something CD didn't see.

**CD sees the brief verbatim, then the document's path, in a message that ends the turn.** The manager never summarizes the document in its place. CD's reply is the approval or the change request. This is the one approval asked for without `AskUserQuestion`: a pending question can lose text shown in the same turn.

When the approval happens through a pull request, the brief is the PR description. A caller that opens the PR (the software factory) publishes the committed brief as it stands, so a headless run returns no copy of it. The committed brief has no dropdown, because CD also reads it in a terminal. That's why its how, How it works and Learn the change, comes last: a session that opens the PR puts everything from How it works on in the PR's dropdown. A headless plan run that stops at its review cap with critical or major findings open writes its brief too, naming those findings under Review focus, so CD reads what the plan proposes beside them.

**A plan's brief in an interactive run is the post-planning report.** It is what CD reads when planning ends, shaped like the Completion Report CD reads when execution ends, and it adds these to the plan variant, in about 550 words:
- **A title line** first, under the section heading: `**[deliverable ID] plan, for your approval:** [what it will build, in plain words]`.
- **What you need to do** [≤50], before The problem, and only actions: what CD must supply before execution can start (an account, an API key, data, access, a prerequisite deliverable that has no plan or isn't Complete), and what execution will stop to ask CD for (each production gate, and any decision left until then). A decision CD makes by approving goes under What you're approving. Left out when empty.
- **The phases** [≤70], after What you're approving: one line per phase, in order, with what it delivers, about how many files it touches, and the phase it waits on when that isn't the one before. A production gate gets its own line: what it does to production, and that it waits for CD.
- **Review focus** also names the assumptions the plan rests on: each one, how execution will check it (or that nothing will), and what changes if it's wrong.
- **Learn the change** keeps only its Concepts, and is left out when there are none. The files in reading order wait for the Completion Report, when they exist.

A spec's brief, and a plan's in a headless run, are the plan variant alone, in about 450 words: a headless caller such as the software factory publishes it as the PR description.

<!-- MIRROR-SOURCE-START: approval-brief -->
**Approval Brief procedure.** The document's writing agent writes the brief once the document is final (after review, for a plan). The manager never writes it, except a WORDING fix CD asked for during spec approval.

1. **Dispatch the writing agent** to fill the document's `## Approval Brief` section with `Edit`, changing nothing else in the file. It fills the template's `###` headings, keeping them at level 3 and adding neither of the template's dropdowns (`<details>`) nor What happened, as the plan variant of `[sdlc-root]/templates/pr_description_template.md` describes each section, plus a plan's additions in an interactive run (`[sdlc-root]/process/writing-for-cd.md` § Approval Briefs): plain language, from the document as it now stands, in about 450 words, or 550 for a plan's brief in an interactive run. A headless run writes a plan's brief as the plan variant alone: the agent deletes the title line and the What you need to do and The phases headings, leaves the assumptions out of Review focus, and gives Learn the change its Files line. Every decision the document leaves to CD goes under What you're approving: a table CD approves, a `USER DECISION NEEDED`, or scope beyond what was asked for or approved. For a plan, pass it the review round count, the number of open minor findings and the findings whose fixes changed the plan, for the brief's Review line.
2. **Dispatch a fresh reader** in the foreground: a new subagent given only the document's path, told to read the brief first and then the rest. It reports whether someone who didn't watch the work could explain the problem, the change, the choices, the risks and the evidence from the brief alone, and, for a plan's brief in an interactive run, what CD must do and the order of the work; any statement the document doesn't support; and any decision left to CD that the brief leaves out. Send its findings to the writing agent to fix. One pass, not a loop.
3. **Count the words:** `awk '/^## Approval Brief/{f=1;next} /^## /{f=0} f' <document path> | wc -w`. If the brief runs well past its budget (over about 600 words, or 700 for a plan's brief in an interactive run), send it back to the writing agent once to cut.
<!-- MIRROR-SOURCE-END: approval-brief -->

## Approval Requests

CD opens an approval request cold: from a notification, days after approving the plan, on a page that shows nothing else. **Someone who has never opened the plan can say what the work is for, what approving does and what they have to do.** A request that names a plan file, a commit and a digest fails that, however exact it is.

It takes the shape of a PR description, in this order, each part left out when there is nothing true to say:

1. **The title is the work's name:** the PR's or deliverable's title and link. Never the step's own title alone: as the biggest text on the page it reads as the name of the PR.
2. **Which step this is, who does it, and what approving does,** in the next line: "**Step 1 of 3, done by you: the backup is taken.** Approving only records that you've done it." Approving starts something, deploys, or only records that something was done by hand.
3. **Whether CD has work to do,** in the line after it: "There is work to do before you approve", "check this first", or "approve or reject, nothing else". When the runner doesn't do the step, the title says whose work it is ("Work for you on …", or the operator's or a session's: `[sdlc-root]/process/production-gates.md` § Who Does a Gate's Steps) and What you need to do comes right after this, ahead of the problem and the risk: at the end, it reads as one more thing to approve.
4. **The problem** and **What changes for users:** the Approval Brief's own words, or the finished PR's.
5. **What you're approving:** the decision in plain words, then exactly what runs or goes live, each operation described before it's named. Everything that goes live is listed, other work that comes with it included.
6. **Risk:** what changes in production, what happens if it fails, and how it's undone.
7. **What you need to do:** what to check first, the steps with commands that can be copied as they are (whole, never "see Appendix A"), what to post back, where to approve, and what happens after a yes and after a no.
8. **The record,** last and collapsed: commit, plan path, digest, operation names in full.

**A result says the same in reverse:** the work's name, which step ended and how, in words, and what comes next. A one-line notice names the step in words too ("**Step 1 of 3 in production is done:** the backup is taken"), since "G1 done" means nothing outside the plan.

**A tool that writes requests never lets wording block one.** When the readable text can't be built, it posts a plain one.

## Completion Reports

The execution skills end with a Completion Report, shaped by the block below.

<!-- MIRROR-SOURCE-START: completion-report -->
**Completion Report.** The report is the code variant of `[sdlc-root]/templates/pr_description_template.md`: the same sections in the same order, with bold labels instead of headings and nothing in a dropdown (it's read in a terminal), What was built in place of What you're approving, What you need to do first and Commits last. It has no What happened: the result doc tells that. About 650 words, not counting What you need to do and Commits. Read the template's section rules and its Risk Tiers, with the project's always-high areas, before writing it. The result doc keeps the full record of every file, test and finding.

```
# [deliverable ID] done: [what was built, in plain words]

**What you need to do**
- [a step outside the code: deploy, migration, environment variable, account, API key]
- [ ] [a smoke test: what to do in the app, and what to check]

[The whole change in one plain paragraph, for someone who hasn't read the issue: what was wrong, what this does about it, and what it means for people.]

**The problem**
[What prompted this, and the symptom a user saw, in 1–2 sentences.]

**What changes for users**
- **[title]** ([major | minor]): [what changes, in the user's terms, and why] — or: Nothing visible.

**What was built**
1. **[the behavior now in the code]** [the alternative it rejects, only where one was weighed]

**Deviations from the approved plan**
- [what changed from the plan, and why] — or: None.

**Scope**
- Tackled: [what this did]
- Not tackled: [what was deliberately skipped or left incomplete, and why]
- Add-ons: [each small fix beyond the plan, its files, and how it was verified]
- Follow-ups: [each Follow-Up Item as `F1: title`; checked ones are filed as issues where the project does that]

**Scope integrity:** No tests or CI checks weakened; touched only the planned files. — or each exception with its reason.

**Risk:** [Low | Medium | High], [why]. [The top 1–3 risks.] Undo: [how].

**Review focus**
- [where CD should look first, and why]
- [each critical or major finding CD directed past the review cap: severity, finding, CD's direction]
- [N] open minor findings, listed in the result doc

**How it was verified**
[N verified, N failed, N needs a look, N not tested.]
- Failed: [the check that didn't pass, and what that means]
- Needs a look: [what the plan asked for that wasn't measured, and what to check]
- Not tested: [the check, why it couldn't run, and what covers it instead]
- Verified: `[command]`: [the result, with counts]
- Verified: [a UI check and what it showed]

**Under the hood**
- **[title]** ([major | minor]): [what changes that no user sees but a reviewer should know, and why]

**How it works**
[The approach and how the pieces fit, in a short paragraph.]
Where it fits: `[module]` (changed) → `[module]` (new) → `[module]`

**Learn the change**
- Files, in reading order: `path`: [its role in this change]; `path`: [role]
- Concepts: **[term]**: [plain definition]

**Commits**
- `{short-sha}` {commit title}
- Full record: `[the result doc's final path]`
```

- **Always present:** the summary paragraph, The problem, What changes for users, What was built, Deviations (`None.` when there were none), Scope's Tackled line, Scope integrity, Risk, Review focus, How it was verified, How it works, Learn the change's Files line, and Commits. **Left out when empty:** What you need to do, Under the hood, Not tackled, Deferred, a Review focus finding line with nothing to list, a How it was verified state with nothing in it (and its count), Where it fits (a change in one place), and Concepts.
- **Gaps first.** How it was verified lists what failed, what needs a look and what wasn't tested before what was verified, so CD sees how far the evidence goes before the evidence.
- **What you need to do comes first,** because it is what CD acts on. It holds the deployment guide (manual deploy steps, environment variables, migrations, database changes, account setup) as bullets, and smoke tests as checkboxes. A change users can see always gets at least one smoke test. Smoke tests are user-facing actions: "Open the app and navigate to X", "Try creating a Y", "Check that Z appears on the dashboard". They are things you do in the running application, not CLI commands, unless the deliverable is CLI or terminal tooling.
- **A skipped phase** goes under Deviations, with its reason.
- **Evidence, not claims.** How it was verified shows this session's commands and results. Scope integrity comes from the POST-GATE file-deviation log and `git diff --stat` of the work over test and CI paths: a deleted, skipped or loosened test or check is an exception, with its reason.
- **Commits:** one line per commit made during execution.
- **A pull request** carrying the work uses these sections in the template's PR form (headings, What you're approving, the how and the agent record in dropdowns, no What you need to do or Commits), and passes the template's fresh-reader check before it opens.
- **Headless run with a caller schema:** the sections fill the schema's PR-description fields instead of being printed.
<!-- MIRROR-SOURCE-END: completion-report -->

## Mirrored Blocks

The skills carry verbatim copies of this doc's two procedures, so skipping this file doesn't skip them.

| Block | Source section id | Mirrored in |
|-------|-------------------|-------------|
| Approval Brief procedure | `approval-brief` | `sdlc-plan` (steps 2a, 5b), `sdlc-lite-plan` (step 4a) |
| Completion Report | `completion-report` | `sdlc-execute`, `sdlc-lite-execute` (step 5) |

**Markers.** Each source block is wrapped in `MIRROR-SOURCE-START` / `MIRROR-SOURCE-END` markers carrying its id. Each copy in a skill is wrapped in `MIRROR-START` / `MIRROR-END` markers naming this file and the id. The lines between the markers must be identical; any difference is a drift finding. Edit a block here, then re-copy it into every skill that carries it. Site-specific lines (which document, headless, step references) go outside the markers. Marker conventions: `[sdlc-root]/process/project-section-markers.md` § MIRROR Markers.

## Integration

- **Stated for every session:** `CLAUDE-SDLC.md` § Writing for CD, and the approval-by-reply exception in § Use AskUserQuestion for All Questions
- **Approval briefs:** § Approval Briefs, mirrored into `sdlc-plan` steps 2a and 5b and `sdlc-lite-plan` step 4a, and presented in `sdlc-plan` steps 3 and 6 and `sdlc-lite-plan` step 5; the Approval Brief section of `[sdlc-root]/templates/spec_template.md`, `planning_template.md` and `sdlc_lite_plan_template.md`
- **Approval requests:** § Approval Requests; a gate's fields in `[sdlc-root]/process/production-gates.md` § The Gate Section; the software factory's requests, results and release PRs (`[sdlc-root]/process/factory.md` D4 rules 5 and 13)
- **Completion reports:** § Completion Reports, mirrored into `sdlc-execute` and `sdlc-lite-execute` step 5
- **Discovery check-in:** `sdlc-plan`, before step 2; `[sdlc-root]/process/headless-mode.md` § The Rule
- **GitHub bodies:** § GitHub Bodies; PR descriptions in `[sdlc-root]/templates/pr_description_template.md`, checkpoint comments and issue bodies in `[sdlc-root]/process/github-checkpoints.md` § Comment Templates, and what `sdlc-manage-github` files or posts
- **Status blocks with a one-line form:** VERIFICATION-GATE and the FACTS gate (`sdlc-plan`, `sdlc-lite-plan`; also `[sdlc-root]/process/input-quality-gates.md`); DISCOVERY-GATE and the FAR gate (`sdlc-plan`); PRE-GATE and POST-GATE (`sdlc-execute`, `sdlc-lite-execute`, which print REVIEW-GATE as one line); the review-round line (`[sdlc-root]/process/review-fix-loop.md` Step A)
- **Findings tables:** `[sdlc-root]/process/finding-classification.md` § Classification Table
- **Headless runs:** `[sdlc-root]/process/headless-mode.md` § Ending a Headless Run
