"""
acceptance.py — the acceptance list: what "done" has to mean (FRONTIER.md 6.2, MAX-44).

A run used to end "completed" whenever the agent said `done`. The vase of
`20261012_204700` delivered no ribs and ended `completed`, because nothing the
agent said was ever compared with what it had built. This is the comparison.

The agent turns the brief into a short list of items, each one a number a
measurement can settle ("the part is 90-110 mm tall", "two bodies", "the lid
clears the base by at least 0.3 mm"), and declares it with the `accept` tool.
The harness then checks every item against the part, with arithmetic over the
state the kernel exports and, for the three questions that need geometry, the
read-only measurements (`llm.measure`). `done` is refused while an item that
was measured fails, naming the item and its number, unless the agent names the
item it is giving up and why. A run that gives an item up ends `not done`, in
`summary.txt`, the ledger and the UI, and its summary carries every item's
result as the HARNESS measured it, whatever the agent wrote.

THE KINDS ARE ABOUT NO KIND OF PART. A body, a size, a volume, a gap, a wall:
nothing here knows what a case, a vase or a gear is, so a new kind of part
needs nothing added.

TWO HONESTIES. An item that could not be measured (a `stated` item, which is
a judgement, or a measurement the backend does not have) is reported as NOT
MEASURED and never as passed; it does not block `done`, because a check that
could not run is not a check that failed (the project's own D0 rule). And the
list cannot be softened in silence: an item re-declared with different numbers
is reported as REVISED, with what it said before.

No model and no CAD here, like `ledger.py`: the state is an argument and the
measurement a callable the caller passes in, so every case runs in a test.
"""

from __future__ import annotations

import re

#: The most items one design carries. The benchmark's sheets are 4-8; more
#: than this is a list nobody reads, so it is a refusal rather than a trim.
MAX_ITEMS = 12

#: The item the harness adds itself: no BLOCKING finding from `check`. It is
#: the one measured item the agent did not write, so it cannot be left out.
CHECK_ID = "check"

#: A reason shorter than this is not a reason.
MIN_WHY_CHARS = 12

PASS, FAIL, GIVEN_UP, UNMEASURED, UNCHECKED = (
    "pass", "fail", "given_up", "unmeasured", "unchecked")

#: Slack on a compared number, by what it is: the state rounds a size to 0.001
#: mm and a volume to 0.0001 cm3 (0.1 mm3), and a measurement to 0.0001.
_EPS = {"mm": 1.5e-3, "mm3": 0.11, "count": 0.0}

AXES = ("x", "y", "z", "longest", "middle", "shortest")

#: kind -> (what it measures, the fields it takes). `body` is always optional:
#: left out it means the whole part. The text is what the `accept` tool shows.
KINDS: dict[str, str] = {
    "bodies": "how many bodies there are. Fields: count, or min and/or max; "
              "min_volume_mm3 (optional) ignores slivers smaller than that.",
    "size": "one extent of the part's bounding box. Fields: axis (x, y, z, or "
            "longest, middle, shortest), body (optional), then mm with tol_mm "
            "(default 0.5), or min_mm and/or max_mm.",
    "volume": "a body's volume in mm3. Fields: body (optional), min_mm3 "
              "and/or max_mm3.",
    "faces": "how many faces a body has (a feature added shows here). Fields: "
             "body (optional), min and/or max.",
    "through_holes": "how many through-holes the body has. Fields: body "
                     "(optional), count, or min and/or max.",
    "clearance": "the gap between two bodies, measured. Fields: a, b, min_mm "
                 "(and max_mm, optional).",
    "interference": "the volume two bodies share, measured. Fields: a, b, "
                    "max_mm3 (default 0).",
    "wall": "the thinnest wall, sampled by the kernel. Fields: body "
            "(optional), min_mm.",
    "fit": "a part placed with `place_part`, measured against the design: no "
           "overlap with anything. Fields: body (the placed part), "
           "min_engagement_mm (a screw's depth in its hole) and/or "
           "min_clearance_mm (optional).",
    "stated": "a judgement no measurement settles ('looks like a vase'). It "
              "is reported as NOT MEASURED, never as passed. Fields: none.",
}

#: Kinds answered by the kernel's measurements, not by the state.
DEEP = ("clearance", "interference", "wall", "fit")


class Unavailable(Exception):
    """The measurement cannot be made here at all (no kernel, Fusion). The
    item is reported NOT MEASURED, not failed."""


class Result:
    """One item's outcome. `measured` is the number, in words, for the person."""

    __slots__ = ("id", "says", "kind", "status", "measured", "why")

    def __init__(self, id, says, kind, status, measured="", why=""):
        self.id, self.says, self.kind = id, says, kind
        self.status, self.measured, self.why = status, measured, why

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__slots__}


# ─── declaring ──────────────────────────────────────────────────────────────

def _num(value):
    """A finite number from a JSON value, else None (a bool is not one)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        out = float(value)
    except ValueError:
        return None
    return out if out == out and abs(out) != float("inf") else None


def _bounds(raw: dict, lo_key: str, hi_key: str, problems: list, label: str,
            allow_exact: str | None = None):
    """(lo, hi) from min/max keys, or from an exact key. At least one bound."""
    lo, hi = _num(raw.get(lo_key)), _num(raw.get(hi_key))
    for key in (lo_key, hi_key):
        if raw.get(key) is not None and _num(raw.get(key)) is None:
            problems.append(f"{label}: `{key}` must be a number")
    if allow_exact and raw.get(allow_exact) is not None:
        exact = _num(raw.get(allow_exact))
        if exact is None:
            problems.append(f"{label}: `{allow_exact}` must be a number")
        else:
            tol = _num(raw.get("tol_mm")) if raw.get("tol_mm") is not None else 0.5
            if tol is None or tol < 0:
                problems.append(f"{label}: `tol_mm` must be a number, 0 or more")
                tol = 0.5
            lo, hi = exact - tol, exact + tol
    if lo is not None and hi is not None and lo > hi:
        problems.append(f"{label}: the minimum {lo:g} is above the maximum {hi:g}")
    return lo, hi


def normalise_item(raw) -> tuple[dict | None, list[str]]:
    """One declared item as the harness stores it, and what is wrong with it.

    Stored in the form it is checked in (`lo`/`hi` numbers), so the declared
    list and the checked list cannot drift apart.
    """
    if not isinstance(raw, dict):
        return None, ["an item must be an object"]
    problems: list[str] = []
    ident = str(raw.get("id") or "").strip().lower()
    label = f"item `{ident or '?'}`"
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", ident):
        problems.append("every item needs an `id`: lower-case letters, digits, "
                        "- or _, at most 40 characters")
    if ident == CHECK_ID:
        problems.append(f"`{CHECK_ID}` is the harness's own item; pick another id")
    says = " ".join(str(raw.get("says") or "").split())
    if not says:
        problems.append(f"{label}: say in a sentence what it asks for (`says`)")
    kind = str(raw.get("kind") or "").strip().lower()
    if kind not in KINDS:
        problems.append(f"{label}: `kind` must be one of {', '.join(KINDS)}")
        return None, problems
    item: dict = {"id": ident, "says": says[:240], "kind": kind}
    body = raw.get("body")
    if body is not None and not isinstance(body, str):
        problems.append(f"{label}: `body` is a body's name")
    if isinstance(body, str) and body.strip():
        item["body"] = body.strip()

    if kind == "bodies":
        lo, hi = _bounds(raw, "min", "max", problems, label, allow_exact="count")
        if raw.get("count") is not None and _num(raw.get("count")) is not None:
            lo = hi = _num(raw.get("count"))     # a count has no tolerance
        _need_bound(lo, hi, problems, label)
        item.update(lo=lo, hi=hi)
        sliver = _num(raw.get("min_volume_mm3"))
        if sliver:
            item["min_volume_mm3"] = sliver
    elif kind == "size":
        axis = str(raw.get("axis") or "").strip().lower()
        if axis not in AXES:
            problems.append(f"{label}: `axis` must be one of {', '.join(AXES)}")
        lo, hi = _bounds(raw, "min_mm", "max_mm", problems, label, allow_exact="mm")
        _need_bound(lo, hi, problems, label)
        item.update(axis=axis, lo=lo, hi=hi)
    elif kind == "volume":
        lo, hi = _bounds(raw, "min_mm3", "max_mm3", problems, label)
        _need_bound(lo, hi, problems, label)
        item.update(lo=lo, hi=hi)
    elif kind in ("faces", "through_holes"):
        lo, hi = _bounds(raw, "min", "max", problems, label)
        if raw.get("count") is not None and _num(raw.get("count")) is not None:
            lo = hi = _num(raw.get("count"))
        _need_bound(lo, hi, problems, label)
        item.update(lo=lo, hi=hi)
    elif kind in ("clearance", "interference"):
        for key in ("a", "b"):
            if not isinstance(raw.get(key), str) or not raw[key].strip():
                problems.append(f"{label}: `{key}` is a body's name")
            else:
                item[key] = raw[key].strip()
        if kind == "clearance":
            lo, hi = _bounds(raw, "min_mm", "max_mm", problems, label)
            if lo is None:
                problems.append(f"{label}: a clearance needs `min_mm`")
            item.update(lo=lo, hi=hi)
        else:
            top = _num(raw.get("max_mm3")) if raw.get("max_mm3") is not None else 0.0
            if top is None or top < 0:
                problems.append(f"{label}: `max_mm3` is a volume, 0 or more")
                top = 0.0
            item.update(lo=None, hi=top)
    elif kind == "fit":
        if "body" not in item:
            problems.append(f"{label}: a fit is about a placed part: give its `body`")
        for key in ("min_engagement_mm", "min_clearance_mm"):
            if raw.get(key) is not None:
                if _num(raw.get(key)) is None or _num(raw.get(key)) <= 0:
                    problems.append(f"{label}: `{key}` is a length above 0")
                else:
                    item[key] = _num(raw.get(key))
        item.update(lo=None, hi=None)
    elif kind == "wall":
        lo = _num(raw.get("min_mm"))
        if lo is None or lo <= 0:
            problems.append(f"{label}: a wall needs `min_mm`, above 0")
        item.update(lo=lo, hi=None)
    return (None if problems else item), problems


def _need_bound(lo, hi, problems, label) -> None:
    if lo is None and hi is None:
        problems.append(f"{label}: give a number it can be checked against")


def merge(current: list[dict], declared) -> tuple[list[dict] | None, list[str], list[str]]:
    """The list after a declaration: items added, items re-declared by `id`.

    Returns (list, problems, notes). Any problem refuses the whole call and
    leaves the list as it was. An item is never removed here: the only way out
    of an item is to give it up at `done`, where it is reported. A re-declared
    item whose numbers or meaning changed keeps `was` (what it first said) and
    a `revised` count, and the report prints both.
    """
    if not isinstance(declared, list) or not declared:
        return None, ["`items` must be a list of items"], []
    problems: list[str] = []
    fresh: list[dict] = []
    seen: set[str] = set()
    for raw in declared:
        item, bad = normalise_item(raw)
        problems += bad
        if item is not None:
            if item["id"] in seen:
                problems.append(f"item `{item['id']}` is declared twice")
            seen.add(item["id"])
            fresh.append(item)
    out = [dict(i) for i in current]
    by_id = {i["id"]: n for n, i in enumerate(out)}
    notes: list[str] = []
    for item in fresh:
        at = by_id.get(item["id"])
        if at is None:
            out.append(item)
            by_id[item["id"]] = len(out) - 1
            continue
        old = out[at]
        if _signature(old) != _signature(item):
            item["was"] = old.get("was") or describe(old)
            item["revised"] = int(old.get("revised") or 0) + 1
            notes.append(f"`{item['id']}` revised: was {describe(old)}")
        else:
            for key in ("was", "revised"):
                if key in old:
                    item[key] = old[key]
        out[at] = item
    if len(out) > MAX_ITEMS:
        problems.append(f"the list would hold {len(out)} items; the most is "
                        f"{MAX_ITEMS}. Keep the ones that decide whether the "
                        f"part is right")
    return (None if problems else out), problems, notes


def _signature(item: dict) -> tuple:
    return tuple(item.get(k) for k in (
        "kind", "body", "axis", "a", "b", "lo", "hi", "min_volume_mm3",
        "min_engagement_mm", "min_clearance_mm"))


def _fmt(value) -> str:
    return "-" if value is None else f"{value:g}"


def describe(item: dict) -> str:
    """The item's rule as a short phrase with its numbers."""
    kind, lo, hi = item.get("kind"), item.get("lo"), item.get("hi")
    span = (f"{_fmt(lo)}" if lo is not None and lo == hi else
            f"{_fmt(lo)} to {_fmt(hi)}" if lo is not None and hi is not None else
            f"at least {_fmt(lo)}" if lo is not None else f"at most {_fmt(hi)}")
    on = f" of {item['body']}" if item.get("body") else ""
    if kind == "size":
        return f"{item.get('axis')} extent{on}: {span} mm"
    if kind == "volume":
        return f"volume{on}: {span} mm3"
    if kind == "bodies":
        return f"body count: {span}"
    if kind == "faces":
        return f"face count{on}: {span}"
    if kind == "through_holes":
        return f"through-holes{on}: {span}"
    if kind == "clearance":
        return f"clearance {item.get('a')} to {item.get('b')}: {span} mm"
    if kind == "interference":
        return f"overlap {item.get('a')} with {item.get('b')}: {span} mm3"
    if kind == "wall":
        return f"thinnest wall{on}: {span} mm"
    if kind == "fit":
        return (f"fit{on or ' of the placed part'}: no overlap"
                + (f", {item['min_engagement_mm']:g} mm in its hole"
                   if item.get("min_engagement_mm") else "")
                + (f", {item['min_clearance_mm']:g} mm clear"
                   if item.get("min_clearance_mm") else ""))
    return "a judgement"


# ─── checking ───────────────────────────────────────────────────────────────

def _within(value, lo, hi, eps) -> bool:
    return ((lo is None or value >= lo - eps)
            and (hi is None or value <= hi + eps))


def _bodies(state, name):
    """(bodies, problem): the named body, or every measured body."""
    every = [b for b in ((state or {}).get("bodies") or [])
             if isinstance(b, dict) and not b.get("error")]
    if not name:
        return every, ""
    hit = [b for b in every if b.get("name") == name]
    if not hit:
        known = ", ".join(b.get("name", "?") for b in every) or "none"
        return [], f"there is no body named {name!r} (bodies: {known})"
    return hit, ""


def _extents(bodies):
    lows, highs = [], []
    for b in bodies:
        box = b.get("bounding_box_mm") or {}
        if box.get("min") and box.get("max"):
            lows.append(box["min"])
            highs.append(box["max"])
    if not lows:
        return None
    return [max(h[i] for h in highs) - min(lo[i] for lo in lows) for i in range(3)]


def _state_item(item, state) -> Result:
    kind, lo, hi = item["kind"], item.get("lo"), item.get("hi")
    out = lambda status, measured: Result(  # noqa: E731
        item["id"], item["says"], kind, status, measured)
    bodies, problem = _bodies(state, item.get("body"))
    if problem:
        return out(FAIL, problem)
    if kind == "bodies":
        n = len([b for b in bodies
                 if (b.get("volume_cm3") or 0) * 1000 >= item.get("min_volume_mm3", 0)])
        return out(PASS if _within(n, lo, hi, 0) else FAIL, f"{n} bod{'y' if n == 1 else 'ies'}")
    if not bodies:
        return out(FAIL, "nothing is built yet")
    if kind == "size":
        ext = _extents(bodies)
        if ext is None:
            return out(UNMEASURED, "no bounding box in the state")
        axis = item["axis"]
        value = (ext["xyz".index(axis)] if axis in "xyz" else
                 sorted(ext, reverse=True)["longest middle shortest".split().index(axis)])
        return out(PASS if _within(value, lo, hi, _EPS["mm"]) else FAIL,
                   f"{value:.3f} mm")
    if kind == "volume":
        value = sum((b.get("volume_cm3") or 0) for b in bodies) * 1000
        return out(PASS if _within(value, lo, hi, _EPS["mm3"]) else FAIL,
                   f"{value:.1f} mm3")
    if kind == "faces":
        n = sum(int(b.get("face_count") or 0) for b in bodies)
        return out(PASS if _within(n, lo, hi, 0) else FAIL, f"{n} faces")
    if kind == "through_holes":
        known = [b.get("through_holes") for b in bodies]
        if any(not isinstance(k, int) for k in known):
            return out(UNMEASURED, "the state does not count holes here")
        n = sum(known)
        return out(PASS if _within(n, lo, hi, 0) else FAIL,
                   f"{n} through-hole{'' if n == 1 else 's'}")
    return out(UNMEASURED, "")


def _deep_item(item, state, measure) -> Result:
    kind = item["kind"]
    out = lambda status, measured: Result(  # noqa: E731
        item["id"], item["says"], kind, status, measured)
    if measure is None:
        return out(UNCHECKED, "measured when you call `check` or `done`")
    names = [n for n in (item.get("a"), item.get("b"), item.get("body")) if n]
    for name in names:
        _, problem = _bodies(state, name)
        if problem:
            return out(FAIL, problem)
    try:
        if kind == "clearance":
            got = measure("clearance", a=item["a"], b=item["b"])
            if got.get("verdict") != "clear":
                gap = 0.0
                text = f"{item['a']} and {item['b']} {got.get('verdict', 'touch')}"
            else:
                gap = float(got["gap_mm"])
                text = f"gap {gap:.3f} mm"
            return out(PASS if _within(gap, item.get("lo"), item.get("hi"),
                                       _EPS["mm"]) else FAIL, text)
        if kind == "interference":
            got = measure("interference", a=item["a"], b=item["b"])
            vol = float(got.get("total_volume_mm3", got.get("volume_mm3", 0.0)) or 0.0)
            return out(PASS if vol <= item["hi"] + _EPS["mm3"] else FAIL,
                       f"{vol:.3f} mm3 shared")
        if kind == "fit":
            got = measure("fit", body=item["body"],
                          **{k: item[k] for k in ("min_engagement_mm", "min_clearance_mm")
                             if item.get(k)})
            return out(PASS if got.get("fits") else FAIL, str(got.get("summary", "")))
        args = {"body": item["body"]} if item.get("body") else {}
        got = measure("wall_thickness", **args)
        thin = got.get("min_mm")
        if thin is None:
            return out(UNMEASURED, "the kernel found no wall to measure")
        note = "" if got.get("complete", True) else " (cut short by its time limit)"
        return out(PASS if thin >= item["lo"] - _EPS["mm"] else FAIL,
                   f"thinnest wall {float(thin):.3f} mm{note}")
    except Unavailable as exc:
        return out(UNMEASURED, str(exc) or "cannot be measured here")
    except Exception as exc:    # noqa: BLE001 — the kernel's refusal is the result
        return out(FAIL, f"could not be measured: {exc}")


def evaluate(items: list[dict], state, *, measure=None,
             blocking: list[str] | None = None) -> list[Result]:
    """Every item against the part as it stands. Never raises.

    *measure* is `llm.measure`-shaped (`measure(query, **args)`); without it
    the three geometric kinds read UNCHECKED, which is the cheap pass run after
    every operation. *blocking* is the text of each BLOCKING finding `check`
    has now (None leaves the harness's own item out).
    """
    results: list[Result] = []
    if blocking is not None:
        results.append(Result(
            CHECK_ID, "no blocking finding from `check`", "check",
            FAIL if blocking else PASS,
            f"{len(blocking)} blocking: " + "; ".join(t[:140] for t in blocking[:3])
            if blocking else "none"))
    for item in items:
        if item["kind"] == "stated":
            results.append(Result(item["id"], item["says"], "stated", UNMEASURED,
                                  "a judgement; nothing measured it"))
        elif item["kind"] in DEEP:
            results.append(_deep_item(item, state, measure))
        else:
            results.append(_state_item(item, state))
    return results


# ─── gating and reporting ───────────────────────────────────────────────────

def parse_give_up(raw) -> tuple[list[dict], list[str]]:
    """`done`'s give_up as [{id, why}], and what is wrong with it."""
    if raw in (None, [], ""):
        return [], []
    if not isinstance(raw, list):
        return [], ["`give_up` is a list of {id, why}"]
    out, problems = [], []
    for entry in raw:
        ident = str((entry or {}).get("id") or "").strip().lower() \
            if isinstance(entry, dict) else ""
        why = " ".join(str((entry or {}).get("why") or "").split()) \
            if isinstance(entry, dict) else ""
        if not ident:
            problems.append("a give_up entry needs the item's `id`")
        elif len(why) < MIN_WHY_CHARS:
            problems.append(f"giving up `{ident}` needs a reason (`why`), in a "
                            f"sentence the person can read")
        else:
            out.append({"id": ident, "why": why})
    return out, problems


def settle(results: list[Result], give_up: list[dict]) -> list[Result]:
    """The results with a failing item that was given up marked GIVEN_UP."""
    why = {g["id"]: g["why"] for g in give_up}
    out = []
    for r in results:
        if r.status == FAIL and r.id in why:
            r = Result(r.id, r.says, r.kind, GIVEN_UP, r.measured, why[r.id])
        out.append(r)
    return out


def refusal(results: list[Result], give_up: list[dict]) -> str:
    """Why `done` is refused, or '' when it may end the run."""
    known = {r.id for r in results}
    lines = [f"`{g['id']}` is not an item on the list" for g in give_up
             if g["id"] not in known]
    failing = [r for r in results if r.status == FAIL
               and r.id not in {g["id"] for g in give_up}]
    if not lines and not failing:
        return ""
    head = "`done` REFUSED. "
    if failing:
        head += (f"{len(failing)} measured item(s) fail:\n"
                 + "\n".join(f"  FAIL {r.id}: {r.says} - measured {r.measured}"
                             for r in failing)
                 + "\nFix the part and call `done` again. If an item cannot be "
                   "met, name it in `give_up` with the reason; the run then "
                   "ends as not done and says so.")
    if lines:
        head += ("\n" if failing else "") + "; ".join(lines) + "."
    return head


def tally(results: list[Result]) -> dict:
    count = lambda s: sum(1 for r in results if r.status == s)  # noqa: E731
    return {"items": len(results), "passed": count(PASS), "failed": count(FAIL),
            "given_up": count(GIVEN_UP), "unmeasured": count(UNMEASURED)}


def ended_word(results: list[Result], *, finished: bool, built: bool) -> str:
    """How the run ended, for `summary.txt`, the ledger and the UI."""
    t = tally(results)
    if built and not finished:
        return "not done (stopped without `done`)"
    if t["given_up"] or t["failed"]:
        n = t["given_up"] + t["failed"]
        return f"not done ({n} acceptance item{'' if n == 1 else 's'} not met)"
    return "completed"


_MARK = {PASS: "PASS", FAIL: "FAIL", GIVEN_UP: "GIVEN UP", UNMEASURED: "NOT MEASURED",
         UNCHECKED: "NOT CHECKED"}


def report(items: list[dict], results: list[Result]) -> str:
    """The block appended to a run's summary: each item, as the harness found it."""
    if not results or (not items and all(
            r.id == CHECK_ID and r.status == PASS for r in results)):
        return ""            # nothing was declared and nothing is open
    t = tally(results)
    bits = [f"{t['passed']} passed"]
    for key, word in (("failed", "failed"), ("given_up", "given up"),
                      ("unmeasured", "not measured")):
        if t[key]:
            bits.append(f"{t[key]} {word}")
    by_id = {i["id"]: i for i in items}
    # Markdown: the app draws the summary as a list, and a model reads one
    # just as well as it read the indented lines.
    lines = [f"**ACCEPTANCE** ({t['items']} item{'' if t['items'] == 1 else 's'}): "
             + ", ".join(bits), ""]
    for r in results:
        line = f"- {_MARK[r.status]} {r.id}: {r.says}"
        if r.measured:
            line += f" - {r.measured}"
        if r.status == GIVEN_UP:
            line += f" - given up: {r.why}"
        item = by_id.get(r.id) or {}
        if item.get("revised"):
            line += (f" [REVISED {item['revised']}x; first asked: "
                     f"{item.get('was', '?')}]")
        lines.append(line)
    return "\n".join(lines)


def digest(results: list[Result]) -> str:
    """One line after every operation: how many pass and which do not."""
    if not results:
        return ""
    t = tally(results)
    line = f"Acceptance: {t['passed']}/{t['items']} pass"
    bad = [r for r in results if r.status == FAIL]
    if bad:
        line += "; failing: " + ", ".join(f"{r.id} ({r.measured})" for r in bad[:4])
    other = [r.id for r in results if r.status in (UNCHECKED, UNMEASURED)]
    if other:
        line += "; not measured yet: " + ", ".join(other[:6])
    return line
