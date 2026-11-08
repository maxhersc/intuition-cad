"""Parts library, family `nuts-more` (PARTS_LIBRARY.md step 4): ISO 4035 thin hex
(jam) nuts, ISO 7040 nylon-insert lock nuts, DIN EN 1661 hexagon flange nuts,
DIN 562 thin square nuts and DIN 557 square nuts. No kernel, no model, no network.

What is held:

  * the exact set of ids this family adds, and that the whole library still
    loads with no problem;
  * the family's numbers checked against themselves: across corners lie between
    the flats and the flats / cos 30; a thin nut is thinner than ISO 4032 of the
    same size and a nyloc taller; a flange is wider than the hexagon; every
    dimension grows with the thread; a tolerance is a minimum under the maximum;
  * a few numbers pinned, read by hand from the fetched pages, to catch an edit;
  * the sources are inline (this family never touches `sources.json`), and a
    verified value has two kinds of source from two publishers;
  * the queries find their own entry, and a size the family does not enter
    answers `none` instead of a neighbour.
"""
import math

from _harness import check, report, section

import parts_library as pl

LIB = pl.load()
E = LIB.entries
SIZES = lambda *a: [f"m{s}" for s in a]
IDS = ({f"iso-4035-{s}" for s in SIZES("2", "2.5", "3", "4", "5", "6", "8")}
       | {f"iso-7040-{s}" for s in SIZES("3", "4", "5", "6", "8", "10", "12")}
       | {f"din-en-1661-{s}" for s in SIZES("5", "6", "8", "10", "12")}
       | {f"din-562-{s}" for s in SIZES("2", "2.5", "3", "4", "5", "6", "8")}
       | {f"din-557-{s}" for s in SIZES("5", "6", "8")})
V = lambda i, n: E[i]["params"][n]["value"]
size = lambda i: float(i.rsplit("-m", 1)[1])
# iso-4032-m6 (the first slice) carries no thickness, so compare only where it does
has4032 = lambda i: "thickness" in E.get("iso-4032-m" + i.rsplit("-m", 1)[1], {}).get("params", {})
fam = lambda p: sorted((i for i in IDS if i.startswith(p)), key=size)

# ═══════════════════════════════════════════════════════════════════════════
section("the library loads whole and the family is exactly the ids it should be")
check("no problem anywhere in the library", not LIB.problems, LIB.problems[:3])
check("29 entries, all present", len(IDS) == 29 and IDS <= set(E), sorted(IDS - set(E)))
check("  all fasteners, all active", all(E[i]["category"] == "fastener" and E[i].get("status", "active") == "active"
                                         for i in IDS))
check("  the files are named after their ids", all((pl.ROOT / "fastener" / f"{i}.json").is_file() for i in IDS))
check("  the family keeps its own sources: every entry has them inline and cites none from sources.json",
      all(E[i].get("sources") and all(s in E[i]["sources"] for p in E[i]["params"].values()
                                      for s in (p.get("source") or []) + (p.get("tol_source") or []))
          for i in IDS))
check("  every source is a fact table dated 2026-11-07",
      all(s["redistribution"] == "facts" and s["retrieved"] == "2026-11-07"
          for i in IDS for s in E[i]["sources"].values()))
check("  sizes without a body: square nuts only", sorted(i for i in IDS if "body" not in E[i])
      == sorted(i for i in IDS if i.startswith(("din-562", "din-557"))))

# ═══════════════════════════════════════════════════════════════════════════
section("the numbers agree with themselves")
for p in ("iso-4035-", "iso-7040-", "din-en-1661-"):
    ok = all(V(i, "across_flats") < V(i, "across_corners_min") <= V(i, "across_flats") / math.cos(math.radians(30)) + 1e-9
             for i in fam(p))
    check(f"{p}: across corners lie between the flats and flats / cos 30", ok)
check("din-562: a square's corners lie between the flats and flats x sqrt 2",
      all(V(i, "across_flats") < V(i, "across_corners_min") <= V(i, "across_flats") * math.sqrt(2) + 1e-9
          for i in fam("din-562-")))
check("din-557: across corners (maximum) are the flats x sqrt 2 to one decimal",
      all(abs(V(i, "across_corners_max") - V(i, "across_flats") * math.sqrt(2)) < 0.06 for i in fam("din-557-")))
for p, h in (("iso-4035-", "thickness"), ("iso-7040-", "height"), ("din-en-1661-", "thickness"),
             ("din-562-", "thickness"), ("din-557-", "thickness")):
    for name in ("thread_dia", "pitch", "across_flats", h):
        vals = [V(i, name) for i in fam(p)]
        check(f"{p}: {name} never falls as the thread grows", vals == sorted(vals), vals)
check("a thin nut is thinner than the ISO 4032 nut of its size, and the same across flats",
      all(V(i, "thickness") < V("iso-4032-m" + i.rsplit("-m", 1)[1], "thickness")
          and V(i, "across_flats") == V("iso-4032-m" + i.rsplit("-m", 1)[1], "across_flats")
          for i in fam("iso-4035-") if has4032(i)))
check("a nyloc is taller than the ISO 4032 nut, same flats where both are ISO sizes M3 to M8",
      all(V(i, "height") > V("iso-4032-m" + i.rsplit("-m", 1)[1], "thickness")
          and V(i, "across_flats") == V("iso-4032-m" + i.rsplit("-m", 1)[1], "across_flats")
          for i in fam("iso-7040-") if has4032(i)))
check("a flange is wider than the hexagon's corners, and thicker than its rim",
      all(V(i, "flange_dia") > V(i, "across_corners_min") and V(i, "flange_thickness") < V(i, "thickness")
          and V(i, "bearing_dia_min") < V(i, "flange_dia") for i in fam("din-en-1661-")))
check("a square thin nut is thinner than the hex ISO 4032 nut; a DIN 557 nut thicker than DIN 562",
      all(V(i, "thickness") < V("iso-4032-m" + i.rsplit("-m", 1)[1], "thickness") for i in fam("din-562-")
          if has4032(i))
      and all(V(i, "thickness") > V("din-562-m" + i.rsplit("-m", 1)[1], "thickness") for i in fam("din-557-")))
check("every tolerance is a minimum under the maximum, and small",
      all(p["tol"][1] == 0 and -1.0 < p["tol"][0] < 0 for i in IDS for p in E[i]["params"].values() if p["tol"]))
check("the pitch is the coarse pitch of the thread (shared with ISO 4032 where that exists)",
      all(V(i, "pitch") == V(j, "pitch") for i in IDS for j in ["iso-4032-m" + i.rsplit("-m", 1)[1]]
          if j in E))
check("verified values cite two kinds from two publishers (the validator holds it; counted here)",
      sum(1 for i in IDS for p in E[i]["params"].values() if p["status"] == "verified") == 72)

# ═══════════════════════════════════════════════════════════════════════════
section("a few numbers, read off the fetched pages by hand")
pins = [("iso-4035-m3", "across_flats", 5.5), ("iso-4035-m3", "across_corners_min", 6.01),
        ("iso-4035-m3", "thickness", 1.8), ("iso-4035-m8", "across_flats", 13), ("iso-4035-m8", "thickness", 4),
        ("iso-4035-m5", "across_corners_min", 8.79),
        ("iso-7040-m3", "height", 4.5), ("iso-7040-m6", "height", 8), ("iso-7040-m8", "height", 9.5),
        ("iso-7040-m10", "across_flats", 16), ("iso-7040-m12", "height", 14.9),
        ("din-en-1661-m6", "flange_dia", 14.2), ("din-en-1661-m6", "flange_thickness", 1.1),
        ("din-en-1661-m10", "across_flats", 16), ("din-en-1661-m8", "thickness", 8),
        ("din-562-m5", "across_corners_min", 10.2), ("din-562-m3", "thickness", 1.8),
        ("din-557-m8", "across_corners_max", 18.4), ("din-557-m8", "thickness", 6.5),
        ("din-557-m5", "bearing_dia_min", 6.7)]
for i, n, v in pins:
    check(f"{i}.{n} = {v}", math.isclose(V(i, n), v, abs_tol=1e-9), V(i, n))
check("the disagreements are not smoothed: ISO 4035 M3 pitch is 0.5, not TorqBolt's 0.45",
      V("iso-4035-m3", "pitch") == 0.5 and E["iso-4035-m3"]["params"]["pitch"]["source"] == ["fastenit-iso4035"])
check("  ISO 7040 M10 across flats is 16, TorqBolt's 17 is not cited",
      "torqbolt-iso7040" not in E["iso-7040-m10"]["params"]["across_flats"]["source"])

# ═══════════════════════════════════════════════════════════════════════════
section("the queries find their entry, and a size not entered answers none")
found = {"M3 ISO 4035 thin hex nut": "iso-4035-m3", "M5 ISO 4035 jam nut": "iso-4035-m5",
         "M2.5 ISO 4035 thin hex nut": "iso-4035-m2.5",
         "M6 nyloc lock nut ISO 7040": "iso-7040-m6", "ISO 7040 M12": "iso-7040-m12",
         "M8 DIN EN 1661 flange nut": "din-en-1661-m8",
         "M4 DIN 562 thin square nut": "din-562-m4", "M2.5 DIN 562 thin square nut": "din-562-m2.5",
         "M6 DIN 557 square nut": "din-557-m6"}
for q, want in found.items():
    r = pl.search(LIB, q)
    check(f"'{q}' finds {want}", r["status"] == "found" and r["entry"] == want, r)
r = pl.search(LIB, "M3 hex nut")
check("a plain hex nut still belongs to ISO 4032", r["status"] == "found" and r["entry"] == "iso-4032-m3", r)
for q in ("M10 ISO 4035 thin hex nut", "M14 ISO 7040 nyloc nut", "M3 DIN 557 square nut",
          "M4 DIN EN 1661 flange nut", "M10 DIN 562 thin square nut", "M16 ISO 4035 jam nut"):
    r = pl.search(LIB, q)
    check(f"'{q}' is not entered and answers none", r["status"] == "none", r)
check("every alias and name of the family finds its own entry",
      all(pl.search(LIB, n)["status"] == "found" and pl.search(LIB, n)["entry"] == i
          for i in IDS for n in [E[i]["name"], *E[i]["aliases"]]))
check("the note exists", (pl.ROOT / "notes" / "nuts-more.md").is_file())

raise SystemExit(report(min_checks=75))
