"""
review_packet.py — what a reader who did NOT build a design needs to review it
(DESIGN_REVIEW.md).

`build(...)` makes the packet of one design as it stands: the request and what
the design must meet (measured again), the bodies, parts and joint records,
what `check` finds, what holds with nothing stated, mass and the bill of
materials, a machine's sweeps and loads, and pictures: six sides, sections
through the whole design, through each bought body and through each made part,
and each joint at its limits.

MODEL-FREE, and it holds nothing of the builder's reasoning: no program, no
parameters, no `why`, no reply, no `done` summary, no give-up reason. The CAD
is two callables (`measure` and `render`), so the MCP server's `review` tool
and the app's reviewer worker (`reviewer.py`, on a fork of the part) make the
same packet, and a test makes it with neither. It reads and never writes the
design. A measurement that could not be made reads NOT MEASURED with the
reason; a picture that could not be drawn is named.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

import acceptance
import bom as bom_lines
import design_checks
import llm
import project_check
from render_args import SECTION_FLAT

def switched(default: bool) -> bool:
    """`AI_CAD_REVIEWER`: `1` offers the review everywhere, `0` nowhere; unset,
    *default*. The MCP server lists it in the product (it costs nothing until
    called) and the app's one agent does not (it spends the person's tokens and
    nothing measured says it pays)."""
    value = os.environ.get("AI_CAD_REVIEWER", "").strip()
    return value == "1" if value in ("0", "1") else default


#: What a reviewer is asked to do and the shape of an answer. The whole of the
#: instruction: nothing here says how any object should be designed.
ROLE = """\
You did not build this design. Nothing here is its builder's reasoning: it is the
request, the list of what the design must meet, and what the CAD kernel measures
and draws. Review it as an engineer reviews someone else's work: what, physically,
would not work, could not be made or put together, or is not what was asked? Look
closer with the tools that only read; change nothing.
Answer with findings. Each says WHERE (bodies, faces, coordinates or a joint),
WHAT is wrong, MEASURED (a number with its unit from a result, or what a named
picture shows) and BASIS (the request line, list item, measurement or picture it
rests on; a fact from your own knowledge is said to be that). No score and no
verdict on the whole. If you find nothing, say so and say what you looked at."""

#: Pictures: how many of each, and their size in pixels. The whole set is kept
#: small enough to be read by a model in one reply.
OUTSIDE = (("iso_back_left", "isometric from the upper back left"),
           ("front", "front, looking along +Y"), ("right", "right, looking along -X"),
           ("top", "top, looking down -Z"), ("iso_below", "isometric from below"))
MAX_BOUGHT_SECTIONS = 3
MAX_PART_SECTIONS = 6
MAX_POSES = 6
NAMED_SIZE = [960, 720]
SIZE = [800, 600]
POSE_SIZE = [640, 480]
#: The most of one measurement's own words kept in the packet.
BLOCK_CHARS = 3000
MAX_BODY_LINES = 60
_AXES = "xyz"


@dataclass
class Asked:
    """What the design was asked to be. The person's words and the checkable
    lists; nothing of how the builder went about it."""
    request: str = ""
    later: list = field(default_factory=list)         # later requests, the person's words
    rules: str = ""                                   # ATHENA.md, as project_rules words it
    items: list = field(default_factory=list)         # the acceptance list
    requirements: list = field(default_factory=list)  # project.toml: (item, says, problem)
    notes: list = field(default_factory=list)         # facts about the request's own limits


@dataclass
class Picture:
    path: Path
    caption: str

    @property
    def file(self) -> str:
        return self.path.name


@dataclass
class Packet:
    text: str
    pictures: list
    folder: Path
    not_drawn: list = field(default_factory=list)

    @property
    def path(self) -> Path:
        return self.folder / "packet.md"


class _Ask:
    """`measure` with each question asked once, and a failure as a sentence."""

    def __init__(self, measure):
        self._measure, self._kept = measure, {}

    def __call__(self, query: str, **args):
        key = (query, json.dumps(args, sort_keys=True, default=str))
        if key not in self._kept:
            llm.raise_if_cancelled()
            try:
                self._kept[key] = (True, self._measure(query, **args))
            except llm.PipelineCancelled:
                raise
            except Exception as exc:    # noqa: BLE001 — said NOT MEASURED
                self._kept[key] = (False, exc)
        ok, got = self._kept[key]
        if not ok:
            raise got
        return got

    def tried(self, query: str, **args):
        """(answer, '') or (None, why it could not be measured)."""
        try:
            return self(query, **args), ""
        except llm.PipelineCancelled:
            raise
        except Exception as exc:    # noqa: BLE001
            return None, " ".join(str(exc).split())[:300] or type(exc).__name__


def _n(value) -> str:
    try:
        return f"{float(value):.2f}".rstrip("0").rstrip(".") or "0"
    except (TypeError, ValueError):
        return "?"


def _point(p) -> str:
    return "(" + ", ".join(_n(c) for c in p or ()) + ")"


def _cut(text: str, n: int = BLOCK_CHARS) -> str:
    text = str(text or "").strip()
    if len(text) <= n:
        return text
    return text[:n].rstrip() + f"\n... ({len(text) - n} more characters cut)"


def _box(body: dict):
    box = body.get("bounding_box_mm") or {}
    try:
        lo, hi = [float(v) for v in box["min"]], [float(v) for v in box["max"]]
    except (KeyError, TypeError, ValueError):
        return None
    return (lo, hi) if len(lo) == 3 and len(hi) == 3 else None


def _union(boxes):
    boxes = [b for b in boxes if b]
    if not boxes:
        return None
    return ([min(b[0][i] for b in boxes) for i in range(3)],
            [max(b[1][i] for b in boxes) for i in range(3)])


def objects(state: dict) -> list[tuple[str, list[dict]]]:
    """(name, bodies) of each thing that is one object: a part with its bodies,
    and each body filed in no part."""
    out: dict[str, list[dict]] = {}
    for body in (state or {}).get("bodies") or []:
        if isinstance(body, dict) and body.get("name") and not body.get("error"):
            out.setdefault(body.get("component") or body["name"], []).append(body)
    return list(out.items())


# ─── the words ──────────────────────────────────────────────────────────────

def _asked_block(asked: Asked) -> list[str]:
    out = ["## The request (the person's words)"]
    out.append(asked.request.strip() or
               "NOT GIVEN. The design can be reviewed only against its list and as a "
               "physical object.")
    if asked.later:
        out += ["Later requests:"] + [f"- {t}" for t in asked.later]
    out += list(asked.notes)
    if asked.rules.strip():
        out += ["", "## The person's own rules", asked.rules.strip()]
    return out


def _stated(items: list) -> list[str]:
    """The joints and snaps a `held` item STATES, which nothing measured."""
    out = []
    for item in items:
        if item.get("kind") != "held":
            continue
        sim = item.get("sim") or item
        for key, word in (("bonded", "bonded (glue, a press fit)"), ("snap", "a snap or clip")):
            for row in sim.get(key) or []:
                row = list(row) if isinstance(row, (list, tuple)) else [row]
                pair = " and ".join(str(v) for v in row[:2])
                why = f': "{row[2]}"' if len(row) > 2 else ""
                out.append(f"- {pair}: {word}, stated in item `{item.get('id')}`{why}")
    return out


def _meets_block(asked: Asked, state: dict, ask: _Ask) -> list[str]:
    out = ["## What it must meet (measured again for this packet)"]
    if asked.items:
        results = acceptance.evaluate(asked.items, state, measure=ask, held=False)
        results = [project_check.to_result(project_check.honest(r, "", "item"))
                   for r in results]
        out += ["The acceptance list, written by whoever built it:",
                acceptance.report(asked.items, results)]
    else:
        out.append("No acceptance list was declared.")
    if asked.requirements:
        items = [item for item, _says, problem in asked.requirements if item and not problem]
        results = acceptance.evaluate(items, state, measure=ask, held=False)
        results = [project_check.to_result(project_check.honest(r, "", "requirement"))
                   for r in results]
        out += ["", "The project's requirements for this design (project.toml):",
                acceptance.report(items, results) if items else ""]
        out += [f"- NOT MEASURED {item.get('id') if item else '?'}: {says} - cannot be "
                f"measured as written: {problem}"
                for item, says, problem in asked.requirements if problem or not item]
    stated = _stated(asked.items + [i for i, _s, _p in asked.requirements if i])
    if stated:
        out += ["", "STATED by whoever wrote the list, not measured:"] + stated
    return out


def _design_block(state: dict, ask: _Ask) -> tuple[list[str], list[dict]]:
    out = ["## The design as it stands (mm)"]
    bodies = [b for b in state.get("bodies") or [] if isinstance(b, dict)]
    for b in bodies[:MAX_BODY_LINES]:
        box = _box(b)
        size = (" x ".join(_n(h - lo) for lo, h in zip(*box))
                + f" mm, from {_point(box[0])} to {_point(box[1])}") if box else "size unread"
        kind = b.get("kind") or "made"
        if b.get("kind_stated") is False:
            kind += " (nobody said)"
        out.append(f"- {b.get('name')} [{kind}]"
                   + (f" in part {b['component']}" if b.get("component") else " in no part")
                   + f": {size}, {_n(b.get('volume_cm3'))} cm3, "
                   + (b.get("material") or "no material"))
    if len(bodies) > MAX_BODY_LINES:
        out.append(f"- ... {len(bodies) - MAX_BODY_LINES} more bodies (`state` lists them)")
    parts = [c for c in state.get("components") or [] if isinstance(c, dict)]
    if parts:
        out.append("Parts: " + "; ".join(
            f"{c.get('name')}{' (grounded)' if c.get('is_grounded') else ''}: "
            f"{', '.join(map(str, c.get('bodies') or []))}" for c in parts))
    joints: list[dict] = []
    if state.get("joints"):
        got, why = ask.tried("joint_records")
        if got is None:
            out.append(f"Joints: their axes and limits NOT MEASURED ({why}).")
        else:
            joints = [j for j in got.get("joints") or [] if isinstance(j, dict)]
            out.append("Joints (a positive value turns the moving part right-handed "
                       "about the axis):")
            for j in joints:
                unit = "mm" if j.get("motion") == "slider" else "deg"
                lo, hi = j.get("min"), j.get("max")
                limits = (f"limits {_n(lo) if lo is not None else 'none'} to "
                          f"{_n(hi) if hi is not None else 'none'} {unit}"
                          if lo is not None or hi is not None else "no limits")
                mount = j.get("mount")
                out.append(
                    f"- {j.get('name')}: {j.get('motion')}, {j.get('moving')} moves on "
                    f"{j.get('fixed')}, axis {j.get('axis')} through "
                    f"{_point(j.get('origin_mm'))}, {limits}"
                    + (f"; a mount of {mount.get('body')}, held by "
                       f"{', '.join(mount.get('by') or []) or 'nothing named'}" if mount else ""))
            links = got.get("links") or []
            if links:
                out.append("Linked joints: " + "; ".join(
                    f"{k.get('joint_two')} = {_n(k.get('ratio'))} x {k.get('joint_one')}"
                    for k in links))
    return out, joints


def check_lines(state: dict, measure) -> list[str]:
    """What `check` finds and what holds, asked of *measure* now: the reviewer's
    `check`, in the packet's own words."""
    return _checks_block(state or {}, _Ask(measure))


def kernel_render(paths: dict, options: dict) -> dict:
    """`build`'s *render* on the CAD kernel the bridge is pointed at."""
    return llm.send_request_to_fusion(
        "render", render={v: str(p) for v, p in paths.items()}, timeout=120,
        options=options)


def _checks_block(state: dict, ask: _Ask) -> list[str]:
    out = ["## What `check` finds"]
    found = design_checks.physical_findings(state)
    out += [f"- {f.code}: {f.text}" for f in found]
    out += [f"- {line}" for line in design_checks.measured_facts(state, ask)]
    out += ["", "## What holds (every body slid 1.5 mm each way; NOTHING stated as glued, "
                "pressed or snapped)"]
    got, why = ask.tried("held")
    out.append(f"NOT MEASURED: {why}" if got is None else _cut(got.get("summary")))
    return out


def _bom_block(state: dict, ask: _Ask, lookup, sources) -> list[str]:
    out = ["## Mass and bill of materials"]
    mass, why = ask.tried("mass")
    if mass is None:
        return out + [f"NOT MEASURED: {why}"]
    pairs, why = ask.tried("part_pairs", near_mm=0.0)
    if pairs is None:
        return out + [str(mass.get("summary") or ""), f"Bill of materials NOT MEASURED: {why}"]
    try:
        data = bom_lines.build(state.get("bodies") or [], mass, pairs.get("parts") or [],
                               lookup or (lambda _id: None), sources or {})
    except Exception as exc:    # noqa: BLE001 — a table that could not be made is said
        return out + [str(mass.get("summary") or ""), f"Bill of materials NOT MADE: {exc}"]
    out.append(f"{bom_lines.totals_line(data)}. To {bom_lines.kinds_line(data)}.")
    out += bom_lines.gaps_lines(data)
    out += [f"- {ln.count} x {ln.name}" + (f" [{ln.library_id}]" if ln.library_id else "")
            + f" ({ln.part_kind}): {ln.material or 'no material'}, "
            + ("mass MISSING" if ln.mass_g is None else f"{ln.mass_total_g:g} g")
            for ln in data.lines[:30]]
    return out


def _machine_block(joints: list[dict], ask: _Ask) -> list[str]:
    if not joints:
        return []
    out = ["## As a machine (`measure` answers; static, no friction)"]
    for query, title, args in (("sweep", "Each joint swept over its range, the others at 0",
                                {"mode": "each"}),
                               ("balance", "Balance as built", {}),
                               ("statics", "Loads as built, weight only", {})):
        llm.note_progress(f"review: {query}")
        got, why = ask.tried(query, **args)
        out += [f"### {title}", f"NOT MEASURED: {why}" if got is None
                else _cut(got.get("summary"))]
    return out


# ─── the pictures ───────────────────────────────────────────────────────────

class _Camera:
    def __init__(self, folder: Path, render):
        self.folder, self.render = folder, render
        self.pictures: list = []
        self.not_drawn: list = []

    def take(self, wanted: dict, options: dict) -> dict:
        """Draw {view: (file stem, caption)} with *options*; the kernel's word on
        what it drew. A caption may hold `{at}`, the section's plane."""
        llm.raise_if_cancelled()
        n = len(self.pictures)
        paths = {view: self.folder / f"{n + i + 1:02d}-{stem}.png"
                 for i, (view, (stem, _c)) in enumerate(wanted.items())}
        try:
            reply = self.render(paths, options) or {}
            why = reply.get("error")
        except llm.PipelineCancelled:
            raise
        except Exception as exc:    # noqa: BLE001
            reply, why = {}, str(exc)
        said = reply.get("drawn") or {}
        at = (said.get("section") or {}).get("at")
        for view, (_stem, caption) in wanted.items():
            if paths[view].exists():
                self.pictures.append(Picture(paths[view], caption.replace("{at}", _n(at))))
            else:
                line = str(why or "nothing was drawn").strip().splitlines()[-1][:200]
                self.not_drawn.append(f"{caption.replace('{at}', '?')}: {line}")
        return said


def section_for(bodies: list[dict], walls: dict) -> tuple[str, float, str] | None:
    """(axis, at, why there) of the one section through an object: through its
    thinnest sampled wall, in the plane that holds that wall's direction and the
    object's longer other extent; with no wall measured, through its middle
    across its shortest extent."""
    box = _union([_box(b) for b in bodies])
    if box is None:
        return None
    ext = [hi - lo for lo, hi in zip(*box)]
    found = [(w["thinnest"][0], name) for name, w in walls.items()
             if any(b.get("name") == name for b in bodies) and w.get("thinnest")]
    if found:
        place, name = min(found, key=lambda f: float(f[0]["thickness_mm"]))
        try:
            run = [abs(float(t) - float(f)) for f, t in zip(place["from_mm"], place["to_mm"])]
            along = run.index(max(run))
            axis = min((i for i in range(3) if i != along), key=lambda i: ext[i])
            return (_AXES[axis], float(place["at_mm"][axis]),
                    f"through the thinnest sampled wall, {name} "
                    f"{_n(place['thickness_mm'])} mm at {_point(place['at_mm'])}")
        except (KeyError, TypeError, ValueError, IndexError):
            pass
    axis = ext.index(min(ext))
    return _AXES[axis], (box[0][axis] + box[1][axis]) / 2.0, "through its middle"


def _walls(ask: _Ask) -> dict:
    got, _why = ask.tried("wall_thickness")
    if not got:
        return {}
    per = got.get("bodies") if isinstance(got.get("bodies"), list) else [got]
    return {w["body"]: w for w in per
            if isinstance(w, dict) and w.get("body") and w.get("min_mm") is not None}


def pose_list(joints: list[dict]) -> list[tuple[dict, float]]:
    """(joint, value) for each limit of each joint that is not where it was
    built: every joint's farthest limit first, then the other ones."""
    each = []
    for j in joints:
        if j.get("suppressed") or j.get("motion") not in ("revolute", "slider", "cylindrical"):
            continue
        values = [float(v) for v in (j.get("min"), j.get("max"))
                  if v is not None and abs(float(v)) > 0.5]
        each.append((j, sorted(values, key=abs, reverse=True)))
    return [(j, values[i]) for i in range(2) for j, values in each if len(values) > i]


def _pictures(state: dict, joints: list[dict], ask: _Ask, camera: _Camera) -> None:
    llm.note_progress("review: pictures")
    camera.take({"iso": ("iso-named", "outside, isometric from the upper front right, "
                                      "each body named")},
                {"labels": True, "size": NAMED_SIZE})
    camera.take({view: (view.replace("_", "-"), f"outside, {words}")
                 for view, words in OUTSIDE}, {"size": SIZE})
    for axis, view in SECTION_FLAT.items():
        camera.take({view: (f"cut-{axis}", f"the whole design cut at {axis} = {{at}} mm, "
                                           f"seen from the {view}")},
                    {"section": {"axis": axis}, "size": SIZE})
    bodies = [b for b in state.get("bodies") or [] if isinstance(b, dict) and _box(b)]
    bought = [b for b in bodies if b.get("kind") == "bought"]
    for b in bought[:MAX_BOUGHT_SECTIONS]:
        lo, hi = _box(b)
        ext = [h - low for low, h in zip(lo, hi)]
        i = ext.index(min(ext))
        view = SECTION_FLAT[_AXES[i]]
        camera.take({view: (f"round-{b['name']}"[:60].replace("/", "-"),
                            f"everything cut at {_AXES[i]} = {{at}} mm, through the middle "
                            f"of the bought body {b['name']}, seen from the {view}")},
                    {"section": {"axis": _AXES[i], "at": (lo[i] + hi[i]) / 2.0}, "size": SIZE})
    if len(bought) > MAX_BOUGHT_SECTIONS:
        camera.not_drawn.append("a section round the bought bodies " + ", ".join(
            str(b["name"]) for b in bought[MAX_BOUGHT_SECTIONS:]))
    walls = _walls(ask)
    made = [(name, group) for name, group in objects(state)
            if any((b.get("kind") or "made") in ("made", "stock") for b in group)]
    made.sort(key=lambda o: min((float(walls[b["name"]]["min_mm"]) for b in o[1]
                                 if b.get("name") in walls), default=float("inf")))
    for name, group in made[:MAX_PART_SECTIONS]:
        cut = section_for(group, walls)
        if cut is None:
            camera.not_drawn.append(f"a section through {name}: its size was not read")
            continue
        axis, at, why = cut
        view = SECTION_FLAT[axis]
        camera.take({view: (f"part-{name}"[:60].replace("/", "-"),
                            f"{name} alone cut at {axis} = {{at}} mm, {why}, seen from "
                            f"the {view}")},
                    {"section": {"axis": axis, "at": at},
                     "bodies": [b["name"] for b in group], "size": SIZE})
    if len(made) > MAX_PART_SECTIONS:
        camera.not_drawn.append("sections through " + ", ".join(
            str(n) for n, _g in made[MAX_PART_SECTIONS:]))
    poses = pose_list(joints)
    for j, value in poses[:MAX_POSES]:
        axis = str(j.get("axis") or "z").lstrip("-")
        view = SECTION_FLAT.get(axis, "front") if j.get("motion") != "slider" else "iso"
        unit = "mm" if j.get("motion") == "slider" else "deg"
        camera.take({view: (f"pose-{j['name']}-{_n(value)}"[:60].replace("/", "-"),
                            f"posed with {j['name']} at its limit {_n(value)} {unit}, the "
                            f"others at 0, seen from the {view}")},
                    {"pose": {j["name"]: value}, "size": POSE_SIZE})
    if len(poses) > MAX_POSES:
        camera.not_drawn.append("poses " + ", ".join(
            f"{j['name']} = {_n(v)}" for j, v in poses[MAX_POSES:]))
    if joints and not poses:
        camera.not_drawn.append("no joint has a limit away from where it was built, so "
                                "no pose is drawn")


# ─── the packet ─────────────────────────────────────────────────────────────

def _clear(folder: Path) -> None:
    """Remove the pictures and text of an earlier packet in *folder*."""
    folder.mkdir(parents=True, exist_ok=True)
    for old in list(folder.glob("[0-9][0-9]-*.png")) + [folder / "packet.md"]:
        if old.is_file():
            old.unlink()


def build(folder: Path, name: str, state: dict, asked: Asked, measure, render, *,
          lookup=None, sources: dict | None = None) -> Packet:
    """The review packet of the design *name* as *state* has it, written into
    *folder*.

    *measure* is `llm.measure`-shaped; *render* is `render(paths, options)`,
    drawing {view: path} and returning the kernel's reply. *lookup* and
    *sources* are the parts library's, for the bill of materials.
    """
    folder = Path(folder)
    state = state or {}
    if not state.get("bodies"):
        raise ValueError("the design has no body: there is nothing to review")
    _clear(folder)
    ask = _Ask(measure)
    head = [f"# Review packet: {name}", "", ROLE, ""]
    llm.note_progress("review: the list")
    body = _asked_block(asked) + [""] + _meets_block(asked, state, ask)
    design, joints = _design_block(state, ask)
    llm.note_progress("review: walls, overlaps and what holds")
    body += [""] + design + [""] + _checks_block(state, ask)
    llm.note_progress("review: mass and bill of materials")
    body += [""] + _bom_block(state, ask, lookup, sources)
    machine = _machine_block(joints, ask)
    if machine:
        body += [""] + machine
    camera = _Camera(folder, render)
    _pictures(state, joints, ask, camera)
    tail = ["", "## Pictures (cut faces are red)"]
    tail += [f"- {p.file}: {p.caption}" for p in camera.pictures] or ["- none"]
    if camera.not_drawn:
        tail += ["Not drawn: " + "; ".join(camera.not_drawn) + ". `render` draws more."]
    text = "\n".join(head + body + tail) + "\n"
    packet = Packet(text, camera.pictures, folder, camera.not_drawn)
    packet.path.write_text(text, encoding="utf-8")
    return packet
