# Full answers, numpy in programs, and caught failures allowed

Design note, 2026-12-08. The owner asked what else in the project "is still
designed to work with a small LLM that holds back frontier models", then
approved this note for items 1 to 3 of the answer. It follows
`SOURCES_INFORM.md` (the source gates, built in another session) and the same
decision: the product runs on frontier models over a local MCP server.

## 1. Answers are cut before the agent reads them

Over MCP a reply may hold `project_files.BIG_ANSWER_CHARS` (20,000) characters,
and a longer one is written under `build/` with its path named
(`athena_mcp._fit`, `big_answer`). But several handlers cut their text FIRST,
at limits set for the app's small models (`athena_mcp.py`'s own comment: "the
one agent's own limit (1,800 characters) is for a small model"):

| Where | Cut | What is lost |
|---|---|---|
| `one_agent.simulate_text` (`SIMULATE_CHARS` 1,700; `PRINT_CHARS` 3,600) | every `simulate` answer, and `ranges.report` | the numbers: "...(numbers cut)" on stress, motion, sweep, statics answers |
| `one_agent` program / script failure, `_clip(error)` (`RESULT_CHARS` 1,800) | a failed program's error | the traceback's context |
| `one_agent` program / script output, `_clip(stdout, 600)` | what a program prints | the agent's own debugging output |
| `acceptance.py` (`says[:240]`, `problem[:400]`, `measured[:219]` in the report, blocking lines `[:140]`, first 3 blocking) | `check` and `done` text | why an item failed |
| `study.py` cell, error and value widths (`_clip(..., 220 / 400)`), `TABLE_CHARS` 6,000 | `study` tables | cells of a wide study |
| `agent_tools.RESULT_CHARS` (`simulate` 4,000, `catalog` 6,000, `fetch` page + 400) | over MCP only as a floor (`max` with 20,000) | nothing over MCP; check it stays so |

**Change.** A handler returns its whole text; the ONE place that sizes a reply
is the caller: `athena_mcp._fit` over MCP (20,000, then a file), and the app's
loop with its own limits while the app exists (the MCP-only session is removing
it; do not rely on that, keep the app path working with its limits by clipping
in `one_agent`'s loop at line ~1786, not in the handlers). Concretely:

- `simulate_text(answer, limit=None)`: no limit means the whole answer
  (summary, warnings, assumptions first, then every number as JSON); the app
  passes `SIMULATE_CHARS` / `PRINT_CHARS`. `ranges.report` likewise.
- program / script failure and output: whole error and whole stdout in the
  handler's text; the app loop clips.
- `acceptance` report text: no per-item cut over MCP (`says`, `measured`,
  `problem`, every blocking item). Keep the stored item fields as they are if a
  test pins them, but render them whole.
- `study`: whole cells over MCP; the table goes to `build/` if it passes 20,000
  through `_fit` as any answer does.

## 2. Programs may import the pure-computation modules

`kernel/athena_kernel/sandbox.py` allows `math`, `cmath`, `itertools`,
`functools`, `collections`, `json`, `FreeCAD`, `Part`. It was built after a
Gemini run (20261122_222013) searched the disk for an STL instead of building,
and it says of itself "THIS IS NOT A SECURITY BOUNDARY". The kernel's own Python
has numpy 1.26.4 and scipy 1.16.3 on the Mac bundle (checked 2026-12-08) and
conda-forge's on Linux (`tools/cloud_setup.sh`).

**Change.** Add to `ALLOWED_IMPORTS`: `numpy`, `scipy`, `re`, `dataclasses`,
`enum`, `typing`, `statistics`, `fractions`, `decimal`, `heapq`, `bisect`,
`operator`, `copy`, `string`, `random`. Keep the rule that a design file is a
self-contained, repeatable program: no files, no processes, no network. So the
wrapped modules refuse their file and process doors as `Part.read` already is:
at least numpy's `load`, `save`, `savez`, `savez_compressed`, `loadtxt`,
`savetxt`, `genfromtxt`, `fromfile`, `tofile`, `memmap`, `DataSource`, `lib.npyio`,
`ctypeslib`; scipy's `io` and `datasets` and any `misc` / `ndimage` reader;
`random` is allowed, and an unseeded use is said in the build answer (the
design would differ each build), not refused. Update `ALLOWED_SAY` and the
program tool's text (`one_agent.PROGRAM_HELP`, `MCP_DESCRIPTIONS`) to name the
modules. The fence stays a fence; `docs/notes/action-catalog.md` **Scripts are
fenced, not jailed** gets a line.

## 3. A caught failure is allowed and reported

`llm._swallowed_failures` refuses any `try` whose body calls an `ops.` function
or a kernel mutator and whose `except` does not re-raise. It was added after an
early run recorded two failed fillets as a success. It also refuses a fair
fallback (`try: fillet 2 mm except: fillet 1 mm`).

**Change.** No refusal. The program runs. The kernel records every operation
that raised inside the program even when it was caught (the same place
`sandbox.REFUSED` is recorded, or a counter in `model` / `ops`), and the build
answer lists them: "Caught inside the program and not done: `ops.fillet` at
line 14 (radius too large for the edge)". The rest of `check_script` stays
(syntax errors, undefined names, Fusion's API, an `ops.` function that does not
exist): those are certainly wrong.

## 4. Order of commits

Each with tests (rewrite a check that pinned the old cut or refusal so it pins
the new whole answer or report, keeping the assertion count; break the code once
to see the new check fail), `python3 tests/run_tests.py <filter>` passing,
`python3 -m ruff check . --select F,E9` clean, no `min_checks` floor lowered.

1. Whole answers from the handlers; the app loop clips (`one_agent`,
   `acceptance`, `study`, `ranges`; `test_one_agent`, `test_simulate_queries`,
   `test_athena_mcp`, `test_acceptance*`, `test_study`, `test_ranges`, the
   kernel MCP tests). Measure: one real `simulate stress` and one `sweep` answer
   over the real MCP server, before and after, character counts in the commit.
2. The sandbox's modules and their file doors (`test_kernel_script_sandbox`:
   each new module imports and computes; each file door is refused).
3. Caught failures reported, not refused (`test_one_agent`,
   `test_kernel_program`, the preflight's tests).
4. `CLAUDE.md` and the notes; the full suite once.

## 5. Not verified (to be filled in by the build)

- That agents use the whole answers or numpy to better effect: no live run.
- Whether a 20,000-character `simulate` answer costs more context than it is
  worth on a long run.
- Every file door of numpy and scipy: the list is the known ones; the fence is
  not a security boundary.
