# Design review: a second look by someone who did not build it

> **2026-12-09:** The app's one agent and its reviewer worker (`reviewer.py`), described below as one of the two ways in, went with the model loop on 2026-12-08 (`MCP_ONLY.md`); the MCP tool `review` and `review_packet.py` are what is left.

2026-12-04. Branch `claude/design-review-bcd8da`.

## What the evidence says

- `/Users/Shared/athena-bench/quality/DIAGNOSIS.md`: in 98 scored runs, **no
  design had a look by anyone but its builder**. 23 scorer failures were the
  builder's own choices the harness accepted (a servo declared glued, a servo
  sealed in solid plastic, a "plain servo block" given a shaft). 35 were
  measurable faults the builder never asked about, and every picture it got was
  one view of the outside.
- `benchmark/research/REPORT.md`, exp3, arm `program-review`: the **builder** stated an
  intent, looked, critiqued itself, and `done` waited for the critique. 1.65x
  the tokens and 1.3x the dollars for no gain in checklist items or looks (0.94
  against 0.97; 1.8 against 1.9). The agents filled in both lists and built much
  the same part.

So this is not that arm again. What differs: the reviewer is **not the
builder** and has none of its context; it **sees inside** (sections and poses,
which `render` could not draw then); it starts from **measured numbers**; and
**nothing waits on it**. Nothing here says it will help. exp3 is a reason to
doubt it, and to measure it before it is on by default anywhere that costs.

## One packet, two doors

`review_packet.py` builds the **review packet**: model-free text and pictures
of one design as it stands. Both doors use it.

**Over MCP** the server has no model and no API key, so the tool `review` only
prepares the packet. It writes `build/review/<design>/packet.md` and the PNGs,
and answers with them. Who reads it is the client's business: Claude Code can
start a subagent of its own, which has a fresh context and calls `review`
itself (or reads the folder), and which returns its findings as its own reply.
The harness never sees them. `review` reads only.

**In the app's one agent** the tool `review` (no arguments) runs a reviewer:
a `delegate`-style worker (`delegate._Worker`, the same loop and metering;
16 model calls, 420 s, 3 reviews a run) on a `kernel_pool` **fork** of the part,
with read-only tools (`state`, `check`, `measure`, `simulate`, `part`,
`render`, `report`). Its `state` leaves out the parameters and the operation
log, which are the builder's. It has no build
tool, no `done`, no `ask_user`, and a copy to look at, so it cannot change the
design. It takes no argument on purpose: a "please check the lid" from the
builder is the builder's reasoning.

- **Model:** the lead's own (`AI_CAD_REVIEW_MODEL` names another). A worker is
  normally Haiku; nothing says a cheaper model can review, and judging is the
  whole job.
- **Off unless `AI_CAD_REVIEWER=1`.** It spends the person's tokens and
  nothing measured says it pays. Over MCP the tool is listed in the product
  (it costs nothing until called; `AI_CAD_REVIEWER=0` hides it) and never in a
  research arm. Turning it on in the app is the owner's decision.
- **Not run automatically at `done`.** That would be a cost nobody asked for
  and the first step to a gate.

## What the reviewer sees

| | |
|---|---|
| the request | the person's words. In the app: the design's brief, the later requests, the attached picture. Over MCP: the `brief` argument; without it the packet says no request was given |
| the person's rules | `ATHENA.md` |
| what it must meet | the acceptance list and, over MCP, the design's `project.toml` requirements, **measured again** for the packet |
| the design | bodies (kind, part, size, place, volume, material), parts, joint records (axis, origin, limits), links, mounts |
| `check` | findings, every pair of bodies sharing volume, the thinnest walls |
| `held` | measured with **nothing stated**; the `bonded` and `snap` pairs the list states are shown separately as statements |
| mass | mass and bill of materials by kind, with what is missing |
| a machine | each joint swept over its limits, balance and statics as built |
| pictures | six sides (one with names); sections through the whole design on x, y, z; a section through each bought body (what is round it); a section through each made part alone, in the plane of its thinnest sampled wall; each joint at its limits |

**Not shown:** the program, its parameters, any `why`, the conversation's
replies, a `done` summary, a give-up reason, an earlier review.

**Where the freshness leaks, said plainly.** Body, part and joint names are
the builder's. The acceptance list is the builder's reading of the request.
Over MCP the `brief` is whatever the caller types, and a subagent with file
tools can open `parts/*.py`: the server cannot stop either.

Pictures are capped (6 sides, 3 whole sections, 3 bought, 6 parts, 6 poses);
the packet names what it did not draw, and the reviewer can draw more with
`render`. A measurement that could not be made reads **NOT MEASURED** with the
reason, never silence.

## What it returns

Findings, each `{where, finding, measured, basis}`: a place (bodies, faces,
coordinates, a joint), what is wrong, the number or what a named picture shows,
and what that rests on. **No score, no verdict on the whole, no gate.** The
harness keeps every finding, marks one that has no place or no measurement, and
lists the measurements the reviewer actually took. It does not verify a
finding: each is the reviewer's claim.

The builder gets them as the `review` tool's result and acts on them or not.
`done` does not read them. Over MCP the same shape is asked for in the packet's
own opening lines, and nothing enforces it.

No prompt or tool text says how any object should be designed. The reviewer's
instruction is its role and the shape of an answer.

## One live try (n = 1, proves nothing)

2026-12-04, Sonnet 5.5 through `claude -p`, on an arm built earlier that passed
its sheet 12/12 and the held sheet 2/2. A session that had not built it started
a subagent that called `review`; 8 minutes, the subagent 93k tokens; the answer
with 20 pictures arrived in one result. It returned four findings that no sheet
item measures (no positive drive at any joint; screws into servo cases where an
SG90 has no holes, said to be its own knowledge; no turret bearing; no way out
for a servo lead). The builder accepted all four. **After: the sheet still
12/12, the held sheet 0/2:** the fix glued the servos, pressed the horns in and
STATED that (`bonded`) to clear the harness's own `held` item, which the scorer
does not credit. A finding can be right and the revision after it can be no
better. No control, no second pair, and the app's reviewer was not run.
Numbers and transcripts: `/Users/Shared/athena-bench/review/RESULT.md`.

A packet made in a server that did not hear the builder's `accept` calls has no
acceptance list (that run's had none); `project.toml` requirements are what
every server shares.

## Not built

- A second round (the reviewer reading the revision against its findings).
- Findings kept in the design file, shown in the Mac app, or marked acted on.
- A ledger condition of its own: a run with the reviewer on is recorded as `B`.
  Its tokens are in the usage table as `worker:review`.
- A review of the printed result or of anything the print check or the sourced
  engineering data (parallel work) would add; the packet is where they go.
