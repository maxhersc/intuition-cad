"""The acceptance-sheet format: what the validator accepts and what it refuses.

No FreeCAD here: this is the half of the scorer that runs in Intuition CAD's own
Python. A sheet is written before any run (`FRONTIER.md` §4.4), so a mistake
in one has to be refused when it is written, not discovered as a strange
score after twenty runs. Each refusal below is one a hand-written sheet can
plausibly make.

`test_benchmark_scorer` measures parts; `test_contracts` pins that the scorer
imports nothing of Intuition CAD's judgement.
"""
import ast
import copy
import json

from _harness import ROOT, check, report, section

from benchmark import scorer

EXAMPLE = ROOT / "benchmark" / "sheets" / "examples" / "pi5-case.json"
SHEET = json.loads(EXAMPLE.read_text())


def problems_after(change) -> list[str]:
    sheet = copy.deepcopy(SHEET)
    change(sheet)
    return scorer.validate(sheet)


def item(sheet, item_id):
    return next(i for i in sheet["items"] if i["id"] == item_id)


# ═════════════════════════════════════════════════════════════════════════════
section("The worked example is a valid sheet")

check("the Pi 5 example validates", scorer.validate(SHEET) == [],
      scorer.validate(SHEET))
check("load_sheet reads it", scorer.load_sheet(EXAMPLE)["brief"]
      == "pi5-case-example")
check("it has 4-8 items", 4 <= len(SHEET["items"]) <= 8)
check("it is filed as an example, not a benchmark brief",
      EXAMPLE.parent.name == "examples")
check("its bodies are chosen by geometry, never by name",
      all(sel == "all" or "by" in sel for sel in SHEET["bodies"].values()))

# ═════════════════════════════════════════════════════════════════════════════
section("The 4-8 item rule")

few = problems_after(lambda s: s.update(items=s["items"][:3]))
check("three items are refused", any("4-8 items" in p for p in few), few)
many = problems_after(lambda s: s.update(items=s["items"] + [
    dict(i, id=i["id"] + "-again") for i in s["items"][:1]]))
check("nine items are refused", any("4-8 items" in p for p in many), many)
check("...unless strict is off, which only the tests use",
      scorer.validate(dict(SHEET, items=SHEET["items"][:1]), strict=False)
      == [])

# ═════════════════════════════════════════════════════════════════════════════
section("Each item names a measurable kind with all its numbers")

p = problems_after(lambda s: item(s, "wall").update(kind="thickness"))
check("an unknown kind is refused", any("kind must be one of" in x for x in p), p)
p = problems_after(lambda s: item(s, "wall").update(of="max"))
check("an unknown 'of' is refused, naming the ones there are",
      any("'of' is one of" in x and "min" in x for x in p), p)
p = problems_after(lambda s: item(s, "wall").pop("min_mm"))
check("a missing number is refused", any("needs 'min_mm'" in x for x in p), p)
p = problems_after(lambda s: item(s, "wall").update(min_mm="1.6"))
check("a number written as a string is refused",
      any("min_mm must be a number" in x for x in p), p)
p = problems_after(lambda s: item(s, "wall").update(min_wall=2))
check("an unknown field is refused, so a typo cannot be silently ignored",
      any("unknown fields" in x and "min_wall" in x for x in p), p)
p = problems_after(lambda s: item(s, "two-parts").pop("equals"))
check("a count with no equals, min or max is refused",
      any("needs equals, min or max" in x for x in p), p)
p = problems_after(lambda s: item(s, "wall").pop("says"))
check("an item without the line a person reads is refused",
      any("needs 'says'" in x for x in p), p)
p = problems_after(lambda s: item(s, "wall").update(id="standoffs"))
check("two items with one id are refused", any("used twice" in x for x in p), p)
p = problems_after(lambda s: item(s, "lid-seats").update(b="Lid"))
check("an item naming a body the sheet does not define is refused",
      any("names no body" in x for x in p), p)
p = problems_after(lambda s: item(s, "standoffs").update(ref="pcb"))
check("an item naming a reference the sheet does not define is refused",
      any("names no reference" in x for x in p), p)
p = problems_after(lambda s: item(s, "screw-holes").update(
    diameter_mm=[[2.2, 2.0]]))
check("a range written high-to-low is refused",
      any("diameter_mm" in x for x in p), p)
p = problems_after(lambda s: item(s, "board-fits").update(
    gap_mm={"left": [0.5, None]}))
check("a gap on a side that is not a face name is refused",
      any("gap_mm" in x for x in p), p)
p = problems_after(lambda s: item(s, "edge-ports")["ports"][0].pop("side"))
check("a port without a side is refused", any("ports" in x for x in p), p)
p = problems_after(lambda s: item(s, "screw-holes").pop("ref"))
check("hole positions without the reference they are read in are refused",
      any("needs 'ref'" in x for x in p), p)
check("a visual item needs no 'of' and no numbers",
      scorer.validate(dict(SHEET, items=[
          {"id": "v", "says": "looks right", "kind": "visual"}]),
          strict=False) == [])

# ═════════════════════════════════════════════════════════════════════════════
section("Bodies, references and the frame")

p = problems_after(lambda s: s["bodies"].update(lid="Lid"))
check("a body chosen by name is refused",
      any("body 'lid' must be" in x for x in p), p)
p = problems_after(lambda s: s["bodies"].update(lid={"by": "volume", "rank": 0}))
check("rank 0 is refused (ranks count from 1)", any("rank" in x for x in p), p)
p = problems_after(lambda s: s["bodies"].update(all={"by": "volume"}))
check("'all' cannot be redefined", any("built in" in x for x in p), p)
p = problems_after(lambda s: s["refs"]["board"].update(box_mm=[85, 56]))
check("a reference box needs three sizes", any("box_mm" in x for x in p), p)
p = problems_after(lambda s: s["refs"]["board"]["register"].update(
    holes_at_mm=[[3.5, 3.5]]))
check("registering on one hole is refused (a translation needs two)",
      any("register" in x for x in p), p)
p = problems_after(lambda s: s.update(frame=["longest", "longest", "shortest"]))
check("a frame that repeats a word is refused", any("frame" in x for x in p), p)
check("'as_built' is a frame", problems_after(
    lambda s: s.update(frame="as_built")) == [])
p = problems_after(lambda s: s.update(schema=2))
check("an unknown schema version is refused", any("schema" in x for x in p), p)

# ═════════════════════════════════════════════════════════════════════════════
section("Edit sheets")

edit = {"schema": 1, "brief": "pi5-thicker-wall", "kind": "edit",
        "items": [{"id": "rest", "says": "nothing else changed",
                   "kind": "edit", "of": "unchanged", "tol_mm3": 50,
                   "size_tol_mm": 0.2, "except": [[0, 0, 0, 10, 10, 10]]}]}
p = scorer.validate(edit, strict=False)
check("an edit sheet without its base sheet is refused",
      any("base_sheet" in x for x in p), p)
edit["base_sheet"] = "pi5-case-example"
check("with one it validates", scorer.validate(edit, strict=False) == [],
      scorer.validate(edit, strict=False))
p = problems_after(lambda s: s["items"].append(
    dict(edit["items"][0], id="stray")))
check("an edit item on a new-part sheet is refused",
      any("belongs on an edit sheet" in x for x in p), p)

# ═════════════════════════════════════════════════════════════════════════════
section("Every kind/of the validator accepts, the measurer implements")

MEASURE_SRC = (ROOT / "benchmark" / "measure.py")
measured = set()
if MEASURE_SRC.exists():
    for node in ast.walk(ast.parse(MEASURE_SRC.read_text())):
        if (isinstance(node, ast.Assign) and any(
                getattr(t, "id", "") == "MEASURES" for t in node.targets)
                and isinstance(node.value, ast.Dict)):
            measured = {k.value for k in node.value.keys
                        if isinstance(k, ast.Constant)}
check("measure.py declares MEASURES", bool(measured))
check("every SPEC key has a measuring function",
      not (set(scorer.SPEC) - measured), sorted(set(scorer.SPEC) - measured))
check("no measuring function the validator never lets through",
      not (measured - set(scorer.SPEC)), sorted(measured - set(scorer.SPEC)))
check("the nine kinds are the draft briefs' own, plus edit",
      set(scorer.KINDS) == {"size", "count", "position", "clearance", "wall",
                            "interference", "motion", "present", "visual",
                            "edit"})

raise SystemExit(report(min_checks=37))
