"""Volume, centre and inertia of a solid, right where OCC's own figures are not.

OCC integrates a face with a fixed number of points. On ONE free-form face that wraps right round
a body (a wing or a blade whose whole outline is a single spline, as other CAD programs write
them) that is too few: a plain extrusion of a NACA 0012 outline, valid and closed, read 13 % light
(2026-12-24, OCC as FreeCAD 1.1 has it), and the same after a STEP file. Cut in two at the nose the same solid
is right to 0.4 %. So a solid with such a face is measured from its triangles as well, and where
the two disagree the triangles are used, and said. Every other solid keeps OCC's exact figures."""
from __future__ import annotations

import math

import numpy as np

EXACT = ("Plane", "Cylinder", "Cone", "Sphere", "Toroid")
APART = 5e-3                   # a share of the volume: more than the triangles' own error
FINE = 1e-4                    # their distance from the surface, as a share of the solid's diagonal: a wing
#                                12 % thick reads 0.1 to 0.2 % light (a tenth of it: 0.04 %, in 6 s, not 1)


def _wraps(face):
    """Does a free-form face look both ways: somewhere on it two normals nearly opposite?"""
    if type(face.Surface).__name__ in EXACT:
        return False
    try:
        u0, u1, v0, v1 = face.ParameterRange
        at = [tuple(face.normalAt(u0 + (u1 - u0) * i / 12, v0 + (v1 - v0) * j / 12))
              for i, j in [(k, 6) for k in range(1, 12)] + [(6, k) for k in range(1, 12)]]
    except Exception:          # no normal somewhere: the triangles will tell
        return True
    n = np.array(at)
    return bool((n @ n.T).min() < -0.5)


def _of_triangles(solid):
    """(volume, centre, inertia about the centre at density 1) of the solid's triangles."""
    solid = solid.copy()       # triangles stay on a shape, and its BREP text is a cache's key
    pts, tris = solid.tessellate(max(FINE * solid.BoundBox.DiagonalLength, 1e-4))
    p = np.array([(v.x, v.y, v.z) for v in pts])
    middle = p.mean(axis=0)
    t = (p - middle)[np.array(tris)]
    six = np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2]))
    volume = six.sum() / 6
    whole = t.sum(axis=1)
    centre = (six[:, None] * whole).sum(axis=0) / 24 / volume
    second = (np.einsum("k,kai,kaj->ij", six, t, t) + np.einsum("k,ki,kj->ij", six, whole, whole)) / 120
    second = second / volume - np.outer(centre, centre)
    inertia = abs(volume) * (np.trace(second) * np.eye(3) - second)
    return abs(volume), tuple(map(float, centre + middle)), inertia.tolist()


def of(solid):
    """{volume mm3, centre mm, inertia (density 1, about the centre), off}: `off` is None where the
    figures are OCC's exact ones, else how far OCC's volume was from the one used (a share)."""
    c, m = solid.CenterOfMass, solid.MatrixOfInertia
    out = {"volume": solid.Volume, "centre": (c.x, c.y, c.z), "off": None,
           "inertia": [[m.A11, m.A12, m.A13], [m.A21, m.A22, m.A23], [m.A31, m.A32, m.A33]]}
    if any(map(_wraps, solid.Faces)):
        volume, centre, inertia = _of_triangles(solid)
        if volume > 0 and math.isfinite(volume) and abs(solid.Volume / volume - 1) > APART:
            out.update(volume=math.copysign(volume, solid.Volume), centre=centre, inertia=inertia, off=solid.Volume / volume - 1)
    return out


def volume(shape):
    """A shape's volume, mm3."""
    if not any(_wraps(f) for f in shape.Faces):
        return shape.Volume
    return sum(of(s)["volume"] for s in shape.Solids) if shape.Solids else shape.Volume


def note(off):
    return (f"one face wraps right round it, where the CAD kernel's own volume reads {100 * abs(off):.0f} % "
            f"{'low' if off < 0 else 'high'}: its volume, mass and inertia are measured from fine triangles instead")
