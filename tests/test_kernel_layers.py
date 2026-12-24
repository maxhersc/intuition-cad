"""The layers of a printed part on the REAL kernel (`layer_checks.py`, `layers.py`;
docs/sim/layers.md): `stress`, `buckling`, `modal`, `beam` and `buckle` with a
`print_frame`, against answers worked by hand. E 3.5 GPa along the layers, 2.0 across,
nu 0.35 unless said. The errors in the comments were measured on 2026-12-23 (gmsh 4.15.0,
ccx 2.23) and the tolerances set from them.

  a bar 200 x 10 x 10 pulled by 1000 N, the strain between two points far from the clamp:
      across the layers E 2.0 GPa (-0.0003 %), along 3.5 (-0.0002 %), at 45 degrees 2.06642
      by hand (test_layers.py) (+0.03 % on a 4 mm mesh, +0.0006 % on 2.5)
  a cantilever 100 x 10 x 10, 20 N, layers across the span: M c / I = 6 MPa at the middle,
      all of it across the layers (+0.08 % at 4 mm)
  the shear modulus across the layers, never validated before: a 10 x 10 bar twisted by
      3000 N mm about its build direction, T / (0.140577 a^4 G) per mm (-0.90 % at 3 mm,
      -0.28 % at 2 mm); and the same cantilever's tip with G 0.2 and with 0.7407 GPa, whose
      difference is P L / (5/6 A) (1/G - 1/G') = 0.08760 mm (+1.4 % at 3 mm)
  a column 200 x 10 x 10, fixed-free: Euler with the modulus along it 102.808 N across the
      layers (-0.02 %), 179.91 along (-0.03 %), 106.22 at 45 degrees (+0.22 %), 4 mm mesh
  a 120 x 16 x 16 cantilever with 2 mm walls and 20 % infill, 50 N, layers across the span:
      P L^3 / 3 (E_across (Io - Ic) + 0.04 E_across Ic) + P L / G A_webs = 6.5227 mm
      (+7.2 % at 2 mm, one element through the wall; +0.5 % at 1.5 mm, 21 s, not run here)

SKIPS when no kernel is installed, and when `gmsh` or `ccx` is not in it.
"""
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported
os.environ["AI_CAD_KERNEL_UNFENCED"] = "1"  # to stamp a body's kind

from _harness import check, report, section

from _kernel_harness import K, TMP, fresh, ok, run  # noqa: E402

SRC = "datasheet: the case's own numbers"
MAT = dict(E_gpa=3.5, poisson=0.35, source=SRC)
END = 'faces(at="max x")'
FIX = 'faces(at="min x")'


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=300)
    if reply["status"] != "success":
        return {"error": (reply["error"] or "?").strip().splitlines()[-1], "summary": "", "print": {}}
    return reply["measurement"]


def layers(up, **more):
    return {**({"up": up} if up else {}), "E_across_gpa": 2.0, "interlayer_mpa": 20, **more}


def load(*force, faces=END):
    return [{"faces": faces, "force_n": list(force)}]


def within(what, got, hand, tol):
    err = None if got is None else got / hand - 1
    check(f"{what}: {hand:.5g} by hand, within {100 * tol:g} %", err is not None and abs(err) <= tol,
          f"{got} ({'-' if err is None else f'{100 * err:+.3f} %'})")


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


fresh()
ok('from athena_kernel import kinds\n'
   'add_body("bar", Part.makeBox(200, 10, 10))\n'
   'add_body("beam", Part.makeBox(100, 10, 10))\n'
   'add_body("post", Part.makeBox(10, 10, 120).fuse(Part.makeBox(30, 10, 10, V(-10, 0, 110))))\n'
   'add_body("post2", Part.makeBox(10, 10, 40, V(0, 100, 0)))\n'
   'add_body("box", Part.makeBox(120, 16, 16))\n'
   'add_body("angle", Part.makeBox(60, 12, 6).fuse(Part.makeBox(6, 12, 50)))\n'
   'kinds.set_kind(add_body("servo", Part.makeBox(40, 10, 10, V(0, 50, 0))), "bought")\n'
   'add_body("pin", Part.makeBox(20, 10, 10, V(100, 0, 0)))')
first = ask("stress", body="beam", fixed=FIX, loads=load(100, 0, 0), mesh_mm=6, **MAT)
if first.get("solver_failed"):
    print("SKIP  the kernel has no working gmsh and ccx: " + str(first)[:200])
    raise SystemExit(0)
before = fingerprint()

section("pulled across, along and at 45 degrees to the layers")
for up, hand, tol in (("x", 2.0, 0.0005), ("z", 3.5, 0.0005), ([1, 0, 1], 2.066421, 0.001)):
    m = ask("stress", body="bar", fixed=FIX, loads=load(1000, 0, 0), mesh_mm=4, yield_mpa=40,
            probes=[{"point": [60, 5, 5]}, {"point": [140, 5, 5]}], print_frame=layers(up), **MAT)
    a, b = m["probes"]
    strain = (b["displacement_mm"][0] - a["displacement_mm"][0]) / (b["node_mm"][0] - a["node_mm"][0])
    within(f"up {up}, E along the bar (GPa)", 10 / strain / 1000, hand, tol)
p = m["print"]
check("at 45 degrees the 10 MPa is 5 across the layers and 5 of shear on them, and the main "
      "stress is said to lie at 45 degrees",
      abs(p["across_layers"]["tension_across_layers"]["away_from_constraints_mpa"] - 5) < 0.15
      and abs(p["across_layers"]["shear_on_layers"]["away_from_constraints_mpa"] - 5) < 0.15
      and abs(p["critical"]["angle_to_build_deg"] - 45) < 1.5, p["critical"])

section("bending with the layers across the span")
m = ask("stress", body="beam", fixed=FIX, loads=load(0, 0, -20), mesh_mm=4, yield_mpa=40,
        probes=[{"point": [50, 5, 10]}], orientations=True,
        print_frame=layers("x", layer_mm=0.2, line_width_mm=0.45), **MAT)
at = m["probes"][0]
within("the stress across the layers at the middle of the span (MPa)", at["s_xx_mpa"],
       20 * (100 - at["node_mm"][0]) * 5 / (1e4 / 12), 0.005)
p = m["print"]
check("tension across the layers governs, straight across them",
      p["governs"] == "tension across the layers" and p["critical"]["angle_to_build_deg"] < 2
      and "governs" in m["summary"], p["critical"])
x = p["critical"]["at_mm"][0]
lay = p["layer_at_critical"]
check("the layer there: 500 of 0.2 mm along x, 100 mm2 each",
      lay["of"] == 500 and lay["z_mm"][0] - 1e-6 <= x <= lay["z_mm"][1] + 1e-6
      and abs(lay["area_mm2"] - 100) < 0.01, (x, lay))
rows = {r["up"]: r for r in m["orientations"]}
check("six ways up: turned to z or y the stress lies within the layers and governs there",
      set(rows) == {"+z", "-z", "+x", "-x", "+y", "-y"}
      and rows["+x"]["governs"] == "tension across the layers"
      and all(rows[u]["governs"] == "stress within the layers" for u in ("+z", "-z", "+y", "-y"))
      and [c["up"] for c in m["orientations_that_change"]] == ["+z", "-z", "+y", "-y"],
      m["orientations_that_change"])
check("each row is its own solve: the tip moves 3.5 / 2 as far across the layers (2 %)",
      abs(rows["+x"]["max_displacement_mm"] / rows["+z"]["max_displacement_mm"] / 1.75 - 1) < 0.02)
check("the answer chooses none", "none is chosen" in m["summary"])
alone = ask("stress", body="beam", fixed=FIX, loads=load(0, 0, -20), mesh_mm=4, yield_mpa=40,
            print_frame=layers("z"), **MAT)
check("a row is what that way up answers when asked alone",
      abs(alone["max_displacement_mm"] - rows["+z"]["max_displacement_mm"]) < 1e-6
      and alone["print"]["safety_factor"] == rows["+z"]["safety_factor"], alone["print"]["governs"])
closed = ask("beam", case="cantilever_tip", section={"body": "beam", "axis": "x"}, load_n=20, yield_mpa=40,
             E_gpa=3.5, source=SRC, print_frame=layers("x"), orientations=True)
check("the closed form takes E_across for it, and the same criterion governs",
      abs(closed["deflection_mm"] - 4.0) < 1e-3 and closed["print"]["governs"] == p["governs"]
      and closed["inputs"]["E_effective_gpa"] == 2.0 and closed["inputs"]["E_gpa"] == 3.5, closed["summary"])
check("  ...its safety factor is the layers', not the 3.33 of a solid alike in every direction",
      closed["safety_factor"] == closed["print"]["safety_factor"] == 1.667
      and closed["safety_factor_if_alike"] == 3.333 and "were it as strong" in closed["summary"])
check("  ...so says `stress` of its own", "were it as strong across its layers" in m["summary"]
      and "print.safety_factor" in m["safety_factor_is"])
guess = ask("beam", case="cantilever_tip", section={"rect": [10, 10]}, length_mm=100, load_n=20, E_gpa=3.5,
            poisson=0.35, poisson_source="guess", source=SRC, print_frame=layers([1, 0, 1]))
check("  ...and a guessed Poisson's ratio is named", guess["estimates"] == ["poisson"]
      and "estimate also of poisson" in guess["summary"], guess["summary"])
check("  ...and the same ways up change it", [c["up"] for c in closed["orientations_that_change"]]
      == ["+z", "-z", "+y", "-y"])

section("pressed across the layers")
m = ask("stress", body="post2", fixed='faces(at="min z")', loads=load(0, 0, -5000, faces='faces(at="max z")'),
        mesh_mm=5, yield_mpa=40, orientations=True, print_frame=layers("z"), **MAT)
rows = {r["up"]: r for r in m["orientations"]}
check("50 MPa pressing the layers against 40 governs at 0.8 (it read 323, the stress within them)",
      m["print"]["governs"] == "compression across the layers"
      and abs(m["print"]["safety_factor"] - 0.8) < 0.01, (m["print"]["governs"], m["print"]["safety_factor"]))
check("  ...so laying it down does not turn the verdict", rows["+x"]["safety_factor"] < 1
      and not any("verdict" in w for c in m["orientations_that_change"] for w in c["changes"]), rows["+x"])

section("a print ten times softer across its layers")
m = ask("stress", body="bar", fixed=FIX, loads=load(1000, 0, 0), mesh_mm=5,
        probes=[{"point": [60, 5, 5]}, {"point": [140, 5, 5]}], print_frame=layers("x", E_across_gpa=0.3), **MAT)
a, b = m.get("probes") or [{"displacement_mm": [0], "node_mm": [0]}, {"displacement_mm": [1], "node_mm": [1]}]
within("E along the bar (GPa)", 10 / ((b["displacement_mm"][0] - a["displacement_mm"][0])
       / (b["node_mm"][0] - a["node_mm"][0])) / 1000, 0.3, 0.0005)

section("the shear modulus across the layers")
G = 0.4
pr = [{"point": [q, 5, z]} for z in (30, 90) for q in (0, 10)]
m = ask("stress", body="post", fixed='faces(at="min z")',
        loads=load(0, 100, 0) + load(0, -100, 0, faces=FIX), mesh_mm=3, probes=pr,
        print_frame=layers("z", G_across_gpa=G), **MAT)
a, b, c, d = m["probes"]
turn = [(q["displacement_mm"][1] - p_["displacement_mm"][1]) / (q["node_mm"][0] - p_["node_mm"][0])
        for p_, q in ((a, b), (c, d))]
rate = (turn[1] - turn[0]) / ((c["node_mm"][2] + d["node_mm"][2] - a["node_mm"][2] - b["node_mm"][2]) / 2)
within("twist per mm of a square bar", rate, 100 * 30 / (0.140577 * 1e4 * G * 1000), 0.012)
tips = []
for g in (0.2, 0.7407):
    m = ask("stress", body="beam", fixed=FIX, loads=load(0, 0, -20), mesh_mm=3,
            probes=[{"point": [100, 5, 5]}], print_frame=layers("z", G_across_gpa=g), **MAT)
    tips.append(-m["probes"][0]["displacement_mm"][2])
closed = ask("beam", case="cantilever_tip", section={"rect": [10, 10]}, length_mm=100, load_n=20, E_gpa=3.5,
             source=SRC, print_frame=layers("z", G_across_gpa=0.2))
# P L / (5/6 A G) = 2000 / (83.333 x 200) = 0.12 mm on 2.2857
within("the shear the closed form leaves out, and says (mm)",
       closed["print"]["shear_deflection_left_out_mm"], 0.12, 1e-6)
within("  ...with it, the finite elements' tip (mm)", closed["deflection_mm"] + 0.12, tips[0], 0.01)
within("what a softer shear modulus adds to a beam's tip (mm)", tips[0] - tips[1],
       20 * 100 / (5 / 6 * 100) * (1 / 200 - 1 / 740.7), 0.035)

section("a column: closed form, finite elements and Euler")
for up, hand, tol in (("x", 102.808, 0.001), ("z", 179.915, 0.001), ([1, 0, 1], 106.223, 0.004)):
    e = ask("buckle", section={"body": "bar", "axis": "x"}, end="fixed_free", yield_mpa=40, E_gpa=3.5,
            poisson=0.35, source=SRC, print_frame=layers(up))
    b = ask("buckling", body="bar", fixed=FIX, loads=load(-200, 0, 0), mesh_mm=4, modes=2, yield_mpa=40,
            print_frame=layers(up, layer_mm=0.2), orientations=up == "x", **MAT)
    within(f"up {up}, `buckle` (N)", e["critical_load_n"], hand, 1e-4)
    within(f"up {up}, `buckling` (N)", b["critical_load_n"], hand, tol)
    if up == "x":
        across = b
p = across["print"]
check("the modulus along the load is given, and buckling governs, below the 200 N stated",
      p["along_the_load"]["E_gpa"] == 2.0 and p["governs"] == "buckling"
      and abs(p["safety_factor"] - 0.514) < 0.002, p)
check("  ...its layers pressed together", p["critical"]["main_stress_is"] == "compression"
      and p["critical"]["angle_to_build_deg"] < 5, p["critical"])
rows = {r["up"]: r for r in across["orientations"]}
check("each way up has its own critical load", abs(rows["+z"]["critical_load_n"] / 179.915 - 1) < 0.001
      and abs(rows["+x"]["critical_load_n"] / 102.808 - 1) < 0.001, rows["+z"])
weak = ask("buckling", body="bar", fixed=FIX, loads=load(-10, 0, 0), mesh_mm=5, modes=1, yield_mpa=0.5,
           print_frame=layers("x"), **MAT)
check("a strength reached below the critical load governs instead, and the summary says NOT buckling",
      weak["print"]["governs"] == "whole von Mises stress" and "NOT buckling" in weak["summary"]
      and weak["print"]["safety_factor"] < weak["load_factor"], weak["print"].get("says"))

weak = ask("buckling", body="bar", fixed=FIX, loads=load(-50, 0, 0), mesh_mm=5, modes=1,
           print_frame={"up": "x", "E_across_gpa": 2.0}, **MAT)
check("with no strength given the safety factor is NOT MEASURED, only a ceiling",
      weak["print"]["safety_factor"] is None and abs(weak["print"]["safety_factor_at_most"] - 2.056) < 0.005
      and "at most" in weak["summary"], weak["print"])

section("turning the print changes which strength governs: an angle bracket")
m = ask("stress", body="angle", fixed='faces(at="max z")', loads=load(0, 0, -30), mesh_mm=3,
        yield_mpa=40, orientations=True, print_frame=layers("z", interlayer_mpa=15), **MAT)
rows = {r["up"]: r for r in m["orientations"]}
check("on its foot the layers part; on its side the stress lies within them, and the verdict turns",
      rows["+z"]["governs"] == "tension across the layers" and rows["+z"]["safety_factor"] < 1
      and rows["+y"]["governs"] == "stress within the layers" and rows["+y"]["safety_factor"] > 1
      and any("the verdict" in w for c in m["orientations_that_change"] for w in c["changes"]),
      {u: (r["governs"], r["safety_factor"]) for u, r in rows.items()})

section("the print-ready export's side")
check("the angle's own side is compared with the one analysed", m["print"]["export"]["up"], m["print"]["export"])
m = ask("stress", body="bar", fixed=FIX, loads=load(100, 0, 0), mesh_mm=5, print_frame=layers("x"), **MAT)
check("a bar analysed standing on end, which the export would lay down: said as a fact",
      m["print"]["export"]["differs"] and "print-ready export would stand it +z up" in m["summary"],
      m["print"]["export"])
table = {"up": {"bar": "+x"}, "layer_mm": 0.2, "layer_source": "measured: calipers (project.toml [print])"}
m = ask("stress", body="bar", fixed=FIX, loads=load(100, 0, 0), mesh_mm=5, print_frame=layers(None),
        print_table=table, **MAT)
check("the project's `up` is used, said, and the export agrees with it",
      m["print"]["up"] == "+x" and "project.toml" in m["print"]["direction_from"]
      and not m["print"]["export"]["differs"], m["print"].get("export"))
check("  ...and an answer whose layers were modelled does not say they were not",
      "not modelled" not in m["summary"], m["summary"])
check("  ...and its layer height names the layer, with its source",
      m["print"]["layer_at_critical"]["of"] == 1000
      and "calipers" in m["print"]["layer_at_critical"]["settings"]["layer_mm"]["source"])
reply = K.request("print_plates", dir=str(TMP), stem="p", bodies=["bar", "beam"], default_up=table["up"],
                  timeout=60)
ups = {w["bodies"][0]: w["up"] for plate in reply["plates"] for w in plate["pieces"]}
check("the export stands the bar the way the project says, and chooses for the other",
      ups["bar"] == "+x" and ups["beam"] != "+x" and reply["from_project"] == ["bar"], (ups, reply))
reply = K.request("print_plates", dir=str(TMP), stem="p", bodies=["bar"], up={"bar": "+y"},
                  default_up={"bar": "up"}, timeout=60)
check("  ...the call's own `up` wins", reply["plates"][0]["pieces"][0]["up"] == "+y"
      and reply["from_project"] == [], reply)

section("layers and infill together")
box = dict(body="box", fixed=FIX, loads=load(0, 0, -50), mesh_mm=2, time_limit_s=100, E_gpa=2.0,
           poisson=0.35, yield_mpa=40, source=SRC, probes=[{"point": [120, 0, 8]}])
printed = {"up": "x", "E_across_gpa": 1.2, "interlayer_mpa": 20, "layer_mm": 0.2}
m = ask("stress", infill={"percent": 20, "wall_mm": 2}, print_frame=printed, **box)
Io, Ic = 16 ** 4 / 12, 12 ** 4 / 12
hand = 50 * 120 ** 3 / (3 * 1200 * (Io - Ic + 0.04 * Ic)) + 50 * 120 / (1200 / 2.7 * 64)
within("the tip of the walls (mm)", -m["probes"][0]["displacement_mm"][2], hand, 0.09)
core = m["print"]["core"]
check("the core keeps the walls' ratio, its strength across is NOT MEASURED, with a ceiling",
      abs(core["E_across_gpa"]["value"] - 0.048) < 1e-6 and "NOT MEASURED" in core["strength_across"]
      and core["strength_across_at_most_mpa"] == 4.0 and core["tension_across_layers_mpa"] > 0, core)
check("  ...and the summary says so", "in the core" in m["summary"] and "NOT MEASURED" in m["summary"])
lay = m["print"]["layer_at_critical"]
# 256 mm2 of section, 12 x 12 of it core at 20 %: 112 + 28.8 = 140.8 mm2
check("the plastic laid in that layer: 140.8 of 256 mm2", abs(lay["laid_mm2"] - 140.8) < 0.01, lay)
small = dict(box, mesh_mm=4)
solid = ask("stress", print_frame=printed, **small)
full = ask("stress", infill={"percent": 100, "wall_mm": 2}, print_frame=printed, **small)
check("a deliberate break: 100 % infill is the layered solid",
      abs(full["max_displacement_mm"] / solid["max_displacement_mm"] - 1) < 1e-6)

section("modal")
m = ask("modal", body="bar", fixed=FIX, modes=1, mesh_mm=5, density_g_cm3=1.2, orientations=True,
        print_frame=layers("x"), **MAT)
rows = {r["up"]: r["first_frequency_hz"] for r in m["orientations"]}
check("the first frequency goes as the root of the modulus along the bar (0.5 %)",
      abs(rows["+z"] / rows["+x"] / (3.5 / 2) ** 0.5 - 1) < 0.005, rows)
check("no strength is said to govern a frequency", m["print"]["governs"] is None
      and "NOT MEASURED" in m["print"]["governs_note"])

section("a bonded body with its own material is not printed")
steel = {"pin": {"E_gpa": 200, "poisson": 0.3, "source": SRC}}
two = dict(body="beam", bodies=["pin"], fixed='beam:faces(at="min x")', mesh_mm=5,
           loads=load(1000, 0, 0, faces='pin:faces(at="max x")'),
           probes=[{"point": [102, 5, 5]}, {"point": [118, 5, 5]}], **MAT)
m = ask("stress", materials=steel, print_frame=layers("x"), **two)
a, b = m["probes"]
stretch = b["displacement_mm"][0] - a["displacement_mm"][0]
check("the steel pin stretches as steel, not as plastic pulled across its layers",
      stretch < 0.05 * 10 / 2000 * 16, stretch)
got = ask("stress", materials=steel, print_table={"up": {"beam": "x", "pin": "z"}}, print_frame=layers(None), **two)
check("  ...and the way the project prints the pin does not stand in the beam's way",
      got["measured"] and got["print"]["up"] == "+x", got["summary"])
check("  ...and no layer stress is read in it", m["print"]["critical"]["at_mm"][0] <= 100.001,
      m["print"]["critical"])
none = ask("stress", materials={**steel, "beam": {"E_gpa": 3.5, "poisson": 0.35, "source": SRC}},
           print_frame=layers("x"), **two)
check("a frame that covers no body is NOT MEASURED", none["measured"] is False
      and "covers no body" in none["summary"], none["summary"])

section("without a print frame nothing changes")
plain = dict(body="beam", fixed=FIX, loads=load(100, 0, 0), mesh_mm=6, **MAT)
got = ask("stress", print_table=table, **plain)
check("a [print] table alone never makes a body layered: one sentence says it was not modelled",
      got["max_displacement_mm"] == first["max_displacement_mm"] and "print" not in got
      and got["summary"].count("layers were not modelled") == 1, got["summary"])
check("  ...and without the table not even that", "layers" not in first["summary"])
got = ask("stress", print_table=table, **dict(plain, body="servo"))
check("  ...nor for a body that is not made here", got["measured"] and "layers were" not in got["summary"])
got = ask("beam", case="cantilever_tip", section={"rect": [10, 10]}, length_mm=100, load_n=20, E_gpa=3.5,
          source=SRC, print_table=table)
check("  ...nor for a section with no body", "layers" not in got["summary"])
got = ask("stress", orientations=True, **plain)
check("orientations with no layers to turn says what it needs", "Orientations NOT MEASURED" in got["summary"])

check("the design's fingerprint is what it was before any of this", fingerprint() == before)

raise SystemExit(report(min_checks=59))
