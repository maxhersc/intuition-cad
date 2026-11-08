"""Heat-set inserts and hex standoffs in the parts library (PARTS_LIBRARY.md step 4).

No kernel, no model, no network. The entries are checked against themselves
(a recommended hole is under the insert's knurled outside and over its thread,
a standoff's flats are wider than its thread) and a few numbers read by hand
off the fetched pages are pinned to catch an edit. Not entered, on purpose:
male-female standoffs and blind rivet nuts (no document read for them).
"""

from _harness import check, report, section

import parts_library as pl

LIB = pl.load()
CK = ["m2x3", "m2.5x4", "m3x5.7", "m3x3", "m3x4-voron", "m4x8.1", "m4x4", "m5x9.5", "m5x5.8"]
RX = ["m2x4", "m2.5x5.7", "m3x5.7", "m3x4", "m4x8.1", "m4x4", "m5x9.5"]
GEN = ["m2", "m2.5", "m3", "m4", "m5"]
WE = ["wurth-wa-sstii-m3-sw5.5-ff", "wurth-wa-sstii-m3-sw5-ff", "wurth-wa-sstii-m2.5-sw5-ff"]
NEW = ({f"cnc-kitchen-insert-{s}" for s in CK} | {f"ruthex-insert-{s}" for s in RX}
       | {f"generic-heat-set-insert-{s}" for s in GEN} | set(WE))
E_ = LIB.entries
val = lambda i, n: E_[i]["params"][n]["value"]

section("the entries load whole")
check("the library has no problem", not LIB.problems, LIB.problems[:3])
check("exactly the 24 new ids are there", len(NEW) == 24 and NEW <= set(E_), sorted(NEW - set(E_)))
check("every one is an active fastener with a solid", all(
    E_[i]["category"] == "fastener" and E_[i]["status"] == "active" and E_[i].get("body") for i in NEW))
check("every source is facts and inline, every value cites one", all(
    s["redistribution"] == "facts" for i in NEW for s in E_[i]["sources"].values())
    and all(p["source"] for i in NEW for p in E_[i]["params"].values()))

section("each part against itself")
inserts = [i for i in NEW if "insert" in i]
check("  a recommended hole is under the knurled outside and over the thread", all(
    val(i, "thread_dia") < val(i, "hole_dia") < val(i, "insert_od") for i in inserts))
check("  every maker's insert has a length, a tip under the hole and a wall", all(
    val(i, "tip_dia") < val(i, "hole_dia") and val(i, "min_wall") > 0 and val(i, "insert_length") > 0
    for i in inserts if "generic" not in i))
check("  generic rows: length range ordered, boss wider than the insert", all(
    val(i, "length_min") < val(i, "length_max") and val(i, "boss_od_min") > val(i, "insert_od")
    for i in inserts if "generic" in i))
mono = lambda prefix, keys, name: [val(f"{prefix}{k}", name) for k in keys]
check("  generic hole and outside grow with the thread M2 to M5",
      mono("generic-heat-set-insert-", GEN, "hole_dia") == sorted(mono("generic-heat-set-insert-", GEN, "hole_dia"))
      and mono("generic-heat-set-insert-", GEN, "insert_od") == sorted(mono("generic-heat-set-insert-", GEN, "insert_od")))
check("  makers' standard-length holes grow M2, M3, M4, M5", mono("cnc-kitchen-insert-", ["m2x3", "m3x5.7", "m4x8.1", "m5x9.5"], "hole_dia")
      == [3.2, 4.0, 5.6, 6.4])
check("  standoffs: flats wider than the thread, the solid takes a length", all(
    val(i, "across_flats") > val(i, "thread_dia") and pl.uses_length(E_[i]) for i in WE))
check("  an insert of one length has no `length`; a generic one takes it",
      not pl.uses_length(E_["ruthex-insert-m3x5.7"]) and pl.uses_length(E_["generic-heat-set-insert-m3"]))

section("pinned numbers, read by hand off the fetched pages")
check("CNC Kitchen M3 x 5.7: hole 4.0, outside 4.6, tip 3.9, wall 1.6, length 5.7", (
    val("cnc-kitchen-insert-m3x5.7", "hole_dia"), val("cnc-kitchen-insert-m3x5.7", "insert_od"),
    val("cnc-kitchen-insert-m3x5.7", "tip_dia"), val("cnc-kitchen-insert-m3x5.7", "min_wall"),
    val("cnc-kitchen-insert-m3x5.7", "insert_length")) == (4.0, 4.6, 3.9, 1.6, 5.7))
check("  and it is verified by the maker's blog and the table",
      E_["cnc-kitchen-insert-m3x5.7"]["params"]["hole_dia"]["status"] == "verified")
check("ruthex M4 x 8.1: hole 5.6, outside 6.3, wall 2.1", (val("ruthex-insert-m4x8.1", "hole_dia"),
      val("ruthex-insert-m4x8.1", "insert_od"), val("ruthex-insert-m4x8.1", "min_wall")) == (5.6, 6.3, 2.1))
check("ruthex M2.5 is 5.7 long, CNC Kitchen's M2.5 is 4.0 (two makers, two parts)",
      val("ruthex-insert-m2.5x5.7", "insert_length") == 5.7 and val("cnc-kitchen-insert-m2.5x4", "insert_length") == 4.0)
check("CNC Kitchen M3 Voron: hole 4.4, outside 5.0", (val("cnc-kitchen-insert-m3x4-voron", "hole_dia"),
      val("cnc-kitchen-insert-m3x4-voron", "insert_od")) == (4.4, 5.0))
check("generic M3: hole 4.0, outside 4.6, 4 to 6 long; M4 hole 5.3 (not the makers' 5.6)",
      (val("generic-heat-set-insert-m3", "hole_dia"), val("generic-heat-set-insert-m3", "insert_od"),
       val("generic-heat-set-insert-m3", "length_min"), val("generic-heat-set-insert-m3", "length_max")) == (4.0, 4.6, 4.0, 6.0)
      and val("generic-heat-set-insert-m4", "hole_dia") == 5.3)
check("Wuerth M3: SW 5.5 and SW 5 are separate entries; M2.5 is SW 5",
      val(WE[0], "across_flats") == 5.5 and val(WE[1], "across_flats") == 5.0 and val(WE[2], "across_flats") == 5.0)
check("  the SW 5.5 list has 26 lengths 5 to 40, the SW 5 list 4, M2.5 nine",
      (len(E_[WE[0]]["variants"]), len(E_[WE[1]]["variants"]), len(E_[WE[2]]["variants"])) == (26, 4, 9)
      and "L 40 mm (970400321)" in E_[WE[0]]["variants"] and "L 25 mm (970250351)" not in E_[WE[1]]["variants"])

section("queries")
def q(text):
    return pl.search(LIB, text)
r = q("ruthex M4 standard heat-set insert")
check("the standard ruthex M4 is found, not its short", r["status"] == "found" and r["entry"] == "ruthex-insert-m4x8.1", r)
r = q("ruthex M5 standard insert")
check("the ruthex M5 is found", r["status"] == "found" and r["entry"] == "ruthex-insert-m5x9.5", r)
r = q("generic M5 heat-set insert")
check("a generic size is found", r["status"] == "found" and r["entry"] == "generic-heat-set-insert-m5", r)
r = q("Wuerth WA-SSTII M2.5 SW 5 hex standoff female-female")
check("a standoff is found", r["status"] == "found" and r["entry"] == "wurth-wa-sstii-m2.5-sw5-ff", r)
r = q("ruthex M3 heat-set insert")
check("a size with several makers' parts asks, and does not pick",
      r["status"] == "ambiguous" and {"ruthex-insert-m3x5.7", "ruthex-insert-m3x4"} <= set(r["candidates"]), r)
r = q("ruthex M6 heat-set insert")
check("an un-entered size answers none", r["status"] == "none", r)
r = q("Wuerth WA-SSTII M4 hex standoff female-female")
check("an un-entered standoff size answers none", r["status"] == "none", r)
bad = [(i, t) for i in sorted(NEW) for t in [E_[i]["name"], *E_[i]["aliases"]]
       if not (q(t)["status"] == "found" and q(t)["entry"] == i)]
check("  (checked one by one)", not bad, bad[:4])

raise SystemExit(report(min_checks=24))
