"""`airfoil`, `wing` and `propeller`: the design's own lifting surfaces and rotors, put through the
section solver (`airfoil_polar`), the vortex lattice (`wing_solver`) and blade element momentum
theory (`prop_solver`). docs/sim/aerodynamics.md says which question each is for and how far each was
from measurements.

A body made by `wing(...)` or `blade(...)` is read from the stations it keeps; another solid is
sliced (`lifting_shape`); figures may be stated with no body at all. A control surface turned in the
`pose` is a control turned in the flow. Answers are in the design's axes, mm, N and N m: the loads as
`point_loads` that `stress` takes, and what each joint is turned with, as `flow` gives it.

`holds` is False, with `not_held` saying why, where a figure is outside what the method can say
(stalled, not converged, read outside the solved sections, boiling): the figures are still given,
and acceptance reads them as NOT MEASURED."""
from __future__ import annotations

import math
import time

import numpy as np

import FreeCAD as App

from . import airfoil_polar, airfoil_shape, fluids, lifting_shape, mechanics, model, prop_solver, structural
from . import sim_view_propeller, sim_view_wing, wing_solver
from .lifting_build import STAMP
from .stress_inputs import NotMeasured, estimate_words, not_measured

V = App.Vector
DEFAULT_SECONDS = 600.0
#: The largest share of a rotor's thrust that may come from rings read outside their polars, or
#: stalled, before the point is said not to hold. The rings beside a hub are nearly always so.
SHARE = 0.05
#: Neighbouring stations whose sections differ by less than the first (chords) share a polar; more
#: than the second apart and the station is kept however straight the skin between.
SAME, STEP = 0.0015, 0.02
POINTS = 14
WHERE = "docs/sim/aerodynamics.md"

WING_ERRORS = (
    "MEASURED AGAINST this chain: seven tapered wings of NACA Technical Note 1270 (Reynolds number about 3 to 4 "
    "million). Lift slope 1 to 4 % high, best lift over drag 5 to 15 % high, least drag 10 to 23 % low, and the "
    "highest lift 12 to 32 % HIGH, worst on the thickest roots: the stall angle and highest lift are upper bounds")
ROTOR_ERRORS = (
    "MEASURED AGAINST this chain: a 10 x 7 propeller (UIUC data) thrust 7 % high to 11 % low, power 5 % high to 9 % "
    "low (how its sections are drawn matters as much), and efficiency within 3 %; a thin 10 x 4.7 one 6 and 7 % low near hover, 34 "
    "and 24 % low at an advance ratio of 0.45, and up to 54 % low with less exact geometry; the NREL Phase VI turbine's torque within 1 % before stall. Every section's highest lift is an upper bound")
SECTION_ERRORS = (
    "MEASURED AGAINST this method (docs/sim/aero-section.md): highest lift 5 to 26 % high on four smooth "
    "sections at Reynolds numbers of 0.7 to 9 million (NACA Technical Note 1945), so it and the stall angle are upper bounds; the least drag of a smooth section 10 to 19 % low "
    "at Reynolds numbers of 3 to 9 million; lift up to 11 % high before stall")


# ── what every query shares ─────────────────────────────────────────────────

class _Polars(airfoil_polar.Sections):
    """`Sections` that says so when the time runs out, in place of polars cut short."""

    def _polar(self, s, re):
        got = super()._polar(s, re)
        if not got.complete:
            done = sum(p.complete for p in self._solved.values())
            del self._solved[s, re]
            raise NotMeasured(f"the time ran out after {done} section polars, and it needs more. They are kept: ask "
                              f"again and it goes on from there, or raise `time_limit_s`")
        return got


def _guard(fn):
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (NotMeasured, airfoil_polar.solver.BadSection) as exc:
            return not_measured(str(exc), assumptions=[])
    run.__name__, run.__doc__ = fn.__name__, fn.__doc__
    run.__wrapped__ = fn                              # `measure.run` reads the signature through this
    return run


def _number(value, name, positive=False):
    try:
        return structural.number(value, name, positive=positive)
    except ValueError as exc:
        raise NotMeasured(str(exc)) from None


def _deadline(limit):
    return time.monotonic() + _number(limit, "time_limit_s", positive=True)


def _fluid(spec, at_c, source, pressure_pa, depth_m):
    """(the fluid, its absolute pressure or None, words of what was assumed)."""
    f = fluids.fluid(spec, _number(20.0 if at_c is None else at_c, "at_c"), source,
                     needs=("density_kg_m3", "viscosity_pa_s"))
    said = []
    if at_c is None and not f.figures:
        said.append("the fluid is taken at 20 C (`at_c` was not stated)")
    if pressure_pa is not None and depth_m is not None:
        raise NotMeasured("state one of `pressure_pa` (absolute) and `depth_m`")
    if depth_m is not None:
        pressure_pa = fluids.ATMOSPHERE + f.density * 9.80665 * _number(depth_m, "depth_m")
        said.append("the pressure at depth has 101325 Pa of air on the surface")
    elif pressure_pa is not None:
        pressure_pa = _number(pressure_pa, "pressure_pa", positive=True)
    return f, pressure_pa, said


def _boils(f, pressure):
    """The two pressures the solvers' cavitation check wants: only of a liquid, only when stated."""
    if pressure is None or f.sound is not None and f.vapour_pa is None:
        return {}
    return {"pressure_pa": pressure, "vapour_pa": f.vapour_pa}


def _layer(ncrit, trip):
    trip = (None, None) if trip is None else tuple(trip) if isinstance(trip, (list, tuple)) else (trip, trip)
    if len(trip) != 2 or any(t is not None and not (isinstance(t, (int, float)) and 0 < t <= 1) for t in trip):
        raise NotMeasured("`trip` is where the layer is made turbulent, a share of the chord from the nose: a "
                          "number, or [upper, lower] with null where it turns by itself")
    ncrit = _number(ncrit, "ncrit", positive=True)
    if not 1 <= ncrit <= 15:
        raise NotMeasured("`ncrit` is from 1 (very turbulent) to 15 (still air); 9 is a quiet stream")
    said = (f"a smooth surface whose layer turns turbulent by itself, ncrit {ncrit:g}: roughness, seams, layer lines "
            f"and a turbulent stream turn it sooner (`trip`, `ncrit`)" if trip == (None, None) else
            f"the layer is made turbulent at {trip} of the chord (upper, lower), ncrit {ncrit:g}")
    return ncrit, trip, said


def _finish(out, f, said, notes, errors, seconds):
    """What every answer ends with."""
    warnings = out.setdefault("warnings", [])
    warnings += [n for n in notes if n not in warnings]
    names, words = estimate_words(f.figures)
    out["fluid"] = {"name": f.name, "at_c": f.at_c, "density_kg_m3": round(f.density, 5),
                    "viscosity_pa_s": float(f"{f.viscosity:.5g}"), "from": f.words}
    out["assumptions"] += [*said, *([words] if words else [])]
    out["estimates"] = [*out.get("estimates", []), *names]
    out["measured_errors"] = errors
    out["holds"] = not out["not_held"]
    if out["not_held"]:
        out["summary"] += ". DOES NOT HOLD: " + "; ".join(out["not_held"])
    out["seconds"] = round(time.monotonic() - seconds, 2)
    return _clean(out)


def _clean(x):
    """Without the arithmetic's dust: a sideways force of 1e-17 N is nought."""
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, np.generic):
        x = x.item()
    return 0.0 if isinstance(x, float) and abs(x) < 1e-11 else x


def _low_re(table):
    """What the comparison with measurements says of the Reynolds numbers these polars were made at."""
    res = [p.reynolds for t in table for _, p in t.made()]
    if not res or min(res) >= 3e5:
        return []
    return [f"sections were read at Reynolds numbers from {min(res):.3g} to {max(res):.3g}: under 300,000 laminar "
            f"bubbles decide the drag (against one measured section, 5 to 16 % low) and it moves with turbulence and "
            f"finish" + ("; under 100,000 nothing was compared" if min(res) < airfoil_polar.COMPARED else "")]


def _thinned(places, shapes):
    """The stations whose sections need polars of their own: [(place, coords)] rising. Between two that
    are kept, every section dropped lies within `SAME` chords of the straight blend of the two."""
    order = np.argsort(places)
    places, shapes = [float(places[i]) for i in order], [np.asarray(shapes[i], float) for i in order]
    grid = airfoil_shape.cosine(60)[1:-1]
    tall = np.array([np.concatenate(airfoil_shape.heights(c, grid)) for c in shapes])

    def needed(a, b):
        if b - a < 2:
            return []
        t = (np.array(places[a + 1:b]) - places[a]) / (places[b] - places[a])
        off = np.abs(tall[a + 1:b] - (tall[a] + t[:, None] * (tall[b] - tall[a]))).max(1)
        far = np.abs(tall[b] - tall[a]).max() > STEP
        if off.max() > SAME or far:
            k = a + 1 + (int(off.argmax()) if off.max() > SAME else (b - a) // 2 - 1)
            return needed(a, k) + [k] + needed(k, b)
        return []

    if np.abs(tall - tall[0]).max() < SAME:
        return [(places[0], shapes[0])]
    keep = [0] + needed(0, len(places) - 1) + [len(places) - 1]
    # one shape at many places is one polar: a kept section all but equal to an earlier one is that one
    out, used = [], []
    for k in keep:
        twin = next((j for j in used if np.abs(tall[j] - tall[k]).max() < SAME), None)
        used += [k] if twin is None else []
        out.append((places[k], shapes[k if twin is None else twin]))
    return out


def _section(spec, what="`section`"):
    if spec is None:
        raise NotMeasured(f"{what} is needed: \"naca2412\", {{points}}, {{dat}} or {{file}}")
    return airfoil_shape.section(spec)


def _vec(v):
    return np.array([v.x, v.y, v.z])


def _compact(points, most=POINTS):
    """[(at, force, moment)] joined to *most*, neighbours together, force and moment kept."""
    out = []
    for group in np.array_split(np.arange(len(points)), min(most, len(points))):
        at = np.mean([points[i][0] for i in group], axis=0)
        force = np.sum([points[i][1] for i in group], axis=0)
        moment = np.sum([points[i][2] + np.cross(points[i][0] - at, points[i][1]) for i in group], axis=0)
        out.append((at, force, moment))
    return out


def _numbers(v, digits=5):
    return [float(f"{x:.{digits}g}") for x in v]


class _Place:
    """The design in a pose, and the way back: loads are answered where the bodies stand in the
    design, which is where `stress` has them."""

    def __init__(self, pose):
        self.scene = mechanics.Scene()
        self.pose = self.scene.at(pose)
        self.shapes = self.pose.shapes()

    def posed(self, body):
        if body not in self.shapes:
            raise NotMeasured(f"no body is called {body!r}; the bodies are {sorted(self.shapes)}")
        shape = self.shapes[body]
        return shape, shape.Placement

    def moved(self, body):
        """How *body* moved from where the design has it, as a placement."""
        label = self.scene.part.get(body)
        return App.Placement() if label is None else self.pose.motions[label]

    def load(self, body, points):
        """A `stress` load of *points* [(at, force, moment)] in the pose's world."""
        back = self.moved(body).inverse()
        rows = []
        for at, force, moment in _compact(points):
            rows.append({"at_mm": _numbers(_vec(back.multVec(V(*at))), 6),
                         "force_n": _numbers(_vec(back.Rotation.multVec(V(*force)))),
                         "moment_nmm": _numbers(_vec(back.Rotation.multVec(V(*moment))))})
        return {"body": body, "loads": [{"faces": "faces()", "point_loads": rows}]}

    def joints(self, carried, hinges):
        """What the fluid turns or pushes each joint with, positive toward a larger value. *carried*:
        {body: points}; *hinges*: {control body: N m, trailing edge down +, about its (origin, axis)}."""
        out = []
        for name, parts in mechanics._outboard(self.scene).items():
            record = self.scene.joints[name]
            if record["motion"] not in ("revolute", "slider", "cylindrical"):
                continue
            origin, axis = (np.array(x) for x in mechanics.joint_frame(self.pose, name))
            slides, load, any_ = record["motion"] == "slider", 0.0, False
            for body, points in carried.items():
                if self.scene.part.get(body) in parts:
                    any_ = True
                    for at, force, moment in points:
                        push = force if slides else (moment + np.cross(at - origin, force)) * 1e-3
                        load += float(push @ axis)
            for body, (of, turning, line) in hinges.items():
                part = self.scene.part.get(body)
                if part in parts and self.scene.part.get(of) not in parts and not slides:
                    any_ = True
                    load += turning * float(np.sign(line @ axis)) * abs(float(line @ axis))
            if any_:
                out.append({"joint": name, "load": float(f"{load:.5g}"), "unit": "N" if slides else "N*m"})
        return out


# ── a section ───────────────────────────────────────────────────────────────

def _section_at(body, at, place, flow, up, span):
    got = lifting_shape.stations(body, flow=flow, up=up, span=span, posed=place.posed(body))
    if not got.get("measured"):
        raise NotMeasured(got["summary"].removeprefix("NOT MEASURED: "))
    rows = got["surface"]["stations"] if got["kind"] == "wing" else got["blade"]["stations"]
    key = "r_mm" if got["kind"] == "blade" else (
        "z_mm" if abs(rows[-1]["z_mm"] - rows[0]["z_mm"]) > abs(rows[-1]["y_mm"] - rows[0]["y_mm"]) else "y_mm")
    rows = sorted(rows, key=lambda r: r[key])
    if at is None:
        raise NotMeasured(f"`at` says which section of {body!r}: its {key} from {rows[0][key]:.4g} to {rows[-1][key]:.4g}")
    at = _number(at, "at")
    if not rows[0][key] - 1e-6 <= at <= rows[-1][key] + 1e-6:
        raise NotMeasured(f"{body!r} has sections from {key} {rows[0][key]:.4g} to {rows[-1][key]:.4g}, not at {at:g}")
    i = min(max(int(np.searchsorted([r[key] for r in rows], at)), 1), len(rows) - 1)
    a, b = rows[i - 1], rows[i]
    t = min(max((at - a[key]) / (b[key] - a[key]), 0.0), 1.0)
    coords = a["coords"] if t == 0 else airfoil_shape.blend({"points": a["coords"]}, {"points": b["coords"]}, t).coords
    said = airfoil_shape.measure(coords)
    return coords, f"{body} at {key} {at:g}", said, a["chord_mm"] + t * (b["chord_mm"] - a["chord_mm"]), got["warnings"]


@_guard
def airfoil(section=None, body=None, at=None, reynolds=None, chord_mm=None, speed_m_s=None, alpha_deg=None,
            mach=None, ncrit=9.0, trip=None, fluid=None, at_c=None, pressure_pa=None, depth_m=None, pose=None,
            flow="+X", up="+Z", span=None, source=None, time_limit_s=DEFAULT_SECONDS):
    """One section's lift, drag and moment at every angle to its stall both ways: `section`, or the
    section of `body` at station `at` (mm along the span, or a blade's radius)."""
    began, deadline = time.monotonic(), _deadline(time_limit_s)
    f, pressure, said = _fluid(fluid, at_c, source, pressure_pa, depth_m)
    ncrit, trip, layer = _layer(ncrit, trip)
    notes = []
    if (section is None) == (body is None):
        raise NotMeasured("state one of `section` and `body` (with `at`)")
    if body is not None:
        coords, name, shape, chord, notes = _section_at(body, at, _Place(pose), flow, up, span)
        chord_mm = chord if chord_mm is None else chord_mm
    else:
        s = _section(section)
        coords, name, shape = s.coords, s.name, (s.thickness, s.camber)
    speed = None if speed_m_s is None else _number(speed_m_s, "speed_m_s", positive=True)
    chord = None if chord_mm is None else _number(chord_mm, "chord_mm", positive=True)
    if reynolds is None:
        if speed is None or chord is None:
            raise NotMeasured("the Reynolds number is not known: state `reynolds`, or `chord_mm` and `speed_m_s`")
        reynolds = speed * chord * 1e-3 / f.nu
    reynolds = _number(reynolds, "reynolds", positive=True)
    if mach is None:
        mach = 0.0 if speed is None or f.sound is None else speed / f.sound
        mach = 0.0 if mach < 0.2 else mach
    try:
        p = airfoil_polar.polar(coords, reynolds, _number(mach, "mach"), None, ncrit, trip, deadline)
    except ValueError as exc:
        raise NotMeasured(str(exc)) from None
    if not p.complete:
        raise NotMeasured("the time ran out before the section's angles were solved: raise `time_limit_s`")
    good = [r for r in p.rows if r["converged"]]
    if not good:
        raise NotMeasured("no angle converged on this section at this Reynolds number")
    keep = ("cl", "cd", "cm", "xtr_upper", "xtr_lower", "cp_min")
    best, least = p.best_lift_to_drag(), p.lowest_drag()
    cl = np.array([r["cl"] for r in good])
    angles = np.array([r["alpha_deg"] for r in good])
    mid = np.abs(angles) <= 4
    slope = float(np.polyfit(angles[mid], cl[mid], 1)[0]) if mid.sum() > 2 else None
    crossing = next((i for i in range(len(cl) - 1) if cl[i] <= 0 < cl[i + 1]), None)
    out = {"measured": True, "section": {"name": name, "thickness": round(float(shape[0]), 5),
                                         "camber": round(float(shape[1]), 5)},
           "reynolds": float(f"{reynolds:.5g}"), "mach": round(mach, 4), "chord_mm": chord, "speed_m_s": speed,
           "columns": ["alpha_deg", *keep],
           "polar": [[r["alpha_deg"], *(None if not r["converged"] else float(f"{r[k]:.5g}") for k in keep)] for r in p.rows],
           "cl_max": None if p.cl_max is None else round(p.cl_max, 4),
           "alpha_stall_deg": None if p.alpha_stall is None else round(p.alpha_stall, 2),
           "cl_min": None if p.cl_min is None else round(p.cl_min, 4),
           "alpha_stall_negative_deg": None if p.alpha_stall_negative is None else round(p.alpha_stall_negative, 2),
           "upper_bounds": ["cl_max", "alpha_stall_deg", "cl_min", "alpha_stall_negative_deg"],
           "zero_lift_deg": None if crossing is None else round(float(np.interp(0, cl[crossing:crossing + 2], angles[crossing:crossing + 2])), 3),
           "lift_slope_per_deg": None if slope is None else round(slope, 5),
           "best_lift_to_drag": {"alpha_deg": best["alpha_deg"], "lift_to_drag": round(best["cl"] / best["cd"], 2)},
           "least_drag": {"alpha_deg": least["alpha_deg"], "cd": round(least["cd"], 6)},
           "warnings": list(p.warnings), "not_held": [], "assumptions": [
               "two-dimensional: a wing's lift slope is lower and it has induced drag besides (`wing`)", layer]}
    words = [f"{name} at Reynolds {reynolds:.4g}: least drag {least['cd']:.5f}, best lift over drag "
             f"{best['cl'] / best['cd']:.1f} at {best['alpha_deg']:g} deg"]
    if p.cl_max is not None:
        words.append(f"highest lift at most {p.cl_max:.2f}, by {p.alpha_stall:.1f} deg")
    if alpha_deg is not None:
        alpha = _number(alpha_deg, "alpha_deg")
        c = p.at(alpha)
        past = [s for s, sign in ((p.alpha_stall, 1), (p.alpha_stall_negative, -1)) if s is not None and sign * (alpha - s) >= 0]
        out.update(alpha_deg=alpha, cl=float(f"{c[0]:.5g}"), cd=float(f"{c[1]:.5g}"), cm=float(f"{c[2]:.5g}"),
                   lift_to_drag=round(c[0] / c[1], 3))
        words.append(f"at {alpha:g} deg lift {c[0]:.3f}, drag {c[1]:.5f}, moment {c[2]:.4f}")
        if not c[3]:
            out["not_held"].append(f"{alpha:g} deg was not solved: the figures there are an extension")
        if past:
            out["not_held"].append(f"{alpha:g} deg is past the stall at {past[0]:.1f} deg, itself an upper bound")
        if speed is not None and chord is not None:
            q = 0.5 * f.density * speed ** 2 * chord * 1e-6                    # N a mm of span
            out.update(lift_n_per_mm=float(f"{c[0] * q:.5g}"), drag_n_per_mm=float(f"{c[1] * q:.5g}"),
                       moment_nmm_per_mm=float(f"{c[2] * q * chord:.5g}"))
        if pressure is not None and f.vapour_pa is not None and speed is not None:
            low = float(np.interp(alpha, angles, [r["cp_min"] for r in good]))
            q = 0.5 * f.density * speed ** 2
            number = (pressure - f.vapour_pa) / q
            out["cavitation"] = {"cavitation_number": round(number, 4), "pressure_coefficient": round(low, 4),
                                 "margin": round(number + low, 4), "vapour_pa": round(f.vapour_pa, 1)}
            if number + low < 0:
                out["not_held"].append("the flow boils on the section: its least pressure is under the vapour pressure")
    out["summary"] = "; ".join(words)
    return _finish(out, f, said, notes, SECTION_ERRORS, began)


# ── wings ───────────────────────────────────────────────────────────────────

SURFACE_KEYS = ("name", "stations", "symmetric", "controls", "section")


def _stated_surface(n, spec):
    if not isinstance(spec, dict) or set(spec) - set(SURFACE_KEYS) or not spec.get("stations"):
        raise NotMeasured(f"surfaces[{n}] is {{{', '.join(SURFACE_KEYS)}}}: stations [{{y_mm, x_le_mm, z_mm, chord_mm, "
                          f"twist_deg, section}}], root to tip")
    rows = []
    for row in spec["stations"]:
        if not isinstance(row, dict):
            raise NotMeasured(f"surfaces[{n}]: a station is an object")
        shape = row.get("section", spec.get("section"))
        if shape is None and row.get("coords") is None:
            raise NotMeasured(f"surfaces[{n}] needs its `section` (\"flat\" for a plate with no polar)")
        coords = None if shape == "flat" else np.asarray(row["coords"], float) if shape is None else _section(shape).coords
        rows.append({**{k: v for k, v in row.items() if k != "section"}, "coords": coords})
    return wing_solver.Surface(str(spec.get("name") or f"surface {n + 1}"), rows, spec.get("symmetric", True) is not False,
                               [dict(c) for c in spec.get("controls") or []])


class _Turned:
    """The control bodies of one wing: how far the pose has turned each from the wing, and about what."""

    def __init__(self, wing, place, frame):
        self.rows, self.notes = {}, []
        obj = model.find_body(wing)
        record = model.stamp_of(obj, STAMP) or {}
        lines = {c["name"]: c.get("hinge_line_mm") for c in record.get("controls") or []}
        base = place.moved(wing).inverse().multiply(place.posed(wing)[1])       # as the design has it
        wing_moved = place.moved(wing)
        for o in model.bodies():
            c = model.stamp_of(o, STAMP)
            if not isinstance(c, dict) or c.get("kind") != "control" or c.get("of") != wing or not lines.get(c.get("control")):
                continue
            a, b = (np.array(p, float) for p in lines[c["control"]])
            along = (b - a) / np.linalg.norm(b - a)
            if c.get("side") == -1:                     # the mirrored one: its trailing edge goes down about the other way
                along = -along * [1, -1, 1]
            axis = _vec(base.Rotation.multVec(V(*along)))
            turn = wing_moved.Rotation.inverted().multiply(place.moved(o.Label).Rotation)
            angle = math.degrees(turn.Angle)
            angle = angle - 360 if angle > 180 else angle
            share = float(_vec(turn.Axis) @ axis) if abs(angle) > 1e-9 else 1.0
            if abs(share) < 0.99:
                self.notes.append(f"{o.Label!r} is turned in the pose about something other than its hinge line: only the "
                                  f"turn about the hinge is in the flow")
            self.rows[o.Label] = {"control": c["control"], "side": c.get("side", 1), "deg": angle * share,
                                  "axis": _vec(wing_moved.Rotation.multVec(V(*axis)))}

    @property
    def split(self):
        """Whether the two sides of one control stand differently."""
        seen = {}
        for r in self.rows.values():
            seen.setdefault(r["control"], []).append(r["deg"])
        return any(max(v) - min(v) > 1e-6 for v in seen.values())


def _bodies_asked(bodies):
    if bodies in (None, []):
        found = [o.Label for o in model.bodies() if (model.stamp_of(o, STAMP) or {}).get("kind") == "wing"]
        if not found:
            raise NotMeasured("no body was made by `wing(...)`: name `bodies` to be sliced, or state `surfaces`")
        return [{"body": b} for b in found]
    rows = [{"body": b} if isinstance(b, str) else b for b in (bodies if isinstance(bodies, list) else [bodies])]
    for r in rows:
        if not isinstance(r, dict) or "body" not in r or set(r) - {"body", "span", "n", "source"}:
            raise NotMeasured("`bodies` is a list of body names, or {body, span, n, source}: span is the way to slice "
                              "along when it is not across the flow (a fin: \"+Z\")")
    return rows


@_guard
def wing(bodies=None, surfaces=None, speed_m_s=None, alpha_deg=None, cl=None, lift_n=None, beta_deg=0.0, rates=None,
         flow="+X", up="+Z", pose=None, controls=None, trim=None, cg_mm=None, ground_mm=None, fluid=None, at_c=None,
         pressure_pa=None, depth_m=None, ncrit=9.0, trip=None, friction=True, reference=None, chordwise=8,
         spanwise=20, detail=False, source=None, time_limit_s=DEFAULT_SECONDS):
    """What the design's lifting surfaces (`bodies`, default every one made by `wing(...)`) or stated
    `surfaces` do in a stream along `flow` at zero `alpha_deg`: see the module."""
    began, deadline = time.monotonic(), _deadline(time_limit_s)
    f, pressure, said = _fluid(fluid, at_c, source, pressure_pa, depth_m)
    ncrit, trip, layer = _layer(ncrit, trip)
    speed = _number(speed_m_s, "speed_m_s", positive=True)
    frame, notes = lifting_shape._frame(flow, up), []
    place = turned = None
    drawn = []
    all_, turning = [], dict(controls or {})
    if surfaces:
        if bodies:
            raise NotMeasured("state `bodies` or `surfaces`, not both")
        all_ = [_stated_surface(n, s) for n, s in enumerate(surfaces if isinstance(surfaces, list) else [surfaces])]
        if pose:
            raise NotMeasured("`pose` moves the design's bodies; stated `surfaces` are turned by `controls` {name: deg}")
    else:
        place, turned = _Place(pose), {}
        several = len(_bodies_asked(bodies)) > 1
        for row in _bodies_asked(bodies):
            name = str(row["body"])
            shape = place.posed(name)
            drawn.append(name)
            turned[name] = t = _Turned(name, place, frame)
            got = lifting_shape.stations(name, kind="wing", flow=flow, up=up, span=row.get("span"), n=row.get("n"),
                                         source=row.get("source") or "auto", posed=shape, opened=t.split)
            if not got.get("measured"):
                raise NotMeasured(got["summary"].removeprefix("NOT MEASURED: "))
            notes += got["warnings"] + t.notes
            said += got["estimates"]
            if any(abs(s.get("roll_deg") or 0.0) > 1 for s in got["surface"]["stations"]):
                notes.append(f"{name}: how far its sections lean (`roll_deg`) is read only through where they stand; "
                             f"the lean of each section itself is not in the flow")
            for c in got["surface"]["controls"]:
                side = {".R": 1, ".L": -1}.get(c["name"][-2:]) if not got["surface"]["symmetric"] else None
                plain = c["name"][:-2] if side else c["name"]
                # a control's name is its own wing's: two wings may each have a "flap"
                c["name"] = f"{name}.{c['name']}" if several and not c["name"].startswith(name + ".") else c["name"]
                for r in t.rows.values():
                    if r["control"] == plain and side in (None, r["side"]):
                        c["deg"] = r["deg"]
            all_.append(wing_solver.Surface(name, got["surface"]["stations"], got["surface"]["symmetric"], got["surface"]["controls"]))
    centre = np.array(structural.point(cg_mm, "cg_mm") if cg_mm is not None else (0.0, 0.0, 0.0), float)
    if cg_mm is None:
        said.append("`cg_mm` was not stated: moments, the static margin and `trim` are about the design's origin, which "
                    "is not its centre of mass (`mass` measures that)")
    tables = None
    if friction:
        tables = {}
        for s in all_:
            known = [(st["y_mm"], st.get("z_mm") or 0.0, st["coords"]) for st in s.stations if st.get("coords") is not None]
            if not known:
                continue
            upright = (abs((s.stations[-1].get("z_mm") or 0) - (s.stations[0].get("z_mm") or 0))
                       > abs(s.stations[-1]["y_mm"] - s.stations[0]["y_mm"]))
            shapes = _thinned([k[1 if upright else 0] for k in known], [k[2] for k in known])
            tables[s.name] = _Polars(shapes, 0.0, ncrit, trip, deadline)
    mach = 0.0 if f.sound is None else speed / f.sound
    ask = {"density": f.density, "viscosity": f.viscosity, "beta_deg": _number(beta_deg, "beta_deg"), "rates": rates,
           "cg_mm": tuple(frame @ centre), "polar_table": tables or None, "mach": mach, "ground_mm": ground_mm,
           "controls": turning, "trim": trim, "reference": reference, "chordwise": int(chordwise),
           "spanwise": int(spanwise), **_boils(f, pressure)}
    many = [_number(a, "alpha_deg") for a in alpha_deg] if isinstance(alpha_deg, (list, tuple)) else None
    solved, rows = 0, []
    for a in many or []:
        g = wing_solver.solve(all_, speed, a, derivatives=False, stall=False, check=False, **ask)
        rows.append({**{k: g[k] for k in ("alpha_deg", "CL", "CD", "Cm", "lift_n", "drag_n", "lift_to_drag")},
                     "not_held": _wing_not_held(g)})
    got = wing_solver.solve(all_, speed, many[-1] if many else None if alpha_deg is None else _number(alpha_deg, "alpha_deg"),
                            None if cl is None else _number(cl, "cl"), None if lift_n is None else _number(lift_n, "lift_n"), **ask)
    solved = sum(len(t.made()) for t in (tables or {}).values())
    notes += _low_re((tables or {}).values())
    strips, hinges = got.pop("strips"), got.pop("hinges", [])
    out = {"measured": True, **got, "speed_m_s": speed, "mach": round(mach, 4), "cg_mm": _numbers(centre),
           "polars_solved": solved, "upper_bounds": ["stall_onset", "least_stall_margin"]}
    if rows:
        out["points"] = rows
        out["warnings"].append("`points` has a row for each angle; the rest of the answer is of the last")
    out["not_held"] = _wing_not_held(got)
    # into the design's axes
    points = {}
    for r in strips:
        points.setdefault(r["surface"], []).append(tuple(frame.T @ np.array(r[k], float) for k in ("at_mm", "force_n", "moment_nmm")))
    out["force_n"] = _numbers(np.sum([p[1] for rows_ in points.values() for p in rows_], axis=0))
    for name in out["surfaces"]:
        out["surfaces"][name]["force_n"] = _numbers(np.sum([p[1] for p in points[name]], axis=0))
    out["controls_deg"] = out.pop("controls")
    out["hinges"] = hinges
    if place is not None:
        about = {}
        for h in hinges:
            for body, r in turned[h["surface"]].rows.items():
                name = h["control"].removeprefix(h["surface"] + ".")
                side = {".R": 1, ".L": -1}.get(name[-2:]) if h["side"] is None and turned[h["surface"]].split else None
                plain = name[:-2] if side else name
                want = side or {"right": 1, "left": -1, None: r["side"]}[h["side"]]
                if r["control"] == plain and r["side"] == want:
                    h["body"], about[body] = body, (h["surface"], h["moment_nm"], r["axis"])
        out["joints"] = place.joints(points, about)
        out["loads"] = [place.load(b, p) for b, p in points.items()]
        out["assumptions"].append("`loads` are in the design's own pose, as `stress` stands it, and a wing's include what "
                                  "its control surfaces hand it through their hinges")
    if detail:
        keep = [k for k in ("surface", "station_mm", "chord_mm", "width_mm", "cl", "load_n_per_mm", "twist_nmm", "cl_section",
                            "cl_max", "margin", "alpha_section_deg", "re", "cd", "inside") if k in strips[0]]
        out["strips"] = {"columns": keep, "rows": [[r.get(k) for k in keep] for r in strips]}
    out["assumptions"].append(layer if friction else "no friction: no profile drag, no stall")
    out["axes"] = ("CL is square to the stream, CD along it; roll is right side down +, pitch nose up +, yaw nose right +, "
                   "seen along `flow` with `up` up; `force_n`, `loads` and `joints` are in the design's axes")
    lift, drag = out["lift_n"], out["drag_n"]
    out["summary"] = (f"at {out['alpha_deg']:.4g} deg and {speed:g} m/s: lift {lift:.4g} N"
                      + (f", drag {drag:.4g} N, lift over drag {out['lift_to_drag']}" if drag is not None else
                         f", induced drag {out['drag_induced_n']:.4g} N")
                      + (f"; the first section stalls by {out['stall_onset']['alpha_deg']:.3g} deg at the latest, by "
                         f"these sections" if out.get("stall_onset") else ""))
    a = 0.0 if ground_mm is not None else math.radians(out["alpha_deg"])
    b = math.radians(out["beta_deg"])
    sim_view_wing.keep(out, strips, frame,
                       frame.T @ np.array([math.cos(a) * math.cos(b), -math.sin(b), math.sin(a) * math.cos(b)]),
                       place, turned, drawn)
    return _finish(out, f, said, notes, WING_ERRORS, began)


def _wing_not_held(got):
    why = [w.split(":")[0] if w.startswith("NOT CONVERGED") else w for w in got["warnings"]
           if w.startswith(("NOT CONVERGED", "STALLED", "CAVITATION"))]
    outside, strips = got.get("strips_outside_polar"), got["lattice"]["strips"]
    if outside:
        why.append(f"{outside} of {strips} strips were read outside their solved sections")
    return why


# ── rotors ──────────────────────────────────────────────────────────────────

BLADE_KEYS = ("stations", "hub_mm", "tip_mm", "count", "section", "mode")


def _stated_blade(spec):
    if not isinstance(spec, dict) or set(spec) - set(BLADE_KEYS) or not spec.get("stations"):
        raise NotMeasured(f"`blade` is {{{', '.join(BLADE_KEYS)}}}: stations [{{r_mm, chord_mm, pitch_deg, section}}] hub to "
                          f"tip; r_mm, hub_mm and tip_mm are RADII")
    if spec.get("count") is None:
        raise NotMeasured("`blade.count` is how many blades there are")
    rows = []
    for row in spec["stations"]:
        if not isinstance(row, dict):
            raise NotMeasured("a blade's station is an object")
        shape = row.get("section", spec.get("section"))
        coords = row["coords"] if shape is None and row.get("coords") is not None else _section(shape, "`blade.section`").coords
        rows.append({**{k: v for k, v in row.items() if k != "section"}, "coords": np.asarray(coords, float)})
    return prop_solver.Blade(rows, spec.get("hub_mm"), spec.get("tip_mm"), int(_number(spec["count"], "blade.count", positive=True)))


def _rotor_points(got, axis, hand, mode, count, stations):
    """[(at, force, moment)] of the fluid on every blade, in the world the rotor stands in."""
    thrust, first = np.array(axis["thrust"], float), np.array(axis["first_blade"], float)
    spin = thrust if hand != "left" else -thrust
    against = -1.0 if mode == "propeller" else 1.0          # the way the fluid pushes round
    r = [s["r_mm"] for s in stations]
    sweep, rake = ([s.get(k) or 0.0 for s in stations] for k in ("sweep_mm", "rake_mm"))
    out = []
    for k in range(count):
        a = 2 * math.pi * k / count
        out_ = first * math.cos(a) + np.cross(thrust, first) * math.sin(a)
        ahead = np.cross(spin, out_)
        for row in got["loads"]:
            at = (np.array(axis["centre_mm"]) + row["r_mm"] * out_ - np.interp(row["r_mm"], r, sweep) * ahead
                  + np.interp(row["r_mm"], r, rake) * thrust)
            force = row["axial_n"] * thrust + against * row["in_plane_n"] * ahead
            out.append((at, force, row["twist_nmm"] * out_ * (1 if hand != "left" else -1)))
    return out


def _rotor_not_held(got):
    why = [w.split(":")[0] if w.startswith("NOT CONVERGED") else w for w in got.get("warnings", [])
           if w.startswith(("NOT CONVERGED", "CAVITATION"))]
    for key, words in (("thrust_share_stalled", "stalled"), ("thrust_share_outside_polar", "read outside their solved sections")):
        if (got.get(key) or 0) > SHARE:
            why.append(f"{100 * got[key]:.3g} % of the thrust is from rings that are {words} (over {100 * SHARE:g} %)")
    return why


@_guard
def propeller(body=None, blade=None, rpm=None, speed_m_s=None, mode=None, drive=None, ratio=1.0, design=None,
              fluid=None, at_c=None, pressure_pa=None, depth_m=None, pose=None, axis=None, centre=None, count=None,
              hub_mm=None, n=None, ncrit=9.0, trip=None, detail=False, source=None, time_limit_s=DEFAULT_SECONDS):
    """A rotor turned by a shaft or by the stream. `rpm` and `speed_m_s` (the stream along the shaft, 0
    for hover): one point, or lists for a table; `drive` in place of rpm finds where a motor or a load
    settles; `design` in place of a blade gives the blade of least induced loss."""
    began, deadline = time.monotonic(), _deadline(time_limit_s)
    f, pressure, said = _fluid(fluid, at_c, source, pressure_pa, depth_m)
    ncrit, trip, layer = _layer(ncrit, trip)
    if speed_m_s is None:
        raise NotMeasured("`speed_m_s` is needed: the stream along the shaft, 0 for a rotor standing still in the fluid")
    lists = isinstance(rpm, (list, tuple)) or isinstance(speed_m_s, (list, tuple))
    speeds = [_number(v, "speed_m_s") for v in (speed_m_s if isinstance(speed_m_s, (list, tuple)) else [speed_m_s])]
    rpms = [_number(v, "rpm", positive=True) for v in (rpm if isinstance(rpm, (list, tuple)) else [rpm]) if v is not None]
    medium = (f.density, f.viscosity, f.sound)
    more = _boils(f, pressure)
    if design is not None:
        out = _designed(design, rpms, speeds, body, blade, drive, mode, medium, ncrit, trip, deadline, more)
        made, check = out.pop("drawn")
        out["not_held"] = _rotor_not_held(out["check"])
        sim_view_propeller.remember(made, {**check, "not_held": _rotor_not_held(check)}, check["stations"], check["loads"],
                                    check["mode"])
        out["assumptions"].append(layer)
        return _finish(out, f, said, [], ROTOR_ERRORS, began)
    notes, place, hand, where = [], None, "right", None
    if blade is not None:
        if body is not None:
            raise NotMeasured("state `body` or `blade`, not both")
        b, mode = _stated_blade(blade), mode or blade.get("mode") or "propeller"
    else:
        place = _Place(pose)
        if body is None:
            found = [o.Label for o in model.bodies() if (model.stamp_of(o, STAMP) or {}).get("kind") == "blade"]
            if len(found) != 1:
                raise NotMeasured(f"name the `body`: {len(found) or 'no'} bodies were made by `blade(...)`"
                                  + (f" ({', '.join(found)})" if found else "; another solid is sliced (`axis`, `centre`)"))
            body = found[0]
        got = lifting_shape.stations(body, kind="blade", axis=axis, centre=centre, count=count, hub_mm=hub_mm, mode=mode, n=n,
                                     posed=place.posed(body))
        if not got.get("measured"):
            raise NotMeasured(got["summary"].removeprefix("NOT MEASURED: "))
        notes, hand, where = list(got["warnings"]), got["hand"], got["axis"]
        said += got["estimates"]
        mode = mode or got["mode"]
        b = prop_solver.Blade(got["blade"]["stations"], got["blade"]["hub_mm"], got["blade"]["tip_mm"], got["blade"]["count"])
    if any(abs(s.get("rake_mm") or 0.0) > 0.02 * b.stations[-1]["r_mm"] for s in b.stations):
        notes.append("the blade's rake (`rake_mm`, its lean along the shaft) moves where its loads act and is not in the flow")
    table = _Polars(_thinned([s["r_mm"] for s in b.stations], [s["coords"] for s in b.stations]), 0.0, ncrit, trip, deadline)
    reader = prop_solver._reader(table)
    if drive is not None:
        if rpms:
            raise NotMeasured("state `rpm`, or the `drive` that finds it, not both")
        got = prop_solver.match(b, drive, speeds[0], *medium, reader, mode, ratio=ratio, **more)
        if len(speeds) > 1:
            raise NotMeasured("`drive` takes one `speed_m_s`")
    elif not rpms:
        raise NotMeasured("`rpm` is needed, or the `drive` (a motor's figures, or {curve: [[rpm, N m], ...]}) that turns it")
    else:
        got = prop_solver.solve(b, rpms[-1], speeds[-1], *medium, reader, mode, **more)
    out = {"measured": True, **got}
    if lists:
        rows = prop_solver.sweep(b, rpms, speeds, *medium, reader, mode, **more)
        out["points"] = [{k: v for k, v in r.items() if k not in ("warnings", "cavitation")} | {"not_held": _rotor_not_held(r)}
                         for r in rows]
        out["warnings"].append("`points` has a row for each rpm and speed; the rest of the answer is of the last")
    out["blade"] = {"count": b.count, "hub_radius_mm": b.hub_mm, "tip_radius_mm": b.tip_mm, "hand": hand, "of": body or "stated"}
    out["polars_solved"], out["not_held"] = len(table.made()), _rotor_not_held(got)
    if place is not None:
        points = _rotor_points(got, where, hand, mode, b.count, b.stations)
        out["force_n"] = _numbers(np.sum([p[1] for p in points], axis=0))
        out["joints"] = place.joints({body: points}, {})
        per = len(got["loads"])
        rows = [place.load(body, points[k * per:(k + 1) * per])["loads"][0]["point_loads"] for k in range(b.count)]
        out["loads"] = [{"body": body, "loads": [{"faces": "faces()", "point_loads": [q for p in rows for q in p]}]}]
        out["assumptions"].append("`loads` are the fluid's on every blade; the pull of the rotor's own mass as it turns is not "
                                  "in them, nor can `stress` take it: at speed it is often the larger")
    stations = out.pop("stations")
    ring = out.pop("loads") if place is None else got["loads"]
    sim_view_propeller.remember(b, out, stations, ring, mode, hand, where, body if place is not None else None,
                                None if place is None else place.moved(body))
    if detail:
        keep = ["r_mm", "chord_mm", "pitch_deg", "inflow_deg", "alpha_deg", "re", "mach", "cl", "cd", "inside"]
        rows = [[s[k] for k in keep] + [q["axial_n"], q["in_plane_n"], q["twist_nmm"]] for s, q in zip(stations, ring)]
        out["rings"] = {"columns": keep + ["axial_n", "in_plane_n", "twist_nmm"], "rows": rows}
    out["assumptions"].append(layer)
    notes += _low_re([table])
    out["summary"] = (f"{mode} at {out['rpm']:g} rpm in {speeds[-1]:g} m/s: thrust {out['thrust_n']:.4g} N, torque "
                      f"{out['torque_nm']:.4g} N m, power {out['power_w']:.4g} W"
                      + (f", efficiency {out['efficiency']:.3g}" if out.get("efficiency") else "")
                      + (f", figure of merit {out['figure_of_merit']:.3g}" if out.get("figure_of_merit") else ""))
    return _finish(out, f, said, notes, ROTOR_ERRORS, began)


DESIGN_KEYS = ("thrust_n", "power_w", "tip_mm", "hub_mm", "count", "section", "cl", "stations")


def _designed(spec, rpms, speeds, body, blade, drive, mode, medium, ncrit, trip, deadline, more):
    if body is not None or blade is not None or drive is not None:
        raise NotMeasured("`design` makes a blade: leave out `body`, `blade` and `drive`")
    if not isinstance(spec, dict) or set(spec) - set(DESIGN_KEYS):
        raise NotMeasured(f"`design` is {{{', '.join(DESIGN_KEYS)}}}: thrust_n or power_w, and tip_mm and hub_mm RADII")
    missing = [k for k in ("tip_mm", "hub_mm", "count", "section") if spec.get(k) is None]
    if missing or len(rpms) != 1 or len(speeds) != 1:
        raise NotMeasured("a design needs one `rpm` and one `speed_m_s`" + (f", and `design.{'`, `design.'.join(missing)}`" if missing else ""))
    shape = _section(spec["section"], "`design.section`")
    table = _Polars([(0.0, shape.coords)], 0.0, ncrit, trip, deadline)
    got = prop_solver.design(rpms[0], speeds[0], _number(spec["tip_mm"], "design.tip_mm", positive=True),
                             _number(spec["hub_mm"], "design.hub_mm", positive=True),
                             int(_number(spec["count"], "design.count", positive=True)), *medium, prop_solver._reader(table),
                             thrust_n=spec.get("thrust_n"), power_w=spec.get("power_w"), cl=spec.get("cl"), mode=mode or "propeller",
                             coords=shape.coords, stations=int(spec.get("stations") or 11), **more)
    drawn = got.pop("drawn")
    rows = [{k: s[k] for k in ("r_mm", "chord_mm", "pitch_deg")} for s in got.pop("stations")]
    out = {"measured": True, **got, "rpm": rpms[0], "speed_m_s": speeds[0], "polars_solved": len(table.made()),
           "blade": {"stations": rows, "hub_mm": got["hub_mm"], "tip_mm": got["tip_mm"], "count": got["count"],
                     "section": spec["section"], "mode": got["mode"]}}
    out["drawn"] = drawn
    out["assumptions"].append("`blade` is what `propeller`'s `blade` takes, and its stations what the program's blade(...) "
                              "takes; hub_mm and tip_mm are RADII. Strength is not weighed: `stress` is asked for that")
    out["summary"] = (f"a {got['count']}-blade {got['mode']} of {2 * got['tip_mm']:g} mm across: thrust {got['thrust_n']:.4g} N, power "
                      f"{got['power_w']:.4g} W" + (f", efficiency {got['efficiency']:.3g}" if got.get("efficiency") else ""))
    return out
