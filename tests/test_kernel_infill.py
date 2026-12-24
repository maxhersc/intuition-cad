"""A printed body's infill in `stress` (`kernel/athena_kernel/infill.py`; TOPOLOGY.md
section 6), on the real kernel with gmsh and ccx.

THE HAND CASE: a 150 mm cantilever of 20 x 20 mm section with 2 mm solid walls and
20 % infill. Bending stiffness is E (I_outer - I_core) + E_core I_core with I_outer =
20^4/12 = 13,333 mm^4 and I_core = 16^4/12 = 5,461 mm^4; with E_core = E x 0.2^2 (the
estimate) that is 8,090 E against 13,333 E solid, so the tip moves 1.648 times as far.
The finite-element ratio (infill over solid, the same mesh) must be within 12 %: the
2 mm mesh straddles the 2 mm wall, which the answer says reads a little stiff.

Also pinned: a stated infill modulus is used with its source and is no estimate; the
estimate is named so; the wall and the core are reported apart, the core with its own
strength and safety factor; the walls carry the bending (wall peak over core peak);
and NOT MEASURED, never a number, for no wall thickness or several bodies. Infill with
print_frame was refused until 2026-12-23; it is solved now (`test_kernel_layers.py`). Deliberate break, run here: 100 % infill is the solid beam.
"""
import os

os.environ["AI_CAD_BACKEND"] = "kernel"

from _harness import check, report, section

from _kernel_harness import K, fresh, ok  # noqa: E402

MAT = dict(E_gpa=2.0, poisson=0.35, yield_mpa=40, source="brief: the hand case's own numbers")
BASE = dict(body="beam", fixed=['faces(at="min x")'],
            loads=[{"faces": ['faces(at="max x")'], "force_n": [0, 0, -100]}],
            mesh_mm=2.0, time_limit_s=100, **MAT)


def ask(**args):
    reply = K.request("measure", query="stress", args=args, timeout=300)
    if reply["status"] != "success":
        return {"error": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


fresh()
ok('add_body("beam", Part.makeBox(150, 20, 20))')
solid = ask(**BASE)
if solid.get("reasons") and any("not found" in r or "gmsh" in r or "ccx" in r
                                for r in solid.get("reasons", [])):
    print("SKIP  gmsh or ccx is not here:", solid["reasons"])
    raise SystemExit(0)

section("the hand case: a sandwich beam")
fill = ask(infill={"percent": 20, "wall_mm": 2}, **BASE)


def tip(m):
    return abs(m.get("max_displacement_mm") or 0)


ratio = tip(fill) / max(tip(solid), 1e-12)
check("the tip moves 1.648 times as far as the solid beam's, within 12 %",
      0.88 * 1.648 <= ratio <= 1.12 * 1.648, f"ratio {ratio:.3f}; {fill.get('summary')}")
sec = fill.get("infill") or {}
check("the infill's modulus is the Gibson-Ashby estimate and is named so",
      abs(sec.get("E_core_gpa", {}).get("value", 0) - 0.08) < 1e-6
      and "ESTIMATE" in sec.get("E_core_gpa", {}).get("source", "")
      and "infill.E_gpa" in fill.get("estimates", []), sec)
check("the wall and the core are reported apart; the walls carry the bending",
      (sec.get("wall_peak_mpa") or 0) > 3 * (sec.get("core_peak_mpa") or 1e9), sec)
check("the core has its own strength (estimated) and safety factor",
      isinstance(sec.get("core_safety_factor"), float)
      and abs(sec["core_strength_mpa"]["value"] - 0.3 * 40 * 0.2 ** 1.5) < 1e-3, sec)
check("the answer says the mesh straddles the wall", any("coarser than half the wall" in w
      for w in fill.get("warnings", [])), fill.get("warnings"))
check("the summary says the infill and that its figures are estimated",
      "20 % infill" in fill.get("summary", "") and "ESTIMATED" in fill.get("summary", ""),
      fill.get("summary"))

stated = ask(infill={"percent": 20, "wall_mm": 2, "E_gpa": 0.3,
                     "E_source": "measured: a coupon of this infill"}, **BASE)
ssec = stated.get("infill") or {}
check("a stated infill modulus is used with its source and is no estimate",
      ssec.get("E_core_gpa", {}).get("value") == 0.3
      and "coupon" in ssec.get("E_core_gpa", {}).get("source", "")
      and "infill.E_gpa" not in stated.get("estimates", []), ssec)
check("a stiffer infill moves the tip less", tip(stated) < tip(fill), (tip(stated), tip(fill)))

full = ask(infill={"percent": 100, "wall_mm": 2}, **BASE)
check("a deliberate break: 100 % infill is the solid beam (within 0.5 %)",
      abs(tip(full) / tip(solid) - 1) < 0.005, (tip(full), tip(solid)))

per = ask(infill={"percent": 20, "perimeters": 4, "line_width_mm": 0.5}, **BASE)
check("perimeters x line width is the wall", (per.get("infill") or {}).get("wall_mm") == 2.0,
      per.get("infill"))

section("NOT MEASURED, never a number")
no_wall = ask(infill={"percent": 20}, **BASE)
check("no wall thickness", no_wall.get("status") == "NOT MEASURED"
      and "wall" in no_wall.get("summary", ""), no_wall)
ok('add_body("plate", Part.makeBox(10, 20, 20, V(150, 0, 0)))')
two = ask(infill={"percent": 20, "wall_mm": 2}, bodies=["plate"], **BASE)
check("several bodies", two.get("status") == "NOT MEASURED" and "one body" in two.get("summary", ""),
      two)
both = ask(infill={"percent": 20, "wall_mm": 2},
           print_frame={"build_axis": "z", "E_across_gpa": 1.5, "E_across_source": "guess"},
           **BASE)
check("infill with print_frame is solved, the core's strength across its layers NOT MEASURED",
      both.get("measured") and "NOT MEASURED" in both["print"]["core"]["strength_across"], both)
odd = ask(infill={"percent": 20, "wall_mm": 2, "colour": "red"}, **BASE)
check("a field it does not have is named", odd.get("status") == "NOT MEASURED"
      and "colour" in odd.get("summary", ""), odd)

raise SystemExit(report(min_checks=14))
