"""Topology optimization of a design region into a body (TOPOLOGY.md).

    topology(space, fixed, loads, keep=None, avoid=None, volume=0.3,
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
import time

import numpy as np

import FreeCAD as App
import Part

from . import diskcache, model, opcache, pick, topopt
from .model import KernelError

V = App.Vector

#: Cells the default grid aims at (about 1 s an iteration on an M4), and the most.
DEFAULT_CELLS = 24_000
MAX_CELLS = 160_000
DEFAULT_ITERATIONS = 120
MAX_ITERATIONS = 300
DEFAULT_SECONDS = 240.0
MAX_SECONDS = 900.0
#: Triangles the solid is decimated to at most (one flat face per triangle).
MAX_TRIANGLES = 12_000
PROCESSES = ("printed", "machined", "cast", "molded", "any")
CACHE_VERSION = "topology-1"

LIMITS = (
    "stiffest for the stated loads only: a load not stated can find the shape weak",
    "stiffness, not strength: no stress limit is in the optimization; run `stress` on "
    "the result with the material's figures",
    "no manufacturing constraint is applied to the shape (overhang, draft, tool access): "
    "the stated process is recorded; measure the result with the process checks",
    "the surface is a smoothed iso-surface of the density on the grid: features finer "
    "than about two cells are not resolved",
)


class TopologyError(Exception):
    """The inputs cannot be optimized; the message is the sentence."""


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
    return opcache.shape_key(shape)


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
    out = []
    for n, ld in enumerate(loads):
        who = f"loads[{n}]"
        if not isinstance(ld, dict):
            raise TopologyError(f"{who} is {{\"at\": region, \"force_n\": [fx, fy, fz]}}")
        extra = set(ld) - {"at", "force_n", "faces"}
        if extra:
            raise TopologyError(f"{who} has no field {sorted(extra)[0]!r}; its fields are "
                                f"`at` (a region) and `force_n` [fx, fy, fz] in N")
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
    return out


class Problem:
    """Everything a run depends on, resolved to shapes and numbers, with its key."""

    def __init__(self, space, fixed, loads, keep=None, avoid=None, volume=0.3,
                 min_feature_mm=None, cell_mm=None, poisson=0.3, max_iterations=None,
                 time_limit_s=None):
        spaces = _regions(space, "`space`")
        if not spaces:
            raise TopologyError("`space` is the region material may go in: a Part solid "
                                "or a body's name")
        self.space = spaces[0] if len(spaces) == 1 else spaces[0].fuse(spaces[1:])
        if not self.space.Solids:
            raise TopologyError("`space` has no solid: it is the VOLUME material may fill")
        self.keep = _regions(keep, "`keep`")
        self.avoid = _regions(avoid, "`avoid`")
        self.fixed = _regions(fixed, "`fixed`")
        if not self.fixed:
            raise TopologyError("nothing is held (`fixed`): with no support every shape "
                                "is free to move, so none is stiffest")
        self.loads = _loads(loads)
        self.volume = _number(volume, "volume", 0.02, 0.9)
        self.poisson = _number(poisson, "poisson", 0.0, 0.49)
        self.max_iterations = int(_number(max_iterations or DEFAULT_ITERATIONS,
                                          "max_iterations", 5, MAX_ITERATIONS))
        self.seconds = _number(time_limit_s or DEFAULT_SECONDS, "time_limit_s", 5, MAX_SECONDS)
        box = model.bbox(self.space)
        for k in self.keep:
            box.add(model.bbox(k))
        self.box = box
        dims = (box.XLength, box.YLength, box.ZLength)
        said = []
        if cell_mm is not None:
            h = _number(cell_mm, "cell_mm", positive=True)
            said.append(f"cell {h:g} mm stated")
        else:
            h = (dims[0] * dims[1] * dims[2] / DEFAULT_CELLS) ** (1 / 3)
            if min_feature_mm is not None:
                h = min(h, _number(min_feature_mm, "min_feature_mm", positive=True) / 3)
            h = max(h, min(dims) / 64.0) if min(dims) > 0 else h
            said.append(f"cell {h:.3g} mm chosen for about {DEFAULT_CELLS:,} cells"
                        + (" or a third of `min_feature_mm`" if min_feature_mm else ""))
        counts = [topopt.round_up(max(4, int(math.ceil(d / h)) + 2), 4) for d in dims]
        cells = counts[0] * counts[1] * counts[2]
        if cells > MAX_CELLS:
            grow = (cells / MAX_CELLS) ** (1 / 3)
            h *= grow
            counts = [topopt.round_up(max(4, int(math.ceil(d / h)) + 2), 4) for d in dims]
            said.append(f"made coarser to {h:.3g} mm: more than {MAX_CELLS:,} cells would not "
                        f"solve in time")
        self.h = h
        self.n = tuple(counts)
        mid = box.Center
        self.origin = (mid.x - counts[0] * h / 2, mid.y - counts[1] * h / 2,
                       mid.z - counts[2] * h / 2)
        mf = min_feature_mm if min_feature_mm is not None else 3 * h
        self.min_feature = float(mf)
        self.radius = max(1.5, self.min_feature / (2 * h))
        if min_feature_mm is not None and min_feature_mm < 3 * h:
            said.append(f"`min_feature_mm` {min_feature_mm:g} is under three cells "
                        f"({3 * h:.3g} mm): features are about {3 * h:.3g} mm at the finest")
        self.said = said

    def key(self):
        parts = [CACHE_VERSION, _key(self.space),
                 [_key(s) for s in self.keep], [_key(s) for s in self.avoid],
                 [_key(s) for s in self.fixed],
                 [([_key(s) for s in r], f.tolist()) for r, f in self.loads],
                 round(self.volume, 6), round(self.poisson, 6), round(self.h, 9), self.n,
                 round(self.radius, 6), self.max_iterations, _solver_version()]
        return hashlib.sha1(json.dumps(parts, default=str).encode()).hexdigest()


_SOLVER = [None]


def _solver_version():
    if _SOLVER[0] is None:
        h = hashlib.sha1()
        here = os.path.dirname(__file__)
        for name in ("topopt.py", "topology.py"):
            with open(os.path.join(here, name), "rb") as f:
                h.update(f.read())
        _SOLVER[0] = h.hexdigest()[:12]
    return _SOLVER[0]


def _solve(pb: Problem):
    """The result as plain data (JSON-safe) for the disk cache."""
    started = time.monotonic()
    n, h, o = pb.n, pb.h, pb.origin
    nodes = tuple(c + 1 for c in n)
    space = _inside(pb.space, o, h, n, 0.5)
    keep = np.zeros(n, bool)
    for s in pb.keep:
        keep |= _inside(s, o, h, n, 0.5)
    avoid = np.zeros(n, bool)
    for s in pb.avoid:
        avoid |= _inside(s, o, h, n, 0.5)
    fixed_nodes = _node_mask(pb.fixed, o, h, nodes)
    grid = topopt.Grid(*n)
    force = np.zeros(grid.ndof)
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

    material = (space | keep) & ~avoid
    for i, (regions, f) in enumerate(pb.loads):
        m = _node_mask(regions, o, h, nodes)
        # a load node must sit at a corner of material (or of a cell kept for it)
        near_material = touching(m) & material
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
        for k in range(3):
            force[3 * ids + k] += f[k] / len(ids)
        load_nodes |= m
        loaded.append(int(len(ids)))
        keep |= touching(m) & material
    fixed_ids = grid.nid[fixed_nodes]
    if not len(fixed_ids):
        raise TopologyError("`fixed` holds no node of the grid: the region is outside "
                            "the design's box")
    fixed_material = touching(fixed_nodes) & material
    if not fixed_material.any():
        raise TopologyError("`fixed` touches no material of `space` or `keep`, so nothing "
                            "holds the design: put the region on it")
    keep |= fixed_material
    fixed_dofs = (3 * fixed_ids[:, None] + np.arange(3)).ravel()
    design = space & ~keep & ~avoid
    solid = keep & ~avoid
    if not design.any():
        raise TopologyError("no cell of `space` is free to change once `keep` and `avoid` "
                            "are taken out")
    deadline = time.monotonic() + pb.seconds
    full = topopt.full_compliance(n, design.ravel(), solid.ravel(), force, fixed_dofs, pb.poisson)
    dens, history, stopped = topopt.optimize(
        n, design.ravel(), solid.ravel(), force, fixed_dofs, pb.volume, pb.radius,
        nu=pb.poisson, max_iterations=pb.max_iterations, deadline=deadline)
    dens = dens.reshape(n)
    verts, tris = topopt.surface(dens)
    last = history[-1] if history else {}
    out = {
        "grid": list(n), "cell_mm": pb.h, "origin_mm": list(o),
        "cells": {"space": int(space.sum()), "kept": int(solid.sum()),
                  "avoided": int((avoid & space).sum()), "free": int(design.sum())},
        "held_nodes": int(len(fixed_ids)), "loaded_nodes": loaded,
        "iterations": len(history), "stopped": stopped,
        "compliance_grid": last.get("compliance"), "full_compliance_grid": full,
        "volume_fraction": last.get("volume"), "grey": last.get("grey"),
        "history": [{k: (round(v, 6) if isinstance(v, float) else v) for k, v in r.items()}
                    for r in history[:: max(1, len(history) // 30)] + history[-1:]],
        "solid_cells": int((dens > 0.5).sum()),
        "verts": [[round(float(c), 4) for c in p] for p in verts],
        "tris": tris.tolist(),
        "seconds": round(time.monotonic() - started, 2),
    }
    return out


def result(pb: Problem):
    """(data, kept): the run for *pb*, from memory, disk or a solve."""
    key = pb.key()

    def compute():
        return diskcache.cached("topology", key, lambda: _solve(pb), min_seconds=0)
    hit, _ = diskcache.get("topology", key)
    data = opcache.memo("topology-data", (key,), compute, weight=lambda d: len(d["tris"]) // 4)
    return data, hit


# ── the answer and the solid ────────────────────────────────────────────────

def _scale(data, E):
    """Compliance in N*mm for a modulus E (MPa): the grid is solved for E = 1 and a
    cell of 1, and a hexahedron's stiffness goes as E times its size."""
    c = data.get("compliance_grid")
    if c is None or E is None:
        return None
    return c / (E * data["cell_mm"])


def numbers(pb, data, E_gpa=None, E_source=None, process=None, kept=False):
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
        "process": process or "any",
    }
    if E:
        out["compliance_nmm"] = round(_scale(data, E), 6)
        out["full_space_compliance_nmm"] = round(data["full_compliance_grid"] / (E * data["cell_mm"]), 6)
        out["E_gpa"] = E_gpa
        out["E_source"] = E_source or "guess"
    stop = {"settled": "settled (no cell moved more than 1 % in an iteration at full "
                       "sharpness)",
            "iterations": f"stopped at the iteration limit ({pb.max_iterations}); "
                          f"`max_iterations` gives more",
            "time": f"stopped at the time limit ({pb.seconds:g} s): the shape is not "
                    f"finished; `time_limit_s` gives more"}[data["stopped"]]
    out["summary"] = (
        f"{data['iterations']} iterations on {data['grid'][0]}x{data['grid'][1]}x"
        f"{data['grid'][2]} cells of {data['cell_mm']:.3g} mm, {stop}; "
        f"{100 * (data['volume_fraction'] or 0):.1f} % of the space filled (target "
        f"{100 * pb.volume:.0f} %), "
        + (f"{out['stiffness_vs_full_space']:.2f} of the full space's stiffness for "
           f"{100 * pb.volume:.0f} % of its material, " if out["stiffness_vs_full_space"] else "")
        + f"{100 * (data['grey'] or 0):.1f} % of free cells neither solid nor empty"
        + (f"; compliance {out['compliance_nmm']:.4g} N*mm at E {E_gpa:g} GPa" if E else "")
        + (" (kept from an earlier run)" if kept else ""))
    return out


def _solid(data):
    """The faceted solid, in world coordinates, decimated to MAX_TRIANGLES."""
    import Mesh
    v = np.asarray(data["verts"], float) * data["cell_mm"] + np.asarray(data["origin_mm"])
    t = np.asarray(data["tris"], int)
    if not len(t):
        raise TopologyError("the optimization left no material above half density")
    mesh = Mesh.Mesh([[tuple(v[a]), tuple(v[b]), tuple(v[c])] for a, b, c in t])
    if mesh.CountFacets > MAX_TRIANGLES:
        try:
            mesh.decimate(data["cell_mm"] * 0.15, 1.0 - MAX_TRIANGLES / mesh.CountFacets)
        except Exception:
            pass
    if not mesh.isSolid():
        mesh.harmonizeNormals()
    faces = Part.Shape()
    faces.makeShapeFromMesh(mesh.Topology, data["cell_mm"] * 0.01)
    try:
        solid = Part.Solid(Part.Shell(faces.Faces))
    except Exception as exc:
        raise TopologyError(f"the surface did not close into a solid ({exc})") from None
    if solid.Volume < 0:
        solid = solid.reversed()
    if not solid.isValid():
        solid.fix(1e-4, 1e-4, 1e-4)
    if not solid.isValid():
        raise TopologyError("the surface did not make a valid solid")
    return solid


def topology(space, fixed, loads, keep=None, avoid=None, volume=0.3, min_feature_mm=None,
             cell_mm=None, E_gpa=None, E_source=None, poisson=0.3, process=None,
             max_iterations=None, time_limit_s=None, join_keep=True):
    """The program function: the optimized solid. With `join_keep` (default) the
    exact `keep` shapes are fused in, so a bolt face or bore is the exact one."""
    if process is not None and process not in PROCESSES:
        raise TopologyError(f"`process` is one of {', '.join(PROCESSES)} (got {process!r})")
    pb = Problem(space, fixed, loads, keep, avoid, volume, min_feature_mm, cell_mm, poisson,
                 max_iterations, time_limit_s)
    data, kept = result(pb)
    key = pb.key()
    shape = opcache.memo("topology-solid", (key, bool(join_keep)),
                         lambda: _joined(_solid(data), pb.keep if join_keep else []))
    info = numbers(pb, data, E_gpa, E_source, process, kept)
    print("topology: " + info["summary"])
    LAST.clear()
    LAST.update(info)
    return shape


#: The numbers of the last `topology()` a program ran (for its answer).
LAST: dict = {}


def _joined(shape, keeps):
    solids = [s for k in keeps for s in k.Solids]
    if not solids:
        return shape
    try:
        fused = shape.fuse(solids)
        fused = fused.removeSplitter() if len(fused.Faces) < 4000 else fused
        if fused.Solids and fused.isValid():
            return fused.Solids[0] if len(fused.Solids) == 1 else fused
    except Exception:
        pass
    return shape


def topology_preview(space, fixed, loads, keep=None, avoid=None, volume=0.3,
                     min_feature_mm=None, cell_mm=None, E_gpa=None, E_source=None,
                     poisson=0.3, process=None, max_iterations=None, time_limit_s=None):
    """The `simulate("topology")` query: the numbers, never a body (read-only)."""
    try:
        if process is not None and process not in PROCESSES:
            raise TopologyError(f"`process` is one of {', '.join(PROCESSES)} (got {process!r})")
        pb = Problem(space, fixed, loads, keep, avoid, volume, min_feature_mm, cell_mm,
                     poisson, max_iterations, time_limit_s)
        data, kept = result(pb)
    except TopologyError as exc:
        return {"measured": False, "status": "NOT MEASURED", "reasons": [str(exc)],
                "summary": "NOT MEASURED: " + str(exc), "limits": list(LIMITS)}
    out = numbers(pb, data, E_gpa, E_source, process, kept)
    out["history"] = data["history"]
    out["use"] = ("the same arguments to `topology(...)` in the program return this shape "
                  "as a solid for `add_body` (kept, so it costs nothing again)")
    return out
