"""Torque and force carried through motion links (SIMULATION_DYNAMICS.md 4.2).

No FreeCAD in this file, so the arithmetic is tested on any machine.

A motion link ties two joints at a ratio: q_driven = ratio x q_driver, in each
joint's own unit (deg for a revolute joint, mm for a slider). Virtual work then
gives what the DRIVER must hold for a load on the DRIVEN joint:

    Q_driver = own load + k x Q_driven / efficiency

where Q is a torque (N*m, revolute) or a force (N, slider) and k is the ratio in
SI units (dq_driven / dq_driver, rad or m). A 3:1 reduction has |k| = 1/3. A
leadscrew is the same line with a revolute driver and a slider driven:
k = lead / (2 pi).

Dividing by the efficiency is the DRIVING case: the driver moving the load slowly
against it. A load that back-drives a lossy transmission asks less of the driver;
no back-driving efficiency is taken, so that is not computed.
"""
import math

from . import structural

#: One joint unit in SI: a degree in radians, a millimetre in metres.
SI = {"revolute": math.pi / 180.0, "slider": 0.001}


def stated_efficiency(efficiency, source):
    """What a link record keeps of a stated efficiency: (fields, words).

    `efficiency` is above 0 and at most 1. A value with no source, or one whose
    source has no tag, is KEPT as a `guess`. A value that cannot be an efficiency
    (85, 0, text) is not used, said in words; the link is made either way.
    """
    if efficiency is None:
        if source not in (None, ""):
            return {}, "an efficiency source was given with no efficiency, so nothing is kept"
        return {}, ""
    try:
        value = structural.number(efficiency, "efficiency", positive=True)
        if value > 1.0:
            raise ValueError("`efficiency` is at most 1 (a fraction, not a percentage)")
    except ValueError as exc:
        words = (f"the efficiency {efficiency!r} is NOT USED: {exc}. The link carries "
                 f"torque as if none were stated")
        return {"efficiency_unused": words}, words
    text = " ".join(str(source or "").split())
    tag = text.split(":", 1)[0].strip().lower()
    words = ""
    if tag not in structural.SOURCE_TAGS:
        text = f"guess: {text}" if text else "guess"
        words = (f"the efficiency {value:g} has no tagged source "
                 f"({', '.join(structural.SOURCE_TAGS)}), so it is kept as a guess")
    return {"efficiency": value, "efficiency_source": text}, words


def si_ratio(driver_motion, driven_motion, ratio):
    """dq_driven / dq_driver in SI units (rad or m per rad or m)."""
    return float(ratio) * SI[driven_motion] / SI[driver_motion]


def reflect(own, links):
    """Carry every driven joint's load back to its driver.

    *own* is {joint: its own load (N*m or N)}; *links* is
    [{name, driver, driven, k, efficiency (None when not stated)}].

    Returns {joint: {load, through, downstream, notes}}: `load` is the own load
    plus what comes back through its links, `through` one row per link it
    drives, `downstream` every joint reached through them.
    """
    drives, drivers, seen_pairs, parallel = {}, {}, set(), {}
    for link in links:
        pair = (link["driver"], link["driven"])
        if link["driver"] not in own or link["driven"] not in own:
            continue
        if pair in seen_pairs:
            parallel.setdefault(link["driver"], []).append(link["name"])
            continue
        seen_pairs.add(pair)
        drives.setdefault(link["driver"], []).append(link)
        drivers.setdefault(link["driven"], []).append(link["driver"])
    done = {}

    def solve(name, trail):
        if name in done:
            return done[name]
        load, through, downstream, notes, looped = own[name], [], set(), [], False
        for link in drives.get(name, []):
            child = link["driven"]
            if child in trail + (name,):
                looped = True
                notes.append(f"link {link['name']!r} closes a loop of links, so no load "
                             f"is carried back through it")
                continue
            below = solve(child, trail + (name,))
            eta = link.get("efficiency")
            back = link["k"] * below["load"] / (1.0 if eta is None else eta)
            load += back
            through.append({"link": link["name"], "driven": child, "k": link["k"],
                            "efficiency": eta, "driven_load": below["load"], "load": back})
            downstream |= {child} | below["downstream"]
            notes += [n for n in below["notes"] if n not in notes]
            looped = looped or below["looped"]
            if len(set(drivers[child])) > 1:
                note = (f"{child} is driven by {', '.join(sorted(set(drivers[child])))}: "
                        f"how they share its load is unknown, so each is given ALL of it "
                        f"(an upper bound for each)")
                if note not in notes:
                    notes.append(note)
        notes += [f"link {extra!r} ties the same two joints as another, so only the "
                  f"first is counted" for extra in parallel.get(name, [])]
        result = {"load": load, "own": own[name], "through": through,
                  "downstream": downstream, "notes": notes, "looped": looped}
        done[name] = result
        return result

    return {name: solve(name, ()) for name in own}


def opposed(result):
    """The larger one-signed side of a result whose terms partly cancel and
    that has a lossy link in it, else None. A transmission need not back-drive,
    so the term that cancels may not help."""
    terms = [result["own"]] + [t["load"] for t in result["through"]]
    up = sum(t for t in terms if t > 0)
    down = -sum(t for t in terms if t < 0)
    lossy = any(t["efficiency"] is not None and t["efficiency"] < 1 for t in result["through"])
    if not lossy or min(up, down) < 1e-9:
        return None
    return max(up, down)
