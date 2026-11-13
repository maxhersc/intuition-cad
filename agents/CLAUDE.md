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

**`KNOWN_OBJECTS` and `describes()` answer a different question**, and it is
about this file's own limits: not "can I check this part's proportions"
(`FAMILIES`) but "does this file know what the object IS". It is therefore
WIDER — an L-bracket has no `FAMILIES` entry because its dimensions are
relational, and the prose describes it perfectly well. `research.py` reads it,
and **the absence is the point**: a brief naming an object nothing here covers
now triggers the research stage instead of letting the planner invent the
dimensions. So adding a word to `KNOWN_OBJECTS` is a decision to STOP
researching that object, and is worth making only once this file really does
describe it. Do not add one to silence a trigger.

## The pipeline (exact order)

```
parametric fast path (one parameter changed; no agent call)
leadAgent (the user's point of contact: replies, notes, lookups, and ONE run
           per turn from the stage it chooses — pipeline.lead_turn / run_from)
  [rewind: a change to the built part — the lead looks (`recipe`), writes
   changes to the numbered actions that built it → rewind_edit → the harness
   rewinds and replays, no model call (REWIND.md)]
  [amend: a change to the built part — designPlannerAgent's edits → plan_diff
   → one designReviewAgent pass on the change → rewind, replay the kept steps,
   geometryAgent builds only the changed ones → one analysisAgent look]
  → researchAgent       brief → checked facts   [only when there is a real
                                                 object to look up]  ← the web
  → requirementsAgent   brief → spec            [may pause]  ← dimension tables
  → designPlannerAgent  spec → intent+params+steps [may pause] ← full knowledge
  → plan_repair         step order fixed where the fix is certain [no agent]
  → DESIGN GATE  designReviewAgent → replan (≤ MAX_DESIGN_REVISIONS)
  → geometryAgent       plan → Fusion build     [run_script loop]  ← CODE model
  → GEOMETRY REVIEW LOOP  analysisAgent → critiqueAgent → rebuild
  → materialsPlanningAgent  spec → material      [may pause]
  → one fixed script gives the bodies that material   [no agent, no review loop]
  → finishDesign
```

## Output protocol (all agents)

Every agent returns **one JSON object**, always with `"thought"`, plus a
tool-specific shape. Allowed tools per agent are enforced in
`pipeline.py:AGENT_TOOL_SPECS` — if you add/rename a tool in an agent's
instructions, update that dict too, or output will be rejected.

**That table now records each field's TYPE, not just its name, and the type is
enforced at the boundary.** It used to check only that a field was *present*,
and three bugs came out of that: a `design_intent` emitted as a string turned
every check in `design_checks.check_plan` into a clean sheet (and crashed
`_plan_substance`), `parameters` emitted as an object silently dropped every
parameter, and `steps` emitted as one block of prose was iterated *character by
character* — failing D1 and D4 on a plan that was correct. All three were
patched downstream, one function at a time; the check belongs here, where every
agent call crosses. A shape violation now goes to `_repair_agent_output` naming
the field and the type it got, which is a correction a model can act on.
`AGENT_OPTIONAL_FIELDS` does the same for fields that may be absent but must be
well-formed when present — `issues` above all, which is read straight into
`_merge_measured` and would otherwise be iterated the same way `steps` was.
If you add a field to an agent's protocol, give it a type in one of those two
dicts.

- Builder (`geometryAgent`): `run_script` / `get_state` /
  `lookup_api` / `done` / `pause`. `geometryAgent` additionally has
  **`run_action`** (perform one catalogued operation, filling its slots — the
  better path for the operations it covers), **`run_actions`** (several of
  them in ONE model call, run in order and stopped at the first that did not
  do what it said) and **`unknown_action`** (the plan needs an operation this
  system cannot perform at all; ends the build and sends the plan back to the
  planner).
  **`run_actions` is the only budget in the harness aimed at agent CALLS
  rather than at work.** `run_builder` made exactly one model call per Fusion
  operation, and that is what ends these runs — 40 of the 48 calls in
  `20260813_233134` were the builder, at a measured 50.8 s each, against a
  clock affording about 106 for the whole run. It batches actions only: a
  `run_script` carries no outcome guard, so a batch mixing the two would have
  no honest place to stop. The phase budget is spent per SCRIPT and never per
  turn, or batching would silently multiply `MAX_PHASE_BUILDER_STEPS` by
  `MAX_ACTIONS_PER_TURN`.
  **`run_script` is the ordinary path, and the prompt used to say the
  opposite** — *"PREFER run_action OVER run_script, ALWAYS"* — which could not
  be obeyed when it was written, because the catalog then held six actions and
  a **chamfer was not one of them**, while a chamfer is the single
  most-requested operation in the whole logged record (32 steps, against 29 for
  a fillet). **That particular gap is closed** — `chamfer_edges`, `hole` and
  `cut_pocket` were the named minimum and all three exist — so do not cite it;
  the count is in the root `CLAUDE.md` and is pinned to `fusion_actions.ids()`
  by `test_contracts`.
  The CONCLUSION still holds, on grounds that are still true. The catalog is
  seeded deliberately thin, so at any moment there are operations it cannot
  express and the builder must write; a prompt that forbade `run_script` would
  forbid the path most real steps take. `unknown_action` is likewise for an
  operation nothing here can make **at all**, where a different operation is
  needed rather than different code — not for one the catalog merely lacks,
  since bouncing to the planner over something the builder could simply write
  ends the build for nothing. See **The action catalog** in the root
  `CLAUDE.md` for why the alternative — mandatory markers — is still not
  switched on: the blocker is no longer expressiveness but adoption evidence,
  one marked run being one run.
- `analysisAgent` and `designReviewAgent`: `verdict` (pass/fail).
  `critiqueAgent`: `proposals`.
- `researchAgent`: `fetch` / `search` / `findings` / `skip`.
- `requirementsAgent`: `requirements`. `designPlannerAgent`: `plan`, which
  requires **`design_intent`** (archetype / stance / key_move / finishing)
  alongside `parameters` and `steps`.
- `materialsPlanningAgent`: `materials_plan`. `leadAgent`: `chat`; the cheap
  `note` / `inspect` / `research` / `version` (the part kept as a new design
  beside this one, PROJECTS.md); and one run: `start_design` /
  `revise_spec` / `replan` / `rebuild` / `review` / `materials` / `amend` /
  `rewind` / `undo`; `rewind` carries a list of at most six changes to the
  numbered recipe (a number, an add, a remove), applied by `rewind_edit`, and
  the cheap `recipe` shows the lead what to write them against (see
  `REWIND.md`). `designPlannerAgent` also has `amend`: edits to a built plan,
  applied by `plan_diff` (see `CHANGES.md`).
- **`pause`** is available to every agent — the universal way to ask the user a
  question. It does **not** route through the lead: `ask_user()` shows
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

- **`researchAgent` is the only agent with access to anything outside the
  process, and the only one whose output the harness checks character by
  character.** Both halves are the same decision. It exists because no rule in
  `design_knowledge` can say how tall *that* vase is, and the usual answer to
  that — a model big enough to have memorised it — is expensive and stale. But
  an agent told to "research the dimensions" answers from memory unless
  something stops it, and a remembered number carrying a URL is worse than an
  admitted guess, because every stage downstream treats it as looked up. So
  `research.verify` checks each fact's quote against the page text the harness
  fetched: quote in page, number in quote. The prompt spends most of its length
  on that one instruction, and `test_contracts` drives the harness to prove the
  prompt's claims about it are true — a prompt promising a check that no longer
  runs would remove the agent's only reason to quote rather than recall.
  It is told to `skip` a brief with nothing to look up on purpose: importing
  one product's numbers into "a coffee mug" makes that design worse, not
  better. **That is not the same as skipping every generic brief, and the
  prompt used to say it was.** It now describes **THE TWO JOBS**, because the
  harness calls it for two different reasons that want opposite searches: a
  link or a product name means THAT object and wants its own specification,
  while `Targets.unfamiliar` — an object `design_knowledge.KNOWN_OBJECTS` does
  not cover — wants what such a thing NORMALLY measures, and above all the size
  of the article it is built around. A tape dispenser brief hit the second and
  the prompt told it to skip; the planner then invented the roll. One brand's
  page is acceptable evidence for a typical figure there, but the summary has
  to say it is one example of the class.
  **It is also the only agent shown a picture it did not render.** When the
  page names its own product photo the harness fetches it and attaches it, so
  this one call runs on `NVIDIA_VISION_MODEL` — harmless here, unlike for a
  builder, because this agent emits prose and a small JSON object rather than
  Fusion API Python. Its prompt spends a section on the one rule that keeps
  that honest: report FORM from the picture and never a dimension, because a
  photograph has no scale in it. The harness enforces it rather than trusting
  it — a fact citing the photo with a `value_mm` comes back UNSUPPORTED.
- **Separation of concerns is deliberate.** `geometryAgent` is told *not* to
  apply materials. **There is ONE agent for materials, `materialsPlanningAgent`,
  and it only decides.** A second agent used to write the script that applied
  the choice; once the choice was made that job had no judgement in it (look a
  name up, assign it, read it back), and it cost eleven turns on one logged
  run. A fixed script does it now (`pipeline.stage_materials`), and a material
  that cannot be applied is reported and the design keeps what it has.
- **The harness owns the iteration cap, and owns knowing when to give up.**
  `analysisAgent` judges honestly and `critiqueAgent` proposes fixes without
  counting attempts; `pipeline.py` stops the loop and escalates to the user.
  Four separate budgets do that — `MAX_REVIEW_ITERATIONS` (analysis passes),
  `MAX_PHASE_BUILDER_STEPS` (builder calls across *every* attempt in a phase,
  not per build), `_stall_reason`, which stops a build that has stopped
  making progress, and a stop when a **rebuild ran no scripts at all**. A
  **stalled** build is never handed a critique and re-run: the critique cannot
  help, because the problem was never the design. The last one closes what the
  step budgets cannot see — a builder answering a critique with `done` spends
  no steps, so the phase budget never moves and the loop reviews the same
  unchanged part five times over.
- **`critiqueAgent` is given the approved plan, and its prompt always claimed
  it was.** It said it receives "the spec/plan the build was meant to satisfy";
  what reached it was the requirements and `design_intent`, never `parameters`
  or `steps`. Its proposals go to the builder *alongside* that plan under "FIX
  EXACTLY THESE", so a proposal written blind to step 3 can contradict step 3
  with nothing to break the tie. `pipeline._approved_plan_block` supplies it
  for the geometry phase (the materials plan is short and already carried in
  full) and tells the critic to cite step numbers, reuse the plan's parameter
  names, and flag a contradiction outright instead of leaving the builder to
  pick one at random.
- **The builder has a sanctioned way to stop, and needs one.** Everything else
  in `geometryAgent` correctly pushes it to retry — *"never abandon the pass"*,
  *"fix it and re-check instead of calling done"* — and for the first retry or
  two that is right. With no terminal case at all, flailing was the only
  behaviour the prompt described, and 7 of 18 logged builds spent every
  remaining step on one operation that could not be made to work. Rule 10
  is the exit: build everything else first, try the
  failing operation one *different* way, then call `done` **naming** what beat
  it. Do not delete rule 7's fillet ladder to "simplify" this — reducing the
  radius and selecting fewer edges is the documented correct response, and rule
  10 is only what happens after the ladder runs out.
- After a failed script the builder prompt gets a **`_retry_block`**: the
  condensed error, an explanation of what it *means* where Fusion's wording
  gives the agent nothing to act on (`llm.explain_fusion_error`), an
  instruction not to re-send the same call, escalation if the identical error
  repeats, and a final warning one attempt before the harness stops the build.
  Errors reaching the agent go through `llm._condense_error()`, which keeps the
  *end* of a traceback (the exception message and the `<fusion_script>` frame) —
  truncating from the front used to cut the message off entirely and left the
  agent retrying blind.
  **Everything in this block reads the last SCRIPT, never `steps[-1]`.** A
  `get_state` step is recorded `status: "success"` and carries no `error` or
  `script`, so keying off the last step made the whole block vanish on any step
  following one — and the block's own escalation says *"call get_state and read
  what actually exists"*, so taking the advice deleted the advice. A logged run
  repeated one identical error four times without ever being told. If you add
  anything here that inspects the failure, use `_scripts(steps)[-1]`.
- Builders run on the **code model** (`NVIDIA_CODE_MODEL`), reviewers on the
  **review model** (`NVIDIA_REVIEW_MODEL`), everyone else on `NVIDIA_MODEL`.
  The routing lives in `pipeline.model_for()` — **one function, called by both
  the agent call and the output-repair pass**, because writing the rule out at
  both sites is exactly how the repair pass came to send `geometryAgent` output
  to `NVIDIA_MODEL` whatever `NVIDIA_CODE_MODEL` was set to. Don't inline it;
  `test_contracts` asserts the rule appears exactly once.
  `NVIDIA_REVIEW_MODEL` defaults to `NVIDIA_MODEL`, so nothing changes until it
  is set — it exists because `designReviewAgent` judges a plan written by the
  same weights and passed 12 of 12 logged verdicts, and there was no switch to
  try the alternative. It only reaches **text** calls: with a render attached,
  `analysisAgent`/`critiqueAgent` use `NVIDIA_VISION_MODEL` and ignore it, so
  the stage it really governs is the design gate — which is also the one the
  12/12 record is about.
- **The lead directs; it never builds.** `leadAgent` replaced the
  orchestrator, which only triaged chat vs. design. It is invoked at exactly
  one place (`lead_turn`), at most `MAX_LEAD_STEPS` times a turn, and starts at
  most one run, always through `run_pipeline` or `run_from` — so it cannot
  write a spec, plan or script, skip the design gate, or bypass a check. The
  orchestrator's prompt once described a role it never had (relaying pauses,
  escalations, the summary); `test_contracts` holds the lead's prompt to the
  harness claim by claim. Wire a new job in `pipeline.py` first; the prompt
  follows the harness, not the other way round. See `LEAD_AGENT.md`.
  **It starts a design rather than interviewing for one.** Its prompt used to
  say "when you are not sure what they want, ask", and on "make a case for a
  pi5" it asked four questions in a row and then wrote two numbers the user
  never gave into the brief. A message naming the object is a complete
  request; a missing size is the requirements stage's to work out and record.
  The harness holds it to that: one question before a design exists
  (`MAX_LEAD_QUESTIONS`), and a brief carrying a measurement the user did not
  state is replaced by the user's own words.
- **`designPlannerAgent`** is the only agent that decides the part's actual
  design (form, proportions, feature order, finishing) rather than just its
  mechanics or manufacturability, so it gets the whole of `DESIGN_KNOWLEDGE`.
  **It also decides whether the object WORKS, which is the half that was
  missing.** A reported mug had the right diameter, the right height and the
  right handle over a cavity too shallow to drink from — and the plan it was
  built from never mentioned a cavity at all, because "shell it" is what the
  prompt asked for and the knowledge described only the outside. The plan is
  the only place an interior is visible, so `FUNCTIONAL_FIT` (in
  `design_knowledge.py`) derives it and the planner must state the wall, the
  floor, the depth and the capacity in the step that hollows the part.
  `design_checks._cavity_findings` then blocks a cavity that leaves a slab
  under it. Do not soften that instruction to "shell it, wall N": every check
  downstream measures the outside, so an unstated cavity is unmeasurable.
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
  **The cap alone did not stop a loop that went nowhere**: the first run this
  gate ever rejected (`20260729_154924`) spent all five of its calls on three
  plans with identical parameters and steps. `pipeline._plan_substance` ends
  that the way `_stall_reason` ends a flailing build — see the root CLAUDE.md.
- **The gate does not rely on the reviewer alone.** `design_checks.check_plan`
  runs *before* it is asked, and its blocking findings force a replan whatever
  the reviewer concludes. This is not redundancy: `designReviewAgent` and
  `designPlannerAgent` are the same weights on `NVIDIA_MODEL`, so asking the
  gate whether the planner's numbers are plausible is close to a tautology.
  Both prompts describe the block they receive (`test_contracts` checks that
  against `pipeline.py`), and both are told a FAIL line is already-decided
  arithmetic rather than something to weigh — the approve-with-issues failure
  in the other direction is exactly what this is guarding.
- **It runs the other way too, and only recently.** A measured finding the
  reviewer had copied into its own issue list used to outlive the measurement:
  `_merge_measured` could add an issue and nothing could withdraw one, so a D2
  the planner had genuinely fixed kept failing the plan and travelled on to the
  builder as a false claim. `pipeline._drop_settled` retracts it, and
  `_gate_history_block` now labels every past measured finding `STILL FIRING`
  or `RESOLVED` instead of handing it back as the reviewer's own objection to
  re-verify. **Do not ask `designReviewAgent` to re-judge a transcription
  finding** — `EXAMPLE_PLAN` is not in its prompt, so it has no evidence for
  that call and will guess; that is exactly how the loop diverged. And since a
  reviewer can now be *overruled downwards*, the approve-with-issues rule runs
  both ways: a REJECTION whose every stated reason the arithmetic has withdrawn
  clears the gate, because `feedback=[]` would otherwise send the planner back
  with nothing said. A bare `pass: false` citing nothing still replans.
- **`designPlannerAgent` sees `check_plan`'s findings on a replan, and did not
  used to.** It is the only agent that can act on a finding about a plan, and
  it was the only one never shown any: the reviewer's paraphrase reached it
  instead, which drops the arithmetic. 23 non-blocking findings across the 19
  logged plans went to nobody. It now gets them rendered with
  `audience="planner"` — a FAIL says *change the plan so the measurement comes
  out different*, not the reviewer's "do not pass" or the builder's "this may
  clear itself later", and a NOTE says fix it rather than weigh it.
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
