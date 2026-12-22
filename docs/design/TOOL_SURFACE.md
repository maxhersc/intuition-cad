# The tool surface: core by default, the rest behind `--tools all`

2026-12-13. A person's server lists **16 tools** (the CORE set); `--tools all` (or
`AI_CAD_TOOLS=all`, or `install --tools all`) lists all **36**. (17 of 34 when this
note was written; `import` and `view` were added to the core set the same day, when
their branches were merged; `program`, `program_edit` and `init` left it on 2026-12-14, see
**Coding harnesses only** below.) Every runner and
research measurement lists exactly what it listed before. The table is
`athena_mcp.TOOL_TIER`, one line per tool.

## Measured first: what the product offered

The product server, program mode (the default), before this change: **34 tools,
39,294 description characters, 59,967 characters of tool JSON** (33 and 38,275
before `export` landed on `main` the same day); instructions 1,899 of
`MCP_LIMIT` 1,900. (The typed mode, `AI_CAD_AUTHORING=actions`, lists 86: the
catalog's actions are tools there. That is the "about 76 tools" of the first live
listing, before `program` became the default.)

| tool | description chars (all) | tier | chars in core |
|---|---:|---|---:|
| `project` | 713 | core | 713 |
| `init` | 537 | core | 537 |
| `build` | 1,458 | core | 1,100 |
| `contract` | 519 | engineering | — |
| `interfaces` | 1,371 | engineering | — |
| `envelope` | 472 | engineering | — |
| `integrate` | 1,089 | engineering | — |
| `bom` | 1,226 | core | 805 |
| `electrical_show` | 478 | engineering | — |
| `electrical` | 1,976 | engineering | — |
| `power` | 1,175 | engineering | — |
| `harness` | 1,022 | engineering | — |
| `state` | 500 | core | 500 |
| `part` | 626 | core | 626 |
| `measure` | 833 | core | 833 |
| `simulate` | 5,089 | core | 3,618 |
| `study` | 1,214 | engineering | — |
| `accept` | 5,169 | core | 5,169 |
| `check` | 1,645 | core | 1,085 |
| `rewind` | 742 | engineering | — |
| `done` | 364 | core | 364 |
| `search` | 355 | engineering | — |
| `fetch` | 146 | engineering | — |
| `facts` | 335 | engineering | — |
| `photo` | 178 | engineering | — |
| `catalog` | 461 | core | 461 |
| `recipe` | 270 | engineering | — |
| `undo` | 280 | engineering | — |
| `component` | 1,121 | engineering | — |
| `program` | 3,781 | core | 3,747 |
| `program_edit` | 478 | core | 478 |
| `render` | 1,039 | core | 1,039 |
| `review` | 1,613 | core | 1,073 |
| `export` | 1,019 | core | 1,019 |

**After:** core = 17 tools, 23,167 description characters (59 % of 39,294), 33,588
characters of tool JSON; instructions 1,866. `all` is unchanged, byte for byte.
With `import` and `view` merged: core = 19 tools, 26,903 description characters (of
43,036 for all 36).

### Which tools runs call

**No per-tool call counts are in this checkout.** Benchmark run folders live on the
owner's Mac (`/Users/Shared/athena-bench`), the checkout has no
`self_correction_logs/`, and the analysis files (`benchmark/research/exp*_analysis.json`) keep
scores, turns and tokens, not tool names. What is recorded:

- `benchmark/research/REPORT.md`: "Agents do not use checks they are offered"; `simulate`
  was used 2-5 times a run when offered; `require` was never used unforced (0 of 9).
- `docs/notes/research.md`: every research turn ever logged, 5, called neither
  `fetch` nor `search` (the app's research agent; over MCP the client has its own
  web tools).
- `ENGINEERING_MCP.md` step 9, the one Claude Code live run on a project
  (2026-12-01): it used `project.toml` requirements, `electrical.json`, `check` and
  `simulate` (3 times, never `stress`); it never called `render`.
- `DESIGN_REVIEW.md`: one live `review`, by a subagent.

Measuring this properly is a column in `benchmark/experiment.py` (the stream has
every call) and is not built.

## The tiers, and why

**Core** (a design session needs it on turn one): `project` (the first read),
`init` (lays out a fresh folder: the first-run path), `build` (a design is a file),
`program` / `program_edit` (the design as code, for a client with no file tools),
`state`, `measure` (the numbers), `render` (the only way to see it), `simulate`
(every machine and strength question; the one checking tool runs did use),
`accept`, `check`, `done` (the acceptance loop), `part` (sourced sizes, no
dimension from memory), `catalog` (gears, hinges, threads as `ops.<id>()`),
`bom` (what to make and buy, and the mass), `review` (a reader that did not build it),
`export` (STEP, STL or 3MF: how the part leaves for a slicer or another CAD; a
`--run-dir` server still does not list it, as on `main`).

**Engineering** (beyond one part, an older way to edit, or the web):
`contract`, `interfaces`, `envelope`, `integrate` (agent teams on one project),
`electrical_show`, `electrical`, `power`, `harness` (the wiring record), `study`
(parameter sweeps), `rewind`, `undo`, `recipe` (a design is a file: edit `P` and
`build`, or git), `search`, `fetch`, `facts` (Claude Code has its own web tools),
`photo`, `component`.

In the typed
mode `script` and `rewind` are core (`TYPED_CORE`), since its instructions build
with them.

## The switch

- `serve --tools core|all`; `AI_CAD_TOOLS=core|all` when no flag; default `core`.
- `--dev`, `--run-dir` and a research arm (`ATHENA_ARM`) list `all` unless the
  flag itself says otherwise; an inherited `AI_CAD_TOOLS` changes none of them.
  `benchmark_launch` passes `--run-dir` and no `--tools`, and
  `experiment.product_prompt` calls `instructions()`, whose default is `all`.
  `swarm` configs pass `--tools all`: agent teams are what the contract is for.
- `install --tools all` registers the full set; `install` alone, the core set.
- A tier decides what is LISTED, not what runs: a tool outside the set still
  answers a call made by name.
- The left-out tools are said in ONE line of the core instructions ("More tools
  (contract, wiring, studies): the person restarts the server with --tools all")
  and one line of `project`'s answer, so a model can tell the person.

## Descriptions tightened (core only)

`CORE_DESCRIPTIONS`: `simulate` states `beam`, `buckle`, `stress` and `print` in
one line each, and `args: {"help": true}` now answers every query's full line
(it answered only the six dynamics queries); `build`, `check`, `bom` and `review`
are said shorter; `program` drops its last sentence ("No imports beyond math; no
files."), which contradicted the list of imports the same text allows. What the
tests pin (units, NOT MEASURED / INCOMPLETE, `Reads only`, the files written, the
kinds of a body) is kept and pinned on the core text too. `accept` is not padded
(it is the list of kinds and their fields) and is unchanged. The `all` texts are
unchanged, so the contradiction in `program` is still in them: a measured text,
left for the owner.

## A new tool

One line in `TOOL_TIER` (and one in `ANNOTATIONS`, as before);
`test_athena_mcp` fails on a listed tool with neither. A core tool named in the
instructions must be core (pinned).

## Not verified

- That a model does better, or spends less, with 17 tools than with 34: no live
  run, and no benchmark arm compares the two (`--run-dir --tools core` would).
- Which tools runs call: not counted (above).
- That a model relays the "--tools all" line to the person when it needs a
  left-out tool.
- How Claude Desktop or any client but Claude Code treats a call to a tool it was
  not listed (the server answers it; Claude Code does not send one).

## Coding harnesses only (2026-12-14)

The owner: Intuition CAD is for coding harnesses (Claude Code, Cursor, VS Code,
Windsurf, Codex), each of which writes and reads files and runs commands itself;
Claude Desktop is not a supported client, and `install` no longer registers with
it. So the three core tools that existed only for a client with no file tools
moved to `engineering`: `program` and `program_edit` (write the design's file and
`build` it) and `init` (three folders). In the core set `build`'s description
carries the program's names in their place (`athena_mcp._core_build`), so nothing
the model needs to write a design is lost. Core = 16 tools, 25,336 description
characters (of 43,036 for all 36). `all`, every runner and every research arm are
unchanged.

**Not verified:** a live session building a design with `build` alone. The
benchmark agents called `program` and `program_edit` 20 to 33 times a batch; a
coding harness writing the file instead has not been measured.

