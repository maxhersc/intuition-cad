"""The fitted airflow engine without FreeCAD and without OpenFOAM (docs/sim/fitted-airflow.md):
where the program comes from and what is said when it is missing, the files a case is written
as, what is read back from its answers, when a run is taken to have settled, and how a run is
started, looked at and stopped. The engine here is a stand-in made of small scripts; the real
one is `test_kernel_flow_fitted.py`'s."""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from _harness import check, report, section

from _tet_box import kernel_module, need_scipy

need_scipy()
import numpy as np  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="athena-cfd-test-"))
os.environ["AI_CAD_AIRFLOW_HOME"] = str(TMP / "home")
for name in ("AI_CAD_OPENFOAM", "WM_PROJECT_DIR", "CONDA_PREFIX", "AI_CAD_AIRFLOW_KEEP_FILES", "AI_CAD_AIRFLOW_KEEP_GB",
             "AI_CAD_AIRFLOW_FREE_GB"):
    os.environ.pop(name, None)
fetch, mesh, flat, case, engine = (kernel_module(f"cfd_{n}") for n in ("fetch", "mesh", "flat", "case", "engine"))


def near(got, want, fraction):
    return got is not None and abs(got - want) <= fraction * abs(want)


def script(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


section("where the program comes from")
check("each download is pinned by its size or build, and by SHA-256, and says its publisher", all(
    len(s.sha256) == 64 and s.publisher and s.version.startswith("v2") and (s.size and s.url.startswith("https://")
                                                                          or s.package) for s in fetch.SOURCES.values()))
os.environ["AI_CAD_OPENFOAM"] = str(TMP / "nothing")
check("one that is named and is none is not passed over for another", fetch.find() is None
      and str(TMP / "nothing") in fetch.missing(), fetch.missing())
del os.environ["AI_CAD_OPENFOAM"]
words = fetch.missing()
if fetch.machine() in fetch.SOURCES:
    check("missing: its size, its publisher, its licence and the command", all(w in words for w in (
        "MB", "GPL", "--get", "cfd_fetch.py", fetch.SOURCES[fetch.machine()].publisher)), words)

FAKE = TMP / "OpenFOAM-v2612"
script(FAKE / "etc" / "bashrc", 'export WM_PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"\n'
       'export WM_PROJECT_VERSION=v2612 A_LINE="two words=and more"\nexport PATH="$WM_PROJECT_DIR/bin:$PATH"\n')
script(FAKE / "bin" / "simpleFoam", "#!/bin/sh\nexit 0\n")
got = fetch._as_program(FAKE)
check("an installation's folder is known by its etc/bashrc", got == fetch.Program("tree", str(FAKE), "v2612"), got)
with fetch.ready(got) as (env, _):
    check("its programs get the environment its own file sets, whole", env["A_LINE"] == "two words=and more"
          and Path(shutil.which("simpleFoam", path=env["PATH"])).samefile(FAKE / "bin" / "simpleFoam"), env.get("PATH"))
other = TMP / "openfoam11"
script(other / "etc" / "bashrc", "export WM_PROJECT_VERSION=11\n")
check("the other project of the same name, whose files differ, is not taken for it", fetch._as_program(other) is None)

section("getting it")


def source(data, **more):
    return fetch.Source("v2612", "a test", 1, 1, "app.zip", hashlib.sha256(data).hexdigest(), "test://app.zip", len(data),
                        **more)


def packed(image):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("OpenFOAM-v2612.app/Contents/Resources/OpenFOAM-v2612.dmg", image)
        z.writestr("OpenFOAM-v2612.app/Contents/MacOS/applet", b"never opened")
    return out.getvalue()


INNER = "OpenFOAM-v2612.app/Contents/Resources/OpenFOAM-v2612.dmg"
data = packed(b"not an image")
bad = source(data, inner=INNER)
try:
    fetch.fetch(say=lambda *_: None, opener=lambda u: io.BytesIO(data + b"!"), source=bad)
    said = ""
except fetch.FetchError as exc:
    said = str(exc)
check("a download that is not the published file is deleted and nothing is installed",
      "not the file" in said and not list(fetch.home().iterdir()), said)
if sys.platform == "darwin":
    image = TMP / "small.dmg"
    done = subprocess.run(["hdiutil", "create", "-quiet", "-srcfolder", str(FAKE), "-volname", "foam", "-format", "UDZO",
                           str(image)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    check("(a small disk image was made to test with)", done.returncode == 0, done.stderr)
    data = packed(image.read_bytes())
    program = fetch.fetch(say=lambda *_: None, opener=lambda u: io.BytesIO(data), source=source(data, inner=INNER))
    check("only the disk image is kept, and it is found", program.kind == "image" and [
        p.name for p in fetch.home().iterdir() if p.suffix or p.name == "conda"] == ["OpenFOAM-v2612.dmg"]
        and fetch.find() == program, list(fetch.home().iterdir()))
    with fetch.ready(program) as (env, _):
        with fetch.ready(program) as (again, _):
            pass
        still = fetch._attached(program.path)
        check("it is attached while anything uses it, by two at once", still and all(
              os.path.samefile(e["WM_PROJECT_DIR"], still) for e in (env, again)) and Path(still, "etc", "bashrc").is_file(), still)
    check("and detached after the last", fetch._attached(program.path) is None)
    fetch.remove(say=lambda *_: None)
    check("--remove deletes it", fetch.find() is None)

if os.name != "nt":
    CONDA = TMP / "conda-env"
    for name in ("lib/mpich-3.3/libPstream.so", "lib/dummy/libPstream.so", "bin/simpleFoam", "bin/mpiexec"):
        (CONDA / name).parent.mkdir(parents=True, exist_ok=True)
        (CONDA / name).touch()
    start = CONDA / "etc" / "conda" / "activate.d" / "openfoam_activate.sh"
    start.parent.mkdir(parents=True)
    start.write_text('export WM_PROJECT_DIR="${CONDA_PREFIX}"\n')
    alone = fetch.Program("conda", str(CONDA), "v2412")
    with fetch.ready(alone) as (_, mpi):
        check("a conda build whose programs would find only the stand-in for MPI gets one core", mpi is None)
    fetch._side_by_side(CONDA)
    with fetch.ready(alone) as (env, mpi):
        check("the library is put where its programs look for it, before the stand-in",
              (CONDA / "lib" / "sys-mpich" / "libPstream.so").samefile(CONDA / "lib" / "mpich-3.3" / "libPstream.so")
              and mpi(4) == [str(CONDA / "bin" / "mpiexec"), "-n", "4"]
              and env["LD_LIBRARY_PATH"].split(":")[1].endswith("sys-mpich"), env.get("LD_LIBRARY_PATH"))
        check("and it keeps to this computer's own loopback, not its network cards", env["UCX_NET_DEVICES"] == os.environ.get(
            "UCX_NET_DEVICES", "lo"))

named = os.environ.pop("AI_CAD_AIRFLOW_HOME", None)
try:
    usual = fetch.home().relative_to(Path.home())
finally:
    if named is not None:
        os.environ["AI_CAD_AIRFLOW_HOME"] = named
check("the usual folder adds no space to the path, which OpenFOAM cannot run from", " " not in str(usual), usual)
os.environ["AI_CAD_AIRFLOW_HOME"] = str(TMP / "with a space")
try:
    with fetch.ready(got):
        said = ""
except fetch.FetchError as exc:
    said = str(exc)
finally:
    if named is None:
        del os.environ["AI_CAD_AIRFLOW_HOME"]
    else:
        os.environ["AI_CAD_AIRFLOW_HOME"] = named
check("a folder with one is said, with what names another", "space" in said and "AI_CAD_AIRFLOW_HOME" in said, said)
with tempfile.TemporaryDirectory() as folder:
    keeps = kernel_module("cfd_case")
    keeps.write_relaxation(Path(folder), keeps.RELAX[0])
    check("the gradient is kept: a build that transposes one in place gets it wrong", "cache {grad(U);}" in (
        Path(folder) / "system" / "fvSolution").read_text())

section("the mesh's files")
BALL = np.array([[(1, 0, 0), (0, 1, 0), (0, 0, 1)], [(0, 1, 0), (-1, 0, 0), (0, 0, 1)], [(-1, 0, 0), (0, -1, 0), (0, 0, 1)],
                 [(0, -1, 0), (1, 0, 0), (0, 0, 1)], [(0, 1, 0), (1, 0, 0), (0, 0, -1)], [(-1, 0, 0), (0, 1, 0), (0, 0, -1)],
                 [(0, -1, 0), (-1, 0, 0), (0, 0, -1)], [(1, 0, 0), (0, -1, 0), (0, 0, -1)]], float) * 0.1
check("a closed skin has no loose edges, one with a triangle gone has three",
      mesh.open_edges(BALL, 1e-9) == 0 and mesh.open_edges(BALL[1:], 1e-9) == 3)
count, first = mesh.layers_for(0.02, 40.0, 1.0, 1.5e-5)
u_tau = 40 * (0.5 * 0.058 / (40 / 1.5e-5) ** 0.2) ** 0.5
check("the first layer's middle is put where a wall function is made for", near(first / 2 * u_tau / 1.5e-5, 50, 1e-9), first)
check("the layers grow until they meet the cells", 0.3 < first * mesh.GROWTH ** (count - 1) / 0.02 < 0.7, count)
check("in slow flow, where that is thicker than the cell, the cells resolve it", mesh.layers_for(
    0.001, 0.1, 0.01, 1.5e-5) == (3, 0.00025))
M = mesh.Mesh(np.array([-2.0, 0, -1]), np.array([4.0, 2, 1]), 0.4, [mesh.Skin("b0", 0, BALL, 0.05, 4, 1e-3, [BALL[0]])],
              [(np.array([-0.2, 0, -0.2]), np.array([0.5, 0.2, 0.2]), 0.1)], {
                  "x0": "patch", "x1": "patch", "y0": "symmetry", "y1": "patch", "z0": "wall", "z1": "patch"}, (4, 1e-3),
              (-1.9, 1.1, 0.1))
check("a size is met by whole halvings", M.level(0.05) == 3 and M.size(0.05) == 0.05 and M.level(0.4) == 0)
C = mesh.coarser(M, 1.4)
check("the second mesh is coarser in every size, the layers' too", near(C.size(0.05 * 1.4), 0.07, 1e-9)
      and near(C.skins[0].first, 1.4e-3, 1e-9) and 1.4 < mesh.expected_cells(M) / mesh.expected_cells(C) < 3,
      (mesh.expected_cells(M), mesh.expected_cells(C)))
where = TMP / "case"
mesh.write(where, M, 4, 10 ** 6)
text = (where / "system" / "snappyHexMeshDict").read_text()
check("skin, box, ground and layers are asked for by name", all(w in text for w in (
    "b0 {level (3 3)", "levels ((1e15 2))", "z0 {nSurfaceLayers 4", "b0 {nSurfaceLayers 4; firstLayerThickness 0.001",
    'file "b0.eMesh"')), text)
edge = [np.array([[-0.1, 0.1, 0.0], [0.1, 0.1, 0.0]])]
T = mesh.Mesh(M.lo, M.hi, M.base, M.skins, M.boxes, M.sides, M.side_layers, M.inside, [(0, edge, 0.0125)])
mesh.write(TMP / "thin", T, 1, 10 ** 6)
keen = (TMP / "thin" / "system" / "snappyHexMeshDict").read_text()
check("a body's thin edges get cells of their own, its skin leave to halve once more, and they are counted",
      'file "thin0.eMesh"; level 5' in keen and "b0 {level (3 4)" in keen and mesh.coarser(T, 1.4).thin[0][2] == 0.0125 * 1.4
      and mesh.expected_cells(T) > mesh.expected_cells(M) + 400, (mesh.expected_cells(T), mesh.expected_cells(M)))
check("four processes share the domain by its long ways", mesh.hierarchical(4, [6, 2, 2]) == [4, 1, 1]
      and mesh.hierarchical(6, [2, 2, 1]) in ([3, 2, 1], [2, 3, 1]), mesh.hierarchical(6, [2, 2, 1]))
moved = mesh.through_the_sides(BALL + [0, 0, 0.9], M.lo, M.hi, 0.02)
check("a body that ends on a side is carried a little past it", near(moved[..., 2].max(), 1.02, 1e-9)
      and near(moved[..., 2].min(), 0.8, 1e-9), moved[..., 2].max())
LAYERS = """patch faces        layers        overall thickness
            target   mesh     [m]       [%]
----- -----    -----    ----     ---       ---
b0 3586     5        4.44     0.000931 77.3


"""
check("the mesher's table of layers is read", mesh.read_layers("noise\n" + LAYERS, {"b0"}) == {
    "b0": {"layers": 4.44, "thickness_m": 0.000931, "share": 0.773}}, mesh.read_layers(LAYERS, {"b0"}))
said = mesh.read_check("    cells:            612\n ***High aspect ratio cells found, Max aspect ratio: 2000\n\nFailed 1 mesh checks.\n")
check("so are its checker's faults", said["cells"] == 612 and not said["ok"] and len(said["faults"]) == 1, said)

section("a section's mesh")
round_ = np.array([(np.cos(t), np.sin(t)) for t in np.linspace(0, 2 * np.pi, 401)]) * 0.05
line = flat.spaced(round_, 0.05, closed=True)
size = np.linalg.norm(np.diff(line, axis=0), axis=1)
check("a line is drawn finer where it bends", near(size.max(), 0.12 * 0.05, 0.1), size.max())
points, patches = flat.outline([(round_, "b0")], 0.02)
loop = flat.Loop(points, patches, 0, 0.02, 1e-5, 20, lambda c: flat.outline([(round_, "b0")], c))
F = flat.Flat(1, np.array([-1.0, 0, -1]), np.array([2.0, 0.1, 1]), [loop], {
    "x0": "patch", "x1": "patch", "z0": "wall", "z1": "patch"}, base=0.2, side_layers=(20, 1e-5))
text = flat.geo(F)
check("layers are asked for along the outline and along the wall it stands over", text.count("BoundaryLayer Field") == 2
      and "PointsList" in text and 'Physical Curve("z0")' in text)
check("no layer is thicker than a third of the gap to another", flat.geo(flat.Flat(1, F.lo, np.array([2.0, 0.1, 0.0501]), [
    loop], {**F.sides, "z1": "wall"}, base=0.2)).count("Thickness = 3.5e-05") == 1)
(where / "section.msh").write_text("""$MeshFormat
2.2 0 8
$EndMeshFormat
$PhysicalNames
2
1 1 "b0"
2 2 "fluid"
$EndPhysicalNames
$Nodes
6
1 0 0 0
2 1 0 0
3 1 1 0
4 0 1 0
5 2 0 0
6 2 1 0
$EndNodes
$Elements
8
1 1 2 1 1 1 2
2 1 2 1 1 2 5
3 1 2 1 1 5 6
4 1 2 1 1 6 3
5 1 2 1 1 3 4
6 1 2 1 1 4 1
7 3 2 2 1 1 2 3 4
8 3 2 2 1 2 3 6 5
$EndElements
""")
n = flat.to_foam(where, 1, 0.0, 0.1, {})
poly = where / "constant" / "polyMesh"
faces = [[int(v) for v in row[2:-1].split()] for row in (poly / "faces").read_text().splitlines() if row[:2] == "4("]
spots = np.array([[float(v) for v in row[1:-1].split()] for row in (poly / "points").read_text().splitlines()
                  if row.startswith("(") and len(row) > 1])
owner = [int(v) for v in (poly / "owner").read_text().splitlines() if v.isdigit()][1:]
centre = {0: [0.5, 0.05, 0.5], 1: [0.5, 0.05, 1.5]}     # along y the section's own axes are z and x
outward = all(np.dot(np.cross(spots[f[1]] - spots[f[0]], spots[f[2]] - spots[f[0]]), spots[f].mean(0) - centre[o]) > 0
              for f, o in zip(faces, owner))
check("two cells become one deep, every face turned out of the cell that owns it", n == 2 and len(faces) == 11 and outward,
      (n, len(faces), owner))
(where / "section.msh").write_text((where / "section.msh").read_text().replace("3 1 1 0\n", "3 -1 -1 0\n"))
try:
    flat.to_foam(where, 1, 0.0, 0.1, {})
    said = ""
except flat.BadMesh as exc:
    said = str(exc)
check("a folded cell is refused", "folded" in said, said)

section("the case's files")
SPEC = {"density": 2.0, "viscosity": 1.5e-5, "laminar": False, "stream": [10.0, 0, 1.0], "k": 1e-3, "omega": 5.0,
        "probes": [[0, 0, 0]], "planes": [(0, 0.5)], "bodies": [{"key": "b0", "patches": ["b0", "b0m0"]}],
        "patches": {"x0": {"kind": "stream"}, "x1": {"kind": "open"}, "y0": {"kind": "symmetry"},
                    "z0": {"kind": "wall", "move": {"velocity": [10.0, 0, 0]}}, "b0": {"kind": "wall", "move": None},
                    "b0m0": {"kind": "wall", "move": {"spin": [0, 0, 20.0], "about": [0.1, 0, 0]}},
                    "fan1": {"kind": "curve", "points": [(0.0, 60.0), (0.01, 20.0), (0.02, 0.0)], "out": False},
                    "fan2": {"kind": "flow", "rate": -0.25}}}
case.write(where, SPEC)
U, p = ((where / "0.orig" / q).read_text() for q in "Up")
check("the stream comes in as stated and a sliding wall slides", "x0 {type fixedValue; value uniform (10 0 1);}" in U
      and "z0 {type translatingWallVelocity; U (10 0 0);" in U)
check("a turning wall turns about its own axis by the right-hand rule", "b0m0 {type rotatingWallVelocity; origin (0.1 0 0); "
      "axis (0 0 1); omega 20;" in U, U)
check("a fan that sucks draws its flow", "fan2 {type flowRateOutletVelocity; volumetricFlowRate constant 0.25;" in U)
said = case._line(SPEC["patches"]["fan1"]["points"], 2.0)
check("a fan's curve is arithmetic in its flow, over the density, level beyond its ends", all(
    near(eval(said, {"q": q, "max": max}), want, 1e-9) for q, want in ((0, 30), (0.005, 20), (0.015, 5)))
    and abs(eval(said, {"q": 0.05, "max": max})) < 1e-9 and eval(said, {"q": -1, "max": max}) == 30
    and said in p and "q=-sum(phi)" in p, said)
check("  held as the total, with the jet's own speed over the opening's area in the mesh: else a fan stands at half its "
      "curve, or runs away", "+ 0.5*sqr(q/a) - 0.5*magSqr(U)" in p and "a=sum(area())" in p, p)
rows = np.concatenate([np.linspace(5, 1, 100), np.full(400, 1.0)])[:, None]
folder = where / "postProcessing" / "force_b0" / "0"
folder.mkdir(parents=True)
(folder / "force.dat").write_text("# Time total pressure viscous\n" + "".join(
    f"{i} ({v + 1} 0 0) ({v} 0 0) (1 0 0)\n" for i, v in enumerate(rows[:, 0], 1)))
(folder / "moment.dat").write_text("# Time\n" + "".join(f"{i} (0 0 {i}) (0 0 0) (0 0 0)\n" for i in range(1, 501)))
steps, push, rub, turn = case.forces(where, "b0")
check("forces are read back in their columns", steps[-1] == 500 and push[-1].tolist() == [1, 0, 0]
      and rub[0].tolist() == [1, 0, 0] and turn[-1].tolist() == [0, 0, 500], (push[-1], rub[0]))
VTK = """# vtk DataFile Version 2.0
sampleSurface
ASCII
DATASET POLYDATA
POINTS 5 float
0 0 0 2 0 0 2 1 0
0 1 0 3 0 0
POLYGONS 2 9
4 0 1 2 3
3 1 4 2
CELL_DATA 2
FIELD attributes 2
p 1 2 float
3 4
wallShearStress 3 2 float
-1 0 0 -2 0 0
"""
folder = where / "postProcessing" / "skin_b0" / "500"
folder.mkdir(parents=True)
(folder / "skin.vtk").write_text(VTK)
skin = case.surface(where, "skin_b0", 2.0)
check("a skin's areas, pressures (Pa) and friction (the fluid's on it) are read", np.allclose(skin["areas"], [
    [0, 0, 2], [0, 0, 0.5]]) and skin["p"].tolist() == [6, 8] and skin["shear"][1].tolist() == [4, 0, 0]
    and np.allclose(skin["centres"][0], [1, 0.5, 0]), skin)
back = {"centres": np.zeros((3, 3)), "areas": np.array([[-1.0, 0, 0], [0, 0, -3.0], [0, 0, 6.0]]), "shear": np.array(
    [[0, 0, 0], [1.0, 0, 0], [-1.0, 0, 0]])}
got = engine.on_skin(back, [5.0, 0, 0], False)
check("skin that faces down the stream, or whose friction points up it, is skin the flow has left",
      near(got["left_share"], 0.7, 1e-9), got)

section("has it settled")
t = np.arange(1500.0)
still = case.settled((3 + np.exp(-t / 60))[:, None], 3, 0.005)
creep = case.settled((3 + 0.0004 * t)[:, None], 3, 0.005)
swing = case.settled((3 + 0.3 * np.sin(t / 7))[:, None], 3, 0.005)
check("one that has come to rest has", still["settled"] and near(still["mean"][0], 3, 1e-3), still)
check("one that still creeps has not, though its last step hardly moved", not creep["settled"], creep)
check("one that swings about a mean that stands has, and its swing is said", swing["settled"]
      and near(swing["swing"][0], 0.3, 0.02) and near(swing["mean"][0], 3, 0.01), swing)
check("too few steps are no answer", case.settled(np.ones((90, 1)), 1, 0.005) is None)
check("numbers that ran away have not settled", not case.settled(np.append(np.ones(600), np.nan)[:, None], 1, 0.1)["settled"])

section("a run of its own, with stand-ins for the programs")
SOLVE = r'''import pathlib, sys, time
case = pathlib.Path(sys.argv[sys.argv.index("-case") + 1])
speed = %s
out = case / "postProcessing" / "force_b0" / "0"
out.mkdir(parents=True, exist_ok=True)
with open(out / "force.dat", "w", 1) as f, open(out / "moment.dat", "w", 1) as m:
    for i in range(1, 200001):
        v = 2 + 3 * %s ** i
        f.write(f"{i} ({v} 0 0) ({v} 0 0) (0 0 0)\n")
        m.write(f"{i} (0 0 0) (0 0 0) (0 0 0)\n")
        if i %% 100 == 0:
            time.sleep(speed)
            if "writeNow" in (case / "system" / "controlDict").read_text():
                break
print("End")
'''
CHECK = "#!/bin/sh\necho '    cells:            1000'\necho 'Mesh OK.'\n"


def foam(speed=0.05, decay=0.97, **more):
    for name in ("blockMesh", "decomposePar", "topoSet", "createPatch", "renumberMesh", "potentialFoam", "mapFields",
                 "snappyHexMesh"):
        script(FAKE / "bin" / name, "#!/bin/sh\nexit 0\n")
    script(FAKE / "bin" / "checkMesh", CHECK)
    script(FAKE / "bin" / "solve.py", SOLVE % (speed, decay))
    # the kernel's Python has a space in its path, which a script's first line cannot hold
    script(FAKE / "bin" / "simpleFoam", f"#!/bin/sh\nexec '{sys.executable}' '{FAKE / 'bin' / 'solve.py'}' \"$@\"\n")
    for name, text in more.items():
        script(FAKE / "bin" / name, text)


def plan(job, minutes=2.0, meshes=("a", "b")):
    at = engine.folder(job)
    shutil.rmtree(at, ignore_errors=True)
    for f in meshes:
        mesh.write(at / f, M, 1, 10 ** 6)
        case.write(at / f, {**SPEC, "patches": {k: v for k, v in SPEC["patches"].items() if k[0] != "f"}})
    engine._write(at / "plan.json", {
        "program": {"kind": "tree", "path": str(FAKE), "version": "v2612"}, "cores": 1, "minutes": minutes, "within": 0.005,
        "meshes": [{"name": f, "folder": f, "flat": None, "skins": ["b0"], "bodies": ["b0"], "flows": [], "watched": [],
                    "openings": False, "most_steps": None} for f in meshes],
        "seed": None, "density": 1.0, "stream": [1, 0, 0], "names": {"b0": "Box"}, "facts": {}})
    return at


foam()
at = plan("aaaaaaaa1")
pid = engine.start("aaaaaaaa1")
seen = engine.look("aaaaaaaa1")
check("it goes on by itself: the start does not wait for it", seen["state"] in ("starting", "running"), seen)
seen = engine.wait("aaaaaaaa1", 60)
got = engine.result("aaaaaaaa1")
check("it stops by itself when the forces stand still, on both meshes", seen["state"] == "done" and len(got["meshes"]) == 2
      and all(m["settled"] and 200 < m["steps"] < 100000 for m in got["meshes"]), seen)
check("  ...with the mean it settled at", got and near(got["meshes"][-1]["bodies"]["b0"]["pressure_n"][0], 2, 0.001),
      got and got["meshes"][-1]["bodies"])
check("the coarser mesh's files are gone, the finer's kept for a neighbour", not (at / "a" / "constant").exists()
      and (at / "b" / "constant").exists(), list((at / "a").iterdir()) if (at / "a").is_dir() else None)

foam(speed=0.5, decay=0.9995)       # its forces are still falling when the minutes are over
plan("aaaaaaaa2", minutes=0.12)
engine.start("aaaaaaaa2")
seen = engine.wait("aaaaaaaa2", 60)
check("at the end of its minutes it writes what it has and says it had not settled", seen["state"] == "out of time"
      and engine.result("aaaaaaaa2")["meshes"][-1]["steps"] > 0, seen)

at = plan("aaaaaaaa3", minutes=5)
engine.start("aaaaaaaa3")
for _ in range(200):
    seen = engine.look("aaaaaaaa3")
    if seen.get("step"):
        break
    time.sleep(0.1)
child = seen.get("child")
check("while it runs it says the mesh, the step and the forces", seen.get("mesh") == "a" and seen["step"] > 0
      and seen["forces_now"]["b0"][0] > 0, seen)
seen = engine.stop("aaaaaaaa3")
check("stopped, its program is ended and its files are removed", seen["state"] == "stopped" and not fetch.alive(child)
      and not (at / "a").exists() and not (at / "b").exists(), (seen, child))

foam(simpleFoam="#!/bin/sh\necho 'Floating point exception (sigFpe)'\nexit 136\n")
at = plan("aaaaaaaa4", meshes=("b",))
engine.start("aaaaaaaa4")
seen = engine.wait("aaaaaaaa4", 60)
check("a solver that blows up is tried once more with care, and then it failed, with why", seen["state"] == "failed"
      and "twice" in seen["why"] and "without limit" in seen["why"] and not (at / "b").exists(), seen)
foam(snappyHexMesh="#!/bin/sh\necho '--> FOAM FATAL IO ERROR: (openfoam-2612)'\necho 'keyword level is undefined'\nexit 1\n")
plan("aaaaaaaa5", meshes=("b",))
engine.start("aaaaaaaa5")
seen = engine.wait("aaaaaaaa5", 60)
check("a mesher that cannot is quoted", seen["state"] == "failed" and "keyword level is undefined" in seen["why"], seen)

foam(speed=0.5)
at = plan("aaaaaaaa6")
engine.start("aaaaaaaa6")
time.sleep(1.5)
said = json.loads((at / "started.json").read_text())
seen = engine.look("aaaaaaaa6")
os.kill(said["pid"], 9)
time.sleep(4)
seen = engine.look("aaaaaaaa6")
check("a run whose process is gone is failed, and its solver is not left running", seen["state"] == "failed"
      and "gone" in seen["why"] and not (seen.get("child") and engine._ours(seen["child"], at)), seen)
try:
    engine.folder("../../etc")
    said = ""
except ValueError as exc:
    said = str(exc)
check("a name that is no run's is refused", "not the name" in said, said)

shutil.rmtree(TMP, ignore_errors=True)
raise SystemExit(report(min_checks=48))
