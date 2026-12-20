"""`posed`: where every body is at a pose, and what runs into what there.

The design page (`design_page.py`) asks this while a person drags a joint. It
reads and never writes: the pose is computed on private copies
(`mechanics.Scene`), as `sweep`'s are, and a collision is what `sweep` calls
one: a shared volume above `HIT_MM3` BEYOND what the two parts shared as
built. A pair that already shares volume as built (a screw in its thread, a
press fit) is listed apart, and only growth counts.

The private copies, the meshes and the as-built overlaps are kept between
calls for as long as the design is the same one, so the second pose of a drag
costs only the pairs that moved.
"""
import json
import time

from . import contact, measure, mechanics, mesh, model, structural

#: At most this many overlaps are drawn; every one is listed.
MAX_DRAWN = 12
#: Seconds after which the pairs left are reported as not tested.
POSE_SECONDS = 20.0

_KEPT = {"key": None}


def _scene():
    """The design's copies, made once per design as it stands."""
    bodies = model.bodies()
    meta = json.dumps(model.meta(), sort_keys=True, default=str)
    key = (tuple((o.Label, o.Shape.hashCode(), tuple(o.Shape.Placement.toMatrix().A))
                 for o in bodies), meta)
    if _KEPT.get("key") != key:
        scene = mechanics.Scene()
        _KEPT.clear()
        _KEPT.update(key=key, scene=scene, meshes=contact.Meshes(), base={},
                     # held so that no other shape can take a kept one's hash
                     originals=[o.Shape for o in bodies],
                     now={o.Label: model.shape_of(o).Placement.copy() for o in bodies})
    return _KEPT


def _as_built(kept, pair, at):
    """What *pair* shares with every joint at 0, measured once. A `Scene` has one
    set of copies, so they are put back where the pose *at* has them after."""
    if pair not in kept["base"]:
        shapes = kept["scene"].at({}, limits=False).shapes()
        try:
            kept["base"][pair] = mechanics._pair_state(
                shapes, [pair[0]], [pair[1]], False, 0.0, kept["meshes"], None,
                mechanics._Boxes(shapes))[0]
        finally:
            at.shapes()
    return kept["base"][pair]


def posed(pose=None, collisions=True, shapes=False, time_limit_s=POSE_SECONDS):
    """Every part's motion at *pose* ({joint: deg or mm}; linked joints follow)
    and the pairs of bodies in different parts that run into each other there.

    `moves` is {body: 16 numbers, row by row}, taking a point of the body as
    the document now draws it to where the pose puts it. With *shapes* each
    overlap is also returned as triangles, to be drawn."""
    started = time.monotonic()
    limit = min(structural.number(time_limit_s, "time_limit_s", positive=True), 60.0)
    kept = _scene()
    scene = kept["scene"]
    at = scene.at(pose, limits=False)
    past = []
    for name, record in scene.joints.items():
        low, high, v = record.get("min"), record.get("max"), at.wanted[name]
        if (low is not None and v < low - 1e-6) or (high is not None and v > high + 1e-6):
            past.append({"joint": name, "value": mechanics._r(v), "min": low, "max": high})
    placed = at.shapes()
    moves = {}
    for name, shape in placed.items():
        m = shape.Placement.multiply(kept["now"][name].inverse()).toMatrix()
        moves[name] = [round(v, 9) for v in m.A]
    out = {"values": {k: mechanics._r(v, 6) for k, v in at.wanted.items()},
           "moves": moves, "past_limits": past, "collisions": [], "as_built": [],
           "untested": [], "tested": bool(collisions)}
    if collisions:
        names = [o.Label for o in scene.bodies]
        pairs = [(x, y) for i, x in enumerate(names) for y in names[i + 1:]
                 if (scene.part[x] or x) != (scene.part[y] or y)]
        boxes = mechanics._Boxes(placed)
        near = [(x, y) for x, y in pairs if measure._boxes_meet(boxes[x], boxes[y], 0.0)]
        for n, (x, y) in enumerate(near):
            if time.monotonic() - started > limit:
                out["untested"] = [list(p) for p in near[n:]]
                break
            volume = mechanics._pair_state(placed, [x], [y], False, 0.0,
                                           kept["meshes"], None, boxes)[0]
            if volume <= mechanics.HIT_MM3:
                continue
            base = _as_built(kept, (x, y), at)
            row = {"a": x, "b": y, "part_a": scene.part[x], "part_b": scene.part[y],
                   "overlap_mm3": mechanics._r(volume, 3), "as_built_mm3": mechanics._r(base, 3)}
            (out["collisions"] if volume > base + mechanics.HIT_MM3
             else out["as_built"]).append(row)
            if shapes and volume > base + mechanics.HIT_MM3 and len(out["collisions"]) <= MAX_DRAWN:
                row["shape"] = _drawn(placed[x], placed[y])
        out["collisions"].sort(key=lambda r: -r["overlap_mm3"])
    out["seconds"] = round(time.monotonic() - started, 3)
    n = len(out["collisions"])
    out["summary"] = ("collisions not tested" if not collisions else
                      f"{n} pair(s) of bodies run into each other" if n else
                      "nothing runs into anything")
    if out["untested"]:
        out["summary"] += f"; {len(out['untested'])} pair(s) not reached in {limit:g} s"
    return out


def _drawn(one, two):
    """The volume two solids share, as triangles, or None."""
    try:
        shared = one.common(two)
        if not shared.Faces:
            return None
        vertices, normals, triangles, _ = mesh.shape_mesh(shared, 0.05)
    except Exception:
        return None
    return {"vertices": [round(c, 4) for v in vertices for c in v],
            "normals": [round(c, 4) for v in normals for c in v],
            "triangles": [i for t in triangles for i in t]}
