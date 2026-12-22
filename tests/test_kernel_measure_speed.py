"""The faster measurements give the SAME answers as the slower ones they
replaced (2026-12-18), on the real kernel.

`measure.py` was made faster by doing less work, never by looking at less:

* a wall ray is crossed with one face at a time, nearest box first, not the
  whole solid at once (`_Faces`), and stops past the nearest crossing;
* a crossing is checked for being material or a corner (`_clean`) only on
  the faces thin enough to reach the answer, thinnest first
  (`_thinnest_clean`), and in the walk only when it would be thinner;
* the face a wall ends on is looked for only among faces whose box is near;
* `interference` keeps what two exact solids share by their BREP hashes;
* `clearance` with one body measures the other bodies nearest box first and
  stops when a box is farther than the fifth nearest body;
* `section` does not slice a body whose box lies on one side of the plane.

Here the old code is written out again (from `git show 6eb6c5fa:kernel/
athena_kernel/measure.py`) and run beside the new on the same solids: a plate
with 40 holes and filleted edges, a hollow sphere, a tapered shelled mug, a
spur-gear-like body of many faces and a body with a slanted face. Every
wall's whole answer, every ray's crossing, every face found, every pair and
every section must be equal, not near.

SKIPS when no kernel is installed.
"""
import json
import os

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_KERNEL_UNFENCED"] = "1"   # the script reaches measure's internals

from _harness import check, report, section

from _kernel_harness import K, SLOW, fresh, ok  # noqa: E402

fresh()
ok("""
import math
plate = Part.makeBox(120, 80, 6)
for i in range(8):
    for j in range(5):
        plate = plate.cut(Part.makeCylinder(2.5 + 0.2 * j, 6, V(10 + 14 * i, 10 + 15 * j, 0)))
plate = plate.makeFillet(1.0, [e for e in plate.Edges if abs(e.Length - 120) < 1e-6])
add_body('Plate', plate)
add_body('Ball', Part.makeSphere(10, V(200, 0, 0)).cut(Part.makeSphere(7, V(200, 0, 0))))
gear = Part.makeCylinder(20, 8, V(0, 150, 0))
for k in range(24):
    a = 2 * math.pi * k / 24
    gear = gear.cut(Part.makeCylinder(2.2, 8, V(20 * math.cos(a), 150 + 20 * math.sin(a), 0)))
gear = gear.cut(Part.makeCylinder(4, 8, V(0, 150, 0)))
add_body('Gear', gear)
wedge = Part.makeBox(30, 20, 10, V(60, 150, 0)).cut(
    Part.makeBox(40, 40, 20, V(55, 145, 6)).rotate(V(60, 150, 6), V(0, 1, 0), -15))
add_body('Wedge', wedge)
sieve = Part.makeBox(70, 70, 2, V(0, 300, 0))
for i in range(6):
    for j in range(6):
        sieve = sieve.cut(Part.makeBox(6, 6, 2, V(4 + 11 * i, 304 + 11 * j, 0)))
add_body('Sieve', sieve)
add_body('Pin', Part.makeCylinder(3, 20, V(10, 10, -5)))
add_body('Far', Part.makeBox(5, 5, 5, V(400, 400, 400)))
""")
ok("ops.revolve_outline(body_name='Mug', stations_mm='36,0; 39.25,47.5; 42.5,95')")
ok("ops.shell_body(body_name='Mug', wall_mm=3.5, open_face='top')")

# The old functions, word for word but for their names (they took the faces
# beside a ray as Face objects, and crossed the whole solid).
OLD = '''
import math, time
import Part
from athena_kernel import measure as M, model

def old_cast(shape, p, d, length, beside=()):
    start = p + d * M.RAY_START_MM
    try:
        crossings = shape.section(Part.makeLine(start, p + d * length))
    except Exception:
        return None
    best = None
    for vertex in crossings.Vertexes:
        t = (vertex.Point - p).dot(d)
        if t >= M.RAY_START_MM * 0.999 and (best is None or t < best[0]):
            best = (t, vertex.Point)
    if best is None:
        return None
    if not shape.isInside(p + d * (best[0] * 0.5), 1e-7, False):
        return None
    exit_point = Part.Vertex(best[1])
    for face in beside:
        try:
            if face.distToShape(exit_point)[0] <= 1e-4:
                return None
        except Exception:
            continue
    return best

def old_walk_down(shape, face, start, length, deadline, beside=()):
    u0, u1, v0, v1 = face.ParameterRange
    (u, v), best = start[0], start[1]
    su, sv = (u1 - u0) / 8.0, (v1 - v0) / 8.0
    for _ in range(12):
        moved = False
        for du, dv in ((1, 0), (-1, 0), (0, 1), (0, -1),
                       (1, 1), (1, -1), (-1, 1), (-1, -1)):
            ray = M._inward(face, u + du * su, v + dv * sv)
            if ray is None:
                continue
            hit = old_cast(shape, ray[0], ray[1], length, beside)
            if hit is not None and hit[0] < best[0] - 1e-9:
                (u, v), best, moved = (u + du * su, v + dv * sv), hit, True
                break
        if not moved:
            su, sv = su / 2.0, sv / 2.0
    return (u, v), best

def old_face_at(shape, point, tolerance=1e-3):
    vertex = Part.Vertex(point)
    best = None
    for index, face in enumerate(shape.Faces):
        try:
            d = face.distToShape(vertex)[0]
        except Exception:
            continue
        if d <= tolerance and (best is None or d < best[0]):
            best = (d, index)
    return None if best is None else best[1]

def old_wall_of(name, region):
    shape = model.shape_of(name)
    faces = shape.Faces
    b = model.bbox(shape)
    length = math.dist((b.XMin, b.YMin, b.ZMin), (b.XMax, b.YMax, b.ZMax))
    k = 7
    while k > 2 and len(faces) * (k * k + 1) > M.WALL_RAYS:
        k = {7: 5, 5: 3, 3: 2}[k]
    neighbours = M._beside(shape)
    near = {i: [faces[j] for j in sorted(js)] for i, js in neighbours.items()}
    best_per_face = {}
    cast = 0
    for index, face in enumerate(faces):
        for u, v in M._samples(face, k):
            ray = M._inward(face, u, v)
            if ray is None or not M._within(region, ray[0]):
                continue
            hit = old_cast(shape, ray[0], ray[1], length, near[index])
            cast += 1
            if hit is None:
                continue
            kept = best_per_face.get(index)
            if kept is None or hit[0] < kept[1][0]:
                best_per_face[index] = ((u, v), hit)
    ranked = sorted(best_per_face.items(), key=lambda kv: kv[1][1][0])[:8]
    for index, start in ranked:
        best_per_face[index] = old_walk_down(shape, faces[index], start, length,
                                             1e18, near[index])
    places = {}
    for index, ((u, v), (t, q)) in best_per_face.items():
        p = faces[index].valueAt(u, v)
        if not M._within(region, p):
            continue
        other = old_face_at(shape, q) if index in dict(ranked) else None
        key = frozenset((index, other)) if other is not None else (index,)
        if key not in places or t < places[key]["thickness_mm"]:
            places[key] = {
                "thickness_mm": M._r(t), "at_mm": M._pt((p + q) * 0.5),
                "from_mm": M._pt(p), "to_mm": M._pt(q),
                "face": index, "face_kind": M._face_kind(faces[index]),
                "through_to_face": other}
    ordered = sorted(places.values(), key=lambda e: e["thickness_mm"])
    return {"body": name, "faces": len(faces), "rays_cast": cast,
            "sampled": True, "complete": True,
            "thinnest": ordered[:5],
            "min_mm": ordered[0]["thickness_mm"] if ordered else None,
            "at_mm": ordered[0]["at_mm"] if ordered else None}
'''

# ═════════════════════════════════════════════════════════════════════════════
section("A wall ray crosses the same faces at the same points")

reply = ok(OLD + '''
import json
out = {}
for name in ("Plate", "Ball", "Gear", "Wedge", "Mug"):
    shape = model.shape_of(name)
    faces = shape.Faces
    boxed = M._Faces(shape)
    near = {i: sorted(js) for i, js in M._beside(shape).items()}
    b = model.bbox(shape)
    length = math.dist((b.XMin, b.YMin, b.ZMin), (b.XMax, b.YMax, b.ZMax))
    same = differ = hits = 0
    first = None
    for index, face in enumerate(faces):
        for u, v in M._samples(face, 3):
            ray = M._inward(face, u, v)
            if ray is None:
                continue
            old = old_cast(shape, ray[0], ray[1], length, [faces[j] for j in near[index]])
            new = M._cast(shape, ray[0], ray[1], length, near[index], boxed)
            if (old is None) == (new is None) and (old is None or (
                    old[0] == new[0] and old[1] == new[1])):
                same += 1
                hits += old is not None
            else:
                differ += 1
                first = first or [index, u, v, old and old[0], new and new[0]]
            # a crossing that cannot beat the old one is not checked
            if old is not None:
                beaten = M._cast(shape, ray[0], ray[1], length, near[index], boxed, beat=old[0])
                if beaten is not None:
                    differ += 1
                    first = first or ["beat", index]
    faced = all(old_face_at(shape, q) == M._face_at(shape, q, faces=boxed)
                for q in [v.Point for v in shape.Vertexes][:60]
                + [f.CenterOfMass for f in faces][:60])
    out[name] = {"faces": len(faces), "same": same, "differ": differ,
                 "hits": hits, "first": first, "face_at": faced}
print(json.dumps(out))
''')
rays = json.loads(reply["stdout"].strip().splitlines()[-1]) if reply["status"] == "success" else {}
for name, got in rays.items():
    check(f"{name} ({got['faces']} faces): every ray's crossing is the same, to the last bit "
          f"({got['same']} rays, {got['hits']} crossing)",
          got["differ"] == 0 and got["same"] >= 15 and got["hits"] >= 10, got)
    check("  ...and the face a point lies on is the same face", got["face_at"], got)
check("the five solids were all compared", len(rays) == 5, reply.get("error"))

# ═════════════════════════════════════════════════════════════════════════════
section("A wall's whole answer is the same")

# the old code beside the new: minutes on a slow machine
reply = ok(timeout=600, script=OLD + '''
import json, time
out = {}
for name in ("Plate", "Ball", "Gear", "Wedge", "Mug", "Sieve"):
    t = time.monotonic()
    old = old_wall_of(name, None)
    t_old = time.monotonic() - t
    t = time.monotonic()
    new = M._wall_of(name, None, time.monotonic() + 600)
    t_new = time.monotonic() - t
    out[name] = {"same": json.dumps(old, sort_keys=True) == json.dumps(new, sort_keys=True),
                 "old": old["min_mm"], "new": new["min_mm"],
                 "old_s": round(t_old, 2), "new_s": round(t_new, 2)}
region = [0, 0, 0, 60, 40, 6]
out["Plate in a region"] = {
    "same": json.dumps(old_wall_of("Plate", region), sort_keys=True)
    == json.dumps(M._wall_of("Plate", region, time.monotonic() + 600), sort_keys=True)}
print(json.dumps(out))
''')
walls = json.loads(reply["stdout"].strip().splitlines()[-1]) if reply["status"] == "success" else {}
for name, got in walls.items():
    check(f"{name}: the same thinnest places, faces, points and ray count as before"
          + (f" ({got['new']} mm; {got['old_s']} s before, {got['new_s']} s now)"
             if "old_s" in got else ""), got["same"], got)
check("all seven were compared", len(walls) == 7, reply.get("error"))
check("the plate of 40 holes reads a wall under its 6 mm thickness, not zero and not nothing",
      walls.get("Plate", {}).get("new") and 0.5 < walls["Plate"]["new"] < 6,
      walls.get("Plate"))

# ═════════════════════════════════════════════════════════════════════════════
section("Clearance, interference and section: the same answers")

reply = ok('''
import json
import FreeCAD as App
from athena_kernel import measure as M, model

def old_neighbours(name, limit=5):
    mine = M.target(name)
    found = []
    for obj in model.bodies():
        if obj.Label == name:
            continue
        found.append((M._nearest(mine, M.target(obj.Label))[0], obj.Label))
    found.sort()
    return found[:limit]

out = {"neighbours": all(old_neighbours(n) == M._neighbours(n) for n in
                         ("Plate", "Pin", "Far", "Wedge", "Ball", "Mug"))}
first = M.interference()
M._SHARED.clear()
again = M.interference()
out["interference"] = json.dumps(first, sort_keys=True) == json.dumps(again, sort_keys=True)
out["pairs"] = [(p["a"], p["b"]) for p in first["pairs"]]
out["kept"] = len(M._SHARED)
cut = M.section("z=3")
whole = []
for name in [o.Label for o in model.bodies()]:
    wires = model.shape_of(name).slice(App.Vector(0, 0, 1), 3.0)
    whole.append((name, bool(wires)))
out["section"] = [(e["body"], e["cuts"]) for e in cut["sections"]] == whole
out["far_uncut"] = next(e for e in cut["sections"] if e["body"] == "Far")["area_mm2"] == 0.0
print(json.dumps(out))
''')
other = json.loads(reply["stdout"].strip().splitlines()[-1]) if reply["status"] == "success" else {}
check("clearance's nearest five bodies are the same five, in the same order, at the same gaps",
      other.get("neighbours") is True, other)
check("interference answers the same with what two bodies share kept as without",
      other.get("interference") is True and other.get("kept", 0) >= 1, other)
check("  ...and finds the pin through the plate", ["Plate", "Pin"] in other.get("pairs", []), other)
check("section cuts exactly the bodies a slice of every body cuts, and gives the far box 0",
      other.get("section") is True and other.get("far_uncut") is True, other)

K.stop()
for took, script in SLOW:
    print(f"SLOW  {took:6.1f}s  {script[:60]}")
raise SystemExit(report(min_checks=14))
