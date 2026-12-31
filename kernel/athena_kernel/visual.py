"""Pictures and videos for the person: `show`.

One request draws one thing, as frames the harness puts together (`visuals.py`):

  photo      the design in its colours, from any side, posed, opened up or cut
  turntable  the camera going once round it
  motion     its joints moving, each frame tested for bodies running into each other
  explode    the design coming apart into its bodies
  stress     the last `simulate("stress")` on the part, colours and movement
  heat       the last `simulate("thermal")`, colours
  replay     the last `simulate("motion")`, the machine as the engine moved it

Nothing here changes the design, and nothing is made up: poses are `posing`'s, a
collision is what `sweep` calls one, and a result is the one last computed, said
to be out of date when the bodies have changed since.
"""
import os
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from . import mechanics  # noqa: F401  (before `posing`: each names the other)
from . import kept_results, looks, mesh, model, photo, posing, render, structural

try:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
except Exception:                        # pragma: no cover - bundle has both
    np = Image = None

KINDS = ("photo", "turntable", "motion", "explode", "stress", "heat", "replay")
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

    def __init__(self, meshes, look, words="", colours=None, azimuth=None):
        self.meshes, self.looks, self.words = meshes, look, words
        self.colours, self.azimuth = colours, azimuth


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


# ── a result on the part ────────────────────────────────────────────────────

def _ramp(t):
    """Blue, cyan, green, yellow, red for 0 to 1 (sRGB, 0 to 1)."""
    stops = np.array([[0.16, 0.26, 0.72], [0.10, 0.62, 0.86], [0.30, 0.78, 0.46],
                      [0.98, 0.83, 0.22], [0.96, 0.47, 0.15], [0.80, 0.12, 0.16]])
    t = np.clip(np.asarray(t, dtype=float), 0, 1) * (len(stops) - 1)
    i = np.minimum(t.astype(int), len(stops) - 2)
    f = (t - i)[:, None]
    return stops[i] * (1 - f) + stops[i + 1] * f


class _Skin:
    """The surface of an analysed mesh: one vertex per node and face, so an
    edge between two faces stays sharp."""

    def __init__(self, got):
        tri6 = np.array(got["tris"], dtype=np.int64)
        face = np.array(got["surfaces"], dtype=np.int64) if len(got["surfaces"]) == len(tri6) \
            else np.arange(len(tri6))
        t = np.concatenate([tri6[:, [0, 3, 5]], tri6[:, [3, 1, 4]],
                            tri6[:, [5, 4, 2]], tri6[:, [3, 4, 5]]])
        nodes = np.array(got["nodes"], dtype=float)
        key = np.repeat(np.tile(face, 4), 3) * len(nodes) + t.ravel()
        only, back = np.unique(key, return_inverse=True)
        self.node = only % len(nodes)
        self.tris = back.reshape(-1, 3)
        self.at = nodes[self.node]
        self.u = None if got["u"] is None else np.array(got["u"], dtype=float)[self.node]
        self.values = np.array(got["values"], dtype=float)[self.node]
        # the borders of the faces: an edge that one triangle of a face has
        e = np.sort(np.concatenate([self.tris[:, [0, 1]], self.tris[:, [1, 2]],
                                    self.tris[:, [2, 0]]]), axis=1)
        pairs, count = np.unique(e, axis=0, return_counts=True)
        self.border = pairs[count == 1]

    def mesh(self, scale=0.0):
        p = self.at if self.u is None or not scale else self.at + self.u * scale
        c = p[self.tris]
        n = np.cross(c[:, 1] - c[:, 0], c[:, 2] - c[:, 0])
        normal = np.zeros_like(p)
        for i in range(3):
            np.add.at(normal, self.tris[:, i], n)
        normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)
        return (p, normal, self.tris, p[self.border[:, 0]], p[self.border[:, 1]], False)


# ── words and scales on the picture ─────────────────────────────────────────

def _font(size):
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()


def _write(picture, words, dark, scale=None):
    draw = ImageDraw.Draw(picture)
    w, h = picture.size
    ink = (236, 238, 242) if dark else (44, 49, 58)
    pad, size = int(h * 0.035), max(13, int(h * 0.026))
    if words:
        draw.text((pad, h - pad), words, fill=ink, font=_font(size), anchor="ld")
    if scale:
        title, low, high = scale
        tall, wide = int(h * 0.42), max(10, int(w * 0.013))
        x, y = w - pad - int(w * 0.07) - wide, (h - tall) // 2
        bar = (_ramp(np.linspace(1, 0, tall)) * 255).astype(np.uint8)
        picture.paste(Image.fromarray(np.repeat(bar[:, None], wide, axis=1), "RGB"), (x, y))
        small = _font(max(12, int(h * 0.021)))
        for i in range(5):
            v = high + (low - high) * i / 4
            draw.text((x + wide + 8, y + tall * i // 4), f"{v:.4g}", fill=ink, font=small,
                      anchor="lm")
        draw.text((x + wide, y - int(h * 0.03)), title, fill=ink, font=small, anchor="rd")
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
    spent, hits, untested, shots = 0.0, {}, 0, []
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
        shots.append(_Shot(moved, [red if b in bad else k for b, k in zip(kit.names, kit.looks)],
                           words))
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


def moves_at(got, when):
    """Where each body of a kept motion is at time `when`, as 4x4 matrices."""
    t = np.array(got["t_s"], dtype=float)
    joints = {j["name"]: j for j in model.meta()["joints"]}
    values = {}
    for dof, series in got["joints"].items():
        name = dof.split(":")[0]
        if name in joints and (":" not in dof or dof.endswith(":turn") or joints[name]["motion"] == "slider"):
            values.setdefault(name, float(np.interp(when, t, np.array(series, dtype=float))))
    moves = {b: _matrix(m) for b, m in posing.posed(values, collisions=False)["moves"].items()}
    members = {}
    for o in model.bodies():
        part = model.part_of(o)
        members[o.Label] = part.Label if part is not None else f"loose:{o.Label}"
    k = int(np.argmin(np.abs(t - when)))
    for base, track in got["bases"].items():
        x, y, z, w, i, j, q = track[k]
        turn = np.eye(4)
        turn[:3, :3] = [[1 - 2 * (j * j + q * q), 2 * (i * j - w * q), 2 * (i * q + w * j)],
                        [2 * (i * j + w * q), 1 - 2 * (i * i + q * q), 2 * (j * q - w * i)],
                        [2 * (i * q - w * j), 2 * (j * q + w * i), 1 - 2 * (i * i + j * j)]]
        turn[:3, 3] = x, y, z
        for body in moves:
            if members.get(body) in got["subtree"].get(base, ()):
                moves[body] = turn @ moves[body]
    return moves


def _replay(kit, opts, count, said):
    got, changed = kept_results.last("motion")
    if got is None:
        raise _err("no motion to replay: run `simulate` `motion` on this design first")
    if changed:
        raise _err("the design has changed since its last `simulate` `motion`, so that motion is not "
                   "this design's: run it again, then replay it")
    t = np.array(got["t_s"], dtype=float)
    slow = float(opts.get("slow") or 1.0)
    real = float(t[-1] - t[0])
    total = min(MAX_VIDEO_S, max(real * slow, 0.2))
    n = count(total)
    shots = []
    for when in np.linspace(t[0], t[0] + total / slow, n):
        moves = moves_at(got, when)
        shots.append(_Shot([_moved(m, moves[b]) for m, b in zip(kit.meshes, kit.names)], kit.looks,
                           f"t = {when - t[0]:.2f} s" + (f"   {slow:g}x slower" if slow != 1 else "")))
    said.append(f"the last `simulate` `motion`, {total / slow:.3g} s of its {real:.3g} s, "
                + ("in real time" if slow == 1 else f"{slow:g} times slower"))
    if got.get("status") not in (None, "measured"):
        said.append(f"that simulation is {got['status']}, so what the video shows is no better")
    if got.get("slides"):
        said.append("no friction with the table was stated, so the base slides and turns freely on "
                    "it: `base: \"fixed\"` holds it still, `table_friction` gives it a grip")
    return shots, list(range(n)), total


def _result(kind, opts, count, said, still):
    got, changed = kept_results.last(kind)
    query = {"stress": "stress", "heat": "thermal"}[kind]
    if got is None:
        raise _err(f"no {kind} result to show: run `simulate` `{query}` on this design first")
    if changed:
        raise _err(f"the design has changed since its last `simulate` `{query}`, so that result is not "
                   f"this design's: run it again, then show it")
    skin = _Skin(got)
    peak, least = float(skin.values.max()), float(skin.values.min())
    top = float(np.percentile(skin.values, 99.7)) if kind == "stress" else peak
    if kind == "stress":
        least, top = 0.0, max(top, 1e-9)
        title, unit = "MPa", "MPa"
    else:
        top = max(top, least + 1e-9)
        title, unit = "°C", "°C"
    scale, moved = 0.0, ""
    if skin.u is not None:
        reach = float(np.linalg.norm(skin.at.max(axis=0) - skin.at.min(axis=0)))
        most = float(np.linalg.norm(skin.u, axis=1).max())
        if most > 0:
            asked = opts.get("exaggerate")
            scale = structural.number(asked, "exaggerate", nonneg=True) if asked is not None \
                else max(1.0, float(f"{0.06 * reach / most:.1g}"))
            moved = f"   moves {most:.3g} mm, drawn {scale:g}x"
    words = f"{'von Mises stress, peak' if kind == 'stress' else 'hottest'} {peak:.4g} {unit}{moved}"
    look = [photo.Look((200, 200, 200), "matte")]

    def shot(f):
        value = skin.values * f if kind == "stress" else skin.values
        return _Shot([skin.mesh(scale * f)], look, words,
                     colours={0: _ramp((value - least) / (top - least))})
    if kind == "stress":
        said.append(f"peak von Mises {peak:.4g} MPa on the surface" + (
            f" (colours stop at {top:.4g} MPa; the hottest spots are above it)" if top < peak * 0.97
            else "") + (f"; movement drawn {scale:g} times larger than it is" if scale else ""))
    else:
        said.append(f"{least:.4g} to {peak:.4g} °C on the surface")
    legend = (title, least, top)
    if still:
        return [shot(1.0)], [0], 0.0, legend
    if kind == "heat" or not scale:
        shots, order, total = _turn([shot(1.0)], opts, count)
        return shots, order, total, legend
    total = float(opts.get("seconds") or 4.0)
    n = max(8, count(total) // 3)
    shots = [shot(_smooth(i / (n - 1))) for i in range(n)]
    order = list(range(n)) + [n - 1] * (n // 2) + list(range(n - 1, -1, -1)) + [0] * (n // 4)
    return shots, order, total, legend


def _turn(shots, opts, count):
    """The one frame of *shots* seen from all the way round."""
    first, _ = _view(opts)
    total = float(opts.get("seconds") or 6.0)
    n = count(total)
    s = shots[0]
    return ([_Shot(s.meshes, s.looks, s.words, s.colours, azimuth=first + 360.0 * i / n)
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
    still = kind == "photo" or bool(opts.get("still"))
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
    azimuth, elevation = _view(opts)
    quality = photo.STILL if still else photo.FRAME
    said, legend, floor = [], None, None
    kit = None if kind in ("stress", "heat") else _Set(opts)

    fps = _fps(kit, size, quality, kind, opts) if not still else FPS

    def count(seconds):
        return max(2, int(round(seconds * fps)))
    if kind == "photo":
        shots, order = [_photo_shot(kit, opts, said)], [0]
    elif kind in ("stress", "heat"):
        shots, order, _, legend = _result(kind, opts, count, said, still)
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
                             vertex_colours=s.colours,
                             lights=standing.lights(s) if standing else lights,
                             edges=0.35 if s.colours is None else 0.25)
        if opts.get("captions") is not False:
            _write(picture, s.words, dark, legend)
        path = os.path.join(folder, f"{i:04d}.png")
        picture.save(path, "PNG", compress_level=1)
        return path
    if still:
        paths = [one(0)]
    else:                       # a few frames beside each other; each is threaded too
        with ThreadPoolExecutor(3) as pool:
            paths = list(pool.map(one, range(len(shots))))
    return {"frames": paths, "order": order, "fps": fps, "size": list(size), "says": said,
            "still": still, "seconds": round(time.monotonic() - started, 2),
            "bodies": kit.names if kit else None}


def _fps(kit, size, quality, kind, opts):
    """Frames a second that `BUDGET_S` allows, from the cost of one frame."""
    if kit is None:
        return FPS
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
