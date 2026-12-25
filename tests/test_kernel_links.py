"""What one solver gives another, on the REAL kernel (docs/sim/links.md): the weight `stress`
puts on a solid, air's pressure on a stressed body. SKIPS when no kernel is installed."""
import os
import shutil
import tempfile
from pathlib import Path

HOME = Path(tempfile.mkdtemp(prefix="athena-links-test-"))
os.environ["AI_CAD_AIRFLOW_HOME"] = str(HOME)
os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported
os.environ["AI_CAD_FREE_MEMORY_MB"] = "2500"

from _harness import check, report, section

from _kernel_harness import K, fresh, ok  # noqa: E402

SRC = "brief: the validation case's own number"
LEFT, RIGHT = 'faces(at="min x")', 'faces(at="max x")'
STEEL = dict(E_gpa=200, poisson=0.3, source=SRC)


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=900)
    if reply["status"] != "success":
        return {"measured": None, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def near(got, want, fraction):
    return got is not None and abs(got - want) <= fraction * abs(want)


section("a solid with one face wrapped round it weighs what it weighs")
fresh()
ok('import math\n'
   'half = [(50 * (1 - math.cos(math.pi * i / 20))) for i in range(21)]\n'
   'def t(x):\n'
   '    x = x / 100\n'
   '    return 60 * (0.2969 * x ** 0.5 - 0.1260 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1015 * x ** 4)\n'
   'pts = [App.Vector(x, 0, t(x)) for x in reversed(half)] + [App.Vector(x, 0, -t(x)) for x in half[1:]]\n'
   's = Part.BSplineCurve(); s.interpolate(pts)\n'
   'add_body("wing", Part.Face(Part.Wire([s.toShape(), Part.makeLine(pts[-1], pts[0])])).extrude(App.Vector(0, 200, 0)))')
m = ask("stress", body="wing", fixed='faces(at="min y")', gravity=True, density_g_cm3=2.7, mesh_mm=6, **STEEL)
check("the load is the weight the mesh itself carries, to 1 %",
      m["measured"] and near(-m["applied_n"][2], m["reaction_n"][2], 0.01), m["summary"])
modes = ask("modal", body="wing", fixed='faces(at="min y")', density_g_cm3=2.7, mesh_mm=8, modes=1, **STEEL)
check("and `modal` states the same mass", modes["measured"] and near(
    modes["mass_g"] * 9.80665e-3, -m["applied_n"][2], 1e-3), (modes.get("mass_g"), m["applied_n"]))

section("a stream's push on a plate, from `flow` to `stress`")
fresh()
ok('add_body("plate", Part.makeBox(4, 60, 100, App.Vector(100, 70, 0)))\n'
   'add_body("post", Part.makeBox(20, 20, 10, App.Vector(92, 90, -10)))')
STREAM = dict(bodies=["plate"], domain={"box": [[0, 0, 0], [350, 200, 200]]}, inlet_c=20, source=SRC,
              fans=[{"side": "min x", "flow_m3_h": 0.2 * 0.2 * 10 * 3600}], openings=[{"side": "max x"}],
              cell_mm=10, detail=[{"body": "plate", "cell_mm": [2, 5, 5]}], converge=False, time_limit_s=100)
HELD = dict(body="plate", fixed='faces(at="min z")', loads=[{"from": "flow"}], mesh_mm=6, **STEEL)
none = ask("stress", **HELD)
check("before any flow it is NOT MEASURED, and says to run one", none["measured"] is False
      and "run `flow` first" in none["summary"], none["summary"])
f = ask("flow", **STREAM)
push = f["bodies"][0]["force_n"]
print("  ", f["summary"])
m = ask("stress", **HELD)
row = (m.get("fluid_load") or [{}])[0]
check("the whole force of the flow reaches the plate and its support", m["measured"]
      and all(abs(a - b) < 2e-4 * push[0] for a, b in zip(m["applied_n"], push))
      and m["reaction_minus_applied_n"] < 1e-3 * push[0], (push, m["applied_n"], m["reaction_n"]))
check("  ...its moment too, with next to nothing added to keep it", row["moment_lost_nmm"] < 1e-9 * abs(row["moment_nmm"][1])
      and row["added_to_keep_the_moment"] < 0.02, row)
even = ask("stress", **{**HELD, "loads": [{"faces": LEFT, "force_n": push}]})
arm = (row["moment_nmm"][1] + 102 * push[2]) / push[0]
ratio = m["max_displacement_mm"] / even["max_displacement_mm"]
print(f"   the push acts {arm:.1f} mm up the 100 mm plate; its tip moves {ratio:.3f} of what an even push gives")
check("a push that acts higher than the middle bends it more than an even one, and lower less",
      (ratio > 1) == (arm > 50) and 0.7 < ratio < 1.4, (arm, ratio))
check("the flow's own warnings come along", any(w.startswith("flow: ") for w in m["warnings"]), m["warnings"])
b = ask("buckling", body="plate", fixed='faces(at="min z")', loads=[{"from": "flow"}], modes=1, mesh_mm=6, **STEEL)
check("`buckling` takes it too", b["measured"] and near(b["applied_n"][0], push[0], 1e-3), b["summary"])
two = ask("stress", **{**HELD, "bodies": ["post"], "fixed": 'post:faces(at="min z")'})
check("a body that was not in the flow is said to have no load from it", two["measured"]
      and any("post: not in that flow" in w for w in two["warnings"]), two["warnings"])
half = ask("flow", **{**STREAM, "domain": {"box": [[0, 100, 0], [350, 200, 200]]},
                      "fans": [{"side": "min x", "flow_m3_h": 0.1 * 0.2 * 10 * 3600}], "sides": {"min y": "symmetry"}})
m = ask("stress", **HELD)
check("half of it beside a symmetry side loads the whole plate, evenly left and right", near(
    m["applied_n"][0], 2 * half["bodies"][0]["force_n"][0], 1e-3) and abs(m["applied_n"][1]) < 1e-6 * m["applied_n"][0]
    and near(m["applied_n"][0], push[0], 0.02), (half["bodies"][0]["force_n"], m["applied_n"], push))
ok('model.get_body("plate").Shape = (Part.makeBox(4, 60, 100, App.Vector(100, 70, 0)).cut(Part.makeBox(2, 50, 90, App.Vector(101, 75, 5))))')
m = ask("stress", **{**HELD, "mesh_mm": 3})
check("made hollow since, it still takes the load on its outside, and that is said", m["measured"] and near(
    m["applied_n"][0], 2 * half["bodies"][0]["force_n"][0], 1e-3) and any("has changed since" in w for w in m["warnings"]),
    m["warnings"][:3])

section("the fitted engine's skin, where OpenFOAM is found")
fresh()
ok('add_body("front", Part.makeBox(10, 10, 10, App.Vector(0, 0, 5)))\n'
   'add_body("back", Part.makeBox(10, 10, 10, App.Vector(15, 0, 5)))')
speed = 100 * 1.5e-5 / 0.01
f = ask("flow", engine="fitted", source=SRC, cores=2, minutes=20, time_limit_s=60, converge=False, inlet_c=25,
        domain={"box": [[-100, 0, 0], [435, 10, 95]]}, turbulence="laminar", cell_mm=4,
        fluid={"name": "air", "density_kg_m3": 1.2, "viscosity_pa_s": 1.8e-5, "conductivity_w_mk": 0.026, "cp_j_kgk": 1006,
               "source": SRC}, fans=[{"side": "min x", "flow_m3_h": speed * 0.01 * 0.095 * 3600}], openings=[{"side": "max x"}],
        sides={"min y": "symmetry", "max y": "symmetry", "max z": "symmetry"},
        moving=[{"side": "min z", "velocity_m_s": [speed, 0, 0]}])
while f.get("status") == "RUNNING":
    f = ask("flow", job=f["job"]["id"], time_limit_s=60)
if not f["measured"] and "OpenFOAM" in f["summary"]:
    print("   no OpenFOAM here: not run")
else:
    push = f["bodies"][0]["force_n"]
    LOAD = dict(body="front", fixed='faces(at="min z")', mesh_mm=2, **STEEL)
    m = ask("stress", loads=[{"from": "flow"}], **LOAD)
    check("its pressure and friction reach the body whole", m["measured"] and all(
        abs(a - b) < 1e-3 * max(map(abs, push)) for a, b in zip(m["fluid_load"][0]["force_n"], push)),
        (push, m.get("fluid_load") or m["summary"]))
    ask("flow", bodies=["back"], domain={"margin_mm": 30}, inlet_c=20, source=SRC, cell_mm=5, converge=False, time_limit_s=30,
        fans=[{"side": "min x", "flow_m3_h": 20}], openings=[{"side": "max x"}])
    last = ask("stress", loads=[{"from": "flow"}], **LOAD)
    by_id = ask("stress", loads=[{"from": "flow", "job": f["job"]["id"]}], **LOAD)
    check("a later flow is then the last one, and the run is still there by its `job`", last["measured"] is False
          and by_id["measured"] and by_id["applied_n"] == m["applied_n"], (last["summary"], by_id["summary"]))
shutil.rmtree(HOME, ignore_errors=True)

raise SystemExit(report(min_checks=11))
