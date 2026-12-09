# Intuition CAD

Describe a part in plain English and get real CAD back: parametric solids in
Intuition CAD's own kernel, not a mesh.

One Claude agent writes the design as a program, builds it, reads back what it
made (sizes, volumes, a picture, measurements, simulations), and keeps going
until the numbers you asked for are met. The same tools are also an MCP
server, so Claude Code, or any MCP client, can drive the CAD itself on your own
Claude login with no API key.

---

## How it works

```
your request
     │
     ▼
the no-model edits first        "make it 20 mm taller", a picked face, a typed number
     │
     ▼
one_agent.turn                  one model, native tool calling, inside a metered run
     ├── program / program_edit   one FreeCAD Part program that IS the design
     ├── catalog                  gears, hinges, threads, shells, patterns... as ops.<id>() in the program
     ├── state / look             what was built, and a picture of it
     ├── measure / simulate       distances, walls, fits; mass, balance, joint loads, sweeps, beams
     ├── accept / check / done    the numbers the design must meet, measured by the harness
     ├── part / search / fetch / facts / photo   real dimensions, each with a checked source
     ├── recipe / undo / rewind   the program back, the previous one, a change with no model call
     └── note / doc / git / component / ask_user   the project around the part
```

What holds it together:

- **A design is a program.** One FreeCAD `Part` program, with its numbers in a
  top-level `P = {...}`. Changing a number edits `P` and rebuilds, with no
  model call.
- **A build happens or it doesn't.** Each program runs inside a kernel
  transaction, so one that raises changes nothing.
- **The harness measures, the model decides.** The agent states what the
  design must meet (a gap, a wall, a reach, a mass, a load); `check` and `done`
  measure each item against the real solid. An item that could not be
  measured says NOT MEASURED and why, and is never counted as passed.
- **It checks that a design holds together**: every body is held in its part,
  and the assembly can be taken apart.
- **No number from memory.** A dimension comes from you, from the parts library
  (every value cites a source), or from a fetched page whose quote contains it.

---

## Quick start

1. **Python 3.14** and the dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. **A model key.** Copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY`
   (from https://console.anthropic.com). Over MCP no key is needed; see below.
3. **The CAD kernel.** Unpack FreeCAD 1.1's `FreeCAD.app` under
   `~/Library/Application Support/Athena/kernel`, or set `AI_CAD_KERNEL` to its
   `freecadcmd`. Intuition CAD starts and stops it itself; nothing is opened.
4. **Check it works**, with no key and no CAD:
   ```bash
   python pipeline.py --demo
   ```

---

## Three ways to use it

### The Mac app

A native macOS app (SwiftUI, **macOS 26 or later**) that runs the agent as a
child process and draws the run as a conversation. The part is one live view
beside the chat; **View > Part** puts it beside the chat, fills the window
with it, or gives it a window of its own.

```bash
gui/build-app.sh              # build gui/build/Intuition CAD.app and open it
gui/build-app.sh --no-open    # build only
gui/make-dmg.sh               # gui/build/Intuition-CAD.dmg, a drag-to-Applications installer
```

These build an app for **this** Mac, running the agent from this checkout.
`gui/make-release.sh` makes one that runs on another Mac, with its own Python
and kernel inside (`gui/RELEASE.md` says what you supply and what has not been
run on a Mac yet).

- The first launch walks through what it does, a demo build, a model key and
  the CAD. **Help > Welcome to Intuition CAD** shows it again.
- **Settings > Models**: add providers and keys (Claude by default, or any
  OpenAI-compatible host) and tick the models you want in the message box.
- **Design > Run a Demo Design** runs the scripted demo with no key and no CAD.
- **Window > Pipeline Log** shows everything the agent's process prints.
- Every command's shortcut can be changed in **Settings > Keyboard Shortcuts**.
- Designs are saved in `~/Library/Application Support/Athena/`.

### The terminal

```bash
python pipeline.py            # the terminal UI
python pipeline.py --demo     # a scripted run: no key or CAD needed
python pipeline.py -v         # also the agent's thoughts, programs and errors
```

| Command | What it does |
|---|---|
| `/image` | Attach a reference photo: a file picker, or `/image <path>` (use this over SSH); `/image clear` detaches it. |
| `/export` | Save the part as `/export step`, `/export stl` or `/export 3mf`. |
| `/save`, `/open` | Save the design as a `.athena` file, or open one and rebuild it. |
| `/cad` | Which CAD builds the part (always Intuition CAD's own). |
| `/awake` | Keep the Mac awake until the run ends. |
| `/pause` | Hold the run at its next checkpoint; `/pause` again resumes. |
| `/stop` | Stop the run (ctrl-c does the same). |
| `/clear`, `/exit` | Clear the screen, quit. |

`prompt_toolkit` and `pillow` are optional: without them the input box is a
plain one and pictures are a single view.

### Claude Code, or any MCP client

```bash
python3 athena_mcp.py doctor      # Python, packages, the CAD kernel, gmsh/ccx, the project folder
python3 athena_mcp.py install     # register it with Claude Code (--client claude-desktop | print)
# by hand, the same thing:
claude mcp add -s user athena -- python3 "$PWD/athena_mcp.py" serve   # from this checkout
```

Open Claude Code in the folder of your project: **the folder the server is started in
is the project** (its `ATHENA.md`, `parts/`, `assemblies/`, `interfaces.json`,
`electrical.json`, `project.toml` and `build/`). Claude Desktop is registered the same
way (`install --client claude-desktop`, or paste the `--client print` config into any
other client); which folder it starts the server in is its own choice. `doctor` also
says whether `gmsh` and `ccx` are present (only `simulate stress` needs them; without
them it answers NOT MEASURED and nothing else changes) and whether the folder has `parts/`.

The server is the agent's own toolset with the model taken out: the client's
model is the intelligence, so it runs on your Claude login with **no API key**,
and no tool calls a model. Nothing is a workflow: the tools are primitives, each
description says what it reads, writes and measures, and the client (its planning,
its subagents, its own file tools and git) decides the order.

- Each tool's rules are in its own description, because Claude Code cuts a
  server's instructions at about 2,000 characters.
- **A design is a file** in your project: `parts/base.py` (a Python program,
  `P = {...}` for the numbers you may change, then FreeCAD `Part` code). The
  client writes and edits it with its own file tools and calls `build`;
  `project` says which files are fresh or stale and what the last `check`
  failed; `init` lays the folder out. Renders and long answers land in the
  project's `build/` (gitignored). Every design-level tool takes an optional
  `design` (a path, or a name that means `parts/<name>.py`); `session` still
  works as a name for a scratch design with no file.
- **An assembly is a file too**: `assemblies/arm.py` places other designs with
  `use("parts/shoulder.py", at=(0, 0, 40), name="Shoulder")` and joins them with
  `joint(...)`. `build` builds (or finds, by content hash) each part it places and
  says which it rebuilt; edit a part's file and `project` shows every assembly
  above it stale, and a `build` of the assembly rebuilds only that part.
  `simulate`, `measure`, `check` and `render` take the assembly as a `design`.
- **Interfaces between parts** are a file too, `interfaces.json`: who owns each
  (a gap to keep, a shaft in its bore), who builds to it, and a spec of numbers;
  `interfaces` declares and changes them (the owner's change applies, anyone
  else's is held for the owner; edits from several agents never overwrite each
  other), `envelope` gives a part the box it may occupy, and `integrate` measures
  a built assembly against all of it: every pair of parts, each envelope, each
  interface. What it cannot measure it says so, it never guesses a pass.
- **The whole project checked, and a bill of materials.** `project.toml` may hold
  requirements (`[[requirement]]` tables: an id, a sentence, the `design` it is
  measured on and the fields of an `accept` item, e.g. `kind = "mass"`,
  `max_g = 400`). `check` with `scope` = `project`, `assembly:assemblies/arm.py` or a
  design path builds what is stale first (and says so), measures the requirements
  and each design's own `accept` items, writes one table to `build/check.md` and
  answers with the counts and every item that is not a pass, with its number. It
  never refuses; a measurement that could not be made is NOT MEASURED, never a
  pass. `bom` lists a built assembly's bodies, identical ones grouped, with
  material, mass and the source of each number (a library part names its library
  entry; a body with no material has its mass MISSING and the total reads
  INCOMPLETE), in `build/bom.md` and `build/bom.csv`.
- **A real stress check.** `simulate` with `stress` solves one body by finite elements
  (`gmsh` and `ccx`, run as separate programs on a copy, so the design is untouched):
  fixed faces and face loads by selector, the modulus, Poisson's ratio and yield stress
  each with a source. It answers the peak von Mises stress and where, the displacement,
  the safety factor and whether the reaction equals the load, and says that a peak at a
  support's edge is the mesh, not a prediction (judge the stress away from it). A force at
  a point, a missing number or a missing solver reads NOT MEASURED with the reason; a number
  that is your own estimate is solved and named in the answer.
- **The electrical record** is a file too, `electrical.json` (a record to check: no
  schematic, no PCB, no circuit simulation). Components (kind, library part, ratings,
  pins, the body each is seated on), nets, power rails (voltage, supply, loads) and a
  harness (wires, connector mates); every number carries a source (`datasheet`, `brief`,
  `measured`, `calculated`, `guess`), and the parts library holds no electrical rating, so
  they are yours. `electrical` edits it (safe with several agents writing), `electrical_show`
  reads it; `power` sums each rail's loads against its supply (peak and average, margin,
  watts, a battery's run time) and says INCOMPLETE, never a pass, for a missing current or
  rating, and uses a guessed or unsourced number, naming it as your own estimate; `harness` gives each wire's straight-line length (a lower
  bound on the real wire), flags a stated route that is impossibly short, compares gauge to
  current only if you gave an ampacity, and lists connector mates; `integrate` checks each
  component sits on its body, and `bom` lists the electrical components beside the bodies.
- The server answers calls **concurrently**: calls on different designs run at
  once, each in a CAD kernel process of its own (`AI_CAD_KERNEL_POOL`, default
  5); calls on one design run in order. Tools
  that only read say so (`readOnlyHint`), so Claude Code runs its own parallel
  reads together; long calls send progress, and a cancelled call stops being
  waited for (the kernel finishes what it was given).
- `done` over MCP only reports: it lists what fails or could not be measured,
  ends the run and records it as not done, and leaves the decision to the client.
- `serve --workspace DIR` gives a server its own kernel settings, logs and
  renders, for running many at once; `swarm --root DIR --count N` writes one
  config per worker. See `SWARM.md`.
- `serve --dev` adds the research tools: the held briefs, the benchmark's own
  scorer, the run ledger, run logs and the test suite.
- Git, notes and documents are the client's own tools; the server offers none of them.
- `rewind`, `undo` and `recipe` are kept for clients that work through the server rather than
  the files; for a design that is a file they are the same as editing `P`, `git checkout` and
  reading the file, and their descriptions say so.

The whole-project design is `ENGINEERING_MCP.md`. Built: designs as files, assemblies,
interfaces and `integrate`, the project-level `check` and `bom`, `simulate stress`, the
electrical record, the concurrent server and a kernel per design. Not yet run: a live
Claude Code session with subagents on a whole project.

---

## Designs and projects

- **A project is a folder.** `ATHENA.md` in it holds your standing preferences
  (printer, nozzle, material, walls, "no supports") in your own words, and the
  agent reads it on every request. `ATHENA-answers.md` remembers your answers
  to standing questions.
- **A design is a `.athena` file**: plain JSON holding the request, the program
  and its history. Opening one replays it into the kernel and names the step
  that fails, if one does.
- **Every accepted change is a git commit** when the project is a git
  repository (marked `Athena-Auto: yes`, never pushed); a push or a pull
  request asks you first.
- **Components** are parts a project reuses (a board, a device): published to
  `<project>/components/` with their exact solid, and placed by their mounting
  faces.
- **Export** as STEP (to take a part into another CAD), STL or 3MF.

---

## Real dimensions

- **The parts library** (`parts/`) holds real screws, nuts, washers, bearings,
  boards and more. Every value cites a source (publisher, URL, date), and an
  entry is `verified` only with two sources of different kinds from two
  publishers. `python3 parts_library.py <query>` looks one up.
- **Research** is three tools: `search`, `fetch` a page, and `facts`, which
  marks a fact VERIFIED only when its quote is really in a page fetched in that
  run and its number is really in the quote (units converted, so "8.5 cm"
  supports 85 mm). Anything else is kept, marked as unverified. Private
  addresses are refused on the URL and every redirect.
- **`photo`** makes a fetched product picture the design's reference photo. A
  photograph has no scale, so no dimension is taken from one.
- Over MCP, the client's own web search is usually better than the built-in
  `search` (some search engines challenge automated clients); `fetch` and
  `facts` still do the checking.

---

## Checking a design

- **`measure`** reads and never writes: `distance`, `clearance`,
  `interference`, `wall_thickness` (a sample, which reads thicker than the
  truth when it misses, never thinner), `section` and `fit`.
- **`simulate`**: `mass` and `balance` (from the kernel's densities or your
  own, each with a tagged source), `statics` (the load each joint holds at a
  pose), `sweep` (joints driven through their limits, the first collision of
  each pair found to 0.05 degrees), `reach`, and `beam` / `buckle` (closed-form
  deflection, stress and buckling, with every assumption stated).
- **`held`** slides each body against the rest of its part and asks whether
  the assembly can be taken apart with the fasteners out.
- Strength values (E, yield) and ratings are always the caller's, with a
  source. No strength table exists in the repo, and none is invented.

---

## Configuration

Configure it in `.env` (see `.env.example`); the model and its keys can also be
set in the app's **Settings > Models**. `NVIDIA_*` settings matter only with
`AI_CAD_PROVIDER=nvidia`, the old free endpoint; `.env.example` lists them.

**Models**

| Env var | Default | Description |
|---|---|---|
| `AI_CAD_EFFORT` | `low` | `low` / `medium` / `high`: Haiku / Sonnet / Opus 5.5, from `providers.ANTHROPIC_MODELS`. Fixed for the run. |
| `AI_CAD_MODEL` | — | Pins the model outright, over `AI_CAD_EFFORT`. |
| `AI_CAD_PROVIDER` | `anthropic` | The host. `nvidia` uses NVIDIA's endpoint and the `NVIDIA_*` settings. Other providers are added in Settings > Models. |
| `AI_CAD_VISION_MODEL` | `claude-sonnet-5-5` | The model that judges a render. |
| `AI_CAD_RESEARCH_MODEL` | `claude-haiku-5-5` | The model for research extraction (`providers.py`). |
| `AI_CAD_WORKER_MODEL` | `claude-haiku-5-5` | The model `delegate` workers run on. |
| `AI_CAD_MODEL_RETRIES` | `2` | The model client's own retries of a call. |
| `AI_CAD_GATEWAY_RETRY_WAITS` | `30,90` | Seconds the harness waits before each of its own retries of a call refused for a transient reason (429/5xx, no connection). `off` turns it off. |
| `AI_CAD_MODEL_TIMEOUT` | `300` (NVIDIA), `600` (Anthropic) | Seconds one attempt may take. |

**The agent**

| Env var | Default | Description |
|---|---|---|
| `AI_CAD_AGENT` | `one` | The one agent, or `tree` for it as the root of a tree of agents (`VISION_AGENT_TREE.md`; not tried against a live model). `pipeline` answers that the ten-agent pipeline was removed (`PIPELINE_REMOVAL.md`). |
| `AI_CAD_AUTHORING` | `program` | `program`: one Part program is the design. `actions`: the typed catalog tools and a guarded `script` instead. |
| `AI_CAD_HELD` | on (off in a research arm) | `0` stops `check` and `done` asking whether the design holds together and comes apart. |
| `AI_CAD_FACTS` | on (off in a research arm) | `0` stops `check` saying what it measured unasked: bodies sharing volume as built and each made body's thinnest wall, with where. |
| `AI_CAD_DESIGN_REVIEW` | — | `1`: the agent states what a real version of the object has, and `done` waits for a critique made after looking at the latest build. Off by default. |
| `AI_CAD_DELEGATE` | — | `1`: a `delegate` tool hands bounded jobs to cheap workers on copies of the part (condition B2). |
| `AI_CAD_KERNEL_POOL` | `3` (`5` for the MCP server) | Kernel processes the pool holds: the most workers that run at once; the MCP server gives each design one, and designs past the cap share a kernel. |
| `AI_CAD_REVIEWER` | — | `1`: the one agent gets a `review` tool, a reader that did not build the design looking at a copy of it (`DESIGN_REVIEW.md`). The MCP server's `review`, which only prepares the packet, is listed unless this is `0`. |
| `AI_CAD_REVIEW_MODEL` | the model in force | The model the app's reviewer runs on. |
| `AI_CAD_TREE_DEPTH` | `3` | The tree's levels, the root counted as one. |
| `AI_CAD_TREE_AGENTS` | `8` | The most agents the tree has live at once. |
| `AI_CAD_TREE_TOKENS` | `2000000` | The tree's token budget when none is set; a child's is carved out of its parent's. |
| `AI_CAD_TREE_SECONDS` | `5400` | The root's wall clock when none is set. |
| `AI_CAD_TREE_ROOT_MODEL` | — | The root's model, over `AI_CAD_MODEL` / `AI_CAD_EFFORT`. |
| `AI_CAD_TREE_LEAD_MODEL` | `claude-sonnet-5-5` | The section leads' model. |

**Runs and edits**

| Env var | Default | Description |
|---|---|---|
| `AI_CAD_MAX_RUN_SECONDS` | `5400` | Wall-clock budget for one run (90 min). A run that spends it stops before its next call and writes its summary; time waiting on your answer is not charged. `0` removes it. |
| `AI_CAD_MAX_RUN_TOKENS` | off | Token ceiling for one run. |
| `AI_CAD_MAX_RUN_CALLS` | off | Model-call ceiling for one run. |
| `AI_CAD_FAST_EDIT` | `1` | Resolve "make it 20 mm taller" as a change to one number and a rebuild, with no model call. `0` sends every message to the agent. |
| `AI_CAD_FRESH_DOCUMENT` | `1` | Start a new design in a new, empty document when the open one is not empty. Nothing is deleted. |
| `AI_CAD_RESEARCH` | `auto` | `off` / `auto` / `always`; `off` stops the web fetches of `delegate`'s research worker. |
| `AI_CAD_SEARCH_URL` | DuckDuckGo lite, then its HTML endpoint, then Bing | The search endpoint, `{q}` the url-encoded query. Set it and only that one is tried. |
| `AI_CAD_RESEARCH_TIMEOUT` | `12` | Seconds allowed for one page fetch. |
| `AI_CAD_RESEARCH_IMAGES` | `1` | Fetch a page's product photo. Needs Pillow. |
| `AI_CAD_LESSONS` | `1` | `lessons.py`, which counts failures that recurred across earlier runs' logs (the `--dev` `lessons` tool). `0` turns it off. |

**Files, logs and the kernel**

| Env var | Default | Description |
|---|---|---|
| `AI_CAD_KERNEL` | *(searched for)* | The kernel: a FreeCAD 1.1 `freecadcmd` or `FreeCAD.app`. Unset, it is looked for under `~/Library/Application Support/Athena/kernel`, then `/Applications`. |
| `AI_CAD_KERNEL_HOME` | Intuition CAD's support folder | Where the kernel keeps its FreeCAD settings; each server of a swarm gets its own. Read at import time. |
| `AI_CAD_BACKEND` | — | Read only to answer it: `fusion` gets a notice that Fusion was removed on 2026-11-11 (`CAD_BACKEND.md` §11). |
| `AI_CAD_LOG_DIR` | `self_correction_logs/` | Where per-run logs go. Read at import time. |
| `AI_CAD_RUNTIME_DIR` | the checkout; `~/Library/Application Support/Athena/run` in the app | Where renders, the part's mesh and run logs are written. Read at import time. |
| `AI_CAD_LEDGER` | `1` | One row per run in `self_correction_logs/runs.jsonl`. |
| `AI_CAD_EDIT_STREAM` | `1` | One row per edit event in `self_correction_logs/edits.jsonl`. Local only; `python edit_stream.py` summarises it, `--delete` removes it. |
| `AI_CAD_CONDITION` | `B` | The benchmark condition a run is recorded as (`FRONTIER.md` §4.3). |
| `AI_CAD_GIT` | (bundled, else system) | The git the Git page runs: this path, else `vendor/git/bin/git`, else the system's. |
| `AI_CAD_FUSION_MCP_URL` | `http://127.0.0.1:27182/mcp` | Autodesk's local Fusion MCP, for the baseline runner `baseline_run.py` (condition A) only. |

Other limits, in the code:

| Setting | Default | Description |
|---|---|---|
| `MAX_AGENT_CALLS` | 80 | Model calls the one agent may make in one turn (`one_agent.py`) |
| `HISTORY_TURNS` | 8 | Earlier turns of the conversation the agent is shown (`one_agent.py`) |
| `MCP_LIMIT` | 1900 | Characters of server instructions kept for Claude Code; the rest is in the tool descriptions (`athena_mcp.py`) |
| `RESPONSE_TIMEOUT_SECONDS` | 90 | Longest wait for the kernel to answer one request (`llm.py`) |

---

## Logs and the ledger

Every run writes a folder in `self_correction_logs/` (`request.txt`,
`summary.txt` saying how it ended and what it cost, and each step's tool call,
response and render), and one row in `self_correction_logs/runs.jsonl`: how it
ended, its acceptance items passed and given up, seconds, tokens, and the model
and switches it ran with.

```bash
python ledger.py            # the rows grouped by configuration
python ledger.py --rows     # one line per run
```

It reports and does not conclude: a configuration with fewer than two runs is
marked `*` and never ranked, and the spread is shown beside the median.

---

## Troubleshooting

- **"Intuition CAD's CAD kernel was not found"**: unpack FreeCAD 1.1's
  `FreeCAD.app` under `~/Library/Application Support/Athena/kernel`, or set
  `AI_CAD_KERNEL` to its `freecadcmd`.
- **"Timed out ... waiting for the CAD kernel"**: usually a boolean over
  hundreds of faces; build it in smaller pieces. A Mac that sleeps freezes the
  kernel, so keep the lid open during long runs.
- **A model call hangs or returns 504**: retries are built in (the SDK's, then
  the harness's longer waits). Give it a minute before calling it a bug.
- **The part doesn't look right**: each step's render and the CAD's response
  are in `self_correction_logs/<run>/`.
- **Fusion**: it was removed as a CAD on 2026-11-11. Export a STEP file and
  open that. A leftover **Athena Action Runner** add-in in Fusion does nothing
  and can be removed from Fusion's Add-Ins panel.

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
data kept its older name: the `AI_CAD_*` environment variables, the `Athena`
folders in `~/Library/Application Support` and `~/Documents`, the `.athena`
design-file extension, `ATHENA.md` in a project folder, and the bundle
identifier `com.athena.app`. `CLAUDE.md` lists them all.

---

## Development

- **`CLAUDE.md`** has the module layout and the rules, next to the code they
  describe; `docs/notes/` holds the history behind them.
- **Entry points**: `python pipeline.py` (the terminal), `python3 athena_mcp.py`
  (the MCP server), `gui/build-app.sh` (the Mac app). All three run the same
  agent.
- **Tests**: `python tests/run_tests.py` (or `run_tests.py <filter>`). Plain
  scripts, no pytest; each case is a failure that actually happened. They
  mock the model at its boundary; the kernel tests drive a real kernel and
  skip when none is installed. `test_contracts` checks that the prompts, the
  code and the docs agree, so a stale number in this README fails it: update
  the document, not the test.
- **Before you finish**: `python -m ruff check . --select F,E9`.
- When you add a check, break the thing on purpose and confirm the check
  fails. `python tests/vacuity_sweep.py --all` does that for every check in
  turn, slowly.

---

## Licence

Intuition CAD is closed source, with no open-source licence. The FreeCAD
kernel it bundles keeps its own licence (LGPL-2.1-or-later) and runs as a
separate process; `CAD_BACKEND.md` §2b says how the two are kept apart.

---

## Roadmap

- [ ] Claude Code as a whole-project engineering environment: built (parts,
      assemblies, interfaces, electrical, a bill of materials, a concurrent
      server); a live run with subagents on a whole project is not made yet
      (`ENGINEERING_MCP.md`)
- [x] A stress analysis (FEA) query beside the beam formulas
      (`GENERATIVE.md` §5)
- [ ] The Mac app seen through a live one-agent run
- [ ] Finish verifying the kernel (`CAD_BACKEND.md` §10)
- [ ] STEP import, so a part can come back from another CAD
