"""The `wing` analysis on the design page (`sim_view_wing.py`, `viewer/sim_wing.js`).

What the tests exist to keep true:

* THE ARROWS STAND ON THE WING, in the design's axes, both halves of a symmetric
  one, and their lift adds to the answer's.
* WHAT DOES NOT HOLD IS NOT DRAWN AS A LIFT: no lengths and no figure in words.
* KEEPING THE PICTURE DOES NOT CHANGE THE ANSWER.

The first half needs no kernel; the second SKIPS without one.
"""
import importlib.util
import os
import re
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="athena-sim-wing-"))
os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_RUNTIME_DIR"] = str(TMP / "runtime")
os.environ["AI_CAD_LOG_DIR"] = str(TMP / "logs")
PROJECT = TMP / "project"
(PROJECT / "parts").mkdir(parents=True)
os.chdir(PROJECT)

from _harness import ROOT, check, report, section  # noqa: E402

spec = importlib.util.spec_from_file_location("sim_view_wing", ROOT / "kernel/athena_kernel/sim_view_wing.py")
view_wing = importlib.util.module_from_spec(spec)
spec.loader.exec_module(view_wing)


def strip(y, lift, margin=0.5, width=10.0):
    return {"surface": "s", "at_mm": [5, y, 0], "force_n": [0.01, 0, lift], "width_mm": width, "chord_mm": 50,
            "cl_max": 1.4, "margin": margin}


def kept(**more):
    return {"strips": [strip(-10, 0.2), strip(10, 0.1, width=5.0)], "frame": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            "stream": [1.0, 0, 0], "alpha_deg": 6.0, "lift_n": 0.3, "side_force_n": 0.0, "not_held": [],
            "solid": ["Main"], "moves": {}, **more}


section("The picture")
got = view_wing.view(kept())
check("an arrow at each strip, along its lift and not its drag",
      [a["at"][1] for a in got["arrows"]] == [-10, 10] and got["arrows"][0]["dir"] == [0, 0, 1], got["arrows"])
check("a length is the lift for each mm of span",
      [a["load"] for a in got["arrows"]] == [0.02, 0.02], got["arrows"])
check("the caption is the lift and the angle", got["words"].startswith("Lift 0.3 N at 6°"), got["words"])
check("  ...and says the stall may come sooner", "sooner" in str(got["keys"]), got["keys"])
turned = view_wing.view(kept(frame=[[0, 1, 0], [-1, 0, 0], [0, 0, 1]]))
check("a flow along another axis is turned back into the design's", turned["arrows"][0]["at"] == [10, 5, 0],
      turned["arrows"][0])
stalled = view_wing.view(kept(strips=[strip(-10, 0.2, margin=-0.1), strip(10, 0.1)],
                              not_held=["STALLED"]))
check("a stalled answer draws no lift", [a["load"] for a in stalled["arrows"]] == [None, None], stalled["arrows"])
check("  ...marks where it is past", [a["past"] for a in stalled["arrows"]] == [True, False])
check("  ...and gives no figure", stalled["words"] == "Wing at 6°: stalled, so the lift is not shown", stalled["words"])
lost = view_wing.view(kept(strips=[strip(-10, 0.2, margin=-0.1)], not_held=["NOT CONVERGED"]))
check("an unconverged round says of no strip that it stalls", lost["arrows"][0]["past"] is False, lost["arrows"])
fin = view_wing.view(kept(lift_n=0.0, side_force_n=1.5))
check("a fin is said by its side force", fin["words"].startswith("Side force 1.5 N"), fin["words"])

import kernel_client  # noqa: E402

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed")
    raise SystemExit(report(min_checks=10))

import athena_mcp  # noqa: E402
import design_page  # noqa: E402

(PROJECT / "parts" / "glider.py").write_text('''
wing("Main", span_mm=600, root_mm=110, tip_mm=70, dihedral_deg=8, section="naca2412", at=(100, 0, 20))
''')
D = "parts/glider.py"
page = design_page.Designs(PROJECT)
agent = athena_mcp.AthenaServer()


def simulate(args):
    block, bad = agent.call_tool("simulate", {"design": D, "query": "wing", "args": args})
    return block[0]["text"], bad


try:
    section("Simulated, then played")
    agent.call_tool("build", {"design": D})
    text, bad = simulate({"speed_m_s": 12, "alpha_deg": 5})
    check("the wing is analysed", not bad and "lift" in text, text[:600])
    sim = {s["kind"]: s for s in page.sims(D)["sims"]}.get("wing") or {}
    arrows = sim.get("arrows") or []
    check("there is a picture of it, of the wing's own bodies", sim.get("solid") == ["Main"] and len(arrows) >= 20,
          str(sim)[:300])
    ys, zs = [a["at"][1] for a in arrows], [a["at"][2] for a in arrows]
    check("both halves, on the span", min(ys) < -250 and max(ys) > 250 and max(map(abs, ys)) <= 300, (min(ys), max(ys)))
    check("placed where the wing was, rising with its dihedral",
          all(100 < a["at"][0] < 210 for a in arrows) and 18 < min(zs) < 30 and 50 < max(zs) < 66, (min(zs), max(zs)))
    check("it holds, so every arrow has its length, up", sim.get("holds") is True
          and all(a["load"] > 0 and a["dir"][2] > 0.9 for a in arrows), arrows[:2])
    lift = float(sim["words"].split()[1])
    check("the caption's lift is the answer's", abs(lift - float(re.search(r"lift ([0-9.]+) N", text)[1])) < 0.006,
          (sim["words"], text[:200]))

    section("Past the stall")
    text, bad = simulate({"speed_m_s": 12, "alpha_deg": 20})
    sim = {s["kind"]: s for s in page.sims(D)["sims"]}.get("wing") or {}
    check("the new one replaces the old, with no lift drawn",
          sim.get("holds") is False and all(a["load"] is None for a in sim.get("arrows") or [])
          and "not shown" in sim.get("words", ""), sim.get("words"))

    section("Stated surfaces, and a changed design")
    text, bad = simulate({"speed_m_s": 12, "alpha_deg": 3, "friction": False, "surfaces": {"section": "naca0012", "stations": [
        {"y_mm": 0, "chord_mm": 80}, {"y_mm": 200, "chord_mm": 80}]}})
    sim = {s["kind"]: s for s in page.sims(D)["sims"]}.get("wing") or {}
    check("a surface of no body is drawn too, and says the stall was not checked",
          "Stall not checked" in str(sim.get("keys")) and sim.get("solid") == [], sim.get("words"))
    (PROJECT / D).write_text((PROJECT / D).read_text().replace("span_mm=600", "span_mm=500"))
    check("what was simulated on the old design is not played", page.sims(D)["sims"] == [])
    agent.call_tool("build", {"design": D})
    check("  ...even after it is built again", page.sims(D)["sims"] == [])
finally:
    agent.close()
    page.engine.close()

raise SystemExit(report(min_checks=19))
