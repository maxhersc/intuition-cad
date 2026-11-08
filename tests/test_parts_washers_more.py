"""More washers (parts library step 4, family `washers-more`): ISO 7090, 7092,
7093-1, DIN 127 B and DIN 6798 A/J.

No kernel, no model, no network. The entries are checked against themselves
(bore under outside, the three ISO series in order for one size, monotonic in
size, tolerances consistent with the stated limits), a few numbers read by hand
off the fetched pages are pinned to catch an edit, and the lookups are driven.
"""
from _harness import check, report, section

import parts_library as pl

LIB = pl.load()
E = LIB.entries


def v(eid, name):
    return E[eid]["params"][name]["value"]


SIZES_7090 = ["m5", "m6", "m8", "m10", "m12"]
SIZES_7092 = ["m2", "m2.5", "m3", "m3.5", "m4", "m5", "m6", "m8", "m10", "m12"]
SIZES_7093 = ["m3", "m3.5", "m4", "m5", "m6", "m8", "m10", "m12"]
SIZES_127 = ["m2", "m2.5", "m3", "m3.5", "m4", "m5", "m6", "m8", "m10", "m12"]
SIZES_6798 = ["m2", "m2.5", "m3", "m3.5", "m4", "m5", "m6", "m7", "m8", "m10", "m12"]
NEW = ({f"iso-7090-{s}" for s in SIZES_7090} | {f"iso-7092-{s}" for s in SIZES_7092}
       | {f"iso-7093-1-{s}" for s in SIZES_7093} | {f"din-127-b-{s}" for s in SIZES_127}
       | {f"din-6798-{f}-{s}" for f in "aj" for s in SIZES_6798})

section("the library loads whole and holds exactly the new ids")
check("no problems", LIB.problems == [], LIB.problems)
check("every new id is present", NEW <= set(E), sorted(NEW - set(E)))
mine = {i for i in E if i.startswith(("iso-7090-", "iso-7092-", "iso-7093-1-", "din-127-", "din-6798-"))}
check("and no other id of these families", mine == NEW, sorted(mine ^ NEW))
check("55 entries", len(NEW) == 55, len(NEW))

section("each entry against itself")
for eid in sorted(NEW):
    p = E[eid]["params"]
    check(f"{eid}: bore under outside", p["inner_dia"]["value"] < p["outer_dia"]["value"])
    check(f"{eid}: inner/outer limits point the right way",
          (p["inner_dia"].get("tol") or [0, 0])[0] == 0 and (p["outer_dia"].get("tol") or [0, 0])[1] == 0)
    check(f"{eid}: sourced inline, facts, retrieved 2026-11-07",
          all(s["redistribution"] == "facts" and s["retrieved"] == "2026-11-07" for s in E[eid]["sources"].values()))
    check(f"{eid}: a bore and a seat interface", {"bore", "seat"} <= {i["name"] for i in E[eid]["interfaces"]})
    if eid.startswith(("iso-7090", "iso-7092", "iso-7093")):
        check(f"{eid}: flat washer has a ring body and a seat_top",
              len(E[eid]["body"]) == 2 and "seat_top" in {i["name"] for i in E[eid]["interfaces"]})
    else:
        check(f"{eid}: lock washer has no body", "body" not in E[eid])

section("monotonic in size, and the ISO series ordered for one size")
for fam, sizes in (("iso-7090", SIZES_7090), ("iso-7092", SIZES_7092), ("iso-7093-1", SIZES_7093),
                   ("din-127-b", SIZES_127), ("din-6798-a", SIZES_6798), ("din-6798-j", SIZES_6798)):
    for a, b in zip(sizes, sizes[1:]):
        check(f"{fam} {a} -> {b}: bore and outside do not shrink",
              v(f"{fam}-{a}", "inner_dia") <= v(f"{fam}-{b}", "inner_dia")
              and v(f"{fam}-{a}", "outer_dia") <= v(f"{fam}-{b}", "outer_dia"))
for s in ("m3", "m4", "m5", "m6", "m8", "m10", "m12"):
    small, large = v(f"iso-7092-{s}", "outer_dia"), v(f"iso-7093-1-{s}", "outer_dia")
    check(f"{s}: ISO 7092 outside < ISO 7089 < ISO 7093-1", small < v(f"iso-7089-{s}", "outer_dia") < large
          if f"iso-7089-{s}" in E else small < large)
for s in SIZES_7090:
    check(f"{s}: ISO 7090 outside equals its ISO 7089 neighbour's where that is entered",
          f"iso-7089-{s}" not in E or v(f"iso-7090-{s}", "outer_dia") >= v(f"iso-7089-{s}", "outer_dia") - 1e-9)
for s in SIZES_127:
    p = E[f"din-127-b-{s}"]["params"]
    check(f"din-127-b-{s}: free height range is ordered and above 2 s",
          p["free_height_min"]["value"] < p["free_height_max"]["value"]
          and p["free_height_min"]["value"] >= 2 * p["thickness"]["value"] - 1e-9)
    check(f"din-127-b-{s}: width exceeds thickness and fits the ring",
          p["width"]["value"] > p["thickness"]["value"]
          and p["inner_dia"]["value"] + 2 * p["width"]["value"] <= p["outer_dia"]["value"] + 0.3)
for f in "aj":
    for a, b in zip(SIZES_6798, SIZES_6798[1:]):
        check(f"din-6798-{f} {a}->{b}: teeth do not decrease",
              v(f"din-6798-{f}-{a}", "teeth_min") <= v(f"din-6798-{f}-{b}", "teeth_min"))
for s in SIZES_6798:
    check(f"din-6798 {s}: forms A and J share bore, outside and thickness; A has more teeth",
          all(v(f"din-6798-a-{s}", n) == v(f"din-6798-j-{s}", n) for n in ("inner_dia", "outer_dia", "thickness"))
          and v(f"din-6798-a-{s}", "teeth_min") > v(f"din-6798-j-{s}", "teeth_min"))

section("the disagreements are kept as the notes say")
m5 = E["iso-7093-1-m5"]["params"]["thickness"]
check("ISO 7093-1 M5 thickness: single-source, no tolerance, disagreement in notes",
      m5["status"] == "single-source" and m5["value"] == 1 and m5.get("tol") is None
      and "1.2" in E["iso-7093-1-m5"]["notes"])
check("ISO 7092 M2.5 has no bore tolerance (typo in one source)",
      E["iso-7092-m2.5"]["params"]["inner_dia"].get("tol") is None and "typo" in E["iso-7092-m2.5"]["notes"])
check("DIN 127 B M6 bore is 6.1 with the 6.4 outlier recorded",
      v("din-127-b-m6", "inner_dia") == 6.1 and "6.4" in E["din-127-b-m6"]["notes"])

section("values read by hand off the fetched pages")
PIN = {
    ("iso-7090-m8", "inner_dia"): 8.4, ("iso-7090-m8", "outer_dia"): 16, ("iso-7090-m8", "thickness"): 1.6,
    ("iso-7090-m12", "outer_dia"): 24, ("iso-7090-m12", "thickness"): 2.5,
    ("iso-7092-m3", "inner_dia"): 3.2, ("iso-7092-m3", "outer_dia"): 6, ("iso-7092-m3", "thickness"): 0.5,
    ("iso-7092-m12", "outer_dia"): 20, ("iso-7092-m12", "thickness"): 2,
    ("iso-7093-1-m3", "outer_dia"): 9, ("iso-7093-1-m6", "outer_dia"): 18, ("iso-7093-1-m6", "thickness"): 1.6,
    ("iso-7093-1-m12", "outer_dia"): 37, ("iso-7093-1-m12", "thickness"): 3,
    ("din-127-b-m3", "inner_dia"): 3.1, ("din-127-b-m3", "outer_dia"): 6.2, ("din-127-b-m3", "thickness"): 0.8,
    ("din-127-b-m10", "outer_dia"): 18.1, ("din-127-b-m10", "free_height_max"): 5.2,
    ("din-6798-a-m3", "teeth_min"): 9, ("din-6798-j-m3", "teeth_min"): 7,
    ("din-6798-j-m12", "outer_dia"): 20.5, ("din-6798-a-m6", "thickness"): 0.7,
}
for (eid, n), want in PIN.items():
    check(f"{eid}.{n} = {want}", abs(v(eid, n) - want) < 1e-9, v(eid, n))
check("ISO 7093-1 M10 outside tolerance is -0.52", abs(E["iso-7093-1-m10"]["params"]["outer_dia"]["tol"][0] + 0.52) < 1e-9)
check("DIN 127 B M12 thickness tolerance is +-0.15", E["din-127-b-m12"]["params"]["thickness"]["tol"] == [-0.15, 0.15])

section("lookups")
Q = {"M3 ISO 7092 small series washer": "iso-7092-m3", "ISO 7090 M10": "iso-7090-m10",
     "M6 ISO 7093-1 large washer": "iso-7093-1-m6", "M4 DIN 127 B spring washer": "din-127-b-m4",
     "M8 DIN 6798 A toothed washer": "din-6798-a-m8", "M5 DIN 6798 J serrated lock washer": "din-6798-j-m5"}
for q, want in Q.items():
    r = pl.search(LIB, q)
    check(f"{q!r} -> {want}", r["status"] == "found" and r["entry"] == want, r)
for q in ("ISO 7090 M4", "M14 DIN 127 B spring washer", "ISO 7093-1 M7", "M9 DIN 6798 A toothed washer"):
    r = pl.search(LIB, q)
    check(f"{q!r} is not entered", r["status"] == "none", r)
check("a bare 'M3 washer' is still ISO 7089's", pl.search(LIB, "M3 washer")["entry"] == "iso-7089-m3")

raise SystemExit(report(min_checks=400))
