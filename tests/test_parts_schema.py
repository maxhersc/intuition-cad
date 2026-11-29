"""parts_library.py: the entry schema, the validator and the shipped entries (MAX-22).

No kernel, no model, no network. What is load-bearing:

  * THE LIBRARY RULE IS CODE: no value without a source, `verified` only on two
    kinds of source from two publishers, a derived value only as its formula
    says, a source whose licence is not `facts`/`permitted` can never be cited.
    Each rule has a fixture that breaks exactly that rule and must be refused
    with that rule's reason, because a validator that refuses everything, or
    one that refuses nothing, passes a test that only loads good data.
  * THE SHIPPED ENTRIES ARE CHECKED AGAINST THEMSELVES. A transcription slip
    (a digit moved, a column shifted) shows as arithmetic that cannot be true:
    a tap drill that is not the major diameter minus the pitch, a hexagon whose
    corners are nearer than its flats, a washer whose bore is under the thread.
    The few pinned numbers below were read off the fetched pages by hand, once,
    and are here to catch an edit, not to be the source.
  * A USER'S PARTS ARE LOADED BY THE SAME RULES, from inside the project folder
    only, and a bad file is named and left out while the rest still loads.
  * NOTHING HERE NEEDS THE KERNEL: `parts_library` imports neither it nor the
    pipeline.
"""

import copy
import json
import re
import tempfile
from pathlib import Path

from _harness import ROOT, check, report, section

import parts_library as pl

LIB = pl.load()
SRC = pl.ROOT / pl.SOURCES_FILE

# ═══════════════════════════════════════════════════════════════════════════
section("the shipped library loads whole")
check("it loads with no problem", not LIB.problems, LIB.problems[:3])
# The first slice's 33 entries, by id. The library grows family by family
# (PARTS_LIBRARY.md, step 4), each family with its own note and test, so the
# counts below are held over THIS set and a new family never edits them.
FIRST = {f"{std}-m{s}" for std in ("iso-4762", "iso-4032", "iso-7089")
         for s in ("2", "2.5", "3", "4", "5", "6", "8")}
FIRST |= {f"iso-7380-1-m{s}" for s in ("3", "4", "5", "6", "8")}
FIRST |= {f"iso-273-m{s}-holes" for s in ("2", "2.5", "3", "4", "5", "6", "8")}
check("the first slice's 33 entries are all there: 7 screws, 5 button heads, 7 nuts, "
      "7 washers, 7 hole sheets", len(FIRST) == 33 and FIRST <= set(LIB.entries),
      sorted(FIRST - set(LIB.entries)))
FIRST_LIB = pl.Library()
FIRST_LIB.entries = {i: LIB.entries[i] for i in sorted(FIRST & set(LIB.entries))}
FIRST_SOURCES = {s for e in FIRST_LIB.entries.values() for p in e["params"].values()
                 for s in (p.get("source") or []) + (p.get("tol_source") or [])}
FIRST_LIB.sources = {s: LIB.sources[s] for s in FIRST_SOURCES if s in LIB.sources}
by = lambda prefix: sorted(e for e in FIRST if e.startswith(prefix))
check("  seven ISO 4762 sizes M2 to M8", len(by("iso-4762-")) == 7, by("iso-4762-"))
check("  five ISO 7380-1 sizes, M3 to M8 (the table starts at M3)",
      by("iso-7380-1-") == [f"iso-7380-1-m{n}" for n in ("3", "4", "5", "6", "8")], by("iso-7380-1-"))
check("  every first-slice entry is a fastener",
      {e["category"] for e in FIRST_LIB.entries.values()} == {"fastener"})
solid = sorted(i for i, e in FIRST_LIB.entries.items() if e.get("body"))
check("  20 entries carry a solid: screws, nuts and washers with every number they need",
      len(solid) == 20 and all(i.startswith(("iso-4762-", "iso-4032-", "iso-7089-")) for i in solid),
      solid)
check("    not the M6 nut (no thickness recorded), the button heads or the hole sheets",
      "iso-4032-m6" not in solid and not any(i.startswith(("iso-7380-1-", "iso-273-")) for i in solid))
# Every whole-library check below reads an entry with `.get`: a `proposed`
# entry carries no numbers, so it may have no params, interfaces or keep-outs,
# and the validator accepts it that way. A check that indexed them would crash
# on a valid library instead of judging it.
def _cited(e):
    """Every source id the entry cites: from its values, their tolerances, its
    interfaces and its keep-outs (an interface or keep-out may cite a source no
    value does)."""
    out = set()
    for p in (e.get("params") or {}).values():
        out |= set(p.get("source") or []) | set(p.get("tol_source") or [])
    for item in (e.get("interfaces") or []) + (e.get("keepouts") or []):
        out |= set(item.get("source") or [])
    return out


cited = set().union(*(_cited(e) for e in LIB.entries.values()))
check("every source in the table is cited by something", cited == set(LIB.sources),
      sorted(set(LIB.sources) ^ cited))
check("every source says where and when it was read (an https URL and an ISO date)",
      all(s["url"].startswith("https://")
          and re.fullmatch(r"20\d\d-[01]\d-[0-3]\d", str(s.get("retrieved", "")))
          for s in LIB.sources.values()),
      sorted(i for i, s in LIB.sources.items() if not s["url"].startswith("https://")))
check("  the first slice's sources were all read on 2026-10-28",
      FIRST_LIB.sources and all(s["retrieved"] == "2026-10-28" for s in FIRST_LIB.sources.values()))
check("every source is recorded as facts or permitted, none as unstated or forbidden",
      {s["redistribution"] for s in LIB.sources.values()} <= set(pl.REDISTRIBUTION))
check("  the first slice's are all facts",
      {s["redistribution"] for s in FIRST_LIB.sources.values()} == {"facts"})
check("no engineersedge source: the site banned the fetch, so none of it is used",
      not any("engineersedge" in s["url"] for s in LIB.sources.values()))
files = sorted(p for p in pl.ROOT.rglob("*.json") if p.name != pl.SOURCES_FILE)
check("every file's name is its entry's id", all(
    json.loads(f.read_text())["id"] == f.stem for f in files))
statuses = [p["status"] for e in LIB.entries.values() for p in (e.get("params") or {}).values()]
check("every value has a status from the note's list", set(statuses) <= set(pl.STATUSES), set(statuses))
statuses = [p["status"] for e in FIRST_LIB.entries.values() for n, p in e["params"].items()
            if p["unit"] != "g/cm3"]
check("most first-slice dimensions are verified and some are single-source (an honest mix)",
      statuses.count("verified") > 150 and 0 < statuses.count("single-source") < 10,
      (statuses.count("verified"), statuses.count("single-source")))
dens = [(e["id"], e["params"]["density"]) for e in LIB.entries.values() if "density" in e["params"]]
check("25 screws and washers state the density their source's mass table uses: 7.85 g/cm3, "
      "single-source (fasten.it only), quoting the caption",
      len(dens) == 25 and all(d["value"] == 7.85 and d["unit"] == "g/cm3"
                              and d["status"] == "single-source"
                              and all(x.startswith("fastenit-") for x in d["source"])
                              and "kg/dm3" in d["note"] for _, d in dens),
      [i for i, _ in dens][:5])
check("  ...and no nut does: fasten.it's ISO 4032 page states none, so a nut has no mass",
      not any(i.startswith("iso-4032") for i, _ in dens))

# ═══════════════════════════════════════════════════════════════════════════
section("the numbers are consistent with themselves")
P = lambda eid, name: LIB.entries[eid]["params"][name]["value"]
pinned = {
    ("iso-4762-m3", "head_dia"): 5.5, ("iso-4762-m3", "head_height"): 3.0,
    ("iso-4762-m3", "hex_socket_size"): 2.5, ("iso-4762-m3", "pitch"): 0.5,
    ("iso-4762-m8", "head_dia"): 13.0, ("iso-4762-m8", "hex_socket_size"): 6.0,
    ("iso-4032-m3", "across_flats"): 5.5, ("iso-4032-m3", "thickness"): 2.4,
    ("iso-7089-m3", "outer_dia"): 7.0, ("iso-7089-m3", "inner_dia"): 3.2,
    ("iso-7089-m3", "thickness"): 0.5,
    ("iso-273-m3-holes", "clearance_medium"): 3.4, ("iso-273-m3-holes", "tap_drill"): 2.5,
    ("iso-273-m8-holes", "clearance_coarse"): 10.0, ("iso-273-m8-holes", "tap_drill"): 6.75,
    ("iso-7380-1-m4", "head_dia"): 7.6, ("iso-7380-1-m4", "head_height"): 2.2,
}
for (eid, name), want in pinned.items():
    check(f"{eid}.{name} is {want}", P(eid, name) == want, P(eid, name))
sizes = ("m2", "m2.5", "m3", "m4", "m5", "m6", "m8")
for s in sizes:
    d = P(f"iso-4762-{s}", "thread_dia")
    check(f"{s}: the thread diameter is the number in the size", d == float(s[1:]), d)
    check(f"{s} screw: the head is wider than the thread and as tall as it is",
          P(f"iso-4762-{s}", "head_dia") > d and P(f"iso-4762-{s}", "head_height") == d)
    tap = P(f"iso-273-{s}-holes", "tap_drill")
    check(f"{s}: the tap drill is the major diameter minus the pitch",
          abs(tap - (d - P(f"iso-273-{s}-holes", "pitch"))) < 1e-9, tap)
    fine, med, coarse = (P(f"iso-273-{s}-holes", f"clearance_{k}") for k in ("fine", "medium", "coarse"))
    check(f"{s}: clearance fine < medium < coarse and all over the thread", d < fine < med < coarse,
          (fine, med, coarse))
    check(f"{s}: the hole sheet and the screw agree on the pitch",
          P(f"iso-273-{s}-holes", "pitch") == P(f"iso-4762-{s}", "pitch")
          == P(f"iso-4032-{s}", "pitch"))
    flats, corners = P(f"iso-4032-{s}", "across_flats"), P(f"iso-4032-{s}", "across_corners_min")
    check(f"{s} nut: corners are farther than flats, and no farther than a hexagon allows",
          flats < corners <= flats * 1.1548, (flats, corners))
    w = LIB.entries[f"iso-7089-{s}"]["params"]
    check(f"{s} washer: the bore clears the thread and the rim is wider than the bore",
          d < w["inner_dia"]["value"] < w["outer_dia"]["value"], w)
    socket = LIB.entries[f"iso-4762-{s}"]["params"]["hex_socket_size"]
    lo, hi = socket["tol"]
    check(f"{s} screw: the socket is smaller than the head and its tolerance is positive",
          socket["value"] < P(f"iso-4762-{s}", "head_dia") and 0 <= lo <= hi, socket)
    for name in ("head_dia", "head_height"):
        t = LIB.entries[f"iso-4762-{s}"]["params"][name]["tol"]
        check(f"{s} screw {name}: a maximum with a smaller minimum", t[1] == 0 and t[0] < 0, t)
for s in ("m3", "m4", "m5", "m6", "m8"):
    check(f"{s} button head: lower than the cap head, wider than the thread",
          P(f"iso-7380-1-{s}", "head_height") < P(f"iso-4762-{s}", "head_height")
          and P(f"iso-7380-1-{s}", "head_dia") > P(f"iso-7380-1-{s}", "thread_dia"))

m6 = LIB.entries["iso-4032-m6"]
check("the M6 nut has NO thickness: two sources disagree and the number is not committed",
      "thickness" not in m6["params"] and "THICKNESS NOT RECORDED" in m6["notes"])
check("  and the note carries both readings so the disagreement is not lost",
      "5 max / 4.7 min" in m6["notes"] and "5.2 max / 4.9 min" in m6["notes"])
m5 = LIB.entries["iso-4032-m5"]["params"]["thickness"]
check("the M5 nut thickness is kept without a tolerance: the maxima agree, the minima do not",
      m5["value"] == 4.7 and m5["tol"] is None)
m25 = LIB.entries["iso-4762-m2.5"]["params"]["head_height"]
check("the M2.5 head height takes its tolerance from the one source that is not impossible",
      m25["tol"] == [-0.14, 0] and m25["tol_source"] == ["torqbolt-iso4762"], m25)
tap = LIB.entries["iso-273-m3-holes"]["params"]["tap_drill"]
check("a derived value names its formula", tap["formula"] == "thread_dia - pitch")

# ═══════════════════════════════════════════════════════════════════════════
section("every rule has a fixture that breaks only that rule")
GOOD = copy.deepcopy(LIB.entries["iso-4762-m3"])
TABLE = copy.deepcopy(LIB.sources)
check("the unbroken entry has no problem", not pl.validate_entry(GOOD, TABLE))


def broken(label, mutate, reason, entry=None, table=None):
    e = copy.deepcopy(entry or GOOD)
    t = copy.deepcopy(table or TABLE)
    mutate(e, t)
    problems = pl.validate_entry(e, t)
    check(f"refused: {label}", any(reason in p for p in problems), problems[:3])


def param(e, name="head_dia"):
    return e["params"][name]


broken("a value with no source", lambda e, t: param(e).update(source=[]), "no source")
broken("a source id that is not in the table", lambda e, t: param(e).update(source=["invented"]),
       "not in the source table")
broken("verified with one source", lambda e, t: param(e).update(source=["fastenit-iso4762"]),
       "verified needs sources of two different kinds")


def same_kind(e, t):
    t["torqbolt-iso4762"]["kind"] = "reference-table"


broken("verified on two sources of one kind", same_kind, "two different kinds")


def same_publisher(e, t):
    t["torqbolt-iso4762"]["publisher"] = "fasten.it"


broken("verified on two kinds from one publisher", same_publisher, "two different publishers")
broken("a value that is not a number", lambda e, t: param(e).update(value="5.5"), "not a finite number")
broken("a value that is NaN", lambda e, t: param(e).update(value=float("nan")), "not a finite number")
broken("a boolean passed as a number", lambda e, t: param(e).update(value=True), "not a finite number")
broken("an unknown unit", lambda e, t: param(e).update(unit="inch"), "unit")
broken("a tolerance with lower above upper", lambda e, t: param(e).update(tol=[0.1, -0.1]), "tol")
broken("a tolerance with one number", lambda e, t: param(e).update(tol=[0.1]), "tol")
broken("a status outside the list", lambda e, t: param(e).update(status="trusted"), "status")
broken("measured with no measured source", lambda e, t: param(e).update(status="measured"),
       "measured needs a source of kind 'measured'")
broken("outcome-corrected with no note", lambda e, t: param(e).update(status="outcome-corrected"),
       "outcome-corrected needs a note")
broken("a tol_source on a value with no tol",
       lambda e, t: param(e, "pitch").update(tol_source=["torqbolt-iso4762"]), "tol_source without a tol")
broken("a tol_source that is not in the table",
       lambda e, t: param(e).update(tol_source=["nowhere"]), "not in the source table")


def unstated(e, t):
    t["torqbolt-iso4762"]["redistribution"] = "unstated"


broken("a source whose terms say nothing about redistribution (Q4)", unstated,
       "its numbers may not be recorded")


def forbidden(e, t):
    t["fastenit-iso4762"]["redistribution"] = "forbidden"


broken("a source whose terms forbid it", forbidden, "its numbers may not be recorded")
check("refused: a source with no licence note",
      any("no licence" in p for p in pl.validate_source("x", {**TABLE["fastenit-iso4762"], "licence": ""})))
check("refused: a source with an unknown kind",
      any("kind" in p for p in pl.validate_source("x", {**TABLE["fastenit-iso4762"], "kind": "forum post"})))
check("refused: a source retrieved on no date",
      any("not a date" in p for p in pl.validate_source("x", {**TABLE["fastenit-iso4762"], "retrieved": "last week"})))
check("refused: a source retrieved in the future",
      any("future" in p for p in pl.validate_source("x", {**TABLE["fastenit-iso4762"], "retrieved": "2999-01-01"})))
check("refused: a source with no web address",
      any("web address" in p for p in pl.validate_source("x", {**TABLE["fastenit-iso4762"], "url": "memory"})))
check("a good source is clean", not pl.validate_source("x", TABLE["fastenit-iso4762"]))

HOLES = LIB.entries["iso-273-m3-holes"]
check("the unbroken hole sheet has no problem", not pl.validate_entry(HOLES, TABLE))
broken("a derived value that is not its formula",
       lambda e, t: param(e, "tap_drill").update(value=2.6), "is not thread_dia - pitch", HOLES)
broken("a formula over a name that is not a parameter",
       lambda e, t: param(e, "tap_drill").update(formula="thread_dia - thread"), "not another parameter", HOLES)
broken("a formula that calls something",
       lambda e, t: param(e, "tap_drill").update(formula="abs(thread_dia)"), "only numbers", HOLES)
broken("a formula over itself", lambda e, t: param(e, "tap_drill").update(formula="tap_drill - 1"),
       "not another parameter", HOLES)


def weak_input(e, t):
    param(e, "pitch").update(status="single-source", source=["fastenit-iso4762"])


broken("a derived value stronger than its weakest input", weak_input, "stronger than the values", HOLES)


def derived_ok(e, t):
    param(e, "pitch").update(status="single-source", source=["fastenit-iso4762"])
    param(e, "tap_drill").update(status="single-source")


e = copy.deepcopy(HOLES)
derived_ok(e, TABLE)
check("a derived value as weak as its weakest input is accepted", not pl.validate_entry(e, TABLE),
      pl.validate_entry(e, TABLE))

broken("an id that is not lower-case", lambda e, t: e.update(id="ISO 4762"), "id")
broken("a field nothing knows", lambda e, t: e.update(price=1), "unknown field")
broken("no name", lambda e, t: e.update(name=""), "no name")
broken("an unknown category", lambda e, t: e.update(category="gadget"), "category")
broken("no revision", lambda e, t: e.pop("revision"), "no revision")
broken("an entry status outside the list", lambda e, t: e.update(status="draft"), "status")
broken("an active entry with no parameters", lambda e, t: e.update(params={}), "active entry has parameters")
broken("a parameter named with capitals", lambda e, t: e["params"].update(HeadDia=param(e)), "parameter names")
broken("an alias that is not text", lambda e, t: e.update(aliases=["M3", 3]), "aliases")
broken("variants that are not text", lambda e, t: e.update(variants=[1]), "variants")

PROPOSED = {"id": "iso-7380-1-m2", "name": "ISO 7380-1 M2 button head screw", "category": "fastener",
            "revision": "ISO 7380-1", "status": "proposed", "aliases": ["M2 button head screw"],
            "notes": "Known by name; no numbers read."}
check("a proposed entry with no numbers is accepted", not pl.validate_entry(PROPOSED, TABLE))
broken("a proposed entry that carries numbers",
       lambda e, t: e.update(params={"head_dia": param(GOOD)}), "carries no numbers", PROPOSED)
broken("a proposed entry that carries an interface",
       lambda e, t: e.update(interfaces=[{"name": "a"}]), "carries no numbers", PROPOSED)

IF = {"name": "mount", "kind": "hole", "status": "single-source", "source": ["torqbolt-iso4762"]}
KO = {"name": "plug", "kind": "keepout", "why": "the plug's overmould", "status": "single-source",
      "source": ["torqbolt-iso4762"]}
withif = lambda e, t: e.update(interfaces=[IF], keepouts=[KO])
e = copy.deepcopy(GOOD)
withif(e, TABLE)
check("an interface and a keep-out, sourced, are accepted", not pl.validate_entry(e, TABLE),
      pl.validate_entry(e, TABLE))
broken("an interface of an unknown kind", lambda e, t: e.update(interfaces=[{**IF, "kind": "magic"}]),
       "kind")
broken("an interface with no source", lambda e, t: e.update(interfaces=[{**IF, "source": []}]), "no source")
broken("an interface with no status", lambda e, t: e.update(interfaces=[{k: v for k, v in IF.items() if k != "status"}]),
       "status")
broken("a keep-out that does not say why", lambda e, t: e.update(keepouts=[{k: v for k, v in KO.items() if k != "why"}]),
       "says why")
broken("an interface with no name", lambda e, t: e.update(interfaces=[{**IF, "name": ""}]), "needs a name")

# ═══════════════════════════════════════════════════════════════════════════
section("interface frames and a solid, as data (MAX-22 step 3)")
SCREW = LIB.entries["iso-4762-m3"]
NUT = LIB.entries["iso-4032-m3"]
check("the shipped screw and nut validate with their frames and bodies",
      not pl.validate_entry(SCREW, TABLE) and not pl.validate_entry(NUT, TABLE))
ifs = lambda e, name: next(i for i in e["interfaces"] if i["name"] == name)
check("a screw has a shank axis and a head seat; a nut a bore and two seats",
      [i["name"] for i in SCREW["interfaces"]] == ["shank", "head_seat"]
      and [i["name"] for i in NUT["interfaces"]] == ["bore", "seat", "seat_top"])
check("  every frame number is 0, 1, -1 or a parameter's name: none is a new number",
      all(v in (0, 1, -1) or v in (e.get("params") or {})
          for e in LIB.entries.values() for i in (e.get("interfaces") or [])
          for v in i["frame"]["origin"] + i["frame"]["axis"]))
check("  every interface's status is one of the note's statuses, in every family",
      all(i.get("status") in pl.STATUSES
          for e in LIB.entries.values() for i in (e.get("interfaces") or [])))
check("  and the first slice's (fasteners from tables) are verified or single-source, never stronger",
      all(i["status"] in ("verified", "single-source")
          for e in FIRST_LIB.entries.values() for i in e["interfaces"]))
broken("a frame with a two-value origin", lambda e, t: ifs(e, "shank")["frame"].update(origin=[0, 0]),
       "three values", SCREW)
broken("a frame whose axis is zero", lambda e, t: ifs(e, "shank")["frame"].update(axis=[0, 0, 0]),
       "zero vector", SCREW)
broken("a frame number that names no parameter", lambda e, t: ifs(e, "seat_top")["frame"].update(origin=[0, 0, "height"]),
       "not a parameter", NUT)
broken("an interface listing a parameter the entry lacks", lambda e, t: ifs(e, "shank").update(params=["bolt_dia"]),
       "not a parameter", SCREW)
broken("an interface size over a parameter the entry lacks", lambda e, t: ifs(e, "shank").update(dia="bolt_dia"),
       ": dia: ", SCREW)
broken("two interfaces with one name", lambda e, t: e["interfaces"].append(copy.deepcopy(e["interfaces"][0])),
       "used twice", SCREW)
broken("a body with no steps", lambda e, t: e.update(body=[]), "list of steps", SCREW)
broken("a body whose first step cuts", lambda e, t: e["body"][0].update(op="cut"), "first step adds", SCREW)
broken("a body step of a shape nobody builds", lambda e, t: e["body"][0].update(shape="sphere"), "op: add", SCREW)
broken("a body step with a size the entry does not hold", lambda e, t: e["body"][0].update(dia="bolt_dia"),
       "not a parameter", SCREW)
broken("a body step with a size it should not have", lambda e, t: e["body"][0].update(across_flats=5),
       "exactly", SCREW)
broken("a body step that ends below where it starts", lambda e, t: e["body"][0].update(z1="-head_height"),
       "z1 must be above z0", SCREW)
broken("a body step of zero size", lambda e, t: e["body"][0].update(dia=0), "0 or less", SCREW)

spec = pl.solid_spec("iso-4762-m3", SCREW["revision"], 8)
check("an entry at its revision resolves to plain numbers: the steps and the frames",
      spec["length_mm"] == 8.0 and spec["steps"][1] == {"op": "add", "shape": "cylinder", "dia": 3.0, "z0": -8.0, "z1": 0.0}
      and spec["steps"][2]["z0"] == 3.0 - 1.3 and spec["interfaces"][0]["axis"] == [0.0, 0.0, -1.0], spec["steps"])
check("  a nut's far seat is at its thickness, read from the entry",
      pl.solid_spec("iso-4032-m3", NUT["revision"])["interfaces"][2]["origin"] == [0.0, 0.0, 2.4])


def refused(what, *args):
    try:
        pl.solid_spec(*args)
    except pl.PartError as exc:
        return str(exc)
    return ""


check("a revision the library no longer has is refused, naming the one it has",
      "is not at revision 'Rev 0'" in refused("rev", "iso-4762-m3", "Rev 0", 8)
      and SCREW["revision"] in refused("rev", "iso-4762-m3", "Rev 0", 8))
check("  the revision is compared as words, so a re-wrapped line still matches",
      not refused("rev", "iso-4762-m3", "  " + SCREW["revision"].replace(" ", "  ") + " ", 8))
check("an unknown id is refused, with the ones that look like it",
      "no entry 'iso-4762-m9'" in refused("id", "iso-4762-m9", "x", 8) and "iso-4762-m3" in refused("id", "iso-4762-m9", "x", 8))
check("a screw with no length is refused; a nut with one is refused",
      "takes a length" in refused("len", "iso-4762-m3", SCREW["revision"])
      and "has no length" in refused("len", "iso-4032-m3", NUT["revision"], 5))
check("a length that is not above 0 is refused", "above 0" in refused("len", "iso-4762-m3", SCREW["revision"], -2))
check("an entry with no solid says so: the M6 nut and a button head",
      all("no solid defined" in refused("body", i, LIB.entries[i]["revision"], 8)
          for i in ("iso-4032-m6", "iso-7380-1-m3")))

# ═══════════════════════════════════════════════════════════════════════════
section("aliases: a name two entries share answers neither")
a = copy.deepcopy(GOOD)
b = copy.deepcopy(GOOD)
b.update(id="other-screw", name="Another screw", aliases=["M3 cap screw"])
a["aliases"] = ["M3 cap screw"]
check("a shared alias is a defect",
      any("names both" in p for p in pl.validate_all({a["id"]: a, b["id"]: b})))
b["aliases"] = ["m3  CAP  Screw"]
check("  even spelled with other capitals and spaces",
      any("names both" in p for p in pl.validate_all({a["id"]: a, b["id"]: b})))
b["aliases"] = ["M3 screw"]
check("  but distinct aliases are fine", not pl.validate_all({a["id"]: a, b["id"]: b}))
b["aliases"] = [a["name"]]
check("an alias equal to another entry's name is a defect",
      any("names both" in p for p in pl.validate_all({a["id"]: a, b["id"]: b})))
b["aliases"] = ["x"]
b["id"] = "iso-4762-m3"
a["id"] = "iso-4762-m3-x"
a["name"], b["name"] = "A", "B"
a["aliases"] = ["iso 4762 m3"]
check("an alias equal to another entry's id is a defect",
      any("id" in p for p in pl.validate_all({a["id"]: a, b["id"]: b})), pl.validate_all({a["id"]: a, b["id"]: b}))
twice = copy.deepcopy(GOOD)
twice["aliases"] = ["M3 screw", "m3 SCREW"]
check("an alias listed twice in one entry is a defect",
      any("twice" in p for p in pl.validate_all({twice["id"]: twice})))
check("every alias of every shipped entry finds that entry and no other", all(
    (r := pl.search(LIB, alias))["status"] == "found" and r["entry"] == eid and r["exact"]
    for eid, e in LIB.entries.items() for alias in e["aliases"] + [e["name"]]))

# ═══════════════════════════════════════════════════════════════════════════
section("a user's parts: the same rules, from inside the project folder only")


def write(folder: Path, name: str, data) -> Path:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


MINE = {
    "id": "my-bracket-screw", "name": "My bracket screw", "aliases": ["bracket screw"],
    "category": "fastener", "revision": "caliper, 2026-10-28", "status": "active",
    "params": {"head_dia": {"value": 5.4, "unit": "mm", "tol": None, "status": "measured",
                            "source": ["my-calipers"]}},
    "sources": {"my-calipers": {"kind": "measured", "publisher": "me", "title": "Vernier caliper, one screw",
                                "url": "https://example.com/measured-by-me", "retrieved": "2026-10-28",
                                "redistribution": "permitted", "licence": "my own measurement"}},
}
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp).resolve()
    project = tmp / "proj"
    write(project, "parts/fastener/mine.json", MINE)
    mine = pl.load(project)
    check("a project's own part loads beside the built-in set",
          "my-bracket-screw" in mine.entries and len(mine.entries) == len(LIB.entries) + 1, mine.problems)
    check("  and is marked private to the project", mine.private == {"my-bracket-screw"})
    check("  while the built-in library itself is untouched",
          "my-bracket-screw" not in pl.load().entries and not pl.load().private)
    check("  with its inline source usable by the same rules",
          mine.entries["my-bracket-screw"]["params"]["head_dia"]["status"] == "measured")
    check("a project with no parts folder is just the built-in library",
          len(pl.load(tmp / "empty").entries) == len(LIB.entries))

    bad = copy.deepcopy(MINE)
    bad["id"] = "bad-screw"
    bad["params"]["head_dia"]["status"] = "verified"
    write(project, "parts/fastener/bad.json", bad)
    write(project, "parts/fastener/broken.json", "{not json")
    write(project, "parts/fastener/huge.json", " " * (pl.MAX_FILE_BYTES + 10))
    seen = pl.load(project)
    check("a part that breaks the rules is left out and named",
          "bad-screw" not in seen.entries and any("bad.json" in p and "verified" in p for p in seen.problems),
          seen.problems)
    check("a file that is not JSON is named, not raised", any("broken.json" in p for p in seen.problems))
    check("a file over the size bound is not read, and the problem says it was the size",
          any("huge.json" in p and "bytes" in p for p in seen.problems), seen.problems)
    check("  and the rest still loads", "my-bracket-screw" in seen.entries)

    outside = write(tmp / "elsewhere", "secret.json", MINE | {"id": "outside-part"})
    link = project / "parts" / "fastener" / "link.json"
    link.symlink_to(outside)
    seen = pl.load(project)
    check("a symlink out of the project folder is not followed",
          "outside-part" not in seen.entries and any("outside" in p for p in seen.problems), seen.problems)

    shadow = copy.deepcopy(MINE)
    shadow.update(id="iso-4762-m3", name="My own M3", aliases=["my m3"])
    write(project / "other", "parts/x.json", shadow)
    seen = pl.load(project / "other")
    check("a project part with a built-in id replaces it for that project only",
          seen.entries["iso-4762-m3"]["name"] == "My own M3" and "iso-4762-m3" in seen.private
          and pl.load().entries["iso-4762-m3"]["name"] != "My own M3")

    clash = copy.deepcopy(MINE)
    clash.update(id="clash", aliases=["M3 cap screw"])
    write(project / "third", "parts/x.json", clash)
    check("a project alias that a built-in part already answers to is reported",
          any("names both" in p for p in pl.load(project / "third").problems))

    broken_sources = write(project / "fourth", "parts/sources.json",
                           {"shared": {"kind": "measured", "publisher": "me", "title": "t",
                                       "url": "https://example.com/x", "retrieved": "2026-10-28",
                                       "redistribution": "facts", "licence": "mine"},
                            "bad": {"kind": "rumour"}})
    shared = copy.deepcopy(MINE)
    shared.update(id="uses-shared", name="Uses shared")
    shared["sources"] = {}
    shared["params"]["head_dia"]["source"] = ["shared"]
    write(project / "fourth", "parts/x.json", shared)
    seen = pl.load(project / "fourth")
    check("a project's own source table is read, and a bad source in it is named and dropped",
          "uses-shared" in seen.entries and "shared" in seen.sources and "bad" not in seen.sources
          and any("source 'bad'" in p for p in seen.problems), seen.problems)

# ═══════════════════════════════════════════════════════════════════════════
section("one source id means one source: a copy that differs is named, never merged")
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp).resolve()
    first = copy.deepcopy(MINE)
    first.update(id="copy-a", name="Copy A", aliases=["copy part a"])
    same = copy.deepcopy(MINE)
    same.update(id="copy-b", name="Copy B", aliases=["copy part b"])
    write(tmp / "same", "parts/a.json", first)
    write(tmp / "same", "parts/b.json", same)
    got = pl.load(tmp / "same")
    check("two entries carrying identical copies of a source load clean",
          {"copy-a", "copy-b"} <= set(got.entries) and not got.problems, got.problems)
    other = copy.deepcopy(same)
    other["sources"]["my-calipers"]["url"] = "https://example.com/another-page"
    write(tmp / "differ", "parts/a.json", first)
    write(tmp / "differ", "parts/b.json", other)
    got = pl.load(tmp / "differ")
    check("a second copy naming another page is reported, with the id and the file",
          any("b.json" in p and "'my-calipers' differs" in p for p in got.problems), got.problems)
    check("  and the first copy is the one kept, not silently replaced",
          got.sources["my-calipers"]["url"] == MINE["sources"]["my-calipers"]["url"])
    redated = copy.deepcopy(same)
    redated["sources"]["my-calipers"]["retrieved"] = "2026-11-07"
    write(tmp / "redated", "parts/a.json", first)
    write(tmp / "redated", "parts/b.json", redated)
    check("  a re-read under the same id on another date is a different copy too",
          any("'my-calipers' differs" in p for p in pl.load(tmp / "redated").problems))
    builtin_id = next(iter(FIRST_SOURCES))
    clash = {builtin_id: {**LIB.sources[builtin_id], "url": "https://example.com/not-the-same"}}
    write(tmp / "override", "parts/sources.json", clash)
    got = pl.load(tmp / "override")
    check("a project's sources.json cannot quietly redefine a built-in source: it is reported",
          any(f"{builtin_id!r} differs" in p for p in got.problems), got.problems)
    check("  and the built-in copy stays what the built-in entries cite",
          got.sources[builtin_id] == LIB.sources[builtin_id])

section("a proposed entry, with no numbers at all, does not break the whole-library checks")
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp).resolve()
    bare = {"id": "bare-proposed", "name": "Bare proposed part", "aliases": ["bare proposed part"],
            "category": "device", "revision": "unknown", "status": "proposed"}
    write(tmp / "p", "parts/bare.json", bare)
    got = pl.load(tmp / "p")
    check("a proposed entry with no params, interfaces or keep-outs keys is valid",
          "bare-proposed" in got.entries and not got.problems, got.problems)
    check("  and the cited-source reading treats it as citing nothing",
          _cited(got.entries["bare-proposed"]) == set())
    check("a source cited only by an interface or a keep-out counts as cited",
          _cited({"params": {"d": {"source": ["a"], "tol_source": ["b"]}},
                  "interfaces": [{"source": ["c"]}], "keepouts": [{"source": ["d"]}]}) == {"a", "b", "c", "d"})

# ═══════════════════════════════════════════════════════════════════════════
section("the module stays out of the kernel and the models")
text = (ROOT / "parts_library.py").read_text()
imports = set(re.findall(r"^(?:import|from)\s+(\w+)", text, re.M))
check("parts_library imports only the standard library",
      imports <= {"__future__", "ast", "datetime", "json", "math", "os", "re", "sys", "dataclasses", "pathlib"},
      imports)
check("  none of the kernel, the pipeline, the checks or the models",
      not ({"kernel_client", "backend", "pipeline", "llm", "design_checks", "research", "openai"} & imports))

raise SystemExit(report(min_checks=215))
