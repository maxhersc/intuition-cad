# Overnight work, 2026-12-02 to 12-03

Everything is on the local branch `claude/overnight-final-2026-12-03`. Your
branch (`claude/output-quality-research-b92973`) is unchanged. Nothing was
pushed, no pull request was opened, no worktree of yours was deleted.

## What is on the branch

- Made and bought parts (`PART_KINDS.md`, steps 1 to 5) and the scorer's table rule.
- The recipe sentences ("give it a screwed lid") rewritten as plain facts (`51ed3f0`).
- Twelve bugs a review found in the made/bought code, plus one more found while
  fixing. The worst: a `mount` written before the parts were defined was silently
  dropped, so a floating motor could pass; the parts list could show a complete
  total with mass missing or wrong.
- The scorer counted a motor mount as a moving joint (arm brief fell from about
  0.96 of its items to 0.38). Fixed.
- The benchmark runner scored every run as "nothing built" since designs became
  files. Fixed.
- Two Mac app test fixes. One test had been starting a live app model on your
  real saved designs; the files were unchanged after the agent's test runs.

**Tests:** the full Python suite passes on the branch, 184 of 184 modules
(12,990 assertions, kernel installed). The Mac app builds and 638 of 638 Swift
tests passed (run before the merge; the Python-side commits touch no Swift).

## Your concern: do narrow rules matter?

Same code, only the wording differs. Sonnet 5.5, independent scorer.

| Payload arm, 10 runs each | Old (recipes) | New (plain facts) |
|---|---|---|
| Brief items passed | 0.94 | 0.97 |
| Full brief passed | 3 of 10 | 6 of 10 |
| Holds together (scorer, no credit for glue) | 7 of 10 | 4 of 10 |
| Runs that declared a glued joint | 0 | 6 |
| Minutes a run | 6.4 | 4.0 |
| Tokens a run (millions) | 0.54 | 0.40 |

Gearbox, 4 runs each: both wordings passed everything.

How to read it:

- Neither the full-brief gap nor the holding gap is statistically solid at ten
  runs (Fisher p about 0.4 for each). The full-brief failures are thin walls.
- The glue count is the clear difference (0 against 6). It is not only "recipes
  removed": the new text also tells the agent, for the first time over MCP, that
  glue can be declared. Of the new wording's six holding failures, five declared
  glue and one never ran `check`.
- Whether a glued stand-in motor is an acceptable design is your call. The
  kernel accepts it and says it was stated, not measured; the scorer does not.
- My suggestion: keep the plain wording. If glued motors are not acceptable,
  say so in the brief; do not put a recipe back.

## The four-joint arm again (`PART_KINDS.md` step 6)

One run, same prompt as before, on the new code, without shell access or
skipped permission checks (the earlier run had both).

- Scorer: 11 of 11 items (earlier 10 of 11), holds together and comes apart 2 of 2.
- Four servos are separate bought parts, each mounted. About $3.02 API-equivalent
  (earlier $2.94), under 7 minutes.
- Its own stated weaknesses: round stand-in shafts cannot pass torque; the
  shoulder may be too weak for a payload (its stall figure is from memory); every
  current in the power budget is a guess; it read "at least 90 degrees" as upward
  only.
- Run folder: `/Users/Shared/athena-bench/step6/`. Wording runs:
  `/Users/Shared/athena-bench/wording/`.

## Not verified

- Only Sonnet 5.5; one arm re-run; no agent team across separate server processes.
- Nothing was looked at in the Mac app.
- `stress` has still not been used in a live run.
- The bug fixes were checked by tests, not by a second review.
- Left as found: when a mount names no screws and only a hanging part blocks the
  group, `held` still reads it as held with a sentence about the body alone.

## Waiting on you

1. Merge `claude/overnight-final-2026-12-03` into your branch? Then push or open a pull request?
2. Is a declared glue joint acceptable for a motor?
3. Leftover agent worktrees: safe to clean up?
4. A CAD design guide in the spirit of Apple's: should I draft the note?
5. Still yours from before: the `gmsh` / `ccx` GPL release decision, and rating
   parts so the looks judge can be calibrated.
