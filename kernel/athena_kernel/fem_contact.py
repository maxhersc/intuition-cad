"""CONTACT between meshed bodies, static only (docs/sim/fem-contact.md), for `stress`. No
FreeCAD in this file, so its arithmetic is tested on any machine, like `fem.py`; which bodies
and faces are in contact is `stress_contact.py`'s.

Two faces that press on one another push and never pull, and may slide with friction. In
CalculiX this is *CONTACT PAIR, TYPE=SURFACE TO SURFACE: springs at points spread over the
slave faces, as stiff as `STIFF` x E / the slave's element size (a penetration of p / that).
Measured on ccx 2.24 before it was chosen (the note has the numbers): NODE TO SURFACE reads a
uniform 10 MPa as 5.3 to 10.0 at the nodes; MORTAR is exact and took 12 s on 1,200 elements
where this takes 3.

A FIT is made by moving the slave face's nodes along their normals by the stated amount (a
hundredth of a millimetre against a mesh size of millimetres). ccx's own *CLEARANCE is not
used: exact where the two meshes match node for node, it made a ring pressed on a shaft grow 1.7 to
2.7 times too much where they do not.

A body that only contact holds could float before the contact closes, and the solver then
loses it (measured: a sphere on a flat left in the first iteration and never came back). Such
a body gets very weak springs to the ground, and WHAT THEY CARRY IS READ BACK: when it is more
than `SPRING_SHARE` of the load it is solved again with weaker ones, and then the contact does
not hold the body and there is no answer.
"""
import math
import os
import re
from dataclasses import dataclass, field

#: Contact stiffness: this many E / (element size). 5 to 30 moved Hertz's peak from -1.7 to
#: -0.6 % and Lame's mean pressure under 2 %; 100 made single points read twice too much.
STIFF = 10.0
#: The slope of sticking friction, a fraction of the contact stiffness.
STICK = 0.1
#: The weak springs of a body, a fraction of E x the model's length: the first, and the ones
#: tried when those carried too much (a body on something soft moves far).
WEAK = (1e-5, 1e-7)
#: Only triangles this near the other side (a fraction of the model's size) are in the contact
#: at first: a whole ball on a whole table is 115,000 contact points and no answer in 100 s.
#: Whether anything left out could have come near is checked after.
NEAR = 0.02
#: The largest share of the load they may carry in an answer.
SPRING_SHARE = 0.01
#: How far pressed faces may slide, in mesh sizes of the contact: a curved face that slides s is
#: solved as if it went straight on, s^2 / 2r out of place (measured: a ring pushed past its
#: grip turned until that jammed it, and read as held).
SLIDE_CURVED, SLIDE_FLAT = 0.05, 1.0
#: At most this many nodes of a body carry its weak springs.
SPRING_NODES = 12
#: A slave triangle is closed when the pressure at its middle is over this share of the peak.
CLOSED = 0.05
#: Fewer closed triangles than this do not say a peak pressure.
RESOLVED = 20


@dataclass
class Pair:
    """One contact on the mesh: the triangles of its two sides (indices into `mesh.tris`)."""
    name: str
    slave: list
    master: list
    friction: float = 0.0
    stiffness: float = 0.0          # MPa/mm


@dataclass
class Contacts:
    pairs: list
    #: [(name, nodes, N/mm in each direction for the whole body)]
    springs: list = field(default_factory=list)


# ── what the caller says ────────────────────────────────────────────────────

FIELDS = ("between", "friction", "friction_source", "gap_mm", "interference_mm", "fit_source",
          "source", "mesh_mm")


def parse(contact):
    """[{one, two, friction, clearance, mesh_mm}] from `contact`; friction and clearance are
    (number, tag, text) or None. ValueError in words for a shape it cannot read."""
    from .stress_inputs import stated
    if contact in (None, [], {}):
        return []
    contact = [contact] if isinstance(contact, dict) else contact
    if not isinstance(contact, (list, tuple)):
        raise ValueError(_SHAPE)
    out = []
    for k, spec in enumerate(contact):
        label = f"contact[{k}]"
        if not isinstance(spec, dict):
            raise ValueError(_SHAPE)
        extra = sorted(set(spec) - set(FIELDS))
        if extra:
            raise ValueError(f"{label} has no field {extra[0]!r}; its fields are "
                             f"{', '.join(FIELDS)}")
        sides = spec.get("between")
        if not isinstance(sides, (list, tuple)) or len(sides) != 2:
            raise ValueError(f"{label}.between is the two sides that touch: "
                             f"[\"A:faces(...)\", \"B:faces(...)\"], each a selector or a list")
        sides = [[s] if isinstance(s, str) else list(s or []) for s in sides]
        if not all(side and all(isinstance(s, str) for s in side) for side in sides):
            raise ValueError(f"{label}.between: each side is a face selector with its body, "
                             f"\"A:faces(...)\", or a list of them")
        mu = None
        if spec.get("friction") not in (None, 0, 0.0):
            mu = stated(spec["friction"], spec.get("friction_source") or spec.get("source"),
                        f"{label}.friction", "a coefficient")
        if spec.get("gap_mm") is not None and spec.get("interference_mm") is not None:
            raise ValueError(f"{label} states both a gap and an interference: give one")
        clear = None
        for key, sign in (("gap_mm", 1.0), ("interference_mm", -1.0)):
            if spec.get(key) in (0, 0.0) and spec.get(key) is not False:
                clear = (0.0, "brief", "stated")
            elif spec.get(key) is not None:
                v = stated(spec[key], spec.get("fit_source") or spec.get("source"),
                           f"{label}.{key}", "mm along the normal: half a difference of diameters")
                clear = (sign * v[0], *v[1:])
        fine = None
        if spec.get("mesh_mm") is not None:
            fine = stated(spec["mesh_mm"], "brief: a mesh size", f"{label}.mesh_mm", "mm")[0]
        out.append({"one": sides[0], "two": sides[1], "friction": mu, "clearance": clear,
                    "mesh_mm": fine})
    return out


_SHAPE = ("`contact` is [{between: [\"A:faces(...)\", \"B:faces(...)\"], friction?, "
          "friction_source?, gap_mm? | interference_mm?, fit_source?, mesh_mm?}]")


#: The first ccx whose contact pushes both sides alike. 2.23 as FreeCAD 1.1.4 brings it on
#: macOS put 1000 N on one block and 3736 N on the one under it (docs/sim/fem-contact.md).
SOUND = (2, 24)


def too_old(version):
    """Why this ccx is not asked for contact, or None. *version* None (it did not say) is
    asked: `unbalanced` still judges what it answers."""
    if version is None or tuple(version) >= SOUND:
        return None
    have, need = (".".join(map(str, v)) for v in (version, SOUND))
    return (f"`contact` needs CalculiX {need} or newer, and this one is {have}: its contact pushes "
            f"the two sides with different forces, so its stresses are wrong. `AI_CAD_CCX` names "
            f"another ccx. Without `contact` the bodies are bonded where they touch, and "
            f"`bolts` answers a bolted joint in closed form")


def unbalanced(applied, reaction, pressed):
    """Why a contact answer is not given, or None: what is put on the bodies and what holds
    them must cancel, to 2 % of the load or of the force pressed together."""
    off = math.sqrt(sum((a + r) ** 2 for a, r in zip(applied, reaction)))
    size = max([math.sqrt(sum(a * a for a in applied)), *pressed, 0.0])
    if off <= 0.02 * size:
        return None
    return (f"the contact's forces do not balance: the supports carry {off:.4g} N that no load puts "
            f"there, so the stresses are not to be used (the solver's fault, not the design's)")


# ── the deck ────────────────────────────────────────────────────────────────

def element_size(mesh, tris):
    """The mean edge of the triangles *tris*, from their mean area."""
    from . import fem
    area = sum(fem.tri_area(mesh.tris[t], mesh.nodes) for t in tris) / max(1, len(tris))
    return math.sqrt(4.0 * area / math.sqrt(3.0))


def ordered(mesh, one, two):
    """(slave, master): the slave the finer side, or of two alike the smaller."""
    from . import fem
    a, b = element_size(mesh, one), element_size(mesh, two)
    if abs(a / b - 1.0) > 0.15:
        return (one, two) if a < b else (two, one)
    size = [sum(fem.tri_area(mesh.tris[t], mesh.nodes) for t in s) for s in (one, two)]
    return (one, two) if size[0] <= size[1] * (1 + 1e-6) else (two, one)


def model_lines(mesh, contacts):
    """The deck's lines before the *STEP."""
    from . import fem
    out = []
    for k, pair in enumerate(contacts.pairs):
        for name, tris in ((f"CS{k}", pair.slave), (f"CM{k}", pair.master)):
            sides = fem.element_faces(mesh, tris)
            out.append(f"*SURFACE, NAME={name}, TYPE=ELEMENT")
            out += [f"{e + 1}, S{f}" for t in tris for e, f in sides[t][:1]]
        out += [f"*SURFACE INTERACTION, NAME=CI{k}",
                "*SURFACE BEHAVIOR, PRESSURE-OVERCLOSURE=LINEAR", f"{pair.stiffness:.8E}"]
        if pair.friction:
            out += ["*FRICTION", f"{pair.friction:.8E}, {STICK * pair.stiffness:.8E}"]
        out += [f"*CONTACT PAIR, INTERACTION=CI{k}, TYPE=SURFACE TO SURFACE", f"CS{k}, CM{k}"]
    element = len(mesh.tets)
    for i, (_, nodes, k) in enumerate(contacts.springs):
        for d in (1, 2, 3):
            out.append(f"*ELEMENT, TYPE=SPRING1, ELSET=WEAK{i}D{d}")
            for n in nodes:
                element += 1
                out.append(f"{element}, {n + 1}")
            out += [f"*SPRING, ELSET=WEAK{i}D{d}", f"{d}", f"{k / len(nodes):.8E}"]
    return out


def print_lines(contacts):
    out = []
    for k in range(len(contacts.pairs)):
        out += [f"*CONTACT PRINT, SLAVE=CS{k}, MASTER=CM{k}", "CF"]
    return out


# ── what came back ──────────────────────────────────────────────────────────

def reached(workdir):
    """How much of the load the solver reached (1.0 all of it), from `job.sta`."""
    try:
        with open(os.path.join(workdir, "job.sta"), encoding="utf-8", errors="replace") as handle:
            rows = [r.split() for r in handle]
    except OSError:
        return 0.0
    done = [r for r in rows if len(r) == 7 and r[0].isdigit() and not r[2].endswith("U")]
    try:
        return float(done[-1][4]) if done else 0.0
    except ValueError:
        return 0.0


_PAIR = re.compile(
    r"statistics for slave set CS(\d+), master set CM\d+ and time\s+(\S+)(.*?)"
    r"area,\s+normal force[^\n]*\n\s*\n\s*(\S+)\s+(\S+)\s+(\S+)", re.S)


def pair_forces(dat, count):
    """Per pair (closed area mm2, normal force N, shear force N, the force vector on it) at the
    end of the load; None for a pair ccx printed nothing of."""
    out = [None] * count
    for m in _PAIR.finditer(dat):
        rows = [line.split() for line in m.group(3).splitlines()]
        vector = next(([float(v) for v in r[:3]] for r in rows if len(r) == 6), [0.0] * 3)
        area, normal, shear = (float(m.group(k)) for k in (4, 5, 6))
        # an open pair is printed as area 0 and NaN forces
        out[int(m.group(1))] = (area, -normal, shear, vector) if area > 0 and normal == normal \
            else (0.0, 0.0, 0.0, [0.0] * 3)
    return out


def node_normals(mesh, tris):
    """{node: the mean unit normal of the triangles *tris* round it}, away from the solid."""
    from . import fem
    sides = fem.element_faces(mesh, tris)
    out: dict = {}
    for t in tris:
        a, b, c = (mesh.nodes[i] for i in mesh.tris[t][:3])
        area, n = fem.tri_area_normal(a, b, c)
        apex = next(mesh.nodes[i] for i in mesh.tets[sides[t][0][0]][:4]
                    if i not in mesh.tris[t][:3])
        sign = -1.0 if sum(n[k] * (apex[k] - a[k]) for k in range(3)) > 0 else 1.0
        for i in mesh.tris[t]:
            v = out.setdefault(i, [0.0, 0.0, 0.0])
            for k in range(3):
                v[k] += sign * area * n[k]
    for v in out.values():
        size = math.sqrt(sum(c * c for c in v)) or 1.0
        v[:] = [c / size for c in v]
    return out


def shift(mesh, tris, clearance):
    """Move the nodes of *tris* along their normals: in for a gap, out for an interference."""
    for i, n in node_normals(mesh, tris).items():
        mesh.nodes[i] = tuple(p - clearance * c for p, c in zip(mesh.nodes[i], n))


def is_flat(mesh, tris):
    from . import fem
    rows = [fem.tri_area_normal(*(mesh.nodes[i] for i in mesh.tris[t][:3]))[1] for t in tris]
    return all(abs(sum(a * b for a, b in zip(rows[0], n))) > 1 - 1e-6 for n in rows)


def added_up(mesh, tris, tractions):
    """(normal force, friction force) of a CURVED side: the pressure and the shear added up
    over its triangles however they face. ccx prints the resultant, which over a whole shaft
    is nothing at all. A quadratic triangle's edge middles integrate it."""
    from . import fem
    push = drag = 0.0
    for t in tris:
        third = fem.tri_area(mesh.tris[t], mesh.nodes) / 3.0
        for i in mesh.tris[t][3:]:
            push += third * max(0.0, tractions[i][0])
            drag += third * tractions[i][1]
    return push, drag


def tractions(mesh, tris, stresses):
    """{node: (pressure, shear)} over the triangles *tris*: -n . s . n of the solid's own stress, n the
    node's mean normal. Read from the solid and not from ccx's contact springs, whose single
    points scatter."""
    out = {}
    for i, (x, y, z) in node_normals(mesh, tris).items():
        xx, yy, zz, xy, yz, zx = stresses[i]
        pull = (xx * x + xy * y + zx * z, xy * x + yy * y + yz * z, zx * x + yz * y + zz * z)
        along = pull[0] * x + pull[1] * y + pull[2] * z
        out[i] = (-along, math.sqrt(max(0.0, sum(c * c for c in pull) - along * along)))
    return out


def closed_triangles(mesh, tris, pressure):
    top = max(pressure.values(), default=0.0)
    if top <= 0:
        return []
    return [t for t in tris
            if sum(pressure[i] for i in mesh.tris[t][3:]) / 3.0 > CLOSED * top]


def slid(mesh, pair, u, pull):
    """The farthest (mm) a pressed node of the slave slid along the master, against the node
    of it nearest."""
    import numpy as np
    top = max((p for p, _ in pull.values()), default=0.0)
    if top <= 0:
        return 0.0
    there = sorted({n for t in pair.master for n in mesh.tris[t]})
    at, moved = np.asarray([mesh.nodes[n] for n in there], float), np.asarray([u[n] for n in there])
    normals, far = node_normals(mesh, pair.slave), 0.0
    for n, (p, _) in pull.items():
        if p > CLOSED * top:
            k = int(np.argmin(np.linalg.norm(at - np.asarray(mesh.nodes[n], float), axis=1)))
            d = np.asarray(u[n], float) - moved[k]
            d = d - float(d @ np.asarray(normals[n])) * np.asarray(normals[n])
            far = max(far, float(np.linalg.norm(d)))
    return far


def rim(mesh, tris):
    """The nodes on the edge of the patch of triangles *tris*."""
    count: dict = {}
    for t in tris:
        a, b, c, ab, bc, ca = mesh.tris[t]
        for edge in ((a, b, ab), (b, c, bc), (c, a, ca)):
            count.setdefault(edge[2], []).append(edge)
    return {n for edges in count.values() if len(edges) == 1 for n in edges[0]}


def spring_loads(contacts, u):
    """[(body names, the sum of |force| on its weak springs, the net force on the body)]."""
    out = []
    for name, nodes, k in contacts.springs:
        rows = [[-k / len(nodes) * c for c in u[n]] for n in nodes]
        out.append((name, sum(math.sqrt(sum(c * c for c in r)) for r in rows),
                    [sum(r[d] for r in rows) for d in range(3)]))
    return out
