"""A beam's or column's section read off a body's exact solid (SIMULATION_MACHINES.md, tool 4, step 2).

The body is sliced across its length and the cut's area, centroid and second
moments are summed over the cut's triangles. Each answer is compared with the
textbook value for a shape whose section is known:

* a 10 x 10 x 100 mm bar: A = 100, I = 833.33, c = 5, and the cantilever of
  SIMULATION.md deflects 0.200 mm whether the section is typed or read;
* a 20 (y) x 5 (z) bar along x: loaded along z I = 20 x 125 / 12 = 208.3, loaded
  along y I = 5 x 8000 / 12 = 3333.3, weak axis 208.3;
* a tube O.D. 20, bore 16: I = pi (20^4 - 16^4) / 64 = 4636.6 (the polygon's
  tessellation is within 0.1 %);
* an L (30 x 30, 5 thick) is not symmetric about any load plane: said so, and its
  weaker principal axis is under its bending one;
* a stepped bar (10 x 10 for 50 mm then 20 x 10) VARIES: said so, and the one
  at the station asked for is used.

SKIPS when no kernel is installed.
"""
import math
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

from _kernel_harness import K, SLOW, fresh, ok, run  # noqa: E402

SRC = "datasheet: textbook steel"


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=60)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def near(a, b, tol=1e-6):
    return a is not None and abs(a - b) <= tol


def rel(a, b, tol):
    return a is not None and abs(a - b) <= tol * abs(b)


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


def column(body, **kw):
    return ask("buckle", section={"body": body, **kw.pop("section", {})}, E_gpa=200,
               source=SRC, **kw)


section("A square bar: the same answer typed or read")

fresh()
ok("add_body('Bar', Part.makeBox(100, 10, 10))\n"
   "add_body('Flat', Part.makeBox(100, 20, 5, V(0, 30, 0)))\n"
   "add_body('Tube', Part.makeCylinder(10, 200, V(0, 100, 0), V(0, 0, 1)).cut("
   "Part.makeCylinder(8, 200, V(0, 100, 0), V(0, 0, 1))))\n"
   "_l = Part.makeBox(100, 30, 5).fuse(Part.makeBox(100, 5, 30)).removeSplitter()\n"
   "_l.translate(V(0, 200, 0))\n"
   "add_body('Angle', _l)\n"
   "_s = Part.makeBox(100, 10, 10, V(0, 300, 0)).fuse(Part.makeBox(100, 20, 10, V(100, 300, 0))).removeSplitter()\n"
   "add_body('Stepped', _s)\n")
got, err = ask("beam", case="cantilever_tip", section={"body": "Bar", "axis": "x"},
               E_gpa=200, source=SRC, load_n=100, yield_mpa=250)
check("the SIMULATION.md cantilever read from the bar: 0.200 mm, 60 MPa",
      got and rel(got["deflection_mm"], 0.2, 1e-6) and rel(got["max_bending_stress_mpa"], 60, 1e-6), got or err)
check("the length is the body's extent (100 mm) and the answer says so",
      got and got["inputs"]["length_mm"] == 100 and any("body's extent" in a for a in got["assumptions"]), got)
check("A = 100, I = 833.33, c = 5 as read", got and near(got["area_mm2"], 100, 1e-6)
      and near(got["second_moment_mm4"], 10000 / 12, 1e-6) and near(got["extreme_fibre_mm"], 5, 1e-9), got)
check("the summary says where the section came from",
      got and "the section of Bar at x = 50" in got["summary"], got and got["summary"])

section("A flat bar: loaded across its thin side or its wide side")

got, err = ask("beam", case="cantilever_tip", section={"body": "Flat", "axis": "x", "load_along": "z"},
               E_gpa=200, source=SRC, load_n=10)
check("loaded along z (5 mm deep): I = 20 x 125 / 12 = 208.33, c = 2.5",
      got and rel(got["second_moment_mm4"], 20 * 125 / 12, 1e-6) and near(got["extreme_fibre_mm"], 2.5, 1e-6), got or err)
got, err = ask("beam", case="cantilever_tip", section={"body": "Flat", "axis": "x", "load_along": "y"},
               E_gpa=200, source=SRC, load_n=10)
check("loaded along y (20 mm deep): I = 5 x 8000 / 12 = 3333.3, c = 10",
      got and rel(got["second_moment_mm4"], 5 * 8000 / 12, 1e-6) and near(got["extreme_fibre_mm"], 10, 1e-6), got or err)
got, err = column("Flat", section={"axis": "x"}, yield_mpa=250)
check("as a column the flat buckles about its weak axis: 208.33",
      got and rel(got["second_moment_mm4"], 20 * 125 / 12, 1e-6), got or err)

section("A tube: a section with a hole")

got, err = ask("beam", case="cantilever_tip", section={"body": "Tube", "axis": "z"},
               E_gpa=200, source=SRC, load_n=10, load_n_per_mm=None)
check("the hole is left out: A = pi (400 - 256) / 4 = 113.1 mm2 (within 0.2 %)",
      got and rel(got["area_mm2"], math.pi * 144 / 4, 2e-3), got or err)
check("I = pi (20^4 - 16^4) / 64 = 4636.6 (within 0.3 %), c = 10",
      got and rel(got["second_moment_mm4"], math.pi * (20 ** 4 - 16 ** 4) / 64, 3e-3)
      and near(got["extreme_fibre_mm"], 10, 1e-3), got or err)
check("the length is the tube's 200 mm", got and got["inputs"]["length_mm"] == 200, got)

section("An angle: not symmetric, and a weaker axis than it bends about")

got, err = ask("beam", case="cantilever_tip", section={"body": "Angle", "axis": "x", "load_along": "z"},
               E_gpa=200, source=SRC, load_n=10)
check("the product of inertia is not zero, and the answer says it bends sideways",
      got and any("not symmetric" in w for w in got["warnings"]), got or err)
col, err = column("Angle", section={"axis": "x"}, yield_mpa=250)
check("its weaker principal axis is under the one it bends about",
      col and got and col["second_moment_mm4"] < got["second_moment_mm4"], (col, got))

section("A stepped bar varies, and the station asked for is the one used")

got, err = ask("beam", case="cantilever_tip", section={"body": "Stepped", "axis": "x", "at": 50},
               E_gpa=200, source=SRC, load_n=10)
check("the section at x = 50 is the 10 x 10 one (A = 100) and the answer warns it VARIES",
      got and rel(got["area_mm2"], 100, 1e-6) and any("VARIES" in w for w in got["warnings"]), got or err)
got, err = ask("beam", case="cantilever_tip", section={"body": "Stepped", "axis": "x", "at": 150},
               E_gpa=200, source=SRC, load_n=10)
check("at x = 150 it is the 20 x 10 one (A = 200)", got and rel(got["area_mm2"], 200, 1e-6), got or err)

section("Refusals say what to send")

_, err = ask("beam", case="cantilever_tip", section={"body": "Ghost", "axis": "x"}, E_gpa=200,
             source=SRC, load_n=10)
check("a body that does not exist is refused and the bodies are listed", "no body named" in err and "Bar" in err, err)
_, err = ask("beam", case="cantilever_tip", section={"body": "Bar"}, E_gpa=200, source=SRC, load_n=10)
check("no axis is refused", "needs `axis`" in err, err)
_, err = ask("beam", case="cantilever_tip", section={"body": "Bar", "axis": "x", "at": 500},
             E_gpa=200, source=SRC, load_n=10)
check("a station outside the body is refused with its extent", "outside the body" in err and "100" in err, err)
_, err = ask("beam", case="cantilever_tip", section={"body": "Bar", "axis": "x", "load_along": "x"},
             E_gpa=200, source=SRC, load_n=10)
check("a load along the member's own axis is refused", "across the member" in err, err)
_, err = ask("beam", case="cantilever_tip", section={"body": "Bar", "axis": "x", "colour": 1},
             E_gpa=200, source=SRC, load_n=10)
check("a stray field is refused", "no field" in err, err)
_, err = ask("beam", case="cantilever_tip", section={"rect": [10, 10]}, E_gpa=200, source=SRC, load_n=10)
check("a typed section with no length is refused", "`length_mm` is needed" in err, err)
got, err = ask("beam", case="cantilever_tip", section={"body": "Bar", "axis": "x"}, length_mm=250,
               E_gpa=200, source=SRC, load_n=10)
check("a stated length wins over the body's extent", got and got["inputs"]["length_mm"] == 250, got or err)

section("They read and never write")

before = fingerprint()
ask("beam", case="supported_udl", section={"body": "Tube", "axis": "z"}, E_gpa=200, source=SRC, load_n_per_mm=1)
ask("buckle", section={"body": "Angle", "axis": "x"}, E_gpa=200, source=SRC)
check("the design's fingerprint is the same", fingerprint() == before)

if SLOW:
    print("slow scripts:", SLOW)
raise SystemExit(report(min_checks=21))
