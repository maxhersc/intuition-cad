# Which CAD kernel failures cost parts

Stage 1 of the kernel robustness work, measured 2026-12-15 on main at `761c7f1`.
Nothing in the kernel was changed to write this.

## What was read

- All 379 `transcript.jsonl` files under `/Users/Shared/athena-bench` (366 runs
  on Intuition CAD's server, 13 on the third-party `build123d-mcp`), Sonnet 5.5,
  2026-11-26 to 2026-12-15, with each run's `result.json` where there is one.
  They hold 1,103 calls that build geometry (557 `program`, 151 `program_edit`,
  56 `build`, 339 `script`). Excluded, pilot and research-arm runs are included
  and marked, because a kernel failure is a kernel failure in any of them.
- `self_correction_logs/` in the main checkout: the older ten-agent runs, of
  which 10 (2026-10-01 to 2026-10-23, typed actions on this kernel) hold OCC
  errors.
- `sandbox.CAUGHT` notes ("Caught inside the program and not done"): **none
  appear in any transcript.** The failures an agent caught itself show up as its
  own prints, and are counted where they printed. One that was caught and not
  printed is invisible here.

Counting: one row per failing tool call, matched on the error text in the tool
result. A call that failed for two reasons is counted once. API misuse
(`TypeError`, a name that exists, a joint axis given as -y, a path that does not
exist) is not a kernel failure and is not in the table.

## Benchmark runs, by operation and error

"Passed" is the run's own scored sheet at the end. Run paths are under
`/Users/Shared/athena-bench`.

| Operation and error | Calls | Runs | Runs that passed their sheet | What it cost | Example | Whose fault |
|---|---:|---:|---|---|---|---|
| `finish.round_edges`, `StdFail_NotDone` | 4 | 4 | 2 of 4 | All 4 changed the design to get past it: 2 moved the fillet before the cuts at the same radius, 1 moved it and changed 2 to 3 mm, 1 halved 3 to 1.5 mm | `exp3/gearbox/program-review/r3` call 3 | Mixed, see below |
| `finish.round_edges`, "no edge is 'outside'" | 5 | 5 | 4 of 5 | All 5 changed the selection: 4 to `top` (bottom rim left sharp), 1 to `all` at a smaller radius | `exp3/arm-payload/program/r1` call 2 | **Ours.** A disc has no edge that touches its box on two axes. Not OCCT, not impossible |
| Raw `Shape.makeFillet`, `StdFail_NotDone` (6 research-arm calls, 1 excluded run; 2 of the 7 caught and printed by the agent) | 7 | 5 | 0 of 4 scored (each failed on `reach`, not on a fillet) | Edges dropped from the selection, or bodies left unfilleted (`Upper` and `Fore` failed at 1.0, 0.8 and 0.5 mm) | `exp2/robot-arm-4/freecad-gate/r3` call 5 | Mixed; the agent gets one bare OCC line and nothing to act on |
| `ops.fillet_edges`, `StdFail_NotDone` | 1 | 1 | not scored (excluded run) | A resend. The error already named 1.2 mm as a radius that takes all 26 edges | `exp1_excluded/robot-arm/kernel-python/r1` call 8 | Model (radius too large); already informative |
| `ops.shell_body`, `makeThickness` not done | 2 | 1 | not scored (pilot) | Nothing: the second attempt in `shell_body` succeeded | `_pilot0_truncated_prompt/hinged-box/typed/r1` calls 8, 9 | OCCT, already worked around |
| `ValueError: Null input shape` (one call caught it for 6 bodies) | 4 | 4 | 2 of 3 scored | Retries; in one run a call spent finding out what the message meant | `exp2/quad-frame-open/freecad-python/r3` call 4 | **Message.** FreeCAD says this when `makeFillet` is given an empty edge list (checked on 1.1.4). Verified as the cause for the arm bodies in the example, whose selector ends in `and False`; not traced in every call |
| "body is 2 solids; a body is one solid" (all `b123d-python` arm, 1 excluded) | 5 | 5 | 0 of 4 scored (failed on `closes`, `pin-fit`, `hinge-axis`) | The lid was rebuilt | `exp3/jewellery-box/b123d-python/r2` call 2 | Model, as far as read: pieces that do not meet. Not checked for near-touching pieces a fuzzy fuse would join |
| `ops.combine`, "the join did not fuse anything" | 1 | 1 | 1 of 1 | One call | `ab-2026-12-04b/before/gearbox/program-held/r5` call 8 | Model; the refusal is right |
| geom arm `&`, "came out with no solid" | 1 | 1 | 0 of 1 (other items) | One call | `exp1/hinged-box/geom-feedback/r1` call 5 | Model |
| Kernel timeout, 90 s, during a build | 6 | 3 | 3 of 3 | 6 calls of 90 s or more (4 in one run); agents cut gear resolution (8 to 5 points a flank), dropped `removeSplitter`, batched cuts into a compound | `exp3/gearbox/program-review/r3` call 4 | Performance, gear-sized booleans. The message does not say which line was running |
| Kernel timeout, 60 s, in `check`'s `held` | 2 | 1 | 0 of 1 (the sheet failed on 7 items) | `held` read NOT MEASURED twice | `exp4/gearbox/program-held/r4` calls 7, 10 | Performance |
| `KernelCrash` | 2 | 1 | 1 of 1 | Two calls; both were `Compound.exportStep` from a script, before the script fence, which refuses `exportStep` now (not re-run) | `exp1/quad-frame/kernel-python/r1` calls 15, 17 | No longer reachable |
| An invalid solid accepted by `add_body`, found later by `check` | 2 | 1 | 0 of 1 (`shafts-out`) | Two checks of failing items before the agent fixed its own involute profile | `exp6/gearbox/program-held/r1` calls 3, 5 | Model made it; **ours** not to say so at the build |

## Older ten-agent runs (typed actions, October 2026)

In `self_correction_logs/`, failing builder responses with an OCC error, from 10
runs: **13 `fillet_edges` failures** (11 `StdFail_NotDone`, 2 "invalid solid"; a
vase, a phone case, a mug, a box, a lid, a base) and **3 `shell_body` failures
in one vase run (`20261012_204700`) where all three methods failed** (both
`makeThickness` forms and the offset cut). These predate the program authoring
and were not scored against a sheet.

So in both eras the single largest kernel failure is the same one: a fillet.

## The four `round_edges` failures, reproduced

All four programs were rebuilt up to the failing line in FreeCAD 1.1.4 (1.7 s
for the four) and the failing call taken apart. "Corner" excludes seams and
tangent edges.

| Run and call | Asked | Selected | Each corner edge alone at that radius | Whole selection at smaller radii | What it is |
|---|---|---|---|---|---|
| `exp4/gearbox/program-held/r4` 2 | 2 mm | 14 (6 seams, 8 corners) | all 8 succeed; all 8 together fail | 1.5, 1.0, 0.5 succeed | Fails only in combination. The best candidate for a same-result retry |
| `exp3/gearbox/program-review/r3` 3 | 2 mm | 29 (9 seams, 20 corners) | 16 succeed, 4 fail; the 16 succeed together | 0.5 succeeds; 1.0, 1.5 fail | Four nameable edges block the call. The error could name them |
| `exp7/gearbox/program-held/r4` 6 | 1.5 mm | 33 (7 seams, 2 tangent, 24 corners) | 16 succeed, 8 fail; the 16 succeed together | 0.375 succeeds; 0.75, 1.125 fail | **The solid was already invalid before the fillet** (`isValid()` False), and the error blamed the radius |
| `exp4/arm-payload/program-held/r1` 5 | 3 mm | 4 corners | all 4 succeed; together they fail | 1.5, 0.75 succeed; 2.25 fails | Fails in combination; may be two rounds that do not fit across one narrow end, which would be a real limit |

Three things this rules out or establishes:

- **Dropping seam and tangent edges from the selection fixes none of the four**
  (tried: corners only, at the asked radius, fails in all four). On 1.1.4
  `makeFillet` tolerates a bore's seam in the list.
- **`removeSplitter()` before the fillet fixes none of the four.**
- **The hint `round_edges` prints today** ("a radius has to be under half the
  thinnest wall it rounds") is asserted, not measured. In the third case it is
  the wrong cause, and in the first every edge takes the radius on its own.

## Weakness or impossible request

- **OCCT weakness, likely:** several fillets that each succeed alone and fail in
  one call (case 1 above), and `makeThickness` failing where another method
  shells the same solid. Not yet shown to be a bug rather than a limit: no
  valid solid with the asked rounds has been produced for case 1.
- **Impossible or nearly so:** the oversize radii (the `ops.fillet_edges` case,
  probably case 4), disjoint pieces refused as one body, the empty intersection.
- **Ours:** "no edge is 'outside'" on round parts, `Null input shape` passed
  through for an empty selection, an invalid solid going into `add_body` or
  `round_edges` without being named, and every fillet error that states a cause
  nobody measured.
- **Performance, not correctness:** the eight timeouts.

## What stage 2 should fix, in order

1. **Diagnose a failed `round_edges` / `chamfer_edges` on a private copy**, as
   `ops.fillet_edges` partly does already: whether the input solid was valid,
   which edges fail alone (with where they are), whether the rest succeed
   together, and the largest size that takes the whole selection. Apply none of
   it. Replace the unmeasured wall-thickness sentence. Reaches 4 calls here and
   the same code serves the 13 older `fillet_edges` failures.
2. **Try a same-result retry for a combination failure:** the same edges at the
   same radius in another order or in groups, accepted only if the result is one
   valid solid with every asked round present. Measure it on cases 1 and 4
   first; keep it only if it succeeds on a real case.
3. **Make "no edge is 'outside'" say what would work:** the shape's edge count,
   how many each `which` picks, and which of them take the size. Do not widen
   `outside` silently. 5 calls, 5 runs, the most frequent single message.
4. **Say what `Null input shape` means** when it escapes a fillet or chamfer
   line: the edge list was empty. 4 calls, 4 runs, a few lines.
5. **Name an invalid solid at the point it enters** (`add_body`, and the input
   of `round_edges` / `chamfer_edges`), as a note, not a refusal.

Not worth stage-2 time on this evidence: fuzzy booleans (no failure here was
shown to need one), more shell methods (3 failures, one old run), the crash
(already fenced off). Timeouts are real but are a performance task of their own.

## Stage 3

Not yet warranted. No OCCT bug has been isolated to a minimal reproducer. Case 1
is the candidate if stage 2 produces the asked result by another route, which
would show that the single call is wrong to fail.

## Not verified

- The full set of benchmark programs was not replayed on the current kernel;
  only the four `round_edges` failures were. Counts are of what agents were told
  at the time, on the kernel of that day.
- Failures an agent caught and did not print.
- Silent wrong results (a boolean or fillet that returned a valid but wrong
  solid). This survey only sees operations that raised or were refused.
- One model (Sonnet 5.5) and a handful of briefs, weighted to gearboxes, arms
  and boxes. No lofts, sweeps, drafts or imported geometry failed here, which
  says little about them.
- "What it cost" is read from the agent's next calls. No run was repeated
  without the failure, so no sheet failure is attributed to a kernel failure.
