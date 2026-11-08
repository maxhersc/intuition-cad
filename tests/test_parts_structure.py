"""The `structure` family of the parts library: aluminium extrusion and its hardware.

No kernel, no model, no network (PARTS_LIBRARY.md, step 4). What is load-bearing:

  * THE SET IS EXACT. A profile or nut that appears or vanishes changes what the
    agents are told is real, so the ids are pinned, not counted.
  * THE NUMBERS AGREE WITH THEMSELVES: a slot opening is narrower than the
    profile and wider than nothing, a hammer nut is wider than the opening it
    passes through, a 2040 is two 2020 modules in one direction, a core bore is
    narrower than the slot.
  * A FEW VALUES ARE PINNED BY HAND from the pages they were read from, so a slip
    in a JSON file is caught even if it stays self-consistent.
  * NOTHING IS CLAIMED VERIFIED: every source of this family is a manufacturer's
    catalogue or drawing, so no value has two kinds. A proposed entry carries no
    numbers; a profile that was not entered (4545) answers none.
"""

from _harness import check, report, section

import parts_library as pl

LIB = pl.load()
E = LIB.entries
S = lambda q: pl.search(LIB, q)
V = lambda eid, name: E[eid]["params"][name]["value"]

IDS = {
    "tslot-item-p5-2020", "tslot-item-p5-2040", "tslot-item-p5-4040",
    "tslot-motedis-b6-2020", "tslot-motedis-b6-2040",
    "tslot-motedis-i6-3030l", "tslot-motedis-i8-4040-2nvs",
    "tslot-halu-s6-2020", "tslot-halu-s6-2040",
    "tnut-motedis-b6-hd-m4", "tnut-motedis-b6-hd-m5", "tnut-motedis-b6-hd-m6",
    "tnut-motedis-b6-plate-m5",
    "tnut-motedis-i6-spring-ball-m5", "bracket-2020-corner",
}
mine = {i for i, e in E.items() if e["category"] == "structure"}

# ═══════════════════════════════════════════════════════════════════════════
section("the library loads and the set is exact")
check("the whole library loads with no problem", LIB.problems == [], LIB.problems)
check("exactly the structure ids", mine == IDS, sorted(mine ^ IDS))
check("each file is named for its id", all(
    (pl.ROOT / "structure" / f"{i}.json").is_file() for i in IDS))
PROPOSED = {"tnut-motedis-i6-spring-ball-m5", "bracket-2020-corner"}
check("the two proposed entries carry no numbers",
      all(E[i]["status"] == "proposed" and not E[i]["params"] and not E[i]["interfaces"] for i in PROPOSED))
active = IDS - PROPOSED
check("no value is claimed verified: every source here is one kind of document",
      all(p["status"] == "single-source" for i in active for p in E[i]["params"].values()))
check("every source is a cited manufacturer document recorded as facts, read today", all(
    s["redistribution"] == "facts" and s["retrieved"] == "2026-11-07"
    and s["kind"] in ("manufacturer-catalogue", "manufacturer-drawing")
    for i in active for s in E[i]["sources"].values()))

# ═══════════════════════════════════════════════════════════════════════════
section("the profiles agree with themselves")
profiles = {i for i in active if i.startswith("tslot-")}
check("nine profiles", len(profiles) == 9, sorted(profiles))
for i in sorted(profiles):
    ox, oy = V(i, "outer_x"), V(i, "outer_y")
    op, dp = V(i, "slot_opening"), V(i, "slot_depth")
    bore = V(i, "core_bore_dia") if "core_bore_dia" in E[i]["params"] else V(i, "core_thread_dia")
    check(f"{i}: 0 < slot opening < outer size", 0 < op < min(ox, oy), (op, ox, oy))
    check(f"{i}: the slot is shallower than half the profile", 0 < dp < min(ox, oy) / 2, dp)
    check(f"{i}: the core is narrower than half the profile", 0 < bore < min(ox, oy) / 2, bore)
    check(f"{i}: the bore interface names a parameter that exists",
          any(f["kind"] == "hole" and f["dia"] in E[i]["params"] for f in E[i]["interfaces"]))
    check(f"{i}: a face interface exists", any(f["kind"] == "face" for f in E[i]["interfaces"]))
for a, b in (("tslot-item-p5-2020", "tslot-item-p5-2040"), ("tslot-motedis-b6-2020", "tslot-motedis-b6-2040"),
             ("tslot-halu-s6-2020", "tslot-halu-s6-2040")):
    check(f"{b}: 2040 is 2 x the 2020 in one direction, the same in the other",
          V(b, "outer_x") == V(a, "outer_x") and V(b, "outer_y") == 2 * V(a, "outer_y"))
    check(f"{b}: the same slot as its 2020", V(b, "slot_opening") == V(a, "slot_opening")
          and V(b, "slot_depth") == V(a, "slot_depth"))
check("haluminium: a 2040 weighs about twice a 2020 (less than 2x, more than 1.5x)",
      1.5 < V("tslot-halu-s6-2040", "mass_per_1000mm") / V("tslot-halu-s6-2020", "mass_per_1000mm") < 2)
check("item 40x40 is 2 x 20 each way", V("tslot-item-p5-4040", "outer_x") == 2 * V("tslot-item-p5-2020", "outer_x"))
check("the Motedis I-type slot 5 page agrees with item on opening and depth (cited twice)",
      len(E["tslot-item-p5-2020"]["params"]["slot_opening"]["source"]) == 2
      and len(E["tslot-item-p5-2020"]["params"]["slot_depth"]["source"]) == 2)

# ═══════════════════════════════════════════════════════════════════════════
section("the nuts fit the slots they are for")
for m in (4, 5, 6):
    i = f"tnut-motedis-b6-hd-m{m}"
    check(f"{i}: thread is M{m}", V(i, "thread_dia") == m)
    check(f"{i}: wider than the slot opening it passes through", V(i, "width") > V("tslot-motedis-b6-2020", "slot_opening"))
    check(f"{i}: length also wider than the opening", V(i, "length") > V("tslot-motedis-b6-2020", "slot_opening"))
    check(f"{i}: lower than the slot is deep", V(i, "height") < V("tslot-motedis-b6-2020", "slot_depth"))
p = "tnut-motedis-b6-plate-m5"
check("the threaded plate is wider than the slot opening and thinner than the slot is deep",
      V(p, "width") > V("tslot-motedis-b6-2020", "slot_opening") and V(p, "height") < V("tslot-motedis-b6-2020", "slot_depth"))

# ═══════════════════════════════════════════════════════════════════════════
section("a few values pinned by hand from the pages")
check("item 2020 slot opening 5, depth 6.35, core bore 4.3, lip 1.8, cavity 11.5",
      (V("tslot-item-p5-2020", "slot_opening"), V("tslot-item-p5-2020", "slot_depth"),
       V("tslot-item-p5-2020", "core_bore_dia"), V("tslot-item-p5-2020", "lip_thickness"),
       V("tslot-item-p5-2020", "slot_inner_width")) == (5, 6.35, 4.3, 1.8, 11.5))
check("item 2020 mass 0.48 kg/m", V("tslot-item-p5-2020", "mass_per_1000mm") == 480)
check("Motedis 2020 B slot 6: opening 6, depth 5.5, M6 core",
      (V("tslot-motedis-b6-2020", "slot_opening"), V("tslot-motedis-b6-2020", "slot_depth"),
       V("tslot-motedis-b6-2020", "core_thread_dia")) == (6, 5.5, 6))
check("Motedis 30x30L slot 6 depth 9.9; 40x40 slot 8 depth 12",
      (V("tslot-motedis-i6-3030l", "slot_depth"), V("tslot-motedis-i8-4040-2nvs", "slot_opening"),
       V("tslot-motedis-i8-4040-2nvs", "slot_depth")) == (9.9, 8, 12))
check("haluminium 2020: slot 6.2, T-slot height 6.1, hole 5, 0.50 kg/m, 2040 0.90 kg/m",
      (V("tslot-halu-s6-2020", "slot_opening"), V("tslot-halu-s6-2020", "slot_depth"),
       V("tslot-halu-s6-2020", "core_bore_dia"), V("tslot-halu-s6-2020", "mass_per_1000mm"),
       V("tslot-halu-s6-2040", "mass_per_1000mm")) == (6.2, 6.1, 5, 500, 900))
check("Motedis heavy-duty T-nut 12 x 11.5 x 4; threaded plate 14 x 9 x 2.5",
      (V("tnut-motedis-b6-hd-m5", "length"), V("tnut-motedis-b6-hd-m5", "width"), V("tnut-motedis-b6-hd-m5", "height"),
       V(p, "length"), V(p, "width"), V(p, "height")) == (12, 11.5, 4, 14, 9, 2.5))

# ═══════════════════════════════════════════════════════════════════════════
section("queries find their entry; what was not entered answers none")
for q, want in (("item Profil 5 20x20", "tslot-item-p5-2020"), ("item Profile 5 20x40", "tslot-item-p5-2040"),
                ("item Profil 5 40x40", "tslot-item-p5-4040"),
                ("2020 B-type slot 6 extrusion Motedis", "tslot-motedis-b6-2020"),
                ("Motedis 20x40 B-type slot 6", "tslot-motedis-b6-2040"),
                ("Motedis 30x30L I-type slot 6", "tslot-motedis-i6-3030l"),
                ("Motedis 40x40 2NVS I-type slot 8", "tslot-motedis-i8-4040-2nvs"),
                ("HY-S6-2040", "tslot-halu-s6-2040"), ("haluminium S6 20x20", "tslot-halu-s6-2020"),
                ("M4 T-nut for slot 6 B-type Motedis", "tnut-motedis-b6-hd-m4"),
                ("M5 T-nut for slot 6 B-type Motedis", "tnut-motedis-b6-hd-m5"),
                ("M6 heavy duty steel T-nut B-type slot 6", "tnut-motedis-b6-hd-m6"),
                ("M5 threaded plate slot 6", "tnut-motedis-b6-plate-m5"),
                ("M5 spring ball T-nut slot 6 I-type Motedis", "tnut-motedis-i6-spring-ball-m5"),
                ("2020 corner bracket T-slot", "bracket-2020-corner")):
    r = S(q)
    check(f"{q!r} finds {want}", r["status"] == "found" and r["entry"] == want, r)
for q in ("4545 T-slot extrusion", "2060 T-slot extrusion", "M8 T-nut for slot 6 B-type Motedis", "Motedis 60x60 profile"):
    check(f"{q!r} answers none", S(q)["status"] == "none", S(q))
check("the proposed entry's lookup says it has no numbers",
      "NO numbers" in pl.render(LIB, S("2020 corner bracket T-slot")))
check("every alias of every entry here finds it", all(
    S(a).get("entry") == i for i in IDS for a in [E[i]["name"]] + E[i]["aliases"]))

raise SystemExit(report(min_checks=100))
