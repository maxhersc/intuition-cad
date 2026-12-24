"""`airfoil`, `wing` and `propeller` on the real kernel (`lifting.py`, docs/sim/aerodynamics.md): a
body against the same figures stated, a control turned in the pose, the loads handed to `stress`
with nothing lost, a foil that boils near the surface and not deep down, a blade designed, built and
asked, a motor matched to it, what is stalled or missing said so, and a hinged surface on a spring
that its own lift moves to where a hand calculation has it (`coupled`).

The comparisons with wind tunnels are in docs/sim/aerodynamics.md; they take hours, not minutes.

SKIPS when no kernel is installed; the last part also without mujoco."""
import atexit
import json
import math
import os
import shutil
import tempfile

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_RESULT_CACHE"] = tempfile.mkdtemp(prefix="lifting-cache-")
atexit.register(shutil.rmtree, os.environ["AI_CAD_RESULT_CACHE"], ignore_errors=True)

from _harness import check, report, section  # noqa: E402
from _kernel_harness import K, fresh, ok  # noqa: E402

import program_recipe as pr  # noqa: E402

SRC = "brief: test input"


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=900)
    if reply["status"] != "success":
        return {"measured": False, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def build(code):
    fresh()
    return ok(pr.script(code), timeout=300)


def near(label, got, want, tol):
    off = abs((got if got is not None else math.nan) / want - 1)
    print(f"   {label}: {got}, against {want:.6g}, off {100 * off:.2g} %")
    check(label, off < tol, (got, want))


def sums(rows):
    """Force, and moment about the design's origin (N m), of a load's `point_loads`."""
    force, moment = [0.0] * 3, [0.0] * 3
    for row in rows[0]["point_loads"]:
        (x, y, z), (fx, fy, fz), own = row["at_mm"], row["force_n"], row["moment_nmm"]
        turn = (y * fz - z * fy, z * fx - x * fz, x * fy - y * fx)
        for i in range(3):
            force[i] += row["force_n"][i]
            moment[i] += (turn[i] + own[i]) * 1e-3
    return force, moment


section("a wing: the body, the same wing stated, and its controls")
MAIN = '''
wing("Main", span_mm=1200, root_mm=150, tip_mm=100, section="naca0012", te_mm=0.4, controls=[
    {"name": "flap", "y_from": 300, "y_to": 550, "hinge": 0.75, "gap_mm": 0.5, "range": (-20, 20), "straight": True}])
'''
build(MAIN)
FLY = {"speed_m_s": 15, "alpha_deg": 4, "friction": False}
w = ask("wing", **FLY)
check("it is measured and holds", w.get("measured") is True and w.get("holds") is True, w.get("summary"))
stated = ask("wing", surfaces=[{"name": "Main", "section": "naca0012", "stations": [
    {"y_mm": 0, "chord_mm": 150}, {"y_mm": 600, "chord_mm": 100, "x_le_mm": 12.5}],
    "controls": [{"name": "flap", "y_from": 300, "y_to": 550, "hinge": 0.75}]}], **FLY)
near("the body's lift is that of the same figures stated", w["lift_n"], stated.get("lift_n") or 0.0, 5e-3)
near("...and so is its pitching moment", w["moments_nm"]["pitch"], stated["moments_nm"]["pitch"], 2e-2)
turn = ask("wing", pose={"hinge_Main.flap.R": 10, "hinge_Main.flap.L": -10}, **FLY)
deg = turn.get("controls_deg") or {}
check("a control body turned in the pose is a control turned in the flow, each side its own way",
      abs(deg.get("flap.R", 0) - 10) < 1e-6 and abs(deg.get("flap.L", 0) + 10) < 1e-6, (deg, turn.get("summary")))
check("...right trailing edge down, left up, rolls it to the left (right side down is +)",
      turn["moments_nm"]["roll"] < -0.3 and abs(w["moments_nm"]["roll"]) < 1e-3, (turn["moments_nm"], w["moments_nm"]))
hinges = {h.get("body"): h["moment_nm"] for h in turn["hinges"]}
joints = {j["joint"]: j for j in turn["joints"]}
check("...each hinge is turned back towards 0, and its joint is told the same moment",
      len(hinges) == 2 and all(j["unit"] == "N*m" for j in joints.values())
      and joints["hinge_Main.flap.R"]["load"] < 0 and all(any(abs(abs(j["load"]) - abs(m)) < 1e-6 for m in hinges.values())
                                                          for j in joints.values()), (hinges, joints))
same = ask("wing", controls={"flap": 10}, **FLY)
both = ask("wing", pose={"hinge_Main.flap.R": 10, "hinge_Main.flap.L": 10}, **FLY)
near("`controls` is the same with no joint", same["lift_n"], both["lift_n"], 1e-6)
table = ask("wing", **{**FLY, "alpha_deg": [0, 2, 4]})
check("a list of angles is a table, a symmetric section with no lift at 0", [r["alpha_deg"] for r in table["points"]]
      == [0, 2, 4] and abs(table["points"][0]["lift_n"]) < 1e-6 < table["points"][1]["lift_n"], table.get("points"))
level = ask("wing", speed_m_s=15, lift_n=w["lift_n"], friction=False)
near("asked for the lift, it finds the angle", level["alpha_deg"], 4, 1e-3)
force, moment = sums(w["loads"][0]["loads"])
check("the loads for `stress` add up to the force and the moments", max(abs(a - b) for a, b in zip(force, w["force_n"]))
      < 1e-3 * w["lift_n"] and abs(-moment[1] - w["moments_nm"]["pitch"]) < 0.01 * abs(w["moments_nm"]["pitch"])
      or abs(moment[1] - w["moments_nm"]["pitch"]) < 0.01 * abs(w["moments_nm"]["pitch"]),
      (force, w["force_n"], moment, w["moments_nm"]))

section("the same loads in `stress`: a fin held at its root")
build('wing("Fin", span_mm=160, root_mm=60, section="naca0015", te_mm=0.6, symmetric=False)')
fin = ask("wing", speed_m_s=40, alpha_deg=5, friction=False)
force, _ = sums(fin["loads"][0]["loads"])
got = ask("stress", body="Fin", fixed='faces(at="min y")', loads=fin["loads"][0]["loads"], E_gpa=2.3, poisson=0.35,
          source=SRC, mesh_mm=6, time_limit_s=300)
react = got.get("reaction_n") or (got.get("reaction") or {}).get("force_n") or [0, 0, 0]
print("   stress:", str(got.get("summary"))[:300])
check("`stress` takes them as they stand", got.get("measured") is True, got.get("summary"))
check("...and what holds the root carries all the lift and nothing else", abs(abs(react[2]) - abs(force[2])) < 0.01 * abs(force[2]),
      (react, force))
# the lift, evenly spread along the span as a first guess, bends the root by L b / 2: the tip rises
check("...the tip rises with the lift", (got.get("max_displacement_mm") or 0) > 0, got.get("max_displacement_mm"))

section("a foil under water: near the surface it boils, deep down it does not")
WET = {"fluid": "water", "at_c": 15, "speed_m_s": 14, "alpha_deg": 6, "friction": False}
shallow, deep = ask("wing", depth_m=0.3, **WET), ask("wing", depth_m=60, **WET)
check("0.3 m down it does not hold, and says CAVITATION", shallow.get("holds") is False
      and any("CAVITATION" in w_ for w_ in shallow["not_held"]), shallow.get("not_held"))
check("60 m down it holds", deep.get("holds") is True, deep.get("not_held"))
near("the lift is that of the denser fluid", deep["lift_n"] / 999.1, ask(
    "wing", speed_m_s=14, alpha_deg=6, friction=False, fluid={"density_kg_m3": 1.0, "viscosity_pa_s": 1.8e-5}, source=SRC,
)["lift_n"], 2e-3)

section("friction, stall and the section's own polar")
AIR = {"speed_m_s": 40, "time_limit_s": 900}
f = ask("wing", alpha_deg=4, **AIR)
check("with friction there is a drag, a stall and what was measured of the method", f.get("holds") is True
      and f["drag_n"] > f["drag_induced_n"] > 0 and 6 < f["stall_onset"]["alpha_deg"] < 30
      and "NACA Technical Note 1270" in f["measured_errors"] and "stall_onset" in f["upper_bounds"],
      (f.get("summary"), f.get("not_held"), f.get("stall_onset")))
over = ask("wing", alpha_deg=30, **AIR)
check("past the stall it does not hold, and names why", over.get("holds") is False and any(
    "STALLED" in w_ or "outside" in w_ for w_ in over["not_held"]), over.get("not_held"))
a = ask("airfoil", body="Fin", at=80, alpha_deg=4, **AIR)
check("the section half way up the fin is the NACA 0015 it was drawn with", abs(a["section"]["thickness"] - 0.15) < 2e-3
      and a["section"]["camber"] < 1e-3 and abs(a["chord_mm"] - 60) < 0.01 and abs(a["zero_lift_deg"]) < 0.05,
      (a["section"], a.get("chord_mm"), a.get("zero_lift_deg")))
b = ask("airfoil", section={"section": "naca0015", "te_thickness": 0.01}, reynolds=a["reynolds"], alpha_deg=4)
near("...and the section by name has its lift", a["cl"], b["cl"], 0.02)
check("its stall is an upper bound, and past it nothing holds", "cl_max" in a["upper_bounds"] and ask(
    "airfoil", body="Fin", at=80, alpha_deg=a["alpha_stall_deg"] + 0.5, **AIR)["holds"] is False, a["alpha_stall_deg"])

section("a propeller: designed, built, asked, and matched to a motor")
WANT = {"thrust_n": 3.0, "tip_mm": 100, "hub_mm": 12, "count": 2, "section": "naca4412"}
RUN = {"speed_m_s": 8, "time_limit_s": 900}
d = ask("propeller", rpm=7000, design=WANT, **RUN)
check("a design gives a blade", d.get("measured") is True and len(d["blade"]["stations"]) > 5, d.get("summary"))
near("...with the thrust asked for", d["thrust_n"], 3.0, 0.02)
back = ask("propeller", rpm=7000, blade=d["blade"], **RUN)
near("its own `blade`, stated, gives that thrust", back["thrust_n"], 3.0, 0.03)
build(f'blade("Prop", {d["blade"]["stations"]!r}, count=2, hub_mm=12, section="naca4412", te_mm=0.2, hand="left")')
p = ask("propeller", rpm=7000, **RUN)
near("...and built as a body, within what its blunt edge changes", p["thrust_n"], 3.0, 0.08)
force, moment = sums(p["loads"][0]["loads"])
near("the loads on the blades add up to the thrust, along the shaft", force[2], p["thrust_n"], 1e-3)
near("...and their turning to the torque, against a left-handed spin (so + about z)", moment[2], p["torque_nm"], 0.01)
grid = ask("propeller", rpm=[5000, 7000], speed_m_s=[0, 8], time_limit_s=900)
check("lists of rpm and speed are a table", len(grid.get("points") or []) == 4
      and all("not_held" in r for r in grid["points"]), grid.get("summary"))
MOTOR = {"kv_rpm_per_v": 1000, "resistance_ohm": 0.1, "voltage_v": 9, "no_load_current_a": 0.5, "source": SRC}
m = ask("propeller", drive=MOTOR, **RUN)
k = 30 / math.pi / 1000                                      # N m / A
volts = (m.get("rpm") or 0) / 1000
hand = k * ((9 - volts) / 0.1 - 0.5)
near("with a motor it settles where the motor's torque, k (I - I0), is the propeller's", m["torque_nm"], hand, 0.01)
near("...at the current that takes", m["drive"]["current_a"], (9 - volts) / 0.1, 0.01)

section("both inside `coupled`: a cart pulled by the propeller, and a section that sees its speed")
# rpm and speed are formulas, read off a grid; the thrust gathers speed: dv/dt = T / m
MASS = 2.0
c = ask("coupled", duration_s=2, step_s=0.02, time_limit_s=900, states={"v": {"start": 2, "rate": f"=prop.thrust_n / {MASS}"}},
        signals={"n": "=5000 + 1000 * t"}, watch=["prop.thrust_n", "foil.lift_n_per_mm"], runs={
    "prop": {"query": "propeller", "args": {"rpm": "=n", "speed_m_s": "=v", "time_limit_s": 900},
             "grid": {"rpm": [5000, 6000, 7000], "speed_m_s": [2, 4, 6, 8]}},
    "foil": {"query": "airfoil", "args": {"section": "naca0015", "chord_mm": 100, "speed_m_s": "=v + 10", "alpha_deg": 3},
             "grid": {"speed_m_s": [12, 15, 18]}}})
print("  ", str(c.get("summary"))[:500])
ends = {k: s.get("end") for k, s in (c.get("signals") or {}).items()}
v = ends.get("v") or 0
straight = ask("propeller", rpm=7000, speed_m_s=v, time_limit_s=900) if 2 < v < 8 else {}
near("the thrust at the end is what `propeller` gives at that rpm and speed", ends.get("prop.thrust_n"), straight.get("thrust_n", 0), 0.03)
history = (c["signals"]["prop.thrust_n"].get("history") or []) if c.get("signals") else []
gained = sum((b[0] - a[0]) * (a[1] + b[1]) / 2 for a, b in zip(history, history[1:])) / MASS
near("the speed gained is the thrust's impulse over the mass", v - 2, gained, 0.02)
foil = ask("airfoil", section="naca0015", chord_mm=100, speed_m_s=v + 10, alpha_deg=3) if v else {}
near("the section's lift follows the speed", ends.get("foil.lift_n_per_mm"), foil.get("lift_n_per_mm", 0), 0.03)

section("what is missing is said, and nothing is made up")
for query, args, words in (("wing", {"alpha_deg": 2}, "no body was made by `wing"), ("propeller", {"rpm": 5000}, "`speed_m_s` is needed"),
                           ("propeller", {"speed_m_s": 5}, "`rpm` is needed"), ("propeller", {"body": "Gone", "rpm": 1, "speed_m_s": 0}, "Gone"),
                           ("airfoil", {"section": "naca2412"}, "Reynolds number is not known"), ("airfoil", {"reynolds": 1e5}, "`section`"),
                           ("wing", {"surfaces": [{"stations": [{"y_mm": 0, "chord_mm": 9}]}], "speed_m_s": 3}, "`section`"),
                           ("propeller", {"rpm": 5000, "speed_m_s": 0, "fluid": "treacle"}, "treacle"),
                           ("propeller", {"rpm": 5000, "speed_m_s": 0, "design": {"thrust_n": 1}}, "tip_mm")):
    if query == "wing" and "surfaces" not in args:
        args = {**args, "speed_m_s": 10}
    r = ask(query, **args)
    check(f"{query} {json.dumps(args)[:60]}: {words}", r.get("measured") is False and words in r["summary"], r.get("summary"))

try:
    import mujoco  # noqa: F401
except ImportError:
    print("SKIP  mujoco is not installed: the coupled part")
    raise SystemExit(report(min_checks=42))

section("a vane on a spring, moved by its own lift, in `coupled`")
# an upright vane behind its hinge, sprung towards 10 deg: the stream turns it back. It rests where
# k (10 - th) = q S a (x_ac - x_h) th cos th, with a the exact slope of a flat rectangle of aspect ratio 8
# (Tuck 1993, J. Austral. Math. Soc. B 35, table 1). Helmbold's formula for it, 4.911, is 7 % too high
CHORD, SPAN, LEAD, SPEED, KT = 75.0, 600.0, 40.0, 20.0, 0.01     # mm, mm, mm, m/s, N m / deg
build(f'''
add_body("Post", Part.makeCylinder(4, 40, V(0, 0, -60)))
wing("Vane", span_mm={SPAN}, root_mm={CHORD}, section="naca0009", te_mm=0.4, symmetric=False, dihedral_deg=90, at=({LEAD}, 0, 0))
ops.set_material("steel", ["Post", "Vane"])
make_part("Stand", ["Post"], grounded=True)
make_part("Moving", ["Vane"])
joint("Turn", moving="Moving", fixed="Stand", kind="revolute", origin=(0, 0, 0), axis="Z")
''')
slope = 4.58606                                                                       # per rad
q = 0.5 * 1.204 * SPEED ** 2
air = q * SPAN * CHORD * 1e-6 * slope * (LEAD + CHORD / 4) * 1e-3 * math.pi / 180     # N m / deg
want = 10 * KT / (KT + air)
TURN = {"query": "wing", "args": {"bodies": [{"body": "Vane", "span": "+Z"}], "speed_m_s": SPEED, "alpha_deg": 0,
                                  "friction": False, "pose": {"Turn": "=joint.Turn"}}, "grid": {"pose.Turn": [-5, 0, 5, 10, 15]}}
one = ask("wing", **{**TURN["args"], "pose": {"Turn": 5}})
near("the stream turns it back with the hand's moment", -one["joints"][0]["load"], 5 * air * math.cos(math.radians(5)), 0.01)
c = ask("coupled", duration_s=6, step_s=0.01, runs={"air": TURN}, watch=["air.joints.Turn.load"], time_limit_s=600, motion={
    "base": "fixed", "collisions": False, "loads": {"Turn": "=air.joints.Turn.load"},
    "springs": {"Turn": {"stiffness": KT, "free_at": 10, "damping": 0.004, "source": SRC}}})
print("  ", str(c.get("summary"))[:500])
rest = ((c.get("signals") or {}).get("joint.Turn") or {}).get("end")
near("on its spring it settles where the hand calculation says", rest, want, 0.01)
near("...where the spring's push is the stream's", -((c["signals"]["air.joints.Turn.load"])["end"]), KT * (10 - rest), 0.02)
check("...and half the step agrees", c["step_check"].get("close") is True, c.get("step_check"))

raise SystemExit(report(min_checks=46))
