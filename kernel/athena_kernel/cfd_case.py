"""The fitted engine's flow problem as OpenFOAM's files, and its answer read back from them.

Steady incompressible flow (`simpleFoam`) with the k-omega SST turbulence model, or none. A
spec (a plain dict, SI units) comes from `fitted.py`; the mesh is `cfd_mesh.py`'s. Pressures in
the files are over the density, as OpenFOAM's incompressible solvers have them; what is read
back here is in Pa and N.

No FreeCAD, nothing but numpy: `tests/test_cfd_engine.py`."""
from __future__ import annotations

import re

import numpy as np

from .cfd_mesh import HEAD, vec

#: Relaxation (momentum, turbulence): the first tried, and the one a run that blew up is tried
#: again with. 0.9 diverged on a wing's thin cells and 0.7 did not (docs/design/CFD_ENGINE.md).
RELAX = ((0.7, 0.5), (0.4, 0.3))


def _put(path, cls, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HEAD % (cls, path.name) + text)


def _wall(patch, q, spec):
    move = patch.get("move")
    if q == "U":
        if not move:
            return "type noSlip;"
        if move.get("spin") is not None:
            size = float(np.linalg.norm(move["spin"]))
            if size:
                return (f"type rotatingWallVelocity; origin {vec(move['about'])}; "
                        f"axis {vec(np.array(move['spin']) / size)}; omega {size:.10g}; value uniform (0 0 0);")
        return f"type translatingWallVelocity; U {vec(move.get('velocity') or (0, 0, 0))}; value uniform (0 0 0);"
    if q == "p":
        return "type zeroGradient;"
    if q == "nut":
        return "type nutUSpaldingWallFunction; value uniform 0;"
    if q == "k":
        return "type fixedValue; value uniform 1e-14;" if patch.get("resolved") else \
            f"type kqRWallFunction; value uniform {spec['k']:.6g};"
    return f"type omegaWallFunction; blending binomial; value uniform {spec['omega']:.6g};"


def _line(points, density):
    """A curve through *points* [(m3/s, Pa)], level beyond its ends, as arithmetic in q."""
    q, p = np.array(points, float).T
    slope = np.concatenate([[0], np.diff(p / density) / np.diff(q), [0]])
    return f"{p[0] / density:.10g}" + "".join(
        f" + ({b - a:.10g})*max(q - {at:.10g}, 0)" for a, b, at in zip(slope, slope[1:], q))


def _through(patch, q, spec):
    """A patch the fluid passes: stream, flow, curve or open."""
    kind, stream = patch["kind"], spec.get("stream")
    came = {"k": spec["k"], "omega": spec["omega"]}
    if q in came:
        entering = kind == "stream" or (kind == "flow" and patch["rate"] > 0)
        return f"type fixedValue; value uniform {came[q]:.6g};" if entering else \
            f"type inletOutlet; inletValue uniform {came[q]:.6g}; value uniform {came[q]:.6g};"
    if q == "nut":
        return "type calculated; value uniform 0;"
    if q == "U":
        if kind == "stream":
            return f"type fixedValue; value uniform {vec(stream)};"
        if kind == "flow":
            way = "Inlet" if patch["rate"] > 0 else "Outlet"
            return (f"type flowRate{way}Velocity; volumetricFlowRate constant {abs(patch['rate']):.10g}; "
                    f"value uniform (0 0 0);")
        if kind == "open" and stream is not None:
            return f"type inletOutlet; inletValue uniform {vec(stream)}; value uniform {vec(stream)};"
        return "type pressureInletOutletVelocity; value uniform (0 0 0);"
    if kind in ("stream", "flow"):
        return "type zeroGradient;"
    if kind == "curve":
        # A curve is the STATIC pressure a fan makes over the still air it draws from, at the flow
        # through it. What is held is the total, that and the jet's own speed over the opening's area
        # in the mesh (a jet held at a static pressure alone gets its speed for nothing, and runs
        # away). OpenFOAM's own fan boundary takes the curve for the total: 12.8 Pa where it says 25.8
        line = _line(patch["points"], spec["density"])
        rise = f"-({line})" if patch["out"] else f"{line} + 0.5*sqr(q/a) - 0.5*magSqr(U)"
        return (f"type exprFixedValue; value uniform 0; variables ( \"q={'' if patch['out'] else '-'}sum(phi)\" "
                f"\"a=sum(area())\" ); valueExpr \"0.8*p + 0.2*({rise})\";")
    return "type fixedValue; value uniform 0;" if stream is not None else \
        "type totalPressure; p0 uniform 0; value uniform 0;"


def write_fields(case, spec):
    """`0.orig`: every quantity's start and what holds at each patch."""
    start = vec(spec.get("stream") or (0, 0, 0))
    fields = [("U", "volVectorField", "[0 1 -1 0 0 0 0]", start), ("p", "volScalarField", "[0 2 -2 0 0 0 0]", "0")]
    if not spec["laminar"]:
        fields += [("k", "volScalarField", "[0 2 -2 0 0 0 0]", f"{spec['k']:.6g}"),
                   ("omega", "volScalarField", "[0 0 -1 0 0 0 0]", f"{spec['omega']:.6g}"),
                   ("nut", "volScalarField", "[0 2 -1 0 0 0 0]", f"{spec['k'] / spec['omega']:.6g}")]
    for q, cls, units, value in fields:
        rows = ['"procBoundary.*" {type processor; value $internalField;}']
        for name, patch in spec["patches"].items():
            kind = patch["kind"]
            said = f"type {kind};" if kind in ("symmetry", "empty") else \
                (_wall if kind == "wall" else _through)(patch, q, spec)
            rows.append(f"{name} {{{said}}}")
        _put(case / "0.orig" / q, cls, f"dimensions {units};\ninternalField uniform {value};\nboundaryField\n{{\n"
             + "\n".join(rows) + "\n}\n")


def write(case, spec, relax=RELAX[0], steps=100000):
    """Everything but the mesh. *steps* is a ceiling: the runner ends the run (`cfd_engine.py`)."""
    write_fields(case, spec)
    _put(case / "constant" / "transportProperties", "dictionary",
         f"transportModel Newtonian;\nnu {spec['viscosity']:.10g};\n")
    _put(case / "constant" / "turbulenceProperties", "dictionary", "simulationType laminar;\n" if spec["laminar"] else
         "simulationType RAS;\nRAS {RASModel kOmegaSST; turbulence on; printCoeffs off;}\n")
    rho = spec["density"]
    jobs = []
    for body in spec["bodies"]:
        jobs.append(f"force_{body['key']} {{type forces; libs (forces); patches ({' '.join(body['patches'])}); "
                    f"rho rhoInf; rhoInf {rho:.10g}; CofR (0 0 0); writeControl timeStep; writeInterval 1; log false;}}")
        jobs.append(f"skin_{body['key']} {{type surfaces; libs (sampling); writeControl onEnd; surfaceFormat vtk; "
                    f"formatOptions {{vtk {{legacy true; format ascii; precision 8;}}}} "
                    f"fields (p wallShearStress{'' if spec['laminar'] else ' yPlus'}); "
                    f"surfaces {{skin {{type patch; patches ({' '.join(body['patches'])}); interpolate false; "
                    f"triangulate false;}}}}}}")
    for name, patch in spec["patches"].items():
        if patch["kind"] in ("stream", "flow", "curve", "open"):
            jobs.append(f"through_{name} {{type surfaceFieldValue; libs (fieldFunctionObjects); regionType patch; "
                        f"name {name}; operation sum; fields (phi); writeFields false; writeControl timeStep; "
                        f"writeInterval 1; log false;}}")
            if patch["kind"] != "open":
                jobs.append(f"pressure_{name} {{type surfaceFieldValue; libs (fieldFunctionObjects); regionType patch; "
                            f"name {name}; operation areaAverage; fields (p); writeFields false; "
                            f"writeControl timeStep; writeInterval 1; log false;}}")
    first = ["shear {type wallShearStress; libs (fieldFunctionObjects); writeControl onEnd; log false;}",
             "fastest {type fieldMinMax; libs (fieldFunctionObjects); fields (U p); mode magnitude; location true; "
             "writeControl timeStep; writeInterval 10; log false;}"]
    if not spec["laminar"]:
        first.append("yplus {type yPlus; libs (fieldFunctionObjects); writeControl onEnd; log false;}")
    if spec.get("probes"):
        jobs.append(f"points {{type probes; libs (sampling); fields (p U); fixedLocations false; writeControl onEnd; "
                    f"probeLocations ({' '.join(map(vec, spec['probes']))});}}")
    for i, (axis, at) in enumerate(spec.get("planes") or []):
        normal = vec(np.eye(3)[axis])
        jobs.append(f"plane_{i} {{type surfaces; libs (sampling); writeControl onEnd; surfaceFormat vtk; "
                    f"formatOptions {{vtk {{legacy true; format ascii; precision 8;}}}} fields (U); "
                    f"surfaces {{skin {{type cuttingPlane; planeType pointAndNormal; "
                    f"pointAndNormalDict {{point {vec(np.eye(3)[axis] * at)}; normal {normal};}} interpolate false;}}}}}}")
    # `runTimeModifiable`: the runner ends a run by asking it to write and stop
    _put(case / "system" / "controlDict", "dictionary",
         f"application simpleFoam;\nstartFrom latestTime;\nstartTime 0;\nstopAt endTime;\nendTime {steps};\n"
         f"deltaT 1;\nwriteControl timeStep;\nwriteInterval {steps};\npurgeWrite 1;\nwriteFormat binary;\n"
         "writePrecision 10;\ntimeFormat general;\nrunTimeModifiable true;\nfunctions\n{\n"
         + "\n".join(first + jobs) + "\n}\n")
    turbulent = "" if spec["laminar"] else \
        "div(phi,k) bounded Gauss limitedLinear 1;\ndiv(phi,omega) bounded Gauss limitedLinear 1;\n"
    _put(case / "system" / "fvSchemes", "dictionary", f"""ddtSchemes {{default steadyState;}}
gradSchemes {{default Gauss linear; limited cellLimited Gauss linear 1; grad(U) cellLimited Gauss linear 1;
grad(k) cellLimited Gauss linear 1; grad(omega) cellLimited Gauss linear 1;}}
divSchemes {{default none; div(phi,U) bounded Gauss linearUpwind limited;
{turbulent}div((nuEff*dev2(T(grad(U))))) Gauss linear;}}
laplacianSchemes {{default Gauss linear limited corrected 0.5;}}
interpolationSchemes {{default linear;}}
snGradSchemes {{default limited corrected 0.5;}}
wallDist {{method meshWave;}}
""")
    write_relaxation(case, relax)


def write_relaxation(case, relax):
    """`cache` is there for the answer, not for speed: some builds (conda-forge's v2412, the only
    one it has) transpose a gradient nobody else holds in its own memory, get every second one
    wrong and settle on it: +23 % in a duct's drag, 0.79 for a lift of 0.57
    (github.com/conda-forge/openfoam-feedstock/issues/8). One that is kept is copied first."""
    _put(case / "system" / "fvSolution", "dictionary", f"""solvers
{{
p {{solver GAMG; smoother GaussSeidel; tolerance 1e-9; relTol 0.05;}}
Phi {{$p;}}
"(U|k|omega)" {{solver smoothSolver; smoother symGaussSeidel; tolerance 1e-12; relTol 0.05; nSweeps 1;}}
}}
SIMPLE {{nNonOrthogonalCorrectors 0; consistent yes; pRefCell 0; pRefValue 0;}}
potentialFlow {{nNonOrthogonalCorrectors 5;}}
cache {{grad(U);}}
relaxationFactors {{equations {{U {relax[0]}; k {relax[1]}; omega {relax[1]};}} fields {{p 1;}}}}
""")


# ── reading back ────────────────────────────────────────────────────────────

_NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?|nan|inf", re.I)


def _table(folder, name):
    """A function object's file as (steps, columns); a restarted run has one folder a start."""
    rows = {}
    for path in sorted(folder.glob(f"*/{name}"), key=lambda p: float(p.parent.name)):
        with open(path, errors="replace") as fh:
            for line in fh:
                if line.startswith("#"):
                    continue
                got = [float(v) for v in _NUMBER.findall(line)]
                if len(got) > 1:
                    rows[got[0]] = got[1:]
    if not rows:
        return np.zeros(0), np.zeros((0, 0))
    width = min(map(len, rows.values()))
    steps = sorted(rows)
    return np.array(steps), np.array([rows[s][:width] for s in steps])


def forces(case, key):
    """One body's history: (steps, pressure force (n, 3), friction (n, 3), moment about the
    origin (n, 3)), N and N m."""
    folder = case / "postProcessing" / f"force_{key}"
    steps, f = _table(folder, "force.dat")
    _, m = _table(folder, "moment.dat")
    n = min(len(f), len(m))
    if not n:
        return np.zeros(0), *(np.zeros((0, 3)) for _ in range(3))
    return steps[:n], f[:n, 3:6], f[:n, 6:9], m[:n, 0:3]


def through(case, patch):
    """m3/s out of the domain through a patch, step by step."""
    steps, q = _table(case / "postProcessing" / f"through_{patch}", "surfaceFieldValue.dat")
    return steps, q[:, 0] if q.size else np.zeros(0)


def pressure_on(case, patch, density):
    steps, p = _table(case / "postProcessing" / f"pressure_{patch}", "surfaceFieldValue.dat")
    return steps, p[:, 0] * density if p.size else np.zeros(0)


def fastest(case):
    """The fastest speed anywhere at the end, m/s."""
    best = None
    for path in sorted((case / "postProcessing" / "fastest").glob("*/fieldMinMax.dat"), key=lambda p: float(p.parent.name)):
        for line in path.read_text(errors="replace").splitlines():
            got = line.split()
            if len(got) > 2 and got[1] == "U":
                best = [float(v) for v in _NUMBER.findall(line.split("U", 1)[1])]
    # min, its place, its processor, max, its place, its processor
    if not best:
        return None
    return best[(len(best) // 2)]


def read_vtk(path):
    """A legacy VTK surface: (centres, area vectors (their size the area), {field: values})."""
    words = path.read_text(errors="replace").split("\n")
    text = " ".join(line for line in words[2:])
    tokens = text.split()
    i, points, faces, fields = 0, None, None, {}
    in_cells = False
    while i < len(tokens):
        t = tokens[i]
        if t == "POINTS":
            n = int(tokens[i + 1])
            points = np.array(tokens[i + 3:i + 3 + 3 * n], float).reshape(-1, 3)
            i += 3 + 3 * n
        elif t in ("POLYGONS", "CELLS") and faces is None:
            size = int(tokens[i + 2])
            flat = np.array(tokens[i + 3:i + 3 + size], int)
            faces, k = [], 0
            while k < size:
                faces.append(flat[k + 1:k + 1 + flat[k]])
                k += flat[k] + 1
            i += 3 + size
        elif t == "CELL_DATA":
            in_cells = True
            i += 2
        elif t == "POINT_DATA":
            in_cells = False
            i += 2
        elif t == "FIELD":
            count = int(tokens[i + 2])
            i += 3
            for _ in range(count):
                name, wide, n = tokens[i], int(tokens[i + 1]), int(tokens[i + 2])
                values = np.array(tokens[i + 4:i + 4 + wide * n], float)
                if in_cells:
                    fields[name] = values if wide == 1 else values.reshape(-1, wide)
                i += 4 + wide * n
        else:
            i += 1
    if points is None or not faces:
        return np.zeros((0, 3)), np.zeros((0, 3)), {}
    centres, areas = np.zeros((len(faces), 3)), np.zeros((len(faces), 3))
    for sides in {len(f) for f in faces}:
        at = np.array([j for j, f in enumerate(faces) if len(f) == sides])
        p = points[np.array([faces[j] for j in at])]
        middle = p.mean(1)
        a = np.cross(p - middle[:, None], np.roll(p, -1, 1) - middle[:, None]) / 2
        size = np.linalg.norm(a, axis=2)
        centres[at] = (((p + np.roll(p, -1, 1) + middle[:, None]) / 3) * size[..., None]).sum(1) \
            / np.maximum(size.sum(1), 1e-300)[:, None]
        areas[at] = a.sum(1)
    return centres, areas, fields


def surface(case, name, density):
    """`skin_<body>` or `plane_<n>` at the end of the run: {centres, areas (vectors), p (Pa),
    shear (Pa, on the skin), y_plus, U}."""
    found = sorted((case / "postProcessing" / name).glob("*/*.vtk"), key=lambda p: float(p.parent.name))
    if not found:
        return None
    centres, areas, fields = read_vtk(found[-1])
    out = {"centres": centres, "areas": areas}
    if "p" in fields:
        out["p"] = fields["p"] * density
    if "wallShearStress" in fields:             # OpenFOAM's points the other way: the wall's on the fluid
        out["shear"] = -fields["wallShearStress"] * density
    if "yPlus" in fields:
        out["y_plus"] = fields["yPlus"]
    if "U" in fields:
        out["U"] = fields["U"]
    return out


def points(case, count, density):
    """The probes at the end of the run: [(Pa, [m/s]) or None]."""
    folder = case / "postProcessing" / "points"
    _, p = _table(folder, "p")
    _, u = _table(folder, "U")
    if not len(p) or p.shape[1] != count:
        return [None] * count
    return [None if abs(p[-1, i]) > 1e200 else (float(p[-1, i] * density), u[-1, 3 * i:3 * i + 3].tolist())
            for i in range(count)]


# ── has it settled ──────────────────────────────────────────────────────────

#: A window for a mean is this share of the steps so far, and never fewer than `LEAST`.
WINDOW, LEAST = 0.2, 60


def settled(values, scale, within):
    """Whether the mean of a history (n, m) stands still. Three windows one after another, their
    means a, b, c: what is still to come is what a shrinking change (c - b) / (b - a) leaves, and
    a change that does not shrink has not settled unless it is next to nothing. *scale* is what
    a change is measured against, *within* the share allowed.
    {mean, swing (half of peak to peak), to_come (as a size), settled}, or None when too short."""
    values = np.asarray(values, float)
    n = len(values)
    wide = max(LEAST, int(WINDOW * n))
    if n < 3 * wide + LEAST // 2:
        return None
    parts = [values[n - (k + 1) * wide:n - k * wide] for k in (2, 1, 0)]
    a, b, c = (p.mean(0) for p in parts)
    change, before = np.abs(c - b), np.abs(b - a)
    ratio = np.minimum(change / np.maximum(before, 1e-300), 0.9)
    left = np.maximum(change, change * ratio / (1 - ratio))
    swing = (parts[2].max(0) - parts[2].min(0)) / 2
    return {"mean": c, "swing": swing, "to_come": left,
            "settled": bool(np.isfinite(values[-1]).all() and float(np.linalg.norm(left)) <= within * scale)}
