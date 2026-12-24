"""Arithmetic for the machine-testing queries (SIMULATION_MACHINES.md).

No FreeCAD in this file, on purpose: every formula here runs and is tested on
any machine (like `guard.py`), and `mechanics.py` is the part that reads the
kernel. Nothing here knows what an arm, a frame or a gearbox is: a mass is a
number at a point, a joint is an origin and an axis, a support is a set of
points.

Units: millimetres, grams, newtons, newton-metres, degrees, MPa, GPa.
"""
import math

#: Standard gravity, m/s2 (the defined value, not a measurement). Gravity
#: points along -Z in every answer that uses it.
G = 9.80665

#: The tags a stated number must carry, so a guess is never mistaken for a
#: datasheet. A guess is allowed and is printed as one.
SOURCE_TAGS = ("datasheet", "brief", "measured", "calculated", "guess")


# ── stated numbers carry their source ───────────────────────────────────────

def parse_source(raw, what):
    """(tag, text) of a stated number's source, or a refusal sentence.

    A source reads `tag: where it came from` or just `tag`. The tag is one of
    SOURCE_TAGS; nothing else is accepted, because a free-text field is where
    a guess gets dressed up as a fact.
    """
    text = " ".join(str(raw or "").split())
    if not text:
        raise ValueError(
            f"{what} needs a `source`: one of {', '.join(SOURCE_TAGS)}, then "
            f"where it came from (\"datasheet: TowerPro SG90 page\"). Say "
            f"\"guess\" if it is one")
    tag = text.split(":", 1)[0].strip().lower()
    if tag not in SOURCE_TAGS:
        raise ValueError(
            f"{what}: the source {text!r} must start with one of "
            f"{', '.join(SOURCE_TAGS)} (then a colon and where it came from)")
    return tag, text


def number(value, name, positive=False, nonneg=False):
    """A finite number, else a refusal sentence (a bool is not one)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"`{name}` must be a number")
    try:
        out = float(value)
    except ValueError:
        raise ValueError(f"`{name}` must be a number") from None
    if out != out or abs(out) == float("inf"):
        raise ValueError(f"`{name}` must be a finite number")
    if positive and out <= 0:
        raise ValueError(f"`{name}` must be above 0")
    if nonneg and out < 0:
        raise ValueError(f"`{name}` must be 0 or more")
    return out


def point(value, name):
    """[x, y, z] in millimetres, else a refusal sentence."""
    if (not isinstance(value, (list, tuple)) or len(value) != 3):
        raise ValueError(f"`{name}` must be [x, y, z] in mm")
    return tuple(number(v, f"{name}[{i}]") for i, v in enumerate(value))


# ── vectors ─────────────────────────────────────────────────────────────────

def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


# ── mass ────────────────────────────────────────────────────────────────────

def combine(masses):
    """(total_g, centre) of [(mass_g, (x, y, z)), ...]; (0, None) if empty."""
    total = sum(m for m, _ in masses)
    if total <= 0:
        return 0.0, None
    return total, tuple(sum(m * p[i] for m, p in masses) / total
                        for i in range(3))


def weight_n(mass_g):
    """The weight of *mass_g* grams in newtons."""
    return mass_g / 1000.0 * G


# ── statics ─────────────────────────────────────────────────────────────────

def joint_load(motion, origin, axis, loads):
    """What a joint must hold against *loads* [(point_mm, (fx, fy, fz) N)].

    A revolute or cylindrical joint: the torque of the loads about its axis,
    N*m, tau = axis . sum((p - origin) x F). A slider: the force along its
    axis, N. Signed (positive = the loads turn it right-handed about the
    axis, or push it along +axis); the joint must supply the opposite.
    """
    if motion == "slider":
        return sum(dot(axis, f) for _, f in loads)
    total = 0.0
    for p, f in loads:
        r = sub(p, origin)
        total += dot(axis, cross(r, f)) / 1000.0     # mm * N -> N*m
    return total


def joint_carried(origin, axis, loads):
    """Everything *loads* put on a joint, split along and across its axis: the
    resultant force (N) and its moment about the joint's ORIGIN (N*m). For a
    revolute joint the moment along the axis is what drives it (`joint_load`);
    the force and the moment across the axis are what its shaft, bearing or
    guide carries instead. The moment across depends on where the origin is
    put along the axis; that is the point it is taken about."""
    force = [0.0, 0.0, 0.0]
    moment = [0.0, 0.0, 0.0]
    for p, f in loads:
        m = cross(sub(p, origin), f)
        for k in range(3):
            force[k] += f[k]
            moment[k] += m[k] / 1000.0                # mm * N -> N*m

    def split(v):
        along = dot(axis, v)
        across = [v[k] - along * axis[k] for k in range(3)]
        return along, sum(a * a for a in across) ** 0.5

    f_along, f_across = split(force)
    m_along, m_across = split(moment)
    return {"force_n": tuple(force), "force_along_n": f_along,
            "force_across_n": f_across, "moment_nm": tuple(moment),
            "moment_along_nm": m_along, "moment_across_nm": m_across}


# ── support polygon ─────────────────────────────────────────────────────────

def convex_hull(points):
    """The convex hull of 2D points, counter-clockwise, no repeats (Andrew's
    monotone chain). Fewer than three non-collinear points give a shorter list."""
    pts = sorted(set((round(x, 9), round(y, 9)) for x, y in points))
    if len(pts) <= 2:
        return pts

    def turn(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and turn(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and turn(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _edge_distance(p, a, b):
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(
        0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / length2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def signed_margin(p, hull):
    """Distance in mm from point *p* (x, y) to the edge of a counter-clockwise
    convex *hull*: positive inside, negative outside, 0 on the edge. A hull of
    fewer than three points has no inside, so the margin is minus the distance
    to it."""
    if not hull:
        raise ValueError("there is no support polygon")
    if len(hull) < 3:
        edges = [(hull[0], hull[-1])]
    else:
        edges = [(hull[i], hull[(i + 1) % len(hull)]) for i in range(len(hull))]
    nearest = min(_edge_distance(p, a, b) for a, b in edges)
    if len(hull) < 3:
        return -nearest
    inside = all((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
                 >= -1e-9 for a, b in edges)
    return nearest if inside else -nearest


# ── sections ────────────────────────────────────────────────────────────────

def section_props(spec, what="`section`"):
    """Area, second moments and extreme-fibre distance of a plain section.

    `{rect: [b, h]}`: width b, depth h in the loading direction (bending about
    the axis across h); `{circle: d}`; `{tube: [D, d]}`. Returns {kind, text,
    area_mm2, i_mm4 (about the axis the load bends it about), i_min_mm4 (the
    weaker axis, for buckling), c_mm (to the extreme fibre), depth_mm}.
    """
    if not isinstance(spec, dict) or len(spec) != 1:
        raise ValueError(f"{what} is one of {{rect: [b, h]}}, "
                         f"{{circle: d}}, {{tube: [D, d]}} (mm)")
    kind, value = next(iter(spec.items()))
    if kind == "measured":
        # Read off a body's exact solid by `mechanics.read_section`.
        keys = ("area_mm2", "i_mm4", "i_min_mm4", "c_mm", "depth_mm")
        if not isinstance(value, dict) or any(k not in value for k in keys):
            raise ValueError(f"{what} measured needs {', '.join(keys)}")
        out = {k: number(value[k], f"{what}.{k}", positive=True) for k in keys}
        out.update(kind="measured", text=str(value.get("text") or "a measured section"))
        return out
    if kind == "rect":
        if not isinstance(value, (list, tuple)) or len(value) != 2:
            raise ValueError(f"{what} rect is [width b, depth h] in mm")
        b, h = (number(v, f"{what}.rect", positive=True) for v in value)
        return {"kind": kind, "text": f"{b:g} x {h:g} mm rectangle (depth {h:g} "
                f"in the load's direction)", "area_mm2": b * h,
                "i_mm4": b * h ** 3 / 12.0,
                "i_min_mm4": min(b * h ** 3, h * b ** 3) / 12.0,
                "c_mm": h / 2.0, "depth_mm": h}
    if kind == "circle":
        d = number(value, f"{what}.circle", positive=True)
        i = math.pi * d ** 4 / 64.0
        return {"kind": kind, "text": f"{d:g} mm round bar",
                "area_mm2": math.pi * d * d / 4.0, "i_mm4": i, "i_min_mm4": i,
                "c_mm": d / 2.0, "depth_mm": d}
    if kind == "tube":
        if not isinstance(value, (list, tuple)) or len(value) != 2:
            raise ValueError(f"{what} tube is [outside D, inside d] in mm")
        big, small = (number(v, f"{what}.tube", positive=True) for v in value)
        if small >= big:
            raise ValueError(f"{what} tube: the inside {small:g} must be "
                             f"smaller than the outside {big:g}")
        i = math.pi * (big ** 4 - small ** 4) / 64.0
        return {"kind": kind, "text": f"{big:g} mm tube, {small:g} mm bore "
                f"(wall {(big - small) / 2:g})",
                "area_mm2": math.pi * (big ** 2 - small ** 2) / 4.0,
                "i_mm4": i, "i_min_mm4": i, "c_mm": big / 2.0, "depth_mm": big}
    raise ValueError(f"{what} has no kind {kind!r}: use rect, circle or tube")


def triangle_moments(triangles):
    """Area, centroid and second moments of a planar region given as triangles
    [((u1, v1), (u2, v2), (u3, v3)), ...] (mm), exact for the triangles.

    Returns {area, cu, cv, iu, iv, puv}: the area, the centroid, and about the
    centroid: iu = integral (u - cu)^2 dA, iv = integral (v - cv)^2 dA,
    puv = integral (u - cu)(v - cv) dA. Bending about the u axis (the load
    along v) uses iv; the weaker principal moment is `principal_min`.
    """
    area = su = sv = suu = svv = suv = 0.0
    for (u1, v1), (u2, v2), (u3, v3) in triangles:
        a = 0.5 * ((u2 - u1) * (v3 - v1) - (u3 - u1) * (v2 - v1))
        a = abs(a)
        area += a
        su += a * (u1 + u2 + u3) / 3.0
        sv += a * (v1 + v2 + v3) / 3.0
        suu += a / 6.0 * (u1 * u1 + u2 * u2 + u3 * u3 + u1 * u2 + u2 * u3 + u3 * u1)
        svv += a / 6.0 * (v1 * v1 + v2 * v2 + v3 * v3 + v1 * v2 + v2 * v3 + v3 * v1)
        suv += a / 12.0 * (2 * u1 * v1 + 2 * u2 * v2 + 2 * u3 * v3
                           + u1 * v2 + u2 * v1 + u1 * v3 + u3 * v1 + u2 * v3 + u3 * v2)
    if area <= 0:
        raise ValueError("the section has no area")
    cu, cv = su / area, sv / area
    return {"area": area, "cu": cu, "cv": cv,
            "iu": suu - area * cu * cu, "iv": svv - area * cv * cv,
            "puv": suv - area * cu * cv}


def principal_min(iu, iv, puv):
    """The smaller principal second moment of a section."""
    return (iu + iv) / 2.0 - math.sqrt(((iu - iv) / 2.0) ** 2 + puv * puv)


# ── beams (Euler-Bernoulli, small deflection, linear elastic) ───────────────

#: case -> (support, load, text). `L` the span, `P` a point load, `w` a load
#: per mm. The point load is at the free end or the middle.
BEAM_CASES = {
    "cantilever_tip": ("cantilever", "point", "cantilever, tip load"),
    "cantilever_udl": ("cantilever", "udl", "cantilever, uniform load"),
    "supported_center": ("supported", "point",
                         "simply supported, load at the middle"),
    "supported_udl": ("supported", "udl", "simply supported, uniform load"),
    "fixed_center": ("fixed", "point", "fixed at both ends, load at the middle"),
    "fixed_udl": ("fixed", "udl", "fixed at both ends, uniform load"),
}

#: (support, load) -> (deflection coefficient k in k * F * L^n / (E I), the
#: moment coefficient m in m * F * L^p, the formula as written, reaction).
_DEFLECTION = {
    ("cantilever", "point"): (1 / 3.0, "P L^3 / 3 E I"),
    ("cantilever", "udl"): (1 / 8.0, "w L^4 / 8 E I"),
    ("supported", "point"): (1 / 48.0, "P L^3 / 48 E I"),
    ("supported", "udl"): (5 / 384.0, "5 w L^4 / 384 E I"),
    ("fixed", "point"): (1 / 192.0, "P L^3 / 192 E I"),
    ("fixed", "udl"): (1 / 384.0, "w L^4 / 384 E I"),
}
_MOMENT = {
    ("cantilever", "point"): (1.0, "P L"),
    ("cantilever", "udl"): (1 / 2.0, "w L^2 / 2"),
    ("supported", "point"): (1 / 4.0, "P L / 4"),
    ("supported", "udl"): (1 / 8.0, "w L^2 / 8"),
    ("fixed", "point"): (1 / 8.0, "P L / 8"),
    ("fixed", "udl"): (1 / 12.0, "w L^2 / 12"),
}


def _deflection_mm(support, load, f, length, e_i):
    k = _DEFLECTION[(support, load)][0]
    power = 3 if load == "point" else 4
    return k * f * length ** power / e_i


def _moment_nmm(support, load, f, length):
    m = _MOMENT[(support, load)][0]
    power = 1 if load == "point" else 2
    return m * f * length ** power


def beam(case, length_mm, section, e_gpa, source, load_n=None,
         load_n_per_mm=None, yield_mpa=None, self_weight=False,
         density_g_cm3=None, e_text=None):
    """Deflection and nominal bending stress of a uniform beam, closed form.

    Every number is in the answer with the formula, and so are the things the
    formula does not know: shear deflection, a stress concentration, a
    deflection large enough that the linear theory fails.
    """
    if case not in BEAM_CASES:
        raise ValueError(f"`case` is one of {', '.join(BEAM_CASES)}")
    support, load, case_text = BEAM_CASES[case]
    length = number(length_mm, "length_mm", positive=True)
    e = number(e_gpa, "E_gpa", positive=True) * 1000.0          # MPa = N/mm2
    tag, src = parse_source(source, "the material's E and yield")
    sy = number(yield_mpa, "yield_mpa", positive=True) if yield_mpa is not None else None
    sec = section_props(section)
    if load == "point":
        if load_n is None or load_n_per_mm is not None:
            raise ValueError(f"{case} takes a point load: give `load_n` (N), "
                             f"not `load_n_per_mm`")
        f = number(load_n, "load_n", positive=True)
        w_applied = 0.0
    else:
        if load_n_per_mm is None or load_n is not None:
            raise ValueError(f"{case} takes a uniform load: give "
                             f"`load_n_per_mm` (N per mm of span), not `load_n`")
        f = None
        w_applied = number(load_n_per_mm, "load_n_per_mm", positive=True)
    w_self = 0.0
    if self_weight:
        if density_g_cm3 is None:
            raise ValueError("`self_weight` needs a density: name a "
                             "`material`, or give `density_g_cm3`")
        rho = number(density_g_cm3, "density_g_cm3", positive=True)
        w_self = rho / 1000.0 * sec["area_mm2"] / 1000.0 * G    # N per mm
    w = w_applied + w_self
    e_i = e * sec["i_mm4"]
    delta = moment = 0.0
    if load == "point":
        delta += _deflection_mm(support, "point", f, length, e_i)
        moment += _moment_nmm(support, "point", f, length)
    if w:
        delta += _deflection_mm(support, "udl", w, length, e_i)
        moment += _moment_nmm(support, "udl", w, length)
    stress = moment * sec["c_mm"] / sec["i_mm4"]
    total_load = (f or 0.0) + w * length
    reactions = {"cantilever": {"force_n": total_load, "moment_nmm": moment},
                 "supported": {"each_end_n": total_load / 2.0},
                 "fixed": {"each_end_n": total_load / 2.0,
                           "end_moment_nmm": (moment if load == "udl" or w
                                              else moment)}}[support]
    formulas = [_DEFLECTION[(support, load)][1]]
    if w and load == "point":
        formulas.append(_DEFLECTION[(support, "udl")][1] + " (its own weight)")
    warnings = []
    if length / sec["depth_mm"] < 10:
        warnings.append(
            f"the span is {length / sec['depth_mm']:.1f} times the depth: "
            f"shear deflection is ignored here and at under 10 times it is "
            f"not small, so the deflection reads LOW")
    if delta > length / 10.0:
        warnings.append(
            "the deflection is over a tenth of the span: the linear theory "
            "used here no longer holds, so the figures are not reliable")
    out = {"case": case, "inputs": {
               "length_mm": length, "E_gpa": e / 1000.0, "yield_mpa": sy,
               "load_n": f, "load_n_per_mm": w_applied or None,
               "self_weight_n_per_mm": w_self or None,
               "section": sec["text"]},
           "second_moment_mm4": sec["i_mm4"], "extreme_fibre_mm": sec["c_mm"],
           "area_mm2": sec["area_mm2"], "formulas": formulas,
           "deflection_mm": delta, "span_over_deflection": length / delta,
           "max_moment_nmm": moment, "max_bending_stress_mpa": stress,
           "safety_factor": (sy / stress) if sy else None,
           "reactions": reactions, "warnings": warnings,
           "source": src, "guessed": tag == "guess",
           "reliable": not any("no longer holds" in x for x in warnings),
           "assumptions": [
               "Euler-Bernoulli beam: small deflection, linear elastic, one "
               "uniform section, a load in the plane of the depth",
               "the stress is the NOMINAL M c / I: a hole, notch or sharp "
               "corner adds a stress concentration that is not included",
               "self-weight is "
               + ("included" if self_weight else "ignored")]}
    load_txt = (f"{f:g} N" if load == "point" else f"{w_applied:g} N/mm")
    e_txt = f"{e_text or f'{e / 1000:g} GPa'} [{src}]"
    out["summary"] = (
        f"{case_text} {load_txt}, E = {e_txt}, {sec['text']} "
        f"(I = {sec['i_mm4']:.1f} mm4), {length:g} mm long: deflection "
        f"{' + '.join(formulas)} = {delta:.4g} mm (span / {length / delta:.0f}); "
        f"max bending stress M c / I = {stress:.4g} MPa (nominal)"
        + (f"; safety factor {sy / stress:.2f} against yield {sy:g} MPa"
           if sy else "; no yield given, so no safety factor")
        + (". The material values are the caller's own estimate" if tag == "guess" else "")
        + ("".join(". " + x[0].upper() + x[1:] for x in warnings)))
    return out


# ── buckling (Euler) ────────────────────────────────────────────────────────

#: Theoretical effective-length factors K of an ideal column.
BUCKLE_ENDS = {"pinned": 1.0, "fixed_free": 2.0, "fixed_pinned": 0.7,
               "fixed_fixed": 0.5}


def buckle(length_mm, section, e_gpa, source, end="pinned", k=None,
           yield_mpa=None, load_n=None, e_text=None):
    """Euler's critical load of a slender column, and where it stops holding.

    Below the slenderness `pi sqrt(2 E / yield)` the column yields before it
    buckles and Euler's load is ABOVE the real one: then no critical load is
    given (the yield load `yield x area` is an upper bound only), never the
    Euler number. Without a yield stress the validity cannot be judged and the
    answer says so.
    """
    length = number(length_mm, "length_mm", positive=True)
    e = number(e_gpa, "E_gpa", positive=True) * 1000.0
    tag, src = parse_source(source, "the material's E and yield")
    sy = number(yield_mpa, "yield_mpa", positive=True) if yield_mpa is not None else None
    sec = section_props(section)
    if k is None:
        if end not in BUCKLE_ENDS:
            raise ValueError(f"`end` is one of {', '.join(BUCKLE_ENDS)}, or "
                             f"give `k`")
        k_used, end_text = BUCKLE_ENDS[end], end.replace("_", "-")
    else:
        k_used, end_text = number(k, "k", positive=True), f"K = {number(k, 'k'):g}"
    load = number(load_n, "load_n", positive=True) if load_n is not None else None
    i, a = sec["i_min_mm4"], sec["area_mm2"]
    radius = math.sqrt(i / a)
    slender = k_used * length / radius
    euler = math.pi ** 2 * e * i / (k_used * length) ** 2
    limit = math.pi * math.sqrt(2.0 * e / sy) if sy else None
    valid = None if limit is None else slender >= limit
    yield_load = sy * a if sy else None
    out = {"inputs": {"length_mm": length, "E_gpa": e / 1000.0,
                      "yield_mpa": sy, "ends": end_text, "K": k_used,
                      "section": sec["text"], "load_n": load},
           "second_moment_mm4": i, "area_mm2": a, "radius_of_gyration_mm": radius,
           "slenderness": slender, "slenderness_limit": limit,
           "euler_valid": valid, "euler_load_n": euler,
           "critical_load_n": euler if valid else None,
           "yield_load_n": yield_load, "source": src, "guessed": tag == "guess",
           "assumptions": [
               "an ideal column: straight, centrally loaded, uniform section, "
               "ends as stated (theoretical K; real ends are less perfect, "
               "which is why design values run higher)",
               "buckles about the WEAKER axis of the section",
               "Euler is valid only above slenderness pi sqrt(2 E / yield); "
               "no Johnson-parabola correction is made below it"]}
    if load is not None and valid:
        out["factor"] = euler / load
    head = (f"{end_text} column, {sec['text']}, {length:g} mm long, E = "
            f"{e_text or f'{e / 1000:g} GPa'} [{src}]: slenderness K L / r = {slender:.1f}")
    if valid is None:
        out["summary"] = (head + f"; Euler load pi^2 E I / (K L)^2 = {euler:.5g} N "
                          f"but with no yield stress given it cannot be said "
                          f"whether Euler holds, so it is NOT a result")
    elif valid:
        out["summary"] = (head + f" (above {limit:.1f}, so Euler holds): critical "
                          f"load pi^2 E I / (K L)^2 = {euler:.5g} N"
                          + (f"; {euler / load:.2f} times the {load:g} N load"
                             if load else ""))
    else:
        out["summary"] = (head + f" (BELOW {limit:.1f}: the column yields before "
                          f"it buckles). Euler's {euler:.5g} N is above the real "
                          f"critical load and is not given; the yield load "
                          f"{yield_load:.5g} N is an upper bound only")
    if tag == "guess":
        out["summary"] += ". The material values are the caller's own estimate"
    return out
