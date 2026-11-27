"""The whole design as one program, on the real kernel (`program.py`).

`program_run(code)` replaces the design with what one FreeCAD `Part` program
builds, inside the script's transaction and behind the fence; the numbers in
its `P` become the design's parameters, and the recipe replays it with any of
them changed (`program_recipe.py`, `pipeline._replay_entries`). The finishing
helpers (`finish.py`) are measured against shapes with known answers.
"""
import math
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

import design_checks  # noqa: E402
import llm  # noqa: E402
import pipeline  # noqa: E402
import program_recipe as pr  # noqa: E402
import rewind_edit  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-program-"))
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log",
                              home=TMP / "home", store=TMP / "store")
kernel_client.shared = lambda: KERNEL
llm.RENDER_PATH = TMP / "latest_render.png"
llm.RENDER_VIEW_PATHS = {"FRONT": TMP / "f.png", "RIGHT": TMP / "r.png", "TOP": TMP / "t.png"}

BOX = '''
P = {"length": 80, "width": 60, "base_h": 30, "wall": 2.0, "r": 3, "gap": 0.5}
base = Part.makeBox(P["length"], P["width"], P["base_h"])
base = round_edges(base, P["r"], "vertical")
inner = Part.makeBox(P["length"] - 2 * P["wall"], P["width"] - 2 * P["wall"], P["base_h"],
                     V(P["wall"], P["wall"], P["wall"]))
base = base.cut(inner)
add_body("Base", base)
lid = Part.makeBox(P["length"], P["width"], 6, V(0, 0, P["base_h"] + P["gap"]))
lid = chamfer_edges(lid, 1, "top")
add_body("Lid", lid)
make_part("BasePart", ["Base"], grounded=True)
make_part("LidPart", ["Lid"])
joint("hinge", moving="LidPart", fixed="BasePart", kind="revolute",
      origin=(0, P["width"], P["base_h"]), axis="+X", range=(0, 100))
assert abs(body("Base").BoundBox.XLength - P["length"]) < 0.01
'''


def run(code):
    return llm.run_script_in_fusion(pr.script(code))


def body(state, name):
    return next((b for b in state["bodies"] if b["name"] == name), None)


def _overlap_mm3(state):
    """The servo's volume between z 16 and 20 (the plate's thickness), from
    the kernel itself: its section is not a box, so it is measured, not typed."""
    script = ("import Part\n"
              "s = body('Servo')\n"
              "slab = Part.makeBox(1000, 1000, 4, App.Vector(-500, -500, 16))\n"
              "print('OV=%r' % s.common(slab).Volume)\n")
    out = KERNEL.request("execute_script", script=script, timeout=60)
    return float(out["stdout"].split("OV=")[1].split()[0])


def size(state, name):
    bb = body(state, name)["bounding_box_mm"]
    return [round(hi - lo, 3) for lo, hi in zip(bb["min"], bb["max"])]


try:
    llm.ensure_fusion_ready()
    KERNEL.request("new_document")

    section("a program builds the whole design")
    r = run(BOX)
    st = r.get("state") or {}
    check("it builds", r["status"] == "success", (r.get("error") or "")[-300:])
    check("two bodies, two parts, one joint",
          [b["name"] for b in st["bodies"]] == ["Base", "Lid"]
          and [c["name"] for c in st["components"]] == ["BasePart", "LidPart"]
          and [j["name"] for j in st["joints"]] == ["hinge"], st.get("joints"))
    check("P's numbers are the design's parameters",
          {p["name"]: p["value_mm"] for p in st["parameters"]}
          == {"length": 80.0, "width": 60.0, "base_h": 30.0, "wall": 2.0, "r": 3.0, "gap": 0.5},
          st["parameters"])
    check("the base is 80 x 60 x 30", size(st, "Base") == [80.0, 60.0, 30.0], size(st, "Base"))
    check("the rounded corners read as tangent edges, the fillet in the timeline",
          body(st, "Base")["tangent_edges"] > 0
          and any("Fillet" in e["entity_type"] for e in st["timeline"]))
    check("the design checks raise no D1 (finish) and no D5 (separate bodies) on it",
          not [f for f in design_checks.check_geometry({"steps": ["[program] the box"]}, st)
               if f.code in ("D1", "D5") and f.blocking],
          [f.text[:80] for f in design_checks.check_geometry({"steps": []}, st)])

    section("a second program replaces the first")
    r = run('P = {"d": 10}\nadd_body("Rod", Part.makeCylinder(P["d"] / 2, 40))\n')
    st = r["state"]
    check("only the new body, no parts, no joints, only its own P",
          [b["name"] for b in st["bodies"]] == ["Rod"] and not st["components"]
          and not st["joints"] and [p["name"] for p in st["parameters"]] == ["d"],
          (st["bodies"], st["parameters"]))

    section("a program that fails changes nothing")
    run(BOX)
    for label, code, words in (
            ("a failed assert", BOX + "\nassert False, 'too short'", "too short"),
            ("a fillet that does not fit", BOX.replace('round_edges(base, P["r"], "vertical")',
                                                      'round_edges(base, 40, "vertical")'),
             "round_edges r=40"),
            ("a file read (the fence)", BOX + "\nopen('/etc/hosts')", "open"),
            ("an import", "import os\n" + BOX, "os"),
            ("FreeCAD's own file reading (only the fence stops it)",
             BOX + "\nPart.read('/etc/hosts')", "read"),
            ("no body at all", 'P = {"a": 1}\nx = 1\n', "no body")):
        bad = run(code)
        after = KERNEL.request("get_state")["state"]
        check(f"{label}: refused, saying why",
              bad["status"] != "success" and words in (bad.get("error") or ""),
              (bad.get("error") or "")[-200:])
        check(f"  ...{label}: the box is still there, unchanged",
              [b["name"] for b in after["bodies"]] == ["Base", "Lid"]
              and size(after, "Base") == [80.0, 60.0, 30.0])

    section("the recipe replays it, with a number changed")
    entry = {"seq": 0, "action": pr.ACTION, "args": {"code": BOX}, "plan_step": 1}
    plan = {"steps": ["[program] the box"], "parameters": []}
    state = KERNEL.request("get_state")["state"]
    err, replayed, state = pipeline._replay_entries([entry], plan, state, values={"length": 100})
    check("the replay runs", err == "", err)
    check("  ...and builds the new length", size(state, "Base") == [100.0, 60.0, 30.0],
          size(state, "Base"))
    check("  ...and the replayed entry carries the code it ran",
          pr.params(replayed[0]["args"]["code"])["length"] == 100.0)
    done = rewind_edit.apply([entry], plan, [{"change": "number", "parameter": "base_h", "to": 40}])
    err, _, state = pipeline._replay_entries(done.recipe, done.plan, state)
    check("a rewind of base_h replays to a 40 mm base", err == ""
          and size(state, "Base") == [80.0, 60.0, 40.0], (err, size(state, "Base")))
    check("  ...with the lid and the hinge moved with it (they read P)",
          body(state, "Lid")["bounding_box_mm"]["min"][2] == 40.5
          and next(j for j in state["joints"] if j["name"] == "hinge") is not None)

    section("a real part from the library, designed around")
    servo = (
        'P = {"plate_t": 4}\n'
        'sg = library_part("towerpro-sg90")\n'
        'placed = sg.at((50, 30, 20), x="+X", z="+Z")\n'
        'add_body("Servo", placed)\n'
        'plate = Part.makeBox(100, 60, P["plate_t"], V(0, 0, 20 - P["plate_t"]))\n'
        'plate = plate.cut(placed)\n'
        'add_body("Plate", plate)\n'
        'shaft = sg.point("shaft", (50, 30, 20))\n'
        'assert abs(shaft.x - 50) < 1e-6 and abs(shaft.y - 30) < 1e-6, shaft\n'
        'assert sg.axis("shaft", (50, 30, 20), z="+Y").y > 0.999\n')
    r = llm.run_script_in_fusion(pr.script_for(servo))
    st = r.get("state") or {}
    check("a program places an SG90 from the library and pockets a plate around it",
          r["status"] == "success" and [b["name"] for b in st["bodies"]] == ["Servo", "Plate"],
          (r.get("error") or "")[-300:])
    check("  ...the servo is the library's solid (32.3 x 12.2 x 30.3, its own drawing)",
          size(st, "Servo") == [32.3, 12.2, 30.3], size(st, "Servo") if st.get("bodies") else None)
    sb = body(st, "Servo")["bounding_box_mm"] if st.get("bodies") else {"min": [0] * 3, "max": [0] * 3}
    check("  ...where it was put: its frame (tab underside, shaft axis) at (50, 30, 20), "
          "so the case hangs to z 3 and the shaft tops out at 33.3",
          abs(sb["min"][2] - 3.0) < 1e-3 and abs(sb["max"][2] - 33.3) < 1e-3
          and sb["min"][0] < 50 < sb["max"][0] and sb["min"][1] < 30 < sb["max"][1], sb)
    check("  ...and the plate lost exactly the servo's volume inside it",
          abs(body(st, "Plate")["volume_cm3"] * 1000
              - (100 * 60 * 4 - _overlap_mm3(st))) < 1.0 if st.get("bodies") else False)
    bad = llm.run_script_in_fusion(pr.script('library_part("towerpro-sg90")\n'))
    check("a part the harness did not resolve is refused in the kernel, in words",
          bad["status"] != "success" and "not resolved" in (bad.get("error") or ""),
          (bad.get("error") or "")[-200:])

    section("the finishing helpers, against known answers")
    probe = ('P = {"t": 1}\n'
             'b = Part.makeBox(40, 40, 10)\n'
             'add_body("Round", round_edges(b, 2, "vertical"))\n'
             'add_body("Cham", chamfer_edges(Part.makeBox(40, 40, 10, V(100, 0, 0)), 1, "top"))\n'
             'add_body("Boss", boss((200, 0, 0), 10, 8, hole_d=4))\n'
             'add_body("Rib", rib((300, 0), (330, 0), 12, 2, 5))\n'
             'add_body("Thru", hole(Part.makeBox(20, 20, 10, V(400, 0, 0)), (410, 10, 10), 4))\n'
             'add_body("Blind", hole(Part.makeBox(20, 20, 10, V(500, 0, 0)), (510, 10, 10), 4, depth=6))\n'
             'add_body("CB", counterbore(Part.makeBox(20, 20, 10, V(600, 0, 0)), (610, 10, 10), 3.4, 6.5, 3.5))\n')
    r = run(probe)
    st = r.get("state") or {}
    check("they all build", r["status"] == "success", (r.get("error") or "")[-300:])
    vol = {b["name"]: b["volume_cm3"] * 1000 for b in st.get("bodies", [])}
    corner = 4 * (2 * 2 - math.pi * 2 * 2 / 4) * 10           # four r=2 corners, 10 tall
    check("round_edges takes the four corners off: 16000 - 4(r^2 - pi r^2/4)h",
          abs(vol["Round"] - (16000 - corner)) < 1, (vol["Round"], 16000 - corner))
    check("chamfer_edges takes 1 x 1 / 2 off each top edge (4 x 40, less the corner overlap)",
          abs(vol["Cham"] - (16000 - 4 * 40 * 0.5 + 4 * (1 / 3))) < 1, vol["Cham"])
    check("boss: a 10 x 8 cylinder with a 4 mm hole",
          abs(vol["Boss"] - math.pi * (25 - 4) * 8) < 0.5, vol["Boss"])
    check("rib: 30 long, 2 thick, 12 tall", abs(vol["Rib"] - 30 * 2 * 12) < 0.01, vol["Rib"])
    check("hole through: 4000 - pi 2^2 10", abs(vol["Thru"] - (4000 - math.pi * 4 * 10)) < 0.5, vol["Thru"])
    check("hole 6 deep: 4000 - pi 2^2 6", abs(vol["Blind"] - (4000 - math.pi * 4 * 6)) < 0.5, vol["Blind"])
    cb = 4000 - math.pi * 1.7 ** 2 * (10 - 3.5) - math.pi * 3.25 ** 2 * 3.5
    check("counterbore: 3.4 through, 6.5 x 3.5 at the mouth", abs(vol["CB"] - cb) < 0.5,
          (vol["CB"], cb))
    for label, code, words in (
            ("a radius over half the wall", 'add_body("A", round_edges(Part.makeBox(4, 4, 4), 3, "all"))', "half"),
            ("an unknown edge class", 'add_body("A", round_edges(Part.makeBox(4, 4, 4), 1, "inner"))', "which must be"),
            ("a hole that misses", 'add_body("A", hole(Part.makeBox(4, 4, 4), (50, 50, 4), 1))', "misses"),
            ("a counterbore narrower than its hole",
             'add_body("A", counterbore(Part.makeBox(9, 9, 9), (4, 4, 9), 3, 2, 1))', "cb_d")):
        bad = run(code)
        check(f"{label} is refused in words", bad["status"] != "success"
              and words in (bad.get("error") or ""), (bad.get("error") or "")[-200:])
finally:
    KERNEL.stop()

raise SystemExit(report(min_checks=41))
