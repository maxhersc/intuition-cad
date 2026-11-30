"""The bill of materials of a built assembly (ENGINEERING_MCP.md section 5, step 6).

Pure functions, no kernel and no model: the server hands in what the kernel
measured (`mass`, the state's bodies, `part_pairs`' parts) and the parts library,
and this says what the assembly is made of, with the source of every number.

WHAT A LINE IS. Identical things are grouped and counted: a part placed twice from
one design, with bodies that agree on library id, material, volume and size, is one
line with count 2; bodies in no part are grouped the same way. A line carries its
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

ELECTRICAL COMPONENTS (`electrical.json`) have a section of their own, built by
`electrical.bom_lines` and handed in as text and rows: count, library id and revision, each
rating with its source, a mass (stated by the person, or the library entry's, else
MISSING and that total INCOMPLETE) and the seat. Their mass is NOT added to the
mechanical total: a servo or a board usually has a body in the assembly as well, and
adding both would count it twice.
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


def _sig_body(b: dict, mass: dict) -> tuple:
    box = b.get("bounding_box_mm") or {}
    try:
        dims = tuple(sorted(round(float(h) - float(lo), 2)
                            for lo, h in zip(box["min"], box["max"])))
    except (KeyError, TypeError, ValueError):
        dims = ()
    lib = (b.get("library") or {}).get("id") or ""
    return (lib, str(mass.get("material") or b.get("material") or ""),
            round(float(b.get("volume_cm3") or 0), 4), dims)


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
        material = str(m.get("material") or b.get("material") or "")
        line = Line(name=first["name"], members=[r["name"] for r in rs] if not part_members
                    else part_members, count=count, kind="library" if lid else "body",
                    part=part_label, design=first["design"], library_id=lid,
                    material=material,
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
        else:
            line.mass_source = KERNEL_TABLE
            line.gaps.append("its density comes from the kernel's table, which cites no "
                             "datasheet: a number with no named source")
        if not material:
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

    missing = sorted(n for line in lines if line.mass_g is None for n in line.members)
    unsourced = sorted(n for line in lines if line.mass_g is not None
                       and line.mass_source == KERNEL_TABLE for n in line.members)
    total = sum(line.mass_total_g for line in lines if line.mass_total_g is not None)
    volume = sum(line.volume_total_cm3 for line in lines if line.volume_total_cm3 is not None)
    library = {line.library_id: facts(line.library_id) for line in lines
               if line.library_id and facts(line.library_id)}
    if not lines:
        notes.append("the assembly has no body")
    return Bom(lines, round(total, 4), round(volume, 4), missing, unsourced, not missing,
               library, notes)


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


def gaps_lines(b: Bom) -> list[str]:
    out = []
    if b.missing:
        out.append("MISSING mass (no material, or no density): " + ", ".join(b.missing))
    if b.unsourced:
        out.append("Mass from the kernel's density table, which cites no datasheet: "
                   + ", ".join(b.unsourced))
    no_mat = sorted(n for line in b.lines if not line.material for n in line.members)
    if no_mat:
        out.append("No material named: " + ", ".join(no_mat))
    return out


def md(b: Bom, label: str, at: str, electrical: list[str] | None = None) -> str:
    lines = [f"# Bill of materials: {label}", "", f"Made {at}. {totals_line(b)}.", ""]
    gaps = gaps_lines(b)
    if gaps:
        lines += ["## Gaps", ""] + [f"- {g}" for g in gaps] + [""]
    lines += ["## Lines", "",
              "| count | name | part | library id | material | volume each cm3 | mass each g "
              "| mass total g | where the mass came from |",
              "|---|---|---|---|---|---|---|---|---|"]
    for line in b.lines:
        lines.append(
            f"| {line.count} | {_c(line.name)} | {_c(line.part)} | {_c(line.library_id)} "
            f"| {_c(line.material) or '-'} | {_g(line.volume_cm3)} | {_g(line.mass_g)} "
            f"| {_g(line.mass_total_g)} | {_c(line.mass_source)} |")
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
               "mass_source", "gaps")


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
                    line.mass_source, "; ".join(line.gaps)])
    status = "COMPLETE" if b.complete else "INCOMPLETE (a lower bound: " + ", ".join(b.missing) + ")"
    w.writerow(["TOTAL", "", "", "", "", "", "", "", "", round(b.total_volume_cm3, 4), "",
                b.total_mass_g, status, ""])
    for row in electrical_rows or []:
        w.writerow(row)
    return out.getvalue()
