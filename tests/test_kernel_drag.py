"""`simulate("drag")` on the real kernel (SIMULATION_DYNAMICS.md section 5, tier B).

Silhouettes with known areas:

    box 100 x 50 x 20     along x: 1000; along z: 5000; along (1, 1, 1):
                          (1000 + 2000 + 5000) / sqrt 3
    cylinder r 10, h 40   along its axis: pi x 100; across it: 800; at 45 degrees:
                          (800 + pi x 100) / sqrt 2
    tube r 10 / r 8       along its axis: pi x (100 - 64), seen through the middle
    drag                  1/2 x 1.2 x 10^2 x 1.0 x 0.005 m2 = 0.3 N on the box along z

What the tests exist to keep true: the area is the SILHOUETTE (what hides behind
counts once); Cd, speed and density are the caller's, and without one there is an
area and no force; nothing is written.

SKIPS when no kernel is installed.
"""
import math
import os
import time

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

from _kernel_harness import K, SLOW, fresh, ok, run  # noqa: E402

import program_recipe as pr  # noqa: E402

STATED = {"cd": 1.0, "cd_source": "datasheet: test", "speed_m_s": 10,
          "speed_source": "brief: 10 m/s", "air_density_kg_m3": 1.2,
          "air_density_source": "measured: the day"}


def ask(**args):
    reply = K.request("measure", query="drag", args=args, timeout=120)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def area(direction, **args):
    got, why = ask(direction=direction, **args)
    if not got or not got.get("measured"):
        print("   ", why or got)
        return -1.0
    return got["area_mm2"]


def close(a, want, rel=2e-3):
    return abs(a - want) <= rel * want


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


section("a box")
fresh()
ok("add_body('Box', Part.makeBox(100, 50, 20))")
before = fingerprint()
for direction, want in (([1, 0, 0], 1000.0), ([0, -3, 0], 2000.0), ([0, 0, 1], 5000.0),
                        ([1, 1, 0], 3000 / math.sqrt(2)), ([1, 1, 1], 8000 / math.sqrt(3))):
    got = area(direction)
    check(f"along {direction}: {want:.2f}", close(got, want, 1e-6), got)
got, why = ask(direction=[0, 0, 1], **STATED)
check("drag is 0.3 N along the flow", got and abs(got["drag_n"] - 0.3) < 1e-6
      and got["force_n"] == [0.0, 0.0, 0.3] and abs(got["power_w"] - 3.0) < 1e-5, why or got)
check("nothing guessed, and the inputs are listed",
      got["guessed"] == [] and got["inputs"]["cd"]["source"] == "datasheet: test")
check("the silhouette's middle", got["silhouette_centroid_mm"] == [50.0, 25.0, 10.0],
      got["silhouette_centroid_mm"])
got, _ = ask(direction=[0, 0, 1], cd=1.1, speed_m_s=10, speed_source="brief: x")
check("no air density: an area and no force",
      got["measured"] and got["status"] == "NOT MEASURED" and got["drag_n"] is None
      and got["missing"] == ["air_density_kg_m3"] and abs(got["area_mm2"] - 5000) < 0.01, got)
check("a Cd with no source is a guess", got["guessed"] == ["cd"] and "own estimate" in got["summary"])
got, _ = ask(direction=[0, 0, 0])
check("no direction is NOT MEASURED", got["measured"] is False and "direction" in got["summary"])
got, _ = ask(direction=[1, 0, 0], bodies=["Nope"])
check("an unknown body is NOT MEASURED, naming them", got["measured"] is False
      and "Box" in got["summary"])
check("reading changed nothing", fingerprint() == before)

section("what hides behind counts once")
ok("add_body('Behind', Part.makeBox(10, 30, 10, V(200, 10, 5)))\n"
   "add_body('Beside', Part.makeBox(10, 10, 10, V(0, 100, 0)))")
got, _ = ask(direction=[1, 0, 0])
check("the hidden box adds nothing, the one beside adds its face",
      close(got["area_mm2"], 1100, 1e-6), got["area_mm2"])
check("each body's own area is listed",
      {b["body"]: b["own_area_mm2"] for b in got["bodies"]}
      == {"Box": 1000.0, "Behind": 300.0, "Beside": 100.0}, got["bodies"])
check("only the bodies asked for", close(area([1, 0, 0], bodies=["Behind"]), 300, 1e-6))
r = run(pr.script("add_body('Box', Part.makeBox(100, 50, 20))\n"
                  "add_body('Behind', Part.makeBox(10, 30, 10, V(200, 10, 5)))\n"
                  "add_body('Beside', Part.makeBox(10, 10, 10, V(0, 100, 0)))\n"
                  "add_body('Ghost', Part.makeBox(1, 500, 500), kind='reference')"))
check("a program with a reference body builds", r["status"] == "success", r.get("error"))
got, _ = ask(direction=[1, 0, 0])
check("a reference body is no thing: left out and named",
      close(got["area_mm2"], 1100, 1e-6) and got["left_out"] == ["Ghost"], got)

section("a cylinder and a tube")
fresh()
ok("add_body('Rod', Part.makeCylinder(10, 40))")
for direction, want in (([0, 0, 1], math.pi * 100), ([1, 0, 0], 800.0),
                        ([0.6, 0.8, 0], 800.0),
                        ([1, 0, 1], (800 + math.pi * 100) / math.sqrt(2))):
    got = area(direction)
    print(f"   cylinder along {direction}: {got} against {want:.3f} "
          f"({100 * (got - want) / want:+.3f} %)")
    check(f"cylinder along {direction}", close(got, want), got)
got, _ = ask(direction=[0, 0, 1])
check("the stated uncertainty covers the shortfall",
      0 <= math.pi * 100 - got["area_mm2"] <= got["area_within_mm2"], got)
fresh()
ok("add_body('Tube', Part.makeCylinder(10, 40).cut(Part.makeCylinder(8, 40)))")
got = area([0, 0, 1])
check("a tube end on is a ring", close(got, math.pi * 36), got)
check("across, it is a rectangle", close(area([1, 0, 0]), 800))

section("many curved bodies stay quick")
fresh()
ok("add_body('A', Part.makeSphere(15))\n"
   "for i in range(1, 40):\n"
   "    add_body('S%d' % i, Part.makeSphere(15, V(40 * (i % 8), 40 * (i // 8), 0)))")
started = time.monotonic()
got = area([0, 0, 1])
took = time.monotonic() - started
print(f"   40 spheres: {got} against {40 * math.pi * 225:.1f} in {took:.1f} s")
check("forty discs apart", close(got, 40 * math.pi * 225), got)
check("inside the time a measure is given", took < 60, took)
fresh()
ok("add_body('Twin', Part.makeCompound([Part.makeBox(10, 10, 10), Part.makeBox(10, 10, 10)]))")
check("two solids lying on each other in one body count once",
      close(area([0, 0, 1]), 100, 1e-6))

section("a part at a pose")
fresh()
ok("add_body('Base', Part.makeBox(10, 10, 10, V(-5, -5, -30)))\n"
   "add_body('Flap', Part.makeBox(100, 20, 2, V(0, -10, -1)))\n"
   "ops.make_component(component_name='B', body_names='Base', grounded='yes')\n"
   "ops.make_component(component_name='F', body_names='Flap')\n"
   "ops.joint(joint_name='Hinge', component_one='F', component_two='B', motion='revolute',\n"
   "          origin_x_mm=0, origin_y_mm=0, origin_z_mm=0, axis='y')")
flat = area([1, 0, 0], bodies=["Flap"])
up = area([1, 0, 0], bodies=["Flap"], pose={"Hinge": 90})
check("flat it shows its edge, raised its face", close(flat, 40, 1e-6) and close(up, 2000, 1e-6),
      (flat, up))

if SLOW:
    print("slow scripts:", SLOW)
raise SystemExit(report(min_checks=29))
