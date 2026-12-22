"""FreeCAD-plus: FreeCAD's own `Part` API, unchanged, plus a small layer for
what agents got wrong (research arm `freecad-plus`, CAD_RESEARCH.md exp2).

The geometry vocabulary is FreeCAD's, which models know from training. The
experiment (benchmark/research/REPORT.md) found that a NEW vocabulary does not beat a
familiar one, and that failures came from requirements nobody checked, joints
declared backwards and fit defaults nobody set. So this layer adds only:

  * frames and directions: `frame`, `direction`, so "points along +X" is a
    thing to build against and to check;
  * parts and joints with explicit names: `make_part(name, bodies, grounded=)`,
    `joint(name, moving=, fixed=, origin=, axis=, range=)`; no defaults for the
    fit-deciding numbers (a range or a clearance is stated or absent);
  * measurements over the design by name: `clearance`, `overlap`,
    `diametral`, `farthest`, `angle_from`, `strap_passes`, `wall`, `sweep`,
    `bbox`, `volume`;
  * REQUIREMENTS the agent writes and controls: `require(id, expr, says)`
    stores an expression over those measurements; every script run re-checks
    them all and prints the result, with the number, and `done` is refused
    while one of the agent's own requirements fails (unless given up).

Requirements are stored as expression TEXT in the document's metadata, so
they are re-evaluated on the design as it stands, never a stale result.
"""

from __future__ import annotations

import math

import FreeCAD as App
import Part

from . import assembly, kinds, measure, model

V = App.Vector
_AX = {"x": V(1, 0, 0), "y": V(0, 1, 0), "z": V(0, 0, 1)}
_KEY = "plus"


class PlusError(model.KernelError):
    pass


def _meta():
    m = model.meta()
    m.setdefault(_KEY, {"frames": {}, "requirements": {}})
    return m


# ── frames and directions ───────────────────────────────────────────────────

def direction(d):
    """'+X', '-Y', 'z', or a 3-vector, as a unit App.Vector."""
    if isinstance(d, str):
        s = d.strip().lower()
        sign = -1.0 if s.startswith("-") else 1.0
        k = s.lstrip("+-")
        if k not in _AX:
            raise PlusError(f"direction {d!r}: use '+X', '-Y', 'z' and so on, or a vector")
        return _AX[k] * sign
    v = V(*[float(c) for c in d])
    if v.Length < 1e-9:
        raise PlusError("a direction cannot be the zero vector")
    v.normalize()
    return v


class Frame:
    def __init__(self, name, origin, x, z):
        self.name = name
        self.origin = V(*origin)
        self.x = direction(x)
        self.z = direction(z)
        if abs(self.x.dot(self.z)) > 1e-6:
            raise PlusError(f"frame {name!r}: x and z must be perpendicular")
        self.y = self.z.cross(self.x)

    def point(self, u=0.0, v=0.0, w=0.0):
        """A point given in this frame's own axes, in world mm."""
        return self.origin + self.x * u + self.y * v + self.z * w

    def placement(self):
        rot = App.Rotation(self.x, self.y, self.z, "ZXY")
        return App.Placement(self.origin, rot)

    def __repr__(self):
        o = self.origin
        return f"Frame({self.name!r} at ({o.x:g}, {o.y:g}, {o.z:g}))"


def frame(name, origin=(0, 0, 0), x="+X", z="+Z"):
    """A named frame (a datum): an origin and its x and z directions. Kept
    with the design, so later scripts can use `get_frame(name)`."""
    f = Frame(name, origin, x, z)
    m = _meta()
    m[_KEY]["frames"][name] = {"origin": list(f.origin), "x": list(f.x), "z": list(f.z)}
    model.set_meta(m)
    return f


def get_frame(name):
    rec = _meta()[_KEY]["frames"].get(name)
    if rec is None:
        raise PlusError(f"no frame {name!r}; the frames are {sorted(_meta()[_KEY]['frames'])}")
    return Frame(name, rec["origin"], rec["x"], rec["z"])


# ── parts and joints, with explicit names ───────────────────────────────────

def make_part(name, bodies, grounded=False):
    """Group bodies (names) into a part that moves as one. Exactly one part
    of an assembly is grounded (it stays put)."""
    names = [bodies] if isinstance(bodies, str) else list(bodies)
    assembly.make_component(name, ",".join(names), grounded="yes" if grounded else "no")
    return name


def _axis_letter(axis):
    """The joint record's axis: 'x', 'y', 'z', or '-x', '-y', '-z' for an
    axis pointing the other way (a positive angle turns right-handed about
    the axis as given)."""
    if isinstance(axis, str):
        word = axis.strip().lower()
        if word.lstrip("+") in _AX:
            return word.lstrip("+")
        if word.startswith("-") and word[1:] in _AX:
            return word
    v = direction(axis)
    for k, a in _AX.items():
        if abs(abs(v.dot(a)) - 1) < 1e-6:
            return k if v.dot(a) > 0 else "-" + k
    raise PlusError(f"axis {axis!r} is not along X, Y or Z; joints turn about a world axis")


def joint(name, moving, fixed, kind, origin, axis, range=None, loop=False):
    """`moving` turns (revolute) or slides (slider) relative to `fixed`,
    about or along `axis` (a world axis or direction) through `origin`. A
    positive angle turns `moving` right-handed about the axis. `range=(lo,
    hi)` in degrees or mm from the pose as built. Nothing is defaulted.
    `loop=True`: this joint closes a loop of parts; the pose leaves it out and
    the dynamics model holds it (`assembly.joint`)."""
    if isinstance(kind, str) and kind.strip().lower() == "fixed":
        # the word for it here is `rigid`; the two mean the same, so it is read, and said
        print(f"joint {name!r}: kind 'fixed' read as rigid")
        kind = "rigid"
    if kind not in ("revolute", "slider", "rigid", "cylindrical", "ball"):
        raise PlusError("kind is 'revolute', 'slider', 'rigid' (or 'fixed', read as rigid), "
                        "'cylindrical' or 'ball'")
    o = V(*origin) if not isinstance(origin, App.Vector) else origin
    letter = _axis_letter(axis)
    # A part that is still only a pending mount (the joint a servo drives is
    # declared on the servo) is made now.
    for end in (moving, fixed):
        if assembly.find_part(end) is None:
            resolve_mounts(only=end)
    m = model.meta()
    grounded = set(m.get("grounded") or [])
    if moving in grounded:
        raise PlusError(f"{moving!r} is grounded, so it cannot be the moving part of {name!r}")
    assembly.joint(name, moving, fixed, kind, origin_x_mm=o.x, origin_y_mm=o.y,
                   origin_z_mm=o.z, axis=letter, loop=loop)
    rec = assembly.find_joint(name)
    if rec["part_one"] != moving:
        raise PlusError(f"joint {name!r}: the kernel made {rec['part_one']!r} the moving "
                        f"part, not {moving!r}")
    if range is not None:
        lo, hi = range
        if kind == "revolute":
            assembly.joint_limit(name, min_angle_deg=lo, max_angle_deg=hi)
        elif kind == "slider":
            assembly.joint_limit(name, min_travel_mm=lo, max_travel_mm=hi)
    return name


def _names(value, what):
    """*value* (one name or a list) as a list of body names that exist."""
    names = [value] if isinstance(value, str) else list(value or [])
    for n in names:
        if model.find_body(n) is None:
            raise PlusError(f"mount(): {what} names {n!r}, which is not a body. "
                            f"The bodies are {model.body_names()}")
    return names


def mount(body, on, by=(), why=None):
    """`body` is carried by `on`: a rigid joint (it moves with what carries it)
    that also says what holds it (PART_KINDS.md section 6).

    A servo is bought and a link is made: the servo is its own part, mounted on
    the link that carries its case, held by the screws in `by` (library screws
    through its ears into the link); the joint a servo drives is then declared
    between the servo and the link on its horn, `joint(moving=forearm,
    fixed="<servo part>")`. `by` is a body name or a list of them; `why` a
    sentence for what holds it when it is not a screw (a press fit).

    `on` is a PART, or a BODY. While no part carries the body `on` names (the
    usual design file: loose bodies), the mount is KEPT with the design, and
    made as soon as the program files that body in a part (`resolve_mounts`);
    when an assembly places the design with `use(...)`, the mounted body
    becomes its own part `<name>.<body>`, joined rigidly to the part
    `<name>`. Where parts exist (an assembly, or a design that files its own),
    the body is filed as a part of its own now (taken out of its part if it
    shares one) and the joint `mount_<body>` is made. `held` reads it: screws
    in `by` that reach both sides hold it; a mount with none says that it is
    held only as a made body is."""
    obj = model.find_body(body) if isinstance(body, str) else None
    if obj is None:
        raise PlusError(f"mount({body!r}, ...): no such body. The bodies are {model.body_names()}")
    held_by = _names(by, "`by`")
    on_part = assembly.find_part(on) if isinstance(on, str) else None
    on_body = None if on_part is not None else (model.find_body(on) if isinstance(on, str) else None)
    if on_part is None and on_body is None:
        raise PlusError(f"mount({body!r}, on={on!r}): `on` is the part or body that carries "
                        f"it. The parts are {assembly.part_names() or 'none yet'}; the bodies "
                        f"are {model.body_names()}")
    if on == body:
        raise PlusError(f"mount({body!r}, on={on!r}): a body cannot be mounted on itself")
    if on_part is None and model.part_of(on_body) is not None:
        on_part = model.part_of(on_body)
    loop = on_part is not None and closes_loop(obj, on_part.Label)
    if on_part is None or loop:
        _drop_mount(body)
        if loop:
            print(f"mount: {body!r} on {on!r} would close a loop of joints (the carrier "
                  f"{on_part.Label!r} is already joined to {body!r}, directly or through "
                  f"other parts), so it is not made: a pose needs a tree of parts. It is "
                  f"kept as stated, and the bodies stay where they are")
        m = model.meta()
        m["mounts"] = [x for x in m.get("mounts") or [] if x.get("body") != body] + [
            {"body": body, "on": on, "by": held_by, "why": " ".join(str(why or "").split())}]
        model.set_meta(m)
        return body
    return join_mount(obj, on_part.Label, held_by, why)


def _mount_ends(obj, on_part_name):
    """The two parts a mount of *obj* on *on_part_name* would join: the part the
    body is (or becomes) and the carrier."""
    own = model.part_of(obj)
    mine = own.Label if own is not None and len(assembly.members(own)) == 1 else obj.Label
    return mine, on_part_name


def closes_loop(obj, on_part_name):
    """True when joining *obj* to *on_part_name* would close a loop of joints:
    the two parts are already connected, so a pose could not be computed (it
    needs a tree of parts). An earlier mount of the same body is not counted,
    since the new one replaces it."""
    mine, carrier = _mount_ends(obj, on_part_name)
    if mine == carrier:
        return True
    live = [j for j in model.meta()["joints"] if not j.get("is_suppressed")
            and not (j.get("mount") and j.get("body") == obj.Label)]
    seen, todo = {mine}, [mine]
    while todo:
        at = todo.pop()
        for j in live:
            for a, b in ((j["part_one"], j["part_two"]), (j["part_two"], j["part_one"])):
                if a == at and b not in seen:
                    seen.add(b)
                    todo.append(b)
    return carrier in seen


def _drop_mount(body):
    """A body is mounted once: take out the joint an earlier mount of it made."""
    m = model.meta()
    gone = [j for j in m["joints"] if j.get("mount") and j.get("body") == body]
    if not gone:
        return
    m["joints"] = [j for j in m["joints"] if j not in gone]
    model.set_meta(m)
    for j in gone:
        print(f"mount: replaces the mount of {body!r} on {j.get('carrier') or j['part_two']!r}")


def join_mount(obj, on_part_name, held_by, why=None):
    """File *obj* as a part of its own (unless it is one already) and join it
    rigidly to the part *on_part_name*, recording what holds it. Returns the
    mounted part's name."""
    name = obj.Label
    if closes_loop(obj, on_part_name):
        raise PlusError(f"mount({name!r}): joining it to {on_part_name!r} would close a loop "
                        f"of joints; a pose needs a tree of parts")
    own = model.part_of(obj)
    if own is not None and own.Label == on_part_name and len(assembly.members(own)) == 1:
        raise PlusError(f"mount({name!r}): it is the only body of {on_part_name!r}, which is "
                        f"the part it is meant to be mounted on")
    if own is not None and len(assembly.members(own)) == 1:
        part_name = own.Label
    else:
        if own is not None:
            placement = obj.getGlobalPlacement()
            own.removeObject(obj)
            obj.Placement = placement
        assembly.make_component(name, name)
        part_name = name
    _drop_mount(name)
    centre = model.bbox(model.shape_of(obj)).Center
    joint_name = f"mount_{name}"
    k = 1
    while assembly.find_joint(joint_name) is not None:
        k += 1
        joint_name = f"mount_{name}_{k}"
    assembly.joint(joint_name, part_name, on_part_name, "rigid", origin_x_mm=centre.x,
                   origin_y_mm=centre.y, origin_z_mm=centre.z, axis="z")
    m = model.meta()
    record = assembly.find_joint(joint_name, m)
    # `carrier` is kept: the kernel records the joint the other way round when
    # the mounted body's own part is the grounded one.
    record.update(mount=True, body=name, carrier=on_part_name, by=list(held_by),
                  why=" ".join(str(why or "").split()))
    if m.get("mounts"):
        m["mounts"] = [x for x in m["mounts"] if x.get("body") != name]
    model.set_meta(m)
    kind, stated = kinds.kind_of(obj)
    print(f"mount: {name!r} ({kind}{'' if stated else ', not stated'}) is its own part "
          f"{part_name!r}, carried by {on_part_name!r}"
          + (f" and held by {', '.join(held_by)}" if held_by else ", with nothing named to hold it"))
    return part_name


def _waits(mt, pending):
    """Why a pending mount cannot be made yet, or None when it can."""
    body, on = mt.get("body"), mt.get("on")
    obj, carrier = model.find_body(body), model.find_body(on)
    on_part = assembly.find_part(on) if carrier is None else None
    if obj is None or (carrier is None and on_part is None):
        return f"{body if obj is None else on!r} is no body or part of the design any more"
    seen, at = {body}, on
    while at in pending and at not in seen:
        seen.add(at)
        at = pending[at]["on"]
    if at == body:
        return "the mounts go round in a loop"
    part = on_part if carrier is None else model.part_of(carrier)
    if part is None:
        return f"no part carries {on!r}"
    if closes_loop(obj, part.Label):
        return "it would close a loop of joints"
    # the carrier's own mount comes first: it decides which part it ends up in
    if on in pending and carrier is not None and len(assembly.members(part)) > 1:
        return f"{on!r} is itself waiting to be mounted"
    own = model.part_of(obj)
    if (own is None or len(assembly.members(own)) > 1) and assembly.find_part(body) is not None:
        return f"another part is already called {body!r}"
    return None


def resolve_mounts(only=None):
    """Make the mounts kept as pending whose carrier is now in a part. *only*
    names one mounted body: it and the mounts it waits on, no others. Returns
    what is still pending, as [(mount, why)]."""
    def read():
        return {x["body"]: x for x in model.meta().get("mounts") or []}
    wanted = None
    if only is not None:
        pending, wanted, at = read(), set(), only
        while at in pending and at not in wanted:
            wanted.add(at)
            at = pending[at]["on"]
    progress = True
    while progress:
        progress = False
        pending = read()
        for body, mt in pending.items():
            if (wanted is not None and body not in wanted) or _waits(mt, pending):
                continue
            carrier = model.find_body(mt["on"])
            join_mount(model.find_body(body),
                       (model.part_of(carrier) if carrier is not None
                        else assembly.find_part(mt["on"])).Label,
                       [b for b in mt.get("by") or [] if model.find_body(b) is not None],
                       mt.get("why"))
            progress = True
            break
    pending = read()
    return [(mt, _waits(mt, pending)) for mt in pending.values()]


def link(name, driver, driven, ratio=None, efficiency=None, efficiency_source=None,
         lead_mm=None):
    """Tie two joints together: when `driver` turns (or slides) by 1, `driven`
    turns by `ratio`. Gears that mesh turn together, so a train is linked
    pair by pair; an outside pair turns the other way, so its ratio is
    NEGATIVE: a 12-tooth pinion driving a 36-tooth gear is -12/36. Without a
    link a gear can only be turned alone, and a meshed gear turned alone hits
    its neighbour: `sweep` and `check` turn linked joints together.

    `efficiency` (above 0, at most 1, with `efficiency_source`) is what a gear
    pair, belt or screw passes on from `driver` to `driven`; `statics` judges
    the load at the driver with it, and takes 1 when none is stated. A
    leadscrew is a revolute `driver` and a slider `driven` with `lead_mm` (mm of
    travel per turn, negative for the other way) in place of `ratio`."""
    if lead_mm is not None:
        if ratio is not None:
            raise PlusError(f"link {name!r}: give `ratio` or `lead_mm`, not both")
        from . import assembly
        kinds = [(assembly.find_joint(j) or {}).get("motion") for j in (driver, driven)]
        if kinds != ["revolute", "slider"]:
            raise PlusError(f"link {name!r}: `lead_mm` ties a revolute driver to a slider; "
                            f"{driver!r} is {kinds[0] or 'no joint'} and {driven!r} is "
                            f"{kinds[1] or 'no joint'}")
        try:
            ratio = float(lead_mm) / 360.0
        except (TypeError, ValueError):
            raise PlusError(f"link {name!r}: lead_mm is a number, not {lead_mm!r}")
    try:
        r = float(ratio)
    except (TypeError, ValueError):
        raise PlusError(f"link {name!r}: ratio is a number, not {ratio!r}")
    if not math.isfinite(r) or r == 0:
        raise PlusError(f"link {name!r}: ratio is a nonzero number")
    from . import gears
    one, two = (360.0, abs(r) * 360.0) if lead_mm is not None else (1.0, abs(r))
    gears.motion_link(name, driver, driven, value_one=one, value_two=two,
                      reversed="yes" if r < 0 else "no", efficiency=efficiency,
                      efficiency_source=efficiency_source)
    return name


# ── measurements by name ────────────────────────────────────────────────────

def _shape(name):
    if model.find_body(name) is not None:
        return model.shape_of(name)
    try:
        return assembly.part_shape(name)
    except Exception:
        raise PlusError(f"no body or part called {name!r}; bodies: {model.body_names()}")


def bbox(name):
    b = model.bbox(_shape(name))
    return (b.XMin, b.YMin, b.ZMin, b.XMax, b.YMax, b.ZMax)


def volume(name):
    return _shape(name).Volume


def overlap(a, b):
    """mm3 the two share (0 if they only touch)."""
    return assembly.overlap_mm3(_shape(a), _shape(b))


def clearance(a, b):
    """The smallest distance between two bodies or parts, mm."""
    return _shape(a).distToShape(_shape(b))[0]


def _cylinders(shape):
    out = []
    for f in shape.Faces:
        s = f.Surface
        if type(s).__name__ == "Cylinder":
            out.append((s.Radius, V(s.Center), V(s.Axis), f))
    return out


def diametral(shaft, bore):
    """Diametral clearance between the shaft body's largest cylinder and the
    coaxial bore(s) in `bore` (mm; bore diameter minus shaft diameter). The
    smallest such clearance is returned."""
    sc = _cylinders(_shape(shaft))
    if not sc:
        raise PlusError(f"{shaft!r} has no cylindrical face")
    r, c, a, _ = max(sc, key=lambda t: t[0] * t[3].Area)
    best = None
    for rb, cb, ab, _ in _cylinders(_shape(bore)):
        if abs(abs(a.dot(ab)) - 1) > 1e-3:
            continue
        d = (cb - c) - a * ((cb - c).dot(a))
        if d.Length > 0.5 or rb <= r:
            continue
        gap = 2 * (rb - r)
        best = gap if best is None else min(best, gap)
    if best is None:
        raise PlusError(f"no bore in {bore!r} coaxial with {shaft!r}'s cylinder")
    return best


def farthest(name, from_point=(0, 0, 0), horizontal=True):
    """The point of `name` farthest from `from_point` (measured in the XY
    plane when horizontal), as (x, y, z)."""
    p0 = V(*from_point)
    pts = [v.Point for v in _shape(name).Vertexes]
    for e in _shape(name).Edges:
        pts += e.discretize(Deflection=0.05)

    def dist(p):
        d = p - p0
        return math.hypot(d.x, d.y) if horizontal else d.Length
    p = max(pts, key=dist)
    return (p.x, p.y, p.z)


def angle_from(point, toward="+X", origin=(0, 0, 0), horizontal=True):
    """Degrees between (point - origin) and `toward`; in plan when horizontal."""
    d = V(*point) - V(*origin)
    t = direction(toward)
    if horizontal:
        d.z = 0.0
        t = V(t.x, t.y, 0)
    if d.Length < 1e-9 or t.Length < 1e-9:
        raise PlusError("angle_from: a zero-length direction")
    c = max(-1.0, min(1.0, d.dot(t) / (d.Length * t.Length)))
    return math.degrees(math.acos(c))


def strap_passes(body, at, size, axis="z", clear_mm=5.0):
    """True when a `size` = (w, h) mm strap section, centred at `at` = (u, v)
    across `axis`, passes through `body` and nothing else lies within
    `clear_mm` beyond either face (the strap has to get in and out)."""
    a = _axis_letter(axis)
    shp = _shape(body)
    b = model.bbox(shp)
    lo = {"x": b.XMin, "y": b.YMin, "z": b.ZMin}[a] - clear_mm
    hi = {"x": b.XMax, "y": b.YMax, "z": b.ZMax}[a] + clear_mm
    w, h = float(size[0]), float(size[1])
    u, v = float(at[0]), float(at[1])
    if a == "z":
        tool = Part.makeBox(w, h, hi - lo, V(u - w / 2, v - h / 2, lo))
    elif a == "y":
        tool = Part.makeBox(w, hi - lo, h, V(u - w / 2, lo, v - h / 2))
    else:
        tool = Part.makeBox(hi - lo, w, h, V(lo, u - w / 2, v - h / 2))
    for o in model.bodies():
        if model.shape_of(o).common(tool).Volume > 0.01:
            return False
    return True


def wall(name):
    """The thinnest wall of a body, sampled (mm)."""
    r = measure.wall_thickness(body=name)
    return float(r.get("min_mm") or r.get("thinnest_mm") or 0.0)


class Sweep:
    def __init__(self, out):
        self.raw = out
        self.summary = out.get("summary", "")
        self.clear = "COLLISION" not in self.summary and "CUT SHORT" not in self.summary

    def __bool__(self):
        return self.clear

    def __repr__(self):
        return f"Sweep(clear={self.clear}: {self.summary[:200]})"


def sweep(joint_name, lo, hi, steps=19, together=None):
    """Turn (or slide) a joint from lo to hi and say whether any two parts
    collide beyond what they shared at the start. `together` is a list of
    (joint, lo, hi) to move in lockstep with it."""
    from . import mechanics
    js = [{"joint": joint_name, "from": lo, "to": hi}]
    for j, a, b in together or []:
        js.append({"joint": j, "from": a, "to": b})
    return Sweep(mechanics.sweep(joints=js, steps=steps,
                                 mode="together" if together else "each"))


# ── requirements, written and controlled by the agent ───────────────────────

MEASURES = {
    "bbox": bbox, "volume": volume, "overlap": overlap, "clearance": clearance,
    "diametral": diametral, "farthest": farthest, "angle_from": angle_from,
    "strap_passes": strap_passes, "wall": wall, "sweep": sweep,
    "direction": direction, "get_frame": get_frame, "math": math,
    "abs": abs, "min": min, "max": max, "all": all, "any": any, "len": len,
    "round": round, "sum": sum, "float": float,
}


def require(id, expr, says):
    """Keep a requirement: `expr` is a Python expression over the
    measurements above (text, e.g. "angle_from(farthest('Fore'), '+X') <= 10").
    It is checked now and after every script, and `done` is refused while it
    fails. Re-declaring an id replaces it."""
    if not isinstance(expr, str) or not expr.strip():
        raise PlusError("require: `expr` is an expression as text, re-checked on every change")
    compile(expr, f"<require {id}>", "eval")
    m = _meta()
    m[_KEY]["requirements"][str(id)] = {"expr": expr, "says": str(says)}
    model.set_meta(m)
    return evaluate_one(str(id), expr)


def drop_requirement(id):
    m = _meta()
    m[_KEY]["requirements"].pop(str(id), None)
    model.set_meta(m)


def evaluate_one(id, expr):
    try:
        value = eval(compile(expr, f"<require {id}>", "eval"),
                     {"__builtins__": {}}, dict(MEASURES))
        ok = bool(value)
        shown = value if not isinstance(value, Sweep) else value.summary[:160]
        return {"id": id, "ok": ok, "value": repr(shown)[:200]}
    except Exception as exc:  # noqa: BLE001 — a requirement that cannot be read fails, with why
        return {"id": id, "ok": False, "value": f"could not evaluate: {type(exc).__name__}: {exc}"[:240]}


def evaluate_all():
    reqs = _meta()[_KEY]["requirements"]
    out = []
    for rid, rec in reqs.items():
        r = evaluate_one(rid, rec["expr"])
        r["says"] = rec["says"]
        out.append(r)
    return out


def report():
    rows = evaluate_all()
    if not rows:
        return "REQUIREMENTS: none declared yet (use require(id, expr, says))."
    fails = [r for r in rows if not r["ok"]]
    lines = [f"REQUIREMENTS: {len(rows) - len(fails)}/{len(rows)} hold"]
    for r in rows:
        lines.append(f"  {'PASS' if r['ok'] else 'FAIL'} {r['id']}: {r['says']} -> {r['value']}")
    return "\n".join(lines)


API = {
    "frame": frame, "get_frame": get_frame, "direction": direction,
    "make_part": make_part, "joint": joint, "mount": mount, "link": link, "require": require,
    "drop_requirement": drop_requirement, **{k: v for k, v in MEASURES.items()
                                              if k not in ("abs", "min", "max", "all", "any",
                                                           "len", "round", "sum", "float")},
}
