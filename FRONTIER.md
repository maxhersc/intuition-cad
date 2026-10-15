# Frontier pivot — design note

**Status: proposal, 2026-10-14. Nothing is built.** Written to be reviewed and
answered before any code. Supersedes `ANTHROPIC_PROVIDER.md` (its provider
work becomes Phase 1 below).

## 1. The claim this pivot has to earn

> On a fixed, held-out set of briefs, the same frontier model produces parts
> that meet the brief **more often, and at a cost a user will pay**, inside
> Athena than it does with a bare Fusion MCP.

Every phase below exists to make that claim true or to find out that it is
false. Nothing in this repo measures it today.

## 2. What is known now

Measured, from `self_correction_logs/` and the ledger on `main` (66 rows):

- 21 completed, 26 failed, 18 cancelled, 1 over budget. Several "completed"
  rows are 0-minute edits, not designs.
- Full designs take 27–56 min on the NVIDIA free tier; one died on
  `NVIDIA API request failed: Connection error` after 38 min.
- **Vase, `20261012_204700`**: brief asked for vertical ribs; the part has
  none. The rib step "could not be built", the review said so, and the run
  ended `completed`. The harness, not the model's judgement, was the limit.
- **iPhone 16 case, `20261013_212729`**: research read "List of Xbox 360
  accessories", "Computer mouse" and "Dell Inspiron laptops", and marked four
  button positions VERIFIED at the same 0.45 mm. The part is a shallow tray.
- **Pi 5 case, `20261014_000458`**: plausible.

Not known: how any Claude model performs here; how a bare-MCP agent performs
on the same briefs; how often the harness helps versus gets in the way.

## 3. The principle

A harness for a frontier model should supply what the model **cannot get for
itself**, and stop supplying what it can.

| Keep and strengthen (the model cannot do this) | Retire or shrink (the model can) |
|---|---|
| Kernel with guarded, transactional operations | Ten agents with hand-offs between them |
| Measured state: sizes, volumes, holes, openings | Long per-agent tutorial prompts and cheatsheets |
| `design_checks` as arithmetic over the part | JSON-in-text tool calls, repair and mend passes |
| Verified research with sources | Retry escalation and stall heuristics tuned to weak models |
| Rewind, undo, parametric edits, snapshots | A reviewer model grading a render with no measurement |
| Budgets and cost ceilings | Catalog-only building with no escape hatch |

The right-hand column was correct engineering for the models it was built
around. It is the part a frontier model is most likely to find slower than
doing the work itself.

## 4. Phase 0 — the benchmark (blocks every other phase)

Build this first. Without it, no later phase can show it helped.

### 4.1 Briefs

- **12 briefs**, written before any harness change and then frozen. Mix:
  harness-covered families (device case, mug, box, vessel), families it
  covers poorly (vase with ribs, gear pair, hinge assembly), and families it
  does not know at all (a bracket with a gusset, a cable clip, a knob).
- Split **6 search / 6 held-out**. Changes are tuned against the search six
  only. The held-out six are run once, for a decision, so the result is not
  just a measure of what the harness was tuned on.
- This grades **built parts**, end to end. Nothing in the repo does that
  today.

### 4.2 Conditions, same model in each

| | Condition | What the model gets |
|---|---|---|
| A | Bare Fusion MCP | A general Fusion MCP: run API code, read state, screenshot. No Athena. |
| B | Athena tools, one agent | Phase 2's toolset, one frontier agent, no pipeline. |
| C | Athena pipeline | Today's multi-agent pipeline on the Phase 1 provider. |

A runs in Fusion by necessity. B and C run in Fusion too for the comparison,
so the CAD system is not a variable. The kernel is measured separately.

### 4.3 Scoring — must not be Athena grading itself

This is the trap: if parts are scored with `design_checks`, Athena wins by
grading its own homework.

- Each brief gets an **acceptance sheet written with the brief**, before any
  run: 4–8 pass/fail items in plain terms ("fits a 147.6 × 71.6 × 7.8 mm
  phone with ≤ 1 mm clearance", "eight vertical ribs", "lid closes"), and
  each item's measurement from the exported part.
- Measured items are checked by a **separate scorer** over the STEP/state,
  written fresh, sharing no code with `design_checks.py`.
- Visual items are scored by a person **blind to condition** from the same
  render set.
- Also recorded per run: wall clock, tokens, dollars, tool calls, and
  whether a human had to intervene.
- **3 runs per brief per condition.** One run says almost nothing.

### 4.4 Output

One table per decision: pass rate on acceptance items, cost, time, by
condition, with the per-brief rows under it. Rows go into `ledger.py` with
a `condition` column so the history stays comparable.

Rough size: 12 briefs × 3 conditions × 3 runs = 108 runs for a full pass; the
search half alone is 54. Spend estimate needs your model choice (§9).

## 5. Phase 1 — Anthropic provider

From `ANTHROPIC_PROVIDER.md`, simplified now that the target is a frontier
agent rather than a drop-in replacement:

- Native `anthropic` SDK. **Native tool use** replaces the JSON-in-text
  contract (`parse_agent_output`, `_repair_agent_output`, the JSON mend),
  which exists because weaker models emitted malformed JSON.
- Images sent as image blocks (renders, review sheet, drawings).
- Prompt caching on the stable system prompt and tool definitions.
- Model per effort level (`low` Haiku, `medium` Sonnet, `high` Opus) in one
  table. For the benchmark the model is fixed per run.
- NVIDIA stays until the benchmark decides; it is deleted last (§8).

## 6. Phase 2 — Athena as a toolset (condition B)

One frontier agent, the toolset below, the harness enforcing budgets and
recording everything. This is the thing most likely to beat bare MCP, and
the cheapest version of Athena to maintain if it does.

### 6.1 Tools

| Tool | Backed by | Why a frontier model benefits |
|---|---|---|
| `action(id, slots)` | the 42 catalog actions, typed from their slots | Guarded operations: a silent failure becomes a refusal |
| `script(code)` | kernel or Fusion, transactional, preflighted | **Escape hatch.** The vase's ribs failed for lack of one |
| `state()` | the existing state dict | Measured facts, not a render |
| `check(scope)` | `check_geometry`, `check_plan`, spec findings | Measurement on demand, as findings with numbers |
| `render(views)` | review sheet, front/right/top, section | Perception from several angles |
| `research(question)` | `research.py` with verification | Real dimensions with sources |
| `snapshot` / `rewind(n)` / `undo` | session, rewind | Cheap exploration and recovery |
| `edit(param, value)` | the parametric fast path | Changes without a rebuild |
| `ask_user(question)` | `pipeline.ask_user` | Clarify instead of guess |
| `done(summary)` | | Ends the run |

The harness keeps budgets, the transaction per call, logging, and the
ledger. It stops deciding the order of work.

### 6.2 What makes it more than an MCP

Three things a bare MCP does not do:

1. **Acceptance criteria up front.** The agent turns the brief into a short
   checkable list (the same shape as §4.3, but its own), and `check` reports
   against it after every operation. The part is not done until the list
   passes or the agent says which item it is giving up and why.
2. **Branching.** The kernel makes snapshots cheap: try two ways to build a
   feature, measure both, keep the better. A bare agent in Fusion pays for
   every dead end in timeline mess.
3. **Verified facts in, measured facts out.** Research results arrive with
   sources; `state` and `check` return numbers. The model never has to read a
   size off a picture.

### 6.3 Exposure

Build it as an **MCP server** over the same code, as well as inside the
Athena app. Then condition B can be run from any MCP client, and Athena's
toolset can be compared with a bare Fusion MCP on equal terms.

## 7. Phase 3 — decide from the table

After the search-set pass:

- **B clearly beats A and is at least as good as C**: build the product on
  B. The lead agent becomes the single agent. Plan the deletion of the
  pipeline's stages (§8).
- **C beats B**: keep the pipeline, find which stage earns its place by
  removing one at a time and re-running, and keep only those.
- **Neither beats A by a margin worth the cost**: the harness is not the
  product. The kernel (a closed-source CAD system with its own kinematics)
  may still be; that is a different plan, and worth knowing early.

Then the held-out six, once, for the decision.

## 8. Phase 4 — remove what lost

Only after Phase 3, as its own commits, after listing every reference:

- If B wins: `requirementsAgent`, `designPlannerAgent`, `designReviewAgent`,
  `critiqueAgent`, `analysisAgent` as separate stages; the JSON repair path;
  retry escalation tuned to weak models; `_rebuild_warranted` (and #327's
  question with it). Their measured checks survive inside `check`.
- NVIDIA provider, `/cloud` and `/local`, `model_bench.py`'s NVIDIA candidate
  list.
- Prompts: cut the tutorial sections the benchmark shows a frontier model
  does not need. Measure prompt length against pass rate; do not cut blind.

## 9. Open questions for you

1. **Which Fusion MCP is condition A?** Autodesk's own, a community server,
   or one we write to a minimal spec? The result depends on it.
2. **Model and spend.** Benchmark on Opus 5.5 only, or Sonnet and Opus? A
   full pass is ~108 runs; what spend is acceptable?
3. **Who scores the visual items blind?** You, or someone else? You built it,
   so blind to condition matters.
4. **Fusion or kernel for the benchmark?** I propose Fusion for A/B/C and the
   kernel measured separately.
5. **#327 (rebuild gate).** Merge now as a pipeline fix, or hold, since Phase
   4 may delete the gate entirely and the vase run suggests it may skip a
   rebuild that was right?
6. **Free tier.** Is a free NVIDIA path still a product requirement, or can
   it go after Phase 3?

## 10. Order and size

| Step | Depends on | Size |
|---|---|---|
| 0a Briefs and acceptance sheets | — | small, needs you |
| 0b Independent scorer + runner + ledger column | 0a | medium |
| 1 Anthropic provider | — (parallel to 0) | medium |
| 0c Condition A harness (bare MCP agent) | Q1 | small–medium |
| 2 Toolset + single agent (B) | 1 | large |
| 3 Search-set pass, decision | 0, 1, 2 | runs, not code |
| Held-out pass | 3 | runs |
| 4 Deletions | 3 | medium |

Each code step: its own commits, suite green per commit, guards
mutation-checked, and a "not verified" list at the end.

## 11. What would show this plan is wrong

- A ≈ B on the search set: the toolset adds nothing a frontier model lacks.
- B wins only on families `design_checks` covers: the value is the checks,
  not the toolset, and the product is narrower than a general CAD agent.
- Cost per passing part in B is several times A's: better, but not a price
  a user pays.

Any of these is worth knowing before the deletions in Phase 4.
