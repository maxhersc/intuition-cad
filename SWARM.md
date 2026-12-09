# Running Intuition CAD from an agent swarm

> **2026-12-09:** Since 2026-12-08 the server is the product, not a view of the app (`MCP_ONLY.md`); tool counts below are of when this was written.

How to point many Claude Code agents at the app's CAD harness with no GUI and
no API key, and get data you can write a paper from. The design and what is
still unbuilt are in `MCP.md`; the protocol and tools are `athena_mcp.py`.

## What an agent gets

The one agent's toolset as MCP tools (64): `state`, `accept`, one typed tool per
catalog action, `script` (a guarded escape hatch), `check`, `rewind`, `done`,
`measure`, `part`, `render`, `begin`. **The agent is the client's model**, and
the harness holds the same line it holds for the app's own agent: `done` is
refused while a measured acceptance item fails, a `script` that misses its
declared postconditions is rolled back, every run writes a log and a ledger row.

With `--dev` (the swarm configs below pass it) 12 research tools more:

| tool | what it is for |
|---|---|
| `briefs`, `brief {name}` | the five held briefs (vase, iphone16-case, pi5-case, hinged-box, shelf-bracket); `brief` starts one on a new empty design |
| `score {name?}` | the REAL scorer (`benchmark/scorer.py`, a separate FreeCAD process sharing nothing with the app's own checks) on the part as it stands |
| `runs`, `run {id}`, `compare` | the ledger, one run's summary and failed steps, configurations side by side |
| `lessons`, `script_shapes`, `edit_summary` | recurring failures, kernel-script shapes worth a catalog action, accepted/rejected edits |
| `swarm` | every worker's runs, and `all_runs.jsonl` (one row per run, worker named) |
| `tests {filter}`, `job {id}` | the test suite, in the background |

Every tool takes an optional `session`.

## Set up, once

```bash
python3 athena_mcp.py doctor      # Python, packages, the CAD kernel; says the fix for each
python3 athena_mcp.py install     # registers `athena` with Claude Code (user scope); --client claude-desktop | print
```

`doctor` needs no key. If the kernel is missing it says where to unpack FreeCAD
(`AI_CAD_KERNEL` overrides).

## A swarm of separate processes (the safe way)

One server is one process with one kernel. Give each agent its own, in its own
folder, so nothing is shared:

```bash
python3 athena_mcp.py swarm --root ~/athena-swarm --count 6
# writes ~/athena-swarm/w1.mcp.json ... w6.mcp.json
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN      # so nothing bills the API by accident
claude -p --model sonnet --max-turns 60 \
  --mcp-config ~/athena-swarm/w1.mcp.json --strict-mcp-config \
  --allowedTools "mcp__athena-w1" "<the agent's task>"
```

Each worker's folder (`<root>/wN/`) holds its own kernel settings, run logs,
ledger (`run/self_correction_logs/runs.jsonl`), renders and scorer inputs.
`workspace.py` sets the variables the code already reads, and overrides a stray
`AI_CAD_LOG_DIR`. `swarm` (the tool) combines them into `<root>/all_runs.jsonl`.

## Agents sharing one server (subagents of one session)

They share one process, so each passes `session: "<name>"` in every call. A
session is a design and a run of its own; interleaved calls do not touch each
other's part (`tests/test_kernel_swarm.py`). The server is serial, so a long
call blocks the others, and the kernel keeps four designs open at once.

## What the data can and cannot say (read before the paper)

- **The scorer is not blind here.** `score` returns every item with the measured
  number, so an agent that scores and rebuilds is tuning to the sheet. Good for
  finding what is wrong with the app; a pass rate from such runs is not a
  held-out result. For a held-out number, score once at the end from outside
  the agent (`python -m benchmark.scorer SHEET.json PART.step`), and say which
  you did.
- **The ledger names this server's configured model, not the client's.** Record
  the client model yourself for every run (the `claude -p --model` you passed).
- **This is condition B from any client, not the app's lead agent or its
  ten-agent pipeline**, which are prompts and loops of their own and need a
  model call per step. Do not describe results as the app's.
- **It has not had a live model-driven run.** The first attempt (2026-11-25,
  from inside the desktop app) connected and listed all 76 tools but the model
  call failed: `OAuth session expired and could not be refreshed`. Run one
  `claude -p` from a terminal where `claude` is logged in before launching the
  swarm, and look at `runs` after it.
- The held briefs are five consumer objects and one 11-body quad frame
  (`TREE_BRIEFS.md`, scored on its interfaces); a held brief's sheet is in
  `benchmark/sheets/`.
- Several agents on one subscription share its usage limit. Use Sonnet or
  Haiku for the swarm (an Opus sub-session burned the limit once).

## Benchmark mode: Claude Code with Intuition CAD's tools and nothing else

For a scored experiment use `benchmark_launch.launch(brief, model, run_dir)`
(or `python3 benchmark_launch.py vase sonnet ~/athena-bench/run-001`), not a
hand-written `claude -p`. It is condition `B-mcp`.

**What it restricts.** `--tools ""` (no Bash, Read, Write, Edit, WebFetch),
`--allowedTools mcp__athena`, `--strict-mcp-config`, `--permission-mode dontAsk`,
a one-line `--system-prompt`, `--setting-sources project`,
`--disable-slash-commands`, `--no-session-persistence`, an empty working folder,
the API key removed from the child's environment, and the server started
WITHOUT `--dev` (so no `score`, `briefs` or `runs` to show the agent the
sheets). It then reads the stream's `init` event and **refuses the run before a
turn is spent** if any offered tool is not this server's or the server is not
connected, and stops it if a later call is outside the server.

**What stays Claude Code's, and is part of the condition.** `--system-prompt`
replaces the default prompt text, but the tool schemas, the server's own
`instructions` (the in-app agent's prompt), turn handling, context management
and the model's behaviour under Claude Code are not ours to remove. So the
result is "Claude Code + Intuition CAD's tools": not a bare model, and not the
in-app agent (`B`). Whether Claude Code adds anything of its own under
`--setting-sources project` beyond that has not been inspected. The run folder
must sit under no `CLAUDE.md`, `.claude` or `.mcp.json` (the launcher refuses
one that does), and the line given in place of the default prompt differs from
condition A's because there is no export tool.

**What a run leaves, all in `run_dir`** (the join key, also on the ledger row as
`run_dir`):

| file | from | holds |
|---|---|---|
| `claude_run.json` | the launcher | model asked for, `model_seen` (what Claude Code reported at init), turns, tokens, stop reason, cost as reported, tool-call counts, whether refused |
| `transcript.jsonl` | the launcher | the client's whole stream |
| `part.step`, `state.json`, `joints.json`, `run_output.json` | the SERVER, when the run ends | the finished part; the state; the joints; how it ended (written last) |
| `workspace/run/self_correction_logs/runs.jsonl` | the server | the ledger row: condition `B-mcp`, the REQUESTED model, `run_dir` |

The agent has no tool that reads or writes any of it. The server writes it at an
accepted `done` or when the client disconnects (`ended` says which), so a run
that ran out of turns still leaves its part.

**`joints.json`**: the kernel's own records, as stored: `name`, `motion`
(revolute / slider / cylindrical / ball / rigid), `part_one` (the part that
moves), `part_two` (the fixed one), `origin` (mm, the point the joint was
stated at, world coordinates), `axis` (a world axis letter `x`/`y`/`z`, as the
joint action took it, not a vector), `min` / `max` (None unless a limit was
set; degrees for a revolute joint, mm for a slider), `value`, `is_suppressed`;
and `parts`, each with its `bodies`, `origin_mm` and `is_grounded`, plus
`loose_bodies`. `state["joints"]` alone has none of the axis, origin or limits.
