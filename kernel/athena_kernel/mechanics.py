"""Testing a machine while it is built: mass, balance, statics, sweeps, beams.

The queries of `SIMULATION_MACHINES.md`, answered from the exact solids and the
joint records, and changing nothing. They are reached through the same
`measure` request as `measure.py`'s (`measure.run` falls back here), so the
bridge, the timeout, the kernel pool and the acceptance list need no new
protocol.

    mass(pose)          mass and centre of mass per body, per part, and for the
                        assembly, from volume x density
    balance(pose)       whether the centre of mass lies over the support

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


QUERIES = {"mass": mass, "balance": balance}
