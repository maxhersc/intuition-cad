"""`stress`'s inputs and the arithmetic around its solver, with no kernel
(`kernel/athena_kernel/stress_inputs.py`, `fem.py`; GENERATIVE.md section 5).

Neither file imports FreeCAD, so they are loaded as a package from the kernel folder and
tested here on any machine. What is pinned:

  * SOURCES INFORM (SOURCES_INFORM.md, 2026-12-08): every stated figure is USED; a
    `guess`, a missing source or an untagged one is kept and tagged `guess` (the caller's
    own estimate) and never withholds a number; a MISSING number is NOT MEASURED, naming
    it; the yield stress costs only the safety factor; one `source` stands for every
    number that has none of its own;
  * NOTHING IS REFUSED: a force at a point, a moment, a load with no face, a Poisson's
    ratio of 0.5 are each NOT MEASURED with the reason, as an answer a client can read;
  * the finite-element arithmetic that a wrong line would silently spoil: gmsh's mesh
    read back, the node order gmsh and CalculiX disagree on, the consistent nodal load of
    a face (corners carry none, the edge middles a third each, the sum is the force), the
    input deck, the result file, the reaction, the von Mises stress;
  * a solver that is not installed is `Unavailable`, which the query turns into NOT
    MEASURED.

The real solver, the closed forms and every deliberate break are `test_kernel_stress.py`.
"""
import importlib
import importlib.util
import math
import os
import sys
import tempfile

from _harness import ROOT, check, report, section

# The kernel's package, loaded by path (its `__init__` imports nothing), so these two
# FreeCAD-free modules and their relative imports work on any machine.
_spec = importlib.util.spec_from_file_location(
    "athena_kernel", ROOT / "kernel" / "athena_kernel" / "__init__.py",
    submodule_search_locations=[str(ROOT / "kernel" / "athena_kernel")])
_pkg = importlib.util.module_from_spec(_spec)
sys.modules["athena_kernel"] = _pkg
_spec.loader.exec_module(_pkg)
fem = importlib.import_module("athena_kernel.fem")
si = importlib.import_module("athena_kernel.stress_inputs")

import acceptance  # noqa: E402


def nm(fn, *args, **kwargs):
    """The NotMeasured reasons *fn* raises, or None when it does not."""
    try:
        fn(*args, **kwargs)
    except si.NotMeasured as exc:
        return exc.args[0] if isinstance(exc.args[0], list) else [exc.args[0]]
    return None


SRC = "brief: the person's steel"
GOOD = dict(E_gpa=200, E_source=SRC, poisson=0.3, poisson_source=SRC, yield_mpa=250,
            yield_source=SRC, source=None, density_g_cm3=None, density_source=None,
            gravity=False, body_material=None)

section("sources inform: every stated figure is used, its source is carried")
mat, yld, dens = si.parse_material(**GOOD)
check("a modulus, a Poisson's ratio and a yield, each with a source, are taken",
      mat["E"][0] == 200 and mat["nu"][0] == 0.3 and yld[0] == 250 and yld[1] == "brief"
      and dens is None, (mat, yld))
why = nm(si.parse_material, **{**GOOD, "E_gpa": None})
check("no modulus is NOT MEASURED and names it", why and "`E_gpa` is needed" in why[0], why)
mat, yld, dens = si.parse_material(**{**GOOD, "E_source": None})
check("a modulus with no source is USED and recorded as a guess, saying none was given",
      mat["E"][0] == 200 and mat["E"][1] == "guess" and "no source was given" in mat["E"][2], mat)
mat, yld, dens = si.parse_material(**{**GOOD, "E_source": "I read it somewhere"})
check("a source that is not one of the tags is USED as a guess, quoting what was said",
      mat["E"][1] == "guess" and "I read it somewhere" in mat["E"][2], mat)
why = nm(si.parse_material, **{**GOOD, "E_gpa": None, "poisson": None})
check("every reason is given at once (the modulus and the Poisson's ratio)", why and len(why) == 2, why)
mat, yld, dens = si.parse_material(**{**GOOD, "E_source": "guess: PLA is about 3.5 GPa"})
check("a GUESS modulus is USED (no NOT MEASURED), tagged guess with its words kept",
      mat["E"][0] == 200 and mat["E"][1] == "guess" and "PLA is about" in mat["E"][2], mat)
mat, yld, dens = si.parse_material(**{**GOOD, "E_source": "guess", "poisson_source": "guess"})
names, said = si.estimate_words({"E_gpa": mat["E"], "poisson": mat["nu"], "yield_mpa": yld})
check("a guessed modulus and Poisson's ratio are both named as the caller's own estimate",
      names == ["E_gpa", "poisson"] and "own estimate" in said and "E_gpa 200" in said, (names, said))
mat, yld, dens = si.parse_material(**{**GOOD, "poisson_source": "guess"})
check("a GUESSED Poisson's ratio no longer voids the result: taken, tagged guess",
      mat["nu"][0] == 0.3 and mat["nu"][1] == "guess", mat)
mat, yld, dens = si.parse_material(**{**GOOD, "poisson_source": None})
check("a Poisson's ratio with no source is taken as a guess",
      mat["nu"][1] == "guess" and "no source was given" in mat["nu"][2], mat)
why = nm(si.parse_material, **{**GOOD, "poisson": None})
check("a missing Poisson's ratio is still NOT MEASURED", why and "`poisson` is needed" in why[0], why)
why = nm(si.parse_material, **{**GOOD, "poisson": 0.5, "poisson_source": "guess"})
check("a guessed 0.5 is still NOT MEASURED (a math limit)", why and "locks" in why[0], why)
why = nm(si.parse_material, **{**GOOD, "poisson": 0.7, "poisson_source": None})
check("an out-of-range ratio with no source is NOT MEASURED for the range", why and "below 0.5" in why[0], why)
why = nm(si.parse_material, **{**GOOD, "poisson": 0.5})
check("Poisson's ratio of 0.5 (the element locks) is NOT MEASURED, with the reason",
      why and "below 0.5" in why[0] and "locks" in why[0], why)
why = nm(si.parse_material, **{**GOOD, "E_gpa": -3})
check("a negative modulus is NOT MEASURED", why and "above 0" in why[0], why)
why = nm(si.parse_material, **{**GOOD, "E_gpa": "stiff"})
check("a modulus that is not a number is NOT MEASURED", why and "must be a number" in why[0], why)
mat, yld, dens = si.parse_material(**{**GOOD, "yield_mpa": None, "yield_source": None})
check("no yield stress costs only the safety factor: the solve still goes ahead", yld is None)
mat, yld, dens = si.parse_material(**{**GOOD, "yield_source": None})
check("a yield stress with no source is USED as a guess (a safety factor is given)",
      yld[0] == 250 and yld[1] == "guess" and "no source" in yld[2], yld)
mat, yld, dens = si.parse_material(**{**GOOD, "yield_source": "guess"})
check("a GUESS yield is taken and marked as a guess (the answer says GUESS)", yld[1] == "guess", yld)
mat, yld, dens = si.parse_material(**{**GOOD, "E_source": None, "poisson_source": None,
                                      "yield_source": None, "source": "datasheet: AISI 1018"})
check("one `source` stands for every number that has none of its own",
      mat["E"][1] == "datasheet" and mat["nu"][1] == "datasheet" and yld[1] == "datasheet")
why = nm(si.parse_material, **{**GOOD, "gravity": True})
check("gravity with no density and no material is NOT MEASURED, naming what to give",
      why and "needs a density" in why[0] and "density_g_cm3" in why[0], why)
_, _, dens = si.parse_material(**{**GOOD, "gravity": True, "density_g_cm3": 7.85})
check("a density with no source is USED as a guess", dens[0] == 7.85 and dens[1] == "guess", dens)
_, _, dens = si.parse_material(**{**GOOD, "gravity": True, "density_g_cm3": 7.85,
                                  "density_source": "guess"})
check("a GUESS density is USED, tagged guess", dens[0] == 7.85 and dens[1] == "guess", dens)
_, _, dens = si.parse_material(**{**GOOD, "gravity": True, "density_g_cm3": 7.85,
                                  "density_source": "brief: steel"})
check("a sourced density is taken", dens[0] == 7.85 and dens[1] == "brief")
_, _, dens = si.parse_material(**{**GOOD, "gravity": True,
                                  "body_material": {"density_g_cm3": 1.24, "name": "PLA"}})
check("the body's own material density is used and said to cite no datasheet",
      dens[0] == 1.24 and "cites no datasheet" in dens[2], dens)

section("nothing is refused: what the solver cannot take is NOT MEASURED, with why")
why = nm(si.parse_loads, [{"at": [1, 2, 3], "force_n": [0, 0, -10]}])
check("a force at a POINT is NOT MEASURED: no finite stress, so it would only measure the mesh",
      why and "force at a POINT" in why[0] and "only measure the mesh" in why[0]
      and "`faces`" in why[0], why)
why = nm(si.parse_loads, [{"point": [1, 2, 3], "force_n": [0, 0, -10]}])
check("  ...whatever the key it is written with", why and "POINT" in why[0], why)
why = nm(si.parse_loads, [{"faces": 'faces(at="max x")', "moment_nmm": [0, 5, 0]}])
check("a moment is NOT MEASURED, and says how to apply one (a pair of forces)",
      why and "moment" in why[0] and "pair of opposite forces" in why[0], why)
why = nm(si.parse_loads, [{"force_n": [0, 0, -10]}])
check("a load with no face is NOT MEASURED", why and "names no `faces`" in why[0], why)
why = nm(si.parse_loads, [{"faces": 'faces(at="max x")'}])
check("a load that is neither a force nor a pressure is NOT MEASURED",
      why and "exactly one of" in why[0], why)
why = nm(si.parse_loads, [{"faces": 'faces(at="max x")', "force_n": [0, 0, 1], "pressure_mpa": 2}])
check("  ...nor both", why and "exactly one of" in why[0], why)
why = nm(si.parse_loads, [{"faces": 'faces(at="max x")', "forces": [0, 0, 1]}])
check("a field it does not have is named, with the ones it has", why and "has no field 'forces'" in why[0], why)
why = nm(si.parse_loads, [{"faces": 'faces(at="max x")', "force_n": [0, 0]}])
check("a force that is not three numbers is NOT MEASURED", why and "[x, y, z]" in why[0], why)
why = nm(si.parse_loads, "a big push")
check("`loads` that is not a list is NOT MEASURED", why and "list of" in why[0], why)
loads = si.parse_loads([{"faces": 'faces(at="max x")', "force_n": [0, 0, -100]},
                        {"faces": ['faces(at="max z")', 'faces(at="min z")'], "pressure_mpa": 2}])
check("a force on faces and a pressure on two selectors are taken",
      loads == [(['faces(at="max x")'], "force", (0.0, 0.0, -100.0)),
                (['faces(at="max z")', 'faces(at="min z")'], "pressure", 2.0)], loads)
check("a single load object stands for a list of one",
      si.parse_loads({"faces": 'faces(at="max x")', "force_n": [1, 0, 0]})[0][1] == "force")
check("no loads is no loads (the caller decides if gravity is enough)", si.parse_loads(None) == [])
check("selectors: a string, a list, nothing, or a refusal-in-words",
      si.selectors('faces(at="min x")', "fixed") == ['faces(at="min x")']
      and si.selectors(None, "fixed") == [] and nm(si.selectors, 7, "fixed"))
ans = si.not_measured(["a", "b"], solver_failed=True)
check("a NOT MEASURED answer has a status, the reasons, a summary that opens NOT MEASURED, the assumptions",
      ans["measured"] is False and ans["status"] == "NOT MEASURED" and ans["reasons"] == ["a", "b"]
      and ans["summary"] == "NOT MEASURED: a; b" and ans["assumptions"] and ans["solver_failed"])
check("the mesh size from a body's extents: 2.5 across the thin side, 20 along the long one",
      si.default_mesh((100, 10, 10)) == 4.0 and si.default_mesh((10, 10, 10)) == 0.5
      and abs(si.default_mesh((1000, 1000, 1)) - (1000 / 120)) < 1e-9, si.default_mesh((100, 10, 10)))
check("the element count is estimated from the volume (a 1 mm mesh of a 10 x 10 x 100 bar: about 100 000)",
      95_000 < si.estimate(10000, 1.0) < 105_000 and si.estimate(10000, 0.5) > si.MAX_ELEMENTS)

section("the arithmetic around the solver")
A = (0.0, 0.0, 0.0)
tri = [(0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (0.0, 2.0, 0.0),
       (1.0, 0.0, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0)]
area, n = fem.tri_area_normal(tri[0], tri[1], tri[2])
check("the area and the normal of a triangle (right-handed)", area == 2.0 and n == (0.0, 0.0, 1.0), (area, n))
area, n = fem.tri_area_normal(tri[0], tri[2], tri[1])
check("  ...and a turned one points the other way", n == (0.0, 0.0, -1.0))
forces = fem.consistent_nodal_forces((0, 1, 2, 3, 4, 5), tri, (0.0, 0.0, -3.0))
check("a uniform traction: the corners carry none and each edge middle a third of the force",
      set(forces) == {3, 4, 5} and all(abs(f[2] + 2.0) < 1e-12 for f in forces.values()), forces)
check("  ...and the forces sum to traction x area (-6 N)", abs(sum(f[2] for f in forces.values()) + 6.0) < 1e-12)
into: dict = {}
fem.add_forces(into, forces)
fem.add_forces(into, forces)
check("forces from neighbouring triangles add at a shared node", into[3] == (0.0, 0.0, -4.0), into)
check("von Mises: uniaxial stress is itself", abs(fem.von_mises((100, 0, 0, 0, 0, 0)) - 100) < 1e-12)
check("  ...pure shear is root three times it", abs(fem.von_mises((0, 0, 0, 10, 0, 0)) - 10 * math.sqrt(3)) < 1e-12)
check("  ...a hydrostatic state has none", fem.von_mises((50, 50, 50, 0, 0, 0)) < 1e-12)
check("  ...equal and opposite principal stresses are root three times one",
      abs(fem.von_mises((10, -10, 0, 0, 0, 0)) - 10 * math.sqrt(3)) < 1e-12)
check("gmsh's tetrahedron to CalculiX's: the corners and four edge middles agree, the last two swap",
      fem.CCX_ORDER == (0, 1, 2, 3, 4, 5, 6, 7, 9, 8))

MSH = """$MeshFormat
2.2 0 8
$EndMeshFormat
$Nodes
10
1 0 0 0
2 1 0 0
3 0 1 0
4 0 0 1
5 0.5 0 0
6 0.5 0.5 0
7 0 0.5 0
8 0 0 0.5
9 0 0.5 0.5
10 0.5 0 0.5
$EndNodes
$Elements
2
1 9 2 0 1 1 2 3 5 6 7
2 11 2 0 1 1 2 3 4 5 6 7 8 9 10
$EndElements
"""
mesh = fem.parse_msh2(MSH)
check("a gmsh 2.2 mesh is read: its nodes, its 10-node tetrahedron and its 6-node triangle",
      len(mesh.nodes) == 10 and mesh.tets == [(0, 1, 2, 3, 4, 5, 6, 7, 8, 9)]
      and mesh.tris == [(0, 1, 2, 4, 5, 6)], (mesh.tets, mesh.tris))
try:
    fem.parse_msh2(MSH.replace("2 11 2 0 1", "2 2 2 0 1"))
    said = ""
except fem.Unavailable as exc:
    said = str(exc)
check("a mesh with no tetrahedra is said in words (not a closed solid)", "no tetrahedra" in said, said)

boundary = fem.Boundary(fixed={0, 1, 2}, forces={3: (0.0, 0.0, -5.0)})
inp = fem.write_inp(mesh, boundary, fem.Material(200000.0, 0.3, 7.85e-9))
check("the input deck holds the nodes, the element in CalculiX's order, the material and the fixed nodes",
      "*ELEMENT, TYPE=C3D10" in inp and "1, 1, 2, 3, 4, 5, 6, 7, 8,\n10, 9" in inp
      and "200000, 0.3" in inp and "*DENSITY" in inp and "NFIX, 1, 3" in inp and "1, 2, 3" in inp, inp)
check("  ...the force as a CLOAD on the right node and degree of freedom, and no gravity",
      "*CLOAD\n4, 3, -5" in inp and "GRAV" not in inp, inp)
check("  ...asks for the displacement and stress at every node and the reaction summed over the fixed nodes",
      "U, S" in inp and "*NODE PRINT, NSET=NFIX, TOTALS=ONLY\nRF" in inp)
inp = fem.write_inp(mesh, fem.Boundary(fixed={0}, gravity=(0.0, 0.0, -9806.65)),
                    fem.Material(200000.0, 0.3, 7.85e-9))
check("gravity is a DLOAD GRAV along -z in mm/s2", "EALL, GRAV, 9806.65, 0, 0, -1" in inp, inp)
inp = fem.write_inp(mesh, fem.Boundary(fixed={0}), fem.Material(200000.0, 0.3))
check("no density is none written (a solve without gravity needs none)", "*DENSITY" not in inp)

FRD = """    1C
 -4  DISP        4    1
 -5  D1          1    2    1    0
 -5  D2          1    2    2    0
 -5  D3          1    2    3    0
 -5  ALL         1    2    0    0    1ALL
 -1         1 1.00000E-03-2.00000E-03 3.00000E-03
 -1         2 0.00000E+00 0.00000E+00-4.00000E-03
 -3
 -4  STRESS      6    1
 -5  SXX         1    4    1    1
 -1         1 1.00000E+02 0.00000E+00 0.00000E+00 0.00000E+00 0.00000E+00 0.00000E+00
 -1         2-5.00000E+01 5.00000E+01 0.00000E+00 1.00000E+00 2.00000E+00 3.00000E+00
 -3
 9999
"""
u, s = fem.parse_frd(FRD, 2)
check("a CalculiX result file gives each node's displacement and its six stress components",
      u == [(0.001, -0.002, 0.003), (0.0, 0.0, -0.004)]
      and s[1] == (-50.0, 50.0, 0.0, 1.0, 2.0, 3.0) and s[0][0] == 100.0, (u, s))
try:
    fem.parse_frd(FRD, 3)
    said = ""
except fem.Unavailable as exc:
    said = str(exc)
check("a result file that is short of the mesh is said in words, not read as zeros",
      "did not finish" in said, said)
DAT = """

 total force (fx,fy,fz) for set NFIX and time  0.1000000E+01

        -1.234500E-01  2.000000E+00 -1.000000E+02
"""
check("the reaction is read from the printed total", fem.parse_dat_reaction(DAT) == (-0.12345, 2.0, -100.0))
try:
    fem.parse_dat_reaction("nothing")
    said = ""
except fem.Unavailable as exc:
    said = str(exc)
check("a missing reaction is said in words", "no reaction force" in said, said)

section("a solver that is not installed is NOT MEASURED, never a crash")
work = tempfile.mkdtemp(prefix="athena-stress-inputs-")
old = {k: os.environ.get(v) for k, v in fem.TOOLS.items()}
try:
    for name, var in fem.TOOLS.items():
        os.environ[var] = os.path.join(work, "no-such-" + name)
    check("a tool named by the environment that is not there is not found",
          fem.find_tool("gmsh") is None and fem.find_tool("ccx") is None)
    try:
        fem.mesh_gmsh(os.path.join(work, "x.brep"), 2.0, work, 5.0)
        said = ""
    except fem.Unavailable as exc:
        said = str(exc)
    check("meshing with no gmsh says so, in words", "`gmsh` was not found" in said, said)
    try:
        fem.solve(mesh, boundary, fem.Material(200000.0, 0.3), work, 5.0)
        said = ""
    except fem.Unavailable as exc:
        said = str(exc)
    check("solving with no ccx says so, in words", "`ccx` (CalculiX) was not found" in said, said)
finally:
    for name, var in fem.TOOLS.items():
        if old[name] is None:
            os.environ.pop(var, None)
        else:
            os.environ[var] = old[name]

section("the acceptance kinds `fem_stress` and `fem_displacement`: declared, and read from a scripted answer")
A = acceptance


def declare(**fields):
    merged, _, _ = A.merge([], [fields])
    return merged[0]


COMMON = dict(body="bar", fixed='faces(at="min x")',
              loads=[{"faces": 'faces(at="max x")', "force_n": [0, 0, -100]}],
              E_gpa=200, E_source=SRC, poisson=0.3, poisson_source=SRC, yield_mpa=250, yield_source=SRC)
item = declare(id="s1", says="stays under 100 MPa", kind="fem_stress", max_stress_mpa=100,
               limit_source="brief: the person's 100 MPa", **COMMON)
check("a finite-element stress item is declared with a limit and its source (a measured kind)",
      item["kind"] == "fem_stress" and item["limits"] == {"max_stress_mpa": 100.0}
      and item["limit_source"].startswith("brief") and item["region"] == "away"
      and "problem" not in item and "fem_stress" in A.DEEP, item)
check("  ...and it is described in words", "von Mises stress away from the supports of bar" in A.describe(item)
      and "[limit: brief" in A.describe(item), A.describe(item))
for kwargs, raw, label in ((dict(max_stress_mpa=100), None, "a limit with no source"),
                           (dict(max_stress_mpa=100, limit_source="my hunch"), "my hunch",
                            "a source that is not a tag")):
    kept = declare(**{**COMMON, **kwargs, "id": "ok", "says": "x", "kind": "fem_stress"})
    check(f"{label} is a measured item, its limit kept as the caller's own estimate (SOURCES_INFORM.md)",
          kept["kind"] == "fem_stress" and kept["limit_source"].startswith("guess")
          and (raw is None or raw in kept["limit_source"]), kept)
for kwargs, wanted, label in (
        (dict(limit_source="brief: x"), "give a limit", "no limit"),
        (dict(min_safety_factor=2, limit_source="brief: x", E_gpa=None), "yield_mpa", "a safety factor with no yield")):
    fields = {**COMMON, **kwargs, "id": "bad", "says": "x", "kind": "fem_stress"}
    if "min_safety_factor" in kwargs:
        fields.pop("yield_mpa"), fields.pop("yield_source")
        fields.pop("E_gpa", None)
        fields["E_gpa"] = 200
    kept = declare(**fields)
    check(f"{label} is KEPT and cannot be measured as written (nothing is refused), naming it",
          kept["kind"] == "stated" and wanted in kept["problem"], kept)
kept = declare(id="no-loads", says="x", kind="fem_stress", max_stress_mpa=1, limit_source="brief: x",
               body="bar", fixed="faces(at=\"min x\")")
check("an item with no loads and no gravity says what to give", "loads" in kept["problem"], kept)
kept = declare(id="stray", says="x", kind="fem_stress", max_stress_mpa=1, limit_source="brief: x",
               bogus=3, **COMMON)
check("a field the kind does not have is named", "bogus" in kept["problem"], kept)

STATE = {"bodies": [{"name": "bar", "volume_cm3": 10.0, "bounding_box_mm": {"min": [0, 0, 0], "max": [100, 10, 10]}}]}


def answer(**over):
    base = {"measured": True, "max_von_mises_mpa": 120.0, "max_displacement_mm": 0.2,
            "peak_at_constraint": True, "peak_away_from_constraints": {"von_mises_mpa": 54.1, "min_distance_mm": 10.0},
            "guessed": False, "warnings": [], "mesh": {"size_mm": 4.0},
            "inputs": {"yield_mpa": {"value": 250.0, "source": SRC}}}
    base.update(over)
    return base


def read(it, got):
    calls = []

    def measure(query, **args):
        calls.append((query, args))
        return got
    result = A.evaluate([it], STATE, measure=measure, held=False)
    return result[0], calls


r, calls = read(item, answer())
check("a stress away from the supports under its limit PASSES, and the item's own arguments went to `stress`",
      r.status == A.PASS and calls[0][0] == "stress" and calls[0][1]["fixed"] == COMMON["fixed"]
      and "max_stress_mpa" not in calls[0][1] and "54.10 MPa" in r.measured and "not checked for convergence" in r.measured,
      (r.status, r.measured))
r, _ = read(item, answer(peak_away_from_constraints={"von_mises_mpa": 140.0, "min_distance_mm": 10.0}))
check("  ...over its limit it FAILS with the number", r.status == A.FAIL and "140.00 MPa" in r.measured, r.measured)
r, _ = read(item, answer(measured=False, summary="NOT MEASURED: `E_gpa` is needed"))
check("a solve that was not made is NOT MEASURED, with its reason", r.status == A.UNMEASURED
      and "`E_gpa` is needed" in r.measured, r.measured)
r, _ = read(item, answer(peak_away_from_constraints=None))
check("no node far enough from the supports is NOT MEASURED, never a pass", r.status == A.UNMEASURED)
peak = declare(id="s2", says="x", kind="fem_stress", max_stress_mpa=100, limit_source="brief: x",
               region="peak", **COMMON)
r, _ = read(peak, answer(max_von_mises_mpa=60.0))
check("region `peak` with the peak AT a constraint edge is NOT MEASURED even under the limit (a singularity)",
      r.status == A.UNMEASURED and "depends on the mesh" in r.measured, r.measured)
r, _ = read(peak, answer(max_von_mises_mpa=60.0, peak_at_constraint=False))
check("  ...but a peak away from any constraint is judged", r.status == A.PASS)
guess = declare(id="s3", says="x", kind="fem_stress", max_stress_mpa=100, limit_source="guess",
                **COMMON)
r, _ = read(guess, answer())
check("a limit whose source is a GUESS is judged on the number (PASS), named an estimate",
      r.status == A.PASS and "own estimate of the limit" in r.measured, r.measured)
r, _ = read(item, answer(warnings=["the reaction does not equal the load (off by 9 N of 100 N): the "
                                   "setup is not what was meant, do not trust the numbers"]))
check("a reaction that does not equal the load is NOT MEASURED", r.status == A.UNMEASURED
      and "reaction does not equal" in r.measured, r.measured)
factor = declare(id="s4", says="x", kind="fem_stress", min_safety_factor=3, **{**COMMON})
r, _ = read(factor, answer())
check("a safety factor is the yield over the stress away from the supports (250 / 54.1 = 4.62)",
      r.status == A.PASS and "4.62" in r.measured, r.measured)
r, _ = read(factor, answer(peak_away_from_constraints={"von_mises_mpa": 100.0, "min_distance_mm": 10.0}))
check("  ...and below its minimum it FAILS", r.status == A.FAIL and "2.5" in r.measured, r.measured)
r, _ = read(factor, answer(guessed=True, yield_guessed=True, estimates=["yield_mpa"]))
check("  ...and with a GUESSED yield stress it is judged (PASS), the yield named an estimate",
      r.status == A.PASS and "own estimate of yield_mpa" in r.measured, r.measured)
A.AGENT_FIGURES_PASS = False
r, _ = read(factor, answer(guessed=True, yield_guessed=True, estimates=["yield_mpa"]))
check("  ...with AGENT_FIGURES_PASS off it reads NOT MEASURED, as before 2026-12-08",
      r.status == A.UNMEASURED and "own estimate of yield_mpa" in r.measured, r.measured)
r, _ = read(item, answer(estimates=["E_gpa"], E_guessed=True))
check("  ...and so does a guessed modulus (the solve itself is made either way)",
      r.status == A.UNMEASURED, r.measured)
A.AGENT_FIGURES_PASS = True
r, _ = read(factor, answer(inputs={}))
check("  ...and with no yield stress given it is NOT MEASURED", r.status == A.UNMEASURED
      and "yield_mpa" in r.measured, r.measured)
conv = declare(id="s5", says="x", kind="fem_stress", max_stress_mpa=100, limit_source="brief: x",
               converge=True, **COMMON)
r, _ = read(conv, answer(convergence={"ran": True, "peak_away_converged": False,
                                       "max_displacement_change": 0.01}))
check("a mesh that was asked to converge and did not is NOT MEASURED, not a pass",
      r.status == A.UNMEASURED and "NOT CONVERGED" in r.measured, r.measured)
r, _ = read(conv, answer(convergence={"ran": True, "peak_away_converged": True}))
check("  ...one that did, is judged and says so", r.status == A.PASS and "not checked" not in r.measured, r.measured)
disp = declare(id="d1", says="the bar sags under 0.5 mm", kind="fem_displacement", max_displacement_mm=0.5,
               limit_source="brief: the person's 0.5 mm", **COMMON)
r, _ = read(disp, answer())
check("a displacement under its limit PASSES", r.status == A.PASS and "0.2 mm" in r.measured, r.measured)
r, _ = read(disp, answer(max_displacement_mm=0.9))
check("  ...over it FAILS with the number", r.status == A.FAIL and "0.9 mm" in r.measured, r.measured)
r, _ = read(disp, answer(measured=False, summary="NOT MEASURED: `gmsh` was not found"))
check("  ...and with no solver it is NOT MEASURED", r.status == A.UNMEASURED and "gmsh" in r.measured)
check("a finite-element item cannot be measured by the cheap pass (no kernel): UNCHECKED, not a pass",
      A.evaluate([disp], STATE, measure=None, held=False)[0].status == A.UNCHECKED)

raise SystemExit(report(min_checks=85))
