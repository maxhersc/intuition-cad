# Analysis scripts: the project's own Python over any query (2026-12-24)

`simulate("script", {file, args, time_limit_s, seed})`: the agent writes a Python file in the project that calls any simulation or measurement and passes results between them, for what no query does: its own couplings, searches, corrections, models with memory.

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
{"query": "script", "design": "parts/bar.py", "args": {"file": "scripts/thinnest.py", "args": {"load_n": 10}}}
```

## In the script's scope

| Name | What |
|---|---|
| `query(name, **args)` | the whole answer of a `measure` or `simulate` query, as data, asked as a call would ask it (project settings and all). `measured` is always there; NOT MEASURED comes back as `measured: false` with why, and the script goes on |
| `variant({P name: value}).query(...)` | the same on a copy of the design rebuilt with those numbers in the study's kernel; the design and its file are untouched. A value the program cannot build is NOT MEASURED; a name `P` does not state raises |
| `log(name, value)` | kept by the server the moment it is said, so a stop or an error does not lose it |
| `args` | what the call passed |
| `result` | set it; it is the answer's `result` |

The file runs top to bottom in a process of its own (`script_host.py`), with the file's folder as its working directory and on its import path, and `random` (and numpy) seeded with `seed`. It has the server's Python (`AI_CAD_DYN_PYTHON` names another). No dependency is added and no model is called.

**Trust.** The same as `controllers/*.py`: it is the project's own code, not fenced as a kernel script is, and its process is not a security boundary. `simulate` is marked read-only because the design is not written; a script can do whatever the person's Python can.

## The answer

`status` `DONE` | `STOPPED` | `ERROR`, `result`, `log`, `calls` (the last 40, each with its values, seconds, summary) and `queries` (all of them, counted), `printed` (the end of what it printed), and `error {error, line, code, traceback}`.

What the queries said about their own answers is carried up whatever the script did with the numbers, each tagged with its call: `estimates`, `warnings`, `doubts` (cut short, coarse step, not settled, not converged) and `not_measured`. **Nothing checks the script's own arithmetic**, and the answer says so.

## Time

`time_limit_s` is 300 by default, with no most. The call reports progress and can be cancelled, as `study` does. At the limit the script is killed: what was logged and the calls that finished are kept, `result` is not. A query still running in the kernel then is given up, and the kernel may finish it on its own.

## Why a `simulate` query

It is read-only like the others, takes `design`, answers in the same shape and adds no tool. `study` stays the short way for one or two numbers in a table.

## Measured (`tests/test_kernel_analysis_script.py`)

| Check | Result |
|---|---|
| The script's own Euler of `dx/dt = -x/2`, 200 steps, against `coupled` | the same to the 6 figures `coupled` keeps |
| Bisection on `P["t"]` for 1 mm of cantilever deflection, 16 copies | 2.71448 mm against 20^(1/3) = 2.71442 (the bracket's width) |

**Not verified:** no live agent has been watched writing one; a variant of an assembly is as `study` builds it and was not tested from a script.
