"""What the design page draws of the last `wing` analysis: the strips' lift as arrows.

`keep` holds what the solver found for each strip, in the design's axes; `view`
turns it into arrows. What the solver says does not hold (`not_held`) is not
drawn as a lift: its strips are short marks of one length, red where one is past
its section's highest lift. That highest lift reads high (`upper_bounds`), so a
colour says a strip is at least that near the stall, and the caption says so."""
import math

#: A strip within this of its section's highest lift (by the solver's margin) is past it.
PAST = 0.005
#: Arrows drawn at most; past it every k-th strip is drawn.
MOST = 160


def keep(out, strips, frame, stream, place=None, turned=None, bodies=None):
    """Keep the analysis just solved, to be drawn. Never fails it."""
    try:
        from . import kept_results, model
        labels = [o.Label for o in model.bodies()]
        names = list(bodies or [])
        for t in (turned or {}).values():
            names += list(t.rows)
        moves = {}
        for name in labels if place is not None else []:
            m = place.moved(name).toMatrix()
            row = [float(v) for v in m.A]
            if any(abs(v - (i % 5 == 0)) > 1e-9 for i, v in enumerate(row)):
                moves[name] = row
        # stated surfaces are of no body: any change to the design drops the picture
        kept_results.keep("wing", names or labels, solid=names, moves=moves,
                          strips=[dict(s) for s in strips],
                          frame=[[float(v) for v in r] for r in frame], stream=[float(v) for v in stream],
                          **{k: out.get(k) for k in ("alpha_deg", "speed_m_s", "lift_n", "side_force_n")},
                          not_held=list(out.get("not_held") or []))
    except Exception:
        pass


def _world(frame, v):
    """`frame`'s rows are the flow's axes in the design's."""
    return [sum(frame[k][i] * v[k] for k in range(3)) for i in range(3)]


def _words(got):
    at = f"at {got['alpha_deg']:.3g}°"
    why = got["not_held"]
    if why:
        text = " ".join(why).lower()
        cause = ("stalled" if "stalled" in text else "the flow boils" if "cavitation" in text
                 else "not converged" if "converged" in text else "outside the solved sections")
        return f"Wing {at}: {cause}, so the lift is not shown"
    lift, side = got["lift_n"], got.get("side_force_n") or 0.0
    if abs(side) > abs(lift):
        return f"Side force {side:.3g} N {at}"
    held = lift / 9.81
    weight = f"{held:.2g} kg" if held >= 1 else f"{float(f'{1000 * held:.2g}'):g} g"
    return f"Lift {lift:.3g} N {at}" + (f": enough to hold up {weight}" if lift > 0 else "")


def _keys(got, coloured):
    speed = got.get("speed_m_s")
    wind = [{"label": f"Flying at {speed:.3g} m/s"}] if speed else []
    if got["not_held"]:
        return wind + [{"colours": ["#8b939c"], "label": "Where the sections are"},
                       {"colours": ["#cc2029"], "label": "Past its highest lift"}]
    return wind + [{"colours": ["#2b7fd4"], "label": "Taller arrow: more lift there"}] + (
        [{"colours": ["#2b7fd4", "#e8a030", "#cc2029"],
          "label": "Redder is nearer the stall, which may come sooner than shown"}]
        if coloured else [{"label": "Stall not checked"}])


def view(got):
    frame, stream = got["frame"], got["stream"]
    holds = not got["not_held"]
    converged = not any(w.startswith(("NOT CONVERGED", "CAVITATION")) for w in got["not_held"])
    arrows, coloured, whole = [], False, {}
    rows = got["strips"]
    for r in rows[::max(1, math.ceil(len(rows) / MOST))]:
        force = _world(frame, r["force_n"])
        along = sum(f * s for f, s in zip(force, stream))
        across = [f - along * s for f, s in zip(force, stream)]     # lift: square to the stream
        size = math.sqrt(sum(v * v for v in across))
        if size < 1e-12:
            continue
        top, margin = r.get("cl_max"), r.get("margin")
        near = None if not top or margin is None else max(0.0, min(1.0, 1 - margin / abs(top)))
        past = converged and margin is not None and margin <= PAST
        coloured = coloured or near is not None
        up = whole.setdefault(r["surface"], [0.0, 0.0, 0.0])
        sign = 1.0
        if not holds:       # a mark is no lift, up or down: all of one surface's point one way
            sign = -1.0 if sum(a * b for a, b in zip(across, up)) < 0 else 1.0
            whole[r["surface"]] = [u + sign * a for u, a in zip(up, across)]
        arrows.append({"surface": str(r["surface"]), "at": [round(v, 3) for v in _world(frame, r["at_mm"])],
                       "dir": [round(sign * v / size, 5) for v in across],
                       "chord": r["chord_mm"],
                       # lift per length of span, so a narrow strip does not read as a weak one
                       "load": round(size / r["width_mm"], 8) if holds else None,
                       "near": round(near, 3) if holds and near is not None else None,
                       "past": bool(past and not holds)})
    return {"words": _words(got), "keys": _keys(got, coloured), "arrows": arrows, "stream": [round(v, 5) for v in stream],
            "solid": got["solid"], "moves": got["moves"], "holds": holds}
