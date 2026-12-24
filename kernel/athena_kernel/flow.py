"""`flow`: air or a coolant moving round the design's own bodies, solved in three dimensions,
with the heat it carries off them (docs/sim/cooling.md).

    flow(bodies, heat, fans, openings, sides, ...)

This is the one query that finds the film coefficient and the air's temperature at each body
instead of being told them: recirculation, a second chip in the first one's warm air, a fan
settling on its curve against what the box resists. The bodies are cut into box cells here;
`voxel_flow.py` solves them. A `mechanics.QUERIES` entry: it READS AND NEVER WRITES."""
from __future__ import annotations

import time

import numpy as np

from . import fluids, limits, mechanics, model, structural
from . import voxel_flow as vf
from .cooling import Curve
from .model import KernelError
from .stress_inputs import NotMeasured, estimate_words, not_measured, stated
from .thermal_inputs import _entries, _number
from .thermal_more_inputs import direction, parse_contacts

DEFAULT_CELLS = 30_000
#: The most cells a call is solved with unless it says `max_cells`.
MAX_CELLS = 200_000
DEFAULT_SECONDS = 90.0
#: Measured 2026-12-24 on a 16 GB Apple-silicon Mac (a box with a block in it, one fan): peak
#: memory and the seconds one solver step takes, per cell: 4.2 kB and 1.3 us at 200,000 cells,
#: 2.2 kB and 3.2 us at 819,000 (the machine then compressing its memory). The memory is taken
#: at the larger. A run takes some hundreds of steps.
BYTES_PER_CELL = 4500.0
SECONDS_PER_CELL_STEP = (1.3e-6, 3.2e-6)


def expected(cells):
    """What a grid of *cells* is expected to cost, from the measurement above."""
    low, high = SECONDS_PER_CELL_STEP
    return (f"up to about {cells * BYTES_PER_CELL / 1e9:.2g} GB and {cells * low:.2g} to "
            f"{cells * high:.2g} s a step, so {200 * cells * low:.0f} to {800 * cells * high:.0f} s "
            f"for 200 to 800 steps (measured on one 16 GB Apple-silicon Mac)")
SIDES = {f"{end} {a}": (n, e) for n, a in enumerate("xyz") for e, end in enumerate(("min", "max"))}
KINDS = {"wall": vf.WALL, "open": vf.OPEN, "symmetry": vf.SLIP}
ASSUMPTIONS = (
    "steady flow of an incompressible fluid whose properties are those at `inlet_c`",
    "the bodies are made of box cells: a slanted or round face is a staircase of the right place "
    "and a larger area, and what is thinner than a cell may be lost (each body's volume in cells "
    "is compared with its own)",
    "bodies conduct, and touch perfectly except where `contacts` says otherwise; no radiation",
    "a fan is an even flow through its faces, with no swirl and no hub",
    "`force_n` is the pressure and friction on the cells' faces: the pressure's part sees the right "
    "frontal area, but where the flow leaves a round body is not resolved",
    "turbulence is LVEL, a wall-distance model for crowded boxes: right to about 10 to 25 % on "
    "the channels it was checked on, not a prediction to design a margin away with",
)


def flow(bodies=None, heat=None, fans=None, openings=None, sides=None, domain=None, fluid=None,
         inlet_c=None, k_w_mk=None, k_source=None, materials=None, contacts=None, resistances=None,
         buoyancy=None, turbulence=None, cell_mm=None, probes=None, planes=None, converge=False,
         source=None, time_limit_s=DEFAULT_SECONDS, pose=None, exchange=False, max_cells=None,
         max_iterations=None):
    """See the module's own words and docs/sim/cooling.md."""
    started = time.monotonic()
    said = {"assumptions": list(ASSUMPTIONS)}
    try:
        out = _flow(started, bodies, heat, fans, openings, sides, domain, fluid, inlet_c, k_w_mk,
                    k_source, materials, contacts, resistances, buoyancy, turbulence, cell_mm,
                    probes, planes, converge, source, time_limit_s, pose, exchange, max_cells,
                    max_iterations)
    except NotMeasured as exc:
        return {**not_measured(exc.args[0]), **said}
    except vf.Broken as exc:
        return {**not_measured(str(exc)), **said}
    except (KernelError, ValueError) as exc:
        return {**not_measured(str(exc)), **said}
    out["seconds"] = round(time.monotonic() - started, 2)
    return out


def cells_of(shape, origin, d, n):
    """Which cells' centres lie inside the solids of *shape*: rays along z, crossings counted."""
    out = np.zeros(n, bool)
    d = np.asarray(d, float)
    # a hair off the grid keeps rays off edges and vertices
    x0 = np.asarray(origin, float) + d * (0.5 + np.array([1.234567e-4, 2.345678e-4, 0]))
    for solid in shape.Solids:
        points, tris = solid.tessellate(max(0.01, 0.05 * float(d.min())))
        if not tris:
            continue
        p = (np.array([(v.x, v.y, v.z) for v in points]) - x0) / d      # in cells
        cross = np.zeros((n[0], n[1], n[2] + 1), bool)
        for a, b, c in p[np.array(tris)]:
            lo, hi = np.minimum(np.minimum(a, b), c), np.maximum(np.maximum(a, b), c)
            i = np.arange(max(0, int(np.ceil(lo[0]))), min(n[0] - 1, int(np.floor(hi[0]))) + 1)
            j = np.arange(max(0, int(np.ceil(lo[1]))), min(n[1] - 1, int(np.floor(hi[1]))) + 1)
            if not len(i) or not len(j):
                continue
            area = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
            if abs(area) < 1e-12:
                continue
            gx, gy = np.meshgrid(i, j, indexing="ij")
            u = ((b[1] - c[1]) * (gx - c[0]) + (c[0] - b[0]) * (gy - c[1])) / area
            v = ((c[1] - a[1]) * (gx - c[0]) + (a[0] - c[0]) * (gy - c[1])) / area
            inside = (u >= 0) & (v >= 0) & (u + v <= 1)
            z = (u * a[2] + v * b[2] + (1 - u - v) * c[2])[inside]
            k = np.clip(np.ceil(z), 0, n[2]).astype(int)
            # two crossings may share a cell, so each flips it
            np.logical_xor.at(cross, (gx[inside], gy[inside], k), True)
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
                 exchanging=False):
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
        for name in self.names:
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
        if buoyancy is None:
            buoyancy = not self.fans
        self.expansion = self.fluid.expansion if buoyancy else 0.0
        if buoyancy and not self.expansion:
            raise NotMeasured("buoyancy needs the fluid's `expansion_per_k`")
        if buoyancy and not self.fans and not any(w for _, _, w in self.heat) and not self.held:
            raise NotMeasured("nothing moves the fluid: give `fans`, or `heat` for it to rise from")
        if turbulence not in (None, "auto", "laminar"):
            raise NotMeasured("`turbulence` is \"auto\" (a model where a passage's Reynolds number "
                              "passes 2300) or \"laminar\"")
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
                "flow": start / 3600, "temp": temp, "said": row.get("curve") is not None}

    def cell(self, cell_mm):
        size = self.hi - self.lo
        if cell_mm is None:
            h = float((np.prod(size) / DEFAULT_CELLS) ** (1 / 3))
            want = np.minimum([h] * 3, size / 4)
            return want, f"chosen for about {DEFAULT_CELLS:,} cells"
        try:
            want = np.array([structural.number(v, "cell_mm", positive=True) for v in (
                cell_mm if isinstance(cell_mm, (list, tuple)) else [cell_mm] * 3)])
        except ValueError as exc:
            raise NotMeasured(str(exc)) from None
        if len(want) != 3:
            raise NotMeasured("`cell_mm` is a number or [x, y, z]")
        return want, "stated"

    def case(self, want):
        """(voxel_flow.Case, the grid's facts) at about *want* mm a cell."""
        size = self.hi - self.lo
        n = tuple(int(v) for v in np.maximum(np.rint(size / want), 2))
        cells = int(np.prod(n))
        if cells > self.max_cells:
            raise NotMeasured(f"{n[0]} x {n[1]} x {n[2]} is {cells:,} cells, more than the "
                              f"{self.max_cells:,} this call allows: `max_cells` raises it "
                              f"({expected(cells)}); or give a larger `cell_mm` (one per axis if "
                              f"only one way is fine), a smaller `domain`, or half of it with a "
                              f"\"symmetry\" side")
        if cells > MAX_CELLS:
            big = limits.too_big(cells * BYTES_PER_CELL)
            if big:
                raise NotMeasured(f"{cells:,} cells would not fit in this computer's memory: {big}")
        d = size / n
        mid = [self.lo[a] + (np.arange(n[a]) + 0.5) * d[a] for a in range(3)]
        solid = np.full(n, -1)
        volumes = []
        for b, shape in enumerate(self.shapes):
            mine = cells_of(shape, self.lo, d, n) & (solid < 0)
            solid[mine] = b
            volumes.append(float(mine.sum() * np.prod(d)))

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
            heat[mine] += w / mine.sum()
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
                at = int(np.clip(np.rint(((f["box"][0] + f["box"][1])[axis] / 2 - self.lo[axis])
                                         / d[axis]), 1, n[axis] - 1))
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
                    deep = max(within(box)[a].sum() * d[a] / 1000, 1e-9)
                    loss[(*at, a)] += each / deep
        case = vf.Case(solid, tuple(d / 1000), sides, self.fluid.density, self.fluid.viscosity,
                       self.fluid.k, self.fluid.cp, self.k, heat, fans, self.inlet, self.expansion,
                       turbulent=self.turbulent, loss=loss, joints=self.joints, fixed=self.held,
                       exchanging=self.exchanging)
        return case, {"n": n, "d": d, "mid": mid, "volumes": volumes, "solid": solid}


def _run(setup, want, deadline):
    case, grid = setup.case(want)
    solver = vf.Solver(case)
    return case, grid, solver, solver.run(deadline, max_steps=setup.max_steps)


def _flow(started, bodies, heat, fans, openings, sides, domain, fluid, inlet_c, k, k_source,
          materials, contacts, resistances, buoyancy, turbulence, cell_mm, probes, planes, converge,
          source, limit, pose, exchange, max_cells, max_iterations):
    seconds = structural.number(limit, "time_limit_s", positive=True)
    setup = _Setup(bodies, heat, fans, openings, sides, domain, fluid, inlet_c, k, k_source,
                   materials, contacts, resistances, buoyancy, turbulence, source, pose, bool(exchange))
    setup.max_cells = MAX_CELLS if max_cells is None else int(structural.number(max_cells, "max_cells",
                                                                                positive=True))
    setup.max_steps = None if max_iterations is None else int(structural.number(
        max_iterations, "max_iterations", positive=True))
    want, was = setup.cell(cell_mm)
    # the coarser of two runs takes about a third of the finer one's time
    deadline = started + seconds * (0.7 if converge else 0.9)
    case, grid, solver, got = _run(setup, want, deadline)
    d, n = grid["d"], grid["n"]
    warnings, rows = [], []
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
        off = volume / shape.Volume - 1
        t = np.where(mine, got.temp, -np.inf)
        at = np.unravel_index(int(t.argmax()), n)
        q, area, wall = solver.wall_heat(b)
        made = float(case.heat[mine].sum())
        row.update(max_temp_c=round(float(t.max()), 3),
                   at_mm=[round(float(grid["mid"][a][at[a]]), 3) for a in range(3)],
                   mean_temp_c=round(float(got.temp[mine].mean()), 3), heat_made_w=round(made, 6),
                   heat_to_fluid_w=round(q, 5), wetted_mm2=round(area * 1e6, 2),
                   volume_in_cells=round(1 + off, 4))
        if wall is not None and abs(wall - setup.inlet) > 1e-3 and area:
            row["mean_h_w_m2k"] = round(q / area / (wall - setup.inlet), 4)
            row["mean_surface_c"] = round(wall, 3)
        push, rub, _ = solver.forces(b)
        row["force_n"] = [float(f"{v:.5g}") for v in push + rub]
        row["friction_n"] = [float(f"{v:.5g}") for v in rub]
        box = model.bbox(shape)
        whole = all(getattr(box, f"{a}Min") >= setup.lo[i] - 1e-6
                    and getattr(box, f"{a}Max") <= setup.hi[i] + 1e-6 for i, a in enumerate("XYZ"))
        if whole and abs(off) > 0.15:
            warnings.append(f"{name} is {100 * abs(off):.0f} % {'larger' if off > 0 else 'smaller'} in "
                            f"cells than it is: give a smaller `cell_mm`")
        rows.append(row)
    narrow = solver.fluid & (solver.half < 1.75 * d.min() / 1000)
    share = float(narrow.sum() / solver.fluid.sum())
    if share > 0.1:
        warnings.append(f"{100 * share:.0f} % of the fluid is in passages under four cells wide, where the "
                        f"flow is not resolved: a smaller `cell_mm`, one pitch between \"symmetry\" sides, "
                        f"or a `resistances` box with `cooling`'s pressure for the fins")
    if not got.settled:
        warnings.insert(0, f"the flow had not settled when the time ran out ({got.steps} steps, still "
                           f"moving {100 * got.moving:.2g} %): do not trust the numbers; give a longer "
                           f"`time_limit_s` (or `max_iterations`, if the steps are what ran out) or a "
                           f"larger `cell_mm`")
    elif got.swinging:
        warnings.append("the flow never stands still (wakes swing): the figures are of its mean over "
                        "time")
    f = got.heat
    made, left = f["made_w"], f["carried_w"] + f["held_w"]
    closes = abs(made - left) <= 0.01 * max(abs(made), abs(f["carried_w"]), abs(f["held_w"]), 1e-6)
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
           "sides": _sides(solver, got, d),
           "grid": {"cells": list(n), "cell_mm": [round(float(v), 4) for v in d], "size_was": was,
                    "steps": got.steps, "still_moving": float(f"{got.moving:.3g}"),
                    "domain_mm": [[round(float(v), 4) for v in p] for p in (setup.lo, setup.hi)],
                    "solve_seconds": round(got.seconds, 2)},
           "fluid": setup.fluid.answer(),
           "inputs": {key: {"value": v[0], "source": v[2]} for key, v in setup.figures.items()},
           "estimates": names, "warnings": warnings,
           "assumptions": list(ASSUMPTIONS) + ([said] if said else [])}
    cells = int(np.prod(n))
    if cells > MAX_CELLS:
        out["cost"] = {"cells": cells, "default_most": MAX_CELLS, "expected": expected(cells),
                       "solve_seconds": round(got.seconds, 2)}
    turned = _joints(setup, solver)
    if turned:
        out["joints"] = turned
    if setup.pose is not None:
        out["pose"] = {k: round(float(v), 6) for k, v in setup.pose.wanted.items()}
    if exchange:
        if setup.expansion:
            raise NotMeasured("`exchange` is of a flow that fans drive: with `buoyancy` the flow itself "
                              "changes with the temperatures")
        matrix, fixed = solver.exchange()
        out["exchange"] = {
            "bodies": list(setup.names), "room_c": setup.inlet,
            "w_per_k": [[float(f"{v:.6g}") for v in line] for line in matrix],
            "fixed_w": [float(f"{v:.6g}") for v in fixed],
            "wetted_mm2": [r.get("wetted_mm2", 0.0) for r in rows]}
    if hot:
        out["max_temp_c"], out["hottest_body"] = hot["max_temp_c"], hot["body"]
    if setup.expansion:
        out["assumptions"].append("warm fluid rises (Boussinesq: the density changes only in its "
                                  "weight); Z is up")
    if probes:
        out["probes"] = [_probe(p, i, grid, got, setup, solver) for i, p in enumerate(probes)]
    if planes:
        out["planes"] = [_plane(p, i, setup, got, d, n) for i, p in enumerate(planes)]
    if converge:
        out["convergence"] = _converge(setup, want, out, started + seconds * 0.95)
        warnings.append(out["convergence"]["summary"])
    else:
        warnings.append("solved on one grid: converge=true solves a coarser one too and says how far "
                        "the figures move")
    out["summary"] = (
        ("" if got.settled else "NOT SETTLED: ")
        + (f"hottest {hot['max_temp_c']:.1f} C in {hot['body']}; " if hot else "")
        + f"{out['flow_m3_h']:.4g} m3/h through"
        + (f", leaving at {out['outlet_c']:.1f} C" if out["outlet_c"] is not None else "")
        + "".join(f"; {r['name']} {r['flow_m3_h']:.4g} m3/h at {r['pressure_rise_pa']:.3g} Pa"
                  for r in fan_rows)
        + f"; {n[0]} x {n[1]} x {n[2]} cells of {', '.join(f'{v:.3g}' for v in d)} mm"
        + (f"; resting on the caller's own estimate of {', '.join(names)}" if names else ""))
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


def _sides(solver, got, d):
    """What passes each side of the domain that is not shut, m3/h."""
    out = {}
    for key, (axis, end) in SIDES.items():
        q = np.moveaxis(got.u[axis], axis, 0)[-1 if end else 0]
        q = q * (1 if end else -1) * float(np.prod(d) / d[axis]) * 1e-6 * 3600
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
    at = np.floor((x - setup.lo) / grid["d"]).astype(int)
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


def _plane(p, i, setup, got, d, n):
    """Flow both ways across a plane {axis, at_mm}: what goes back is recirculation."""
    if not isinstance(p, dict) or str(p.get("axis", "")).lower() not in tuple("xyz"):
        raise NotMeasured(f"planes[{i}] is {{axis: \"x\" | \"y\" | \"z\", at_mm}}")
    a = "xyz".index(str(p["axis"]).lower())
    at = int(np.clip(np.rint((_number(p.get("at_mm"), f"planes[{i}].at_mm") - setup.lo[a]) / d[a]),
                     0, n[a]))
    q = np.moveaxis(got.u[a], a, 0)[at] * float(np.prod(d) / d[a]) * 1e-6 * 3600
    t = np.moveaxis(got.temp, a, 0)
    t = 0.5 * (t[max(at - 1, 0)] + t[min(at, n[a] - 1)])
    move = float(np.abs(q).sum())
    return {"axis": "xyz"[a], "at_mm": round(float(setup.lo[a] + at * d[a]), 4),
            "forward_m3_h": round(float(q[q > 0].sum()), 5), "back_m3_h": round(float(-q[q < 0].sum()), 5),
            "mean_temp_c": round(float((np.abs(q) * t).sum() / move), 3) if move else None}


def _converge(setup, want, fine, deadline):
    """The same on cells 1.4 times larger: how far the figures moved."""
    if time.monotonic() > deadline - 2:
        return {"ran": False, "converged": False,
                "summary": "not checked on a second grid: no time was left (`time_limit_s`)"}
    try:
        _, grid, solver, got = _run(setup, want * 1.4, deadline)
    except (vf.Broken, NotMeasured) as exc:
        return {"ran": False, "converged": False,
                "summary": f"not checked on a second grid: the coarser one could not be solved ({exc})"}
    out = {"ran": True, "cell_mm": [round(float(v), 4) for v in grid["d"]], "settled": got.settled}
    words, moved = [], 0.0
    if fine.get("max_temp_c") is not None:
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
    out["summary"] = ("from cells 1.4 times larger to these: " + (", ".join(words) or "nothing to compare")
                      + ("" if out["converged"] else "; NOT CONVERGED: give smaller cells"))
    return out
