"""The bill of materials of a built assembly (ENGINEERING_MCP.md section 5, step 6).

Pure functions, no kernel and no model: the server hands in what the kernel
measured (`mass`, the state's bodies, `part_pairs`' parts) and the parts library,
and this says what the assembly is made of, with the source of every number.

WHAT A LINE IS. Identical things are grouped and counted: a part placed twice from
one design, with bodies that agree on library id, material, volume, size, mass and
where the mass came from, is one line with count 2; bodies in no part are grouped the
same way. A line carries its
material, its volume and mass EACH, the total of the line, and where each number
came from:

  * a library part (a screw, a nut, a servo): its library id, the entry's revision,
    and, for a mass, the density the entry states with the page it was read from;
  * a body with a named material (`ops.set_material`): the kernel's density table,
    which cites no datasheet, and the line SAYS so;
  * a body with no material: its mass is MISSING and named; it is never 0.

THE TOTAL IS INCOMPLETE WHEN ANY MASS IS MISSING: the number printed is then a
lower bound and the answer says so first. Nothing is looked up from memory; a
library entry that cannot be found, or that states no density (an ISO 4032 nut),
is a gap that is named.

MAKE AND BUY (PART_KINDS.md step 4). Every line has a KIND, read from the body: `made`
(designed here and manufactured), `bought` (one purchased unit: a servo, a board), `hardware`
(a standard fastener, bought by standard and size), `stock` (a section cut to length) or
`reference` (not a thing). The lines are four sections: MAKE, BUY (bought and hardware),
BUY AND CUT (stock) and REFERENCE (listed apart: in no total). Hardware of one library part
and size is ONE line across the whole assembly ("12 x ISO 4762 M2 x 6"), and so are bought
bodies that name the same library part. A body nobody gave a kind is read as made and NAMED
("assumed made"), so a person can see what was not stated. A bought body's mass is the maker's
number with its source or MISSING, never a density-table guess (`kinds.mass_of`).

ELECTRICAL COMPONENTS (`electrical.json`) have a section of their own, built by
`electrical.bom_lines` and handed in as text and rows: count, library id and revision, each
rating with its source, a mass (stated by the person, or the library entry's, else
MISSING and that total INCOMPLETE) and the seat. A component that names its `body` points
at the body that IS it: the mass is counted ONCE, in the Buy table, and the component's
line there only carries its ratings. What the tables above do not count (more units than
bodies, a body that is not a bought one or has no mass, a second component on one body)
stays in the electrical total, and the component says why. A component with no `body` has
none in the assembly, and its mass is in no mechanical total.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field

KERNEL_TABLE = "kernel density table (ops.MATERIALS; cites no datasheet)"


@dataclass
class Line:
    name: str                       # a representative body or part name
    members: list[str]              # every body (or part) this line counts
    count: int
    kind: str                       # "library" | "body"
    part: str = ""                  # the part group it belongs to ('' for a loose body)
    design: str = ""                # the design file it was placed from
    library_id: str = ""
    library_note: str = ""          # revision and where the entry's numbers were read
    material: str = ""
    part_kind: str = "made"         # made | bought | hardware | stock | reference
    kind_stated: bool = False       # False: nobody said, so it is read as made
    stands_for: str = ""            # the library part a stand-in is read against
    volume_cm3: float | None = None             # each
    mass_g: float | None = None                 # each; None = MISSING
    mass_source: str = ""
    gaps: list[str] = field(default_factory=list)

    @property
    def mass_total_g(self):
        return None if self.mass_g is None else round(self.mass_g * self.count, 4)

    @property
    def volume_total_cm3(self):
        return None if self.volume_cm3 is None else round(self.volume_cm3 * self.count, 4)


@dataclass
class Bom:
    lines: list[Line]
    total_mass_g: float             # of what has a mass: a lower bound when incomplete
    total_volume_cm3: float
    missing: list[str]              # bodies with no mass
    unsourced: list[str]            # bodies whose mass has no cited datasheet
    complete: bool
    library: dict                   # id -> {revision, status, sources: [...], density: {...}}
    notes: list[str]
    assumed_made: list[str] = field(default_factory=list)   # bodies nobody gave a kind

    def section(self, name: str) -> list[Line]:
        """The lines of one section: make, buy, cut or reference."""
        return [ln for ln in self.lines if SECTION_OF[ln.part_kind] == name]


#: Which section a kind is in.
SECTION_OF = {"made": "make", "bought": "buy", "hardware": "buy", "stock": "cut",
              "reference": "reference"}
SECTION_TITLE = {"make": "Make", "buy": "Buy", "cut": "Buy and cut",
                 "reference": "Reference (not made, not bought: in no total)"}


def kind_of(b: dict) -> tuple[str, bool]:
    """`(kind, stated)` of a state body. A body dict that carries no `kind` (an
    older state) is read from its library stamp, else it is made and not stated."""
    kind = b.get("kind")
    lib = b.get("library") or {}
    if kind not in ("made", "bought", "hardware", "stock", "reference"):
        import parts_library
        kind = lib.get("kind") or parts_library.KIND_OF_CATEGORY.get(lib.get("category")) or "made"
        return kind, bool(lib)
    return kind, bool(b.get("kind_stated", True))


def _sig_body(b: dict, mass: dict) -> tuple:
    box = b.get("bounding_box_mm") or {}
    try:
        dims = tuple(sorted(round(float(h) - float(lo), 2)
                            for lo, h in zip(box["min"], box["max"])))
    except (KeyError, TypeError, ValueError):
        dims = ()
    lib = (b.get("library") or {}).get("id") or ""
    stands = (b.get("kind_info") or {}).get("stands_for") or ""
    grams = mass.get("mass_g")
    # the mass as text, so a missing one ("") still sorts beside a number
    return (lib, str(mass.get("material") or b.get("material") or ""),
            round(float(b.get("volume_cm3") or 0), 4), dims, kind_of(b)[0], stands,
            "" if grams is None else f"{float(grams):.3f}", str(mass.get("source") or ""))


def library_facts(entry: dict | None, sources: dict) -> dict:
    """What the BOM says of a library entry: revision, status, the pages its
    dimensions were read from and the density's basis, or `{}` if there is none."""
    if not entry:
        return {}
    cited: dict[str, dict] = {}
    for p in (entry.get("params") or {}).values():
        for sid in (p or {}).get("source") or []:
            cited.setdefault(sid, sources.get(sid) or {})
    density = (entry.get("params") or {}).get("density") or {}
    return {"revision": entry.get("revision") or "", "status": entry.get("status") or "",
            "name": entry.get("name") or "",
            "sources": [{"id": sid, "publisher": s.get("publisher", ""),
                         "url": s.get("url", ""), "retrieved": s.get("retrieved", "")}
                        for sid, s in cited.items()],
            "density": ({"g_cm3": density.get("value"), "status": density.get("status", ""),
                         "source": list(density.get("source") or [])} if density.get("value")
                        else None)}


def build(bodies: list[dict], mass: dict, parts: list[dict], lookup,
          sources: dict | None = None) -> Bom:
    """The bill of materials.

    *bodies*: the kernel state's body dicts (`name`, `component`, `volume_cm3`,
    `library`, `material`, `bounding_box_mm`). *mass*: the `mass` query's answer
    (`bodies`, `missing`). *parts*: `part_pairs`' `parts` (`name`, `bodies`,
    `design`). *lookup*: library id -> entry dict or None. *sources*: the
    library's source table.
    """
    sources = sources or {}
    by_mass = {m["name"]: m for m in mass.get("bodies") or [] if m.get("kind") != "extra"}
    designs = {p["name"]: p.get("design") or "" for p in parts}
    member_of = {b: p["name"] for p in parts for b in p.get("bodies") or []}
    info = {b["name"]: b for b in bodies if isinstance(b, dict) and "name" in b
            and not b.get("error")}
    notes: list[str] = []
    lib_cache: dict[str, dict] = {}

    def facts(lid):
        if lid not in lib_cache:
            lib_cache[lid] = library_facts(lookup(lid), sources)
        return lib_cache[lid]

    # one record per body
    recs = []
    for name, b in info.items():
        m = by_mass.get(name, {})
        part = member_of.get(name) or b.get("component") or ""
        recs.append({"name": name, "part": part, "design": designs.get(part, ""),
                     "sig": _sig_body(b, m), "b": b, "m": m})

    # group identical parts: same design (or none) and the same multiset of body signatures
    by_part: dict[str, list[dict]] = {}
    loose: list[dict] = []
    for r in recs:
        (by_part.setdefault(r["part"], []) if r["part"] else loose).append(r)
    groups: dict[tuple, list[str]] = {}
    for pname, members in by_part.items():
        key = (members[0]["design"], tuple(sorted(r["sig"] for r in members)))
        groups.setdefault(key, []).append(pname)

    lines: list[Line] = []

    def line_for(rs: list[dict], count: int, part_label: str, part_members: list[str]) -> Line:
        first = rs[0]
        b, m = first["b"], first["m"]
        lid = (b.get("library") or {}).get("id") or ""
        info = b.get("kind_info") or {}
        stands = info.get("stands_for") or ""
        part_kind, stated = kind_of(b)
        material = str(m.get("material") or b.get("material") or "")
        line = Line(name=first["name"], members=[r["name"] for r in rs] if not part_members
                    else part_members, count=count,
                    kind="library" if lid else ("standin" if stands else "body"),
                    part=part_label, design=first["design"], library_id=lid or stands,
                    material=material, part_kind=part_kind, kind_stated=stated,
                    stands_for="" if lid else stands,
                    volume_cm3=round(float(b.get("volume_cm3") or 0), 4))
        grams = m.get("mass_g")
        line.mass_g = None if grams is None else float(grams)
        if lid:
            f = facts(lid)
            if f:
                line.library_note = (f"library {lid}, {f['revision']}" if f["revision"]
                                     else f"library {lid}")
            else:
                line.library_note = f"library {lid}"
                line.gaps.append(f"library entry {lid} was not found, so none of its "
                                 f"numbers can be sourced")
        elif stands:
            # a stand-in the program drew for a library part: it is BOUGHT, and its
            # numbers are the entry's, not this solid's
            f = facts(stands)
            line.library_note = (f"stands in for library {stands}"
                                 + (f", {f['revision']}" if f else " (not in the library)"))
            drift = info.get("shape_drift") or {}
            if drift.get("drifted"):
                line.gaps.append("a stand-in, not the library's shape: " + drift.get("text", ""))
            if info.get("unresolved"):
                line.gaps.append(f"no library entry to compare it with: {info['unresolved']}")
        elif part_kind == "bought":
            line.gaps.append("no library entry: a stand-in with no maker's number")
        if not stated:
            line.gaps.append("kind not stated: read as made")
        if line.mass_g is None:
            why = m.get("why_missing") or "it has no material"
            line.mass_source = "MISSING"
            line.gaps.append(f"no mass: {why}"
                             + (f"; library entry {lid} states no density" if lid and facts(lid)
                                and not facts(lid).get("density") else ""))
        elif m.get("source"):
            line.mass_source = str(m["source"])
        elif lid and facts(lid) and facts(lid).get("density"):
            line.mass_source = (f"library {lid} density {facts(lid)['density']['g_cm3']:g} g/cm3 "
                                f"({', '.join(facts(lid)['density']['source'])})")
        elif part_kind in ("bought", "reference"):
            line.mass_source = "stated"
        else:
            line.mass_source = KERNEL_TABLE
            line.gaps.append("its density comes from the kernel's table, which cites no "
                             "datasheet: a number with no named source")
        if not material and part_kind not in ("bought", "reference"):
            line.gaps.append("no material named")
        return line

    for (design, _sig), pnames in groups.items():
        # each body of the first part stands for its twin in every identical part
        template = by_part[pnames[0]]
        sub: dict[tuple, list[dict]] = {}
        for r in template:
            sub.setdefault(r["sig"], []).append(r)
        for rs in sub.values():
            members = [r["name"] for pn in pnames for r in by_part[pn] if r["sig"] == rs[0]["sig"]]
            line = line_for(rs, len(members), pnames[0] if len(pnames) == 1
                            else f"{pnames[0]} (+{len(pnames) - 1} identical: "
                                 f"{', '.join(pnames[1:])})", members)
            lines.append(line)
    loose_groups: dict[tuple, list[dict]] = {}
    for r in loose:
        loose_groups.setdefault(r["sig"], []).append(r)
    for rs in loose_groups.values():
        lines.append(line_for(rs, len(rs), "", [r["name"] for r in rs]))

    lines = _merge_bought(lines)
    counted = [ln for ln in lines if ln.part_kind != "reference"]
    missing = sorted(n for line in counted if line.mass_g is None for n in line.members)
    unsourced = sorted(n for line in counted if line.mass_g is not None
                       and line.mass_source == KERNEL_TABLE for n in line.members)
    total = sum(line.mass_total_g for line in counted if line.mass_total_g is not None)
    volume = sum(line.volume_total_cm3 for line in counted if line.volume_total_cm3 is not None)
    assumed = sorted(r["name"] for r in recs if not kind_of(r["b"])[1])
    library = {line.library_id: facts(line.library_id) for line in lines
               if line.library_id and facts(line.library_id)}
    if not lines:
        notes.append("the assembly has no body")
    return Bom(lines, round(total, 4), round(volume, 4), missing, unsourced, not missing,
               library, notes, assumed)


def _merge_bought(lines: list[Line]) -> list[Line]:
    """Hardware of one library part, size and mass is ONE line however many parts it
    sits in; bought bodies that name the same library part (or stand in for it), are
    the same volume and state the same mass from the same source are one line too.
    Nothing else is merged."""
    out: list[Line] = []
    seen: dict[tuple, Line] = {}
    for ln in lines:
        if ln.part_kind not in ("hardware", "bought") or not ln.library_id:
            out.append(ln)
            continue
        key = (ln.part_kind, ln.library_id, ln.kind == "standin", ln.material,
               ln.volume_cm3, ln.mass_g, ln.mass_source)
        have = seen.get(key)
        if have is None:
            seen[key] = ln
            out.append(ln)
            continue
        have.count += ln.count
        have.members += [m for m in ln.members if m not in have.members]
        if ln.part and ln.part != have.part:
            have.part = "(several)"
        for g in ln.gaps:
            if g not in have.gaps:
                have.gaps.append(g)
    return out


def counted_bodies(b: Bom, parts: list[dict]) -> dict:
    """What an electrical component's `body` may name: each body, with the line
    that counts it, and each part (the body it is when it holds one, else the
    bodies it holds). `electrical.bom_lines` reads it."""
    out: dict = {}
    for ln in b.lines:
        for member in ln.members:
            out[member] = {"body": member, "line": f"{ln.name} ({ln.part_kind})",
                           "kind": ln.part_kind, "mass_g": ln.mass_g,
                           "members": list(ln.members)}
    for row in parts:
        held = [x for x in row.get("bodies") or [] if x in out]
        if len(held) == 1:
            out.setdefault(row["name"], out[held[0]])
        elif held:
            out.setdefault(row["name"], {"several": held})
    return out


# ── what is said ────────────────────────────────────────────────────────────

def _g(x) -> str:
    return "MISSING" if x is None else f"{x:.2f}"


def totals_line(b: Bom) -> str:
    n = sum(line.count for line in b.lines)
    text = (f"{n} bod{'y' if n == 1 else 'ies'} in {len(b.lines)} line"
            f"{'' if len(b.lines) == 1 else 's'}; volume {b.total_volume_cm3:g} cm3; ")
    if b.complete:
        return text + f"total mass {b.total_mass_g:.2f} g"
    return (text + f"total mass INCOMPLETE: at least {b.total_mass_g:.2f} g "
            f"(a lower bound: no mass for {', '.join(b.missing)})")


def kinds_line(b: Bom) -> str:
    """How many of what to make, buy, cut and look at."""
    def n(section):
        rows = b.section(section)
        return sum(r.count for r in rows), len(rows)
    (mk, ml), (by, bl), (ct, cl), (rf, _) = n("make"), n("buy"), n("cut"), n("reference")
    text = (f"make {mk} ({ml} line{'' if ml == 1 else 's'}), buy {by} ({bl} line"
            f"{'' if bl == 1 else 's'})")
    if ct:
        text += f", buy and cut {ct} ({cl})"
    if rf:
        text += f", reference {rf} (in no total)"
    return text


def gaps_lines(b: Bom) -> list[str]:
    out = []
    if b.assumed_made:
        out.append("Kind not stated, so read as MADE: " + ", ".join(b.assumed_made)
                   + " (say `kind=\"bought\"`, `\"hardware\"` or a library part if it is not "
                   "something to print or cut)")
    if b.missing:
        out.append("MISSING mass (no material, or no density): " + ", ".join(b.missing))
    if b.unsourced:
        out.append("Mass from the kernel's density table, which cites no datasheet: "
                   + ", ".join(b.unsourced))
    no_mat = sorted(n for line in b.lines if not line.material
                    and line.part_kind not in ("bought", "reference") for n in line.members)
    if no_mat:
        out.append("No material named: " + ", ".join(no_mat))
    return out


def md(b: Bom, label: str, at: str, electrical: list[str] | None = None) -> str:
    lines = [f"# Bill of materials: {label}", "",
             f"Made {at}. {totals_line(b)}. To {kinds_line(b)}.", ""]
    gaps = gaps_lines(b)
    if gaps:
        lines += ["## Gaps", ""] + [f"- {g}" for g in gaps] + [""]
    lines += ["## Lines", ""]
    for section in ("make", "buy", "cut", "reference"):
        rows = b.section(section)
        if not rows:
            continue
        lines += [f"### {SECTION_TITLE[section]}", "",
                  "| count | name | part | kind | library id | material | volume each cm3 "
                  "| mass each g | mass total g | where the mass came from |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        for line in rows:
            kind = line.part_kind + ("" if line.kind_stated else " (assumed)")
            lines.append(
                f"| {line.count} | {_c(line.name)} | {_c(line.part)} | {kind} "
                f"| {_c(line.library_id)}{' (stand-in)' if line.stands_for else ''} "
                f"| {_c(line.material) or '-'} | {_g(line.volume_cm3)} | {_g(line.mass_g)} "
                f"| {_g(line.mass_total_g)} | {_c(line.mass_source)} |")
        lines.append("")
    if b.library:
        lines += ["", "## Library parts", ""]
        for lid, f in sorted(b.library.items()):
            pages = "; ".join(f"{s['publisher']} {s['url']} (read {s['retrieved']})".strip()
                              for s in f["sources"]) or "no source recorded"
            lines.append(f"- {lid}: {f['name']}; {f['revision'] or 'no revision'}; "
                         f"dimensions read from {pages}")
            d = f.get("density")
            lines.append("  density: " + (f"{d['g_cm3']:g} g/cm3, {d['status']} "
                                           f"({', '.join(d['source'])})" if d else
                                           "none stated by the entry, so a mass is MISSING"))
    lines += electrical if electrical else [
        "", "## Electrical components", "", "None recorded (`electrical.json`)."]
    lines += [""] + [f"Note: {n}" for n in b.notes]
    return "\n".join(lines) + "\n"


def _c(text) -> str:
    return " ".join(str(text or "").split()).replace("|", "\\|")


CSV_COLUMNS = ("count", "name", "members", "part", "design", "kind", "library_id",
               "library_note", "material", "volume_cm3_each", "mass_g_each", "mass_g_total",
               "mass_source", "gaps", "part_kind")


def csv_text(b: Bom, electrical_rows: list[list] | None = None) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(CSV_COLUMNS)
    for line in b.lines:
        w.writerow([line.count, line.name, " ".join(line.members), line.part, line.design,
                    line.kind, line.library_id, line.library_note, line.material,
                    "" if line.volume_cm3 is None else line.volume_cm3,
                    "MISSING" if line.mass_g is None else round(line.mass_g, 4),
                    "MISSING" if line.mass_total_g is None else line.mass_total_g,
                    line.mass_source, "; ".join(line.gaps),
                    line.part_kind + ("" if line.kind_stated else " (assumed)")])
    status = "COMPLETE" if b.complete else "INCOMPLETE (a lower bound: " + ", ".join(b.missing) + ")"
    w.writerow(["TOTAL", "", "", "", "", "", "", "", "", round(b.total_volume_cm3, 4), "",
                b.total_mass_g, status, "", ""])
    for row in electrical_rows or []:
        w.writerow(row)
    return out.getvalue()
