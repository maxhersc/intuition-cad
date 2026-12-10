"""`held` on the real kernel: whether a design holds together (`held.py`).

Every exp3 arm (17 runs, 2026-11-27) passed its checklist with servos that
lift out of open cradles and links that only touch the servo beside them: a
joint is a record and a part is a list of bodies, so nothing asked whether
anything held. These shapes have answers known by hand:

    a block in an open pocket         lifts out +Z; the plate drops away -Z
    ...screwed down by a library M3   held: the head bears on its tab and the
                                      shank is screwed into the plate
    ...by a screw drawn by hand       the screw backs out +Z and the plate
                                      drops away (no thread is modelled, so
                                      only a library one holds)
    ...stated as glued (`bonded`)     held, and said to be stated
    two links stacked, a joint        the top one slides off sideways and up
    ...with a headed pin through      held
    ...with a library bolt and nut    held, the bolt is in neither part's way
    a carriage round a rail (slider)  held: the slide direction is not asked
    a carriage sitting on the rail    lifts off +Z

and whether it can be TAKEN APART with the fasteners out (exp4, 2026-11-28:
nine of ten designs passed the slide test by sealing each servo in solid
plastic):

    a servo sealed in a housing       held, but SEALED IN: neither comes out
    ...stated as a flexing `snap`     comes apart, and said to be stated
    ...in a housing whose lid is      held, and comes apart: lid +Z, servo +Z
       screwed on with library M3s
    the headed pin above, moulded     a rivet: the joint holds, and it can
       onto one link                  never be put together

bodies filed in no part are objects of their own and are not tested, and it
READS AND NEVER WRITES: the design's fingerprint is unchanged.
SKIPS when no kernel is installed.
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

import llm  # noqa: E402
import program_recipe as pr  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-held-"))
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log",
                              home=TMP / "home", store=TMP / "store")
kernel_client.shared = lambda: KERNEL


def build(code):
    r = llm.run_script_in_fusion(pr.script_for(code))
    if r.get("status") != "success":
        print("BUILD FAILED:", (r.get("error") or "")[-600:])
    return r


def held(**args):
    try:
        return llm.measure("held", **args), ""
    except llm.PipelineError as exc:
        return None, str(exc)


def loose_ids(got):
    return sorted(x["id"] for x in (got or {}).get("loose", []))


def piece(got, ident):
    return next((p for p in got["pieces"] if p["id"] == ident), None) if got else None


def joint(got, name):
    return next((j for j in got["joints"] if j["joint"] == name), None) if got else None


CRADLE = '''
plate = Part.makeBox(60, 40, 10).cut(Part.makeBox(20, 12, 6, V(20, 14, 4)))
add_body("Plate", plate)
add_body("Block", Part.makeBox(20, 12, 6, V(20, 14, 4)))
make_part("Base", ["Plate", "Block"], grounded=True)
'''

TABBED = '''
plate = Part.makeBox(60, 40, 10).cut(Part.makeBox(20, 12, 6, V(20, 14, 4)))
add_body("Plate", plate)
block = Part.makeBox(20, 12, 6, V(20, 14, 4)).fuse(Part.makeBox(30, 12, 2, V(15, 14, 10)))
block = block.cut(Part.makeCylinder(1.7, 4, V(17.5, 20, 9)))
add_body("Block", block)
'''

SCREWED = TABBED + '''
sc = library_part("iso-4762-m3", length_mm=10)
add_body("Screw", sc.at((17.5, 20, 12)))
make_part("Base", ["Plate", "Block", "Screw"], grounded=True)
'''

HAND_SCREW = TABBED + '''
s = Part.makeCylinder(1.5, 10, V(17.5, 20, 2)).fuse(Part.makeCylinder(2.75, 3, V(17.5, 20, 12)))
add_body("Screw", s)
make_part("Base", ["Plate", "Block", "Screw"], grounded=True)
'''

STACKED = '''
add_body("A", Part.makeBox(50, 10, 4))
add_body("B", Part.makeBox(50, 10, 4, V(0, 0, 4)))
make_part("PA", ["A"], grounded=True)
make_part("PB", ["B"])
joint("pivot", moving="PB", fixed="PA", kind="revolute", origin=(5, 5, 0), axis="+Z", range=(-90, 90))
'''

PINNED = '''
add_body("A", Part.makeBox(50, 10, 4).cut(Part.makeCylinder(2.0, 4, V(5, 5, 0))))
b = Part.makeBox(50, 10, 4, V(0, 0, 4)).fuse(Part.makeCylinder(1.9, 6, V(5, 5, -2)))
b = b.fuse(Part.makeCylinder(4, 2, V(5, 5, -2)))
add_body("B", b)
make_part("PA", ["A"], grounded=True)
make_part("PB", ["B"])
joint("pivot", moving="PB", fixed="PA", kind="revolute", origin=(5, 5, 0), axis="+Z", range=(-90, 90))
'''

BOLTED = '''
add_body("A", Part.makeBox(50, 10, 4).cut(Part.makeCylinder(1.7, 4, V(5, 5, 0))))
add_body("B", Part.makeBox(50, 10, 4, V(0, 0, 4)).cut(Part.makeCylinder(1.7, 4, V(5, 5, 4))))
bolt = library_part("iso-4762-m3", length_mm=10)
add_body("Bolt", bolt.at((5, 5, 8)))
nut = library_part("iso-4032-m3")
add_body("Nut", nut.at((5, 5, -2.4)))
make_part("PA", ["A"], grounded=True)
make_part("PB", ["B", "Bolt", "Nut"])
joint("pivot", moving="PB", fixed="PA", kind="revolute", origin=(5, 5, 0), axis="+Z", range=(-90, 90))
'''

RAIL = '''
add_body("Rail", Part.makeBox(100, 10, 10))
c = Part.makeBox(20, 20, 20, V(40, -5, -5)).cut(Part.makeBox(20, 10.4, 10.4, V(40, -0.2, -0.2)))
add_body("Carriage", c)
make_part("Bed", ["Rail"], grounded=True)
make_part("Sled", ["Carriage"])
joint("slide", moving="Sled", fixed="Bed", kind="slider", origin=(0, 5, 5), axis="+X", range=(-30, 30))
'''

SEALED = '''
add_body("Housing", Part.makeBox(40, 30, 24).cut(Part.makeBox(23, 12.5, 22.5, V(8, 8, 0.75))))
add_body("Servo", Part.makeBox(23, 12.5, 22.5, V(8, 8, 0.75)))
make_part("Base", ["Housing", "Servo"], grounded=True)
'''

LIDDED = '''
add_body("Housing", Part.makeBox(40, 30, 24).cut(Part.makeBox(23, 12.5, 24, V(8, 8, 1.5))))
add_body("Servo", Part.makeBox(23, 12.5, 22.5, V(8, 8, 1.5)))
lid = Part.makeBox(40, 30, 3, V(0, 0, 24))
for x in (4, 36):
    lid = lid.cut(Part.makeCylinder(1.7, 3, V(x, 15, 24)))
add_body("Lid", lid)
for i, x in enumerate((4, 36)):
    add_body(f"Screw{i}", library_part("iso-4762-m3", length_mm=10).at((x, 15, 27)))
make_part("Base", ["Housing", "Servo", "Lid", "Screw0", "Screw1"], grounded=True)
'''

PERCHED = '''
add_body("Rail", Part.makeBox(100, 10, 10))
add_body("Carriage", Part.makeBox(20, 10, 5, V(40, 0, 10)))
make_part("Bed", ["Rail"], grounded=True)
make_part("Sled", ["Carriage"])
joint("slide", moving="Sled", fixed="Bed", kind="slider", origin=(0, 5, 5), axis="+X", range=(-30, 30))
'''

# ═════════════════════════════════════════════════════════════════════════════
section("a block in an open pocket")
build(CRADLE)
got, err = held()
check("is not held", got and got["ok"] is False, got or err)
check("  ...the block lifts out +Z and only +Z (the walls and floor stop the rest)",
      piece(got, "Block") and piece(got, "Block")["free"] == ["+z"], got and got["pieces"])
check("  ...and the plate, resting on the table (z = 0), cannot drop away from it",
      got and piece(got, "Plate")["free"] == [] and got["on_table"] == ["Plate"],
      got and (got["pieces"], got["on_table"]))
check("  ...the summary names it and says what counts as holding, without saying how to",
      got and "Block in part Base can slide out +z" in got["summary"]
      and "library fastener" in got["summary"] and "`bonded`" in got["summary"]
      and "To fix" not in got["summary"] and "pocket" not in got["summary"],
      got and got["summary"])
check("  ...and says what it cannot test",
      got and any("twist" in a for a in got["assumptions"]))

got, err = held(bonded=[["Block", "Plate", "glued in with epoxy"]])
check("stated as glued it is held, and the answer says it was stated, not measured",
      got and got["ok"] and "STATED, not measured" in got["summary"]
      and got["bonded"][0]["why"] == "glued in with epoxy", got or err)
got, err = held(bonded=[["Block", "Plate", ""]])
check("  ...a bond with an empty reason says what to add", got is None and "needs a reason" in err, err)
got, err = held(bonded=[["Block", "Plate", "x"]])
check("  ...and so does a one-character one", got is None and "needs a reason" in err, err)
got, err = held(bonded=[["Block", "Plate", "foam tape"]])
check("  ...any short reason counts ('foam tape'), echoed as stated",
      got and got["ok"] and got["bonded"][0]["why"] == "foam tape", got or err)
got, err = held(bonded=[["Block", "Nope", "glued in with epoxy"]])
check("  ...and names real bodies", got is None and "not a body" in err, err)

section("screwed down by a library screw")
r = build(SCREWED)
st = r.get("state") or {}
scr = next((b for b in st.get("bodies", []) if b["name"] == "Screw"), {})
check("the program's screw is stamped as a library fastener in the state",
      scr.get("library") == {"id": "iso-4762-m3", "category": "fastener", "kind": "hardware"}, scr)
got, err = held()
check("the block and the plate are held", got and got["ok"], got or err)
check("  ...the screw is a fastener, not a piece that could back out",
      got and got["fasteners"] == ["Screw"] and piece(got, "Screw") is None, got)

section("the same screw drawn by hand")
build(HAND_SCREW)
got, err = held()
check("backs out +Z: no thread is modelled, so only a library screw is held by one",
      got and piece(got, "Screw")["free"] == ["+z"], got and got["loose"])
check("  ...so it holds nothing: only the screw is loose (the plate rests on the table)",
      got and loose_ids(got) == ["Screw"] and piece(got, "Plate")["free"] == [],
      got and got["loose"])
check("  ...and the block, which the screw's head still bears on, is held",
      piece(got, "Block")["free"] == [] if got else False)

section("a joint whose parts only touch")
build(STACKED)
got, err = held()
check("comes apart: the moving link slides off every way but into the other",
      joint(got, "pivot") and sorted(joint(got, "pivot")["free"])
      == sorted(["+x", "-x", "+y", "-y", "+z"]), got or err)
check("  ...it is named as a joint in the summary",
      got and "joint pivot can come apart" in got["summary"])

section("a headed pin through both")
before = llm.run_script_in_fusion(
    "import json\nprint(json.dumps({k: str(v) for k, v in model.fingerprint().items()}, "
    "sort_keys=True))") if build(PINNED).get("status") == "success" else {}
got, err = held()
check("holds the joint", got and joint(got, "pivot")["free"] == [], got or err)
check("  ...but the pin is moulded onto B, so it is a rivet: it can never be put together",
      got and got["ok"] is False and got["apart"]["sealed"] == ["A", "B"]
      and [x["id"] for x in got["loose"]] == ["apart"], got and got.get("apart"))
after = llm.run_script_in_fusion(
    "import json\nprint(json.dumps({k: str(v) for k, v in model.fingerprint().items()}, "
    "sort_keys=True))")
check("held reads and never writes: the fingerprint is unchanged",
      before.get("stdout") and before.get("stdout") == after.get("stdout"),
      (before.get("stdout"), after.get("stdout")))

section("a library bolt and nut through both")
build(BOLTED)
got, err = held()
check("holds the joint: the bolt passes both and stays, its head and nut bear on each side",
      got and got["ok"] and joint(got, "pivot")["free"] == [], got or err)
check("  ...the bolt and nut are fasteners, not pieces of PB",
      got and got["fasteners"] == ["Bolt", "Nut"] and got["pieces"] == [], got)

section("a servo sealed in its housing")
build(SEALED)
got, err = held()
check("the slide test calls it held: nothing can move 1.5 mm",
      got and got["pieces"] and all(not p["free"] for p in got["pieces"]), got or err)
check("  ...but it is SEALED IN: neither comes out, so it cannot be put together",
      got and got["ok"] is False and got["apart"]["ok"] is False
      and got["apart"]["sealed"] == ["Housing", "Servo"]
      and [(x["id"], x["what"]) for x in got["loose"]] == [("apart", "apart")], got or err)
check("  ...the summary says so, and how a clip that flexes is stated, without designing a way in",
      got and "SEALED IN" in got["summary"] and "cannot be taken apart" in got["summary"]
      and "`snap`" in got["summary"] and "a lid" not in got["summary"]
      and "split housing" not in got["summary"],
      got and got["summary"])
got, err = held(snap=[["Servo", "Housing", "the side wall flexes open to let the servo in"]])
check("stated as a snap it comes apart, and the answer says it was stated",
      got and got["ok"] and got["apart"]["ok"] and "STATED snap" in got["summary"],
      got or err)
got, err = held(snap=[["Servo", "Housing", ""]])
check("  ...a snap with an empty reason says what to add", got is None and "needs a reason" in err, err)
got, err = held(snap=[["Servo", "Housing", "snaps"]])
check("  ...a short reason counts, echoed as stated", got and got["snap"][0]["why"] == "snaps", got or err)

section("a servo under a lid screwed on with library M3s")
build(LIDDED)
got, err = held()
check("held: the lid is screwed down and closes the servo in",
      got and not [x for x in got["loose"] if x["what"] != "apart"], got and got["loose"])
check("  ...and it comes apart with the screws out: the lid lifts off, then the servo",
      got and got["ok"] and [(o["bodies"], o["out"]) for o in got["apart"]["order"]]
      == [(["Lid"], "+z"), (["Servo"], "+z"), (["Housing"], "last")],
      got and got.get("apart"))

section("a slider")
build(RAIL)
got, err = held()
check("a carriage round its rail is held: the slide direction is not asked",
      got and got["ok"] and joint(got, "slide")["slides_along_axis"], got or err)
build(PERCHED)
got, err = held()
check("a carriage sitting on the rail lifts off +Z and slides off sideways",
      got and sorted(joint(got, "slide")["free"]) == ["+y", "+z", "-y"], got or err)

section("one body")
build('add_body("Only", Part.makeBox(10, 10, 10))\n')
got, err = held()
check("has nothing to hold together", got and got["ok"] and "nothing claims" in got["summary"],
      got or err)
check("  ...and nothing left untested (one body cannot come loose)",
      got and got.get("untested") == [], got or err)
build('add_body("Box", Part.makeBox(40, 40, 20))\n'
      'add_body("Lid", Part.makeBox(40, 40, 4, V(0, 0, 21)))\n')
got, err = held()
check("two bodies in no part are objects of their own (a box and its lid), not tested",
      got and got["ok"] and got["not_in_a_part"] == ["Box", "Lid"] and got["pieces"] == [],
      got or err)
check("  ...and named as untested, so acceptance reads NOT MEASURED, not PASS",
      got and got.get("untested") == ["Box", "Lid"], got or err)
r = build('add_body("Good", Part.makeBox(10, 10, 10))\n'
          'add_body("Inside_out", Part.makeBox(10, 10, 10, V(20, 0, 0)).reversed())\n'
          'make_part("P", ["Good", "Inside_out"], grounded=True)\n')
got, err = held()
check("a solid turned inside out fails as itself, never measured (exp4 gearbox r4)",
      r.get("status") == "success" and got and not got["ok"]
      and [(x["id"], x["what"]) for x in got["loose"]] == [("Inside_out", "invalid")]
      and "not a valid solid" in got["summary"], got or err or r.get("error"))
got, err = held(move_mm=50)
check("a slide of 50 mm is refused in words", got is None and "move_mm" in err, err)

section("kept answers: reused for the same design, never for a changed one")
build(LIDDED)
first, err = held()
build(LIDDED)
again, err2 = held()
check("rebuilding the same program answers the same", first and again
      and {k: first[k] for k in ("ok", "loose")} == {k: again[k] for k in ("ok", "loose")}
      and first["apart"]["ok"] == again["apart"]["ok"], (first, again))
check("  ...and measures nothing anew: every exact answer is reused",
      again and again["kept"]["measured"] == 0 and again["kept"]["reused"] > 0,
      again and again["kept"])
build(SEALED.replace("Part.makeBox(40, 30, 24)", "Part.makeBox(42, 30, 24)"))
sealed, err = held()
check("a servo sealed in a housing never built before is measured afresh, and fails apart",
      sealed and sealed["kept"]["measured"] > 0 and sealed["apart"]["ok"] is False, sealed and sealed["kept"])
build(LIDDED)
back, err = held()
check("  ...and back to the lid it passes again, from the kept answers",
      back and back["apart"]["ok"] is True and back["kept"]["measured"] == 0, back and back["kept"])
build(CRADLE)
a, _ = held()
build(CRADLE.replace("V(20, 14, 4)))\nmake", "V(20, 14, 5)))\nmake"))
b, _ = held()
check("a body moved 1 mm (out of its pocket's floor) is a different answer, not a reused one",
      a and b and piece(a, "Block")["free"] == ["+z"] and b["kept"]["measured"] > 0, (a, b))

section("the table holds up what rests on it, and nothing else")
# The same cradle lifted 20 mm off the table: the plate has nothing under it,
# so it drops away from the block as it did before the table was taken in.
build(CRADLE.replace("Part.makeBox(60, 40, 10)", "Part.makeBox(60, 40, 10, V(0, 0, 20))")
      .replace("V(20, 14, 4)", "V(20, 14, 24)"))
up, err = held()
check("lifted off the table, the plate drops away from the block again",
      up and piece(up, "Plate") and piece(up, "Plate")["free"] == ["-z"]
      and up["on_table"] == [], up or err)
# Sunk through the table (z from -5): not resting on it either, nothing holds it up.
build(CRADLE.replace("Part.makeBox(60, 40, 10)", "Part.makeBox(60, 40, 10, V(0, 0, -5))")
      .replace("V(20, 14, 4)", "V(20, 14, -1)"))
sunk, err = held()
check("a body below the table is not held up by it",
      sunk and sunk["on_table"] == [], sunk or err)
# A base on the table holding a servo in a pocket under a lid: held, and the
# table is named, so the answer says why the base cannot drop.
build(LIDDED)
lid, err = held()
check("a housing on the table with its servo under a screwed lid is held, and says the table holds it",
      lid and lid["ok"] and "Housing" in lid["on_table"], lid and (lid["loose"], lid["on_table"]))

KERNEL.stop()
raise SystemExit(report(min_checks=42))
