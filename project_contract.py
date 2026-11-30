"""The project's CONTRACT as a file: `interfaces.json` (ENGINEERING_MCP.md sections 4, 6).

`contract.py` decides who may change what between the parts of one design: an
interface has ONE owner, anyone may ask for a change, only its owner (or the
root) accepts, an accepted change marks the owner and every user to look again.
It held that in memory for an agent tree. A project is worked on by several
agents that share only the FOLDER (separate server processes, separate kernels),
so the same record lives in `interfaces.json` in the project root, a plain text
file the client can also read and edit with its own tools:

    {"format": 1, "version": 3, "goal": "...",
     "sections":   {"shoulder": {"envelope": {"min": [0,0,0], "max": [80,60,90]}, ...}},
     "interfaces": {"shoulder.servo": {"owner": "shoulder", "kind": "fit",
                    "users": ["arm"], "says": "...", "spec": {...}}},
     "requests":   [{"id": "r1", "interface": "shoulder.servo", "by": "arm",
                    "change": {"max_clearance_mm": 0.3}, "status": "held", ...}],
     "recheck":    {"arm": ["interface 'shoulder.servo' changed by request r1 ..."]}}

A section is a PART's name (a design's name, `shoulder`, or the name it is placed
under in an assembly); its envelope is a box in mm in the ASSEMBLY's frame that
`integrate` holds it to.

WRITES ARE SAFE ACROSS PROCESSES. Every change is one `transact`: take an
exclusive lock on `build/interfaces.lock` (`fcntl.flock`, released by the system
if the holder dies), READ the file as it is NOW, apply the change to it, write it
back atomically (a temporary file, then a rename), release. So two agents in two
server processes that change the contract at once are applied one after the
other, each on the other's result, and neither is lost. A reader never sees half
a file. A file that is not valid JSON is never overwritten: the answer says where
it is broken and nothing is written.

THE HARNESS INFORMS. A name that is no design in the project (an owner, a user, a
requester) is accepted and flagged; a request by a part that does not own the
interface is HELD with a sentence saying who can accept it; a request with no
`by` is recorded as `unnamed`. `by` is what the caller says it is: nothing
authenticates it, because the agents in one project are on one person's
machine and trust each other, so the rule is a protocol that stops a slip, not a
lock. Only a change that cannot be made at all (an unknown interface, a request
that is not there, a part that does not own it deciding) says so and changes
nothing.

No kernel, no model.
"""
from __future__ import annotations

import contextlib
import json
import time
from pathlib import Path

import project_files
from contract import ROOT, Contract

try:                                   # POSIX; the lock file is the same everywhere
    import fcntl
except ImportError:                    # pragma: no cover — Windows has no flock
    fcntl = None

FILE = "interfaces.json"
LOCK = "interfaces.lock"
FORMAT = 1
#: A project has more parts than an agent tree has sections.
MAX_SECTIONS, MAX_INTERFACES, MAX_REQUESTS = 200, 400, 1000
#: The longest a write waits for another process's write before saying so.
LOCK_SECONDS = 30.0
ACTIONS = ("list", "declare", "request", "accept", "reject", "acknowledge")
UNNAMED = "unnamed"


class ContractFileError(ValueError):
    """The contract file cannot be read or written, in words."""


def path(project: Path) -> Path:
    return Path(project) / FILE


@contextlib.contextmanager
def locked(project: Path, seconds: float = LOCK_SECONDS, lock: str = LOCK,
           file: str = FILE):
    """An exclusive lock on the project's contract, across processes. *lock*
    and *file* name another record kept the same way (`electrical.py` takes
    its own lock file, so the two never wait on each other)."""
    folder = project_files.build_dir(Path(project))
    folder.mkdir(parents=True, exist_ok=True)
    handle = open(folder / lock, "a+")
    try:
        if fcntl is not None:
            deadline = time.monotonic() + seconds
            while True:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise ContractFileError(
                            f"{file} is being written by another process and stayed locked for "
                            f"{seconds:g} s; try again") from None
                    time.sleep(0.02)
        yield
    finally:
        try:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def _read(project: Path) -> tuple[dict | None, str]:
    """(the file's data, '') or (None, why not). A missing file is ({}, '')."""
    target = path(project)
    if not target.exists():
        return {}, ""
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"{FILE} could not be read: {exc}"
    except ValueError as exc:
        return None, f"{FILE} is not valid JSON ({exc}); fix it by hand or delete it"
    if not isinstance(data, dict):
        return None, f"{FILE} is not a JSON object; fix it by hand or delete it"
    return data, ""


def load(project: Path) -> tuple[Contract, list[str], dict, str]:
    """`(contract, notes, extra, problem)`. *extra* is every top-level key of the
    file the contract does not own (kept when it is written back); *problem* is
    set, and the contract empty, when the file is unreadable."""
    data, why = _read(project)
    if data is None:
        empty = Contract()
        return empty, [], {}, why
    c, notes = Contract.restore(data, max_sections=MAX_SECTIONS,
                                max_interfaces=MAX_INTERFACES, max_requests=MAX_REQUESTS)
    own = {"format", "version", "goal", "sections", "interfaces", "requests", "recheck"}
    return c, notes, {k: v for k, v in data.items() if k not in own}, ""


def _write(project: Path, c: Contract, extra: dict) -> None:
    data = {"format": FORMAT, **extra, **c.as_dict()}
    project_files.write_atomic(path(project), json.dumps(data, indent=1) + "\n")


def transact(project: Path, change):
    """Run *change(contract)* on the file as it is now, under the lock, and
    write the result back if *change* returned `changed=True`.

    *change* returns `(result, changed)`. Returns `(result, notes)`, or raises
    `ContractFileError` for an unreadable file, an unwritable one or a lock that
    stayed taken."""
    with locked(project):
        c, notes, extra, problem = load(project)
        if problem:
            raise ContractFileError(problem + "; nothing was changed")
        result, changed = change(c)
        if changed:
            try:
                _write(project, c, extra)
            except OSError as exc:
                raise ContractFileError(f"{FILE} could not be written: {exc}") from None
        return result, notes


# ── what the project has ────────────────────────────────────────────────────

def design_names(project: Path) -> set[str]:
    """Every name a design answers to: its file's stem and its path."""
    names: set[str] = set()
    for ref in project_files.parts_listing(Path(project)):
        names.add(ref.stem)
        names.add(ref.rel)
    return names


def _flag(name: str, known: set[str]) -> str:
    return "" if (name == ROOT or name in known or name.lower() in {k.lower() for k in known}) \
        else " (no design of that name in this project yet)"


# ── reading it ──────────────────────────────────────────────────────────────

def _n(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def summary(project: Path) -> list[str]:
    """What `project` says of the contract: counts, the held requests and the
    parts that must look again. [] when there is no contract."""
    target = path(project)
    if not target.exists():
        return []
    c, notes, _, problem = load(project)
    if problem:
        return [f"Contract: {problem}."]
    held = [r for r in c.requests if r["status"] == "held"]
    envelopes = [n for n, s in c.sections.items() if s["envelope"]]
    recheck = sum(1 for v in c.recheck.values() if v)
    lines = [f"Contract ({FILE} v{c.version}): {_n(len(c.interfaces), 'interface')}, "
             f"{_n(len(envelopes), 'envelope')}, {_n(len(held), 'held request')}, "
             f"{_n(recheck, 'part')} to recheck."]
    for r in held:
        owner = c.interfaces[r["interface"]]["owner"]
        lines.append(f"  HELD {r['id']} on {r['interface']} by {r['by']}, for {owner}: {r['change']}")
    for who, reasons in c.recheck.items():
        if reasons:
            lines.append(f"  RECHECK {who}: {reasons[-1]}"
                         + (f" (+{len(reasons) - 1} more)" if len(reasons) > 1 else ""))
    return lines


def view(project: Path) -> tuple[str, bool]:
    """The whole contract as text (`contract` and `interfaces list`)."""
    c, notes, _, problem = load(project)
    if problem:
        return problem + ".", True
    known = design_names(project)
    lines = [f"Contract of the project ({FILE}, {'present' if path(project).exists() else 'not written yet'})."]
    if not (c.sections or c.interfaces or c.requests):
        lines.append("Nothing is declared yet. `interfaces declare` an interface (an id, its "
                     "owner, its users, a kind and a spec of numbers) and `envelope` a part's "
                     "allowed box.")
    for name, s in c.sections.items():
        env = s["envelope"]
        box = (f"envelope [{env['min'][0]:g},{env['min'][1]:g},{env['min'][2]:g}] to "
               f"[{env['max'][0]:g},{env['max'][1]:g},{env['max'][2]:g}] mm" if env else "no envelope")
        lines.append(f"- part {name}: {box}{_flag(name, known)}")
    for iid, i in c.interfaces.items():
        lines.append(f"- interface {iid} ({i['kind'] or 'no kind'}), owner {i['owner']}"
                     f"{_flag(i['owner'], known)}, used by {', '.join(i['users']) or 'nobody yet'}: "
                     f"{i['says'] + ' ' if i['says'] else ''}spec {json.dumps(i['spec'])}")
    for r in c.requests:
        if r["status"] == "held":
            owner = c.interfaces[r["interface"]]["owner"]
            lines.append(f"- HELD request {r['id']} on {r['interface']} by {r['by']}: "
                         f"{json.dumps(r['change'])} ({r['why'] or 'no reason given'}); "
                         f"{owner} (or {ROOT}) decides")
    decided = [r for r in c.requests if r["status"] != "held"]
    for r in decided[-5:]:
        lines.append(f"- {r['status']} {r['id']} on {r['interface']} by {r['by']}, decided by "
                     f"{r['decided_by']}: {json.dumps(r['change'])}")
    for who, reasons in c.recheck.items():
        for why in reasons:
            lines.append(f"- RECHECK {who}: {why}")
    clashes = c.envelope_problems()
    lines += [f"- note: {problem}" for problem in clashes[:6]]
    if len(clashes) > 6:
        lines.append(f"- note: and {len(clashes) - 6} more pairs of envelopes overlap")
    lines += [f"- note: {n}" for n in notes]
    return "\n".join(lines), False


# ── changing it ─────────────────────────────────────────────────────────────

def _ask_who(what: str) -> str:
    return (f"{what}: say who you are with `by` (a part's name, or '{ROOT}'), so the interface's "
            f"owner can see who asked")


def run(project: Path, args: dict) -> tuple[str, bool]:
    """The `interfaces` tool: `(answer, is_error)`. An answer that changed
    nothing because it could not is an error; a held request is not."""
    action = str(args.get("action") or "list").strip().lower()
    if action not in ACTIONS:
        return (f"`action` is one of {', '.join(ACTIONS)}, not {action!r}. `list` reads the "
                f"contract; the rest change it."), True
    if action == "list":
        return view(project)
    known = design_names(project)
    try:
        if action == "declare":
            return _declare(project, args, known)
        if action == "request":
            return _request(project, args, known)
        if action in ("accept", "reject"):
            return _decide(project, args, action == "accept")
        return _acknowledge(project, args)
    except ContractFileError as exc:
        return str(exc), True


def _declare(project, args, known):
    owner = str(args.get("owner") or "").strip()
    users = args.get("users")
    if isinstance(users, str):
        users = [u for u in users.replace(",", " ").split() if u]

    def change(c):
        made, problem = c.declare_interface(
            args.get("id"), owner, kind=args.get("kind") or "", says=args.get("says") or "",
            users=users, spec=args.get("spec"))
        if problem:
            return (problem, True), False
        flags = [f"{n}{_flag(n, known)}" for n in (made["owner"], *made["users"])
                 if _flag(n, known)]
        line = (f"Declared interface {args.get('id')} ({made['kind'] or 'no kind'}): owner "
                f"{made['owner']}, used by {', '.join(made['users']) or 'nobody yet'}, spec "
                f"{json.dumps(made['spec'])}. Only {made['owner']} (or {ROOT}) can accept a "
                f"change to it.")
        if flags:
            line += " Declared anyway; " + "; ".join(flags) + "."
        if not made["kind"]:
            line += (" It has no `kind`, so `integrate` will report it NOT MEASURED; the kinds it "
                     "measures are gap, contact, fit and coaxial.")
        return (line, False), True

    (text, bad), _ = transact(project, change)
    return text, bad


def _request(project, args, known):
    by = str(args.get("by") or "").strip()
    named = bool(by)
    by = by or UNNAMED

    def change(c):
        iid = str(args.get("id") or "").strip()
        if iid not in c.interfaces:
            return (f"there is no interface '{iid}' (interfaces: "
                    f"{', '.join(c.interfaces) or 'none'}). `declare` it first.", True), False
        c.ensure_section(by)
        req, problem = c.request_change(iid, by, args.get("change"), args.get("why") or "")
        if problem:
            return (problem, True), False
        owner = c.interfaces[iid]["owner"]
        if req["status"] == "accepted":
            text = (f"Request {req['id']} accepted at once ({req['reason']}): {iid} is now "
                    f"{json.dumps(c.interfaces[iid]['spec'])} (contract v{c.version}). Marked to "
                    f"recheck: {', '.join(req['marked']) or 'nobody'}.")
        else:
            text = (f"Request {req['id']} on {iid} is HELD, not applied: {by} does not own it. "
                    f"{owner} (or {ROOT}) accepts it with `interfaces accept request={req['id']} "
                    f"by={owner}` or turns it down with `reject`. The spec is unchanged.")
        if not named:
            text += " " + _ask_who("No `by` was given, so it is recorded as 'unnamed'") + "."
        elif _flag(by, known):
            text += f" ('{by}' is no design of that name in this project yet.)"
        return (text, False), True

    (text, bad), _ = transact(project, change)
    return text, bad


def _decide(project, args, accept):
    by = str(args.get("by") or "").strip()
    request = str(args.get("request") or args.get("id") or "").strip()

    def change(c):
        if not by:
            return (_ask_who(f"Who is deciding request {request or '?'}") + ". Nothing was "
                    "changed.", True), False
        req, problem = c.decide(request, by, accept, args.get("reason") or "")
        if problem:
            return (problem + " Nothing was changed.", True), False
        if accept:
            text = (f"Request {req['id']} accepted by {by}: {req['interface']} is now "
                    f"{json.dumps(c.interfaces[req['interface']]['spec'])} (contract "
                    f"v{c.version}). Marked to recheck: {', '.join(req['marked']) or 'nobody'}.")
        else:
            text = f"Request {req['id']} rejected by {by}: {req['reason']}. The spec is unchanged."
        return (text, False), True

    (text, bad), _ = transact(project, change)
    return text, bad


def _acknowledge(project, args):
    by = str(args.get("by") or "").strip()

    def change(c):
        if not by:
            return (_ask_who("Whose recheck is cleared") + ". Nothing was changed.", True), False
        cleared = c.acknowledge(by)
        return ((f"{by} has looked again: {cleared} reason(s) cleared." if cleared
                 else f"{by} had nothing to recheck."), False), bool(cleared)

    (text, bad), _ = transact(project, change)
    return text, bad


def set_envelope(project: Path, args: dict) -> tuple[str, bool]:
    """The `envelope` tool: a part's allowed box in the assembly's frame."""
    part = str(args.get("part") or "").strip()
    if not part:
        return "`envelope` needs `part`: the part's name.", True
    if "box" not in args:
        return ("`envelope` needs `box`: {min:[x,y,z], max:[x,y,z]} in mm (or six numbers "
                "[x0,y0,z0,x1,y1,z1]); `null` clears it."), True
    box = args["box"]
    if isinstance(box, (list, tuple)) and len(box) == 6:
        box = {"min": list(box[:3]), "max": list(box[3:])}
    known = design_names(project)

    def change(c):
        problem = c.set_envelope(part, box)
        if problem:
            return (problem, True), False
        after = c.sections[part]["envelope"]
        clash = [p for p in c.envelope_problems() if f"'{part}'" in p]
        if after is None:
            return (f"{part}'s envelope is cleared.", False), True
        text = (f"{part} may occupy [{after['min'][0]:g},{after['min'][1]:g},{after['min'][2]:g}] to "
                f"[{after['max'][0]:g},{after['max'][1]:g},{after['max'][2]:g}] mm (the assembly's "
                f"frame); `integrate` holds it to this.")
        if _flag(part, known):
            text += f" '{part}' is no design of that name in this project yet."
        if clash:
            text += " Note: " + " ".join(clash)
        return (text, False), True

    (text, bad), _ = transact(project, change)
    return text, bad

