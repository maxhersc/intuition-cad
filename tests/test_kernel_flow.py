"""`flow` and `cooling` on the REAL kernel (docs/sim/cooling.md): the bodies become the right
cells, fans, openings and sides stand where they are stated, and the answer agrees with a
closed form and with `cooling`'s correlations. The solver's own checks are
`test_voxel_flow.py`. SKIPS when no kernel is installed."""
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported
os.environ["AI_CAD_FREE_MEMORY_MB"] = "2500"    # what the memory guard takes to be free, on any machine

import numpy as np

from _harness import check, report, section

from _kernel_harness import K, fresh, ok  # noqa: E402

SRC = "brief: the validation case's own number"


def ask(query, **args):
    reply = K.request("measure", query=query, args={"source": SRC, **args}, timeout=600)
    if reply["status"] != "success":
        return {"measured": None, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def near(got, want, fraction):
    return got is not None and abs(got - want) <= fraction * abs(want)


section("one pitch between two fins, against `cooling`")
fresh()
# two half fins 1 mm thick, 2 mm apart, 40 tall on a 5 mm base, 60 long; symmetry either side
ok('fin = Part.makeBox(60, 0.5, 40, App.Vector(0, 0, 0))\n'
   'other = Part.makeBox(60, 0.5, 40, App.Vector(0, 2.5, 0))\n'
   'base = Part.makeBox(60, 3, 5, App.Vector(0, 0, -5))\n'
   'add_body("sink", base.fuse([fin, other]).removeSplitter())')
q = 2.0 * 0.002 * 0.04 * 3600                       # 2 m/s between the fins, m3/h
m = ask("flow", heat=[{"body": "sink", "heat_w": 1}], k_w_mk=200, inlet_c=25,
        fans=[{"side": "min x", "box": [[0, 0.5, 0], [0, 2.5, 40]], "flow_m3_h": q}],
        openings=[{"side": "max x", "box": [[60, 0.5, 0], [60, 2.5, 40]]}],
        sides={"min y": "symmetry", "max y": "symmetry"}, cell_mm=[2, 0.25, 2.5], time_limit_s=60)
c = ask("cooling", shape="fins", heat_w=20, inlet_c=25, k_w_mk=200, length_mm=60, width_mm=61,
        fin_height_mm=40, fin_mm=1, count=21, base_mm=5, flow_m3_h=q * 20)
check("the flow settles, its heat balances and the sink is the right size in cells", m.get("settled")
      and m["heat_balance"]["closes"] and near(m["bodies"][0]["volume_in_cells"], 1, 0.01), m["summary"])
rise = [m["max_temp_c"] - 25, c["base_c"] - 25]
check("the base's rise agrees with the correlation's to 15 %", near(rise[0], rise[1], 0.15), rise)
drop = [m["fans"][0]["pressure_rise_pa"], c["pressure_pa"]]
check("so does the pressure, to 25 % (the correlation counts entrance and exit apart)",
      near(drop[0], drop[1], 0.25), drop)
check("the air leaves as warm as its heat makes it", near(m["outlet_c"] - 25, c["outlet_c"] - 25, 0.02),
      (m["outlet_c"], c["outlet_c"]))

section("a box with a fan on its curve, two hot blocks in a row")
fresh()
ok('add_body("cpu1", Part.makeBox(40, 40, 20, App.Vector(60, 30, 0)))\n'
   'add_body("cpu2", Part.makeBox(40, 40, 20, App.Vector(140, 30, 0)))\n'
   'add_body("tiny", Part.makeBox(0.2, 0.2, 0.2, App.Vector(20, 10, 10)))')
BOX = dict(bodies=["cpu1", "cpu2"], domain={"box": [[0, 0, 0], [220, 100, 40]]}, inlet_c=25, k_w_mk=200,
           heat=[{"body": "cpu1", "heat_w": 15}, {"body": "cpu2", "heat_w": 15}],
           openings=[{"side": "max x"}], cell_mm=5, time_limit_s=60)
FAN = {"name": "intake", "side": "min x", "curve": {"points": [[0, 40], [40, 0]], "source": SRC}}
m = ask("flow", **BOX, fans=[FAN], planes=[{"axis": "x", "at_mm": 100}],
        probes=[[80, 50, 10], [30, 50, 30], [500, 0, 0]])
f = m["fans"][0]
check("the fan sits on its curve", near(40 - f["pressure_rise_pa"], f["flow_m3_h"], 0.02), f)
check("both blocks make 15 W and the air takes 30", m["heat_balance"]["made_w"] == 30
      and m["heat_balance"]["closes"], m["heat_balance"])
p = m["probes"]
check("a probe says what it is in", p[0]["in"] == "cpu1" and p[1]["in"] == "the fluid"
      and p[1]["velocity_m_s"][0] > 0 and p[2].get("outside_the_domain"), p)
check("what crosses a plane, less what comes back, is what the fan drives", near(
    m["planes"][0]["forward_m3_h"] - m["planes"][0]["back_m3_h"], f["flow_m3_h"], 1e-3), m["planes"])
slow = ask("flow", **BOX, fans=[{**FAN, "curve": {"points": [[0, 40], [10, 0]], "source": SRC}}])
check("a smaller fan leaves them hotter", slow["max_temp_c"] > m["max_temp_c"] + 10,
      (slow["max_temp_c"], m["max_temp_c"]))
lost = ask("flow", **{**BOX, "bodies": ["cpu1", "cpu2", "tiny"]}, fans=[FAN])
check("a body smaller than a cell is said to be lost", any(
    w.startswith("tiny is lost") for w in lost["warnings"]), lost["warnings"])
clogged = ask("flow", **BOX, fans=[FAN], resistances=[
    {"box": [[180, 0, 0], [200, 100, 40]], "pressure_pa": 60, "at_speed_m_s": 1}])
check("a filter in the way moves the fan along its curve", clogged["fans"][0]["flow_m3_h"]
      < 0.9 * f["flow_m3_h"], (clogged["fans"][0], f))

section("still air")
m = ask("flow", bodies=["cpu1"], domain={"box": [[40, 10, -40], [120, 90, 100]]}, inlet_c=25, k_w_mk=200,
        heat=[{"body": "cpu1", "heat_w": 3}], sides={s: "open" for s in (
            "min x", "max x", "min y", "max y", "min z", "max z")}, cell_mm=5, time_limit_s=60)
h = m["bodies"][0].get("mean_h_w_m2k")
check("a warm block in still air: h of 4 to 10", m["measured"] and h and 4 < h < 10
      and m["heat_balance"]["closes"], (m["summary"], m["warnings"]))

section("what is missing is asked for")
for change, words in (({"inlet_c": None}, "`inlet_c` is needed"), ({"openings": None}, "somewhere to leave"),
                      ({"fans": [{"side": "left", "flow_m3_h": 1}]}, "side of the domain"),
                      ({"heat": [{"body": "gpu", "heat_w": 1}]}, "'gpu'"), ({"cell_mm": 0.5}, "larger `cell_mm`"),
                      ({"k_w_mk": None}, "`k_w_mk` is needed"),
                      ({"fans": [{"side": "min x"}]}, "needs `flow_m3_h`")):
    args = {**BOX, "fans": [FAN], **change}
    m = ask("flow", **{k: v for k, v in args.items() if v is not None})
    check(f"  {change}", m["measured"] is False and words in m["summary"], m["summary"])

section("`detail` and `moving`: two blocks 10 mm square over a moving floor, Reynolds 100")
# Front. Mech. Eng. 2025, 10.3389/fmech.2025.1727981: drag 1.92 and 0.229, lift 0.586 and 0.326
fresh()
ok('add_body("front", Part.makeBox(10, 10, 10, App.Vector(0, 0, 5)))\n'
   'add_body("back", Part.makeBox(10, 10, 10, App.Vector(15, 0, 5)))')
NU, RHO = 1.5e-5, 1.2
SPEED = 100 * NU / 0.01
AIR = {"name": "air", "density_kg_m3": RHO, "viscosity_pa_s": NU * RHO, "conductivity_w_mk": 0.026, "cp_j_kgk": 1006,
       "source": SRC}


def tunnel(x0=-100, x1=435, top=95, **more):
    return ask("flow", **{**dict(
        domain={"box": [[x0, 0, 0], [x1, 10, top]]}, inlet_c=25, fluid=AIR, turbulence="laminar",
        fans=[{"side": "min x", "flow_m3_h": SPEED * 0.01 * top / 1000 * 3600}], openings=[{"side": "max x"}],
        sides={"min y": "symmetry", "max y": "symmetry", "max z": "symmetry"},
        moving=[{"side": "min z", "velocity_m_s": [SPEED, 0, 0]}], cell_mm=[10, 5, 10], time_limit_s=120), **more})


def coefficients(m, name):
    row = next(r for r in m["bodies"] if r["body"] == name)
    return [v / (0.5 * RHO * SPEED ** 2 * 1e-4) for v in row["force_n"]]


FINE = [1, 5, 1]
both = tunnel(detail=[{"body": "front", "cell_mm": FINE}, {"body": "back", "cell_mm": FINE}])
check("it settles", both["measured"] and both["settled"], both["summary"])
c = coefficients(both, "front"), coefficients(both, "back")
check("the published drag and lift: 6 % and 15 % in front, 0.04 behind", near(c[0][0], 1.92, 0.06)
      and near(c[0][2], 0.586, 0.15) and abs(c[1][0] - 0.229) < 0.04 and abs(c[1][2] - 0.326) < 0.04, c)
check("no `k_w_mk` is asked for where nothing makes heat, and no heat is judged", both["heat_balance"]["closes"]
      and not both["estimates"] and "hottest" not in both["summary"], both["estimates"])
rows = {r["body"]: r for r in both["convergence"]["bodies"]}
check("each body has its own error and verdict, without `converge` being asked", set(rows) == {"front", "back"}
      and all(r["verdict"] in ("good", "rough", "not to be used") and len(r["force_good_to_n"]) == 3
              for r in rows.values()), rows)
check("small cells where asked, wide ones elsewhere", both["grid"]["cell_mm"][0] < 1.1
      and both["grid"]["largest_cell_mm"][0] > 7, both["grid"])
one = tunnel(cell_mm=[4, 5, 4], detail=[{"body": "back", "cell_mm": FINE}])
said = " ".join(one["warnings"])
check("a fine body in a rough one's wake is said to be, with the box that would refine it",
      "back stands in what front leaves behind it" in said and '"box"' in said, one["warnings"])
wake = tunnel(cell_mm=[4, 5, 4], detail=[{"body": "back", "cell_mm": FINE, "wake": True}])
check("`wake` makes the way between finer, and it is no longer said", any(
    r["what"] == "wake of front before back" for r in wake["detail"])
      and "leaves behind it" not in " ".join(wake["warnings"]), (wake.get("detail"), wake["warnings"]))
near_by = dict(x0=-40, x1=80, top=50)
even = tunnel(**near_by, cell_mm=FINE, converge=False)
uneven = tunnel(**near_by, cell_mm=[4, 5, 4], converge=False, detail=[
    {"box": [[-3, 0, 0], [30, 10, 20]], "cell_mm": FINE}])
a, b = (np.array([coefficients(m, n) for n in ("front", "back")]) for m in (even, uneven))
check("even cells and uneven ones give the same forces, to 0.04", even["settled"] and uneven["settled"]
      and np.abs(a - b).max() < 0.04, (a.tolist(), b.tolist()))
check("  with fewer cells", np.prod(uneven["grid"]["cells"]) < 0.45 * np.prod(even["grid"]["cells"]),
      (uneven["grid"]["cells"], even["grid"]["cells"]))
picked = tunnel(**near_by, cell_mm=[4, 5, 4], converge=False, detail=[
    {"faces": "back:faces(at=\"min x\")", "cell_mm": [0.5, 5, 1]}])
check("faces can be named", picked["measured"] and picked["detail"][0]["box"][0][0] == 15
      and picked["detail"][0]["box"][1][0] == 15 and picked["grid"]["cell_mm"][0] < 0.55, picked.get("detail"))

section("parts that turn, and a belt")
fresh()
ok('add_body("wheel", Part.makeCylinder(5, 10, App.Vector(0, 0, 20), App.Vector(0, 1, 0)))\n'
   'add_body("paddle", Part.makeBox(10, 10, 4, App.Vector(30, 0, 18)))\n'
   'add_body("belt", Part.makeBox(20, 10, 5, App.Vector(60, 0, 0)))')
RPM = SPEED / 0.005 * 60 / (2 * np.pi)
turn = tunnel(x1=120, top=60, cell_mm=[2, 5, 2], converge=False, moving=[
    {"body": "wheel", "rpm": RPM, "axis": "+y"}, {"body": "paddle", "rpm": RPM, "axis": "+y"},
    {"faces": "belt:faces(at=\"max z\")", "velocity_m_s": [-SPEED, 0, 0]}],
    detail=[{"body": "wheel", "cell_mm": FINE}], probes=[[70, 5, 5.5]])
# settled or not, it is the same skin: a few steps are enough to be told of it
two = tunnel(x1=120, top=60, cell_mm=[3, 5, 3], detail=[{"body": "wheel", "level": "coarse"}], max_iterations=50)
rows = {r["body"]: r for r in two["convergence"]["bodies"]}
check("a round body's verdict says its staircase is on both grids; a block's does not",
      rows["wheel"]["slanted_share"] > 0.5 and rows["wheel"]["verdict"] != "good"
      and "slanted_share" not in rows["paddle"], rows)
by = {r["what"]: r for r in turn.get("moving", [])}
wheel = by.get("wheel", {})
check("a wheel turns about its centre of mass unless `at` says, and is braked by the fluid",
      wheel.get("round") is True and np.allclose(wheel["at_mm"], [0, 5, 20], atol=0.01)
      and wheel["fluid_torque_nm"] < 0 < wheel["drive_w"], turn.get("moving") or turn["summary"])
lift = turn["bodies"][0]["force_n"][2]
check("turning over the top with the wind, it is lifted", lift > 0, lift)
check("a part that is not round about its axis is said to be only roughly right", by["paddle"]["round"] is False
      and any("paddle is not round" in w for w in turn["warnings"]), turn["warnings"])
check("the belt drags the air over it backward", turn["probes"][0]["velocity_m_s"][0] < 0, turn["probes"])
for change, words in (
        ({"moving": [{"side": "min z", "velocity_m_s": [0, 0, 1]}]}, "a side runs along itself"),
        ({"moving": [{"side": "max x", "velocity_m_s": [0, 1, 0]}]}, "not a wall anywhere"),
        ({"moving": [{"body": "wheel", "rpm": 100}]}, "needs `axis`"),
        ({"moving": [{"body": "wheel"}]}, "needs `velocity_m_s`"),
        ({"detail": [{"body": "wheel"}]}, "needs `cell_mm`, or a `level`"),
        ({"detail": [{"body": "wing", "level": "fine"}]}, "'wing'")):
    m = tunnel(x1=120, top=60, **change)
    check(f"  {change}", m["measured"] is False and words in m["summary"], m["summary"])

section("the limits a caller raises")
m = tunnel(x1=120, top=60, cell_mm=[0.5, 0.5, 0.5])
check("more cells than the default is not solved, and `max_cells` and the cost are said", m["measured"] is False
      and "`max_cells`" in m["summary"] and "GB" in m["summary"], m["summary"])
m = tunnel(x1=120, top=60, cell_mm=[0.5, 0.5, 0.5], max_cells=2_000_000, max_iterations=2)
check("raised, what would not fit in the free memory is still not begun", m["measured"] is False
      and "memory" in m["summary"], m["summary"])
m = tunnel(x1=120, top=60, cell_mm=[1, 0.6, 1], max_cells=250_000, max_iterations=10)
check("raised, it runs, stops after `max_iterations`, says it had not settled, and what it cost", m["measured"]
      and np.prod(m["grid"]["cells"]) > 200_000 and m["grid"]["steps"] == 10 and not m["settled"]
      and "NOT SETTLED" in m["summary"] and m["cost"]["cells"] > 200_000, (m["summary"], m.get("cost")))
raise SystemExit(report(min_checks=43))
