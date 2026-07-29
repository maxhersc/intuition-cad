# agents/ — the multi-agent pipeline

Each file is **one agent** = a `NAME` + an `INSTRUCTIONS` string (its system
prompt). `__init__.py` exposes the `AGENTS` registry (name → module) and an
`INSTRUCTIONS` dict, and documents the exact pipeline order in its docstring.

`pipeline.py` is the harness that drives these; the agents themselves are just
prompts. To change how an agent behaves, edit its `INSTRUCTIONS` — do not add
logic here.

**`design_knowledge.py` is the one file that is not an agent.** It holds the
design facts several agents have to agree on (ergonomic clearances, typical
dimensions per object family, process rules, edge treatment, and the failable
defect rubric), and they compose it into their `INSTRUCTIONS` with an f-string.
That is still prompt text, not logic — put a number there once rather than
retyping it into four prompts that then drift apart.

Its one non-prose export is **`FAMILIES`**: the checkable subset of the object
table as a dict of `Family` records, which `design_checks.py` (repo root) does
arithmetic with. The logic stays out of here — this file holds numbers. Adding
a family means adding it to *both* the prose table and `FAMILIES`;
`tests/test_knowledge_consistency.py` parses the prose and asserts they agree,
and the prose is the one that wins.

## The pipeline (exact order)

```
orchestrator (chat vs. design triage; the only agent that talks to the user)
  → requirementsAgent   brief → spec            [may pause]  ← dimension tables
  → designPlannerAgent  spec → intent+params+steps [may pause] ← full knowledge
  → DESIGN GATE  designReviewAgent → replan (≤ MAX_DESIGN_REVISIONS)
  → geometryAgent       plan → Fusion build     [run_script loop]  ← CODE model
  → GEOMETRY REVIEW LOOP  analysisAgent → critiqueAgent → rebuild
  → materialsPlanningAgent  spec → material      [may pause]
  → materialsAgent      material → Fusion build [run_script loop]  ← CODE model
  → MATERIALS REVIEW LOOP  analysisAgent → critiqueAgent → rebuild
  → finishDesign
```

## Output protocol (all agents)

Every agent returns **one JSON object**, always with `"thought"`, plus a
tool-specific shape. Allowed tools per agent are enforced in
`pipeline.py:AGENT_TOOL_SPECS` — if you add/rename a tool in an agent's
instructions, update that dict too, or output will be rejected.

- Builders (`geometryAgent`, `materialsAgent`): `run_script` / `get_state` /
  `done` / `pause`.
- `analysisAgent` and `designReviewAgent`: `verdict` (pass/fail).
  `critiqueAgent`: `proposals`.
- `requirementsAgent`: `requirements`. `designPlannerAgent`: `plan`, which
  requires **`design_intent`** (archetype / stance / key_move / finishing)
  alongside `parameters` and `steps`.
- `materialsPlanningAgent`: `materials_plan`. `orchestrator`: `chat` /
  `start_design` / `resume`.
- **`pause`** is available to every agent — the universal way to ask the user a
  question. It does **not** route through the orchestrator: `ask_user()` shows
  the question to the user **verbatim** (in the GUI, in the composer). The
  prompts used to claim otherwise, so agents wrote terse internal-register
  questions expecting them to be polished, and the user saw them raw. Deliberate
  — a relay would cost an LLM call per pause on a slow tier and could soften a
  precise question — so the agents are told their wording is what ships.

## What every agent is given

Besides its own `INSTRUCTIONS`, every agent's prompt carries **the user's brief
verbatim** (`pipeline._brief_block`) alongside the requirements spec. The spec
is authoritative for *what to build* — the block says so explicitly, so an agent
does not re-derive dimensions from the raw text and reopen an ambiguity
`requirementsAgent` already resolved with the user. The brief is there for what
the spec schema cannot hold: purpose, emphasis, who the object is for, and the
words the user chose. Don't restate the brief inside an agent's `INSTRUCTIONS`;
the harness supplies it.

## Design principles baked into these prompts

- **Separation of concerns is deliberate.** `geometryAgent` is told *not* to
  apply materials; `materialsAgent` is told *not* to change geometry. Keeping
  each agent's job narrow keeps its context small and focused — don't merge them.
- **The harness owns the iteration cap**, not the agents. `analysisAgent` judges
  honestly and `critiqueAgent` proposes fixes without counting attempts;
  `pipeline.py` stops the loop and escalates to the user.
- After a failed script the builder prompt gets a **`_retry_block`**: the
  condensed error plus an instruction not to re-send the same call, escalating
  if the identical error repeats. Errors reaching the agent go through
  `llm._condense_error()`, which keeps the *end* of a traceback (the exception
  message and the `<fusion_script>` frame) — truncating from the front used to
  cut the message off entirely and left the agent retrying blind.
- Builders run on the **code model** (`NVIDIA_CODE_MODEL`); everyone else on
  `NVIDIA_MODEL`. This routing is in `pipeline.py` (`BUILDER_AGENTS`).
- **The orchestrator only triages.** It is invoked at exactly one place
  (`orchestrator_triage`) to decide chat vs. design, and is never called again
  during a run. Its prompt used to claim it relayed pauses, handled escalations
  and delivered the closing summary — the harness does all three itself, so most
  of the prompt described a role it never had and told it to use a `resume` tool
  that gets discarded. If you give it back a real job, wire it in `pipeline.py`
  first; the prompt follows the harness, not the other way round.
- **`designPlannerAgent`** is the only agent that decides the part's actual
  design (form, proportions, feature order, finishing) rather than just its
  mechanics or manufacturability, so it gets the whole of `DESIGN_KNOWLEDGE`.
  Its `design_intent` is what makes that decision *checkable*: the gate reads
  it before the build, and the builder and inspector are both held to it
  afterwards. Rams' ten principles live in `DESIGN_METHOD` as tie-breakers
  behind a concrete five-step method — don't paste them into other agents,
  they'd be noise for a stage that isn't making design calls.
- **Its worked example is `EXAMPLE_PLAN`, a module-level dict, and the prompt
  is rendered from it.** Not cosmetic: `design_checks.check_plan` **imports**
  that dict and blocks a plan whose intent prose comes back as the example's.
  It had to, because the example is a coffee mug and every logged "standard
  coffee mug" run answered by returning it verbatim with the numbers swapped —
  six of the twelve plans on record, all approved by the gate, because
  `envelope_mm` was the only field anyone measured. Keeping the example as data
  is what stops the check and the prompt drifting into a screen for text the
  model is no longer shown; `test_contracts` asserts both directions. If you
  change the example, change the dict — the prose in `INSTRUCTIONS` around it
  is commentary, the dict is the example.
- **The design gate is deliberately cheap and bounded.** `designReviewAgent`
  runs on plan text alone — no Fusion, no render — because every other review
  here happens after a 40-step build and can therefore only patch geometry,
  never redesign it. `MAX_DESIGN_REVISIONS` caps it, and the final round tells
  the reviewer it is the last so two agents can't argue about taste forever.
- **The gate does not rely on the reviewer alone.** `design_checks.check_plan`
  runs *before* it is asked, and its blocking findings force a replan whatever
  the reviewer concludes. This is not redundancy: `designReviewAgent` and
  `designPlannerAgent` are the same weights on `NVIDIA_MODEL`, so asking the
  gate whether the planner's numbers are plausible is close to a tautology.
  Both prompts describe the block they receive (`test_contracts` checks that
  against `pipeline.py`), and both are told a FAIL line is already-decided
  arithmetic rather than something to weigh — the approve-with-issues failure
  in the other direction is exactly what this is guarding.
- **Design quality is a failable axis, not a footnote.** `analysisAgent`
  judges compliance *and* design, and may fail a spec-conformant part for a
  rubric defect (D1–D9 in `design_knowledge.py`). Before that split existed,
  the inspector was told to ignore "cosmetic details", so a bounding box with
  holes passed every gate. The rubric ends with an explicit not-a-defect list
  (lighting, camera angle, taste) to keep that from becoming churn, and the
  harness passes the attempt number in so the last round only blocks on
  genuinely broken results.

## Fusion API notes for the builder agents

The geometry/materials instructions embed a Fusion API cheatsheet. Reminders:
internal units are **cm** — use `mm()`/`p3d()`/`val_mm()`/`val_deg()`; build one
feature per `run_script`; check `itemByName` before creating; a failed feature
(e.g. a revolve on an open profile) raises, and Fusion rolls the script back.
