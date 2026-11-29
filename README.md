# Intuition CAD

Natural-language agentic CAD, powered by Claude.

Describe what you want. A pipeline of LLM agents plans the part, builds it as
parametric solids from a catalog of typed operations, reads back the resulting
geometry and a render, and iterates until the design is correct. It builds in
**Intuition CAD's own headless kernel** (FreeCAD 1.1, started and stopped by Intuition CAD) —
see [The CAD](#the-cad-athenas-own-kernel).

---

## Architecture

`pipeline.py` is the primary system: nine specialized agents, and the only one
with a UI over it (see [The Mac app](#the-mac-app)). `llm.py` is the original
holds the shared infrastructure (CAD bridge, state formatting, the model
client) that
`pipeline.py` imports rather than duplicates. Neither calls a CAD API directly:
both go through the backend.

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
      │                        before any CAD work happens
      │
      ├── geometryAgent        plan → build           ─┐
      │                                                │  the action catalog:
      │   Intuition CAD's own kernel: one ops.<action>(...) call
      │         per step (state + stdout + render.png) ─┘  typed operations
      │                                                    in fusion_actions.py
      ├── GEOMETRY REVIEW      analysisAgent → critiqueAgent → rebuild
      └── materialsPlanningAgent → one fixed script applies the material
```

`geometryAgent` builds by naming a catalog action (`run_action` / `run_actions`).
The catalog, `fusion_actions.py`, holds a typed slot list per operation, and
each operation is a function in `kernel/athena_kernel/ops.py`, so the agent
fills in numbers instead of writing raw CAD calls. Every script is checked
before it reaches the CAD (`check_script`),
and every action verifies its own outcome afterward, so a step cannot report
success without proving what it built.

---

## The CAD: Intuition CAD's own kernel

Every design is built in Intuition CAD's own CAD kernel, a headless FreeCAD 1.1 that
Intuition CAD starts and stops itself, with no window and nothing to install into.
`CAD_BACKEND.md` is the design note and records what is built and what is not
yet verified. **Autodesk Fusion was removed as a CAD on 2026-11-11**
(`CAD_BACKEND.md` section 11): to take a part into Fusion, export it as STEP
(`/export step`, or **File > Export** in the app) and open that. An installed
**Athena Action Runner** add-in left in Fusion watches a file nothing writes
any more; stop it and remove it in Fusion's Add-Ins panel.

The kernel is looked for under `~/Library/Application Support/Athena/kernel`,
then in `/Applications`; `AI_CAD_KERNEL` names one directly. There is no CAD
window, so the Mac app draws the part itself, and the review pictures are drawn
by the kernel and written to the `latest_render*.png` files. `/cad` in the
terminal says which CAD is in use.

Every catalog action is one call into the kernel's `ops.py`. The kernel test
modules (`tests/test_kernel*.py`) drive a real kernel and skip when none is
installed.

---

## Quick Start

### 1. The models: an Anthropic key

Every agent runs on Claude. Copy `.env.example` to `.env` and set
`ANTHROPIC_API_KEY` (from https://console.anthropic.com). `AI_CAD_EFFORT`
picks the model: `low` (Haiku 5.5, the default), `medium` (Sonnet 5.5) or
`high` (Opus 5.5).

### 2. The CAD: FreeCAD 1.1, unpacked where Intuition CAD looks

Unpack FreeCAD 1.1's `FreeCAD.app` under
`~/Library/Application Support/Athena/kernel`, or set `AI_CAD_KERNEL` to its
`freecadcmd`. Intuition CAD starts it itself; nothing is opened.

### 3. Check that it works

```bash
python pipeline.py --demo     # scripted run: no key or CAD needed
python tests/run_tests.py     # the suite; the kernel modules drive a real kernel
```

---

## The Mac app

Intuition CAD is a native macOS app (SwiftUI, **macOS 26 or later**). It runs the same
pipeline as the terminal UI, as a child process, and draws each run as a
conversation: your brief, the stages as they work, and questions to answer
inline. The part itself is one view beside the chat, updated live as it is
built; **View > Part** moves it (hidden, beside the chat, filling the window,
or in its own window), and the chat says "Part updated" where it changed.
Every command's keyboard shortcut can be changed in **Settings > Shortcuts**.

```bash
gui/build-app.sh              # build gui/build/Intuition CAD.app and open it
gui/build-app.sh --no-open    # build only
gui/make-dmg.sh               # gui/build/Intuition-CAD.dmg, a drag-to-Applications installer
```

Those build an app for **this** Mac: it runs the pipeline from this checkout.
To make one that runs on another Mac, with its own Python and CAD kernel inside
and nothing to install, use `gui/make-release.sh` (`gui/RELEASE.md`: what you
supply, what it checks, and what has not been run on a Mac yet).

The first launch walks through a short onboarding: what Intuition CAD does, a demo
build, connecting a model key and the CAD, and a first brief. **Help > Welcome to
Intuition CAD** shows it again. `make-dmg.sh` arranges the installer window through
Finder, so its first run asks for permission to control Finder.

The build writes this checkout's path and the `python3` on your PATH into the
app; change either in **Settings > General**. Paste your Anthropic key in
**Settings > Models** (it is saved to this checkout's `.env`). If Intuition CAD's CAD
is not on this Mac, the app says so and where to put it.
**Design > Run a Demo Design** runs the scripted demo with no key and no CAD.

Designs are saved in `~/Library/Application Support/Athena/`, and runs made from
the terminal appear under **Earlier runs**. **Window > Pipeline Log** shows
everything the pipeline prints.

---

## The terminal UI

The same pipeline in the terminal.

```bash
python pipeline.py            # the terminal UI (needs an Anthropic key)
python pipeline.py --demo     # scripted run: no key or CAD needed
python pipeline.py -v         # agent names, thoughts, scripts and errors
```

The default view is one line per stage, updating in place, with the spinner on
the agent currently working. The elapsed column matters: a long model call or a
slow boolean looks the same as a hung run without it.
`+14 −2` is the net feature change read off the CAD timeline, with additions and
removals shown separately. The token count is the provider's own figure where it
reports one, and an estimate where it does not.

The input is pinned to the bottom of the window. A clarifying question from an
agent is printed into the transcript and answered in that same box.

| Command | What it does |
|---|---|
| `/image` | Attach a reference photo. With no argument it opens the OS file dialog; `/image <path>` skips it (use this over SSH). `/image clear` detaches. |
| `/cad` | Show, or switch with `/cad athena` or `/cad fusion`. |
| `/awake` | Keep the machine awake until the run ends (macOS `caffeinate`). |
| `/pause` | Hold the current run at its next checkpoint. `/pause` again resumes. |
| `/stop` | Stop the current run (ctrl-c does the same). |
| `/clear` | Clear the screen. |
| `/exit` | Quit. |

`/image` photos are decoded and downscaled to 1024 px before use, and stay
attached until cleared, so a follow-up such as "make it taller" works from the
same picture. `requirementsAgent` reads the shape from it, the planner and design
gate see it, and it becomes the `WANTED` cell of the reviewers' contact sheet.

`/pause` holds a run rather than ending it. It does not stop an in-flight model
call; the pipeline simply does not move past its next checkpoint until resumed.
`/stop` still wins while paused. Time spent held is credited back to the run's
wall-clock budget.

`prompt_toolkit` and `pillow` are optional: without them you get a plain input
box and a single-view render instead of the pinned box and the contact sheet.

---

## The bridge

`llm.send_request_to_fusion` (the name is the protocol's, kept from when
Fusion was the other backend) sends one request to the kernel process
(`kernel_client.py`) and returns its response. The request types are
`execute_script`, `get_state`, `revert`, `measure`, `export`, `mesh`,
`lookup` and `new_document`. A response carries:

```json
{
  "status": "success",
  "stdout": "print() output captured here",
  "error": null,
  "render_updated": true,
  "state": {
    "design_name": "Untitled",
    "bodies": [{"name": "Body1", "volume_cm3": 392.70, "is_solid": true,
                "bounding_box_mm": {"min": [0, 0, 0], "max": [100, 100, 50]}}],
    "sketches": [],
    "parameters": [],
    "timeline": []
  }
}
```

`sketches` is always empty, because the kernel models directly with no feature
tree; `timeline` is its own operation log. A catalog action is rendered as ONE
call, `ops.<id>(slot=literal, ...)`; a script runs inside a transaction, so a
raise changes nothing.

`python llm.py` used to be a single-agent loop that wrote Fusion API scripts.
It was retired with Fusion; its kernel-native successor is the one agent,
`AI_CAD_AGENT=one python pipeline.py`, which has the catalog as typed tools.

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
say how tall **that** vase is, or that a Raspberry Pi 5 board is 85 × 56 mm with
its mounting holes 58 × 49 mm apart.

**What makes it trustworthy is the check, not the browser.** An agent asked to
research dimensions will answer from memory unless something stops it, and a
remembered number wearing a URL is worse than an admitted guess. So the harness
fetches the pages itself, and every fact the researcher reports has to survive
two mechanical checks against that text:

1. the **quote** must really be in the page (substring, ignoring case and
   whitespace; a paraphrase fails);
2. the **number** must really be in that quote (units converted, so "8.5 cm"
   supports 85 mm).

A fact that passes is marked `VERIFIED` and outranks the typical-dimensions table
for every later stage, because it describes *this* object rather than its family.
It still does not outrank a dimension you gave yourself. A fact that fails travels
on marked `RECALLED`, `MISQUOTED` or `UNSUPPORTED`, and every stage that receives
it is told to treat it as a guess. The run log records the verdict on each fact.

- **It runs only when there is something to look up**: a link or a proper noun in
  the brief, decided without an LLM call. "Design a standard coffee mug" costs
  nothing extra, and researching a generic brief would import one product's
  numbers into a design that should not have them.
- **It costs one agent call** in the normal case. A link is fetched before the
  researcher's first turn. The stage is capped at four turns.
- **Only the checked facts travel downstream**, a few hundred characters, never
  the page text.
- **Fetched text is untrusted data**, framed as such in the prompt that carries
  it. The quote check bounds what a page can do: an injected sentence can at most
  become a quoted claim attributed to the page it came from.
- **It refuses private addresses** (loopback, link-local, RFC1918) on the original
  URL and on every redirect hop.
- **It can never fail a run.** No network, a dead link, a PDF, a page of
  JavaScript or a malformed answer all end with a note and a run that continues on
  the dimension tables.

### It looks at the product photo too

When the page names its own product picture (`og:image`, schema.org `image`, or
the largest `srcset` candidate), the harness downloads it, re-encodes it through
Pillow, downscales it, and shows it to the researcher. That answers what no spec
table can: silhouette, proportion, how the parts meet, colour, finish.

If you did not attach a reference photo yourself, the fetched one becomes your
reference photo. It then reaches the planner, the design gate and the materials
stage, and is composited into the reviewers' contact sheet as the `WANTED` cell.
Your own photo is never replaced, because the two are different claims: yours says
what you want, a fetched one says what that object looks like.

Claims read off a photo are recorded **OBSERVED**, never VERIFIED, and the harness
**rejects any of them that carries a dimension**. A photograph has no scale in it.
Numbers still have to come from a quote in the page text.

The picture goes through the same guards as the page, plus a content-type
allowlist (no SVG, which can carry script) and a check that it actually decodes
as an image. Without Pillow the whole thing switches off.

---

## Configuration

Every agent runs on Claude, through the native `anthropic` SDK
(`anthropic_client.py`). Configure it in `.env` (see `.env.example`). The
`NVIDIA_*` rows below matter only with `AI_CAD_PROVIDER=nvidia`, the old free
endpoint, kept as an opt-in for the pipeline until its code is deleted.

| Env var | Default | Description |
|---|---|---|
| `ANTHROPIC_API_KEY` | — (required) | Your key from console.anthropic.com (`sk-ant-...`). |
| `NVIDIA_API_KEY` | — | Only with `AI_CAD_PROVIDER=nvidia`: a key from build.nvidia.com (`nvapi-...`). `NVIDIA_API_TOKEN` is accepted as an alias. |
| `NVIDIA_MODEL` | `nvidia/nemotron-3.5-super-vl-120b-a12b` | General model for the reasoning agents. **The setting that decides whether a run finishes.** See [Choosing models](#choosing-models). |
| `NVIDIA_CODE_MODEL` | same as `NVIDIA_MODEL` | Code model for the agents that write CAD code (geometry, materials) |
| `NVIDIA_VISION_MODEL` | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` | Vision model for the review agents. Must be vision-capable. Benchmark it on your account first: `python model_bench.py --vision`. |
| `NVIDIA_REVIEW_MODEL` | same as `NVIDIA_MODEL` | Model for the agents that **judge** work (design gate, inspector, critic). Worth setting to a different model. |
| `NVIDIA_NO_THINK` | `1` | Send a `/no_think` system turn with every call. For reasoning models that otherwise answer in `reasoning_content` with an empty `content`. The default model ignores it. |
| `NVIDIA_CONTEXT_TOKENS` | `128000` | The context window the Mac app's context ring measures the lead agent against. |
| `NVIDIA_BASE_URL` | `https://integrate.api.nvidia.com/v1` | OpenAI-compatible endpoint |
| `AI_CAD_RESEARCH` | `auto` | Web research: `off` / `auto` / `always`. `auto` looks the object up only when the brief names something real: a link, a brand and model, or something the part must fit. |
| `AI_CAD_SEARCH_URL` | DuckDuckGo lite, then its HTML endpoint, then Bing | Search endpoint, `{q}` is the url-encoded query. Keyless by default. Set it and only that endpoint is tried. |
| `AI_CAD_RESEARCH_TIMEOUT` | `12` | Seconds allowed for one page fetch. |
| `AI_CAD_RESEARCH_IMAGES` | `1` | Fetch the product photo off the page and show it to the researcher. Needs Pillow; switches itself off without it. |
| `AI_CAD_FRESH_DOCUMENT` | `1` | Start each design run in a new, empty design when the open one isn't empty. Nothing is deleted. |
| `AI_CAD_MAX_RUN_SECONDS` | `5400` | Wall-clock budget for one design run (90 min). A run that spends it stops itself and writes its summary. Time spent waiting on your answer isn't charged. `0` removes the ceiling. |
| `AI_CAD_MAX_RUN_TOKENS` | off | Token ceiling for one run. |
| `AI_CAD_MAX_RUN_CALLS` | off | Agent-call ceiling for one run. |
| `AI_CAD_LESSONS` | `1` | Carry failures that happened in **more than one** previous run into the builder's prompt, read out of `self_correction_logs/`. No model is asked what was learned. |
| `AI_CAD_LEDGER` | `1` | Append one row per run to `self_correction_logs/runs.jsonl`. `python ledger.py` groups the rows by configuration. |
| `AI_CAD_EDIT_STREAM` | `1` | Append one row per edit event (proposed, accepted, rejected, undone, reverted) to `self_correction_logs/edits.jsonl`. Local only, nothing is sent. `python edit_stream.py` summarises it, `--rows` shows it, `--delete` removes it. |
| `AI_CAD_CONDITION` | `pipeline` | The benchmark condition a run is recorded as in the ledger (`FRONTIER.md` §4.3): `A`, `K`, `B`, `B2`, `D` or `pipeline`. Anything else is recorded as `unknown`. Unset with `AI_CAD_AGENT=one`, it is `B`. |
| `AI_CAD_GATEWAY_RETRY_WAITS` | `30,90` | Seconds the harness waits before each of its own retries of a call refused for a transient reason (429/502/503/504, no connection), on top of the SDK's. `off` turns it off. |
| `AI_CAD_MODEL_RETRIES` | `2` | The model client's own retries of a call, before the harness layer above. |
| `AI_CAD_MODEL_TIMEOUT` | `300` (NVIDIA), `600` (Anthropic) | Seconds a single attempt may take. |
| `AI_CAD_PROVIDER` | `anthropic` | Which host serves the models. Claude (Anthropic, `ANTHROPIC_API_KEY`) for every agent; only the word `nvidia` puts the ten-agent pipeline back on NVIDIA's endpoint (`NVIDIA_*` settings). The one agent is always on Claude. |
| `AI_CAD_AGENT` | `pipeline` | Which runtime: the ten-agent `pipeline`, or `one`, ONE agent with native tool use (`FRONTIER.md` §5). Both run on Claude. |
| `AI_CAD_EFFORT` | `low` | `low` / `medium` / `high` picks every agent's model from the table in `providers.py`: `claude-haiku-5-5` / `claude-sonnet-5-5` / `claude-opus-5-5`. Fixed for the whole run. |
| `AI_CAD_MODEL` | — | Pins every agent's model outright, over `AI_CAD_EFFORT`. |
| `AI_CAD_RESEARCH_MODEL` | `claude-haiku-5-5` | The Anthropic model research extraction runs on. |
| `AI_CAD_VISION_MODEL` | `claude-sonnet-5-5` | The Anthropic model that judges a render. |
| `AI_CAD_DELEGATE` | — | `1` with `AI_CAD_AGENT=one` is condition B2 (`FRONTIER.md` §6.6): the agent gets a `delegate` tool that hands bounded jobs to cheap workers on copies of the part, and the ledger row is `B2`. Kernel only. |
| `AI_CAD_AUTHORING` | `program` | How the one agent builds: `program` is one FreeCAD Part program that is the whole design (`program_recipe.py`); `actions` gives back the typed catalog tools and `script`. |
| `AI_CAD_DESIGN_REVIEW` | — | `1`: the one agent states what a real version of the object has (`intent`) and `done` waits for a `critique` made after looking at the latest build. Off until exp3 measures it. |
| `AI_CAD_HELD` | on (off in a research arm) | `0` stops, `1` forces `check` and `done` asking the kernel whether the design holds together (`held`: each body in its part and each joint's moving side slid 1.5 mm along every axis must meet something). On since every exp3 arm passed its sheet with servos that lift out. |
| `AI_CAD_WORKER_MODEL` | `claude-haiku-5-5` | The model `delegate` workers run on. |
| `AI_CAD_KERNEL_POOL` | `3` | Kernel processes the pool holds: the most `delegate` workers that run at once. |
| `AI_CAD_AGENT=tree` | — | Condition `T` (`VISION_AGENT_TREE.md`, **Built**): the one agent is the ROOT of a tree of agents, with `spawn`, `message`, `status`, `wait`, `stop`, `collect`, `apply`, `integrate` and `contract` tools. Section leads and workers run in parallel on copies of the part (each holds one pool kernel) and build against a shared contract; budgets are carved out of the parent's. Kernel only. Not tried against a live model. |
| `AI_CAD_TREE_DEPTH` | `3` | The tree's levels, the root counted as level 1. |
| `AI_CAD_TREE_AGENTS` | `8` | The most agents the tree has live at once. |
| `AI_CAD_TREE_TOKENS` | `2000000` | The tree's token budget when the pipeline sets none; a child's is carved out of its parent's. |
| `AI_CAD_TREE_SECONDS` | `5400` | The root's wall clock when the pipeline sets none; a child's deadline is never past its parent's. |
| `AI_CAD_TREE_ROOT_MODEL` | — | The root's model, over `AI_CAD_MODEL` / `AI_CAD_EFFORT`. |
| `AI_CAD_TREE_LEAD_MODEL` | `claude-sonnet-5-5` | The section leads' model (workers use `AI_CAD_WORKER_MODEL`). |
| `AI_CAD_FUSION_MCP_URL` | `http://127.0.0.1:27182/mcp` | Where Autodesk's local Fusion MCP server answers, for `baseline_run.py` (condition A, `BASELINE_BRIEFS.md`). Fusion must be running with Preferences > General > API > Fusion MCP Server checked. |
| `AI_CAD_GIT` | (bundled, else system) | The git the Project page runs (`GITHUB.md`, `git_repo.py`): this path, else `vendor/git/bin/git` beside the pipeline, else the system's. |
| `AI_CAD_FAST_EDIT` | `1` | Resolve "make it 20 mm taller" as one parameter assignment plus a recompute, instead of re-planning and rebuilding. `0` sends every message through the full pipeline. |
| `AI_CAD_LOG_DIR` | `self_correction_logs/` | Where per-run logs go. Read at import time, so it must be set before the process starts. |
| `AI_CAD_RUNTIME_DIR` | the source folder (a checkout); `~/Library/Application Support/Athena/run` (the app) | Where the pipeline writes its own files: the latest renders, the part's mesh, the run logs. Read at import time. |
| `AI_CAD_KERNEL_HOME` | Intuition CAD's support folder | Where the CAD kernel keeps its FreeCAD settings. Two kernels sharing one damage each other's, so each worker of a swarm gets its own (`python3 athena_mcp.py serve --workspace DIR` sets this; `SWARM.md`). Read at import time. |
| `AI_CAD_BACKEND` | — | Read only to answer it: `fusion` gets a notice that Fusion was removed on 2026-11-11. Every design is built in Intuition CAD's own kernel (`CAD_BACKEND.md`). |
| `AI_CAD_KERNEL` | *(searched for)* | Where Intuition CAD's own CAD kernel is: a FreeCAD 1.1 `freecadcmd`, or a `FreeCAD.app`. Unset, it is looked for under `~/Library/Application Support/Athena/kernel` and then `/Applications`. |

### Choosing models

- **`AI_CAD_EFFORT` picks the model** for every agent from one table
  (`providers.ANTHROPIC_MODELS`): `low` Haiku 5.5 (the default), `medium`
  Sonnet 5.5, `high` Opus 5.5. `AI_CAD_MODEL` pins one outright. The model is
  fixed for the whole run, so a ledger row names the model it measured.
- **Vision is its own role.** The reviewers judge the render on
  `AI_CAD_VISION_MODEL` (Sonnet 5.5 by default); a failed vision call falls
  back to a text-only review rather than ending the run.
- **Compare with a real run, not a guess:** `python ledger.py` prints the
  comparison by configuration.

Other knobs (edit `llm.py` / `pipeline.py`):

| Setting | Default | Description |
|---|---|---|
| `MAX_REVIEW_ITERATIONS` | 2 | Analysis passes per review loop before escalating |
| `MAX_BUILDER_STEPS` | 60 | Build steps per builder attempt |
| `MAX_PHASE_BUILDER_STEPS` | 90 | Build steps across every attempt in one phase. This is the cap that binds. |
| `RESPONSE_TIMEOUT_SECONDS` | 90 | Max wait for the CAD kernel to answer one request |

### The run budget

Every other budget in this system counts **steps**. These count what actually
ends a run: wall-clock time, and optionally tokens and agent calls.

A run that spends its budget **stops itself**, before buying the next agent call
rather than after it, because one call can take minutes. What it had built stays
in the document, and its `summary.txt` gets written. A run killed by closing the
terminal writes nothing.

A spent budget is **not a verdict**: it does not mean the design failed, or that
it succeeded. It means the run was stopped, and `summary.txt` says so. Time spent
waiting for you to answer a clarifying question is not charged.

### Lessons from previous runs

`AI_CAD_LESSONS` carries failures that happened in **more than one** previous run
into the builder's prompt, so a run begins knowing what the ones before it learned
the hard way. No model is asked what was learned. A lesson is a count over what
the harness recorded (the CAD's error strings and the preflight's objections), and
each one names the runs behind it. Two distinct runs is the bar; a failure that
repeated inside a single run is one piece of evidence.

Each lesson carries the explanation the harness already has for that error,
delivered before the mistake costs a step. The block is capped at four entries,
and it is empty on a fresh checkout, since `self_correction_logs/` is gitignored.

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
      response.json          (CAD response)
      render.png             (viewport screenshot)
    step_02/
      ...
```

Inspect these to debug the LLM's reasoning and the CAD execution.

### Comparing runs

`summary.txt` answers "what happened in this run". Comparing two configurations
needs more than that, so every run also appends one row to
`self_correction_logs/runs.jsonl`: how far down the pipeline it got, how it ended,
its steps, scripts, failures, seconds and tokens, and **the models and switches
that run used**. Nothing is asked of a model; these are numbers the harness
measured.

```bash
python ledger.py            # group the rows by configuration
python ledger.py --rows     # one line per run instead
```

It reports and does not conclude. A configuration with fewer than two runs is
printed with a `*` and never ranked, and the spread is always shown beside the
median. The free tier's latency varies widely on identical work, so a table that
ranks two configurations on one run each is ranking the queue, not the models.

The design and the reasoning come from [Meta-Harness](https://arxiv.org/abs/2603.28052).

---

## System Requirements

- **Python 3.14**
- An **Anthropic API key** (`sk-ant-...`)
- **FreeCAD 1.1** where Intuition CAD looks for its kernel (see [Quick Start](#quick-start))
- **macOS 26 or later** for the Mac app; the terminal UI runs on macOS

### Installation

1. Get an API key at https://console.anthropic.com (Settings > API keys).
2. Configure it:
   ```bash
   cp .env.example .env      # then set ANTHROPIC_API_KEY=sk-ant-...
   ```
3. Install Python dependencies:
   ```bash
   pip install -r requirements.txt
   ```
4. (Optional) Run the tests:
   ```bash
   python tests/run_tests.py
   ```
   It needs step 3 first. It refuses to start without the required packages and
   says which, rather than reporting a failure for every module. Pillow and
   prompt_toolkit are enhancements; the two modules that use them skip instead.

   When you add a check, break it on purpose and confirm something goes red:
   ```bash
   python tests/vacuity_sweep.py --all
   ```
   It makes each check return nothing in turn and reports any the suite does not
   notice. It is slow, so use it when you write a check, not as a gate.
5. Put the CAD kernel where Intuition CAD looks (see [Quick Start](#quick-start)).

---

## Supported Operations

The pipeline builds through `fusion_actions.py`'s **catalog** of 54 typed,
self-verifying operations, each one call into the kernel's `ops.py`. The
builder names an action and fills its slots, and each action checks its own
outcome and raises rather than reporting success on a shell that shelled
nothing or a join that left two bodies. Every action is an operation, a
feature or a mechanism; none makes one particular kind of object
(`OBJECT_TOOLS.md`).

- **Profiles on any plane or face**: extrude, revolve and loft a circle,
  rectangle, slot, ellipse, outline with arcs, or spline; regular polygons;
  arbitrary outlines; sweep along a 3-D path
- **Solids**: rods, spheres, cones and frustums, tori
- **Helices**: springs, coils, and external and internal screw threads
- **Cuts & features**: holes of every kind (simple, counterbore, countersink,
  tapped), pockets, slots, grooves, flute bands, perforated surfaces, radial
  ribs, angled cuts, draft, thicken, offset, text on a face, chamfer, fillet,
  shell
- **Moving and sizing**: move and turn, mirror, scale (uniform or per axis),
  split
- **Patterns**: rectangular, circular and along a path
- **Booleans and bodies**: combine (union, subtract, intersect), delete bodies
- **Assembly**: `make_component`, `unfile_component`, `joint`, `joint_limit`,
  `pin_socket`, hinges, motion links: a lid that opens, not one evolving solid
- **Gears**: spur and stacked gears, gear trains, and assembled gear sets
- **Parts library**: real screws, nuts and washers placed by what they mate with
- **Parameters**: user parameters

The one agent also has `measure` (distance, clearance, interference, wall
thickness, sections, fit; read-only) and `look` (a picture of the part).
For anything the catalog cannot yet express, the one agent has a guarded
`script` tool (kernel Python whose declared outcome the kernel checks inside
the script's own transaction; `guarded_script.py`).

---

## Troubleshooting

### "Intuition CAD's CAD kernel was not found"
- Unpack FreeCAD 1.1's `FreeCAD.app` under `~/Library/Application Support/Athena/kernel`, or set `AI_CAD_KERNEL` to its `freecadcmd`.

### Script execution fails with "Timed out ... waiting for the CAD kernel"
- One operation this slow is usually a boolean over hundreds of faces; build it in smaller pieces.
- A Mac that sleeps freezes the kernel: keep the lid open during long runs.

### A model call hangs or returns 504
- Retries are built in (the SDK's own, then the harness's longer waits for a 429/5xx), and a failed vision call falls back to a text-only review. Wait before assuming a bug.

### LLM produces invalid JSON
- The system automatically attempts one repair.
- If it fails, check `self_correction_logs/` for the output that failed.

### Geometry doesn't look right
- Inspect the render in `self_correction_logs/{timestamp}/step_XX/render.png`.
- Review the CAD state in `response.json`.
- The LLM will often iterate to fix issues if you let it continue.

---

## Brand

**Intuition CAD** is the product name.

**The mark** is an isometric solid with its top face resolved and the rest still
an open outline. It ships as `docs/brand/mark.svg` (white on ink, rounded
square), as the favicon of the app, and as the ink the terminal UI accents with.
Anything new carrying the mark should be checked at **16 px** before adoption: a
mark that reads well large can become an unrelated glyph at small size.

**Colour.** Warm paper ground, ink blue accent. The ink is `#1d3b5c`. Text colours
`--faint`, `--red` and `--green` carry 10–13 px text, so they must clear WCAG AA
4.5:1 against **every** surface, not just the background. The surface that decides
it is `--surface-2` (`#e7e3d9`).

**Type.** Prose in the system sans stack. The wordmark, and every measured value
(model name, dimensions, status metadata), in a monospace stack, because this is a
measuring instrument and its numbers should read like one.

**Names that stay.** The product was `ai_CAD`, then `Nurbs`, then `Athena`, and
is now `Intuition CAD`. Anything that would break an install or lose a person's
data kept its older name: the `AI_CAD_*` environment variables (renaming them
would silently ignore existing `.env` files), the `Athena` folders in
`~/Library/Application Support` and `~/Documents`, the `.athena` design-file
extension, `ATHENA.md` in a project folder, and the bundle identifier
`com.athena.app`. CLAUDE.md lists them all. The Fusion add-in (directory
`ai_CAD_action_runner`, shown as `Athena Action Runner`) was deleted with Fusion
on 2026-11-11; a copy still installed in Fusion is inert and can be removed from
Fusion's Add-Ins panel.

---

## Development

### Where things live

`CLAUDE.md` has the module layout, kept next to the code it describes. The three
entry points are:

- `python pipeline.py`: the multi-agent pipeline, with the terminal UI (`tui.py`)
- `AI_CAD_AGENT=one python pipeline.py`: one agent with the catalog as tools
- `gui/build-app.sh`: the Mac app, which runs the same pipeline

**Dev tools**, run outside a design session:
- **model_bench.py**: times the NVIDIA models (opt-in, `AI_CAD_PROVIDER=nvidia`) against the contract every agent depends on (`--vision`, `--design`, `--design --final`).


### Tests

`python tests/run_tests.py` runs the suite. These are standalone scripts, not
pytest, and each case is a failure that actually occurred. They mock the LLM and
CAD layers at the boundary, and the kernel tests drive a real kernel when one is
installed. `test_contracts` checks that the prompts, the code and the docs agree
with each other: a stale number in this README fails it, so update the document
rather than the test.

---

## License

MIT

---

## Roadmap

- [ ] Multi-design session context: a follow-up still re-derives the part from one sentence rather than building on the run before it
- [ ] Finish verifying the kernel backend. `CAD_BACKEND.md` §10 lists what is built and what is not yet verified.
- [ ] Web UI for easier interaction
- [ ] STEP import, so a part can come back from another CAD
