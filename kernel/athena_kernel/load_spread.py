"""Forces and moments known at points, laid on a meshed surface so that the total force and the total
moment of each stay what they were: how the load on a wing's strips or a blade's rings reaches
`stress` (its load form {faces, point_loads}).

Each row's push is spread over the triangles nearest to its place as a traction A + B x r: A gives the force and B the moment. It is
the way a force-distributing coupling does it. What it is not is the true pressure: the bending,
shear and twist of the part along the line are right, the skin's own bending between ribs is not.

No FreeCAD here (`tests/test_load_spread.py`)."""
from __future__ import annotations

import numpy as np

from . import structural
from .stress_inputs import NotMeasured

WORDS = ("a load given at points is spread over the faces near each point with its force and its moment "
         "kept: the part's bending and twist are right, how the skin bends under its own pressure is not")


def parse(rows, label):
    """[(at, force, moment)] of `point_loads`."""
    if isinstance(rows, dict):
        rows = [rows]
    if not isinstance(rows, list) or not rows:
        raise NotMeasured(f"{label} is a list of {{at_mm, force_n, moment_nmm?}}")
    out = []
    for n, row in enumerate(rows):
        if not isinstance(row, dict) or set(row) - {"at_mm", "force_n", "moment_nmm"} or "at_mm" not in row:
            raise NotMeasured(f"{label}[{n}] is {{at_mm: [x, y, z], force_n: [fx, fy, fz], moment_nmm?: "
                              f"[mx, my, mz]}}, the moment about at_mm")
        try:
            out.append(tuple(np.array(structural.point(row.get(k) or [0.0, 0.0, 0.0], f"{label}[{n}].{k}"))
                             for k in ("at_mm", "force_n", "moment_nmm")))
        except ValueError as exc:
            raise NotMeasured(str(exc)) from None
    return out


def tractions(rows, centres, areas):
    """(triangles, 3) N/mm2: what the *rows* of `parse` put on triangles with these *centres* and
    *areas*, constant on each. The sums of force and moment over the triangles are the rows' own."""
    centres, areas = np.asarray(centres, float), np.asarray(areas, float)
    at = np.array([r[0] for r in rows])
    out = np.zeros_like(centres)
    far = ((centres[:, None] - at[None]) ** 2).sum(-1)                 # squared, triangle to point
    spare = far - far.min(1)[:, None]                                  # nought where the point is the nearest
    apart = ((at[:, None] - at[None]) ** 2).sum(-1)
    for i, (point, force, moment) in enumerate(rows):
        others = apart[i][apart[i] > 1e-12]
        weight = areas.copy()
        if len(others):
            few = min(5, len(areas) - 1)
            wide = max(others.min(), np.partition(spare[:, i], few)[few], 1e-12)
            weight = areas * np.exp(-6 * spare[:, i] / wide)      # to 1/e a twelfth of the way past halfway
        whole = weight.sum()
        centre = weight @ centres / whole
        r = centres - centre
        turn = np.eye(3) * (weight @ (r ** 2).sum(1)) - (r * weight[:, None]).T @ r
        wanted = moment + np.cross(point - centre, force)
        spin = np.linalg.lstsq(turn, wanted, rcond=1e-10)[0]
        if np.linalg.norm(turn @ spin - wanted) > 1e-6 * max(np.linalg.norm(wanted), 1e-12):
            raise NotMeasured("a point load's moment cannot be carried by the faces named: they lie on one "
                              "line, or on one triangle of the mesh (more faces, or a smaller `mesh_mm`)")
        out += (weight / areas)[:, None] * (force / whole + np.cross(spin, r))
    return out
