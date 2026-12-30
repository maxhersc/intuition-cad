"""The project's ELECTRICAL RECORD as a file: `electrical.json` (ENGINEERING_MCP.md sections 4, 5, 11).

A record to CHECK, never a schematic editor, never a PCB tool and never a circuit
simulator (the owner's answer, 2026-11-29: "components, nets, power rails, a
harness and the checks; no schematic drawing, no PCB, no circuit simulation").
Everything is plain JSON a client reads, edits, greps and diffs with its own
tools. The harness checks SUMS, one distance and one list:

  * `power`    each rail's load current against its source's maximum, with the
               margin, watts, and a battery's run time at stated duty cycles;
  * `harness`  each wire's STRAIGHT-LINE length between its two end pins, a lower
               bound on the real wire, the stated route beside it, the wire's
               ampacity if the person gave one, the connector mates;
  * the seated check (`seat_results`, run by `integrate`): every component says
               which body it is mounted on and sits on or in it.

THE SHAPE (every collection is an object keyed by id, so a name is one place):

    {"format": 1,
     "components": {"ctrl": {"part": "rpi-4-b", "kind": "board", "count": 1,
                      "ratings": {"supply_v": {"value": 5, "source": "datasheet", "ref": "..."}},
                      "pins": {"5V": {"role": "power_in", "at": [2, 3, 0]}, "GND": {...}},
                      "seat": {"body": "Base.plate", "at": [x, y, z], "box": {"min": [..], "max": [..]},
                               "rotate_deg": [0, 0, 90], "tol_mm": 0.5},
                      "mass_g": {"value": 46, "source": "datasheet"}}},
     "nets":  {"GND": ["ctrl.GND", "psu.GND"]},
     "rails": {"5v": {"voltage": {"value": 5, "source": "datasheet"},
                      "supply": {"pin": "psu.OUT", "max_current": {"value": 3, "source": "datasheet"}},
                      "loads": [{"pin": "ctrl.5V", "typ": {...}, "max": {...}, "duty": 0.5}]}},
     "harness": {"wires": {"w1": {"from": "psu.OUT", "to": "ctrl.5V", "gauge": {"mm2": 0.5},
                                  "colour": "red", "route_mm": 120,
                                  "ampacity_a": {"value": 3, "source": "datasheet"}}},
                 "mates": {"j1": {"a": "plug", "b": "jack", "pins": {"1": "1"}}}}}

A REGULATOR (`kind` regulator) may state `topology`: `linear` or `switching`. A load on
another rail that is the regulator's input pin and states no current of its own then takes the
input current derived from the regulator's output rails (`power`): linear = output current
(+ a sourced `quiescent_a` rating when stated), switching = output power / (`efficiency` rating,
0 to 1, x the input rail's voltage). No topology or no efficiency is INCOMPLETE and says
what to add; a figure stated on the load itself is used as stated.

UNITS are fixed by the field: volts, amps, mAh, grams, mm, mm2. EVERY NUMBER THAT A
CHECK USES CARRIES A SOURCE: `datasheet`, `brief` (the person said it), `measured`,
`calculated` or `guess`, with an optional `ref` (the page, URL or sentence). Every
stated number is USED (SOURCES_INFORM.md, 2026-12-08): `power` and `harness` say OK or
OVER on the numbers, and a bare number, a missing source or a `guess` (the caller's
own estimate) is KEPT and NAMED in a note beside the result, never a reason for
INCOMPLETE. Only a number that is MISSING is a gap (INCOMPLETE). The parts
library holds NO electrical rating (a library board or battery has dimensions and,
for a cell, a mass), so a rating is the caller's, with where it was read.

POSITIONS are in the ASSEMBLY's frame, in mm: `seat.at` is the component's origin, a
pin's `at` is in the component's own frame (turned by `seat.rotate_deg`, X then Y then
Z about the origin, as `use(rotate=)` does), and `seat.box` is the volume the component
fills. The kernel's bodies live in the assembly's frame and the harness keeps no
placement of a design inside it, so this is the only frame that is the same for every
reader.

THE HARNESS INFORMS. An unknown pin, a net with one pin, a component with no source on a
rating are kept in the file and named in the answer; only a change that cannot be made at
all (a path through something that is not there, an id that already exists) says so and
changes nothing. A file that is not valid JSON is never overwritten. EVERY WRITE IS ONE
read-check-write under an exclusive file lock (`build/electrical.lock`, the same helper
`project_contract.locked` is, so two server processes lose no edit); the file the person
edits by hand keeps every key it has.

No kernel, no model, no network.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import integrate_checks
import portable
import project_contract
import project_files

FILE = "electrical.json"
LOCK = "electrical.lock"
FORMAT = 1
SOURCES = ("datasheet", "brief", "measured", "calculated", "guess")
#: A number from one of these names where it was read; `guess` and a missing source are the
#: caller's own estimate (used all the same, and named).
TRUSTED = ("datasheet", "brief", "measured", "calculated")
KINDS = ("board", "servo", "motor", "battery", "regulator", "connector", "sensor", "led", "other")
#: A regulator's `topology` (an optional field of a component of kind `regulator`): how its
#: input current follows from its output. `power` derives it only when this is stated.
TOPOLOGIES = ("linear", "switching")
ACTIONS = ("show", "add", "connect", "set", "remove")
WHATS = ("component", "rail", "load", "wire", "mate", "net")
#: How far a component may sit from the body it names and still be seated (mm).
SEAT_TOL_MM = 0.5
_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
MAX_ITEMS = 2000


# ── numbers with a source ───────────────────────────────────────────────────

def _is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def split_source(text) -> tuple[str | None, str]:
    """`"datasheet: p.4"` -> ("datasheet", "p.4"); `"datasheet"` -> ("datasheet", "")."""
    if not isinstance(text, str) or not text.strip():
        return None, ""
    head, _, rest = text.partition(":")
    return head.strip().lower(), rest.strip()


def quantity(raw, where: str, problems: list[str], unit: str = "") -> dict | None:
    """A number with its source as `{value, source, ref, unit}`; None for an absent
    (None) entry. A bare number has `source` None. Never raises."""
    if raw is None:
        return None
    if _is_num(raw):
        return {"value": float(raw), "source": None, "ref": "", "unit": unit}
    if isinstance(raw, dict):
        value = raw.get("value")
        if value is not None and not _is_num(value):
            problems.append(f"{where}: `value` is {value!r}, not a number")
            value = None
        source, ref = split_source(raw.get("source"))
        extra = str(raw.get("ref") or raw.get("note") or "").strip()
        return {"value": None if value is None else float(value), "source": source,
                "ref": "; ".join(x for x in (ref, extra) if x), "unit": str(raw.get("unit") or unit)}
    problems.append(f"{where}: expected a number or {{\"value\": n, \"source\": ...}}, not {raw!r}")
    return {"value": None, "source": None, "ref": "", "unit": unit}


def untrusted(q: dict | None) -> str:
    """'' when *q* is a stated number with a named kind of source; else why not."""
    if q is None or q.get("value") is None:
        return "no value"
    src = q.get("source")
    if src is None:
        return "no source named"
    if src == "guess":
        return "its source is a guess"
    if src not in TRUSTED:
        return f"its source {src!r} is none of {', '.join(SOURCES)}"
    return ""


def _said(q: dict | None, what: str, notes: list) -> None:
    """Name in *notes* a stated number whose source is a guess, missing or untagged: it is
    used as stated (SOURCES_INFORM.md); a number that is missing is the caller's gap."""
    why = untrusted(q)
    if why and why != "no value":
        notes.append(f"{what} {q['value']:g}: {why}, used as stated (the caller's own estimate)")


def _fmt(q: dict | None, unit: str = "") -> str:
    if q is None or q.get("value") is None:
        return "MISSING"
    tag = f"{q['source']}" if q.get("source") else "NO SOURCE"
    return f"{q['value']:g}{unit} ({tag})"


def _vec3(raw):
    if isinstance(raw, (list, tuple)) and len(raw) == 3 and all(_is_num(c) for c in raw):
        return [float(c) for c in raw]
    return None


# ── the record, read ────────────────────────────────────────────────────────

@dataclass
class Record:
    components: dict = field(default_factory=dict)
    nets: dict = field(default_factory=dict)
    rails: dict = field(default_factory=dict)
    wires: dict = field(default_factory=dict)
    mates: dict = field(default_factory=dict)
    problems: list = field(default_factory=list)     # sentences, in the order found

    @property
    def empty(self) -> bool:
        return not (self.components or self.nets or self.rails or self.wires or self.mates)


def split_pin(ref) -> tuple[str, str]:
    """`"ctrl.5V"` -> ("ctrl", "5V"); a bare component id -> (id, '')."""
    text = str(ref or "").strip()
    head, _, rest = text.partition(".")
    return head, rest


def _own(raw, allowed, where, notes):
    for key in raw:
        if key not in allowed:
            notes.append(f"{where}: unknown field `{key}` (kept in the file, not read)")


def _component(cid, raw, problems, notes) -> dict:
    where = f"component {cid}"
    if not isinstance(raw, dict):
        problems.append(f"{where}: expected an object, not {type(raw).__name__}")
        raw = {}
    _own(raw, {"part", "kind", "name", "says", "count", "ratings", "pins", "seat", "mass_g",
               "body", "topology"},
         where, notes)
    kind = str(raw.get("kind") or "").strip().lower()
    if not kind:
        problems.append(f"{where}: no `kind` ({', '.join(KINDS)})")
    elif kind not in KINDS:
        problems.append(f"{where}: kind {kind!r} is none of {', '.join(KINDS)} (kept)")
    topology = str(raw.get("topology") or "").strip().lower()
    if topology and topology not in TOPOLOGIES:
        problems.append(f"{where}: `topology` is {topology!r}, none of {', '.join(TOPOLOGIES)} (kept)")
    count = raw.get("count", 1)
    if not (isinstance(count, int) and not isinstance(count, bool) and count >= 1):
        problems.append(f"{where}: `count` is {count!r}, not a whole number of 1 or more; read as 1")
        count = 1
    ratings = {}
    rr = raw.get("ratings")
    if rr is not None and not isinstance(rr, dict):
        problems.append(f"{where}: `ratings` is an object of name -> number with a source")
        rr = {}
    for name, value in (rr or {}).items():
        ratings[str(name)] = quantity(value, f"{where}, rating {name}", problems)
    pins = {}
    pr = raw.get("pins")
    if isinstance(pr, list):                            # a plain list of names is accepted
        pr = {(p["name"] if isinstance(p, dict) and "name" in p else str(p)):
              ({k: v for k, v in p.items() if k != "name"} if isinstance(p, dict) else {})
              for p in pr}
    if pr is not None and not isinstance(pr, dict):
        problems.append(f"{where}: `pins` is an object of pin name -> {{role, at}}")
        pr = {}
    for name, p in (pr or {}).items():
        p = p if isinstance(p, dict) else {}
        at = _vec3(p.get("at")) if p.get("at") is not None else None
        if p.get("at") is not None and at is None:
            problems.append(f"{where}, pin {name}: `at` is three numbers [x, y, z] in mm "
                            f"(in the component's own frame)")
        pins[str(name)] = {"role": str(p.get("role") or ""), "at": at}
    seat = None
    sr = raw.get("seat")
    if sr is not None:
        if not isinstance(sr, dict):
            problems.append(f"{where}: `seat` is {{body, at?, box?, rotate_deg?, tol_mm?}}")
        else:
            _own(sr, {"body", "at", "box", "rotate_deg", "tol_mm", "says"}, f"{where} seat", notes)
            seat = {"body": str(sr.get("body") or "").strip(), "at": None, "box": None,
                    "rotate_deg": None, "tol_mm": None}
            if sr.get("at") is not None:
                seat["at"] = _vec3(sr["at"])
                if seat["at"] is None:
                    problems.append(f"{where}: seat `at` is three numbers [x, y, z] in mm")
            if sr.get("rotate_deg") is not None:
                seat["rotate_deg"] = _vec3(sr["rotate_deg"])
                if seat["rotate_deg"] is None:
                    problems.append(f"{where}: seat `rotate_deg` is three angles [rx, ry, rz] in degrees")
            if sr.get("tol_mm") is not None:
                if _is_num(sr["tol_mm"]) and sr["tol_mm"] >= 0:
                    seat["tol_mm"] = float(sr["tol_mm"])
                else:
                    problems.append(f"{where}: seat `tol_mm` is a number of mm, 0 or more")
            box = sr.get("box")
            if box is not None:
                if isinstance(box, (list, tuple)) and len(box) == 6:
                    box = {"min": list(box[:3]), "max": list(box[3:])}
                lo = _vec3(box.get("min")) if isinstance(box, dict) else None
                hi = _vec3(box.get("max")) if isinstance(box, dict) else None
                if lo is None or hi is None or any(h <= l for l, h in zip(lo, hi)):
                    problems.append(f"{where}: seat `box` is {{min:[x,y,z], max:[x,y,z]}} in mm, "
                                    f"each max above its min")
                else:
                    seat["box"] = lo + hi
            if not seat["body"]:
                problems.append(f"{where}: its `seat` names no `body`: say which body or part it is "
                                f"mounted on")
    part = raw.get("part")
    return {"id": cid, "part": str(part).strip() if part else "", "kind": kind,
            "body": str(raw.get("body") or "").strip(), "topology": topology,
            "name": str(raw.get("name") or ""), "says": str(raw.get("says") or ""),
            "count": count, "ratings": ratings, "pins": pins, "seat": seat,
            "mass": quantity(raw.get("mass_g"), f"{where}, mass_g", problems, "g")}


def _rail(rid, raw, problems, notes) -> dict:
    where = f"rail {rid}"
    if not isinstance(raw, dict):
        problems.append(f"{where}: expected an object")
        raw = {}
    _own(raw, {"voltage", "supply", "loads", "says"}, where, notes)
    supply = None
    sr = raw.get("supply")
    if sr is not None:
        if not isinstance(sr, dict):
            problems.append(f"{where}: `supply` is {{pin, max_current}}")
        else:
            _own(sr, {"pin", "max_current"}, f"{where} supply", notes)
            supply = {"pin": str(sr.get("pin") or "").strip(),
                      "max_current": quantity(sr.get("max_current"), f"{where}, supply max_current",
                                              problems, "A")}
    loads = []
    lr = raw.get("loads")
    if lr is not None and not isinstance(lr, list):
        problems.append(f"{where}: `loads` is a list of {{pin, typ, max, duty}}")
        lr = []
    for i, ld in enumerate(lr or []):
        lw = f"{where}, load {i + 1}"
        if not isinstance(ld, dict):
            problems.append(f"{lw}: expected an object")
            continue
        _own(ld, {"pin", "component", "typ", "max", "duty", "says"}, lw, notes)
        pin = str(ld.get("pin") or ld.get("component") or "").strip()
        if not pin:
            problems.append(f"{lw}: names no `pin` (component.pin) or `component`")
        duty = quantity(ld.get("duty"), f"{lw}, duty", problems)
        if duty is not None and duty["value"] is not None and not 0 <= duty["value"] <= 1:
            problems.append(f"{lw}: duty {duty['value']:g} is outside 0 to 1 (a fraction of the "
                            f"time, not a percentage)")
        loads.append({"pin": pin, "typ": quantity(ld.get("typ"), f"{lw}, typ", problems, "A"),
                      "max": quantity(ld.get("max"), f"{lw}, max", problems, "A"),
                      "duty": duty, "says": str(ld.get("says") or "")})
    return {"id": rid, "voltage": quantity(raw.get("voltage"), f"{where}, voltage", problems, "V"),
            "supply": supply, "loads": loads, "says": str(raw.get("says") or "")}


def _wire(wid, raw, problems, notes) -> dict:
    where = f"wire {wid}"
    if not isinstance(raw, dict):
        problems.append(f"{where}: expected an object")
        raw = {}
    _own(raw, {"from", "to", "gauge", "colour", "color", "route_mm", "ampacity_a", "says"}, where, notes)
    gauge = raw.get("gauge")
    g = {"mm2": None, "awg": None}
    if isinstance(gauge, dict):
        for k in ("mm2", "awg"):
            if gauge.get(k) is not None:
                if _is_num(gauge[k]) and gauge[k] > 0:
                    g[k] = float(gauge[k])
                else:
                    problems.append(f"{where}: gauge {k} is a positive number")
    elif gauge is not None:
        problems.append(f"{where}: `gauge` is {{\"mm2\": n}} or {{\"awg\": n}}")
    route = quantity(raw.get("route_mm"), f"{where}, route_mm", problems, "mm")
    if route is not None and route["value"] is not None and route["value"] <= 0:
        problems.append(f"{where}: route_mm {route['value']:g} is not a length")
    return {"id": wid, "from": str(raw.get("from") or "").strip(), "to": str(raw.get("to") or "").strip(),
            "gauge": g, "colour": str(raw.get("colour") or raw.get("color") or ""),
            "route": route, "ampacity": quantity(raw.get("ampacity_a"), f"{where}, ampacity_a",
                                                 problems, "A"),
            "says": str(raw.get("says") or "")}


def _mate(mid, raw, problems, notes) -> dict:
    where = f"mate {mid}"
    if not isinstance(raw, dict):
        problems.append(f"{where}: expected an object {{a, b, pins?}}")
        raw = {}
    _own(raw, {"a", "b", "pins", "says"}, where, notes)
    pins = raw.get("pins")
    if pins is not None and not (isinstance(pins, dict)):
        problems.append(f"{where}: `pins` maps a's pin names to b's")
        pins = None
    return {"id": mid, "a": str(raw.get("a") or "").strip(), "b": str(raw.get("b") or "").strip(),
            "pins": {str(k): str(v) for k, v in (pins or {}).items()},
            "says": str(raw.get("says") or "")}


def _section(raw, key, problems) -> dict:
    value = raw.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        problems.append(f"`{key}` must be an object keyed by id, not {type(value).__name__}; "
                        f"nothing in it was read")
        return {}
    return value


def normalize(raw, library=None) -> Record:
    """The file's data as a `Record`, with every problem as a sentence. Never
    raises. *library*, when given, is a `parts_library.Library` (a component's
    `part` is flagged when it is not in it)."""
    rec = Record()
    problems = rec.problems
    if not isinstance(raw, dict):
        problems.append(f"{FILE} is not a JSON object")
        return rec
    notes: list[str] = []
    for cid, c in _section(raw, "components", problems).items():
        if not _ID.match(str(cid)):
            problems.append(f"component id {cid!r} is letters, digits, `_` and `-` (up to 40); "
                            f"a pin is named `id.pin`")
        rec.components[str(cid)] = _component(str(cid), c, problems, notes)
    for rid, r in _section(raw, "rails", problems).items():
        rec.rails[str(rid)] = _rail(str(rid), r, problems, notes)
    harness = raw.get("harness")
    if harness is not None and not isinstance(harness, dict):
        problems.append("`harness` is {wires: {...}, mates: {...}}")
        harness = {}
    harness = harness or {}
    for wid, w in _section(harness, "wires", problems).items():
        rec.wires[str(wid)] = _wire(str(wid), w, problems, notes)
    for mid, m in _section(harness, "mates", problems).items():
        rec.mates[str(mid)] = _mate(str(mid), m, problems, notes)
    for name, pins in _section(raw, "nets", problems).items():
        if isinstance(pins, dict):
            pins = pins.get("pins")
        if not isinstance(pins, list):
            problems.append(f"net {name}: a list of `component.pin` names")
            pins = []
        rec.nets[str(name)] = [str(p) for p in pins]
    _validate(rec, library)
    rec.problems.extend(notes)
    return rec


def _pin_problem(rec: Record, ref: str, where: str) -> str:
    """'' if *ref* names a declared pin of a known component; else a sentence."""
    comp, pin = split_pin(ref)
    if not comp:
        return f"{where}: names no pin"
    c = rec.components.get(comp)
    if c is None:
        return (f"{where}: `{ref}` names no component (components: "
                f"{', '.join(rec.components) or 'none'})")
    if not pin:
        return f"{where}: `{ref}` is a component, not a pin: say `{comp}.<pin>`"
    if pin not in c["pins"]:
        have = ", ".join(c["pins"]) or "none declared"
        return f"{where}: component {comp} has no pin `{pin}` (it declares: {have})"
    return ""


def _validate(rec: Record, library) -> None:
    out = rec.problems
    for c in rec.components.values():
        if c["part"] and library is not None and c["part"] not in library.entries:
            out.append(f"component {c['id']}: `part` {c['part']!r} is not in the parts library "
                       f"(a custom part leaves it out)")
        for name, q in c["ratings"].items():
            why = untrusted(q)
            if why:
                out.append(f"component {c['id']}: rating {name} has {why}")
    seen: dict[str, str] = {}
    for name, pins in rec.nets.items():
        if len(pins) < 2:
            out.append(f"net {name} has {len(pins)} pin{'s' if len(pins) != 1 else ''}: a net "
                       f"joins at least two")
        for ref in pins:
            p = _pin_problem(rec, ref, f"net {name}")
            if p:
                out.append(p)
            elif ref in seen and seen[ref] != name:
                out.append(f"pin {ref} is on two nets, {seen[ref]} and {name}")
            seen.setdefault(ref, name)
    for r in rec.rails.values():
        if r["supply"] is None or not r["supply"]["pin"]:
            out.append(f"rail {r['id']}: no `supply` pin")
        else:
            p = _pin_problem(rec, r["supply"]["pin"], f"rail {r['id']} supply")
            if p:
                out.append(p)
        if not r["loads"]:
            out.append(f"rail {r['id']} has no loads")
        numbers = [("voltage", r["voltage"])]
        if r["supply"]:
            numbers.append(("supply max_current", r["supply"]["max_current"]))
        for what, q in numbers:
            if q is None:
                out.append(f"rail {r['id']}: no {what} stated")
            elif untrusted(q):
                out.append(f"rail {r['id']}: {what} has {untrusted(q)}")
        for ld in r["loads"]:
            for key in ("typ", "max", "duty"):
                q = ld[key]
                if q is not None and untrusted(q):
                    out.append(f"rail {r['id']}: load {ld['pin']} {key} has {untrusted(q)}")
                elif q is None and key != "duty":
                    out.append(f"rail {r['id']}: load {ld['pin']} states no {key} current")
            comp, pin = split_pin(ld["pin"])
            if comp and comp not in rec.components:
                out.append(f"rail {r['id']}: load `{ld['pin']}` names no component")
            elif pin:
                p = _pin_problem(rec, ld["pin"], f"rail {r['id']} load")
                if p:
                    out.append(p)
    for w in rec.wires.values():
        for end in ("from", "to"):
            p = _pin_problem(rec, w[end], f"wire {w['id']} {end}")
            if p:
                out.append(p)
        if w["ampacity"] is not None and untrusted(w["ampacity"]):
            out.append(f"wire {w['id']}: ampacity_a has {untrusted(w['ampacity'])}")
        if w["from"] and w["from"] == w["to"]:
            out.append(f"wire {w['id']} starts and ends on the same pin {w['from']}")
    for m in rec.mates.values():
        for end in ("a", "b"):
            c = rec.components.get(m[end])
            if c is None:
                out.append(f"mate {m['id']}: `{end}` is {m[end]!r}, no component here")
            elif c["kind"] != "connector":
                out.append(f"mate {m['id']}: {m[end]} is a {c['kind'] or 'component with no kind'}, "
                           f"not a connector (kept)")


# ── the file: read, and every write under the lock ──────────────────────────

class ElectricalFileError(ValueError):
    """The electrical file cannot be read or written, in words."""


def path(project) -> Path:
    return Path(project) / FILE


def read_raw(project) -> tuple[dict | None, str]:
    """(the file's data, '') or (None, why not). A missing file is ({}, '')."""
    target = path(project)
    try:
        text = portable.read_text(target)
        if text is None:
            return {}, ""
        data = json.loads(text)
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"{FILE} could not be read: {exc}"
    except ValueError as exc:
        return None, f"{FILE} is not valid JSON ({exc}); fix it by hand or delete it"
    if not isinstance(data, dict):
        return None, f"{FILE} is not a JSON object; fix it by hand or delete it"
    return data, ""


def _library(project):
    try:
        import parts_library
        return parts_library.library(str(project))
    except Exception:       # noqa: BLE001 — a library that will not load costs a flag, not the answer
        return None


def load(project, library=True) -> tuple[Record, str]:
    """`(record, problem)`. *problem* is set, and the record empty, when the file
    cannot be read; a record with open `problems` is still returned."""
    raw, why = read_raw(project)
    if raw is None:
        return Record(), why
    return normalize(raw, _library(project) if library else None), ""


def transact(project, change):
    """Run *change(raw)* on the file's data as it is now, under the lock, and write
    the result back if it returned `changed=True`. *change* returns `(result,
    changed)` and does nothing slow: every other writer waits. Returns *result*; raises `ElectricalFileError` for an unreadable
    file (never overwritten), an unwritable one or a lock that stayed taken."""
    try:
        with project_contract.locked(project, lock=LOCK, file=FILE):
            raw, why = read_raw(project)
            if raw is None:
                raise ElectricalFileError(why + "; nothing was changed")
            result, changed = change(raw)
            if changed:
                raw.setdefault("format", FORMAT)
                try:
                    project_files.write_atomic(path(project), json.dumps(raw, indent=1) + "\n")
                except OSError as exc:
                    raise ElectricalFileError(f"{FILE} could not be written: {exc}") from None
            return result
    except project_contract.ContractFileError as exc:
        raise ElectricalFileError(str(exc)) from None


# ── reading it aloud ────────────────────────────────────────────────────────

def _n(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def summary(project) -> list[str]:
    """What `project` says of the electrical record; [] when there is none."""
    if not path(project).exists():
        return []
    rec, problem = load(project)
    if problem:
        return [f"Electrical: {problem}."]
    report = power_report(rec)
    lines = [f"Electrical ({FILE}): {_n(len(rec.components), 'component')}, {_n(len(rec.nets), 'net')}, "
             f"{_n(len(rec.rails), 'rail')}, {_n(len(rec.wires), 'wire')}, "
             f"{_n(len(rec.problems), 'open problem')}."]
    for r in report.rails:
        lines.append(f"  rail {r.id}: {r.line()}")
    for b in report.batteries:
        lines.append(f"  battery {b.component}: {b.line()}")
    unseated = [c["id"] for c in rec.components.values() if not c["seat"]]
    if unseated:
        lines.append("  not seated on a body: " + ", ".join(unseated))
    for p in rec.problems[:5]:
        lines.append(f"  problem: {p}")
    if len(rec.problems) > 5:
        lines.append(f"  ... {len(rec.problems) - 5} more (`electrical_show`)")
    return lines


def view(project) -> tuple[str, bool]:
    """The whole record as text (`electrical_show` and `electrical show`)."""
    rec, problem = load(project)
    if problem:
        return problem + ".", True
    head = f"Electrical record ({FILE}, {'present' if path(project).exists() else 'not written yet'})."
    if rec.empty and rec.problems:
        return head + " Nothing could be read from it:\n" + "\n".join(f"- {p}" for p in rec.problems), False
    if rec.empty:
        return (head + " Nothing is recorded yet. `electrical add` a component (kind, part, ratings "
                "with sources, pins, seat), then `connect` nets, add a rail with its supply and "
                "loads, and wires."), False
    lines = [head, f"{_n(len(rec.components), 'component')}, {_n(len(rec.nets), 'net')}, "
                   f"{_n(len(rec.rails), 'rail')}, {_n(len(rec.wires), 'wire')}, "
                   f"{_n(len(rec.mates), 'mate')}."]
    for c in rec.components.values():
        bits = [f"{c['kind'] or 'no kind'}"]
        if c["part"]:
            bits.append(f"library {c['part']}")
        if c.get("body"):
            bits.append(f"is the body {c['body']}")
        if c["count"] != 1:
            bits.append(f"x{c['count']}")
        pins = ", ".join(f"{n}" + (f" ({p['role']})" if p["role"] else "")
                         + ("" if p["at"] is None else f" at {p['at']}") for n, p in c["pins"].items())
        lines.append(f"- {c['id']}: " + ", ".join(bits) + (f"; pins {pins}" if pins else "; no pins"))
        for name, q in c["ratings"].items():
            lines.append(f"    rating {name} = {_fmt(q)}" + (f" [{q['ref']}]" if q and q["ref"] else ""))
        if c["mass"] is not None:
            lines.append(f"    mass {_fmt(c['mass'], ' g')}")
        s = c["seat"]
        if s:
            where = []
            if s["at"] is not None:
                where.append(f"at {s['at']}")
            if s["box"] is not None:
                where.append(f"box {s['box']}")
            if s["rotate_deg"] is not None:
                where.append(f"turned {s['rotate_deg']} deg")
            lines.append(f"    seat on {s['body'] or '(no body named)'} " + " ".join(where))
        else:
            lines.append("    not seated on any body")
    for name, pins in rec.nets.items():
        lines.append(f"- net {name}: {', '.join(pins) or 'no pins'}")
    for r in rec.rails.values():
        s = r["supply"]
        lines.append(f"- rail {r['id']}: {_fmt(r['voltage'], ' V')}; supplied by "
                     f"{s['pin'] if s else 'nothing named'}"
                     + (f", max {_fmt(s['max_current'], ' A')}" if s else "")
                     + f"; {_n(len(r['loads']), 'load')}")
        for ld in r["loads"]:
            lines.append(f"    load {ld['pin']}: typ {_fmt(ld['typ'], ' A')}, max {_fmt(ld['max'], ' A')}"
                         + (f", duty {_fmt(ld['duty'])}" if ld["duty"] else ""))
    for w in rec.wires.values():
        g = w["gauge"]
        gauge = (f"{g['mm2']:g} mm2" if g["mm2"] else f"AWG {g['awg']:g}" if g["awg"] else "no gauge")
        lines.append(f"- wire {w['id']}: {w['from']} to {w['to']}, {gauge}"
                     + (f", {w['colour']}" if w["colour"] else "")
                     + (f", route {_fmt(w['route'], ' mm')}" if w["route"] else "")
                     + (f", ampacity {_fmt(w['ampacity'], ' A')}" if w["ampacity"] else ""))
    for m in rec.mates.values():
        lines.append(f"- mate {m['id']}: {m['a']} with {m['b']}"
                     + (f", pins {m['pins']}" if m["pins"] else ", same pin names"))
    if rec.problems:
        lines.append("Open problems (kept in the file, nothing refused):")
        lines += [f"- {p}" for p in rec.problems]
    return "\n".join(lines), False


# ── changing it ─────────────────────────────────────────────────────────────

def _flagged(project, text: str, written: list, about) -> str:
    """*text* with the problems of what was just *written* that *about(problems)* picks.

    Called AFTER the lock is let go: it loads the parts library, which takes 0.1 s here and
    about 0.5 s on Windows, and every other writer would wait for it (six agents writing at
    once waited out the 30 s and were refused, 2026-12-30)."""
    if not written:
        return text
    flags = about(normalize(written[-1], _library(project)).problems)
    return text + (" Kept, with these open: " + "; ".join(flags) if flags else "")


def _naming(ident: str):
    return lambda problems: [p for p in problems if ident in p][:8]


def _as_data(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _collection(raw: dict, what: str, create: bool):
    """The dict a `what` lives in inside the raw file, or (None, why)."""
    if what == "wire" or what == "mate":
        h = raw.get("harness")
        if h is None and create:
            h = raw["harness"] = {}
        if not isinstance(h, dict):
            return None, "`harness` in the file is not an object"
        key = "wires" if what == "wire" else "mates"
        if h.get(key) is None and create:
            h[key] = {}
        c = h.get(key)
    else:
        key = {"component": "components", "rail": "rails", "net": "nets"}[what]
        if raw.get(key) is None and create:
            raw[key] = {}
        c = raw.get(key)
    if c is not None and not isinstance(c, dict):
        return None, f"`{key}` in the file is not an object keyed by id"
    return c, ""


def _need_id(args, what) -> tuple[str, str]:
    ident = str(args.get("id") or args.get("name") or "").strip()
    if not ident:
        return "", f"`{what}` needs an `id`"
    if not _ID.match(ident):
        return "", f"id {ident!r} is letters, digits, `_` and `-`, up to 40 (a pin is `id.pin`)"
    return ident, ""


def run(project, args: dict) -> tuple[str, bool]:
    """The `electrical` tool: `(answer, is_error)`."""
    action = str(args.get("action") or "show").strip().lower()
    if action not in ACTIONS:
        return (f"`action` is one of {', '.join(ACTIONS)}, not {action!r}. `show` reads the record; "
                f"the rest change it."), True
    if action == "show":
        return view(project)
    try:
        if action == "add":
            return _add(project, args)
        if action == "connect":
            return _connect(project, args)
        if action == "set":
            return _set(project, args)
        return _remove(project, args)
    except ElectricalFileError as exc:
        return str(exc), True


def _add(project, args):
    what = str(args.get("what") or "").strip().lower()
    if what not in WHATS:
        return f"`add` needs `what`: one of {', '.join(WHATS)}.", True
    if what == "net":
        return _connect(project, {"net": args.get("id") or args.get("name"),
                                  "pins": args.get("pins") or args.get("data")})
    ident, why = _need_id(args, what)
    if why:
        return why + ".", True
    data = _as_data(args.get("data"))
    if what == "load":
        if not isinstance(data, dict):
            return "`add what=load` needs `data` {pin, typ, max, duty} and `id` the rail's id.", True
    elif not isinstance(data, dict):
        return f"`add what={what}` needs `data`: the {what}'s fields as an object.", True
    written: list = []

    def change(raw):
        if what == "load":
            rails, why = _collection(raw, "rail", False)
            if rails is None or ident not in (rails or {}):
                return ((why or f"there is no rail {ident!r} to add a load to (rails: "
                         f"{', '.join(rails or {}) or 'none'}); `add what=rail` first."), True), False
            rail = rails[ident]
            if not isinstance(rail, dict) or not isinstance(rail.get("loads", []), list):
                return (f"rail {ident}'s `loads` in the file is not a list; nothing changed.", True), False
            rail.setdefault("loads", []).append(data)
            text = f"Added a load to rail {ident}"
        else:
            col, why = _collection(raw, what, True)
            if col is None:
                return (why + "; nothing was changed.", True), False
            if ident in col:
                return (f"{what} {ident} already exists; change it with `set` (path "
                        f"`{_where(what)}.{ident}.<field>`) or `remove` it first.", True), False
            if sum(len(v) for v in raw.values() if isinstance(v, dict)) >= MAX_ITEMS:
                return (f"the record already holds {MAX_ITEMS} entries; nothing was added.", True), False
            col[ident] = data
            text = f"Added {what} {ident}"
        written.append(raw)
        return (text + ".", False), True

    text, bad = transact(project, change)
    return _flagged(project, text, written, _naming(ident)), bad


def _where(what):
    return {"component": "components", "rail": "rails", "wire": "harness.wires",
            "mate": "harness.mates", "net": "nets"}[what]


def _connect(project, args):
    name = str(args.get("net") or args.get("id") or "").strip()
    pins = _as_data(args.get("pins"))
    if isinstance(pins, str):
        pins = [p for p in pins.replace(",", " ").split() if p]
    if not name or not isinstance(pins, list) or not pins:
        return "`connect` needs `net` (its name) and `pins`: a list of `component.pin`.", True
    pins = [str(p).strip() for p in pins]
    written: list = []

    def change(raw):
        nets, why = _collection(raw, "net", True)
        if nets is None:
            return (why + "; nothing was changed.", True), False
        existed = name in nets
        current = nets.get(name)
        if isinstance(current, dict):
            current = current.get("pins")
        if current is None:
            current = []
        if not isinstance(current, list):
            return (f"net {name} in the file is not a list of pins; nothing changed.", True), False
        added = [p for p in pins if p not in current]
        merged = current + added
        if isinstance(nets.get(name), dict):
            nets[name]["pins"] = merged
        else:
            nets[name] = merged
        text = (f"Net {name} now joins {', '.join(merged)}"
                + (f" (added {', '.join(added)})" if added and current else "") + ".")
        written.append(raw)
        return (text, False), bool(added) or not existed

    def about(problems):
        return list(dict.fromkeys(_naming(f"net {name}")(problems) + [
            p for p in _naming("on two nets")(problems) if any(x in p for x in pins)]))

    text, bad = transact(project, change)
    return _flagged(project, text, written, about), bad


def _walk(root, parts: list):
    """The container for *parts*[:-1] inside *root*, or (None, why). An entry (a
    component, a rail, a wire) must already exist; a field inside it is made."""
    node = root
    entry = 3 if parts[0] == "harness" else 2
    for i, key in enumerate(parts[:-1]):
        if isinstance(node, dict):
            if key not in node or node[key] is None:
                if i < entry:
                    return None, (f"there is nothing at `{'.'.join(map(str, parts[:i + 1]))}`: "
                                  f"`add` it first")
                node[key] = {}
            node = node[key]
        elif isinstance(node, list):
            try:
                node = node[int(key)]
            except (ValueError, IndexError):
                return None, f"`{key}` is not an index of the list at `{'.'.join(map(str, parts[:i]))}`"
        else:
            return None, f"`{'.'.join(map(str, parts[:i]))}` is a value, not an object"
    return node, ""


def _set(project, args):
    path_arg = args.get("path")
    if isinstance(path_arg, str):
        parts = [p for p in path_arg.strip().split(".") if p]
    elif isinstance(path_arg, list):
        parts = [str(p) for p in path_arg]
    else:
        parts = []
    if len(parts) < 3 and not (len(parts) == 2 and parts[0] in ("nets",)):
        return ("`set` needs `path`: where to put `value`, e.g. `components.ctrl.ratings.supply_v`, "
                "`rails.5v.supply.max_current`, `harness.wires.w1.route_mm` (a list of keys also works "
                "for a pin name with a dot in it). Add a whole entry with `add`."), True
    if "value" not in args:
        return "`set` needs `value` (a number, text, or an object such as {\"value\": 3, \"source\": \"datasheet\"}); `null` clears the field.", True
    value = _as_data(args["value"]) if isinstance(args["value"], str) and args["value"][:1] in "[{" \
        else args["value"]
    written: list = []

    def change(raw):
        if parts[0] not in ("components", "rails", "harness", "nets"):
            return (f"`{parts[0]}` is not part of the record: the paths start with components, "
                    f"rails, nets or harness.", True), False
        node, why = _walk(raw, parts)
        if node is None:
            return (why + "; nothing was changed.", True), False
        key = parts[-1]
        if isinstance(node, list):
            try:
                idx = int(key)
                if value is None:
                    node.pop(idx)
                else:
                    node[idx] = value
            except (ValueError, IndexError):
                return (f"`{key}` is not an index of that list; nothing changed.", True), False
        elif isinstance(node, dict):
            if value is None:
                node.pop(key, None)
            else:
                node[key] = value
        else:
            return ("that path runs through a value, not an object; nothing changed.", True), False
        text = (f"Set `{'.'.join(parts)}`" if value is not None else f"Cleared `{'.'.join(parts)}`") + "."
        written.append(raw)
        return (text, False), True

    text, bad = transact(project, change)
    return _flagged(project, text, written, _naming(parts[1] if len(parts) > 1 else parts[0])), bad


def _remove(project, args):
    what = str(args.get("what") or "").strip().lower()
    if what not in WHATS + ("pin",):
        return f"`remove` needs `what`: one of {', '.join(WHATS + ('pin',))}.", True
    ident = str(args.get("id") or args.get("name") or "").strip()
    if not ident:
        return f"`remove what={what}` needs `id`.", True

    def change(raw):
        if what == "load":
            rails, why = _collection(raw, "rail", False)
            rail = (rails or {}).get(ident)
            if not isinstance(rail, dict) or not isinstance(rail.get("loads"), list):
                return (why or f"there is no rail {ident!r} with loads; nothing changed.", True), False
            pin = str(args.get("pin") or "").strip()
            keep = [ld for ld in rail["loads"]
                    if not (isinstance(ld, dict) and (ld.get("pin") or ld.get("component")) == pin)]
            if not pin or len(keep) == len(rail["loads"]):
                return (f"rail {ident} has no load on `{pin}` (its loads: "
                        f"{', '.join(str((ld or {}).get('pin') or (ld or {}).get('component')) for ld in rail['loads']) or 'none'}); "
                        f"nothing changed.", True), False
            rail["loads"] = keep
            return (f"Removed the load on {pin} from rail {ident}.", False), True
        if what == "pin":
            nets, why = _collection(raw, "net", False)
            pins = (nets or {}).get(ident)
            if isinstance(pins, dict):
                pins = pins.get("pins")
            pin = str(args.get("pin") or "").strip()
            if not isinstance(pins, list) or pin not in pins:
                return (why or f"net {ident!r} does not hold `{pin}`; nothing changed.", True), False
            pins.remove(pin)
            return (f"Removed {pin} from net {ident}.", False), True
        col, why = _collection(raw, what, False)
        if col is None or ident not in col:
            return (why or f"there is no {what} {ident!r} (it has: {', '.join(col or {}) or 'none'}); "
                    f"nothing changed.", True), False
        del col[ident]
        text = f"Removed {what} {ident}."
        left = [p for p in normalize(raw).problems if re.search(rf"\b{re.escape(ident)}\b", p)]
        if what == "component":
            if left:
                text += (" Things that named it are kept and flagged, not changed: "
                         + "; ".join(left[:6]))
        return (text, False), True

    text, bad = transact(project, change)
    return text, bad


# ── power ───────────────────────────────────────────────────────────────────

OK, OVER, INCOMPLETE = "OK", "OVER", "INCOMPLETE"


@dataclass
class RailResult:
    id: str
    status: str                       # OK | OVER | INCOMPLETE
    voltage: dict | None
    supply_pin: str
    supply_max_a: float | None
    max_a: float                      # sum of the loads' maximum currents, as stated
    max_trusted_a: float              # ... of those that carry a stated source (a floor)
    typ_a: float                      # sum of typical x duty, as stated
    margin_a: float | None
    power_max_w: float | None
    power_typ_w: float | None
    gaps: list = field(default_factory=list)
    loads: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    def line(self) -> str:
        sup = "no supply rating" if self.supply_max_a is None else f"supply max {self.supply_max_a:g} A"
        margin = "" if self.margin_a is None else f", margin {self.margin_a:+.3f} A"
        text = (f"{self.status}: peak load {self.max_a:g} A, average {self.typ_a:g} A against {sup}"
                f"{margin}")
        if self.gaps:
            text += f" ({len(self.gaps)} gap{'s' if len(self.gaps) != 1 else ''}: {self.gaps[0]}"
            text += ")" if len(self.gaps) == 1 else f"; +{len(self.gaps) - 1} more)"
        return text


@dataclass
class BatteryResult:
    component: str
    status: str                       # OK | INCOMPLETE
    capacity_mah: float | None
    avg_a: float
    max_a: float
    run_h: float | None               # at the average draw
    floor_h: float | None             # at every load's maximum, all the time
    rails: list = field(default_factory=list)
    gaps: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    def line(self) -> str:
        if self.run_h is None:
            return f"{self.status}: no run time ({self.gaps[0] if self.gaps else 'nothing to divide'})"
        text = (f"{self.status}: {self.run_h:.2f} h at the average draw {self.avg_a:g} A"
                + (f", at least {self.floor_h:.2f} h with every load at its maximum" if self.floor_h else ""))
        if self.gaps:
            text += f" (NOT a result: {self.gaps[0]}" + (f"; +{len(self.gaps) - 1} more)" if len(self.gaps) > 1 else ")")
        return text


@dataclass
class PowerReport:
    rails: list
    batteries: list
    problems: list


def _reg_input(rec: Record, cid: str, vin_q: dict | None, stack: frozenset):
    """The input current a regulator `cid` draws from the rail that feeds it, derived from
    what its output rails carry: (typ_a | None, max_a | None, gaps, notes).

    ASSUMED, and said in the notes: a LINEAR regulator passes its output current through
    (input = output, plus a `quiescent_a` rating when one is stated with a source); a
    SWITCHING one draws output power / (efficiency x input voltage), which needs an
    `efficiency` rating (0 to 1) and the rail voltages. No topology or no efficiency is a
    GAP (INCOMPLETE), never a silent default; a figure that is a guess is used and named."""
    comp = rec.components[cid]
    outs = [r for r in rec.rails.values()
            if r["supply"] and split_pin(r["supply"]["pin"])[0] == cid]
    gaps: list[str] = []
    notes: list[str] = []
    topo = comp.get("topology") or ""
    if cid in stack:
        return None, None, [f"regulator {cid} is its own input (a loop of regulators)"], notes
    if topo not in TOPOLOGIES:
        return None, None, [f"regulator {cid} states no `topology` (linear or switching), so its "
                            f"input current cannot be derived from its output"], notes
    down = [(r, _rail_power(rec, r, stack | {cid})) for r in outs]
    for r, res in down:
        for g in res.gaps:
            if g.startswith("load "):
                gaps.append(f"output rail {r['id']}: {g}")
    typ = sum(res.typ_a for _, res in down)
    mx = sum(res.max_a for _, res in down)
    if topo == "linear":
        notes.append(f"{cid} is linear: input current = output current")
        iq = comp["ratings"].get("quiescent_a")
        if iq is not None and iq["value"] is not None:
            _said(iq, f"regulator {cid} quiescent_a", notes)
            typ += iq["value"]
            mx += iq["value"]
            notes.append(f"plus its quiescent current {iq['value']:g} A")
        else:
            notes.append("no quiescent current stated, so none is added")
        return typ, mx, gaps, notes
    eff = comp["ratings"].get("efficiency")
    if eff is None or eff["value"] is None:
        return None, None, gaps + [
            f"regulator {cid} is switching and states no `efficiency` rating (0 to 1): its "
            f"input current cannot be derived"], notes
    _said(eff, f"regulator {cid} efficiency", notes)
    if not 0 < eff["value"] <= 1:
        return None, None, gaps + [f"regulator {cid} efficiency {eff['value']:g} is not a "
                                   f"fraction above 0 and up to 1"], notes
    if vin_q is None or vin_q["value"] is None:
        return None, None, gaps + [f"the rail that feeds {cid} states no voltage"], notes
    _said(vin_q, f"input voltage of {cid}", notes)
    p_typ = p_max = 0.0
    for r, res in down:
        vq = r["voltage"]
        if vq is None or vq["value"] is None:
            return None, None, gaps + [f"output rail {r['id']} of {cid} states no voltage"], notes
        _said(vq, f"output rail {r['id']} voltage", notes)
        p_typ += vq["value"] * res.typ_a
        p_max += vq["value"] * res.max_a
    notes.append(f"{cid} is switching: input current = output power / (efficiency "
                 f"{eff['value']:g} x input {vin_q['value']:g} V)")
    return (p_typ / (eff["value"] * vin_q["value"]), p_max / (eff["value"] * vin_q["value"]),
            gaps, notes)


def _rail_power(rec: Record, r: dict, stack: frozenset = frozenset()) -> RailResult:
    gaps: list[str] = []
    notes: list[str] = []
    s = r["supply"]
    supply_q = s["max_current"] if s else None
    supply = supply_q["value"] if supply_q and supply_q["value"] is not None else None
    if not s or not s["pin"]:
        gaps.append("the rail names no supply pin")
    elif supply is None:
        gaps.append(f"the supply {s['pin']} states no max current")
    else:
        _said(supply_q, f"supply {s['pin']} max current", notes)
    if s and s["pin"] and split_pin(s["pin"])[0] not in rec.components:
        gaps.append(f"the supply component {split_pin(s['pin'])[0]!r} is not in the record")
    vq = r["voltage"]
    if vq is None or vq["value"] is None:
        gaps.append("the rail states no voltage (watts need it)")
    else:
        _said(vq, "rail voltage", notes)
    if not r["loads"]:
        gaps.append("the rail has no loads listed")
    typ_sum = max_sum = 0.0
    max_trusted = 0.0
    loads = []
    for ld in r["loads"]:
        name = ld["pin"] or "(unnamed load)"
        duty_q = ld["duty"]
        duty = 1.0
        if duty_q is not None and duty_q["value"] is not None and 0 <= duty_q["value"] <= 1:
            duty = duty_q["value"]
            _said(duty_q, f"load {name} duty", notes)
        elif duty_q is not None:
            gaps.append(f"load {name} has a duty that is not a fraction from 0 to 1")
        else:
            notes.append(f"load {name} states no duty: taken as 1 (on all the time)")
        row = {"pin": name, "typ_a": None, "max_a": None, "duty": duty}
        # A load that is the INPUT of a regulator, with no current of its own stated, takes the
        # current derived from what the regulator's output rails carry. A stated figure stands.
        cid = split_pin(ld["pin"])[0]
        derived = None
        if (cid in rec.components and rec.components[cid]["kind"] == "regulator"
                and any(rr["supply"] and split_pin(rr["supply"]["pin"])[0] == cid
                        for rr in rec.rails.values())
                and any(ld[k] is None or ld[k]["value"] is None for k in ("typ", "max"))):
            derived = _reg_input(rec, cid, vq, stack)
            for g in derived[2]:
                gaps.append(f"load {name} (derived from regulator {cid}): {g}")
            for n in derived[3]:
                notes.append(f"load {name}: {n}")
            row["derived_from"] = cid
        for key, label in (("typ", "typical"), ("max", "maximum")):
            q = ld[key]
            if (q is None or q["value"] is None) and derived is not None \
                    and derived[0 if key == "typ" else 1] is not None:
                value = derived[0 if key == "typ" else 1]
                row[f"{key}_a"] = value
                if key == "typ":
                    typ_sum += value * duty
                else:
                    max_sum += value
                    if not derived[2]:
                        max_trusted += value
                continue
            if q is None or q["value"] is None:
                gaps.append(f"load {name} has no {label} current")
                continue
            why = untrusted(q)
            _said(q, f"load {name} {label} current", notes)
            row[f"{key}_a"] = q["value"]
            if key == "typ":
                typ_sum += q["value"] * duty
            else:
                max_sum += q["value"]
                if not why:
                    max_trusted += q["value"]
        loads.append(row)
    margin = None if supply is None else supply - max_sum
    if not gaps:
        status = OK if margin >= -1e-9 else OVER
    elif supply is not None and max_sum > supply + 1e-9:
        # the stated loads alone already break the supply: the missing ones only add
        status = OVER
        notes.append(f"over by the stated numbers alone: {max_sum:g} A of stated load "
                     f"against {supply:g} A, whatever the gaps hold")
    else:
        status = INCOMPLETE
    volts = vq["value"] if vq and vq["value"] is not None else None
    return RailResult(r["id"], status, vq, s["pin"] if s else "", supply, max_sum, max_trusted,
                      typ_sum, margin,
                      None if volts is None else volts * max_sum,
                      None if volts is None else volts * typ_sum, gaps, loads, notes)


def power_report(rec: Record) -> PowerReport:
    rails = [_rail_power(rec, r) for r in rec.rails.values()]
    batteries = []
    fed: dict[str, list] = {}
    for rr in rails:
        comp = split_pin(rr.supply_pin)[0]
        if comp and comp in rec.components and rec.components[comp]["kind"] == "battery":
            fed.setdefault(comp, []).append(rr)
    for cid, from_rails in fed.items():
        gaps, notes = [], []
        cap_q = rec.components[cid]["ratings"].get("capacity_mah")
        cap = cap_q["value"] if cap_q and cap_q["value"] is not None else None
        if cap is None:
            gaps.append(f"battery {cid} has no `capacity_mah` rating")
        else:
            _said(cap_q, f"battery {cid} capacity_mah", notes)
        avg = sum(r.typ_a for r in from_rails)
        peak = sum(r.max_a for r in from_rails)
        for r in from_rails:
            bad = [g for g in r.gaps if g.startswith("load ")]
            gaps += [f"rail {r.id}: {g}" for g in bad]
        run = None if cap is None or avg <= 0 else cap / (avg * 1000.0)
        floor = None if cap is None or peak <= 0 else cap / (peak * 1000.0)
        if cap is not None and avg <= 0:
            gaps.append("no average draw is stated, so there is nothing to divide the capacity by")
        batteries.append(BatteryResult(cid, INCOMPLETE if gaps else OK, cap, avg, peak, run, floor,
                                       [r.id for r in from_rails], gaps, notes))
    return PowerReport(rails, batteries, rec.problems)


def _g(x) -> str:
    return "MISSING" if x is None else f"{x:g}"


def power_text(rec: Record) -> str:
    """The `power` answer."""
    report = power_report(rec)
    if not rec.rails:
        return ("No rails are recorded in electrical.json. `electrical add what=rail` with a "
                "voltage, a supply {pin, max_current} and its loads; every number with a source.")
    lines = ["Power budget. Sums only: peak = every load at its stated maximum at once, average = "
             "typical current x duty; no circuit is solved. Amps, volts, watts; every number is "
             "followed by where it came from."]
    for r in report.rails:
        v = r.voltage
        lines.append("")
        lines.append(f"Rail {r.id} ({_fmt(v, ' V')}), supply {r.supply_pin or 'none named'}: {r.status}")
        lines.append(f"  supply max current: "
                     f"{_fmt(rec.rails[r.id]['supply']['max_current'], ' A') if rec.rails[r.id]['supply'] else 'MISSING'}")
        for row, ld in zip(r.loads, rec.rails[r.id]["loads"]):
            if row.get("derived_from") and ld["typ"] is None and ld["max"] is None:
                lines.append(f"  load {row['pin']}: DERIVED from regulator {row['derived_from']}'s "
                             f"output: typ {_g(row['typ_a'])} A, max {_g(row['max_a'])} A, "
                             f"duty {row['duty']:g}")
                continue
            lines.append(f"  load {row['pin']}: typ {_fmt(ld['typ'], ' A')}, max {_fmt(ld['max'], ' A')}"
                         f", duty {row['duty']:g}")
        lines.append(f"  peak load {r.max_a:g} A, average load {r.typ_a:g} A"
                     + ("" if r.margin_a is None else f"; margin at peak {r.margin_a:+.3f} A "
                        f"({'under' if r.margin_a >= 0 else 'OVER'} the supply)"))
        if r.power_max_w is not None:
            lines.append(f"  power: {r.power_max_w:.3f} W at peak, {r.power_typ_w:.3f} W average"
                         + ("" if r.status == OK else " (not a result: see the gaps)"
                            if r.gaps else ""))
        if r.supply_max_a is not None and v and v["value"] is not None:
            lines.append(f"  supply can give {v['value'] * r.supply_max_a:.3f} W")
        for g in r.gaps:
            lines.append(f"  INCOMPLETE: {g}")
        for n in r.notes:
            lines.append(f"  note: {n}")
    for b in report.batteries:
        lines.append("")
        lines.append(f"Battery {b.component} (feeds {', '.join(b.rails)}): {b.status}")
        if b.capacity_mah is not None:
            lines.append(f"  capacity {_fmt(rec.components[b.component]['ratings'].get('capacity_mah'), ' mAh')}")
        if b.run_h is not None:
            lines.append(f"  run time {b.run_h:.2f} h at the average draw {b.avg_a:g} A"
                         + (f"; at least {b.floor_h:.2f} h if every load drew its maximum all the time"
                            if b.floor_h else "") + ". Rated capacity, not derated for the draw, "
                         "temperature or cut-off voltage.")
        for g in b.gaps:
            lines.append(f"  INCOMPLETE: {g}")
        for n in b.notes:
            lines.append(f"  note: {n}")
    if rec.problems:
        lines.append("")
        lines.append(f"The record has {len(rec.problems)} open problem(s); `electrical_show` lists them.")
    return "\n".join(lines)


# ── the harness ─────────────────────────────────────────────────────────────

def rotation(deg) -> list[list[float]]:
    """The matrix for X then Y then Z turns about the origin (`use(rotate=)`)."""
    rx, ry, rz = (math.radians(a) for a in (deg or (0, 0, 0)))
    cx, sx, cy, sy, cz, sz = math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry), math.cos(rz), math.sin(rz)
    X = [[1, 0, 0], [0, cx, -sx], [0, sx, cx]]
    Y = [[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]
    Z = [[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]

    def mul(a, b):
        return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    return mul(Z, mul(Y, X))


def pin_world(rec: Record, ref: str, bodies=None) -> tuple[list[float] | None, str]:
    """Where a pin is in the assembly's frame, or why it cannot be placed. *bodies*, when
    given, is the set of body and part names the built assembly has: the seat must be one."""
    comp, pin = split_pin(ref)
    c = rec.components.get(comp)
    if c is None:
        return None, f"{ref}: no component {comp!r}"
    p = c["pins"].get(pin)
    if p is None:
        return None, f"{ref}: component {comp} declares no pin {pin!r}"
    if p["at"] is None:
        return None, f"{ref}: the pin has no `at` (its place in the component's own frame, mm)"
    seat = c["seat"]
    if not seat or seat["at"] is None:
        return None, (f"{comp} has no `seat.at`: where its origin is in the assembly's frame, mm")
    if bodies is not None and seat["body"] and seat["body"] not in bodies:
        return None, f"{comp} is seated on {seat['body']!r}, which the assembly does not have"
    R = rotation(seat["rotate_deg"])
    x = [sum(R[i][j] * p["at"][j] for j in range(3)) + seat["at"][i] for i in range(3)]
    return x, ""


def _wire_current(rec: Record, rails: dict, ref: str):
    """`(amps, label, complete, floor)` of the current a wire on pin *ref* may carry: the
    rail's total at peak when it is the supply pin, the load's own maximum when it is a
    load's. *floor* is the part of it that is stated (a missing load adds to it)."""
    for rr in rails.values():
        if rr.supply_pin == ref:
            return (rr.max_a, f"rail {rr.id} peak load", not rr.gaps and rr.status != INCOMPLETE,
                    rr.max_trusted_a)
        for ld in rec.rails[rr.id]["loads"]:
            if ld["pin"] == ref:
                q = ld["max"]
                have = q["value"] if q and q["value"] is not None else None
                ok = have is not None
                return have, f"load {ref} maximum on rail {rr.id}", ok, (have if ok else 0.0)
    return None, "", False, 0.0


def harness_text(rec: Record, bodies=None, assembly: str = "") -> str:
    """The `harness` answer: each wire's straight-line length, a LOWER BOUND."""
    if not rec.wires and not rec.mates:
        return ("No wires are recorded in electrical.json. `electrical add what=wire` with `from` and "
                "`to` pins (`component.pin`), a gauge and, if you know it, `route_mm`.")
    rails = {r.id: r for r in power_report(rec).rails}
    head = ("Harness. A wire's STRAIGHT-LINE distance between its two pins is a LOWER BOUND on its "
            "length: a real route goes around things and is longer. Positions are the assembly's "
            "frame, mm.")
    if assembly:
        head += f" Seats are checked against the built {assembly}."
    else:
        head += (" No assembly was named, so seats are NOT checked against any built body: "
                 "positions are as stated in the record.")
    lines = [head]
    counts = {"measured": 0, "not": 0, "impossible": 0}
    for w in rec.wires.values():
        a, why_a = pin_world(rec, w["from"], bodies)
        b, why_b = pin_world(rec, w["to"], bodies)
        g = w["gauge"]
        gauge = f"{g['mm2']:g} mm2" if g["mm2"] else f"AWG {g['awg']:g}" if g["awg"] else "no gauge stated"
        row = f"Wire {w['id']} ({w['from']} to {w['to']}, {gauge}" + (f", {w['colour']}" if w["colour"] else "") + "): "
        if a is None or b is None:
            counts["not"] += 1
            row += "NOT MEASURED: " + "; ".join(x for x in (why_a, why_b) if x)
            straight = None
        else:
            straight = math.dist(a, b)
            counts["measured"] += 1
            row += f"at least {straight:.2f} mm (straight line)"
        route = w["route"]
        if route is not None and route["value"] is not None:
            row += f"; stated route {route['value']:g} mm ({route['source'] or 'no source'})"
            if straight is not None and route["value"] < straight - 1e-6:
                counts["impossible"] += 1
                row += (f": IMPOSSIBLE, {straight - route['value']:.2f} mm shorter than the straight "
                        f"line between its ends")
        lines.append(row)
        amps, label, complete, floor = _wire_current(rec, rails, w["from"])
        if amps is None:
            amps, label, complete, floor = _wire_current(rec, rails, w["to"])
        amp = w["ampacity"]
        if amp is None or amp["value"] is None:
            lines.append("    ampacity: no ampacity given (none is looked up: this repository holds "
                         "no ampacity table), so the gauge is not compared"
                         + (f"; it would carry up to {amps:g} A ({label})" if amps is not None
                            else "; no rail states the current it carries"))
        else:
            why = untrusted(amp)
            said = (f" ({why}: used as stated, the caller's own estimate)"
                    if why and why != "no value" else "")
            if amps is None:
                lines.append(f"    ampacity {_fmt(amp, ' A')}: NOT MEASURED against anything: no rail "
                             f"names either end as a supply or a load")
            else:
                if not complete:
                    state = ("OVER (already, by the stated numbers alone)"
                             if floor > amp["value"] + 1e-9 else "INCOMPLETE")
                    reason = "the current has a gap: a number is missing (`power`)"
                    lines.append(f"    ampacity {_fmt(amp, ' A')} against {amps:g} A ({label}): "
                                 f"{state}: {reason}{said}")
                else:
                    state = "OK" if amps <= amp["value"] + 1e-9 else "OVER"
                    lines.append(f"    ampacity {_fmt(amp, ' A')} against {amps:g} A ({label}): {state}, "
                                 f"margin {amp['value'] - amps:+.3f} A{said}")
    lines += _mate_lines(rec)
    lines.append("")
    lines.append(f"{counts['measured']} wire(s) measured, {counts['not']} NOT MEASURED"
                 + (f", {counts['impossible']} with an impossible stated route" if counts["impossible"] else "")
                 + ".")
    return "\n".join(lines)


def _mate_lines(rec: Record) -> list[str]:
    """Each mate's pin pairs and the wire on each side, and the connector ends no mate covers."""
    lines = []
    wired: dict[str, str] = {}
    for w in rec.wires.values():
        for end in ("from", "to"):
            wired[w[end]] = w["id"]
    mated: set[str] = set()
    for m in rec.mates.values():
        mated.update((m["a"], m["b"]))
        a, b = rec.components.get(m["a"]), rec.components.get(m["b"])
        if a is None or b is None:
            gone = [n for n, c in ((m["a"], a), (m["b"], b)) if c is None]
            lines.append(f"Mate {m['id']}: {m['a']} with {m['b']}: NOT MEASURED, "
                         f"{' and '.join(gone)} is no component here")
            continue
        if m["pins"]:
            pairs = list(m["pins"].items())
            alone = []
        else:
            pairs = [(p, p) for p in a["pins"] if p in b["pins"]]
            alone = [(m["a"], m["b"], [p for p in a["pins"] if p not in b["pins"]]),
                     (m["b"], m["a"], [p for p in b["pins"] if p not in a["pins"]])]
        lines.append(f"Mate {m['id']}: {m['a']} with {m['b']} ({len(pairs)} pin pair"
                     f"{'' if len(pairs) == 1 else 's'}"
                     f"{'' if m['pins'] else ', paired by the same pin name'})")
        for pa, pb in pairs:
            wa, wb = wired.get(f"{m['a']}.{pa}"), wired.get(f"{m['b']}.{pb}")
            lines.append(f"    {m['a']}.{pa} - {m['b']}.{pb}: "
                         + (f"wired both sides ({wa}, {wb})" if wa and wb else
                            f"wire {wa} on {m['a']} only: nothing wired to {m['b']}.{pb}" if wa else
                            f"wire {wb} on {m['b']} only: nothing wired to {m['a']}.{pa}" if wb else
                            "no wire on either side"))
        for c, other, pins in alone:
            if pins:
                lines.append(f"    pins of {c} with no same-named pin on {other}: {', '.join(pins)}")
    unmated = sorted({ref for ref in wired if split_pin(ref)[0] in rec.components
                      and rec.components[split_pin(ref)[0]]["kind"] == "connector"
                      and split_pin(ref)[0] not in mated})
    if unmated:
        lines.append("Wire ends on a connector that is in no mate: " + ", ".join(unmated))
    return lines


# ── seated on a body (`integrate`) ──────────────────────────────────────────

def seat_results(rec: Record, scene) -> tuple[list, list[str]]:
    """The seated check: `(results, unseated)`. *scene* is `integrate_checks.Scene`.

    A component with a `seat` must name a body or part the assembly has, and its `at`
    (a point) must lie on or in that body, and its `box` touch or enter it, within the
    seat's `tol_mm` (default `SEAT_TOL_MM`). A seat that cannot be read against the
    assembly is NOT MEASURED, with what the assembly has. A component with no seat is
    only listed. Nothing here refuses."""
    results, unseated = [], []
    for c in rec.components.values():
        seat = c["seat"]
        if not seat:
            unseated.append(c["id"])
            continue
        rid = f"seated:{c['id']}"
        says = f"{c['id']} is mounted on {seat['body'] or '(no body named)'}"
        if not seat["body"]:
            results.append(integrate_checks._nm("its seat names no `body`", rid, "seated", says))
            continue
        bodies = scene.resolve(seat["body"])
        if bodies is None:
            results.append(integrate_checks._nm(
                f"seat body {seat['body']!r} is no body or part here ({scene.have()})", rid, "seated", says))
            continue
        if seat["at"] is None and seat["box"] is None:
            results.append(integrate_checks._nm(
                "the seat states no `at` (a point) and no `box`, so there is nothing to place on the "
                "body", rid, "seated", says))
            continue
        tol = seat["tol_mm"] if seat["tol_mm"] is not None else SEAT_TOL_MM
        try:
            results.append(_seat_one(rid, says, seat, bodies, tol, scene))
        except integrate_checks.MeasureError as exc:
            results.append(integrate_checks._nm(f"the kernel could not measure it: {exc}", rid,
                                                "seated", says))
    return results, unseated


def _seat_one(rid, says, seat, bodies, tol, scene):
    bits, bad = [], []
    numbers = {"tol_mm": tol}
    if seat["at"] is not None:
        best = None
        for body in bodies:
            answer = scene.ask("distance", a=list(seat["at"]), b=body)
            d = 0.0 if answer.get("relation") in ("inside", "touching", "overlapping") \
                else float(answer.get("distance_mm", 0.0))
            if best is None or d < best[0]:
                best = (d, body, answer.get("relation"))
        numbers["point_distance_mm"] = best[0]
        if best[0] <= tol + 1e-9:
            bits.append(f"origin {seat['at']} is {'inside' if best[2] == 'inside' else 'on'} "
                        f"{best[1]} (within {tol:g} mm)")
        else:
            bad.append(f"origin {seat['at']} is {best[0]:.3f} mm from {best[1]}, over the {tol:g} mm allowed")
    if seat["box"] is not None:
        best = None
        for body in bodies:
            answer = scene.ask("box_contact", body=body, box_mm=list(seat["box"]))
            d = float(answer.get("distance_mm", 0.0))
            if best is None or d < best[0] or (d == best[0] and answer.get("overlap_mm3", 0) > best[1].get("overlap_mm3", 0)):
                best = (d, answer, body)
        d, answer, body = best
        numbers["box_distance_mm"] = d
        numbers["box_inside_fraction"] = answer.get("inside_fraction")
        if d <= tol + 1e-9:
            frac = float(answer.get("inside_fraction") or 0)
            bits.append(f"box touches {body}" + (f" and {frac * 100:.1f}% of it is inside" if frac > 0 else "")
                        + f" (within {tol:g} mm)")
        else:
            bad.append(f"box is {d:.3f} mm from {body}, over the {tol:g} mm allowed")
    if bad:
        return integrate_checks.Result(rid, "seated", integrate_checks.FAIL, says, "; ".join(bad), numbers=numbers)
    return integrate_checks.Result(rid, "seated", integrate_checks.PASS, says, "; ".join(bits), numbers=numbers)


# ── the bill of materials, electrical section ───────────────────────────────

@dataclass
class BomLine:
    id: str
    count: int
    kind: str
    part: str                 # library id or ''
    revision: str
    mass_each_g: float | None
    mass_source: str
    ratings: list
    seat: str
    gaps: list = field(default_factory=list)
    counted_as: str = ""      # the mechanical line that counts this component's mass, if it has a body
    counted: int = 0          # how many of `count` that line counts; the rest are counted here
    seat_hint: str = ""       # what the body it sits on weighs in the mechanical tables, when it names none

    @property
    def mass_total_g(self):
        return None if self.mass_each_g is None else round(self.mass_each_g * self.count, 4)

    @property
    def here(self):
        """How many units no mechanical line counts."""
        return self.count - self.counted


def _library_mass(entry):
    params = (entry or {}).get("params") or {}
    for key, word in (("mass_typ", "typical"), ("mass_max", "maximum")):
        p = params.get(key)
        if isinstance(p, dict) and _is_num(p.get("value")) and p.get("unit", "g") == "g":
            return float(p["value"]), f"library {entry.get('id')} {key} ({word}; {p.get('status', '')}; " \
                                      f"{', '.join(p.get('source') or [])})"
    return None, ""


def bom_lines(rec: Record, lookup, bodies: dict | None = None) -> list[BomLine]:
    """The electrical components as bill-of-materials lines. *lookup*: library id -> entry or None.

    *bodies* (`bom.counted_bodies`) maps the name of a body (or part) of the built assembly
    to `{"line": the mechanical line that counts it, "mass_g": its mass each or None,
    "kind", "body", "members": the bodies that line counts}`, or `{"several": bodies}` for
    a part of more than one. A component that names its `body` is that body: its mass is
    counted THERE, once, so the line here keeps its ratings and is left out of this
    section's total. Every unit the mechanical lines do NOT count stays here and the
    component says why: no such body, a part of several, a body that is not a bought one
    or has no mass, a body another component is counted in, more units than bodies."""
    out = []
    for c in rec.components.values():
        entry = lookup(c["part"]) if c["part"] else None
        gaps: list[str] = []
        revision = (entry or {}).get("revision") or ""
        if c["part"] and entry is None:
            gaps.append(f"library part {c['part']!r} was not found: none of its numbers can be sourced")
        mass, source = None, "MISSING"
        q = c["mass"]
        if q is not None and q["value"] is not None:
            mass = q["value"]
            source = f"stated: {q['source'] or 'no source named'}" + (f" ({q['ref']})" if q["ref"] else "")
            if untrusted(q):
                gaps.append(f"mass: {untrusted(q)}")
        else:
            lib, why = _library_mass(entry)
            if lib is not None:
                mass, source = lib, why
            else:
                gaps.append("no mass: none stated, and "
                            + (f"library entry {c['part']} states none" if entry
                               else "no library part is named"))
        ratings = [f"{name} = {_fmt(r)}" for name, r in c["ratings"].items()]
        for name, r in c["ratings"].items():
            if untrusted(r):
                gaps.append(f"rating {name}: {untrusted(r)}")
        seat = c["seat"]
        out.append(BomLine(c["id"], c["count"], c["kind"], c["part"], revision, mass, source, ratings,
                           (f"on {seat['body']}" if seat and seat["body"] else "not seated"), gaps))
        if not seat:
            out[-1].gaps.append("not seated on any body")
        elif bodies is not None and mass is None and not c.get("body") and seat["body"] in bodies:
            there = bodies[seat["body"]]
            if "several" not in there and there.get("mass_g") is not None:
                out[-1].seat_hint = (f"the body {seat['body']} it sits on is counted in the tables "
                                     f"below at {there['mass_g']:g} g; name it as `body` to count it "
                                     f"as this component")
    if bodies is not None:
        _count_in_bodies(out, {cid: c.get("body") for cid, c in rec.components.items()}, bodies)
    return out


def _count_in_bodies(lines: list[BomLine], named: dict, bodies: dict) -> None:
    """Take out of the electrical total the units a mechanical line counts: first the body
    each component names, then, for a component of several, the other bodies of that line
    nobody else claimed. A body is claimed once."""
    claimed: dict[str, str] = {}
    first = []
    for x in lines:
        name = named.get(x.id)
        if not name:
            continue
        there = bodies.get(name)
        if there is None:
            x.gaps.append(f"body {name!r} is not in this assembly, so its mass is counted here")
            continue
        if "several" in there:
            x.gaps.append(f"body {name!r} is a part of {len(there['several'])} bodies "
                          f"({', '.join(there['several'])}), not one body, so its mass is counted "
                          f"here: name the one body that is this component")
            continue
        body, kind = there.get("body") or name, there.get("kind") or "bought"
        if kind == "reference":
            x.gaps.append(f"body {name!r} is a reference, which is in no total, so this mass is "
                          f"counted here")
        elif kind not in ("bought", "hardware"):
            x.gaps.append(f"body {name!r} is {kind}, not bought: this mass is counted here, and "
                          f"the body's own in its line above")
        elif x.mass_each_g is not None and there.get("mass_g") is None:
            x.gaps.append(f"body {name!r} has no mass in the tables above, so this one is "
                          f"counted here")
        elif body in claimed:
            x.gaps.append(f"body {name!r} is already counted for component {claimed[body]}, so "
                          f"this one is counted here")
        else:
            claimed[body] = x.id
            x.counted_as, x.counted = there["line"], 1
            first.append((x, there, name))
            mass, was = x.mass_each_g, there.get("mass_g")
            if mass is not None and was is not None and abs(mass - was) > 0.01 * max(mass, was):
                x.gaps.append(f"mass {mass:g} g stated here, {was:g} g for the body "
                              f"{name}: the body's is the one counted")
    for x, there, name in first:
        if "members" not in there:               # nothing says how many the line counts
            x.counted = x.count
            continue
        for member in there["members"]:
            if x.counted < x.count and member not in claimed:
                claimed[member] = x.id
                x.counted += 1
        if x.here:
            x.gaps.append(f"{x.count} here and {x.counted} counted in {x.counted_as}: the other "
                          f"{x.here} are counted here")


def bom_totals(lines: list[BomLine]) -> tuple[float, list[str]]:
    """(the mass of what has one, the ids with none): the total is a LOWER BOUND when any is missing."""
    own = [x for x in lines if x.here]
    total = sum(x.mass_each_g * x.here for x in own if x.mass_each_g is not None)
    return round(total, 4), [x.id for x in own if x.mass_each_g is None]


def _where_from(x: BomLine) -> str:
    """The "where the mass came from" cell: the source, or the line above that counts it."""
    if not x.counted_as:
        return x.mass_source
    if not x.here:
        return "counted in " + x.counted_as
    return f"{x.counted} of {x.count} counted in {x.counted_as}; the other {x.here}: {x.mass_source}"


def bom_md(lines: list[BomLine]) -> list[str]:
    if not lines:
        return ["", "## Electrical components", "", "None recorded (`electrical.json`)."]
    total, missing = bom_totals(lines)
    out = ["", "## Electrical components", "",
           ("Total mass of these " + (f"{total:.2f} g" if not missing else
            f"INCOMPLETE: at least {total:.2f} g (a lower bound: no mass for {', '.join(missing)})"))
           + ". NOT added to the tables above. A component that names its `body` is counted "
           "once, there, and is left out of this total; the rest have no body in the assembly.", "",
           "| count | id | kind | library part | revision | mass each g | mass total g | where the mass "
           "came from | seat | ratings and sources |", "|---|---|---|---|---|---|---|---|---|---|"]
    for x in lines:
        out.append(f"| {x.count} | {x.id} | {x.kind} | {x.part or '-'} | {_c(x.revision) or '-'} "
                   f"| {'MISSING' if x.mass_each_g is None else f'{x.mass_each_g:.2f}'} "
                   f"| {'MISSING' if x.mass_total_g is None else f'{x.mass_total_g:.2f}'} "
                   f"| {_c(_where_from(x))} "
                   f"| {x.seat} | {_c('; '.join(x.ratings)) or '-'} |")
    gaps = [f"- {x.id}: {g}" for x in lines for g in x.gaps]
    if gaps:
        out += ["", "Electrical gaps:"] + gaps
    return out


def _c(text) -> str:
    return " ".join(str(text or "").split()).replace("|", "\\|")


def bom_csv_rows(lines: list[BomLine]) -> list[list]:
    """Rows in `bom.CSV_COLUMNS`' order (kind `electrical`), then the electrical total."""
    rows = []
    for x in lines:
        rows.append([x.count, x.id, x.id, "", "", "electrical:" + x.kind, x.part,
                     x.revision, "", "", "MISSING" if x.mass_each_g is None else round(x.mass_each_g, 4),
                     "MISSING" if x.mass_total_g is None else x.mass_total_g,
                     _where_from(x),
                     "; ".join(x.ratings + x.gaps + [x.seat]), "bought"])
    if lines:
        total, missing = bom_totals(lines)
        rows.append(["TOTAL electrical", "", "", "", "", "", "", "", "", "", "", total,
                     "COMPLETE" if not missing else "INCOMPLETE (a lower bound: " + ", ".join(missing) + ")", "", ""])
    return rows
