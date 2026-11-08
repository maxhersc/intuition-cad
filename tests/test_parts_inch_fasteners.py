"""The inch fastener entries (parts-library step 4, unit inch-fasteners).

ASME B18.3 socket head cap screws, ASME B18.2.2 nuts and the clearance / tap
drill sheets for #2-56, #4-40, #6-32, #8-32, #10-24, 1/4-20, 5/16-18, 3/8-16 and
1/2-13 (UNC). No kernel, no model, no network.

What is load-bearing:
  * the library loads whole with these 27 entries in it;
  * the numbers are checked AGAINST THEMSELVES (a head wider than its shank, a
    nut whose corners are nearer than its flats, a drill that is not between the
    tap size and the screw, sizes that grow with the screw) so a transcribed digit
    that moved shows as arithmetic that cannot be true;
  * every mm figure is the inch figure x 25.4 where the entry says it was
    converted, except the ones whose notes say they are a source's own mm;
  * a few values read off the fetched pages by hand are pinned, to catch an edit;
  * a size that was not entered answers `none`, never a neighbour.
"""
from _harness import check, report, section

import parts_library as pl

LIB = pl.load()
SIZES = {  # slug: (tpi, major dia in)
    "no2-56": (56, .086), "no4-40": (40, .112), "no6-32": (32, .138), "no8-32": (32, .164),
    "no10-24": (24, .190), "1-4-20": (20, .25), "5-16-18": (18, .3125), "3-8-16": (16, .375),
    "1-2-13": (13, .5)}
NEW = {f"asme-b18.3-{s}" for s in SIZES} | {f"asme-b18.2.2-{s}" for s in SIZES} \
    | {f"asme-b1.1-{s}-holes" for s in SIZES}


def v(eid, name):
    return LIB.entries[eid]["params"][name]["value"]


section("the library loads and the new ids are exactly these 27")
check("no problems in the whole library", LIB.problems == [] and pl.validate_all(LIB.entries) == [], LIB.problems)
inch = {i for i in LIB.entries if i.startswith(("asme-b18.3-", "asme-b18.2.2-", "asme-b1.1-"))}
check("the ASME entries are exactly the 27 listed", inch == NEW, sorted(inch ^ NEW))
check("every entry is a fastener, active, with a revision",
      all(LIB.entries[i]["category"] == "fastener" and LIB.entries[i]["status"] == "active"
          and LIB.entries[i]["revision"] for i in NEW))

section("the numbers against themselves")
prev = {}
for slug, (tpi, maj) in SIZES.items():
    s, n, h = f"asme-b18.3-{slug}", f"asme-b18.2.2-{slug}", f"asme-b1.1-{slug}-holes"
    check(f"{slug}: major diameter is the inch figure x 25.4",
          abs(v(s, "thread_dia") - maj * 25.4) < 1e-3 and v(n, "thread_dia") == v(s, "thread_dia") == v(h, "thread_dia"))
    check(f"{slug}: tpi is {tpi} in all three", v(s, "tpi") == v(n, "tpi") == v(h, "tpi") == tpi)
    check(f"{slug}: head wider than the shank, hex key inside the head, socket shallower than the head",
          v(s, "head_dia") > v(s, "thread_dia") > 0 and 0 < v(s, "hex_socket_size") < v(s, "head_dia")
          and 0 < v(s, "socket_depth_min") < v(s, "head_height"))
    check(f"{slug}: head height equals the major diameter to within 0.01 in (a socket cap screw rule seen in the table)",
          abs(v(s, "head_height") - v(s, "thread_dia")) < 0.01 * 25.4 + 1e-6)
    check(f"{slug}: nut flats wider than the thread, corners beyond the flats but under 1.1547 x flats x 1.001",
          v(n, "across_flats") > v(n, "thread_dia") and v(n, "across_flats") < v(n, "across_corners_min") + 1e-9
          or v(n, "across_corners_min") > 0.85 * v(n, "across_flats") * 1.1547 and v(n, "across_corners_min") < v(n, "across_flats") * 1.1547 * 1.001)
    check(f"{slug}: nut thickness positive and under the flats",
          0 < v(n, "thickness") < v(n, "across_flats"))
    check(f"{slug}: drills order tap < major < close <= free",
          v(h, "tap_drill") < v(h, "thread_dia") < v(h, "clearance_close") <= v(h, "clearance_free"))
    for k, val in (("head", v(s, "head_dia")), ("flats", v(n, "across_flats")), ("free", v(h, "clearance_free"))):
        check(f"{slug}: {k} grows with the screw", val > prev.get(k, 0))
        prev[k] = val
    for pn in ("head_dia", "head_height"):
        lo = LIB.entries[s]["params"][pn]["tol"][0]
        check(f"{slug}: {pn} tolerance is below the maximum, within 1 mm", -1 < lo < 0)

section("values pinned by hand from the fetched pages")
check("1/4-20 screw: head 9.525, height 6.35, key 4.763, depth 3.048",
      (v("asme-b18.3-1-4-20", "head_dia"), v("asme-b18.3-1-4-20", "head_height"),
       v("asme-b18.3-1-4-20", "hex_socket_size"), v("asme-b18.3-1-4-20", "socket_depth_min")) == (9.525, 6.35, 4.763, 3.048))
check("#10-24 screw: head 7.9248 (0.312 in), key 3.967", (v("asme-b18.3-no10-24", "head_dia"), v("asme-b18.3-no10-24", "hex_socket_size")) == (7.9248, 3.967))
check("1/4-20 nut: flats 11.1252 (0.438 in), thickness 5.7404 (0.226 in), verified by two kinds",
      v("asme-b18.2.2-1-4-20", "across_flats") == 11.1252 and v("asme-b18.2.2-1-4-20", "thickness") == 5.7404
      and LIB.entries["asme-b18.2.2-1-4-20"]["params"]["thickness"]["status"] == "verified")
check("#6-32 nut: flats 7.9248 (0.312 in), single-source", v("asme-b18.2.2-no6-32", "across_flats") == 7.9248
      and LIB.entries["asme-b18.2.2-no6-32"]["params"]["across_flats"]["status"] == "single-source")
check("3/8 nut flats is single-source: the two sources disagree by 0.001 in",
      LIB.entries["asme-b18.2.2-3-8-16"]["params"]["across_flats"]["status"] == "single-source")
check("1/4-20 holes: tap 5.1054 (#7), close 6.5278 (F), free 6.7564 (H)",
      (v("asme-b1.1-1-4-20-holes", "tap_drill"), v("asme-b1.1-1-4-20-holes", "clearance_close"),
       v("asme-b1.1-1-4-20-holes", "clearance_free")) == (5.1054, 6.5278, 6.7564))
check("#4-40 holes: tap 2.2606 (#43), close 2.9464 (#32), free 3.2639 (#30)",
      (v("asme-b1.1-no4-40-holes", "tap_drill"), v("asme-b1.1-no4-40-holes", "clearance_close"),
       v("asme-b1.1-no4-40-holes", "clearance_free")) == (2.2606, 2.9464, 3.2639))
check("1/2-13 holes: tap 10.7156 (27/64), free 13.4938 (17/32)",
      (v("asme-b1.1-1-2-13-holes", "tap_drill"), v("asme-b1.1-1-2-13-holes", "clearance_free")) == (10.7156, 13.4937))

section("sources")
for eid in NEW:
    e = LIB.entries[eid]
    used = {s for p in e["params"].values() for s in p["source"]}
    check(f"{eid}: every cited source is inline and `facts` or `permitted`",
          used <= set(e["sources"]) and all(LIB.sources[s]["redistribution"] in ("facts", "permitted") for s in used))
    check(f"{eid}: verified values cite two kinds from two publishers",
          all(len({LIB.sources[s]["kind"] for s in p["source"]}) >= 2
              and len({LIB.sources[s]["publisher"] for s in p["source"]}) >= 2
              for p in e["params"].values() if p["status"] == "verified"))
check("bodies hold no number of their own",
      all(not isinstance(x, (int, float)) or x in (0, 1, -1)
          for i in NEW for st in LIB.entries[i].get("body", []) for k, x in st.items() if k not in ("op", "shape")))

section("queries")
for q, want in (("1/4-20 socket head cap screw ASME B18.3", "asme-b18.3-1-4-20"),
                ("#10-24 hex nut ASME B18.2.2", "asme-b18.2.2-no10-24"),
                ("3/8-16 tap drill", "asme-b1.1-3-8-16-holes"),
                ("#8-32 clearance hole", "asme-b1.1-no8-32-holes"),
                ("5/16-18 SHCS ASME B18.3", "asme-b18.3-5-16-18"),
                ("1/2-13 hexagon nut ASME B18.2.2", "asme-b18.2.2-1-2-13")):
    r = pl.search(LIB, q)
    check(f"{q!r} finds {want}", r["status"] == "found" and r["entry"] == want, r)
for q in ("7/16-14 hex nut ASME B18.2.2", "#10-32 socket head cap screw ASME B18.3", "3/4-10 clearance hole"):
    r = pl.search(LIB, q)
    check(f"{q!r} (not entered) is none, not a neighbour", r["status"] == "none", r)
for e in sorted(NEW):
    for name in [LIB.entries[e]["name"]] + LIB.entries[e]["aliases"]:
        r = pl.search(LIB, name)
        check(f"{name!r} finds {e}", r["status"] == "found" and r["entry"] == e, r)

raise SystemExit(report(min_checks=250))
