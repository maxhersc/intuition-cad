"""`flow`: air or a coolant moving round the design's own bodies, solved in three dimensions,
with the heat it carries off them (docs/sim/cooling.md).

    flow(bodies, heat, fans, openings, sides, ...)

This is the one query that finds the film coefficient and the air's temperature at each body
instead of being told them: recirculation, a second chip in the first one's warm air, a fan
settling on its curve against what the box resists. The bodies are cut into box cells here;
`voxel_flow.py` solves them. A `mechanics.QUERIES` entry: it READS AND NEVER WRITES."""
from __future__ import annotations

import time

import FreeCAD as App
import numpy as np
from scipy.spatial import cKDTree

from . import flow_detail as fd
from . import air_disc, air_load, field_keep, fluids, limits, mechanics, model, pick, solid_props, structural
from . import voxel_flow as vf
from .cooling import Curve
from .model import KernelError
from .stress_inputs import NotMeasured, estimate_words, not_measured, selectors, stated
from .thermal_inputs import _entries, _number
from .thermal_more_inputs import direction, parse_contacts

DEFAULT_CELLS = 30_000
#: The most cells a call is solved with unless it says `max_cells`.
MAX_CELLS = 200_000
DEFAULT_SECONDS = 90.0
#: Measured 2026-12-24 on a 16 GB Apple-silicon Mac, quiet and with other work on it (a block in
#: a stream, three threads): peak memory and the seconds one step takes, per cell: 3 kB and 0.46
#: to 1.3 us at 195,000 cells, 2.2 kB and 0.8 us at 1,024,000. Heat takes 4.5 kB, and is solved once at the end:
#: 40 s at 195,000 cells, 130 s at 432,000. The memory is taken at the larger.
BYTES_PER_CELL = 4500.0
SECONDS_PER_CELL_STEP = (0.5e-6, 1.3e-6)
SECONDS_PER_CELL_HEAT = 3e-4


def expected(cells):
    """What a grid of *cells* is expected to cost, from the measurement above."""
    low, high = SECONDS_PER_CELL_STEP
    return (f"up to about {cells * BYTES_PER_CELL / 1e9:.2g} GB and {cells * low:.2g} to "
            f"{cells * high:.2g} s a step, so {200 * cells * low:.0f} to {800 * cells * high:.0f} s "
            f"for 200 to 800 steps, and where there is heat up to {cells * SECONDS_PER_CELL_HEAT:.0f} s "
            f"more at the end, past `time_limit_s` (measured on one 16 GB Apple-silicon Mac)")
SIDES = {f"{end} {a}": (n, e) for n, a in enumerate("xyz") for e, end in enumerate(("min", "max"))}
KINDS = {"wall": vf.WALL, "open": vf.OPEN, "symmetry": vf.SLIP}
ASSUMPTIONS = (
    "steady flow of an incompressible fluid whose properties are those at `inlet_c`",
    "the bodies are made of box cells: a slanted or round face is a staircase of the right place "
    "and a larger area, and what is thinner than a cell may be lost (each body's volume in cells "
    "is compared with its own)",
    "bodies conduct, and touch perfectly except where `contacts` says otherwise; no radiation",
    "a fan is an even flow through its faces, with no swirl and no hub",
    "`force_n` is what the fluid's own balance loses to the body, pressure and friction, on the "
    "cells' faces: a slanted or round body feels its staircase, so a smooth one's own lift and drag "
    "are not resolved (a wing section with 200 cells along its chord: 28 % too little lift, 5 times "
    "the drag)",
    "turbulence is LVEL, a wall-distance model for crowded boxes: right to about 10 to 25 % on "
    "the channels it was checked on, not a prediction to design a margin away with; in open air far "
    "from any wall it makes the fluid far too viscous",
)


def flow(bodies=None, heat=None, fans=None, openings=None, sides=None, domain=None, fluid=None,
         inlet_c=None, k_w_mk=None, k_source=None, materials=None, contacts=None, resistances=None,
         buoyancy=None, turbulence=None, cell_mm=None, probes=None, planes=None, converge=None,
         source=None, time_limit_s=DEFAULT_SECONDS, pose=None, exchange=False, max_cells=None,
         max_iterations=None, detail=None, moving=None, discs=None, temperatures=None, engine=None, minutes=None, cores=None, job=None,
         stop=False):
    """See the module's own words and docs/sim/cooling.md. *engine* "fitted" solves the same setup
    on cells that follow the bodies' skins, with a separate program (`fitted.py`)."""
    started = time.monotonic()
    said = {"assumptions": list(ASSUMPTIONS)}
    if job is not None or engine not in (None, "", "box"):
        from . import fitted
        try:
            seconds = structural.number(time_limit_s, "time_limit_s", positive=True)
            if job is not None:
                out = fitted.pick_up(started, str(job), bool(stop), seconds)
            elif str(engine).strip().lower() != "fitted":
                raise NotMeasured("`engine` is \"box\" (the default) or \"fitted\"")
            else:
                setup = _Setup(bodies, heat, fans, openings, sides, domain, fluid, inlet_c, k_w_mk, k_source, materials,
                               contacts, resistances, buoyancy, turbulence, source, pose, bool(exchange), detail, moving,
                               discs, temperatures, fitted=True)
                out = fitted.flow(started, setup, fitted.Asked(
                    cell_mm=cell_mm, probes=probes, planes=planes, converge=converge is not False, max_cells=max_cells,
                    max_iterations=max_iterations, minutes=minutes, cores=cores, stop=bool(stop), seconds=seconds))
        except (NotMeasured, KernelError, ValueError) as exc:
            out = {**not_measured(str(exc.args[0] if exc.args else exc)), "assumptions": list(fitted.ASSUMPTIONS)}
        if not out.get("measured"):
            # a run goes on and a missing program is fetched with the design unchanged: the harness
            # keeps a read's answer until the design changes, unless it is marked so (`kernel_reads.py`)
            out["cut_short"] = True
        air_load.keep_fitted(out)
        return out
    try:
        out = _flow(started, bodies, heat, fans, openings, sides, domain, fluid, inlet_c, k_w_mk,
                    k_source, materials, contacts, resistances, buoyancy, turbulence, cell_mm,
                    probes, planes, converge, source, time_limit_s, pose, exchange, max_cells,
                    max_iterations, detail, moving, discs, temperatures)
    except NotMeasured as exc:
        return {**not_measured(exc.args[0]), **said}
    except vf.Broken as exc:
        return {**not_measured(str(exc)), **said}
    except (KernelError, ValueError) as exc:
        return {**not_measured(str(exc)), **said}
    out["seconds"] = round(time.monotonic() - started, 2)
    return out


def cells_of(shape, edges):
    """Which cells' centres lie inside the solids of *shape*: rays along z, crossings counted.
    *edges*: the cells' ends along each axis, mm."""
    n = tuple(len(e) - 1 for e in edges)
    out = np.zeros(n, bool)
    wide = [np.diff(e) for e in edges]
    # a hair off the grid keeps rays off edges and vertices
    x, y, z0 = (e[:-1] + w * (0.5 + off) for e, w, off in zip(edges, wide, (1.234567e-4, 2.345678e-4, 0)))
    least = min(float(w.min()) for w in wide)
    for solid in shape.Solids:
        points, tris = solid.tessellate(max(0.01, 0.05 * least))
        if not tris:
            continue
        p = np.array([(v.x, v.y, v.z) for v in points])
        cross = np.zeros((n[0], n[1], n[2] + 1), bool)
        corners = p[np.array(tris)]
        lo, hi = corners.min(1), corners.max(1)
        first = [np.searchsorted(line, lo[:, a]) for a, line in enumerate((x, y))]
        last = [np.searchsorted(line, hi[:, a], "right") for a, line in enumerate((x, y))]
        for t in np.flatnonzero((first[0] < last[0]) & (first[1] < last[1])):
            a, b, c = corners[t]
            area = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
            if abs(area) < 1e-12 * least ** 2:
                continue
            i, j = np.arange(first[0][t], last[0][t]), np.arange(first[1][t], last[1][t])
            gx, gy = np.meshgrid(x[i], y[j], indexing="ij")
            u = ((b[1] - c[1]) * (gx - c[0]) + (c[0] - b[0]) * (gy - c[1])) / area
            v = ((c[1] - a[1]) * (gx - c[0]) + (a[0] - c[0]) * (gy - c[1])) / area
            inside = (u >= 0) & (v >= 0) & (u + v <= 1)
            z = (u * a[2] + v * b[2] + (1 - u - v) * c[2])[inside]
            at_i, at_j = np.nonzero(inside)
            # two crossings may share a cell, so each flips it
            np.logical_xor.at(cross, (i[at_i], j[at_j], np.searchsorted(z0, z)), True)
        out |= np.logical_xor.accumulate(cross, axis=2)[:, :, :-1]
    return out


def _box(value, label):
    try:
        lo, hi = ([float(structural.number(v, label)) for v in p] for p in value)
        if len(lo) != 3 or len(hi) != 3 or any(b < a for a, b in zip(lo, hi)):
            raise ValueError
    except (TypeError, ValueError):
        raise NotMeasured(f"`{label}` is [[x, y, z], [x, y, z]], the lowest corner and the highest, "
                          f"in mm") from None
    return np.array(lo), np.array(hi)


def _side(value, label):
    key = " ".join(str(value or "").lower().split())
    if key not in SIDES:
        raise NotMeasured(f"`{label}` is a side of the domain: {', '.join(SIDES)}")
    return SIDES[key]


def posed_at(pose):
    """The design with its joints at *pose* ({joint: deg or mm}), or None when it has none."""
    scene = mechanics.Scene()
    if not scene.joints and not pose:
        return None
    return scene.at(pose)


class _Setup:
    """The stated problem, read once; `case(cell)` cuts it at a cell size."""

    def __init__(self, bodies, heat, fans, openings, sides, domain, fluid, inlet_c, k, k_source,
                 materials, contacts, resistances, buoyancy, turbulence, source, pose=None,
                 exchanging=False, detail=None, moving=None, discs=None, temperatures=None,
                 fitted=False):
        self.fitted = fitted                    # solved by `fitted.py`, not on box cells
        if inlet_c is None:
            raise NotMeasured("`inlet_c` is needed: the temperature the fluid comes in at (deg C)")
        self.inlet = _number(inlet_c, "inlet_c")
        self.fluid = fluids.fluid(fluid, self.inlet, source)
        self.figures = dict(self.fluid.figures)
        domain = domain or {}
        if not isinstance(domain, dict) or set(domain) - {"body", "box", "margin_mm"}:
            raise NotMeasured("`domain` is {body} (a body that fills the fluid's space), {box: "
                              "[[x, y, z], [x, y, z]]} or {margin_mm} around the bodies")
        inside = domain.get("body")
        if bodies in (None, [], ""):
            bodies = [o.Label for o in model.bodies() if o.Label != inside]
        self.names = [bodies] if isinstance(bodies, str) else list(bodies)
        if inside in self.names:
            self.names.remove(inside)
        if discs and fitted:
            raise NotMeasured("`discs` are for the box engine: the fitted one was given none")
        self.discs = air_disc.read(discs, source, pose, self.fluid)
        for disc in self.discs:                 # it is there as its push, not as a body that stands still
            self.figures.update(disc.figures)
            if disc.body in self.names:
                self.names.remove(disc.body)
        self.pose, self.exchanging = posed_at(pose), exchanging
        self.shapes = [model.shape_of(model.get_body(n)) for n in self.names]
        if pose:
            placed = self.pose.shapes()
            self.shapes = [placed.get(n, s) for n, s in zip(self.names, self.shapes)]
        if inside is not None:
            b = model.bbox(model.shape_of(model.get_body(inside)))
            lo, hi = np.array([b.XMin, b.YMin, b.ZMin]), np.array([b.XMax, b.YMax, b.ZMax])
        elif domain.get("box") is not None:
            lo, hi = _box(domain["box"], "domain.box")
        else:
            if not self.shapes:
                raise NotMeasured("`domain` is needed: there are no bodies to put it around")
            m = _number(domain.get("margin_mm", 0), "domain.margin_mm")
            boxes = [model.bbox(s) for s in self.shapes]
            lo = np.array([min(getattr(b, f"{a}Min") for b in boxes) for a in "XYZ"]) - m
            hi = np.array([max(getattr(b, f"{a}Max") for b in boxes) for a in "XYZ"]) + m
        if (hi - lo <= 0).any():
            raise NotMeasured("the domain has no volume")
        self.lo, self.hi = lo, hi

        materials = materials or {}
        self.k = []
        self.kept = {}
        for n, row in enumerate(_entries(temperatures, "temperatures", ("body", "temp_c"))):
            if row.get("body") not in self.names or row.get("temp_c") is None:
                raise NotMeasured(f"temperatures[{n}] is {{body, temp_c}}: one of {self.names}, held at that temperature "
                                  f"whatever it takes")
            self.kept[self.names.index(row["body"])] = _number(row["temp_c"], f"temperatures[{n}].temp_c")
        if self.kept and fitted:
            raise NotMeasured("the fitted engine carries no heat: `temperatures` are for the box engine")
        heatless = k is None and not (heat or materials or exchanging or temperatures or any(
            isinstance(v, dict) for v in (sides or {}).values()))
        for name in self.names:
            if heatless:                        # nothing makes heat, so nothing asks how it is conducted
                self.k.append(1.0)
                continue
            own = materials.get(name) or {}
            value = own.get("k_w_mk", k)
            label = f"materials[{name}].k_w_mk" if "k_w_mk" in own else "k_w_mk"
            self.figures[label] = stated(value, own.get("k_source") or own.get("source") or k_source
                                         or source, label, "W/(m K)")
            self.k.append(self.figures[label][0])
        unknown = sorted(set(materials) - set(self.names))
        if unknown:
            raise NotMeasured(f"`materials` names {unknown[0]!r}, which is not one of the bodies "
                              f"{self.names}")
        self.joints = {}
        for a, b, r, figures in parse_contacts(contacts, self.names, source):
            self.joints[self.names.index(a), self.names.index(b)] = r
            self.figures.update(figures)

        self.heat = []
        for n, row in enumerate(_entries(heat, "heat", ("body", "box", "heat_w"))):
            if (row.get("body") is None) == (row.get("box") is None) or row.get("heat_w") is None:
                raise NotMeasured(f"heat[{n}] is {{body, heat_w}}, or {{box, heat_w}} for heat made in "
                                  f"the fluid there")
            w = _number(row["heat_w"], f"heat[{n}].heat_w")
            if row.get("body") is not None:
                if row["body"] not in self.names:
                    raise NotMeasured(f"heat[{n}] names the body {row['body']!r}, which is not one of "
                                      f"{self.names}")
                self.heat.append((self.names.index(row["body"]), None, w))
            else:
                self.heat.append((None, _box(row["box"], f"heat[{n}].box"), w))

        self.sides, self.held = {}, {}
        for key, value in (sides or {}).items():
            at = _side(key, "sides")
            if isinstance(value, dict) and set(value) == {"temp_c"}:
                self.held[at] = _number(value["temp_c"], f"sides.{key}.temp_c")
                self.sides[at] = vf.WALL
            elif str(value).strip().lower() in KINDS:
                self.sides[at] = KINDS[str(value).strip().lower()]
            else:
                raise NotMeasured(f"`sides` gives each side one of {', '.join(KINDS)} or {{temp_c}}; a "
                                  f"side not named is a wall that passes no heat")
        self.openings = []
        for n, row in enumerate(_entries(openings, "openings", ("side", "box"))):
            self.openings.append((_side(row.get("side"), f"openings[{n}].side"),
                                  None if row.get("box") is None
                                  else _box(row["box"], f"openings[{n}].box"), n))
        self.fans = [self._fan(n, row, source) for n, row in enumerate(_entries(
            fans, "fans", ("name", "side", "box", "direction", "blows", "flow_m3_h", "flow_source",
                           "curve", "temp_c")))]
        self.losses = []
        for n, row in enumerate(_entries(resistances, "resistances", ("box", "pressure_pa",
                                                                      "at_speed_m_s", "source"))):
            label = f"resistances[{n}]"
            src = row.get("source") or source
            p = stated(row.get("pressure_pa"), src, f"{label}.pressure_pa", "Pa")
            v = stated(row.get("at_speed_m_s"), src, f"{label}.at_speed_m_s", "m/s")
            self.figures.update({f"{label}.pressure_pa": p, f"{label}.at_speed_m_s": v})
            self.losses.append((_box(row.get("box"), f"{label}.box"), p[0], v[0]))
        self.boxes = [model.bbox(s) for s in self.shapes]
        self.boxes = [(np.array([b.XMin, b.YMin, b.ZMin]), np.array([b.XMax, b.YMax, b.ZMax]))
                      for b in self.boxes]
        self.warnings = []
        self.moving = [self._moving(n, row) for n, row in enumerate(_entries(
            moving, "moving", ("side", "body", "faces", "velocity_m_s", "rpm", "axis", "at")))]
        self.regions, self.fine = [], []        # and whose each is: a body's number, or None
        self.layers, self.skins = {}, {}        # {body: `layers` as stated}, {body: its own cell, mm}
        for n, row in enumerate(_entries(detail, "detail", (
                "body", "box", "faces", "cell_mm", "level", "wake", "layers", "why"))):
            self._detail(n, row)
        makes = any(w for _, _, w in self.heat) or self.held or self.kept
        if buoyancy is None:
            buoyancy = not self.fans and not self.discs and (bool(makes) or not self.moving)
        self.expansion = self.fluid.expansion if buoyancy else 0.0
        if buoyancy and not self.expansion:
            raise NotMeasured("buoyancy needs the fluid's `expansion_per_k`")
        if buoyancy and not (self.fans or self.discs or makes or self.moving):
            raise NotMeasured("nothing moves the fluid: give `fans`, `discs`, `heat` for it to rise from, or a "
                              "`moving` wall")
        #: the forces are what is asked, so they are what must have settled
        self.pushing = bool(self.regions or self.moving or not (makes or exchanging))
        #: something here can be warmer than what comes in
        self.warms = bool(makes or any(f["temp"] != self.inlet for f in self.fans))
        self.incoming = turbulence if fitted and isinstance(turbulence, dict) else None
        if self.incoming is None and turbulence not in (None, "auto", "laminar"):
            raise NotMeasured("`turbulence` is \"auto\" (a model where a passage's Reynolds number "
                              "passes 2300) or \"laminar\"" + (
                                  ", or {intensity, viscosity_ratio}: how turbulent what comes in is" if fitted else ""))
        self.turbulent = turbulence != "laminar"

    def _fan(self, n, row, source):
        label = str(row.get("name") or f"fans[{n}]")
        box = None if row.get("box") is None else _box(row["box"], f"fans[{n}].box")
        if row.get("side") is not None:
            axis, end = _side(row["side"], f"fans[{n}].side")
            blows = str(row.get("blows") or "in").strip().lower()
            if blows not in ("in", "out"):
                raise NotMeasured(f"fans[{n}].blows is \"in\" (the default) or \"out\"")
            sign = (1 if end == 0 else -1) * (1 if blows == "in" else -1)
        else:
            if box is None or row.get("direction") is None:
                raise NotMeasured(f"fans[{n}] needs a `side` of the domain, or for a fan inside it a "
                                  f"`box` and a `direction`")
            way = np.array(direction(row["direction"], f"fans[{n}].direction"))
            if np.count_nonzero(way) != 1:
                raise NotMeasured(f"fans[{n}].direction must be along x, y or z")
            axis, end = int(np.flatnonzero(way)[0]), None
            sign = int(np.sign(way[axis]))
        if (row.get("flow_m3_h") is None) == (row.get("curve") is None):
            raise NotMeasured(f"fans[{n}] needs `flow_m3_h`, or the fan's `curve`: one of them")
        curve = None
        if row.get("curve") is not None:
            got = Curve(row["curve"], source)
            self.figures[f"fans[{n}].curve"] = got.figure
            q, p = (np.array(x) for x in zip(*got.points))
            start = float(q[-1]) * 0.6

            def curve(rise, q=q, p=p):
                return float(np.interp(rise, p[::-1], q[::-1])) / 3600
        else:
            figure = stated(row["flow_m3_h"], row.get("flow_source") or source,
                            f"fans[{n}].flow_m3_h", "m3/h")
            self.figures[f"fans[{n}].flow_m3_h"] = figure
            start = figure[0]
        temp = self.inlet if row.get("temp_c") is None else _number(row["temp_c"], f"fans[{n}].temp_c")
        return {"name": label, "axis": axis, "end": end, "sign": sign, "box": box, "curve": curve,
                "flow": start / 3600, "temp": temp, "said": row.get("curve") is not None,
                "points": (q / 3600, p) if curve else None}     # m3/s, Pa

    def _named(self, name, label):
        if name not in self.names:
            raise NotMeasured(f"{label} names the body {name!r}, which is not one of {self.names}")
        return self.names.index(name)

    def _faces(self, value, label):
        """{body number: [its faces' numbers]} the selectors pick, `Body:faces(...)` for one of
        several bodies."""
        out = {}
        for text in selectors(value, label):
            head = text.split("(", 1)[0]
            if ":" in head:
                name, text = text.split(":", 1)
                b = self._named(name.strip(), label)
            elif len(self.names) == 1:
                b = 0
            else:
                raise NotMeasured(f"`{label}` starts with the body's name and a colon, such as "
                                  f"{self.names[0]}:{text}")
            sel = pick.resolve(self.shapes[b], text.strip(), "faces",
                               model.get_body(self.names[b]), label)
            out.setdefault(b, []).extend(i for i in sel.ids if i not in out.get(b, []))
        return out

    def _where(self, row, label, kinds):
        given = [k for k in kinds if row.get(k) not in (None, "", [])]
        if len(given) != 1:
            raise NotMeasured(f"{label} needs one of {', '.join(f'`{k}`' for k in kinds)}")
        return given[0]

    def _moving(self, n, row):
        """One wall that runs along itself: {what, where, velocity m/s, spin rad/s, about mm}."""
        label = f"moving[{n}]"
        kind = self._where(row, label, ("side", "body", "faces"))
        turns = row.get("rpm") is not None
        if turns == (row.get("velocity_m_s") is not None):
            raise NotMeasured(f"{label} needs `velocity_m_s` [x, y, z], or `rpm` with `axis` and `at`: "
                              f"one of them")
        out = {"kind": kind, "velocity": np.zeros(3), "spin": np.zeros(3), "about": self.lo.copy(),
               "round": None, "rpm": None}
        if kind == "side":
            out["where"] = _side(row["side"], f"{label}.side")
            out["what"] = " ".join(str(row["side"]).lower().split())
            if self.sides.get(out["where"], vf.WALL) != vf.WALL:
                raise NotMeasured(f"{label}: the side {out['what']} is not a wall, so there is nothing "
                                  f"there to move")
        elif kind == "body":
            out["where"], out["what"] = self._named(row["body"], label), row["body"]
        else:
            out["where"] = self._faces(row["faces"], f"{label}.faces")
            out["what"] = row["faces"]
        if not turns:
            v = row["velocity_m_s"]
            if not isinstance(v, (list, tuple)) or len(v) != 3:
                raise NotMeasured(f"`{label}.velocity_m_s` is [x, y, z] in m/s")
            out["velocity"] = np.array([_number(x, f"{label}.velocity_m_s") for x in v])
            if kind == "side" and out["velocity"][out["where"][0]]:
                raise NotMeasured(f"{label}: a side runs along itself, so its speed along "
                                  f"{'xyz'[out['where'][0]]} must be 0 (what blows through a side is a "
                                  f"`fans` entry)")
            return out
        if row.get("axis") is None:
            raise NotMeasured(f"{label} needs `axis`: which way it turns, by the right-hand rule")
        axis = {"x": "+x", "y": "+y", "z": "+z"}.get(str(row["axis"]).strip().lower(), row["axis"])
        axis = np.array(direction(axis, f"{label}.axis"), float)
        axis /= np.linalg.norm(axis)
        out["rpm"], out["axis"] = _number(row["rpm"], f"{label}.rpm"), axis
        out["spin"] = axis * out["rpm"] * 2 * np.pi / 60
        if row.get("at") is not None:
            out["about"] = np.array(structural.point(row["at"], f"{label}.at"))
        elif kind == "body":
            _, centre = mechanics._solid_com(self.shapes[out["where"]])
            out["about"] = np.array(centre)
        else:
            raise NotMeasured(f"{label} needs `at`: a point its axis goes through, in mm")
        for b in ([out["where"]] if kind == "body" else out["where"] if kind == "faces" else []):
            same = _same_when_turned(self.shapes[b], out["about"], axis)
            if same is not None and kind == "body":
                out["round"] = same > 0.98
            if same is not None and same <= 0.98:
                self.warnings.append(
                    f"{self.names[b]} is not round about the axis it turns on ({100 * same:.0f} % of it "
                    f"stays in place when turned): it is solved standing still with its surface running "
                    f"along itself, so what its spokes, teeth or blades push is NOT in the answer")
        return out

    def _detail(self, n, row):
        label = f"detail[{n}]"
        kind = self._where(row, label, ("body", "box", "faces"))
        if (row.get("cell_mm") is None) == (row.get("level") is None):
            raise NotMeasured(f"{label} needs `cell_mm`, or a `level`: {', '.join(fd.LEVELS)}")
        own = None
        if kind == "body":
            own = self._named(row["body"], label)
            boxes, what = [self.boxes[own]], row["body"]
        elif kind == "box":
            boxes, what = [_box(row["box"], f"{label}.box")], f"box {n + 1}"
        else:
            got = self._faces(row["faces"], f"{label}.faces")
            own = next(iter(got)) if len(got) == 1 else None
            what, boxes = ", ".join(selectors(row["faces"], label)), []
            for b, faces in got.items():
                all_ = self.shapes[b].Faces
                for i in faces:
                    x = model.bbox(all_[i])
                    boxes.append((np.array([x.XMin, x.YMin, x.ZMin]), np.array([x.XMax, x.YMax, x.ZMax])))
        lo = np.maximum(np.min([b[0] for b in boxes], 0), self.lo)
        hi = np.minimum(np.max([b[1] for b in boxes], 0), self.hi)
        if (hi < lo).any():
            raise NotMeasured(f"{label}: {what} is outside the domain")
        if row.get("cell_mm") is not None:
            cell = self.cell(row["cell_mm"], f"{label}.cell_mm")[0]
        else:
            level = str(row["level"]).strip().lower()
            if level not in fd.LEVELS:
                raise NotMeasured(f"`{label}.level` is one of {', '.join(fd.LEVELS)}")
            if not np.sort(hi - lo)[1] > 0:
                raise NotMeasured(f"{label}: {what} has no width to divide by: give `cell_mm`")
            cell = fd.level_cell(hi - lo, level)
        self.regions.append(fd.Region(lo, hi, cell, what))
        self.fine.append(own)
        if kind == "body":
            self.skins[own] = float(min(np.min(cell), self.skins.get(own, np.inf)))
        if self.fitted and row.get("layers") is not None:
            if own is None:
                raise NotMeasured(f"{label}.layers: layers are grown on a body: name it with `body`")
            self.layers[own] = row["layers"]
        elif row.get("layers") is not None:
            self.warnings.append(f"{label}.layers: box cells have no layers along a wall, so it is not "
                                 f"used here: the cells at the wall are the `cell_mm`")
        if row.get("wake"):
            self._wake(label, lo, hi, cell, what, own, row["wake"])

    def stream(self):
        """A unit step along the axis the fluid mostly comes in along, or None."""
        total = np.zeros(3)
        for f in self.fans:
            if f["end"] is not None:
                total[f["axis"]] += f["sign"] * f["flow"]
        a = int(np.abs(total).argmax())
        if not total[a] or np.sort(np.abs(total))[1] > 0.5 * abs(total[a]):
            return None
        return np.eye(3, dtype=int)[a] * int(np.sign(total[a]))

    def _wake(self, label, lo, hi, cell, what, own, wake):
        way = self.stream()
        if way is None:
            raise NotMeasured(f"{label}.wake: the fluid has no one direction here (no fan at a side "
                              f"outweighs the others): name the wake as a `box` of its own")
        size = 2 * cell if wake is True else self.cell(wake, f"{label}.wake")[0]
        others = {n: b for i, (n, b) in enumerate(zip(self.names, self.boxes)) if i != own}
        found = fd.reach_upstream((lo, hi), others, way)
        for name, (a, b) in found.items():
            self.regions.append(fd.Region(np.maximum(a, self.lo), np.minimum(b, self.hi), size,
                                          f"wake of {name} before {what}"))
            self.fine.append(None)
        if not found:
            self.warnings.append(f"{label}.wake: no body stands up the flow from {what}, so nothing was "
                                 f"made finer for it")

    def cell(self, cell_mm, label="cell_mm"):
        size = self.hi - self.lo
        if cell_mm is None:
            h = float((np.prod(size) / DEFAULT_CELLS) ** (1 / 3))
            want = np.minimum([h] * 3, size / 4)
            return want, f"chosen for about {DEFAULT_CELLS:,} cells"
        try:
            want = np.array([structural.number(v, label, positive=True) for v in (
                cell_mm if isinstance(cell_mm, (list, tuple)) else [cell_mm] * 3)])
        except ValueError as exc:
            raise NotMeasured(str(exc)) from None
        if len(want) != 3:
            raise NotMeasured(f"`{label}` is a number or [x, y, z]")
        return want, "stated"

    def edges(self, want, coarser=1.0):
        """The cells' ends along each axis: even ones of about *want* mm, or with `detail` small
        ones where they are asked for. *coarser*: all of them that much larger."""
        if not self.regions:
            n = np.maximum(np.rint((self.hi - self.lo) / (want * coarser)), 2).astype(int)
            return [np.linspace(a, b, m + 1) for a, b, m in zip(self.lo, self.hi, n)]
        out = []
        first = [b for b in self.fine if b is not None]
        order = first + [b for b in range(len(self.boxes)) if b not in first]
        for a in range(3):
            pins = [r.lo[a] for r in self.regions if r.what.startswith("box ")]
            pins += [end[a] for b in order for end in self.boxes[b]]
            out.append(fd.lines(float(self.lo[a]), float(self.hi[a]), want[a], [
                (r.lo[a], r.hi[a], min(r.cell[a], want[a])) for r in self.regions], pins, coarser))
        return out

    def case(self, want, coarser=1.0):
        """(voxel_flow.Case, the grid's facts) at about *want* mm a cell."""
        edges = self.edges(want, coarser)
        n = tuple(len(e) - 1 for e in edges)
        cells = int(np.prod(n))
        if cells > self.max_cells:
            raise NotMeasured(f"{n[0]} x {n[1]} x {n[2]} is {cells:,} cells, more than the "
                              f"{self.max_cells:,} this call allows: `max_cells` raises it "
                              f"({expected(cells)}); or give a larger `cell_mm` (one per axis if "
                              f"only one way is fine){', or in `detail`' if self.regions else ''}, a "
                              f"smaller `domain`, or half of it with a \"symmetry\" side")
        if cells > MAX_CELLS:
            big = limits.too_big(cells * BYTES_PER_CELL)
            if big:
                raise NotMeasured(f"{cells:,} cells would not fit in this computer's memory: {big}")
        wide = [np.diff(e) for e in edges]
        d = np.array([w.min() for w in wide])
        mid = [(e[:-1] + e[1:]) / 2 for e in edges]
        volume = wide[0][:, None, None] * wide[1][:, None] * wide[2]        # mm3 of each cell
        solid = np.full(n, -1)
        volumes = []
        for b, shape in enumerate(self.shapes):
            mine = cells_of(shape, edges) & (solid < 0)
            solid[mine] = b
            volumes.append(float(volume[mine].sum()))

        def within(box, skip=None):
            lo, hi = box
            pick = [np.ones(n[a], bool) if a == skip else
                    (mid[a] >= lo[a] - 1e-9) & (mid[a] <= hi[a] + 1e-9) for a in range(3)]
            return pick

        heat = np.zeros(n)
        for body, box, w in self.heat:
            if body is not None:
                mine = solid == body
                what = f"{self.names[body]} fills no cell"
            else:
                mine = np.ix_(*within(box))
                region = np.zeros(n, bool)
                region[mine] = True
                mine = region & (solid < 0)
                what = "a heated box holds no fluid cell"
            if not mine.any():
                raise NotMeasured(f"{what} at {d.min():.3g} mm: give a smaller `cell_mm`")
            heat[mine] += w * volume[mine] / volume[mine].sum()
        sides = {}
        for (axis, end) in SIDES.values():
            shape2 = [n[a] for a in range(3) if a != axis]
            sides[axis, end] = np.full(shape2, self.sides.get((axis, end), vf.WALL))
        for (axis, end), box, i in self.openings:
            if box is None:
                sides[axis, end][:] = vf.OPEN
                continue
            pick = [p for a, p in enumerate(within(box, axis)) if a != axis]
            if not (pick[0].any() and pick[1].any()):
                raise NotMeasured(f"openings[{i}].box covers no cell of its side")
            sides[axis, end][np.ix_(*pick)] = vf.OPEN
        fans = []
        for f in self.fans:
            axis = f["axis"]
            pick = [np.ones(m, bool) for m in n] if f["box"] is None else within(f["box"], axis)
            if f["end"] is not None:
                at = 0 if f["end"] == 0 else n[axis]
            else:
                at = _nearest(edges[axis][1:-1], (f["box"][0] + f["box"][1])[axis] / 2) + 1
            lists = [np.flatnonzero(p) if a != axis else np.array([at]) for a, p in enumerate(pick)]
            if any(not len(x) for x in lists):
                raise NotMeasured(f"{f['name']}: its box covers no cell")
            faces = tuple(x.ravel() for x in np.meshgrid(*lists, indexing="ij"))
            fans.append(vf.Fan(axis, f["sign"], faces, f["end"] is not None, f["flow"], f["temp"],
                               f["curve"], f["name"]))
        loss = None
        if self.losses:
            loss = np.zeros((*n, 3))
            for box, p, v in self.losses:
                at = np.ix_(*within(box))
                each = p / (0.5 * self.fluid.density * v ** 2)
                for a in range(3):
                    deep = max(wide[a][within(box)[a]].sum() / 1000, 1e-9)
                    loss[(*at, a)] += each / deep
        pushes = []
        for i, disc in enumerate(self.discs):
            at, force, _ = disc.points(float(d.min()))
            pushes.append(((at - self.lo) / 1000, force))
            disc.pushed = i
        size = tuple(w / 1000 if self.regions else float(w[0]) / 1000 for w in wide)
        case = vf.Case(solid, size, sides, self.fluid.density, self.fluid.viscosity,
                       self.fluid.k, self.fluid.cp, self.k, heat, fans, self.inlet, self.expansion,
                       turbulent=self.turbulent, loss=loss, joints=self.joints, fixed=self.held, kept=self.kept,
                       exchanging=self.exchanging, pushing=self.pushing,
                       moving=self._walls(solid, edges, mid, sides), pushes=pushes)
        return case, {"n": n, "d": d, "mid": mid, "edges": edges, "wide": wide, "volumes": volumes,
                      "solid": solid}

    def _walls(self, solid, edges, mid, sides):
        """The `moving` rows as the solver's own, in m from the domain's lowest corner."""
        out = []
        for n, row in enumerate(self.moving):
            if row["kind"] == "side" and not (np.asarray(sides[row["where"]]) == vf.WALL).any():
                raise NotMeasured(f"moving[{n}]: the side {row['what']} is not a wall anywhere, so there is "
                                  f"nothing there to move")
            more = dict(velocity=tuple(row["velocity"]), spin=tuple(row["spin"]),
                        about=tuple((row["about"] - self.lo) / 1000))
            if row["kind"] == "side" or (row["kind"] == "body" and row["round"]):
                out.append(vf.Moving(row["where"], **more))
                continue
            picked = row["where"] if row["kind"] == "faces" else {row["where"]: None}
            for b, faces in picked.items():
                where, normal = _surface(self.shapes[b], faces, solid == b, solid < 0, edges, mid)
                out.append(vf.Moving(where, normal=normal, **more))
        return out


def _nearest(line, x):
    return int(np.abs(np.asarray(line) - x).argmin())


def _same_when_turned(shape, about, axis):
    """The share of a body that is still inside it when it is turned about an axis: 1 for one
    that is round about it. None where the kernel cannot tell."""
    try:
        least = 1.0
        for angle in (137.5, 23.0):             # no regular shape comes back to itself at both
            turned = shape.copy()
            turned.rotate(App.Vector(*map(float, about)), App.Vector(*map(float, axis)), angle)
            least = min(least, shape.common(turned).Volume / shape.Volume)
        return least
    except Exception:       # noqa: BLE001 — a boolean the kernel cannot do is not an answer
        return None


def _surface(shape, faces, mine, open_, edges, mid):
    """Of the cells' faces between a body's cells (*mine*) and the fluid, those nearest to its
    CAD *faces* (all where None), and the true surface's normal at each: (three bool arrays,
    three (3, ...) arrays), as `voxel_flow.Moving` takes them."""
    least = min(float(np.diff(e).min()) for e in edges)
    points, normals, labels = [], [], []
    for i, face in enumerate(shape.Faces):
        spots, tris = face.tessellate(max(0.01, 0.1 * least))
        if not tris:
            continue
        p = np.array([(v.x, v.y, v.z) for v in spots])[np.array(tris)]
        across = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        size = np.linalg.norm(across, axis=1)
        for corner, way, s in zip(p[size > 0], across[size > 0], size[size > 0]):
            # spots over each triangle about a cell apart
            k = int(np.clip(np.ceil(np.linalg.norm(corner - np.roll(corner, 1, 0), axis=1).max() / least),
                            1, 60))
            u, v = (x.ravel() for x in np.meshgrid(np.arange(k), np.arange(k), indexing="ij"))
            keep = u + v < k
            u, v = (u[keep] + 1 / 3) / k, (v[keep] + 1 / 3) / k
            points.append(corner[0] + u[:, None] * (corner[1] - corner[0]) + v[:, None] * (corner[2] - corner[0]))
            normals.append(np.repeat((way / s)[None], len(u), 0))
            labels.append(np.full(len(u), i))
    tree, normals, labels = cKDTree(np.concatenate(points)), np.concatenate(normals), np.concatenate(labels)
    wanted = np.ones(len(shape.Faces), bool) if faces is None else np.isin(np.arange(len(shape.Faces)), faces)
    where, normal = [], []
    for t in range(3):
        body, fluid = np.moveaxis(mine, t, 0), np.moveaxis(open_, t, 0)
        hit = np.zeros([m + (x == t) for x, m in enumerate(mine.shape)], bool)
        np.moveaxis(hit, t, 0)[1:-1] = (body[:-1] & fluid[1:]) | (fluid[:-1] & body[1:])
        at = np.argwhere(hit)
        out = np.zeros((3, *hit.shape))
        if len(at):
            spots = np.stack([(edges if x == t else mid)[x][at[:, x]] for x in range(3)], 1)
            _, near = tree.query(spots, workers=vf.WORKERS)
            out[(slice(None), *at.T)] = normals[near].T
            hit[tuple(at.T)] = wanted[labels[near]]
        where.append(hit)
        normal.append(out)
    return where, normal


def _run(setup, want, deadline, coarser=1.0, start=None):
    case, grid = setup.case(want, coarser)
    solver = vf.Solver(case)
    if start is not None:
        solver.begin(start)
    return case, grid, solver, solver.run(deadline, max_steps=setup.max_steps)


def _flow(started, bodies, heat, fans, openings, sides, domain, fluid, inlet_c, k, k_source,
          materials, contacts, resistances, buoyancy, turbulence, cell_mm, probes, planes, converge,
          source, limit, pose, exchange, max_cells, max_iterations, detail, moving, discs,
          temperatures):
    seconds = structural.number(limit, "time_limit_s", positive=True)
    setup = _Setup(bodies, heat, fans, openings, sides, domain, fluid, inlet_c, k, k_source,
                   materials, contacts, resistances, buoyancy, turbulence, source, pose, bool(exchange),
                   detail, moving, discs, temperatures)
    if converge is None:                # precision was asked for, so how far it was reached is said
        converge = bool(setup.regions) and not exchange
    setup.max_cells = MAX_CELLS if max_cells is None else int(structural.number(max_cells, "max_cells",
                                                                                positive=True))
    setup.max_steps = None if max_iterations is None else int(structural.number(
        max_iterations, "max_iterations", positive=True))
    want, was = setup.cell(cell_mm)
    # the coarser of two runs goes first: it takes about a third of the finer one's time, and the
    # finer one starts from its answer
    rough = _coarser(setup, want, started + seconds * 0.35) if converge else None
    case, grid, solver, got = _run(setup, want, started + seconds * 0.9,
                                   start=rough["solver"] if rough and rough["ran"] else None)
    d, n = grid["d"], grid["n"]
    warnings, rows = list(setup.warnings), []
    for b, (name, shape, volume) in enumerate(zip(setup.names, setup.shapes, grid["volumes"])):
        mine = grid["solid"] == b
        row = {"body": name}
        if not mine.any():
            row["in_cells"] = False
            box = model.bbox(shape)
            if all(getattr(box, f"{a}Max") > setup.lo[i] and getattr(box, f"{a}Min") < setup.hi[i]
                   for i, a in enumerate("XYZ")):
                warnings.append(f"{name} is lost between the cells: give a smaller `cell_mm`")
            rows.append(row)
            continue
        off = volume / solid_props.volume(shape) - 1
        t = np.where(mine, got.temp, -np.inf)
        at = np.unravel_index(int(t.argmax()), n)
        q, area, wall = solver.wall_heat(b)
        made = float(case.heat[mine].sum()) + (solver.kept_w(b) if b in case.kept else 0.0)
        row.update(max_temp_c=round(float(t.max()), 3),
                   at_mm=[round(float(grid["mid"][a][at[a]]), 3) for a in range(3)],
                   mean_temp_c=round(float(np.average(got.temp[mine], weights=np.broadcast_to(
                       solver.vol, n)[mine])), 3), heat_made_w=round(made, 6),
                   heat_to_fluid_w=round(q, 5), wetted_mm2=round(area * 1e6, 2),
                   volume_in_cells=round(1 + off, 4))
        if wall is not None and abs(wall - setup.inlet) > 1e-3 and area:
            row["mean_h_w_m2k"] = round(q / area / (wall - setup.inlet), 4)
            row["mean_surface_c"] = round(wall, 3)
            film = 1e3 * setup.fluid.k / max(abs(row["mean_h_w_m2k"]), 1e-9)
            beside = min(float(solver.least[mine].min()) * 1e3, *(float(w.max()) for w in grid["wide"]))
            if setup.expansion and film < 1.2 * beside:
                warnings.append(f"{name}: the warm film on it is about {film:.2g} mm and its cells {beside:.2g}: too coarse for "
                                f"air that heat drives, and its heat reads LOW (a 40 mm block 40 K warm: 30 % low on cells of "
                                f"two films, 12 % at 1.3, 4 % at one). Give cells under the film's thickness round it (`detail`)")
        push, rub, _ = solver.forces(b)
        row["force_n"] = [float(f"{v:.5g}") for v in push + rub]
        row["friction_n"] = [float(f"{v:.5g}") for v in rub]
        row["cells_across"] = _across(setup, grid, b)
        box = model.bbox(shape)
        whole = all(getattr(box, f"{a}Min") >= setup.lo[i] - 1e-6
                    and getattr(box, f"{a}Max") <= setup.hi[i] + 1e-6 for i, a in enumerate("XYZ"))
        if whole and abs(off) > 0.15:
            warnings.append(f"{name} is {100 * abs(off):.0f} % {'larger' if off > 0 else 'smaller'} in "
                            f"cells than it is: give a smaller `cell_mm`")
        rows.append(row)
    narrow = solver.fluid & (solver.half < 1.75 * solver.least)
    share = float((narrow * solver.vol).sum() / (solver.fluid * solver.vol).sum())
    if share > 0.1:
        warnings.append(f"{100 * share:.0f} % of the fluid is in passages under four cells wide, where the "
                        f"flow is not resolved: a smaller `cell_mm`, one pitch between \"symmetry\" sides, "
                        f"or a `resistances` box with `cooling`'s pressure for the fins")
    if not got.settled:
        warnings.insert(0, f"the flow had not settled when the time ran out ({got.steps} steps, still "
                           f"moving {100 * got.moving:.2g} %): do not trust the numbers; give a longer "
                           f"`time_limit_s` (or `max_iterations`, if the steps are what ran out) or a "
                           f"larger `cell_mm`")
        still = {setup.names[b]: float(np.linalg.norm(v) / max(np.linalg.norm(sum(solver.forces(b)[:2])), 1e-30))
                 for b, v in solver.unsteady.items()}
        if still:
            warnings.insert(1, "by how much each body's mean force still moved: " + ", ".join(
                f"{name} {100 * v:.2g} %" for name, v in still.items()))
    elif got.swinging:
        warnings.append("the flow never stands still (wakes swing): the figures are of its mean over "
                        "time")
    f = got.heat
    made, left = f["made_w"], f["carried_w"] + f["held_w"]
    closes = not setup.warms or \
        abs(made - left) <= 0.01 * max(abs(made), abs(f["carried_w"]), abs(f["held_w"]), 1e-6)
    if not closes:
        warnings.insert(0, f"the heat made ({made:.4g} W) does not equal the heat carried away "
                           f"({left:.4g} W): do not trust the temperatures")
    if got.mass_error > 0.01:
        warnings.insert(0, f"flow is lost between cells ({100 * got.mass_error:.2g} %): do not trust the "
                           f"numbers")
    fan_rows = [{"name": fan.name, "flow_m3_h": round(fan.flow * 3600, 5),
                 "pressure_rise_pa": round(fan.rise, 5),
                 "set_by": "its curve" if fan.curve else "stated"} for fan, _, _ in solver.fans]
    speed = np.sqrt(sum((0.5 * (np.take(u, range(n[a]), a) + np.take(u, range(1, n[a] + 1), a))) ** 2
                        for a, u in enumerate(got.u)))
    warm = [r for r in rows if "max_temp_c" in r]
    hot = max(warm, key=lambda r: r["max_temp_c"]) if warm else None
    names, said = estimate_words(setup.figures)
    out = {"measured": True, "status": "MEASURED", "settled": got.settled, "bodies": rows,
           "fans": fan_rows, "flow_m3_h": round(f["flow_m3_s"] * 3600, 5),
           "outlet_c": None if f["out_c"] is None else round(f["out_c"], 4),
           "fastest_m_s": round(float(speed.max()), 5),
           "heat_balance": {"made_w": round(made, 6), "carried_w": round(f["carried_w"], 6),
                            "through_held_sides_w": round(f["held_w"], 6), "closes": bool(closes)},
           "turbulent_share": round(got.turbulent_share, 3),
           "sides": _sides(solver, got),
           "grid": {"cells": list(n), "cell_mm": [round(float(v), 4) for v in d], "size_was": was,
                    "steps": got.steps, "still_moving": float(f"{got.moving:.3g}"),
                    "domain_mm": [[round(float(v), 4) for v in p] for p in (setup.lo, setup.hi)],
                    "solve_seconds": round(got.seconds, 2)},
           "fluid": setup.fluid.answer(),
           "inputs": {key: {"value": v[0], "source": v[2]} for key, v in setup.figures.items()},
           "estimates": names, "warnings": warnings,
           "assumptions": list(ASSUMPTIONS) + ([said] if said else [])}
    cells = int(np.prod(n))
    if setup.regions:
        out["grid"]["largest_cell_mm"] = [round(float(w.max()), 4) for w in grid["wide"]]
        out["detail"] = [{"what": r.what, "box": [[round(float(v), 4) for v in p] for p in (r.lo, r.hi)],
                          "cell_mm": [round(float(v), 4) for v in np.minimum(r.cell, want)]}
                         for r in setup.regions]
    if setup.moving:
        out["moving"] = _moved(setup, solver)
    if setup.discs:
        out["discs"], more = air_disc.rows(setup.discs, solver, setup.lo, float(d.min()))
        warnings += more
        out["assumptions"].append(air_disc.WORDS)
    if cells > MAX_CELLS:
        out["cost"] = {"cells": cells, "default_most": MAX_CELLS, "expected": expected(cells),
                       "solve_seconds": round(got.seconds, 2)}
    turned = _joints(setup, solver)
    if turned:
        out["joints"] = turned
    if setup.pose is not None:
        out["pose"] = {k: round(float(v), 6) for k, v in setup.pose.wanted.items()}
    if exchange:
        if setup.expansion and not setup.kept:
            raise NotMeasured("`exchange` of a flow that heat drives is only right at the temperatures it is solved at: "
                              "say them with `temperatures` [{body, temp_c}]. In `simulate` \"coupled\", make each "
                              "\"=heat.<body>.mean\", with a `grid` over it")
        matrix, fixed = solver.exchange()
        out["exchange"] = {
            "bodies": list(setup.names), "room_c": setup.inlet,
            "w_per_k": [[float(f"{v:.6g}") for v in line] for line in matrix],
            "fixed_w": [float(f"{v:.6g}") for v in fixed],
            "wetted_mm2": [r.get("wetted_mm2", 0.0) for r in rows]}
        if setup.expansion:
            out["exchange"]["right_at_c"] = {setup.names[b]: t for b, t in setup.kept.items()}
    if hot:
        out["max_temp_c"], out["hottest_body"] = hot["max_temp_c"], hot["body"]
    if setup.expansion:
        out["assumptions"].append("warm fluid rises (Boussinesq: the density changes only in its "
                                  "weight); Z is up")
    if probes:
        out["probes"] = [_probe(p, i, grid, got, setup, solver) for i, p in enumerate(probes)]
    if planes:
        out["planes"] = [_plane(p, i, setup, solver, got, grid) for i, p in enumerate(planes)]
    if converge:
        out["convergence"] = _converge(setup, out, rough, solver, grid)
        warnings.append(out["convergence"]["summary"])
        warnings += out["convergence"].pop("warnings", [])
    else:
        warnings.append("solved on one grid: converge=true solves a coarser one too and says how far "
                        "the figures move")
    out["summary"] = (
        ("" if got.settled else "NOT SETTLED: ")
        + (f"hottest {hot['max_temp_c']:.1f} C in {hot['body']}; " if hot and setup.warms else "")
        + ("" if setup.warms else "".join(f"{r['body']} {r['force_n']} N; " for r in warm))
        + f"{out['flow_m3_h']:.4g} m3/h through"
        + (f", leaving at {out['outlet_c']:.1f} C" if out["outlet_c"] is not None and setup.warms else "")
        + "".join(f"; {r['name']} {r['flow_m3_h']:.4g} m3/h at {r['pressure_rise_pa']:.3g} Pa"
                  for r in fan_rows)
        + "".join(f"; {r['name']} pushes {r['thrust_n']:.4g} N, {r['through_m_s']:.3g} m/s through it"
                  for r in out.get("discs", []))
        + "".join(f"; {r['words']}" for r in out.get("convergence", {}).get("bodies", []))
        + f"; {n[0]} x {n[1]} x {n[2]} cells of {', '.join(f'{v:.3g}' for v in d)} mm"
        + (" and up" if setup.regions else "")
        + (f"; resting on the caller's own estimate of {', '.join(names)}" if names else ""))
    field_keep.flow(setup, grid, got, out)
    air_load.keep_box(setup, solver, out)
    return out


def _joints(setup, solver):
    """What the fluid turns (or pushes) each joint with, positive toward a larger value: a load
    from outside, on every part the joint carries."""
    if setup.pose is None:
        return []
    out = []
    outboard = mechanics._outboard(setup.pose.scene)
    for name, parts in outboard.items():
        record = setup.pose.scene.joints[name]
        if record["motion"] not in ("revolute", "slider", "cylindrical"):
            continue
        origin, axis = mechanics.joint_frame(setup.pose, name)
        total, moment = np.zeros(3), np.zeros(3)
        for b, body in enumerate(setup.names):
            if setup.pose.part_of(body) in parts:
                push, rub, turn = solver.forces(b, (np.array(origin) - setup.lo) / 1000)
                total += push + rub
                moment += turn
        slides = record["motion"] == "slider"
        out.append({"joint": name, "load": float(f"{float(np.dot(total if slides else moment, axis)):.5g}"),
                    "unit": "N" if slides else "N*m"})
    return out


def _across(setup, grid, b):
    """Cells across a body the way it is thinnest, where it stands; an axis along which it runs
    right through the domain has no ends to resolve. None where all three do."""
    lo, hi = setup.boxes[b]
    out = []
    for a in range(3):
        if lo[a] <= setup.lo[a] + 1e-6 and hi[a] >= setup.hi[a] - 1e-6:
            continue
        low, high = max(lo[a], setup.lo[a]), min(hi[a], setup.hi[a])
        mid = grid["mid"][a]
        inside = (mid > low) & (mid < high)
        cell = grid["wide"][a][inside].min() if inside.any() else grid["wide"][a][_nearest(mid, (low + high) / 2)]
        out.append((high - low) / cell)
    return round(float(min(out)), 1) if out else None


def _moved(setup, solver):
    """What the fluid does to each moving wall, and what it takes to keep it moving."""
    out = []
    for row in setup.moving:
        said = {"what": row["what"]}
        if row["rpm"] is None:
            said["velocity_m_s"] = [float(v) for v in row["velocity"]]
        else:
            said.update(rpm=row["rpm"], axis=[round(float(v), 6) for v in row["axis"]],
                        at_mm=[round(float(v), 4) for v in row["about"]])
        if row["kind"] == "body":
            push, rub, turn = solver.forces(row["where"], (row["about"] - setup.lo) / 1000)
            if row["rpm"] is None:
                said["drive_w"] = float(f"{-float(np.dot(push + rub, row['velocity'])):.4g}")
            else:
                torque = float(np.dot(turn, row["axis"]))
                said["fluid_torque_nm"] = float(f"{torque:.4g}")
                said["drive_w"] = float(f"{-float(np.dot(turn, row['spin'])):.4g}")
                said["round"] = row["round"]
        out.append(said)
    return out


def _sides(solver, got):
    """What passes each side of the domain that is not shut, m3/h."""
    out = {}
    for key, (axis, end) in SIDES.items():
        q = np.moveaxis(got.u[axis] * solver.area[axis], axis, 0)[-1 if end else 0]
        q = q * (1 if end else -1) * 3600
        if q.any():
            out[key] = {"out_m3_h": round(float(q[q > 0].sum()), 5),
                        "in_m3_h": round(float(-q[q < 0].sum()), 5)}
    return out


def _probe(p, i, grid, got, setup, solver):
    p = p.get("point") if isinstance(p, dict) else p
    try:
        x = np.array(structural.point(p, f"probes[{i}]"))
    except ValueError as exc:
        raise NotMeasured(str(exc)) from None
    at = np.array([np.searchsorted(e, v, "right") - 1 for e, v in zip(grid["edges"], x)])
    if (at < 0).any() or (at >= grid["n"]).any():
        return {"point_mm": x.tolist(), "outside_the_domain": True}
    at = tuple(int(v) for v in at)
    b = int(grid["solid"][at])
    row = {"point_mm": x.tolist(), "in": setup.names[b] if b >= 0 else "the fluid",
           "temp_c": round(float(got.temp[at]), 3)}
    if b < 0:
        row["velocity_m_s"] = [round(float(0.5 * (u[at] + u[tuple(
            v + (a == j) for j, v in enumerate(at))])), 5) for a, u in enumerate(got.u)]
        row["pressure_pa"] = round(float(got.p[at]), 5)
    return row


def _plane(p, i, setup, solver, got, grid):
    """Flow both ways across a plane {axis, at_mm}: what goes back is recirculation."""
    if not isinstance(p, dict) or str(p.get("axis", "")).lower() not in tuple("xyz"):
        raise NotMeasured(f"planes[{i}] is {{axis: \"x\" | \"y\" | \"z\", at_mm}}")
    a = "xyz".index(str(p["axis"]).lower())
    at = _nearest(grid["edges"][a], _number(p.get("at_mm"), f"planes[{i}].at_mm"))
    q = np.moveaxis(got.u[a] * solver.area[a], a, 0)[at] * 3600
    if setup.moving:                    # a turning body's own steps are not the fluid's flow
        shut = np.moveaxis(~solver.fluid, a, 0)
        q = np.where(shut[max(at - 1, 0)] | shut[min(at, grid["n"][a] - 1)], 0, q)
    t = np.moveaxis(got.temp, a, 0)
    t = 0.5 * (t[max(at - 1, 0)] + t[min(at, grid["n"][a] - 1)])
    move = float(np.abs(q).sum())
    return {"axis": "xyz"[a], "at_mm": round(float(grid["edges"][a][at]), 4),
            "forward_m3_h": round(float(q[q > 0].sum()), 5), "back_m3_h": round(float(-q[q < 0].sum()), 5),
            "mean_temp_c": round(float((np.abs(q) * t).sum() / move), 3) if move else None}


def _coarser(setup, want, deadline):
    """The same on cells 1.4 times larger, everywhere."""
    try:
        _, grid, solver, got = _run(setup, want, deadline, fd.COARSER)
    except (vf.Broken, NotMeasured) as exc:
        return {"ran": False, "why": str(exc)}
    return {"ran": True, "grid": grid, "solver": solver, "got": got}


def _slanted(shape):
    """The share of a body's skin that faces along none of the axes: a staircase in box cells."""
    box = model.bbox(shape)
    points, tris = shape.tessellate(max(0.01, 0.01 * box.DiagonalLength))
    p = np.array([(v.x, v.y, v.z) for v in points])[np.array(tris)]
    across = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    size = np.linalg.norm(across, axis=1)
    return float(size[np.abs(across).max(1) < 0.9999 * size].sum() / size.sum())


def _figures(setup, grid, solver, temp):
    """{body: what `flow_detail.trust` compares} of one solved grid."""
    out = {}
    for b, name in enumerate(setup.names):
        mine = grid["solid"] == b
        if mine.any():
            push, rub, _ = solver.forces(b)
            out[name] = {"force": push + rub, "across": _across(setup, grid, b),
                         "slanted": _slanted(setup.shapes[b]), "unsteady": solver.unsteady.get(b),
                         "rise": float(temp[mine].max()) - setup.inlet if setup.warms else None}
    return out


def _parts(setup, rough, solver, grid):
    """What each body's own figures can be trusted to, and what bears on that: a flow that had
    not settled, a fine body in the wake of a rough one."""
    fine = _figures(setup, grid, solver, solver.temp)
    coarse = _figures(setup, rough["grid"], rough["solver"], rough["solver"].temp)
    largest = max([float(np.linalg.norm(f["force"])) for f in fine.values()], default=0.0)
    rows, warnings = [], []
    for name, figures in fine.items():
        if name not in coarse:
            rows.append({"body": name, "verdict": "not known",
                         "words": f"{name}: lost between the coarser cells, so nothing says how good it is"})
            continue
        rows.append(fd.trust(name, figures, coarse[name], largest))
    across = {name: f["across"] for name, f in fine.items()}
    for b in sorted({b for b in setup.fine if b is not None}):
        name = setup.names[b]
        rougher = [i for i, other in enumerate(setup.names) if other in fine and i != b
                   and i not in setup.fine and across[other] and across[other] < 1.5 * (across.get(name) or 0)]
        if name not in fine or not rougher:
            continue
        shares = {setup.names[i]: s for i, s in solver.came_past(b, rougher).items() if s >= 0.1}
        row = next(r for r in rows if r["body"] == name)
        if shares:
            row["air_came_past"] = {k: round(v, 2) for k, v in shares.items()}
        way = setup.stream()
        for other, s in shares.items():
            if any(r.what == f"wake of {other} before {name}" for r in setup.regions):
                continue
            o = setup.names.index(other)
            text = (f"{name} stands in what {other} leaves behind it ({100 * s:.0f} % of the fluid round it "
                    f"came past there), and {other} is only {across[other]:g} cells across: the two grids "
                    f"share that roughness, so {name} may be further off than they say")
            box = fd.reach_upstream(setup.boxes[b], {other: setup.boxes[o]}, way) if way is not None else {}
            if box:
                a, z = (np.clip(p, setup.lo, setup.hi) for p in box[other])
                region = setup.regions[setup.fine.index(b)]
                text += (f". `wake: true` in its `detail` makes the way between finer; so does "
                         f"{{\"box\": {[[round(float(v), 2) for v in p] for p in (a, z)]}, \"cell_mm\": "
                         f"{float(2 * region.cell.min()):.3g}}}, and finer cells on {other} itself")
            warnings.append(text)
    return rows, warnings


def _converge(setup, fine, rough, solver, sharp):
    """The same on cells 1.4 times larger: how far the figures moved."""
    if not rough["ran"]:
        return {"ran": False, "converged": False,
                "summary": f"not checked on a second grid: the coarser one could not be solved "
                           f"({rough['why']})"}
    grid, got = rough["grid"], rough["got"]
    out = {"ran": True, "cell_mm": [round(float(v), 4) for v in grid["d"]], "settled": got.settled}
    out["bodies"], out["warnings"] = _parts(setup, rough, solver, sharp)
    if out["bodies"]:
        out["not_seen"] = fd.NOT_SEEN
        if any("slanted_share" in r for r in out["bodies"]):
            out["staircase"] = fd.STAIRS
    words, moved = [], 0.0
    if fine.get("max_temp_c") is not None and setup.warms:
        solid = grid["solid"] >= 0
        t = float(got.temp[solid].max()) if solid.any() else setup.inlet
        rise = max(abs(fine["max_temp_c"] - setup.inlet), 1e-6)
        moved = abs(t - fine["max_temp_c"]) / rise
        out["max_temp_c"] = round(t, 3)
        words.append(f"hottest {fine['max_temp_c'] - t:+.3g} C ({100 * moved:.2g} % of its rise)")
    q = got.heat["flow_m3_s"] * 3600
    if any(f["curve"] for f in setup.fans) and q:
        change = abs(fine["flow_m3_h"] / q - 1)
        moved = max(moved, change)
        words.append(f"flow {100 * (fine['flow_m3_h'] / q - 1):+.2g} %")
    out["moved"], out["converged"] = round(moved, 5), bool(got.settled and moved < 0.1)
    if setup.pushing and out["bodies"]:
        good = [r["body"] for r in out["bodies"] if r["verdict"] == "good"]
        if not setup.warms:             # a temperature is judged by its own change, above
            out["converged"] = bool(out["converged"] and len(good) == len(out["bodies"]))
        words.append(f"{len(good)} of {len(out['bodies'])} bodies good to {100 * fd.GOOD:.0f} % "
                     f"(`convergence.bodies` has each)")
    out["summary"] = ("from cells 1.4 times larger to these: " + (", ".join(words) or "nothing to compare")
                      + ("" if out["converged"] else "; the coarser grid had not settled"
                         if not got.settled else "; not every figure asked for is settled: smaller cells "
                         "where it matters" if setup.pushing else "; NOT CONVERGED: give smaller cells"))
    return out
