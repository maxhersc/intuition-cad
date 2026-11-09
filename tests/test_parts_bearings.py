"""Deep-groove ball bearings in the parts library (PARTS_LIBRARY.md, step 4, family `bearings`).

No kernel, no model, no network. The 25 entries are checked against themselves
(ring arithmetic, the ISO 15 diameter series: bore from the designation, a 62xx
larger than the 60xx of the same bore, a 68xx smaller) and a few values read by
hand from the NSK pages are pinned to catch an edit. 607, 6008, 688 and 6206 are NOT entered and must answer none. (Flanged
bearings are not entered either; the query 'F608 bearing' still finds the plain
608, because the search ignores a leading letter: noted in parts/notes/bearings.md.)
"""
from _harness import check, report, section

import parts_library as pl

LIB = pl.load()
MINI = ["623", "624", "625", "626", "608", "609", "698"]
S60 = ["6000", "6001", "6002", "6003", "6004", "6005"]
S62 = ["6200", "6201", "6202", "6203", "6204", "6205"]
S68 = ["6800", "6801", "6802", "6803", "6804", "6805"]
ALL = MINI + S60 + S62 + S68
IDS = {f"bearing-{d}" for d in ALL}


def v(des, p):
    return LIB.entries[f"bearing-{des}"]["params"][p]["value"]


section("the library loads and holds exactly these bearings")
check("no problems", not LIB.problems, LIB.problems[:3])
mine = {i for i, e in LIB.entries.items() if i.startswith("bearing-")}
check("25 bearing entries with the exact ids", mine == IDS, sorted(mine ^ IDS))
check("all are category motion, active, with a body", all(
    LIB.entries[i]["category"] == "motion" and LIB.entries[i]["status"] == "active" and LIB.entries[i]["body"]
    for i in IDS))

section("every entry against itself")
check("D > d, B > 0, chamfer under half the width", all(
    v(d, "outer_dia") > v(d, "bore_dia") and v(d, "width") > 0 and 0 < v(d, "chamfer_min") < v(d, "width") / 2
    for d in ALL))
check("the ring wall (D-d)/2 is at least the width/2 -ish: wall > 1 mm", all(
    (v(d, "outer_dia") - v(d, "bore_dia")) / 2 > 1 for d in ALL))
check("60xx, 62xx, 68xx from 04 up: bore = 5 x last two digits", all(
    v(d, "bore_dia") == 5 * int(d[2:]) for d in S60 + S62 + S68 if int(d[2:]) >= 4))
check("00 to 03: bore 10, 12, 15, 17", all(
    [v(f"{s}0{i}", "bore_dia") for i in range(4)] == [10, 12, 15, 17] for s in ("60", "62", "68")))
check("a 62xx is bigger than the 60xx of the same bore, in D and in B", all(
    v(a, "outer_dia") > v(b, "outer_dia") and v(a, "width") > v(b, "width") for a, b in zip(S62, S60)))
check("a 68xx is smaller than the 60xx of the same bore, in D and in B", all(
    v(a, "outer_dia") < v(b, "outer_dia") and v(a, "width") < v(b, "width") for a, b in zip(S68, S60)))
check("the verified dimensions cite a manufacturer catalogue and a distributor table", all(
    {s["kind"] for s in LIB.entries[i]["sources"].values()} == {"manufacturer-catalogue", "distributor-table"}
    and all(LIB.entries[i]["params"][p]["status"] == "verified" for p in ("bore_dia", "outer_dia", "width"))
    for i in IDS))
check("the chamfer is single-source and says so", all(
    LIB.entries[i]["params"]["chamfer_min"]["status"] == "single-source" for i in IDS))
check("the body is a ring of D less d from 0 to B, and the bore interface lies on Z", all(
    [s["op"] for s in LIB.entries[i]["body"]] == ["add", "cut"]
    and LIB.entries[i]["body"][0]["z1"] == "width"
    and {x["name"] for x in LIB.entries[i]["interfaces"]} == {"bore", "seat", "seat_top"} for i in IDS))
check("each entry says balls and races are not modelled", all("not modelled" in LIB.entries[i]["notes"] for i in IDS))

section("a few values read by hand from the NSK pages")
for des, want in {"608": (8, 22, 7, 0.3), "623": (3, 10, 4, 0.15), "6204": (20, 47, 14, 1.0),
                  "6805": (25, 37, 7, 0.3), "698": (8, 19, 6, 0.3), "6000": (10, 26, 8, 0.3)}.items():
    got = (v(des, "bore_dia"), v(des, "outer_dia"), v(des, "width"), v(des, "chamfer_min"))
    check(f"{des} is {want}", got == want, got)

section("queries find their own bearing, and a neighbour not entered answers none")
for q, want in {"608 bearing": "bearing-608", "608 ball bearing": "bearing-608", "608ZZ": "bearing-608",
                "6201 deep groove ball bearing": "bearing-6201", "623 bearing": "bearing-623",
                "6805 bearing": "bearing-6805"}.items():
    r = pl.part(q)
    check(f"{q!r} finds {want}", r.splitlines()[0].count("[bearing-") == 1 and f"[{want}]" in r.splitlines()[0], r[:150])
for q in ("607 bearing", "6008 bearing", "688 bearing", "6206 bearing"):
    check(f"{q!r} is not entered", "[bearing-" not in str(pl.part(q)).split("Nearest")[0], str(pl.part(q))[:120])

raise SystemExit(report(min_checks=29))
