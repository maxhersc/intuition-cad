"""`thermal` past the plain steady problem, on the REAL kernel (docs/sim/cooling.md):
contact resistance, radiation, streams, conductivity by direction, temperature and infill,
and time. The solver's own closed forms are `test_heat_solver.py`; here the stated faces,
bodies and sources reach it as meant, and it agrees with CalculiX on one problem.
SKIPS when no kernel is installed."""
import math
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

from _kernel_harness import K, fresh, ok  # noqa: E402

SRC = "brief: the validation case's own number"
LEFT, RIGHT = 'faces(at="min x")', 'faces(at="max x")'
SIDES = [f'faces(at="{s}")' for s in ("min y", "max y", "min z", "max z")]


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=600)
    if reply["status"] != "success":
        return {"measured": None, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def thermal(**args):
    return ask("thermal", **{"source": SRC, **args})


def near(got, want, tol):
    return got is not None and abs(got - want) <= tol


fresh()
ok('add_body("a", Part.makeBox(50, 10, 10))\n'
   'add_body("b", Part.makeBox(50, 10, 10, App.Vector(50, 0, 0)))\n'
   'add_body("far", Part.makeBox(5, 5, 5, App.Vector(300, 0, 0)))')
PAIR = dict(body="a", bodies=["b"], k_w_mk=50, mesh_mm=4,
            temperatures=[{"faces": LEFT, "temp_c": 20}], heat=[{"faces": "b:" + RIGHT, "heat_w": 2}])

section("the same problem on CalculiX and on the kernel's own solver")
FIN = dict(body="a", k_w_mk=20, mesh_mm=4, temperatures=[{"faces": LEFT, "temp_c": 100}],
           heat=[{"body": "a", "heat_w": 1}],
           convection=[{"faces": SIDES, "h_w_m2k": 80, "ambient_c": 20}], probes=[[25, 5, 5]])
ccx, own = thermal(**FIN), thermal(**{**FIN, "k_w_mk": [20, 20, 20.0000001]})
check("one ran on each", (ccx["mesh"]["solver"], own["mesh"]["solver"]) == ("ccx", "own"))
check("the coldest point, a probe and the heat through the held face agree",
      near(own["min_temp_c"], ccx["min_temp_c"], 0.002)
      and near(own["probes"][0]["temp_c"], ccx["probes"][0]["temp_c"], 0.002)
      and near(own["heat_balance"]["temperatures"][0]["heat_in_w"],
               ccx["heat_balance"]["temperatures"][0]["heat_in_w"], 0.002)
      and own["heat_balance"]["closes"],
      [(m["min_temp_c"], m["probes"][0]["temp_c"], m["heat_balance"]["temperatures"][0]["heat_in_w"])
       for m in (ccx, own)])

section("a joint that resists")
m = thermal(contacts=[{"bodies": ["a", "b"], "r_m2k_w": 2e-4}], **PAIR)
row = m["heat_balance"]["contacts"][0]
check("2 W across 1 cm2 of 2e-4 m2 K/W drops 4 C, on top of the bars' 40", near(
    m["max_temp_c"], 64, 1e-3) and near(row["mean_drop_c"], 4, 1e-3) and near(row["heat_w"], 2, 1e-4),
    (m["max_temp_c"], row))
paste = thermal(contacts=[{"bodies": ["b", "a"], "k_w_mk": 5, "thickness_mm": 1}], **PAIR)
check("1 mm of k 5 is the same joint, whichever body is named first",
      near(paste["max_temp_c"], 64, 1e-3), paste["summary"])
check("the answer no longer says that joint is perfect", not any(
    "BONDED where they touch" in a for a in m["assumptions"]))
m = thermal(**{**PAIR, "bodies": ["b", "far"]}, contacts=[{"bodies": ["a", "far"], "r_m2k_w": 1e-4}])
check("bodies that share no face have no joint: NOT MEASURED, named",
      m["measured"] is False and "share no face" in m["summary"], m["summary"])
# in `stress`: ends held along the bar only, so the stress is the mean rise's: bars at a mean of
# 30 and 34 + the joint's 4 C drop hotter than 20 at the cold end
ROLL = [{"faces": f, "directions": d} for f, d in (
    ([LEFT, "b:" + LEFT], "x"), (['faces(at="min y")', 'b:faces(at="min y")'], "y"),
    (['faces(at="min z")', 'b:faces(at="min z")'], "z"))]
ROLL[0]["faces"] = LEFT
ENDS = ROLL + [{"faces": "b:" + RIGHT, "directions": "x"}]


def joined(contacts, **more):
    return ask("stress", **{**dict(
        body="a", bodies=["b"], supports=ENDS, fixed=[], E_gpa=200, poisson=0.3, source=SRC, mesh_mm=4,
        probes=[[25, 5, 5], [75, 5, 5]], thermal={
            **{k: PAIR[k] for k in ("k_w_mk", "temperatures", "heat")}, "expansion_per_k": 1e-5,
            "reference_c": 20, "contacts": contacts}), **more})


JOINT = [{"bodies": ["a", "b"], "r_m2k_w": 2e-4}]
bonded, m = joined([]), joined(JOINT)
s = [[p["s_xx_mpa"] for p in x["probes"]] for x in (bonded, m)]
check("held at its ends the pair carries E alpha times its mean rise: 20 C with no resistance, 22 with",
      all(near(v, -40, 0.02) for v in s[0]) and all(near(v, -44, 0.02) for v in s[1]), s)
check("  ...the drop is in its answer, and each side has its own temperature", near(
    m["thermal"]["heat_balance"]["contacts"][0]["mean_drop_c"], 4, 1e-3)
    and any("temperature on each side" in a for a in m["assumptions"]), m["thermal"]["heat_balance"])
free = joined(JOINT, supports=ROLL)
grown = free["max_displacement_mm"]
flat = max(abs(p["von_mises_mpa"]) for p in free["probes"])
far = max(free["probes"], key=lambda p: p["node_mm"][0])
along = far["node_mm"][0] - 50        # the node that was read, which differs from mesh to mesh; b is 24 C up at the joint, 0.4 C/mm on
check("let go, it grows by the two bars' own rises, 0.022 mm along it, with no stress away from the joint",
      abs(far["displacement_mm"][0] - 1e-5 * (10 * 50 + 24 * along + 0.2 * along ** 2)) < 1e-4
      and flat < 0.1 and grown > 0.022, (free["probes"], grown))
heavy = joined(JOINT, supports=[], fixed=[LEFT, "b:" + RIGHT], gravity=True, density_g_cm3=8)
check("its weight comes back whole through supports that meet the joint's edge",
      near(heavy["reaction_minus_applied_n"], 0, 1e-3), heavy["summary"])
on_rollers = joined(JOINT, gravity=True, density_g_cm3=8)
check("  ...and through rollers under both sides of it", near(
    on_rollers["reaction_minus_applied_n"], 0, 1e-3), on_rollers["summary"])

section("radiation")
m = thermal(body="far", k_w_mk=400, mesh_mm=2.5, heat=[{"body": "far", "heat_w": 0.1}],
            radiation=[{"faces": "faces()", "emissivity": 0.9, "ambient_c": 25}])
want = (0.1 / (0.9 * 5.670374419e-8 * 150e-6) + 298.15 ** 4) ** 0.25 - 273.15
check(f"0.1 W off a 5 mm cube by radiation alone: {want:.2f} C", near(m["max_temp_c"], want, 0.02)
      and m["heat_balance"]["closes"], m["summary"])
m = ask("stress", body="far", fixed=[], supports=[
    {"faces": 'faces(at="min x")', "directions": ["x"]}, {"faces": 'faces(at="min y")', "directions": ["y"]},
    {"faces": 'faces(at="min z")', "directions": ["z"]}], E_gpa=200, poisson=0.3, source=SRC, mesh_mm=2.5,
        thermal={"k_w_mk": 400, "heat": [{"body": "far", "heat_w": 0.1}], "expansion_per_k": 1e-5,
                 "reference_c": 25, "radiation": [{"faces": "faces()", "emissivity": 0.9,
                                                   "ambient_c": 25}]})
check("and `stress` takes it: free, it grows by alpha dT along each side",
      m.get("measured") and near(m["max_displacement_mm"], 5e-5 * (want - 25) * math.sqrt(3), 2e-5),
      m["summary"])

section("one stream past two bodies")
m = thermal(body="a", bodies=["b"], k_w_mk=400, mesh_mm=5, contacts=[
    {"bodies": ["a", "b"], "r_m2k_w": 10}], heat=[{"body": "a", "heat_w": 2}, {"body": "b", "heat_w": 2}],
    streams=[{"faces": SIDES + ["b:" + s for s in SIDES], "h_w_m2k": 100, "inlet_c": 20,
              "flow_m3_h": 0.72, "direction": "+x"}])
row = m["heat_balance"]["streams"][0]
capacity = 101325 / (287.05 * 293.15) * 0.72 / 3600 * 1006
check(f"4 W into 0.72 m3/h of air leaves at {20 + 4 / capacity:.2f} C",
      near(row["outlet_c"], 20 + 4 / capacity, 0.01), row)
hot = {r["body"]: r["max_temp_c"] for r in m["bodies"]}
check("the second body runs hotter: it is given the first one's air", near(
    hot["b"] - hot["a"], 2 / capacity, 1.0), hot)
m = thermal(body="a", bodies=["b"], k_w_mk=400, mesh_mm=5, heat=[{"body": "a", "heat_w": 2}],
            convection=[{"faces": "faces()", "h_w_m2k": 9, "ambient_c": 20}],
            streams=[{"faces": SIDES, "h_w_m2k": 100, "inlet_c": 20, "flow_m3_h": 0.72,
                      "direction": "-x"}])
check("a face in a stream takes no second film, and it is said", any(
    "already in an earlier `streams`" in w for w in m["warnings"]) and near(
    m["heat_balance"]["convection"][0]["area_mm2"], 100, 1e-3), m["warnings"])

section("conductivity by direction, temperature and infill")
one = dict(body="a", mesh_mm=5, temperatures=[{"faces": LEFT, "temp_c": 20}],
           heat=[{"faces": RIGHT, "heat_w": 2}])
m = thermal(k_w_mk=[25, 1, 1], **one)
check("[25, 1, 1] along X is k 25: 60 C", near(m["max_temp_c"], 60, 1e-3) and
      {"k_w_mk.x", "k_w_mk.y", "k_w_mk.z"} <= set(m["inputs"]), m["inputs"])
m = thermal(k_w_mk={"table": [[0, 25], [100, 25]]}, **one)
check("a table that does not change is a number", near(m["max_temp_c"], 60, 1e-3), m["summary"])
m = thermal(k_w_mk={"table": [[20, 25], [120, 50]]}, **one)
# theta = T' + T'^2 / 200 with T' = T - 20, and k0 theta = q L = 1000
want = 20 + 100 * (-1 + math.sqrt(1 + 40 / 50))
check(f"k doubling over 100 C: {want:.2f} C", near(m["max_temp_c"], want, 0.01), m["max_temp_c"])
solid, core = thermal(k_w_mk=0.2, **one), thermal(k_w_mk=0.2, infill={"percent": 20, "wall_mm": 1.2}, **one)
check("a printed bar of 20 % infill conducts less than a solid one, more than its core alone",
      1.3 < (core["max_temp_c"] - 20) / (solid["max_temp_c"] - 20) < 7
      and "infill.k_w_mk" in core["estimates"], (solid["max_temp_c"], core["max_temp_c"]))

section("time")
CUBE = dict(body="far", k_w_mk=400, mesh_mm=2.5, density_g_cm3=8, cp_j_kgk=500)
TAU = 8000 * 500 * 125e-9 / (50 * 150e-6)                       # 0.5 J/K over 0.0075 W/K
film = [{"faces": "faces()", "h_w_m2k": 50, "ambient_c": 20}]
m = thermal(convection=film, heat=[{"body": "far", "heat_w": 0.15}],
            transient={"duration_s": TAU, "start_c": 20}, probes=[[302, 2, 2]], **CUBE)
want = 20 + 20 * (1 - math.exp(-1))
check(f"after one time constant ({TAU:.1f} s) it is {want:.2f} C, on its way to 40",
      near(m["max_temp_c"], want, 0.01) and m["transient"]["still_rising"]
      and near(m["probes"][0]["history"][-1][1], want, 0.01), m["summary"])
check("  ...what went in went out or was stored", m["heat_balance"]["closes"]
      and near(m["heat_balance"]["in_j"], 0.15 * TAU, 1e-3), m["heat_balance"])
m = thermal(heat=[{"body": "far", "heat_w": 1}], **CUBE,
            transient={"duration_s": 20, "start_c": 20, "limit_c": 29,
                       "heat_schedule": [[0, 1], [5, 0]], "repeat_s": 10})
t = m["transient"]
check("1 W for 5 s in every 10 into 0.5 J/K, nothing leaving: 40 C, and past 29 C from 4.5 s",
      near(t["peak_c"], 40, 0.05) and near(t["bodies"][0]["over_limit_from_s"], 4.6, 0.2)
      and not m["warnings"][0].startswith("the heat"), t["bodies"][0])
m = thermal(convection=film, heat=[{"body": "far", "heat_w": 0.15}], **CUBE,
            transient={"duration_s": 60, "start_c": "steady", "heat_schedule": [[0, 1], [1, 2], [6, 1]]})
want = 40 + 20 * (1 - math.exp(-5 / TAU))
check(f"a 5 s doubling from the steady state peaks at {want:.2f} C at 6 s",
      near(m["max_temp_c"], want, 0.05) and near(m["transient"]["peak_at_s"], 6, 0.3), m["summary"])
m = thermal(convection=film, transient={"duration_s": 5, "start_c": 50}, body="far", k_w_mk=400,
            density_g_cm3=8)
check("no heat capacity: NOT MEASURED, naming it", m["measured"] is False and "cp_j_kgk" in m["summary"],
      m["summary"])

raise SystemExit(report(min_checks=25))
