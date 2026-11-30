"""Linear-static finite elements, by two SEPARATE PROGRAMS on files
(GENERATIVE.md section 5, `stress`).

`gmsh` meshes a copy of a body's exact solid into second-order tetrahedra and
`ccx` (CalculiX) solves the linear-elastic problem. Both are run as child
processes on files in a temporary folder and never imported into the kernel; both
are GPL, which is why the release decision about them is the owner's
(ENGINEERING_MCP.md section 10).

THE INTERFACE IS `solve(mesh, boundary, material) -> Fields`. A different solver
(a scipy one, BSD) can replace `solve_ccx` without any other line changing: the
mesh, the boundary conditions and the material are plain data here, and so are the
fields that come back.

No FreeCAD in this file, so its arithmetic (reading a mesh, writing an input deck,
reading the results, the von Mises stress, the consistent nodal load of a face) runs
and is tested on any machine, like `structural.py`. The part that needs the kernel
(taking a body's faces and shape) is `mechanics.stress`.

Units: millimetres, newtons, megapascals, tonnes for mass (so a density is in
tonne/mm3 = g/cm3 x 1e-9), seconds, which makes N, mm and MPa consistent.
"""
import math
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field

#: Where each program is looked for, beside the kernel's own `freecadcmd` (the
#: FreeCAD bundle keeps `gmsh` and `ccx` in the same `bin/`), else on PATH.
#: `AI_CAD_GMSH` / `AI_CAD_CCX` name one explicitly.
TOOLS = {"gmsh": "AI_CAD_GMSH", "ccx": "AI_CAD_CCX"}


class Unavailable(Exception):
    """The solver cannot run here at all (a tool missing, a run that failed or
    ran out of time). The answer is NOT MEASURED, with this sentence."""


def find_tool(name: str) -> str | None:
    named = os.environ.get(TOOLS[name], "").strip()
    if named:
        return named if os.path.isfile(named) and os.access(named, os.X_OK) else None
    beside = os.path.join(os.path.dirname(os.path.realpath(sys.executable)), name)
    if os.path.isfile(beside) and os.access(beside, os.X_OK):
        return beside
    return shutil.which(name)


# ── plain data ──────────────────────────────────────────────────────────────

@dataclass
class Mesh:
    """Second-order tetrahedra. `nodes` are (x, y, z) in mm; `tets` are 10 node
    indices (0-based, gmsh's order: 4 corners, then the middles of edges 01, 12,
    20, 30, 32, 31); `tris` are the 6-node triangles on the surface (3 corners,
    then the middles of edges 01, 12, 20)."""
    nodes: list
    tets: list
    tris: list
    seconds: float = 0.0
    tool: str = ""


@dataclass
class Boundary:
    """`fixed`: node indices held in all three translations. `forces`: node index
    -> (fx, fy, fz) newtons. `gravity`: an acceleration vector in mm/s2 (needs a
    density), or None."""
    fixed: set
    forces: dict = field(default_factory=dict)
    gravity: tuple | None = None


@dataclass
class Material:
    E_mpa: float
    nu: float
    density_t_mm3: float | None = None


@dataclass
class Fields:
    """What a solve returns, per node (same order as the mesh): the displacement
    (ux, uy, uz) and the stress (sxx, syy, szz, sxy, syz, szx), the reaction
    summed over the fixed nodes, and how long the program ran."""
    u: list
    s: list
    reaction: tuple
    seconds: float = 0.0
    tool: str = ""


# ── reading what gmsh wrote ─────────────────────────────────────────────────

def parse_msh2(text: str) -> Mesh:
    """A gmsh 2.2 ASCII mesh: its nodes, 10-node tetrahedra (type 11) and 6-node
    triangles (type 9)."""
    lines = text.splitlines()
    i = 0
    nodes: list = []
    index: dict = {}
    tets: list = []
    tris: list = []
    while i < len(lines):
        tag = lines[i].strip()
        if tag == "$Nodes":
            n = int(lines[i + 1])
            for k in range(n):
                parts = lines[i + 2 + k].split()
                index[int(parts[0])] = len(nodes)
                nodes.append((float(parts[1]), float(parts[2]), float(parts[3])))
            i += n + 2
        elif tag == "$Elements":
            n = int(lines[i + 1])
            for k in range(n):
                parts = lines[i + 2 + k].split()
                kind, ntags = int(parts[1]), int(parts[2])
                ids = [index[int(p)] for p in parts[3 + ntags:]]
                if kind == 11 and len(ids) == 10:
                    tets.append(tuple(ids))
                elif kind == 9 and len(ids) == 6:
                    tris.append(tuple(ids))
            i += n + 2
        i += 1
    if not tets:
        raise Unavailable("gmsh wrote no tetrahedra (the shape is not a closed solid, or "
                          "the mesh size is too coarse for it)")
    return Mesh(nodes, tets, tris)


# ── the surface integrals a load needs ──────────────────────────────────────

def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def norm(a):
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def tri_area_normal(p0, p1, p2):
    """(area mm2, unit normal) of the triangle p0 p1 p2 (right-handed)."""
    c = cross(sub(p1, p0), sub(p2, p0))
    length = norm(c)
    if length == 0:
        return 0.0, (0.0, 0.0, 0.0)
    return length / 2.0, (c[0] / length, c[1] / length, c[2] / length)


def consistent_nodal_forces(tri6, nodes, traction):
    """The nodal forces equivalent to a UNIFORM traction (N/mm2, a vector) over
    one 6-node triangle: the corners carry none and each of the three edge
    middles carries a third of the force (the exact result for a straight-sided
    quadratic triangle). Returns {node: (fx, fy, fz)}; the sum is traction x area."""
    area, _ = tri_area_normal(nodes[tri6[0]], nodes[tri6[1]], nodes[tri6[2]])
    share = area / 3.0
    return {n: (traction[0] * share, traction[1] * share, traction[2] * share)
            for n in tri6[3:]}


def add_forces(into: dict, more: dict) -> None:
    for node, f in more.items():
        old = into.get(node, (0.0, 0.0, 0.0))
        into[node] = (old[0] + f[0], old[1] + f[1], old[2] + f[2])


# ── writing the input deck ──────────────────────────────────────────────────

#: gmsh's second-order tetrahedron to CalculiX's C3D10: the corners agree, the
#: edge middles are 4:(0,1) 5:(1,2) 6:(2,0) 7:(0,3) in both; gmsh's 8 is the edge
#: (3,2) and its 9 is (3,1), CalculiX's 9 is (1,3) and its 10 is (2,3), so the
#: last two swap.
CCX_ORDER = (0, 1, 2, 3, 4, 5, 6, 7, 9, 8)


def write_inp(mesh: Mesh, boundary: Boundary, material: Material) -> str:
    """A CalculiX deck: the mesh, one isotropic elastic material, the fixed
    nodes, the nodal forces, gravity if asked, and the output the reader needs
    (displacement and stress at every node in the `.frd`, the reaction summed
    over the fixed nodes in the `.dat`)."""
    out = ["*NODE, NSET=NALL"]
    out += [f"{i + 1}, {x:.9g}, {y:.9g}, {z:.9g}" for i, (x, y, z) in enumerate(mesh.nodes)]
    out.append("*ELEMENT, TYPE=C3D10, ELSET=EALL")
    for e, tet in enumerate(mesh.tets):
        ids = [tet[k] + 1 for k in CCX_ORDER]
        out.append(f"{e + 1}, " + ", ".join(str(n) for n in ids[:8]))
        out[-1] += ",\n" + ", ".join(str(n) for n in ids[8:])
    out.append("*MATERIAL, NAME=M")
    out.append("*ELASTIC")
    out.append(f"{material.E_mpa:.9g}, {material.nu:.9g}")
    if material.density_t_mm3 is not None:
        out.append("*DENSITY")
        out.append(f"{material.density_t_mm3:.9g}")
    out.append("*SOLID SECTION, ELSET=EALL, MATERIAL=M")
    out.append("*NSET, NSET=NFIX")
    fixed = sorted(boundary.fixed)
    for k in range(0, len(fixed), 8):
        out.append(", ".join(str(n + 1) for n in fixed[k:k + 8]))
    out.append("*BOUNDARY")
    out.append("NFIX, 1, 3")
    out.append("*STEP")
    out.append("*STATIC")
    if boundary.forces:
        out.append("*CLOAD")
        for node in sorted(boundary.forces):
            fx, fy, fz = boundary.forces[node]
            for dof, value in ((1, fx), (2, fy), (3, fz)):
                if value != 0.0:
                    out.append(f"{node + 1}, {dof}, {value:.9g}")
    if boundary.gravity is not None:
        g = norm(boundary.gravity)
        d = tuple(c / g for c in boundary.gravity)
        out.append("*DLOAD")
        out.append(f"EALL, GRAV, {g:.9g}, {d[0]:.9g}, {d[1]:.9g}, {d[2]:.9g}")
    out.append("*NODE FILE")
    out.append("U, S")
    out.append("*NODE PRINT, NSET=NFIX, TOTALS=ONLY")
    out.append("RF")
    out.append("*END STEP")
    return "\n".join(out) + "\n"


# ── reading what ccx wrote ──────────────────────────────────────────────────

def _frd_block(lines, name, width):
    """{node (1-based): [values]} of the result block called *name* in an ASCII
    `.frd`: records are ` -1`, the node in 10 characters, then 12 characters a value."""
    out: dict = {}
    on = False
    for line in lines:
        if line.startswith(" -4"):
            on = line.split()[1] == name
        elif on and line.startswith(" -1"):
            node = int(line[3:13])
            vals = [float(line[13 + 12 * k:25 + 12 * k]) for k in range(width)
                    if line[13 + 12 * k:25 + 12 * k].strip()]
            out[node] = vals
        elif on and line.startswith(" -3"):
            on = False
    return out


def parse_frd(text: str, n_nodes: int):
    """(u, s): per node (0-based order) the displacement (3) and stress (6:
    sxx syy szz sxy syz szx). A block that is missing is an `Unavailable`."""
    lines = text.splitlines()
    disp = _frd_block(lines, "DISP", 3)
    stress = _frd_block(lines, "STRESS", 6)
    if len(disp) < n_nodes or len(stress) < n_nodes:
        raise Unavailable("ccx's result file holds no displacement or stress for the "
                          "whole mesh (the solve did not finish)")
    u = [tuple(disp[i + 1]) for i in range(n_nodes)]
    s = [tuple(stress[i + 1]) for i in range(n_nodes)]
    return u, s


_TOTAL = re.compile(r"total force \(fx,fy,fz\)[^\n]*\n\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)")


def parse_dat_reaction(text: str):
    """The reaction (fx, fy, fz) summed over the fixed nodes, from the `.dat`."""
    found = _TOTAL.search(text)
    if not found:
        raise Unavailable("ccx printed no reaction force for the fixed nodes")
    return tuple(float(found.group(k)) for k in (1, 2, 3))


def von_mises(s) -> float:
    """The von Mises stress of (sxx, syy, szz, sxy, syz, szx)."""
    sxx, syy, szz, sxy, syz, szx = s
    return math.sqrt(max(0.0, 0.5 * ((sxx - syy) ** 2 + (syy - szz) ** 2 + (szz - sxx) ** 2)
                         + 3.0 * (sxy * sxy + syz * syz + szx * szx)))


# ── running the two programs ────────────────────────────────────────────────

def _run(argv, cwd, limit_s, what):
    started = time.monotonic()
    env = dict(os.environ)
    env.setdefault("OMP_NUM_THREADS", "4")
    try:
        done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=max(1.0, limit_s),
                              stdin=subprocess.DEVNULL, env=env)
    except subprocess.TimeoutExpired:
        raise Unavailable(f"{what} did not finish inside its time limit ({limit_s:.0f} s)") from None
    except OSError as exc:
        raise Unavailable(f"{what} could not be started: {exc}") from None
    return done, time.monotonic() - started


def mesh_gmsh(brep_path: str, mesh_mm: float, workdir: str, limit_s: float) -> Mesh:
    """Mesh the solid in *brep_path* with `gmsh` into second-order tetrahedra of
    about *mesh_mm*. Needs a closed solid."""
    exe = find_tool("gmsh")
    if exe is None:
        raise Unavailable("`gmsh` was not found beside the kernel or on PATH (it is not "
                          "installed here, or was stripped from this build)")
    geo = os.path.join(workdir, "model.geo")
    with open(geo, "w", encoding="utf-8") as handle:
        handle.write(f'Merge "{brep_path}";\n'
                     f"Mesh.MshFileVersion = 2.2;\nMesh.SaveAll = 1;\nMesh.ElementOrder = 2;\n"
                     f"Mesh.MeshSizeMax = {mesh_mm:.9g};\nMesh.MeshSizeMin = {mesh_mm / 4:.9g};\n"
                     f"Mesh.MeshSizeExtendFromBoundary = 1;\nMesh.Algorithm3D = 1;\n")
    msh = os.path.join(workdir, "model.msh")
    done, seconds = _run([exe, geo, "-3", "-o", msh, "-format", "msh2", "-v", "1"],
                         workdir, limit_s, "gmsh")
    if done.returncode != 0 or not os.path.isfile(msh):
        tail = (done.stdout + done.stderr).strip().splitlines()[-2:]
        raise Unavailable("gmsh could not mesh the shape: " + (" ".join(tail) or "no message"))
    with open(msh, encoding="utf-8") as handle:
        mesh = parse_msh2(handle.read())
    mesh.seconds, mesh.tool = seconds, "gmsh"
    return mesh


def solve_ccx(mesh: Mesh, boundary: Boundary, material: Material, workdir: str,
              limit_s: float) -> Fields:
    """`solve(mesh, boundary, material) -> Fields` by CalculiX."""
    exe = find_tool("ccx")
    if exe is None:
        raise Unavailable("`ccx` (CalculiX) was not found beside the kernel or on PATH (it is "
                          "not installed here, or was stripped from this build)")
    with open(os.path.join(workdir, "job.inp"), "w", encoding="utf-8") as handle:
        handle.write(write_inp(mesh, boundary, material))
    done, seconds = _run([exe, "-i", "job"], workdir, limit_s, "ccx")
    frd, dat = os.path.join(workdir, "job.frd"), os.path.join(workdir, "job.dat")
    if done.returncode != 0 or not os.path.isfile(frd):
        tail = [ln for ln in (done.stdout + done.stderr).splitlines() if ln.strip()][-3:]
        raise Unavailable("ccx could not solve it: " + (" | ".join(t.strip() for t in tail)
                                                          or "no message"))
    with open(frd, encoding="utf-8", errors="replace") as handle:
        u, s = parse_frd(handle.read(), len(mesh.nodes))
    with open(dat, encoding="utf-8", errors="replace") as handle:
        reaction = parse_dat_reaction(handle.read())
    return Fields(u, s, reaction, seconds, "ccx")


def solve(mesh: Mesh, boundary: Boundary, material: Material, workdir: str,
          limit_s: float) -> Fields:
    """The one door a caller uses; a different solver replaces `solve_ccx` here."""
    return solve_ccx(mesh, boundary, material, workdir, limit_s)
