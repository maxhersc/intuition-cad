# Analysis scripts: the project's own Python over any query

The tool `run_code({file, args, design, time_limit_s, seed})`: the agent writes a Python file in the project that calls any simulation or measurement and passes results between them, for what no query does: its own couplings, searches, corrections, models with memory.

The same tool runs one `simulate` query that uses the project's own Python: `run_code({query: "motion", args: {controller: ...}})`, or `coupled` with `code` or a controller. `simulate`, `study` and every other tool marked read-only refuse those and name `run_code` (`llm.read_only_call`), because such a file can change anything on the computer. `check`, `accept` and `build` are not marked read-only and still measure items that have them.

```python
# scripts/thinnest.py
def sag(t):
    got = variant({"t": t}).query("beam", case="cantilever_tip", load_n=args["load_n"],
                                  section={"body": "Bar", "axis": "x", "load_along": "z"},
                                  E_gpa=200, source="brief: steel")
    return got["deflection_mm"]

low, high = 1.0, 6.0
for i in range(16):
    mid = (low + high) / 2
    low, high = (mid, high) if sag(mid) > 1.0 else (low, mid)
    log("bracket", [low, high])
result = high
```

```json
{"design": "parts/bar.py", "file": "scripts/thinnest.py", "args": {"load_n": 10}}
```

## What it may do

**Everything the person's own Python can.** It is not fenced: it can read, write and delete files, use the network and start programs. That is why it is a tool of its own and is not marked read-only as `simulate` is (settled by the owner, 2026-12-24): a client that lets read-only tools through without asking asks before this one. The tool's description says to read a file one did not write before running it.

Controllers (`controllers/*.py`) and `coupled`'s `code` links run the project's own Python in the same way, inside `simulate`, and its description says so.

## In the script's scope

| Name | What |
|---|---|
| `query(name, **args)` | the whole answer of a `measure` or `simulate` query, as data, asked as a call would ask it (project settings and all). `measured` is always there; NOT MEASURED comes back as `measured: false` with why, and the script goes on |
| `variant({P name: value}).query(...)` | the same on a copy of the design rebuilt with those numbers in the study's kernel; the design and its file are untouched. A value the program cannot build is NOT MEASURED; a name `P` does not state raises |
| `log(name, value)` | kept by the server the moment it is said, so a stop or an error does not lose it |
| `design(**motion args)` | the design to build a simulation of your own on: `.parts`, `.bodies`, `.joints`, `.links` (masses, centres, inertias, axes, mesh files), `.spec()` a MuJoCo `MjSpec` of it, `.poses(model, data)` |
| `show(frames, things, checks, follow, title)` | plays what the script worked out on the design page, as its own numbers; `run_code({args: {help: true}})` has the fields |
| `check(name, ok, says, despite)` | a verdict of the script's own: `True`, `False` or `None`. A PASS after a query that was cut short, in doubt or not measured reads NOT MEASURED unless `despite` says why that does not bear on it |
| `file(name)` | the path of a file beside the script or in the project |
| `args`, `seed` | what the call passed |
| `result` | set it; it is the answer's `result` |

The file runs top to bottom in a process of its own (`script_host.py`), with the file's folder as its working directory and on its import path, and `random` (and numpy) seeded with `seed`. It has the server's Python (`AI_CAD_DYN_PYTHON` names another). No dependency is added and no model is called.

## In another language or another Python

`command: ["node", "sim.js"]` in place of `file` starts a program of the project. It reads one line, `{args, seed, project}`, and writes lines: `{"call": "query", "query", "args", "values"}`, answered with `{"answer"}` or `{"raise"}`; `{"log": [name, value]}`; `{"check": {name, ok, says}}`; `{"show": {...}}`; and last `{"done": result}`. `python: ".venv/bin/python"` runs `file` with an interpreter of the project's, with the same names in its scope.

## The answer

`status` `DONE` | `STOPPED` | `ERROR`, `result`, `log`, `calls` (the last 40, each with its values, seconds, summary) and `queries` (all of them, counted), `printed` (the end of what it printed), and `error {error, line, code, traceback}`. `measured` is true only for `DONE`.

What the queries said about their own answers is carried up whatever the script did with the numbers, each tagged with its call: `estimates`, `warnings`, `doubts` (cut short, coarse step, not settled, not converged) and `not_measured`. **Nothing checks the script's own arithmetic**, and the answer says so.

## As a requirement

`kind = "run"`, `file = "scripts/thinnest.py"` in `project.toml` or `accept`: judged on the script's `check`s and on `limits = [{of = "result", max = 3}]`, and measured again when the script or any file it read has changed ([world.md](world.md), **As a requirement**).

## Time, and stopping

`time_limit_s` is 300 by default, with no most. The call reports progress and can be cancelled, as `study` does. The script leads a process group of its own, so at the limit, at a cancel or when the server ends, it is stopped with everything it started (a program that leaves the group on purpose is not). What was logged and the calls that finished are kept, `result` is not. A query still running in the kernel then is given up, and the kernel may finish it on its own.

`study` stays the short way for numbers in a table.

## Measured (`tests/test_kernel_analysis_script.py`)

| Check | Result |
|---|---|
| The script's own Euler of `dx/dt = -x/2`, 200 steps, against `coupled` | the same to the 6 figures `coupled` keeps |
| Bisection on `P["t"]` for 1 mm of cantilever deflection, 16 copies | 2.71448 mm against 20^(1/3) = 2.71442 (the bracket's width) |
| A variant of an assembly | built and measured, the assembly untouched |

**Not verified:** no live agent has been watched writing one.
