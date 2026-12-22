# Intuition CAD as Claude Code's engineering environment

> **2026-12-09:** The app this note keeps beside the server was removed on 2026-12-08 (`MCP_ONLY.md`): the MCP server is the whole product, and `git`, `doc` and `note` stay defined only for a research arm.

Status: **questions answered 2026-11-29** (the owner's answers in §11: parts as
`.py` files, electrical v1 as proposed, `done` only reports, plain MCP with no
plugin). **Built: step 1 (measured), step 2 (the concurrent server, a kernel per
design), step 3 (designs as files, `project`, `init`, `build`), step 4 (assemblies:
`use(...)`, nested, staleness by content hash), step 5 (`interfaces.json` under a file
lock, `interfaces`, `envelope`, `contract`, `integrate`), step 6 (the project-level `check`
with a `scope`, requirements in `project.toml`, `bom`), step 6a (`simulate("stress")`, a
finite-element query validated against closed forms), step 7 (the electrical record,
`power`, `harness`, the seated check, the BOM section), step 8 (every description
rewritten to stand alone for a project, `install` and `doctor` updated).** Step 9, the live
run with subagents on a whole project, is not made.
It follows the pipeline removal (`PIPELINE_REMOVAL.md`), which has landed.
**Live check, 2026-11-29** (a real `claude -p` session, Sonnet 5.5, against the
built server in a fresh project): `project`, `init`, a part file written with
Claude Code's own Write tool and built (16 cm3), edited with its Edit tool and
rebuilt (19.2 cm3, the change reported), rebuilt unchanged (free), then two
subagents each wrote and built a part through the shared server, and `project`
listed all three fresh. Nothing in it looked wrong to the client. Not
exercised there: an agent team, more than two concurrent callers, any
assembly. One cosmetic defect seen, `project` printing "1 body(ies)", is fixed.

## 0. What the owner asked for (2026-11-29)

> I want to make this as powerful and capable as possible. The goal is for
> Claude Code to be able to use the MCP as a complete engineering environment,
> taking full advantage of its native capabilities, tools, and workflows.
> [...] subagents, agent teams where supported, parallel execution, task
> management, planning, and tool orchestration. [...] designing an entire
> robotics project [...] across mechanical, electrical, and other engineering
> disciplines [...] one coherent, integrated design. [...] sufficiently
> powerful and composable tools that Claude Code can decide how to use them,
> rather than forcing it into a predefined workflow. [...] design, modify,
> inspect, validate, and manage entire complex engineering projects.

So the unit of work is a **project of many parts across disciplines**, not a
part. The intelligence and the orchestration are Claude Code's: its planning,
its task list, its subagents and teams, its own file and shell tools. The
server's job is to be the engineering ground truth they all work against:
geometry, measurement, simulation, the parts library, and checks across the
whole project. It must not own a workflow.

## 1. What Claude Code gives a server, and what that forces

Read from the Claude Code docs on 2026-11-29 (mcp, sub-agents, agent-teams,
plugins-reference, skills). Where the docs do not say, it says so.

| Claude Code | What it means here |
|---|---|
| Subagents get MCP tools; a subagent definition can name servers (`mcpServers`) and tools (`tools: mcp__intuition__*`). A named server **shares the parent's connection**. Nesting to 3 levels. | Several subagents call ONE server process at once. |
| Agent teams (experimental, `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1`): each teammate is a full, separate Claude Code session that loads the project's MCP servers itself. Shared task list and mailbox; "two teammates editing the same file leads to overwrites". | Several server processes, each with its own kernel, on ONE project folder. |
| Claude Code's own tools: Read, Edit, Write, Grep, Bash, git, its task list, plan mode. | Its best tools work on **files**. Anything we keep only inside the server, it cannot read, diff, grep, branch or review. |
| Images in results are shown to the model; text results are cut at 25,000 tokens (`MAX_MCP_OUTPUT_TOKENS`) and over 50,000 characters saved to a file. | Big answers (a full state, a sweep's table, a BOM) belong in a file in the project, with a short answer naming it. |
| Tool search is on by default; tool descriptions are the documentation (server `instructions` are cut at about 2,000 characters, measured earlier). | Fewer, composable tools with self-contained descriptions. |
| Plugins bundle an MCP server (`${CLAUDE_PLUGIN_ROOT}`), skills, subagent definitions, slash commands, hooks and `bin/` in one install. Skills load only when used. | Knowledge (how to write a design program, how to size a servo, how to budget power) can ship as skills that cost nothing until wanted. A workflow does not have to be imposed for the knowledge to be there. |
| Roots: the server is told the launch folder; `CLAUDE_PROJECT_DIR` is set. | The project folder is known without guessing (today we use the cwd). |
| **Measured 2026-11-29** (Claude Code 2.1.332, `benchmark/research/mcp_probe/`, a logging server and a real `claude -p` session): three parallel calls to one tool in one message reach the server **one at a time**, each only after the previous result; with `annotations: {readOnlyHint: true}` on the tool they arrive **together** (1.74 s, 2.00 s, 2.11 s). Three **subagents** each calling the tool arrive within 1.3 s of each other on the **same connection** while the first is still running, with no annotation. | (a) Subagents DO call one server at once, so the server must answer concurrently (§6). (b) Every tool that only reads must carry `readOnlyHint: true`, or Claude Code serialises the main session's own parallel calls. (c) A tool that writes is serialised by Claude Code within one agent, so concurrent writes arise only across subagents or teammates. |

Two consequences decide the rest:

1. **The project on disk is the shared truth.** Agent teams mean separate
   server processes with separate kernels, so the only thing they share is the
   folder. Every design, assembly, interface, electrical record and result
   lives there as a file Claude Code can read, edit, diff and commit; a
   kernel only ever holds a build of those files.
2. **The server is concurrent.** Today `mcp_stdio.StdioServer.serve` answers
   one call at a time, and the kernel runs one request at a time. Three
   subagents sharing the connection queue behind each other, and one 20 s
   sweep stalls all of them.

## 2. What the server is today, against the goal

The one agent's toolset over MCP, 23 tools in program mode: `program`,
`program_edit`, `recipe`, `undo`, `state`, `measure`, `simulate`, `render`,
`accept`, `check`, `done`, `rewind`, `begin`, `part`, `catalog`, `search`,
`fetch`, `facts`, `photo`, `note`, `doc`, `git`, `component`. It is good at one
part. Against a project:

| Gap | Today |
|---|---|
| **One part at a time.** A design is addressed by a `session` name the client invents; it lives in the kernel and in the run log, not in the project. | `session` slots, `mcp-<random>` ids, four designs open in the kernel. |
| **Designs are not files.** The program is inside a `.athena` JSON or only in the kernel; Claude Code edits it through `program_edit`'s exact replacements, never with its own Edit, Grep or git diff. | `program_recipe`, `design_store`. |
| **No assembly of parts.** A part can place a published component (`place_part component:<id>`, a frozen BREP), but there is no live assembly that references other designs, rebuilds when one changes, and is checked as a whole. | `components.py`, `place_part`. |
| **Coordination exists only inside the agent tree.** Envelopes, interfaces with one owner, held change requests and rechecks are `contract.py`, held in memory by `agent_tree.py`. | Not reachable over MCP. |
| **Mechanical only.** The parts library holds boards, connectors, power parts and servos, but there is no electrical model: no nets, no power budget, no harness, no check that every electrical part has somewhere to sit. | `parts/`, `design_knowledge`. |
| **No bill of materials** across parts, fasteners, library parts and electrical parts, with mass and source. | `mass` per design only. |
| **Sequential, one kernel.** | §1. |
| **A run ceremony.** `begin`, `done`, a ledger row per run: right for a benchmark, a workflow imposed on a project. | `_metered_run`. |

## 3. Principles

1. **Primitives, not a workflow.** Every tool does one thing and says what it
   did in numbers. No tool sequences other tools, decides an order or
   delegates. Planning, splitting work across subagents and integration
   order are Claude Code's.
2. **Files are the truth; the kernel is a cache.** A design is a Python file
   in the project. Building reads the file; nothing a tool does is lost when a
   server process ends; two servers building the same file get the same part.
3. **Every discipline meets in one project model**: the designs, the
   assemblies, the interfaces between them and the electrical record all
   reference each other by name, so one call can check the whole.
4. **Informs, never refuses** (the owner's standing rule): ambiguity is
   answered with what was measured, not a refusal. A check that could not run
   says NOT MEASURED, never passes.
5. **No model in the server.** Over MCP it runs on the person's Claude login
   with no API key (unchanged).
6. **Big answers go to files**, with a short summary and the path.
7. **Plain MCP only** (owner, 2026-11-29): no Claude Code plugin, no skills,
   no subagent definitions, no hooks. The server stands alone and works the
   same in any MCP client; what it knows is in its tool descriptions and in
   the answers of its own tools.

## 4. The project model, on disk

A project is a folder (usually a git repository). Proposed layout, every file
plain text that Claude Code can read and edit directly:

```
robot-arm/
  ATHENA.md                     the person's rules (unchanged)
  project.toml                  name, units, the requirements (acceptance items at project level)
  parts/                        one design program per part
    base.py   shoulder.py   upper_arm.py   gripper.py
  assemblies/
    arm.py                      places parts and other assemblies, declares joints
  interfaces.json               the contract: envelopes, interfaces with one owner, change requests
  electrical.json               components, pins, nets, power rails, harness
  components/                   published parts (exists today)
  build/                        written by the server, gitignored: STEP, STL, renders, reports
```

- **A part** is today's program (`P = {...}` and FreeCAD `Part` code with
  `ops.<id>()`), in its own file. `program_recipe` already reads and rewrites
  `P` with `ast`, so a parameter change stays model-free.
- **An assembly** is a program too, with two more names: `use("parts/shoulder.py",
  at=..., name=...)` brings in another design's bodies as a part, and the
  existing `joint(...)` / `link(...)` join them. An assembly can use an
  assembly. Building it builds (or reuses, by file hash) each part it uses.
- **Interfaces** are `contract.py`'s record moved to a file: an interface (a
  bolt pattern, a shaft and its bore, a servo's horn, a connector's cut-out)
  has one owner and its users, and a spec of numbers. A part program can say
  `provides("shoulder.servo_mount")` or `uses(...)` next to the geometry that
  meets it, so the check knows which faces to measure.
- **Electrical** (v1, deliberately small): components from the parts library
  (boards, servos, batteries, regulators, connectors) with their pins and
  ratings and sources, nets between pins, power rails with their sources and
  loads, and a harness of wires whose ends name a connector on a part. It is
  a record to check, not a schematic editor and not a PCB tool.

## 5. The tools

About 25, grouped. Every one takes `project` implicitly (the root) and
`design` (a path) where it acts on one; `session` goes away.

**Project**
- `project`: the whole project in one answer: parts, assemblies, interfaces
  (owners, users, open requests), electrical summary, what is stale (a file
  changed since its last build), the last check's failures. The first thing
  any subagent reads.
- `init {name}`: the layout above in an empty folder.

**Build and inspect** (one design or assembly, by path)
- `build {design}`: builds the file, returns what it made (bodies, sizes,
  volume, what changed since the last build of that file) and the
  `physical_findings`; the part is kept by the file's hash, so a second build
  of an unchanged file is free. `program` and `program_edit` stay, writing the
  file, for a client that prefers them.
- `state`, `measure`, `simulate`, `render {view, section, explode, highlight}`
  as today, on a named design. `render` writes the PNG into `build/` and
  returns it as an image.
- `export {design, format}`: STEP, STL, 3MF into `build/`.

**Integrate and validate** (the whole, or any assembly)
- `integrate {assembly}`: every pair's interference and clearance, every
  declared interface measured against the faces that meet it (do the four
  holes of `shoulder.servo_mount` line up with the servo's, does the shaft fit
  the bore with the stated fit), each part inside its envelope, every
  electrical component seated on a body, every harness wire's length along
  the assembly.
- `check {scope}`: the project's requirements (`project.toml`) plus each
  design's acceptance items, re-measured; one table, written to `build/` with
  a summary. Today's `accept` and `check` become this, keyed to files.
  Nothing refuses on its result (owner, 2026-11-29: "only report and let
  Claude Code decide"): `done`, if it stays at all, records the result.
- `simulate` already sweeps joints, finds collisions and computes statics,
  mass and balance; on an assembly it covers the whole machine.
- `simulate("stress", ...)`: a real linear-static FEA of one body, for the
  shapes the beam formulas cannot answer (a gusseted bracket, a boss beside a
  hole, a pocketed web). Fixed faces and face loads by selector, E, Poisson
  and yield each with a tagged source; it answers the peak von Mises stress
  and where, the displacement, the safety factor, the reaction against the
  load, and its warnings (a peak at a fixed edge is the mesh, not a yield; a
  printed part is not isotropic). `gmsh` and `ccx` from the kernel's FreeCAD,
  run as separate processes on a copy of the shape, so it reads and never
  writes. A point load, a failed solve or a `guess` source reads NOT MEASURED
  with the reason. (Superseded 2026-12-08 by `SOURCES_INFORM.md`: a figure that is the caller's own estimate is used, judged and named, never NOT MEASURED or INCOMPLETE for that alone.) Designed and validated in `GENERATIVE.md` §5 (stage a);
  its optimizer loop (stage b) is not built, because Claude Code runs that
  loop itself by editing `P` and calling `stress`.

**Coordinate** (the contract, for subagents and teammates)
- `interfaces {action: list | declare | request | accept | reject}`: the
  contract's own rules (one owner; anyone may request; only the owner or the
  root accepts; an accepted change marks every user for recheck). File-locked,
  so teammates in separate processes cannot lose each other's edits.
- `envelope {part, box}`: the space a part may occupy, checked by `integrate`.

**Electrical**
- `electrical {action: show | add | connect | set}`: edits `electrical.json`
  (or Claude Code edits it directly; the tool validates either way).
- `power`: each rail's load against its source (current, power), with every
  number's source, and a battery's run time at stated duty cycles.
- `harness`: each wire's route length from the assembly, gauge against
  current, connector mates.

**Parts and the bill of materials**
- `part`, `catalog`, `search`, `fetch`, `facts`, `photo`, `component` as
  today.
- `bom {assembly}`: every part with count, material, mass, source; library
  parts, fasteners and electrical components with their source; what has no
  mass or no source is named. Written to `build/bom.csv` too.

**Gone from the MCP surface**: `begin` and `done` as a ceremony (a run is
recorded per change, which the benchmark still reads); `rewind`, `undo` and
`recipe` become unnecessary when the program is a file under git, but stay
until a live run shows nobody needs them; `git`, `doc` and `note`, which
Claude Code does better with its own tools (they stay in the app).

## 6. Concurrency and long work

- **One kernel per design being built**, from a pool (`kernel_pool.py`
  exists, cap 3 today; raised and made per-server). Calls on different designs
  run at once; calls on one design are ordered.
- **The server answers calls concurrently** (a thread per call, replies
  written under a lock), so a subagent's sweep does not stall another's
  `state`. Each call's cost is the kernel it waits on, not the queue.
- **Long calls report progress and can be cancelled** (`notifications/progress`,
  `notifications/cancelled`). A sweep or a take-apart that runs past a stated
  time gives its partial answer, as `time_limit_s` already does.
- **Separate processes (teams) are safe by construction**: files are the
  truth, builds are keyed by file hash, `interfaces.json` and
  `electrical.json` are written under a file lock with a read-check-write.

## 7. No plugin: plain MCP only

The owner's decision (2026-11-29), after a plugin with skills, subagent
definitions and a rebuild hook was proposed and discussed. So:

- the server is registered as today (`athena_mcp.py install`, or any client's
  own MCP config) and nothing else is installed into Claude Code;
- every tool's description stands alone, as it already must under the
  ~2,000-character cap on instructions;
- the edit loop is Claude Code editing a part's file, then calling `build`;
  no hook rebuilds behind its back;
- Claude Code's own subagents use the tools as they are; no agent roles are
  defined for it.

## 8. How the robotics example would go (an illustration, not a workflow)

"Design a 4-axis desktop robot arm that lifts 200 g, runs off USB-C PD."

Claude Code plans; it calls `init`, writes `project.toml`'s requirements
(reach, payload, footprint, supply), and declares the interfaces it can see
(base to shoulder, each servo's mount and horn, the controller's mount, the
USB-C cut-out) with owners. It sizes the servos with `simulate`'s statics on a
rough arm. It starts three subagents: one for the base and controller
enclosure, one for the arm links, one for the electrical record. Each builds
its parts with `build`, reads `project`, and asks for interface changes with
`interfaces request`. The main session runs `integrate` and `check` on
`assemblies/arm.py` as parts land, sends the failures back to whichever
subagent owns them, and finishes with `bom`, `power`, `export` and a commit.
Another session could run it entirely differently; nothing in the server
prefers this order.

## 9. The order of work, after the pipeline removal lands

Each a commit with its tests, per the repo's convention; each verified on the
real kernel.

1. **Measure Claude Code first. DONE 2026-11-29** (§1): yes for subagents,
   and for the main session only on `readOnlyHint` tools. So §6 is needed.
2. **Concurrent server, kernel per design** (§6). **BUILT 2026-11-29.** A thread
   per call, a lane per design, a kernel process per design (`kernel_pool.home`,
   cap 5, then shared), `readOnlyHint` on every read, progress heartbeats,
   cancel that stops WAITING (the kernel finishes what it was given), `done` only
   reports. Not verified: a live Claude Code run against it; more than three
   concurrent subagents; kernel memory at the cap on a small machine.
3. **Designs as files**: `build {design}` from a `.py` path, keyed by hash;
   `program` / `program_edit` write the file; `session` replaced by `design`.
   **BUILT 2026-11-29.** `build` reads `parts/<name>.py` and runs it as `program`
   runs code; keyed by SHA-256 plus a state fingerprint (so a kernel that lost the
   part rebuilds); `program` / `program_edit` / `undo` / `rewind` write the file,
   `program_edit` edits the file as it is now; `project` and `init`; renders and
   answers over 20,000 characters under `build/`; `begin`, `git`, `doc`, `note`
   off the MCP list (step 8's list part); `session` kept as a deprecated alias for
   a scratch design with no file, `design` replaces it. Not verified: a live Claude
   Code session editing files and calling `build`; two servers (a team) on one
   folder; `assemblies/` is laid out but nothing builds from it yet (step 4).
4. **Assemblies**: `use(...)` in a program, nested; `simulate` and `measure`
   on the assembly. **BUILT 2026-11-29.** `use(path, at=, rotate= | axis=, angle=,
   name=, grounded=)` places another design as one part (bodies `<name>.<body>`);
   the harness resolves each placed design before the program runs (built, or found
   kept by content hash under `build/uses/`, written by the kernel's `export_bodies`
   and read back as exact BREPs), so it works across the kernel processes; a design's
   hash includes every design it places, so editing a part makes the assemblies above
   it STALE in `project` and `build` of the assembly rebuilds exactly what changed
   (the answer says which designs were placed and which rebuilt); cycles are refused
   in words. Not carried into the assembly: a used design's own joints and gear links
   (it is one rigid part); not verified: a live Claude Code session writing an
   assembly, agent teams (two server processes on one folder are tested, not a
   team), assemblies of dozens of parts (the cost is a kernel per design up to the
   cap, then shared).
5. **Interfaces and envelopes** as a file, with `integrate` measuring them.
   **BUILT 2026-11-29.** `interfaces.json` is `contract.py`'s record (reused, with a
   tolerant `restore` and piecewise `declare_interface` / `set_envelope`), changed only
   by a read-check-write under an `fcntl` file lock, so two server processes lose no
   edit; tools `interfaces {list|declare|request|accept|reject|acknowledge}`,
   `envelope {part, box}`, read-only `contract` (so a read does not serialise Claude
   Code's parallel calls) and read-only `integrate {assembly}`: every pair of parts, each
   part against its envelope, each declared interface of kind `gap`, `contact`, `fit`
   (diametral clearance, limits stated by the caller: no fit-class table exists in
   the repository) or `coaxial`, measured from the spec's body names; anything it cannot
   measure reads NOT MEASURED with what to add. `project` lists held requests and
   rechecks. Not built: other interface kinds, a part's program marking its own faces,
   `integrate` marking rechecks itself (it reports; a person or agent runs
   `interfaces` to mark). Not verified: a live Claude Code agent team using it.
6. **Project-level check and `bom`.** **BUILT 2026-11-30.** `project.toml` holds
   `[[requirement]]` tables (acceptance items that name a `design`); `check {scope}`
   (`project`, `assembly:<path>`, a design path) builds stale designs first and says
   so, measures the requirements and each design's own `accept` items, writes ONE
   table to `build/check.md` and answers with the counts and every non-pass; nothing
   refuses; a kernel refusal, an incomplete or guessed mass, a cut-short sweep and a
   design that did not build are NOT MEASURED. (Superseded 2026-12-08 by `SOURCES_INFORM.md`: a figure that is the caller's own estimate is used, judged and named, never NOT MEASURED or INCOMPLETE for that alone.) `check` is not read-only (it may
   build); `bom {assembly}` is (it writes `build/bom.md` and `build/bom.csv`): identical
   bodies grouped, a library part's source, a body with no material MISSING and the
   total INCOMPLETE; step 7 adds the electrical section. Not verified: a
   live Claude Code session using either; `accept` items of a design in ANOTHER server
   process (they live in the server that holds the design; only `project.toml`'s
   requirements are shared).
6a. **`stress`** (`GENERATIVE.md` §5). **BUILT 2026-11-30.** `simulate("stress")`: `gmsh`
   and `ccx` as separate programs on a copy of one body; fixed faces and face loads by
   selector, E, Poisson and yield each with a tagged source; peak von Mises and where,
   displacement, safety factor, reaction against the load, warnings. A point load, a
   moment, a guess or missing source, or a missing or failed solver is answered NOT
   MEASURED with the reason, never refused. Validated on the real kernel against a
   cantilever, a tube, a bar in tension, Lame's thick tube and gravity, on three-size mesh
   series whose measured errors are the tolerances in `tests/test_kernel_stress.py`; each
   break listed in `GENERATIVE.md` §5 (wrong fixed face, wrong load face, units off by 1000,
   Poisson 0.5, E halved, load flipped, reaction omitted) makes that validation fail.
   Acceptance kinds `fem_stress` and `fem_displacement`. **gmsh and ccx are GPL and are used
   only as separate programs; whether a release ships them (with notices and source) or strips
   them (and `stress` reads NOT MEASURED there) is still the owner's decision** (§10;
   `gui/make-release.sh` and `RELEASE.md` are untouched). Not verified: a live Claude Code
   session using it; shapes with curved faces beyond a tube; parts over about 100 000
   elements (the cap); a release bundle (the tools were probed in the development kernel only).
7. **Electrical v1.** **BUILT 2026-11-30.** `electrical.json` (components with sourced
   ratings, pins and a seat; nets; rails with a supply and loads; a harness of wires and
   connector mates), edited by `electrical {show|add|connect|set|remove}` under the same
   file lock as the contract (its own lock file), read by `electrical_show`, `power` and
   `harness` (all read-only, no kernel), and by `integrate` (the SEATED check) and `bom` (an
   electrical section whose mass is not added to the mechanical total). Every number carries
   a source; a guess, a bare number or a missing one is INCOMPLETE, never a pass; OVER only
   on sourced numbers alone. (Superseded 2026-12-08 by `SOURCES_INFORM.md`: a figure that is the caller's own estimate is used, judged and named, never NOT MEASURED or INCOMPLETE for that alone.) The parts library holds no electrical rating, so every rating is
   the caller's. Positions are in the assembly's frame. `harness` lengths are straight-line
   LOWER BOUNDS; no ampacity table exists, so gauge is compared only when the person gave
   an `ampacity_a`. Not built: a schematic, a PCB, circuit simulation, derating, a routed
   length, a position that follows a design's own placement. Not verified: a live Claude Code
   session writing the record; an agent team writing it (two server processes are tested).
8. **The surface trimmed and described.** **BUILT 2026-11-30.** `begin`, `git`, `doc` and
   `note` were already off the MCP list (step 3). Every tool's description was audited and
   those that spoke of a part, a run or the app were rewritten to stand alone for a project
   (what it reads and writes, units, NOT MEASURED / INCOMPLETE where it measures, other tools
   only as a pointer); the instructions (1,775 characters) say the folder is the project and
   name each family; `done` says it never refuses; `rewind`, `undo` and `recipe` are KEPT
   (the rule above: no live run has shown nobody needs them) and say how they relate to a
   design that is a file. `install` prints the `claude mcp add` line and says to open the client
   in the project; `doctor` says whether `gmsh` and `ccx` are present (information) and
   whether the folder has `parts/`. `tests/test_athena_mcp.py` pins the descriptions, the
   annotations and the instructions. Not verified: how a live Claude Code session reads the
   new texts; whether Claude Desktop's start folder is a project.
9. **A live run**: Claude Code with subagents on `robot-arm-4`
   (`BENCHMARK.md` §3.2) as a project, scored on its sheet, plus one
   electrical item checked by hand.
   **RUN 2026-12-01 (Sonnet 5.5, Claude Code with subagents, 15 minutes, $2.94 reported):**
   the agent made `parts/` for the base, turret, upper arm, forearm and tip (four by
   subagents), `assemblies/arm.py` with four joints, 17 requirements in `project.toml`
   (all passed) and `electrical.json` (the only sourced number is the 5 V from the brief;
   `power` INCOMPLETE as it should be). The independent scorer: **10 of 11** `robot-arm-4`
   items; `wall` failed at 1.51 mm, a screw hole cut into a servo stand-in that the agent's
   own wall requirement left out. `done` ended not done on `held:base.base` (slides out -z:
   the table is not a body); **fixed the same day** (`held.py`, `on_table`: a body resting
   on z = 0 cannot be slid down; the rebuilt arm now reads held). It never called `render`
   or `look`, and used `simulate` three times and never `stress`. One run, one model, one
   small assembly: it shows the toolset works end to end, not that it scales.

## 10. Not known, and the risks

- Measured (step 1, §1): subagents share one connection and call at once;
  the main session's parallel calls overlap only for read-only tools. Not
  measured: agent teams (separate processes, so separate servers), a server
  under many concurrent subagents (more than three), and whether Claude Code
  cancels a call on a subagent's stop.
- Electrical v1 checks a record; it does not know whether a circuit works.
  Numbers come from datasheets with sources or are the caller's, as the
  mechanical ratings are today; nothing will be looked up from memory.
- Interfaces are only as good as the faces a program marks; an interface no
  program marks is measured from the declared numbers only, and says so.
- More tools cost context for every session that loads them; tool search
  defers them, but every description has to stand alone.
- The app (Swift) has no view of a multi-part project; this note is the MCP
  only. The app keeps working on single designs.
- **GPL, found 2026-11-27 and still open** (`GENERATIVE.md` §2.1 and decision
  2): `gmsh` and `ccx` are GPL, `CAD_BACKEND.md` and `SIMULATION_MACHINES.md`
  say they must not ship, and `gui/make-release.sh` copies the whole FreeCAD
  app into the bundle without stripping them; `RELEASE.md` does not mention
  it. A release built today very probably carries both (not confirmed by a
  build). `stress` uses them only as separate programs, so either answer stays
  open: ship them with GPL notices and their source after a legal reading, or
  strip them and `stress` reads NOT MEASURED in a release. That decision is the
  owner's, at the release audit `CAD_BACKEND.md` already requires.

## 11. Questions for the owner

Answered 2026-11-29:

1. **Design files in the project**: yes, each part is a `.py` file under
   `parts/`, in the person's repository.
2. **Electrical scope for v1**: yes, components, nets, power rails, a harness
   and the checks in §5; no schematic drawing, no PCB, no circuit simulation.
3. **`done` over MCP**: report only. The client decides when it is done; a
   failing or unmeasured item is reported in the answer, never a refusal.
4. **The plugin**: no. Plain MCP only (§7).
