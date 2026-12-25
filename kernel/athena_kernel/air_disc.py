"""A propeller's or a fan's push on the fluid of `flow`, as a disc (docs/sim/links.md).

    discs=[{"ask": {`propeller`'s own arguments}, "at"?, "direction"?, "hand"?, "name"?}]
    discs=[{"at", "direction", "tip_mm", "hub_mm"?, "thrust_n", "torque_nm"?, "hand"?, "source", "name"?}]

THE METHOD. Every ring of the blades takes from the fluid what the fluid does to it, turned round: the
thrust along the axis and the push round it, which is the swirl. Both are spread evenly round the ring,
since what is solved is a flow that stands still, and put on the cells about the disc's plane as a force
on the fluid; each spot's force is shared by the eight cell centres round it in proportion to how near
they are, which keeps the whole force and its moment exactly. No speed is set anywhere: how fast the
fluid goes through, how the wash narrows and what it does to whatever stands in it come out."""
from __future__ import annotations

import math

import numpy as np

from . import structural
from .stress_inputs import NotMeasured, stated
from .thermal_inputs import _entries, _number
from .thermal_more_inputs import direction

KEYS = ("name", "ask", "at", "direction", "hand", "tip_mm", "hub_mm", "thrust_n", "torque_nm", "source")
WORDS = ("a disc pushes the fluid as its blades do on the mean over a turn: no blade passes, no wake off each tip, and its "
         "hub, motor and shroud are only there as bodies; its push is the one stated or solved for a clean stream, not made "
         "anew for the flow it is in here (`discs.through_m_s` against `alone_m_s` says how far those are apart)")
#: Cells across a disc under which its own cells smear it.
LEAST_ACROSS = 12
APART = 0.15


class Disc:
    """`rings`: [(r, width, N along the thrust, N round it)] mm, of all the blades together."""

    def __init__(self, name, at, thrust, spin, rings, hub, tip):
        self.name, self.at = name, np.array(at, float)
        self.thrust, self.spin = (np.array(v, float) / np.linalg.norm(v) for v in (thrust, spin))
        self.rings, self.hub, self.tip = rings, hub, tip
        self.body, self.stream, self.notes, self.figures = None, None, [], {}
        side = np.eye(3)[int(np.abs(self.thrust).argmin())]
        self.first = np.cross(self.thrust, side) / np.linalg.norm(np.cross(self.thrust, side))
        self.second = np.cross(self.spin, self.first)

    def alone(self, density):
        """The mean speed (m/s) its push draws through it in the clean stream it was solved for, by
        momentum theory ring by ring: half of what the fluid gains is there at the disc."""
        r, wide, push = np.array([ring[:3] for ring in self.rings]).T
        area = 2 * math.pi * r * wide
        v = self.stream
        through = (v + np.sqrt(np.maximum(v * v + 2e6 * push / area / density, 0.0))) / 2
        return float(through @ area / area.sum())

    def points(self, cell):
        """(spots mm, N on the fluid at each, mm2 each stands for), no farther apart than half *cell*."""
        at, force, area = [], [], []
        for r, wide, push, round_ in self.rings:
            k = max(1, math.ceil(wide / (0.5 * cell)))
            n = max(16, math.ceil(2 * math.pi * r / (0.5 * cell)))
            a = 2 * math.pi * (np.arange(n) + 0.5) / n
            out = np.cos(a)[:, None] * self.first + np.sin(a)[:, None] * self.second
            ahead = np.cross(self.spin, out)
            for x in r + wide * ((np.arange(k) + 0.5) / k - 0.5):
                at.append(self.at + x * out)
                # what is pushed round goes by its moment, whichever of the ring's radii it stands at
                force.append((-push * self.thrust + round_ * r / x * ahead) / (k * n))
                area.append(np.full(n, 2 * math.pi * x * wide / k / n))
        return np.vstack(at), np.vstack(force), np.concatenate(area)


def _even(row, label, source):
    """A disc of a stated thrust and torque, the same push on every mm2 of it."""
    missing = [k for k in ("at", "direction", "tip_mm", "thrust_n") if row.get(k) is None]
    if missing:
        raise NotMeasured(f"{label} needs `ask` (what `propeller` is to be asked), or at, direction, tip_mm and thrust_n: "
                          f"{missing[0]} is missing")
    src = row.get("source") or source
    figures = {f"{label}.thrust_n": stated(row["thrust_n"], src, f"{label}.thrust_n", "N")}
    if row.get("torque_nm") is not None:
        figures[f"{label}.torque_nm"] = stated(row["torque_nm"], src, f"{label}.torque_nm", "N m")
    thrust = figures[f"{label}.thrust_n"][0]
    torque = 1e3 * figures.get(f"{label}.torque_nm", (0.0,))[0]
    tip = _number(row["tip_mm"], f"{label}.tip_mm")
    hub = _number(row.get("hub_mm") or 0.0, f"{label}.hub_mm")
    if not 0 <= hub < tip:
        raise NotMeasured(f"{label}: hub_mm and tip_mm are RADII, the hub's the smaller")
    edges = np.linspace(hub, tip, 25)
    r, wide = (edges[1:] + edges[:-1]) / 2, np.diff(edges)
    share = r * wide / (r * wide).sum()
    return [(a, b, thrust * s, torque * s / float((share * r).sum())) for a, b, s in zip(r, wide, share)], hub, tip, figures


def _asked(row, label, pose, medium):
    """(rings, hub, tip, `propeller`'s answer, where it stands or None)."""
    from . import lifting, lifting_shape, model
    ask = dict(row["ask"]) if isinstance(row["ask"], dict) else None
    if not ask:
        raise NotMeasured(f"{label}.ask is what `propeller` is to be asked: {{body or blade, rpm, speed_m_s, ...}}")
    if any(isinstance(ask.get(k), (list, tuple)) for k in ("rpm", "speed_m_s")) or ask.get("design") or ask.get("detail"):
        raise NotMeasured(f"{label}.ask takes one point: one rpm (or `drive`) and one speed_m_s")
    if ask.get("mode") == "turbine":
        raise NotMeasured(f"{label}: a turbine as a disc was not checked, so it is not offered")
    if not {"fluid", "at_c"} & set(ask):
        ask["fluid"] = {"name": medium.name, "density_kg_m3": medium.density, "viscosity_pa_s": medium.viscosity,
                        "conductivity_w_mk": medium.k, "cp_j_kgk": medium.cp, "source": "the flow's own fluid"}
    if pose and ask.get("blade") is None:
        ask.setdefault("pose", pose)
    got = lifting.propeller(**{**ask, "detail": True})
    if not got.get("measured"):
        raise NotMeasured(f"{label}: its `propeller`: " + got["summary"].removeprefix("NOT MEASURED: "))
    col = {c: i for i, c in enumerate(got["rings"]["columns"])}
    table = got["rings"]["rows"]
    where, count = None, None
    if ask.get("blade") is not None:
        spec = ask["blade"]
        count = int(spec["count"])
        radii = [float(s["r_mm"]) for s in spec["stations"]]
        hub, tip = float(spec.get("hub_mm") or radii[0]), float(spec.get("tip_mm") or radii[-1])
        hand = spec.get("hand")
    else:
        body = ask.get("body")
        if body is None:
            blades = [o.Label for o in model.bodies() if (model.stamp_of(o, lifting.STAMP) or {}).get("kind") == "blade"]
            body = blades[0] if len(blades) == 1 else None
        if body is None:
            raise NotMeasured(f"{label}.ask needs `body`: which body the propeller is")
        read = lifting_shape.stations(body, kind="blade", mode=ask.get("mode"), posed=lifting._Place(ask.get("pose")).posed(body),
                                      **{k: ask.get(k) for k in ("axis", "centre", "count", "hub_mm", "n")})
        where, hand = read["axis"], read["hand"]
        blade = read["blade"]
        count, hub, tip = int(blade["count"]), float(blade["hub_mm"]), float(blade["tip_mm"])
        where = {**where, "body": body}
    r = np.array([line[col["r_mm"]] for line in table], float)
    middle = np.concatenate([[max(hub, 0.0)], (r[1:] + r[:-1]) / 2, [tip]])
    wide = 2 * np.minimum(r - middle[:-1], middle[1:] - r)
    wide = np.maximum(wide, 0.25 * np.diff(middle))
    rings = [(a, w, count * line[col["axial_n"]], count * line[col["in_plane_n"]]) for a, w, line in zip(r, wide, table)]
    return rings, hub, tip, got, where, hand


def read(rows, source, pose, medium):
    out = []
    for n, row in enumerate(_entries(rows, "discs", KEYS)):
        label = f"discs[{n}]"
        where, got, hand, figures = None, None, None, {}
        if row.get("ask") is not None:
            extra = [k for k in ("tip_mm", "hub_mm", "thrust_n", "torque_nm") if row.get(k) is not None]
            if extra:
                raise NotMeasured(f"{label} has both `ask` and `{extra[0]}`: `propeller` finds that")
            rings, hub, tip, got, where, hand = _asked(row, label, pose, medium)
        else:
            rings, hub, tip, figures = _even(row, label, source)
        hand = str(row.get("hand") or hand or "right").strip().lower()
        if hand not in ("right", "left"):
            raise NotMeasured(f"{label}.hand is \"right\" (it turns by the right-hand rule about the way it pushes) or \"left\"")
        if row.get("at") is None and where is None or row.get("direction") is None and where is None:
            raise NotMeasured(f"{label} needs `at` [x, y, z], its middle, and `direction`, the way its thrust points: the fluid "
                              f"is pushed the other way")
        at = structural.point(row["at"], f"{label}.at") if row.get("at") is not None else where["centre_mm"]
        way = np.array(direction(row["direction"], f"{label}.direction") if row.get("direction") is not None
                       else where["thrust"], float)
        disc = Disc(str(row.get("name") or (where or {}).get("body") or label), at, way, way if hand == "right" else -way,
                    rings, hub, tip)
        disc.figures, disc.body = figures, (where or {}).get("body")
        if got is not None:
            disc.stream = float(row["ask"].get("speed_m_s") or 0.0)
            disc.notes = [f"{disc.name}: {w}" for w in [*got.get("not_held", []), *got.get("warnings", [])]]
            if got.get("not_held"):
                disc.notes.insert(0, f"the `propeller` behind {disc.name} does NOT HOLD at this point: do not trust its push, or "
                                     f"what it does here")
            disc.notes.append(f"{disc.name}: {got['measured_errors']}")
        out.append(disc)
    return out


def rows(discs, solver, lo, cell):
    """(what `discs` answers, warnings): what was put on the fluid, and what went through."""
    out, warnings = [], []
    for disc in discs:
        at, force, area = disc.points(cell)
        put, turn, lost = solver.pushed_by(disc.pushed)
        u = solver.speed_at((at - lo) / 1e3)
        through = float((u @ -disc.thrust) @ area / area.sum())
        row = {"name": disc.name, "at_mm": [round(float(v), 4) for v in disc.at],
               "thrust_n": float(f"{-put @ disc.thrust:.5g}"), "torque_nm": float(f"{turn @ disc.spin:.5g}"),
               "through_m_s": round(through, 4), "power_into_fluid_w": float(f"{(force * u).sum():.4g}"),
               "cells_across": round(2 * disc.tip / cell, 1)}
        if disc.stream is not None:
            alone = disc.alone(solver.case.density)
            row.update(alone_m_s=round(alone, 4), asked_at_m_s=disc.stream)
            if abs(through - alone) > APART * max(abs(alone), 1e-9):
                warnings.append(f"{disc.name}: {through:.3g} m/s goes through it here, {alone:.3g} in the clean stream its blades "
                                f"were solved for: what stands near it, or the stream it is really in, would change its push, and "
                                f"that is not in this answer (`ask.speed_m_s` {disc.stream + through - alone:.3g} is nearer to "
                                f"what it sees)")
        if row["cells_across"] < LEAST_ACROSS:
            warnings.append(f"{disc.name} is {row['cells_across']:g} cells across: its push is smeared over a cell either side "
                            f"of its plane and its rim, so give smaller cells there (`detail`)")
        if lost > 1e-3:
            warnings.append(f"{100 * lost:.2g} % of {disc.name}'s push stands where there is no fluid (in a body, or outside "
                            f"the domain) and is left out")
        warnings += disc.notes
        out.append(row)
    return out, warnings
