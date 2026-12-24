"""`modal` and `buckling`: the eigenvalue analyses of a body, or of several bodies
bonded where they touch (SIMULATION_DYNAMICS.md section 6).

    modal(body, fixed, modes, E_gpa, poisson, density_g_cm3, each with a source)
    buckling(body, fixed, loads, modes, E_gpa, poisson, each with a source)

Both are `mechanics.QUERIES` entries reached through the existing `measure` request,
and both build on `stress.Setup`: the same model, faces, supports, loads, mesh and
solver boundary as `stress` (`gmsh` and `ccx` run as separate programs on a copy of
the solid in a temporary folder that is removed after). They READ AND NEVER WRITE.

`modal` asks CalculiX for the lowest natural frequencies (`*FREQUENCY`) and their mode
shapes. A body that nothing holds (or holds in only some directions) has RIGID-BODY
MODES at zero frequency: up to six of them, solved to round-off. They are told apart
from the elastic modes by their SHAPE, not by a frequency threshold: a mode whose
motion a translation plus a small rotation explains to within 5 % (`fem.rigid_residual`)
is rigid. The analysis asks for six more modes than wanted when anything can move
freely, so the elastic modes asked for still come back.

`buckling` asks for the linear buckling factors of the stated loads (`*BUCKLE`): the
load at which the PERFECT shape buckles is the factor times the load given. It is an
eigenvalue of a perfect, elastic shape: imperfection and yielding lower it, and the
answer says so.

EVERY NUMBER IS THE CALLER'S, AND EVERY ONE STATED IS USED (SOURCES_INFORM.md): the
modulus and Poisson's ratio as for `stress` (`stress_inputs.parse_material`), the
density for `modal` (a frequency goes as 1/sqrt(density)): stated, else each body's
material stamp, said as citing no datasheet. Each figure's source is listed; one that
is the caller's own estimate (`guess`, or no source) is named in `estimates` and the
summary and solved like any other. Nothing refuses: what cannot be solved reads
`{"measured": false, "status": "NOT MEASURED", reasons}`.
"""
import math
import shutil
import tempfile
import time

from . import fem, structural
from .model import KernelError
from .stress import (
    _face_words, _materials, _pt, _r, _stated_density, Setup, body_densities, body_materials,
    common_inputs, mesh_size, parse_print_frame)
from .stress_inputs import (
    DEFAULT_SECONDS, MAX_ELEMENTS, NotMeasured, estimate, estimate_words, not_measured,
    parse_loads,
    parse_material)

#: A mode is rigid when a rigid motion explains all but this fraction of it.
RIGID_RESIDUAL = 0.05
#: The most modes one call asks for.
MAX_MODES = 30
#: A frequency (or factor) is converged when one halving of the mesh moves it less.
CONVERGED_FRACTION = 0.02

MODAL_ASSUMPTIONS = (
    "linear elastic, small vibrations, no damping and no preload (a part under load or "
    "spinning has somewhat different frequencies)",
    "a fixed face is perfectly rigid: a real mount is softer, which LOWERS every frequency",
    "the material is isotropic and the solid fully dense, unless `print_frame` says otherwise",
)
BUCKLING_ASSUMPTIONS = (
    "linear (eigenvalue) buckling of the PERFECT shape: a real part has imperfections that "
    "lower the load, often by a large fraction for thin shells; read the factor as an upper "
    "bound",
    "elastic only: a member stocky enough to yield before it buckles fails at a LOWER load "
    "than this, and nothing here says where yielding starts (run `stress` at the critical "
    "load to see the stress then)",
    "a fixed face is perfectly rigid; the loads keep their direction as the shape buckles",
)


def _modes_count(modes, default):
    if modes is None:
        return default
    try:
        n = int(structural.number(modes, "modes"))
    except ValueError as exc:
        raise NotMeasured(str(exc)) from None
    if n < 1 or n > MAX_MODES:
        raise NotMeasured(f"`modes` is how many modes to find, 1 to {MAX_MODES}")
    return n


def _shape_words(mdl, setup, shape):
    """Where a mode moves most: the node, the direction it moves in there, the face it
    is on, and (several bodies) the body."""
    mesh = setup.mesh
    size = [math.sqrt(u[0] ** 2 + u[1] ** 2 + u[2] ** 2) for u in shape]
    top = max(range(len(size)), key=size.__getitem__)
    u = shape[top]
    m = size[top] or 1.0
    direction = [_r(c / m, 3) for c in u]
    axis = "xyz"[max(range(3), key=lambda k: abs(u[k]))]
    out = {"moves_most_at_mm": _pt(mesh.nodes[top]), "direction": direction,
           "mostly_along": axis, "face": _face_words(mdl, mesh.nodes[top])}
    if mdl.several:
        out["body"] = (out["face"] or {}).get("body")
    if mdl.placing.values is not None:
        b = setup.node_bodies()[top]
        out["moves_most_at_as_built_mm"] = _pt(mdl.placing.as_built(b, mesh.nodes[top]))
    return out


def _solve(mdl, h, fixed, held, loads, materials, kind, n, deadline, need_support):
    work = tempfile.mkdtemp(prefix="athena-fem-")
    try:
        setup = Setup(mdl, h, fixed, held, loads, False, None, work, deadline,
                      need_support=need_support)
        floating = not fixed or any(not sup for _, sup in setup.pieces) or bool(setup.held_nodes)
        ask = n + 6 if (kind == "frequency" and floating) else n
        if kind == "frequency" and setup.counted:
            ask = n + setup.free_motions
        limit = max(2.0, deadline - time.monotonic())
        material = setup.material(materials)
        if kind == "frequency":
            result = fem.solve_frequencies(setup.mesh, setup.boundary, material, ask, work, limit)
        else:
            result = fem.solve_buckling_scaled(setup.mesh, setup.boundary, material, ask, work,
                                               limit)
        return setup, result
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _material(mdl, E_gpa, E_source, poisson, poisson_source, source, print_frame):
    mat, _, _ = parse_material(E_gpa, E_source, poisson, poisson_source, None, None, source,
                               None, None, False, None)
    frame = parse_print_frame(print_frame, mat, source) if print_frame is not None else None
    return mat, frame


def _inputs_words(mat):
    return {"E_gpa": {"value": mat["E"][0], "source": mat["E"][2]},
            "poisson": {"value": mat["nu"][0], "source": mat["nu"][2]}}


def _guess_words(mat, out, density=None, frame=None):
    """Name the figures that are the caller's own estimate (information only: each was
    used)."""
    figures = {"E_gpa": mat["E"], "poisson": mat["nu"], "density_g_cm3": density}
    if frame is not None:
        figures["print_frame.E_across_gpa"] = frame["E_across"]
    names, said = estimate_words(figures)
    out["estimates"] = names
    out["E_guessed"] = "E_gpa" in names
    out["poisson_guessed"] = "poisson" in names
    out["density_guessed"] = "density_g_cm3" in names
    if said:
        out["assumptions"].append(said)


def _estimate_summary(out):
    if out.get("estimates"):
        out["summary"] += f"; resting on the caller's own estimate of {', '.join(out['estimates'])}"


def _not_joints(mdl):
    return "; not across the joints modelled as joints" if mdl.joints.modelled else ""


def _mesh_words(h, said, setup, result):
    return {"size_mm": _r(h, 4), "size_was": said, "nodes": len(setup.mesh.nodes),
            "elements": len(setup.mesh.tets), "order": 2, "mesher": "gmsh", "solver": "ccx",
            "mesh_seconds": _r(setup.mesh.seconds, 2), "solve_seconds": _r(result.seconds, 2)}


def _no_contact(contact, what):
    if contact:
        raise NotMeasured(f"`contact` is not taken here: this is a LINEAR analysis of {what}, about one "
                          f"stiffness, and faces that open, close or slide have none. Bond the bodies "
                          f"(leave `contact` out) or model the joint; `stress` takes contact")


def _guarded(fn, *args):
    started = time.monotonic()
    try:
        out = fn(started, *args)
    except NotMeasured as exc:
        return not_measured(exc.args[0] if exc.args else "the setup cannot be solved")
    except fem.Unavailable as exc:
        return not_measured(str(exc), solver_failed=True)
    except (KernelError, ValueError) as exc:
        if getattr(exc, "refusal", False):
            raise
        return not_measured(str(exc))
    out["seconds"] = _r(time.monotonic() - started, 2)
    return out


def _change_row(first, second, h, h2):
    rows = []
    for k, (a, b) in enumerate(zip(first, second)):
        c = None if a == 0 else (b - a) / a
        rows.append({"mode": k + 1, "values": [_r(a, 4), _r(b, 4)],
                     "change": None if c is None else _r(c, 5),
                     "converged": c is not None and abs(c) < CONVERGED_FRACTION})
    pct = ", ".join("n/a" if r["change"] is None else f"{100 * r['change']:+.2f}%" for r in rows)
    return {"ran": True, "mesh_mm": [_r(h, 4), _r(h2, 4)], "modes": rows,
            "converged": bool(rows) and all(r["converged"] for r in rows),
            "summary": f"convergence ({h:g} to {h2:g} mm): {pct}"}


# ── modal ───────────────────────────────────────────────────────────────────

def modal(body, fixed=None, modes=None, E_gpa=None, E_source=None, poisson=None,
          poisson_source=None, density_g_cm3=None, density_source=None, source=None,
          mesh_mm=None, converge=False, time_limit_s=DEFAULT_SECONDS, bodies=None,
          supports=None, print_frame=None, materials=None, pose=None, joints=None,
          contact=None):
    """The lowest natural frequencies (Hz) of a body as it is held, and where each mode
    moves most. `fixed`: faces held in all three directions; none (and no `supports`)
    is a FREE body, whose six rigid-body modes are found, told apart by their shape and
    listed apart. `modes`: how many elastic modes (6)."""
    return _guarded(_modal, body, fixed, modes, E_gpa, E_source, poisson, poisson_source,
                    density_g_cm3, density_source, source, mesh_mm, converge, time_limit_s,
                    bodies, supports, print_frame, materials, pose, joints, contact)


def _modal(started, body, fixed, modes, E_gpa, E_source, poisson, poisson_source,
           density_g_cm3, density_source, source, mesh_mm, converge, time_limit_s, bodies,
           supports, print_frame, materials, pose, joints, contact):
    _no_contact(contact, "vibration")
    n = _modes_count(modes, 6)
    mdl, fixed_refs, held, deadline = common_inputs(body, bodies, fixed, supports,
                                                    time_limit_s, started, pose, joints)
    mat, frame = _material(mdl, E_gpa, E_source, poisson, poisson_source, source, print_frame)
    mats, own = body_materials(mdl, materials, mat)
    given = _stated_density(density_g_cm3, density_source or source)
    per = body_densities(mdl, given, "a natural frequency", own)
    densities = [d for d, _ in per]
    h, said = mesh_size(mdl, mesh_mm)
    materials = _materials(mdl, mats, densities, frame)
    setup, result = _solve(mdl, h, fixed_refs, held, [], materials, "frequency", n, deadline,
                           need_support=False)
    elastic, rigid = _split(setup, result)
    if not elastic:
        raise NotMeasured(f"every one of the {len(result.values)} modes found is a rigid-body "
                          f"mode: ask for more `modes`, or hold the body")
    rows = []
    for k, (hz, shape, residual) in enumerate(elastic[:n]):
        rows.append({"mode": k + 1, "frequency_hz": _r(hz, 3), "rigid_residual": _r(residual, 4),
                     **_shape_words(mdl, setup, shape)})
    mass_g = sum(s.Volume * densities[b] for b, s in enumerate(mdl.shapes)) / 1000.0
    out = {
        "measured": True, "status": "MEASURED", "body": mdl.names[0],
        "first_frequency_hz": rows[0]["frequency_hz"], "modes": rows,
        "rigid_body_modes": {
            "count": len(rigid),
            "frequencies_hz": [_r(hz, 6) for hz, _, _ in rigid],
            "told_apart_by": (
                f"shape: a mode is rigid when a translation plus a small rotation explains "
                f"all but {100 * RIGID_RESIDUAL:g} % of its motion (`rigid_residual` is the "
                f"part left unexplained: near 0 for a rigid mode, large for one that bends); "
                f"a body held by `fixed` faces has none")},
        "mass_g": _r(mass_g, 3),
        "mesh": _mesh_words(h, said, setup, result),
        "inputs": {**_inputs_words(mat),
                   "density_g_cm3": [{"body": name, "value": d, "source": src}
                                     for name, (d, src) in zip(mdl.names, per)]},
        "warnings": [], "assumptions": list(MODAL_ASSUMPTIONS),
    }
    if setup.counted:
        out["rigid_body_modes"]["told_apart_by"] = (
            "counting: the ways the bodies, taken as rigid, can move past their supports and "
            "joints. A joint that swings freely is one of them: it has no frequency here, "
            "because gravity's pull on it is not modelled")
    if len(elastic) < n:
        out["warnings"].append(f"only {len(elastic)} elastic modes came back of the {n} asked "
                               f"for")
    if mdl.several:
        out["bodies"] = list(mdl.names)
        out["assumptions"].append("the bodies are BONDED where they touch (meshed through "
                                  "with shared nodes); a body that touches none vibrates on "
                                  "its own" + _not_joints(mdl))
    if frame is not None:
        out["assumptions"] += frame["assumptions"]
    if any(src.startswith("kernel:") for _, src in per):
        out["warnings"].append("a density is the kernel's table's, which cites no datasheet: "
                               "give `density_g_cm3` with a source to rest on a stated one")
    _guess_words(mat, out, given, frame)
    if converge:
        h2 = h / 2.0
        if estimate(mdl.volume, h2) > MAX_ELEMENTS:
            out["convergence"] = {"ran": False, "summary": f"not converged: the half-size mesh "
                                                           f"({h2:g} mm) is too large to solve"}
        else:
            try:
                s2, r2 = _solve(mdl, h2, fixed_refs, held, [], materials, "frequency", n,
                                deadline, need_support=False)
                e2, _ = _split(s2, r2)
                out["convergence"] = _change_row([hz for hz, _, _ in elastic[:n]],
                                                 [hz for hz, _, _ in e2[:n]], h, h2)
            except (fem.Unavailable, NotMeasured) as exc:
                out["convergence"] = {"ran": False, "summary": f"not converged: the half-size "
                                                               f"mesh could not be solved ({exc})"}
        out["warnings"].append(out["convergence"]["summary"])
    else:
        out["warnings"].append("mesh not converged unless `converge` ran: a frequency read from "
                               "one mesh is a little high (a mesh is stiffer than the solid)")
    out["summary"] = (
        "natural frequencies " + ", ".join(f"{r['frequency_hz']:.4g}" for r in rows) + " Hz"
        + (f" ({len(rigid)} rigid-body modes at ~0 Hz set apart)" if rigid else "")
        + f"; mode 1 moves most at {rows[0]['moves_most_at_mm']} along {rows[0]['mostly_along']}"
        + f"; {len(setup.mesh.tets)} tetrahedra of {h:g} mm")
    _estimate_summary(out)
    mdl.joints.words(out, mdl, setup)
    return out


def _split(setup, result):
    """(elastic, rigid): each [(frequency Hz, shape, rigid residual)], lowest first. With
    modelled joints a stiff arm swinging on a spring is a rigid SHAPE too, so there the
    modes at zero are counted instead (`fem_joints.motions`): the lowest of them."""
    elastic, rigid = [], []
    if setup.counted:
        rows = [(hz, shape, fem.rigid_residual(setup.mesh.nodes, shape))
                for hz, shape in zip(result.values, result.shapes)]
        return rows[setup.free_motions:], rows[:setup.free_motions]
    for hz, shape in zip(result.values, result.shapes):
        residual = fem.rigid_residual(setup.mesh.nodes, shape)
        (rigid if residual < RIGID_RESIDUAL else elastic).append((hz, shape, residual))
    return elastic, rigid


# ── buckling ────────────────────────────────────────────────────────────────

def buckling(body, fixed, loads=None, modes=None, E_gpa=None, E_source=None, poisson=None,
             poisson_source=None, source=None, mesh_mm=None, converge=False,
             time_limit_s=DEFAULT_SECONDS, bodies=None, supports=None, print_frame=None,
             materials=None, pose=None, joints=None, contact=None):
    """The linear buckling factors of the stated `loads` (the load that buckles the
    perfect shape is the factor times the load), the lowest first, and where each
    buckling mode moves most. `modes`: how many (4)."""
    return _guarded(_buckling, body, fixed, loads, modes, E_gpa, E_source, poisson,
                    poisson_source, source, mesh_mm, converge, time_limit_s, bodies, supports,
                    print_frame, materials, pose, joints, contact)


def _buckling(started, body, fixed, loads, modes, E_gpa, E_source, poisson, poisson_source,
              source, mesh_mm, converge, time_limit_s, bodies, supports, print_frame,
              materials, pose, joints, contact):
    _no_contact(contact, "buckling")
    n = _modes_count(modes, 4)
    mdl, fixed_refs, held, deadline = common_inputs(body, bodies, fixed, supports,
                                                    time_limit_s, started, pose, joints)
    mat, frame = _material(mdl, E_gpa, E_source, poisson, poisson_source, source, print_frame)
    if not fixed_refs and not held:
        raise NotMeasured("nothing holds the body: name the faces that are fixed in `fixed`, "
                          "or give `supports`")
    load_specs = [(sel, mdl.faces(sel, "a load's `faces`"), kind, value)
                  for sel, kind, value in parse_loads(loads)]
    if not load_specs:
        raise NotMeasured("buckling needs `loads`: the factor is a multiple of them")
    mats, _ = body_materials(mdl, materials, mat)
    h, said = mesh_size(mdl, mesh_mm)
    materials = _materials(mdl, mats, None, frame)
    setup, result = _solve(mdl, h, fixed_refs, held, load_specs, materials, "buckle", n,
                           deadline, need_support=True)
    applied = math.sqrt(sum(a * a for a in setup.applied))
    rows = []
    for k, (factor, shape) in enumerate(zip(result.values, result.shapes)):
        rows.append({"mode": k + 1, "factor": _r(factor, 5),
                     "critical_load_n": _r(factor * applied, 3),
                     **_shape_words(mdl, setup, shape)})
    positive = [r for r in rows if r["factor"] > 0]
    out = {
        "measured": True, "status": "MEASURED", "body": mdl.names[0],
        "load_factor": positive[0]["factor"] if positive else None,
        "critical_load_n": positive[0]["critical_load_n"] if positive else None,
        "applied_n": [_r(x, 4) for x in setup.applied], "modes": rows,
        "mesh": _mesh_words(h, said, setup, result),
        "inputs": _inputs_words(mat),
        "warnings": [], "assumptions": list(BUCKLING_ASSUMPTIONS),
    }
    if any(r["factor"] < 0 for r in rows):
        out["warnings"].append("a negative factor is a buckling load with every load REVERSED "
                               "(the factor's size times the reversed load); it says nothing "
                               "about the load as stated")
    if positive and positive[0]["factor"] < 1.0:
        out["warnings"].append(f"the factor is below 1: the perfect shape buckles under "
                               f"{100 * positive[0]['factor']:.0f} % of the stated load")
    if not positive:
        out["warnings"].append("no positive factor among the modes found: under these loads "
                               "the shape does not buckle in the lowest modes asked for")
    if mdl.several:
        out["bodies"] = list(mdl.names)
        out["assumptions"].append("the bodies are BONDED where they touch" + _not_joints(mdl))
    if frame is not None:
        out["assumptions"] += frame["assumptions"]
    _guess_words(mat, out, None, frame)
    if converge:
        h2 = h / 2.0
        if estimate(mdl.volume, h2) > MAX_ELEMENTS:
            out["convergence"] = {"ran": False, "summary": f"not converged: the half-size mesh "
                                                           f"({h2:g} mm) is too large to solve"}
        else:
            try:
                _, r2 = _solve(mdl, h2, fixed_refs, held, load_specs, materials, "buckle", n,
                               deadline, need_support=True)
                out["convergence"] = _change_row(result.values, r2.values, h, h2)
            except (fem.Unavailable, NotMeasured) as exc:
                out["convergence"] = {"ran": False, "summary": f"not converged: the half-size "
                                                               f"mesh could not be solved ({exc})"}
        out["warnings"].append(out["convergence"]["summary"])
    else:
        out["warnings"].append("mesh not converged unless `converge` ran: a factor read from "
                               "one mesh is a little high (a mesh is stiffer than the solid)")
    if positive:
        out["summary"] = (f"buckling factor {positive[0]['factor']:.4g}: the perfect shape "
                          f"buckles at {positive[0]['critical_load_n']:.5g} N (the stated "
                          f"{applied:.4g} N times the factor); mode 1 moves most at "
                          f"{positive[0]['moves_most_at_mm']} along "
                          f"{positive[0]['mostly_along']}; an upper bound (perfect, elastic); "
                          f"{len(setup.mesh.tets)} tetrahedra of {h:g} mm")
    else:
        out["summary"] = ("no positive buckling factor in the lowest "
                          f"{len(rows)} modes: factors {[r['factor'] for r in rows]}")
    _estimate_summary(out)
    mdl.joints.words(out, mdl, setup)
    return out
