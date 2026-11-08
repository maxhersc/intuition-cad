"""Hole sheets (not solids): ISO 261/262 pitches, ISO 273 sheets for sizes the first slice
did not have, DIN 974-1 counterbores for ISO 4762 heads, and the ISO 15065 countersink
(proposed, no numbers).

No kernel, no model, no network. What is load-bearing:

  * THE NUMBERS AGREE WITH THEMSELVES AND WITH THE SOLIDS ALREADY THERE: a coarse pitch
    equals the ISO 4762 entry's pitch, a counterbore is wider than the head and at least
    as deep as the head is tall, a clearance series rises fine < medium < coarse and a tap
    drill is the diameter less the pitch.
  * A SIZE NOT ENTERED ANSWERS NONE: an M9 counterbore or an M18 clearance hole is not
    answered with its neighbour.
  * THE COUNTERSINK STAYS NUMBERLESS until a table with stated terms has been read.
"""

from _harness import check, report, section

import parts_library as pl

LIB = pl.load()
E = LIB.entries


def v(eid, name):
    return E[eid]["params"][name]["value"]


PITCH = ["1", "1.2", "1.4", "1.6", "1.8", "2", "2.5", "3", "3.5", "4", "5", "6", "7", "8",
         "10", "12", "14", "16", "18", "20", "22", "24"]
HOLES = ["1", "1.2", "1.4", "14", "16", "20", "24"]
CB = ["3", "4", "5", "6", "8", "10", "12"]
NEW = ({f"iso-261-m{s}-pitch" for s in PITCH} | {f"iso-273-m{s}-holes" for s in HOLES}
       | {f"din-974-1-m{s}-counterbore" for s in CB} | {"iso-15065-countersink"})

section("the library loads whole with the new sheets")
check("no problems", LIB.problems == [], LIB.problems[:3])
check("every new id present", NEW <= set(E), sorted(NEW - set(E)))
check("37 new ids", len(NEW) == 37, len(NEW))
check("no new id collides with the first slice's ISO 273 sheets",
      not (NEW & {f"iso-273-m{s}-holes" for s in ("2", "2.5", "3", "4", "5", "6", "8")}))

section("pitches")
for s in PITCH:
    e = f"iso-261-m{s}-pitch"
    c, f1 = v(e, "coarse_pitch"), v(e, "fine_pitch")
    check(f"M{s}: fine pitch finer than coarse", 0 < f1 < c, (c, f1))
    check(f"M{s}: thread_dia", v(e, "thread_dia") == float(s))
    if "fine_pitch_2" in E[e]["params"]:
        check(f"M{s}: second fine pitch is the smaller", 0 < v(e, "fine_pitch_2") < f1)
for a, b in zip(PITCH, PITCH[1:]):
    check(f"coarse pitch never falls from M{a} to M{b}",
          v(f"iso-261-m{a}-pitch", "coarse_pitch") <= v(f"iso-261-m{b}-pitch", "coarse_pitch"))
for s in ("2", "2.5", "3", "4", "5", "6", "8"):
    check(f"M{s}: coarse pitch equals the ISO 4762 entry's",
          v(f"iso-261-m{s}-pitch", "coarse_pitch") == v(f"iso-4762-m{s}", "pitch"))
    check(f"M{s}: and the ISO 273 sheet's",
          v(f"iso-261-m{s}-pitch", "coarse_pitch") == v(f"iso-273-m{s}-holes", "pitch"))
for s, c, f in (("3", 0.5, 0.35), ("8", 1.25, 1.0), ("12", 1.75, 1.5), ("24", 3.0, 2.0)):
    check(f"M{s} pinned {c}/{f}", v(f"iso-261-m{s}-pitch", "coarse_pitch") == c
          and v(f"iso-261-m{s}-pitch", "fine_pitch") == f)
check("M8 has two fine pitches 1 and 0.75",
      (v("iso-261-m8-pitch", "fine_pitch"), v("iso-261-m8-pitch", "fine_pitch_2")) == (1.0, 0.75))
check("M24 fine pitch cites the tapping page too",
      "optimas-tapping" in E["iso-261-m24-pitch"]["params"]["fine_pitch"]["source"])

section("ISO 273 sheets")
for s in HOLES:
    e = f"iso-273-m{s}-holes"
    check(f"M{s}: tap drill is diameter less pitch", abs(v(e, "tap_drill") - (v(e, "thread_dia") - v(e, "pitch"))) < 1e-9)
    check(f"M{s}: pitch equals the ISO 261 sheet", v(e, "pitch") == v(f"iso-261-m{s}-pitch", "coarse_pitch"))
    ser = [v(e, k) for k in ("clearance_fine", "clearance_medium", "clearance_coarse") if k in E[e]["params"]]
    check(f"M{s}: clearance series rises", ser == sorted(ser) and len(set(ser)) == len(ser), ser)
    check(f"M{s}: clearance above the thread", all(x > float(s) for x in ser))
check("M14 pinned 15 / 15.5 / 16.5", (v("iso-273-m14-holes", "clearance_fine"), v("iso-273-m14-holes", "clearance_medium"),
      v("iso-273-m14-holes", "clearance_coarse")) == (15, 15.5, 16.5))
check("M24 pinned 25 / 26 / 28", (v("iso-273-m24-holes", "clearance_fine"), v("iso-273-m24-holes", "clearance_medium"),
      v("iso-273-m24-holes", "clearance_coarse")) == (25, 26, 28))
check("M16 tap drill 14", v("iso-273-m16-holes", "tap_drill") == 14)
check("the disagreement with Optimas on M14 stays in the notes", "DISAGREE" in E["iso-273-m14-holes"]["notes"])
check("a disagreeing value is single-source, an agreeing one verified",
      E["iso-273-m14-holes"]["params"]["clearance_medium"]["status"] == "single-source"
      and E["iso-273-m20-holes"]["params"]["clearance_medium"]["status"] == "verified")
check("M1.2 enters the medium series only", "clearance_fine" not in E["iso-273-m1.2-holes"]["params"])

section("counterbores")
for s in CB:
    e = f"din-974-1-m{s}-counterbore"
    dia, dep = v(e, "counterbore_dia"), v(e, "depth_flush")
    check(f"M{s}: wider than the thread", dia > float(s))
    if f"iso-4762-m{s}" in E:
        head_d, head_k = v(f"iso-4762-m{s}", "head_dia"), v(f"iso-4762-m{s}", "head_height")
        check(f"M{s}: wider than the ISO 4762 head ({head_d})", dia > head_d, (dia, head_d))
        check(f"M{s}: at least as deep as the head is tall ({head_k})", dep >= head_k, (dep, head_k))
    check(f"M{s}: single-source, as the note says", E[e]["params"]["counterbore_dia"]["status"] == "single-source")
for a, b in zip(CB, CB[1:]):
    check(f"counterbore grows from M{a} to M{b}", v(f"din-974-1-m{a}-counterbore", "counterbore_dia")
          < v(f"din-974-1-m{b}-counterbore", "counterbore_dia"))
check("M3 6.5 x 3, M6 11 x 6, M12 20 x 12",
      [(v(f"din-974-1-m{s}-counterbore", "counterbore_dia"), v(f"din-974-1-m{s}-counterbore", "depth_flush"))
       for s in ("3", "6", "12")] == [(6.5, 3.0), (11.0, 6.0), (20.0, 12.0)])

section("countersink: proposed, no numbers")
cs = E["iso-15065-countersink"]
check("proposed", cs["status"] == "proposed")
check("no params", not cs.get("params"))

section("lookups")
for q, eid in (("M5 fine pitch ISO 261", "iso-261-m5-pitch"), ("M1.4 coarse pitch ISO 261", "iso-261-m1.4-pitch"),
               ("M14 clearance hole", "iso-273-m14-holes"), ("M24 tap drill", "iso-273-m24-holes"),
               ("M6 counterbore DIN 974", "din-974-1-m6-counterbore"),
               ("M12 DIN 974-1 counterbore", "din-974-1-m12-counterbore"),
               ("ISO 15065 countersink", "iso-15065-countersink")):
    r = pl.search(LIB, q)
    check(f"{q!r} finds {eid}", r["status"] == "found" and r["entry"] == eid, r)
for q in ("M9 counterbore DIN 974", "M2 counterbore DIN 974", "M18 clearance hole", "M26 pitch ISO 261",
          "M30 fine pitch ISO 261"):
    check(f"{q!r} answers none", pl.search(LIB, q)["status"] == "none", pl.search(LIB, q)["status"])

raise SystemExit(report(min_checks=120))
