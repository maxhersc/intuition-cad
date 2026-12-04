"""Sourced material properties (ENGINEERING_DATA.md): the table and its loader.

No kernel, no model, no network. What is load-bearing:

  * EVERY VALUE CITES A PAGE THAT WAS READ, under the parts library's source
    rules; an entry that breaks one is not loaded.
  * THE FIGURES ARE THE PAGES'. The ones a check takes are pinned here as they
    were read, so an edit to a data file is a decision somebody sees.
  * A FAMILY WORD PICKS NOTHING: "PLA" is not Prusa's PLA.
"""

import copy
import json
import tempfile
from pathlib import Path

from _harness import check, report, section

import engineering_data as ed

found, problems = ed.materials()

# ═══════════════════════════════════════════════════════════════════════════
section("the table loads, and every value has a source that may be cited")
check("no problem in any file", not problems, problems)
IDS = {"prusament-pla", "prusament-petg", "prusament-asa", "prusament-pa11-cf",
       "ultimaker-abs", "al-6061-t6", "s275jr"}
check("the first slice's seven materials", set(found) == IDS, sorted(found))
readings = [(e, p, r) for e in found.values() for p, b in e["properties"].items()
            for r in b["readings"]]
check("every reading cites a source of its own entry with an address and a day",
      all(r["source"] and all(e["sources"][s]["url"].startswith("https://")
                              and e["sources"][s]["retrieved"] for s in r["source"])
          for e, p, r in readings), len(readings))
check("every source may be cited", all(s["redistribution"] in ("facts", "permitted")
                                       for e in found.values() for s in e["sources"].values()))
check("every entry says what no page states",
      all(e.get("not_stated") for e in found.values()))

# ═══════════════════════════════════════════════════════════════════════════
section("the figures a check takes are the pages' own")
def took(eid, prop, name=None):
    r = ed.reading(found[eid], prop, name)
    return None if r is None else r["value"]

TAKEN = {  # id: (density, E, Poisson, yield)
    "prusament-pla": (1.24, 2.3, None, 17), "prusament-petg": (1.27, 1.5, None, 18),
    "prusament-asa": (1.07, 1.6, None, 11), "prusament-pa11-cf": (1.11, 2.5, None, 20),
    "ultimaker-abs": (1.10, 1.6815, None, 39.0), "al-6061-t6": (2.70, 68.3, 0.33, 240),
    "s275jr": (7.85, 210, 0.30, 275),
}
for eid, want in TAKEN.items():
    got = tuple(took(eid, p) for p in ("density_g_cm3", "E_gpa", "poisson", "yield_mpa"))
    check(f"{eid}: density, E, Poisson, yield", got == want, got)
check("PLA in the layer plane: 51 flat, 59 on edge, 57 as filament",
      (took("prusament-pla", "yield_mpa", "printed-horizontal"),
       took("prusament-pla", "yield_mpa", "printed-vertical-xz"),
       took("prusament-pla", "yield_mpa", "filament")) == (51, 59, 57))
check("PETG, ASA and PA11-CF in the layer plane",
      (took("prusament-petg", "yield_mpa", "printed-horizontal"),
       took("prusament-asa", "yield_mpa", "printed-horizontal"),
       took("prusament-pa11-cf", "yield_mpa", "printed-horizontal")) == (47, 42, 42))
check("S275JR's thicker bands are kept as readings of their own",
      [took("s275jr", "yield_mpa", f"min-{b}mm") for b in ("17-to-40", "41-to-63", "64-to-80")]
      == [265, 255, 245])
check("a printed entry names the in-plane reading beside the one a check takes",
      all(found[i]["properties"]["yield_mpa"]["in_plane"] == "printed-horizontal"
          and found[i]["properties"]["yield_mpa"]["use"] == "across-layers"
          for i in ("prusament-pla", "prusament-petg", "prusament-asa", "prusament-pa11-cf")))
check("ABS's sheet has no across-layers figure, so none is made up",
      ed.reading(found["ultimaker-abs"], "yield_mpa", "across-layers") is None
      and "in_plane" not in found["ultimaker-abs"]["properties"]["yield_mpa"])
check("no printed polymer has a Poisson's ratio",
      all(took(i, "poisson") is None for i in IDS - {"al-6061-t6", "s275jr"}))
check("two kinds of source from two publishers is verified, one is not",
      ed.status(found["al-6061-t6"], ed.reading(found["al-6061-t6"], "density_g_cm3")) == "verified"
      and ed.status(found["al-6061-t6"], ed.reading(found["al-6061-t6"], "E_gpa")) == "single-source"
      and ed.status(found["s275jr"], ed.reading(found["s275jr"], "E_gpa")) == "verified"
      and ed.status(found["s275jr"], ed.reading(found["s275jr"], "yield_mpa")) == "single-source")

# ═══════════════════════════════════════════════════════════════════════════
section("a name resolves; a family word picks nothing")
check("an id", ed.find("al-6061-t6")[0]["id"] == "al-6061-t6")
check("an alias, whatever its case and punctuation",
      ed.find("Aluminium 6061 T6")[0]["id"] == "al-6061-t6"
      and ed.find("PRUSAMENT PLA")[0]["id"] == "prusament-pla")
for word, ids in (("PLA", ["prusament-pla"]), ("nylon", ["prusament-pa11-cf"]),
                  ("mild steel", ["s275jr"]), ("6061", ["al-6061-t6"]),
                  ("ABS", ["ultimaker-abs"])):
    entry, family = ed.find(word)
    check(f"{word!r} resolves to nothing and names its sheets", entry is None and family == ids,
          (entry and entry["id"], family))
check("an unknown word is neither", ed.find("unobtainium") == (None, []))
check("an empty one too", ed.find("") == (None, []))
check("`part`'s answer to a family word names the ids and gives no number",
      "family word picks none" in ed.lookup("pla") and "prusament-pla" in ed.lookup("pla")
      and "MPa" not in ed.lookup("pla"))
check("and None for words that name no material", ed.lookup("M3 screw") is None)
text = ed.lookup("prusament-petg")
check("a material's answer: the readings, which one a check takes, what is not stated, the page",
      "across-layers: 18" in text and "<- a check takes this" in text
      and "Not stated by any page read: Poisson's ratio" in text
      and "PETG_Prusament_TDS_2021_10_EN.pdf" in text and "read 2026-12-04" in text, text)
check("a value's source reads as the checks take one",
      ed.source_text(found["s275jr"], ["ovako-s275jr"]).startswith(
          "datasheet: ovako-s275jr, Ovako (manufacturer-catalogue), read 2026-12-04"))

# ═══════════════════════════════════════════════════════════════════════════
section("an entry that breaks a rule is not loaded")
base = json.loads((ed.ROOT / "materials" / "s275jr.json").read_text())
def broken(change):
    e = copy.deepcopy(base)
    change(e)
    return ed.validate_material(e)

check("the entry as it is, is good", ed.validate_material(base) == [])
check("a value with no source", broken(lambda e: e["properties"]["E_gpa"]["readings"][0].pop("source")))
check("a source whose terms are unstated",
      broken(lambda e: e["sources"]["ovako-s275jr"].__setitem__("redistribution", "unstated")))
check("a source with no retrieval day",
      broken(lambda e: e["sources"]["ovako-s275jr"].pop("retrieved")))
check("a `use` that names no reading",
      broken(lambda e: e["properties"]["yield_mpa"].__setitem__("use", "typical")))
check("a Poisson's ratio of 0.5",
      broken(lambda e: e["properties"]["poisson"]["readings"][0].__setitem__("value", 0.5)))
check("a property nobody defined",
      broken(lambda e: e["properties"].__setitem__("fatigue_mpa", {"use": "a", "readings": []})))
with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp) / "materials"
    folder.mkdir()
    (folder / "other-name.json").write_text(json.dumps(base))
    (folder / "torn.json").write_text("{")
    got, wrong = ed.materials(Path(tmp))
    check("a file under another id and a torn file are left out and said",
          got == {} and len(wrong) == 2, wrong)

# ═══════════════════════════════════════════════════════════════════════════
section("a release carries the table")
import sys
sys.path.insert(0, str(ed.ROOT.parent / "tools"))
import stage_bundle
check("`data/` is copied into the app bundle", "data" in stage_bundle.PACKAGES)

raise SystemExit(report(min_checks=40))
