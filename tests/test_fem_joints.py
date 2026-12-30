"""The arithmetic of a joint between two meshed bodies (`kernel/athena_kernel/fem_joints.py`;
docs/sim/fem-joints.md), tested on any machine with numpy (one section wants gmsh and ccx, and says
SKIP without them).

What is pinned:

  * a side's average motion reads a rigid motion EXACTLY: the translation at the point and
    the rotation, whatever the point, and faces lying in a line are refused;
  * a joint's equations are zero for a motion the joint allows and not for one it stops;
  * the equations handed to CalculiX each eliminate a dof of their own, that no support
    holds and no other equation has (ccx refuses or silently misreads the rest);
  * a ccx that prints no force at a joint's held node (2.22, on Windows) is given a stiff
    spring there and its stretch is read: the same loads, on the real ccx where there is one;
  * a stiffness is written with a decimal point (ccx 2.23 read `500000` as no data);
  * counting what rigid pieces can still do: a pinned arm swings, a held one does not, a
    pinned triangle stands, three pins in a line move by a hair;
  * what `joints` may say, and that a stiffness with no source is a guess that is used.
"""
import importlib
import importlib.util
import math
import os
import subprocess
import sys
import tempfile

from _harness import ROOT, check, report, section

import kernel_client

try:
    np = importlib.import_module("numpy")       # MuJoCo brings it; the kernel has its own
except ImportError:
    print("SKIP  numpy is not installed here")
    raise SystemExit(0)

_spec = importlib.util.spec_from_file_location(
    "athena_kernel", ROOT / "kernel" / "athena_kernel" / "__init__.py",
    submodule_search_locations=[str(ROOT / "kernel" / "athena_kernel")])
_pkg = importlib.util.module_from_spec(_spec)
sys.modules["athena_kernel"] = _pkg
_spec.loader.exec_module(_pkg)
fem = importlib.import_module("athena_kernel.fem")
fj = importlib.import_module("athena_kernel.fem_joints")

NODES, TRIS = [], []


def raises(kind, fn, *args):
    try:
        fn(*args)
    except kind:
        return True
    return False


def patch(x, size=4.0, n=3):
    """The 6-node triangles of a square in the plane x, its nodes added to NODES."""
    at, first = {}, len(TRIS)

    def node(i, j):
        if (i, j) not in at:
            at[(i, j)] = len(NODES)
            NODES.append((x, size * i / (2 * n) - size / 2, size * j / (2 * n) - size / 2))
        return at[(i, j)]
    for i in range(0, 2 * n, 2):
        for j in range(0, 2 * n, 2):
            for a, b, c in (((i, j), (i + 2, j), (i + 2, j + 2)), ((i, j), (i + 2, j + 2), (i, j + 2))):
                mids = [((p[0] + q[0]) // 2, (p[1] + q[1]) // 2) for p, q in ((a, b), (b, c), (c, a))]
                TRIS.append(tuple(node(*p) for p in (a, b, c, *mids)))
    return TRIS[first:]


ONE, TWO = patch(10.0), patch(10.5)
P = (10.2, 0.3, -0.4)


def rigid(t, w, about, nodes=NODES):
    return [tuple(np.asarray(t, float) + np.cross(w, np.asarray(p, float) - about)) for p in nodes]


section("the average motion of a side")
one, two = fj.side(ONE, NODES, P), fj.side(TWO, NODES, P)
T, W = (0.1, -0.2, 0.3), (0.01, 0.02, -0.03)
u = np.asarray(rigid(T, W, P))[one.nodes].ravel()
got = one.matrix @ u
check("reads a rigid motion exactly: the translation at the point, and the rotation",
      np.allclose(got, [*T, *W], atol=1e-12), got.tolist())
check("faces that lie in a line cannot say a rotation",
      raises(ValueError, fj.side, [(0, 1, 2, 3, 4, 5)],
             [(k, 0, 0) for k in range(6)], (0, 0, 0)))
big = patch(50.0, 40.0, 12)
many = fj.side(big, NODES, (50, 0, 0))
u = np.asarray(rigid(T, W, (50, 0, 0)))[many.nodes].ravel()
check("a large face keeps a bounded number of nodes and still reads it exactly",
      len(many.nodes) == fj.MAX_NODES and np.allclose(many.matrix @ u, [*T, *W], atol=1e-12),
      len(many.nodes))

section("a joint's equations")
hinge = fj.states("revolute", {"as": "free", "rot": None, "lin": None})
check("a free revolute lets go of turning about its axis only",
      hinge == ["tied"] * 5 + ["free"], hinge)
check("a slider of sliding, a cylindrical of both, a ball of every turn",
      [[c for c, s in enumerate(fj.states(m, {"as": "free", "rot": None, "lin": None}))
        if s == "free"] for m in ("slider", "cylindrical", "ball")] == [[2], [2, 5], [3, 4, 5]])
AXIS = (0.0, 0.6, 0.8)
tie = fj.make_tie("elbow", one, two, P, AXIS, hinge)
turned = [(0.0, 0.0, 0.0)] * len(NODES)
for k, v in enumerate(rigid((0, 0, 0), 0.02 * np.asarray(AXIS), P)):
    if k in one.nodes:
        turned[k] = v
moved = fj.relative(tie, turned)
check("turning the moving side about the axis moves nothing but the sixth",
      np.allclose(moved, [0, 0, 0, 0, 0, 0.02], atol=1e-12), moved)
kept = {(n, d) for n in two.nodes for d in (1, 2, 3)}
eqs, own = fj.equations([tie], kept, {}, len(NODES))
first = [eq[0][0] for eq in eqs]
check("five equations for five motions stopped, each with a node of its own",
      len(eqs) == 5 and [o[2] for o in own] == list(range(len(NODES), len(NODES) + 5)))
check("each eliminates a dof no support holds and no other equation has",
      not set(first) & kept and all(first[i] not in [k for k, _ in eq] for i in range(5)
                                    for j, eq in enumerate(eqs) if j != i), first)
gone = max(abs(sum(a * (turned[n][d - 1] if n < len(NODES) else 0.0) for (n, d), a in eq))
           for eq in eqs)
check("what the hinge allows satisfies every one, with the own nodes still", gone < 1e-12, gone)
check("with both sides held there is nothing to eliminate: said, not a bad deck",
      raises(ValueError, fj.equations, [tie], kept | {(n, d) for n in one.nodes for d in (1, 2, 3)},
             {}, len(NODES)))
sprung = fj.make_tie("elbow", one, two, P, AXIS, fj.states(
    "revolute", {"as": "held", "rot": (500.0, "brief", ""), "lin": None}))
lines, own, _ = fj.deck_lines([sprung], set(), {}, len(NODES), 7)
at = next(i for i, line in enumerate(lines) if line.startswith("*SPRING"))
check("a stiffness (N m/rad to N mm/rad) is written with a decimal point",
      "." in lines[at + 2] and float(lines[at + 2]) == 5e5, lines[at:at + 3])
check("the held own nodes are held in the first dof too, the sprung one is not",
      sum(line.endswith(", 1, 3") for line in lines) == 5
      and sum(line.endswith(", 2, 3") for line in lines) == 1)

section("what rigid pieces can still do")
GROUND = {0: [((0, y, z), d) for y in (-1, 1) for z in (-1, 1) for d in (1, 2, 3)]}


def pins(points, states, pairs, supports=GROUND, pieces=2):
    ties = [fj.Tie(f"j{k}", None, None, p, fj.frame((0, 1, 0)), s)
            for k, (p, s) in enumerate(zip(points, states))]
    of = {(k, side): pairs[k][i] for k in range(len(pairs)) for i, side in enumerate(("moving", "fixed"))}
    found = fj.motions(pieces, supports, ties, of, (50, 0, 0), 60.0)
    return len(found), fj.moving_joints(found, ties, of, (50, 0, 0), 60.0)


HELD = ["tied"] * 6
check("an arm on a free pin swings: one motion, that joint",
      pins([(10, 0, 0)], [hinge], [(1, 0)]) == (1, ["j0"]))
check("held, or on a spring, it does not",
      pins([(10, 0, 0)], [HELD], [(1, 0)]) == (0, [])
      and pins([(10, 0, 0)], [["tied"] * 5 + [100.0]], [(1, 0)]) == (0, []))
check("two arms, two free pins: two motions and both named",
      pins([(10, 0, 0), (60, 0, 0)], [hinge] * 2, [(1, 0), (2, 1)], pieces=3) == (2, ["j0", "j1"]))
three = [(0, 0, 0), (50, 0, 30), (100, 0, 0)]
check("two bars pinned to each other and to the ground stand as a triangle",
      pins(three, [hinge] * 3, [(1, 0), (2, 1), (2, 0)], pieces=3) == (0, []))
check("in a straight line the middle pin can move by a hair",
      pins([(0, 0, 0), (50, 0, 0), (100, 0, 0)], [hinge] * 3, [(1, 0), (2, 1), (2, 0)],
           pieces=3)[0] == 1)
check("a body nothing holds has six motions and no joint to blame",
      pins([], [], [], pieces=2) == (6, []))

section("what `joints` may say")
said = fj.parse_joints({"a": "free", "b": {"stiffness_nm_per_rad": 5}, "c": "welded"})
check("a word, or a stiffness which is held by a spring",
      said["a"]["as"] == "free" and said["b"]["as"] == "held" and said["b"]["rot"][0] == 5)
check("a stiffness with no source is used as the caller's own estimate",
      said["b"]["rot"][1] == "guess", said["b"])
for bad in ("free", {"a": "loose"}, {"a": {"way": "free"}}, {"a": {"as": "free",
            "stiffness_nm_per_rad": 3}}, {"a": 3}, {"a": {"faces": ["x"]}}):
    check(f"{bad!r} is answered in words", raises(ValueError, fj.parse_joints, bad))
check("a frame is right-handed on its axis",
      all(abs(np.linalg.det(np.asarray(fj.frame(a))) - 1) < 1e-12
          and math.isclose(np.dot(fj.frame(a)[2], a), math.dist(a, (0, 0, 0)))
          for a in ((1, 0, 0), (0, -1, 0), (0.3, 0.4, 2))))

section("a ccx that prints no force at a joint's held node")
stiff = fj.stiff_springs([sprung], NODES, 2e5)
lines, own, _ = fj.deck_lines([sprung], set(), {}, len(NODES), 7, stiff)
springs = [float(lines[k + 2]) for k, line in enumerate(lines) if line.startswith("*SPRING")]
check("every held motion has a stiff spring, the stated one keeps its own",
      len(springs) == 6 and min(springs[:5]) >= fj.HELD_BY * 2e5 and springs[5] == 5e5, springs)
b = fem.Boundary(fixed=set(), ties=[sprung], by_springs=True, own=own)
n = len(NODES)
dat = " displacements (vx,vy,vz) for set NJOINT and time  0.1000000E+01\n\n" + "".join(
    f"{n + 1 + k:10d} {1e-9 * (k + 1):.6E}  0.000000E+00  0.000000E+00\n" for k in range(6))
row = fem.joint_loads(dat, b, n, [(0.0, 0.0, 0.0)] * n, {})[0]
check("its load is the stiffness times the stretch, against it",
      all(math.isclose(row[k], -stiff[0][k] * 1e-9 * (k + 1), rel_tol=1e-6) for k in range(5)), row)

folder = kernel_client.find_kernel()
for tool, var in (("gmsh", "AI_CAD_GMSH"), ("ccx", "AI_CAD_CCX")):
    beside = [folder.parent / name for name in fem.tool_names(tool)] if folder else []
    if fem.find_tool(tool) is None and any(p.is_file() for p in beside):
        os.environ[var] = str(next(p for p in beside if p.is_file()))
if fem.find_tool("gmsh") is None or fem.find_tool("ccx") is None:
    print("SKIP  gmsh and ccx are not both here: the two ways are not compared")
else:
    # a bar in two halves, 0.5 mm apart, joined by a joint held in all six motions
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "two.geo"), "w", encoding="utf-8") as handle:
            handle.write('SetFactory("OpenCASCADE");\nBox(1) = {0, -5, -5, 40, 10, 10};\n'
                         "Box(2) = {40.5, -5, -5, 40, 10, 10};\nMesh.MshFileVersion = 2.2;\n"
                         "Mesh.SaveAll = 1;\nMesh.ElementOrder = 2;\nMesh.MeshSizeMax = 5;\n")
        subprocess.run([fem.find_tool("gmsh"), "two.geo", "-3", "-o", "two.msh", "-format", "msh2",
                        "-v", "1"], cwd=tmp, check=True, capture_output=True, timeout=120)
        with open(os.path.join(tmp, "two.msh"), encoding="utf-8") as handle:
            mesh = fem.parse_msh2(handle.read())

        def face(x):
            return [t for t in mesh.tris if all(abs(mesh.nodes[k][0] - x) < 1e-6 for k in t)]
        middle = (40.25, 0.0, 0.0)
        tie = fj.make_tie("j", fj.side(face(40.5), mesh.nodes, middle),
                          fj.side(face(40.0), mesh.nodes, middle), middle, (0, 1, 0), ["tied"] * 6)
        tip = min(range(len(mesh.nodes)), key=lambda k: math.dist(mesh.nodes[k], (80.5, 5, 5)))
        push = (30.0, -20.0, 50.0)
        fixed = {k for t in face(0.0) for k in t}
        got, sound = {}, fem.RF_SOUND
        for way, version in (("as this ccx is", sound), ("by springs", (99, 0))):
            fem.RF_SOUND = version
            got[way] = fem.solve(mesh, fem.Boundary(fixed=fixed, forces={tip: push}, ties=[tie]),
                                 fem.Material(2e5, 0.3), tmp, 60)
        fem.RF_SOUND = sound
    e1, e2, axis = tie.frame
    for way, f in got.items():
        force = [sum(f.joint_loads[0][c] * d[k] for c, d in enumerate((e1, e2, axis)))
                 for k in range(3)]
        check(f"{way}: the joint carries the load put on the far half, sign and all",
              all(abs(a + p) < 1e-3 for a, p in zip(force, push)), force)
        check(f"{way}: and the support's reaction is that load",
              all(abs(a + p) < 1e-3 for a, p in zip(f.reaction, push)), f.reaction)
    one_way, other = got.values()
    size = max(map(abs, one_way.joint_loads[0]))
    check("the six loads are the same both ways, to 1e-5 of the largest",
          all(abs(a - c) < 1e-5 * size for a, c in zip(one_way.joint_loads[0], other.joint_loads[0])),
          (one_way.joint_loads[0], other.joint_loads[0]))
    check("and the part bends the same", math.dist(one_way.u[tip], other.u[tip])
          < 1e-4 * math.dist(one_way.u[tip], (0, 0, 0)), (one_way.u[tip], other.u[tip]))

raise SystemExit(report(min_checks=29))
