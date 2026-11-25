"""Testing a machine while it is built: mass, balance, statics, sweeps, beams.

The queries of `SIMULATION_MACHINES.md`, answered from the exact solids and the
joint records, and changing nothing. They are reached through the same
`measure` request as `measure.py`'s (`measure.run` falls back here), so the
bridge, the timeout, the kernel pool and the acceptance list need no new
protocol.

    mass(pose)          mass and centre of mass per body, per part, and for the
                        assembly, from volume x density
    balance(pose)       whether the centre of mass lies over the support
    statics(pose)       the torque (or force) each joint must hold at a pose,
                        for the weight of everything outboard of it and a payload

THEY READ AND NEVER WRITE. A pose is COMPUTED (`assembly.pose_state`) and
applied to private copies of the shapes, never to the document: no joint value,
no part placement and no history step changes, which the tests compare through
the design's fingerprint.

THEY ARE NOT ABOUT ANY KIND OF PART. A body has a name, a material and a
shape; a joint has an origin and an axis. Nothing here knows what an arm is.

EVERY ANSWER CARRIES ITS ASSUMPTIONS in words and the numbers it used, and
says what it could not know. A mass nobody gave is `missing` and the answer is
INCOMPLETE; it is never defaulted to zero and never guessed. A number the
caller stated carries its `source`, and `guess` is an allowed source that is
printed as one.

Units: millimetres, degrees, grams, newtons, newton-metres. Gravity is -Z.
"""
import functools

import FreeCAD as App

from . import assembly, model, structural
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
    solids = [x for x in shape.Solids if x.Volume > 0]
    total = sum(x.Volume for x in solids)
    if total <= 0:
        return 0.0, None
    centre = [0.0, 0.0, 0.0]
    for x in solids:
        c = x.CenterOfMass
        for i, k in enumerate((c.x, c.y, c.z)):
            centre[i] += x.Volume * k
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
        item = {"name": name, "part": scene.part[name], "volume_mm3": volume,
                "material": material.get("name"), "density": density,
                "com": com, "mass_g": None, "tag": None, "source": None,
                "kind": "body"}
        if name in stated:
            grams, tag, text = stated[name]
            item.update(mass_g=grams, tag=tag, source=text, kind="stated")
            if com is None:
                bb = model.bbox(shapes[name])
                item["com"] = (bb.Center.x, bb.Center.y, bb.Center.z)
        elif density and com is not None:
            item["mass_g"] = volume / 1000.0 * float(density)
        else:
            why = ("it is not a solid" if com is None and density
                   else "it has no material")
            item["why_missing"] = why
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
                           "mass = solid volume x density; the centre of mass "
                           "is the exact solid's, at that pose"]}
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
        head += f". GUESSED: {', '.join(guessed)}"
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
        word += f". GUESSED: {', '.join(guessed)}"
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
    """(name, tag, text, body, at (as built), vector N) or None."""
    if force is None:
        return None
    _only(force, ("n", "source", "body", "at"), "`force`")
    vec = structural.point(force.get("n"), "force.n")
    tag, text = structural.parse_source(force.get("source"), "the force")
    body = force.get("body")
    if body not in {o.Label for o in scene.bodies}:
        raise ValueError("`force` needs `body`, the body that carries it "
                         f"(one of {sorted(o.Label for o in scene.bodies)})")
    at = structural.point(force.get("at"), "force.at")
    return body, at, vec, tag, text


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
            extra=None, ratings=None):
    """The load each joint must hold at a pose, from the weight of everything
    outboard of it: a revolute or cylindrical joint, the torque about its
    axis in N*m (axis . sum(r x F) over each mass's weight); a slider, the
    force along its axis in N. `payload` {mass_g, source, body, at} and
    `force` {n, source, body, at} are loads the caller states, carried by a
    body (`at` is in the as-built pose and moves with it). `ratings`
    {joint: {value, source}} compares each load with a rating the CALLER
    gives: none is looked up, because no library part holds a sourced one."""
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
    rows, skipped = [], []
    for name in wanted_joints:
        record = scene.joints[name]
        if record["motion"] in ("ball", "rigid"):
            skipped.append(f"{name} ({record['motion']}): "
                           f"{'three torque components, not reported' if record['motion'] == 'ball' else 'a fixed joint holds everything, nothing is asked of it'}")
            continue
        parent = record["part_two"]
        origin = _tuple(p.motions[parent].multVec(App.Vector(*record["origin"])))
        axis = _tuple(p.motions[parent].Rotation.multVec(
            App.Vector(*assembly.AXES[record["axis"]])))
        mine = carried_by[name]
        unit = "N" if record["motion"] == "slider" else "N*m"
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
        if pushed is not None and p.part_of(pushed[0]) in mine:
            at = p.carried(pushed[1], pushed[0])
            load = (at, pushed[2])
            loads.append(load)
            terms.append({"name": "the stated force", "force_n": _pt(pushed[2]),
                          "at_mm": _pt(at),
                          "lever_mm": _r(_lever_mm(at, origin, axis), 3),
                          "load": _r(structural.joint_load(
                              record["motion"], origin, axis, [load]), 6)})
            if pushed[3] == "guess":
                guessed.append("the stated force")
        total = structural.joint_load(record["motion"], origin, axis, loads)
        mass_out = sum(i["mass_g"] for i in items
                       if i["part"] in mine and i["mass_g"] is not None)
        row = {"joint": name, "motion": record["motion"],
               "axis_world": [_r(a, 6) for a in axis],
               "origin_world_mm": _pt(origin), "outboard_parts": sorted(mine),
               "outboard_mass_g": _r(mass_out), "terms": terms,
               "load": _r(total, 6), "load_abs": _r(abs(total), 6), "unit": unit,
               "complete": not unknown, "missing": unknown, "guessed": guessed}
        if name in rating:
            value, tag, text = rating[name]
            row["rating"] = {"value": value, "unit": unit, "source": text,
                             "guess": tag == "guess"}
            row["ratio"] = _r(abs(total) / value, 4)
            row["within_rating"] = None if unknown else abs(total) <= value
        words = (f"{name} ({record['motion']}) holds {abs(total):.4f} {unit}"
                )
        if unknown:
            words += (f". INCOMPLETE: no mass for {', '.join(unknown)} outboard "
                      f"of it, which can add load of either sign, so this is "
                      f"the load of the known masses only")
        if name in rating:
            words += (f"; rating {rating[name][0]:g} {unit} ({rating[name][2]}): "
                      f"{row['ratio'] * 100:.0f}% of it")
        if guessed:
            words += f". GUESSED: {', '.join(guessed)}"
        row["summary"] = words
        rows.append(row)
    if not rows:
        raise KernelError("no joint here can be loaded: " + "; ".join(skipped)
                          if skipped else "no joint was asked for")
    out = {"pose": {k: _r(v) for k, v in p.wanted.items()}, "joints": rows,
           "skipped": skipped, "missing": missing,
           "assumptions": [
               GRAVITY_NOTE, DENSITY_NOTE, f"pose: {_pose_words(p)}",
               "static only: the weights of the bodies outboard of each joint "
               "and the loads stated; no acceleration, friction, bearing "
               "preload or cable pull",
               "JOINT-SIDE load: a motor's torque is this divided by the gear "
               "ratio and efficiency, which are the caller's to state",
               "a rating is the caller's, with its source: none is looked up "
               "(no library part holds a sourced torque). A servo's stall "
               "torque is not its continuous torque",
               "a load beyond a joint's own range is not tested; each joint's "
               "axis and origin are those of the pose"]}
    out["summary"] = "\n".join(r["summary"] for r in rows)
    return out


QUERIES = {"mass": mass, "balance": balance, "statics": statics}
