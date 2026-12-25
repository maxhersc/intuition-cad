"""The lift solvers' air on a body that bends in it (docs/sim/links.md): the load
{"from": "wing" | "propeller", "ask": {that query's own arguments}, "follow"?} of `stress`.

THE LOAD. The sections are read off the body, the lift solver is asked with them, and what it answers
strip by strip (or ring by ring, on every blade) is laid on the skin. A wing's strip has its lift and its
twist from the lattice and is spread round the section by the pressures a panel method gives that section
at that lift, so the nose carries what the nose carries; a blade's ring is laid by `load_spread`.

FOLLOWING IT. With `follow` the body's own bending is put back into the sections: at each one the mesh's
nodes around it are fitted with the rigid motion nearest theirs, which moves the section and turns it. The
air is solved again on that, and the body again under that air, until they agree. The share r of a bending
that its own air gives back as more bending is found on the way: under 1 it settles, at 1 or more it grows
without end, which is DIVERGENCE and is said as a finding. In a wing below its stall r goes with the
stream's pressure, so it also tells about where divergence begins: at the speed times r^-1/2."""
from __future__ import annotations

import math

import numpy as np

from . import lifting, lifting_shape, load_spread, model, structural, surface_map
from .lifting_build import place, place_blade
from .stress_inputs import NotMeasured
from .wing_solver import LeastPressure

PASSES, WITHIN = 12, 0.01
STEPS = 12                      # stations read along a half span or a blade, for its bending
WORDS = {
    "wing": "the air's load is the lattice's, strip by strip, spread round each section as a flow without friction presses "
            "it at that lift: the lift, twist and total are the solver's, the drag is laid evenly",
    "propeller": "the fluid's load is laid ring by ring on every blade with its force and twist kept; how the blade's skin is "
                 "pressed is not. The pull of the rotor's own mass as it turns is NOT in it, nor how that pull stiffens the "
                 "blades: at speed it is often the larger load"}
FOLLOW = ("the air follows the bending: each section moves and turns as the body does there, and keeps its shape; the body "
          "itself is linear, so a bend past about a tenth of its length is outside this")


def parse(value, label):
    """The stated load, checked: {kind, ask, follow (passes) or None, within}."""
    kind = str(value.get("from")).strip().lower()
    if set(value) - {"from", "ask", "follow"}:
        raise NotMeasured(f"{label} is {{\"from\": \"{kind}\", \"ask\": {{...}}, \"follow\"?}}")
    ask = value.get("ask")
    if not isinstance(ask, dict) or not ask:
        raise NotMeasured(f"{label} needs `ask`: what `{kind}` is to be asked (its speed, angle or rpm), as it takes them")
    own = sorted(set(ask) & {"surfaces", "blade", "pose", "detail", "design", "drive", "loads"})
    if own:
        raise NotMeasured(f"{label}.ask has `{own[0]}`: the shape and pose are the stressed bodies' own here")
    if any(isinstance(ask.get(k), (list, tuple)) for k in ("alpha_deg", "rpm", "speed_m_s")):
        raise NotMeasured(f"{label}.ask takes one point: a load is of one speed and one angle")
    follow, passes, within = value.get("follow"), None, WITHIN
    if follow:
        follow = {} if follow is True else follow
        if not isinstance(follow, dict) or set(follow) - {"passes", "within"}:
            raise NotMeasured(f"{label}.follow is true, or {{passes ({PASSES}), within ({WITHIN}: the share of the bending "
                              f"that may be left to go)}}")
        passes = int(structural.number(follow.get("passes", PASSES), f"{label}.follow.passes", positive=True))
        within = structural.number(follow.get("within", WITHIN), f"{label}.follow.within", positive=True)
    return {"kind": kind, "ask": dict(ask), "follow": passes, "within": within}


def _between(rows, keys, along, at):
    """The stations *rows* at the places *at* along `along`: straight between them, sections too."""
    x = np.array([r[along] for r in rows], float)
    out = []
    for v in at:
        i = int(np.clip(np.searchsorted(x, v) - 1, 0, len(x) - 2))
        t = float(np.clip((v - x[i]) / (x[i + 1] - x[i]), 0, 1))
        a, b = rows[i], rows[i + 1]
        row = {k: (1 - t) * float(a.get(k) or 0.0) + t * float(b.get(k) or 0.0) for k in keys}
        ca, cb = a["coords"], b["coords"]
        row["coords"] = ((1 - t) * np.asarray(ca) + t * np.asarray(cb)) if ca is not None and np.shape(ca) == np.shape(cb) \
            else (ca if t < 0.5 else cb)
        out.append(row)
    return out


def _panel(name, shape, frame, span):
    """The stations of a flat panel, which has no nose or tail to be read as a section: its edges and
    its middle plane at slices across the span. None where it is not thin."""
    import FreeCAD as App
    turn = frame
    if span is not None:
        s = lifting_shape._frame(span, "+Z" if abs(np.array(list(lifting_shape.plus.direction(span)))[2]) < 0.5 else "+X")[0]
        turn = np.array([frame[0], s, np.cross(frame[0], s)])
    shape = shape.copy()
    shape.Placement = App.Placement(App.Matrix(*turn[0], 0, *turn[1], 0, *turn[2], 0, 0, 0, 0, 1)).multiply(shape.Placement)
    box = model.bbox(shape)
    faces, rows, size = lifting_shape._boxed(shape), [], box.YMax - box.YMin
    for y in np.linspace(box.YMin + 5e-4 * size, box.YMax - 5e-4 * size, 2 * STEPS + 1):
        cut = lifting_shape._cut(faces, 1, y)
        pts = cut[0].points() if cut else None
        if pts is None:
            continue
        p = pts[:, [0, 2]]
        ends = [p[p[:, 0] < p[:, 0].min() + 0.02 * np.ptp(p[:, 0])].mean(0), p[p[:, 0] > p[:, 0].max() - 0.02 * np.ptp(p[:, 0])].mean(0)]
        c = ends[1] - ends[0]
        chord = float(np.hypot(*c))
        off = np.abs((p - ends[0]) @ np.array([-c[1], c[0]]) / chord)
        rows.append({"y_mm": float(y), "x_le_mm": float(ends[0][0]), "z_mm": float(ends[0][1]), "chord_mm": chord,
                     "twist_deg": math.degrees(math.atan2(-c[1], c[0])), "roll_deg": 0.0, "coords": None,
                     "thick": 2 * float(off.max()) / chord})
    middle = float(np.median([r["thick"] for r in rows])) if rows else 1.0
    kept = [r for r in rows if r["thick"] < 1.5 * middle]           # not through a foot or a rib
    if len(kept) < 2 or middle > 0.1:
        return None
    if np.abs(turn - frame).max() > 1e-9:
        kept = [{**lifting_shape._moved(r, None, frame @ turn.T, np.zeros(3))[0], "thick": r["thick"]} for r in kept]
    return {"stations": kept, "symmetric": False, "controls": []}


def _plate_pressures(thick, cl, n=24):
    """(middles, faces, pressure coefficients) of a thin flat plate at the lift *cl*, chord 1: half
    of the jump of thin-section theory, 2 cl / pi sqrt((1 - x) / x), on either side."""
    a = np.linspace(0, math.pi, n + 1)
    x = (1 - np.cos(a)) / 2
    # the integral of the jump over each strip, so that the lift is right however few there are
    jump = 2 * cl / math.pi * np.diff((a + np.sin(a)) / 2) / np.diff(x)
    mid = (x[1:] + x[:-1]) / 2
    middles = np.vstack([np.column_stack([mid, np.full(n, s * thick / 2)]) for s in (1, -1)])
    faces = np.vstack([np.column_stack([np.zeros(n), s * np.diff(x)]) for s in (1, -1)])
    return middles, faces, np.concatenate([-jump / 2, jump / 2])


class _Motion:
    """How a body moves near a place: the rigid motion nearest its nodes' around it."""

    def __init__(self, nodes, u, h):
        self.nodes, self.u, self.h = nodes, u, h

    def at(self, middle, way, reach):
        """(mm the point *middle* moves, the turn (rad, a vector)) of the slice there: *way* along
        the span, *reach* the section's size."""
        off = self.nodes - middle
        along = off @ way
        near = np.linalg.norm(off, axis=1) < 1.5 * reach
        for wide in (1, 2, 4, 8):
            mine = near & (np.abs(along) < wide * self.h)
            if mine.sum() >= 12:
                break
        else:
            raise NotMeasured("a section of the lifting body holds too few nodes of the mesh to say how it turns: give a "
                              "smaller `mesh_mm`")
        r = off[mine]
        a = np.zeros((3 * len(r), 6))
        for k in range(3):
            a[k::3, k] = 1.0
        a[0::3, 4], a[0::3, 5] = r[:, 2], -r[:, 1]             # w x r
        a[1::3, 3], a[1::3, 5] = -r[:, 2], r[:, 0]
        a[2::3, 3], a[2::3, 4] = r[:, 1], -r[:, 0]
        got = np.linalg.lstsq(a, self.u[mine].ravel(), rcond=None)[0]
        return got[:3], got[3:]


class Wing:
    """The surfaces a `wing` load is of: read once off the bodies, bent at every pass."""

    KEYS = ("y_mm", "x_le_mm", "z_mm", "chord_mm", "twist_deg", "roll_deg", "thick")

    def __init__(self, mdl, ask):
        self.ask = ask
        self.frame = lifting_shape._frame(ask.get("flow", "+X"), ask.get("up", "+Z"))
        asked = lifting._bodies_asked(ask.pop("bodies", None) or [n for n in mdl.names if (
            model.stamp_of(model.get_body(n), lifting.STAMP) or {}).get("kind") == "wing"] or [mdl.names[0]])
        self.rows, self.controls, self.notes, self.upright = {}, {}, [], {}
        for spec in asked:
            name = str(spec["body"])
            obj, posed = model.get_body(name), None
            if name in mdl.names:
                b = mdl.names.index(name)
                move = mdl.placing.moves[b]
                if move is not None:
                    posed = (mdl.shapes[b], move.multiply(obj.getGlobalPlacement()))
            got = lifting_shape.stations(name, kind="wing", flow=ask.get("flow", "+X"), up=ask.get("up", "+Z"),
                                         span=spec.get("span"), n=spec.get("n"), source=spec.get("source") or "auto",
                                         posed=posed, opened=True)
            surface = got.get("surface")
            if not got.get("measured"):
                surface = _panel(name, posed[0] if posed else model.shape_of(obj), self.frame, spec.get("span"))
                if surface is None:
                    raise NotMeasured(got["summary"].removeprefix("NOT MEASURED: "))
                self.notes.append(f"{name} has no section with a nose and a tail: it is taken as a flat panel, whose edges the "
                                  f"flow does not leave, so with no stall and no drag of friction")
            self.notes += got.get("warnings") or []
            rows = [dict(r) for r in surface["stations"]]
            if surface["symmetric"]:            # drawn as its right half: the other is its image
                rows = [{**r, "y_mm": -r["y_mm"], "roll_deg": -(r.get("roll_deg") or 0.0)}
                        for r in rows[::-1] if r["y_mm"] > 1e-6] + rows
            first, last = rows[0], rows[-1]
            along = "z_mm" if abs(last["z_mm"] - first["z_mm"]) > abs(last["y_mm"] - first["y_mm"]) else "y_mm"
            if last[along] < first[along]:
                rows.reverse()
            ends = np.array([r[along] for r in rows])
            if (np.diff(ends) <= 0).any():
                raise NotMeasured(f"{name}: its sections turn back on themselves along the span, which a load by strips does "
                                  f"not follow")
            at = np.unique(np.round(np.concatenate([ends, np.linspace(ends[0], ends[-1], 2 * STEPS + 1)]), 6))
            self.rows[name] = _between(rows, self.KEYS, along, at)
            self.upright[name] = along
            self.controls[name] = [{**c, "name": f"{name}.{c['name']}" if len(asked) > 1 else c["name"]}
                                   for c in surface["controls"]]
            if surface["controls"]:
                self.notes.append(f"{name}: its control surfaces' share is laid as if the section were whole")
        self.bodies = [n for n in self.rows if n in mdl.names]
        if not self.bodies:
            raise NotMeasured(f"none of the wing load's bodies ({', '.join(self.rows)}) is one of those stressed "
                              f"({', '.join(mdl.names)})")
        self.press = {}

    def bent(self, motions):
        """The stations moved and turned as the bodies *motions* {name: _Motion} are there."""
        out, tip = {}, 0.0
        for name, rows in self.rows.items():
            if name not in motions:
                out[name] = rows
                continue
            new = []
            pts = [place(r, np.array([[0.0, 0.0], [0.5, 0.0]])) for r in rows]
            for k, r in enumerate(rows):
                way = pts[min(k + 1, len(rows) - 1)][0] - pts[max(k - 1, 0)][0]
                way[0] = 0.0
                way /= np.linalg.norm(way)
                d, w = motions[name].at(self.frame.T @ pts[k][1], self.frame.T @ way, r["chord_mm"])
                d, w = self.frame @ d, self.frame @ w
                head = pts[k][0] + d + np.cross(w, pts[k][0] - pts[k][1])
                # nose up is a turn about the span, along which the stations run
                turn = math.degrees(float(w @ way))
                tip = turn if abs(turn) > abs(tip) else tip
                new.append({**r, "x_le_mm": float(head[0]), "y_mm": float(head[1]), "z_mm": float(head[2]),
                            "twist_deg": r["twist_deg"] + turn})
            out[name] = new
        return out, tip

    def solve(self, rows):
        surfaces = [{"name": n, "stations": [{**{k: v for k, v in r.items() if k not in ("roll_deg", "thick")},
                                                **({"section": "flat"} if r["coords"] is None else {})} for r in rs],
                     "symmetric": False, "controls": self.controls[n]} for n, rs in rows.items()]
        ask = {**self.ask, "spanwise": 2 * int(self.ask.get("spanwise", 20))}
        got = lifting.wing(surfaces=surfaces, detail=True, **ask)
        if not got.get("measured"):
            raise NotMeasured("the load's own `wing`: " + got["summary"].removeprefix("NOT MEASURED: "))
        return got

    def _pressures(self, name, row, cl):
        coords = row["coords"]
        if coords is None:
            return _plate_pressures(row["thick"], cl)
        key = (name, hash(np.asarray(coords).round(6).tobytes()))
        if key not in self.press:
            self.press[key] = LeastPressure(coords)
        p = self.press[key]
        return p.mid, p.face, p._pressures(cl)

    def laid(self, got, bent):
        """{body: (faces, N on each, total N, moment N mm)} in the world: on the shape as it was
        made, pushed the way the bent one's sections stand."""
        table = got["strips"]
        col = {c: i for i, c in enumerate(table["columns"])}
        q = 0.5 * got["fluid"]["density_kg_m3"] * float(self.ask["speed_m_s"]) ** 2 * 1e-6          # N/mm2
        out = {}
        for name in self.bodies:
            along = self.upright[name]
            strips = [r for r in table["rows"] if r[col["surface"]] == name]
            spots = np.array([r[col["station_mm"]] for r in strips])
            # a strip's place by its share of the span, for a bent wing's stations have moved
            ends = [np.array([r[along] for r in rs[name]]) for rs in (self.rows, bent)]
            was = np.interp(spots, ends[1], ends[0])
            flat, now = (_between(rs[name], self.KEYS, along, at) for rs, at in ((self.rows, was), (bent, spots)))
            whole = self.frame @ np.array(got["surfaces"][name]["force_n"], float)
            faces, forces, total = {"centres": [], "normals": [], "areas": []}, [], np.zeros(3)
            lines = np.array([[0.0, r["y_mm"], r["z_mm"]] for r in bent[name]])
            slope = np.gradient(lines, ends[1], axis=0)
            for r, f, b in zip(strips, flat, now):
                wide = r[col["width_mm"]]
                mid, face, cp = self._pressures(name, f, r[col["cl"]])
                c = f["chord_mm"]
                origin = place(f, np.zeros((1, 2)))[0]
                spot = place(f, mid)
                lay = (place({**f, "chord_mm": 1.0}, face) - origin)               # outward, chords long
                push = -(place({**b, "chord_mm": 1.0}, face) - place(b, np.zeros((1, 2)))[0]) * (cp * q * c * wide)[:, None]
                size = np.linalg.norm(lay, axis=1)
                t = np.array([np.interp(r[col["station_mm"]], ends[1], slope[:, k]) for k in range(3)])
                t /= np.linalg.norm(t)
                up, down = np.cross([1.0, 0.0, 0.0], t), np.array([1.0, 0.0, 0.0])
                quarter = place(f, np.array([[0.25, 0.0]]))[0]
                want, twist = r[col["load_n_per_mm"]] * wide * up, r[col["twist_nmm"]] * t
                # what the lattice says of the strip's lift and twist is kept: an even push and a turning one
                share = size / size.sum()
                x, had = (spot - quarter) @ down, push.sum(0)
                push += np.outer(share, want - had @ up * up - had @ down * down)
                short = float((twist - np.cross(spot - quarter, push).sum(0)) @ t)
                lever = x - share @ x
                push += np.outer(-share * lever * short / float(share @ lever ** 2), up)
                faces["centres"].append(spot)
                faces["normals"].append(lay / np.maximum(size, 1e-300)[:, None])
                faces["areas"].append(size * c * wide)
                forces.append(push)
                total += push.sum(0)
            areas = np.concatenate(faces["areas"])
            forces = np.vstack(forces) + np.outer(areas / areas.sum(), whole - total)       # the drag, and rounding
            centres = np.vstack(faces["centres"])
            moment = np.cross(centres, forces).sum(0)
            back = self.frame.T
            out[name] = ({"centres": centres @ self.frame, "normals": np.vstack(faces["normals"]) @ self.frame,
                          "areas": areas}, forces @ self.frame, back @ whole, back @ moment)
        return out


class Rotor:
    """A `propeller` load: every blade as its first bends."""

    KEYS = ("r_mm", "chord_mm", "pitch_deg", "sweep_mm", "rake_mm")

    def __init__(self, mdl, ask):
        name = ask.pop("body", None) or next((n for n in mdl.names if (
            model.stamp_of(model.get_body(n), lifting.STAMP) or {}).get("kind") == "blade"), mdl.names[0])
        if name not in mdl.names:
            raise NotMeasured(f"the propeller load's body {name!r} is not one of those stressed ({', '.join(mdl.names)})")
        b, posed = mdl.names.index(name), None
        move = mdl.placing.moves[b]
        if move is not None:
            posed = (mdl.shapes[b], move.multiply(model.get_body(name).getGlobalPlacement()))
        mode = ask.pop("mode", None)
        got = lifting_shape.stations(name, kind="blade", mode=mode, posed=posed,
                                     **{k: ask.pop(k, None) for k in ("axis", "centre", "count", "hub_mm", "n")})
        if not got.get("measured"):
            raise NotMeasured(got["summary"].removeprefix("NOT MEASURED: "))
        self.ask, self.bodies, self.notes = ask, [name], list(got["warnings"])
        self.where, self.hand, self.mode, self.blade = got["axis"], got["hand"], mode or got["mode"], got["blade"]
        rows = [dict(r) for r in self.blade["stations"]]
        ends = np.array([r["r_mm"] for r in rows])
        at = np.unique(np.round(np.concatenate([ends, np.linspace(ends[0], ends[-1], STEPS + 1)]), 6))
        self.rows = _between(rows, self.KEYS, "r_mm", at)
        thrust, out_ = (np.array(self.where[k], float) for k in ("thrust", "first_blade"))
        self.turn = 1.0 if self.hand != "left" else -1.0
        self.axes = np.array([out_, np.cross(thrust, out_), thrust])            # rows: world to the first blade's

    def bent(self, motions):
        motion, new, tip = motions[self.bodies[0]], [], 0.0
        sign = 1.0 if self.mode == "propeller" else -1.0
        centre = np.array(self.where["centre_mm"], float)
        for r in self.rows:
            # the blade of a left-handed rotor is the right-handed one's image in y
            spot = place_blade(r, np.array([[0.25, 0.0], [0.5, 0.0]]), 0.25, sign) * [1, self.turn, 1]
            d, w = motion.at(centre + spot[1] @ self.axes, self.axes[0], r["chord_mm"])
            d, w = self.axes @ d, self.axes @ w
            d = d + np.cross(w, spot[0] - spot[1])
            turn = math.degrees(w[0]) * self.turn * sign
            tip = turn if abs(turn) > abs(tip) else tip
            new.append({**r, "pitch_deg": r["pitch_deg"] + turn, "rake_mm": r["rake_mm"] + d[2],
                        "sweep_mm": r["sweep_mm"] - self.turn * d[1]})
        return new, tip

    def solve(self, rows):
        blade = {"stations": rows, **{k: self.blade[k] for k in ("hub_mm", "tip_mm", "count")}, "mode": self.mode}
        got = lifting.propeller(blade=blade, detail=True, **self.ask)
        if not got.get("measured"):
            raise NotMeasured("the load's own `propeller`: " + got["summary"].removeprefix("NOT MEASURED: "))
        return got

    def points(self, got):
        """[(at, N, N mm)] on every blade, where the rings stood before it bent."""
        col = {c: i for i, c in enumerate(got["rings"]["columns"])}
        rings = [{k: r[col[k]] for k in ("r_mm", "axial_n", "in_plane_n", "twist_nmm")} for r in got["rings"]["rows"]]
        return lifting._rotor_points({"loads": rings}, self.where, self.hand, self.mode, int(self.blade["count"]), self.rows)


def _figures(v):
    """Six figures of a vector's size: under a millionth of it is rounding."""
    v = np.asarray(v, float)
    size = float(np.linalg.norm(v))
    return [0.0 if abs(x) < 1e-9 * size or not size else float(f"{x:.6g}") for x in v]


class Follower:
    """One stated load on one mesh: laid, and laid again on the bent shape."""

    def __init__(self, setup, spec, skin):
        self.spec, self.kind = spec, spec["kind"]
        self.source = (Wing if self.kind == "wing" else Rotor)(setup.model, dict(spec["ask"]))
        self.skin = {n: skin.of[setup.model.names.index(n)] for n in self.source.bodies}
        mesh = setup.mesh
        self.nodes, self.h, self.maps = np.array(mesh.nodes, float), setup.h, {}
        self.own = {}
        for n in self.source.bodies:
            b = setup.model.names.index(n)
            mine = [tet for tet, r in zip(mesh.tets, mesh.regions or [1] * len(mesh.tets)) if setup.model.region_body[r] == b]
            self.own[n] = np.unique(np.array(mine))
        self.twist = 0.0

    def forces(self, u=None):
        """({body: N on each of its skin's triangles}, rows of the answer, the solver's answer) on
        the shape that *u* (mm of every node) bends the bodies to."""
        rows = self.source.rows
        if u is not None:
            u = np.asarray(u, float)
            rows, self.twist = self.source.bent({n: _Motion(self.nodes[i], u[i], self.h) for n, i in self.own.items()})
        got = self.source.solve(rows)
        out, said = {}, []
        if self.kind == "wing":
            for name, (faces, push, total, moment) in self.source.laid(got, rows).items():
                if name not in self.maps:
                    try:
                        self.maps[name] = surface_map.Map(faces, self.skin[name])
                    except ValueError:
                        raise NotMeasured(f"the sections read off {name} do not lie on it") from None
                out[name], how = self.maps[name].force(push, moment, total)
                said.append((name, how["force_n"], how["moment_nmm"], self.maps[name].apart, how["put_right"]))
        else:
            name, tris = self.source.bodies[0], self.skin[self.source.bodies[0]]
            points = self.source.points(got)
            t = load_spread.tractions(points, tris["centres"], tris["areas"])
            out[name] = t * tris["areas"][:, None]
            said.append((name, out[name].sum(0), np.cross(tris["centres"], out[name]).sum(0), None, None))
        rows = [{"body": n, "from": self.kind, "force_n": _figures(f), "moment_nmm": _figures(m),
                 **({} if apart is None else {"farthest_mm": round(apart, 4), "added_to_keep_the_moment": float(f"{put:.2g}")})}
                for n, f, m, apart, put in said]
        return out, rows, got

    def notes(self, got):
        """What the lift solver says against its own answer comes along with the load."""
        out = [f"{self.kind}: {w}" for w in got.get("not_held") or []]
        if out:
            out.insert(0, f"the `{self.kind}` behind this load does NOT HOLD at this point: do not trust it, or what follows "
                          f"from it (past a first stall the lift solvers read far too high)")
        return out + [f"{self.kind}: {w}" for w in [*self.source.notes, *(got.get("warnings") or [])]
                      if not any(w in o for o in out)] + [f"{self.kind}: {got['measured_errors']}"]


def follow(setup, solve, fields):
    """(the fields under the air of the bent shape, what `bending` answers). *solve*() solves *setup*
    again with the forces it then has. Not agreeing, the fields are those under the unbent shape's air.

    The air of the shape x bends the body to F(x), and F(x) = x is sought. The steps of x made so far and
    what F gave back for each say how F goes on their span: from that comes the next step (Anderson's), how
    much is left to go, and the share r given back of the bending that grows most, its largest eigenvalue
    there. At r of 1 there is no such shape."""
    spec = next(f.spec for f in setup.followers if f.spec["follow"])
    first, rows, share, state, why = fields, [], None, None, None
    x, f = np.zeros((len(fields.u), 3)), np.asarray(fields.u, float)
    speed = float(spec["ask"].get("speed_m_s") or 0.0)
    most = lambda a: max(float(np.linalg.norm(a, axis=1).max()), 1e-300)          # noqa: E731
    steps, gave = [], []
    held = [int(i) for i in setup.boundary.fixed]
    long = max(float(np.linalg.norm(one.nodes[i] - (one.nodes[held].mean(0) if held else one.nodes[i].mean(0)), axis=1).max())
               for one in setup.followers for i in one.own.values())       # from what holds it to its far end
    for n in range(1, spec["follow"] + 1):
        left = None
        if share is not None and share < 1:
            s, g = np.column_stack(steps), np.column_stack(gave)
            r = (f - x).ravel()
            left = (r + g @ np.linalg.lstsq(s - g, r, rcond=1e-3)[0]).reshape(-1, 3)
        off = None if left is None else most(left) / most(x + left)
        rows.append({"pass": n, "bent_mm": 0.0 if n == 1 else float(f"{most(x):.5g}"), "air_bends_it_mm": float(f"{most(f):.5g}"),
                     "share_given_back": None if share is None else float(f"{share:.4g}"),
                     "still_to_go": None if off is None else float(f"{off:.3g}"),
                     "turned_deg": [float(f"{one.twist:.4g}") for one in setup.followers],
                     "force_n": [r["force_n"] for r in setup.air if r["from"] != "flow"]})
        if off is not None and off <= spec["within"]:
            state = "agrees"
            break
        # twice running, so that a first step's own shape does not decide it
        if n > 2 and share >= 1 and (rows[-2]["share_given_back"] or 0) >= 1:
            state = "diverges"
            break
        if n == spec["follow"]:
            break
        # near divergence the whole way is many times one pass: what is small beside the body is gone in one step
        new = f if left is None else x + left * min(1.0, max(3 * most(f - x), 0.02 * long) / most(left))
        try:
            setup.lay(new)
            fields = solve()
        except NotMeasured as exc:          # the bent shape is past what the air's solver takes
            state, why = ("diverges" if share is not None and share >= 1 else None), str(exc.args[0])
            break
        g, step = np.asarray(fields.u, float), new - x
        steps.append(step.ravel())
        gave.append((g - f).ravel())
        on = np.linalg.lstsq(np.column_stack(steps), np.column_stack(gave), rcond=1e-3)[0]
        share = float(np.linalg.eigvals(on).real.max())
        x, f = new, g
    out = {"passes": rows, "agrees": state == "agrees", "diverges": state == "diverges", "within": spec["within"]}
    if state != "agrees":
        fields = first
        for one in setup.followers:
            one.twist = 0.0
        setup.lay()
    near = ""
    if share is not None and share > 0.02 and spec["kind"] == "wing" and not {"cl", "lift_n"} & set(spec["ask"]):
        out["divergence_near_m_s"] = float(f"{speed / math.sqrt(share):.4g}")
        near = (f"; the share goes with the speed squared, so divergence begins near {out['divergence_near_m_s']:.4g} m/s "
                f"(lift straight in angle, no stall)")
    made = f"the unbent shape's air bends it {rows[0]['air_bends_it_mm']:.4g} mm"
    if state == "agrees":
        out["words"] = (f"the bending and the air agree after {len(rows)} passes at {most(f):.4g} mm, where {made}: "
                        f"{share:.2g} of any bending comes back as more" + near)
    elif state == "diverges":
        out["words"] = (f"IT DIVERGES: any bending comes back {share:.3g} times as large, so at this speed there is no shape at "
                        f"which the body holds the air it makes. {made[0].upper()}{made[1:]}, and that first pass is what the "
                        f"figures here are of: not where it would stop" + near)
    else:
        out["words"] = (f"the bending and the air had not agreed after {len(rows)} passes" + (f" ({why})" if why else "")
                        + f": the figures here are of the first pass, in which {made}. More `follow.passes` goes on" + near)
    reach = max(max(r["air_bends_it_mm"], r["bent_mm"]) for r in rows)
    if reach > 0.1 * long and state is not None:
        out["words"] += (f". The passes went to {reach:.3g} mm on a body {long:.4g} mm long from its hold: past about a tenth the body is no longer "
                         f"linear, so near the divergence speed which side of it this lies on is not sure")
    return fields, out
