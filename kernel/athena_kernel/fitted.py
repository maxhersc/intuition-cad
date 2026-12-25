"""`flow(engine="fitted")`: the same setup solved on cells that follow the bodies' own skins, with
thin layers along them, by OpenFOAM as a separate program (docs/sim/fitted-airflow.md).

    flow(engine="fitted", minutes=30, ...)     starts it, or picks the same one up
    flow(job="<id>")                           looks at it
    flow(job="<id>", stop=true)                ends it

A run goes on by itself past the call that started it and past the tool's wait. Its name is the
hash of its exact inputs, so asking the same again is asking after it, and an answer once made is
kept. `flow._Setup` reads the setup; here it becomes a mesh and a case (`cfd_mesh.py`,
`cfd_case.py`), `cfd_engine.py` runs it, and here the figures are put to the design's names.
A `mechanics.QUERIES` entry through `flow`: it reads the design and never writes it."""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import time
from dataclasses import dataclass

import FreeCAD as App
import numpy as np
import Part

from . import cfd_case, cfd_engine, cfd_fetch, cfd_flat, cfd_mesh, fem, field_keep, limits, mechanics, model, opcache, structural
from . import flow_detail as fd
from . import voxel_flow as vf
from .stress_inputs import NotMeasured, estimate_words, not_measured
from .thermal_inputs import _number

#: Raised when the files written for the same inputs change, so that old answers are not reused.
SCHEME = 1
DEFAULT_MINUTES = 10.0
#: The bodies' own cells are chosen for about this many in all where no size is stated.
DEFAULT_CELLS = 250_000
#: The most a call makes unless it says `max_cells`.
MAX_CELLS = 1_500_000
#: The largest a figure may still be on its way by when a run is taken to have settled.
WITHIN = 0.005
#: Measured (docs/design/CFD_ENGINE.md and docs/sim/fitted-airflow.md) on an Apple-silicon Mac
#: with other work on it: memory per cell while the mesh is made, one core's seconds per cell to
#: make it, and per cell and step to solve.
BYTES_PER_CELL = 2600.0
MESH_SECONDS = 3.5e-4
STEP_SECONDS = 3.7e-6
USUAL_STEPS = 700
#: Below this Reynolds number, by the largest body, no turbulence model is used.
LAMINAR = 2000.0
#: How turbulent what comes in is, unless stated: open air, and a duct or a box. (intensity,
#: eddy viscosity over the fluid's own); a duct's own eddies are 7 % of its width.
OPEN_AIR, INSIDE = (0.0025, 10.0), 0.05
#: Of a skin the flow has left, what is let pass before its body's drag is not called good.
LEFT = 0.03
ASSUMPTIONS = (
    "steady incompressible flow with the k-omega SST turbulence model and wall functions (or laminar, "
    "where said), solved by OpenFOAM; what swings is averaged over its last steps, which are steps of "
    "the solver and not of time",
    "no heat: temperatures are the box engine's",
)
SEPARATED = ("the flow leaves part of this body's skin. Steady models get the drag of such bodies wrong: on Ahmed's "
             "car body with a 35 degree back this program was 35 to 45 % off, and put it and the 25 degree "
             "one in the wrong order (docs/design/CFD_ENGINE.md). Do not rank two such shapes by it")


@dataclass
class Asked:
    cell_mm: object = None
    probes: object = None
    planes: object = None
    converge: bool = True
    max_cells: object = None
    max_iterations: object = None
    minutes: object = None
    cores: object = None
    stop: bool = False
    seconds: float = 90.0


def _positive(value, label, usual):
    return usual if value is None else structural.number(value, label, positive=True)


# ── from the setup to a case ────────────────────────────────────────────────

def _cannot(setup):
    """What the box engine does and this one does not."""
    if setup.warms or setup.held or setup.exchanging or setup.joints:
        raise NotMeasured("the fitted engine carries no heat: leave `heat`, `contacts`, `exchange` and temperatures "
                          "out, or use `engine: \"box\"` for them")
    if setup.expansion:
        raise NotMeasured("nothing moves the fluid: give `fans` or a `moving` wall")
    if setup.losses:
        raise NotMeasured("`resistances` are the box engine's: the fitted one has none yet")
    for fan in setup.fans:
        if fan["end"] is None:
            raise NotMeasured(f"{fan['name']} stands inside the domain: the fitted engine has fans on the domain's "
                              f"sides only")


class _Case:
    """The setup in SI units: patches, mesh and spec."""

    def __init__(self, setup, asked):
        _cannot(setup)
        self.setup, self.notes = setup, []
        self.lo, self.hi = setup.lo / 1000, setup.hi / 1000
        self.size = self.hi - self.lo
        self.nu, self.rho = setup.fluid.nu, setup.fluid.density
        self.patches, self.cut, self.fan_patch = {}, [], {}
        self._sides()
        self._speeds()
        self.flat = self._same_along()
        (self._cells if self.flat is None else self._section)(asked)
        self._turbulence()
        self._skins()

    # the same all the way along one axis ------------------------------------
    def _same_along(self):
        """The axis along which nothing changes between two symmetry sides, or None."""
        setup = self.setup
        for a in range(3):
            ends = [cfd_mesh.SIDE_NAMES[2 * a + e] for e in (0, 1)]
            if self.cut or not self.present or any(self.patches[e]["kind"] != "symmetry" for e in ends):
                continue
            if any(abs(np.array(r["velocity"])[a]) > 0 or np.linalg.norm(np.delete(r["spin"], a)) > 1e-9
                   for r in setup.moving) or (self.stream is not None and self.stream[a]):
                continue
            if all(self._prism(b, a) for b in self.present) and self._outlines(a):
                return a
        return None

    def _prism(self, b, a):
        lo, hi = self.setup.boxes[b]
        low, high = self.setup.lo[a], self.setup.hi[a]
        near = 1e-6 * (high - low)
        if lo[a] > low + near or hi[a] < high - near:
            return False
        way = App.Vector(*np.eye(3)[a])
        seen = []
        for share in (0.01, 0.5, 0.99):
            wires = self.setup.shapes[b].slice(way, float(low + share * (high - low)))
            if not wires or not all(w.isClosed() for w in wires):
                return False
            row = []
            for w in wires:
                c, box = w.CenterOfMass, w.BoundBox
                row.append([w.Length, box.XLength, box.YLength, box.ZLength, *np.delete([c.x, c.y, c.z], a)])
            seen.append(np.array(sorted(row)))
        size = max(seen[0][0][0], 1e-9)
        return all(s.shape == seen[0].shape and np.abs(s - seen[0]).max() < 1e-5 * size for s in seen[1:])

    def _outlines(self, a):
        """The bodies' outlines half way along: [(body, [(line in m, patch)])]; holes in a body are shut
        away from the fluid and left out. None when they cannot be read or bodies meet."""
        out, u, v = [], (a + 1) % 3, (a + 2) % 3
        at = float(self.setup.lo[a] + self.setup.hi[a]) / 2
        for b in self.present:
            shape = self.setup.shapes[b]
            wires = shape.slice(App.Vector(*np.eye(3)[a]), at)
            boxes = [w.BoundBox for w in wires]
            if any(i != j and x.isInside(y) for i, x in enumerate(boxes) for j, y in enumerate(boxes)):
                return None                     # a hole, which may be the fluid's own way
            for wire in wires:
                rows = []
                for edge in wire.OrderedEdges:
                    points = edge.discretize(400)
                    if edge.Orientation == "Reversed":
                        points = points[::-1]
                    line = np.array([(p.x, p.y, p.z) for p in points])[:, [u, v]] / 1000
                    middle = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)
                    rows.append((line, self._patch_at(b, middle)))
                whole = max(np.ptp(np.concatenate([r[0] for r in rows]), 0))
                for (p, _), (q, _) in zip(rows, rows[1:] + rows[:1]):
                    if np.linalg.norm(p[-1] - q[0]) > 1e-5 * whole:
                        return None
                out.append((b, rows))
        for i, (b, rows) in enumerate(out):
            box = np.concatenate([r[0] for r in rows])
            if (box.min(0) <= self.lo[[u, v]]).any() or (box.max(0) >= self.hi[[u, v]]).any():
                return None                     # it stands on a side
            for other, more in out[:i]:
                far = np.concatenate([r[0] for r in more])
                if cfd_flat._gap(box[::4], far[::4]) < 2e-3 * float(np.ptp(box, 0).max()):
                    return None                 # they touch
        self.lines = out
        return out

    def _patch_at(self, b, point):
        """The patch a point on a body's skin belongs to."""
        spot = Part.Vertex(point)
        for n, row in enumerate(self.setup.moving):
            if row["kind"] == "body" and row["where"] == b:
                return f"b{b}m{n}"
            if row["kind"] == "faces" and any(
                    self.setup.shapes[b].Faces[i].distToShape(spot)[0] < 1e-4 for i in row["where"].get(b, [])):
                return f"b{b}m{n}"
        return f"b{b}"

    def _section(self, asked):
        """`_cells` for a section: its outlines, sizes and boxes."""
        setup, a = self.setup, self.flat
        self.most = int(_positive(asked.max_cells, "max_cells", MAX_CELLS))
        stated = None if asked.cell_mm is None else float(np.min(setup.cell(asked.cell_mm)[0])) / 1000
        self.own, loops, boxes = {}, [], []
        way = None if self.stream is None else self.stream / np.linalg.norm(self.stream)
        for b, rows in self.lines:
            lo, hi = self.spans[b]
            wide = float(np.delete(hi - lo, a).max())
            cell = setup.skins[b] / 1000 if b in setup.skins else stated or wide / 100
            self.own[b] = cell

            def drawn(size, rows=rows):
                return cfd_flat.outline(rows, size)
            points, patches = drawn(cell)
            loops.append(cfd_flat.Loop(points, patches, b, cell, drawn=drawn))
            for r, move in enumerate(setup.moving):
                if f"b{b}m{r}" in patches:
                    self.patches[f"b{b}m{r}"] = {"kind": "wall", "move": self._move(move)}
            if f"b{b}" in patches:
                self.patches[f"b{b}"] = {"kind": "wall", "move": None}
            if way is not None:
                near = [lo - 0.1 * wide, hi + 0.1 * wide]
                near[0], near[1] = np.minimum(near[0], near[0] + 1.5 * wide * way), np.maximum(
                    near[1], near[1] + 1.5 * wide * way)
                boxes.append((*near, 2 * cell))
        for r, b in zip(setup.regions, setup.fine):
            if b is None or r.what not in setup.names:
                boxes.append((r.lo / 1000, r.hi / 1000, float(np.min(r.cell)) / 1000))
        for end in (0, 1):
            self.patches[cfd_mesh.SIDE_NAMES[2 * a + end]] = {"kind": "empty"}
        kinds = {s: "wall" if p["kind"] == "wall" else "symmetry" if p["kind"] == "symmetry" else "patch"
                 for s, p in self.patches.items() if s in cfd_mesh.SIDE_NAMES}
        self.mesh = cfd_flat.Flat(a, self.lo, self.hi, loops, kinds, boxes, float(np.delete(self.size, a).min()) / 12)
        self.expected = cfd_flat.expected_cells(self.mesh)
        self.most_words(self.expected)
        self.notes.append(f"nothing changes along {'xyz'[a]} between the two symmetry sides, so one slice is solved, with "
                          f"layers that resolve the skin; the forces are for the domain's own width of it")

    # sides ------------------------------------------------------------------
    def _whole(self, axis, box):
        if box is None:
            return True
        return all(box[0][a] <= self.setup.lo[a] + 1e-6 and box[1][a] >= self.setup.hi[a] - 1e-6
                   for a in range(3) if a != axis)

    def _part(self, name, axis, end, box, patch):
        side = cfd_mesh.SIDE_NAMES[2 * axis + end]
        lo, hi = (np.array(b, float) / 1000 for b in box)
        thick = 1e-4 * self.size[axis]
        at = (self.lo, self.hi)[end][axis]
        lo[axis], hi[axis] = at - thick, at + thick
        self.cut.append((name, side, lo, hi))
        self.patches[name] = patch

    def _area(self, axis, box=None):
        lo, hi = (self.setup.lo, self.setup.hi) if box is None else (
            np.maximum(box[0], self.setup.lo), np.minimum(box[1], self.setup.hi))
        d = (hi - lo) / 1000
        return float(np.prod([d[a] for a in range(3) if a != axis]))

    def _sides(self):
        setup = self.setup
        kinds = {vf.WALL: "wall", vf.OPEN: "open", vf.SLIP: "symmetry"}
        self.kind = {}
        for axis in range(3):
            for end in (0, 1):
                name = cfd_mesh.SIDE_NAMES[2 * axis + end]
                self.kind[name] = kinds[setup.sides.get((axis, end), vf.WALL)]
                self.patches[name] = {"kind": self.kind[name]}
        for (axis, end), box, i in setup.openings:
            if self._whole(axis, box):
                self.patches[cfd_mesh.SIDE_NAMES[2 * axis + end]] = {"kind": "open"}
            else:
                self._part(f"opening{i}", axis, end, box, {"kind": "open"})
        whole = [f for f in setup.fans if self._whole(f["axis"], f["box"])]
        inward = [f for f in whole if f["curve"] is None and f["sign"] == (1 if f["end"] == 0 else -1)]
        self.stream = None
        if inward and len({f["axis"] for f in inward}) == len(inward):
            self.stream = np.zeros(3)
            for f in inward:
                self.stream[f["axis"]] = f["sign"] * f["flow"] / self._area(f["axis"])
        for n, f in enumerate(setup.fans):
            comes_in = f["sign"] == (1 if f["end"] == 0 else -1)
            if any(f is g for g in inward) and self.stream is not None:
                patch = {"kind": "stream"}
            elif f["curve"] is not None:
                patch = {"kind": "curve", "points": [(float(q), float(p)) for q, p in zip(*f["points"])],
                         "out": not comes_in}
            else:
                patch = {"kind": "flow", "rate": f["flow"] * (1 if comes_in else -1)}
            if any(f is g for g in whole):
                name = cfd_mesh.SIDE_NAMES[2 * f["axis"] + f["end"]]
                self.patches[name] = patch
            else:
                name = f"fan{n}"
                self._part(name, f["axis"], f["end"], f["box"], patch)
            self.fan_patch[n] = name
        for row in setup.moving:
            if row["kind"] == "side":
                axis, end = row["where"]
                self.patches[cfd_mesh.SIDE_NAMES[2 * axis + end]]["move"] = self._move(row)
        through = [p for p in self.patches.values() if p["kind"] in ("stream", "flow", "curve")]
        if through and not any(p["kind"] in ("open", "curve") for p in self.patches.values()):
            q = sum(p["rate"] if p["kind"] == "flow" else 0 for p in through)
            if self.stream is not None or abs(q) > 1e-9:
                raise NotMeasured("the fluid comes in and has nowhere to go: give an `openings` entry or an open side")

    def _move(self, row):
        if row["rpm"] is None:
            return {"velocity": [float(v) for v in row["velocity"]]}
        return {"spin": [float(v) for v in row["spin"]], "about": [float(v) / 1000 for v in row["about"]]}

    # how fast, how large ----------------------------------------------------
    def _speeds(self):
        speeds = [float(np.linalg.norm(self.stream))] if self.stream is not None else []
        for n, f in enumerate(self.setup.fans):
            speeds.append(f["flow"] / max(self._area(f["axis"], f["box"]), 1e-12))
        for row in self.setup.moving:
            speeds.append(float(np.linalg.norm(row["velocity"])))
            if row["rpm"] is not None and row["kind"] == "body":
                lo, hi = self.setup.boxes[row["where"]]
                arm = max(np.linalg.norm(np.cross(row["axis"], np.array(c) - row["about"])) for c in (lo, hi))
                speeds.append(float(np.linalg.norm(row["spin"]) * arm / 1000))
        self.speed = max(speeds, default=0.0)
        if not self.speed:
            raise NotMeasured("nothing moves the fluid: give `fans` or a `moving` wall")
        self.free = self.stream is not None and sum(
            p["kind"] == "wall" for n, p in self.patches.items() if n in cfd_mesh.SIDE_NAMES) <= 1
        inside = [self._inside(b) for b in range(len(self.setup.shapes))]
        self.present = [b for b, i in enumerate(inside) if i is not None]
        self.spans = {b: inside[b] for b in self.present}
        self.length = max([self._along(b) for b in self.present], default=0.0) or \
            2 * float(np.sort(self.size)[:2].prod() / np.sort(self.size)[:2].sum())
        self.reynolds = self.speed * self.length / self.nu
        self.laminar = not self.setup.turbulent or (self.reynolds < LAMINAR and self.setup.incoming is None)
        sound = getattr(self.setup.fluid, "sound", None)
        if sound and self.speed > 0.3 * sound:
            self.notes.append(f"{self.speed:.3g} m/s is Mach {self.speed / sound:.2f}: this engine takes the fluid as "
                              f"incompressible, which is a few per cent off at 0.3 and wrong further up")

    def _inside(self, b):
        """The part of a body's box in the domain, (lo, hi) in m, or None."""
        lo, hi = (np.array(v) / 1000 for v in self.setup.boxes[b])
        a, z = np.maximum(lo, self.lo), np.minimum(hi, self.hi)
        return (a, z) if (z > a).all() else None

    def _along(self, b):
        a, z = self.spans[b]
        if self.stream is None:
            return float((z - a).max())
        return float(np.abs(self.stream / np.linalg.norm(self.stream)) @ (z - a))

    def _cells(self, asked):
        """Each body's own cell, the refined boxes, and the largest cell."""
        setup = self.setup
        self.most = int(_positive(asked.max_cells, "max_cells", MAX_CELLS))
        stated = None if asked.cell_mm is None else float(np.min(setup.cell(asked.cell_mm)[0])) / 1000
        free = [b for b in self.present if b not in setup.skins]
        middle = {b: float(np.sort(self.spans[b][1] - self.spans[b][0])[1]) for b in self.present}
        usual = max([middle[b] for b in free], default=0.0) / 25
        every = stated is not None
        for _ in range(60):
            own = {}
            for b in self.present:
                own[b] = setup.skins[b] / 1000 if b in setup.skins else stated or min(
                    usual, max(middle[b] / 8, usual / 4))
            self.mesh = self._mesh(own, stated)
            if every or not free or cfd_mesh.expected_cells(self.mesh) <= min(DEFAULT_CELLS, self.most):
                break
            usual *= 1.12
        self.own = own
        self._thin()
        self.expected = cfd_mesh.expected_cells(self.mesh)
        self.most_words(self.expected)

    def _thin(self):
        """Cells small enough for a body's thin edges. One lost between them (a wing's trailing edge)
        takes the lift with it: a wing whose 1.2 mm edge stood in 5 mm cells lifted 43 % too little,
        and two meshes agreed on it to 4 %."""
        for b in self.present:
            cell = self.mesh.size(self.own[b])
            found = [(line, max(width / 2, cell / 16) if width else cell / 4)
                     for line, width in _thin_edges(self.setup.shapes[b])]
            found = [(line, c) for line, c in found if c < 0.7 * cell and
                     ((line.max(0) > self.lo) & (line.min(0) < self.hi)).all()]
            if not found:
                continue
            size = min(c for _, c in found)
            while size < 0.7 * cell:
                self.mesh.thin.append((b, [line for line, _ in found], size))
                if cfd_mesh.expected_cells(self.mesh) <= self.most:
                    break
                self.mesh.thin.pop()
                size *= 2
            got = self.mesh.size(size) if size < 0.7 * cell else cell
            if got > 1.5 * min(c for _, c in found):
                self.notes.append(f"{self.setup.names[b]} has thin edges that want cells of "
                                  f"{1000 * min(c for _, c in found):.3g} mm and get {1000 * got:.3g}: what its lift hangs on "
                                  f"is lost there. More `max_cells`, or a \"symmetry\" side through its middle")

    def most_words(self, expected):
        if expected > self.most:
            raise NotMeasured(f"about {self.expected:,} cells are expected, more than the {self.most:,} this call "
                              f"allows: `max_cells` raises it ({cost(self.expected, 4)}); or larger cells in `detail` "
                              f"or `cell_mm`, a smaller `domain`, or half of it with a \"symmetry\" side")
        big = limits.too_big(self.expected * BYTES_PER_CELL)
        if big:
            raise NotMeasured(f"about {self.expected:,} cells would not fit in this computer's memory: {big}")

    def _mesh(self, own, stated):
        setup = self.setup
        boxes = []
        way = None if self.stream is None else self.stream / np.linalg.norm(self.stream)
        for b, cell in own.items():
            lo, hi = self.spans[b]
            room = 0.15 * float(np.sort(hi - lo)[1])
            near, far = [lo - room, hi + room], [lo - room, hi + room]
            if way is not None:                 # its wake
                for grown, by in ((near, 0.4), (far, 1.5)):
                    reach = way * by * float(np.sort(hi - lo)[1:].mean())
                    grown[0], grown[1] = np.minimum(grown[0], grown[0] + reach), np.maximum(grown[1], grown[1] + reach)
                boxes.append((*far, 4 * cell))
            boxes.append((*near, 2 * cell))
        for r, b in zip(setup.regions, setup.fine):
            if b is None or r.what not in setup.names:      # a box, faces or a wake: a body's skin has its own
                boxes.append((r.lo / 1000, r.hi / 1000, float(np.min(r.cell)) / 1000))
        for name, _, lo, hi in self.cut:
            across = float(np.sort(hi - lo)[1])
            boxes.append((lo - across / 10, hi + across / 10, across / 10))
        cells = list(own.values())
        base = cfd_mesh.base_cell(self.lo, self.hi, cells)
        if not self.free:                       # a duct or a box: its walls matter everywhere
            base = min(base, stated or float(np.prod(self.size) / 40000) ** (1 / 3))
        skins = []
        for b, cell in own.items():
            for name, tris, lines, move in self._triangles(b, cell):
                skins.append(cfd_mesh.Skin(name, b, tris, cell, lines=lines))
                self.patches[name] = {"kind": "wall", "move": move}
        kinds = {side: {"wall": "wall", "symmetry": "symmetry"}.get(self.patches[side]["kind"], "patch")
                 for side in cfd_mesh.SIDE_NAMES}
        return cfd_mesh.Mesh(self.lo, self.hi, base, skins, [
            (np.maximum(a, self.lo), np.minimum(z, self.hi), min(c, base)) for a, z, c in boxes
            if (np.minimum(z, self.hi) > np.maximum(a, self.lo)).all()], kinds)

    def _triangles(self, b, cell):
        """[(patch, its triangles in m, how it moves)]: the body's faces, those that move apart."""
        kept = self.__dict__.setdefault("_kept", {})
        if b not in kept:
            shape = self.setup.shapes[b].copy()     # a copy: nothing here is written to the design
            fine = max(0.04 * cell * 1000, 1e-4 * model.bbox(shape).DiagonalLength)
            shape.tessellate(fine)
            faces = []
            for face in shape.Faces:
                spots, tris = face.tessellate(fine)
                p = np.array([(v.x, v.y, v.z) for v in spots], float).reshape(-1, 3)
                faces.append(p[np.array(tris, int).reshape(-1, 3)] / 1000 if tris else np.zeros((0, 3, 3)))
            size = model.bbox(shape).DiagonalLength / 1000
            loose = cfd_mesh.open_edges(np.concatenate(faces), 1e-6 * size)
            if loose:
                self.notes.append(f"the skin of {self.setup.names[b]} has {loose} edges that do not meet; gaps "
                                  f"smaller than its cells ({cell * 1000:.3g} mm) are closed over")
            kept[b] = faces, _creases(shape, fine)
        faces, lines = kept[b]

        def along(own):
            """The sharp edges of these faces, else a few short lines on them: the mesher starts
            from lines, and a small round body would slip between the largest cells."""
            mine = [p for p, sharp, on in lines if on & own and (sharp or not on <= own)]
            if mine:
                return mine
            skin = np.concatenate([faces[i] for i in sorted(own)])
            seen = skin[((skin > self.lo) & (skin < self.hi)).all((1, 2))]
            return [t[:2] for t in seen[::max(1, len(seen) // 24)]]
        moves, rest = [], set(range(len(faces)))
        for n, row in enumerate(self.setup.moving):
            mine = rest if row["kind"] == "body" and row["where"] == b else \
                rest & set(row["where"].get(b, [])) if row["kind"] == "faces" else set()
            if mine:
                moves.append((f"b{b}m{n}", np.concatenate([faces[i] for i in sorted(mine)]), along(mine), self._move(row)))
                rest = rest - mine
        if rest:
            moves.append((f"b{b}", np.concatenate([faces[i] for i in sorted(rest)]), along(rest), None))
        return [m for m in moves if len(m[1])]

    def _turbulence(self):
        own = self.setup.incoming or {}
        if set(own) - {"intensity", "viscosity_ratio"}:
            raise NotMeasured("`turbulence` as an object is {intensity (0.01 is 1 %), viscosity_ratio}")
        if self.free or own:
            intensity = _positive(own.get("intensity"), "turbulence.intensity", OPEN_AIR[0])
            ratio = _positive(own.get("viscosity_ratio"), "turbulence.viscosity_ratio", OPEN_AIR[1])
            self.k = 1.5 * (intensity * self.speed) ** 2
            self.omega = self.k / (ratio * self.nu)
            self.incoming = {"intensity": intensity, "viscosity_ratio": ratio}
        else:
            openings = [np.sort(hi - lo)[1:] for _, _, lo, hi in self.cut] or [np.sort(self.size)[:2]]
            across = min(2 * a * b / (a + b) for a, b in openings)
            self.k = 1.5 * (INSIDE * self.speed) ** 2
            self.omega = math.sqrt(self.k) / (0.09 ** 0.25 * 0.07 * across)
            self.incoming = {"intensity": INSIDE, "eddy_mm": round(70 * across, 4)}

    def _skins(self):
        """Layers along every body, and along the domain's walls as the finest body has them."""
        most = (0, 0.0)
        for skin in self.mesh.skins:
            own = self.setup.layers.get(skin.body)
            label = f"detail of {self.setup.names[skin.body]}: `layers`"
            more = {}
            if isinstance(own, dict):
                if set(own) - {"count", "first_mm", "y_plus"}:
                    raise NotMeasured(f"{label} is how many, or {{count, first_mm, y_plus}}")
                if own.get("first_mm") is not None:
                    more["first"] = structural.number(own["first_mm"], label, positive=True) / 1000
                if own.get("y_plus") is not None:
                    more["y_plus"] = structural.number(own["y_plus"], label, positive=True)
                own = own.get("count")
            if own is not None:
                more["count"] = int(_number(own, label))
            if more.get("count") == 0:
                continue
            way = cfd_mesh if self.flat is None else cfd_flat
            skin.layers, skin.first = way.layers_for(
                self.mesh.size(skin.cell), self.speed, self._along(skin.body), self.nu, laminar=self.laminar, **more)
            self.patches[skin.name]["resolved"] = more.get("y_plus", 99 if self.flat is None else 0) < 5
            if self.flat is not None:
                for loop in self.mesh.loops:
                    if loop.body == skin.body:
                        loop.layers, loop.first = skin.layers, skin.first
            if not most[0] or skin.first < most[1]:
                most = (skin.layers, skin.first)
        self.mesh.side_layers = most
        if self.flat is None:
            self.mesh.inside = self._point()

    def _point(self):
        """A place in the fluid, near where it comes in, on no cell's face."""
        shapes = [self.setup.shapes[b] for b in self.present]
        places = []
        for name, patch in self.patches.items():
            if patch["kind"] in ("stream", "flow", "curve", "open"):
                cut = next((c for c in self.cut if c[0] == name), None)
                side = cut[1] if cut else name
                axis, end = "xyz".index(side[0]), int(side[1])
                a, z = (np.maximum(cut[2], self.lo), np.minimum(cut[3], self.hi)) if cut else (self.lo, self.hi)
                for depth in (0.37, 0.9, 1.7):
                    for share in (0.5123, 0.2371, 0.7713):
                        p = a + share * (z - a)
                        p[axis] = (self.lo, self.hi)[end][axis] + (1 - 2 * end) * depth * min(
                            self.mesh.base, 0.2 * self.size[axis])
                        places.append((patch["kind"] == "open", p))
        for share in np.random.default_rng(1).random((200, 3)):
            places.append((True, self.lo + (0.02 + 0.96 * share) * self.size))
        for _, p in sorted(places, key=lambda row: row[0]):
            spot = App.Vector(*(p * 1000))
            if not any(s.isInside(spot, 1e-3, True) for s in shapes):
                return tuple(p * (1 + 1.2345e-7) + 1.3e-7 * self.size)
        raise NotMeasured("no place in the domain is outside the bodies: nothing is left for the fluid")

    # what is written ----------------------------------------------------------
    def bodies(self):
        out = {}
        for skin in self.mesh.skins:
            out.setdefault(f"b{skin.body}", []).append(skin.name)
        return out

    def spec(self, probes, planes):
        return {"density": self.rho, "viscosity": self.nu, "laminar": self.laminar,
                "stream": None if self.stream is None else self.stream.tolist(), "k": self.k, "omega": self.omega,
                "patches": self.patches, "bodies": [{"key": k, "patches": p} for k, p in self.bodies().items()],
                "probes": probes, "planes": planes}


#: Two faces that meet at more than this (deg) have a sharp edge between them.
CREASE = 20.0


def _creases(shape, fine):
    """A shape's edges: [(points along it in m, whether it is sharp, its faces' numbers)]."""
    numbers, out = {}, []
    for i, face in enumerate(shape.Faces):
        for edge in face.Edges:
            row = numbers.setdefault(edge.hashCode(), (edge, set()))
            row[1].add(i)
    for edge, on in numbers.values():
        if edge.Degenerated or edge.Length < 1e-9:
            continue
        points = np.array([(p.x, p.y, p.z) for p in edge.discretize(Deflection=max(fine, 1e-3 * edge.Length))]) / 1000
        ways = []
        middle = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)
        for i in on:
            face = shape.Faces[i]
            n = face.normalAt(*face.Surface.parameter(middle))
            ways.append(np.array((n.x, n.y, n.z)))
        sharp = len(ways) == 2 and float(ways[0] @ ways[1]) < math.cos(math.radians(CREASE))
        out.append((points, sharp, frozenset(on)))
    return out


def _thin_edges(shape):
    """[(line in m, how thick the body is there in m, 0 where it is sharp)]: edges on whose two
    sides the skin faces opposite ways, a trailing edge or a plate's rim. A corner of a block, a
    chamfer or a fillet is none: the skins it joins stand across each other."""
    edges = {}
    for i, face in enumerate(shape.Faces):
        for edge in face.Edges:
            if not edge.Degenerated and edge.Length > 1e-9:
                edges.setdefault(edge.hashCode(), (edge, set()))[1].add(i)

    def out(i, edge):
        face = shape.Faces[i]
        n = face.normalAt(*face.Surface.parameter(edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)))
        return np.array((n.x, n.y, n.z))

    def line(edge):
        return np.array([(p.x, p.y, p.z) for p in edge.discretize(Deflection=1e-3 * edge.Length)]) / 1000
    found, beside = {}, {}
    for key, (edge, on) in edges.items():
        if len(on) != 2:
            continue
        i, j = on
        if float(out(i, edge) @ out(j, edge)) < -0.5:
            found[key] = (line(edge), 0.0)
        beside.setdefault(i, []).append((key, edge, j))
        beside.setdefault(j, []).append((key, edge, i))
    for i, rows in beside.items():
        face = shape.Faces[i]
        wide = 2 * face.Area / face.Length
        rows = [(key, edge, out(j, edge)) for key, edge, j in rows if edge.Length > 3 * wide]
        for key, edge, n in rows:
            if any(float(n @ m) < -0.5 for _, _, m in rows) and key not in found:
                found[key] = (line(edge), wide / 1000)
    return list(found.values())


def cost(cells, cores, both=True):
    """What a mesh of *cells* (and the coarser one before it) is expected to take, in words."""
    whole = cells * (1 + 1 / fd.COARSER ** 3 if both else 1)
    minutes = whole * (MESH_SECONDS + STEP_SECONDS * USUAL_STEPS) / max(cores, 1) / 60
    # a smooth body stands still after 200 to 500 steps a mesh, one with a swinging wake after 1500 or never
    return (f"about {max(minutes, 0.1):.2g} minutes on {cores} cores, up to six times that where wakes swing, and "
            f"{cells * BYTES_PER_CELL / 1e9:.2g} GB")


# ── starting and picking up ─────────────────────────────────────────────────

def _spots(asked, setup):
    from . import flow
    probes = []
    for i, p in enumerate(asked.probes or []):
        try:
            probes.append(list(structural.point(p.get("point") if isinstance(p, dict) else p, f"probes[{i}]")))
        except ValueError as exc:
            raise NotMeasured(str(exc)) from None
    planes = []
    for i, p in enumerate(asked.planes or []):
        if not isinstance(p, dict) or str(p.get("axis", "")).lower() not in tuple("xyz"):
            raise NotMeasured(f"planes[{i}] is {{axis: \"x\" | \"y\" | \"z\", at_mm}}")
        planes.append(("xyz".index(str(p["axis"]).lower()), flow._number(p.get("at_mm"), f"planes[{i}].at_mm")))
    return probes, planes


def _plain(value):
    """Numbers and names only, the same text every time."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple, np.ndarray)):
        return [_plain(v) for v in value]
    if isinstance(value, (float, np.floating)):
        return float(f"{float(value):.12g}")
    if isinstance(value, (np.integer, np.bool_)):
        return int(value)
    return value


def flow(started, setup, asked):
    probes, planes = _spots(asked, setup)
    case = _Case(setup, asked)
    program = cfd_fetch.find()
    minutes = float(_positive(asked.minutes, "minutes", DEFAULT_MINUTES))
    usual = min(4, max(1, (os.cpu_count() or 2) // 2))
    cores = int(_positive(asked.cores, "cores", usual))
    if cores < 1:
        raise NotMeasured("`cores` is 1 or more")
    if program is None:
        raise NotMeasured(f"{cfd_fetch.missing()}. This one is expected to have about {case.expected:,} cells and to "
                          f"take {cost(case.expected, cores, asked.converge)}")
    spec = case.spec([[v / 1000 for v in p] for p in probes], [(a, v / 1000) for a, v in planes])
    mesh = case.mesh
    key = {"scheme": SCHEME, "program": program.version, "spec": spec, "max_iterations": asked.max_iterations,
           "converge": asked.converge, "most": case.most, "lo": mesh.lo, "hi": mesh.hi, "base": mesh.base,
           "skins": [(s.name, s.cell, s.layers, s.first, hashlib.sha1(np.round(s.triangles, 9).tobytes()).hexdigest())
                     for s in mesh.skins], "boxes": mesh.boxes, "side_layers": mesh.side_layers, "cut": case.cut,
           "thin": [(b, c) for b, _, c in getattr(mesh, "thin", ())]}
    job = hashlib.sha1(json.dumps(_plain(key), sort_keys=True).encode()).hexdigest()[:16]
    said = cfd_engine.look(job)
    if asked.stop:
        return _stopped(job, cfd_engine.stop(job) if said else None)
    again = said is None or said["state"] == "stopped" or (
        said["state"] in ("failed", "out of time") and (
            minutes > said.get("minutes", 0) + 1e-9 or "the process that ran it is gone" in said.get("why", "")))
    if again:
        seed = _prepare(job, case, spec, program, minutes, cores, asked, said)
        cfd_engine.start(job)
        if seed:
            case.notes.append("started from the flow of a solved neighbour")
    return _wait(started, job, asked.seconds)


def _numbers(case):
    """What tells one run from another of the same kind, each over its own scale."""
    size = float(case.size.max())
    out = [*(case.lo / size), *(case.hi / size), *((case.stream if case.stream is not None else np.zeros(3)) / case.speed),
           math.log(case.speed)]
    for b in case.present:
        lo, hi = case.spans[b]
        out += [*(lo / size), *(hi / size)]
    return [float(v) for v in out]


def _neighbour(case, family, numbers, cores, job):
    """The solved run of the same kind with the nearest numbers, or None."""
    best = (0.5, None)
    base = cfd_engine.runs()
    for where in base.iterdir() if base.is_dir() else []:
        plan = cfd_engine._read(where / "plan.json")
        if where.name == job or not plan or plan.get("family") != family or len(plan["numbers"]) != len(numbers) or \
                (cfd_engine._read(where / "status.json") or {}).get("state") not in ("done", "out of time") or \
                not cfd_engine.has_flow(where.name, cores):
            continue
        off = float(np.linalg.norm(np.array(plan["numbers"]) - numbers))
        if off < best[0]:
            best = (off, where)
    return best[1]


def _prepare(job, case, spec, program, minutes, cores, asked, before):
    """Write the run's files. The path of the flow it starts from, or None."""
    where = cfd_engine.folder(job)
    setup, mesh = case.setup, case.mesh
    family = hashlib.sha1(json.dumps([sorted((n, p["kind"]) for n, p in case.patches.items()), case.laminar,
                                      program.version]).encode()).hexdigest()
    numbers = _numbers(case)
    seed = None
    if before and before["state"] == "out of time" and cfd_engine.has_flow(job, cores):
        shutil.rmtree(where / "seed", ignore_errors=True)
        (where / "b").rename(where / "seed")
        seed = where / "seed"
    else:
        near = _neighbour(case, family, numbers, cores, job)
        seed = near / "b" if near else None
    for name in ("a", "b"):
        shutil.rmtree(where / name, ignore_errors=True)
    for name in ("stop", "result.json", "status.json", "started.json"):
        (where / name).unlink(missing_ok=True)
    meshes = [("finer", "b", mesh)]
    if asked.converge:
        meshes.insert(0, ("coarser", "a", (cfd_mesh if case.flat is None else cfd_flat).coarser(mesh, fd.COARSER)))
    gmsh = None
    if case.flat is not None:
        gmsh = fem.find_tool("gmsh")
        if gmsh is None:
            raise NotMeasured("a section is meshed with gmsh, which was not found beside the CAD kernel")
    bodies = case.bodies()
    flows = [n for n, p in case.patches.items() if p["kind"] in ("stream", "flow", "curve", "open")]
    # with a fan on its curve, or no body to push on, the flow itself is what must settle
    watched = [n for n, p in case.patches.items() if p["kind"] == "curve"]
    if not bodies and not watched:
        watched = [n for n in flows if case.patches[n]["kind"] == "open"][:1]
    rows = []
    for name, folder, m in meshes:
        at = where / folder
        at.mkdir(parents=True, exist_ok=True)
        flat = None
        if case.flat is None:
            cfd_mesh.write(at, m, cores, case.most)
        else:
            cfd_flat.write(at, m, cores)
            flat = {"gmsh": gmsh, "axis": case.flat, "low": case.lo[case.flat], "high": case.hi[case.flat],
                    "sides": m.sides}
        if case.cut:
            cfd_mesh.write_openings(at, case.cut)
        cfd_case.write(at, spec)
        rows.append({"name": name, "folder": folder, "flat": flat, "skins": [s.name for s in m.skins], "bodies": list(bodies),
                     "flows": flows, "watched": watched, "openings": bool(case.cut),
                     "most_steps": None if asked.max_iterations is None else int(
                         structural.number(asked.max_iterations, "max_iterations", positive=True))})
    turning = {f"b{s.body}" for s in mesh.skins if case.patches[s.name].get("move")}
    facts = {
        "names": {k: setup.names[int(k[1:])] for k in bodies}, "bodies": list(setup.names),
        "keys": [opcache.shape_key(s) for s in setup.shapes],
        "cells_across": {f"b{b}": float(np.min(z - a if case.flat is None else np.delete(z - a, case.flat))) / mesh.size(
            case.own[b]) for b, (a, z) in case.spans.items()},
        "cell_mm": {f"b{b}": round(1000 * mesh.size(c), 5) for b, c in case.own.items()},
        "halved": {f"b{b}": ["xyz"[a] for a in range(3) if any(
            case.patches[cfd_mesh.SIDE_NAMES[2 * a + e]]["kind"] == "symmetry" and
            abs((case.spans[b][e] - (case.lo, case.hi)[e])[a]) < 1e-9 for e in (0, 1))] for b in case.present},
        "layers": {s.name: [s.layers, 1000 * s.first] for s in mesh.skins}, "largest_cell_mm": round(1000 * mesh.base, 4),
        "sides_off_mm": {} if case.flat is None or case.stream is None else {f"b{b}": 1000 * float(np.delete(np.minimum(
            a - case.lo, case.hi - z), case.flat).min()) for b, (a, z) in case.spans.items()},
        "wide_mm": None if case.flat is None else 1000 * float(case.size[case.flat]),
        "domain_mm": [setup.lo.tolist(), setup.hi.tolist()], "expected_cells": case.expected,
        "expected": cost(case.expected, cores, asked.converge), "speed": case.speed, "reynolds": case.reynolds,
        "length_mm": 1000 * case.length, "laminar": case.laminar, "free": case.free, "incoming": case.incoming,
        "fans": [{"name": f["name"], "patch": case.fan_patch[n], "curve": f["curve"] is not None,
                  "most_m3_h": None if f["curve"] is None else 3600 * float(np.max(f["points"][0])),
                  "in": f["sign"] == (1 if f["end"] == 0 else -1)} for n, f in enumerate(setup.fans)],
        "side_of": {**{s: s for s in cfd_mesh.SIDE_NAMES}, **{c[0]: c[1] for c in case.cut}},
        "fluid": setup.fluid.answer(), "inputs": {k: {"value": v[0], "source": v[2]} for k, v in setup.figures.items()},
        "estimates": list(estimate_words(setup.figures)), "warnings": setup.warnings + case.notes,
        "joints": _joints(setup), "pose": None if setup.pose is None else
        {k: float(v) for k, v in setup.pose.wanted.items()}, "moving": _moving(setup),
        "detail": [{"what": r.what, "cell_mm": round(float(np.min(r.cell)), 5)} for r in setup.regions]}
    plan = {"program": {"kind": program.kind, "path": program.path, "version": program.version}, "cores": cores,
            "stated_m3_s": {case.fan_patch[n]: f["flow"] * (1 if f["sign"] == (1 if f["end"] == 0 else -1) else -1)
                            for n, f in enumerate(setup.fans) if f["curve"] is None},
            "minutes": minutes, "within": WITHIN, "meshes": rows, "seed": str(seed) if seed else None,
            "density": case.rho, "stream": spec["stream"], "names": facts["names"], "turning": sorted(turning),
            "probes": spec["probes"], "planes": spec["planes"], "family": family, "numbers": numbers,
            "facts": _plain(facts)}
    cfd_engine._write(where / "plan.json", _plain(plan))
    return seed


def _joints(setup):
    """Each joint's line and the bodies it carries, for what the fluid turns it with."""
    if setup.pose is None:
        return []
    out = []
    for name, parts in mechanics._outboard(setup.pose.scene).items():
        motion = setup.pose.scene.joints[name]["motion"]
        if motion not in ("revolute", "slider", "cylindrical"):
            continue
        origin, axis = mechanics.joint_frame(setup.pose, name)
        out.append({"joint": name, "slides": motion == "slider", "origin": list(origin), "axis": list(axis),
                    "bodies": [f"b{b}" for b, body in enumerate(setup.names) if setup.pose.part_of(body) in parts]})
    return out


def _moving(setup):
    return [{"what": r["what"], "kind": r["kind"], "body": r["where"] if r["kind"] == "body" else None,
             "velocity": r["velocity"].tolist(), "rpm": r["rpm"], "spin": r["spin"].tolist(),
             "axis": None if r["rpm"] is None else r["axis"].tolist(), "about": r["about"].tolist(),
             "round": r["round"]} for r in setup.moving]


def pick_up(started, job, stop, seconds):
    try:
        said = cfd_engine.look(job)
    except ValueError as exc:
        raise NotMeasured(str(exc)) from None
    if said is None:
        raise NotMeasured(f"there is no run {job} here: ask with the whole setup and it is started")
    if stop:
        return _stopped(job, cfd_engine.stop(job))
    return _wait(started, job, seconds)


def _stopped(job, said):
    if said is None:
        raise NotMeasured("there is no such run to stop")
    words = {"stopped": "it was stopped and its files were removed"}.get(
        said["state"], f"it had already ended ({said['state']})" if said["state"] in cfd_engine.ENDED
        else "it was asked to stop and has not yet: look again")
    return {**not_measured(f"run {job}: {words}"), "job": {"id": job, "state": said["state"]},
            "assumptions": list(ASSUMPTIONS)}


def _wait(started, job, seconds):
    said = cfd_engine.wait(job, max(0.0, seconds - (time.monotonic() - started) - 3))
    plan = cfd_engine._read(cfd_engine.folder(job) / "plan.json")
    facts = plan["facts"]
    row = {"id": job, "state": said["state"], "minutes": plan["minutes"], "cores": plan["cores"],
           "elapsed_s": said.get("elapsed_s", 0.0), "expected": facts["expected"]}
    if said["state"] not in cfd_engine.ENDED:
        for k in ("mesh", "doing", "step", "cells", "residuals", "still_to_come", "forces_now"):
            if said.get(k) is not None:
                row[k] = said[k]
        if row.get("forces_now"):
            row["forces_now"] = {facts["names"][k]: v for k, v in row["forces_now"].items()}
        words = (f"still running: {said.get('doing', 'starting')} on the {said.get('mesh', 'first')} mesh, step "
                 f"{said.get('step', 0)}, {row['elapsed_s'] / 60:.1f} of its {plan['minutes']:g} minutes gone. The "
                 f"same call again, or flow(job=\"{job}\"), picks it up; stop=true ends it")
        return {**not_measured(words), "status": "RUNNING", "summary": f"RUNNING: {words}", "job": row,
                "warnings": facts["warnings"], "assumptions": list(ASSUMPTIONS)}
    result = cfd_engine.result(job)
    if said["state"] in ("failed", "stopped") or result is None:
        why = said.get("why") or "it left no answer"
        if said["state"] == "failed":
            why += ". Asked the same again it is not run again, unless with more `minutes`"
        return {**not_measured(f"run {job}: {why}"), "job": row, "warnings": facts["warnings"],
                "assumptions": list(ASSUMPTIONS)}
    out = answer(plan, result, row)
    field_keep.fitted(job)
    out["seconds"] = round(time.monotonic() - started, 2)
    return out


# ── the answer ──────────────────────────────────────────────────────────────

def _g(v, digits=5):
    return float(f"{float(v):.{digits}g}")


def _nonsense(plan, mesh):
    """Why the forces cannot be true, or None. In a free stream nothing can be pressed harder
    than the stream's own pressure when it is stopped, but for what the domain's sides squeeze."""
    facts = plan["facts"]
    for fan in facts["fans"]:
        got = 3600 * abs(mesh["through"].get(fan["patch"], 0.0))
        if fan["curve"] and got > 1.5 * fan["most_m3_h"]:
            return f"{got:.4g} m3/h through {fan['name']}, whose curve ends at {fan['most_m3_h']:.4g}"
    if not facts["free"] or facts["moving"]:
        return None
    q = 0.5 * plan["density"] * facts["speed"] ** 2
    for key, b in mesh["bodies"].items():
        if b.get("lost"):
            continue
        force = np.linalg.norm(np.add(b["pressure_n"], b["friction_n"]))
        if b.get("p_max") and b["p_max"][0] > 2 * q:
            return (f"{facts['names'][key]} is pressed with {b['p_max'][0]:.3g} Pa where the stream can press with "
                    f"{q:.3g}")
        if b.get("wetted_m2") and force > 3 * q * b["wetted_m2"]:
            return f"the force on {facts['names'][key]}, {force:.3g} N, is more than the stream can make on its size"
    return None


def _wall_words(name, y):
    low, mid, high = y
    text = f"{name}: the first cells are {mid:.3g} wall units off its skin (5 % under {low:.2g}, 5 % over {high:.3g})"
    if high < 5:
        return text + ": the layer along the skin is resolved", None
    if low >= 30 and high <= 300:
        return text + ": where wall functions are made for", None
    if mid > 300:
        return text, ("the first cells are {} wall units off the skin, too far for the wall functions (30 to 300): the "
                      "friction is rough; `layers` that hold, or smaller cells, bring them nearer")
    if 5 <= mid < 30:
        return text, ("the first cells are {} wall units off the skin, between a resolved layer (under 5) and a wall "
                      "function (30 to 300), where both are weakest: `detail`'s `layers: {{y_plus}}` moves it")
    return text, None


FEW = ("only {} % of the thickness of the layers asked for along the skin could be grown. The mesher thins them near sharp "
       "edges, and takes a stack away that ends much thinner than the cells beyond it: without `count` it grows until it "
       "meets them")


def answer(plan, result, job):
    """The finished run in the design's names, shaped as the box engine's answer is."""
    facts, names = plan["facts"], plan["facts"]["names"]
    fine = result["meshes"][-1]
    coarse = result["meshes"][0] if len(result["meshes"]) > 1 else None
    if names and all(b.get("lost") for b in fine["bodies"].values()):
        return {**not_measured(f"run {job['id']}: no body has a skin in the mesh: they are lost between the cells, or shut "
                               f"away from the fluid. Give them smaller cells in `detail`"), "job": job,
                "warnings": facts["warnings"], "assumptions": list(ASSUMPTIONS)}
    broken = _nonsense(plan, fine)
    if broken:
        return {**not_measured(f"run {job['id']} finished with figures that cannot be true: {broken}. Smaller cells or "
                               f"fewer `layers` may help"), "job": job, "assumptions": list(ASSUMPTIONS)}
    if coarse and not coarse.get("failed") and _nonsense(plan, coarse):
        coarse = {"name": "coarser", "failed": f"its figures cannot be true: {_nonsense(plan, coarse)}"}
    warnings = list(facts["warnings"])
    if not fine["settled"]:
        when, then = (("`max_iterations` were done", "raise `max_iterations`") if fine.get("ended") == "steps" else
                      ("the time ran out", "the same call with more `minutes` goes on from here"))
        warnings.insert(0, f"the flow had not settled when {when} ({fine['steps']} steps): do not trust the "
                           f"numbers; {then}")
    rows, doubts = [], {}
    for b, name in enumerate(facts["bodies"]):
        key, row = f"b{b}", {"body": name}
        got = fine["bodies"].get(key)
        if got is None or got.get("lost"):
            row["in_cells"] = False
            if got:
                warnings.append(f"{name} has no skin in the mesh: it is lost between the cells, or shut away from the "
                                f"fluid: give it smaller cells in `detail`")
            rows.append(row)
            continue
        row["force_n"] = [_g(v) for v in np.add(got["pressure_n"], got["friction_n"])]
        row["friction_n"] = [_g(v) for v in got["friction_n"]]
        row["swing_n"] = [_g(v, 3) for v in got["swing_n"]]
        way = _along_stream(plan)
        if way is not None:
            whole = np.add(got["pressure_n"], got["friction_n"])
            row["drag_n"] = _g(np.dot(whole, way))
            across = whole - np.dot(whole, way) * way
            row["across_stream_n"] = [_g(v) for v in across]
            off = facts["sides_off_mm"].get(key)
            if off:
                # what lifts a section turns the stream round it, which sides held at the stream's
                # own way do not let be: they tilt it by the circulation over 4 pi their distance
                lift = float(np.linalg.norm(across))
                tilt = lift / (facts["wide_mm"] / 1000 * plan["density"] * facts["speed"] ** 2 * 4 * np.pi * off / 1000)
                row["drag_from_the_sides_n"] = _g(lift * tilt, 3)
                if lift * tilt > 0.03 * abs(row["drag_n"]):
                    warnings.append(f"{name}: the domain's sides, {off:.4g} mm off, bend the stream and make about "
                                    f"{lift * tilt:.2g} N of its {row['drag_n']:.4g} N of drag: a larger domain takes that "
                                    f"away, and two meshes do not show it")
        row["cells_across"] = round(facts["cells_across"][key], 1)
        row["cell_mm"] = facts["cell_mm"][key]
        if "wetted_m2" in got:
            row["wetted_mm2"] = round(got["wetted_m2"] * 1e6, 2)
        for end in ("p_min", "p_max"):
            if got.get(end):
                row[f"{end}_pa"] = _g(got[end][0])
                row[f"{end}_at_mm"] = [round(1000 * v, 3) for v in got[end][1]]
        if got.get("y_plus"):
            row["wall_units"] = [_g(v, 3) for v in got["y_plus"]]
            row["wall"], doubt = _wall_words(name, got["y_plus"])
            if doubt:
                doubts.setdefault(doubt, []).append((name, got["y_plus"][1]))
        asked = [facts["layers"][s] for s in facts["layers"] if s.split("m")[0] == key]
        made = [fine["layers"][s] for s in fine["layers"] if s.split("m")[0] == key]
        if asked and asked[0][0] and not made and not plan["meshes"][-1].get("flat"):
            made = [{"layers": 0.0, "share": 0.0}]          # the mesher prints no table when not one could be grown
        if made and asked and asked[0][0]:
            row["layers"] = {"asked": asked[0][0], "first_mm": _g(asked[0][1], 4),
                             "made": round(float(np.mean([m["layers"] for m in made])), 2),
                             "thickness_share": round(float(np.mean([m["share"] for m in made])), 3)}
            if row["layers"]["thickness_share"] < 0.6:
                doubts.setdefault(FEW, []).append((name, 100 * row["layers"]["thickness_share"]))
        if got.get("left_share") is not None:
            row["flow_left_share"] = round(got["left_share"], 3)
        rows.append(row)
    for said, found in doubts.items():          # one line for all the bodies it holds for
        low, high = min(v for _, v in found), max(v for _, v in found)
        figure = f"{low:.3g}" if high < 1.05 * low + 1e-9 else f"{low:.3g} to {high:.3g}"
        warnings.append(f"{', '.join(n for n, _ in found)}: {said.format(figure)}")
    if fine["faults"]:
        warnings.append(f"the mesh has faults its own checker names: {'; '.join(fine['faults'][:3])}")
    f = lambda name: -fine["through"].get(name, 0.0)       # noqa: E731 — into the domain
    fans = [{"name": n["name"], "flow_m3_h": round(3600 * f(n["patch"]) * (1 if n["in"] else -1), 5),
             "pressure_rise_pa": _g(fine["pressure"].get(n["patch"], 0.0) * (1 if n["in"] else -1)),
             "set_by": "its curve" if n["curve"] else "stated"} for n in facts["fans"]]
    sides, total = {}, 0.0
    for name, q in fine["through"].items():
        side = facts["side_of"][name]
        words = f"{'min' if side[1] == '0' else 'max'} {side[0]}"
        at = sides.setdefault(words, {"out_m3_h": 0.0, "in_m3_h": 0.0})
        at["out_m3_h" if q > 0 else "in_m3_h"] = round(at["out_m3_h" if q > 0 else "in_m3_h"] + 3600 * abs(q), 5)
        total += max(-q, 0.0)
    lost = abs(sum(fine["through"].values())) / total if total else 0.0
    if lost > 0.01:
        warnings.insert(0, f"{100 * lost:.2g} % of the flow is lost between what comes in and what goes out: do not "
                           f"trust the numbers")
    n, said = facts["estimates"]
    out = {"measured": True, "status": "MEASURED", "engine": "fitted", "settled": fine["settled"], "bodies": rows,
           "fans": fans, "flow_m3_h": round(3600 * total, 5), "sides": sides,
           "fastest_m_s": None if fine["fastest_m_s"] is None else _g(fine["fastest_m_s"]),
           "reynolds": _g(facts["reynolds"], 4), "turbulence": "none (laminar)" if facts["laminar"] else {
               "model": "k-omega SST", "incoming": facts["incoming"]},
           "grid": {"cells": fine["cells"], "cell_mm": facts["cell_mm"] and {names[k]: v for k, v in facts[
               "cell_mm"].items() if k in names}, "largest_cell_mm": facts["largest_cell_mm"], "steps": fine["steps"],
               "domain_mm": facts["domain_mm"], "mesh_seconds": fine["mesh_seconds"],
               "solve_seconds": fine["solve_seconds"], "started_from": fine["started_from"]},
           "fluid": facts["fluid"], "inputs": facts["inputs"], "estimates": n, "warnings": warnings,
           "job": {**job, "took_minutes": round(result["seconds"] / 60, 2), "program": f"{cfd_fetch.NAME} "
                   f"{result['program']['version']}"},
           "assumptions": list(ASSUMPTIONS) + ([said] if said else [])}
    if fine["cautious"]:
        warnings.append("it blew up once and was solved again with smaller steps toward the answer")
    if facts["detail"]:
        out["detail"] = facts["detail"]
    if facts["pose"] is not None:
        out["pose"] = facts["pose"]
    if facts["joints"]:
        out["joints"] = [_joint(j, fine) for j in facts["joints"]]
    if facts["moving"]:
        out["moving"] = [_moved(m, fine) for m in facts["moving"]]
    if plan.get("probes"):
        out["probes"] = [{"point_mm": [round(1000 * v, 4) for v in p], **(
            {"in": "a body, or outside"} if got is None else
            {"in": "the fluid", "pressure_pa": _g(got[0]), "velocity_m_s": [_g(v) for v in got[1]]})}
            for p, got in zip(plan["probes"], fine["probes"])]
    if plan.get("planes"):
        out["planes"] = [{"axis": "xyz"[a], "at_mm": round(1000 * at, 4), "forward_m3_h": None if not got else round(
            3600 * got[0], 5), "back_m3_h": None if not got else round(3600 * got[1], 5)}
            for (a, at), got in zip(plan["planes"], fine["planes"])]
    if coarse is None:
        warnings.append("solved on one mesh: with `converge` a coarser one is solved too, and each body's error said")
    else:
        out["convergence"] = _converge(plan, fine, coarse, {
            row["body"]: row["drag_from_the_sides_n"] for row in out["bodies"] if row.get("drag_from_the_sides_n")})
        warnings.append(out["convergence"]["summary"])
    left = [names[k] for k, b in fine["bodies"].items() if (b.get("left_share") or 0) > LEFT and not facts["laminar"]]
    if left:
        out["separated"] = {"bodies": left, "why": SEPARATED}
    out["summary"] = (("" if fine["settled"] else "NOT SETTLED: ")
                      + "; ".join(f"{r['body']} {r['force_n']} N" for r in rows if "force_n" in r)
                      + f"; {out['flow_m3_h']:.4g} m3/h through"
                      + "".join(f"; {r['name']} {r['flow_m3_h']:.4g} m3/h at {r['pressure_rise_pa']:.3g} Pa" for r in fans
                                if r["set_by"] == "its curve")
                      + "".join(f"; {r['words']}" for r in out.get("convergence", {}).get("bodies", []))
                      + f"; {fine['cells']:,} cells that follow the skins"
                      + (f"; resting on the caller's own estimate of {', '.join(n)}" if n else ""))
    return out


def _along_stream(plan):
    """Which way the open stream goes, or None where there is none."""
    stream = np.array(plan["stream"] if plan.get("stream") is not None else [0, 0, 0], float)
    speed = float(np.linalg.norm(stream))
    return stream / speed if speed else None


def _about(b, spot_mm):
    """A body's moment (N m) about a place."""
    whole = np.add(b["pressure_n"], b["friction_n"])
    return np.array(b["moment_nm"]) - np.cross(np.array(spot_mm) / 1000, whole)


def _joint(joint, mesh):
    total, moment = np.zeros(3), np.zeros(3)
    for key in joint["bodies"]:
        b = mesh["bodies"].get(key)
        if b and not b.get("lost"):
            total += np.add(b["pressure_n"], b["friction_n"])
            moment += _about(b, joint["origin"])
    return {"joint": joint["joint"], "load": _g(np.dot(total if joint["slides"] else moment, joint["axis"])),
            "unit": "N" if joint["slides"] else "N*m"}


def _moved(row, mesh):
    out = {"what": row["what"]}
    if row["rpm"] is None:
        out["velocity_m_s"] = row["velocity"]
    else:
        out.update(rpm=row["rpm"], axis=row["axis"], at_mm=row["about"])
    b = mesh["bodies"].get(f"b{row['body']}") if row["body"] is not None else None
    if b and not b.get("lost"):
        if row["rpm"] is None:
            out["drive_w"] = _g(-np.dot(np.add(b["pressure_n"], b["friction_n"]), row["velocity"]), 4)
        else:
            turn = _about(b, row["about"])
            out["fluid_torque_nm"] = _g(np.dot(turn, row["axis"]), 4)
            out["drive_w"] = _g(-np.dot(turn, row["spin"]), 4)
            out["round"] = row["round"]
    return out


def _converge(plan, fine, coarse, bent=None):
    """Each body's own error, from the two meshes (`flow_detail.trust`). *bent*: {body: N of its
    drag that the domain's sides make}, which both meshes share and so do not show."""
    facts, names = plan["facts"], plan["facts"]["names"]
    if coarse.get("failed"):
        return {"ran": False, "converged": False,
                "summary": f"not checked on a second mesh: the coarser one gave no answer ({coarse['failed']})"}

    def figures(mesh):
        out = {}
        for k, b in mesh["bodies"].items():
            if not b.get("lost"):
                judged = np.array([a not in facts["halved"].get(k, ()) for a in "xyz"], float)
                out[k] = {"force": np.add(b["pressure_n"], b["friction_n"]) * judged,
                          "unsteady": np.array(b["to_come_n"]) * judged, "across": facts["cells_across"].get(k)}
        return out
    ours, theirs = figures(fine), figures(coarse)
    largest = max([float(np.linalg.norm(v["force"])) for v in ours.values()], default=0.0)
    way = _along_stream(plan)
    turned = {}
    for m in facts["moving"]:
        key = f"b{m['body']}"
        if m["rpm"] is None or key not in ours or key not in theirs:
            continue
        a, b = (float(np.dot(_about(mesh["bodies"][key], m["about"]), m["axis"])) for mesh in (fine, coarse))
        turned[key] = (a, fd.SAFETY * abs(a - b))
        # a shaft's fluid may only turn it and push it nowhere: then what it is held with at its rim
        # is the size to judge a push by, or the push would be judged by itself, which is nothing
        across = facts["cells_across"][key] * facts["cell_mm"][key] / 1000
        largest = max(largest, abs(a) / (across / 2))
    rows = []
    for key, mine in ours.items():
        if key not in theirs:
            rows.append({"body": names[key], "verdict": "not known",
                         "words": f"{names[key]}: lost between the coarser cells, so nothing says how good it is"})
            continue
        mine["unsteady"] = np.maximum(mine["unsteady"], theirs[key]["unsteady"])
        row = fd.trust(names[key], mine, theirs[key], largest)
        if key in turned:
            torque, within = turned[key]
            share = within / max(abs(torque), 1e-30)
            row["torque_good_to_nm"] = _g(within, 3)
            said = f"the torque about its axis {torque:.4g} N*m to {100 * share:.2g} %"
            if float(np.linalg.norm(mine["force"])) < 0.05 * largest:
                row["words"] = f"{names[key]}: {said}; next to nothing pushes it"
                row["verdict"] = "good" if share <= fd.GOOD else "rough" if share <= fd.ROUGH else "not to be used"
            else:
                row["words"] += f"; {said}"
            if share > fd.GOOD:
                row["verdict"] = "not to be used" if share > fd.ROUGH else \
                    "rough" if row["verdict"] == "good" else row["verdict"]
        if way is not None and largest:
            # a wing's drag is a few hundredths of the whole force, and its error hides in it
            drag = float(np.dot(mine["force"], way))
            within = fd.SAFETY * abs(drag - float(np.dot(theirs[key]["force"], way))) + float(
                np.dot(mine["unsteady"], np.abs(way)))
            sides = (bent or {}).get(names[key], 0.0)
            row["drag_good_to_n"] = _g(within + sides, 3)
            if abs(drag) > 1e-3 * largest:
                share = (within + sides) / abs(drag)
                row["drag_verdict"] = "good" if share <= fd.GOOD else "rough" if share <= fd.ROUGH else "not to be used"
            if drag and within > max(1.5 * row["force_good_to"], fd.GOOD) * abs(drag) and abs(drag) > 1e-3 * largest:
                row["words"] += f"; its drag alone, {drag:.4g} N, is good to {within:.2g} N ({100 * within / abs(drag):.0f} %)"
            if drag and sides > 0.03 * abs(drag):
                row["words"] += (f"; about {sides:.2g} N of its {drag:.4g} N of drag ({100 * sides / abs(drag):.0f} %) is "
                                 f"the domain's sides being near, and only a larger domain takes that away")
        if facts["halved"].get(key):
            row["words"] += (f"; it is cut by a symmetry side, so what pushes it across that ("
                             f"{', '.join(facts['halved'][key])}) is the other half's to cancel and is not judged")
        if mine["across"] is not None and mine["across"] < 8 and row["verdict"] == "good":
            # a wing 3.6 cells thick: its two meshes agreed to 3.7 % and its lift was 10 % low
            row["verdict"] = "rough"
            row["words"] += "; so few cells across it on both meshes that their agreement does not make it good"
        left = fine["bodies"][key].get("left_share") or 0.0
        if left > LEFT and not facts["laminar"]:
            row["verdict"] = "rough" if row["verdict"] == "good" else row["verdict"]
            row["words"] += (f"; the flow has left {100 * left:.0f} % of its skin, so its drag is not to be trusted "
                             f"however well two meshes agree (`separated`)")
        rows.append(row)
    good = [r for r in rows if r["verdict"] == "good"]
    settled = bool(fine["settled"] and coarse["settled"])
    out = {"ran": True, "settled": coarse["settled"], "cells": coarse["cells"], "steps": coarse["steps"], "bodies": rows,
           "converged": bool(settled and len(good) == len(rows)),
           "not_seen": "two meshes show the error of the cells alone. Both share the turbulence model's, a domain too "
                       "small round the bodies, and what was put in"}
    words = f"{len(good)} of {len(rows)} bodies good to {100 * fd.GOOD:.0f} % (`convergence.bodies` has each)" if rows \
        else ""
    if not rows:
        a, b = (sum(max(v, 0) for v in m["through"].values()) for m in (coarse, fine))
        moved = abs(b / a - 1) if a else 0.0
        out["moved"] = round(moved, 5)
        out["converged"] = settled and moved < 0.1
        words = f"flow {100 * moved:.2g} % moved"
    out["summary"] = (f"from cells {fd.COARSER:g} times larger ({coarse['cells']:,}) to these: {words}"
                      + ("" if settled else "; not both had settled"))
    return out


def skin(job, body, mesh="b"):
    """What presses and rubs on one body's skin in a finished run, face by face, for other
    analyses: {centres (mm), areas (mm2, vectors into the body), p (Pa), shear (Pa), y_plus} or
    None. The force on a face is p * area + shear * |area|."""
    where = cfd_engine.folder(job)
    plan = cfd_engine._read(where / "plan.json")
    key = next((k for k, n in (plan or {}).get("facts", {}).get("names", {}).items() if n == body), None)
    path = where / f"skin_{mesh}_{key}.npz"
    if key is None or not path.is_file():
        return None
    with np.load(path) as got:
        out = {k: got[k].astype(float) for k in got.files}
    out["centres"], out["areas"] = out["centres"] * 1e3, out["areas"] * 1e6
    return out
