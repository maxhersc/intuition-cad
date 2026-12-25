"""Pictures and videos for the person: `show`.

One request draws one thing, as frames the harness puts together (`visuals.py`):

  photo      the design in its colours, from any side, posed, opened up or cut
  turntable  the camera going once round it
  motion     its joints moving, each frame tested for bodies running into each other
  explode    the design coming apart into its bodies
  field      any solved result in colours that can be read off (`field_draw.py`)
  stress     `field` of the last `simulate("stress")`, bending, as a video
  heat       `field` of the last `simulate("thermal")`, as a video
  graph      what `motion`, `coupled` or a script's log gave over time (`graphs.py`)
  replay     the last `simulate("motion")` or `coupled`, the machine as it moved

Nothing here changes the design, and nothing is made up: poses are `posing`'s, a
collision is what `sweep` calls one, and a result is one that was kept as it was
solved (`field_store.py`), said to be out of date when the bodies have changed.
"""
import os
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from . import mechanics  # noqa: F401  (before `posing`: each names the other)
from . import (field_draw, field_keep, field_store, graphs, looks, mesh, model, photo, posing, render,
               structural)

try:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
except Exception:                        # pragma: no cover - bundle has both
    np = Image = None

KINDS = ("photo", "turntable", "motion", "explode", "stress", "heat", "field", "graph", "replay")
FPS = 24
#: degrees about Z (-90 looks at the front) and above the floor
VIEWS = {"hero": (-38, 24), "front": (-90, 6), "back": (90, 6), "right": (0, 6),
         "left": (180, 6), "top": (-90, 89), "three_quarter_left": (-142, 24),
         "back_right": (38, 24), "back_left": (142, 24), "low": (-38, 6), "high": (-38, 48)}
HIT = (228, 44, 40)
#: seconds of drawing a video may take before it is drawn at fewer frames a second
BUDGET_S = 100.0
#: seconds of a motion video's time that may go on testing for collisions
TEST_S = 45.0
MAX_VIDEO_S = 20.0


def _err(text):
    return model.KernelError(text)


def _smooth(t):
    return t * t * (3 - 2 * t)


# ── what is drawn ───────────────────────────────────────────────────────────

class _Set:
    """The chosen bodies' meshes as built, and how each looks."""

    def __init__(self, opts):
        everything = model.bodies()
        if not everything:
            raise _err("the design is empty")
        names = [o.Label for o in everything]
        chosen = {}
        for key in ("bodies", "hide"):
            got = opts.get(key)
            got = [got] if isinstance(got, str) else list(got or [])
            missing = [n for n in got if n not in names]
            if missing:
                raise _err(f"`{key}` names {missing[0]!r}, which is not a body; the bodies are "
                           f"{', '.join(names)}")
            chosen[key] = set(got)
        objs = [o for o in everything if (not chosen["bodies"] or o.Label in chosen["bodies"])
                and o.Label not in chosen["hide"]]
        if not objs:
            raise _err("`bodies` and `hide` leave nothing to draw")
        self.names = [o.Label for o in objs]
        look = dict(zip(names, looks.of(everything)))
        self.looks = [photo.Look(*look[n]) for n in self.names]
        self.solids = [render._Body(o) for o in objs]
        boxes = [s.box() for s in self.solids]
        self.deflection = mesh.deflection_of(boxes)
        self.meshes = [render._meshed(s, self.deflection) for s in self.solids]
        self.centres = np.array([[(b[i] + b[i + 3]) / 2 for i in range(3)] for b in boxes])
        self.low = np.min([b[:3] for b in boxes], axis=0)
        self.high = np.max([b[3:] for b in boxes], axis=0)


def _moved(m, matrix):
    """A mesh put through a 4 x 4 rigid motion (the mesh itself for none)."""
    if np.abs(matrix - np.eye(4)).max() < 1e-9:
        return m
    turn, shift = matrix[:3, :3].T, matrix[:3, 3]
    return (m[0] @ turn + shift, m[1] @ turn, m[2],
            m[3] @ turn + shift, m[4] @ turn + shift, m[5])


def _matrix(sixteen):
    return np.array(sixteen, dtype=float).reshape(4, 4)


def _cloud(shots, most=60000):
    """Points enough of every frame to fit the camera to."""
    each = max(200, most // len(shots))
    out = []
    for s in shots:
        for m in s.meshes:
            if len(m[0]):
                out += [m[0][::max(1, len(m[0]) * len(s.meshes) // each)],
                        m[0][m[0].argmin(axis=0)], m[0][m[0].argmax(axis=0)]]
    return np.concatenate(out)


class _Standing:
    """The light of a machine's frames. Most bodies stand still while one joint
    moves: their shadows are drawn once and shared by the frames they stand
    still in."""

    def __init__(self, kit, camera, quality, box):
        self.kit, self.camera, self.quality, self.box = kit, camera, quality, box
        self.kept, self.lock = OrderedDict(), threading.Lock()

    def lights(self, shot):
        still = tuple(i for i, (a, b) in enumerate(zip(shot.meshes, self.kit.meshes)) if a is b)
        moving = [m for i, m in enumerate(shot.meshes) if i not in set(still)]
        if not moving:
            moving = [shot.meshes[0]]
        under = None
        if still:
            with self.lock:
                under = self.kept.get(still)
                if under is None:
                    under = self.kept[still] = photo.lights_for(
                        [self.kit.meshes[i] for i in still], self.camera, self.quality, self.box)
                    while len(self.kept) > 3:
                        self.kept.popitem(last=False)
        return photo.lights_for(moving, self.camera, self.quality, self.box, under)


class _Shot:
    """One frame: the meshes, their looks, and the words on it."""

    def __init__(self, meshes, look, words="", azimuth=None):
        self.meshes, self.looks, self.words = meshes, look, words
        self.azimuth = azimuth


# ── the moves of an exploded view ───────────────────────────────────────────

def _apart(kit, amount):
    """How far each body goes: away from the middle of the design along its own
    direction from it, mostly along the axis it is farthest out on, so a stack
    opens as a stack. Bodies alike in place move alike."""
    middle = (kit.low + kit.high) / 2
    reach = np.maximum((kit.high - kit.low) / 2, 1e-6)
    out = (kit.centres - middle) / reach
    main = np.abs(out) == np.abs(out).max(axis=1, keepdims=True)
    return out * np.where(main, 1.0, 0.35) * reach * 1.1 * amount


# ── words and scales on the picture ─────────────────────────────────────────

def _font(size):
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()


def _write(picture, words, dark):
    draw = ImageDraw.Draw(picture)
    h = picture.size[1]
    if words:
        draw.text((int(h * 0.035), h - int(h * 0.035)), words, fill=(236, 238, 242) if dark else (44, 49, 58),
                  font=_font(max(13, int(h * 0.026))), anchor="ld")
    return picture


# ── each kind's frames ──────────────────────────────────────────────────────

def _joints():
    meta = model.meta()
    driven = {k["driven"] for k in meta["links"]}
    return {j["name"]: j for j in meta["joints"]
            if j.get("motion") in ("revolute", "cylindrical", "slider") and j["name"] not in driven}


def _span(record):
    low, high = record.get("min"), record.get("max")
    if low is None or high is None:
        return (0.0, 360.0) if record.get("motion") != "slider" else (0.0, 20.0)
    return float(low), float(high)


def _path(opts, joints):
    """The keyframes of a motion video: [(seconds, {joint: value})]."""
    keys = opts.get("path")
    if keys:
        if not isinstance(keys, list) or any(not isinstance(k, dict) for k in keys):
            raise _err("`path` is a list of poses, [{joint: deg or mm}, ...], gone through in order")
        per = float(opts.get("seconds") or min(MAX_VIDEO_S, 0.9 * len(keys))) / max(len(keys) - 1, 1)
        return [(i * per, k) for i, k in enumerate(keys)]
    asked = opts.get("joints")
    if isinstance(asked, str):
        asked = [asked]
    spans = {}
    for name in (asked or joints):
        if name not in joints:
            raise _err(f"no joint named {name!r} to move; the joints are "
                       f"{', '.join(joints) or 'none'} (a linked joint follows its driver)")
        given = asked[name] if isinstance(asked, dict) else None
        spans[name] = tuple(float(v) for v in given) if given else _span(joints[name])
    if not spans:
        raise _err("the design has no joint that moves")
    together = opts.get("together")
    if together is None:
        together = len(spans) > 10
    total = float(opts.get("seconds") or min(MAX_VIDEO_S, 4.0 if together else
                                             max(3.0, 1.6 * len(spans))))
    groups = [list(spans)] if together else [[n] for n in spans]
    each, out, t = total / len(groups), [(0.0, {})], 0.0
    for group in groups:
        full = all(spans[n] == (0.0, 360.0) for n in group)
        for share, pick in ([(1.0, 1)] if full else [(0.3, 1), (0.4, 0), (0.3, None)]):
            t += each * share
            out.append((t, {} if pick is None else {n: spans[n][pick] for n in group}))
        if full:
            out.append((t + 1e-6, {}))
    return out


def _between(keys, t):
    for (t0, a), (t1, b) in zip(keys, keys[1:]):
        if t <= t1 or b is keys[-1][1]:
            f = min(max((t - t0) / max(t1 - t0, 1e-9), 0.0), 1.0)
            f = _smooth(f) if t1 - t0 >= 0.4 else f     # poses close together are one movement
            return {n: a.get(n, 0.0) * (1 - f) + b.get(n, 0.0) * f for n in {**a, **b}}
    return dict(keys[-1][1])


def _unit_of(joints, name):
    return "mm" if joints.get(name, {}).get("motion") == "slider" else "°"


def _motion(kit, opts, count, said):
    joints = _joints()
    keys = _path(opts, joints)
    total = keys[-1][0]
    test = opts.get("collisions", True) is not False
    spent, hits, untested, shots, met = 0.0, {}, 0, [], []
    red = photo.Look(HIT, "plastic")
    n = count(total)
    for i in range(n):
        pose = _between(keys, total * i / max(n - 1, 1))
        ask = test and spent < TEST_S
        began = time.monotonic()
        got = posing.posed(pose, collisions=ask)
        spent += time.monotonic() - began if ask else 0.0
        untested += (test and not ask) or bool(got["untested"])
        bad = set()
        for row in got["collisions"]:
            bad |= {row["a"], row["b"]}
            hits.setdefault((row["a"], row["b"]), (pose, row["overlap_mm3"]))
        moved = [_moved(m, _matrix(got["moves"][b])) for m, b in zip(kit.meshes, kit.names)]
        live = [(k, v) for k, v in pose.items() if abs(v) > 0.05] or list(pose.items())[:1]
        words = "   ".join(f"{k} {v:.0f}{_unit_of(joints, k)}" for k, v in live[:3]) \
            + (f"   + {len(live) - 3} more" if len(live) > 3 else "")
        if bad:
            words += "   COLLISION"
            if not met:
                met.append(i)
        shots.append(_Shot(moved, [red if b in bad else k for b, k in zip(kit.names, kit.looks)],
                           words))
    if met:
        opts["moments"] = sorted({0, met[0], n // 2, n - 1})
    if test:
        for (a, b), (pose, v) in list(hits.items())[:8]:
            at = ", ".join(f"{k} = {x:.4g}" for k, x in pose.items() if abs(x) > 1e-6)
            said.append(f"COLLISION: {a} and {b} share {v:g} mm3 at {at or 'the pose as built'} "
                        f"(red in the video)")
        if not hits and untested < n:
            said.append(f"no collision in the {n - untested} poses drawn and tested (`simulate` "
                        f"`sweep` is the full test: it goes in finer steps)")
        if untested:
            said.append(f"{untested} of the {n} poses were NOT fully tested for collisions "
                        f"(the video's time limit for testing)")
    return shots, list(range(n)), total


def _which(kinds, opts, what):
    """The result that is asked for, else this design's last of *kinds*, not one of an older design."""
    asked = opts.get("result")
    if asked:
        return asked
    got, changed = field_keep.last(*kinds)
    if got is None:
        which = "`simulate` " + (" or ".join(f"`{QUERY.get(k, k)}`" for k in kinds) or "with a query that solves a field")
        raise _err(f"no {what} to show: run {which} on this "
                   f"design first. {field_draw.kept_words()}")
    if changed:
        raise _err(f"the design has changed since its last `simulate` `{QUERY.get(got.split('-')[0], got.split('-')[0])}`, "
                   f"so that result is not this design's: run it again, or name it (`result` \"{got}\") to see it as "
                   f"it was")
    return got


#: the query a kind of result comes from
QUERY = {"heat": "thermal", "fitted": "flow"}


class _Track:
    """Where every body is at each moment of a kept `motion` or `coupled`."""

    def __init__(self, id_):
        self.rec = rec = field_store.load(id_)
        f = self.facts = rec.facts
        if f["kind"] not in ("motion", "coupled"):
            raise _err(f"{id_} is of `{f['kind']}`, in which nothing moves with time")
        self.t = rec["t"].astype(float)
        self.joints = {j["name"]: j for j in model.meta()["joints"]}
        self.dofs = dict(zip(f["dofs"], rec["dofs"])) if f["kind"] == "motion" else {
            j: rec["series"][f["names"].index(n)] for j, n in f["joints"].items()}
        base = rec if f["kind"] == "motion" else field_store.load(f["dynamics"]) if f.get("dynamics") else None
        self.bases = {} if base is None else {b: base[f"base_{i}"].astype(float)
                                              for i, b in enumerate(base.facts["bases"])}
        self.base_t = None if base is None else base["t"].astype(float)
        self.subtree = {} if base is None else base.facts["subtree"]
        self.members = {}
        for o in model.bodies():
            part = model.part_of(o)
            self.members[o.Label] = part.Label if part is not None else f"loose:{o.Label}"

    def moves(self, when):
        """{body: 4 x 4} from as built to where it is at *when*, straight between the kept instants."""
        values = {}
        for dof, series in self.dofs.items():
            name = dof.split(":")[0]
            if name in self.joints and (":" not in dof or dof.endswith(":turn")
                                        or self.joints[name]["motion"] == "slider"):
                values.setdefault(name, float(np.interp(when, self.t, series)))
        moves = {b: _matrix(m) for b, m in posing.posed(values, collisions=False)["moves"].items()}
        for base, track in self.bases.items():
            k = int(np.argmin(np.abs(self.base_t - when)))
            x, y, z, w, i, j, q = track[k]
            turn = np.eye(4)
            turn[:3, :3] = [[1 - 2 * (j * j + q * q), 2 * (i * j - w * q), 2 * (i * q + w * j)],
                            [2 * (i * j + w * q), 1 - 2 * (i * i + q * q), 2 * (j * q - w * i)],
                            [2 * (i * q - w * j), 2 * (j * q + w * i), 1 - 2 * (i * i + j * j)]]
            turn[:3, 3] = x, y, z
            for body in moves:
                if self.members.get(body) in self.subtree.get(base, ()):
                    moves[body] = turn @ moves[body]
        return moves


def _replay(kit, opts, count, said):
    id_ = _which(("motion", "coupled"), opts, "motion")
    if field_keep.changed(id_):
        raise _err(f"the design has changed since {id_} was solved, so its bodies cannot be put where they were: "
                   f"run it again")
    track = _Track(id_)
    f, t = track.facts, track.t
    real = float(t[-1] - t[0])
    # what is longer than a video may be is shown whole, faster, unless a pace is asked for
    slow = float(opts.get("slow") or (1.0 if real <= MAX_VIDEO_S else 8.0 / real))
    pace = "" if slow == 1 else f"{slow:.3g}x slower" if slow > 1 else f"{1 / slow:.3g}x faster"
    total = min(MAX_VIDEO_S, max(real * slow, 0.2))
    n = count(total)
    spots = np.linspace(t[0], t[0] + total / slow, n)
    marks = _marks(opts, f, t, spots[-1])
    every = np.union1d(spots, [m[0] for m in marks])
    why = {m[0]: m[1] for m in marks}
    shots = []
    for when in every:
        moves = track.moves(when)
        shots.append(_Shot([_moved(m, moves[b]) for m, b in zip(kit.meshes, kit.names)], kit.looks,
                           f"t = {when - t[0]:.3g} s" + (f"   {pace}" if pace else "")
                           + (f"   {why[when]}" if why.get(when) else "")))
    said.append(f"{id_}, {total / slow:.3g} s of its {real:.3g} s, "
                + (pace or "in real time"))
    if f.get("status") not in (None, "measured", "MEASURED"):
        said.append(f"that simulation is {f['status']}, so what the video shows is no better")
    if f.get("doubts"):
        said.append(f"in doubt: {f['doubts'][0]}")
    if f.get("slides"):
        said.append("no friction with the table was stated, so the base slides and turns freely on "
                    "it: `base: \"fixed\"` holds it still, `table_friction` gives it a grip")
    opts["moments"] = [int(np.argmin(np.abs(every - m[0]))) for m in marks]
    return shots, [int(np.argmin(np.abs(every - s))) for s in spots], total


def _marks(opts, facts, t, end):
    """[(seconds, why)] of the instants the agent is shown: those it names, else the start, what
    happened, and the end."""
    asked = opts.get("at")
    if asked is not None:
        out = []
        for one in asked if isinstance(asked, list) else [asked]:
            when = {"start": float(t[0]), "end": float(end)}.get(one, one)
            if not isinstance(when, (int, float)) or not t[0] <= when <= end + 1e-9:
                raise _err(f"`at` is seconds from {t[0]:g} to {end:g}, \"start\" or \"end\", or a list of them")
            out.append((float(when), ""))
        return out
    rows = [(float(t[0]), "")]
    rows += [(float(e["t_s"]), e["what"]) for e in facts.get("events") or [] if t[0] <= e["t_s"] <= end]
    rows += [(float(v["passed_at_s"]), f"{v['of']} passes its limit") for v in facts.get("limits") or []
             if v.get("passed_at_s") is not None and v["passed_at_s"] <= end]
    if len(rows) == 1:
        rows += [(float(t[0] + (end - t[0]) * k / 4), "") for k in (1, 2, 3)]
    rows.append((float(end), ""))
    got = {}
    for when, words in sorted(rows):
        got[when] = ", ".join(w for w in (got.get(when), words) if w)
    keep = list(got.items())
    return keep if len(keep) <= 9 else [*keep[:8], keep[-1]]


def _carrier(id_, opts):
    """How a heated body is put where its joints had it, with the bodies that have no field in grey."""
    if not str(id_).startswith("coupled-") or field_keep.changed(id_):
        return None
    track = _Track(id_)
    heated = set(track.facts.get("heated") or ())
    if not track.dofs and not track.bases:
        return None
    hidden = [opts["hide"]] if isinstance(opts.get("hide"), str) else list(opts.get("hide") or [])
    rest = [] if opts.get("bodies") else [o.Label for o in model.bodies()
                                          if o.Label not in heated and o.Label not in hidden]
    kit = _Set({"bodies": rest}) if rest else None

    def at(source, t):
        moves = track.moves(t)
        return moves, [] if kit is None else [
            (_moved(m, moves[b]), photo.Look(field_draw.BODY, "matte")) for m, b in zip(kit.meshes, kit.names)]
    return at


def _field(kind, folder, opts, still, size):
    """`field`, and `stress` and `heat`, which are it with the usual choices made."""
    if kind == "field":
        opts["result"] = _which((), opts, "result")
    else:
        opts["result"] = _which((kind,), opts, f"{kind} result")
        opts["moved"] = True
    opts["size"] = size
    if opts.get("captions") is False:
        raise _err("a picture of a result keeps its scale and its words: leave out `captions`")

    def changed(source):
        return field_keep.changed(source.id, facts=source.facts)
    one = None if isinstance(opts["result"], (list, tuple)) else opts["result"]
    try:
        if still:
            listed = field_draw.expand(opts)
            if listed:
                opts["result"] = [i for i, _ in listed][:field_draw.MOST_PANELS]
            return field_draw.picture(opts, folder, changed,
                                      _carrier(one, opts) if one and opts.get("at") is not None else None)
        fps = 12 if one else 10
        return field_draw.video(opts, folder, fps, _carrier(one, opts) if one else None, changed)
    except field_store.FieldError as exc:
        raise _err(str(exc)) from None


def _graph(folder, opts, size):
    try:
        lines, limits, events, said = [], [], [], []
        ids = opts.get("result")
        logged = opts.get("logged")
        if ids is None and not logged:
            ids = _which(("motion", "coupled", "heat"), opts, "series")
        ids = [] if ids is None else [ids] if isinstance(ids, str) else list(ids)
        over = "time, s"
        for id_ in ids:
            some, lim, what, words = graphs.of_result(id_)
            for k in some if len(ids) + bool(logged) > 1 else ():
                k.name = f"{id_[-4:]}: {k.name}"
            lines += some
            limits += lim
            events += what if len(ids) == 1 else []
            said += words
        if logged:
            some, over_what = graphs.of_log(logged)
            if not some:
                raise _err("the script logged no numbers that make a line: `log(name, [t, value])` or "
                           "`log(name, {\"t\": .., ..})` as it goes")
            lines += some
            if not ids:
                over = ", ".join(sorted(over_what))
        chosen = graphs.choose(lines, opts.get("names"))
        path = os.path.join(folder, "0000.png")
        marked = events if opts.get("events", len(events) <= 4) else []
        told, size = graphs.draw(chosen, path, size, limits, marked, said, over, str(opts.get("caption") or ", ".join(ids)))
        left = [k.name for k in lines if k not in chosen]
        if left:
            told.append(f"not drawn: {', '.join(left[:40])}" + (f" and {len(left) - 40} more" if len(left) > 40 else ""))
        return {"frames": [path], "order": [0], "fps": 1, "size": list(size), "says": told + said, "still": True,
                "seconds": 0, "bodies": None, "tag": ""}
    except field_store.FieldError as exc:
        raise _err(str(exc)) from None


def _turn(shots, opts, count):
    """The one frame of *shots* seen from all the way round."""
    first, _ = _view(opts)
    total = float(opts.get("seconds") or 6.0)
    n = count(total)
    s = shots[0]
    return ([_Shot(s.meshes, s.looks, s.words, azimuth=first + 360.0 * i / n)
             for i in range(n)], list(range(n)), total)


def _view(opts):
    view = opts.get("view") or "hero"
    if isinstance(view, str):
        if view not in VIEWS:
            raise _err(f"no view {view!r}; the views are {', '.join(VIEWS)}, or [degrees about Z, "
                       f"degrees above the floor]")
        return VIEWS[view]
    try:
        azimuth, elevation = (float(v) for v in view)
    except (TypeError, ValueError):
        raise _err("`view` is a name or [degrees about Z, degrees above the floor]") from None
    return azimuth, max(-89.0, min(89.0, elevation))


# ── the request ─────────────────────────────────────────────────────────────

def _photo_shot(kit, opts, said):
    meshes, look = kit.meshes, kit.looks
    if opts.get("pose"):
        moves = posing.posed(opts["pose"], collisions=False)["moves"]
        meshes = [_moved(m, _matrix(moves[b])) for m, b in zip(meshes, kit.names)]
    if opts.get("section"):
        if opts.get("pose") or opts.get("explode"):
            raise _err("`section` is of the design as built: leave out `pose` and `explode`")
        boxes = [s.box() for s in kit.solids]
        sec = render._section(opts["section"], boxes, "iso")
        meshes, look = [], []
        for solid, k in zip(kit.solids, kit.looks):
            for m, is_cut in render._cut_arrays(solid.shape, sec, kit.deflection) or []:
                meshes.append(m)
                look.append(photo.Look(tuple(int(c * 0.72) for c in k.colour), "matte")
                            if is_cut else k)
        if not meshes:
            raise _err(f"nothing is on the kept side of {sec['axis']} = {sec['at']:g} mm")
        said.append(f"cut at {sec['axis']} = {sec['at']:g} mm; the cut faces are each body's "
                    f"colour, darker")
    if opts.get("explode"):
        amount = 1.0 if opts["explode"] is True else structural.number(opts["explode"], "explode",
                                                                        nonneg=True)
        meshes = _explode(kit, meshes, amount)
    return _Shot(meshes, look, str(opts.get("caption") or ""))


def _explode(kit, meshes, amount):
    out = []
    for m, away in zip(meshes, _apart(kit, amount)):
        t = np.eye(4)
        t[:3, 3] = away
        out.append(_moved(m, t))
    return out


def frames(kind, folder, options=None):
    """Draw *kind* into PNG files in *folder*: {frames, order, fps, size, says}."""
    if np is None or Image is None:
        raise _err("numpy or Pillow is missing in the kernel, so nothing can be drawn")
    if kind not in KINDS:
        raise _err(f"`show` draws {', '.join(KINDS)}, not {kind!r}")
    opts = dict(options or {})
    still = kind in ("photo", "graph") or bool(opts.get("still")) or (kind == "field" and not opts.get("video"))
    size = tuple(int(v) for v in opts.get("size") or ((1600, 1200) if still else (1280, 800)))
    if len(size) != 2 or not all(240 <= v <= 2400 for v in size):
        raise _err("`size` is [width, height], 240 to 2400 pixels each")
    size = tuple(v - v % 2 for v in size)                  # a video's sides are even
    backdrop = opts.get("backdrop") or "light"
    if backdrop not in photo.BACKDROPS:
        raise _err(f"`backdrop` is one of {', '.join(photo.BACKDROPS)}")
    if opts.get("seconds") is not None:
        opts["seconds"] = min(MAX_VIDEO_S, max(0.5, structural.number(opts["seconds"], "seconds",
                                                                      positive=True)))
    if kind == "graph":
        return _graph(folder, opts, (1500, 1000) if not opts.get("size") else size)
    if kind in ("field", "stress", "heat"):
        return _field(kind, folder, opts, still, size)
    azimuth, elevation = _view(opts)
    quality = photo.STILL if still else photo.FRAME
    said, floor = [], None
    kit = _Set(opts)

    fps = _fps(kit, size, quality, kind, opts) if not still else FPS

    def count(seconds):
        return max(2, int(round(seconds * fps)))
    if kind == "photo":
        shots, order = [_photo_shot(kit, opts, said)], [0]
    elif kind == "turntable":
        shots, order, _ = _turn([_photo_shot(kit, opts, said)], opts, count)
    elif kind == "explode":
        total = float(opts.get("seconds") or 5.0)
        n = max(6, count(total) // 3)
        shots = [_Shot(_explode(kit, kit.meshes, _smooth(i / (n - 1))), kit.looks)
                 for i in range(n)]
        order = [0] * (n // 4) + list(range(n)) + [n - 1] * (n // 2) + list(range(n - 1, -1, -1))
    elif kind == "motion":
        shots, order, _ = _motion(kit, opts, count, said)
        floor = float(kit.low[2])
    else:
        shots, order, _ = _replay(kit, opts, count, said)
        floor = float(kit.low[2])
    if still and len(shots) > 1:
        shots, order = [shots[-1]], [0]

    cloud = _cloud(shots)
    low, high = cloud.min(axis=0), cloud.max(axis=0)
    if floor is None:
        floor = float(low[2])
    turning = any(s.azimuth is not None for s in shots)
    if turning:                # one distance all the way round: the round it sweeps
        middle = (low + high) / 2
        r = float(np.hypot(cloud[:, 0] - middle[0], cloud[:, 1] - middle[1]).max())
        a = np.linspace(0, 2 * np.pi, 24, endpoint=False)
        cloud = np.concatenate([np.stack([middle[0] + r * np.cos(a), middle[1] + r * np.sin(a),
                                          np.full(24, z)], axis=1) for z in (low[2], high[2])])
    camera = photo.frame(cloud, azimuth, elevation, size=size)
    lights = photo.lights_for(shots[0].meshes, camera, quality) if turning else None
    standing = _Standing(kit, camera, quality, photo.corners_of(low, high)) \
        if kind in ("motion", "replay") and not still else None
    dark = backdrop == "dark"
    started = time.monotonic()

    def one(i):
        s = shots[i]
        cam = camera if s.azimuth is None else photo.frame(cloud, s.azimuth, elevation, size=size)
        picture = photo.draw(s.meshes, s.looks, cam, floor=floor, backdrop=backdrop, quality=quality,
                             lights=standing.lights(s) if standing else lights,
                             edges=0.35)
        if opts.get("captions") is not False:
            _write(picture, s.words, dark)
        path = os.path.join(folder, f"{i:04d}.png")
        picture.save(path, "PNG", compress_level=1)
        return path
    if still:
        paths = [one(0)]
    else:                       # a few frames beside each other; each is threaded too
        with ThreadPoolExecutor(3) as pool:
            paths = list(pool.map(one, range(len(shots))))
    return {"frames": paths, "order": order, "fps": fps, "size": list(size), "says": said,
            "still": still, "seconds": round(time.monotonic() - started, 2), "bodies": kit.names,
            **({"moments": opts["moments"]} if opts.get("moments") else {})}


def _fps(kit, size, quality, kind, opts):
    """Frames a second that `BUDGET_S` allows, from the cost of one frame."""
    camera = photo.frame(photo.corners_of(kit.low, kit.high), size=size)
    began = time.monotonic()
    photo.draw(kit.meshes, kit.looks, camera, quality=quality)
    each = (time.monotonic() - began) / 1.8           # three at once are not three times faster
    seconds = {"explode": 1.7}.get(kind, float(opts.get("seconds") or 6.0))
    if kind == "motion" and not opts.get("seconds"):
        seconds = min(MAX_VIDEO_S, max(3.0, 1.6 * len(_joints())))
    return max(8, min(FPS, int(BUDGET_S / max(each * seconds, 1e-6))))


def handle_request(request):
    got = frames(request.get("what"), request["folder"], request.get("options"))
    return {"status": "success", "stdout": "", "error": None, "state": {},
            "render_updated": False, "visual": got}
