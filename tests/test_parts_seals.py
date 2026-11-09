"""Parts library, the `seals` family: AS568 O-rings and static groove sheets.

No kernel, no model, no network. The numbers are checked against themselves
(series cross-section constant, ID rising with the dash number, tolerance rising
with size, outside diameter = ID + 2 CS, groove depth under the cross-section,
groove wider than the ring) and a few are pinned by hand from the fetched pages
(Trelleborg catalogue Table 3, Seal & Design table, Minnesota Rubber table).
"""
from _harness import check, report, section

import parts_library as pl

LIB = pl.load()
E = LIB.entries
ORING = {f"as568-{d:03d}" for d in (*range(6, 31), *range(110, 121), *range(210, 221))}
GROOVES = {f"o-ring-groove-cs-{k}" for k in ("1.78", "2.62", "3.53")}

def v(eid, name):
    return E[eid]["params"][name]["value"]

section("the whole library loads clean and the family is exactly these ids")
check("no problems", not LIB.problems, LIB.problems)
check("validate_all finds nothing", not pl.validate_all(E))
mine = {i for i, e in E.items() if i.startswith(("as568-", "o-ring-groove-"))}
check("exact id set (47 rings, 3 groove sheets)", mine == ORING | GROOVES, sorted(mine ^ (ORING | GROOVES)))
check("all in category interface, active, no body", all(E[i]["category"] == "interface"
      and E[i]["status"] == "active" and "body" not in E[i] for i in mine))

section("rings against themselves")
SERIES = {"0": (range(6, 31), 1.78), "1": (range(110, 121), 2.62), "2": (range(210, 221), 3.53)}
for name, (rng, cs) in SERIES.items():
    ids = [f"as568-{d:03d}" for d in rng]
    check(f"series {name}: cross-section constant {cs}", all(v(i, "cross_section") == cs for i in ids))
    idd = [v(i, "inside_dia") for i in ids]
    check(f"series {name}: inside diameter strictly rises with dash number", all(a < b for a, b in zip(idd, idd[1:])), idd)
    tl = [E[i]["params"]["inside_dia"]["tol"][1] for i in ids]
    check(f"series {name}: ID tolerance never falls with size", all(a <= b for a, b in zip(tl, tl[1:])), tl)
    check(f"series {name}: tolerance symmetric", all(E[i]["params"]["inside_dia"]["tol"][0] == -E[i]["params"]["inside_dia"]["tol"][1] for i in ids))
    check(f"series {name}: outside = ID + 2 CS", all(abs(v(i, "outside_dia") - (v(i, "inside_dia") + 2 * cs)) < 1e-6 for i in ids))
    check(f"series {name}: values verified, two kinds", all(E[i]["params"]["inside_dia"]["status"] == "verified" for i in ids))
check("CS tolerance 0.08 / 0.08 / 0.10 by series", E["as568-010"]["params"]["cross_section"]["tol"] == [-0.08, 0.08]
      and E["as568-110"]["params"]["cross_section"]["tol"] == [-0.08, 0.08] and E["as568-210"]["params"]["cross_section"]["tol"] == [-0.1, 0.1])

section("pinned by hand")
check("-010 6.07 x 1.78 +/-0.13", v("as568-010", "inside_dia") == 6.07 and E["as568-010"]["params"]["inside_dia"]["tol"] == [-0.13, 0.13])
check("-030 41.00 +/-0.33", v("as568-030", "inside_dia") == 41.0 and E["as568-030"]["params"]["inside_dia"]["tol"][1] == 0.33)
check("-113 tolerance 0.18 and the Apple disagreement is in the notes", E["as568-113"]["params"]["inside_dia"]["tol"][1] == 0.18
      and "DISAGREEMENT" in E["as568-113"]["notes"])
check("-120 25.07 x 2.62", v("as568-120", "inside_dia") == 25.07)
check("-220 34.52 x 3.53 +/-0.30", v("as568-220", "inside_dia") == 34.52 and E["as568-220"]["params"]["inside_dia"]["tol"][1] == 0.30)

section("groove sheets against themselves")
for k, cs in (("1.78", 1.78), ("2.62", 2.62), ("3.53", 3.53)):
    i = f"o-ring-groove-cs-{k}"
    d, w = v(i, "static_gland_depth"), v(i, "static_groove_width")
    check(f"{k}: depth under the cross-section", 0 < d < cs)
    check(f"{k}: groove wider than the ring", w > cs)
    check(f"{k}: squeeze = CS - depth", abs(v(i, "static_squeeze") - (cs - d)) < 1e-6)
    check(f"{k}: Apple ranges ordered and depth under CS", v(i, "radial_gland_depth_min") < v(i, "radial_gland_depth_max") < cs
          and v(i, "axial_gland_depth_min") < v(i, "axial_gland_depth_max") < cs)
    check(f"{k}: face-seal width > depth, no backup width > CS", v(i, "face_seal_groove_width") > v(i, "face_seal_groove_depth")
          and v(i, "groove_width_no_backup") > cs)
    check(f"{k}: disagreement on width kept in notes", "DISAGREEMENT" in E[i]["notes"])
check("1.78 depth 1.30 width 2.03; 2.62 depth 2.08 width 2.92; 3.53 depth 2.85 width 3.94",
      (v("o-ring-groove-cs-1.78", "static_gland_depth"), v("o-ring-groove-cs-1.78", "static_groove_width")) == (1.30, 2.03)
      and (v("o-ring-groove-cs-2.62", "static_gland_depth"), v("o-ring-groove-cs-2.62", "static_groove_width")) == (2.08, 2.92)
      and (v("o-ring-groove-cs-3.53", "static_gland_depth"), v("o-ring-groove-cs-3.53", "static_groove_width")) == (2.85, 3.94))

section("queries")
for q, want in (("AS568-010 O-ring", "as568-010"), ("O-ring 110", "as568-110"), ("AS568 -220", "as568-220"),
                ("O-ring groove 2.62", "o-ring-groove-cs-2.62"), ("AS568 O-ring groove 1.78", "o-ring-groove-cs-1.78")):
    r = pl.search(LIB, q)
    check(f"{q!r} finds {want}", r["status"] == "found" and r["entry"] == want, r)
for q in ("O-ring 031", "AS568-005", "AS568-121", "AS568-221", "AS568-102"):
    check(f"{q!r} (not entered) answers none", pl.search(LIB, q)["status"] == "none")
check("O-ring 1.78 is ambiguous, never picked", pl.search(LIB, "O-ring 1.78")["status"] == "ambiguous")

raise SystemExit(report(min_checks=58))
