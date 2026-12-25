"""A mesh one cell deep, for a shape that is the same all the way along one axis between two
symmetry sides: a wing's section, a duct's, a spoiler over a road.

gmsh (the program the stress solver uses, a separate process) makes the section's mesh, with
layers along the skins thin enough to resolve them, and it is written here as OpenFOAM's own
mesh. A section solved this way takes a fiftieth of the cells the same precision takes in
three dimensions, where the cells along the span must be as small as those across it.

No FreeCAD, nothing but numpy: `tests/test_cfd_engine.py`. Metres."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .cfd_mesh import HEAD, SIDE_NAMES, vec

GROWTH = 1.2
MOST_LAYERS = 60
#: The middle of the first cell, in wall units: well inside the layer that friction rules.
WANTED_Y_PLUS = 0.5
#: How much larger cells may be for each metre further from a skin.
SPREAD = 0.08


@dataclass
class Loop:
    """One closed outline in the section, round a body: its points in order, each segment's patch,
    and `drawn(cell)`, which gives both again for another size."""
    points: np.ndarray
    patches: list
    body: int
    cell: float
    first: float = 0.0
    layers: int = 0
    drawn: object = None


@dataclass
class Flat:
    axis: int
    lo: np.ndarray
    hi: np.ndarray
    loops: list
    sides: dict                                 # "x0" -> "wall" | "patch" | "symmetry", for the four
    boxes: list = field(default_factory=list)   # (lo, hi, cell), 3-D
    base: float = 0.0
    side_layers: tuple = (0, 0.0)

    def across(self):
        """The section's own two axes, so that they and the span are right-handed."""
        return (self.axis + 1) % 3, (self.axis + 2) % 3

    def size(self, cell):
        return cell

    @property
    def skins(self):
        """Its outlines patch by patch, with the names `cfd_mesh.Skin` gives the same things."""
        out = {}
        for p in self.loops:
            for name in p.patches:
                out.setdefault(name, Outline(name, p.body, p.points, p.cell, p.layers, p.first))
        return list(out.values())


@dataclass
class Outline:
    name: str
    body: int
    triangles: np.ndarray           # its loop's points
    cell: float
    layers: int
    first: float


def expected_cells(flat):
    """About how many cells it will have."""
    size = flat.hi - flat.lo
    u, v = flat.across()
    far = 0.5 * math.hypot(size[u], size[v])
    total = 2.3 * size[u] * size[v] / flat.base ** 2
    for p in flat.loops:
        total += len(p.points) * (p.layers + 6)
        total += 2.3 * 2 * math.pi / SPREAD ** 2 * max(0.0, math.log(min(far * SPREAD, flat.base) / p.cell) - 1)
    for a, b, cell in flat.boxes:
        total += 2.3 * float((b - a)[u] * (b - a)[v]) / cell ** 2
    return int(total)


def coarser(flat, by):
    """The same section with every size this much larger: its outlines are drawn again too."""
    loops = []
    for p in flat.loops:
        points, patches = p.drawn(p.cell * by)
        loops.append(Loop(points, patches, p.body, p.cell * by, p.first * by, p.layers, p.drawn))
    return Flat(flat.axis, flat.lo, flat.hi, loops, dict(flat.sides), [(a, b, c * by) for a, b, c in flat.boxes],
                flat.base * by, (flat.side_layers[0], flat.side_layers[1] * by))


def outline(lines, cell):
    """(points, patches) of a closed outline from its parts in order, (finely drawn line, patch)."""
    points, patches = [], []
    for line, patch in lines:
        got = spaced(line, cell, closed=len(lines) == 1)
        points.append(got[:-1])
        patches += [patch] * (len(got) - 1)
    return np.concatenate(points), patches


def layers_for(cell, speed, length, viscosity, count=None, first=None, y_plus=None, laminar=False):
    """(how many, the first one's thickness): as `cfd_mesh.layers_for`, but resolved."""
    if first is None:
        reynolds = max(speed * length / viscosity, 1.0)
        friction = speed * math.sqrt(0.5 * 0.058 / reynolds ** 0.2)
        first = 2 * (y_plus or WANTED_Y_PLUS) * viscosity / max(friction, 1e-30)
        if laminar and y_plus is None:
            first = 0.15 * cell
    first = min(first, 0.6 * cell)
    if count is None:
        count = 1 + int(math.log(max(0.7 * cell / first, 1)) / math.log(GROWTH))
    return int(min(max(count, 2), MOST_LAYERS)), float(first)


def thickness(first, layers):
    return first * (GROWTH ** layers - 1) / (GROWTH - 1)


def spaced(line, cell, closed=False):
    """A finely drawn line (n, 2) drawn again with segments of *cell*, smaller where it bends
    and toward its ends, each no more than a fifth longer than the one before it."""
    step = np.linalg.norm(np.diff(line, axis=0), axis=1)
    line = line[np.concatenate([[True], step > 0])]
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))])
    if len(line) < 3:
        want = np.full(max(len(line), 2), cell)
    else:
        way = np.diff(line, axis=0) / np.diff(s)[:, None]
        turn = np.abs(way[1:, 0] * way[:-1, 1] - way[1:, 1] * way[:-1, 0])
        bend = np.concatenate([[0], turn / np.maximum((s[2:] - s[:-2]) / 2, 1e-300), [0]])
        want = np.minimum(cell, 0.12 / np.maximum(bend, 1e-300))
    total = s[-1]
    if not total:
        return line[:1]
    fine = np.linspace(0, total, max(2000, 8 * int(total / cell)))
    size = np.maximum(np.interp(fine, s, want), 0.02 * cell)
    if not closed:
        size = np.minimum(size, 0.2 * cell + 0.15 * np.minimum(fine, total - fine))
    d = fine[1] - fine[0]
    slope = 0.18 * d
    for i in range(1, len(size)):
        size[i] = min(size[i], size[i - 1] + slope)
    for i in range(len(size) - 2, -1, -1):
        size[i] = min(size[i], size[i + 1] + slope)
    count = np.concatenate([[0], np.cumsum(d * 0.5 * (1 / size[1:] + 1 / size[:-1]))])
    n = max(1 if not closed else 8, int(np.ceil(count[-1])))
    at = np.interp(np.linspace(0, count[-1], n + 1), count, fine)
    return np.stack([np.interp(at, s, line[:, a]) for a in (0, 1)], 1)


def _gap(a, b):
    return float(np.sqrt(((a[:, None] - b[None]) ** 2).sum(-1)).min())


def geo(flat):
    """gmsh's script for the section."""
    u, v = flat.across()
    lo, hi = flat.lo[[u, v]], flat.hi[[u, v]]
    corners = np.array([(lo[0], lo[1]), (hi[0], lo[1]), (hi[0], hi[1]), (lo[0], hi[1])])
    sides = [f"{'xyz'[v]}0", f"{'xyz'[u]}1", f"{'xyz'[v]}1", f"{'xyz'[u]}0"]
    out = ["Mesh.Algorithm = 6;", "Geometry.Tolerance = 1e-12;", "Mesh.MeshSizeExtendFromBoundary = 0;",
           "Mesh.MeshSizeFromPoints = 0;", "Mesh.MeshSizeFromCurvature = 0;"]
    out += [f"Point({i + 1}) = {{{p[0]:.14g}, {p[1]:.14g}, 0}};" for i, p in enumerate(corners)]
    out += [f"Line({i + 1}) = {{{i + 1}, {(i + 1) % 4 + 1}}};" for i in range(4)] + ["Curve Loop(1) = {1:4};"]
    patches = {name: [i + 1] for i, name in enumerate(sides)}
    n, sizes, fields = 5, [], 0
    loops, walls = [1], [i for i, s in enumerate(sides) if flat.sides.get(s, "wall") == "wall"]
    extra = []
    for k, loop in enumerate(flat.loops):
        m = len(loop.points)
        out += [f"Point({n + i}) = {{{p[0]:.14g}, {p[1]:.14g}, 0}};" for i, p in enumerate(loop.points)]
        out += [f"Line({n + i}) = {{{n + i}, {n + (i + 1) % m}}}; Transfinite Curve{{{n + i}}} = 2;" for i in range(m)]
        out.append(f"Curve Loop({k + 2}) = {{{n}:{n + m - 1}}};")
        loops.append(k + 2)
        for i, name in enumerate(loop.patches):
            patches.setdefault(name, []).append(n + i)
        fields += 2
        extra += [f"Field[{fields - 1}] = Distance; Field[{fields - 1}].CurvesList = {{{n}:{n + m - 1}}}; "
                  f"Field[{fields - 1}].Sampling = 3;",
                  f"Field[{fields}] = MathEval; Field[{fields}].F = \"{loop.cell:.8g}+{SPREAD}*F{fields - 1}\";"]
        sizes.append(fields)
        deep = thickness(loop.first, loop.layers)
        for other in flat.loops:
            if other is not loop:
                deep = min(deep, 0.35 * _gap(loop.points, other.points))
        for i in walls:
            a = 1 if i in (0, 2) else 0
            deep = min(deep, 0.35 * float(np.abs(loop.points[:, a] - corners[i][a]).min()))
        if loop.layers:
            way = np.roll(loop.points, -1, 0) - loop.points
            way /= np.linalg.norm(way, axis=1)[:, None]
            before = np.roll(way, 1, 0)
            turn = np.arctan2(before[:, 0] * way[:, 1] - before[:, 1] * way[:, 0], (before * way).sum(1))
            round_ = np.sign(turn.sum())
            fans = [str(n + i) for i in np.flatnonzero(turn * round_ > math.radians(50))]
            extra.append(("BL", f"CurvesList = {{{n}:{n + m - 1}}}", loop.first, deep,
                          f"FanPointsList = {{{', '.join(fans)}}}" if fans else ""))
        n += m
    for i in walls:
        beside = [(i + 1) % 4, (i - 1) % 4]
        if flat.side_layers[0] and not any(b in walls for b in beside):
            a = 1 if i in (0, 2) else 0
            deep = thickness(flat.side_layers[1], flat.side_layers[0])
            for loop in flat.loops:
                deep = min(deep, 0.35 * float(np.abs(loop.points[:, a] - corners[i][a]).min()))
            if deep > 2 * flat.side_layers[1]:
                extra.append(("BL", f"CurvesList = {{{i + 1}}}", flat.side_layers[1], deep,
                              f"PointsList = {{{i + 1}, {(i + 1) % 4 + 1}}}"))
    out += [e for e in extra if isinstance(e, str)]
    for a, b, cell in flat.boxes:
        fields += 1
        wide = float(np.linalg.norm(hi - lo)) / 4
        out.append(f"Field[{fields}] = Box; Field[{fields}].VIn = {cell:.8g}; Field[{fields}].VOut = {flat.base:.8g}; "
                   f"Field[{fields}].XMin = {a[u]:.10g}; Field[{fields}].XMax = {b[u]:.10g}; "
                   f"Field[{fields}].YMin = {a[v]:.10g}; Field[{fields}].YMax = {b[v]:.10g}; "
                   f"Field[{fields}].Thickness = {min(wide, flat.base / SPREAD):.8g};")
        sizes.append(fields)
    fields += 1
    out += [f"Field[{fields}] = MathEval; Field[{fields}].F = \"{flat.base:.8g}\";"]
    sizes.append(fields)
    fields += 1
    out += [f"Field[{fields}] = Min; Field[{fields}].FieldsList = {{{', '.join(map(str, sizes))}}};",
            f"Background Field = {fields};"]
    for e in extra:
        if isinstance(e, tuple):
            fields += 1
            f = f"Field[{fields}]"
            out.append(f"{f} = BoundaryLayer; {f}.{e[1]}; {f}.Size = {e[2]:.8g}; {f}.Ratio = {GROWTH}; "
                       f"{f}.Thickness = {e[3]:.8g}; {f}.Quads = 1; " + (f"{f}.{e[4]}; " if e[4] else "")
                       + f"BoundaryLayer Field = {fields};")
    out.append(f"Plane Surface(1) = {{{', '.join(map(str, loops))}}};")
    out += [f"Physical Curve(\"{name}\") = {{{', '.join(map(str, rows))}}};" for name, rows in patches.items()]
    out.append("Physical Surface(\"fluid\") = {1};")
    return "\n".join(out) + "\n"


def write(case, flat, processes):
    (case / "system").mkdir(parents=True, exist_ok=True)
    (case / "section.geo").write_text(geo(flat))
    u, v = flat.across()
    size = flat.hi - flat.lo
    first = processes
    split = [1, 1, 1]
    for f in (2, 3, 5, 7):
        while first % f == 0 and first > 1:
            a = u if size[u] / split[u] >= size[v] / split[v] else v
            split[a] *= f
            first //= f
    split[u] *= first
    (case / "system" / "decomposeParDict").write_text(
        HEAD % ("dictionary", "decomposeParDict") + f"numberOfSubdomains {processes};\nmethod hierarchical;\n"
        f"coeffs {{n ({split[0]} {split[1]} {split[2]}); order xyz;}}\n")


# ── from gmsh's file to OpenFOAM's ──────────────────────────────────────────

class BadMesh(ValueError):
    """gmsh's mesh cannot be used; the message says why."""


def read_msh(path):
    """gmsh 2.2 text: (points (n, 2), [cells as node lists], {patch: [(a, b)]})."""
    lines = iter(path.read_text().splitlines())
    names, points, index, cells, edges = {}, [], {}, [], {}
    for line in lines:
        if line == "$PhysicalNames":
            for _ in range(int(next(lines))):
                d, tag, name = next(lines).split(maxsplit=2)
                names[int(tag), int(d)] = name.strip('"')
        elif line == "$Nodes":
            for _ in range(int(next(lines))):
                tag, x, y, _z = next(lines).split()
                index[int(tag)] = len(points)
                points.append((float(x), float(y)))
        elif line == "$Elements":
            for _ in range(int(next(lines))):
                row = [int(x) for x in next(lines).split()]
                nodes = [index[k] for k in row[3 + row[2]:]]
                if row[1] == 1:
                    edges.setdefault(names[row[3], 1], []).append(tuple(nodes))
                elif row[1] in (2, 3):
                    cells.append(nodes)
    return np.array(points), cells, edges


def to_foam(case, axis, low, high, sides):
    """`section.msh` as `constant/polyMesh`, one cell deep from *low* to *high* along *axis*.
    *sides*: {patch: its type}; skins are walls. Returns the number of cells."""
    points, cells, marked = read_msh(case / "section.msh")
    if not cells:
        raise BadMesh("gmsh made no cells of the section")
    # turn every cell the same way round, and refuse one turned inside out
    turned = []
    for c in cells:
        p = points[c]
        q = np.roll(p, -1, 0)
        area = float((p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1]).sum() / 2)
        way = q - p
        after = np.roll(way, -1, 0)
        corner = way[:, 0] * after[:, 1] - way[:, 1] * after[:, 0]
        if area == 0 or (corner * np.sign(area) <= 0).any():
            raise BadMesh("the section's layers run into each other: a cell is folded")
        turned.append(c if area > 0 else c[::-1])
    used = np.unique(np.concatenate(turned))
    number = np.full(len(points), -1)
    number[used] = np.arange(len(used))
    n = len(used)
    owner, inner, outer = {}, [], {}
    for i, c in enumerate(turned):
        c = [int(number[k]) for k in c]
        turned[i] = c
        for a, b in zip(c, c[1:] + c[:1]):
            if (b, a) in owner:
                j = owner.pop((b, a))
                inner.append((j, i, b, a))      # drawn as its lower cell sees it: outward
            else:
                owner[a, b] = i
    patch_of = {}
    for name, rows in marked.items():
        for a, b in rows:
            patch_of[frozenset((int(number[a]), int(number[b])))] = name
    for (a, b), i in owner.items():
        name = patch_of.get(frozenset((a, b)))
        if name is None:
            raise BadMesh("the section's mesh has a hole in it")
        outer.setdefault(name, []).append((i, a, b))
    inner.sort()

    def wall(a, b):     # going round the cell with the span toward the reader, this faces out of it
        return f"4({a} {b} {b + n} {a + n})"
    faces, own, near, rows = [], [], [], []
    for j, i, a, b in inner:
        faces.append(wall(a, b))
        own.append(j)
        near.append(i)
    for name, found in outer.items():
        rows.append((name, sides.get(name, "wall"), len(found), len(faces)))
        for i, a, b in sorted(found):
            faces.append(wall(a, b))
            own.append(i)
    ends = [(f"{'xyz'[axis]}0", 0), (f"{'xyz'[axis]}1", n)]
    for name, off in ends:
        rows.append((name, "empty", len(turned), len(faces)))
        for i, c in enumerate(turned):
            c = c if off else c[::-1]
            faces.append(f"{len(c)}({' '.join(str(k + off) for k in c)})")
            own.append(i)
    out = case / "constant" / "polyMesh"
    out.mkdir(parents=True, exist_ok=True)
    u, v = (axis + 1) % 3, (axis + 2) % 3
    solid = np.zeros((2 * n, 3))
    solid[:, u] = np.tile(points[used, 0], 2)
    solid[:, v] = np.tile(points[used, 1], 2)
    solid[:n, axis], solid[n:, axis] = low, high

    def put(name, cls, items):
        (out / name).write_text(HEAD % (cls, name) + f"{len(items)}\n(\n" + "\n".join(items) + "\n)\n")
    put("points", "vectorField", [vec_exact(p) for p in solid])
    put("faces", "faceList", faces)
    put("owner", "labelList", list(map(str, own)))
    put("neighbour", "labelList", list(map(str, near)))
    put("boundary", "polyBoundaryMesh", [f"{name} {{type {kind}; nFaces {count}; startFace {start};}}"
                                         for name, kind, count, start in rows])
    return len(turned)


def vec_exact(p):
    return "(" + " ".join(f"{float(x):.15g}" for x in p) + ")"


__all__ = ["Flat", "Loop", "BadMesh", "coarser", "geo", "layers_for", "read_msh", "spaced", "thickness", "to_foam",
           "write", "SIDE_NAMES", "vec"]
