#!/usr/bin/env python3
"""Qualify a model against what this pipeline actually needs, and time it.

    python model_bench.py                      # the models you have configured
    python model_bench.py --candidates         # those, plus a shortlist to compare
    python model_bench.py nvidia/foo meta/bar  # specific ones
    python model_bench.py --design             # grade the PLANS, not just the JSON
    python model_bench.py --design --final     # ...also on the held-out briefs
    python model_bench.py --vision             # the configured VISION model, WITH an image
    python model_bench.py --vision --candidates  # ...plus a vision-capable shortlist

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

WHY --vision EXISTS, AND WHY IT WAS MISSING
Every fix above was scoped to NVIDIA_MODEL / NVIDIA_CODE_MODEL. NVIDIA_VISION_
MODEL was never touched, and this file never benchmarked it — a plain grep for
"vision" here returned nothing until this flag existed. A real run on
2026-08-13 is why that gap mattered: `analysisAgent` and `critiqueAgent` cost
27 and 26 MINUTES for one call each, both logging "Vision model unavailable —
reviewing from state only" — the exact shape of a call that times out on every
attempt of llm.py's own retry budget (max_retries=4, timeout=300.0 — up to 5
attempts x 5 minutes) before falling back to the fast text path. Nearly half
that run's 117-minute wall clock was spent there, on calls that were always
going to fail.

`probe_vision` sends the same shape `call_vision_model` does — text plus an
attached image, as a data: URL — because a vision model's latency is sensitive
to image size in a way the text probe's stub prompt cannot exercise. It reaches
for a REAL render already on disk when one exists (a leftover from an actual
run) and only falls back to a synthesized image when none does; Pillow is
optional here exactly as it is everywhere else in this project — no render and
no Pillow means nothing to attach, reported rather than crashed. ONE sample
only, never `--samples`: this call has been measured at 25+ minutes on a single
failing attempt, and the text probe's multi-sample default would make one bad
candidate cost the better part of an hour to characterise.

Nothing here writes to the design or to .env. It reports; you choose.
"""

import argparse
import statistics
import sys
import time

from dotenv import load_dotenv

load_dotenv()

import llm  # noqa: E402  (after load_dotenv, same as the rest of the project)
import providers  # noqa: E402  (ditto — OLLAMA_* are read from .env too)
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

#: Shortlist for --vision --candidates. Every name here was read back out of
#: `client.models.list()` on a real free-tier account (2026-08-14) rather than
#: guessed from the catalogue — which is the condition the first version of
#: this list said it was waiting for, and the same discipline CLAUDE.md states
#: after being burned twice by swapping in a plausible name (a retired model,
#: then one this account could not invoke). Being LISTED is not being usable:
#: it means the probe will reach the model rather than print "NOT LISTED", and
#: the probe is still what decides. `microsoft/phi-3.5-vision-instruct` was
#: here and is NOT listed for this account; `microsoft/phi-3-vision-128k-
#: instruct` is, and replaced it.
#:
#: Deliberately excluded despite matching a "vision" search of that list: the
#: embedding models (`nvidia/llama-3.2-nemoretriever-1b-vlm-embed-v1`,
#: `nvidia/llama-nemotron-embed-vl-1b-v2`), which have no chat completion to
#: hold to the JSON contract at all.
VISION_CANDIDATES = [
    "meta/llama-3.2-11b-vision-instruct",
    "nvidia/nemotron-nano-12b-v2-vl",
    "nvidia/llama-3.1-nemotron-nano-vl-8b-v1",
    "microsoft/phi-3-vision-128k-instruct",
    "google/gemma-3-12b-it",
    "google/gemma-4-31b-it",
    "nvidia/cosmos-reason2-8b",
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
# --vision: can it review a RENDER, and how long does that actually take?
# ═══════════════════════════════════════════════════════════════════════════

#: What the reviewers are really asked for: look at the part and answer in one
#: JSON object. Same contract as the text probe (`_verdict` grades both), so a
#: vision model that describes the image in prose fails here exactly as it
#: would in a run — `analysisAgent` output goes through `parse_agent_output`.
VISION_USER = (
    "This image shows a CAD render of a part. Emit your review now, as one "
    'JSON object with exactly these keys: "thought" (a short string), "tool" '
    '(the string "done"), and "summary" (one short sentence describing what '
    "you actually see in the image)."
)


def _vision_image() -> tuple[str | None, str]:
    """A data: URL to attach, and a note saying where it came from.

    Prefers a REAL artifact from a previous run — the review sheet first, then
    the ISO render — because that is the actual payload size the reviewers
    send, and a vision model's latency scales with it. `llm.image_data_url`
    reads the media type off the bytes rather than assuming PNG, which is the
    same function `call_vision_model` uses, so this measures the real encoding
    path and not an approximation of it.
    """
    for path, label in ((llm.REVIEW_SHEET_PATH, "the four-view review sheet"),
                        (llm.RENDER_PATH, "the ISO render")):
        if path.exists():
            url = llm.image_data_url(path)
            if url:
                kb = path.stat().st_size / 1024
                return url, f"{label} from a previous run ({kb:.0f} KB)"

    # Nothing on disk. Synthesize something rather than skipping the flag
    # entirely — but say so, because a 1 KB gradient is NOT the payload a real
    # review sends and a latency measured on it would flatter every candidate.
    try:
        import base64
        import io

        from PIL import Image, ImageDraw
    except ImportError:
        return None, ("no render on disk and Pillow is not installed — run "
                      "the pipeline once, or `pip install pillow`")
    image = Image.new("RGB", (768, 768), (235, 238, 242))
    draw = ImageDraw.Draw(image)
    draw.ellipse((190, 150, 580, 260), fill=(150, 156, 166))
    draw.rectangle((190, 205, 580, 620), fill=(178, 184, 194))
    draw.ellipse((190, 565, 580, 675), fill=(150, 156, 166))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    raw = base64.b64encode(buffer.getvalue()).decode()
    return (f"data:image/png;base64,{raw}",
            "a SYNTHESIZED cylinder — no real render was on disk, so this is "
            "smaller than a real review payload and the timing flatters")


def probe_vision(client, model: str, image_url: str, no_think: bool):
    """Return (ok, seconds, note) for ONE vision call with an image attached.

    One sample, never `--samples`. A failing vision call has been measured at
    25+ minutes here (llm.py retries 4 times at a 300 s timeout before giving
    up), so repeating it turns characterising one bad candidate into most of
    an hour — which is the cost this flag exists to stop the user paying.
    """
    content = [{"type": "text", "text": VISION_USER},
               {"type": "image_url", "image_url": {"url": image_url}}]
    messages = [{"role": "system", "content": SYSTEM}]
    if no_think:
        messages.insert(0, {"role": "system", "content": NO_THINK})
    messages.append({"role": "user", "content": content})

    start = time.time()
    try:
        response = client.chat.completions.create(
            model=model, messages=messages, temperature=0)
    except Exception as exc:
        # The whole point of the flag: a timeout here is the 27-minute stall
        # from the 2026-08-13 run, and naming it as such beats a bare
        # traceback the caller has to interpret.
        return False, time.time() - start, f"{type(exc).__name__}: {str(exc)[:90]}"
    seconds = time.time() - start
    ok, note = _verdict(response.choices[0])
    return ok, seconds, note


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


def run_vision_bench(client, models, available, no_think: bool) -> int:
    """Probe each model WITH an image attached, and report.

    Separate from the text table because the failure that motivated it is not
    a wrong answer, it is TIME: a vision call that times out still returns a
    usable review (`call_vision_model` degrades to text-only), so the pipeline
    never reports it as broken — it just silently costs 25 minutes first. The
    threshold below is therefore about latency, not correctness.
    """
    image_url, provenance = _vision_image()
    if image_url is None:
        print(f"No image to attach — {provenance}")
        return 2
    print(f"Attaching {provenance}.")
    print("One sample per model: a failing vision call takes llm.py's whole "
          "retry budget (4 retries x 300 s) before it gives up.")
    print()

    print(f"{'model':46} {'ok':4} {'seconds':>9}  note")
    print("─" * 108)
    results = []
    for model in models:
        if model not in available:
            print(f"{model:46} {'--':4} {'-':>9}  NOT LISTED for this account")
            results.append((model, False, None))
            continue
        ok, seconds, note = probe_vision(client, model, image_url, no_think)
        print(f"{model:46} {'yes' if ok else 'NO':4} {seconds:8.1f}s  {note}")
        results.append((model, ok, seconds))

    usable = [(m, s) for m, ok, s in results if ok and s is not None]
    print()
    if not usable:
        print("Nothing answered with an image attached. Every review in a run "
              "would fall back to state-only — which still WORKS, but only "
              "after burning the retry budget on each one.")
        return 1
    usable.sort(key=lambda pair: pair[1])
    best, best_s = usable[0]
    print(f"Fastest that meets the contract: {best}  ({best_s:.1f}s)")
    # Two reviewers per review round, and a run does several rounds — so the
    # per-call number is multiplied by more than it looks.
    print(f"  A review round calls the vision model twice (inspector + "
          f"critic), so this is ~{best_s * 2:.0f}s per round.")
    if best != llm.VISION_MODEL:
        print("Set it in .env, e.g.  NVIDIA_VISION_MODEL=" + best)
    else:
        print("That is what NVIDIA_VISION_MODEL is already set to — no change "
              "needed.")
    return 0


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
    parser.add_argument("--vision", action="store_true",
                        help="probe the VISION model with an image attached, "
                             "the way the reviewers actually call it")
    parser.add_argument("--local", action="store_true",
                        help="bench the Ollama provider (`/local`) instead of "
                             "the configured NVIDIA one")
    args = parser.parse_args()
    if args.final and not args.design:
        parser.error("--final applies to --design")
    if args.vision and args.design:
        parser.error("--vision and --design probe different things; run them "
                     "separately")

    # BEFORE anything reads llm.MODEL. The whole bench runs through
    # `llm._get_client()`, so switching the provider here points every probe
    # below at Ollama with no other change — which is the point of the switch
    # being one object rather than a set of environment variables.
    if args.local:
        llm.use_provider(providers.local())
    print(f"provider: {llm.ACTIVE.summary()}")

    configured = [
        ("reasoning agents", llm.MODEL),
        ("builders", llm.CODE_MODEL),
    ]
    if args.vision:
        if not llm.VISION_MODEL:
            # Not an empty run: a provider with no vision model is exactly what
            # `pipeline.call_vision_model` now refuses to call, so a bench that
            # quietly probed nothing would report a clean sheet for a review
            # path that does not exist.
            print(f"{llm.ACTIVE.host} has no vision model — there is nothing "
                  f"for --vision to probe. The reviewers read the measured "
                  f"state only on this provider.")
            return 1
        configured = [("reviewers", llm.VISION_MODEL)]
    wanted = list(args.models)
    if not wanted or args.candidates:
        wanted += [m for _, m in configured]
        if args.candidates:
            wanted += VISION_CANDIDATES if args.vision else CANDIDATES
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

    if args.vision:
        return run_vision_bench(client, models, available, args.no_think)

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
    # Named for the provider that was actually measured. `NVIDIA_MODEL=` is
    # the wrong instruction after `--local` — that variable does not reach the
    # local provider at all, and following it would point the CLOUD roles at a
    # model only this machine can serve.
    if args.local:
        print(f"Reach it with /local in the UI. To make it the local default: "
              f"OLLAMA_MODEL={best} in .env, or /local {best} for one session.")
        return 0
    print("Set it in .env, e.g.  NVIDIA_MODEL=" + best)
    if args.no_think:
        print("...and NVIDIA_NO_THINK=1, which is how it was measured here. "
              "Without it the pipeline sends no system turn and a reasoning "
              "model's answer never reaches `content`.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
