# Which CAD system helps an AI agent design working assemblies best?

*Research report, 2026-11-26. Intuition CAD, branch
`claude/output-quality-research-b92973`. Every design was made by Claude Sonnet
5.5 through `claude -p` on the owner's subscription. Raw runs are in
`/Users/Shared/athena-bench/exp1`, the analysis in `research/analyze.py` and
`research/exp1_analysis.json`, and the method in `CAD_RESEARCH.md`.*

## Summary

- **On the three briefs tested, the authoring interface changes quality only a
  little, but changes cost a lot.** Pooled over briefs, the pass rate on
  measured items ranges from 0.79 (`typed`, today's product) to 0.86 (build123d
  and the small-API arm with feedback). Typed tools used **1.38 M tokens a run,
  against 0.23–0.34 M** for the code arms (4–6× more), for slightly lower
  quality.
- **The main hypothesis is not supported as stated.** Plain Python with a small,
  explicit geometry API (`geom-python`, 0.81) is not clearly better than typed
  tools (0.79; +0.02, CI −0.01 to +0.06). The libraries models already know did
  as well or better: **build123d 0.86 and FreeCAD's `Part` API 0.85**. So
  "familiar" helps most when it means a CAD library from the training data, not
  a new small API.
- **Explicit argument names matter.** The one serious authoring failure was in
  `kernel-python`: `joint(component_one, component_two)` does not say which part
  moves, and the agent declared two joints backwards (4/10 on the robot arm). The
  small API's `joint(moving=, fixed=)` had no such error in 10 assembly runs.
- **A declared layout did not help (0.78), and automatic measured feedback
  helped at most a little (0.86 vs 0.81).** Neither result is conclusive at this
  sample size (one or two runs per cell).
- **The open-source competitor, build123d-mcp as it ships, matched or beat every
  arm on the two briefs it could run** (0.64 hinged box, 1.00 quad frame), at low
  cost. Intuition CAD's harness gave no measurable edge over it.
- **The biggest problem is not authoring: it is self-verification.** Every run,
  in every arm, said `done`. Only 12 of 44 runs met every countable item. The
  agent checks the sizes it chose, not the requirement that decides whether the
  part works.
- **The machine briefs were too easy to separate the arms.** On the specified
  quad frame and robot arm every arm scored 0.90–1.00. The interesting frontier
  is open-ended briefs, where the agent must choose the layout. They were not
  tested.

## 1. Research question and hypotheses

**Question.** Hold the model, briefs, checking tools, `done` gate and budget
fixed. Which way of authoring geometry gives an AI agent the most working
mechanical assemblies?

| | Hypothesis | Result |
|---|---|---|
| H1 | Plain Python with a small explicit API beats typed action tools | **Not supported**: +0.02 (CI −0.01 to +0.06) |
| H2 | It beats Python over the same kernel operations (`kernel-python`) | **Supported, weakly**: 0.81 vs 0.67, driven by one run's joint-direction error |
| H3 | A library from the training data (build123d) does at least as well | **Supported**: 0.86 vs 0.81; FreeCAD `Part` 0.85 |
| H4 | Declaring a layout first improves machines | **Not supported**: 0.78 vs 0.81 |
| H5 | Frequent measured feedback improves results | **Inconclusive**: 0.86 vs 0.81; the gain is one hinged-box run |

## 2. Sources and related work

The full survey is in `research/related_work.md`. What matters here:

- **No paper holds the harness fixed and varies only the authoring interface.**
  CADSmith ([arXiv 2603.26512](https://arxiv.org/abs/2603.26512)), CADTestBench
  ([2605.07807](https://arxiv.org/abs/2605.07807)) and Hephaestus-CCX
  ([2605.17448](https://arxiv.org/abs/2605.17448)) all use CadQuery inside their
  own harness. Parametric CAD Bench v3 ([2611.02659](https://arxiv.org/abs/2611.02659))
  uses FreeCAD scripts. This study is the first controlled comparison we know of.
- **Measured feedback is the best-supported lever elsewhere.** FunCADBench
  ([2610.26861](https://arxiv.org/abs/2610.26861)) goes from 1/46 mechanisms to
  22/46 with diagnostic feedback, and to 0/46 with binary pass/fail. Our feedback
  arm leans the same way but is not significant.
- **Published Claude numbers cannot be compared directly.**
  - Hephaestus-CCX reports 10.7–23.4 % of requirements met for Opus 4.7 and
    Sonnet 4.6 on multi-part FEA-checked parts.
  - Parametric CAD Bench v3 reports 61 % for Claude Code + Opus 5.5 on single
    FreeCAD parts.
  - No public Sonnet 5.5 result exists. Our 0.67–0.86 item pass rate is on our
    own three briefs, with a different scorer. It is not comparable to either.
- **Competitors.**
  - **Zoo** (Text-to-CAD, Zookeeper, KCL) needs an account and runs its own model.
    It was left out at the owner's choice, and public material gives no
    assembly benchmark to compare.
  - **AdamCAD/CADAM** outputs meshes, so it cannot be scored on B-rep.
  - **Fusion MCP** needs Fusion, which was removed from this project.
  - **build123d-mcp** (Apache-2.0, the most mature open CAD MCP found) was run
    as it ships.

## 3. Experiment design and exact conditions

**Model and client.** Every run used Claude Sonnet 5.5
(`claude-sonnet-5-5`, confirmed in every run's init event) through `claude -p`
2.1.241, on the owner's login, with no API key. The client offered only the
server's tools (`--tools ""`, `--allowedTools mcp__<server>`, `--strict-mcp-config`,
`dontAsk`), an empty working folder and no project context. A run was refused if
any other tool was offered. Limits were 120 turns and 45 minutes; no run reached
either.

**One server, eight arms** (`research_arms.py`, `ATHENA_ARM`):
- **Harness.** Every Intuition CAD arm had the same harness tools (`begin`,
  `state`, `part`, `measure`, `accept`, `check`, `done`, `render`), the same
  `done` gate, and the product prompt word for word, apart from its build
  paragraphs.
- **Prompt delivery.** The whole prompt went in as the system prompt (see §4,
  finding 3).
- **Sandbox.** Agent code ran with no `open` and no imports beyond `math` (or
  `build123d`), because the scoring sheets live in this checkout.

| Arm | How the agent writes geometry |
|---|---|
| `typed` | today's product: 60 typed action tools, plus `script` and `rewind` |
| `kernel-python` | Python calling the same kernel functions the typed tools call (`ops.<action>(...)`) |
| `geom-python` | one whole-design Python program on about 15 explicit calls (`kernel/athena_kernel/geom.py`) |
| `freecad-python` | FreeCAD's own `Part` API, plus `make_part` / `make_joint` |
| `b123d-python` | a whole-design build123d 0.13 program, run in its own Python and filed into the kernel |
| `geom-layout` | geom-python, with joint axes and part envelopes declared first; programs held to them |
| `geom-feedback` | geom-python, with measured part overlaps and a sweep of every joint after every program |
| `build123d-mcp` | the competitor as it ships (47 tools, its own prompt), asked to export `final.step` |

**Briefs and scoring.** The scorer (`benchmark/scorer.py`, `measure.py`) shares
no code with Intuition CAD's checks. It runs in a fresh FreeCAD process on the
exported STEP, plus the joint records for the robot arm.

| Brief | What it is | Items counted |
|---|---|---|
| `hinged-box` | a base, a lid and a separate pin; size, walls, hinge axis, pin clearance, opens, closes | 7 |
| `quad-frame` | an 11-body 5-inch FPV frame; holes line up, slots, no overlap, props apart, volume | 13 (1 blocked by the sheet, left out) |
| `robot-arm` | 3 revolute joints on SG90 stand-ins; chain, axes, reach, servos on the axes, collision sweeps | 10 |

**Positive control.** A hand-written robot arm in the geom-python vocabulary
went through the same server and scorer and passed 10/10
(`research/reference/robot_arm_geom.py`).

**Runs.** There were 44 scored runs:
- two per cell for the five Intuition authoring arms on all three briefs;
- two for the competitor on hinged-box and quad-frame;
- two for geom-layout and geom-feedback on quad-frame and robot-arm, and one each
  on hinged-box.

Left out:
- 2 kernel-python runs made before a fairness fix (§4);
- 4 runs the subscription's usage limit cut off;
- an earlier 8-run pilot made with truncated prompts (§4).

**Measure.** The primary measure is the share of a run's countable items that
pass. Briefs weigh equally when an arm is pooled. Intervals are bootstraps over
runs within each brief. **With two runs a cell they understate the uncertainty**:
they are as wide as the spread seen, not as wide as the truth.

## 4. Results

### Quality

Items passed per run (each figure is one run):

| Arm | hinged-box | quad-frame | robot-arm | pooled (bootstrap 95 %) |
|---|---|---|---|---|
| b123d-python | 0.71 / 0.71 | 1.00 / 0.92 | 0.90 / 0.90 | **0.86** (0.84–0.87) |
| geom-feedback | 0.71 | 1.00 / 0.92 | 0.90 / 0.90 | **0.86** (0.84–0.87) |
| freecad-python | 0.71 / 0.57 | 1.00 / 1.00 | 0.90 / 0.90 | **0.85** (0.82–0.87) |
| build123d-mcp (competitor) | 0.57 / 0.71 | 1.00 / 1.00 | not run | 0.82 (0.79–0.86), 2 briefs |
| geom-python | 0.57 / 0.57 | 0.92 / 1.00 | 0.90 / 0.90 | 0.81 (0.80–0.82) |
| typed (product) | 0.43 / 0.57 | 0.92 / 1.00 | 0.90 / 0.90 | 0.79 (0.75–0.82) |
| geom-layout | 0.43 | 1.00 / 1.00 | 0.90 / 0.90 | 0.78 |
| kernel-python | 0.29 / 0.43 | 0.92 / 1.00 | 1.00 / 0.40 | 0.67 (0.55–0.80) |

Paired by brief against `typed`:

| Arm | Difference (95 % CI) | Briefs won / lost |
|---|---|---|
| build123d-mcp | +0.09 (+0.02 to +0.16) | 2 / 0 (2 briefs) |
| b123d-python | +0.07 (+0.03 to +0.11) | 1 / 0, 2 tied |
| geom-feedback | +0.07 (+0.03 to +0.11) | 1 / 0, 2 tied |
| freecad-python | +0.06 (+0.01 to +0.11) | 2 / 0, 1 tied |
| geom-python | +0.02 (−0.01 to +0.06) | 1 / 0, 2 tied |
| geom-layout | −0.01 (−0.05 to +0.03) | 1 / 1, 1 tied |
| kernel-python | −0.11 (−0.25 to +0.02) | 0 / 2, 1 tied |

Almost all of the separation comes from the hinged box. On the specified quad
frame and robot arm the arms are at a ceiling.

### Cost and speed

| Arm | M tokens a run | minutes a run |
|---|---|---|
| typed | **1.38** | 4.8 |
| kernel-python | 0.77 | 4.8 |
| geom-feedback | 0.34 | 4.4 |
| build123d-mcp | 0.30 | 2.4 |
| geom-layout | 0.30 | 3.8 |
| freecad-python | 0.27 | 3.8 |
| geom-python | 0.27 | 3.9 |
| b123d-python | 0.23 | 3.9 |

Tokens include cached input, which a subscription meters differently from new
input. The direction is robust: the typed tool list (about 86 k characters of
schemas) and its one-call-per-operation turns cost the most.

### Where runs failed, item by item

- **Hinged box: `hinge-axis` failed in every run of every arm (0/14).** Every
  design put the pin at the lid/base split on the back wall, about 15 mm from a
  box edge. The sheet asks for within 6 mm of an edge. This is ambiguous wording
  in the sheet, not an arm difference.
- **Hinged box: typed and kernel-python failed `pin-fit` and `wall` in both
  runs** (0/2 each); the code arms mostly passed them.
  - On pin-fit, typed called the catalog's `hinge` action without setting
    `clearance_mm`. Its default is 0.35 mm per side (0.7 mm diametral), and the
    brief allows 0.2–0.5 mm.
  - On wall, the hinge block made the back wall 7 mm thick.
  - A high-level operation's defaults decided the result, and the agent did not
    override them.
- **Robot arm: `reach` failed in 13 of 14 runs.** The links sit side by side, so
  the tip points 11–18° off +X, and the brief says "straight out along +X"
  (within 10°). A real requirement was missed. No arm's self-checks caught it.
  The one pass was kernel-python's first run.
- **Robot arm: kernel-python's second run declared two joints backwards**
  (`joint(component_one, component_two)`, where the first named part moves). So
  there was no joint chain, and 5 items could not be measured.
- **Quad frame: `strap-slots` failed in 5 of 16 runs: the scorer found no
  16 × 3 mm opening on the bottom plate's underside.** The cause is not
  established. An earlier draft of this report said the arms covered the
  slots. They do not in the run checked, and the check only reads the
  plate's own material. A later check (`clear_of: all`, exp2) also tests
  other parts.

### Self-verification

Every one of the 44 runs ended with `done` accepted by the harness's gate.
Only 12 met every countable item. So 32 runs (73 %) claimed success on a part
that failed the independent check. This held in every arm, including the
competitor. The agents' own acceptance lists were almost all sizes, body counts
and walls they had chosen themselves.

### Harness findings (fixed during the study, and worth fixing in the product)

1. **Claude Code cuts an MCP server's `instructions` at about 2,000 characters.**
   Sonnet quoted the truncation marker in the middle of the acceptance paragraph.
   Today's product, used over MCP, never shows the model its guidance on `check`,
   `done` or scripts. The pilot's geom-python run spent its first calls probing
   the API with `dir()`.
2. **`design_checks` D5 ("separate bodies nothing describes as multi-part")
   reads the plan and brief text.**
   - Over MCP the brief is whatever the agent passes to `begin`. A correct
     seven-part arm built by script was blocked from `done`.
   - The agent got past it by reopening the run with a brief that said
     "multi-part".
   - Program-built designs were likewise blocked as "sharp everywhere" (D1),
     until programs logged their fillets.
3. **Three scorer measurements were wrong on real parts and were fixed for all
   arms.**
   - Extent "by faces" read a 60 mm box as 2 mm.
   - The lid-seat check could not find a rim cut by a hinge, at first in every
     design and then by taking the floor.
4. **The run gate** first killed a run whose model wrote `execute` for
   `mcp__build123d__execute`.

## 5. Which approach performed best

**No single approach is best by a margin the evidence can carry.** What it does
support:

1. **Writing code beats one typed tool call per operation on cost.** It used 4–6×
   fewer tokens at equal or slightly better quality. That result is large and
   consistent across all three briefs.
2. **Among code interfaces, familiar libraries are at least as good as a new small
   API.** build123d (0.86) and FreeCAD `Part` (0.85) edge out `geom-python`
   (0.81), with overlapping uncertainty.
3. **Interface design details matter more than interface style.** Explicit
   `moving=` / `fixed=` arguments avoided the one catastrophic failure, and
   high-level operations with fixed defaults (`hinge`) carried their defaults
   into failures.
4. **An off-the-shelf open-source build123d MCP is as good as Intuition CAD's
   harness on these briefs.** Intuition CAD's case cannot rest on the authoring
   layer.

## 6. What remains untested or blocked

- **Open-ended briefs.** No brief made the agent choose a machine's layout from
  requirements. The specified quad frame and robot arm were at a ceiling for
  every arm. This is where interfaces and layout-first would most likely differ.
- **Sample size.** One or two runs per cell. A difference under about 0.1 is
  inside the noise, and the bootstrap intervals understate it.
- **Other models.** Only Sonnet 5.5 was tested. Whether Haiku, Opus or the
  app's current Gemini model rank the arms the same way is unknown.
- **The competitor on the robot arm.** build123d-mcp has no joint records, so it
  was not scored on it.
- **Zoo and other commercial tools.** No account was used. Fusion MCP is gone.
- **The simulation tools built this week** (`simulate`, on
  `claude/agent-sim-tools-d5278e`) were not merged. The feedback arm used the
  kernel's own overlap and joint sweeps instead.
- **Physics.** No load, stiffness or printability was scored. The FEA-backed
  items are not built.
- **The brief sheets are not owner-approved.** Two items look ambiguous:
  hinged-box `hinge-axis`, and arguably robot-arm `reach` direction.
- **Visual items** were not scored by a person.

## 7. Prioritized next steps

1. **Fix self-verification first. It is the largest gap (73 % false `done`).**
   Derive acceptance items from the brief, not from the agent's choices
   (`OUTPUT_QUALITY.md` E1). Require a measured item for every named object,
   direction and interface ("points along +X", "a strap passes through"). This
   is arm-independent and should lift every arm.
2. **Fix the two product bugs the study found.**
   - Send the one agent's prompt so it survives Claude Code's 2,000-character
     cap on server instructions (a short `instructions` that points to a
     `guide` tool, or tool descriptions that carry the essentials).
   - Make D5 and D1 read parts and features from the design, not from plan or
     brief text.
3. **Make code the primary authoring path, in a familiar library.**
   - Offer build123d (or FreeCAD `Part`) as a first-class whole-design program
     tool with the harness around it.
   - Keep typed actions for edits where they are cheaper, and trim the 60-tool
     list that costs 4–6× the tokens.
   - Keep explicit argument names (`moving=`, `fixed=`) in whatever API is
     exposed.
4. **Build open-ended machine briefs before tuning anything else**: a 4-DOF
   arm from reach and payload, a quad frame from motor, prop and mass limits,
   a planetary gearbox from a ratio. Score them with the existing joint kinds,
   at 3–5 runs a cell. Rerun the arm comparison and layout-first there.
5. **Re-test feedback with the simulation tools merged** (sweep, statics, mass),
   with acceptance items that use them, on the open briefs.
6. **Run the same matrix on Haiku and the app's Gemini model**, to see whether
   the ranking holds when the model is weaker.
7. **Treat build123d-mcp as the bar.** Intuition CAD's advantage has to come from
   what it adds above authoring: real parts, kinematics, measured acceptance and
   simulation. Each of those should be shown against that bar, one at a time.

## Reproducing

```bash
python3 -m benchmark.experiment run --root /Users/Shared/athena-bench/exp2 \
  --briefs hinged-box quad-frame robot-arm --arms typed geom-python b123d-python --reps 3
python3 -m benchmark.experiment score --root /Users/Shared/athena-bench/exp2
python3 research/analyze.py /Users/Shared/athena-bench/exp2
```

Every run folder holds the client's whole transcript, `claude_run.json` (model
seen, turns, tokens), the server's `part.step`, `state.json`, `joints.json`, and
the scorer's `score.json`.
