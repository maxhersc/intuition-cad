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
#: Windows (docs/WINDOWS.md; the repository's `portable.py`, which this kernel
#: code does not import): FreeCAD's archive keeps `bin\\gmsh.exe` and
#: `bin\\ccx.exe` beside `freecadcmd.exe`, and a console program started from a
#: process with no console opens a window unless told not to (CREATE_NO_WINDOW).
NO_WINDOW = {"creationflags": 0x08000000} if os.name == "nt" else {}


class Unavailable(Exception):
    """The solver cannot run here at all (a tool missing, a run that failed or
    ran out of time). The answer is NOT MEASURED, with this sentence."""


def tool_names(name: str, nt: bool | None = None) -> tuple:
    """The file names *name* may have here: `gmsh.exe` first on Windows."""
    nt = (os.name == "nt") if nt is None else nt
    return (name + ".exe", name) if nt else (name,)


def find_tool(name: str, nt: bool | None = None) -> str | None:
    named = os.environ.get(TOOLS[name], "").strip()
    if named:
        return named if os.path.isfile(named) and os.access(named, os.X_OK) else None
    folder = os.path.dirname(os.path.realpath(sys.executable))
    for candidate in tool_names(name, nt):
        beside = os.path.join(folder, candidate)
        if os.path.isfile(beside) and os.access(beside, os.X_OK):
            return beside
    return shutil.which(name)


def tool_version(exe: str) -> tuple | None:
    """(major, minor) of a ccx, from what it prints for `-v`; None when it cannot be told."""
    try:
        done = subprocess.run([exe, "-v"], capture_output=True, timeout=20,
                              stdin=subprocess.DEVNULL, **NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.search(rb"Version (\d+)\.(\d+)", done.stdout + done.stderr)
    return found and (int(found[1]), int(found[2]))


#: The first ccx whose `RF` holds the force of an *EQUATION. 2.22, which FreeCAD 1.1.4 brings
#: on Windows, prints 0 N at a joint's held node, whatever the joint carries.
RF_SOUND = (2, 23)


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
    #: per tetrahedron, the number of the solid (gmsh's volume entity, 1-based in the
    #: order the solids stand in the BREP) it lies in; empty when not read
    regions: list = field(default_factory=list)
    #: per surface triangle, the number of the gmsh surface (one face of the BREP) it lies
    #: on; empty when not read. It groups triangles; it is NOT a face index of the body
    surfaces: list = field(default_factory=list)


@dataclass
class Boundary:
    """`fixed`: node indices held in all three translations. `forces`: node index
    -> (fx, fy, fz) newtons. `gravity`: an acceleration vector in mm/s2 (needs a
    density), or None."""
    fixed: set
    forces: dict = field(default_factory=dict)
    gravity: tuple | None = None
    #: node index -> the translations (1 = x, 2 = y, 3 = z) held at that node, for a
    #: support that holds some directions and lets the others move
    held: dict = field(default_factory=dict)
    #: every node's temperature (deg C) from a heat solve on this same mesh, and the
    #: temperature the solid is free of stress at: together they load the solid by its
    #: material's `expansion` (`thermal.py`)
    temperatures: list | None = None
    reference_c: float | None = None
    #: the joints between bodies that are not bonded there (`fem_joints.Tie`)
    ties: list = field(default_factory=list)
    #: the bodies in contact (`fem_contact.Contacts`), static only
    contacts: object = None
    #: the equations they became in the last deck written (`fem_joints.equations`)
    equations: list = field(default_factory=list)
    #: this ccx prints no force at a joint's held node (`RF_SOUND`): hold it by a stiff
    #: spring and read the stretch. `own` is the own nodes of the last deck written.
    by_springs: bool = False
    own: list = field(default_factory=list)


@dataclass
class Material:
    E_mpa: float
    nu: float
    density_t_mm3: float | None = None
    #: an orthotropic material instead of (E, nu): the nine engineering constants
    #: (E1, E2, E3, nu12, nu13, nu23, G12, G13, G23), moduli in MPa, in the frame
    #: `axes` = (a, b): direction 1 along a, 2 along b's part across a, 3 = 1 x 2
    ortho: tuple | None = None
    axes: tuple | None = None
    #: the thermal expansion coefficient, 1/K (used with `Boundary.temperatures`)
    expansion: float | None = None
    #: [(deg C, share of E_mpa)], by the node's temperature
    softening: list | None = None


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
    #: per joint of the boundary, the six forces and moments (N, N mm, in the joint's
    #: frame) that its fixed side puts on its moving side
    joint_loads: list = field(default_factory=list)
    #: per contact pair (closed area, normal force, shear force, force vector), or None
    contact: list = field(default_factory=list)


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
    regions: list = []
    surfaces: list = []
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
                    # with SaveAll, the second tag is the elementary (volume) entity
                    regions.append(int(parts[4]) if ntags >= 2 else 1)
                elif kind == 9 and len(ids) == 6:
                    tris.append(tuple(ids))
                    surfaces.append(int(parts[4]) if ntags >= 2 else 1)
            i += n + 2
        i += 1
    if not tets:
        raise Unavailable("gmsh wrote no tetrahedra (the shape is not a closed solid, or "
                          "the mesh size is too coarse for it)")
    return Mesh(nodes, tets, tris, regions=regions, surfaces=surfaces)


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


def _material_lines(name, material: Material, reference_c=None):
    out = [f"*MATERIAL, NAME={name}"]
    if material.ortho is not None:
        c = [f"{v:.9g}" for v in material.ortho]
        out.append("*ELASTIC, TYPE=ENGINEERING CONSTANTS")
        out.append(", ".join(c[:8]) + ",")
        out.append(c[8])
    else:
        out.append("*ELASTIC")
        # by temperature, straight between the rows and level outside them
        out += [f"{material.E_mpa * share:.9g}, {material.nu:.9g}, {at:.9g}"
                for at, share in material.softening or ()] or [
                    f"{material.E_mpa:.9g}, {material.nu:.9g}"]
    if material.density_t_mm3 is not None:
        out.append("*DENSITY")
        out.append(f"{material.density_t_mm3:.9g}")
    if reference_c is not None and material.expansion is not None:
        # the thermal strain is alpha (T - ZERO) less the same at the initial
        # temperature, which the deck sets to ZERO too, so it is alpha (T - reference)
        out.append(f"*EXPANSION, ZERO={reference_c:.9g}")
        out.append(f"{material.expansion:.9g}")
    return out


def _id_lines(ids):
    ids = list(ids)
    return [", ".join(str(n) for n in ids[k:k + 8]) for k in range(0, len(ids), 8)]


def _mesh_lines(mesh: Mesh, materials: dict | None):
    """(the deck's nodes and elements, {set key: [element index]}): one element set
    `EALL`, or one `E<region>` per region and `EALL` their union when *materials* is
    given per region."""
    out = ["*NODE, NSET=NALL"]
    out += [f"{i + 1}, {x:.9g}, {y:.9g}, {z:.9g}" for i, (x, y, z) in enumerate(mesh.nodes)]
    if materials is not None and len(mesh.regions) != len(mesh.tets):
        raise ValueError("several materials need the mesh's regions")
    sets: dict = {}
    for e in range(len(mesh.tets)):
        key = mesh.regions[e] if materials is not None else 0
        sets.setdefault(key, []).append(e)
    for key in sorted(sets):
        elset = "EALL" if materials is None else f"E{key}"
        out.append(f"*ELEMENT, TYPE=C3D10, ELSET={elset}")
        for e in sets[key]:
            ids = [mesh.tets[e][k] + 1 for k in CCX_ORDER]
            out.append(f"{e + 1}, " + ", ".join(str(n) for n in ids[:8]))
            out[-1] += ",\n" + ", ".join(str(n) for n in ids[8:])
    if materials is not None:
        out.append("*ELSET, ELSET=EALL")
        out += [f"E{key}" for key in sorted(sets)]
    return out, sets


def _joint_deck(fem_joints, mesh, boundary, material):
    """(the deck's lines of the boundary's joints, their own nodes); the equations and the
    own nodes are kept on the boundary for `moved_loads` and `joint_loads`."""
    stiff = None
    if boundary.by_springs:
        mats = material.values() if isinstance(material, dict) else [material]
        stiff = fem_joints.stiff_springs(
            boundary.ties, mesh.nodes, max(max(m.ortho[:3]) if m.ortho else m.E_mpa for m in mats))
    kept = {(n, d) for n in boundary.fixed for d in (1, 2, 3)}
    kept |= {(n, d) for n, dofs in boundary.held.items() for d in dofs}
    try:
        lines, own, boundary.equations = fem_joints.deck_lines(
            boundary.ties, kept, boundary.forces, len(mesh.nodes), len(mesh.tets), stiff)
        boundary.own = own
        return lines, own
    except ValueError as exc:
        raise Unavailable(str(exc)) from None


def moved_loads(mesh: Mesh, boundary: Boundary, material) -> dict:
    """{(node, dof): force} to ADD to the force ccx prints at a joint's own node. A load on
    the dof an equation eliminates is passed on to the equation's other nodes, and ccx's RF
    at the own node then holds that load as well (measured: an arm's weight read 1.334 N
    for 1.386 N at its joint)."""
    dofs = {eq[0][0]: 0.0 for eq in boundary.equations}
    if not dofs:
        return {}
    for n, d in dofs:
        dofs[(n, d)] += boundary.forces.get(n, (0.0, 0.0, 0.0))[d - 1]
    if boundary.gravity is not None:
        want = {n for n, _ in dofs}
        for e, tet in enumerate(mesh.tets):
            if want.isdisjoint(tet):
                continue
            mat = material[mesh.regions[e]] if isinstance(material, dict) else material
            for shapes, v in tet_weights(tet, mesh.nodes):
                for w, n in zip(shapes, tet):
                    if n in want:
                        for d in (1, 2, 3):
                            if (n, d) in dofs:
                                dofs[(n, d)] += w * v * mat.density_t_mm3 * boundary.gravity[d - 1]
    out: dict = {}
    for eq in boundary.equations:
        f = dofs[eq[0][0]]
        if f:
            for key, a in eq[1:]:
                out[key] = out.get(key, 0.0) + a * f
    return out


def joint_loads(dat: str, boundary: Boundary, n_nodes: int, u, moved_on) -> list:
    """Per joint, what its fixed side puts on its moving side, six numbers in the joint's
    frame: the force on each held own node as printed (with `by_springs`, from the printed
    stretch of the spring that holds it), a stated spring's from its stretch."""
    from . import fem_joints
    out, node = [], n_nodes + 1
    what = r"displacements \(vx,vy,vz\)" if boundary.by_springs else r"forces \(fx,fy,fz\)"
    head = re.search(what + r" for set NJOINT[^\n]*\n\s*\n((?:\s*\d+ .*\n?)*)", dat)
    held_by = {own: k for _, _, own, k in boundary.own}
    printed = {int(p[0]): float(p[1]) for p in
               (row.split() for row in (head.group(1) if head else "").splitlines())
               if len(p) == 4}
    for tie in boundary.ties:
        moved = fem_joints.relative(tie, u)
        row = [0.0] * 6
        for c, state in enumerate(tie.state):
            if state == "free":
                continue
            if state != "tied":
                row[c] = -state * moved[c]
            elif node not in printed:
                raise Unavailable(f"ccx printed no force for the joint {tie.name!r}")
            elif boundary.by_springs:
                row[c] = -held_by[node - 1] * printed[node]
            else:
                row[c] = printed[node] + moved_on.get((node - 1, 1), 0.0)
            node += 1
        out.append(row)
    return out


#: The procedures a deck can ask for: a linear static solve, the lowest natural
#: frequencies and their mode shapes (`*FREQUENCY`), or the linear buckling factors of
#: the load case and their mode shapes (`*BUCKLE`).
PROCEDURES = ("static", "frequency", "buckle")


def write_inp(mesh: Mesh, boundary: Boundary, material, procedure: str = "static",
              modes: int = 0) -> str:
    """A CalculiX deck: the mesh, the material (one `Material`, or {region: Material}
    when the mesh holds several solids, `Mesh.regions`), the fixed and held nodes, and
    one step:

      * `static`: the nodal forces, gravity if asked, and the output the reader needs
        (displacement and stress at every node in the `.frd`, the reaction summed over
        the fixed nodes in the `.dat`);
      * `frequency`: the lowest *modes* eigenfrequencies (needs a density) and each
        mode's shape in the `.frd`; loads play no part;
      * `buckle`: the lowest *modes* buckling factors of the loads (the load that
        buckles it is the factor times the load given) and each mode's shape."""
    if procedure not in PROCEDURES:
        raise ValueError(f"procedure is one of {PROCEDURES}")
    materials = material if isinstance(material, dict) else None
    out, sets = _mesh_lines(mesh, materials)
    heated = boundary.temperatures is not None
    for key in sorted(sets):
        mat = material if materials is None else materials[key]
        name = "M" if materials is None else f"M{key}"
        elset = "EALL" if materials is None else f"E{key}"
        out += _material_lines(name, mat, boundary.reference_c if heated else None)
        if mat.ortho is not None:
            a, b = mat.axes or ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
            out.append(f"*ORIENTATION, NAME=O{name}, SYSTEM=RECTANGULAR")
            out.append(", ".join(f"{v:.9g}" for v in (*a, *b)))
            out.append(f"*SOLID SECTION, ELSET={elset}, MATERIAL={name}, ORIENTATION=O{name}")
        else:
            out.append(f"*SOLID SECTION, ELSET={elset}, MATERIAL={name}")
    fixed = sorted(boundary.fixed)
    if fixed:
        out.append("*NSET, NSET=NFIX")
        out += _id_lines(n + 1 for n in fixed)
        out.append("*BOUNDARY")
        out.append("NFIX, 1, 3")
    held = {n: dofs for n, dofs in boundary.held.items() if n not in boundary.fixed}
    if held:
        out.append("*NSET, NSET=NHELD")
        out += _id_lines(n + 1 for n in sorted(held))
        out.append("*BOUNDARY")
        for node in sorted(held):
            for dof in sorted(held[node]):
                out.append(f"{node + 1}, {dof}, {dof}")
    if heated:
        out.append("*INITIAL CONDITIONS, TYPE=TEMPERATURE")
        out.append(f"NALL, {boundary.reference_c:.9g}")
    own = []
    if boundary.ties:
        from . import fem_joints
        lines, own = _joint_deck(fem_joints, mesh, boundary, material)
        out += lines
    if boundary.contacts is not None:
        from . import fem_contact
        out += fem_contact.model_lines(mesh, boundary.contacts)
    out.append("*STEP")
    if procedure == "frequency":
        out.append("*FREQUENCY")
        out.append(f"{int(modes)}")
        out.append("*NODE FILE")
        out.append("U")
        out.append("*END STEP")
        return "\n".join(out) + "\n"
    if procedure == "buckle":
        out.append("*BUCKLE")
        out.append(f"{int(modes)}")
    else:
        out.append("*STATIC")
        if boundary.contacts is not None:
            out.append("1., 1.")
    if heated:
        out.append("*TEMPERATURE")
        out += [f"{n + 1}, {t:.9g}" for n, t in enumerate(boundary.temperatures)]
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
    if procedure == "buckle":
        out.append("*NODE FILE")
        out.append("U")
        out.append("*END STEP")
        return "\n".join(out) + "\n"
    out.append("*NODE FILE")
    out.append("U, S")
    sets_printed = [name for name, nodes in (("NFIX", fixed), ("NHELD", held)) if nodes]
    for name in sets_printed:
        out.append(f"*NODE PRINT, NSET={name}, TOTALS=ONLY")
        out.append("RF")
    if own:
        out += ["*NODE PRINT, NSET=NJOINT", "U" if boundary.by_springs else "RF"]
    if boundary.contacts is not None:
        out += fem_contact.print_lines(boundary.contacts)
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
    """The reaction (fx, fy, fz) summed over the fixed nodes (and the held ones,
    when the deck has both sets), from the `.dat`."""
    found = list(_TOTAL.finditer(text))
    if not found:
        raise Unavailable("ccx printed no reaction force for the fixed nodes")
    return tuple(sum(float(f.group(k)) for f in found) for k in (1, 2, 3))


_EIGEN_ROW = re.compile(r"^\s*(\d+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s*$")


def parse_dat_frequencies(text: str):
    """[(eigenvalue (rad/s)^2, frequency Hz)] from the `.dat` of a `*FREQUENCY` step,
    lowest first. A negative eigenvalue (a rigid-body mode solved to round-off) is
    kept, with frequency 0."""
    head = text.find("E I G E N V A L U E   O U T P U T")
    if head < 0:
        raise Unavailable("ccx printed no eigenvalues (the frequency step did not finish)")
    rows = []
    for line in text[head:].splitlines()[1:]:
        if "P A R T I C I P A T I O N" in line or "E F F E C T I V E" in line:
            break
        m = _EIGEN_ROW.match(line)
        if m:
            rows.append((float(m.group(2)), float(m.group(4))))
    if not rows:
        raise Unavailable("ccx printed an empty eigenvalue table")
    return rows


_BUCKLE_ROW = re.compile(r"^\s*(\d+)\s+([-+0-9.eE]+)\s*$")


def parse_dat_buckling(text: str):
    """[factor] from the `.dat` of a `*BUCKLE` step, lowest first."""
    head = text.find("B U C K L I N G   F A C T O R   O U T P U T")
    if head < 0:
        raise Unavailable("ccx printed no buckling factors (the buckling step did not finish)")
    rows = []
    for line in text[head:].splitlines()[1:]:
        m = _BUCKLE_ROW.match(line)
        if m:
            rows.append(float(m.group(2)))
        elif rows and line.strip():
            break
    if not rows:
        raise Unavailable("ccx printed an empty buckling table")
    return rows


def parse_frd_modes(text: str, n_nodes: int):
    """Each mode's displacement (a list of (ux, uy, uz) per node), in the order the
    `.frd` holds them (one DISP block per mode)."""
    modes = []
    current = None
    for line in text.splitlines():
        if line.startswith(" -4"):
            if line.split()[1] == "DISP":
                current = {}
                modes.append(current)
            else:
                current = None
        elif current is not None and line.startswith(" -1"):
            node = int(line[3:13])
            current[node] = tuple(float(line[13 + 12 * k:25 + 12 * k]) for k in range(3))
        elif line.startswith(" -3"):
            current = None
    out = []
    for block in modes:
        if len(block) < n_nodes:
            raise Unavailable("ccx's result file holds a mode shape for only part of the mesh")
        out.append([block[i + 1] for i in range(n_nodes)])
    return out


def _solve_linear(a, b):
    """x with a x = b for a small dense system (Gaussian elimination, partial
    pivoting); None when it is singular."""
    n = len(b)
    m = [list(a[i]) + [b[i]] for i in range(n)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-300:
            return None
        m[c], m[p] = m[p], m[c]
        for r in range(n):
            if r != c:
                f = m[r][c] / m[c][c]
                for k in range(c, n + 1):
                    m[r][k] -= f * m[c][k]
    return [m[i][n] / m[i][i] for i in range(n)]


def rigid_residual(nodes, u) -> float:
    """How far a mode shape is from a RIGID motion u = t + w x (p - c): the part of
    the displacement a best-fitting translation and small rotation leaves
    unexplained, as a fraction of the whole (0 for a rigid-body mode, near 1 for a
    mode that bends or stretches). This, not a frequency threshold, is how a
    rigid-body mode of an unsupported body is told apart from an elastic one."""
    n = len(nodes)
    c = [sum(p[k] for p in nodes) / n for k in range(3)]
    # unknowns t (3) and w (3): u_i = t + w x r_i = t - r_i x w
    ata = [[0.0] * 6 for _ in range(6)]
    atb = [0.0] * 6
    total = 0.0
    for p, d in zip(nodes, u):
        r = (p[0] - c[0], p[1] - c[1], p[2] - c[2])
        # rows of the 3 x 6 block [I | -[r]x]
        rows = ((1, 0, 0, 0, r[2], -r[1]), (0, 1, 0, -r[2], 0, r[0]),
                (0, 0, 1, r[1], -r[0], 0))
        for k in range(3):
            row = rows[k]
            for i in range(6):
                if row[i]:
                    atb[i] += row[i] * d[k]
                    for j in range(6):
                        if row[j]:
                            ata[i][j] += row[i] * row[j]
            total += d[k] * d[k]
    if total == 0.0:
        return 0.0
    x = _solve_linear(ata, atb)
    if x is None:
        return 1.0
    left = 0.0
    for p, d in zip(nodes, u):
        r = (p[0] - c[0], p[1] - c[1], p[2] - c[2])
        w = x[3:]
        fit = (x[0] + w[1] * r[2] - w[2] * r[1], x[1] + w[2] * r[0] - w[0] * r[2],
               x[2] + w[0] * r[1] - w[1] * r[0])
        left += sum((d[k] - fit[k]) ** 2 for k in range(3))
    return math.sqrt(max(0.0, left / total))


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
                              stdin=subprocess.DEVNULL, env=env, **NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise Unavailable(f"{what} did not finish inside its time limit ({limit_s:.0f} s)") from None
    except OSError as exc:
        raise Unavailable(f"{what} could not be started: {exc}") from None
    return done, time.monotonic() - started


def folded(mesh: Mesh) -> list:
    """The elements turned inside out somewhere CalculiX looks (it refuses the whole mesh
    for one: "nonpositive jacobian"): a coarse element whose mid-side node, put on a
    tightly curved face, bends past its own far side."""
    import numpy as np
    nodes, tets = np.asarray(mesh.nodes, float), np.asarray(mesh.tets, int)
    bad = np.zeros(len(tets), bool)
    for _, *slopes in _TET_SHAPES:
        a, b, c = (np.einsum("n,enk->ek", np.asarray(d, float), nodes[tets]) for d in slopes)
        bad |= np.einsum("ek,ek->e", a, np.cross(b, c)) <= 0
    return np.flatnonzero(bad).tolist()


def mesh_gmsh(brep_path: str, mesh_mm: float, workdir: str, limit_s: float,
              straight: bool = False, finer: str = "") -> Mesh:
    """Mesh the solid in *brep_path* with `gmsh` into second-order tetrahedra of
    about *mesh_mm*. Needs a closed solid. *straight* puts the mid-side nodes on
    the straight edges (`Mesh.SecondOrderLinear`), which is exact for a FACETED
    body and keeps its thousands of small flats from folding an element inside
    out (a topology result failed with "nonpositive jacobian" without it).

    A mesh with an element folded on a curved face is made again with gmsh's own
    high-order optimiser, which slides the mid-side nodes along the faces (none
    leaves its face) until none is. It is not used otherwise: it takes longer and
    a good mesh stays as it was. *finer*: gmsh lines for a finer mesh somewhere."""
    exe = find_tool("gmsh")
    if exe is None:
        raise Unavailable("`gmsh` was not found beside the kernel or on PATH (it is not "
                          "installed here, or was stripped from this build)")
    msh, spent = os.path.join(workdir, "model.msh"), 0.0

    def make(more: str) -> Mesh:
        nonlocal spent
        geo = os.path.join(workdir, "model.geo")
        with open(geo, "w", encoding="utf-8") as handle:
            handle.write(f'Merge "{brep_path}";\n'
                         f"Mesh.MshFileVersion = 2.2;\nMesh.SaveAll = 1;\nMesh.ElementOrder = 2;\n"
                         f"Mesh.MeshSizeMax = {mesh_mm:.9g};\nMesh.MeshSizeMin = {mesh_mm / 4:.9g};\n"
                         f"Mesh.MeshSizeExtendFromBoundary = 1;\nMesh.Algorithm3D = 1;\n{more}{finer}")
        done, seconds = _run([exe, geo, "-3", "-o", msh, "-format", "msh2", "-v", "1"],
                             workdir, limit_s - spent, "gmsh")
        spent += seconds
        if done.returncode != 0 or not os.path.isfile(msh):
            tail = (done.stdout + done.stderr).strip().splitlines()[-2:]
            raise Unavailable("gmsh could not mesh the shape: " + (" ".join(tail) or "no message"))
        with open(msh, encoding="utf-8") as handle:
            return parse_msh2(handle.read())

    mesh = make("Mesh.SecondOrderLinear = 1;\n" if straight else "")
    if not straight and folded(mesh):
        mesh = make("Mesh.HighOrderOptimize = 1;\n")
    mesh.seconds, mesh.tool = spent, "gmsh"
    return mesh


def _run_ccx(exe: str, workdir: str, limit_s: float):
    """Run ccx on `job.inp`. One that stops with no *ERROR of its own has died rather than
    refused (seen once on Windows, 2026-12-22; the same deck then ran 600 times), so it is
    run once more. A refusal is the deck's and is not."""
    done, seconds = _run([exe, "-i", "job"], workdir, limit_s, "ccx")
    if done.returncode != 0 and "*ERROR" not in done.stdout + done.stderr \
            and limit_s - seconds > 1.0:
        again, more = _run([exe, "-i", "job"], workdir, limit_s - seconds, "ccx")
        return again, seconds + more
    return done, seconds


def _solve_contact(mesh, boundary, workdir, done, seconds) -> Fields:
    """The answer of a deck with contact: only of the whole load, never of a part of it."""
    from . import fem_contact
    share = fem_contact.reached(workdir)
    frd, dat = os.path.join(workdir, "job.frd"), os.path.join(workdir, "job.dat")
    if done.returncode != 0 or share < 1.0 - 1e-6 or not os.path.isfile(frd):
        raise Unavailable(
            f"the contact did not settle: the solver gave up with {100 * share:.0f} % of the load "
            f"on (faces that keep opening and closing, a body its contacts do not hold, or a mesh "
            f"too coarse for the faces that touch). Nothing is read from a part of the load")
    with open(frd, encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    # one set of blocks an increment: the last is the whole load
    text = text[max(0, text.rfind(" -4  DISP")):]
    u, s = parse_frd(text, len(mesh.nodes))
    with open(dat, encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    last = text.rfind("INCREMENT")
    text = text[max(0, last):]
    return Fields(u, s, parse_dat_reaction(text), seconds, "ccx",
                  contact=fem_contact.pair_forces(text, len(boundary.contacts.pairs)))


def solve_ccx(mesh: Mesh, boundary: Boundary, material: Material, workdir: str,
              limit_s: float) -> Fields:
    """`solve(mesh, boundary, material) -> Fields` by CalculiX."""
    exe = find_tool("ccx")
    if exe is None:
        raise Unavailable("`ccx` (CalculiX) was not found beside the kernel or on PATH (it is "
                          "not installed here, or was stripped from this build)")
    started = time.monotonic()          # writing a large deck takes seconds of the limit
    if boundary.ties:
        boundary.by_springs = (tool_version(exe) or RF_SOUND) < RF_SOUND
    with open(os.path.join(workdir, "job.inp"), "w", encoding="utf-8") as handle:
        handle.write(write_inp(mesh, boundary, material))
    done, seconds = _run_ccx(exe, workdir, limit_s - (time.monotonic() - started))
    if boundary.contacts is not None:
        return _solve_contact(mesh, boundary, workdir, done, seconds)
    frd, dat = os.path.join(workdir, "job.frd"), os.path.join(workdir, "job.dat")
    if done.returncode != 0 or not os.path.isfile(frd):
        tail = [ln for ln in (done.stdout + done.stderr).splitlines() if ln.strip()][-3:]
        raise Unavailable(f"ccx could not solve it (exit {done.returncode}): "
                          + (" | ".join(t.strip() for t in tail) or "no message"))
    with open(frd, encoding="utf-8", errors="replace") as handle:
        u, s = parse_frd(handle.read(), len(mesh.nodes))
    with open(dat, encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    loads = []
    reaction = parse_dat_reaction(text)
    if boundary.ties:
        loads = joint_loads(text, boundary, len(mesh.nodes), u,
                            moved_loads(mesh, boundary, material))
        reaction = _with_joints(reaction, boundary, loads)
    return Fields(u, s, reaction, seconds, "ccx", loads)


def _with_joints(reaction, boundary, loads):
    """The reaction without what the joints put on the held nodes themselves: ccx's RF is the
    whole force the elements take there, in the directions left free too (measured: 95.93 N
    printed for a 100 N load, the joint's share on the seven held nodes of its face being
    4.07 N)."""
    total = list(reaction)
    for tie, load in zip(boundary.ties, loads):
        for c, row in tie.rows:
            for (n, d), v in row.items():
                if n in boundary.fixed or n in boundary.held:
                    total[d - 1] -= load[c] * v
    return tuple(float(v) for v in total)


def _run_deck(deck: str, workdir: str, limit_s: float):
    """Write *deck* as `job.inp`, run ccx on it, return (frd text, dat text, seconds)."""
    exe = find_tool("ccx")
    if exe is None:
        raise Unavailable("`ccx` (CalculiX) was not found beside the kernel or on PATH (it is "
                          "not installed here, or was stripped from this build)")
    with open(os.path.join(workdir, "job.inp"), "w", encoding="utf-8") as handle:
        handle.write(deck)
    done, seconds = _run_ccx(exe, workdir, limit_s)
    frd, dat = os.path.join(workdir, "job.frd"), os.path.join(workdir, "job.dat")
    if done.returncode != 0 or not os.path.isfile(frd) or not os.path.isfile(dat):
        tail = [ln for ln in (done.stdout + done.stderr).splitlines() if ln.strip()][-3:]
        raise Unavailable(f"ccx could not solve it (exit {done.returncode}): "
                          + (" | ".join(t.strip() for t in tail) or "no message"))
    with open(frd, encoding="utf-8", errors="replace") as handle:
        frd_text = handle.read()
    with open(dat, encoding="utf-8", errors="replace") as handle:
        dat_text = handle.read()
    return frd_text, dat_text, seconds


@dataclass
class Modes:
    """What an eigenvalue solve returns: per mode its value (a frequency in Hz, or a
    buckling factor) and its shape (a displacement per node, scaled as ccx scaled it)."""
    values: list
    shapes: list
    seconds: float = 0.0
    tool: str = ""


def solve_frequencies(mesh: Mesh, boundary: Boundary, material, modes: int, workdir: str,
                      limit_s: float) -> Modes:
    """The lowest *modes* natural frequencies (Hz) and their shapes, by CalculiX."""
    frd, dat, seconds = _run_deck(write_inp(mesh, boundary, material, "frequency", modes),
                                  workdir, limit_s)
    rows = parse_dat_frequencies(dat)
    shapes = parse_frd_modes(frd, len(mesh.nodes))
    n = min(len(rows), len(shapes))
    return Modes([hz for _, hz in rows[:n]], shapes[:n], seconds, "ccx")


def solve_buckling(mesh: Mesh, boundary: Boundary, material, modes: int, workdir: str,
                   limit_s: float) -> Modes:
    """The lowest *modes* buckling factors of the boundary's loads and their shapes."""
    frd, dat, seconds = _run_deck(write_inp(mesh, boundary, material, "buckle", modes),
                                  workdir, limit_s)
    factors = parse_dat_buckling(dat)
    # the `.frd` of a buckling step holds the static solution of the loads FIRST, then
    # one block per mode: the modes are the last ones
    shapes = parse_frd_modes(frd, len(mesh.nodes))[-len(factors):]
    n = min(len(factors), len(shapes))
    return Modes(factors[:n], shapes[:n], seconds, "ccx")


def _scaled(boundary: Boundary, k: float) -> Boundary:
    return Boundary(fixed=boundary.fixed, held=boundary.held, gravity=None, ties=boundary.ties,
                    forces={n: (f[0] * k, f[1] * k, f[2] * k) for n, f in boundary.forces.items()})


def solve_buckling_scaled(mesh: Mesh, boundary: Boundary, material, modes: int, workdir: str,
                          limit_s: float) -> Modes:
    """The buckling factors RELATIVE TO THE STATED LOADS, found where CalculiX finds them
    reliably. Measured on ccx 2.23: its eigen-solver shifts about a factor of 1, and with
    the stated load above the critical one (a true factor of 0.41) it returned the third
    mode (3.47) and missed the first; at a reference load a million times below critical
    it returned a factor 40 % off. So the loads are solved twice: once scaled to a 1 N
    total to find the critical load roughly (a factor in [1, 1e5] came back within
    0.01 %), then again at HALF that critical load (a factor near 2), and the factors are
    scaled back. A critical load under 1 N is looked for at 1 mN and then 1 uN."""
    total = math.sqrt(sum(sum(f[k] for f in boundary.forces.values()) ** 2 for k in range(3)))
    size = sum(norm(f) for f in boundary.forces.values())
    if size == 0.0:
        raise Unavailable("the buckling step has no load to multiply")
    ref = total if total > 0 else size
    started = time.monotonic()
    found = None
    for reference in (1.0, 1e-3, 1e-6):
        k = reference / ref
        probe = solve_buckling(mesh, _scaled(boundary, k), material, modes, workdir,
                               max(2.0, limit_s - (time.monotonic() - started)))
        positive = [f for f in probe.values if f > 0]
        if positive and min(positive) >= 1.05:
            found = (k, min(positive))
            break
    if found is None:
        raise Unavailable("no buckling factor could be located (the solver's factors stayed "
                          "below 1 even at a load of a micronewton)")
    k, f = found
    k2 = k * f / 2.0
    final = solve_buckling(mesh, _scaled(boundary, k2), material, modes, workdir,
                           max(2.0, limit_s - (time.monotonic() - started)))
    return Modes([v * k2 for v in final.values], final.shapes, time.monotonic() - started, "ccx")


def solve(mesh: Mesh, boundary: Boundary, material: Material, workdir: str,
          limit_s: float) -> Fields:
    """The one door a caller uses; a different solver replaces `solve_ccx` here."""
    return solve_ccx(mesh, boundary, material, workdir, limit_s)


# ── steady heat conduction ──────────────────────────────────────────────────
#
# UNITS. The decks are in mm, N, s (and MPa, tonne), so energy is N mm = 1e-3 J and
# POWER IS N mm/s = 1e-3 W, a milliwatt. In kelvin (a difference in deg C is the same):
#
#   conductivity   1 W/(m K)  = 1000 mW / (1000 mm K)  = 1 mW/(mm K)       x 1
#   film           1 W/(m2 K) = 1000 mW / (1e6 mm2 K)  = 1e-3 mW/(mm2 K)   x 1e-3
#   surface flux   1 W/m2     = 1000 mW / 1e6 mm2      = 1e-3 mW/mm2       x 1e-3
#   power          1 W        = 1000 mW                                    x 1e3
#   volume source  1 W/mm3    = 1000 mW/mm3                                x 1e3
#
# Temperatures stay in deg C: nothing here radiates, so no absolute zero is needed.
W_TO_DECK = 1e3
W_MK_TO_DECK = 1.0
W_M2_TO_DECK = 1e-3

#: The corners of each face of a C3D10 as CalculiX numbers them for *DFLUX (S1..S4)
#: and *FILM (F1..F4), from the manual's tetrahedra: 1-2-3, 1-4-2, 2-4-3, 3-4-1
#: (0-based here; the corners are in the same order in gmsh and CalculiX).
TET_FACES = ((0, 1, 2), (0, 3, 1), (1, 3, 2), (2, 3, 0))

#: The integration points CalculiX uses on a C3D10's face and in its volume, so an
#: area, a volume or a heat flow summed here is the one the solver used, on a curved
#: element too: (two of the three area coordinates, weight) and (three of the four, weight).
_TRI_POINTS = ((1 / 6, 1 / 6), (2 / 3, 1 / 6), (1 / 6, 2 / 3))
_TRI_WEIGHT = 1 / 6
_A, _B = 0.1381966011250105, 0.5854101966249685
_TET_POINTS = ((_A, _A, _A), (_B, _A, _A), (_A, _B, _A), (_A, _A, _B))
_TET_WEIGHT = 1 / 24


def _tri6(r, s):
    """(shape functions, d/dr, d/ds) of a 6-node triangle at (r, s)."""
    q = 1 - r - s
    return ((q * (2 * q - 1), r * (2 * r - 1), s * (2 * s - 1), 4 * q * r, 4 * r * s, 4 * s * q),
            (1 - 4 * q, 4 * r - 1, 0.0, 4 * (q - r), 4 * s, -4 * s),
            (1 - 4 * q, 0.0, 4 * s - 1, -4 * r, 4 * r, 4 * (q - s)))


def _tet10(r, s, t):
    """(shape functions, d/dr, d/ds, d/dt) of a 10-node tetrahedron in gmsh's order."""
    q = 1 - r - s - t
    return ((q * (2 * q - 1), r * (2 * r - 1), s * (2 * s - 1), t * (2 * t - 1), 4 * q * r,
             4 * r * s, 4 * s * q, 4 * q * t, 4 * s * t, 4 * r * t),
            (1 - 4 * q, 4 * r - 1, 0, 0, 4 * (q - r), 4 * s, -4 * s, -4 * t, 0, 4 * t),
            (1 - 4 * q, 0, 4 * s - 1, 0, -4 * r, 4 * r, 4 * (q - s), -4 * t, 4 * t, 0),
            (1 - 4 * q, 0, 0, 4 * t - 1, -4 * r, 0, -4 * s, 4 * (q - t), 4 * s, 4 * r))


_TRI_SHAPES = tuple(_tri6(*p) for p in _TRI_POINTS)
_TET_SHAPES = tuple(_tet10(*p) for p in _TET_POINTS)


def _along(ids, nodes, weights):
    return tuple(sum(w * nodes[n][k] for n, w in zip(ids, weights)) for k in range(3))


def tri_weights(tri6, nodes):
    """[(shape functions, area in mm2)] at a face's integration points; the areas sum
    to the (curved) face's area."""
    return [(n, norm(cross(_along(tri6, nodes, dr), _along(tri6, nodes, ds))) * _TRI_WEIGHT)
            for n, dr, ds in _TRI_SHAPES]


def tet_weights(tet, nodes):
    """[(shape functions, volume in mm3)] at an element's integration points."""
    out = []
    for n, dr, ds, dt in _TET_SHAPES:
        a, b, c = (_along(tet, nodes, d) for d in (dr, ds, dt))
        x = cross(b, c)
        out.append((n, abs(a[0] * x[0] + a[1] * x[1] + a[2] * x[2]) * _TET_WEIGHT))
    return out


def tri_area(tri6, nodes):
    return sum(a for _, a in tri_weights(tri6, nodes))


def tet_volume(tet, nodes):
    return sum(v for _, v in tet_weights(tet, nodes))


def interpolate_at(mesh: Mesh, p):
    """[(node, its weight)] of the element holding the point *p* (its corners' straight-sided
    tetrahedron), by its shape functions; None outside them all."""
    for tet in mesh.tets:
        a, b, c, d = (mesh.nodes[n] for n in tet[:4])
        u, v, w, q = sub(b, a), sub(c, a), sub(d, a), sub(p, a)
        if any(not min(0.0, u[k], v[k], w[k]) - 1e-6 <= q[k] <= max(0.0, u[k], v[k], w[k]) + 1e-6
               for k in range(3)):
            continue
        vw = cross(v, w)
        det = sum(u[k] * vw[k] for k in range(3))
        if det == 0:
            continue
        qw, vq = cross(q, w), cross(v, q)
        r = sum(q[k] * vw[k] for k in range(3)) / det
        s = sum(u[k] * qw[k] for k in range(3)) / det
        t = sum(u[k] * vq[k] for k in range(3)) / det
        if min(r, s, t, 1 - r - s - t) >= -1e-6:
            return list(zip(tet, _tet10(r, s, t)[0]))
    return None


def interpolate(mesh: Mesh, values, p):
    """The field *values* (one per node) at the point *p*; None outside every element."""
    at = interpolate_at(mesh, p)
    return None if at is None else sum(w * values[i] for i, w in at)


def element_faces(mesh: Mesh, tris) -> dict:
    """{triangle index: [(element index, face number 1..4)]} of the surface triangles
    *tris*: one element for a face on the outside, two for one between bonded solids."""
    want = {frozenset(mesh.tris[t][:3]): t for t in tris}
    out: dict = {t: [] for t in tris}
    for e, tet in enumerate(mesh.tets):
        for f, corners in enumerate(TET_FACES):
            t = want.get(frozenset(tet[c] for c in corners))
            if t is not None:
                out[t].append((e, f + 1))
    return out


@dataclass
class Heat:
    """The thermal boundary, in the DECK's units (above). `fixed`: node -> deg C.
    `flux`: [(element, face, mW/mm2 in)]. `film`: [(element, face, mW/(mm2 K), ambient
    deg C)]. `sources`: region -> mW/mm3."""
    fixed: dict = field(default_factory=dict)
    flux: list = field(default_factory=list)
    film: list = field(default_factory=list)
    sources: dict = field(default_factory=dict)


def write_heat_inp(mesh: Mesh, heat: Heat, conductivity: dict) -> str:
    """The deck of a steady conduction solve: *conductivity* is {region: mW/(mm K)}. A
    temperature is degree of freedom 11; a flux into the solid is positive; a film
    takes q = h (T - ambient) out."""
    out, sets = _mesh_lines(mesh, conductivity)
    for key in sorted(sets):
        out += [f"*MATERIAL, NAME=M{key}", "*CONDUCTIVITY", f"{conductivity[key]:.9g}",
                f"*SOLID SECTION, ELSET=E{key}, MATERIAL=M{key}"]
    known = list(heat.fixed.values()) + [row[3] for row in heat.film]
    out += ["*INITIAL CONDITIONS, TYPE=TEMPERATURE",
            f"NALL, {sum(known) / len(known) if known else 0.0:.9g}"]
    out += ["*STEP", "*HEAT TRANSFER, STEADY STATE", "1., 1."]
    if heat.fixed:
        out.append("*BOUNDARY")
        out += [f"{n + 1}, 11, 11, {t:.9g}" for n, t in sorted(heat.fixed.items())]
    if heat.flux or heat.sources:
        out.append("*DFLUX")
        out += [f"{e + 1}, S{f}, {q:.9g}" for e, f, q in heat.flux]
        out += [f"E{r}, BF, {q:.9g}" for r, q in sorted(heat.sources.items())]
    if heat.film:
        out.append("*FILM")
        out += [f"{e + 1}, F{f}, {ambient:.9g}, {h:.9g}" for e, f, h, ambient in heat.film]
    out += ["*NODE FILE", "NT, RFL", "*END STEP"]
    return "\n".join(out) + "\n"


def solve_heat(mesh: Mesh, heat: Heat, conductivity: dict, workdir: str, limit_s: float):
    """(each node's temperature in deg C, each node's `RFL` in mW, seconds) by CalculiX."""
    started = time.monotonic()
    deck = write_heat_inp(mesh, heat, conductivity)
    frd, _, seconds = _run_deck(deck, workdir, limit_s - (time.monotonic() - started))
    lines = frd.splitlines()
    n = len(mesh.nodes)
    temps, flows = _frd_block(lines, "NDTEMP", 1), _frd_block(lines, "RFL", 1)
    if len(temps) < n or len(flows) < n:
        raise Unavailable("ccx's result file holds no temperature for the whole mesh (the heat "
                          "solve did not finish)")
    got = [temps[i + 1][0] for i in range(n)]
    if not all(math.isfinite(t) for t in got):
        raise Unavailable("ccx returned temperatures that are not numbers")
    return got, [flows[i + 1][0] for i in range(n)], seconds
