"""A design as a multibody model: the export the dynamics engine reads
(`SIMULATION_DYNAMICS.md` section 3.2).

READ-ONLY, like every query in `mechanics.py`: the design's bodies are copied
and posed AS BUILT (every joint at 0) through `mechanics.Scene`, and nothing in
the document changes (no transaction, log entry or history step). What it
writes is a folder of its own, outside the design.

    export(masses=None, extra=None)  ->  {parts, bodies, joints, links, ...}

EACH PART IS ONE RIGID BODY. Its mass, centre of mass and inertia tensor come
from the EXACT solids: each solid's `MatrixOfInertia` (FreeCAD gives it about
the solid's own centre of mass, in world axes, per unit density, in mm^5) is
scaled to the body's mass and carried to the part's centre by the parallel-axis
rule. Which bodies weigh what follows `mechanics.mass_model`, so the masses and
centres agree with `simulate("mass")` exactly: a made body is its volume times
its material's density, a bought body what its maker says, a stated mass wins,
and a body with no mass is MISSING (named, never zero) and makes the model
INCOMPLETE. A stated mass is spread uniformly over its solid, which the answer
says. A body in no part is held fixed in space with the table.

JOINTS are `mechanics.joint_records`: the part named first moves, positive is
right-handed about the axis as stated (or toward +axis for a slider), as the
kernel's pose defines it. A rigid joint (and a mount) welds its parts. A part
that nothing moves (never the moving side of a joint) is a BASE: it stands
free on the table when its tree's lowest point is within `TABLE_MM` of z = 0
(the `held` rule), else it is fixed in space; the caller may say otherwise.

GEAR LINKS are couplings between two joints at the stated ratio, never teeth in
contact: whether the teeth mesh stays the sweep's question.

COLLISION SHAPES: each body's tessellation (`DEFLECTION_MM`) is written to the
folder; the engine process makes the convex hull, or a convex decomposition of
a concave body, and keeps it beside the mesh. The table is the plane z = 0.

THE FOLDER is kept by a hash of every body's exact BREP, its part, its stamps,
and the joint records, links, grounded parts and rest placements: the design
state. A second export of an unchanged design reuses its meshes and hulls.
Units in the export: mm, g, g*mm^2, degrees.
"""
import hashlib
import json
import os
import tempfile

from . import model, solid_props
from .mesh import colours

#: Chord deflection of the collision meshes, mm. A hull built on it lies on
#: or inside the true surface by at most this much.
DEFLECTION_MM = 0.1
#: A base whose tree's lowest point is this close to z = 0 (above or below)
#: stands on the table, as `held` reads it.
TABLE_MM = 0.05
#: Folder format; a change here makes every kept export stale.
FORMAT = 2


def cache_root():
    """Where exports are kept: `ATHENA_DYN_CACHE`, else beside the kernel's
    own settings (`FREECAD_USER_HOME`), else the system's temp folder."""
    named = os.environ.get("ATHENA_DYN_CACHE", "").strip()
    if named:
        return named
    home = os.environ.get("FREECAD_USER_HOME", "").strip()
    if home:
        return os.path.join(home, "dynamics")
    return os.path.join(tempfile.gettempdir(), "athena-dynamics")


def _stamp(obj, key):
    value = model.stamp_of(obj, key)
    return json.dumps(value, sort_keys=True, default=str) if value is not None else ""


def design_hash(scene):
    """A hash of the design state the model depends on."""
    h = hashlib.sha256(f"dyn-export-{FORMAT}".encode())
    for obj in sorted(scene.bodies, key=lambda o: o.Label):
        h.update(obj.Label.encode())
        h.update(str(scene.part[obj.Label]).encode())
        for key in ("material", "library", "kind", "look"):
            h.update(_stamp(obj, key).encode())
        shape = scene.work[obj.Label]
        h.update(shape.exportBrepToString().encode())
        p = obj.Placement
        h.update(repr((tuple(p.Base), tuple(p.Rotation.Q))).encode())
    meta = scene.meta
    for key in ("joints", "links", "grounded", "rest"):
        h.update(json.dumps(meta.get(key), sort_keys=True, default=str).encode())
    return h.hexdigest()


# ── inertia ─────────────────────────────────────────────────────────────────

def _shift(inertia, mass, d):
    """*inertia* (about a centre) moved to a point *d* away from it:
    I + m (|d|^2 E - d d^T)."""
    dd = d[0] * d[0] + d[1] * d[1] + d[2] * d[2]
    out = [row[:] for row in inertia]
    for i in range(3):
        for j in range(3):
            out[i][j] += mass * ((dd if i == j else 0.0) - d[i] * d[j])
    return out


def _add(a, b):
    return [[a[i][j] + b[i][j] for j in range(3)] for i in range(3)]


ZERO = [[0.0] * 3 for _ in range(3)]


def body_inertia(shape, mass_g, com):
    """The inertia tensor (g*mm^2, about *com*, world axes) of *shape* with
    *mass_g* spread uniformly over its solids, from each solid's own
    (`solid_props.of`). None when the shape has no volume."""
    solids = [solid_props.of(s) for s in shape.Solids if s.Volume > 0]
    volume = sum(s["volume"] for s in solids)
    if volume <= 0:
        return None
    rho = mass_g / volume                  # g per mm^3
    total = ZERO
    for s in solids:
        own = [[v * rho for v in row] for row in s["inertia"]]
        total = _add(total, _shift(own, s["volume"] * rho, [a - b for a, b in zip(s["centre"], com)]))
    return total


def combine(items):
    """[(mass_g, com, inertia about com or None)] -> (mass, com, inertia).
    An item with no inertia is a point mass."""
    mass = sum(m for m, _, _ in items)
    if mass <= 0:
        return 0.0, None, None
    com = [sum(m * c[i] for m, c, _ in items) / mass for i in range(3)]
    total = ZERO
    for m, c, inertia in items:
        own = inertia if inertia is not None else ZERO
        total = _add(total, _shift(own, m, (c[0] - com[0], c[1] - com[1],
                                            c[2] - com[2])))
    return mass, com, total


# ── the model ───────────────────────────────────────────────────────────────

def _tree(meta):
    """(live joints, loop joints, {part: the joint that moves it}, bases)."""
    parts = [p.Label for p in model.parts()]
    live = [j for j in meta["joints"] if not j.get("is_suppressed")]
    loops = [j for j in live if j.get("loop")]
    tree = [j for j in live if not j.get("loop")]
    mover = {}
    for j in tree:
        mover.setdefault(j["part_one"], j)     # the pose reads the first too
    bases = [p for p in parts if p not in mover]
    return tree, loops, mover, bases


def _subtree(part, tree):
    below = {}
    for j in tree:
        below.setdefault(j["part_two"], []).append(j["part_one"])
    seen, todo = set(), [part]
    while todo:
        p = todo.pop()
        if p in seen:
            continue
        seen.add(p)
        todo.extend(below.get(p, []))
    return seen


def _write_mesh(shape, path):
    points, triangles = shape.tessellate(DEFLECTION_MM)
    flat = []
    for p in points:
        flat.extend((round(p.x, 6), round(p.y, 6), round(p.z, 6)))
    faces = [i for t in triangles for i in t]
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"v": flat, "f": faces}, fh)
    return len(points), len(triangles)


def export(masses=None, extra=None, folder=None):
    """The design as a multibody model, and the folder its meshes are in."""
    from . import mechanics      # mechanics imports the queries that use this
    scene = mechanics.Scene()
    pose = scene.at({}, limits=False)
    items, missing, shapes = mechanics.mass_model(pose, masses, extra)
    key = design_hash(scene)
    folder = folder or os.path.join(cache_root(), key[:24])
    os.makedirs(os.path.join(folder, "bodies"), exist_ok=True)
    meta = scene.meta
    tree, loops, mover, bases = _tree(meta)

    bodies, by_part, guessed, uniform = {}, {}, [], []
    tints = dict(zip((o.Label for o in scene.bodies), colours(scene.bodies)))
    for index, obj in enumerate(sorted(scene.bodies, key=lambda o: o.Label)):
        name = obj.Label
        mesh_path = os.path.join(folder, "bodies", f"{index:03d}.json")
        shape = shapes[name]
        if not os.path.exists(mesh_path):
            nv, nt = _write_mesh(shape, mesh_path)
        else:
            nv = nt = None
        bb = model.bbox(shape)
        bodies[name] = {"part": scene.part[name], "mesh": mesh_path,
                        "volume_mm3": shape.Volume,
                        "box_mm": [bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax]}
        bodies[name]["colour"] = [round(float(x) / 255, 3) for x in tints[name]]
        if nv is not None:
            bodies[name]["vertices"], bodies[name]["triangles"] = nv, nt
    floating = []
    for i in items:
        if i["mass_g"] is None:
            continue
        if i.get("tag") == "guess":
            guessed.append(i["name"])
        inertia = None
        if i["kind"] in ("body", "stated"):
            inertia = body_inertia(shapes[i["name"]], i["mass_g"], i["com"])
            if i["kind"] == "stated" or not i.get("density"):
                uniform.append(i["name"])
            group = i["part"] or f"body:{i['name']}"
        elif i.get("body"):
            group = scene.part.get(i["body"]) or f"body:{i['body']}"
        else:
            floating.append(i["name"])      # a mass at a point nothing carries
            continue
        by_part.setdefault(group, []).append(
            {"name": i["name"], "kind": i["kind"], "mass_g": i["mass_g"],
             "com_mm": list(i["com"]), "inertia": inertia, "tag": i.get("tag"),
             "source": i.get("source")})

    parts = []
    for p in model.parts():
        name = p.Label
        members = [b for b, rec in bodies.items() if rec["part"] == name]
        own = by_part.get(name, [])
        mass, com, inertia = combine([(e["mass_g"], e["com_mm"], e["inertia"])
                                      for e in own])
        lost = [b for b in members if b in missing]
        sub = _subtree(name, tree) if name in bases else set()
        entry = {"name": name, "bodies": sorted(members), "mass_g": mass,
                 "com_mm": com, "inertia_g_mm2": inertia,
                 "items": [{k: e[k] for k in ("name", "kind", "mass_g", "tag", "source")}
                           for e in own],
                 "missing": lost, "grounded": name in meta.get("grounded", []),
                 "base": name in bases}
        if name in bases:
            low = min((bodies[b]["box_mm"][2] for b, rec in bodies.items()
                       if rec["part"] in sub), default=None)
            entry["subtree"] = sorted(sub)
            entry["lowest_mm"] = low
            entry["on_table"] = low is not None and abs(low) <= TABLE_MM
        parts.append(entry)
    loose = []
    for b, rec in bodies.items():
        if rec["part"] is None:
            mass, com, inertia = combine([(e["mass_g"], e["com_mm"], e["inertia"])
                                          for e in by_part.get(f"body:{b}", [])])
            loose.append({"name": b, "bodies": [b], "mass_g": mass, "com_mm": com, "inertia_g_mm2": inertia})
    joints = []
    for j in tree + loops:
        joints.append({"name": j["name"], "motion": j["motion"],
                       "moving": j["part_one"], "fixed": j["part_two"],
                       "axis": j["axis"], "origin_mm": list(j["origin"]),
                       "min": j.get("min"), "max": j.get("max"),
                       "loop": bool(j.get("loop")),
                       "mount": bool(j.get("mount"))})
    links = []
    for k in meta.get("links", []):
        if k.get("is_suppressed"):
            continue
        ratio = (float(k["value_two"]) / float(k["value_one"])
                 * (-1.0 if k.get("is_reversed") else 1.0))
        links.append({"name": k.get("name"), "driver": k["joint_one"],
                      "driven": k["joint_two"], "ratio": ratio})
    out = {"format": FORMAT, "hash": key, "folder": folder, "units":
           "mm, g, g*mm^2, degrees (a slider in mm)",
           "parts": parts, "loose": loose, "bodies": bodies, "joints": joints,
           "links": links, "table": {"z_mm": 0.0},
           "complete": not missing, "missing": sorted(missing),
           "guessed": sorted(guessed), "uniform": sorted(uniform),
           "floating": floating,
           "deflection_mm": DEFLECTION_MM}
    with open(os.path.join(folder, "model.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh)
    return out


def handle_request(request):
    """The kernel request `dynamics_export`: writes the folder and answers
    the model. Reads the design and changes nothing."""
    answer = export(masses=request.get("masses"), extra=request.get("extra"),
                    folder=request.get("dir") or None)
    return {"status": "success", "stdout": "", "error": None, "state": {},
            "render_updated": False, "export": answer}
