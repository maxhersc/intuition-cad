# Fix plan: everything the CAD-interface research found

*Written 2026-11-26 for myself, to survive a context compaction. Keep this file
whole. Results are in `benchmark/research/REPORT.md`, the method in `CAD_RESEARCH.md`,
related work in `benchmark/research/related_work.md`.*

## NOW: the exp3 plan (written 2026-11-27 evening, before a /compact; keep whole)

**State at writing.** HEAD `abbb224` on `claude/output-quality-research-b92973` (nothing pushed).
The owner used a banked reset of the weekly limit. Two jobs were running when this was written:
- **exp3 batch** (started ~evening 2026-11-27): `python3 -m benchmark.experiment run --root
  /Users/Shared/athena-bench/exp3 --briefs jewellery-box arm-payload gearbox shelf-bracket-load
  --arms program program-review b123d-python --reps 5 --parallel 3 --prompt compact`, log
  `/Users/Shared/athena-bench/exp3b.log` (ends with `FINISHED`). It skips the 9 runs already done
  and reruns the 21 cut ones (moved to `exp3_excluded/ratelimited`), then gearbox and
  shelf-bracket-load: 51 runs. If a limit hits, the log says `LIMIT` and `HELD`, with the reset
  time; rerun the same command with `--retry-cut` after it.
- **full suite** on `abbb224`: `caffeinate -is python3 tests/run_tests.py`, log
  `<scratchpad>/suite_final.log` (scratchpad = /private/tmp/claude-502/-Users-Max-Documents-GitHub-ai-cad--claude-worktrees-output-quality-research-b92973/22455ea9-9496-4371-998d-15f0fbc8a70c/scratchpad).
  If either job is gone after the compact (it may be), check its log's end; rerun what did not finish.

**Update 2026-11-27 night.** Suite: 172/176, the four fixed in cb80694 (arm run tests pinned to actions, dispatch fake, fake DNS in one research check). exp3b FINISHED with no limit, but a DNS outage killed 28 runs after 1 turn ("API Error: Can't reach the API server (ENOTFOUND)"); the runner now cuts those as `apierror` (cut_reason, own commit) and they were moved to `exp3_excluded/apierror`; rerun log `/Users/Shared/athena-bench/exp3c.log`. Opus cell failed: `claude` 2.1.241 is too old for Opus (needs 2.1.280+, `claude update`, owner's call); its 4 runs are in `exp3opus_excluded/apierror`. Scored so far (32 valid runs): no item fails in every run; one gearbox run has no joints.json because `run_output.joints` timed out at 60 s (raise it AFTER the rerun ends, not mid-batch). Owner ratings: 6 of 30 (p30 4: "should look sleek and optimized for weight and strength"). Proposed to the owner: generative design as FEA `stress` -> `optimize` over P -> topology as guidance (card task_bd04b2c0).

**Update 2026-11-27 late.** All 60 exp3 runs valid (28 outage reruns done, log exp3c.log); scored; table in benchmark/research/exp3_table.txt. Headline: program >= build123d on every brief (jewellery-box 0.90 vs 0.70; shelf 1.00 vs 0.98); program-review no better than program and 1.5-2.5x the tokens (gearbox 0.78 vs 1.00). joints timeout raised to 180 s (a043116). Looks judge hit the 5-hour session limit (resets 6:30pm Toronto) partway: rerun `python3 -m benchmark.looks judge --root /Users/Shared/athena-bench/exp3` (it skips parts already judged unless --force; check that judged-but-cut parts are not kept as verdicts). Still to do: steps 5 (rest), 6, 7, 8; Opus cell waits on `claude update` (owner asked).

**Update 2026-11-28.** Steps 1, 2, 3, 5 (judge), 6, 7 done: 60 valid runs, judge re-run on the 32 limit-cut parts (looks.judge_run now re-judges a saved error), two gearbox runs recovered by benchmark/research/replay_joints.py, REPORT section "exp3". Program 0.97 (0.95-0.98), review 0.94, build123d 0.91; review costs 1.65x tokens for nothing; looks 1.8/5 everywhere (uncalibrated). Step 4 done after `claude update` (owner said yes; 2.1.332): Opus program-review 3/4 full sheets, $0.64 a run, looks 2/5, in REPORT. Left: calibration (owner 6/30 rated).

**Steps, in order**
1. **Suite.** Read `suite_final.log`: every module PASS. Fix any failure (likely a pin on a
   changed prompt or a module that drives the typed MCP tools and needs
   `os.environ["AI_CAD_AUTHORING"] = "actions"`). Commit.
2. **exp3 batch.** When `FINISHED`: `python3 -c "from pathlib import Path; from benchmark import
   experiment as e; print(e.move_cut(Path('/Users/Shared/athena-bench/exp3')))"` (cut runs aside),
   then `python3 -m benchmark.experiment score --root /Users/Shared/athena-bench/exp3` and `table`.
   Look at every new brief's failures per item (`score.json`), as was done for `outside`: an item
   that fails in EVERY run and setup is probably a scorer or brief reading, not the agents. Check it
   against the part (render it) before calling it the agents' fault; fix the scorer the same way
   (accept either honest reading, say which), test it with break-on-purpose, rescore.
3. **Rerun what was cut**, with `--retry-cut`, within the limit (about 40 Sonnet runs per 5 h).
4. **Opus cell.** Small: `--arms program-review --model opus --reps 2` on jewellery-box and
   arm-payload into `/Users/Shared/athena-bench/exp3opus` (4 runs). Opus uses the limit fast.
5. **Looks judge.** `python3 -m benchmark.looks judge --root /Users/Shared/athena-bench/exp3`
   (about $0.22 a part through claude -p; every score UNCALIBRATED). Then check the owner's
   ratings: `ArtifactData list` on https://claude.ai/artifact/XqCvdhimUX8ghdpRnrqjjB collection
   `ratings` (5 of 30 rated at writing: p01 4, p02 2, p03 2, p04 2, p05 4, notes about real motor
   mounts, rounded corners, a finger cutout). With 20 or more rated: write them to
   `benchmark/research/looks/owner_ratings.json` as `{part: {score, recognisable?, ...}}` and run
   `python3 -m benchmark.looks calibrate benchmark/research/looks/owner_ratings.json
   benchmark/research/looks/rating_key.json`; it writes `benchmark/research/looks/calibration.json` (trusted when
   Spearman >= 0.6 and mean difference <= 1). Do not call judge scores findings until trusted.
6. **Analyze.** `python3 benchmark/research/analyze.py /Users/Shared/athena-bench/exp3 --json
   benchmark/research/exp3_analysis.json` (items, full sheets, done-on-failed-sheet, looks). Render a contact
   sheet of one run per brief x setup (the script pattern in `benchmark/research/renders/exp3_first.png`'s
   commit: render via a kernel with AI_CAD_KERNEL_UNFENCED=1, iso + front) and save it to
   `benchmark/research/renders/exp3.png`.
7. **REPORT.** Add an exp3 section to `benchmark/research/REPORT.md`: the question (program vs review vs
   build123d; person-voice briefs; looks), exact conditions (Sonnet 5.5, compact prompt for
   build123d, product prompt + review note for program arms, n per cell), results with
   uncertainty, the two scorer fixes made from agent behaviour (`outside` two readings; any more),
   cost (review = 2-3x tokens in the first 9), what is untested (looks uncalibrated, Opus n=2,
   library parts not exercised by arm-payload because its brief asks for block servos), and next
   steps. Update `CAD_RESEARCH.md` only if the method changed. Update this plan's Progress.
8. **Tell the owner** in plain words: what exp3 shows, with the picture, and what still waits
   (calibration needs their ratings). Ask before: making the design review a default, pushing,
   opening PRs (FIX_PLAN 5: ask how to split the branch first).

**Facts worth keeping**
- Product default now: `AI_CAD_AUTHORING=program` (one FreeCAD Part program = the design;
  `program_recipe.py`, `kernel/athena_kernel/program.py`, `finish.py`, `library_part`).
  `AI_CAD_DESIGN_REVIEW=1` adds `intent`/`critique` and gates `done`. Typed-tool test modules pin
  `AI_CAD_AUTHORING=actions`.
- Research arms (`ATHENA_ARM`) still get the typed tool list; product arms in
  `benchmark/experiment.PRODUCT_ARMS`.
- Briefs: `jewellery-box`, `arm-payload` (BENCHMARK 3.3), `shelf-bracket-load` (3.4; NOT
  `shelf-bracket`, which is baseline brief 5), `gearbox` (3.5). `size/outside` reads body or
  whole part.
- Runner: `_LIMITED` includes "weekly limit"; `--retry-cut`; HOLD after the first cut run.
- Never commit the untracked `one_agent 2.py` / `* 2.png` (old sync duplicates); always
  `git add` explicit paths.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Progress (2026-11-27)

Done, each with tests and a break-on-purpose run:

| Item | Commit | What |
|---|---|---|
| P1 | 27a6a6c | full suite on HEAD: 162/162 modules, 14,319 assertions. The first run found two tests the fit change broke (kernel signature contract, gate prompt); fixed: a slot's replay default must equal the kernel's default |
| P2 | 914df58 | D5 silent when two parts hold bodies or a joint links parts; D1 counts a tangent edge as a fillet (kernel: filleted box 8, box/cylinder/hole/chamfer 0) |
| P3, P4 | 61a6ee5 | `hinge` / `pin_socket` require `clearance_mm` (`Slot.replay_default` keeps old recipes building); joint slots say which part MOVES, `moving=` / `fixed=` aliases; `tests/test_fit_and_joint_slots.py` |
| P6 | 5029139 | both `test_backend` failures came from the rename 426a3a9 (fail on base 60a9fec too): test fixed for the revert name, `backend.WORDS` learned "intuition" |
| P5 | (no code) | live probe, Sonnet via `claude -p`, product server: the compact prompt arrives whole (last sentence quoted, not truncated), and `done` / `give_up` / `expect` / joint / clearance rules are read from the tool descriptions. $0.21 |
| B2 | 939db9c | `is_flat`, `circle_of`, `cone_about` in `benchmark/measure.py`; every fixture scored again as its B-spline twin (14 twins failed before) |
| B3 | fc659a6 | BENCHMARK.md §3 says how B-spline faces are read; the other approximations were already in §3.1–3.2 |
| B4, B5, B6 code | a08882f | limit hold + reset words, `--retry-cut`, `build123d-mcp-checks` arm (not run), table widths; analyze: full sheets, overclaims, sensitivity; `tests/test_experiment.py` |
| Housekeeping | e067612 | CLAUDE.md Layout line |

Not done: B7 (competitor joint records, low priority).

### Owner decisions (2026-11-27) and what followed

- **P7 fence:** merged (0fd2ade); `ATHENA_SCRIPT_SANDBOX` is gone, every agent script is fenced.
- **P8 path:** owner asked to discuss; outcome: build program-as-recipe on **FreeCAD Part** now
  (BUILD123D.md is the build123d variant, not built); build123d stays a research arm.
- **B1 briefs:** owner found the briefs too specific. New briefs are written the way a person
  asks and scored on function: `jewellery-box`, `arm-payload` (merged, subagent),
  `gearbox`, `shelf-bracket` (subagent worktree `worktree-agent-a1afed3ecac8df242`, resumed
  after a usage-limit stop; merge and run its tests when it reports).
- **Looks:** parts looked like diagrams. Built: finishing helpers (`finish.py`), library parts in
  programs (`library_part`; SG90 / horn numbers / NEMA 17 sourced by a subagent, merged), the
  design review gate (`AI_CAD_DESIGN_REVIEW=1`, intent + look + critique), and the looks judge
  (`benchmark/looks.py`). Rating page for the owner: https://claude.ai/artifact/XqCvdhimUX8ghdpRnrqjjB
  (db collection `ratings`, docs p01..p30, keyed by `benchmark/research/looks/rating_key.json`; 5 rated at
  13:30). When most are rated: dump them to `benchmark/research/looks/owner_ratings.json` as
  {part: {score, marks...}} and run `python3 -m benchmark.looks calibrate
  benchmark/research/looks/owner_ratings.json benchmark/research/looks/rating_key.json` (about $0.22 a part).
- **Program-as-recipe:** 0960c98 (+6eaca85 library parts). Default `AI_CAD_AUTHORING=program`.
- **exp3:** product arms `program`, `program-review` (3409d54). Pilot `/Users/Shared/athena-bench/exp3pilot`
  (2 runs, both done; review 7/8, plain 5/8). Batch `/Users/Shared/athena-bench/exp3`:
  jewellery-box, arm-payload x program, program-review, b123d-python x 5 (log `exp3.log`).
  Still to run: gearbox and shelf-bracket once merged; an Opus `program-review` cell
  (`--model opus`, small); the looks judge over every exp3 run; rescore, analyze, REPORT §.
- **exp3 first batch (2026-11-27 afternoon):** the account hit its WEEKLY limit (resets
  Dec 1, 4am Toronto) after 9 of 30 runs; the other 21 are in `exp3_excluded/ratelimited`
  (rerun with `--retry-cut` after the reset). Done: arm-payload r1 x 3 setups (12/12 each);
  jewellery-box r1-r2 x 3 setups (program 0.94, review 0.81, build123d 0.81 after the
  two-reading `outside` fix f419aa0). Review costs 2-3x the tokens; no gain seen in 9 runs.
  Picture: `benchmark/research/renders/exp3_first.png`. Blocked until the reset: the remaining runs,
  gearbox and shelf-bracket-load runs, the Opus cell, and the looks judge (it uses claude -p).
- Untracked `one_agent 2.py` and three `* 2.png` in the worktree are old sync duplicates, not ours:
  never commit them (use explicit `git add` paths).

## 0. Where things are (read first)

**Checkout and branch**
- Worktree: `/Users/Max/Documents/GitHub/ai_cad/.claude/worktrees/output-quality-research-b92973`
- Branch: `claude/output-quality-research-b92973`. Base is `60a9fec` (origin/main
  at the start). 41 commits on top; HEAD `fcad583`.
- **Nothing is pushed and there is no PR.** Commit, push or PR only when the
  owner asks. Commit messages end with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

**Merged into this branch**
- `claude/mcp-swarm` (3c1653e, from the MCP session `local_1a38e4b2…`): the
  benchmark launcher, `--run-dir`, `B-mcp`.
- `claude/agent-sim-tools-d5278e` (0c082fa, session `local_61a7f048…`): the
  `simulate` tool plus `mechanics.py` and `structural.py`. The owner asked for #3.
- Subagent branches: `worktree-agent-a0eeb66067ffbfd50` (robot-arm scoring) and
  `worktree-agent-a243b13f86da1a109` (robot-arm-4, quad-frame-open).

**Not merged**
- `claude/exciting-fermi-d9b42c` (1c1f539, session `local_2aa1990b…`): fences
  agent scripts to math, FreeCAD and kernel names. It overlaps my
  `ATHENA_SCRIPT_SANDBOX` code in `kernel/athena_kernel/server.py`. **Merge only
  if the owner says so.**

**Run data** (`/Users/Shared/athena-bench`)
- `exp1/`: 44 runs. `exp2/`: 51 runs. `*_excluded/`: runs set aside (usage
  limit, pre-fix).
- Logs are `*.log`. Each run folder holds `transcript.jsonl`, `claude_run.json`,
  `part.step`, `state.json`, `joints.json`, `run_output.json`, `arm.json`,
  `score.json` and `result.json`.
- **Runs must live outside the home folder**: `benchmark_launch` refuses a run
  folder under `~/.claude`.

**Environments**
- `~/athena-bench/_venvs/b123d` (build123d 0.13, 743 MB) for the `b123d-python`
  arm (`ATHENA_BD_PYTHON`).
- `~/athena-bench/_venvs/b123dmcp` (1.3 GB) holds the competitor's
  `build123d-mcp`. Its source is in `~/athena-bench/_vendor/build123d-mcp`
  (`ATHENA_BD_MCP`).

**Model access**
- `claude -p` uses the owner's login. Check with `claude auth status`; if
  logged out, ask the owner to run `claude auth login`.
- **The 5-hour usage limit is hit at about 40 runs.** A cut run's
  `claude_run.json` `result_text` says "You've hit your session limit".
  `experiment.cut_off()` leaves those out of the tables.
- To rerun a cut run, move its folder to `*_excluded/`. **Match "session limit",
  not "limit"**: a real run once said "joint limit" and was moved by mistake.

**Commands**
```bash
python3 -m benchmark.experiment run --root /Users/Shared/athena-bench/expN --briefs B... --arms A... --reps 3 --parallel 4 --prompt compact
python3 -m benchmark.experiment score --root ... [--force]     # rescore after any scorer change
python3 -m benchmark.experiment table --root ...
python3 benchmark/research/analyze.py /Users/Shared/athena-bench/expN --json benchmark/research/expN_analysis.json
python3 -m benchmark.scorer benchmark/sheets/<brief>.json --run <run folder>
caffeinate -is python3 tests/run_tests.py           # the full suite: NOT YET RUN on HEAD
python -m ruff check . --select F,E9
```

**Running things**
- Run long jobs detached (`nohup … &`, or `run_in_background`) and watch the
  log with Monitor. A shell `&` inside the Bash tool did survive.
- Monitors expire after 30 minutes; re-arm them.
- Starting a FreeCAD driver script: `"$KF" -c "exec(open(path).read())"`, where
  `KF=$(python3 -c "import kernel_client;print(kernel_client.find_kernel())")`.
  A bare script path printed nothing.

## 1. What is built (do not rebuild)

**Arms** (`benchmark/arms.py`; `ATHENA_ARM` selects one in `athena_mcp.py`; with
none set, the server is the product)
- exp1 arms: `typed`, `kernel-python`, `geom-python`, `freecad-python`,
  `b123d-python`, `geom-layout`, `geom-feedback`.
- exp2 arms: `freecad-sim`, `freecad-plus`, `freecad-gate` (the gate adds a
  `waive` tool).
- The competitor `build123d-mcp` is launched by `benchmark/experiment.py`
  (`_competitor`).
- `ATHENA_PROMPT=compact` gives the shared exp2 prompt (`arms.COMPACT`).
  `ATHENA_BRIEF` carries the brief text for the nudge and the gate.

**Kernel**
- `kernel/athena_kernel/geom.py`: whole-design programs, `file_breps` for
  build123d, layout checks.
- `kernel/athena_kernel/plus.py`: frames, explicit joints, measurements,
  `require`.
- `server.py`: `with_assembly`, `with_plus`, `ATHENA_SCRIPT_SANDBOX`, and the
  names `geom_program`, `geom_file_breps`, `plus`. `llm.KERNEL_SCRIPT_GLOBALS`
  lists those names.

**Other modules**
- `benchmark/research/b123d_runner.py`: the build123d process.
- `benchmark/brief_terms.py`: numbers and directions in a brief, found with no model.
- `benchmark_launch.launch(..., extra_env=, system=)`: the arm's whole prompt
  goes in as the system prompt.

**Product fix already in**
- `athena_mcp.instructions()` is compact: 1,097 characters, under `MCP_LIMIT`
  1,900, pinned in `tests/test_athena_mcp.py`.

**Scorer fixes already in** (both experiments rescored with them)
- extent by faces takes the outermost large face;
- the lid-seat rim is the highest level of upward faces that together span the
  body;
- openings compare sizes either way round;
- `cylinder_of()` fits any surface, so B-spline holes count.

**Briefs and sheets** (`benchmark/briefs.py`, `benchmark/sheets/`): `hinged-box`,
`quad-frame`, `robot-arm`, `robot-arm-4`, `quad-frame-open`.

**Tests added**
- `test_kernel_geom` (22), `test_kernel_arms` (65),
  `test_kernel_freecad_plus` (30);
- `test_robot_arm_sheet`, `test_robot_arm_4_sheet`, `test_kernel_robot_arm_run`,
  `test_kernel_robot_arm_4_run`;
- `test_quad_frame_open_sheet` (70, with the nurbs and slots-along-Y variants).

## 2. Issues to fix in the product (do these, in this order)

**P1. Run the full suite on HEAD and fix what this branch broke.**
- `caffeinate -is python3 tests/run_tests.py`.
- Known failure before this work: `test_backend` ("'Intuition CAD ' names
  Intuition CAD's own CAD", "a revert carries its baseline unchanged"). Check it
  on `60a9fec` to prove it is not ours, then fix it (see P6).
- Done when everything passes, or what fails is shown to fail on the base too.

**P2. `design_checks` D5 and D1 read text, not the design.**
- **Evidence.**
  - D5 ("N separate bodies … nothing describes as multi-part") blocked every
    b123d quad-frame-open run, and a kernel-python robot arm.
  - The kernel-python agent got past it by reopening the run with a brief that
    said "multi-part".
  - D1 ("no fillet or chamfer") reads timeline entry names, so a fillet made in
    a program or script is invisible unless something logs it.
- **The workarounds in my arms** are `_plan_step`, `after_product_tool` and the
  geom `_USED` logging. Once the checks read the design, those are no longer
  needed. Keep them anyway (harmless), or remove them deliberately.
- **Fix D5** (`design_checks._body_count_findings`, around line 2582–2690):
  - silent when the bodies are filed in parts (`state["components"]`), or when a
    joint connects them;
  - read the brief only as a fallback.
- **Fix D1** (`_finishing_findings`, around line 8913): read fillets from the
  geometry, e.g. tangent edges or blend faces (`state.tangent_edges` exists per
  body). Keep the timeline as one signal, not the only one.
- **Tests** (`tests/test_design_checks.py`, which has false-positive coverage):
  - a parts-filed multi-body design with no plan text: no D5;
  - a fillet made by a script with no FilletFeature in the timeline: no D1;
  - break each fix on purpose and see it fail.

**P3. The hinge default clearance gives a fit outside common tolerances.**
- **Evidence.** `hinge` and `pin_socket` have `clearance_mm` default 0.35 mm per
  side (`fusion_actions.py` around lines 2717 and 2822; docs around line 879).
  That is 0.7 mm diametral. Both typed hinged-box runs failed pin-fit (brief:
  0.2–0.5).
- **Principle (owner agreed):** no defaults for fit-deciding numbers.
- **Fix.** Make `clearance_mm` required in the tool schema for new calls. Replay
  of an old recipe must still work: the recipe stores args, and a recipe saved
  without the slot keeps the old default on replay only. Check
  `pipeline._replay_entries`, `fusion_actions.normalise_args`,
  `kernel/athena_kernel/assembly.hinge` and `test_kernel` hinge cases.
- **Update the figures** in `docs/notes/assemblies-and-hinges.md`;
  `test_contracts` reads them.

**P4. `joint(component_one, component_two)` does not say which part moves.**
- **Evidence.** kernel-python exp1 r2 declared two joints backwards: 5 robot-arm
  items lost.
- **Fix.**
  - Reword the typed `joint` action's slot descriptions to say
    "component_one: the part that MOVES" and "component_two: the part it moves
    relative to".
  - Consider accepting `moving` / `fixed` as aliases (`fusion_actions.py` joint
    action; `assembly.joint`).
  - Keep the kernel's swap-when-grounded rule, but report it loudly (it already
    prints).
- **Test:** schema text and an alias call.

**P5. MCP prompt: verify live, and check tool descriptions carry the rules.**
- The compact prompt is pinned by length, but no live client has seen it.
- **Probe:** run `claude -p` with the product server (no `ATHENA_ARM`), and ask
  it to quote the end of the server's instructions and the `done` rules. Use the
  `/Users/Shared/athena-bench/_probe/cwd` method: `--mcp-config` pointing at
  `athena_mcp.py serve`, `--tools ""`.
- Make sure the `accept` / `done` / `check` / `script` tool descriptions in
  `one_agent.tools()` hold the rules the old prompt had (refusal while an item
  fails, `give_up`, `expect` on scripts).

**P6. `test_backend` failures** (see P1). Read the module, find the stale
expectation (brand name and revert), fix the code or the test, and say which.

**P7. Script sandbox: reconcile with the fence branch** *(owner decision)*
- `claude/exciting-fermi-d9b42c` and my `ATHENA_SCRIPT_SANDBOX` both restrict
  builtins in `server.handle_execute_script`.
- If the owner says merge: take the fence as the default for agent scripts, keep
  `geom.safe_builtins` for programs, drop the env switch or make it alias the
  fence, and re-run `test_kernel_arms`, `test_kernel_freecad_plus` and
  the fence's own test.

**P8. Authoring path for the product** *(owner decision; do not start without it)*
- **Evidence:** code arms reach about 0.86 at about 6× fewer tokens than typed
  tools (1.38 M vs 0.15–0.35 M a run).
- **Choice:**
  - FreeCAD `Part` plus the plus layer, in-process, no new dependency;
  - or build123d: a separate process, the 743 MB environment to bundle (minimum
    size unmeasured), BREP round trip.
- **What it touches:** `one_agent.tools()`; the recipe and `rewind` (a script or
  program becomes the recipe entry); `face_origin` / `face_edit` (map a picked
  face to a source line: not built); the app's bundle (`gui/make-release.sh`,
  `tools/stage_bundle.py`).
- **Keep:** explicit `moving=` / `fixed=` names, and no fit defaults.
- **Keep `simulate` agent-controlled.**
- **Drop:** the gate and the brief-term nudge in their current form (no gain).

## 3. Issues to fix in the benchmark and scorer

**B1. Two ambiguous items** *(owner decision)*
- **hinged-box `hinge-axis`** (0/32): the brief says "along the back edge", and
  every agent put the pin at the lid split, about 15 mm from an edge.
- **robot-arm(-4) `reach` direction** (27/29 failed): the brief says "straight
  out along +X" with no tolerance, and the sheet uses 10°.
- **Options:**
  - new versioned briefs that state the intent ("pin along the top back edge",
    "tip within 10° of +X"), leaving the old ones frozen for comparability;
  - or score both readings and report both.
- `BASELINE_BRIEFS.md` is still unsigned.

**B2. Planes made of B-splines.**
- `transformGeometry` (agents use it to mirror) turns every face into a
  BSplineSurface, planes included.
- **Code that still tests `type(f.Surface).__name__ == "Plane"`** in
  `benchmark/measure.py`:
  - extent by faces (`m_size_extent`), the rim (`m_interference_overlap`),
    `wall/faces`, `size/angle`, `present/*`;
  - and others: grep for `"Plane"`.
- **Fix:** add `plane_of(face)` beside `cylinder_of` (sample normals, all
  parallel; points on one plane), and use it at every `"Plane"` test.
- **Test:** a fixture with B-spline plates, e.g. `transformGeometry(App.Matrix())`
  on the hinged box or the frame plates. It must score as the original; break the
  fix on purpose.

**B3. Scorer approximations to document or improve** (from the subagents)
- sweeps sampled every 5° (a collision between samples is missed);
- servo matching axis-aligned only;
- the `bolted` item uses a one-hole pattern through at least 2 bodies (cannot
  tell which pair);
- `stack-holes` reads a plate plus a bored stand-off as two bodies;
- `strap-slots` picks the bottommost body by lowest z;
- `base-footprint` axis-aligned;
- `cylinder_of` span estimate about 350° for a full circle (fine against the
  270° threshold);
- sign choice in sweeps: the favourable sign, ties to +.

Most are acceptable. Note them in `BENCHMARK.md` §3.1–3.2 if not already there.

**B4. Analysis**
- The bootstrap over 2–3 runs understates uncertainty. Add to `analyze.py`:
  - per-run raw tables (already there);
  - a sensitivity table without named ambiguous items (done ad hoc in chat, not
    in the script);
  - full-sheet pass counts;
  - `done` overclaim per arm.
- Consider a mixed model or simply more runs (5 a cell) for the next decision.

**B5. Runner robustness** (`benchmark/experiment.py`)
- add `--retry-cut`: move limit-cut folders aside automatically and rerun;
- add a usage-limit pause: on a "session limit" result, stop launching and print
  the reset time;
- pass the competitor the same "declare checks" guidance as an extra arm, if the
  prompt confound matters (B6).

**B6. Competitor confound.**
- build123d-mcp ran with its own prompt, plus an export line. Our build123d arm
  ran with our harness prompt, measured acceptance list and `done` gate. The
  0.86 vs 0.77 gap is attributed to that harness, but prompt and gate were not
  separated.
- **Optional arm:** the competitor plus our compact prompt's acceptance paragraph
  (no gate). Or ours with no `accept` / `done` gate.

**B7. The competitor is not scored on the robot arms** (no joint records).
- Possible: ask it to end with a JSON block of joints, parse it in `_competitor`,
  and write `joints.json`, with body names matched to STEP solids by label.
- Low priority.

## 4. Research next steps (from REPORT §7; need owner go-ahead and run budget)

**R1. Engineering briefs, so arms can separate.**
- **The briefs:**
  - **Planetary or spur gearbox** with a stated ratio: score the ratio by
    driving the joints (`motion_link` / `gear_train`; the kernel has gears) and
    tooth interference through a turn.
  - **Bracket holding a stated load within a deflection:** score with a
    closed-form beam check on the section (`structural.py`). E and yield are
    given in the brief as the brief's own numbers, since sourced material
    values are not in the repo.
  - **Snap fit** with a stated interference and deflection.
  - **Arm holding a payload within servo torque:** state the rating in the brief
    (SG90 torque is not sourced in `parts/`).
- **Each needs:** a sheet, scorer kinds if missing, a hand-made passing design
  and failing variants, tests, and break-on-purpose. Delegate sheet work to a
  Sonnet subagent in a worktree, as before (it worked well).

**R2. Ambiguity step before building.**
- A tool or first step that lists the brief's requirements with no stated
  tolerance or with two readings, and asks.
- The benchmark has no `ask_user`, so give each brief an answer file the runner
  serves when asked (the sheet's intended reading). Only an agent that asks gets
  the answer.
- Compare against no step, on hinge-axis and reach.

**R3. Tests written apart from the builder.**
- A separate `claude -p` call with no tools, given only the brief, writes the
  acceptance items with fixed tolerances (`accept` JSON, or `require`
  expressions).
- The harness loads them, locked: the builder cannot re-declare or waive them.
- Compare against the builder writing its own.

**R4. Other models.**
- Haiku through `claude -p` works today (`--model haiku`).
- The app's Gemini needs an in-app driver (the one agent through
  `tool_backend.py` with the provider in `provider_store`); `benchmark/` has no
  such driver yet.

**R5. Sample size:** 5 runs a cell for any decision.

## 5. Housekeeping

- **CLAUDE.md Layout lines** for the new modules: `benchmark/arms.py`,
  `benchmark/brief_terms.py`, `kernel/athena_kernel/geom.py` and `plus.py`,
  `benchmark/experiment.py`, `research/` (`b123d_runner.py`, `analyze.py`,
  REPORT, FIX_PLAN), and the `ATHENA_ARM` research mode in `athena_mcp`.
  `test_contracts` reads CLAUDE.md, so run it after.
- **Before any PR**, ask the owner how to split the branch. It mixes the MCP
  merge, the sim-tools merge, research arms, scorer fixes and product fixes.
  The product fixes (P2–P5) probably deserve their own PR off main.
- **Memory** (written 2026-11-26): run folders outside the home folder;
  Claude Code's ~2k cap on MCP instructions; usage limit around 40 runs.
- **Report corrections already made:** the exp1 strap-slot failures were a
  scorer bug, not the agents.

## 6. Order

1. P1 (suite), P6.
2. P2, P3, P4, P5, then B2 and B4/B5. These are code-only, no owner input, and
   each gets tests and break-on-purpose.
3. Ask the owner, in one message:
   - P7 merge the fence?
   - P8 FreeCAD vs build123d as the product path?
   - B1 versioned briefs?
   - R1–R3 run budget?
   - how to split the PR(s)?
4. R1 briefs and sheets (subagent), then R2/R3 as arms, then exp3 on Sonnet at
   5 runs a cell. Rescore and update REPORT.md.
