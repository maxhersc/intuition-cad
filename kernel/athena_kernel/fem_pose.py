"""POSE and JOINTS for `stress`, `modal` and `buckling` (docs/sim/fem-joints.md): where the
analysed bodies are at a pose, and which joints between them are modelled as joints.

WHAT FRAME EACH THING IS IN. The machine is posed first (`mechanics.Scene`: copies, never
the design), and the solve is in WORLD axes in that pose: the directions of loads,
supports and gravity, and every position in the answer. What names a place ON a body is
read on the body AS BUILT and goes with it: face selectors (`faces(at="min x")` is the
face at min x as built, whatever the pose; a placement does not renumber faces), probe
points and `print_frame.build_axis`. A position in the answer is given as built too.

A JOINT RECORD BETWEEN TWO ANALYSED BODIES. Bodies that touch are bonded, so a hinge whose
halves touch is welded, and a welded machine reads stiffer and buckles later than it does.
`joints` {name: "free" | "held" | "welded" | {as, faces, stiffness...}} says otherwise: the
bodies of its two parts are then not bonded to each other, and the joint's own equations
(`fem_joints.py`) carry what the joint carries. A joint nobody described stays as it always
was, bonded where the bodies touch, AND THE SUMMARY SAYS SO.

THE FACES THAT CARRY A JOINT are the caller's, or read off the exact solids: for one that
turns, a shaft and a bore on its axis that stand in each other (only the stretch where they
do), else each side's own bore; for one that slides, the pairs of faces along the axis that
face each other within `NEAR_MM`. The answer lists them.
"""
import math

import FreeCAD as App

from . import assembly, fem, fem_joints, model
from .model import KernelError
from .stress_inputs import NotMeasured

V = App.Vector

#: A cylinder is on a joint's axis within this (mm off it, and the sine of the angle).
AXIS_MM, AXIS_SIN = 0.05, 2e-3
#: Two faces along a slider's axis carry it when they are this near.
NEAR_MM = 1.0
#: A shaft this much larger than its bore (a fraction of the radius) is still in it.
PRESS = 0.05
#: Bodies this near share a face or a point (as the general fuse joins them).
TOUCH_MM = 1e-5
#: A pose must close a joint that closes a loop within this.
CLOSED_MM, CLOSED_RAD = 0.02, 1e-3
#: A joint that turned more than this (0.1 rad) under the load is said to have.
FAR_DEG = 5.73


def refuse(sentence):
    """A request that cannot be meant (a joint that is not there, a pose past its limits):
    refused in words by the door, unlike everything that is only NOT MEASURED."""
    exc = KernelError(sentence)
    exc.refusal = True
    return exc


class Placing:
    """The analysed bodies as built and where the analysis has them."""

    def __init__(self, names, objs, pose):
        self.values = None
        self.meta = model.meta()
        self.part = []
        for o in objs:
            parent = model.part_of(o)
            self.part.append(None if parent is None else parent.Label)
        if pose is None:
            self.shapes = [model.shape_of(o) for o in objs]
            self.built = self.shapes
            self.moves = [None] * len(names)
            return
        from . import mechanics
        try:
            scene = mechanics.Scene()
            rest = scene.at({}, limits=False).shapes()
            self.built = [rest[n].copy() for n in names]
            at = scene.at(pose)
        except KernelError as exc:
            exc.refusal = True
            raise
        there = at.shapes()
        self.shapes = [there[n].copy() for n in names]
        self.moves = [None if p is None else at.motions[p] for p in self.part]
        self.values = {k: round(v, 6) + 0.0 for k, v in at.wanted.items()}

    def motion_of(self, part):
        """How *part* moves from as built to where it is analysed."""
        values = self.values if self.values is not None else {
            j["name"]: j.get("value") or 0.0 for j in self.meta["joints"]}
        return assembly.pose_state(values)[1][part]

    def turned(self, b, axis):
        """A direction of body *b* as built (a print's build axis), where the pose has it."""
        if self.moves[b] is None:
            return tuple(axis)
        return tuple(self.moves[b].Rotation.multVec(V(*axis)))

    def unturned(self, b, axis):
        """A direction in the world at the pose, on body *b* as built."""
        if self.moves[b] is None:
            return tuple(axis)
        return tuple(self.moves[b].Rotation.inverted().multVec(V(*axis)))

    def layer_axes(self, b, frame):
        """A print frame's two axes, where the pose has body *b*."""
        return tuple(self.turned(b, a) for a in frame["axes"])

    def carried(self, b, p):
        """A point of body *b* as built, where the pose has it."""
        return tuple(p) if self.moves[b] is None else tuple(self.moves[b].multVec(V(*p)))

    def as_built(self, b, p):
        return tuple(p) if self.moves[b] is None else \
            tuple(self.moves[b].inverse().multVec(V(*p)))

    def nearest_body(self, p):
        """The body a point given as built belongs to: the one it is in or nearest."""
        import Part
        # a distance is to a solid's surface, from inside it too: being in one comes first
        for b, shape in enumerate(self.built):
            if any(s.isInside(V(*p), 1e-6, False) for s in shape.Solids):
                return b
        spot = Part.Vertex(V(*p))
        return min(range(len(self.built)), key=lambda b: self.built[b].distToShape(spot)[0])


# ── the faces that carry a joint ────────────────────────────────────────────

class _Round:
    """A cylindrical face about a joint's axis: a shaft or a bore, and its stretch."""

    def __init__(self, ref, face, origin, axis):
        self.ref, self.radius = ref, face.Surface.Radius
        u0, u1, v0, v1 = face.ParameterRange
        p = face.valueAt((u0 + u1) / 2, (v0 + v1) / 2)
        out = p - face.Surface.Center
        self.shaft = out.dot(V(*model.outward(face))) > 0
        self.lo, self.hi = _stretch(face, origin, axis)


def _stretch(face, origin, axis):
    along = [(p - origin).dot(axis) for p in face.tessellate(0.1)[0]]
    return min(along), max(along)


def _parallel(a, b):
    return a.cross(b).Length <= AXIS_SIN * a.Length * b.Length


def _rounds(mdl, bodies, origin, axis):
    out = []
    for b in bodies:
        for i, face in enumerate(mdl.shapes[b].Faces):
            s = face.Surface
            if type(s).__name__ != "Cylinder" or not _parallel(s.Axis, axis):
                continue
            if (s.Center - origin).cross(axis).Length <= AXIS_MM:
                out.append(_Round((b, i), face, origin, axis))
    return out


def _mated(one, two):
    """[(face of *one*, face of *two*, lo, hi)]: shafts standing in bores, each stretch
    with the tightest pair there is over it."""
    pairs = []
    for a in one:
        for b in two:
            if a.shaft == b.shaft:
                continue
            shaft, bore = (a, b) if a.shaft else (b, a)
            lo, hi = max(a.lo, b.lo), min(a.hi, b.hi)
            if hi - lo > 1e-3 and shaft.radius <= bore.radius * (1 + PRESS):
                pairs.append((abs(bore.radius - shaft.radius), a, b, lo, hi))
    kept = []
    for gap, a, b, lo, hi in pairs:
        if not any(g < gap - 1e-6 and (x is a or y is b) and min(h, hi) - max(m, lo) > 1e-3
                   for g, x, y, m, h in pairs):
            kept.append((a, b, lo, hi))
    return kept


def _turning(mdl, one, two, origin, axis):
    sides = [_rounds(mdl, bodies, origin, axis) for bodies in (one, two)]
    pairs = _mated(*sides)
    if pairs:
        gap = max(abs(a.radius - b.radius) for a, b, _, _ in pairs)
        return [{p[k].ref: [(q[2], q[3]) for q in pairs if q[k] is p[k]] for p in pairs}
                for k in (0, 1)], (None if gap <= NEAR_MM else
                                   f"the shaft is {gap:.4g} mm smaller in radius than its bore: what "
                                   f"fills that gap is not among the faces that carry the joint "
                                   f"and is taken as rigid")
    out = []
    for mine in sides:
        kind = [r for r in mine if not r.shaft] or mine
        least = min((r.radius for r in kind), default=0.0)
        out.append({r.ref: None for r in kind if r.radius <= least + 1e-6})
    return out, ("no shaft of one side stands in a bore of the other among the analysed "
                 "bodies, so the pin between the bores is taken as rigid")


def _swivel(mdl, one, two, origin):
    out = []
    for bodies in (one, two):
        out.append({(b, i): None for b in bodies for i, f in enumerate(mdl.shapes[b].Faces)
                    if type(f.Surface).__name__ == "Sphere"
                    and (f.Surface.Center - origin).Length <= AXIS_MM})
    return out, None


def _sliding(mdl, one, two, origin, axis):
    def along(bodies):
        rows = []
        for b in bodies:
            for i, f in enumerate(mdl.shapes[b].Faces):
                s = f.Surface
                if model.is_planar(f):
                    n = V(*model.outward(f))
                    if abs(n.dot(axis)) <= AXIS_SIN:
                        rows.append(((b, i), f, n, None))
                elif type(s).__name__ == "Cylinder" and _parallel(s.Axis, axis):
                    rows.append(((b, i), f, None, _Round((b, i), f, origin, axis)))
        return rows

    out = [{}, {}]
    for ref_a, fa, na, ra in along(one):
        for ref_b, fb, nb, rb in along(two):
            if (na is None) != (nb is None):
                continue
            if na is not None:
                if na.dot(nb) > -1 + 1e-5:
                    continue
                across = axis.cross(na)
                if not _overlap(fa, fb, across):
                    continue
                gap = (fb.CenterOfMass - fa.CenterOfMass).dot(na)
                if gap < -TOUCH_MM - PRESS * NEAR_MM:
                    continue            # back to back, with material between: not a guide
                gap = abs(gap)
            else:
                if ra.shaft == rb.shaft or \
                        (fa.Surface.Center - fb.Surface.Center).cross(axis).Length > NEAR_MM:
                    continue
                gap = abs(ra.radius - rb.radius)
            lo_a, hi_a = _stretch(fa, origin, axis)
            lo_b, hi_b = _stretch(fb, origin, axis)
            lo, hi = max(lo_a, lo_b), min(hi_a, hi_b)
            if gap > NEAR_MM or hi - lo <= 1e-3:
                continue
            out[0].setdefault(ref_a, []).append((lo, hi))
            out[1].setdefault(ref_b, []).append((lo, hi))
    return out, None


def _overlap(fa, fb, d):
    a, b = ([p.dot(d) for p in f.tessellate(0.1)[0]] for f in (fa, fb))
    return min(max(a), max(b)) - max(min(a), min(b)) > 1e-3


# ── the joints of the analysed bodies ───────────────────────────────────────

class Joint:
    """One joint between analysed bodies that is modelled as what it is."""

    def __init__(self, mdl, record, spec, one, two):
        self.name, self.motion, self.spec = record["name"], record["motion"], spec
        self.bodies = (one, two)
        place = mdl.placing
        moving, still = (place.motion_of(record[k]) for k in ("part_one", "part_two"))
        o, a = V(*record["origin"]), V(*assembly.AXES[record["axis"]])
        self.origin, self.axis = still.multVec(o), still.Rotation.multVec(a)
        self._closed(record, moving, still, o, a)
        try:
            self.state = fem_joints.states(self.motion, spec)
        except ValueError as exc:
            raise NotMeasured(f"joints[{self.name!r}]: {exc}") from None
        self.note = None
        if spec["faces"]:
            self.faces = [{}, {}]
            for ref in mdl.faces(spec["faces"], f"joints[{self.name!r}].faces"):
                if ref[0] not in one + two:
                    raise NotMeasured(f"joints[{self.name!r}].faces names a face of "
                                      f"{mdl.names[ref[0]]!r}, which is on neither side of it")
                self.faces[0 if ref[0] in one else 1][ref] = None
        else:
            self.faces = [{}, {}]
        if not all(self.faces):
            found, note = (
                _turning(mdl, one, two, self.origin, self.axis)
                if self.motion in ("revolute", "cylindrical") else
                _swivel(mdl, one, two, self.origin) if self.motion == "ball" else
                _sliding(mdl, one, two, self.origin, self.axis))
            for k in (0, 1):
                if not self.faces[k]:
                    self.faces[k], self.note = found[k], note
        for k in (0, 1):
            if not self.faces[k]:
                raise NotMeasured(
                    f"the joint {self.name!r} cannot be modelled: "
                    f"{', '.join(mdl.names[b] for b in self.bodies[k])} has no "
                    + {"ball": "spherical face centred on it",
                       "slider": f"face along its axis within {NEAR_MM:g} mm of one of the other "
                                 f"side"}.get(self.motion, "cylindrical face on its axis")
                    + f". Name the faces that carry it on each side: joints {{\"{self.name}\": "
                      f"{{\"as\": \"{spec['as']}\", \"faces\": [\"Body:faces(...)\", ...]}}}}")

    def _closed(self, record, moving, still, o, a):
        """The pose must be one this joint can take: a joint of the tree always is; the one
        that closes a loop is only where the pose closes the loop."""
        d = moving.multVec(o) - still.multVec(o)
        a1, a2 = moving.Rotation.multVec(a), still.Rotation.multVec(a)
        along = d.dot(a2)
        off = (d - a2 * along).Length
        free = fem_joints.FREE[self.motion]
        if 2 not in free:
            off = max(off, abs(along))
        turn = 0.0 if self.motion == "ball" else a1.getAngle(a2)
        if 5 not in free and self.motion != "ball":
            side = V(*fem_joints.frame(tuple(a))[0])
            turn = max(turn, moving.Rotation.multVec(side).getAngle(still.Rotation.multVec(side)))
        if off > CLOSED_MM or turn > CLOSED_RAD:
            raise NotMeasured(
                f"at this pose the joint {self.name!r} does not close: its two sides are "
                f"{off:.3g} mm and {math.degrees(turn):.3g} deg apart. Give the pose of the "
                f"other joints that closes the loop")

    def held_by(self):
        if self.spec["as"] == "free":
            return "free"
        said = [f"{s[0]:g} {u} ({s[2]})" for s, u in ((self.spec["rot"], "N m/rad"),
                                                      (self.spec["lin"], "N/mm")) if s]
        if not said:
            return "held rigidly"
        loose = [w for c, w in ((2, "slide along"), (5, "turn about")) if self.state[c] == "free"]
        return "held by a spring of " + " and ".join(said) + (
            f" and free to {loose[0]} its axis (no stiffness stated for that)" if loose else "")

    def letting_go(self):
        what = {"revolute": "turning about its axis", "slider": "sliding along its axis",
                "cylindrical": "turning about and sliding along its axis",
                "ball": "swivelling"}[self.motion]
        return what

    def tie(self, setup):
        """The joint's `fem_joints.Tie` on a mesh."""
        mesh, picked = setup.mesh, []
        for faces in self.faces:
            mine = []
            for ref, stretches in faces.items():
                tris = setup.triangles([ref])
                if stretches:
                    inside = [t for t in tris if any(
                        lo - 1e-6 <= self._along(mesh, t) <= hi + 1e-6 for lo, hi in stretches)]
                    # a stretch shorter than a triangle: those that cross it, not the face
                    tris = inside or [t for t in tris if any(
                        self._crosses(mesh, t, lo, hi) for lo, hi in stretches)] or tris
                mine += tris
            picked.append(sorted(set(mine)))
        middle, total = V(0, 0, 0), 0.0
        for t in picked[0] + picked[1]:
            a = fem.tri_area(mesh.tris[t], mesh.nodes)
            middle, total = middle + self._centre(mesh, t) * a, total + a
        if total == 0:
            raise NotMeasured(f"the faces that carry the joint {self.name!r} hold no mesh "
                              f"triangle: give a smaller `mesh_mm`")
        middle = middle * (1 / total)
        if self.motion == "ball":
            p = self.origin
        elif self.motion == "slider":
            p = middle
        else:
            p = self.origin + self.axis * (middle - self.origin).dot(self.axis)
        try:
            sides = [fem_joints.side([mesh.tris[t] for t in tris], mesh.nodes, tuple(p))
                     for tris in picked]
        except ValueError as exc:
            raise NotMeasured(f"the faces that carry the joint {self.name!r} hold too few mesh "
                              f"nodes to say how they turn ({exc}): give a smaller `mesh_mm`"
                              ) from None
        return fem_joints.make_tie(self.name, *sides, tuple(p), tuple(self.axis), self.state)

    @staticmethod
    def _centre(mesh, t):
        a, b, c = (V(*mesh.nodes[n]) for n in mesh.tris[t][:3])
        return (a + b + c) * (1 / 3)

    def _crosses(self, mesh, t, lo, hi):
        at = [(V(*mesh.nodes[n]) - self.origin).dot(self.axis) for n in mesh.tris[t][:3]]
        return min(at) <= hi and max(at) >= lo

    def _along(self, mesh, t):
        return (self._centre(mesh, t) - self.origin).dot(self.axis)


class Joints:
    """What becomes of every joint record between the analysed bodies."""

    def __init__(self, mdl, asked, contacts=None):
        try:
            asked = fem_joints.parse_joints(asked)
        except ValueError as exc:
            raise NotMeasured(str(exc)) from None
        place = mdl.placing
        records = {j["name"]: j for j in place.meta["joints"]}
        for name in asked:
            if name not in records:
                raise refuse(f"no joint named {name!r}. The joints are "
                             f"{sorted(records) or 'none yet'}")
        self.modelled, self.welded, self.left_out = [], [], []
        self.unstated = []              # welded because nobody said otherwise
        self.contacts = contacts
        apart = set(contacts.apart) if contacts else set()
        between = []
        for name, record in records.items():
            one, two = ([b for b, p in enumerate(place.part) if p == record[k]]
                        for k in ("part_one", "part_two"))
            here = bool(one and two) and not record.get("is_suppressed")
            if record["motion"] == "rigid" or not here:
                if name in asked:
                    self.left_out.append(name)
                continue
            between.append((name, record, one, two))
            if name in asked and asked[name]["as"] != "welded":
                self.modelled.append(Joint(mdl, record, asked[name], one, two))
                apart |= {frozenset((a, b)) for a in one for b in two}
            else:
                self.welded.append(name)
                if name not in asked:
                    self.unstated.append(name)
        self.between = {n: (one, two) for n, _, one, two in between}
        self.bypassed = []
        self.groups = [list(range(len(mdl.names)))]
        if apart:
            self._group(mdl, apart)

    def _group(self, mdl, apart):
        """Bodies bonded into one piece each: those that touch, except across a modelled
        joint."""
        parent = list(range(len(mdl.names)))

        def root(x):
            while parent[x] != x:
                x = parent[x]
            return x

        for a in range(len(parent)):
            for b in range(a + 1, len(parent)):
                if frozenset((a, b)) in apart or root(a) == root(b):
                    continue
                sa, sb = mdl.shapes[a], mdl.shapes[b]
                if sa.BoundBox.intersect(sb.BoundBox) and sa.distToShape(sb)[0] <= TOUCH_MM:
                    parent[root(b)] = root(a)
        rows: dict = {}
        for b in range(len(parent)):
            rows.setdefault(root(b), []).append(b)
        self.groups = list(rows.values())
        group = {b: g for g, bodies in enumerate(self.groups) for b in bodies}
        for j in self.modelled:
            if {group[b] for b in j.bodies[0]} & {group[b] for b in j.bodies[1]}:
                self.bypassed.append(j.name)
        # stopped whatever is said of it, and its two sides may share nodes
        self.modelled = [j for j in self.modelled if j.name not in self.bypassed]

    def group_of(self, b):
        return next(g for g, bodies in enumerate(self.groups) if b in bodies)

    def pairs_apart(self, a, b):
        return self.group_of(a) != self.group_of(b)

    # ── what the answer says ────────────────────────────────────────────────

    def words(self, out, mdl, setup=None, fields=None):
        """Say in *out*, its summary first, how each joint between the bodies was taken."""
        place = mdl.placing
        if place.values is not None:
            out["pose"] = {"values": place.values, "frame": (
                "the bodies are analysed where this pose has them (on copies: the design is not "
                "moved). Loads, supports, gravity and every position in this answer are in WORLD "
                "axes at the pose; face selectors, probe points and `print_frame.build_axis` name "
                "the body AS BUILT and go with it, so faces(at=\"min x\") is the face at min x "
                "as built")}
            moved = {k: v for k, v in place.values.items() if v}
            out["summary"] = ("at the pose " + ", ".join(f"{k} {v:g}" for k, v in moved.items())
                              if moved else "as built (every joint at 0)") + ": " + out["summary"]
        rows, said = [], []
        for k, j in enumerate(self.modelled):
            row = {"joint": j.name, "motion": j.motion, "modelled": j.held_by(),
                   "faces": [f"{mdl.names[b]}: {_name(mdl.face((b, i)))}"
                             for faces in j.faces for b, i in faces]}
            if j.note:
                row["note"] = j.note
            if setup is not None:
                self._loads(row, setup.boundary.ties[k], j, fields, k)
            rows.append(row)
            said.append(f"joint {j.name!r} {j.held_by()}"
                        + (f", {row['says']}" if "says" in row else ""))
        for name in self.welded:
            one, two = self.between[name]
            joined = None if setup is None else setup.together(one, two)
            stated = name not in self.unstated
            row = {"joint": name, "modelled": {"face": "WELDED", "edge": "MEETS ALONG AN EDGE"}.get(
                       joined, "NOT CONNECTED"),
                   "stated": stated}
            if not joined and self.contacts and self.contacts.between(one, two):
                row["modelled"] = "CONTACT"
                said.append(f"joint {name!r} is not modelled: its two sides are only in the contact "
                            f"stated between them")
            elif not joined:
                said.append(f"joint {name!r} is NOT MODELLED: its two sides are not bonded to each "
                            f"other here and nothing passes between them; pass joints "
                            f"{{\"{name}\": \"free\" or \"held\"}} to connect them")
            elif joined == "edge":
                said.append(f"joint {name!r} is NOT MODELLED: its two sides meet only along an edge "
                            f"or at a point here, which carries force and holds no turning about "
                            f"it; pass joints {{\"{name}\": \"free\" or \"held\"}} for the joint "
                            f"itself")
            elif not stated:
                said.append(f"joint {name!r} is modelled as WELDED (its two sides are bonded where "
                            f"they touch), which reads stiffer and stronger than a joint that "
                            f"moves: pass joints {{\"{name}\": \"free\"}} for a pin, \"held\" for "
                            f"one its motor holds")
            else:
                said.append(f"joint {name!r} is welded, as stated")
            rows.append(row)
        for name in self.bypassed:
            rows.append({"joint": name, "modelled": "SHORT-CIRCUITED", "stated": True})
            said.append(f"joint {name!r} is SHORT-CIRCUITED: its two sides are also bonded to each "
                        f"other through another analysed body, so it cannot move and is not modelled")
        for name in self.left_out:
            said.append(f"joint {name!r} is not between two analysed bodies that it lets move, so it "
                        f"plays no part")
        if rows:
            out["joints"] = rows
        for row in rows:
            if row.get("note"):
                said.append(f"joint {row['joint']!r}: {row['note']}")
            if abs(row.get("turned_deg", 0.0)) > FAR_DEG:
                out["warnings"].append(
                    f"joint {row['joint']!r} turned {row['turned_deg']:.4g} deg under the load: "
                    f"past what a small-displacement solve can mean. Its loads are those of the "
                    f"pose asked for, not of where it would come to rest")
        if self.modelled:
            out["assumptions"].append(
                "a modelled joint ties the AVERAGE motion of the faces listed for it: it carries "
                "force and moment in every direction it does not let go, pulls as well as pushes, "
                "with no play and no friction; the stress near those faces is not a pin's "
                "pressure on its hole")
            mine = {j.name for j in self.modelled}
            if any(not k.get("is_suppressed") and mine & {k["joint_one"], k["joint_two"]}
                   for k in place.meta["links"]):
                out["assumptions"].append(
                    "a motion link (gears, a belt) carries no force here: a linked joint is held "
                    "only if `joints` says so")
            guessed = [f"joints.{j.name}.stiffness" for j in self.modelled
                       for s in (j.spec["rot"], j.spec["lin"]) if s and s[1] == "guess"]
            if guessed:
                out["estimates"] = list(out.get("estimates") or []) + guessed
                said.append(f"resting on the caller's own estimate of {', '.join(guessed)}")
        if said:
            out["summary"] += "; " + "; ".join(said)

    @staticmethod
    def _loads(row, tie, j, fields, k):
        e1, e2, axis = tie.frame
        row["at_mm"] = [round(c, 4) + 0.0 for c in tie.point]
        row["axis"] = [round(c, 6) + 0.0 for c in axis]
        if fields is None:
            return
        load, moved = fields.joint_loads[k], fem_joints.relative(tie, fields.u)

        def world(v):
            return [sum(v[i] * d[c] for i, d in enumerate((e1, e2, axis))) for c in range(3)]
        row["force_n"] = [round(v, 4) + 0.0 for v in world(load[:3])]
        row["moment_nm"] = [round(v / 1000, 6) + 0.0 for v in world(load[3:])]
        row["acts_on"] = "what the fixed side puts on the moving side, at `at_mm`, world axes"
        says = [f"carries {math.sqrt(sum(v * v for v in load[:3])):.4g} N"]
        if j.motion in ("revolute", "cylindrical"):
            row["torque_about_axis_nm"] = round(load[5] / 1000, 6) + 0.0
            row["turned_deg"] = round(math.degrees(moved[5]), 6) + 0.0
            if tie.state[5] != "free":
                says.append(f"its motor or lock holds {abs(load[5]) / 1000:.4g} N m about it")
        if j.motion in ("slider", "cylindrical"):
            row["force_along_axis_n"] = round(load[2], 4) + 0.0
            row["slid_mm"] = round(moved[2], 6) + 0.0
            if tie.state[2] != "free":
                says.append(f"{abs(load[2]):.4g} N held along it")
        row["says"] = " and ".join(says)


def _name(face):
    s = face.Surface
    c = face.CenterOfMass
    kind = "plane" if model.is_planar(face) else type(s).__name__.lower()
    if hasattr(s, "Radius"):
        kind += f" R{s.Radius:.4g}"
    return f"{kind} at ({c.x:.4g}, {c.y:.4g}, {c.z:.4g})"
