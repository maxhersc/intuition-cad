"""
session.py — the design a conversation is about, kept across turns and restarts.

Every pipeline run used to start from a blank `PipelineContext`, and the only
thing one turn left for the next was `pipeline._last_requirements`, a module
global that one process shared across every design in the Mac app's sidebar.
A session is what replaces it: the brief, the spec, the plan, the research,
the last build's outcome and what the document looked like when the harness
last saw it — for ONE conversation, keyed by the front end's own session id.

PLAIN DATA, ON PURPOSE. Every field is a JSON value, so a session round-trips
through JSON exactly and a restarted bridge picks a design back up from disk.
Two files: every run's `context.json` records the session as that run left it
and is never written again, and `sessions/<id>.json` holds the latest state,
including anything changed between runs (`save_current`). The live objects a run needs (`PipelineContext`, `BuildOutcome`,
`web_facts.Research`) are built FROM a session at the start of a run and folded
back INTO it at the end, in `pipeline`, which owns those types.

No model and no Fusion here, like `ledger.py`: the two functions that need a
Fusion state (`snapshot`, `compare`) take one as an argument.

THE DOCUMENT IS THE SOURCE OF TRUTH. A stored plan is what the session
intended; the state export is what exists. `compare` classifies the open
document against the last snapshot, and `fold_parameters` writes a changed
parameter back into the plan rather than letting a later rebuild revert it.
See LEAD_AGENT.md, section 5a, for the verdicts and what each one allows.

2026-12-09: the front end's session id is now the MCP server's design id
(`athena_mcp.py`); "the lead" and "the Mac app" below are history
(PIPELINE_REMOVAL.md, MCP_ONLY.md).
"""

from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import portable

import web_facts

#: Bumped when a field changes meaning. A context.json from another schema is
#: read as "no saved design" rather than guessed at.
SCHEMA = 1

#: The file every run directory carries, beside `summary.txt`.
CONTEXT_FILE = "context.json"

#: Where each session's own file (its latest state) lives, under the log directory.
POINTER_DIR = "sessions"

#: The verdicts `compare` can reach. See LEAD_AGENT.md section 5a.
MATCH, EDITED, DIVERGED, FOREIGN, UNKNOWN = (
    "match", "edited", "diverged", "foreign", "unknown")

#: Verdicts under which the open document IS this session's design, so a tool
#: that acts on the part as it stands (review, materials) may run.
ON_THIS_DESIGN = (MATCH, EDITED, DIVERGED)

#: A parameter that moved by less than this is the same parameter. The export
#: rounds to 4 decimals of a millimetre, and float noise is not an edit.
PARAM_TOLERANCE_MM = 1e-3


@dataclass
class DesignSession:
    """One conversation's design. Every field is plain JSON."""

    id: str
    brief: str = ""
    requirements: dict | None = None
    plan: dict | None = None
    materials_plan: dict | None = None
    #: `web_facts.Research` as a dict, without the fetched page text: the pages
    #: never leave the stage that read them (CLAUDE.md, Research), and a
    #: session file is not a way round that.
    research: dict | None = None
    research_requests: list = field(default_factory=list)
    reference_image: str | None = None
    photo_is_researched: bool = False
    #: The faces the user picked on the part with their message, as
    #: `faces.normalize` leaves them. Replaced on every turn, so a pick never
    #: outlives the message it was made with.
    selected_faces: list = field(default_factory=list)
    #: The user's whiteboard as `board.normalize` leaves it, or None. Sent with
    #: each message and REPLACED every turn like the faces (CANVAS_BOARD.md); it
    #: is the app's, kept here only so the lead and the stages can read it, and
    #: is never written into the `.athena` file (`design_file` does not know it).
    board: dict | None = None
    #: What `reference_image` is: "photo", "sketch" or "annotation"
    #: (`pipeline.IMAGE_KINDS`). Old session files have none, hence the default.
    image_kind: str = "photo"
    #: The last `BuildOutcome`, as a dict. A rebuild reads it the way a second
    #: attempt inside one run already does.
    build_outcome: dict | None = None
    #: `_plan_substance` of the plan the design gate last ran on, and the gate
    #: findings it left standing. A plan whose substance differs is not the
    #: gated plan and is gated again before anything builds it.
    gated: str | None = None
    design_notes: list = field(default_factory=list)
    #: The acceptance list (`acceptance.py`): the checkable items the one agent
    #: declared for this design. It outlives a turn, so a change is held to
    #: what the part was asked to be, and a re-declared item stays REVISED.
    acceptance: list = field(default_factory=list)
    #: Decisions agreed with the user outside a run, as {"text", "after_run"}.
    #: `after_run` is the run that was latest when the note was made, so a new
    #: design carries only the notes made since its predecessor ran.
    notes: list = field(default_factory=list)
    #: What the document looked like when the harness last saw it. See
    #: `snapshot`. None until a run or an edit has read the state.
    snapshot: dict | None = None
    #: The last build as a recipe, `PipelineContext.recipe`: what the
    #: parametric fast path replays. Empty for a design no run built.
    recipe: list = field(default_factory=list)
    #: The design before the last amendment, {"plan", "recipe"}: what one
    #: `undo` puts back (CHANGES.md, section 3g). One level; None when there
    #: is nothing to undo.
    previous: dict | None = None
    #: The edits made to the part this design, oldest first, each with the
    #: diff it showed and what the user did with it (`edit_record`).
    #: The editor's history: reject and revert put the part back from here.
    edits: list = field(default_factory=list)
    #: The design's `.athena` file (DESIGN_FILES.md), once it has one. Kept in
    #: the app's own records and NOT in the file.
    file: str | None = None
    #: The last verdict `compare` reached, and what it found, in words.
    sync: str = ""
    sync_detail: str = ""
    #: One line saying what the open document held at the last sync, from
    #: `llm.state_digest`. What the lead reads about the part is what Fusion
    #: reported, never what the plan said.
    document: str = ""
    last_run: str = ""
    stage: str = ""
    ended: str = ""
    updated: str = ""
    schema: int = SCHEMA

    # ── queries ──────────────────────────────────────────────────────────

    def has_design(self) -> bool:
        """Has any run or edit produced something this session is about?"""
        return bool(self.requirements or self.plan
                    or (self.snapshot or {}).get("bodies"))

    def body_names(self) -> list[str]:
        return list((self.snapshot or {}).get("bodies") or [])

    def pending_notes(self) -> list[str]:
        """The notes made since the last run — what a NEW design carries."""
        return [n.get("text", "") for n in self.notes
                if isinstance(n, dict) and n.get("after_run", "") == self.last_run
                and n.get("text")]

    def note_texts(self) -> list[str]:
        return [n.get("text", "") for n in self.notes
                if isinstance(n, dict) and n.get("text")]

    # ── changes ──────────────────────────────────────────────────────────

    def add_note(self, text: str) -> None:
        text = (text or "").strip()
        if text:
            self.notes.append({"text": text, "after_run": self.last_run})

    def start_new_design(self, brief: str) -> None:
        """Forget the previous design, keeping only the notes made since.

        `start_design` is a different object. Carrying its predecessor's spec
        or plan would be the chimera `start_in_clean_document` exists to stop,
        one level up; carrying the notes made in the conversation that led to
        it is the whole point of taking them.
        """
        pending = [n for n in self.notes
                   if isinstance(n, dict) and n.get("after_run", "") == self.last_run]
        fresh = DesignSession(id=self.id, brief=brief, notes=pending,
                              last_run=self.last_run,
                              snapshot=self.snapshot, board=self.board)
        self.__dict__.update(fresh.__dict__)

    # ── serialisation ────────────────────────────────────────────────────

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "DesignSession | None":
        """A session from its JSON, or None when it is not one we can read."""
        if not isinstance(data, dict) or data.get("schema") != SCHEMA:
            return None
        if not isinstance(data.get("id"), str) or not data["id"]:
            return None
        known = {f for f in cls.__dataclass_fields__}
        fields = {k: v for k, v in data.items() if k in known}
        # A field of the wrong JSON type is a file nothing here wrote — hand
        # edited, or from a future schema that forgot to bump SCHEMA — and
        # every reader downstream assumes the shape. Not a session we can read.
        for name, value in fields.items():
            kinds = _FIELD_KINDS.get(name)
            if kinds and not isinstance(value, kinds):
                return None
        try:
            return cls(**fields)
        except (TypeError, ValueError):
            return None


#: The JSON types each field may hold. `bool` is excluded from `int` by
#: listing them apart: a session id is never True.
_FIELD_KINDS: dict[str, tuple] = {
    "id": (str,), "brief": (str,), "reference_image": (str, type(None)),
    "requirements": (dict, type(None)), "plan": (dict, type(None)),
    "materials_plan": (dict, type(None)), "research": (dict, type(None)),
    "build_outcome": (dict, type(None)), "snapshot": (dict, type(None)),
    "gated": (str, type(None)), "research_requests": (list,),
    "design_notes": (list,), "acceptance": (list,), "notes": (list,), "photo_is_researched": (bool,), "image_kind": (str,), "selected_faces": (list,),
    "board": (dict, type(None)),
    "recipe": (list,), "previous": (dict, type(None)), "edits": (list,),
    "file": (str, type(None)),
    "sync": (str,), "sync_detail": (str,), "document": (str,),
    "last_run": (str,), "stage": (str,), "ended": (str,), "updated": (str,),
}


# ═══════════════════════════════════════════════════════════════════════════
# Persistence — context.json per run, and the session's own file
# ═══════════════════════════════════════════════════════════════════════════

def safe_id(session_id: str) -> str:
    """A session id as a filename. The Mac app's are UUIDs; anything else is
    reduced to the characters a filename can hold."""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(session_id or ""))[:80] or "_"


def pointer_path(session_id: str, log_dir: Path) -> Path:
    return Path(log_dir) / POINTER_DIR / f"{safe_id(session_id)}.json"


def _atomic_write(path: Path, text: str) -> None:
    """Write *text* to *path* so a reader sees the old file or the new one.

    Into a temporary file in the SAME directory, flushed to disk, then
    `os.replace`d over the target — a rename within one filesystem, which is
    atomic on every platform this runs on. A plain `write_text` truncates the
    target first, so a crash, a full disk or a killed bridge part way through
    leaves a half-written session that the next restart cannot read: the
    design is lost exactly when the user most needs it back. On any failure
    the temporary file is removed and the error raised for the caller, so the
    target is never touched by a write that did not finish.
    """
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        portable.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _write_pointer(session: DesignSession, log_dir: Path) -> None:
    """The session's own file: its latest state, and the run it last saved."""
    pointer = pointer_path(session.id, log_dir)
    pointer.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(pointer, json.dumps({"session": session.id,
                                       "run": session.last_run,
                                       "context": session.to_dict()},
                                      indent=2, default=str))


def save(session: DesignSession, run_dir: Path) -> bool:
    """Record *session* as *run_dir* ended it, and make that its latest state.

    Two files. `run_dir/context.json` is the session exactly as this run left
    it, and is never written again — it is a record, like `summary.txt`. The
    pointer `sessions/<id>.json` holds the LATEST state, which is also what
    `save_current` updates between runs.

    Never raises; returns whether both were written. Best-effort for
    `_write_outcome`'s reason, and from the same place: a run already ending
    badly must not end worse because its session could not be saved.
    """
    try:
        run_dir = Path(run_dir)
        session.last_run = run_dir.name
        session.updated = datetime.now().isoformat(timespec="seconds")
        run_dir.mkdir(parents=True, exist_ok=True)
        _atomic_write(run_dir / CONTEXT_FILE,
                      json.dumps(session.to_dict(), indent=2, default=str))
        _write_pointer(session, run_dir.parent)
        return True
    except Exception:       # noqa: BLE001 — a session file is never worth a raise
        return False


def save_current(session: DesignSession, log_dir: Path) -> bool:
    """Save a change made BETWEEN runs — a note, a synced edit.

    Into the session's own file only. Writing it into the last run's
    `context.json` instead would make that file stop describing the run it
    sits in, which is the whole reason it is kept. Works before any run has
    happened, so a decision noted in the first conversation survives a restart
    too. Never raises.
    """
    try:
        session.updated = datetime.now().isoformat(timespec="seconds")
        _write_pointer(session, Path(log_dir))
        return True
    except Exception:       # noqa: BLE001 — a session file is never worth a raise
        return False


def load(session_id: str, log_dir: Path) -> DesignSession | None:
    """The saved session *session_id*, or None. Never raises.

    Read from the session's own file, which holds its latest state. A pointer
    written before that file carried the state (it named only the run) is read
    through the run's `context.json` instead. A missing file, a corrupt one, a
    run that is gone and a file from another schema all end the same way: no
    saved design, which is the ordinary state of a new conversation. The id
    inside must match the one asked for, so a file copied between machines
    cannot hand one conversation another's design.
    """
    try:
        pointer = json.loads(pointer_path(session_id, log_dir).read_text(
            encoding="utf-8"))
        if isinstance(pointer.get("context"), dict):
            data = pointer["context"]
        else:
            run = str(pointer.get("run") or "")
            if not run or "/" in run or "\\" in run or run.startswith("."):
                return None
            data = json.loads((Path(log_dir) / run / CONTEXT_FILE).read_text(
                encoding="utf-8"))
    except (OSError, ValueError, AttributeError, TypeError, RecursionError):
        # ValueError covers truncated JSON and a file that is not UTF-8 (a
        # UnicodeDecodeError); AttributeError and TypeError a file that parses
        # to something other than an object, or a "context" that is not one.
        return None
    found = DesignSession.from_dict(data)
    if found is None or found.id != session_id:
        return None
    return found


# ═══════════════════════════════════════════════════════════════════════════
# Research as plain data
# ═══════════════════════════════════════════════════════════════════════════

def research_to_dict(found: "web_facts.Research | None") -> dict | None:
    """A research result without the page text it was checked against."""
    if found is None:
        return None
    return {
        "subject": found.subject,
        "summary": found.summary,
        "skipped": found.skipped,
        "facts": [asdict(f) for f in found.facts],
        "sources": [{"url": s.url, "final_url": s.final_url, "title": s.title,
                     "error": s.error} for s in found.sources],
        "photos": [asdict(p) for p in found.photos],
    }


def research_from_dict(data: dict | None) -> "web_facts.Research | None":
    if not isinstance(data, dict):
        return None
    facts = []
    for item in data.get("facts") or []:
        if not isinstance(item, dict):
            continue
        item = dict(item)
        profile = item.get("profile_mm")
        if isinstance(profile, list):
            item["profile_mm"] = [tuple(p) for p in profile
                                  if isinstance(p, (list, tuple)) and len(p) == 2]
        try:
            facts.append(web_facts.Fact(**item))
        except TypeError:
            continue
    sources = []
    for item in data.get("sources") or []:
        if isinstance(item, dict) and item.get("url"):
            sources.append(web_facts.Source(
                url=item["url"], final_url=item.get("final_url", ""),
                title=item.get("title", ""), error=item.get("error", "")))
    photos = []
    for item in data.get("photos") or []:
        try:
            photos.append(web_facts.Photo(**item))
        except TypeError:
            continue
    return web_facts.Research(subject=data.get("subject", ""),
                             facts=facts, sources=sources, photos=photos,
                             summary=data.get("summary", ""),
                             skipped=data.get("skipped", ""))


# ═══════════════════════════════════════════════════════════════════════════
# The document against the session — the state export wins
# ═══════════════════════════════════════════════════════════════════════════

def snapshot(state: dict | None) -> dict:
    """The parts of a state that say whether the document still is the design.

    Body names and volumes, each user parameter's value and expression, and the
    timeline's length. Volumes are rounded to 0.01 cm³: an unedited design
    recomputes to the same solid, so a volume that moved with no parameter
    behind it is a feature somebody changed by hand, which is exactly the edit
    a parameter table cannot show.
    """
    state = state or {}
    bodies, volumes = [], {}
    for b in state.get("bodies") or []:
        if isinstance(b, dict) and b.get("name"):
            name = str(b["name"])
            bodies.append(name)
            try:
                volumes[name] = round(float(b.get("volume_cm3")), 2)
            except (TypeError, ValueError):
                pass
    params = {}
    for p in state.get("parameters") or []:
        if isinstance(p, dict) and p.get("name"):
            params[str(p["name"])] = {"value_mm": p.get("value_mm"),
                                      "expression": p.get("expression")}
    return {"bodies": sorted(bodies), "volumes": volumes, "parameters": params,
            "timeline": len(state.get("timeline") or [])}


@dataclass
class Verdict:
    """How the open document relates to a session's last snapshot."""

    kind: str
    detail: str = ""
    #: name -> (old value_mm, new value_mm), for every user parameter whose
    #: value moved. Filled for EDITED and DIVERGED alike: a hand-made feature
    #: does not make a changed parameter any less the user's.
    parameters: dict = field(default_factory=dict)


def _value(entry) -> float | None:
    try:
        return float((entry or {}).get("value_mm"))
    except (TypeError, ValueError):
        return None


def compare(saved: dict | None, state: dict | None) -> Verdict:
    """Classify the open document against the snapshot a session last took.

    MATCH — nothing moved. EDITED — the session's bodies are all there and only
    parameter values changed. DIVERGED — they are there, but bodies or
    timeline entries were added or removed: a feature the plan cannot describe.
    FOREIGN — none of the session's bodies is in the document (a document
    Intuition CAD did not build, or a kernel restart before the design was
    reopened). A session with no bodies saved
    has nothing to be foreign to, and is read as MATCH or EDITED.
    """
    if state is None:
        return Verdict(UNKNOWN, "the CAD kernel's state could not be read")
    now = snapshot(state)
    saved = saved or {"bodies": [], "volumes": {}, "parameters": {}, "timeline": 0}
    before_bodies = set(saved.get("bodies") or [])
    after_bodies = set(now["bodies"])
    if before_bodies and not (before_bodies & after_bodies):
        held = ", ".join(sorted(after_bodies)[:4]) or "nothing"
        return Verdict(FOREIGN, "the open document is not this design: it holds "
                                f"{held}, and none of {', '.join(sorted(before_bodies)[:4])}")

    moved = {}
    before_params = saved.get("parameters") or {}
    for name, entry in now["parameters"].items():
        old = _value(before_params.get(name))
        new = _value(entry)
        if old is not None and new is not None and abs(old - new) > PARAM_TOLERANCE_MM:
            moved[name] = (old, new)

    param_text = ", ".join(f"{n} {o:g} -> {v:g} mm"
                           for n, (o, v) in sorted(moved.items()))
    added = sorted(after_bodies - before_bodies)
    removed = sorted(before_bodies - after_bodies)
    delta = now["timeline"] - int(saved.get("timeline") or 0)
    reshaped = sorted(
        n for n in before_bodies & after_bodies
        if n in (saved.get("volumes") or {}) and n in now["volumes"]
        and abs(saved["volumes"][n] - now["volumes"][n]) > 0.01)

    # A parameter edit recomputes the features that exist and adds no timeline
    # entry. So a body appearing or going, the timeline changing length, or a
    # body's volume moving with NO parameter behind it are all hand-made
    # changes the plan cannot describe — and the plan is what a rebuild uses.
    changes = []
    if added:
        changes.append("bodies added: " + ", ".join(added))
    if removed:
        changes.append("bodies removed: " + ", ".join(removed))
    if delta:
        changes.append(f"timeline {'+' if delta > 0 else ''}{delta} feature(s)")
    if reshaped and not moved:
        changes.append("reshaped with no parameter changed: " + ", ".join(reshaped))
    if changes:
        if moved:
            changes.append("parameters changed: " + param_text)
        return Verdict(DIVERGED, "the document was changed outside a run — "
                                 + "; ".join(changes), moved)
    if moved:
        return Verdict(EDITED, "parameters changed outside a run: " + param_text,
                       moved)
    return Verdict(MATCH, "")


def fold_parameters(plan: dict | None, moved: dict) -> tuple[dict | None, list[str]]:
    """Write each moved parameter's new value into the plan. The document wins.

    Returns the new plan and one line per parameter it changed. A plan
    parameter with no counterpart in *moved* is untouched, and so is a plan
    that is not the documented shape — a session is not the place to repair
    one. The plan is copied, never mutated, so a caller holding the old one
    still has it.
    """
    if not isinstance(plan, dict) or not moved:
        return plan, []
    params = plan.get("parameters")
    if not isinstance(params, list):
        return plan, []
    out, lines = [], []
    for p in params:
        if isinstance(p, dict) and p.get("name") in moved:
            old, new = moved[p["name"]]
            if _value(p) is None or abs(_value(p) - new) > PARAM_TOLERANCE_MM:
                p = {**p, "value_mm": round(new, 4)}
                lines.append(f"{p['name']}: {old:g} -> {new:g} mm (set in the document)")
        out.append(p)
    return {**plan, "parameters": out}, lines
