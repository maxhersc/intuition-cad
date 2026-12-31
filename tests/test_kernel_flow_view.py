"""What the design page plays of a `flow` (`sim_view_flow.py`), on the real
kernel through the server: a block in a duct with a fan behind the air.

What the tests exist to keep true: the lines go round the block, never through
it, and run with the air; the face the air hits is at a higher pressure than the
face behind; the file stays small; and a changed design plays nothing.

SKIPS when no kernel is installed.
"""
import base64
import os
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="athena-flow-view-"))
os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_RUNTIME_DIR"] = str(TMP / "runtime")
os.environ["AI_CAD_LOG_DIR"] = str(TMP / "logs")
os.environ["AI_CAD_FREE_MEMORY_MB"] = "2500"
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

DUCT = '''P = {"block": 20.0}
add_body("Block", Part.makeBox(P["block"], P["block"], 30, V(50, 20, 0)), kind="made")
'''
D = "parts/duct.py"
(PROJECT / D).write_text(DUCT)


def numbers(text, kind="f"):
    return memoryview(base64.b64decode(text)).cast(kind).tolist()


page = design_page.Designs(PROJECT)
agent = athena_mcp.AthenaServer()

section("Simulated, then kept for the page")
agent.call_tool("build", {"design": D})
block, bad = agent.call_tool("simulate", {"design": D, "query": "flow", "args": {
    "domain": {"box": [[0, 0, 0], [130, 60, 30]]}, "inlet_c": 25, "source": "brief",
    "fans": [{"side": "min x", "flow_m3_h": 6}], "openings": [{"side": "max x"}],
    "cell_mm": 2.5, "time_limit_s": 60}})
check("the flow was solved", not bad and "m3/h through" in block[0]["text"], block[0]["text"][:300])
got = {s["kind"]: s for s in page.sims(D)["sims"]}.get("flow")
check("the page is given the flow", got is not None and got["names"] == ["Block"])

if got:
    size = (PROJECT / "build/page/parts__duct.sims/flow.json").stat().st_size
    check("the file is small", size < 4_000_000, size)
    points = numbers(got["points"])
    lines, at = [], 0
    for n in got["lengths"]:
        lines.append([points[3 * i:3 * i + 3] for i in range(at, at + n)])
        at += n
    times = numbers(got["times"])
    check("there are many paths, with a speed and a time at every point", len(lines) > 20
          and at == len(times) == len(numbers(got["speeds"])) == len(points) // 3, len(lines))
    inside = [p for line in lines for p in line if 51.5 < p[0] < 68.5 and 21.5 < p[1] < 38.5 and p[2] < 28.5]
    check("no path goes through the block", not inside, inside[:3])
    check("they stay in the duct", all(-0.1 <= p[0] <= 130.1 and -0.1 <= p[1] <= 60.1 and -0.1 <= p[2] <= 30.1
                                       for line in lines for p in line))
    downstream = sum(1 for line in lines if line[-1][0] > line[0][0])
    check("they run with the air", downstream > 0.9 * len(lines), (downstream, len(lines)))
    check("time only goes forward along a path", all(b >= a for a, b in zip(times, times[1:])
                                                     if b != 0))
    skin = got["skins"][0]
    where, value = numbers(skin["positions"]), numbers(skin["values"])
    face = {x: [v for i, v in enumerate(value) if abs(where[3 * i] - x) < 1e-3
                and 22 < where[3 * i + 1] < 38 and where[3 * i + 2] < 28] for x in (50, 70)}
    means = [sum(v) / max(len(v), 1) for v in face.values()]
    check("the face the air hits is at the higher pressure", len(face[50]) > 4 and means[0] > means[1], means)
    check("a flat face is split finely enough to show a change", len(face[50]) > 30, len(face[50]))
    check("the speeds reach what was solved", 0 < got["speed_top"] <= got["fastest_m_s"] * 1.2,
          (got["speed_top"], got["fastest_m_s"]))

section("A changed design")
(PROJECT / D).write_text(DUCT.replace("20.0", "22.0"))
check("what was solved on the old one is not played", page.sims(D)["sims"] == [])

raise SystemExit(report(min_checks=11))
