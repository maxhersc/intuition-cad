"""`stress`: a real linear-static finite-element analysis of one body
(GENERATIVE.md section 5, stage a).

    stress(body, fixed, loads, E_gpa, E_source, poisson, poisson_source, ...)

reached through `simulate("stress", {...})` and the existing `measure` request
(`mechanics.QUERIES`). It READS AND NEVER WRITES: the body's exact solid is copied,
the copy is written to a temporary folder, `gmsh` meshes it and `ccx` solves it as
separate programs (`fem.py`), the folder is removed, and no document, transaction,
log entry or history step is touched (the tests compare the design's fingerprint).

THE HARNESS INFORMS, IT DOES NOT REFUSE. A setup the solver cannot take (a force at
a point, a moment, a body with nothing holding it, a number with no source or a
`guess` for one, a mesh too fine to solve in time, a solver that is not installed or
that failed) is answered NOT MEASURED with the reason; the caller still gets a
sentence and a structure it can read, never a traceback. Only an argument the query
does not have is refused, by the door every query goes through.

EVERY NUMBER THE ANSWER RESTS ON IS THE CALLER'S, WITH A TAGGED SOURCE
(`structural.parse_source`: datasheet | brief | measured | calculated | guess). The
modulus and Poisson's ratio decide the answer, so without a source for each, or with
`guess`, nothing is solved and the answer is NOT MEASURED. The yield stress decides
only the safety factor: without it the stresses are given and the safety factor
reads NOT MEASURED; with a `guess` it is marked `guessed`. No strength value is
stored anywhere in the repository and none is looked up.

WHAT THE ANSWER SAYS ABOUT ITSELF. A stress at the edge of a fixed face or a loaded
face depends on the mesh (a constraint singularity) and is NOT a yield prediction:
the answer gives the peak, whether it sits at a constraint, and the peak AWAY from
every constrained face. It is isotropic and linear, no contact, no bolts, no stress
concentration below the mesh size, and not converged unless `converge` ran the mesh
again at half the size.

Units: millimetres, newtons, megapascals (the modulus arrives in GPa).
"""
import math
import shutil
import tempfile
import time

import FreeCAD as App
import Part

from . import fem, model, pick, structural
from .model import KernelError

V = App.Vector

from .stress_inputs import (  # noqa: E402
    ASSUMPTIONS, CONSTRAINT_BAND, CONVERGED_FRACTION, DEFAULT_SECONDS, MAX_ELEMENTS, MAX_SECONDS,
    NotMeasured, default_mesh, estimate, not_measured, parse_loads, parse_material, selectors)


def _r(value, places=4):
    return round(float(value), places) + 0.0


def _pt(p):
    return [_r(p[0]), _r(p[1]), _r(p[2])]


def _faces(obj, shape, expressions, who):
    """The distinct faces (indices into shape.Faces) the selectors pick."""
    ids: list = []
    for expression in expressions:
        try:
            sel = pick.resolve(shape, expression, "faces", obj, who=who)
        except KernelError as exc:
            raise NotMeasured(str(exc)) from None
        for i in sel.ids:
            if i not in ids:
                ids.append(i)
    return ids


# ── which mesh triangles lie on which faces ─────────────────────────────────

class _FaceTest:
    """Whether a point lies on one face of the body, quickly for a plane."""

    def __init__(self, face, tol):
        self.face, self.tol = face, tol
        box = face.BoundBox
        self.lo = (box.XMin - tol, box.YMin - tol, box.ZMin - tol)
        self.hi = (box.XMax + tol, box.YMax + tol, box.ZMax + tol)
        self.plane = None
        if model.is_planar(face):
            n = model.outward(face)
            self.plane = (n, face.CenterOfMass)

    def on(self, p):
        for k in range(3):
            if p[k] < self.lo[k] or p[k] > self.hi[k]:
                return False
        if self.plane is not None:
            n, c = self.plane
            return abs(n[0] * (p[0] - c.x) + n[1] * (p[1] - c.y) + n[2] * (p[2] - c.z)) <= self.tol
        return self.face.distToShape(Part.Vertex(V(*p)))[0] <= self.tol


def _face_triangles(mesh, tests, memo):
    """For each face test: the surface triangles all of whose edge-middle nodes lie
    on it (found by DISTANCE to the face's own shape, never by a face number, which
    does not survive meshing)."""
    found = {}
    for key, test in tests.items():
        hits = []
        for t, tri in enumerate(mesh.tris):
            ok = True
            for n in tri[3:]:
                cached = memo.get((key, n))
                if cached is None:
                    cached = memo[(key, n)] = test.on(mesh.nodes[n])
                if not cached:
                    ok = False
                    break
            if ok:
                hits.append(t)
        found[key] = hits
    return found


def _outward_normal(shape, nodes, tri, h):
    area, n = fem.tri_area_normal(nodes[tri[0]], nodes[tri[1]], nodes[tri[2]])
    c = [(nodes[tri[0]][k] + nodes[tri[1]][k] + nodes[tri[2]][k]) / 3.0 for k in range(3)]
    probe = V(c[0] + n[0] * 0.05 * h, c[1] + n[1] * 0.05 * h, c[2] + n[2] * 0.05 * h)
    try:
        inside = shape.isInside(probe, 1e-7, True)
    except Exception:
        inside = False
    return area, (tuple(-x for x in n) if inside else n)


# ── the analysis ────────────────────────────────────────────────────────────

def _solve_case(shape, h, fixed_tests, load_specs, mat, density, gravity, deadline):
    """Mesh at *h*, build the boundary, solve. Returns (mesh, fields, fixed nodes,
    applied total force, loaded-face areas)."""
    work = tempfile.mkdtemp(prefix="athena-fem-")
    try:
        brep = f"{work}/shape.brep"
        shape.exportBrep(brep)
        mesh = fem.mesh_gmsh(brep, h, work, max(2.0, deadline - time.monotonic()))
        bb = model.bbox(shape)
        tol = max(1e-3, 1e-4 * math_diag(bb))
        memo: dict = {}
        tests = {("fix", i): _FaceTest(shape.Faces[i], tol) for i in fixed_tests}
        for n, (_, face_ids, _, _) in enumerate(load_specs):
            for i in face_ids:
                tests.setdefault(("load", i), _FaceTest(shape.Faces[i], tol))
        hits = _face_triangles(mesh, tests, memo)
        fixed_nodes = set()
        for i in fixed_tests:
            for t in hits[("fix", i)]:
                fixed_nodes.update(mesh.tris[t])
        if not fixed_nodes:
            raise NotMeasured("the fixed faces hold no mesh node: the mesh is too coarse for "
                              "them (give a smaller `mesh_mm`)")
        forces: dict = {}
        total = [0.0, 0.0, 0.0]
        areas = []
        for sel, face_ids, kind, value in load_specs:
            tris = sorted({t for i in face_ids for t in hits[("load", i)]})
            if not tris:
                raise NotMeasured("a loaded face holds no mesh triangle: the mesh is too coarse "
                                  "for it (give a smaller `mesh_mm`)")
            geo = [(_outward_normal(shape, mesh.nodes, mesh.tris[t], h)) for t in tris]
            area = sum(a for a, _ in geo)
            areas.append(area)
            for t, (a, n) in zip(tris, geo):
                if kind == "force":
                    traction = (value[0] / area, value[1] / area, value[2] / area)
                else:
                    traction = (-value * n[0], -value * n[1], -value * n[2])
                fem.add_forces(forces, fem.consistent_nodal_forces(mesh.tris[t], mesh.nodes,
                                                                    traction))
                total[0] += traction[0] * a
                total[1] += traction[1] * a
                total[2] += traction[2] * a
        boundary = fem.Boundary(fixed=fixed_nodes, forces=forces,
                                gravity=(0.0, 0.0, -9806.65) if gravity else None)
        fields = fem.solve(mesh, boundary, fem.Material(
            mat["E"][0] * 1000.0, mat["nu"][0],
            None if density is None else density[0] * 1e-9),
            work, max(2.0, deadline - time.monotonic()))
        weight = [0.0, 0.0, 0.0]
        if gravity:
            weight[2] = -shape.Volume * density[0] * 1e-9 * 9806.65
        applied = [total[k] + weight[k] for k in range(3)]
        return mesh, fields, fixed_nodes, applied, areas
    finally:
        shutil.rmtree(work, ignore_errors=True)


def math_diag(bb):
    return math.sqrt(bb.XLength ** 2 + bb.YLength ** 2 + bb.ZLength ** 2)


def _distance_to_faces(shape, face_ids, point):
    d = float("inf")
    vertex = Part.Vertex(V(*point))
    for i in face_ids:
        d = min(d, shape.Faces[i].distToShape(vertex)[0])
    return d


def _face_words(shape, point):
    best = None
    vertex = Part.Vertex(V(*point))
    for i, face in enumerate(shape.Faces):
        d = face.distToShape(vertex)[0]
        if best is None or d < best[0]:
            best = (d, i, face)
    if best is None:
        return None
    _, i, face = best
    kind = "plane" if model.is_planar(face) else type(face.Surface).__name__.lower()
    c = face.CenterOfMass
    return {"index": i, "kind": kind, "centre_mm": _pt((c.x, c.y, c.z)),
            "area_mm2": _r(face.Area, 3)}


def _measures(shape, mesh, fields, constrained_ids, h, away_mm):
    """Peak von Mises and displacement, where, and the peak away from the
    constrained faces."""
    vm = [fem.von_mises(s) for s in fields.s]
    disp = [math.sqrt(u[0] ** 2 + u[1] ** 2 + u[2] ** 2) for u in fields.u]
    top = max(range(len(vm)), key=vm.__getitem__)
    big = max(range(len(disp)), key=disp.__getitem__)
    d_top = _distance_to_faces(shape, constrained_ids, mesh.nodes[top]) if constrained_ids \
        else float("inf")
    away = None
    if constrained_ids:
        for tried, node in enumerate(sorted(range(len(vm)), key=vm.__getitem__, reverse=True)):
            if tried > 4000:
                break
            if _distance_to_faces(shape, constrained_ids, mesh.nodes[node]) >= away_mm:
                away = node
                break
    else:
        away = top
    return vm, disp, top, big, d_top, away


def stress(body, fixed, loads=None, gravity=False, E_gpa=None, E_source=None, poisson=None,
           poisson_source=None, yield_mpa=None, yield_source=None, source=None,
           density_g_cm3=None, density_source=None, mesh_mm=None, converge=False,
           away_mm=None, probes=None, time_limit_s=DEFAULT_SECONDS):
    started = time.monotonic()
    try:
        return _stress(started, body, fixed, loads, gravity, E_gpa, E_source, poisson,
                       poisson_source, yield_mpa, yield_source, source, density_g_cm3,
                       density_source, mesh_mm, converge, away_mm, probes, time_limit_s)
    except NotMeasured as exc:
        return not_measured(exc.args[0] if exc.args else "the setup cannot be solved")
    except fem.Unavailable as exc:
        return not_measured(str(exc), solver_failed=True)
    except KernelError as exc:
        return not_measured(str(exc))
    except ValueError as exc:
        return not_measured(str(exc))


def _stress(started, body, fixed, loads, gravity, E_gpa, E_source, poisson, poisson_source,
            yield_mpa, yield_source, source, density_g_cm3, density_source, mesh_mm,
            converge, away_mm, probes, time_limit_s):
    try:
        limit = min(structural.number(time_limit_s, "time_limit_s", positive=True), MAX_SECONDS)
    except ValueError as exc:
        raise NotMeasured(str(exc)) from None
    deadline = started + limit
    if not isinstance(body, str) or not body.strip():
        raise NotMeasured("`body` is the name of the body to analyse")
    obj = model.get_body(body)                       # a KernelError listing the bodies
    shape = model.shape_of(obj)
    if not shape.Solids or not shape.isValid():
        raise NotMeasured(f"{body!r} is not a valid closed solid, so it cannot be meshed")
    material_stamp = model.stamp_of(obj, "material") or {}
    mat, yld, density = parse_material(
        E_gpa, E_source, poisson, poisson_source, yield_mpa, yield_source, source,
        density_g_cm3, density_source, bool(gravity), material_stamp)
    fixed_ids = _faces(obj, shape, selectors(fixed, "fixed"), "`fixed`")
    if not fixed_ids:
        raise NotMeasured("nothing holds the body: it would move as a rigid body. Name the faces "
                          "that are fixed in `fixed`, such as faces(at=\"min x\") (a bolt or a "
                          "support is a fixed face here)")
    load_specs = []
    for sel, kind, value in parse_loads(loads):
        ids = _faces(obj, shape, sel, "a load's `faces`")
        load_specs.append((sel, ids, kind, value))
    if not load_specs and not gravity:
        raise NotMeasured("nothing loads the body: give `loads` or `gravity: true`")
    bb0 = model.bbox(shape)
    h = (structural.number(mesh_mm, "mesh_mm", positive=True) if mesh_mm is not None
         else default_mesh((bb0.XLength, bb0.YLength, bb0.ZLength)))
    mesh_said = "stated" if mesh_mm is not None else "chosen from the body's size"
    tets = estimate(shape.Volume, h)
    if tets > MAX_ELEMENTS:
        raise NotMeasured(f"a mesh of {h:g} mm would be about {tets:,.0f} elements, more than "
                          f"this analysis solves in its time limit ({MAX_ELEMENTS:,}). Give a "
                          f"larger `mesh_mm`")
    constrained = sorted(set(fixed_ids) | {i for _, ids, _, _ in load_specs for i in ids})
    # "Away from the constraints" means one DEPTH of the body in (the distance over
    # which the disturbance of a fixed or loaded face dies away, Saint-Venant), never
    # less than two mesh sizes; it does not move with the mesh, so a refinement series
    # reads one place.
    bb = model.bbox(shape)
    depth = min(bb.XLength, bb.YLength, bb.ZLength)
    away = (structural.number(away_mm, "away_mm", positive=True) if away_mm is not None
            else max(CONSTRAINT_BAND * h, depth))

    mesh, fields, fixed_nodes, applied, areas = _solve_case(
        shape, h, fixed_ids, load_specs, mat, density, bool(gravity), deadline)
    out = _answer(shape, body, mesh, fields, fixed_nodes, applied, areas, h, mesh_said, away,
                  constrained, mat, yld, density, probes, load_specs, fixed_ids)
    if converge:
        out["convergence"] = _converge(shape, out, h, fixed_ids, load_specs, mat, density,
                                       bool(gravity), constrained, away, deadline)
        out["warnings"] = [w for w in out["warnings"] if not w.startswith("mesh not converged")]
        out["warnings"].append(out["convergence"]["summary"])
    out["seconds"] = _r(time.monotonic() - started, 2)
    return out


def _answer(shape, body, mesh, fields, fixed_nodes, applied, areas, h, mesh_said, away,
            constrained, mat, yld, density, probes, load_specs, fixed_ids):
    vm, disp, top, big, d_top, away_node = _measures(shape, mesh, fields, constrained, h, away)
    peak = vm[top]
    at_constraint = d_top <= CONSTRAINT_BAND * h
    reaction = fields.reaction
    applied_n = math.sqrt(sum(a * a for a in applied))
    unbalance = math.sqrt(sum((reaction[k] + applied[k]) ** 2 for k in range(3)))
    warnings = []
    if at_constraint:
        warnings.append(
            f"the peak von Mises stress ({peak:.1f} MPa) sits {d_top:.2f} mm from a fixed or "
            f"loaded face: stress at a constraint's edge depends on the mesh (a singularity) "
            f"and is NOT a yield prediction. `peak_away_from_constraints` is the figure to "
            f"judge")
    warnings.append("mesh not converged unless `converge` ran: a stress read from one mesh can "
                    "move with the next; run with converge=true to see by how much")
    if applied_n > 0 and unbalance > 0.01 * applied_n:
        warnings.append(f"the reaction does not equal the load (off by {unbalance:.4g} N of "
                        f"{applied_n:.4g} N): the setup is not what was meant, do not trust "
                        f"the numbers")
    out = {
        "measured": True, "status": "MEASURED", "body": body,
        "max_von_mises_mpa": _r(peak, 3), "max_von_mises_at_mm": _pt(mesh.nodes[top]),
        "max_von_mises_face": _face_words(shape, mesh.nodes[top]),
        "peak_at_constraint": at_constraint,
        "peak_distance_to_constraint_mm": None if d_top == float("inf") else _r(d_top, 3),
        "max_displacement_mm": _r(disp[big], 6), "max_displacement_at_mm": _pt(mesh.nodes[big]),
        "reaction_n": [_r(x, 4) for x in reaction],
        "applied_n": [_r(x, 4) for x in applied],
        "reaction_minus_applied_n": _r(unbalance, 6),
        "mesh": {"size_mm": _r(h, 4), "size_was": mesh_said, "nodes": len(mesh.nodes),
                 "elements": len(mesh.tets), "order": 2, "mesher": "gmsh", "solver": "ccx",
                 "mesh_seconds": _r(mesh.seconds, 2), "solve_seconds": _r(fields.seconds, 2)},
        "loaded_area_mm2": [_r(a, 3) for a in areas],
        "inputs": {"E_gpa": {"value": mat["E"][0], "source": mat["E"][2]},
                   "poisson": {"value": mat["nu"][0], "source": mat["nu"][2]}},
        "warnings": warnings, "assumptions": list(ASSUMPTIONS),
        "poisson_guessed": mat["nu"][1] == "guess",
    }
    if mat["nu"][1] == "guess":
        # Poisson's ratio is a guess or unsourced: the result stands (it moves a bending
        # answer by about 1 %), and says which value was used.
        warnings.append(f"GUESS: Poisson's ratio {mat['nu'][0]:g} is a guess or has no source; "
                        f"{mat['nu'][0]:g} was used. It changes a bending answer by about 1 %")
        out["assumptions"].append(f"Poisson's ratio {mat['nu'][0]:g} is a guess (used as given)")
    if density is not None:
        out["inputs"]["density_g_cm3"] = {"value": density[0], "source": density[2]}
        out["assumptions"].append("gravity acts along -Z (Z is up); g = 9.80665 m/s2")
    if away_node is not None:
        out["peak_away_from_constraints"] = {
            "von_mises_mpa": _r(vm[away_node], 3), "at_mm": _pt(mesh.nodes[away_node]),
            "min_distance_mm": _r(away, 3),
            "distance_was": "one depth of the body, or the `away_mm` given"}
    else:
        out["peak_away_from_constraints"] = None
        warnings.append(f"no node lies {away:g} mm or more from the constrained faces (the "
                        f"body is small against the mesh): there is no stress away from them")
    if yld is not None and yld[0] == "unsourced":
        out["guessed"] = False
        out["safety_factor"] = None
        out["safety_factor_note"] = f"NOT MEASURED: {yld[1]}"
    elif yld is not None:
        value, tag, text = yld
        out["inputs"]["yield_mpa"] = {"value": value, "source": text}
        out["guessed"] = tag == "guess"
        out["safety_factor"] = _r(value / peak, 3) if peak > 0 else None
        if away_node is not None and vm[away_node] > 0:
            out["safety_factor_away_from_constraints"] = _r(value / vm[away_node], 3)
        if tag == "guess":
            warnings.append("GUESS: the yield stress is a guess, so the safety factor is no "
                            "measurement")
    else:
        out["guessed"] = False
        out["safety_factor"] = None
        out["safety_factor_note"] = ("NOT MEASURED: no `yield_mpa` with a source was given, so "
                                     "there is no safety factor")
    if probes:
        out["probes"] = _probes(mesh, fields, vm, probes, h)
    first = (f"max von Mises {peak:.2f} MPa at {out['max_von_mises_at_mm']}"
             + (" (at a constraint: mesh-dependent, not a yield prediction)" if at_constraint else "")
             + (f"; away from constraints {vm[away_node]:.2f} MPa" if away_node is not None else "")
             + f"; max displacement {disp[big]:.4g} mm; reaction {[round(x, 3) for x in reaction]} N "
             f"against {[round(x, 3) for x in applied]} N applied; {len(mesh.tets)} tetrahedra "
             f"of {h:g} mm")
    if out.get("safety_factor") is not None:
        first += f"; safety factor {out['safety_factor']:.2f} on the peak"
        if "safety_factor_away_from_constraints" in out:
            first += f", {out['safety_factor_away_from_constraints']:.2f} away from constraints"
    if out["guessed"]:
        first = "GUESS in the yield stress. " + first
    out["summary"] = first
    return out


def _probes(mesh, fields, vm, probes, h):
    if not isinstance(probes, list):
        raise NotMeasured("`probes` is a list of {point: [x, y, z], label}")
    rows = []
    for n, probe in enumerate(probes):
        if isinstance(probe, (list, tuple)):
            probe = {"point": probe}
        if not isinstance(probe, dict) or "point" not in probe:
            raise NotMeasured(f"probes[{n}] needs a `point` [x, y, z]")
        try:
            p = structural.point(probe["point"], f"probes[{n}].point")
        except ValueError as exc:
            raise NotMeasured(str(exc)) from None
        node = min(range(len(mesh.nodes)), key=lambda i: (
            (mesh.nodes[i][0] - p[0]) ** 2 + (mesh.nodes[i][1] - p[1]) ** 2
            + (mesh.nodes[i][2] - p[2]) ** 2))
        d = math.dist(mesh.nodes[node], p)
        s = fields.s[node]
        rows.append({"label": probe.get("label"), "point_mm": _pt(p),
                     "node_mm": _pt(mesh.nodes[node]), "node_distance_mm": _r(d, 4),
                     "von_mises_mpa": _r(vm[node], 4),
                     "s_xx_mpa": _r(s[0], 4), "s_yy_mpa": _r(s[1], 4), "s_zz_mpa": _r(s[2], 4),
                     "s_xy_mpa": _r(s[3], 4), "s_yz_mpa": _r(s[4], 4), "s_zx_mpa": _r(s[5], 4),
                     "displacement_mm": [_r(x, 6) for x in fields.u[node]],
                     "reads_the_nearest_node": True,
                     "near": d <= h})
    return rows


def _converge(shape, first, h, fixed_ids, load_specs, mat, density, gravity, constrained, away,
              deadline):
    """Solve again at half the size and say how far each answer moved."""
    h2 = h / 2.0
    if estimate(shape.Volume, h2) > MAX_ELEMENTS:
        return {"ran": False, "summary": (f"mesh not converged: the half-size mesh ({h2:g} mm) "
                                          f"would be too large to solve in time, so it was "
                                          f"not run")}
    try:
        mesh, fields, fixed_nodes, applied, areas = _solve_case(
            shape, h2, fixed_ids, load_specs, mat, density, gravity, deadline)
    except (fem.Unavailable, NotMeasured) as exc:
        return {"ran": False, "summary": f"mesh not converged: the half-size mesh could not "
                                         f"be solved ({exc})"}
    vm, disp, top, big, d_top, away_node = _measures(shape, mesh, fields, constrained, h2,
                                                     max(away, CONSTRAINT_BAND * h2))
    d1, d2 = first["max_displacement_mm"], disp[big]
    p1, p2 = first["max_von_mises_mpa"], vm[top]
    a1 = (first.get("peak_away_from_constraints") or {}).get("von_mises_mpa")
    a2 = vm[away_node] if away_node is not None else None

    def change(a, b):
        return None if a in (None, 0) or b is None else (b - a) / a

    row = {"ran": True, "mesh_mm": [_r(h, 4), _r(h2, 4)], "elements": [first["mesh"]["elements"],
                                                                        len(mesh.tets)],
           "max_displacement_mm": [d1, _r(d2, 6)], "max_displacement_change": change(d1, d2),
           "max_von_mises_mpa": [p1, _r(p2, 3)], "max_von_mises_change": change(p1, p2),
           "peak_away_mpa": [a1, None if a2 is None else _r(a2, 3)],
           "peak_away_change": change(a1, a2)}
    row["displacement_converged"] = (row["max_displacement_change"] is not None
                                     and abs(row["max_displacement_change"]) < CONVERGED_FRACTION)
    # a peak at a constraint's edge is a singularity: it has no converged value to
    # approach, whatever one halving happened to show
    row["peak_converged"] = (row["max_von_mises_change"] is not None
                             and abs(row["max_von_mises_change"]) < CONVERGED_FRACTION
                             and not first["peak_at_constraint"])
    row["peak_away_converged"] = (row["peak_away_change"] is not None
                                  and abs(row["peak_away_change"]) < CONVERGED_FRACTION)
    pct = lambda c: "n/a" if c is None else f"{100 * c:+.1f}%"  # noqa: E731
    row["summary"] = (
        f"convergence ({h:g} to {h2:g} mm): displacement {pct(row['max_displacement_change'])}, "
        f"peak von Mises {pct(row['max_von_mises_change'])}"
        + (" (a peak at a constraint is a singularity and is expected to keep growing)"
           if first["peak_at_constraint"] else "")
        + f", peak away from constraints {pct(row['peak_away_change'])}")
    return row
