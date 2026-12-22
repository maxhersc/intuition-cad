# Frontier pivot — design note

> **2026-12-09:** Since this was written the ten-agent pipeline was removed (2026-11-29, `PIPELINE_REMOVAL.md`), and the Mac app, the terminal, the model loop and every model call (2026-12-08, `MCP_ONLY.md`). Intuition CAD is the local MCP server of §6.3; conditions B2 and T can no longer be run.

**Status: proposal, 2026-10-14; revised 2026-10-22 and 2026-10-23.
Only §5 step 1 is built (the Anthropic provider and the one agent).**
Written to be reviewed and answered before any code. Supersedes
`ANTHROPIC_PROVIDER.md` (its provider work becomes Phase 1 below).

What the 2026-10-22 and 2026-10-23 revisions changed, so a reader of the
first version can find it:

- **A baseline comes first** (§4.1): the bare Fusion MCP on five briefs, run
  before any harness change, sets the bar and names what a frontier model
  still gets wrong on its own. That list, not this note, decides which tools
  get built.
- **The pipeline is not ported** (§5). The first version ran today's
  ten-agent pipeline on Claude as condition C. It is the layer most likely to
  lose, so no effort goes into moving it; Phase 1 goes straight to one agent.
- **The toolset is longer and every tool must answer a baseline failure**
  (§6.1): measurement queries, a contract for "done", scripts with
  postconditions, reference solids, manufacturing checks.
- **Knowledge is data the agent looks up** (§6.4), not prompt text.
- **The output is a parametric model** (§6.5), not a timeline.
- **The benchmark becomes a permanent eval suite** (§4.6), run on every
  significant change and every new model.
- **Condition B2** (§6.6): an Opus lead that delegates bounded tasks to
  Haiku workers running in parallel. It has to match B's pass rate at a
  lower cost and in less time, or it does not ship.
- **A general core API** (§6.7) replaces the 43 catalog actions as the
  agent's vocabulary: CAD operations in any orientation, selectors, features
  that follow the body's own surface, and part kinds (enclosures, hinges,
  gears) as a library built on the core.
- **The claim and the principle are reframed** (§1, §3): Intuition CAD gives a
  model four things it cannot get elsewhere and that a smarter model gets
  more out of (an environment built for agents, the real world as verified
  solids, physics, outcome data). Every section is sorted into what grows
  with models and what is a stopgap (§3.1), and each carries its kind under
  its heading. **Outcome data** gets its own section (§6.8).
- **The parts library** (§6.9): real, purchasable parts as verified
  solids with interfaces and keep-out zones, placed into a design and
  measured against by `fit`. It replaces `BOARDS`, `CONNECTORS` and
  `_board_case_layout` and generalises them to every part.
- **The product is the editor** (§6.10): Cursor for CAD. The unit of work
  is an edit to a part that exists, at four levels from a suggestion to a
  whole design, each shown as a measured diff the user accepts or rejects.
  The benchmark gains edit briefs and latency budgets (§4.7), and every
  accepted or rejected edit becomes outcome data (§6.8).
- **Fusion goes as a backend** (decided 2026-10-23; the order is
  `CAD_BACKEND.md` §11). B and B2 run on the kernel, a bare-kernel
  condition K isolates Intuition CAD's tools from the CAD system (§4.3), and
  nothing new gets a Fusion template. Q5 and Q9 are settled by it.
- **A model picker** (§6.11): Auto by default, choosing a model per level;
  a short list of models, each shown with its measured results; a new
  model joins only after it passes the suite; a retired one falls back to
  Auto; the list is served, so it changes without an app update. Intuition CAD
  pays for model use (decided 2026-10-23): users never enter an API key,
  and every call goes through a model gateway Intuition CAD runs.

## 1. The claim this pivot has to earn

> Intuition CAD is where an AI designs physical things. It gives a model four
> things it cannot get anywhere else, and a **smarter model gets more out of
> them, not less**:
>
> 1. **An environment built for agents.** CAD where every operation is a
>    transaction, a snapshot is cheap enough to try ten ways in parallel,
>    every face and edge can be named by a query, every result is measured,
>    and nothing fails silently. Fusion and SolidWorks were built for a
>    person clicking; their APIs came later.
> 2. **The real world as verified solids.** Phones, boards, connectors,
>    fasteners and motors as accurate geometry, each value with its sources.
>    No model holds an exact port position in its weights, and reading one
>    off the web is how the iPhone case went wrong (the parts library,
>    §6.9).
> 3. **Physics in the loop.** Fit, interference, tolerance stack-ups,
>    deflection, heat, printability and motion, computed on the part as
>    built. That is computation, not judgement; no model does an FEA in its
>    head (`SIMULATION.md`).
> 4. **Outcome data.** Which designs printed, fitted and worked, tied to the
>    brief and the measured part. Nobody else has it, it grows with every
>    user, and it is what the best CAD agent will eventually be evaluated
>    and trained on (§6.8).

**The product is the editor: Cursor for CAD** (§6.10). The four things
above are what Intuition CAD gives the model. What it gives the person is an
editor where AI works at every level of an edit, from a suggested next
feature to a whole design, and every change arrives as a measured diff to
accept or reject. Cursor did not win by having a better model; it won by
being the place the work happens. A CAD tool with a copilot added is the
other way round, and that is the comparison Intuition CAD has to win.

What the claim is not: a harness that makes up for what today's models do
badly. Those parts are worth building only while they measurably help, and
are expected to be deleted (§3).

**How the claim is tested:**

- **The sanity check.** On a fixed, held-out set of briefs, the same model
  produces parts that meet the brief more often, at a cost a user will pay,
  inside Intuition CAD than with a bare Fusion MCP (§4). If Intuition CAD cannot beat
  that, nothing else here matters.
- **The test of the thesis.** Intuition CAD's lead over the bare MCP **holds or
  grows** as models improve. The suite (§4.6) is re-run on each new model;
  a lead that shrinks release after release means Intuition CAD is supplying
  stopgaps, not leverage.
- **The editor test.** On edit briefs (§4.7), Intuition CAD makes the asked-for
  change, and nothing else, within each level's latency budget; in real
  use, the share of proposed edits users accept rises over time (§6.8).
- **The bar for "best".** The same suite against at least one third-party
  text-to-CAD tool (§4.3, condition D). "Best" is not a word this project
  uses about itself until that table exists.

Nothing in this repo measures any of these today.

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
- **Pi 5 case, `20261014_000458`**: plausible. It works because
  `design_knowledge.BOARDS` / `CONNECTORS` hold hand-entered board data and
  `plan_repair._board_case_layout` lays the case out itself.

Decided (2026-10-22): Haiku's cost is close enough to the current NVIDIA
setup that the weak-model premise the pipeline was built on no longer holds.
A part of the harness that helps only a weak model is not worth keeping.

Not known: how any Claude model performs here; how a bare-MCP agent performs
on the same briefs (Haiku included); how often the harness helps versus gets
in the way.

## 3. The principle

**Build what grows with the model. Keep a stopgap only while it measurably
helps, and plan its deletion.**

Everything in Intuition CAD is one of two kinds:

- **Grows**: its value rises as models improve, because a better model uses
  it more. An environment, real-world data, physics, outcome data. A better
  engineer gets more out of better CAD and better data, not less.
- **Stopgap**: it fills in for something today's models do badly: planning,
  judging a render, reading the web, writing valid JSON, knowing how a hinge
  is built. Each release shrinks it, and a frontier model may already find
  it slower than doing the work itself.

Two more kinds are neither, and are kept for their own reasons:
**instruments** (the benchmark, the ledger: how any claim here is checked)
and **plumbing** (the provider, budgets: needed to run at all).

| Grows | Stopgap |
|---|---|
| The kernel: transactional, guarded, branchable, headless, cheap to run many of | Ten agents with hand-offs between them |
| A core API and selectors built for an agent to write against | 43 part-shaped catalog actions |
| Measured state, `measure`, `check`: numbers on demand | A reviewer model grading a render with no measurement |
| Physics: fit, interference, tolerances, printability, simulation | Long per-agent tutorial prompts and cheatsheets |
| Real-world objects as verified solids, with sources | Research that reads web pages and decides what is true |
| Snapshots, rewind, parametric edits, the recipe | JSON-in-text tool calls, repair and mend passes |
| Outcome data: what printed, fitted and worked | Retry escalation and stall heuristics tuned to weak models |
| Exposure to any agent (MCP) and the Mac app | Part-kind macros (enclosure, hinge, gear train) as the vocabulary |

The right-hand column was correct engineering for the models it was built
around. It stays only while the benchmark shows it helping, and each item is
re-measured on each new model.

### 3.1 Every section, sorted

| Section | Kind | Why |
|---|---|---|
| §4 Benchmark, §4.6 suite, §4.7 edit briefs | Instrument | How the claim is checked; the suite is also where outcome data lands |
| §5 Provider and one agent | Plumbing; removes stopgaps | Native tool use retires JSON repair; one agent retires the fixed stages |
| §6.1 `action`, `script`, `state`, `measure`, `check` | Grows | The environment and measurement |
| §6.1 script postconditions | Grows | An environment that never reports a failed operation as a success |
| §6.1 `fit`, `manufacture` | Grows | Physics on real geometry |
| §6.1 `snapshot` / `rewind` / `undo`, `edit` | Grows | Cheap exploration; better models explore more |
| §6.1 `render` | Stopgap | Perception as a supplement to numbers; models' vision keeps improving |
| §6.1 `research` | Stopgap, until it writes into §6.4's tables | Reading the web is a model skill; a verified table is not |
| §6.1 `ask_user`, `done` | Plumbing | |
| §6.2.1 the contract for "done" | Mixed | Its measurements grow; refusing `done` makes up for models declaring victory early |
| §6.2.2 branching | Grows | Needs the kernel's cheap snapshots |
| §6.2.3 verified facts in, measured facts out | Grows | |
| §6.3 MCP exposure | Grows | Puts the environment in front of every agent, including better ones |
| §6.4 data tables | Grows | Rules, fits and process numbers; parts with a body are in §6.9 |
| §6.4 research fix | Stopgap | Until the tables cover what users ask for |
| §6.5 parametric output | Grows | The product a user keeps and edits |
| §6.6 kernel pool and snapshot fork | Grows | Parallel exploration is environment |
| §6.6 Haiku workers | Stopgap | Trades on today's price gap between models; re-measure on each release |
| §6.7 core API, selectors, surface-following features | Grows | The environment built for agents |
| §6.7 part-kind library | Stopgap | Knowledge a model will increasingly bring itself; kept while it helps |
| §6.8 outcome data | Grows | Nobody else has it |
| §6.9 parts library | Grows | Exact real-world geometry no model holds; corrected by outcomes |
| §6.10 the editor | Grows | Where the person works; every level improves with the model, and every edit is data |
| §6.11 model picker | Grows | Turns each new model into a better Intuition CAD on the day it passes the suite |
| §7 Decide | Instrument | |
| §8 Remove what lost | Removes stopgaps | |

Effort follows the left column. A stopgap is built only when the §4.1
failure list shows a failure it fixes and nothing in the left column would.

## 4. Phase 0 — the benchmark (blocks every other phase)

*Kind: instrument (§3.1).*

Build this first. Without it, no later phase can show it helped.

### 4.1 The baseline, before anything else (1–2 days)

- **5 briefs**, each with its acceptance sheet (§4.4) written before any run:
  the vase with ribs, an iPhone case, the Pi 5 case, one family Intuition CAD knows
  poorly (a gear pair or a hinge), and one it does not know at all (a bracket
  with a gusset, a cable clip or a knob).
- Run them through condition A only: the Claude app with a Fusion MCP, on
  **Haiku, Sonnet and Opus**, one run each, and three runs on whichever model
  the product is likely to use.
- Record today's pipeline on the same five briefs once, as it is (NVIDIA,
  unported), as the historical reference.
- Score with the separate scorer (§4.4).

Two outputs:

1. **The bar** Intuition CAD has to beat, per model.
2. **The failure list**: what a frontier model still gets wrong with no help.
   Each entry is tagged with the tool in §6.1 that would answer it, or "none".
   A §6.1 tool no entry points at is not built until one does.

If the bare MCP already passes most items on Sonnet, that is the finding
§11 warns about, and the plan shrinks to the left ("grows") column of §3.

### 4.2 Briefs

- Grow to **12 briefs**, then freeze. Mix: harness-covered families (device
  case, mug, box, vessel), families it covers poorly (vase with ribs, gear
  pair, hinge assembly), and families it does not know at all (a bracket with
  a gusset, a cable clip, a knob). The five from §4.1 are among them.
- Split **6 search / 6 held-out**. Changes are tuned against the search six
  only. The held-out six are run once, for a decision, so the result is not
  just a measure of what the harness was tuned on.
- This grades **built parts**, end to end. Nothing in the repo does that
  today.
- Half the briefs also carry 2–3 **edit briefs** (§4.7), because in an
  editor most work is a change to a part that already exists.

### 4.3 Conditions, same model in each

| | Condition | What the model gets |
|---|---|---|
| A | Bare Fusion MCP | A general Fusion MCP: run API code, read state, screenshot. No Intuition CAD. |
| K | Bare kernel | The same model with only `script`, `state` and `render` on Intuition CAD's kernel. No catalog, checks, parts or rewind. |
| B | Intuition CAD tools, one agent | Phase 2's toolset, one frontier agent, no pipeline. |
| B2 | Intuition CAD tools, lead + workers | B's toolset plus `delegate`: an Opus lead hands bounded tasks to Haiku workers running in parallel (§6.6). |
| D | A third-party text-to-CAD tool | Added once B beats A; its own model, recorded as such. |

B2 is the one condition that is not "the same model in each": its point is
the mix. It is compared with B on Opus (does delegating keep the pass rate?)
and with A and B on Haiku (does the lead buy quality Haiku alone lacks?).

Condition C (today's pipeline ported to Claude) is dropped. If B fails to
beat A, porting the pipeline becomes an experiment worth running then (§7);
it is not worth building in advance.

**Which CAD each runs in** (decided 2026-10-23, when Fusion was dropped as a
backend, `CAD_BACKEND.md` §11):

- **A runs in Fusion**, because a bare Fusion MCP is what a user would
  actually compare Intuition CAD against. It needs no Fusion code in Intuition CAD: it
  is a third-party MCP.
- **K, B and B2 run on the kernel.** So does every edit brief (§4.7).

That makes each comparison answer one question:

| Comparison | What it isolates |
|---|---|
| B against K | Intuition CAD's tools: same model, same CAD, tools or none |
| K against A | The CAD system: same model, no tools, kernel or Fusion. This is where the kernel's weaker fillets show (`CAD_BACKEND.md` §11, step 3) |
| B against A | The whole of Intuition CAD against what a user has today |

K needs a small MCP over `kernel_client` with three tools and nothing else
(§10, step 0f). It must not use the catalog or the checks, or it stops
being bare.

### 4.4 Scoring — must not be Intuition CAD grading itself

This is the trap: if parts are scored with `design_checks`, Intuition CAD wins by
grading its own homework.

- Each brief gets an **acceptance sheet written with the brief**, before any
  run: 4–8 pass/fail items in plain terms ("fits a 147.6 × 71.6 × 7.8 mm
  phone with ≤ 1 mm clearance", "eight vertical ribs", "lid closes"), and
  each item's measurement from the exported part.
- Measured items are checked by a **separate scorer** over the STEP/state,
  written fresh, sharing no code with `design_checks.py`.
- Visual items are scored by a person **blind to condition** from the same
  render set.
- A run that ends with an open issue is **not** a pass, whatever its status
  says.
- Also recorded per run: wall clock, tokens, dollars, tool calls, and
  whether a human had to intervene.
- **3 runs per brief per condition.** One run says almost nothing.

### 4.5 Output

One table per decision: pass rate on acceptance items, cost, time, by
condition and model, with the per-brief rows under it. Rows go into
`ledger.py` with `condition` and `model` columns so the history stays
comparable.

Rough size: 12 briefs × 4 conditions (A, K, B, B2) × 3 runs = 144 runs for
a full pass on one lead model; the search half alone is 72. The baseline
(§4.1) is about 20.
Spend estimate needs your model choice (§9).

### 4.6 The suite is permanent

The benchmark is not a one-off for this pivot. It is what makes any later
claim checkable, and what lets a new model be adopted on the day it ships.

- **Every failed real run becomes a brief** with an acceptance sheet, and
  so does every real part a user reports did not fit or work (§6.8). New
  briefs join the **search** set only. The held-out set is replaced, not
  added to, at each decision, so it never becomes something the harness was
  tuned on.
- It runs on every significant harness change and every new model, and the
  table is compared with the last one. For a new model, that run is also
  its entry test for the model picker (§6.11).
- A change that lowers the pass rate on the search set does not merge without
  a stated reason.

### 4.7 Edit briefs and latency

In an editor (§6.10) most work is a change to a part that already exists,
and a correct change that takes ten times too long is a failure at the
level it was asked at. The suite measures both.

- **An edit brief** is a starting part (a saved recipe), a change in words,
  with picked faces where the user would point, and an acceptance sheet in
  two halves:
  - **the change happened**, measured ("the wall is 3.0 mm", "two M3 holes
    on the picked face, 20 mm apart");
  - **nothing else changed**: every acceptance item of the starting part
    still passes, and volume and size outside the edited region are
    unchanged within tolerance. An edit that breaks something it was not
    asked to touch fails, however good the asked-for change is.

  `SIMULATION.md`'s change briefs are the physics version of the same idea.
- **Each edit brief names its level** (§6.10: suggest, inline edit,
  change, agent), and is scored against that level's **latency budget**:
  time to the first proposal on screen, and time to an accepted result.
- **Conditions A and K get the same edit briefs**: the bare MCP is handed
  the starting part in Fusion (as STEP), the bare kernel the same recipe,
  and both the same sentence.
- **Recorded per edit**, beyond §4.4: the level, model calls made (zero is
  the goal for a parameter or rewind edit), and whether the edit was served
  by the fast path, a rewind, or the agent.

What the benchmark cannot measure is how often real users accept what they
are shown. That comes from use (§6.8) and is logged in the ledger, not
scored here.

## 5. Phase 1 — Anthropic provider and one agent

*Kind: plumbing, and it removes stopgaps (§3.1).*

From `ANTHROPIC_PROVIDER.md`, simplified now that the target is a frontier
agent rather than a drop-in replacement, and **without porting the
pipeline**:

- Native `anthropic` SDK. **Native tool use** replaces the JSON-in-text
  contract (`parse_agent_output`, `_repair_agent_output`, the JSON mend),
  which exists because weaker models emitted malformed JSON.
- **One agent**, grown from the lead, with the tools that already exist:
  `state`, catalog actions, `check`, `rewind`, `ask_user`, `done`. The harness
  keeps budgets, a transaction per call, logging and the ledger. It stops
  deciding the order of work.
- Images sent as image blocks (renders, review sheet, drawings).
- Prompt caching on the stable system prompt and tool definitions.
- One model table: the agent, research extraction, and vision. The effort
  level (`low` / `medium` / `high`) picks the agent's model per run. For the
  benchmark the model is fixed per run. The table is what the model picker
  (§6.11) chooses from and what its served list fills in.
- NVIDIA stays until the benchmark decides; it is deleted last (§8).

**Built (step 1):** the provider is `anthropic_client.py` plus
`providers.ANTHROPIC_MODELS`; the agent is `one_agent.py`, selected with
`AI_CAD_AGENT=one` (ledger condition `B`, the model recorded). Its tools are
`state`, one typed tool per catalog action, `check`, `rewind`, `ask_user` and
`done`; `done` reports open findings and does not refuse (that is §6.2.1).
**Not verified: no live Anthropic run has been made.**

Then re-run the §4.1 briefs as condition B with only these tools. That
measures what the existing harness is worth to a frontier model before
anything new is built.

## 6. Phase 2 — Intuition CAD as a toolset (condition B)

One frontier agent, the toolset below, the harness enforcing budgets and
recording everything. This is the thing most likely to beat bare MCP, and
the cheapest version of Intuition CAD to maintain if it does.

### 6.1 Tools

*Kind: mostly grows; `render` and `research` are stopgaps (§3.1).*

Built in the order the §4.1 failure list sets. A tool no failure points at
waits.

| Tool | Backed by | What it gives a frontier model |
|---|---|---|
| `action(id, slots)` | the 43 catalog actions today; the core API and its library after §6.7 | Guarded operations, and the fast path: a silent failure becomes a refusal |
| `script(code)` | the kernel, transactional, preflighted | **Escape hatch.** The vase's ribs failed for lack of one. After §6.7, scripts call the core API, so the guards come with it. Postconditions below |
| `state()` | the existing state dict | Measured facts, not a render |
| `measure(a, b)` / `wall_thickness(region)` / `clearance(a, b)` / `interference()` / `section(plane)` / `mass()` | new, on the kernel's geometry. **Built (MAX-43):** all but `mass()`, as read-only kernel requests, `llm.measure` and a `measure` module in scripts; see `docs/notes/layout.md` | Numbers for the questions models misjudge from pictures |
| `check(scope)` | `check_geometry`, `check_plan`, spec findings, the acceptance list | Measurement on demand, as findings with numbers |
| `part(query)` / `place(part, at, mate)` | the parts library (§6.9) | Real parts as solids with interfaces and keep-outs, placed by mate |
| `fit(reference)` | the parts placed from §6.9 | Clearance, interference, keep-outs and port access against real geometry |
| `manufacture(process)` | new: overhangs, minimum wall, hole sizes, fit tolerances | A part that prints on the first try; arithmetic, so Intuition CAD's to own |
| `render(views)` | review sheet, front/right/top, section, dimensions drawn on | Perception from several angles, beside the numbers, never instead |
| `research(question)` | `web_facts.py`, fixed per §6.4 | Real dimensions with sources |
| `snapshot` / `rewind(n)` / `undo` | session, rewind | Cheap exploration and recovery; branching (§6.2) |
| `edit(param, value)` | the parametric fast path | Changes without a rebuild |
| `ask_user(question)` | `pipeline.ask_user` | Clarify instead of guess |
| `done(summary)` | gated by the acceptance list (§6.2) | Ends the run |

**Script postconditions.** A script bypasses every per-action guard, and the
kernel returns an unchanged solid for an impossible shell and an invalid one
for an oversize fillet. So after every script the harness checks, and
reports as a refusal: the solid is valid; the volume changed in the direction
the agent declared; body and lump counts are what it declared; openings added
or lost. The agent declares the expected change with the call. Every script
is logged by shape, and a pattern that recurs becomes a candidate catalog
action.

**Built (MAX-45):** `script(code, expect)` for the one agent, as
`guarded_script.py` and `kernel/athena_kernel/guard.py`. The postconditions are
checked inside the kernel's transaction, so a miss really rolls back: validity of
every touched body (always), the volume's direction and amount, the body count,
extents, disjoint pieces and through-holes (what is not declared must not
change). Scripts are logged by shape. A script is a replayable recipe entry.
Not built: a script's postconditions are not read by `check` or the acceptance
list, and a recurring shape is only listed, never turned into an action.

### 6.2 What makes it more than an MCP

*Kind: grows, except that refusing `done` is a stopgap (§3.1).*

1. **A contract for "done".** At the start the agent turns the brief into a
   short checkable list (the same shape as §4.4, but its own). `check`
   reports against it after every operation. `done` is **refused** while a
   measured item fails, unless the agent names the item it is giving up and
   why. A run that gives an item up ends not done, and the ledger and the UI
   say so. This is the vase fix.
2. **Branching.** The kernel makes snapshots cheap: try two ways to build a
   feature, measure both, keep the better. A bare agent in Fusion pays for
   every dead end in timeline mess.
3. **Verified facts in, measured facts out.** Research results and data
   tables arrive with sources; `state`, `measure` and `check` return numbers.
   The model never has to read a size off a picture.

**Built (MAX-44):** the contract above for the one agent, as `acceptance.py`
and the `accept` tool. Nine kinds (`bodies`, `size`, `volume`, `faces`,
`through_holes`, `clearance`, `interference`, `wall`, `stated`); the harness
adds one item the agent cannot leave out, "no blocking finding from `check`".
`done` is refused with the failing items and their numbers; `give_up` names an
item and a reason and the run ends `not done`. Not built: the item kinds that
need a feature count the state does not export (eight ribs is measured today
as a face count, not as eight ribs), and the pipeline has no list.

### 6.3 Exposure

*Kind: grows (§3.1).*

Build it as an **MCP server** over the same code, as well as inside the
Intuition CAD app. Then condition B can be run from any MCP client, and Intuition CAD's
toolset can be compared with a bare Fusion MCP on equal terms.

**Built (MAX-46):** `athena_mcp.py`, a stdio MCP server over the one agent's
own tools: the specs are `one_agent.tools()` and the handlers are
`one_agent._Run`, so a catalog action or a harness guard reaches a client with
no second edit. Kernel backend only. Over what the one agent has, `ask_user`
is gone (the client asks the person), `begin` opens a run on a request
(`new_design: true` starts an empty part; any other tool opens one by itself),
and `render` returns the iso view. A run is `pipeline._metered_run`: it ends at
an accepted `done`, or when the client disconnects (`not done` if it built
without one), and writes the same log, `summary.txt`, ledger row (condition
`B`) and saved design. `done` is refused while a measured acceptance item
fails; `script` is rolled back on a missed declaration; `rewind` replays.

Register it in a client (Claude Code `.mcp.json`, or `claude mcp add`):

```json
{"mcpServers": {"athena": {
  "command": "python3",
  "args": ["/path/to/athena/athena_mcp.py"]}}}
```

It needs the CAD kernel (`kernel_client.find_kernel`, or `AI_CAD_KERNEL`) and
no API key: the model is the client's. The protocol is `mcp_stdio.py`, shared
with condition K's `benchmark/kernel_mcp.py`; neither uses the `mcp` package.
Tests: `test_athena_mcp` (the list is the one agent's, no kernel) and
`test_kernel_athena_mcp` (a stdio client against the real kernel).

**Not built:** the read-only `measure` queries as tools (the one agent has
none either; the acceptance list uses them behind `done`); the client's model
in the ledger row (the row names this process's configured model); a live run
from a real MCP client with a real model.

### 6.4 Knowledge as data, not prompt text

*Kind: the tables grow; the research fix is a stopgap (§3.1).*

Parts with a body (boards, devices, fasteners, motors) live in the parts
library as solids (§6.9). The tables below hold the rest: rules, fits
and process numbers.

The Pi 5 case works because of data, not prompts. Grow that into tables the
agent queries through a tool, each row with its source:

- **Boards and devices**: outline, mounting holes, connectors and buttons
  with positions (today's `BOARDS` / `CONNECTORS`, extended).
- **Fasteners and inserts**: clearance, tap and heat-set bore sizes by thread.
- **Fits and tolerances**: by process and fit type.
- **Process rules**: minimum wall, overhang angle, bridge length, by process.

And fix research, which currently marks irrelevant pages VERIFIED:

- Rank sources (manufacturer drawings and datasheets first) and drop pages
  whose subject is not the device asked about.
- Cross-check each value against a second source and a plausible range; a
  value with one source is reported unverified.
- A verified value can be written back to the tables, with its sources, so
  the next run starts from it.

### 6.5 Output: a parametric model

*Kind: grows (§3.1).*

A bare MCP leaves a Fusion timeline of whatever the model happened to do.
Intuition CAD's output is a replayable recipe with named parameters, editable
without a rebuild (`rewind`, `REWIND.md`), exported to STEP and STL, and
built on Intuition CAD's own kernel with no Fusion needed. That and the Mac app are
the product; the agent is what fills them.

### 6.6 Condition B2 — an Opus lead with Haiku workers

*Kind: the kernel pool grows; the Haiku workers are a stopgap (§3.1).*

The bet: most of a run's tokens go to bounded tasks a cheaper model can do,
and several of those tasks are independent. If so, an Opus lead that hands
them to Haiku workers running in parallel matches B on Opus for pass rate,
at a cost nearer Haiku's and in less wall clock.

This is **not** the ten-agent pipeline with better models. The pipeline runs
fixed stages in a fixed order on every run, and the hand-offs between them
are where the 27–56 minutes goes. In B2 the lead decides whether to delegate,
what, and to whom. It is B's toolset plus one tool:

`delegate(tasks)`: a list of briefs, each `{kind, brief, snapshot, model}`,
run in parallel. Each worker gets its own kernel session forked from
`snapshot`, the tools its `kind` allows, and a budget. It returns a
structured result: findings with numbers, or a built variant's snapshot id
and its measured state. The worker's transcript goes to the log, not to the
lead.

**Delegated to Haiku** (bounded, checkable, often independent):

| Kind | What the worker does | Why it suits a worker |
|---|---|---|
| `research` | One fact per worker (a board's hole spacing, a port's position, a thread's bore), with sources | Facts are independent; two workers on the same fact give the cross-check §6.4 needs |
| `variant` | Build one feature one way from a shared snapshot | The harness measures each variant; the lead picks by numbers, not by reading code (§6.2, branching) |
| `component` | Build one part of an assembly (lid, base, pin) to a stated interface | Parts are independent until they are joined |
| `diagnose` | Read a refused action or failed script and the state; return the cause in one line | Saves the lead reading the whole error and state |
| `extract` | Pull dimensions out of a datasheet, drawing or photo | Already a separate model call today (§5's model table) |

**Kept by the lead** (judgement, where a worker's mistake compounds):

- The acceptance list, the plan, and every call on whether the part is done.
- Choosing between variants, accepting or rejecting a worker's result.
- Joining components, and any sequential work on one body (a shell follows
  the solid it shells; that does not parallelise).
- Anything a worker failed twice: it comes back to the lead, not to a third
  worker.

**Kept by no model**: checking and measuring. `check`, `measure` and the
acceptance list are arithmetic, for the lead and the workers alike.

**What has to be built first:**

- **A kernel pool.** `kernel_client.Kernel` already runs one process with its
  own settings folder and autosave, and the server has `save_document` /
  `open_document`, so a snapshot can be forked into a second process. But
  every bridge call in `llm.py` goes to the one `kernel_client.shared()`
  instance, which handles requests one at a time behind a lock. B2 needs a
  pool of `Kernel` instances, a fork from a snapshot into one of them, and
  per-session render and autosave paths. B2 runs on the kernel, as K and B
  do (§4.3).
- **Worker briefs.** A worker needs a tight brief: the snapshot, the slots,
  the one thing to do, the result shape. The research and diagnosis prompts
  in `agents/` are the starting point; the pipeline stages are not.

**How it is measured**, on the same briefs and scorer as A and B:

| Comparison | Question | B2 earns its place if |
|---|---|---|
| B2 vs B, both led by Opus | Does delegating cost quality? | Pass rate within noise of B's (3 runs each, per brief) |
| B2 vs B on Opus | Is it cheaper and faster? | Lower dollars **and** lower wall clock per passing part |
| B2 vs A and B on Haiku | Does the Opus lead buy what Haiku alone lacks? | Higher pass rate, at a cost per passing part a user pays |
| B2 vs A on Opus | The headline claim | Higher pass rate at lower cost per passing part |

Recorded per run, beyond §4.4: tokens and dollars split by lead and workers,
tasks delegated by kind, worker results the lead rejected, tasks that came
back to the lead, and the wall clock saved by parallelism (the sum of worker
time minus the time the workers actually took). **Lead tokens spent fixing
worker output** is the number that decides it: if it eats the saving, B2
loses to B.

**What is built (`delegate.py`, MAX-30 steps 1 and 2; nothing run live).**

- `AI_CAD_AGENT=one` plus `AI_CAD_DELEGATE=1` (or `AI_CAD_CONDITION=B2`) adds
  the `delegate` tool and a paragraph to the lead's prompt, and the ledger
  row's `condition` is `B2`. One function (`providers.delegate_selected`)
  decides both, and an explicit `AI_CAD_CONDITION=B` withholds the tool, so a
  B2 run cannot be recorded as B. The scorer reads a STEP file and has no
  per-condition code, so B2 is scored exactly as B is.
- Simpler than the sketch above: a task is `{kind, instruction, design?}` (no
  snapshot ids, no per-task model). A build worker gets a FORK of the lead's
  design by name (`kernel_pool`), and returns a recipe fragment (the catalog
  actions it ran, with their arguments) plus what the harness measured on the
  copy; the lead applies a fragment by running those steps itself. Worker
  model: `providers.worker_model()`, the table's `low` (Haiku) unless
  `AI_CAD_WORKER_MODEL`. A worker's tools: `report`, and per kind `fetch`
  (research, extract), `state` and `check` (kernel kinds), `measure`
  (diagnose), the action tools (variant, component). No `done`, `ask_user`,
  `rewind`, `script` or `accept`.
- Caps: tasks per call are the pool size (`AI_CAD_KERNEL_POOL`, default 3),
  12 per run, 12 model calls and 240 s per worker. A crash, timeout, turn cap,
  full pool or failed fork is a one-line failure that changes nothing; a build
  worker that built nothing offers no fragment.
- Metering: worker calls are in the same usage table as the lead's, under
  `worker:<kind>`, so they count against the run's token and call ceilings. The
  ledger row has `delegated`, `worker_model`, `worker_tokens`, `worker_calls`
  (`tokens` and `calls` include the workers; the lead's are the difference).
  Old rows read as 0 / "".
- Proved: `tests/test_delegate.py` (scripted lead and workers at the SDK
  boundary, fake pool) and `tests/test_kernel_delegate.py` (real kernel and
  pool: two workers build different variants in two live kernel processes while
  the lead's volume is unchanged, until the lead applies one).

**Not built, and not claimed:** whether B2 is better or worse than B or A
(needs the baseline, MAX-38, and an Anthropic key); the §6.6 per-run figures
beyond the four above (tasks by kind, results the lead rejected, lead tokens
spent fixing worker output, wall clock saved); a persisted snapshot a worker
could return and the lead adopt (a fragment is replayed instead); delegating
before anything is built (a fork needs a design the kernel holds); research
facts are checked by quote against the fetched page, not by `research.verify`'s
source ranking and cross-check.

### 6.7 A general core API, with part kinds as a library

*Kind: the core API grows; the part-kind library is a stopgap (§3.1).*

**The problem.** The catalog's 43 actions were built for models that could
not write geometry: each brief they failed on became an action. That was
right for those models. For a frontier model it is an odd, narrow
vocabulary to think in.

- **About 17 are named after one kind of part.** Vessels: `revolve_profile`
  (rim and foot diameters), `revolve_curved_profile` (bulge), `clear_void`
  (all three removed, OBJECT_TOOLS.md step 4).
  Mugs: `sweep_handle`. Bands on a round body: `flute_band`, `groove`,
  `radial_ribs`, `perforate_surface`. Case macros: `enclosure`
  (removed, OBJECT_TOOLS.md step 3), `hinge`, `pin_socket`. Gears: `spur_gear`, `stack_gear`,
  `gear_train`, `assemble_gears`.
- **The general ones are narrower than they look.** Most shapes start on a
  horizontal plane at a `base_z`; only `face_pocket`, `rod` and `angled_cut`
  work in another direction. Four extrudes (rectangle, polygon, ellipse,
  outline) and five cuts (pocket, slot, hole, counterbore, face pocket) are
  each one operation with a different profile. `loft` joins two circles and
  nothing else.
- **Edges are picked by a few words.** `fillet_edges` and `chamfer_edges`
  take `where` = `all`, `top`, `bottom` or `vertical`
  (`helpers.pick_edges`). "The edges of the opening" or "the face the user
  picked" cannot be said.
- **Surface features make the model describe the body.** `radial_ribs`,
  `flute_band`, `perforate_surface` and `groove` take
  `surface_dia_bottom_mm` / `surface_dia_top_mm`, which describe a straight
  cone. That is why the vase's ribs could not be built: the kernel knew the
  bulging surface, and the action asked the model for two diameters instead.
- **Missing:** a profile with arcs and splines on any plane or face, sweep
  along a path, loft between arbitrary profiles, mirror, move and rotate,
  split by a plane, offset and thicken, draft, countersunk and threaded
  holes.

**1. The core operations.** One operation per CAD concept, in any
orientation, each keeping the guards the kernel already has (a valid solid,
volume changing in the declared direction, a refusal instead of a silent
failure):

| Operation | Covers today's |
|---|---|
| `profile(plane_or_face, segments)` — lines, arcs, circles, splines, rounded corners | the shape half of every extrude and revolve |
| `extrude(profile, distance, operation)` | `extrude_rectangle`, `extrude_polygon`, `extrude_ellipse`, `extrude_outline`, `cut_pocket`, `slot_cut`, `face_pocket` |
| `revolve(profile, axis, angle)` | `revolve_outline` (and `revolve_section`; `revolve_profile` and `revolve_curved_profile` were removed) |
| `sweep(profile, path)` | `sweep_handle`, `rod` |
| `loft(profiles)` | `loft` |
| `boolean(target, tool, operation)` | `combine` |
| `shell(body, faces, wall)` | `shell_body` (`clear_void` was removed) |
| `fillet(edges, r)` / `chamfer(edges, d)` | `fillet_edges`, `chamfer_edges` |
| `hole(face, centres, kind)` — simple, counterbore, countersink, thread | `hole`, `counterbore` |
| `pattern(features, linear / circular / along a path)` | `pattern_rectangular`, `pattern_circular` |
| `mirror(features, plane)`, `transform(body, move, rotate)` | — |
| `split(body, plane_or_face, keep)` | `angled_cut` |
| `offset(face, distance)`, `thicken(face, wall)`, `draft(faces, angle)` | — |
| `text(face, string, depth)` | `emboss_text` |
| `parameters(names, values)` | `user_parameters` |

Components, joints, limits and links (`make_component`, `joint`,
`joint_limit`, `motion_link`) are already general and stay as they are.

**2. Selectors instead of fixed words.** Every operation that takes faces or
edges takes a selector, resolved by the kernel against the body as it is
now and reported back with what it matched ("4 edges, 47.0 mm each"):

- by geometry: `faces(normal="+X")`, `faces(at="max Z")`,
  `edges(parallel="Z")`, `edges(kind="circle", dia_mm=3.2)`
- by relation: `edges(between=(face_a, face_b))`, `edges(of=face)`,
  `faces(made_by=step)` (the recipe step that made them; `face_origin.py`
  already answers this for several actions)
- by the user: `picked(n)`, the faces chosen in the Mac app (`faces.py`)

A selector that matches nothing, or more than the agent said to expect, is a
refusal, as today's `where` already is.

**3. Features that follow the body.** Ribs, flutes, perforations, grooves
and knurls are placed on the body's real surface, which the kernel reads.
The agent states what it wants (count, width, depth, from and to heights);
it never states the surface's diameters. A guard that refuses one says
which part of the surface did not fit and by how much, not a generic depth
complaint. This is item 3 of `PROMPT_FRONTIER_PIVOT.md` (the vase), done
once for every surface feature.

**4. Part kinds as a library on the core.** Enclosures,
hinges, pin sockets and gears hold real knowledge: lid fits, knuckle
clearances, involute teeth. They become library functions written in core
operations, which the agent can call, read or ignore. They are no longer
the vocabulary it has to think in. Each is documented with what it builds
and what it assumes, and each records into the recipe as its own core
operations, so a user can edit one feature inside it.

**5. The shape: a Python API, not 43 tool schemas.** On the kernel an action
is already a Python function in `kernel/athena_kernel/ops.py`. Frontier
models write Python against a well-documented API far more reliably than
they fill in many forms with odd fields, so the main way to build becomes
`script(code)` calling the core API, with the guards inside the API's
functions. Every core call records into the recipe with its arguments, so a
script made of core calls replays and edits like today's actions. Code that
reaches past the API (raw FreeCAD or OpenCASCADE) is recorded as a script
step: it replays, but it has no named parameters to edit, and the log
counts it (§6.1).

The names and style are modelled on **CadQuery or build123d**: open-source
Python CAD libraries on OpenCASCADE, the kernel FreeCAD uses, which models
already know from training data. Whether to adopt one or only borrow its
vocabulary is open (§9): neither its licence nor whether it runs inside
Intuition CAD's FreeCAD process has been checked.

**What must not break.** Four modules read action ids and slots directly:
`plan_repair.py` (29 references), `design_checks.py` (33), `face_origin.py`
(5) and `rewind_edit.py`, along with `pipeline.py` and the agents. Saved
sessions hold recipes of today's ids. So:

- Each of today's 43 actions is re-implemented as a library function over
  the core, **with the same id and slots**, so saved recipes replay and the
  checks keep working.
- The checks then move one at a time from reading slots to reading measured
  geometry (a hole is found on the part, not in the `hole` action's slots),
  which they need anyway once a script can make a hole.
- The old ids stop being tools the agent is shown as soon as the core and
  library cover them. They are deleted only when nothing reads them (§8).
- The core API is built on the kernel only. Fusion is frozen and then
  removed as a backend (§4.3, `CAD_BACKEND.md` §11), so no core operation
  gets a Fusion template, and the old ids' Fusion templates go with it.

**How the switch is measured**, on the search set, as one more change in
the benchmark:

- **Before:** the §4.1 failure list tags each failure that needs an
  operation the catalog lacks (sweep, loft between profiles, off-axis
  features, a feature on a curved surface). That is the gap the core is
  meant to close.
- **B with the catalog against B with the core**, same model and briefs:
  pass rate; tool calls and tokens per passing part; refusals per run;
  scripts that reach past the API (falling means the core covers more);
  prompt size.
- **No regression on covered families.** The Pi 5 case, the mug and the box
  must pass as often as before, and `test_kernel`, `test_kernel_gears` and
  `test_kernel_pipeline` stay green with every old id replaying through the
  library.
- **Improvement on uncovered families.** The vase with ribs, the bracket
  with a gusset, the cable clip and the knob are where the core has to earn
  its place.
- **Every core guard broken on purpose** and its test seen to fail, as for
  every guard before it.

### 6.8 Outcome data

*Kind: grows (§3.1).*

Everything else in this note can be copied by someone with the same models
and enough time. Outcome data cannot: it accumulates only where parts are
designed and then made.

**What a record is.** One row per part a user makes: the brief, the recipe,
the measured state, the acceptance list and its results, the process
(printer, material, settings if given), and what happened: printed or not,
fitted or not, and by how much ("lid 0.4 mm tight", "USB-C port 1 mm low").
A record with a measured miss is worth more than one that says "fine".

**The edit stream.** In an editor (§6.10) there is a second kind of record,
and it arrives long before anything is printed: every proposed edit and
what the user did with it. Accepted, rejected, undone later, or accepted and
then changed by hand, which says what they actually wanted. Each record
holds the part before, the request (words, picked faces, level), the
proposal and its measured diff, and the user's response. It costs the user
nothing, because accepting and rejecting is already what they are doing.
This is the signal Cursor's own models were trained on, and it is the
fastest of Intuition CAD's data to accumulate: one session yields dozens of
records, where a printed part yields one.

**How it is collected.** It has to cost the user seconds, or it will not
happen:

- Edits: recorded as they happen; nothing is asked.
- After an export, the app asks once, later, "did it fit?", with the
  part's acceptance items as the choices and a field for a number.
- A photo of the made part next to the render, compared by the user, not
  graded by a model.
- Opt-in only, stated plainly, with the user able to see and delete their
  records. A design is the user's property; Intuition CAD keeps the measurements
  and outcome only with consent.

**What it feeds**, each of which grows with use:

- **The suite** (§4.6): every reported miss becomes a brief with the
  real-world acceptance item that failed.
- **The data tables** (§6.4): a device dimension that real parts keep
  missing by the same amount is corrected, with the outcomes as its source.
- **Process knowledge**: per printer and material, the clearance that
  actually fits and the wall that actually holds, learned from outcomes
  instead of assumed. `manufacture` (§6.1) reads it.
- **Evaluation and, later, training** of the agent itself, the part no
  other tool can match.
- **The editor's own measure** (§6.10): accept rate per level, and which
  kinds of edit get rejected, decide what to improve next.

**What it needs before it is worth anything:** users. The edit stream starts
with the first session; printed outcomes need users making real parts,
which makes them the slowest of the four to start and the hardest to copy
once started. Nothing is built for it in this plan beyond the ledger columns and
the record format; its design is its own note once there are users (§9).

### 6.9 The parts library: the real world as solids

*Kind: grows (§3.1).*

This is the second of §1's four things, built out. No model will hold the
exact position of a phone's buttons or a board's mounting holes in its
weights, and reading them off the web is how the iPhone case went wrong. A
library of real parts as verified solids is something Intuition CAD builds up and
keeps; every entry stays useful however good the model gets.

**What exists today.** `design_knowledge.BOARDS` holds 5 boards (Pi 5,
Pi 4, Pi 2/3, Pi Zero, Arduino Uno) and `CONNECTORS` 11 connector types,
as numbers in Python. `plan_repair._board_case_layout` turns a board into
posts and openings, which is why the Pi 5 and Pi 4 cases pass 83 of 83 and
92 of 92. There are no solids, no phones, no fasteners, no motors, and a
part not in those two tables gets none of that help. (`KNOWN_OBJECTS` is a
list of object words such as "mug" and "hinge", not parts.)

**What an entry is.** One real, purchasable part:

- **A solid**, simplified for fit: the outline, the features that touch a
  design (ports, buttons, holes, shafts), nothing cosmetic.
- **Interfaces**, each named and placed: mounting holes (position,
  diameter, thread), ports (position, facing direction, and the
  **envelope** of the plug and cable that must clear the case), buttons
  (position, travel, the force side), shafts and bores, mating faces.
- **Keep-out zones**: space that must stay empty for the part to be used
  (a plug's overmould, a cable's bend radius, a finger reaching a button,
  airflow over a heatsink).
- **Parameters and tolerances**: the key dimensions by name, each with its
  stated tolerance.
- **Sources per value**, and a status: verified (two independent sources
  agree, or measured), single-source, or corrected by outcomes (§6.8).
- **Revision and variants**: a Pi 5 is not a Pi 4; an iPhone 16 is not an
  iPhone 16 Pro. A part names its revision; variants that share a body share
  an entry.

**Categories**, roughly in the order briefs ask for them:

| Category | Examples | What a design does with it |
|---|---|---|
| Boards and modules | Raspberry Pi, Arduino, ESP32, sensor breakouts | Case, mount, standoffs, port openings |
| Devices | Phones, tablets, controllers, cameras | Fitted cases, stands, mounts, docks |
| Connectors and ports | USB-C, HDMI, barrel jack, JST | Openings with plug clearance |
| Fasteners and inserts | ISO metric screws and nuts, heat-set inserts, magnets | Clearance and tap holes, bosses, pockets |
| Motion | Bearings, shafts, servos, NEMA 17 steppers | Bores, mounts, shaft fits |
| Power | 18650 and LiPo cells, battery holders, switches | Compartments, contacts, access |
| Interface | Displays, buttons, encoders, LEDs | Windows, cut-outs, light pipes |
| Structure | 2020 aluminium extrusion, standard tubes and rods | Brackets, clamps, joints |

**How the agent uses it.** Three tools beside §6.1's:

- `part(query)` finds an entry and returns its interfaces, keep-outs and
  key dimensions as numbers, with sources and status.
- `place(part, at, mate)` puts its solid into the design as a **reference**
  (used for fit, not exported) or a **component** (it goes into the bill of
  materials). Placing by mate ("screw into this boss", "board on these
  posts") is how the parts library uses the core API's selectors (§6.7).
- `fit` (§6.1) measures the design against every placed part: clearance,
  interference, keep-outs violated, ports reachable, buttons pressable,
  screws engaging their holes to the stated depth.

Interfaces drive features: "an opening for this board's USB-C" becomes a cut
sized from the plug envelope plus a clearance, on the face it points
through. That is `_board_case_layout`'s idea generalised from 5 boards to
every part with interfaces, and written once instead of per family.

A design that places parts exports a **bill of materials** with the parts
and their fasteners, so what was designed can be bought and assembled.

**How it is built and kept right.**

- **Sources, ranked**: manufacturer mechanical drawings and datasheets
  first, published standards (ISO, DIN) for fasteners and fits, then
  measured parts. Manufacturer CAD files are used only where their terms
  allow it; many do not allow redistribution, and that is checked per
  source, never assumed.
- **Verification**: a value is verified when two independent sources agree
  or it is measured; anything else is shown to the agent and the user as
  single-source. The research tool (§6.4) proposes entries; it never marks
  them verified on its own.
- **Outcomes correct it** (§6.8): a port that real cases keep missing by the
  same amount is a wrong value, and is corrected with the outcomes as the
  source.
- **Users can add parts**, measured with calipers. Private by default;
  shared only with consent and after verification.
- **The tests**: every entry's solid is built on the kernel and checked
  against its own stated dimensions, and every interface against its
  solid (a port must sit on a face, a hole must go into material), so a
  typo in an entry fails the suite.

**What it replaces.** `BOARDS`, `CONNECTORS` and `_board_case_layout` move
into the library and its interface-driven features, with the Pi 5 and Pi 4
cases as the regression test (83 of 83 and 92 of 92 must still pass).
Research stops being the first place dimensions come from and becomes the
way new entries are proposed.

**How it is measured:**

- **Briefs that name real parts** in the suite (§4.6): a Pi case, a phone
  case, a NEMA 17 bracket, a battery box. Acceptance items are about the
  real part: "USB-C opening centred on the port within 0.3 mm", "M3 screws
  engage 6 mm", "the button is pressable".
- **B with the library against B without it**, same model and briefs:
  pass rate on those items, research calls per run, and how often a
  dimension came from a single source.
- **Coverage, from the ledger**: the share of real briefs that name a part
  the library has. That number says which category to grow next.
- **Accuracy, from outcomes** (§6.8): parts whose designs keep missing in the
  real world, ranked, are the first to re-verify.

### 6.10 The product is the editor: Cursor for CAD

*Kind: grows (§3.1). An editor is environment for the person, as the
kernel is for the agent; a better model makes every level of it better.*

Cursor did not win by having a smarter model. It won by being the editor
people work in, with AI at every level of an edit. Intuition CAD's product is the
same thing for CAD: the Mac app is where the part lives, and the agent is
something the user works with inside it, not a service they send a brief to
and wait for.

`CURSOR.md` (2026-08-06) mapped Cursor's seven decisions onto Intuition CAD in the
Fusion era. Most of its ranking has since been built or overtaken (the
parametric fast path is `revise.py`; carrying a design forward is
`rewind`/`amend`, `REWIND.md` and `CHANGES.md`; `@` mentions are
`mentions.py`; selection as context is face picking, `faces.py` and
`face_origin.py`). This section is the plan from here, and says where it
departs from that note.

**The unit of work is the edit.** Most of what a user does is change a part
that exists. A from-scratch design is one kind of edit (to an empty part),
and the rarest.

**Four levels**, each with its own latency budget, because each sits in a
different loop. The budgets are targets to measure against (§4.7), not
measurements:

| Level | Cursor's | What the user does | What answers | Budget |
|---|---|---|---|---|
| 1 Suggest | Tab | Nothing: the app proposes the next feature (bosses for the screws just placed, the opening a placed board's USB-C needs, a fillet on the sharp edge of a printed part) | Mostly no model: the parts library's interfaces (§6.9), process rules (§6.4), the checks; a model may rank them | under 1 s to show |
| 2 Inline edit | Select and describe | Picks faces, says "3 mm thicker" or "move this hole to the port" | The fast path or a rewind edit, which need no model; at most one call to say which step and value | a few seconds |
| 3 Change | Composer | Asks for a change spanning several features ("add a lid with a hinge") | The agent with the toolset (§6.1), on the part as it is | under a couple of minutes |
| 4 Agent | Agent mode | Asks for a design, or a large rework | The agent, possibly with workers (§6.6), on a snapshot, while the user keeps editing | minutes |

**Every proposal is a diff, verified before it is shown.** The user may not
read the recipe, let alone code (`CURSOR.md`, Part 2), so the diff is what
they can judge:

- **Geometry**: before and after, overlaid; material added and removed
  shown apart.
- **Recipe**: the steps changed, added and removed, in words, with numbers.
- **Measured effects**: size, volume, thinnest wall, fit against every
  placed part, which acceptance items changed state, and any check that
  newly fails.
- **Accept, reject or adjust**, per change where a proposal has several.
  Everything is undoable, and the recipe is the history: a user can go back
  to any accepted state, branch from it and compare.

The proposal is built and checked on a fork of the part before the user
sees it: `CURSOR.md`'s shadow workspace, which on the kernel is a snapshot
in another kernel session (the pool in §6.6), not a second document. A
proposal that fails a blocking check is fixed or withdrawn, never shown as
if it worked.

**The person edits directly too.** In Cursor you still type code; in a CAD
editor you still drag a dimension. The user and the agent edit **the same
recipe** through the same core API (§6.7), so an edit by hand and an edit by
the agent are the same kind of thing: undoable, diffable, recorded. Direct
manipulation, in the order users reach for it: change a parameter's value,
drag a dimension on the part, move or rotate a body or placed part, place a
part from the library, sketch a profile with constraints.

**Project context the user owns.** `CURSOR.md` §3.6's project rules file
(`ATHENA.md`: printer, nozzle, material, preferred walls, "no supports"),
read on every request and unable to silence a blocking check; the parts
placed in the design; project files; answers the user has given before,
offered as defaults.

**What the app has and lacks** (2026-10-23):

| Has | Lacks |
|---|---|
| The part drawn from the kernel's own mesh (`PartView.swift`) | A diff view: before and after overlaid, with measured effects |
| Face picking, said in words and millimetres (`PartPicking.swift`, `faces.py`), and which step made a face (`face_origin.py`) | Accept, reject and adjust on a proposal; revert to any accepted state |
| `@` mentions of parts, project files and the photo in the message box (`PromptEditor.swift`, `mentions.py`) | Level 1 suggestions |
| A sketch and annotation canvas over the render (`Canvas.swift`, `CANVAS.md`) | Changing a parameter or dragging a dimension on the part |
| Parametric edits with no model (`revise.py`); rewind and amend edits to the recipe (`rewind_edit.py`, `plan_diff.py`) | Moving and rotating bodies; placing a library part by mate |
| The conversation with the lead, the design list, the timeline | A CAD sketcher with constraints |
| | A project rules file and remembered answers |
| | Proposals built on a fork before they are shown |

**Where this departs from `CURSOR.md`:**

- *"Do not copy autocomplete; there is no typing loop."* True when a user
  wrote one brief and waited. In an editor where people edit by hand there is
  a loop, so level 1 is in, built first from the parts library and the
  rules, which need no model.
- *"No background agents: one Fusion document cannot branch."* The kernel
  can: a level 4 request runs on a snapshot in its own kernel session and
  comes back as a diff.
- *"The add-in is the owned environment."* The kernel is (`CAD_BACKEND.md`).
  The Fusion items in that note's §3.7 no longer apply to the product.

**Order**, trust first, because a tool that is sometimes wrong is usable
only when being wrong is cheap (`CURSOR.md`, decision 4):

1. Diff, accept, reject and revert, on the edits that already exist
   (fast path, rewind, amend).
2. Inline edits from picked faces, served without a model where the fast
   path or a rewind can.
3. Direct parameter and dimension editing; move, rotate, place.
4. Proposals built on a fork before they are shown.
5. Level 1 suggestions from interfaces and rules.
6. The constrained sketcher.

**The hard part, honestly.** Cursor started from VS Code, a mature editor it
got for free. Intuition CAD's editor is a SwiftUI app over a headless kernel, and
enough direct-manipulation CAD that users do not leave for Fusion to finish
a part (above all the sketcher) is the largest build in this note. The
competition is Fusion and Onshape with copilots added: mature editors with
AI bolted on. Intuition CAD's bet is the reverse, and its risk is that they close
the AI gap faster than Intuition CAD closes the editor gap. Which edits users leave
Intuition CAD to make is the number that shows it (§11).

### 6.11 The model picker

*Kind: grows (§3.1). It is how a better model becomes a better Intuition CAD on
the day it ships.*

Cursor lets a user choose the model and adds new ones as they are released.
Intuition CAD does the same, with one rule Cursor needs less: **a model is on the
list only once it has passed the suite** (§4.6). The list is a statement of
what Intuition CAD has measured, not of what exists.

**What exists today.** `providers.py` holds the model configuration as one
object, so a second host is a new `Provider`, not a branch in the call path
(`docs/notes/runtime-and-ui.md`, **A provider is not a model name**). There
is one provider, NVIDIA, and the app has no model setting
(`SettingsView.swift`). §5's model table is where the picker plugs in.

**Auto is the default.** Most users should never choose. Auto picks a model
per level of the editor (§6.10), because the levels want different things:

| Level | What Auto wants | Starting choice |
|---|---|---|
| 1 Suggest | Speed and cost; most suggestions need no model at all | the fastest model on the list, when one is needed |
| 2 Inline edit | Speed; at most one call | the fastest model that passes the edit briefs (§4.7) |
| 3 Change | Judgement on several features | the model with the best pass rate at a cost per passing part users accept |
| 4 Agent | The best result | the model with the best pass rate; the lead in B2 (§6.6) |

The starting choices come from the suite. Once there are users, the edit
stream (§6.8) tunes them: accept rate per model, per level, per kind of
request. Auto then routes to what users actually accept, not to what a
benchmark guessed.

**The list is short and measured.** Two to four models besides Auto, each
shown with what was measured on the latest suite run:

- pass rate on the acceptance items, for designs and for edit briefs;
- typical cost per design and per edit;
- typical time to a result, per level;
- **Recommended** on one of them.

Choosing by hand matters mostly at level 4. The picker applies to the
conversation it is chosen in, and Auto stays the default for new ones.

**A new model joins only after the suite.**

1. A model is released. It is added to the model table in a branch, with
   its provider.
2. The search set runs on it (§4.6): designs and edit briefs, at every
   level it might serve.
3. It joins the list if it clears the bar: no worse than the
   Recommended model on pass rate at its level, or as good at a clearly
   lower cost or time. Otherwise it is recorded in the ledger and left off,
   with the reason.
4. Auto's choices are recomputed from the new table.

The goal is the same day for a strong model: the suite is the only thing
between a release and the list, and it is automated (§4.6).

**Retired models are handled, not discovered.** This project has met both
failures: NVIDIA retiring a model outright (HTTP 410 with an end-of-life
date) and a documented model the account could not call (404). So:

- A model whose provider announces an end-of-life date is marked on the
  list with that date, and Auto stops choosing it.
- A model that returns 410, or 404 for the account, is taken off the list
  at once. A conversation that had chosen it falls back to Auto, with a
  one-line notice saying which model replaced it and why. A run in progress
  finishes on the fallback instead of failing.
- A model that keeps failing for transient reasons (429, 5xx) is not
  removed; the provider's retry budget (`providers.py`) is for that. It is
  shown as degraded, and Auto routes around it.

**The list is served, not built into the app.** A small signed file Intuition CAD
publishes holds the list: each model's provider, id, the levels it may
serve, its measured results, Auto's choices, and any end-of-life date. The
app fetches it at launch and keeps the last good copy. So a model is added,
or retired, without an app release.

- **Offline or unreachable**: the last good copy is used, and the copy
  shipped in the app if there is none.
- **A model the app cannot use** (a provider this version does not know):
  left out of that app's list, never shown as broken.
- **Signed**, so a tampered list is refused and the last good copy kept.

**What it costs.** Every model on the list is another column in every suite
run, which is the strongest reason to keep the list short. And a weak model
on the list makes Intuition CAD look weak; the measured results and the
Recommended mark are the defence, and so is leaving models off.

**Who pays: Intuition CAD** (decided 2026-10-23, Q12). Users do not bring their own
API keys. Model use is part of what they pay Intuition CAD for, as in Cursor. That
decides five things:

1. **A model gateway.** No provider key can ship inside the app: anyone can
   pull a key out of an app bundle. Every model call goes through a service
   Intuition CAD runs, which signs the user in, holds the provider keys, forwards
   the call, meters tokens and dollars per user, enforces the plan's
   limits, and serves the model list above. To the bridge it is one more
   `Provider` with an OpenAI-compatible endpoint, so `llm.py`'s call path
   does not change; that is what the provider object is for. Prompt
   caching, tool definitions and image blocks pass through untouched.
2. **Accounts and plans.** Sign-in in the app, usage per plan, and what
   happens at the limit: Auto moves to cheaper models first, and the user
   is told before anything stops. Expensive models may be limited by plan,
   so the list is also a price list.
3. **Cost per passing part is Intuition CAD's margin**, not just a column in the
   benchmark. Auto's routing and B2's workers (§6.6) are where it is
   controlled, and `budget.py`'s ceilings become per-plan.
4. **Privacy.** Every brief, every project file mentioned with `@` and
   every photo passes through Intuition CAD's servers. That needs a stated
   policy before the first user: the gateway keeps what metering needs and
   nothing else by default, outcome data stays opt-in (§6.8), and the
   providers' own retention terms are ones Intuition CAD can state to users.
5. **Development stays as it is.** The test suite and developers keep
   using keys from `.env` through the same provider switch. The gateway
   is the product's provider, not the only one.

The gateway is a service with its own uptime, security and bills, and the
largest new piece this section adds (§10).

**How it is tested:**

- The gateway: no provider key in the built app (a test searches the
  bundle for key patterns, and is broken on purpose by planting one);
  metered usage agrees with what the provider reports; a user at the
  limit is moved to a cheaper model and told; an expired sign-in is a
  notice, never a failed run.
- The served list: a valid list is used; a tampered, malformed or unknown
  one is refused and the last good copy kept; a model from an unknown
  provider is left out. Each refusal broken on purpose to see its test fail.
- Retirement: a 410 or account 404 mid-conversation falls back to Auto with
  the notice, and a run in progress finishes on the fallback.
- Auto: for each level, the model chosen is the one the table says.
- Live: the next real model release goes through steps 1 to 4 end to end,
  and the time from release to list is recorded.

## 7. Phase 3 — decide from the table

*Kind: instrument (§3.1).*

After the search-set pass:

- **B clearly beats A**: build the product on B. The lead agent becomes the
  single agent. Plan the deletion of the pipeline's stages (§8). Then add
  condition D.
- **B2 matches B's pass rate at lower cost and time**: B2 is the product's
  default, and B (one model, no workers) stays as the fallback when no
  worker kind fits. If B2 loses pass rate, find which worker kind cost it
  (turn one off at a time) before dropping B2.
- **B ≈ A**: find which tools moved any item (remove one at a time and
  re-run). If none did, try porting the pipeline as condition C before
  concluding.
- **Neither beats A by a margin worth the cost**: the harness is not the
  product. The kernel (a closed-source CAD system with its own kinematics)
  and the app may still be; that is a different plan, and worth knowing early.

Then the held-out six, once, for the decision.

## 8. Phase 4 — remove what lost

*Kind: removes stopgaps (§3.1).*

Only after Phase 3, as its own commits, after listing every reference:

- If B wins: `requirementsAgent`, `designPlannerAgent`, `designReviewAgent`,
  `critiqueAgent`, `analysisAgent` as separate stages; the JSON repair path;
  retry escalation tuned to weak models; `_rebuild_warranted` (and #327's
  question with it). Their measured checks survive inside `check`.
- NVIDIA provider, `model_bench.py`'s NVIDIA candidate list.
- The Fusion backend, in the order and with the reference list in
  `CAD_BACKEND.md` §11. It does not wait for Phase 3: it was decided on
  the ledger (§4.3), and only its fillet measurement (step 3 there) can
  hold it back.
- Old catalog ids (§6.7), once no recipe, check or prompt reads them. Saved
  sessions are migrated first, or the ids stay as library functions.
- Prompts: cut the tutorial sections the benchmark shows a frontier model
  does not need. Measure prompt length against pass rate; do not cut blind.

## 9. Open questions for you

1. **Which Fusion MCP is condition A?** Autodesk's own, a community server,
   or one we write to a minimal spec? The result depends on it, and §4.1
   cannot start without it.
2. **The five baseline briefs.** Are the five in §4.1 the right ones? You
   write the acceptance sheets, or review mine.
3. **Spend.** The baseline is about 20 runs across Haiku, Sonnet and Opus; a
   full pass with A, K, B and B2 on one lead model is about 144. What spend is acceptable?
4. **Who scores the visual items blind?** You, or someone else? You built it,
   so blind to condition matters.
5. ~~**Fusion or kernel for the benchmark?**~~ **Decided 2026-10-23:** A on
   Fusion, K, B and B2 on the kernel (§4.3).
6. **Which third-party tool is condition D**, once B beats A?
7. **B2's lead and workers.** Opus lead with Haiku workers as proposed, or
   also Sonnet as the lead? Each lead model is another full set of runs.
8. **The core API's shape (§6.7).** Adopt CadQuery or build123d inside the
   kernel, or write Intuition CAD's own API borrowing their names? Their licences
   and whether they run inside Intuition CAD's FreeCAD process are unchecked.
9. ~~**The core on Fusion.**~~ **Decided 2026-10-23:** no. The core is
   kernel-only and Fusion is removed as a backend (§6.7,
   `CAD_BACKEND.md` §11).
10. **The parts library's first categories (§6.9).** Boards and devices
   first, as the briefs suggest, or fasteners and inserts, which every
   design with screws needs? And may user-added parts be shared between
   users, with consent, from the start?
11. **The editor's first release (§6.10).** How much direct manipulation
   must ship before users would choose Intuition CAD over Fusion for a part:
   steps 1–3 of §6.10's order, or the sketcher too?
12. ~~**Who pays for models (§6.11).**~~ **Decided 2026-10-23:** Intuition CAD.
   Users do not bring their own API keys; calls go through Intuition CAD's model
   gateway (§6.11).
13. **Outcome data (§6.8).** Is collecting outcomes, opt-in, part of the
   product from the first public version? It decides whether the record
   format and the ledger columns are built now or later.
14. **#327 (rebuild gate).** Merge now as a pipeline fix, or hold, since Phase
   4 may delete the gate entirely and the vase run suggests it may skip a
   rebuild that was right?
15. **Free tier.** The free NVIDIA path was the user's own key, which Q12
   rules out. With Intuition CAD paying, is there a free plan, and on which
   model? That is now a pricing decision, not a provider one.
16. **Plans and limits (§6.11).** What a plan includes, and what happens
   at its limit beyond moving to cheaper models: a wait, a top-up, or an
   upgrade?

## 10. Order and size

| Step | Depends on | Size |
|---|---|---|
| 0a Five briefs and acceptance sheets | — | small, needs you |
| 0b Independent scorer + ledger `condition` / `model` columns | 0a | medium |
| 0c Baseline: condition A on five briefs, three models | 0b, Q1 | runs |
| 1 Anthropic provider + one agent with existing tools; re-run the five as B | — (parallel to 0) | medium |
| 2 Tools the 0c failure list points at, one per PR | 0c, 1 | large |
| 2b Knowledge tables + research fix | 0c | medium |
| 2c Kernel pool, snapshot fork, `delegate` and worker briefs (B2) | 1 | medium–large. **Built, not run live**: `kernel_pool.py` (MAX-30, PR #380), `delegate.py` and the B2 condition (steps 1–2 of the remainder); see §6.6 |
| 2d Core API and selectors; surface-following features; old ids re-implemented as a library (§6.7) | 0c, Q8 | large, several PRs |
| 0d Grow to twelve briefs, freeze, split | 0c | small, needs you |
| 2e Outcome record format, the edit stream and ledger columns (§6.8) | Q13 | small |
| 2f Parts library: entry format, `part` / `place`, the existing boards and connectors moved in, interface-driven openings (§6.9) | 2d, Q10 | large, several PRs |
| 2g Editor: diff, accept, reject and revert on today's edits (§6.10 step 1) | — | medium. **Built 2026-10-27 (MAX-49)**: `edit_record.py`, `pipeline.decide_edit`, the bridge's `edit_decision`, `EditDiff.swift`; the Mac app part never run or looked at |
| 2h Editor: inline edits from picked faces; parameter and dimension editing; move, rotate, place (§6.10 steps 2–3) | 2g, 2d, 2f | large |
| 2i Editor: proposals on a fork; level 1 suggestions; the sketcher (§6.10 steps 4–6) | 2h, 2c, Q11 | large, several PRs |
| 0e Edit briefs and latency budgets in the suite (§4.7) | 0d | small, needs you |
| 0f Bare-kernel MCP for condition K: `script`, `state`, `render` only (§4.3) | — | small |
| F Fusion removal, its own order (`CAD_BACKEND.md` §11) | the fillet measurement there | medium |
| 2k Model gateway: sign-in, provider keys held server-side, metering, plan limits, serving the list (§6.11) | 1, Q15, Q16 | large |
| 2j Model picker: the served list, Auto per level, retirement fallback, the app's picker (§6.11) | 2k, 0e | medium |
| 3 Search-set pass, decision | 0d, 2, 2c, 2d, 2f | runs, not code |
| Held-out pass | 3 | runs |
| 4 Deletions | 3 | medium |
| Condition D | 3 | runs |

Each code step: its own commits, suite green per commit, guards
mutation-checked, and a "not verified" list at the end.

## 11. What would show this plan is wrong

- The baseline already passes most items on Sonnet: the toolset has little
  left to add, and the product is the left ("grows") column of §3.
- A ≈ B on the search set: the toolset adds nothing a frontier model lacks.
- B wins only on families `design_checks` or the data tables cover: the
  value is the checks and the data, not the toolset, and the product is
  narrower than a general CAD agent.
- Cost per passing part in B is several times A's: better, but not a price
  a user pays.
- B2 loses pass rate to B, or the lead's tokens spent fixing worker output
  cancel the saving: delegation is not worth its hand-offs, and the product
  is B.
- The core API does not raise the pass rate on uncovered families, or
  lowers it on covered ones: the catalog's narrowness was not what limited
  the agent.
- B's lead over A shrinks with each model release: Intuition CAD is supplying
  stopgaps, not leverage (§1). Check which column of §3 the lead came from;
  if it was the right-hand one, the plan is wrong.
- Most of the lead comes from stopgaps even on the first pass: the left
  column of §3 is not yet built enough to matter, and the effort goes there
  before anything else.

- Users keep leaving Intuition CAD to finish parts in Fusion or Onshape: the
  editor gap is bigger than the AI lead (§6.10). Which edits they leave to
  make is the next thing to build.
- The accept rate on proposed edits does not rise over months of use:
  the edit stream is not being turned into improvement (§6.8).
- Users who pick a model by hand do better than Auto on the same kind of
  request: Auto's routing is wrong, and the picker is covering for it
  (§6.11).
- K trails A by a wide margin on the same briefs: the kernel, not the
  agent, is the limit. Fix the kernel (fillets first) before deleting
  Fusion, not after.

Any of these is worth knowing before the deletions in Phase 4.
