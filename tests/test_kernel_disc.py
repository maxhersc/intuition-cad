"""A propeller's push in `flow` as a disc (`air_disc.py`, docs/sim/links.md) on the real kernel: what
goes into the fluid is what `propeller` gives, the body itself stands aside for it, a bar in the wash
is pushed the way the wash goes, and what a disc needs is said. Momentum theory: test_voxel_flow.py.

SKIPS when no kernel is installed."""
import atexit
import math
import os
import shutil
import tempfile

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_RESULT_CACHE"] = tempfile.mkdtemp(prefix="disc-cache-")
atexit.register(shutil.rmtree, os.environ["AI_CAD_RESULT_CACHE"], ignore_errors=True)

from _harness import check, report, section  # noqa: E402
from _kernel_harness import K, fresh, ok  # noqa: E402

import program_recipe as pr  # noqa: E402

SRC = "brief: test input"


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=600)
    if reply["status"] != "success":
        return {"measured": False, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def near(got, want, tol):
    return got is not None and abs(got / want - 1) < tol


fresh()
ok(pr.script('blade("Prop", [{"r_mm": 15, "chord_mm": 20, "pitch_deg": 30}, {"r_mm": 60, "chord_mm": 22, "pitch_deg": 15}, '
             '{"r_mm": 120, "chord_mm": 10, "pitch_deg": 8}], count=2, hub_mm=12, bore_mm=6, section="naca4412", '
             'te_mm=0.4, hand="left")'), timeout=300)
ok('add_body("bar", Part.makeBox(240, 60, 60, App.Vector(-120, -30, -180)))')
FLY = {"rpm": 5000, "speed_m_s": 4}
SIDE = 720
WIND = dict(inlet_c=20, source=SRC, turbulence="laminar", cell_mm=60, time_limit_s=200,
            domain={"box": [[-SIDE / 2, -SIDE / 2, -720], [SIDE / 2, SIDE / 2, 360]]},
            sides={f"{e} {a}": "symmetry" for a in "xy" for e in ("min", "max")},
            fans=[{"side": "max z", "flow_m3_h": 4 * (SIDE / 1e3) ** 2 * 3600}], openings=[{"side": "min z"}],
            detail=[{"box": [[-150, -150, -300], [150, 150, 60]], "cell_mm": 20}], converge=False)

section("a propeller in the stream it was solved for, and a bar behind it")
alone = ask("propeller", body="Prop", **FLY)
still = ask("flow", bodies=["bar"], **WIND)
m = ask("flow", discs=[{"ask": {"body": "Prop", **FLY}}], **WIND)
print("  ", m.get("summary"))
d = (m.get("discs") or [{}])[0]
check("the thrust and the torque put on the air are the propeller's",
      near(d.get("thrust_n"), alone["thrust_n"], 2e-3) and near(abs(d.get("torque_nm", 0)), alone["torque_nm"], 5e-3), (d, alone["summary"]))
check("it is in the flow as its push, not as a body", [r["body"] for r in m.get("bodies", [])] == ["bar"], m.get("bodies"))
check("a little less goes through it than in a clean stream, for the bar stands in its way",
      4 < d.get("alone_m_s", 0) and 0.8 < d.get("through_m_s", 0) / d.get("alone_m_s", 1) < 1, d)
bar, was = (x["bodies"][0]["force_n"] if x.get("measured") else [0, 0, 0] for x in (m, still))
print("   the bar:", was, "N without it,", bar, "N in its wash")
check("the bar behind is pushed harder the way the air goes", bar[2] < 1.2 * was[2] < 0, (was, bar))

section("the same push stated, tilted")
way = [0.0, math.sin(0.3), math.cos(0.3)]
m = ask("flow", bodies=["bar"], discs=[{"name": "fan", "at": [0, 0, 0], "direction": way, "tip_mm": 110, "hub_mm": 20,
                                   "thrust_n": 2.0, "torque_nm": 0.05, "hand": "left"}], **WIND)
d = (m.get("discs") or [{}])[0]
check("a tilted disc puts its whole push and turn on the air",
      near(d.get("thrust_n"), 2.0, 1e-3) and near(d.get("torque_nm"), 0.05, 1e-3), m.get("summary"))
check("...and says it is coarse", any("cells across" in w for w in m.get("warnings") or []), m.get("warnings"))

section("what it needs is said")
for label, disc, words in (
        ("no place", {"tip_mm": 100, "thrust_n": 1, "direction": "+z"}, "at is missing"),
        ("a stated blade with no place", {"ask": {"rpm": 1000}, "thrust_n": 1}, "both `ask`"),
        ("several speeds", {"ask": {"body": "Prop", "rpm": [1, 2]}}, "one point")):
    m = ask("flow", bodies=[], discs=[disc], **WIND)
    check(label, not m.get("measured") and words in m["summary"], m["summary"])
m = ask("flow", bodies=["bar"], engine="fitted", discs=[{"ask": {"body": "Prop", **FLY}}], **WIND)
check("the fitted engine does not take one", not m.get("measured") and "box engine" in m["summary"], m["summary"])

raise SystemExit(report(min_checks=10))
