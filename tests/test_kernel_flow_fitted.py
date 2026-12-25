"""`flow(engine="fitted")` on the REAL kernel (docs/sim/fitted-airflow.md): what it says with no
engine on the machine, what it refuses, and, where OpenFOAM is found, small cases with a
published or closed-form answer, moving walls, a fan on its curve, the box engine beside it,
the end of its minutes and a stop. Without OpenFOAM only the first part runs. SKIPS when no
kernel is installed."""
import math
import os
import shutil
import tempfile
from pathlib import Path

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported
HOME = Path(tempfile.mkdtemp(prefix="athena-fitted-test-"))
FOUND = os.environ.get("AI_CAD_OPENFOAM")
USUAL = os.environ.get("AI_CAD_AIRFLOW_HOME")
os.environ["AI_CAD_AIRFLOW_HOME"] = str(HOME)
os.environ.pop("AI_CAD_AIRFLOW_KEEP_FILES", None)
os.environ["AI_CAD_OPENFOAM"] = str(HOME / "nothing")    # before the kernel starts: it keeps what it is given

import numpy as np

from _harness import check, report, section

from _kernel_harness import K, fresh, ok  # noqa: E402
import program_recipe  # noqa: E402

SRC = "brief: the validation case's own number"
NU, RHO = 1.5e-5, 1.2
SPEED = 100 * NU / 0.01
AIR = {"name": "air", "density_kg_m3": RHO, "viscosity_pa_s": NU * RHO, "conductivity_w_mk": 0.026, "cp_j_kgk": 1006,
       "source": SRC}


def look(**args):
    reply = K.request("measure", query="flow", args=args, timeout=600)
    if reply["status"] != "success":
        return {"measured": None, "status": "ERROR", "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def ask(**args):
    """The answer, waited for."""
    m = look(**{"source": SRC, "engine": "fitted", "time_limit_s": 60, "cores": 2, "minutes": 20, **args})
    while m.get("status") == "RUNNING":
        m = look(job=m["job"]["id"], time_limit_s=60)
    return m


def near(got, want, fraction):
    return got is not None and abs(got - want) <= fraction * abs(want)


def tunnel(x0=-100, x1=435, top=95, **more):
    return {**dict(
        domain={"box": [[x0, 0, 0], [x1, 10, top]]}, inlet_c=25, fluid=AIR, turbulence="laminar",
        fans=[{"side": "min x", "flow_m3_h": SPEED * 0.01 * top / 1000 * 3600}], openings=[{"side": "max x"}],
        sides={"min y": "symmetry", "max y": "symmetry", "max z": "symmetry"},
        moving=[{"side": "min z", "velocity_m_s": [SPEED, 0, 0]}]), **more}


def coefficients(m, name):
    row = next(r for r in m["bodies"] if r["body"] == name)
    return [v / (0.5 * RHO * SPEED ** 2 * 1e-4) for v in row["force_n"]]


section("what it says without the engine, and what it refuses")
TWO = ('add_body("front", Part.makeBox(10, 10, 10, App.Vector(0, 0, 5)))\n'
       'add_body("back", Part.makeBox(10, 10, 10, App.Vector(15, 0, 5)))')
fresh()
ok(TWO)
m = ask(**tunnel())
check("no engine: NOT MEASURED, with where it looked and what the run would take", m["measured"] is False
      and all(w in m["summary"] for w in ("OpenFOAM", "nothing", "minutes", "GB", "cells")), m["summary"])
check("  and marked so that the harness does not keep it: the engine may be fetched before the design changes",
      m.get("cut_short") is True, m.get("cut_short"))
plain = look(source=SRC, **tunnel(cell_mm=[4, 5, 4], time_limit_s=60, converge=False))
check("the box engine answers as before, and is what is used when none is named", plain["measured"]
      and plain.get("engine", "box") == "box", plain["summary"][:200])
for change, words in (
        ({"engine": "fancy"}, "fitted"),
        ({"heat": [{"body": "front", "heat_w": 1}], "k_w_mk": 200}, "carries no heat"),
        ({"max_cells": 1000}, "`max_cells` raises it"),
        ({"detail": [{"body": "front", "cell_mm": 1, "layers": {"thick": 1}}]}, "count, first_mm, y_plus")):
    m = ask(**tunnel(**change))
    check(f"  {change}", m["measured"] is False and words in m["summary"], m["summary"])
m = look(job="0123456789abcdef")
check("a run nobody started is not there", m["measured"] is False and "no run" in m["summary"], m["summary"])

def cells(shape):
    """How many cells it says a body in the open would take."""
    fresh()
    ok(f'add_body("it", {shape})')
    said = ask(domain={"box": [[-300, -300, -300], [600, 300, 300]]}, inlet_c=25, openings=[{"side": "max x"}],
               fans=[{"side": "min x", "flow_m3_h": 10 * 0.36 * 3600}], detail=[{"body": "it", "cell_mm": 8}])["summary"]
    return int(said.split(" cells")[0].split()[-1].replace(",", "")) if " cells" in said else 0


block = "Part.makeBox(100, 100, 40)"
n = [cells(s) for s in (block, f"(lambda b: b.makeChamfer(1.0, b.Edges))({block})", "Part.makeBox(100, 100, 2)")]
check("a plate's thin rim gets cells of its own; a block's corners and its chamfers do not", abs(n[1] / max(n[0], 1) - 1) < 0.03
      and n[2] > n[0] + 20000, n)

K.stop()
os.environ.pop("AI_CAD_OPENFOAM")
if FOUND is not None:
    os.environ["AI_CAD_OPENFOAM"] = FOUND
elif USUAL is not None:
    os.environ["AI_CAD_AIRFLOW_HOME"] = USUAL       # where one was fetched to; its runs are named by their inputs
K.start()
fresh()
ok(TWO)
m = look(source=SRC, engine="fitted", minutes=20, cores=2, time_limit_s=1, **tunnel())      # a busy machine is slow
if m["measured"] is False and "--get" in m["summary"]:
    print("SKIPPED: the rest needs OpenFOAM, which is not on this machine")
    shutil.rmtree(HOME, ignore_errors=True)
    raise SystemExit(report(min_checks=7))

section("two blocks 10 mm square over a moving floor, Reynolds 100")
# Front. Mech. Eng. 2025, 10.3389/fmech.2025.1727981: drag 1.92 and 0.229, lift 0.586 and 0.326
check("it is started and goes on by itself, and its state now is not kept as an answer", m["status"] == "RUNNING"
      and m["job"]["id"] and m.get("cut_short") is True, m["summary"])
fitted = ask(**tunnel())
check("it settles, as one slice", fitted["measured"] and fitted["settled"] and any(
    "one slice" in w for w in fitted["warnings"]), fitted["summary"])
c = coefficients(fitted, "front"), coefficients(fitted, "back")
check("the published drag and lift: 6 % and 15 % in front, 0.04 behind", near(c[0][0], 1.92, 0.06)
      and near(c[0][2], 0.586, 0.15) and abs(c[1][0] - 0.229) < 0.04 and abs(c[1][2] - 0.326) < 0.04, c)
FINE = [1, 5, 1]
box = look(source=SRC, **tunnel(cell_mm=[10, 5, 10], time_limit_s=120, detail=[
    {"body": "front", "cell_mm": FINE}, {"body": "back", "cell_mm": FINE}]))
b = coefficients(box, "front"), coefficients(box, "back")
check("the box engine's answer for the same call is within 0.16: the published drag lies between the two",
      np.abs(np.array(c) - np.array(b)).max() < 0.16, (c, b))
rows = {r["body"]: r for r in fitted["convergence"]["bodies"]}
check("each body has its own verdict from two meshes", set(rows) == {"front", "back"} and all(
    r["verdict"] in ("good", "rough", "not to be used") and "drag_good_to_n" in r for r in rows.values()), rows)
again = look(source=SRC, engine="fitted", minutes=5, cores=2, time_limit_s=5, **tunnel())
check("asked again it is answered from what is kept", again["measured"] and again["job"]["id"] == fitted["job"]["id"]
      and again["bodies"] == fitted["bodies"], again["summary"])

fast = tunnel()
fast["fans"][0]["flow_m3_h"] *= 1.3
fast = ask(**fast, converge=False)
check("a faster stream starts from the slower one's flow and is still its own", fast["measured"]
      and fast["grid"]["started_from"] == "a neighbour" and near(fast["flow_m3_h"], 1.3 * fitted["flow_m3_h"], 0.002)
      and 1.3 < coefficients(fast, "front")[0] / c[0][0] < 1.7, (fast["summary"], (fast.get("grid") or {}).get("started_from")))

section("a shaft that turns in a bore: the torque has a closed form")
fresh()
R1, R2, LONG, RPM = 5.0, 10.0, 10.0, 60.0
ok(f'add_body("shaft", Part.makeCylinder({R1}, {LONG}))\n'
   f'add_body("housing", Part.makeBox(30, 30, {LONG}, App.Vector(-15, -15, 0)).cut(Part.makeCylinder({R2}, {LONG})))')
turn = ask(domain={"box": [[-12, -12, 0], [12, 12, LONG]]}, inlet_c=25, fluid=AIR, turbulence="laminar",
           sides={"min z": "symmetry", "max z": "symmetry"}, moving=[{"body": "shaft", "rpm": RPM, "axis": "+z"}],
           detail=[{"body": "shaft", "cell_mm": 0.5}, {"body": "housing", "cell_mm": 0.6}])
want = -4 * np.pi * NU * RHO * (RPM * 2 * np.pi / 60) * (R1 * R2 * 1e-6) ** 2 / ((R2 ** 2 - R1 ** 2) * 1e-6) * LONG / 1000
row = (turn.get("moving") or [{}])[0]
check("the fluid holds it back with the torque of the closed form, to 4 %", near(row.get("fluid_torque_nm"), want, 0.04),
      (row, want, turn["summary"]))
check("and it takes that torque times its speed to drive", near(row.get("drive_w"), -want * RPM * 2 * np.pi / 60, 0.04), row)

said = {r["body"]: r for r in (turn.get("convergence") or {}).get("bodies", [])}
check("its verdict is of the torque, and not of a push that is nothing", "torque" in said.get("shaft", {}).get("words", "")
      and said["shaft"]["verdict"] == "good", said.get("shaft"))

section("a fan on its curve blows through a duct")
fresh()
ok('add_body("lump", Part.makeBox(10, 20, 10, App.Vector(40, 10, 0)))')
FAN = {"name": "fan", "side": "min x", "box": [[0, 10, 5], [0, 30, 25]],
       "curve": {"points": [[0, 40], [20, 0]], "source": SRC}}
duct = ask(domain={"box": [[0, 0, 0], [120, 40, 30]]}, inlet_c=25, fans=[FAN], openings=[
    {"side": "max x", "box": [[120, 10, 5], [120, 30, 25]]}], planes=[{"axis": "x", "at_mm": 80}],
    probes=[[45, 20, 5], [20, 20, 15]], detail=[{"body": "lump", "cell_mm": 1.5}])
f = (duct.get("fans") or [{}])[0]
check("it stands on its curve", duct["measured"] and near(40 - 2 * f["flow_m3_h"], f["pressure_rise_pa"], 0.03),
      (f, duct["summary"]))
if duct["measured"]:
    out = duct["sides"]["max x"]
    check("what comes in goes out, through the opening", near(out["out_m3_h"] - out["in_m3_h"], f["flow_m3_h"], 0.01),
          duct["sides"])
    plane = duct["planes"][0]
    check("and through a plane between", near(plane["forward_m3_h"] - plane["back_m3_h"], f["flow_m3_h"], 0.03), plane)
    check("a probe says what it is in", "body" in duct["probes"][0]["in"] and duct["probes"][1]["in"] == "the fluid"
          and duct["probes"][1]["velocity_m_s"][0] > 0, duct["probes"])

section("a section that lifts, between sides that are near")
fresh()
ok(program_recipe.script('add_body("foil", airfoil("naca0012", 1000, at=(0, 0, 0), plane="xz").extrude(App.Vector(0, 100, 0)))'))
C, Z = math.cos(math.radians(8)), math.sin(math.radians(8))
near_by = ask(domain={"box": [[-10000, 0, -10000], [15000, 100, 10000]]}, inlet_c=25, fluid=AIR, cores=4,
              fans=[{"side": "min x", "flow_m3_h": 60 * C * 20 * 0.1 * 3600},
                    {"name": "rising", "side": "min z", "flow_m3_h": 60 * Z * 25 * 0.1 * 3600}],
              openings=[{"side": "max x"}, {"side": "max z"}], sides={"min y": "symmetry", "max y": "symmetry"},
              detail=[{"body": "foil", "cell_mm": 20}])
row, said = (near_by["bodies"][0], near_by["convergence"]["bodies"][0]) if near_by["measured"] else ({}, {})
check("the drag they make is counted in its error and its own verdict, for two meshes agree on it", row
      and row["drag_from_the_sides_n"] > 0.05 * row["drag_n"] and said["drag_good_to_n"] >= row["drag_from_the_sides_n"]
      and said["drag_verdict"] != "good" and "larger domain" in said["words"], (row, said, near_by["summary"][:400]))

section("layers along a skin: the ones asked for, or said plainly when they do not hold")
fresh()
ok('add_body("block", Part.makeBox(100, 100, 40, App.Vector(0, 0, 60)))')
AIRY = dict(domain={"box": [[-200, 0, 0], [500, 100, 200]]}, inlet_c=25, fluid=AIR, converge=False, max_iterations=150,
            sides={"min y": "symmetry", "max z": "symmetry"}, openings=[{"side": "max x"}],
            fans=[{"side": "min x", "flow_m3_h": 20 * 0.1 * 0.2 * 3600}])
held, lost = (ask(**AIRY, detail=[{"body": "block", "cell_mm": 8, "layers": how}])
              for how in ({"y_plus": 40}, {"y_plus": 4, "count": 2}))
h, l = (m["bodies"][0] if m["measured"] else {} for m in (held, lost))
check("`y_plus` alone grows layers until they meet the cells, and half of them or more hold on a small block with sharp "
      "edges, where the mesher thins them", h and h["layers"]["asked"] > 4
      and h["layers"]["made"] >= 0.5 * h["layers"]["asked"],
      (h.get("layers"), h.get("wall_units"), held["summary"][:300]))
check("two thin layers against large cells are taken away by the mesher, and the answer says so", l and h
      and l["layers"]["thickness_share"] < 0.6 and l["wall_units"][1] > 1.5 * h["wall_units"][1]
      and any("could be grown" in w and "`count`" in w for w in lost["warnings"]),
      (l.get("layers"), l.get("wall_units"), lost.get("warnings")))

section("its minutes, and a stop")
fresh()
ok('add_body("ball", Part.makeSphere(5, App.Vector(0, 0, 0)))')
OPEN = dict(domain={"box": [[-40, -40, -40], [100, 40, 40]]}, inlet_c=25, fluid=AIR, converge=False,
            fans=[{"side": "min x", "flow_m3_h": 20 * 0.08 * 0.08 * 3600}], openings=[{"side": "max x"}],
            sides={f"{e} {a}": "symmetry" for e in ("min", "max") for a in "yz"},
            detail=[{"body": "ball", "cell_mm": 0.6}])
short = ask(**OPEN, minutes=0.35)
check("at the end of its minutes it says it had not settled, or that it got no answer, never a figure alone",
      (short["measured"] and not short["settled"] and "NOT SETTLED" in short["summary"])
      or (short["measured"] is False and "minutes" in short["summary"]), short["summary"])
m = look(source=SRC, engine="fitted", cores=2, minutes=20, time_limit_s=1, **OPEN)
check("with more minutes the same call goes on", m["status"] == "RUNNING" and m["job"]["id"] == short["job"]["id"],
      m["summary"])
m = look(job=m["job"]["id"], stop=True)
runs = HOME / "runs"
left = [p for p in runs.glob("*/b/constant") if m["job"]["id"] in str(p)] if runs.is_dir() else []
check("stopped, it says so and leaves no files", m["measured"] is False and "stopped" in m["summary"] and not left,
      (m["summary"], left))

shutil.rmtree(HOME, ignore_errors=True)
raise SystemExit(report(min_checks=26))
