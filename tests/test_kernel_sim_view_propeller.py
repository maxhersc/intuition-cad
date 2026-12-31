"""What the design page draws of a `simulate("propeller")` (`sim_view_propeller.py`): the drawn
surface lies on the built blades (turning, pitched, moved, left-handed, read from the record or
sliced), the analysis's answer is kept and written once, nothing is coloured where it does not
hold, and a described or designed blade is drawn at the origin with nothing hidden.

SKIPS when no kernel is installed."""
import atexit
import base64
import json
import math
import os
import shutil
import struct
import tempfile

os.environ["AI_CAD_BACKEND"] = "kernel"
os.environ["AI_CAD_RESULT_CACHE"] = tempfile.mkdtemp(prefix="simview-cache-")
atexit.register(shutil.rmtree, os.environ["AI_CAD_RESULT_CACHE"], ignore_errors=True)

from _harness import check, report, section  # noqa: E402
from _kernel_harness import K, fresh, ok  # noqa: E402

import program_recipe as pr  # noqa: E402

OUT = tempfile.mkdtemp(prefix="simview-")
atexit.register(shutil.rmtree, OUT, ignore_errors=True)

STATIONS = ("[{'r_mm': 15, 'chord_mm': 18, 'pitch_deg': 32}, {'r_mm': 45, 'chord_mm': 22, 'pitch_deg': 20},"
            " {'r_mm': 75, 'chord_mm': 10, 'pitch_deg': 11}]")


def ask(query, **args):
    reply = K.request("measure", query=query, args=args, timeout=900)
    if reply["status"] != "success":
        return {"measured": False, "summary": (reply["error"] or "?").strip().splitlines()[-1]}
    return reply["measurement"]


def build(code):
    fresh()
    return ok(pr.script(code), timeout=300)


def unpack(text, fmt):
    raw = base64.b64decode(text)
    return struct.unpack(f"<{len(raw) // 4}{fmt}", raw)


def written(stamp):
    got = ask("sim_views", folder=OUT, stamp=stamp)
    if "propeller" not in (got.get("written") or []):
        return None
    with open(os.path.join(OUT, "propeller.json")) as f:
        return json.load(f)


def on_body(sim, name, k=0):
    """The farthest a sample of blade *k*'s drawn points lies from *name*."""
    p = unpack(sim["blade"]["positions"], "f")
    points = [p[i:i + 3] for i in range(0, len(p), 3)]
    c, a = sim["centre"], sim["axis"]
    angle = 2 * math.pi * k / sim["count"]
    worst = 0.0
    for q in points[5::97]:
        d = [q[i] - c[i] for i in range(3)]
        cross = [a[1] * d[2] - a[2] * d[1], a[2] * d[0] - a[0] * d[2], a[0] * d[1] - a[1] * d[0]]
        dot = sum(a[i] * d[i] for i in range(3))
        turned = [c[i] + d[i] * math.cos(angle) + cross[i] * math.sin(angle) + a[i] * dot * (1 - math.cos(angle))
                  for i in range(3)]
        got = ask("distance", a=name, b=turned)
        worst = max(worst, got.get("distance_mm", 99.0))
    return worst


section("a built rotor: the drawn blades lie on the body")
for hand, at in (("right", "(0, 0, 0)"), ("left", "(20, -10, 30)")):
    build(f"blade('Rotor', {STATIONS}, count=3, hub_mm=8, bore_mm=5, hand='{hand}', at={at}, te_mm=0.4)")
    got = ask("propeller", body="Rotor", rpm=9000, speed_m_s=0)
    check(f"{hand}: measured", got.get("measured") is True, got.get("summary"))
    check(f"{hand}: the answer has nothing of the picture in it", "drawn" not in got and "stations" not in got)
    sim = written(hand)
    check(f"{hand}: the picture is written", bool(sim))
    check(f"{hand}: written once for one stamp", written(hand) is None)
    check(f"{hand}: it replaces the body", sim["hide"] == ["Rotor"] and sim["count"] == 3, sim["hide"])
    check(f"{hand}: a hub, turning its way", sim["hub"] is not None and sim["turn"] == (1 if hand == "right" else -1))
    for k in range(3):
        worst = on_body(sim, "Rotor", k)
        check(f"{hand}: blade {k + 1} lies on the body", worst < 0.3, worst)
    values = unpack(sim["blade"]["values"], "f")
    held = not got["not_held"]
    check(f"{hand}: coloured only where it holds",
          (max(values) > 0.99 and min(values) >= -1) if held else set(values) == {-1.0}, (held, min(values)))
    check(f"{hand}: the air goes down from a rotor that pushes up", not held or sim["flow"][2] < -0.99, sim["flow"])
    check(f"{hand}: a headline with the figure and what it means",
          "9000 rpm" in sim["words"] and "enough to lift" in sim["words"] and len(sim["words"]) < 90, sim["words"])
    check(f"{hand}: a key to the colours, and an angle to see it from",
          "hardest" in sim["keys"][0]["label"] and any("air pushed down" in k["label"] for k in sim["keys"])
          and set(sim["view"]) == {"az", "el"}, (sim["keys"], sim["view"]))

section("a solid with no record is sliced, and drawn where it is")
build(f"""blade('Made', {STATIONS}, count=2, hub_mm=8, te_mm=0.4, at=(5, 6, 7))
add_body('Plain', body('Made').copy())
ops.delete_bodies(body_names=['Made'])""")
got = ask("propeller", body="Plain", rpm=9000, speed_m_s=0, axis="+Z", centre=[5, 6, 7])
check("sliced and measured", got.get("measured") is True, got.get("summary"))
sim = written("sliced")
check("the picture is written", bool(sim))
if sim:
    for k in range(2):
        worst = on_body(sim, "Plain", k)
        check(f"sliced blade {k + 1} lies on the body", worst < 0.5, worst)

section("a changed design is not shown the old analysis")
build(f"blade('Rotor', {STATIONS}, count=2, hub_mm=8)")
ask("propeller", body="Rotor", rpm=9000, speed_m_s=0)
ok(pr.script("add_body('Other', Part.makeBox(5, 5, 5))"), timeout=300)
check("nothing written after the rebuild", written("changed") is None)

section("what does not hold, and a blade that is only described")
build(f"blade('Rotor', {STATIONS}, count=2, hub_mm=8)")
got = ask("propeller", blade={"stations": [{"r_mm": 15, "chord_mm": 18, "pitch_deg": 70},
                                            {"r_mm": 75, "chord_mm": 10, "pitch_deg": 60}],
                              "count": 2, "section": "naca4412", "hub_mm": 8}, rpm=3000, speed_m_s=0)
sim = written("stalled")
check("a stalled rotor is measured, said not to hold", got.get("measured") is True and got["not_held"], got.get("not_held"))
check("...and is drawn with no colour, no air and no thrust",
      bool(sim) and set(unpack(sim["blade"]["values"], "f")) == {-1.0} and sim["flow"] is None
      and "N at" not in sim["words"] and "not shown" in sim["words"], sim and sim["words"])
check("...at the origin, hiding nothing", bool(sim) and sim["hide"] == [] and sim["centre"] == [0, 0, 0])
for _ in range(4):                  # its polars are kept, so asking again goes on from them
    got = ask("propeller", design={"thrust_n": 2.0, "tip_mm": 75, "hub_mm": 8, "count": 2, "section": "naca4412"},
              rpm=8000, speed_m_s=0, time_limit_s=800)
    if got.get("measured"):
        break
sim = written("designed")
check("a designed blade is drawn too", got.get("measured") is True and bool(sim) and sim["tip_mm"] == 75
      and "drawn" not in got, got.get("summary"))

raise SystemExit(report(min_checks=34))
