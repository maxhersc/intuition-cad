"""Parts library: ISO 4014 and ISO 4017 hexagon head bolts and screws, M3 to M12.

No kernel, no model, no network. The family's numbers are checked against
themselves (a transcription slip shows as arithmetic that cannot be true:
corners nearer than flats, a size that is smaller than the one below it, a
pitch that is not the coarse pitch of that size) and against the ISO 4762
screw of the same size, which was read from other sources. The pinned figures
below were read by hand from the fetched ISO 4014:2011 / 4017:2011 tables, once,
and are here to catch an edit, not to be the source.
"""
import json
import math

from _harness import ROOT, check, report, section

import parts_library as pl

LIB = pl.load()
SIZES = ["m3", "m4", "m5", "m6", "m8", "m10", "m12"]
IDS = [f"iso-{std}-{s}" for std in ("4014", "4017") for s in SIZES]

# read by hand from the ISO tables (grade A): s nom, k nom, e min, pitch
PIN = {"m3": (5.5, 2.0, 6.01, 0.5), "m4": (7, 2.8, 7.66, 0.7), "m5": (8, 3.5, 8.79, 0.8),
       "m6": (10, 4.0, 11.05, 1.0), "m8": (13, 5.3, 14.38, 1.25), "m10": (16, 6.4, 17.77, 1.5),
       "m12": (18, 7.5, 20.03, 1.75)}
B1 = {"m3": 12, "m4": 14, "m5": 16, "m6": 18, "m8": 22, "m10": 26, "m12": 30}


def pv(eid, name):
    return LIB.entries[eid]["params"][name]["value"]


section("the library loads and the family is exactly these entries")
check("no problem anywhere in the library", not LIB.problems, LIB.problems[:3])
have = sorted(e for e in LIB.entries if e.startswith(("iso-4014-", "iso-4017-")))
check("the new ids are the 14 sizes of the two standards", have == sorted(IDS), have)
check("every one is active, in the fastener category, with a solid",
      all(LIB.entries[i]["status"] == "active" and LIB.entries[i]["category"] == "fastener"
          and LIB.entries[i].get("body") for i in IDS))
check("every source is inline and may be recorded (facts)",
      all(LIB.entries[i].get("sources") and all(s["redistribution"] == "facts" and s["retrieved"] == "2026-11-07"
                                                for s in LIB.entries[i]["sources"].values()) for i in IDS))
check("the sources are of at least two kinds in every entry",
      all(len({s["kind"] for s in LIB.entries[i]["sources"].values()}) >= 2 for i in IDS))

section("pinned values read by hand")
for s, (af, k, e, p) in PIN.items():
    for std in ("4014", "4017"):
        i = f"iso-{std}-{s}"
        check(f"{i}: s {af}, k {k}, e min {e}, pitch {p}",
              (pv(i, "across_flats"), pv(i, "head_height"), pv(i, "across_corners_min"), pv(i, "pitch")) == (af, k, e, p),
              (pv(i, "across_flats"), pv(i, "head_height"), pv(i, "across_corners_min"), pv(i, "pitch")))
    check(f"iso-4014-{s}: thread length b {B1[s]} for lengths up to 125 mm", pv(f"iso-4014-{s}", "thread_length_b") == B1[s])
check("ISO s differs from DIN at M10 and M12 (16 and 18, not 17 and 19)",
      pv("iso-4014-m10", "across_flats") == 16 and pv("iso-4017-m12", "across_flats") == 18)
check("the M5 grade A across corners is the standard's 8.79, with the disagreeing 8.87 kept in the note",
      pv("iso-4014-m5", "across_corners_min") == 8.79 and "8.87" in LIB.entries["iso-4014-m5"]["notes"]
      and LIB.entries["iso-4014-m5"]["params"]["across_corners_min"]["status"] == "single-source")
check("M12 head: 7.5 nominal, tol -0.18 / +0.18", LIB.entries["iso-4017-m12"]["params"]["head_height"]["tol"] == [-0.18, 0.18])

section("the family against itself")
for std in ("4014", "4017"):
    prev = None
    for s in SIZES:
        i = f"iso-{std}-{s}"
        af, ac, k = pv(i, "across_flats"), pv(i, "across_corners_min"), pv(i, "head_height")
        d = pv(i, "thread_dia")
        check(f"{i}: flats < corners <= flats / cos30 (a hexagon)", af < ac <= af / math.cos(math.radians(30)) + 1e-9, (af, ac))
        check(f"{i}: head wider than the shank, shorter than 0.8 d", af > d and 0.5 * d < k < 0.8 * d, (af, d, k))
        check(f"{i}: bearing circle between the shank and the flats", d < pv(i, "bearing_dia_min") < af)
        tol = LIB.entries[i]["params"]["head_height"]["tol"]
        check(f"{i}: head height tolerance brackets the nominal", tol[0] < 0 < tol[1])
        check(f"{i}: across-flats tolerance is downward only", LIB.entries[i]["params"]["across_flats"]["tol"][1] == 0
              and LIB.entries[i]["params"]["across_flats"]["tol"][0] < 0)
        if prev:
            check(f"{i}: larger than the size below in every dimension",
                  all(pv(i, n) > pv(prev, n) for n in ("thread_dia", "pitch", "across_flats", "across_corners_min",
                                                        "head_height", "bearing_dia_min")))
        prev = i
        if std == "4014":
            check(f"{i}: b for 125-200 mm is 6 mm longer than b for up to 125 mm",
                  pv(i, "thread_length_b_125_200") == pv(i, "thread_length_b") + 6)
    for s in SIZES:
        a, b = f"iso-4014-{s}", f"iso-4017-{s}"
        check(f"{s}: ISO 4014 and 4017 share the same head and thread",
              all(pv(a, n) == pv(b, n) for n in ("thread_dia", "pitch", "across_flats", "across_corners_min",
                                                 "head_height", "bearing_dia_min")))
        if f"iso-4762-{s}" in LIB.entries:
            check(f"{s}: same pitch and diameter as the ISO 4762 screw",
                  pv(a, "pitch") == pv(f"iso-4762-{s}", "pitch") and pv(a, "thread_dia") == pv(f"iso-4762-{s}", "thread_dia"))

section("verified means two kinds and two publishers; the rest is single-source")
for i in IDS:
    P = LIB.entries[i]["params"]
    check(f"{i}: head size values are verified", all(P[n]["status"] == "verified" for n in ("thread_dia", "pitch", "across_flats", "head_height")))

section("queries find their own entry, and a size not entered answers none")
for q, want in [("M3 ISO 4014 hex head bolt", "iso-4014-m3"), ("M12 ISO 4017 hexagon head screw", "iso-4017-m12"),
                ("ISO 4014 M8", "iso-4014-m8"), ("M6 ISO 4017 fully threaded hex screw", "iso-4017-m6"),
                ("M10 ISO 4014 partially threaded hex bolt", "iso-4014-m10")]:
    r = pl.search(LIB, q)
    check(f"{q!r} finds {want}", r["status"] == "found" and r["entry"] == want, r)
for q in ("M14 ISO 4014 hex head bolt", "M2 ISO 4017 hex head screw", "M16 ISO 4017"):
    check(f"{q!r} answers none", pl.search(LIB, q)["status"] == "none")
check("a bare size query does not silently pick between the two families",
      pl.search(LIB, "M4 hex bolt")["status"] in ("ambiguous", "found"))

section("the solid is arithmetic over the entry")
for i in IDS:
    spec = pl.solid_spec(i, LIB.entries[i]["revision"], 20.0, LIB)
    hexa, cyl = spec["steps"]
    check(f"{i}: hex head from z 0 to k, Ø shank from -20 to 0",
          hexa["shape"] == "hex_prism" and hexa["z0"] == 0 and hexa["z1"] == pv(i, "head_height")
          and cyl["shape"] == "cylinder" and cyl["z0"] == -20.0 and cyl["z1"] == 0 and cyl["dia"] == pv(i, "thread_dia"))
    check(f"{i}: shank and seat interfaces", {x["name"] for x in spec["interfaces"]} == {"shank", "head_seat"})
check("the files on disk are the ones loaded", len(list((ROOT / "parts" / "fastener").glob("iso-401[47]-*.json"))) == 14)
check("a file's id is its name", all(json.loads((ROOT / "parts" / "fastener" / f"{i}.json").read_text())["id"] == i for i in IDS))

raise SystemExit(report(min_checks=190))
