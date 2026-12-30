"""The arithmetic of a JOINT between two meshed bodies (docs/sim/fem-joints.md), for
`stress`, `modal` and `buckling`. No FreeCAD in this file (numpy only), so it runs and is
tested on any machine, like `fem.py`; which faces carry a joint is `fem_pose.py`'s.

A joint record says what two parts may do to each other: a revolute turns about its axis,
a slider slides along it, a cylindrical does both, a ball swivels. In a finite-element
model the two bodies are then not joined where they touch. Each side has the faces that
CARRY the joint, and the side's motion at the joint is the AVERAGE motion of those faces:

    U     = the area average of u, taken at a point p on the axis
    theta = the rotation that best fits u over the faces (area-weighted least squares)

both linear in the nodes' displacements. The joint is then up to six linear equations,
(U, theta) of the moving side minus (U, theta) of the other side = 0, in the joint's own
frame (two directions across the axis, one along it), leaving out what the joint lets go.
An average adds no stiffness to a bore (the faces may still deform; a rigid coupling
would not let them), and its force is spread over the faces as a uniform plus a linearly
varying traction: right for what crosses the joint, not for the pressure of a pin on its
hole.

In CalculiX each equation is an *EQUATION whose last term is a node of its own that is
held still (*BOUNDARY), so the force on that node is what the joint carries; a stated
stiffness puts a SPRING1 there instead. A ccx before 2.23 prints 0 for that force (Windows'
FreeCAD 1.1.4 brings 2.22), so there a very stiff SPRING1 holds it and its stretch is read.
*EQUATION, *BOUNDARY and SPRING1 were each run in *STATIC, *FREQUENCY and *BUCKLE on ccx
2.23 before they were used here.
"""
import math
from dataclasses import dataclass, field

#: The six relative motions of a joint, in its own frame: translations along e1, e2 and
#: the axis, then rotations about them. What each kind of joint leaves free.
FREE = {"revolute": (5,), "slider": (2,), "cylindrical": (2, 5), "ball": (3, 4, 5),
        "rigid": ()}
WAYS = ("free", "held", "welded")
#: At most this many nodes carry one side of a joint. Every node of both sides is in every
#: equation, and ccx's time to set the matrix up grows with the CUBE of them: measured on
#: 3,543 elements, 0.5 s at 40 nodes a side, 0.6 s at 90, 1.7 s at 150, 3.8 s at 203, 15 s
#: at 320, 59 s at 430. A side with more keeps these, spread evenly, each with the area
#: nearest it.
MAX_NODES = 90
#: An equation's coefficient smaller than this (against its largest) is left out.
TINY = 1e-12
#: How much stiffer than the joint's own size of material a spring standing for "held still"
#: is (`stiff_springs`). Measured on ccx 2.22 against 2.24's own reactions, see fem-joints.md.
HELD_BY = 1e5


@dataclass
class Side:
    """One side of a joint on the mesh: its nodes, and the 6 x 3n matrix that reads
    (U, theta) in world axes from their displacements."""
    nodes: list
    matrix: object


@dataclass
class Tie:
    """One joint as the solver gets it. `state` is per relative motion: "tied", "free" or a
    stiffness (N/mm, N mm/rad). `moving` minus `fixed` is the relative motion."""
    name: str
    moving: Side
    fixed: Side
    point: tuple
    frame: tuple                    # (e1, e2, axis), world unit vectors
    state: list
    rows: list = field(default_factory=list)     # [(component, {(node, dof): coefficient})]


# ── what the caller says of a joint ─────────────────────────────────────────

def parse_joints(joints):
    """{joint: {as, faces, stiffness_rot, stiffness_lin}} from `joints`; each stiffness is
    (number, tag, text). ValueError in words for a shape it cannot read."""
    from .stress_inputs import stated
    if joints in (None, {}, []):
        return {}
    if not isinstance(joints, dict):
        raise ValueError('`joints` is {joint name: "free" | "held" | "welded" | {as, faces, '
                         'stiffness_nm_per_rad, stiffness_n_per_mm, source}}')
    out = {}
    for name, spec in joints.items():
        label = f"joints[{name!r}]"
        if isinstance(spec, str):
            spec = {"as": spec}
        if not isinstance(spec, dict):
            raise ValueError(f'{label} is "free" (a pin: it turns or slides freely), "held" (its '
                             f'motor or lock holds it) or "welded", or an object with `as`')
        allowed = ("as", "faces", "stiffness_nm_per_rad", "stiffness_n_per_mm", "source",
                   "stiffness_source")
        extra = sorted(set(spec) - set(allowed))
        if extra:
            raise ValueError(f"{label} has no field {extra[0]!r}; its fields are "
                             f"{', '.join(allowed)}")
        src = spec.get("stiffness_source") or spec.get("source")
        rot = lin = None
        if spec.get("stiffness_nm_per_rad") is not None:
            rot = stated(spec["stiffness_nm_per_rad"], src, f"{label}.stiffness_nm_per_rad",
                         "N m/rad")
        if spec.get("stiffness_n_per_mm") is not None:
            lin = stated(spec["stiffness_n_per_mm"], src, f"{label}.stiffness_n_per_mm", "N/mm")
        way = spec.get("as", "held" if rot or lin else None)
        if way not in WAYS:
            raise ValueError(f'{label} is "free", "held" or "welded", not {way!r}')
        if (rot or lin) and way != "held":
            raise ValueError(f'{label} states a stiffness, which is a joint "held" by a spring, '
                             f'not {way!r}')
        faces = spec.get("faces")
        faces = [faces] if isinstance(faces, str) else list(faces or [])
        if not all(isinstance(f, str) for f in faces):
            raise ValueError(f"{label}.faces is a list of face selectors, each with its body: "
                             f"\"Arm:faces(...)\"")
        out[name] = {"as": way, "faces": faces, "rot": rot, "lin": lin}
    return out


def states(motion, spec):
    """The state of the six relative motions of a joint of this *motion* used as *spec*;
    ValueError for a stiffness against a motion the joint does not have."""
    for key, name, unit, ways in (("rot", "stiffness_nm_per_rad", "turn", (3, 4, 5)),
                                  ("lin", "stiffness_n_per_mm", "slide", (0, 1, 2))):
        if spec[key] is not None and not set(ways) & set(FREE[motion]):
            other = {"rot": "stiffness_n_per_mm", "lin": "stiffness_nm_per_rad"}[key]
            raise ValueError(f"`{name}` is against a {unit}, and a {motion} joint does not {unit}: "
                             f"state `{other}`, or \"held\" alone for one held rigidly")
    out = ["tied"] * 6
    for c in FREE[motion]:
        if spec["as"] == "free":
            out[c] = "free"
        elif c >= 3 and spec["rot"] is not None:
            out[c] = spec["rot"][0] * 1000.0        # N m/rad to N mm/rad
        elif c < 3 and spec["lin"] is not None:
            out[c] = spec["lin"][0]
        elif spec["rot"] is not None or spec["lin"] is not None:
            # a cylindrical joint with one of its two motions sprung: the other is free
            out[c] = "free"
    return out


# ── the average motion of a set of faces ────────────────────────────────────

def _skew(r):
    return ((0.0, -r[2], r[1]), (r[2], 0.0, -r[0]), (-r[1], r[0], 0.0))


def side(tris, nodes, p):
    """The `Side` of the surface triangles *tris* (6 nodes each) about the point *p*;
    ValueError when they cannot say a rotation (too few, or all in a line)."""
    import numpy as np

    from . import fem
    share: dict = {}
    for ids in tris:
        # an integral over a 6-node triangle by its three edge middles: exact for what a
        # quadratic displacement averages to, and the nodes a uniform traction loads
        a = fem.tri_area(ids, nodes)
        for n in ids[3:]:
            share[n] = share.get(n, 0.0) + a / 3
    if len(share) > MAX_NODES:
        share = _thinned(share, nodes)
    p = np.asarray(p, float)
    ids = sorted(share)
    if len(ids) < 3:
        raise ValueError("too few nodes")
    read, rigid = np.zeros((6, 3 * len(ids))), np.zeros((3 * len(ids), 6))
    for k, n in enumerate(ids):
        at = slice(3 * k, 3 * k + 3)
        off = np.asarray(_skew(np.asarray(nodes[n], float) - p))
        read[:3, at] = share[n] * np.eye(3)
        read[3:, at] = share[n] * off
        rigid[at, :3] = np.eye(3)
        rigid[at, 3:] = -off
    gram = read @ rigid
    # translations and rotations differ by a length squared: judged apart from the units
    size = math.sqrt(max(1e-30, np.trace(gram[3:, 3:]) / max(1e-30, np.trace(gram[:3, :3]))))
    scale = np.array([1.0] * 3 + [1.0 / size] * 3)
    if np.linalg.cond(scale[:, None] * gram * scale[None, :]) > 1e8:
        raise ValueError("the faces lie in a line")
    return Side(ids, np.linalg.solve(gram, read))


def _thinned(share, nodes):
    """`MAX_NODES` of the nodes of *share* {node: area}, each the farthest from those taken
    before it, with the area of every node nearest to it."""
    import numpy as np
    ids = sorted(share)
    at = np.asarray([nodes[n] for n in ids], float)
    first = int(np.argmin(np.linalg.norm(at - at.mean(axis=0), axis=1)))
    gap = np.linalg.norm(at - at[first], axis=1)
    owner, taken = np.zeros(len(ids), int), [first]
    while len(taken) < MAX_NODES:
        k = int(np.argmax(gap))
        d = np.linalg.norm(at - at[k], axis=1)
        owner[d < gap] = len(taken)
        gap = np.minimum(gap, d)
        taken.append(k)
    out: dict = {}
    for i, n in enumerate(ids):
        kept = ids[taken[owner[i]]]
        out[kept] = out.get(kept, 0.0) + share[n]
    return out


def frame(axis):
    """(e1, e2, axis): a right-handed frame on a unit axis."""
    n = math.sqrt(sum(c * c for c in axis))
    a = tuple(c / n for c in axis)
    ref = (1.0, 0.0, 0.0) if abs(a[0]) < 0.9 else (0.0, 1.0, 0.0)
    e2 = _cross(a, ref)
    n = math.sqrt(sum(c * c for c in e2))
    e2 = tuple(c / n for c in e2)
    return _cross(e2, a), e2, a


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def make_tie(name, moving, fixed, point, axis, state):
    """The `Tie` of two sides, with its equations before any elimination."""
    import numpy as np
    axes = frame(axis)
    turn = np.zeros((6, 6))
    turn[:3, :3] = turn[3:, 3:] = np.asarray(axes)
    tie = Tie(name, moving, fixed, tuple(point), axes, list(state))
    a, b = turn @ moving.matrix, turn @ fixed.matrix
    for c in range(6):
        row: dict = {}
        for part, sign, m in ((moving, 1.0, a), (fixed, -1.0, b)):
            for k, n in enumerate(part.nodes):
                for d in range(3):
                    row[(n, d + 1)] = row.get((n, d + 1), 0.0) + sign * m[c, 3 * k + d]
        tie.rows.append((c, row))
    return tie


def relative(tie, u):
    """The six relative motions (mm, radians) of the joint in the displacements *u*."""
    return [sum(v * u[n][d - 1] for (n, d), v in row.items()) for _, row in tie.rows]


# ── the equations, each with a node of its own to give way ──────────────────

def equations(ties, held_dofs, loaded, first_node):
    """(equations, own nodes) of every tie together. Each equation is [((node, dof),
    coefficient)] with the dof that is eliminated first; it appears in no other equation
    (CalculiX wants that), is not held by a support and, where there is a choice, carries
    no load. An own node is (joint index, component, node index, stiffness or None): its
    dof 1 is the relative motion."""
    import numpy as np
    wanted = [(j, c, row) for j, tie in enumerate(ties) for c, row in tie.rows
              if tie.state[c] != "free"]
    if not wanted:
        return [], []
    own = [(j, c, first_node + k, None if ties[j].state[c] == "tied" else ties[j].state[c])
           for k, (j, c, _) in enumerate(wanted)]
    keys = sorted({key for _, _, row in wanted for key in row})
    at = {key: k for k, key in enumerate(keys)}
    m = np.zeros((len(wanted), len(keys) + len(wanted)))
    for r, (_, _, row) in enumerate(wanted):
        for key, v in row.items():
            m[r, at[key]] = v
        size = np.abs(m[r]).max() or 1.0
        m[r] /= size
        m[r, len(keys) + r] = -1.0 / size
    can = np.array([0.0 if key in held_dofs else 1.0 for key in keys])
    calm = np.array([0.0 if key[0] in loaded else 1.0 for key in keys])
    out, pivots = [], []
    for r in range(len(wanted)):
        size = np.abs(m[r, :len(keys)]) * can
        c = int(np.argmax(size * calm))
        if size[c] * calm[c] < 1e-2 * size.max():
            c = int(np.argmax(size))
        if can[c] == 0.0 or abs(m[r, c]) < 1e-9:
            raise ValueError(f"the joint {ties[wanted[r][0]].name!r} cannot be modelled: the faces "
                             f"that carry it are held by the supports, or by another joint, in "
                             f"the same directions")
        pivots.append(c)
        m[r] /= m[r, c]
        for q in range(len(wanted)):
            if q != r and m[q, c]:
                m[q] -= m[q, c] * m[r]
    names = keys + [(node, 1) for _, _, node, _ in own]
    for r, c in enumerate(pivots):
        big = np.abs(m[r]).max()
        rest = [k for k in np.flatnonzero(np.abs(m[r]) > TINY * big) if k != c]
        out.append([(names[c], 1.0)] + [(names[k], float(m[r, k])) for k in rest])
    return out, own


def stiff_springs(ties, nodes, e_mpa):
    """[six stiffnesses] a joint for a ccx that prints no force at a held own node
    (`fem.RF_SOUND`): HELD_BY times what a block of the stiffest material (*e_mpa*) the size
    of the joint's faces would give, so holding by it moves nothing that can be seen."""
    import numpy as np
    out = []
    for tie in ties:
        at = np.array([nodes[n] for side in (tie.moving, tie.fixed) for n in side.nodes], float)
        size = float(np.linalg.norm(at - at.mean(axis=0), axis=1).max()) or 1.0
        k = HELD_BY * e_mpa * size
        out.append([k] * 3 + [k * size * size] * 3)
    return out


def deck_lines(ties, held_dofs, loaded, n_nodes, n_elements, stiff=None):
    """The CalculiX lines of the joints, before the *STEP, the own nodes, the equations.
    *stiff* (`stiff_springs`) holds by a spring each motion that is otherwise held still."""
    eqs, own = equations(ties, held_dofs, loaded, n_nodes)
    if stiff is not None:
        own = [(j, c, node, stiff[j][c] if k is None else k) for j, c, node, k in own]
    if not own:
        return [], [], []
    out = ["*NODE, NSET=NJOINT"]
    out += [f"{node + 1}, " + ", ".join(f"{v:.9g}" for v in ties[j].point)
            for j, _, node, _ in own]
    for eq in eqs:
        out += ["*EQUATION", str(len(eq))]
        terms = [f"{n + 1}, {d}, {v:.12g}" for (n, d), v in eq]
        out += [", ".join(terms[k:k + 4]) for k in range(0, len(terms), 4)]
    out.append("*BOUNDARY")
    for _, _, node, k in own:
        out.append(f"{node + 1}, {1 if k is None else 2}, 3")
    for i, (_, _, node, k) in enumerate(own):
        if k is not None:
            out += [f"*ELEMENT, TYPE=SPRING1, ELSET=SPR{i}", f"{n_elements + i + 1}, {node + 1}",
                    # ccx 2.23 reads a stiffness with no decimal point as no data at all
                    f"*SPRING, ELSET=SPR{i}", "1", f"{k:.8E}"]
    return out, own, eqs


# ── can it move at all? ─────────────────────────────────────────────────────

def motions(pieces, supports, ties, piece_of, centre, length, shared=()):
    """The ways the pieces, taken as RIGID, can move past their supports and joints: a list
    of {piece index: six numbers} (translation, rotation x *length*, about *centre*). None left means the supports and joints hold everything.

    *pieces* how many; *supports* {piece: [(point, dof 1..3)]}; *piece_of* (tie index,
    "moving" | "fixed") -> piece; *shared* [(piece, piece, [points])] pieces that are one
    at a few points only (an edge, a corner), which turn about them. This is counting, not solving: it finds a mechanism
    before CalculiX meets a singular matrix, and says how many modes are at zero."""
    import numpy as np
    n = 6 * pieces
    k = np.zeros((n, n))
    centre = np.asarray(centre, float)

    def moves(at, d):
        """The row reading the displacement along unit *d* at *at* of a rigid piece."""
        return np.concatenate([d, np.cross(np.asarray(at, float) - centre, d) / length])

    for piece, held in supports.items():
        rows = np.array([moves(p, np.eye(3)[dof - 1]) for p, dof in held])
        if len(rows):
            s = slice(6 * piece, 6 * piece + 6)
            k[s, s] += rows.T @ rows / len(rows)
    for a, b, points in shared:
        for p in points:
            for d in np.eye(3):
                whole = np.zeros(n)
                whole[6 * a:6 * a + 6] += moves(p, d)
                whole[6 * b:6 * b + 6] -= moves(p, d)
                k += np.outer(whole, whole) / len(points)
    for j, tie in enumerate(ties):
        a, b = piece_of[(j, "moving")], piece_of[(j, "fixed")]
        for c, state in enumerate(tie.state):
            if state == "free":
                continue
            d = np.asarray(tie.frame[c % 3], float)
            row = moves(tie.point, d) if c < 3 \
                else np.concatenate([np.zeros(3), d])
            whole = np.zeros(n)
            whole[6 * a:6 * a + 6] += row
            whole[6 * b:6 * b + 6] -= row
            k += np.outer(whole, whole)
    values, vectors = np.linalg.eigh(k)
    top = max(1e-30, float(values[-1]))
    return [{q: vectors[6 * q:6 * q + 6, i] for q in range(pieces)}
            for i in range(n) if values[i] < 1e-9 * top]


def moving_joints(found, ties, piece_of, centre, length):
    """The names of the joints that move in the free motions *found* (`motions`)."""
    import numpy as np
    out = []
    for j, tie in enumerate(ties):
        a, b = piece_of[(j, "moving")], piece_of[(j, "fixed")]
        at = (np.asarray(tie.point, float) - np.asarray(centre, float)) / length
        for way in found:
            d = way[a] - way[b]
            moved = (d[:3] + np.cross(d[3:], at), d[3:])
            if any(tie.state[c] == "free"
                   and abs(float(np.dot(moved[c // 3], tie.frame[c % 3]))) > 1e-4
                   for c in range(6)):
                out.append(tie.name)
                break
    return out


def unit_length(nodes):
    """Half the diagonal of the box of *nodes*: what a rotation is scaled by."""
    lo = [min(p[k] for p in nodes) for k in range(3)]
    hi = [max(p[k] for p in nodes) for k in range(3)]
    return max(1e-6, 0.5 * math.dist(lo, hi))

