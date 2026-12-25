"""The fitted engine's mesh: cells that follow the bodies' own skins, with thin layers along them.

Blocks fill the domain, are halved toward each skin until they are the size asked for there, and
are pulled onto it; layers are then grown off it (OpenFOAM's blockMesh and snappyHexMesh, which
`cfd_engine.py` runs on the files written here). `flow_detail.py`'s regions say where and how
fine. Metres throughout; the caller's mm end at its door.

No FreeCAD, nothing but numpy: `tests/test_cfd_engine.py`."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import numpy as np

#: Cells from one size to the next, away from a skin.
BETWEEN = 3
#: Each layer this much thicker than the one before it.
GROWTH = 1.25
#: Where the middle of the first cell is wanted, in wall units: well inside the range a wall
#: function is made for (about 30 to 300), low enough for a short body.
WANTED_Y_PLUS = 50.0
MOST_LAYERS = 14
SIDE_NAMES = ("x0", "x1", "y0", "y1", "z0", "z1")
HEAD = "FoamFile{version 2.0; format ascii; class %s; object %s;}\n"


@dataclass
class Skin:
    """One patch of a body: its triangles (n, 3, 3) and how it is meshed. *cell*: the size wanted
    at it; *layers*, *first*: how many along it and the first one's thickness."""
    name: str
    body: int
    triangles: np.ndarray
    cell: float
    layers: int = 0
    first: float = 0.0
    lines: list = field(default_factory=list)       # its sharp edges, each (n, 3) points along one


@dataclass
class Mesh:
    lo: np.ndarray
    hi: np.ndarray
    base: float                         # the largest cell
    skins: list
    boxes: list = field(default_factory=list)       # (lo, hi, cell): refined inside
    sides: dict = field(default_factory=dict)       # "x0" -> "wall" | "patch" | "symmetry"
    side_layers: tuple = (0, 0.0)
    inside: tuple = ()
    thin: list = field(default_factory=list)        # (body, its thin edges as lines, cell): a wing's trailing edge

    def level(self, cell):
        """How many halvings bring the largest cell to *cell* (a tenth over is let be)."""
        return max(0, math.ceil(math.log2(self.base / cell) - 0.14))

    def size(self, cell):
        return self.base / 2 ** self.level(cell)


def vec(v):
    return "(" + " ".join(f"{float(x):.10g}" for x in v) + ")"


def base_cell(lo, hi, cells):
    """The largest cell: a whole number of halvings above the largest of *cells*, no more than a
    quarter of the domain's thinnest way or a tenth of its longest."""
    size = np.asarray(hi, float) - np.asarray(lo, float)
    most = min(size.min() / 4, size.max() / 10)
    cell = max(cells) if cells else most
    if cell >= most:
        return float(most)
    return float(cell * 2 ** math.floor(math.log2(most / cell)))


def layers_for(cell, speed, length, viscosity, count=None, first=None, y_plus=None, laminar=False):
    """(how many layers, the first one's thickness, m) along a skin of *cell* cells: the first
    from the friction a flat plate of this *length* has at this speed (Schlichting's 0.058 /
    Re^0.2), the rest growing by `GROWTH` until they meet the cells outside. In slow flow, where
    that would be thicker than the cell, or laminar, the cells themselves resolve the skin's
    layer and three thin ones help."""
    if first is None:
        reynolds = max(speed * length / viscosity, 1.0)
        friction = speed * math.sqrt(0.5 * 0.058 / reynolds ** 0.2)
        first = 2 * (y_plus or WANTED_Y_PLUS) * viscosity / max(friction, 1e-30)
        if y_plus is None and (laminar or first > 0.4 * cell):
            return count or 3, 0.25 * cell
    first = min(first, 0.6 * cell)
    if count is None:
        count = 1 + int(max(0, math.log(max(0.55 * cell / first, 1)) / math.log(GROWTH)))
        count = min(max(count, 2), MOST_LAYERS)
    return int(count), float(first)


def _area(triangles):
    return float(np.linalg.norm(np.cross(triangles[:, 1] - triangles[:, 0],
                                         triangles[:, 2] - triangles[:, 0]), axis=1).sum() / 2)


def expected_cells(mesh):
    """About how many cells it will have, before it is made."""
    size = mesh.hi - mesh.lo
    total = float(np.prod(np.maximum(size / mesh.base, 1)))
    for skin in mesh.skins:
        cell = mesh.size(skin.cell)
        lo, hi = skin.triangles.min((0, 1)), skin.triangles.max((0, 1))
        total += _area(skin.triangles) / cell ** 2 * (skin.layers + BETWEEN)
        off = BETWEEN * cell
        for step in range(1, mesh.level(skin.cell)):
            wide = cell * 2 ** step
            d = np.minimum(hi + off, mesh.hi) - np.maximum(lo - off, mesh.lo)
            total += BETWEEN * 2 * (d[0] * d[1] + d[1] * d[2] + d[0] * d[2]) / wide ** 2
            off += BETWEEN * wide
    for lo, hi, cell in mesh.boxes:
        total += float(np.prod(np.maximum(np.minimum(hi, mesh.hi) - np.maximum(lo, mesh.lo), 0))) / mesh.size(cell) ** 3
    for body, lines, cell in mesh.thin:
        long = sum(float(np.linalg.norm(np.diff(x, axis=0), axis=1).sum()) for x in lines)
        around, size = max([mesh.size(s.cell) for s in mesh.skins if s.body == body], default=0.0), mesh.size(cell)
        while size < 0.99 * around:
            total += long / size * (2 * BETWEEN + 1) ** 2 / 2       # the two edges of a rim share theirs
            size *= 2
    return int(total)


def coarser(mesh, by):
    """The same mesh with every size, the layers' too, this much larger."""
    return Mesh(mesh.lo, mesh.hi, mesh.base * by, [
        Skin(s.name, s.body, s.triangles, s.cell * by, s.layers, s.first * by, s.lines) for s in mesh.skins],
        [(a, b, c * by) for a, b, c in mesh.boxes], dict(mesh.sides),
        (mesh.side_layers[0], mesh.side_layers[1] * by), mesh.inside, [(b, x, c * by) for b, x, c in mesh.thin])


# ── the surface ─────────────────────────────────────────────────────────────

def open_edges(triangles, tolerance):
    """How many edges of a skin are not shared by exactly two triangles, its corners joined
    where they are within *tolerance*: none for one that is closed."""
    if not len(triangles):
        return 0
    corners = np.rint(triangles.reshape(-1, 3) / tolerance).astype(np.int64)
    _, at = np.unique(corners, axis=0, return_inverse=True)
    at = at.reshape(-1, 3)
    at = at[(at[:, 0] != at[:, 1]) & (at[:, 1] != at[:, 2]) & (at[:, 0] != at[:, 2])]
    edges = np.sort(np.concatenate([at[:, [0, 1]], at[:, [1, 2]], at[:, [2, 0]]]), axis=1)
    _, count = np.unique(edges, axis=0, return_counts=True)
    return int((count % 2 != 0).sum())


def through_the_sides(triangles, lo, hi, reach):
    """A body that ends ON a side of the domain is carried *reach* past it, so that nothing is
    left between the two for the mesher to wonder at. What is inside the domain is unchanged."""
    out = triangles.copy()
    for a in range(3):
        near = 1e-6 * (hi[a] - lo[a])
        out[..., a] = np.where(np.abs(out[..., a] - lo[a]) <= near, lo[a] - reach, out[..., a])
        out[..., a] = np.where(np.abs(out[..., a] - hi[a]) <= near, hi[a] + reach, out[..., a])
    return out


def write_stl(path, name, triangles):
    across = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    size = np.linalg.norm(across, axis=1)
    keep = size > 0
    n = across[keep] / size[keep][:, None]
    with open(path, "w") as fh:
        fh.write(f"solid {name}\n")
        for normal, t in zip(n, triangles[keep]):
            fh.write("facet normal %.6g %.6g %.6g\nouter loop\n" % tuple(normal))
            for p in t:
                fh.write("vertex %.10g %.10g %.10g\n" % tuple(p))
            fh.write("endloop\nendfacet\n")
        fh.write(f"endsolid {name}\n")


def write_lines(path, lines):
    """The sharp edges, as OpenFOAM's edge mesh: from the design itself, so that a round skin's
    own triangles are never taken for creases."""
    points, edges = [], []
    for line in lines:
        first = len(points)
        points += list(line)
        edges += [(first + i, first + i + 1) for i in range(len(line) - 1)]
    path.write_text(HEAD % ("featureEdgeMesh", path.name) + f"{len(points)}\n(\n" + "\n".join(map(vec, points))
                    + f"\n)\n{len(edges)}\n(\n" + "\n".join(f"({a} {b})" for a, b in edges) + "\n)\n")


# ── the files ───────────────────────────────────────────────────────────────

def _dictionary(case, name, text):
    path = case / "system" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HEAD % ("dictionary", name) + text)


def write(case, mesh, processes, most_cells):
    """The mesher's files into the folder *case* (a Path)."""
    lo, hi = mesh.lo, mesh.hi
    n = np.maximum(np.rint((hi - lo) / mesh.base), 1).astype(int)
    corners = [(x, y, z) for z in (lo[2], hi[2]) for x, y in (
        (lo[0], lo[1]), (hi[0], lo[1]), (hi[0], hi[1]), (lo[0], hi[1]))]
    faces = {"x0": "(0 4 7 3)", "x1": "(1 2 6 5)", "y0": "(0 1 5 4)", "y1": "(3 7 6 2)", "z0": "(0 3 2 1)",
             "z1": "(4 5 6 7)"}
    _dictionary(case, "blockMeshDict", "scale 1;\nvertices (" + " ".join(map(vec, corners)) + ");\n"
                f"blocks (hex (0 1 2 3 4 5 6 7) ({n[0]} {n[1]} {n[2]}) simpleGrading (1 1 1));\nedges ();\n"
                "boundary (\n" + "\n".join(f"{side} {{type {mesh.sides.get(side, 'wall')}; faces ({faces[side]});}}"
                                           for side in SIDE_NAMES) + "\n);\n")
    split = hierarchical(processes, hi - lo)
    _dictionary(case, "decomposeParDict", f"numberOfSubdomains {processes};\nmethod hierarchical;\n"
                f"coeffs {{n ({split[0]} {split[1]} {split[2]}); order xyz;}}\n")
    if not mesh.skins:
        return
    surfaces = case / "constant" / "triSurface"
    surfaces.mkdir(parents=True, exist_ok=True)
    for skin in mesh.skins:
        reach = 0.5 * mesh.size(skin.cell)
        write_stl(surfaces / f"{skin.name}.stl", skin.name, through_the_sides(skin.triangles, lo, hi, reach))
        if skin.lines:
            write_lines(surfaces / f"{skin.name}.eMesh", [through_the_sides(x, lo, hi, reach) for x in skin.lines])
    geometry = "\n".join(f"{s.name}.stl {{type triSurfaceMesh; name {s.name};}}" for s in mesh.skins)
    geometry += "".join(f"\nbox{i} {{type box; min {vec(a)}; max {vec(b)};}}" for i, (a, b, _) in enumerate(mesh.boxes))
    features = " ".join(f'{{file "{s.name}.eMesh"; level {mesh.level(s.cell)};}}' for s in mesh.skins if s.lines)
    for body, lines, cell in mesh.thin:
        write_lines(surfaces / f"thin{body}.eMesh", [through_the_sides(x, lo, hi, 0.5 * mesh.size(cell)) for x in lines])
        features += f' {{file "thin{body}.eMesh"; level {mesh.level(cell)};}}'
    # what has a thin edge has a tight nose as often: there the skin's own cells may be halved once
    # more where it turns by more than `resolveFeatureAngle` within one
    keen = {body for body, _, _ in mesh.thin}
    surfs = "\n".join(f"{s.name} {{level ({mesh.level(s.cell)} {mesh.level(s.cell) + (s.body in keen)}); "
                      f"patchInfo {{type wall;}}}}" for s in mesh.skins)
    regions = "\n".join(f"box{i} {{mode inside; levels ((1e15 {mesh.level(c)}));}}"
                        for i, (_, _, c) in enumerate(mesh.boxes))
    rows = [(s.name, s.layers, s.first) for s in mesh.skins if s.layers]
    if rows and mesh.side_layers[0]:
        rows += [(side, *mesh.side_layers) for side in SIDE_NAMES if mesh.sides.get(side, "wall") == "wall"]
    layers = "\n".join(f"{name} {{nSurfaceLayers {count}; firstLayerThickness {first:.6g}; expansionRatio {GROWTH};}}"
                       for name, count, first in rows)
    thinnest = min([first for _, _, first in rows], default=1e-3)
    _dictionary(case, "snappyHexMeshDict", f"""castellatedMesh true; snap true; addLayers {'true' if rows else 'false'};
geometry {{
{geometry}
}}
castellatedMeshControls
{{
maxLocalCells {most_cells}; maxGlobalCells {most_cells}; minRefinementCells 0; maxLoadUnbalance 0.1;
nCellsBetweenLevels {BETWEEN};
features ({features});
refinementSurfaces {{
{surfs}
}}
resolveFeatureAngle 30;
refinementRegions {{
{regions}
}}
locationInMesh {vec(mesh.inside)}; allowFreeStandingZoneFaces true;
}}
snapControls {{nSmoothPatch 3; tolerance 2.0; nSolveIter 50; nRelaxIter 5; nFeatureSnapIter 10;
implicitFeatureSnap false; explicitFeatureSnap true; multiRegionFeatureSnap true;}}
addLayersControls
{{
relativeSizes false;
layers {{
{layers}
}}
firstLayerThickness {thinnest:.6g}; expansionRatio {GROWTH}; minThickness {0.2 * thinnest:.6g}; nGrow 0;
featureAngle 130; slipFeatureAngle 30; nRelaxIter 5; nSmoothSurfaceNormals 1; nSmoothNormals 3;
nSmoothThickness 10; maxFaceThicknessRatio 0.5; maxThicknessToMedialRatio 0.3; minMedialAxisAngle 90;
nBufferCellsNoExtrude 0; nLayerIter 50; nRelaxedIter 20;
}}
meshQualityControls
{{
maxNonOrtho 65; maxBoundarySkewness 20; maxInternalSkewness 4; maxConcave 80; minVol 1e-18; minTetQuality 1e-20;
minArea -1; minTwist 0.02; minDeterminant 0.001; minFaceWeight 0.05; minVolRatio 0.01; minTriangleTwist -1;
nSmoothScale 4; errorReduction 0.75; relaxed {{maxNonOrtho 75;}}
}}
mergeTolerance 1e-6;
""")


def write_openings(case, rows):
    """Parts of the sides that become patches of their own: *rows* (name, side, lo, hi)."""
    actions, patches = [], []
    for name, side, lo, hi in rows:
        actions.append(f"{{name {name}; type faceSet; action new; source patchToFace; patch {side};}}\n"
                       f"{{name {name}; type faceSet; action subset; source boxToFace; min {vec(lo)}; max {vec(hi)};}}")
        patches.append(f"{{name {name}; patchInfo {{type patch;}} constructFrom set; set {name};}}")
    _dictionary(case, "topoSetDict", "actions (\n" + "\n".join(actions) + "\n);\n")
    _dictionary(case, "createPatchDict", "pointSync false;\npatches (\n" + "\n".join(patches) + "\n);\n")


def hierarchical(processes, size):
    """*processes* as counts along x, y, z, the most along the longest ways."""
    out, left = [1, 1, 1], processes
    size = np.array(size, float)
    for f in (7, 5, 3, 2):
        while left % f == 0 and left > 1:
            a = int((size / out).argmax())
            out[a] *= f
            left //= f
    out[0] *= left
    return out


# ── what the mesher said ────────────────────────────────────────────────────

def read_check(text):
    """`checkMesh`'s words -> {cells, ok, faults}."""
    got = re.search(r"^\s*cells:\s+(\d+)", text, re.M)
    faults = [line.strip().lstrip("*").strip() for line in text.splitlines() if line.strip().startswith("***")]
    return {"cells": int(got.group(1)) if got else None, "ok": "Mesh OK." in text, "faults": faults}


def read_layers(text, names):
    """snappyHexMesh's last table -> {patch: {layers, thickness_m, share}}."""
    out = {}
    table = text.rfind("overall thickness")
    if table < 0:
        return out
    for line in text[table:].splitlines():
        got = line.split()
        if got and got[0] in names and len(got) >= 5:
            try:
                out[got[0]] = {"layers": float(got[-3]), "thickness_m": float(got[-2]), "share": float(got[-1]) / 100}
            except ValueError:
                continue
    return out
