"""`flow` and `cooling` on the REAL kernel (docs/sim/cooling.md): the bodies become the right
cells, fans, openings and sides stand where they are stated, and the answer agrees with a
closed form and with `cooling`'s correlations. The solver's own checks are
`test_voxel_flow.py`. SKIPS when no kernel is installed."""
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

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
raise SystemExit(report(min_checks=19))
