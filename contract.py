"""
contract.py — the shared CONTRACT of an agent tree (VISION_AGENT_TREE.md).

Leads that build the sections of one big design in parallel do not talk to each
other. They build against ONE small structured object the root writes, and a
decision that matters ends up in it instead of being buried in a conversation:

    sections     the parts of the design. Each has an ENVELOPE (a box in mm the
                 section may occupy), the BODIES it will make (names, so the
                 harness can tell whose body is whose), optionally a token
                 budget, and a one-line brief.
    interfaces   what joins sections: a bolt pattern, a seat, an axis, a
                 position. Each has exactly ONE OWNER (a section, or the root),
                 the sections that USE it, and a `spec` of numbers.
    requests     change REQUESTS. Anyone can ask; only the interface's owner (or
                 the root) can accept. Until then a request is HELD, and the
                 spec is unchanged.
    recheck      sections that must look at their work again, with why: an
                 accepted change marks the owner and every user of the
                 interface; an integration failure marks the sections involved.

Pure functions and one thread-safe class: no model, no CAD, no pipeline. The
tree (`agent_tree.py`) delivers the messages; this module only decides who is
allowed to change what, and keeps the record. `from_data` is a whitelist that
never raises and returns the problems it found, in words and numbers, the way
`board.normalize` does.

Not here: how an interface is MEASURED. A spec is numbers the leads read and
build to; whether the built parts then meet them is `agent_tree.integrate`'s
question, answered by the kernel's `interference` and the bodies' boxes.
"""

from __future__ import annotations

import copy
import threading

ROOT = "root"

MAX_SECTIONS = 12
MAX_INTERFACES = 24
MAX_REQUESTS = 60
NAME_CHARS = 40
TEXT_CHARS = 300

#: Overlap smaller than this (mm on every axis) between two envelopes is
#: contact, not a contradiction.
ENVELOPE_SLACK_MM = 1e-6


def _name(value) -> str:
    text = " ".join(str(value or "").split())
    return text[:NAME_CHARS]


def _text(value) -> str:
    return " ".join(str(value or "").split())[:TEXT_CHARS]


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if value == value and abs(value) != float("inf") else None


def _box(value):
    """`{"min": [x,y,z], "max": [x,y,z]}` as two float lists, or None."""
    if not isinstance(value, dict):
        return None
    lo, hi = value.get("min"), value.get("max")
    if not (isinstance(lo, (list, tuple)) and isinstance(hi, (list, tuple))
            and len(lo) == 3 and len(hi) == 3):
        return None
    lo, hi = [_num(v) for v in lo], [_num(v) for v in hi]
    if None in lo or None in hi:
        return None
    return {"min": lo, "max": hi}


def box_overlap(a: dict, b: dict) -> list[float]:
    """Per-axis overlap (mm) of two boxes; a non-positive entry means they do
    not overlap on that axis."""
    return [min(a["max"][i], b["max"][i]) - max(a["min"][i], b["min"][i])
            for i in range(3)]


def box_overflow(inner: dict, outer: dict) -> list[str]:
    """How *inner* leaves *outer*, per axis and side, in mm. [] when inside."""
    out = []
    for i, axis in enumerate("xyz"):
        low = outer["min"][i] - inner["min"][i]
        high = inner["max"][i] - outer["max"][i]
        if low > 1e-6:
            out.append(f"{low:.3f} mm below {axis}={outer['min'][i]:g}")
        if high > 1e-6:
            out.append(f"{high:.3f} mm above {axis}={outer['max'][i]:g}")
    return out


def _empty_section() -> dict:
    return {"brief": "", "envelope": None, "bodies": [], "tokens": None, "overlaps_ok": []}


class Contract:
    """The contract. Build with `from_data` (all or nothing, for an agent tree)
    or `restore` (tolerant, for a project's file); every method is thread-safe."""

    def __init__(self):
        self.lock = threading.RLock()
        self.version = 1
        self.goal = ""
        self.sections: dict[str, dict] = {}
        self.interfaces: dict[str, dict] = {}
        self.requests: list[dict] = []
        #: section -> the reasons it must look again.
        self.recheck: dict[str, list[str]] = {}
        #: The caps on what one contract holds (an agent tree's, by default; a
        #: project's file raises them, `project_contract.py`).
        self.max_sections = MAX_SECTIONS
        self.max_interfaces = MAX_INTERFACES
        self.max_requests = MAX_REQUESTS

    # ── building it ─────────────────────────────────────────────────────────

    @classmethod
    def from_data(cls, data) -> tuple["Contract | None", list[str]]:
        """`(contract, problems)`. `contract` is None when there are problems:
        a contract is all-or-nothing, so a half-valid one never reaches a lead."""
        problems: list[str] = []
        if not isinstance(data, dict):
            return None, ["the contract must be an object with `sections`."]
        c = cls()
        c.goal = _text(data.get("goal"))
        raw = data.get("sections")
        if not isinstance(raw, list) or not raw:
            return None, ["`sections` must be a non-empty list."]
        if len(raw) > MAX_SECTIONS:
            problems.append(f"at most {MAX_SECTIONS} sections (got {len(raw)}); "
                            f"a section that is not a real interface away from "
                            f"its neighbour belongs in the same section.")
        for item in raw[:MAX_SECTIONS]:
            item = item if isinstance(item, dict) else {}
            name = _name(item.get("name"))
            if not name or name == ROOT:
                problems.append(f"a section needs a `name` (not '{ROOT}').")
                continue
            if name in c.sections:
                problems.append(f"section '{name}' is listed twice.")
                continue
            env = _box(item.get("envelope"))
            if item.get("envelope") is not None and env is None:
                problems.append(f"section '{name}': `envelope` must be "
                                f"{{min:[x,y,z], max:[x,y,z]}} in mm.")
            elif env is not None and any(env["max"][i] <= env["min"][i]
                                         for i in range(3)):
                problems.append(f"section '{name}': envelope has no volume "
                                f"(min {env['min']}, max {env['max']}).")
            bodies = [_name(b) for b in item.get("bodies") or []
                      if _name(b)] if isinstance(item.get("bodies"), list) else []
            tokens = _num((item.get("budget") or {}).get("tokens")) \
                if isinstance(item.get("budget"), dict) else None
            c.sections[name] = {
                "brief": _text(item.get("brief")), "envelope": env,
                "bodies": bodies,
                "tokens": int(tokens) if tokens and tokens > 0 else None,
                "overlaps_ok": [_name(o) for o in item.get("overlaps_ok") or []]
                if isinstance(item.get("overlaps_ok"), list) else []}
        owned: dict[str, str] = {}
        for name, sec in c.sections.items():
            for b in sec["bodies"]:
                if b in owned:
                    problems.append(f"body '{b}' is claimed by sections "
                                    f"'{owned[b]}' and '{name}'.")
                owned[b] = name
        raw_if = data.get("interfaces") or []
        if not isinstance(raw_if, list):
            problems.append("`interfaces` must be a list.")
            raw_if = []
        if len(raw_if) > MAX_INTERFACES:
            problems.append(f"at most {MAX_INTERFACES} interfaces.")
        for item in raw_if[:MAX_INTERFACES]:
            item = item if isinstance(item, dict) else {}
            iid, owner = _name(item.get("id")), _name(item.get("owner"))
            if not iid:
                problems.append("an interface needs an `id`.")
                continue
            if iid in c.interfaces:
                problems.append(f"interface '{iid}' is listed twice.")
                continue
            if owner != ROOT and owner not in c.sections:
                problems.append(f"interface '{iid}': its owner '{owner}' is "
                                f"not a section (or '{ROOT}'). Every interface "
                                f"has exactly one owner.")
                continue
            users = [_name(u) for u in item.get("users") or []] \
                if isinstance(item.get("users"), list) else []
            bad = [u for u in users if u not in c.sections]
            if bad:
                problems.append(f"interface '{iid}': users {bad} are not sections.")
            spec = item.get("spec")
            c.interfaces[iid] = {
                "owner": owner, "kind": _name(item.get("kind")),
                "says": _text(item.get("says")),
                "users": [u for u in users if u in c.sections and u != owner],
                "spec": copy.deepcopy(spec) if isinstance(spec, dict) else {}}
        problems += c.envelope_problems()
        return (None, problems) if problems else (c, [])

    # ── the same record, read tolerantly and grown a piece at a time ────────
    #
    # `from_data` is all-or-nothing, as a tree's contract must be: a half-valid
    # one never reaches a lead. A PROJECT's contract is a file people and agents
    # edit and several processes write, and it informs rather than refuses
    # (`project_contract.py`): `restore` keeps every piece it can read and says
    # what it dropped, and the methods below add one piece with the same
    # normalisation `from_data` applies.

    @classmethod
    def restore(cls, data, *, max_sections=None, max_interfaces=None,
                max_requests=None) -> tuple["Contract", list[str]]:
        """`(contract, notes)` from `as_dict()`'s own shape, whatever state it is
        in: never raises. A piece that cannot be read is dropped and named."""
        c = cls()
        if max_sections:
            c.max_sections = max_sections
        if max_interfaces:
            c.max_interfaces = max_interfaces
        if max_requests:
            c.max_requests = max_requests
        notes: list[str] = []
        if not isinstance(data, dict):
            return c, ["the contract file is not an object, so it was read as empty"]
        version = _num(data.get("version"))
        c.version = int(version) if version and version >= 1 else 1
        c.goal = _text(data.get("goal"))
        raw = data.get("sections")
        items = (raw.items() if isinstance(raw, dict)
                 else [(i.get("name"), i) for i in raw if isinstance(i, dict)]
                 if isinstance(raw, list) else [])
        for name, item in items:
            name = _name(name)
            item = item if isinstance(item, dict) else {}
            if not name or name == ROOT:
                notes.append(f"a section with the name {name!r} was dropped")
                continue
            box = _box(item.get("envelope"))
            if item.get("envelope") is not None and box is None:
                notes.append(f"the envelope of '{name}' is not {{min:[x,y,z], max:[x,y,z]}}: ignored")
            c.sections[name] = {
                "brief": _text(item.get("brief")), "envelope": box,
                "bodies": [_name(b) for b in item.get("bodies") or [] if _name(b)]
                if isinstance(item.get("bodies"), list) else [],
                "tokens": None,
                "overlaps_ok": [_name(o) for o in item.get("overlaps_ok") or []]
                if isinstance(item.get("overlaps_ok"), list) else []}
        raw = data.get("interfaces")
        items = (raw.items() if isinstance(raw, dict)
                 else [(i.get("id"), i) for i in raw if isinstance(i, dict)]
                 if isinstance(raw, list) else [])
        for iid, item in items:
            iid = _name(iid)
            item = item if isinstance(item, dict) else {}
            if not iid:
                notes.append("an interface with no id was dropped")
                continue
            owner = _name(item.get("owner")) or ROOT
            if not _name(item.get("owner")):
                notes.append(f"interface '{iid}' had no owner: the root owns it")
            for who in (owner, *[_name(u) for u in item.get("users") or []
                                 if isinstance(item.get("users"), list)]):
                if who and who != ROOT and who not in c.sections:
                    c.sections[who] = _empty_section()
            users = [_name(u) for u in item.get("users") or [] if _name(u)] \
                if isinstance(item.get("users"), list) else []
            spec = item.get("spec")
            c.interfaces[iid] = {
                "owner": owner, "kind": _name(item.get("kind")),
                "says": _text(item.get("says")),
                "users": [u for u in dict.fromkeys(users) if u != owner],
                "spec": copy.deepcopy(spec) if isinstance(spec, dict) else {}}
        raw = data.get("requests")
        for item in raw if isinstance(raw, list) else []:
            if not (isinstance(item, dict) and item.get("interface") in c.interfaces
                    and isinstance(item.get("change"), dict)
                    and item.get("status") in ("held", "accepted", "rejected")):
                notes.append(f"a change request that names no interface here or is malformed "
                             f"({str(item.get('id') or '?')[:20]}) was dropped")
                continue
            by = _name(item.get("by")) or ROOT
            if by != ROOT and by not in c.sections:
                c.sections[by] = _empty_section()
            c.requests.append({
                "id": _name(item.get("id")) or f"r{len(c.requests) + 1}",
                "interface": item["interface"], "by": by,
                "change": copy.deepcopy(item["change"]), "why": _text(item.get("why")),
                "status": item["status"], "decided_by": _name(item.get("decided_by")),
                "reason": _text(item.get("reason")),
                "marked": [_name(m) for m in item.get("marked") or []]
                if isinstance(item.get("marked"), list) else []})
        raw = data.get("recheck")
        for name, why in (raw.items() if isinstance(raw, dict) else []):
            name = _name(name)
            if name and isinstance(why, list):
                if name != ROOT and name not in c.sections:
                    c.sections[name] = _empty_section()
                c.recheck[name] = [_text(w) for w in why if _text(w)]
        return c, notes

    def ensure_section(self, name: str) -> bool:
        """Make *name* a section if it is not one (a part named by an owner, a
        user or a requester before anyone declared it). True when it was made."""
        with self.lock:
            name = _name(name)
            if not name or name == ROOT or name in self.sections:
                return False
            self.sections[name] = _empty_section()
            return True

    def set_envelope(self, section: str, box) -> str:
        """Give *section* an envelope (`None` clears it). '' when done, else why
        not. The section is made if it is new."""
        with self.lock:
            name = _name(section)
            if not name or name == ROOT:
                return f"'{section}' is not a part name."
            if box is not None:
                box = _box(box)
                if box is None:
                    return "`box` must be {min:[x,y,z], max:[x,y,z]} in mm."
                if any(box["max"][i] <= box["min"][i] for i in range(3)):
                    return f"the box has no volume (min {box['min']}, max {box['max']})."
            self.ensure_section(name)
            self.sections[name]["envelope"] = box
            return ""

    def declare_interface(self, iid: str, owner: str, kind: str = "", says: str = "",
                          users=None, spec=None):
        """`(interface, problem)`. A new interface with ONE owner (a part name,
        or the root) and its users, made with the same normalisation as
        `from_data`. One that exists is not changed here: changing a spec is a
        request, so the owner's rules apply."""
        with self.lock:
            iid, owner = _name(iid), _name(owner)
            if not iid:
                return None, "an interface needs an `id`."
            if iid in self.interfaces:
                held = self.interfaces[iid]
                return None, (f"interface '{iid}' already exists (owner {held['owner']}): "
                              f"change its spec with a request, which its owner accepts.")
            if not owner:
                return None, (f"interface '{iid}' needs an `owner`: the part or assembly that "
                              f"answers for it, or '{ROOT}'.")
            if len(self.interfaces) >= self.max_interfaces:
                return None, f"this contract holds {self.max_interfaces} interfaces."
            users = [_name(u) for u in (users if isinstance(users, list) else [])
                     if _name(u)]
            for who in (owner, *users):
                self.ensure_section(who)
            self.interfaces[iid] = {
                "owner": owner, "kind": _name(kind), "says": _text(says),
                "users": [u for u in dict.fromkeys(users) if u != owner],
                "spec": copy.deepcopy(spec) if isinstance(spec, dict) else {}}
            self.version += 1
            return copy.deepcopy(self.interfaces[iid]), ""

    def envelope_problems(self) -> list[str]:
        """Two sections whose envelopes overlap contradict each other, unless
        one lists the other in `overlaps_ok`. Said with the overlap in mm."""
        out = []
        names = list(self.sections)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                ea, eb = self.sections[a]["envelope"], self.sections[b]["envelope"]
                if ea is None or eb is None:
                    continue
                if b in self.sections[a]["overlaps_ok"] \
                        or a in self.sections[b]["overlaps_ok"]:
                    continue
                o = box_overlap(ea, eb)
                if all(v > ENVELOPE_SLACK_MM for v in o):
                    out.append(f"envelopes of '{a}' and '{b}' overlap by "
                               f"{o[0]:.1f} x {o[1]:.1f} x {o[2]:.1f} mm; "
                               f"separate them or list `overlaps_ok`.")
        return out

    # ── reading it ──────────────────────────────────────────────────────────

    def owner_of_body(self, body: str) -> str | None:
        with self.lock:
            return next((n for n, s in self.sections.items() if body in s["bodies"]),
                        None)

    def section_tokens(self, section: str) -> int | None:
        with self.lock:
            return (self.sections.get(section) or {}).get("tokens")

    def as_dict(self) -> dict:
        with self.lock:
            return {"version": self.version, "goal": self.goal,
                    "sections": copy.deepcopy(self.sections),
                    "interfaces": copy.deepcopy(self.interfaces),
                    "requests": copy.deepcopy(self.requests),
                    "recheck": copy.deepcopy(self.recheck)}

    def held_for(self, who: str) -> list[dict]:
        """Held requests on interfaces *who* owns (a section, or the root)."""
        with self.lock:
            return [copy.deepcopy(r) for r in self.requests
                    if r["status"] == "held"
                    and self.interfaces[r["interface"]]["owner"] == who]

    def held(self) -> list[dict]:
        with self.lock:
            return [copy.deepcopy(r) for r in self.requests if r["status"] == "held"]

    def view(self, section: str | None = None) -> str:
        """The contract as a lead reads it: the whole of it for the root, a
        slice for a section (its own envelope, the interfaces it owns or uses,
        the neighbours' envelopes, what is held for it, why it must recheck)."""
        with self.lock:
            lines = [f"CONTRACT v{self.version}" + (f": {self.goal}" if self.goal else "")]

            def env(e):
                return (f"[{e['min'][0]:g},{e['min'][1]:g},{e['min'][2]:g}] to "
                        f"[{e['max'][0]:g},{e['max'][1]:g},{e['max'][2]:g}] mm"
                        if e else "no envelope")

            for name, s in self.sections.items():
                mine = name == section
                lines.append(
                    f"{'> ' if mine else '- '}section {name}"
                    f"{' (YOURS)' if mine else ''}: {env(s['envelope'])}"
                    + (f"; bodies {', '.join(s['bodies'])}" if s["bodies"] else "")
                    + (f"; {s['brief']}" if s["brief"] else ""))
            for iid, i in self.interfaces.items():
                involved = section is None or section in (i["owner"], *i["users"])
                if not involved:
                    continue
                lines.append(
                    f"- interface {iid} ({i['kind'] or 'unspecified'}), owner "
                    f"{i['owner']}, used by {', '.join(i['users']) or 'nobody yet'}: "
                    f"{i['says'] + ' ' if i['says'] else ''}spec {i['spec']}")
            for r in self.requests:
                if r["status"] != "held":
                    continue
                if section is None or self.interfaces[r["interface"]]["owner"] == section \
                        or r["by"] == section:
                    lines.append(f"- HELD request {r['id']} on {r['interface']} by "
                                 f"{r['by']}: {r['change']} ({r['why']})")
            for why in self.recheck.get(section or "", []):
                lines.append(f"- RECHECK: {why}")
            if section is None:
                for s, reasons in self.recheck.items():
                    lines.append(f"- section {s} must recheck: {'; '.join(reasons)}")
            return "\n".join(lines)

    # ── changing it ─────────────────────────────────────────────────────────

    def request_change(self, interface: str, by: str, change, why: str = ""):
        """`(request, problem)`. A request by the interface's owner, or by the
        root, is accepted at once; anyone else's is HELD for the owner and the
        spec is not touched. *change* is a dict merged into the spec (a null
        value removes a key)."""
        with self.lock:
            i = self.interfaces.get(interface)
            if i is None:
                return None, (f"there is no interface '{interface}' "
                              f"(interfaces: {', '.join(self.interfaces) or 'none'}).")
            if not isinstance(change, dict) or not change:
                return None, "`change` must be an object: the spec keys to set."
            if by != ROOT and by not in self.sections:
                return None, f"'{by}' is not a section."
            if len(self.requests) >= self.max_requests:
                return None, f"this contract has had {self.max_requests} requests."
            req = {"id": f"r{len(self.requests) + 1}", "interface": interface,
                   "by": by, "change": copy.deepcopy(change), "why": _text(why),
                   "status": "held", "decided_by": "", "reason": "",
                   "marked": []}
            self.requests.append(req)
            if by in (i["owner"], ROOT):
                self._accept(req, by, "the owner changed its own interface")
            return copy.deepcopy(req), ""

    def decide(self, request: str, by: str, accept: bool, reason: str = ""):
        """`(request, problem)`. Only the interface's owner, or the root, may
        decide; anyone else is told who can."""
        with self.lock:
            req = next((r for r in self.requests if r["id"] == request), None)
            if req is None:
                return None, f"there is no request '{request}'."
            owner = self.interfaces[req["interface"]]["owner"]
            if by not in (owner, ROOT):
                return None, (f"only the owner of '{req['interface']}' ({owner}) "
                              f"or the root can decide request {request}; you "
                              f"are '{by}'.")
            if req["status"] != "held":
                return None, f"request {request} is already {req['status']}."
            if accept:
                self._accept(req, by, _text(reason))
            else:
                req["status"], req["decided_by"] = "rejected", by
                req["reason"] = _text(reason) or "no reason given"
            return copy.deepcopy(req), ""

    def _accept(self, req: dict, by: str, reason: str) -> None:
        i = self.interfaces[req["interface"]]
        for key, value in req["change"].items():
            if value is None:
                i["spec"].pop(key, None)
            else:
                i["spec"][key] = copy.deepcopy(value)
        self.version += 1
        req["status"], req["decided_by"], req["reason"] = "accepted", by, reason
        marked = []
        for s in [i["owner"], *i["users"], req["by"]]:
            if s in self.sections and s not in marked:
                self.recheck.setdefault(s, []).append(
                    f"interface '{req['interface']}' changed by request "
                    f"{req['id']} (contract v{self.version}): {req['change']}")
                marked.append(s)
        req["marked"] = marked

    def mark_recheck(self, section: str, why: str) -> None:
        with self.lock:
            if section in self.sections:
                self.recheck.setdefault(section, []).append(_text(why))

    def acknowledge(self, section: str) -> int:
        """The section has looked again; returns how many reasons it cleared."""
        with self.lock:
            return len(self.recheck.pop(section, []))

    def needs_recheck(self, section: str) -> bool:
        with self.lock:
            return bool(self.recheck.get(section))
