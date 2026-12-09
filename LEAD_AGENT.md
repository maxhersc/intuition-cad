# Lead agent — design note

> **2026-12-09:** The lead agent went with the ten-agent pipeline on 2026-11-29 (`PIPELINE_REMOVAL.md`), `handle_input` with the Mac app on 2026-12-08 (`MCP_ONLY.md`), and Fusion on 2026-11-11.

**Status: implemented** in five commits, in the order of section 6. The
orchestrator is gone; `handle_input` runs the fast path, then `lead_turn`.
Covered by `tests/test_session.py`, `test_run_from.py`, `test_lead.py` and
new sections of `test_ledger.py` and `test_contracts.py`, all with Fusion and
the model faked. **Not yet exercised against a live Fusion or in a full live
run** — see section 7.


Goal: the user talks to one agent about their design. It plans with them,
researches, changes things, and runs the pipeline from any stage with an
instruction. Today `handle_input` runs `try_parametric_edit`, then
`orchestrator_triage` (chat | start_design), then `run_pipeline(brief)` on a
blank `PipelineContext`. The only thing carried between turns is the
`_last_requirements` global.

## 1. What each stage reads and writes

"Standalone" means it can be called on a `PipelineContext` built by something
other than `run_pipeline` without crashing or silently doing less.

| entry point | reads from ctx | writes to ctx | instruction channel today | standalone? |
|---|---|---|---|---|
| `stage_research(ctx, log)` | `brief` | `research`, `reference_image`, `photo_is_researched` | none; the trigger reads the brief | yes. No Fusion. Swallows everything except a cancel. |
| `stage_requested_research(ctx, q, log)` | `research`, `research_spent` | merges into `research`, `research_spent += 1` (the caller appends `research_requests`) | **the question**. This is already a "research with an instruction" entry point. | yes. Capped by `MAX_RESEARCH_REQUESTS` per ctx. |
| `stage_requirements(ctx, log)` | `brief`, `reference_image`, `research`, `research_requests` | `requirements` (after `spec_findings` + `widen_frame`) | none; the brief only | yes, but it cannot *amend* a spec. It always writes one from scratch. |
| `stage_plan(ctx, feedback, log, findings)` | `requirements`, `brief`, `research`, `ref_photo()`, `plan` (only when there is feedback) | `plan` | `feedback`, rendered under **"DESIGN REVIEW REJECTED YOUR PREVIOUS PLAN"** | technically yes. But **it never runs `check_plan`**, so on its own it bypasses the gate. |
| `stage_design_gate(ctx, log)` | `plan`, `requirements`, `brief`, `has_reference_evidence()` | `design_notes`; may rewrite `plan` via `stage_plan` | none (it is a check) | yes. `log` is **required**, because it calls `log(...)` unconditionally. |
| `_build_geometry_with_replan(ctx, log)` | everything below | `stage` directly (goes back to plan/gate on `unknown_action`) | none | yes, given a gated plan. |
| `build_and_review(agent, ctx, phase, log)` | via `run_builder` / `stage_analysis` / `stage_critique` | `build_outcome`, `attempts`, `state` | escalation answer becomes `["User guidance: …"]` | yes. May block on `ask_user`. |
| `run_builder(agent, ctx, phase, critique, log, max_steps)` | `plan`, `requirements`, `research`, `design_notes`, `build_outcome`, **`state` (not refreshed on entry)**, the `_spend` global | `build_outcome`, `attempts`, `state` | **`critique`**, rendered as "FIX EXACTLY THESE"; build_and_review already uses it for user guidance | yes, if `refresh_state()` runs first. |
| `stage_analysis(ctx, phase, log, attempt)` | refreshes `state` itself, then `plan`, `requirements`, `build_outcome` | nothing (returns the verdict) | none | yes: "inspect the part as it stands". `log` required. |
| `stage_critique(ctx, phase, issues, log)` | `plan`, `state`, `requirements` | nothing (returns proposals) | `issues` | only with issues from analysis. |
| `stage_materials_planning(ctx, log)` | refreshes `state`, then `requirements`, `plan.design_intent` | `materials_plan` | none | yes. It degrades if `requirements` is None. |
| `stage_materials(ctx, log)` | `materials_plan` | the material applied to the bodies | none | yes, given a `materials_plan`. One fixed script, no agent. |

Two consequences:

- **Plan and gate are one step as far as the lead is concerned.** Calling
  `stage_plan` without `stage_design_gate` would bypass every check in
  `check_plan`. That combination must not be reachable from a tool.
- **Every other check is already inside the stage functions.** Preflight,
  outcome guards and stall/clock guards are inside `run_builder`;
  `check_geometry` is inside `stage_analysis`; `spec_findings` is inside
  `stage_requirements`. So entering at a later stage bypasses nothing, as long
  as the entry calls these functions and never goes around them.

## 2. What `run_pipeline` does between stages

This is what would be lost if the stages were called bare.

| mechanism | where | lost if bypassed? |
|---|---|---|
| **usage scopes** | inside `get_agent_decision` | **no.** Every stage goes through it already. |
| `ensure_fusion_ready()` | first line | yes |
| run log dir + `log` closure (numbered step dirs, render copies) | `create_run_log_dir` | yes. Several stages *require* a `log`. |
| `pipeline_start` / `state` / `pipeline_done` events | around the run | yes. The GUI records its **revert baseline from the first `state` event**, and both front ends key the run card on start/done. |
| budget meter (`start_budget` / `clear_budget` in `finally`) | `_spend` global | yes, **silently**. With `_spend` None, `_check_budget` never stops anything, the gateway retry is unbounded, and `_clock_reason` reads "no budget" and holds back no review reserve. That last one is a failure mode `budget.py` exists to prevent. |
| `check_addin_current()` | before any doc work | yes |
| `refresh_state` + `start_in_clean_document` | before first `state` event | kept for every entry that builds (section 5), and skipped for `review`/`materials`, which act on the open part. |
| `ctx.stage = STAGES[i]` | before each stage | yes. `_write_outcome` and the ledger's `reached` read it. |
| `raise_if_cancelled()` between stages | | partly. The stages also check internally. |
| `_last_requirements = ctx.requirements` | after requirements | yes. This is the only cross-turn memory today. |
| `_write_outcome` on **every** exit (completed / budget / cancelled / failed) + `ledger.record` | `try/except/finally` | yes. This is the "runs worth reading leave no record" failure again. |
| the closing summary string | end | yes |

Not in `run_pipeline`: **`llm.reset_tokens()` is done by the front end per
prompt** (`tui.py:431`, `gui_bridge.py:230`). So the cost table already covers
triage plus run. With a lead making several calls per turn, the lead's own row
lands in `summary.txt` and in `Spend.calls`/`tokens`. That is acceptable, but
it should be stated.

## 3. Proposal

### (a) A session that persists across turns — plain data, on disk

`session.py` holds a `DesignSession` made only of JSON-native values: the
brief, the spec, the plan, the materials plan, the research facts (never the
fetched page text), the research requests, the reference photo's path, the
last `BuildOutcome` as a dict, the gated plan's substance key, the notes agreed
with the user, the document snapshot (section 5) and the last run directory.
No model and no Fusion, like `ledger.py`.

- **Keyed by the front end's session id.** The Mac app's design ids are UUIDs
  it saves with each design, so they survive an app restart, which is what
  makes "pick a design back up" possible. The TUI takes a fresh id per launch,
  so starting the terminal is a clean slate exactly as today. `handle_input`
  gains `session: str | None = None`, and every existing caller keeps working.
- **`context.json` is written into every run directory** — full runs, stage
  runs and fast edits — on every exit, beside `summary.txt`. A pointer file
  `sessions/<id>.json` under the log directory names the latest run. Loading
  reads the pointer, then that run's `context.json`. A missing or corrupt file
  is a session with no design, never an error (the ledger's bargain).
- `_last_requirements` is replaced by the session's spec, which is what
  `try_parametric_edit` receives.
- **Each run still gets its own `PipelineContext`**, built from the session.
  It copies the design and starts the per-run fields fresh (stage, attempts,
  spend, research_spent, design_notes). So `summary.txt` and the ledger still
  describe exactly one run, and `MAX_RESEARCH_REQUESTS` stays a per-run cap.
  After the run, the session absorbs what the context ended with.
- **A plan that is not the gated plan cannot be built.** The session records
  `_plan_substance` of the plan the gate last let through. A build entered with
  any other plan (a new spec, a parameter synced from the document, an edited
  step) runs the gate first. That is how "the lead chooses where to start but
  never bypasses checks" is enforced in code rather than left to a prompt.

### (b) Standalone stage entry points that take an instruction

One harness entry that shares `run_pipeline`'s prologue and epilogue:

```python
def run_from(session, start: str, instruction: str = "", *,
             stop: str | None = None, user_words: str = "",
             reference_image=None) -> str
```

- **Prologue/epilogue extracted, not copied.** Everything in section 2's table
  moves into a `_metered_run(ctx, …)` context manager, and `run_pipeline`
  becomes that manager plus the full stage list, so its behaviour stays
  identical. `test_pipeline_flow` already drives `run_pipeline` end to end and
  is the proof. Duplicating the prologue instead is zero-risk today, but it is
  the drift this repo keeps recording (the routing rule written twice, the
  cheatsheets). I recommend extracting.
- **Which document each entry builds in** is settled in section 5: every
  entry that builds opens a fresh document through the unchanged
  `start_in_clean_document`, and only `review` and `materials` act on the open
  document, after the sync check (section 5a) has confirmed it is this
  session's design.
- **Where each stage takes the instruction:**

| `start` | runs | instruction goes to | prerequisite |
|---|---|---|---|
| `research` | `stage_requested_research` | the question (existing) | none |
| `requirements` | `stage_requirements` → plan → gate → build → … | new `instruction=` block: previous spec + "THE USER ASKED FOR THIS CHANGE" | none |
| `plan` | `stage_plan` → **`stage_design_gate`** → build → … | new `instruction=` param with its own heading. **Not** `feedback`, whose heading says the gate rejected the plan; reusing it would be the false-claim class `test_contracts` guards. | `requirements` |
| `geometry` | gate first if `plan` ≠ `session.gated`, then `_build_geometry_with_replan` | `run_builder(critique=["User guidance: …"])`, the form `build_and_review`'s escalation already uses | a gated plan (re-gated first otherwise) |
| `review` | `stage_analysis` only | none | a built part |
| `materials` | `stage_materials_planning` → materials build | new `instruction=` block | `requirements` |

  `stop` lets the lead say "replan but don't build yet". The run then ends
  cleanly after the gate, with `ended: completed` and `reached: design gate`.
  The gate always runs whenever a plan was written. There is no parameter that
  skips it.
- **The user's verbatim message travels beside the lead's instruction**, as
  `_brief_block` does for the brief. The lead paraphrasing "make the wall 3 mm"
  into "thicken the wall" is the orchestrator's number-dropping brief problem
  again.
- **Record keeping.** `_write_outcome` adds `entered at:` and `instruction:`.
  The ledger row gains an `entry` field. That is **outcome, not config**, so
  it cannot split `config_key` groups. The grouped table counts only
  `entry == research` runs, because a run entered at geometry that "reached
  geometry" is not a run that died at geometry, and without the field it would
  drag every median down. `--rows` shows all rows. New stage banners are added
  to `tui._STAGE_NAMES`, which `test_contracts` already pins.

### (c) `leadAgent`, one tool per stage

A new `agents/leadAgent.py` and an `AGENT_TOOL_SPECS` entry:

| tool | fields | does | cost |
|---|---|---|---|
| `chat` | `message` | reply; ends the turn | — |
| `note` | `text` | records a decision agreed with the user into `session.notes`; these render into later requirements/plan prompts | free |
| `inspect` | — | state digest + last outcome, read from Fusion | free (no model) |
| `research` | `question` | `run_from(…, "research")` | 1+ agent calls, no Fusion |
| `review` | — | `run_from(…, "review")` | 1 vision call |
| `start_design` | `brief` | **`run_pipeline` exactly as today** | full run |
| `revise_spec` | `instruction` | `run_from(…, "requirements")` | run |
| `replan` | `instruction`, `build: bool` | `run_from(…, "plan", stop=None if build else "design gate")` | run |
| `rebuild` | `instruction` | `run_from(…, "geometry")` | run |
| `materials` | `instruction` | `run_from(…, "materials")` | run |

- **`handle_input` order is unchanged at the front.** `try_parametric_edit`
  runs first with the session's spec, so "20 mm taller" still costs no
  model call. Only what it declines reaches the lead.
- **Bounded turn.** At most `MAX_LEAD_STEPS` (3) tool calls per turn, and at
  most **one** pipeline-running tool, which ends the turn. The harness writes
  the result into history. The lead cannot chain three runs on one message,
  and a turn that is only chat costs one call, which is what triage costs
  today.
- **One question before a design exists, then the run.** `MAX_LEAD_QUESTIONS`
  (1). A second question, while the conversation reads as a request for a
  part, is replaced by `run_pipeline` on the user's own words. And a
  `start_design` brief stating a measurement the user never gave is replaced
  by those words too (`_lead_brief`); a clean brief is kept with the user's
  words after it. Both from run `20261002_145745`, whose lead asked four
  questions on "make a case for a pi5" and then invented the case's height.
- **What the lead cannot do, by construction.** Its only way into the harness
  is `run_from` / `run_pipeline`. There is no tool that writes `ctx.plan`,
  `ctx.requirements` or `design_notes`, sends a script, or skips the gate.
  Refusals are the harness's, not the prompt's: `rebuild` with an ungated plan
  gates first; a tool whose prerequisite is missing gets back a line naming
  what is missing, and the lead can then pick the earlier stage.
- **What the lead sees.** The conversation history; a compact session header
  (brief, spec `part` + dimensions, the plan's steps one line each, the last
  `BuildOutcome` in one line, `llm.state_digest`); the notes; and the
  `STAGES` table above so it knows what each entry costs. It does not see the
  catalog or the cheatsheet, since it never writes a plan or a script.
- **It replaces the orchestrator.** `run_pipeline` is not touched beyond the
  prologue extraction, and `start_design` still calls it exactly as triage
  did.

## 4. Decisions (from review)

1. Sessions are keyed per front-end session id.
2. Sessions persist to disk as `context.json` per run. On load the open
   document is checked against the saved session, and where they disagree the
   document's state wins over the saved plan (section 5a).
3. `run_pipeline`'s setup and teardown become a shared helper, in its own
   commit with no behaviour change, proven by `test_pipeline_flow` alone first.
4. One pipeline run per turn. Cheap tools (`inspect`, `research`, `note`) may
   chain within a cap of 3 tool calls.
5. The lead replaces the orchestrator outright. There is no flag.

Safeguards kept:

- A lead that returns invalid output or raises falls back to `start_design`
  with the user's own text as the brief, which is today's behaviour for a new
  design. A cancel or a spent budget is not a lead failure and still raises.
- Every ledger row records the entry stage and the instruction.
- The parametric fast path still runs first, before the lead.

## 5. What `rebuild` does to the document

**A fresh document, as today. I agree with that, and the reasons are the ones
CLAUDE.md records.** `rebuild`, `replan` with a build, `revise_spec` and
`start_design` all go through the unchanged `start_in_clean_document`. If the
open document holds anything, a new document is created and made active, and
the old one stays open in its own tab with nothing deleted. The builder then
starts from the gated plan (plus the instruction, passed the way
`build_and_review` already passes user guidance) on an empty design.

Building onto the existing geometry was considered and rejected for three
reasons:

- **Name collisions.** A second `'Lid'` becomes `Lid (1)` silently, and the
  next `itemByName('Lid')` edits the old body. That is `20260728_224517`'s
  chimera exactly.
- **The builder would first have to tear down what it is replacing.** Deletes
  are 24% of hand-written scripts, and a hand-written teardown hung
  `20260916_205543`.
- **Every measured check would read two designs at once**: the envelope,
  `bbox_fill` and the body count.

The cost is a full geometry build for every rebuild, including one that only
wants a small change. The cheap path for a small change remains the parametric
fast path, which edits the open document in place and cannot collide with
anything. Inside a single run, the critique → rebuild loop in
`build_and_review` still works on that run's own document, unchanged.

**Changed 2026-10-13 for one path: `amend` builds onto the open part**
(`CHANGES.md`). It does so by rewinding, which removes all three reasons
above. The revert deletes everything from the first changed step on, so
nothing collides with an old copy of itself. No teardown is written by
anyone. The document only ever holds one design. Every other build entry
still opens a fresh document.

The two tools that act on the part as it stands, `review` and `materials`, do
**not** open a document. They run only when the sync check (section 5a) says
the open document is this session's design. Otherwise they are refused with
the reason.

### 5a. Keeping the session in sync with the document

**The state export is the source of truth.** The stored plan is what the
session intended; the document is what exists.

The session keeps a **snapshot**, a digest of the last state it saw: the body
names, each user parameter's value and expression, and the timeline length. It
is taken at the end of every run (whatever state the run ended in) and after
every fast-path edit.

**Fast-path edits.** These happen inside the harness, so they update the
session directly. The new snapshot is recorded, and the changed parameter's
value is written into the plan's matching parameter (the document wins). The
edit goes into the notes ("height 95 → 115 mm, fast edit"). Because the plan's
substance changed, it is no longer the gated plan. A later rebuild re-gates it
first, so a user's edit is **carried into** the next rebuild instead of being
reverted by it, and still gets checked. `context.json` is written into the
edit's own run directory.

**Everything else — manual edits in Fusion, another tab, a Fusion restart.**
At the start of every turn that reaches the lead, and on load after a restart,
the harness reads the state (best-effort: with no bridge the sync is
`unknown`, and chat still works). It compares that state with the snapshot:

| verdict | condition | what happens |
|---|---|---|
| `match` | same bodies, parameters and timeline length | nothing |
| `edited` | the session's bodies are all there; parameter values changed | values are folded into the plan (document wins), recorded as notes; the plan becomes ungated |
| `diverged` | the session's bodies are there, but bodies or timeline entries were added or removed | recorded, with the difference named, in the session and in the lead's header. The plan cannot describe a hand-made feature, so a rebuild would discard it. `rebuild`, `replan` with a build, and `revise_spec` are **refused by the harness** until the lead passes `discard_changes: true`, which it is told to do only after the user agrees |
| `foreign` | none of the session's bodies are in the open document (another tab, or a Fusion restart lost an unsaved document) | the saved plan is kept as intent, and the lead is told plainly that the open document is not this design. `review`/`materials` are refused. A rebuild is allowed, since it opens its own document anyway |
| `unknown` | the state could not be read | the lead is told; document-bound tools are refused |

Whatever the verdict, the lead's header shows the **live** state digest, so
what the lead reads about the part is what Fusion reports, never what the plan
said. The snapshot is updated after a sync, so a manual edit is reported once
rather than every turn.

## 6. Commit order

1. `run_pipeline`'s setup/teardown extracted into a shared helper, no
   behaviour change.
2. `session.py` + persistence + sync, wired into `run_pipeline` and the fast
   path (optional `session` argument; nothing changes without one).
3. `run_from` and the stages' `instruction` arguments, with ledger `entry` /
   `instruction`.
4. `leadAgent`, its tools and `lead_turn`, with tests, not yet wired.
5. `handle_input` switched to the lead, the orchestrator removed, and every
   reference to it updated.

## 7. What is verified, and what is not

Verified without Fusion: every mechanism above is driven through the real
`run_pipeline`, `run_from`, `lead_turn` and `handle_input` with the model and
the bridge faked, and each guard was mutation-checked (it turns its test red
when removed).

Not verified:

- **No live run** of `run_from` or the lead against Fusion. In particular:
  whether `sync_session`'s snapshot (body names, volumes to 0.01 cm³,
  parameters, timeline length) stays stable across an unedited recompute in a
  real Fusion. If it does not, every turn reads as `diverged`, which is the
  safe direction but a nuisance.
- **Whether a real model follows the lead's protocol and chooses stages
  well.** Only the mechanical contract is tested.
- **The Mac app** receives `pipeline_start` with an extra `entry` field for
  part-way runs, and `pipeline_start`/`pipeline_done` around a lookup. The app
  ignores unknown keys, but a lookup and a run in one turn now make two run
  cards, and that has not been looked at in the app.

## 8. The three judgement calls, revisited

The first cut shipped with three behaviours worth a second look. All three are
now changed, each behind its own tests and mutation-checked:

1. **A stopped add-in could hold a chat turn for 90 s.** The pre-lead read now
   waits at most `SYNC_READ_SECONDS` (12 s), and is skipped outright when the
   add-in's last receipt names a Fusion process that no longer exists. A read
   that misses is `unknown`, which the lead is told about.
2. **A lead failure on "hello" started a full build.** The fallback still
   starts a new design with the user's words, but only when the message reads
   as a request for a part (a design verb, a measurement, or an object the
   knowledge describes). Anything else gets a short reply saying the turn
   failed and asking the user to try again.
3. **Notes between runs rewrote the last run's `context.json`.** Each run's
   `context.json` is now a record, written once. The session's latest state
   lives in `sessions/<id>.json` (`session.save_current`), which also means a
   note made before the first run survives a restart. A session file in the
   earlier pointer-only shape still loads, through the run it names.

## 9. Hardening after merge

- **Session files are written atomically**: a temp file in the same
  directory, fsynced, then `os.replace`. A crash part way through leaves the
  previous file intact. A truncated, empty, non-UTF-8 or wrongly typed file
  loads as no saved session instead of raising.
- **The lead's design block has a budget** (`LEAD_DESIGN_BLOCK_CHARS`, 3400)
  and no longer lists the plan's steps, so it does not grow with the plan.
  The worst case, every field filled, measures 3,138 characters.
- **Research facts reach the lead with their labels.** Before this, the lead
  saw research only in the turn it asked, as one outcome line that named the
  verified facts and summarised the rest. `inspect` returns the document's
  state and says nothing about research.
