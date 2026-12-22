# build123d as the product's authoring path (design note)

*2026-11-27. Status: proposed; nothing built. The owner chose build123d over
FreeCAD `Part` for the product (FIX_PLAN P8). This note says what that means and
in what order it is built, and waits for approval before any code.*

## 1. The decision and the evidence behind it

The research (`benchmark/research/REPORT.md`, Sonnet 5.5, 95 runs, two experiments) found:

- An agent writing **one whole-design program** in a library it already knows did
  as well as or better than the typed action tools: about +0.07 of checklist
  items, nearly all of it on the hinged box, with wide intervals.
- It did so on **far fewer tokens**: build123d 0.15–0.23 M a run against 1.38 M
  for the typed tools. That saving is the robust result.
- build123d and FreeCAD `Part` were equal on quality (0.86 each in exp2), and
  build123d was the cheaper of the two. The third-party build123d MCP scored
  lower (0.77). Our harness (the acceptance list and the `done` gate) is the
  likely cause; prompt and gate were not separated (REPORT §5).

What the research did not show: that build123d makes better *machines*. Every
arm passed the quad frame; the robot arms differed by one ambiguous item. The
engineering briefs of exp3 (FIX_PLAN R1) are what could show it.

## 2. What stays the same

- **The kernel stays FreeCAD.** State, `measure`, `simulate`, the design checks,
  the acceptance list, export, the scorer and the Mac app's mesh all read the
  FreeCAD document. build123d only *makes* solids; they are filed into the
  kernel as BREPs (`geom.file_breps`, already built and tested), exactly as the
  research arm did.
- **The licence boundary is a process.** build123d (Apache-2.0) and its
  OpenCascade binding `cadquery-ocp-novtk` (Apache-2.0, OCCT inside) cannot share a
  process with FreeCAD's OCCT anyway. They run in their own process, as FreeCAD
  does, so the app stays closed source on the same terms (`CAD_BACKEND.md`).
- **The harness's guards stay**: the acceptance list, `done` refused while an
  item fails, `check`, `simulate` under the agent's control, `rewind`.
- **No fit defaults, and joints named by role** (`moving=` / `fixed=`), as in
  the typed catalog since 2026-11-26.

## 3. What changes

### 3.1 One tool: `program`

The one agent (and the MCP server) gets `program(code, why)`: a whole build123d
program that makes every body of the design, files them into parts, and declares
the joints, with the research arm's `body`, `part`, `joint`, `overlap` and
`distance`. Each call **rebuilds the whole design from the program**, so the
program *is* the design. There is no mix of edits. The agent changes the
design by changing the program and running it again.

The typed action tools leave the one agent's toolset. The ten-agent pipeline,
which uses the catalog, is unchanged; it is off by default already. `script`
(FreeCAD Python) stays as the escape hatch, fenced (`sandbox.py`).

### 3.2 A worker process, not a process per call

Importing build123d takes about 1.6 s. The research ran one process per call;
the product keeps **one build123d worker per design session** alive. It
restarts on a crash and is killed after a time limit per program. The worker
imports only `build123d` and `math` for the program (the runner's restricted
builtins, `benchmark/research/b123d_runner.py`).

### 3.3 The recipe is the program

A design's recipe (`.athena`, `DESIGN_FILES.md`) gets one entry kind, `program`:
the code, plus the build123d version that ran it. Opening a file replays it: the
program runs again and its BREPs are filed. A saved recipe of typed actions
still replays through the catalog (both kinds live side by side; old files keep
working).

- **`rewind` without a model:** a program states its numbers as one top-level
  dict, `P = {"wall": 2.0, ...}`. The parametric fast path, hand edits and a
  rewind `number` change edit that dict and rerun. An edit that names a number
  not in `P` goes to the agent.
- **Undo, diffs and the edit record** compare program text and `P`, plus the
  measured size and volume, as `edit_record` already does for recipes.

### 3.4 Picked faces

`face_origin` maps a picked face to the catalog action that made it. A program
has no actions. First version: a picked face is described in words and
millimetres (`faces.py`, unchanged) and the agent edits the program. Mapping a
face to the line of the program that made it (build123d keeps no history) is
**not built** and not promised.

### 3.5 Bundling

- The research environment is 743 MB. Of that, OCP is 226 MB; scipy, sympy,
  scikit-learn, `threejs_materials` and others are pulled in by build123d's own
  requirements.
- The **minimum that runs a program is not measured.** Step 1 below measures it.
  A pruned environment (OCP, numpy, build123d, and only what an import needs) is
  likely to be about 300 MB, but that is a guess until measured.
- It runs on the bundled python-build-standalone 3.14 with its own
  `site-packages`, so there is no second interpreter. `tools/stage_bundle.py` and
  `gui/make-release.sh` copy it into `Resources/build123d/`. Signing must cover
  OCP's `.so` files (many), as it does FreeCAD's.

## 4. Order of work (each step its own commits, tests, break-on-purpose)

1. **Measure the minimum environment.** Build a pruned venv, run every research
   program from exp1/exp2 through it, and record size and import time.
2. **The worker** (`b123d_worker.py`): a long-lived process speaking JSON lines,
   a time limit, crash restart and the fence. Tests drive it with the research
   programs.
3. **`program` in the one agent and the MCP server**, filing BREPs into the
   kernel. Remove the action tools from the one agent's toolset, and update
   prompts and `test_contracts`.
4. **Recipe entry `program`**: save, open and replay, plus undo and the edit
   record. Old recipes still replay (a test opens a pre-change `.athena`).
5. **`P` and the no-model edits**: the parametric fast path, hand edits and the
   rewind `number` change.
6. **Bundle**: `stage_bundle`, `make-release.sh`, signing, and the clean-HOME
   smoke test running one program.
7. **Live check**: the exp3 briefs through the *product* server (not the research
   arm), compared against the research arm's numbers.

Steps 1–3 are enough for a research-equal product run; 4–6 are what a person
needs (saving, editing, a working app).

## 5. Not known yet

- The minimum bundle size and the app's download size after it.
- Whether Gemini or other non-Claude models write working build123d (the
  research is Sonnet only).
- How a person edits a program-made design without the agent beyond `P` (the
  Mac app has no code view).
- Whether build123d's API churn (0.13 now) breaks saved programs. Saving the
  version with each entry makes a break visible; it does not prevent one.

## 6. Decisions for the owner

1. Approve this note, or change it.
2. Remove the typed tools from the one agent's toolset entirely (3.1), or keep
   them beside `program` for now?
3. Is a code view in the Mac app wanted, or is the program the agent's business
   only?
