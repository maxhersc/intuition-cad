# Intuition CAD design notes — design-checks

Moved verbatim out of the root `CLAUDE.md`, which is loaded into every session. Read only the section you are touching; `CLAUDE.md` has the index.

> **Removed 2026-10-23 (OBJECT_TOOLS.md, step 1).** The sections below that describe `plan_repair._board_case_layout` (a known board's posts, pilots, port openings and header slot laid out by the harness), `plan_repair._spec_opening_layout` and `design_checks.opening_pocket_args` (the spec's openings cut by the harness), the pipeline's `harness_actions` path (`_run_harness_actions`, `_harness_owns`, `_harness_twin`), `design_checks.board_case_note`, `_board_case_box_findings` and `spec_openings_from_layout` describe code that no longer exists. They are left as written, as the history of why those were built; the planner and builder now write and cut those steps themselves.

> **Removed 2026-10-27 (OBJECT_TOOLS.md, step 3).** `[enclosure]` (the box-and-lid action, `fusion_actions.enclosure_layout`, `_expand_enclosure`, `ENCLOSURE_SCREWS`, `ENCLOSURE_HEADS`), its `plan_repair` repairs (`_box_size_from_parameters`, `_cavity_from_pockets`, `_lid_is_on_top`, `_enclosure_closes_the_rest`, `_rounded_by_enclosure`, `_box_at_its_corner`, `_corner_over_wall`, `_bodies_named_as_slots`, `_closure_from_screw`, `_box_round_device`, `_box_rounding_said`) and every gate check that read an `[enclosure]` step (`_enclosure_findings`, `_enclosure_lip_promise_findings`, `_enclosure_hand_screws_findings`, `_enclosure_redrill_findings`, `_enclosure_head_findings`, `_asked_closure_findings`, `_unsized_box_findings`, `_boss_clearance_findings`, `_face_position_findings`, `_standoff_boss_findings`, `_device_fit_findings`, `_port_height_findings`, `_enclosure_box`, `box_size`, `spec_from_box`, `device_boss_clash`, `closure_said`, `_rounded_by_construction`, and the `[enclosure]` branches of `refuted_issues`) describe code that no longer exists. They are left as written below, as the history of why they were built. A box with a lid is two bodies from `extrude_rectangle`, `shell_body`, `combine`, `rod`, `hole` and `counterbore`, joined by `hinge`; `_board_hole_findings` and `_port_edge_findings` stay, and now read a board's posts alone (with no box size, a board turned end for end is not told apart from the right way round).

Sections in this file:
- Design quality (the thing this system is actually for)
- Every check in this file asks whether the part is CORRECT. None of them ever asked whether it was worth making
- Every check measured the part that got built. Nothing asked whether it was the part that was ASKED for
- The plan is the decomposition of the job, and it was rendered as a paragraph
- A vase came out a lens, and the action's own description is what asked for it — 20260906_014421
- The knowledge demonstrated the thing it blocks a plan for
- The spec is not the user, and reading it as the user disarmed D9 on every run there has ever been
- Eleven of the 28 objects the knowledge claims to know had no check on them at all
- The planner was rejected by arithmetic it was never given
- The gate's first rejection did not converge
- Stance was measured as an AREA, so the system asked for a foot ring and then reported it as a defect
- Every measured check sized a SPACE, so a plan could build the part out of wire
- A grip is not a loop, and half of every D3 this system ever measured was a false alarm
- Redesign loops did not end, and a part could pass without working
- Plans in an order that cannot run are repaired, not reviewed
- A holder has to let the article out again
- The article had nowhere to live, so its size became the part's
- One re-review, not two — the design phase was most of a run
- Positions measured from a corner, on a body built round the origin
- A box and its lid composed by hand, when [enclosure] builds both
- A reviewer whose answer cannot be read has no opinion; it does not end the run
- A part the user named, that no step builds
- A case for a device, sized for its bare circuit board
- Two openings that overlap are one opening
- A lid the user asked to be screwed down, built held by something else
- Connectors are standards, and the agents guessed them
- A wall opening cut into the screw boss behind it
- A case for a board, and nothing in it holds the board
- A known board's standoffs, against its published holes

- An opening named for one wall and centred on another

- One part judged against the size of the whole
- A phone case whose openings were measured from the phone, and whose lip overhung nothing — 20261013_154755
- A case's openings are cut where the spec puts them, by the harness — 20261013_154755, second pass
- Three live iPhone 16 runs of the fixes, and what each one found — 20261013_181818, _183315, _185334
- The fourth run's build, where the harness first cut a phone's openings — 20261013_191526
- Two runs lost at the spec, by the harness's own rules — 20261013_195630, _200602
- An unmarked plan, buttons 0.45 mm across, a camera on the screen side — 20261013_203643
- The first iPhone 16 case finished end to end — 20261013_212729


## Design quality (the thing this system is actually for)

Generated CAD fails in a specific way: it satisfies the spec and still looks
machine-made. Four mechanisms exist to prevent that; if you change one, know
what it was load-bearing for.

- **`agents/design_knowledge.py`** — one place for the numbers (ergonomic
  clearances, typical dimensions per object family, process rules, edge
  treatment, the D1–D9 defect rubric). Agents compose it into their prompts.
  Without it, an LLM invents dimensions that are plausible and wrong.
  `FAMILIES` is the checkable subset of the object table **as data**, because
  prose only a model ever reads is a rule nothing enforces. It is a second copy
  of numbers that exist as prose, so `test_knowledge_consistency` parses the
  table and asserts they match — and where they disagree the **prose wins**,
  for the same reason the table beats the general rules.
- **`design_checks.py`** — those rules as arithmetic the harness performs
- The last replan got one try, and a try that mostly worked was thrown away

- A device the screw bosses leave no room for, and openings through the rim

- A port opening read as a hand opening
- A lid nobody asked for, dropped from the spec — 2026-10-12
- The spec's pockets: a floor, the article proud, and the article recorded — 2026-10-12
- A holder of articles is not a vessel — 2026-10-12
- The article recorded from verified research when the spec will not — 2026-10-12
- A pocket's width takes the largest article, its depth the shortest — 2026-10-12
- A case for a known board builds its box with [enclosure] — 2026-10-12
- A case for a known board records the board as its article — 2026-10-12
- A box whose corners [enclosure] rounds has broken its edges — 2026-10-12
- An inspector objection the plan itself answers — 2026-10-12
- A known board's case is told, in its spec, that it is [enclosure] — 2026-10-12
- The spec's size follows the box the gate approved — 2026-10-12
- A box step's sizes are read however the plan writes them — 2026-10-12
- A box step that never says how big the box is — 2026-10-12
- The spec's openings follow the board's laid-out openings — 2026-10-12
- A block whose features are measured from its corner — 2026-10-12
- A cavity the plan's own pockets state — 2026-10-13
- The spec's article goes into a plan that leaves it out — 2026-10-13
- An enclosure closes every side the plan left out — 2026-10-13
- A lip the box never builds, and corners the box already rounded — 2026-10-13
- Why the design gate rejects so many plans, and the rejections that were the harness's own — 2026-10-13
  itself. `check_plan()` runs at the design gate on the planner's own numbers
  **and on whether its `design_intent` prose was written at all** (see below);
  `check_geometry()` runs after a build on what Fusion reports. A **blocking**
  finding is merged into the review's issues and the harness refuses to record
  a pass while it stands (`stage_design_gate`, `stage_analysis`) — that is what
  separates it from the prompt text that came before, which a reviewer could
  and did weigh away. It matters that the plan side exists at all: the gate is
  the only review that can redesign rather than patch, and it used to judge a
  plan's numbers entirely by reading them, on the *same model that wrote them*.
  The blocking set is deliberately small and the margins wide — a false
  positive reports a fault in a correct part, and nothing here can permanently
  block a build (both loops are capped and fall through to the user), so the
  worst case for a wrong finding is a wasted replan.
  **The whole of it could be switched off by one field arriving in the wrong
  shape, and nothing said so.** `check_plan` opened with
  `if not isinstance(intent, dict): return findings`, so a `design_intent`
  emitted as a *string* — which nothing rejected at the time, because
  `AGENT_TOOL_SPECS` then required only that the field be **present**
  (it checks the type now; see **The agent boundary checks shape** below) —
  returned a clean sheet for every check
  in the file. Not a narrow loss: a plan carrying a 0.3 mm wall, a 12 mm handle
  opening, no hollowing step for a vessel, no finishing step and no envelope
  came back with **zero of its five blocking findings**, and the only thing
  downstream of that is the reviewer this file records as having passed 12 of
  12 logged plans. Nothing about `parameters`, `steps` or the spec ever needed
  the intent to be well-formed, and `check_geometry` has always handled the
  same shape by normalising it (`intent if isinstance(intent, dict) else {}`)
  rather than giving up — so this was an oversight on one side of a pair, not a
  decision. The malformed intent is now itself a blocking D9 naming the type it
  got, and every check that does not depend on it still runs. One finding, not
  six: the four empty-prose notes and the missing-envelope FAIL are suppressed
  in that case, because they are symptoms of it and would bury the fix.
  The trap worth knowing about is how this survived: `test_design_checks`
  already drove `{"design_intent": "not a dict"}` through `check_plan` — and
  asserted only that it *returned a list*. It passed for as long as the
  function returned nothing at all. A degradation test has to assert what still
  works, not merely that nothing raised.
- **The fix above covered `design_checks.py`. It never reached `pipeline.py`,
  which reads the same field first and crashed the whole run on it.**
  `stage_design_gate`'s first line inside the loop is
  `_plan_substance(ctx.plan)`, keying a plan by its buildable substance so a
  replan that changed nothing gets caught before `check_plan` is even called.
  `_plan_substance` normalised with `intent = plan.get("design_intent") or
  {}`, which only replaces a FALSY value — a non-empty **string**, the exact
  shape the sibling fix exists to turn into a blocking D9 rather than a dead
  run, passed straight through, and `intent.get("envelope_mm")` two lines
  later raised `AttributeError`. Not a wasted replan: an uncaught exception
  out of `run_pipeline`, on the one shape the earlier fix was written to
  handle gracefully. Fixed the same way `check_geometry` already normalises:
  `intent if isinstance(intent, dict) else {}`.
  **The plan's other two required fields had the identical gap, in both
  directions, and neither had ever been touched.** `parameters` is documented
  as a list of `{name, value_mm}` objects; a plan emitting it as a dict
  (`{"wall": 0.1, "handle_opening": 5}`) does not crash `_parameters()` —
  iterating a dict yields its KEYS, plain strings, which `isinstance(param,
  dict)` filters out — but it silently drops every parameter, and with it the
  checks that read them: a 0.1 mm wall and a 5 mm handle opening, both
  blocking floor violations, came back clean. The identical silent-clean-sheet
  failure the `design_intent` fix exists to prevent, on a field the fix never
  reached — so `_parameters_shape_findings` reports it the way
  `_unmeasurable_findings` reports an unmeasurable body field: **advisory**,
  because there is no logged run of this shape and a blocking finding with no
  observed case is a replan spent on a hypothesis (same reasoning as
  `_spec_conflict_findings`). `steps` failed the opposite way: documented as a
  list of per-step strings, a plan emitting the whole thing as one block of
  prose was iterated CHARACTER BY CHARACTER — each one-character string still
  passes `isinstance(s, str)` — and rejoined with a newline between every
  character. Every keyword this file matches ("shell", "fillet", a Ø figure)
  is more than one character long, so a plan that genuinely hollows and
  finishes the part came back **FAILING** D1 and D4 — a fault reported in
  correct work, the one failure this module's own docstring says it is most
  careful about. Fixed by using the string directly instead of iterating it.
  All three share one root cause, and for a long time it went unaddressed
  while each symptom was patched where it surfaced: `AGENT_TOOL_SPECS` checked
  that `design_intent`, `parameters` and `steps` were *present*, never their
  *shape*, so only `check_plan`'s own call sites were ever hardened — one
  field at a time, after each had cost a run. **That is now fixed at the
  boundary itself** (see **The agent boundary checks shape** below), and the
  normalisations here stay: they are the second line, and a plan can still be
  constructed by a test or an older log that never crossed it.
  `tests/test_design_gate.py` now drives a non-dict `design_intent` through
  `_plan_substance` directly (the sibling fix's own test never touched this
  function, which is how it went unnoticed). `tests/test_design_checks.py`
  adds the dict-shaped `parameters` and the string-shaped `steps` case to the
  existing "malformed input degrades instead of raising" section — plus a raw
  `int` for `parameters`, which surfaced a second bug while writing the first:
  `_parameters()` did `for param in (plan or {}).get("parameters") or []`,
  and a non-list, non-falsy value (`42`) is not iterable at all, so
  `TypeError` propagated through `check_plan` before the advisory finding
  could ever fire. `_parameters()` now checks `isinstance(raw, list)` before
  iterating, the same guard `_steps_text` uses.
- **`design_intent`** — the planner must commit to archetype, stance, key move,
  finishing and `envelope_mm`, which makes the design *checkable* downstream
  instead of implicit in a list of steps. `envelope_mm` is the one part that is
  checked **arithmetically**: `_envelope_check()` measures the built bounding
  box against it and hands the reviewer the comparison, because "is H/Ø really
  1.12" is the judgement a language model does least reliably. It catches a
  part built at the wrong scale and, more usefully, a swapped axis — the same
  numbers in the wrong order, which a bounding box alone does not reveal.
  Silent when no envelope is declared, so older plans degrade rather than fail.
  **The four PROSE fields are now checked too, and that is what closed the
  largest hole in the system.** `envelope_mm` was the only measured field, so
  for the object the planner's own worked example depicts, the whole mechanism
  was satisfiable by transcription — and it was. Of the 12 logged runs that
  produced a `design_intent`, **9 contained no design**: 6 returned the example
  from `designPlannerAgent`'s prompt back verbatim (every "standard coffee mug"
  run since the example was written, em-dashes and all, numbers swapped to
  match the spec) and 3 answered `"key_move": "None, as it's a simple cube"`.
  **The design gate approved all 12.** Everything below this line — the
  builder, the inspector, the critic, `_envelope_check`, the contact sheet —
  then faithfully built, measured and reviewed a transcription, which is
  precisely the "satisfies the spec and still looks machine-made" failure the
  rest of this section exists to prevent. `_intent_findings` blocks both:
  transcription by string equality against `designPlannerAgent.EXAMPLE_PLAN`
  (which `design_checks` **imports**, and the prompt **renders**, so a checker
  screening for last month's example is impossible), abdication by a regex
  anchored at the field's start. Neither is a matter of taste, which is why
  both can block. Deliberately narrow: exact match after digits normalise to
  `#`, because all six real cases were exact and a similarity threshold would
  endanger every mug intent that arrives at this vocabulary honestly — the
  three logged water-bottle plans are the regression proof that it reads
  design rather than mug-shaped text.
- **The design gate** (`designReviewAgent`, before any Fusion work) — the only
  review that can still redesign rather than patch, because it runs before the
  build. Bounded by `MAX_DESIGN_REVISIONS` and by `_plan_substance`. **Its
  model half rejected nothing for 12 straight verdicts** — 11 with zero issues
  and near-identical wording ("The plan appears to be well-structured and
  follows the design intent"). That is not a reason to delete it, but it is
  the reason every claim about the gate having teeth has to name a
  `design_checks` finding rather than the reviewer. It has since rejected once,
  and that run diverged rather than converging; see **The gate's first
  rejection did not converge** below.
  **Do not "save" the reviewer call on a round the arithmetic already blocks.**
  It looks free, and the argument for it is airtight up to the point where it
  stops being about the right thing: `passed` is `verdict["pass"] and not
  issues`, `issues` already contains `measured`, so with a blocking finding
  standing the round ends in rework whatever the reviewer says — its **verdict**
  provably cannot change the outcome, at 138–700 s a call. But the verdict is
  not what the round spends. The **issue list** is, and it feeds the replan;
  the reviewer is the only participant that can name a defect no arithmetic
  reaches. `test_pipeline_flow`'s own fixture is the counter-example: a plan
  whose step 2 extrudes a straight cylinder while its intent promises a taper
  is blocked by `check_plan` for the *missing shell* and not for the cylinder,
  so dropping the reviewer from that round has the planner fix the shell, keep
  the cylinder, and need another round to hear about it — a planner call and a
  reviewer call spent to save one. This was implemented, measured against that
  fixture, and backed out; the comment in `stage_design_gate` is what remains
  of it.
- **`_brief_block`** — the user's own words go to **every** stage. The brief
  used to reach `requirementsAgent` and stop there, becoming a spec
  (`part` / `process` / `dimensions_mm` / `features` / `constraints` /
  `assumptions`) that carries the numbers and drops the reason for them.
  "Design a standard coffee mug" survives as `part: "Standard coffee mug"`;
  "a mug my father can hold, he has arthritis" has no field to land in — and
  the one number that follows from it, the handle opening, then gets picked off
  the typical-dimensions table like any other. Exactly the loss the reference
  photo had before `ctx.ref_photo()`. **The spec stays authoritative for WHAT
  to build and the block says so**, because a brief is ambiguous by nature and
  `requirementsAgent` resolves it once with the user available to answer; an
  agent re-deriving dimensions from raw text would reopen a closed question.
  Unlike the photo it goes to the builders too — that exclusion is about an
  attached *image* forcing the vision model off `NVIDIA_CODE_MODEL`, and text
  costs nothing.
- **`_build_outcome_block`** — how the last build ended, for whoever acts next.
  `run_builder` computed this and returned a string **all three call sites
  threw away**, so a build that ran out of steps half-done was indistinguishable
  from one that finished: the inspector judged a truncated part as a finished
  attempt and reported unbuilt features as design faults, and the critic
  proposed fixes without knowing which operations had already failed every time
  they were tried. It reaches both reviewers and — the case that matters most —
  the **next build attempt**, because `run_builder` starts every call with an
  empty step list, so a rebuild otherwise re-learns the previous attempt's dead
  ends from scratch. Errors are reported as **recurring**, not "unresolved":
  telling the two apart would need per-script operation tracking, and
  overclaiming would steer the critic away from a fix that does work. Silent
  when a build finished cleanly, and phase-scoped, so the materials builder is
  never handed the geometry build's revolve errors.
- **`_approved_plan_block`** — the critic proposed fixes to a plan it had never
  been shown. `critiqueAgent`'s own prompt says it receives *"the spec/plan the
  build was meant to satisfy"*, and it did not: `_intent_block` carries the
  requirements and `design_intent`, and the plan's `parameters` and `steps`
  stopped at the builder. So the one agent whose entire output is instructions
  **for** the builder was writing them blind to the plan the builder is holding
  at the same time — and its proposals arrive next to that plan under
  *"FIX EXACTLY THESE"*, with nothing to say which wins where they disagree.
  It now gets the steps and the parameter names, and is told to cite the step
  number a fix belongs to, reuse the existing parameter names, and say outright
  when a fix contradicts a step — an unflagged contradiction leaves the builder
  to pick one at random. Geometry only: the materials plan is three fields that
  `_intent_block` already carries in full. This is also the shape `test_contracts`
  guards — a prompt asserting something about the harness that is not true —
  and the cheap correction was to make the claim true rather than delete it.
- **`_gate_history_block`** — the design gate was **the only stateless
  participant in its own loop**. `designPlannerAgent` is handed "DESIGN REVIEW
  REJECTED YOUR PREVIOUS PLAN — FIX THESE" plus the plan it wrote;
  `designReviewAgent` then saw the replan with no record that it had ever
  spoken, so it could not tell a plan that fixed what it asked for from one
  that ignored it and changed something else. With only `MAX_DESIGN_REVISIONS`
  replans, a fresh objection each round exhausts the budget without the design
  converging, which is why the block also tells it that a settled objection is
  settled and a new one needs to be a real defect. **Its first version caused
  the divergence it was written to prevent**, by handing the harness's own
  measurements back as the reviewer's objections and asking it to verify them;
  see **The gate's first rejection did not converge** below.
- **`_plan_substance` — the gate used to pay for a replan that changed nothing.**
  A rejection sends the plan back, and nothing checked whether what came back
  differed. `20260729_154924` ("a standard coffee mug with a handle") spent
  **54 minutes and six agent calls** on three plans that were the same plan.
  The gate was right both rounds and named the same two findings — a taper
  stated as 4° beside Ø85 → Ø60 over H100, which is 7.1°, and an intent
  transcribed from `EXAMPLE_PLAN`. Round two answered by adding the clause
  "with the handle positioned to balance the mug". Round three answered by
  changing "4 deg" to **"3.5 deg"** — *away* from 7.1, toward the example's 3.
  Across all three, **every parameter and every step was byte-identical.** The
  planner was editing the thing being criticised, which is the prose, and the
  measurement runs on the numbers; so the same arithmetic returned the same
  findings and a further round could not have done otherwise. The gate now keys
  each plan by its buildable substance — `parameters`, `steps`, and
  `envelope_mm` because the built part is measured against it — and stops when
  one repeats, handing the findings to the builder exactly as the revision cap
  already does. The four PROSE fields are **excluded on purpose**: rewriting
  them is the behaviour being detected, and including them makes the guard
  blind to it (confirmed — the test fails when they are added). A set rather
  than "the last plan", so an A → B → A oscillation stops too.
  Worth knowing if you touch `tests/test_design_gate.py`: its fake planner
  returned one plan forever, so three pre-existing cases were *relying* on the
  identical replan to reach the revision cap. They now script materially
  distinct replans via `vary()`, because a fake that repeats itself would test
  the stop while claiming to test the cap.
- **`_spec_conflict_findings`** — a plan parameter contradicting the spec
  dimension of the same name. Nothing in `check_plan` had ever compared a plan
  against the **spec**; every other check measures it against the knowledge,
  and `_envelope_findings` reads the spec only to decide whether to *soften* a
  family-range finding. Unlike everything else here this is a **gap, not a
  regression** — driving it over all 19 logged (spec, plan) pairs returns
  **zero** — which is exactly why it is advisory. The blocking tier is for
  defects with a run behind them; blocking on a hypothesis just spends a
  replan. Matched on the exact name after case and separators are stripped, and
  deliberately not loosened: spec and plan names genuinely differ in the logs
  (`body_diameter` vs `body_dia`, `wall_thickness` vs `wall`), so token-subset
  matching is the obvious repair — and it also matches a spec's `diameter`
  against a plan's `hole_diameter`, reporting `20260726_230418`'s Ø67.5 vase as
  contradicting its own Ø4 holes. That false positive is pinned as a test, and
  it fails when the loose match is put in.
- **`llm.review_image(reference)`** — reviewers get a contact sheet (ISO +
  front/right/top, plus the user's photo as a `WANTED` cell when they attached
  one) instead of one ISO screenshot, since proportion, stance and edge
  treatment are not judgeable from a single camera angle. The reference cell
  matters because the photo otherwise reached only `requirementsAgent`, was
  compressed into a text spec and dropped — so on a "make me this" request
  nothing ever compared the built part to the picture, which is the one
  judgement that request is asking for. `ctx.ref_photo()` also feeds the
  planner and the design gate, the two stages that decide and vet the form. Needs Pillow and
  a current add-in; **falls back to the single ISO render** whenever either is
  missing, so it is always an enhancement, never a dependency.
- **The state text elides the MIDDLE of the timeline, never the end**
  (`llm.TIMELINE_SHOWN`). Finishing features are built last by design, so the
  old `timeline[:12]` truncation hid them on any part with more than 12
  features — while the inspector was told to confirm the part was finished and
  the builder to confirm the fillet was in the timeline. D1 was undetectable on
  exactly the parts complex enough to need checking. `tests/test_defect_evidence.py`
  now asserts, per rubric code, that the evidence a reviewer needs actually
  reaches it, and records which defects are vision-only (D3, D7, D8).
- **`top_opening_mm2`** — `bbox_fill` proves a cavity *exists*, not that it is
  *open*, and the two weigh the same. A Ø85 × 95 mug with a 3.5 wall fills
  **0.148** of its box open and **0.173** sealed, against a 0.55 threshold, so
  the hollow check passes a shelled-but-lidded canister exactly as it passes a
  correct mug. An observed render was precisely that. A sealed vessel is worse
  than a solid one: it holds nothing and cannot be made, since powder, resin
  and support have no way out. The discriminator is topology, not size — an
  open rim is an annulus (outer loop + inner loop), a lid is a disc with one
  loop — so the add-in measures the hole in the highest planar face. `0.0`
  means measured-and-sealed; `None` means could-not-tell and stays silent,
  with D0 reporting that separately.
  The cause is one line: `fc.add(body)` instead of `fc.add(top)` shells with no
  face removed. Both cheatsheets now show that WRONG/RIGHT pair.
  **And for a long time the number itself was printed to nobody.** The add-in
  measured it, `design_checks` read it, and `format_state_for_prompt` — whose
  own comment says a field the reviewers are told to read and the state never
  prints "is a measurement that reaches nobody" — rendered `bbox_fill`,
  `base_footprint_mm2`, `through_holes` and `max_overhang_deg`, and not this
  one. So the builder got the state back straight after its own shell with no
  sign that it had sealed the vessel, at the one moment the fix is a single
  line and nothing is built on top of it yet; and the inspector, which falls
  back to state-only review whenever the vision call degrades, had nothing
  either. The blocking D4 finding did still fire — but only for a resolved
  **vessel** family, so an unresolved or non-vessel part was sealed silently.
  The state now prints `top opening N mm²` or `TOP SEALED`, `None` stays
  silent (could-not-measure is not measured-and-sealed; D0 says so separately),
  and both builder and inspector state-field lists name it.
  **And the check that was supposed to stop this recurring was a
  HAND-WRITTEN list of seven field names, against the thirteen `_body_info`
  actually emits** — so `top_opening_mm2`, `disjoint_lumps`, `is_solid`,
  `face_count` and `edge_count` were all outside it, and the very field this
  paragraph is about would have gone unnoticed a second time. That is the
  action-id list going stale, in the one place where staleness costs a
  measurement rather than a paragraph. The keys are DERIVED from the add-in
  now and only the RENDERING is written out, so a field added to `_body_info`
  fails `test_contracts` until somebody decides what it looks like in the
  prompt — which is exactly the decision that was skipped.
  **Extended to the other three collections**, because `_body_info` is not
  where the next gap turned up: `_joint_info` had exported `is_suppressed`
  since assemblies landed with nothing reading it (see **A suppressed joint
  is a joint to every check** below). One collection swept and three not is
  the hand-written list again, one level up. The key scan reads **three**
  forms, because these build their dicts three ways — a literal, an
  `info["x"] = ...` assignment, and a `(key, attr)` loop over pairs. A scan
  reading only the first comes back EMPTY for all three and every check below
  it passes vacuously; one reading only the first two silently drops
  `occurrence_one` and `occurrence_two`, which is half of what a joint IS.
  Both are mutations that fail.
  Two tiers, and the split is the point rather than an exemption.
  A MEASUREMENT is a field some check or rubric acts on, and one nothing
  reads is this gap again; DESCRIPTION (`name`, `volume_cm3`, `is_solid`,
  `bounding_box_mm`, `edge_count`) earns its place by orienting whoever reads
  the state and needs no actor. `edge_count` is the honest case that forced
  the distinction — it is exported, printed, and read by nobody downstream,
  since `_genus` counts the edges itself. Naming the two sets separately is
  what stops "nothing reads this" being answered by widening a disjunction
  until it always passes, and the mutation proving that is the one worth
  keeping: putting `top_opening_mm2` into the descriptive set STILL fails,
  because whether a field is printed is asserted independently of whether
  anything acts on it. The absent/`None` half is swept per field too, so a
  formatter that starts reading a missing base as 0 mm² is caught the same
  way — the D0 rule applied to the formatter rather than to a check.
- **`bbox_fill` and `base_footprint_mm2`** in the body state — a bounding box
  cannot tell a mug from a cone (both Ø60×100). Fill ratio catches "you
  revolved a triangle" and "this was never hollowed"; footprint catches "it
  balances on a point". These make stance and shape *measurable*, so review
  does not depend on a weak vision model noticing.
- **`FUNCTIONAL_FIT` and `_cavity_findings` — every mechanism above this line
  measures the OUTSIDE of the part, and a reported mug came back with the right
  diameter, the right height, the right handle and a cavity too shallow to
  drink from.** It reads correctly from every angle that does not look into it,
  and every measured check passes it: the envelope is right, `bbox_fill` for a
  30 mm cavity in a 95 tall mug is **0.44** against the 0.55 that blocks a
  solid, `top_opening_mm2` is genuinely open, `base_footprint_mm2` stands, the
  genus is 1. D4 asked "was this hollowed at all", which a dish satisfies.
  The cause is upstream of the checks: **no logged plan has ever said how deep
  its cavity goes.** `design_knowledge` gave dimensions for the body and none
  for the inside, so the planner wrote "shell it, wall 3.5" and the one number
  that decides whether a vessel works was left to whatever the build produced —
  with nothing to compare against afterwards. So the fix is the plan saying it:
  `FUNCTIONAL_FIT` derives `inner_dia`/`floor`/`cavity_depth`/`capacity_ml` in
  that order and gives the capacity floors, `designPlannerAgent` must state the
  cavity in the step that makes it, and `EXAMPLE_PLAN` carries a `cavity_depth`
  whose 368 ml is checked in `test_knowledge_consistency` against the frustum
  its own Ø78 → Ø65 taper builds.
  **The blocking check is the solid left underneath, and its threshold is set
  from the capacity rather than from tidiness.** On the Ø85 × 95 mug: a 25 mm
  base leaves 334 ml, which is a heavy mug and a correct one, so nothing may be
  said about it; the line lands at a 38 mm floor / 272 ml
  (`FLOOR_HEIGHT_FRACTION`, double the 0.2 the prose asks for), and the
  observed defect at 143 ml sits far past it. Scoped to the vessel families
  whose height the table pins — an enclosure states a wall and no height
  because its interior is set by what goes in it, and a lid with a 5 mm recess
  in a 10 mm shell would trip any floor ratio.
  The capacity comparison is **advisory and one-sided**, because π/4 × d² × h
  is an upper bound on any interior that tapers or necks: coming out *above* a
  stated capacity is ordinary (the example's own taper takes 437 to 368), while
  coming out far below it is a claim no shape delivers. A two-sided band
  reports a necked vase as defective — that is pinned as a test.
  On the built side `_cavity_volume_findings` compares the part's volume with
  the one the plan's own interior implies, since `bbox_fill` measures against a
  constant and cannot see a half-depth cavity. Advisory, and silent until the
  hollowing has actually run — a base body is *supposed* to weigh that at step
  2, and the builder reads these findings mid-build.

**A measured finding must be worded for the agent that receives it.** The same
`design_checks` output reaches a reviewer, which records verdicts, a builder,
which writes scripts, and a planner, which rewrites the plan — and only the
first of the three can "report an issue" or "pass". They all used to get the
reviewer's wording, so the builder in the run above carried a `FAIL D5` and a
−92% envelope for nineteen steps under an instruction it had no tool to obey.
`render(..., audience=)`, `_BLOCKING_ACTION` and `_NOTE_ACTION` now split all
three, and an unknown audience raises rather than defaulting — checked against
**both** tables, so an audience added to one and forgotten in the other raises
instead of reaching a prompt half-worded for somebody else. (The planner did not
merely get the wrong wording; it got **nothing** — see **The gate's first
rejection did not converge** below.)

The builder's wording is the harder half, because **it reads these mid-build,
where several findings are the correct state of a correct part**: there is no
fillet until the finishing pass, no cavity until the shell, and a swept handle
is its own body until the join. So the builder is told what the measurement
means at *its* position in the plan — a step still ahead of it clears itself, a
step already run that did not take must be fixed first. The envelope split is
numeric for the same reason: being *under* the declared box mid-build is normal
(a mug without its handle is ~26% narrow), so only a deviation past
`SCALE_ERROR_FACTOR` — which no unbuilt feature can explain — stops the build.
Getting this wrong would have reported a fault in correct work, which is the
mistake this codebase has now made six times by trusting a general rule over the
specific case.

**The envelope tolerance is asymmetric, and one number was hiding the whole
defect class it exists to catch.** `ENVELOPE_TOLERANCE` was ±10% either way,
justified as *"fillets, chamfers and the planner's own rounding all move the
box a little"* — and for the OVER direction that premise is false. A fillet and
a chamfer only remove material, so neither can grow a bounding box, and
`envelope_mm` is defined as the finished part **including every protruding
feature**. The whole 10% budget was therefore spent on a case that does not
exist, while 10% of a mug's height is **9.7 mm**: five times the entire R2
fillet it was supposedly allowing for. A mug whose handle stood 7.2 mm above
its own rim was handed to the reviewer and the builder as *"Within tolerance on
every axis — the part is the size and orientation the intent commits to. Do not
raise size as an issue."*

**The 2% is measured, not chosen.** Replaying every logged build's successful
steps against its own declared envelope gives 306 axis measurements, 164 of
them over, and the distribution has one clean gap in it: the only overshoot
below **+6.3%** anywhere in the record is `20260803_005214` at **+0.3 mm**, the
planner rounding its own figure. Everything from +6.3% up is a known defect —
the three mug handles proud of their rims, the two sweeps built on the wrong
plane, the 200 mm "20 mm cube", the basketball at 749 mm. Nothing lands
between, so 2% sits in that gap with ~3x clearance on both sides and moves
**seven** real defects out of "within tolerance", including the +10.0% the old
`abs(delta) > 0.10` let through on the boundary itself.
`ENVELOPE_OVER_FLOOR_MM` (1.0) sits under it because 2% of a 20 mm cube is
0.4 mm, finer than the planner states its own envelopes to.

**The builder's marching orders now differ by DIRECTION, not only by degree** —
the same split `render(..., audience=)` already makes, one level down. For as
long as one tolerance covered both, a builder whose part was too big read
*"carry on if the missing size is a feature still ahead of you"*, which is not
merely unhelpful there but backwards. Being over does not clear itself, so it
now says so, and names the two causes with runs behind them (a section diameter
passed to `addByCenterRadius`; a swept path whose ends sit too near the
envelope) plus the one innocent case: every body in the document is measured
here, so a scratch body about to be cut away is legitimately oversized. A gross
overshoot still takes the scale-error branch first, since naming the unit
mistake is the more useful reading at a factor of four.

Three review flaws worth not reintroducing: the design gate must never approve
while listing issues (`stage_design_gate` enforces this in code, because the
prompt alone did not hold); unresolved gate findings are never dropped — the
planner writes them into the plan in one last pass, and what the arithmetic
still blocks is carried to the builder via `ctx.design_notes` (see **One run,
thirteen causes** below for why they stopped going to the builder as prose);
and **a reviewer's verdict is not
the last word on anything the harness can measure** — `designReviewAgent`
defaults to the same `NVIDIA_MODEL` as the planner whose numbers it is judging,
so it shares that model's blind spots by construction. A measurement does not,
which is the only reason the gate can now catch what it approves.

**`NVIDIA_REVIEW_MODEL` makes that default changeable, and until now it was
not.** The routing existed for the builders (`NVIDIA_CODE_MODEL`) and for
vision, and the one role with measured evidence of a problem — 12 of 12 logged
verdicts passed, 11 with zero issues and near-identical wording — had no switch
at all, so "the reviewer shares the planner's blind spots" was a diagnosis with
no available treatment. `REVIEW_AGENTS` routes the design gate, the inspector
and the critic through it; it defaults to `NVIDIA_MODEL`, so nothing changes
until it is set. Two limits, both worth stating before anyone reads a result
into it. It only reaches **text** calls, so with a render attached the
inspector and critic use `NVIDIA_VISION_MODEL` and ignore it entirely — the
stage it actually governs is `designReviewAgent`, which is text-only and is
also the one the 12/12 record is about. And **this settles nothing on its
own**: like `NVIDIA_NO_THINK` before it, it makes an experiment reachable and
does not report its result. The arithmetic in `design_checks` is still what
blocks a bad plan today, and that is unchanged either way.

**The inspector is now told to cite evidence per issue**, which is the half of
the same problem that lives in the prompt rather than the routing. Its examples
already carried evidence — a volume, a bounding box, an absence from the
timeline — but only as a pattern to imitate, and an issue with no measurement
in it cannot be told apart from one the reviewer never actually checked. It is
also told that "could not measure X" is a real answer and not to fail a part
for a check it was unable to run, which is `design_checks`' own D0 rule
(a check that *could not run* is reported rather than passing silently) applied
to the reviewer's own claims. **Deliberately prompt-only.** The enforcement
half — an advisory finding when a failing verdict cites nothing — was not
built, because this file's rule for a new check is that a defective input comes
back blocking *and* a correct one comes back silent, and there is no way to
establish the false-positive rate on real verdicts without a live run. It stays
PROMPTED until there is.


## Every check in this file asks whether the part is CORRECT. None of them ever asked whether it was worth making

Everything above this line is a floor, and the floor is high: proportion bands
per family, hand clearances, a wall that prints, a cavity you can actually
drink out of, an edge that is not sharp, a taper that was really built. A part
clearing all of it is **correct**. Correct is also exactly where every logged
run stopped — 58 runs of objects that are recognisably the thing that was asked
for and that nobody would look at twice. The user's own words for the one that
prompted this: *"the output is technically fine, but it's not the best"*.

**Nothing in the knowledge ever asked for more, so nothing in the plans ever
offered more.** `design_intent.key_move` comes closest and asks for the
ORGANISING idea — the taper, the single continuous curve — which is about the
form holding together rather than about anything having been thought about. A
plain shelled cylinder with an unbroken taper is a perfectly good key_move and
a completely generic mug. The other three prose fields are worse: `archetype`,
`stance` and `finishing` can each be answered correctly by describing the
generic member of the family, and every one of the 37 logged plans did.

**So the smallest possible addition: one more field.**
`design_intent.signature` names the ONE considered detail that makes this
object better than the generic one — a recessed foot ring, a thumb rest, a
grip band, a cut-down front — and `agents/design_knowledge.py`'s
`SIGNATURE_MOVES` is the knowledge that answers the question, per family, as
the KIND of move rather than a menu. That library exists because the previous
state of affairs was an LLM being asked for taste with nothing to reason from,
which is the same failure `PROPORTION_LIBRARY` was written to fix for
dimensions.

Four things are checked and all 18 mutations of them fail
`tests/test_design_checks.py`:

- **Missing, a mood, or a refusal — each blocks.** These are instruction
  following rather than judgement, which is why they can block a field with no
  runs behind it: the prompt states all three, and "ergonomic and refined"
  names no feature, commits to no size, and can be pasted onto any object ever
  made. The number is what carries the weight — *a signature is a feature with
  a size on it*, and the size is what proves it was decided for this part
  rather than admired in the abstract.
- **A signature no step builds blocks too, and that is the one worth having.**
  The sentence goes in the intent, the number goes into nobody's step, the
  builder builds the generic object, and **every measured check downstream
  passes it** — because all of them measure whether the part is correct, and it
  is. This is not hypothetical in its built form: `_form_findings` exists
  because three logged vessel plans promised a taper "unbroken from rim to
  foot" and all three built a straight cylinder.
- **Two independent signals, and BOTH have to be absent before it speaks.**
  The words, matched on a shared four-character prefix, and the numbers,
  matched exactly. Either alone fires on ordinary coincidence in the other
  direction — every vessel plan says "rim" somewhere, and 2 and 12 turn up in
  every parameter list. `_SIGNATURE_STOP` is what makes the word half mean
  anything: without the measurement vocabulary in it, "8 flutes 1.5 **deep**"
  matched the shell step's "the inside runs 91.5 **deep**" and the check went
  quiet on a plan that cuts no flutes at all. A word two texts share because
  both state a size is not two texts describing the same feature. The stoplist
  is otherwise kept SHORT and every noun that could name a part of an object
  stays out of it, however common — `rim`, `foot`, `edge`, `face`, `base`,
  `handle` — because a word struck off is a chance to report a plan that
  builds exactly what it promised.
- **The built side is `_articulation_findings`, and it is ADVISORY.** A
  signature is by definition a feature, and every feature of that kind adds
  faces, so a finished part sitting at or under `PRIMITIVE_FACES` did not get
  one: you cannot put a foot ring on a three-face cylinder. That much is
  certain. What is not is the one shape it would be wrong about — a signature
  that is purely a silhouette move ("the waist narrows to Ø68") adds no face —
  and no logged run has produced this defect at all, since no plan ever carried
  a signature. The blocking tier is for defects with a run behind them, the
  rule `_spec_conflict_findings` already follows. Gated on the finishing pass
  having RUN, because a builder reads these mid-build and a base solid is
  supposed to be three faces at step 2.

**Measured before shipping, and that is what settled the blocking tier.** No
logged plan carries a signature, so the unbuilt condition was driven over the
four prose fields that do exist — each of them a planner's own description of
the part its own steps build, so a finding on one is the check misfiring on
real prose. **148 field/plan pairs across the whole record, 0 fired.**

**And the built side has a number of its own, which is the clearest single
statement of the problem in this file.** Of the 80 logged states whose timeline
already carries a fillet or a chamfer — parts that had reached their finishing
pass — **41 sit at or under `PRIMITIVE_FACES`**, one run holding at 4 faces for
eleven consecutive steps. Half the finished geometry in the entire record never
got past the cylinder or the block it was revolved or extruded from, and every
one of those parts passed every check in `design_checks.py`.

Three traps, and two were found by mutation rather than by reasoning.
`_shares_a_word` was first written as "does either word start with the other",
which reads as though it covers `flute`/`fluted`/`flutes` and does not —
**`fluted` and `flutes` are the same word and neither is a prefix of the
other**, so the rule was replaced by a shared-prefix length. The four-character
floor is load-bearing at the other end too: at three, `cap` merges with
`capacity`, and nothing in the tests distinguished 3 from 4 until a case was
written for it. And the abdication branch could be **deleted outright** with
every test still passing, because a bare `"None"` has no digit in it either and
the number check below caught every case while reporting the wrong reason —
the fix is a case that abdicates *and* carries a number.

One interaction worth knowing about, because it is the first time a prose field
has ever been checked. `_plan_substance` deliberately excludes the prose from
its key, since rewriting prose is what a planner does INSTEAD of redesigning.
`signature` is now in it anyway, for `envelope_mm`'s reason rather than as an
exception: it is a field the harness MEASURES. The argument in that function's
own docstring — *a further round cannot do what the previous one failed to do,
because the same arithmetic runs on the same numbers* — held for every check
that existed when it was written, and stops holding for a plan that answers a
missing-signature block by naming a detail its steps already build. Excluding
it would stop the gate on the round the planner got it right.

**What this does not do**, and the honest limit is the same one this file
records for the inspector: it raises the floor by forcing every design to
commit to one differentiator and to actually build it. It cannot tell whether
the differentiator was worth choosing. That judgement needs a working vision
review, and `analysisAgent` and `critiqueAgent` have between them run on two
builds in the whole record — so the aesthetic half is still bottlenecked on the
loop closing, not on anything in `design_checks.py`.


## Every check measured the part that got built. Nothing asked whether it was the part that was ASKED for

`requirementsAgent` produces a six-field spec — `part`, `process`,
`dimensions_mm`, `features`, `constraints`, `assumptions` — and its own
contract says `features` carries *"each hole, slot, pocket, boss, fillet,
chamfer, wall, with its size and position in mm"*. That is the structured list
of everything the user asked for beyond how big the thing is.

**`design_checks.py` read two of those six fields.** `part`, to resolve the
family, and `dimensions_mm`, in `_spec_conflict_findings`. A grep for
`"features"` in that file returned **nothing**, and so did `"constraints"`.

So a brief saying *"a mug with two Ø5 drainage holes in the base"* became a
spec entry naming them, the planner could drop them, and **every measured check
in this file passes the result** — it is hollow, it stands, it is in
proportion, its wall prints, its handle joins and bites, its cavity holds
enough, its edges are broken, its silhouette was really built, its signature is
dimensioned and in the steps. The part is flawless and it is not the object
that was requested. The only thing between that and a delivered part was
`designReviewAgent`, which this file records as having approved 12 of 12 logged
plans, 11 with zero issues and near-identical wording.

**And the same hole was open one level up, in the knowledge.**
`PROPORTION_LIBRARY` ends with a paragraph in capitals — *"DEFINING FEATURES
ARE NOT OPTIONAL. Each family has features without which the object is not that
object: a mug has a handle and a flat base, a vase has an opening, a bracket has
mounting holes, a lid has a lip. If the brief names the object, those features
are required even when the brief never lists them — and if the brief names one
explicitly, dropping it is a build failure, not a simplification."* Nothing read
it. By this file's own standing verdict that is a rule nothing enforces, and it
is the same sentence `FAMILIES` exists to answer for dimensions: *"a rule only a
model ever reads is a rule nothing enforces."* A mug plan with no handle step
was a correctly-proportioned, correctly-walled, correctly-filleted, hollow,
upright cylinder that passed everything.

`_dropped_requirement_findings` and `_family_feature_findings` close both, and
`Family.features` is the checkable form of that paragraph in the same way
`FAMILIES`' ranges are the checkable form of the table above it.

### What makes it safe, which is the whole of the work

Nine things are load-bearing, and all 13 mutations of them fail
`tests/test_design_checks.py` and `tests/test_knowledge_consistency.py`:

- **TWO INDEPENDENT SIGNALS, AND BOTH HAVE TO BE ABSENT** — the rule
  `_signature_findings` already uses, for its reason. The entry's words, matched
  on a shared four-character prefix, and the entry's numbers, matched exactly.
  Either alone fires on ordinary coincidence in the other direction: every plan
  states sizes, so a shared 5 or 30 means nothing by itself, and a plan that
  says "hole" about a different hole is not building this one. Only a plan
  mentioning neither has dropped the requirement.
- **AN ENTRY IS JUDGED ONLY WHEN IT BOTH NAMES SOMETHING AND SIZES IT**, and
  that bar is where the safety comes from rather than being a convenience. It
  is also exactly what the spec's own contract asks for. An entry stating
  neither is a spec problem and this is not the check for it.
- **`constraints` WAS TRIED AND IS NOT READ.** A constraint is a freeform
  sentence and the useful ones are COMPARATIVE. The very first spec this was
  driven against said *"must hold at least 350 ml"*, and `EXAMPLE_PLAN` — the
  artifact this file holds up as correct, whose step 2 states 368 ml — was
  reported for dropping it, because 368 is not 350 and the plan never writes the
  word "hold". The non-comparative ones break the same way: a constraint naming
  a 20 mm shaft is satisfied by a Ø20.4 bore, since `ASSEMBLY_FIT` puts 0.2 of
  clearance per side on it, so **the number that satisfies the constraint is
  deliberately not the number the constraint states**. Number equality cannot
  decide either, and this was caught in the first smoke test rather than by
  reasoning about it. `features` has none of that shape. Write the constraints
  half when something can read an inequality, not before.
- **A COUNT IS NOT A DIMENSION.** `{"type": "drainage hole", "diameter_mm": 5,
  "count": 2}` states a 2, and so does every plan of two or more steps once the
  rim is filleted R2 — so a quantity read as a size makes the number signal
  match on nothing at all. **The check was silent on the very first defect it
  was pointed at**, and only because of that. `_COUNT_KEYS` excludes them.
- **A STEP'S OWN ORDINAL IS NOT ONE EITHER.** `_STEP_ORDINAL` strips it before
  the plan's numbers are harvested; without that, a nine-step plan states 1
  through 9 before it has said anything at all, and every small dimension in
  every spec matched.
- **WORDS COME FROM THE SPEC'S STRING VALUES, NEVER ITS KEYS.**
  `diameter_mm` and `positions_mm` are this system's own schema, so matching a
  plan against a key name is matching it against `agents/requirementsAgent.py` —
  the plan would have to have adopted the spec's field names to score. The first
  test written for this was **vacuous** and passed with the mutation in, because
  every word in those two keys is in the stoplist already; the case that catches
  it needs a key whose word is not stopped (`spacing_mm`) and which the plan
  happens to use.
- **THE PLAN'S VOCABULARY IS ITS STEPS AND PARAMETERS, NEVER ITS INTENT PROSE.**
  A promise written in the intent that no step builds is the failure this file
  records three times over — three vessel plans said the taper ran unbroken from
  rim to foot and every one built a straight cylinder. Parameters count beside
  the steps because a plan declaring `handle_span` has decided there is a
  handle whatever its prose says.
- **AN EXPLICIT NEGATION SILENCES THE FAMILY CHECK.** "A handleless mug" is a
  real object and a real request, and reporting it is a fault found in correct
  work. `_negated` reads the whole spec — the part line, the constraints and the
  assumptions — for the suffix form, the bare negative and the preposition. The
  synonym lists are deliberately WIDE (a plan saying "grip", "loop" or "ear"
  anywhere is taken to have a handle) because going quiet costs a finding and
  firing wrongly costs a correct plan a round.
- **`Family.features` CARRIES ONLY WHAT THE PROSE ALREADY STATES**, and
  `test_knowledge_consistency` holds every entry to a word the prose uses for
  that family, either in its own row or in the DEFINING FEATURES sentence. Two
  entries: the mug's handle, and the phone stand's slot — the only dimension in
  that row describing what the object is FOR. The redundant ones are left out
  ("a vase has an opening" is already D4 from two directions, and a second
  finding for one root cause buries the fix), and so are the families whose
  defining features the prose names but `FAMILIES` has no entry for: bracket,
  lid, wall hook. The phone stand's front lip is deliberately absent too — a
  stand without one is still a stand, and encoding it would be the invented
  general rule this table exists to avoid, which has lost all seven times it has
  been tried here.

### The tier, and why it is not blocking

**ADVISORY, and the tier is set by what is MEASURED rather than by what is
certain.** The rule is instruction-following, not judgement — the spec is stated
to be authoritative for WHAT to build, `_brief_block` tells every stage so, and
`designPlannerAgent` is now told outright that every listed feature must appear
in a step and that the harness checks it. That is precisely the argument that
lets `_signature_findings` block a field with no runs behind it.

What is missing is the other half of that argument. **That check was driven over
148 field/plan pairs from the real record and fired on none**, and no equivalent
replay could be made here: `self_correction_logs/` is gitignored and absent from
this checkout, which is the ordinary case for a fresh clone. So the DETECTOR's
false-positive rate is unknown, and a blocking finding on an unmeasured detector
is the replan-spent-on-a-hypothesis this file refuses everywhere else. **Replay
both checks over a real record and promote them if they come back silent.**

What stands in its place is weaker and should be read as such: every corner of
every family range in `test_design_checks`' existing sweep, driven through both
checks with a plan that builds what its family requires, comes back silent.

### The fixtures were resting on an incorrect plan

`test_design_checks`' shared `plan()` helper defaults to a "Coffee mug"
archetype, and `DEFAULT_STEPS` had **no handle step in it**. Its own comment
says everything the helper returns has to be a correct plan, *"so a check firing
on it is the check being wrong"* — and by `PROPORTION_LIBRARY`'s own sentence a
mug plan without a handle is not correct. Three assertions demanding total
silence on "a correct mug" had been resting on that, and the new check fired on
all three the day it landed. `DEFAULT_STEPS` builds the handle now, stated in
PROSE rather than in coordinates so `_handle_geometry` still finds no arc to
judge — otherwise the attachment, opening and reach checks would put their
findings into every case in the module.

That change then exposed a second, sharper one. The `A GRIP IS NOT A LOOP`
cases — is a thumb recess a loop, is a grip hole one — inherited
`DEFAULT_STEPS`, so once it said "handle" their assertions were really about
the steps and would have passed whatever the archetype said. They take
`NO_HANDLE_STEPS` now, which is silent on the question, so the archetype is
what they actually test. Both directions of that section were affected: the
false-positive half started failing, and the **positive** half (a grip hole
still blocks) would have started passing vacuously.

### What this does not do

It reads the features the spec LISTS and the ones the family cannot be without.
A feature the user asked for that `requirementsAgent` never put in the array is
invisible to it, and so is one the plan builds under a name sharing no word with
the spec's. **The built side cannot help either**: this is not a defect any
number the bridge exports can see — a mug with the drainage holes and one
without have the same envelope, the same fill, the same footprint and the same
stance, and the genus differs only when the missing feature happens to be a
hole. The check has to be on the plan, at the gate, which is also where it costs
no agent call and no build step.

### ENRICHING THE SPEC WAS MEASURED AND NOT BUILT

The obvious next move is upstream: `requirementsAgent`'s contract describes
`features` as *"each hole, slot, pocket, boss, fillet, chamfer, wall"* — things
the BRIEF names — and never mentions the features the OBJECT requires, while
`PROPORTION_LIBRARY` states in capitals that those are required whether the
brief lists them or not. So teach the requirements stage to enumerate them, and
this check gets more to enforce. Two measurements say don't.

**The contract is already being ignored, in the right direction.** Across 47
logged specs the entries are not machined features at all — they are the
object's PARTS: `{"type": "handle", "span_mm": 50, "depth_mm": 35}`,
`{"type": "neck", ...}`, `{"type": "base", ...}`, `{"type": "opening", ...}`.
The agent is doing the useful thing on 39 of 47 without being asked to.

**And where it is not, the enrichment changes nothing.** Eight specs come back
with `features: []`. Three are correct (two cubes and a modify request — a cube
has no parts). The other five are a water bottle, two mugs, a Coca-Cola bottle
and a vase. Replaying `_dropped_requirement_findings` over those five real
plans with the missing part ADDED to the spec by hand: **all five stay silent,
and all five are right to.** Four plans name the part outright. The fifth — the
vase, given an `opening` — is silent on BOTH signals: `_shares_a_word` matches
`opening` against the shell step's *"open cavity"* on their shared four-letter
prefix, and 42.5 is in the plan as `neck_diameter`.

That is the two-independent-signals rule working exactly as designed, and the
consequence is that a richer spec buys this check nothing on any run in the
record. **The thin spec did not cost anything measurable — the planner built
the parts anyway.** It is therefore also not the explanation for the flat plan
length recorded above; that remains unexplained.

Reopen this only with a logged run where a plan genuinely DROPS a part the spec
never listed. Enumerating parts into the spec on the strength of the contract's
wording alone would be a change with no observed defect behind it, which is the
replan-spent-on-a-hypothesis this file refuses everywhere else.


## The plan is the decomposition of the job, and it was rendered as a paragraph

`_plan_block` hands the builder the approved plan as one flat numbered list,
every turn, unchanged from the first call to the ninetieth. That list IS the
decomposition — it is the whole of what the planner broke the job into — and
nothing tracked a single step of it:

- **The builder had to work out where it was from its own history**, which is
  exactly what `format_history` compacts: an older step that succeeded keeps
  its thought, result and digest and **loses its script source**. So the record
  of what has been built gets thinner as the build gets longer, at precisely
  the point the plan gets harder to hold.
- **`_pieces_block` is the nearest thing that existed and it is about BODIES**,
  and only renders for a plan that makes more than one solid. The median logged
  plan makes exactly one, so on an ordinary run nothing at all said which steps
  were done. A fillet, a pocket, a foot recess and a chamfer make no body.
- **A step nobody ever reached was invisible.** `_build_outcome_block` speaks
  for a build that was capped, stalled or stopped on the clock, and returns
  `""` for one that declared itself `done` — so a build that skipped its
  finishing pass and called `done` looked, to every reader downstream, exactly
  like a clean finish.

That last one is the loss that matters, because **a plan's last steps are its
finishing pass and its one considered detail** — the two things `design_checks`
spends most of its blocking tier asking for — and a part missing them measures
perfectly correct on every number the bridge exports.

`plan_step` is the mechanism. Every `run_script`, `run_action` and `run_actions`
may carry `"plan_step": N`, the numbered step of the approved plan that call is
building. The plan then renders back as a **tick list** — `[x]` built, `[!]`
tried and still failing, `[ ]` not reached — and a step nothing ever claimed is
reported to both reviewers and to the next build attempt through
`_build_outcome_block`, which already reaches all three.

Seven things are load-bearing, and **all 13 mutations of them fail
`tests/test_actions.py`, `tests/test_pipeline_flow.py`, `tests/test_ledger.py`
and `tests/test_contracts.py`**:

- **READ FROM WHAT THE BUILDER SAID, NEVER INFERRED.** The obvious
  implementation matches each script against the step's prose, and that is the
  vocabulary guess that had just cost this project a reverted check — a plan
  stating `widest_diameter` read as a plan with no belly in it. A wrong ✓ is
  worse than no ✓: it tells the builder it has already built something it has
  not. **One narrow inference was added later and it reads MARKERS, not
  prose**: an unlabelled catalog action ticks the first unclaimed step whose
  own marker is that action, and only when the step's quoted body names
  include the body the action works on. See **One run, thirteen causes** for
  the run a missing tick cost an hour.
- **NO LABELS MEANS NO CLAIM.** `_unbuilt_plan_steps` returns `[]` when nothing
  was labelled, because with no labels there is no evidence either way — and
  reading that as "it built none of them" would report every build in this
  project's history as having skipped its entire plan. The mutation that drops
  this fails the suite.
- **`[!]` IS NOT `[ ]`.** A step tried and still failing is a different thing
  from one nothing has reached, and the flat list could show neither. It also
  still counts as reached, so it is not reported twice.
- **THE OPTIONAL FIELD IS TYPED, AND IT IS THE FIRST NUMERIC ONE IN EITHER
  TABLE.** That makes `_shape_violations`' bool guard live for the first time —
  its own comment said *"nothing here wants a number yet, but the asymmetry is
  the kind that gets noticed only after it ships"*. `True` is not step 1.
- **EVERY WAY A SCRIPT CAN BE SENT CARRIES IT.** `run_script`, `run_action` and
  each element of a `run_actions` batch. Driving only `run_script` MISSED the
  other two call sites entirely — both mutations passed until a case existed
  for each, which is the assert-the-call-site trap this file keeps recording,
  met three times over inside one mechanism.
- **`_build_outcome_block`'s SILENCE CONDITION HAD TO CHANGE**, and that is the
  case the whole thing exists for: a `done` that never reached the last steps
  of its plan has no cap, no stall, no clock, no recurring error and no failing
  last script, so every other test in that function reads it as a clean finish.
- **AN OPTIONAL FIELD NO PROMPT NAMES CAN NEVER BE SENT.** `test_contracts`
  derives this from `AGENT_OPTIONAL_FIELDS` rather than listing it, so a field
  added later is covered the day it lands: the harness accepting a field and
  the model never being told it exists is a mechanism that is inert by
  construction.

**MEASURED, AND THE MEASUREMENT IS SMALLER THAN THE MECHANISM.** No logged run
has ever sent a `plan_step`, so what the record can answer is only how often a
plan step went unbuilt — matched by operation keyword, which is the guess the
shipped code refuses to make, so read it as background rather than as this
check's output. Of the 8 builds that called `done`, **1 would have reported an
unreached step** (`20260803_005214`, its finishing pass — and that builder had
already named it in its own summary, which is the behaviour being asked for).
Of the 26 that died, 15 would, and those are already covered by the cap/stall/
clock branches. So **the reporting half is a small addition and is honest about
it**; what is unmeasurable from this record is the tick list itself, since no
run has had one.

That makes it a hypothesis in the same sense mandatory markers are, and it is
held to the same rule: **adoption is recorded**. `BuildOutcome.labelled_scripts`
counts them against `scripts_run`, `ledger.Row.labelled` carries it per run, and
`python ledger.py --rows` prints it beside the marker columns — so "is this
being used at all" is answerable before its silence is read as anything.

### And the rule about where a step ENDS contradicted the worked example

`designPlannerAgent` read *"Keep every step ATOMIC and verifiable (one feature
per step)"*, while `EXAMPLE_PLAN`'s own step 1 deliberately does THREE things —
declares seven parameters, sketches the half-profile and revolves it. That is
not sloppiness in the example: this file records that a step which only creates
parameters buys nothing, that `20260728_213222` spent one of five steps on it
and then hardcoded every millimetre anyway, and that `geometryAgent` was changed
to fold parameters into the base body's own script. So the rule and the artifact
6 of 12 logged plans transcribe VERBATIM said opposite things, and the example
is the one that gets copied.

Now that the builder ticks steps, a step has a concrete meaning it did not have
before: **one thing the builder can build and check in one go, and the unit a
reviewer can be told was never reached.** The rule says that, and then says both
directions, because they pull opposite ways — parameters ride with the first
solid they dimension (do not split what cannot be checked apart), and each piece
and each listed feature gets its own step (do not merge what the build will do
separately). A step carrying three features is **one tick for three decisions**:
a builder that gets two done and moves on leaves the third unbuilt with the box
ticked.

And the length of a plan follows the object rather than a habit — the measured
gap this leaves open, below. `test_knowledge_consistency` pins the example
against the rule in both directions, and pins that the tick list the prompt
promises actually exists in `AGENT_OPTIONAL_FIELDS`; all five mutations fail.

**What this does NOT do.** It does not make the planner write a longer or better
plan — it removes a contradiction and tells it what a step is, which is prompt
work with nothing enforcing it. The measured gap is unchanged and is worth
stating plainly: across 44 logged plans the **designed** content is a median of
**2 non-skeleton steps** (32% have ≤1), plan length is 3–12 with a median of 6
whatever the object is, and it correlates with the spec's feature count at only
**0.34** — a cube gets 3 steps and a Coca-Cola contour bottle got 4. Nothing
here changes that, and nothing here can see a step that should have been in the
plan and was not.


## A vase came out a lens, and the action's own description is what asked for it — 20260906_014421

`20260906_014421` is one of the four runs in this project's history to reach
`finished`, and it is worth reading as the current ceiling on output quality
rather than as a bug. Its `archetype` reads *"a hollow vessel with a flared
belly and a narrow neck"*, and what it built is a **symmetric lens on a stem**:
10 faces, 133 cm³, standing, hollow, inside every band.

**Every measured check in `design_checks.py` passed it, and every one was right
to.** That is the point rather than an oversight: each of them asks whether the
part is CORRECT, and it is. `_form_findings` is the built-side sibling and could
not speak — it separates a taper from a cylinder, and needs the base body still
bare under `PRIMITIVE_FACES`, by which time this one was shelled. And once a
vessel is hollow, **a lens and a vase have the same bounding box, the same
`base_footprint_mm2`, the same `top_opening_mm2` and the same genus.** No number
the bridge exports separates them.

**Nor is the plan under-specified, which is the trap here.** It states
`widest_diameter = 85` as a parameter, says in its own stance *"widest diameter
85 mm at mid-height"*, and its step states the bulge — `21.25 mm outward`. The
belly has a size and a position. The plan is internally complete.

### What was actually wrong: the catalog told it to

revolve_curved_profile's planner note read, verbatim:

> Reach for this whenever the side is not a straight line: a waist that narrows
> to hand width and flares again, **a shoulder that swells before the neck, a
> belly.**

A shoulder that swells before the neck is TWO bows. A belly beside a neck is
two. And **this action builds exactly one**, whose fullest point is at exactly
mid-height — that is not a style, it is the template:
`addByThreePoints(p3d(foot_r, 0), p3d(mid_r + bulge, -h / 2.0), p3d(rim_r, -h))`,
with the spline variant deviating on a half sine that peaks in the same place.
So the description listed, as reasons to reach for it, three shapes it cannot
make. A vase's belly does not sit at half its height either — which is exactly
why a symmetric single arc reads as a lens rather than as a vase.

Worse, asking for those **does not fail**. There is no slot for a second bow and
none for where the bow goes, so the action quietly builds the one symmetric arc
it can and reports success — the silent-wrong-success shape this file keeps
paying for, arriving through a description rather than through a template.

The note now leads with the limitation, names the two shapes it cannot place (a
second bow, and a low one), says outright that asking anyway builds the arc it
can rather than failing, and routes everything else to `revolve_outline` — which
already describes itself as *"THE ACTION FOR A SILHOUETTE THAT IS BOTH STEPPED
AND CURVED"* and was sitting in the same catalog the whole time.

**Pinned against the template, not asserted.** `test_actions` reads the arc's
middle argument out of the rendered source and requires it to be at half the
height, so a template that moved the apex would leave the note claiming
something false and turn the suite red. That is the same "two independent
statements of one fact" idiom `test_knowledge_consistency` uses for the family
table. All three mutations fail the suite: the old note put back, the apex moved
off mid-height, and the routing to `revolve_outline` deleted.

### The same audit found `loft` denying what it builds

Auditing the other body-makers the same way — does the note promise what the
template makes — turned up one more, and it is the same defect read backwards.
`loft`'s planner note said:

> Use when a revolve cannot describe it and **a straight taper is not enough**.

A two-circle loft is a straight taper. The template settles it without needing
Fusion: it asserts its own volume against the conical frustum those three
numbers describe — `V = π/3 · h · (r1² + r1·r2 + r2²)` — and **raises when the
body is not that shape**, so the side is ruled by the action's own contract.
The one thing the note named as the reason to reach for it is the one thing it
cannot do, and a planner that took the advice would get a straight taper
silently, with the template confirming it.

What `loft` actually has that revolve_profile does not is `base_z_mm`: it
builds the frustum BETWEEN TWO HEIGHTS, so it is the action for a piece that
stacks — a neck standing on a body, a flared foot under one. The note now says
that, says the side is straight, carries `ATTACHMENT`'s overlap rule (a piece
that merely touches leaves two bodies, at the action most likely to stack one),
and routes a non-straight side to revolve_curved_profile or `revolve_outline`.

Pinned the same way: `test_actions` reads the frustum formula and the raise out
of the rendered template, so the note cannot claim a shape the code denies. All
three mutations fail the suite.

**The general lesson is worth more than either fix.** An action's `planner_note`
is the only thing standing between a planner and a shape it cannot make, and
both of these were wrong in the same direction — promising more than the
template builds, with no failure when the promise was taken up. Neither could be
found by running anything, because both actions BUILD CLEANLY; they were found by
reading each note against its own template. Audit a new action that way before
shipping it, and note that the template's own outcome assertion is usually the
proof: `loft` says what it is in the formula it checks itself against.

### A check was built for this, measured, and REVERTED — read this before building it again

The obvious mechanism is a `check_plan` finding: a part of the silhouette the
intent NAMES that no step or parameter gives a size. `SKETCH_CRAFT` already
argues for it and is knowledge only, which by this file's standing verdict makes
it a rule nothing enforces. It was written, replayed over all 80 logged plans (74
name no landmark, 6 name one), and came back **2 fire, 4 silent** — the two being
the lens-vase's two plan attempts, on `belly`. That reads exactly like the
standard this file sets: the defect caught, every correct plan silent.

**It was wrong, and it took driving a constructed case to see it.** The vase
never writes the word *belly* in a step — it writes `widest_diameter`. So the
check was firing on a VOCABULARY MISMATCH and not on a missing dimension, which
is the false-positive class this module guards hardest against, dressed up as
the one true positive in the record. Adding the clause that fixes it — a stated
`bulge` is the bow's magnitude, so a plan reading *"a waisted body"* whose step
says only `bulge -8 mm` must stay silent — then makes the vase silent too, and
the check has **no observed positive left anywhere in the record**.

Three things worth keeping from it:

- **A landmark can be dimensioned under another name.** `widest_diameter` is a
  belly, `base_diameter` is a foot. Any check matching a plan's prose against a
  fixed vocabulary of body-part nouns will report plans that used the other word,
  and the record shows the other word is the common one.
- **The measurement looked right and was not.** 2 fire / 4 silent over the whole
  record is the shape of a good result, and the two firings agreed with the one
  part anybody had complained about. What exposed it was constructing a case the
  record does not contain (a waist stated only as a bulge) and asking why it
  fired — not the replay, which confirmed the wrong thing confidently.
- **The defect here is a JUDGEMENT, not an omission.** A symmetric arc with equal
  foot and neck diameters and its widest point at half the height is a lens. Every
  number needed to say so is in the plan; what is missing is the taste to reject
  it. That is the *worth making* problem this file already has a section on, and
  it is bottlenecked on a working vision review rather than on arithmetic.


## The knowledge demonstrated the thing it blocks a plan for

`SIGNATURE_MOVES` says in capitals that **A SIGNATURE IS A FEATURE WITH NUMBERS
ON IT, not an adjective**, and `_signature_findings` **blocks** a signature with
no digit in it. Directly under that sentence sat the worked list, thirty-one
moves across ten families — and **22 of the 31 carried no dimension at all**:

    a recessed foot ring so it sits on a rim, not a full face
    a flattened thumb rest on the top of the handle
    a pouring lip cut into one side
    a dished top face for the thumb
    a patterned vent field on one face

Every one of those is a signature this system would reject before the build
starts, and the rejection costs a full design-gate round at the 138–700 s a
planner call this file measures. It is the `EXAMPLE_PLAN` failure again — the
artifact the planner copies failing the checker that judges its output — and it
matters for the same measured reason: **6 of 12 logged plans returned
`EXAMPLE_PLAN`'s prose verbatim.** A menu of undimensioned phrases beside a
blocking rule teaches the rejection, whatever the sentence above it says.

All 31 carry a size now, and **eleven of them state it as a FRACTION of a
dimension the planner has not chosen yet** — `Ø0.65 x body`, `R0.25 x width`,
`0.7 x height`, `0.4 x the bore`. That is the resolution of the tension the
change creates: dimensioning the examples makes them more pasteable, and the
section's own first line is *"the KIND of move, never a menu to copy"*. A
relative figure clears the block and still cannot be pasted, because it has to
be resolved against the part actually being designed — which is what
`DESIGN_DERIVATION` asks of every other number in a plan.

**The test that was there asserted the RULE and never the demonstration.**
`test_knowledge_consistency` checked `"FEATURE WITH NUMBERS ON IT" in
SIGNATURE_MOVES` — true the whole time. Every worked move is now extracted and
driven through the harness's own `_HAS_NUMBER` and `_ABDICATION` screens rather
than a regex written in the test, so the list and the checker cannot drift the
way `EXAMPLE_PLAN` and its checker are deliberately kept as one object. The
extractor asserts it found at least 28 moves across the ten families, since an
extractor that stops finding them asserts nothing.

### Two of them could not be built either

Auditing the same 31 against `fusion_actions.planner_view()` found the defect
this section already records once — CLAUDE.md's own words: *"SIGNATURE_MOVES had
exactly that problem — it used a fluted grip band as its worked example of a
good signature while the catalog's only pattern was rectangular"*, and
*"knowledge that asks a planner for something nothing can make is worse than
silence"*.

- **Vase, "one asymmetric swell ... on one side only".** Every body-maker that
  can make a vase is a solid of REVOLUTION and therefore symmetric by
  construction, and `loft` blends two ROUND sections, so nothing in the catalog
  can put a bulge on one side of one. Now a single flute run alone, which
  `flute_band` builds at `count` 1 and which serves the same idea — the
  silhouette changing as you walk past.
- **Pen cup, "a top face angled 10 deg".** No action cuts on a slant, and the
  only construction plane either cheatsheet teaches is `setByOffset`, so an
  inclined cut is reachable by neither an action nor a taught recipe. Now a
  flared rim, which `revolve_outline` states as stations.

The rest were checked and stand: the mug's thumb rest is a `cut_pocket` from
above, its foot recess a round `face_pocket` on the bottom face, the bowl's
pouring lip a notch cut down through the rim, the coaster's radial flutes a
`slot_cut` under `pattern_circular`, the knob's collar step a raised `groove` —
which the catalog's `groove` entry names in those words.

The phrase-to-action mapping is pinned in the test, following the precedent of
the profile-first section rather than trying to be exhaustive: an exhaustive
clause-by-clause table would be a hand-maintained judgement, which is the kind
that goes stale silently.


## The spec is not the user, and reading it as the user disarmed D9 on every run there has ever been

`_dims_pinned` decides whether the family proportion band may BLOCK. Its
docstring gives the right reason — *"PROPORTION_LIBRARY is explicit that 'a
dimension the user gave always wins' ... without this, asking for a 200 mm tall
mug would be refused by the harness on the user's own instruction"* — and then
answered a completely different question:

```python
    for key in _DIM_KEYS:
        ...
        if any(_number(v) for v in values):
            return True
```

**Any number, anywhere, under any dimension key.** And
`requirementsAgent`'s contract makes `dimensions_mm` **mandatory** and tells it
to fill the numbers in from the same family table this check measures against,
recording each one under `assumptions`. So on every real run the spec carried
numbers, this always said yes, and **the one blocking check on the part's
overall proportion was a note — always.**

Driven against a realistic mug spec whose only number is a wall thickness its
own `assumptions` says it invented, a **300 × 300 × 95** envelope — H/Ø 0.32
against a Coffee mug band of 0.95–1.31 — came back as:

    NOTE  D9  ... The Coffee mug entry allows 0.95–1.31, and the brief pins
              the size, so this is the user's call.

Two defects in one line. The check is off, and the sentence is **false**: the
brief pinned nothing, and that claim went to the reviewer, the planner and the
builder. That is the class `test_contracts` exists for — a claim about the
system that is not true — arriving from inside a measurement rather than from a
prompt, where nothing was looking for it.

`design_coverage` scores D9 MEASURED and proves it blocking by calling
`check_plan(plan)` **with no spec at all**, which is the one case a run never
produces. The proof and the runtime never met.

### Two narrowings, and they are independent

- **A PER-FEATURE SIZE PINS NOTHING.** A wall thickness, a fillet radius, a hole
  diameter constrain no overall proportion, so none of them can make one the
  user's call. True whether or not a brief is available, so it always applies.
- **AND THE USER HAS TO HAVE ASKED.** `check_plan` takes the brief now and
  `stage_design_gate` passes `ctx.brief`; a measurement in the user's own words,
  or a plain size word ("a big mug", "a slim vase", "a tiny espresso cup"), is
  what makes the size theirs. Otherwise the spec is the pipeline overruling the
  pipeline, on numbers an agent read out of the table the band comes from.

**The soft direction is the safe one here and the design leans that way
deliberately.** A wrongly-softened finding costs a catch; a wrongly-blocking one
refuses a part the user asked for by name, which is the failure this file guards
hardest against. So the size-word list is generous, and **`brief=None` keeps the
old reading exactly** — a caller that cannot say which it is starts blocking
nothing it did not block before.

`_dims_pinned` returns the REASON rather than a bool, and the finding renders
it, so it can no longer say the brief did something the spec did.

**And the scorecard now drives the shape a run produces.** `design_coverage`'s
D9 proof called `check_plan(plan)` with no spec and no brief — which happens on
no run, since `stage_design_gate` always has `ctx.requirements` and
`requirementsAgent`'s contract makes `dimensions_mm` mandatory. It is an
INTERSECTION of two cases now, the device D4 already uses for its two
independent halves: a spec whose only number is a wall thickness with no brief,
and overall dimensions with a brief that never mentions size. With `|` instead,
removing either narrowing leaves the other supplying the D9 and the proof
passes vacuously — confirmed by putting each back.

The trap, the same one this file records for the settled-row chip at `_settle`:
**every unit check for this passes with `ctx.brief` dropped from the call
site.** `test_design_gate` drives the real gate both ways — a 300 mm mug on a
brief that never mentions size must be blocked, and the same plan on "a really
big mug" must come back a note that one gate call settles. All 5 mutations fail
the suite.


## Eleven of the 28 objects the knowledge claims to know had no check on them at all

`describes()` and `resolve_family()` answer two different questions and the
combination had a hole in it that nobody had looked at. Measured:

| | |
|---|---|
| words in `KNOWN_OBJECTS` | 28 |
| resolving to a `Family` | 17 |
| **resolving to nothing** | **11** — wall hook, hook, drawer pull, pull, bracket, case, washer, spacer, gear, hinge, lid |

For every one of those, `describes()` says **yes** — so `research._unfamiliar`
does not fire and **no research runs** — while `resolve_family` says **no**, so
the D9 proportion band, the D6 stance floor, the D4 hollow check, the D8 wall
band, the cavity arithmetic and the defining-feature check are all skipped.
*"Design a wall hook"* reached the builder with no arithmetic floor under it
and nothing had looked the object up either. A third of the vocabulary this
file claims to describe was in that state.

`FAMILIES`' own comment is still right about why: *"an entry whose dimensions
are relational rather than absolute (L-bracket, washer, gear) belongs in the
prose alone — inventing a band for it would be exactly the made-up rule this
file keeps having to delete."* A washer's OD is twice its ID at any size. But
**a dimension is not the only thing an entry can carry**, and `Family.features`
had just been added. `DEFINING FEATURES ARE NOT OPTIONAL` already names a
feature for most of them, and a feature is checkable while claiming no number
at all.

Eight entries, declaring `features` and nothing else — Wall hook, Drawer pull,
L-bracket, Washer/spacer, Spur gear, Hinge, Lid, and Bin. A washer with no
bore, a gear with no teeth, a bracket with no mounting holes and a lid with no
lip are now reportable, and **how big any of them should be is still not
something this table says**. `test_knowledge_consistency` holds every one to a
word the prose uses for that family, so the tier cannot quietly acquire a
dimension.

**`Bin` is the one that was a plain contradiction.** `DESIGN_DEFECTS`' own D4
line reads *"A vessel — mug, cup, bottle, vase, bowl, box, bin"*, and `bin` was
the only word in that list the table could not resolve — so D4, the check that
sentence defines, was silent on every bin anyone ever asked for. It claims
`vessel` and `stands` and no dimension.

Four things came out of doing it, and three were only visible once the entries
existed:

- **A family that endorses no shape must not silence the checks that judge
  one.** `_envelope_findings` did `return findings` the moment any family
  resolved, so adding a feature-only entry switched the accidental-cube note
  off for that object with nothing saying so. It falls through now unless the
  family actually states a range, which is what the cube rule is supposed to
  yield to.
- **Two prose rows state a Ø that names a FEATURE, not the part** — "grip Ø12–16"
  on a drawer pull, "pin Ø3–5" on a hinge. The prose-vs-data comparison would
  have demanded those become the family's own diameter, which would have been
  wrong; it is now scoped to families that declare a dimension.
- **`_signature_findings` blocks on every plan whatever its family**, so a
  family the moves list does not reach is a plan asked for a design with
  nothing to reason from — the exact argument `test_knowledge_consistency`
  already makes for that check. Eight new rows of moves, and **the new
  screen written one commit earlier caught two of them with no dimension on
  the way in.**
- **That "every family has a move" check was a SUBSTRING test** and passed when
  the `Lid` heading was renamed to `Lid_gone`, which still contains it. It
  matches a heading at the start of a line now, accepting either the full name
  or its first half, since the list writes "Tumbler / cup" in full and shortens
  "Enclosure / box" to "Enclosure". Found by mutating, not by reading.

Bare **`pull`** is deliberately still unresolved: `\bpull\b` matches "a cable
pull-through", and a wrong resolution reports a fault in a correct part, which
is the one failure this table must not have. `describes()` still covers it, so
nothing researches it either — that one stays as it was.

The cost is **+2139 characters on `DESIGN_KNOWLEDGE`** (36,665 → 38,804), which
is the planner's and the gate's payload and is sent once or twice a run, not
the 42 KB builder sheet that gets resent forty times.


## The planner was rejected by arithmetic it was never given

Reported as the design agent making a lot of mistakes the design check catches.
Every blocking finding `check_plan` can produce was enumerated and matched
against the planner's whole context — its own `INSTRUCTIONS` plus the 38 KB of
`DESIGN_KNOWLEDGE` — and on paper the coverage is broad: the opening floor, the
wall floor, the member section, the cavity floor, the finishing pass, the
transcription and abdication screens, the unknown action, the signature's three
rules are all stated somewhere a planner reads.

**So it was measured instead of reasoned about**, by writing plans the way a
model following this prompt writes them and running the shipped
`check_plan` over them. Two causes account for almost all of it, and neither is
a gap in the rules — both are a rule the planner is given in a form it cannot
compute with.

### The envelope of an attached piece was taught as spot examples, and one of them was wrong

`_self_consistency_findings`, `_handle_reach_findings` and
`_attachment_findings` are the densest cluster of blocking checks in the gate,
and they all rest on one fact: **a swept path is a CENTRELINE, so the solid
stands half a section off it in every direction** — outward past the bulge,
upward past the top end, inward past each attachment. The prompt stated that
fact three times, in three different paragraphs, each as a remedy after a
fault rather than as the construction, and never once as the chain that gets
from the two numbers a planner actually chooses (the clear depth and the
section) to the four it has to declare.

The measurements, on the dominant object class:

| | clean |
|---|---|
| 288 mugs, envelope derived the way the prompt's illustration reads | **0** |
| 48 mugs already obeying `ATTACHMENT`'s span rule, top end and width free | **8** |
| 624 mugs built by the construction block now in the prompt | **624** |

The first row is the sharp one, and it is not a straw man: **the prompt's own
worked line was wrong.** *"For a Ø85 mug 95 tall with a handle sticking out 30,
that is `{"width": 115, ...}`"* — where the plan's own `handle_depth` parameter
is defined two screens earlier as the CLEAR GAP the fingers pass through. A
Ø11 bar then adds its whole diameter, not half of it, and the gate reports the
part needs **126**. So the one illustration a planner reaches for taught, to
the millimetre, the defect the check exists to report.

The fix is a closed form — `ends apart = 2 x (d + s/2)`, `clear opening = ends
apart - s`, `upper end <= envelope height - s/2`, `envelope width = standoff +
s/2 + body_dia/2`, which is `body_dia + d + s` on a straight side — with the
worked case beside it and the wrong 115 kept as the named wrong answer.

**Pinned by DRIVING it, never by grepping for its words**, the device
`sweep_recipe()` already uses one file over and for the same reason: a
paragraph that merely mentions half a section satisfies any substring test
while teaching the wrong number. `test_knowledge_consistency` builds a mug
from those formulas, runs the real `check_plan`, and requires no blocking
finding — then stops the width at the gap and requires the width finding back,
so the check cannot go quiet on a gate that stopped measuring.

### The class band and the family band disagree, and the check blocks on the family band

`PROPORTION` prints four general H/Ø bands and says the family table is
authoritative where it lists the object. `PROPORTION_LIBRARY` then prints Ø and
H per family and **never prints the ratio** — which is the one proportion
number a plan is rejected for. A planner had to reconstruct it, and for four
of the six families that is not a lookup: five entries need the CORNERS of two
independent ranges (shortest over widest to tallest over narrowest, which
nothing says), and `Vase` states no Ø at all — its row says *"widest Ø =
0.35–0.5 x H"*, which has to be INVERTED to become 2.00–2.86.

Meanwhile the class bands sitting directly above are wider **in both
directions**, and the knowledge's own guard clause covers only one of them:
*"a part inside its family's range is CORRECT even if it sits outside the
class range"*. The converse is what actually happens and it is a rejection.
Measured against the shipped gate:

| | class band | family band, +`RATIO_MARGIN` | |
|---|---|---|---|
| Vase | 2.0–4.5 | 1.70–3.29 | a vase at the class band's own **4.5 blocks** |
| Tumbler / cup | 1.0–2.0 | 1.06–2.30 | a tumbler at its own **1.0 blocks** |
| Bottle | 2.0–4.5 | 2.27–4.79 | |
| Pen cup | 1.0–2.0 | 0.85–1.81 | |

Four of the six families that carry a band have a class band reaching outside
it. *"A slim vase for single stems"* is one of `model_bench.py --design`'s own
held-out briefs, and sized at the class band it is refused.

`design_knowledge.PROPORTION_BANDS` prints the band per family, **rendered from
`FAMILIES` rather than typed**, so the number a planner is shown is
arithmetically the number it is judged by whatever anyone edits — the bargain
`fusion_actions.planner_view()` already makes, and the answer to the
two-copies-of-one-number problem this file records for the prose table. The
gate reviewer gets it too: it is the stage that judges proportion and it
defaults to the same weights as the planner, so it was weighing a ratio it
could not read either. The `RATIO_MARGIN` on top is deliberately NOT restated
— importing `design_checks` here is a cycle, and quoting the number is a third
copy of a threshold.

Three things about the pinning. Every family's printed band is compared against
`Family.ratio_band()`, so a renderer that stops quoting the table turns the
suite red. The CALL SITES are asserted separately, because every one of those
comparisons passes with the block composed into nothing — the miss this file
records for the settled-row chip at `_settle`. And the claim PROPORTION now
makes about its own class bands ("4 of the 6") is RECOMPUTED from `FAMILIES`
and `RATIO_MARGIN` rather than believed.

All six mutations of this work fail `tests/test_knowledge_consistency.py`: the
old 115 put back, the worked numbers moved, the block dropped from either
bundle, the renderer no longer quoting `FAMILIES`, and the converse warning
deleted from `PROPORTION`.

**The cost is 4,600 characters on the planner and 1,900 on the gate**, both
sent once or twice a run rather than on the 67 KB builder sheet resent up to
`MAX_PHASE_BUILDER_STEPS` times.

**What this does NOT do.** It removes two causes of a REPLAN; it says nothing
about whether the plans that now pass are plans anyone wants. And the
measurement is of plans written here to the prompt's own instructions, not of
logged runs — `self_correction_logs/` is gitignored and absent from a fresh
checkout, so the usual replay could not be made. Replay both against a real
record when one exists.


## The gate's first rejection did not converge

For twelve verdicts the design gate approved everything, so **nothing
downstream of "rejected" had ever run.** `20260729_154924` is the first logged
run this gate rejected, and it shows what was waiting there: **three plans,
five agent calls, no Fusion work at all**, abandoned before the third review
returned. The three plans had *identical* parameters and steps; the only edits
between them were `design_intent` prose and, on the third, `"4 deg"` to
`"3.5 deg"` in a `stance` whose real taper was 7.1°.

At the measured 138–700 s a planner call this is the same failure as a runaway
build, one stage earlier and cheaper to miss: **an unconverging gate spends the
user's whole patience before Fusion is touched once.** Three causes, and they
are worth telling apart because two of them were self-inflicted. The first was
answered by `_plan_substance` (above), which stops paying for a replan that
moved nothing. The other two are below.

**The planner was the only agent in the system that never saw the arithmetic,
and it is the only one that can act on a finding about a plan.** The reviewer
gets `check_plan`'s output through `_plan_check_block`; the builder gets
`check_geometry`'s through `_geometry_check_block`. The planner got the
reviewer's *paraphrase* of it, via `feedback=issues` — and a paraphrase drops
the number. The D9 finding read *"at 4° the foot would be Ø71.0"*; what reached
the planner was *"Inconsistent taper in design intent and parameters"*, so it
changed 4° to 3.5° and was rejected again. Across the **19 logged plans that
reached the gate the harness computed 23 non-blocking findings and the planner
saw none of them** — 14 self-consistency notes, 7 handle-opening mismatches, 2
missing finishing passes, every one naming the number to change.
`stage_plan(..., findings=)` renders them with `audience="planner"`: a third
`_BLOCKING_ACTION` entry for the same reason the builder needed the second, and
a `_NOTE_ACTION` split beside it, because a reviewer *weighs* a note while a
planner can simply fix one — and "weigh this" is an invitation to shrug that
those 14 unfixed notes are the record of. The blocking findings do reach it
twice, once here intact and once inside `feedback`; that is the bargain
`_merge_measured`'s own docstring already makes, and losing the text that names
the number costs a round at 138–700 s.

**A measurement could add an issue and never withdraw one.** `_merge_measured`
runs one way only, so a measured finding the reviewer copied into its own issue
list **outlived the measurement that produced it**. Round 1 measured D2 (the
intent was the worked example verbatim — correctly caught). Round 2 the planner
rewrote the prose, D2 stopped firing, and the reviewer re-raised it anyway,
twice, failing a plan that no longer had the defect and carrying a false claim
into `ctx.design_notes` — a statement about the part the builder was about to
make. `_drop_settled` retracts it, by exact string equality against text the
harness itself generated, so it can only ever drop the harness's own words and
never a reviewer's own judgement that resembles one. A paraphrase still gets
through; the prompt half below is what addresses that.

**Withdrawing an issue forced the approval rule to run both ways, and the
observed shape is the one that needed it.** `passed` was
`verdict["pass"] and not issues` — the "approve-with-issues is rework" rule,
which reads the reviewer's flag. But the reviewer in `20260729_154924`
*rejected*, and a rejection resting entirely on a finding the arithmetic has
since cleared leaves a round with nothing standing and no way to say so:
`feedback=[]` renders as **nothing**, so the planner is sent back to redo a
plan the harness has just cleared with no reason given, and the gate can return
a failed verdict carrying no issues at all. So `passed` is now
`not issues and (verdict["pass"] or raised)` — a rejection whose every stated
reason has been withdrawn is not a rejection. **Narrow on purpose, and the
narrowness is what needed pinning**: it requires the reviewer to have `raised`
something that is now gone, so a bare `pass: false` with no issues — a
different defect, and one no logged run has shown — still replans exactly as
before. `passed = not issues` alone also fixes the observed case and quietly
turns that one into an approval; it passed every check here until the
bare-rejection case was written, which is this file's own false-positive
failure caught by mutation rather than by reasoning. A live blocking finding
can never be withdrawn, since `settled` excludes everything in `measured`.

**And `_gate_history_block` caused that, by asking the reviewer a question it
had no evidence to answer.** Because `_merge_measured` prepends the measured
findings, they came back the next round *attributed to the reviewer*, under
"you rejected it for exactly these reasons … check it was fixed". The reviewer
cannot check that one: `designPlannerAgent.EXAMPLE_PLAN` is not in its prompt,
so "is this intent the example verbatim" is not decidable from anything it can
see. Asked anyway, it guessed conservatively. The block now keeps the two lists
apart — the reviewer re-judges only its **own** objections, and each past
measured finding is reported with the verdict the arithmetic reached *this*
round (`STILL FIRING` / `RESOLVED`), because that verdict is a fact and the
reviewer's opinion of it is not evidence either way.

**The trap, and it caught three of these on the way in.** Every unit check
written against `_drop_settled` and `_gate_history_block` **passes with the
call sites deleted from `stage_design_gate`** — the same miss this file records
for the settled-row chip at `_settle` and `format_history` at `run_builder`.
Dropping the `_drop_settled` call, emptying `settled`, and never recording
`previous_measured` were all missed by the function-level half and all caught
only once `tests/test_design_gate.py` drove the **real** gate through the shape
of the run: round 1 the transcription fires and the reviewer copies it into its
issues verbatim, round 2 the planner has genuinely fixed it and the reviewer
re-raises it anyway. All 15 mutations of these mechanisms fail that module.
**Script that second round as a rejection, not an approval** — `pass: true`
plus a stale issue is the easy half, and it is satisfied by code that still
reads the flag; `pass: false` is what the run actually did and what exposes the
`passed` rule above.


## Stance was measured as an AREA, so the system asked for a foot ring and then reported it as a defect

Reported as the mug coming out with a raised outer rim on its underside — *"I
like it when it does this, but the system mistook it for a small bottom surface
area."* Both halves are exactly right, and the second is a mistake this file's
own knowledge set up.

**`design_knowledge` asks for that feature by name, three times over.** The
Coffee mug row wants a *"recessed base ~1.5 deep"*; the Bowl row wants a *"foot
ring Ø0.5 × body"*; and `SIGNATURE_MOVES` — the section added so every design
has to commit to one considered detail — uses *"a 2 mm deep recessed foot ring
at Ø56, so the mug sits on a rim rather than a full face and never rocks on a
wet counter"* as its **worked example of a good signature**. So the planner was
instructed to design a foot ring, the builder built one, and the only number
anyone had for stance then read it as broken.

**The cause is that `base_footprint_mm2` is an AREA, and stance is not an
area.** The add-in sums the planar faces at the body's lowest Z, which for a
recessed base is correctly just the rim. On a Ø85 mug:

| base | contact area | reads as |
|---|---|---|
| flat disc | 5675 mm² | fine |
| **4 mm foot ring** | **1018 mm²** | **18% — "small bottom surface area"** |
| cone on its apex | 0 mm² | broken |

The ring is 18% of the flat disc and is the **better** base — a rim cannot rock
the way a nominally flat face can, which is the reason the knowledge asks for
it. Judged on area alone it sits between the two and reads as the bad one.

**What separates a rim from a spike is how far apart the contact points are**,
and nothing measured that. A cone's apex spans ~0; a foot ring spans the full
width of the part. `_base_span_mm` is that span — the widest horizontal extent
of the faces the part actually rests on — exported beside the area, printed by
`format_state_for_prompt`, and named in words when it sees one: *"the part's
FULL width, so it stands on a rim or on feet rather than on a full face. A
small contact area at full span is a deliberate foot ring, NOT an unstable
base."*

Six things are load-bearing, and all five mutations of them fail the suite:

- **Nothing new blocks, and that is the finding rather than a gap.**
  `_stance_findings` blocks at a **near-zero** footprint, so it never fired on
  this mug — the misreading was a reviewer reading the state text, which is
  where the fix went. The tempting tightening is a ratio, footprint against the
  part's own cross-section, and it is exactly wrong: any ratio that catches a
  spike also catches 18% of a flat base, i.e. every good mug this system
  builds. That argument is now in `_stance_findings`' own docstring so the next
  person does not "improve" it back.
- **The pair is the discriminator, never either number alone.** A flat disc and
  a foot ring span the *same* full width, so span alone relabels every
  flat-bottomed part as a rim; a narrow hollow stem is small on area for its
  own span, so area alone excuses a genuinely tip-prone part. Both mutations
  were run and both are caught.
- **The area comparison is against `π/4·span²`**, which under-states a square
  base and so errs toward NOT calling a solid face a rim. The 0.6 threshold
  sits in a wide gap: a real solid base lands at 1.0 or above, and a rim wide
  enough to reach 0.6 would be ~11% of the part's diameter — most of the base
  rather than a rim.
- **`base_span_mm` is a SIBLING of `_base_footprint_mm2`, not a refactor of
  it.** That function's numbers are verified against live Fusion (a cylinder at
  2827.43, a cone at 0.0) and rewriting it to share a face-picking helper would
  put verified code back in question to save eight lines. The two must agree on
  which faces count, which `test_addin_helpers` pins in both directions.
- **`None` never means 0**, the rule `_base_footprint_mm2` already follows: a
  planarity check that silently fails inside some Fusion build must not read as
  a part with no base.
- **It is deliberately absent from `_REQUIRED_FIELDS`.** Every field there
  turns a check *inert* by its absence; this one only sharpens a check that
  still runs, so listing it would raise a D0 on every part built through an
  add-in nobody has reinstalled yet — a warning about nothing.

Four prompts read the old number and all four now read both: the D6 rubric in
`design_knowledge` (which had said *"check base_footprint_mm2, not the
render"*), `analysisAgent`'s field table, and the field tables plus the
pre-`done` self-check in both builder cheatsheets — the builder's mattering
most, since its instruction was to confirm a real base and the obvious way to
satisfy that is to fill the recess back in.

**The trap, and it was live.** The narrow-pedestal case — the real D6 the span
has to keep catching — was first written as a narrow *disc*. A disc is solid
for its own span, so it fails the area test on its own and the case passed
**with the span comparison deleted outright**. It is a narrow *ring* now (a
hollow stem, Ø20 wall 2), small on both, so only the span keeps it from being
excused as a foot. Same vacuity this file keeps recording, caught by mutating
rather than by reasoning.

**Not executed against live Fusion, and that matters here less than usual but
still matters.** `_base_span_mm` reads `face.boundingBox.minPoint.x/.y` — the
same object `_base_footprint_mm2` already reads `.z` off, on faces the same
`_is_planar` already selects, so the API surface is the verified one and only
this function is new. Run `python fusion_selftest.py` with Fusion open before
citing a real number from it.


## Every measured check sized a SPACE, so a plan could build the part out of wire

Reported as *"the last run was good, but the handle is really skinny"*, and
correctly as the broader problem rather than the handle. `20260825_180936` is
the second run in the project's history to reach `finished` — 38 calls, 32
minutes, one body, PETG, every check in `design_checks.py` clean — and its
handle is a **Ø3 mm rod carrying a 400 ml mug**.

**Nothing could have caught it, and the reason is one sentence: every measured
rule in this system sizes a VOID.** `HUMAN_FACTORS` sizes the opening,
`FUNCTIONAL_FIT` the cavity, `PROCESS_RULES` the wall, `PROPORTION` the
envelope, `_cavity_findings` the interior, `_stance_findings` the footprint.
All of them measure space, or the skin around it. **The material between them
had no floor at all.** A wire handle has the right envelope, the right genus,
the right footprint, the right capacity and the right body count, and it joins
to the body exactly as a good one does — so D3, D4, D5, D6 and D9 all pass it,
correctly, because none of them is about the solid.

### The planner had it right and the gate talked it out of it

This is the half worth remembering, because the defect was not invented by the
planner — it was **prescribed by the review stage**, twice removed from
anything true:

| plan | `handle_section` | verdict |
|---|---|---|
| 02 | **9.0** (wall x 3, the rule) | rejected — for an unrelated envelope error |
| 04 | 9.0 | **rejected: "Handle section Ø9 exceeds wall thickness 3"** |
| 06 | **3.0** | approved, built, shipped |

The gate's issue reads, verbatim: *"sweeping the handle with ends sunk halfway
into the wall intrudes into the cavity, breaking the vessel. Reduce handle
diameter to <= wall thickness (**e.g., Ø3 mm**)"* — and plan 06 took the
parenthetical literally, describing its new parameter as *"set <= wall
thickness to avoid cavity intrusion"*.

**The premise was already false.** `fusion_actions.sweep_handle` solves the
embed against the end cap's tilt and bounds it at `wall/2`, so a thick member
cannot reach the cavity however thick it is — that is the whole subject of
**The handle went INTO the mug** above, which fixed exactly this by making the
embed independent of the section. The reviewer re-derived the problem the
action had already solved and pulled the one lever that does not fix it.

**It re-derived it because it had nothing to read.** `DESIGN_REVIEW_RUBRIC`
excludes `ATTACHMENT` — deliberately, since prompt size is a measured
constraint here — so the stage that judges whether an attachment works had
none of the attachment knowledge, while the planner had all of it. A reviewer
reasoning from scratch about geometry the harness has already settled is a
reviewer that writes defects into its own issue list, and this file already
records that the gate's model half is the participant with no measurement
behind it.

### The check

`_member_findings` is `design_checks.py`'s first check on the solid. Two
independent floors and the **larger wins**, the shape `FLOOR_WALL_MULTIPLE`
and `FLOOR_HEIGHT_FRACTION` already use:

- **Absolute** — `MEMBER_MIN_MM` (3.0). `PROCESS_RULES` states the whole ladder
  for FDM in its own words: *"Min wall 0.8, comfortable 1.6–2.4, structural
  >= 3"*. A member IS the structural case, so it gets the structural number
  rather than `MIN_WALL`.
- **Relative** — `MEMBER_WALL_MULTIPLE` (1.5) x the wall. `DESIGN_DERIVATION`
  says to derive a member at wall x 3, and **the record agrees with the rule
  far more tightly than a threshold needs: all 26 swept members in the logged
  history sit between 2.75 and 3.14 x their own wall**, and the defect sits at
  exactly **1.0**. 1.5 is in a wide empty gap — 1.8x below the tightest good
  plan on record, 1.5x above the defect — and is deliberately HALF what the
  knowledge teaches, because this reports a part that breaks rather than one
  that is merely under-designed.

**Measured before shipping: 58 logged plans replayed, 1 finding**, and it is
the plan the user complained about. That is the standard this file sets for a
blocking check — the defect caught and every correct plan silent.

Six things are load-bearing, and all 12 mutations of them fail
`tests/test_design_checks.py`:

- **It reads the PARAMETER TABLE, not the steps, and that is not a
  preference.** `_handle_geometry` already parses a swept member out of the
  prose — and on the very plan that motivated this it returns **None**, because
  plan 06 states its arc as `(handle_x_low,0,handle_z_low)` and `_POINT` needs
  numerals. So every existing handle check went silent on the defect, and a
  check built on the same parser would have too. The parameter table is
  structured data the plan always emits.
- **A section stated as a RADIUS is doubled first.** The record carries
  `section_radius = 6.0` on a 4 mm wall: read as a diameter that is 1.5 x wall
  and reportable, read correctly it is a Ø12 rod at 3 x wall and perfectly
  sound. Worth knowing that **the record cannot prove this one** — 6.0 lands
  EXACTLY on the 6.0 floor and passes either way — so the test uses a case that
  distinguishes (a Ø10 rod stated as `radius 5`), which is the vacuity this
  file keeps recording caught before it shipped rather than after.
- **The stiffener exception runs the opposite way.** A rib, fin, gusset or web
  is deliberately THINNER than the wall it braces — 40–60% of it on a moulded
  part, `PROCESS_RULES`' own number — because a rib as thick as its wall sinks
  the surface. A stiffener holds a shape; a member holds a load. **This
  exclusion was VACUOUS on the first pass** and the mutation caught it: those
  names carry no member noun, so they were silent anyway. It only bites on
  `rib_section`, since `section` alone is enough to name a member — that case
  is now the test.
- **Tokens, never substrings.** `post` is inside `position` and `rod` inside
  `product`, and these are names written by a model rather than a fixed
  vocabulary. `grip` is **absent from the noun list entirely**, for the reason
  **A grip is not a loop** records at length — the bare word names a place the
  hand goes at least as often as a piece of solid, and a grip band's
  `grip_thickness` is a surface feature. Every other noun names a member or
  nothing.
- **`span`, `depth` and `width` are not cross-section words.** On the
  motivating plan `handle_span` (61) and `handle_depth` (35) are the two
  dimensions of the OPENING, which `HUMAN_FACTORS` sizes by a completely
  different rule and `_parameter_findings` already checks. Reading either as a
  section is the conflation this file already records as *"why a correct handle
  gets reported as too small"*, arriving from the other side.
- **The finding names the EMBED as the lever, and that sentence is the reason
  the check exists rather than being a nicety.** A finding saying only "this is
  too thin" sends the planner straight back into the trade that produced the
  defect — the gate objects to intrusion, the planner thins the member, the
  arithmetic blocks it, and the round is spent. It says outright that the
  overlap is 0.4–0.6 of the wall whatever the piece measures and that the sweep
  action already bounds it, so thinning buys nothing and costs the part.

### The knowledge half, and where it goes

`design_knowledge.MEMBER_STRENGTH` states the general rule for a handle, a
leg, an arm, a hook, a stem, a spoke, a prong, a bracket arm — a member's
section from the wall it grows out of, the process's structural floor, and
Ø8–14 where fingers wrap it, since thinner cuts into the hand under load
however strong the material is. It carries the stiffener exception so the rule
cannot overreach, and the lever paragraph so a reviewer cannot re-derive the
mistake.

**It is composed into the REVIEWER's rubric as well as the planner's
knowledge**, which is the narrow exception to that bundle's own rule that a
reviewer gets only what it acts on. This reviewer demonstrably acted on it —
it raised the attachment as a blocking issue and got the lever backwards — so
1.8 KB is the price of the stage not writing the defect itself. Adding all of
`ATTACHMENT` (2.5 KB of taper arithmetic a reviewer does not perform) was the
alternative and is not the same trade.

### What this does NOT do

It reads sections the plan NAMES. A member the plan never states a section for
is invisible to it, and **the built side cannot help** — the whole finding
above is that a wire handle measures correctly on every geometric check there
is. Slenderness (a member's section against its own free LENGTH, which is the
more general statement) is deliberately not implemented: the parser that would
supply the span is the one that goes silent on the motivating plan, and a
ratio nobody has measured would be a threshold set on a hypothesis — the
objection this file already records against `STALL_NO_PROGRESS_SCRIPTS`.
Write it when a run states a member's path in numbers and comes out too
slender anyway.


## A grip is not a loop, and half of every D3 this system ever measured was a false alarm

Reported as *"I asked for a tape holder and it wasn't even functional."* The
run is `20260821_121808`, "Design a tape dispenser with a modern, sleek, and
sculptural aesthetic" — 25 calls, 512,904 tokens, 1483 s, dead on a dropped
connection at step 17 with the geometry stalled. Two separate faults, and the
second is much bigger than the run that exposed it.

**The plan built a mechanism that cannot work.** Its own parameters say
`body_length 25 = "roll width + 6 mm margin"` and `body_width 66 = "roll outer
diameter + 10 mm margin"` — so a Ø56 roll, 19 wide — and then step 3 cuts the
Ø25.6 spindle bore **through the full height** of a 40 mm block. The bore is
sized from the roll's CORE and is drilled across the roll's DIAMETER, so the
Ø56 disc that hangs off it has to lie in a 25 × 66 slot. It does not fit and
there is no cavity for it anyway: the part is a solid block with a hole in it.
Every measured check passed the pieces that were built.

**Nothing upstream could have caught it, because the object was outside the
knowledge entirely.** `FAMILIES` held ten entries, all vessels and stands, so
`resolve_family("tape dispenser")` returned `None` — and that dict's own
comment states the consequence: *"A family that fails to resolve costs nothing
(its checks are skipped)."* `FUNCTIONAL_FIT` derives a vessel's cavity in four
lines and gives one sentence to everything else (*"a phone slot takes the phone
plus its case, a hook takes what hangs on it, a boss takes its screw"*), with
no derivation and **nothing anywhere about an article that TURNS**. The planner
had no rails and invented a plausible-sounding, geometrically incoherent
mechanism, exactly as `PROPORTION_LIBRARY` exists to stop it doing for
dimensions.

**The first fix was a `Tape dispenser` row in the family table, and it was the
wrong fix.** It works, for tape dispensers, and the next unlisted object fails
in exactly the same way — the purpose of this system is not to make tape
dispensers, it is to make what the user asked for. A table of families is a
CACHE of objects somebody has already thought about, and treating a cache miss
as "no rules apply" is the actual defect. That row was removed again; what
follows replaced it.

**A cache miss now triggers research, which is the mechanism that was already
here and was never reachable from a brief like this one.** `web_facts.py`
exists precisely because "no rule in `design_knowledge` can say how tall *that*
vase is" — and its trigger fired only on a link or a proper noun, so *"design a
tape dispenser"* had neither and went straight to the planner. `KNOWN_OBJECTS`
in `design_knowledge.py` is the vocabulary the knowledge can describe, and
`research._unfamiliar` reads a brief for an object it does not cover. Being
absent from that tuple is now the SIGNAL rather than a silent hole, so the
answer to a new object is one research stage instead of a plan built on
invented numbers. Adding a word there is a decision to STOP researching it and
is worth making only once this file really does describe the thing.

Measured over every brief in the logged record: **3 of 34 fire** — the tape
dispenser, a basketball (the run that built one at 749 mm) and a four-door
sedan — and the other **31 stay silent**, including every mug, bottle, cup,
cube and parametric edit. Four ways it stays quiet, and three of them were
wrong on the first attempt and fixed by running the real corpus: a brief naming
no object, a head noun that is a geometric primitive or a pronoun
(`_NOT_AN_OBJECT` — there is no standard cube to look up, and *"make it 20 mm
taller"* is an edit), and `describes()` being asked of the WHOLE brief rather
than the extracted phrase (a comma in *"a nice, usable water bottle"* ends the
phrase at the adjective, and the trigger went looking for "nice"). `describes()`
matches whole words, except that a keyword of six characters or more also
matches inside a compound — the record carries *"make a waterbottle"* twice —
while the short ones stay word-boundary-only, because `cup` inside `cupboard`
would silence a genuinely unknown object.

`FUNCTIONAL_FIT` keeps the half that is general design reasoning rather than a
lookup: **AN OBJECT BUILT AROUND AN ARTICLE IS SIZED BY THE ARTICLE**, name the
article's dimensions as parameters first, and for anything that rotates state
the axis, take the **bore from the core and the space from the outside**, and
leave the swept cylinder empty. What it deliberately does NOT carry is a table
of article sizes — that is the same cache with the same miss, one level down.
It says instead that the article's size is a real fact about the world, that
the harness researches an object it has no entry for, and that a researched
figure outranks the table, which outranks a derivation, which outranks a guess.
`researchAgent`'s prompt gained the matching half: **THE TWO JOBS**, because a
named product and an object CLASS want opposite searches — one wants that
product's own specification and the other wants what such a thing normally
measures, and answering the second the way you answer the first imports one
manufacturer's part number into a generic design. For a class brief it is told
the single most valuable thing to return is the size of the ARTICLE the object
is built around, since that is what the whole part gets sized from and it is
usually a published standard.

**What is still not fixed**, and worth stating plainly: nothing checks
arithmetically that the article fits. The knowledge asks for the article's
dimensions as parameters and the researcher is pointed at them, but until a run
actually emits them there is nothing structured to check — this run's roll
diameter existed only inside a parameter's `description` string and its bore
axis only in the prose of a step. Write that check once a run emits the
numbers; the same condition `_undetermined_arc_findings` waits on.

### The second fault is the one worth remembering

`_loop_findings` fired on this run and reported, **blocking**, that
`DispenserBlock` had no hole through it *"and this plan describes a handle …
which is the difference between a mug and a mug-shaped object"*. The plan
describes no handle. It describes a **3 mm concave thumb recess**, and
`_LOOP_FEATURE` matched the word `grip` in *"providing a comfortable grip"*.

The vocabulary was copied from `geometryAgent`'s own sentence — *"A handle/grip
is a loop you can get fingers through, not a flat plate"* — which means a grip
OF THE LOOP KIND. The bare word means a place the hand goes: a recess, a knurl,
a waist, a band. None of those has a hole in it and all of them are correct.

**Replayed over the whole logged record, the word was wrong every single time
it spoke:**

| trigger | plans matched | described a loop | blocking D3 findings on built geometry |
|---|---|---|---|
| `handle` | 26 | **26** | 21 |
| `grip` | 11 | **0** | **22** |

Eleven plans — a basketball's moulded grip texture, four water-bottle grip
zones, this thumb recess — and **22 of the 43 blocking D3 findings in the
entire record, more than half**, each telling a builder and a reviewer that a
part had no hole through it when none was ever meant to be there. On the two
bottles it is worse than noise: it sends the builder hunting for a handle the
brief never asked for. This is the failure this file says matters most,
arriving at the blocking tier and hiding inside the one D3 check that is
supposed to have *no judgement in it*.

The fix is that a grip word only counts with a loop noun attached
(`grip hole`, `grip loop`, `grip opening`, `finger loop`). Re-measured after
the change: **43 blocking findings become 21, every false positive gone and
every true positive kept** — the standard this file sets for any check, proved
by replay rather than by reasoning.

Three things are load-bearing. **The trade is deliberately toward the false
negative**: a jug whose only word for its loop is "grip" is now missed, and for
a BLOCKING finding that is the right way round — the same bargain
`_properties_called` makes by leaving `count` and `index` out rather than
rejecting a valid script. **The finding no longer assumes a mug**: it names the
feature the plan actually used and says "both ends of the loop", because
"check that the handle arc's two ends" also assumes a SWEPT handle, and neither
reads as anything but a copy-paste to whoever is holding a tape dispenser.
And **the false-positive cases in `test_design_checks` are the three real runs
in their own words**, not invented text.

All three mutations of it fail the suite: re-admitting bare `grip`, dropping
the loop-qualified forms, and restoring the mug wording.

**Eleven mutations of the research trigger fail it too**, and the eleventh is
the one worth recording, because every check written against
`targets().unfamiliar` **passed with the field left out of `Targets.__bool__`**
— at which point `should_research` returns `None`, the stage never runs, and
nothing anywhere says so. It is the same miss this file records for the
settled-row chip at `_settle` and `format_history` at `run_builder`, and the
only assertion that catches it drives `should_research` itself. Assert the
entry point, not the dataclass.

## Redesign loops did not end, and a part could pass without working

Reported against a part that should have been simple: it kept redesigning, so it
took forever, and it finished with the object open at both ends and nothing
holding what it was for. Two separate faults, and neither is about the object.

**No run log was available for it** (`self_correction_logs/` is gitignored and
absent from this checkout), so what follows is read off the loops' structure and
the one logged run that shows the same shape, `20261002_145745` — six reviews,
six rejections, eleven different objections, none repeated. It has NOT been
re-run live; every mechanism below is driven through its real call site in
`tests/test_convergence.py` and `tests/test_function_logic.py`.

### Why it would not stop

Every loop that sends a design back is driven by a reviewer's objections, and
nothing compared one round's objections with the last. Their budgets also
multiplied rather than added: a builder bounce re-ran the WHOLE gate, up to three
reviews and three plans, so a simple part could reach nine plans. Four
mechanisms, each with a reason:

- **The first review is the review.** In rounds after the first, the gate acts
  only on a MEASURED finding or an objection the reviewer already made
  (`convergence.same_objection`). A new unmeasured opinion about a plan it has
  read in full is reported ("N new suggestion(s) ... were not acted on") and not
  acted on. The inspector gets the same rule after a rebuild (`stage_analysis`'s
  `earlier`), and both prompts SAY so, since a prompt claiming something the
  harness does not do is the false-claim class `test_contracts` guards.
- **An issue that survives two rebuilds goes to the user**, not to a third
  builder that will be told the same thing (`convergence.recurring`).
- **One replan budget for the run** (`MAX_RUN_REPLANS` 4, `ctx.replans`,
  counted when the planner call is MADE). The gate's cap, the fold of its last
  review and the bounce all draw on it.
- **A bounce re-gates with arithmetic only** (`_light_gate`): no reviewer, at
  most one replan. The reviewer's job — naming what no arithmetic reaches — was
  spent on the first gate, and asking it again about one changed step is how a
  design argued with itself.

Things that are load-bearing:

- **The match is generous and is containment, not overlap-over-union.** Calling
  a repeat "new" drops an objection the planner never fixed; calling a new one
  "a repeat" costs one more round, which is the status quo. A union-based test
  was tried beside containment and mutation showed it is never the one that
  decides (it implies containment for every size an objection can have), so it
  was deleted rather than kept as a branch no test can fail on.
- **A measured finding is never set aside**, including one whose wording changed
  between rounds (its numbers moved), which the matcher sees as "new". That
  mutation was MISSED until a case with changing measured text drove it, and the
  first version of that case was vacuous too: the text also appears elsewhere in
  the critique prompt, so the assertion is scoped to the issues section.
- **`_replans_left` is read at the gate's start**, so a run that already spent
  replans on a bounce gets a SHORTER gate, never a longer one.
- **The thresholds are not measured.** `CONTAINMENT` (0.6), the two-rebuild stop
  and `MAX_RUN_REPLANS` have no logged run behind them, because nothing ever
  recorded a repeated objection. They are set toward the direction that costs
  least when wrong, and `python ledger.py` is where to see whether runs now
  finish.

### Why it could pass without working

Every measured rule here sizes a FORM. None asks what the part is for, so a
plan could clear all of them and be an object that does not work: a holder open
at both ends is a correctly proportioned, walled and finished slot, and no
number the bridge exports tells a pocket that holds from a tunnel that does not
(genus cannot say WHERE a hole is — see the cut section above).

`design_intent.function` makes the plan argue it in directions, the one
vocabulary every part shares: an article can leave in six ways, ±X ±Y ±Z of the
part's own axes. `design_checks._function_findings` checks the declaration
against ITSELF and never infers what an object is, so nothing in it is written
for any one object:

- `mode` is `encloses` (the article sits inside), `supports` (rests on or hangs
  from the part) or `none`. A part built for something is never `none`.
- `encloses`: ONE `access` direction, every other direction named in
  `closed_by`, or `through` for an article longer than the part (a cable, a
  rod). A direction left open, or an access also listed closed, blocks.
- Only an access straight up (opposite `down`) is held by gravity. Any other
  opening, or a part with no fixed orientation, needs a `retainer`: a feature
  with a NUMBER, built by a step (both words and numbers absent from the plan
  blocks, `_signature_findings`' two-signal rule).
- `supports`: something must be under the article; a part with no fixed
  orientation needs a retainer.
- Closures no step mentions are an ADVISORY note: they are mostly the base
  solid's own walls, stated in whatever words a plan likes.

Blocking, on `_signature_findings`' footing: every finding is the plan
contradicting its own declaration or declining to make one. Missing `function`
blocks too, so a planner cannot dodge the check by omitting it. The false-
positive half is most of `tests/test_function_logic.py`: a vessel whose one wall
is all four sides, a hook open on every side, a cable clip open at both ends, a
ring the article slides through, a pocket entered sideways with a detent. All
must come back silent. 24 mutations of the mechanism fail that module.

`function` is in `_plan_substance` (a replan whose only change is the function
is not "unchanged"), the planner's protocol and `BEFORE YOU EMIT` carry it with
a walk-through step, `DESIGN_DEFECTS` D3 tells the reviewer to read it against
the BRIEF, and `analysisAgent` is told to check the built part against it.

**The limit, stated rather than hidden:** a planner that declares `mode: none`
for a part that holds something walks straight past it. The declaration is
checked for consistency and nothing else; whether `none` is honest is a
judgement the gate reviewer is told to make. And nothing checks the BUILT part
against the declaration beyond what the inspector can see.

**Cost:** a planner that omits or mis-declares the field costs one gate round
(a planner call and a review). The worked example carries it, so the common
failure is a leaking declaration rather than an absent one.

### Closing the directions was not enough: the article also has to FIT

A part can close five of six directions perfectly and still have a slot a
millimetre narrower than what it holds, or so wide the article rattles, or a
cavity larger than the part. The direction check never looked at a size.
`design_intent.function` therefore also takes `article_mm` (a rigid article's
three sizes) and `cavity_mm` (the space it sits in, X x Y x Z in the part's own
axes), and `_article_fit_findings` does the arithmetic on what was declared:

- **Fit (blocking).** The article's orientation is not declared, so the test is
  the exact one for an axis-aligned box in a box: some orientation puts one of
  its sizes along the opening and the other two inside the cavity's
  cross-section, each with `ARTICLE_MIN_CLEARANCE_MM` (0.2, ASSEMBLY_FIT's
  press fit) to spare. The depth along the opening is not demanded.
- **Cavity inside the envelope (blocking).** Cavity plus a `MIN_WALL` round it,
  one wall only along the opening.
- **The plan builds it (blocking).** None of the cavity's numbers in any step or
  parameter means nothing cuts the space the fit was checked at; some of them
  missing is advisory (a step may state it as an expression).
- **Rattle and balanced-in-the-mouth (advisory).** More than `ARTICLE_LOOSE_MM`
  and a quarter of the article over on a cross-section side; under a quarter of
  the article's length inside.

Three things are load-bearing. The article's size is read from `article_mm` or
from an "A x B x C" in `holds`; with neither the check is SILENT — a liquid or an
unsized article has nothing to fit, and that is the stated limit. An article
declared to run `through` the part is not judged. And the fit is judged only
once the direction findings are clear, so a plan that still leaks is told about
the leak first and not buried under its own symptoms.

Nothing in it is written for any one object. 15 mutations of it fail
`tests/test_function_logic.py`; two were MISSED first, both the case being too
coarse (a depth that fails with one wall AND with two; a leak-first test that
read a message the filter never selected).

Not run against a live model. A planner that omits `cavity_mm` for a sized
article costs one gate round.

### Teaching the method, not only rejecting the result

Every check above reports a plan that missed, after a planner call (138-700 s)
has been spent on it, and a plan rejected twice has cost most of an evening.
Two changes aim the same arithmetic at the plan BEFORE it is written and AS the
rejection arrives, and neither is about any one object:

- **`MECHANISM_METHODS`** (`agents/design_knowledge.py`, in the planner's
  knowledge and NOT the reviewers' rubric) states the order the decisions
  depend on each other for any part that holds, carries, guards or supports an
  article: article sizes, orientation, access, cavity from a fit ladder
  (press 0.2 / slip 0.4 / free 0.7), a menu of retainers with sizes, how the
  article gets out again, repeats and their pitch, and an envelope DERIVED from
  the cavity. It is written by need ("hold, keep in, get out, repeat"), and a
  test fails if it names an object. Its figures are pinned to the constants the
  checks use (`ARTICLE_MIN_CLEARANCE_MM`, `ARTICLE_LOOSE_MM`,
  `ARTICLE_MIN_INSERTION`, `ARTICLE_WORKING_INSERTION`), and every action it
  names is checked against the catalog.
- **`design_checks.cavity_hint`** writes a cavity that WOULD fit from the
  declared article (longest side along the opening, slip clearance on the other
  two, 40% of the length in) and is attached to every fit finding — the
  article does not fit, no `cavity_mm`, rattles, balanced in the mouth. The
  planner reads it on the replan, so the round that used to say "wrong" now says
  "wrong, and here is a right one".

12 mutations of these fail `tests/test_function_logic.py`. Not run against a
live model: whether a planner that reads the method plans better is a question
for a run, and the loop trail in `summary.txt` is where it would show.

**A box with a lid holds all of its article, and is told so.** The hint above
is a holder's answer. 20261011_214700 was a Pi 5 case (85 x 56 x 17.6) with a
6.6 mm cavity, and the gate told it: "A workable cavity: 18 x 56.4 mm across
... 34 mm deep — the article's longest side stood along the opening ... 40% of
its length inside". That stands the board on its edge in a box with a lid. The
depth rule beside it was the holder's too: 40% inside, advisory.

`mode: encloses` cannot tell the two apart, because a pen cup and a key-tag
holder enclose too, and hold only a share. A lid can: a plan with an
`[enclosure]` step closes one over its article. For such a plan:

* the hint lays the article flat, with a slip fit on every side and its full
  thickness for depth, and says that whatever it stands on adds to that;
* an orientation that puts all of it inside is preferred;
* when none does, one BLOCKING finding says so and gives the lying-flat sizes.

Holders are unchanged. Swept over 253 logged plans, the new finding fires on
one: an 85 x 56 x 2 cavity for an 85 x 56 x 1.6 board, which has no clearance.


## Plans in an order that cannot run are repaired, not reviewed

Measured on 2026-10-08 over the logs: 54 of the 75 runs that reached the
design gate rejected the first plan, 29 spent all three rounds without a pass,
and the gate was 30% of all model time (113 s a planner call, 90 s a review).
About 258 of the ~310 objections came from the reviewer and 51 from
`check_plan`, and a large share of both were not design decisions at all but a
step in the wrong place: a part filed and then filleted (about 25 reviewer
objections and 9 measured ones; 20261008_181909 wrote it in two plans
running), a fillet after `[hinge]` (which the reviewer asked for in one round
and against in the next — 20261002_071405 did both, and
`_finish_after_hinge_findings` is advisory, so nothing overruled it), the
access direction also listed under `closed_by` because the lid "closes" it,
and an unmarked parameters step.

`plan_repair.repair` runs in `stage_plan` on every plan the planner returns,
before anything sees it, and fixes those by moving or marking steps. Moving a
step changes nothing the step builds, only whether it can run; every step
reference in the steps, the intent and the parameter descriptions is
renumbered with it, and a step moved ahead of filing that names a PART is
given that part's one body. Each repair is a note to the user and a line in the
loop trail, and is logged with the plan.

Narrow on purpose: it stands aside for an unmarked step after filing, for
`[gear_train]`/`[assemble_gears]`/`[unfile_component]` plans, for geometry
between a hinge and its fillet, for a plan that already finishes before its
hinge, and for an access entry that names a wall rather than a lid. Replayed
over the 170 logged plans it changes 38 and clears 22 distinct blocking
findings. The one finding it adds in that replay is real: `_function_findings`
holds the article-fit check back until the directions agree, so clearing the
access contradiction surfaces a missing `cavity_mm` one round earlier — the
round 20261008_181909 spent on exactly that.

The gate still checks the repaired plan in full; nothing here removes a check.
`tests/test_plan_repair.py` drives every repair and every stand-aside, and
`stage_plan` through its real call site.

**One repair removes a step, and it is the one step that cannot run.**
`[enclosure]` builds the base and the lid on one rounded footprint, its four
vertical outside corners at `corner_r_mm` (default 3). Every one of the 21
logged `[enclosure]` plans then filleted "all outer vertical edges of the base
and lid" anyway. There is no edge left there to fillet. The kernel answers "There
are no suitable edges for chamfer or fillet", and 20261011_041913 spent nine
builder turns walking the radius down to 0.1 mm before giving up.
`_rounded_by_enclosure` drops such a step, and sets its radius as the box's
`corner_r_mm` when the box stated none (or stated 0). Citations of the removed
step are pointed at the box. A step that also names a top, bottom, inner edge,
rim, opening or any body the box did not make is left alone, and so is one
before the box. Replayed over the 216 logged plans, it repairs 17 of
those 21. The other four mix other edges into the same step and are left to
the gate.


## A holder has to let the article out again

`_article_fit_findings` asked whether the article goes IN — some orientation
fits the cavity's cross-section with clearance — and never whether it comes
OUT. Two parts that did not work passed it, and the review gate with it:

- `20261007_232546`, an SD card holder: a 2.5 mm pocket for a 2.1 mm card, so
  the card lay below the top face with nothing to take hold of.
- A 2026-10-10 baseline run, "a desk holder that keeps six AA batteries
  standing upright so each one can be pulled out with two fingers": the spec
  (`requirementsAgent`) wrote each pocket at battery length + 5 mm, the plan
  cut 52 mm holes for 50 mm cells, and three review rounds over eleven minutes
  argued about chamfers and wall thickness. The only grip feature was a 0.5 mm
  counterbore described as "for easy finger grip".

`MECHANISM_METHODS` line 6 ("LET IT OUT AGAIN") already said it in prose:
at least 6 mm proud, or a finger notch at least 12 mm wide and 4 deep. Nothing
measured it. `_release_findings` now does, as a blocking D3 that writes the
answer: when less than `RELEASE_MIN_PROUD_MM` of the article (along the access
axis, in the orientation the fit check found) stands proud of the mouth, the
BUILD — steps and parameters, never the function prose, since "pulled out with
two fingers" in `job` is the claim being checked — must name a finger feature
whose largest stated size reaches `RELEASE_NOTCH_DEPTH_MM` below the article's
top. The finding gives the depth that would work and the notch that would.

Silent for an article that is installed rather than handled (magnet, nut,
bearing, insert, press-fit), and for a mouth a lid or cover closes — a case's
board comes out by its edges once the lid is off. A step naming a notch with no
number is taken at its word. `requirementsAgent` is now told the same rule,
because it writes the pocket depth the planner is told is authoritative; the
numbers in both prompts are pinned to the constants by `test_function_logic`.

**And it has to go in the way the part holds it.** A later live SD-card run
(2026-10-10) cut a 31.6 x 23.6 x 2.1 mm cavity for a 32 x 24 x 2.1 mm card,
and `_article_fit_findings` PASSED it: it tried every orientation and found
the one where the cross-section fits — the card standing ON END in a pocket
2.1 deep, 6% of it inside — leaving only an advisory "balanced in the mouth".
The fit is now judged only in orientations that put at least
`ARTICLE_MIN_INSERTION` of the article inside (falling back to all when none
does), so a card that cannot lie in its pocket is blocked: "cannot go into the
cavity in any way that holds it", naming the cross-section it needs. A pen
standing 43% inside its cup still passes; an article that would only balance
in a slot is now blocked rather than advised about.

Only two logged plans declared `cavity_mm` before this (the field is new), both
lidded Pi cases, so the logs are not a false-positive sweep: the coverage is the
fixture matrix in `test_function_logic`. Its "correct" sideways key-tag fixture
turned out to slide a tag fully into a side pocket with nothing to push it out
by — it now has a thumb notch, and the notch-less version is a blocking case.
## The article had nowhere to live, so its size became the part's

A 2026-10-10 run: "a wall-mounted holder for a TV remote control, about 45 mm
wide, 20 mm thick and 170 mm long". The requirements spec has `part`,
`dimensions_mm`, `features`, `constraints` and `assumptions` — nowhere to put
the thing being held — so the remote's numbers went into `dimensions_mm` as the
HOLDER's size. The planner, told the spec is authoritative, then declared the
remote as `article_mm` 44 x 168 x 14 — smaller than the user's, a size nobody
stated — so it would fit, and cut a pocket at the remote's own width with no
clearance. Research for the real size had failed too (see `research.md`, the
same date). Every fit check passed, because the fit was checked against an
invented article.

`spec.article` now holds it: `{"what", "size_mm", "count", "source"}`, and
`requirementsAgent` is told THE ARTICLE IS NOT THE PART — a size the user gives
for the thing held is the article's, and `dimensions_mm` is the larger part.
`_article_spec_findings` holds the plan to it: an enclosing plan must state the
spec's article as `article_mm` (blocking), at the spec's size within
`ARTICLE_SPEC_TOLERANCE_MM` in any order (blocking — "not yours to change to
make it fit"), and a spec whose `dimensions_mm` equal the article's size is
pointed out to the planner (advisory: derive the envelope from the article).
Silent for every spec without the field, which is every spec on record, so the
replay over the logs is trivially silent; the coverage is the fixture set in
`test_function_logic`.
## One re-review, not two — the design phase was most of a run

A 2026-10-10 baseline on the kernel ("a desk holder that keeps six AA batteries
standing upright...") spent **693 of its 858 working seconds** in planning and
review — five planner calls at 76 s and three reviews at 105 s — against 92 s
for the entire build. That was not unusual: of 75 logged gates, 125 verdicts
were rejections and 37 passes, and most runs went the full three reviews.

The rounds after the first could not buy what they looked like they bought. A
NEW objection after round 1 is set aside by design (`convergence.fresh`), so a
later round only re-checks that round 1's points were done, while
`_fold_final_review` already writes the last review into the plan and re-runs
the arithmetic on it with no reviewer at all. `MAX_DESIGN_REVISIONS` is now 1:
one review, one replan, one re-review, the fold. That drops a reviewer call and
a planner call — about three minutes — from a typical run and keeps the
re-check of the first round's points. `test_design_gate`'s fold section is now
written in terms of the cap, so it holds at any value.

Of that baseline's six round-1/round-2 objections, two were the same one: its
`closed_by` listed the access as `"+Z": "none — the opening faces straight
up"`. `plan_repair._access_not_closed` already removed an access entry naming a
lid; it now also removes one whose text says nothing closes it, which is the
planner describing its own opening in the wrong list. An entry naming a wall
"with an opening" is still left for the gate.
## Positions measured from a corner, on a body built round the origin

`[enclosure]` and `[extrude_rectangle]` build centred on the origin unless
told otherwise; a device's drawing — and most people — measure from a corner.
A live 2026-10-10 Pi 5 case built its box at x -45..45 and put its bosses at
(10, 10) ... (84, 51), straight off the board's drawing: the boss at x = 84
stood outside the box, its join reported "2 separate pieces", and the build
stalled with nothing. Swept over the record, the same mismatch is in three
runs' plans (7 of 181 plans): the 2026-10-04 Pi case put mounting holes at
(85, 5) and (85, 55) on a body spanning -45..45, and a six-cell AA stand the
builder happened to translate.

`_frame_findings` (blocking, D9) fires when the first body step is one of those
two and says nothing about where it sits, at least two positions stated in
later steps lie off its centred footprint, and every position fits the
corner-origin one. It writes both fixes: centre the body on (L/2, W/2), or
subtract that from every position. A plan in one frame throughout is silent
either way, as is one with a negative position (not a corner frame), one stray
point, a body placed by centre or by corner, and a plan whose body is not a
centred-default action. The `[enclosure]` planner note now says it is centred
and how to place corner-measured positions. (The new position regex is
`_XY_POINT`: a first draft named it `_POINT`, silently replacing the 3-D one
the handle checks use, and eleven handle checks failed — the suite caught it.)
## A box and its lid composed by hand, when [enclosure] builds both

`[enclosure]` was added because 21 of 49 ledgered runs were boxes with lids and
the gate kept finding the same faults in them. Its planner note says to use it
for any case, box or enclosure with a lid. Since it landed, 7 of the 9 lidded
plans on record composed the box anyway, and a live 2026-10-10 Pi 5 case shows
what that costs: its screw bosses hung from the lid plane, touching nothing,
and would not join (the step was set aside), and its lid was built 89.6 x 60.6
for an 85.8 x 56.8 opening. The post-build review found both, after 38 minutes.

`_enclosure_findings` (blocking, D3) fires on a plan that names a lid, builds
a box/base/case round a cavity, and uses no `[enclosure]`; it names the closure
the plan was reaching for (`screws` if it mentions screws, M-sizes or bosses,
`lip`, else `plain` for a [hinge]) and the order of the steps that follow.
Silent for a plan already using the action, a part that is only a lid, a box
with no cavity, and a revolved vessel with a cap (the sweep's one non-box hit
was a water bottle). Swept over the record it fires on 22 runs' plans — every
hinged box and every Pi case, and nothing else.

**And once it is used, the lid is not drilled twice.** The next live Pi 5 case
used `[enclosure] closure=screws` — then drilled four more lid holes at its own
guess of the corners, (5, 5) to (85, 56), and counterbored them. They landed
off the bosses ("0 new hole(s)"), and the builder spent much of a 28-minute
build failing at them. `_enclosure_redrill_findings` (blocking) catches a
`[hole]`/`[counterbore]`, or a counterbore cut as `[face_pocket]`, on the lid
after a screwed `[enclosure]`, and names where the enclosure's holes already
are — computed with `fusion_actions.enclosure_layout` from the step's own
name=value slots, e.g. (3.94, 3.94) ... (86.06, 57.06). It fires on 2 of the 4
runs whose plans use the action, both genuine.

**Nor screwed shut by hand on a plain one.** The Pi 5 case that finally ran to
completion used `[enclosure]` with closure `plain`, then hung four rods from
the rim as bosses and drilled the lid above them: bosses with no pilot hole
for a screw to bite, and a lid held by nothing. `_enclosure_hand_screws_findings`
(blocking) catches an `[enclosure]` whose step does not ask for screws when the
plan or brief is about screws and a later step builds a boss, standoff or pilot
or drills the lid, and sends the plan to closure `screws`. It fires on the two
Pi runs that did this.

**And its corners are already rounded.** A live Pi 5 case built entirely
with `[enclosure]` was failed D1 twice — "no fillet or chamfer feature
anywhere, sharp on every edge" — because the action draws its outline with
rounded vertical corners (R3 by default) and no fillet FEATURE appears; a
second fillet on those corners cannot form, so the rebuild could not satisfy
it. `_rounded_by_construction` silences that D1 only with evidence from both
sides: the plan builds with `[enclosure]` without zeroing `corner_r_mm`, AND a
built body reports smooth (tangent) edges. A hand-built box with no fillet is
still D1.
## A reviewer whose answer cannot be read has no opinion; it does not end the run

A live 2026-10-10 Pi 5 case reached its second design review — after the lead's
lookup, research, requirements and two plans, with the arithmetic already run —
and `designReviewAgent` answered with no tool, then (on the repair pass) a
verdict with no `pass`. `get_agent_decision` raised, and the PipelineError
took the whole run down at the design check. The post-build `analysisAgent`
had the same exposure, after a whole build.

Both call sites now catch it (`_unread_review`): the review counts as no
objections, the user is told it was not read, and the measured checks decide
exactly as they do beside a real verdict — the gate's `_merge_measured`, the
inspector's `check_geometry` — so a plan or a part the arithmetic blocks is
still blocked. A cancel is not a PipelineError and still stops the run.
`test_design_gate` drives both: a clean plan passes, a plan the arithmetic
blocks is still replanned, and the inspector returns a verdict rather than
raising.
## A part the user named, that no step builds

A live 2026-10-10 Pi 5 case brief said "a screw on lid on the top for m3
screws". The approved plan built an open box: no lid, and no step that so much
as said the word. Every check passed it — they measure what a plan builds
against the knowledge — and `_dropped_requirement_findings` reads only the
spec's `features`, while the lid lived in its `constraints`.

`_named_part_findings` (blocking, D9) compares the plan with the BRIEF for a
short list of separate parts (`NAMED_PARTS`: lid, hinge, handle, drawer, door):
when the user's words name one, without negating it ("no lid", "lidless"), and
the plan uses none of the words a plan building one would use, the plan is
blocked, quoting the brief. Swept over 87 logged runs (brief against final
plan) it fires once — that lidless Pi case.

**And the openings the brief asks for.** A later live run ("it needs all the
plugs accessible") was approved with `[enclosure]` closure screws — bosses,
pilots, lid holes, all right — and not one opening. When the brief wants
ports, plugs, connectors or sockets reachable, the plan must have a step that
CUTS and says what it lets through (`_CUTTING` and `_EXPOSING` in the same
step): "cut a pocket ... to expose the HDMI/USB/Ethernet connectors", "cut the
port cutouts", "cut port slots" all count; a lid-recess pocket or a screw hole
does not. A first version matched words across the whole plan and was fooled
by "hollowed OPEN at the top" (the shared-prefix matcher read it as
"opening"), and then missed plans that said "pocket ... to expose"; judged
step by step, over 91 logged runs it fires on that run alone.
## A case for a device, sized for its bare circuit board

FUNCTIONAL_FIT says in capitals that a case is sized by the device and that a
device is not its circuit board, and nothing measured it. A live 2026-10-10 Pi
5 run whose brief said "it needs all the plugs accessible" recorded the board
as 85 x 56 x 1.6 ("typical PCB thickness", assumed) and planned a case 6 mm
tall over a 2 mm cavity; the board with its USB and Ethernet stack stands about
17.

`_device_height_findings` (blocking, D3) fires when the part encloses an
article that is a board (`_BOARD`), the brief, the article or the spec talk
about its connectors (`_CONNECTORS`), and the article's smallest size is under
`DEVICE_MIN_HEIGHT_MM` (4.5: a 1.6 board plus the lowest connector a user plugs
into). Silent for the device at its real height, a low board such as a 5 mm
one, an SD card, and a board with no connectors in sight. Over 198 logged plans
it fires on that run's plan alone.


## Two openings that overlap are one opening

A live Pi 5 case (20261011_024959) planned eight port slots along its -Y wall,
spaced by the connectors' centres and sized by their widths, so each ran into
the next: 15.5-28.5, 27.5-40.5, 39.5-52.5 and on. The first cut went through.
Every one after it found part of its space already gone, came back "removed
0" or "opened no passage", and the builder spent the rest of the run
rewinding, re-sending and asking `get_state` what it was looking at. Nothing
upstream had added the numbers up, though every one of them was in the plan.

`_overlapping_opening_findings` does that sum. It reads every
`[face_pocket]`/`[slot_cut]` step that says THROUGH, names its side face
(`-Y face`, `face=front`, `front face`; a corner written `(-X,-Y)` is not a
face), and states a width, a height and a three-coordinate centre, all resolved
through the plan's own parameters. Openings on one face whose spans along it
come within `OPENING_WEB_MM` of each other and whose heights overlap are
reported, BLOCKING, with the merged span to cut instead. Anything it cannot
resolve it leaves alone: a guessed width would be worse than none.

It runs whether or not the intent is well-formed, since it reads only steps
and parameters. Swept over 211 logged plans it fires on four, all real: the
two plans of that Pi 5 run and two of 20261010_162526, which put two 12.5 mm
slots 5 mm apart on one face. The first draft fired on two more, both the
corner-as-face mistake above; `tests/test_design_checks.py` holds both
false positives, the stacked-port case and the blind-recess case to silence.

## A lid the user asked to be screwed down, built held by something else

The Pi 5 brief this system has been run against most — "a screw on lid on the
top for m3 screws" — came out with a lid on a lip, or a plain lid with nothing
holding it, in eight of the nineteen logged `[enclosure]` plans, across four
runs, and the gate passed every one. The spec carried the request each time
("removable top lid secured by M3 screws"); in 20261011_033724 it also
recorded "screw holes not modeled as features per spec; assumed to be added
later", and the reviewer spent its one round on the depth of the lip.
`[enclosure]` has a `screws` closure that builds the corner bosses, their
pilot holes and the clearance holes through the lid. Nothing compared the
closure the plan chose with the one the user asked for.

`_asked_closure_findings` does that comparison. A sentence in the brief, or in the spec's part,
constraints or features, that pairs a lid (`lid`, `cover`, `closure`) with
screws or bolts is a request. An `[enclosure]` step whose closure is anything
other than `screws` is then BLOCKING, and so is a `screws` closure at a size
other than the one named (the slot defaults to M3). A threaded screw-top is a
different closure and is left alone. Neither "top" nor "cap" counts as a lid word, since
"on top of standoffs" and "cap screws" are not about the lid. Swept over the
logs it fires on exactly those eight plans and nothing else.

`requirementsAgent` is told that how the lid is held is a feature
(`{"type": "closure", "by": "screws", "screw": "M3"}`), not an assumption
left for a later stage.


## Connectors are standards, and the agents guessed them

A live Pi 5 run (20261011_033724), brief "it needs all the plugs accessible",
went to the build with seven port openings, every one cut through the LID.
Their sizes came from the spec's own guesses: 14 x 6 for an RJ45 jack whose
face is 16 x 13.5, and 12 x 3 for a USB-A plug whose metal shell alone is
12 x 4.5. The device was planned 10 mm tall, but its Ethernet jack alone stands
13.5. `FUNCTIONAL_FIT` already said that an edge connector needs an opening in
the wall it faces, and nothing checked it. The knowledge held no connector
size at all, so every number was a guess.

`design_knowledge.CONNECTORS` holds the standard ones as data: the smallest
opening the plug's shell passes (`min_mm`), the opening to cut for a moulded
plug body (`size_mm`), how far the connector stands above its board, and
whether it is reached from the board's EDGE or from the top (a pin header).
`CONNECTOR_OPENINGS` is the prose table rendered from it, given to
`requirementsAgent` and, through `DESIGN_KNOWLEDGE`, to the planner. Both are
told to name the connector in the step that cuts its opening.

`_connector_findings` reads the plan against that table, all BLOCKING:

- an opening that names an edge connector and is cut through the lid;
- an opening that names one connector and is smaller than its plug, with
  the size to cut. Read through the plan's parameters, either way round, and
  by diameter for the round ones. An opening named for two connectors is not
  held to either's size;
- a case whose brief or spec is about ports, with two or more openings cut
  through it and none of them in a side wall;
- a device (the `holds` text names a board or a device, and the connector
  is not itself the article) planned shorter than its tallest named
  connector plus `BOARD_THICKNESS_MM`.

Names are matched most specific first: a micro-HDMI is not judged as an HDMI,
and a USB-C is not judged as a USB-A. A bare "USB" names nothing, because
whether it is A, C or micro is the whole question.

Swept over 213 logged plans it fires on eight, all real: the two plans of
that run (all through the lid, 10 mm), and Pi 5 cases planned 6 mm
(20261010_162526) and 1.6 mm (20261010_221352) tall. Its first draft also fired
on two card holders, reading the card as a connector on a device, and the
card rows have since gone: a card slot is an article, which `_function_findings`
already sizes, and `test_function_logic` keeps card vocabulary out of the
planner's prompt on purpose. `tests/test_design_checks.py` holds a part
holding cables, and a dock for a plug, to silence. Breaking the name order or
the device rule fails the tests.

**The spec is corrected too, because the gate alone could not win.** With the
table in its prompt, the next live run (20261011_041913) got every opening
right: named, at the table's size, on the face it is reached from. It also
declared the device `85 x 56 x 2`, the bare board, beside a 16.5 x 14 RJ45
opening. The gate then held the plan to that article exactly
(`_article_spec_findings`) and to the connector's height (this check), and
no plan could satisfy both. The fold's replan failed one of them, so the
run built the plan the gate had rejected. `raise_device_height` runs in
`stage_requirements` beside `widen_frame` and raises the spec's article to
`device_height_floor` (the tallest named connector plus the board), with a
`Spec corrected:` note and an assumption saying why. The floor is certain,
because the jack stands on the board. Like `widen_frame`, it never overrules a
size the user gave.
It also drops a case height in `dimensions_mm` that is under the raised
device. 20261011_093121 got a 15.1 mm Pi in an 11 mm box and stopped to ask
which was meant, so the planner now derives the case height from the device.


## A wall opening cut into the screw boss behind it

20261011_041913 planned a 90 x 61 `[enclosure]` closed with M3 screws, and an
RJ45 opening 16.5 wide centred at x 35 on its -Y wall, so the opening ran to
x 43.25. `enclosure_layout` stands an M3 boss (Ø6.6) on the diagonal of each
inside corner, behind that wall from x 37.76 to 44.36. Every cut went 2 mm
through the wall and into the boss. The kernel's guard said "opened no
passage", the batch rolled back, and the builder spent four turns re-sending
it at different depths. The action's planner note already said "keep mounted
parts clear of the corners". Nothing checked it, though the numbers are
`enclosure_layout`'s own.

`_boss_clearance_findings` reads the `[enclosure]` step's slots through the
plan's parameters (`_enclosure_box`, which calls `enclosure_layout` itself,
so the check and the build cannot disagree about where a boss is). For each
through-opening on a side wall, it blocks a span that reaches past
`half - inset - boss/2 - BOSS_CLEARANCE_MM` from the box's centre, and gives
the span the wall can take and where to centre the opening, or how narrow it
has to be. Only `screws` closures have bosses. An opening off the face
altogether is a frame mistake, which `_frame_findings` reports, and this
check stays out of it.

Swept over the logged `[enclosure]` plans it fires nine times in five plans,
all real: the two plans of that run, two Pi cases of 20261011_024959 and one
of 20261010_162526. Making the reach ignore the bosses fails the tests.

**A minus sign typed as another character is written `-` first.** 23 of the
219 logged plans type a minus or a hyphen as U+2011 (the non-breaking hyphen)
or U+2212 (the minus sign). 20261011_051812 wrote "on the \u2011Y face ... centre
at (\u201120,0)". Every regex in `design_checks` reads that as a step with no face
and no centre, so each check that should have read it was skipped without a
word, the same vacuity `min_checks` guards against in the tests.
`_ascii_minus` runs first, over the steps, the parameters and the intent:
U+2010, U+2011, U+2012 and U+2212 always become `-`, and an en dash only where
it stands against a number or an axis letter. The em dash is prose and stays.
No-break, figure, thin and narrow no-break spaces become plain spaces too:
20261011_095845 wrote "center X = +44\u202fmm", and every size and centre read
stopped at the narrow no-break space.

## A case for a board, and nothing in it holds the board

A Pi 5 case run on the integration branch (20261011_051812) completed and passed every check, and the
part, probed in the kernel afterwards, was complete as far as the checks went:
four corner bosses with open pilots, four lid holes above them, seven
standard-size openings through the walls. Nothing in it held the Pi. The
board would lie loose on the floor and slide whenever a plug went in, and
the Ethernet opening ran down into the floor, because that is where a board
lying flat puts its jack. The sweep found the same in 35 of the 38 logged
plans for a case around a board. The one that mounted it (20261011_024959)
drilled M2.5 holes. Every plan had four bosses, for the lid's screws, so the
word "boss" is not evidence of anything.

`_device_mount_findings` blocks a plan that encloses a device (the `holds`
text names a board or a device) when no step except the `[enclosure]` itself
stands the board on anything: standoffs, posts, spacers, a ledge, rails,
mounting holes, board screws, or an M2/M2.5 screw. The finding says how:
standoffs at the board's own mounting holes (a fact to look up), a `[rod]`
along z about Ø6 and 3 to 5 mm tall, joined to the base, with a `[hole]`
pilot in each. It also says where the openings then go: floor + standoff +
board + half the connector's height. `FUNCTIONAL_FIT` now says the same
sentence to the planner. Counting the enclosure step's own bosses as a mount
fails the tests.

**An opening's position is named, never a bare pair.** 20261011_070636's spec
gave each opening as `positions_mm: [[0, -30]]`, and its builder paused to ask
the user which two axes the pair meant. The requirements prompt now places an
opening by `along_mm` (along its wall from the case's centre line) and `z_mm`
(above the floor). `CONNECTOR_OPENINGS` tells the planner the `face_pocket`
centre is three world coordinates, with the wall's own coordinate where the
wall is and the height at floor + standoff + board + half the connector.

**A position named by a negative parameter is read.** `_parameters` keeps only
positive numbers, because the checks that loop over it read each one as a size.
A box centred on the origin puts half of everything at a negative x or y, and
20261011_214700 named every such position (`standoff1_x = -37.5`,
`usb_a_y = -12`). Read through `_parameters`, those names resolved to nothing,
so the checks placing posts and openings by them skipped them: three of its
four posts went unseen. Coordinates now resolve through `_plan_params`, which
keeps every finite number. Sizes still go through `_parameters`.

Plans that copy `face_pocket`'s own slots write "length=12.5mm, width=7.0mm":
there `length` runs ALONG the face and `width` UP it, the action's own
`_axes`. Read as "width along, height up", 20261011_055920's USB-C and
micro-HDMI openings, which met with no wall between them, came out "7 wide,
no height" and were skipped. `_opening_sizes` reads either wording, and
`_plan_value` drops a trailing "mm".


## An opening named for one wall and centred on another

20261011_055920 put a Pi 5's USB-C, both micro-HDMI and the audio jack "on
back face (-Y)". `face_pocket` reads back as +Y, so the builder, which passes
the word, cut the wrong wall. The same plan put the Ethernet "on right face
(+X) ... center at (-15.0, 32.0, 14.0)". The right wall of that 93 x 64 box
stands at x 46.5, and y 32 is the back wall. `face_pocket` cuts the face it
is told at the point it is given, so it reported "no material under (46.50,
32.00, 14.00)" and the builder spent the rest of its steps there. Of the 42
logged steps that wrote both a face word and an axis, 13 contradicted
themselves.

`_face_position_findings` reads the walls of the plan's `[enclosure]` (through
`_enclosure_box`, with its centre, so a corner-frame box is read in its own
frame) and blocks two things on an opening step:
- a face word and an axis that disagree ("back face (-Y)"), saying what each
  word means here;
- a three-number centre whose coordinate across the named wall is more than
  the wall plus `FACE_PLANE_SLACK_MM` off it, naming the wall the point is on
  when it is on one.

A two-number centre says nothing across the wall and is left alone.
`face_pocket`'s planner note now gives each face word its axis: front (-Y),
back (+Y), left (-X), right (+X). Swept over the logs, it fires 41 times in
four runs, all real. Writing it surfaced a bug in `_enclosure_box`, fixed in
the same series: "closure=screws." ending its sentence was read as
"screws.", so the box was not read at all.


## One part judged against the size of the whole

20261011_070636 built a Pi 5 case to plan: a 90 x 61 x 22 `[enclosure]`, the
base 20 tall with the 2 mm lid standing on it. The inspector failed it,
saying "the base is 20.0 mm high instead of the required 22.0 mm, causing it
to lie on its side". The objection cites numbers, so `_rebuild_warranted`
bought a critique, the critic passed it on, and the builder rewound to before
the box and rebuilt it taller. The part had been right, and the "fix" would
have made it 24 mm. The inspector is shown every body's size and the planned
envelope, and compared one with the other; nothing told it what the WHOLE
measured.

`_assembled_size_block` gives the inspector and the critic, ahead of the
state, the bounding box of all the bodies together, set against
`envelope_mm` (footprint either way round, height on Z), with a plain
"it MATCHES" or "it does not match", each body's own size, and the rule that a
part of an assembly is smaller than the whole by design. It is measured from
the state the inspector already reads, so it adds no call, and it says
nothing for a one-body part. `test_actions` drives both real prompts, and
dropping it from either fails.

**An opening's position is named, never a bare pair.** 20261011_070636's spec
gave each opening as `positions_mm: [[0, -30]]`, and its builder paused to ask
the user which two axes the pair meant. The requirements prompt now places an
opening by `along_mm` (along its wall from the case's centre line) and `z_mm`
(above the floor). `CONNECTOR_OPENINGS` tells the planner the `face_pocket`
centre is three world coordinates, with the wall's own coordinate where the
wall is and the height at floor + standoff + board + half the connector.

Centres come two ways too. 20261011_095845 wrote every opening "center X =
+44 mm, Y = 19.15 mm, Z = 15.1 mm + (8/2) = 19.1 mm", and every check reading a
centre skipped it. `_centre_parts` reads a tuple or named X, Y, Z, taking the
last "= value" of each, since the planner shows its sum.

**An opening that hangs off the end of its wall is blocked too.** The check
first left an opening off the face altogether to `_frame_findings`, as a
corner-frame mistake. 20261011_095845 then centred a USB-C opening at y 34.9
on a wall that ends at 30.5, and a 50.8 mm GPIO slot from y -41.15. No frame
check caught either, the gate passed them, and the builder clamped the USB-C
to the corner and cut into the boss there. Whatever the cause, such an
opening cannot be built, so it is reported with the wall's extent, the box's
centre in case the position was measured from a corner, and the span the wall
can take.


## The last replan got one try, and a try that mostly worked was thrown away

Out of review rounds, `_fold_final_review` gives the planner one call to write
the standing findings into the plan, re-runs the arithmetic, and keeps the
reviewed plan if the replan fails any check it passed. That is right for a
replan that only made things worse. It is wrong for one that cleared three
measured findings and introduced a fourth, and it gave no second try to a
plan that was nearly there. Pi 5 cases on 2026-10-11 (20261011_080957,
20261011_103849) went to the builder with openings the gate had MEASURED
running into corner bosses and off the ends of their walls. Each spent all 60
builder steps on them.

The fold now keeps a replan that leaves FEWER blocking findings than the best
plan so far, or as many with none new (the old rule). While measured findings
still block and the last pass made progress, the planner gets another pass,
shown only what still blocks, up to `MAX_FOLD_ROUNDS` (3). These are planner calls only:
no reviewer call is added, and each round still draws on `MAX_RUN_REPLANS`. A
pass that goes backwards, comes back unreadable, or changes nothing stops it
on the best plan so far. `test_design_gate` drives a two-pass convergence and a
backwards pass, and cutting the rounds to one fails it.

A tuple may name its axes inside the brackets ("(x=-30, y=+outer_width/2,
z=10)", 20261011_123828, whose two USB-A openings overlapped unseen), and the
names are dropped.

A tuple may name its axes inside the brackets ("(x=-30, y=+outer_width/2,
z=10)", 20261011_123828, whose two USB-A openings overlapped unseen), and the
names are dropped.


**A board's standoff is not put inside the lid's screw boss.** 20261011_123828
planned four standoffs at (+-40, +-25.5) in a 90 x 61 box closed with M3
screws, and `enclosure_layout` stands the lid's bosses at (+-41.06, +-26.56),
Ø6.6. Each standoff merged into a boss, so the finished case had four corner
columns and nothing under the board's own holes. `_standoff_boss_findings`
blocks a vertical `[rod]` whose axis comes within the two radii of a boss.
Swept over the logs, it fires on that plan's four standoffs and nothing else.


## A known board's standoffs, against its published holes

With standoffs required, the next live Pi 5 case built four, at the corners of
the box, inside the lid's screw bosses (20261011_123828). Every logged Pi case
that gave its posts a position put them wrong: 80 x 50, 76 x 47, 75 x 46,
64 x 35 and 85 x 56 apart, against the board's 58 x 49. The mounting pattern
is a fact about the board, and research could not supply it: the Pi drawing's
PDF text is bare numbers, and keyless search rarely reaches it.

`design_knowledge.BOARDS` holds the published footprints of the boards cases
are most often built round. These are the Raspberry Pi 5, the Pi 4, the
Pi 2/3 model B, the Pi Zero and the Arduino Uno: size, hole centres, screw,
and which connectors sit on which edge. For the Pi 5 and 4 the table also
gives where each one sits along that edge. `BOARD_FOOTPRINTS` is the prose rendered from
it, given to the planner (through `DESIGN_KNOWLEDGE`) and to
`requirementsAgent`. It is deliberately short: it covers boards whose drawings
do not change between revisions, not a catalogue.

`_board_hole_findings` reads the posts a plan gives
(`_post_points`: every x, y in a step about standoffs or posts, through the
parameters, "±name" both ways) and asks whether, under some flip or quarter
turn and some shift of the board, every post is within `BOARD_HOLE_SLACK_MM`
of a hole. A plan that does not is BLOCKING, and the finding gives the
positions for the board centred in the box. It flags all six of those logged
runs. A board the table does not know, or a single post, is not judged. If
the match accepts any spacing, three tests fail.

**The radius goes on the box only where the box can take it.** A rounded box
is shelled by its wall, and FreeCAD returns a null shape whenever the corner
radius is over 0 and no more than the wall (measured: a 0.8 mm wall fails for
r 0.3 to 0.8, a 2 mm wall for r 0.3 to 2.0, and both shell just over the
wall). 20261011_135349 planned a 0.8 mm wall. This repair moved its fillet's
R0.8 onto the box, and the box never got built: the builder re-sent it four
times and the step was set aside. The radius now moves only when it is over
the wall. On a box stated square, a smaller fillet is a real step and stays.
`enclosure_layout` refuses such a radius outright, saying why, so a planner or
builder that writes one is told before the kernel fails on it.

**The ports go in the walls their edges face.** 20261011_211124 stood a Pi 5
on posts exactly under its holes. It then cut the USB-A and Ethernet openings
in the long -Y wall, and two more USB-A in +Y. The board has them on its short
X = 85 edge, which in that box faces +X. Every one of those openings was a
hole with no port behind it, and the ports themselves were walled in. Each
`Board` now carries `ports`, the same facts as `edges` written as (connector,
edge) in the board's own frame. `_port_edge_findings` turns those edges with
the board.

* When the posts fix how the board lies, the check uses `_board_poses`: every
  flip or quarter turn that puts a hole under each post, less any pose whose
  board would stand out through a wall of the box. Posts alone fit a board
  turned end for end, because two X values fit either way round; the box is
  what tells the ends apart.
* When the posts do not fix it, the board lies along the box's longer side,
  and only the axis is checked. A box within 10 mm of square is left alone.

An opening naming a connector the board has, in a face that connector's edge
cannot face, is BLOCKING. Swept over 251 logged plans, it fires on 12, all of
them Pi cases with a port in the wrong wall: USB-A or Ethernet in a long wall,
or micro-HDMI in a short one.


**And in the right place along that wall, from the drawing.** The next Pi 5
run paused to ask the user where the USB and Ethernet sit along the board's
edge. The table knew the edge and not the place, and a known board is no
longer researched (#259), so there was no research subject for
`pause_is_researchable` to match; the question went to the user. The answer
is in Raspberry Pi Ltd's mechanical drawings (datasheets.raspberrypi.com):

* Pi 5: Ethernet at y 10.2, USB stacks at 29.1 and 47 on the X = 85 edge,
  standing 3 mm past it; USB-C at x 11.2, micro-HDMI at 25.8 and 39.2.
* Pi 4: those swapped end for end (USB at 9 and 27, Ethernet at 45.75), the
  micro-HDMI at 26 and 39.5, and the audio jack at 54.

One row for "Pi 2 to 5" was therefore wrong for one of them, and the Pi 5
and 4 now have rows of their own. `Board.ports` carries each connector's
place along its edge (None where no drawing was read: the Pi 2/3, the Zero,
the Uno). `_board_fits` returns where the board stands as well as how it is
turned, so with the posts fixing both, `_port_edge_findings` checks that each
opening's centre along its wall is within `PORT_ALONG_SLACK_MM` of a port of
its kind, or within whatever its width leaves beside the plug. That check is
BLOCKING, and the finding names the place.

Turns only: a board cannot lie as its own mirror image, so a pose's signs are
equal without a swap and opposite with one. The earlier tests had passed a
micro-HDMI in +Y "because the holes are symmetric in Y", and a quarter-turned
board's USB-C in -X. Both are mirror images. `research.pause_is_researchable`
now also takes a question the board table answers, under the same guards as
the subject rule (no choice, nothing about the part being designed).

**And at the height their connectors stand.** 20261011_214700 had every port
in its right wall. It stood the Pi on 3 mm posts on a 2 mm floor, then centred
every opening at z = 1.6, the board's thickness read as a height. Each opening
ran down through the floor and stopped before its connector began: a 16 mm USB
stack standing from 6.6 to 22.6 sat behind an opening from -6.9 to 10.1.
`_port_height_findings` takes the posts' top from the plan (a post step's start
z plus its length, or a standoff-height parameter). The board sits there, and
each edge connector stands its `above_board_mm` over the board. Its opening
must cover that span to within `PORT_HEIGHT_SLACK_MM`. BLOCKING, and the
finding gives each centre. It runs only for an `[enclosure]` box, which stands
on z = 0 with the wall as its floor, and only when the post height is stated.
Swept over 253 logged plans (hyphens normalised, as `plan_repair` does first),
it fires on 7, each with an opening that leaves part of its connector walled
in.

A step may also hold several openings as lettered items ("4. Add the port
cutouts: a. RJ45 ... b. USB-A ..."), with `face_pocket` unbracketed and later
items giving "Z = same as above" (20261011_142659). `_opening_items` splits
such a step so each item is an opening, and the overlap check carries the
height down an item that says "same".

**A worse pass is not the end, and a missing part weighs more than a flaw.**
20261011_175555's reviewed plan cut no port openings at all. The fold's first
replan cut them, but overlapping and off the end of a wall, so it scored as
worse; the fold stopped there, and a case with no openings was built. The fold
now goes on after a worse pass, shown what still blocks in the LATEST plan,
and builds the best plan of all of them. Plans are compared by
`_fold_score`, in which a finding that a whole part of the job is missing ("no
step cuts an opening", "nothing in this plan holds") counts three and any
other counts one.


## A device the screw bosses leave no room for, and openings through the rim

20261011_182839 built an 85 x 56 Pi into a 90 x 61 box closed with M3 screws.
`enclosure_layout` stands a Ø6.6 boss in each inside corner, centred 3.94 in
from the walls, so every boss sat on a corner of the board. The board could
not go in, and its standoffs, placed under its real holes, were swallowed by
the bosses. **Every screwed Pi case in the logs did the same**: 18 plans
across 15 runs, all with a box of 89 to 91 by 60 to 62. The same plan cut two
45 x 25 port windows in a 26 mm base, from the floor up through the rim,
leaving the wall as prongs and the lid nothing to sit on.

`_device_fit_findings` blocks both. It lays the device
(`design_intent.function.article_mm`) along the box, centres it, and checks
each boss circle plus `DEVICE_BOSS_CLEARANCE_MM`; the finding gives the box
length or width that clears them (101 long for this one). It also blocks a
side-wall opening taller than `RIM_NOTCH_SHARE` of the base that runs up to
its rim. A small cable notch at the rim is left alone.

Two parsing fixes came with it:
- `_enclosure_box` read "Build base and lid: length 90" as the lid slot and
  made the lid 90 mm thick, so the box failed to lay out and every check on it
  went quiet. A numeric slot whose value is another slot's name is now prose,
  `lid_thickness_mm` is read for the lid, and "lid_thickness" no longer
  matches as "lid" plus the rest of the word.
- `_standoff_boss_findings` reads a post given "at (x, y, z)", not only
  "starting at (x, y, z)".


## A port opening read as a hand opening

`_OPENING_PARAM` flags a parameter named "opening" under 25 mm, the floor
`HUMAN_FACTORS` gives for a gap fingers pass through. Every blocking firing in
the logged plans, 21 of them, was a port cut-out's size or position in a case
wall: `opening2_height_mm` 7, `opening1_z_mm` 1. The last Pi case
(20261011_182839) was built with two of them standing as blocking issues
against it, and they made a plan with no defects score worse than one with
some. `_NOT_A_HAND_GAP` excludes a numbered opening and a coordinate (`_x`,
`_y`, `_z`, centre, position, offset). The real hand openings on record
(`handle_opening`, `neck_opening_dia`) are still read.

**A radius the planner writes itself is raised the same way.**
20261011_214700 wrote "wall=wall_thickness (2) ... corner_r=2" on its own. The
box could not be built, and every check that reads the box through
`enclosure_layout` (the bosses, the rim, the device fit) went quiet on it. So
the one plan that most needed the fit check, an 85 x 56 Pi in an 89 x 60 box
with screw bosses in its corners, passed it. `_corner_over_wall` raises a
stated radius over 0 and no more than the wall to one millimetre over the wall.
That is the action's own default for its default wall.

**A screwed box the device cannot go into grows to the size that clears it.**
`_device_fit_findings` blocks a box whose corner bosses the device runs into,
and gives the size that clears them. 20261012_003449's planner kept its 93 x 61
box through two replans with that finding in front of it: the spec had sized
the box as the board plus its walls, and the planner held to the spec. The
size is arithmetic, now shared as `design_checks.device_boss_clash`.
`_box_round_device` grows the box along whichever side needs less, either
through the parameter the box step names or the number it writes, and keeps
the change only when the clash is then gone. Swept over 257 logged plans, it
fires on 35 across 18 runs: every screwed Pi case on record, each grown to
100 or 101 mm long.

**A known board's case is laid out by the harness, from its drawing.** Each
check above caught one coordinate mistake, and the planner made a new one on
every replan. Across nine live Pi 5 cases there was always at least one: posts
off the holes, ports in the wrong wall, beside their connectors or below them,
openings through the rim or into the corner bosses, positions measured from a
corner of a box built round its centre. 20261012_003449 and 20261012_005621
replanned four times each and never cleared them all. Every number the layout
needs is published: `Board` gives the holes and each port's place along its
edge, `CONNECTORS` gives the sizes and heights, `enclosure_layout` gives the
box. So `plan_repair._board_case_layout` writes that part of the plan itself,
around the planner's own `[enclosure]`:

* The box grows where it must: clear of the corner bosses at the board's
  corners and at every opening, and tall enough that the tallest opening stays
  a wall below the rim.
* The board lies centred along the box's length, on `BOARD_POST_MM` posts
  under its own holes, each with a pilot for its screw. A post starts a
  millimetre down in the floor, because the kernel refuses a join that only
  touches.
* Each edge connector gets a `face_pocket` through its wall, at the drawing's
  place and centred on its height, sized from `CONNECTORS` plus
  `_PORT_CLEARANCE_MM`. A header gets its slot through the lid.
* The planner's own posts, mounting holes, port openings and lid screw holes
  are replaced. Anything else it planned stays, and a side opening it kept on a
  wall the box's growth moved goes with the wall (`_follow_walls`, also used by
  `_box_round_device`).

`_enclosure_hand_screws_findings` no longer counts a board's posts and pilots as
screwing the lid on by hand. Replayed over the 46 logged plans the layout
applies to, the plans that passed every layout check went from 8 to 26; what
blocks the rest is the planner's own choices, such as no edge break or a lid
not closed with screws. `test_kernel` builds a laid-out Pi 5 case on the real
kernel, every step of it, and probes the result: posts under the holes with
pilots, each plug footprint open through its wall, the header clear through
the lid, and the board fitting. Built from 20261012_005621's plan, the case
passed all 83 checks of a probe against the drawing.

The first live run with the layout (20261012_0xxx) showed three more things a
plan states plainly and the harness had not taken as stated:

* The box step named its bodies `base_body=BaseBody lid_body=LidBody`.
  `_enclosure_box` reads numbers, not names, so the laid-out posts would have
  been built on a 'Base' that does not exist. The layout now reads the names
  from the step.
* The step wrote `screw=M3` and no closure, and the gate blocked it as
  "closure unstated" though the user had asked for screws.
  `_closure_from_screw` sets `closure=screws`: a screw size means screws.
* Its access was "-Z (lid removal)", with -Z also listed as closed by the
  floor. `[enclosure]` stands the lid on the rim, so `_lid_is_on_top` points an
  access that names the lid at +Z, and `_access_not_closed` then clears the
  lid from `closed_by`.

With all three, that plan has no blocking finding left.

**The laid-out steps are built by the harness.** The next live run
(20261012_030029) passed the gate with the layout in it. Then the builder went
from the box (step 2) to the openings (step 11). It had read the eight post and
pilot steps as the box's own corner screw bosses, which `[enclosure]` also
builds as rods with pilots, and the case it built had nothing to hold the
board. Every laid-out step is a literal action call, so the layout now records
each one in `plan["harness_actions"]` (with its `plan_step`), and
`harness_after_step` names the box. Once that step has built, `run_builder`
renders and runs every laid-out step not already built, through the same
`_execute` and under its own `plan_step`, before the builder's next call and
again before it is allowed `done`. The builder then sees them ticked, the
recipe records them, and each step's text says the harness builds it.
`test_kernel_pipeline` drives the real `run_builder` against the real kernel,
with a scripted builder that builds only the box and calls `done`. The harness
builds all 15 steps, and a probe finds the posts, every port open and the
header slot clear. With the hook switched off, both checks fail.

**Parameters written as text are read.** The run after that (20261012_0xxx)
wrote its parameters as `['outer_length=89', 'outer_width=60', ...]`, strings
rather than `{name, value_mm}`. Every check that reads the plan's numbers
found none, and so did the board-case layout, which stood aside: the plan went
to the gate with its posts and ports hand-placed again.
`plan_repair._parameters_from_strings` reads a "name=value" string, or
"name: value mm" with a trailing note, as the object it is. A list holding
anything else is left for `_parameters_shape_findings`. With it, that plan is
laid out and has no blocking finding.

**A step that asks for the corners AND other edges loses only the corner
clause.** 20261011_191256 wrote "Fillet the outer vertical edges of Base and
Lid with radius fillet_R2, and the lid's top outer edges with radius
fillet_R1". Because it names a top, the whole step was left alone. The
builder kept failing the corner half, and the lid's top edges went with it.
`_without_box_corners` splits such a step at its commas and semicolons, but
only when every clause carries its own radius. "The outer vertical and top
edges at R2" is one radius over both and is never split. The corner clause is
dropped, its radius goes on the box under the same rule as above, and the rest
of the step stays. Replayed over 276 logged plans, it fires in three runs
(20261010_221352, 20261011_070636, 20261011_191256), and each split is the
right one.

**A box whose corner the plan puts at the origin is built there.**
`[enclosure]` centres the box on `center_x_mm`, `center_y_mm` (default 0, 0).
20261011_191256 wrote "extrude a rectangle outer_length_x by outer_width_y
... with one corner at origin (0,0,0)" and measured every later position from
that corner. The box was built centred, so its standoffs landed half outside
it as loose bodies and an opening went on the wrong wall.
`_box_at_its_corner` sets the centre the plan's own frame implies (half the
length and width, in its parameter names) on a box step that says so and
states no centre.


**A box's outline is a filled rectangle.** The inspector of 20261012_032709
judged a finished Pi 5 case and read its OUTLINE cell, a solid black
rectangle, as "completely black ... the silhouette could not be read". It
raised that as a D1 and a D2 against a correct part, and was only overruled
because its objections cited no measurement. From the front, anything with
straight upright sides (a box, a case, an enclosure, a tray) IS a filled
rectangle, port openings and all. A failed extraction never shows a cell at
all (`llm._SILHOUETTE_COVERAGE` drops it). `analysisAgent` is now told both,
and `test_contracts` pins the wording.

**An article too thin to stand proud is told only to cut a notch.**
`_release_findings` offered two ways out for a sunk article: a shallower
cavity, so `RELEASE_MIN_PROUD_MM` stands proud, or a finger notch. For a 2.1 mm
SD card the shallower cavity works out at -3.9 mm, and 20261012_035555's gate
told a planner to build exactly that. When the article is no taller than
`RELEASE_MIN_PROUD_MM`, the finding now offers only the notch.


**Every pocket of a holder needs a notch that reaches it.** 20261012_035555 ("an
sd card holder for 4 full-size sd cards") planned four 2.5 mm pockets in a row
for 2.1 mm cards, with a finger notch for each, all cut through the two end
faces. A notch through an outer face opens only the pocket nearest that face.
The two meant for the inner pockets had to cut through an outer pocket and the
wall beyond it, which is mostly air, so the kernel refused them ("the pocket
removed only 182.4 mm3 of the 528.0 it") and they were set aside. Probed with
FreeCAD, the finished tray held all four cards at the right clearance, but two
of them sat 0.35 mm below a rim with no way for a finger in. The release check
had passed the plan because it named notches, and the inspector passed the
part. `_notch_reach_findings` works out which pocket each notch through an
outer face actually opens: the nearest one, under the notch. When the article
stands less than `RELEASE_MIN_PROUD_MM` proud, any pocket no notch reaches is
BLOCKING, and the finding names the outer walls that pocket does border. Swept
over 272 logged plans, it fires on one: that plan.

**The method lays a flat article flat, and notches each cavity through its own
wall.** `MECHANISM_METHODS` line 4 said to stand an article's longest side along
the opening with 40% inside. That is right for a pen or a cell, and it sent
20261012_0xxx's planner to stand four cards on edge in one slot behind a 0.5 mm
lip. Line 6 asked for a finger notch, but nothing said which wall. Two rules are
added, without naming an object (the method is written by need):

* a FLAT article lies flat in a pocket of its own, its footprint plus the fit
  and its thickness plus 0.4 deep;
* with several, every cavity needs its own way out: lay them in one row and
  notch each through its own side wall, never through the row's ends.

`_notch_reach_findings` blocks the second when it is broken, and this teaches
it before it is.

**A box's bodies called by their slot names are given those names.** An
AA-cell holder (20261012_073018) wrote "[enclosure] ... -> base_body,
lid_body", then "Cut 'LidInner' from 'lid_body'". The box was built as 'Base'
and 'Lid', the slots' defaults, and every step that named 'lid_body' or
'base_body' was refused ("combine needs two EXISTING bodies") until the build
stalled. In an `[enclosure]` plan, a quoted slot name in a later step can only
mean the box's own body. `plan_repair._bodies_named_as_slots` gives the box
step those names. Swept over 289 logged plans, it fires on 7 across 5 runs.

**The reviewer grows an outer size too small for its cavities; it does not
ask.** An AA-cell holder's spec gave a 49 x 34 x 52 mm block for six 15 mm
pockets with 2 mm walls, which the numbers cannot fit. The design reviewer
paused to ask the user whether to grow the block, thin the walls or move the
pockets. `MECHANISM_METHODS` line 8 already settles it: the envelope is derived
from the cavities and the walls. `designReviewAgent` now says so beside its
pause rule. It rejects with the outer size that keeps every wall, and the user
is not asked to do sums.

## A lid nobody asked for, dropped from the spec — 2026-10-12

20261012_073018 asked for "a holder for 6 AA batteries standing upright, in
two rows of three". `requirementsAgent` added `{"type": "closure", "by":
"snap fit"}` so that the holder would "prevent batteries from moving
vertically". It also assumed a 2 mm lid and made the pockets 0.2 mm shallower
than the cell. Every plan after that carried the lid, and the planner spent
its replans on it rather than on the pockets. First came a revolve and a
pattern with a lid plate, then six face pockets with a lid plate, then an
`[enclosure]` with its lid. That is what "the planner drifts between very
different designs" looked like in this run: the drift came from a requirement
the user never stated. The prompt's line "HOW THE LID IS HELD is a feature
too" is written for a case and was read as a reason to add one.

`design_checks.drop_unasked_closure` runs in `stage_requirements` after
`raise_device_height`. It removes every `closure` feature when nothing the
user said gives a reason for a lid, and says so in the spec's assumptions:
"Build no lid, no lid plate and no [enclosure]". What counts as said is the
brief, the user's own answers to this stage (not the harness's estimates), and
a change the user asked for. Any of these keeps the closure (`_ASKS_FOR_A_LID`):

- a lid, cover or cap;
- closing, sealing, screws, a snap, a latch, a hinge or a lock;
- a thing that is closed by nature: a case, box, enclosure, housing,
  container or tin;
- dust or protection.

A spec being changed that already had a closure keeps it, because it was kept
before. A false keep costs what it always did; a false drop removes a lid the
user wanted, so the word list errs wide. `test_design_checks` covers:

- the AA brief, which drops the closure;
- eight phrasings that keep it;
- the real `stage_requirements`, both dropping the closure and keeping one
  through a change.

With the call removed, the stage check fails; with the keep-on-change guard
removed, the change check fails.

## The spec's pockets: a floor, the article proud, and the article recorded — 2026-10-12

20261012_093056 ("make a holder for 6 AA batteries standing upright") wrote a
spec with a 48 mm block and six pockets 48 mm deep, "to leave 2 mm of battery
protruding for grip". That is under the prompt's own 6 mm rule, and it leaves
no floor. It recorded no `article`. The run then fought itself:

1. The gate held the plan to the 6 mm rule, and the build cut 44 mm pockets,
   which are correct.
2. The inspector, which sees the spec and the design intent but never the
   plan's parameters, held the build to the spec's 48 mm and called it "a
   solid lump".
3. The critic proposed 48 mm, "allowing 6 mm of battery protrusion", which is
   arithmetic it never did.
4. The builder cut through the floor twice and stopped twice to ask.

The spec is what every stage after the gate still reads, so it is now made
right where it is written:

- **`sink_less`** (a correction, in `stage_requirements`). A blind pocket
  sized for the article stood on end, which sinks it by less than
  `RELEASE_MIN_PROUD_MM`, is made `length - 6` deep. Any assumption about
  depth is replaced by the reason. It applies only to an article of at least
  `SINK_LESS_MIN_ARTICLE_MM` (12 mm), so the pocket still holds most of it; a
  short or flat article needs a finger notch, and asking for that is the
  gate's job. It is never applied over a size the user gave, an installed
  article, a closure, or a finger feature the spec already lists, the same
  exemptions as `_release_findings`.
- **No floor** (a `spec_findings` finding, sent back once). A blind pocket
  drilled from the top whose depth is at least the part's height. Which way
  to fix it, a taller part or a shallower pocket, is not certain, so it is
  asked for, not corrected.
- **A holder with no article** (a `spec_findings` finding). The brief asks
  for a holder, rack, organiser, caddy, dock or cradle, the spec lists a
  pocket, and there is no `article`. Without it neither `sink_less` nor the
  gate's fit and release checks have anything to measure.

**Replayed over every logged spec:** these fire on four, all true. They are
this run, the 2026-10-10 AA holder (a 55 mm pocket in a 54 mm part, no
article), and two SD-card holders with no article. Nothing else fires.
`test_design_checks` drives the correction, its eight exemptions, the
findings and their silences, and the real `stage_requirements`. With the
call removed, the stage check fails.

**Live, 20261012_102504 (the rerun on main).** `sink_less` fired ("pockets
made 44.5 mm deep (were 51)"). The gate approved on its second round, the build
took 2:13, and the inspector passed it first time, with no pause. A FreeCAD
probe of the part finds all six pockets OK: Ø15.1 mm (a 14.5 mm maximum cell
with 0.6 mm to spare), 44.5 mm deep, the cell 6.0 mm proud. The run used 480 s
and 17 calls, against 1380 s, 29 calls and two pauses for the run before. One
thing was left: the block kept the 54 mm height the spec had sized for 51 mm
pockets, which leaves a 9.5 mm floor where the spec had chosen 3 mm. The
correction now keeps the spec's own floor (height = new depth + old floor). A
part whose pockets had no floor keeps its height, because that case is the
no-floor finding's to ask about.

## A holder of articles is not a vessel — 2026-10-12

In sd45 (20261012_053609, a 4-card SD holder) the first gate round rejected
the plan because "Holder proportions are off for tumbler/cup-like class. Height
(37mm) / min(width,depth=17mm) = 2.18 > 2.0 class band upper limit". It
prescribed a deeper back wall to bring the ratio into the band. PROPORTION's
fallback table read "tall cup / tumbler / holder H/Ø 1.0–2.0", so the
knowledge itself told the reviewer that every holder is a vessel. That one
round started the run's replans moving between differently proportioned
blocks, which is the drift the memory note recorded for sd45.

The row now reads "tall cup / tumbler / pen pot", followed by one line: these
are vessels, and a holder sized by the articles it holds takes its
proportions from its pockets plus their walls, with no class band applying.
No check in `design_checks` used the word, so only the prose changes.
`test_knowledge_consistency` reads the row by its new name and checks the
holder line is present. Among holder briefs in the logs, this is the only gate
or inspector objection that applied a vessel band to a holder of articles.

## The article recorded from verified research when the spec will not — 2026-10-12

20261012_105938 asked for "a desk holder for 5 USB flash drives standing
upright in a row". The spec listed five pockets and no `article`. The finding
from #286 sent it back, and it answered again without one. That is what
`widen_frame`'s history says a single bounce does. Research had verified the
sizes that matter, as upper bounds: at most 3 in long, at most 1 in wide,
under 0.5 in thick.

`article_from_research` runs in `stage_requirements` before `sink_less`, so a
recorded article can be used straight away. It applies only to a spec that
`needs_article` (a holder brief, a pocket, no article). It maps VERIFIED facts
onto sizes by field name: diameter; thickness or depth; width; length or
height. Each size is the largest the facts give, using a range's upper end
and preferring a "maximum" over a typical figure, because a pocket has to
take any real one. It records the article only when the facts give three
sizes, or a diameter and a length. It never guesses, and never uses a fact
that was not verified. The count comes from the user's own words, as a digit
or a number word.

On the two live cases, it gives USB 76.2 x 25.4 x 12.7 mm (count 5) and AA
14.5 x 14.5 x 50.5 mm (count 6), the latter over the typical 14.2 mm.
`test_design_checks` covers both, plus four silences (a missing size,
unverified facts, an existing article, a non-holder) and the real stage. With
the stage call removed, the stage check fails.

## A pocket's width takes the largest article, its depth the shortest — 2026-10-12

20261012_105938 built five pockets for USB drives, with openings of
27.4 x 14.5 mm, which take even a 76 x 25 x 13 mm drive. They are 70.2 mm deep,
which is "the longest drive minus 6", so the longest stands 6 mm proud. A
typical 55 mm drive sinks 15 mm under the rim and cannot be pulled out. The
inspector passed it. AA cells vary by 1 mm and hid this; USB drives run from
38 to 76 mm and do not. A cavity's cross-section has to take the LARGEST real
article, and its depth has to let the SHORTEST stand proud.

- `article_from_research` records `shortest_mm` from a verified length range.
  It is unit-aware: a "1.5 to 3 inches" fact carries 38.1 mm, and needed #292
  before it could be verified at all.
- `sink_less` grips by `shortest_mm` when that is at least 12 mm, and the
  part's height follows.
- The gate's release check (`_release_findings`, via `check_plan`'s
  requirements and `_article_shortest`) judges the article's long axis by the
  spec's shortest. A 44.5 mm pocket for cells known to run down to 40 mm is
  now told "no deeper than 34 mm". It is silent when every real one is one
  length.
- `research.render`'s range line now says a pocket's depth comes from the
  lower end. `requirementsAgent`'s `article` field names `shortest_mm`.

`test_function_logic` covers the gate in both directions, and
`test_design_checks` covers the recording and the correction. On the old code
all three fail.

## A case for a known board builds its box with [enclosure] — 2026-10-12

The first Pi 4 case (20261012_114328) was a test of whether the board layout
from #266–#271 carries to another board. It never reached it. The plan built
its own box (extrude, shell) with four revolved standoffs and eleven openings
of its own. USB-C sat beside the USB-A stack, and both micro-HDMI were on the
far end, against the drawing. `plan_repair._board_case_layout` and the port
checks all read the `[enclosure]` step, and there was none, so none of the
board machinery saw the plan. The gate's three objections were about slot
names and a missing `cavity_mm`.

`_board_case_box_findings` (blocking) fires when the part is a case,
enclosure, box, housing or shell; the article is a board `BOARDS` holds; and
no step uses `[enclosure]`. It tells the planner to build the base and lid as
one `[enclosure]` step and leave out its own posts and ports, because the
harness lays those out from the drawing. That is the path whose Pi 5 case
passed 83 of 83 checks. It is silent for a mount or plate, and for a board
the table does not hold.

**Replayed over 306 logged plans:** it fires on 35 plans in 25 runs, and every
one is a Raspberry Pi case planned without `[enclosure]`. Many of those runs
are the ones that never finished. `test_design_checks` covers the Pi 4 plan,
`check_plan` raising it, and three silences. With the wiring removed, the
`check_plan` check fails.

## A case for a known board records the board as its article — 2026-10-12

The Pi 4 rerun (20261012_120658) was sent back to `[enclosure]` by the check
above, took it, and got its posts, ports and header laid out from the drawing.
Then the design reviewer stopped the run to ask how tall the case should be.
The spec had recorded no `article` and sized the case from the bare board,
90 x 61 x 7 mm. `raise_device_height` raises a held device to its tallest
connector, but only a device the spec records, so it had nothing to act on.

`article_from_board` runs in `stage_requirements` just before
`raise_device_height`. For a spec that names a board `BOARDS` holds and has
no article, it records the board as the article. The footprint comes from the
table. The height is the board plus its tallest connector, with the same
stacked-USB-A rule `_board_case_layout` uses: 17.6 mm for a Pi 4 or a Pi 5.
A case height shorter than that is dropped for the planner to derive, unless
the user gave a size.

Replayed over the logged specs, it fires on 24 that had no article (22 Pi 5,
2 Pi 4). It drops the impossible heights (7, 13 mm) and keeps the plausible
ones. Writing its stage test turned up a crash: `sink_less` indexed
`spec["features"]` on a spec with an article and no features, which this
change would have made reachable live. It now reads the features
defensively. `test_design_checks` covers the Pi 4 and Pi 5 heights, a size
the user gave, the existing-article and unknown-board silences, the
`sink_less` read, and the real stage. With the call removed, the stage check
fails.

## A box whose corners [enclosure] rounds has broken its edges — 2026-10-12

In the Pi 4 run 20261012_124230, the planner added "fillet the outer vertical
edges". `plan_repair._rounded_by_enclosure` removed that step, correctly,
because `[enclosure]` already rounds those corners at `corner_r_mm` (3 by
default). D1 then blocked the plan as "No step in this plan breaks any edge",
and the planner added the same fillet again. The repair and the check
disagreed about what `[enclosure]` builds, which cost two planner calls,
about six minutes.

D1 now counts an `[enclosure]` step as a finishing pass unless it sets
`corner_r` to 0, as it already counts `[gear_train]`. The "not in its last
step" note now fires only on a plan that actually has a fillet or chamfer
step, so a boxed plan without one is not told it "breaks edges" elsewhere.
Replayed over 315 logged plans, the blocking verdict changes on 6 plans in 2
runs, this one and a Pi 5 case (20261011_211124), each a needless block.
`test_design_checks` covers the enclosure-only plan passing, and a
square-cornered box and a plain block still failing. On the old code, the
first check fails.

## An inspector objection the plan itself answers — 2026-10-12

The Pi 4 case 20261012_124230 passed 92 of 92 checks against the board's
drawing after its first build. The inspector failed it on three objections:

- the OUTLINE was a filled rectangle, so it concluded the ports were missing;
- "the base and lid are two separate bodies with no stated joint";
- a D6 that ended "so D6 (wrong stance) is not violated".

The critique turned these into a rebuild that left the part passing 20. A
companion change (in the builder-reliability notes) makes a rewind restore
the laid-out steps. This one stops two of the three objections from being
acted on at all.

`design_checks.refuted_issues` drops, with a stated reason, an objection that
the plan itself answers. There are two kinds, both certain:

- **An objection that says, in its own words, nothing fails.** "Is not
  violated", "is not a failure", "D5 is satisfied".
- **"The base and the lid are apart" on a plan whose `[enclosure]` builds
  them as two parts on purpose.** The lid lifts off. This is dropped only
  when the plan has no `[hinge]`, because then a missing hinge is a real claim,
  and only when the objection names none.

`stage_analysis` applies it before merging the measured findings, tells the
user which objections were set aside and why, and counts a review whose only
objections were refuted as passed, the way it already counts one whose
objections were all new opinions. D5's rubric line now says that a lid that
lifts off, screws or clips on is a second part by design.

**Replayed over 245 logged inspector objections:** it drops 5, and all 5 are
correct. The other 11 "lid joint" objections are on plans without
`[enclosure]`, several of them hinged boxes, and stand. The outline misreading
is not handled here: it is a judgement about an image, not a claim the plan
answers. `test_design_checks` covers the unit cases, and `test_design_gate`
drives the real `stage_analysis`: two objections dropped, the real one kept,
and the note. With the call removed, both stage checks fail.

## A known board's case is told, in its spec, that it is [enclosure] — 2026-10-12

Four of four Pi 4 case runs (20261012_114328, _120658, _124230 and the one
after #298) planned their own box first: extrude, shell, a lid plate or a
stepped-lip lid, and posts and ports of their own. `_board_case_box_findings`
sent each one back, which cost a gate round and a replan every time. #298's
line in the `enclosure` planner note did not change the first plan. In the
fourth run the planner never considered `[enclosure]`; it had already
designed a different lid.

The planner is told the spec is authoritative, so the spec now says it.
`board_case_note` runs in `stage_requirements` before `raise_device_height`.
For a case, enclosure, box, housing or shell for a board `BOARDS` holds, it
adds one assumption, once: the case is ONE `[enclosure]` step with no posts or
port openings of its own, because the harness lays them out from the board's
drawing. The conditions are the same as the gate check's, so a plan that
follows the assumption passes it. `test_design_checks` covers the note, its
idempotence, the mount and unknown-board silences, and the real stage. With
the call removed, the stage check fails.

**Not verified:** that the first plan now follows it. A live run is needed to
show that.

## The spec's size follows the box the gate approved — 2026-10-12

The Pi 4 case 20261012_135202 built in 23 seconds and passed 92 of 92 checks
against the board's drawing. The inspector failed it: "built 101x69 mm, spec
requires 93x64 mm". The harness had grown the box itself, because
`plan_repair` clears the corner screw bosses and lays the board out, and the
gate approved the result. The spec still held the size the requirements stage
guessed before any of that. The inspector reads the spec, so it held a
correct part to a stale number. This is the pattern of #286, where a pocket
depth was overruled by the gate and the spec kept the old one.

`spec_from_box` runs in `stage_design_gate` once the plan is approved. It
reads the `[enclosure]` step through `_enclosure_box`, the reading every box
check uses, and writes its length, width and height into the spec's
`dimensions_mm` where they differ by more than 0.5 mm. It adds a note saying
the harness did it, and never applies over a size the user gave. Four logged
inspector objections compared a size with the spec, two of them this day's Pi
4 runs. `test_design_checks` covers the update, the user-size, agreement and
no-box silences, and the real gate stage. With the call removed, the stage
check fails.

**Also before the gate, for a box the harness resized (2026-10-12).** The
next Pi 4 run (20261012_142145) was the first whose first plan used
`[enclosure]`, after #302. The board layout grew its box to 101 x 69 x 28
during plan repair, and the gate's REVIEWER then rejected the plan: "the
[enclosure] step builds 101x69x28 mm, but the spec requires 93x64x24". The
sync above only ran after approval. `stage_plan` now reads the box before and
after `plan_repair` (`box_size`). When the repair itself changed it, the spec
takes the new size at once, before any review reads it. A size the planner
chose on its own is left alone, because judging that against the spec is the
reviewer's job. `test_design_checks` drives the real `stage_plan` both ways.
With the comparison removed, the grown-box check fails.

## A box step's sizes are read however the plan writes them — 2026-10-12

The Pi 4 replan in 20261012_142145 wrote its box as "outer dimensions
length_mm, width_mm, height_mm, wall_mm, lid_thickness_mm", with parameters of
exactly those names. `_enclosure_box` skips a value that begins "_" (to stay
off "lid_thickness_mm" when reading "lid"), so it read nothing. The box was
unreadable, and everything that reads it went quiet:

- the board layout, so the laid-out steps the replan had copied from the
  previous plan stayed at the old box's walls (ports at x 50.5 on a wall at
  46.5);
- every boss, port and fit check;
- `spec_from_box`.

`plan_repair._set_box_slot` could not grow it either, for the same reason.
Both now take a parameter that is named as the slot, or as `<slot>_thickness`,
and named in the step, as the slot's value. `_enclosure_box` also reads the
three sizes from a triple when no slot names them ("length×width×height", "base
external dimensions 90×61×22 mm"). On the logged plan, the repair now grows the
box to 101 x 69 x 28, lays the board out again (16 steps), and leaves 0
blocking findings, where the live run had 3. Of 79 logged `[enclosure]` plans,
61 are now read, against 56 before. The remainder are mostly boxes
`enclosure_layout` itself refuses (a corner radius the wall leaves no room
for, no closure), or parameters a plan never defined. Those are not parser
gaps. `test_plan_repair` covers the slot-named plan end to end, and
`test_design_checks` covers the three spellings. On the old parsers, the
end-to-end check fails.

**A box step that names no size (2026-10-12).** The next Pi 4 run
(20261012_144610) was the first whose first plan did exactly what the spec
asked: one `[enclosure]` step and no posts or ports of its own. Its box step
said only "hollowed open at the top with wall_thickness ... closure screws M3".
It declared `external_length`, `external_width` and `external_height`, and
never said they were the box's. With no size in it the box read as nothing,
so the board was never laid out. The reviewer then paused to ask how 89 x 60
x 30 could hold the board. `plan_repair._box_size_from_parameters` runs first
among the box repairs. It applies only when the step names no size slot and
exactly one parameter per axis is plainly the box's outer size
(`external_`/`outer_`/`overall_`/`case_`/`box_`/`enclosure_`/`total_`). It
writes them into the step, and keeps the change only if the box then reads.
On the logged plan the layout then runs: the box grows to 101 x 69, 16
laid-out steps, 0 blocking findings. `test_plan_repair` covers that plan,
and the two-candidate silence.

## A box step that never says how big the box is — 2026-10-12

20261012_144610's approved Pi 4 plan built its box from "[enclosure] ...
hollowed open at the top with wall_thickness ... closure screws". Its first
version named no size anywhere, and the approved one named it only as
"external dimensions [external_length, external_width, external_height]". With
no readable box, every check that reads the box went quiet: the board fit,
the bosses and every port opening. The board was never laid out, and the gate
approved a Pi case with no port opening at all. It was built 93 x 64 with
none.

`plan_repair._box_size_from_parameters` (#306) now names the plan's own
outer-size parameters in such a step, and on that approved plan the board is
laid out with 0 blocking findings. This check is the backstop for a box step
that states no size in any form. `_unsized_box_findings` blocks an
`[enclosure]` step the box reader cannot read and whose text has no length,
width or height and no triple. Replayed over 83 logged `[enclosure]` plans it
fires on exactly one, pi4f's first. `test_design_checks` covers it firing, and
two silences.

**The box step names the bodies (2026-10-12).** In 20261012_151808 the first
plan was laid out from the drawing and the spec took the box's size before
the gate (the chain above, end to end). The gate's reviewer then rejected
it: the header slot was cut "on 'Lid', which is undefined". `[enclosure]`
builds 'Base' and 'Lid' by default, but the plan never said so. The layout now
writes the base and lid body names into the box step whenever the step leaves
them to the defaults, so the names the laid-out steps use are in the plan.
`test_plan_repair` checks the laid-out box step names both.

**And an OUTLINE misread (2026-10-12).** `analysisAgent` is told in so many
words, since #272, that the OUTLINE cell is a front silhouette with no surface
detail, and that a box's outline is a filled rectangle with its port
openings included. It still failed parts on it. Of 253 logged inspector
objections, 4 read surface detail off the outline: "a solid black rectangle
with no openings", "edges appear sharp in the OUTLINE view", "the OUTLINE view
is missing — a solid black rectangle", and "the absence of a visible
silhouette". pi4c's destructive rebuild began with the first. `refuted_issues`
now drops an objection that cites the outline or silhouette for an opening, a
port, a hole, an edge break or fillet, "a black rectangle", or a missing
outline, because the cell's definition answers it. An objection about the
PROFILE (the widest point, a curve, symmetry) stands. Replayed, it drops
exactly those 4. `test_design_checks` covers the three misreads and the
profile objection kept.

**The reviewer had the same loop (2026-10-12).** In the Pi 5 rerun
20261012_155437 the gate's REVIEWER asked for "a fillet_edges step with radius
2 mm on outer_vertical", because the intent said "R2 on all outer vertical
corners" and no fillet step was left. `_rounded_by_enclosure` removed it again,
and the reviewer asked again. R2 does not fit a 2 mm wall, so the box keeps
its default 3 mm, and nothing the reviewer reads said any of that. The repair
now says so where the reviewer looks. The box step ends "The box's own 3 mm
rounded corners are the plan's finish for its four upright outside corners",
and the intent's finishing line gains "The box step rounds its own upright
corners at 3 mm". Neither uses a slot name, so no parser reads the sentence as
a setting. `test_plan_repair` checks both.

## The spec's openings follow the board's laid-out openings — 2026-10-12

The Pi 5 rerun 20261012_155437 was laid out from the board's drawing and
passed 83 of 83 checks against it as built. Its spec, written before the
layout, listed every port opening at z 3.6 (the board's own top, not the
connector's centre) and the 40-pin header on the +Y wall. The drawing puts
those pins UP, under a slot in the lid. The inspector reads the spec, so
this is the size and pocket-depth story again (#286, #303, #304): a correct
part held to numbers the harness has deliberately overruled.

`spec_openings_from_layout` runs in `stage_plan` right after `plan_repair`.
When the plan carries a board layout (`harness_actions`), the spec's
`opening` features are replaced by the ones the layout placed. Each new one
gives:

- the connector's name, read off the laid-out step;
- its face;
- its centre's place along the wall;
- its centre's height above the floor;
- its size, with source "board drawing".

The header becomes a +Z opening through the lid. Every other feature stays,
and a note goes into the assumptions. `test_design_checks` drives the real
`stage_plan`: one opening per laid-out face_pocket, the header +Z, no z 3.6
left, the closure kept, and nothing done when nothing was laid out. With the
call removed, the stage check fails.

## A block whose features are measured from its corner — 2026-10-12

The 4-card SD holder rerun on main (20261012_155437_2) made a 139.6 x 28.4
block with `[extrude_rectangle]`, which builds it CENTRED on the origin. It
cut its four pockets "in the top face" at x 18.2, 52.6, 87.0, 121.4 and y 14.2,
and its finger notches through the -Y face at y 0. Measured from the block's
corner, every one of those is on the block. Measured from its centre, the
pockets hang off it and the notches are in the wrong place. The four notches
failed until the build set them aside, the holder came out with no way to
lift a card, and the probe found no pocket that holds one. #262
(`_box_at_its_corner`) fixes this for `[enclosure]`, but only when the plan
SAYS its corner is at the origin.

`plan_repair._block_at_its_corner` reads the frame from the plan's own
numbers, axis by axis.

- **Evidence that an axis is measured from the corner:** a position past
  half the size, a `[face_pocket]` on that axis's minus face at 0, or one on
  its plus face at the full size.
- **Evidence that it is measured from the centre:** a negative position, or
  a face cut at plus or minus half.

An axis whose positions show corner evidence and no centre evidence gets
`center_<axis>_mm = <size>/2`, written in the plan's own parameter names.
Only an explicit signed face on a `[face_pocket]` counts as face evidence. A
wall plate's "front-face pocket" is its top face, and reading it as -Y was a
false positive the first version made.

Replayed through `plan_repair.repair` over 333 logged plans, it fires on
three runs, and each is right:

- this SD holder, on both axes;
- a 2026-10-04 enclosure that cut its void at (L/2, W/2) and its vents at x 0
  and x L, on both axes;
- a gear plate whose gears sit at x 20 to 140 on a 160 plate and at y 0, on
  x only.

**In the real kernel**, the SD plan's four pockets fail in the centred block
the live run built, and all four build in the block this repair centres.
`test_plan_repair` covers the SD frame, the x-only gear frame, and two
silences: a centred plan, and a +Y notch at half the width.

**A block that says so (2026-10-13).** The next SD-holder run
(20261013_085444) planned a different design: four cards standing in front
slots. Its block step said outright "size holder_width X, holder_depth Y,
holder_height Z, with one corner at the origin (0,0,0)", and its slots were
placed "at (slot_x1, 0, ...)". None of that was read. The stated corner was
honoured only for `[enclosure]` (#262), the size named its axes after the
values, and positions had to follow the word "centre". All three are read now.
A stated corner shifts both axes unless a position contradicts it. Replayed,
this adds exactly that plan and changes nothing else. `test_plan_repair`
covers it.

## A cavity the plan's own pockets state — 2026-10-13

The SD-holder rerun 20261013_090617 cut four pockets, each "length
pocket_length, width pocket_width, depth pocket_depth", and gave
`function.cavity_mm` nothing. The gate's first round asked for "the space it
sits in". Meanwhile the fit and release checks, which read `cavity_mm`, were
silent. The real defect, that the card sits below the mouth with no notch,
had to wait a round to be seen. `plan_repair._cavity_from_pockets` states the
cavity when:

- the function holds an article and states no cavity;
- every `[cut_pocket]` gives the same length, width and depth, which are
  along X, along Y and down Z, the part's own axes;
- the pocket can hold the article: its two smaller sizes at least the
  article's two smaller sizes.

Not in a box, whose cavity is its inside: a Pi case's 0.8 mm board recess is
not where the board goes. On that plan the gate's FIRST round now names the
real problem. Replayed over the logs, it fires on 6 runs, SD-card and USB
holders, and every cavity is right. `test_plan_repair` covers the fill, and
the different-pockets and box silences.

**Every rounded box says it (2026-10-13).** I counted the gate's finishing
objections over this series. 32 of the 127 logged objections were about
fillets, and 9 of those asked for outer-corner fillets on an `[enclosure]`
plan, which already rounds those corners. The sentence above was added only
when a fillet step was removed. Plans whose planner never wrote one
(20261012_151808, _155437) told the reviewer nothing, and it asked anyway.
`_box_rounding_said` now runs last in `repair` and states the box's own
rounding in every `[enclosure]` step that rounds its corners, at the radius
it builds, and in the intent's finishing line. A box stated square says
nothing. It runs last so that slots other repairs append (closure, body
names) stay together; the board layout also now strips a trailing period from
a body name it reads. `test_plan_repair` covers both cases.

## The spec's article goes into a plan that leaves it out — 2026-10-13

Of the gate objections since the last round of fixes, one asked for
bookkeeping the harness already had: 20261012_155437_2's SD-holder plan held
"a full-size SD card" with no `function.article_mm`, and the gate's reviewer
spent a round asking for "[32, 24, 2.1]", the spec's own article.
`article_into_plan` runs in `stage_plan` before `plan_repair`, so the repairs
that read the article (the cavity from pockets, the board layout) can use it.
It fills a missing `article_mm` from the spec's article. A plan that states
the article DIFFERENTLY is left alone, because that contradicts a stated fact,
and `_article_spec_findings` still refuses it. Replayed over the logs, it
fills 7 plans in 7 runs. `test_design_checks` covers the fill, the
different-article silence, and the real `stage_plan`.

## An enclosure closes every side the plan left out — 2026-10-13

20261012_155437's Pi 5 case listed -Z, +X, -Y and +Y under `closed_by` and left
-X out. The gate spent a round on "the Raspberry Pi 5 can leave by -X", though
`[enclosure]` builds a floor and four walls whatever the plan lists, and a port
opening in one does not let the board out.
`plan_repair._enclosure_closes_the_rest` runs after `_access_not_closed`. For
an enclosing plan built on an `[enclosure]` step, every direction other than
the access (and a `through` axis) that `closed_by` does not cover is listed as
closed by the box's floor or wall, naming the box's step. A plan with no box is
left to the gate. Replayed over the logs, it fills 2 plans, both Pi cases.
`test_plan_repair` covers both.

**The layout never shrinks a stated board (2026-10-13).** In the Pi 5 run
20261013_095457 the spec gave the board as 85 x 56 x 18. The plan copied it,
and `_board_case_layout` wrote the table's 17.6 over it. The gate then
refused the plan, with `_article_spec_findings` on one side and the reviewer
on the other: "declare it at the spec's size". The harness was overruling the
spec and failing itself for it. The layout now keeps the plan's own height
when it states the same footprint, within 1 mm, and something taller. On that
plan, `check_plan` then has no blocking finding. `test_plan_repair` covers
it.

## A lip the box never builds, and corners the box already rounded — 2026-10-13

20261012_231545's geometry review failed a correct Pi 5 case on two
objections and sent it into a 29-minute rebuild that never finished. Both
were answered by the plan, and nothing said so.

- **"Outer vertical edges lack the required R3 fillet."** The `[enclosure]`
  drew those corners at R3 into its footprint (`corner_r_mm`, default 3). The
  state lists fillet radii, and a rounded footprint is not a fillet, so the
  inspector read R0.2 and R0.3 and called the corners sharp.
  `refuted_issues` now answers an objection about the upright OUTSIDE corners
  being unfinished when the plan's box rounds them. An objection naming a
  different radius than the box drew still stands, as does one about an
  opening's edges, or one on a box drawn square.
- **"The signature 1 mm internal lip is missing."** It was never in the plan
  to build. The planner's signature promised a lip, and it wrote that
  sentence into the `[enclosure]` step's prose, closed with screws, which
  hangs no ring under the lid. `_signature_findings` passed it because the
  words were in a step. `_enclosure_lip_promise_findings` blocks a lip
  signature when every box is closed with something other than a lip and no
  step that really makes geometry names the lip. The rebuild had tried to
  fake the lip by cutting an 87 × 58 pocket into the lid's underside.

Both read the box's closure and corner radius from the step's own words
when `_enclosure_box` cannot read the whole box. This step sized the box by
parameter names ("external_length × external_width"), which leaves
`_enclosure_box` with no length.

**Swept before shipping.** Over every logged plan (186), the lip check fires
on 7: every plan of the two Pi 5 runs that carried the lip signature, and
nothing else. Over every logged inspection issue (180), the corner answer
fires on 1: the objection above. `test_design_checks` pins both, with the
runs' own text.

## Why the design gate rejects so many plans, and the rejections that were the harness's own — 2026-10-13

Asked why the system "hits so many errors", the logs answer that the errors a
user sees are mostly the design gate sending a plan back. Over every logged
gate review (170), 133 rejected the plan, 36 runs of 79 went all three rounds
to the cap, and even the FINAL round, told to approve unless the part would be
wrong or unusable, rejected 30 of 36. Of the 133 rejections, 37 carried a
measured finding and 96 rested on the reviewer's word alone. Both halves had
rejections the harness caused itself.

**Three readers for one closure.** `_enclosure_box` took the first word after
"closure" whatever it was, `_box_closure` accepted the slot and "screw
closure", and `_asked_closure_findings` accepted only the slot. Both
2026-10-12 Pi 5 runs (212825, 231545) wrote "Build base and lid with screw
closure: ... closure set to screws, screw=M3". The box reader read a closure
called "base", refused the whole box, and so `_board_case_layout` and every
check that measures the box went quiet on those plans. The screws check read
the closure as unstated and blocked all six such plans, each block a full
round spent asking for what the step already said. `design_checks.closure_said`
is now the one reader (slot, "set to", "is", "X closure", a screw size alone),
and `_enclosure_box` skips a value that is not one of the slot's choices, or a
size that does not read as a number ("lid with", "lid thickness"), and keeps
looking. That second half read the same case's 3 mm lid as the 2 mm default.
`plan_repair._closure_from_screw` writes a closure said in words as the slot,
so the builder is handed `closure=screws` too.

**Replayed before shipping.** Every logged plan (186) through `plan_repair` and
`check_plan`, at the parent commit and with the change: only the ten plans of
those two runs move at all, in their findings, their repair notes or their
step text. On them the closure finding is gone from every one, the board
layout now runs (posts, pilots, six port openings and the header slot from the
Pi 5's drawing, the repair behind the Pi 4 case that passed 92 of 92), and with
it the missing-cavity, missing-article, no-openings and no-standoffs findings
that layout answers. Blocking findings across all plans: 457 before, 447
after; no new finding appears anywhere.

**The gate never asked whether an objection was true.** The inspector after a
build has dropped objections its plan answers (`refuted_issues`) since the
Pi 4 run; the design gate did not. Its reviewer said "closed_by omits +Z" of
a plan whose access is +Z, which this harness never lets `closed_by` list
(`_access_not_closed` strips it, `_function_findings` blocks it), so obeying
is a loop with no exit, and 231545 asked twice. It said "does not set
closure=screws and screw=M3" of a box closed with screws at the slot's default
M3. And 6 of the 20 logged objections pairing finishing with a hinge asked for
the fillet AFTER the hinge, which `_finish_before_hinge` moves straight back,
while 7 asked for the opposite, twice within one run (20260912_142100,
20261002_071405). `refuted_issues` now also answers a claim that the plan
omits a `closed_by` direction it lists or that is its access, a `cavity_mm` or
`article_mm` it states, or a screws closure its box has; and an instruction to
finish after the `[hinge]`. Every branch needs the objection to say something
is MISSING (or, for the hinge, to put finishing after it and not before), so
an objection about a value stands. Both gates use it: `_design_gate_rounds`
weighs only the reviewer's own claims, never a measured finding, and a round
whose every objection is answered passes. The amendment review does the same.
Over every logged rejection's objections (269) against the plan as today's
repair leaves it, 14 are answered (6 of them the hinge order), every one
correctly on reading, and one round is left with nothing standing: it passes
instead of buying a replan.

**What is left, and is not the harness's.** The two findings still blocking
those Pi 5 plans are real, and the planner ignored each for every round: a lip
signature on a box closed with screws (7 plans; `[enclosure]` builds a lip OR
screws), and a `[counterbore]` re-drilling the lid's own holes (5 plans; the
box's `screw_head=counterbore` needs a 4 mm lid for M3, and the plan's was 3,
so the fix is a design change and is left to the gate). The other 255
reviewer objections are opinions about the design (finishing is the largest
share, 76 of 277 across all logs, most of it now repaired before review), and
the reviewer and the planner run on one model.

`test_design_checks` pins the reader with the logged step and the refutations
with the logged objections, `test_plan_repair` the slot and the corner
sentence below, and `test_design_gate` the gate's wiring. Each was broken on
purpose and its test failed.

**The corner sentence reads as a number.** `_box_rounding_said` wrote the
`corner_r_mm` slot's value as it read it, so the reviewer was told of
"3. mm" corners when the slot ended its sentence and of "corner_r_mm. mm"
ones when it named a parameter. It now writes the number.

## A phone case whose openings were measured from the phone, and whose lip overhung nothing — 20261013_154755

"Make a phone case for an iPhone 16." Research and requirements were right
(phone 71.6 x 147.6 x 7.8, case 75.6 x 151.6 x 12, 1.8 mm walls). Everything
after them was built on three faults, each general, none about phones.

1. **Positions in the wrong frame.** The spec listed every opening measured
   from the PHONE's bottom edge — screen `z_mm: 74`, volume buttons 84 and 64,
   camera 138 — on a case 12 mm thick. The prompt defined `z_mm` (height above
   the floor) and `along_mm` for a side wall and said nothing about a top or
   bottom face, nor that the case's own centre is the origin. The planner
   copied the numbers as offsets from that origin (`screen_opening_z = 74`),
   the 148 mm screen opening ran 0..148 on a face that ends at 75.8, and the
   lip built from the same parameter landed in the same wrong place: half the
   front was a flat slab, half open. The next batch failed on the volume
   button at Y = 84, 8.2 mm past the wall.
2. **A through window was never asked where it landed.** The kernel refused a
   BLIND pocket for hanging off its face ("cutting air") and let a
   `through='yes'` window do the same: it reported "removed 51%" and
   succeeded, and the builder carried on.
3. **A lip that overhangs nothing.** The plan declared `down: -Z` (how the
   case lies on a table) and a 0.5 mm lip as the retainer. With the mouth
   facing up, `needs_retainer` was false and the retainer was never read. The
   lip was a raised ring outside a screen opening as large as the cavity, so
   nothing stood over the phone's edge and it fell out of the front. The
   design reviewer passed it; its one objection was a `closed_by` bookkeeping
   entry.

**What changed, all general.**

- `design_checks.spec_opening_problems`: every opening in the spec is checked
  against the part's own size — height range within 0..height, place along
  the wall within the wall's length, place across a top/bottom face within the
  face. Carried by `spec_findings` (back to requirementsAgent once) and by
  `check_plan` (`_spec_position_findings`: do not copy those numbers). The
  prompt now defines the frame for every face, with a worked conversion, and a
  top/bottom opening takes `along_mm` and `across_mm`.
- `ops.face_pocket`: a through window with more than `HANG_SHARE` (30%) of its
  area past its face and reaching `HANG_REACH_MM` (5 mm) past the edge is
  refused, and the refusal names the nearest centre that lies on the face, the
  face's own centre and the face's extent. A notch that overshoots by a
  millimetre or two is still cut. Measured on the body, all coplanar faces
  counted, so a slot across a part whose top is two faces is not hung over.
  Fusion's template has no such guard (not verified live).
- `article.carried` (spec) and `function.mouth_mm` (plan). A carried article
  makes `needs_retainer` true whatever `down` says — declared, never inferred
  from the part's name. A retainer that names a lip must state `mouth_mm`, and
  the mouth must be smaller than the cavity by `MOUTH_OVERHANG_MM` (0.5 mm) on
  at least one edge. Only when a retainer is needed at all, so a gravity-held
  part that mentions a rim is untouched.

**The research stage stopped at the outline** (the cause the three fixes
above cannot reach). The run's research returned four facts: three sizes and
"the USB-C port is on the bottom edge". Nothing about the volume and action
buttons, the camera module, the speakers or the microphones, which are most of
what a case cuts. The requirements stage then wrote those positions from
nothing, and they were the numbers in the wrong frame. Why research stopped:
the device paragraph asked only "WHICH EDGE each connector is on" (no buttons,
no camera, no position, no size), the prompt said "one good page is a complete
answer", the pass had four turns, and nothing checked what came back against
what the part needs. What changed, all general:

- `research.DEVICE_FEATURE_CLASSES`: ports, controls, optics, audio, face.
  A part built round a device asks for every feature in each class, located
  (mm from a named edge or corner) and sized, with a second search for the
  cut-outs, buttons and camera and a pass of `MAX_RESEARCH_STEPS_DEVICE` (8)
  turns.
- `findings` carries `coverage`; `research.device_gaps` finds the classes with
  no fact and no "none"/"unstated" from the researcher, and the answer is held
  (`MAX_DEVICE_GAP_ROUNDS`, 2) until each is found or accounted for. Silence is
  not an answer, "unstated" is.
- An "unstated" class reaches every later stage as a NOT FOUND line in
  `research.render`, and the requirements prompt forbids guessing a device's
  openings: each carries `source` (research, user or assumed), the agent
  requests research for what is missing before assuming, and an `assumed`
  opening is announced to the user (`design_checks.assumed_openings`).

Not verified live: the new searches and the coverage round against the real
network. The unit tests drive the loop with a scripted researcher.

**Not fixed, and not the harness's:** the speaker and microphone hole sizes
are only as good as what a page states, and a lip that overhangs the article
needs a flexible wall or a second piece, which the plan has to choose.


## A case's openings are cut where the spec puts them, by the harness — 20261013_154755, second pass

The section above fixed what the spec says and what the kernel accepts. The
same run's BUILD log shows the cause it did not reach: every opening's place
was converted, by a model, from one frame to another, three times.

- The spec stated each opening as a wall, `along_mm` and `z_mm`.
- The planner restated it as prose over its own parameter names: step 13 cut
  the volume-up opening at "Z=volume_up_along, Y=volume_up_z on the -X face",
  which makes the spec's `z_mm` a Y.
- The builder turned that prose into `face_pocket`'s face word and world
  point. Across 45 logged builder entries (9 calls, 1,177 s) it used three
  frames. First it copied the parameters as they stood (Y = 84 on a wall
  ending at 75.8: "no material under (-37.80, 84.00, 0.00)"). Then it wrote
  its own sum (`Y_case = -73.8 + z_mm`), and that batch worked. Then it
  rewound for the half-open screen window and resent the first batch verbatim,
  which failed on the same button for the same reason. After that it named the
  screen's face "front", the screen's side of a phone but the -Y wall in
  `face_pocket`, which cut 8% of a 72 x 148 window into the bottom end. It was
  stopped with 4 of 19 steps standing.

Board cases never had this problem after `_board_case_layout`, because the
harness computes their coordinates itself (83 of 83, 92 of 92 live). Nothing
did the same for any other part with openings.

**What changed, all general:**

- `design_checks.spec_opening_place` reads a spec opening's whole place (face,
  `along_mm`, `z_mm` or `across_mm`, size, or `dia_mm` for a round one).
  `opening_pocket_args` turns it into `face_pocket` slots against a body's
  bounding box: the wall's plane, the box's centre plus `along_mm`, its bottom
  plus `z_mm`, size along the face's first axis first. It REFUSES an opening
  that does not fit on its face of that body instead of moving it. A part
  turned 90° from the spec, or a spec that is simply wrong, is not something
  arithmetic can settle.
- `plan_repair._spec_opening_layout` (`repair(plan, requirements)`, called from
  `stage_plan` only, never from an amendment) handles each `[face_pocket]`
  step that names exactly one spec opening in the spec's own words, on the
  spec's face, with a depth it can read. It rewrites the step to state the
  place in the spec's frame, marks it `HARNESS_PLACED`, and records it in
  `harness_actions` with the PLACE, not a world point. The article's name
  ("iPhone 16") does not count as a word to match. Two openings with one name
  go to their two steps in order. An opening on the access face of a part
  whose retainer is a lip takes the plan's `mouth_mm`. It refuses rather than
  guesses: a step naming several openings, a name matching none or two
  equally, a face the spec does not give that opening, no depth, an opening
  the declared envelope cannot hold, and any plan the board layout already
  laid out.
- `run_builder` runs each placed opening when the plan reaches it (the
  builder has built the step before, or anything after), against the body as
  it stands then: the one the step names, else the largest. Inside a batch it
  runs before the builder's next action, so an opening is cut in its place in
  the plan. A screen window cut after a lip ring is joined on that face starts
  on the ring and stops short of the wall. The builder's own call for a step
  the harness still owns is not run. A rolled-back batch puts its placed
  openings back in the queue. An opening the harness cannot place or cut is
  the builder's from then on, with the reason in its history, and a rewind
  gives it back to the harness.
- **The frame is pinned.** `z_mm` is the height of the centre above the part's
  OUTSIDE bottom. `along_mm` is positive toward +X on a ±Y wall and toward +Y
  on a ±X wall. `width_mm` runs along the wall (X on a top or bottom) and
  `height_mm` up it (Y). The prompt said "above the case's floor", and the
  board layout's spec correction wrote heights above the INSIDE floor
  (`center_z - wall`), so the same field meant two things. It now writes
  `center_z` (`[enclosure]` stands on z 0).
- **Half the openings were never checked.** `spec_opening_problems` read
  positions through `_number`, which is for sizes and returns None for zero
  and negatives. An opening at `along_mm: 0` or `-45`, or at `z_mm: 0`, was
  skipped, so this run's own USB-C at `z_mm 0`, hanging 3.5 mm below the case,
  passed, and the test written from this run said "3 of the 4". Positions now
  go through `_coord`.

Tested against the real kernel (`test_kernel_pipeline`): a phone case whose
builder sends one batch with the shell, its own USB-C pocket 30 mm off the
spec's place, and a microphone hole. The harness cuts the screen window,
USB-C, speaker, volume button and camera at the spec's places, the builder's
USB-C call never runs, and the walls are probed solid everywhere else.
Breaking the ownership rule fails the probe.

**Not verified:** a live run end to end, and the Fusion backend. The harness
renders the same `face_pocket` template either way, but no Fusion test drives
it. Matching is by words: a plan that names an opening differently from the
spec ("charge port" for "USB-C") leaves that step to the builder, exactly as
before.


## Three live iPhone 16 runs of the fixes, and what each one found — 20261013_181818, _183315, _185334

"Make a phone case for an iPhone 16", kernel backend, run from the branch
after the section above. Each run was stopped once it showed a general fault,
that fault was fixed, and the next run started from the fix. None of the three
is a finished part. What each one showed:

**Research lost what it had verified, in two places.** The lead's lookup
verified 147.6 x 71.6 x 7.8 before the run. The run's own research stage then
ASSIGNED its pass over it (`_apply_research`), while the request path had
always merged (`_merge_research`). And the device pass held its answer back for
the classes it left out (#323), the researcher then skipped, and the held answer
went with it. The spec was written from "no verified facts". Now the stage
merges into what the design already knows, and held findings stand when the pass
ends without better ones, with their missing classes recorded as unstated.

**A request was searched as a paragraph.** "Please provide the iPhone 16's
overall length, width, and thickness ..." (60 words) went to the engine as
typed, and the first result was Wikipedia's article on "Please".
`clean_query` handled only questions. A request is now searched as its first
clause, without the asking words or the asides, with a trailing subject ("...
on the iPhone 16") moved to the front, at most `QUERY_MAX_WORDS` (12) words.

**The one document that places every opening was unreadable.** Apple publishes
a dimensional drawing of every iPhone, iPad and Watch for accessory makers.
The iPhone 16's was fetched in the first run and reported as "only page
numbers". Its labels are in a CID font (`/Identity-H`) inside form XObjects, and
`pdf_text` read every string as Latin-1. It now decodes a font's `/ToUnicode`
CMap (bfchar and bfrange) for the strings shown in that font. A drawing that
shows each word as its own text object is regrouped so each label sits on one
line with its value ("PRODUCT LENGTH 147.64", "DISPLAY ACTIVE AREA 65.08").
`_pdf_source` drops lines over `PDF_PROSE_MAX_CHARS` (600) that state no
measurement, which removed a 5,000-character licence paragraph that had filled
most of the page budget. And the pass now reads the maker's drawing BEFORE it
searches (`research.maker_drawings`): the address follows from the product's
name, checked live for ten iPhones from the SE (3rd generation) to the 17 and
Air, and for two iPads. The searches had found it once in three runs. Run
three verified **24 facts** from it, where the runs before verified 0 to 4.
The button positions are still drawn as dimension chains with no label, which
text extraction cannot attribute.

**No `article`, no screen.** Both of the first two specs wrote `article: null`,
so #323's carried article, retainer and lip never applied. Neither listed a
screen, so both plans closed the phone in a box with a 5 mm hole over the
display. `article_from_research` now records a case's named device as its
carried article from verified sizes. `screen_opening` gives a case round a device
used through its face (`_SCREEN_DEVICE`) a +Z opening of the device's footprint
less `SCREEN_LIP_MM` (1.5) a side, and drops the +Z holes it already opens. It
also resizes a screen opening listed at the device's full size, which holds
nothing in: run three listed 71.63 x 147.64, turned across the case. The
requirements prompt now says which way a phone lies: back down, face +Z, its
bottom (the port) at -X, its left edge +Y.

**The planner moved the openings it had been handed.** A replan copied the
laid-out steps as text, rewrote two of their faces ("rear camera ... face -Y"
for the spec's -Z), and returned no `harness_actions`. The steps still said the
harness placed them, nothing did, and the builder cut them on the wrong faces
and rolled back three batches. A step that claims harness placement with no
action is now matched by name alone and written again from the spec. One that
matches nothing loses the claim, so it never tells the builder something
builds it.

**A plan the spec names nothing in.** Run two's planner wrote "cut a
rectangular opening size usb_w x usb_h, centered at (along_mm=0, z_mm=5.9)":
the spec's face and place, and none of its words. Such a step now matches the
one opening on that face whose two numbers it states (`_states_place`).

**The frame was not held between the spec and the plan.**
`spec_opening_problems` measured every wall against the part's longest side, so
a swapped spec passed. Now a ±X wall is measured against Y, a ±Y wall against X,
and a top or bottom opening's width against X and its height against Y. A side
wall placed with `across_mm` is told to use `z_mm`, and `diameter_mm` is read
like `dia_mm`. `_spec_frame_findings` blocks a plan whose envelope is the spec's
three sizes in another order. Run three's plan stood the case on its end
(74.63 x 10.81 x 150.64 for a 150.64 x 74.63 x 10.81 spec), which put every
opening on the wrong wall.

What did work live: the spec arrived in the frame the section above defines
(positions from the centre, `z_mm` at mid-phone). Matching by place handed run
two's openings to the harness, and the gate's measured checks caught each plan
that could not hold the phone.


## The fourth run's build, where the harness first cut a phone's openings — 20261013_191526

The first run with every fix above reached the build. Research verified 13 of
16 facts from Apple's drawing. The spec was in the case's frame: X along 151.6,
the screen opening on +Z at Apple's display active area (141.09 x 65.08, a lip
of 3.3 a side), USB-C, speaker and mic on the -X end. The frame check turned
back a plan that had stood the case on its end. In the build the harness cut
five of its seven placed openings, in the spec's places, on the part as the
kernel built it. Four faults remained, all general:

- **The builder cut the harness's screen window itself**, filed under the
  lip's step, from a frame of its own: rolled back twice. The ownership test
  read only the step label. `_harness_twin` now recognises a builder
  `face_pocket` with the face and size of an opening the harness still owns,
  whatever its label, and runs the harness's at that moment instead.
- **A camera hole took the mouth's size.** The plan's access was the open back,
  where the camera is, and "an opening on the access face takes `mouth_mm`"
  inflated a 10 mm hole into a 140 mm window that fitted nowhere. Only an
  opening at least half the mouth's area is the mouth.
- **Four buttons stacked at one spot.** The spec guessed the side buttons at
  one `along_mm`, 4 mm tall at 2 mm steps. They merged into one slot, and the
  lowest ran into the floor and opened nothing. `spec_opening_problems` now
  reports two openings on one face that overlap.
- **The access listed as closed, two gate rounds running.** "+Z": "the opening
  for phone insertion; retained by the internal lip". `_access_not_closed`
  repaired only an entry naming a lid, or one starting with "none" or "open".
  An entry that describes the way in (`_ACCESS_ENTRY`) and names no wall is now
  dropped, because what holds the article there is the retainer.


## Two runs lost at the spec, by the harness's own rules — 20261013_195630, _200602

**An empty answer replaced two held ones.** 20261013_195630's device pass read
Apple's drawing, was held twice for its ports, and then answered with no facts
at all. That answer was accepted, because the rounds were spent, and the held
ones were discarded: 0 verified, and the spec stage stopped to ask the user for
every position. Each answer is now merged into the one held before it, so a
fact already reported stands unless the new answer reports it again.

**The overlap check sent back a good spec, and the re-ask was worse.**
20261013_200602's first spec was right: its frame, every opening described,
positions in the case's frame. Its one finding was the front camera "overlapping"
the screen opening it sits inside. The re-ask swapped the case's axes, dropped
every opening's name and the buttons, and put an opening 129.7 mm up a 12 mm
wall, and that was the spec built from. Three changes:

- The overlap check ignores an opening wholly inside another, and one less
  than a tenth the size of the window it clips: a window opens a hole inside
  it, and a pinhole on its edge only notches it. Two openings of comparable
  size in one place, stacked buttons or a grille under a port, are still
  reported.
- `stage_requirements` keeps the spec with the fewest findings: a revision with
  more than the spec it answered is not kept.
- An opening's name is read from `for`, then `name`, then the head of its
  `description` (`_opening_name`). That spec wrote only descriptions, and every
  opening was announced as "opening".

**A gate finding no plan could pass.** `_spec_position_findings` was blocking
on the SPEC alone, and the planner cannot change the spec, so with one bad
opening left after the re-ask every plan was rejected. It now blocks a plan that
states one of the spec's impossible numbers, as its own text says ("Do not copy
those numbers"), and is a note on a plan that does not.


## An unmarked plan, buttons 0.45 mm across, a camera on the screen side — 20261013_203643

The seventh run had the best spec and plan yet: 9 of 18 facts verified in the
stage and 15 more in a lookup, the screen opening given its lip by the harness,
the access repair firing, and the frame check turning back a plan built on its
side. Three faults remained:

- **No markers.** The last plan wrote every step as prose ("Cut the USB-C
  opening: on the -X face ... centered at (along_mm=0.0, z_mm=4.2)"), and the
  layout read only `[face_pocket]` steps, so every opening went to the builder
  again. An unmarked step that cuts on a named face (`_UNMARKED_CUT` and a face)
  now counts. It still has to match a spec opening by name or by place, and the
  harness's rewrite gives it its marker.
- **Buttons 0.45 x 0.45 mm.** Apple's drawing says "SIDE BUTTON 0.45", how far
  the button stands proud, and the spec read it as the size.
  `spec_opening_problems` now reports any opening under `SPEC_OPENING_MIN_MM`
  (1.0) across.
- **The rear camera, flash and rear microphone on +Z,** the screen side, where
  the screen window swallowed them. `screen_opening` moves an opening named
  rear, back or flash from +Z to -Z instead of dropping it.


## The first iPhone 16 case finished end to end — 20261013_212729

The ninth run completed: 18 facts verified, the spec's screen opening given
its lip, the harness taking every spec opening in each plan, a build that cut
all 8 of 8 on its first pass, a rewind by the critic whose openings the harness
cut again, inspection passed on the second look (an outer fillet the first
build left off), TPU, finished. The part is an open tray with a lipped screen
opening, side buttons, a finger notch, and openings at the bottom end and in
the back. What was wrong with it was in the spec, and three faults stayed:

- **Features on faces the device has none on.** The spec put the USB-C and
  speakers on -Z (the back) and the rear camera on the -X end, and the harness
  cut them faithfully there. `_device_face_findings` (in `spec_findings`)
  reports, for a case round a screened device, a connector anywhere but the ±X
  ends, a button off the ±Y sides, and a rear camera or flash off -Z.
- **A depth taken from copied text.** A replan wrote `depth_mm=11.91` (the whole
  case) into its copies of the laid-out steps, and three openings went through
  both walls on the rebuild. A depth thicker than every wall the plan declares
  is now the wall on that face's axis (`_wall_for`: `wall_z` for ±Z, `wall_xy`
  for a side).
- **An unreadable answer took the held findings with it** (20261013_223041,
  the run after). The device pass held its findings for two classes, then the
  researcher answered unreadably twice. The `PipelineError` reached the stage's
  catch-all, and the run went on with no research at all. Held findings now
  stand when the next answer cannot be read.
- **Seven of ten rejected facts were one slip.** "product width = 71.63" with
  `value_mm` 71630. A `value_mm` off by exactly 10 or 1000 from the number in its
  own value, where the quote states that number, is mended to it
  (`research._unit_slip`) and noted.

Not fixed: the button positions on Apple's drawing are dimension chains with no
label. Text extraction cannot say which chain belongs to which button, so they
are still estimated and announced as such.


## Why a phone case came out a sharp brick with its holes in the wrong places — 2026-10-14

**Removed 2026-10-24 (OBJECT_TOOLS.md step 2).** `[fitted_case]`, its `plan_repair` repairs (`_fitted_case_from_article`, `_mouth_of_fitted_case`, `_lip_is_the_retainer`, `_finished_by_fitted_case`) and its gate checks (`_fitted_case_findings`, the cavity and release-exemption branches that read it) no longer exist. The text below is the record of why they were written and what the live runs found; the faults under *Openings* and the corner-radius check are not specific to it and stay.

Five logged iPhone 16 cases (20261013_154755 to 20261014_174328), one of them
finished, all with the same two faults the user saw: the edges were not
rounded, and the openings were the wrong size and in the wrong place. Neither
was about phones. Each was a general fault that any case round an article
would meet.

**Edges.** Every plan composed the case from square blocks: an outer block, an
inner block cut from it, two more blocks for a lip, and a join. Nothing
derived the concentric inside radius that lets the outside be rounded. Rounding
the outside of a box round a square cavity thins the wall at the corner (R6 on
a 2 mm wall leaves 0.34 mm, and R8 breaks through), so the outside stayed
square (`corner_r_mm: 0.0` in 20261013_212729's recipe). The finishing pass that
was meant to make up for it was R0.5 on the vertical edges of a 152 x 76 mm
part. The analysis passed it as "filleted". The finishing check asks only
whether there IS a fillet, and EDGE_TREATMENT's "R = 0.05-0.12 x the shorter
side, never below R2" was measured nowhere.

- `[fitted_case]` (`fusion_actions.fitted_case_layout`) is the case in one
  step, derived from the article: the cavity is the article plus the clearance,
  with corners at the article's radius plus the clearance. The outside is one
  wall further out with its corner one wall larger, so the wall is the same all
  the way round. A rim one wall thick sits over the article, with a mouth
  `lip_mm` smaller than the cavity, and the top and bottom loops are broken
  under the wall. It is a macro of `extrude_rectangle` and `fillet_edges`, so
  both backends run it. The mouth is cut before the wider cavity, so neither
  cut is a closed void. On the real kernel, a phone's case builds as one body,
  152 x 76 x 12, solid mid-wall at the corner diagonal with air a wall in, and
  solid rim over air under the lip (`test_kernel`).
- `_fitted_case_findings` sends a plan back to it when the spec's one article
  is carried in a case, sleeve or cover and nothing builds it with
  `[fitted_case]` or `[enclosure]`. Each of the 36 logged phone-case plans was
  of that kind.
- The gate learned what the step builds: it is the finishing pass
  (`_step_findings`), its cavity is the one `cavity_mm` has to match, and a
  lip up to `FITTED_SNAP_LIP_MM` is peeled back to take the article out, not a
  pocket that needs a finger notch. That notch is what 20261013_212729's planner
  added to satisfy the release check: a hole in the side for nothing.
- `plan_repair._mouth_of_fitted_case` drops the screen pocket the mouth already
  is, which would otherwise cut air and stall the build.
  `_fitted_case_from_article` gives the step the spec's article sizes and corner
  radius where it leaves them out.
- `_corner_radius_findings`: on a part whose first body is an
  `[extrude_rectangle]`, the largest radius any block draws into its corners or
  any corner fillet puts on them is held to R2 when the part is 40 mm across or
  more, and advised up to 0.05 x the shorter side. Replayed over the 239 logged
  plans it fires on 100 and blocks 69, in 36 runs. All of them are boxes and
  cases composed from blocks with R0.5-R1 corners on parts 60-80 mm across.
  Plans built with `[enclosure]` or `[fitted_case]` are silent.

**Openings.** Three faults, each upstream of the build:

- *A model converted every position between frames.* The requirements prompt
  asked it to turn "18 mm from the top and 17 from the left of the back" into a
  case face, a signed offset from the case's centre, and a height above its
  outside bottom. The prompt said how, the gate measured it, and it still put
  the USB-C on the back, the camera on a side wall, and the USB-C and a speaker
  on one spot. An opening for a feature of the article is now placed ON THE
  ARTICLE (`on`, `from_mm`, `seen_from`, `size_mm`), the way a datasheet does,
  and `design_checks.place_on_article` puts it on the case by arithmetic
  (`ARTICLE_SIDES`). It runs on every requirements answer before the spec is
  judged, and again once the article is recorded and the spec is final. A side
  the article does not have, or a distance past its edge, blocks the spec.
- *Research filed another feature's figure.* "USB-C port center position =
  35.81, 12.45" was VERIFIED on "BOTTOM MIC 2 35.81 12.45": the number was in
  the quote, and the quote was about a microphone. A claimed place whose quote
  names nothing of what it is the place of is now UNSUPPORTED
  (`research._about_something_else`, with synonyms such as port/connector and
  button/rocker).
- *Sizes were guesses at the feature's bare size.* 6 x 6 for a camera module
  four times that size, 4 x 4 for a 26 mm volume rocker. `DEVICE_FEATURE_OPENINGS`
  gives the requirements stage a margin per kind of feature, and a fallback at
  the large end of real devices.

**The first live run of the fixes (20261014_183617, kernel backend)** placed
every opening on the face the phone has it on: camera on the back, buttons on
the left side, USB-C and grilles on the bottom end. The first plan composed
blocks and was sent back to `[fitted_case]`, and the replan used it. The
harness cut all seven openings, and the part was a rounded, lipped case. It
found four more faults, each fixed and then tested:

- *The gate misread a slot named in prose.* "Using the phone dimensions,
  corner radius, clearance, wall thickness, and lip", with a `clearance`
  parameter of 0.25, was read as the 0.2 default, and a right `cavity_mm` was
  blocked. `_fitted_case_from_article` now writes the one parameter whose name
  carries a slot's word into the step as that slot, so the builder and the
  gate read the same case.
- *Finishing over edges the case already rounded.* "All exterior vertical
  edges R2" and "the inner edges of the screen opening R2" cost the builder
  six turns of failed fillets. `_finished_by_fitted_case` removes such a pass,
  and keeps one over an opening's edges.
- *Guessed points instead of covered regions.* With no position found, the
  spec centred a 13 mm camera opening on the back and put the volume buttons
  25 mm from each end. `DEVICE_FEATURE_OPENINGS` now says to cover where a
  feature can be on devices of its kind, with a phone's regions given.
- *A 2 mm corner radius for a phone.* The table now has a corner-radius
  fallback per kind.

**The second live run (20261014_190553)** wrote its openings on the article
from the fallback regions: a 38 mm camera opening in the back's top-left
corner, a 30 mm volume slot and the side button in the upper half of their
sides, and grilles along the bottom end. It found two more faults:

- *The case step was taken for the screen opening.* The replan's
  `[fitted_case]` described "a retaining lip over the +Z face (screen
  opening)". `_spec_opening_layout` takes a body-maker step that names a face
  and an opening as a mismarked cut, and it rewrote the case as a pocket, so
  the plan lost its case. A case action (`_CASE_ACTIONS`) is never an opening.
- *A position given from both ends.* The camera was "29 from the top" and
  "118.6 from the bottom" of a 147.6 mm phone. That agrees, but nothing checked
  that it did. Two distances that do not add up to the article are now a
  problem for the spec.

**The third (20261014_192223)** lost a good spec to its own frame. The
case was sized "height 152.24, width 76.23, thickness 12.41", which is how a
phone's size is quoted, with height as its length. Read in the part's frame,
where height is Z, the case stood 152 tall: the buttons went 78 mm up its wall,
the spec was sent back as wrong, and the re-ask came back worse (the article on
end, no longer carried). When openings are placed on the article, the case
lies as its article does, so `place_on_article` now takes three sizes that each
hold the article's, sorted alike, as the case's length, width and thickness.

**The fourth (20261014_194041)** wrote `"on": "+Y"`, a case face, for a
button. That is one side of the article as it lies, so `_article_side` reads
it as that side rather than sending the spec back. Its sizes ignored the table
it is shown: buttons 2.5 x 2.5, the camera 12 x 12, the grilles 2 x 2. An
opening the spec ESTIMATED (not from the user or research) is now grown, about
its centre, to the least size for its kind (`ESTIMATED_OPENING_MIN_MM`, and a
rear camera at `ESTIMATED_CAMERA_SHARE` of the article's width, at most
`ESTIMATED_CAMERA_MAX_MM`). The spec's own size is kept in `estimated_mm`.
Growth that would overlap another opening is undone: the harness makes no
fault the spec did not have.

**The sixth (20261014_202310)** built the case: the article's R10 corners
carried through concentrically, with rounded edges, a lip over the screen, and
a 35 mm camera opening in the corner of the back beside the flash. It did not
finish. Three more faults, each fixed and tested, ran it into a builder loop:

- *Distances that were offsets.* Volume down was at `"top": -15.2`, and every
  button was at `"front": 0`: an offset from the centre, and "centred", written
  as distances. A negative distance, or 0 from an edge across the opening's own
  side, is now reported as exactly that, so the re-ask can correct it.
- *A plan restating an opening on another face.* The replan put the side
  button on +Y and the volume buttons on -Y, each the opposite of the spec.
  `_spec_opening_layout` left a step whose face disagreed to the builder, which
  cut it where the step said. A step that names one opening, by a name no other
  opening shares, is now placed where the spec puts it.
- *"retainer: none" on a fitted case.* That cost three replans.
  `_lip_is_the_retainer` names the case's lip.

The planner composed blocks on its first plan in the first two runs, and the
gate sent it back each time. The base-body step of its build order now points at
`[fitted_case]` too.

Every new guard was mutation-checked by breaking it on purpose and seeing
`test_fitted_case`, `test_plan_repair` or `test_kernel` fail.

Not verified live: a run of every fix end to end. The six runs above each
stopped, or were stopped, on a fault that was then fixed.

Not verified: `[fitted_case]` on Fusion. Its pieces are Fusion's own
`extrude_rectangle` and `fillet_edges`, but Fusion's `top` edge pick on a rim
with a mouth has never run.
