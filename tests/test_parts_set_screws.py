"""The set screws (ISO 4026 / 4027 / 4029, M2 to M8) and DIN 7984 low head cap screws (M3 to M8).

No kernel, no model, no network. The family's numbers are checked against
themselves (a socket under the thread, a point under the thread, every column
rising with the size, DIN 7984's head lower than ISO 4762's of the same size),
a few were pinned by hand from the fetched pages (parts/notes/set-screws.md), and
the lookups: each size is found, a size that was not entered answers none.
"""
import json

from _harness import ROOT, check, report, section

import parts_library as pl

LIB = pl.load()
SIZES = ["2", "2.5", "3", "4", "5", "6", "8"]
DIN_SIZES = ["3", "4", "5", "6", "8"]
NEW = {f"iso-{n}-m{s}" for n in (4026, 4027, 4029) for s in SIZES} | {f"din-7984-m{s}" for s in DIN_SIZES}


def v(eid, name):
    return LIB.entries[eid]["params"][name]["value"]


section("the family loads whole, with exactly its ids")
check("the library loads with no problem", not LIB.problems, LIB.problems[:3])
files = {p.stem for p in (ROOT / "parts" / "fastener").glob("*.json")
         if p.stem.startswith(("iso-4026-", "iso-4027-", "iso-4029-", "din-7984-"))}
check("26 entries: 21 set screws and 5 DIN 7984", len(NEW) == 26 and files == NEW and NEW <= set(LIB.entries),
      sorted(NEW ^ files))
check("every entry's file is named by its id and is active",
      all(LIB.entries[e]["id"] == e and LIB.entries[e]["status"] == "active" for e in NEW))
check("every source is inline and nothing was added to sources.json",
      all(LIB.entries[e].get("sources") for e in NEW)
      and not any(k.startswith(("fastenit-iso402", "feu-", "westfield-")) for k in
                  json.loads((ROOT / "parts" / "sources.json").read_text())))
check("every value is verified, except the long-screw socket depth of ISO 4026 (one source)",
      all(p["status"] == "verified" for e in NEW for n, p in LIB.entries[e]["params"].items()
          if not (e.startswith("iso-4026") and n == "socket_depth_min_long")))
check("  and that one says single-source",
      all(LIB.entries[f"iso-4026-m{s}"]["params"]["socket_depth_min_long"]["status"] == "single-source" for s in SIZES))
check("every cited source states `facts` and is a real address",
      all(s["redistribution"] == "facts" and s["url"].startswith("https://") and s["retrieved"] == "2026-11-07"
          for e in NEW for s in LIB.entries[e]["sources"].values()))

section("the numbers against themselves")
for fam, pt in (("4026", "point_dia"), ("4027", "tip_flat_dia_max"), ("4029", "cup_dia")):
    rows = [f"iso-{fam}-m{s}" for s in SIZES]
    d = [v(r, "thread_dia") for r in rows]
    check(f"ISO {fam}: thread diameters are the sizes", d == [float(s) for s in SIZES], d)
    for col in ("pitch", "hex_socket_size", "socket_depth_min", "socket_depth_min_long", pt):
        vals = [v(r, col) for r in rows]
        check(f"ISO {fam}: {col} never falls as the size rises", all(a <= b for a, b in zip(vals, vals[1:])), vals)
    check(f"ISO {fam}: the socket is smaller than the thread, the point smaller than the thread",
          all(v(r, "hex_socket_size") < v(r, "thread_dia") and v(r, pt) < v(r, "thread_dia") for r in rows))
    check(f"ISO {fam}: the socket's depth for long screws is more than for the shortest",
          all(v(r, "socket_depth_min_long") > v(r, "socket_depth_min") for r in rows))
    check(f"ISO {fam}: the socket is under the thread's minor diameter-ish bound (s < 0.55 d)",
          all(v(r, "hex_socket_size") < 0.55 * v(r, "thread_dia") for r in rows))
    for r in rows:
        e = LIB.entries[r]
        check(f"{r}: the body is a cylinder of the thread less a socket that fits inside it",
              [s["op"] for s in e["body"]] == ["add", "cut"] and e["body"][0]["dia"] == "thread_dia")
for s in SIZES:
    flat, cup, cone = (LIB.entries[f"iso-{n}-m{s}"]["params"] for n in (4026, 4029, 4027))
    check(f"M{s}: the same socket in all three point types",
          flat["hex_socket_size"]["value"] == cup["hex_socket_size"]["value"] == cone["hex_socket_size"]["value"])
    check(f"M{s}: flat point dia >= cup dia >= cone tip dia",
          flat["point_dia"]["value"] >= cup["cup_dia"]["value"] >= cone["tip_flat_dia_max"]["value"])
    lo = flat["point_dia"]["value"] + flat["point_dia"]["tol"][0]
    check(f"M{s}: flat point dp min is under dp max and over 0", 0 < lo < flat["point_dia"]["value"], lo)
for fam in ("4026", "4029"):
    for s in SIZES:
        e = LIB.entries[f"iso-{fam}-m{s}"]
        pd = e["params"]["point_dia" if fam == "4026" else "cup_dia"]
        check(f"ISO {fam} M{s}: the point's lower deviation is negative and stays under the value",
              pd["tol"][0] < 0 and pd["tol"][1] == 0 and pd["value"] + pd["tol"][0] > 0)

heads = [f"din-7984-m{s}" for s in DIN_SIZES]
for col in ("head_dia", "head_height", "hex_socket_size", "pitch"):
    vals = [v(h, col) for h in heads]
    check(f"DIN 7984: {col} never falls as the size rises", all(a <= b for a, b in zip(vals, vals[1:])), vals)
check("DIN 7984: the head is lower than ISO 4762's of the same size",
      all(v(h, "head_height") < v(f"iso-4762-m{h.split('-m')[1]}", "head_height") for h in heads))
check("DIN 7984: the head is wider than the thread, the socket narrower than the thread",
      all(v(h, "head_dia") > v(h, "thread_dia") > v(h, "hex_socket_size") for h in heads))
check("DIN 7984: the socket is shallower than the head is high",
      all(v(h, "socket_depth_min") < v(h, "head_height") for h in heads if "socket_depth_min" in LIB.entries[h]["params"]))
check("DIN 7984: head tolerances reach under the value only",
      all(LIB.entries[h]["params"][n]["tol"][0] < 0 and LIB.entries[h]["params"][n]["tol"][1] == 0
          for h in heads for n in ("head_dia", "head_height")))
check("DIN 7984 M8 has no socket depth and so no body (the two sources disagree)",
      "socket_depth_min" not in LIB.entries["din-7984-m8"]["params"] and "body" not in LIB.entries["din-7984-m8"]
      and all("body" in LIB.entries[h] for h in heads[:-1]))
check("DIN 7984 interfaces mirror ISO 4762's: a shank and a head seat",
      all([i["name"] for i in LIB.entries[h]["interfaces"]] == ["shank", "head_seat"] for h in heads))
check("set screws have a shank and a tip seat",
      all([i["name"] for i in LIB.entries[f"iso-{n}-m3"]["interfaces"]] == ["shank", "tip_seat"] for n in (4026, 4027, 4029)))

section("values read by hand from the fetched pages")
PIN = {("iso-4026-m3", "point_dia"): 2.0, ("iso-4026-m3", "hex_socket_size"): 1.5, ("iso-4026-m8", "point_dia"): 5.5,
       ("iso-4026-m8", "socket_depth_min"): 3.0, ("iso-4026-m8", "socket_depth_min_long"): 5.0,
       ("iso-4026-m5", "pitch"): 0.8, ("iso-4027-m6", "tip_flat_dia_max"): 1.5, ("iso-4027-m2", "tip_flat_dia_max"): 0.5,
       ("iso-4029-m4", "cup_dia"): 2.0, ("iso-4029-m8", "cup_dia"): 5.0, ("iso-4029-m2.5", "cup_dia"): 1.2,
       ("din-7984-m3", "head_dia"): 5.5, ("din-7984-m3", "head_height"): 2.0, ("din-7984-m4", "hex_socket_size"): 2.5,
       ("din-7984-m6", "hex_socket_size"): 4.0, ("din-7984-m8", "head_dia"): 13.0, ("din-7984-m8", "hex_socket_size"): 5.0,
       ("din-7984-m5", "socket_depth_min"): 2.58}
for (eid, name), want in PIN.items():
    check(f"{eid}.{name} = {want}", v(eid, name) == want, v(eid, name))
check("ISO 4029 M8 cup dia has its minimum 4.7 as the lower deviation", LIB.entries["iso-4029-m8"]["params"]["cup_dia"]["tol"] == [-0.3, 0.0])
check("the socket tolerance is kept only where two sources print the same limits: M6 and M8",
      {s: LIB.entries[f"iso-4026-m{s}"]["params"]["hex_socket_size"]["tol"] for s in SIZES}
      == {"2": None, "2.5": None, "3": None, "4": None, "5": None, "6": [0.02, 0.08], "8": [0.02, 0.095]})
check("  and for the cone point, M8 has none (Westfield prints s min 4.20 there)",
      LIB.entries["iso-4027-m8"]["params"]["hex_socket_size"]["tol"] is None
      and LIB.entries["iso-4027-m6"]["params"]["hex_socket_size"]["tol"] == [0.02, 0.08])

section("lookups")
QUERIES = {"M3 ISO 4026 set screw": "iso-4026-m3", "M4 cone point set screw": "iso-4027-m4",
           "M5 DIN 916 grub screw": "iso-4029-m5", "M6 DIN 913": "iso-4026-m6", "M2.5 ISO 4027": "iso-4027-m2.5",
           "M6 DIN 7984 low head cap screw": "din-7984-m6", "M3 DIN 7984": "din-7984-m3",
           "M8 cup point grub screw": "iso-4029-m8"}
for q, want in QUERIES.items():
    r = pl.search(LIB, q)
    check(f"{q!r} finds {want}", r["status"] == "found" and r["entry"] == want, r)
for q in ("M10 ISO 4026 set screw", "M2.5 DIN 7984", "M2 DIN 7984 low head cap screw", "M12 ISO 4029", "M1.6 ISO 4027"):
    r = pl.search(LIB, q)
    check(f"{q!r} is none: that size was not entered", r["status"] == "none", r)
check("a bare 'M3 cap screw' still finds the ISO 4762 entry, not DIN 7984",
      pl.search(LIB, "M3 cap screw").get("entry") == "iso-4762-m3")
check("every alias of the new entries finds its own entry",
      all(pl.search(LIB, a).get("entry") == e for e in NEW for a in LIB.entries[e]["aliases"] + [LIB.entries[e]["name"]]))

raise SystemExit(report(min_checks=135))
