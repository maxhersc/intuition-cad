#!/usr/bin/env python3
"""Qualify a model against what this pipeline actually needs, and time it.

    python model_bench.py                      # the models you have configured
    python model_bench.py --candidates         # those, plus a shortlist to compare
    python model_bench.py nvidia/foo meta/bar  # specific ones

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
#: which is the difference between 0.6 s and 17 s on nemotron-super-49b — and
#: between a usable `content` and an empty one truncated by max_tokens.
NO_THINK = "/no_think"


def _client():
    return llm._get_client()


def _listed(client) -> set[str]:
    return {m.id for m in client.models.list().data}


def _verdict(message) -> tuple[bool, str]:
    """Does this reply meet the contract every agent depends on?"""
    content = getattr(message, "content", None)
    if not isinstance(content, str) or not content.strip():
        extra = getattr(message, "model_extra", None) or {}
        if any(str(extra.get(k) or "").strip()
               for k in ("reasoning", "reasoning_content")):
            return False, ("REASONING MODEL — answered in `reasoning_content`, "
                           "left `content` empty. Every agent would read this "
                           f"as an empty response. Try the {NO_THINK} system "
                           "turn, or pick a non-reasoning model.")
        return False, "empty `content`"
    try:
        parsed = _loads_lenient(content)
    except Exception as exc:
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
            response = client.chat.completions.create(
                model=model, messages=messages, temperature=0, max_tokens=400)
        except Exception as exc:
            return False, time.time() - start, f"{type(exc).__name__}: {str(exc)[:90]}"
        times.append(time.time() - start)
        ok, note = _verdict(response.choices[0].message)
        if not ok:
            break
    return ok, statistics.median(times) if times else 0.0, note


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="*", help="model ids to test")
    parser.add_argument("--candidates", action="store_true",
                        help="also test the built-in shortlist")
    parser.add_argument("--samples", type=int, default=2,
                        help="calls per model (default 2)")
    parser.add_argument("--no-think", action="store_true",
                        help=f"send a {NO_THINK} system turn (reasoning models)")
    args = parser.parse_args()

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
        print(f"Sending a {NO_THINK} system turn.")
    print()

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
    print("Set it in .env, e.g.  NVIDIA_MODEL=" + best)
    return 0


if __name__ == "__main__":
    sys.exit(main())
