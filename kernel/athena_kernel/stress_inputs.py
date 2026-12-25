"""What `stress` takes in, and when it says NOT MEASURED (GENERATIVE.md section 5).

No FreeCAD in this file, so every rule here runs and is tested on any machine
(`tests/test_stress_inputs.py`), like `structural.py`. It decides, from the numbers a
caller stated, whether an analysis can be made at all and says why not in a sentence:

  * every figure the caller states (modulus, Poisson's ratio, yield stress, density) is
    USED, whatever its source (SOURCES_INFORM.md, 2026-12-08). Its source
    (`structural.parse_source`: datasheet | brief | measured | calculated | guess) is
    information carried into the answer; a missing or untagged source is recorded as
    `guess`, read as the caller's own estimate. Only a MISSING number (or one the
    element cannot take) is NOT MEASURED, naming it;
  * the yield stress decides only the safety factor: absent, the stresses are still
    given and the safety factor reads NOT MEASURED;
  * a load is a total force or a pressure on FACES, or `point_loads`: forces and moments
    at points, spread over the faces named (`load_spread.py`). A force at a bare point has
    no finite stress, and a load that names no face is nothing the solver can use: each is
    NOT MEASURED with the reason, never a refusal and never a number.

The harness informs, it does not refuse (the owner's standing rule), so these raise
`NotMeasured` and the query turns it into an answer.
"""
from . import structural

#: Seconds `stress` may take in all unless the call says (`time_limit_s`; the client waits a
#: little longer than whatever it says).
DEFAULT_SECONDS = 45.0
#: Tetrahedra it will try to solve, by an estimate from the volume and the mesh size.
MAX_ELEMENTS = 120_000
#: Peak von Mises within this many mesh sizes of a constrained face is "at the constraint".
CONSTRAINT_BAND = 2.0
#: A converged quantity moves less than this fraction under one halving of the mesh.
CONVERGED_FRACTION = 0.05
#: The mean element volume of a tetrahedral mesh of size h is about this x h^3 (measured).
ELEMENT_VOLUME = 0.1

ASSUMPTIONS = (
    "linear elastic and small displacement; the material is isotropic and the solid fully "
    "dense (a printed part is neither: its layers are weaker and its infill is ignored, unless `print_frame` or `infill` "
    "says so)",
    "no contact and no bolts: a bolt is a fixed face or a load face, said as such",
    "no stress concentration below the mesh size",
)


class NotMeasured(Exception):
    """Raised while taking the inputs to answer NOT MEASURED with this reason (a
    sentence, or a list of them)."""


def not_measured(reasons, **extra):
    """The answer of a stress that could not be made: never a number, always why."""
    reasons = [reasons] if isinstance(reasons, str) else list(reasons)
    return {"measured": False, "status": "NOT MEASURED", "reasons": reasons,
            "summary": "NOT MEASURED: " + "; ".join(reasons), "assumptions": list(ASSUMPTIONS),
            **extra}


#: How a figure whose source is `guess` (or none) is named in an answer.
OWN_ESTIMATE = "the caller's own estimate"


def stated(value, source, name, unit):
    """(number, tag, text) of a stated number; NotMeasured names what is missing. A
    missing or untagged source is not a reason to withhold the number: it is kept as
    a `guess` (SOURCES_INFORM.md)."""
    if value is None:
        raise NotMeasured(f"`{name}` is needed (in {unit}): none was given")
    try:
        number = structural.number(value, name, positive=True)
    except ValueError as exc:
        raise NotMeasured(str(exc)) from None
    try:
        tag, text = structural.parse_source(source, f"`{name}`")
    except ValueError:
        said = " ".join(str(source or "").split())
        tag, text = "guess", (f"guess: the source {said!r} is not tagged" if said
                              else "guess: no source was given")
    return number, tag, text


def estimate_words(figures):
    """(names of the figures that are the caller's own estimate, one assumption line
    naming each with its value) of {name: (number, tag, text)}."""
    names = [n for n, f in figures.items() if f is not None and f[1] == "guess"]
    if not names:
        return names, None
    said = ", ".join(f"{n} {figures[n][0]:g}" for n in names)
    return names, f"{OWN_ESTIMATE} (source `guess`), used as given: {said}"


def parse_material(E_gpa, E_source, poisson, poisson_source, yield_mpa, yield_source, source,
                   density_g_cm3, density_source, gravity, body_material):
    """(modulus and Poisson's ratio as {E, nu: (number, tag, text)}, the yield stress
    (number, tag, text) or None, the density (number, tag, text) or None). Raises
    NotMeasured with every reason when the analysis cannot be made. A single `source`
    stands for any of E, Poisson and yield that has none of its own."""
    E_source = E_source or source
    poisson_source = poisson_source or source
    yield_source = yield_source or source
    problems = []
    got: dict = {}
    try:
        got["E"] = stated(E_gpa, E_source, "E_gpa", "GPa")
    except NotMeasured as exc:
        problems.append(exc.args[0])
    # Every stated figure is used whatever its source; a MISSING number is still NOT
    # MEASURED, and so is a ratio the element cannot take.
    try:
        got["nu"] = stated(poisson, poisson_source, "poisson", "a ratio")
    except NotMeasured as exc:
        problems.append(exc.args[0])
    if problems:
        raise NotMeasured(problems)
    nu = got["nu"][0]
    if not 0.0 <= nu < 0.5:
        raise NotMeasured(f"`poisson` {nu:g} is not a ratio below 0.5 (at 0.5 the material is "
                          f"incompressible and this element locks; a metal is about 0.3)")
    yld = None
    if yield_mpa is not None:
        yld = stated(yield_mpa, yield_source, "yield_mpa", "MPa")
    density = None
    if gravity:
        if density_g_cm3 is not None:
            try:
                density = stated(density_g_cm3, density_source, "density_g_cm3", "g/cm3")
            except NotMeasured as exc:
                raise NotMeasured(f"gravity needs the density: {exc.args[0]}") from None
        elif body_material and body_material.get("density_g_cm3"):
            density = (float(body_material["density_g_cm3"]), "kernel",
                       f"kernel: the density table's {body_material.get('name')} "
                       f"(ops.MATERIALS, which cites no datasheet)")
        else:
            raise NotMeasured("gravity needs a density: the body has no material, so give "
                              "`density_g_cm3` with a `density_source`")
    return got, yld, density


def selectors(value, name):
    """A list of face-selector strings from one string or a list of them."""
    if value in (None, [], ""):
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value):
        return list(value)
    raise NotMeasured(f"`{name}` is a face selector such as faces(at=\"min x\"), or a list "
                      f"of them")


def parse_loads(loads):
    """[(selectors, kind, value)] with kind `force` (a vector in N), `pressure` (MPa) or `points`
    (forces and moments at points, spread by `load_spread`) or `air` (another answer's load over the
    surface, `air_load`: no selectors); NotMeasured for what the solver cannot take."""
    if loads in (None, []):
        return []
    if isinstance(loads, dict):
        loads = [loads]
    if not isinstance(loads, list):
        raise NotMeasured("`loads` is a list of {faces, force_n} or {faces, pressure_mpa}")
    out = []
    for n, load in enumerate(loads):
        label = f"loads[{n}]"
        if not isinstance(load, dict):
            raise NotMeasured(f"{label} must be an object with `faces` and `force_n` or "
                              f"`pressure_mpa`")
        if "from" in load:
            if str(load["from"]).strip().lower() in ("wing", "propeller"):
                from . import bending
                out.append(([], "air", bending.parse(load, label)))
                continue
            if set(load) - {"from", "job"}:
                raise NotMeasured(f"{label} is {{\"from\": \"flow\", \"job\"?}}: the last `flow`'s load over the bodies "
                                  f"as it lay, or a finished fitted run's; `faces` and sizes are its own")
            out.append(([], "air", dict(load)))
            continue
        for key in load:
            if key in ("at", "point", "node", "position"):
                raise NotMeasured(
                    f"{label} is a force at a POINT (`{key}`): a force at a point has no finite "
                    f"stress, so a number from one would only measure the mesh. Spread it over "
                    f"the face it acts on: `faces` and `force_n` (the total force), or `faces` "
                    f"and `pressure_mpa`")
            if key in ("moment", "moment_nmm", "torque", "torque_nmm"):
                raise NotMeasured(
                    f"{label} is a moment, which needs the point it is about: `faces` and "
                    f"`point_loads` [{{at_mm, force_n, moment_nmm}}], or a pair of opposite forces on "
                    f"two faces")
            if key not in ("faces", "force_n", "pressure_mpa", "point_loads"):
                raise NotMeasured(f"{label} has no field {key!r}. Its fields are faces, "
                                  f"force_n, pressure_mpa, point_loads")
        sel = selectors(load.get("faces"), f"{label}.faces")
        if not sel:
            raise NotMeasured(f"{label} names no `faces`: a load acts over faces, never at a point")
        if sum(load.get(k) is not None for k in ("force_n", "pressure_mpa", "point_loads")) != 1:
            raise NotMeasured(f"{label} needs exactly one of `force_n` [fx, fy, fz], "
                              f"`pressure_mpa` or `point_loads`")
        if load.get("point_loads") is not None:
            from . import load_spread
            out.append((sel, "points", load_spread.parse(load["point_loads"], f"{label}.point_loads")))
        elif load.get("force_n") is not None:
            try:
                vec = structural.point(load["force_n"], f"{label}.force_n")
            except ValueError as exc:
                raise NotMeasured(str(exc)) from None
            out.append((sel, "force", vec))
        else:
            try:
                p = structural.number(load["pressure_mpa"], f"{label}.pressure_mpa")
            except ValueError as exc:
                raise NotMeasured(str(exc)) from None
            out.append((sel, "pressure", p))
    return out


def default_mesh(dims):
    """A mesh size from a body's three extents: about 2.5 elements across its
    thinnest direction, at most 20 along its longest, at least 1/120 of it."""
    lo, mid, hi = sorted(dims)
    return max(min(hi / 20.0, lo / 2.5), hi / 120.0)


def estimate(volume_mm3, h):
    """About how many tetrahedra a mesh of size *h* makes of this volume."""
    return volume_mm3 / (ELEMENT_VOLUME * h ** 3)
