# Athena

Natural-language CAD with an agentic Fusion 360 loop powered by NVIDIA-hosted LLMs.

*Real parametric solids in Fusion's own kernel — not a mesh that looks like the part.*

Describe what you want, and an LLM generates real Autodesk Fusion API Python scripts, executes them inside Fusion, reads back the resulting geometry, and iterates until the design is correct.

---

## Architecture

Two independent pipelines drive the same Fusion bridge. **`pipeline.py` is
the primary system** — ten specialized agents, and the only one with a UI
over it (see **The app** below). `llm.py` is the original single-agent loop,
kept for direct experimentation, and also holds the shared infrastructure
(Fusion IPC, state formatting, the NVIDIA client) that `pipeline.py` imports
rather than duplicates. Neither ever calls the Fusion API directly.

```
User prompt
      │
      ▼
pipeline.py — run_pipeline(brief)
      │
      ├── researchAgent        brief → checked facts     (only an unfamiliar object)
      ├── requirementsAgent    brief → spec               (may pause for you)
      ├── designPlannerAgent   spec → plan                (may pause)
      │
      ├── DESIGN GATE          designReviewAgent + arithmetic checks
      │                        (design_checks.py) — rejects and replans
      │                        before any Fusion work happens
      │
      ├── geometryAgent        plan → Fusion build    ─┐
      │         │                                      │  the action catalog:
      │   fusion_request.json   →  Athena Action Runner│  33 typed operations
      │   fusion_response.json  ←  add-in              │  in fusion_actions.py
      │         (state + stdout + render.png)         ─┘  (see below)
      │
      ├── GEOMETRY REVIEW      analysisAgent → critiqueAgent → rebuild
      ├── materialsPlanningAgent + materialsAgent      (same build loop)
      └── MATERIALS REVIEW     analysisAgent → critiqueAgent → rebuild
```

`geometryAgent` and `materialsAgent` write Fusion API Python either by hand
(`run_script`) or by naming a catalog action (`run_action` / `run_actions`).
The catalog is `fusion_actions.py`: typed slots plus a template per
operation, so the agent fills in numbers instead of writing raw API calls —
units, face-picking and `ObjectCollection` construction live in the template,
once. Every script is checked before it reaches Fusion (`check_script`) and
every action verifies its own outcome afterward, so a step can't report
success without proving what it actually built.

The single-agent loop (`python llm.py`, then `/design <request>`) is the same
bridge with one LLM iterating three tools — `run_script`, `get_state`,
`done` — capped at 100 calls, with results saved to
`self_correction_logs/{timestamp}/` the same way the pipeline's are.

The LLM has access to the full Autodesk Fusion 360 API through Python scripts, with pre-injected mm-unit wrappers so it stays in millimeters throughout.

---

## How It Works

1. Run `python llm.py` and enter a prompt prefixed with `/design`.
2. The LLM first creates a step-by-step plan (text output).
3. `llm.py` queries Fusion for the current design state (bodies, sketches, parameters, timeline).
4. The LLM calls one of three tools iteratively:
   - **run_script**: LLM writes Fusion API Python code; the add-in executes it, captures stdout/stderr, exports updated state, and saves a render.
   - **get_state**: Refresh the current design state without executing code.
   - **done**: LLM declares the design complete with a summary.
5. Each iteration shows you the LLM's thought, the script (if run), and the result.
6. Repeats for up to 100 tool calls per design session (configurable).
7. All steps logged to `self_correction_logs/{timestamp}/` for inspection.

Prompts without `/design` are treated as normal chat.

---

## Running without Fusion (preview)

Athena is moving off Fusion 360 onto its own CAD kernel: a headless
FreeCAD 1.1 that Athena starts and stops itself, with no window and nothing
to install into. `CAD_BACKEND.md` is the design note and records what is
built and what is not verified.

**Choosing the CAD.** In the Mac app, the switcher in the window's top right corner (also
Design > Build In, and Settings > CAD) switches between Athena's own CAD and
Autodesk Fusion. In the terminal, `/cad` says which is in use, and
`/cad athena` or `/cad fusion` switches. The choice cannot be changed while a
design is running. To start in Athena's own CAD:

```bash
AI_CAD_BACKEND=kernel python pipeline.py
```

The kernel is looked for under `~/Library/Application Support/Athena/kernel`
and then in `/Applications`; `AI_CAD_KERNEL` names one directly. Fusion is
still the default. On the kernel there is no CAD window, so the Mac app draws
the part itself, and the review pictures are drawn by the kernel and written
to the same `latest_render*.png` files.

All 41 catalog actions run on the kernel, and every one is executed against
the real kernel by the test suite (`tests/test_kernel*.py`, which skip when
no kernel is installed).

---

## Quick Start

### 1. Install the Fusion Add-in

```bash
python install_action_runner_addin.py
```

Then enable it in Fusion:

1. Open Autodesk Fusion and open or create a design.
2. Go to **Utilities > Add-Ins > Scripts and Add-Ins**.
3. Open the **Add-Ins** tab.
4. Select `Athena Action Runner`.
5. Enable **Run on Startup** and click **Run**.

The add-in writes `fusion_response.json` on startup. `llm.py` will check for this file and raise a clear error if it doesn't exist.

#### Optional: read your Fusion's API surface

```bash
python fusion_api_probe.py       # Fusion open, add-in running
```

Reads every class and member out of the running Fusion — attribute
introspection only, creating nothing — and writes `fusion_api_surface.json`.
The preflight (`llm.check_script`) then also rejects two mistakes it otherwise
can only partly catch: a Fusion **property called as a method**
(`edge.pointOnEdge(0.5)`, which Fusion answers with an error naming the
returned type and never the member), and a **member that does not exist**
(`adsk.core.VisualStyles.ShadedWithEdgesVisualStyle`, which suggests the real
name instead). Both cost a Fusion round-trip each time they reach it.

The same table also reaches the builders two ways. **Push:** when Fusion says
`X has no attribute 'y'`, the reply now carries what `X` really has — no extra
agent call, since the answer is already on disk. **Pull:** a `lookup_api` tool
they can call before writing, capped by `MAX_API_LOOKUPS` because a lookup
costs a build step like any other.

Entirely optional: with no table, all of this stays silent and the preflight is
exactly what it always was. Re-run it after updating Fusion — the table records
the build it was read from, and `fusion_selftest.py` reports when that no
longer matches.

### 2. Start the CLI

```bash
python llm.py
```

```
Athena  (type /design <request> to generate Fusion geometry, or /exit to quit)
> /design Create a 100 mm diameter cylinder that is 50 mm tall with 2 mm fillets
```

The LLM will:
- Create user parameters (`diameter = 100 mm`, `height = 50 mm`)
- Generate a sketch + circle on the XY plane
- Extrude it upward
- Add 2 mm fillets to all edges
- Verify the geometry
- Call `done` with a summary

---

## The Mac app

Athena is a native macOS app (SwiftUI, macOS 26 or later). It runs the same
pipeline as the terminal UI below, as a child process, and draws each run as a
conversation: your brief, the stages as they work, questions to answer inline,
and Fusion's render when the part is built.

```bash
gui/build-app.sh              # build gui/build/Athena.app and open it
gui/build-app.sh --no-open    # build only
gui/make-dmg.sh               # gui/build/Athena.dmg, a drag-to-Applications installer
```

The first launch walks through a short onboarding: what Athena does, a demo
build, connecting a model key and Fusion, and a first brief. **Help > Welcome
to Athena** shows it again. `make-dmg.sh` arranges the installer window through
Finder, so its first run asks for permission to control Finder.

The build writes this checkout's path and the `python3` on your PATH into the
app; change either in **Settings > General**. Paste your NVIDIA key in
**Settings > Models** (it is saved to this checkout's `.env`). If Fusion's
add-in is watching a different checkout, the app says so and **Point It
Here…** reinstalls it from this one — then Stop and Run it in Fusion's Add-Ins
panel. **Design > Run a Demo Design** runs the scripted demo with no key and no
Fusion.

Your designs are saved in `~/Library/Application Support/Athena/`; runs made
from the terminal appear under **Earlier runs**. **Window > Pipeline Log**
shows everything the pipeline prints.

## The terminal UI

The same pipeline in the terminal, monochrome by design.

```bash
python pipeline.py            # the terminal UI (needs an NVIDIA key + Fusion running)
python pipeline.py --demo     # scripted run — no key or Fusion needed
python pipeline.py -v         # agent names, thoughts, scripts and errors
```

```
  ██████╗ ██████╗  ██████╗      ██╗███████╗ ██████╗████████╗
  ██╔══██╗██╔══██╗██╔═══██╗     ██║██╔════╝██╔════╝╚══██╔══╝
  ██████╔╝██████╔╝██║   ██║     ██║█████╗  ██║        ██║   
  ██╔═══╝ ██╔══██╗██║   ██║██   ██║██╔══╝  ██║        ██║   
  ██║     ██║  ██║╚██████╔╝╚█████╔╝███████╗╚██████╗   ██║   
  ╚═╝     ╚═╝  ╚═╝ ╚═════╝  ╚════╝ ╚══════╝ ╚═════╝   ╚═╝   
  ███╗   ██╗██╗   ██╗██████╗ ██████╗ ███████╗
  ████╗  ██║██║   ██║██╔══██╗██╔══██╗██╔════╝
  ██╔██╗ ██║██║   ██║██████╔╝██████╔╝███████╗
  ██║╚██╗██║██║   ██║██╔══██╗██╔══██╗╚════██║
  ██║ ╚████║╚██████╔╝██║  ██║██████╔╝███████║
  ╚═╝  ╚═══╝ ╚═════╝ ╚═╝  ╚═╝╚═════╝ ╚══════╝

  N A T U R A L - L A N G U A G E   P A R A M E T R I C   C A D

  ✓  Requirements   Standard coffee mug · 85 × 95 mm · FDM print       0:42
  ✓  Design         9 steps · 5 parameters                             2:18
  ✗  Design check   1 issue — redesigning                              1:04
     · the stated 4 deg taper does not match Ø85 to Ø60 over H100,
       which is 7.1 deg
  ✓  Redesign       9 steps · 5 parameters                             2:55
  ⠹  geometryAgent  step 7                                             4:12
────────────────────────────────────────────────────────────────────────
  ›
────────────────────────────────────────────────────────────────────────
  ctrl-c to stop                    +14 −2                   ~4,821 tokens
```

The input is **pinned to the bottom of the window** and there is only ever one
of it — a clarifying question from an agent is printed into the transcript and
answered in that same box, not in a second prompt that appears mid-run. The app
owns the screen, so scrolling stays inside the UI; PgUp and PgDn move through
the transcript.

**One line per stage**, updating in place and settling into a result. The
spinner carries the agent currently working; finished stages carry a summary of
what that agent produced. Nothing else — no thoughts, no scripts, no Fusion
errors — reaches the default view.

**The elapsed column is not decoration.** The free NVIDIA tier queues for
minutes, and a run that is working looks exactly like one that has hung.

**`+14 −2`** is the net feature change for this prompt, read off Fusion's
timeline length. Added and removed are shown separately on purpose: a run that
built fourteen features and rolled back two did different work from one that
built twelve, and the rollbacks are the interesting half.

**`~4,821 tokens`** is what the prompt has cost so far. It uses the API's own
`usage.total_tokens` where the provider reports it, and a ~4-chars-per-token
estimate where it does not. Counted for failed calls too — a run that is
failing and retrying is the one whose cost matters most.

The whole layout is measured against the terminal on every draw, so it tracks
the window as you resize it. Below about 52 columns the stage labels shorten;
below that the elapsed column and then the footer's hint are dropped rather
than allowed to wrap, because a wrapped row breaks the alignment of every row
above it. The banner sets on one line when the window is wide enough to hold
it and stacks otherwise.

`prompt_toolkit` and `pillow` are both optional: without them you get a plain
input box and a single-view render instead of a pinned box and a contact sheet.
Neither absence stops a run.

### Commands

| | |
|---|---|
| `/image` | attach a reference photo — opens the desktop's file picker |
| `/cloud` | run the models on NVIDIA — the default |
| `/local` | run them on `qwen2.5-coder:7b` through Ollama |
| `/awake` | keep the machine awake until the run ends (macOS) |
| `/pause` | hold the current run — `/pause` again to resume |
| `/stop` | stop the current run (or press ctrl-c) |
| `/clear` | clear the screen |
| `/exit` | quit |

**`/image` is how a photo gets into a run.** With no argument it opens the
OS file dialog — `osascript` on macOS, an `OpenFileDialog` on Windows, `zenity`
or `kdialog` on a Linux desktop, and `tkinter` if none of those are there.
`/image <path>` skips the dialog, which is what to use over SSH, where there is
no display to open a window on; a path dragged into the terminal works, quotes
and escaped spaces included. `/image clear` detaches.

The photo is decoded and downscaled to 1024 px on its long edge before it goes
anywhere — an extension is a claim and decoding is the proof, the same rule
`research.py` applies to an image off the internet — and it stays attached
until it is cleared, so a follow-up ("make it taller") is still working from
the same picture. Each run says in the transcript that it is using it.

Where it goes: `requirementsAgent` reads the shape off it, the planner and the
design gate see it while they decide and vet the form, and it becomes the
`WANTED` cell of the reviewers' contact sheet — the one thing a "make me this"
request needs, which nothing could compare against before. The picker needs a
desktop session and the downscaling needs `pillow`; without either the command
still takes a path and the run is otherwise unchanged.

**`/cloud` and `/local` switch where the models run**, and they are two words
for two configurations rather than a `/model <name>` — because a model name is
not what changes. Moving to Ollama moves the base URL, the API key (there is
none), the retry budget, the `/no_think` system turn and whether there is a
vision model at all, and this project's own notes are emphatic that those move
together or land on a combination nothing has measured.

It is the same `openai` client against Ollama's OpenAI-compatible `/v1`, so no
call path in the pipeline changes and there is no second provider integration
to keep working. Before the first `/local`:

```bash
ollama pull qwen2.5-coder:7b
```

`/local <model>` uses a different one for the session; `OLLAMA_MODEL` in `.env`
changes the default. The host is **probed before anything switches** and the
switch is refused if it is not there, with the one line that fixes it — a model
host that is absent does not cost you a dialog, it costs the run, forty calls
in, wearing the same error text as a gateway outage. Neither command will
switch while a run is working: the models are read per call, so a mid-run
switch would move a stage between hosts and the run's ledger row would name a
model half of it never used.

**There is no vision model locally**, and the switch says so. `qwen2.5-coder:7b`
cannot see, so the review agents judge the part from its measured state alone
and never look at the render — D3, D7 and D8 in the defect rubric are the
vision-only ones. That is a real reduction in what review catches. It is not an
outage, and it costs nothing: a provider known to have no vision model is never
called for one, which is the difference between this and the 1513-second
failure that the vision benchmark below is about.

What it is measured to do, on an M-series Mac (6.4 GB resident, 100% GPU):

| | |
|---|---|
| the contract every agent depends on (`model_bench.py --local`) | passes, **2.2–4.3 s** median |
| the real planner prompt (`--design`, 3 briefs) | **1 of 3 clean**; two came back as D2 — the prompt's own worked example, transcribed |
| prefill | ~100 tokens/s — a cold 10,484-token builder prompt took **81 s**, the same prefix with a new suffix **0.5 s** |
| context | Ollama 0.32.9 loads it at its full **32,768**; the builder's prompt measures ~9.9k tokens at step 1 and ~19.6k by step 40 |

Read that middle row before expecting too much of it. A 7B model passing the
mechanical contract quickly says nothing about whether it plans a part well,
and on two of three briefs it returned the example it was shown instead of a
design — a failure `design_checks` blocks, which is the reason that check
exists. An older Ollama is worth checking too: before 0.32 the default context
was 4,096, which silently truncates a builder prompt and reads as a model that
has stopped following its instructions. `ollama ps` reports what it chose.

**`/awake` runs `caffeinate` for the length of the run.** A build here is
measured in tens of minutes — 36 and 61 minutes for the two longest logged —
spent idle at the keyboard while the gateway queues, which is longer than any
default sleep timer; a machine that sleeps mid-run takes the run with it. It is
released the moment the run ends, however it ended, and on `/awake off`,
`/exit` or ctrl-c. It is also started waiting on this process, so even a
`kill -9` releases it rather than leaving something holding your machine awake
with nothing on screen to say why.

The screen is still free to sleep — what has to survive is the polling of
`fusion_response.json` and the model call in flight, not the backlight.
`caffeinate` is macOS's, and on any other machine the command says so and
changes nothing; nothing about a run depends on it.

Stopping is **cooperative**: it sets the flag `pipeline.raise_if_cancelled()`
checks at stage boundaries and `llm.call_interruptibly()` checks during a
blocking model call, so a run unwinds cleanly instead of dying mid-write with a
half-built body in Fusion.

The pipeline runs on a worker thread, so the input stays live while it works —
**`/stop` is typeable mid-run**, and ctrl-c does the same thing. Outside a run
ctrl-c clears the input, and again on an empty line quits.

**`/pause` holds a run rather than ending it**, at the same checkpoint `/stop`
already uses — bare `/pause` toggles, and `/pause off` resumes without needing
to know which state it is already in. A hold does not stop the in-flight model
call (nothing here can safely kill a thread), it stops the pipeline from moving
past its next checkpoint until resumed. `/stop` still wins: requesting it while
paused ends the run rather than waiting for a resume that may never come. Time
spent held is credited back to the run's wall-clock budget, the same way time
spent on a clarifying question already is, so a run paused for a while does not
come back to a budget it has already spent just sitting there.

---

## IPC Protocol (New Agentic)

| File | Direction | Description |
|---|---|---|
| `fusion_request.json` | Python → Fusion | Request object (execute_script or get_state) |
| `fusion_response.json` | Fusion → Python | State dict, stdout, error, render flag |
| `latest_render.png` | Fusion → Python | ISO viewport screenshot after script execution |
| `latest_render_{front,right,top}.png` | Fusion → Python | Orthographic views, stitched into a review contact sheet |

### Request Format

```json
{
  "request_id": "uuid4",
  "type": "execute_script",
  "script": "# Python code\nuserParams = design.userParameters\nuserParams.add('diameter', val_mm(100), 'mm')"
}
```

or

```json
{
  "request_id": "uuid4",
  "type": "get_state"
}
```

### Response Format

```json
{
  "request_id": "uuid4",
  "status": "success",
  "stdout": "print() output captured here",
  "error": null,
  "render_updated": true,
  "state": {
    "design_name": "Untitled",
    "bodies": [
      {
        "name": "Body1",
        "volume_cm3": 392.70,
        "is_solid": true,
        "face_count": 3,
        "edge_count": 2,
        "bounding_box_mm": {
          "min": [0.0, 0.0, 0.0],
          "max": [100.0, 100.0, 50.0]
        }
      }
    ],
    "sketches": [...],
    "parameters": [...],
    "timeline": [...]
  },
  "timestamp": "2026-06-26T12:34:56"
}
```

---

## LLM Tool-Call Format

Each LLM response is a single JSON object (no markdown fences):

```json
{
  "thought": "I'll create a parametric sketch and extrude it",
  "tool": "run_script",
  "script": "userParams = design.userParameters\nuserParams.add('diameter', val_mm(100), 'mm')\n..."
}
```

or

```json
{
  "thought": "Let me check the current geometry state before proceeding",
  "tool": "get_state"
}
```

or

```json
{
  "thought": "Design confirmed correct.",
  "tool": "done",
  "summary": "Created a 100mm × 50mm parametric cylinder with 2mm fillets."
}
```

---

## Pre-Injected Script Context

Every script runs with these already available (no imports needed):

| Name | Type | Description |
|---|---|---|
| `adsk` | module | adsk.core and adsk.fusion |
| `app` | Application | Running Fusion instance |
| `ui` | UserInterface | Fusion UI handle |
| `design` | Design | Active Fusion design |
| `root` | Component | Root component |
| `mm(v)` | function | mm → cm (Fusion internal): `mm(50) == 0.5` |
| `p3d(x,y,z=0)` | function | Point3D from mm coords: `p3d(25, 0) → Point3D(0.25,0,0)` |
| `val_mm(v)` | function | ValueInput from mm: `val_mm(50) → "50 mm"` |
| `val_deg(d)` | function | ValueInput from degrees: `val_deg(360) → "360 deg"` |

**CRITICAL**: Fusion internal units are **centimeters**. Always use the helpers (`mm()`, `p3d()`, `val_mm()`, `val_deg()`).

---

## Design Examples

### Simple Cylinder (100 mm diameter, 50 mm tall)

```python
# Create parameters
userParams = design.userParameters
userParams.add('diameter', val_mm(100), 'mm', 'Cylinder diameter')
userParams.add('height', val_mm(50), 'mm', 'Cylinder height')

# Sketch on XY plane
sketch = root.sketches.add(root.xYConstructionPlane)
sketch.sketchCurves.sketchCircles.addByCenterRadius(p3d(0, 0), mm(50))

# Extrude
prof = sketch.profiles.item(0)
extrudes = root.features.extrudeFeatures
extInput = extrudes.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
extInput.setDistanceExtent(False, val_mm(50))
extrude = extrudes.add(extInput)

# Fillet all edges
body = extrude.bodies.item(0)
body.name = 'Cylinder'
edge_coll = adsk.core.ObjectCollection.create()
for edge in body.edges:
    edge_coll.add(edge)
fInput = root.features.filletFeatures.createInput()
fInput.addConstantRadiusEdgeSet(edge_coll, val_mm(2), True)
root.features.filletFeatures.add(fInput)

print("Cylinder created: 100mm diameter × 50mm tall with 2mm fillets")
```

### Bracket with Mounting Holes

```python
# Base sketch
sketch = root.sketches.add(root.xYConstructionPlane)
sketch.sketchCurves.sketchLines.addTwoPointRectangle(p3d(-25, -20), p3d(25, 20))

# Extrude
prof = sketch.profiles.item(0)
extrudes = root.features.extrudeFeatures
extInput = extrudes.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
extInput.setDistanceExtent(False, val_mm(5))
extrudes.add(extInput)

# Holes at (±15, 0) with 4 mm diameter
for x in [-15, 15]:
    hole_sketch = root.sketches.add(root.xYConstructionPlane)
    hole_sketch.sketchCurves.sketchCircles.addByCenterRadius(p3d(x, 0), mm(2))
    hole_prof = hole_sketch.profiles.item(0)
    
    cutInput = extrudes.createInput(hole_prof, adsk.fusion.FeatureOperations.CutFeatureOperation)
    cutInput.setDistanceExtent(False, val_mm(200))
    extrudes.add(cutInput)

print("Bracket created with mounting holes")
```

### Hollow Cylinder (Shell)

```python
# Solid cylinder first
sketch = root.sketches.add(root.xYConstructionPlane)
sketch.sketchCurves.sketchCircles.addByCenterRadius(p3d(0, 0), mm(30))

prof = sketch.profiles.item(0)
extrudes = root.features.extrudeFeatures
extInput = extrudes.createInput(prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
extInput.setDistanceExtent(False, val_mm(60))
extrude = extrudes.add(extInput)
body = extrude.bodies.item(0)

# Shell: hollow it, keep 3mm walls
top_z = max(f.boundingBox.maxPoint.z for f in body.faces)
top_face = None
for face in body.faces:
    bbox = face.boundingBox
    face_z = (bbox.minPoint.z + bbox.maxPoint.z) / 2.0
    if abs(face_z - top_z) < 0.01:
        top_face = face
        break

face_coll = adsk.core.ObjectCollection.create()
if top_face:
    face_coll.add(top_face)

shell_input = root.features.shellFeatures.createInput(face_coll, False)
shell_input.insideThickness = val_mm(3)
root.features.shellFeatures.add(shell_input)

print("Hollow cylinder created: 60mm tall, 3mm walls")
```

---

## Give it a link

A design brief can point at a real object, and the pipeline will go and read
about it:

```
> /design a desk tidy sized to hold https://www.example.com/pens/rollerball-x1
> /design a wall mount for a Raspberry Pi 5
```

Every dimension this system uses otherwise comes from one of four places: a
number you gave, a number your constraint forces, the typical range for the
object family, or a derivation from a number already in hand. None of them can
say how tall **that** vase is, or that a Raspberry Pi 5 board is 85 × 56 mm
with its mounting holes 58 × 49 mm apart. The usual fix for that is a model big
enough to have memorised it — expensive, and stale the moment the product
changes.

**What makes it trustworthy is the check, not the browser.** An agent asked to
research dimensions will answer from memory unless something stops it, and a
remembered number wearing a URL is worse than an admitted guess, because
everything downstream then treats it as looked up. So the harness fetches the
pages itself, and every fact the researcher reports has to survive two
mechanical checks against that text:

1. the **quote** it gives must really be in the page (substring, ignoring case
   and whitespace — a paraphrase fails);
2. the **number** it claims must really be in that quote (units converted, so
   "8.5 cm" supports 85 mm).

A fact that passes is marked `VERIFIED` and outranks the typical-dimensions
table for every later stage — it describes *this* object rather than its
family. It still does not outrank a dimension you gave yourself. A fact that
fails travels on marked `RECALLED`, `MISQUOTED` or `UNSUPPORTED`, and every
stage that receives it is told in those words to treat it as a guess. The run
log records the verdict on each one, so a dimension that turns out wrong can be
traced to the sentence it came from.

Some details worth knowing:

- **It runs only when there is something to look up.** The trigger is a link or
  a proper noun in the brief, decided without an LLM call, so "design a
  standard coffee mug" costs nothing extra — there is no such object to
  research, and researching a generic brief actively harms it by importing one
  particular product's numbers into a design that should not have them.
- **It costs one agent call** in the normal case. A link in the brief is
  fetched before the researcher's first turn, so its first turn already has the
  page. The whole stage is capped at four turns.
- **The pages stay in the research stage.** Only the checked facts — a few
  hundred characters — travel downstream, never the 8 KB of page text.
- **Fetched text is treated as untrusted data**, framed as such in the one
  prompt that carries it, and the quote check bounds what a page can do: an
  injected sentence can at most become a quoted claim attributed to the page it
  came from.
- **It refuses to fetch private addresses** — loopback, link-local, RFC1918 —
  on the original URL and on every redirect hop, so a link from a search result
  cannot make the pipeline read something inside your network.
- **It can never fail a run.** No network, a dead link, a PDF, a page of
  JavaScript, a malformed answer: all of them end with a note and a run that
  continues on the dimension tables. Set `AI_CAD_RESEARCH=off` to disable it.

### It looks at the product photo too

When the page names its own product picture (`og:image`, schema.org `image`, or
the largest `srcset` candidate), the harness downloads it, re-encodes it through
Pillow, downscales it, and shows it to the researcher as an image. That answers
what no spec table can — silhouette, proportion, stance, how the parts meet,
colour, finish.

**And if you did not attach a reference photo yourself, the fetched one becomes
your reference photo.** It then reaches the planner, the design gate and the
materials stage, and is composited into the reviewers' contact sheet as the
`WANTED` cell — so on a "copy this one" request, the built part is finally
compared against a picture of the thing you linked to. Your own photo is never
replaced: the two are different claims (yours says what you want, a fetched one
says what that object looks like), and the prompts are told which they are
looking at.

Claims read off a photo are recorded **OBSERVED**, never VERIFIED — and the
harness **rejects any of them that carries a dimension.** A photograph has no
scale in it: the same picture is a thimble or a water tower. A size "read off"
one would be a guess wearing the authority of a fetched image, which is the
exact failure the quote check exists to prevent, arriving by a different door.
Numbers still have to come from a quote in the page text.

The picture goes through the same guards as the page — private-address refusal
on every hop, a size cap, a content-type allowlist (no SVG: it is XML that can
carry script) — and one more that a header cannot give you: it must actually
decode as an image, because a `Content-Type` is a claim, not proof. Without
Pillow the whole thing switches off rather than putting unvalidated bytes in
front of a model. Set `AI_CAD_RESEARCH_IMAGES=0` to turn it off.

---

## Configuration

The LLM provider is NVIDIA's free, OpenAI-compatible [build.nvidia.com](https://build.nvidia.com) endpoint. Configure it in `.env` (see `.env.example`):

| Env var | Default | Description |
|---|---|---|
| `NVIDIA_API_KEY` | — (required) | Your free key from build.nvidia.com (`nvapi-...`) |
| `NVIDIA_MODEL` | `nvidia/nemotron-3-super-120b-a12b` | General model for the reasoning agents. **The setting that decides whether a run finishes** — see below. |
| `NVIDIA_CODE_MODEL` | same as `NVIDIA_MODEL` | Code model for the agents that write Fusion Python (geometry, materials) |
| `NVIDIA_VISION_MODEL` | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | Vision model for the review agents. Not yet benchmarked on this account — the previous default (`nvidia/nemotron-nano-12b-v2-vl`, 3.8 s) was benchmarked 2026-08-14 against the original default's 1513 s timeout — see below. |
| `NVIDIA_REVIEW_MODEL` | same as `NVIDIA_MODEL` | Model for the agents that **judge** work (design gate, inspector, critic). Worth setting to something other than `NVIDIA_MODEL` — see below. |
| `NVIDIA_NO_THINK` | `1` | Send a `/no_think` system turn with every call. Required by the default model, which is a reasoning model — see below. |
| `NVIDIA_BASE_URL` | `https://integrate.api.nvidia.com/v1` | OpenAI-compatible endpoint |
| `OLLAMA_MODEL` | `qwen2.5-coder:7b` | The model `/local` switches to. Nothing needs setting to use `/local`; this only moves where it points. |
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` | Ollama's OpenAI-compatible endpoint |
| `AI_CAD_RESEARCH` | `auto` | Web research: `off` / `auto` / `always`. `auto` looks the object up only when the brief names something real — a link, a brand and model, or something the part must fit. See below. |
| `AI_CAD_SEARCH_URL` | DuckDuckGo lite, then its HTML endpoint, then Bing | Search endpoint, `{q}` is the url-encoded query. Keyless by default. Set it and only that endpoint is tried. |
| `AI_CAD_RESEARCH_TIMEOUT` | `12` | Seconds allowed for one page fetch. |
| `AI_CAD_RESEARCH_IMAGES` | `1` | Fetch the product photo off the page and show it to the researcher. Needs Pillow; switches itself off without it. |
| `AI_CAD_CHECK_ADDIN` | `1` | Check the **running** Fusion add-in before a run builds anything. Fusion holds a loaded module until the add-in is stopped and re-run, and a stale bridge fails as `NameError: poly` *and* silently drops two of the nine design checks. Costs one bridge round-trip; stops the run with the fix rather than warning. |
| `AI_CAD_FRESH_DOCUMENT` | `1` | Start each design run in a new, empty Fusion document when the open one isn't empty. Nothing is deleted — the old document stays open in its own tab. Set to `0` only to build into a document you've set up yourself. |
| `AI_CAD_MAX_RUN_SECONDS` | `5400` | Wall-clock budget for one design run (90 min). A run that spends it stops itself and writes its summary, instead of being killed by you and writing nothing. Time spent waiting on your answer isn't charged. `0` removes the ceiling. |
| `AI_CAD_HEDGE_AFTER` | `45` | Seconds of silence before a short-answer agent's request (design review, analysis, critique; the material choice uses 30) is sent a second time, taking whichever answers first. A stalled request otherwise waits out the 300 s timeout. `off` disables it. Never used with `/local`. |
| `AI_CAD_MAX_RUN_TOKENS` | off | Token ceiling for one run. Off by default — no logged run has ever ended for want of tokens. |
| `AI_CAD_MAX_RUN_CALLS` | off | Agent-call ceiling for one run. Off by default, same reason. |
| `AI_CAD_LESSONS` | `1` | Carry failures that happened in **more than one** previous run into the builder's prompt, read out of `self_correction_logs/`. No model is asked what was learned — see below. |
| `AI_CAD_LEDGER` | `1` | Append one row per run to `self_correction_logs/runs.jsonl` — how far it got, how it ended, what it cost, and which models it used. `python ledger.py` groups the rows by configuration. See below. |
| `AI_CAD_FAST_EDIT` | `1` | Resolve "make it 20 mm taller" as one parameter assignment plus a recompute, instead of re-planning and rebuilding the part. `0` sends every message through the full pipeline. |
| `AI_CAD_LOG_DIR` | `self_correction_logs/` | Where per-run logs go. Read at import time, so it must be set before the process starts. |
| `AI_CAD_BACKEND` | `fusion` | Which CAD a run builds in. `kernel` builds in Athena's own hidden kernel, which Athena starts itself; `fusion` is the add-in. See `CAD_BACKEND.md`. |
| `AI_CAD_KERNEL` | *(searched for)* | Where Athena's own CAD kernel is: a FreeCAD 1.1 `freecadcmd`, or a `FreeCAD.app`. Unset, it is looked for under `~/Library/Application Support/Athena/kernel` and then `/Applications`. See `CAD_BACKEND.md`. |

> Model IDs on build.nvidia.com are namespaced (`publisher/model`). To swap models, set `NVIDIA_MODEL` to any ID from the catalog — e.g. `deepseek-ai/deepseek-r1` (reasoning). `NVIDIA_CODE_MODEL` defaults to whatever `NVIDIA_MODEL` is set to; point it at a coder model if you have one enabled (see the note below on why there isn't a hardcoded one).
>
> NVIDIA's hosted catalog periodically retires models outright (an EOL model
> returns HTTP 410 Gone rather than just disappearing). If a request starts
> failing with a 410, the model named in the error has been retired — check
> https://build.nvidia.com for its replacement and update the corresponding
> env var. A 404 mentioning a "Function" and "account" means the model exists
> but isn't enabled for your account — pick a different one from your own
> build.nvidia.com dashboard rather than assuming any documented model works
> for every account.
>
> `NVIDIA_CODE_MODEL` doesn't have a hardcoded coder-model default for this
> reason: two different "flagship coder" defaults were retired outright
> within months of being set, and a third turned out to require account
> access this project's testing key didn't have. It now defaults to
> `NVIDIA_MODEL` — known to work — rather than guessing again.
>
> **`NVIDIA_REVIEW_MODEL` is worth actually setting.** The design gate reads a
> plan and decides whether it is any good — on the same model that wrote it,
> so it shares that model's blind spots by construction. It has never once
> rejected anything: 12 of 12 logged verdicts passed, 11 with zero issues and
> near-identical wording. Pointing this at a different model is the cheapest
> way to find out whether that reviewer can be made to bite. Two caveats: it
> only affects **text** calls, so with a render attached the inspector and
> critic still use `NVIDIA_VISION_MODEL`; and the harness's own arithmetic
> (`design_checks`) is what actually blocks a bad plan today, which is not
> changed by this either way.
>
> **The default model was chosen from the ledger, not from a bench.**
> `meta/llama-3.3-70b-instruct` was the default for the whole of this project's
> logged history and completed nothing: 5 runs, every one stopping at the
> geometry build, a 60-minute median (35–89 m), and `analysisAgent` reached once
> in 58 runs. `nvidia/nemotron-3-super-120b-a12b` with `NVIDIA_NO_THINK=1`
> reached the materials stage twice and `finished` once, at an 11-minute median.
> That is the comparison `python ledger.py` prints, and it is the "settle it
> with a real run" condition this project set for changing the default —
> `model_bench.py` proves only the mechanical contract. Re-check it the same way
> after changing this.
>
> **`NVIDIA_MODEL` and `NVIDIA_NO_THINK` are one configuration.** The default is
> a reasoning model, and reasoning models answer in `reasoning_content` while
> leaving `content` empty — which every agent here reads as an empty response,
> so the run dies looking like an outage. `/no_think` suppresses that, which is
> why it now defaults on. Point `NVIDIA_MODEL` at a non-reasoning model and set
> `NVIDIA_NO_THINK=0` alongside it; changing one without the other lands on a
> combination nothing has measured. Bench a candidate the way the pipeline will
> actually call it: `python model_bench.py --candidates --no-think`.
>
> **`python model_bench.py --design` grades the plans, not just the JSON.** It
> runs the real `designPlannerAgent` prompt on three briefs and scores each
> plan with `design_checks.check_plan` — the same arithmetic the design gate
> uses — so zero blocking findings per plan is the only good score. Those three
> briefs are the **search set**: the planner's prompt and the checks have both
> been edited with them on screen, so a clean score there can mean the tuning
> landed rather than that the planner improved. `--design --final` also grades
> three **held-out** briefs that nothing has been tuned against. Run the plain
> form while you work and the `--final` form once, at the end.

Other knobs (edit `llm.py` / `pipeline.py`):

| Setting | Default | Description |
|---|---|---|
| `MAX_TOOL_CALLS` | 100 | Max LLM iterations per single-agent `/design` |
| `MAX_REVIEW_ITERATIONS` | 2 | Analysis passes per review loop before escalating |
| `MAX_BUILDER_STEPS` | 60 | Build steps per builder attempt |
| `MAX_PHASE_BUILDER_STEPS` | 90 | Build steps across EVERY attempt in one phase — the cap that actually binds |
| `RESPONSE_TIMEOUT_SECONDS` | 90 | Max wait for Fusion to respond |

### The run budget

Every other budget in this system counts **steps**. These count what actually
ends a run: the logs measure a 9-step build at 36 minutes, a 10-step build at
61, and one abandoned at step 19 after 89. Of 58 logged runs the inspector was
reached once — not because the steps ran out, but because the person watching
gave up.

A run that spends its budget **stops itself**, before buying the next agent call
rather than after it (one call is a measured 60–1000 s, so checking afterwards
overshoots by up to twelve minutes). What it had built stays in the document,
and its `summary.txt` gets written — which a run killed by closing the terminal
never did. The most expensive runs in this project's record are the ones that
left no record at all.

Two things worth knowing. A spent budget is **not a verdict**: it doesn't mean
the design failed, and it doesn't mean it succeeded — it means the run was
stopped, and `summary.txt` says so in those words. And time spent waiting for
*you* to answer a clarifying question isn't charged, so taking your time over a
question can't stop your own run.

### Lessons from previous runs

74 of 217 logged Fusion failures are the same error. Until now every run began
knowing exactly as little as the one before it, and every fix made off that
record was made by a person reading it by hand.

`AI_CAD_LESSONS` carries failures that happened in **more than one** previous
run into the builder's prompt. No model is asked what was learned — a lesson is
a count over what the harness itself recorded (Fusion's own error strings and
the preflight's own objections), and each one names the runs behind it. Two
distinct runs is the bar; a failure that repeated 31 times inside a single run
is one piece of evidence, not 31.

What each lesson carries is the explanation the harness already has for that
error — the same one the builder gets *after* it makes the mistake today,
delivered before it costs a step. The block is capped at four entries so it
can't grow into the prompt bloat it sits next to, and it's empty on a fresh
checkout, since `self_correction_logs/` is gitignored.

---

## Logging

Each `/design` run creates a timestamped directory in `self_correction_logs/`:

```
self_correction_logs/
  runs.jsonl                 (one row per run — see "Comparing runs" below)
  20260626_153045/
    request.txt              (original user prompt)
    summary.txt              (how the run ended, and what it cost per agent)
    step_01/
      tool_call.json         (LLM tool call)
      response.json          (Fusion response)
      render.png             (viewport screenshot)
    step_02/
      ...
```

Inspect these to debug the LLM's reasoning and Fusion execution.

### Comparing runs

`summary.txt` answers "what happened in this run", for a person reading one
run. It cannot answer "did that change help?", because comparing two
configurations means opening two files — and neither of them records which
models the run was using.

So every run also appends one row to `self_correction_logs/runs.jsonl`: how far
down the pipeline it got, how it ended, its steps, scripts, failures, seconds
and tokens, and **the models and switches that run used**. Nothing is asked of a
model; these are numbers the harness already measured.

```bash
python ledger.py            # group the rows by configuration
python ledger.py --rows     # one line per run instead
```

```
  configuration                              runs reached                        completed  working time
  nvidia/nemotron-3-super-120b-a12b +no_thin    2 materials (materials–finished)         1  11m (9m–13m)
  meta/llama-3.3-70b-instruct no_think=off      5 geometry (plan–geometry)               0  60m (35m–89m)
  nvidia/llama-3.3-nemotron-super-49b-v1.5 n    1 requirements                           0  2m  *
  * fewer than 2 runs — printed, not compared.
```

It reports and does not conclude. A configuration with fewer than two runs is
printed with a `*` and never ranked, and the spread is always shown beside the
median — the free tier has been measured at a **24x** latency spread on
identical work an hour apart, so a table that ranks two configurations on one
run each is ranking the queue rather than the models. The design and the
reasoning come from [Meta-Harness](https://arxiv.org/abs/2603.28052); see
`META_HARNESS.md` for the full mapping, including why the automated search loop
that paper is named after is deliberately not built here.

---

## System Requirements

- **Python 3.14**
- A free **NVIDIA build.nvidia.com API key** (`nvapi-...`)
- **Autodesk Fusion 360** (2024+)
- macOS or Windows (Linux not tested with Fusion)

### Installation

1. Get a free API key at https://build.nvidia.com (open any model → "Get API Key").
2. Configure it:
   ```bash
   cp .env.example .env      # then set NVIDIA_API_KEY=nvapi-...
   ```
3. Install Python dependencies:
   ```bash
   pip install -r requirements.txt
   ```
4. (Optional) Run the tests:
   ```bash
   python tests/run_tests.py
   ```
   Needs step 3 first — it refuses to start without the required packages
   and says which, rather than running everything and reporting two dozen
   import failures that look like real ones. Pillow and prompt_toolkit are
   enhancements; the two modules that use them skip instead.

   When you ADD a check, break it on purpose and make sure something goes red:
   ```bash
   python tests/vacuity_sweep.py --all
   ```
   It makes each check return nothing in turn and reports the ones the suite
   does not notice. Slow — it runs the modules once per check — so it is a
   tool for the moment you write a check, not a gate.
5. After installing the Fusion add-in, check it actually works:
   ```bash
   python fusion_selftest.py
   ```
   Builds throwaway bodies in the active design, executes every catalog
   action against real Fusion, and verifies the injected helpers and the
   state fields the review agents rely on, then removes them. Run it on a
   scratch design.

   To see what that would check before opening Fusion at all:
   ```bash
   python fusion_selftest.py --coverage
   ```
   Every group, what it expects, and any action no group covers. Coverage is
   not verification — whether an action has actually been RUN against real
   Fusion is history, and CLAUDE.md is where that is written down.

---

## Supported Fusion API Operations

The multi-agent pipeline builds through `fusion_actions.py`'s **catalog** —
typed, self-verifying operations the builder names and fills slots for,
instead of writing Fusion API Python by hand. Each one renders a script,
checks its own outcome against Fusion, and raises rather than reporting
success on a shell that shelled nothing or a join that left two bodies:

- **Bodies**: revolve (straight, stepped, curved silhouettes), extrude
  (rectangle, polygon, ellipse, arbitrary outline), loft, sweep a handle
- **Cuts & features**: hole, pocket, slot, groove, flute band, counterbore,
  chamfer, fillet, a hole or rib on a round surface, an angled cut
- **Patterns**: rectangular and circular
- **Boolean**: combine (union, subtract, intersect)
- **Assembly**: `make_component`, `joint`, `joint_limit`, `pin_socket`,
  `unfile_component` — a lid that opens, not one evolving solid
- **Text & parameters**: engraved or raised labels, user parameters

Both agentic loops fall back to raw `run_script` Python for anything the
catalog can't yet express — `instructions.py` (single-agent) and
`geometryAgent.py`'s cheatsheet (multi-agent) carry the same working
examples: sketching, 2D geometry, extrude/revolve/shell, fillet/chamfer/draft/
thread, patterns, booleans, sweep/loft/mirror, and applying materials.

See `fusion_actions.py` for the catalog and `instructions.py` for the
complete cheatsheet injected into every single-agent prompt.

---

## Normal Chat

For non-design queries, prompt without `/design`:

```
> What's your name?
I'm Athena, a local assistant for an AI-to-Autodesk-Fusion CAD pipeline.
> How do I create a hole?
You can create a hole by sketching a circle and using extrude with the "cut" operation.
> /design Create a box with a 5mm hole in the center
(agentic design loop runs)
```

---

## Troubleshooting

### "Fusion has not started the Athena Action Runner add-in yet"
- Ensure Fusion is open with an active design.
- Enable the add-in: **Utilities > Add-Ins > Scripts and Add-Ins > Add-Ins > Athena Action Runner > Run**.
- Check that `fusion_response.json` exists in the project root.

### Script execution fails with "Timed out after 90s"
- Fusion may be busy or the add-in crashed.
- Check Fusion's error logs.
- Increase `RESPONSE_TIMEOUT_SECONDS` in `llm.py`.

### LLM produces invalid JSON
- The system automatically attempts one repair.
- If it fails, check the `self_correction_logs/` for the problematic output.
- Consider a larger model or rephrasing the design request.

### Geometry doesn't look right
- Inspect the render in `self_correction_logs/{timestamp}/step_XX/render.png`.
- Review the Fusion state in `response.json`.
- The LLM will often iterate to fix issues if you let it continue.

---

## Development

### File Structure

**Single-agent loop** — one LLM drives the whole build (`python llm.py`):
- **llm.py** – Agentic loop, Fusion IPC, prompt building, logging
- **instructions.py** – System prompt with API cheatsheet, injected every turn
- **fusion_api_surface.py** – The Fusion API surface as data: which members are
  properties, and which exist at all. Read out of the running Fusion by
  `fusion_api_probe.py` rather than guessed at, so `check_script` can reject a
  property called as a method or a member this build does not have. Degrades to
  silence with no generated table, so it is always optional

**Multi-agent pipeline** — ten specialized agents (`python pipeline.py`):
- **pipeline.py** – The harness. Drives the agents through the full flow, parses
  each agent's output, handles pauses, runs the two review loops with iteration
  caps, and does multimodal (render-aware) review. Reuses llm.py's IPC/state/
  NVIDIA client/logging.
- **design_checks.py** – The design rules as arithmetic the harness performs
  itself, rather than prose it asks a model about. `check_plan()` measures a
  plan before anything is built (envelope against the object family's range,
  hollowing and finishing steps present, opening and wall floors);
  `check_geometry()` measures the built part (finishing features in the
  timeline, body count, fill ratio, base footprint). A blocking finding is
  merged into the review's issues and the harness refuses to record a pass
  while it stands.
  The approved plan is rendered back to the builder as a TICK LIST — a builder
  says which numbered plan step each script is building, and a step nothing
  ever claimed is reported to the reviewers and to the next build attempt.
  A plan's last steps are its finishing pass and its one considered detail, and
  a part missing them measures perfectly correct on every other number.
- **fusion_actions.py** – The action catalog: 33 typed, self-verifying
  operations (`revolve_profile`, `shell_body`, `sweep_handle`, `make_component`,
  `joint`, `joint_limit`, ...) a builder names and fills slots for instead of
  writing Fusion API Python by hand. Each template renders the script, checks
  its own outcome against Fusion (a shell that shelled nothing, a join that
  left two bodies, a chamfer that cut zero edges all raise instead of
  reporting success), and `run_actions` batches several into one agent call.
  `builder_view()`/`planner_view()` split how much of it a plan sees vs. a
  builder does
- **revise.py** – "Make it 20 mm taller" as one parameter assignment and a
  recompute against the design's own parameter table, instead of a full
  re-plan and rebuild. `AI_CAD_FAST_EDIT=0` turns it off
- **providers.py** – What `/cloud` and `/local` switch between: base URL, key
  rule, retry budget, the `/no_think` turn and whether a vision model exists at
  all, as one frozen configuration rather than a bare model name
- **budget.py** – The run's wall-clock, token and call ceilings, and the meter
  that decides they're spent. Checked before each agent call rather than after,
  because one call is 60–1000 s; a run that spends its budget stops itself and
  writes its summary rather than being killed and writing nothing
- **lessons.py** – Failures that happened in more than one previous run, read
  out of `self_correction_logs/`. No model is asked what was learned: a lesson
  is a count over what the harness itself recorded, and each one names the runs
  behind it. Empty on a fresh checkout, and capped at four entries
- **research.py** – Web research, and the check that makes it worth having.
  Fetches the pages itself (stdlib only, no new dependencies), then verifies
  every fact the researcher reports against the text it fetched: the quote must
  be in the page and the number must be in the quote. Facts that fail travel on
  marked RECALLED/MISQUOTED/UNSUPPORTED. An enhancement throughout — no network,
  a dead link or a 404 all end with the run continuing on the dimension tables
- **agents/** – One file per agent (`leadAgent.py`, `researchAgent.py`,
  `requirementsAgent.py`,
  `designPlannerAgent.py`, `designReviewAgent.py`, `geometryAgent.py`,
  `analysisAgent.py`, `critiqueAgent.py`, `materialsPlanningAgent.py`,
  `materialsAgent.py`); each holds the `INSTRUCTIONS` string that teaches that
  agent its job
  - `design_knowledge.py` – Not an agent: the shared design facts (ergonomic
    clearances, typical dimensions by object family, how to size the working
    dimension — a vessel's cavity, a slot's width — process rules, edge
    treatment, the D1–D9 defect rubric) that several agents compose into their
    own instructions, plus `FAMILIES` — the checkable subset of the object
    table as data, so `design_checks.py` can measure against it
  - `__init__.py` – Documents the exact pipeline order and exposes the `AGENTS`
    registry the harness dispatches through

**The terminal UI** (`python pipeline.py`):
- **tui.py** – The renderer, the REPL and `--demo`, and **the only place that
  decides what a user sees**. `pipeline.py` emits structured events; this turns
  them into the view. Presentation used to be written twice — a `console.print`
  for the terminal beside an `emit()` for the web GUI — so restraint was
  unenforceable. Adding a `console.print` back into `pipeline.py` re-opens that
  split; emit an event and handle it here instead.
- **filepicker.py** – The OS file dialog behind `/image`, and validation of
  whatever it returns. An enhancement, never a dependency: with no desktop
  session, `/image <path>` still works with no dialog in the picture
- **keepawake.py** – The `caffeinate` behind `/awake`, and the release that has
  to follow it whether the run finishes, fails, or is killed

**Dev tools**, run outside a design session:
- **model_bench.py** – Times the configured models against the mechanical
  contract every agent depends on (`--vision`, `--local`, `--design` for the
  real planner prompt graded by `design_checks`, `--design --final` for
  held-out briefs). Proves the JSON contract, not design judgement
- **fusion_api_probe.py** – Reads every class and member out of a running
  Fusion via attribute introspection and writes `fusion_api_surface.json`,
  which sharpens `check_script`'s preflight. Optional; degrades to silence
- **fusion_selftest.py** – Builds and removes throwaway bodies in the active
  design, executing every catalog action against real Fusion and verifying the
  injected helpers and the state fields the reviewers rely on.
  `--coverage` reports what it would check with no Fusion open at all
- **install_action_runner_addin.py** – Installs `fusion_addin/ai_CAD_action_runner/`
  into Fusion and repoints Fusion at the checkout it's run from. `--dry-run`
  shows what it would change first

**Fusion add-ins** — install one, run it inside Fusion:
- **fusion_addin/ai_CAD_action_runner/** – Current protocol, installed by `install_action_runner_addin.py`
  - `ai_CAD_action_runner.py` – Request handler, state export, script execution
- **fusion_addin/ai_CAD/** – Legacy add-in, installed by `install_fusion_addin.py` (backward compat, not recommended)

**Legacy protocol support** — kept only for `fusion_addin/ai_CAD`'s `latest_actions.json` flow:
- **command_variables.py** – Old-style flat command registry
- **test_fusion_watch.py** – Manual test script for the legacy `latest_actions.json` watcher

### Key Functions

**llm.py**:
- `agentic_design_loop(user_prompt)` – Main loop
- `send_request_to_fusion(type, script)` – IPC helper
- `format_state_for_prompt(state)` – State → LLM-readable text
- `review_image()` – Four-view contact sheet for design review, falling back to
  the single ISO render when Pillow or the ortho views are unavailable
- `check_script(script)` – Pre-flight validation; rejects unrunnable scripts
  before a Fusion round-trip is spent on them
- `call_text_model(prompt)` – LLM call via NVIDIA (OpenAI-compatible)
- `parse_tool_call(json_str)` – Tool-call validation

**pipeline.py** (multi-agent harness):
- `run_pipeline(brief)` – Runs all ten agents through the full flow
- `stage_design_gate(ctx, log)` – Measures the plan with `design_checks`, then
  reviews it and replans until the design passes, before any Fusion work happens
- `_envelope_check(ctx)` / `_geometry_check_block(ctx)` – The measured facts
  handed to reviewers and builders: declared envelope vs built bounding box, and
  the D1/D4/D5/D6 checks computed from the state
- `build_and_review(agent, ctx, phase, log)` – Build + analysis/critique loop with an iteration cap
- `run_builder(agent, ctx, phase, critique, log)` – One builder's run_script/get_state/done loop
- `get_agent_decision(agent, prompt, image)` – LLM call + validate + one repair attempt
- `parse_agent_output(raw, agent)` – Per-agent output validation

**tests/** – Standalone regression scripts (no pytest), driven by
`python tests/run_tests.py`. Each case is a failure that actually occurred:
profiles revolving into a cone, a design gate approving while listing defects,
scripts wasting Fusion round-trips on typos.
- `call_vision_model(prompt, image_path)` – Multimodal call so reviewers see the render

**ai_CAD_action_runner.py**:
- `execute_user_script(script, design)` – Script execution + rollback
- `export_design_state(design)` – State serialization
- `save_render()` – Viewport screenshot
- `handle_execute_script(request, design)` – Main request handler

---

## Brand

**Athena.** The product was originally named `Nurbs` — a non-uniform rational
B-spline is the mathematics real CAD is built on, the reason a solid modeller
can hold a true curved surface rather than an approximation of one, and it was
the shortest way to state what this tool outputs: parametric solids in
Fusion's own kernel, not a mesh that merely looks like the part. It has since
been renamed again, to `Athena`, matching the project's own name. The mark,
the colour and the type below were built for `Nurbs` and carry over
unchanged — nothing about them was specific to the old word.

Names are screened against existing products before adoption, and that screening
is not a formality — **six candidates were killed by it** when the product was
still called `Nurbs`. Scribe (a
[3ds Max CAD plugin](https://www.sinisoftware.com/Plugins/IgNite/Scribe) and an
[AI product](https://scribe.com)), Vernier (an established
[measurement-software company](https://www.vernier.com/products/software/)), Jig
([JigSpace](https://www.jig.com/engineering) owns the domain and sells to
engineering teams), Toolpath (a [funded AI CAM startup](https://toolpath.com/)),
Swarf ([an AI CNC copilot](https://www.swarf.app/)) and Cusp
([CuspAI](https://cusp.ai/)). Search before you fall in love with a word.

**The mark** is an isometric solid with its top face resolved and the rest still
open outline — a part being built up feature by feature. It ships as
`fusion_addin/*/AddInIcon.svg` (white on ink, rounded square), as the inline
favicon of the app's own README, and as the ink the terminal UI
accents with.

Anything new carrying the mark should be checked at **16 px** before adoption.
That test is not a formality: a first draft built on the GD&T datum-feature
symbol — a filled triangle and leader on a baseline, which is the literally
correct symbol — rendered as an unmistakable **download glyph** at every size,
and nothing but rendering it would have shown that. Four of six candidates died
the same way (a desktop monitor, a resize handle, a play button, a blob).

**Colour.** Warm paper ground, ink blue accent. The ink is `#1d3b5c`, and it is
written out in the two `AddInIcon.svg` files. The icons
previously used `#1f6feb`, a blue that appeared nowhere else in the product.

`--faint`, `--red` and `--green` carry 10–13 px text, so they must clear WCAG AA
4.5:1 against **all six** surfaces, not just `--bg`. The surface that decides it
is `--surface-2` (`#e7e3d9`), not the background: `--faint` at `#626871`
measures 5.33 on `--bg` and **4.38** on `--surface-2`, which fails. The shipped
`#5b6069` measures 4.93 at its worst.

**Type.** Prose in the system sans stack. The wordmark, and every measured value
— model name, dimensions, status metadata — in `--mono`, because this is a
measuring instrument and its numbers should read like one. The sans stack used
to lead with `"Söhne"`, a licensed face that resolves on no user's machine and
silently fell through to the system font; the stack now names what actually
renders.

**One deliberate holdout.** The Fusion add-in *directory* and manifest `id`
remain `ai_CAD_action_runner`. Renaming them would leave the previously
installed add-in in place and still running — two bridges watching the same
`fusion_request.json` and racing to answer it. The manifest's display `name` is
`Athena Action Runner`, which is what Fusion's Add-Ins panel actually lists, so
every instruction that tells you what to click names that. The `AI_CAD_*`
environment variables are unchanged for the same reason: renaming them would
silently ignore existing `.env` files.

---

## License

MIT

---

## Future Enhancements

Shipped since this list was written, and left here because what a roadmap
already delivered is the half that goes stale silently:

- [x] **Parametric model editing** — `revise.py`. "Make it 20 mm taller" is one
      parameter assignment and a recompute rather than a rebuild, because the
      artifact is a program with named inputs. `AI_CAD_FAST_EDIT=0` turns it off.
- [x] **Assembly support** — `make_component`, `joint`, `unfile_component` and
      `pin_socket` in the action catalog, plus the components and joints the
      state export now carries. A lid that opens is expressible; before these,
      everything this system could build was one body.

Still open:

- [ ] Multi-design session context — a follow-up still re-derives the part from
      one sentence rather than building on the run before it
- [ ] Export to STEP/STL
- [ ] Web UI for easier interaction
- [ ] Support for other CAD systems (FreeCAD, Fusion on Linux)
