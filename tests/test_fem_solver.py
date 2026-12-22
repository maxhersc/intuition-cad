"""The FreeCAD-free half of the eigenvalue analyses and the multi-body, partly-held and
orthotropic decks (`kernel/athena_kernel/fem.py`; SIMULATION_DYNAMICS.md section 6),
tested on any machine with no kernel, gmsh or ccx.

What is pinned:

  * the deck of each procedure: `*FREQUENCY` and `*BUCKLE` with the number of modes,
    the buckling step carrying the loads and a frequency step none; a static deck
    unchanged from before (the existing `test_stress_inputs` pins its lines);
  * a support that holds only some directions (`*BOUNDARY` per node and direction),
    and the reaction summed over the fixed AND the held nodes;
  * several solids: one element set and one material per region, and `EALL` the union;
  * an orthotropic material: `*ELASTIC, TYPE=ENGINEERING CONSTANTS` (nine constants on
    two lines), an `*ORIENTATION` and the section that names it;
  * the eigenvalue tables CalculiX prints (frequencies and buckling factors) and the
    mode shapes in the result file, the buckling file's static block skipped;
  * `rigid_residual`, the test that tells a rigid-body mode from an elastic one: 0 for
    any translation plus rotation, large for a bending shape.

The real solver against closed forms is `test_kernel_modal.py`, `test_kernel_buckling.py`,
`test_kernel_fem_bodies.py`.
"""
import importlib
import importlib.util
import sys

from _harness import ROOT, check, report, section

_spec = importlib.util.spec_from_file_location(
    "athena_kernel", ROOT / "kernel" / "athena_kernel" / "__init__.py",
    submodule_search_locations=[str(ROOT / "kernel" / "athena_kernel")])
_pkg = importlib.util.module_from_spec(_spec)
sys.modules["athena_kernel"] = _pkg
_spec.loader.exec_module(_pkg)
fem = importlib.import_module("athena_kernel.fem")

NODES = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1), (0.5, 0, 0), (0.5, 0.5, 0), (0, 0.5, 0),
         (0, 0, 0.5), (0, 0.5, 0.5), (0.5, 0, 0.5)]
TET = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9)
MESH = fem.Mesh(nodes=list(NODES), tets=[TET], tris=[], regions=[1])
STEEL = fem.Material(200000.0, 0.3, 7.85e-9)

section("the frequency and buckling decks")
inp = fem.write_inp(MESH, fem.Boundary(fixed={0, 1, 2}), STEEL, "frequency", 8)
check("a frequency step asks for the modes and the displacement, and carries no load",
      "*STEP\n*FREQUENCY\n8\n*NODE FILE\nU\n*END STEP" in inp and "*CLOAD" not in inp
      and "*DENSITY" in inp, inp[-200:])
inp = fem.write_inp(MESH, fem.Boundary(fixed={0, 1, 2}, forces={3: (-5.0, 0.0, 0.0)}), STEEL,
                    "buckle", 4)
check("a buckling step asks for the factors and carries the loads it multiplies",
      "*BUCKLE\n4\n*CLOAD\n4, 1, -5" in inp and inp.rstrip().endswith("*END STEP"), inp[-200:])
try:
    fem.write_inp(MESH, fem.Boundary(fixed={0}), STEEL, "harmonic")
    said = ""
except ValueError as exc:
    said = str(exc)
check("a procedure the deck does not know is a ValueError naming the ones it does",
      "static" in said and "buckle" in said, said)
static = fem.write_inp(MESH, fem.Boundary(fixed={0}, forces={3: (0.0, 0.0, -1.0)}), STEEL)
check("the static deck is as before: one element set EALL, one material M, one reaction print",
      "ELSET=EALL" in static and "*MATERIAL, NAME=M\n" in static
      and static.count("*NODE PRINT") == 1 and "NHELD" not in static, static[-300:])

section("a support that holds some directions")
inp = fem.write_inp(MESH, fem.Boundary(fixed={0}, held={1: {2, 3}, 2: {1}, 0: {1}},
                                       forces={3: (1.0, 0, 0)}), STEEL)
check("each held node is held in its own directions, and a fixed node is not repeated",
      "*NSET, NSET=NHELD\n2, 3" in inp and "2, 2, 2\n2, 3, 3\n3, 1, 1" in inp
      and "\n1, 1, 1" not in inp, inp)
check("  ...and the reaction is printed for the fixed AND the held nodes",
      "*NODE PRINT, NSET=NFIX, TOTALS=ONLY" in inp and "*NODE PRINT, NSET=NHELD, TOTALS=ONLY" in inp)
DAT2 = """ total force (fx,fy,fz) for set NFIX and time  0.1000000E+01

        -1.000000E+00  2.000000E+00  0.000000E+00

 total force (fx,fy,fz) for set NHELD and time  0.1000000E+01

        -0.500000E+00 -2.000000E+00  3.000000E+00
"""
check("the two totals are summed into one reaction", fem.parse_dat_reaction(DAT2) == (-1.5, 0.0, 3.0),
      fem.parse_dat_reaction(DAT2))
inp = fem.write_inp(MESH, fem.Boundary(fixed=set(), held={1: {1, 2, 3}}), STEEL, "frequency", 3)
check("a body held only by supports writes no empty fixed set", "NFIX" not in inp and "NHELD" in inp, inp)

section("several solids, and an orthotropic material")
two = fem.Mesh(nodes=list(NODES), tets=[TET, TET], tris=[], regions=[1, 2])
inp = fem.write_inp(two, fem.Boundary(fixed={0}), {1: STEEL, 2: fem.Material(70000.0, 0.33)})
check("one element set and one material per region, EALL their union",
      "ELSET=E1" in inp and "ELSET=E2" in inp and "*ELSET, ELSET=EALL\nE1\nE2" in inp
      and "*MATERIAL, NAME=M1" in inp and "70000, 0.33" in inp
      and "*SOLID SECTION, ELSET=E2, MATERIAL=M2" in inp, inp)
try:
    fem.write_inp(fem.Mesh(list(NODES), [TET], []), fem.Boundary(fixed={0}), {1: STEEL})
    said = ""
except ValueError as exc:
    said = str(exc)
check("several materials on a mesh with no regions is a ValueError", "regions" in said, said)
ortho = fem.Material(3000.0, 0.35, None, ortho=(3000, 3000, 2000, .35, .35, .35, 1111, 740, 740),
                     axes=((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)))
inp = fem.write_inp(MESH, fem.Boundary(fixed={0}), ortho)
check("an orthotropic material is nine engineering constants on two lines",
      "*ELASTIC, TYPE=ENGINEERING CONSTANTS\n3000, 3000, 2000, 0.35, 0.35, 0.35, 1111, 740,\n740"
      in inp, inp)
check("  ...with an orientation, named by its section",
      "*ORIENTATION, NAME=OM, SYSTEM=RECTANGULAR\n1, 0, 0, 0, 1, 0" in inp
      and "*SOLID SECTION, ELSET=EALL, MATERIAL=M, ORIENTATION=OM" in inp, inp)

section("reading what ccx printed")
DAT = """
                        S T E P       1


     E I G E N V A L U E   O U T P U T

 MODE NO    EIGENVALUE                       FREQUENCY
                                     REAL PART            IMAGINARY PART
                           (RAD/TIME)      (CYCLES/TIME     (RAD/TIME)

      1  -0.3225789E-03   0.0000000E+00   0.0000000E+00   0.1796048E-01
      2   0.2613707E+08   0.5112442E+04   0.8136705E+03   0.0000000E+00

     P A R T I C I P A T I O N   F A C T O R S

MODE NO.   X-COMPONENT     Y-COMPONENT     Z-COMPONENT     X-ROTATION      Y-ROTATION      Z-ROTATION

      1   0.5332206E-08   0.3241888E-02  -0.6123804E-02  -0.4682850E-01   0.4459405E+00
"""
rows = fem.parse_dat_frequencies(DAT)
check("the eigenvalue table: each mode's eigenvalue and frequency, a rigid mode's at 0 Hz, and "
      "nothing of the table that follows", rows == [(-0.0003225789, 0.0), (26137070.0, 813.6705)], rows)
BUCK = """
     B U C K L I N G   F A C T O R   O U T P U T

 MODE NO       BUCKLING
                FACTOR

      1   0.4102338E+05
      2  -0.4102347E+05

"""
check("the buckling factors, a negative one kept", fem.parse_dat_buckling(BUCK) == [41023.38, -41023.47])
for bad, fn in (("no table", fem.parse_dat_frequencies), ("no table", fem.parse_dat_buckling)):
    try:
        fn(bad)
        said = ""
    except fem.Unavailable as exc:
        said = str(exc)
    check(f"{fn.__name__}: a file with no table is Unavailable in words", "printed no" in said, said)


def block(value, rows):
    lines = [f"  100CL  101 {value}        2                     4    1           1",
             " -4  DISP        4    1"]
    lines += [f" -1{n:10d}" + "".join(f"{v:12.5E}" for v in u) for n, u in rows]
    return "\n".join(lines + [" -3"])


FRD = "\n".join([block(0.0, [(1, (9, 9, 9)), (2, (9, 9, 9))]),
                 block(1.0, [(1, (1, 0, 0)), (2, (0, 1, 0))]),
                 block(2.0, [(1, (0, 0, 1)), (2, (0, 0, -1))])])
shapes = fem.parse_frd_modes(FRD, 2)
check("each DISP block of the result file is one shape, in order",
      len(shapes) == 3 and shapes[1] == [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
      and shapes[2][1] == (0.0, 0.0, -1.0), shapes)
try:
    fem.parse_frd_modes(FRD, 3)
    said = ""
except fem.Unavailable as exc:
    said = str(exc)
check("a shape for only part of the mesh is Unavailable", "part of the mesh" in said, said)

section("rigid_residual: a rigid-body mode is told apart by its shape")
pts = [(x, y, z) for x in (0, 50, 100) for y in (0, 5, 10) for z in (0, 5, 10)]
check("a translation is rigid (residual 0)",
      fem.rigid_residual(pts, [(0.3, -0.2, 0.1)] * len(pts)) < 1e-12)
w = (0.01, -0.02, 0.005)
rot = [(w[1] * p[2] - w[2] * p[1], w[2] * p[0] - w[0] * p[2], w[0] * p[1] - w[1] * p[0]) for p in pts]
check("a small rotation about any point, plus a translation, is rigid",
      fem.rigid_residual(pts, [(u[0] + 1, u[1], u[2] - 2) for u in rot]) < 1e-12)
bend = [(0.0, 0.0, (p[0] / 100.0) ** 2) for p in pts]
r = fem.rigid_residual(pts, bend)
check("a bending shape is far from rigid", r > 0.2, r)
stretch = [(p[0] / 100.0, 0.0, 0.0) for p in pts]
check("so is a stretch", fem.rigid_residual(pts, stretch) > 0.5, fem.rigid_residual(pts, stretch))
check("no motion at all reads as rigid (0)", fem.rigid_residual(pts, [(0, 0, 0)] * len(pts)) == 0.0)

section("a solver that dies, and one that refuses")
from types import SimpleNamespace  # noqa: E402

real_run = fem._run


def runs(*answers):
    """fem._run answering in turn (exit code, what it printed); how often it was asked."""
    left, asked = list(answers), []

    def fake(argv, cwd, limit_s, what):
        asked.append(limit_s)
        code, said = left.pop(0)
        return SimpleNamespace(returncode=code, stdout=said, stderr=""), 2.0
    fem._run = fake
    return asked


try:
    asked = runs((3221225477, "You are using an executable made on"), (0, "Job finished"))
    done, seconds = fem._run_ccx("ccx", ".", 45.0)
    check("one that dies without a word is run once more, in what is left of the limit",
          done.returncode == 0 and asked == [45.0, 43.0] and seconds == 4.0, (asked, seconds))
    asked = runs((201, "*ERROR in e_c3d: nonpositive jacobian"))
    done, _ = fem._run_ccx("ccx", ".", 45.0)
    check("one that says what is wrong is not", done.returncode == 201 and len(asked) == 1)
    asked = runs((1, ""))
    fem._run_ccx("ccx", ".", 2.5)
    check("nor when no time is left", len(asked) == 1)
finally:
    fem._run = real_run

raise SystemExit(report(min_checks=26))
