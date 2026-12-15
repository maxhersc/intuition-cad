"""A printed body's infill in `stress` (TOPOLOGY.md section 6): the walls solid, the
core a lattice of a fraction of the material.

    stress(..., infill={percent, wall_mm | perimeters + line_width_mm, E_gpa?, E_source?,
                        yield_mpa?, yield_source?, pattern?})

No FreeCAD here (numpy and scipy, which the kernel has), so the arithmetic is the
same on every machine and `tests/test_kernel_infill.py` checks it against a sandwich
beam worked by hand.

THE MODEL. Every point within `wall_mm` of the body's surface is printed solid (the
perimeters, and the top and bottom skins, taken as one thickness: said); every point
deeper is the core. The core's modulus and strength are the CALLER'S when stated (a
coupon of that infill, a datasheet), each with its source; otherwise they are
ESTIMATED from the solid's by Gibson and Ashby's scaling for a bending-dominated
cellular solid, E_core = E * rho^2 and strength = 0.3 * yield * rho^1.5 (rho the infill
fraction), and every answer names them as estimates: real patterns differ from it by a
factor of two or more (a rectilinear grid is stiffer in its own plane, a gyroid
closer to it in every direction). The core is isotropic here.

An element of the mesh takes the modulus of the share of its points that lie in the
wall (a Voigt mixture, in six steps). Where the mesh is coarser than the wall this
reads the walls a little stiff, and every answer says the ratio; `mesh_mm` under the
wall thickness resolves them.
"""
from __future__ import annotations

import math

import numpy as np

from . import structural

#: Gibson-Ashby, bending-dominated: modulus and plastic-collapse strength scaling.
GA_E_EXPONENT = 2.0
GA_STRENGTH_C = 0.3
GA_STRENGTH_EXPONENT = 1.5
#: The share of an element in the wall is rounded to one of these steps.
LEVELS = 6
FIELDS = ("percent", "wall_mm", "perimeters", "line_width_mm", "E_gpa", "E_source",
          "yield_mpa", "yield_source", "pattern", "source")


class InfillError(ValueError):
    """The infill cannot be modelled; the message is the sentence."""


def parse(spec, E_solid_gpa, yield_solid, source=None):
    """The infill as numbers: {fraction, wall_mm, E_core (number, tag, text), strength
    (number, tag, text) or None, estimates [names], assumptions [lines]}."""
    from .stress_inputs import stated
    if not isinstance(spec, dict):
        raise InfillError("`infill` is {percent, wall_mm (or perimeters and line_width_mm), "
                          "E_gpa + E_source and yield_mpa + yield_source of the infill if "
                          "known}")
    extra = set(spec) - set(FIELDS)
    if extra:
        raise InfillError(f"`infill` has no field {sorted(extra)[0]!r}; its fields are "
                          f"{', '.join(FIELDS)}")
    try:
        pct = structural.number(spec.get("percent"), "infill.percent", positive=True)
    except ValueError:
        raise InfillError("`infill.percent` is needed: the infill density in percent "
                          "(0 to 100)") from None
    if pct > 100:
        raise InfillError(f"`infill.percent` is at most 100 (got {pct:g})")
    rho = pct / 100.0
    src = spec.get("source") or source
    assumptions = []
    if spec.get("wall_mm") is not None:
        try:
            wall = structural.number(spec["wall_mm"], "infill.wall_mm", positive=True)
        except ValueError as exc:
            raise InfillError(str(exc)) from None
        wall_said = f"{wall:g} mm stated"
    elif spec.get("perimeters") is not None and spec.get("line_width_mm") is not None:
        try:
            per = structural.number(spec["perimeters"], "infill.perimeters", positive=True)
            lw = structural.number(spec["line_width_mm"], "infill.line_width_mm", positive=True)
        except ValueError as exc:
            raise InfillError(str(exc)) from None
        wall = per * lw
        wall_said = f"{per:g} perimeters x {lw:g} mm = {wall:g} mm"
    else:
        raise InfillError("`infill` needs the solid wall's thickness: `wall_mm`, or "
                          "`perimeters` and `line_width_mm`")
    assumptions.append(
        f"printed with {pct:g} % infill: within {wall:.3g} mm of the surface solid "
        f"({wall_said}; the top and bottom skins taken as the same thickness), deeper the "
        f"infill" + (f" ({spec['pattern']})" if spec.get("pattern") else ""))
    estimates = []
    if spec.get("E_gpa") is not None:
        E_core = stated(spec["E_gpa"], spec.get("E_source") or src, "infill.E_gpa", "GPa")
    else:
        value = E_solid_gpa * rho ** GA_E_EXPONENT
        E_core = (value, "calculated",
                  f"calculated, an ESTIMATE: Gibson-Ashby E x rho^2 = {E_solid_gpa:g} x "
                  f"{rho:g}^2; real infill patterns differ from it by a factor of two or "
                  f"more: give `infill.E_gpa` with a source to use a measured one")
        estimates.append("infill.E_gpa")
    strength = None
    if spec.get("yield_mpa") is not None:
        strength = stated(spec["yield_mpa"], spec.get("yield_source") or src,
                          "infill.yield_mpa", "MPa")
    elif yield_solid is not None:
        value = GA_STRENGTH_C * yield_solid * rho ** GA_STRENGTH_EXPONENT
        strength = (value, "calculated",
                    f"calculated, an ESTIMATE: Gibson-Ashby 0.3 x yield x rho^1.5 = 0.3 x "
                    f"{yield_solid:g} x {rho:g}^1.5; give `infill.yield_mpa` with a source "
                    f"to use a measured one")
        estimates.append("infill.yield_mpa")
    if E_core[0] > E_solid_gpa:
        raise InfillError(f"the infill's modulus ({E_core[0]:g} GPa) is above the solid's "
                          f"({E_solid_gpa:g} GPa)")
    assumptions.append(f"the infill isotropic, {E_core[0]:.4g} GPa ({E_core[2]})")
    return {"percent": pct, "fraction": rho, "wall_mm": wall, "E_core": E_core,
            "strength": strength, "estimates": estimates, "assumptions": assumptions,
            "pattern": spec.get("pattern")}


def surface_points(nodes, tris, spacing):
    """Points on the surface triangles (6-node, corners first) no farther apart than
    *spacing*, so the distance to the nearest is the distance to the surface within
    about spacing / 2."""
    P = np.asarray(nodes, float)
    out = [P[np.unique(np.asarray([t[:3] for t in tris]).ravel())]]
    for t in tris:
        a, b, c = P[t[0]], P[t[1]], P[t[2]]
        longest = max(np.linalg.norm(b - a), np.linalg.norm(c - a), np.linalg.norm(c - b))
        n = int(math.ceil(longest / spacing))
        if n <= 1:
            continue
        u, w = np.meshgrid(np.arange(n + 1), np.arange(n + 1), indexing="ij")
        m = u + w <= n
        u, w = u[m] / n, w[m] / n
        out.append(a + u[:, None] * (b - a) + w[:, None] * (c - a))
    return np.concatenate(out)


def depths(mesh, wall):
    """(each node's distance to the surface, each element's share of points in the
    wall): the share is over its ten nodes and its centre."""
    from scipy.spatial import cKDTree
    P = np.asarray(mesh.nodes, float)
    tree = cKDTree(surface_points(mesh.nodes, mesh.tris, max(wall / 3.0, 1e-3)))
    node_depth, _ = tree.query(P)
    T = np.asarray(mesh.tets, int)
    centre_depth, _ = tree.query(P[T[:, :4]].mean(1))
    inside = np.concatenate([node_depth[T] <= wall, (centre_depth <= wall)[:, None]], 1)
    return node_depth, inside.mean(1)


def materials(mesh, spec, E_mpa, nu, rho_t_mm3=None):
    """Set `mesh.regions` to the wall share of each element (in LEVELS steps, region
    1 the core .. LEVELS the wall) and return ({region: fem.Material}, node depths,
    the share of elements that are mixed)."""
    from . import fem
    node_depth, share = depths(mesh, spec["wall_mm"])
    level = np.rint(share * (LEVELS - 1)).astype(int)
    mesh.regions = [int(v) + 1 for v in level]
    Ec = spec["E_core"][0] * 1000.0
    out = {}
    for k in range(LEVELS):
        f = k / (LEVELS - 1)
        rho = None if rho_t_mm3 is None else rho_t_mm3 * (f + (1 - f) * spec["fraction"])
        out[k + 1] = fem.Material(f * E_mpa + (1 - f) * Ec, nu, rho)
    mixed = float(((level > 0) & (level < LEVELS - 1)).mean())
    return out, node_depth, mixed
