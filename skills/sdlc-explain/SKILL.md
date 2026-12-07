---
name: sdlc-explain
description: >
  Explain a subject — an SDLC deliverable (spec, plan, result, idea brief, incident doc, audit, review),
  a module, a tradeoff, or an incident — like CD knows nothing about it. By default, in plain words through
  one everyday comparison that carries the problem and the fix (the cook who grabs the first jar labelled
  "salt"), then an offer of a picture; on request, a self-contained HTML picture explainer in the eli5
  picture-book style (big question, numbered line-art pictures, one accent colour, few words). Every claim
  is verified against the artifact or the code first. The eli5 command.
  Triggers on "/sdlc-explain", "/eli5 [topic]", "eli5", "/sdlc-render", "render this as HTML",
  "explain like I know nothing about this", "explain it simply", "picture explainer", "draw it", and
  explainer-shaped questions such as "how does this module work", "why did we make this tradeoff",
  "what caused this incident".
  Do NOT use for a paced, comprehensive, conversational read of an artifact before a gate — use sdlc-walkthru.
  Do NOT use for interactive tools, prototypes, or playgrounds — those are exploration artifacts, built directly.
  Do NOT use for editing markdown content — the MD file is the source of truth.
  Do NOT use for a question one paragraph settles — just answer it.
---

# Explain (eli5)

Explain one subject so that someone who knows nothing about it can say the core idea back, and the fix or the choice too, after one read. **Words first:** one everyday comparison, in a few plain bullets, then an offer of a picture. **The picture on request:** an HTML picture explainer in the eli5 picture-book style. Comprehension is the deliverable; the markdown, the code and the decision record remain the sources of truth.

**Argument:** `$ARGUMENTS` — the subject. A deliverable path or reference ("the spec", "D5 plan"), a question ("how does the ranking module work", "why did we pick SSE over websockets", "what caused the 03-14 outage"), or a module path. If the invoking context just wrote the artifact, no argument is needed. Words in it such as "draw", "picture", "visual", "diagram" or `--picture` ask for the picture straight away.

**Why this shape:** CD reads these at the end of a long day of screens, and jargon is what makes them hard. A good everyday comparison makes the core issue *and* the fix obvious at once: "Python is a cook who takes the first jar labelled salt; the project's own shelf is checked first; so nobody may put a new jar on that shelf with a pantry label" taught the `sys.path` guard where three precise paragraphs had not. A picture helps some subjects and not others, so it is offered, not forced. The picture's spine is Thariq Shihipar's `eli5` plugin (`anthropics/claude-plugins-community`): "explain like I'm someone who knows nothing about this topic, using an HTML artifact with big pictures and few words", in the look Claude gives it (`references/picture-style.md`). This skill adds subject resolution against the project's artifacts and code, verify-before-explain, and the comparison. `sdlc-walkthru` owns the comprehensive, paced read, so an explainer does not need to be faithful to the document; it needs to be *understood*.

<!-- MIRROR-START: headless-mode.md#headless-stop-rule -->
**Headless runs (no person present).** This run is headless if the caller's prompt or appended system prompt has a line starting `SDLC headless mode:`, or if no ask-the-user tool (`AskUserQuestion`, or the harness's equivalent such as OpenCode's `question`) can be used — none is available or loadable, or a call to it is denied without an answer. A dispatched subagent is never headless itself; in a headless run the orchestrator tells each subagent so, and the limits below bind it too. In a headless run, every point in this skill that asks CD something the next step depends on, waits for CD's approval, or escalates to CD **stops the run there**: save the work so far, return the questions, the document or action plan awaiting approval, or the open-findings table as the run's result (in the caller's output schema if it passed one), and end the turn normally — a stop is a result, not an error. A missing precondition the caller must fix ends the run with status `failed` and the reason. Never guess an answer, take a default for a decision CD owns, approve your own work, or skip the gate. List questions the next step does not depend on in the result instead of stopping. Take the no path on optional offers. Cause no side effect outside the working tree — no push, post, comment, label, publish, external send, or live-system change — unless the caller's prompt names it; list those actions in the result. Two exceptions stand: the skill's own knowledge-layer updates count as local work, even when an adapter writes them to its memory store (a subagent's own memory-store writes don't), and the External Review Gate may send to a hosted provider the project has durably authorized (`[sdlc-root]/process/external-review-gate.md` § Data egress). Reads are fine. A question the prompt or thread already answers is not a gate. Full rule and result format: `[sdlc-root]/process/headless-mode.md`.
<!-- MIRROR-END: headless-mode.md#headless-stop-rule -->

## When This Applies

**Post-skill mode (opt-in):** After a skill writes a deliverable to `docs/current_work/`, it offers an explainer or a walkthrough. When CD accepts the explainer, explain the deliverable's one thing in words (steps 1–5) and offer the picture; a picture CD asks for uses the document type's storyboard defaults. This mode runs only on CD's acceptance, never unprompted.

**Manual mode (user-invoked):** CD invokes `/sdlc-explain <subject>`, `/eli5 <subject>`, or asks an explainer-shaped question. No scoping Q&A: an explainer is one shot. The only question ever asked is a disambiguation when the subject could be two things.

Signs this skill is NOT appropriate:
- CD needs every load-bearing decision surfaced and wants to question and correct as they go → `sdlc-walkthru`
- CD needs to *manipulate* a mechanism (sliders, worked numbers, drag-to-prioritise) → an interactive exploration artifact, built directly per `sdlc-idea` / `sdlc-plan`
- The markdown itself needs changing → edit the MD file
- A paragraph answers it → answer it

## Visual Doctrine

A picture follows the framework's visual doctrine — **big pictures, few words** — defined once in `[sdlc-root]/process/html-rendering.md` § "Visual Doctrine: Big Pictures, Few Words", drawn in the picture-book style of `references/picture-style.md`.

## Workflow

```
RESOLVE SUBJECT → VERIFY → FIND THE ONE THING → PICK THE COMPARISON → SAY IT (words) → OFFER THE PICTURE
                                                          picture asked for → STORYBOARD → DRAW → WRITE → OPEN → REPORT
```

This is a direct-action skill. It does not dispatch agents: CC reads the sources and explains itself.

## Preconditions

- A subject that can be grounded in something real: a deliverable under `docs/`, code in the repository, a decision record, an incident doc, or the knowledge layer. A general concept ("how does DNS work") is allowed; ground it in the project's own stack wherever the project touches it.
- For a picture: `references/picture-style.md`.

## Steps

### 1. Resolve the subject

| Subject shape | Where the truth lives |
|---------------|------------------------|
| A deliverable path or reference | Resolve via `docs/_index.md` and `docs/current_work/`; read the whole artifact plus anything it cites (feasibility doc, decision log). Detect the document type from the path (`specs/` → spec, `planning/` → plan, `results/` → result, `ideas/*_idea-brief` → exploration, `ideas/*_handoff` → handoff, `audits/` → report, `incidents/` → incident, `docs/reference/` → reference, `docs/reviews/` → review; `sdlc-lite/` by `_plan` / `_result` suffix). |
| "how does this module / feature work" | The code itself — entry points, the main data path, the boundaries. Use LSP go-to-definition and find-references where available. |
| "why did we make this tradeoff / decision" | Specs and plans in `docs/current_work/` (Prior context tables, feasibility docs, decision logs), ADRs per `[sdlc-root]/process/adr-practice.md`, standing principles — consult `[sdlc-root]/knowledge/agent-context-map.yaml` for where they live — and `[sdlc-root]/process/sdlc_changelog.md`. For code whose reason none of those record, read `[sdlc-root]/knowledge/architecture/investigation-report-format.yaml` § explaining_why: start from the commits and pull requests behind the lines, and keep what a source states apart from what you infer. Explain only what a source states: show competing explanations as competing, an unrecorded reason as "not recorded", leave inferences and the before-a-change ending out, and name the sources searched, empty ones included. |
| "what caused this incident" | The incident doc in `docs/current_work/incidents/`, the fixing commits, and the code paths the timeline names. |

If the subject is ambiguous (two modules match, the "tradeoff" could be one of three), ask one question with `AskUserQuestion` per `[sdlc-root]/process/collaboration_model.md` § Tool Rule — never guess a subject and explain the wrong thing well.

### 2. Verify before explaining

Follow the Code Verification Rule in the project's CLAUDE.md for anything that touches code behaviour, and note where each claim comes from. For a deliverable, the artifact is the source for *what was decided*; the code is the source for *what is true today*. If they disagree, explain today's truth and flag the drift. Never silently fix either. Keep a running list of sources (file paths, artifact sections, commits).

A comparison or a picture that is wrong is worse than a paragraph that is right: both are believed more than prose.

### 3. Find the one thing

Write the single sentence the reader must retain even if they forget everything else. Twelve words or fewer. For a deliverable, it is usually the decision the artifact exists to make; for a problem, it is the problem and its fix together. If you cannot write it, you do not understand the subject yet — go back to step 2.

### 4. Pick the comparison

One everyday scene a tired reader already knows (a kitchen, a post office, a library, a shop, a school), in which:

- **every part that matters has a counterpart** (the cook = Python, the jars = modules, the front shelf = the project's folder);
- **the problem happens naturally** (a jar of sugar labelled "salt" on the front shelf gets used in every recipe);
- **the fix makes sense there too** (no new jar on the front shelf may copy a pantry label; the jars already there are left alone).

Let the subject's shape choose the scene: an order of lookup → which jar the cook grabs first; things passing between parts → a post office; a cache → a note on the desk instead of a trip to the archive; a queue → a ticket line. One scene, held all the way through; never two. The test: CD could retell the problem and the fix using only the comparison. If it misleads on something that matters, change it, or name where it stops being true in one line.

Not every subject needs a comparison. When the subject is already concrete and everyday, plain words alone do the job; skip to step 5 without one.

### 5. Say it in words (the default)

Write it in the conversation, as simple bullets under one short heading:

- **The scene** (2–4 bullets): set up the comparison, naming each real part as you meet it ("Think of Python as a cook…").
- **What goes wrong**, or **what happens**, for a how-does-it-work subject (1–2 bullets).
- **The fix**, or **the choice and what it costs** (1–3 bullets): what we do, in the comparison's terms, and what is left alone.
- **In real terms** (only for real names the bullets haven't already tied to the scene): at most five lines, "the front shelf = `api/`".
- **The offer:** one closing line asking whether CD wants this as a picture, unless CD already asked for one.

Budget: 150 words before "In real terms". Plain words: a real name appears only when CD needs it to act or to find the thing, and the first time it appears, the comparison or a few words explain it. No acronyms the comparison hasn't explained, no internal labels without a gloss.

If the invocation asked for the picture, still say it in words first (it is the picture's script), then build the picture.

### 6. Storyboard (picture only)

Plan before drawing. Budgets are the design, not a constraint on it:

| Budget | Limit |
|--------|-------|
| Pictures | 3 minimum, 8 maximum (a many-phase plan may go to 12, grouped into chapters with a one-line chapter title each) |
| Words per picture (heading + caption + labels outside the SVG) | ≤ 40 |
| Words in the whole explainer, title and lead included, excluding the footer | ≤ 30 × picture count — the binding limit |
| Paragraphs | 0 — the lead and captions only |

The total is what binds; the per-picture figure is a ceiling. At three pictures the whole page has 90 words, so keep the title, lead and headings short. If the content does not fit, add a picture or a real value; never add words. If it needs more than the maximum, the subject is two subjects — split it and say so.

The pictures draw the comparison from step 4: its characters, with the real names small beneath them. Order pictures the way a newcomer's questions arrive, not the way the document is laid out: **what are the parts → what starts it → what happens next → what breaks, or what we chose instead → so what.** The headings alone should tell the story. In post-skill mode, start from the document type's storyboard defaults in `[sdlc-root]/process/html-rendering.md` § Document-Type Storyboards, then bend them to the artifact's actual story. Pick a picture type per beat:

| Beat | Picture |
|------|---------|
| What are the parts | The cast — each part as its character, where it lives, how they connect |
| What flows through it | Flow — characters and arrows: solid for now, dashed for later or timed, accent two-headed for always-open |
| What happens inside | Zoom — one character opened up |
| What we chose instead | Tradeoff — options side by side, the chosen one in the accent colour, one gain and one cost each |
| What went wrong (incidents) | Timeline — discovery → cause → fix, the failing edge in red |
| Before and after (results) | Two-column pair with the change named |
| What is still open | Decision card — the question, the options, who decides |

Use real names from the artifact or code and real numbers from the logs or results, under the characters: "the notebook (Firestore)", "0 / 5 players". **Open decisions and `USER DECISION NEEDED` markers always get a picture** — an explainer that hides an open decision is worse than no explainer.

### 7. Draw (picture only)

- **The picture-book style** of `references/picture-style.md`: a question as the title, a one-or-two-sentence lead, numbered steps with one-line headings, white rounded cards of line art in one accent colour, one-line captions.
- **Inline SVG only.** No `<img>`, no Mermaid, no external CSS, fonts or JS.
- **Big.** One picture per screen: each card spans the column, and the heading, card and caption fit a laptop screen without scrolling. Labels 18px or larger.
- **Gloss inside the picture.** A term a newcomer would not know gets a few plain words beside it. No glossary section, no footnotes.
- **Sequence.** Steps stack vertically in storyboard order. An optional prev/next stepper is the only JavaScript permitted.
- **Audience is not "dumb", it is new to this.** Engineers get the same explainer as anyone else; eli5 removes jargon, not rigour. If CD names an audience ("explain this for leadership"), it changes which beat leads and what the *so what* picture shows — not the budget, not the style.

### 8. Write, open, report (picture only)

- **Path.** For a deliverable subject, alongside the markdown with the same base name: `d01_feature_spec.md` → `d01_feature_spec.html` (a named audience appends a suffix: `_leadership`). For a question or module subject, `docs/current_work/explainers/{slug}.html`, creating the directory if needed, where the slug is a short form of the one thing.
- **Staleness.** If an HTML already exists at the target path, this is a regeneration: the footer shows "Updated" alongside the original generation date. See `[sdlc-root]/process/html-rendering.md` § Output Conventions for when a regeneration is owed.
- **Footer.** Generation timestamp, "Generated by sdlc-explain", and the sources consulted (file paths, artifact sections, commit SHAs). The footer is exempt from the word budget.
- **Open it:** `open <path>`.
- **Report in two lines:** the path, and the one thing. Add a third line only if verification found drift between a record and the code. In post-skill mode, one line confirming the HTML was written is enough.

## Output

By default, a short plain-words explanation in the conversation, built on one everyday comparison, ending with an offer of the picture. On request, one self-contained HTML file in the picture-book style, inline SVG only, with a footer listing every source consulted. Deliverable pictures live beside their markdown; question pictures live in `docs/current_work/explainers/`. Explainers are working artifacts, not deliverables — never catalogued in `docs/_index.md`. An explainer informs an approval gate but is never approved *against*: the markdown is what gets approved.

## Validation Criteria

Before answering in words, check:

1. Every claim traces to a source you read in step 2.
2. The comparison carries the problem and the fix (or the parts and what happens): CD could retell both with it alone.
3. 150 words or fewer before "In real terms"; every real name is glossed where it first appears; one scene, never two.

Before reporting a picture, also check:

4. Every claim in every picture traces to a source listed in the footer.
5. Word counts are within budget — count them, do not estimate; the total binds.
6. Every picture is inline SVG in the picture-book style; the file has no external references.
7. Read it cold: the headings alone tell the story, a reader with no context could say the one thing back after one pass, and every open decision in the source has a picture.

## Red Flags

| Thought | Reality |
|---------|---------|
| "I'll build the HTML straight away" | Words first. A picture is offered, or built when CD asks for one. Many subjects are clear in five bullets. |
| "I know how this works — I'll explain it from memory" | Verify-then-explain. A comparison or a picture is believed more than prose, so a wrong one does more damage. Read the code, step through real values. |
| "It's only an analogy, it doesn't need to be exact" | Every counterpart must map to something real, and the problem and fix must happen in the scene the way they happen in the code. A comparison that misleads where it matters gets changed, or its limit named. |
| "Two comparisons will cover it better" | One scene, held all the way through. Mixing a kitchen with a post office makes CD learn two worlds. |
| "The precise term is clearer" | For the person who already knows it. Name the real thing once, beside its counterpart in the scene, and keep going in plain words. |
| "It needs more words to be accurate" | Add a picture or a real value. The word budget is the design; if the idea does not fit, the storyboard is wrong, not the budget. |
| "I'll transcribe the spec's sections so nothing is lost" | Nothing-lost is the walkthrough's job and the markdown's job. An explainer that mirrors the document is the wall of text it exists to replace. |
| "A bulleted list is basically a picture" | In the picture, it is prose in a costume. Draw the structure the list describes. |
| "I'll add a glossary at the end" | Gloss at the point of use. A glossary is a second document. |
| "Mermaid or a PNG would be faster" | Inline SVG only — self-contained, editable by the next person. |
| "The reader is an engineer, so jargon is fine" | eli5 removes jargon regardless of audience. New to *this* is not the same as new to engineering. |
| "This section has no shape — I'll add a picture anyway" | Decorative pictures are noise. If it cannot be drawn honestly, it gets a caption or nothing. |
| "The record says X, the code does Y — I'll explain the record" | Explain what the code does today, flag the drift. Never silently fix either. |
| "The open decision is awkward to show, I'll leave it to the markdown" | Open decisions always appear. Hiding one behind a lossy explainer is how it gets approved unseen. |
| "I'll pick colours that look better here" | The picture-book palette only. Every explainer looking alike matters more than one file's aesthetics. |

## Integration

- **Depends on:** `references/picture-style.md` (the picture-book style), `[sdlc-root]/process/html-rendering.md` (visual doctrine, document-type storyboards, staleness and sharing conventions), the project's Code Verification Rule (in CLAUDE.md), `docs/_index.md` and `[sdlc-root]/knowledge/agent-context-map.yaml` (subject resolution).
- **Called by:** skills that write deliverables to `docs/current_work/`, when CD accepts their post-write offer (post-skill mode); CD directly (manual mode); `sdlc-walkthru` step 4 when a reader is circling one mechanism.
- **Feeds into:** the invoking skill's approval gate (the explainer, and a picture CD asks for, resolve before the approval question, per `[sdlc-root]/process/html-rendering.md` § Post-Skill Offer), the sharing workflows in that doc's § Sharing; also onboarding and incident review.
- **Uses:** `AskUserQuestion` (ambiguous subject only), LSP where installed, `open`.
- **Complements:** `sdlc-walkthru` — same offer point, different consumption mode: the walkthrough is comprehensive and conversational; the explainer is a lossy comparison, with a picture on request.
- **Does NOT replace:** `sdlc-walkthru` (nothing load-bearing omitted; feeds decisions at the gate), exploration artifacts built in `sdlc-idea` / `sdlc-plan` (interactive tools), `sdlc-debug-incident` (produces the incident record; this explains it), `sdlc-create-reference-doc` (durable reference).
- **DRY notes:** the visual doctrine and the document-type storyboards are defined once in `[sdlc-root]/process/html-rendering.md` and referenced here; the picture-book look lives in `references/picture-style.md`; verification lives in the Code Verification Rule. The only novel content here is subject resolution, the one-thing discipline, the comparison, the word and storyboard budgets, and the beat → picture table.
