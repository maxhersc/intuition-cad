"""The arithmetic of contact between meshed bodies (`kernel/athena_kernel/fem_contact.py`;
docs/sim/fem-contact.md), tested on any machine: no kernel, gmsh or ccx.

What is pinned:

  * what `contact` may say; a friction or a fit with no source is a guess that is used;
  * the deck: surface-to-surface pairs, a stiffness with a decimal point, friction with its
    sticking slope, weak springs in all three directions, and never ccx's *CLEARANCE (it made
    a ring on a shaft grow about twice too much on meshes that do not match);
  * a fit moves the slave face's nodes along their normals and no others;
  * pressure and shear are read off the stress along the face's own normal;
  * a pair ccx prints as area 0 and NaN is an open pair that carries nothing;
  * how much of the load was reached is read, so that a part of it is never an answer.
"""
import importlib
import importlib.util
import math
import os
import sys
import tempfile

from _harness import ROOT, check, report, section

_spec = importlib.util.spec_from_file_location(
    "athena_kernel", ROOT / "kernel" / "athena_kernel" / "__init__.py",
    submodule_search_locations=[str(ROOT / "kernel" / "athena_kernel")])
_pkg = importlib.util.module_from_spec(_spec)
sys.modules["athena_kernel"] = _pkg
_spec.loader.exec_module(_pkg)
fem = importlib.import_module("athena_kernel.fem")
fc = importlib.import_module("athena_kernel.fem_contact")
NotMeasured = importlib.import_module("athena_kernel.stress_inputs").NotMeasured

A, B = 'A:faces(at="max z")', 'B:faces(at="min z")'


def said(contact):
    try:
        fc.parse(contact)
    except (ValueError, NotMeasured) as exc:
        return str(exc)
    return ""


section("what `contact` may say")
one = fc.parse({"between": [A, B], "friction": 0.2, "interference_mm": 0.01})[0]
check("one contact need not be in a list; its sides are lists of selectors",
      one["one"] == [A] and one["two"] == [B], one)
check("an interference is a negative clearance, and no source is a guess that is used",
      one["clearance"][0] == -0.01 and one["clearance"][1] == "guess"
      and one["friction"][:2] == (0.2, "guess"), one)
plain = fc.parse([{"between": [A, B], "friction": 0}])[0]
check("no friction, or 0, is frictionless, and no fit is as drawn",
      plain["friction"] is None and plain["clearance"] is None, plain)
check("a sourced gap keeps its source",
      fc.parse([{"between": [A, B], "gap_mm": 0.1, "fit_source": "datasheet: p.2"}])[0]
      ["clearance"][:2] == (0.1, "datasheet"))
for bad, word in (([{"between": [A]}], "two sides"), ([{"between": [A, B], "gap": 1}], "no field 'gap'"),
                  ("A", "between"), ([{"between": [A, B], "gap_mm": 1, "interference_mm": 1}], "give one"),
                  ([{"between": [A, B], "friction": -0.1}], "friction")):
    check(f"{bad!r:.60} is answered in words", word in said(bad), said(bad))

# two tetrahedra, one on the other: the plane z = 0 between them
P = [(0, 0, 0), (2, 0, 0), (0, 2, 0), (0, 0, -2), (0, 0, 2)]


def tet(ids):
    base = len(NODES)
    pts = [P[i] for i in ids]
    NODES.extend(tuple(map(float, p)) for p in pts)
    for a, b in ((0, 1), (1, 2), (2, 0), (3, 0), (3, 2), (3, 1)):
        NODES.append(tuple((p + q) / 2 for p, q in zip(pts[a], pts[b])))
    TETS.append(tuple(range(base, base + 10)))
    return (base, base + 1, base + 2, base + 4, base + 5, base + 6)


NODES, TETS = [], []
low, high = tet((0, 1, 2, 3)), tet((0, 1, 2, 4))
MESH = fem.Mesh(NODES, TETS, [low, high], regions=[1, 2], surfaces=[1, 2])

section("the deck")
c = fc.Contacts([fc.Pair("A on B", [0], [1], 0.3, 500000.0)], [("B", [10, 11], 2.0)])
deck = fem.write_inp(MESH, fem.Boundary(fixed={3}, forces={14: (0, 0, -1.0)}, contacts=c),
                     fem.Material(2e5, 0.3))
lines = deck.splitlines()
after = {k: lines[i + 1] for i, k in enumerate(lines[:-1])}
check("surface to surface, before the step",
      deck.index("TYPE=SURFACE TO SURFACE") < deck.index("*STEP")
      and "NODE TO SURFACE" not in deck and "*CLEARANCE" not in deck)
check("the stiffness has a decimal point", after[
    "*SURFACE BEHAVIOR, PRESSURE-OVERCLOSURE=LINEAR"] == "5.00000000E+05")
check("friction is the coefficient and a sticking slope of a tenth of the stiffness",
      [float(v) for v in after["*FRICTION"].split(",")] == [0.3, 5e4], after["*FRICTION"])
check("each side names its own element's face",
      after["*SURFACE, NAME=CS0, TYPE=ELEMENT"].startswith("1, S")
      and after["*SURFACE, NAME=CM0, TYPE=ELEMENT"].startswith("2, S"))
springs = [line for line in lines if line.startswith("*SPRING")]
check("a floating body's springs stand in all three directions, shared over its nodes",
      len(springs) == 3 and deck.count("1.00000000E+00") == 3, springs)
numbers = [int(line.split(",")[0]) for i, line in enumerate(lines)
           if any(lines[j].startswith("*ELEMENT, TYPE=SPRING1") for j in (i - 1, i - 2))
           and not line.startswith("*")]
check("and every one has an element number of its own, past the solid's",
      len(set(numbers)) == 6 and min(numbers) == 3, numbers)
check("without contact the deck has none of it",
      "CONTACT" not in fem.write_inp(MESH, fem.Boundary(fixed={3}), fem.Material(2e5, 0.3)))

section("a fit, and what is read off a face")
flat = fc.node_normals(MESH, [0])
check("a face's normals point out of its own solid", all(n[2] == 1.0 for n in flat.values()), flat)
moved = fem.Mesh(list(NODES), TETS, [low, high], regions=[1, 2], surfaces=[1, 2])
fc.shift(moved, [0], -0.01)
check("an interference moves the face's six nodes out by it, and nothing else",
      all(math.isclose(moved.nodes[n][2], 0.01) for n in low)
      and all(moved.nodes[n] == NODES[n] for n in range(len(NODES)) if n not in low))
fc.shift(moved, [0], 0.03)
check("a gap moves them in", all(math.isclose(moved.nodes[n][2], -0.02) for n in low))
pull = fc.tractions(MESH, [0], [(1.0, 2.0, -10.0, 9.0, 4.0, 3.0)] * len(NODES))
check("pressure is -n.s.n and shear what is left: 10 and 5 MPa",
      all(math.isclose(p, 10) and math.isclose(q, 5) for p, q in pull.values()), pull)
push, drag = fc.added_up(MESH, [0], pull)
check("added up over the 2 mm2 of the triangle: 20 and 10 N",
      math.isclose(push, 20) and math.isclose(drag, 10), (push, drag))
check("the rim of one triangle is all of it", fc.rim(MESH, [0]) == set(low))
check("the finer side is the slave, of two alike the smaller or the first",
      fc.ordered(MESH, [0], [1]) == ([0], [1]))
turned = [(0.0, 0.0, 0.0)] * 10 + [(0.3, 0.4, 0.2)] * 10
try:
    importlib.import_module("numpy")
    far = fc.slid(MESH, fc.Pair("A on B", [0], [1]), turned, pull)
    check("how far the pressed faces slid is what they moved along each other: 0.5 mm, not up",
          math.isclose(far, 0.5), far)
except ImportError:
    print("SKIP  numpy is not installed here: how far faces slid")
load = fc.spring_loads(c, [(0.0, 0.0, 0.5)] * len(NODES))[0]
check("what the weak springs carry is read back: 2 N/mm by 0.5 mm",
      math.isclose(load[1], 1.0) and math.isclose(load[2][2], -1.0), load)

section("what ccx printed")
ROW = """
 statistics for slave set CS0, master set CM0 and time  0.1000000E+01

   total surface force (fx,fy,fz) and moment about the origin (mx,my,mz)

   -2.919428E+02 -8.263797E-02  9.760838E+02  9.771140E+03 -1.559205E+04  2.920729E+03

   center of gravity and mean normal

    1.313679E+01  1.000440E+01  4.999842E+00 -1.473110E-18  1.040584E-18 -1.000000E+00

   moment about the center of gravity(mx,my,mz)

    5.591826E+00 -1.309776E+03  1.102094E+00

   area,  normal force (+ = tension) and shear force (size)

    %s
"""
got = fc.pair_forces(ROW % "9.728018E+01 -9.760838E+02  2.919428E+02", 2)
check("area, push and friction of a closed pair; None for one not printed",
      got[0][:3] == (97.28018, 976.0838, 291.9428) and got[1] is None, got)
check("an open pair, printed as 0 and NaN, carries nothing",
      fc.pair_forces(ROW % "0.000000E+00           NaN           NaN", 1)[0][:3] == (0.0, 0.0, 0.0))
with tempfile.TemporaryDirectory() as work:
    check("no status file: nothing was reached", fc.reached(work) == 0.0)
    head = "SUMMARY OF JOB INFORMATION\n  STEP INC ATT ITRS TOT TIME STEP TIME INC TIME\n"
    with open(os.path.join(work, "job.sta"), "w", encoding="utf-8") as handle:
        handle.write(head + "     1  1  1  6  0.250000E+00  0.250000E+00  0.250000E+00\n"
                            "     1  2  1U  9  0.250000E+00  0.250000E+00  0.750000E+00\n")
    check("a solve that gave up a quarter of the way says a quarter", fc.reached(work) == 0.25)

section("a solver whose contact is wrong is not believed")
check("a ccx older than 2.24 is not asked, and the words say what to do",
      "2.23" in fc.too_old((2, 23)) and "AI_CAD_CCX" in fc.too_old((2, 23)))
check("2.24 and later are, and one that does not say its version is judged by its answer",
      fc.too_old((2, 24)) is None and fc.too_old((3, 0)) is None and fc.too_old(None) is None)
check("1000 N on the block and 3736 N out of the base: no answer, with the force that is over",
      "2736 N" in fc.unbalanced((0, 0, -1000), (0, 0, 3736), [3736]))
check("balanced to a few parts in ten thousand is an answer",
      fc.unbalanced((0, 0, -1000), (0, 0, 999.6), [1000]) is None)
check("a fit with no load on it is judged against the force pressed together",
      fc.unbalanced((0, 0, 0), (0, 0, 5), [18000]) is None
      and fc.unbalanced((0, 0, 0), (900, 0, 0), [18000]) is not None)
script = os.path.join(tempfile.mkdtemp(prefix="athena-ccx-"), "ccx")
with open(script, "w", encoding="utf-8") as handle:
    handle.write("#!/bin/sh\necho; echo 'This is Version 2.23'; exit 1\n")
os.chmod(script, 0o755)
check("the version is read off what the program prints, whatever it exits with",
      os.name == "nt" or fem.tool_version(script) == (2, 23))
check("and is None for a program that is not there", fem.tool_version(script + "-no") is None)

raise SystemExit(report(min_checks=36))
