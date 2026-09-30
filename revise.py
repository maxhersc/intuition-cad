"""
revise.py — "make it 20 mm taller" without rebuilding the part.

Every request this system had ever received was built from nothing. The
orchestrator (since replaced by the lead agent) triaged *"make it 20 mm
taller"* to `start_design`, `handle_input`
passes the brief and nothing else, `PipelineContext` has no field that could
name a previous run, and `start_in_clean_document` then opens an EMPTY
document. So a follow-up re-derives the requirements from one sentence,
re-plans the part, re-passes the design gate and re-builds it from scratch —
at a measured 36–61 minutes an iteration, with no access to the plan being
amended or the operations that failed last time. The previous part is left
open in its own tab, untouched, beside a new one that is a different part
which happens to be taller.

That is the whole problem. Design is iterative, and iteration N+1 did not
build on iteration N, so a session could not converge — which is the same
loop-closing failure CLAUDE.md documents from the other end.

**The fix is not a faster model, it is noticing what the artifact is.** The
editor literature's sharpest result here is Cursor's Fast Apply: for an EDIT,
most of the output is identical to the input, so do not regenerate it — the
file you are editing is the draft. In a text editor that has to be cashed out
as speculative decoding, because the artifact is text and the only way to
change text is to emit text.

A Fusion design is not text. It is a program with named inputs that Fusion
will re-execute on demand, and `llm.format_state_for_prompt` already exports
those inputs with their expressions intact:

    Parameters: body_dia=85 mm, height=95 mm, wall=3.5 mm

So for a large class of the edits users actually ask for, the correct
implementation is ONE PARAMETER ASSIGNMENT AND A RECOMPUTE. No planner call,
no design gate, no builder, no 40-step loop — no agent call at all. An hour
becomes a second, and only because the artifact is parametric. This is the one
lever in this system that a text editor cannot pull.

Four properties this file is built around.

**No model and no Fusion**, like `design_checks.py` and `research.py`. The
resolution is arithmetic and string matching over the parameter table the
bridge already exports. Asking a model which parameter to change would spend
the 60–1000 s this exists to avoid, on a question the document answers.

**The document is the memory.** Nothing here reads a previous run's plan,
because it does not need one: the parameters are IN the design, exported on
every state read. That is also why the fast path survives a restart, a
different session, and a part the user built by hand.

**Refusing is the normal outcome and must stay cheap.** `plan_edit` returns a
`Refusal` — never a guess — the moment anything is ambiguous, and the caller
falls back to the full pipeline. The dangerous direction here is the same one
`research.targets` guards: a false POSITIVE silently rewrites a dimension of
the user's part on a misread, and unlike a wasted replan there is no review
stage downstream to catch it. Everything below is biased toward refusing.

**A refusal carries its reason.** This is `design_checks`' D0 rule — a check
that could not run is REPORTED, never silently passed — applied to the fast
path. The reason goes in the transcript and the run log, so which edits fall
through is measurable rather than folklore, and the vocabulary can be widened
against the record instead of against a guess.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Verbs and nouns that mean the TOPOLOGY changes, not a dimension. A parameter
#: assignment cannot add a hole, delete a handle or split a body — Fusion
#: recomputes the existing feature tree, it does not grow one. Matched as whole
#: words, and the presence of ANY of them refuses the whole request: "make it
#: 20 mm taller and add a spout" is one sentence with two jobs, and doing the
#: half that is cheap would silently drop the half that is not.
TOPOLOGY_WORDS = frozenset({
    "add", "adds", "added", "remove", "removes", "removed", "delete", "deletes",
    "deleted", "insert", "inserts", "split", "splits", "cut", "cuts", "join",
    "joins", "merge", "merges", "combine", "combines", "attach", "attaches",
    "detach", "drop", "drops", "replace", "replaces", "get", "rid",
    "another", "second", "extra", "new", "instead",
})

#: Comparative → (parameter-name keywords, sign). The keywords are matched as
#: SUBSTRINGS of a normalised parameter name, so "height" finds `body_height`.
#:
#: The scale words — bigger, larger, smaller, thicker-all-over — are absent on
#: purpose and refused by name below. "Make it bigger" means scale every
#: dimension at once, which is several coupled parameter changes and exactly
#: the judgement the planner exists to make; guessing at it here would rewrite
#: one dimension and leave the part out of proportion, which is worse than the
#: hour the full pipeline costs.
COMPARATIVES: dict[str, tuple[tuple[str, ...], int]] = {
    "taller":    (("height", "tall"), +1),
    "shorter":   (("height", "tall", "length", "long"), -1),
    "higher":    (("height", "tall"), +1),
    "lower":     (("height", "tall"), -1),
    "wider":     (("width", "dia", "wide"), +1),
    "narrower":  (("width", "dia", "wide"), -1),
    "thicker":   (("wall", "thick"), +1),
    "thinner":   (("wall", "thick"), -1),
    "deeper":    (("depth", "deep"), +1),
    "shallower": (("depth", "deep"), -1),
    "longer":    (("length", "long"), +1),
}

#: Base adjectives, for the ABSOLUTE form: "make it 120 mm tall". The -er form
#: above is relative to what is there now; the bare adjective states the
#: finished size. Keeping the two apart is the whole of the grammar — "20 mm
#: taller" and "20 mm tall" differ by two characters and by 75 mm.
ADJECTIVES: dict[str, tuple[str, ...]] = {
    "tall":  ("height", "tall"),
    "high":  ("height", "tall"),
    "wide":  ("width", "dia", "wide"),
    "thick": ("wall", "thick"),
    "deep":  ("depth", "deep"),
    "long":  ("length", "long"),
}

#: Refused by name, with an explanation, rather than by silently not matching.
#: A user who says "make it bigger" and gets "I could not resolve that to one
#: parameter" learns the shape of the tool; one who gets a whole rebuild learns
#: nothing and waits an hour.
SCALE_WORDS = frozenset({
    "bigger", "larger", "smaller", "tinier", "huger", "scale", "scaled",
    "double", "doubled", "halve", "halved", "twice", "half",
})

#: mm per unit. Deliberately short: this system is millimetres end to end
#: (CLAUDE.md, "Fusion internal units are centimetres" — every helper takes
#: mm), and a unit not on this list is refused by name rather than guessed at.
UNITS_MM = {"mm": 1.0, "millimetre": 1.0, "millimeter": 1.0,
            "cm": 10.0, "centimetre": 10.0, "centimeter": 10.0}

#: A measurement: a number, then optionally a unit. The unit is optional
#: because "make the wall 4" is a real thing people type, and mm is this
#: system's default everywhere else.
_MEASUREMENT = re.compile(
    r"(?<![\w.])(\d+(?:\.\d+)?)\s*"
    r"(mm|cm|millimet(?:re|er)s?|centimet(?:re|er)s?|m|in|inch(?:es)?|\"|')?"
    r"(?![\w.])",
    re.IGNORECASE,
)

#: A parameter expression that is a plain literal, so overwriting it loses
#: nothing. Anything else — `wall * 2`, `body_dia / 3` — is DERIVED, and
#: setting it to a number would silently break the relationship the planner
#: built, which is the opposite of what a parametric edit is for.
_LITERAL_EXPRESSION = re.compile(
    r"^\s*[-+]?\d+(?:\.\d+)?\s*(?:mm|cm|m|in)?\s*$", re.IGNORECASE)

#: Below this, a parameter name is too short to match as a substring of a
#: sentence — a parameter called `h` or `w` would match almost any request.
#: Short names still match as whole words.
_MIN_SUBSTRING_NAME = 3

#: Words that refer to the part AS A WHOLE, so "the whole thing" names no
#: feature and is not an unrecognised qualifier. Everything else after a
#: determiner is treated as naming a specific feature — see `_stray_qualifier`.
WHOLE_PART_WORDS = frozenset({
    "whole", "thing", "part", "design", "model", "object", "piece", "item",
    "overall", "rest", "one", "same", "entire", "it",
})

#: Determiners after which a noun names the feature being talked about. The
#: INDEFINITE articles are deliberately absent and handled separately below:
#: "the mug" refers to the one that is open, "a mug" introduces a new one, and
#: that two-letter difference decides whether this fast path may run at all.
_DETERMINERS = frozenset({"the", "its", "it's", "my", "this", "that"})

#: Verbs that ask for a part to be brought into existence. A request carrying
#: one is a new design however many measurements it also carries, and must
#: never be resolved against the open document's parameters.
NEW_DESIGN_VERBS = frozenset({
    "design", "designs", "create", "creates", "generate", "generates",
    "invent", "produce", "start", "restart", "redo",
})

#: "a bit thicker", "a little taller" — an indefinite article in front of one
#: of these is a hedge, not a new object.
HEDGE_NOUNS = frozenset({"bit", "little", "touch", "tad", "few", "couple",
                         "lot", "bunch", "smidge", "hair"})


@dataclass(frozen=True)
class Edit:
    """One parameter assignment: everything the fast path needs to act."""

    name: str          #: The Fusion user parameter to change, exactly as named
    old: str           #: Its current expression, verbatim, for the transcript
    new: str           #: The expression to set
    why: str           #: One line saying what was read out of the request


@dataclass(frozen=True)
class Refusal:
    """Why the fast path declined. The caller runs the full pipeline."""

    reason: str

    def __bool__(self) -> bool:      # so `if result:` reads as "resolved"
        return False


def normalise(name: str) -> str:
    """A parameter name reduced to letters and digits, lowercased.

    Same normalisation `design_checks._spec_conflict_findings` uses to compare
    a spec dimension with a plan parameter, and for the same reason: the logs
    carry `body_diameter` against `body_dia` and `wall_thickness` against
    `wall`, so separators and case are noise. Deliberately NOT loosened to
    token-subset matching — that module records the false positive it causes.
    """
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", (text or "").lower())


def _name_parts(name: str) -> list[str]:
    """`handle_height` → ['handle', 'height']; `bodyDia` → ['body', 'dia'].

    Both spellings appear in the logs, so camelCase is split as well as
    snake_case — a qualifier the request names out loud has to be findable
    whichever way the planner happened to write it.
    """
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name or "")
    return [c for c in re.split(r"[^a-zA-Z0-9]+", spaced.lower()) if c]


def _measurements(request: str) -> list[tuple[float, str | None]]:
    """Every measurement in the request, as (value, unit-or-None)."""
    out: list[tuple[float, str | None]] = []
    for raw, unit in _MEASUREMENT.findall(request):
        out.append((float(raw), unit.lower() if unit else None))
    return out


def _to_mm(value: float, unit: str | None) -> float | Refusal:
    if unit is None:
        return value
    key = unit.lower()
    if key in UNITS_MM:
        return value * UNITS_MM[key]
    return Refusal(
        f"the measurement is in {unit!r} — this fast path is millimetres and "
        f"centimetres only, so the full pipeline runs instead")


def _literal(expression: str) -> bool:
    return bool(_LITERAL_EXPRESSION.match(expression or ""))


def _candidates(request: str, parameters: list[dict],
                keywords: tuple[str, ...]) -> list[dict]:
    """Parameters this request could plausibly mean, best-first.

    Two ways in, and the order between them is the load-bearing part.

    EXPLICIT beats implied. A request that names `wall` is talking about
    `wall`, whatever comparative it also used, so "make the wall 1 mm thicker"
    resolves on the name and never has to guess between `wall` and
    `wall_thickness`.

    A NAMED QUALIFIER beats the plain name. This is the tier that makes
    compound parameters reachable, and leaving it out was a live bug rather
    than a hypothetical: `handle_height` never appears verbatim in "make the
    handle 5 mm taller", so the explicit pass missed it and the exact pass
    below resolved the request onto `height` — silently editing the body of
    the mug when the user had said "handle". A parameter whose non-keyword
    name components are ALL named in the request is what the request is about.

    An EXACT name match beats a substring one, and is what makes the common
    case resolvable at all: a mug carries `height` and `handle_height`, so
    "make it 20 mm taller" has two keyword candidates and would otherwise
    refuse every time. With no qualifier said out loud, the plainest name —
    the one that IS the keyword rather than one that contains it — is the part
    itself, and the compound is a detail of it.
    """
    params = [p for p in parameters if isinstance(p, dict) and p.get("name")]
    flat = normalise(request)
    tokens = set(_words(request))

    explicit: list[dict] = []
    for p in params:
        name = normalise(p["name"])
        if not name:
            continue
        if name in tokens or (len(name) >= _MIN_SUBSTRING_NAME and name in flat):
            explicit.append(p)
    if explicit:
        # MOST SPECIFIC WINS. `height` is a substring of `handle_height`, so
        # "set handle_height to 70 mm" matched BOTH and refused as ambiguous —
        # a request that names a parameter outright is the least ambiguous
        # input this function ever gets, and it was the one being rejected.
        # A name that contains another is strictly more of the request.
        longest = {normalise(p["name"]) for p in explicit}
        explicit = [p for p in explicit
                    if not any(normalise(p["name"]) != other
                               and normalise(p["name"]) in other
                               for other in longest)]
        return explicit

    if not keywords:
        return []

    matches = [p for p in params
               if any(k in normalise(p["name"]) for k in keywords)]

    qualified = []
    for p in matches:
        quals = [c for c in _name_parts(p["name"])
                 if not any(k in c for k in keywords)]
        if quals and all(q in tokens for q in quals):
            qualified.append(p)
    if qualified:
        return qualified

    exact = [p for p in matches if normalise(p["name"]) in keywords]
    return exact or matches


def _stray_qualifier(request: str, parameters: list[dict],
                     part_names: tuple[str, ...] = ()) -> str | None:
    """A feature the request names that no parameter accounts for.

    "Make the base 3 mm thicker" resolved to `wall` and set it to 6.5 — the
    keyword `thick` matched, `wall` was the plainest name, and the one word in
    the request that said WHICH feature was meant was never consulted. The
    base and the wall are different things (`design_checks._cavity_findings`
    exists precisely to tell them apart), so that is a dimension of the user's
    part silently rewritten on a misread, which is the failure this module's
    docstring calls the dangerous direction.

    So a noun after a determiner has to be accounted for: a parameter name
    component, a dimension word, or a word for the part as a whole. Anything
    else means the request is about a feature the parameter table cannot name,
    and the full pipeline — which can look at the plan — runs instead.
    """
    known = {c for p in parameters if isinstance(p, dict) and p.get("name")
             for c in _name_parts(str(p["name"]))}
    known |= set(COMPARATIVES) | set(ADJECTIVES) | WHOLE_PART_WORDS
    # What the user calls the whole object refers to the whole object, so it is
    # not a feature this table failed to name. Without it "make the mug 20 mm
    # taller" — an ordinary way to say the commonest edit there is — refuses,
    # because nothing in a parameter table is called `mug`. The caller supplies
    # it from the spec and the body names; empty is the honest default, since a
    # module that guessed the part's name from the request would be guessing at
    # exactly the word it is checking.
    known |= {c for n in part_names for c in _name_parts(str(n))}
    # Unit words, because `_words` drops the digits: "the 85 mm body" leaves
    # `the` followed by `mm`, and without this that reads as a feature nobody
    # named and refuses a request that is perfectly clear.
    known |= set(UNITS_MM) | {"in", "inch", "inches", "m"}
    for keywords, _ in COMPARATIVES.values():
        known |= set(keywords)
    for keywords in ADJECTIVES.values():
        known |= set(keywords)

    words = _words(request)
    for prev, word in zip(words, words[1:]):
        if prev not in _DETERMINERS or word in known:
            continue
        # A known component may be a substring either way round: `dia` covers
        # "diameter", and a `handle_arc` parameter covers "handle". Both sides
        # must clear `_MIN_SUBSTRING_NAME`, for the same reason the name match
        # does — and here it was worse than a loose match, it was a hole. The
        # unit word `m` is one character, so `k in word` made EVERY word
        # containing an m known: "the mug", "the mount", "the rim" all passed,
        # and the guard that stops an unrecognised feature resolving onto the
        # wrong parameter quietly stopped covering most of them.
        if any(word == k
               or (len(k) >= _MIN_SUBSTRING_NAME
                   and len(word) >= _MIN_SUBSTRING_NAME
                   and (word in k or k in word))
               for k in known):
            continue
        return word
    return None


def _resolve(candidates: list[dict], what: str) -> dict | Refusal:
    if not candidates:
        return Refusal(f"no user parameter in the design looks like {what} — "
                       f"the full pipeline runs instead")
    if len(candidates) > 1:
        names = ", ".join(sorted(str(c.get("name")) for c in candidates))
        return Refusal(f"{what} could mean any of {names} — ambiguous, so the "
                       f"full pipeline runs instead")
    return candidates[0]


def _current_mm(param: dict) -> float | None:
    value = param.get("value_mm")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _format_mm(value: float) -> str:
    """`95 mm`, `3.5 mm` — the form Fusion's own expressions already use."""
    return f"{round(value, 4):g} mm"


def looks_like_edit(request: str) -> bool:
    """Is this request even shaped like a dimension change?

    THE TRIGGER, and it costs nothing — no model, no Fusion, no file. That is
    the same discipline `research.should_research` follows and for the same
    reason: this runs on every message the user types, including "hello", so
    anything it needs is something chat now needs too.

    It decides two things. Whether to read the Fusion state at all, and
    whether a REFUSAL is worth telling the user about — "design a coffee mug"
    is not a failed edit and saying so on every run would be noise, while
    "make the base 3 mm thicker" is an edit this module could not resolve, and
    that one line is the only way the vocabulary above gets widened against
    the record rather than against a guess.

    Deliberately loose, because `plan_edit` still has the final say and the
    cost of a false positive here is one state read.
    """
    text = (request or "").strip()
    if not text or not _MEASUREMENT.search(text):
        return False
    words = set(_words(text))
    if words & (set(COMPARATIVES) | set(ADJECTIVES) | SCALE_WORDS):
        return True
    return "set" in words and "to" in words


def plan_edit(request: str, parameters: list[dict],
              part_names: tuple[str, ...] = ()) -> Edit | Refusal:
    """Resolve *request* against the design's own parameters, or refuse.

    *parameters* is `state["parameters"]` straight off the bridge: dicts with
    `name`, `expression` and `value_mm`. *part_names* is what the object is
    called — the spec's `part` and the body names — used only to recognise a
    reference to the whole part. No plan, no model.

    Never returns a guess. Everything below refuses on the first sign of
    ambiguity, because the fallback costs an hour and a wrong answer costs the
    user's part with no review stage left to catch it.
    """
    text = (request or "").strip()
    if not text:
        return Refusal("empty request")

    params = [p for p in (parameters or [])
              if isinstance(p, dict) and p.get("name")]
    if not params:
        return Refusal("the design has no user parameters, so there is nothing "
                       "to edit — the full pipeline runs instead")

    words = set(_words(text))

    hit = sorted(words & TOPOLOGY_WORDS)
    if hit:
        return Refusal(f"{hit[0]!r} means the shape changes, not just a "
                       f"dimension — the full pipeline runs instead")

    # A NEW PART IS NOT AN EDIT, and telling the two apart is the single most
    # dangerous judgement in this file. "Make a mug 100 mm tall" carries a
    # measurement and a dimension word and resolves perfectly well against an
    # open mug's `height` — so without this the fast path would silently
    # RESIZE the part the user already had instead of designing the new one
    # they asked for, and report success. The signals are the verb and the
    # article: "the mug" is the one on screen, "a mug" is one that does not
    # exist yet.
    hit = sorted(words & NEW_DESIGN_VERBS)
    if hit:
        return Refusal(f"{hit[0]!r} asks for a new part rather than a change "
                       f"to the open one — the full pipeline runs instead")

    ordered = _words(text)
    for prev, word in zip(ordered, ordered[1:]):
        if prev in {"a", "an"} and word not in HEDGE_NOUNS:
            return Refusal(f"{prev!r} {word!r} introduces something that does "
                           f"not exist yet rather than naming part of the open "
                           f"design — the full pipeline runs instead")

    hit = sorted(words & SCALE_WORDS)
    if hit:
        return Refusal(f"{hit[0]!r} scales the whole part, which is several "
                       f"coupled dimensions rather than one — the full "
                       f"pipeline runs instead")

    if "%" in text or "percent" in words:
        return Refusal("a percentage change is not handled by the fast path — "
                       "the full pipeline runs instead")

    found = _measurements(text)
    if not found:
        return Refusal("no measurement in the request — the full pipeline "
                       "runs instead")
    if len(found) > 1:
        return Refusal(f"{len(found)} measurements in one request — ambiguous, "
                       f"so the full pipeline runs instead")

    amount = _to_mm(*found[0])
    if isinstance(amount, Refusal):
        return amount

    # Relative or absolute? The comparative is the whole signal: "20 mm taller"
    # adds to what is there, "20 mm tall" states the finished size. Both may
    # appear (a request cannot be both), so more than one refuses.
    comparatives = sorted(words & set(COMPARATIVES))
    adjectives = sorted(words & set(ADJECTIVES))
    if len(comparatives) > 1:
        return Refusal(f"more than one dimension named ({', '.join(comparatives)}) "
                       f"— the full pipeline runs instead")

    if comparatives:
        word = comparatives[0]
        keywords, sign = COMPARATIVES[word]
        relative = True
    elif adjectives:
        if len(adjectives) > 1:
            return Refusal(f"more than one dimension named "
                           f"({', '.join(adjectives)}) — the full pipeline "
                           f"runs instead")
        word = adjectives[0]
        keywords, sign = ADJECTIVES[word], +1
        relative = False
    else:
        # No dimension word at all. The parameter can still be named outright
        # ("set wall to 4 mm"), which is the clearest request of the lot.
        word, keywords, sign, relative = "", (), +1, False

    stray = _stray_qualifier(text, params, part_names)
    if stray:
        return Refusal(f"the request is about {stray!r}, which no user "
                       f"parameter names — the full pipeline runs instead")

    resolved = _resolve(_candidates(text, params, keywords),
                        f"{word!r}" if word else "that dimension")
    if isinstance(resolved, Refusal):
        return resolved

    expression = str(resolved.get("expression") or "").strip()
    if expression and not _literal(expression):
        return Refusal(
            f"{resolved['name']} is derived ({expression}) — overwriting it "
            f"with a number would break the relationship the plan built, so "
            f"the full pipeline runs instead")

    if relative:
        current = _current_mm(resolved)
        if current is None:
            return Refusal(f"{resolved['name']} has no readable current value, "
                           f"so a relative change cannot be computed — the "
                           f"full pipeline runs instead")
        target = current + sign * amount
        if target <= 0:
            return Refusal(f"that would take {resolved['name']} to "
                           f"{_format_mm(target)} — the full pipeline runs "
                           f"instead")
        why = (f"read {word!r} as {'+' if sign > 0 else '−'}{_format_mm(amount)} "
               f"on {resolved['name']}")
    else:
        target = amount
        if target <= 0:
            return Refusal("a dimension of zero or less is not a change the "
                           "fast path will make")
        why = (f"read this as setting {resolved['name']} to "
               f"{_format_mm(target)}")

    return Edit(name=str(resolved["name"]),
                old=expression or _format_mm(_current_mm(resolved) or 0.0),
                new=_format_mm(target),
                why=why)


#: The script that applies an `Edit`. Rendered with `edit_script()` rather than
#: formatted at the call site, so the one place that builds it is testable
#: without Fusion — the discipline `llm.FRESH_DOCUMENT_SCRIPT` already follows,
#: and the reason `fusion_selftest.py` can drive the shipped constant instead
#: of a copy that has drifted from it.
#:
#: It sets `expression`, not `value`: an expression is what Fusion stores and
#: what the state exports, and assigning the value silently drops the unit.
EDIT_SCRIPT = '''\
p = design.userParameters.itemByName({name!r})
if p is None:
    raise RuntimeError("no user parameter named {name!r} in this design")
before = p.expression
p.expression = {new!r}
print("set {name!s}: " + str(before) + " -> " + str(p.expression))
'''


def edit_script(edit: Edit) -> str:
    """The Fusion script for *edit*. One assignment; Fusion recomputes."""
    return EDIT_SCRIPT.format(name=edit.name, new=edit.new)


def moved(before: dict | None, after: dict | None) -> bool | None:
    """Did the geometry actually change? None when it cannot be told.

    A parameter that drives nothing is the fast path's silent failure, and it
    is the exact shape CLAUDE.md records for `20260728_180258`: a script that
    runs clean, reports success, and builds nothing. It is a live risk here
    because a logged build added five parameters and then hardcoded every
    millimetre anyway (`20260728_213222`), so a design can carry a `height`
    that no feature consumes.

    Measured on total body volume, which any real dimension change moves and
    which the state already carries. `None` rather than False when either side
    cannot be read — "nothing measured this" must never be reported as
    "nothing happened", the degradation rule `_no_progress_scripts` follows.
    """
    def volume(state):
        bodies = [b for b in ((state or {}).get("bodies") or [])
                  if isinstance(b, dict)]
        if not bodies:
            return None
        total = 0.0
        for b in bodies:
            v = b.get("volume_cm3")
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                return None
            total += float(v)
        return total

    a, b = volume(before), volume(after)
    if a is None or b is None:
        return None
    return abs(a - b) > 1e-6
