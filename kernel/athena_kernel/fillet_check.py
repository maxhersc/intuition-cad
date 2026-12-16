"""What a failed fillet or chamfer would have needed, measured on a copy.

KERNEL_FAILURES.md (2026-12-15): the fillet is the kernel's largest failure in
both the October runs and the benchmark. Rebuilt on FreeCAD 1.1.4, the four
failed `round_edges` calls of the benchmark were four different things: some
edges that cannot take the size alone, pairs of edges that each take it alone
and not together, and a solid that was invalid BEFORE the fillet. Each
refusal said the same unmeasured sentence ("under half the thinnest wall").

`diagnose` tries the asked size on the asked edges in smaller sets, on the
shape it was given (an OCC fillet makes a new shape; nothing here touches the
design), and says what it found. It APPLIES NOTHING: a smaller radius, fewer
edges or a mended solid is a different part, so it is named for the caller to
choose. Every test is bounded by one time limit, and what the limit cut is
said. Retrying the same edges at the same size in another order or in groups
was measured on the two benchmark cases that fail only in combination and
built neither (KERNEL_FAILURES.md, "Stage 2"), so it is not tried.
"""
from __future__ import annotations

import itertools
import math
import time

import Part

from . import helpers

#: Seconds all the trial fillets of one diagnosis may take together.
BUDGET_S = 8.0
#: At most this many edges are tried one by one.
MAX_SINGLE = 40
#: At most this many failing edges (or pairs) are named.
MAX_NAMED = 6
#: Fractions of the asked size tried for the whole selection, largest first.
SMALLER = (0.8, 0.6, 0.45, 0.3, 0.15)


def takes(shape, kind, size, edges):
    """Whether *edges* of *shape* take a *kind* ('fillet' or 'chamfer') of
    *size*: no raise, a valid result, and as many solids as went in."""
    if not edges:
        return False
    try:
        out = (shape.makeFillet(float(size), edges) if kind == "fillet"
               else shape.makeChamfer(float(size), edges))
    except Exception:
        return False
    return (not out.isNull() and out.isValid()
            and len(out.Solids) == len(shape.Solids))


def where(edge):
    """An edge, said so a person can find it: its middle and its length."""
    try:
        mid = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2.0)
    except Exception:
        mid = edge.BoundBox.Center
    return f"({mid.x:.1f}, {mid.y:.1f}, {mid.z:.1f}) length {edge.Length:.1f}"


def _seam(shape, edge):
    """An edge that bounds one face only (the seam of a cylinder): there is
    nothing to round there, and alone it never takes a fillet."""
    faces = []
    for face in shape.ancestorsOfType(edge, Part.Face):
        if not any(face.isSame(f) for f in faces):
            faces.append(face)
    return len(faces) < 2


def _mm(v):
    return f"{v:g}"


def largest(shape, kind, size, edges, deadline=None):
    """The largest of `SMALLER` x *size* (to 0.05 mm) that takes all *edges*,
    or None, and the sizes tried."""
    tried = []
    for f in SMALLER:
        if deadline is not None and time.monotonic() > deadline:
            break
        cand = math.floor(size * f * 20.0) / 20.0
        if cand < 0.05 or cand >= size or cand in tried:
            continue
        tried.append(cand)
        if takes(shape, kind, cand, edges):
            return cand, tried
    return None, tried


def diagnose(shape, kind, size, edges, budget_s=BUDGET_S, smaller=True):
    """Sentences saying why *edges* of *shape* did not take *size*, measured
    on copies. Applies nothing. *smaller* False leaves out the search for a
    smaller size (a caller that already searched)."""
    word = "radius" if kind == "fillet" else "distance"
    size = float(size)
    deadline = time.monotonic() + budget_s
    said = []

    try:
        valid = shape.isValid()
    except Exception:
        valid = False
    if not valid:
        mended = None
        try:
            mended = shape.copy()
            mended.fix(1e-7, 1e-7, 1e-7)
            mended = mended if mended.isValid() else None
        except Exception:
            mended = None
        line = (f"The solid given to this {kind} is NOT VALID before it "
                f"(isValid() is False): the operations before this line made it "
                f"so, and a {kind} on an invalid solid can fail at any {word}.")
        if mended is not None:
            line += (" A copy mended with `shape.fix(1e-7, 1e-7, 1e-7)` is valid"
                     + (f" and DOES take {_mm(size)} mm on the same edges"
                        if takes(mended, kind, size, _same_edges(mended, edges))
                        else f" but still does not take {_mm(size)} mm") + ".")
        else:
            line += " `shape.fix(1e-7, 1e-7, 1e-7)` does not make a copy valid."
        said.append(line)

    seams = [e for e in edges if _seam(shape, e)]
    smooth = [e for e in edges if not any(e.isSame(s) for s in seams)
              and helpers._smooth(e, shape.ancestorsOfType(e, Part.Face))]
    real = [e for e in edges
            if not any(e.isSame(s) for s in seams + smooth)]
    tested = real[:MAX_SINGLE]
    alone_bad, alone_ok, cut = [], [], False
    for e in tested:
        if time.monotonic() > deadline:
            cut = True
            break
        (alone_ok if takes(shape, kind, size, [e]) else alone_bad).append(e)
    untested = len(real) - len(alone_ok) - len(alone_bad)
    if alone_bad:
        named = "; ".join(where(e) for e in alone_bad[:MAX_NAMED])
        more = (f" and {len(alone_bad) - MAX_NAMED} more"
                if len(alone_bad) > MAX_NAMED else "")
        line = (f"{len(alone_bad)} of the {len(edges)} edges do not take "
                f"{_mm(size)} mm even ALONE: at {named}{more}.")
        if alone_ok and time.monotonic() < deadline:
            together = takes(shape, kind, size, alone_ok)
            line += (f" The other {len(alone_ok)} edges tried "
                     + ("DO take it together" if together
                        else "do not take it together either") + ".")
        said.append(line)
    elif alone_ok and not cut:
        # every edge takes it alone: find the pairs that do not, nearest first
        reach = 2.0 * size + 0.01
        near = []
        for a, b in itertools.combinations(alone_ok, 2):
            if time.monotonic() > deadline:
                cut = True
                break
            try:
                d = a.distToShape(b)[0]
            except Exception:
                continue
            if d <= reach:
                near.append((d, a, b))
        near.sort(key=lambda t: t[0])
        bad_pairs = []
        for d, a, b in near:
            if time.monotonic() > deadline or len(bad_pairs) >= MAX_NAMED:
                cut = cut or time.monotonic() > deadline
                break
            if not takes(shape, kind, size, [a, b]):
                bad_pairs.append((d, a, b))
        if bad_pairs:
            named = "; ".join(f"{where(a)} and {where(b)}, {d:.2f} mm apart"
                              for d, a, b in bad_pairs)
            said.append(f"Every edge takes {_mm(size)} mm ALONE, but these pairs "
                        f"do not take it together: {named} (within twice the "
                        f"{word}, {2 * size:g} mm).")
        else:
            said.append(f"Every edge tried takes {_mm(size)} mm ALONE and no pair "
                        f"of edges within {reach:g} mm of each other fails; it "
                        f"fails only as the whole set.")
    if seams or smooth:
        said.append(f"({len(seams) + len(smooth)} of the edges are seams that "
                    f"bound one face only or where two faces already meet "
                    f"smoothly; they were left out of these trials.)")
    if smaller and time.monotonic() < deadline:
        best, tried = largest(shape, kind, size, edges, deadline)
        if best is not None:
            said.append(f"{_mm(best)} mm DOES take all {len(edges)} edges.")
        elif tried:
            said.append(f"No smaller {word} tried takes all of them "
                        f"({', '.join(_mm(t) + ' mm' for t in tried)}).")
    if cut or untested > 0:
        said.append(f"(Trials cut short by the {budget_s:g} s limit or the "
                    f"{MAX_SINGLE}-edge cap: {untested} edge(s) not tried alone.)")
    said.append("Nothing was applied: the design is as it was.")
    return " ".join(said)


def _same_edges(other, edges):
    """The edges of *other* that lie where *edges* lie (a mended copy has new
    edge objects)."""
    out = []
    for e in edges:
        try:
            mid = Part.Vertex(e.valueAt((e.FirstParameter + e.LastParameter) / 2.0))
        except Exception:
            continue
        for f in other.Edges:
            if abs(f.Length - e.Length) < 1e-6 and f.distToShape(mid)[0] < 1e-6:
                out.append(f)
                break
    return out
