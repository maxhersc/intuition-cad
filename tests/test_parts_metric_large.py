"""Parts library, family `metric-large`: ISO 4762 / 4032 / 7089 / 273 at M1.6, M10, M12.

No kernel, no model, no network. The numbers were read by hand from fasten.it,
torqbolt, IS 1821 (= ISO 273) and Optimas; here they are checked against
themselves (arithmetic a transcription slip would break) and a few are pinned.
ISO 7380-1 M2 / M2.5 are NOT entered (no source lists them): a query for them
must say none.
"""
import math

from _harness import check, report, section

import parts_library as pl

LIB = pl.load()
SIZES = ("1.6", "10", "12")
NEW = {f"iso-{std}-m{n}" for std in ("4762", "4032", "7089") for n in SIZES} | {
    f"iso-273-m{n}-holes" for n in SIZES}


def v(eid, name):
    return LIB.entries[eid]["params"][name]["value"]


section("the library loads and holds exactly the new ids")
check("no problems", not LIB.problems, LIB.problems[:3])
check("every new id exists", NEW <= set(LIB.entries), sorted(NEW - set(LIB.entries)))
check("12 new ids", len(NEW) == 12)
check("no 7380-1 M2 / M2.5 / M1.6 entry", not any(i.startswith("iso-7380-1-m2") or i == "iso-7380-1-m1.6"
                                               for i in LIB.entries))

section("each family against itself")
order = ["1.6", "2", "3", "4", "5", "6", "8", "10", "12"]
size = {n: float(n) for n in order}
for fam, key in (("4762", "head_dia"), ("4762", "head_height"), ("4032", "across_flats"),
                 ("4032", "thickness"), ("7089", "outer_dia"), ("7089", "inner_dia"),
                 ("4762", "pitch")):
    # (the existing iso-4032-m6 carries no thickness: that entry is not this family's, so skipped)
    vals = [v(f"iso-{fam}-m{n}", key) for n in order if key in LIB.entries[f"iso-{fam}-m{n}"]["params"]]
    check(f"ISO {fam} {key} is non-decreasing from M1.6 to M12", all(a <= b for a, b in zip(vals, vals[1:])), vals)
for n in SIZES:
    d = size[n]
    s = f"iso-4762-m{n}"
    check(f"M{n} screw: head wider than the thread, height equals d, socket shallower than the head",
          v(s, "head_dia") > d and v(s, "head_height") == d and v(s, "socket_depth_min") < v(s, "head_height")
          and v(s, "hex_socket_size") < v(s, "head_dia"))
    check(f"M{n} screw: head_dia tol is -(dk max - dk min), nothing above",
          LIB.entries[s]["params"]["head_dia"]["tol"][1] == 0.0 and LIB.entries[s]["params"]["head_dia"]["tol"][0] < 0)
    nut = f"iso-4032-m{n}"
    check(f"M{n} nut: across corners (min) > across flats, and under the hexagon's own 2/sqrt3",
          v(nut, "across_corners_min") > v(nut, "across_flats")
          and v(nut, "across_corners_min") < v(nut, "across_flats") * 2 / math.sqrt(3) + 1e-9)
    check(f"M{n} nut: same thread and pitch as the screw",
          v(nut, "thread_dia") == d and v(nut, "pitch") == v(s, "pitch"))
    w = f"iso-7089-m{n}"
    check(f"M{n} washer: bore over the thread, outside over the bore, thinner than the bore",
          v(w, "inner_dia") > d and v(w, "outer_dia") > v(w, "inner_dia") and v(w, "thickness") < v(w, "inner_dia"))
    h = f"iso-273-m{n}-holes"
    check(f"M{n} holes: fine < medium < coarse, all over the thread",
          d < v(h, "clearance_fine") < v(h, "clearance_medium") < v(h, "clearance_coarse"))
    check(f"M{n} holes: tap drill under the thread, within one pitch of d - pitch",
          abs(v(h, "tap_drill") - (d - v(h, "pitch"))) <= 0.05 + 1e-9 and v(h, "tap_drill") < d)
    check(f"M{n} washer bore equals the 'close fit' clearance (ISO 7089 bore = ISO 273 fine)",
          v(w, "inner_dia") == v(h, "clearance_fine"))
check("M1.6 and M10 tap drills equal their formula exactly",
      all(abs(v(f"iso-273-m{n}-holes", "tap_drill") - (size[n] - v(f"iso-273-m{n}-holes", "pitch"))) < 1e-9
          for n in ("1.6", "10")))
check("M12 tap drill is Optimas's 10.2, not the formula's 10.25, and carries no formula and says single-source",
      v("iso-273-m12-holes", "tap_drill") == 10.2
      and "formula" not in LIB.entries["iso-273-m12-holes"]["params"]["tap_drill"]
      and LIB.entries["iso-273-m12-holes"]["params"]["tap_drill"]["status"] == "single-source")
check("M12 disagreement is stated in the note", "DISAGREEMENT" in LIB.entries["iso-273-m12-holes"]["notes"])

section("values pinned by hand")
pins = {("iso-4762-m10", "head_dia"): 16.0, ("iso-4762-m10", "head_height"): 10.0,
        ("iso-4762-m10", "hex_socket_size"): 8.0, ("iso-4762-m10", "socket_depth_min"): 5.0,
        ("iso-4762-m10", "pitch"): 1.5, ("iso-4762-m12", "head_dia"): 18.0,
        ("iso-4762-m12", "hex_socket_size"): 10.0, ("iso-4762-m12", "socket_depth_min"): 6.0,
        ("iso-4762-m12", "pitch"): 1.75, ("iso-4762-m1.6", "head_dia"): 3.0,
        ("iso-4762-m1.6", "hex_socket_size"): 1.5, ("iso-4762-m1.6", "pitch"): 0.35,
        ("iso-4032-m10", "across_flats"): 16.0, ("iso-4032-m10", "thickness"): 8.4,
        ("iso-4032-m10", "across_corners_min"): 17.77, ("iso-4032-m12", "across_flats"): 18.0,
        ("iso-4032-m12", "thickness"): 10.8, ("iso-4032-m12", "across_corners_min"): 20.03,
        ("iso-4032-m1.6", "across_flats"): 3.2, ("iso-4032-m1.6", "thickness"): 1.3,
        ("iso-7089-m10", "inner_dia"): 10.5, ("iso-7089-m10", "outer_dia"): 20.0,
        ("iso-7089-m10", "thickness"): 2.0, ("iso-7089-m12", "inner_dia"): 13.0,
        ("iso-7089-m12", "outer_dia"): 24.0, ("iso-7089-m12", "thickness"): 2.5,
        ("iso-7089-m1.6", "inner_dia"): 1.7, ("iso-7089-m1.6", "outer_dia"): 4.0,
        ("iso-7089-m1.6", "thickness"): 0.3,
        ("iso-273-m10-holes", "clearance_medium"): 11.0, ("iso-273-m10-holes", "tap_drill"): 8.5,
        ("iso-273-m12-holes", "clearance_fine"): 13.0, ("iso-273-m12-holes", "clearance_medium"): 13.5,
        ("iso-273-m12-holes", "clearance_coarse"): 14.5, ("iso-273-m1.6-holes", "clearance_coarse"): 2.0,
        ("iso-273-m1.6-holes", "tap_drill"): 1.25}
for (eid, name), want in pins.items():
    check(f"{eid} {name} = {want}", v(eid, name) == want, v(eid, name))

section("every new entry has a body and the interfaces of its M8 sibling, or none, as it does")
for eid in sorted(NEW):
    sib = LIB.entries[eid.replace("m1.6", "m8").replace("m10", "m8").replace("m12", "m8")]
    e = LIB.entries[eid]
    check(f"{eid}: same body shape and interface names as the M8 entry",
          [(s["op"], s["shape"]) for s in e.get("body", [])] == [(s["op"], s["shape"]) for s in sib.get("body", [])]
          and [i["name"] for i in e["interfaces"]] == [i["name"] for i in sib["interfaces"]]
          and set(e["params"]) == set(sib["params"]))
    check(f"{eid}: carries its own sources, all dated 2026-11-07",
          e.get("sources") and all(s["retrieved"] == "2026-11-07" for s in e["sources"].values()))

section("queries")
for q, eid in (("M10 socket head cap screw", "iso-4762-m10"), ("ISO 4762 M12", "iso-4762-m12"),
               ("M1.6 SHCS", "iso-4762-m1.6"), ("M10 hex nut", "iso-4032-m10"),
               ("ISO 4032 M12", "iso-4032-m12"), ("M1.6 hexagon nut", "iso-4032-m1.6"),
               ("M12 flat washer", "iso-7089-m12"), ("ISO 7089 M10", "iso-7089-m10"),
               ("M1.6 plain washer", "iso-7089-m1.6"), ("M10 tap drill", "iso-273-m10-holes"),
               ("M12 clearance hole", "iso-273-m12-holes"), ("ISO 273 M1.6", "iso-273-m1.6-holes")):
    r = pl.search(LIB, q)
    check(f"{q!r} finds {eid}", r["status"] == "found" and r["entry"] == eid, (r["status"], r.get("entry")))
for q in ("M2 ISO 7380-1 button head", "ISO 7380-1 M2.5", "M10 ISO 7380-1 button head"):
    r = pl.search(LIB, q)
    check(f"{q!r} never finds a 7380-1 entry (none exists at that size)",
          r["status"] != "found" or not r["entry"].startswith("iso-7380-1"), (r["status"], r.get("entry")))
check("M16 hex nut answers none", pl.search(LIB, "M16 hex nut")["status"] == "none")
check("M14 washer answers none", pl.search(LIB, "M14 washer")["status"] == "none")
check("M2.5 ISO 7380-1 answers none", pl.search(LIB, "M2.5 ISO 7380-1 button head")["status"] == "none")

raise SystemExit(report(min_checks=110))
