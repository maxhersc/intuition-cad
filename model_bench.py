#!/usr/bin/env python3
"""Qualify a model against what this pipeline actually needs, and time it.

    python model_bench.py                      # the models you have configured
    python model_bench.py --candidates         # those, plus a shortlist to compare
    python model_bench.py nvidia/foo meta/bar  # specific ones
    python model_bench.py --design             # grade the PLANS, not just the JSON
    python model_bench.py --design --final     # ...also on the held-out briefs

WHY THIS EXISTS
Model choice here has been guesswork, and the guesses kept failing in ways that
looked like pipeline bugs: a model retired out from under the default (410), a
documented model the account could not actually reach (404), and now a model
that answers fast and returns `content=None` because it is a reasoning model
and puts everything in `reasoning_content`. CLAUDE.md's advice was "don't swap
in a name from the catalog without a way to verify it" — this is the way.

WHAT IT MEASURES, AND WHY LATENCY IS A DESIGN QUESTION
Not "is the model good", which only a real run shows. It checks the mechanical
contract every agent depends on — a reply that is a non-empty string in
`message.content`, parsing as one JSON object with the keys the harness
requires — and it measures how long that takes.

Latency is not a footnote. One design run makes tens of sequential calls, so a
model at 70 s a call cannot complete a run before the user gives up: across the
14 logged runs, `analysisAgent` was reached ONCE and the materials stage never.
Every measured design check that runs after the build has therefore almost
never executed. A design system that cannot close its loop cannot iterate, and
iteration is the whole of design.

Nothing here writes to the design or to .env. It reports; you choose.
"""

import argparse
import statistics
import sys
import time

from dotenv import load_dotenv

load_dotenv()

import llm  # noqa: E402  (after load_dotenv, same as the rest of the project)
# The pipeline's OWN parser, not a stricter stand-in. It tolerates a fence and
# prose around a single object, so a model that says "Here is the JSON:" before
# emitting it is fine in production — and a bench that rejected that would
# recommend against a model this pipeline can actually use.
from pipeline import _loads_lenient  # noqa: E402

#: Shortlist for --candidates. Deliberately small: every entry costs a live
#: call per sample, and a long list makes the run itself the slow thing.
CANDIDATES = [
    "meta/llama-3.3-70b-instruct",
    "nvidia/llama-3.3-nemotron-super-49b-v1.5",
    "nvidia/nemotron-3-super-120b-a12b",
    "openai/gpt-oss-120b",
    "meta/llama-4-scout-17b-16e-instruct",
]

#: Shaped like a real agent turn: a system prompt, a strict one-JSON-object
#: contract, and required keys. A model that passes a bare "say hi" can still
#: fail this, which is the only thing the pipeline cares about.
SYSTEM = (
    "You are a CAD pipeline agent. Respond with exactly ONE JSON object and "
    "nothing else — no prose, no markdown fences."
)
USER = (
    "The user asked for a 20 mm cube. Emit your tool call now, as one JSON "
    'object with exactly these keys: "thought" (a short string), "tool" (the '
    'string "done"), and "summary" (a short string).'
)
REQUIRED_KEYS = {"thought", "tool", "summary"}

#: Some NVIDIA reasoning models accept this as a system turn and skip thinking,
#: which is the difference between 0.6 s and 17 s on nemotron-super-49b. It also
#: shortens the reply, though nothing here depends on that any more: both probes
#: now send no max_tokens at all, because a cap measured this tool rather than
#: the model and cost a working candidate its verdict. See `_verdict_plan`.
#:
#: Taken from llm.py rather than spelled again here. The pipeline sends this
#: exact string when NVIDIA_NO_THINK is set, and a bench measuring a DIFFERENT
#: string would be grading a call the pipeline never makes — which is the whole
#: value of the --no-think column.
NO_THINK = llm.NO_THINK_TURN


def _client():
    return llm._get_client()


def _listed(client) -> set[str]:
    return {m.id for m in client.models.list().data}


def _verdict(choice) -> tuple[bool, str]:
    """Does this reply meet the contract every agent depends on?

    Takes the `choice`, not its message, so a `finish_reason` of "length" can be
    named as such. See `_verdict_plan`: a truncated answer is not a model that
    fails the contract, and this tool used to report the two identically.
    """
    message = getattr(choice, "message", choice)
    truncated = getattr(choice, "finish_reason", None) == "length"
    content = getattr(message, "content", None)
    if not isinstance(content, str) or not content.strip():
        extra = getattr(message, "model_extra", None) or {}
        if any(str(extra.get(k) or "").strip()
               for k in ("reasoning", "reasoning_content")):
            return False, ("REASONING MODEL — answered in `reasoning_content`, "
                           "left `content` empty. Every agent would read this "
                           f"as an empty response. Try the {NO_THINK} system "
                           "turn, or pick a non-reasoning model.")
        if truncated:
            return False, "TRUNCATED before any content — raise the token budget"
        return False, "empty `content`"
    try:
        parsed = _loads_lenient(content)
    except Exception as exc:
        if truncated:
            return False, ("TRUNCATED mid-answer, not a contract failure — the "
                           "model reasons in prose before the JSON")
        return False, f"not JSON ({type(exc).__name__}): {content.strip()[:60]!r}"
    if not isinstance(parsed, dict):
        return False, f"JSON is {type(parsed).__name__}, not an object"
    missing = REQUIRED_KEYS - parsed.keys()
    if missing:
        return False, f"missing key(s): {', '.join(sorted(missing))}"
    return True, "one JSON object, required keys present"


def probe(client, model: str, samples: int, no_think: bool):
    """Return (ok, median_seconds, note). One failure fails the model."""
    messages = [{"role": "system", "content": SYSTEM}]
    if no_think:
        messages.insert(0, {"role": "system", "content": NO_THINK})
    messages.append({"role": "user", "content": USER})

    times, note, ok = [], "", True
    for _ in range(samples):
        start = time.time()
        try:
            # Uncapped, like `llm.py` and like probe_design — a cap measures
            # this tool's budget, not the model's ability to answer.
            response = client.chat.completions.create(
                model=model, messages=messages, temperature=0)
        except Exception as exc:
            return False, time.time() - start, f"{type(exc).__name__}: {str(exc)[:90]}"
        times.append(time.time() - start)
        ok, note = _verdict(response.choices[0])
        if not ok:
            break
    return ok, statistics.median(times) if times else 0.0, note


# ═══════════════════════════════════════════════════════════════════════════
# --design: does the model DESIGN, not just answer in JSON?
# ═══════════════════════════════════════════════════════════════════════════
#
# The contract probe above deliberately measures nothing about form, and
# CLAUDE.md's condition for changing the model default is "a real run, not the
# bench table" — because a fast model that reasons badly about shape is a worse
# trade than a slow one. That condition has never been met, so the default has
# stayed at 52–212 s per call and no logged run has ever reached the inspector.
#
# But the half of "design judgement" that lives before the build is pure text.
# `designPlannerAgent` turns a brief into a plan, and `design_checks.check_plan`
# already grades a plan by arithmetic the harness performs itself — proportion
# against the family table, a mandatory hollowing step, an opening nothing
# passes through, an intent transcribed from the prompt's own example. So the
# planner half of the question is answerable here, with no Fusion and no build:
# run the real prompt, grade the real output with the real checker.
#
# This does NOT settle the whole question. It says nothing about whether the
# builder writes working Fusion code, and nothing about whether a plan that
# passes every check describes a part anyone would want. It converts "untested"
# into "tested on the half that can be".

#: One brief per shape of failure the checks can see, with the spec fields
#: `check_plan` reads. Small on purpose: every entry is a live call per model.
#:
#: THIS IS THE SEARCH SET. Anyone tuning `designPlannerAgent.INSTRUCTIONS`
#: watches these three numbers while they edit, which is exactly what a search
#: set is for and exactly why it stops being able to answer the question it was
#: built for. See HELD_OUT_BRIEFS.
DESIGN_BRIEFS = [
    ("a standard coffee mug",
     {"part": "Standard coffee mug"}),
    ("a cube 20 mm on each side",
     {"part": "Cube", "dimensions_mm": {"width": 20, "depth": 20, "height": 20}}),
    ("a slim vase for single stems",
     {"part": "Vase"}),
]

#: Briefs an ordinary `--design` run NEVER touches. Only `--design --final`
#: does, and the point is that the number it prints has never been optimised
#: against.
#:
#: This is Meta-Harness's held-out set, and the risk it guards is live here
#: rather than hypothetical. CLAUDE.md records that the mug brief came back as
#: a verbatim transcription of `EXAMPLE_PLAN`, and that the fix was to rewrite
#: the example — so the prompt and the grader have both been edited with these
#: three briefs on screen. A plan that scores clean on a brief the prompt was
#: tuned against says the tuning landed; it does not say the planner got
#: better, and those are the two readings this split separates.
#:
#: Chosen from families `DESIGN_BRIEFS` does not reach (`design_knowledge.
#: FAMILIES`), because a fourth mug would test the same paths: a pen cup is a
#: vessel with a wall range and no handle, a coaster stands without being a
#: vessel at all and is the shape the accidental-cube rule argues about, and an
#: enclosure is the one family whose interior height the table deliberately
#: does not pin.
HELD_OUT_BRIEFS = [
    ("a pen cup for a desk",
     {"part": "Pen cup"}),
    ("a coaster for a coffee mug",
     {"part": "Coaster"}),
    ("an enclosure for a small circuit board",
     {"part": "Enclosure", "process": "3d_print"}),
]


def grade_plan(plan, spec) -> tuple[int, str]:
    """(blocking findings, one-line note) for a plan the model produced.

    Zero is the only good score: every blocking finding is a measured fact the
    harness would act on, so a plan carrying one is a plan the design gate
    sends back. The note names the codes rather than the count, because WHICH
    check fired is the whole signal — a D2 is the model returning the prompt's
    example, a D9 is it inventing proportions.
    """
    import design_checks
    if not isinstance(plan, dict):
        return 99, f"not a plan object ({type(plan).__name__})"
    findings = design_checks.check_plan(plan, spec)
    blocking = [f.code for f in findings if f.blocking]
    if not blocking:
        advisory = sorted({f.code for f in findings})
        return 0, "clean" + (f" ({', '.join(advisory)} advisory)" if advisory else "")
    counts = {}
    for code in blocking:
        counts[code] = counts.get(code, 0) + 1
    return len(blocking), ", ".join(
        f"{c}x{n}" if n > 1 else c for c, n in sorted(counts.items()))


def probe_design(client, model: str, no_think: bool, briefs=None):
    """Run the real planner prompt on each brief; grade with the real checks.

    *briefs* defaults to the search set. The held-out set is passed in by
    `run_design_bench` and only when it was asked for — a default that reached
    for both would make every ordinary run an evaluation on the held-out
    briefs, which is the one thing this split exists to prevent.
    """
    import agents

    rows = []
    for brief, spec in (DESIGN_BRIEFS if briefs is None else briefs):
        messages = []
        if no_think:
            messages.append({"role": "system", "content": NO_THINK})
        messages.append({"role": "system",
                         "content": agents.designPlannerAgent.INSTRUCTIONS})
        messages.append({"role": "user", "content": (
            f"USER BRIEF (verbatim): {brief}\n\n"
            f"REQUIREMENTS SPEC: {spec}\n\nEmit your plan now.")})
        start = time.time()
        try:
            # No max_tokens, deliberately: `llm.py` sets none either, so a cap
            # here measures the bench rather than the pipeline. It did. At 2000
            # this scored `nvidia/nemotron-3-super-120b-a12b` as "not JSON" on
            # the mug and the vase while passing it on the cube — because that
            # model reasons in PROSE inside `content` before emitting the
            # object, so the long briefs stopped at `finish_reason='length'`
            # mid-sentence and the short one finished. A truncated answer is not
            # a contract failure, and reporting it as one condemned the fastest
            # candidate on the strength of a limit the pipeline does not impose.
            response = client.chat.completions.create(
                model=model, messages=messages, temperature=0)
        except Exception as exc:
            rows.append((brief, None, time.time() - start,
                         f"{type(exc).__name__}: {str(exc)[:60]}"))
            continue
        elapsed = time.time() - start
        ok, note = _verdict_plan(response.choices[0])
        if not ok:
            rows.append((brief, None, elapsed, note))
            continue
        score, note = grade_plan(note, spec)      # note is the parsed plan here
        rows.append((brief, score, elapsed, note))
    return rows


def _verdict_plan(choice):
    """(True, plan_dict) or (False, why). Uses the pipeline's own parser.

    Takes the whole `choice` rather than its message so `finish_reason` is
    readable. That distinction is the difference between "this model cannot
    answer the contract" and "we did not let it finish", and conflating the two
    is what made this tool reject a working model.
    """
    message = getattr(choice, "message", choice)
    truncated = getattr(choice, "finish_reason", None) == "length"
    content = getattr(message, "content", None)
    if not isinstance(content, str) or not content.strip():
        if truncated:
            return False, "TRUNCATED before any content — raise the token budget"
        return False, "empty `content` (a reasoning model? try --no-think)"
    try:
        parsed = _loads_lenient(content)
    except Exception as exc:
        if truncated:
            return False, ("TRUNCATED mid-answer, not a contract failure — the "
                           "model reasons in prose before the JSON")
        return False, f"not JSON ({type(exc).__name__})"
    if not isinstance(parsed, dict):
        return False, f"JSON is {type(parsed).__name__}, not an object"
    if "design_intent" not in parsed:
        return False, "no design_intent — the field the whole gate reads"
    return True, parsed


def _design_pass(client, models, available, no_think: bool, briefs,
                 label: str) -> int:
    """One graded pass over *briefs*. Returns 0 if anything was gradeable."""
    print(f"{label}  ({len(briefs)} briefs)")
    print(f"{'model':46} {'brief':28} {'blocking':>8} {'sec':>7}  detail")
    print("─" * 118)
    totals = {}
    for model in models:
        if model not in available:
            print(f"{model:46} {'—':28} {'--':>8} {'-':>7}  NOT LISTED")
            continue
        for brief, score, seconds, note in probe_design(client, model, no_think,
                                                        briefs):
            shown = "--" if score is None else str(score)
            print(f"{model:46} {brief[:28]:28} {shown:>8} {seconds:6.1f}s  {note}")
            if score is not None:
                totals.setdefault(model, []).append(score)
    print()
    if not totals:
        print("No model produced a gradeable plan.")
        return 1
    print(f"Plans with ZERO blocking findings, per model ({label}):")
    for model, scores in sorted(totals.items(),
                                key=lambda kv: -sum(1 for s in kv[1] if s == 0)):
        print(f"  {model:46} {sum(1 for s in scores if s == 0)}/{len(scores)}")
    return 0


def run_design_bench(client, models, available, no_think: bool,
                     final: bool = False) -> int:
    """Grade the planner's real output. The held-out set runs only for *final*.

    The split is Meta-Harness's, and the reason for it is this project's own
    record: the example the planner copies has been rewritten to satisfy these
    checks, and the checks have been extended against what these briefs
    returned. That is legitimate work on a search set and it is also exactly
    how a search set stops measuring anything — so the number that answers
    "is the planner better" has to come from briefs nobody was looking at.
    """
    code = _design_pass(client, models, available, no_think,
                        DESIGN_BRIEFS, "SEARCH SET")
    if final:
        print()
        code = _design_pass(client, models, available, no_think,
                            HELD_OUT_BRIEFS, "HELD OUT") or code
    else:
        print("\nThese are the SEARCH SET — the prompt and the checks have both "
              "been edited with them on screen, so a clean score here can mean "
              "the tuning landed rather than that the planner improved. Run "
              "`--design --final` for the held-out briefs, which nothing has "
              "been tuned against.")
    print("\nThis grades the PLAN only. It says nothing about whether the "
          "builder can write working Fusion code for it, and nothing about "
          "whether a plan that passes every check is one anyone would want — "
          "for those, still run the thing.")
    return code


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="*", help="model ids to test")
    parser.add_argument("--candidates", action="store_true",
                        help="also test the built-in shortlist")
    parser.add_argument("--samples", type=int, default=2,
                        help="calls per model (default 2)")
    parser.add_argument("--no-think", action="store_true",
                        help=f"send a {NO_THINK} system turn (reasoning models)")
    parser.add_argument("--design", action="store_true",
                        help="run the real planner prompt and grade the plans "
                             "with design_checks instead of timing a stub call")
    parser.add_argument("--final", action="store_true",
                        help="with --design, also grade the held-out briefs "
                             "(nothing here has been tuned against them)")
    args = parser.parse_args()
    if args.final and not args.design:
        parser.error("--final applies to --design")

    configured = [
        ("NVIDIA_MODEL (reasoning agents)", llm.MODEL),
        ("NVIDIA_CODE_MODEL (builders)", llm.CODE_MODEL),
    ]
    wanted = list(args.models)
    if not wanted or args.candidates:
        wanted += [m for _, m in configured]
        if args.candidates:
            wanted += CANDIDATES
    seen, models = set(), []
    for m in wanted:                       # de-dupe, keep order
        if m not in seen:
            seen.add(m)
            models.append(m)

    try:
        client = _client()
        available = _listed(client)
    except Exception as exc:
        print(f"Cannot reach the endpoint: {type(exc).__name__}: {exc}")
        return 2
    print(f"Endpoint reachable — {len(available)} models listed.")
    print("Configured: " + ", ".join(f"{label} = {m}" for label, m in configured))
    if args.no_think:
        print(f"Sending a {NO_THINK} system turn "
              f"(the pipeline sends the same one when NVIDIA_NO_THINK=1).")
    print()

    if args.design:
        return run_design_bench(client, models, available, args.no_think,
                                args.final)

    print(f"{'model':46} {'ok':4} {'median':>9}  note")
    print("─" * 108)
    results = []
    for model in models:
        if model not in available:
            print(f"{model:46} {'--':4} {'-':>9}  NOT LISTED for this account "
                  f"(a 404 here is not the same as a retired model)")
            results.append((model, False, None))
            continue
        ok, seconds, note = probe(client, model, args.samples, args.no_think)
        print(f"{model:46} {'yes' if ok else 'NO':4} {seconds:8.1f}s  {note}")
        results.append((model, ok, seconds))

    usable = [(m, s) for m, ok, s in results if ok and s is not None]
    print()
    if not usable:
        print("Nothing passed. The pipeline cannot complete a run on these.")
        return 1
    usable.sort(key=lambda pair: pair[1])
    best, best_s = usable[0]
    print(f"Fastest that meets the contract: {best}  ({best_s:.1f}s median)")
    current = next((s for m, ok, s in results
                    if m == llm.MODEL and ok and s is not None), None)
    if current is not None and best != llm.MODEL and current > 0:
        # Stated as a ratio on the critical path, not as a recommendation: a
        # faster model that reasons worse about form is a bad trade here, and
        # only a real run can judge that half.
        print(f"  {current / best_s:.0f}x faster per call than the configured "
              f"NVIDIA_MODEL ({current:.1f}s). A run makes tens of sequential "
              f"calls, so this is the difference between finishing and not — "
              f"but judge design quality from a real run before switching.")
    # Both lines, when --no-think was used. The model alone is half the
    # setting: a reasoning model configured WITHOUT the system turn it was
    # measured under answers in `reasoning_content`, every agent reads an empty
    # `content`, and the run dies looking like an outage — which is exactly the
    # trap `llm.message_text` exists to name.
    print("Set it in .env, e.g.  NVIDIA_MODEL=" + best)
    if args.no_think:
        print("...and NVIDIA_NO_THINK=1, which is how it was measured here. "
              "Without it the pipeline sends no system turn and a reasoning "
              "model's answer never reaches `content`.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
