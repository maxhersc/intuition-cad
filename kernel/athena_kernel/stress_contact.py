"""Which bodies and faces of a `stress` analysis are in CONTACT, and what its answer says of
them (docs/sim/fem-contact.md). The deck and the arithmetic are `fem_contact.py`'s.

A contact is stated, never found: `contact` [{between: [faces of one body, faces of another],
friction, gap_mm | interference_mm, mesh_mm}]. A gap or an interference is on top of how the
faces are drawn: draw them touching. The two bodies are then not bonded to each
other. Bodies nobody put in contact stay bonded where they touch, as before.
"""
import math
import time

import FreeCAD as App
import Part

from . import fem, fem_contact
from .stress_inputs import NotMeasured

V = App.Vector


class Contacts:
    def __init__(self, mdl, asked):
        try:
            self.specs = fem_contact.parse(asked)
        except ValueError as exc:
            raise NotMeasured(str(exc)) from None
        self.apart, self.base_mesh = set(), None
        for k, spec in enumerate(self.specs):
            refs = [mdl.faces(spec[side], f"contact[{k}].between") for side in ("one", "two")]
            bodies = [{b for b, _ in side} for side in refs]
            if any(len(b) != 1 for b in bodies) or bodies[0] == bodies[1]:
                raise NotMeasured(f"contact[{k}].between needs the faces of one body and the faces "
                                  f"of another: \"A:faces(...)\", \"B:faces(...)\" (a selector "
                                  f"with no body name is {mdl.names[0]!r})")
            spec["refs"] = refs
            spec["bodies"] = tuple(next(iter(b)) for b in bodies)
            spec["name"] = " on ".join(mdl.names[b] for b in spec["bodies"])
            self.apart.add(frozenset(spec["bodies"]))

    def __bool__(self):
        return bool(self.specs)

    def presses(self, mdl):
        """Whether a fit loads the bodies by itself: an interference stated, or drawn."""
        return any(s["clearance"][0] < 0 if s["clearance"] else
                   any({mdl.names.index(a), mdl.names.index(b)} == set(s["bodies"])
                       for a, b, _ in mdl.overlaps) for s in self.specs)

    def between(self, one, two):
        return any(frozenset((a, b)) in self.apart for a in one for b in two)

    def check(self, mdl):
        """After the bodies are grouped: the two sides must not be one piece."""
        for spec in self.specs:
            a, b = spec["bodies"]
            if not mdl.joints.pairs_apart(a, b):
                raise NotMeasured(f"{mdl.names[a]} and {mdl.names[b]} are in contact and also "
                                  f"bonded to each other through another analysed body: state the "
                                  f"contact with that body too, or leave it out")
        if self.specs and mdl.joints.modelled:
            raise NotMeasured("`contact` with a joint modelled as free or held is not taken: the "
                              "two together have not been checked against anything. State one")

    def finer(self, mdl, h):
        """gmsh's lines for a finer mesh where the faces are near each other, for the contacts
        that ask for one; it is halved with the mesh when `converge` solves again."""
        self.base_mesh = self.base_mesh or h
        lines, fields = [], []
        for k, spec in enumerate(self.specs):
            if spec["mesh_mm"] is None:
                continue
            size = spec["mesh_mm"] * h / self.base_mesh
            lo, hi = self._near(mdl, spec, spec["mesh_mm"])
            pad = 2 * spec["mesh_mm"]
            n = len(fields) + 1
            fields.append(n)
            lines += [f"Field[{n}] = Box;", f"Field[{n}].VIn = {size:.9g};",
                      f"Field[{n}].VOut = {h:.9g};", f"Field[{n}].Thickness = {4 * h:.9g};"]
            for axis, c in zip("XYZ", range(3)):
                lines += [f"Field[{n}].{axis}Min = {lo[c] - pad:.9g};",
                          f"Field[{n}].{axis}Max = {hi[c] + pad:.9g};"]
        if not fields:
            return ""
        n = len(fields) + 1
        lines += [f"Field[{n}] = Min;", f"Field[{n}].FieldsList = {{{', '.join(map(str, fields))}}};",
                  f"Background Field = {n};", "Mesh.MeshSizeExtendFromBoundary = 0;",
                  f"Mesh.MeshSizeMin = {min(s['mesh_mm'] for s in self.specs if s['mesh_mm']) * h / self.base_mesh / 2:.9g};"]
        return "\n".join(lines) + "\n"

    @staticmethod
    def _near(mdl, spec, size):
        """The box of the places where the two sides are within a quarter of *size*."""
        sides = [[mdl.face(r) for r in refs] for refs in spec["refs"]]
        other = [Part.makeCompound(s) for s in sides]
        points = [p for pair in other[0].distToShape(other[1])[1] for p in pair]
        least = other[0].distToShape(other[1])[0]
        for mine, theirs in ((sides[0], other[1]), (sides[1], other[0])):
            for face in mine:
                u0, u1, v0, v1 = face.ParameterRange
                for i in range(25):
                    for j in range(25):
                        u, v = u0 + (u1 - u0) * i / 24, v0 + (v1 - v0) * j / 24
                        if not face.isPartOfDomain(u, v):
                            continue
                        p = face.valueAt(u, v)
                        if theirs.distToShape(Part.Vertex(p))[0] <= least + size / 4:
                            points.append(p)
        return ([min(p[c] for p in points) for c in range(3)],
                [max(p[c] for p in points) for c in range(3)])

    # ── on a mesh ───────────────────────────────────────────────────────────

    def solve(self, setup, materials, solver, work, deadline):
        """The `fem.Fields` of this mesh with its contacts. NotMeasured when they do not hold a
        body. Only the triangles near the other side are in the contact, and every one left out
        is looked at again in the shape it took: one that would have touched is put in and it
        is solved again."""
        exe = fem.find_tool("ccx")
        why = exe and fem_contact.too_old(fem.tool_version(exe))
        if why:
            raise NotMeasured(why)
        stiff = [m.E_mpa for m in materials]
        sides = self._sides(setup)
        wide = fem_contact.NEAR * _diagonal(setup.model)
        near = [s["mesh_mm"] / 8 if s["mesh_mm"] else wide for s in self.specs]
        while True:
            pairs, left_out = self._pairs(setup, sides, stiff, near)
            fields = self._solve_once(setup, pairs, stiff, solver, work, deadline)
            touched = [self._would_touch(setup, rows, fields.u) for rows in left_out]
            if not any(touched):
                return fields
            near = [max(n, 2 * t) for n, t in zip(near, touched)]

    def _solve_once(self, setup, pairs, stiff, solver, work, deadline):
        unheld = None
        for weak in fem_contact.WEAK:
            setup.boundary.contacts = fem_contact.Contacts(pairs, self._springs(setup, stiff, weak))
            try:
                fields = fem.solve(setup.mesh, setup.boundary, solver, work,
                                   max(2.0, deadline - time.monotonic()))
                setup.spring_share = self.held(setup, fields)
                return fields
            except NotMeasured as exc:
                unheld = unheld or exc
            except fem.Unavailable as exc:
                # after an answer the springs carried, weaker ones and no answer say the same
                if unheld is None:
                    if "time limit" not in str(exc):
                        raise
                    raise fem.Unavailable(
                        f"the contact did not settle in the time limit: its time goes with the mesh "
                        f"triangles that touch, here {sum(len(p.slave) for p in pairs)}. "
                        f"Give a larger `mesh_mm`, faces that touch over "
                        f"less, or `time_limit_s` up to 100") from None
        raise unheld

    def _would_touch(self, setup, rows, u):
        """The largest gap, as drawn, among the left-out triangles *rows* that the solved shape
        closes; 0 when none does."""
        worst = 0.0
        for corners, gap, way, there in rows:
            mine = [sum(u[n][c] for n in corners) / 3 for c in range(3)]
            closing = sum((mine[c] - u[there][c]) * way[c] for c in range(3))
            if closing >= gap:
                worst = max(worst, gap)
        return worst

    def _sides(self, setup):
        """Per contact its (slave, master) triangles, with the stated fit put into the mesh."""
        out = []
        for k, spec in enumerate(self.specs):
            sides = [setup.triangles(refs) for refs in spec["refs"]]
            if not all(sides):
                raise NotMeasured(f"contact[{k}] ({spec['name']}): a side holds no mesh triangle: "
                                  f"give a smaller `mesh_mm`")
            out.append(fem_contact.ordered(setup.mesh, *sides))
        for spec, (slave, _) in zip(self.specs, out):
            if spec["clearance"] and spec["clearance"][0]:
                fem_contact.shift(setup.mesh, slave, spec["clearance"][0])
        return out

    def _pairs(self, setup, sides, stiffnesses, near):
        """([Pair], per contact the slave triangles left out: (corners, gap, the way to the other
        side, the nearest node there)). Kept are those within *near* of the least gap."""
        import numpy as np
        mdl, mesh, pairs, left = setup.model, setup.mesh, [], []
        nodes = np.asarray(mesh.nodes, float)
        for spec, (slave, master), reachable in zip(self.specs, sides, near):
            whole = [Part.makeCompound([mdl.face(r) for r in refs]) for refs in spec["refs"]]
            least = whole[0].distToShape(whole[1])[0]
            owner = {r[0]: k for k, refs in enumerate(spec["refs"]) for r in refs}
            kept, out = [], []
            for tris, others in ((slave, master), (master, slave)):
                element = fem.element_faces(mesh, tris[:1])[tris[0]][0][0]
                other = whole[1 - owner[mdl.region_body[mesh.regions[element]]]]
                there = np.array(sorted({n for t in others for n in mesh.tris[t]}))
                mine = []
                for count, t in enumerate(tris):
                    corners = mesh.tris[t][:3]
                    at = nodes[list(corners)].mean(axis=0)
                    reach = float(np.linalg.norm(nodes[list(corners)] - at, axis=1).max())
                    gap, points, _ = other.distToShape(Part.Vertex(V(*at)))
                    if gap <= least + reachable + (reach if tris is master else 0.0):
                        mine.append(t)
                    elif tris is slave:
                        to = np.array(tuple(points[0][0])) - at
                        out.append((corners, gap, to / max(1e-12, np.linalg.norm(to)), int(there[
                            np.argmin(np.linalg.norm(nodes[there] - np.array(tuple(points[0][0])),
                                                     axis=1))])))
                    if count % 64 == 0:
                        setup.late()
                if not mine:
                    raise NotMeasured(f"contact {spec['name']}: no mesh triangle of one side is near "
                                      f"the other: give a smaller `mesh_mm`")
                kept.append(mine)
            e = min(stiffnesses[b] for b in spec["bodies"])
            pairs.append(fem_contact.Pair(
                spec["name"], *kept, spec["friction"][0] if spec["friction"] else 0.0,
                fem_contact.STIFF * e / fem_contact.element_size(mesh, kept[0])))
            left.append(out)
        return pairs, left

    def _springs(self, setup, stiffnesses, weak):
        """The weak springs of every piece its supports leave some motion; a piece neither
        supported nor in contact with one that is, however far along, is refused."""
        from . import fem_joints
        mdl, mesh = setup.model, setup.mesh
        body = mdl.region_body
        pieces = [({body[r] for r in members}, members, held) for members, held in setup.pieces]
        reached = {q for q, (_, _, held) in enumerate(pieces) if held}
        grew = True
        while grew:
            grew = False
            for spec in self.specs:
                ends = [{q for q, (bodies, _, _) in enumerate(pieces) if b in bodies}
                        for b in spec["bodies"]]
                both = ends[0] | ends[1]
                if both & reached and not both <= reached:
                    reached |= both
                    grew = True
        for q, (bodies, _, _) in enumerate(pieces):
            if q not in reached:
                raise NotMeasured(f"{', '.join(sorted(mdl.names[b] for b in bodies))} touches nothing "
                                  f"that is held, by a bond or by a stated contact: it would move "
                                  f"as a rigid body")
        bb, length = mdl.bbox(), _diagonal(mdl)
        out = []
        for bodies, members, _ in pieces:
            nodes = sorted({n for e, t in enumerate(mesh.tets) if mesh.regions[e] in members
                            for n in t[:4]})
            rows = [(mesh.nodes[n], d) for n in nodes if n in setup.fixed_nodes for d in (1, 2, 3)]
            rows += [(mesh.nodes[n], d) for n in nodes for d in setup.held_nodes.get(n, ())]
            if rows and not fem_joints.motions(1, {0: rows[::max(1, len(rows) // 600)]}, [], {},
                                               tuple(bb.Center), length / 2):
                continue
            # spread through the piece: the corners of its box and its middle first
            free = [n for n in nodes if n not in setup.fixed_nodes and n not in setup.held_nodes]
            pick = fem_contact_spread(free or nodes, mesh.nodes)
            out.append((", ".join(sorted(mdl.names[b] for b in bodies)), pick,
                        weak * min(stiffnesses[b] for b in bodies) * length))
        return out

    # ── what the answer says ────────────────────────────────────────────────

    @staticmethod
    def pressed(setup, fields):
        """[N] pressed together at each contact, for the balance to be judged against. ccx prints a
        resultant, which round a whole shaft is nothing however hard the fit grips, so a curved side
        is added up from the stress in the body."""
        out = []
        for pair, at_end in zip(setup.boundary.contacts.pairs, fields.contact):
            normal = at_end[1] if at_end else 0.0
            if normal and not fem_contact.is_flat(setup.mesh, pair.slave):
                normal = max(normal, fem_contact.added_up(
                    setup.mesh, pair.slave, fem_contact.tractions(setup.mesh, pair.slave, fields.s))[0])
            out.append(normal)
        return out

    def held(self, setup, fields):
        """NotMeasured when the weak springs carry a share of the load: the contact does not
        hold that body. Returns the largest share."""
        found = setup.boundary.contacts
        pulls = [fem_contact.tractions(setup.mesh, p.slave, fields.s) for p in found.pairs]
        pushes = [fem_contact.added_up(setup.mesh, p.slave, q)[0]
                  for p, q in zip(found.pairs, pulls)]
        scale = max(math.sqrt(sum(c * c for c in setup.applied)), setup.gross, 1e-9, *pushes)
        worst = 0.0
        for name, load, net in fem_contact.spring_loads(found, fields.u):
            worst = max(worst, load / scale)
            if load > fem_contact.SPRING_SHARE * scale:
                size = math.sqrt(sum(c * c for c in net)) or 1.0
                way = "(" + ", ".join(f"{-c / size + 0.0:.2f}" for c in net) + ")"
                raise NotMeasured(
                    f"{name} is not held by its contacts and supports: under this load it comes "
                    f"away, slides or turns, mostly along {way}. Contact only pushes, and friction "
                    f"holds up to its coefficient times the push, so there is no resting shape to "
                    f"analyse. Support it, raise the push, or state the friction there is")
        for pair, pull, at_end in zip(found.pairs, pulls, fields.contact):
            if not at_end or not at_end[1]:
                continue
            slid = fem_contact.slid(setup.mesh, pair, fields.u, pull)
            limit = fem_contact.element_size(setup.mesh, pair.slave) * (
                fem_contact.SLIDE_FLAT if fem_contact.is_flat(setup.mesh, pair.slave)
                else fem_contact.SLIDE_CURVED)
            if slid > limit:
                raise NotMeasured(
                    f"contact {pair.name}: the faces slid {slid:.3g} mm along each other, more than "
                    f"the {limit:.3g} mm this small-sliding solve covers on this mesh. Either the "
                    f"contact does not hold them (friction holds up to its coefficient times the "
                    f"push) or they slide far on purpose, which is not modelled")
        return worst

    def words(self, out, mdl, setup, fields, share):
        rows, said, guessed = [], [], []
        for k, (spec, pair) in enumerate(zip(self.specs, setup.boundary.contacts.pairs)):
            area, normal, shear, vector = fields.contact[k] or (0.0, 0.0, 0.0, [0.0] * 3)
            pull = fem_contact.tractions(setup.mesh, pair.slave, fields.s)
            pressure = {n: p for n, (p, _) in pull.items()}
            flat = fem_contact.is_flat(setup.mesh, pair.slave)
            if normal and not flat:
                normal, shear = fem_contact.added_up(setup.mesh, pair.slave, pull)
            shear = shear if spec["friction"] else 0.0
            closed = fem_contact.closed_triangles(setup.mesh, pair.slave, pressure) if normal else []
            row = {"between": [mdl.names[b] for b in spec["bodies"]],
                   "friction": ({"value": spec["friction"][0], "source": spec["friction"][2]}
                                if spec["friction"] else "none stated: frictionless"),
                   "closed": normal > 0, "normal_force_n": round(normal, 4),
                   "friction_force_n": round(shear, 4), "contact_area_mm2": round(area, 4),
                   "mean_pressure_mpa": round(normal / area, 4) if normal and area else 0.0}
            if normal and not flat:
                row["forces_are"] = ("added up over the curved face however it faces, from the "
                                     "stress in the body: what a hub grips with, not a resultant")
            if spec["clearance"]:
                v, _, text = spec["clearance"]
                row["fit"] = {("interference_mm" if v < 0 else "gap_mm"): abs(v), "source": text}
            else:
                row["fit"] = "as drawn"
            if normal > 0:
                top = max(pressure, key=pressure.get)
                if len(closed) >= fem_contact.RESOLVED:
                    row["peak_pressure_mpa"] = round(pressure[top], 4)
                    row["peak_pressure_at_mm"] = [round(c, 4) + 0.0 for c in setup.mesh.nodes[top]]
                    # a rim that lies in a support is a plane of symmetry, not an edge
                    row["peak_at_rim"] = top in fem_contact.rim(setup.mesh, pair.slave) and \
                        top not in setup.held_nodes and top not in setup.fixed_nodes
                else:
                    row["peak_pressure_mpa"] = None
                    row["peak_pressure_note"] = (
                        f"NOT MEASURED: only {len(closed)} mesh triangles are pressed together, too "
                        f"few to say a peak ({fem_contact.RESOLVED} at least). Give this contact a "
                        f"smaller `mesh_mm`; the force and the bodies' overall shape stand")
                limit = spec["friction"][0] * normal if spec["friction"] else 0.0
                if limit:
                    row["friction_used"] = round(shear / limit, 4)
                peak = row["peak_pressure_mpa"]
                said.append(f"contact {spec['name']}: {normal:.4g} N pressed over {area:.4g} mm2, "
                            + (f"mean {row['mean_pressure_mpa']:.4g} MPa, peak {peak:.4g} MPa"
                               + (" (at the rim of the face, where a sharp edge digs in and the "
                                  "peak grows with a finer mesh)" if row["peak_at_rim"] else "")
                               if peak is not None else
                               "peak pressure NOT MEASURED (too few elements)")
                            + (f", friction {shear:.4g} N of the {limit:.4g} N it can hold"
                               if limit else ", frictionless"))
            else:
                said.append(f"contact {spec['name']} is open: the faces are apart and carry nothing")
            rows.append(row)
            for name, figure in (("friction", spec["friction"]), ("fit", spec["clearance"])):
                if figure and figure[1] == "guess":
                    guessed.append(f"contact[{k}].{name}")
        out["contact"] = rows
        out["assumptions"] = [
            "contact as stated in `contact`, nowhere else; no bolt is modelled: a bolt is a fixed "
            "face or a load face, said as such" if a.startswith("no contact and no bolts") else a
            for a in out["assumptions"]]
        out["assumptions"].append(
            "contact: the faces push and never pull, slide by little against their size, and "
            f"sink into each other by their pressure over {fem_contact.STIFF:g} E / the mesh size; "
            "the load is put on once, from nothing (friction depends on the order of loading)")
        if setup.boundary.contacts.springs:
            out["assumptions"].append(
                "what only contact holds is also held by very weak springs, "
                f"so that it is not lost before the faces close: they carry {100 * share:.2g} % of "
                "the load")
        if guessed:
            out["estimates"] = list(out.get("estimates") or []) + guessed
            said.append(f"resting on the caller's own estimate of {', '.join(guessed)}")
        out["summary"] += "; " + "; ".join(said)


def _diagonal(mdl):
    bb = mdl.bbox()
    return math.sqrt(bb.XLength ** 2 + bb.YLength ** 2 + bb.ZLength ** 2)


def fem_contact_spread(ids, nodes):
    """Up to `SPRING_NODES` of *ids*, each the farthest from those before it."""
    import numpy as np
    at = np.asarray([nodes[n] for n in ids], float)
    taken = [int(np.argmax(np.linalg.norm(at - at.mean(axis=0), axis=1)))]
    gap = np.linalg.norm(at - at[taken[0]], axis=1)
    while len(taken) < min(fem_contact.SPRING_NODES, len(ids)):
        taken.append(int(np.argmax(gap)))
        gap = np.minimum(gap, np.linalg.norm(at - at[taken[-1]], axis=1))
    return [ids[i] for i in taken]
