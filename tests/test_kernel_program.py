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

    bad = run("x = 1\ny = 2\njoint('j', moving='A', fixed='B', kind='fixed')\n")
    err = bad.get("error") or ""
    check("a failing program's error names ITS line and shows it (it said line 1 until 2026-12-04)",
          'line 3' in err and "kind='fixed'" in err and "<design program>" in err, err[-300:])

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
    check("a part the harness did not resolve stops the run in the kernel, naming it for the harness",
          bad["status"] != "success" and pr.needed(bad) == ("towerpro-sg90", None),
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
            ("a radius over half the wall", 'add_body("A", round_edges(Part.makeBox(4, 4, 4), 3, "all"))', "1.8 mm DOES take all"),
            ("an unknown edge class", 'add_body("A", round_edges(Part.makeBox(4, 4, 4), 1, "inner"))', "which must be"),
            ("a hole that misses", 'add_body("A", hole(Part.makeBox(4, 4, 4), (50, 50, 4), 1))', "misses"),
            ("a counterbore narrower than its hole",
             'add_body("A", counterbore(Part.makeBox(9, 9, 9), (4, 4, 9), 3, 2, 1))', "cb_d")):
        bad = run(code)
        check(f"{label} is refused in words", bad["status"] != "success"
              and words in (bad.get("error") or ""), (bad.get("error") or "")[-200:])

    section("link: meshed gears turn together, and unlinked they cannot")
    # Involute spur gears, module 1.5: a 12-tooth pinion at the origin and a
    # 36-tooth gear at m(12 + 36)/2 = 36 mm, the gear turned half a pitch
    # (5 deg) so a gap faces the pinion's tooth. The profile is the one an
    # exp5 agent wrote, which jammed under the old 30-degree sweep.
    GEARS = '''
m = 1.5
al = math.radians(20)
def inv(a): return math.tan(a) - a
def gear(z, thick):
    r = m*z/2; rb = r*math.cos(al); ra = r+m; rf = r-1.25*m; r0 = max(rb, rf)
    def ht(rr):
        return math.pi/(2*z) + inv(al) - inv(math.acos(min(1, rb/rr)))
    pts = []
    for k in range(z):
        c = 2*math.pi*k/z
        rs = [r0 + (ra-r0)*i/8 for i in range(9)]
        pts.append((rf, c - ht(r0)))
        for rr in rs: pts.append((rr, c - ht(rr)))
        for rr in reversed(rs): pts.append((rr, c + ht(rr)))
        pts += [(rf, c + ht(r0)), (rf, c + math.pi/z)]
    vs = [V(p[0]*math.cos(p[1]), p[0]*math.sin(p[1]), 0) for p in pts]
    return Part.Face(Part.makePolygon(vs + [vs[0]])).extrude(V(0, 0, thick))
g = gear(36, 5); g.rotate(V(0, 0, 0), V(0, 0, 1), 5); g.translate(V(36, 0, 0))
add_body("Pinion", gear(12, 5)); add_body("Wheel", g)
add_body("Plate", Part.makeBox(90, 50, 3, V(-20, -25, -5)))
make_part("Frame", ["Plate"], grounded=True)
make_part("P1", ["Pinion"]); make_part("W1", ["Wheel"])
joint("jp", moving="P1", fixed="Frame", kind="revolute", origin=(0, 0, 0), axis="+Z", range=(-360, 360))
joint("jw", moving="W1", fixed="Frame", kind="revolute", origin=(36, 0, 0), axis="+Z", range=(-360, 360))
'''
    got = run(GEARS)
    check("the two gears build", got["status"] == "success", (got.get("error") or "")[-300:])
    alone = llm.measure("sweep", joints=["jp"])
    check("UNLINKED, the pinion turned alone hits the wheel within a few degrees",
          alone["ok"] is False and alone["sequences"][0]["collisions"]
          and abs(alone["sequences"][0]["collisions"][0]["onset"]["jp"]
                  - alone["sequences"][0]["range"]["jp"][0]) < 5, alone["summary"])
    check("and the answer says to link them, naming both joints",
          "link the joints" in alone["summary"] and "'jp'" in alone["summary"]
          and "'jw'" in alone["summary"], alone["summary"])
    got = run(GEARS + 'link("mesh", "jp", "jw", -12/36)\n')
    check("link(name, driver, driven, ratio) is recorded", got["status"] == "success"
          and "motion link mesh" in got.get("stdout", ""), (got.get("error") or got.get("stdout"))[-300:])
    state = llm.get_fusion_state()["state"]
    rec = [k for k in state.get("motion_links", []) if k.get("name") == "mesh"]
    check("the state lists the link", len(rec) == 1, state.get("motion_links"))
    pose = llm.measure("sweep", joints=[{"joint": "jp", "from": 0, "to": 30}], steps=1,
                       collisions=False, reach={"body": "Wheel"})
    check("a negative ratio turns the wheel the other way, by a third",
          pose["reach"]["pose"] and abs(pose["reach"]["pose"].get("jw", 0) * 3
                                       + pose["reach"]["pose"]["jp"]) < 1e-6, pose["reach"])
    both = llm.measure("sweep")
    check("LINKED, the default sweep turns them together and they mesh: no collision",
          both["ok"] is True, both["summary"])
    check("one sweep for the train, not one per gear", len(both["sequences"]) == 1
          and both["sequences"][0]["joints"] == ["jp"], [s["joints"] for s in both["sequences"]])
    check("a linked train is not cut to one turn (its period is longer)",
          both["one_turn"] == [] and both["sequences"][0]["range"]["jp"] == [-360.0, 360.0],
          both["sequences"][0]["range"])
    got = run(GEARS + 'link("mesh", "jp", "jw", 12/36)\n')
    wrong = llm.measure("sweep") if got["status"] == "success" else {"ok": None, "summary": got.get("error")}
    check("linked the WRONG way round (positive), the teeth collide", wrong["ok"] is False, wrong["summary"])
    # exp6 gearbox r1: the motion item named every joint of the train, and
    # the driven joint's limits were narrower than its ratio times the driver's.
    narrow = GEARS.replace('range=(-360, 360))\njoint("jw"', 'range=(-720, 720))\njoint("jw"')
    got = run(narrow + 'link("mesh", "jp", "jw", -12/36)\n')
    named = llm.measure("sweep", joints=["jp", "jw"])
    check("naming both joints of a linked pair sweeps the train ONCE, and says so",
          len(named["sequences"]) == 1 and named["same_train"] == [["jw", "jp"]]
          and "once per linked train" in named["summary"], named["summary"])
    check("  ...and the pinion's range (its limits -720..720) is cut to keep the wheel inside "
          "ITS limits (-360..360 at a third): -720..720 fits, so nothing is cut here",
          named["cut_to_train"] == [] and named["ok"] is True, (named["cut_to_train"], named["summary"]))
    wide = GEARS.replace('range=(-360, 360))\njoint("jw"', 'range=(-1440, 1440))\njoint("jw"')
    got = run(wide + 'link("mesh", "jp", "jw", -12/36)\n')
    cut = llm.measure("sweep", joints=["jp", "jw"])
    check("with the pinion's limits at -1440..1440 the wheel would need +-480: the sweep is cut "
          "to -1080..1080 and says why, instead of refusing the item",
          cut["ok"] is True and cut["cut_to_train"]
          and cut["cut_to_train"][0]["range"] == [-1080.0, 1080.0]
          and "leaves its own limits" in cut["summary"], (cut.get("cut_to_train"), cut["summary"][:300]))
    for bad, words in (("0", "nonzero"), ("'x'", "is a number")):
        got = run(GEARS + f'link("mesh", "jp", "jw", {bad})\n')
        check(f"a ratio of {bad} is refused in words", got["status"] != "success"
              and words in (got.get("error") or ""), (got.get("error") or "")[-200:])

    section("a library screw has a mass, from its source's density")
    code = ('add_body("Plate", Part.makeBox(20, 20, 4))\n'
            'add_body("Screw", library_part("iso-4762-m3", length_mm=10).at([10, 10, 4]))\n'
            'add_body("Nut", library_part("iso-4032-m3").at([10, 10, -6]))\n'
            'add_body("Washer", library_part("iso-7089-m3").at([10, 10, 12]))\n')
    got = llm.run_script_in_fusion(pr.script_for(code))
    check("a screw, a nut and a washer from the library build", got["status"] == "success",
          (got.get("error") or "")[-300:])
    mass = llm.measure("mass")
    rows = {b["name"]: b for b in mass.get("bodies", mass.get("items", []))} if isinstance(mass, dict) else {}
    vol = {b["name"]: b["volume_cm3"] for b in llm.get_fusion_state()["state"]["bodies"]}
    screw = rows.get("Screw", {})
    check("the screw's mass is its volume at 7.85 g/cm3",
          screw.get("mass_g") is not None and abs(screw["mass_g"] - vol["Screw"] * 7.85) < 0.01,
          (screw, vol.get("Screw")))
    check("and says where the density came from (fasten.it, the entry)",
          "fasten.it" in str(screw.get("source")) and "iso-4762-m3" in str(screw.get("source")), screw)
    check("the washer has one too", rows.get("Washer", {}).get("mass_g") is not None, rows.get("Washer"))
    check("the nut, whose source states no density, is still MISSING, never 0",
          rows.get("Nut", {}).get("mass_g") is None and "Nut" in str(mass.get("missing")), (rows.get("Nut"), mass.get("missing")))
    check("the plate, with no material, is missing too: nothing is defaulted",
          "Plate" in str(mass.get("missing")), mass.get("missing"))

    section("a joint about a negative axis turns right-handed about it")
    for ax, want in (("-Z", "-y"), ("+Z", "+y")):
        got = run('add_body("Post", Part.makeBox(4, 4, 4, V(-2, -2, -4)))\n'
                  'add_body("Bar", Part.makeBox(50, 4, 4, V(0, -2, 0)))\n'
                  'make_part("Base", ["Post"], grounded=True)\nmake_part("Arm", ["Bar"])\n'
                  f'joint("turn", moving="Arm", fixed="Base", kind="revolute", origin=(0, 0, 0), '
                  f'axis="{ax}", range=(0, 90))\n')
        check(f"a joint on {ax} builds", got["status"] == "success", (got.get("error") or "")[-300:])
        rec = llm.get_fusion_state()["state"]["joints"]
        sweep = llm.measure("sweep", joints=[{"joint": "turn", "from": 89.999, "to": 90}], steps=1,
                            collisions=False, reach={"body": "Bar", "from_point": [0, 0, 0]})
        box = sweep["reach"]["box_mm"]
        far_y = box["min"][1] if want == "-y" else box["max"][1]
        check(f"  ...at +90 deg about {ax} the bar points along {want} (its far end at y = {'-' if want == '-y' else '+'}50)",
              abs(abs(far_y) - 50) < 0.5 and (far_y < 0) == (want == "-y"), (box, rec))

    section("a library part whose length the program computes")
    code = ('P = {"plate": 4, "grip": 6}\n'
            'add_body("Plate", Part.makeBox(20, 20, P["plate"]))\n'
            'L = P["plate"] + P["grip"]\n'
            'for i, x in enumerate((5, 15)):\n'
            '    add_body(f"S{i}", library_part("iso-4762-m3", length_mm=L).at([x, 10, P["plate"]]))\n')
    got = program_recipe_run = pr.run(code, llm.run_script_in_fusion)
    st = llm.get_fusion_state()["state"]
    s0 = next((b for b in st["bodies"] if b["name"] == "S0"), {})
    check("it builds: the kernel named iso-4762-m3 at 10 mm and the harness resolved it",
          got["status"] == "success" and s0.get("library", {}).get("id") == "iso-4762-m3",
          (got.get("error") or "")[-300:])
    check("  ...a 10 mm screw: its shank reaches 10 mm below the head seat",
          s0 and abs(s0["bounding_box_mm"]["min"][2] - (4 - 10)) < 0.01, s0.get("bounding_box_mm"))

    section("a computed part is GUESSED before the run, and a guess never changes what is built")

    def counted(code):
        sent = []

        def runner(script):
            sent.append(script)
            return llm.run_script_in_fusion(script)
        pr._NEEDED_BEFORE.clear()
        return pr.run(code, runner), sent

    got, sent = counted(code)
    check("the program above runs ONCE: L = P['plate'] + P['grip'] was read off the text",
          got["status"] == "success" and len(sent) == 1 and "guessed=" in sent[0], len(sent))
    guessed_state = llm.get_fusion_state()["state"]
    check("  ...and builds what the two-run build built (every body, box and volume)",
          [(b["name"], b["bounding_box_mm"], b["volume_cm3"], b.get("library"))
           for b in guessed_state["bodies"]]
          == [(b["name"], b["bounding_box_mm"], b["volume_cm3"], b.get("library"))
              for b in st["bodies"]])
    WRONG = ('P = {"plate": 4, "grip": 6}\n'
             'add_body("Plate", Part.makeBox(20, 20, P["plate"]))\n'
             'P["grip"] = 8\n'
             'add_body("S", library_part("iso-4762-m3", length_mm=P["plate"] + P["grip"])'
             '.at([5, 10, P["plate"]]))\n')
    got, sent = counted(WRONG)
    s = body(llm.get_fusion_state()["state"], "S") or {}
    check("a wrong guess (10 mm; the program asks 12) is not used: the kernel asks, the "
          "harness resolves 12 mm and runs again", got["status"] == "success" and len(sent) == 2
          and abs(s.get("bounding_box_mm", {}).get("min", [0, 0, 0])[2] - (4 - 12)) < 0.01,
          (len(sent), s.get("bounding_box_mm")))
    NEAR = ('P = {"len": 12}\n'
            'add_body("Plate", Part.makeBox(20, 20, 4))\n'
            'P["len"] = 12.0000001\n'
            'add_body("S", library_part("iso-4762-m3", length_mm=P["len"]).at([5, 10, 4]))\n')
    got, sent = counted(NEAR)
    check("a guess whose key matches but whose length does not (12 for 12.0000001) is "
          "refused at the part's first use, so that use decides the part as before",
          got["status"] == "success" and len(sent) == 2, len(sent))
    CAUGHT = ('P = {"len": 10}\n'
              'add_body("Plate", Part.makeBox(20, 20, 4))\n'
              'try:\n'
              '    s = library_part("iso-4762-m3", length_mm=P["len"]).at([5, 10, 4])\n'
              'except Exception:\n'
              '    s = Part.makeCylinder(1.5, 10, V(5, 10, -6))\n'
              'add_body("S", s)\n')
    got, sent = counted(CAUGHT)
    s = body(got.get("state") or {}, "S") or {}
    check("a program with a `try` gets no guess: it catches the kernel's request and "
          "builds its fallback, exactly as before", got["status"] == "success"
          and len(sent) == 1 and "guessed=" not in sent[0] and not s.get("library"),
          (len(sent), s.get("library")))
    ROUNDED = ('add_body("Plate", Part.makeBox(20, 20, 4))\n'
               'add_body("S", library_part("iso-4762-m3", length_mm=round(9.6)).at([5, 10, 4]))\n')
    pr._NEEDED_BEFORE.clear()
    first = []
    pr.run(ROUNDED, lambda sc: (first.append(sc), llm.run_script_in_fusion(sc))[1])
    again = []
    got = pr.run(ROUNDED, lambda sc: (again.append(sc), llm.run_script_in_fusion(sc))[1])
    check("a length the text does not give (round(9.6)) costs a second run once, and the "
          "next build of it is remembered and runs once", len(first) == 2 and len(again) == 1
          and got["status"] == "success", (len(first), len(again)))

    section("A caught failure is reported, not refused (FULL_ANSWERS.md §3)")
    FALLBACK = ('P = {"r": 50}\n'
                'add_body("Box", Part.makeBox(20, 20, 10))\n'
                'try:\n'
                '    ops.fillet_edges(body_name="Box", radius_mm=P["r"], where="top")\n'
                'except Exception:\n'
                '    ops.fillet_edges(body_name="Box", radius_mm=1, where="top")\n'
                'try:\n'
                '    size = body("Nothing").Volume\n'
                'except Exception:\n'
                '    size = 0\n')
    problem = llm.check_script(FALLBACK)
    check("the preflight lets a fallback through (it refused any try round an operation)",
          problem is None, problem)
    got = run(FALLBACK)
    notes = got.get("notes") or []
    check("the program runs: the 1 mm fillet is made where the 50 mm one could not be",
          got["status"] == "success" and body(got["state"], "Box") is not None,
          (got.get("error") or "")[-300:])
    check("  ...and the kernel lists the operation that raised and was caught, with its "
          "line and error", len(notes) == 1 and notes[0].startswith(
              "Caught inside the program and not done: `ops.fillet_edges` at line 4 ("), notes)
    check("  ...and a READ that raised and fell back is not listed", not any(
          "body" in n.split("`")[1] for n in notes if "`" in n), notes)
    got = run('add_body("Box", Part.makeBox(20, 20, 10))\n'
              'ops.fillet_edges(body_name="Box", radius_mm=50, where="top")\n')
    check("an operation that raises and is NOT caught still fails the program, changing "
          "nothing", got["status"] == "failure" and not got.get("notes"), got.get("error", "")[-200:])
    got = run('add_body("A", Part.makeBox(5, 5, 5))\n'
              'try:\n    add_body("A", Part.makeBox(1, 1, 1))\nexcept Exception as e:\n    pass\n')
    check("a program name that changes the design is watched too (`add_body` of a name "
          "already there)", got["status"] == "success" and any(
              "`add_body` at line 3" in n for n in got.get("notes") or []), got.get("notes"))
finally:
    KERNEL.stop()

# 1 check of the removed rulebook (design_checks.check_geometry) was deleted
# with it (PIPELINE_REMOVAL.md).
raise SystemExit(report(min_checks=80))
