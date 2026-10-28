"""Postconditions for a script: what it said it would do, checked, or undone.

A free-form script bypasses every per-operation guard in `ops.py`, and the
kernel's silent failures are measured facts: an impossible shell returns the
solid unchanged, an oversize fillet returns an invalid one (CAD_BACKEND.md
section 9). So a script can be run with `expect`, a statement of the change it
is making, and after it runs the kernel compares the design before and after.
A violated postcondition aborts the SAME transaction the script ran in, so the
design is exactly as it was, and the refusal carries the numbers.

THE PRINCIPLE IS A FRAME, NOT A LIST. The agent declares the change it means to
make (the direction the volume moves, how many bodies there are afterwards, the
size a body ends at); everything it did NOT declare must stay as it was:

    valid       every body the script touched is a valid solid          always
    volume      moved in the declared direction, by the declared amount  declared
    bodies      the declared count                                       else unchanged
    lumps       no touched body has more disjoint pieces than before    else unchanged
    openings    through-holes of touched bodies, added / lost / same     else same
    bbox        a body's extents inside the declared ranges              declared

So a hole the script was not supposed to close, or a body it was not supposed to
leave in two halves, is a refusal naming the body and both numbers.

This file is ARITHMETIC OVER DICTS and imports nothing of FreeCAD: `server.py`
builds the snapshots from the document and this decides. A snapshot is

    {body name: {"volume": mm3, "valid": bool, "lumps": int | None,
                 "holes": int | None, "bbox": [x0, y0, z0, x1, y1, z1],
                 "key": anything that is equal exactly when the body is}}
"""

VOLUME_CHANGES = ("increase", "decrease", "same", "any")
OPENING_CHANGES = ("same", "added", "lost", "any")

#: A volume that moved by no more than this (mm3) plus this fraction of what it
#: was has not moved. A pure move or rename reads the same volume to the digit;
#: the slack covers a fillet's last decimal, not a real change.
SAME_ABS_MM3 = 0.05
SAME_FRACTION = 1e-5
#: An extent inside its range by this much (mm) is inside: the state rounds.
EXTENT_SLACK_MM = 2e-3


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if value == value and abs(value) != float("inf") else None


def _range(value, label, problems):
    """[lo, hi] with either end null, from a list of two."""
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        problems.append(f"{label} must be [min, max] (either may be null)")
        return None
    lo = None if value[0] is None else _num(value[0])
    hi = None if value[1] is None else _num(value[1])
    if (value[0] is not None and lo is None) or (value[1] is not None and hi is None):
        problems.append(f"{label} must hold numbers")
        return None
    if lo is None and hi is None:
        problems.append(f"{label} needs a number at one end")
        return None
    if lo is not None and hi is not None and lo > hi:
        problems.append(f"{label}: the minimum is above the maximum")
        return None
    return [lo, hi]


def parse(expect):
    """(normalised expect, problems). Problems are sentences for the agent."""
    if not isinstance(expect, dict):
        return None, ["`expect` must be an object"]
    known = {"volume", "bodies", "bbox", "lumps", "openings"}
    problems = [f"`expect.{k}` is not a postcondition (use {', '.join(sorted(known))})"
                for k in expect if k not in known]
    out: dict = {}

    if "volume" in expect:
        v = expect["volume"]
        v = {"change": v} if isinstance(v, str) else v
        if not isinstance(v, dict) or v.get("change") not in VOLUME_CHANGES:
            problems.append("`expect.volume` must be one of "
                            + ", ".join(VOLUME_CHANGES)
                            + ' or {"change": ..., "body": ..., "min_delta_mm3": ..., ...}')
        else:
            norm = {"change": v["change"]}
            if v.get("body") is not None:
                norm["body"] = str(v["body"])
            for key in ("min_delta_mm3", "max_delta_mm3", "min_mm3", "max_mm3"):
                if v.get(key) is not None:
                    n = _num(v[key])
                    if n is None:
                        problems.append(f"`expect.volume.{key}` must be a number")
                    else:
                        norm[key] = n
            out["volume"] = norm

    if "bodies" in expect:
        b = expect["bodies"]
        b = {"count": b} if isinstance(b, int) and not isinstance(b, bool) else b
        if not isinstance(b, dict) or not any(k in b for k in ("count", "delta", "min", "max")):
            problems.append("`expect.bodies` is a count, or {count | delta | min/max}")
        else:
            norm = {}
            for key in ("count", "delta", "min", "max"):
                if key in b:
                    n = _num(b[key])
                    if n is None or n != int(n):
                        problems.append(f"`expect.bodies.{key}` must be a whole number")
                    else:
                        norm[key] = int(n)
            out["bodies"] = norm

    if "bbox" in expect:
        items = expect["bbox"] if isinstance(expect["bbox"], list) else [expect["bbox"]]
        norm = []
        for item in items:
            if not isinstance(item, dict) or not item.get("body"):
                problems.append("each `expect.bbox` entry names a `body` and gives "
                                "x, y and/or z as [min, max] extents in mm")
                continue
            entry = {"body": str(item["body"])}
            for axis in "xyz":
                if item.get(axis) is not None:
                    r = _range(item[axis], f"`expect.bbox.{axis}`", problems)
                    if r:
                        entry[axis] = r
            if len(entry) == 1:
                problems.append(f"`expect.bbox` for {entry['body']!r} gives no extent")
            norm.append(entry)
        out["bbox"] = norm

    if "lumps" in expect:
        lm = expect["lumps"]
        lm = {"count": lm} if isinstance(lm, int) and not isinstance(lm, bool) else lm
        if not isinstance(lm, dict) or _num(lm.get("count")) is None \
                or lm["count"] != int(lm["count"]) or lm["count"] < 1:
            problems.append("`expect.lumps` is {count: pieces, body: name}")
        else:
            out["lumps"] = {"count": int(lm["count"]),
                            **({"body": str(lm["body"])} if lm.get("body") else {})}

    if "openings" in expect:
        op = expect["openings"]
        op = {"change": op} if isinstance(op, str) else op
        if not isinstance(op, dict) or op.get("change") not in OPENING_CHANGES:
            problems.append("`expect.openings` must be one of "
                            + ", ".join(OPENING_CHANGES))
        else:
            out["openings"] = {"change": op["change"],
                               **({"body": str(op["body"])} if op.get("body") else {})}

    return (None if problems else out), problems


def _same(delta, before):
    return abs(delta) <= SAME_ABS_MM3 + SAME_FRACTION * abs(before)


def changed(before: dict, after: dict) -> list[str]:
    """The bodies the script touched: new ones, and ones whose key moved."""
    return [n for n, snap in after.items()
            if n not in before or before[n].get("key") != snap.get("key")]


def extents(snap) -> list[float]:
    b = snap["bbox"]
    return [b[3] - b[0], b[4] - b[1], b[5] - b[2]]


def verify(before: dict, after: dict, expect: dict) -> tuple[list[str], dict]:
    """(violations, measured). *expect* is `parse`'s output. Violations are
    sentences with the numbers; empty means every postcondition held.

    *measured* is what was found, for the reply either way.
    """
    expect = expect or {}
    touched = changed(before, after)
    gone = [n for n in before if n not in after]
    bad: list[str] = []

    # valid: always. A body that was already invalid and was not touched is not
    # the script's doing; a touched one that is invalid is.
    for name in touched:
        snap = after[name]
        if not snap.get("valid") or snap["volume"] <= 0:
            bad.append(f"valid: {name!r} is not a valid solid after the script "
                       f"(volume {snap['volume']:.3f} mm3"
                       + (f", {snap['lumps']} pieces" if snap.get("lumps") is not None else "")
                       + ")")

    # volume: the design's total, or one body's
    v_before = sum(s["volume"] for s in before.values())
    v_after = sum(s["volume"] for s in after.values())
    vol = expect.get("volume")
    measured = {"volume_mm3": {"before": round(v_before, 3), "after": round(v_after, 3)},
                "bodies": {"before": sorted(before), "after": sorted(after)}}
    if vol:
        body = vol.get("body")
        if body and body not in after:
            bad.append(f"volume: there is no body {body!r} after the script "
                       f"(bodies: {', '.join(sorted(after)) or 'none'})")
        else:
            vb = before[body]["volume"] if body in before else (0.0 if body else v_before)
            va = after[body]["volume"] if body else v_after
            delta = va - vb
            label = f"{body!r}" if body else "the design"
            measured["volume_mm3"] = {"before": round(vb, 3), "after": round(va, 3),
                                      "delta": round(delta, 3)}
            change = vol["change"]
            if change == "increase" and (delta <= 0 or _same(delta, vb)):
                bad.append(f"volume: declared an increase, {label} measured "
                           f"{delta:+.3f} mm3 ({vb:.3f} -> {va:.3f})")
            elif change == "decrease" and (delta >= 0 or _same(delta, vb)):
                bad.append(f"volume: declared a decrease, {label} measured "
                           f"{delta:+.3f} mm3 ({vb:.3f} -> {va:.3f})")
            elif change == "same" and not _same(delta, vb):
                bad.append(f"volume: declared no change, {label} measured "
                           f"{delta:+.3f} mm3 ({vb:.3f} -> {va:.3f})")
            for key, ok, word in (
                    ("min_delta_mm3", lambda d, k: d >= k - SAME_ABS_MM3, "less than"),
                    ("max_delta_mm3", lambda d, k: d <= k + SAME_ABS_MM3, "more than")):
                if key in vol and not ok(delta, vol[key]):
                    bad.append(f"volume: {label} changed by {delta:+.3f} mm3, "
                               f"{word} the declared {key.split('_')[0]} "
                               f"{vol[key]:+g}")
            for key, ok, word in (
                    ("min_mm3", lambda a, k: a >= k - SAME_ABS_MM3, "below"),
                    ("max_mm3", lambda a, k: a <= k + SAME_ABS_MM3, "above")):
                if key in vol and not ok(va, vol[key]):
                    bad.append(f"volume: {label} ends at {va:.3f} mm3, {word} "
                               f"the declared {key.split('_')[0]} {vol[key]:g}")

    # bodies: the declared count, else the same number as before
    n_before, n_after = len(before), len(after)
    want = expect.get("bodies")
    if want:
        if "count" in want and n_after != want["count"]:
            bad.append(f"bodies: declared {want['count']}, found {n_after} "
                       f"({', '.join(sorted(after)) or 'none'})")
        if "delta" in want and n_after - n_before != want["delta"]:
            bad.append(f"bodies: declared {want['delta']:+d}, found "
                       f"{n_after - n_before:+d} ({n_before} -> {n_after})")
        if "min" in want and n_after < want["min"]:
            bad.append(f"bodies: declared at least {want['min']}, found {n_after}")
        if "max" in want and n_after > want["max"]:
            bad.append(f"bodies: declared at most {want['max']}, found {n_after}")
    elif n_after != n_before:
        bad.append(f"bodies: the script was not declared to change the body count, "
                   f"but it went from {n_before} to {n_after} "
                   f"(gone: {', '.join(gone) or 'none'}; new: "
                   f"{', '.join(n for n in after if n not in before) or 'none'}). "
                   f"Declare `bodies` if that is intended")

    # lumps: no touched body falls into more pieces than it had
    lm = expect.get("lumps")
    for name in touched:
        snap = after[name]
        if snap.get("lumps") is None:
            continue
        if lm and (lm.get("body") in (None, name)):
            if snap["lumps"] != lm["count"]:
                bad.append(f"lumps: {name!r} declared {lm['count']} piece(s), "
                           f"found {snap['lumps']}")
        elif name in before and before[name].get("lumps") is not None:
            if snap["lumps"] > before[name]["lumps"]:
                bad.append(f"lumps: {name!r} went from {before[name]['lumps']} to "
                           f"{snap['lumps']} disjoint pieces. Declare `lumps` if "
                           f"that is intended")
        elif name not in before and snap["lumps"] > 1:
            bad.append(f"lumps: the new body {name!r} is {snap['lumps']} disjoint "
                       f"pieces. Declare `lumps` if that is intended")

    # openings: through-holes of the bodies the script touched
    op = expect.get("openings") or {"change": "same"}
    if op["change"] != "any":
        for name in touched:
            if name not in before or op.get("body") not in (None, name):
                continue
            h0, h1 = before[name].get("holes"), after[name].get("holes")
            if h0 is None or h1 is None:
                continue
            word = ("lost" if h1 < h0 else "added" if h1 > h0 else "same")
            if word != op["change"]:
                bad.append(f"openings: {name!r} through-holes went {h0} -> {h1} "
                           f"({word}), declared {op['change']}"
                           + ("" if "openings" in expect else
                              ". Declare `openings` if that is intended"))
    measured["holes"] = {n: {"before": before.get(n, {}).get("holes"),
                             "after": after[n].get("holes")} for n in touched}

    # bbox: extents of a named body
    for entry in expect.get("bbox") or []:
        name = entry["body"]
        if name not in after:
            bad.append(f"bbox: there is no body {name!r} after the script")
            continue
        ext = extents(after[name])
        measured.setdefault("extents_mm", {})[name] = [round(e, 3) for e in ext]
        for axis, e in zip("xyz", ext):
            if axis not in entry:
                continue
            lo, hi = entry[axis]
            if (lo is not None and e < lo - EXTENT_SLACK_MM) or \
                    (hi is not None and e > hi + EXTENT_SLACK_MM):
                bad.append(f"bbox: {name!r} {axis} extent is {e:.3f} mm, declared "
                           f"{'-' if lo is None else f'{lo:g}'} to "
                           f"{'-' if hi is None else f'{hi:g}'}")
    return bad, measured
