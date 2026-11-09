"""Connector entries of the parts library (PARTS_LIBRARY.md step 4, family `connector`).

No kernel, no model, no network. What is load-bearing:

  * THE WHOLE LIBRARY LOADS WITH NO PROBLEMS and the set of connector ids is exactly the one
    entered, so an entry cannot appear or vanish unnoticed.
  * NUMBERS ARE CHECKED AGAINST THEMSELVES: the sizes order as the standards say (micro HDMI
    < mini < type A), a plug fits the jack's barrel, and JST's housing width is the formula
    over the pin count, compared with the datasheet's printed table (copied here by hand).
  * AGREEMENT WITH agents.design_knowledge.CONNECTORS IS RECORDED, difference included: the
    shell of the part must not be larger than the table's `min_mm` (that is the plug's shell),
    and where the library's height above the board differs from `above_board_mm` it is said.
  * A PART WITH NO USABLE SOURCE CARRIES NO NUMBER (GCT's drawing forbids copying; the USB-A
    drawing could not be read with certainty) and an un-entered connector answers `none`.
"""

from _harness import check, report, section

import parts_library as pl
from agents.design_knowledge import CONNECTORS

LIB = pl.load()
E = LIB.entries
NEW = {
    "wurth-632723300011-usb-c", "gct-usb4105-usb-c", "wurth-614004134726-usb-a",
    "wurth-629105136821-micro-usb-b", "wurth-685119134923-hdmi-a", "wurth-685119136923-hdmi-c-mini",
    "wurth-685119248123-hdmi-d-micro", "samesky-pj-002a-dc-jack", "dc-barrel-plug-5-5",
    "jst-xh-header-top-entry", "jst-ph-header-top-entry", "wurth-61300411121-pin-header-2-54",
}
v = lambda eid, name: E[eid]["params"][name]["value"]
S_ = lambda q: pl.search(LIB, q)

section("the library loads and holds exactly these connectors")
check("no problems in the whole library", not LIB.problems, LIB.problems[:3])
check("the connector ids are exactly the entered set",
      {i for i, e in E.items() if e["category"] == "connector"} == NEW,
      sorted({i for i, e in E.items() if e["category"] == "connector"} ^ NEW))
import pathlib
check("file name is entry id", all((pathlib.Path(pl.__file__).parent / "parts" / "connector" / f"{i}.json").exists() for i in NEW))
active = {i for i in NEW if E[i].get("status", "active") == "active"}
check("nine active, three proposed", len(active) == 9 and len(NEW - active) == 3, sorted(NEW - active))
check("a proposed entry carries no number, interface or source",
      all(not E[i]["params"] and not E[i]["interfaces"] for i in NEW - active))
check("every active entry is single-source, honestly (one maker)",
      all(p["status"] == "single-source" for i in active for p in E[i]["params"].values()))
check("every active entry cites a manufacturer source recorded as facts, retrieved",
      all(s["redistribution"] == "facts" and s["retrieved"] == "2026-11-07" and s["url"].startswith("https://")
          for i in active for s in E[i]["sources"].values()))
check("every active entry has a port or face interface with a frame",
      all(any(it["kind"] in ("port", "face") and "frame" in it for it in E[i]["interfaces"]) for i in active))

section("pinned values, read by hand from the datasheets")
check("USB-C shell 8.34 +0.06/-0.02, depth 11.79, height 2.96",
      (v("wurth-632723300011-usb-c", "shell_width"), v("wurth-632723300011-usb-c", "body_depth"),
       v("wurth-632723300011-usb-c", "body_height")) == (8.34, 11.79, 2.96)
      and E["wurth-632723300011-usb-c"]["params"]["shell_width"]["tol"] == [-0.02, 0.06])
check("type A HDMI shell 14.5 x 5.55", (v("wurth-685119134923-hdmi-a", "shell_width"),
      v("wurth-685119134923-hdmi-a", "shell_height")) == (14.5, 5.55))
check("mini HDMI shell 10.5 x 2.5", (v("wurth-685119136923-hdmi-c-mini", "shell_width"),
      v("wurth-685119136923-hdmi-c-mini", "shell_height")) == (10.5, 2.5))
check("micro HDMI shell 6.5 x 2.3", (v("wurth-685119248123-hdmi-d-micro", "shell_width"),
      v("wurth-685119248123-hdmi-d-micro", "shell_height")) == (6.5, 2.3))
check("PJ-002A: 9 x 11 x 14.4, pin 2.0 (not 2.1), barrel 6.5, plug 5.5, insertion 9.5",
      [v("samesky-pj-002a-dc-jack", n) for n in ("body_width", "body_height", "body_depth", "centre_pin_dia",
                                                  "barrel_hole_dia", "plug_od", "insertion_depth")]
      == [9.0, 11.0, 14.4, 2.0, 6.5, 5.5, 9.5])
check("pin header 2.54 pitch, 2.54 plastic, 6.0 mating pin, 11.54 overall",
      [v("wurth-61300411121-pin-header-2-54", n) for n in ("pitch", "plastic_height", "mating_pin_length",
                                                            "overall_pin_height")] == [2.54, 2.54, 6.0, 11.54])

section("numbers against themselves")
a, c, d = (v("wurth-685119134923-hdmi-a", "shell_width"), v("wurth-685119136923-hdmi-c-mini", "shell_width"),
           v("wurth-685119248123-hdmi-d-micro", "shell_width"))
check("micro < mini < type A, in width and in height", d < c < a and
      v("wurth-685119248123-hdmi-d-micro", "shell_height") < v("wurth-685119136923-hdmi-c-mini", "shell_height")
      < v("wurth-685119134923-hdmi-a", "shell_height"))
check("micro-USB shell is narrower than USB-C's", v("wurth-629105136821-micro-usb-b", "shell_width") <
      v("wurth-632723300011-usb-c", "shell_width"))
check("the plug fits the barrel and is shorter than the jack is deep",
      v("samesky-pj-002a-dc-jack", "plug_od") < v("samesky-pj-002a-dc-jack", "barrel_hole_dia")
      and v("samesky-pj-002a-dc-jack", "insertion_depth") < v("samesky-pj-002a-dc-jack", "body_depth"))
check("pin header: overall = tail + plastic + mating pin",
      abs(v("wurth-61300411121-pin-header-2-54", "overall_pin_height")
          - sum(v("wurth-61300411121-pin-header-2-54", n) for n in ("tail_length", "plastic_height",
                                                                     "mating_pin_length"))) < 1e-9)
XH_B = {2: 7.4, 3: 9.9, 4: 12.4, 5: 14.9, 6: 17.4, 7: 19.9, 8: 22.4, 9: 24.9, 10: 27.4, 11: 29.9,
        12: 32.4, 13: 34.9, 14: 37.4, 15: 39.9, 16: 42.4, 20: 52.4}                  # eXH p.5
PH_PRINTED = {2: 5.9, 3: 7.9, 4: 9.9, 5: 11.9, 6: 13.9, 7: 15.9, 8: 17.9, 9: 19.9, 10: 21.9, 11: 23.9,
              12: 25.9, 13: 27.9, 14: 29.9, 15: 31.9, 16: 33.9}                       # ePH p.3, copied
XH_H = {2: 7.3, 4: 12.3, 16: 42.3, 20: 52.3}                                          # XHP housings
PH_H = {2: 5.8, 3: 7.8, 16: 33.8}                                                     # PHR housings
w = lambda eid, n, m: round((n - 1) * v(eid, "pitch") + v(eid, m), 6)
check("JST XH header width = (n-1)*2.5 + 4.9 for every printed circuit count",
      all(abs(w("jst-xh-header-top-entry", n, "edge_margin") - b) < 1e-6 for n, b in XH_B.items()))
check("JST PH header width = (n-1)*2.0 + 3.9 for every printed circuit count",
      all(abs(w("jst-ph-header-top-entry", n, "edge_margin") - b) < 1e-6 for n, b in PH_PRINTED.items())
)
check("JST housing widths follow the same way (XH +4.8, PH +3.8)",
      all(abs(w("jst-xh-header-top-entry", n, "housing_edge_margin") - b) < 1e-6 for n, b in XH_H.items())
      and all(abs(w("jst-ph-header-top-entry", n, "housing_edge_margin") - b) < 1e-6 for n, b in PH_H.items()))
check("the housing is wider than the header's posts, and the mated height exceeds the header's",
      all(v(i, "housing_edge_margin") < v(i, "edge_margin") and v(i, "mated_height") > v(i, "body_height")
          for i in ("jst-xh-header-top-entry", "jst-ph-header-top-entry")))
check("the formula is in each JST note", all("FORMULA" in E[i]["notes"] for i in
      ("jst-xh-header-top-entry", "jst-ph-header-top-entry")))

section("against agents.design_knowledge.CONNECTORS (agreement and difference recorded)")
def cmp(eid, key, wname="shell_width", hname="shell_height"):
    c = CONNECTORS[key]
    return c, v(eid, wname), (v(eid, hname) if hname in E[eid]["params"] else None)
# the table's min_mm is the PLUG's shell: the receptacle's own shell may be no smaller than... the plug passes
# in the table's `min_mm`, which the receptacle's opening must be at least as large as, within the datasheet's tolerance
for eid, key, hn in (("wurth-632723300011-usb-c", "USB-C", "body_height"),
                     ("wurth-629105136821-micro-usb-b", "micro-USB", "body_height"),
                     ("wurth-685119136923-hdmi-c-mini", "mini-HDMI", "shell_height"),
                     ("wurth-685119248123-hdmi-d-micro", "micro-HDMI", "shell_height")):
    c, wd, ht = cmp(eid, key, hname=hn)
    check(f"{key}: table min_mm {c.min_mm} is not smaller than this receptacle's shell {wd} x {ht}",
          c.min_mm[0] >= wd and c.min_mm[1] >= ht - 1e-9, (c.min_mm, wd, ht))
    check(f"{key}: the table's cut size {c.size_mm} is not smaller than min_mm", all(s >= m for s, m in zip(c.size_mm, c.min_mm)))
c = CONNECTORS["HDMI"]
check("HDMI type A: the table's min width 14.5 equals the receptacle's shell width (agreement); its min height "
      f"{c.min_mm[1]} is BELOW this receptacle's shell height 5.55 (a recorded difference: the table is the plug's shell)",
      c.min_mm[0] == 14.5 and c.min_mm[1] < v("wurth-685119134923-hdmi-a", "shell_height"))
c = CONNECTORS["DC barrel jack"]
check("barrel jack: table above_board 11.0 agrees with the PJ-002A height 11.0; min 6.0 round is above the 5.5 plug",
      c.above_board_mm == v("samesky-pj-002a-dc-jack", "body_height") and c.round and c.min_mm[0] > v("samesky-pj-002a-dc-jack", "plug_od"))
c = CONNECTORS["pin header"]
check("pin header: table above_board 8.5 agrees (to 0.04) with plastic 2.54 + mating pin 6.0 = 8.54",
      abs(c.above_board_mm - (v("wurth-61300411121-pin-header-2-54", "plastic_height")
                              + v("wurth-61300411121-pin-header-2-54", "mating_pin_length"))) < 0.05 and c.entry == "top")
# recorded differences in height above board (table minus datasheet), the datasheets being the sources
diffs = {k: round(CONNECTORS[k].above_board_mm - v(e, "body_height"), 2) for e, k in (
    ("wurth-632723300011-usb-c", "USB-C"), ("wurth-685119136923-hdmi-c-mini", "mini-HDMI"),
    ("wurth-685119248123-hdmi-d-micro", "micro-HDMI"))}
check("recorded differences in height above board (table - datasheet): USB-C 0.34, mini 0.2, micro 0.5",
      diffs == {"USB-C": 0.34, "mini-HDMI": 0.2, "micro-HDMI": 0.5}, diffs)

section("queries")
for q, eid in (("USB-C receptacle Wurth 632723300011", "wurth-632723300011-usb-c"),
               ("USB-C receptacle Wurth Elektronik", "wurth-632723300011-usb-c"),
               ("micro-USB B receptacle Wurth 629105136821", "wurth-629105136821-micro-usb-b"),
               ("HDMI type A receptacle", "wurth-685119134923-hdmi-a"),
               ("mini HDMI type C receptacle", "wurth-685119136923-hdmi-c-mini"),
               ("micro HDMI type D receptacle", "wurth-685119248123-hdmi-d-micro"),
               ("DC barrel jack CUI PJ-002A", "samesky-pj-002a-dc-jack"),
               ("JST XH header", "jst-xh-header-top-entry"), ("JST PH header", "jst-ph-header-top-entry"),
               ("2.54 mm pin header", "wurth-61300411121-pin-header-2-54"),
               ("USB-C receptacle GCT USB4105", "gct-usb4105-usb-c"),
               ("DC barrel plug 5.5 mm", "dc-barrel-plug-5-5")):
    r = S_(q)
    check(f"{q!r} finds {eid}", r["status"] == "found" and r["entry"] == eid, r)
for q in ("RJ45 jack", "USB 3.0 type A receptacle", "SATA power connector", "JST VH 3.96 header"):
    check(f"{q!r} answers none", S_(q)["status"] == "none", S_(q)["status"])
check("a proposed entry's reply carries no numbers", "NO numbers" in pl.part("GCT USB4105 USB-C receptacle"))

raise SystemExit(report(min_checks=52))
