"""Loads from a motion become stress cases (`kernel/athena_kernel/dyn_loads.py`,
SIMULATION_DYNAMICS.md 4.4). Pure: no kernel, no engine.

A motion answer's `worst` instant is written here by hand: the moving part
turned 90 deg about +Z (R maps its as-built frame to the world), the fixed part
not turned, a force of [1, 0, -2] N on the moving part through the joint and a
moment [0, 0.3, 0.05] N*m about the joint's origin at (100, 0, 25) mm, the
joint's axis +Y as built (which the moving part's turn makes -X in the world).

Worked by hand: R = Rz(90) = [[0, -1, 0], [1, 0, 0], [0, 0, 1]], so a world
vector v is R^T v in the part's frame: [1, 0, -2] -> [0, -1, -2]; the moment
[0, 0.3, 0.05] -> [0.3, 0, 0.05]; the axis -X in the world -> [0, 1, 0], so the
moment along it is 0 and across it 0.3041 N*m. The fixed side takes the
opposite force, in a frame that is the world's.

What the tests keep true:

* THE FORCE IS IN THE PART'S AS-BUILT FRAME, which is the frame `stress`
  analyses the body in.
* THE FIXED SIDE TAKES THE OPPOSITE.
* A FACE IS NEVER GUESSED: without faces, body and fixed the case is not ready
  and names what is missing.
* WHAT `stress` CANNOT TAKE IS SAID: the moment, the part's own inertia, and
  gravity when the part is turned.
"""
import math
from pathlib import Path

from _harness import check, report, section

import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location(
    "athena_dyn_loads", Path(__file__).resolve().parent.parent / "kernel" / "athena_kernel" / "dyn_loads.py")
D = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(D)

RZ90 = [[0, -1, 0], [1, 0, 0], [0, 0, 1]]
I3 = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
SNAP = {"t_s": 0.25, "force_world_n": [1.0, 0.0, -2.0],
        "moment_world_nm": [0.0, 0.3, 0.05], "origin_world_mm": [0.0, 100.0, 25.0],
        "R_moving": RZ90, "R_fixed": I3, "at_moving_mm": [0, 0, 0],
        "at_fixed_mm": [0, 0, 0], "axis_world": [-1.0, 0.0, 0.0],
        "pose": {"Elbow": 90.0}}
ANSWER = {"joints": [{"joint": "Elbow", "moving": "Link2Part", "fixed": "Link1Part",
                      "worst": {"force": SNAP, "load": SNAP}}]}


def near(a, b, tol=1e-9):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


section("the moving side, turned 90 deg: the force in its own frame")
c = D.load_case(ANSWER, "Elbow")
check("the force is R^T F = [0, -1, -2]", near(c["force_n"], [0, -1, -2]), str(c["force_n"]))
check("  ...and its size is sqrt(5)", abs(c["force_magnitude_n"] - math.sqrt(5)) < 1e-6)
check("the moment is R^T M = [0.3, 0, 0.05]", near(c["moment_nm"], [0.3, 0, 0.05]),
      str(c["moment_nm"]))
check("the axis is +Y in the part's frame, so nothing of the moment is along it",
      near(c["axis"], [0, 1, 0]) and abs(c["moment_along_axis_nm"]) < 1e-12, str(c))
check("  ...and 0.3041 N*m is across it",
      abs(c["moment_across_axis_nm"] - math.hypot(0.3, 0.05)) < 1e-6)
check("the joint's origin is carried into the part's frame: (100, 0, 25)",
      near(c["origin_mm"], [100, 0, 25], 1e-9), str(c["origin_mm"]))
check("turned 90 deg, so gravity is not -Z for it and `gravity` is left false",
      abs(c["turned_deg"] - 90) < 1e-9 and c["stress_args"]["gravity"] is False
      and any("turned 90 deg" in w for w in c["not_carried"]), str(c["not_carried"]))
check("with no faces, body or fixed named, it is not ready and says what is missing",
      not c["ready"] and c["missing"] == ["faces", "body", "fixed"]
      and "still names" in c["summary"], c["summary"])
check("the moment and the part's own inertia are named as not carried",
      any("takes no moment" in w for w in c["not_carried"])
      and any("own inertia" in w for w in c["not_carried"]))

section("the fixed side takes the opposite, in its own (unturned) frame")
f = D.load_case(ANSWER, "Elbow", side="fixed", faces='faces(at="max x")',
                body="Link1", fixed='faces(at="min x")')
check("the fixed side's force is -F = [-1, 0, 2]", near(f["force_n"], [-1, 0, 2]),
      str(f["force_n"]))
check("  ...its part is the fixed one", f["part"] == "Link1Part")
check("  ...level, so `gravity` is true", f["stress_args"]["gravity"] is True)
check("with faces, body and fixed named the case is ready, in stress's shape",
      f["ready"] and f["stress_args"] == {
          "body": "Link1", "fixed": 'faces(at="min x")',
          "loads": [{"faces": 'faces(at="max x")', "force_n": [-1.0, 0.0, 2.0]}],
          "gravity": True}, str(f["stress_args"]))

section("with moment=True, the moment rides on the load in the FEM session's shape")
w = D.load_case(ANSWER, "Elbow", moment=True)
load = w["stress_args"]["loads"][0]
check("moment_nmm is R^T M in N*mm: [300, 0, 50]", near(load["moment_nmm"], [300, 0, 50], 1e-6),
      str(load))
check("  ...about the joint's origin in the part's frame", near(load["about_mm"], [100, 0, 25]))
check("  ...and the moment is no longer named as left out",
      not any("takes no moment" in x for x in w["not_carried"]), str(w["not_carried"]))

section("a joint or an instant that is not there is said")
for bad, args in (("no joint", {"joint": "Wrist"}),
                  ("no side", {"joint": "Elbow", "side": "left"}),
                  ("no instant", {"joint": "Elbow", "instant": "worst"})):
    try:
        D.load_case(ANSWER, **args)
        said = ""
    except ValueError as exc:
        said = str(exc)
    check(f"{bad}: refused in a sentence", bool(said), said)

raise SystemExit(report(min_checks=19))
