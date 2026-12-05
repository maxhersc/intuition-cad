"""A closed linkage: a four-bar whose last pin is a LOOP joint
(SIMULATION_DYNAMICS.md 3.3; `assembly.joint(loop=True)`, `dyn_engine`).

    ground  A = (0, 0) to D = (100, 0)      d = 100 mm
    crank   A to B, a = 30 mm, turned by its joint about +Z at A
    coupler B to C, b = 90 mm
    rocker  D to C, c = 60 mm
    built with the crank at 60 deg, C on the upper branch; s + l = 130 <= p + q
    = 150, so the crank can turn all the way round (Grashof).

The pin at C closes the loop: it is declared `loop=True`, so the kernel's pose
(which needs a tree) leaves it out and the dynamics model holds coupler and
rocker together there. The crank is driven 0 -> +90 deg; the rocker's angle
is compared at every sample with the analytic position solution: C is where
the circle of radius b about B meets the circle of radius c about D (the
branch it was built on), and the rocker's angle is atan2(Cy, Cx - d). The
answer is computed here from the crank angle the run REACHED, so what is
tested is the loop, not the path's tracking.

SKIPS when no kernel is installed or mujoco is missing.
"""
import json
import math
import os

os.environ["AI_CAD_BACKEND"] = "kernel"     # before llm is imported

from _harness import check, report, section

try:
    import mujoco  # noqa: F401
except ImportError:
    print("SKIP  mujoco is not installed (pip install mujoco)")
    raise SystemExit(0)

from _kernel_harness import K, fresh, ok  # noqa: E402

A_, B_, C_, D_ = 30.0, 90.0, 60.0, 100.0
TH0 = 60.0


def circle_meet(p, rp, q, rq, upper=True):
    dx, dy = q[0] - p[0], q[1] - p[1]
    dist = math.hypot(dx, dy)
    a = (rp * rp - rq * rq + dist * dist) / (2 * dist)
    h = math.sqrt(max(rp * rp - a * a, 0.0))
    mx, my = p[0] + a * dx / dist, p[1] + a * dy / dist
    s = 1 if upper else -1
    return (mx - s * h * dy / dist, my + s * h * dx / dist)


def rocker_deg(theta2_deg):
    t = math.radians(theta2_deg)
    b = (A_ * math.cos(t), A_ * math.sin(t))
    c = circle_meet(b, B_, (D_, 0.0), C_)
    return math.degrees(math.atan2(c[1], c[0] - D_)), b, c


ROCK0, B0, C0 = rocker_deg(TH0)


def bar(p, q, z):
    length = math.hypot(q[0] - p[0], q[1] - p[1])
    ang = math.degrees(math.atan2(q[1] - p[1], q[0] - p[0]))
    return (f"_b = Part.makeBox({length:.9f}, 6, 4, V(0, -3, {z}))\n"
            f"_b.rotate(V(0, 0, 0), V(0, 0, 1), {ang:.9f})\n"
            f"_b.translate(V({p[0]:.9f}, {p[1]:.9f}, 0))\n")


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=600)
    if reply["status"] != "success":
        return None, (reply["error"] or "?").strip().splitlines()[-1]
    return reply["measurement"], ""


section("a four-bar built with its loop closed by a LOOP joint")
fresh()
script = (bar((0, 0), (D_, 0), 50) + "add_body('GroundBar', _b)\n"
          + bar((0, 0), B0, 55) + "add_body('CrankBar', _b)\n"
          + bar(B0, C0, 60) + "add_body('CouplerBar', _b)\n"
          + bar((D_, 0), C0, 55) + "add_body('RockerBar', _b)\n"
          + "ops.set_material('aluminium')\n"
          + "".join(f"ops.make_component(component_name='{n}', body_names='{n}Bar'"
                    + (", grounded='yes')\n" if n == "Ground" else ")\n")
                    for n in ("Ground", "Crank", "Coupler", "Rocker"))
          + "ops.joint(joint_name='Crank', component_one='Crank', component_two='Ground', "
            "motion='revolute', origin_x_mm=0, origin_y_mm=0, origin_z_mm=50, axis='z')\n"
          + f"ops.joint(joint_name='Coupler', component_one='Coupler', component_two='Crank', "
            f"motion='revolute', origin_x_mm={B0[0]:.9f}, origin_y_mm={B0[1]:.9f}, "
            f"origin_z_mm=50, axis='z')\n"
          + f"ops.joint(joint_name='Rocker', component_one='Rocker', component_two='Ground', "
            f"motion='revolute', origin_x_mm={D_}, origin_y_mm=0, origin_z_mm=50, axis='z')\n"
          + f"assembly.joint('Pin C', 'Coupler', 'Rocker', 'revolute', "
            f"origin_x_mm={C0[0]:.9f}, origin_y_mm={C0[1]:.9f}, origin_z_mm=50, axis='z', "
            f"loop=True)\n")
built = ok(script)
check("the four-bar builds, its last pin declared as closing the loop",
      built["status"] == "success", str(built.get("error"))[-200:])
posed, err = ask("mass", pose={"Crank": 30})
check("the kernel's pose (a tree) still works: it leaves the loop's pin out",
      posed is not None, err)
ex = K.request("dynamics_export", timeout=120)["export"]
check("the export keeps the pin as a loop joint, and the rocker is not a base",
      [j["name"] for j in ex["joints"] if j["loop"]] == ["Pin C"]
      and [p["name"] for p in ex["parts"] if p["base"]] == ["Ground"], str(ex["joints"]))

section("driven by its crank, the rocker follows the analytic position equation")
got, err = ask("motion", drive={"Crank": {"path": [[0, 0], [1.0, 90]]}}, duration_s=1.1,
               collisions=False)
print("  ", (got or {}).get("summary", err).splitlines()[:5])
s = json.load(open(got["series_path"])) if got else None
worst, at = 0.0, None
if s:
    crank, rock = s["joints"]["Crank"]["value"], s["joints"]["Rocker"]["value"]
    for k in range(0, len(crank), max(1, len(crank) // 200)):
        want = rocker_deg(TH0 + crank[k])[0] - ROCK0
        err_k = abs(rock[k] - want)
        if err_k > worst:
            worst, at = err_k, (s["t_s"][k], crank[k], rock[k], want)
    print(f"   rocker {ROCK0:.4f} deg as built; worst error {worst:.2e} deg at "
          f"t, crank, rocker, analytic = {at}")
    end = rocker_deg(TH0 + crank[-1])[0] - ROCK0
    print(f"   at the end: crank {crank[-1]:.4f}, rocker {rock[-1]:.6f}, analytic {end:.6f}")
check("the crank reaches 90 deg", s and abs(s["joints"]["Crank"]["value"][-1] - 90) < 0.05)
check("the rocker turns with it (it is not left where it was built)",
      s and abs(s["joints"]["Rocker"]["value"][-1]) > 10, str(s and s["joints"]["Rocker"]["value"][-1]))
check("the rocker's angle is the analytic one at every sample, to 1e-3 deg (measured 2.6e-5)",
      s and worst < 1e-3, f"{worst} at {at}")
check("the answer is measured cleanly", got and got["status"] == "measured",
      str(got and (got["status"], got["warnings"])))

raise SystemExit(report(min_checks=7))
