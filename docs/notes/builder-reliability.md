# Intuition CAD design notes — builder-reliability

Moved verbatim out of the root `CLAUDE.md`, which is loaded into every session. Read only the section you are touching; `CLAUDE.md` has the index.

> **Removed 2026-10-23 (OBJECT_TOOLS.md, step 1).** The sections below that describe `plan_repair._board_case_layout` (a known board's posts, pilots, port openings and header slot laid out by the harness), `plan_repair._spec_opening_layout` and `design_checks.opening_pocket_args` (the spec's openings cut by the harness), the pipeline's `harness_actions` path (`_run_harness_actions`, `_harness_owns`, `_harness_twin`), `design_checks.board_case_note`, `_board_case_box_findings` and `spec_openings_from_layout` describe code that no longer exists. They are left as written, as the history of why those were built; the planner and builder now write and cut those steps themselves.

Sections in this file:
- Builder reliability
- One run, thirteen causes — 20261002_145745, "make a case for a pi5"
- Materials: a name from a list, then one fixed script — 20261007_232546
- A JSON slip with one reading is mended, not sent back to the model — 2026-10-10
- A stalled build that left nothing is not reviewed — 2026-10-10
- A rewind that empties the design is refused once — 2026-10-10
- A failure that is only "it is already there" is counted built — 2026-10-10
- A finishing step refused twice is set aside at once — 20261012_032709
- The summary claimed a lid that was never built — 20261008_144235
- A step that will not build is set aside, not the build — 20261008_144235
- The harness's laid-out steps find the box's real bodies — 2026-10-12
- A rewind hands the laid-out steps back to the harness — 2026-10-12
- The same failed call on the same design is refused, however long ago — 20261013_154755


## Builder reliability

The build loop, not the design reasoning, is what makes runs fail to finish.
One observed build spent 8 of 13 steps flailing and never reached the
inspector at all. Two guards, both with tests:

- **Nothing in the system knew how to give up, and that is why runs never
  ended.** The builder's only exits were `done` and the 40-step cap, so an
  operation that simply could not be made to work consumed every remaining
  step: across the 18 logged geometry builds, **7 ended on 5 or more
  consecutive failed scripts**, with dead tails of 19, 15, 12, 10, 7, 5 and 4.
  Then the review loop restarted the builder with a **fresh full cap** however
  badly the last attempt had gone — `20260726_192528`, the one run that has
  ever reached `analysisAgent`, ran 39 steps into the cap, was critiqued, and
  immediately started a second builder for 8 more before the user abandoned it.
  Worst case was 6 builders × 40 = **240 agent calls for one phase**, which at
  the measured 60–1000 s a call is days. Three fixes, and the order matters
  because the first is what made the other two necessary:
  - **`_retry_block` was silenced by its own advice.** It keyed off
    `steps[-1]`, and a `get_state` step is recorded `status: "success"` — so
    the entire block, escalation included, vanished on any step following one.
    Its escalation text says *"call get_state and read what actually exists"*,
    so taking the advice removed the advice. `20260728_224517` ran
    fail → get_state → fail → get_state → fail with the identical
    `'Point3D' object is not callable` **four times** and was never once told
    it was repeating itself. It now judges on the last **script**
    (`_scripts()`), which is also why a `get_state` cannot launder a failure
    streak in `_stall_reason`. **Anything else reading "the last step" inside
    this block has the same bug** — `explain_fusion_error` arrived on `steps[-1]`
    and silently inherited it, since a `get_state` step carries neither `error`
    nor `script`, so the new translation would have gone quiet in precisely the
    loop it was written for. Use `scripts[-1]` here, always.
  - **`_stall_reason` stops a build that has stopped getting anywhere**, with
    `ended="stalled"` — deliberately distinct from `"cap"`, because a capped
    build was still working when the budget ran out whereas a stalled one will
    stall again. Both thresholds are **measured, not chosen**, each set one
    above the worst case a real build ever *recovered* from:
    `STALL_CONSECUTIVE_FAILURES = 5` (longest recovered run: 4) and
    `STALL_REPEATED_ERROR = 4` (most repeats recovered from: 2; every build
    that reached 4 never got that operation working at all). The second exists
    because a build that alternates a failing operation with successful ones
    never runs up a streak. Checked **before** the agent call, not after the
    step — the call is the thing that costs 60–1000 s.
  - **`_stall_reason` also stops a build that never fails and never builds.**
    Both thresholds above count **failures**, and a builder that only calls
    `get_state`, or only asks questions, has failed nothing — both are recorded
    `status: "success"`, which is the same reading `_scripts()` exists to
    prevent. Measured: a builder answering `get_state` every turn and one
    answering `pause` every turn each ran the **full 40-step cap** — forty agent
    calls at 60–1000 s, no script sent, the geometry untouched, and in the pause
    case forty consecutive questions put to the user. `STALL_IDLE_STEPS` is
    `MAX_PAUSE_ROUNDS`, which is not a new number but the cap every *other*
    stage already had: `run_stage_with_pause` enforces it and the builder loop,
    which handles `pause` inline, never did. Widened to cover `get_state` for
    the reason that makes it safe — two `get_state` calls with no script between
    them return the **same** state, so after the first there is nothing new to
    read. Reading the state between every script stays free, which matters more
    than the catch: the builder is *told* to verify its work, and a guard that
    punished it would fight the prompt. `_idle_block` carries the warning one
    step ahead, because `_retry_block` structurally cannot — it returns `""`
    unless the last **script** failed, and a builder that has only called
    `get_state` has no last script at all.
  - **`_stall_reason` also stops a build whose scripts SUCCEED and build
    nothing**, which the three tests above are blind to for the same reason
    twice over: `_idle_steps` breaks on any `run_script` at all, and both
    failure counters return `""` the moment there are no failures. So a builder
    sending scripts that run clean and touch nothing reads as healthy to every
    guard written before this one, and spends the whole 40-step cap.
    It is the shape this file already calls the dangerous one. Run
    `20260728_180258` sent
    `if f.boundingBox.minPoint.z < body.boundingBox.minPoint.z`, which **can
    never be true** — no face of the body lies below the body — so the guarded
    feature was skipped, "No bottom face found" was printed, and the script
    exited 0. Not an error; a silent no-op reporting success.
    The measurement is Fusion's own timeline length, which the state already
    carries and the TUI's `+N −M` counter already reads. `llm.timeline_len()`
    returns **`None`** rather than 0 when the state cannot say, and
    `_no_progress_scripts` degrades to silence on a missing length at either
    end — "nothing measured this script" must never be read as "this script
    built nothing", or a guard meant to save 35 steps stops a good build on
    absent data. `get_state` steps are skipped rather than breaking the run,
    the same laundering `_scripts()` exists to prevent for failures, and a
    script that *shortens* the timeline counts as progress, because a cut or a
    combine legitimately does. `_no_progress_block` carries the warning one
    step ahead — neither `_retry_block` (nothing failed) nor `_idle_block`
    (every step ran a script) can — and names the never-true guard as the
    cause, since "your script did nothing" is not actionable and "your `if`
    never fired" is.
    **`STALL_NO_PROGRESS_SCRIPTS` HAS now been re-derived against the
    record, and the derivation supports leaving it exactly where it is.**
    It used to say it was the one threshold here that was not measured,
    because the logs are gitignored and were unavailable when it landed.
    They were read on 2026-08-20: 93 run directories, of which 44 hold
    step subdirectories at all (the other 49 are `revise.py` fast-edit
    artifacts, which run no builder) and **27 reached a builder phase**.
    Walking every `run_script` step in those and counting consecutive
    successes over a timeline length that did not grow:

    | | |
    |---|---|
    | no-progress streaks found | **9** |
    | longest streak | **3** |
    | longest a build RECOVERED from | **3** |
    | streaks that ended the build | **0** |

    Two things follow, and the second matters more. By the sibling rule —
    one above the worst case a build ever recovered from, which is how
    `STALL_CONSECUTIVE_FAILURES` (5, worst recovered 4) and
    `STALL_REPEATED_ERROR` (4, most repeats recovered from 2) were set —
    the floor is **4**, and the standing value of 5 clears it. And
    **zero dead-ends means the record does not contain the failure this
    guard exists to catch**: no logged build has ever died in a
    no-progress streak. That is a reason to leave the threshold loose,
    not to tighten it to the derived floor, and it is the same tiering
    rule this file applies to a blocking check — a threshold with no
    observed failure behind it spends the budget on a hypothesis.
    So it stays defined as `STALL_CONSECUTIVE_FAILURES` and remains
    deliberately no tighter than the failure threshold: a script that
    runs clean is weaker evidence of trouble than one that raises, and
    this file's own advice to prefer a read-only introspection probe over
    a guess sanctions short runs of scripts that build nothing on
    purpose. Re-derive it if a run ever does die this way.
    One thing to know if you touch `tests/test_pipeline_flow.py`: its fake
    Fusion returned a **fixed** timeline for every successful script, which
    under this guard is a stalled build by definition — so three cases
    testing other budgets stopped at 5 steps until the fake was made to grow
    the timeline the way real Fusion does. The no-progress case has its own
    fake that holds still on purpose.
    **The materials phase is not a stall.** Applying a material or an
    appearance adds no timeline entry and the state export carries no
    material, so every CORRECT materials build is a run of clean scripts over
    a still timeline — and 12 of the 13 logged materials phases ended
    `materials stalled ... 5 scripts in a row succeeded without changing the
    timeline`. `run_builder` now passes a `None` baseline for that phase,
    which switches the no-progress test and its warning off; the idle and
    failure guards still run, and `MAX_PHASE_BUILDER_STEPS` still bounds it.
    **Passing `None` alone did NOT work, and the docstrings said it did**:
    `_no_progress_scripts` skipped only the FIRST comparison, so scripts 2..N
    still compared with each other and a six-script build stalled anyway. The
    unit check "a baseline that could not be read never stalls" used exactly
    `STALL_NO_PROGRESS_SCRIPTS` steps — one short of what the bug needed — so
    it passed vacuously. A `None` baseline now returns 0 outright. Replayed
    read-only over the step logs: 14 materials build attempts, 10 stopped by
    the old guard, 0 by the new one, and no idle or failure guard fires on any
    of them instead. `test_pipeline_flow` drives the real `run_builder` with
    the same decisions and the same frozen Fusion twice: as materials it must
    reach `done`, as geometry it must still stall. Three mutations fail it:
    the phase check removed, the `None` short-circuit removed, and `None`
    passed for every phase.
  - **`MAX_PHASE_BUILDER_STEPS` bounds the phase, not just one build.** Every
    attempt draws on one budget, and when it is gone — or when a build stalled
    — the loop hands back to the user instead of starting another builder. A
    stalled build must never be handed a critique and run again: the critique
    cannot help, because the problem was never the design.
  - **A rebuild that ran no scripts stops the review loop.** Both guards above
    count **steps**, and that leaves a hole they cannot see: a builder that
    answers a critique with two `get_state` calls and `done` spends steps
    without touching the geometry, and one that calls `done` immediately spends
    **none at all** — so `MAX_PHASE_BUILDER_STEPS` never decrements and the
    loop runs its full `MAX_REVIEW_ITERATIONS` rounds over a byte-for-byte
    identical part, at three agent calls a round. This is the review loop's
    `_plan_substance`: the design gate stopped paying for replans that changed
    nothing and nothing did the same for rebuilds. `scripts_run == 0` is the
    test, because only a `run_script` can move the geometry, and it is exact
    rather than a heuristic — no scripts means the next verdict is already
    known. Deliberately **not** applied to the first build: a zero-script
    attempt there is bad but is not evidence that the next one fails too, since
    that attempt had no critique to work from and the one after it does. The
    test pins both halves — 5 reviews become 2, and the first build must still
    be allowed its rebuild.
  - **A failed geometry review only buys a rebuild when something is
    measured.** `_rebuild_warranted` lets the loop critique and rebuild only
    when `check_geometry` holds a blocking finding on the part as built. An
    inspector issue alone, however many numbers it quotes, no longer buys one
    (it used to, when it cited "a number with a unit" or a state field by
    name; 20261011_070636's wrong "20.0 mm instead of 22.0 mm" bought a
    rebuild that would have made a correct part 24 mm). Otherwise the part is
    accepted with a note, since a rebuild costs a critique and a builder phase
    to answer an opinion of a render. The materials review is not gated. The review count
    is checked after the stall, clock, budget and zero-script guards, so the
    user is told the guard's reason when both fire. `MAX_REVIEW_ITERATIONS`
    is 2: one rebuild.

  The payoff is not only saved time. **Stopping early is what finally lets a
  run reach the inspector** — the stage CLAUDE.md records as having been
  reached exactly once in 58 runs sits directly downstream of the builder
  ending, so a builder that never ends is the reason nothing below it ever ran.

  A guard that only cuts the flailing off would still hand the reviewer a build
  that ended mid-sentence, so the agent half matters too: `_retry_block` warns
  one attempt before the stop, and `geometryAgent` rule 10 / `materialsAgent`
  rule 5 give the builder a **sanctioned exit** it did not have. Its
  instructions correctly push it to retry (*"never abandon the pass"*, *"fix it
  and re-check instead of calling done"*) and had no terminal case at all, so
  flailing was the only behaviour they described. It is now told to build
  everything else first, try the failing operation one *different* way, then
  call `done` **naming** what beat it — a result the reviewer can act on. Rule
  7's fillet ladder (reduce the radius, select fewer edges) is untouched and
  still load-bearing; rule 10 is only what happens when the ladder runs out.

- **The state block never said WHEN it was captured, so the only way to find
  out cost an agent call.** `run_script` returns the full post-script state and
  `run_builder` stores it into `ctx.state_text`, so the `CURRENT FUSION STATE`
  section of the next prompt is *always* post-script — but the heading said
  only "CURRENT FUSION STATE", which is a fact about the section and not about
  the design. A builder with no way to tell a fresh state from a stale one
  spends 60–1000 s on `get_state` to check, and the record is full of it:
  `20260728_224517` ran fail → get_state → fail → get_state → fail with the
  same error four times, and a builder answering `get_state` every turn ran the
  **full 40-step cap** with no script sent. `_state_block` stamps the section
  with the step whose script produced it, whether that script succeeded or
  failed, and states outright that a `get_state` now would return exactly the
  text below. This is AgenticRAG's own deployment finding turned on the state —
  it reports that **line-numbered previews**, which tell the model where in the
  artifact it is, are what stopped it re-fetching — and it is cheaper here than
  there, because the answer is already in `steps` and costs one line of prompt
  and no call at all. Keyed on the last **run_script**, never the last step: a
  read cannot claim to have moved the state, and keying it on `steps[-1]` is
  the identical bug `_retry_block` already had (see `_scripts()` above).
  **Deliberately a statement of fact, not an instruction.** The builder is told
  elsewhere to verify its work, and the rule for `_idle_block` is that a guard
  which punished reading would fight the prompt; this removes the *reason* to
  re-read rather than forbidding it, so reading the state after a script that
  did something surprising stays free.
  The other half is A-RAG's **context tracker**, which answers a re-read with a
  notice instead of the content — "this chunk has been read before", at zero
  token cost — and reports that the notice, not the saving, is what stops the
  agent going back. A `get_state` whose result is byte-identical to the text
  the agent was already shown is recorded `unchanged` and renders as
  `State after: UNCHANGED`, saying that only a `run_script` can move it. It
  compares the **rendered text**, not the state dict: two states differing only
  in a field the formatter drops are, to the reader, the same state. This is
  the half `_idle_block` structurally cannot do — that warns after the second
  idle step, this reports the first one truthfully.

- **A read-only probe beats an assumption.** The bridge accepts any script, so
  attribute introspection — `hasattr` and `print`, creating nothing — answers
  "does this API member exist in the user's Fusion?" without building geometry.
  That is how the ortho-view and planarity assumptions were finally settled (see
  `fusion_addin/CLAUDE.md`); reach for it before writing another fallback chain.
- **And the same probe answers the WHOLE API at once, which is what
  `_FUSION_PROPERTIES` had been approximating by hand.** That set is 24 names
  picked off the back of runs that failed, and its own comment said it was
  deliberately small because there was no way to know the rest. There is:
  `adsk` is introspectable from inside Fusion, and `isinstance(member,
  property)` is exactly the distinction the check needs. Autodesk's own Fusion
  MCP sample does this to answer API questions for a chat client
  (`get_api_documentation`); `fusion_api_probe.py` does it once and writes
  `fusion_api_surface.json`, so the answer costs one probe rather than one
  failed build step per member. Two checks come out of it:
  - **the property list stops being a guess.** `_properties_called` unions the
    hand-written set with the generated one — **union, never replacement**, so
    a machine with no table behaves exactly as this file always has and the
    table can only ever add catches. `test_api_surface` fails if that is
    narrowed to a replacement.
  - **`_unknown_adsk_members` rejects a member this build does not have.**
    Only the exact `adsk.<ns>.<Class>.<member>` shape, because that is the only
    one whose receiver is named in the source — `face.normal` would need to
    infer what `face` is, and a guess there rejects valid scripts. The payoff
    is the near-miss suggestion: this add-in's log carries **41 failures of
    `VisualStyles has no attribute 'ShadedWithEdgesVisualStyle'`** and 58 of
    `deleteMe`, and nothing in Fusion's message points at
    `ShadedWithVisibleEdgesOnlyVisualStyle`, which is the answer.

  Three things are load-bearing and each fails the test when reverted.
  **Member names come from `dir(cls)`, not `cls.__dict__`** — Fusion's classes
  are SWIG-generated and inherit heavily, so an own-dict read reports `cast`
  missing on every subclass and then rejects `adsk.fusion.Design.cast(...)`,
  which nearly every cheatsheet script uses. That mutation was confirmed to
  produce exactly that false positive. **`property_only_members` subtracts both
  the methods and the builtins** — a name that is a method on any adsk class
  might legitimately be called on the object in hand, and `count`/`index` are
  Fusion properties *and* real `str`/`list` methods, so without the second
  subtraction `'abc'.count('a')` is rejected. **`members_of` returning None
  means "cannot speak about this class", not "has no such member"**, and the
  caller must stay silent — treating it as an empty set rejects every class the
  table does not carry.

  The table is **generated, gitignored and optional**. It describes one
  machine's build, so a copy committed by one person would silently become
  everyone else's ground truth. Staleness is the real risk — a table from an
  older Fusion can reject a member a newer one added — and it is bounded
  rather than eliminated: `PREFLIGHT_OVERRIDE_AFTER` already steps aside after
  enough objections, so a wrong entry costs steps and cannot block a build for
  good, and `fusion_selftest.py` compares the recorded build against the
  running one and says to re-probe. A truncated read is refused outright
  (the probe's terminator carries a class count): half a table looks like a
  Fusion missing half its API, which produces confident rejections of correct
  scripts, and that is worse than having no table at all.

  **The agents reach the table two ways, and the free one is worth more.**
  Autodesk's sample exposes only a *pull* tool and its own tips.md concedes the
  weakness — its advice is to **force** lookups from the prompt, because the
  model does not reliably ask. This project cannot afford that: a lookup is an
  agent call at the measured 60–1000 s, drawn from `MAX_PHASE_BUILDER_STEPS`,
  so "look up every class" is a lookup per step and the loop stops closing.
  Worse, a pull tool only helps a builder that knows it is unsure, and the
  logged failures are the opposite — `20260728_224517` re-sent an identical
  `pointOnEdge(0.5)` **four times** without ever doubting it.
  - **PUSH (no agent call).** `explain_fusion_error` now answers
    `X has no attribute 'y'` with what `X` really has, near-miss first;
    `_unknown_adsk_members` lists the real members when the agent is not one
    letter out. The answer is already on disk when the error arrives, so this
    reaches the *confidently wrong* builder — the one the logs are full of —
    and costs nothing.
  - **PULL (`lookup_api`, capped).** For the builder that hesitates *before*
    writing, which is the cheaper problem but a real one. Bounded by
    `MAX_API_LOOKUPS`, and past it the call is **refused rather than quietly
    answered**, because a cap that still answers describes nothing. No new
    stall mechanism was added: a lookup runs no script, so `_idle_steps`
    already counts it exactly like `get_state` and a builder that only ever
    looks things up is stopped by the existing guard well before the cap. The
    cap is for the other shape — lookups alternating with real work, which
    resets idle and would otherwise eat half the phase. Both halves are
    mutation-tested; making a lookup non-idle fails the suite.

  **What was deliberately NOT taken from the Autodesk sample.** Its
  `best_practices.md` is prose the model is meant to read, and it is wrong in
  the way `test_contracts` exists to catch — it states "Y is UP" and to sketch
  floors on XZ, which contradicts this project's own working code (`zmin=0.0
  zmax=100.0` for an upright cylinder, and the bottom-face recipe comparing
  `.z`); it instructs the agent to call `execute_fusion_script`, which is not
  the name of its own tool; and it names a `skip_cleanup` argument no tool
  takes. Its `get_screenshot` is one view per call where `llm.review_image`
  already builds a four-cell contact sheet. And its HTTP/MCP transport would be
  a second bridge racing `fusion_request.json`. The introspection is the part
  worth having, and it needed none of the rest.
- **`python fusion_selftest.py --coverage` answers, with no Fusion at all,
  what a real run WOULD check** — every group, its declared body count and
  assembly expectation, the actions it drives, and any catalog action no group
  covers (today: none, 29 of 29). Every claim in this file about which actions
  have executed against real Fusion is written by hand, and a hand-written
  list of what the catalog holds has already gone stale twice; this is the
  half the code can answer on its own. **It is deliberately reachable before
  `ensure_fusion_ready()`**, because the person deciding whether it is worth
  opening Fusion is exactly the person who cannot run the rest yet. The report
  says in its own last line that coverage is NOT verification and that whether
  any of it has been run is history rather than code — a reader who takes "29
  of 29 covered" for "29 of 29 verified" has been told the opposite of what
  this record says, and `test_selftest` pins that sentence for that reason.
- **`fusion_selftest.py`** is the answer to "the add-in can't be tested here."
  It drives the real bridge and asserts what the prompts promise — helpers
  injected, `poly()` closing a profile, a cylinder reporting a real base and a
  cone reporting none. Run it after any add-in change; it is the only check
  that covers Fusion's actual API surface. `tests/test_selftest.py` drives it
  against fake healthy/stale/broken-planarity add-ins so the reporter itself
  is trustworthy.
- **The unit helpers are not composable, and that was the most expensive bug
  in the system.** `mm()` returns internal cm; `p3d()`, `poly()`, `val_mm()`
  and `val_deg()` take **mm** and convert themselves. So `poly(s, [(mm(87/2),
  0), ...])` divides by ten twice — and unlike every other unit mistake here,
  which raises a `TypeError`, **it succeeds**. The run that found this
  (`20260726_125623`, "Design a standard coffee mug") built a Ø87 × 97 mug at
  8.7 × 9.7 mm, shelled the 8.7 mm body at 3.5 mm, then spent its last
  **nineteen steps** failing to fillet R2 onto a part smaller than the fillet,
  hit the 40-step cap, and never reached the inspector, the materials stage or
  the user. The whole design apparatus below sits downstream of `done`, so a
  build that cannot finish gets none of it. `check_script` now rejects any
  helper nested in another (`_double_conversions`), both cheatsheets forbid it
  by name, and `test_cheatsheet` drives the sheets' own WRONG/RIGHT lines
  through the check so the prompt and the harness cannot drift apart.
- **`createByReal` is the same silent 10× error by a different route.** It takes
  Fusion's **internal centimetres**, so `setDistanceExtent(False,
  createByReal(20))` extrudes 200 mm and reports success. Run
  `20260727_125220` ("Design a cube with dimensions 20mm x 20mm x 20mm") drew
  its 20 × 20 base correctly with `p3d()` and then built it **200 mm tall** on
  exactly that line. Both cheatsheets warned that `createByReal` takes RADIANS
  for an angle and said nothing about lengths. `_raw_dimension_values` now
  rejects a numeric literal in any length or angle sink — scoped to those
  sinks, because `createByReal` is *correct* for a unitless count and
  `instructions.py` uses it for pattern quantity.
- **A section DIAMETER passed into `addByCenterRadius` builds a rod twice as
  thick, and the cheatsheet's own example is what taught it.** The SWEEP recipe
  showed `mm(5.5)` for its Ø11 handle with no note that 5.5 was half of
  anything — while `HOLE` and `COUNTERBORE` right above it annotated theirs
  (`mm(2.5)   # Ø5`, `mm(4)    # Ø8`). **6 of the 7 logged handle sweeps passed
  the plan's diameter straight through** — `mm(13.5)`, `mm(9)`, `mm(12)`,
  `mm(11)`, `mm(11)`, `mm(12)` — and the one that got it right was the build
  that copied `5.5` verbatim without substituting its own number, which is
  `test_cheatsheet`'s "the builders reproduce these snippets almost verbatim"
  seen from the wrong end. Silent, like every unit mistake here that is not a
  `TypeError`: Fusion builds it and reports success.
  **`check_script` cannot catch this** — `mm(11)` is valid Python and a valid
  call — so what is enforced is the ANNOTATION: `test_cheatsheet` reads every
  `addByCenterRadius(..., mm(N))  # ØM` out of both sheets and asserts
  `N == M/2`. An example whose comment disagrees with its own number teaches
  the mistake twice.
  Two traps, both found by mutation. The extractor was one regex over a single
  line, which matched `HOLE` and `COUNTERBORE` and **silently skipped the
  handle**, whose call wraps — so the section reported four clean annotations
  and checked nothing about the recipe that has actually cost builds. And every
  check in it passes on `HOLE`/`COUNTERBORE` alone, which have never gone
  wrong, so there is a separate assertion scoped to the SWEEP recipe itself.
- **The swept solid reaches half a section past each end of its path, and the
  recipe's verification print did not look at the axis that moved.** It printed
  the X/Y/Z extents and said *"A handle on +X widens X only. If Y grew instead,
  the path went on yZ"* — nothing about Z, which is where three logged mugs
  came out taller than their own body. An arc ending at z=91 with a Ø12 rod
  tops out at ~97, so the arc's ends belong half a section BELOW the rim rather
  than on it. Both sheets now print the absolute top and say Z must not grow.
  The trap here is the assertion, not the prompt: `"maxPoint.z" in prompt` is
  satisfied by the pre-existing `maxPoint.z-bb.minPoint.z` **span** print in
  the same recipe, and tightening it to the absolute form was still satisfied
  by the REVOLVE recipe's own `bb.maxPoint.z*10` — so the check passed with the
  new line deleted outright, twice running. `sweep_recipe()` scopes it to the
  recipe under test; a first attempt at that ran to the next ALL-CAPS heading
  and captured 5896 characters across three unrelated sections.
- **Selecting a face is where the build loop actually bleeds, and a wasted step
  costs ~8 minutes.** `20260728_180258` lost 3 of its 10 steps to it and was
  abandoned before the inspector. Three distinct mistakes, all now in both
  cheatsheets with the enforced half where one exists:
  `shellFeatures.createInput([body], False)` — a Python **list** where the
  binding wants an `ObjectCollection`, sent first-try in *both* logged mug
  builds, and answered with a SWIG overload dump that names two C++ prototypes
  and not the mistake (`_list_for_object_collection` now rejects a list/tuple
  **literal** in any `createInput`; scoped to literals and to `createInput`
  because `ObjectCollection.createWithArray` genuinely takes a list);
  `face.normal`, which does not exist on a `BRepFace` — it is
  `face.geometry.normal`, and only on a planar face, since a revolved side is a
  cylinder; and `if f.boundingBox.minPoint.z < body.boundingBox.minPoint.z`,
  which **can never be true** — a face of the body cannot lie below the body —
  so the script **succeeded having done nothing** and printed "No bottom face
  found". That last one is the dangerous shape: not an error, a silent no-op
  that reports success. The sheets now give `min`/`max` over `body.faces`,
  which always return one and have no not-found branch to fall into.
- **A step that creates only user parameters buys nothing, and every logged
  build spent one on it.** `20260728_213222` used step 1 of 5 to add five
  parameters and then hardcoded every millimetre anyway — `poly(s, [(0,0),
  (43.75,0), ...])`, `val_mm(3.5)`, `mm(43.5)`. Not one later step referenced
  one, so at ~8 minutes a call that is a fifth of a build that never reached the
  inspector. Worse, it is not merely inert: the document is **not always empty
  when a run starts** (that run opened onto nine parameters from an earlier
  design, and its first sketch was numbered `Sketch5`), so every
  `if itemByName(...) is None` skipped and the state went on reporting
  `wall = 3.5` under a plan that said 4 — and that table is what the reviewers
  read. `geometryAgent` now folds parameters into the base body's own script
  and says to *assign* an existing parameter's expression rather than leave
  whatever was there. `createByString` is shown as the way to keep a feature
  linked to a parameter, but deliberately not mandated: the builder already
  loses steps to simpler API than that, and the loop closing matters more than
  the output being parametric. **The document being dirty was the deeper half
  of this and now has its own section above** — that is why the guarded adds
  were skipping in the first place.
- **A Fusion PROPERTY called as a method is a mistake the error message hides.**
  `e.pointOnEdge(0.5)` answers `TypeError: 'Point3D' object is not callable`,
  which names the value the property already returned and **never the member
  that returned it** — so there is nothing in it to change. `20260728_224517`
  lost step 17 to it, was told "line 4", and at step 18 rewrote the line into a
  temporary variable, which is the same call. `_properties_called` rejects it
  before Fusion. `_FUSION_PROPERTIES` is deliberately small and every name in
  it is checked against Python's own builtins as well: **`count` and `index`
  are Fusion properties AND real methods on `str`/`list`**, so they are absent
  — including them would reject `'abc'.count('a')`, and a check that rejects
  valid scripts is the one failure this file must not have.
- **Fusion's own wording is why several errors were retried instead of fixed.**
  `llm.explain_fusion_error()` says what the message *means*, once, at the
  point of decision in `_retry_block` — not inside `_condense_error`, which is
  also the repeat-detection signature. Three cases, each with a run behind it:
  `param name is not valid` is a name **collision** (and the state names which
  ones are taken, and the fix is to assign `param.expression`, not to add
  again); `Bad index parameter` out of `BRepBodies_item` reports how many
  bodies there **actually** are; `object is not callable` names the property.
  It also quotes back **the failing line of the agent's own script** —
  `<fusion_script>` frames carry a line number for source Fusion has no file
  for, so the agent has been counting through its own code, and in the observed
  run it did not.
- **A Join leaves nothing to combine, and both sheets now say so.** The same
  run swept a handle with `JoinFeatureOperation`, concluded from its own
  thought — *"it has not been joined to the mug body yet"* — that the handle
  was a loose body, and spent **five steps** combining the body with itself,
  with a collection holding only itself, and finally with its own **edges**;
  Fusion answered `Bad index parameter`, a SWIG dump, then
  `InternalValidationError`. Roughly 35 minutes, and the run was abandoned four
  steps later. The sheets already said to `print` the body count after a sweep
  and that it "must still be 1"; what neither said is that a count of 1 means
  the join **worked** and there is nothing left to do.
- **A stale *running* add-in is one root cause that looks like three bugs.**
  A bridge older than the checkout fails in ways that all look like agent
  errors: `poly`/`profile_of` come back as `NameError` even though
  `check_script` permits them (they are in `FUSION_SCRIPT_GLOBALS`), the old
  rollback removes nothing so every failed script leaves its sketch and
  geometry behind, and `bbox_fill`/`base_footprint_mm2` are simply absent,
  which makes **D4 and D6 inert** — 5/9 MEASURED silently becomes 3/9. All
  three were live in `20260727_125220`.
  **"Running", not "installed" — the difference produced a wrong diagnosis
  here.** In that run all three installed copies were byte-identical to the
  repo and seventeen hours *older* than the failure: the files were correct
  and Fusion was still holding the module it had loaded before them, which is
  the reload gotcha in `fusion_addin/CLAUDE.md`. A `NameError` cannot tell the
  two apart, so `stale_addin_note()` covers both and **leads with stop-and-
  re-run**, since reinstalling alone would not have fixed that run.
  `llm.missing_injected_helper()` recognises the NameError as proof,
  `_retry_block` tells the agent to route around the helper rather than retry,
  and `design_checks` D0 reports a check that *could not run* instead of
  letting its silence read as a pass.
- **The output-repair pass silently opted out of the model routing.**
  `BUILDER_AGENTS -> CODE_MODEL` is a deliberate decision this file and
  `agents/CLAUDE.md` both record, and `_repair_agent_output` called
  `llm.call_text_model(prompt)` with no model — so a `geometryAgent` repair ran
  on `NVIDIA_MODEL` however `NVIDIA_CODE_MODEL` was configured. That is the
  call where the routing matters most: the output being repaired is a whole
  Fusion script inside a `script` field, and this is the one request asking a
  model to re-emit Python through a JSON string. Invisible on the default
  config, where the two models are the same, which is exactly how it survived —
  so `test_contracts` now asserts that **every** `call_text_model` in
  `pipeline.py` names a model, rather than pinning the one call site.
  **The rule is now written exactly once, in `model_for()`**, and both the
  agent call and the repair pass call it. Writing it out twice is what let the
  two drift, so `test_contracts` pins the count at one — and the check that
  pinned the *duplicated expression* was replaced rather than deleted, since
  the property it protected still holds, one level up.
- **The agent boundary checks SHAPE, and for a long time it did not.**
  `AGENT_TOOL_SPECS` was `{tool: [field names]}` and `parse_agent_output`
  tested `f not in obj` — presence only. Three separate bugs came out of that
  one gap, each with a run behind it, each patched in whatever function
  downstream tripped over it rather than at the boundary all three crossed:
  `design_intent` as a **string** (a clean sheet from every check in
  `check_plan`, and an `AttributeError` out of `_plan_substance` that took the
  run down), `parameters` as a **dict** (iterating yields keys, which the
  `isinstance` filter then drops, so every parameter vanished silently), and
  `steps` as one block of **prose** (iterated character by character, failing
  D1 and D4 on a plan that was correct). The table now carries a type per
  field, `AGENT_OPTIONAL_FIELDS` does the same for fields that may be absent
  but must be well-formed when present, and a violation goes down the recovery
  path that already existed — `_repair_agent_output`, one retry — with a
  message naming the field, the type it should have been, and the type it got.
  Three things are worth knowing before touching it.
  **`pass` is checked as a strict bool because the coercion is a live bug**,
  not a tidiness point: every reader does `bool(verdict.get("pass"))`, and the
  string `"false"` is **true** under that — so a reviewer answering
  `"pass": "false"` was recorded as approving the part it had just rejected.
  **`issues` is optional and still typed**, because it is read straight into
  `_merge_measured`; a verdict emitting it as one string gets iterated into
  ~200 single-letter "issues", which is the `steps` bug again on a field no
  earlier fix reached precisely because it was not required.
  And **the candidate chooser uses the same judgement as the reporter**. With
  two objects in the output, presence alone cannot tell a prose `steps` from an
  array one, so the old chooser could take the malformed one and hand it to the
  stage that reads it as design; both now run `_shape_violations`.
  The downstream normalisations in `design_checks.py` and `pipeline.py` stay
  as the second line — a plan can still be built by a test or replayed from an
  older log without crossing this boundary.
  Two traps found while testing this, both the vacuity this file keeps
  recording. The two-candidate check *raised* instead of failing, which aborts
  the module mid-run and silently stops every check below it — it now catches
  and reports. And the model-routing checks asserted
  `model_for(x) == pipeline.REVIEW_MODEL`, which is **true whatever the
  routing does**, because all three model variables default to the same
  string; they now patch in distinct sentinels. That second one passed with
  the review branch deleted outright, and the same weakness was already in the
  pre-existing builder-routing check.
- **An agent emitting TWO tool calls used to kill the run.** `json.loads`
  reports `Extra data`, and the old fallback took the first `{` to the **last**
  `}` — which spans both objects and fails with the identical error, so the
  repair pass reported the same message twice and the run died on output that
  contained a perfectly good call. `_json_objects()` splits balanced top-level
  objects (respecting strings and escapes, because a `run_script` call carries
  a whole Python program in its `script` field), and `parse_agent_output` takes
  the first one that satisfies the agent's own spec — which also recovers a
  chatty object emitted ahead of the real call. Output with no usable object in
  it still fails, with the decoder's real error.
- **`llm.check_script()`** runs before every Fusion round-trip and rejects what
  cannot possibly work — syntax errors, undefined names (with a "did you mean",
  since a `_s` typo cost a whole step), helpers reached for as
  `adsk.core.val_deg` instead of bare `val_deg`, and the nested-helper double
  conversion above. Nothing is sent, nothing in
  the design changes, and the agent gets a precise correction. It only flags
  what is *certainly* wrong: a false positive would block a valid build, so the
  name scan deliberately over-approximates what counts as defined. **The one
  gap in that over-approximation was `match`**, which is the only Python
  construct that binds a name with no `Name` node anywhere — the identifier
  sits on the pattern — so all four binding forms (`case n:`, `case [a, *rest]:`,
  `case {**rest}:`, `case P(x=got):`) came back as undefined and a valid script
  was stopped before Fusion. Worse than a bare rejection: the "did you mean"
  hint is drawn from the builtins, so the agent was told *"`got` is not
  defined. Did you mean `oct`?"* and sent after a typo it had not made.
  `MatchAs` / `MatchStar` / `MatchMapping.rest` are the whole of it — of the
  eight pattern nodes no other one introduces an identifier. And after
  `PREFLIGHT_OVERRIDE_AFTER` rejections it steps aside and lets Fusion judge,
  so the heuristic can never permanently block a build.
  **That override counts OBJECTIONS, and counting scripts made it unreachable
  in the only case it exists for.** The rejection message ends *"Fix these and
  resend"*, so the agent sends different code every step — that is the
  instructed response — and a same-script counter never leaves zero. Driven
  against a builder that reworded its script around one objection each step,
  the override fired **zero times and not one script reached Fusion**; the
  build then stalled out on a heuristic's verdict Fusion was never asked to
  confirm. `llm.preflight_objections()` reads the bullets back out of the
  rendered message — the only form the harness keeps — and the count is per
  objection across every rejected script. Still narrow in both directions: a
  builder making a genuinely *different* mistake each step never trips it
  (nothing repeats, and it is being told something new each time), and an
  objection already raised twice keeps its count when a second one is fixed
  alongside it, which keying on the whole message would have reset. All three
  are tests, and the reworded-script pair fails when the old version is put
  back.
- **`_retry_block` escalates on two different patterns** — the same error
  repeating (agent re-sending one bad call) *and* a run of `STUCK_AFTER_FAILURES`
  failures with different errors (agent guessing at the API). Only checking the
  first missed the worse case entirely.

**The knowledge must agree with itself.** `tests/test_knowledge_consistency.py`
checks the family table arithmetically against the rules that govern it —
proportion ratios, stability, corner radii, wall thickness, the derivation
formulas, and now `FAMILIES` against the prose it duplicates — because a
disagreement makes the planner and the reviewer reach opposite conclusions from
the same source and a correct part gets rejected.

**`EXAMPLE_PLAN` is checked the same way now, and it was wrong three times
over.** It is the most-copied artifact in the system — six logged plans returned
its four prose fields verbatim, which is why `design_checks` imports it — so an
error in it is an error in every plan that copies it. Yet it was neither
knowledge nor code, and nothing looked at it. Its stance said "3 deg taper
narrowing to a Ø72 foot" where Ø85 → Ø72 over H95 is **3.9°**; its
`envelope_mm.width` was 115 where its own handle geometry produces **120**,
an error in the one field `_envelope_check` measures against the built part;
and it declared `handle_opening: 45` — a *single* number where `HUMAN_FACTORS`
insists on two and warns that conflating them is precisely why a correct handle
gets reported as too small — while its own arc built a **39 mm** clear span
against a table asking for 50 × 35. The example now states span and depth
separately, and every number in it is derived from the ones beside it: the
taper angle from the two diameters, the envelope width from the handle path and
section, the clear opening from the arc's endpoints. Each of those five errors
was confirmed to fail the new checks when put back.

The self-referential case is worth knowing about: `check_plan(EXAMPLE_PLAN)`
blocks D2 by construction, because the transcription check compares intent
prose against this very dict. So the assertion is that the example passes
every check it teaches **except** the one that exists to detect it being
copied — anything else blocking means the example teaches a plan the harness
would reject.

Where they conflict, **the family table wins** — it holds measured ranges; the
rule is what gets fixed. That is not a preference, it is the observed record:
seven contradictions have been found this way and the general rule was wrong in
all seven (base ≥ 0.5 × height, the H/Ø bands, the two-finger opening, corner
R = 0.15–0.25 × face, wall = Ø/25, the accidental-cube rule — which flags a
mug at Ø95 × H90, 6% apart and squarely inside the Coffee mug entry — and the
capacity floors below). The tables came from real objects; the rules were
inferred over them, and inference lost every time. Check a new rule against
every family it governs before trusting it.

The cube one was found by **making a rule executable** — `design_checks.py`
drives every corner of every family range through `check_plan` and demands
silence, which is a stronger test than reading the rule. Expect more of these
when a rule moves from prose into code; the fix is always the rule.

The seventh was found the same way and never reached a run: `FUNCTIONAL_FIT`
first said a bottle must hold **≥ 500 ml**, and the table's smallest bottle —
Ø60 × H200 — holds **451** as a *perfect cylinder*, less once it necks. The
rule demanded a bottle the table forbids. `test_knowledge_consistency` now
drives every stated capacity floor against the smallest object its family
allows, hollowed to one wall of floor, so a floor that cannot be met fails
rather than quietly steering the planner outside the table.

- **`through_holes`** — *"A handle/grip is a loop you can get fingers through,
  not a flat plate"* is stated in `geometryAgent`'s own instructions and nothing
  could check it. A swept loop and a slab against the side are **one joined
  body either way**, with the same body count, a sensible bounding box and a
  similar volume, so every other measured check passes both. What separates
  them is topology: a mug with a handle is the textbook genus-1 solid.
  `_genus()` computes it by Euler–Poincaré over the BRep counts —
  `G = S − (V − E + 2F − L)/2` — and blocks a genus-0 part whose plan describes
  a handle. That is the one D3 failure with no size judgement in it: not "is the
  opening big enough" but "is there an opening at all". Scoped to a **single**
  body, because before the join the handle is legitimately its own body and
  neither half has a hole — D5 already reports that, and adding D3 would send
  the builder after a join it has not reached. The arithmetic is exact only if
  Fusion's representation is the one the formula assumes (a periodic face
  carrying its seam edge and vertices), so a non-integer or negative result
  returns `None`, and `fusion_selftest.py` pins it against a block (0) and the
  same block bored through (1).
  **What counts as "describes a handle" is now much narrower, because the
  sentence quoted above is what set the vocabulary and the word `grip` in it
  does not mean what the check read it as** — see **A grip is not a loop**
  below. The trigger is `_LOOP_FEATURE`; do not widen it back.
- **`max_overhang_deg`** — the steepest down-facing planar surface measured from
  vertical, ignoring the face on the build plate, against the 45° `PROCESS_RULES`
  allows. **Advisory, and it has to be**: the rule says an overhang past 45°
  *needs support*, not that it is a defect, and the part may be oriented
  differently on the plate. Scoped to plans that say the part is printed, since
  holding a machined or moulded part to an FDM rule is noise. Planar faces only —
  a cylindrical underside varies continuously and its worst point is not
  readable from one normal, so including it would report a number that is not
  the maximum, which is worse than reporting none.
- **`fillet_radii_mm`** — the timeline said a `FilletFeature` was *present* and
  never how big it was, so everything about edge treatment past "is there any
  fillet at all" was judged by eye, on the defect (D7) whose own definition is
  "a scatter of unrelated radii". The add-in now exports every radius and
  `_fillet_findings` compares them with the ones `design_intent.finishing`
  declared, or — with no spec to compare against — with each other.
  **Nothing there blocks, and that is a fact about the knowledge rather than a
  preference.** The obvious blocking check is "declared R2, built R1.5, so the
  approved finishing was not built" — but `design_knowledge` and both builder
  prompts say, in the same words, *"if a fillet fails on a specific edge,
  reduce the radius or select fewer edges"*. A smaller radius is the documented
  correct response, so failing a build for it would report a fault in work the
  system asked for: the seventh time here a general rule would have overruled
  the specific case. The one asymmetry is that nothing endorses a radius
  *growing*, which is why overshoot is reported separately.
  `_radius_mm` is layered over `radius` / `startRadius` / `endRadius` and over
  `.value` / `float()` for the same reason `_is_planar` is — this cannot be
  exercised from the repo, and this project's own add-in log carries 99
  failures of `adsk` members that were also documented. `fusion_selftest.py`
  puts it to a live build against a known R3 fillet; until that runs, a D0
  finding says the radii could not be read rather than letting silence pass
  for coherent edges.

**How good is it, measurably?** `python tests/design_coverage.py` prints the
scorecard: for each D1–D9 defect, whether the catch is MEASURED (the harness
computes a verdict and acts on it), VISION (a reviewer must notice it in the
render) or PROMPTED (only an instruction; nothing detects a miss). Today
that is **7 MEASURED / 2 VISION / 0 PROMPTED**, and each non-measured entry
records what would upgrade it.

**Three of those upgrade notes were wrong, and finding out required doing the
work rather than reasoning about it.** They had been written as guesses about
what a measurement would buy. Each was checked by attempting it, and the three
outcomes are different:

- **D3** said "export hole/loop inner dimensions". Wrong about the mechanism —
  a handle's opening is a hole through the **solid**, not an inner loop on any
  face, so the topology `top_opening_mm2` uses cannot reach it. But the
  attempt found a better measurement than the note asked for: genus (above),
  which answers "is there a hole at all" exactly, and blocks. **PROMPTED →
  MEASURED.** Size is still out of reach — genus is a count — so the note now
  says that instead.
- **D8** said minimum wall and overhang are "both computable from the BRep".
  Half right. Overhang is, and is now measured; minimum **wall** is a
  medial-axis or ray-cast distance Fusion exposes no measurement for.
  **PROMPTED → VISION**, since the overhang half cannot block.
- **D7** said "export each fillet's radius and check they form one family".
  That was done, and it is the one case where the work did *not* move the tier:
  the check that would have to block is the behaviour the knowledge explicitly
  asks for (above). **PROMPTED → VISION**, and the note now records why no
  further export helps.

A note saying "do X and the tier moves" is a claim like any other here. These
three had never been tested; two were productive and one settled a question.

**The score did not go up when `design_checks.py` landed — it became true.**
The file previously accepted as proof of MEASURED that a number appeared in
`llm.py`'s state formatter and that the word appeared in the inspector's
prompt. That is PROMPTED with better evidence attached: nothing computed
anything, so the honest score was 0/9 while it reported 5/9. D1 was the
clearest case — the "signal" was that the timeline's tail is no longer elided,
which still leaves a model to notice the *absence* of a fillet among 24
entries. A MEASURED claim is now proved by **driving the check**: a defective
input must come back blocking *and* a correct one must come back silent. Both
halves are required, because a check that blocks everything detects nothing and
would otherwise score full marks. This measures *detection* of bad design, not
whether the parts are good; only a live run shows that.

**D2 went to MEASURED when the built side stopped being judged by eye alone**
(`_form_findings`). Only one number from the plan had ever been compared
against the part — `envelope_mm`, against the bounding box — and a bounding box
cannot see a silhouette, so everything the design apparatus decides could reach
the builder and be dropped with nothing noticing. It was. All three logged
vessel builds sketched the identical straight rectangle `poly(s, [(0,0),
(43.5,0), (43.5,-97), (0,-97)])` — lifted from the cheatsheet's own REVOLVE
example — while executing a plan whose step 2 read "Ø87.5 at the rim tapering
to Ø73 at the base" and whose `key_move` was "the taper runs unbroken from rim
to foot". Fusion returned `bbox_fill 0.785` and every measured check passed it.
A solid of revolution's fill ratio is fixed by its silhouette alone: π/4 for a
straight side, strictly less for any taper, so landing **on** the constant
(within 0.005, where a 1° draft is 0.030 off) proves the taper was never built.
Gated on the plan's own words, so a request for a plain cylinder is built and
passed as one; "arc", "curve" and "sweep" are deliberately excluded from that
vocabulary, because every logged mug plan calls its *handle* an arc while the
body is legitimately a straight revolve. **The window is the solid base body**
— once shelled, fill is dominated by the wall, and once the handle joins, the
box grows to cover it — and that is the right window rather than a gap in the
wrong place: `PROCESS_RULES` requires the taper to be drawn *into* the base
feature's profile rather than added later, so the only moment the silhouette is
measurable is the only moment it is supposed to appear. The finding therefore
says outright that it does **not** clear itself in a later step, overriding
`_BLOCKING_ACTION["builder"]`'s default reading.

**The state text now prints the fill to one decimal, and it had to.** At
`{fill:.0%}` the builder read "fills 79%", so the number the cheatsheet tells
it to check — the π/4 signature — was not in what it was shown, and 78.0% and
78.5% were the same string. Whole percents are enough for "is this hollow"
(the D4 divide is 55%) and useless for "did the taper get built", where the
whole question is a 3-point gap. The state, the finding and both cheatsheets
now all say 78.5%.

**Every other plan check measures the plan against the KNOWLEDGE; none noticed
a plan contradicting its own steps** (`_self_consistency_findings`). That gap
was not hypothetical — all three instances of it were sitting in `EXAMPLE_PLAN`,
the artifact six logged plans copied verbatim. It declared a 3° taper in the
same sentence as Ø85 → Ø72 over H95, which is 3.9°; an `envelope_mm.width` of
115 where its own handle path needs 120; and `handle_opening: 45 — two fingers`
against an arc that builds a **39 mm** clear span. Only the last blocks:
`HUMAN_FACTORS` states a hard floor and a loop that misses it is a broken part,
whereas a builder resolves the other two by using the concrete dimension, so the
part comes out right and the plan merely reads as careless. The envelope one
still matters, though — `_envelope_check` measures the **built** part against a
declared envelope, so a too-small one makes a *correct* build report as the
wrong size.

**The same handle was measured across the width and never upward, and that is
how three mugs came back with the handle standing proud of the rim**
(`_handle_reach_findings`). A swept handle's path is a **CENTRELINE**, so the
solid reaches half the section past each end — and no plan on record has ever
done that sum. `20260803_001125` ended its arc at z=93 with a Ø13.5 section
inside a declared 97.5 envelope, which tops out at 99.75; `20260803_225901`
built to 104.2 against a 97 mug and `20260803_005214` to 100.3 against 100.

**It blocks where the width sibling only advises, and the asymmetry is the
point.** A too-small width is untidy: the steps are right, the declaration is
under-stated, and `_envelope_check` then reports a correct part as oversized —
someone downstream sees a wrong number. Height has no such backstop.
`ENVELOPE_TOLERANCE` is ±10%, the observed overshoot was **+7.4%**, and what
the reviewer and the builder were both handed read, verbatim: *"Within
tolerance on every axis — the part is the size and orientation the intent
commits to. Do not raise size as an issue unless the requirements themselves
are unmet."* The one measurement that could catch it instructs everyone
downstream not to mention it, so an advisory here would leave the defect with
no enforcement anywhere. `analysisAgent` then reported the handle as *too
small*.

**It is a contradiction check and never a rule about handles.**
`design_knowledge` says nothing about a handle clearing the rim, and inventing
that here would report a fault in a bucket, a basket or a kettle — the seventh
time a general rule inferred over the family table would have lost to the
specific case. Those plans pass by declaring the reach in `envelope_mm`, which
is the plan they should have written anyway.

`HANDLE_REACH_SLACK_MM` is 1.0, not `ENVELOPE_SLACK_MM`'s 3.0: that one absorbs
rounding across a sum of derived widths, this is an exact sum of two figures
the plan states outright, and 3.0 was tried first and let the observed case
through by 0.75 — the failure `TAPER_SLACK_DEG`'s own comment is about. Scoped
to a path whose ends differ on **Z**, since a tray pull spanning X has no
vertical reach derivable from its path at all.

Two traps, both found by mutation rather than by reasoning. The horizontal-span
case was first written with its top past `_REACH_PARSE_LIMIT`, so the
absurd-coordinate bound made it silent for the wrong reason and the span-axis
guard **could be deleted outright with nothing failing**; it is now kept inside
that limit deliberately. And a `0 <= span_top` floor was written here and then
removed — nothing could reach it that was not already nonsense, so it was a
branch no test could fail on, which is worse than no branch. Negative sketch
coordinates are silent because the arithmetic makes them so, not because a
guard catches them. Worth knowing if you mutation-test this file: two edits
that remove the **same number of characters** within one second leave CPython
serving the first one's `.pyc`, and the second mutation then reports as missed
when it is caught — run the suite with `-B`.

**The plan states a swept path as three points now, and reading only two was
costing more than one number.** "from (40,0,20) to (40,0,81) bulging to x=80"
is seven of the eight figures a three-point arc needs — the height the bulge
happens at is missing, and the builder invented it in every logged build, low
every time: **47 against a midpoint of 56.5, 35 against 55, 35.5 against
55.5**. Two things follow and the plan can see neither. The handle sags into a
form the planner never chose. And the arc stops being symmetric, so the bulge
the plan derived `envelope_mm.width` from is no longer the curve's furthest
point — `20260803_225901` declared x=80 and the arc the builder drew reaches
**85.9**, which with the section that build also doubled is exactly the 141.4
Fusion measured against a declared 130. `_arc_reach` fits the circle through
the three points, and the width check measures against that instead of against
the plan's word for it; `test_design_checks` pins the 85.9 against that
recorded bounding box, so the arithmetic is checked against Fusion rather than
against itself.

**The load-bearing half is that a fully-stated arc used to parse as nothing at
all.** `_handle_geometry` read `points[0]` and `points[1]` positionally, and a
three-point arc's first two points are the start and the **middle**, which
differ on two axes — so it returned `None` and the opening floor, the width
check and the vertical reach check all went silent. The instruction to state
the path completely would have switched off the checks it exists for. The ends
are now found as the unique pair differing on one axis, and *unique* is
load-bearing in the other direction: three collinear positions are every pair
looking like the ends, so a plan drilling a row of holes beside the word
"circle" would otherwise be read as a swept handle and judged as one.

The incomplete form is reported as **D0**, which is the honest code — D0 is
what this file already says when a measurement could not be taken
(`_unmeasurable_findings`), and this is the same thing one stage earlier: the
plan did not state the number, so the width check is running on the plan's own
claim with nothing to check it against. Saying "this is wrong" would be a
claim; "this could not be checked" is what is true. **Advisory, and it has to
be** — every plan in the record states its arc this way, so blocking would
spend the whole `MAX_DESIGN_REVISIONS` budget at 138–700 s a call and fall
through to the builder anyway. That is `20260729_154924`'s 54 minutes bought
again. Tighten it once a run shows the fuller form actually being written.
(The parallel argument that used to sit here — *"the planner has never emitted
an action marker either"* — no longer holds: `20260813_233134` marked every
step of all three plans the first time it was asked with a catalog present. So
"the planner will not produce a new format" is not the reason this stays
advisory; "no run has yet produced THIS one" is. `20260813_233134`'s arcs are
still stated the old way.)

A second unreachable guard was written and removed here, the same way the
`0 <= span_top` floor was: `_arc_reach` checked whether the middle point lay on
the chord, which `_handle_geometry` establishes by construction — `out_axis` is
*chosen* as an axis the two differ on. It is a precondition in the docstring
now rather than a branch no test can fail on.

Every extractor there degrades to silence: a plan phrasing its steps
differently is not defective. `TAPER_SLACK_DEG` is set at exactly the largest
error whole-degree rounding can produce, after a first pass at 1.0° let the
observed case through by 0.09 — a threshold that misses the case it was written
for. **None of this is what makes D3 MEASURED**, and it must not be
read as if it were: the arithmetic here only runs when the steps state the path
in numbers, and MEASURED means cannot-be-missed. D3 reaches MEASURED by a
different route entirely — `_loop_findings` over the genus the add-in exports
as `through_holes`, which answers "is there a hole at all" exactly and blocks.
What stays out of reach is the SIZE of that opening, since a genus is a count.

**The cause was the worked example, not the model.** `test_cheatsheet` already
records that the builders reproduce these snippets almost verbatim, and the
REVOLVE recipe's primary line was a rectangle with the taper described two
paragraphs below in prose. Both sheets now show the tapered profile as the
example and the rectangle as the WRONG line, and the test asserts arithmetically
that the RIGHT line's foot is narrower than its rim — so it cannot drift back.


## One run, thirteen causes — 20261002_145745, "make a case for a pi5"

Reported as: it took so long, it asked unnecessary questions, the research was
no good, and it kept remaking things as though the design check knew things
the designer did not. All four are right, and the run's own log says where each
came from. On Intuition CAD's own kernel, `nvidia/nemotron-3-super-120b-a12b`
+no_think: **105 model calls, 2.09 M tokens, 85 minutes, cancelled by the user
with an empty document.**

| | minutes | what happened |
|---|---|---|
| the conversation | (the user's) | four questions and two failed lookups before anything started |
| research, three passes | 1.5 | 12 calls, 0 verified facts |
| first gate | 10.5 | 3 plans, 3 rejections, a different objection each round |
| build 1 | 15 | **complete at 11 minutes**; then the lid rebuilt twice more; then bounced |
| replan + second gate | 12 | 3 plans, 3 rejections, one of them the opposite of round 1 |
| build 2 | 41 | whole part deleted and rebuilt four times; hit the 60-step cap empty |

**Build 1 had finished the part 24 minutes into the run.** Everything after
that — 61 minutes — was the system undoing and redoing its own work.

### The lead interviewed instead of starting

"make a case for a pi5" was answered with a question, and so was every reply
after it: the dimensions, the features, the wall, the board's size, the height.
The user said "decide yourself" twice. The prompt said *"When you are not sure
what they want, ask"*, beside a rule that later stages fill in what is missing.
The lead then wrote "2 mm wall thickness and external height of 15 mm" into the
brief. The user had said neither, every stage is told the brief is the user's
own words, and a Pi 5's connectors stand about 16 mm off its board.

- **The prompt now says START, DO NOT INTERVIEW.** A message naming the object
  is a complete request; a missing size is something the stages work out and
  record as an assumption.
- **`MAX_LEAD_QUESTIONS` is 1, and the harness enforces it.** Before a design
  exists, the lead's second question is not shown: the design starts from the
  user's own words. Scoped to a conversation that reads as a request for a
  part, so "thanks" followed by a question starts nothing.
- **A measurement the user never gave cannot enter the brief**
  (`_invented_measurements`). Numbers are matched by value against the user's
  messages, the notes and the VERIFIED research facts. A brief carrying one is
  replaced by the user's words; a clean brief is kept with their words after it,
  which makes `_brief_block`'s "their own words" true on this path for the
  first time.
- **An empty lookup tells the lead not to ask the user for it.** That run's lead
  read "nothing found" and asked the user for the board's dimensions.

### Research could not reach the web, for three separate reasons

Each alone made every lookup return nothing, and none is about the model.

- **No certificates.** A python.org macOS build ships no CA bundle, so
  `ssl.create_default_context()` verified against an EMPTY store and every
  https fetch answered `CERTIFICATE_VERIFY_FAILED`. The model client never
  showed it: httpx carries certifi's bundle. `research.tls_context()` adds
  certifi's bundle, or the system's, to an empty store. Verification is never
  switched off.
- **The search endpoint declined every query.** DuckDuckGo's `html` endpoint
  answers this client 202 with an empty challenge page. `search()` now tries
  `lite`, then `html`, then Bing, moving on when a page lists nothing.
- **Every result link was thrown away.** DuckDuckGo writes results as
  `//duckduckgo.com/l/?uddg=<page>`. The extractor kept only `http` links, and
  `_search_hits` dropped the engine's own host. Protocol-relative links are
  kept now and redirects are unwrapped (`_unwrap`, Bing's base64 form too).

So the note this file carries — *"5 research turns across every run on record,
0 ever called fetch or search"* — was half the story: when a researcher did
search, it got nothing back.

Three more changes, each from this run:

- **A long page is cut to its measurements** (`research.excerpt`). The cap was
  the first 8,000 characters, and Wikipedia states the board's size 168,000
  characters in. The opening is kept, then the lines stating a length, those
  naming a word of the question first, each with the label above it.
- **A dead network costs one line** (`research.unreachable`). Two transport
  failures in a row that are this machine's fault — a certificate, DNS, no
  route; never a slow site — stop the pass and skip the next ones for five
  minutes, with no agent call. The run made three passes and each rediscovered
  the same failure.
- **A direct question is not skipped untried.** The first lookup's researcher
  answered on turn one that it had "no time to search". Refused once, as an
  unsourced finding already is.

Search working was not enough, and the first live pass after it showed why:
the researcher searched, then fetched a PDF, a page answering 403 and a page
that timed out, and was out of turns with nothing.

- **The harness reads the results** (`RESEARCH_PREFETCH`, 3 pages, fetched
  together, PDFs skipped), and it searches BEFORE the first call when the brief
  carries no link: a direct question as asked, a named product or an
  unfamiliar object by its dimensions. The researcher's first turn has pages
  in it, as it always did for a linked page.
- **An unsourced fact beside fetched pages is refused once**, and a skip on a
  direct question is refused once while results are unread. A search that
  came back empty is an answer, and a skip after it costs one call.
- **A photo off a page the harness SEARCHED for is not the design's
  reference.** `_adopt_research_photo` took any fetched photo, which was right
  for "copy this vase <url>" and had never met a searched page, since search
  never worked. On the first live run it made a picture of the BOARD the
  reference for its case — "the part must read as THAT object" — and moved the
  planner and the gate onto the vision model to look at it. Only a page the
  user linked supplies a reference now. The researcher still sees the photo.

### And then a page that was simply wrong came back VERIFIED

The second live run after search was repaired read three pages. One was a
marketplace's generated article stating, in so many words, *"Raspberry Pi 5
dimensions are 65 mm × 30 mm"* — a Pi Zero's size. The quote was on the page
and the number was in the quote, so `verify` passed it, VERIFIED outranks
everything a later stage knows, and the spec came out as a case for a 65 × 30
board. **A quote check proves provenance and nothing else**, which this file
already says about relevance; this is the same hole for truth, and it had never
been reachable because no search had ever returned a page.

- **A marketplace or an aggregator is read only when a search offers nothing
  else** (`research.WEAK_HOSTS`), and a fact quoted from one is graded
  UNSUPPORTED — quoted correctly, from a page nobody answers for. It travels
  on as a guess. A page the USER linked is exempt whatever its host: a shop
  listing they pointed at is the object they want.
- **The researcher is shown what each page says, side by side**
  (`research.sizes_stated`), under "DO THEY AGREE?", and told VERIFIED means
  the page says it, not that it is true.

**Measured live on the Pi 5 brief, 2026-10-02, three passes after that:** two
returned no verified size and said why ("sources either do not list the Pi 5 or
give conflicting measurements"), and one fetched the marketplace page itself
and reported 65 × 30 — which is now UNSUPPORTED. Each took 4 calls. So the
honest state is: **research can now reach the web and can tell a weak page
from a specification, and for this product the specification is not readable.**
The maker's pages answer 403 and its drawings are PDFs, which the fetcher
refuses. A spec stage with nothing verified falls back on what the model knows
and records it as an assumption, which is what it did before search worked.
Reading PDFs is the next thing that would change this.

### The gate asked for one thing per round, and then for the opposite

Six reviews, six rejections, eleven different objections, none repeated. Round
one asked for a lip and groove; the first review after the bounce asked for
the lips to be removed. The last round of each gate is told to approve unless
the part would be wrong or unusable, and rejected for sharp edges both times.

- **The reviewer is told to report every defect in one verdict**, to check each
  marked step against its catalog entry, and not to reverse itself.
- **`ctx.gate_requests` carries its requests across a bounce**, and a later
  gate's first round is shown them. A gate after a bounce used to start with
  no record that it had ever spoken.
- **The last review's findings are written INTO the plan**
  (`_fold_final_review`). They used to reach the builder as notes beside a plan
  that said otherwise, and the builder did both: it cut the lid's grooves
  where the plan put them, deleted the lid, cut them where the notes put them.
  One more planner call and no further review. The arithmetic is re-run, and
  the reviewed plan is kept, with the notes as before, when the replan is
  unreadable, changes nothing, or fails a check the reviewed plan passed.

### The planner asked actions for things they cannot do

- **`[slot_cut]` for an opening in a side wall.** It cuts down, along Z, and its
  note never said so. `_slot_reach_findings` BLOCKS it, on
  `_pocket_reach_findings`' footing. Replayed over 159 logged plans it fires on
  this run's three and nothing else; the record holds no other `[slot_cut]`
  step, so its silence on a correct one rests on the four cases in the test.
- **A blind `[face_pocket]` as deep as the shelled wall.** Refused by the action
  three times across two builds. `_wall_window_findings` reports it, advisory.
- **Nothing in the catalog could open a wall at all.** `face_pocket` has a
  `through` slot now: a window must open exactly ONE passage, so a depth short
  of the wall is refused and so is one that carries on through the wall
  opposite. Breaking into a sealed cavity merges two shells rather than adding
  a handle, and counts as the passage.

### The tick list told the builder its finished work was unreached

A batch is one model call, and the builder labelled the call at most once. The
batches that built plan steps 8–10 and 11–14 carried no label, so those steps
stayed unticked under a legend reading *"a step you never labelled shows as
unreached whatever you built. Before `done`, every box is ticked"*. The builder
built the lid a third time, still could not tick the boxes, and sent the plan
back to the planner over `slot_cut` — at its 30th step, on a slot it had cut
another way at its 8th.

- **Each action of a batch carries its own `plan_step`**, the call's label goes
  to the action whose marker matches that step, and an unlabelled catalog
  action ticks the first unclaimed step with its marker (`_infer_plan_step`),
  provided the step's quoted names include the body it works on.
- **A number past the end of the plan is not a label.** That builder sent 15,
  18, 25, 38, 46 and 58 on a 14-step plan: its own count of calls.
- **The legend says an unticked step is not evidence of an unbuilt one.**
- **The first `unknown_action` on a build that has built something is answered,
  not obeyed** (`_unknown_action_refusal`). It says what a bounce costs and
  whether the action exists. A second one is honoured.
- **The bounce no longer tells the planner an existing action is missing.** The
  message read "`slot_cut`, which is not one of the build actions this system
  has", and the planner swapped in another action that could not do it either.
- **A rebuild after a bounce starts in a clean document.** It used to start
  step 1 of a new plan on the abandoned build's bodies and filed parts, and
  ended on "a part named 'BottomPart' already exists".

### Four calls lost to form, each a minute or more

- **A parameter's NAME in a number slot** (`"length_mm": "external_length"`),
  three times. `_resolve_slot_names` reads the value off the parameter table,
  and simple arithmetic over names, through `_eval_coord`.
- **A batch of six**, three times: refused whole and resent as five. It now
  runs the first `MAX_ACTIONS_PER_TURN` and the last record names what was not
  run.
- **`plan_step` written into the slots**: read as the label.

### The kernel rounds a corner before a loop, and the remedy was "rebuild the body"

On the kernel a vertical corner can be rounded before the top or base loop it
ends on and never after. The refusal said so and told the builder to rebuild
the body. One review note asked for one more fillet, the builder applied it in
the wrong order, and the whole part was deleted and rebuilt four times.

- **`fillet_edges` and `chamfer_edges` reorder for themselves.** The kernel
  remembers each body's solid from before its first edge pass. When a corner
  pass fails after a loop pass, it starts from that solid, makes the corner
  pass first and re-applies the earlier ones. Measured on FreeCAD 1.1.4: the
  result is the solid the right order makes (26 faces, 10.9294 cm³, 48 tangent
  edges both ways). The memory is trusted only while the body still is the
  last result it recorded, so a cut made in between gets the old refusal.
- **A loop that cannot take the radius is skipped, and said so.** `where: top`
  on a lid with a 0.3 mm label recess is the rim AND the recess, and the pass
  used to fail for the recess. The action now prints `LEFT SHARP: 4 of the 8
  edges ...` with where they are.

### What is and is not proven

All of the kernel behaviour above is executed against the real kernel in
`test_kernel` (372 assertions). **The Fusion `face_pocket` `through` branch is
proven against stubs only**, and this file's base rate for a template's first
contact with real Fusion is 6 of 29 broken. The reorder and the skipped loop
are kernel code; Fusion's own fillet has neither problem.

All 54 mutations of these mechanisms fail the suite. One was MISSED first:
counting a slow site as an outage. The unit check on `_local_fault` passed
with `_read` recording every failure, because nothing drove the call site —
the trap this file records for the settled-row chip at `_settle`.

**No live run has COMPLETED on the fixed code.** Three were started on
2026-10-02 and each was stopped early: the first two exposed the photo and
wrong-page defects above, and the third (`20261002_173629`) was stopped at
the requirements stage when the session ended. In all three the lead started
the design on the first message, with no question. What is measured is each
mechanism: the lead against the real model (3 of 3 samples start the design),
search and fetch against the real web, the kernel against FreeCAD. Whether a
Pi 5 case now comes out in one build is still a question for a run.


## Materials: a name from a list, then one fixed script — 20261007_232546

"make an sd card holder": the design phase took 763 s and the materials stage
was still running, on its eleventh turn, five minutes in. Nothing in it was
hard. `materialsPlanningAgent` was shown four example names and told to
"prefer a name that exists in Fusion's material library"; it chose `PLA
Plastic`. Fusion's library (324 entries, read off a live Fusion into
`tests/fusion_material_names.json`) has no PLA, PETG, TPU or resin at all. The
materials agent then:

1. looked in `'Fusion 360 Material Library'` — the name its own cheatsheet
   taught — which does not exist (it is `'Fusion Material Library'`);
2. found the real library, and no `PLA Plastic` in it;
3. fell back to ABS Plastic on turn 16 and printed `Applied ABS Plastic to
   Block`;
4. **never called `done`**, because the plan still said PLA. It re-applied the
   same ABS seven more times.

Three changes, one for each:

- **The planner picks from a list.** `FUSION_MATERIALS` is a shortlist of the
  library's real names, shown in the prompt exactly as the kernel's
  `KERNEL_MATERIALS` already was, with the PLA/PETG/TPU stand-ins stated. A
  test holds every name to the fixture.
- **Applying is not a job for an agent.** `pipeline.stage_materials` sends one
  fixed script (`_material_script`: find the name in any library, assign it to
  every body, read it back, print `Applied <name> to <body>`), or
  `ops.set_material(...)` on the kernel. It emits the same `script`,
  `script_result`, `state` and `render` events and writes the same log step.
  The materials agent runs only if that script is refused or prints nothing,
  which is the case that needs a judgement. The analysis review that used to
  follow a materials build is not run after a script that read its own result
  back; the fallback path keeps it.
- **The fallback agent is corrected** — the library is searched by index, never
  by a guessed name, and an `Applied` line means finish.

`tests/test_materials.py` executes the generated script against stand-in
libraries and bodies, because a script that merely parses proves nothing.
Not measured: a live run on Fusion. The script's calls (`materialLibraries`,
`itemByName`, `body.material`, `allOccurrences`) are the ones the agent's own
working scripts used in this run, except `allOccurrences`/`entityToken`.

## There is one agent for materials

`materialsPlanningAgent` decides the material. `materialsAgent`, which used to
write the Fusion script that applied it and then ran a review loop over the
result, is gone. Once the choice was made that job had no judgement left in it
(look a name up, assign it, read it back), and the logged cost was real: eleven
turns and over five minutes on one run, first on a library name the agent had
guessed and then on a material that did not exist, never reaching `done`.

`pipeline.stage_materials` now applies it with one fixed script. The script
prints `Applied <name> to <body>` for every body and the stage believes only
that line; if the exact name is missing it uses the library's NEAREST name at
`difflib` cutoff 0.9 and prints a `NOTE`, close enough to be a spelling or a
plural and never a different material (PC/ABS is not ABS). A material that still
cannot be applied is reported and the design keeps the one it has: it is never
worth a second agent, a review loop or a failed run. There is no materials
review any more; `analysisAgent` and `critiqueAgent` now only run on geometry.

What this leaves behind, stated rather than hidden: `geometryAgent` is
actions-only and `materialsAgent` was the only shipped agent that wrote
`run_script`, so `pipeline.run_builder`'s script loop (the preflight, the stall
and no-progress stops, the retry escalation, the repeat refusal) has no shipped
caller. Its guards are still tested, by `tests/_script_builder.py` — the retired
agent, moved into the tests and installed by `_harness.install_script_builder()`
under the name `scriptBuilderAgent` for the modules that drive that loop. It is
not in the shipped registry (`test_materials` and `test_pipeline_flow` assert
that). Deleting the script path from `run_builder` outright is the follow-up,
and it is a larger change than this one: each guard that goes takes a test
module's worth of coverage with it.


## The summary claimed a lid that was never built — 20261008_144235

The run's result line was `Built Fully enclosed case for Raspberry Pi 5 with
screw-on lid in ABS Plastic. 5 body(ies) in the design.` The part had no lid.
The part's NAME comes from the requirements, and nothing connected the sentence
to how the review had ended: the geometry build stalled, the review loop ended
unpassed, and the user accepted it.

`ctx.unpassed` now records, per phase, the objections and the reason when a
review loop ends unpassed and goes to the user, and `_finish_summary` appends
them: `... The geometry review did not pass and was accepted as it stands, so the
part may be unfinished - 4 open issue(s); first: Compliance: Missing lid ...`.
The sentence still opens exactly as before, so nothing that reads it changes. A
run whose reviews passed reads the same as it always did.

The cause of that run's stall is in `action-catalog.md` (the same date).


## A step that will not build is set aside, not the build — 20261008_144235

That run's lid was missing for a reason the summary fix above does not touch.
Plan step 5 (a lid-screw pocket in each boss) failed on a guard, the builder
re-sent it, and after five failures `_stall_reason` ended the build — so steps
6-8, **the lid, the port slot and every fillet**, were never attempted. The
part went to review with none of them, and the only finding the review could
make was "no fillet anywhere". The builder's own rule 10 says to build
everything else first; the record says it does not, and a stall lands on the
step it is stuck on.

So the harness does what rule 10 asks. When a stall fires on the failures of
ONE labelled plan step, at least one step has been built and another is still
unbuilt, `run_builder` sets that step aside (`_step_to_skip`): it appends a
`skip_step` entry, marks the step `[-]` in the plan block, puts the notice in
full in every later prompt (`PLAN STEPS SET ASIDE` — the history keeps only 300
characters of a step's output), and restarts the stall counters from there
(`window`). Setting a step aside costs no model call. The step is reported in
`BuildOutcome.skipped`, in the outcome block the reviewers read ("could NOT be
built and was set aside") and in `summary.txt`'s build attempts.

A step that RAN and was rolled back with its batch counts as buildable. A live
Pi 5 case on 2026-10-10 resent the whole plan from step 1 as one batch every
turn; step 4 failed each time, all-or-nothing undid steps 1-3 each time, so
nothing ever counted as built, the set-aside never fired, and the build stalled
with an empty design.

It does NOT fire when no other step has ever run (a plan whose first steps fail
is a plan for the planner), when the stuck step is the only one left, on an
idle or no-progress stall (no step to name), or after `MAX_SKIPPED_PLAN_STEPS`
(2) — then the stall ends the build exactly as before. `test_retry_escalation`
drives the real builder through all four.
## A JSON slip with one reading is mended, not sent back to the model — 2026-10-10

`get_agent_decision`'s repair pass is a whole model call: the raw output and
the error go back to the model to be retyped. Instrumented on a 2026-10-10
kernel run, it fired twice in one build, both times for the builder, and both
times for something with exactly one reading:

- a `// outer face at Z=0` comment after a value;
- an action object whose closing brace was missing before the next action
  began (`"args": {...},` then `{"action": ...`), with the missing brace typed
  at the very end of the reply instead, and a trailing comma in between.

A baseline earlier the same day needed the pass three times out of 23 calls
(twice for the planner, once for research), whose raw outputs were not kept.

`_try_loads` now mends after the backslash fix (`_mend_json`): comments and
trailing commas outside strings are dropped; after a comma inside an object a
`{` cannot begin a key, so a `}` is inserted before that comma (at most
`MAX_JSON_MENDS` times); and closers left over after a complete object are
dropped. The original decoder error is still what is reported when nothing
parses, and anything a mend gets structurally wrong still has to pass
`parse_agent_output`'s shape validation, so it takes the model repair exactly
as before. `test_model_contract` replays both outputs.

**Arithmetic, and one fresh answer.** A later live Pi 5 run lost its first
plan — and the whole run, at the Design stage — to "Expecting value ... column
42" in the planner's answer and again in its repair: a value written as
arithmetic (`"value_mm": 85 + 2*2.5`) is the likely shape, since the planner is
told to derive every figure from the ones beside it, and the repair is told to
keep every value as it was. `_mend_json` now evaluates a numbers-and-operators
expression in a value position (`_arithmetic_value`, an `ast` walk over + - * /
and parentheses only); one with a NAME in it is left for the model. And when
the answer AND its repair are both unreadable, `get_agent_decision` asks for
ONE fresh answer to the same prompt before raising; the error that remains
quotes the line each attempt choked on (`_near`), so the next one can be
diagnosed from the summary. `test_contracts` counts three call sites routed
through `model_for` now: first call, repair, fresh answer.
## A stalled build that left nothing is not reviewed — 2026-10-10

A kernel run's builder rewound to before plan step 1 to move two screw holes,
which deleted every feature, and then stalled. `build_and_review` called
`stage_analysis` on the empty design regardless: the inspector was handed
"Bodies: none", spent a vision call, and PAUSED to ask the user whether that
was really so — and only after the answer did the user get the
accept/abort/describe question the stall had already earned.

A stalled geometry build whose state has no bodies now skips the analysis: the
issue is the stall itself ("The build left no geometry at all: ..."), and the
reason the user reads says there is no part to review. A stalled build that
did leave a part is reviewed exactly as before. `test_retry_escalation` drives
both through the real `build_and_review`.
## A rewind that empties the design is refused once — 2026-10-10

A kernel run (a wall holder for a TV remote) had its base, pocket and lip built
and two screw holes failing. The builder rewound to before plan step 1 "to fix
the screw hole placement" — deleting every body and the parameters with them —
and then stalled. After 36 minutes the run ended with an empty design, and
nothing was left that setting the failing step aside could have saved.

`_rewind` now refuses, ONCE, a rewind that would leave the design with no
geometry: one where every recorded action before the rewind point is
`[user_parameters]` while bodies exist now. The refusal names the failing plan
steps and the steps it can rewind to, and says to rewind only as far as the
step that is wrong or build it another way on what is there. Asked again, it
runs — the first body really can be what is wrong — the way a first
`unknown_action` on a build that has built something is refused once and then
honoured. `test_actions` covers the refusal, the second asking, a rewind that
keeps geometry (runs at once), and one that would leave only parameters.
## A failure that is only "it is already there" is counted built — 2026-10-10

A live Pi 5 case cut its front port slot at builder step 12 (100% of the
expected volume removed). Two rewinds and two rolled-back batches later the
builder had lost track of it and re-sent the IDENTICAL cut five times. Each
"removed nothing" — the opening was already there — each counted as a
failure, the stall guard fired, and the set-aside (see above) recorded as
unbuildable a step that was in the part; the summary told the user the front
slot was missing.

`ctx.recipe` is every catalog action this build ran that is still applied: a
failed batch's undo and a rewind both strike theirs out (`_forget_from`). So
when an action FAILS and an identical one — same action, same slots — is still
in the recipe, it can only have failed by finding its own work done, and the
failed script was rolled back. `_execute` records it as a success marked
`already_built`, tells the builder ALREADY BUILT and to move on, and does not
add it to the recipe again. Only failures are reinterpreted, so a duplicate
that SUCCEEDS is untouched, and after a rewind removes the original the same
action's failures are real failures again. `test_retry_escalation` drives both
through the real builder.


## A finishing step refused twice is set aside at once — 20261012_032709

That live Pi 5 run built its case in 0.2 minutes: the harness built every
laid-out post, pilot, opening and the header slot. It then spent about eight
more minutes on the plan's own fillets. The builder tried R1, R2 and R0.8 on a
shelled 1.8 mm box with six openings in it, and the kernel refused each one
with "resending this cannot succeed". Two undos and two rewinds followed
before the stall guard set the step aside. Edge breaks are the most-failed
actions on a shelled box: about a third of their logged attempts on an
`[enclosure]` base or lid failed, against about a tenth elsewhere. A part left
unbroken is still the part.

Two things kept the stall guard from helping sooner. It waits for
`STALL_CONSECUTIVE_FAILURES` (5) or `STALL_REPEATED_ERROR` (4), and a builder
that changes the radius each time never repeats the same error. And
`_step_to_skip` only sets a step aside when another unbuilt step is left,
while a plan's finishing pass is usually its last step.

`_finishing_to_skip` sets a `fillet_edges` or `chamfer_edges` step aside as
soon as it has failed `FINISH_FAILURES_TO_SKIP` (2) times, last step or not,
and the builder's next prompt says so. `test_retry_escalation` drives the real
builder with a last-step fillet that fails at R1, R0.8 and R0.5. The step is
set aside after the second refusal and the build ends `done`; with the rule
removed, nothing is set aside.

## The harness's laid-out steps find the box's real bodies — 2026-10-12

The Pi 4 rerun (20261012_120658) was the first case for a second board to get
its posts, ports and header laid out from the drawing. Every one of the 16
laid-out steps failed: "no body named 'Base'. The design holds ['BaseBody',
'LidBody']". The plan's `[enclosure]` step read "-> base body 'BaseBody', lid
body 'LidBody'". The builder passed those names as the box's base and lid body
slots, while the layout had targeted the slots' defaults. The
header slot was set aside, and the inspector failed the part for missing it.

`_run_harness_actions` now resolves each laid-out step's `body_name` against
the design as it stands (`_box_body`). It keeps the name if a body has it;
otherwise it uses the one body whose name contains it, so 'Base' finds
'BaseBody'. It never guesses between two candidates. `test_kernel_pipeline`
drives the real `run_builder` against the real kernel with a builder that
names the box 'BaseBody'/'LidBody': all 15 laid-out steps build. Without the
lookup, 15 of 15 fail, which is the live failure exactly.

## A rewind hands the laid-out steps back to the harness — 2026-10-12

The Pi 4 case 20261012_124230 passed 92 of 92 checks against the board's
drawing after its first build. The inspector then failed it on three false
objections, and the critique asked for screw bosses and port openings that
were already there. The builder rewound to before plan step 11, the first
port opening. The laid-out steps are the harness's to build, and it only
built them once the box step had been claimed in the same run. A rebuild
never claims the box (it is already standing), so nothing rebuilt the ports.
The builder failed five scripts in a row trying, the stall guard stopped it,
and the part it finished with passed 20 of the 92.

A successful rewind now queues every laid-out step at or after the step it
rewound to. When the box step comes before that point (the box is still
standing), they run on the very next turn whatever this run has claimed.
When the box was rewound too, they wait for it as they do on a first build.
`test_kernel_pipeline` builds a Pi 5 case in the real kernel, then runs a
second `run_builder` on the same context whose builder rewinds to the first
port and calls done. Every post, port and the header slot come back. Without
the queueing the probe reads posts True, ports and header False, which is
the live failure exactly.


## The same failed call on the same design is refused, however long ago — 20261013_154755

The identical-script refusal compared a script only with the LAST one that
ran. 20261013_154755's builder failed a volume-button pocket at entry 20 (the
batch rolled back), rewound to plan step 5, rebuilt the eight steps before it
exactly, and sent the same batch again. Entry 40 failed with the same error on
the same design, and twenty successful scripts between the two hid it.

Every failed script now records the design it ran on (`ran_on`,
`pipeline._design_key`: each body's name, volume and bounding box, the
timeline's length, the parameters by name and value). A rolled-back batch
rewrites `state_digest`, so the key is kept separately. A script identical to
an earlier failure on an identical design is refused before it runs, with that
failure's error quoted. A script that failed on a design that has since moved
still runs. A fake design that does not move on success is not one: the
interleave test's fake now adds a timeline feature on success, which is what
any script that changes something does.



> **2026-10-23:** the default `NVIDIA_MODEL` changed from `nvidia/nemotron-3-super-120b-a12b` to `nvidia/nemotron-3.5-super-vl-120b-a12b`; the old id began returning 404 `Not found for account` on the project's key. Figures above describe runs on the old id.
