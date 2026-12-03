"""The kind of a body on the real kernel (PART_KINDS.md, step 1: the stamp).

A body is `made` unless something says otherwise, and the state says so and
says whether it was stated. A library part takes its kind from its entry (a
screw is `hardware`, an SG90 is `bought`); a stand-in a program builds
itself says `kind="bought"` and `library="towerpro-sg90"`, is read against the
entry's own size (`shape_drift`, in millimetres, never a refusal), and keeps
the mass stated for it with its source. Nothing here changes a result: the
checks that READ the kind are `test_kernel_kinds_checks.py` (step 2).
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

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-kinds-"))
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log",
                              home=TMP / "home", store=TMP / "store")
kernel_client.shared = lambda: KERNEL


def build(code):
    return pr.run(code, llm.run_script_in_fusion)


def named(state, name):
    return next((b for b in (state or {}).get("bodies", []) if b["name"] == name), None)


section("a body nobody described is made, and the state says it was assumed")
r = build('add_body("Plate", Part.makeBox(40, 30, 4))\n')
st = r.get("state") or {}
check("the program builds", r["status"] == "success", (r.get("error") or "")[-300:])
plate = named(st, "Plate") or {}
check("kind is made", plate.get("kind") == "made", plate.get("kind"))
check("  ...and kind_stated is false, so a person can see it was assumed",
      plate.get("kind_stated") is False, plate)
check("  ...no kind_info is invented for it", "kind_info" not in plate)

section("a library part takes the kind of its entry")
r = build('add_body("Servo", library_part("towerpro-sg90").at((50, 30, 20)))\n'
          'add_body("Screw", library_part("iso-4762-m3", length_mm=10).at([10, 10, 4]))\n'
          'add_body("Bearing", library_part("bearing-608").at([80, 10, 4]))\n')
st = r.get("state") or {}
check("a program places an SG90, a screw and a bearing", r["status"] == "success",
      (r.get("error") or "")[-300:])
servo, screw, bearing = (named(st, n) or {} for n in ("Servo", "Screw", "Bearing"))
check("the SG90 is bought, and stated by its library entry",
      servo.get("kind") == "bought" and servo.get("kind_stated") is True, servo.get("kind"))
check("the screw is hardware", screw.get("kind") == "hardware", screw.get("kind"))
check("the bearing is bought", bearing.get("kind") == "bought", bearing.get("kind"))
check("the library stamp carries the kind too (every category, not only fasteners)",
      servo["library"].get("kind") == "bought" and screw["library"].get("kind") == "hardware"
      and bearing["library"] == {"id": "bearing-608", "category": "motion", "kind": "bought"},
      (servo["library"], bearing["library"]))
info = servo.get("kind_info") or {}
check("kind_info names the part it is", info.get("stands_for") == "towerpro-sg90", info)
check("  ...an unmodified library part has not drifted from itself",
      (info.get("shape_drift") or {}).get("drifted") is False
      and (info["shape_drift"]["delta_mm"] == [0.0, 0.0, 0.0]), info.get("shape_drift"))
check("  ...and states no mass: the library entry has none, nothing is looked up",
      "mass_g" not in info, info)

section("a stand-in a program builds says what it stands for")
standin = (
    'add_body("Servo3", Part.makeBox(23, 12.2, 29), kind="bought", library="towerpro-sg90",\n'
    '         mass_g=9, mass_source="datasheet: SG90 product page")\n'
    'add_body("Plain", Part.makeBox(10, 10, 10, V(60, 0, 0)))\n')
r = build(standin)
st = r.get("state") or {}
check("the stand-in builds", r["status"] == "success", (r.get("error") or "")[-300:])
s3 = named(st, "Servo3") or {}
info = s3.get("kind_info") or {}
check("it is bought and stated", s3.get("kind") == "bought" and s3.get("kind_stated") is True, s3)
check("  ...it has NO library stamp: it is not the library's solid", "library" not in s3, s3.get("library"))
check("  ...it names the part it stands for", info.get("stands_for") == "towerpro-sg90", info)
check("  ...the mass stated for it is kept, with its tag and its source",
      info.get("mass_g") == 9.0 and info.get("mass_tag") == "datasheet"
      and info.get("mass_source") == "datasheet: SG90 product page", info)
drift = info.get("shape_drift") or {}
check("  ...shape_drift says it differs from the entry, axis by axis, in mm",
      drift.get("drifted") is True and drift["size_mm"] == [12.2, 23.0, 29.0]
      and drift["reference_size_mm"] == [12.2, 30.3, 32.3]
      and drift["delta_mm"] == [0.0, -7.3, -3.3], drift)
check("  ...in words with the numbers", "Servo3 is 12.2 x 23 x 29" in drift.get("text", "")
      and "-7.3" in drift["text"], drift.get("text"))
check("the design went on: the made body beside it is made",
      (named(st, "Plain") or {}).get("kind") == "made")

section("a stand-in is told it differs and is never refused")
cut = ('add_body("Servo3", library_part("towerpro-sg90").at((0, 0, 0)).cut(\n'
       '    Part.makeBox(4, 4, 4, V(-5, -2, -5))), kind="bought", library="towerpro-sg90")\n')
r = build(cut)
st = r.get("state") or {}
check("a program that cuts into a bought part still builds", r["status"] == "success",
      (r.get("error") or "")[-300:])
info = (named(st, "Servo3") or {}).get("kind_info") or {}
check("  ...its kind stays bought (changing a servo does not make it a printed part)",
      (named(st, "Servo3") or {}).get("kind") == "bought")
check("  ...and its volume is told: the cut took material out",
      (info.get("shape_drift") or {}).get("volume_pct") is not None
      and info["shape_drift"]["volume_pct"] < 0, info.get("shape_drift"))

section("a part the library does not have, and a kind that is not one")
r = build('add_body("Ghost", Part.makeBox(5, 5, 5), kind="bought", library="no-such-part")\n')
st = r.get("state") or {}
check("a stand-in for an unknown library part is kept, bought",
      r["status"] == "success" and (named(st, "Ghost") or {}).get("kind") == "bought",
      (r.get("error") or "")[-300:])
info = (named(st, "Ghost") or {}).get("kind_info") or {}
check("  ...and says why it has nothing to compare against",
      "has no 'no-such-part'" in info.get("unresolved", "") and "shape_drift" not in info, info)
before = KERNEL.request("get_state").get("state") or {}
r = build('add_body("Oops", Part.makeBox(5, 5, 5), kind="buyed")\n')
check("a kind that is not one is a mistake, said with the kinds",
      r["status"] != "success" and "hardware" in (r.get("error") or "")
      and "reference" in (r.get("error") or ""), (r.get("error") or "")[-300:])
after = KERNEL.request("get_state").get("state") or {}
check("  ...and nothing changed", [b["name"] for b in after.get("bodies", [])]
      == [b["name"] for b in before.get("bodies", [])])

section("a library id the program computes is resolved the way a library_part is")
r = build('SG = "tower" + "pro-sg90"\n'
          'add_body("Servo", Part.makeBox(23, 12.2, 29), kind="bought", library=SG)\n')
st = r.get("state") or {}
info = (named(st, "Servo") or {}).get("kind_info") or {}
check("a computed id stands in for its part and is compared against it",
      r["status"] == "success" and info.get("stands_for") == "towerpro-sg90"
      and (info.get("shape_drift") or {}).get("drifted") is True,
      ((r.get("error") or "")[-300:], info))
said = ""
try:
    build('n = "no-such" + "-part"\nlibrary_part(n)\n')
except pr.ProgramError as exc:
    said = str(exc)
check("a computed library_part of a part that is not there is still refused, in the library's words",
      "has no 'no-such-part'" in said, said)
r = build('n = "no-such" + "-part"\nadd_body("Ghost", Part.makeBox(1, 1, 1), kind="bought", library=n)\n')
check("...but the same computed id as a STAND-IN is kept, with why, and the program goes on",
      r["status"] == "success" and "has no 'no-such-part'" in
      ((named(r.get("state"), "Ghost") or {}).get("kind_info") or {}).get("unresolved", ""),
      (r.get("error") or "")[-300:])

section("the kind travels when a design is placed in another")
build(standin)
reply = KERNEL.request("export_bodies", dir=str(TMP / "export"))
by = {b["name"]: b for b in reply.get("bodies", [])}
check("export_bodies carries a stated kind in the body's stamps",
      (by.get("Servo3", {}).get("stamps", {}).get("kind") or {}).get("kind") == "bought",
      by.get("Servo3", {}).get("stamps"))
check("  ...and carries none for a body nobody described",
      "kind" not in by.get("Plain", {}).get("stamps", {}), by.get("Plain", {}).get("stamps"))

section("a copy of a body is what the original is")
SERVO = ('add_body("Servo", Part.makeBox(10, 8, 6, V(30, 30, 0)), kind="bought",\n'
         '         library="towerpro-sg90", mass_g=9, mass_source="datasheet: p1")\n')


def facts(state, names):
    rows = [named(state, n) or {} for n in names]
    return [(b.get("name"), b.get("kind"), b.get("kind_stated"),
             (b.get("kind_info") or {}).get("stands_for"), b.get("mass_g")) for b in rows]


def bought(state, names, grams):
    return facts(state, names) == [(n, "bought", True, "towerpro-sg90", grams) for n in names]


for label, call, names in (
        ("a circular pattern", 'ops.pattern_circular("Servo", 4)', ["Servo_2", "Servo_3", "Servo_4"]),
        ("a rectangular pattern", 'ops.pattern_rectangular("Servo", 3, 20)', ["Servo_2", "Servo_3"]),
        ("a pattern along a path", 'ops.pattern_along("Servo", [(35, 34, 3), (95, 34, 3)], 3)',
         ["Servo_2", "Servo_3"]),
        ("a mirrored copy", 'ops.mirror("Servo", plane="yz", result_name="Other")', ["Other"]),
        ("a moved copy", 'ops.transform("Servo", dx_mm=40, copy_as="Other")', ["Other"])):
    r = build(SERVO + call + "\n")
    check(f"{label} of a bought body is bought, with the maker's mass",
          r["status"] == "success" and bought(r.get("state"), names, 9.0),
          (r.get("error") or "")[-300:] or facts(r.get("state"), names))
for label, call in (("a scaled copy", 'ops.scale_body("Servo", factor=2, about_x_mm=0, copy_as="Other")'),
                    ("the other piece of a split",
                     'ops.split("Servo", plane="xy", offset_mm=3, keep="both", other_name="Other")')):
    r = build(SERVO + call + "\n")
    check(f"{label} is bought too, but the whole one's mass is not claimed for it",
          r["status"] == "success" and bought(r.get("state"), ["Other"], None),
          (r.get("error") or "")[-300:] or facts(r.get("state"), ["Other"]))
r = build('add_body("Screw", library_part("iso-4762-m3", length_mm=10).at((0, 0, 10)))\n'
          'ops.transform("Screw", dx_mm=20, copy_as="Screw2")\n'
          'add_body("Plate", Part.makeBox(10, 10, 3, V(40, 0, 0)))\n'
          'ops.set_material("steel", ["Plate"])\n'
          'ops.transform("Plate", dx_mm=20, copy_as="Plate2")\n')
st = r.get("state") or {}
one, two = (named(st, n) or {} for n in ("Screw", "Screw2"))
check("a copy of a library screw is hardware and weighs what the screw does, by the entry's density",
      two.get("kind") == "hardware" and two.get("mass_g") == one.get("mass_g") is not None,
      (r.get("error") or "")[-300:] or (one.get("mass_g"), two.get("mass_g"), two.get("kind")))
check("  ...and a copy of a made body keeps its material, still assumed made",
      (named(st, "Plate2") or {}).get("material") == (named(st, "Plate") or {}).get("material")
      is not None and (named(st, "Plate2") or {}).get("kind_stated") is False,
      named(st, "Plate2"))

section("a material given to every body leaves a library part its cited density")
SCREWED = ('add_body("Plate", Part.makeBox(10, 10, 3, V(20, 0, 0)))\n'
           'add_body("Screw", library_part("iso-4762-m3", length_mm=10).at((0, 0, 10)))\n')
alone = named(build(SCREWED).get("state"), "Screw") or {}
for label, call in (("set_material over all bodies", 'ops.set_material("steel")'),
                    ("  ...or naming the screw", 'ops.set_material("stainless", ["Screw", "Plate"])')):
    r = build(SCREWED + call + "\n")
    st = r.get("state") or {}
    screw, plate = (named(st, n) or {} for n in ("Screw", "Plate"))
    check(f"{label}: the screw keeps the library's density and so its mass",
          screw.get("mass_g") == alone.get("mass_g") is not None
          and screw.get("material") == alone.get("material"),
          (r.get("error") or "")[-300:] or (screw.get("mass_g"), screw.get("material")))
    check("  ...the made plate takes the material, and the build says what the screw kept",
          plate.get("material") in ("steel", "stainless") and plate.get("mass_g")
          and "Screw: keeps the library's density" in (r.get("stdout") or ""),
          (plate.get("material"), (r.get("stdout") or "")[-300:]))

raise SystemExit(report(min_checks=45))
