"""Parts, joints and motion. Intuition CAD owns the kinematics.

A PART is a named group of bodies that leaves the machine as one piece. A
JOINT says what one part may do relative to another. Both are records in the
design, and a pose is COMPUTED from them: the moving part is turned about the
joint's axis, or slid along it, by plain rigid transforms.

Why not the kernel's own assembly solver. Measured on FreeCAD 1.1.4
(CAD_BACKEND.md, section 9): it holds a revolute joint on its axis, but it
does not enforce an angle limit in a solve and a Gears joint did not carry
rotation from one gear to the other. A mechanism this system builds is a tree
of parts with stated axes, limits and ratios, which needs no solver at all,
only arithmetic.

THE SIGN IS A DEFINITION, NOT A MEASUREMENT. The FIRST part a joint names is
the one that moves, and a positive value turns it right-handed about the
stated axis (or slides it along +axis). Under Fusion the same sign depended
on which part was named first and on which part happened to be grounded, and
a lid that swung into its own box was the result (CLAUDE.md, "The hinge
opened backwards"). Here there is nothing to measure: when the part named
first is the grounded one, the joint is recorded the other way round and the
output says so.

FILING IS NOT A ONE-WAY DOOR. Every operation finds a body by name wherever
it is and works in world coordinates, so a filed body can still be filleted,
cut or joined.
"""
import math

import FreeCAD as App
import Part

from . import helpers, model
from .helpers import V
from .model import KernelError

AXES = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0),
        # A joint may turn about a NEGATIVE axis: a positive value then turns
        # right-handed about it. Refusing it cost 4 of 39 exp5 program calls.
        "-x": (-1.0, 0.0, 0.0), "-y": (0.0, -1.0, 0.0), "-z": (0.0, 0.0, -1.0)}
MOTIONS = ("rigid", "revolute", "slider", "cylindrical", "ball")


def _split(value):
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [p.strip() for p in str(value).split(",") if p.strip()]


def find_part(name):
    for part in model.parts():
        if part.Label == name:
            return part
    return None


def part_names():
    return [p.Label for p in model.parts()]


def get_part(name):
    part = find_part(name)
    if part is None:
        raise KernelError(
            f"no part named {name!r}. The parts are "
            f"{part_names() or 'none yet'}; a part is made by filing bodies "
            f"with make_component")
    return part


def members(part):
    return [o for o in model.bodies() if model.part_of(o) is part]


def _placement_data(placement):
    return [placement.Base.x, placement.Base.y, placement.Base.z,
            *placement.Rotation.Q]


def _placement_from(data):
    return App.Placement(V(data[0], data[1], data[2]),
                         App.Rotation(data[3], data[4], data[5], data[6]))


# ── parts ───────────────────────────────────────────────────────────────────

def make_component(component_name, body_names, offset_x_mm=0.0,
                   offset_y_mm=0.0, offset_z_mm=0.0, grounded="no"):
    """File built bodies as one named PART."""
    names = _split(body_names)
    if not names:
        raise KernelError("a part needs at least one body: name them")
    if find_part(component_name) is not None:
        raise KernelError(
            f"a part named {component_name!r} already exists "
            f"({part_names()}). Give this one its own name")
    have = model.body_names()
    missing = [n for n in names if n not in have]
    if missing:
        raise KernelError(
            f"no body named {missing}. The design holds {have}")
    filed = {n: model.part_of(model.get_body(n)).Label for n in names
             if model.part_of(model.get_body(n)) is not None}
    if filed:
        raise KernelError(
            f"{sorted(filed)} already belong to "
            f"{sorted(set(filed.values()))}. A body is in one part: "
            f"unfile_component that part first, or leave the body where it "
            f"is")
    before = {n: (model.shape_of(n).Volume, model.bbox(model.shape_of(n)))
              for n in names}
    part = model.doc().addObject("App::Part", "Part")
    part.addProperty("App::PropertyString", model.KIND, "Athena", "")
    setattr(part, model.KIND, "part")
    part.Label = component_name
    if part.Label != component_name:
        raise KernelError(
            f"the part was labelled {part.Label!r}, not {component_name!r}: "
            f"that name is taken by something else in the design")
    for n in names:
        part.addObject(model.get_body(n))
    offset = V(float(offset_x_mm), float(offset_y_mm), float(offset_z_mm))
    if offset.Length > 0:
        part.Placement = App.Placement(offset, App.Rotation())
    for n in names:
        obj = model.get_body(n)
        if model.part_of(obj) is not part:
            raise KernelError(f"{n!r} did not move into {component_name!r}")
        box = model.bbox(model.shape_of(obj))
        was = before[n][1]
        moved = (box.XMin - was.XMin, box.YMin - was.YMin, box.ZMin - was.ZMin)
        if any(abs(a - b) > 0.01 for a, b in zip(moved, offset)):
            raise KernelError(
                f"{n!r} should have moved by ({offset.x:g}, {offset.y:g}, "
                f"{offset.z:g}) mm on being filed and moved by "
                f"({moved[0]:.2f}, {moved[1]:.2f}, {moved[2]:.2f})")
        if abs(model.shape_of(obj).Volume - before[n][0]) > 1e-6:
            raise KernelError(f"filing changed the shape of {n!r}")
    m = model.meta()
    m.setdefault("rest", {})[component_name] = _placement_data(part.Placement)
    if grounded == "yes":
        if component_name not in m["grounded"]:
            m["grounded"].append(component_name)
    model.set_meta(m)
    model.log("ComponentFeature", base="Component", component=component_name,
              bodies=names)
    loose = [o.Label for o in model.bodies() if model.part_of(o) is None]
    print(f"part {component_name!r}: {len(names)} bod"
          f"{'y' if len(names) == 1 else 'ies'} filed {names}"
          + (f", moved by ({offset.x:g}, {offset.y:g}, {offset.z:g}) mm"
             if offset.Length > 0 else "")
          + f"; loose bodies left {loose}")
    if grounded == "yes":
        print(f"{component_name!r} is GROUNDED: it stays put and the other "
              f"parts move relative to it")


def unfile_component(component_name):
    """Dissolve a part: its bodies go back to being loose, where they are."""
    part = get_part(component_name)
    inside = members(part)
    names = [o.Label for o in inside]
    was = {o.Label: model.bbox(model.shape_of(o)) for o in inside}
    for obj in inside:
        placement = obj.getGlobalPlacement()
        part.removeObject(obj)
        obj.Placement = placement
    for obj in inside:
        box = model.bbox(model.shape_of(obj))
        old = was[obj.Label]
        if (model.part_of(obj) is not None
                or abs(box.XMin - old.XMin) > 0.01
                or abs(box.YMin - old.YMin) > 0.01
                or abs(box.ZMin - old.ZMin) > 0.01):
            raise KernelError(
                f"{obj.Label!r} did not come out of {component_name!r} where "
                f"it was")
    m = model.meta()
    gone_joints = [j["name"] for j in m["joints"]
                   if component_name in (j["part_one"], j["part_two"])]
    m["joints"] = [j for j in m["joints"] if j["name"] not in gone_joints]
    gone_links = [k["name"] for k in m["links"]
                  if k["joint_one"] in gone_joints
                  or k["joint_two"] in gone_joints]
    m["links"] = [k for k in m["links"] if k["name"] not in gone_links]
    m["grounded"] = [g for g in m["grounded"] if g != component_name]
    m.get("rest", {}).pop(component_name, None)
    model.set_meta(m)
    model.doc().removeObject(part.Name)
    model.log("UnfileFeature", base="Unfile", component=component_name)
    print(f"part {component_name!r} dissolved: {names} are loose again, in "
          f"the same place")
    if gone_joints:
        print(f"THIS REMOVED the joints {gone_joints}"
              + (f" and the links {gone_links}" if gone_links else "")
              + ": a joint connects parts, and this part no longer exists. "
                "State them again after filing it")


# ── joints ──────────────────────────────────────────────────────────────────

def find_joint(name, m=None):
    m = m or model.meta()
    return next((j for j in m["joints"] if j["name"] == name), None)


def joint(joint_name, component_one, component_two, motion,
          origin_x_mm=None, origin_y_mm=None, origin_z_mm=None, axis="z",
          at_gear=None, loop=False):
    """Say what one part may do relative to another.

    `loop=True` marks the joint that CLOSES a loop of parts (a four-bar's
    last pin, SIMULATION_DYNAMICS.md 3.3): the pose, which needs a tree,
    leaves it out, and the dynamics model (`dyn_export`, `dyn_engine`) holds
    the two parts together at its origin."""
    m = model.meta()
    if find_joint(joint_name, m) is not None:
        raise KernelError(
            f"a joint named {joint_name!r} already exists. Give this one its "
            f"own name")
    if component_one == component_two:
        raise KernelError(
            f"both ends of the joint are {component_one!r} — a joint "
            f"connects TWO parts")
    get_part(component_one)
    get_part(component_two)
    from . import gears                  # gears imports this module
    if at_gear is not None:
        gear = gears.levels(model.get_body(at_gear))
        if not gear:
            raise KernelError(
                f"{at_gear!r} is not a gear made by spur_gear, so it has no "
                f"centre to put the joint at. State the origin instead")
        origin = [gear[0]["cx"], gear[0]["cy"], gear[0]["z_lo"]]
        axis = "z"
    else:
        if origin_x_mm is None or origin_y_mm is None or origin_z_mm is None:
            raise KernelError(
                "a joint needs to know WHERE it is: give origin_x_mm, "
                "origin_y_mm and origin_z_mm (or at_gear for a gear's axle)")
        origin = [float(origin_x_mm), float(origin_y_mm), float(origin_z_mm)]
    mover, fixed, swapped = component_one, component_two, False
    grounded = set(m["grounded"])
    if mover in grounded and fixed in grounded:
        raise KernelError(
            f"{component_one!r} and {component_two!r} are both grounded, so "
            f"neither can move and the joint would describe nothing. "
            f"Exactly one part of an assembly is grounded")
    if mover in grounded:
        mover, fixed, swapped = fixed, mover, True
    # A GEAR TURNS ON ITS FRAME. With nothing grounded and a gear in exactly
    # one of the two parts, the other is the frame: it is grounded here and
    # the gear is the part that moves. Left floating, dragging a gear carries
    # the whole plate round with it, and a link between two such joints
    # would be tying two frames together. Any other joint is only warned
    # about: which of a hinge's two parts is the base is the plan's call.
    grounded_frame = None
    if not grounded:
        holds = [any(gears.levels(o) for o in members(get_part(name)))
                 for name in (component_one, component_two)]
        if holds[0] != holds[1]:
            mover, fixed = ((component_one, component_two) if holds[0]
                            else (component_two, component_one))
            swapped = mover != component_one
            m["grounded"].append(fixed)
            grounded_frame = fixed
    record = {
        "name": joint_name, "motion": motion, "part_one": mover,
        "part_two": fixed, "origin": origin, "axis": axis, "value": 0.0,
        "min": None, "max": None, "is_suppressed": False}
    if loop:
        record["loop"] = True
    m["joints"].append(record)
    model.set_meta(m)
    model.log("JointFeature", base="Joint", joint=joint_name)
    where = f"({origin[0]:.2f}, {origin[1]:.2f}, {origin[2]:.2f})"
    if motion == "rigid":
        print(f"joint {joint_name!r}: {mover!r} is fixed to {fixed!r}")
    elif motion == "ball":
        print(f"joint {joint_name!r}: {mover!r} swivels on {fixed!r} about "
              f"{where}")
    else:
        does = {"revolute": "turns about", "slider": "slides along",
                "cylindrical": "turns about and slides along"}[motion]
        print(f"joint {joint_name!r} ({motion}): {mover!r} {does} {axis} "
              f"through {where}, relative to {fixed!r}. A POSITIVE value "
              f"moves {mover!r} right-handed about +{axis}"
              if motion != "slider" else
              f"joint {joint_name!r} (slider): {mover!r} slides along {axis} "
              f"through {where}, relative to {fixed!r}. A POSITIVE value "
              f"moves {mover!r} toward +{axis}")
    if grounded_frame is not None:
        print(f"{grounded_frame!r} is now GROUNDED: it is the frame the "
              f"gear in {mover!r} turns on")
    elif swapped:
        print(f"{component_one!r} is grounded, so the part this joint moves "
              f"is {mover!r}")
    if not grounded and grounded_frame is None:
        print("NOTHING IS GROUNDED yet: ground the part that stays put "
              "(make_component grounded='yes'), or the whole assembly floats")


def joint_limit(joint_name, min_angle_deg=None, max_angle_deg=None,
                min_travel_mm=None, max_travel_mm=None):
    """Bound how far a revolute or slider joint may move."""
    m = model.meta()
    record = find_joint(joint_name, m)
    if record is None:
        raise KernelError(
            f"no joint named {joint_name!r}. The joints are "
            f"{[j['name'] for j in m['joints']] or 'none yet'}")
    angles = (min_angle_deg, max_angle_deg)
    travels = (min_travel_mm, max_travel_mm)
    has_angle = any(v is not None for v in angles)
    has_travel = any(v is not None for v in travels)
    if has_angle and has_travel:
        raise KernelError(
            "give angles for a revolute joint OR travel for a slider, not "
            "both")
    if not has_angle and not has_travel:
        raise KernelError(
            "no limit was given: state min/max_angle_deg for a revolute "
            "joint or min/max_travel_mm for a slider")
    if has_angle and record["motion"] != "revolute":
        raise KernelError(
            f"{joint_name!r} is a {record['motion']} joint, not a revolute "
            f"one, so it has no angle to bound")
    if has_travel and record["motion"] != "slider":
        raise KernelError(
            f"{joint_name!r} is a {record['motion']} joint, not a slider, so "
            f"it has no travel to bound")
    low, high = angles if has_angle else travels
    if low is not None and high is not None and low > high:
        raise KernelError(
            f"the lower limit {low:g} is above the upper limit {high:g}")
    record["min"] = None if low is None else float(low)
    record["max"] = None if high is None else float(high)
    model.set_meta(m)
    back = find_joint(joint_name)
    if back["min"] != record["min"] or back["max"] != record["max"]:
        raise KernelError(f"the limit on {joint_name!r} did not take")
    unit = "deg" if has_angle else "mm"
    print(f"joint {joint_name!r} is bounded "
          f"{'-inf' if low is None else f'{low:g}'} .. "
          f"{'+inf' if high is None else f'{high:g}'} {unit}; "
          f"{record['part_one']!r} is the part that moves")
    model.log("JointLimitFeature", base="JointLimit", joint=joint_name)


# ── kinematics ──────────────────────────────────────────────────────────────

def _motion(record, value):
    """The rigid transform a joint applies at *value* (deg, or mm)."""
    axis = V(*AXES[record["axis"]])
    origin = V(*record["origin"])
    if record["motion"] in ("revolute", "cylindrical"):
        return App.Placement(V(0, 0, 0), App.Rotation(axis, float(value)),
                             origin)
    if record["motion"] == "slider":
        return App.Placement(axis * float(value), App.Rotation())
    return App.Placement()


def linked_values(values, m=None):
    """Every joint's value, given the ones that are driven.

    A link says value_two = ratio x value_one, where the ratio is
    value_two / value_one as stated, negated when the link is reversed. It
    carries motion both ways: drive either joint and the other follows.
    """
    m = m or model.meta()
    known = {k: float(v) for k, v in values.items()}
    progress = True
    while progress:
        progress = False
        for link in m["links"]:
            if link.get("is_suppressed"):
                continue
            one, two = link["joint_one"], link["joint_two"]
            ratio = (float(link["value_two"]) / float(link["value_one"])
                     * (-1.0 if link.get("is_reversed") else 1.0))
            if one in known and two not in known:
                known[two], progress = known[one] * ratio, True
            elif two in known and one not in known:
                known[one], progress = known[two] / ratio, True
    return {j["name"]: known.get(j["name"], 0.0) for j in m["joints"]}


def pose_state(values=None, clamp=False):
    """What a pose IS, computed and applied to nothing.

    Returns (wanted, motions, bases): every joint's value, and for each part
    the motion its joints give it (the chain of its joints from the grounded
    part down, in world coordinates as built) and the placement it was filed
    with. A part's placement in the pose is `motions[part] * bases[part]`.
    `pose` applies it to the document; the simulation queries
    (`mechanics.py`) read it and touch nothing, so the two cannot disagree.
    """
    m = model.meta()
    wanted = linked_values(values or {}, m)
    if clamp:
        for record in m["joints"]:
            v = wanted[record["name"]]
            if record["min"] is not None:
                v = max(v, record["min"])
            if record["max"] is not None:
                v = min(v, record["max"])
            wanted[record["name"]] = v
    rest = m.get("rest", {})
    moved = {}                      # part -> the motion applied to it

    def motion_of(name, trail=()):
        if name in moved:
            return moved[name]
        if name in trail:
            raise KernelError(
                f"the joints form a loop through {name!r}; a pose can only "
                f"be computed for a tree of parts")
        transform = App.Placement()
        for record in m["joints"]:
            if record["part_one"] != name or record.get("is_suppressed") \
                    or record.get("loop"):
                continue          # a loop's closing joint is not in the tree
            parent = motion_of(record["part_two"], trail + (name,))
            transform = parent.multiply(_motion(record, wanted[record["name"]]))
            break
        moved[name] = transform
        return transform

    motions, bases = {}, {}
    for part in model.parts():
        bases[part.Label] = _placement_from(rest[part.Label]) \
            if part.Label in rest else App.Placement()
        motions[part.Label] = motion_of(part.Label)
    return wanted, motions, bases


def pose(values=None, clamp=False):
    """Put the assembly in the pose *values* ({joint: deg or mm}) describes.

    With no values, the rest pose. Returns the value each joint ended at.
    """
    wanted, motions, bases = pose_state(values, clamp)
    m = model.meta()
    for part in model.parts():
        part.Placement = motions[part.Label].multiply(bases[part.Label])
    for record in m["joints"]:
        record["value"] = wanted[record["name"]]
    model.set_meta(m)
    return wanted


def part_shape(name):
    """Every body of a part, in world coordinates, as one shape."""
    shapes = [model.shape_of(o) for o in members(get_part(name))]
    if not shapes:
        raise KernelError(f"part {name!r} holds no bodies")
    return shapes[0] if len(shapes) == 1 else Part.makeCompound(shapes)


def overlap_mm3(one, two):
    """The volume two shapes share. 0 means they do not collide."""
    try:
        return max(0.0, one.common(two).Volume)
    except Exception:
        return 0.0


def swept_check(joint_name, values, against=None):
    """Drive a joint through *values* and report what each pose collides
    with. Returns [(value, {other part: shared mm3})], and leaves the
    assembly at rest."""
    record = find_joint(joint_name)
    if record is None:
        raise KernelError(f"no joint named {joint_name!r}")
    mover = record["part_one"]
    others = against or [p for p in part_names() if p != mover]
    out = []
    try:
        for value in values:
            pose({joint_name: value})
            shape = part_shape(mover)
            hits = {}
            for other in others:
                shared = overlap_mm3(shape, part_shape(other))
                if shared > 1e-3:
                    hits[other] = round(shared, 3)
            out.append((value, hits))
    finally:
        pose({})
    return out


# ── the printed joins ───────────────────────────────────────────────────────

def pin_socket(pin_body, socket_body, center_x_mm, center_y_mm, base_z_mm,
               pin_dia_mm, pin_length_mm, clearance_mm=0.2):
    """A locating pin on one body and the matching socket in another."""
    if pin_body == socket_body:
        raise KernelError(
            "the pin and the socket are the same body, so this would bore a "
            "hole straight back into the pin it just made. A join relates "
            "two parts")
    lower, upper = model.get_body(pin_body), model.get_body(socket_body)
    clear = float(clearance_mm)
    if clear < 0.05:
        raise KernelError(
            f"a {clear} mm clearance is below anything an FDM printer "
            f"resolves — the pin and socket would be the same size, which "
            f"does not assemble. ASSEMBLY_FIT: 0.1 press, 0.2 slip, 0.35 free")
    if clear > 1.0:
        raise KernelError(
            f"a {clear} mm clearance per side is {2 * clear} mm of slop "
            f"across the joint — a locating pin that loose locates nothing. "
            f"ASSEMBLY_FIT: 0.1 press, 0.2 slip, 0.35 free")
    pin_r = pin_dia_mm / 2.0
    sock_r = pin_r + clear
    depth = pin_length_mm + 0.5                 # relief past the pin's tip
    pin_shape, sock_shape = model.shape_of(lower), model.shape_of(upper)
    sock_box = model.bbox(sock_shape)
    if depth >= sock_box.ZLength:
        raise KernelError(
            f"the socket needs {depth:.2f} mm of depth and {socket_body!r} "
            f"is only {sock_box.ZLength:.2f} mm tall, so it would bore "
            f"straight through and out the top. Shorten pin_length_mm")
    centre = V(center_x_mm, center_y_mm, 0)
    # The pin starts a millimetre inside its part, so the two share material
    # and fuse; what it adds is still the length that stands proud.
    pin = Part.makeCylinder(pin_r, pin_length_mm + 1.0,
                            centre + V(0, 0, base_z_mm - 1.0))
    joined = helpers.one_solid(pin_shape.fuse(pin))
    pin_gain = joined.Volume - pin_shape.Volume
    pin_want = math.pi * pin_r * pin_r * pin_length_mm
    bore = Part.makeCylinder(sock_r, depth,
                             centre + V(0, 0, sock_box.ZMin))
    cut = helpers.one_solid(sock_shape.cut(bore))
    sock_loss = sock_shape.Volume - cut.Volume
    sock_want = math.pi * sock_r * sock_r * depth
    g0, g1 = model.genus(sock_shape), model.genus(cut)
    print(f"pin Ø{pin_dia_mm} x {pin_length_mm} on {pin_body}: "
          f"+{pin_gain:.1f} mm3 (expected +{pin_want:.1f})")
    print(f"socket Ø{2 * sock_r:.2f} x {depth:.2f} deep in {socket_body}: "
          f"-{sock_loss:.1f} mm3 (expected -{sock_want:.1f}); clearance "
          f"{clear} mm per side; socket holes {g0} -> {g1}")
    if not joined.isValid() or len(joined.Solids) != 1:
        raise KernelError(
            f"the pin landed clear of {pin_body!r} and is a loose peg "
            f"floating beside it. base_z_mm {base_z_mm} is not a face of "
            f"that part, or ({center_x_mm}, {center_y_mm}) is off the edge "
            f"of it")
    if pin_gain < 0.5 * pin_want:
        raise KernelError(
            f"the pin added only {pin_gain:.1f} mm3 of an expected "
            f"{pin_want:.1f} — it is not standing proud of {pin_body!r}. "
            f"base_z_mm {base_z_mm} is below that part's top face")
    if sock_loss < 0.5 * sock_want:
        raise KernelError(
            f"the socket removed only {sock_loss:.1f} mm3 of an expected "
            f"{sock_want:.1f} — it is boring mostly air. ({center_x_mm}, "
            f"{center_y_mm}) is not over solid material on {socket_body!r}")
    if not cut.isValid() or len(cut.Solids) != 1:
        raise KernelError(
            f"the socket cut {socket_body!r} into pieces")
    if isinstance(g0, int) and isinstance(g1, int) and g1 > g0:
        raise KernelError(
            f"the socket opened a hole clean through {socket_body!r} "
            f"({g0} -> {g1}) — it is a blind pocket, not a bore. Shorten "
            f"pin_length_mm")
    model.set_shape(lower, joined)
    model.set_shape(upper, cut)
    model.log("PinSocketFeature", base="PinSocket", pin=pin_body,
              socket=socket_body)


def hinge(base_body, lid_body, edge, pin_dia_mm, knuckles=5, span_mm=0.0,
          clearance_mm=0.35, gap_mm=0.4, wall_mm=2.0, pin_name="HingePin"):
    """A pin hinge between two bodies: knuckles, one bore, a free pin."""
    if base_body == lid_body:
        raise KernelError(
            f"the base and the lid are both {base_body!r} — a hinge joins "
            f"TWO parts")
    base_obj, lid_obj = model.get_body(base_body), model.get_body(lid_body)
    if model.find_body(pin_name) is not None:
        raise KernelError(
            f"a body named {pin_name!r} already exists — give the pin a name "
            f"of its own")
    pin_d, c, gap, wall = (float(pin_dia_mm), float(clearance_mm),
                           float(gap_mm), float(wall_mm))
    n = knuckles
    if n != int(n) or n < 3 or int(n) % 2 == 0:
        raise KernelError(
            f"knuckles must be an ODD whole number, at least 3 — the base "
            f"takes both ends, so the parts alternate 3 : 2 or 4 : 3; got {n}")
    n = int(n)
    bore = pin_d + 2.0 * c
    r = bore                                  # a boss: OD is twice its bore
    e = wall / 2.0
    base, lid = model.shape_of(base_obj), model.shape_of(lid_obj)

    def box(shape):
        b = model.bbox(shape)
        return (b.XMin, b.YMin, b.ZMin), (b.XMax, b.YMax, b.ZMax)

    b_lo, b_hi = box(base)
    l_lo, l_hi = box(lid)
    z_p = b_hi[2]
    if l_hi[2] <= z_p + 0.01 or l_lo[2] < (b_lo[2] + z_p) / 2.0:
        raise KernelError(
            f"{lid_body!r} does not stand ON {base_body!r}: the base's top "
            f"is at z={z_p:.1f} and the lid spans z {l_lo[2]:.1f}.."
            f"{l_hi[2]:.1f}. Build the lid on the base (extrude_rectangle's "
            f"base_z_mm at the base's height) — the hinge line is the base's "
            f"top edge")
    along = 0 if edge in ("min_y", "max_y") else 1
    perp = 1 - along
    s = -1.0 if edge.startswith("min") else 1.0
    face = (b_lo if s < 0 else b_hi)[perp]
    lid_face = (l_lo if s < 0 else l_hi)[perp]
    if abs(lid_face - face) > 1.0:
        raise KernelError(
            f"the parts are not flush on the {edge} side: {base_body!r}'s "
            f"face is at {face:.1f} and {lid_body!r}'s at {lid_face:.1f}. A "
            f"hinge runs along a side both parts share")
    a0, a1 = max(b_lo[along], l_lo[along]), min(b_hi[along], l_hi[along])
    shared = a1 - a0
    span = float(span_mm) if span_mm > 0 else 0.8 * shared
    if span > shared + 1e-6:
        raise KernelError(
            f"a {span:.1f} mm hinge does not fit the {shared:.1f} mm the two "
            f"parts share along that side")
    k_len = (span - (n - 1) * gap) / n
    if k_len < max(3.0, pin_d):
        raise KernelError(
            f"{n} knuckles in {span:.1f} mm are {k_len:.1f} mm long each — "
            f"shorter than the pin is thick. Ask for fewer knuckles or a "
            f"longer span")
    start = (a0 + a1) / 2.0 - span / 2.0
    axis_p = face + s * (r + gap)
    h_base = min(r, z_p - b_lo[2])
    h_lid = min(r, l_hi[2] - z_p)
    direction = V(1, 0, 0) if along == 0 else V(0, 1, 0)

    def world(a, p, z):
        v = [0.0, 0.0, 0.0]
        v[along], v[perp], v[2] = a, p, z
        return V(*v)

    def knuckle(a, z_lo, z_hi):
        """One knuckle and its leaf, *k_len* long, starting at *a*."""
        barrel = Part.makeCylinder(r, k_len, world(a, axis_p, z_p), direction)
        p0, p1 = axis_p, face - s * e
        corners = [world(a, p0, z_lo), world(a, p1, z_lo),
                   world(a, p1, z_hi), world(a, p0, z_hi)]
        leaf = Part.Face(Part.makePolygon(corners + [corners[0]])).extrude(
            direction * k_len)
        return barrel.fuse(leaf)

    def union_area(h):
        shared_ = ((h / 2.0) * math.sqrt(max(r * r - h * h, 0.0))
                   + (r * r / 2.0) * math.asin(min(h / r, 1.0)))
        return math.pi * r * r + (r + gap + e) * h - shared_

    g_base0, g_lid0 = model.genus(base), model.genus(lid)
    count = {"base": 0, "lid": 0}
    for i in range(n):
        key = "base" if i % 2 == 0 else "lid"
        a = start + i * (k_len + gap)
        z_lo, z_hi = ((z_p - h_base, z_p) if key == "base"
                      else (z_p, z_p + h_lid))
        owner = base if key == "base" else lid
        before = owner.Volume
        fused = helpers.one_solid(owner.fuse(knuckle(a, z_lo, z_hi)))
        if not fused.isValid() or len(fused.Solids) != 1:
            raise KernelError(
                f"knuckle {i + 1} did not fuse to its part. Its leaf sinks "
                f"{e:.1f} mm into the {edge} face — the part is not solid "
                f"there")
        gained = fused.Volume - before
        h = z_hi - z_lo
        top = union_area(h) * k_len
        low = (union_area(h) - e * h) * k_len
        if not low * 0.97 <= gained <= top * 1.01:
            raise KernelError(
                f"knuckle {i + 1} added {gained:.1f} mm3 where a knuckle and "
                f"its leaf are {low:.1f}-{top:.1f} — it did not land where "
                f"the hinge axis is")
        if key == "base":
            base = fused
        else:
            lid = fused
        count[key] += 1
    drill = Part.makeCylinder(bore / 2.0, span + 2.0,
                              world(start - 1.0, axis_p, z_p), direction)
    base, lid = helpers.one_solid(base.cut(drill)), helpers.one_solid(lid.cut(drill))
    for shape, g0, key, name in ((base, g_base0, "base", base_body),
                                 (lid, g_lid0, "lid", lid_body)):
        if not shape.isValid() or len(shape.Solids) != 1:
            raise KernelError(
                f"the bore severed a knuckle from {name!r}")
        g1 = model.genus(shape)
        if g0 is not None and g1 is not None and g1 - g0 != count[key]:
            raise KernelError(
                f"{name!r} gained {g1 - g0} hole(s) through it where its "
                f"{count[key]} bored knuckle(s) should give {count[key]} — "
                f"the bore missed a knuckle or broke into the part")
    pin = Part.makeCylinder(pin_d / 2.0, span, world(start, axis_p, z_p),
                            direction)
    full = math.pi / 4.0 * pin_d * pin_d * span
    if abs(pin.Volume - full) > 0.01 * full:
        raise KernelError(
            f"the pin weighs {pin.Volume:.1f} mm3 where a Ø{pin_d} x "
            f"{span:.1f} pin is {full:.1f}")
    # The pin has to be FREE in its bore, and sharing no volume does not show
    # that: a pin the same size as its bore shares none and still welds when
    # it is printed. The gap is measured.
    for name, shape in ((base_body, base), (lid_body, lid)):
        free = shape.distToShape(pin)[0]
        if free < c - 0.02:
            raise KernelError(
                f"the pin is not free in its bore: it runs {free:.2f} mm "
                f"from {name!r} where {c:g} mm per side was asked for")
    if overlap_mm3(base, lid) > 1e-3:
        raise KernelError(
            f"the hinge left {base_body!r} and {lid_body!r} sharing "
            f"material: a knuckle of one runs into the other")
    model.set_shape(base_obj, base)
    model.set_shape(lid_obj, lid)
    model.add_body(pin_name, pin)
    ax = "x" if along == 0 else "y"
    o = [0.0, 0.0, z_p]
    o[along], o[perp] = start + span / 2.0, axis_p
    opens_positive = (s < 0) if along == 0 else (s > 0)
    m = model.meta()
    m.setdefault("hinges", []).append({
        "base": base_body, "lid": lid_body, "pin": pin_name, "edge": edge,
        "axis": ax, "origin": o, "opens_positive": opens_positive})
    model.set_meta(m)
    model.log("HingeFeature", base="Hinge", base_body=base_body,
              lid_body=lid_body, pin=pin_name)
    print(f"hinge on the {edge} side: {n} knuckles ({count['base']} on "
          f"{base_body}, {count['lid']} on {lid_body}), {k_len:.2f} mm long, "
          f"OD {2 * r:.2f} round a Ø{bore:.2f} bore; pin {pin_name} "
          f"Ø{pin_d:g} x {span:.2f} mm")
    # Said outright, because the first live hinge on this kernel was cut
    # off again one step later: the builder read the taller bounding box as
    # excess height against the plan's envelope and trimmed both parts back
    # to the lid's top, taking the knuckles with it.
    print(f"THE KNUCKLES ARE PART OF BOTH BODIES NOW: they reach z "
          f"{z_p + r:.2f} ({max(0.0, z_p + r - l_hi[2]):.2f} mm above the "
          f"lid's top) and {2 * r + gap:.2f} mm past the {edge} face, so "
          f"each body's bounding box is that much bigger than the box alone. "
          f"That is the hinge, not excess: do NOT trim it back to the "
          f"envelope")
    print(f"HINGE AXIS along {ax} through ({o[0]:.2f}, {o[1]:.2f}, "
          f"{o[2]:.2f}) — state the [joint] revolute there, axis {ax}")
    print(f"THE LID OPENS at {'POSITIVE' if opens_positive else 'NEGATIVE'} "
          f"angles. State the [joint] with the LID's part FIRST and the "
          f"base's SECOND — the first part is the one that moves. Then bound "
          f"it with [joint_limit] "
          f"{'0 to 110' if opens_positive else '-110 to 0'} degrees")
