#!/usr/bin/env python3
"""Trace the Intuition CAD mascot's silhouette into cubic Bezier paths (MAX-21).

    python3 tools/trace_character.py tools/character.png --swift gui/Sources/AthenaApp/CharacterGeometry.swift --check

Pure Python with Pillow, so it runs on a fresh clone. The picture is a soft
black-on-transparent silhouette; every contour here is a marching-squares
crossing of the picture's own grey values (so it lands between pixels, not on
them), fitted with Schneider's cubic Bezier algorithm to within `TOLERANCE`
source pixels, with the corners found by turning angle kept as corners.

Three pieces come out, because the loader animates them apart:

  body    the cloud body and both feet, the fist, eyes filled in
  hammer  the handle above the fist and the head: it turns about the fist
  eyes    the two pill cut-outs, each its own closed path (they blink)

The hammer is cut from the body where its handle enters the fist (`CUT_Y`)
and overlaps the fist down to `OVERLAP_Y`, so it can turn about `PIVOT` with
black over black and no seam. Coordinates written out are unit coordinates:
x across the whole figure is 0...1, y is scaled the same, so the figure is
as tall as its aspect ratio says (about 0.81).

The Swift file is generated: do not edit it by hand, run this.
"""
import math
import sys
from PIL import Image, ImageDraw

TOLERANCE = 1.2          # max distance from the fitted curve to the contour, source px
CORNER_ANGLE = 58.0      # degrees of turn within CORNER_SPAN px of arc that make a corner
CORNER_SPAN = 14
CUT_Y = 642              # the handle leaves the fist here (source px)
OVERLAP_Y = 668          # the hammer piece reaches this far into the fist
FIST_X = 845             # ...and only the part of the fist right of this
PIVOT = (888.0, 668.0)   # the hammer turns about this point, source px
HEAD_SEED = (1000, 470)  # a pixel inside the hammer head
LEVEL = 0.5              # darkness at which the contour is drawn


def load(path):
    im = Image.open(path).convert("RGBA")
    bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
    bg.alpha_composite(im)
    return bg.convert("L")


# --- the three fields -------------------------------------------------------

def fields(grey):
    w, h = grey.size
    dark = grey.point(lambda v: 255 - v)                       # 255 = ink
    ink = grey.point(lambda v: 255 if v < 128 else 0)
    # Eyes: the background components that touch no edge, i.e. the holes.
    bgm = ink.point(lambda v: 255 - v)
    outer = bgm.copy()
    ImageDraw.floodfill(outer, (0, 0), 128)
    holes = outer.point(lambda v: 255 if v == 255 else 0)      # background not reached
    # The hammer: the head component above CUT_Y, plus the handle's foot in the fist.
    above = ink.copy()
    ImageDraw.Draw(above).rectangle([0, CUT_Y, w, h], fill=0)
    ImageDraw.floodfill(above, HEAD_SEED, 128)
    head = above.point(lambda v: 255 if v == 128 else 0)
    foot = ink.copy()
    d = ImageDraw.Draw(foot)
    d.rectangle([0, 0, w, CUT_Y - 1], fill=0)
    d.rectangle([0, OVERLAP_Y, w, h], fill=0)
    d.rectangle([0, 0, FIST_X - 1, h], fill=0)
    hammer_mask = Image.composite(Image.new("L", (w, h), 255), foot, head)
    # Grey fields in 0...255, ink high. Masks cut the field so the crossing of
    # a cut edge is a clean line; the picture's own softness gives the rest.
    def mul(a, mask):
        return Image.composite(a, Image.new("L", a.size, 0), mask)
    # The body: the picture without the hammer above the fist, eyes filled in.
    body_dark = mul(dark, head.point(lambda v: 0 if v else 255))
    body = Image.composite(Image.new("L", (w, h), 255), body_dark, holes)
    hammer = mul(dark, hammer_mask)
    eyes = mul(Image.eval(dark, lambda v: 255 - v), holes)
    return body, hammer, eyes, holes


# --- marching squares -------------------------------------------------------

def contours(field, level=LEVEL * 255):
    """Closed loops of the level set of *field* (PIL "L"), as float (x, y) lists."""
    w, h = field.size
    px = field.load()
    segs = {}
    def cross(x0, y0, x1, y1):
        a, b = px[x0, y0], px[x1, y1]
        t = (level - a) / (b - a)
        return (x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)
    # Edge-key for stitching: the integer edge a crossing sits on.
    for y in range(h - 1):
        for x in range(w - 1):
            a, b, c, d = px[x, y], px[x + 1, y], px[x + 1, y + 1], px[x, y + 1]
            idx = (a > level) | ((b > level) << 1) | ((c > level) << 2) | ((d > level) << 3)
            if idx in (0, 15):
                continue
            top, right, bot, left = ((x, y, 0), (x + 1, y, 1), (x, y + 1, 0), (x, y, 1))
            table = {1: [(left, top)], 2: [(top, right)], 3: [(left, right)], 4: [(right, bot)],
                     5: [(left, top), (right, bot)], 6: [(top, bot)], 7: [(left, bot)],
                     8: [(bot, left)], 9: [(bot, top)], 10: [(top, left), (bot, right)],
                     11: [(bot, right)], 12: [(right, left)], 13: [(right, top)], 14: [(top, left)]}
            for p, q in table[idx]:
                segs.setdefault(p, []).append(q)
    def point(e):
        x, y, horiz_is_vert = e
        return cross(x, y, x + 1, y) if horiz_is_vert == 0 else cross(x, y, x, y + 1)
    loops, seen = [], set()
    for start in list(segs):
        if start in seen:
            continue
        loop, cur = [], start
        while cur not in seen:
            seen.add(cur)
            loop.append(point(cur))
            nxt = segs.get(cur)
            if not nxt:
                break
            cur = nxt[0]
        if len(loop) > 20:
            loops.append(loop)
    return loops


# --- Schneider's cubic Bezier fit --------------------------------------------

def _sub(a, b): return (a[0] - b[0], a[1] - b[1])
def _add(a, b): return (a[0] + b[0], a[1] + b[1])
def _mul(a, s): return (a[0] * s, a[1] * s)
def _dot(a, b): return a[0] * b[0] + a[1] * b[1]
def _len(a): return math.hypot(a[0], a[1])
def _unit(a):
    n = _len(a)
    return (a[0] / n, a[1] / n) if n else (0.0, 0.0)

def _bez(c, t):
    s = 1 - t
    return (s**3*c[0][0] + 3*s*s*t*c[1][0] + 3*s*t*t*c[2][0] + t**3*c[3][0],
            s**3*c[0][1] + 3*s*s*t*c[1][1] + 3*s*t*t*c[2][1] + t**3*c[3][1])

def _bez1(c, t):
    s = 1 - t
    return tuple(3*s*s*(c[1][i]-c[0][i]) + 6*s*t*(c[2][i]-c[1][i]) + 3*t*t*(c[3][i]-c[2][i]) for i in (0, 1))

def _bez2(c, t):
    s = 1 - t
    return tuple(6*s*(c[2][i]-2*c[1][i]+c[0][i]) + 6*t*(c[3][i]-2*c[2][i]+c[1][i]) for i in (0, 1))

def _params(pts):
    u = [0.0]
    for i in range(1, len(pts)):
        u.append(u[-1] + _len(_sub(pts[i], pts[i-1])))
    return [v / u[-1] for v in u]

def _generate(pts, u, t1, t2):
    p0, p3 = pts[0], pts[-1]
    a1 = [_mul(t1, 3*(1-t)**2*t) for t in u]
    a2 = [_mul(t2, 3*(1-t)*t*t) for t in u]
    c00 = c01 = c11 = 0.0
    x0 = x1 = 0.0
    for i, t in enumerate(u):
        c00 += _dot(a1[i], a1[i]); c01 += _dot(a1[i], a2[i]); c11 += _dot(a2[i], a2[i])
        b0, b1, b2, b3 = (1-t)**3, 3*(1-t)**2*t, 3*(1-t)*t*t, t**3
        tmp = _sub(pts[i], _add(_add(_mul(p0, b0 + b1), _mul(p3, b2 + b3)), (0, 0)))
        x0 += _dot(a1[i], tmp); x1 += _dot(a2[i], tmp)
    det = c00*c11 - c01*c01
    seg = _len(_sub(p3, p0))
    if abs(det) > 1e-12:
        al, ar = (x0*c11 - x1*c01) / det, (c00*x1 - c01*x0) / det
    else:
        al = ar = 0.0
    if al < 1e-6*seg or ar < 1e-6*seg:
        al = ar = seg / 3
    return [p0, _add(p0, _mul(t1, al)), _add(p3, _mul(t2, ar)), p3]

def _reparam(c, pts, u):
    out = []
    for p, t in zip(pts, u):
        d = _sub(_bez(c, t), p); d1 = _bez1(c, t); d2 = _bez2(c, t)
        num = _dot(d, d1); den = _dot(d1, d1) + _dot(d, d2)
        out.append(t - num/den if abs(den) > 1e-12 else t)
    return out

def _error(c, pts, u):
    worst, at = 0.0, len(pts) // 2
    for i, (p, t) in enumerate(zip(pts, u)):
        e = _len(_sub(_bez(c, t), p))
        if e > worst:
            worst, at = e, i
    return worst, at

def fit(pts, t1, t2, tol):
    if len(pts) == 2:
        d = _len(_sub(pts[1], pts[0])) / 3
        return [[pts[0], _add(pts[0], _mul(t1, d)), _add(pts[1], _mul(t2, d)), pts[1]]]
    u = _params(pts)
    c = _generate(pts, u, t1, t2)
    err, at = _error(c, pts, u)
    if err < tol:
        return [c]
    if err < tol * 4:
        for _ in range(8):
            u = _reparam(c, pts, u)
            c = _generate(pts, u, t1, t2)
            err, at = _error(c, pts, u)
            if err < tol:
                return [c]
    at = min(max(at, 1), len(pts) - 2)
    tc = _unit(_sub(pts[at-1], pts[at+1]))
    return fit(pts[:at+1], t1, tc, tol) + fit(pts[at:], _mul(tc, -1), t2, tol)


def corners(loop):
    """Indexes where the contour turns sharply within CORNER_SPAN px of arc."""
    n = len(loop)
    cum = [0.0]
    for i in range(1, n + 1):
        cum.append(cum[-1] + _len(_sub(loop[i % n], loop[i-1])))
    def at(i, back):
        j = i
        step = -1 if back else 1
        while abs(cum[j % n if j >= 0 else j] - cum[i]) < CORNER_SPAN and abs(j - i) < n // 2:
            j += step
        return loop[j % n]
    turns = []
    for i in range(n):
        a, b = _sub(loop[i], at(i, True)), _sub(at(i, False), loop[i])
        if _len(a) == 0 or _len(b) == 0:
            turns.append(0.0); continue
        cosv = max(-1, min(1, _dot(a, b) / (_len(a) * _len(b))))
        turns.append(math.degrees(math.acos(cosv)))
    out = []
    for i in range(n):
        if turns[i] >= CORNER_ANGLE and all(turns[i] >= turns[(i+k) % n] for k in range(-CORNER_SPAN, CORNER_SPAN + 1)):
            out.append(i)
    return out


def fit_loop(loop, tol=TOLERANCE):
    """A closed loop as a list of cubic segments [p0, c1, c2, p3]."""
    n = len(loop)
    cs = corners(loop)
    if not cs:
        cs = [0]
        smooth_start = True
    else:
        smooth_start = False
    segs = []
    for k, s in enumerate(cs):
        e = cs[(k + 1) % len(cs)]
        run = [loop[(s + j) % n] for j in range(((e - s) % n or n) + 1)]
        if len(run) < 3:
            continue
        if smooth_start and len(cs) == 1:
            t1 = _unit(_sub(run[1], loop[(s - 1) % n]))
            t2 = _unit(_sub(loop[(s + 1) % n], run[-2]))
        else:
            t1 = _unit(_sub(run[min(4, len(run)-1)], run[0]))
            t2 = _unit(_sub(run[max(-5, -len(run))], run[-1]))
        segs += fit(run, t1, t2, tol)
    return segs


# --- output -----------------------------------------------------------------

def flatten(segs, steps=12):
    pts = []
    for c in segs:
        for i in range(steps):
            pts.append(_bez(c, i / steps))
    return pts


def trace(path):
    grey = load(path)
    body, hammer, eyes, holes = fields(grey)
    bbox = grey.point(lambda v: 255 if v < 128 else 0).getbbox()
    x0, y0, x1, y1 = bbox
    scale = float(x1 - x0)
    def unit(p):
        return ((p[0] - x0) / scale, (p[1] - y0) / scale)
    out = {}
    for name, field in (("body", body), ("hammer", hammer), ("eyes", eyes)):
        loops = [l for l in contours(field)]
        loops.sort(key=lambda l: -len(l))
        if name != "eyes":
            loops = loops[:1]
        out[name] = [[[unit(p) for p in c] for c in fit_loop(l)] for l in loops]
        print(f"{name}: {len(loops)} loop(s), {sum(len(l) for l in out[name])} curves", file=sys.stderr)
    meta = {"aspect": (y1 - y0) / scale, "pivot": unit(PIVOT), "bbox": bbox, "scale": scale, "origin": (x0, y0)}
    return out, meta, grey


def mask_of(paths, size, origin, scale, which=None):
    m = Image.new("L", size, 0)
    d = ImageDraw.Draw(m)
    for segs in paths:
        pts = [(origin[0] + p[0] * scale, origin[1] + p[1] * scale) for p in flatten(segs, 16)]
        d.polygon(pts, fill=255)
    return m


def score(out, meta, grey):
    """Intersection over union of the fitted figure against the picture."""
    size = grey.size
    sil = mask_of(out["body"] + out["hammer"], size, meta["origin"], meta["scale"])
    d = ImageDraw.Draw(sil)
    for segs in out["eyes"]:
        pts = [(meta["origin"][0] + p[0]*meta["scale"], meta["origin"][1] + p[1]*meta["scale"]) for p in flatten(segs, 16)]
        d.polygon(pts, fill=0)
    ink = grey.point(lambda v: 255 if v < 128 else 0)
    a, b = sil.load(), ink.load()
    inter = union = 0
    for y in range(size[1]):
        for x in range(size[0]):
            p, q = a[x, y] > 127, b[x, y] > 127
            inter += p and q; union += p or q
    return inter / union


def swift(out, meta):
    def pathlit(loops):
        lines = []
        for segs in loops:
            lines.append("            [")
            for c in segs:
                lines.append("                [" + ", ".join(f"{p[0]:.5f}, {p[1]:.5f}" for p in c) + "],")
            lines.append("            ],")
        return "\n".join(lines)
    s = ["// Generated by tools/trace_character.py from the mascot picture. Do not edit by hand:",
         "// run the script. Unit coordinates: x across the figure is 0...1, y in the same scale",
         "// (the figure is `aspect` tall). Each curve is p0.x, p0.y, c1.x, c1.y, c2.x, c2.y, p3.x, p3.y.",
         "", "nonisolated enum CharacterGeometry {",
         f"    static let aspect = {meta['aspect']:.5f}",
         "    /// The hammer turns about this point, where its handle enters the fist.",
         f"    static let pivot = (x: {meta['pivot'][0]:.5f}, y: {meta['pivot'][1]:.5f})"]
    for name in ("body", "hammer", "eyes"):
        s.append("    /// Closed loops of cubic segments.")
        s.append(f"    static let {name}: [[[Double]]] = [")
        s.append(pathlit(out[name]))
        s.append("    ]")
    s.append("}")
    return "\n".join(s) + "\n"


if __name__ == "__main__":
    args = sys.argv[1:]
    src = args[0]
    out, meta, grey = trace(src)
    if "--swift" in args:
        open(args[args.index("--swift") + 1], "w").write(swift(out, meta))
    if "--check" in args:
        print(f"IoU against the picture: {score(out, meta, grey):.4f}", file=sys.stderr)
