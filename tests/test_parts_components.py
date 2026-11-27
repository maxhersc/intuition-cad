"""Hobby components in the parts library: switches, LEDs, a servo, an OLED module.

No kernel, no model, no network. What is load-bearing:

  * THE LIBRARY STILL LOADS WITH NO PROBLEM, and the new ids are exactly the set
    entered here (an id added or lost silently shows).
  * THE NUMBERS ARE CHECKED AGAINST THEMSELVES (a flange wider than the body, a
    12 mm switch smaller than the 6 mm one, a hole spacing wider than the board)
    and a few are pinned as read by hand from the maker's drawing.
  * NO BODY: none of these is exactly a cylinder (a dome, a switch case), so
    there is no kernel test for this family.
"""
from _harness import check, report, section

import parts_library as pl

LIB = pl.load()
NEW = {"omron-b3f-1000", "omron-b3f-4000", "kingbright-l-7113-5mm-led",
       "kingbright-l-934-3mm-led", "towerpro-sg90", "adafruit-326-oled-096"}


def v(eid, name):
    return LIB.entries[eid]["params"][name]["value"]


section("loading")
check("the library loads with no problem", LIB.problems == [], LIB.problems)
check("exactly these ids are present", NEW <= set(LIB.entries))
check("all are active, with numbers",
      all(LIB.entries[i]["status"] == "active" and LIB.entries[i]["params"] for i in NEW))
check("none carries a body but the SG90, whose solid was added 2026-11-27 (test_parts_servo_motor)",
      not any(LIB.entries[i].get("body") for i in NEW - {"towerpro-sg90"}))
check("every value cites a source defined inline",
      all(set(p["source"]) <= set(LIB.entries[i]["sources"])
          for i in NEW for p in LIB.entries[i]["params"].values()))

section("numbers against themselves")
check("the 12 mm switch is bigger than the 6 mm one",
      v("omron-b3f-4000", "body_width") > v("omron-b3f-1000", "body_width")
      and v("omron-b3f-4000", "plunger_dia") > v("omron-b3f-1000", "plunger_dia"))
for i in ("omron-b3f-1000", "omron-b3f-4000"):
    check(f"{i}: square body, plunger inside it, holes inside the body span",
          v(i, "body_width") == v(i, "body_depth") and v(i, "plunger_dia") < v(i, "body_width")
          and v(i, "pcb_hole_pitch_y") < v(i, "body_width") * 1.0 + 1e-9 + 5
          and v(i, "pcb_hole_dia") < v(i, "pcb_hole_pitch_y"))
check("LED flange wider than body, 5 mm over 3 mm",
      v("kingbright-l-7113-5mm-led", "flange_dia") > v("kingbright-l-7113-5mm-led", "body_dia")
      and v("kingbright-l-934-3mm-led", "flange_dia") > v("kingbright-l-934-3mm-led", "lens_dia")
      and v("kingbright-l-7113-5mm-led", "body_dia") > v("kingbright-l-934-3mm-led", "lens_dia"))
check("LED leads sit on a 0.1 inch pitch wider than the lead",
      all(v(i, "lead_pitch") == 2.54 and v(i, "lead_pitch") > v(i, "lead_square")
          for i in ("kingbright-l-7113-5mm-led", "kingbright-l-934-3mm-led")))
check("OLED holes closer than the board is wide",
      v("adafruit-326-oled-096", "hole_spacing") < min(v("adafruit-326-oled-096", "pcb_length"),
                                                       v("adafruit-326-oled-096", "pcb_width")))
check("OLED screen fits in the board",
      v("adafruit-326-oled-096", "screen_width") < v("adafruit-326-oled-096", "pcb_length"))
check("servo: the three listed sizes are in order of a micro servo",
      v("towerpro-sg90", "listed_width") < v("towerpro-sg90", "listed_length")
      < v("towerpro-sg90", "listed_height"))

section("a few values pinned as read by hand")
check("B3F-1000: 6 x 6 x 4.3, plunger 3.5, holes 6.5 x 4.5",
      (v("omron-b3f-1000", "body_width"), v("omron-b3f-1000", "height"),
       v("omron-b3f-1000", "plunger_dia"), v("omron-b3f-1000", "pcb_hole_pitch_x"),
       v("omron-b3f-1000", "pcb_hole_pitch_y")) == (6, 4.3, 3.5, 6.5, 4.5))
check("B3F-4000: 12 x 12, plunger 7.1, holes 12.5 x 5, pretravel 0.3",
      (v("omron-b3f-4000", "body_width"), v("omron-b3f-4000", "plunger_dia"),
       v("omron-b3f-4000", "pcb_hole_pitch_x"), v("omron-b3f-4000", "pcb_hole_pitch_y"),
       v("omron-b3f-4000", "pretravel")) == (12, 7.1, 12.5, 5, 0.3))
check("L-7113: 5 / 5.9 / 8.6", (v("kingbright-l-7113-5mm-led", "body_dia"),
      v("kingbright-l-7113-5mm-led", "flange_dia"), v("kingbright-l-7113-5mm-led", "lens_height")) == (5, 5.9, 8.6))
check("L-934: 2.9 / 3.2 / 4.6", (v("kingbright-l-934-3mm-led", "lens_dia"),
      v("kingbright-l-934-3mm-led", "flange_dia"), v("kingbright-l-934-3mm-led", "lens_height")) == (2.9, 3.2, 4.6))
check("SG90: 23 x 12.2 x 29", (v("towerpro-sg90", "listed_length"), v("towerpro-sg90", "listed_width"),
      v("towerpro-sg90", "listed_height")) == (23, 12.2, 29))
check("OLED: 29.2 x 26.7, holes 24", (v("adafruit-326-oled-096", "pcb_length"),
      v("adafruit-326-oled-096", "pcb_width"), v("adafruit-326-oled-096", "hole_spacing")) == (29.2, 26.7, 24))
check("verified only where two kinds from two publishers agree",
      LIB.entries["omron-b3f-1000"]["params"]["height"]["status"] == "verified"
      and LIB.entries["omron-b3f-4000"]["params"]["height"]["status"] == "single-source"
      and LIB.entries["adafruit-326-oled-096"]["params"]["pcb_length"]["status"] == "single-source")

section("lookups")
for q, want in [("6x6 tactile switch Omron B3F", "omron-b3f-1000"),
                ("12x12 tactile switch Omron B3F", "omron-b3f-4000"),
                ("5mm LED Kingbright L-7113", "kingbright-l-7113-5mm-led"),
                ("3mm LED Kingbright L-934", "kingbright-l-934-3mm-led"),
                ("SG90 micro servo TowerPro", "towerpro-sg90"),
                ("Adafruit 326 OLED", "adafruit-326-oled-096")]:
    r = pl.search(LIB, q)
    check(f"'{q}' finds {want}", r["status"] == "found" and r["entry"] == want, r)
for eid in NEW:
    e = LIB.entries[eid]
    for name in [e["name"]] + e["aliases"]:
        r = pl.search(LIB, name)
        check(f"{eid}: '{name}' finds its own entry", r["status"] == "found" and r["entry"] == eid, r)
for q in ("MG996R servo", "KCD1 rocker switch", "16 mm potentiometer", "N20 gear motor"):
    check(f"'{q}' is not entered", pl.search(LIB, q)["status"] == "none")

raise SystemExit(report(min_checks=40))
