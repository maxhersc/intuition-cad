"""`stress` with a `thermal` argument: the stress that temperatures cause, alone or
beside mechanical loads, against closed forms on the REAL kernel (docs/sim/thermal.md).

THE TOLERANCES ARE MEASURED, NOT CHOSEN. Read off this machine on 2026-12-21 (gmsh
4.15.0, ccx 2.23, second-order tetrahedra), E 200 GPa, nu 0.3, expansion 12e-6 /K, a
rise of 100 C from the stress-free 20 C, a 10 x 10 mm bar 100 long unless stated:

  HELD at both ends along x only (rollers): -E alpha dT = -240 MPa everywhere. -239.998
    on 4 and 2.5 mm (tolerance 0.01 %).
  FREE to grow (one roller face in each direction): alpha dT L = 0.12 mm and no stress:
    0.120000 mm and under 0.001 MPa.
  CLAMPED solid at both ends, 4 mm mesh: -254.38, -247.18, -243.58, -241.78 MPa in the
    middle of a bar 50, 100, 200 and 400 long. The ends cannot narrow, which stiffens
    them, so the middle carries MORE than 240 by an amount that halves as the length
    doubles (St Venant); taken to an endless bar, 239.99. That trend is what is tested,
    since -240 is not the answer for any finite clamped bar.
  20 to 120 C ALONG the bar, both ends on rollers: the mean rise, -120 MPa: -119.999 on 4
    and 2.5 mm; the middle moves -0.015 mm towards the cold end (0.6 %).
  0.2 W MADE INSIDE a 100 x 2 x 2 bar, k 10, both ends 20 C and on rollers: a parabola
    62.5 C high whose mean is two thirds of that, -100 MPa: -100.05 on 1 mm (tolerance
    0.1 %). A 10 x 10 bar reads -101.1 at its axis on 4, 2.5 and 2 mm alike and a 5 x 5
    one -100.2: a curved temperature also stresses a thick section across itself, which
    the one-dimensional formula leaves out and which falls with the width squared.
  TWO BONDED STRIPS, 2 + 2 mm thick, 100 long, expansion 12e-6 and 24e-6: Timoshenko's
    bimetal, curvature 1.5 d_alpha dT / h, a tip deflection of -2.25 mm: errors on 2, 1.5,
    1 mm +0.60, +0.55, +0.51 % (the clamped root; tolerance 0.7 %).
  WITH A LOAD: the free hot bar pulled by 1000 N: 10 MPa and 0.12 + 0.005 mm.

SKIPS when no kernel is installed, and when `gmsh` or `ccx` is not in it.
"""
import glob
import math
import os
import tempfile

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

from _kernel_harness import K, fresh, ok, run  # noqa: E402

import acceptance  # noqa: E402

SRC = "brief: the validation case's own number"
LEFT, RIGHT = 'faces(at="min x")', 'faces(at="max x")'
ROLL = [{"faces": LEFT, "directions": "x"}, {"faces": 'faces(at="min y")', "directions": "y"},
        {"faces": 'faces(at="min z")', "directions": "z"}]
ENDS = ROLL + [{"faces": RIGHT, "directions": "x"}]
HOT = dict(k_w_mk=50, temperatures=[{"faces": [LEFT, RIGHT], "temp_c": 120}], expansion_per_k=12e-6,
           reference_c=20, source=SRC)


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=600)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def stress(**args):
    return ask("stress", **{"E_gpa": 200, "poisson": 0.3, "source": SRC, "thermal": HOT, **args})[0]


def bar(length=100):
    fresh()
    ok(f'add_body("bar", Part.makeBox({length}, 10, 10))')


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


bar()
first = stress(body="bar", fixed=[], supports=ROLL, mesh_mm=5)
if not first or not first.get("measured"):
    said = str((first or {}).get("summary", "no answer"))
    if "not found" in said:
        print("SKIP  the kernel has no working gmsh and ccx: " + said[:200])
        raise SystemExit(0)

section("held at both ends: -E alpha dT")
for h in (4.0, 2.5):
    m = stress(body="bar", fixed=[], supports=ENDS, mesh_mm=h, probes=[[50, 5, 5]])
    s = m["probes"][0]["s_xx_mpa"]
    check(f"{h:g} mm: -240 MPa within 0.01 %", abs(s / -240 - 1) < 1e-4, s)
    check("  ...and the same everywhere (a uniform state has no peak)",
          abs(m["max_von_mises_mpa"] - 240) < 0.05, m["max_von_mises_mpa"])
cold = stress(body="bar", fixed=[], supports=ENDS, mesh_mm=4, probes=[[50, 5, 5]],
              thermal={**HOT, "reference_c": 220})
check("cooled by 100 C instead (free of stress at 220 C): +240, a pull",
      abs(cold["probes"][0]["s_xx_mpa"] / 240 - 1) < 1e-4, cold["probes"][0]["s_xx_mpa"])
none = stress(body="bar", fixed=[], supports=ENDS, mesh_mm=4, thermal={**HOT, "reference_c": 120})
check("already free of stress at 120 C: none", none["max_von_mises_mpa"] < 0.001, none["max_von_mises_mpa"])

section("free to grow: alpha dT L and no stress")
for h in (4.0, 2.5):
    m = stress(body="bar", fixed=[], supports=ROLL, mesh_mm=h, probes=[[100, 5, 5]])
    u = m["probes"][0]["displacement_mm"][0]
    check(f"{h:g} mm: 0.12 mm longer, under 0.001 MPa", abs(u - 0.12) < 1e-6
          and m["max_von_mises_mpa"] < 0.001, (u, m["max_von_mises_mpa"]))

section("clamped solid at both ends: more than 240, by an amount that dies with the length")
over = {}
for length in (100, 200, 400):
    bar(length)
    m = stress(body="bar", fixed=[LEFT, RIGHT], mesh_mm=4, probes=[[length / 2, 5, 5]])
    over[length] = -m["probes"][0]["s_xx_mpa"] - 240
check("the excess halves as the bar doubles in length, twice over",
      all(0.45 < over[2 * n] / over[n] < 0.55 for n in (100, 200)) and 0 < over[400] < 2, over)
check("  ...so an endless bar carries 240 MPa within 0.02 %", abs(2 * over[400] - over[200]) < 0.05,
      240 + 2 * over[400] - over[200])

section("a temperature that varies: the solved field is what loads it")
bar()
RAMP = {**HOT, "temperatures": [{"faces": LEFT, "temp_c": 20}, {"faces": RIGHT, "temp_c": 120}]}
for h in (4.0, 2.5):
    m = stress(body="bar", fixed=[], supports=ENDS, mesh_mm=h, probes=[[50, 5, 5]], thermal=RAMP)
    p = m["probes"][0]
    check(f"{h:g} mm: 20 to 120 C along it is the mean rise, -120 MPa in the middle",
          abs(p["s_xx_mpa"] / -120 - 1) < 1e-4, p["s_xx_mpa"])
    check("  ...which the hot half pushes 0.015 mm towards the cold end",
          abs(p["displacement_mm"][0] / -0.015 - 1) < 0.01, p["displacement_mm"])
check("  ...the temperatures and the heat are in the answer",
      (m["thermal"]["min_temp_c"], m["thermal"]["max_temp_c"]) == (20.0, 120.0)
      and abs(m["thermal"]["heat_balance"]["in_w"] - 5) < 1e-4
      and "20.00 to 120.00 C" in m["summary"], m["summary"])

fresh()
ok('add_body("bar", Part.makeBox(100, 2, 2))')
PARABOLA = {**HOT, "k_w_mk": 10, "heat": [{"body": "bar", "heat_w": 0.2}],
            "temperatures": [{"faces": [LEFT, RIGHT], "temp_c": 20}]}
m = stress(body="bar", fixed=[], supports=ENDS, mesh_mm=1, probes=[[50, 1, 1]], thermal=PARABOLA)
check("heat made inside it, a parabola 62.5 C high: two thirds of that is the mean, -100 MPa",
      abs(m["probes"][0]["s_xx_mpa"] / -100 - 1) < 1e-3, m["probes"][0]["s_xx_mpa"])

section("two bonded strips that expand differently bend: Timoshenko's bimetal")
fresh()
ok('add_body("lo", Part.makeBox(100, 2, 2))\nadd_body("hi", Part.makeBox(100, 2, 2, App.Vector(0, 0, 2)))')
STRIP = dict(body="lo", bodies=["hi"], fixed=[LEFT, "hi:" + LEFT], probes=[[100, 1, 2]])
TWO = {**HOT, "temperatures": [{"faces": LEFT, "temp_c": 120}],
       "materials": {"hi": {"k_w_mk": 50, "expansion_per_k": 24e-6, "source": SRC}}}
for h in (2.0, 1.5):
    m = stress(mesh_mm=h, thermal=TWO, **STRIP)
    z = m["probes"][0]["displacement_mm"][2]
    check(f"{h:g} mm: the tip bends 2.25 mm towards the strip that grows less, within 0.7 %",
          abs(z / -2.25 - 1) < 0.007, f"{z} ({100 * (z / -2.25 - 1):+.2f} %)")
same = stress(mesh_mm=2, thermal={**TWO, "materials": {}}, **STRIP)
check("  ...and not at all when both expand alike", abs(same["probes"][0]["displacement_mm"][2]) < 0.005,
      same["probes"][0]["displacement_mm"])

section("mechanical loads together with the temperatures")
bar()
m = stress(body="bar", fixed=[], supports=ROLL, mesh_mm=4, probes=[[50, 5, 5], [100, 5, 5]],
           loads=[{"faces": RIGHT, "force_n": [1000, 0, 0]}])
check("the free hot bar pulled by 1000 N: 10 MPa, and 0.12 + F L / (A E) = 0.125 mm",
      abs(m["probes"][0]["s_xx_mpa"] - 10) < 0.001
      and abs(m["probes"][1]["displacement_mm"][0] - 0.125) < 1e-5, m["probes"])
check("  ...the reaction is the load alone, where a held face shares an edge with the loaded one",
      abs(m["reaction_n"][0] + 1000) < 0.01 and not any("reaction does not" in w for w in m["warnings"]),
      m["reaction_n"])
plain = ask("stress", body="bar", fixed=[], supports=ROLL, mesh_mm=4, E_gpa=200, poisson=0.3, source=SRC,
            loads=[{"faces": RIGHT, "force_n": [1000, 0, 0]}])[0]
check("  ...and so it is with no temperatures at all (915.86 N until 2026-12-21)",
      abs(plain["reaction_n"][0] + 1000) < 0.01 and "thermal" not in plain, plain["reaction_n"])

heavy = dict(body="bar", fixed=[LEFT, RIGHT], mesh_mm=4, probes=[[50, 5, 10]], density_g_cm3=7.85)
parts = [stress(**heavy, **how)["probes"][0]["s_xx_mpa"]
         for how in ({"gravity": True}, {}, {"gravity": True, "thermal": None})]
check("gravity beside the temperatures: the two stresses add (its own is w L^2 c / 24 I = 0.0192 MPa)",
      abs(parts[0] - parts[1] - parts[2]) < 0.001 and parts[2] < -0.015, parts)

section("the harness informs, it does not refuse")
ONE = dict(body="bar", fixed=LEFT, mesh_mm=5)
for label, change, wanted in (
        ("no expansion coefficient", {"expansion_per_k": None}, "`expansion_per_k` is needed"),
        ("no reference temperature", {"reference_c": None}, "reference_c"),
        ("no conductivity", {"k_w_mk": None}, "`k_w_mk` is needed"),
        ("nothing that fixes a temperature", {"temperatures": None}, "no steady state"),
        ("a field it does not have", {"probes": []}, "no field 'probes'")):
    m = stress(thermal={**HOT, **change}, **ONE)
    check(f"{label} is NOT MEASURED, named", not m["measured"] and wanted in m["summary"], m["summary"])
m = stress(infill={"percent": 20, "wall_mm": 1}, **ONE)
check("with `infill` it is NOT MEASURED, saying it is not modelled", not m["measured"]
      and "not modelled" in m["summary"], m["summary"])
m = stress(thermal={**HOT, "source": None, "k_source": SRC, "expansion_source": "guess"}, **ONE)
check("a guessed expansion coefficient is used and named",
      m["measured"] and "expansion_per_k" in m["estimates"] and "k_w_mk" not in m["estimates"]
      and "own estimate also of expansion_per_k" in m["summary"], m["summary"])
m = stress(thermal={**HOT, "expansion_per_k": 12}, **ONE)
check("12 for 12e-6 is solved and warned of: past small displacement", m["measured"]
      and "is `expansion_per_k` in 1/K" in m["warnings"][0], m["warnings"][0])
m = stress(converge=True, yield_mpa=400, body="bar", fixed=[LEFT, RIGHT], mesh_mm=5)
check("`converge` solves both the heat and the stress again, and the safety factor is there",
      m["convergence"]["ran"] and m["convergence"]["peak_away_converged"]
      and m["safety_factor_away_from_constraints"] > 1, m["convergence"])

section("a material that softens when hot")
# 20 C cold end (E whole), 120 C hot end (half): held between rollers, the strain is one
# force over an E that varies: sigma = -alpha 50 / mean(1 / E) = -120 / (2 ln 2)
soft = dict(HOT, temperatures=[{"faces": LEFT, "temp_c": 20}, {"faces": RIGHT, "temp_c": 120}],
            softening=[[20, 1, 1], [120, 0.5, 0.25]])
m = stress(body="bar", fixed=[], supports=ENDS, mesh_mm=4, yield_mpa=400, thermal=soft,
           probes=[[50, 5, 5]])
want = 120 / (2 * math.log(2))
check("a bar half as stiff at its hot end carries alpha dT / mean(1 / E)",
      abs(m["probes"][0]["von_mises_mpa"] / want - 1) < 2e-4, (m["probes"], want))
hot = m["weakest_when_hot"]
check("its safety factor is the hot end's: a quarter of the yield",
      hot["at_mm"][0] == 100 and hot["yield_there_mpa"] == 100
      and abs(m["safety_factor"] - 100 / hot["von_mises_mpa"]) < 1e-3, (m["safety_factor"], hot))
bad = stress(body="bar", fixed=[], supports=ENDS, thermal=dict(soft, softening=[[120, 1, 1], [20, 1, 1]]))
check("rows out of order: NOT MEASURED, and why", bad["measured"] is False and "rise" in bad["summary"],
      bad["summary"])

section("the acceptance kinds take it")
state = K.request("get_state")["state"]


def judge(**fields):
    items = acceptance.merge([], [dict(id="s", says="x", body="bar", E_gpa=200, poisson=0.3, source=SRC,
                                       limit_source=SRC, thermal=HOT, mesh_mm=4, **fields)])[0]
    return acceptance.evaluate(items, state, measure=lambda q, **a: ask(q, **a)[0], held=False)[0]


r = judge(kind="fem_stress", fixed=[], supports=ENDS, max_stress_mpa=250)
check("240 MPa from heat alone, under 250, PASSES, the expansion in the verdict",
      r.status == acceptance.PASS and "expansion_per_k 1.2e-05" in r.measured, (r.status, r.measured))
r = judge(kind="fem_displacement", fixed=[], supports=ROLL, max_displacement_mm=0.1)
check("0.12 mm of growth over 0.1 FAILS", r.status == acceptance.FAIL, (r.status, r.measured))

section("it reads and never writes")
before = fingerprint()
folders = set(glob.glob(os.path.join(tempfile.gettempdir(), "athena-fem-*")))
stress(**ONE)
check("the design's fingerprint is the same", fingerprint() == before)
check("  ...and no temporary folder is left",
      set(glob.glob(os.path.join(tempfile.gettempdir(), "athena-fem-*"))) == folders)

raise SystemExit(report(min_checks=39))
