# Running Intuition CAD from an agent swarm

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
