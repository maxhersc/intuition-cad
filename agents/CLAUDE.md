# agents/ — the multi-agent pipeline

Each file is **one agent** = a `NAME` + an `INSTRUCTIONS` string (its system
prompt). `__init__.py` exposes the `AGENTS` registry (name → module) and an
`INSTRUCTIONS` dict, and documents the exact pipeline order in its docstring.

`pipeline.py` is the harness that drives these; the agents themselves are just
prompts. To change how an agent behaves, edit its `INSTRUCTIONS` — do not add
logic here.

## The pipeline (exact order)

```
orchestrator (chat vs. design triage; the only agent that talks to the user)
  → requirementsAgent   brief → spec            [may pause]
  → designPlannerAgent  spec → parameters+steps [may pause]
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
- `analysisAgent`: `verdict` (pass/fail). `critiqueAgent`: `proposals`.
- `requirementsAgent`: `requirements`. `designPlannerAgent`: `plan`.
- `materialsPlanningAgent`: `materials_plan`. `orchestrator`: `chat` /
  `start_design` / `resume`.
- **`pause`** is available to every agent — the universal way to ask the user a
  question. It routes through the orchestrator (in the GUI, to the composer).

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
- **`designPlannerAgent`** is the only agent that decides the part's actual
  design (shape, feature order, finishing) rather than just its mechanics or
  manufacturability — its instructions carry Dieter Rams' ten principles of
  good design, adapted as CAD tie-breakers. Don't duplicate them into other
  agents; they'd be noise for a stage that isn't making design calls.

## Fusion API notes for the builder agents

The geometry/materials instructions embed a Fusion API cheatsheet. Reminders:
internal units are **cm** — use `mm()`/`p3d()`/`val_mm()`/`val_deg()`; build one
feature per `run_script`; check `itemByName` before creating; a failed feature
(e.g. a revolve on an open profile) raises, and Fusion rolls the script back.
