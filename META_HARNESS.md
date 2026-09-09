# What Meta-Harness is actually offering, and which of it Athena can safely take

Meta-Harness ([Lee et al., 2026](https://arxiv.org/abs/2603.28052)) searches
over **harness code** — the code around a fixed base model that decides what to
store, retrieve and present while the model works — using an agentic proposer
that reads the source, scores and traces of every prior candidate off a
filesystem. On online text classification it beats a state-of-the-art context
management system by 7.7 points using 4x fewer evaluations; on Terminal-Bench 2
its evolved scaffold scores **76.4%** (89 tasks x 5 trials, Claude Opus 4.6)
and outperforms all reported Claude Haiku 4.5 harnesses.

That thesis is the same one this repo has been living for months: CLAUDE.md
spends whole sections on context economy, push-vs-pull knowledge, and prompt
growth, and it says outright that *"fixing a rubric is worth far less than
making the loop close"*. The interesting question is therefore not whether the
idea applies. It is **which half of the machine is the transferable half**, and
the answer is not the half the paper is named after.

**Method.** A read of the released code at
[`stanford-iris-lab/meta-harness`](https://github.com/stanford-iris-lab/meta-harness)
(`44b9942`) and the winning artifact at
[`meta-harness-tbench2-artifact`](https://github.com/stanford-iris-lab/meta-harness-tbench2-artifact)
(`57fefdb`), plus this checkout at `031d90a`. The paper PDF and the project page
are blocked by this environment's network policy, so every claim below is cited
to code, to a README in those repos, or to a line in this one — not to the
paper's prose.

---

## Part 1 — The four things that make it work

### 1. The archive is the mechanism, not the proposer

Every iteration of the outer loop begins by reading three files: what has been
tried (`evolution_summary.jsonl`, one JSON row per candidate carrying its
score, its falsifiable hypothesis, its axis, its delta against the frontier and
its timings), the current best (`frontier_val.json`), and the traces of the
runs behind them. The proposer is an ordinary coding agent. What makes it
produce a 76.4% scaffold rather than a pile of plausible edits is that **it
starts each round holding the measured consequences of every previous round**.

Take the archive away and the proposer is a model guessing. Take the proposer
away and the archive is still a scoreboard that tells a *person* which
direction pays.

### 2. Every proposal is gated by a measurement, never by a second model

This is the distinction that matters most for this repo, because CLAUDE.md
already records three separate times that a model-gated-by-a-model arrangement
failed here — the design gate approving 12 of 12 plans on the model that wrote
them, a researcher citing a URL for a remembered number, 9 of 12 `design_intent`
blocks transcribed from the example.

Meta-Harness does **not** have that failure. Its proposer writes a candidate;
the harness then import-checks it, benchmarks it on a real dataset, and writes
the number down. `lessons.py`'s objection to prime-agent's `/refine` — *"a model
asked 'what did we learn?' will answer whether or not anything was learned"* —
does not apply to a loop whose verdict is arithmetic. The epistemics here are
this project's own.

### 3. Validation-only during search; the held-out set is touched once, explicitly

`meta_harness.py` runs the whole evolution against validation results.
Test evaluation happens only under `--test`, writes a `finalized.json`, and
**finalization permanently blocks further evolution under that run name**.
`tests/test_evolution_contracts.py` asserts it mechanically:
`test_default_evolution_never_runs_test` drives the real loop with the
benchmark faked and checks that `--test` never appears in a single call.

That is a test about *discipline*, not about correctness, and it is the sort
this repo does not currently have anywhere.

### 4. The winning candidate is an unglamorous, degrade-safe context change

Worth reading in full, because it is the empirical payoff of the whole paper:
`_gather_env_snapshot` in the artifact runs one compound shell command before
the agent loop starts (pwd, `ls -la /app`, six language version probes, three
package managers, `free -h`), parses it into a compact block and appends it to
the **initial** prompt, "to eliminate early exploration turns... This saves 2-5
early exploration turns that the agent normally spends on `ls`, `which
python3`, etc." Every failure path returns `""`, and the caller wraps the whole
thing in a bare `except: pass` — *"Silent failure — don't break the agent."*

An automated search over arbitrary Python converged on: put what the agent
would otherwise spend turns discovering into the prompt up front, and make it
an enhancement that can never break a run. That is the identical bargain
CLAUDE.md strikes for `_state_block`, `explain_fusion_error`'s push half,
`lessons.py`, Pillow and `prompt_toolkit`.

---

## Part 2 — The screening test, applied honestly

`ONBOARDING.md` in the reference repo lists the properties that make a domain a
good fit, and says outright: *"Meta-Harness is usually a poor fit when most of
the gain would need to come from changing the base model or when solving a task
that has no stable evaluation loop."* Athena against that list:

| Property it wants | Athena |
|---|---|
| Long-horizon, multi-step, so harness choices matter | **Yes.** Ten agents, 40-step builds. |
| Repeated tasks or episodes | **Yes.** 58 logged runs. |
| Base model fixed; the opportunity is retrieval / memory / context construction | **Yes**, and this is exactly what the last six months of work here have been. |
| Recurring error patterns a harness could address systematically | **Yes.** 74 of 217 logged Fusion failures are one error. |
| Offline traces or prior runs exist | **Yes.** `self_correction_logs/`. |
| **A measurable evaluation loop with a real success metric** | **No.** |
| **A search set big enough to expose failure modes and small enough to iterate on** | **No.** |
| A meaningful held-out test set | **No.** |

The last three are disqualifying, and not marginally.

**There is no success metric because nothing finishes.** 17 of the 17 pipeline
runs that reached `geometryAgent` died inside it; `analysisAgent` has been
reached once. A candidate harness cannot be scored on parts that do not exist.

**One evaluation costs a human hour, not a machine minute.** The logged runs
measure 36, 61 and 89 minutes, and every one of them was abandoned by a person
watching. Meta-Harness's own TB2 loop costs *"about 4-6 hours and roughly $500
per iteration"* on paid infrastructure at concurrency 50; this project runs on
NVIDIA's free tier, which CLAUDE.md documents as queueing for minutes and
returning 504s, and which it has measured at a **24x latency spread on
identical work an hour apart**. A search loop needs tens of iterations. There
is no configuration of this repo where that is affordable, and — worse — the
noise floor is high enough that most iterations would be scored on the queue.

**So the outer loop is not built here, and building it would be the mistake.**
Not because the idea is wrong: because the thing it optimises against does not
yet exist, and an optimiser pointed at a metric that does not exist produces
confident changes with nothing behind them. That is the failure this repo has
made six times by trusting a general rule over the specific case.

---

## Part 3 — What was built, and why these two

### 3.1 `ledger.py` — the archive, with the proposer left out

**The gap.** `_write_outcome` records how *one* run ended, and CLAUDE.md's own
docstring for it says *"Nothing reads this but a person; it is deliberately
plain text for that reason."* Correct for one run, and it means the record of
58 runs is 58 folders of prose that no tool can group, sort or difference.

That is why the oldest open question in this repo has stayed open. CLAUDE.md
says the model default must be settled **by a real run** rather than by
`model_bench`; a real run now measures its own cost (`format_usage_table`); and
the two never meet, because comparing two configurations means opening two
files and holding them in your head. **Nothing here has ever been able to
answer "did that change help?"** — not for want of measurement, but for want of
anywhere the measurements could meet.

`ledger.py` is Meta-Harness's `evolution_summary.jsonl` with its mechanism
replaced, exactly as `lessons.py` is prime-agent's continual harness with its
mechanism replaced: **the harness does the reading, and no model is asked
anything.** One JSONL row per run — how far it got, how it ended, what it cost,
and the models and switches *that* run used — appended from inside
`_write_outcome`, which is already the funnel every exit passes through.
`python ledger.py` groups the rows by configuration and prints the comparison.

Six things are load-bearing, and all 24 mutations of them fail
`tests/test_ledger.py`:

- **The configuration is stamped at record time, never at read time.** A reader
  that filled a blank config from `llm.MODEL` would relabel every historical
  row with today's setting, and the table would then report that the change
  made no difference — the one conclusion it is structurally incapable of
  reaching. This is the leakage direction `ONBOARDING.md` warns about, pointed
  at the axis this repo actually varies.
- **A configuration with one run is printed and never ranked**
  (`MIN_RUNS_PER_CONFIG = 2`, `lessons.MIN_RUNS`' number and reasoning: the
  smallest number that can mean "again"). CLAUDE.md's 24x measurement is the
  evidence; a table that ranks two configurations on one run each ranks the
  queue. The spread travels with the median for the same reason.
- **The score is how far the run got**, an ordinal over `pipeline.STAGES`,
  because nothing completes and a pass/fail metric would read 0/58 forever.
  The median is `median_low`: a stage index is an ordinal, so the average of
  two stages is not a stage — with an even run count the column printed `?`
  until this was fixed, which was found by rendering it, not by reasoning.
- **`ended` is carried verbatim.** `budget.py` is explicit that a spent budget
  is a third outcome word; folding it into "failed" would file every stopped
  run as a bad design.
- **A label names what differs *between* rows**, not what a configuration
  contains. `describe()` is right for one row and wrong for a table: the vision
  model differs from the base model on every configuration by construction, so
  describing each row in full printed the same 38-character constant on every
  line and pushed the numbers off the edge. Also found by rendering it.
- **Best-effort, and an enhancement.** A missing file, a corrupt line, a row
  from an older schema each cost one row. JSONL for precisely that reason: a
  half-written append costs its own line where a truncated array costs every
  row ever recorded. `AI_CAD_LEDGER=0` turns it off.

### 3.2 `model_bench.py --design --final` — the held-out set

**The gap.** `--design` grades the real planner prompt on three briefs with
`design_checks.check_plan`. It is the one scored benchmark this repo has, and
**everything about it has been tuned against those three briefs**: CLAUDE.md
records that the mug brief came back as a verbatim transcription of
`EXAMPLE_PLAN`, that the example was then rewritten, and that
`_intent_findings` exists because of what those briefs returned. All of that is
legitimate work on a search set, and it is also exactly how a search set stops
measuring anything.

So the split is the source's, and additive rather than subtractive: the three
existing briefs stay the search set and ordinary `--design` is unchanged, while
`--design --final` also grades three **held-out** briefs — a pen cup, a coaster
and an enclosure, chosen from `design_knowledge.FAMILIES` entries the search
set does not reach, so they exercise different check paths (a vessel with a
wall range and no handle; something that stands without being a vessel at all;
the one family whose interior height the table deliberately does not pin).

The mechanical guarantee is the one `test_evolution_contracts.py` makes:
`tests/test_model_contract.py` drives the real `run_design_bench` with
`probe_design` replaced and asserts that an ordinary run touches **no**
held-out brief, then drives the **real** `probe_design` against a client that
refuses every call, purely to see which briefs it walks. That second check
exists because the first version — asserting the parameter's default was
`None` — passed with the default rewritten to `DESIGN_BRIEFS + HELD_OUT_BRIEFS`.

---

## Part 4 — What is deliberately not built

- **The proposer loop.** See Part 2. Not affordable, and nothing to score it
  against. Revisit when the ledger shows runs reaching `analysisAgent`.
- **A frontier file.** `frontier_val.json` tracks the best candidate per
  dataset so the next proposal can build on it. With no proposer and no
  candidates, it would be a file recording which of two model names is ahead —
  which `ledger.py` computes on demand from rows that cannot go stale.
- **The environment snapshot.** The tempting direct port, and it does not have
  a gap to fill: the builder's first prompt already carries the Fusion state,
  `_state_block` already stamps when it was captured, `lookup_api` is the
  bounded pull and `explain_fusion_error` the free push. Adding speculative
  prompt content with no logged case behind it is the mistake CLAUDE.md names
  against `STALL_NO_PROGRESS_SCRIPTS` — a threshold nobody has measured.
- **Per-candidate hypothesis and axis fields.** These are what stop a *model*
  proposing parameter tweaks round after round. With a person making the
  changes, they are a form to fill in; the git history already holds the
  hypothesis.
- **A quality score in the row.** Every field the ledger stores is something
  the harness measured. The moment it carries an opinion it stops being
  evidence and becomes another thing to argue with.

---

## Part 5 — What would earn the outer loop

In order, because each is a prerequisite for the next:

1. **Runs that finish.** The ledger is how you find out whether they do — the
   `reached` column is the number, and it is now recorded rather than counted
   by hand out of 58 folders.
2. **A configuration that finishes them.** The fast candidates in CLAUDE.md's
   bench table are 2.2-2.7 s a call against 52-212 s for the default, and
   nothing about that has ever been checked on a real run. Two runs per
   configuration is the ledger's floor; that is an evening, not a research
   programme.
3. **A scored artifact.** Once runs reach `analysisAgent`, `check_geometry`
   already produces a blocking-finding count over what Fusion actually built.
   That is a per-run success metric with no model in it, and it is the thing
   Part 2 says is missing.
4. **Then, and only then, a proposer** — over prompts and harness parameters,
   scored on that metric, held-out set enforced the way `--final` already is.

---

## Sources

- [Meta-Harness: End-to-End Optimization of Model Harnesses — arXiv 2603.28052](https://arxiv.org/abs/2603.28052) (Lee, Nair, Zhang, Lee, Khattab, Finn, 2026)
- [stanford-iris-lab/meta-harness](https://github.com/stanford-iris-lab/meta-harness) — the framework, `ONBOARDING.md`, both reference experiments, the proposer `SKILL.md` files, and `tests/test_evolution_contracts.py`
- [stanford-iris-lab/meta-harness-tbench2-artifact](https://github.com/stanford-iris-lab/meta-harness-tbench2-artifact) — the 76.4% Terminal-Bench 2.0 scaffold, and `_gather_env_snapshot` in `agent.py`
- [yoonholee.com/meta-harness](https://yoonholee.com/meta-harness/) — project page (unreachable from this environment; not cited above)
