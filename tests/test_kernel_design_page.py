"""The design page on the real kernel: a build, a joint moved, what was simulated (`design_page.py`,
`kernel/athena_kernel/posing.py`).

A bar on a hinge swings into a post: it first touches at 12.0071 degrees, by
trigonometry (`_arm_fixture.GATE`'s numbers), so 10 is clear and 13 is not.

What the tests exist to keep true:

* THE ANSWER FOR A POSE DOES NOT DEPEND ON WHAT WAS ASKED BEFORE. The as-built
  overlap is measured on the same copies the pose stands on; leaving them there
  lost the drawn overlap of the first collision and would have mismeasured the
  pairs after it.
* IT READS AND NEVER WRITES: no file of the agent's, and not the design.
* A SCREW IN ITS THREAD IS NOT A COLLISION; more overlap than as built is.

SKIPS when no kernel is installed.
"""
import base64
import json
import math
import os
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="athena-page-kernel-"))
os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_RUNTIME_DIR"] = str(TMP / "runtime")
os.environ["AI_CAD_LOG_DIR"] = str(TMP / "logs")
PROJECT = TMP / "project"
(PROJECT / "parts").mkdir(parents=True)
os.chdir(PROJECT)

from _harness import check, report, section  # noqa: E402

import kernel_client  # noqa: E402

if kernel_client.find_kernel() is None:
    print("SKIP  no CAD kernel installed")
    raise SystemExit(0)

import athena_mcp  # noqa: E402
import design_page  # noqa: E402

GATE = '''P = {"arm": 80.0}
add_body("Base", Part.makeBox(120, 120, 5, V(-30, -30, -5)), kind="made")
add_body("Post", Part.makeBox(10, 10, 20, V(60, 20, 0)), kind="made")
add_body("Bar", Part.makeBox(P["arm"], 10, 10, V(0, -5, 0)), kind="made")
add_body("Pin", Part.makeCylinder(2, 12, V(0, 0, -2)), kind="made")
make_part("Frame", ["Base", "Post", "Pin"])
make_part("Gate", ["Bar"])
joint("Swing", moving="Gate", fixed="Frame", kind="revolute", axis="z", origin=(0, 0, 0), range=(-90, 90))
'''
FILE = PROJECT / "parts" / "gate.py"
FILE.write_text(GATE)


def floats(text):
    return memoryview(base64.b64decode(text)).cast("f")


page = design_page.Designs(PROJECT)
D = "parts/gate.py"

try:
    section("Built")
    check("a pose before the design is run says to run it", page.pose(D, {})["ok"] is False)
    ran = page.run(D)
    data = ran.get("data") or {}
    check("the file is built and drawn", ran["ok"] and [b["name"] for b in data["bodies"]]
          == ["Base", "Post", "Bar", "Pin"], ran["text"][:200])
    check("the joint comes with its axis, origin and limits",
          [(j["name"], j["axis"], j["origin_mm"], j["min"], j["max"], j["moving"]) for j in data["joints"]]
          == [("Swing", [0, 0, 1], [0, 0, 0], -90, 90, "Gate")], data["joints"])

    section("What the person picked")
    bar = next(b for b in data["bodies"] if b["name"] == "Bar")
    top = next(i for i, f in enumerate(bar["faces"]) if f.get("normal") == [0, 0, 1])
    edge = bar["edge_runs"][0]
    saved = page.marks(D, {"picks": [
        {"kind": "face", "body": "Bar", "index": top, "at": bar["faces"][top]["centroid_mm"],
         "info": bar["faces"][top]},
        {"kind": "edge", "body": "Bar", "index": edge["index"], "at": [0, 0, 0], "info": edge}],
        "comments": []})
    kept = json.loads((PROJECT / "build/page/parts-gate.marks.json").read_text())
    check("each pick is kept with a selector", saved["ok"] and [bool(m["selector"]) for m in kept["picks"]]
          == [True, True], kept["picks"])
    check("a face is said by what it is", kept["picks"][0]["selector"]
          == 'faces(normal="+z", at="max z")', kept["picks"][0]["selector"])
    stale = page.marks(D, {"picks": [{"kind": "face", "body": "Bar", "index": top, "at": [999, 0, 0]}]})
    kept = json.loads((PROJECT / "build/page/parts-gate.marks.json").read_text())
    check("a face that is not where it was clicked gets no selector",
          stale["ok"] and kept["picks"][0]["selector"] is None, kept["picks"])

    section("A joint moved")
    first = page.pose(D, {"Swing": 20}, True)
    hit = (first.get("collisions") or [{}])[0]
    check("the bar is in the post at 20 degrees, and the shared volume is drawn",
          (hit.get("a"), hit.get("b")) == ("Post", "Bar") and hit["overlap_mm3"] > 100
          and len((hit.get("shape") or {}).get("triangles") or []) >= 12, first)
    again = page.pose(D, {"Swing": 20}, True)
    check("the second answer is the first one", again["collisions"] == first["collisions"])
    check("10 degrees is clear and 13 is not",
          [len(page.pose(D, {"Swing": v})["collisions"]) for v in (10, 13)] == [0, 1])
    moved = first["moves"]["Bar"]
    c, s = math.cos(math.radians(20)), math.sin(math.radians(20))
    check("the bar's motion is the turn itself, and the frame stays",
          all(abs(a - b) < 1e-6 for a, b in zip(moved, [c, -s, 0, 0, s, c, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]))
          and first["moves"]["Post"] == [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], moved)
    check("the pin through the bar shared volume as built: said apart, not a collision",
          [(r["a"], r["b"]) for r in again["as_built"]] == [("Bar", "Pin")], again["as_built"])
    past = page.pose(D, {"Swing": 120})
    check("past its limit a joint is still drawn, and said",
          past["ok"] and past["past_limits"][0]["joint"] == "Swing", past.get("past_limits"))
    check("an unknown joint is a sentence", "Swung" in page.pose(D, {"Swung": 1})["text"])
    check("nothing about the design changed", page.status(D)["changed"] is False
          and FILE.read_text() == GATE)

    section("What the agent simulated, to be played")
    agent = athena_mcp.AthenaServer()
    check("nothing simulated is nothing to play", page.sims(D)["sims"] == [] and page.status(D)["sims"] == [])
    agent.call_tool("build", {"design": D})
    agent.call_tool("simulate", {"design": D, "query": "sweep",
                                 "args": {"joints": [{"joint": "Swing", "from": -10, "to": 10}]}})
    block, bad = agent.call_tool("simulate", {"design": D, "query": "stress", "args": {
        "body": "Bar", "fixed": ['faces(normal="-x")'], "loads": [{"faces": 'faces(normal="+x")', "force_n": [0, 0, -50]}],
        "E_gpa": 3, "poisson": 0.35, "source": "brief"}})
    got = {s["kind"]: s for s in page.sims(D)["sims"]}
    check("the sweep's joints and range are kept",
          got.get("sweep", {}).get("sequences") == [{"joints": ["Swing"], "range": {"Swing": [-10, 10]}}], got.get("sweep"))
    if not block[0]["text"].startswith("NOT MEASURED"):
        heard = got.get("stress") or {}
        check("the stress field is kept: the surface, a value at every point and how it moved",
              heard.get("names") == ["Bar"] and heard["peak"] > 0 and len(floats(heard["positions"])) == 3 * len(floats(heard["values"]))
              and len(floats(heard["moved"])) == len(floats(heard["positions"])), block[0]["text"][:300])
    else:
        print("SKIP  the stress solver is not installed")
    check("the page is told there is something to play", "sweep" in page.status(D)["sims"])

    section("Following the file")
    FILE.write_text(GATE.replace("80.0", "90.0"))
    now = page.status(D)
    check("a file that changed is said to have changed", now["changed"], now)
    check("  ...and what was simulated on the old one is not played", now["sims"] == [], now["sims"])
    FILE.write_text(GATE.replace("add_body(\"Pin\"", "add_bodi(\"Pin\""))
    bad = page.run(D)
    check("a file that does not build says why", not bad["ok"] and "add_bodi" in bad["text"])
    check("  ...and is not tried again until it changes", page.status(D)["changed"] is False)

    FILE.write_text("# nothing yet\n")
    check("a file with no code is said to have none",
          page.status(D)["code"] is False and D in page.listing()["empty"])

    section("One file")
    FILE.write_text(GATE)
    page.run(D)
    saved = page.save(D)
    text = (PROJECT / saved["path"]).read_text()
    check("the view is saved as one file that needs no server",
          saved["ok"] and '"live":false' in text and '"name":"Swing"' in text, saved)

    section("The agent's tool")
    blocks, wrong = agent.call_tool("page", {"design": "nothing"})
    check("a design that is not there is a sentence", wrong and "does not exist" in blocks[0]["text"])
    blocks, wrong = agent.call_tool("page", {"design": "gate"})
    url = next((w for w in blocks[0]["text"].split() if w.startswith("http://127.0.0.1:")), "")
    check("`page` starts the server and gives the link to that design",
          not wrong and url.endswith("?design=parts/gate.py")
          and design_page._ask(url.split("?")[0], "api/ping")["pid"] != os.getpid(), blocks[0]["text"])
    blocks, _ = agent.call_tool("page", {})
    check("asked again, it is the same server", url.split("?")[0] in blocks[0]["text"])
    design_page._ask(url.split("?")[0], "api/quit", post=True)
    agent.close()
finally:
    page.engine.close()

raise SystemExit(report(min_checks=22))
