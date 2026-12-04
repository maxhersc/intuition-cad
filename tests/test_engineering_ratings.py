"""Ratings of bought parts in the parts library (ENGINEERING_DATA.md).

No kernel, no model, no network. What is load-bearing:

  * A RATING IS A PARAMETER WITH ITS SOURCE, as every number in the library is,
    in the unit the page prints; N*m is computed from it, never typed.
  * IT SAYS WHAT IT IS: a stall or holding figure is not a torque a motor
    sustains, and a frame has no torque of its own.
"""

import copy
import json

from _harness import check, report, section

import parts_library as pl

LIB = pl.load()

# ═══════════════════════════════════════════════════════════════════════════
section("the servo's and the stepper's figures are the pages' own")
check("the library loads clean", not LIB.problems, LIB.problems[:5])
sg = pl.torque_rating(LIB.entries["towerpro-sg90"])
check("SG90: 1.8 kgf*cm stall at 4.8 V, from two kinds of source",
      (sg["value"], sg["unit"], sg["kind"], sg["at"], sg["status"])
      == (1.8, "kgf*cm", "stall", "4.8 V", "verified"), sg)
check("in N*m by the definition of the kilogram-force", abs(sg["nm"] - 0.1765197) < 1e-6, sg["nm"])
check("both its sources were read the day the figure was entered",
      all(LIB.entries["towerpro-sg90"]["sources"][s]["retrieved"] == "2026-12-04"
          for s in sg["source"]), sg["source"])
st = pl.torque_rating(LIB.entries["pololu-2267"])
check("Pololu 2267: 3.7 kgf*cm holding at 1.68 A, the maker's page only",
      (st["value"], st["kind"], st["at"], st["status"])
      == (3.7, "holding", "1.68 A", "single-source") and abs(st["nm"] - 0.362846) < 1e-6, st)
v = lambda n: LIB.entries["pololu-2267"]["params"][n]["value"]
check("its other figures", (v("rated_voltage"), v("phase_resistance"), v("steps_per_rev"),
                            v("body_side"), v("body_length"), v("shaft_dia"), v("mass_typ"))
      == (2.8, 1.65, 200, 42.3, 38, 5, 285))
check("a NEMA 17 frame has no torque, and says where one motor's is",
      pl.torque_rating(LIB.entries["nema17-42-frame"]) is None
      and "pololu-2267" in LIB.entries["nema17-42-frame"]["notes"])
check("asking for the frame still answers with the frame",
      pl.search(LIB, "nema 17")["status"] == "found"
      and pl.search(LIB, "nema 17")["entry"] == "nema17-42-frame", pl.search(LIB, "nema 17"))
check("and for the motor by its item number with the motor",
      pl.search(LIB, "pololu 2267").get("entry") == "pololu-2267", pl.search(LIB, "pololu 2267"))

# ═══════════════════════════════════════════════════════════════════════════
section("what `part` shows")
text = pl.render_entry(LIB, "towerpro-sg90")
check("the printed figure, N*m, the voltage and what it is not",
      "Rating: stall torque 1.8 kgf*cm = 0.1765 N*m at 4.8 V" in text
      and "not a torque it sustains" in text, text)
check("and the page the number was read from",
      "tp-ratings" in text and "Stall torque: 1.8kg/cm(4.8v)" in text)
check("a part with no rating says nothing of one",
      "Rating:" not in pl.render_entry(LIB, "nema17-42-frame"))

# ═══════════════════════════════════════════════════════════════════════════
section("a rating that breaks a rule is refused with the entry")
base = LIB.entries["towerpro-sg90"]
def broken(change):
    e = copy.deepcopy({k: val for k, val in base.items()})
    change(e)
    return [p for p in pl.validate_entry(e, LIB.sources) if "rating" in p or "stall_torque" in p]

check("the entry as it is", broken(lambda e: None) == [])
check("a rating naming no torque parameter",
      broken(lambda e: e["ratings"]["torque"].__setitem__("param", "listed_length")))
check("a kind that is neither stall nor holding",
      broken(lambda e: e["ratings"]["torque"].__setitem__("kind", "continuous")))
check("an `at` that is no parameter",
      broken(lambda e: e["ratings"]["torque"].__setitem__("at", "six_volts")))
check("a torque with no source",
      broken(lambda e: e["params"]["stall_torque"].pop("source")))
check("a rating that holds a number of its own",
      broken(lambda e: e["ratings"]["torque"].__setitem__("value", 2.5)))

raise SystemExit(report(min_checks=18))
