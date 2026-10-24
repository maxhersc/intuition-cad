"""A case round an article: built round its outline, its openings placed on it.

Every iPhone 16 case logged (20261013_154755 to 20261014_174328) came out a
sharp brick with its holes in the wrong places, for reasons that had nothing
to do with phones:

  * the case was composed from square blocks, a cavity cut and a lip joined
    on, and nothing derived the concentric inside radius that lets the
    outside be rounded — so the outside stayed square, and the finishing pass
    was an R0.5 on a 152 x 76 mm part (`fitted_case`, `_corner_radius_findings`);
  * each opening's place on the device was turned into the case's frame by a
    model — face, signed offset from the centre, height above the floor —
    and it put the USB-C on the back and the camera on a side wall
    (`design_checks.place_on_article`);
  * research filed a microphone's figure as the USB-C port's place, because
    its quote was on the page (`research._about_something_else`).

Every fixture is from those runs, trimmed to what matters.
"""

import copy

from _harness import check, report, section

import backend
import design_checks
import fusion_actions
import plan_repair
import research


ACT = next(a for a in fusion_actions.ACTIONS if a.id == "fitted_case")
PHONE = dict(article_length_mm=147.6, article_width_mm=71.6,
             article_thickness_mm=7.8, article_corner_r_mm=10.0,
             wall_mm=2.0, clearance_mm=0.2, lip_mm=1.5, edge_r_mm=None)


def layout(**over):
    return fusion_actions.fitted_case_layout(dict(PHONE, **over))


def refused(**over) -> str:
    try:
        layout(**over)
    except fusion_actions.ActionError as exc:
        return str(exc)
    return ""


section("fitted_case derives the case from the article")

k = layout()
check("the cavity is the article plus the clearance each side and over it",
      k["cavity"] == (148.0, 72.0, 8.0), k["cavity"])
check("  ...its corners the article's radius plus the clearance",
      k["r_cav"] == 10.2, k["r_cav"])
check("the outside is one wall further out with its corner one wall larger "
      "(concentric, so the wall is 2 mm round the corner too)",
      k["outer"] == (152.0, 76.0) and k["r_out"] == 12.2, (k["outer"], k["r_out"]))
check("the height is floor + cavity + a rim one wall thick",
      k["height"] == 12.0, k["height"])
check("the mouth is the cavity less the lip each side, its corner less the lip",
      k["mouth"] == (145.0, 69.0) and k["r_mouth"] == 8.7, (k["mouth"], k["r_mouth"]))
check("the edges are broken under the wall (0.8 x wall by default)",
      k["edge_bottom"] == 1.6 and k["edge_top"] == 1.6, (k["edge_bottom"], k["edge_top"]))
open_ = layout(lip_mm=0)
check("with no lip there is no rim: the case is the cavity's height plus a floor",
      open_["height"] == 10.0 and open_["mouth"] == open_["cavity"][:2], open_)
check("  ...and the top round fits the bare wall's rim (under half of it)",
      open_["edge_top"] == 0.9, open_["edge_top"])
square = layout(article_corner_r_mm=0)
check("a square article gets a square cavity and an outside rounded at the wall",
      square["r_cav"] == 0 and square["r_out"] == 2.0, square)
check("an article given width before length is refused, not turned",
      "LENGTH along X" in refused(article_length_mm=71.6, article_width_mm=147.6))
check("a corner radius bigger than half the article is refused",
      "corner radius" in refused(article_corner_r_mm=40))
check("a lip that closes the mouth is refused as the overhang it is",
      "OVERHANGS" in refused(lip_mm=40))

steps = fusion_actions._expand_fitted_case(dict(PHONE, body_name="Case",
                                               center_x_mm=0.0, center_y_mm=0.0))
ids = [s for s, _a in steps]
check("it builds from actions both backends have: a block, two cuts, two "
      "edge breaks",
      ids == ["extrude_rectangle", "extrude_rectangle", "extrude_rectangle",
              "fillet_edges", "fillet_edges"], ids)
check("  ...the mouth cut BEFORE the wider cavity, so neither is a closed void",
      steps[1][1]["length_mm"] < steps[2][1]["length_mm"]
      and steps[1][1]["operation"] == steps[2][1]["operation"] == "cut")
check("  ...and both cuts stand on the floor",
      steps[1][1]["base_z_mm"] == steps[2][1]["base_z_mm"] == 2.0)
check("every piece is one the macro declares it uses (the kernel runs it)",
      set(ids) <= set(ACT.uses) and fusion_actions.kernel_has(ACT))

was = backend.is_kernel
try:
    backend.is_kernel = lambda: True
    kernel_script = fusion_actions.render(ACT, {
        k2: v for k2, v in PHONE.items() if v is not None})
    backend.is_kernel = lambda: False
    fusion_script = fusion_actions.render(ACT, {
        k2: v for k2, v in PHONE.items() if v is not None})
finally:
    backend.is_kernel = was
check("on the kernel it renders as one ops call per piece",
      kernel_script.count("ops.") == 5 and "corner_r_mm=12.2" in kernel_script,
      kernel_script)
check("on Fusion it renders through each piece's own template",
      "fitted_case 1/5: extrude_rectangle" in fusion_script
      and "fitted_case 5/5: fillet_edges" in fusion_script)


section("openings placed on the article are put on the case by arithmetic")

SPEC = {"part": "a protective case for an iPhone 16",
        "dimensions_mm": {"length": 152, "width": 76, "thickness": 12},
        "article": {"what": "iPhone 16", "size_mm": [71.6, 147.6, 7.8],
                    "count": 1, "carried": True, "corner_r_mm": 10},
        "features": [
            {"type": "opening", "for": "USB-C", "on": "bottom",
             "size_mm": [12.5, 7]},
            {"type": "opening", "for": "rear camera", "on": "back",
             "from_mm": {"top": 18, "left": 17}, "seen_from": "back",
             "size_mm": [32, 32]},
            {"type": "opening", "for": "volume buttons", "on": "left",
             "from_mm": {"top": 40}, "size_mm": [30, 5]},
            {"type": "opening", "for": "side button", "on": "right",
             "from_mm": {"top": 45}, "size_mm": [20, 5]},
            {"type": "opening", "for": "microphone", "on": "bottom",
             "from_mm": {"left": 20}, "dia_mm": 3},
        ]}
placed, problems = design_checks.place_on_article(SPEC)
by = {f["for"]: f for f in placed["features"]}
check("nothing about a well-placed spec is a problem", problems == [], problems)
check("the USB-C on the article's bottom end is on -X, centred both ways",
      by["USB-C"]["face"] == "-X" and by["USB-C"]["along_mm"] == 0
      and by["USB-C"]["z_mm"] == 6.0, by["USB-C"])
check("  ...sized along the end's width and then its thickness",
      (by["USB-C"]["width_mm"], by["USB-C"]["height_mm"]) == (12.5, 7.0))
cam = by["rear camera"]
check("a camera 18 mm from the top of the BACK is 55.8 mm toward +X on -Z",
      cam["face"] == "-Z" and cam["along_mm"] == 55.8, cam)
check("  ...and 'left' read off the back is the device's right, so -Y",
      cam["across_mm"] == -18.8, cam)
check("buttons on the left edge are on +Y, on the right edge -Y",
      by["volume buttons"]["face"] == "+Y" and by["side button"]["face"] == "-Y")
check("  ...placed along the length from the top end",
      by["volume buttons"]["along_mm"] == 33.8
      and by["side button"]["along_mm"] == 28.8)
check("a round one keeps its diameter and is placed across the end",
      by["microphone"]["dia_mm"] == 3 and by["microphone"]["along_mm"] == 15.8
      and "width_mm" not in by["microphone"], by["microphone"])
check("each lands on the case: spec_opening_problems finds nothing",
      design_checks.spec_opening_problems(placed) == [],
      design_checks.spec_opening_problems(placed))
check("the input spec is not changed", "face" not in SPEC["features"][0])

# 20261014_192223: "height 152.24, width 76.23, thickness 12.41" — a phone's
# height is its length — read in the part's frame stood the case 152 tall,
# put the buttons 78 mm up its wall, and sent a right spec back.
_tall = copy.deepcopy(SPEC)
_tall["dimensions_mm"] = {"height": 152, "width": 76, "thickness": 12}
_tp, _tw = design_checks.place_on_article(_tall)
check("a case sized as the phone is quoted (height = its length) lies flat",
      _tw == [] and _tp["dimensions_mm"] == {"length": 152, "width": 76,
                                              "thickness": 12}
      and {f["for"]: f for f in _tp["features"]}["volume buttons"]["z_mm"] == 6.0,
      (_tw, _tp["dimensions_mm"]))
check("  ...and its openings are not reported off the part",
      design_checks.spec_opening_problems(_tp) == [],
      design_checks.spec_opening_problems(_tp))

_faced = copy.deepcopy(SPEC)
_faced["features"][3]["on"] = "-Y"
check("an opening `on` a case face is on the article's side that faces it "
      "(20261014_194041's side button `on` +Y)",
      design_checks.place_on_article(_faced)[1] == []
      and design_checks.place_on_article(_faced)[0]["features"][3]["face"] == "-Y")

# 20261014_194041 estimated its buttons at 2.5 x 2.5, its camera at 12 x 12,
# its grilles at 2 x 2 — holes that miss the feature at a guessed place.
_small = copy.deepcopy(SPEC)
_small["features"] = [
    {"type": "opening", "for": "volume up button", "on": "left",
     "from_mm": {"top": 40}, "size_mm": [2.5, 2.5], "source": "assumed"},
    {"type": "opening", "for": "rear camera", "on": "back",
     "from_mm": {"top": 20, "left": 20}, "seen_from": "back",
     "size_mm": [12, 12], "source": "assumed"},
    {"type": "opening", "for": "flash", "on": "back",
     "from_mm": {"top": 20, "left": 45}, "seen_from": "back",
     "size_mm": {"dia_mm": 5.5}, "source": "research"},
    {"type": "opening", "for": "USB-C", "on": "bottom", "size_mm": [12.5, 7]},
    {"type": "opening", "for": "microphone", "on": "bottom",
     "from_mm": {"left": 30}, "size_mm": [2, 2], "source": "assumed"},
    {"type": "opening", "for": "speaker", "on": "bottom",
     "from_mm": {"left": 10}, "size_mm": [2, 2], "source": "assumed"},
    {"type": "opening", "for": "side button", "on": "right",
     "from_mm": {"top": 45}, "size_mm": [3, 3], "source": "research"}]
_sp = {f["for"]: f for f in design_checks.place_on_article(_small)[0]["features"]}
check("an estimated button opening is grown to 10 x 5 about its centre",
      (_sp["volume up button"]["width_mm"], _sp["volume up button"]["height_mm"])
      == (10.0, 5.0) and _sp["volume up button"]["along_mm"] == 33.8
      and _sp["volume up button"]["estimated_mm"] == [2.5, 2.5], _sp["volume up button"])
check("  ...an estimated rear camera to 0.45 x the article's width, at most 35",
      _sp["rear camera"]["width_mm"] == 32.22, _sp["rear camera"])
check("  ...an estimated grille to 6 x 2.5",
      (_sp["speaker"]["width_mm"], _sp["speaker"]["height_mm"]) == (6.0, 2.5))
check("  ...but not where growing it would overlap another opening — the "
      "harness makes no fault the spec did not have",
      _sp["microphone"]["width_mm"] == 2 and "estimated_mm" not in _sp["microphone"],
      _sp["microphone"])
check("a size from research or the user is never changed",
      _sp["side button"]["width_mm"] == 3.0, _sp["side button"])
check("a diameter given inside size_mm is a round opening",
      _sp["flash"]["dia_mm"] == 5.5 and "width_mm" not in _sp["flash"], _sp["flash"])

# 20261014_202310: volume down at "top": -15.2, every button at "front": 0.
_off = copy.deepcopy(SPEC)
_off["features"][2]["from_mm"] = {"top": -15.2}
_off["features"][3]["from_mm"] = {"top": 45, "front": 0}
_ow = design_checks.place_on_article(_off)[1]
check("a negative distance is reported as the offset from the centre it is",
      any("-15.2 mm from the article's top" in w and "not an offset" in w
          for w in _ow), _ow)
check("  ...and a 0 that puts a side button on the screen's edge too",
      any("0 mm from the article's front" in w for w in _ow), _ow)
check("  ...while 0 from the edge of the opening's own side is its plane",
      design_checks.place_on_article(dict(SPEC, features=[
          {"type": "opening", "for": "USB-C", "on": "bottom",
           "from_mm": {"bottom": 0}, "size_mm": [12.5, 7]}]))[1] == [])

framed = copy.deepcopy(SPEC)
framed["features"][0].update(face="-Z", along_mm=-38.01, across_mm=-23.4)
fixed, _ = design_checks.place_on_article(framed)
check("an opening given both frames is placed by the article's, the "
      "20261013_212729 USB-C on the back moved to the end it is on",
      fixed["features"][0]["face"] == "-X"
      and "across_mm" not in fixed["features"][0], fixed["features"][0])

bad = copy.deepcopy(SPEC)
bad["features"] += [{"type": "opening", "for": "flash", "on": "underneath"},
                    {"type": "opening", "for": "speaker", "on": "bottom",
                     "from_mm": {"left": 140}, "size_mm": [10, 3]}]
bad["features"] += [{"type": "opening", "for": "flash", "on": "back",
                     "from_mm": {"top": 29, "bottom": 60}, "dia_mm": 8}]
_, why = design_checks.place_on_article(bad)
check("two distances along one axis that do not add up to the article are "
      "reported", any("add up to 89" in w for w in why), why)
_twice = copy.deepcopy(SPEC)
_twice["features"][1]["from_mm"] = {"top": 18, "bottom": 129.6, "left": 17,
                                    "right": 54.6}
check("  ...and two that do (20261014_190553's camera) place it as one would",
      design_checks.place_on_article(_twice)[1] == []
      and design_checks.place_on_article(_twice)[0]["features"][1]["along_mm"]
      == 55.8)
check("a side the article does not have is reported",
      any("not a side of the article" in w for w in why), why)
check("a distance past the article's edge is reported",
      any("only 71.6 mm that way" in w for w in why), why)
blocked = design_checks.blocking_texts(design_checks.spec_findings(
    bad, "Make a phone case for an iPhone 16"))
check("  ...and both block the spec, for requirementsAgent to fix",
      sum("on` 'underneath'" in b or "71.6 mm that way" in b
          for b in blocked) == 2, blocked)
check("a spec with no article to place by says so",
      "article" in design_checks.place_on_article(
          {"features": [{"type": "opening", "on": "back"}]})[1][0])
check("a spec placing nothing on an article is not touched",
      design_checks.place_on_article({"features": [
          {"type": "opening", "face": "-Y", "along_mm": 0, "z_mm": 5,
           "width_mm": 10, "height_mm": 5}]}) is None)


section("research: a place quoted off another feature's label")

for field, quote, other in (
        ("USB-C port center position (X, Y, Z)", "BOTTOM MIC 2 35.81 12.45", True),
        ("USB-C port center position", "USB-C CONNECTOR 35.81", False),
        ("charging_port_keepout", "RECOMMENDED CONNECTOR KEEPOUT 6.60", False),
        ("volume_up_button_position", "(+) VOLUME BUTTON 0.45", False),
        ("rear camera position from top edge", "LENS 18.0 FROM TOP", False),
        ("product_length", "PRODUCT LENGTH 147.64", False),
        ("position_1", "FOO 3.2", False)):
    check(f"{field!r} on {quote!r} is {'about something else' if other else 'its own'}",
          research._about_something_else(field, quote) == other)
src = research.Source(url="https://x.test/d.pdf", final_url="https://x.test/d.pdf",
                      text="BOTTOM MIC 2 35.81 12.45 USB-C CONNECTOR 35.81")
graded = research.verify([
    {"field": "usb_c_port_position", "value": "35.81", "value_mm": 35.81,
     "source": "https://x.test/d.pdf", "quote": "BOTTOM MIC 2 35.81 12.45"},
    {"field": "usb_c_port_position", "value": "35.81", "value_mm": 35.81,
     "source": "https://x.test/d.pdf", "quote": "USB-C CONNECTOR 35.81"}], [src])
check("verify files the microphone's line as UNSUPPORTED for the USB-C's place",
      graded[0].status == research.UNSUPPORTED and "something else" in graded[0].note,
      (graded[0].status, graded[0].note))
check("  ...and the line that names the USB-C as VERIFIED",
      graded[1].status == research.VERIFIED, (graded[1].status, graded[1].note))


section("the gate: a case round a carried article is built round it")

BRIEF = ("A protective case for an iPhone 16.\n\nThe user's own words:\n"
         "Make a phone case for an iPhone 16")
FITTED = {
    "design_intent": {
        "archetype": "A fitted case: an even wall round the phone's outline.",
        "stance": "Lies on its back on XY.",
        "key_move": "The case is the phone's outline grown by one wall.",
        "signature": "A 1.5 mm lip over the screen's edge.",
        "finishing": "fitted_case rounds its corners and breaks its edges.",
        "function": {
            "job": "Holds an iPhone 16.", "holds": "iPhone 16",
            "mode": "encloses", "access": "+Z", "down": "-Z", "through": "none",
            "article_mm": [147.6, 71.6, 7.8], "cavity_mm": [148.0, 72.0, 8.0],
            "mouth_mm": [145.0, 69.0],
            "closed_by": {"-Z": "the floor (step 2)", "+X": "the wall (step 2)",
                          "-X": "the wall (step 2)", "+Y": "the wall (step 2)",
                          "-Y": "the wall (step 2)"},
            "retainer": "the 1.5 mm lip of the case's rim (step 2)"},
        "envelope_mm": {"width": 152.0, "depth": 76.0, "height": 12.0}},
    "parameters": [{"name": "wall", "value_mm": 2.0, "description": "wall"}],
    "steps": [
        "1. [user_parameters] Create wall.",
        "2. [fitted_case] Case round the phone: article_length_mm=147.6, "
        "article_width_mm=71.6, article_thickness_mm=7.8, "
        "article_corner_r_mm=10, wall_mm=wall, clearance_mm=0.2, "
        "lip_mm=1.5 -> body 'Case'.",
        "3. [face_pocket] USB-C opening: face -X, along_mm=0, z_mm=6, "
        "12.5 x 7 mm, depth_mm=wall, through=yes.",
        "4. [face_pocket] screen opening: face +Z, 0 mm in X and 0 mm in Y, "
        "144.6 x 68.6 mm, depth_mm=wall, through=yes."]}
SPEC_ART = {"part": "a protective case for an iPhone 16",
            "article": dict(SPEC["article"]),
            "features": [
                {"type": "opening", "for": "USB-C", "face": "-X",
                 "along_mm": 0, "z_mm": 6, "width_mm": 12.5, "height_mm": 7},
                {"type": "opening", "for": "screen", "face": "+Z",
                 "along_mm": 0, "across_mm": 0, "width_mm": 144.6,
                 "height_mm": 68.6, "source": "harness"}]}

fixed, notes = plan_repair.repair(FITTED, SPEC_ART)
check("the screen pocket inside the case's mouth is removed — it would cut air",
      len(fixed["steps"]) == 3 and not any("screen opening:" in s
                                           for s in fixed["steps"]), fixed["steps"])
check("  ...and the case's step says its mouth is that opening",
      "Its mouth is the screen opening." in fixed["steps"][1], fixed["steps"][1])
check("  ...with a note saying why", any("cuts nothing" in n for n in notes), notes)
found = design_checks.check_plan(fixed, SPEC_ART, BRIEF)
check("a fitted case is not blocked for no finishing pass, a sunk article or "
      "an unstated cavity", design_checks.blocking_texts(found) == [],
      design_checks.blocking_texts(found))

wrong = copy.deepcopy(FITTED)
wrong["design_intent"]["function"]["cavity_mm"] = [150.0, 74.0, 9.0]
check("a cavity_mm the fitted case does not build is blocked, naming the one it does",
      any("builds a cavity of 148 x 72 x 8" in t for t in
          design_checks.blocking_texts(design_checks.check_plan(wrong, SPEC_ART, BRIEF))))
lipped = copy.deepcopy(FITTED)
lipped["steps"][1] = lipped["steps"][1].replace("lip_mm=1.5", "lip_mm=6")
lipped["design_intent"]["function"]["mouth_mm"] = [136.0, 60.0]
check("a lip too wide to peel back needs the finger notch again",
      any("cannot be taken out" in t for t in design_checks.blocking_texts(
          design_checks.check_plan(lipped, SPEC_ART, BRIEF))))
radius = copy.deepcopy(FITTED)
radius["steps"][1] = radius["steps"][1].replace("article_corner_r_mm=10",
                                                "article_corner_r_mm=2")
check("a fitted case given another corner radius than the article's is noted",
      any("article_corner_r_mm=10" in f.text and not f.blocking
          for f in design_checks.check_plan(radius, SPEC_ART, BRIEF)))

# The live 2026-10-14 replan: [fitted_case], its openings, and then a fillet
# of "all exterior vertical edges" and of "the inner edges of the front screen
# opening" — edges the case had already rounded.
_finish = copy.deepcopy(FITTED)
_finish["steps"] = FITTED["steps"][:3] + [
    "4. [fillet_edges] Fillet all exterior vertical edges with radius 2.0 mm.",
    "5. [fillet_edges] Fillet the inner edges of the front screen opening with "
    "radius 2.0 mm.",
    "6. [fillet_edges] Fillet the edges of the USB-C port opening at 0.5 mm."]
_ff, _fn = plan_repair.repair(_finish, {})
check("a finishing pass over the case's own edges is removed",
      len(_ff["steps"]) == 4 and not any("exterior vertical" in s or
                                         "screen opening with" in s
                                         for s in _ff["steps"]), _ff["steps"])
check("  ...and one over an opening's edges stays",
      "USB-C port opening at 0.5" in _ff["steps"][-1], _ff["steps"])
check("  ...with a note saying why",
      any("no edge left there to finish" in n for n in _fn), _fn)

# The live 2026-10-14 replan's case step described "a retaining lip over the
# +Z face (screen opening)": matched to the spec's screen, it was rewritten as
# a pocket, and the plan lost its case.
_said = copy.deepcopy(FITTED)
_said["steps"][1] = ("2. [fitted_case] Using article_length_mm=147.6, "
                     "article_width_mm=71.6, article_thickness_mm=7.8, create "
                     "the case body 'Case' with a uniform wall and a retaining "
                     "lip over the +Z face (screen opening).")
_sf, _ = plan_repair.repair(_said, SPEC_ART)
check("a case step that mentions the screen opening is never taken for it",
      _sf["steps"][1].startswith("2. [fitted_case]")
      and sum("[fitted_case]" in st for st in _sf["steps"]) == 1
      and "harness_actions" not in _sf,
      (_sf["steps"][1], _sf.get("harness_actions")))

# 20261014_202310: "retainer: none — ... the lip around the screen opening
# further retains the phone", blocked for no retainer.
_nore = copy.deepcopy(FITTED)
_nore["design_intent"]["function"]["retainer"] = "none — it faces straight up"
_nr, _nn = plan_repair.repair(_nore, SPEC_ART)
check("a fitted case whose plan says 'retainer: none' has its lip named",
      "1.5 mm lip of the [fitted_case]" in _nr["design_intent"]["function"]["retainer"]
      and not any("retainer" in b for b in design_checks.blocking_texts(
          design_checks.check_plan(_nr, SPEC_ART, BRIEF))), _nn)
check("  ...and a retainer the plan does name stands",
      plan_repair.repair(FITTED, SPEC_ART)[0]["design_intent"]["function"]["retainer"]
      == FITTED["design_intent"]["function"]["retainer"])

bare = {"design_intent": {}, "parameters": [],
        "steps": ["1. [fitted_case] Case, wall_mm=2, lip_mm=1.5 -> body 'Case'."]}
filled, notes = plan_repair.repair(bare, SPEC_ART)
check("a fitted case step missing the article is given the spec's",
      "article_length_mm=147.6" in filled["steps"][0]
      and "article_corner_r_mm=10" in filled["steps"][0], filled["steps"][0])
# The live 2026-10-14 replan: "using the phone dimensions, corner radius,
# clearance, wall thickness, and lip", with a `clearance` parameter of 0.25.
# Read as the 0.2 default, its right cavity_mm was blocked as wrong.
_prose = copy.deepcopy(FITTED)
_prose["parameters"] += [{"name": "clearance", "value_mm": 0.25},
                         {"name": "lip", "value_mm": 1.5}]
_prose["steps"] = [FITTED["steps"][0],
                   "2. [fitted_case] Build the case body using the phone "
                   "dimensions, corner radius, clearance, wall thickness, and "
                   "lip -> body 'Case'.", FITTED["steps"][2]]
_prose["design_intent"]["function"]["cavity_mm"] = [148.1, 72.1, 8.05]
_pf, _ = plan_repair.repair(_prose, SPEC_ART)
check("a slot named only in prose is written as the plan's parameter",
      "clearance_mm=clearance" in _pf["steps"][1]
      and "wall_mm=wall" in _pf["steps"][1] and "lip_mm=lip" in _pf["steps"][1],
      _pf["steps"][1])
check("  ...so the gate reads the cavity the builder will build",
      design_checks.blocking_texts(design_checks.check_plan(_pf, SPEC_ART, BRIEF))
      == [], design_checks.blocking_texts(design_checks.check_plan(_pf, SPEC_ART, BRIEF)))
check("  ...and one that states it is left as it is",
      plan_repair.repair(dict(FITTED, steps=FITTED["steps"][:3]),
                         {"article": SPEC["article"]})[0]["steps"][1]
      == FITTED["steps"][1])

#: 20261013_212729's last plan, as built: square blocks, cut, lip joined on.
COMPOSED = copy.deepcopy(FITTED)
COMPOSED["design_intent"]["envelope_mm"] = {"width": 152.04, "depth": 76.03,
                                            "height": 12.91}
COMPOSED["steps"] = [
    "1. [user_parameters] Create wall.",
    "2. [extrude_rectangle] Create outer solid: size 152.04 x 76.03 x 11.91, "
    "centered at origin -> body 'CaseOuter'.",
    "3. [extrude_rectangle] Create inner void: size 148.0 x 72.0 x 8.0 -> body 'InnerVoid'.",
    "4. [combine] Cut 'InnerVoid' from 'CaseOuter' -> body 'Case'.",
    "5. [face_pocket] Finger notch: face -Y, 12 x 4 mm, depth_mm=2, through=yes.",
    "6. [fillet_edges] Fillet outer_vertical edges with radius 0.5 mm."]
blocks = design_checks.blocking_texts(design_checks.check_plan(COMPOSED, SPEC_ART, BRIEF))
check("a carried article's case composed from blocks is sent back to [fitted_case]",
      any("no step builds it with [fitted_case]" in b for b in blocks), blocks)
check("  ...and its R0.5 corners on a 76 mm part are blocked as sharp",
      any("rounded at R0.5 at most" in b and "3.8-9.1" in b for b in blocks), blocks)
stand = copy.deepcopy(COMPOSED)
stand["steps"][-1] = "6. [fillet_edges] Fillet outer_vertical edges with radius 6 mm."
check("  ...while R6 on the same part clears the floor",
      design_checks._corner_radius_findings(stand) == [])
drawn = copy.deepcopy(COMPOSED)
drawn["steps"][1] = drawn["steps"][1].replace("centered at origin",
                                              "corner_r_mm=6, centered at origin")
check("  ...and so does R6 drawn into the block's own corners",
      design_checks._corner_radius_findings(drawn) == [])
small = copy.deepcopy(COMPOSED)
small["design_intent"]["envelope_mm"] = {"width": 30, "depth": 20, "height": 10}
check("a part under 40 mm across at R0.5 is advised, not blocked",
      [f.blocking for f in design_checks._corner_radius_findings(small)] == [False])
turned = copy.deepcopy(COMPOSED)
turned["steps"][1] = "2. [revolve_profile] Revolve the body -> body 'Cup'."
check("a part whose first body is not a rectangle has no corners to judge",
      design_checks._corner_radius_findings(turned) == [])
lidded = copy.deepcopy(COMPOSED)
lidded["steps"].insert(1, "2. [enclosure] Base and lid 152 x 76 x 20, closure=lip.")
check("a box with a lid ([enclosure]) is not sent to [fitted_case]",
      not any("[fitted_case]" in b for b in design_checks.blocking_texts(
          design_checks.check_plan(lidded, SPEC_ART, BRIEF))))
stays = dict(SPEC_ART, article=dict(SPEC_ART["article"], carried=False))
check("an article that stays where it is used (a stand, a tray) is not a case",
      not any("[fitted_case]" in b for b in design_checks.blocking_texts(
          design_checks.check_plan(COMPOSED, stays, "Make a stand for an iPhone 16"))))


section("the requirements stage places openings by the researched article")
# 20261014_200946: the spec left `article` out, its openings were placed `on`
# the phone, and it was sent back for an article the harness records from
# research one step later.
import json as _json  # noqa: E402

import pipeline as _pl  # noqa: E402

_PHONE_FACTS = [research.Fact(field=f, value=f"{v} mm", value_mm=v,
                              status=research.VERIFIED, source="x", quote=q)
                for f, v, q in (("product_length", 147.6, "LENGTH 147.6"),
                                ("product_width", 71.6, "WIDTH 71.6"),
                                ("product_thickness", 7.8, "THICKNESS 7.8"))]
_no_art = {k: v for k, v in SPEC.items() if k != "article"}
_calls = []
_saved = _pl.get_agent_decision
try:
    def _decide(agent, prompt, image_path=None, status=""):
        _calls.append(agent)
        return _pl.parse_agent_output(_json.dumps(
            {"thought": "s", "tool": "requirements", "spec": _no_art}), agent)
    _pl.get_agent_decision = _decide
    _ctx = _pl.PipelineContext(brief=BRIEF)
    _ctx.research = research.Research(subject="iPhone 16", facts=_PHONE_FACTS)
    _pl.stage_requirements(_ctx)
    _placed = {f["for"]: f for f in _ctx.requirements["features"]}
    check("a spec with no article is placed by the researched one, with no re-ask",
          _calls.count("requirementsAgent") == 1
          and _placed["rear camera"]["face"] == "-Z"
          and _placed["USB-C"]["face"] == "-X", (_calls, _placed.get("USB-C")))
finally:
    _pl.get_agent_decision = _saved


raise SystemExit(report(min_checks=70))
