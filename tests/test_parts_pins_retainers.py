"""Dowel pins, slotted spring pins, circlips and E-clips in the parts library (MAX-22, step 4).

No kernel, no model, no network. The family: ISO 8734 (hardened) and ISO 2338
(unhardened) parallel pins, 2 to 10 mm; ISO 8752 slotted spring pins, 1 to 10 mm;
DIN 471 external and DIN 472 internal retaining rings; DIN 6799 E-clips.

What is held:

  * THE LIBRARY STILL LOADS WHOLE with the family in it, and the family's ids are
    exactly the set below (a file added or lost shows here).
  * THE NUMBERS ARE CHECKED AGAINST THEMSELVES: a groove under the shaft it is cut
    in (471) and over the bore (472), a spring pin larger before mounting than its
    hole, a wall that cannot be thicker than the pin's radius, thickness and groove
    width rising with size, the E-clip shaft ranges overlapping from one size to
    the next. A transcription slip shows as arithmetic that cannot be true.
  * A FEW NUMBERS READ OFF THE FETCHED PAGES BY HAND are pinned, to catch an edit.
  * HONEST STATUS: only the spring pins have two kinds of source (the ISO preview
    and a catalogue), so only they are `verified`; the rings and clips rest on
    manufacturer catalogues and say `single-source`.
  * QUERIES: representative ones are found, and an un-entered neighbour size
    answers none.
"""

import json

from _harness import check, report, section

import parts_library as pl

LIB = pl.load()
E = LIB.entries

# ═══════════════════════════════════════════════════════════════════════════
section("the library loads whole, with exactly this family's ids")
check("it loads with no problem", not LIB.problems, LIB.problems[:3])
DOWEL = [2, 3, 4, 5, 6, 8, 10]
SPRING = ["1", "1.5", "2", "2.5", "3", "3.5", "4", "4.5", "5", "6", "8", "10"]
IDS = ({f"iso-8734-d{d}" for d in DOWEL} | {f"iso-2338-d{d}" for d in DOWEL}
       | {f"iso-8752-d{d}" for d in SPRING}
       | {f"din-471-d{d}" for d in range(3, 21)} | {f"din-472-d{d}" for d in range(8, 21)}
       | {f"din-6799-g{g}" for g in ("0.8", "1.2", "1.5", "1.9", "2.3", "3.2", "4", "5", "6", "7", "8",
                                      "9", "10", "12", "15", "19", "24", "30")})
FAMILY = {i for i in E if i.startswith(("iso-8734-", "iso-2338-", "iso-8752-", "din-471-", "din-472-", "din-6799-"))}
check("the family is exactly the 7 + 7 dowel pins, 12 spring pins, 18 + 13 circlips and 18 E-clips",
      FAMILY == IDS and len(IDS) == 75, sorted(FAMILY ^ IDS))
check("every one is an active fastener", all(E[i]["category"] == "fastener" and E[i]["status"] == "active" for i in IDS))
check("every file is named for its entry id",
      all(json.loads((pl.ROOT / "fastener" / f"{i}.json").read_text())["id"] == i for i in IDS))
check("sources are inline in the entries: this family added nothing to the shared table",
      not any(s in json.loads((pl.ROOT / pl.SOURCES_FILE).read_text()) for s in
              ("iso8734", "iso2338", "iso8752", "westfield-din471", "maedler-din471")))
used = {s for i in IDS for p in E[i]["params"].values() for s in (p.get("source") or []) + (p.get("tol_source") or [])}
check("every source the family cites is in the entry that cites it, as facts, read 2026-11-07 over https",
      all(s in E[i]["sources"] for i in IDS for p in E[i]["params"].values() for s in (p.get("source") or [])
          + (p.get("tol_source") or []))
      and all(LIB.sources[s]["redistribution"] == "facts" and LIB.sources[s]["retrieved"] == "2026-11-07"
              and LIB.sources[s]["url"].startswith("https://") for s in used),
      sorted(used))
check("none of the sources is engineersedge, whose terms forbid copying",
      not any("engineersedge" in LIB.sources[s]["url"] for s in used))

P = lambda eid, name: E[eid]["params"][name]["value"]

# ═══════════════════════════════════════════════════════════════════════════
section("pinned by hand from the fetched pages")
pinned = {
    ("iso-8734-d3", "chamfer"): 0.5, ("iso-8734-d6", "chamfer"): 1.2, ("iso-8734-d10", "chamfer"): 2.0,
    ("iso-2338-d4", "chamfer"): 0.63, ("iso-2338-d8", "chamfer"): 1.6,
    ("iso-8752-d3", "dia_before_max"): 3.5, ("iso-8752-d3", "dia_before_min"): 3.3, ("iso-8752-d3", "wall"): 0.6,
    ("iso-8752-d10", "dia_before_max"): 10.8, ("iso-8752-d10", "wall"): 2.0,
    ("iso-8752-d3.5", "wall"): 0.75, ("iso-8752-d6", "chamfer_max"): 1.4,
    ("din-471-d8", "groove_dia"): 7.6, ("din-471-d8", "ring_thickness"): 0.8, ("din-471-d8", "groove_width"): 0.9,
    ("din-471-d20", "groove_dia"): 19.0, ("din-471-d20", "ring_thickness"): 1.2, ("din-471-d20", "groove_width"): 1.3,
    ("din-471-d10", "groove_dia"): 9.6, ("din-471-d10", "ring_free_dia"): 9.3,
    ("din-472-d8", "groove_dia"): 8.4, ("din-472-d8", "groove_width"): 0.9,
    ("din-472-d20", "groove_dia"): 21.0, ("din-472-d20", "ring_thickness"): 1.0, ("din-472-d20", "groove_width"): 1.1,
    ("din-472-d12", "ring_free_dia"): 13.0,
    ("din-6799-g5", "shaft_dia_min"): 6.0, ("din-6799-g5", "shaft_dia_max"): 8.0, ("din-6799-g5", "ring_thickness"): 0.7,
    ("din-6799-g7", "ring_thickness"): 0.9, ("din-6799-g19", "shaft_dia_min"): 20.0, ("din-6799-g19", "shaft_dia_max"): 31.0,
    ("din-6799-g19", "ring_thickness"): 1.75, ("din-6799-g30", "ring_outer_dia_seated"): 52.6,
}
for (eid, name), want in pinned.items():
    check(f"{eid}.{name} is {want}", P(eid, name) == want, P(eid, name))
check("the dowel pins' m6 deviations: +0.002/+0.008 up to 3 mm, +0.004/+0.012 over 3 to 6, +0.006/+0.015 over 6 to 10",
      E["iso-8734-d3"]["params"]["dia"]["tol"] == [0.002, 0.008] and E["iso-8734-d6"]["params"]["dia"]["tol"] == [0.004, 0.012]
      and E["iso-2338-d10"]["params"]["dia"]["tol"] == [0.006, 0.015] and E["iso-2338-d2"]["params"]["dia"]["tol"] == [0.002, 0.008])

# ═══════════════════════════════════════════════════════════════════════════
section("the numbers are consistent with themselves")
for std in ("8734", "2338"):
    cs = [P(f"iso-{std}-d{d}", "chamfer") for d in DOWEL]
    check(f"ISO {std}: the nominal diameter is the number in the id, the chamfer rises with it and stays under the radius",
          all(P(f"iso-{std}-d{d}", "dia") == d for d in DOWEL) and cs == sorted(cs) and len(set(cs)) == len(cs)
          and all(P(f"iso-{std}-d{d}", "chamfer") < d / 2 for d in DOWEL), cs)
    check(f"ISO {std}: every m6 deviation is positive with the lower under the upper (a shaft fit, tighter than the hole)",
          all(0 < E[f"iso-{std}-d{d}"]["params"]["dia"]["tol"][0] < E[f"iso-{std}-d{d}"]["params"]["dia"]["tol"][1] for d in DOWEL))
check("the two ISO tables agree where they overlap (this family's sizes carry the same chamfer)",
      all(P(f"iso-8734-d{d}", "chamfer") == P(f"iso-2338-d{d}", "chamfer") for d in DOWEL))
for d in DOWEL:
    e = E[f"iso-8734-d{d}"]
    check(f"ISO 8734 {d}: a pin is a plain cylinder of length `length` with a seat and a shaft the pin's own diameter",
          e["body"] == [{"op": "add", "shape": "cylinder", "dia": "dia", "z0": 0, "z1": "length"}]
          and pl.uses_length(e) and {i["kind"] for i in e["interfaces"]} == {"seat", "shaft"})

prev = None
for n in SPRING:
    eid = f"iso-8752-d{n}"
    d, mx, mn, s = (P(eid, k) for k in ("dia", "dia_before_max", "dia_before_min", "wall"))
    amx, amn = P(eid, "chamfer_max"), P(eid, "chamfer_min")
    check(f"ISO 8752 {n}: nominal {float(n):g}, free pin larger than its hole (min > nominal), min < max, "
          f"wall under the radius, chamfer min < max",
          d == float(n) and d < mn < mx <= d * 1.35 and 0 < s < d / 2 and 0 < amn < amx, (d, mn, mx, s))
    check(f"ISO 8752 {n}: every value is verified by two kinds of source from two publishers",
          all(p["status"] == "verified" and set(p["source"]) == {"iso8752", "westfield-iso8752"}
              for p in E[eid]["params"].values()))
    if prev:
        check(f"ISO 8752 {n}: wall and size never fall as the pin grows", s >= prev[0] and mx > prev[1], (s, prev))
    prev = (s, mx)
    check(f"ISO 8752 {n}: the solid is a tube, outside `dia`, bore dia - 2 wall, and still has a bore",
          E[eid]["body"][1] == {"op": "cut", "shape": "cylinder", "dia": "dia - 2 * wall", "z0": 0, "z1": "length"}
          and d - 2 * s > 0)

for std, ext in (("471", True), ("472", False)):
    ds = range(3, 21) if ext else range(8, 21)
    last = None
    for d in ds:
        eid = f"din-{std}-d{d}"
        key = "shaft_dia" if ext else "bore_dia"
        g, s, m, n, d3, t = (P(eid, k) for k in ("groove_dia", "ring_thickness", "groove_width", "edge_margin_min",
                                                    "ring_free_dia", "groove_depth"))
        ok = (g < d if ext else g > d)
        check(f"DIN {std} {d}: the groove is {'under the shaft' if ext else 'over the bore'}, d1 is {d}, "
              f"and the depth t is half the difference",
              P(eid, key) == d and ok and abs(t - abs(d - g) / 2) < 1e-9 and t > 0, (d, g, t))
        check(f"DIN {std} {d}: the groove is a little wider than the ring (m > s) and the ring is thinner than the shaft/bore",
              m > s > 0 and s < d / 4 and n > 0, (s, m, n))
        check(f"DIN {std} {d}: the free ring is {'smaller than the shaft it grips' if ext else 'larger than the bore it presses on'} "
              f"({d3})", (d3 < d if ext else d3 > d), (d, d3))
        if last:
            check(f"DIN {std} {d}: thickness, groove width and edge margin do not fall as the size rises",
                  s >= last[0] and m >= last[1] and n >= last[2], ((s, m, n), last))
        last = (s, m, n)
        check(f"DIN {std} {d}: single-source (two manufacturer catalogues are one kind), no solid and no interface",
              all(p["status"] == "single-source" for p in E[eid]["params"].values())
              and "body" not in E[eid] and not E[eid]["interfaces"])
        want_src = {"westfield-din" + std} | ({"maedler-din" + std} if (d != 13 and ext) or (not ext and d != 9) else set())
        check(f"DIN {std} {d}: cites Westfield and, where its sheet has the size, Maedler",
              set(E[eid]["sources"]) == want_src, sorted(E[eid]["sources"]))

gs = sorted(((float(i.split("-g")[1]), i) for i in IDS if i.startswith("din-6799-")))
last = None
for g, eid in gs:
    lo, hi, s, m, n, d3 = (P(eid, k) for k in ("shaft_dia_min", "shaft_dia_max", "ring_thickness", "groove_width",
                                                  "edge_margin_min", "ring_outer_dia_seated"))
    check(f"DIN 6799 groove {g:g}: groove {g:g} is under its shaft range {lo:g} to {hi:g}, the seated clip is wider than "
          f"the shaft, the groove is wider than the clip is thick",
          P(eid, "groove_dia") == g and g < lo < hi and d3 > hi and m > s > 0, (g, lo, hi, d3))
    if last:
        check(f"DIN 6799 groove {g:g}: thickness, groove width and edge margin do not fall, the shaft range moves up, "
              f"and it overlaps the one before (one shaft can take either clip)",
              s >= last[0] and m >= last[1] and n >= last[2] and lo >= last[3] and lo <= last[4] and hi > last[4],
              ((s, m, n, lo, hi), last))
    last = (s, m, n, lo, hi)
check("there is no DIN 6799 groove between 19 and 24 or 24 and 30 in the table, so none is made up",
      "din-6799-g21" not in E and "din-6799-g27" not in E)

# ═══════════════════════════════════════════════════════════════════════════
section("queries: found, ambiguous where it should be, none for a size not entered")
def find(q):
    return pl.search(LIB, q)
for q, want in {
    "3 mm ISO 8734 dowel pin": "iso-8734-d3",
    "ISO 2338 6 mm parallel pin": "iso-2338-d6",
    "5 mm ISO 8752 slotted spring pin": "iso-8752-d5",
    "ISO 8752 3.5 mm roll pin": "iso-8752-d3.5",
    "DIN 471 circlip 8 mm shaft": "din-471-d8",
    "DIN 472 retaining ring 12 mm": "din-472-d12",
    "DIN 6799 E-clip 5 mm groove": "din-6799-g5",
    "DIN 6799 retaining washer 2.3 mm groove": "din-6799-g2.3",
}.items():
    r = find(q)
    check(f"{q!r} finds {want}", r["status"] == "found" and r["entry"] == want, r)
for q, why in {
    "ISO 8734 7 mm dowel pin": "the ISO 8734 table jumps from 6 to 8",
    "ISO 8752 7 mm spring pin": "ISO 8752 has no 7 mm",
    "ISO 8752 12 mm roll pin": "12 mm is in the standard but not entered",
    "DIN 471 circlip 21 mm shaft": "outside the 3 to 20 mm range entered",
    "DIN 471 circlip 2 mm shaft": "below DIN 471's table",
    "DIN 472 retaining ring 7 mm": "DIN 472 starts at 8",
    "DIN 6799 E-clip 11 mm groove": "not a DIN 6799 groove size",
}.items():
    r = find(q)
    check(f"{q!r} answers none ({why})", r["status"] == "none", r)
check("a bare '6 mm dowel pin' is ambiguous (ISO 2338, ISO 8734 and the spring pin all match): the agent is made to ask",
      find("6 mm dowel pin")["status"] == "ambiguous")
check("a size's own id finds it", find("din-471-d8")["entry"] == "din-471-d8" if find("din-471-d8")["status"] == "found" else False)

raise SystemExit(report(min_checks=330))
