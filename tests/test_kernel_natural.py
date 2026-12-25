"""Air that heat alone drives, as `coupled`'s air (docs/sim/links.md) on the real kernel: `flow` with a
body held at a temperature, its `exchange` there, and a block that cools in still air as the flows at
its own temperatures say it does.

SKIPS when no kernel is installed."""
import atexit
import math
import os
import shutil
import tempfile

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_RESULT_CACHE"] = tempfile.mkdtemp(prefix="natural-cache-")
atexit.register(shutil.rmtree, os.environ["AI_CAD_RESULT_CACHE"], ignore_errors=True)

from _harness import check, report, section  # noqa: E402
from _kernel_harness import K, fresh, ok  # noqa: E402

SRC = "brief: test input"
ROOM = 20.0
AIR = dict(bodies=["block"], k_w_mk=200, source=SRC, inlet_c=ROOM, cell_mm=5, turbulence="laminar",
           domain={"box": [[-60, -60, -50], [60, 60, 130]]},
           openings=[{"side": f"{e} {a}"} for a in "xyz" for e in ("min", "max")])


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=600)
    if reply["status"] != "success":
        return {"measured": False, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


fresh()
ok('add_body("block", Part.makeBox(40, 40, 40, App.Vector(-20, -20, 0)))')


def held(t, **more):
    return ask("flow", temperatures=[{"body": "block", "temp_c": t}], exchange=True, **{**AIR, **more})


section("a block held at a temperature in still air")
gives = {}
for t in (35.0, 65.0):
    m = held(t)
    print("  ", m["summary"])
    gives[t] = m["exchange"]["w_per_k"][0][0] if m.get("measured") else math.nan
    b = m["heat_balance"]
    check(f"{t:g} C: what holds it there leaves with the air", m["settled"] and b["closes"]
          and math.isclose(b["made_w"], gives[t] * (t - ROOM), rel_tol=5e-3), b)
power = math.log(gives[65.0] / gives[35.0]) / math.log(45 / 15)
check("the W/K grows as laminar natural convection does, near the fourth root of the difference", 0.12 < power < 0.28, power)
m = held(65.0, cell_mm=8)
check("cells thicker than the warm film are said to read low", any("reads LOW" in w for w in m["warnings"])
      and m["exchange"]["w_per_k"][0][0] < 0.85 * gives[65.0], m["warnings"])
m = held(ROOM)
check("as warm as the room, it gives nothing and says so without failing", m.get("measured") and abs(m["heat_balance"]["made_w"]) < 1e-6,
      m["summary"])
m = ask("flow", heat=[{"body": "block", "heat_w": 1}], exchange=True, **AIR)
check("with no temperature said, `exchange` says how", not m.get("measured") and "temperatures" in m["summary"], m["summary"])

section("the block cools, its air solved at the temperatures it passes")
args = dict(duration_s=3000, step_s=30, time_limit_s=400, watch=["heat.block.mean"],
            runs={"air": {"query": "flow", "args": {**AIR, "temperatures": [{"body": "block", "temp_c": "=heat.block.mean"}]},
                          "grid": {"temperatures[0].temp_c": [25, 35, 50, 80]}}},
            heat={"bodies": ["block"], "k_w_mk": 200, "density_g_cm3": 2.7, "cp_j_kgk": 900, "source": SRC, "start_c": 80,
                  "air": [{"run": "air"}], "mesh_mm": 20})
m = ask("coupled", **args)
got = ((m.get("signals") or {}).get("heat.block.mean") or {}).get("end")
# by hand: one temperature throughout (its Biot number is 0.001), G as the two flows above have it
temp, joules = 80.0, 64.0 * 2.7 * 0.9
for _ in range(3000):
    temp -= gives[65.0] * ((temp - ROOM) / 45) ** power * (temp - ROOM) / joules
check("it ends where the two flows above, put in the cooling law, take it: to 1.5 % of its rise",
      got is not None and abs(got - temp) < 0.015 * 60, (got, temp, m.get("summary")))
off = (((m.get("runs") or {}).get("air") or {}).get("between_nodes") or {}).get("worst")
check("...and how far the grid is from the flow itself is said", off is not None and off < 0.05, off)

raise SystemExit(report(min_checks=8))
