"""Hand-made run folders for `test_held_sheet`: shapes whose answer to "does it
hold together, and can it be taken apart" is known by hand, built inside `freecadcmd` from plain `Part`
solids, written as `part.step`, `state.json` and `joints.json` in the shapes
`run_output.py` writes. A body marked a library fastener carries the state's
`library` field, as the kernel writes it.

    ATHENA_FIXTURES=<out dir> freecadcmd tests/_held_fixture.py

Nothing here imports Intuition CAD.
"""
import json
import os

import FreeCAD as App
import Part

OUT = os.environ["ATHENA_FIXTURES"]
V = App.Vector
FASTENER = {"id": "iso-4762-m3", "category": "fastener"}
NUT = {"id": "iso-4032-m3", "category": "fastener"}


def box(x, y, z, at=(0, 0, 0)):
    return Part.makeBox(x, y, z, V(*at))


def cyl(r, h, at, d=(0, 0, 1)):
    return Part.makeCylinder(r, h, V(*at), V(*d))


def screw(x, y, z_head):
    """An M3 cap screw standing on z_head: head above, 10 mm shank below."""
    return cyl(2.75, 3, (x, y, z_head)).fuse(cyl(1.5, 10, (x, y, z_head - 10)))


def plate_and_pocket():
    return box(60, 40, 10).cut(box(20, 12, 6, (20, 14, 4)))


def tabbed_block():
    b = box(20, 12, 6, (20, 14, 4)).fuse(box(30, 12, 2, (15, 14, 10)))
    return b.cut(cyl(1.7, 4, (17.5, 20, 9)))


def lift(shape, dz):
    """A copy of *shape* moved dz along Z (the table is the plane z = 0)."""
    s = shape.copy()
    s.translate(V(0, 0, dz))
    return s


def write(name, bodies, joints=(), grounded=None):
    """*bodies*: (label, shape, part, library-or-None)."""
    folder = os.path.join(OUT, name)
    os.makedirs(folder, exist_ok=True)
    doc = App.newDocument(name)
    objs, state_bodies = [], []
    for label, shape, part, lib in bodies:
        shape = shape.removeSplitter() if hasattr(shape, "removeSplitter") else shape
        if len(shape.Solids) != 1:
            raise RuntimeError(f"{name}/{label} is {len(shape.Solids)} solids")
        o = doc.addObject("Part::Feature", label)
        o.Shape = shape
        objs.append(o)
        b = shape.optimalBoundingBox()
        row = {"name": label, "component": part,
               "volume_cm3": round(shape.Volume / 1000.0, 4),
               "bounding_box_mm": {
                   "min": [round(b.XMin, 3), round(b.YMin, 3), round(b.ZMin, 3)],
                   "max": [round(b.XMax, 3), round(b.YMax, 3), round(b.ZMax, 3)]}}
        if lib:
            row["library"] = lib
        state_bodies.append(row)
    Part.export(objs, os.path.join(folder, "part.step"))
    names = []
    for _, _, part, _ in bodies:
        if part not in names:
            names.append(part)
    first = grounded or names[0]
    parts = [{"name": p, "bodies": [b[0] for b in bodies if b[2] == p],
              "body_count": sum(1 for b in bodies if b[2] == p),
              "origin_mm": [0.0, 0.0, 0.0], "is_grounded": p == first}
             for p in names]
    with open(os.path.join(folder, "state.json"), "w") as fh:
        json.dump({"design_name": name, "bodies": state_bodies}, fh, indent=1)
    with open(os.path.join(folder, "joints.json"), "w") as fh:
        json.dump({"joints": list(joints), "parts": parts, "loose_bodies": []}, fh, indent=1)
    App.closeDocument(doc.Name)


def joint(name, moving, fixed, motion="revolute", axis="z", origin=(5, 5, 0)):
    return {"name": name, "motion": motion, "part_one": moving, "part_two": fixed,
            "origin": list(origin), "axis": axis, "value": 0.0, "min": -90.0,
            "max": 90.0, "is_suppressed": False}


write("cradle", [("Plate", plate_and_pocket(), "Base", None),
                 ("Block", box(20, 12, 6, (20, 14, 4)), "Base", None)])
write("screwed", [("Plate", plate_and_pocket(), "Base", None),
                  ("Block", tabbed_block(), "Base", None),
                  ("Screw", screw(17.5, 20, 12), "Base", FASTENER)])
write("hand_screw", [("Plate", plate_and_pocket(), "Base", None),
                     ("Block", tabbed_block(), "Base", None),
                     ("Screw", screw(17.5, 20, 12), "Base", None)])

A = box(50, 10, 4)
write("stacked", [("A", A, "PA", None), ("B", box(50, 10, 4, (0, 0, 4)), "PB", None)],
      [joint("pivot", "PB", "PA")])
pin = box(50, 10, 4, (0, 0, 4)).fuse(cyl(1.9, 6, (5, 5, -2))).fuse(cyl(4, 2, (5, 5, -2)))
write("pinned", [("A", A.cut(cyl(2.0, 4, (5, 5, 0))), "PA", None), ("B", pin, "PB", None)],
      [joint("pivot", "PB", "PA")])
nut = cyl(3.0, 2.4, (5, 5, -2.4)).cut(cyl(1.5, 2.4, (5, 5, -2.4)))
write("bolted", [("A", A.cut(cyl(1.7, 4, (5, 5, 0))), "PA", None),
                 ("B", box(50, 10, 4, (0, 0, 4)).cut(cyl(1.7, 4, (5, 5, 4))), "PB", None),
                 ("Bolt", screw(5, 5, 8), "PB", FASTENER),
                 ("Nut", nut, "PB", NUT)],
      [joint("pivot", "PB", "PA")])
write("bolted_unmarked", [("A", A.cut(cyl(1.7, 4, (5, 5, 0))), "PA", None),
                          ("B", box(50, 10, 4, (0, 0, 4)).cut(cyl(1.7, 4, (5, 5, 4))), "PB", None),
                          ("Bolt", screw(5, 5, 8), "PB", None),
                          ("Nut", nut, "PB", None)],
      [joint("pivot", "PB", "PA")])
carriage = box(20, 20, 20, (40, -5, -5)).cut(box(20, 10.4, 10.4, (40, -0.2, -0.2)))
write("rail", [("Rail", box(100, 10, 10), "Bed", None), ("Carriage", carriage, "Sled", None)],
      [joint("slide", "Sled", "Bed", motion="slider", axis="x", origin=(0, 5, 5))])
write("perched", [("Rail", box(100, 10, 10), "Bed", None),
                  ("Carriage", box(20, 10, 5, (40, 0, 10)), "Sled", None)],
      [joint("slide", "Sled", "Bed", motion="slider", axis="x", origin=(0, 5, 5))])

housing = box(40, 30, 24).cut(box(23, 12.5, 22.5, (8, 8, 0.75)))
write("sealed", [("Housing", housing, "Base", None),
                 ("Servo", box(23, 12.5, 22.5, (8, 8, 0.75)), "Base", None)])
lid = box(40, 30, 3, (0, 0, 24)).cut(cyl(1.7, 3, (4, 15, 24))).cut(cyl(1.7, 3, (36, 15, 24)))
write("lidded", [("Housing", box(40, 30, 24).cut(box(23, 12.5, 24, (8, 8, 1.5))), "Base", None),
                 ("Servo", box(23, 12.5, 22.5, (8, 8, 1.5)), "Base", None),
                 ("Lid", lid, "Base", None),
                 ("Screw0", screw(4, 15, 27), "Base", FASTENER),
                 ("Screw1", screw(36, 15, 27), "Base", FASTENER)])

# The table (z = 0): the cradle above rests on it (Plate's lowest point is 0).
# The same two bodies lifted off it and sunk below it are not held up by it.
write("lifted", [("Plate", lift(plate_and_pocket(), 5), "Base", None),
                 ("Block", lift(box(20, 12, 6, (20, 14, 4)), 5), "Base", None)])
write("sunk", [("Plate", lift(plate_and_pocket(), -5), "Base", None),
               ("Block", lift(box(20, 12, 6, (20, 14, 4)), -5), "Base", None)])
# a hair off the table (0.04 mm: still resting) and 0.2 mm off it (not)
write("hair", [("Plate", lift(plate_and_pocket(), 0.04), "Base", None),
               ("Block", lift(box(20, 12, 6, (20, 14, 4)), 0.04), "Base", None)])
write("hover", [("Plate", lift(plate_and_pocket(), 0.2), "Base", None),
                ("Block", lift(box(20, 12, 6, (20, 14, 4)), 0.2), "Base", None)])
# the joint's MOVING side rests on the table, the fixed link sits on top of it
write("stacked_flip", [("A", box(50, 10, 4, (0, 0, 4)), "PA", None),
                       ("B", box(50, 10, 4), "PB", None)],
      [joint("pivot", "PB", "PA")])
# an insert in a cavity that opens DOWN, flush with the table: held (the table
# is under it), and `apart` still takes it out (down), the table not being a wall
write("cavity_down", [("Housing", box(40, 30, 24).cut(box(23, 12.5, 20, (8, 8, 0))), "Base", None),
                      ("Insert", box(23, 12.5, 20, (8, 8, 0)), "Base", None)])
