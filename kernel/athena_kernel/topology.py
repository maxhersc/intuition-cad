"""Topology optimization of a design region into a body (TOPOLOGY.md).

    topology(space=None, fixed=..., loads=..., keep=None, avoid=None, volume=0.3,
             min_feature_mm=None, cell_mm=None, E_gpa=None, E_source=None, poisson=0.3,
             process=None, max_iterations=None, time_limit_s=None)

returns the stiffest shape (least compliance) that fills `volume` of `space`, as a
closed faceted SOLID a program adds with `add_body`; `topology_preview(...)`, the
`simulate("topology")` query, answers the same numbers without a solid. Both read the
SAME cached result (in memory for the kernel's life, on disk across kernels and
restarts, `diskcache`), so a preview followed by the program that uses it, or a second
build of an unchanged program, costs nothing.

INPUTS ARE SHAPES OR BODIES, never mesh nodes: `space` is the region material may go
in; `keep` are regions that stay solid (a boss, a bolt face, a bearing seat); `avoid`
are regions that stay empty (a clearance, a mating part); `fixed` are regions held in
all three directions (each node of the grid on or in one is held); each load is
`{"at": region, "force_n": [fx, fy, fz]}`, the total force spread over the nodes on or
in the region. A region is a `Part` shape, a body's name, or `"Body:faces(...)"` (the
faces a selector picks on that body). The cells at a held or loaded node are kept
solid, so the result always reaches its supports and its loads; a load whose region
touches no material is NOT MEASURED, never a number.

WHAT IT DOES NOT DO, and every answer says: the shape is stiffest for THESE loads
only (another load can find it weak); stiffness is not strength (no stress limit is
in the optimization: run `stress` on the result); a stated `process` is recorded and
no manufacturing constraint (overhang, draft, tool access) is applied to the shape
(measure the result with the process checks); the modulus only scales the reported
compliance and displacement, never the shape.

THE HARNESS INFORMS, IT DOES NOT REFUSE: a missing piece or one that cannot be used is
NOT MEASURED with the reason in the preview; in a program, where a shape must come
back, it raises with the same sentence (the program's transaction rolls back).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

import FreeCAD as App
import Part

from . import diskcache, model, opcache, pick, topopt
from .model import KernelError

V = App.Vector

#: Cells the default grid aims at, and the most. Empty ones cost little.
DEFAULT_CELLS = 60_000
MAX_CELLS = 500_000
DEFAULT_ITERATIONS = 200
MAX_ITERATIONS = 300
DEFAULT_SECONDS = 240.0
#: Triangles the solid is decimated to at most (one flat face per triangle), and how
#: many times finer than the grid its surface is sampled.
MAX_TRIANGLES = 20_000
UPSAMPLE = 2
#: The blur (in cells) before the level is cut, Taubin passes after, and how far
#: (cells) material is carried into a kept, avoided or outside region to be trimmed.
SIGMA = 1.0
TAUBIN = 40
#: And so many again once it has fewer triangles.
EVENED = 10
#: What a cell measures while the triangles are made fewer.
MESH_SCALE = 10.0
#: How far the stress in the finished part is above the grid's own figure: a cell's
#: stress is its middle's, and the exact pads meet the shape at a crease the grid does
#: not have (2.7 to 4 times, against `stress` on a bracket, 2026-12-30). `generate`
#: measures the part and corrects for the rest.
ABOVE_GRID = 3.0
#: The filter reaches at least this many cells: struts come out straight and even, and no
#: less stiff (1.5 left them lumpy, 2.6 cost 5 %).
LEAST_RADIUS = 2.4
REACH_CELLS = 2
#: How far (cells) a strut flares where it joins a kept body, and how far inside the
#: body's exact faces the flare starts.
BLEND = 3.0
INSET = 1.0
#: Beside a hole, the room left for a screw's head and the tool on it, in hole radii.
HEAD = 1.9
#: Room added on every side of the connections when no `space` is given, as a share
#: of the largest dimension of the box around them (`margin_mm` states it).
MARGIN_SHARE = 0.1
PROCESSES = ("printed", "machined", "cast", "molded", "any")
CACHE_VERSION = "topology-2"
#: The least share of the free room a part sized for its strength is let down to.
LEAST_SHARE = 0.01

LIMITS = (
    "stiffest for the stated loads only: a load not stated can find the shape weak",
    "stiffness, not strength: no stress limit is in the optimization; run `stress` on "
    "the result with the material's figures",
    "no manufacturing constraint is applied to the shape (overhang, draft, tool access): "
    "the stated process is recorded; measure the result with the process checks",
    "the surface is a smoothed iso-surface of the density on the grid: features finer "
    "than about two cells are not resolved",
)


HEAT_LIMITS = (
    "the easiest way for the stated heat to reach where it is taken away, by conduction only: "
    "air on the shape's own sides is not in it; run `thermal` or `flow` on the result",
    "strength and stiffness are not in it: run `stress` on the result if it carries load",
    *LIMITS[2:],
)


class TopologyError(Exception):
    """The inputs cannot be optimized; the message is the sentence."""

    fault_kind = "geometry"


# ── regions ─────────────────────────────────────────────────────────────────

def _region(value, who):
    """A shape (world coordinates) from a shape, a body name or Body:selector."""
    if hasattr(value, "BoundBox") and hasattr(value, "Faces"):
        if value.isNull():
            raise TopologyError(f"{who} is an empty shape")
        return value
    if isinstance(value, str) and value.strip():
        text = value.strip()
        head = text.split("(", 1)[0]
        if ":" in head:
            name, sel = text.split(":", 1)
            try:
                obj = model.get_body(name.strip())
                shape = model.shape_of(obj)
                ids = pick.resolve(shape, sel.strip(), "faces", obj, who=who).ids
            except KernelError as exc:
                raise TopologyError(str(exc)) from None
            if not ids:
                raise TopologyError(f"{who} {text!r} picks no face")
            return Part.Compound([shape.Faces[i] for i in ids])
        try:
            return model.shape_of(model.get_body(text))
        except KernelError as exc:
            raise TopologyError(str(exc)) from None
    raise TopologyError(f"{who} is a Part shape, a body's name or \"Body:faces(...)\" "
                        f"(got {type(value).__name__})")


def _regions(value, who):
    if value in (None, [], (), ""):
        return []
    if isinstance(value, (list, tuple)):
        return [_region(v, f"{who}[{i}]") for i, v in enumerate(value)]
    return [_region(value, who)]


def _key(shape):
    """The shape's identity: its text without the triangles a picture left in it, and
    without the "checked" flag of each part, which any look at its validity sets. With
    either, a body somebody looked at was another body and was solved for again."""
    text = shape.copy(True, False).exportBrepToString()
    return hashlib.sha1(re.sub(r"(?m)^([01]{2})[01]([01]{4})$", r"\g<1>0\2", text).encode()).hexdigest()


def _holes(keeps, space_box):
    """For every full round hole in the *keeps*, two cylinders run right through the space:
    the hole's own, cut out exactly, and one a screw's head and its tool need."""
    reach = space_box.DiagonalLength
    out, seen = [], set()
    for keep in keeps:
        for face in keep.Faces:
            if type(face.Surface).__name__ != "Cylinder":
                continue
            u0, u1, v0, v1 = face.ParameterRange
            if u1 - u0 < 2 * math.pi - 1e-3:
                continue
            axis, centre = face.Surface.Axis, face.Surface.Center
            point = face.valueAt(u0, (v0 + v1) / 2)
            away = point - centre
            away = away - axis * away.dot(axis)
            if face.normalAt(u0, (v0 + v1) / 2).dot(away) >= 0:
                continue                        # a boss, not a hole
            foot = centre - axis * centre.dot(axis)
            key = (round(face.Surface.Radius, 4), tuple(round(c, 3) for c in foot),
                   tuple(round(abs(c), 4) for c in axis))
            if key in seen:
                continue
            seen.add(key)
            mid = point - away
            out.append(tuple(Part.makeCylinder(face.Surface.Radius * wide, 2 * reach,
                                               mid - axis * reach, axis) for wide in (1, HEAD)))
    return out


def _behind(fixed, space_box):
    """For every flat held face, the room on the far side of its plane, as a box."""
    reach = space_box.DiagonalLength
    out = []
    for region in fixed:
        if region.Solids:           # a whole body held: no one face says which side
            continue
        for face in region.Faces:
            if not model.is_planar(face):
                continue
            normal = V(*model.outward(face))
            centre = face.CenterOfMass
            square = Part.makePlane(4 * reach, 4 * reach, V(0, 0, 0), V(0, 0, 1))
            square.translate(V(-2 * reach, -2 * reach, 0))
            square.Placement = App.Placement(centre, App.Rotation(V(0, 0, 1), normal))\
                .multiply(square.Placement)
            out.append(square.extrude(normal * reach))
    return out


# ── voxels ──────────────────────────────────────────────────────────────────

def _inside(shape, origin, h, counts, offset):
    """Boolean array (counts) of sample points origin + (index + offset) * h that
    lie inside the closed solid(s) of *shape*: rays along z, crossings counted."""
    out = np.zeros(counts, bool)
    solids = [s for s in shape.Solids if s.Volume > 1e-9]
    if not solids:
        return out
    nx, ny, nz = counts
    # a tiny irrational shift keeps rays off edges and vertices
    xs = origin[0] + (np.arange(nx) + offset) * h + 1.234567e-4 * h
    ys = origin[1] + (np.arange(ny) + offset) * h + 2.345678e-4 * h
    zs = origin[2] + (np.arange(nz) + offset) * h
    hits: dict = {}
    for solid in solids:
        pts, tris = solid.tessellate(max(0.02, 0.05 * h))
        if not tris:
            continue
        P = np.array([(p.x, p.y, p.z) for p in pts])
        T = np.array(tris)
        A, B, C = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
        lo = np.minimum(np.minimum(A, B), C)
        hi = np.maximum(np.maximum(A, B), C)
        i0 = np.searchsorted(xs, lo[:, 0])
        i1 = np.searchsorted(xs, hi[:, 0], "right")
        j0 = np.searchsorted(ys, lo[:, 1])
        j1 = np.searchsorted(ys, hi[:, 1], "right")
        for t in np.flatnonzero((i1 > i0) & (j1 > j0)):
            gx, gy = np.meshgrid(xs[i0[t]:i1[t]], ys[j0[t]:j1[t]], indexing="ij")
            a, b, c = A[t], B[t], C[t]
            d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
            if abs(d) < 1e-15:
                continue
            l1 = ((b[1] - c[1]) * (gx - c[0]) + (c[0] - b[0]) * (gy - c[1])) / d
            l2 = ((c[1] - a[1]) * (gx - c[0]) + (a[0] - c[0]) * (gy - c[1])) / d
            l3 = 1 - l1 - l2
            m = (l1 >= 0) & (l2 >= 0) & (l3 >= 0)
            if not m.any():
                continue
            z = l1 * a[2] + l2 * b[2] + l3 * c[2]
            for (u, w) in zip(*np.nonzero(m)):
                hits.setdefault((i0[t] + u, j0[t] + w), []).append(z[u, w])
    for (i, j), zz in hits.items():
        zz = np.sort(zz)
        for k in range(0, len(zz) - 1, 2):
            out[i, j, (zs > zz[k]) & (zs < zz[k + 1])] = True
    return out


def _near(shape, origin, h, counts):
    """Boolean array of NODES (counts) within about half a cell of *shape*'s faces,
    edges or vertices: points on the shape snapped to their nearest node."""
    out = np.zeros(counts, bool)
    pts = []
    for face in shape.Faces:
        p, tris = face.tessellate(max(0.02, 0.1 * h))
        P = np.array([(v.x, v.y, v.z) for v in p]) if p else np.zeros((0, 3))
        pts.append(P)
        for t in tris or []:
            a, b, c = P[t[0]], P[t[1]], P[t[2]]
            n = max(1, int(math.ceil(max(np.linalg.norm(b - a), np.linalg.norm(c - a),
                                         np.linalg.norm(c - b)) / (0.5 * h))))
            u, w = np.meshgrid(np.arange(n + 1), np.arange(n + 1), indexing="ij")
            m = u + w <= n
            u, w = u[m] / n, w[m] / n
            pts.append(a + u[:, None] * (b - a) + w[:, None] * (c - a))
    if not shape.Faces:
        for edge in shape.Edges:
            n = max(2, int(edge.Length / (0.5 * h)) + 1)
            pts.append(np.array([tuple(edge.valueAt(edge.FirstParameter + (edge.LastParameter - edge.FirstParameter) * i / (n - 1))) for i in range(n)]))
        for v in shape.Vertexes:
            pts.append(np.array([[v.X, v.Y, v.Z]]))
    if not pts:
        return out
    P = np.concatenate([p for p in pts if len(p)])
    idx = np.rint((P - np.asarray(origin)) / h).astype(int)
    ok = np.all((idx >= 0) & (idx < np.asarray(counts)), 1)
    idx = idx[ok]
    out[idx[:, 0], idx[:, 1], idx[:, 2]] = True
    return out


def _node_mask(shapes, origin, h, nodes):
    m = np.zeros(nodes, bool)
    for s in shapes:
        m |= _near(s, origin, h, nodes)
        if s.Solids:
            m |= _inside(s, origin, h, nodes, 0.0)
    return m


# ── the problem ─────────────────────────────────────────────────────────────

def _number(value, name, lo=None, hi=None, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise TopologyError(f"`{name}` is a number (got {value!r})")
    if positive and value <= 0:
        raise TopologyError(f"`{name}` must be more than 0 (got {value:g})")
    if lo is not None and value < lo or hi is not None and value > hi:
        raise TopologyError(f"`{name}` is between {lo:g} and {hi:g} (got {value:g})")
    return float(value)


def _loads(loads):
    if loads in (None, [], ()):
        raise TopologyError("`loads` names no load: give [{\"at\": region, \"force_n\": "
                            "[fx, fy, fz]}], the total force on a region of the design")
    if isinstance(loads, dict):
        loads = [loads]
    out, cases = [], []
    for n, ld in enumerate(loads):
        who = f"loads[{n}]"
        if not isinstance(ld, dict):
            raise TopologyError(f"{who} is {{\"at\": region, \"force_n\": [fx, fy, fz]}}")
        ld = dict(ld)
        cases.append(str(ld.pop("case", None) or ""))
        if "heat_w" in ld and "force_n" not in ld and not set(ld) - {"at", "faces", "heat_w"}:
            at = _regions(ld.get("at", ld.get("faces")), f"{who}.at")
            if not at:
                raise TopologyError(f"{who} names no region (`at`): heat enters at a region")
            out.append((at, _number(ld["heat_w"], f"{who}.heat_w", positive=True)))
            continue
        extra = set(ld) - {"at", "force_n", "faces"}
        if extra:
            raise TopologyError(f"{who} has no field {sorted(extra)[0]!r}; its fields are "
                                f"`at` (a region), `force_n` [fx, fy, fz] in N or "
                                f"`heat_w`, and `case`")
        at = ld.get("at", ld.get("faces"))
        f = ld.get("force_n")
        if (not isinstance(f, (list, tuple)) or len(f) != 3
                or not all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in f)):
            raise TopologyError(f"{who}.force_n is [fx, fy, fz] in newtons")
        if not any(f):
            raise TopologyError(f"{who}.force_n is zero")
        out.append((_regions(at, f"{who}.at"), np.array(f, float)))
        if not out[-1][0]:
            raise TopologyError(f"{who} names no region (`at`): a force acts on a region")
    if len({isinstance(f, float) for _, f in out}) > 1:
        raise TopologyError("`loads` mixes force_n and heat_w: one run finds the stiffest shape or "
                            "the one that carries heat best, not both")
    return out, cases


class Problem:
    """Everything a run depends on, resolved to shapes and numbers, with its key."""

    def __init__(self, space, fixed, loads, keep=None, avoid=None, volume=0.3,
                 min_feature_mm=None, cell_mm=None, poisson=0.3, max_iterations=None,
                 time_limit_s=None, margin_mm=None, clear_holes=False, cells=None,
                 beyond_keep=False, max_stress_mpa=None):
        spaces = _regions(space, "`space`")
        self.keep = _regions(keep, "`keep`")
        self.avoid = _regions(avoid, "`avoid`")
        self.fixed = _regions(fixed, "`fixed`")
        if not self.fixed:
            raise TopologyError("nothing is held (`fixed`): with no support every shape "
                                "is free to move, so none is stiffest")
        self.loads, self.cases = _loads(loads)
        said, self.clear = [], []
        self.given_space = bool(spaces)
        if spaces:
            if margin_mm is not None:
                said.append("`margin_mm` is not used: `space` is given")
            self.space = spaces[0] if len(spaces) == 1 else spaces[0].fuse(spaces[1:])
        else:
            self.space = self._space_around(margin_mm, said)
        if not self.space.Solids:
            raise TopologyError("`space` has no solid: it is the VOLUME material may fill")
        if clear_holes:
            holes = _holes(self.keep, model.bbox(self.space))
            if holes:
                self.avoid = self.avoid + [hole for hole, _ in holes]
                self.clear = [head for _, head in holes]
                said.append(f"{len(holes)} hole(s) through `keep` bodies kept clear along their "
                            f"axis, {HEAD:g} times as wide, for the pin or screw and its tool")
            behind = _behind(self.fixed, model.bbox(self.space))
            if behind:
                self.avoid = self.avoid + behind
                said.append("nothing grows past a flat held face, into what it is mounted on")
        self.heat = isinstance(self.loads[0][1], float)
        self.volume = _number(volume, "volume", 0.02, 0.9)
        self.beyond_keep = bool(beyond_keep)
        self.max_stress = (None if max_stress_mpa is None or self.heat
                           else _number(max_stress_mpa, "max_stress_mpa", positive=True))
        if len(set(self.cases)) > 1:
            said.append(f"{len(set(self.cases))} load cases, each acting alone")
        self.poisson = _number(poisson, "poisson", 0.0, 0.49)
        self.max_iterations = int(_number(max_iterations or DEFAULT_ITERATIONS,
                                          "max_iterations", 5, MAX_ITERATIONS))
        self.seconds = _number(time_limit_s or DEFAULT_SECONDS, "time_limit_s", 5)
        box = model.bbox(self.space)
        for k in self.keep:
            box.add(model.bbox(k))
        self.box = box
        dims = (box.XLength, box.YLength, box.ZLength)
        if cell_mm is not None:
            h = _number(cell_mm, "cell_mm", positive=True)
            said.append(f"cell {h:g} mm stated")
        else:
            budget = int(_number(cells or DEFAULT_CELLS, "cells", 1000, MAX_CELLS))
            h = (dims[0] * dims[1] * dims[2] / budget) ** (1 / 3)
            if min_feature_mm is not None:
                h = min(h, _number(min_feature_mm, "min_feature_mm", positive=True) / 3)
            h = max(h, min(dims) / 96.0) if min(dims) > 0 else h
            said.append(f"cell {h:.3g} mm chosen for about {budget:,} cells"
                        + (" or a third of `min_feature_mm`" if min_feature_mm else ""))
        counts = [topopt.round_up(int(math.ceil(d / h)) + 2) for d in dims]
        cells = counts[0] * counts[1] * counts[2]
        if cells > MAX_CELLS:
            grow = (cells / MAX_CELLS) ** (1 / 3)
            h *= grow
            counts = [topopt.round_up(int(math.ceil(d / h)) + 2) for d in dims]
            said.append(f"made coarser to {h:.3g} mm: more than {MAX_CELLS:,} cells would not "
                        f"solve in time")
        self.h = h
        self.n = tuple(counts)
        mid = box.Center
        self.origin = (mid.x - counts[0] * h / 2, mid.y - counts[1] * h / 2,
                       mid.z - counts[2] * h / 2)
        mf = min_feature_mm if min_feature_mm is not None else 3 * h
        self.min_feature = float(mf)
        self.radius = max(LEAST_RADIUS, self.min_feature / (2 * h))
        if min_feature_mm is not None and min_feature_mm < 3 * h:
            said.append(f"`min_feature_mm` {min_feature_mm:g} is under three cells "
                        f"({3 * h:.3g} mm): features are about {3 * h:.3g} mm at the finest")
        self.said = said
        self._key = None
        self.key()

    def _space_around(self, margin_mm, said):
        """The room material may fill when none was drawn: the box around everything
        that is held, loaded or kept, grown by the margin on every side."""
        shapes = self.keep + self.fixed + [s for regions, _ in self.loads for s in regions]
        box = model.bbox(shapes[0])
        for s in shapes[1:]:
            box.add(model.bbox(s))
        largest = max(box.XLength, box.YLength, box.ZLength)
        margin = (MARGIN_SHARE * largest if margin_mm is None
                  else _number(margin_mm, "margin_mm", lo=0.0))
        lo = (box.XMin - margin, box.YMin - margin, box.ZMin - margin)
        size = (box.XLength + 2 * margin, box.YLength + 2 * margin, box.ZLength + 2 * margin)
        if min(size) <= 1e-6:
            raise TopologyError("the connections are all in one plane and the margin is 0, so "
                                "there is no room for material: give `margin_mm` or `space`")
        said.append(f"no `space` given: the box around the connections and loads grown "
                    f"{margin:.3g} mm on every side"
                    + ("" if margin_mm is not None else " (`margin_mm` states it)")
                    + f", {size[0]:.3g} x {size[1]:.3g} x {size[2]:.3g} mm")
        return Part.makeBox(*size, V(*lo))

    def key(self):
        """The run's identity, computed ONCE: a shape's BREP text gains its
        triangulation when the solve tessellates it, so hashing it again later gave
        another key and the solid was kept where nothing asked for it."""
        if getattr(self, "_key", None) is None:
            self._key = self._compute_key()
        return self._key

    def _compute_key(self):
        parts = [CACHE_VERSION, _key(self.space),
                 [_key(s) for s in self.keep], [_key(s) for s in self.avoid],
                 [_key(s) for s in self.fixed],
                 [([_key(s) for s in r], f if self.heat else f.tolist()) for r, f in self.loads],
                 round(self.volume, 6), round(self.poisson, 6), round(self.h, 9), self.n,
                 round(self.radius, 6), self.max_iterations, self.beyond_keep, self.max_stress,
                 self.cases, [_key(s) for s in self.clear], _solver_version()]
        return hashlib.sha1(json.dumps(parts, default=str).encode()).hexdigest()


_SOLVER = [None]


def _solver_version():
    """A hash of the code a SOLVE depends on (not the surface made from it, so a
    change to the mesher keeps every solve). It does not say whether the native library
    solved: the two differ by less than the digits kept (TOPOLOGY.md, "The native solver")."""
    if _SOLVER[0] is None:
        import inspect
        h = hashlib.sha1(repr((CACHE_VERSION, ABOVE_GRID, topopt.FIRST, topopt.FINER, topopt.LAST,
                               topopt.COARSEST, topopt.SETTLED, topopt.EMPTY, topopt.RTOL,
                               topopt.PEAK, topopt.SHRINKS, topopt.SIZINGS, topopt.SIZING, topopt.MOVE)).encode())
        for obj in (topopt.ke_h8, topopt.ke_heat, topopt.Solver, topopt._child_maps,
                    topopt.density_filter, topopt.project, topopt._halved, topopt._sized, topopt._whole, topopt._down, topopt._Run,
                    topopt.optimize, topopt.full_compliance, topopt._damping, _inside, _near,
                    _node_mask, _arrays, _data):
            h.update(inspect.getsource(obj).encode())
        _SOLVER[0] = h.hexdigest()[:12]
    return _SOLVER[0]


_MESHER = [None]


def _mesher_version():
    if _MESHER[0] is None:
        import inspect
        h = hashlib.sha1(str((UPSAMPLE, SIGMA, TAUBIN, EVENED, REACH_CELLS, BLEND, INSET)).encode())
        for obj in (topopt.smooth_surface, topopt.reach_into, topopt.surface_nets,
                    topopt.unpinch, topopt.taubin, topopt._distance, _solid, _solids_of, _solid_of, _less,
                    _joined):
            h.update(inspect.getsource(obj).encode())
        _MESHER[0] = h.hexdigest()[:12]
    return _MESHER[0]


def _python():
    """This Python as a program that can be started, or None (inside FreeCAD, `sys.executable`
    is FreeCAD and its Python lies beside it)."""
    names = [sys.executable] if "python" in os.path.basename(sys.executable or "").lower() else []
    names += [os.path.join(sys.prefix, *at) for at in (("bin", "python3"), ("bin", "python"),
                                                       ("python.exe",), ("bin", "python.exe"))]
    return next((n for n in names if n and os.path.isfile(n)), None)


def _apart(arrays, how, beside=1):
    """`topopt_host.solved` in a process of its own, one of *beside* at once that share the
    cores; here when none can be started."""
    from . import topopt_host
    from .fem import NO_WINDOW
    exe = _python()
    if exe is not None:
        env = {**os.environ, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1",
               "MKL_NUM_THREADS": "1", "VECLIB_MAXIMUM_THREADS": "1"}
        env.setdefault("AI_CAD_NATIVE_THREADS", str(max(1, (os.cpu_count() or 1) // beside)))
        with tempfile.TemporaryDirectory(prefix="topology-") as folder:
            given, got = os.path.join(folder, "in.npz"), os.path.join(folder, "out.npz")
            np.savez(given, how=json.dumps(how), **arrays)
            try:
                subprocess.run([exe, "-I", topopt_host.__file__, given, got], check=True,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, env=env, timeout=how["seconds"] + 60,
                               **NO_WINDOW)
                with np.load(got) as answer:
                    return {"filtered": answer["filtered"], **json.loads(str(answer["rest"]))}
            except (OSError, subprocess.SubprocessError, ValueError, KeyError):
                pass
    return topopt_host.solved(arrays, **how)


#: Solves at once: a process each, and each fills a core.
WORKERS = max(1, min(6, (os.cpu_count() or 2) - 1))
#: Solves done ahead by `solve_ahead`, for the program that asks for them next.
AHEAD: dict = {}


def _solve_all(problems):
    """The answer of each problem as plain data (JSON-safe), or the TopologyError it is."""
    ready = []
    for pb in problems:
        try:
            ready.append((pb, *_arrays(pb)))
        except TopologyError as exc:
            ready.append((pb, exc, None, None))

    def one(item):
        pb, arrays, how, about = item
        if isinstance(arrays, TopologyError):
            return arrays
        started = time.monotonic()
        got = _apart(arrays, how, workers)
        return _data(pb, got, about, time.monotonic() - started)
    workers = min(WORKERS, len(ready))
    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(one, ready))


def solve_ahead(runs):
    """Solve several `topology(...)` calls (their arguments, bodies by name) side by side, so
    the programs that make them find each done. A `mechanics` query; changes no design."""
    problems = {}
    for args in runs:
        args = {k: v for k, v in args.items() if k not in ("triangles", "process", "E_gpa")}
        try:
            pb = Problem(args.pop("space", None), args.pop("fixed", None), args.pop("loads", None), **args)
        except TopologyError:
            continue                    # the program says it, where it is read
        key = pb.key()
        if key not in AHEAD and not diskcache.get("topology", key)[0]:
            problems[key] = pb
    if problems:
        for (key, pb), data in zip(problems.items(), _solve_all(list(problems.values()))):
            if not isinstance(data, TopologyError):
                AHEAD[key] = data
                if data["stopped"] != "time":
                    diskcache.put("topology", key, data)
    return {"solved": len(problems)}


def _arrays(pb: Problem):
    """(the arrays of a solve, its numbers, what the answer says of the grid)."""
    n, h, o = pb.n, pb.h, pb.origin
    nodes = tuple(c + 1 for c in n)
    space = _inside(pb.space, o, h, n, 0.5)
    keep = np.zeros(n, bool)
    for s in pb.keep:
        keep |= _inside(s, o, h, n, 0.5)
    avoid = np.zeros(n, bool)
    for s in pb.avoid:
        avoid |= _inside(s, o, h, n, 0.5)
    cut = avoid.copy()          # what is cut out exactly; a screw head's room only stays empty
    for s in pb.clear:
        avoid |= _inside(s, o, h, n, 0.5) & ~keep
    bodies = keep & ~avoid
    fixed_nodes = _node_mask(pb.fixed, o, h, nodes)
    dofs = 1 if pb.heat else 3
    grid = topopt.Grid(*n, dofs)
    cases = list(dict.fromkeys(pb.cases))
    forces = [np.zeros(grid.ndof) for _ in cases]
    load_nodes = np.zeros(nodes, bool)
    loaded = []

    def touching(mask_nodes):
        """Cells with a corner at one of the nodes."""
        m = mask_nodes
        c = np.zeros(n, bool)
        for di in (0, 1):
            for dj in (0, 1):
                for dk in (0, 1):
                    c |= m[di:di + n[0], dj:dj + n[1], dk:dk + n[2]]
        return c

    def cells_at(mask_nodes):
        """The cells a region holds: of the kept bodies where it touches one (a cell beside
        them would be a collar round the pad), else of the space."""
        near = touching(mask_nodes) & material
        return near & bodies if (near & bodies).any() else near

    material = (space | keep) & ~avoid
    for i, (regions, f) in enumerate(pb.loads):
        m = _node_mask(regions, o, h, nodes)
        # a load node must sit at a corner of material (or of a cell kept for it)
        near_material = cells_at(m)
        if not near_material.any():
            raise TopologyError(
                f"loads[{i}]'s region touches no material of `space` or `keep`, so the "
                f"force would act on nothing: put the region on the design (a `keep` "
                f"body where the load is applied is the usual way)")
        corner = np.zeros(nodes, bool)
        for di in (0, 1):
            for dj in (0, 1):
                for dk in (0, 1):
                    corner[di:di + n[0], dj:dj + n[1], dk:dk + n[2]] |= near_material
        m &= corner
        ids = grid.nid[m]
        for k in range(dofs):
            forces[cases.index(pb.cases[i])][dofs * ids + k] += (f if pb.heat else f[k]) / len(ids)
        load_nodes |= m
        loaded.append(int(len(ids)))
        keep |= near_material
    fixed_ids = grid.nid[fixed_nodes]
    if not len(fixed_ids):
        raise TopologyError("`fixed` holds no node of the grid: the region is outside "
                            "the design's box")
    fixed_material = cells_at(fixed_nodes)
    if not fixed_material.any():
        raise TopologyError("`fixed` touches no material of `space` or `keep`, so nothing "
                            "holds the design: put the region on it")
    keep |= fixed_material
    fixed_dofs = (dofs * fixed_ids[:, None] + np.arange(dofs)).ravel()
    design = space & ~keep & ~avoid
    solid = keep & ~avoid
    if not design.any():
        raise TopologyError("no cell of `space` is free to change once `keep` and `avoid` "
                            "are taken out")
    share = pb.volume
    held, free = int(solid.sum()), int(design.sum())
    if pb.beyond_keep:          # `volume` is of the room left once the keeps are in
        share = (held + pb.volume * free) / (held + free)
    elif held >= pb.volume * (held + free):
        raise TopologyError(
            f"`keep` and the loaded and held cells alone fill {100 * held / (held + free):.0f} % "
            f"of the space, so `volume` {pb.volume:g} leaves nothing to connect them with: "
            f"raise `volume`, or give more room")
    size = None         # a cell of 1 and a force in N: the stress is MPa times the cell squared
    if pb.max_stress:
        size = (pb.max_stress * h * h / ABOVE_GRID, (held + LEAST_SHARE * free) / (held + free), share)
    return ({"n": np.array(n), "design": design.ravel(), "solid": solid.ravel(),
             "forces": np.array(forces), "fixed": fixed_dofs},
            {"heat": pb.heat, "nu": pb.poisson, "volume": share, "radius": pb.radius,
             "max_iterations": pb.max_iterations, "seconds": pb.seconds, "size": size},
            {"cells": {"space": int(space.sum()), "kept": held,
                       "avoided": int((avoid & space).sum()), "free": free},
             "held_nodes": int(len(fixed_ids)), "loaded_nodes": loaded,
             "masks": {"space": _pack(space), "keep": _pack(bodies), "avoid": _pack(cut)}})


def _data(pb, got, about, seconds):
    """The answer of a solve as plain data (JSON-safe) for the disk cache."""
    history = got["history"]
    last = history[-1] if history else {}
    held, free = about["cells"]["kept"], about["cells"]["free"]
    return {
        "grid": list(pb.n), "cell_mm": pb.h, "origin_mm": list(pb.origin), **about,
        "iterations": len(history), "stopped": got["stopped"],
        "compliance_grid": last.get("compliance"), "full_compliance_grid": got["full"],
        "volume_fraction": last.get("volume"), "grey": last.get("grey"),
        "history": [{k: (round(v, 6) if isinstance(v, float) else v) for k, v in r.items()}
                    for r in history[:: max(1, len(history) // 30)] + history[-1:]],
        "solid_cells": got["solid"], "material_cells": got["solid"],
        "peak_mpa": ABOVE_GRID * got["peak"] / pb.h ** 2 if got["peak"] else None,
        "free_share": round((got["share"] * (held + free) - held) / free, 5),
        "field": [round(float(v), 4) for v in got["filtered"]],
        "seconds": round(seconds, 2),
    }


def _pack(mask):
    import base64
    return base64.b64encode(np.packbits(np.asarray(mask, bool).ravel()).tobytes()).decode()


def _unpack(text, shape):
    import base64
    bits = np.unpackbits(np.frombuffer(base64.b64decode(text), np.uint8))
    return bits[:int(np.prod(shape))].astype(bool).reshape(shape)


def result(pb: Problem):
    """(data, kept): the run for *pb*, from memory, disk or a solve."""
    key = pb.key()
    hit, data = diskcache.get("topology", key)
    # A solve the time limit cut is never taken back: the limit is not in the key, so
    # keeping it would make a longer limit (or a quieter machine) change nothing.
    if hit and data.get("stopped") != "time":
        return data, True
    data = AHEAD.pop(key, None) or _solve_all([pb])[0]
    if isinstance(data, TopologyError):
        raise data
    if data["stopped"] != "time":
        diskcache.put("topology", key, data)
    return data, False


# ── the answer and the solid ────────────────────────────────────────────────

def _scale(data, E):
    """Compliance in N*mm for a modulus E (MPa): the grid is solved for E = 1 and a
    cell of 1, and a hexahedron's stiffness goes as E times its size."""
    c = data.get("compliance_grid")
    if c is None or E is None:
        return None
    return c / (E * data["cell_mm"])


def _heat_numbers(pb, data, out, k, k_source):
    """What a heat run says in place of stiffness: the grid is solved for a conductivity of 1
    and a cell of 1, and a cell conducts as k times its size."""
    watts = sum(w for _, w in pb.loads)
    share = out.pop("stiffness_vs_full_space")
    out["conductance_vs_full_space"], out["limits"], out["heat_w"] = share, list(HEAT_LIMITS), watts
    words = (f"{share:.2f} of the full space's conductance for {100 * pb.volume:.0f} % of its "
             f"material, " if share else "")
    if k and data.get("compliance_grid"):
        k = _number(k, "k_w_mk", positive=True)
        per = 1000.0 / (k * data["cell_mm"] * watts)
        out.update(k_w_mk=k, k_source=k_source or "guess",
                   mean_rise_c=round(data["compliance_grid"] * per, 5),
                   full_space_mean_rise_c=round(data["full_compliance_grid"] * per, 5))
        words += (f"heated regions {out['mean_rise_c']:.4g} C above where the heat leaves at "
                  f"{watts:g} W (full space {out['full_space_mean_rise_c']:.4g} C), ")
    return words


def numbers(pb, data, E_gpa=None, E_source=None, process=None, kept=False, k_w_mk=None, k_source=None):
    E = E_gpa * 1000.0 if E_gpa else None
    out = {
        "measured": True,
        "grid": data["grid"], "cell_mm": round(data["cell_mm"], 4),
        "min_feature_mm": round(pb.min_feature, 3), "volume_target": pb.volume,
        "volume_fraction_reached": round(data["volume_fraction"] or 0, 4),
        "iterations": data["iterations"], "stopped": data["stopped"],
        "grey_fraction": round(data["grey"] or 0, 4),
        "stiffness_vs_full_space": (round(data["full_compliance_grid"] / data["compliance_grid"], 4)
                                    if data.get("compliance_grid") else None),
        "cells": data["cells"], "held_nodes": data["held_nodes"],
        "loaded_nodes": data["loaded_nodes"], "seconds_solving": data["seconds"],
        "kept": bool(kept), "chosen": pb.said, "limits": list(LIMITS),
        "process": process or "any", "free_share": data["free_share"],
    }
    if data.get("peak_mpa"):
        out["estimated_peak_mpa"] = round(data["peak_mpa"], 4)
    if pb.heat:
        E = None
        best = _heat_numbers(pb, data, out, k_w_mk, k_source)
    else:
        best = (f"{out['stiffness_vs_full_space']:.2f} of the full space's stiffness for "
                f"{100 * pb.volume:.0f} % of its material, " if out["stiffness_vs_full_space"] else "")
    if pb.max_stress:
        out["max_stress_mpa"] = pb.max_stress
        reached = data.get("peak_mpa") or 0
        best += (f"sized to {100 * data['free_share']:.1f} % of the free room for a peak of "
                 f"{pb.max_stress:g} MPa ({reached:.3g} estimated from the grid"
                 + ("; more room to fill (`volume`) is needed" if reached > 1.1 * pb.max_stress else
                    "; it is as thin as it is let be" if reached < 0.9 * pb.max_stress else "")
                 + "), ")
    if E:
        out["compliance_nmm"] = round(_scale(data, E), 6)
        out["full_space_compliance_nmm"] = round(data["full_compliance_grid"] / (E * data["cell_mm"]), 6)
        out["E_gpa"] = E_gpa
        out["E_source"] = E_source or "guess"
    stop = {"settled": "settled (four iterations at full sharpness within "
                       f"{100 * topopt.SETTLED:g} % of each other)",
            "iterations": f"stopped at the iteration limit ({pb.max_iterations}); "
                          f"`max_iterations` gives more",
            "time": f"stopped at the time limit ({pb.seconds:g} s): the shape is not "
                    f"finished; `time_limit_s` gives more"}[data["stopped"]]
    out["summary"] = (
        f"{data['iterations']} iterations on {data['grid'][0]}x{data['grid'][1]}x"
        f"{data['grid'][2]} cells of {data['cell_mm']:.3g} mm, {stop}; "
        f"{100 * (data['volume_fraction'] or 0):.1f} % of the space filled (target "
        f"{100 * pb.volume:.0f} %), "
        + best
        + f"{100 * (data['grey'] or 0):.1f} % of free cells neither solid nor empty"
        + (f"; compliance {out['compliance_nmm']:.4g} N*mm at E {E_gpa:g} GPa" if E else "")
        + (" (kept from an earlier run)" if kept else ""))
    return out


def _solid(data, keeps=(), space=None, max_triangles=None):
    """The faceted solid, in world coordinates, before it is trimmed: the smooth level
    surface of the filtered density (`topopt.smooth_surface`) with the material that
    meets a kept, avoided or outside region carried two cells into it, so `_joined`
    trims it there with the exact shapes, flared where it joins the *keeps*. A *space*
    nobody drew is no wall: the shape closes round inside it. Decimated to
    *max_triangles*."""
    import Mesh
    n = tuple(data["grid"])
    field = np.asarray(data["field"], float).reshape(n)
    masks, fine = data["masks"], None
    keep, avoid = _unpack(masks["keep"], n), _unpack(masks["avoid"], n)
    regions = keep | avoid if space is None else (
        keep | avoid | (~_unpack(masks["space"], n) & ~keep))
    field = topopt.reach_into(field, regions, REACH_CELLS)
    if keeps:
        fine = np.zeros([k * UPSAMPLE for k in n], bool)
        for k in keeps:
            fine |= _inside(k, data["origin_mm"], data["cell_mm"] / UPSAMPLE, fine.shape, 0.5)
    verts, tris = topopt.smooth_surface(field, UPSAMPLE, SIGMA, TAUBIN, fine, INSET, BLEND)
    v = np.asarray(verts, float)
    place = lambda p: p * data["cell_mm"] + np.asarray(data["origin_mm"])
    t = np.asarray(tris, int)
    if not len(t):
        raise TopologyError("the optimization left no material above half density")
    cap = max_triangles or MAX_TRIANGLES
    why = None
    # Fewer triangles by collapsing edges now and then pinches the surface shut on itself:
    # then with more of them, and at last as it is.
    for most in (cap, 1.4 * cap, None):
        points, facets = v, t
        if most and len(t) > most:
            # In cells, enlarged: a Mesh welds corners nearer than a fixed distance, which
            # tore the surface of a part 20 mm long.
            mesh = Mesh.Mesh((v * MESH_SCALE)[t].tolist())
            mesh.decimate(MESH_SCALE * 0.1, 1.0 - most / mesh.CountFacets)
            points = np.array([tuple(q) for q in mesh.Topology[0]]) / MESH_SCALE
            facets = np.array(mesh.Topology[1])
        elif most and why is not None:
            continue
        try:
            if facets is not t:     # collapsing edges left it uneven
                points = topopt.taubin(points, facets, EVENED)
            solid = _solids_of(place(points), facets)
            if not solid.isValid():
                solid.fix(1e-4, 1e-4, 1e-4)
            if solid.isValid():
                return solid
        except TopologyError as exc:
            why = exc
        except Exception:           # the kernel's own word for the same thing
            pass
    raise why or TopologyError("the surface did not make a valid solid")


def _solids_of(points, triangles):
    """`_solid_of`, for a surface that may be in several pieces: each is a solid of its
    own. A crumb under a hundredth of the largest, and a bubble inside, are left out."""
    from scipy import sparse
    P, T = np.asarray(points, float), np.asarray(triangles, int)
    ends = np.concatenate([T[:, [0, 1]], T[:, [1, 2]]])
    _, piece = sparse.csgraph.connected_components(sparse.csr_matrix(
        (np.ones(len(ends)), (ends[:, 0], ends[:, 1])), (len(P), len(P))), directed=False)
    piece = piece[T[:, 0]]
    parts = [T[piece == k] for k in np.unique(piece)]
    sizes = [topopt.signed_volume(P, t) for t in parts]
    solids = []
    for t, size in zip(parts, sizes):
        if size > 0.01 * max(sizes):
            used, at = np.unique(t, return_inverse=True)
            solids.append(_solid_of(P[used], at.reshape(-1, 3)))
    if not solids:
        raise TopologyError("the surface did not close into a solid")
    return solids[0] if len(solids) == 1 else Part.Compound(solids)


def _solid_of(points, triangles):
    """The solid whose faces are *triangles* (outward, closed). Written as the kernel's own
    BREP text and read back: 12,000 triangles take about a second, where making the shape
    from a mesh and sewing it took ten to twenty."""
    P, T = np.asarray(points, float), np.asarray(triangles, int)
    ends = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])
    pairs, edge = np.unique(np.sort(ends, 1), axis=0, return_inverse=True)
    edge = edge.reshape(3, -1).T                        # each triangle's three edges
    ahead = (ends[:, 0] < ends[:, 1]).reshape(3, -1).T  # and whether it runs along each
    if not (np.bincount(edge.ravel()) == 2).all():
        raise TopologyError("the surface did not close into a solid")
    along = P[pairs[:, 1]] - P[pairs[:, 0]]
    length = np.linalg.norm(along, axis=1)
    x = P[T[:, 1]] - P[T[:, 0]]
    normal = np.cross(x, P[T[:, 2]] - P[T[:, 0]])
    size = np.linalg.norm(normal, axis=1)
    if length.min() < 1e-6 or size.min() < 1e-12:
        raise TopologyError("the surface has a triangle of no size")
    along, normal = along / length[:, None], normal / size[:, None]
    x /= np.linalg.norm(x, axis=1)[:, None]
    row = lambda *parts: " ".join(repr(float(v)) for part in parts for v in part)
    nv, ne, nt = len(P), len(pairs), len(T)
    total = nv + ne + 2 * nt + 2        # the text counts its shapes from the last
    out = ["", "CASCADE Topology V1, (c) Matra-Datavision", "Locations 0", "Curve2ds 0", f"Curves {ne}"]
    out += [f"1 {row(P[a], d)} " for (a, _), d in zip(pairs, along)]
    out += ["Polygon3D 0", "PolygonOnTriangulations 0", f"Surfaces {nt}"]
    out += [f"1 {row(P[t[0]], n, u, v)} " for t, n, u, v in zip(T, normal, x, np.cross(normal, x))]
    out += ["Triangulations 0", "", f"TShapes {total}"]
    out += [f"Ve\n1e-07\n{row(p)}\n0 0\n\n0101101\n*" for p in P]
    out += [f"Ed\n 1e-07 1 1 0\n1  {i + 1} 0 0 {float(w)!r}\n0\n\n0101000\n+{total - a} 0 -{total - b} 0 *"
            for i, ((a, b), w) in enumerate(zip(pairs, length))]
    for i, (e, way) in enumerate(zip(edge, ahead)):
        sides = " ".join(f"{'+' if w else '-'}{total - nv - k} 0" for k, w in zip(e, way))
        out.append(f"Wi\n\n0101100\n{sides} *\nFa\n0  1e-07 {i + 1} 0\n\n0101000\n"
                   f"+{total - nv - ne - 2 * i} 0 *")
    out.append("Sh\n\n0101000\n" + " ".join(f"+{total - nv - ne - 2 * i - 1} 0" for i in range(nt)) + " *")
    out.append("So\n\n1100000\n+2 0 *\n\n+1 0 ")
    solid = Part.Shape()
    solid.importBrepFromString("\n".join(out))
    return solid


def topology(space=None, fixed=None, loads=None, keep=None, avoid=None, volume=0.3,
             min_feature_mm=None, cell_mm=None, E_gpa=None, E_source=None, poisson=0.3,
             process=None, max_iterations=None, time_limit_s=None, join_keep=True,
             k_w_mk=None, k_source=None, margin_mm=None, clear_holes=False, cells=None,
             triangles=None, beyond_keep=False, max_stress_mpa=None):
    """The program function: the optimized solid. With `join_keep` (default) it is
    trimmed to the exact `space`, the exact `keep` shapes are fused in and the exact
    `avoid` shapes cut out, so a bolt face, a bore or the space's wall is exact."""
    if process is not None and process not in PROCESSES:
        raise TopologyError(f"`process` is one of {', '.join(PROCESSES)} (got {process!r})")
    pb = Problem(space, fixed, loads, keep, avoid, volume, min_feature_mm, cell_mm, poisson,
                 max_iterations, time_limit_s, margin_mm, clear_holes, cells, beyond_keep,
                 max_stress_mpa)
    triangles = int(_number(triangles or MAX_TRIANGLES, "triangles", 1000, MAX_TRIANGLES))
    data, kept = result(pb)
    key = pb.key()
    cuts = ((pb.keep, pb.avoid, pb.space if pb.given_space else None) if join_keep
            else ([], [], None))
    try:
        shape, skipped = _shape_of(key, data, cuts, join_keep, triangles)
    except (RuntimeError, Part.OCCError) as exc:
        raise TopologyError(f"the optimized shape did not make a solid ({exc}): it is likely "
                            f"too thin for the grid; raise `volume` or `min_feature_mm`") from None
    info = numbers(pb, data, E_gpa, E_source, process, kept, k_w_mk, k_source)
    if skipped:
        info["not_trimmed"] = skipped
        info["summary"] += ("; NOT trimmed by " + ", ".join(skipped)
                            + " (the boolean failed: the surface there is the smooth one)")
    info["faces"] = len(shape.Faces)
    info.update(_joins(shape, pb.keep if join_keep else [], "keep" not in skipped))
    if info["pieces"] > 1 or info["unjoined_keeps"]:
        info["summary"] += (f"; NOT ONE PART: {info['pieces']} separate pieces (a kept region "
                            "with no load or support on it has nothing to be joined by)")
    print("topology: " + info["summary"])
    LAST.clear()
    LAST.update(info)
    return shape


def _shape_of(key, data, cuts, join_keep, triangles):
    """(the solid, the trims that failed): never kept when the solve was cut by time."""
    if data["stopped"] == "time":
        shape = _joined(_solid(data, cuts[0], cuts[2], triangles), *cuts)
        return shape, list(TRIM_SKIPPED)
    return opcache.memo("topology-solid", (key, _mesher_version(), bool(join_keep), triangles),
                        lambda: _kept_solid(key, data, *cuts, triangles=triangles))


def _joins(shape, keeps, joined=False):
    """How many separate pieces the result is, and which `keep` regions (by their
    place in the list) are not in the largest."""
    solids = sorted(shape.Solids, key=lambda s: -s.Volume)
    if not solids:
        return {"pieces": 0, "unjoined_keeps": list(range(len(keeps)))}
    if len(solids) == 1 and joined:         # they were fused into the one piece there is
        return {"pieces": 1, "unjoined_keeps": []}
    main = solids[0]
    out = [i for i, k in enumerate(keeps)
           if k.Solids and main.common(k).Volume < 0.5 * k.Volume]
    return {"pieces": len(solids), "unjoined_keeps": out}


#: The numbers of the last `topology()` a program ran (for its answer).
LAST: dict = {}


def _kept_solid(key, data, keeps, avoids=(), space=None, triangles=MAX_TRIANGLES):
    """The solid, from its exact BREP on disk when a kernel made it before (making
    it from the triangles and fusing the keeps took 13 s for a 12,000-triangle
    bracket; reading it back takes well under one)."""
    disk_key = (key, _mesher_version(), [_key(k) for k in keeps], [_key(a) for a in avoids],
                _key(space) if space is not None else None, triangles)
    hit, text = diskcache.get("topology-solid", disk_key)
    if hit and text:
        shape = Part.Shape()
        try:
            shape.importBrepFromString(text)
            solids = shape.Solids
            if solids:
                return (solids[0] if len(solids) == 1 else shape), []
        except Exception:
            pass
    shape = _joined(_solid(data, keeps, space, triangles), keeps, avoids, space)
    skipped = list(TRIM_SKIPPED)
    if not skipped:         # a failed trim is tried again next time, and said every time
        diskcache.put("topology-solid", disk_key, shape.exportBrepToString())
    return shape, skipped


def _less(solid, cuts):
    """*solid* without what *cuts* share with it, as solids; itself where they only touch."""
    into = [c for c in cuts if c.BoundBox.intersect(solid.BoundBox)
            and solid.common(c).Volume > 1e-6 * solid.Volume]
    return solid.cut(into).Solids if into else [solid]


def _joined(shape, keeps, avoids=(), space=None):
    """The trimmed solid: within the exact `space`, the exact `keep` shapes fused in,
    the exact `avoid` shapes cut out. A step that fails is skipped and named in
    TRIM_SKIPPED, never a refusal: the untrimmed surface is still the design."""
    TRIM_SKIPPED.clear()
    out = shape

    def step(name, make):
        nonlocal out
        try:
            r = make(out)
            solids = r.Solids
            if solids and r.isValid():
                out = solids[0] if len(solids) == 1 else Part.Compound(solids)
                return
        except Exception:
            pass
        TRIM_SKIPPED.append(name)
    solids = [x for k in keeps for x in k.Solids]
    cuts = [x for a in avoids for x in a.Solids]
    # The surface is cut before the kept bodies join it, and they on their own: cut
    # together along a held face, that face and the material beside it became one, and
    # nothing could tell any more which part of it is held.
    solids = [y for x in solids for y in _less(x, cuts)]
    steps = [(name, make) for name, make, there in (
        ("the space", lambda s: s.common(space), space is not None),
        ("avoid", lambda s: s.cut(cuts), cuts),
        ("keep", lambda s: s.fuse(solids), solids)) if there]
    # All of them, looked at once: a look at every facet takes as long as a boolean.
    try:
        whole = shape
        for _, make in steps:
            whole = make(whole)
        if whole.Solids and whole.isValid():
            return whole.Solids[0] if len(whole.Solids) == 1 else Part.Compound(whole.Solids)
    except Exception:
        pass
    for name, make in steps:        # one failed: one at a time, to name it and keep the rest
        step(name, make)
    return out


#: The trims `_joined` could not make on the last solid.
TRIM_SKIPPED: list = []


def topology_preview(space=None, fixed=None, loads=None, keep=None, avoid=None, volume=0.3,
                     min_feature_mm=None, cell_mm=None, E_gpa=None, E_source=None,
                     poisson=0.3, process=None, max_iterations=None, time_limit_s=None,
                     k_w_mk=None, k_source=None, margin_mm=None, max_stress_mpa=None):
    """The `simulate("topology")` query: the numbers, never a body (read-only)."""
    try:
        if process is not None and process not in PROCESSES:
            raise TopologyError(f"`process` is one of {', '.join(PROCESSES)} (got {process!r})")
        pb = Problem(space, fixed, loads, keep, avoid, volume, min_feature_mm, cell_mm,
                     poisson, max_iterations, time_limit_s, margin_mm,
                     max_stress_mpa=max_stress_mpa)
        data, kept = result(pb)
        out = numbers(pb, data, E_gpa, E_source, process, kept, k_w_mk, k_source)
    except TopologyError as exc:
        return {"measured": False, "status": "NOT MEASURED", "reasons": [str(exc)],
                "summary": "NOT MEASURED: " + str(exc), "limits": list(LIMITS)}
    out["history"] = data["history"]
    out["use"] = ("the same arguments to `topology(...)` in the program return this shape "
                  "as a solid for `add_body` (kept, so it costs nothing again)")
    return out
