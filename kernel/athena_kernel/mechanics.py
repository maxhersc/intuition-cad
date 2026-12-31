"""Testing a machine while it is built: mass, balance, statics, sweeps, beams.

The queries of `SIMULATION_MACHINES.md`, answered from the exact solids and the
joint records, and changing nothing. They are reached through the same
`measure` request as `measure.py`'s (`measure.run` falls back here), so the
bridge, the timeout, the kernel pool and the acceptance list need no new
protocol.

    mass(pose)          mass and centre of mass per body, per part, and for the
                        assembly, from volume x density
    balance(pose)       whether the centre of mass lies over the support
    sweep(joints)       drive joints through a range: the first collision, and
                        how far a body reaches
    beam, buckle        closed-form deflection, stress and Euler buckling
    bolts               whether a bolted joint slips, separates or overloads
                        its bolts, in closed form (`bolts.py`)
    statics(pose)       the torque (or force) each joint must hold at a pose,
                        for the weight of everything outboard of it and a payload
    held()              which bodies can slide out of their part and which
                        joints can slide apart (`held.py`)
    print               what a layer-by-layer printer would make of each made
                        body at the stated settings (`print_check.py`)
    cnc                 what a 3-axis mill would leave of each made body with the
                        stated cutters (`cnc_check.py`)
    joint_records()     each joint's axis, origin and limits, and the links
    thrust              propellers from a stated static thrust table: lift,
                        hover and each motor's force (`aero.py`)
    drag                the silhouette area along a flow, and 1/2 rho v^2 Cd A
    thermal             steady temperatures of a body by finite elements, from stated
                        heat, temperatures and convection (`thermal.py`); and over time,
                        with radiation, joints that resist and air that warms
    cooling             film coefficient, pressure drop and best size of a stated heat sink
                        or cold plate, from correlations (`cooling.py`)
    flow                air or coolant round the bodies in three dimensions, with their
                        heat (`flow.py`, `voxel_flow.py`)
    airfoil, wing, propeller
                        lift, drag, thrust and torque of sections, lifting surfaces and
                        rotors from their own shape (`lifting.py`)
    coupled             several of these over one clock, each driving the others
                        (`coupled.py`)
    drive(motors)       whether each motor holds and lifts its load, what it
                        draws, and the force a tip can push with (`drive.py`)

THEY READ AND NEVER WRITE. A pose is COMPUTED (`assembly.pose_state`) and
applied to private copies of the shapes, never to the document: no joint value,
no part placement and no history step changes, which the tests compare through
the design's fingerprint.

THEY ARE NOT ABOUT ANY KIND OF PART. A body has a name, a material and a
shape; a joint has an origin and an axis. Nothing here knows what an arm is.

EVERY ANSWER CARRIES ITS ASSUMPTIONS in words and the numbers it used, and
says what it could not know. A mass nobody gave is `missing` and the answer is
INCOMPLETE; it is never defaulted to zero and never guessed. A number the
caller stated carries its `source` and is USED whatever it is; `guess` (the
caller's own estimate) is an allowed source that is printed as one and never
withholds a result (SOURCES_INFORM.md).

Units: millimetres, degrees, grams, newtons, newton-metres. Gravity is -Z.
"""
import functools
import math
import time

import FreeCAD as App
import Part

from . import (aero, assembly, bolts as _bolts, cnc_check, contact, drive, fem_modes, kinds, layers,
               measure, model, print_check, structural, transmission)
from . import motion as _motion     # simulate("motion"): SIMULATION_DYNAMICS.md
from . import topology  # noqa: E402  simulate("topology"): TOPOLOGY.md
from . import manufacture  # noqa: E402  simulate("make"): TOPOLOGY.md section 12
from . import thermal as _thermal     # simulate("thermal"): docs/sim/thermal.md
from . import cooling as _cooling, flow as _flow     # noqa: E402  docs/sim/cooling.md
from . import lifting as _lifting   # noqa: E402  docs/sim/aerodynamics.md
from . import coupled as _coupled   # noqa: E402  docs/sim/coupled.md
from . import solid_props
from .model import KernelError

#: The distance from the lowest point within which a body's points count as
#: touching the ground, for the support polygon. Millimetres.
CONTACT_MM = 0.5
#: Chord deflection of the tessellation the support and reach read. Points lie
#: on the surface, so a distance read from them is short by at most this.
DEFLECTION_MM = 0.2

GRAVITY_NOTE = ("gravity acts along -Z (Z is up); g = 9.80665 m/s2")
DENSITY_NOTE = ("densities are the kernel's material table (ops.MATERIALS), "
                "which cites no datasheet")


def _r(value, places=4):
    return round(float(value), places) + 0.0


def _pt(p):
    return [_r(p[0]), _r(p[1]), _r(p[2])]


def _refuse(fn):
    """A bad argument is a refusal in a sentence, as everywhere in the kernel."""
    @functools.wraps(fn)      # `measure.run` reads the signature through this
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ValueError as exc:
            raise KernelError(str(exc)) from None
    return run


def _only(raw, allowed, label):
    if not isinstance(raw, dict):
        raise ValueError(f"{label} must be an object with {', '.join(allowed)}")
    stray = sorted(set(raw) - set(allowed))
    if stray:
        raise ValueError(f"{label} has no field {stray[0]!r}. Its fields are "
                         f"{', '.join(allowed)}")
    return raw


# ── a pose, computed ────────────────────────────────────────────────────────

class Scene:
    """The design's bodies, ready to be put in any pose without touching it.

    Each body's shape is copied once; `at(values)` computes the pose and
    places the copies. The shapes a `Pose` hands out are valid until the next
    `at` on the same scene.
    """

    def __init__(self):
        self.meta = model.meta()
        self.bodies = model.bodies()
        self.work = {o.Label: o.Shape.copy() for o in self.bodies}
        self.part = {}
        for o in self.bodies:
            parent = model.part_of(o)
            self.part[o.Label] = parent.Label if parent is not None else None
        self.joints = {j["name"]: j for j in self.meta["joints"]}

    def at(self, values=None, clamp=False, limits=True):
        values = self._values(values)
        wanted, motions, bases = assembly.pose_state(values, clamp)
        if limits and not clamp:
            for name, record in self.joints.items():
                low, high = record.get("min"), record.get("max")
                v = wanted[name]
                if (low is not None and v < low - 1e-9) or \
                        (high is not None and v > high + 1e-9):
                    unit = "mm" if record["motion"] == "slider" else "deg"
                    raise KernelError(
                        f"joint {name!r} is asked for {v:g} {unit}, outside "
                        f"its limits {low if low is not None else '-inf'} to "
                        f"{high if high is not None else '+inf'}. A test "
                        f"beyond the limits is not a pose the machine can "
                        f"take: change the pose, or the limits on purpose")
        return Pose(self, wanted, motions, bases)

    def _values(self, values):
        if values in (None, {}):
            return {}
        if not isinstance(values, dict):
            raise KernelError("`pose` is {joint: degrees or mm}")
        out = {}
        for name, v in values.items():
            if name not in self.joints:
                raise KernelError(
                    f"no joint named {name!r}. The joints are "
                    f"{sorted(self.joints) or 'none yet'}")
            try:
                out[name] = structural.number(v, f"pose[{name}]")
            except ValueError as exc:
                raise KernelError(str(exc)) from None
        return out


class Pose:
    def __init__(self, scene, wanted, motions, bases):
        self.scene, self.wanted = scene, wanted
        self.motions, self.bases = motions, bases
        self._placed = False

    def shapes(self):
        """{body: its solid in this pose}, in world coordinates."""
        s = self.scene
        for obj in s.bodies:
            label = s.part[obj.Label]
            if label is None:
                placement = obj.Placement
            else:
                placement = self.motions[label].multiply(
                    self.bases[label]).multiply(obj.Placement)
            s.work[obj.Label].Placement = placement
        self._placed = True
        return s.work

    def carried(self, p, body):
        """A point given in the as-built pose, moved as *body* moves."""
        label = self.scene.part.get(body)
        v = App.Vector(*p)
        return _tuple(self.motions[label].multVec(v)) if label else tuple(p)

    def part_of(self, body):
        return self.scene.part.get(body)


def _tuple(v):
    return (v.x, v.y, v.z)


def _solid_com(shape):
    """(volume mm3, (x, y, z)) of a shape's solids, or (0, None)."""
    solids = [solid_props.of(x) for x in shape.Solids if x.Volume > 0]
    total = sum(x["volume"] for x in solids)
    if total <= 0:
        return 0.0, None
    centre = [0.0, 0.0, 0.0]
    for x in solids:
        for i, k in enumerate(x["centre"]):
            centre[i] += x["volume"] * k
    return total, tuple(c / total for c in centre)


# ── what has mass ───────────────────────────────────────────────────────────

def _stated_masses(masses, scene):
    if masses in (None, {}):
        return {}
    if not isinstance(masses, dict):
        raise ValueError("`masses` is {body name: {mass_g, source}}")
    out = {}
    names = {o.Label for o in scene.bodies}
    for body, entry in masses.items():
        if body not in names:
            raise ValueError(
                f"`masses` names {body!r}, which is not a body. The bodies "
                f"are {sorted(names)}")
        _only(entry, ("mass_g", "source"), f"`masses[{body}]`")
        grams = structural.number(entry.get("mass_g"), f"masses[{body}].mass_g",
                                  positive=True)
        tag, text = structural.parse_source(entry.get("source"),
                                            f"the mass stated for {body!r}")
        out[body] = (grams, tag, text)
    return out


def _extras(extra, scene):
    if extra in (None, []):
        return []
    if not isinstance(extra, list):
        raise ValueError("`extra` is a list of {name, mass_g, source, body, at}")
    names = {o.Label for o in scene.bodies}
    out = []
    for n, entry in enumerate(extra):
        label = f"`extra[{n}]`"
        _only(entry, ("name", "mass_g", "source", "body", "at"), label)
        name = str(entry.get("name") or "").strip()
        if not name:
            raise ValueError(f"{label} needs a `name`")
        grams = structural.number(entry.get("mass_g"), f"{label}.mass_g",
                                  positive=True)
        tag, text = structural.parse_source(entry.get("source"),
                                            f"the extra mass {name!r}")
        body = entry.get("body")
        if body is not None and body not in names:
            raise ValueError(f"{label}: {body!r} is not a body. The bodies "
                             f"are {sorted(names)}")
        at = (structural.point(entry["at"], f"{label}.at")
              if entry.get("at") is not None else None)
        if at is None and body is None:
            raise ValueError(f"{label} ({name}) needs `at` [x, y, z], or the "
                             f"`body` it sits on")
        out.append({"name": name, "mass_g": grams, "tag": tag, "source": text,
                    "body": body, "at": at})
    return out


def mass_model(pose, masses=None, extra=None):
    """Everything with a mass at *pose*: (items, missing, shapes).

    An item is {name, kind, part, mass_g, com, tag, source, volume_mm3,
    density}. A body with no material and no stated mass is `missing`: it is
    named, never counted as zero.
    """
    scene = pose.scene
    stated = _stated_masses(masses, scene)
    extras = _extras(extra, scene)
    shapes = pose.shapes()
    items, missing = [], []
    for obj in scene.bodies:
        name = obj.Label
        volume, com = _solid_com(shapes[name])
        material = model.stamp_of(obj, "material") or {}
        density = material.get("density_g_cm3")
        part_kind, _ = kinds.kind_of(obj)
        item = {"name": name, "part": scene.part[name], "volume_mm3": volume,
                "material": material.get("name"), "density": density,
                "com": com, "mass_g": None, "tag": None, "source": None,
                "kind": "body", "part_kind": part_kind}
        if name in stated:
            grams, tag, text = stated[name]
            item.update(mass_g=grams, tag=tag, source=text, kind="stated")
            if com is None:
                bb = model.bbox(shapes[name])
                item["com"] = (bb.Center.x, bb.Center.y, bb.Center.z)
        elif com is not None:
            # By KIND (PART_KINDS.md): a made body weighs its material's density
            # times its volume; a bought body weighs what its maker says (stated
            # with a source, or the library entry's) and is MISSING otherwise,
            # never a density-table guess; a library part's own cited density is
            # allowed (`kinds.mass_of`).
            grams, tag, text, why, ignored = kinds.mass_of(
                part_kind, kinds.record_of(obj), material, volume)
            if grams is not None:
                item["mass_g"] = grams
                if tag:
                    item.update(tag=tag, source=text)
            else:
                item["why_missing"] = why
                if ignored:
                    item["ignored_material"] = ignored
                missing.append(name)
        else:
            item["why_missing"] = ("it is not a solid" if density
                                   else "it has no material")
            missing.append(name)
        items.append(item)
    for e in extras:
        if e["body"] is not None:
            at = (pose.carried(e["at"], e["body"]) if e["at"] is not None
                  else _solid_com(shapes[e["body"]])[1])
            if at is None:
                raise ValueError(f"extra mass {e['name']!r} sits on "
                                 f"{e['body']!r}, which has no solid to take "
                                 f"a position from: give `at`")
        else:
            at = e["at"]
        items.append({"name": e["name"], "part": pose.part_of(e["body"])
                      if e["body"] else None, "kind": "extra", "com": at,
                      "mass_g": e["mass_g"], "tag": e["tag"],
                      "source": e["source"], "volume_mm3": None,
                      "material": None, "density": None, "body": e["body"]})
    return items, missing, shapes


def _guessed(items):
    return [i["name"] for i in items if i.get("tag") == "guess"]


def _item_out(i):
    out = {"name": i["name"], "kind": i["kind"], "part": i["part"],
           "mass_g": None if i["mass_g"] is None else _r(i["mass_g"]),
           "com_mm": None if i["com"] is None else _pt(i["com"])}
    if i.get("volume_mm3") is not None:
        out["volume_mm3"] = _r(i["volume_mm3"], 3)
    if i.get("material"):
        out["material"] = i["material"]
    if i.get("tag"):
        out["source"] = i["source"]
    if i.get("why_missing"):
        out["why_missing"] = i["why_missing"]
    if i.get("part_kind") and i["part_kind"] != "made":
        out["part_kind"] = i["part_kind"]
    if i.get("ignored_material"):
        out["ignored_material"] = i["ignored_material"]
    return out


def _pose_words(pose):
    moved = {k: v for k, v in pose.wanted.items() if abs(v) > 1e-12}
    return ", ".join(f"{k} = {v:g}" for k, v in moved.items()) or "all joints at 0"


def _totals(items):
    known = [(i["mass_g"], i["com"]) for i in items if i["mass_g"] is not None]
    return structural.combine(known)


@_refuse
def mass(pose=None, masses=None, extra=None):
    """Mass and centre of mass of every body, every part and the assembly at
    a pose: volume x density per body (the exact solid's centre of mass),
    plus the masses the caller states. A body with no mass is listed under
    `missing` and the total is INCOMPLETE: a lower bound, never a guess."""
    scene = Scene()
    if not scene.bodies:
        raise KernelError("there is no body to weigh")
    p = scene.at(pose)
    items, missing, _ = mass_model(p, masses, extra)
    total, com = _totals(items)
    parts = {}
    for i in items:
        if i["mass_g"] is None or i["part"] is None:
            continue
        parts.setdefault(i["part"], []).append((i["mass_g"], i["com"]))
    part_rows = []
    for name, group in parts.items():
        grams, c = structural.combine(group)
        part_rows.append({"part": name, "mass_g": _r(grams),
                          "com_mm": None if c is None else _pt(c),
                          "complete": not any(
                              i["part"] == name and i["mass_g"] is None
                              for i in items)})
    guessed = _guessed(items)
    out = {"pose": {k: _r(v) for k, v in p.wanted.items()},
           "bodies": [_item_out(i) for i in items],
           "parts": part_rows, "missing": missing,
           "total_mass_g": _r(total), "com_mm": None if com is None else _pt(com),
           "complete": not missing, "lower_bound": bool(missing),
           "guessed": guessed,
           "assumptions": [DENSITY_NOTE,
                           f"pose: {_pose_words(p)}",
                           "mass = solid volume x density for a made body; a bought "
                           "body's mass is the one stated for it (or its library "
                           "entry's), never a density; the centre of mass is the "
                           "exact solid's, at that pose"]}
    if any(i["kind"] == "stated" for i in items):
        out["assumptions"].append("a stated mass replaces the density mass of "
                                  "that body, with the source the caller gave")
    head = f"total {out['total_mass_g']:.2f} g"
    if com is not None:
        head += (f", centre of mass ({com[0]:.2f}, {com[1]:.2f}, "
                 f"{com[2]:.2f}) mm")
    if missing:
        head += (f". INCOMPLETE: no mass for {', '.join(missing)}, so the "
                 f"total is a lower bound and the centre of mass is only that "
                 f"of what has one")
    if guessed:
        head += f". The caller's own estimate: {', '.join(guessed)}"
    out["summary"] = head
    return out


def _support_points(grounded, shapes, contact_mm):
    pts = []
    for name, shape in shapes.items():
        if name not in grounded:
            continue
        vertices = shape.tessellate(DEFLECTION_MM)[0]
        pts += [(v.x, v.y, v.z) for v in vertices]
    if not pts:
        return []
    low = min(p[2] for p in pts)
    return [(p[0], p[1]) for p in pts if p[2] <= low + contact_mm]


@_refuse
def balance(pose=None, masses=None, extra=None, footprint=None,
            contact_mm=CONTACT_MM):
    """Whether the assembly's centre of mass lies over its support: the convex
    hull of the lowest points of the grounded part (or a `footprint`
    polygon [[x, y], ...] the caller states), and the signed distance in mm
    from the centre of mass, projected down, to the hull's nearest edge."""
    scene = Scene()
    p = scene.at(pose)
    items, missing, shapes = mass_model(p, masses, extra)
    total, com = _totals(items)
    if com is None:
        raise KernelError("nothing has a mass, so there is no centre of mass "
                          "to test. Give a material, or `masses`")
    contact = structural.number(contact_mm, "contact_mm", positive=True)
    if footprint is not None:
        if not isinstance(footprint, list) or len(footprint) < 3:
            raise ValueError("`footprint` is a polygon: three or more [x, y] "
                             "points in mm")
        pts = [tuple(structural.number(v, "footprint") for v in q)
               for q in footprint if isinstance(q, (list, tuple)) and len(q) == 2]
        if len(pts) != len(footprint):
            raise ValueError("every `footprint` point is [x, y]")
        source = "the polygon the caller stated"
    else:
        grounded = scene.meta.get("grounded") or []
        if not grounded:
            raise KernelError(
                "nothing is grounded, so there is no base to stand on. Ground "
                "the base part (make_component grounded='yes'), or give "
                "`footprint` [[x, y], ...]")
        on = {n for n, part in scene.part.items() if part in grounded}
        pts = _support_points(on, shapes, contact)
        source = (f"the points of {', '.join(grounded)} within {contact:g} mm "
                  f"of its lowest point")
    hull = structural.convex_hull(pts)
    if len(hull) < 3:
        raise KernelError(
            "the support is a point or a line, so there is no area to stand "
            "on. Give `footprint` [[x, y], ...] where it really rests")
    margin = structural.signed_margin((com[0], com[1]), hull)
    guessed = _guessed(items)
    out = {"pose": {k: _r(v) for k, v in p.wanted.items()},
           "com_mm": _pt(com), "total_mass_g": _r(total),
           "support_hull_mm": [[_r(x), _r(y)] for x, y in hull],
           "support_from": source, "margin_mm": _r(margin),
           "over_support": margin >= 0, "complete": not missing,
           "missing": missing, "guessed": guessed,
           "assumptions": [GRAVITY_NOTE, DENSITY_NOTE,
                           f"pose: {_pose_words(p)}",
                           "a static test: the centre of mass, projected "
                           "straight down, against the support. Nothing "
                           "about tipping under acceleration or a push"]}
    word = (f"centre of mass ({com[0]:.2f}, {com[1]:.2f}) is "
            f"{abs(margin):.2f} mm {'inside' if margin >= 0 else 'OUTSIDE'} "
            f"the support")
    if missing:
        word += (f". INCOMPLETE: no mass for {', '.join(missing)}; a missing "
                 f"mass can move the centre anywhere, so this proves neither "
                 f"that it stands nor that it tips")
    if guessed:
        word += f". The caller's own estimate: {', '.join(guessed)}"
    out["summary"] = word
    return out


# ── statics ─────────────────────────────────────────────────────────────────

def _payload(payload, scene):
    """A payload as an `extra` entry: it must sit on a body, or no joint can
    be told to hold it."""
    if payload is None:
        return []
    _only(payload, ("mass_g", "source", "body", "at"), "`payload`")
    if not payload.get("body"):
        raise ValueError("`payload` needs `body`, the body that carries it "
                         "(so the joints outboard of that body hold it)")
    return [dict(payload, name="payload")]


def _force(force, scene):
    """[(body, at (as built), vector N, tag, text)] of one stated force or a list of them."""
    if isinstance(force, list):
        return [row for one in force for row in _force(one, scene)]
    if force is None:
        return []
    _only(force, ("n", "source", "body", "at"), "`force`")
    vec = structural.point(force.get("n"), "force.n")
    tag, text = structural.parse_source(force.get("source"), "the force")
    body = force.get("body")
    if body not in {o.Label for o in scene.bodies}:
        raise ValueError("`force` needs `body`, the body that carries it "
                         f"(one of {sorted(o.Label for o in scene.bodies)})")
    at = structural.point(force.get("at"), "force.at")
    return [(body, at, vec, tag, text)]


def _ratings(ratings, names):
    if ratings in (None, {}):
        return {}
    if not isinstance(ratings, dict):
        raise ValueError("`ratings` is {joint: {value, source}}")
    out = {}
    for joint, entry in ratings.items():
        if joint not in names:
            raise ValueError(f"`ratings` names {joint!r}, which is not one of "
                             f"the joints being tested ({sorted(names)})")
        _only(entry, ("value", "source"), f"`ratings[{joint}]`")
        value = structural.number(entry.get("value"), f"ratings[{joint}].value",
                                  positive=True)
        tag, text = structural.parse_source(entry.get("source"),
                                            f"the rating of {joint!r}")
        out[joint] = (value, tag, text)
    return out


def _outboard(scene):
    """{joint: the set of parts it carries}: the mover and everything reached
    through the joints below it."""
    live = [j for j in scene.meta["joints"] if not j.get("is_suppressed")]
    below = {}
    for j in live:
        below.setdefault(j["part_two"], []).append(j["part_one"])

    def carried(part, seen):
        if part in seen:
            return seen
        seen.add(part)
        for child in below.get(part, []):
            carried(child, seen)
        return seen

    return {j["name"]: carried(j["part_one"], set()) for j in live}


def _lever_mm(point, origin, axis):
    r = structural.sub(point, origin)
    along = structural.dot(r, axis)
    perp = (r[0] - along * axis[0], r[1] - along * axis[1], r[2] - along * axis[2])
    return (perp[0] ** 2 + perp[1] ** 2 + perp[2] ** 2) ** 0.5


@_refuse
def statics(pose=None, payload=None, force=None, joints=None, masses=None,
            extra=None, ratings=None, springs=None):
    """The load each joint must hold at a pose, from the weight of everything
    outboard of it: a revolute or cylindrical joint, the torque about its
    axis in N*m (axis . sum(r x F) over each mass's weight); a slider, the
    force along its axis in N. `payload` {mass_g, source, body, at} and
    `force` {n, source, body, at} (or a list of them) are loads the caller states, carried by a
    body (`at` is in the as-built pose and moves with it). `ratings`
    {joint: {value, source}} compares each load with a rating the CALLER
    gives: none is looked up, because no library part holds a sourced one.
    `springs` (`springs.py`, as `motion` takes it) adds each sprung joint's
    spring at this pose, and `settles`: where the sprung joints come to rest."""
    scene = Scene()
    if not scene.meta["joints"]:
        raise KernelError("there are no joints to hold anything: add them "
                          "with `joint`")
    p = scene.at(pose)
    carried_by = _outboard(scene)
    wanted_joints = list(carried_by)
    if joints not in (None, []):
        if not isinstance(joints, list):
            raise ValueError("`joints` is a list of joint names")
        unknown = [j for j in joints if j not in scene.joints]
        if unknown:
            raise ValueError(f"no joint named {unknown[0]!r}. The joints are "
                             f"{sorted(scene.joints)}")
        wanted_joints = [j for j in wanted_joints if j in joints]
    extras = list(extra or [])
    if not isinstance(extras, list):
        raise ValueError("`extra` is a list of {name, mass_g, source, body, at}")
    for n, e in enumerate(extras):
        if isinstance(e, dict) and not e.get("body"):
            raise ValueError(f"`extra[{n}]` needs `body`: a mass no body "
                             f"carries loads no joint")
    items, missing, _ = mass_model(p, masses, extras + _payload(payload, scene))
    pushed = _force(force, scene)
    rating = _ratings(ratings, set(wanted_joints))
    loadable = {n: _own_load(scene, p, n, carried_by[n], items, pushed)
                for n in carried_by if scene.joints[n]["motion"] not in ("ball", "rigid")}
    links = _drive_links(scene, loadable)
    through = transmission.reflect({n: o["total"] for n, o in loadable.items()}, links)
    rows, skipped, linked = [], [], False
    for name in wanted_joints:
        record = scene.joints[name]
        if record["motion"] in ("ball", "rigid"):
            skipped.append(f"{name} ({record['motion']}): "
                           f"{'three torque components, not reported' if record['motion'] == 'ball' else 'a fixed joint holds everything, nothing is asked of it'}")
            continue
        own = loadable[name]
        origin, axis, loads = own["origin"], own["axis"], own["loads"]
        unknown, guessed = list(own["unknown"]), list(own["guessed"])
        mine = carried_by[name]
        unit = own["unit"]
        back = through[name]
        total = back["load"]
        mass_out = sum(i["mass_g"] for i in items
                       if i["part"] in mine and i["mass_g"] is not None)
        row = {"joint": name, "motion": record["motion"],
               "axis_world": [_r(a, 6) for a in axis],
               "origin_world_mm": _pt(origin), "outboard_parts": sorted(mine),
               "outboard_mass_g": _r(mass_out), "terms": own["terms"]}
        link_words = ""
        if back["through"]:
            linked = True
            link_words = _carry(row, back, links, loadable, through, unknown, guessed)
        driven_by = [{"link": k["name"], "joint": k["driver"]}
                     for k in links if k["driven"] == name]
        if driven_by:
            linked = True
            row["driven_by"] = driven_by
        row.update({"load": _r(total, 6), "load_abs": _r(abs(total), 6), "unit": unit,
                    "complete": not unknown, "missing": unknown, "guessed": guessed})
        if name in rating:
            value, tag, text = rating[name]
            row["rating"] = {"value": value, "unit": unit, "source": text,
                             "guess": tag == "guess"}
            row["ratio"] = _r(abs(total) / value, 4)
            row["within_rating"] = None if unknown else abs(total) <= value
        held = structural.joint_carried(origin, axis, loads)
        row["carried"] = {k: (_pt(v) if isinstance(v, tuple) else _r(v, 6))
                          for k, v in held.items()}
        words = (f"{name} ({record['motion']}) holds {abs(total):.4f} {unit}") + link_words
        at = ", ".join(f"{v:g}" for v in _pt(origin))
        if record["motion"] == "slider":
            m_all = sum(v * v for v in held["moment_nm"]) ** 0.5
            words += (f"; its guide carries {held['force_across_n']:.3f} N across "
                      f"the axis and {m_all:.4f} N*m about its origin ({at})")
        else:
            words += (f"; its shaft or bearing carries "
                      f"{held['force_across_n']:.3f} N across the axis, "
                      f"{abs(held['force_along_n']):.3f} N along it and "
                      f"{held['moment_across_nm']:.4f} N*m across the axis "
                      f"about its origin ({at})")
        for d in driven_by:
            words += (f"; link {d['link']!r} lets {d['joint']} drive it, so this load "
                      f"reaches {d['joint']}")
        if unknown:
            words += (f". INCOMPLETE: no mass for {', '.join(unknown)} outboard "
                      f"of it, which can add load of either sign, so this is "
                      f"the load of the known masses only")
        if name in rating:
            words += (f"; rating {rating[name][0]:g} {unit} ({rating[name][2]}): "
                      f"{row['ratio'] * 100:.0f}% of it")
        if guessed:
            words += f". The caller's own estimate: {', '.join(guessed)}"
        row["summary"] = words
        rows.append(row)
    if not rows:
        raise KernelError("no joint here can be loaded: " + "; ".join(skipped)
                          if skipped else "no joint was asked for")
    side = ("JOINT-SIDE load: a motor's torque is this divided by the gear "
            "ratio and efficiency, which are the caller's to state")
    if linked:
        side = ("a joint that drives others through motion links holds its own load "
                "plus each driven joint's load x ratio / efficiency (a slider and a "
                "revolute joint through the travel per radian), so a motor on it is "
                "judged at its own shaft; the efficiency is taken in the DRIVING "
                "direction (back-driving a lossy transmission asks less, and that is "
                "not computed); a link with none stated is taken as 1. A driven "
                "joint's own row is the load at that joint. Tooth and belt forces on "
                "shafts and bearings are not in `carried`. A motor's own gearbox "
                "that is not a link here is still the caller's to divide by")
    out = {"pose": {k: _r(v) for k, v in p.wanted.items()}, "joints": rows,
           "skipped": skipped, "missing": missing,
           "assumptions": [
               GRAVITY_NOTE, DENSITY_NOTE, f"pose: {_pose_words(p)}",
               "static only: the weights of the bodies outboard of each joint "
               "and the loads stated; no acceleration, friction, bearing "
               "preload or cable pull",
               side,
               "a rating is the caller's, with its source: none is looked up "
               "(no library part holds a sourced torque). A servo's stall "
               "torque is not its continuous torque",
               "a load beyond a joint's own range is not tested; each joint's "
               "axis and origin are those of the pose",
               "`carried` is the rest of what the loads put on the joint: the "
               "resultant force split along and across the axis (N) and its "
               "moment about the joint's origin split the same way (N*m); the "
               "moment across depends on where the origin sits along the axis"]}
    out["summary"] = "\n".join(r["summary"] for r in rows)
    if springs not in (None, {}):
        _spring_statics(out, scene, p, springs, mass_model(
            scene.at(None, limits=False), masses, extras + _payload(payload, scene))[0],
            missing, pushed, carried_by)
    return out


def _spring_statics(out, scene, p, raw, built, missing, pushed, carried_by):
    """Put on `statics`' answer what the springs push at its pose (`spring` on each sprung row)
    and `settles`: the rest of the sprung joints (and of what gear links tie to them) under the
    springs, the weights and the stated force, every other joint held where the pose has it."""
    from . import springs as sprung
    from .motion import _Inputs
    inputs = _Inputs()
    on = sprung.read(raw, scene.joints, inputs.tag, {o.Label for o in scene.bodies})
    notes = []
    points = {k: on.pop(k) for k in [k for k, s in on.items() if s.get("between")]}
    for key, s in points.items():
        if not s["stop_stiffness"] and (s["stop_low"], s["stop_high"]) != (None, None):
            points[key] = dict(s, stop_stiffness=1e4)
            notes.append(f"{key}: a rigid stop between two points is settled as a stop of 10,000 N/mm, "
                         f"so it rests past it by its force / 10,000, mm")
    for key in [k for k in on if k.endswith(":slide")]:
        notes.append(f"{key}: a pose holds a cylindrical joint's turn only, so its slide is not "
                     f"settled here (run `motion`)")
        del on[key]
    on = {s["joint"]: (key, s) for key, s in on.items()}

    def ends_of(at, s):
        return [tuple(e["at"]) if e["body"] is None else at.carried(tuple(e["at"]), e["body"])
                for e in s["between"]]

    def length(at, s):
        return math.dist(*ends_of(at, s))

    def on_ends(at, s, force):
        """The push *force* (N, apart) as it falls on each end's mount."""
        a, b = ends_of(at, s)
        d = math.dist(a, b) or 1.0
        unit = [(y - x) / d for x, y in zip(a, b)]
        rows = []
        for end, point, sign in zip(s["between"], (a, b), (-1.0, 1.0)):
            vector = [sign * force * n for n in unit]
            label = end["body"] and at.part_of(end["body"])
            own = (_tuple(at.motions[label].Rotation.inverted().multVec(App.Vector(*vector))) if label
                   else tuple(vector))
            rows.append({"body": end["body"], "at": end["at"], "point_mm": _pt(point),
                         "force_n": [_r(v, 6) for v in vector], "force_body_n": [_r(v, 6) for v in own]})
        return rows

    def moving(name):
        return joints_of(name) not in ("ball", "rigid") and name in carried_by

    def joints_of(name):
        return scene.joints[name]["motion"]

    # the joints a point spring's length hangs on: those that move one end and not the other
    stretched = {j for s in points.values() for j in carried_by if moving(j) and
                 len({bool(e["body"] and scene.part[e["body"]] in carried_by[j]) for e in s["between"]}) == 2}

    # what each spring puts on the joints at the pose
    between = {}
    for key, s in points.items():
        now = length(p, s)
        force = sprung.at_rest(s, key, now)[0]
        out.setdefault("springs_between", []).append(
            {"name": key, "length_mm": _r(now, 6), "travel_mm": _r(now - s["free_at"], 6),
             "force_n": _r(force, 6), "ends": on_ends(p, s, force)})
        for name in stretched:
            h = 1e-3
            d_length = (length(scene.at({**p.wanted, name: p.wanted[name] + h}, limits=False), s)
                        - length(scene.at({**p.wanted, name: p.wanted[name] - h}, limits=False), s)) / (2 * h)
            if joints_of(name) != "slider":
                d_length *= 180 / math.pi * 1e-3       # N x mm per rad -> N*m
            between[name] = between.get(name, 0.0) + force * d_length
    for row in out["joints"]:
        extra = 0.0
        if row["joint"] in on:
            key, s = on[row["joint"]]
            q = p.wanted[row["joint"]]
            force = sprung.at_rest(s, key, q)[0]
            extra = force
            row["spring"] = {"force": _r(force, 6), "travel": _r(q - s["free_at"], 6),
                             "units": sprung.units(s["slide"]),
                             "load_left": _r(row["load"] + force, 6)}
            row["summary"] += (f"; its spring pushes {force:+.4g} {row['unit']} toward +axis here, "
                               f"which leaves {row['load'] + force:+.4g} {row['unit']}")
        if row["joint"] in between:
            force = between[row["joint"]]
            row["springs_between"] = {"load": _r(force, 6), "load_left": _r(row["load"] + extra + force, 6)}
            row["summary"] += (f"; the springs between points put {force:+.4g} {row['unit']} on it here, "
                               f"which leaves {row['load'] + extra + force:+.4g} {row['unit']}")

    # the unknowns: one joint for each group that gear links move together
    groups, taken = [], set()
    for name in dict.fromkeys([*on, *sorted(stretched)]):
        if name in taken:
            continue
        ratios = {j: r for j, r in assembly.linked_values({name: 1.0}).items() if r}
        taken |= set(ratios)
        groups.append((name, ratios))
    base = {j: v for j, v in p.wanted.items() if j not in taken}
    bounds = []
    for name, ratios in groups:
        low, high = -math.inf, math.inf
        for j, r in ratios.items():
            record, s = scene.joints[j], on.get(j, (None, None))[1]
            lows, highs = [record.get("min")], [record.get("max")]
            if s and not s["stop_stiffness"]:
                lows.append(s["stop_low"])
                highs.append(s["stop_high"])
            a = max((v for v in lows if v is not None), default=-math.inf)
            b = min((v for v in highs if v is not None), default=math.inf)
            a, b = sorted((a / r, b / r))
            low, high = max(low, a), min(high, b)
        if low > high:
            raise ValueError(f"the limits and rigid stops of {sorted(ratios)} leave them nowhere "
                             f"to be together")
        bounds.append((None if low == -math.inf else low, None if high == math.inf else high))

    def pose_of(x):
        values = dict(base)
        values.update({name: v for (name, _), v in zip(groups, x)})
        return scene.at(values, limits=False)

    def evaluate(x):
        at = pose_of(x)
        moved = []
        V = 0.0
        for i in built:
            if i["mass_g"] is None or not i["part"]:
                continue
            com = _tuple(at.motions[i["part"]].multVec(App.Vector(*i["com"])))
            weight = structural.weight_n(i["mass_g"])
            V += weight * com[2] / 1000.0
            moved.append({**i, "com": com})
        for one in pushed:
            if at.part_of(one[0]):
                V -= structural.dot(one[2], at.carried(one[1], one[0])) / 1000.0
        gradient = []
        for _, ratios in groups:
            g = 0.0
            for j, r in ratios.items():
                record = scene.joints[j]
                if record["motion"] in ("ball", "rigid") or j not in carried_by:
                    continue
                load = _own_load(scene, at, j, carried_by[j], moved, pushed)["total"]
                key, s = on.get(j, (None, None))
                if s:
                    load += sprung.at_rest(s, key, at.wanted[j])[0]
                g -= load * r * sprung.work_factor(record["motion"] == "slider")
            gradient.append(g)
        for j, (key, s) in on.items():
            V += sprung.at_rest(s, key, at.wanted[j])[1]
        for key, s in points.items():
            force, stored = sprung.at_rest(s, key, length(at, s))
            V += stored
            for i in range(len(groups)):
                h = 1e-3
                up, down = (pose_of([v + d * (k == i) for k, v in enumerate(x)]) for d in (h, -h))
                gradient[i] -= force * (length(up, s) - length(down, s)) / (2 * h) * 1e-3
        return V, gradient

    out["springs"] = [sprung.words(key, s) for key, s in [*on.values(), *points.items()]]
    out["guessed"] = sorted(set(inputs.guessed))
    if not groups:
        out["warnings"] = notes + inputs.notes
        return
    got = sprung.settle(evaluate, [p.wanted[name] for name, _ in groups], bounds)
    at = pose_of(got["x"])
    moved = [{**i, "com": _tuple(at.motions[i["part"]].multVec(App.Vector(*i["com"])))}
             if i["part"] and i["com"] is not None else i for i in built]
    rows = []
    for j in dict.fromkeys(j for _, ratios in groups for j in ratios):
        record = scene.joints[j]
        unit = "mm" if record["motion"] == "slider" else "deg"
        value = at.wanted[j]
        row = {"joint": j, "value": _r(value, 5), "unit": unit}
        if j in carried_by and record["motion"] not in ("ball", "rigid"):
            own = _own_load(scene, at, j, carried_by[j], moved, pushed)
            row.update(load=_r(own["total"], 6), load_unit=own["unit"])
        if j in on:
            key, s = on[j]
            stop = None
            for end, sign in (("low", -1), ("high", 1)):
                edge = s[f"stop_{end}"]
                if edge is not None and sign * (value - edge) >= -1e-6:
                    stop = end
            row.update(travel=_r(value - s["free_at"], 5),
                       spring_force=_r(sprung.at_rest(s, key, value)[0] - sprung.stop_push(s, value), 6),
                       stop=stop, units=sprung.units(s["slide"]))
            if s["stop_stiffness"]:
                row["stop_force"] = _r(sprung.stop_push(s, value), 6)
            outside = sprung.off_curve(s, value, value)
            if outside:
                notes.append(f"the spring on {key}: at rest " + outside)
        rows.append(row)
    found = got["found"]
    if not found:
        words = f"DOES NOT SETTLE: {got['why']}"
    else:
        how = {True: "settles", False: "balances, but UNSTABLY,", None: "is in neutral balance (it "
               "stays wherever it is put; one such place:)"}[got["stable"]]
        words = f"it {how} at " + ", ".join(
            f"{r['joint']} {r['value']:g} {r['unit']}" + (f" (on its {r['stop']} stop)" if r.get("stop")
                                                          else "") for r in rows)
        if missing:
            words += f". INCOMPLETE: no mass for {', '.join(missing)}, so it rests elsewhere"
    out["settles"] = {"found": found, "stable": got["stable"], "why": got["why"],
                      "pose": {r["joint"]: r["value"] for r in rows} if found else None,
                      "joints": rows if found else [], "complete": not missing,
                      "iterations": got["iterations"], "summary": words}
    if points and found:
        rest = []
        for key, s in points.items():
            now = length(at, s)
            force = sprung.at_rest(s, key, now)[0]
            rest.append({"name": key, "length_mm": _r(now, 6), "travel_mm": _r(now - s["free_at"], 6),
                         "force_n": _r(force, 6), "ends": on_ends(at, s, force)})
        out["settles"]["springs_between"] = rest
    out["warnings"] = notes + inputs.notes
    out["assumptions"].append(
        "`settles` is where the springs, the weights and the stated force balance, found downhill "
        "from the pose given, so a machine with several rests answers the one it reaches from "
        "there; a joint settles when a spring is on it, or between points it moves apart, or is "
        "geared to such a one, and the others are held at the pose; the grounded "
        "part is fixed (no floor under anything else); no friction or damping, and gear links "
        "lose nothing; `load` and ratings above are the pose's, springs left out")
    out["summary"] += "\n" + words


def joint_frame(p, name):
    """A joint's (origin, axis) where the pose *p* has them."""
    record = p.scene.joints[name]
    moved = p.motions[record["part_two"]]
    return (_tuple(moved.multVec(App.Vector(*record["origin"]))),
            _tuple(moved.Rotation.multVec(App.Vector(*assembly.AXES[record["axis"]]))))


def _own_load(scene, p, name, mine, items, pushed):
    """What the weights outboard of joint *name* (and a stated force carried
    there) put on it, with no motion link counted."""
    record = scene.joints[name]
    origin, axis = joint_frame(p, name)
    terms, loads, unknown = [], [], []
    for i in items:
        if i["part"] not in mine:
            continue
        if i["mass_g"] is None:
            unknown.append(i["name"])
            continue
        load = (i["com"], (0.0, 0.0, -structural.weight_n(i["mass_g"])))
        loads.append(load)
        terms.append({"name": i["name"], "mass_g": _r(i["mass_g"]),
                      "at_mm": _pt(i["com"]),
                      "lever_mm": _r(_lever_mm(i["com"], origin, axis), 3),
                      "load": _r(structural.joint_load(
                          record["motion"], origin, axis, [load]), 6)})
    guessed = [i["name"] for i in items
               if i["part"] in mine and i.get("tag") == "guess"]
    for one in pushed:
        if p.part_of(one[0]) not in mine:
            continue
        at = p.carried(one[1], one[0])
        load = (at, one[2])
        loads.append(load)
        terms.append({"name": "the stated force", "force_n": _pt(one[2]),
                      "at_mm": _pt(at),
                      "lever_mm": _r(_lever_mm(at, origin, axis), 3),
                      "load": _r(structural.joint_load(
                          record["motion"], origin, axis, [load]), 6)})
        if one[3] == "guess" and "the stated force" not in guessed:
            guessed.append("the stated force")
    return {"origin": origin, "axis": axis, "terms": terms, "loads": loads,
            "unknown": unknown, "guessed": guessed,
            "unit": "N" if record["motion"] == "slider" else "N*m",
            "total": structural.joint_load(record["motion"], origin, axis, loads)}


def _drive_links(scene, loadable):
    """The motion links as `transmission.reflect` reads them: joint_one drives."""
    out = []
    for k in scene.meta.get("links", []):
        one, two = k.get("joint_one"), k.get("joint_two")
        if k.get("is_suppressed") or one not in loadable or two not in loadable:
            continue
        ratio = (float(k["value_two"]) / float(k["value_one"])
                 * (-1.0 if k.get("is_reversed") else 1.0))
        out.append({"name": k.get("name"), "driver": one, "driven": two,
                    "ratio": ratio,
                    "k": transmission.si_ratio(scene.joints[one]["motion"],
                                               scene.joints[two]["motion"], ratio),
                    "efficiency": k.get("efficiency"),
                    "efficiency_source": k.get("efficiency_source"),
                    "efficiency_unused": k.get("efficiency_unused")})
    return out


def _carry(row, back, links, loadable, through, unknown, guessed):
    """Put on a driver joint's row what comes back to it through its links, and
    carry what is missing or guessed downstream up to it. Returns the words."""
    by_name = {k["name"]: k for k in links}
    unit = loadable[row["joint"]]["unit"]
    row["own_load"] = _r(back["own"], 6)
    row["through_links"] = []
    unstated, words = [], ""
    for t in back["through"]:
        link = by_name[t["link"]]
        eta, source = t["efficiency"], link.get("efficiency_source")
        child = loadable[t["driven"]]
        row["through_links"].append({
            "link": t["link"], "driven": t["driven"], "ratio": _r(link["ratio"], 6),
            "efficiency": eta, "efficiency_source": source or "not stated: taken as 1",
            "driven_load": _r(t["driven_load"], 6), "driven_unit": child["unit"],
            "load": _r(t["load"], 6)})
        eta_words = (f"efficiency {eta:g} [{source}]" if eta is not None
                     else "no efficiency stated, taken as 1")
        words += (f"; of which {t['load']:+.4f} {unit} is {t['driven']}'s "
                  f"{t['driven_load']:+.4f} {child['unit']} through link {t['link']!r} "
                  f"(ratio {link['ratio']:g}, {eta_words})")
        if link.get("efficiency_unused"):
            words += f"; {link['efficiency_unused']}"
    reached = back["downstream"]
    for k in links:                      # every link on the way down, not only the first
        if k["driver"] not in reached | {row["joint"]} or k["driven"] not in reached:
            continue
        if abs(through[k["driven"]]["load"]) < 1e-12:
            continue                     # nothing comes back through it
        if k["efficiency"] is None:
            unstated.append(k["name"])
        elif str(k.get("efficiency_source", "")).lower().startswith("guess"):
            guessed.append(f"the efficiency of link {k['name']}")
    for child in sorted(reached):
        unknown += [n for n in loadable[child]["unknown"] if n not in unknown]
        guessed += [n for n in loadable[child]["guessed"] if n not in guessed]
    if unstated:
        row["efficiency_not_stated"] = sorted(set(unstated))
        words += (f". No efficiency stated for link {', '.join(sorted(set(unstated)))}: "
                  f"taken as 1 (lossless), so driving the load asks more than this")
    bound = transmission.opposed(back)
    if bound is not None:
        row["opposed_load_abs"] = _r(bound, 6)
        words += (f". Terms of opposite sign cancel in this figure; if the lossy "
                  f"transmission does not back-drive, this joint may hold up to "
                  f"{bound:.4f} {unit}")
    if back["notes"]:
        row["link_notes"] = back["notes"]
        words += ". " + ". ".join(back["notes"])
    return words


# ── sweeps and reach ────────────────────────────────────────────────────────

#: The longest a sweep may run before it returns what it has. Seconds.
SWEEP_SECONDS = 30.0
#: Most poses one call may ASK for (every step of every joint counts).
MAX_POSES = 200
#: The farthest any point of a moving body may move between two samples, mm,
#: unless the caller says otherwise. The steps are made fine enough for it:
#: a step tied to the range (24 steps of 30 deg) is exactly one tooth pitch of
#: a 12-tooth pinion, and saw a jammed gear train as free (exp5, 2026-11-28).
TRAVEL_MM = 1.0
#: Most steps the travel bound may make one sequence take. Past it the
#: answer says how far a surface moves between samples instead.
MAX_GRID_STEPS = 1500
#: How finely the onset of a collision is bisected: degrees or millimetres.
ONSET_TOL = 0.05
#: A shared volume under this is a touch, not a collision. mm3.
HIT_MM3 = 1e-3
#: Most collisions bisected for their onset in one sweep (each costs ~10 poses).
MAX_ONSETS = 5


def _unit(record):
    return "mm" if record["motion"] == "slider" else "deg"


def _sequences(scene, joints, at, steps, mode):
    """The sweeps to run: [{names, ends {name: (from, to)}, base, n}]."""
    movable = ("revolute", "slider", "cylindrical")
    if joints in (None, []):
        joints = [j["name"] for j in scene.meta["joints"]
                  if j["motion"] in movable and not j.get("is_suppressed")
                  and j.get("min") is not None and j.get("max") is not None]
        if not joints:
            raise ValueError(
                "no joint here has both limits, so there is no stated range "
                "to sweep. Name the joints with `from` and `to`, or bound "
                "them with `joint_limit`")
    if not isinstance(joints, list):
        raise ValueError("`joints` is a list: names, or {joint, from, to}")
    ends = {}
    trains = _train_of(scene)
    seen_trains = {}
    scene.same_train = []
    for entry in joints:
        if isinstance(entry, str):
            entry = {"joint": entry}
        if (isinstance(entry, dict) and "from" not in entry and "to" not in entry
                and entry.get("joint") in trains):
            # Driving one joint of a linked train turns the others: naming
            # them all swept the same train again from each end, past its
            # neighbours' limits (an exp6 gearbox widened its limits three
            # times before it found this).
            train = trains[entry["joint"]]
            if train in seen_trains and mode == "each":
                scene.same_train.append([entry["joint"], seen_trains[train]])
                continue
            seen_trains.setdefault(train, entry["joint"])
        _only(entry, ("joint", "from", "to"), "a `joints` entry")
        name = entry.get("joint")
        record = scene.joints.get(name)
        if record is None:
            raise ValueError(f"no joint named {name!r}. The joints are "
                             f"{sorted(scene.joints) or 'none yet'}")
        if record["motion"] not in movable:
            raise ValueError(f"{name!r} is a {record['motion']} joint: it has "
                             f"no value to sweep")
        if name in ends:
            raise ValueError(f"joint {name!r} is listed twice")
        low = entry.get("from", record.get("min"))
        high = entry.get("to", record.get("max"))
        if low is None or high is None:
            raise ValueError(
                f"joint {name!r} has no limit to sweep to: give `from` and "
                f"`to` ({_unit(record)}), or bound it with `joint_limit`")
        low = structural.number(low, f"{name}.from")
        high = structural.number(high, f"{name}.to")
        if entry.get("from") is None and entry.get("to") is None:
            low, high = _within_train(scene, name, low, high)
        if low == high:
            raise ValueError(f"joint {name!r} is swept from {low:g} to itself")
        ends[name] = (low, high)
    base = scene._values(at)
    steps = int(structural.number(steps, "steps", positive=True))
    if mode not in ("each", "together"):
        raise ValueError("`mode` is each (one joint at a time) or together "
                         "(all in lockstep)")
    if mode == "together" and len(ends) > 1:
        groups = [list(ends)]
    else:
        groups = [[n] for n in ends]
    poses = len(groups) * (steps + 1)
    if poses > MAX_POSES:
        raise ValueError(
            f"{poses} poses is more than the {MAX_POSES} one call may test "
            f"({len(groups)} sweep(s) x {steps + 1}). Use fewer steps")
    return [{"names": g, "ends": {n: ends[n] for n in g}, "base": base,
             "n": steps} for g in groups]


def _values_at(seq, s):
    out = dict(seq["base"])
    for name, (low, high) in seq["ends"].items():
        out[name] = low + (high - low) * s
    return out


def _members(scene):
    """{part label (or a loose body's name): [its bodies]}."""
    out = {}
    for obj in scene.bodies:
        out.setdefault(scene.part[obj.Label] or obj.Label, []).append(obj.Label)
    return out


def _ignored(ignore, members):
    if ignore in (None, []):
        return {}, []
    if not isinstance(ignore, list):
        raise ValueError("`ignore` is a list of [part, part, reason]")
    out, echoed = {}, []
    for entry in ignore:
        if (not isinstance(entry, (list, tuple)) or len(entry) != 3
                or not all(isinstance(x, str) for x in entry)):
            raise ValueError("every `ignore` entry is [part, part, reason]")
        a, b, why = entry[0], entry[1], " ".join(entry[2].split())
        for name in (a, b):
            if name not in members:
                raise ValueError(f"`ignore` names {name!r}, which is not a "
                                 f"part. The parts are {sorted(members)}")
        if len(why) < 8:
            raise ValueError(f"ignoring {a!r} and {b!r} needs a reason, in a "
                             f"sentence (a shaft in its bearing)")
        out[frozenset((a, b))] = why
        echoed.append({"a": a, "b": b, "why": why})
    return out, echoed


class _Boxes(dict):
    """Each body's box at one pose, read once (`Shape.BoundBox` on a placed
    gear is a quarter of a millisecond, and a body is in many pairs)."""

    def __init__(self, shapes):
        super().__init__()
        self.shapes = shapes

    def __missing__(self, name):
        box = self[name] = self.shapes[name].BoundBox
        return box


#: How far beyond `min_gap_mm` a pair must be shown apart by its meshes for
#: its exact distance to be left unmeasured (`contact.clear_of`). The exact
#: gap is only ever needed below `min_gap_mm`.
GAP_EPS_MM = 1e-3
#: The bound is tried only for a pair whose faces multiply to at least this:
#: the exact distance between two plain blocks is a few milliseconds, between
#: a gear and anything near it a second or more.
GAP_BOUND_FACES = 2000


def _pair_state(shapes, bodies_a, bodies_b, want_gap, slack, meshes=None,
                memory=None, boxes=None):
    """(overlap mm3, gap mm or None) between two parts' bodies. The gap is
    only measured when asked, and is 0 when they overlap. With *meshes*
    (`contact.Meshes`) a pair whose surfaces do not cross is read as sharing
    nothing without the boolean (`contact.apart`). *memory*, a set the
    caller keeps across neighbouring poses of one sweep, holds the body
    pairs found apart at the last pose (`contact.apart`'s `was_apart`).
    *boxes* (`_Boxes`) keeps each body's box for the pose.

    With a gap asked (*slack* is then `min_gap_mm`), a pair of bodies whose
    meshes show them farther apart than *slack* (and neither inside the
    other) shares nothing and is given a gap of `slack + GAP_EPS_MM`, a LOWER
    BOUND: the exact distance (a second or more between two gears) is
    measured only for a pair that may be closer, which is the only case a
    sweep reports or compares (`_is_hit`)."""
    if boxes is None:
        boxes = _Boxes(shapes)
    overlap, gap = 0.0, None
    for x in bodies_a:
        for y in bodies_b:
            if not measure._boxes_meet(boxes[x], boxes[y], slack):
                if memory is not None:
                    memory.add((x, y))
                continue
            if meshes is not None and not want_gap:
                # The whole answer is kept (the pre-filter's too), so the same
                # sweep run again is lookups (`contact.cached`).
                volume = contact.cached(
                    "volume", x, shapes[x], y, shapes[y], meshes,
                    lambda: _swept_volume(shapes, x, y, meshes, memory))
                if memory is not None:
                    # A pair sharing no volume is not one inside the other,
                    # which is all `was_apart` needs for the next pose.
                    (memory.add if volume <= 1e-9 else memory.discard)((x, y))
            elif meshes is not None:
                need = slack + GAP_EPS_MM
                many = (meshes.faces(x, shapes[x]) * meshes.faces(y, shapes[y])
                        >= GAP_BOUND_FACES)
                if many and contact.clear_of(shapes[x], meshes.of(x, shapes[x]),
                                             shapes[y], meshes.of(y, shapes[y]), need):
                    gap = need if gap is None else min(gap, need)
                    continue
                volume = contact.cached(
                    "volume", x, shapes[x], y, shapes[y], meshes,
                    lambda: measure._shared_volume(shapes[x], shapes[y])[1])
            else:
                _, volume = measure._shared_volume(shapes[x], shapes[y])
            overlap += volume
            if want_gap and volume <= measure.OVERLAP_MM3:
                d = shapes[x].distToShape(shapes[y])[0]
                gap = d if gap is None else min(gap, d)
    if want_gap and overlap > measure.OVERLAP_MM3:
        gap = 0.0
    return overlap, (gap if gap is not None else (math.inf if want_gap else None))


def _is_hit(state, base, thr, min_gap):
    overlap, gap = state
    if overlap > base[0] + thr:
        return "overlap"
    if min_gap is not None and gap is not None and gap < min_gap \
            and gap < base[1] - 1e-6:
        return "gap"
    return None


def _reach_points(cache, shape):
    """The surface points of *shape* where it now is: tessellated once (at
    `DEFLECTION_MM`) and moved by its placement after, as `contact.Meshes`
    moves a mesh."""
    if "points" not in cache:
        vertices = shape.tessellate(DEFLECTION_MM)[0]
        inverse = shape.Placement.inverse()
        cache["points"] = [inverse.multVec(v) for v in vertices]
        if len(cache["points"]) > 4:
            # only the hull's vertices can be farthest from a point
            cache["points"] = _hull_points(cache["points"])
    place = shape.Placement
    return [(q.x, q.y, q.z) for q in (place.multVec(v) for v in cache["points"])]


def _hull_points(points):
    """The points of *points* that lie on their convex hull (the farthest
    point from any origin, and every extreme of the box, is among them)."""
    try:
        from scipy.spatial import ConvexHull      # in FreeCAD's bundle
        import numpy as np
        arr = np.array([(p.x, p.y, p.z) for p in points])
        return [points[i] for i in sorted(set(ConvexHull(arr).vertices))]
    except Exception:
        return points


def _swept_volume(shapes, x, y, meshes, memory):
    """The shared volume of bodies *x* and *y* at this pose: none when the
    pre-filter shows them apart (`contact.apart`), else the boolean's."""
    was = (memory is not None and (x, y) in memory
           and x not in memory.thin and y not in memory.thin)
    if contact.apart(shapes[x], meshes.of(x, shapes[x]),
                     shapes[y], meshes.of(y, shapes[y]), was):
        return 0.0
    return measure._shared_volume(shapes[x], shapes[y])[1]


class _Memory(set):
    """The body pairs found apart at the last pose of a sweep, and the
    bodies too small for that to carry over: one no bigger than four times
    the travel between samples could pass wholly into another in one step."""

    def __init__(self, scene, travel):
        super().__init__()
        self.thin = set()
        for obj in scene.bodies:
            bb = obj.Shape.BoundBox
            if min(bb.XLength, bb.YLength, bb.ZLength) <= 4 * travel:
                self.thin.add(obj.Label)


def _part_corners(scene):
    """{part: the 8 corners of the box round its bodies, as filed}. A rigid
    motion moves no point of a body farther than it moves one of these
    corners (the distance moved is convex in the point, and the box holds
    the body), so they bound how far any surface moves."""
    boxes = {}
    for obj in scene.bodies:
        label = scene.part[obj.Label]
        if label is None:
            continue
        bb = obj.Shape.BoundBox
        lo, hi = boxes.get(label, ([math.inf] * 3, [-math.inf] * 3))
        for i, (a, b) in enumerate(((bb.XMin, bb.XMax), (bb.YMin, bb.YMax),
                                    (bb.ZMin, bb.ZMax))):
            lo[i], hi[i] = min(lo[i], a), max(hi[i], b)
        boxes[label] = (lo, hi)
    return {label: [App.Vector(x, y, z) for x in (lo[0], hi[0])
                    for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
            for label, (lo, hi) in boxes.items()}


def _travel(poses, corners):
    """The farthest any corner (so any surface point) moves between two
    neighbouring poses, mm."""
    worst = 0.0
    for p, q in zip(poses, poses[1:]):
        for label, pts in corners.items():
            mp = p.motions[label].multiply(p.bases[label])
            mq = q.motions[label].multiply(q.bases[label])
            for c in pts:
                worst = max(worst, (mq.multVec(c) - mp.multVec(c)).Length)
    return worst


def _grid(scene, seq, travel, corners):
    """The poses of *seq*: at least its requested steps, and enough that no
    surface moves more than *travel* mm between two of them, up to
    `MAX_GRID_STEPS`. Sets `seq["n"]` and `seq["travel_mm"]`."""
    n = seq["n"]
    poses = [scene.at(_values_at(seq, k / n)) for k in range(n + 1)]
    moved = _travel(poses, corners)
    for _ in range(4):
        if moved <= travel * (1 + 1e-9) or n >= MAX_GRID_STEPS:
            break
        n = min(MAX_GRID_STEPS, int(math.ceil(n * moved / travel * 1.02)))
        poses = [scene.at(_values_at(seq, k / n)) for k in range(n + 1)]
        moved = _travel(poses, corners)
    seq["n"], seq["travel_mm"] = n, moved
    return poses


def _one_turn(scene, seqs):
    """A revolute joint swept alone past a full turn repeats itself: cap it
    at one turn. Not when a link turns other joints with it (their period is
    longer). Returns what was capped, for the answer."""
    linked = {j for link in scene.meta.get("links", [])
              if not link.get("is_suppressed")
              for j in (link["joint_one"], link["joint_two"])}
    capped = []
    for seq in seqs:
        if any(scene.joints[n]["motion"] != "revolute" or n in linked
               for n in seq["names"]):
            continue
        for name, (low, high) in list(seq["ends"].items()):
            if abs(high - low) > 360.0:
                seq["ends"][name] = (low, low + math.copysign(360.0, high - low))
                capped.append(name)
    return capped


def _unlinked_hint(scene, found):
    """When two colliding parts each turn on a revolute joint of their own
    and no link ties those joints, they may be gears that mesh: turned one at
    a time, a meshed gear always hits its neighbour. Say so, once."""
    turns = {}
    for j in scene.meta["joints"]:
        if j["motion"] == "revolute" and not j.get("is_suppressed"):
            turns.setdefault(j["part_one"], j["name"])
    linked = {frozenset((k["joint_one"], k["joint_two"]))
              for k in scene.meta.get("links", []) if not k.get("is_suppressed")}
    for c in found:
        ja, jb = turns.get(c["a"]), turns.get(c["b"])
        if ja and jb and ja != jb and frozenset((ja, jb)) not in linked:
            return (f"{c['a']} and {c['b']} each turn on a joint of their own "
                    f"({ja}, {jb}) with no link between them: if they are gears "
                    f"that mesh, link the joints (`link(name, {ja!r}, {jb!r}, "
                    f"ratio)`, negative for an outside pair) so they turn "
                    f"together; turned alone, a meshed gear always hits its "
                    f"neighbour")
    return None


def _train_of(scene):
    """{joint: the frozenset of joints its links tie it to}, for linked
    joints only."""
    groups = {}
    for link in scene.meta.get("links", []):
        if link.get("is_suppressed"):
            continue
        a, b = link["joint_one"], link["joint_two"]
        merged = groups.get(a, {a}) | groups.get(b, {b})
        for n in merged:
            groups[n] = merged
    return {n: frozenset(g) for n, g in groups.items()}


def _within_train(scene, name, low, high):
    """*name*'s range from its own limits, cut to what keeps every joint its
    links drive inside THEIR limits (a 9:1 train swept over the output's
    limits asked the input for nine times its own). The cut is recorded on
    the scene for the answer."""
    m = scene.meta
    zero = assembly.linked_values({name: 0.0}, m)
    one = assembly.linked_values({name: 1.0}, m)
    lo, hi = low, high
    for j in scene.joints.values():
        other = j["name"]
        ratio = one[other] - zero[other]
        if other == name or abs(ratio) < 1e-12:
            continue
        a = j.get("min")
        b = j.get("max")
        cands = []
        if a is not None:
            cands.append((a - zero[other]) / ratio)
        if b is not None:
            cands.append((b - zero[other]) / ratio)
        if len(cands) == 2:
            lo, hi = max(lo, min(cands)), min(hi, max(cands))
        elif len(cands) == 1:
            if (ratio > 0) == (a is not None):
                lo = max(lo, cands[0])
            else:
                hi = min(hi, cands[0])
    if (lo, hi) != (low, high) and lo < hi:
        scene.cut_to_train = getattr(scene, "cut_to_train", [])
        scene.cut_to_train.append({"joint": name, "range": [_r(lo), _r(hi)],
                                   "limits": [_r(low), _r(high)]})
        return lo, hi
    return low, high


def _one_per_train(scene, joints):
    """With no joints named, one joint per set of linked joints: driving one
    turns the rest, so sweeping each of them sweeps the same train again."""
    if joints not in (None, []):
        return joints
    names = [j["name"] for j in scene.meta["joints"]
             if j["motion"] in ("revolute", "slider", "cylindrical")
             and not j.get("is_suppressed")
             and j.get("min") is not None and j.get("max") is not None]
    groups = {n: {n} for n in names}
    for link in scene.meta.get("links", []):
        a, b = link["joint_one"], link["joint_two"]
        if link.get("is_suppressed") or a not in groups or b not in groups:
            continue
        merged = groups[a] | groups[b]
        for n in merged:
            groups[n] = merged
    out, seen = [], set()
    for n in names:
        if n not in seen:
            out.append(n)
            seen |= groups[n]
    return out or None


@_refuse
def sweep(joints=None, steps=24, mode="each", at=None, ignore=None,
          max_overlap_mm3=HIT_MM3, min_gap_mm=None, reach=None,
          time_limit_s=SWEEP_SECONDS, collisions=True, travel_mm=TRAVEL_MM):
    """Drive joints through a range, step by step, and report the first
    collision (which parts, at what value, the overlap volume, and the onset
    bisected to 0.05) and, for a named body, how far it reaches.

    `joints`: names or {joint, from, to}; the default range is the joint's
    limits. `mode` each (one at a time, the others at `at`) or together
    (lockstep). A pair of parts that already overlaps at the start is
    reported as that, and only growth beyond it counts. `ignore`:
    [[part, part, reason]] for what is meant to touch. `min_gap_mm`: also
    count a closer approach than this. `reach`: {body, from_point}: the
    farthest distance of that body's surface from the point. With
    `collisions` false nothing is tested for collision (the reach alone: much
    quicker) and `ok` is null. `travel_mm`: the farthest any surface may
    move between two samples (the steps are made fine enough for it; the
    answer says what was reached)."""
    started = time.monotonic()
    kept_before = dict(contact.STATS)
    travel = structural.number(travel_mm, "travel_mm", positive=True)
    limit = min(structural.number(time_limit_s, "time_limit_s", positive=True), 60.0)
    thr = structural.number(max_overlap_mm3, "max_overlap_mm3", nonneg=True)
    min_gap = (structural.number(min_gap_mm, "min_gap_mm", positive=True)
               if min_gap_mm is not None else None)
    scene = Scene()
    if not scene.meta["joints"]:
        raise KernelError("there are no joints to sweep: add them with `joint`")
    seqs = _sequences(scene, _one_per_train(scene, joints), at, steps, mode)
    capped = _one_turn(scene, seqs)
    corners = _part_corners(scene)
    meshes = contact.Meshes()
    members = _members(scene)
    skip, echoed = _ignored(ignore, members)
    reach_spec = None
    if reach is not None:
        _only(reach, ("body", "from_point"), "`reach`")
        if reach.get("body") not in {o.Label for o in scene.bodies}:
            raise ValueError(f"`reach` needs `body`, one of "
                             f"{sorted(o.Label for o in scene.bodies)}")
        origin = (structural.point(reach["from_point"], "reach.from_point")
                  if reach.get("from_point") is not None else
                  tuple(scene.joints[seqs[0]["names"][0]]["origin"]))
        reach_spec = (reach["body"], origin)
        reach_cache = {}
        reach_best = {"max": -1.0}
        reach_lo, reach_hi = [math.inf] * 3, [-math.inf] * 3
    pairs_all = [(a, b) for i, a in enumerate(sorted(members))
                 for b in sorted(members)[i + 1:]]
    out_seqs, preexisting, errors = [], [], []
    complete, poses_tested, pairs_seen = True, 0, set()
    for seq in seqs:
        poses = _grid(scene, seq, travel, corners)
        n = seq["n"]
        first = poses[0]
        moving = {label for label in first.motions
                  if any(not pz.motions[label].isSame(first.motions[label], 1e-9)
                         for pz in poses[1:])}
        pairs = [(a, b) for a, b in pairs_all
                 if collisions and (a in moving or b in moving)
                 and frozenset((a, b)) not in skip]
        base, hits = {}, {}
        memory = _Memory(scene, max(travel, seq["travel_mm"]))
        seq_complete = True
        slack = min_gap or 0.0
        for k, pz in enumerate(poses):
            if time.monotonic() - started > limit:
                seq_complete = False
                break
            shapes = pz.shapes()
            boxes = _Boxes(shapes)
            poses_tested += 1
            if reach_spec:
                body, origin = reach_spec
                for x, y, z in _reach_points(reach_cache, shapes[body]):
                    d = math.dist((x, y, z), origin)
                    if d > reach_best["max"]:
                        reach_best = {"max": d, "point": (x, y, z),
                                      "pose": dict(pz.wanted)}
                    for i, c in enumerate((x, y, z)):
                        reach_lo[i], reach_hi[i] = (min(reach_lo[i], c),
                                                    max(reach_hi[i], c))
            for pair in pairs:
                if pair in hits and k > 0:
                    continue
                try:
                    state = _pair_state(shapes, members[pair[0]], members[pair[1]],
                                        min_gap is not None, slack, meshes, memory,
                                        boxes)
                except KernelError as exc:
                    errors.append(str(exc))
                    continue
                pairs_seen.add(pair)
                if k == 0:
                    base[pair] = state
                    already = any({p["a"], p["b"]} == set(pair) for p in preexisting)
                    if state[0] > thr and not already:   # once, though each sequence sees it
                        preexisting.append({
                            "a": pair[0], "b": pair[1],
                            "overlap_mm3": _r(state[0], 3),
                            "pose": {j: _r(v) for j, v in pz.wanted.items()},
                            "note": "already overlapping before the sweep"})
                    continue
                kind = _is_hit(state, base.get(pair, (0.0, math.inf)), thr, min_gap)
                if kind and pair not in hits:
                    hits[pair] = (k, state, kind)
        found = []
        for rank, (pair, (k, state, kind)) in enumerate(
                sorted(hits.items(), key=lambda kv: kv[1][0])):
            lo, hi = (k - 1) / n, k / n
            if rank < MAX_ONSETS and kind == "overlap":
                span = max(abs(h - l_) for l_, h in seq["ends"].values())
                for _ in range(24):
                    if (hi - lo) * span <= ONSET_TOL:
                        break
                    mid = (lo + hi) / 2
                    sh = scene.at(_values_at(seq, mid)).shapes()
                    try:
                        st = _pair_state(sh, members[pair[0]], members[pair[1]],
                                         min_gap is not None, slack, meshes)
                    except KernelError:
                        break
                    if _is_hit(st, base[pair], thr, min_gap) == "overlap":
                        hi = mid
                    else:
                        lo = mid
            at_hit = _values_at(seq, k / n)
            row = {"a": pair[0], "b": pair[1], "kind": kind,
                   "step": k, "overlap_mm3": _r(state[0], 3),
                   "pose": {j: _r(v) for j, v in at_hit.items()},
                   "last_clear_pose": {j: _r(v) for j, v in
                                       _values_at(seq, (k - 1) / n).items()}}
            if kind == "gap":
                row["gap_mm"] = _r(state[1], 3)
            if kind == "overlap":
                row["onset"] = {j: _r(v, 3) for j, v in
                                _values_at(seq, hi).items() if j in seq["ends"]}
            found.append(row)
        steps_of = {j: _r((h - l_) / n, 4) for j, (l_, h) in seq["ends"].items()}
        out_seqs.append({
            "joints": seq["names"],
            "range": {j: [_r(l_), _r(h)] for j, (l_, h) in seq["ends"].items()},
            "step": steps_of, "poses": n + 1, "complete": seq_complete,
            "travel_mm": _r(seq["travel_mm"], 3),
            "moving_parts": sorted(moving), "collisions": found})
        complete = complete and seq_complete
    collisions_found = [(c, s_) for s_ in out_seqs for c in s_["collisions"]]
    # Cut short with nothing found is `None`: neither clear nor a collision.
    ok = (False if collisions_found else
          (True if complete and not errors and collisions else None))
    out = {"ok": ok, "complete": complete and not errors,
           "sequences": out_seqs, "preexisting": preexisting,
           "ignored": echoed, "poses_tested": poses_tested,
           "one_turn": capped,
           "same_train": getattr(scene, "same_train", []),
           "cut_to_train": getattr(scene, "cut_to_train", []),
           "pairs_tested": len(pairs_seen), "errors": sorted(set(errors))[:3],
           "assumptions": [
               "poses are computed from the joint records, in steps; no "
               "surface moves more than `travel_mm` between two samples (each "
               "sequence lists what it reached), so a part thinner than that "
               "can pass through another between two steps and be missed",
               contact.NOTE,
               "a collision is a shared volume above "
               f"{thr:g} mm3 BEYOND what the pair shared at the start of that "
               "sweep",
               "parts are tested against parts; the bodies of one part move "
               "together and are never tested against each other",
               "positions only: no speed, acceleration, cables or tolerances"
               + (f"; a gap under {min_gap:g} mm counts if it is closer than "
                  f"at the start" if min_gap else "")]}
    if reach_spec:
        d = reach_best["max"]
        out["reach"] = {
            "body": reach_spec[0], "from_mm": _pt(reach_spec[1]),
            "max_mm": _r(d, 3) if d >= 0 else None,
            "point_mm": _pt(reach_best["point"]) if d >= 0 else None,
            "pose": {j: _r(v) for j, v in reach_best.get("pose", {}).items()},
            "box_mm": {"min": _pt(reach_lo), "max": _pt(reach_hi)},
            "note": f"the body's surface points (tessellated to "
                    f"{DEFLECTION_MM:g} mm) all lie on it, so this reads "
                    f"short by at most {DEFLECTION_MM:g} mm, never long"}
    lines = []
    if collisions_found:
        (c, s_) = min(collisions_found, key=lambda cs: (cs[0]["step"]))
        where = ", ".join(f"{j} = {v:g}" for j, v in c.get("onset", c["pose"]).items()
                          if j in s_["joints"])
        lines.append(
            f"COLLISION: {c['a']} meets {c['b']} "
            + (f"from about {where}" if c["kind"] == "overlap" else
               f"within {min_gap:g} mm (gap {c.get('gap_mm', 0):g} mm) at {where}")
            + f"; {c['overlap_mm3']:g} mm3 shared at the first step that hit "
            f"({', '.join(f'{j} = {v:g}' for j, v in c['pose'].items() if j in s_['joints'])})."
            + (f" {len(collisions_found) - 1} more pair(s) collide."
               if len(collisions_found) > 1 else ""))
        hint = _unlinked_hint(scene, [c for c, _ in collisions_found])
        if hint:
            lines.append(hint)
            out["unlinked"] = hint
    elif not collisions:
        lines.append("collisions were not tested (reach only)")
    else:
        steps_txt = "; ".join(f"{', '.join(s_['joints'])} step "
                              f"{', '.join(f'{v:g}' for v in s_['step'].values())}"
                              f", surfaces at most {s_['travel_mm']:g} mm apart"
                              for s_ in out_seqs)
        lines.append(f"no collision over {poses_tested} poses ({steps_txt}), "
                     f"{len(pairs_seen)} part pair(s) tested"
                     + ("" if complete else " in the poses reached"))
    loose = [s_ for s_ in out_seqs if s_["travel_mm"] > travel * (1 + 1e-6)]
    if loose:
        lines.append("COARSE: " + "; ".join(
            f"{', '.join(s_['joints'])} needed more than {MAX_GRID_STEPS} steps "
            f"to keep surfaces within {travel:g} mm, so they move up to "
            f"{s_['travel_mm']:g} mm between samples" for s_ in loose))
    if getattr(scene, "same_train", []):
        lines.append("swept once per linked train: " + "; ".join(
            f"{a} turns with {b}" for a, b in scene.same_train))
    for cut in getattr(scene, "cut_to_train", []):
        lines.append(f"{cut['joint']} swept {cut['range'][0]:g} to {cut['range'][1]:g}, "
                     f"not its limits {cut['limits'][0]:g} to {cut['limits'][1]:g}: "
                     f"past that a joint its links drive leaves its own limits")
    if capped:
        lines.append(f"swept over one full turn only ({', '.join(capped)}): a "
                     f"revolute joint alone repeats itself after 360 deg")
    if not complete:
        lines.append("CUT SHORT by the time limit: the rest of the range was "
                     "not tested, so this does not say the range is clear")
    if errors:
        lines.append(f"{len(set(errors))} pair(s) could not be intersected: "
                     f"{sorted(set(errors))[0]}")
    if preexisting:
        lines.append("already overlapping before the sweep: "
                     + ", ".join(f"{p['a']} and {p['b']} ({p['overlap_mm3']:g} mm3)"
                                 for p in preexisting))
    if reach_spec and out["reach"]["max_mm"] is not None:
        r = out["reach"]
        lines.append(f"reach: {r['body']} gets {r['max_mm']:.2f} mm from "
                     f"({r['from_mm'][0]:g}, {r['from_mm'][1]:g}, {r['from_mm'][2]:g})")
    out["summary"] = "\n".join(lines)
    out["kept"] = {"reused": contact.STATS["hits"] - kept_before["hits"],
                   "measured": contact.STATS["misses"] - kept_before["misses"]}
    return out


# ── beams and columns ───────────────────────────────────────────────────────
#
# Closed form, in `structural.py`. The kernel's part is to be the one door the
# agent asks and, for a section that is not a rectangle, circle or tube, to read
# it off the exact solid: the body is sliced across its length and the cut's
# area, centroid and second moments are summed over the triangles of the cut.

#: Chord deflection of the slice's triangles. Millimetres; a Ø20 circle then
#: has I within 0.1 % of pi d^4 / 64.
SECTION_DEFLECTION_MM = 0.002


def _slice_moments(shape, axis, at, load_axis):
    """Moments of the cut of *shape* across *axis* at *at* (mm). The plane's
    two coordinates are the other two axes in x, y, z order; the load acts
    along `load_axis`."""
    normal = [0.0, 0.0, 0.0]
    normal[axis] = 1.0
    wires = shape.slice(App.Vector(*normal), at)
    if not wires:
        raise ValueError(f"the body has no section at {'xyz'[axis]} = {at:g}")
    face = Part.makeFace(wires, "Part::FaceMakerBullseye")
    pts, tris = face.tessellate(SECTION_DEFLECTION_MM)
    plane = [i for i in range(3) if i != axis]
    uv = [(p[plane[0]], p[plane[1]]) for p in pts]
    triangles = [(uv[a], uv[b], uv[c]) for a, b, c in tris]
    m = structural.triangle_moments(triangles)
    ui = load_axis != plane[0]       # load along v (plane[1]) when True
    return m, uv, ui


def read_section(spec):
    """{measured: ...} for `structural.section_props`, from a body.

    `{body, axis, at, load_along}`: the member's length runs along `axis`
    (x, y or z); `at` is where to cut (default the middle of the body along it);
    the load acts along `load_along` (an in-plane axis; default z, or x when the
    member runs along z). Returns (the section spec, the body's extent along
    `axis`, notes).
    """
    _only(spec, ("body", "axis", "at", "load_along"), "`section`")
    name = spec.get("body")
    shape = model.shape_of(name)            # refuses an unknown body, listing them
    axis_name = str(spec.get("axis") or "").lower()
    if axis_name not in ("x", "y", "z"):
        raise ValueError("a section read from a body needs `axis` (x, y or z): "
                         "the direction the member's length runs")
    axis = "xyz".index(axis_name)
    load_name = str(spec.get("load_along") or ("x" if axis == 2 else "z")).lower()
    if load_name not in ("x", "y", "z") or load_name == axis_name:
        raise ValueError(f"`load_along` is an axis across the member, not "
                         f"{axis_name!r} or {load_name!r}")
    load_axis = "xyz".index(load_name)
    bb = model.bbox(shape)
    lo, hi = (bb.XMin, bb.YMin, bb.ZMin)[axis], (bb.XMax, bb.YMax, bb.ZMax)[axis]
    at = structural.number(spec["at"], "section.at") if spec.get("at") is not None \
        else (lo + hi) / 2.0
    if not lo < at < hi:
        raise ValueError(f"`at` {at:g} is outside the body along {axis_name} "
                         f"({lo:.2f} to {hi:.2f})")
    m, uv, load_is_v = _slice_moments(shape, axis, at, load_axis)
    i_load = m["iv"] if load_is_v else m["iu"]
    coords = [p[1] if load_is_v else p[0] for p in uv]
    centroid = m["cv"] if load_is_v else m["cu"]
    c = max(abs(x - centroid) for x in coords)
    i_min = structural.principal_min(m["iu"], m["iv"], m["puv"])
    depth = max(coords) - min(coords)
    notes = []
    if abs(m["puv"]) > 1e-3 * (m["iu"] * m["iv"]) ** 0.5:
        notes.append("the section is not symmetric about the load's plane "
                     "(its product of inertia is not zero): it would bend "
                     "sideways as well, which this formula does not model")
    areas = []
    for frac in (0.25, 0.75):
        try:
            areas.append(_slice_moments(shape, axis, lo + (hi - lo) * frac,
                                        load_axis)[0]["area"])
        except ValueError:
            areas.append(0.0)
    if any(abs(a - m["area"]) > 0.01 * m["area"] for a in areas):
        notes.append(f"the section VARIES along the body (area "
                     f"{areas[0]:.1f} at a quarter, {m['area']:.1f} here, "
                     f"{areas[1]:.1f} at three quarters mm2): the beam formulas "
                     f"assume one uniform section, so this uses the one at "
                     f"{axis_name} = {at:g}")
    text = (f"the section of {name} at {axis_name} = {at:g} mm (area "
            f"{m['area']:.1f} mm2, loaded along {load_name})")
    return ({"measured": {"area_mm2": m["area"], "i_mm4": i_load,
                          "i_min_mm4": i_min, "c_mm": c, "depth_mm": depth,
                          "text": text}}, hi - lo, notes)


def _section_and_length(section, length_mm):
    notes = []
    if isinstance(section, dict) and "body" in section:
        section, extent, notes = read_section(section)
        if length_mm is None:
            length_mm = extent
            notes.append(f"the length is the body's extent along the member, "
                         f"{extent:g} mm")
    if length_mm is None:
        raise ValueError("`length_mm` is needed (the span, or the column's "
                         "length), unless the section is read from a body")
    return section, length_mm, notes


def _density(material, density_g_cm3):
    if density_g_cm3 is not None:
        return density_g_cm3
    if material is None:
        return None
    from . import ops
    found = ops.material_of(material)
    if found is None:
        raise ValueError(f"no material matches {material!r}. Give "
                         f"`density_g_cm3` instead")
    return found[1]


@_refuse
def beam(case, section, E_gpa, source, length_mm=None, load_n=None,
         load_n_per_mm=None, yield_mpa=None, self_weight=False, material=None,
         density_g_cm3=None, print_frame=None, orientations=False, poisson=None,
         poisson_source=None, print_table=None):
    """Deflection and nominal bending stress of a uniform beam: Euler-
    Bernoulli, closed form. `case`: cantilever_tip, cantilever_udl,
    supported_center, supported_udl, fixed_center, fixed_udl. `section`:
    {rect: [b, h]}, {circle: d}, {tube: [D, d]} (mm), or {body, axis, at,
    load_along}: read from the body's exact solid. `E_gpa` and `yield_mpa`
    are the CALLER's, with a tagged `source`: no strength value is stored
    anywhere. `self_weight` adds the beam's own weight, with the density of a
    named `material` (the kernel's table) or `density_g_cm3`. `print_frame`: a printed
    member's layers (`layers.py`): the modulus along the member and which strength
    governs; `poisson` is needed only for a member at an angle to them."""
    asked = section
    section, length_mm, notes = _section_and_length(section, length_mm)

    def solve(e_gpa, e_text=None):
        return structural.beam(
            case, length_mm, section, e_gpa, source, load_n=load_n,
            load_n_per_mm=load_n_per_mm, yield_mpa=yield_mpa,
            self_weight=bool(self_weight),
            density_g_cm3=_density(material, density_g_cm3) if self_weight else None,
            e_text=e_text)

    def judge(answer, build, frame):
        return layers.beam_layers(answer, build, frame, section, case)
    out = _with_layers(solve, judge, asked, E_gpa, source, yield_mpa, print_frame, orientations,
                       poisson, poisson_source, print_table)
    if out.get("measured") is False:
        return out
    out["warnings"] += [n for n in notes if "VARIES" in n or "symmetric" in n]
    out["assumptions"] += [n for n in notes if n not in out["warnings"]]
    if notes:
        out["summary"] += "".join(" " + n[0].upper() + n[1:] + "." for n in notes
                                  if n in out["warnings"])
    return out


@_refuse
def buckle(section, E_gpa, source, length_mm=None, end="pinned", k=None,
           yield_mpa=None, load_n=None, print_frame=None, orientations=False, poisson=None,
           poisson_source=None, print_table=None):
    """Euler's critical load of a slender column and the slenderness limit
    below which it does not hold. `end`: pinned, fixed_free, fixed_pinned,
    fixed_fixed (or `k`, the effective-length factor). `section` as for
    `beam`; a section read from a body uses its WEAKER principal axis. `print_frame`,
    `orientations` and `poisson` as for `beam`: the modulus along the column."""
    asked = section
    section, length_mm, notes = _section_and_length(section, length_mm)

    def solve(e_gpa, e_text=None):
        return structural.buckle(length_mm, section, e_gpa, source, end=end, k=k,
                                 yield_mpa=yield_mpa, load_n=load_n, e_text=e_text)
    out = _with_layers(solve, layers.column_layers, asked, E_gpa, source, yield_mpa, print_frame,
                       orientations, poisson, poisson_source, print_table)
    if out.get("measured") is False:
        return out
    out["assumptions"] += notes
    return out


def _with_layers(solve, judge, section, E_gpa, source, yield_mpa, print_frame, orientations,
                 poisson, poisson_source, print_table):
    """A closed-form answer, with a printed member's layers when `print_frame` is given."""
    from . import layer_checks
    from .stress_inputs import NotMeasured, stated
    body = section.get("body") if isinstance(section, dict) else None
    if print_frame is None:
        out = solve(E_gpa)
        if orientations:
            out["warnings"] = out.get("warnings", [])
            layer_checks.no_frame(out)
        if body is not None:
            layer_checks.not_modelled(out, model.get_body(body), None, print_table)
        return out
    try:
        frame, axes, body = layer_checks.closed_frame(print_frame, print_table, section, E_gpa,
                                                      poisson, poisson_source, source)

        def layered(turned):
            e, angle, _ = layers.modulus_along(turned, axes[0])
            return solve(e, f"{e:.4g} GPa along the member, {angle:.3g} deg from the build "
                            f"direction")
        out = layered(frame)
        yld = None if yield_mpa is None else stated(yield_mpa, source, "yield_mpa", "MPa")
        frame["yield"] = yld
        layer_checks.closed_form(out, frame, axes, body, yld, layered, judge, orientations)
        return out
    except NotMeasured as exc:
        why = exc.args[0]
        return {"measured": False, "status": "NOT MEASURED",
                "reasons": why if isinstance(why, list) else [why],
                "summary": "NOT MEASURED: " + ("; ".join(why) if isinstance(why, list) else why)}


def _screw(name):
    """A library screw read off its solid: {name, body, d_mm, position, axis,
    head} or a sentence why it cannot be. The thread diameter is the shank's,
    which the solid was built from the entry's own number; nothing else about
    the thread is read, the entry holds no stress area or strength."""
    from . import integrate
    obj = model.get_body(name)
    record = model.stamp_of(obj, "library") or {}
    if record.get("category") != "fastener":
        return None, (f"{name} is not a library fastener, so its size and axis are not read: "
                      f"give `positions`, `axis` and `d_mm`")
    faces = integrate._cylinder_faces(model.shape_of(obj))
    shafts = [f for f in faces if f["kind"] == "shaft"]
    if not shafts or len(shafts) != len(faces):
        return None, (f"{name} ({record.get('id')}) is not read as a screw (a shank and a "
                      f"head, no bore)")
    thin = min(f["radius"] for f in shafts)
    wide = max(f["radius"] for f in shafts)
    shank = next(f for f in shafts if f["radius"] == thin)
    axis = shank["axis"]

    def ends(radius):
        out = []
        for f in shafts:
            if abs(f["radius"] - radius) < 1e-6:
                base = (f["centre"] - shank["centre"]).dot(axis)
                sign = 1.0 if f["axis"].dot(axis) > 0 else -1.0
                out += [base + sign * f["lo"], base + sign * f["hi"]]
        return min(out), max(out)

    low, high = ends(thin)
    toward, along = None, (low + high) / 2.0
    if wide - thin > 1e-6:
        head = sum(ends(wide)) / 2.0
        toward = 1.0 if head > along else -1.0
        along = high if toward > 0 else low
    point = shank["centre"] + axis * along
    return {"name": name, "body": name, "d_mm": round(2 * thin, 6),
            "position": _tuple(point), "axis": _tuple(axis),
            "head": None if toward is None else _tuple(axis * toward),
            "part": record.get("id")}, None


def _clamped_plastics(clamped, screws):
    """(body, material) of each clamped body whose stated material is a plastic:
    the bodies named, else the non-fastener bodies the named screws touch."""
    if clamped is not None:
        if not isinstance(clamped, list):
            raise ValueError("`clamped` is a list of body names")
        objs = [model.get_body(n) for n in clamped]
    else:
        shapes = [model.shape_of(model.get_body(s["name"])) for s in screws]
        objs = [o for o in model.bodies()
                if shapes and (model.stamp_of(o, "library") or {}).get("category") != "fastener"
                and any(model.shape_of(o).distToShape(x)[0] < 0.5 for x in shapes)]
    out = []
    for o in objs:
        record = model.stamp_of(o, "material") or {}
        key = record.get("key")
        if key in _bolts.PLASTICS:
            out.append((o.Label, key))
    return out


@_refuse
def bolts(screws=None, positions=None, count=None, axis=None, interface_at=None, clamped=None,
          preload_n=None, preload_source=None, torque_nm=None, torque_source=None,
          nut_factor=None, nut_factor_source=None, d_mm=None, d_source=None, mu=None,
          mu_source=None, interfaces=1, force_n=None, force_source=None, at=None,
          moment_nmm=None, moment_source=None, stress_area_mm2=None, stress_area_source=None,
          proof_n=None, proof_mpa=None, proof_source=None, yield_mpa=None, yield_source=None,
          C=None, C_source=None, source=None):
    """Whether a bolted joint slips, separates or overloads its bolts, in closed
    form (`bolts.py`). The bolts are `screws` (library screw bodies, read off
    their solids), `positions` [[x, y, z]] or a `count`. Every number is the
    caller's with its source."""
    given = [n for n, v in (("screws", screws), ("positions", positions), ("count", count))
             if v is not None]
    if len(given) != 1:
        raise ValueError("give the bolts once: `screws` (body names), `positions` "
                         "([[x, y, z]]) or `count`")
    notes, found, missing = [], [], []
    if count is not None:
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 1000:
            raise ValueError("`count` is how many bolts: a whole number from 1")
        found = [{"name": f"bolt {i + 1}", "position": None} for i in range(count)]
    elif positions is not None:
        if not isinstance(positions, list) or not positions:
            raise ValueError("`positions` is a list of [x, y, z] in mm, one per bolt")
        for i, p in enumerate(positions):
            found.append({"name": f"bolt {i + 1}",
                          "position": structural.point(p, f"positions[{i}]")})
    else:
        if not isinstance(screws, list) or not screws \
                or not all(isinstance(s, str) for s in screws):
            raise ValueError("`screws` is a list of the screw bodies' names")
        if len(set(screws)) != len(screws):
            raise ValueError("`screws` names a body twice")
        for name in screws:
            record, why = _screw(name)
            if why:
                missing.append(why)
            else:
                found.append(record)
        if missing:
            return {"measured": False, "status": "NOT MEASURED", "reasons": missing, "ok": None,
                    "summary": "NOT MEASURED: " + "; ".join(missing),
                    "assumptions": list(_bolts.ASSUMPTIONS)}
        first = App.Vector(*found[0]["axis"])
        limit = math.cos(math.radians(_bolts.PARALLEL_DEG))
        if any(abs(App.Vector(*s["axis"]).dot(first)) < limit for s in found):
            why = "the screws' axes are not parallel: this model is of one flat joint"
            return {"measured": False, "status": "NOT MEASURED", "reasons": [why], "ok": None,
                    "summary": "NOT MEASURED: " + why, "assumptions": list(_bolts.ASSUMPTIONS)}
        notes.append("screws read from the design as built: " + ", ".join(
            f"{s['name']} ({s['part']}, d {s['d_mm']:g} mm)" for s in found))
        if axis is None:
            heads = [None if s["head"] is None else App.Vector(*s["head"]) for s in found]
            if all(h is not None and h.dot(heads[0]) > limit for h in heads):
                axis = list(found[0]["head"])
                notes.append(
                    f"the loaded part is taken to be the one under the screw heads, so the "
                    f"joint opens along ({', '.join(f'{v:.3g}' for v in axis)}); give `axis` "
                    f"if it is the other one")
            else:
                notes.append("the screws' heads do not all point one way, so `axis` is needed")
    plastics = _clamped_plastics(clamped, found if screws is not None else [])
    return _bolts.analyse(
        found, axis=axis, interface_at=interface_at, preload_n=preload_n,
        preload_source=preload_source, torque_nm=torque_nm, torque_source=torque_source,
        nut_factor=nut_factor, nut_factor_source=nut_factor_source, d_mm=d_mm,
        d_source=d_source, mu=mu, mu_source=mu_source, interfaces=interfaces, force_n=force_n,
        force_source=force_source, at=at, moment_nmm=moment_nmm, moment_source=moment_source,
        stress_area_mm2=stress_area_mm2, stress_area_source=stress_area_source,
        proof_n=proof_n, proof_mpa=proof_mpa, proof_source=proof_source, yield_mpa=yield_mpa,
        yield_source=yield_source, C=C, C_source=C_source, source=source,
        counted=count is not None, plastics=plastics, notes=notes)


def held(pose=None, move_mm=1.5, bonded=None, snap=None, time_limit_s=None):
    """Which bodies can slide out of their part, which joints can slide
    apart, and whether it can be taken apart (`held.py`, which reads this
    module's Scene)."""
    from . import held as _held
    return _held.held(pose=pose, move_mm=move_mm, bonded=bonded, snap=snap,
                      time_limit_s=time_limit_s)


def stress(body, fixed, loads=None, gravity=False, E_gpa=None, E_source=None, poisson=None,
           poisson_source=None, yield_mpa=None, yield_source=None, source=None,
           density_g_cm3=None, density_source=None, mesh_mm=None, converge=False,
           away_mm=None, probes=None, time_limit_s=45.0, bodies=None, supports=None,
           print_frame=None, materials=None, infill=None, thermal=None, pose=None, joints=None,
           contact=None, orientations=False, print_table=None):
    """A linear-static finite-element analysis (`stress.py`, GENERATIVE.md section 5):
    `gmsh` and `ccx` as separate programs on a copy of the solid. `fixed`: face
    selectors held in all three translations; `supports`: [{faces, directions}] held in
    those directions only; `loads`: [{faces, force_n: [fx, fy, fz]} (the total, spread
    over the faces) or {faces, pressure_mpa} (positive pushes in)], and/or `gravity`.
    `bodies`: other bodies BONDED to `body` where they touch (a selector names its body
    as `Name:faces(...)`), `materials` {body: {E_gpa, E_source, poisson, ...}} for one
    that differs. `print_frame`: a printed body's layers (`up`, the way they stack, else
    the project's `[print]` table's, else +Z; modulus across them and the interlayer
    strength, each sourced); `orientations`: the same solve with each axis up. *print_table*
    is that table, handed over by the harness. `infill`: a printed body's
    walls solid and its core a fraction of the material (`infill.py`). `thermal`: the
    `thermal` query's own arguments with `expansion_per_k` and `reference_c`, whose
    temperatures then load the solid. `pose` {joint: deg or mm}: the bodies where that
    pose has them, on copies; `joints` {name: "free" | "held" | "welded" | {...}}: a joint
    between them as what it is instead of a weld (`fem_pose.py`). `contact` [{between: [faces
    of one body, faces of another], friction, gap_mm | interference_mm}]: they press on each
    other and may part or slide (`stress_contact.py`). `E_gpa`, `poisson`,
    `yield_mpa` each with its source (`E_source`, ...; or one `source` for all; none or
    `guess` is the caller's own estimate, used and listed): none is looked up. A point
    load, a missing number, a solver that is not here or that fails are answered NOT
    MEASURED with the reason, never refused."""
    from . import stress as _stress
    return _stress.stress(
        body, fixed, loads=loads, gravity=gravity, E_gpa=E_gpa, E_source=E_source,
        poisson=poisson, poisson_source=poisson_source, yield_mpa=yield_mpa,
        yield_source=yield_source, source=source, density_g_cm3=density_g_cm3,
        density_source=density_source, mesh_mm=mesh_mm, converge=converge, away_mm=away_mm,
        probes=probes, time_limit_s=time_limit_s, bodies=bodies, supports=supports,
        print_frame=print_frame, materials=materials, infill=infill, thermal=thermal,
        pose=pose, joints=joints, contact=contact, orientations=orientations,
        print_table=print_table)


def joint_records():
    """Every joint as it is stored, with its axis, origin and limits (the
    state carries neither), and the motion links: what a pose is stated in."""
    meta = model.meta()
    joints = []
    for j in meta["joints"]:
        record = {"name": j.get("name"), "motion": j.get("motion"),
                  "moving": j.get("part_one"), "fixed": j.get("part_two"),
                  "axis": j.get("axis"),
                  "origin_mm": [_r(v) for v in j.get("origin") or []],
                  "min": j.get("min"), "max": j.get("max"),
                  "suppressed": bool(j.get("is_suppressed"))}
        if j.get("mount"):
            record["mount"] = {"body": j.get("body"), "by": list(j.get("by") or [])}
        joints.append(record)
    links = []
    for k in meta["links"]:
        if k.get("is_suppressed"):
            continue
        ratio = (float(k["value_two"]) / float(k["value_one"])
                 * (-1.0 if k.get("is_reversed") else 1.0))
        links.append({"name": k.get("name"), "joint_one": k.get("joint_one"),
                      "joint_two": k.get("joint_two"), "ratio": _r(ratio, 6),
                      **{key: k[key] for key in ("efficiency", "efficiency_source")
                         if key in k}})
    summary = (f"{len(joints)} joint(s), {len(links)} link(s)")
    return {"joints": joints, "links": links, "summary": summary}


from . import picked  # noqa: E402
from . import sim_views  # noqa: E402
from . import posing  # noqa: E402  (it reads this module, above)

QUERIES = {"mass": mass, "balance": balance, "statics": statics,
           "sweep": sweep, "beam": beam, "buckle": buckle, "bolts": bolts, "held": held, "stress": stress,
           "print": print_check.print_check, "cnc": cnc_check.cnc_check,
           "joint_records": joint_records, "posed": _refuse(posing.posed),
           "picked": picked.picked, "sim_views": sim_views.sim_views,
           "thrust": aero.thrust, "drag": aero.drag,
           "modal": fem_modes.modal, "buckling": fem_modes.buckling,
           "thermal": _thermal.thermal, "cooling": _cooling.cooling, "flow": _flow.flow,
           "airfoil": _lifting.airfoil, "wing": _lifting.wing, "propeller": _lifting.propeller,
           "coupled": _coupled.coupled,
           "motion": _refuse(_motion.motion),
           "drive": drive.drive, "topology": topology.topology_preview, "make": manufacture.make,
           "topology_ahead": topology.solve_ahead, "topology_last": lambda: dict(topology.LAST)}
