"""The project-level check: requirements in `project.toml`, one table in `build/`
(ENGINEERING_MCP.md section 5, step 6). No kernel, no model, no network.

A PROJECT REQUIREMENT is an acceptance item (`acceptance.py`: the same kinds,
the same fields) that also names the design it is measured on:

    name = "arm"

    [[requirement]]
    id = "payload-mass"
    says = "the whole arm weighs under 400 g"
    design = "assemblies/arm.py"          # a part or an assembly: a path or a name
    kind = "mass"
    max_g = 400

`check {scope}` measures the requirements and each design's own acceptance items
(the `accept` items of the server holding that design), writes ONE table, and
answers with counts and what is not a pass. NOTHING IS REFUSED ON ITS RESULT: the
client decides what is good enough (owner, 2026-11-29: "only report and let
Claude Code decide").

INSTRUMENT HONESTY. A result is PASS only when the instrument said so. A
measurement that could not be made (a kernel that refused the question, a design
that did not build, a design the requirement names that does not exist, a
sweep cut short, a mass that is incomplete) is NOT MEASURED, whatever the item's
own kind would do with a bound. A requirement the file states badly (an unknown
kind, a missing number, a malformed table) is kept and reads NOT MEASURED with
what is wrong, as `accept` keeps an item it cannot measure. A `project.toml` that
cannot be read is reported in words and is never overwritten (nothing here
writes it).
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

import acceptance

TOML = "project.toml"
#: The table's name in `project.toml`, as an array of tables (`[[requirement]]`).
SECTIONS = ("requirement", "requirements")

PASS, FAIL, UNMEASURED, GIVEN_UP = "PASS", "FAIL", "NOT MEASURED", "GIVEN UP"
_STATUS = {acceptance.PASS: PASS, acceptance.FAIL: FAIL,
           acceptance.UNMEASURED: UNMEASURED, acceptance.UNCHECKED: UNMEASURED,
           acceptance.GIVEN_UP: GIVEN_UP}

#: The words the kernel's refusal of a question gets in `acceptance` (an item
#: that FAILS "could not be measured: ..."): that is the instrument not
#: answering, not a verdict on the design.
COULD_NOT = "could not be measured"

#: Rows named in the short answer before it says "more in the table".
SHOWN = 25


@dataclass
class Requirement:
    """One requirement of `project.toml`: the item and the design it is on."""
    id: str
    design: str                 # as written ('' when none)
    item: dict | None           # `acceptance`'s normalised item (None: unusable)
    says: str = ""
    problem: str = ""           # what is wrong with it, in words


@dataclass
class Loaded:
    requirements: list[Requirement]
    problems: list[str]         # the file or a table could not be read
    notes: list[str]
    present: bool               # there is a project.toml


@dataclass
class Row:
    """One line of the table."""
    design: str
    origin: str                 # "requirement" | "item" | "given up at done"
    id: str
    says: str
    kind: str
    status: str                 # PASS | FAIL | NOT MEASURED | GIVEN UP
    measured: str = ""
    why: str = ""

    def line(self) -> str:
        text = f"{self.status}  {self.id} on {self.design} ({self.origin})"
        if self.says:
            text += f": {self.says}"
        if self.measured:
            text += f" - {self.measured}"
        if self.why:
            text += f" - {self.why}"
        return text


# ── reading project.toml ────────────────────────────────────────────────────

def _entries(data: dict, problems: list[str]) -> list:
    out = []
    for key in SECTIONS:
        if key not in data:
            continue
        value = data[key]
        if isinstance(value, list) and all(isinstance(v, dict) for v in value):
            out += value
        else:
            problems.append(
                f"`{key}` in {TOML} must be an array of tables, one `[[{SECTIONS[0]}]]` "
                f"per requirement; its requirements were not read")
    return out


def load_requirements(root: Path | None) -> Loaded:
    """The requirements of the project's `project.toml`. Never raises, never
    writes: a file that cannot be read is a `problems` line and no requirements."""
    path = None if root is None else Path(root) / TOML
    if path is None or not path.is_file():
        return Loaded([], [], [], False)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return Loaded([], [f"{TOML} could not be read: {exc}"], [], True)
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        return Loaded([], [f"{TOML} is not valid TOML ({exc}); its requirements were not "
                           f"read, and the file was left exactly as it is"], [], True)
    problems: list[str] = []
    notes: list[str] = []
    found: dict[str, Requirement] = {}
    for n, raw in enumerate(_entries(data, problems), 1):
        design = str(raw.get("design") or "").strip()
        stripped = {k: v for k, v in raw.items() if k != "design"}
        try:
            merged, _, said = acceptance.merge([], [stripped])
        except Exception as exc:    # noqa: BLE001 - a bad table is reported, not raised
            problems.append(f"requirement {n} could not be read: {exc}")
            continue
        if not merged:
            problems.append(f"requirement {n} has no usable `id` (lower-case letters, digits, "
                            f"- or _): " + "; ".join(said))
            continue
        item = merged[0]
        bad = item.get("problem", "")
        if not design:
            bad = (bad + "; " if bad else "") + "it names no `design` to measure it on"
        if item["id"] in found:
            notes.append(f"requirement `{item['id']}` is stated twice in {TOML}; the last one "
                         f"is kept")
        found[item["id"]] = Requirement(item["id"], design, item, item.get("says", ""), bad)
    return Loaded(list(found.values()), problems, notes, True)


# ── scopes ──────────────────────────────────────────────────────────────────

def parse_scope(scope) -> tuple[str, str]:
    """`("project", "")`, `("assembly", path)` or `("design", path)` from what a
    client wrote, or `("", why)`."""
    text = str(scope or "").strip()
    if not text:
        return "", "`scope` is empty"
    if text.lower() == "project":
        return "project", ""
    if text.lower().startswith("assembly:"):
        path = text.split(":", 1)[1].strip()
        if not path:
            return "", "`assembly:` needs the assembly's path (`assembly:assemblies/arm.py`)"
        return "assembly", path
    return "design", text


# ── turning results into rows ───────────────────────────────────────────────

def honest(result: acceptance.Result, design: str, origin: str) -> Row:
    """One `acceptance.Result` as a table row. A FAIL that only says the kernel
    could not take the measurement is NOT MEASURED: a check that could not run
    is never reported as one that failed."""
    status = _STATUS.get(result.status, UNMEASURED)
    if status == FAIL and str(result.measured or "").lower().startswith(COULD_NOT):
        status = UNMEASURED
    return Row(design, origin, result.id, result.says, result.kind, status,
               str(result.measured or ""), str(result.why or ""))


_BACK = {PASS: acceptance.PASS, FAIL: acceptance.FAIL, UNMEASURED: acceptance.UNMEASURED,
         GIVEN_UP: acceptance.GIVEN_UP}


def to_result(row: Row) -> acceptance.Result:
    """A row as the `acceptance.Result` the per-design check record is made of."""
    return acceptance.Result(row.id, row.says, row.kind, _BACK[row.status], row.measured, row.why)


def not_measured(design: str, origin: str, item_id: str, says: str, kind: str,
                 reason: str) -> Row:
    return Row(design, origin, item_id, says, kind, UNMEASURED, reason)


def tally(rows: list[Row]) -> dict:
    count = lambda s: sum(1 for r in rows if r.status == s)  # noqa: E731
    return {"items": len(rows), "passed": count(PASS), "failed": count(FAIL),
            "unmeasured": count(UNMEASURED), "given_up": count(GIVEN_UP)}


def counts_line(rows: list[Row]) -> str:
    t = tally(rows)
    return (f"{t['items']} item{'' if t['items'] == 1 else 's'}: {t['passed']} passed, "
            f"{t['failed']} failed, {t['unmeasured']} NOT MEASURED, {t['given_up']} given up")


# ── the table and the answer ────────────────────────────────────────────────

def _cell(text) -> str:
    return " ".join(str(text or "").split()).replace("|", "\\|")


def table(label: str, at: str, rows: list[Row], builds: list[str], notes: list[str],
          problems: list[str]) -> str:
    """The whole table, Markdown, for `build/check.md`."""
    lines = [f"# Check: {label}", "", f"Checked {at}. {counts_line(rows)}.", ""]
    if problems:
        lines += ["## Could not be read", ""] + [f"- {p}" for p in problems] + [""]
    if builds:
        lines += ["## Builds", ""] + [f"- {b}" for b in builds] + [""]
    if notes:
        lines += ["## Notes", ""] + [f"- {n}" for n in notes] + [""]
    lines += ["## Results", ""]
    if not rows:
        lines.append("Nothing was measured: no requirement in `project.toml` and no "
                     "acceptance item on a design in this scope.")
    else:
        lines += ["| status | design | from | id | what it asks | measured |",
                  "|---|---|---|---|---|---|"]
        order = {FAIL: 0, UNMEASURED: 1, GIVEN_UP: 2, PASS: 3}
        for r in sorted(rows, key=lambda r: order.get(r.status, 9)):
            lines.append(f"| {r.status} | {_cell(r.design)} | {_cell(r.origin)} | {_cell(r.id)} "
                         f"| {_cell(r.says)} | {_cell(r.measured + (' - ' + r.why if r.why else ''))} |")
    return "\n".join(lines) + "\n"


def answer(label: str, rows: list[Row], builds: list[str], notes: list[str],
           problems: list[str], where: str) -> str:
    """The short answer: counts, what was built first, then every row that is
    not a pass, each with its number and why."""
    lines = [f"Checked {label}: {counts_line(rows)}."]
    lines += [f"Could not read: {p}" for p in problems]
    if builds:
        lines.append("Built first: " + "; ".join(builds) + ".")
    lines += notes
    loud = [r for r in rows if r.status != PASS]
    order = {FAIL: 0, UNMEASURED: 1, GIVEN_UP: 2}
    loud.sort(key=lambda r: order.get(r.status, 9))
    lines += [r.line() for r in loud[:SHOWN]]
    if len(loud) > SHOWN:
        lines.append(f"... {len(loud) - SHOWN} more in the table.")
    if not rows:
        lines.append("Nothing was measured: no requirement in `project.toml` and no acceptance "
                     "item on a design in this scope (`accept` declares items; a "
                     "`[[requirement]]` in `project.toml` names a design and an item).")
    lines.append(where)
    return "\n".join(lines)
