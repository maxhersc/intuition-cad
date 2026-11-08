"""The power family of the parts library: coin cells, round cells, a 9V, Li-ion cells.

No kernel, no model, no network. Numbers are checked against themselves (a
CRxxyy is xx mm across and yy/10 mm high; AA is wider than AAA...), a few are
pinned as read by hand from the fetched datasheets, and the lookups are driven
by name. Un-entered cells (CR1632) must answer `none`, never a near one.
"""
import copy

from _harness import ROOT, check, report, section  # noqa: F401

import parts_library as pl

LIB = pl.load()
NEW = {"iec-cr2032", "iec-cr2025", "iec-cr2016", "iec-cr1220", "iec-cr2450", "iec-lr44",
       "iec-lr6-aa", "iec-lr03-aaa", "iec-lr14-c", "iec-lr20-d", "iec-6lr61-9v",
       "panasonic-ncr18650b", "molicel-inr21700-p42a", "samsung-inr18650-30q", "lg-inr18650-mj1"}
power = {i for i, e in LIB.entries.items() if e["category"] == "power"}


def v(eid, name):
    return LIB.entries[eid]["params"][name]["value"]


section("the library loads whole, and the power set is exactly these entries")
check("no problems anywhere in the library", LIB.problems == [], LIB.problems)
check("the power entries are exactly the 15 new ids", power == NEW, power ^ NEW)
check("the two cells known only from confidential papers carry no numbers",
      all(LIB.entries[i]["status"] == "proposed" and not LIB.entries[i].get("params")
          for i in ("samsung-inr18650-30q", "lg-inr18650-mj1")))

section("numbers against themselves")
for cell in ("cr2032", "cr2025", "cr2016", "cr1220", "cr2450"):
    eid = f"iec-{cell}"
    digits = cell[2:]
    want_d, want_h = int(digits[:2]) , int(digits[2:]) / 10
    d, h = v(eid, "dia"), v(eid, "height")
    # CR1220 is 12.5 across and CR2450 24.5: the designation truncates a half
    check(f"{cell}: diameter {d} is the designation's {want_d} mm (within 0.5)", 0 <= d - want_d <= 0.5, d)
    check(f"{cell}: height {h} is the designation's {want_h} mm (within 0.1)", abs(h - want_h) <= 0.1, h)
    check(f"{cell}: verified and a plain cylinder of that size",
          LIB.entries[eid]["params"]["dia"]["status"] == "verified"
          and LIB.entries[eid]["body"][0]["z1"] == "height")
check("AA is wider and longer than AAA", v("iec-lr6-aa", "dia") > v("iec-lr03-aaa", "dia")
      and v("iec-lr6-aa", "overall_length") > v("iec-lr03-aaa", "overall_length"))
check("sizes grow AAA < AA < C < D in diameter",
      v("iec-lr03-aaa", "dia") < v("iec-lr6-aa", "dia") < v("iec-lr14-c", "dia") < v("iec-lr20-d", "dia"))
check("a 18650 is about 18 x 65 and a 21700 about 21 x 70",
      18 <= v("panasonic-ncr18650b", "dia") <= 18.6 and 65 <= v("panasonic-ncr18650b", "overall_length") <= 65.5
      and 21 <= v("molicel-inr21700-p42a", "dia") <= 21.8 and 70 <= v("molicel-inr21700-p42a", "overall_length") <= 70.5)
check("a 21700 cell is bigger than an 18650",
      v("molicel-inr21700-p42a", "dia") > v("panasonic-ncr18650b", "dia"))
box = [v("iec-6lr61-9v", n) for n in ("box_height", "box_length", "box_width")]
check("the 9V is taller than wide than thick, and has no solid or interface",
      box[0] > box[1] > box[2] and "body" not in LIB.entries["iec-6lr61-9v"]
      and LIB.entries["iec-6lr61-9v"]["interfaces"] == [])
for eid in sorted(NEW - {"samsung-inr18650-30q", "lg-inr18650-mj1", "iec-6lr61-9v"}):
    e = LIB.entries[eid]
    names = {i["name"]: i["kind"] for i in e["interfaces"]}
    check(f"{eid}: a seat at each end and a shaft along its axis",
          names == {"seat": "seat", "seat_top": "seat", "shaft": "shaft"}, names)
    for k, p in e["params"].items():
        for s in p["source"]:
            if p["status"] == "verified":
                pass
    check(f"{eid}: every verified value cites two kinds from two publishers",
          all(len({LIB.sources[s]["kind"] for s in p["source"]}) == 2
              and len({LIB.sources[s]["publisher"] for s in p["source"]}) == 2
              for p in e["params"].values() if p["status"] == "verified"))
check("a tolerance is never above the value (the values are maxima)",
      all(p["tol"] is None or p["tol"][1] == 0 for i in power - {"samsung-inr18650-30q", "lg-inr18650-mj1"}
          for p in LIB.entries[i]["params"].values()))

section("values read by hand from the fetched pages")
check("CR2032 20.0 x 3.2 (Panasonic Max.)", (v("iec-cr2032", "dia"), v("iec-cr2032", "height")) == (20.0, 3.2))
check("CR2450 24.5 x 5.0", (v("iec-cr2450", "dia"), v("iec-cr2450", "height")) == (24.5, 5.0))
check("CR1220 12.5 x 2.0", (v("iec-cr1220", "dia"), v("iec-cr1220", "height")) == (12.5, 2.0))
check("LR44 11.6 x 5.4 with Energizer's lower limits 11.25 and 4.9",
      (v("iec-lr44", "dia"), v("iec-lr44", "height")) == (11.6, 5.4)
      and abs(11.6 + LIB.entries["iec-lr44"]["params"]["dia"]["tol"][0] - 11.25) < 1e-9
      and abs(5.4 + LIB.entries["iec-lr44"]["params"]["height"]["tol"][0] - 4.9) < 1e-9)
check("AA 14.5 x 50.5, AAA 10.5 x 44.5, C 26.2 x 50.0, D 34.2 x 61.5",
      [(v(i, "dia"), v(i, "overall_length")) for i in ("iec-lr6-aa", "iec-lr03-aaa", "iec-lr14-c", "iec-lr20-d")]
      == [(14.5, 50.5), (10.5, 44.5), (26.2, 50.0), (34.2, 61.5)])
check("9V 48.5 x 26.5 x 17.5", box == [48.5, 26.5, 17.5])
check("NCR18650B max 18.5 x 65.3, 48.5 g; P42A max 21.7 x 70.2, 70 g",
      (v("panasonic-ncr18650b", "dia"), v("panasonic-ncr18650b", "overall_length"), v("panasonic-ncr18650b", "mass_max"),
       v("molicel-inr21700-p42a", "dia"), v("molicel-inr21700-p42a", "overall_length"),
       v("molicel-inr21700-p42a", "mass_max")) == (18.5, 65.3, 48.5, 21.7, 70.2, 70.0))
check("the two Li-ion cells are single-source, not verified",
      all(p["status"] == "single-source" for i in ("panasonic-ncr18650b", "molicel-inr21700-p42a")
          for p in LIB.entries[i]["params"].values()))

section("lookups")
def found(q):
    r = pl.search(LIB, q)
    return r.get("entry") if r["status"] == "found" else (r["status"], r.get("candidates"))

for q, want in [("CR2032", "iec-cr2032"), ("CR2032 coin cell", "iec-cr2032"), ("CR2025 battery", "iec-cr2025"),
                ("CR2016 button cell", "iec-cr2016"), ("CR1220", "iec-cr1220"), ("CR2450 coin cell", "iec-cr2450"),
                ("LR44", "iec-lr44"), ("SR44 button cell", "iec-lr44"), ("AA battery LR6", "iec-lr6-aa"),
                ("AA battery", "iec-lr6-aa"), ("AAA battery", "iec-lr03-aaa"), ("C battery", "iec-lr14-c"),
                ("D cell battery", "iec-lr20-d"), ("9V battery", "iec-6lr61-9v"), ("PP3 battery", "iec-6lr61-9v"),
                ("NCR18650B", "panasonic-ncr18650b"), ("21700 cell", "molicel-inr21700-p42a"),
                ("Samsung 30Q 18650 cell", "samsung-inr18650-30q")]:
    check(f"{q!r} finds {want}", found(q) == want, found(q))
r = pl.search(LIB, "18650 cell")
check("'18650 cell' asks among the three 18650 models",
      r["status"] == "ambiguous" and set(r["candidates"]) ==
      {"panasonic-ncr18650b", "samsung-inr18650-30q", "lg-inr18650-mj1"}, r)
for q in ("CR1632", "CR2477 coin cell", "CR2032 and CR2025x"):
    check(f"{q!r} (not entered) is not matched to a neighbour", pl.search(LIB, q)["status"] == "none", pl.search(LIB, q))
check("the proposed Samsung cell says it has no numbers",
      "NO numbers" in pl.render(LIB, pl.search(LIB, "Samsung 30Q 18650 cell")))

section("breaking a value is caught by the validator")
e = copy.deepcopy(LIB.entries["iec-cr2032"])
e["params"]["dia"]["source"] = ["pwr-panasonic-cr2032"]
check("verified on one source is refused", any("verified needs" in p for p in pl.validate_entry(e, LIB.sources)))

raise SystemExit(report(min_checks=80))
