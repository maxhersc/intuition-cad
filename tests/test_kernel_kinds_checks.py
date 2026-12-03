"""The checks READ the kind (PART_KINDS.md, step 2), on the real kernel.

The step 9 arm modelled each SG90 as a block with a 2 mm hole in its 5 mm
output shaft, and the harness measured it as a printed part: a 1.5 mm wall under
the 2 mm minimum, the one failed item of eleven, and a servo whose only
mass was 8.5 g of ABS from a density table while its label says 9 g. The same
design built twice, once as it was and once saying what the servo is:

    wall_thickness   a bought body is passed over and NAMED with its kind;
                     named on purpose, it is measured and the answer says its
                     walls are the maker's; a made one is measured as ever
    mass             a bought body's mass is the one stated for it with its
                     source, or the library entry's, or MISSING with what to do:
                     never a density times a stand-in's volume; a made body
                     weighs what it did
    shape_drift      a stand-in or a changed bought body is told how far its
                     size is from the library part, as a finding of `check`,
                     and nothing is refused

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

import acceptance as A  # noqa: E402
import design_checks  # noqa: E402
import llm  # noqa: E402
import program_recipe as pr  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-kernel-kinds-checks-"))
KERNEL = kernel_client.Kernel(autosave=TMP / "design.FCStd", log_path=TMP / "kernel.log",
                              home=TMP / "home", store=TMP / "store")
kernel_client.shared = lambda: KERNEL


def build(code):
    r = pr.run(code, llm.run_script_in_fusion)
    if r["status"] != "success":
        print("BUILD FAILED:", (r.get("error") or "")[-500:])
    return r


def named(state, name):
    return next((b for b in (state or {}).get("bodies", []) if b["name"] == name), {})


HOUSING = ('hs = Part.makeBox(40, 30, 20).cut(Part.makeBox(34, 24, 20, V(3, 3, 3)))\n'
           'add_body("Housing", hs)\n')
# the step 9 stand-in: a block, a 5 mm shaft, and a 2 mm hole in the shaft (1.5 mm of wall)
STANDIN = ('sv = Part.makeBox(23, 12.2, 29, V(60, 0, 0))\n'
           'sv = sv.fuse(Part.makeCylinder(2.5, 4, V(70, 6, 29)))\n'
           'sv = sv.cut(Part.makeCylinder(1.0, 4, V(70, 6, 29)))\n')
AS_BOUGHT = HOUSING + STANDIN + (
    'add_body("Servo", sv, kind="bought", library="towerpro-sg90",\n'
    '         mass_g=9, mass_source="datasheet: SG90 product page")\n')
AS_MADE = HOUSING + STANDIN + 'add_body("Servo", sv)\n'


def wall(**args):
    return llm.measure("wall_thickness", **args)


def item(**kw):
    got, problems = A.normalise_item(kw)
    assert got is not None, problems
    return got


section("a printed wall is a made body's")
r = build(AS_MADE)
check("the control builds", r["status"] == "success")
got = wall(min_mm=2.0)
check("a servo nobody described is measured as a printed part: 1.5 mm, short of 2",
      got["meets"] is False and got["body"] == "Servo" and abs(got["min_mm"] - 1.5) < 0.05,
      got["summary"])
check("  ...and nothing is said to be left out", "skipped_kind" not in got, got.get("skipped_kind"))
res = A.evaluate([item(id="wall", says="no wall under 2 mm", kind="wall", min_mm=2.0)],
                 r["state"], measure=llm.measure)[0]
check("  ...so the acceptance item FAILS, as it did in the step 9 run", res.status == A.FAIL,
      res.as_dict())

r = build(AS_BOUGHT)
check("the same design, saying what the servo is, builds", r["status"] == "success",
      (r.get("error") or "")[-300:])
got = wall(min_mm=2.0)
check("a bought servo is passed over: the thinnest wall is the housing's 3 mm, and meets 2",
      got["meets"] is True and got["body"] == "Housing" and abs(got["min_mm"] - 3.0) < 0.05,
      got["summary"])
check("  ...and it is NAMED with its kind, not silently dropped",
      got.get("skipped_kind") == [{"body": "Servo", "kind": "bought"}], got.get("skipped_kind"))
check("  ...in the summary too, in words",
      "Servo (bought)" in got["summary"] and "no printed wall" in got["summary"], got["summary"])
check("  ...it is not a library part, so the library list is as it was",
      "skipped_library" not in got)
res = A.evaluate([item(id="wall", says="no wall under 2 mm", kind="wall", min_mm=2.0)],
                 r["state"], measure=llm.measure)[0]
check("the acceptance item PASSES, and says what it left out",
      res.status == A.PASS and "Servo (bought)" in res.measured, res.as_dict())
res = A.evaluate([item(id="wall4", says="no wall under 4 mm", kind="wall", min_mm=4.0)],
                 r["state"], measure=llm.measure)[0]
check("a FAIL on the housing's own 3 mm says what it left out, so the number is read right",
      res.status == A.FAIL and "3.0" in res.measured and "Servo (bought)" in res.measured,
      res.as_dict())
got = wall(body="Servo", min_mm=2.0)
check("named on purpose, the servo is measured (1.5 mm) and said to be the maker's",
      abs(got["min_mm"] - 1.5) < 0.05 and got.get("not_made") == {"Servo": "bought"}
      and "maker's" in got["summary"], got["summary"])
res = A.evaluate([item(id="wall-s", says="the servo's wall", kind="wall", min_mm=2.0, body="Servo")],
                 r["state"], measure=llm.measure)[0]
check("  ...an item that names it still reads the number, and says whose walls they are",
      res.status == A.FAIL, res.as_dict())

section("a design of nothing but bought parts and hardware has no printed wall to measure")
r = build(STANDIN + 'add_body("Servo", sv, kind="bought")\n'
          'add_body("Screw", library_part("iso-4762-m3", length_mm=10).at([20, 15, 20]))\n')
check("it builds", r["status"] == "success", (r.get("error") or "")[-300:])
res = A.evaluate([item(id="wall", says="no wall under 2 mm", kind="wall", min_mm=2.0)],
                 r["state"], measure=llm.measure)[0]
check("the acceptance item is NOT MEASURED, never failed: nothing here is printed",
      res.status == A.UNMEASURED, res.as_dict())
check("  ...and it names what was left out, each with its kind",
      "Servo (bought)" in res.measured and "Screw (hardware)" in res.measured, res.as_dict())
try:
    got = wall(min_mm=2.0)
except Exception as exc:    # noqa: BLE001 - the refusal is what is being tested
    got = {"summary": f"raised: {exc}"}
check("the measurement answers instead of refusing: no wall, and no verdict either way",
      "min_mm" in got and got["min_mm"] is None and "meets" not in got, got.get("summary"))
check("  ...and says which bodies it passed over",
      "Servo (bought)" in got["summary"] and "Screw" in got["summary"]
      and {s["body"] for s in got.get("skipped_kind", [])} == {"Servo", "Screw"}, got["summary"])

section("a library screw and a hand-stamped fastener are passed over by kind, and named once")
r = build(AS_BOUGHT + 'add_body("Screw", library_part("iso-4762-m3", length_mm=10).at([20, 15, 20]))\n')
got = wall()
kinds_left = {s["body"]: s["kind"] for s in got.get("skipped_kind", [])}
check("the screw is hardware and the servo bought, both named in the one list",
      kinds_left == {"Screw": "hardware", "Servo": "bought"}, kinds_left)
check("  ...the library list still says the screw (it is a library part), and only it",
      got.get("skipped_library") == ["Screw"], got.get("skipped_library"))
check("  ...and is not said twice in the summary",
      got["summary"].count("Screw") == 1, got["summary"])

section("the mass of a bought body is the maker's number, or missing")
build(HOUSING + STANDIN + 'add_body("Servo", sv, kind="bought")\nops.set_material("abs", ["Servo"])\n'
      'ops.set_material("pla", ["Housing"])\n')
got = llm.measure("mass")
by = {b["name"]: b for b in got["bodies"]}
check("a bought servo drawn in ABS has NO mass: the density table is not its mass",
      by["Servo"]["mass_g"] is None and "maker's number" in by["Servo"].get("why_missing", ""),
      by["Servo"])
check("  ...it says which material it ignored and that it is bought",
      by["Servo"].get("ignored_material") == "abs" and by["Servo"].get("part_kind") == "bought",
      by["Servo"])
check("  ...the total is INCOMPLETE, never a number that counts a guess",
      got["missing"] == ["Servo"] and got["complete"] is False and "INCOMPLETE" in got["summary"],
      got["summary"])
check("a made body in PLA weighs its density times its volume, as it did",
      by["Housing"]["mass_g"] is not None and by["Housing"]["mass_g"] > 5
      and "part_kind" not in by["Housing"], by["Housing"])
check("the state agrees: a bought body's mass_g is None, a made one's is a number",
      named(KERNEL.request("get_state")["state"], "Servo")["mass_g"] is None
      and named(KERNEL.request("get_state")["state"], "Housing")["mass_g"] > 5)

build(AS_BOUGHT)
by = {b["name"]: b for b in llm.measure("mass")["bodies"]}
check("with the mass stated and its source: 9 g, a datasheet's",
      by["Servo"]["mass_g"] == 9.0 and by["Servo"].get("source") == "datasheet: SG90 product page",
      by["Servo"])
got = llm.measure("mass", masses={"Servo": {"mass_g": 9.5, "source": "measured: kitchen scale"}})
by = {b["name"]: b for b in got["bodies"]}
check("a mass given to the query itself still wins: 9.5 g, measured",
      by["Servo"]["mass_g"] == 9.5 and by["Servo"].get("source", "").startswith("measured"), by["Servo"])
build(HOUSING + 'add_body("Servo", Part.makeBox(5, 5, 5, V(60, 0, 0)), kind="bought",\n'
      '         mass_g=12, mass_source="the box it came in")\n')
by = {b["name"]: b for b in llm.measure("mass")["bodies"]}
check("a stated mass with no source tag is KEPT and flagged as a guess, not dropped",
      by["Servo"]["mass_g"] == 12.0 and by["Servo"].get("source", "").startswith("guess:"), by["Servo"])

section("a library part's own mass, from its entry")
build(HOUSING + 'add_body("Cell", library_part("panasonic-ncr18650b").at((60, 10, 0)))\n'
      'add_body("Servo", library_part("towerpro-sg90").at((100, 10, 20)))\n')
by = {b["name"]: b for b in llm.measure("mass")["bodies"]}
check("an 18650 cell weighs what its datasheet's mass says (48.5 g), with that page as the source",
      by["Cell"]["mass_g"] == 48.5 and "Panasonic" in by["Cell"].get("source", ""), by["Cell"])
check("an SG90 from the library has none (its entry states none: nothing is looked up)",
      by["Servo"]["mass_g"] is None, by["Servo"])
by = {b["name"]: b for b in llm.measure("mass")["bodies"]}
build(HOUSING + 'add_body("Screw", library_part("iso-4762-m3", length_mm=10).at([10, 10, 4]))\n')
by = {b["name"]: b for b in llm.measure("mass")["bodies"]}
check("a library screw still weighs its entry's cited density (1.06 g), as before",
      abs(by["Screw"]["mass_g"] - 1.06) < 0.01 and by["Screw"]["part_kind"] == "hardware", by["Screw"])

section("a stand-in for an entry with numbers but no solid keeps the entry's mass")
r = build(HOUSING + 'add_body("Battery", Part.makeBox(48.5, 26.5, 17.5, V(60, 0, 0)),\n'
          '         library="iec-6lr61-9v")\n'
          'add_body("Spare", Part.makeBox(48.5, 26.5, 17.5, V(60, 40, 0)),\n'
          '         library="iec-6lr61-9v", mass_g=47, mass_source="measured: scale")\n')
check("it builds", r["status"] == "success", (r.get("error") or "")[-300:])
by = {b["name"]: b for b in llm.measure("mass")["bodies"]}
check("the 9 V block weighs what its entry states (45 g), with that entry as the source",
      by["Battery"]["mass_g"] == 45.0 and "iec-6lr61-9v" in by["Battery"].get("source", "")
      and by["Battery"].get("source", "").startswith("datasheet"), by["Battery"])
check("  ...and is bought, as the entry is", by["Battery"].get("part_kind") == "bought", by["Battery"])
check("  ...a mass the program states still wins", by["Spare"]["mass_g"] == 47.0
      and by["Spare"].get("source") == "measured: scale", by["Spare"])
unres = [f for f in design_checks.physical_findings(r["state"]) if f.code == "shape_drift"]
check("  ...it is still told that no size could be compared, for each",
      len(unres) == 2 and all("no solid" in f.text for f in unres), [f.text for f in unres])

section("shape_drift is a finding, said with numbers, and refuses nothing")
r = build(AS_BOUGHT)
findings = design_checks.physical_findings(r["state"])
drift = [f for f in findings if f.code == "shape_drift"]
check("a stand-in that is not the library's size is a finding, not blocking",
      len(drift) == 1 and not drift[0].blocking, [f.text for f in findings])
check("  ...with the sorted extents and the difference in mm",
      "12.2 x 23 x 33" in drift[0].text and "-7.3" in drift[0].text and "+0.7" in drift[0].text,
      drift[0].text)
r = build(HOUSING + 'add_body("Servo", library_part("towerpro-sg90").at((60, 10, 20)))\n')
check("the library's own servo, unchanged, is no finding",
      not [f for f in design_checks.physical_findings(r["state"]) if f.code == "shape_drift"])
r = build(HOUSING + 'add_body("Servo", Part.makeBox(5, 5, 5, V(60, 0, 0)), kind="bought",\n'
          '         library="no-such-part")\n')
unres = [f for f in design_checks.physical_findings(r["state"]) if f.code == "shape_drift"]
check("a stand-in for a part the library lacks is a finding that says so",
      len(unres) == 1 and "has no 'no-such-part'" in unres[0].text, [f.text for f in unres])
r = build(HOUSING + 'add_body("Printed", Part.makeBox(5, 5, 5, V(60, 0, 0)))\n')
check("a made body has no drift to be told of",
      not [f for f in design_checks.physical_findings(r["state"]) if f.code == "shape_drift"])

raise SystemExit(report(min_checks=42))
