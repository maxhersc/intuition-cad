"""The five baseline acceptance sheets (MAX-38): what `BASELINE_BRIEFS.md` says
they are, and how a blank is reported.

No FreeCAD and no model here. The sheets are written before any run, and the
rule for a blank is the project's D0 rule: a check that could not run is
reported as that, never as a pass and never as a fail. So three things are
pinned, and each was broken on purpose (the mutation is named beside it):

* every sheet loads through the REAL scorer (`scorer.load_sheet`, which also
  applies the 4-8 item rule), is named for the brief id `baseline_run` runs,
  and has ONE item per row of its brief's table in the note, scored as that
  row's `Scored as` column says;
* the blocked items are exactly the three the note's section 12 lists, each
  with a reason, so an item cannot go blank by accident and an unblocking is
  a decision somebody made;
* a blocked item is sent to no measurer, is reported `could_not_measure` with
  its reason, can never be counted as a pass, and stops its sheet passing; a
  blocked item may miss the value it is blocked for, an unblocked one may not.

The measuring itself is `test_benchmark_scorer`'s and `test_kernel_*`'s.
"""
import copy
import re

from _harness import ROOT, check, report, section

import baseline_run
from benchmark import scorer

SHEETS = ROOT / "benchmark" / "sheets"
NOTE = (ROOT / "docs" / "design" / "BASELINE_BRIEFS.md").read_text(encoding="utf-8")

#: brief id -> (heading of its section in the note, items it must have)
BRIEFS = {
    "vase": ("## 2. Brief 1", 5),
    "iphone16-case": ("## 3. Brief 2", 7),
    "pi5-case": ("## 4. Brief 3", 7),
    "hinged-box": ("## 5. Brief 4", 8),
    "shelf-bracket": ("## 6. Brief 5", 8),
}
#: The only items that may be blocked, and which sheet they are on.
BLOCKED = {"iphone16-case": {"speakers"},
           "pi5-case": {"edge-ports", "ventilation"}}


def load(brief):
    return scorer.load_sheet(SHEETS / f"{brief}.json")


def table_rows(heading):
    """The numbered rows of the acceptance table under *heading* in the note:
    (number, kind, scored-as cell)."""
    start = NOTE.index(heading)
    end = NOTE.find("\n## ", start + 1)
    rows = []
    for line in NOTE[start:end].splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 5 and cells[0].isdigit():
            rows.append((int(cells[0]), cells[1], cells[4]))
    return rows


def key_of(cell):
    m = re.search(r"`([a-z]+)/([a-z_]+)`", cell)
    return f"{m.group(1)}/{m.group(2)}" if m else None


# ═════════════════════════════════════════════════════════════════════════════
section("The five sheets load through the real scorer")

check("the runner runs exactly these five briefs",
      set(baseline_run.BRIEFS) == set(BRIEFS), sorted(baseline_run.BRIEFS))
sheets = {}
for brief in BRIEFS:
    path = SHEETS / f"{brief}.json"
    check(f"{brief}: the sheet file exists, named for the runner's brief id",
          path.exists(), str(path))
    try:
        sheets[brief] = load(brief)
        loaded = True
    except (OSError, scorer.SheetError) as exc:
        loaded, why = False, str(exc)
    check(f"{brief}: it loads and validates (4-8 items)", loaded,
          "" if loaded else why)
    if loaded:
        check(f"{brief}: its 'brief' field is the brief id",
              sheets[brief]["brief"] == brief, sheets[brief]["brief"])
        check(f"{brief}: it is a new-part sheet",
              sheets[brief].get("kind", "new") == "new")

check("all five loaded", len(sheets) == 5, sorted(sheets))

# ═════════════════════════════════════════════════════════════════════════════
section("One item per row of the note's table, scored as the row says")

for brief, (heading, want) in BRIEFS.items():
    sheet = sheets.get(brief)
    rows = table_rows(heading)
    check(f"{brief}: the note's table has {want} rows", len(rows) == want,
          f"{len(rows)} rows")
    if not sheet:
        continue
    items = sheet["items"]
    check(f"{brief}: the sheet has one item per row", len(items) == len(rows),
          f"{len(items)} items, {len(rows)} rows")
    for (n, _kind, scored), item in zip(rows, items):
        got = ("visual" if item["kind"] == "visual"
               else f"{item['kind']}/{item['of']}")
        want_key = key_of(scored) or "visual"
        check(f"{brief} item {n} ({item['id']}) is scored as {want_key}",
              got == want_key, f"the sheet has {got}")

# ═════════════════════════════════════════════════════════════════════════════
section("Only the three undecided items are blocked, each with a reason")

for brief, sheet in sheets.items():
    blocked = {i["id"] for i in sheet["items"] if "blocked" in i}
    check(f"{brief}: blocked items are {sorted(BLOCKED.get(brief, set()))}",
          blocked == BLOCKED.get(brief, set()), sorted(blocked))
    for i in sheet["items"]:
        if "blocked" in i:
            check(f"{brief}/{i['id']}: the reason is a sentence",
                  isinstance(i["blocked"], str) and len(i["blocked"]) > 60,
                  i["blocked"])
    visual = [i for i in sheet["items"] if i["kind"] == "visual"]
    check(f"{brief}: one visual item, never blocked",
          len(visual) == 1 and "blocked" not in visual[0])

# ═════════════════════════════════════════════════════════════════════════════
section("The numbers that were filled agree with the note's second read")

phone = sheets["iphone16-case"]
ref = phone["refs"]["phone"]
check("the phone reference is Apple's 147.6 x 71.6 x 7.80 with a 12 mm corner",
      ref["box_mm"] == [147.6, 71.6, 7.8] and ref["corner_radius_mm"] == 12)
ports = {p["name"]: p for item in phone["items"] if item["kind"] == "position"
         and "ports" in item for p in item["ports"]}
check("lens pair centre is the midpoint of the two lenses in the phone frame",
      abs(ports["lens pair"]["at_mm"][0] - (134.02 + 116.30) / 2) < 0.005
      and ports["lens pair"]["at_mm"][1] == 58.01)
check("the lens pair opening is the two Ø16 rings plus 0.5 mm all round",
      ports["lens pair"]["admits_mm"] == [34.7, 17.0])
check("flash and lenses are in the phone frame: x = 147.64 - down, y = 71.63 - across",
      ports["flash"]["at_mm"][:2] == [round(147.64 - 22.48, 2),
                                      round(71.63 - 30.01, 2)])
check("the USB-C port is at 35.81 along the bottom edge, mid-thickness",
      ports["USB-C"]["at_mm"] == [0, 35.81, 3.91]
      and ports["USB-C"]["admits_mm"] == [12.45, 6.60])
buttons = {n: p["at_mm"][0] for n, p in ports.items()
           if n in ("Action", "volume +", "volume -", "side (power)",
                    "Camera Control")}
check("every button is 147.64 minus its distance from the top edge",
      buttons == {"Action": round(147.64 - 34.08, 2),
                  "volume +": round(147.64 - 48.23, 2),
                  "volume -": round(147.64 - 62.43, 2),
                  "side (power)": round(147.64 - 55.33, 2),
                  "Camera Control": round(147.64 - 96.23, 2)}, buttons)

pi = sheets["pi5-case"]
holes = [[3.5, 3.5], [61.5, 3.5], [3.5, 52.5], [61.5, 52.5]]
check("the Pi's registration holes are the four the two readers agree on",
      pi["refs"]["board"]["register"]["holes_at_mm"] == holes)
check("the Pi's board is 85 x 56",
      pi["refs"]["board"]["box_mm"][:2] == [85, 56])
by_id = {i["id"]: i for i in pi["items"]}
check("the standoff item uses the same four holes",
      by_id["standoffs"]["at_mm"] == holes)

# ═════════════════════════════════════════════════════════════════════════════
section("A blocked item is could-not-run, never a pass")

#: What a measurer that passes everything it is given would say. It records
#: the ids it was sent, which is how a blocked item is shown to be unsent.
sent = []


def fake_measure(jobs, **_):
    sent.append([i["id"] for j in jobs for i in j["sheet"]["items"]])
    return [[{"id": i["id"], "kind": i["kind"], "of": i["of"], "says": i["says"],
              "result": "pass", "measured": {}} for i in j["sheet"]["items"]]
            for j in jobs]


real_measure = scorer.measure
scorer.measure = fake_measure
try:
    scored = scorer.score_many([(pi, "part.step", None)])[0]
    sent_for_blocked = [i for job in sent for i in job]
    without = copy.deepcopy(pi)
    without["items"] = [i for i in without["items"] if "blocked" not in i]
    sent.clear()
    clean = scorer.score_many([(without, "part.step", None)])[0]
finally:
    scorer.measure = real_measure

results = {r["id"]: r for r in scored["items"]}
check("the Pi sheet's eight items are all reported, in order",
      [r["id"] for r in scored["items"]] == [i["id"] for i in pi["items"]])
for name in sorted(BLOCKED["pi5-case"]):
    r = results[name]
    check(f"{name}: reported could_not_measure", r["result"] == "could_not_measure",
          r["result"])
    check(f"{name}: the reason is carried and says it is blocked",
          r["why"].startswith("blocked, not measured: ") and len(r["why"]) > 80)
check("a blocked item was never sent to the measurer",
      sent_for_blocked and not ({"edge-ports", "ventilation"}
                                & set(sent_for_blocked)), sent_for_blocked)
check("the unblocked ones were, and passed",
      all(results[n]["result"] == "pass"
          for n in ("standoffs", "screw-holes", "board-fits", "lid-seats")))
check("four items pass, of six counted, and two could not be measured",
      (scored["passed"], scored["measured_items"], scored["could_not_measure"])
      == (4, 6, 2), (scored["passed"], scored["measured_items"],
                         scored["could_not_measure"]))
check("with two blocked items the sheet does not pass", scored["pass"] is False)
check("the visual item stays for a person",
      results["looks-right"]["result"] == "for_a_person")
check("the same sheet without the blocked items passes under the same measurer",
      clean["pass"] is True and clean["could_not_measure"] == 0)
check("so the blocks alone stopped it", scored["pass"] != clean["pass"])
blank = copy.deepcopy(pi)
item_ = next(i for i in blank["items"] if i["id"] == "edge-ports")
item_.pop("blocked")
try:
    scorer.score_many([(blank, "part.step", None)])
    refused = False
except scorer.SheetError:
    refused = True
check("unblocking an item without giving it its value is refused, not scored",
      refused)
check("the report line names the item as not measured",
      "N/M " in scorer.format_result(scored))

# ═════════════════════════════════════════════════════════════════════════════
section("What the validator now allows and still refuses")


#: The Pi sheet's wall item, taken out on 2026-12-04 (the brief states no wall,
#: BENCHMARK_SPECS.md); kept here as an item with one number to block.
WALL = {"id": "wall", "says": "no wall thinner than 1.6 mm",
        "kind": "wall", "of": "min", "body": "all", "min_mm": 1.6}


def problems(change):
    s = copy.deepcopy(pi)
    s["items"].insert(-1, dict(WALL))
    change(s)
    return scorer.validate(s)


def item(s, name):
    return next(i for i in s["items"] if i["id"] == name)


p = problems(lambda s: item(s, "edge-ports").pop("blocked"))
check("without 'blocked', the same item is refused for its missing ports",
      any("needs 'ports'" in x for x in p), p)
p = problems(lambda s: item(s, "edge-ports").update(blocked=""))
check("an empty reason is refused", any("must say why" in x for x in p), p)
p = problems(lambda s: item(s, "edge-ports").update(blocked=True))
check("a reason that is not words is refused",
      any("must say why" in x for x in p), p)
p = problems(lambda s: item(s, "wall").update(blocked="no reason needed?"))
check("a blocked item that has all its values is also fine",
      p == [], p)
p = problems(lambda s: (item(s, "wall").update(blocked="blank value"),
                        item(s, "wall").pop("min_mm")))
check("a blocked item may miss the value it is blocked for", p == [], p)
p = problems(lambda s: item(s, "wall").pop("min_mm"))
check("an unblocked item may not", any("needs 'min_mm'" in x for x in p), p)
p = problems(lambda s: item(s, "wall").update(blocked="x" * 70, min_mm="1.6"))
check("a blocked item's present values are still type-checked",
      any("min_mm must be a number" in x for x in p), p)
p = problems(lambda s: item(s, "looks-right").update(blocked="x" * 70))
check("a visual item cannot be blocked",
      any("cannot be blocked" in x for x in p), p)
p = problems(lambda s: item(s, "ventilation").update(blocking="typo"))
check("a misspelt 'blocked' is an unknown field, not a silent pass",
      any("unknown fields" in x and "blocking" in x for x in p), p)

raise SystemExit(report(min_checks=100))
