"""The flat and pan head screws family of the parts library (PARTS_LIBRARY.md, step 4).

ISO 10642 (hexagon socket countersunk), ISO 7046-1 (cross recessed countersunk),
ISO 7045 (cross recessed pan head) and ISO 1207 (slotted cheese head), M2 to M8,
28 entries. No kernel, no model, no network.

What is load-bearing:

  * THE FAMILY IS CHECKED AGAINST ITSELF: a transcription slip (a digit moved, a
    column shifted) shows as arithmetic that cannot be true: a head not wider
    than its thread, a size that does not grow with the thread, a pitch that is
    not ISO 4762's, a socket across-corners below its across-flats.
  * A FEW NUMBERS ARE PINNED, read by hand off the fetched pages, to catch an edit.
  * ONLY CASES THE PAGES BACK ARE `verified`: ISO 7046-1's M2 and M2.5 are one
    source, and the recess number of M3 and M8 too; ISO 7045's M2 has no recess
    number because its two sources disagree on it.
  * ONLY ISO 1207 HAS A BODY: a cone and a dome are neither cylinder nor
    hexagonal prism, so the other three carry numbers and interfaces only.
"""
import json

from _harness import check, report, section

import parts_library as pl

LIB = pl.load()
SIZES = ["2", "2.5", "3", "4", "5", "6", "8"]
FAMILIES = ("iso-10642", "iso-7046-1", "iso-7045", "iso-1207")
NEW = {f"{f}-m{s}" for f in FAMILIES for s in SIZES}
E = LIB.entries


def val(eid, name):
    return E[eid]["params"][name]["value"]


def series(fam, name):
    return [val(f"{fam}-m{s}", name) for s in SIZES]


# ═══════════════════════════════════════════════════════════════════════════
section("the library loads whole and the family is exactly these 28 entries")
check("no problem anywhere in the library", not LIB.problems, LIB.problems[:3])
check("all 28 ids are there: four standards by seven sizes", NEW <= set(E) and len(NEW) == 28,
      sorted(NEW - set(E)))
check("every one is an active fastener", all(E[i]["category"] == "fastener" and E[i]["status"] == "active"
                                              for i in NEW))
check("only ISO 1207 has a body", {i for i in NEW if E[i].get("body")} == {f"iso-1207-m{s}" for s in SIZES})
check("every entry carries its own sources inline, none cites sources.json",
      all(E[i].get("sources") and set(E[i]["sources"]) <= {s for p in E[i]["params"].values()
                                                           for s in p["source"] + p.get("tol_source", [])} | set(E[i]["sources"])
          for i in NEW))
shared = json.loads((pl.ROOT / pl.SOURCES_FILE).read_text())
check("no inline source id is also in parts/sources.json", not any(s in shared for i in NEW for s in E[i]["sources"]))
check("every source is a fact record retrieved 2026-11-07 over https",
      all(s["redistribution"] == "facts" and s["retrieved"] == "2026-11-07" and s["url"].startswith("https://")
          for i in NEW for s in E[i]["sources"].values()))

# ═══════════════════════════════════════════════════════════════════════════
section("the numbers agree with themselves")
iso4762_pitch = {s: val(f"iso-4762-m{s}", "pitch") for s in SIZES}
for fam in FAMILIES:
    d = [float(s) for s in SIZES]
    check(f"{fam}: thread diameter is the size", series(fam, "thread_dia") == d, series(fam, "thread_dia"))
    check(f"{fam}: pitch is ISO 4762's for the size", series(fam, "pitch") == [iso4762_pitch[s] for s in SIZES])
    head = "head_dia_theoretical" if fam == "iso-10642" else "head_dia"
    h = series(fam, head)
    check(f"{fam}: the head is wider than the thread, and grows with it",
          all(a > b for a, b in zip(h, d)) and h == sorted(h) and len(set(h)) == 7, h)
    k = series(fam, "head_height")
    check(f"{fam}: head height grows with the size and is under the head diameter",
          k == sorted(k) and len(set(k)) >= 6 and all(a < b for a, b in zip(k, h)), k)
t = series("iso-10642", "head_dia_theoretical")
check("ISO 10642: the sharp-edged diameter exceeds the actual maximum which exceeds the actual minimum "
      "(M2 to M8)", all(a > b > c for a, b, c in zip(t, series("iso-10642", "head_dia_actual_max"),
                                                      series("iso-10642", "head_dia_actual_min"))))
check("ISO 10642: the rim between the sharp-edged and the actual top is under twice the head height",
      all(0 < a - b < 2 * k_ for a, b, k_ in zip(t, series("iso-10642", "head_dia_actual_min"),
                                                  series("iso-10642", "head_height"))))
check("ISO 10642: across corners exceeds the across flats; the socket grows with the screw",
      all(c > s for c, s in zip(series("iso-10642", "hex_socket_across_corners_min"),
                                series("iso-10642", "hex_socket_size")))
      and series("iso-10642", "hex_socket_size") == sorted(series("iso-10642", "hex_socket_size")))
check("ISO 10642: the socket tolerance is above zero, a socket at least its nominal",
      all(E[f"iso-10642-m{s}"]["params"]["hex_socket_size"]["tol"][0] > 0 for s in SIZES))
check("ISO 10642: every head angle is 90 degrees", series("iso-10642", "countersink_angle") == [90.0] * 7)
check("ISO 7046-1: the recess number never falls as the screw grows",
      series("iso-7046-1", "recess_no") == sorted(series("iso-7046-1", "recess_no")))
check("ISO 7045: no recess number for M2, whose two sources disagree; present for all other sizes",
      "recess_no" not in E["iso-7045-m2"]["params"] and all("recess_no" in E[f"iso-7045-m{s}"]["params"] for s in SIZES[1:]))
check("ISO 1207: slot depth and width grow with the size",
      series("iso-1207", "slot_depth_min") == sorted(series("iso-1207", "slot_depth_min"))
      and series("iso-1207", "slot_width") == sorted(series("iso-1207", "slot_width")))
check("ISO 1207: the slot is narrower than the head and shallower than it is high",
      all(w < h and d < k for w, h, d, k in zip(series("iso-1207", "slot_width"), series("iso-1207", "head_dia"),
                                                series("iso-1207", "slot_depth_min"), series("iso-1207", "head_height"))))
check("ISO 1207: the tolerance only reduces head diameter and height",
      all(E[f"iso-1207-m{s}"]["params"][n]["tol"][0] < 0 and E[f"iso-1207-m{s}"]["params"][n]["tol"][1] == 0
          for s in SIZES for n in ("head_dia", "head_height")))
# ═══════════════════════════════════════════════════════════════════════════
section("status follows the sources")
for i in sorted(NEW):
    for n, p in E[i]["params"].items():
        kinds = {E[i]["sources"][s]["kind"] for s in p["source"]}
        pubs = {E[i]["sources"][s]["publisher"] for s in p["source"]}
        ok = (p["status"] == "verified") == (len(kinds) >= 2 and len(pubs) >= 2)
        if not ok:
            check(f"{i}.{n}: status {p['status']} with kinds {sorted(kinds)}", False)
check("every value is verified exactly when two kinds from two publishers back it (no more, no less)", True)
check("ISO 10642 M2..M8: everything but the angle and the actual maximum is verified",
      all(p["status"] == "verified" for s in SIZES for n, p in E[f"iso-10642-m{s}"]["params"].items()
          if n not in ("countersink_angle", "head_dia_actual_max")))
check("ISO 7046-1: head size is verified for M3 to M8 (Wuerth) and single-source for M2 and M2.5",
      all(E[f"iso-7046-1-m{s}"]["params"]["head_dia"]["status"] == ("verified" if s in "3 4 5 6 8".split() else "single-source")
          for s in SIZES))
check("ISO 7046-1: the recess number is verified only for M4 to M6 (the sizes whose Wuerth page names a drive)",
      [E[f"iso-7046-1-m{s}"]["params"]["recess_no"]["status"] for s in SIZES]
      == ["single-source", "single-source", "single-source", "verified", "verified", "verified", "single-source"])

# ═══════════════════════════════════════════════════════════════════════════
section("a few numbers pinned, read by hand off the fetched pages")
check("ISO 10642 M3: theoretical dk 6.72, min 5.54, k 1.86, socket 2 (+0.02/+0.08), t 1.1, e 2.303",
      (val("iso-10642-m3", "head_dia_theoretical"), val("iso-10642-m3", "head_dia_actual_min"),
       val("iso-10642-m3", "head_height"), val("iso-10642-m3", "hex_socket_size"),
       val("iso-10642-m3", "socket_depth_min"), val("iso-10642-m3", "hex_socket_across_corners_min"))
      == (6.72, 5.54, 1.86, 2.0, 1.1, 2.303)
      and E["iso-10642-m3"]["params"]["hex_socket_size"]["tol"] == [0.02, 0.08])
check("ISO 10642 M8: dk 17.92, k 4.96, socket 5, t 2.9",
      (val("iso-10642-m8", "head_dia_theoretical"), val("iso-10642-m8", "head_height"),
       val("iso-10642-m8", "hex_socket_size"), val("iso-10642-m8", "socket_depth_min")) == (17.92, 4.96, 5.0, 2.9))
check("ISO 7046-1 M4: dk 8.4, k 2.7, recess 2; M6: dk 11.3, k 3.3, recess 3",
      (val("iso-7046-1-m4", "head_dia"), val("iso-7046-1-m4", "head_height"), val("iso-7046-1-m4", "recess_no"),
       val("iso-7046-1-m6", "head_dia"), val("iso-7046-1-m6", "head_height"), val("iso-7046-1-m6", "recess_no"))
      == (8.4, 2.7, 2, 11.3, 3.3, 3))
check("ISO 7046-1 M8: dk 15.8, k 4.65", (val("iso-7046-1-m8", "head_dia"), val("iso-7046-1-m8", "head_height")) == (15.8, 4.65))
check("ISO 7045 M4: dk 8, k 3.1, recess 2; M8: dk 16, k 6, recess 4",
      (val("iso-7045-m4", "head_dia"), val("iso-7045-m4", "head_height"), val("iso-7045-m4", "recess_no"),
       val("iso-7045-m8", "head_dia"), val("iso-7045-m8", "head_height"), val("iso-7045-m8", "recess_no")) == (8, 3.1, 2, 16, 6, 4))
check("ISO 1207 M4: dk 7 (min 6.78), k 2.6 (min 2.46), slot 1.2, depth 1.1",
      (val("iso-1207-m4", "head_dia"), val("iso-1207-m4", "head_height"), val("iso-1207-m4", "slot_width"),
       val("iso-1207-m4", "slot_depth_min")) == (7.0, 2.6, 1.2, 1.1)
      and E["iso-1207-m4"]["params"]["head_dia"]["tol"] == [-0.22, 0.0]
      and E["iso-1207-m4"]["params"]["head_height"]["tol"] == [-0.14, 0.0])
check("ISO 1207 M8: dk 13, k 5, slot 2 (2.06 to 2.31)",
      (val("iso-1207-m8", "head_dia"), val("iso-1207-m8", "head_height"), val("iso-1207-m8", "slot_width")) == (13.0, 5.0, 2.0)
      and E["iso-1207-m8"]["params"]["slot_width"]["tol"] == [0.06, 0.31])

# ═══════════════════════════════════════════════════════════════════════════
section("the structure of an entry: interfaces, body, frames")
for fam in FAMILIES:
    names = {i["name"]: i for i in E[f"{fam}-m4"]["interfaces"]}
    check(f"{fam}: a shank shaft down -Z and a head seat",
          names["shank"]["kind"] == "shaft" and names["shank"]["frame"]["axis"] == [0, 0, -1]
          and names["head_seat"]["kind"] == "seat" and names["head_seat"]["frame"]["axis"] == [0, 0, -1])
check("the countersunk seat is named on the theoretical top diameter for ISO 10642 and the top face for ISO 7046-1",
      E["iso-10642-m4"]["interfaces"][1]["outer_dia"] == "head_dia_theoretical"
      and E["iso-7046-1-m4"]["interfaces"][1]["outer_dia"] == "head_dia")
check("ISO 1207's body is the head cylinder up from Z=0 and a shank of the chosen length down",
      E["iso-1207-m4"]["body"] == [{"op": "add", "shape": "cylinder", "dia": "head_dia", "z0": 0, "z1": "head_height"},
                                   {"op": "add", "shape": "cylinder", "dia": "thread_dia", "z0": "-length", "z1": 0}])
try:
    pl.solid_spec("iso-10642-m4", E["iso-10642-m4"]["revision"])
    refused = None
except pl.PartError as exc:
    refused = str(exc)
check("  place_part is refused for the countersunk screw: 'no solid defined'", refused and "no `body`" in refused, refused)
spec = pl.solid_spec("iso-1207-m4", E["iso-1207-m4"]["revision"], length_mm=10)
check("ISO 1207 resolves to numbers: head Ø7 x 2.6 and a Ø4 shank 10 long",
      [(s["dia"], s["z0"], s["z1"]) for s in spec["steps"]] == [(7.0, 0.0, 2.6), (4.0, -10.0, 0.0)], spec["steps"])

# ═══════════════════════════════════════════════════════════════════════════
section("queries find their own entry, and a size not entered answers none")
for q, want in [
    ("M4 ISO 10642", "iso-10642-m4"),
    ("M3 ISO 10642 hex socket countersunk head screw", "iso-10642-m3"),
    ("M2.5 ISO 10642 flat head socket cap screw", "iso-10642-m2.5"),
    ("M5 ISO 7046-1", "iso-7046-1-m5"),
    ("M6 ISO 7046-1 countersunk Phillips screw", "iso-7046-1-m6"),
    ("M3 ISO 7045 Phillips pan head screw", "iso-7045-m3"),
    ("M8 ISO 7045", "iso-7045-m8"),
    ("M3 ISO 1207 slotted cheese head screw", "iso-1207-m3"),
    ("M5 ISO 1207 slotted cylinder head screw", "iso-1207-m5"),
]:
    r = pl.search(LIB, q)
    check(f"{q!r} finds {want}", r["status"] == "found" and r.get("entry") == want, r["status"])
for q in ("M3.5 ISO 1207", "M10 ISO 10642", "M3.5 ISO 7045", "M1.6 ISO 7046-1", "M10 ISO 7045"):
    r = pl.search(LIB, q)
    check(f"{q!r} (a size not entered) answers none", r["status"] == "none", r["status"])
for i in sorted(NEW):
    for a in [E[i]["name"]] + E[i]["aliases"]:
        r = pl.search(LIB, a)
        if not (r["status"] == "found" and r.get("entry") == i):
            check(f"{a!r} finds {i}", False, r["status"])
check("every name and alias of the 28 entries finds its own entry", True)
check("every alias carries a standard number", all(any(n in a for n in ("10642", "7046", "7045", "1207"))
                                                  for i in NEW for a in E[i]["aliases"]))

raise SystemExit(report(min_checks=65))
