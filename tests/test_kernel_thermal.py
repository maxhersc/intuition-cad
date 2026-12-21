"""`thermal`, steady heat conduction by CalculiX `*HEAT TRANSFER, STEADY STATE`,
against closed forms on the REAL kernel (docs/sim/thermal.md).

THE TOLERANCES ARE MEASURED, NOT CHOSEN. Read off this machine on 2026-12-21 (gmsh
4.15.0, ccx 2.23, second-order tetrahedra); each is the smallest round number above the
worst error its series showed. A temperature's error is a fraction of the spread between
the hottest and coldest stated or solved temperature. The bar is 100 x 10 x 10 mm.

  BAR between 20 and 100 C, k 50: 4 W, linear between.
  BAR heated by 2 W at one end, 20 C at the other: 60 C at the heated end.
  WALL, k 0.5, 100 C inside, film 25 W/(m2 K) to 20 C air outside: the resistances add,
    0.2 + 0.04 m2 K/W, so 33.333 C at the surface and 33.333 mW.
  SOURCE of 5 W made evenly in the bar, both ends 20 C, k 10: 82.5 C in the middle.
    These four are linear or quadratic, which a second-order element holds exactly: the
    errors are the result file's own rounding (tolerance 0.001 %).
  FIN, k 200, base 100 C, film 50 to 20 C air on the four sides, tip insulated: 71.844 C
    at the tip and 12.1855 W, from cosh and tanh. Errors on 4 and 2 mm: the axis at the
    tip +0.037 %, the heat -0.032 % on both, so NOT the mesh: the formula takes the
    section as one temperature, and here the axis is a little warmer than the skin
    (Biot number h w / 4k = 0.0006). Tolerance 0.05 %.
  TUBE, radii 10 and 20, 30 long, k 15, 100 C inside, 20 C outside: 326.330 W radially.
    Errors on 5, 3, 2 mm: +0.030, +0.007, +0.002 %; the logarithm's temperature
    at r = 15: +0.037, +0.023, +0.000 % on macOS (gmsh 4.15.0), +0.206, +0.073 % on 5
    and 3 mm on Linux (gmsh 4.15.2, 2026-12-21), whose coarser meshes fall differently
    around the probe; tolerance 0.3, 0.12 and 0.05 % (PROBE), the heat flow 0.05 % on both.
  TUBE heated by 50 W in its bore, film 200 to 25 C air outside: 103.57 C at the bore.
    The two curved faces take a flux and a film. +0.024 and +0.010 % of the rise on 3 and
    2 mm (tolerance 0.05 %).
  TWO BONDED BARS, k 50 and 200, 100 to 20 C: 36 C where they meet, 6.4 W.

Every deliberate break must move the answer as the formula says. SKIPS when no kernel is
installed, and when `gmsh` or `ccx` is not in it.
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
SIDES = [f'faces(at="{s}")' for s in ("min y", "max y", "min z", "max z")]


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=600)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def thermal(**args):
    return ask("thermal", **{"k_source": SRC, **args})[0]


def film(faces, h, ambient, **more):
    return {"faces": faces, "h_w_m2k": h, "h_source": SRC, "ambient_c": ambient, **more}


def hold(faces, t):
    return {"faces": faces, "temp_c": t}


def close(got, want, scale, tol):
    return abs(got - want) <= tol * abs(scale)


def off(got, want, scale):
    return f"{got:.6g} against {want:.6g}: {100 * (got - want) / scale:+.4f} %"


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


BAR = 'add_body("bar", Part.makeBox(100, 10, 10))'
fresh()
ok(BAR)
first = thermal(body="bar", k_w_mk=50, temperatures=[hold(LEFT, 20)], mesh_mm=5)
if not first or not first.get("measured"):
    said = str((first or {}).get("summary", "no answer"))
    if "not found" in said:
        print("SKIP  the kernel has no working gmsh and ccx: " + said[:200])
        raise SystemExit(0)
EXACT, FIN, TUBE = 1e-5, 5e-4, 5e-4
#: a probe's temperature in the tube, by mesh size: the Linux gmsh's coarse meshes read
#: it four times further off than the macOS one's (above)
PROBE = {5.0: 3e-3, 3.0: 1.2e-3, 2.0: 5e-4}

section("one-dimensional conduction through a bar")
for h in (4.0, 2.5):
    m = thermal(body="bar", k_w_mk=50, temperatures=[hold(LEFT, 20), hold(RIGHT, 100)], mesh_mm=h,
                probes=[[50, 5, 5], {"point": [25, 5, 5], "label": "quarter"}])
    q = [r["heat_in_w"] for r in m["heat_balance"]["temperatures"]]
    check(f"{h:g} mm: k A dT / L = 4 W out of the cold end and into the hot one",
          close(q[0], -4, 4, EXACT) and close(q[1], 4, 4, EXACT), q)
    t = [p["temp_c"] for p in m["probes"]]
    check("  ...linear between: 60 C half way, 40 C at the quarter, read AT the points",
          close(t[0], 60, 80, EXACT) and close(t[1], 40, 80, EXACT)
          and all(p["in_the_solid"] for p in m["probes"]), t)
m = thermal(body="bar", k_w_mk=50, temperatures=[hold(LEFT, 20)], heat=[{"faces": RIGHT, "heat_w": 2}],
            mesh_mm=4)
check("2 W into the free end: 20 + Q L / (k A) = 60 C there", close(m["max_temp_c"], 60, 40, 1e-4)
      and m["hottest"]["at_mm"][0] == 100.0 and m["hottest"]["face"]["centre_mm"] == [100.0, 5.0, 5.0],
      m["hottest"])
same = thermal(body="bar", k_w_mk=50, temperatures=[hold(LEFT, 20)],
               heat=[{"faces": RIGHT, "flux_w_m2": 20000}], mesh_mm=4)
check("  ...and 20 000 W/m2 over its 100 mm2 is the same 2 W and the same 60 C",
      same["max_temp_c"] == m["max_temp_c"] and same["heat_balance"]["heat"][0]["heat_in_w"] == 2.0,
      same["heat_balance"]["heat"])
cooled = thermal(body="bar", k_w_mk=50, temperatures=[hold(LEFT, 20)],
                 heat=[{"faces": RIGHT, "heat_w": -2}], mesh_mm=4)
check("heat taken OUT of it (a negative heat) cools it as far below", close(
    cooled["min_temp_c"], -20, 40, 1e-4), cooled["coldest"])

section("a wall with a film outside: the two resistances in series")
wall = dict(body="bar", k_w_mk=0.5, temperatures=[hold(LEFT, 100)])
Q = 80 / (0.1 / 0.5 + 1 / 25) * 1e-4                      # W through 100 mm2
for h in (4.0, 2.5):
    m = thermal(convection=[film(RIGHT, 25, 20)], mesh_mm=h, **wall)
    row = m["heat_balance"]["convection"][0]
    check(f"{h:g} mm: the surface is at 33.333 C and sheds {1000 * Q:.3f} mW",
          close(row["mean_surface_c"], 20 + 40 / 3, 80, EXACT) and close(row["heat_out_w"], Q, Q, 5e-5),
          (row["mean_surface_c"], row["heat_out_w"]))
m2 = thermal(convection=[film(RIGHT, 50, 20)], mesh_mm=4, **wall)
check("twice the film coefficient: 27.273 C (the film's resistance halves, the wall's does not)",
      close(m2["min_temp_c"], 20 + 80 * 0.02 / 0.22, 80, 1e-4), m2["min_temp_c"])
warm = thermal(convection=[film(RIGHT, 25, 150)], mesh_mm=4, **wall)
check("air hotter than the wall heats it: heat goes IN through the film",
      warm["heat_balance"]["convection"][0]["heat_out_w"] < 0 and warm["max_temp_c"] > 100,
      warm["summary"])

section("heat made evenly inside the solid")
for h in (4.0, 2.5):
    m = thermal(body="bar", k_w_mk=10, temperatures=[hold([LEFT, RIGHT], 20)],
                heat=[{"body": "bar", "heat_w": 5}], mesh_mm=h, probes=[[50, 5, 5], [25, 5, 5]])
    t = [p["temp_c"] for p in m["probes"]]
    check(f"{h:g} mm: a parabola, 20 + q L^2 / 8k = 82.5 C in the middle, 66.875 at the quarter",
          close(t[0], 82.5, 62.5, EXACT) and close(t[1], 20 + 62.5 * 0.75, 62.5, EXACT), t)
check("  ...and the 5 W leave through the held ends", close(
    m["heat_balance"]["temperatures"][0]["heat_in_w"], -5, 5, EXACT), m["heat_balance"])

section("a straight fin")
k, hf, L, w = 200.0, 50.0, 0.1, 0.01
root = math.sqrt(hf * 4 * w / (k * w * w))
TIP = 20 + 80 / math.cosh(root * L)
QFIN = math.sqrt(hf * 4 * w * k * w * w) * 80 * math.tanh(root * L)
fin = dict(body="bar", k_w_mk=k, temperatures=[hold(LEFT, 100)])
for h in (4.0, 2.0):
    m = thermal(convection=[film(SIDES, hf, 20)], mesh_mm=h, probes=[[100, 5, 5]], **fin)
    tip, q = m["probes"][0]["temp_c"], m["heat_balance"]["temperatures"][0]["heat_in_w"]
    check(f"{h:g} mm: the tip's axis within {100 * FIN:g} % of the 80 C drive",
          close(tip, TIP, 80, FIN), off(tip, TIP, 80))
    check("  ...and the heat into its base", close(q, QFIN, QFIN, FIN), off(q, QFIN, QFIN))
    check("  ...which is the heat the film takes away (two separate readings)",
          close(m["heat_balance"]["convection"][0]["heat_out_w"], q, q, 1e-5)
          and m["heat_balance"]["closes"], m["heat_balance"])
every = thermal(convection=[film("faces()", hf, 20)], mesh_mm=4, **fin)
row = every["heat_balance"]["convection"][0]
check("faces() cools every face but the one held at a temperature, and says so",
      close(row["area_mm2"], 4100, 4100, 1e-6) and any("left out" in w for w in every["warnings"]), row)
twice = thermal(convection=[film(SIDES, hf, 20), film("faces()", 5, 20)], mesh_mm=4, **fin)
rows = [r["area_mm2"] for r in twice["heat_balance"]["convection"]]
check("two entries on one face: the first counts there, and it is said",
      close(rows[0], 4000, 4000, 1e-6) and close(rows[1], 100, 100, 1e-6)
      and any("earlier" in w for w in twice["warnings"]), rows)

section("a hollow cylinder, radially: curved faces")
fresh()
ok('add_body("tube", Part.makeCylinder(20, 30).cut(Part.makeCylinder(10, 30)))')
BORE, SKIN = 'faces(kind="cylinder", dia=20)', 'faces(kind="cylinder", dia=40)'
QT = 2 * math.pi * 15 * 0.03 * 80 / math.log(2)
errors = []
for h in (5.0, 3.0, 2.0):
    m = thermal(body="tube", k_w_mk=15, temperatures=[hold(BORE, 100), hold(SKIN, 20)], mesh_mm=h,
                probes=[[15, 0, 15]])
    q = m["heat_balance"]["temperatures"][0]["heat_in_w"]
    errors.append(abs(q / QT - 1))
    check(f"{h:g} mm: 2 pi k L dT / ln(r2/r1) within {100 * TUBE:g} %", close(q, QT, QT, TUBE),
          off(q, QT, QT))
    mid = 100 - 80 * math.log(1.5) / math.log(2)
    t = m["probes"][0]["temp_c"]
    check(f"  ...and the logarithm's temperature at r = 15, within {100 * PROBE[h]:g} %",
          close(t, mid, 80, PROBE[h]),
          off(t, mid, 80))
check("  ...the error falls with the mesh", errors[0] > errors[1] > errors[2], errors)
SKIN_T = 25 + 50 / (200 * 2 * math.pi * 0.02 * 0.03)
BORE_T = SKIN_T + 50 * math.log(2) / (2 * math.pi * 15 * 0.03)
for h in (3.0, 2.0):
    m = thermal(body="tube", k_w_mk=15, heat=[{"faces": BORE, "heat_w": 50}],
                convection=[film(SKIN, 200, 25)], mesh_mm=h)
    row = m["heat_balance"]["convection"][0]
    check(f"{h:g} mm: 50 W into the bore, a film outside: {BORE_T:.2f} C at the bore",
          close(m["max_temp_c"], BORE_T, BORE_T - 25, TUBE), off(m["max_temp_c"], BORE_T, BORE_T - 25))
    check(f"  ...{SKIN_T:.2f} C at the skin, 50 W out", close(
        row["mean_surface_c"], SKIN_T, SKIN_T - 25, TUBE) and close(row["heat_out_w"], 50, 50, 1e-5),
        (row["mean_surface_c"], row["heat_out_w"]))

section("bodies bonded where they touch")
fresh()
ok('add_body("a", Part.makeBox(50, 10, 10))\n'
   'add_body("b", Part.makeBox(50, 10, 10, App.Vector(50, 0, 0)))\n'
   'add_body("far", Part.makeBox(5, 5, 5, App.Vector(300, 0, 0)))')
PAIR = dict(body="a", bodies=["b"], k_w_mk=50, materials={"b": {"k_w_mk": 200, "k_source": SRC}},
            mesh_mm=4)
m = thermal(temperatures=[hold(LEFT, 100), hold("b:" + RIGHT, 20)], probes=[[50, 5, 5]], **PAIR)
check("k 50 and 200 in series: 36 C where they meet and 6.4 W",
      close(m["probes"][0]["temp_c"], 36, 80, EXACT)
      and close(m["heat_balance"]["temperatures"][0]["heat_in_w"], 6.4, 6.4, EXACT),
      (m["probes"][0]["temp_c"], m["heat_balance"]["temperatures"]))
check("  ...each body's hottest point is given, and the bond is said to have no resistance",
      [r["max_temp_c"] for r in m["bodies"]] == [100.0, 36.0]
      and any("contact resistance" in a for a in m["assumptions"]), m["bodies"])
swapped = thermal(temperatures=[hold(LEFT, 100), hold("b:" + RIGHT, 20)], probes=[[50, 5, 5]],
                  **{**PAIR, "k_w_mk": 200, "materials": {"b": {"k_w_mk": 50, "k_source": SRC}}})
check("  ...swapped, 84 C: each conductivity is on its own body",
      close(swapped["probes"][0]["temp_c"], 84, 80, EXACT), swapped["probes"][0]["temp_c"])
m = thermal(heat=[{"faces": RIGHT, "heat_w": 2}], temperatures=[hold(LEFT, 0), hold("b:" + RIGHT, 0)], **PAIR)
check("2 W put into the bonded face go in once: Q / (k1 A/L1 + k2 A/L2) = 4 C",
      close(m["max_temp_c"], 4, 4, 1e-4) and m["heat_balance"]["heat"][0]["heat_in_w"] == 2.0, m["summary"])
m = thermal(temperatures=[hold(LEFT, 100)], convection=[film("b:faces()", 25, 20)], **PAIR)
check("a film over faces() of a body leaves out the part that is bonded, and says so",
      close(m["heat_balance"]["convection"][0]["area_mm2"], 2100, 2100, 1e-6)
      and any("bonded to another body" in w for w in m["warnings"]), m["warnings"])
m = thermal(body="a", bodies=["far"], k_w_mk=50, temperatures=[hold(LEFT, 100)], mesh_mm=4)
check("a body that touches nothing and has no sink is NOT MEASURED, named",
      not m["measured"] and "far touches nothing" in m["summary"], m["summary"])

section("a face in the same plane inside another's box is not taken for it")
fresh()
ok('add_body("cup", Part.makeCylinder(20, 20).cut(Part.makeCylinder(15, 15, App.Vector(0, 0, 5)))'
   '.fuse(Part.makeCylinder(5, 16, App.Vector(0, 0, 4))))')
m = thermal(body="cup", k_w_mk=1, heat=[{"faces": 'faces(at="max z", area=(200, None))', "heat_w": 3}],
            temperatures=[hold('faces(at="min z")', 0)], mesh_mm=3)
check("the rim alone is heated (549.8 mm2), not the post's top in its middle (78.5 more)",
      close(m["heat_balance"]["heat"][0]["area_mm2"], math.pi * (400 - 225), 550, 1e-3),
      m["heat_balance"]["heat"])

section("a body of many small flats (meshed with straight-sided elements)")
fresh()
ok("pts = [App.Vector(0, 0, 0)]\n"
   "for i in range(160):\n"
   "    pts += [App.Vector(4 * i + dx, 0, z) for dx, z in ((0, 4), (2, 4), (2, 2), (4, 2))]\n"
   "pts += [App.Vector(640, 0, 0), pts[0]]\n"
   'add_body("ribs", Part.Face(Part.makePolygon(pts)).extrude(App.Vector(0, 10, 0)))')
m = thermal(body="ribs", k_w_mk=5, temperatures=[hold(SIDES[0], 20), hold(SIDES[1], 80)], mesh_mm=3,
            time_limit_s=100)
Q = 0.005 * 640 * 3 * 60 / 10
got = m["heat_balance"]["temperatures"][1]["heat_in_w"] if m.get("measured") else math.nan
check("a ribbed slab of 645 faces, 60 C across it: k A dT / L", close(got, Q, Q, 1e-4), (got, Q, m["summary"]))

section("the harness informs, it does not refuse")
fresh()
ok(BAR)
one = dict(body="bar", mesh_mm=5)
m = thermal(k_w_mk=50, heat=[{"faces": RIGHT, "heat_w": 2}], **one)
check("no temperature and no film: there is no steady state, and what to give",
      not m["measured"] and "no steady state" in m["summary"] and "convection" in m["summary"], m["summary"])
m = thermal(temperatures=[hold(LEFT, 20)], **one)
check("a missing conductivity is NOT MEASURED, named with its unit",
      not m["measured"] and "`k_w_mk` is needed (in W/(m K))" in m["summary"], m["summary"])
m = ask("thermal", k_w_mk=50, temperatures=[hold(LEFT, 20)],
        convection=[{"faces": RIGHT, "h_w_m2k": 10, "ambient_c": 0}], **one)[0]
check("a conductivity and a film with no source are USED, listed and named as estimates",
      m["measured"] and m["estimates"] == ["k_w_mk", "convection[0].h_w_m2k"]
      and "own estimate of k_w_mk" in m["summary"] and m["inputs"]["k_w_mk"]["value"] == 50, m["summary"])
check("  ...and the answer says airflow is not simulated, and nothing radiates",
      any("airflow is NOT simulated" in a for a in m["assumptions"])
      and any("no radiation" in a for a in m["assumptions"]))
m = thermal(k_w_mk=50, temperatures=[hold('faces(at="x=33")', 20)], **one)
check("a selector that matches nothing is NOT MEASURED, saying which filter emptied it",
      not m["measured"] and "x=33" in m["summary"], m["summary"])
m = thermal(k_w_mk=50, temperatures=[hold(LEFT, 20)], heat=[{"body": "lid", "heat_w": 1}], **one)
check("heat in a body that is not analysed is NOT MEASURED, naming it", not m["measured"]
      and "'lid'" in m["summary"], m["summary"])
m = thermal(k_w_mk=50, temperatures=[hold(LEFT, 20), hold(SIDES[0], 80)], **one)
check("two held faces that meet at different temperatures are solved, and the edge is warned of",
      m["measured"] and any("meet at an edge" in w for w in m["warnings"]), m["warnings"])
m = thermal(k_w_mk=50, temperatures=[hold(LEFT, 60)], **one)
check("one held face and nothing else: all of it at 60 C, no heat flowing, and the balance closes",
      m["max_temp_c"] == 60.0 == m["min_temp_c"] and m["heat_balance"]["closes"], m["summary"])
m, err = ask("thermal", k_w_mk=50)
check("a query missing its body is refused by the door every query shares", m is None and "body" in err, err)

section("convergence, asked for")
m = thermal(converge=True, convection=[film(SIDES, hf, 20)], **{**fin, "mesh_mm": 5})
cv = m["convergence"]
check("the mesh is halved, both ends' change is said, and it converged",
      cv["ran"] and cv["converged"] and cv["mesh_mm"] == [5.0, 2.5]
      and abs(cv["min_temp_change"]) < 1e-3, cv)

section("the acceptance kind on the real solver")
state = K.request("get_state")["state"]


def judge(**fields):
    items = acceptance.merge([], [dict(id="t", says="x", kind="thermal_max", limit_source=SRC,
                                       k_source=SRC, **fields)])[0]
    return acceptance.evaluate(items, state, measure=lambda q, **a: ask(q, **a)[0], held=False)[0]


HEATED = dict(k_w_mk=50, temperatures=[hold(LEFT, 20)], heat=[{"faces": RIGHT, "heat_w": 2}], **one)
r = judge(max_temp_c=70, **HEATED)
check("60 C under 70 PASSES", r.status == acceptance.PASS and "60.00 C" in r.measured, r.measured)
r = judge(max_temp_c=55, **HEATED)
check("  ...over 55 it FAILS", r.status == acceptance.FAIL, r.measured)

section("it reads and never writes")
before = fingerprint()
timeline = K.request("get_state")["state"].get("timeline")
folders = set(glob.glob(os.path.join(tempfile.gettempdir(), "athena-fem-*")))
thermal(converge=True, **HEATED)
thermal(k_w_mk=50, heat=[{"faces": RIGHT, "heat_w": 2}], **one)
check("the design's fingerprint is the same", fingerprint() == before)
check("  ...and so is its timeline", K.request("get_state")["state"].get("timeline") == timeline)
check("  ...and no temporary folder is left",
      set(glob.glob(os.path.join(tempfile.gettempdir(), "athena-fem-*"))) == folders)

raise SystemExit(report(min_checks=56))
