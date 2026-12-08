"""`simulate("motion")` on the real kernel and the real engine
(`kernel/athena_kernel/motion.py`, SIMULATION_DYNAMICS.md 3.4 and section 8).

The arm of `_arm_fixture.py` (steel: Link1 78.5 g centred 50 mm from the
shoulder, Link2 62.8 g centred 140 mm from it and 40 mm from the elbow).
Expected numbers are `statics`' own answers on the same design (which
`test_kernel_statics` holds to the hand-worked m g r) and closed forms worked
here:

    held at rest, no payload:   shoulder g (0.0785 x 0.050 + 0.0628 x 0.140)
                                = 0.124713 N*m (statics' figure, read live)
    with 100 g at the tip:      0.301233 N*m at the shoulder, 0.103088 at the elbow
    a steel bar 100 x 10 x 10 swinging free about one end, 2 deg:
                                T = 2 pi sqrt(I_p / (m g L/2)),
                                I_p = m (100^2 + 10^2) / 12 + m 50^2
    the elbow driven down 0 -> 120 deg with the base fixed: Link2 (80 mm from
                                the elbow at z = 25, 10 mm thick) reaches the
                                table, which the exact solids confirm

What the tests keep true:

* A LOAD AT REST IS STATICS' LOAD: the dynamics model and `statics` agree.
* A CONTACT IS CHECKED ON THE EXACT SOLIDS before it is called a collision.
* A CONCAVE BODY IS SPLIT INTO CONVEX PIECES (CoACD), not one hull.
* READ-ONLY: the design's fingerprint is unchanged by a run.
* NO ENGINE IS NOT MEASURED, never a refusal and never a pass.

SKIPS when no kernel is installed or mujoco is missing.
"""
import json
import math
import os
from pathlib import Path

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

try:
    import mujoco  # noqa: F401
except ImportError:
    print("SKIP  mujoco is not installed (pip install mujoco)")
    raise SystemExit(0)

from _arm_fixture import ARM  # noqa: E402
from _kernel_harness import K, fresh, ok, run  # noqa: E402

import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location(
    "athena_dyn_engine", Path(__file__).resolve().parent.parent / "kernel" / "athena_kernel" / "dyn_engine.py")
dyn_engine = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dyn_engine)

G = 9.80665
PAYLOAD = {"mass_g": 100, "source": "brief: 100 g at the tip", "body": "Link2",
           "at": [180, 0, 25]}


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=600)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


def fingerprint():
    return run("import json\nprint(json.dumps({k: str(v) for k, v in "
               "model.fingerprint().items()}, sort_keys=True))")["stdout"]


def row(answer, name):
    return next((r for r in (answer or {}).get("joints", []) if r["joint"] == name), None)


def near_all(a, b, tol):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def srow(answer, name):
    return next((j for j in (answer or {}).get("joints", []) if j["joint"] == name), None)


section("the arm held at rest: the loads are statics'")
fresh()
ok(ARM)
before = fingerprint()
st, err = ask("statics")
held, err2 = ask("motion", drive={"Shoulder": "hold", "Elbow": "hold"}, duration_s=0.5,
                 base="fixed")
print("  ", (held or {}).get("summary", err2).splitlines()[:4])
for j in ("Shoulder", "Elbow"):
    want = srow(st, j)["load"]
    got = row(held, j)
    print(f"   {j}: motion {got and got['load_end']:.9f}, statics {want:.9f}")
    check(f"{j}: the load at rest is statics' to 1e-4 relative",
          got and abs(got["load_end"] - want) <= 1e-4 * abs(want), f"{got} vs {want}")
    check("  ...and the hold took it, opposite",
          got and abs(got["drive_end"] + want) <= 1e-4 * abs(want), str(got))
check("a base told to be fixed is fixed, and its fixing carries the arm's weight",
      held and held["bases"]["BasePart"]["mode"] == "fixed"
      and abs(held["bases"]["BasePart"]["reaction_end_n"][2]
              - (251.2 + 78.5 + 62.8) * 1e-3 * G) < 1e-3, str(held and held["bases"]))
check("the answer is measured cleanly (complete, nothing guessed)",
      held and held["status"] == "measured" and held["complete"], str(held and held["status"]))
check("the full series is written to a file",
      held and os.path.exists(held["series_path"]), str(held and held["series_path"]))
check("READ-ONLY: the design's fingerprint is unchanged by a run", fingerprint() == before)

stp, _ = ask("statics", payload=PAYLOAD)
heldp, _ = ask("motion", drive={"Shoulder": "hold", "Elbow": "hold"}, duration_s=0.5,
               payload=PAYLOAD, base="fixed")
sh, el = row(heldp, "Shoulder"), row(heldp, "Elbow")
print(f"   with 100 g: shoulder {sh and sh['load_end']:.9f} (hand 0.301233), "
      f"elbow {el and el['load_end']:.9f} (hand 0.103088)")
check("with 100 g at the tip the shoulder holds 0.301233 N*m (statics' and the hand's)",
      sh and abs(sh["load_end"] - srow(stp, "Shoulder")["load"]) <= 1e-4 * 0.30
      and abs(sh["load_end"] - 0.301233) < 1e-4, str(sh))
check("  ...and the elbow 0.103088 N*m",
      el and abs(el["load_end"] - 0.103088) < 1e-4, str(el))
nosrc, _ = ask("motion", drive={"Shoulder": "hold", "Elbow": "hold"}, duration_s=0.2,
               payload={"mass_g": 100, "body": "Link2", "at": [180, 0, 25]}, base="fixed")

section("standing on the table, the arm tips, as balance says")
# The arm's centre of mass is (78.5 x 50 + 62.8 x 140) / 392.5 = 32.4 mm out,
# and its base reaches 20 mm: `balance` says it is off its support.
bal, _ = ask("balance")
free, _ = ask("motion", drive={"Shoulder": "hold", "Elbow": "hold"}, duration_s=0.5,
              table_friction={"value": 0.5, "source": "guess: PLA on wood"})
print(f"   balance margin {bal and bal['margin_mm']} mm; motion: "
      f"{free and free['bases']['BasePart']}")
check("balance says the centre of mass is off the support", bal and not bal["over_support"],
      str(bal and bal.get("margin_mm")))
check("  ...and the motion stands it free on the table and sees it leave the table",
      free and free["bases"]["BasePart"]["mode"] == "table"
      and free["bases"]["BasePart"]["lifts_off"], str(free and free["bases"]))
check("  ...soon (within 0.1 s of letting go)",
      free and free["bases"]["BasePart"]["lifts_off_t_s"] < 0.1, str(free and free["bases"]))
check("  ...and the friction's guess is named, the run still `measured` (SOURCES_INFORM.md)",
      free and free["status"] in ("measured", "COARSE STEP") and free["status"] != "GUESSED"
      and any("friction" in g for g in free["guessed"])
      and "own estimate" in free["summary"], str(free and (free["status"], free["guessed"])))
check("a payload with no source is kept as a guess, used, and the answer says so",
      nosrc and nosrc["status"] != "GUESSED" and "the payload's mass" in nosrc["guessed"]
      and "own estimate" in nosrc["summary"],
      str(nosrc and (nosrc["status"], nosrc["guessed"])))

section("the elbow driven down into the table: a collision on the exact solids")
down, err = ask("motion", drive={"Shoulder": "hold", "Elbow": {"path": [[0, 0], [1.0, 120]]}},
                duration_s=1.0, base="fixed")
print("  ", (down or {}).get("summary", err))
hit = [c for c in (down or {}).get("contacts", []) if "table" in c["parts"]]
check("Link2 reaches the table, and the exact solids confirm it",
      hit and hit[0]["verdict"] == "collision" and "Link2Part" in hit[0]["parts"],
      str(down and down.get("contacts")))
# where it should first touch: Link2's lower far corner, 80 mm out and 5 mm
# below the elbow's axis at z = 25, reaches z = 0 when 80 sin q + 5 cos q = 25
q_touch = math.degrees(math.asin(25 / math.hypot(80, 5)) - math.atan2(5, 80))
got_q = hit and hit[0].get("t_s") is not None and json.load(open(down["series_path"]))
if got_q:
    t = hit[0]["t_s"]
    ts = got_q["t_s"]
    k = min(range(len(ts)), key=lambda i: abs(ts[i] - t))
    q_at = got_q["joints"]["Elbow"]["value"][k]
    print(f"   first table contact at Elbow = {q_at:.3f} deg (geometry: {q_touch:.3f})")
    check("  ...first touching where the geometry says, within the path's lag and the "
          "hull's 0.1 mm mesh (0.5 deg)", abs(q_at - q_touch) < 0.5, f"{q_at} vs {q_touch}")
check("  ...and pushing on into the table takes far more torque than holding it up",
      row(down, "Elbow") and abs(row(down, "Elbow")["drive_peak"]) > 10 * 0.025,
      str(row(down, "Elbow")))
clear, _ = ask("motion", drive={"Shoulder": "hold", "Elbow": {"path": [[0, 0], [1.0, -60]]}},
               duration_s=1.2, base="fixed")
row_e = row(clear, "Elbow")
print(f"   raised 60 deg in 1 s: ends {row_e and row_e['end']}, lag "
      f"{row_e and row_e.get('tracking_error_peak')} deg, peak drive "
      f"{row_e and row_e.get('drive_peak')} N*m")
check("a path in the clear is followed: the elbow ends at -60 deg (within 0.05)",
      row_e and abs(row_e["end"] + 60) < 0.05, str(row_e))
check("  ...its lag is reported (the hold is a soft constraint: 0.98 deg measured at "
      "112 deg/s peak, under 2)",
      row_e and row_e.get("tracking_error_peak") is not None
      and row_e["tracking_error_peak"] < 2.0, str(row_e))
check("  ...and nothing collides", clear and not clear["collisions"], str(clear and clear["contacts"]))

section("the robot-arm fixture with 75 g: the scorer's, statics' and the motion's shoulder")
# `_robot_arm_fixture.arm()` built in the kernel from the fixture's own code
# (its geometry functions, read with ast, so nothing is copied by hand): PLA
# at 1.24 g/cm3, each servo 9 g, 75 g at the tip x = 160 (the scorer's tip is
# 161.0 mm out at 6.4 deg, x = 160.0; a load's lever about the shoulder's y
# axis is x - 30 whatever its y and z). The scorer reads 0.12122 N*m at the
# shoulder and 0.03049 at the elbow (`test_robot_arm_sheet`).
import ast  # noqa: E402
src = (Path(__file__).resolve().parent / "_robot_arm_fixture.py").read_text()
tree = ast.parse(src)
keep = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in
                                 ("box", "cyl", "servo", "arm"))
        or (isinstance(n, ast.Assign) and all(
            isinstance(x, ast.Name) and x.id.isupper() and x.id not in ("OUT", "V", "VARIANTS")
            for t in n.targets for x in (t.elts if isinstance(t, ast.Tuple) else [t])))]
code = "\n".join(ast.get_source_segment(src, n) for n in keep)
fresh()
built = run(code + """
bodies, joints = arm()
for label, shape, part in bodies:
    add_body(label, shape)
ops.set_material('pla')
for p in ('Base', 'Link1', 'Link2', 'Link3'):
    ops.make_component(component_name=p + 'Part',
                       body_names=','.join(b[0] for b in bodies if b[2] == p),
                       grounded='yes' if p == 'Base' else 'no')
for j in joints:
    o = j['origin']
    ops.joint(joint_name=j['name'], component_one=j['part_one'] + 'Part',
              component_two=j['part_two'] + 'Part', motion=j['motion'],
              origin_x_mm=o[0], origin_y_mm=o[1], origin_z_mm=o[2], axis=j['axis'])
""")
check("the fixture's arm builds in the kernel", built["status"] == "success",
      str(built.get("error"))[-300:])
SERVO = {"mass_g": 9, "source": "brief: servos 9 g"}
MASSES = {n: SERVO for n in ("ServoBase", "ServoShoulder", "ServoElbow")}
TIP75 = {"mass_g": 75, "source": "brief: 75 g at the tip", "body": "Link3Body",
         "at": [160, 18, 50]}
rst, err = ask("statics", masses=MASSES, payload=TIP75)
rmo, err2 = ask("motion", masses=MASSES, payload=TIP75, base="fixed", duration_s=0.5,
                drive={"base": "hold", "shoulder": "hold", "elbow": "hold"})
for j, scorer in (("shoulder", 0.12122), ("elbow", 0.03049)):
    a, b = srow(rst, j), row(rmo, j)
    print(f"   {j}: scorer {scorer}, statics {a and a['load']}, motion {b and b['load_end']}")
    # measured: statics 0.121178 / 0.030482 against the scorer's 0.12122 / 0.03049,
    # 4.2e-5 and 0.8e-5 N*m apart: the scorer reads its tip and volumes off the
    # STEP with code of its own (about 0.06 mm of lever)
    check(f"{j}: statics is within 1e-4 N*m of the scorer's {scorer} (its own code)",
          a and abs(abs(a["load"]) - scorer) < 1e-4, f"{a and a['load']} {err}")
    check("  ...and the motion held at rest gives statics' (to 1e-4 relative)",
          a and b and abs(b["load_end"] - a["load"]) <= 1e-4 * abs(a["load"]),
          f"{b and b['load_end']} {err2}")

section("the worst instant at a joint becomes a stress case, and stress takes it")
# The arm raised 60 deg in 0.5 s by its shoulder with 100 g at the tip, the
# elbow held. The elbow's worst force puts a load on Link1 at its far end; the
# case is fed to the real `simulate("stress")` on Link1 held at its shoulder end.
fresh()
ok(ARM)
up, err = ask("motion", base="fixed", duration_s=0.7, payload=PAYLOAD,
              drive={"Shoulder": {"path": [[0, 0], [0.5, -60]]}, "Elbow": "hold"},
              load_case={"joint": "Elbow", "side": "fixed", "instant": "force",
                         "faces": 'faces(at="max x")', "body": "Link1",
                         "fixed": 'faces(at="min x")'})
case = (up or {}).get("load_cases", [None])[0]
print("  ", case and case["summary"], err)
weight = (62.8 + 100) * 1e-3 * G
check("the elbow's worst force is more than the weight it carries (it was accelerated)",
      case and case["force_magnitude_n"] > weight, f"{case and case['force_magnitude_n']} vs {weight}")
check("  ...the case is on Link1, ready, in stress's argument shape",
      case and case["part"] == "Link1Part" and case["ready"]
      and set(case["stress_args"]) == {"body", "fixed", "loads", "gravity"}, str(case))
if case:
    sargs = dict(case["stress_args"], E_gpa=200, poisson=0.3, source="datasheet: test steel",
                 mesh_mm=3)
    fem, ferr = ask("stress", **sargs)
    print(f"   stress: {fem and fem.get('summary', '')[:160]} {ferr}")
    applied = fem and fem.get("applied_n")
    check("the real stress accepts the case and applies exactly its force",
          fem and fem.get("status") != "NOT MEASURED" and applied
          and near_all(applied, case["force_n"], 1e-3), f"{applied} vs {case['force_n']} {ferr}")
    check("  ...and its reaction balances it", fem and
          fem.get("reaction_minus_applied_n", 1) < 0.01 * case["force_magnitude_n"],
          str(fem and fem.get("reaction_minus_applied_n")))

section("a free bar swings at its pendulum period")
fresh()
ok("""
add_body('Frame', Part.makeBox(20, 20, 20, V(-30, -10, 90)))
add_body('Bar', Part.makeBox(100, 10, 10, V(0, -5, 95)))
ops.set_material('steel')
ops.make_component(component_name='FramePart', body_names='Frame', grounded='yes')
ops.make_component(component_name='BarPart', body_names='Bar')
ops.joint(joint_name='Pivot', component_one='BarPart', component_two='FramePart',
          motion='revolute', origin_x_mm=0, origin_y_mm=0, origin_z_mm=100, axis='y')
""")
m_bar = 100 * 10 * 10 * 7.85e-3
I_p = m_bar * (100 ** 2 + 10 ** 2) / 12 + m_bar * 50 ** 2
T0 = 2 * math.pi * math.sqrt(I_p * 1e-9 / (m_bar * 1e-3 * G * 0.05))
swing, err = ask("motion", start={"Pivot": 88.0}, duration_s=10 * T0, collisions=False)
s = json.load(open(swing["series_path"])) if swing else None
if s:
    q, t = s["joints"]["Pivot"]["value"], s["t_s"]
    c = [t[i - 1] + (t[i] - t[i - 1]) * (90 - q[i - 1]) / (q[i] - q[i - 1])
         for i in range(1, len(q)) if q[i - 1] < 90 <= q[i]]
    T = (c[-1] - c[0]) / (len(c) - 1)
    print(f"   period {T:.6f} s; small-angle {T0:.6f} s; frame "
          f"{swing['bases']['FramePart']['mode']}")
    check("a 2 deg swing has the physical pendulum's period to 1e-4",
          abs(T - T0) / T0 < 1e-4, f"{T} vs {T0}")
check("a base off the table is fixed in space", swing and
      swing["bases"]["FramePart"]["mode"] == "fixed", str(swing and swing["bases"]))
# measured: 1.2e-3 of the (tiny) peak kinetic energy of a 2 deg swing over 10
# periods (semi-implicit Euler at 0.2 ms), under the 1 % the answer warns at
check("  ...and the energy is kept (drift under 5e-3 of the peak kinetic, measured 1.2e-3)",
      swing and swing["energy"]["drift_fraction"] < 5e-3, str(swing and swing["energy"]))

section("a concave body is split into convex pieces")
fresh()
ok("""
c = Part.makeBox(40, 40, 30).cut(Part.makeBox(30, 30, 25, V(5, 5, 5)))
add_body('Cradle', c)
ops.set_material('pla')
ops.make_component(component_name='CradlePart', body_names='Cradle', grounded='yes')
""")
ex = K.request("dynamics_export", timeout=120)["export"]
pieces, how = dyn_engine.collision_pieces("Cradle", ex["bodies"]["Cradle"], ex["folder"])
print(f"   {how}")
check("the cradle's hull is much bigger than it (a cup is concave)",
      how.get("hull_ratio", 0) > 1.5, str(how))
check("  ...so it collides as several convex pieces from CoACD",
      how["method"] == "coacd" and len(pieces) > 1, str(how))
again, how2 = dyn_engine.collision_pieces("Cradle", ex["bodies"]["Cradle"], ex["folder"])
check("  ...kept beside the export, so a second run does not split it again",
      how2 == how and len(again) == len(pieces))

section("no engine: NOT MEASURED, never a refusal")
import kernel_client  # noqa: E402
import tempfile  # noqa: E402
os.environ["AI_CAD_DYN_PYTHON"] = "/nonexistent/python3"
tmp = Path(tempfile.mkdtemp(prefix="athena-nodyn-"))
K2 = kernel_client.Kernel(autosave=tmp / "a.FCStd", log_path=tmp / "k.log",
                          home=tmp / "home", store=tmp / "store")
K2.start()
del os.environ["AI_CAD_DYN_PYTHON"]
K2.request("new_document")
K2.request("execute_script", script=ARM, timeout=120)
reply = K2.request("measure", query="motion", args={"duration_s": 0.1}, timeout=120)
got = reply.get("measurement") or {}
check("a kernel with no engine answers NOT MEASURED with the reason",
      reply["status"] == "success" and got.get("status") == "NOT MEASURED"
      and "could not be started" in got.get("summary", ""), str(reply)[:300])
K2.stop()

raise SystemExit(report(min_checks=36))
