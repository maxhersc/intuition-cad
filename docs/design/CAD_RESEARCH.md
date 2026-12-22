# Which CAD interface makes an AI agent design working assemblies best?

**Status: run, 2026-11-26.** 44 scored Sonnet 5.5 runs. The report is
`benchmark/research/REPORT.md`. The research plan this follows is
`OUTPUT_QUALITY.md` (E9, E10 and the feedback factor); the related work is
`benchmark/research/related_work.md`. Results go in §7 once they exist; nothing below is a
result.

## 1. Question and hypotheses

**Question.** With the model, the briefs, the checking tools and the budget held
fixed, which way of AUTHORING geometry gives Claude Sonnet 5.5 the most working
mechanical assemblies?

- **H1 (main).** Plain Python with a small, explicit geometry API (`geom-python`)
  passes more measured items than Intuition CAD's typed action tools (`typed`).
- **H2.** It also beats Python calling the same kernel operations as the typed
  tools (`kernel-python`). If H1 holds and H2 does not, the gain is from writing
  code, not from the vocabulary.
- **H3.** A library models know from training (`b123d-python`, build123d) does at
  least as well as the small API. If it does better, "familiar" means the
  library, not plain Python.
- **H4.** Declaring a layout first (`geom-layout`) raises the pass rate on
  machines.
- **H5.** Measured feedback after every build (`geom-feedback`) raises it more.
  Prior work (FunCADBench) found diagnostic feedback to be the largest lever.

Each is treated as a hypothesis. With two runs per cell (§4), a difference of one
or two items is noise; the report says so where it applies.

## 2. Arms (exact conditions)

One MCP server (`athena_mcp.py`) with `ATHENA_ARM` set. Every arm has the same
HARNESS tools:

    begin  state  part  measure  accept  check  done  render

It has the same `done` gate (refused while a measured acceptance item or a blocking
check fails) and the product prompt (`one_agent.SYSTEM`) word for word, except
its build paragraphs (`arms.instructions`; `test_kernel_arms`
pins it). They differ only in how geometry is written:

| Arm | Build tools | Vocabulary |
|---|---|---|
| `typed` | 60 typed action tools, `script`, `rewind` | the product as shipped |
| `kernel-python` | `script` | Python calling `ops.<action>(...)`, the same functions the typed tools call; the reference is generated from the catalog |
| `geom-python` | `program` | ONE whole-design Python program on about 15 explicit calls (`kernel/athena_kernel/geom.py`); every call replaces the design |
| `freecad-python` | `script` | FreeCAD's own `Part` API, plus `make_part` / `make_joint` |
| `b123d-python` | `program` | a whole-design build123d 0.13 program, run in its own Python (`benchmark/research/b123d_runner.py`), its BREPs filed into the kernel |
| `geom-layout` | `layout`, `program` | geom-python, with joint axes and part envelopes declared first; every program is held to them inside its transaction |
| `geom-feedback` | `program` | geom-python, and every program is answered with measured part overlaps and a sweep of every joint |
| `build123d-mcp` | its own 47 tools | the open-source competitor (github.com/pzfreo/build123d-mcp, Apache-2.0) as it ships, asked to export `final.step` |

The same for every run:
- **Model.** Sonnet 5.5 through `claude -p` on the owner's login, with
  `benchmark_launch`'s flags: no built-in tools, only the server's tools,
  `dontAsk`, a one-line system prompt, an empty working folder. A run is
  REFUSED before its first turn if the client offers any other tool.
- **Limits.** At most 120 turns and 45 minutes.
- **Sandbox.** `ATHENA_SCRIPT_SANDBOX=1`, so agent code has no `open`, no
  imports beyond `math` (and `build123d` in its arm), no `eval`. The briefs'
  acceptance sheets are in this checkout, and a real run was seen reading files.
  (exp1 and exp2 ran with that switch. Since 2026-11-27 the kernel's script
  fence, `kernel/athena_kernel/sandbox.py`, fences every agent script and the
  switch is gone.)
- **Equal records for the checks.** Programs log the operations they used
  (fillet, cut...) and a plan line naming their parts and joints, as typed
  actions do. Without this, `design_checks` blocked correct program-built
  designs as "sharp everywhere" or "separate bodies nothing describes".

**What is not equal, and is part of the result.** `typed` alone has `rewind`,
`place_part` and the catalog's tuned guards. The competitor has its own prompt,
tools and checks, and no joint records: it runs only on the two briefs scored
from geometry alone.

## 3. Briefs and scoring

The scorer (`benchmark/scorer.py`, `measure.py`) shares no code with
Intuition CAD's checks. It runs in a fresh FreeCAD process on `part.step`, and
reads `joints.json` and `state.json` for joint items.

| Brief | Kind | Items scored | Source |
|---|---|---|---|
| `hinged-box` | mechanism: base, lid, separate pin | 7 measured (+1 for a person) | `BASELINE_BRIEFS.md` |
| `quad-frame` | 11-body assembly, interfaces | 13 measured, 1 blocked (not counted) | `TREE_BRIEFS.md` |
| `robot-arm` | 3 revolute joints, servos, reach, sweeps | 10 | `benchmark/briefs.py`, `sheets/robot-arm.json` |

**Positive control.** A hand-written robot arm in the `geom-python` vocabulary
(`benchmark/research/reference/robot_arm_geom.py`) goes through the real server, run folder
and scorer and passes 10/10. So the sheet can be met, and the chain from server to
score works.

## 4. Design

- **Pilot.** One run per arm on `hinged-box`, to catch harness faults. A pilot
  run counts as repeat 1 only if nothing in the harness changed after it.
- **Main.** Six authoring arms × 3 briefs × 2 repeats (the competitor 2 briefs),
  then `geom-layout` and `geom-feedback` on `robot-arm` and `quad-frame` × 2. About
  42 runs, 3 at a time, interleaved by brief and arm.
- **Measures per run.** Share of countable items passing (PRIMARY), whole sheet
  passed, a part built at all, `done` claimed, `done` claimed on a failing sheet
  (OVERCLAIM), turns, wall clock, tokens.
- **Analysis.** Per cell, the runs themselves; per arm, pooled over briefs (n = 6).
  Paired by brief, because brief difficulty swamps everything else. No
  significance claim at this n. A winner is named only if it leads on every brief
  or by a margin larger than the within-cell spread.

## 5. Running it

```bash
python3 -m benchmark.experiment run --root ~/athena-bench/exp1 --briefs hinged-box \
    --arms typed kernel-python geom-python freecad-python b123d-python build123d-mcp \
    geom-layout geom-feedback --reps 1 --parallel 3
python3 -m benchmark.experiment score --root ~/athena-bench/exp1
python3 -m benchmark.experiment table --root ~/athena-bench/exp1
```

## 6. Built, and how it is tested

- `kernel/athena_kernel/geom.py`, `benchmark/arms.py`, `benchmark/research/b123d_runner.py`:
  `tests/test_kernel_geom.py` (22 checks) and `tests/test_kernel_arms.py`
  (63), real kernel over real stdio.
- Robot-arm scoring: `tests/test_robot_arm_sheet.py` (109) and
  `tests/test_kernel_robot_arm_run.py`, by a subagent.
- `benchmark/experiment.py`: exercised on the reference run.

## 7. Results

In `benchmark/research/REPORT.md`: exp1 (44 runs, rescored after the scorer fixes) and
exp2 (51 runs: freecad-sim, freecad-plus, freecad-gate against freecad-python,
build123d and the competitor, on the hinged box and the two open briefs).

- Code arms score 0.82–0.87 against typed tools' 0.80, at about 6× fewer tokens.
- No exp2 aid moved quality beyond noise (0.83–0.86).
- Agents used `simulate`, never used `require` unforced, and under the gate
  wrote loose checks or waived real requirements.
- 34 of 95 runs met every countable item; all 95 said `done`.
