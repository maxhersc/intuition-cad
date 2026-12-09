# What makes Cursor valuable, and which of it Intuition CAD can actually have

> **2026-12-09:** `mentions.py`, the Mac app and the pipeline's `amend` are gone (`MCP_ONLY.md`, `PIPELINE_REMOVAL.md`); the product is the local MCP server.

> **2026-10-23:** written in the Fusion era, when a user wrote one brief and
> waited. Items 1, 2 and 7 of Part 4 are built (`revise.py`, `rewind`/`amend`,
> `mentions.py`), and the kernel has replaced the add-in as the owned
> environment. The plan from here, and where it departs from Part 5, is
> `FRONTIER.md` §6.10.

Cursor is worth studying here not because Intuition CAD should look like an IDE, but
because Cursor solved the *same* problem this repo keeps writing sections
about: a language model that is right often enough to be useful and wrong
often enough to be dangerous, driving a real artifact a user cares about.
Cursor's answer was almost never "a better model". It was a set of structural
decisions about where the model sits relative to the artifact, the human, and
the clock.

This document separates those decisions from the features that advertise them,
then says — file by file — what Intuition CAD already has, what it does not, and what
it would cost to close each gap.

**Method.** Web research on Cursor's published architecture and on the 2026
rules/memories/background-agent surface (sources at the bottom), plus a read of
this checkout at `11e7b2c`. Every claim about Intuition CAD below is cited to a line.

---

## Part 1 — The seven things, and why each one works

Most write-ups list Cursor's features. The features are downstream of seven
decisions, and only the decisions transfer.

### 1. The unit of work is a diff against something that already exists

This is the whole thing, and everything else is in service of it. Cursor is not
a code generator; it is a code *editor*. The model is never asked to produce an
artifact from nothing — it is asked to change one, and the thing being changed
is in the prompt.

Why that matters is not convenience. It is that **the existing artifact is a
correctness oracle the model gets for free**. The imports are already right.
The names already agree. The architecture is already decided. A model working
from a blank page has to get all of that right simultaneously and has nothing
to check itself against; a model working from a diff has to get one thing right
and everything else is inherited.

Cursor's own Fast Apply work states this in the sharpest possible form: when
editing a file, *you don't need a draft model — the file you're editing is the
draft*, and most of the output is identical to the input. That is a statement
about speculative decoding, but it is also a statement about the entire product.
The existing artifact is the prior.

### 2. Retrieval over the artifact, so the prompt is never blank and never everything

Cursor indexes the repository — embeddings over files, functions, types,
dependencies — and selects into each request the parts of the codebase relevant
to what you asked. Two failure modes are being avoided at once: a model that
knows nothing about your project (invents boilerplate), and a model handed the
whole project (drowns, and costs a fortune).

The important property is that **relevance is computed, not asked for**. The
user gets `@file` mentions to override it, but the default path requires no
effort from them.

### 3. Verification happens before the human sees anything

The Shadow Workspace is a hidden editor window where the model's proposed edit
is applied and run past the linters and the language server *without touching
what the user is looking at*. When the LSP says `foo is undefined`, that goes
back into a follow-up prompt, and the loop can run several times inside one
user command. By the time a diff is presented, it has already survived the
checks the user would otherwise have had to run.

Two separate wins are bundled here and worth pulling apart:

- **A cheap check placed before an expensive one.** Linting is milliseconds;
  the user's attention is the scarce resource. So is a build.
- **Somewhere safe to be wrong.** The model can fail repeatedly in the shadow
  workspace at zero cost to the artifact. The user's file is never in an
  intermediate state.

### 4. Trust is bought with reversibility and visibility, not with model quality

Cursor's users accept a tool that is wrong regularly, because being wrong is
cheap: the diff is shown hunk by hunk, accept and reject are one keystroke
each, and everything is under version control anyway. **The product's safety
argument is entirely structural.** No claim about accuracy is load-bearing.

This is why Cursor could ship aggressive behaviour early. The blast radius of a
bad suggestion is one rejected diff.

### 5. Latency is a product feature, and it is budgeted separately per surface

Tab completion is sub-second because it has to be — it sits inside the typing
loop. Fast Apply hits ~1000 tok/s via speculative decoding, a 13× speedup, for
the same reason. Agent mode is allowed to take minutes because it sits in a
different loop.

The underlying claim: **the value of an AI tool is roughly iterations per hour,
not quality per iteration.** A tool that is 80% right and lets you try six
times beats one that is 90% right and lets you try once. Cursor spent real
engineering — a custom apply model, speculative decoding, a fork of VS Code —
on making the loop tight, not on making single answers better.

### 6. The user can install durable context without writing code

`.cursor/rules/*.mdc` (markdown + YAML frontmatter: `description`, `globs`,
`alwaysApply`), the legacy `.cursorrules`, and as of 2026 `AGENTS.md` — read
natively, including nested files, more specific paths winning. Plus **memories**,
which Cursor extracts from chats automatically so the user stops re-explaining
themselves; per-project and per-user, promoted to a rules file by hand if the
team should inherit them.

The mechanism that matters is that this is **project-scoped configuration
owned by the user, versioned with the project, and applied without being
asked for**. The alternative — the vendor hardcoding the rules — cannot
express "this repo uses tabs" or "never touch the generated directory".

### 7. Owning the environment is what makes the rest possible

Cursor forked VS Code rather than shipping an extension, and every capability
above depends on it: indexing the whole workspace, applying multi-file diffs
atomically, running a hidden second editor, driving background agents. The
extension-shaped competitors could not follow.

---

## Part 2 — Two differences that change every recommendation

Before mapping: two ways Intuition CAD is *not* Cursor. Ignoring either produces
plausible advice that would make this system worse.

### The inner loop is three orders of magnitude slower

Cursor's Tab loop is ~300 ms. Intuition CAD's agent call is **60–1000 s**, measured
(`CLAUDE.md`, "The loop has to close"), and a Fusion round-trip sits on top of
it. Observed builds take 36–61 minutes and get abandoned before the inspector.

So **every Cursor affordance that assumes cheap iteration must be re-founded on
something in Intuition CAD that is actually cheap.** "Let the user try again" is not
advice here; it costs an hour. The good news is that parametric CAD has
something Cursor would kill for — see the parametric-edit section, which is the
central recommendation in this document.

### The user probably cannot read the diff

Cursor's user is a programmer who reads the diff, which is what makes
accept/reject a real review. Intuition CAD's user describes a part in plain English and
may never have seen the Fusion API.

So the accept/reject surface **cannot be the generated Python**. It has to be
the plan, the parameter table, and the render — artifacts a person who wants a
mug can actually judge. `pipeline.py` already has exactly these three as
first-class objects, which makes this cheaper than it sounds.

---

## Part 3 — The mapping

### 3.1 Editing what exists — **the largest gap in the system**

**Cursor:** every request is a diff against a live artifact.

**Intuition CAD today:** every request is a fresh generation into an empty document,
including the ones that are explicitly edits.

The chain is short and worth reading in order:

- `agents/orchestrator.py:55` correctly triages *"add two holes to that"* and
  *"make it 20 mm taller"* to `start_design`.
- `pipeline.py:2975` `handle_input` then calls `run_pipeline(brief, ...)`,
  passing the brief and nothing else. `history` holds chat turns and never
  crosses into the pipeline.
- `pipeline.py:2887` constructs a brand-new `PipelineContext(brief=...)`. That
  dataclass (`pipeline.py:316`) has fields for the plan, the requirements, the
  build outcome — and no field that could refer to a previous run.
- `pipeline.py:1613` `start_in_clean_document` then moves the run into a **new
  document** because the open one is non-empty.

So *"make it 20 mm taller"* re-derives the requirements from one sentence,
re-plans the part from scratch, re-passes the design gate, and re-builds it in
an empty document — with no access to the plan being amended, the parameters
that were used, or the operations that failed last time. The previous part is
still open in its own tab, untouched, beside a new one that is a different
part that happens to be taller.

This is Cursor's core value proposition inverted. And it is not a small
efficiency loss: it is *the* reason a Intuition CAD session cannot converge. Design is
iterative, each iteration costs 36–61 minutes, and iteration N+1 does not build
on iteration N.

**What to build.** Two layers, and the first is small.

*Layer 1 — carry the design forward.* Give `PipelineContext` a `parent`:
the previous run's plan, requirements, `design_intent`, and run directory. Give
the orchestrator a third tool, `revise_design`, alongside `chat` and
`start_design` — its prompt at `agents/orchestrator.py:55` already lists edit
phrasings under `start_design`, so the triage instinct is right and only the
routing is missing. On `revise_design`:

- skip `stage_requirements` and `stage_plan` in their current form; instead
  hand `designPlannerAgent` the previous plan and the change request, and have
  it emit a **plan delta** — which parameters change, which steps change, what
  the `design_intent` now says.
- do **not** call `start_in_clean_document`. Build into the existing document.
  Note that this inverts that function's whole premise, so it must be an
  explicit branch and not a silent skip; the reasons it exists (the parameter
  collisions, the `MugBody (1)` disambiguation, the chimera geometry in
  `20260728_224517`) all still apply to a *fresh* design and none of them apply
  to a deliberate edit of the design that is open.
- `check_plan` runs on the merged plan, unchanged.

*Layer 2 — the parametric shortcut, which is where the real win is.* See 3.5.

**Effort:** Layer 1 is a plan-delta prompt, an orchestrator tool, and a branch
in `run_pipeline`. Days, not weeks. **Payoff:** the highest in this document.

---

### 3.2 Retrieval over the artifact — Intuition CAD has the index and does not use it as one

**Cursor:** embeddings over the repo; relevant slices selected per request.

**Intuition CAD today:** `llm.format_state_for_prompt` (`llm.py:659`) is genuinely
good — bodies with volumes, bounding boxes, `bbox_fill`, `top_opening_mm2`,
`through_holes`, `max_overhang_deg`, sketches, **parameters with their
expressions**, fillet radii, and the timeline with the middle elided. That is a
richer artifact summary than most codebase indexers produce.

But it is a **whole-artifact summary at fixed granularity**, not an index. It
cannot answer "which feature made this face", "which parameter drives this
dimension", or "what did the fillet step actually select". And because §3.1
starts every run in an empty document, on most runs there is nothing in it to
retrieve from anyway.

The honest framing: **Intuition CAD does not need embeddings.** A Fusion design is a
few dozen named entities with typed relationships — it is a *database*, not a
corpus. Vector search is what you use when you have no schema; here there is
one.

**What to build**, in order of value:

1. **Parameter → feature dependency edges.** Fusion knows which features
   consume which user parameters. Exporting that turns "make it taller" into a
   resolvable query (`height` drives `Extrude1`) instead of a re-plan. This is
   the enabling data for 3.5 and should be built first.
2. **`@`-mentions over design entities.** `/image` (`tui.py:1326`) already
   proves the attachment path works end to end. `@MugBody`, `@Fillet3`,
   `@wall` would let a user say *"make @handle thicker"* — which collapses the
   ambiguity that currently costs a `pause` round-trip at 60–1000 s.
3. **Selection as context.** Whatever the user has selected in Fusion is the
   strongest possible relevance signal, and the bridge can already read it.
   This is Cursor's "the model sees your cursor" with no indexing at all.

---

### 3.3 Verification before the human sees it — Intuition CAD is closest here

**Cursor:** Shadow Workspace + LSP/linter loop.

**Intuition CAD today:** genuinely comparable, and in one respect ahead.

- `llm.check_script` (`llm.py:1186`) is the linter: AST parse, undefined names
  with a did-you-mean, `adsk.core.val_deg` typos, nested-helper double
  conversions, list-for-`ObjectCollection`, properties called as methods,
  members the probed API surface does not have. It runs before Fusion, returns
  a precise correction, and steps aside after `PREFLIGHT_OVERRIDE_AFTER`
  objections so it can never permanently block a build.
- The add-in rolls a failed script back (`fusion_addin/.../:583`), so a failure
  does not leave partial work behind.
- `design_checks.py` is a second verification layer with **no analogue in
  Cursor at all** — arithmetic over the plan and over the built geometry, whose
  blocking findings the harness refuses to overrule. Cursor has nothing that
  checks whether the code is *good*, only whether it *compiles*. This is
  Intuition CAD's genuine advantage and should not be traded away for anything on this
  list.

**The gap is the shadow workspace itself.** Every script runs in the user's
live document. `check_script` catches what is statically wrong; the class of
error it structurally cannot catch is the one this repo has documented most
carefully — the script that **runs clean and does nothing**
(`if f.boundingBox.minPoint.z < body.boundingBox.minPoint.z`, which can never
be true; run `20260728_180258`). Only execution finds those, and execution
currently happens on the artifact.

**What to build.** A scratch document as the builder's shadow workspace. The
mechanism already exists and is already trusted — `start_in_clean_document`
creates documents, `fusion_selftest.py` opens scratch documents and closes them
again. Risky or novel operations run there first; the effect on the timeline is
measured (`llm.timeline_len`, which `_no_progress_scripts` already reads); only
then does the operation go to the real document.

**Cost check, because latency is the constraint:** this doubles Fusion
round-trips but adds **no LLM calls**, and the LLM call is the 60–1000 s term.
A Fusion round-trip is seconds. That is the right trade, and it is the same
trade `check_script` already makes.

### Shadow workspace on the kernel (MAX-52, `shadow.py`)

Built, for the edits that need no model: a rewind change, a picked-face edit and
a hand edit are all `pipeline.run_from(sess, "rewind")`, and `_run_rewind` now
asks `shadow.preview` before it asks `build_rewind`.

- **What it does.** The design is copied into a `kernel_pool` member (one member,
  kept warm, stopped at exit), the changed recipe is built there, and the
  blocking checks are read off the copy. A step that does not build, or a blocking
  finding the change brings, ends the edit: the real design is not asked to do any
  of it (compared byte for byte in `test_kernel_shadow`: state, operation log,
  recipe, plan, edits), and the user gets "Could not make the change: ..." with the
  entry or the finding and its numbers, ending "Checked on a copy of the part
  first, so nothing was changed. The part is back as it was." (the last sentence
  is what `lead_turn` reads to let the lead write another change). Otherwise the
  real design gets the replay it always had and the edit is shown with
  Accept/Reject.
- **The replay is the real one.** `kernel_client.using(member)` aims this
  thread's bridge requests at the copy (`llm` asks `kernel_client.active()`), so
  `pipeline._replay_entries` runs unchanged, every action's guard included.
- **A fork cannot be rewound.** The undo history is the kernel's memory and does
  not travel in the saved copy (`revert` answers "no record of the design that
  early"). So a change in the middle builds the WHOLE changed recipe into a fresh
  document of the copy; an addition at the end replays only the new entries. The
  copy's state before the change is the baseline.
- **What blocks.** `design_checks.check_geometry` blocking findings on the copy
  that the part did not already have (compared with their numbers set aside,
  because a finding quotes the state: "no fillet in the 3-entry timeline" becomes
  "4-entry" when an entry is added; so a standing finding made worse does not
  block), and each acceptance item (`sess.acceptance`) that fails on the copy and
  did not fail before, measured on the copy. Plan-level findings stay reported,
  not blocking, as before. There is no override short of `AI_CAD_SHADOW=0`.
- **When it does not run, it says so and the edit goes ahead as before:** pool
  busy, the copy could not be saved, the copy's kernel crashed (a crash is no
  statement about the edit) or timed out, Fusion (once per process). Only a Stop
  is let through. Switch: `AI_CAD_SHADOW` (`0` off, `1` on); **default on**.
- **Measured** (`tests/test_kernel_shadow.py`, this Mac, FreeCAD 1.1.4, warm copy
  kernel, alternating on/off, 2026-10-28): the shadow adds 0.06 s to a face edit
  and 0.07 s to a rewind from entry 1 on a 3-entry part (whole edit about 1.3 s),
  and 0.37 s and 0.38 s on a 12-entry part (whole edit 2.0 to 2.6 s). The first
  copy of a process starts its kernel: 0.69 s once. A copy kernel stays resident
  between edits (memory, not time). That is why it is on by default; it grows with
  the recipe's length, since the copy rebuilds all of it.
- **Not built.** Agent-written edits (the lead's or the one agent's own scripts,
  `amend`, `run_script`): the model's scripts are not a recipe to replay and the
  loop around them needs its own design. The material is not applied on the copy.
  An edit is not compared afterwards against what the copy said it would make.

---

### 3.4 Accept/reject — **Intuition CAD has no human checkpoint at all**

**Cursor:** diff shown, accept or reject per hunk, undo always available.

**Intuition CAD today:** the user types a brief and waits. The only controls are
`/stop` (`tui.py:1502`) and answering a question an agent chose to ask via
`pause`. The user cannot see the plan before an hour is spent building it,
cannot approve or edit it, and cannot revert the result.

The design gate (`pipeline.py:1500`) is the natural place for this and is
currently **model-only**. `CLAUDE.md` records the outcome precisely: 12 of 12
logged verdicts passed, 11 with zero issues and near-identical wording, because
`designReviewAgent` defaults to the same `NVIDIA_MODEL` as the planner whose
numbers it is judging. `design_checks.check_plan` was added specifically
because the model half has no teeth.

**There is a reviewer available that does not share the planner's weights, and
it is the user.** They know things no check can: that the mug is for someone
with arthritis, that it has to fit a shelf, that the handle looks wrong. They
are already sitting there. And a plan is ~20 lines of English and numbers —
readable by exactly the person who asked for the part, which the generated
Fusion script is not.

**What to build.** After `check_plan` and `designReviewAgent`, show the user
the plan and offer *build / change this / start over*. Three notes on doing it
without wrecking anything:

- **Reuse `ask_user`.** `pipeline.py:711` → `Shell._ask` (`tui.py:1674`) is the
  existing single-input path, and `CLAUDE.md` is emphatic that there is exactly
  one input ever. Do not open a second prompt.
- **`--demo` already pauses for an answer** on purpose, so this surface is
  verifiable the documented way.
- **Default to proceeding on a timeout or an empty answer.** A gate that blocks
  an unattended run is a regression; this is an interrupt, not a checkpoint.

The second half is **revert**. `CLAUDE.md` notes that the GUI records a revert
baseline from the first `state` event — so the baseline already exists and
nothing exposes it. A `/revert` that returns the document to that baseline is
the cheapest trust mechanism on this entire list, and trust is what lets a user
tolerate a tool that is wrong sometimes.

---

### 3.5 Latency — the parametric shortcut Cursor cannot have

This is the most valuable idea in the document, and it comes from taking
Cursor's Fast Apply insight seriously rather than copying its implementation.

Fast Apply says: **for an edit, most of the output is identical to the input,
so do not regenerate it.** Cursor cashes that out as speculative decoding
against the original file, because in a text editor the artifact is text and
the only way to change it is to emit text.

**In parametric CAD the artifact is not text — it is a program with named
inputs, and Fusion will re-execute it for you.** `format_state_for_prompt`
already exports `Parameters: height=95mm, wall=3.5mm, body_dia=85mm` with the
expressions intact (`llm.py:745`). So for a large class of the edits users
actually ask for:

> *"make it 20 mm taller"*

the correct implementation is **one parameter assignment and a recompute**.
No planner call. No design gate. No builder. No 40-step loop. No agent call at
all beyond deciding which parameter to touch — and often not even that, if the
name matches.

That is an hour reduced to a second, and it is available *only* because the
artifact is parametric. It is the single biggest lever in this document.

**What to build:**

1. A fast path in `handle_input` for edits that resolve to a parameter change.
   Resolve the parameter name against the exported table; on an exact or
   unambiguous match, set the expression, recompute, re-render, show it.
2. `design_checks.check_geometry` runs on the result — so the fast path is
   *checked*, not merely fast. This is what keeps it from being a hole in the
   verification story.
3. Fall back to the full pipeline (3.1's revise path) when no parameter
   matches, when the change is topological (*"add a second handle"*), or when
   the check fails.
4. Say which path ran, in the transcript. A user who cannot tell a
   one-second edit from a skipped one will not trust either.

**Prerequisite:** the builder has to actually *use* parameters for this to
work. `CLAUDE.md` records `20260728_213222` adding five parameters and then
hardcoding every millimetre anyway — `poly(s, [(0,0), (43.75,0), ...])` —
which leaves nothing for a parameter edit to move. `geometryAgent` is already
shown `createByString` as the way to keep a feature linked to a parameter, and
`CLAUDE.md` explains it was deliberately not mandated because the builder was
already losing steps to simpler API and closing the loop mattered more.

**That trade should be revisited, because this changes its terms.** Parametric
output was previously a quality nicety; under a parametric fast path it is what
makes every *subsequent* edit free. A build that costs one extra step and makes
the next ten edits cost a second each is a good trade. Mandate it for the
dimensions named in `plan.parameters` — not for everything — and let
`check_script` enforce that those specific values are not written as numeric
literals. Note that `_raw_dimension_values` already rejects numeric literals in
length and angle sinks, so the enforcement machinery is in place.

---

### 3.6 User-owned durable context — the cheapest item here

**Cursor:** `.cursor/rules/*.mdc`, `AGENTS.md`, auto-extracted memories.

**Intuition CAD today:** `agents/design_knowledge.py` is excellent and is **entirely
vendor-owned** — ergonomic clearances, family dimension tables, process rules,
the D1–D9 rubric, `FUNCTIONAL_FIT`, all in the repo, all identical for every
user. A user with a Bambu A1, a 0.4 mm nozzle, a no-supports rule, and a
preference for 3 mm walls has nowhere to put any of it, and re-types it into
every brief or silently gets parts they cannot print.

**Built (MAX-55):** `ATHENA.md` and `ATHENA-answers.md` in the *project folder* (not the working directory), see `project_rules.py`. Answers are remembered from now on, not mined from old logs, and only for standing-preference questions.

**What to build — a `ATHENA.md` in the working directory**, read at startup and
composed into `_brief_block` (`pipeline.py:779`), which already reaches every
stage. Free-form markdown, no schema. That is deliberately the low-tech end of
Cursor's design (`AGENTS.md` rather than `.mdc` frontmatter) because there is
no per-file scoping to express here.

Two rules to get right, both learned from this repo's own record:

- **User rules lose to the family table**, for exactly the reason `CLAUDE.md`
  gives seven times over: the tables came from real objects and inference lost
  every time. A user asserting a 0.3 mm wall must still trip the wall-thickness
  floor. Frame them as constraints and preferences, not as replacements for the
  knowledge.
- **They cannot silence `design_checks`.** The blocking tier exists because the
  model half could be talked out of its findings; a config file that can talk
  it out of them re-opens the hole.

**Memories**, second and smaller: `self_correction_logs/` already holds every
answer the user has given to every `pause`. Re-asking "what material?" every
run when they have said PLA five times is exactly the friction Cursor's
memories remove. Extract answers to recurring questions, show them as defaults,
let them be overridden.

---

### 3.7 Owning the environment — Intuition CAD already made this call

**Cursor:** forked VS Code.

**Intuition CAD:** ships a Fusion add-in (`fusion_addin/ai_CAD_action_runner/`) that
runs arbitrary Python on Fusion's main thread and reads geometry back. That is
the same bet, correctly placed. The bridge can already do everything §3.2–3.5
need: create documents, read selection, walk dependencies, recompute. Nothing
structural is missing — the capabilities just have not been surfaced.

One caution repeated from `CLAUDE.md` because every item above touches the
add-in: **the add-in that runs is the installed copy**, and a stale *running*
add-in produces failures that look like three unrelated agent bugs. Re-run
`install_action_runner_addin.py` and restart the add-in in Fusion after any
change here, and use `fusion_selftest.py` — it is the only check that covers
Fusion's real API surface.

---

## Part 4 — Ranked

Ordered by (value to the user) ÷ (effort), with the constraint that everything
here is judged against one question: **does it make the loop close?** That is
this system's binding problem — 17 of 17 pipeline runs that reached
`geometryAgent` died inside it, and `analysisAgent` has been reached once.

| # | Change | Effort | Why it ranks here |
|---|---|---|---|
| 1 | ~~**Parametric fast path** (3.5)~~ — **BUILT**, see `revise.py` and CLAUDE.md | M | Turns an hour into a second for the commonest edit. Only possible because the artifact is parametric. |
| 2 | **Carry the design forward on a revision** (3.1) | M | Without it there is no second iteration, so nothing converges. Prerequisite for #1's fallback. |
| 3 | ~~**`ATHENA.md`** (3.6)~~ — **BUILT** (MAX-55), see `project_rules.py` | S | Days of work; removes a whole class of unbuildable output. |
| 4 | **`/revert` to the run baseline** (3.4) | S | The baseline already exists. Cheapest trust mechanism available. |
| 5 | **Plan approval at the design gate** (3.4) | S | Adds the only reviewer that does not share the planner's weights. Reuses `ask_user`. |
| 6 | **Parameter → feature dependency export** (3.2) | M | Enabling data for #1; makes "make it taller" resolvable rather than re-planned. |
| 7 | **`@`-mentions over design entities** (3.2) | M | Kills ambiguity that currently costs a 60–1000 s pause round-trip. |
| 8 | **Scratch-document shadow workspace** (3.3) | L | Catches the silent-no-op class nothing else can. No extra LLM calls. |
| 9 | **Mandate parametric expressions for planned dimensions** (3.5) | M | Revisit the documented trade — it changes once #1 exists. |
| 10 | ~~**Answer memory from the logs** (3.6)~~ — **BUILT** in `ATHENA-answers.md`, not mined from the logs | M | Removes repeated questions. Lowest urgency. |

Items 1, 2, 4 and 5 together change the shape of a session from *"describe a
part, wait an hour, get something, start over"* to *"describe a part, approve
the plan, get something, adjust it in seconds, revert if wrong"*. That is
Cursor's actual product, expressed in CAD.

---

## Part 5 — What not to copy

- **Cursor's autocomplete metaphor.** Tab predicts the next edit inside a
  typing loop. There is no typing loop here — the user writes one brief and
  waits. Predicting a user's next design move is a solution to a problem this
  UI does not have.
- **Vector indexing.** A Fusion design is dozens of named entities with typed
  relationships. Embeddings are for corpora without schemas; this has a schema.
  Query it.
- **Showing the user the generated script.** `CLAUDE.md` already records that
  `pipeline.py` printed scripts into the transcript by accident and that
  `tui._on_script` is a deliberate no-op with `-v` as the documented way to see
  one. That decision is right and Cursor is not a counter-example — its users
  read the diff because they are programmers.
- **Background agents.** Cursor's run against a repo, which is cheap to branch
  and merge. Intuition CAD's would run against a single Fusion document on the user's
  machine, which is neither. Two agents on one `fusion_request.json` is the
  exact race `CLAUDE.md` warns about for the add-in directory rename.
- **Speed at the cost of the checks.** `design_checks.py` is the thing Cursor
  does not have — it verifies that the output is *good*, not merely that it
  runs. Every fast path proposed above stays inside it. A fast path that
  skipped `check_geometry` would be the "satisfies the spec and still looks
  machine-made" failure the design section exists to prevent, arriving faster.

---

## Sources

- [How Cursor Serves Billions of AI Code Completions Every Day — ByteByteGo](https://blog.bytebytego.com/p/how-cursor-serves-billions-of-ai)
- [How Cursor built Fast Apply using the Speculative Decoding API — Fireworks AI](https://fireworks.ai/blog/cursor)
- [Problems for 2024-2025 — Cursor (shadow workspace)](https://cursor.com/blog/problems-2024)
- [How Cursor Works Internally — Aditya Rohilla](https://adityarohilla.com/2025/05/08/how-cursor-works-internally/)
- [How Cursor Actually Indexes Your Codebase — Towards Data Science](https://towardsdatascience.com/how-cursor-actually-indexes-your-codebase/)
- [Cursor 2026: Composer, Agent Mode, MCP & Background Agent — DeployHQ](https://www.deployhq.com/guides/cursor)
- [AGENTS.md vs CLAUDE.md vs Cursor Rules vs Copilot (2026) — Codersera](https://codersera.com/blog/agents-md-vs-claude-md-vs-cursor-rules-comparison-2026/)
- [Cursor Rules: Complete .mdc Guide — Vibe Coding Academy](https://www.vibecodingacademy.ai/blog/cursor-rules-complete-guide)
- [Cursor Deep Dive: $29B by Forking VS Code — MMNTM](https://www.mmntm.net/articles/cursor-deep-dive)
