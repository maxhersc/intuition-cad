"""The bill of materials by what each body IS (PART_KINDS.md, step 4), with no kernel.

The step 9 arm's bill had a servo as 8.53 g of ABS from a density table (a body
of the link that carries it) and, in a second section, 9 g of "servo" from
`electrical.json` that was "NOT added, because it would count the servo twice".
Here the same arm, by kind:

    MAKE      the links, in their material
    BUY       four servos (one line, count 4, the maker's 9 g and where it came
              from) and the screws of every part as ONE line each ("12 x ...")
    assumed   a body nobody gave a kind is read as made and NAMED
    REFERENCE listed apart, in no total

and a component of `electrical.json` that names its `body` is counted once, in
BUY, and left out of the electrical total. Each check was broken on purpose; the
list is in the commit that added it.
"""
import csv
import io

from _harness import check, report, section

import bom
import electrical as el

SG90 = "towerpro-sg90"
SCREW = "iso-4762-m2"
SOURCES = {"tp": {"publisher": "Tower Pro", "url": "https://towerpro.example/sg90", "retrieved": "2026-11-07"},
           "ff": {"publisher": "fasten.it", "url": "https://fasten.it/x", "retrieved": "2026-10-28"}}
LIB = {SG90: {"id": SG90, "name": "TowerPro SG90", "revision": "SG90 rev", "status": "active",
              "params": {"width": {"value": 12.2, "source": ["tp"]}}},
       SCREW: {"id": SCREW, "name": "ISO 4762 M2", "revision": "ISO 4762 (2004)", "status": "active",
               "params": {"density": {"value": 7.85, "status": "single-source", "source": ["ff"]}}}}


def body(name, vol, size, part=None, kind=None, stated=True, library=None, stands=None,
         material=None, drift=None, unresolved=None):
    b = {"name": name, "volume_cm3": vol, "component": part,
         "bounding_box_mm": {"min": [0, 0, 0], "max": list(size)}}
    if kind:
        b["kind"], b["kind_stated"] = kind, stated
    if library:
        b["library"] = {"id": library, "category": "fastener", "kind": "hardware"}
    if material:
        b["material"] = material
    if stands or drift or unresolved:
        b["kind_info"] = {"stands_for": stands}
        if drift:
            b["kind_info"]["shape_drift"] = drift
        if unresolved:
            b["kind_info"]["unresolved"] = unresolved
    return b


def mrow(name, grams, material=None, source=None, why=None, vol=1000.0):
    r = {"name": name, "kind": "body", "mass_g": grams, "volume_mm3": vol}
    if material:
        r["material"] = material
    if source:
        r["source"] = source
    if why:
        r["why_missing"] = why
    return r


DRIFT = {"drifted": True, "text": "Servo is 12.2 x 23 x 29 mm; the library part is 12.2 x 30.3 x 32.3 mm"}
bodies, rows, parts = [], [], []
for i in (1, 2, 3, 4):
    part = f"Link{i}"
    bodies += [body(f"{part}.Bar", 5.0, (80, 12, 8), part, "made", material="PLA"),
               body(f"{part}.Servo", 8.5, (23, 12.2, 29), f"{part}.Servo", "bought",
                    stands=SG90, drift=DRIFT, material="abs")]
    rows += [mrow(f"{part}.Bar", 6.2, "PLA"),
             mrow(f"{part}.Servo", 9.0, "abs", "datasheet: SG90 product page")]
    parts += [{"name": part, "bodies": [f"{part}.Bar"], "design": "parts/link.py"},
              {"name": f"{part}.Servo", "bodies": [f"{part}.Servo"], "design": None}]
SPLIT = {"Hw1": range(1, 6), "Hw2": range(6, 10), "Hw3": range(10, 13)}   # 12 screws, 5 + 4 + 3
for hw, nums in SPLIT.items():
    parts.append({"name": hw, "bodies": [f"Screw{i}" for i in nums], "design": None})
    for i in nums:
        n = f"Screw{i}"
        bodies.append(body(n, 0.06, (3.5, 3.5, 8), hw, "hardware", library=SCREW))
        rows.append(mrow(n, 0.47, "iso-4762-m2 (library)", "parts library iso-4762-m2: fasten.it"))
bodies += [body("Lump", 2.0, (10, 10, 20), None),                       # no kind in its dict at all
           body("Rod", 1.0, (8, 8, 100), None, "stock", material="steel"),
           body("Payload", 12.0, (30, 30, 30), None, "reference", material="steel"),
           body("Clip", 0.2, (5, 5, 5), None, "made", stated=False, material="PLA")]
rows += [mrow("Lump", None, why="it has no material"), mrow("Rod", 7.0, "steel"),
         mrow("Payload", 100.0, "steel"), mrow("Clip", 0.3, "PLA")]
parts += [{"name": "Lump", "bodies": ["Lump"], "design": None}]

b = bom.build(bodies, {"bodies": rows}, parts, LIB.get, SOURCES)
by_name = {ln.name: ln for ln in b.lines}

section("the sections")
check("a line is made, bought, hardware, stock or reference",
      {ln.part_kind for ln in b.lines} == {"made", "bought", "hardware", "stock", "reference"},
      {ln.part_kind for ln in b.lines})
check("MAKE: the four bars are one line, count 4, and the unstated lump and clip are made",
      by_name["Link1.Bar"].count == 4 and by_name["Link1.Bar"].part_kind == "made"
      and {ln.name for ln in b.section("make")} == {"Link1.Bar", "Lump", "Clip"},
      [ln.name for ln in b.section("make")])
servo = by_name["Link1.Servo"]
check("BUY: four servos are ONE line, count 4, bought, mass 9 g each (36 g), with the source it was stated with",
      servo.count == 4 and servo.part_kind == "bought" and servo.mass_g == 9.0
      and servo.mass_total_g == 36.0 and "datasheet: SG90 product page" in servo.mass_source, servo)
check("  ...it is a stand-in for the library's SG90, says so, and the drift is a gap with the numbers",
      servo.kind == "standin" and servo.library_id == SG90 and servo.stands_for == SG90
      and "stands in for library towerpro-sg90, SG90 rev" in servo.library_note
      and any("not the library's shape" in g and "30.3" in g for g in servo.gaps), (servo.library_note, servo.gaps))
check("  ...and needs no material: not a gap for a bought body",
      not any("no material" in g for g in servo.gaps))
screw = by_name["Screw1"]
check("BUY: twelve screws in three parts (5, 4 and 3) are ONE line, count 12, however many parts they sit in",
      screw.count == 12 and screw.part_kind == "hardware" and screw.part == "(several)"
      and len(screw.members) == 12 and screw.mass_total_g == round(0.47 * 12, 4), screw)
check("  ...the library part, its revision and the page its density came from",
      "ISO 4762 (2004)" in screw.library_note and "fasten.it" in screw.mass_source)
check("BUY AND CUT: the rod is stock, in its own section", [ln.name for ln in b.section("cut")] == ["Rod"])
check("REFERENCE: the payload is listed apart", [ln.name for ln in b.section("reference")] == ["Payload"])
check("  ...and is in no total (4 x 6.2 + 36 + 12 x 0.47 + 7 + 0.3, no 100 g payload, the lump missing)",
      abs(b.total_mass_g - (24.8 + 36 + 5.64 + 7 + 0.3)) < 1e-6 and "Payload" not in b.missing, b.total_mass_g)
check("a body with no mass is MISSING and the total INCOMPLETE, as before",
      b.missing == ["Lump"] and not b.complete and "INCOMPLETE" in bom.totals_line(b))

section("what was not stated is named")
check("a body whose dict carries no kind is read as made, and named assumed made",
      b.assumed_made == ["Clip", "Lump"] or b.assumed_made == ["Lump"], b.assumed_made)
check("  ...(the clip said made with kind_stated false; the lump said nothing; both are named)",
      b.assumed_made == ["Clip", "Lump"], b.assumed_made)
check("  ...in the gaps, with what to say",
      any(g.startswith("Kind not stated, so read as MADE: Clip, Lump") and "kind=" in g
          for g in bom.gaps_lines(b)), bom.gaps_lines(b))
check("  ...and on the line itself", any("kind not stated: read as made" in g for g in by_name["Lump"].gaps))
check("a stated kind is not named", "Link1.Servo" not in b.assumed_made and "Screw1" not in b.assumed_made)
check("a library body in an older state (no `kind` key) is read from its library stamp: hardware, stated",
      bom.kind_of({"name": "S", "library": {"id": SCREW, "category": "fastener"}}) == ("hardware", True))
check("  ...and a body with neither is made and not stated", bom.kind_of({"name": "x"}) == ("made", False))

section("the table")
text = bom.md(b, "assemblies/arm.py", "t")
check("the markdown has a section for each kind present, Make before Buy before Buy and cut, "
      "and the reference last",
      text.index("### Make") < text.index("### Buy\n") < text.index("### Buy and cut")
      < text.index("### Reference"), text[:500])
check("  ...the gaps first, and the counts in the header",
      text.index("## Gaps") < text.index("## Lines") and "To make 6 (3 lines), buy 16 (2 lines)" in text
      and "reference 1 (in no total)" in text, text[:300])
check("  ...a stand-in is marked as one, and an assumed kind is marked assumed",
      "towerpro-sg90 (stand-in)" in text and "made (assumed)" in text)
rows_csv = list(csv.reader(io.StringIO(bom.csv_text(b))))
check("the CSV keeps its first fourteen columns and adds part_kind at the end",
      tuple(rows_csv[0][:14]) == bom.CSV_COLUMNS[:14] and rows_csv[0][14] == "part_kind"
      and rows_csv[0][-1] == "part_kind" and len(rows_csv[0]) == 15, rows_csv[0])
check("  ...with each line's kind, and the TOTAL row as wide as the header",
      {r[14] for r in rows_csv[1:-1]} >= {"made", "bought", "hardware", "stock", "made (assumed)"}
      and len(rows_csv[-1]) == 15, [r[14] for r in rows_csv[1:]])
check("kinds_line counts by section",
      bom.kinds_line(b) == "make 6 (3 lines), buy 16 (2 lines), buy and cut 1 (1), reference 1 (in no total)",
      bom.kinds_line(b))

section("a bought body with no mass is missing, never a density")
nomass = bom.build([body("Servo", 8.5, (23, 12.2, 29), None, "bought", material="abs")],
                   {"bodies": [mrow("Servo", None, "abs",
                                    why="a bought part has no mass of its own here")]}, [], LIB.get, SOURCES)
line = nomass.lines[0]
check("its mass is MISSING and the total INCOMPLETE, and it is not marked as a density-table number",
      line.mass_g is None and line.mass_source == "MISSING" and nomass.missing == ["Servo"]
      and nomass.unsourced == [] and not nomass.complete, (line, nomass.unsourced))
check("  ...a bought part with no library entry says it is a stand-in with no maker's number",
      any("no library entry" in g for g in line.gaps), line.gaps)
bare = bom.build([body("Servo", 8.5, (23, 12.2, 29), None, "bought", stands=SG90)],
                 {"bodies": [mrow("Servo", 9.0, source="datasheet: SG90 page")]}, [], LIB.get, SOURCES)
check("a bought body with a stated mass and no material is not asked for a material, and its mass is stated",
      not any("no material" in g for g in bare.lines[0].gaps) and bare.lines[0].mass_source == "datasheet: SG90 page"
      and "No material named" not in " ".join(bom.gaps_lines(bare)), (bare.lines[0].gaps, bom.gaps_lines(bare)))
gone = bom.build([body("Servo", 8.5, (23, 12.2, 29), None, "bought", stands="no-such", unresolved="not in the library")],
                 {"bodies": [mrow("Servo", 9.0, source="datasheet: x")]}, [], lambda i: None, {})
check("a stand-in for a part the library does not have is kept and says so",
      any("not in the library" in g for g in gone.lines[0].gaps)
      and "not in the library" in gone.lines[0].library_note, (gone.lines[0].library_note, gone.lines[0].gaps))

section("only bodies that agree on mass, its source and volume are one line")


def servos(*specs, lib=None):
    """One bought body per (name, grams, source, volume), loose, the same box."""
    return bom.build([body(n, vol, (23, 12.2, 29), None, "bought", stands=lib) for n, _g, _s, vol in specs],
                     {"bodies": [mrow(n, g, source=s) if g is not None else mrow(n, None, why="no mass")
                                 for n, g, s, _v in specs]}, [], LIB.get, SOURCES)


half = servos(("S1", 9.0, "datasheet: p1", 8.5), ("S2", None, None, 8.5))
check("two equal bought boxes, only one given a mass: the other is MISSING and the total INCOMPLETE",
      len(half.lines) == 2 and half.missing == ["S2"] and not half.complete
      and half.total_mass_g == 9.0, (half.total_mass_g, half.missing, [ln.members for ln in half.lines]))
two = servos(("S1", 9.0, "datasheet: p1", 8.5), ("S2", 55.0, "datasheet: p2", 8.5))
check("  ...two different masses are two lines, 9 + 55 g",
      len(two.lines) == 2 and two.total_mass_g == 64.0, [(ln.members, ln.mass_g) for ln in two.lines])
src = servos(("S1", 9.0, "datasheet: p1", 8.5), ("S2", 9.0, "guess: eyeballed", 8.5))
check("  ...the same mass from different sources is two lines, so the guess is seen",
      sorted(ln.mass_source for ln in src.lines) == ["datasheet: p1", "guess: eyeballed"],
      [(ln.members, ln.mass_source) for ln in src.lines])
placed = bom.build([body("A.S", 8.5, (23, 12.2, 29), "A", "bought"), body("B.S", 8.5, (23, 12.2, 29), "B", "bought")],
                   {"bodies": [mrow("A.S", 9.0, source="datasheet: p1"), mrow("B.S", None, why="no mass")]},
                   [{"name": "A", "bodies": ["A.S"], "design": "parts/s.py"},
                    {"name": "B", "bodies": ["B.S"], "design": "parts/s.py"}], LIB.get, SOURCES)
check("  ...and so for two parts of one design: B's is MISSING, not counted as A's",
      placed.missing == ["B.S"] and placed.total_mass_g == 9.0, (placed.total_mass_g, placed.missing))
for label, other in (("volume", ("S2", 9.0, "datasheet: p1", 30.4)),
                     ("source", ("S2", 9.0, "guess: eyeballed", 8.5))):
    got = servos(("S1", 9.0, "datasheet: p1", 8.5), other, lib=SG90)
    check(f"bought bodies naming one library part but differing in {label} stay two lines",
          len(got.lines) == 2 and abs(got.total_volume_cm3 - (8.5 + other[3])) < 1e-9
          and sorted(ln.mass_source for ln in got.lines) == sorted(["datasheet: p1", other[2]]),
          (got.total_volume_cm3, [(ln.members, ln.volume_cm3, ln.mass_source) for ln in got.lines]))
same = servos(("S1", 9.0, "datasheet: p1", 8.5), ("S2", 9.0, "datasheet: p1", 8.5), lib=SG90)
check("  ...and two that agree on all of it are still one line, count 2",
      len(same.lines) == 1 and same.lines[0].count == 2 and same.total_mass_g == 18.0, same.lines)

section("a component that names its body is counted once")
E = el.normalize({"components": {
    "servo1": {"kind": "servo", "part": SG90, "count": 4, "body": "Link1.Servo",
               "mass_g": {"value": 9.0, "source": "datasheet"}, "ratings": {"stall_a": {"value": 0.65, "source": "datasheet"}},
               "seat": {"body": "Link1.Bar", "at": [0, 0, 0]}},
    "psu": {"kind": "regulator", "mass_g": {"value": 30, "source": "guess"}},
    "ghost": {"kind": "sensor", "body": "Nowhere", "mass_g": {"value": 2, "source": "datasheet"}},
    "off": {"kind": "servo", "body": "Link2.Servo", "mass_g": {"value": 20, "source": "datasheet"}}}})
check("the record reads `body`, and a component with none has an empty one",
      E.components["servo1"]["body"] == "Link1.Servo" and E.components["psu"]["body"] == "")
where = {n: {"line": "Link1.Servo (bought)", "mass_g": 9.0} for n in ("Link1.Servo", "Link2.Servo")}
where["Link2.Servo"]["mass_g"] = 9.0
els = {x.id: x for x in el.bom_lines(E, LIB.get, where)}
check("a component with a body is counted in the mechanical line, and says which",
      els["servo1"].counted_as == "Link1.Servo (bought)", els["servo1"])
check("  ...its mass agrees with the body's (9 g), so no gap about it",
      not any("differs" in g or "stated here" in g for g in els["servo1"].gaps), els["servo1"].gaps)
check("a component whose mass differs from its body's says which is counted",
      any("20 g stated here, 9 g for the body Link2.Servo" in g for g in els["off"].gaps), els["off"].gaps)
check("a body the assembly does not have is a gap and the component is counted in the electrical total",
      els["ghost"].counted_as == "" and any("'Nowhere' is not in this assembly" in g for g in els["ghost"].gaps),
      els["ghost"].gaps)
total, missing = el.bom_totals(list(els.values()))
check("the electrical total leaves out the components counted above: 30 (psu, a guess) + 2 (ghost) = 32 g",
      abs(total - 32.0) < 1e-9 and missing == [], (total, missing))
md = "\n".join(el.bom_md(list(els.values())))
check("the section no longer says a servo would be counted twice: it says who is counted where",
      "would count it twice" not in md and "names its `body` is counted once, there" in md
      and "counted in Link1.Servo (bought)" in md, md[:700])
check("no body map given (an older caller): nothing is left out, as before",
      all(not x.counted_as for x in el.bom_lines(E, LIB.get)))
E2 = el.normalize({"components": {
    "pan": {"kind": "servo", "seat": {"body": "PanServo", "at": [0, 0, 0]}},
    "nobody": {"kind": "servo", "seat": {"body": "Nowhere", "at": [0, 0, 0]}}}})
els2 = {x.id: x for x in el.bom_lines(E2, LIB.get, {"PanServo": {"line": "PanServo (bought)", "mass_g": 18.0}})}
check("a component with no mass and no `body` whose seat body is weighed above says so (live 2026-12-04)",
      "PanServo" in els2["pan"].seat_hint and "18 g" in els2["pan"].seat_hint
      and "`body`" in els2["pan"].seat_hint and not els2["pan"].counted_as, els2["pan"].seat_hint)
check("  ...and one seated on a body the assembly lacks says nothing", els2["nobody"].seat_hint == "")
rows_el = el.bom_csv_rows(list(els.values()))
check("the CSV rows are as wide as the header and say where a mass is counted",
      all(len(r) == len(bom.CSV_COLUMNS) for r in rows_el)
      and any("counted in Link1.Servo (bought)" in str(r[12]) for r in rows_el), rows_el[-1])

section("naming a body never drops a sourced mass from every total")


def counted(components, bodies, rows, parts=()):
    """The electrical lines against a bill built from *bodies*, mapped as the server maps them."""
    data = bom.build(bodies, {"bodies": rows}, list(parts), LIB.get, SOURCES)
    rec = el.normalize({"components": components})
    return data, {x.id: x for x in el.bom_lines(rec, LIB.get, bom.counted_bodies(data, list(parts)))}


def comp(body_name, grams=9.0, count=1):
    c = {"kind": "servo", "body": body_name, "count": count}
    if grams is not None:
        c["mass_g"] = {"value": grams, "source": "datasheet"}
    return c


S = [body("S1", 8.5, (23, 12.2, 29), None, "bought"), body("S2", 8.5, (23, 12.2, 29), None, "bought")]
R = [mrow("S1", 9.0, source="datasheet: p1"), mrow("S2", 9.0, source="datasheet: p1")]
_d, got = counted({"servo": comp("S1", count=4)}, S, R)
total, missing = el.bom_totals(list(got.values()))
check("four servos recorded, two bodies in the assembly: the other two stay in the electrical total",
      total == 18.0 and missing == [] and got["servo"].counted_as, (total, got["servo"]))
check("  ...and the component says how many are where",
      any("the other 2 are counted here" in g for g in got["servo"].gaps)
      and "2 of 4 counted in" in "\n".join(el.bom_md(list(got.values()))), got["servo"].gaps)
_d, got = counted({"servo": comp("S1", count=2)}, S, R)
check("  ...two recorded, two bodies: all counted above, none here",
      el.bom_totals(list(got.values())) == (0, []), el.bom_totals(list(got.values())))
_d, got = counted({"a": comp("S1"), "b": comp("S1", grams=20.0)}, S[:1], R[:1])
total, _m = el.bom_totals(list(got.values()))
check("two components naming one body: one is counted there, the other here, and says why",
      total == 20.0 and not got["b"].counted_as
      and any("already counted for component a" in g for g in got["b"].gaps), (total, got["b"].gaps))
_d, got = counted({"a": comp("S1", count=2), "b": comp("S2", grams=20.0)}, S, R)
total, _m = el.bom_totals(list(got.values()))
check("  ...a body another component names is left to it: a's second unit stays here",
      total == 9.0 and got["b"].counted_as and got["a"].counted_as, (total, got["a"].gaps))
LINK = [body("Link", 5.0, (80, 12, 8), "Arm", "made", material="PLA"),
        body("Lid", 1.0, (20, 12, 2), "Arm", "made", material="PLA")]
LR = [mrow("Link", 6.2, "PLA"), mrow("Lid", 1.2, "PLA")]
ARM = [{"name": "Arm", "bodies": ["Link", "Lid"], "design": None}]
_d, got = counted({"a": comp("Arm")}, LINK, LR, ARM)
check("a component naming a part of several bodies is counted here, and says to name one",
      el.bom_totals(list(got.values())) == (9.0, [])
      and any("part of 2 bodies (Link, Lid)" in g for g in got["a"].gaps), got["a"].gaps)
_d, got = counted({"a": comp("Link")}, LINK, LR, ARM)
check("a component naming a made body is counted here too: that line is a thing to make",
      el.bom_totals(list(got.values())) == (9.0, [])
      and any("is made, not bought" in g for g in got["a"].gaps), got["a"].gaps)
_d, got = counted({"a": comp("Payload")}, [body("Payload", 12.0, (30, 30, 30), None, "reference")],
                  [mrow("Payload", 100.0, source="brief: x")])
check("a component naming a reference body is counted here: a reference is in no total",
      el.bom_totals(list(got.values())) == (9.0, [])
      and any("is a reference, which is in no total" in g for g in got["a"].gaps), got["a"].gaps)
d, got = counted({"a": comp("S1")}, S[:1], [mrow("S1", None, why="a bought part has no mass")])
check("a bought body with no mass of its own leaves the component's sourced mass in the total",
      el.bom_totals(list(got.values())) == (9.0, [])
      and any("has no mass in the tables above" in g for g in got["a"].gaps), got["a"].gaps)
_d, got = counted({"a": comp("Srv")}, S[:1], R[:1], [{"name": "Srv", "bodies": ["S1"], "design": None}])
check("a part of ONE bought body is that body: counted above, once",
      got["a"].counted_as and el.bom_totals(list(got.values())) == (0, []), got["a"])
rows_part = el.bom_csv_rows(list(counted({"servo": comp("S1", count=4)}, S, R)[1].values()))
check("the CSV says the same, and its electrical total is the remainder",
      "2 of 4 counted in" in rows_part[0][12] and rows_part[-1][11] == 18.0, rows_part)

raise SystemExit(report(min_checks=55))
