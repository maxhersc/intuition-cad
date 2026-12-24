"""`stress`: a real linear-static finite-element analysis of one body, or of several
bodies bonded where they touch (GENERATIVE.md section 5, stage a; SIMULATION_DYNAMICS.md
section 6).

`bodies` names other bodies, fragmented together with `body` (copies) so a face they
share is meshed with shared nodes: bonded exactly, no tie tolerance. `supports` holds
faces in some directions only (a roller, a pin). `print_frame` makes a printed body
orthotropic in its print frame (`*ELASTIC, TYPE=ENGINEERING CONSTANTS`) and reports the
tension ACROSS the layers apart from the stress WITHIN them, each against its own
stated strength. `thermal` solves the steady temperatures on the same mesh first
(`thermal.py`) and loads the solid with them, alone or beside the mechanical loads.
`Setup` is the model, mesh and boundary `fem_modes` (modal, buckling) and `thermal`
share.

    stress(body, fixed, loads, E_gpa, E_source, poisson, poisson_source, ...)

reached through `simulate("stress", {...})` and the existing `measure` request
(`mechanics.QUERIES`). It READS AND NEVER WRITES: the body's exact solid is copied,
the copy is written to a temporary folder, `gmsh` meshes it and `ccx` solves it as
separate programs (`fem.py`), the folder is removed, and no document, transaction,
log entry or history step is touched (the tests compare the design's fingerprint).

THE HARNESS INFORMS, IT DOES NOT REFUSE. A setup the solver cannot take (a force at
a point, a moment, a body with nothing holding it, a number that is missing, a mesh
too fine to solve in time, a solver that is not installed or that failed) is answered NOT MEASURED with the reason; the caller still gets a
sentence and a structure it can read, never a traceback. Only an argument the query
does not have is refused, by the door every query goes through.

EVERY NUMBER THE ANSWER RESTS ON IS THE CALLER'S, AND EVERY ONE STATED IS USED
(SOURCES_INFORM.md, 2026-12-08). Its source (`structural.parse_source`: datasheet |
brief | measured | calculated | guess; none or an untagged one is kept as `guess`) is
INFORMATION: the answer lists each figure with its source in `inputs`, names the
caller's own estimates in `estimates` (and `E_guessed`, `poisson_guessed`,
`yield_guessed`, `density_guessed`) and says so in its summary, and never withholds a
number for it. A MISSING modulus or Poisson's ratio is NOT MEASURED. The yield stress
decides only the safety factor: without it the stresses are given and the safety
factor reads NOT MEASURED. No strength value is stored anywhere in the repository and
none is looked up.

WHAT THE ANSWER SAYS ABOUT ITSELF. A stress at the edge of a fixed face or a loaded
face depends on the mesh (a constraint singularity) and is NOT a yield prediction:
the answer gives the peak, whether it sits at a constraint, and the peak AWAY from
every constrained face. It is isotropic and linear, no contact
unless `contact` states it, no bolts, no stress
concentration below the mesh size, and not converged unless `converge` ran the mesh
again at half the size.

Units: millimetres, newtons, megapascals (the modulus arrives in GPa).
"""
import dataclasses
import math
import shutil
import tempfile
import time
from collections import Counter

import FreeCAD as App
import Part

from . import fem, fem_joints, fem_pose, infill as _infill, kept_results, model, pick, structural
from . import stress_contact
from .model import KernelError

V = App.Vector

from .stress_inputs import (  # noqa: E402
    ASSUMPTIONS, CONSTRAINT_BAND, CONVERGED_FRACTION, DEFAULT_SECONDS, MAX_ELEMENTS, MAX_SECONDS,
    NotMeasured, default_mesh, estimate, estimate_words, not_measured, parse_loads,
    parse_material, selectors)


def _r(value, places=4):
    return round(float(value), places) + 0.0


def _pt(p):
    return [_r(p[0]), _r(p[1]), _r(p[2])]


class _Model:
    """The bodies an analysis meshes: the first is `body`, the rest are `bodies`
    BONDED to it where they touch, except across a joint `joints` models as one. Each
    shape is a copy in world coordinates, at the `pose` asked for (`fem_pose.py`)."""

    def __init__(self, body, bodies=None, pose=None, joints=None, contact=None):
        if not isinstance(body, str) or not body.strip():
            raise NotMeasured("`body` is the name of the body to analyse")
        names = [body]
        if bodies not in (None, [], ""):
            if isinstance(bodies, str):
                bodies = [bodies]
            if not isinstance(bodies, (list, tuple)) or not all(isinstance(b, str) for b in bodies):
                raise NotMeasured("`bodies` is a list of the names of the other bodies, bonded to "
                                  "`body` where they touch")
            names += [b for b in bodies if b not in names]
        self.names = names
        self.objs = [model.get_body(n) for n in names]      # a KernelError lists the bodies
        self.placing = fem_pose.Placing(names, self.objs, pose)
        self.shapes = self.placing.shapes           # where the pose has them, in the world
        for name, shape in zip(names, self.shapes):
            if not shape.Solids or not shape.isValid():
                raise NotMeasured(f"{name!r} is not a valid closed solid, so it cannot be meshed")
        self.region_body: dict = {}
        self.overlaps: list = []
        self._faces: dict = {}
        self.deadline = None            # time.monotonic() at the time limit (common_inputs)
        if len(names) > 1:
            for i in range(len(names)):
                for j in range(i + 1, len(names)):
                    a, b = self.shapes[i], self.shapes[j]
                    if not a.BoundBox.intersect(b.BoundBox):
                        continue
                    v = a.common(b).Volume
                    if v > 1e-6:
                        self.overlaps.append((names[i], names[j], v))
        self.contacts = stress_contact.Contacts(self, contact)
        self.joints = fem_pose.Joints(self, joints, self.contacts)
        self.contacts.check(self)

    @property
    def several(self):
        return len(self.names) > 1

    @property
    def volume(self):
        return sum(s.Volume for s in self.shapes)

    def bbox(self):
        box = model.bbox(self.shapes[0])
        for sh in self.shapes[1:]:
            box.add(model.bbox(sh))
        return box

    def write_brep(self, path):
        """One BREP to mesh. Several bodies are FRAGMENTED together (a general fuse of
        the copies), so a face two bodies share is one face in the file and gmsh meshes
        both sides of it with the same nodes: the bodies are bonded there exactly,
        with no tie tolerance and no gap. Across a modelled joint they are not: each
        bonded group is fragmented on its own and they stand side by side in the file."""
        if not self.several:
            self.shapes[0].exportBrep(path)
            return
        done = []
        self.region_group = {}
        for g, bodies in enumerate(self.joints.groups):
            shape = self.shapes[bodies[0]]
            if len(bodies) > 1:
                shape, _ = shape.generalFuse([self.shapes[b] for b in bodies[1:]])
            for _ in shape.Solids:
                self.region_group[len(self.region_group) + 1] = g
            done.append(shape)
        (done[0] if len(done) == 1 else Part.makeCompound(done)).exportBrep(path)

    def assign_regions(self, mesh):
        """Which body each meshed solid (gmsh volume) belongs to, by where its first
        element's centre lies (an overlap goes to the body named first)."""
        first: dict = {}
        for e, region in enumerate(mesh.regions or [1] * len(mesh.tets)):
            first.setdefault(region, e)
        for region, e in first.items():
            tet = mesh.tets[e]
            c = [sum(mesh.nodes[n][k] for n in tet[:4]) / 4.0 for k in range(3)]
            owner = 0
            if self.several:
                # bodies on two sides of a modelled joint may lie in one another
                group = self.region_group.get(region) if len(self.joints.groups) > 1 else None
                mine = range(len(self.shapes)) if group is None else self.joints.groups[group]
                owner = mine[0]
                for b in mine:
                    shape = self.shapes[b]
                    try:
                        if shape.isInside(V(*c), 1e-6, True):
                            owner = b
                            break
                    except Exception:
                        continue
            self.region_body[region] = owner

    def faces(self, expressions, who):
        """[(body index, face index)] the selectors pick. With several bodies a selector
        may start with a body's name and a colon (`Plate:faces(at="max z")`); one
        without names `body`. They are read on the body AS BUILT: a pose moves the faces
        and does not renumber them."""
        refs: list = []
        for expression in expressions:
            b, text = 0, expression
            head = expression.split("(", 1)[0]
            if ":" in head:
                name, rest = expression.split(":", 1)
                if name.strip() in self.names:
                    b, text = self.names.index(name.strip()), rest.strip()
                else:
                    raise NotMeasured(f"{who} {expression!r} names the body {name.strip()!r}, "
                                      f"which is not one of the analysed bodies "
                                      f"{self.names}")
            try:
                sel = pick.resolve(self.placing.built[b], text, "faces", self.objs[b], who=who)
            except KernelError as exc:
                raise NotMeasured(str(exc)) from None
            for i in sel.ids:
                if (b, i) not in refs:
                    refs.append((b, i))
        return refs

    def face(self, ref):
        # `Shape.Faces` builds the whole list on every call: 33 ms for a topology
        # result's 9,089 faces, asked 8,448 times by `_far_peak` (282 of a 326 s
        # analysis), so each body's list is made once
        faces = self._faces.get(ref[0])
        if faces is None:
            faces = self._faces[ref[0]] = self.shapes[ref[0]].Faces
        return faces[ref[1]]


# ── which mesh triangles lie on which faces ─────────────────────────────────

class _FaceTest:
    """Whether a point lies on one face of the body, quickly for a plane."""

    def __init__(self, face, tol):
        self.face, self.tol = face, tol
        box = face.BoundBox
        self.lo = (box.XMin - tol, box.YMin - tol, box.ZMin - tol)
        self.hi = (box.XMax + tol, box.YMax + tol, box.ZMax + tol)
        self.plane = None
        if model.is_planar(face):
            n = model.outward(face)
            self.plane = (n, face.CenterOfMass)

    def on(self, p):
        for k in range(3):
            if p[k] < self.lo[k] or p[k] > self.hi[k]:
                return False
        if self.plane is not None:
            n, c = self.plane
            return abs(n[0] * (p[0] - c.x) + n[1] * (p[1] - c.y) + n[2] * (p[2] - c.z)) <= self.tol
        return self.face.distToShape(Part.Vertex(V(*p)))[0] <= self.tol


def _late(deadline):
    """Stop when the time limit is past: gmsh and ccx are killed at it, and the work
    around them (a distance to a face of hundreds of edges takes milliseconds, and is
    asked thousands of times) has to end there too."""
    if deadline is not None and time.monotonic() > deadline:
        raise NotMeasured("the time limit was reached while the faces and the answer were "
                          "being worked out, after meshing (`time_limit_s`, at most "
                          f"{MAX_SECONDS:g} s): give a coarser `mesh_mm`, or a body with "
                          "fewer small faces and edges")


def _face_triangles(mesh, tests, corners=False, deadline=None):
    """For each face test: the surface triangles all of whose edge-middle nodes lie
    on it (found by DISTANCE to the face's own shape, never by a face number, which
    does not survive meshing). With *corners* (a mesh whose mid-side nodes are on
    the straight edges, so off a curved face) the corner nodes are tested instead.

    A flat face's test sees its plane and its box, so it also takes another face in the
    same plane inside that box (a post's top inside a cup's rim). All the triangles of
    one gmsh surface lie on one face, so the largest of each surface is measured to the
    face itself, and a surface that is not on it is left out whole."""
    found = {}
    memo: dict = {}
    for key, test in tests.items():
        hits = []
        for t, tri in enumerate(mesh.tris):
            ok = True
            for n in (tri[:3] if corners else tri[3:]):
                cached = memo.get((key, n))
                if cached is None:
                    if test.plane is None and len(memo) % 64 == 0:
                        _late(deadline)
                    cached = memo[(key, n)] = test.on(mesh.nodes[n])
                if not cached:
                    ok = False
                    break
            if ok:
                hits.append(t)
        if test.plane is not None and hits:
            groups: dict = {}
            for t in hits:
                groups.setdefault(mesh.surfaces[t], []).append(t)
            hits = sorted(t for tris in groups.values() if _on_face(mesh, test, tris)
                          for t in tris)
        _late(deadline)
        found[key] = hits
    return found


def _on_face(mesh, test, tris):
    """Whether the largest of *tris* has its middle on the face itself."""
    nodes = mesh.nodes
    big = mesh.tris[max(tris, key=lambda t: fem.tri_area(mesh.tris[t], nodes))]
    middle = [sum(nodes[n][k] for n in big[:3]) / 3.0 for k in range(3)]
    return test.face.distToShape(Part.Vertex(V(*middle)))[0] <= test.tol


def _outward_normals(mesh, tris, refs, hits, mdl):
    """[(area, outward unit normal)] of the loaded *tris*: away from the fourth corner of
    the tetrahedron each belongs to (between bonded bodies, the one in the body whose face
    was picked). The solid itself is not asked: a triangle across a curved face lies a
    little inside it, so a point just off its middle could read as inside on both sides,
    and it costs milliseconds a time on a face of hundreds of edges."""
    owner = {t: r[0] for r in refs for t in hits[("load", r)]}
    sides = fem.element_faces(mesh, tris)
    out = []
    for t in tris:
        a, b, c = (mesh.nodes[i] for i in mesh.tris[t][:3])
        area, n = fem.tri_area_normal(a, b, c)
        elements = [e for e, _ in sides[t]]
        mine = [e for e in elements
                if mesh.regions and mdl.region_body.get(mesh.regions[e]) == owner[t]]
        for e in (mine or elements)[:1]:
            d = next(mesh.nodes[i] for i in mesh.tets[e][:4] if i not in mesh.tris[t][:3])
            if sum(n[k] * (d[k] - a[k]) for k in range(3)) > 0:
                n = tuple(-x for x in n)
        out.append((area, n))
    return out


# ── the setup every analysis shares ─────────────────────────────────────────

class Setup:
    """A meshed model with its supports and loads: what `stress`, `modal` and
    `buckling` each hand to the solver.

    `fixed` are (body, face) refs held in all three translations; `held` is
    [(refs, dofs)] for a support that holds only some directions (dofs a set of 1, 2,
    3 for x, y, z); `loads` [(selectors, refs, kind, value)] as `parse_loads` gives them."""

    def __init__(self, mdl, h, fixed, held, loads, gravity, densities, work, deadline,
                 need_support=True):
        brep = f"{work}/shape.brep"
        mdl.write_brep(brep)
        straight = any(model.is_faceted(s) for s in mdl.shapes)
        mesh = fem.mesh_gmsh(brep, h, work, max(2.0, deadline - time.monotonic()),
                             straight=straight, finer=mdl.contacts.finer(mdl, h))
        mdl.assign_regions(mesh)
        bb = mdl.bbox()
        tol = max(1e-3, 1e-4 * math_diag(bb))
        self._tol, self._straight, self._deadline = tol, straight, deadline
        self.model, self.mesh, self.h = mdl, mesh, h
        self._surface_group = None
        tests = {("fix", r): _FaceTest(mdl.face(r), tol) for r in fixed}
        for refs, _ in held:
            for r in refs:
                tests.setdefault(("held", r), _FaceTest(mdl.face(r), tol))
        for _, refs, _, _ in loads:
            for r in refs:
                tests.setdefault(("load", r), _FaceTest(mdl.face(r), tol))
        hits = self._hits(tests)
        fixed_nodes = set()
        for r in fixed:
            for t in hits[("fix", r)]:
                fixed_nodes.update(mesh.tris[t])
        if fixed and not fixed_nodes:
            raise NotMeasured("the fixed faces hold no mesh node: the mesh is too coarse for "
                              "them (give a smaller `mesh_mm`)")
        held_nodes: dict = {}
        for refs, dofs in held:
            got = set()
            for r in refs:
                for t in hits[("held", r)]:
                    got.update(mesh.tris[t])
            if not got:
                raise NotMeasured("a support's faces hold no mesh node: the mesh is too coarse "
                                  "for them (give a smaller `mesh_mm`)")
            for n in got:
                held_nodes.setdefault(n, set()).update(dofs)
        forces: dict = {}
        total = [0.0, 0.0, 0.0]
        #: the loads' sizes added up, however they point (N)
        self.gross = 0.0
        areas = []
        for sel, refs, kind, value in loads:
            tris = sorted({t for r in refs for t in hits[("load", r)]})
            if not tris:
                raise NotMeasured("a loaded face holds no mesh triangle: the mesh is too coarse "
                                  "for it (give a smaller `mesh_mm`)")
            geo = _outward_normals(mesh, tris, refs, hits, mdl)
            area = sum(a for a, _ in geo)
            areas.append(area)
            for t, (a, n) in zip(tris, geo):
                if kind == "force":
                    traction = (value[0] / area, value[1] / area, value[2] / area)
                else:
                    traction = (-value * n[0], -value * n[1], -value * n[2])
                fem.add_forces(forces, fem.consistent_nodal_forces(mesh.tris[t], mesh.nodes,
                                                                    traction))
                total[0] += traction[0] * a
                total[1] += traction[1] * a
                total[2] += traction[2] * a
                self.gross += math.sqrt(sum(c * c for c in traction)) * a
        weight = [0.0, 0.0, 0.0]
        if gravity:
            weight[2] = -sum(shape.Volume * densities[b] * 1e-9 * 9806.65
                             for b, shape in enumerate(mdl.shapes))
        self.fixed_nodes, self.held_nodes = fixed_nodes, held_nodes
        self.boundary = fem.Boundary(fixed=fixed_nodes, forces=forces, held=held_nodes,
                                     gravity=(0.0, 0.0, -9806.65) if gravity else None)
        self.applied = [total[k] + weight[k] for k in range(3)]
        self.areas = areas
        self.pieces = self.pieces_with(set(fixed_nodes) | set(held_nodes))
        #: how many ways the pieces can still move past their joints and supports
        self.free_motions = 0
        parts, edges = self._rigid_parts()
        self.parts = parts
        #: whether modes at zero are told by counting: something can turn that is no rigid shape
        self.counted = bool(mdl.joints.modelled or edges)
        if self.counted:
            self._join(need_support, parts, edges)
        elif need_support and not mdl.contacts:
            for members, supported in self.pieces:
                if not supported:
                    names = sorted({mdl.names[mdl.region_body[r]] for r in members})
                    raise NotMeasured(
                        f"{', '.join(names)} touches nothing that is held: "
                        + ("it shares no face with a supported body, so it would move as a "
                           "rigid body (bodies are bonded only where they touch)"
                           if mdl.several else "it would move as a rigid body")
                        + self._joint_hint(names))

    def _joint_hint(self, names):
        """The joint that would connect these bodies, when a record does."""
        mdl = self.model
        mine = {mdl.names.index(n) for n in names}
        found = [n for n, (one, two) in mdl.joints.between.items()
                 if bool(mine & set(one)) != bool(mine & set(two))]
        if not found:
            return ""
        return (f". The joint {found[0]!r} connects it: pass joints {{\"{found[0]}\": \"free\"}} "
                f"for a pin, \"held\" for one its motor holds")

    def _rigid_parts(self):
        """([regions that share mesh FACES], [(part, part, points)]). Bodies that meet only
        along an edge or at a corner share nodes there and no face: in a solid mesh that is
        a hinge or a swivel with nothing against it, not a bond."""
        mesh = self.mesh
        whole = [members for members, _ in self.pieces]
        if all(len(members) == 1 for members in whole):
            return whole, []
        boxes: dict = {}
        for e, tet in enumerate(mesh.tets):
            boxes.setdefault(mesh.regions[e], set()).update(tet[:4])
        faces: dict = {}
        root = {r: r for r in boxes}

        def find(x):
            while root[x] != x:
                x = root[x]
            return x

        common = {n for n, k in Counter(n for ns in boxes.values() for n in ns).items() if k > 1}
        for e, tet in enumerate(mesh.tets):
            corners = [n for n in tet[:4] if n in common]
            for skip in range(4 if len(corners) == 4 else 1 if len(corners) == 3 else 0):
                key = frozenset(corners if len(corners) == 3 else corners[:skip] + corners[skip + 1:])
                other = faces.setdefault(key, mesh.regions[e])
                root[find(mesh.regions[e])] = find(other)
        parts: dict = {}
        for r in boxes:
            parts.setdefault(find(r), set()).add(r)
        parts = list(parts.values())
        edges = []
        nodes = [set().union(*(boxes[r] for r in members)) for members in parts]
        for a in range(len(parts)):
            for b in range(a + 1, len(parts)):
                met = sorted(nodes[a] & nodes[b])
                if met:
                    edges.append((a, b, [mesh.nodes[n] for n in met]))
        return parts, edges

    def _join(self, need_support, parts, edges):
        """The modelled joints' equations on this mesh; NotMeasured when the machine can
        still move (counted on rigid pieces, before the solver meets a singular matrix)."""
        mdl, mesh = self.model, self.mesh
        ties = self.boundary.ties = [j.tie(self) for j in mdl.joints.modelled]
        node_piece = {}
        for q, members in enumerate(parts):
            for e, region in enumerate(mesh.regions):
                if region in members:
                    node_piece.update(dict.fromkeys(mesh.tets[e], q))
        held: dict = {}
        for nodes, dofs_of in ((self.fixed_nodes, lambda n: (1, 2, 3)),
                               (self.held_nodes, self.held_nodes.get)):
            nodes = sorted(nodes)
            for n in nodes[::max(1, len(nodes) // 200)]:
                held.setdefault(node_piece[n], []).extend((mesh.nodes[n], d) for d in dofs_of(n))
        piece_of = {(k, side): node_piece[getattr(tie, side).nodes[0]]
                    for k, tie in enumerate(ties) for side in ("moving", "fixed")}
        bb = mdl.bbox()
        centre, length = tuple(bb.Center), 0.5 * math_diag(bb)
        found = fem_joints.motions(len(parts), held, ties, piece_of, centre, length, edges)
        self.free_motions = len(found)
        if not found or not need_support:
            return
        loose = fem_joints.moving_joints(found, ties, piece_of, centre, length)
        if loose:
            raise NotMeasured(
                f"the machine can move: {' and '.join(repr(n) for n in loose)} "
                f"{'is' if len(loose) == 1 else 'are'} free and nothing else stops "
                f"{'it' if len(loose) == 1 else 'them'}, so there is no resting shape to analyse "
                f"(a linkage in a straight line can move too, by a hair). Pass joints "
                f"{{\"{loose[0]}\": \"held\"}} if its motor or a lock holds it, or hold another "
                f"part")
        names = sorted({mdl.names[mdl.region_body[r]] for q, members in enumerate(parts)
                        for r in members if max(abs(v) for way in found for v in way[q]) > 1e-4})
        for a, b, _ in edges:
            if max(float(abs(way[a] - way[b]).max()) for way in found) > 1e-4:
                one, two = (sorted({mdl.names[mdl.region_body[r]] for r in parts[q]})
                            for q in (a, b))
                raise NotMeasured(
                    f"{', '.join(one)} and {', '.join(two)} meet only along an edge or at a point"
                    + (" at this pose" if mdl.placing.values is not None else "")
                    + ", which holds no turning, so one can turn on the other and there is no "
                      "resting shape to analyse" + self._joint_hint(two))
        raise NotMeasured(f"{', '.join(names)}: not held well enough; it can still move as a rigid "
                          f"body past its supports and joints" + self._joint_hint(names))

    def together(self, one, two):
        """How bodies *one* and *two* are joined on the mesh: "face" (bonded, through others
        or not), "edge" (they meet only along an edge or at a point somewhere on the way), or
        None."""
        body = self.model.region_body
        for how, groups in (("face", self.parts), ("edge", [m for m, _ in self.pieces])):
            sides = [{q for q, members in enumerate(groups)
                      if any(body[r] in side for r in members)} for side in (one, two)]
            if sides[0] & sides[1]:
                return how
        return None

    def _hits(self, tests):
        """`_face_triangles`, and with modelled joints only those of the face's own body:
        the faces of a pin and its hole lie on one another and are meshed apart."""
        hits = _face_triangles(self.mesh, tests, self._straight, self._deadline)
        groups = self.model.joints.groups
        if len(groups) < 2:
            return hits
        if self._surface_group is None:
            one = {s: t for t, s in enumerate(self.mesh.surfaces)}
            sides = fem.element_faces(self.mesh, one.values())
            self._surface_group = {
                s: self.model.joints.group_of(self.model.region_body[
                    self.mesh.regions[sides[t][0][0]]]) for s, t in one.items() if sides[t]}
        out = {}
        for key, tris in hits.items():
            ref = key[1] if key[0] in ("fix", "held", "load") else key
            want = self.model.joints.group_of(ref[0])
            out[key] = [t for t in tris if self._surface_group.get(self.mesh.surfaces[t]) == want]
        return out

    def node_bodies(self):
        """The body each node belongs to (the first, where bonded bodies share it)."""
        owner = [0] * len(self.mesh.nodes)
        if self.model.several:
            for e in range(len(self.mesh.tets) - 1, -1, -1):
                b = self.model.region_body[self.mesh.regions[e]]
                for n in self.mesh.tets[e]:
                    owner[n] = b
        return owner

    def late(self):
        _late(self._deadline)

    def triangles(self, refs):
        """The surface triangles lying on the faces *refs*, on this mesh."""
        tests = {r: _FaceTest(self.model.face(r), self._tol) for r in refs}
        hits = self._hits(tests)
        return sorted({t for tris in hits.values() for t in tris})

    def pieces_with(self, known):
        """[(regions, whether it holds one of the nodes *known*)] for each connected piece
        of the mesh (solids that share nodes are one piece): with the fixed and held nodes,
        a piece that has none floats."""
        parent: dict = {}

        def find(x):
            while parent.get(x, x) != x:
                parent[x] = parent.get(parent[x], parent[x])
                x = parent[x]
            return x

        regions = self.mesh.regions or [1] * len(self.mesh.tets)
        owner: dict = {}
        for e, tet in enumerate(self.mesh.tets):
            r = regions[e]
            parent.setdefault(r, r)
            for n in tet[:4]:
                if n in owner and find(owner[n]) != find(r):
                    parent[find(owner[n])] = find(r)
                owner.setdefault(n, r)
        groups: dict = {}
        for r in parent:
            groups.setdefault(find(r), set()).add(r)
        out = []
        for members in groups.values():
            sup = any(find(owner[n]) == find(next(iter(members))) for n in known
                      if n in owner)
            out.append((members, sup))
        return out

    def material(self, materials):
        """One `fem.Material`, or {region: Material} when several bodies are meshed;
        *materials* is per body (a list) or one for all."""
        if not isinstance(materials, list):
            return materials
        if not self.model.several:
            return materials[0]
        return {r: materials[b] for r, b in self.model.region_body.items()}


def _solve_case(mdl, h, fixed_refs, held_specs, load_specs, materials, densities, gravity,
                deadline, heat=None):
    """Mesh at *h*, build the boundary, solve statically. Returns (setup, fields). With
    *heat* (a `thermal.StressCase`) the temperatures are solved on the same mesh first
    and load it too; `setup.heat` is that solve."""
    work = tempfile.mkdtemp(prefix="athena-fem-")
    try:
        setup = Setup(mdl, h, fixed_refs, held_specs, load_specs, gravity, densities, work,
                      deadline)
        if isinstance(materials, _InfillMaterials):
            m = materials.material
            per, depth, mixed = _infill.materials(setup.mesh, materials.spec, m.E_mpa, m.nu,
                                                  m.density_t_mm3)
            materials.last = (depth, mixed)
            solver = per
        else:
            solver = setup.material(materials)
        if heat is not None:
            setup.heat, solver = heat.apply(setup, solver, work, deadline)
        if mdl.contacts:
            fields = mdl.contacts.solve(setup, materials, solver, work, deadline)
        else:
            fields = fem.solve(setup.mesh, setup.boundary, solver, work,
                               max(2.0, deadline - time.monotonic()))
        # ccx's RF at a node is the reaction AND any load put on that node, so where a
        # supported face meets a loaded one the shared edge's load is taken off
        # (measured: a 1000 N pull on a face meeting two rollers read 915.86 N back)
        forces = setup.boundary.forces
        shared = [forces[n] for n in setup.fixed_nodes | set(setup.held_nodes) if n in forces]
        fields.reaction = tuple(r - sum(f[k] for f in shared)
                                for k, r in enumerate(fields.reaction))
        return setup, fields
    finally:
        shutil.rmtree(work, ignore_errors=True)


def math_diag(bb):
    return math.sqrt(bb.XLength ** 2 + bb.YLength ** 2 + bb.ZLength ** 2)


def _distance_to_faces(mdl, refs, point):
    d = float("inf")
    vertex = Part.Vertex(V(*point))
    for r in refs:
        d = min(d, mdl.face(r).distToShape(vertex)[0])
    return d


def _face_words(mdl, point):
    best = None
    vertex = Part.Vertex(V(*point))
    for b, shape in enumerate(mdl.shapes):
        for i, face in enumerate(shape.Faces):
            d = face.distToShape(vertex)[0]
            if best is None or d < best[0]:
                best = (d, b, i, face)
    if best is None:
        return None
    _, b, i, face = best
    kind = "plane" if model.is_planar(face) else type(face.Surface).__name__.lower()
    c = face.CenterOfMass
    out = {"index": i, "kind": kind, "centre_mm": _pt((c.x, c.y, c.z)),
           "area_mm2": _r(face.Area, 3)}
    if mdl.several:
        out["body"] = mdl.names[b]
    return out


def _far_peak(mdl, mesh, values, constrained, away_mm, limit=4000):
    """The node with the largest *values* at least *away_mm* from every constrained
    face (None when no node is that far)."""
    if not constrained:
        return max(range(len(values)), key=values.__getitem__)
    boxes = [mdl.face(r).BoundBox for r in constrained]
    for tried, node in enumerate(sorted(range(len(values)), key=values.__getitem__,
                                        reverse=True)):
        if tried > limit:
            break
        # a face is never nearer than its box, which costs nothing to measure to
        x, y, z = mesh.nodes[node]
        if min(math.hypot(max(b.XMin - x, 0.0, x - b.XMax), max(b.YMin - y, 0.0, y - b.YMax),
                          max(b.ZMin - z, 0.0, z - b.ZMax)) for b in boxes) >= away_mm:
            return node
        if tried % 16 == 0:
            _late(mdl.deadline)
        if _distance_to_faces(mdl, constrained, mesh.nodes[node]) >= away_mm:
            return node
    return None


def _measures(mdl, mesh, fields, constrained, h, away_mm):
    """Peak von Mises and displacement, where, and the peak away from the
    constrained faces."""
    vm = [fem.von_mises(s) for s in fields.s]
    disp = [math.sqrt(u[0] ** 2 + u[1] ** 2 + u[2] ** 2) for u in fields.u]
    top = max(range(len(vm)), key=vm.__getitem__)
    big = max(range(len(disp)), key=disp.__getitem__)
    d_top = _distance_to_faces(mdl, constrained, mesh.nodes[top]) if constrained \
        else float("inf")
    away = _far_peak(mdl, mesh, vm, constrained, away_mm)
    return vm, disp, top, big, d_top, away


def parse_supports(supports):
    """[(selectors, dofs)] from `supports`: [{faces, directions}] where directions is
    a string of x, y, z ("yz") or a list of them: those translations are held on the
    faces and the others move freely."""
    if supports in (None, []):
        return []
    if isinstance(supports, dict):
        supports = [supports]
    if not isinstance(supports, list):
        raise NotMeasured("`supports` is a list of {faces, directions} (directions such as "
                          "\"yz\": the translations held; the others are free)")
    out = []
    for n, sup in enumerate(supports):
        if not isinstance(sup, dict):
            raise NotMeasured(f"supports[{n}] is {{faces, directions}}")
        extra = set(sup) - {"faces", "directions"}
        if extra:
            raise NotMeasured(f"supports[{n}] has no field {sorted(extra)[0]!r}; its fields "
                              f"are faces and directions")
        sel = selectors(sup.get("faces"), f"supports[{n}].faces")
        if not sel:
            raise NotMeasured(f"supports[{n}] names no `faces`")
        d = sup.get("directions")
        letters = list(d) if isinstance(d, str) else d
        if not isinstance(letters, (list, tuple)) or not letters or \
                not all(isinstance(c, str) and c.lower() in "xyz" and len(c) == 1 for c in letters):
            raise NotMeasured(f"supports[{n}].directions is a string of x, y and z (such as "
                              f"\"yz\"): the translations held on those faces")
        out.append((sel, {"xyz".index(c.lower()) + 1 for c in letters}))
    return out


def stress(body, fixed, loads=None, gravity=False, E_gpa=None, E_source=None,
           poisson=None, poisson_source=None, yield_mpa=None, yield_source=None, source=None,
           density_g_cm3=None, density_source=None, mesh_mm=None, converge=False,
           away_mm=None, probes=None, time_limit_s=DEFAULT_SECONDS, bodies=None,
           supports=None, print_frame=None, materials=None, infill=None, thermal=None,
           pose=None, joints=None, contact=None):
    started = time.monotonic()
    try:
        return _stress(started, body, fixed, loads, gravity, E_gpa, E_source, poisson,
                       poisson_source, yield_mpa, yield_source, source, density_g_cm3,
                       density_source, mesh_mm, converge, away_mm, probes, time_limit_s,
                       bodies, supports, print_frame, materials, infill, thermal, pose, joints,
                       contact)
    except NotMeasured as exc:
        return not_measured(exc.args[0] if exc.args else "the setup cannot be solved")
    except fem.Unavailable as exc:
        return not_measured(str(exc), solver_failed=True)
    except KernelError as exc:
        if getattr(exc, "refusal", False):
            raise
        return not_measured(str(exc))
    except ValueError as exc:
        return not_measured(str(exc))


class _InfillMaterials:
    """The solid's material and the infill, for `_solve_case` to spread over the
    elements once the mesh exists (`infill.materials`)."""

    def __init__(self, material, spec):
        self.material, self.spec = material, spec
        self.last = None


def body_densities(mdl, density, need, own=None):
    """Per body: the density (g/cm3) and its source text, from the body's own entry in
    `materials`, else the stated one, else the body's material stamp; NotMeasured naming
    a body that has none."""
    out = []
    for b, (name, obj) in enumerate(zip(mdl.names, mdl.objs)):
        if own and own[b] is not None:
            out.append((own[b][0], own[b][2]))
            continue
        if density is not None:
            out.append((density[0], density[2]))
            continue
        stamp = model.stamp_of(obj, "material") or {}
        if stamp.get("density_g_cm3"):
            out.append((float(stamp["density_g_cm3"]),
                        f"kernel: the density table's {stamp.get('name')} (ops.MATERIALS, "
                        f"which cites no datasheet)"))
        elif need:
            raise NotMeasured(f"{need} needs a density: {name!r} has no material, so give "
                              f"`density_g_cm3` with a `density_source`")
        else:
            out.append((None, None))
    return out


def common_inputs(body, bodies, fixed, supports, time_limit_s, started, pose=None, joints=None,
                  contact=None):
    """The model, its fixed refs and its partial supports, and the deadline."""
    try:
        limit = min(structural.number(time_limit_s, "time_limit_s", positive=True), MAX_SECONDS)
    except ValueError as exc:
        raise NotMeasured(str(exc)) from None
    mdl = _Model(body, bodies, pose, joints, contact)
    fixed_refs = mdl.faces(selectors(fixed, "fixed"), "`fixed`")
    held = [(mdl.faces(sel, "a support's `faces`"), dofs) for sel, dofs in parse_supports(supports)]
    mdl.deadline = started + limit
    return mdl, fixed_refs, held, mdl.deadline


def mesh_size(mdl, mesh_mm):
    bb0 = mdl.bbox()
    h = (structural.number(mesh_mm, "mesh_mm", positive=True) if mesh_mm is not None
         else default_mesh((bb0.XLength, bb0.YLength, bb0.ZLength)))
    said = "stated" if mesh_mm is not None else "chosen from the body's size"
    tets = estimate(mdl.volume, h)
    if tets > MAX_ELEMENTS:
        raise NotMeasured(f"a mesh of {h:g} mm would be about {tets:,.0f} elements, more than "
                          f"this analysis solves in its time limit ({MAX_ELEMENTS:,}). Give a "
                          f"larger `mesh_mm`")
    return h, said


def _stress(started, body, fixed, loads, gravity, E_gpa, E_source, poisson, poisson_source,
            yield_mpa, yield_source, source, density_g_cm3, density_source, mesh_mm,
            converge, away_mm, probes, time_limit_s, bodies, supports, print_frame,
            materials=None, infill=None, thermal=None, pose=None, joints=None, contact=None):
    mdl, fixed_ids, held, deadline = common_inputs(body, bodies, fixed, supports, time_limit_s,
                                                   started, pose, joints, contact)
    if mdl.contacts and (print_frame is not None or thermal is not None):
        raise NotMeasured("`contact` with `print_frame` or `thermal` is not taken: the two together "
                          "have not been checked against anything. Leave one out")
    material_stamp = model.stamp_of(mdl.objs[0], "material") or {}
    mat, yld, density = parse_material(
        E_gpa, E_source, poisson, poisson_source, yield_mpa, yield_source, source,
        density_g_cm3, density_source, bool(gravity) and not mdl.several, material_stamp)
    mats, own = body_materials(mdl, materials, mat)
    densities = None
    if gravity:
        given = density if not mdl.several else _stated_density(density_g_cm3, density_source)
        per = body_densities(mdl, given, "gravity", own)
        densities = [d for d, _ in per]
        if density is None:
            density = given or (per[0][0], "kernel", per[0][1])
    frame = parse_print_frame(print_frame, mat, source) if print_frame is not None else None
    fill = None
    if infill is not None:
        if mdl.several:
            raise NotMeasured("`infill` is modelled for one body: analyse each printed body "
                              "on its own, or leave `infill` out for bonded bodies")
        if frame is not None:
            raise NotMeasured("`infill` and `print_frame` together are not modelled: give one "
                              "(the infill's walls are what the layers would weaken)")
        try:
            fill = _infill.parse(infill, mat["E"][0], yld[0] if yld else None, source)
        except _infill.InfillError as exc:
            raise NotMeasured(str(exc)) from None
    heat = None
    if thermal is not None:
        if frame is not None or fill is not None:
            raise NotMeasured("`thermal` with `print_frame` or `infill` is not modelled (layers "
                              "and infill change how heat flows and how the part expands, and no "
                              "figure for that is taken): leave one out")
        if mdl.joints.modelled:
            raise NotMeasured("`thermal` with a modelled joint is not taken: how much heat crosses "
                              "a pin or a slide is not known here. Leave one out")
        from .thermal import StressCase
        heat = StressCase(mdl, thermal, source)
    if not fixed_ids and not held:
        raise NotMeasured("nothing holds the body: it would move as a rigid body. Name the faces "
                          "that are fixed in `fixed`, such as faces(at=\"min x\") (a bolt or a "
                          "support is a fixed face here), or give `supports`")
    load_specs = []
    for sel, kind, value in parse_loads(loads):
        ids = mdl.faces(sel, "a load's `faces`")
        load_specs.append((sel, ids, kind, value))
    if not load_specs and not gravity and heat is None and not mdl.contacts.presses(mdl):
        raise NotMeasured("nothing loads the body: give `loads`, `gravity: true` or `thermal`")
    h, mesh_said = mesh_size(mdl, mesh_mm)
    constrained = list(dict.fromkeys(list(fixed_ids) + [r for refs, _ in held for r in refs]
                                     + [r for _, ids, _, _ in load_specs for r in ids]
                                     + [r for j in mdl.joints.modelled for f in j.faces for r in f]))
    # "Away from the constraints" means one DEPTH of the body in (the distance over
    # which the disturbance of a fixed or loaded face dies away, Saint-Venant), never
    # less than two mesh sizes; it does not move with the mesh, so a refinement series
    # reads one place.
    bb = mdl.bbox()
    depth = min(bb.XLength, bb.YLength, bb.ZLength)
    away = (structural.number(away_mm, "away_mm", positive=True) if away_mm is not None
            else max(CONSTRAINT_BAND * h, depth))
    solver_mats = _materials(mdl, mats, densities, frame)
    if fill is not None:
        solver_mats = _InfillMaterials(solver_mats[0], fill)
    setup, fields = _solve_case(mdl, h, fixed_ids, held, load_specs, solver_mats, densities,
                                bool(gravity), deadline, heat)
    out = _answer(mdl, setup, fields, h, mesh_said, away, constrained, mat, yld, density,
                  probes, heat.yield_shares(setup) if heat is not None else None)
    if mdl.several:
        for row, m in zip(out["bodies"], mats):
            row["E_gpa"] = {"value": m["E"][0], "source": m["E"][2]}
            row["poisson"] = {"value": m["nu"][0], "source": m["nu"][2]}
    if frame is not None:
        _print_answer(out, mdl, setup, in_body_axes(mdl, setup, fields), frame, constrained, away,
                      yld)
    if fill is not None:
        _infill_answer(out, setup, fields, fill, yld, h, solver_mats.last)
    _more_estimates(out, mdl, mats, own, frame)
    if heat is not None:
        heat.words(out, mdl, setup, setup.heat)
    _as_built(out, mdl, setup)
    mdl.joints.words(out, mdl, setup, fields)
    if mdl.contacts:
        mdl.contacts.words(out, mdl, setup, fields, setup.spring_share)
    if converge:
        out["convergence"] = _converge(mdl, out, h, fixed_ids, held, load_specs, solver_mats,
                                       densities, bool(gravity), constrained, away, deadline, heat)
        out["warnings"] = [w for w in out["warnings"] if not w.startswith("mesh not converged")]
        out["warnings"].append(out["convergence"]["summary"])
    out["seconds"] = _r(time.monotonic() - started, 2)
    kept_results.keep("stress", mdl.names, nodes=setup.mesh.nodes, tris=setup.mesh.tris,
                      surfaces=setup.mesh.surfaces, u=fields.u,
                      values=[fem.von_mises(s) for s in fields.s],
                      yield_mpa=yld[0] if yld else None, summary=out.get("summary"))
    return out


def in_body_axes(mdl, setup, fields):
    """*fields* with each node's stress in the axes its body had AS BUILT: a print's layers
    are the body's, and go with it when a pose turns it. The same fields with no pose."""
    if all(m is None for m in mdl.placing.moves):
        return fields
    import numpy as np
    owner = setup.node_bodies()
    turn = [np.array([mdl.placing.turned(b, e) for e in ((1, 0, 0), (0, 1, 0), (0, 0, 1))])
            for b in range(len(mdl.names))]
    out = []
    for n, (xx, yy, zz, xy, yz, zx) in enumerate(fields.s):
        r = turn[owner[n]]
        s = r @ np.array([[xx, xy, zx], [xy, yy, yz], [zx, yz, zz]]) @ r.T
        out.append((s[0, 0], s[1, 1], s[2, 2], s[0, 1], s[1, 2], s[2, 0]))
    return dataclasses.replace(fields, s=out)


def _as_built(out, mdl, setup):
    """Under a pose, where the answer's own places are on the bodies as built."""
    if mdl.placing.values is None:
        return
    owner = setup.node_bodies()
    mesh = setup.mesh

    def back(p):
        n = min(range(len(mesh.nodes)), key=lambda i: math.dist(mesh.nodes[i], p))
        return {"body": mdl.names[owner[n]], "at_mm": _pt(mdl.placing.as_built(owner[n], p))}

    away = out.get("peak_away_from_constraints")
    out["as_built_places"] = {
        "max_von_mises": back(out["max_von_mises_at_mm"]),
        "max_displacement": back(out["max_displacement_at_mm"]),
        "peak_away_from_constraints": back(away["at_mm"]) if away else None}


def _infill_answer(out, setup, fields, fill, yld, h, last):
    """The wall's and the core's stresses apart, each against its own strength."""
    depth, mixed = last
    wall = fill["wall_mm"]
    vm = [fem.von_mises(s) for s in fields.s]
    # A node's stress is averaged over the elements around it, so at the wall's inner
    # edge the stiff wall's stress is read into the soft core (10.9 MPa against about
    # 0.4 in the test's sandwich beam): the core is read one mesh size inside it.
    core = [i for i, d in enumerate(depth) if d > wall + h]
    shell = [i for i, d in enumerate(depth) if d <= wall]
    sec = {"percent": fill["percent"], "wall_mm": wall, "pattern": fill["pattern"],
           "E_core_gpa": {"value": _r(fill["E_core"][0]), "source": fill["E_core"][2]},
           "elements_mixed": round(mixed, 3), "mesh_over_wall": round(h / wall, 2),
           "core_read": (f"the core's stress is read at nodes deeper than the wall plus one "
                         f"mesh size ({wall + h:.3g} mm): nearer, a node's stress averages the "
                         f"wall's into it")}
    if shell:
        i = max(shell, key=lambda k: vm[k])
        sec["wall_peak_mpa"] = _r(vm[i], 2)
        sec["wall_peak_at"] = _pt(setup.mesh.nodes[i])
    if core:
        i = max(core, key=lambda k: vm[k])
        sec["core_peak_mpa"] = _r(vm[i], 2)
        sec["core_peak_at"] = _pt(setup.mesh.nodes[i])
        if fill["strength"] is not None and vm[i] > 0:
            sec["core_strength_mpa"] = {"value": _r(fill["strength"][0], 3),
                                        "source": fill["strength"][2]}
            sec["core_safety_factor"] = _r(fill["strength"][0] / vm[i], 3)
        else:
            sec["core_safety_factor"] = "NOT MEASURED: no strength for the infill (give "\
                                        "`infill.yield_mpa`, or the solid's `yield_mpa`)"
    else:
        sec["core_peak_mpa"] = None
        sec["core_note"] = (f"no node of the mesh is deeper than {wall + h:.3g} mm (the wall plus "
                            f"one mesh size): the core is too thin to read at this mesh, so "
                            f"its stress is NOT MEASURED (give a smaller `mesh_mm`)")
    out["infill"] = sec
    out["assumptions"] += fill["assumptions"]
    out["assumptions"] = [a.replace("its infill is ignored, unless `print_frame` or `infill` says so",
                                    "its infill is modelled as said below") for a in out["assumptions"]]
    if h > wall / 2:
        out["warnings"].append(
            f"the mesh ({h:.3g} mm) is coarser than half the wall ({wall:g} mm): an element across "
            f"the wall takes a mixed modulus ({100 * mixed:.0f} % of elements are mixed), "
            f"which reads the part a little stiff; give `mesh_mm` under {wall / 2:g} to resolve it")
    if fill["estimates"]:
        out["estimates"] = list(out.get("estimates", [])) + fill["estimates"]
    said = (f"; {fill['percent']:g} % infill inside a {wall:g} mm wall: wall peak "
            f"{sec.get('wall_peak_mpa')} MPa, core peak {sec.get('core_peak_mpa')} MPa")
    if isinstance(sec.get("core_safety_factor"), float):
        said += f", core safety factor {sec['core_safety_factor']:.3g}"
    if fill["estimates"]:
        said += f" (the infill's {', '.join(n.split('.')[1] for n in fill['estimates'])} " \
                f"ESTIMATED by Gibson-Ashby)"
    out["summary"] += said


def _more_estimates(out, mdl, mats, own, frame):
    """Name, beside the top-level figures, each body's own figure and each print-frame
    figure that is the caller's own estimate (information only)."""
    more = {}
    if mdl.several:
        for name, m, d in zip(mdl.names, mats, own or [None] * len(mdl.names)):
            if m is not mats[0] or d is not None:
                more[f"materials[{name}].E_gpa"] = m["E"]
                more[f"materials[{name}].poisson"] = m["nu"]
                more[f"materials[{name}].density_g_cm3"] = d
    if frame is not None:
        more["print_frame.E_across_gpa"] = frame["E_across"]
        more["print_frame.interlayer_mpa"] = frame["interlayer"]
    names, said = estimate_words(more)
    names = [n for n in names if n not in out["estimates"]]
    if names:
        out["estimates"] += names
        out["assumptions"].append(said)
        out["summary"] += f"; the caller's own estimate also of {', '.join(names)}"


def _stated_density(value, src):
    if value is None:
        return None
    from .stress_inputs import stated
    return stated(value, src, "density_g_cm3", "g/cm3")


#: What one body's entry in `materials` may state.
BODY_MATERIAL_KEYS = ("E_gpa", "E_source", "poisson", "poisson_source", "density_g_cm3",
                      "density_source", "source")


def body_materials(mdl, materials, mat):
    """(the material of each body, the density stated for each body or None): `materials`
    is {body: {E_gpa, E_source, poisson, poisson_source, density_g_cm3, density_source,
    source}}, each number with its source as at the top level; a body it does not name
    takes the top-level material."""
    mats = [mat] * len(mdl.names)
    dens = [None] * len(mdl.names)
    if materials in (None, {}):
        return mats, dens
    if not isinstance(materials, dict):
        raise NotMeasured("`materials` is {body: {E_gpa, E_source, poisson, poisson_source, "
                          "density_g_cm3, density_source}}")
    from .stress_inputs import parse_material, stated
    for name, spec in materials.items():
        if name not in mdl.names:
            raise NotMeasured(f"`materials` names {name!r}, which is not one of the analysed "
                              f"bodies {mdl.names}")
        if not isinstance(spec, dict):
            raise NotMeasured(f"materials[{name!r}] is {{E_gpa, E_source, poisson, ...}}")
        extra = set(spec) - set(BODY_MATERIAL_KEYS)
        if extra:
            raise NotMeasured(f"materials[{name!r}] has no field {sorted(extra)[0]!r}; its "
                              f"fields are {', '.join(BODY_MATERIAL_KEYS)}")
        try:
            got, _, _ = parse_material(spec.get("E_gpa"), spec.get("E_source"),
                                       spec.get("poisson"), spec.get("poisson_source"), None,
                                       None, spec.get("source"), None, None, False, None)
        except NotMeasured as exc:
            reasons = exc.args[0] if isinstance(exc.args[0], list) else [exc.args[0]]
            raise NotMeasured([f"materials[{name!r}]: {r}" for r in reasons]) from None
        b = mdl.names.index(name)
        mats[b] = got
        if spec.get("density_g_cm3") is not None:
            d = stated(spec["density_g_cm3"], spec.get("density_source") or spec.get("source"),
                       f"materials[{name!r}].density_g_cm3", "g/cm3")
            dens[b] = d
    return mats, dens


def _materials(mdl, mats, densities, frame):
    """The material per body (one list) for the solver, in its units."""
    if isinstance(mats, dict):
        mats = [mats] * len(mdl.names)
    out = []
    for b in range(len(mdl.names)):
        mat = mats[b]
        E = mat["E"][0] * 1000.0
        nu = mat["nu"][0]
        rho = None if not densities or densities[b] is None else densities[b] * 1e-9
        if frame is not None:
            out.append(fem.Material(E, nu, rho, ortho=frame["constants"],
                                    axes=tuple(mdl.placing.turned(b, a) for a in frame["axes"])))
        else:
            out.append(fem.Material(E, nu, rho))
    return out


# ── a printed part: stiffer and stronger along its layers than across them ──

def parse_print_frame(frame, mat, source):
    """The orthotropic constants of a printed body from `print_frame`:
    {build_axis: "z" | [x, y, z], E_across_gpa, E_across_source, interlayer_mpa,
    interlayer_source, G_across_gpa?, G_across_source?}. `E_gpa` is the modulus ALONG
    the layers, `yield_mpa` the strength along them. Each number is used with its source
    shown, as E is; a missing one is NOT MEASURED naming it, an interlayer strength
    missing costs only the across-layer safety factor."""
    from .stress_inputs import stated
    if not isinstance(frame, dict):
        raise NotMeasured("`print_frame` is {build_axis, E_across_gpa, E_across_source, "
                          "interlayer_mpa, interlayer_source}")
    allowed = {"build_axis", "E_across_gpa", "E_across_source", "interlayer_mpa",
               "interlayer_source", "G_across_gpa", "G_across_source"}
    extra = set(frame) - allowed
    if extra:
        raise NotMeasured(f"`print_frame` has no field {sorted(extra)[0]!r}; its fields are "
                          f"{', '.join(sorted(allowed))}")
    axis = frame.get("build_axis", "z")
    if isinstance(axis, str):
        word = axis.strip().lower().lstrip("+")
        sign = -1.0 if word.startswith("-") else 1.0
        word = word.lstrip("-")
        if word not in ("x", "y", "z"):
            raise NotMeasured("`print_frame.build_axis` is x, y or z (the direction the layers "
                              "stack in) or a vector")
        d = [0.0, 0.0, 0.0]
        d["xyz".index(word)] = sign
    else:
        try:
            d = list(structural.point(axis, "print_frame.build_axis"))
        except ValueError as exc:
            raise NotMeasured(str(exc)) from None
    length = math.sqrt(sum(c * c for c in d))
    if length == 0:
        raise NotMeasured("`print_frame.build_axis` has no length")
    d = [c / length for c in d]
    src = frame.get("E_across_source") or source
    across = stated(frame.get("E_across_gpa"), src, "print_frame.E_across_gpa", "GPa")
    nu = mat["nu"][0]
    E1 = mat["E"][0] * 1000.0
    E3 = across[0] * 1000.0
    assumptions = [
        f"orthotropic print: {mat['E'][0]:g} GPa along the layers (both in-plane directions "
        f"alike), {across[0]:g} GPa across them along the build axis {_pt(d)}",
        f"Poisson's ratio {nu:g} in every plane (nu12 = nu13 = nu23; the minor ratios follow "
        f"from symmetry)"]
    G_said = None
    if frame.get("G_across_gpa") is not None:
        G = stated(frame.get("G_across_gpa"), frame.get("G_across_source") or source,
                   "print_frame.G_across_gpa", "GPa")
        G13 = G[0] * 1000.0
        G_said = {"value": G[0], "source": G[2]}
    else:
        G13 = E3 / (2.0 * (1.0 + nu))
        assumptions.append(
            f"the shear modulus across the layers is calculated, E_across / 2(1 + nu) = "
            f"{G13 / 1000:.4g} GPa (an isotropic relation the layers need not follow; give "
            f"`G_across_gpa` with a source to use a measured one)")
    G12 = E1 / (2.0 * (1.0 + nu))
    if nu * nu * E1 / E3 >= 1.0 or nu >= 1.0:
        raise NotMeasured("these moduli and this Poisson's ratio make no stable material "
                          "(nu13^2 E1/E3 must stay below 1)")
    # the orientation: direction 1 any line in the layer, 2 = 3 x 1 in it, 3 = build axis
    ref = (1.0, 0.0, 0.0) if abs(d[0]) < 0.9 else (0.0, 1.0, 0.0)
    a = fem.cross(ref, d)
    la = fem.norm(a)
    a = (a[0] / la, a[1] / la, a[2] / la)
    b = fem.cross(d, a)
    strength = None
    if frame.get("interlayer_mpa") is not None:
        strength = stated(frame.get("interlayer_mpa"),
                          frame.get("interlayer_source") or source,
                          "print_frame.interlayer_mpa", "MPa")
    return {"axes": (a, b), "build": tuple(d),
            "constants": (E1, E1, E3, nu, nu, nu, G12, G13, G13),
            "E_across": across, "G_across": G_said, "interlayer": strength,
            "assumptions": assumptions}


def layer_stresses(s, d):
    """(normal stress across the layers, shear on the layer plane, von Mises of the
    stress within the layers) of one stress (sxx syy szz sxy syz szx) for build
    direction d. The normal across is n.S.n (positive pulls layers apart); the shear
    is the in-plane part of the traction on the layer plane; the in-layer stress is
    the stress with every component touching n removed (P S P, P = I - n n)."""
    sxx, syy, szz, sxy, syz, szx = s
    S = ((sxx, sxy, szx), (sxy, syy, syz), (szx, syz, szz))
    t = [sum(S[i][j] * d[j] for j in range(3)) for i in range(3)]
    snn = sum(t[i] * d[i] for i in range(3))
    shear = math.sqrt(max(0.0, sum(t[i] * t[i] for i in range(3)) - snn * snn))
    P = [[(1.0 if i == j else 0.0) - d[i] * d[j] for j in range(3)] for i in range(3)]
    PS = [[sum(P[i][k] * S[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    Q = [[sum(PS[i][k] * P[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    in_layer = fem.von_mises((Q[0][0], Q[1][1], Q[2][2], Q[0][1], Q[1][2], Q[2][0]))
    return snn, shear, in_layer


def _print_answer(out, mdl, setup, fields, frame, constrained, away, yld):
    d = frame["build"]
    rows = [layer_stresses(s, d) for s in fields.s]
    pull = [max(0.0, r[0]) for r in rows]
    shear = [r[1] for r in rows]
    along = [r[2] for r in rows]
    mesh = setup.mesh

    def spot(values):
        top = max(range(len(values)), key=values.__getitem__)
        far = _far_peak(mdl, mesh, values, constrained, away)
        return {"peak_mpa": _r(values[top], 3), "at_mm": _pt(mesh.nodes[top]),
                "away_from_constraints_mpa": None if far is None else _r(values[far], 3),
                "away_at_mm": None if far is None else _pt(mesh.nodes[far])}

    across = {"tension_across_layers": spot(pull), "shear_on_layers": spot(shear),
              "judged_against": None}
    strength = frame["interlayer"]
    a_val = across["tension_across_layers"]["away_from_constraints_mpa"]
    p_val = across["tension_across_layers"]["peak_mpa"]
    if strength is None:
        across["safety_factor_note"] = ("NOT MEASURED: no `interlayer_mpa` was given, so the "
                                        "layers' bond is not judged")
    else:
        across["judged_against"] = {"interlayer_mpa": strength[0], "source": strength[2],
                                    "guessed": strength[1] == "guess"}
        across["safety_factor"] = _r(strength[0] / p_val, 3) if p_val > 0 else None
        if a_val:
            across["safety_factor_away_from_constraints"] = _r(strength[0] / a_val, 3)
    along_out = spot(along)
    along_out["judged_against"] = None
    if yld is not None:
        along_out["judged_against"] = {"yield_mpa": yld[0], "source": yld[2],
                                       "guessed": yld[1] == "guess"}
        if along_out["peak_mpa"] > 0:
            along_out["safety_factor"] = _r(yld[0] / along_out["peak_mpa"], 3)
        if along_out["away_from_constraints_mpa"]:
            along_out["safety_factor_away_from_constraints"] = _r(
                yld[0] / along_out["away_from_constraints_mpa"], 3)
    else:
        along_out["safety_factor_note"] = ("NOT MEASURED: no `yield_mpa` was given for the "
                                           "strength along the layers")
    out["print"] = {"build_axis": _pt(d), "across_layers": across, "along_layers": along_out,
                    "E_across_gpa": {"value": frame["E_across"][0],
                                     "source": frame["E_across"][2]},
                    "G_across_gpa": frame["G_across"]}
    out["assumptions"] = [a for a in out["assumptions"] if not a.startswith("linear elastic")]
    out["assumptions"].insert(0, "linear elastic and small displacement; the solid is fully "
                                 "dense (infill is ignored)")
    out["assumptions"] += frame["assumptions"]
    out["assumptions"].append(
        "the tension across the layers is judged against the interlayer strength, the stress "
        "within the layers (von Mises of its in-plane part) against `yield_mpa`; the shear on "
        "the layers is reported and judged against nothing")
    text = (f"; across the layers {p_val:.2f} MPa tension at the peak"
            + (f", {a_val:.2f} away from constraints" if a_val is not None else "")
            + (f" (interlayer strength {strength[0]:g} MPa: safety factor "
               f"{across.get('safety_factor_away_from_constraints') or across.get('safety_factor')})"
               if across["judged_against"] else " (not judged: no interlayer strength given)")
            + f"; within the layers {along_out['peak_mpa']:.2f} MPa")
    out["summary"] += text


def _answer(mdl, setup, fields, h, mesh_said, away, constrained, mat, yld, density, probes,
            soft=None):
    mesh = setup.mesh
    vm, disp, top, big, d_top, away_node = _measures(mdl, mesh, fields, constrained, h, away)
    peak = vm[top]
    at_constraint = d_top <= CONSTRAINT_BAND * h
    reaction = fields.reaction
    applied = setup.applied
    applied_n = math.sqrt(sum(a * a for a in applied))
    unbalance = math.sqrt(sum((reaction[k] + applied[k]) ** 2 for k in range(3)))
    warnings = []
    if at_constraint:
        warnings.append(
            f"the peak von Mises stress ({peak:.1f} MPa) sits {d_top:.2f} mm from a fixed or "
            f"loaded face: stress at a constraint's edge depends on the mesh (a singularity) "
            f"and is NOT a yield prediction. `peak_away_from_constraints` is the figure to "
            f"judge")
    warnings.append("mesh not converged unless `converge` ran: a stress read from one mesh can "
                    "move with the next; run with converge=true to see by how much")
    if applied_n > 0 and unbalance > 0.01 * applied_n:
        warnings.append(f"the reaction does not equal the load (off by {unbalance:.4g} N of "
                        f"{applied_n:.4g} N): the setup is not what was meant, do not trust "
                        f"the numbers")
    out = {
        "measured": True, "status": "MEASURED", "body": mdl.names[0],
        "max_von_mises_mpa": _r(peak, 3), "max_von_mises_at_mm": _pt(mesh.nodes[top]),
        "max_von_mises_face": _face_words(mdl, mesh.nodes[top]),
        "peak_at_constraint": at_constraint,
        "peak_distance_to_constraint_mm": None if d_top == float("inf") else _r(d_top, 3),
        "max_displacement_mm": _r(disp[big], 6), "max_displacement_at_mm": _pt(mesh.nodes[big]),
        "reaction_n": [_r(x, 4) for x in reaction],
        "applied_n": [_r(x, 4) for x in applied],
        "reaction_minus_applied_n": _r(unbalance, 6),
        "mesh": {"size_mm": _r(h, 4), "size_was": mesh_said, "nodes": len(mesh.nodes),
                 "elements": len(mesh.tets), "order": 2, "mesher": "gmsh", "solver": "ccx",
                 "mesh_seconds": _r(mesh.seconds, 2), "solve_seconds": _r(fields.seconds, 2)},
        "loaded_area_mm2": [_r(a, 3) for a in setup.areas],
        "inputs": {"E_gpa": {"value": mat["E"][0], "source": mat["E"][2]},
                   "poisson": {"value": mat["nu"][0], "source": mat["nu"][2]}},
        "warnings": warnings, "assumptions": list(ASSUMPTIONS),
        "poisson_guessed": mat["nu"][1] == "guess",
    }
    if mdl.several:
        _bonded_words(out, mdl, setup, fields, vm)
    if setup.held_nodes:
        out["assumptions"].append("a `supports` face holds only the directions it names; the "
                                  "others move freely (a roller or a pin, not a clamp)")
    if density is not None:
        out["inputs"]["density_g_cm3"] = {"value": density[0], "source": density[2]}
        out["assumptions"].append("gravity acts along -Z (Z is up); g = 9.80665 m/s2")
    if away_node is not None:
        out["peak_away_from_constraints"] = {
            "von_mises_mpa": _r(vm[away_node], 3), "at_mm": _pt(mesh.nodes[away_node]),
            "min_distance_mm": _r(away, 3),
            "distance_was": "one depth of the body, or the `away_mm` given"}
    else:
        out["peak_away_from_constraints"] = None
        warnings.append(f"no node lies {away:g} mm or more from the constrained faces (the "
                        f"body is small against the mesh): there is no stress away from them")
    if yld is not None:
        value, tag, text = yld
        own = [v / share for v, share in zip(vm, soft)] if soft else vm
        weak, weak_away = max(own), away_node
        if soft:
            weak_away = _far_peak(mdl, mesh, own, constrained, away)
            spot = own.index(weak)
            out["weakest_when_hot"] = {"at_mm": _pt(mesh.nodes[spot]), "von_mises_mpa": _r(vm[spot], 3),
                                       "yield_there_mpa": _r(value * soft[spot], 3)}
        out["inputs"]["yield_mpa"] = {"value": value, "source": text}
        out["safety_factor"] = _r(value / weak, 3) if weak > 0 else None
        if weak_away is not None and own[weak_away] > 0:
            out["safety_factor_away_from_constraints"] = _r(value / own[weak_away], 3)
    else:
        out["safety_factor"] = None
        out["safety_factor_note"] = ("NOT MEASURED: no `yield_mpa` was given, so there is no "
                                     "safety factor")
    # The source of each figure is information (SOURCES_INFORM.md): the caller's own
    # estimates are named, and nothing above was withheld for them.
    figures = {"E_gpa": mat["E"], "poisson": mat["nu"], "yield_mpa": yld,
               "density_g_cm3": density if density is not None and density[1] != "kernel"
               else None}
    estimates, said = estimate_words(figures)
    out["estimates"] = estimates
    out["E_guessed"] = "E_gpa" in estimates
    out["yield_guessed"] = "yield_mpa" in estimates
    out["density_guessed"] = "density_g_cm3" in estimates
    out["guessed"] = out["yield_guessed"]
    if said:
        out["assumptions"].append(said)
    if probes:
        out["probes"] = (_probes(mesh, fields, vm, probes, h)
                         if mdl.placing.values is None and len(mdl.joints.groups) < 2
                         else _posed_probes(mesh, fields, vm, probes, h, mdl))
    first = (f"max von Mises {peak:.2f} MPa at {out['max_von_mises_at_mm']}"
             + (" (at a constraint: mesh-dependent, not a yield prediction)" if at_constraint else "")
             + (f"; away from constraints {vm[away_node]:.2f} MPa" if away_node is not None else "")
             + f"; max displacement {disp[big]:.4g} mm; reaction {[round(x, 3) for x in reaction]} N "
             f"against {[round(x, 3) for x in applied]} N applied; {len(mesh.tets)} tetrahedra "
             f"of {h:g} mm")
    if out.get("safety_factor") is not None:
        first += (f"; safety factor {out['safety_factor']:.2f} "
                  + ("where it is weakest when hot" if soft else "on the peak"))
        if "safety_factor_away_from_constraints" in out:
            first += f", {out['safety_factor_away_from_constraints']:.2f} away from constraints"
    if estimates:
        first += f"; resting on the caller's own estimate of {', '.join(estimates)}"
    out["summary"] = first
    return out


def _bonded_words(out, mdl, setup, fields, vm):
    """What a bonded analysis says about each body: its peak, and that the bodies are
    joined exactly where they touch."""
    mesh = setup.mesh
    per: dict = {}
    for e, tet in enumerate(mesh.tets):
        b = mdl.region_body[mesh.regions[e]]
        per.setdefault(b, set()).update(tet)
    rows = []
    for b, name in enumerate(mdl.names):
        nodes = per.get(b, set())
        if not nodes:
            rows.append({"body": name, "meshed": False})
            continue
        top = max(nodes, key=vm.__getitem__)
        rows.append({"body": name, "meshed": True, "max_von_mises_mpa": _r(vm[top], 3),
                     "at_mm": _pt(mesh.nodes[top])})
    out["bodies"] = rows
    out["assumptions"].append(
        "the bodies are BONDED where they touch (meshed through with shared nodes, as one "
        "glued or fused piece): no sliding, no separation, no contact"
        + ("; not across the joints modelled as joints" if mdl.joints.modelled else "")
        + ("; not across the contacts stated in `contact`" if mdl.contacts else ""))
    for a, b, v in mdl.overlaps:
        if mdl.joints.pairs_apart(mdl.names.index(a), mdl.names.index(b)):
            out["warnings"].append(f"{a} and {b} overlap by {v:.4g} mm3 across a "
                                   f"{'contact' if mdl.contacts else 'modelled joint'}: "
                                   f"each is meshed whole")
            continue
        out["warnings"].append(f"{a} and {b} overlap by {v:.4g} mm3: the overlap is meshed "
                               f"once, as {a}'s material")


def probe_nodes(mesh, probes, among=None):
    """[(label, the point asked, the nearest node, how far it is)] of `probes`; *among* the
    nodes each may read (one list a probe), else all."""
    if not isinstance(probes, list):
        raise NotMeasured("`probes` is a list of {point: [x, y, z], label}")
    rows = []
    for n, probe in enumerate(probes):
        if isinstance(probe, (list, tuple)):
            probe = {"point": probe}
        if not isinstance(probe, dict) or "point" not in probe:
            raise NotMeasured(f"probes[{n}] needs a `point` [x, y, z]")
        try:
            p = structural.point(probe["point"], f"probes[{n}].point")
        except ValueError as exc:
            raise NotMeasured(str(exc)) from None
        node = min(among[n] if among else range(len(mesh.nodes)), key=lambda i: (
            (mesh.nodes[i][0] - p[0]) ** 2 + (mesh.nodes[i][1] - p[1]) ** 2
            + (mesh.nodes[i][2] - p[2]) ** 2))
        rows.append((probe.get("label"), p, node, math.dist(mesh.nodes[node], p)))
    return rows


def _probes(mesh, fields, vm, probes, h, among=None):
    rows = []
    for label, p, node, d in probe_nodes(mesh, probes, among):
        s = fields.s[node]
        rows.append({"label": label, "point_mm": _pt(p),
                     "node_mm": _pt(mesh.nodes[node]), "node_distance_mm": _r(d, 4),
                     "von_mises_mpa": _r(vm[node], 4),
                     "s_xx_mpa": _r(s[0], 4), "s_yy_mpa": _r(s[1], 4), "s_zz_mpa": _r(s[2], 4),
                     "s_xy_mpa": _r(s[3], 4), "s_yz_mpa": _r(s[4], 4), "s_zx_mpa": _r(s[5], 4),
                     "displacement_mm": [_r(x, 6) for x in fields.u[node]],
                     "reads_the_nearest_node": True,
                     "near": d <= h})
    return rows


def _posed_probes(mesh, fields, vm, probes, h, mdl):
    """Under a pose a probe's point is on the body AS BUILT (the one it is in or nearest)
    and goes with it. It reads that body's own nodes: across a modelled joint another body
    has nodes in the same place, with stresses of its own."""
    place, asked, there = mdl.placing, probe_nodes(mesh, probes), []
    for label, p, _, _ in asked:
        b = place.nearest_body(p)
        there.append((b, {"point": list(place.carried(b, p)), "label": label}))
    own = {b: set() for b, _ in there}
    for e, tet in enumerate(mesh.tets):
        b = mdl.region_body[mesh.regions[e]] if mdl.several else 0
        if b in own:
            own[b].update(tet)
    rows = _probes(mesh, fields, vm, [q for _, q in there], h,
                   [sorted(own[b]) or range(len(mesh.nodes)) for b, _ in there])
    for row, (_, p, _, _), (b, _) in zip(rows, asked, there):
        row.update(as_built_mm=_pt(p), body=mdl.names[b])
    return rows


def _converge(mdl, first, h, fixed_ids, held, load_specs, materials, densities, gravity,
              constrained, away, deadline, heat=None):
    """Solve again at half the size and say how far each answer moved."""
    h2 = h / 2.0
    if estimate(mdl.volume, h2) > MAX_ELEMENTS:
        return {"ran": False, "summary": (f"mesh not converged: the half-size mesh ({h2:g} mm) "
                                          f"would be too large to solve in time, so it was "
                                          f"not run")}
    try:
        setup, fields = _solve_case(mdl, h2, fixed_ids, held, load_specs, materials, densities,
                                    gravity, deadline, heat)
        vm, disp, top, big, d_top, away_node = _measures(
            mdl, setup.mesh, fields, constrained, h2, max(away, CONSTRAINT_BAND * h2))
    except (fem.Unavailable, NotMeasured) as exc:
        return {"ran": False, "summary": f"mesh not converged: the half-size mesh could not "
                                         f"be solved ({exc})"}
    d1, d2 = first["max_displacement_mm"], disp[big]
    p1, p2 = first["max_von_mises_mpa"], vm[top]
    a1 = (first.get("peak_away_from_constraints") or {}).get("von_mises_mpa")
    a2 = vm[away_node] if away_node is not None else None

    def change(a, b):
        return None if a in (None, 0) or b is None else (b - a) / a

    row = {"ran": True, "mesh_mm": [_r(h, 4), _r(h2, 4)], "elements": [first["mesh"]["elements"],
                                                                        len(setup.mesh.tets)],
           "max_displacement_mm": [d1, _r(d2, 6)], "max_displacement_change": change(d1, d2),
           "max_von_mises_mpa": [p1, _r(p2, 3)], "max_von_mises_change": change(p1, p2),
           "peak_away_mpa": [a1, None if a2 is None else _r(a2, 3)],
           "peak_away_change": change(a1, a2)}
    row["displacement_converged"] = (row["max_displacement_change"] is not None
                                     and abs(row["max_displacement_change"]) < CONVERGED_FRACTION)
    # a peak at a constraint's edge is a singularity: it has no converged value to
    # approach, whatever one halving happened to show
    row["peak_converged"] = (row["max_von_mises_change"] is not None
                             and abs(row["max_von_mises_change"]) < CONVERGED_FRACTION
                             and not first["peak_at_constraint"])
    row["peak_away_converged"] = (row["peak_away_change"] is not None
                                  and abs(row["peak_away_change"]) < CONVERGED_FRACTION)
    pct = lambda c: "n/a" if c is None else f"{100 * c:+.1f}%"  # noqa: E731
    row["summary"] = (
        f"convergence ({h:g} to {h2:g} mm): displacement {pct(row['max_displacement_change'])}, "
        f"peak von Mises {pct(row['max_von_mises_change'])}"
        + (" (a peak at a constraint is a singularity and is expected to keep growing)"
           if first["peak_at_constraint"] else "")
        + f", peak away from constraints {pct(row['peak_away_change'])}")
    return row
