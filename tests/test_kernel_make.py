"""Whether a body can be made as stated: `simulate("make")` (`kernel/athena_kernel/
manufacture.py`, TOPOLOGY.md section 12), on the real kernel, with shapes whose answers
are worked by hand.

  * A 40 x 40 x 20 mm block, molded, pulled along z: no undercut; its four sides have
    0 deg of draft (4 x 40 x 20 = 3,200 mm2 under any draft).
  * The same block with a 4 mm deep, 2 mm tall groove round its middle: the groove's
    roof and floor are flat to the pull, but its inner wall (4 x 32 x 2 = 256 mm2) and
    the roof (which faces down, under the block's top half) are UNDERCUT along z; along
    x the groove's floor and roof are free but two of its inner walls are not.
  * A cup (a 40 mm cube with a 30 x 30 x 30 pocket from the top), machined: a 3-axis
    machine reaches every face; the pocket's four vertical inside corners are sharp
    along z (4 x 30 = 120 mm); with a 3 mm fillet on them they are not sharp, and a
    5 mm tool's radius is bigger than the 3 mm fillet.
  * A closed hollow box (a void inside): no tool reaches the void's 6 faces.

And: a body with no process is named and not judged; `add_body(process=)` stamps it
and `state` shows it; the acceptance kinds pass and fail on these numbers, and read NOT
MEASURED when no body was measured. Deliberate break, run here: making `_blocked`
always False reads the groove as no undercut and fails the groove's checks.
"""
import os
import tempfile
from pathlib import Path

from _harness import check, report, section

import kernel_client

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed — " + kernel_client.install_hint())
    raise SystemExit(0)

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ.pop("AI_CAD_KERNEL_UNFENCED", None)

import acceptance  # noqa: E402
import llm  # noqa: E402
import program_recipe as pr  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-make-"))
K = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log",
                         home=TMP / "home", store=TMP / "store")
kernel_client.shared = lambda: K


def build(code):
    r = pr.run(code, llm.run_script_in_fusion)
    assert r["status"] == "success", (r.get("error") or "")[-800:]
    return r


def make(**args):
    reply = K.request("measure", query="make", args=args, timeout=300)
    assert reply["status"] == "success", reply.get("error")
    return reply["measurement"]


def row(m, name):
    return next(r for r in m["bodies"] if r["body"] == name)


build('''add_body("block", Part.makeBox(40, 40, 20), process="molded")
g = Part.makeBox(40, 40, 20, V(50, 0, 0)).cut(
    Part.makeBox(40, 40, 2, V(50, 0, 9)).cut(Part.makeBox(32, 32, 2, V(54, 4, 9))))
add_body("groove", g, process="molded")
add_body("plain", Part.makeBox(10, 10, 10, V(0, 60, 0)))''')

section("molded")
m = make(pull="z", min_draft_deg=1, draft_source="brief: 1 deg for this mold")
b, g = row(m, "block"), row(m, "groove")
check("the block pulled along z has no undercut", b["undercut_mm2"] == 0, b)
check("its four sides are under 1 deg of draft: 3,200 mm2 (within 2 %)",
      abs(b["under_min_draft_mm2"] - 3200) <= 64, b["under_min_draft_mm2"])
check("the groove is undercut along z: about its roof (32 x 32 ring) and inner wall",
      g["undercut_mm2"] > 200, g["undercut_mm2"])
check("the groove's undercut places say where",
      any(abs(p["at_mm"][2] - 10) < 1.5 for p in g["pulls"][0]["undercut_places"]),
      g["pulls"][0]["undercut_places"])
check("a body with no process is named, not judged",
      "plain" in m["no_process"] and "plain" in m["summary"], m["no_process"])
auto = make(body="groove")
check("no pull stated: x, y and z are each tried and the least undercut is first",
      len(row(auto, "groove")["pulls"]) == 3
      and row(auto, "groove")["pulls"][0]["undercut_mm2"]
      <= row(auto, "groove")["pulls"][-1]["undercut_mm2"], row(auto, "groove")["pull"])
check("no draft stated: bands only, nothing judged",
      "under_min_draft_mm2" not in row(auto, "groove")
      and "draft_bands" in row(auto, "groove")["pulls"][0], row(auto, "groove").keys())

state = K.request("get_state")["state"]
procs = {b["name"]: b.get("process") for b in state["bodies"]}
check("add_body(process=) is in the state", procs.get("block") == "molded"
      and procs.get("plain") is None, procs)

section("machined")
build('''cup = Part.makeBox(40, 40, 40).cut(Part.makeBox(30, 30, 30, V(5, 5, 10)))
add_body("cup", cup, process="machined")
r = Part.makeBox(40, 40, 40, V(60, 0, 0)).cut(Part.makeBox(30, 30, 30, V(65, 5, 10)))
edges = [e for e in r.Edges if abs(e.Curve.Direction.z) > 0.99 and abs(e.Length - 30) < 1e-6
         and 64 < e.BoundBox.XMin < 96 and 4 < e.BoundBox.YMin < 36]
add_body("round", r.makeFillet(3, edges), process="machined")
add_body("void", Part.makeBox(30, 30, 30, V(0, 60, 0)).cut(Part.makeBox(10, 10, 10, V(10, 70, 10))),
         process="machined")''')
m = make(tool_radius_mm=5, tool_source="brief: a 10 mm end mill")
cup, rnd, void = row(m, "cup"), row(m, "round"), row(m, "void")
check("a 3-axis machine reaches every face of the cup", cup["unreachable_mm2"] < 1, cup)
check("the cup's pocket has four sharp inside corners along z (120 mm)",
      cup["sharp_inside_corners"] == 4 and abs(cup["sharp_inside_length_mm"] - 120) < 0.5, cup)
check("filleted, they are not sharp", rnd["sharp_inside_corners"] == 0, rnd)
check("and the 3 mm fillet is under the 5 mm tool's radius",
      rnd.get("inside_radius_under_tool_count") == 4, rnd.get("inside_radius_under_tool"))
check("no tool reaches a closed void (6 x 100 = 600 mm2, within 5 %)",
      abs(void["unreachable_mm2"] - 600) <= 30, void["unreachable_mm2"])
only_z = make(body="cup", tool_axes=["+z"])
check("a tool only from above (+z) reaches the outside walls by its side, not the "
      "underside (1,600 mm2, within 2 %)",
      abs(row(only_z, "cup")["unreachable_mm2"] - 1600) <= 32, row(only_z, "cup")["unreachable_mm2"])

section("acceptance")


def measure(query, **args):
    return make(**args) if query == "make" else {}


def judge(kind, sim, limits):
    item, problems = acceptance.normalise_item({"id": "i", "says": "s", "kind": kind,
                                                **sim, **limits})
    assert not problems, problems
    state = {"bodies": [{"name": n, "volume_cm3": 1.0} for n in ("cup", "round", "void")]}
    return acceptance.evaluate([item], state, measure=measure)[0]


r1 = judge("make_sharp_inside", {"body": "cup"}, {"max": 0, "limit_source": "brief"})
check("make_sharp_inside fails on the cup and says where",
      r1.status == "fail" and "4 sharp inside" in r1.measured and "at" in r1.measured, r1.measured)
r2 = judge("make_sharp_inside", {"body": "round"}, {"limit_source": "brief"})
check("and passes on the filleted one", r2.status == "pass", r2.measured)
r3 = judge("make_unreachable", {"body": "void"}, {"max_mm2": 0, "limit_source": "brief"})
check("make_unreachable fails on the void", r3.status == "fail", r3.measured)
r4 = judge("make_undercut", {"body": "cup", "process": "printed"},
           {"max_mm2": 0, "limit_source": "brief"})
check("no body measured for it (printed) is NOT MEASURED", r4.status == "unmeasured", r4.measured)

raise SystemExit(report(min_checks=18))
